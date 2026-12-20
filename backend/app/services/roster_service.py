import csv
import io
import threading
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models.org import Brand, Employee, EmployeeAllocation, Pod, Process
from app.models.roster import (
    ManualAssignmentLock,
    Roster,
    RosterAllocation,
    RosterAuditLog,
    RosterConflict,
    RosterEntry,
    SchedulingRun,
)
from app.models.rules import (
    BrandProcessConfig,
    EmployeeAbsence,
    PublicHoliday,
    WeeklyOffRule,
)
from app.scheduling.calendar_service import parse_month_dates, prior_month_trailing_dates
from app.scheduling.policy_resolver import resolve_employee_policy
from app.scheduling.solver_service import RosterSolverService
from app.scheduling.types import (
    AbsenceSpec,
    AllocationSpec,
    BaselineEntrySpec,
    CalendarConfigSpec,
    EmployeeSpec,
    ManualLockSpec,
    SolverInput,
    WeeklyOffPolicySpec,
)
from app.scheduling.validator_service import (
    EntrySnapshot,
    IndependentValidatorService,
    ValidationSummary,
)

# Per-(workspace_id, month) concurrency lock to prevent duplicate simultaneous solver runs
_GEN_LOCKS: Dict[Tuple[str, str], threading.Lock] = {}
_GEN_LOCKS_GUARD = threading.Lock()


def _acquire_generation_lock(workspace_id: str, month: str) -> threading.Lock:
    key = (workspace_id, month)
    with _GEN_LOCKS_GUARD:
        lk = _GEN_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _GEN_LOCKS[key] = lk
    if not lk.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Roster generation already in progress for {month} in workspace '{workspace_id}'.",
        )
    return lk


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def compute_brand_single_resource_map(db: Session) -> Dict[int, Tuple[bool, int]]:
    """Derive single-resource classification dynamically from active PRIMARY/SHARED employee allocations."""
    rows = db.scalars(
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .where(
            EmployeeAllocation.is_active.is_(True),
            EmployeeAllocation.allocation_role.in_(["PRIMARY", "SHARED"]),
        )
    ).all()
    brand_emps: Dict[int, Set[int]] = defaultdict(set)
    for r in rows:
        if r.brand_process_config and r.brand_process_config.is_active:
            brand_emps[r.brand_process_config.brand_id].add(r.employee_id)
    return {b_id: (len(emp_set) == 1, len(emp_set)) for b_id, emp_set in brand_emps.items()}


def log_audit(
    db: Session,
    roster_id: Optional[int],
    action_type: str,
    entity_type: str,
    entity_id: Any,
    details: Dict[str, Any],
    actor: str = "operations_manager",
    workspace_id: str = "default",
) -> None:
    db.add(
        RosterAuditLog(
            workspace_id=workspace_id,
            roster_id=roster_id,
            actor=actor,
            action_type=action_type,
            entity_type=entity_type,
            entity_id=str(entity_id),
            details=details,
        )
    )


