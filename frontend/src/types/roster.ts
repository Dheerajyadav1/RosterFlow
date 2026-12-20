export interface Pod {
  id: number;
  code: string;
  name: string;
  description: string | null;
  lead_employee_id: number | null;
  is_active: boolean;
}

export interface Employee {
  id: number;
  employee_code: string;
  name: string;
  email: string;
  pod_id: number;
  role: "AGENT" | "POD_LEAD";
  employee_type: "PRIMARY" | "RELIEF";
  shift_type: "DAY" | "EVENING" | "FLEX";
  max_brands_per_day: number;
  max_daily_workload_units: number;
  max_consecutive_days: number | null;
  weekly_off_count: number | null;
  effective_weekly_off_count: number;
  effective_max_consecutive_days: number;
  fixed_off_day: number | null;
  preferred_off_days: number[];
  is_active: boolean;
  version_id: number;
}

export interface Brand {
  id: number;
  code: string;
  name: string;
  pod_id: number;
  tier: "FLAGSHIP" | "GROWTH" | "STANDARD";
  is_single_resource: boolean;
  is_active: boolean;
  notes: string | null;
  version_id: number;
}

export interface ProcessItem {
  id: number;
  code: string;
  name: string;
  default_workload_units: number;
  description: string | null;
  is_active: boolean;
}

export interface EmployeeAllocation {
  id: number;
  employee_id: number;
  brand_id: number;
  process_id: number;
  allocation_role: "PRIMARY" | "SHARED" | "BACKUP";
  priority_rank: number;
  is_active: boolean;
  version_id: number;
}

export interface BrandProcessConfig {
  id: number;
  brand_id: number;
  process_id: number;
  calendar_type: "365_DAYS" | "ALL_EXCEPT_HOLIDAYS" | "MON_SAT_EXCEPT_HOLIDAYS" | "CUSTOM_DAYS";
  active_weekdays: number[];
  min_coverage_default: number;
  required_shift_type: "DAY" | "EVENING" | "FLEX";
  workload_units: number;
  is_active: boolean;
  version_id: number;
}

export interface CoverageOverride {
  id: number;
  brand_process_config_id: number;
  override_date: string;
  min_coverage: number;
  reason: string | null;
}

export interface PublicHoliday {
  id: number;
  holiday_date: string;
  name: string;
  region: string;
  is_active: boolean;
}

export interface EmployeeAbsence {
  id: number;
  employee_id: number;
  start_date: string;
  end_date: string;
  absence_type: "PLANNED_LEAVE" | "APPROVED_COMP_OFF" | "UNAVAILABLE";
  status: "APPROVED" | "PENDING" | "CANCELLED";
  reason: string | null;
  version_id: number;
  created_at: string;
}

export interface RosterSummary {
  id: number;
  month: string;
  revision_number: number;
  name: string;
  status: "DRAFT" | "VALIDATED" | "PUBLISHED" | "ARCHIVED";
  parent_roster_id: number | null;
  version_id: number;
  summary_metrics: {
    coverage_percentage?: number;
    staffing_slot_coverage_percentage?: number;
    process_day_coverage_percentage?: number;
    covered_process_days?: number;
    required_process_days?: number;
    missing_slots?: number;
    total_required_slots?: number;
    covered_slots?: number;
    error_count?: number;
    warning_count?: number;
    is_publishable?: boolean;
    working_days?: number;
    standby_days?: number;
    weekly_offs?: number;
    leave_days?: number;
    backup_assignments?: number;
  };
  created_at: string;
  validated_at: string | null;
  published_at: string | null;
}

export interface RosterAllocationItem {
  id: number;
  brand_id: number;
  process_id: number;
  allocation_source: "PRIMARY" | "SHARED" | "BACKUP" | "MANUAL";
  workload_units: number;
}

