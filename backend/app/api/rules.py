from datetime import timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.workspace import ensure_workspace_initialized, get_workspace_id
from app.database.session import get_db
from app.models.roster import Roster, RosterEntry
from app.models.rules import (
    BrandProcessConfig,
    CoverageOverride,
    EmployeeAbsence,
    PublicHoliday,
    WeeklyOffRule,
)
from app.schemas.org_rules import (
    AbsenceCreate,
    AbsenceOut,
    AbsenceUpdate,
    BrandProcessConfigCreate,
    BrandProcessConfigOut,
    BrandProcessConfigUpdate,
    CoverageOverrideCreate,
    CoverageOverrideOut,
    PublicHolidayCreate,
    PublicHolidayOut,
    WeeklyOffRuleOut,
    WeeklyOffRuleUpdate,
)
from app.services.roster_service import log_audit, validate_roster

router = APIRouter(tags=["Operating Rules, Holidays & Absences"])


def _revalidate_active_drafts(
    db: Session,
    workspace_id: str = "default",
    sync_absence: EmployeeAbsence | None = None,
) -> None:
    drafts = db.scalars(
        select(Roster).where(
            Roster.workspace_id == workspace_id,
            Roster.status.in_(["DRAFT", "VALIDATED"]),
        )
    ).all()
    for roster in drafts:
        if sync_absence is not None and sync_absence.status == "APPROVED":
            cur = sync_absence.start_date
            while cur <= sync_absence.end_date:
                ent = db.scalar(
                    select(RosterEntry)
                    .options(selectinload(RosterEntry.allocations))
                    .where(
                        RosterEntry.roster_id == roster.id,
                        RosterEntry.employee_id == sync_absence.employee_id,
                        RosterEntry.work_date == cur,
                    )
                )
                if ent is not None and ent.daily_status in ("WORKING", "STANDBY"):
                    ent.daily_status = (
                        "COMP_OFF" if sync_absence.absence_type == "APPROVED_COMP_OFF" else "PLANNED_LEAVE"
                    )
                    ent.total_workload_units = 0
                    ent.allocations.clear()
                    ent.version_id += 1
                cur += timedelta(days=1)
        db.flush()
        validate_roster(db, roster.id)