def load_scheduling_context(
    db: Session,
    month: str,
    workspace_id: str = "default",
    roster_id: Optional[int] = None,
) -> Tuple[
    List[date],
    List[EmployeeSpec],
    List[CalendarConfigSpec],
    List[AllocationSpec],
    List[AbsenceSpec],
    Set[date],
    List[ManualLockSpec],
    Dict[int, List[bool]],
    Dict[int, List[bool]],
    Dict[int, WeeklyOffPolicySpec],
    Optional[WeeklyOffPolicySpec],
]:
    dates = parse_month_dates(month)
    start_d, end_d = dates[0], dates[-1]

    employees = db.scalars(select(Employee).where(Employee.is_active.is_(True)).order_by(Employee.id)).all()
    emp_specs = [
        EmployeeSpec(
            id=e.id,
            employee_code=e.employee_code,
            name=e.name,
            pod_id=e.pod_id,
            role=e.role,
            employee_type=e.employee_type,
            shift_type=e.shift_type,
            max_brands_per_day=e.max_brands_per_day,
            max_daily_workload_units=e.max_daily_workload_units,
            max_consecutive_days=e.max_consecutive_days,
            weekly_off_count=e.weekly_off_count,
            fixed_off_day=e.fixed_off_day,
            preferred_off_days=tuple(e.preferred_off_days or []),
            is_active=e.is_active,
        )
        for e in employees
    ]

    derived_single = compute_brand_single_resource_map(db)

    configs = db.scalars(
        select(BrandProcessConfig)
        .options(
            selectinload(BrandProcessConfig.brand),
            selectinload(BrandProcessConfig.process),
            selectinload(BrandProcessConfig.overrides),
        )
        .where(BrandProcessConfig.is_active.is_(True))
    ).all()

    cfg_specs = [
        CalendarConfigSpec(
            config_id=c.id,
            brand_id=c.brand_id,
            brand_code=c.brand.code,
            brand_name=c.brand.name,
            brand_pod_id=c.brand.pod_id,
            is_single_resource=derived_single.get(c.brand_id, (False, 0))[0],
            process_id=c.process_id,
            process_code=c.process.code,
            process_name=c.process.name,
            calendar_type=c.calendar_type,
            active_weekdays=tuple(c.active_weekdays or [0, 1, 2, 3, 4, 5, 6]),
            min_coverage_default=c.min_coverage_default,
            required_shift_type=c.required_shift_type,
            workload_units=c.workload_units,
            overrides={
                ov.override_date: ov.min_coverage
                for ov in c.overrides
                if ov.workspace_id == workspace_id and start_d <= ov.override_date <= end_d
            },
        )
        for c in configs
        if c.brand.is_active and c.process.is_active
    ]

    allocs = db.scalars(
        select(EmployeeAllocation)
        .options(selectinload(EmployeeAllocation.brand_process_config))
        .where(EmployeeAllocation.is_active.is_(True))
    ).all()
    alloc_specs = [
        AllocationSpec(
            employee_id=a.employee_id,
            brand_process_config_id=a.brand_process_config_id,
            brand_id=a.brand_process_config.brand_id,
            process_id=a.brand_process_config.process_id,
            allocation_role=a.allocation_role,
            priority_rank=a.priority_rank,
        )
        for a in allocs
        if a.brand_process_config and a.brand_process_config.is_active
    ]

    absences = db.scalars(
        select(EmployeeAbsence).where(
            EmployeeAbsence.workspace_id == workspace_id,
            EmployeeAbsence.status == "APPROVED",
            EmployeeAbsence.start_date <= end_d,
            EmployeeAbsence.end_date >= start_d,
        ).order_by(EmployeeAbsence.id)
    ).all()
    absence_specs = [
        AbsenceSpec(
            employee_id=ab.employee_id,
            start_date=ab.start_date,
            end_date=ab.end_date,
            absence_type=ab.absence_type,
        )
        for ab in absences
    ]

    holidays = db.scalars(
        select(PublicHoliday).where(
            PublicHoliday.workspace_id == workspace_id,
            PublicHoliday.is_active.is_(True),
            PublicHoliday.holiday_date >= start_d,
            PublicHoliday.holiday_date <= end_d,
        )
    ).all()
    holiday_set = {h.holiday_date for h in holidays}

    rules = db.scalars(select(WeeklyOffRule).where(WeeklyOffRule.is_active.is_(True))).all()
    pod_rules: Dict[int, WeeklyOffPolicySpec] = {}
    company_default: Optional[WeeklyOffPolicySpec] = None
    for r in rules:
        spec = WeeklyOffPolicySpec(
            id=r.id,
            pod_id=r.pod_id,
            min_offs_per_week=r.min_offs_per_week,
            max_consecutive_working_days=r.max_consecutive_working_days,
            max_working_days_per_week=r.max_working_days_per_week,
            enforce_fixed_off=r.enforce_fixed_off,
        )
        if r.pod_id is not None:
            pod_rules[r.pod_id] = spec
        elif company_default is None:
            company_default = spec

    lock_specs: List[ManualLockSpec] = []
    if roster_id is not None:
        locks = db.scalars(select(ManualAssignmentLock).where(ManualAssignmentLock.roster_id == roster_id)).all()
        cfg_by_bp = {(c.brand_id, c.process_id): c.id for c in configs}
        for lk in locks:
            cids = []
            for p in (lk.locked_brand_process_pairs or []):
                if "brand_process_config_id" in p:
                    cids.append(int(p["brand_process_config_id"]))
                elif "brand_id" in p and "process_id" in p:
                    cid = cfg_by_bp.get((int(p["brand_id"]), int(p["process_id"])))
                    if cid is not None:
                        cids.append(cid)
            lock_specs.append(
                ManualLockSpec(
                    employee_id=lk.employee_id,
                    lock_date=lk.lock_date,
                    locked_status=lk.locked_status,
                    locked_config_ids=tuple(cids),
                )
            )

    # A rolling week needs six preceding days. Longer streak limits need more.
    lookback = max([6] + [
        resolve_employee_policy(emp, pod_rules, company_default).max_consecutive_working_days
        for emp in emp_specs
    ])
    trailing_dates = prior_month_trailing_dates(month, count=lookback)
    prev_month_str = trailing_dates[0].strftime("%Y-%m")
    trailing_working: Dict[int, List[bool]] = {}
    trailing_off_rest: Dict[int, List[bool]] = {}
    prev_roster = db.scalar(
        select(Roster)
        .where(
            Roster.workspace_id == workspace_id,
            Roster.month == prev_month_str,
            Roster.status.in_(["PUBLISHED", "VALIDATED", "DRAFT"]),
        )
        .order_by((Roster.status == "PUBLISHED").desc(), Roster.revision_number.desc())
    )
    if prev_roster is not None:
        prev_entries = db.scalars(
            select(RosterEntry).where(
                RosterEntry.roster_id == prev_roster.id,
                RosterEntry.work_date.in_(trailing_dates),
            )
        ).all()
        prev_map = {(pe.employee_id, pe.work_date): pe.daily_status for pe in prev_entries}
        for e in emp_specs:
            trailing_working[e.id] = [prev_map.get((e.id, td)) == "WORKING" for td in trailing_dates]
            trailing_off_rest[e.id] = [
                prev_map.get((e.id, td), "WEEKLY_OFF")
                in ("WEEKLY_OFF", "PLANNED_LEAVE", "COMP_OFF", "PUBLIC_HOLIDAY_OFF", "UNAVAILABLE")
                for td in trailing_dates
            ]

    return (
        dates,
        emp_specs,
        cfg_specs,
        alloc_specs,
        absence_specs,
        holiday_set,
        lock_specs,
        trailing_working,
        trailing_off_rest,
        pod_rules,
        company_default,
    )


