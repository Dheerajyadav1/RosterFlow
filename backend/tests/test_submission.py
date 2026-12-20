from datetime import date
from unittest.mock import MagicMock

import pytest

from conftest import check_test_database
from app.scheduling.calendar_service import (
    parse_month_dates, prior_month_trailing_dates, required_staffing_on_date,
)
from app.scheduling.types import CalendarConfigSpec


def test_reject_demo_database_before_reset():
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    engine.connect.return_value.__enter__.return_value.scalar.return_value = "rosterflow"
    with pytest.raises(RuntimeError, match="Refusing to reset"):
        check_test_database(engine)


def test_leap_day_and_year_boundary():
    assert parse_month_dates("2028-02")[-1] == date(2028, 2, 29)
    assert parse_month_dates("2027-02")[-1] == date(2027, 2, 28)
    assert prior_month_trailing_dates("2028-03", 1) == [date(2028, 2, 29)]
    assert prior_month_trailing_dates("2027-01") == [
        date(2026, 12, day) for day in range(26, 32)
    ]


def test_custom_calendar_overrides_take_priority_over_holidays():
    monday, tuesday, sunday = (date(2027, 1, day) for day in (4, 5, 10))
    cfg = CalendarConfigSpec(
        config_id=1, brand_id=1, brand_code="B", brand_name="Brand",
        brand_pod_id=1, is_single_resource=False, process_id=1,
        process_code="CS", process_name="Support", calendar_type="CUSTOM_DAYS",
        active_weekdays=(0, 1), min_coverage_default=1, required_shift_type="DAY",
        workload_units=1, overrides={tuesday: 0, sunday: 2},
    )
    holidays = {monday, sunday}
    assert required_staffing_on_date(cfg, monday, holidays) == (False, 0)
    assert required_staffing_on_date(cfg, tuesday, holidays) == (False, 0)
    assert required_staffing_on_date(cfg, sunday, holidays) == (True, 2)


def test_weekly_max_without_a_minimum_rest_quota():
    from app.scheduling.solver_service import RosterSolverService
    from app.scheduling.types import AllocationSpec, EmployeeSpec, SolverInput, WeeklyOffPolicySpec
    from app.scheduling.validator_service import EntrySnapshot, IndependentValidatorService

    days = [date(2027, 1, i) for i in range(1, 8)]
    inputs = dict(
        dates=days,
        employees=[EmployeeSpec(1, "E", "E", 1, "AGENT", "PRIMARY", "DAY", 1, 8, None, None, None, ())],
        configs=[CalendarConfigSpec(1, 1, "B", "B", 1, True, 1, "P", "P", "365_DAYS", tuple(range(7)), 1, "DAY", 2)],
        allocations=[AllocationSpec(1, 1, 1, 1, "PRIMARY")],
        absences=[], public_holidays=set(),
        company_default_rule=WeeklyOffPolicySpec(1, None, 0, 7, 5, True),
    )
    solved = RosterSolverService().solve(SolverInput(month="2027-01", **inputs))
    assert sum(e.daily_status == "WORKING" for e in solved.entries) == 5
    invalid = [EntrySnapshot(1, d, "WORKING", [(1, 1, 1, "PRIMARY", 2)]) for d in days]
    summary = IndependentValidatorService().validate(**inputs, entries=invalid)
    assert summary.error_count and not summary.is_publishable


def test_archives_locks_and_published_month_history(client, db_session):
    from app.models.roster import ManualAssignmentLock
    from app.services.roster_service import load_scheduling_context
    from scripts.seed import seed_database

    seed_database(db_session)
    path = "/api/rosters/" + str(client.get("/api/rosters").json()[0]["id"])
    entries = client.get(path).json()["entries"]
    off = next(e for e in entries if e["daily_status"] == "WEEKLY_OFF")
    change = {"daily_status": "WEEKLY_OFF", "expected_version_id": off["version_id"], "is_locked": True}
    url = path + "/entries/" + str(off["id"])
    assert client.patch(url, json=change).status_code == 200
    assert client.post(path + "/publish", json={}).status_code == 200
    rev = client.post(path + "/revise").json()
    draft = "/api/rosters/" + str(rev["id"])
    assert db_session.query(ManualAssignmentLock).filter_by(roster_id=rev["id"]).count() == 1
    work = next(e for e in client.get(draft).json()["entries"]
                if e["daily_status"] == "WORKING" and e["work_date"] == "2027-01-31")
    change["expected_version_id"] = work["version_id"]
    edit_url = draft + "/entries/" + str(work["id"])
    assert client.patch(edit_url, json=change).status_code == 200
    history = load_scheduling_context(db_session, "2027-02", workspace_id="default")[7]
    assert history[work["employee_id"]][-1] is True
    restore = dict(change, daily_status="WORKING", allocations=work["allocations"],
                   expected_version_id=work["version_id"] + 1)
    assert client.patch(edit_url, json=restore).status_code == 200
    assert client.post(draft + "/publish", json={}).status_code == 200
    change["expected_version_id"] = off["version_id"] + 1
    assert client.patch(url, json=change).status_code == 409
    for action in ("publish", "validate", "partial-repair"):
        assert client.post(path + "/" + action, json={}).status_code == 409
    assert client.get(path).json()["status"] == "ARCHIVED"


