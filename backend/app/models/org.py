from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    CheckConstraint,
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


class Pod(Base):
    __tablename__ = "pods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    employees: Mapped[List["Employee"]] = relationship("Employee", back_populates="pod")
    brands: Mapped[List["Brand"]] = relationship("Brand", back_populates="pod")
    pod_lead: Mapped[Optional["PodLead"]] = relationship("PodLead", back_populates="pod", uselist=False)


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint("max_brands_per_day >= 1", name="ck_emp_max_brands"),
        CheckConstraint("max_daily_workload_units >= 1", name="ck_emp_max_units"),
        CheckConstraint("max_consecutive_days IS NULL OR max_consecutive_days >= 1", name="ck_emp_max_consec"),
        CheckConstraint(
            "weekly_off_count IS NULL OR (weekly_off_count >= 0 AND weekly_off_count <= 3)",
            name="ck_emp_weekly_off",
        ),
        CheckConstraint("fixed_off_day IS NULL OR (fixed_off_day >= 0 AND fixed_off_day <= 6)", name="ck_emp_fixed_off"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    pod_id: Mapped[int] = mapped_column(ForeignKey("pods.id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), default="AGENT", nullable=False)  # AGENT | POD_LEAD
    employee_type: Mapped[str] = mapped_column(String(24), default="PRIMARY", nullable=False)  # PRIMARY | RELIEF
    shift_type: Mapped[str] = mapped_column(String(24), default="DAY", nullable=False)  # DAY | EVENING | FLEX
    max_brands_per_day: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_daily_workload_units: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    # Nullable overrides: None inherits Pod rule -> Company default via shared policy_resolver
    max_consecutive_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    weekly_off_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fixed_off_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 0=Mon..6=Sun
    preferred_off_days: Mapped[List[int]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    pod: Mapped["Pod"] = relationship("Pod", back_populates="employees")
    allocations: Mapped[List["EmployeeAllocation"]] = relationship("EmployeeAllocation", back_populates="employee")


class PodLead(Base):
    __tablename__ = "pod_leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pod_id: Mapped[int] = mapped_column(ForeignKey("pods.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    pod: Mapped["Pod"] = relationship("Pod", back_populates="pod_lead")
    employee: Mapped["Employee"] = relationship("Employee")


class Brand(Base):
    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    pod_id: Mapped[int] = mapped_column(ForeignKey("pods.id"), nullable=False, index=True)
    tier: Mapped[str] = mapped_column(String(24), default="GROWTH", nullable=False)  # FLAGSHIP | GROWTH | STANDARD
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    pod: Mapped["Pod"] = relationship("Pod", back_populates="brands")
    process_configs: Mapped[List["BrandProcessConfig"]] = relationship(  # type: ignore[name-defined]
        "BrandProcessConfig",
        back_populates="brand",
    )


class Process(Base):
    __tablename__ = "processes"
    __table_args__ = (
        CheckConstraint("default_workload_units >= 1", name="ck_proc_default_units"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    default_workload_units: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class EmployeeAllocation(Base):
    __tablename__ = "employee_allocations"
    __table_args__ = (
        UniqueConstraint("employee_id", "brand_process_config_id", name="uq_emp_bp_config"),
        CheckConstraint("priority_rank >= 1", name="ck_emp_alloc_priority"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False, index=True)
    brand_process_config_id: Mapped[int] = mapped_column(
        ForeignKey("brand_process_configs.id"), nullable=False, index=True
    )
    allocation_role: Mapped[str] = mapped_column(String(24), default="PRIMARY", nullable=False)  # PRIMARY | SHARED | BACKUP
    priority_rank: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    version_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    employee: Mapped["Employee"] = relationship("Employee", back_populates="allocations")
    brand_process_config: Mapped["BrandProcessConfig"] = relationship("BrandProcessConfig")  # type: ignore[name-defined]

    @property
    def brand_id(self) -> int:
        return self.brand_process_config.brand_id

    @property
    def process_id(self) -> int:
        return self.brand_process_config.process_id