def _entries_to_snapshots(entries: List[RosterEntry]) -> List[EntrySnapshot]:
    return [
        EntrySnapshot(
            employee_id=e.employee_id,
            work_date=e.work_date,
            daily_status=e.daily_status,
            allocations=[
                (
                    a.brand_process_config_id,
                    a.brand_process_config.brand_id,
                    a.brand_process_config.process_id,
                    a.allocation_source,
                    a.workload_units,
                )
                for a in e.allocations
                if a.brand_process_config is not None
            ],
        )
        for e in entries
    ]


def sync_conflicts_and_metrics(
    db: Session,
    roster: Roster,
    summary: ValidationSummary,
) -> None:
    existing_open = db.scalars(
        select(RosterConflict).where(
            RosterConflict.roster_id == roster.id,
            RosterConflict.is_resolved.is_(False),
        )
    ).all()

    def sig(c_date: date, c_type: str, b_id: Optional[int], p_id: Optional[int], e_id: Optional[int]) -> Tuple:
        return (c_date, c_type, b_id, p_id, e_id)

    new_by_sig = {
        sig(c.conflict_date, c.conflict_type, c.brand_id, c.process_id, c.employee_id): c
        for c in summary.conflicts
    }
    now = utcnow()
    existing_by_sig: Dict[Tuple, RosterConflict] = {}

    for row in existing_open:
        k = sig(row.conflict_date, row.conflict_type, row.brand_id, row.process_id, row.employee_id)
        if k not in new_by_sig or k in existing_by_sig:
            row.is_resolved = True
            row.resolved_at = now
        else:
            item = new_by_sig[k]
            row.severity = item.severity
            row.expected_staffing = item.expected_staffing
            row.actual_staffing = item.actual_staffing
            row.shortage = item.shortage
            row.explanation = item.explanation
            row.recommended_actions = item.recommended_actions
            existing_by_sig[k] = row

    for k, item in new_by_sig.items():
        if k not in existing_by_sig:
            db.add(
                RosterConflict(
                    roster_id=roster.id,
                    conflict_date=item.conflict_date,
                    severity=item.severity,
                    conflict_type=item.conflict_type,
                    brand_id=item.brand_id,
                    process_id=item.process_id,
                    employee_id=item.employee_id,
                    expected_staffing=item.expected_staffing,
                    actual_staffing=item.actual_staffing,
                    shortage=item.shortage,
                    explanation=item.explanation,
                    recommended_actions=item.recommended_actions,
                    is_resolved=False,
                )
            )

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations))
        .execution_options(populate_existing=True)
        .where(RosterEntry.roster_id == roster.id)
    ).all()
    working_days = sum(1 for e in entries if e.daily_status == "WORKING")
    standby_days = sum(1 for e in entries if e.daily_status == "STANDBY")
    weekly_offs = sum(1 for e in entries if e.daily_status == "WEEKLY_OFF")
    leave_days = sum(1 for e in entries if e.daily_status in ("PLANNED_LEAVE", "COMP_OFF", "UNAVAILABLE"))
    backup_assignments = sum(1 for e in entries for a in e.allocations if a.allocation_source == "BACKUP")

    roster.summary_metrics = {
        **summary.coverage_metrics(),
        "error_count": summary.error_count,
        "warning_count": summary.warning_count,
        "is_publishable": summary.is_publishable,
        "working_days": working_days,
        "standby_days": standby_days,
        "weekly_offs": weekly_offs,
        "leave_days": leave_days,
        "backup_assignments": backup_assignments,
    }


