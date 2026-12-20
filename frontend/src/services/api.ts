import type {
  AuditLog,
  BackupRecommendationResponse,
  Brand,
  BrandProcessConfig,
  CoverageAnalysisResponse,
  CoverageOverride,
  Employee,
  EmployeeAbsence,
  EmployeeAllocation,
  Pod,
  ProcessItem,
  PublicHoliday,
  RosterConflict,
  RosterDetail,
  RosterSummary,
  WhatIfResponse,
} from "@/types/roster";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";
const WS_STORAGE_KEY = "rosterflow_workspace_id";

export function getActiveWorkspaceId(): string {
  const saved = window.localStorage.getItem(WS_STORAGE_KEY);
  if (saved && /^[a-zA-Z0-9_-]{1,48}$/.test(saved)) return saved;
  const created = `sandbox-${Math.random().toString(36).slice(2, 8)}`;
  window.localStorage.setItem(WS_STORAGE_KEY, created);
  return created;
}

export function setActiveWorkspaceId(wsId: string): void {
  if (wsId !== "default") window.localStorage.setItem("rosterflow_last_sandbox", wsId);
  window.localStorage.setItem(WS_STORAGE_KEY, wsId);
}

async function requestResponse(path: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers);
  headers.set("X-Workspace-Id", getActiveWorkspaceId());
  if (init?.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) {
        message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // ignore json parse failure
    }
    throw new Error(message);
  }
  return res;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await requestResponse(path, init);
  return res.json() as Promise<T>;
}

export interface WeeklyRule {
  id: number;
  name: string;
  min_offs_per_week: number;
  max_working_days_per_week: number;
  max_consecutive_working_days: number;
  enforce_fixed_off: boolean;
}

