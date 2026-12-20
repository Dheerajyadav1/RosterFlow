from datetime import date
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.workspace import ensure_workspace_initialized, get_workspace_id
from app.database.session import get_db
from app.models.org import Employee
from app.models.roster import Roster
from app.models.rules import EmployeeAbsence
from app.services.draft_service import lock_active_drafts, refresh_drafts
from app.services.roster_service import lock_editable_roster, log_audit
from app.services.simulation_service import run_partial_repair
from scripts.seed import clear_workspace, reset_demo_database

router = APIRouter(prefix="/demo", tags=["Demo Scenarios & Isolated Reset"])


def _ensure_scenario_absence(
    db: Session,
    workspace_id: str,
    employee_id: int,
    start_date: date,
    end_date: date,
    absence_type: str,
    reason: str,
) -> EmployeeAbsence:
    existing = db.scalar(
        select(EmployeeAbsence).where(
            EmployeeAbsence.workspace_id == workspace_id,
            EmployeeAbsence.employee_id == employee_id,
            EmployeeAbsence.start_date == start_date,
            EmployeeAbsence.end_date == end_date,
            EmployeeAbsence.absence_type == absence_type,
            EmployeeAbsence.status == "APPROVED",
        )
    )
    if existing is not None:
        return existing
    absence = EmployeeAbsence(
        workspace_id=workspace_id,
        employee_id=employee_id,
        start_date=start_date,
        end_date=end_date,
        absence_type=absence_type,
        status="APPROVED",
        reason=reason,
    )
    db.add(absence)
    return absence


def _reset_single_workspace(db: Session, workspace_id: str) -> Dict[str, Any]:
    if workspace_id == "default":
        return reset_demo_database(db)

    clear_workspace(db, workspace_id)
    db.commit()
    ensure_workspace_initialized(db, workspace_id)
    return {"workspace_id": workspace_id, "reset": True}


@router.post("/reset")
def api_reset_demo(
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Explicit isolated demo reset: resets ONLY the caller's own workspace data."""
    res = _reset_single_workspace(db, workspace_id)
    return {"status": "reset_complete", "workspace_id": workspace_id, "details": res}


@router.post("/scenarios/{scenario_key}")
def api_trigger_scenario(
    scenario_key: str,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ensure_workspace_initialized(db, workspace_id)

    if scenario_key == "normal":
        res = _reset_single_workspace(db, workspace_id)
        roster = db.scalar(
            select(Roster)
            .where(Roster.workspace_id == workspace_id, Roster.month == "2027-01")
            .order_by(Roster.revision_number.desc())
        )
        return {
            "scenario": "normal",
            "workspace_id": workspace_id,
            "message": ("January baseline restored and validated without blocking errors."
                        if roster and roster.summary_metrics.get("error_count") == 0
                        else "Baseline restored with unresolved issues. Review conflicts before publishing."),
            "roster_id": roster.id if roster else None,
            "details": res,
        }

    roster = db.scalar(
        select(Roster)
        .where(Roster.workspace_id == workspace_id, Roster.month == "2027-01", Roster.status != "ARCHIVED")
        .order_by(Roster.revision_number.desc())
    )
    if roster is None:
        raise HTTPException(status_code=404, detail="No Jan 2027 roster found. Run reset or generate first.")
    drafts = lock_active_drafts(db, workspace_id, roster.month)
    roster = lock_editable_roster(db, roster.id)

    if scenario_key == "single_resource_leave":
        emp = db.scalar(select(Employee).where(Employee.employee_code == "EMP-002"))
        if not emp:
            raise HTTPException(status_code=404, detail="EMP-002 not found")
        target_dates = [date(2027, 1, 14), date(2027, 1, 15)]
        absence = _ensure_scenario_absence(
            db,
            workspace_id=workspace_id,
            employee_id=emp.id,
            start_date=target_dates[0],
            end_date=target_dates[1],
            absence_type="PLANNED_LEAVE",
            reason="Demo Scenario: Emergency leave for single-resource GlowAura specialist",
        )
        summary = refresh_drafts(db, drafts, [absence])[roster.id]
        db.commit()
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "Ananya Sharma (EMP-002, sole GlowAura specialist) placed on leave Jan 14-15. Coverage gaps flagged with backup candidates.",
            "error_count": summary.error_count,
        }

    if scenario_key == "multi_brand_disruption":
        emp = db.scalar(select(Employee).where(Employee.employee_code == "EMP-004"))
        if not emp:
            raise HTTPException(status_code=404, detail="EMP-004 not found")
        td = date(2027, 1, 19)
        absence = _ensure_scenario_absence(
            db,
            workspace_id=workspace_id,
            employee_id=emp.id,
            start_date=td,
            end_date=td,
            absence_type="UNAVAILABLE",
            reason="Demo Scenario: Cross-brand employee (Kaya Pure + Zest Organics) unavailable",
        )
        summary = refresh_drafts(db, drafts, [absence])[roster.id]
        db.commit()
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "Neha Kapoor (EMP-004, cross-brand KAYA + ZEST) unavailable on Jan 19. Multi-brand ripple conflict flagged.",
            "error_count": summary.error_count,
        }

    if scenario_key == "no_eligible_backup":
        changes = []
        td = date(2027, 1, 20)
        for code in ("EMP-011", "EMP-031", "EMP-030"):
            emp = db.scalar(select(Employee).where(Employee.employee_code == code))
            if not emp:
                continue
            absence = _ensure_scenario_absence(
                db,
                workspace_id=workspace_id,
                employee_id=emp.id,
                start_date=td,
                end_date=td,
                absence_type="UNAVAILABLE",
                reason="Demo Scenario: Simultaneous unavailability leaving zero eligible backup",
            )
            changes.append(absence)
        summary = refresh_drafts(db, drafts, changes)[roster.id]
        db.commit()
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "EMP-011 + Pod Beta relief backups unavailable on Jan 20 — exact unresolvable shortage detected.",
            "error_count": summary.error_count,
        }

    if scenario_key == "backup_recovery":
        repair_res = run_partial_repair(db, roster_id=roster.id, target_dates=None)
        log_audit(db, roster.id, "DEMO_RECOVERY", "Roster", roster.id, repair_res, workspace_id=workspace_id)
        db.commit()
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "Localized partial repair executed to recover open gaps using eligible relief capacity.",
            "repair_result": repair_res,
        }

    raise HTTPException(status_code=400, detail=f"Unknown scenario '{scenario_key}'")
