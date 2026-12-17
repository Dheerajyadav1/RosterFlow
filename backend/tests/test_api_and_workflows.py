from sqlalchemy import select

from app.models.org import Brand, Employee
from app.models.roster import Roster, RosterAuditLog
from scripts.seed import seed_database


def test_seed_dataset_and_initial_feasible_roster(client, db_session):
    res = seed_database(db_session, generate_initial_roster=True)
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

    backups = client.get(
        f"/api/rosters/{roster_id}/backups",
        params={"target_date": "2027-01-14", "brand_id": aura.id, "process_id": aura_conflicts[0]["process_id"]},
    ).json()
    assert len(backups["candidates"]) >= 1
    top_candidate_id = backups["candidates"][0]["employee_id"]

    for ac in aura_conflicts:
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

    post_conflicts = client.get(f"/api/rosters/{roster_id}/conflicts?severity=ERROR").json()
    assert len(post_conflicts) == 0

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
