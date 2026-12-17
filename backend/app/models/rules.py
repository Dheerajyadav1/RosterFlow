from datetime import date, datetime, timezone
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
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


class BrandProcessConfig(Base):
    __tablename__ = "brand_process_configs"
    __table_args__ = (
        UniqueConstraint("brand_id", "process_id", name="uq_brand_process_config"),
        CheckConstraint("min_coverage_default >= 0", name="ck_bpc_min_cov"),
        CheckConstraint("workload_units >= 1", name="ck_bpc_units"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id"), nullable=False, index=True)
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"), nullable=False, index=True)
    # 365_DAYS | ALL_EXCEPT_HOLIDAYS | MON_SAT_EXCEPT_HOLIDAYS | CUSTOM_DAYS
    calendar_type: Mapped[str] = mapped_column(String(36), default="365_DAYS", nullable=False)
    active_weekdays: Mapped[List[int]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6], nullable=False)
    min_coverage_default: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    required_shift_type: Mapped[str] = mapped_column(String(24), default="DAY", nullable=False)
    workload_units: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    brand: Mapped["Brand"] = relationship("Brand", back_populates="process_configs")  # type: ignore[name-defined]
    process: Mapped["Process"] = relationship("Process")  # type: ignore[name-defined]
    overrides: Mapped[List["CoverageOverride"]] = relationship("CoverageOverride", back_populates="config")


class CoverageOverride(Base):
    __tablename__ = "coverage_overrides"
    __table_args__ = (
        UniqueConstraint("workspace_id", "brand_process_config_id", "override_date", name="uq_ws_config_override_date"),
        CheckConstraint("min_coverage >= 0", name="ck_cov_override_min"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    brand_process_config_id: Mapped[int] = mapped_column(ForeignKey("brand_process_configs.id"), nullable=False, index=True)
    override_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    min_coverage: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)

    config: Mapped["BrandProcessConfig"] = relationship("BrandProcessConfig", back_populates="overrides")


class PublicHoliday(Base):
    __tablename__ = "public_holidays"
    __table_args__ = (
        UniqueConstraint("workspace_id", "holiday_date", name="uq_ws_holiday_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    region: Mapped[str] = mapped_column(String(64), default="NATIONAL", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class EmployeeAbsence(Base):
    __tablename__ = "employee_absences"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_absence_dates"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # PLANNED_LEAVE | APPROVED_COMP_OFF | UNAVAILABLE
    absence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # APPROVED | PENDING | CANCELLED
    status: Mapped[str] = mapped_column(String(24), default="APPROVED", nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class WeeklyOffRule(Base):
    __tablename__ = "weekly_off_rules"
    __table_args__ = (
        CheckConstraint("min_offs_per_week >= 0 AND min_offs_per_week <= 3", name="ck_wor_min_offs"),
        CheckConstraint("max_consecutive_working_days >= 1", name="ck_wor_max_consec"),
        CheckConstraint("max_working_days_per_week >= 1 AND max_working_days_per_week <= 7", name="ck_wor_max_wk"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    pod_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pods.id"), nullable=True, index=True)
    min_offs_per_week: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_consecutive_working_days: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    max_working_days_per_week: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    enforce_fixed_off: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
