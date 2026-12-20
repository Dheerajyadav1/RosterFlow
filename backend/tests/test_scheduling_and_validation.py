from datetime import date

from app.scheduling.calendar_service import parse_month_dates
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
from app.scheduling.validator_service import EntrySnapshot, IndependentValidatorService


def _emp(
    eid: int,
    name: str,
    pod: int = 1,
    etype: str = "PRIMARY",
    shift: str = "DAY",
    max_b: int = 2,
    max_u: int = 10,
    max_c=6,
    wo=1,
    fixed_off=None,
    pref_offs=(),
) -> EmployeeSpec:
    return EmployeeSpec(
        id=eid,
        employee_code=f"E{eid:03d}",
        name=name,
        pod_id=pod,
        role="AGENT",
        employee_type=etype,
        shift_type=shift,
        max_brands_per_day=max_b,
        max_daily_workload_units=max_u,
        max_consecutive_days=max_c,
        weekly_off_count=wo,
        fixed_off_day=fixed_off,
        preferred_off_days=tuple(pref_offs),
    )


def _cfg(
    cid: int,
    bid: int,
    pid: int,
    bname: str = "BrandA",
    pcode: str = "CS",
    cal: str = "365_DAYS",
    min_cov: int = 1,
    shift: str = "DAY",
    units: int = 4,
    overrides=None,
) -> CalendarConfigSpec:
    return CalendarConfigSpec(
        config_id=cid,
        brand_id=bid,
        brand_code=f"B{bid}",
        brand_name=bname,
        brand_pod_id=1,
        is_single_resource=True,
        process_id=pid,
        process_code=pcode,
        process_name=pcode,
        calendar_type=cal,
        active_weekdays=(0, 1, 2, 3, 4, 5) if cal == "MON_SAT_EXCEPT_HOLIDAYS" else (0, 1, 2, 3, 4, 5, 6),
        min_coverage_default=min_cov,
        required_shift_type=shift,
        workload_units=units,
        overrides=overrides or {},
    )


def test_policy_precedence_employee_over_pod_over_company():
    company = WeeklyOffPolicySpec(id=1, pod_id=None, min_offs_per_week=1, max_consecutive_working_days=6, max_working_days_per_week=6, enforce_fixed_off=True)
    pod_rules = {2: WeeklyOffPolicySpec(id=2, pod_id=2, min_offs_per_week=2, max_consecutive_working_days=5, max_working_days_per_week=5, enforce_fixed_off=True)}

    emp_default = _emp(1, "Default", pod=1, max_c=None, wo=None)
    emp_pod = _emp(2, "PodInherited", pod=2, max_c=None, wo=None)
    emp_override = _emp(3, "EmpOverride", pod=2, max_c=4, wo=1)

    p1 = resolve_employee_policy(emp_default, pod_rules, company)
    p2 = resolve_employee_policy(emp_pod, pod_rules, company)
    p3 = resolve_employee_policy(emp_override, pod_rules, company)

    assert (p1.weekly_off_count, p1.max_consecutive_working_days) == (1, 6)
    assert (p2.weekly_off_count, p2.max_consecutive_working_days) == (2, 5)
    assert (p3.weekly_off_count, p3.max_consecutive_working_days) == (1, 4)


def test_standby_status_for_relief_and_off_quota():
    dates = parse_month_dates("2027-01")[:7]
    emps = [
        _emp(1, "Primary", wo=1),
        _emp(2, "Relief", etype="RELIEF", shift="FLEX", wo=1),
    ]
    cfgs = [_cfg(1, 1, 1, cal="365_DAYS", min_cov=1)]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY"), AllocationSpec(2, 1, 1, 1, "BACKUP")]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[],
            public_holidays=set(),
        )
    )
    assert out.solver_status in ("OPTIMAL", "FEASIBLE")
    relief_entries = [e for e in out.entries if e.employee_id == 2]
    statuses = {e.daily_status for e in relief_entries}
    # Relief covers primary's 1 weekly off (WORKING), takes >=1 WEEKLY_OFF, and sits STANDBY on remaining days
    assert "WORKING" in statuses
    assert "WEEKLY_OFF" in statuses
    assert "STANDBY" in statuses