def test_absence_restore_workspace_reset_and_eligible_coverage(client, db_session):
    from scripts.seed import seed_database

    seed_database(db_session)
    headers = {"X-Workspace-Id": "review"}
    path = "/api/rosters/" + str(client.get("/api/rosters", headers=headers).json()[0]["id"])
    def roster():
        return client.get(path, headers=headers).json()

    entry = next(e for e in roster()["entries"] if e["daily_status"] == "WORKING" and e["allocations"])
    employee_id = entry["employee_id"]
    def current():
        return next(e for e in roster()["entries"] if e["id"] == entry["id"])

    absence = client.post("/api/absences", headers=headers, json={
        "employee_id": employee_id, "start_date": entry["work_date"], "end_date": entry["work_date"],
        "absence_type": "UNAVAILABLE",
    }).json()
    assert current()["daily_status"] == "UNAVAILABLE"
    assert client.patch("/api/absences/" + str(absence["id"]), headers=headers,
                        json={"status": "CANCELLED"}).status_code == 200
    restored = current()
    assert restored["daily_status"] == "WORKING"
    assert restored["total_workload_units"] == entry["total_workload_units"]
    assert len(restored["allocations"]) == len(entry["allocations"])
    assert client.post("/api/demo/reset").status_code == 200
    peaks = client.get("/api/coverage-overrides").json()
    assert sorted((p["override_date"], p["min_coverage"]) for p in peaks) == [
        ("2027-01-15", 3), ("2027-01-16", 3)
    ]
    assert roster()["status"] == "VALIDATED"
    employee_url = "/api/employees/" + str(employee_id)
    assert client.delete(employee_url, headers=headers).status_code == 403
    for endpoint in ("pods", "brands", "processes", "allocations", "brand-process-configs"):
        assert client.post("/api/" + endpoint, headers=headers, json={}).status_code == 403
    assert client.patch("/api/weekly-off-rules/1", headers=headers, json={"min_offs_per_week": 0}).status_code == 403
    assert client.delete(employee_url).status_code == 200
    assert roster()["status"] == "DRAFT"
    al = entry["allocations"][0]
    rows = client.get(path + "/coverage-analysis", headers=headers).json()["rows"]
    row = next(r for r in rows if r["brand_id"] == al["brand_id"] and r["process_id"] == al["process_id"])
    daily = next(d for d in row["daily"] if d["date"] == entry["work_date"])
    assert daily["actual"] < daily["required"]


def test_invalid_month_returns_validation_error(client):
    for month in ("2027-13", "2027-00", "0000-01"):
        assert client.post("/api/rosters/generate", json={"month": month}).status_code == 422


def test_stage_summary_requires_proof_for_each_applicable_objective():
    from ortools.sat.python import cp_model
    from app.scheduling.solver_service import _stage_summary

    optimal = cp_model.OPTIMAL
    assert _stage_summary(optimal, False, None, cp_model.UNKNOWN) == (
        "FEASIBLE", "Stage 1 coverage=OPTIMAL, Stage 3 soft=UNKNOWN"
    )
    assert _stage_summary(optimal, False, None, optimal)[0] == "OPTIMAL"
    assert _stage_summary(optimal, True, None, optimal)[0] == "FEASIBLE"
    assert _stage_summary(cp_model.FEASIBLE, True, optimal, optimal)[0] == "FEASIBLE"