# --- Brand Process Configs ---
@router.get("/brand-process-configs", response_model=List[BrandProcessConfigOut])
def list_configs(brand_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(BrandProcessConfig).where(BrandProcessConfig.is_active.is_(True)).order_by(BrandProcessConfig.id)
    if brand_id is not None:
        stmt = stmt.where(BrandProcessConfig.brand_id == brand_id)
    return db.scalars(stmt).all()


@router.post("/brand-process-configs", response_model=BrandProcessConfigOut, status_code=201)
def create_config(
    payload: BrandProcessConfigCreate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    existing = db.scalar(
        select(BrandProcessConfig).where(
            BrandProcessConfig.brand_id == payload.brand_id,
            BrandProcessConfig.process_id == payload.process_id,
        )
    )
    if existing is not None:
        for k, v in payload.model_dump().items():
            setattr(existing, k, v)
        existing.is_active = True
        existing.version_id += 1
        db.commit()
        _revalidate_active_drafts(db, workspace_id=workspace_id)
        db.refresh(existing)
        return existing

    cfg = BrandProcessConfig(**payload.model_dump())
    db.add(cfg)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    db.refresh(cfg)
    return cfg


@router.patch("/brand-process-configs/{config_id}", response_model=BrandProcessConfigOut)
def update_config(
    config_id: int,
    payload: BrandProcessConfigUpdate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    cfg = db.scalar(select(BrandProcessConfig).where(BrandProcessConfig.id == config_id))
    if not cfg:
        raise HTTPException(status_code=404, detail="Config not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(cfg, k, v)
    cfg.version_id += 1
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    db.refresh(cfg)
    return cfg


# --- Coverage Overrides (workspace-isolated) ---
@router.get("/coverage-overrides", response_model=List[CoverageOverrideOut])
def list_overrides(workspace_id: str = Depends(get_workspace_id), db: Session = Depends(get_db)):
    ensure_workspace_initialized(db, workspace_id)
    return db.scalars(
        select(CoverageOverride)
        .where(CoverageOverride.workspace_id == workspace_id)
        .order_by(CoverageOverride.override_date)
    ).all()


@router.post("/coverage-overrides", response_model=CoverageOverrideOut, status_code=201)
def create_override(
    payload: CoverageOverrideCreate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    existing = db.scalar(
        select(CoverageOverride).where(
            CoverageOverride.workspace_id == workspace_id,
            CoverageOverride.brand_process_config_id == payload.brand_process_config_id,
            CoverageOverride.override_date == payload.override_date,
        )
    )
    if existing is not None:
        existing.min_coverage = payload.min_coverage
        existing.reason = payload.reason
        db.commit()
        _revalidate_active_drafts(db, workspace_id=workspace_id)
        db.refresh(existing)
        return existing
    ov = CoverageOverride(workspace_id=workspace_id, **payload.model_dump())
    db.add(ov)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    db.refresh(ov)
    return ov


@router.delete("/coverage-overrides/{override_id}")
def delete_override(
    override_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    ov = db.scalar(
        select(CoverageOverride).where(
            CoverageOverride.id == override_id,
            CoverageOverride.workspace_id == workspace_id,
        )
    )
    if not ov:
        raise HTTPException(status_code=404, detail="Override not found")
    db.delete(ov)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    return {"deleted": override_id}


# --- Public Holidays (workspace-isolated) ---
@router.get("/holidays", response_model=List[PublicHolidayOut])
def list_holidays(workspace_id: str = Depends(get_workspace_id), db: Session = Depends(get_db)):
    ensure_workspace_initialized(db, workspace_id)
    return db.scalars(
        select(PublicHoliday)
        .where(PublicHoliday.workspace_id == workspace_id, PublicHoliday.is_active.is_(True))
        .order_by(PublicHoliday.holiday_date)
    ).all()


@router.post("/holidays", response_model=PublicHolidayOut, status_code=201)
def create_holiday(
    payload: PublicHolidayCreate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    existing = db.scalar(
        select(PublicHoliday).where(
            PublicHoliday.workspace_id == workspace_id,
            PublicHoliday.holiday_date == payload.holiday_date,
        )
    )
    if existing is not None:
        existing.name = payload.name
        existing.region = payload.region
        existing.is_active = True
        db.commit()
        _revalidate_active_drafts(db, workspace_id=workspace_id)
        db.refresh(existing)
        return existing
    hol = PublicHoliday(workspace_id=workspace_id, **payload.model_dump())
    db.add(hol)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    db.refresh(hol)
    return hol


@router.delete("/holidays/{holiday_id}")
def delete_holiday(
    holiday_id: int,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    hol = db.scalar(
        select(PublicHoliday).where(PublicHoliday.id == holiday_id, PublicHoliday.workspace_id == workspace_id)
    )
    if not hol:
        raise HTTPException(status_code=404, detail="Holiday not found")
    hol.is_active = False
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    return {"deactivated": holiday_id}


# --- Employee Absences (workspace-isolated) ---
@router.get("/absences", response_model=List[AbsenceOut])
def list_absences(
    employee_id: int | None = None,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    stmt = (
        select(EmployeeAbsence)
        .where(EmployeeAbsence.workspace_id == workspace_id)
        .order_by(EmployeeAbsence.start_date.desc())
    )
    if employee_id is not None:
        stmt = stmt.where(EmployeeAbsence.employee_id == employee_id)
    return db.scalars(stmt).all()


@router.post("/absences", response_model=AbsenceOut, status_code=201)
def create_absence(
    payload: AbsenceCreate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=422, detail="end_date cannot be before start_date")
    ab = EmployeeAbsence(workspace_id=workspace_id, **payload.model_dump())
    db.add(ab)
    db.flush()
    log_audit(
        db,
        None,
        "CREATE_ABSENCE",
        "EmployeeAbsence",
        ab.id,
        payload.model_dump(mode="json"),
        workspace_id=workspace_id,
    )
    db.commit()
    if ab.status == "APPROVED":
        _revalidate_active_drafts(db, workspace_id=workspace_id, sync_absence=ab)
    db.refresh(ab)
    return ab


@router.patch("/absences/{absence_id}", response_model=AbsenceOut)
def update_absence(
    absence_id: int,
    payload: AbsenceUpdate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    ab = db.scalar(
        select(EmployeeAbsence).where(
            EmployeeAbsence.id == absence_id,
            EmployeeAbsence.workspace_id == workspace_id,
        )
    )
    if not ab:
        raise HTTPException(status_code=404, detail="Absence not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(ab, k, v)
    ab.version_id += 1
    log_audit(db, None, "UPDATE_ABSENCE", "EmployeeAbsence", ab.id, {"status": ab.status}, workspace_id=workspace_id)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id, sync_absence=ab if ab.status == "APPROVED" else None)
    db.refresh(ab)
    return ab


# --- Weekly Off Rules ---
@router.get("/weekly-off-rules", response_model=List[WeeklyOffRuleOut])
def list_weekly_off_rules(db: Session = Depends(get_db)):
    return db.scalars(select(WeeklyOffRule).order_by(WeeklyOffRule.id)).all()


@router.patch("/weekly-off-rules/{rule_id}", response_model=WeeklyOffRuleOut)
def update_weekly_off_rule(
    rule_id: int,
    payload: WeeklyOffRuleUpdate,
    workspace_id: str = Depends(get_workspace_id),
    db: Session = Depends(get_db),
):
    ensure_workspace_initialized(db, workspace_id)
    rule = db.scalar(select(WeeklyOffRule).where(WeeklyOffRule.id == rule_id))
    if not rule:
        raise HTTPException(status_code=404, detail="Weekly off rule not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    db.commit()
    _revalidate_active_drafts(db, workspace_id=workspace_id)
    db.refresh(rule)
    return rule
