from datetime import date, datetime
from typing import Literal, Any, Dict, List, Optional
from pydantic import field_validator, model_validator, BaseModel, ConfigDict, Field


class RosterGenerateRequest(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")

    @field_validator("month")
    @classmethod
    def valid_month(cls, value: str) -> str:
        year, month = map(int, value.split("-"))
        if year < 2 or not 1 <= month <= 12:
            raise ValueError("Expected a valid calendar month in YYYY-MM format")
        return value

    name: Optional[str] = None
    timeout_seconds: Optional[int] = Field(default=None, ge=1, le=60)


class RosterPublishRequest(BaseModel):
    expected_version_id: Optional[int] = None


class EntryAllocationInput(BaseModel):
    brand_process_config_id: Optional[int] = None
    brand_id: Optional[int] = None
    process_id: Optional[int] = None

    @model_validator(mode="after")
    def require_assignment(self):
        if self.brand_process_config_id is None and (self.brand_id is None or self.process_id is None):
            raise ValueError("Specify a configuration or both brand and process")
        return self


class RosterEntryUpdateRequest(BaseModel):
    daily_status: Literal["WORKING", "STANDBY", "WEEKLY_OFF", "PUBLIC_HOLIDAY_OFF", "PLANNED_LEAVE", "COMP_OFF", "UNAVAILABLE"]
    allocations: List[EntryAllocationInput] = Field(default_factory=list)
    is_locked: bool = True
    override_note: Optional[str] = None
    expected_version_id: int


class ApplyBackupRequest(BaseModel):
    conflict_id: Optional[int] = None
    expected_version_id: Optional[int] = None
    target_date: date
    brand_id: int
    process_id: int
    candidate_employee_id: int
    lock_assignment: bool = True


class WhatIfRequest(BaseModel):
    scenario_type: str
    params: Dict[str, Any]
    run_partial_repair: bool = True


class ApplyWhatIfRequest(BaseModel):
    expected_version_id: Optional[int] = None
    scenario_type: str
    params: Dict[str, Any]
    apply_partial_repair: bool = True


class PartialRepairRequest(BaseModel):
    target_dates: Optional[List[date]] = None


class RosterAllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    brand_process_config_id: int
    brand_id: int
    process_id: int
    allocation_source: str
    workload_units: int


class RosterEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    roster_id: int
    work_date: date
    employee_id: int
    daily_status: str
    total_workload_units: int
    is_locked: bool
    is_manual_override: bool
    override_note: Optional[str]
    version_id: int
    allocations: List[RosterAllocationOut]


class RosterConflictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    roster_id: int
    conflict_date: date
    severity: str
    conflict_type: str
    brand_id: Optional[int]
    process_id: Optional[int]
    employee_id: Optional[int]
    expected_staffing: Optional[int]
    actual_staffing: Optional[int]
    shortage: Optional[int]
    explanation: str
    recommended_actions: List[Dict[str, Any]]
    is_resolved: bool
    resolved_at: Optional[datetime]
    created_at: datetime


class SchedulingRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    roster_id: int
    run_type: str
    solver_status: str
    duration_ms: int
    objective_value: Optional[float]
    parameters: Dict[str, Any]
    notes: Optional[str]
    created_at: datetime


class RosterSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workspace_id: str
    month: str
    revision_number: int
    name: str
    status: str
    parent_roster_id: Optional[int]
    version_id: int
    summary_metrics: Dict[str, Any]
    created_at: datetime
    validated_at: Optional[datetime]
    published_at: Optional[datetime]


class RosterDetailOut(RosterSummaryOut):
    entries: List[RosterEntryOut]
    conflicts: List[RosterConflictOut]
    scheduling_runs: List[SchedulingRunOut]


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    workspace_id: str
    roster_id: Optional[int]
    actor: str
    action_type: str
    entity_type: str
    entity_id: str
    details: Dict[str, Any]
    created_at: datetime