def _lock_month(db: Session, workspace_id: str, month: str) -> None:
    # Coordinate revision numbers and publication across API workers.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                   {"key": f"roster:{workspace_id}:{month}"})


def lock_roster_month(db: Session, roster_id: int) -> None:
    key = db.execute(select(Roster.workspace_id, Roster.month).where(Roster.id == roster_id)).first()
    if key is None:
        raise HTTPException(404, "Roster not found")
    _lock_month(db, key.workspace_id, key.month)


def lock_editable_roster(db: Session, roster_id: int) -> Roster:
    roster = db.scalar(
        select(Roster).where(Roster.id == roster_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    if roster.status not in ("DRAFT", "VALIDATED"):
        raise HTTPException(status_code=409, detail="Published and archived rosters are read-only. Create a revision first.")
    return roster


def evaluate_roster(db: Session, roster: Roster) -> ValidationSummary:
    (
        dates,
        emp_specs,
        cfg_specs,
        alloc_specs,
        absence_specs,
        holiday_set,
        _,
        trailing_working,
        trailing_off_rest,
        pod_rules,
        company_default,
    ) = load_scheduling_context(db, roster.month, workspace_id=roster.workspace_id, roster_id=roster.id)

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .execution_options(populate_existing=True)
        .where(RosterEntry.roster_id == roster.id)
    ).all()

    validator = IndependentValidatorService()
    summary = validator.validate(
        dates=dates,
        employees=emp_specs,
        configs=cfg_specs,
        allocations=alloc_specs,
        absences=absence_specs,
        public_holidays=holiday_set,
        entries=_entries_to_snapshots(entries),
        pod_rules=pod_rules,
        company_default_rule=company_default,
        trailing_working=trailing_working,
        trailing_off_rest=trailing_off_rest,
    )

    return summary


def validate_roster(db: Session, roster_id: int, update_status: bool = True, *, commit: bool = True) -> Tuple[Roster, ValidationSummary]:
    roster = lock_editable_roster(db, roster_id)
    summary = evaluate_roster(db, roster)
    sync_conflicts_and_metrics(db, roster, summary)

    if update_status and roster.status != "PUBLISHED":
        if summary.error_count == 0:
            roster.status = "VALIDATED"
            roster.validated_at = utcnow()
        else:
            roster.status = "DRAFT"
            roster.validated_at = None

    roster.version_id += 1
    log_audit(
        db,
        roster_id=roster.id,
        workspace_id=roster.workspace_id,
        action_type="VALIDATE_ROSTER",
        entity_type="Roster",
        entity_id=roster.id,
        details={
            **summary.coverage_metrics(),
            "error_count": summary.error_count,
            "warning_count": summary.warning_count,
        },
    )
    if commit:
        db.commit()
        db.refresh(roster)
    else:
        db.flush()
    return roster, summary


def commit_master_changes(db: Session) -> None:
    """Shared policy, staffing and allocation edits affect all active drafts."""
    db.flush()
    ids = db.scalars(
        select(Roster.id).where(Roster.status.in_(["DRAFT", "VALIDATED"]))
        .order_by(Roster.id).with_for_update()
    ).all()
    for roster_id in ids:
        validate_roster(db, roster_id, commit=False)
    db.commit()


def generate_roster(
    db: Session,
    month: str,
    name: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
    actor: str = "operations_manager",
    workspace_id: str = "default",
    initial_entries: Tuple[BaselineEntrySpec, ...] = (),
    *, commit: bool = True,
) -> Tuple[Roster, SchedulingRun, ValidationSummary]:
    lock = _acquire_generation_lock(workspace_id, month)
    try:
        _lock_month(db, workspace_id, month)
        settings = get_settings()
        eff_timeout = timeout_seconds or settings.SOLVER_TIMEOUT_SECONDS

        (
            dates,
            emp_specs,
            cfg_specs,
            alloc_specs,
            absence_specs,
            holiday_set,
            _,
            trailing_working,
            trailing_off_rest,
            pod_rules,
            company_default,
        ) = load_scheduling_context(db, month, workspace_id=workspace_id)

        latest_rev = db.scalar(
            select(Roster.revision_number)
            .where(Roster.workspace_id == workspace_id, Roster.month == month)
            .order_by(Roster.revision_number.desc())
        )
        next_rev = (latest_rev or 0) + 1

        existing_draft = db.scalar(
            select(Roster)
            .where(Roster.workspace_id == workspace_id, Roster.month == month, Roster.status.in_(["DRAFT", "VALIDATED"]))
            .order_by(Roster.revision_number.desc())
        )
        locks: List[ManualLockSpec] = []
        if existing_draft is not None:
            raw_locks = db.scalars(
                select(ManualAssignmentLock).where(ManualAssignmentLock.roster_id == existing_draft.id)
            ).all()
            for lk in raw_locks:
                cids = tuple(
                    int(p["brand_process_config_id"])
                    for p in (lk.locked_brand_process_pairs or [])
                    if "brand_process_config_id" in p
                )
                locks.append(
                    ManualLockSpec(
                        employee_id=lk.employee_id,
                        lock_date=lk.lock_date,
                        locked_status=lk.locked_status,
                        locked_config_ids=cids,
                    )
                )

        solver_input = SolverInput(
            month=month,
            dates=dates,
            employees=emp_specs,
            configs=cfg_specs,
            allocations=alloc_specs,
            absences=absence_specs,
            public_holidays=holiday_set,
            pod_rules=pod_rules,
            company_default_rule=company_default,
            locks=locks,
            trailing_working=trailing_working,
            trailing_off_rest=trailing_off_rest,
            # Initial shifts constrain this generation only, unlike persistent manual locks.
            baseline_entries={(e.employee_id, e.work_date): e for e in initial_entries},
            frozen_dates={e.work_date for e in initial_entries},
            timeout_seconds=eff_timeout,
        )

        solver = RosterSolverService()
        output = solver.solve(solver_input)

        # Preserve previous valid roster untouched when generation fails or times out without solution
        if output.solver_status in ("INFEASIBLE", "MODEL_INVALID", "UNKNOWN") and not output.entries:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Scheduler failed with status {output.solver_status}: {output.notes}. Previous rosters preserved.",
            )

        roster = Roster(
            workspace_id=workspace_id,
            month=month,
            revision_number=next_rev,
            name=name or f"{month} Roster (Rev {next_rev})",
            status="DRAFT",
            parent_roster_id=existing_draft.id if existing_draft else None,
            summary_metrics={},
        )
        db.add(roster)
        db.flush()

        run = SchedulingRun(
            roster_id=roster.id,
            run_type="FULL_GENERATE",
            solver_status=output.solver_status,
            duration_ms=output.duration_ms,
            objective_value=output.objective_value,
            parameters={"timeout_seconds": eff_timeout, "employee_count": len(emp_specs), "config_count": len(cfg_specs)},
            notes=output.notes,
        )
        db.add(run)

        entry_pairs = []
        for item in output.entries:
            entry = RosterEntry(
                roster_id=roster.id,
                work_date=item.work_date,
                employee_id=item.employee_id,
                daily_status=item.daily_status,
                total_workload_units=item.total_workload_units,
                is_locked=item.is_locked,
                is_manual_override=False,
            )
            entry_pairs.append((entry, item.allocations))
        db.add_all([pair[0] for pair in entry_pairs])
        db.flush()

        alloc_objs = []
        for entry, item_allocs in entry_pairs:
            for alloc in item_allocs:
                alloc_objs.append(
                    RosterAllocation(
                        roster_entry_id=entry.id,
                        brand_process_config_id=alloc.brand_process_config_id,
                        allocation_source=alloc.allocation_source,
                        workload_units=alloc.workload_units,
                    )
                )
        if alloc_objs:
            db.add_all(alloc_objs)

        for lk in locks:
            db.add(
                ManualAssignmentLock(
                    workspace_id=workspace_id,
                    roster_id=roster.id,
                    employee_id=lk.employee_id,
                    lock_date=lk.lock_date,
                    locked_status=lk.locked_status,
                    locked_brand_process_pairs=[{"brand_process_config_id": c} for c in lk.locked_config_ids],
                    reason="Carried forward to new draft revision",
                )
            )

        db.flush()

        entries_loaded = db.scalars(
            select(RosterEntry)
            .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
            .execution_options(populate_existing=True)
            .where(RosterEntry.roster_id == roster.id)
        ).all()
        validator = IndependentValidatorService()
        summary = validator.validate(
            dates=dates,
            employees=emp_specs,
            configs=cfg_specs,
            allocations=alloc_specs,
            absences=absence_specs,
            public_holidays=holiday_set,
            entries=_entries_to_snapshots(entries_loaded),
            pod_rules=pod_rules,
            company_default_rule=company_default,
            trailing_working=trailing_working,
            trailing_off_rest=trailing_off_rest,
        )
        sync_conflicts_and_metrics(db, roster, summary)

        log_audit(
            db,
            roster_id=roster.id,
            workspace_id=workspace_id,
            actor=actor,
            action_type="GENERATE_ROSTER",
            entity_type="Roster",
            entity_id=roster.id,
            details={
                "month": month,
                "revision": next_rev,
                "solver_status": output.solver_status,
                "duration_ms": output.duration_ms,
                **summary.coverage_metrics(),
                "error_count": summary.error_count,
            },
        )
        if commit:
            db.commit()
        else:
            db.flush()
        db.refresh(roster)
        db.refresh(run)
        return roster, run, summary
    finally:
        lock.release()


