import re
from fastapi import Header
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.roster import Roster, RosterAllocation, RosterAuditLog, RosterConflict, RosterEntry, SchedulingRun
from app.models.rules import CoverageOverride, EmployeeAbsence, PublicHoliday

WS_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")


def get_workspace_id(x_workspace_id: str | None = Header(default="default")) -> str:
    if not x_workspace_id or not WS_PATTERN.match(x_workspace_id):
        return "default"
    return x_workspace_id


def ensure_workspace_initialized(db: Session, workspace_id: str) -> None:
    """
    If a reviewer uses an isolated workspace_id != 'default' for the first time,
    clone 'default' demo holidays, absences, overrides, and baseline roster into their sandbox
    without touching 'default' or any other reviewer's data.
    """
    if workspace_id == "default":
        return

    has_rosters = db.scalar(select(Roster.id).where(Roster.workspace_id == workspace_id).limit(1))
    has_holidays = db.scalar(select(PublicHoliday.id).where(PublicHoliday.workspace_id == workspace_id).limit(1))
    if has_rosters is not None or has_holidays is not None:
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
    for ab in db.scalars(select(EmployeeAbsence).where(EmployeeAbsence.workspace_id == "default")).all():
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
            selectinload(Roster.conflicts),
            selectinload(Roster.scheduling_runs),
        )
        .where(Roster.workspace_id == "default", Roster.status != "ARCHIVED")
        .order_by(Roster.month.desc(), Roster.revision_number.desc())
        .limit(1)
    ).all()

    for src in default_rosters:
        cloned = Roster(
            workspace_id=workspace_id,
            month=src.month,
            revision_number=1,
            name=f"{src.month} Roster (Sandbox)",
            status=src.status,
            summary_metrics=dict(src.summary_metrics or {}),
            validated_at=src.validated_at,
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
        for ent in src.entries:
            new_ent = RosterEntry(
                roster_id=cloned.id,
                work_date=ent.work_date,
                employee_id=ent.employee_id,
                daily_status=ent.daily_status,
                total_workload_units=ent.total_workload_units,
                is_locked=ent.is_locked,
                is_manual_override=ent.is_manual_override,
                override_note=ent.override_note,
            )
            db.add(new_ent)
            db.flush()
            for al in ent.allocations:
                db.add(
                    RosterAllocation(
                        roster_entry_id=new_ent.id,
                        brand_process_config_id=al.brand_process_config_id,
                        allocation_source=al.allocation_source,
                        workload_units=al.workload_units,
                    )
                )
        for cf in src.conflicts:
            if not cf.is_resolved:
                db.add(
                    RosterConflict(
                        roster_id=cloned.id,
                        conflict_date=cf.conflict_date,
                        severity=cf.severity,
                        conflict_type=cf.conflict_type,
                        brand_id=cf.brand_id,
                        process_id=cf.process_id,
                        employee_id=cf.employee_id,
                        expected_staffing=cf.expected_staffing,
                        actual_staffing=cf.actual_staffing,
                        shortage=cf.shortage,
                        explanation=cf.explanation,
                        recommended_actions=list(cf.recommended_actions or []),
                        is_resolved=False,
                    )
                )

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
