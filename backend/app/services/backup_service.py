from collections import defaultdict
from datetime import date
from typing import Any, Dict, List, Set, Tuple

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.org import Brand, Employee, Pod, Process
from app.models.roster import ManualAssignmentLock, Roster, RosterAllocation, RosterConflict, RosterEntry
from app.models.rules import BrandProcessConfig
from app.scheduling.calendar_service import is_shift_compatible
from app.scheduling.policy_resolver import resolve_employee_policy
from app.services.roster_service import evaluate_roster, load_scheduling_context, lock_editable_roster, log_audit, validate_roster


def recommend_backups(
    db: Session,
    roster_id: int,
    target_date: date,
    brand_id: int,
    process_id: int,
    *,
    candidate_id: int | None = None,
) -> Dict[str, Any]:
    roster = db.scalar(select(Roster).where(Roster.id == roster_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")

    cfg = db.scalar(
        select(BrandProcessConfig)
        .options(selectinload(BrandProcessConfig.brand), selectinload(BrandProcessConfig.process))
        .where(BrandProcessConfig.brand_id == brand_id, BrandProcessConfig.process_id == process_id)
    )
    if cfg is None:
        raise HTTPException(status_code=404, detail="Brand-Process configuration not found")

    (
        dates,
        emp_specs,
        _,
        alloc_specs,
        absence_specs,
        _,
        _,
        trailing_working,
        trailing_off_rest,
        pod_rules,
        company_default,
    ) = load_scheduling_context(db, roster.month, workspace_id=roster.workspace_id, roster_id=roster_id)
    if target_date not in dates:
        raise HTTPException(422, "Backup date must fall within the roster month.")
    emp_spec_map = {e.id: e for e in emp_specs}
    pod_map = {p.id: p.name for p in db.scalars(select(Pod)).all()}
    brand_map = {b.id: b.name for b in db.scalars(select(Brand)).all()}
    proc_map = {p.id: p.code for p in db.scalars(select(Process)).all()}

    all_entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .where(RosterEntry.roster_id == roster_id)
    ).all()
    entry_by_ed: Dict[Tuple[int, date], RosterEntry] = {(e.employee_id, e.work_date): e for e in all_entries}

    absent_emps_on_date: Set[int] = set()
    for ab in absence_specs:
        if ab.start_date <= target_date <= ab.end_date:
            absent_emps_on_date.add(ab.employee_id)

    backup_count_by_emp: Dict[int, int] = defaultdict(int)
    for ent in all_entries:
        if any(a.allocation_source == "BACKUP" for a in ent.allocations):
            backup_count_by_emp[ent.employee_id] += 1

    exact_alloc_role = {
        al.employee_id: al.allocation_role for al in alloc_specs
        if al.brand_process_config_id == cfg.id
    }

    candidates: List[Dict[str, Any]] = []
    eliminated: List[Dict[str, str]] = []

    for e_id, emp in emp_spec_map.items():
        if e_id not in exact_alloc_role or (candidate_id is not None and e_id != candidate_id):
            continue
        policy = resolve_employee_policy(emp, pod_rules, company_default)

        if e_id in absent_emps_on_date:
            eliminated.append({"employee_name": emp.name, "reason": "Approved leave / unavailability on target date"})
            continue

        if not is_shift_compatible(emp.shift_type, cfg.required_shift_type):
            eliminated.append(
                {"employee_name": emp.name, "reason": f"Shift {emp.shift_type} incompatible with {cfg.required_shift_type}"}
            )
            continue

        ent = entry_by_ed.get((e_id, target_date))
        if ent is not None and ent.is_locked and ent.daily_status != "WORKING":
            eliminated.append({"employee_name": emp.name, "reason": f"Manually locked to {ent.daily_status}"})
            continue

        if ent is not None and ent.daily_status == "WORKING":
            if any(a.brand_process_config_id == cfg.id for a in ent.allocations):
                eliminated.append({"employee_name": emp.name, "reason": "Already assigned to this brand & process"})
                continue

        if policy.enforce_fixed_off and emp.fixed_off_day is not None and target_date.weekday() == emp.fixed_off_day:
            eliminated.append({"employee_name": emp.name, "reason": "Mandatory fixed weekly-off day"})
            continue

        current_units = sum(a.workload_units for a in ent.allocations) if ent else 0
        current_brands = (
            {a.brand_process_config.brand_id for a in ent.allocations if a.brand_process_config}
            if (ent and ent.daily_status == "WORKING")
            else set()
        )
        projected_units = current_units + cfg.workload_units
        projected_brands = current_brands | {brand_id}

        if projected_units > emp.max_daily_workload_units:
            eliminated.append(
                {
                    "employee_name": emp.name,
                    "reason": f"Exceeds workload capacity ({projected_units}/{emp.max_daily_workload_units} units)",
                }
            )
            continue
        if len(projected_brands) > emp.max_brands_per_day:
            eliminated.append(
                {
                    "employee_name": emp.name,
                    "reason": f"Exceeds max distinct brands/day ({len(projected_brands)}/{emp.max_brands_per_day})",
                }
            )
            continue

        additional_conflicts: List[str] = []
        was_working = ent is not None and ent.daily_status == "WORKING"
        if not was_working:
            t_seq = trailing_working.get(e_id, [])
            t_rest = trailing_off_rest.get(e_id, [not w for w in t_seq])
            m_seq = [
                (
                    True
                    if d == target_date
                    else (entry_by_ed.get((e_id, d)) is not None and entry_by_ed[(e_id, d)].daily_status == "WORKING")
                )
                for d in dates
            ]
            m_rest = [
                (
                    False
                    if d == target_date
                    else (
                        entry_by_ed.get((e_id, d)) is not None
                        and entry_by_ed[(e_id, d)].daily_status
                        in ("WEEKLY_OFF", "PLANNED_LEAVE", "COMP_OFF", "PUBLIC_HOLIDAY_OFF", "UNAVAILABLE")
                    )
                )
                for d in dates
            ]
            combined_w = t_seq + m_seq
            combined_r = t_rest + m_rest

            streak = 0
            max_streak = 0
            target = len(t_seq) + dates.index(target_date)
            for idx, w in enumerate(combined_w):
                streak = streak + 1 if w else 0
                if idx >= target and idx - streak < target:
                    max_streak = max(max_streak, streak)
            if max_streak > policy.max_consecutive_working_days:
                eliminated.append(
                    {
                        "employee_name": emp.name,
                        "reason": f"Would create {max_streak} consecutive working days (limit {policy.max_consecutive_working_days})",
                    }
                )
                continue

            if len(combined_r) >= 7:
                violates_wo = any(
                    sum(combined_r[s : s + 7]) < policy.weekly_off_count
                    or sum(combined_w[s : s + 7]) > policy.max_working_days_per_week
                    for s in range(max(0, target - 6), min(target + 1, len(combined_r) - 6))
                )
                if violates_wo:
                    eliminated.append(
                        {
                            "employee_name": emp.name,
                            "reason": "Would violate mandatory weekly-off quota in 7-day window",
                        }
                    )
                    continue

        role_lbl = exact_alloc_role[e_id]
        score = 45 if role_lbl in ("PRIMARY", "SHARED") else 35
        reasons = [f"Authorized {role_lbl.lower()} allocation for {cfg.brand.name} {cfg.process.code}"]

        if emp.pod_id == cfg.brand.pod_id:
            score += 25
            reasons.append(f"Same pod ({pod_map.get(emp.pod_id, emp.pod_id)})")

        free_units = emp.max_daily_workload_units - projected_units
        score += free_units * 2
        reasons.append(f"Remaining capacity after assignment: {free_units} units")

        recent_bk = backup_count_by_emp.get(e_id, 0)
        score += max(0, 20 - recent_bk * 3)
        reasons.append(f"Recent backup load this month: {recent_bk} day(s)")

        if target_date.weekday() in emp.preferred_off_days:
            score -= 12
            additional_conflicts.append("Overrides employee preferred weekly-off day (soft warning)")
        else:
            score += 15
            reasons.append("Compatible with employee weekly-off preferences")

        if ent and ent.daily_status == "STANDBY":
            reasons.append("Currently on STANDBY relief duty — ready for immediate dispatch")
        elif not was_working:
            reasons.append("Currently off on this day — available to step in")

        existing_assigns = [
            f"{brand_map.get(a.brand_id, a.brand_id)}:{proc_map.get(a.process_id, a.process_id)}"
            for a in (ent.allocations if (ent and ent.daily_status == "WORKING") else [])
            if a.brand_process_config is not None
        ]

        candidates.append(
            {
                "employee_id": e_id,
                "employee_code": emp.employee_code,
                "name": emp.name,
                "pod_name": pod_map.get(emp.pod_id, f"Pod {emp.pod_id}"),
                "employee_type": emp.employee_type,
                "score": score,
                "reasons": reasons,
                "existing_workload_units": current_units,
                "projected_workload_units": projected_units,
                "max_daily_workload_units": emp.max_daily_workload_units,
                "affected_assignments": existing_assigns,
                "additional_conflicts": additional_conflicts,
                "coverage_improvement": f"+1 agent on {cfg.brand.name} ({cfg.process.code})",
            }
        )

    candidates.sort(key=lambda c: (-c["score"], c["projected_workload_units"], c["employee_id"]))
    return {
        "brand_id": brand_id,
        "brand_name": cfg.brand.name,
        "process_id": process_id,
        "process_code": cfg.process.code,
        "target_date": target_date.isoformat(),
        "candidates": candidates[:8],
        "eliminated_count": len(eliminated),
        "eliminated_sample": eliminated[:6],
    }


def apply_backup_replacement(
    db: Session,
    roster_id: int,
    target_date: date,
    brand_id: int,
    process_id: int,
    candidate_employee_id: int,
    lock_assignment: bool = True,
    conflict_id: int | None = None,
    expected_version_id: int | None = None,
) -> Dict[str, Any]:
    roster = lock_editable_roster(db, roster_id)

    cfg = db.scalar(
        select(BrandProcessConfig).where(
            BrandProcessConfig.brand_id == brand_id,
            BrandProcessConfig.process_id == process_id,
        )
    )
    if cfg is None:
        raise HTTPException(status_code=404, detail="Brand-Process config not found")

    emp = db.scalar(select(Employee).where(Employee.id == candidate_employee_id, Employee.is_active.is_(True)))
    if emp is None:
        raise HTTPException(status_code=404, detail="Candidate employee not found")

    if target_date.strftime("%Y-%m") != roster.month:
        raise HTTPException(status_code=422, detail="Backup date must fall within the roster month.")

    # Recheck eligibility before changing authorizations, entries or manual locks.
    eligibility = recommend_backups(
        db, roster_id, target_date, brand_id, process_id, candidate_id=candidate_employee_id,
    )
    if not eligibility["candidates"]:
        rejected = eligibility["eliminated_sample"]
        reason = rejected[0]["reason"] if rejected else "Employee is not eligible for this process"
        raise HTTPException(status_code=409, detail=f"{reason}. Refresh backup recommendations.")

    def matches(c):
        return (c.conflict_date == target_date and c.brand_id == brand_id
                and c.process_id == process_id and c.severity == "ERROR"
                and c.conflict_type in ("COVERAGE_GAP", "UNDERSTAFFED_PROCESS")
                and (c.shortage or 0) > 0)

    if expected_version_id is not None and roster.version_id != expected_version_id:
        raise HTTPException(409, "Roster changed. Refresh recommendations.")
    if conflict_id is not None:
        row = db.get(RosterConflict, conflict_id)
        if not row or row.roster_id != roster_id or row.is_resolved or not matches(row):
            raise HTTPException(409, "Conflict changed. Refresh recommendations.")
    if not any(matches(c) for c in evaluate_roster(db, roster).conflicts):
        raise HTTPException(409, "No current staffing gap for this process and date.")

    entry = db.scalar(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations))
        .where(
            RosterEntry.roster_id == roster_id,
            RosterEntry.employee_id == candidate_employee_id,
            RosterEntry.work_date == target_date,
        )
    )
    if entry is None:
        entry = RosterEntry(
            roster_id=roster_id,
            work_date=target_date,
            employee_id=candidate_employee_id,
            daily_status="WORKING",
            total_workload_units=0,
            is_locked=lock_assignment,
            is_manual_override=True,
            override_note="Assigned via Backup Recommendation",
        )
        db.add(entry)
        db.flush()
    else:
        entry.daily_status = "WORKING"
        entry.is_locked = lock_assignment
        entry.is_manual_override = True
        entry.override_note = "Assigned via Backup Recommendation"
        entry.version_id += 1

    existing_cfgs = {a.brand_process_config_id for a in entry.allocations}
    if cfg.id not in existing_cfgs:
        db.add(
            RosterAllocation(
                roster_entry_id=entry.id,
                brand_process_config_id=cfg.id,
                allocation_source="BACKUP",
                workload_units=cfg.workload_units,
            )
        )
        db.flush()
        db.refresh(entry)

    entry.total_workload_units = sum(a.workload_units for a in entry.allocations)

    if lock_assignment:
        pairs = [{"brand_process_config_id": a.brand_process_config_id} for a in entry.allocations]
        lk = db.scalar(
            select(ManualAssignmentLock).where(
                ManualAssignmentLock.roster_id == roster_id,
                ManualAssignmentLock.employee_id == candidate_employee_id,
                ManualAssignmentLock.lock_date == target_date,
            )
        )
        if lk is None:
            db.add(
                ManualAssignmentLock(
                    workspace_id=roster.workspace_id,
                    roster_id=roster_id,
                    employee_id=candidate_employee_id,
                    lock_date=target_date,
                    locked_status="WORKING",
                    locked_brand_process_pairs=pairs,
                    reason="Backup replacement lock",
                )
            )
        else:
            lk.locked_status = "WORKING"
            lk.locked_brand_process_pairs = pairs

    log_audit(
        db,
        roster_id=roster_id,
        workspace_id=roster.workspace_id,
        action_type="APPLY_BACKUP_REPLACEMENT",
        entity_type="RosterEntry",
        entity_id=entry.id,
        details={
            "employee_id": candidate_employee_id,
            "target_date": target_date.isoformat(),
            "brand_process_config_id": cfg.id,
            "brand_id": brand_id,
            "process_id": process_id,
        },
    )
    db.flush()

    updated_roster, summary = validate_roster(db, roster_id)
    return {
        "roster_id": updated_roster.id,
        "status": updated_roster.status,
        "summary_metrics": updated_roster.summary_metrics,
        "error_count": summary.error_count,
        "warning_count": summary.warning_count,
    }
