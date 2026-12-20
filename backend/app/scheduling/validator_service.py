from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.scheduling.calendar_service import is_shift_compatible, required_staffing_on_date
from app.scheduling.policy_resolver import resolve_employee_policy
from app.scheduling.types import (
    AbsenceSpec,
    AllocationSpec,
    CalendarConfigSpec,
    EmployeeSpec,
    WeeklyOffPolicySpec,
)


@dataclass
class EntrySnapshot:
    employee_id: int
    work_date: date
    daily_status: str
    allocations: List[Tuple[int, int, int, str, int]]  # (config_id, brand_id, process_id, source, units)


@dataclass
class ValidationConflictItem:
    conflict_date: date
    severity: str  # ERROR | WARNING
    conflict_type: str
    brand_id: Optional[int]
    process_id: Optional[int]
    employee_id: Optional[int]
    expected_staffing: Optional[int]
    actual_staffing: Optional[int]
    shortage: Optional[int]
    explanation: str
    recommended_actions: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ValidationSummary:
    conflicts: List[ValidationConflictItem]
    error_count: int
    warning_count: int
    total_required_slots: int
    covered_slots: int
    coverage_percentage: float
    is_publishable: bool
    required_process_days: int
    covered_process_days: int
    eligible_staffing: Dict[Tuple[int, date], int] = field(default_factory=dict)

    def coverage_metrics(self) -> Dict[str, Any]:
        return {
            "coverage_percentage": self.coverage_percentage,
            "staffing_slot_coverage_percentage": self.coverage_percentage,
            "missing_slots": self.total_required_slots - self.covered_slots,
            "covered_slots": self.covered_slots,
            "total_required_slots": self.total_required_slots,
            "covered_process_days": self.covered_process_days,
            "required_process_days": self.required_process_days,
            "process_day_coverage_percentage": percentage(self.covered_process_days, self.required_process_days),
        }


def percentage(met: int, required: int) -> float:
    return round(100 * met / required, 2) if required else 100.0


