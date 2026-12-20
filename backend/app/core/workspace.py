import re
import threading
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.roster import Roster, RosterAuditLog, RosterEntry, SchedulingRun
from app.models.rules import CoverageOverride, EmployeeAbsence, PublicHoliday
from app.services.draft_service import copy_draft_entries
from app.services.roster_service import generate_roster, validate_roster

WS_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
_WS_LOCKS: dict[str, threading.Lock] = {}
_WS_LOCKS_GUARD = threading.Lock()


def _get_workspace_lock(workspace_id: str) -> threading.Lock:
    with _WS_LOCKS_GUARD:
        lk = _WS_LOCKS.get(workspace_id)
        if lk is None:
            lk = threading.Lock()
            _WS_LOCKS[workspace_id] = lk
        return lk


def _workspace_has_data(db: Session, workspace_id: str) -> bool:
    has_rosters = db.scalar(select(Roster.id).where(Roster.workspace_id == workspace_id).limit(1))
    has_holidays = db.scalar(select(PublicHoliday.id).where(PublicHoliday.workspace_id == workspace_id).limit(1))
    return has_rosters is not None or has_holidays is not None


def get_workspace_id(x_workspace_id: str | None = Header(default="default")) -> str:
    if not x_workspace_id or not WS_PATTERN.fullmatch(x_workspace_id):
        raise HTTPException(422, "Invalid workspace ID")
    return x_workspace_id


def require_shared_editor(request: Request, workspace_id: str = Depends(get_workspace_id)) -> str:
    if request.method != "GET" and workspace_id != "default":
        raise HTTPException(403, "Switch to Shared Baseline to edit organization settings.")
    return workspace_id


def _recover_incomplete_seed(db: Session, src: Roster, workspace_id: str) -> bool:
    """Retry only an untouched, time-limited seed in a brand-new workspace."""
    if (src.month != "2027-01" or src.version_id != 1 or src.status != "DRAFT"
            or not src.summary_metrics.get("error_count")
            or not any("Stage 1 coverage=FEASIBLE" in (run.notes or "") for run in src.scheduling_runs)
            or any(e.is_locked for e in src.entries)):
        return False
    seeded = db.scalar(select(RosterAuditLog.id).where(
        RosterAuditLog.roster_id == src.id, RosterAuditLog.actor == "system_seed",
        RosterAuditLog.action_type == "GENERATE_ROSTER",
    ))
    if not seeded:
        return False

    from app.models.org import Employee
    from scripts.seed import _demo_shifts

    employees = {e.employee_code: e for e in db.scalars(select(Employee))}
    # Keep calendar cloning and initialization atomic. If a complete solution
    # cannot be verified, fall back to the actual baseline (including gaps).
    try:
        with db.begin_nested() as attempt:
            roster, _, summary = generate_roster(
                db, month=src.month, workspace_id=workspace_id, actor="system_seed",
                initial_entries=_demo_shifts(db, employees, src.month), commit=False,
            )
            if not summary.is_publishable:
                attempt.rollback()
                return False
            validate_roster(db, roster.id, commit=False)
            return True
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        return False


def ensure_workspace_initialized(db: Session, workspace_id: str) -> None:
    """
    If a reviewer uses an isolated workspace_id != 'default' for the first time,
    clone 'default' demo holidays, absences, overrides, and baseline roster into their sandbox
    without touching 'default' or any other reviewer's data.
    Thread-safe (in-process lock) and multi-process safe (PostgreSQL advisory transaction lock).
    """
    if workspace_id == "default":
        return

    if _workspace_has_data(db, workspace_id):
        return

    lock = _get_workspace_lock(workspace_id)
    with lock:
        # Other first-page requests may already have completed initialization.
        # Avoid holding an advisory lock through response serialization.
        if _workspace_has_data(db, workspace_id):
            return
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"rosterflow_ws_{workspace_id}"})

        if _workspace_has_data(db, workspace_id):
            return

        # Clone public holidays
        for h in db.scalars(select(PublicHoliday).where(PublicHoliday.workspace_id == "default", PublicHoliday.is_active.is_(True))).all():
            db.add(PublicHoliday(workspace_id=workspace_id, holiday_date=h.holiday_date, name=h.name, region=h.region, is_active=True))

        # Clone coverage overrides
        for ov in db.scalars(select(CoverageOverride).where(CoverageOverride.workspace_id == "default")).all():
            db.add(
                CoverageOverride(
                    workspace_id=workspace_id,
                    brand_process_config_id=ov.brand_process_config_id,
                    override_date=ov.override_date,
                    min_coverage=ov.min_coverage,
                    reason=ov.reason,
                )
            )

        # Clone absences
        for ab in db.scalars(select(EmployeeAbsence).where(EmployeeAbsence.workspace_id == "default").order_by(EmployeeAbsence.id)).all():
            db.add(
                EmployeeAbsence(
                    workspace_id=workspace_id,
                    employee_id=ab.employee_id,
                    start_date=ab.start_date,
                    end_date=ab.end_date,
                    absence_type=ab.absence_type,
                    status=ab.status,
                    reason=ab.reason,
                )
            )

        # Clone latest non-archived baseline roster from default
        default_rosters = db.scalars(
            select(Roster)
            .options(
                selectinload(Roster.entries).selectinload(RosterEntry.allocations),
                selectinload(Roster.scheduling_runs),
            )
            .where(Roster.workspace_id == "default", Roster.status != "ARCHIVED")
            .order_by((Roster.month == "2027-01").desc(), Roster.month.desc(), Roster.revision_number.desc())
            .limit(1)
        ).all()

        for src in default_rosters:
            if _recover_incomplete_seed(db, src, workspace_id):
                continue
            cloned = Roster(
                workspace_id=workspace_id,
                month=src.month,
                revision_number=1,
                name=f"{src.month} Roster (Sandbox)",
                status="DRAFT",
                summary_metrics={},
            )
            db.add(cloned)
            db.flush()
            for run in src.scheduling_runs:
                db.add(
                    SchedulingRun(
                        roster_id=cloned.id,
                        run_type=run.run_type,
                        solver_status=run.solver_status,
                        duration_ms=run.duration_ms,
                        objective_value=run.objective_value,
                        parameters=dict(run.parameters or {}),
                        notes=run.notes,
                    )
                )

            copy_draft_entries(db, src, cloned)
            validate_roster(db, cloned.id, commit=False)

        db.add(
            RosterAuditLog(
                workspace_id=workspace_id,
                roster_id=None,
                actor="system",
                action_type="INIT_SANDBOX_WORKSPACE",
                entity_type="Workspace",
                entity_id=workspace_id,
                details={"cloned_from": "default"},
            )
        )
        db.commit()