def publish_roster(db: Session, roster_id: int, expected_version_id: Optional[int] = None) -> Roster:
    lock_roster_month(db, roster_id)
    roster = lock_editable_roster(db, roster_id)
    if expected_version_id is not None and roster.version_id != expected_version_id:
        raise HTTPException(status_code=409, detail="Roster was modified concurrently. Refresh and retry.")

    roster, summary = validate_roster(db, roster_id, update_status=False, commit=False)
    if not summary.is_publishable:
        raise HTTPException(
            status_code=422,
            detail=f"Cannot publish roster: {summary.error_count} mandatory conflict(s) remain unresolved.",
        )

    prev_published = db.scalars(
        select(Roster).where(
            Roster.workspace_id == roster.workspace_id,
            Roster.month == roster.month,
            Roster.status == "PUBLISHED",
            Roster.id != roster.id,
        )
    ).all()
    for pr in prev_published:
        pr.status = "ARCHIVED"

    roster.status = "PUBLISHED"
    roster.published_at = utcnow()
    roster.version_id += 1
    log_audit(
        db,
        roster_id=roster.id,
        workspace_id=roster.workspace_id,
        action_type="PUBLISH_ROSTER",
        entity_type="Roster",
        entity_id=roster.id,
        details={"warning_count": summary.warning_count, "coverage_percentage": summary.coverage_percentage},
    )
    db.commit()
    db.refresh(roster)
    return roster