def test_capped_coverage_prevents_overstaffing_hiding_understaffing():
    dates = [date(2027, 1, 10)]
    emps = [_emp(1, "A", wo=0), _emp(2, "B", wo=0)]
    cfgs = [
        _cfg(1, 1, 1, "Brand1", "CS", min_cov=1),
        _cfg(2, 2, 1, "Brand2", "CS", min_cov=1),
    ]
    allocs = [
        AllocationSpec(1, 1, 1, 1, "PRIMARY"),
        AllocationSpec(2, 1, 1, 1, "BACKUP"),
        AllocationSpec(2, 2, 2, 1, "PRIMARY"),
    ]
    # Overstaff Brand1 with 2 agents (required 1), leave Brand2 with 0 (required 1) -> coverage MUST be 50%, not 100%!
    snaps = [
        EntrySnapshot(1, date(2027, 1, 10), "WORKING", [(1, 1, 1, "PRIMARY", 4)]),
        EntrySnapshot(2, date(2027, 1, 10), "WORKING", [(1, 1, 1, "BACKUP", 4)]),
    ]
    summary = IndependentValidatorService().validate(dates, emps, cfgs, allocs, [], set(), snaps)
    assert summary.total_required_slots == 2
    assert summary.covered_slots == 1
    assert summary.coverage_percentage == 50.0
    assert summary.coverage_metrics()["covered_process_days"] == 1
    assert summary.error_count == 1


def test_leap_year_and_month_boundaries():
    feb_2024 = parse_month_dates("2024-02")
    feb_2027 = parse_month_dates("2027-02")
    assert len(feb_2024) == 29
    assert len(feb_2027) == 28
    assert feb_2024[-1] == date(2024, 2, 29)

    emps = [_emp(1, "Alice", max_c=6, wo=1), _emp(2, "Relief", etype="RELIEF", shift="FLEX", wo=0)]
    cfgs = [_cfg(1, 1, 1, cal="365_DAYS", min_cov=1)]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY"), AllocationSpec(2, 1, 1, 1, "BACKUP")]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-02",
            dates=feb_2027[:7],
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[],
            public_holidays=set(),
            trailing_working={1: [True, True, True, True, True, True]},
        )
    )
    assert out.solver_status in ("OPTIMAL", "FEASIBLE")
    day0_alice = next(e for e in out.entries if e.employee_id == 1 and e.work_date == feb_2027[0])
    assert day0_alice.daily_status != "WORKING"


def test_multiple_processes_single_brand_and_cross_brand():
    dates = parse_month_dates("2027-01")[:7]
    emps = [
        _emp(1, "SingleBrandSpecialist", max_b=1, max_u=10, wo=1),
        _emp(2, "CrossBrandAgent", max_b=2, max_u=10, wo=1),
        _emp(3, "Relief", etype="RELIEF", shift="FLEX", max_b=3, max_u=14, wo=0),
    ]
    cfgs = [
        _cfg(1, 1, 1, "Brand1", "CS", units=4),
        _cfg(2, 1, 2, "Brand1", "ACC", units=2),
        _cfg(3, 1, 3, "Brand1", "NDR", units=2),
        _cfg(4, 2, 1, "Brand2", "CS", units=4),
        _cfg(5, 3, 2, "Brand3", "ACC", units=2),
    ]
    allocs = [
        AllocationSpec(1, 1, 1, 1, "PRIMARY"),
        AllocationSpec(1, 2, 1, 2, "PRIMARY"),
        AllocationSpec(1, 3, 1, 3, "PRIMARY"),
        AllocationSpec(2, 4, 2, 1, "PRIMARY"),
        AllocationSpec(2, 5, 3, 2, "PRIMARY"),
        AllocationSpec(3, 1, 1, 1, "BACKUP"),
        AllocationSpec(3, 2, 1, 2, "BACKUP"),
        AllocationSpec(3, 3, 1, 3, "BACKUP"),
        AllocationSpec(3, 4, 2, 1, "BACKUP"),
        AllocationSpec(3, 5, 3, 2, "BACKUP"),
    ]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[],
            public_holidays=set(),
        )
    )
    assert out.unmet_demands == []
    emp1_work = [e for e in out.entries if e.employee_id == 1 and e.daily_status == "WORKING"]
    assert len(emp1_work) == 6
    assert all(len(e.allocations) == 3 and e.total_workload_units == 8 for e in emp1_work)


