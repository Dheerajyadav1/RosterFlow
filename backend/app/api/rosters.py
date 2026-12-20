from datetime import date
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.workspace import ensure_workspace_initialized, get_workspace_id
from app.database.session import get_db
from app.models.org import Brand, Process
from app.models.roster import Roster, RosterAllocation, RosterAuditLog, RosterConflict, RosterEntry
from app.scheduling.calendar_service import required_staffing_on_date
from app.schemas.roster import (
    ApplyBackupRequest,
    ApplyWhatIfRequest,
    AuditLogOut,
    PartialRepairRequest,
    RosterConflictOut,
    RosterDetailOut,
    RosterEntryOut,
    RosterEntryUpdateRequest,
    RosterGenerateRequest,
    RosterPublishRequest,
    RosterSummaryOut,
    SchedulingRunOut,
    WhatIfRequest,
)
from app.services.ai_explainer import explain_conflict_with_fallback
from app.services.backup_service import apply_backup_replacement, recommend_backups
from app.scheduling.validator_service import IndependentValidatorService
from app.services.draft_service import revise_published_roster
from app.services.roster_service import (
    _entries_to_snapshots,
    export_roster_csv,
    generate_roster,
    load_scheduling_context,
    publish_roster,
    update_roster_entry,
    validate_roster,
)
from app.services.simulation_service import apply_what_if_change, run_partial_repair, simulate_what_if

router = APIRouter(prefix="/rosters", tags=["Rosters & Scheduling"])