def sync_manual_lock(db: Session, roster: Roster, entry: RosterEntry, locked_pairs: List[Dict[str, int]]) -> None:
    roster_id = roster.id
    daily_status = entry.daily_status
    is_locked = entry.is_locked
    override_note = entry.override_note
    existing_lock = db.scalar(
        select(ManualAssignmentLock).where(
            ManualAssignmentLock.roster_id == roster_id,
            ManualAssignmentLock.employee_id == entry.employee_id,
            ManualAssignmentLock.lock_date == entry.work_date,
        )
    )
    if is_locked:
        if existing_lock is None:
            db.add(
                ManualAssignmentLock(
                    workspace_id=roster.workspace_id,
                    roster_id=roster_id,
                    employee_id=entry.employee_id,
                    lock_date=entry.work_date,
                    locked_status=daily_status,
                    locked_brand_process_pairs=locked_pairs,
                    reason=override_note or "Manual lock from Roster Planner",
                )
            )
        else:
            existing_lock.locked_status = daily_status
            existing_lock.locked_brand_process_pairs = locked_pairs
            existing_lock.reason = override_note or existing_lock.reason
    elif existing_lock is not None:
        db.delete(existing_lock)


def update_roster_entry(
    db: Session,
    roster_id: int,
    entry_id: int,
    daily_status: str,
    allocations: List[Dict[str, Any]],
    is_locked: bool,
    override_note: Optional[str],
    expected_version_id: int,
) -> Tuple[RosterEntry, ValidationSummary]:
    roster = lock_editable_roster(db, roster_id)

    entry = db.scalar(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations))
        .where(RosterEntry.id == entry_id, RosterEntry.roster_id == roster_id)
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Roster entry not found")
    if entry.version_id != expected_version_id:
        raise HTTPException(
            status_code=409,
            detail=f"Stale edit detected (expected version {expected_version_id}, current {entry.version_id}). Refresh and retry.",
        )

    entry.allocations.clear()
    db.flush()

    all_cfgs = db.scalars(select(BrandProcessConfig)).all()
    cfg_by_id = {c.id: c for c in all_cfgs}
    cfg_by_bp = {(c.brand_id, c.process_id): c for c in all_cfgs}

    total_units = 0
    locked_pairs = []
    if daily_status == "WORKING":
        seen_cids: Set[int] = set()
        for item in allocations:
            cid = item.get("brand_process_config_id")
            if cid is not None:
                cfg = cfg_by_id.get(int(cid))
            else:
                cfg = cfg_by_bp.get((int(item["brand_id"]), int(item["process_id"])))
            if cfg is None or not cfg.is_active:
                raise HTTPException(422, "Select an active brand-process configuration.")
            if cfg.id in seen_cids:
                raise HTTPException(422, "Remove duplicate process assignments.")
            seen_cids.add(cfg.id)
            total_units += cfg.workload_units
            locked_pairs.append({"brand_process_config_id": cfg.id})
            db.add(
                RosterAllocation(
                    roster_entry_id=entry.id,
                    brand_process_config_id=cfg.id,
                    allocation_source="MANUAL",
                    workload_units=cfg.workload_units,
                )
            )

    old_status = entry.daily_status
    entry.daily_status = daily_status
    entry.total_workload_units = total_units
    entry.is_locked = is_locked
    entry.is_manual_override = True
    entry.override_note = override_note
    entry.version_id += 1

    sync_manual_lock(db, roster, entry, locked_pairs)

    log_audit(
        db,
        roster_id=roster_id,
        workspace_id=roster.workspace_id,
        action_type="MANUAL_ENTRY_EDIT",
        entity_type="RosterEntry",
        entity_id=entry.id,
        details={
            "employee_id": entry.employee_id,
            "work_date": entry.work_date.isoformat(),
            "old_status": old_status,
            "new_status": daily_status,
            "allocations": locked_pairs,
            "is_locked": is_locked,
            "note": override_note,
        },
    )
    db.flush()

    _, summary = validate_roster(db, roster_id)
    entry = db.scalar(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .execution_options(populate_existing=True)
        .where(RosterEntry.id == entry.id)
    )
    return entry, summary


