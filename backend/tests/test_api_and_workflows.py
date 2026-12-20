from sqlalchemy import select

from app.models.org import Brand, Employee
from app.models.roster import Roster, RosterAuditLog
from scripts.seed import seed_database


def test_seed_dataset_and_initial_feasible_roster(client, db_session):
    res = seed_database(db_session, generate_initial_roster=True)
    overrides = client.get("/api/coverage-overrides").json()
    assert sorted((o["override_date"], o["min_coverage"]) for o in overrides) == [
        ("2027-01-15", 3), ("2027-01-16", 3)
    ]
    assert res["employees"] == 34
    assert res["pods"] == 4
    assert res["brands"] == 20
    assert res["processes"] == 5

    res2 = seed_database(db_session, generate_initial_roster=True)
    assert res2["skipped"] == 1

    # Derived single-resource classification via /api/brands
    brands = client.get("/api/brands").json()
    single_count = sum(1 for b in brands if b["is_single_resource"])
    multi_count = sum(1 for b in brands if not b["is_single_resource"])
    assert single_count == 16
    assert multi_count == 4

    roster = db_session.scalar(select(Roster).where(Roster.month == "2027-01"))
    assert roster is not None
    assert roster.status == "VALIDATED"
    assert roster.summary_metrics["error_count"] == 0
    assert roster.summary_metrics["coverage_percentage"] == 100.0
    analysis = client.get(f"/api/rosters/{roster.id}/coverage-analysis").json()
    cells = [c for row in analysis["rows"] for c in row["daily"] if c["required"]]
    assert analysis["metrics"]["required_process_days"] == len(cells)
    assert analysis["metrics"]["covered_slots"] == sum(min(c["actual"], c["required"]) for c in cells)
    assert all(roster.summary_metrics[k] == v for k, v in analysis["metrics"].items())