class IndependentValidatorService:
    """
    Deterministic validation engine that verifies persisted or simulated rosters
    completely independently of solver output flags, using the shared policy_resolver.
    """

    def validate(
        self,
        dates: List[date],
        employees: List[EmployeeSpec],
        configs: List[CalendarConfigSpec],
        allocations: List[AllocationSpec],
        absences: List[AbsenceSpec],
        public_holidays: Set[date],
        entries: List[EntrySnapshot],
        pod_rules: Optional[Dict[int, WeeklyOffPolicySpec]] = None,
        company_default_rule: Optional[WeeklyOffPolicySpec] = None,
        trailing_working: Optional[Dict[int, List[bool]]] = None,
        trailing_off_rest: Optional[Dict[int, List[bool]]] = None,
    ) -> ValidationSummary:
        conflicts: List[ValidationConflictItem] = []
        pod_rules = pod_rules or {}
        trailing_working = trailing_working or {}
        trailing_off_rest = trailing_off_rest or {}

        emp_map = {e.id: e for e in employees if e.is_active}
        cfg_map = {c.config_id: c for c in configs}
        authorized_set = {(a.employee_id, a.brand_process_config_id) for a in allocations}

        entry_by_ed: Dict[Tuple[int, date], EntrySnapshot] = {(e.employee_id, e.work_date): e for e in entries}
        absence_by_ed: Dict[Tuple[int, date], AbsenceSpec] = {}
        for ab in absences:
            for d in dates:
                if ab.start_date <= d <= ab.end_date:
                    absence_by_ed[(ab.employee_id, d)] = ab

        cfg_coverage: Dict[Tuple[int, date], int] = defaultdict(int)

        for e_id, emp in emp_map.items():
            policy = resolve_employee_policy(emp, pod_rules, company_default_rule)
            t_work = trailing_working.get(e_id, [])
            t_rest = trailing_off_rest.get(e_id, [not w for w in t_work])
            m_work: List[bool] = []
            m_rest: List[bool] = []

            for d in dates:
                snap = entry_by_ed.get((e_id, d))
                is_working = snap is not None and snap.daily_status == "WORKING"
                # STANDBY counts as neither active WORKING shift nor WEEKLY_OFF rest!
                is_rest = snap is not None and snap.daily_status in (
                    "WEEKLY_OFF",
                    "PLANNED_LEAVE",
                    "COMP_OFF",
                    "PUBLIC_HOLIDAY_OFF",
                    "UNAVAILABLE",
                )
                m_work.append(is_working)
                m_rest.append(is_rest)

                if snap is None:
                    continue

                if snap.daily_status == "WORKING":
                    if (e_id, d) in absence_by_ed:
                        ab = absence_by_ed[(e_id, d)]
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=d,
                                severity="ERROR",
                                conflict_type="LEAVE_CONFLICT",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=None,
                                actual_staffing=None,
                                shortage=None,
                                explanation=(
                                    f"{emp.name} is scheduled as WORKING on {d} despite an approved "
                                    f"{ab.absence_type.replace('_', ' ').lower()}."
                                ),
                                recommended_actions=[
                                    {"action": "SET_ABSENCE_STATUS", "label": f"Mark {emp.name} as {ab.absence_type}"},
                                    {"action": "FIND_BACKUP", "label": "Find replacement coverage"},
                                ],
                            )
                        )

                    if policy.enforce_fixed_off and emp.fixed_off_day is not None and d.weekday() == emp.fixed_off_day:
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=d,
                                severity="ERROR",
                                conflict_type="WEEKLY_OFF_VIOLATION",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=None,
                                actual_staffing=None,
                                shortage=None,
                                explanation=f"{emp.name} is scheduled on their mandatory fixed weekly-off day ({d}).",
                                recommended_actions=[{"action": "RESTORE_WEEKLY_OFF", "label": "Restore weekly off & reassign"}],
                            )
                        )

                    if emp.preferred_off_days and d.weekday() in emp.preferred_off_days:
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=d,
                                severity="WARNING",
                                conflict_type="PREFERENCE_VIOLATION",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=None,
                                actual_staffing=None,
                                shortage=None,
                                explanation=f"{emp.name} is scheduled on a preferred weekly-off day ({d}) to maintain coverage.",
                                recommended_actions=[{"action": "SWAP_OFF_DAY", "label": "Swap weekly off if backup available"}],
                            )
                        )

                    seen_cfgs: Set[int] = set()
                    distinct_brands: Set[int] = set()
                    total_units = 0

                    if not snap.allocations:
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=d,
                                severity="WARNING",
                                conflict_type="IDLE_WORKING_DAY",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=None,
                                actual_staffing=None,
                                shortage=None,
                                explanation=f"{emp.name} is marked WORKING on {d} with zero brand-process assignments.",
                                recommended_actions=[{"action": "SET_WEEKLY_OFF", "label": "Convert to Weekly Off / Standby"}],
                            )
                        )

                    for c_id, b_id, p_id, source, units in snap.allocations:
                        if c_id in seen_cfgs:
                            conflicts.append(
                                ValidationConflictItem(
                                    conflict_date=d,
                                    severity="ERROR",
                                    conflict_type="DUPLICATE_ASSIGNMENT",
                                    brand_id=b_id,
                                    process_id=p_id,
                                    employee_id=e_id,
                                    expected_staffing=None,
                                    actual_staffing=None,
                                    shortage=None,
                                    explanation=f"{emp.name} has duplicate assignment on {d} for config #{c_id}.",
                                    recommended_actions=[{"action": "REMOVE_DUPLICATE", "label": "Deduplicate allocation"}],
                                )
                            )
                            continue
                        seen_cfgs.add(c_id)
                        distinct_brands.add(b_id)
                        cfg = cfg_map.get(c_id)
                        eff_units = cfg.workload_units if cfg else units
                        total_units += eff_units
                        if (
                            cfg is not None
                            and (e_id, c_id) in authorized_set
                            and (e_id, d) not in absence_by_ed
                            and is_shift_compatible(emp.shift_type, cfg.required_shift_type)
                            and not (policy.enforce_fixed_off and emp.fixed_off_day == d.weekday())
                        ):
                            cfg_coverage[(c_id, d)] += 1

                        if (e_id, c_id) not in authorized_set:
                            conflicts.append(
                                ValidationConflictItem(
                                    conflict_date=d,
                                    severity="ERROR",
                                    conflict_type="UNAUTHORIZED_ALLOCATION",
                                    brand_id=b_id,
                                    process_id=p_id,
                                    employee_id=e_id,
                                    expected_staffing=None,
                                    actual_staffing=None,
                                    shortage=None,
                                    explanation=(
                                        f"{emp.name} is not allocated/trained for "
                                        f"{cfg.brand_name if cfg else b_id} ({cfg.process_code if cfg else p_id})."
                                    ),
                                    recommended_actions=[{"action": "REASSIGN_AUTHORIZED", "label": "Assign an authorized primary or backup employee"}],
                                )
                            )

                        if cfg is not None:
                            if not is_shift_compatible(emp.shift_type, cfg.required_shift_type):
                                conflicts.append(
                                    ValidationConflictItem(
                                        conflict_date=d,
                                        severity="ERROR",
                                        conflict_type="INCOMPATIBLE_SHIFT",
                                        brand_id=b_id,
                                        process_id=p_id,
                                        employee_id=e_id,
                                        expected_staffing=None,
                                        actual_staffing=None,
                                        shortage=None,
                                        explanation=(
                                            f"{emp.name} ({emp.shift_type} shift) is incompatible with "
                                            f"{cfg.brand_name} {cfg.process_code} ({cfg.required_shift_type} shift)."
                                        ),
                                        recommended_actions=[{"action": "FIND_BACKUP", "label": "Replace with shift-compatible employee"}],
                                    )
                                )
                            operating, req_cnt = required_staffing_on_date(cfg, d, public_holidays)
                            if not operating or req_cnt == 0:
                                conflicts.append(
                                    ValidationConflictItem(
                                        conflict_date=d,
                                        severity="WARNING",
                                        conflict_type="CLOSED_PROCESS_ASSIGNMENT",
                                        brand_id=b_id,
                                        process_id=p_id,
                                        employee_id=e_id,
                                        expected_staffing=0,
                                        actual_staffing=1,
                                        shortage=0,
                                        explanation=f"{emp.name} is assigned to {cfg.brand_name} {cfg.process_code} on {d}, which is closed on its operating calendar.",
                                        recommended_actions=[{"action": "REMOVE_ALLOCATION", "label": "Remove unnecessary closed-day assignment"}],
                                    )
                                )

                    if total_units > emp.max_daily_workload_units or len(distinct_brands) > emp.max_brands_per_day:
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=d,
                                severity="ERROR",
                                conflict_type="EMPLOYEE_OVERLOAD",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=emp.max_daily_workload_units,
                                actual_staffing=total_units,
                                shortage=None,
                                explanation=(
                                    f"{emp.name} exceeds daily limits on {d}: "
                                    f"{total_units}/{emp.max_daily_workload_units} workload units, "
                                    f"{len(distinct_brands)}/{emp.max_brands_per_day} brands."
                                ),
                                recommended_actions=[{"action": "OFFLOAD_BRAND", "label": "Offload secondary brand to a relief agent"}],
                            )
                        )

            combined_work = t_work + m_work
            combined_rest = t_rest + m_rest
            t_len = len(t_work)

            if len(combined_rest) >= 7:
                reported_wo_dates: Set[date] = set()
                for start in range(0, len(combined_rest) - 6):
                    if start + 7 <= t_len:
                        continue
                    rest_in_7 = sum(combined_rest[start : start + 7])
                    work_in_7 = sum(combined_work[start : start + 7])
                    if rest_in_7 < policy.weekly_off_count or work_in_7 > policy.max_working_days_per_week:
                        end_month_idx = start + 6 - t_len
                        if 0 <= end_month_idx < len(dates):
                            c_date = dates[end_month_idx]
                            if c_date not in reported_wo_dates:
                                reported_wo_dates.add(c_date)
                                conflicts.append(
                                    ValidationConflictItem(
                                        conflict_date=c_date,
                                        severity="ERROR",
                                        conflict_type="WEEKLY_OFF_VIOLATION",
                                        brand_id=None,
                                        process_id=None,
                                        employee_id=e_id,
                                        expected_staffing=policy.weekly_off_count,
                                        actual_staffing=rest_in_7,
                                        shortage=None,
                                        explanation=(
                                            f"{emp.name} receives {rest_in_7} rest day(s) / works {work_in_7} day(s) "
                                            f"in the 7-day window ending {c_date} (policy: min {policy.weekly_off_count} off, max {policy.max_working_days_per_week} working)."
                                        ),
                                        recommended_actions=[{"action": "GRANT_WEEKLY_OFF", "label": "Schedule a weekly off with backup coverage"}],
                                    )
                                )

            streak = 0
            for idx, working in enumerate(combined_work):
                if working:
                    streak += 1
                    if idx >= t_len and streak > policy.max_consecutive_working_days:
                        c_date = dates[idx - t_len]
                        conflicts.append(
                            ValidationConflictItem(
                                conflict_date=c_date,
                                severity="ERROR",
                                conflict_type="CONSECUTIVE_DAYS_EXCEEDED",
                                brand_id=None,
                                process_id=None,
                                employee_id=e_id,
                                expected_staffing=policy.max_consecutive_working_days,
                                actual_staffing=streak,
                                shortage=None,
                                explanation=f"{emp.name} works {streak} consecutive days ending {c_date} (limit {policy.max_consecutive_working_days}).",
                                recommended_actions=[{"action": "INSERT_OFF_DAY", "label": "Insert weekly off to break streak"}],
                            )
                        )
                else:
                    streak = 0

        # Capped coverage calculation: satisfied_slots = sum(min(actual, req)) / sum(req)
        total_required_slots = 0
        covered_slots = 0
        required_days = covered_days = 0
        gap_by_emp_day: Dict[Tuple[int, date], List[Tuple[int, str]]] = defaultdict(list)

        primary_by_cfg: Dict[int, List[int]] = defaultdict(list)
        for al in allocations:
            if al.employee_id in emp_map and al.allocation_role in ("PRIMARY", "SHARED"):
                primary_by_cfg[al.brand_process_config_id].append(al.employee_id)

        for c_id, cfg in cfg_map.items():
            for d in dates:
                operating, req = required_staffing_on_date(cfg, d, public_holidays)
                if not operating or req <= 0:
                    continue
                actual = cfg_coverage.get((c_id, d), 0)
                required_days += 1
                covered_days += int(actual >= req)
                total_required_slots += req
                covered_slots += min(actual, req)

                if actual < req:
                    shortage = req - actual
                    c_type = "COVERAGE_GAP" if actual == 0 else "UNDERSTAFFED_PROCESS"
                    prim_ids = primary_by_cfg.get(c_id, [])
                    absent_reasons: List[str] = []
                    for pe_id in prim_ids:
                        snap = entry_by_ed.get((pe_id, d))
                        if snap and snap.daily_status != "WORKING":
                            pe_name = emp_map[pe_id].name if pe_id in emp_map else f"Emp#{pe_id}"
                            absent_reasons.append(f"{pe_name} ({snap.daily_status.replace('_', ' ').lower()})")
                            gap_by_emp_day[(pe_id, d)].append((cfg.brand_id, f"{cfg.brand_name} {cfg.process_code}"))

                    root_note = (
                        f" Primary resource(s) unavailable: {', '.join(absent_reasons)}."
                        if absent_reasons
                        else " No primary resource scheduled."
                    )
                    conflicts.append(
                        ValidationConflictItem(
                            conflict_date=d,
                            severity="ERROR",
                            conflict_type=c_type,
                            brand_id=cfg.brand_id,
                            process_id=cfg.process_id,
                            employee_id=prim_ids[0] if len(prim_ids) == 1 else None,
                            expected_staffing=req,
                            actual_staffing=actual,
                            shortage=shortage,
                            explanation=(
                                f"{cfg.brand_name} — {cfg.process_name} requires {req} agent(s) on {d}, "
                                f"but only {actual} assigned (shortage: {shortage}).{root_note}"
                            ),
                            recommended_actions=[
                                {"action": "RECOMMEND_BACKUP", "label": "View ranked backup candidates"},
                                {"action": "PARTIAL_REPAIR", "label": "Run localized partial repair"},
                            ],
                        )
                    )

        for (pe_id, d), impacted_bps in gap_by_emp_day.items():
            unique_brands = {b_id_item for b_id_item, _ in impacted_bps}
            labels = [lbl for _, lbl in impacted_bps]
            if len(unique_brands) >= 2 and pe_id in emp_map:
                conflicts.append(
                    ValidationConflictItem(
                        conflict_date=d,
                        severity="ERROR",
                        conflict_type="MULTI_BRAND_RIPPLE",
                        brand_id=None,
                        process_id=None,
                        employee_id=pe_id,
                        expected_staffing=len(impacted_bps),
                        actual_staffing=0,
                        shortage=len(impacted_bps),
                        explanation=(
                            f"Unavailability of {emp_map[pe_id].name} on {d} causes a multi-brand ripple "
                            f"across {len(unique_brands)} brands ({len(impacted_bps)} slots): {', '.join(labels)}."
                        ),
                        recommended_actions=[{"action": "PARTIAL_REPAIR", "label": "Rebalance pod relief coverage"}],
                    )
                )

        error_count = sum(1 for c in conflicts if c.severity == "ERROR")
        warning_count = sum(1 for c in conflicts if c.severity == "WARNING")
        cov_pct = percentage(covered_slots, total_required_slots)

        return ValidationSummary(
            conflicts=conflicts,
            error_count=error_count,
            warning_count=warning_count,
            total_required_slots=total_required_slots,
            covered_slots=covered_slots,
            required_process_days=required_days,
            covered_process_days=covered_days,
            coverage_percentage=cov_pct,
            is_publishable=(error_count == 0),
            eligible_staffing=dict(cfg_coverage),
        )
