from datetime import date
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.workspace import ensure_workspace_initialized, get_workspace_id
from app.database.session import get_db
from app.models.org import Employee
from app.models.roster import ManualAssignmentLock, Roster, RosterAuditLog, RosterEntry
from app.models.rules import CoverageOverride, EmployeeAbsence, PublicHoliday
from app.services.roster_service import log_audit, validate_roster
from app.services.simulation_service import run_partial_repair
from scripts.seed import reset_demo_database

router = APIRouter(prefix="/demo", tags=["Demo Scenarios & Isolated Reset"])


def _reset_single_workspace(db: Session, workspace_id: str) -> Dict[str, Any]:
    if workspace_id == "default":
        return reset_demo_database(db)

    # Delete ONLY caller's isolated workspace data; never touch 'default' or other reviewers
    db.query(RosterAuditLog).filter(RosterAuditLog.workspace_id == workspace_id).delete()
    db.query(ManualAssignmentLock).filter(ManualAssignmentLock.workspace_id == workspace_id).delete()
    for r in db.scalars(select(Roster).where(Roster.workspace_id == workspace_id)).all():
        db.delete(r)
    db.query(EmployeeAbsence).filter(EmployeeAbsence.workspace_id == workspace_id).delete()
    db.query(CoverageOverride).filter(CoverageOverride.workspace_id == workspace_id).delete()
    db.query(PublicHoliday).filter(PublicHoliday.workspace_id == workspace_id).delete()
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
async def api_trigger_scenario(
    scenario_key: str,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ensure_workspace_initialized(db, workspace_id)

    if scenario_key == "normal":
        res = await run_in_threadpool(_reset_single_workspace, db, workspace_id)
        roster = db.scalar(
            select(Roster)
            .where(Roster.workspace_id == workspace_id, Roster.month == "2027-01")
            .order_by(Roster.revision_number.desc())
        )
        return {
            "scenario": "normal",
            "workspace_id": workspace_id,
            "message": "Clean baseline Jan 2027 dataset & validated feasible roster restored.",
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

    if scenario_key == "single_resource_leave":
        emp = db.scalar(select(Employee).where(Employee.employee_code == "EMP-002"))
        if not emp:
            raise HTTPException(status_code=404, detail="EMP-002 not found")
        target_dates = [date(2027, 1, 14), date(2027, 1, 15)]
        db.add(
            EmployeeAbsence(
                workspace_id=workspace_id,
                employee_id=emp.id,
                start_date=target_dates[0],
                end_date=target_dates[1],
                absence_type="PLANNED_LEAVE",
                status="APPROVED",
                reason="Demo Scenario: Emergency leave for single-resource GlowAura specialist",
            )
        )
        for td in target_dates:
            ent = db.scalar(
                select(RosterEntry)
                .options(selectinload(RosterEntry.allocations))
                .where(RosterEntry.roster_id == roster.id, RosterEntry.employee_id == emp.id, RosterEntry.work_date == td)
            )
            if ent:
                ent.daily_status = "PLANNED_LEAVE"
                ent.total_workload_units = 0
                ent.allocations.clear()
        db.flush()
        _, summary = validate_roster(db, roster.id)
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
        db.add(
            EmployeeAbsence(
                workspace_id=workspace_id,
                employee_id=emp.id,
                start_date=td,
                end_date=td,
                absence_type="UNAVAILABLE",
                status="APPROVED",
                reason="Demo Scenario: Cross-brand employee (Kaya Pure + Zest Organics) unavailable",
            )
        )
        ent = db.scalar(
            select(RosterEntry)
            .options(selectinload(RosterEntry.allocations))
            .where(RosterEntry.roster_id == roster.id, RosterEntry.employee_id == emp.id, RosterEntry.work_date == td)
        )
        if ent:
            ent.daily_status = "UNAVAILABLE"
            ent.total_workload_units = 0
            ent.allocations.clear()
        db.flush()
        _, summary = validate_roster(db, roster.id)
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "Neha Kapoor (EMP-004, cross-brand KAYA + ZEST) unavailable on Jan 19. Multi-brand ripple conflict flagged.",
            "error_count": summary.error_count,
        }

    if scenario_key == "no_eligible_backup":
        td = date(2027, 1, 20)
        for code in ("EMP-011", "EMP-031", "EMP-030"):
            emp = db.scalar(select(Employee).where(Employee.employee_code == code))
            if not emp:
                continue
            db.add(
                EmployeeAbsence(
                    workspace_id=workspace_id,
                    employee_id=emp.id,
                    start_date=td,
                    end_date=td,
                    absence_type="UNAVAILABLE",
                    status="APPROVED",
                    reason="Demo Scenario: Simultaneous unavailability leaving zero eligible backup",
                )
            )
            ent = db.scalar(
                select(RosterEntry)
                .options(selectinload(RosterEntry.allocations))
                .where(RosterEntry.roster_id == roster.id, RosterEntry.employee_id == emp.id, RosterEntry.work_date == td)
            )
            if ent:
                ent.daily_status = "UNAVAILABLE"
                ent.total_workload_units = 0
                ent.allocations.clear()
        db.flush()
        _, summary = validate_roster(db, roster.id)
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "EMP-011 + Pod Beta relief backups unavailable on Jan 20 — exact unresolvable shortage detected.",
            "error_count": summary.error_count,
        }

    if scenario_key == "backup_recovery":
        repair_res = await run_in_threadpool(run_partial_repair, db, roster_id=roster.id, target_dates=None)
        log_audit(db, roster.id, "DEMO_RECOVERY", "Roster", roster.id, repair_res, workspace_id=workspace_id)
        db.commit()
        return {
            "scenario": scenario_key,
            "roster_id": roster.id,
            "message": "Localized partial repair executed to recover open gaps using eligible relief capacity.",
            "repair_result": repair_res,
        }

    raise HTTPException(status_code=400, detail=f"Unknown scenario '{scenario_key}'")