def test_public_holidays_and_preferred_off_override():
    dates = [date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 3)]
    holidays = {date(2027, 1, 1)}
    emps = [_emp(1, "Solo", wo=0, pref_offs=(6,))]
    cfgs = [
        _cfg(1, 1, 1, "B1", "CS", cal="365_DAYS", min_cov=1, units=4),
        _cfg(2, 1, 2, "B1", "ACC", cal="ALL_EXCEPT_HOLIDAYS", min_cov=1, units=2),
    ]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY"), AllocationSpec(1, 2, 1, 2, "PRIMARY")]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[],
            public_holidays=holidays,
        )
    )
    assert out.unmet_demands == []
    fri = next(e for e in out.entries if e.work_date == date(2027, 1, 1))
    sun = next(e for e in out.entries if e.work_date == date(2027, 1, 3))
    assert len(fri.allocations) == 1 and fri.allocations[0].process_id == 1
    assert sun.daily_status == "WORKING"

    snaps = [
        EntrySnapshot(
            e.employee_id,
            e.work_date,
            e.daily_status,
            [(a.brand_process_config_id, a.brand_id, a.process_id, a.allocation_source, a.workload_units) for a in e.allocations],
        )
        for e in out.entries
    ]
    summary = IndependentValidatorService().validate(dates, emps, cfgs, allocs, [], holidays, snaps)
    assert summary.error_count == 0
    assert summary.warning_count == 1
    assert summary.conflicts[0].conflict_type == "PREFERENCE_VIOLATION"
    assert summary.is_publishable is True


def test_single_resource_absence_with_no_eligible_backup():
    dates = [date(2027, 1, 10), date(2027, 1, 11)]
    emps = [_emp(1, "Solo", wo=0)]
    cfgs = [_cfg(1, 1, 1, "SoloBrand", "CS", cal="365_DAYS", min_cov=1)]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY")]
    absences = [AbsenceSpec(1, date(2027, 1, 11), date(2027, 1, 11), "PLANNED_LEAVE")]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=absences,
            public_holidays=set(),
        )
    )
    assert len(out.unmet_demands) == 1
    assert out.unmet_demands[0].work_date == date(2027, 1, 11)
    assert out.unmet_demands[0].shortage == 1

    snaps = [
        EntrySnapshot(
            e.employee_id,
            e.work_date,
            e.daily_status,
            [(a.brand_process_config_id, a.brand_id, a.process_id, a.allocation_source, a.workload_units) for a in e.allocations],
        )
        for e in out.entries
    ]
    summary = IndependentValidatorService().validate(dates, emps, cfgs, allocs, absences, set(), snaps)
    assert summary.error_count == 1
    assert summary.conflicts[0].conflict_type == "COVERAGE_GAP"
    assert summary.is_publishable is False


def test_validator_detects_shift_overload_duplicate_and_unauthorized():
    dates = [date(2027, 1, 10)]
    emps = [_emp(1, "DayAgent", shift="DAY", max_b=1, max_u=6, wo=0)]
    cfgs = [
        _cfg(1, 1, 1, "EveningBrand", "CS", shift="EVENING", units=4),
        _cfg(2, 2, 2, "SecondBrand", "ACC", shift="DAY", units=4),
    ]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY")]
    snaps = [
        EntrySnapshot(
            employee_id=1,
            work_date=date(2027, 1, 10),
            daily_status="WORKING",
            allocations=[
                (1, 1, 1, "PRIMARY", 4),
                (1, 1, 1, "PRIMARY", 4),
                (2, 2, 2, "MANUAL", 4),
            ],
        )
    ]
    summary = IndependentValidatorService().validate(dates, emps, cfgs, allocs, [], set(), snaps)
    types = {c.conflict_type for c in summary.conflicts}
    assert "DUPLICATE_ASSIGNMENT" in types
    assert "UNAUTHORIZED_ALLOCATION" in types
    assert "INCOMPATIBLE_SHIFT" in types
    assert "EMPLOYEE_OVERLOAD" in types
    assert summary.is_publishable is False