export const api = {
  listWeeklyRules: () => request<WeeklyRule[]>("/weekly-off-rules"),
  updateWeeklyRule: (id: number, body: Partial<WeeklyRule>) =>
    request<WeeklyRule>(`/weekly-off-rules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  createProcess: (body: Partial<ProcessItem>) =>
    request<ProcessItem>("/processes", { method: "POST", body: JSON.stringify(body) }),
  // System
  health: () => request<{ status: string; env: string }>("/health"),
  ready: () => request<{ status: string; database: string; ortools: string }>("/ready"),

  // Org
  listPods: () => request<Pod[]>("/pods"),
  createPod: (body: Partial<Pod>) => request<Pod>("/pods", { method: "POST", body: JSON.stringify(body) }),
  updatePod: (id: number, body: Partial<Pod>) => request<Pod>(`/pods/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  listEmployees: () => request<Employee[]>("/employees"),
  createEmployee: (body: Partial<Employee>) => request<Employee>("/employees", { method: "POST", body: JSON.stringify(body) }),
  updateEmployee: (id: number, body: Partial<Employee>) =>
    request<Employee>(`/employees/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deactivateEmployee: (id: number) => request<Employee>(`/employees/${id}`, { method: "DELETE" }),

  listBrands: () => request<Brand[]>("/brands"),
  createBrand: (body: Partial<Brand>) => request<Brand>("/brands", { method: "POST", body: JSON.stringify(body) }),
  updateBrand: (id: number, body: Partial<Brand>) =>
    request<Brand>(`/brands/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  listProcesses: () => request<ProcessItem[]>("/processes"),

  listAllocations: () => request<EmployeeAllocation[]>("/allocations"),
  createAllocation: (body: { employee_id: number; brand_id: number; process_id: number; allocation_role: string; priority_rank?: number }) =>
    request<EmployeeAllocation>("/allocations", { method: "POST", body: JSON.stringify(body) }),
  updateAllocation: (id: number, body: Pick<EmployeeAllocation, "allocation_role" | "priority_rank">) =>
    request<EmployeeAllocation>(`/allocations/${id}`, {method: "PATCH", body: JSON.stringify(body)}),
  deactivateAllocation: (id: number) => request<EmployeeAllocation>(`/allocations/${id}`, { method: "DELETE" }),

  // Rules, Holidays, Absences
  listConfigs: () => request<BrandProcessConfig[]>("/brand-process-configs"),
  upsertConfig: (body: Partial<BrandProcessConfig>) =>
    request<BrandProcessConfig>("/brand-process-configs", { method: "POST", body: JSON.stringify(body) }),
  updateConfig: (id: number, body: Partial<BrandProcessConfig>) =>
    request<BrandProcessConfig>(`/brand-process-configs/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  listOverrides: () => request<CoverageOverride[]>("/coverage-overrides"),
  createOverride: (body: { brand_process_config_id: number; override_date: string; min_coverage: number; reason?: string }) =>
    request<CoverageOverride>("/coverage-overrides", { method: "POST", body: JSON.stringify(body) }),
  deleteOverride: (id: number) => request<{ deleted: number }>(`/coverage-overrides/${id}`, { method: "DELETE" }),

  listHolidays: () => request<PublicHoliday[]>("/holidays"),
  createHoliday: (body: { holiday_date: string; name: string; region?: string }) =>
    request<PublicHoliday>("/holidays", { method: "POST", body: JSON.stringify(body) }),
  deleteHoliday: (id: number) => request<{ deactivated: number }>(`/holidays/${id}`, { method: "DELETE" }),

  listAbsences: () => request<EmployeeAbsence[]>("/absences"),
  createAbsence: (body: {
    employee_id: number;
    start_date: string;
    end_date: string;
    absence_type: string;
    status?: string;
    reason?: string;
  }) => request<EmployeeAbsence>("/absences", { method: "POST", body: JSON.stringify(body) }),
  updateAbsence: (id: number, body: { status?: string; reason?: string }) =>
    request<EmployeeAbsence>(`/absences/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  // Rosters
  listRosters: (month?: string) => request<RosterSummary[]>(month ? `/rosters?month=${encodeURIComponent(month)}` : "/rosters"),
  getRoster: (id: number) => request<RosterDetail>(`/rosters/${id}`),
  generateRoster: (body: { month: string; name?: string; timeout_seconds?: number }) =>
    request<{ roster: RosterSummary }>("/rosters/generate", { method: "POST", body: JSON.stringify(body) }),
  validateRoster: (id: number) =>
    request<{ roster: RosterSummary; error_count: number; warning_count: number; coverage_percentage: number; is_publishable: boolean }>(
      `/rosters/${id}/validate`,
      { method: "POST" }
    ),
  publishRoster: (id: number, expectedVersionId?: number) =>
    request<RosterSummary>(`/rosters/${id}/publish`, {
      method: "POST",
      body: JSON.stringify({ expected_version_id: expectedVersionId ?? null }),
    }),
  reviseRoster: (id: number) => request<RosterSummary>(`/rosters/${id}/revise`, { method: "POST" }),

  updateEntry: (
    rosterId: number,
    entryId: number,
    body: {
      daily_status: string;
      allocations: Array<{ brand_id: number; process_id: number }>;
      is_locked: boolean;
      override_note?: string;
      expected_version_id: number;
    }
  ) => request(`/rosters/${rosterId}/entries/${entryId}`, { method: "PATCH", body: JSON.stringify(body) }),

  getCoverageAnalysis: (rosterId: number) => request<CoverageAnalysisResponse>(`/rosters/${rosterId}/coverage-analysis`),
  listConflicts: (rosterId: number, includeResolved = false) =>
    request<RosterConflict[]>(`/rosters/${rosterId}/conflicts?include_resolved=${includeResolved}`),
  explainConflict: (rosterId: number, conflictId: number) =>
    request<{ source: string; summary: string }>(`/rosters/${rosterId}/conflicts/${conflictId}/explain`),

  recommendBackups: (rosterId: number, targetDate: string, brandId: number, processId: number) =>
    request<BackupRecommendationResponse>(
      `/rosters/${rosterId}/backups?target_date=${targetDate}&brand_id=${brandId}&process_id=${processId}`
    ),
  applyBackup: (
    rosterId: number,
    body: { target_date: string; brand_id: number; process_id: number; candidate_employee_id: number; conflict_id?: number; expected_version_id?: number; lock_assignment?: boolean }
  ) => request(`/rosters/${rosterId}/backups/apply`, { method: "POST", body: JSON.stringify(body) }),

  simulateWhatIf: (rosterId: number, body: { scenario_type: string; params: Record<string, unknown>; run_partial_repair?: boolean }) =>
    request<WhatIfResponse>(`/rosters/${rosterId}/simulate`, { method: "POST", body: JSON.stringify(body) }),
  applyWhatIf: (rosterId: number, body: { scenario_type: string; params: Record<string, unknown>; expected_version_id: number; apply_partial_repair?: boolean }) =>
    request(`/rosters/${rosterId}/simulate/apply`, { method: "POST", body: JSON.stringify(body) }),

  partialRepair: (rosterId: number, targetDates?: string[]) =>
    request(`/rosters/${rosterId}/partial-repair`, {
      method: "POST",
      body: JSON.stringify({ target_dates: targetDates ?? null }),
    }),

  getAuditLogs: (rosterId: number) => request<AuditLog[]>(`/rosters/${rosterId}/audit-logs`),
  downloadCsv: async (rosterId: number) => {
    const response = await requestResponse(`/rosters/${rosterId}/export/csv`);
    if (!response.headers.get("Content-Type")?.startsWith("text/csv")) {
      throw new Error("The server did not return a CSV file.");
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    try {
      link.href = url;
      link.download = `roster-${rosterId}.csv`;
      document.body.appendChild(link);
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  },

  // Demo Scenarios
  triggerDemoScenario: (scenarioKey: string) =>
    request<{ scenario: string; message: string; roster_id?: number }>(`/demo/scenarios/${scenarioKey}`, { method: "POST" }),
  resetDemo: () => request<{ status: string }>("/demo/reset", { method: "POST" }),
};