export interface RosterEntry {
  id: number;
  roster_id: number;
  work_date: string;
  employee_id: number;
  daily_status: "WORKING" | "STANDBY" | "WEEKLY_OFF" | "PLANNED_LEAVE" | "COMP_OFF" | "PUBLIC_HOLIDAY_OFF" | "UNAVAILABLE";
  total_workload_units: number;
  is_locked: boolean;
  is_manual_override: boolean;
  override_note: string | null;
  version_id: number;
  allocations: RosterAllocationItem[];
}

export interface RosterConflict {
  id: number;
  roster_id: number;
  conflict_date: string;
  severity: "ERROR" | "WARNING";
  conflict_type: string;
  brand_id: number | null;
  process_id: number | null;
  employee_id: number | null;
  expected_staffing: number | null;
  actual_staffing: number | null;
  shortage: number | null;
  explanation: string;
  recommended_actions: Array<{ action: string; label: string }>;
  is_resolved: boolean;
  resolved_at: string | null;
  created_at: string;
}

export interface SchedulingRun {
  id: number;
  roster_id: number;
  run_type: string;
  solver_status: string;
  duration_ms: number;
  objective_value: number | null;
  parameters: Record<string, unknown>;
  notes: string | null;
  created_at: string;
}

export interface RosterDetail extends RosterSummary {
  entries: RosterEntry[];
  conflicts: RosterConflict[];
  scheduling_runs: SchedulingRun[];
}

export interface CoverageAnalysisRow {
  brand_id: number;
  brand_name: string;
  brand_code: string;
  pod_id: number;
  is_single_resource: boolean;
  process_id: number;
  process_code: string;
  calendar_type: string;
  met_days: number;
  required_days: number;
  daily: Array<{
    date: string;
    required: number;
    actual: number;
    status: "COVERED" | "UNDERSTAFFED" | "GAP" | "CLOSED";
  }>;
}

export interface CoverageAnalysisResponse {
  metrics?: RosterSummary["summary_metrics"];
  roster_id: number;
  month: string;
  dates: string[];
  rows: CoverageAnalysisRow[];
}

export interface BackupCandidate {
  employee_id: number;
  employee_code: string;
  name: string;
  pod_name: string;
  employee_type: string;
  score: number;
  reasons: string[];
  existing_workload_units: number;
  projected_workload_units: number;
  max_daily_workload_units: number;
  affected_assignments: string[];
  additional_conflicts: string[];
  coverage_improvement: string;
}

export interface BackupRecommendationResponse {
  brand_id: number;
  brand_name: string;
  process_id: number;
  process_code: string;
  target_date: string;
  candidates: BackupCandidate[];
  eliminated_count: number;
  eliminated_sample: Array<{ employee_name: string; reason: string }>;
}

export interface AuditLog {
  id: number;
  roster_id: number | null;
  actor: string;
  action_type: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

interface ConflictDelta {
  new_conflicts: Array<{ date: string; explanation: string }>;
  resolved_conflicts: Array<{ date: string; explanation: string }>;
  persisting_error_count: number;
  affected_brands: string[];
}

export interface WhatIfResponse {
  version_id: number;
  roster_id: number;
  scenario_type: string;
  before: { coverage_percentage: number; error_count: number; warning_count: number };
  after: ConflictDelta & {
    coverage_percentage: number;
    error_count: number;
    warning_count: number;
    affected_brands: string[];
    affected_employees: string[];
    new_conflicts: Array<{
      date: string;
      severity: string;
      type: string;
      brand_id: number | null;
      process_id: number | null;
      employee_id: number | null;
      explanation: string;
    }>;
  };
  repaired_preview: ConflictDelta & {
    solver_status: string;
    duration_ms: number;
    coverage_percentage: number;
    error_count: number;
    warning_count: number;
    changed_entries_count: number;
    changes: Array<{
      employee_id: number;
      employee_name: string;
      work_date: string;
      old_status: string;
      new_status: string;
      new_allocations: string[];
    }>;
    remaining_conflicts: Array<{ date: string; severity: string; type: string; explanation: string }>;
  } | null;
}
