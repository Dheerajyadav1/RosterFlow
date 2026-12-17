from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Roster(Base):
    __tablename__ = "rosters"
    __table_args__ = (
        UniqueConstraint("workspace_id", "month", "revision_number", name="uq_ws_roster_month_revision"),
        CheckConstraint("revision_number >= 1", name="ck_roster_revision"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    revision_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    # DRAFT | VALIDATED | PUBLISHED | ARCHIVED
    status: Mapped[str] = mapped_column(String(24), default="DRAFT", nullable=False, index=True)
    parent_roster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("rosters.id"), nullable=True)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    summary_metrics: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    validated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    entries: Mapped[List["RosterEntry"]] = relationship("RosterEntry", back_populates="roster", cascade="all, delete-orphan")
    conflicts: Mapped[List["RosterConflict"]] = relationship("RosterConflict", back_populates="roster", cascade="all, delete-orphan")
    scheduling_runs: Mapped[List["SchedulingRun"]] = relationship("SchedulingRun", back_populates="roster", cascade="all, delete-orphan")


class SchedulingRun(Base):
    __tablename__ = "scheduling_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False, index=True)
    run_type: Mapped[str] = mapped_column(String(32), default="FULL_GENERATE", nullable=False)
    solver_status: Mapped[str] = mapped_column(String(32), nullable=False)  # OPTIMAL|FEASIBLE|INFEASIBLE|UNKNOWN|MODEL_INVALID
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    objective_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    parameters: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    roster: Mapped["Roster"] = relationship("Roster", back_populates="scheduling_runs")


class RosterEntry(Base):
    __tablename__ = "roster_entries"
    __table_args__ = (
        UniqueConstraint("roster_id", "work_date", "employee_id", name="uq_roster_date_employee"),
        CheckConstraint("total_workload_units >= 0", name="ck_entry_units"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False, index=True)
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    # WORKING | STANDBY | WEEKLY_OFF | PLANNED_LEAVE | COMP_OFF | PUBLIC_HOLIDAY_OFF | UNAVAILABLE
    daily_status: Mapped[str] = mapped_column(String(32), nullable=False)
    total_workload_units: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_manual_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    override_note: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    roster: Mapped["Roster"] = relationship("Roster", back_populates="entries")
    allocations: Mapped[List["RosterAllocation"]] = relationship(
        "RosterAllocation",
        back_populates="roster_entry",
        cascade="all, delete-orphan",
    )


class RosterAllocation(Base):
    __tablename__ = "roster_allocations"
    __table_args__ = (
        UniqueConstraint("roster_entry_id", "brand_process_config_id", name="uq_entry_bp_config"),
        CheckConstraint("workload_units >= 1", name="ck_alloc_units"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_entry_id: Mapped[int] = mapped_column(ForeignKey("roster_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    brand_process_config_id: Mapped[int] = mapped_column(
        ForeignKey("brand_process_configs.id"), nullable=False, index=True
    )
    # PRIMARY | SHARED | BACKUP | MANUAL
    allocation_source: Mapped[str] = mapped_column(String(24), default="PRIMARY", nullable=False)
    workload_units: Mapped[int] = mapped_column(Integer, default=2, nullable=False)

    roster_entry: Mapped["RosterEntry"] = relationship("RosterEntry", back_populates="allocations")
    brand_process_config: Mapped["BrandProcessConfig"] = relationship("BrandProcessConfig")  # type: ignore[name-defined]

    @property
    def brand_id(self) -> int:
        return self.brand_process_config.brand_id

    @property
    def process_id(self) -> int:
        return self.brand_process_config.process_id


class ManualAssignmentLock(Base):
    __tablename__ = "manual_assignment_locks"
    __table_args__ = (
        UniqueConstraint("roster_id", "employee_id", "lock_date", name="uq_manual_lock"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    lock_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    locked_status: Mapped[str] = mapped_column(String(32), nullable=False)
    locked_brand_process_pairs: Mapped[List[Dict[str, int]]] = mapped_column(JSON, default=list, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RosterConflict(Base):
    __tablename__ = "roster_conflicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), nullable=False, index=True)
    conflict_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # ERROR | WARNING
    conflict_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    brand_id: Mapped[Optional[int]] = mapped_column(ForeignKey("brands.id"), nullable=True, index=True)
    process_id: Mapped[Optional[int]] = mapped_column(ForeignKey("processes.id"), nullable=True, index=True)
    employee_id: Mapped[Optional[int]] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    expected_staffing: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    actual_staffing: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    shortage: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_actions: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    roster: Mapped["Roster"] = relationship("Roster", back_populates="conflicts")


class RosterAuditLog(Base):
    __tablename__ = "roster_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    roster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("rosters.id", ondelete="CASCADE"), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(80), default="operations_manager", nullable=False)
    action_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
