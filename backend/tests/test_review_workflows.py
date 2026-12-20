import pytest

from scripts.seed import seed_database


@pytest.fixture
def january(client, db_session):
    seed_database(db_session)
    roster_id = client.get("/api/rosters?month=2027-01").json()[0]["id"]
    return f"/api/rosters/{roster_id}"


def entry(client, path, employee_id, day):
    return next(e for e in client.get(path).json()["entries"]
                if e["employee_id"] == employee_id and e["work_date"] == day)


def working_entry(client, path, day, code):
    employee = next(e for e in client.get("/api/employees").json() if e["employee_code"] == code)
    result = entry(client, path, employee["id"], day)
    assert result["daily_status"] == "WORKING" and result["allocations"]
    return result


def assignment(e):
    return (e["daily_status"], e["total_workload_units"], e["is_locked"],
            sorted((a["brand_process_config_id"], a["allocation_source"], a["workload_units"])
                   for a in e["allocations"]))


def test_weekly_off_survives_preview_apply_and_repair(client, january):
    day = "2027-01-14"
    employee_id = working_entry(client, january, day, "EMP-002")["employee_id"]
    request = {"scenario_type": "WEEKLY_OFF_CHANGE",
               "params": {"employee_id": employee_id, "target_date": day}}
    preview = client.post(january + "/simulate", json=request).json()
    repair = preview["repaired_preview"]
    assert repair is not None
    assert not any(change["employee_id"] == employee_id and change["work_date"] == day
                   and change["new_status"] != "WEEKLY_OFF" for change in repair["changes"])
    assert entry(client, january, employee_id, day)["daily_status"] == "WORKING"
    response = client.post(january + "/simulate/apply", json={
        **request, "expected_version_id": preview["version_id"], "apply_partial_repair": True,
    })
    assert response.status_code == 200
    updated = entry(client, january, employee_id, day)
    assert assignment(updated) == ("WEEKLY_OFF", 0, True, [])
    assert client.post(january + "/partial-repair", json={"target_dates": [day]}).status_code == 200
    assert assignment(entry(client, january, employee_id, day)) == assignment(updated)


def test_absence_suspends_locked_work_and_cancellation_restores_it(client, january):
    day = "2027-01-01"
    original = working_entry(client, january, day, "EMP-001")
    employee_id = original["employee_id"]
    assert client.patch(f"{january}/entries/{original['id']}", json={
        "daily_status": "WORKING", "allocations": original["allocations"],
        "is_locked": True, "expected_version_id": original["version_id"],
    }).status_code == 200
    locked = entry(client, january, employee_id, day)
    absence = client.post("/api/absences", json={
        "employee_id": employee_id, "start_date": day, "end_date": day, "absence_type": "UNAVAILABLE",
    }).json()
    repair = client.post(january + "/partial-repair", json={"target_dates": [day]})
    assert repair.status_code == 200
    assert repair.json()["error_count"] == 0
    assert repair.json()["coverage_percentage"] == 100
    assert assignment(entry(client, january, employee_id, day)) == ("UNAVAILABLE", 0, True, [])
    # A sandbox created during the absence must retain the suspended work and its lock.
    headers = {"X-Workspace-Id": "during-leave"}
    sandbox_id = client.get("/api/rosters?month=2027-01", headers=headers).json()[0]["id"]
    sandbox_leave = next(a for a in client.get("/api/absences", headers=headers).json()
                         if a["employee_id"] == employee_id and a["start_date"] == day)
    assert client.patch(f"/api/absences/{sandbox_leave['id']}", headers=headers,
                        json={"status": "CANCELLED"}).status_code == 200
    sandbox = client.get(f"/api/rosters/{sandbox_id}", headers=headers).json()
    restored = next(e for e in sandbox["entries"] if e["employee_id"] == employee_id and e["work_date"] == day)
    assert assignment(restored) == assignment(locked)
    assert entry(client, january, employee_id, day)["daily_status"] == "UNAVAILABLE"
    assert client.patch(f"/api/absences/{absence['id']}", json={"status": "CANCELLED"}).status_code == 200
    assert assignment(entry(client, january, employee_id, day)) == assignment(locked)


