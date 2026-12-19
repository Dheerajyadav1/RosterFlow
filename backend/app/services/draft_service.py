"""Synchronize workspace changes without committing the caller's transaction."""

from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.roster import ManualAssignmentLock, Roster, RosterAllocation, RosterAuditLog, RosterEntry
from app.models.rules import EmployeeAbsence
from app.scheduling.calendar_service import parse_month_dates
from app.scheduling.validator_service import ValidationSummary
from app.services.roster_service import lock_roster_month, log_audit, validate_roster


ABSENCE_STATUS = {
    "APPROVED_COMP_OFF": "COMP_OFF",
    "PLANNED_LEAVE": "PLANNED_LEAVE",
    "UNAVAILABLE": "UNAVAILABLE",
}


def _sync_absence(db: Session, roster: Roster, change: EmployeeAbsence) -> None:
    entries = db.scalars(
        select(RosterEntry).options(selectinload(RosterEntry.allocations))
        .where(RosterEntry.roster_id == roster.id, RosterEntry.employee_id == change.employee_id,
               RosterEntry.work_date.between(change.start_date, change.end_date))
    ).all()
    approvals = db.scalars(
        select(EmployeeAbsence).where(
            EmployeeAbsence.workspace_id == roster.workspace_id,
            EmployeeAbsence.employee_id == change.employee_id,
            EmployeeAbsence.status == "APPROVED",
            EmployeeAbsence.end_date >= change.start_date,
            EmployeeAbsence.start_date <= change.end_date,
        ).order_by(EmployeeAbsence.id.desc())
    ).all()
    for entry in entries:
        active = next((a for a in approvals if a.start_date <= entry.work_date <= a.end_date), None)
        if active:
            status = ABSENCE_STATUS[active.absence_type]
            if entry.daily_status == status:
                continue
            if entry.daily_status not in ABSENCE_STATUS.values():
                log_audit(db, roster.id, "BEFORE_ABSENCE", "RosterEntry", entry.id, {
                    "status": entry.daily_status,
                    "allocations": [{
                        "brand_process_config_id": a.brand_process_config_id,
                        "allocation_source": a.allocation_source,
                        "workload_units": a.workload_units,
                    } for a in entry.allocations],
                }, workspace_id=roster.workspace_id)
            entry.daily_status = status
            entry.allocations.clear()
            entry.total_workload_units = 0
        elif entry.daily_status in ABSENCE_STATUS.values():
            previous = db.scalar(
                select(RosterAuditLog.details).where(
                    RosterAuditLog.roster_id == roster.id,
                    RosterAuditLog.entity_id == str(entry.id),
                    RosterAuditLog.action_type == "BEFORE_ABSENCE",
                ).order_by(RosterAuditLog.id.desc()).limit(1)
            )
            # Seeded leave may predate the roster. Leave uncovered work for validation and repair.
            entry.daily_status = previous["status"] if previous else "WEEKLY_OFF"
            entry.allocations = [RosterAllocation(**a) for a in previous["allocations"]] if previous else []
            entry.total_workload_units = sum(a.workload_units for a in entry.allocations)
        else:
            continue
        entry.version_id += 1


def lock_active_drafts(db: Session, workspace_id: str, month: str | None = None) -> list[Roster]:
    """Acquire all affected rows in the same order, before editing any one revision."""
    statement = select(Roster).where(
        Roster.workspace_id == workspace_id, Roster.status.in_(["DRAFT", "VALIDATED"]),
    )
    if month is not None:
        statement = statement.where(Roster.month == month)
    return list(db.scalars(
        statement.order_by(Roster.id).with_for_update().execution_options(populate_existing=True)
    ))


def refresh_drafts(
    db: Session,
    drafts: Sequence[Roster],
    changes: Sequence[EmployeeAbsence] = (),
    *,
    defer_validation_id: int | None = None,
) -> dict[int, ValidationSummary]:
    """Snapshot each draft independently. A pending repair validates its target after solving."""
    db.flush()
    summaries = {}
    for draft in drafts:
        for change in changes:
            _sync_absence(db, draft, change)
        db.flush()
        if draft.id != defer_validation_id:
            _, summaries[draft.id] = validate_roster(db, draft.id, commit=False)
    return summaries


