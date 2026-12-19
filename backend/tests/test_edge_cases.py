from datetime import date

from sqlalchemy import select

from app.models.org import Employee
from app.scheduling.solver_service import RosterSolverService
from app.scheduling.types import AllocationSpec, CalendarConfigSpec, EmployeeSpec, SolverInput
from app.scheduling.validator_service import EntrySnapshot, IndependentValidatorService
from scripts.seed import seed_database


def test_solver_timeout_and_min_staffing_override():
    dates = [date(2027, 1, 10), date(2027, 1, 11)]
    emps = [
        EmployeeSpec(1, "E1", "Alice", 1, "AGENT", "PRIMARY", "DAY", 2, 10, 6, 0, None, ()),
    ]
    cfgs = [
        CalendarConfigSpec(
            config_id=1,
            brand_id=1,
            brand_code="B1",
            brand_name="Brand1",
            brand_pod_id=1,
            is_single_resource=True,
            process_id=1,
            process_code="CS",
            process_name="CS",
            calendar_type="365_DAYS",
            active_weekdays=(0, 1, 2, 3, 4, 5, 6),
            min_coverage_default=1,
            required_shift_type="DAY",
            workload_units=4,
            overrides={date(2027, 1, 11): 2},
        )
    ]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY")]
    out = RosterSolverService().solve(
        SolverInput(
            month="2027-01",
            dates=dates,
            employees=emps,
            configs=cfgs,
            allocations=allocs,
            absences=[],
            public_holidays=set(),
            timeout_seconds=1,
        )
    )
    assert out.solver_status in ("OPTIMAL", "FEASIBLE")
    assert len(out.unmet_demands) == 1
    assert out.unmet_demands[0].work_date == date(2027, 1, 11)
    assert out.unmet_demands[0].expected_staffing == 2
    assert out.unmet_demands[0].actual_staffing == 1


def test_validator_weekly_off_quota_and_consecutive_days():
    dates = [date(2027, 1, d) for d in range(1, 9)]
    emps = [
        EmployeeSpec(1, "E1", "Overworked", 1, "AGENT", "PRIMARY", "DAY", 2, 10, 6, 1, None, ()),
    ]
    cfgs = [
        CalendarConfigSpec(1, 1, "B1", "Brand1", 1, True, 1, "CS", "CS", "365_DAYS", (0, 1, 2, 3, 4, 5, 6), 1, "DAY", 4)
    ]
    allocs = [AllocationSpec(1, 1, 1, 1, "PRIMARY")]
    snaps = [EntrySnapshot(1, d, "WORKING", [(1, 1, 1, "PRIMARY", 4)]) for d in dates]
    summary = IndependentValidatorService().validate(dates, emps, cfgs, allocs, [], set(), snaps)
    types = {c.conflict_type for c in summary.conflicts}
    assert "WEEKLY_OFF_VIOLATION" in types
    assert "CONSECUTIVE_DAYS_EXCEEDED" in types
    assert summary.is_publishable is False


def test_safe_employee_deactivation_and_multi_resource_brand(client, db_session):
    seed_database(db_session, generate_initial_roster=True)
    emp15 = db_session.scalar(select(Employee).where(Employee.employee_code == "EMP-015"))
    roster_id = client.get("/api/rosters?month=2027-01").json()[0]["id"]

    emp3 = db_session.scalar(select(Employee).where(Employee.employee_code == "EMP-003"))
    deact = client.delete(f"/api/employees/{emp3.id}")
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    val = client.post(f"/api/rosters/{roster_id}/validate")
    assert val.status_code == 200
    assert emp15 is not None


def test_employee_weekly_off_override_raises_max_working_days():
    from app.scheduling.policy_resolver import resolve_employee_policy
    from app.scheduling.types import WeeklyOffPolicySpec

    company_default = WeeklyOffPolicySpec(
        id=1,
        pod_id=None,
        min_offs_per_week=2,
        max_consecutive_working_days=5,
        max_working_days_per_week=5,
        enforce_fixed_off=True,
    )
    emp_override = EmployeeSpec(
        1, "E1", "Override Emp", 1, "AGENT", "PRIMARY", "DAY", 2, 10, 6, 1, None, (), True
    )
    emp_inherit = EmployeeSpec(
        2, "E2", "Inherit Emp", 1, "AGENT", "PRIMARY", "DAY", 2, 10, None, None, None, (), True
    )

    p_override = resolve_employee_policy(emp_override, {}, company_default)
    p_inherit = resolve_employee_policy(emp_inherit, {}, company_default)

    assert p_override.weekly_off_count == 1
    assert p_override.max_working_days_per_week == 6
    assert p_override.max_consecutive_working_days == 6

    assert p_inherit.weekly_off_count == 2
    assert p_inherit.max_working_days_per_week == 5
    assert p_inherit.max_consecutive_working_days == 5