def test_simulated_leave_syncs_all_drafts_and_restores_each_snapshot(client, january):
    assert client.post(january + "/publish", json={}).status_code == 200
    drafts = ["/api/rosters/" + str(client.post(january + "/revise").json()["id"]) for _ in range(2)]
    day = "2027-01-14"
    employee_id = working_entry(client, january, day, "EMP-002")["employee_id"]
    first = entry(client, drafts[0], employee_id, day)
    assert client.patch(f"{drafts[0]}/entries/{first['id']}", json={
        "daily_status": "WORKING", "allocations": first["allocations"][:1],
        "is_locked": False, "expected_version_id": first["version_id"],
    }).status_code == 200
    before = [assignment(entry(client, path, employee_id, day)) for path in drafts]
    assert before[0] != before[1]
    published = client.get(january).json()
    result = client.post(drafts[1] + "/simulate/apply", json={
        "scenario_type": "EMPLOYEE_LEAVE", "apply_partial_repair": False,
        "params": {"employee_id": employee_id, "start_date": day, "end_date": day},
    })
    assert result.status_code == 200
    # Revisions created after approval must also reconcile the unchanged published source.
    drafts.append("/api/rosters/" + str(client.post(january + "/revise").json()["id"]))
    before.append(assignment(entry(client, january, employee_id, day)))
    for path in drafts:
        assert entry(client, path, employee_id, day)["daily_status"] == "PLANNED_LEAVE"
        assert client.get(path).json()["summary_metrics"]["error_count"] == result.json()["error_count"] > 0
    absence = next(a for a in client.get("/api/absences").json()
                   if a["employee_id"] == employee_id and a["start_date"] == day)
    assert client.patch(f"/api/absences/{absence['id']}", json={"status": "CANCELLED"}).status_code == 200
    assert [assignment(entry(client, path, employee_id, day)) for path in drafts] == before
    assert client.get(january).json()["version_id"] == published["version_id"]
    assert entry(client, january, employee_id, day)["daily_status"] == "WORKING"

    allocation = first["allocations"][0]
    old_version = client.get(drafts[0]).json()["version_id"]
    assert client.post(drafts[1] + "/simulate/apply", json={
        "scenario_type": "INCREASE_STAFFING", "apply_partial_repair": False,
        "params": {"brand_id": allocation["brand_id"], "process_id": allocation["process_id"],
                   "target_date": day, "new_min_coverage": 5},
    }).status_code == 200
    sibling = client.get(drafts[0]).json()
    assert sibling["version_id"] > old_version
    assert any(c["expected_staffing"] == 5 and not c["is_resolved"] for c in sibling["conflicts"])


def test_published_baseline_creates_editable_sandboxes_even_after_reset(client, january):
    assert client.post(january + "/publish", json={}).status_code == 200
    headers = {"X-Workspace-Id": "new-reviewer"}
    for reset in (False, True):
        if reset:
            assert client.post("/api/demo/reset", headers=headers).status_code == 200
        copy = client.get("/api/rosters?month=2027-01", headers=headers).json()[0]
        assert copy["status"] == "VALIDATED"
        assert copy["summary_metrics"]["error_count"] == 0
        response = client.post("/api/demo/scenarios/single_resource_leave", headers=headers)
        assert response.status_code == 200 and response.json()["error_count"] > 0
        baseline = client.get(january).json()
        assert baseline["status"] == "PUBLISHED" and baseline["summary_metrics"]["error_count"] == 0


def test_admin_workflow_and_sandbox_permissions(client, db_session):
    seed_database(db_session, generate_initial_roster=False)
    sandbox = {"X-Workspace-Id": "qa-admin"}

    def create(resource, **values):
        response = client.post("/api/" + resource, json=values)
        assert response.status_code == 201, response.text
        return response.json()["id"]

    pod = create("pods", code="QA", name="QA Pod")
    employee = create("employees", employee_code="QA1", name="Reviewer",
                      pod_id=pod, email="reviewer@example.com")
    brand = create("brands", code="QA", name="QA Brand", pod_id=pod)
    process = create("processes", code="QA", name="QA Process")
    config = create("brand-process-configs", brand_id=brand, process_id=process)
    allocation = create("allocations", employee_id=employee, brand_process_config_id=config)
    rule = client.get("/api/weekly-off-rules").json()[0]["id"]
    for path, patch in [
        (f"employees/{employee}", {"weekly_off_count": 2}),
        (f"pods/{pod}", {"name": "Updated Pod"}),
        (f"brands/{brand}", {"name": "Updated Brand"}),
        (f"allocations/{allocation}", {"priority_rank": 2}),
        (f"brand-process-configs/{config}", {"min_coverage_default": 2}),
        (f"weekly-off-rules/{rule}", {"min_offs_per_week": 2}),
    ]:
        assert client.patch("/api/" + path, headers=sandbox, json=patch).status_code == 403
        response = client.patch("/api/" + path, json=patch)
        assert response.status_code == 200, response.text
        assert all(response.json()[key] == value for key, value in patch.items())

    day = "2027-02-03"
    for resource, payload in [
        ("holidays", {"name": "Review holiday", "holiday_date": day}),
        ("coverage-overrides", {"override_date": day, "brand_process_config_id": config, "min_coverage": 3}),
        ("absences", {"employee_id": employee, "start_date": day, "end_date": day, "absence_type": "APPROVED_COMP_OFF"}),
    ]:
        path = "/api/" + resource
        response = client.post(path, headers=sandbox, json=payload)
        assert response.status_code == 201, response.text
        obj_id = response.json()["id"]
        assert all(row["id"] != obj_id for row in client.get(path).json())
        target = f"{path}/{obj_id}"
        if resource == "absences":
            assert client.patch(target, headers=sandbox, json={"status": "CANCELLED"}).is_success
        else:
            assert client.delete(target, headers=sandbox).is_success
