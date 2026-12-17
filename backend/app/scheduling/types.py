from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Set, Tuple


@dataclass(frozen=True)
class WeeklyOffPolicySpec:
    id: int
    pod_id: Optional[int]
    min_offs_per_week: int
    max_consecutive_working_days: int
    max_working_days_per_week: int
    enforce_fixed_off: bool


@dataclass(frozen=True)
class CalendarConfigSpec:
    config_id: int
    brand_id: int
    brand_code: str
    brand_name: str
    brand_pod_id: int
    is_single_resource: bool
    process_id: int
    process_code: str
    process_name: str
    calendar_type: str  # 365_DAYS | ALL_EXCEPT_HOLIDAYS | MON_SAT_EXCEPT_HOLIDAYS | CUSTOM_DAYS
    active_weekdays: Tuple[int, ...]
    min_coverage_default: int
    required_shift_type: str
    workload_units: int
    overrides: Dict[date, int] = field(default_factory=dict)


@dataclass(frozen=True)
class EmployeeSpec:
    id: int
    employee_code: str
    name: str
    pod_id: int
    role: str
    employee_type: str  # PRIMARY | RELIEF
    shift_type: str
    max_brands_per_day: int
    max_daily_workload_units: int
    max_consecutive_days: Optional[int]
    weekly_off_count: Optional[int]
    fixed_off_day: Optional[int]
    preferred_off_days: Tuple[int, ...]
    is_active: bool = True


@dataclass(frozen=True)
class AllocationSpec:
    employee_id: int
    brand_process_config_id: int
    brand_id: int
    process_id: int
    allocation_role: str  # PRIMARY | SHARED | BACKUP
    priority_rank: int = 1


@dataclass(frozen=True)
class AbsenceSpec:
    employee_id: int
    start_date: date
    end_date: date
    absence_type: str  # PLANNED_LEAVE | APPROVED_COMP_OFF | UNAVAILABLE


@dataclass(frozen=True)
class ManualLockSpec:
    employee_id: int
    lock_date: date
    locked_status: str
    locked_config_ids: Tuple[int, ...]


@dataclass(frozen=True)
class BaselineEntrySpec:
    employee_id: int
    work_date: date
    daily_status: str
    config_ids: Tuple[int, ...]


@dataclass
class SolverInput:
    month: str
    dates: List[date]
    employees: List[EmployeeSpec]
    configs: List[CalendarConfigSpec]
    allocations: List[AllocationSpec]
    absences: List[AbsenceSpec]
    public_holidays: Set[date]
    pod_rules: Dict[int, WeeklyOffPolicySpec] = field(default_factory=dict)
    company_default_rule: Optional[WeeklyOffPolicySpec] = None
    locks: List[ManualLockSpec] = field(default_factory=list)
    trailing_working: Dict[int, List[bool]] = field(default_factory=dict)
    trailing_off_rest: Dict[int, List[bool]] = field(default_factory=dict)
    baseline_entries: Dict[Tuple[int, date], BaselineEntrySpec] = field(default_factory=dict)
    frozen_dates: Set[date] = field(default_factory=set)
    timeout_seconds: int = 15


@dataclass
class SolvedAllocationItem:
    brand_process_config_id: int
    brand_id: int
    process_id: int
    allocation_source: str
    workload_units: int


@dataclass
class SolvedEntryItem:
    employee_id: int
    work_date: date
    daily_status: str
    total_workload_units: int
    is_locked: bool
    allocations: List[SolvedAllocationItem] = field(default_factory=list)


@dataclass
class UnmetDemandItem:
    work_date: date
    brand_id: int
    process_id: int
    expected_staffing: int
    actual_staffing: int
    shortage: int


@dataclass
class SolverOutput:
    solver_status: str  # OPTIMAL | FEASIBLE | INFEASIBLE | UNKNOWN | MODEL_INVALID
    duration_ms: int
    objective_value: Optional[float]
    entries: List[SolvedEntryItem]
    unmet_demands: List[UnmetDemandItem]
    notes: str = ""