def _require_workspace_roster(db: Session, roster_id: int, workspace_id: str) -> Roster:
    roster = db.scalar(select(Roster).where(Roster.id == roster_id, Roster.workspace_id == workspace_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    return roster


@router.get("", response_model=List[RosterSummaryOut])
def list_rosters(
    month: str | None = None,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    stmt = (
        select(Roster)
        .where(Roster.workspace_id == workspace_id)
        .order_by(Roster.month.desc(), Roster.revision_number.desc())
    )
    if month:
        stmt = stmt.where(Roster.month == month)
    return db.scalars(stmt).all()


@router.post("/generate", status_code=201)
async def api_generate_roster(
    payload: RosterGenerateRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(ensure_workspace_initialized, db, workspace_id)
    roster, run, summary = await run_in_threadpool(
        generate_roster,
        db,
        month=payload.month,
        name=payload.name,
        timeout_seconds=payload.timeout_seconds,
        workspace_id=workspace_id,
    )
    return {
        "roster": RosterSummaryOut.model_validate(roster),
        "scheduling_run": SchedulingRunOut.model_validate(run),
        "validation": {
            **summary.coverage_metrics(),
            "error_count": summary.error_count,
            "warning_count": summary.warning_count,
            "is_publishable": summary.is_publishable,
        },
    }


@router.get("/{roster_id}", response_model=RosterDetailOut)
def get_roster(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    roster = db.scalar(
        select(Roster)
        .options(
            selectinload(Roster.entries)
            .selectinload(RosterEntry.allocations)
            .selectinload(RosterAllocation.brand_process_config),
            selectinload(Roster.conflicts),
            selectinload(Roster.scheduling_runs),
        )
        .where(Roster.id == roster_id, Roster.workspace_id == workspace_id)
    )
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    return roster


@router.get("/{roster_id}/coverage-analysis")
def get_coverage_analysis(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ensure_workspace_initialized(db, workspace_id)
    roster = db.scalar(select(Roster).where(Roster.id == roster_id, Roster.workspace_id == workspace_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")

    (
        dates, employees, cfg_specs, allocations, absences, holiday_set,
        _, prior_work, prior_rest, pod_rules, company_rule,
    ) = load_scheduling_context(db, roster.month, workspace_id=workspace_id, roster_id=roster_id)

    entries = db.scalars(
        select(RosterEntry)
        .options(selectinload(RosterEntry.allocations).selectinload(RosterAllocation.brand_process_config))
        .where(RosterEntry.roster_id == roster_id)
    ).all()

    summary = IndependentValidatorService().validate(
        dates, employees, cfg_specs, allocations, absences, holiday_set,
        _entries_to_snapshots(entries), pod_rules, company_rule, prior_work, prior_rest,
    )
    actual_map = summary.eligible_staffing

    brand_map = {b.id: b for b in db.scalars(select(Brand)).all()}
    proc_map = {p.id: p for p in db.scalars(select(Process)).all()}

    rows = []
    for cfg in sorted(cfg_specs, key=lambda c: (c.brand_id, c.process_id)):
        daily = []
        met_days = 0
        req_days = 0
        for d in dates:
            operating, req = required_staffing_on_date(cfg, d, holiday_set)
            actual = actual_map.get((cfg.config_id, d), 0)
            if not operating or req == 0:
                cell_status = "CLOSED"
            elif actual >= req:
                cell_status = "COVERED"
                met_days += 1
                req_days += 1
            elif actual > 0:
                cell_status = "UNDERSTAFFED"
                req_days += 1
            else:
                cell_status = "GAP"
                req_days += 1
            daily.append({"date": d.isoformat(), "required": req, "actual": actual, "status": cell_status})
        rows.append(
            {
                "brand_id": cfg.brand_id,
                "brand_name": brand_map[cfg.brand_id].name if cfg.brand_id in brand_map else cfg.brand_name,
                "brand_code": cfg.brand_code,
                "pod_id": cfg.brand_pod_id,
                "is_single_resource": cfg.is_single_resource,
                "process_id": cfg.process_id,
                "process_code": proc_map[cfg.process_id].code if cfg.process_id in proc_map else cfg.process_code,
                "calendar_type": cfg.calendar_type,
                "met_days": met_days,
                "required_days": req_days,
                "daily": daily,
            }
        )

    return {"roster_id": roster.id, "month": roster.month, "dates": [d.isoformat() for d in dates], "rows": rows, "metrics": summary.coverage_metrics()}


@router.post("/{roster_id}/validate")
def api_validate_roster(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    roster = db.scalar(select(Roster).where(Roster.id == roster_id, Roster.workspace_id == workspace_id))
    if roster is None:
        raise HTTPException(status_code=404, detail="Roster not found")
    roster, summary = validate_roster(db, roster_id)
    return {
        "roster": RosterSummaryOut.model_validate(roster),
        "error_count": summary.error_count,
        "warning_count": summary.warning_count,
        **summary.coverage_metrics(),
        "is_publishable": summary.is_publishable,
    }


@router.post("/{roster_id}/publish", response_model=RosterSummaryOut)
def api_publish_roster(
    roster_id: int,
    payload: RosterPublishRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return publish_roster(db, roster_id, expected_version_id=payload.expected_version_id)


@router.post("/{roster_id}/revise", response_model=RosterSummaryOut, status_code=201)
def api_revise_roster(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return revise_published_roster(db, roster_id)


@router.patch("/{roster_id}/entries/{entry_id}")
def api_update_entry(
    roster_id: int,
    entry_id: int,
    payload: RosterEntryUpdateRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    entry, summary = update_roster_entry(
        db=db,
        roster_id=roster_id,
        entry_id=entry_id,
        daily_status=payload.daily_status,
        allocations=[a.model_dump() for a in payload.allocations],
        is_locked=payload.is_locked,
        override_note=payload.override_note,
        expected_version_id=payload.expected_version_id,
    )
    return {
        "entry": RosterEntryOut.model_validate(entry),
        "validation": {
            **summary.coverage_metrics(),
            "error_count": summary.error_count,
            "warning_count": summary.warning_count,
            "is_publishable": summary.is_publishable,
        },
    }


@router.get("/{roster_id}/conflicts", response_model=List[RosterConflictOut])
def api_list_conflicts(
    roster_id: int,
    include_resolved: bool = False,
    severity: str | None = None,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    stmt = select(RosterConflict).where(RosterConflict.roster_id == roster_id)
    if not include_resolved:
        stmt = stmt.where(RosterConflict.is_resolved.is_(False))
    if severity:
        stmt = stmt.where(RosterConflict.severity == severity)
    stmt = stmt.order_by(RosterConflict.severity, RosterConflict.conflict_date)
    return db.scalars(stmt).all()


@router.get("/{roster_id}/conflicts/{conflict_id}/explain")
def api_explain_conflict(
    roster_id: int,
    conflict_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    conflict = db.scalar(
        select(RosterConflict).where(RosterConflict.id == conflict_id, RosterConflict.roster_id == roster_id)
    )
    if conflict is None:
        raise HTTPException(status_code=404, detail="Conflict not found")

    candidates = []
    if conflict.brand_id and conflict.process_id:
        rec = recommend_backups(
            db,
            roster_id=roster_id,
            target_date=conflict.conflict_date,
            brand_id=conflict.brand_id,
            process_id=conflict.process_id,
        )
        candidates = rec["candidates"]

    conflict_dict = {
        "conflict_date": conflict.conflict_date.isoformat(),
        "severity": conflict.severity,
        "conflict_type": conflict.conflict_type,
        "explanation": conflict.explanation,
        "expected_staffing": conflict.expected_staffing,
        "actual_staffing": conflict.actual_staffing,
        "shortage": conflict.shortage,
    }
    return explain_conflict_with_fallback(conflict_dict, candidates)


@router.get("/{roster_id}/backups")
def api_recommend_backups(
    roster_id: int,
    target_date: date,
    brand_id: int,
    process_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return recommend_backups(db, roster_id=roster_id, target_date=target_date, brand_id=brand_id, process_id=process_id)


@router.post("/{roster_id}/backups/apply")
def api_apply_backup(
    roster_id: int,
    payload: ApplyBackupRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return apply_backup_replacement(
        db=db,
        roster_id=roster_id,
        target_date=payload.target_date,
        brand_id=payload.brand_id,
        process_id=payload.process_id,
        candidate_employee_id=payload.candidate_employee_id,
        conflict_id=payload.conflict_id,
        expected_version_id=payload.expected_version_id,
        lock_assignment=payload.lock_assignment,
    )


@router.post("/{roster_id}/simulate")
async def api_simulate_what_if(
    roster_id: int,
    payload: WhatIfRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(ensure_workspace_initialized, db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return await run_in_threadpool(
        simulate_what_if,
        db=db,
        roster_id=roster_id,
        scenario_type=payload.scenario_type,
        params=payload.params,
        run_partial_repair=payload.run_partial_repair,
    )


@router.post("/{roster_id}/simulate/apply")
async def api_apply_what_if(
    roster_id: int,
    payload: ApplyWhatIfRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(ensure_workspace_initialized, db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return await run_in_threadpool(
        apply_what_if_change,
        db=db,
        roster_id=roster_id,
        scenario_type=payload.scenario_type,
        params=payload.params,
        apply_partial_repair=payload.apply_partial_repair,
        expected_version_id=payload.expected_version_id,
    )


@router.post("/{roster_id}/partial-repair")
async def api_partial_repair(
    roster_id: int,
    payload: PartialRepairRequest,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(ensure_workspace_initialized, db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    dates_set = set(payload.target_dates) if payload.target_dates else None
    return await run_in_threadpool(run_partial_repair, db, roster_id=roster_id, target_dates=dates_set)


@router.get("/{roster_id}/audit-logs", response_model=List[AuditLogOut])
def api_audit_logs(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    return db.scalars(
        select(RosterAuditLog)
        .where(
            RosterAuditLog.workspace_id == workspace_id,
            (RosterAuditLog.roster_id == roster_id) | (RosterAuditLog.roster_id.is_(None)),
        )
        .order_by(RosterAuditLog.created_at.desc())
        .limit(100)
    ).all()


@router.get("/{roster_id}/export/csv")
def api_export_csv(
    roster_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    _require_workspace_roster(db, roster_id, workspace_id)
    csv_text = export_roster_csv(db, roster_id)
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="roster-{roster_id}.csv"'},
    )