def test_locked_assignments_and_partial_regeneration():
    dates = [date(2027, 1, 4), date(2027, 1, 5)]
    emps = [
        _emp(1, "Primary", wo=0),
        _emp(2, "Relief", etype="RELIEF", shift="FLEX", wo=0),
    ]
    cfgs = [_cfg(1, 1, 1, "BrandX", "CS", min_cov=1)]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY"), AllocationSpec(2, 1, 1, 1, "BACKUP")]
    baseline = {
        (1, date(2027, 1, 4)): BaselineEntrySpec(1, date(2027, 1, 4), "WORKING", (1,)),
        (2, date(2027, 1, 4)): BaselineEntrySpec(2, date(2027, 1, 4), "STANDBY", ()),
        (1, date(2027, 1, 5)): BaselineEntrySpec(1, date(2027, 1, 5), "PLANNED_LEAVE", ()),
        (2, date(2027, 1, 5)): BaselineEntrySpec(2, date(2027, 1, 5), "STANDBY", ()),
    }
    locks = [ManualLockSpec(1, date(2027, 1, 4), "WORKING", (1,))]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[AbsenceSpec(1, date(2027, 1, 5), date(2027, 1, 5), "PLANNED_LEAVE")],
            public_holidays=set(),
            locks=locks,
            baseline_entries=baseline,
            frozen_dates={date(2027, 1, 4)},
            timeout_seconds=1,
        )
    )
    assert out.solver_status in ("OPTIMAL", "FEASIBLE")
    assert out.unmet_demands == []
    jan4_p = next(e for e in out.entries if e.employee_id == 1 and e.work_date == date(2027, 1, 4))
    jan5_r = next(e for e in out.entries if e.employee_id == 2 and e.work_date == date(2027, 1, 5))
    assert jan4_p.daily_status == "WORKING"
    assert jan4_p.is_locked is True
    assert jan5_r.daily_status == "WORKING"


def test_slot_and_process_day_denominators():
    day = date(2027, 1, 10)
    cfgs = [_cfg(1, 1, 1, min_cov=4), _cfg(2, 2, 1), _cfg(3, 3, 1, overrides={day: 0}),
            _cfg(4, 4, 1, cal="ALL_EXCEPT_HOLIDAYS")]
    staff = [_emp(1, "A"), _emp(2, "B")]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY"), AllocationSpec(1, 2, 2, 1, "PRIMARY"),
              AllocationSpec(2, 2, 2, 1, "PRIMARY")]
    entries = [EntrySnapshot(1, day, "WORKING", [(1, 1, 1, "PRIMARY", 4), (2, 2, 1, "PRIMARY", 4)]),
               EntrySnapshot(2, day, "WORKING", [(2, 2, 1, "PRIMARY", 4)])]
    validator = IndependentValidatorService()
    result = validator.validate([day], staff, cfgs, allocs, [], {day}, entries)
    metrics = result.coverage_metrics()
    assert metrics["total_required_slots"] == 5
    assert metrics["covered_slots"] == 2
    assert metrics["missing_slots"] == 3
    assert metrics["staffing_slot_coverage_percentage"] == 40
    assert result.error_count == 1
    assert metrics["required_process_days"] == 2
    assert metrics["covered_process_days"] == 1
    assert metrics["process_day_coverage_percentage"] == 50
    empty = validator.validate([day], [], cfgs[2:], [], [], {day}, []).coverage_metrics()
    assert empty["total_required_slots"] == empty["required_process_days"] == 0
    assert empty["process_day_coverage_percentage"] == empty["staffing_slot_coverage_percentage"] == 100


def test_solver_reports_slots_separately_from_gap_records():
    out = RosterSolverService().solve(SolverInput(
        month="2027-01", dates=[date(2027, 1, 10)], employees=[_emp(1, "A")],
        configs=[_cfg(1, 1, 1, min_cov=3)], allocations=[AllocationSpec(1, 1, 1, 1, "PRIMARY")],
        absences=[], public_holidays=set(),
    ))
    assert len(out.unmet_demands) == 1
    assert out.unmet_demands[0].shortage == 2
    assert "unmet slots=2; gap process-days=1" in out.notes
