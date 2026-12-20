from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.org import Brand, Process
from app.models.roster import Roster, RosterAllocation, RosterEntry, SchedulingRun
from app.models.rules import BrandProcessConfig, CoverageOverride, EmployeeAbsence
from app.scheduling.solver_service import RosterSolverService
from app.scheduling.types import (
    AbsenceSpec,
    BaselineEntrySpec,
    CalendarConfigSpec,
    ManualLockSpec,
    SolverInput,
)
from app.scheduling.validator_service import EntrySnapshot, IndependentValidatorService
from app.services.draft_service import lock_active_drafts, refresh_drafts
from app.services.roster_service import (
    load_scheduling_context, lock_editable_roster, log_audit, sync_manual_lock, validate_roster,
)


def _date_range(start_d: date, end_d: date) -> List[date]:
    days = []
    cur = start_d
    while cur <= end_d:
        days.append(cur)
        cur += timedelta(days=1)
    return days


def _validate_scenario(db: Session, roster: Roster, scenario: str, params: Dict[str, Any]) -> None:
    """Check input and date bounds before previewing or persisting any change."""
    try:
        if scenario in ("EMPLOYEE_LEAVE", "EMPLOYEE_UNAVAILABLE"):
            start = date.fromisoformat(str(params["start_date"]))
            end = date.fromisoformat(str(params["end_date"]))
        else:
            start = end = date.fromisoformat(str(params["target_date"]))
        if start > end or any(d.isoformat()[:7] != roster.month for d in (start, end)):
            raise HTTPException(422, "Choose a valid date range inside the roster month.")
        if scenario == "INCREASE_STAFFING":
            if not 0 <= int(params["new_min_coverage"]) <= 50:
                raise ValueError
            config_id = db.scalar(select(BrandProcessConfig.id).where(
                BrandProcessConfig.brand_id == int(params["brand_id"]),
                BrandProcessConfig.process_id == int(params["process_id"]),
                BrandProcessConfig.is_active.is_(True),
            ))
            if config_id is None:
                raise HTTPException(422, "Choose a configured process for this brand.")
            return
        if scenario == "WEEKLY_OFF_CHANGE" and params.get("new_status", "WEEKLY_OFF") != "WEEKLY_OFF":
            raise HTTPException(422, "Choose a weekly off for this scenario.")
        if scenario == "WEEKLY_OFF_CHANGE":
            employee_id = int(params["employee_id"])
            if db.scalar(select(EmployeeAbsence.id).where(
                EmployeeAbsence.workspace_id == roster.workspace_id,
                EmployeeAbsence.employee_id == employee_id,
                EmployeeAbsence.status == "APPROVED",
                EmployeeAbsence.start_date <= start, EmployeeAbsence.end_date >= start,
            )):
                raise HTTPException(409, "This day already has an approved absence.")
            if db.scalar(select(RosterEntry.id).where(
                RosterEntry.roster_id == roster.id, RosterEntry.employee_id == employee_id,
                RosterEntry.work_date == start, RosterEntry.is_locked.is_(True),
                RosterEntry.daily_status != "WEEKLY_OFF",
            )):
                raise HTTPException(409, "Unlock this entry before changing its weekly off.")
        keys = ("from_employee_id", "to_employee_id") if scenario == "REASSIGN_EMPLOYEE" else ("employee_id",)
        if scenario == "REASSIGN_EMPLOYEE":
            int(params["brand_id"])
            int(params["process_id"])
        for key in keys:
            if not db.scalar(select(RosterEntry.id).where(
                RosterEntry.roster_id == roster.id, RosterEntry.employee_id == int(params[key]),
                RosterEntry.work_date == start,
            )):
                raise HTTPException(422, "Choose an employee on this roster.")
    except (TypeError, KeyError, ValueError, OverflowError) as exc:
        raise HTTPException(422, "Invalid or missing scenario parameters.") from exc


