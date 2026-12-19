from datetime import date, datetime
from typing import Literal, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class PodCreate(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    description: Optional[str] = None
    lead_employee_id: Optional[int] = None


class PodUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    lead_employee_id: Optional[int] = None
    is_active: Optional[bool] = None


class PodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    description: Optional[str]
    lead_employee_id: Optional[int] = None
    is_active: bool


class EmployeeCreate(BaseModel):
    employee_code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    pod_id: int
    role: str = "AGENT"
    employee_type: str = "PRIMARY"
    shift_type: str = "DAY"
    max_brands_per_day: int = Field(default=2, ge=1, le=10)
    max_daily_workload_units: int = Field(default=10, ge=1, le=40)
    max_consecutive_days: Optional[int] = Field(default=None, ge=1, le=14)
    weekly_off_count: Optional[int] = Field(default=None, ge=0, le=3)
    fixed_off_day: Optional[int] = Field(default=None, ge=0, le=6)
    preferred_off_days: List[int] = Field(default_factory=list)


class EmployeeUpdate(BaseModel):
    name: Optional[str] = None
    pod_id: Optional[int] = None
    role: Optional[str] = None
    employee_type: Optional[str] = None
    shift_type: Optional[str] = None
    max_brands_per_day: Optional[int] = Field(default=None, ge=1, le=10)
    max_daily_workload_units: Optional[int] = Field(default=None, ge=1, le=40)
    max_consecutive_days: Optional[int] = Field(default=None, ge=1, le=14)
    weekly_off_count: Optional[int] = Field(default=None, ge=0, le=3)
    fixed_off_day: Optional[int] = Field(default=None, ge=0, le=6)
    clear_fixed_off_day: bool = False
    preferred_off_days: Optional[List[int]] = None
    is_active: Optional[bool] = None
    version_id: Optional[int] = None


class EmployeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_code: str
    name: str
    email: str
    pod_id: int
    role: str
    employee_type: str
    shift_type: str
    max_brands_per_day: int
    max_daily_workload_units: int
    max_consecutive_days: Optional[int]
    weekly_off_count: Optional[int]
    effective_weekly_off_count: int = 1
    effective_max_consecutive_days: int = 6
    fixed_off_day: Optional[int]
    preferred_off_days: List[int]
    is_active: bool
    version_id: int


class BrandCreate(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=140)
    pod_id: int
    tier: str = "GROWTH"
    notes: Optional[str] = None


class BrandUpdate(BaseModel):
    name: Optional[str] = None
    pod_id: Optional[int] = None
    tier: Optional[str] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = None
    version_id: Optional[int] = None


class BrandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    pod_id: int
    tier: str
    # Derived dynamically from active PRIMARY/SHARED employee allocations
    is_single_resource: bool = False
    primary_employee_count: int = 0
    is_active: bool
    notes: Optional[str]
    version_id: int


class ProcessCreate(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    default_workload_units: int = Field(default=2, ge=1, le=20)
    description: Optional[str] = None


class ProcessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    default_workload_units: int
    description: Optional[str]
    is_active: bool


class AllocationCreate(BaseModel):
    employee_id: int
    brand_process_config_id: Optional[int] = None
    brand_id: Optional[int] = None
    process_id: Optional[int] = None
    allocation_role: str = "PRIMARY"
    priority_rank: int = Field(default=1, ge=1, le=10)


class AllocationUpdate(BaseModel):
    allocation_role: Optional[str] = None
    priority_rank: Optional[int] = Field(default=None, ge=1, le=10)
    is_active: Optional[bool] = None


class AllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_id: int
    brand_process_config_id: int
    brand_id: int
    process_id: int
    allocation_role: str
    priority_rank: int
    is_active: bool
    version_id: int


class BrandProcessConfigCreate(BaseModel):
    brand_id: int
    process_id: int
    calendar_type: str = "365_DAYS"
    active_weekdays: List[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    min_coverage_default: int = Field(default=1, ge=0, le=20)
    required_shift_type: str = "DAY"
    workload_units: int = Field(default=2, ge=1, le=20)


class BrandProcessConfigUpdate(BaseModel):
    calendar_type: Optional[str] = None
    active_weekdays: Optional[List[int]] = None
    min_coverage_default: Optional[int] = Field(default=None, ge=0, le=20)
    required_shift_type: Optional[str] = None
    workload_units: Optional[int] = Field(default=None, ge=1, le=20)
    is_active: Optional[bool] = None


class BrandProcessConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    brand_id: int
    process_id: int
    calendar_type: str
    active_weekdays: List[int]
    min_coverage_default: int
    required_shift_type: str
    workload_units: int
    is_active: bool
    version_id: int


class CoverageOverrideCreate(BaseModel):
    brand_process_config_id: int
    override_date: date
    min_coverage: int = Field(ge=0, le=50)
    reason: Optional[str] = None


class CoverageOverrideOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workspace_id: str
    brand_process_config_id: int
    override_date: date
    min_coverage: int
    reason: Optional[str]


class PublicHolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=2, max_length=140)
    region: str = "NATIONAL"


class PublicHolidayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workspace_id: str
    holiday_date: date
    name: str
    region: str
    is_active: bool


AbsenceKind = Literal["PLANNED_LEAVE", "UNAVAILABLE", "APPROVED_COMP_OFF"]
AbsenceState = Literal["PENDING", "APPROVED", "CANCELLED"]


class AbsenceCreate(BaseModel):
    employee_id: int
    start_date: date
    end_date: date
    absence_type: AbsenceKind = "PLANNED_LEAVE"
    status: AbsenceState = "APPROVED"
    reason: Optional[str] = None


class AbsenceUpdate(BaseModel):
    status: Optional[AbsenceState] = None
    absence_type: Optional[AbsenceKind] = None
    reason: Optional[str] = None


class AbsenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workspace_id: str
    employee_id: int
    start_date: date
    end_date: date
    absence_type: str
    status: str
    reason: Optional[str]
    version_id: int
    created_at: datetime


class WeeklyOffRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    pod_id: Optional[int]
    min_offs_per_week: int
    max_consecutive_working_days: int
    max_working_days_per_week: int
    enforce_fixed_off: bool
    is_active: bool


class WeeklyOffRuleUpdate(BaseModel):
    min_offs_per_week: Optional[int] = Field(default=None, ge=0, le=3)
    max_consecutive_working_days: Optional[int] = Field(default=None, ge=1, le=14)
    max_working_days_per_week: Optional[int] = Field(default=None, ge=1, le=7)
    enforce_fixed_off: Optional[bool] = None
    is_active: Optional[bool] = None