def export_roster_csv(db: Session, roster_id: int) -> str:
    roster = db.scalar(select(Roster).where(Roster.id == roster_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .where(RosterEntry.roster_id == roster_id)
        .order_by(RosterEntry.work_date, RosterEntry.employee_id)
    ).all()

    emp_map = {e.id: e for e in db.scalars(select(Employee)).all()}
    pod_map = {p.id: p for p in db.scalars(select(Pod)).all()}
    brand_map = {b.id: b for b in db.scalars(select(Brand)).all()}
    proc_map = {p.id: p for p in db.scalars(select(Process)).all()}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Roster",
            "Month",
            "Revision",
            "Date",
            "Employee Code",
            "Employee Name",
            "Pod",
            "Shift",
            "Daily Status",
            "Workload Units",
            "Locked",
            "Manual Override",
            "Assignments (Brand:Process [Source])",
        ]
    )
    for ent in entries:
        emp = emp_map.get(ent.employee_id)
        pod = pod_map.get(emp.pod_id) if emp else None
        assign_str = "; ".join(
            f"{brand_map[a.brand_id].name}:{proc_map[a.process_id].code} [{a.allocation_source}]"
            for a in ent.allocations
            if a.brand_process_config and a.brand_id in brand_map and a.process_id in proc_map
        )
        writer.writerow(
            [
                roster.name,
                roster.month,
                roster.revision_number,
                ent.work_date.isoformat(),
                emp.employee_code if emp else ent.employee_id,
                emp.name if emp else "",
                pod.name if pod else "",
                emp.shift_type if emp else "",
                ent.daily_status,
                ent.total_workload_units,
                "YES" if ent.is_locked else "NO",
                "YES" if ent.is_manual_override else "NO",
                assign_str,
            ]
        )
    return buf.getvalue()