def test_full_api_workflow_edits_backups_simulation_and_publish(client, db_session):
    seed_database(db_session, generate_initial_roster=True)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200

    rosters = client.get("/api/rosters?month=2027-01").json()
    assert len(rosters) == 1
    roster_id = rosters[0]["id"]
    detail = client.get(f"/api/rosters/{roster_id}").json()
    assert len(detail["entries"]) == 34 * 31

    emp2 = db_session.scalar(select(Employee).where(Employee.employee_code == "EMP-002"))
    jan14_entry = next(
        e for e in detail["entries"]
        if e["employee_id"] == emp2.id and e["work_date"] == "2027-01-14"
    )

    edit_res = client.patch(
        f"/api/rosters/{roster_id}/entries/{jan14_entry['id']}",
        json={
            "daily_status": "WEEKLY_OFF",
            "allocations": [],
            "is_locked": True,
            "override_note": "Testing single-resource gap",
            "expected_version_id": jan14_entry["version_id"],
        },
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["validation"]["error_count"] > 0
    assert edit_res.json()["validation"]["is_publishable"] is False

    stale_res = client.patch(
        f"/api/rosters/{roster_id}/entries/{jan14_entry['id']}",
        json={
            "daily_status": "WEEKLY_OFF",
            "allocations": [],
            "is_locked": False,
            "expected_version_id": jan14_entry["version_id"],
        },
    )
    assert stale_res.status_code == 409

    pub_fail = client.post(f"/api/rosters/{roster_id}/publish", json={})
    assert pub_fail.status_code == 422

    aura = db_session.scalar(select(Brand).where(Brand.code == "AURA"))
    conflicts = client.get(f"/api/rosters/{roster_id}/conflicts").json()
    aura_conflicts = [c for c in conflicts if c["brand_id"] == aura.id and c["conflict_date"] == "2027-01-14"]
    assert len(aura_conflicts) >= 1

    exp = client.get(f"/api/rosters/{roster_id}/conflicts/{aura_conflicts[0]['id']}/explain")
    assert exp.status_code == 200
    assert "summary" in exp.json()

    for index, ac in enumerate(aura_conflicts):
        backups = client.get(
            f"/api/rosters/{roster_id}/backups",
            params={"target_date": "2027-01-14", "brand_id": aura.id, "process_id": ac["process_id"]},
        ).json()
        assert backups["candidates"], backups
        candidate = backups["candidates"][0]
        top_candidate_id = candidate["employee_id"]

        if index == 0:
            # A capacity change after recommendation must invalidate a stale selection.
            employee = db_session.get(Employee, top_candidate_id)
            original_limit = employee.max_daily_workload_units
            employee.max_daily_workload_units = candidate["projected_workload_units"] - 1
            db_session.commit()
            rejected = client.post(
                f"/api/rosters/{roster_id}/backups/apply",
                json={
                    "target_date": "2027-01-14", "brand_id": aura.id,
                    "process_id": ac["process_id"], "candidate_employee_id": top_candidate_id,
                },
            )
            assert rejected.status_code == 409
            assert "workload capacity" in rejected.json()["detail"]
            employee.max_daily_workload_units = original_limit
            db_session.commit()

        apply_res = client.post(
            f"/api/rosters/{roster_id}/backups/apply",
            json={
                "target_date": "2027-01-14",
                "brand_id": aura.id,
                "process_id": ac["process_id"],
                "candidate_employee_id": top_candidate_id,
                "lock_assignment": True,
            },
        )
        assert apply_res.status_code == 200

    replay = client.post(f"/api/rosters/{roster_id}/backups/apply", json={
        "target_date": "2027-01-14", "brand_id": aura.id, "process_id": ac["process_id"],
        "candidate_employee_id": top_candidate_id, "conflict_id": ac["id"],
    })
    assert replay.status_code == 409
    post_conflicts = client.get(f"/api/rosters/{roster_id}/conflicts?severity=ERROR").json()
    assert len(post_conflicts) == 0

    original = client.get(f"/api/rosters/{roster_id}").json()
    sim_res = client.post(
        f"/api/rosters/{roster_id}/simulate",
        json={
            "scenario_type": "EMPLOYEE_LEAVE",
            "params": {"employee_id": emp2.id, "start_date": "2027-01-16", "end_date": "2027-01-16"},
            "run_partial_repair": True,
        },
    )
    assert sim_res.status_code == 200
    sim_body = sim_res.json()
    assert client.get(f"/api/rosters/{roster_id}").json() == original
    assert len(sim_body["after"]["new_conflicts"]) == sim_body["after"]["error_count"]
    assert sim_body["after"]["resolved_conflicts"] == []
    stale_preview = client.post(f"/api/rosters/{roster_id}/simulate/apply", json={
        "scenario_type": "EMPLOYEE_LEAVE",
        "params": {"employee_id": emp2.id, "start_date": "2027-01-16", "end_date": "2027-01-16"},
        "expected_version_id": sim_body["version_id"] - 1,
    })
    assert stale_preview.status_code == 409
    assert sim_body["before"]["error_count"] == 0
    assert sim_body["after"]["error_count"] > 0
    assert sim_body["repaired_preview"]["error_count"] == 0

    pub_ok = client.post(f"/api/rosters/{roster_id}/publish", json={})
    assert pub_ok.status_code == 200
    assert pub_ok.json()["status"] == "PUBLISHED"

    blocked_edit = client.patch(
        f"/api/rosters/{roster_id}/entries/{jan14_entry['id']}",
        json={
            "daily_status": "WEEKLY_OFF",
            "allocations": [],
            "is_locked": False,
            "expected_version_id": jan14_entry["version_id"] + 1,
        },
    )
    assert blocked_edit.status_code == 409

    rev_res = client.post(f"/api/rosters/{roster_id}/revise")
    assert rev_res.status_code == 201
    assert rev_res.json()["revision_number"] == 2
    assert rev_res.json()["status"] == "DRAFT"

    csv_res = client.get(f"/api/rosters/{roster_id}/export/csv")
    assert csv_res.status_code == 200
    assert "Employee Code" in csv_res.text

    logs = client.get(f"/api/rosters/{roster_id}/audit-logs").json()
    assert len(logs) >= 3
    assert db_session.query(RosterAuditLog).count() >= 3


def test_leave_creation_and_cancellation_revalidates(client, db_session):
    seed_database(db_session, generate_initial_roster=True)
    roster_id = client.get("/api/rosters?month=2027-01").json()[0]["id"]
    emp4 = db_session.scalar(select(Employee).where(Employee.employee_code == "EMP-004"))

    ab_res = client.post(
        "/api/absences",
        json={
            "employee_id": emp4.id,
            "start_date": "2027-01-19",
            "end_date": "2027-01-19",
            "absence_type": "PLANNED_LEAVE",
            "status": "APPROVED",
            "reason": "Cross-brand test",
        },
    )
    assert ab_res.status_code == 201
    ab_id = ab_res.json()["id"]

    conflicts = client.get(f"/api/rosters/{roster_id}/conflicts?severity=ERROR").json()
    assert any(c["conflict_type"] == "MULTI_BRAND_RIPPLE" for c in conflicts)

    cancel_res = client.patch(f"/api/absences/{ab_id}", json={"status": "CANCELLED"})
    assert cancel_res.status_code == 200
    repair_res = client.post(f"/api/rosters/{roster_id}/partial-repair", json={})
    assert repair_res.status_code == 200
    assert repair_res.json()["error_count"] == 0


def test_isolated_reviewer_workspaces(client, db_session):
    seed_database(db_session, generate_initial_roster=True)

    # Reviewer A triggers single_resource_leave in sandbox-a
    res_a = client.post(
        "/api/demo/scenarios/single_resource_leave",
        headers={"X-Workspace-Id": "sandbox-a"},
    )
    assert res_a.status_code == 200
    assert res_a.json()["error_count"] > 0

    # Reviewer B in sandbox-b MUST still have 0 errors!
    rosters_b = client.get("/api/rosters?month=2027-01", headers={"X-Workspace-Id": "sandbox-b"}).json()
    assert len(rosters_b) == 1
    assert rosters_b[0]["summary_metrics"]["error_count"] == 0

    # Resetting sandbox-a restores sandbox-a without affecting default or sandbox-b
    reset_a = client.post("/api/demo/reset", headers={"X-Workspace-Id": "sandbox-a"})
    assert reset_a.status_code == 200
    rosters_a = client.get("/api/rosters?month=2027-01", headers={"X-Workspace-Id": "sandbox-a"}).json()
    assert rosters_a[0]["summary_metrics"]["error_count"] == 0

    # Cross-workspace isolation: sandbox-b must get 404 when accessing sandbox-a's roster_id
    roster_a_id = rosters_a[0]["id"]
    csv_url = f"/api/rosters/{roster_a_id}/export/csv"
    own_export = client.get(csv_url, headers={"X-Workspace-Id": "sandbox-a"})
    assert own_export.status_code == 200
    assert "Employee Code" in own_export.text
    assert client.get(csv_url).status_code == 404
    assert client.get(f"/api/rosters/{roster_a_id}/conflicts", headers={"X-Workspace-Id": "sandbox-b"}).status_code == 404
    assert client.get(f"/api/rosters/{roster_a_id}/export/csv", headers={"X-Workspace-Id": "sandbox-b"}).status_code == 404
    assert client.post(
        f"/api/rosters/{roster_a_id}/publish",
        json={},
        headers={"X-Workspace-Id": "sandbox-b"},
    ).status_code == 404
    assert client.post(
        f"/api/rosters/{roster_a_id}/partial-repair",
        json={},
        headers={"X-Workspace-Id": "sandbox-b"},
    ).status_code == 404

    # Triggering a scenario twice must not duplicate absence rows
    abs_before = len(client.get("/api/absences", headers={"X-Workspace-Id": "sandbox-a"}).json())
    assert client.post("/api/demo/scenarios/single_resource_leave", headers={"X-Workspace-Id": "sandbox-a"}).status_code == 200
    abs_after_1 = len(client.get("/api/absences", headers={"X-Workspace-Id": "sandbox-a"}).json())
    assert client.post("/api/demo/scenarios/single_resource_leave", headers={"X-Workspace-Id": "sandbox-a"}).status_code == 200
    abs_after_2 = len(client.get("/api/absences", headers={"X-Workspace-Id": "sandbox-a"}).json())
    assert abs_after_1 == abs_before + 1
    assert abs_after_2 == abs_after_1

    # Scenario must refuse mutating a PUBLISHED roster directly (HTTP 409)
    pub_default = client.post("/api/demo/reset", headers={"X-Workspace-Id": "sandbox-c"})
    assert pub_default.status_code == 200
    roster_c_id = client.get("/api/rosters?month=2027-01", headers={"X-Workspace-Id": "sandbox-c"}).json()[0]["id"]
    assert client.post(f"/api/rosters/{roster_c_id}/publish", json={}, headers={"X-Workspace-Id": "sandbox-c"}).status_code == 200
    blocked = client.post("/api/demo/scenarios/single_resource_leave", headers={"X-Workspace-Id": "sandbox-c"})
    assert blocked.status_code == 409


def test_new_sandbox_retries_only_incomplete_seed(client, db_session, monkeypatch):
    from app.scheduling.solver_service import RosterSolverService

    solve = RosterSolverService.solve
    calls = []

    def incomplete_first_run(self, data):
        out = solve(self, data)
        calls.append(data.month)
        if len(calls) == 1:
            # Emulate a feasible incumbent with an uncovered specialist day.
            employee = next(e for e in data.employees if e.employee_code == "EMP-002")
            shift = next(e for e in out.entries if e.employee_id == employee.id and e.work_date.day == 14)
            shift.daily_status = "WEEKLY_OFF"
            shift.allocations.clear()
            shift.total_workload_units = 0
            out.notes = "Stage 1 coverage=FEASIBLE"
        return out

    monkeypatch.setattr(RosterSolverService, "solve", incomplete_first_run)
    seed_database(db_session)
    path = "/api/rosters?month=2027-01"
    source = client.get(path).json()[0]
    assert source["summary_metrics"]["missing_slots"] > 0
    headers = {"X-Workspace-Id": "seed-retry"}
    sandbox = client.get(path, headers=headers).json()[0]
    assert sandbox["status"] == "VALIDATED"
    assert sandbox["summary_metrics"]["error_count"] == 0
    assert client.get(path, headers=headers).json()[0] == sandbox
    assert client.get(path).json()[0] == source
    assert len(calls) == 2

    # A repair on a day already missing staff can improve on the original.
    base = f"/api/rosters/{source['id']}"
    original = client.get(base).json()
    shift = next(e for e in original["entries"] if e["work_date"] == "2027-01-14"
                 and e["daily_status"] == "WEEKLY_OFF")
    request = {"scenario_type": "WEEKLY_OFF_CHANGE",
               "params": {"employee_id": shift["employee_id"], "target_date": shift["work_date"]}}
    preview = client.post(base + "/simulate", json=request).json()
    assert preview["after"]["new_conflicts"] == []
    assert preview["after"]["affected_brands"] == []
    assert preview["repaired_preview"]["resolved_conflicts"]
    assert preview["repaired_preview"]["coverage_percentage"] > preview["before"]["coverage_percentage"]
    assert all(c["work_date"] == shift["work_date"] for c in preview["repaired_preview"]["changes"])
    assert client.get(base).json() == original