def revise_published_roster(db: Session, roster_id: int) -> Roster:
    lock_roster_month(db, roster_id)
    source = db.scalar(
        select(Roster).execution_options(populate_existing=True)
        .options(selectinload(Roster.entries).selectinload(RosterEntry.allocations))
        .where(Roster.id == roster_id)
    )
    if source is None:
        raise HTTPException(status_code=404, detail="Roster not found")

    if source.status != "PUBLISHED":
        raise HTTPException(status_code=409, detail="Create revisions from a published roster.")

    latest_rev = db.scalar(
        select(Roster.revision_number)
        .where(Roster.workspace_id == source.workspace_id, Roster.month == source.month)
        .order_by(Roster.revision_number.desc())
    )
    next_rev = (latest_rev or 0) + 1

    new_roster = Roster(
        workspace_id=source.workspace_id,
        month=source.month,
        revision_number=next_rev,
        name=f"{source.month} Roster (Rev {next_rev})",
        status="DRAFT",
        parent_roster_id=source.id,
        summary_metrics=dict(source.summary_metrics or {}),
    )
    db.add(new_roster)
    db.flush()

    copy_draft_entries(db, source, new_roster)

    log_audit(
        db,
        roster_id=new_roster.id,
        workspace_id=new_roster.workspace_id,
        action_type="CREATE_REVISION",
        entity_type="Roster",
        entity_id=new_roster.id,
        details={"source_roster_id": source.id, "revision": next_rev},
    )
    db.flush()
    validate_roster(db, new_roster.id, update_status=False)
    db.refresh(new_roster)
    return new_roster


def copy_draft_entries(db: Session, source: Roster, new_roster: Roster) -> None:
    """Copy assignments, including suspended locks, then reconcile current leave."""
    locks = {(lock.employee_id, lock.lock_date): lock for lock in db.scalars(
        select(ManualAssignmentLock).where(ManualAssignmentLock.roster_id == source.id)
    )}
    snapshots = dict(db.execute(
        select(RosterAuditLog.entity_id, RosterAuditLog.details).where(
            RosterAuditLog.roster_id == source.id, RosterAuditLog.action_type == "BEFORE_ABSENCE",
        ).order_by(RosterAuditLog.id)
    ).all())
    entry_pairs = []
    for ent in source.entries:
        new_ent = RosterEntry(
            roster_id=new_roster.id,
            work_date=ent.work_date,
            employee_id=ent.employee_id,
            daily_status=ent.daily_status,
            total_workload_units=ent.total_workload_units,
            is_locked=ent.is_locked,
            is_manual_override=ent.is_manual_override,
            override_note=ent.override_note,
        )
        entry_pairs.append((new_ent, ent))
    db.add_all([pair[0] for pair in entry_pairs])
    db.flush()

    alloc_objs = []
    for new_ent, original in entry_pairs:
        src_allocs = original.allocations
        if original.daily_status in ABSENCE_STATUS.values() and str(original.id) in snapshots:
            log_audit(db, new_roster.id, "BEFORE_ABSENCE", "RosterEntry", new_ent.id,
                      snapshots[str(original.id)], workspace_id=new_roster.workspace_id)
        if new_ent.is_locked:
            lock = locks.get((original.employee_id, original.work_date))
            db.add(ManualAssignmentLock(
                workspace_id=new_roster.workspace_id, roster_id=new_roster.id,
                employee_id=new_ent.employee_id, lock_date=new_ent.work_date,
                locked_status=lock.locked_status if lock else new_ent.daily_status,
                locked_brand_process_pairs=lock.locked_brand_process_pairs if lock else [
                    {"brand_process_config_id": a.brand_process_config_id} for a in src_allocs
                ],
                reason=new_ent.override_note or "Inherited revision lock",
            ))
        for al in src_allocs:
            alloc_objs.append(
                RosterAllocation(
                    roster_entry_id=new_ent.id,
                    brand_process_config_id=al.brand_process_config_id,
                    allocation_source=al.allocation_source,
                    workload_units=al.workload_units,
                )
            )
    if alloc_objs:
        db.add_all(alloc_objs)
    db.flush()
    dates = parse_month_dates(new_roster.month)
    for absence in db.scalars(select(EmployeeAbsence).where(
        EmployeeAbsence.workspace_id == new_roster.workspace_id,
        EmployeeAbsence.end_date >= dates[0], EmployeeAbsence.start_date <= dates[-1],
    )):
        _sync_absence(db, new_roster, absence)
    db.flush()