def simulate_what_if(
    db: Session,
    roster_id: int,
    scenario_type: str,
    params: Dict[str, Any],
    run_partial_repair: bool = True,
) -> Dict[str, Any]:
    roster = db.scalar(select(Roster).where(Roster.id == roster_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    _validate_scenario(db, roster, scenario_type, params)

    (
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
    ) = load_scheduling_context(db, roster.month, workspace_id=roster.workspace_id, roster_id=roster_id)

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .where(RosterEntry.roster_id == roster_id)
    ).all()

    brand_map = {b.id: b.name for b in db.scalars(select(Brand)).all()}
    emp_map = {e.id: e.name for e in emp_specs}
    proc_map = {p.id: p.code for p in db.scalars(select(Process)).all()}
    cfg_by_bp = {(c.brand_id, c.process_id): c for c in cfg_specs}
    cfg_by_id = {c.config_id: c for c in cfg_specs}

    validator = IndependentValidatorService()

    before_snaps = [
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
    before_summary = validator.validate(
        dates=dates,
        employees=emp_specs,
        configs=cfg_specs,
        allocations=alloc_specs,
        absences=absence_specs,
        public_holidays=holiday_set,
        entries=before_snaps,
        pod_rules=pod_rules,
        company_default_rule=company_default,
        trailing_working=trailing_working,
        trailing_off_rest=trailing_off_rest,
    )

    snap_by_ed: Dict[Tuple[int, date], EntrySnapshot] = {
        (s.employee_id, s.work_date): EntrySnapshot(
            employee_id=s.employee_id,
            work_date=s.work_date,
            daily_status=s.daily_status,
            allocations=list(s.allocations),
        )
        for s in before_snaps
    }
    sim_absences = list(absence_specs)
    sim_configs = [
        CalendarConfigSpec(
            config_id=c.config_id,
            brand_id=c.brand_id,
            brand_code=c.brand_code,
            brand_name=c.brand_name,
            brand_pod_id=c.brand_pod_id,
            is_single_resource=c.is_single_resource,
            process_id=c.process_id,
            process_code=c.process_code,
            process_name=c.process_name,
            calendar_type=c.calendar_type,
            active_weekdays=c.active_weekdays,
            min_coverage_default=c.min_coverage_default,
            required_shift_type=c.required_shift_type,
            workload_units=c.workload_units,
            overrides=dict(c.overrides),
        )
        for c in cfg_specs
    ]

    impacted_dates: Set[date] = set()

    if scenario_type in ("EMPLOYEE_LEAVE", "EMPLOYEE_UNAVAILABLE"):
        emp_id = int(params["employee_id"])
        s_date = date.fromisoformat(str(params["start_date"]))
        e_date = date.fromisoformat(str(params["end_date"]))
        ab_type = "PLANNED_LEAVE" if scenario_type == "EMPLOYEE_LEAVE" else "UNAVAILABLE"
        sim_absences.append(AbsenceSpec(employee_id=emp_id, start_date=s_date, end_date=e_date, absence_type=ab_type))
        for d in _date_range(s_date, e_date):
            impacted_dates.add(d)
            if (emp_id, d) in snap_by_ed:
                snap_by_ed[(emp_id, d)].daily_status = ab_type
                snap_by_ed[(emp_id, d)].allocations = []

    elif scenario_type == "INCREASE_STAFFING":
        b_id = int(params["brand_id"])
        p_id = int(params["process_id"])
        t_date = date.fromisoformat(str(params["target_date"]))
        new_min = int(params["new_min_coverage"])
        impacted_dates.add(t_date)
        for cfg in sim_configs:
            if cfg.brand_id == b_id and cfg.process_id == p_id:
                cfg.overrides[t_date] = new_min

    elif scenario_type == "WEEKLY_OFF_CHANGE":
        emp_id = int(params["employee_id"])
        t_date = date.fromisoformat(str(params["target_date"]))
        new_status = str(params.get("new_status", "WEEKLY_OFF"))
        impacted_dates.add(t_date)
        # The requested day off is a constraint, not just a baseline preference.
        lock_specs.append(ManualLockSpec(emp_id, t_date, "WEEKLY_OFF", ()))
        if (emp_id, t_date) in snap_by_ed:
            snap_by_ed[(emp_id, t_date)].daily_status = new_status
            if new_status != "WORKING":
                snap_by_ed[(emp_id, t_date)].allocations = []

    elif scenario_type == "REASSIGN_EMPLOYEE":
        from_id = int(params["from_employee_id"])
        to_id = int(params["to_employee_id"])
        b_id = int(params["brand_id"])
        p_id = int(params["process_id"])
        t_date = date.fromisoformat(str(params["target_date"]))
        impacted_dates.add(t_date)
        cfg = cfg_by_bp.get((b_id, p_id))
        if cfg is None:
            raise HTTPException(status_code=404, detail="Brand-Process configuration not found")
        if (from_id, t_date) in snap_by_ed:
            snap_by_ed[(from_id, t_date)].allocations = [
                a for a in snap_by_ed[(from_id, t_date)].allocations if a[0] != cfg.config_id
            ]
            if not snap_by_ed[(from_id, t_date)].allocations:
                snap_by_ed[(from_id, t_date)].daily_status = "WEEKLY_OFF"
        if (to_id, t_date) in snap_by_ed:
            snap_by_ed[(to_id, t_date)].daily_status = "WORKING"
            if not any(a[0] == cfg.config_id for a in snap_by_ed[(to_id, t_date)].allocations):
                snap_by_ed[(to_id, t_date)].allocations.append(
                    (cfg.config_id, b_id, p_id, "MANUAL", cfg.workload_units)
                )
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported scenario_type: {scenario_type}")

    after_snaps = list(snap_by_ed.values())
    after_summary = validator.validate(
        dates=dates,
        employees=emp_specs,
        configs=sim_configs,
        allocations=alloc_specs,
        absences=sim_absences,
        public_holidays=holiday_set,
        entries=after_snaps,
        pod_rules=pod_rules,
        company_default_rule=company_default,
        trailing_working=trailing_working,
        trailing_off_rest=trailing_off_rest,
    )

    def errors(summary):
        # A partial gap becoming a full gap is still the same demand.
        return {
            (c.conflict_date, c.brand_id, c.process_id, c.employee_id,
             "staffing" if c.conflict_type in ("COVERAGE_GAP", "UNDERSTAFFED_PROCESS") else c.conflict_type): c
            for c in summary.conflicts if c.severity == "ERROR"
        }

    original = errors(before_summary)

    def delta(summary):
        current = errors(summary)

        def describe(c):
            return {
                "date": c.conflict_date.isoformat(), "severity": c.severity, "type": c.conflict_type,
                "brand_id": c.brand_id, "process_id": c.process_id, "employee_id": c.employee_id,
                "explanation": c.explanation, "shortage": c.shortage,
            }

        return {
            "new_conflicts": [describe(c) for key, c in current.items() if key not in original],
            "resolved_conflicts": [describe(c) for key, c in original.items() if key not in current],
            "persisting_error_count": len(original.keys() & current.keys()),
        }

    affected = {int(params["brand_id"])} if "brand_id" in params else set()
    changed_employees = set()

    def track_changes(previous, current):
        old = {(e.employee_id, e.work_date): e for e in previous}
        for entry in current:
            prior = old.get((entry.employee_id, entry.work_date))
            if not prior:
                continue
            removed = {(a[0], a[1]) for a in prior.allocations}
            added = {(a[0], a[1]) for a in entry.allocations}
            if removed != added or prior.daily_status != entry.daily_status:
                changed_employees.add(entry.employee_id)
                affected.update(brand for _, brand in removed ^ added)

    track_changes(before_snaps, after_snaps)
    direct_brands = sorted(brand_map[b] for b in affected if b in brand_map)
    direct_employees = sorted(emp_map[e] for e in changed_employees if e in emp_map)

    repaired_preview = None
    if run_partial_repair and after_summary.error_count > 0:
        frozen_dates = {d for d in dates if d not in impacted_dates}
        baseline = {
            (s.employee_id, s.work_date): BaselineEntrySpec(
                employee_id=s.employee_id,
                work_date=s.work_date,
                daily_status=s.daily_status,
                config_ids=tuple(a[0] for a in s.allocations),
            )
            for s in after_snaps
        }
        repair_input = SolverInput(
            month=roster.month,
            dates=dates,
            employees=emp_specs,
            configs=sim_configs,
            allocations=alloc_specs,
            absences=sim_absences,
            public_holidays=holiday_set,
            pod_rules=pod_rules,
            company_default_rule=company_default,
            locks=lock_specs,
            trailing_working=trailing_working,
            trailing_off_rest=trailing_off_rest,
            baseline_entries=baseline,
            frozen_dates=frozen_dates,
            timeout_seconds=8,
        )
        solver = RosterSolverService()
        repair_out = solver.solve(repair_input)
        if repair_out.entries:
            repaired_snaps = [
                EntrySnapshot(
                    employee_id=e.employee_id,
                    work_date=e.work_date,
                    daily_status=e.daily_status,
                    allocations=[
                        (a.brand_process_config_id, a.brand_id, a.process_id, a.allocation_source, a.workload_units)
                        for a in e.allocations
                    ],
                )
                for e in repair_out.entries
            ]
            # Apply only writes unlocked entries on impacted dates. Preserve
            # the exact frozen snapshots even if the solver normalizes a status.
            locked = {(e.employee_id, e.work_date) for e in entries if e.is_locked}
            repaired_snaps = [
                snap_by_ed[(e.employee_id, e.work_date)]
                if e.work_date in frozen_dates or (e.employee_id, e.work_date) in locked else e
                for e in repaired_snaps
            ]
            track_changes(after_snaps, repaired_snaps)
            rep_summary = validator.validate(
                dates=dates,
                employees=emp_specs,
                configs=sim_configs,
                allocations=alloc_specs,
                absences=sim_absences,
                public_holidays=holiday_set,
                entries=repaired_snaps,
                pod_rules=pod_rules,
                company_default_rule=company_default,
                trailing_working=trailing_working,
                trailing_off_rest=trailing_off_rest,
            )
            changes = []
            for e in repair_out.entries:
                if e.work_date in frozen_dates or (e.employee_id, e.work_date) in locked:
                    continue
                orig = snap_by_ed.get((e.employee_id, e.work_date))
                orig_cids = {a[0] for a in orig.allocations} if orig else set()
                new_cids = {a.brand_process_config_id for a in e.allocations}
                if orig and (orig.daily_status != e.daily_status or orig_cids != new_cids):
                    changes.append(
                        {
                            "employee_id": e.employee_id,
                            "employee_name": emp_map.get(e.employee_id, str(e.employee_id)),
                            "work_date": e.work_date.isoformat(),
                            "old_status": orig.daily_status,
                            "new_status": e.daily_status,
                            "new_allocations": [
                                f"{brand_map.get(cfg_by_id[a.brand_process_config_id].brand_id, '')}:{proc_map.get(cfg_by_id[a.brand_process_config_id].process_id, '')}"
                                for a in e.allocations
                                if a.brand_process_config_id in cfg_by_id
                            ],
                        }
                    )
            repaired_preview = {
                "solver_status": repair_out.solver_status,
                "duration_ms": repair_out.duration_ms,
                **rep_summary.coverage_metrics(),
                **delta(rep_summary),
                "affected_brands": sorted(brand_map[b] for b in affected if b in brand_map),
                "error_count": rep_summary.error_count,
                "warning_count": rep_summary.warning_count,
                "changed_entries_count": len(changes),
                "changes": changes[:25],
                "remaining_conflicts": [
                    {
                        "date": c.conflict_date.isoformat(),
                        "severity": c.severity,
                        "type": c.conflict_type,
                        "explanation": c.explanation,
                    }
                    for c in rep_summary.conflicts[:15]
                ],
            }

    return {
        "roster_id": roster_id,
        "version_id": roster.version_id,
        "scenario_type": scenario_type,
        "before": {
            **before_summary.coverage_metrics(),
            "error_count": before_summary.error_count,
            "warning_count": before_summary.warning_count,
        },
        "after": {
            **after_summary.coverage_metrics(),
            "error_count": after_summary.error_count,
            "warning_count": after_summary.warning_count,
            "affected_brands": direct_brands,
            "affected_employees": direct_employees,
            **delta(after_summary),
        },
        "repaired_preview": repaired_preview,
    }


def apply_what_if_change(
    db: Session,
    roster_id: int,
    scenario_type: str,
    params: Dict[str, Any],
    apply_partial_repair: bool = True,
    expected_version_id: Optional[int] = None,
) -> Dict[str, Any]:
    drafts = []
    if scenario_type != "WEEKLY_OFF_CHANGE":
        target = db.get(Roster, roster_id)
        if target is None:
            raise HTTPException(404, "Roster not found")
        drafts = lock_active_drafts(db, target.workspace_id, target.month)
    roster = lock_editable_roster(db, roster_id)
    if expected_version_id is not None and expected_version_id != roster.version_id:
        raise HTTPException(409, "Roster changed. Run the simulation again.")
    if scenario_type not in ("EMPLOYEE_LEAVE", "EMPLOYEE_UNAVAILABLE", "INCREASE_STAFFING", "WEEKLY_OFF_CHANGE"):
        raise HTTPException(422, "Unsupported scenario for application.")
    _validate_scenario(db, roster, scenario_type, params)

    impacted_dates: Set[date] = set()
    changes = []

    if scenario_type in ("EMPLOYEE_LEAVE", "EMPLOYEE_UNAVAILABLE"):
        start = date.fromisoformat(str(params["start_date"]))
        end = date.fromisoformat(str(params["end_date"]))
        absence = EmployeeAbsence(
            workspace_id=roster.workspace_id,
            employee_id=int(params["employee_id"]),
            start_date=start,
            end_date=end,
            absence_type="PLANNED_LEAVE" if scenario_type == "EMPLOYEE_LEAVE" else "UNAVAILABLE",
            status="APPROVED",
            reason=params.get("reason", "Applied from What-If Simulator"),
        )
        db.add(absence)
        changes.append(absence)
        impacted_dates.update(_date_range(start, end))

    elif scenario_type == "INCREASE_STAFFING":
        b_id = int(params["brand_id"])
        p_id = int(params["process_id"])
        t_date = date.fromisoformat(str(params["target_date"]))
        new_min = int(params["new_min_coverage"])
        impacted_dates.add(t_date)
        cfg = db.scalar(
            select(BrandProcessConfig).where(
                BrandProcessConfig.brand_id == b_id,
                BrandProcessConfig.process_id == p_id,
            )
        )
        if cfg is None:
            raise HTTPException(status_code=404, detail="Brand-process config not found")
        ov = db.scalar(
            select(CoverageOverride).where(
                CoverageOverride.workspace_id == roster.workspace_id,
                CoverageOverride.brand_process_config_id == cfg.id,
                CoverageOverride.override_date == t_date,
            )
        )
        if ov is None:
            db.add(
                CoverageOverride(
                    workspace_id=roster.workspace_id,
                    brand_process_config_id=cfg.id,
                    override_date=t_date,
                    min_coverage=new_min,
                    reason=params.get("reason", "Applied from What-If Simulator"),
                )
            )
        else:
            ov.min_coverage = new_min

    elif scenario_type == "WEEKLY_OFF_CHANGE":
        emp_id = int(params["employee_id"])
        t_date = date.fromisoformat(str(params["target_date"]))
        new_status = str(params.get("new_status", "WEEKLY_OFF"))
        impacted_dates.add(t_date)
        ent = db.scalar(
            select(RosterEntry)
            .options(selectinload(RosterEntry.allocations))
            .where(RosterEntry.roster_id == roster_id, RosterEntry.employee_id == emp_id, RosterEntry.work_date == t_date)
        )
        if ent is None:
            raise HTTPException(404, "Roster entry not found")
        ent.daily_status = new_status
        ent.total_workload_units = 0
        ent.allocations.clear()
        ent.is_locked = True
        ent.is_manual_override = True
        ent.override_note = "Weekly off applied from What-If Simulator"
        ent.version_id += 1
        sync_manual_lock(db, roster, ent, [])

    # Shared leave and staffing changes affect every active revision in the month.
    # Only the selected revision should have its assignments repaired.
    refresh_drafts(db, drafts, changes, defer_validation_id=roster_id)

    if apply_partial_repair and impacted_dates:
        run_partial_repair(db, roster_id=roster_id, target_dates=impacted_dates, commit=False)

    log_audit(
        db,
        roster_id=roster_id,
        workspace_id=roster.workspace_id,
        action_type="APPLY_WHAT_IF",
        entity_type="Roster",
        entity_id=roster_id,
        details={"scenario_type": scenario_type, "params": params, "apply_partial_repair": apply_partial_repair},
    )
    updated_roster, summary = validate_roster(db, roster_id)
    return {
        "roster_id": updated_roster.id,
        "status": updated_roster.status,
        "summary_metrics": updated_roster.summary_metrics,
        "error_count": summary.error_count,
        "warning_count": summary.warning_count,
    }


def run_partial_repair(
    db: Session,
    roster_id: int,
    target_dates: Optional[Set[date]] = None,
    *, commit: bool = True,
) -> Dict[str, Any]:
    roster = lock_editable_roster(db, roster_id)

    (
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
    ) = load_scheduling_context(db, roster.month, workspace_id=roster.workspace_id, roster_id=roster_id)

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations))
        .execution_options(populate_existing=True)
        .where(RosterEntry.roster_id == roster_id)
    ).all()

    baseline = {
        (e.employee_id, e.work_date): BaselineEntrySpec(
            employee_id=e.employee_id,
            work_date=e.work_date,
            daily_status=e.daily_status,
            config_ids=tuple(a.brand_process_config_id for a in e.allocations),
        )
        for e in entries
    }

    if not target_dates:
        _, pre_summary = validate_roster(db, roster_id, update_status=False, commit=False)
        target_dates = {c.conflict_date for c in pre_summary.conflicts if c.severity == "ERROR"}
        if not target_dates:
            return {"status": "NO_REPAIR_NEEDED", "changed_entries": 0, "error_count": 0,
                    **pre_summary.coverage_metrics()}

    frozen_dates = {d for d in dates if d not in target_dates}

    solver = RosterSolverService()
    out = solver.solve(
        SolverInput(
            month=roster.month,
            dates=dates,
            employees=emp_specs,
            configs=cfg_specs,
            allocations=alloc_specs,
            absences=absence_specs,
            public_holidays=holiday_set,
            pod_rules=pod_rules,
            company_default_rule=company_default,
            locks=lock_specs,
            trailing_working=trailing_working,
            trailing_off_rest=trailing_off_rest,
            baseline_entries=baseline,
            frozen_dates=frozen_dates,
            timeout_seconds=10,
        )
    )

    if not out.entries:
        raise HTTPException(status_code=422, detail=f"Partial repair could not solve: {out.solver_status}")

    entry_map = {(e.employee_id, e.work_date): e for e in entries}
    changed_count = 0

    for item in out.entries:
        if item.work_date in frozen_dates:
            continue
        ent = entry_map.get((item.employee_id, item.work_date))
        if ent is None or ent.is_locked:
            continue
        old_cids = {a.brand_process_config_id for a in ent.allocations}
        new_cids = {a.brand_process_config_id for a in item.allocations}
        if ent.daily_status != item.daily_status or old_cids != new_cids:
            changed_count += 1
            ent.daily_status = item.daily_status
            ent.total_workload_units = item.total_workload_units
            ent.version_id += 1
            ent.allocations.clear()
            db.flush()
            for new_al in item.allocations:
                db.add(
                    RosterAllocation(
                        roster_entry_id=ent.id,
                        brand_process_config_id=new_al.brand_process_config_id,
                        allocation_source=new_al.allocation_source,
                        workload_units=new_al.workload_units,
                    )
                )

    db.add(
        SchedulingRun(
            roster_id=roster.id,
            run_type="PARTIAL_REPAIR",
            solver_status=out.solver_status,
            duration_ms=out.duration_ms,
            objective_value=out.objective_value,
            parameters={"target_dates": [d.isoformat() for d in sorted(target_dates)]},
            notes=f"Localized partial repair updated {changed_count} entries. {out.notes}",
        )
    )
    log_audit(
        db,
        roster_id=roster_id,
        workspace_id=roster.workspace_id,
        action_type="PARTIAL_REPAIR",
        entity_type="Roster",
        entity_id=roster_id,
        details={"changed_entries": changed_count, "target_dates": [d.isoformat() for d in sorted(target_dates)]},
    )
    db.flush()
    _, summary = validate_roster(db, roster_id, commit=commit)
    return {
        "status": out.solver_status,
        "duration_ms": out.duration_ms,
        "changed_entries": changed_count,
        **summary.coverage_metrics(),
        "error_count": summary.error_count,
        "warning_count": summary.warning_count,
    }
