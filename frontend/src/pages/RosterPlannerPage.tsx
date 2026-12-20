import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FlaskConical,
  GitBranch,
  Lock,
  Play,
  RefreshCw,
  Send,
} from "lucide-react";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { cn } from "@/utils/cn";
import { EditEntryDrawer } from "@/components/roster/EditEntryDrawer";
import { WhatIfModal } from "@/components/roster/WhatIfModal";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";
import type { Employee, RosterConflict, RosterEntry } from "@/types/roster";

type StakeholderView = "COMPANY" | "POD" | "BRAND" | "PROCESS" | "EMPLOYEE";

const STATUS_STYLE: Record<string, string> = {
  WORKING: "bg-indigo-50 text-indigo-800 border-indigo-200",
  STANDBY: "bg-violet-50 text-violet-800 border-violet-200",
  WEEKLY_OFF: "bg-slate-100 text-slate-600 border-slate-200",
  PLANNED_LEAVE: "bg-amber-50 text-amber-800 border-amber-200",
  COMP_OFF: "bg-teal-50 text-teal-800 border-teal-200",
  PUBLIC_HOLIDAY_OFF: "bg-sky-50 text-sky-800 border-sky-200",
  UNAVAILABLE: "bg-rose-50 text-rose-800 border-rose-200",
};

const SHORT_STATUS: Record<string, string> = {
  WORKING: "W",
  STANDBY: "SBY",
  WEEKLY_OFF: "OFF",
  PLANNED_LEAVE: "LV",
  COMP_OFF: "CO",
  PUBLIC_HOLIDAY_OFF: "PH",
  UNAVAILABLE: "UN",
};

export const RosterPlannerPage: React.FC = () => {
  const {
    month,
    rosters,
    selectedRosterId,
    setSelectedRosterId,
    activeRoster,
    isLoadingRoster,
    rosterLoadFailed,
    pods,
    employees,
    brands,
    processes,
    configs,
    allocations,
    holidays,
    refreshAll,
  } = useRosterContext();

  const [viewMode, setViewMode] = useState<StakeholderView>("COMPANY");
  const [search, setSearch] = useState("");
  const [podFilter, setPodFilter] = useState<number | "ALL">("ALL");
  const [selectedBrandId, setSelectedBrandId] = useState<number | null>(null);
  const [selectedProcessId, setSelectedProcessId] = useState<number | null>(null);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<number | null>(null);

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; msg: string } | null>(null);
  const [editingEntry, setEditingEntry] = useState<RosterEntry | null>(null);
  const [whatIfOpen, setWhatIfOpen] = useState(false);

  const coverageQuery = useQuery({
    queryKey: ["coverage-analysis", selectedRosterId],
    queryFn: () => api.getCoverageAnalysis(selectedRosterId!),
    enabled: selectedRosterId !== null && (viewMode === "BRAND" || viewMode === "PROCESS"),
  });

  const podMap = useMemo(() => new Map(pods.map((p) => [p.id, p])), [pods]);
  const brandMap = useMemo(() => new Map(brands.map((b) => [b.id, b])), [brands]);
  const procMap = useMemo(() => new Map(processes.map((p) => [p.id, p])), [processes]);
  const holidaySet = useMemo(() => new Set(holidays.map((h) => h.holiday_date)), [holidays]);

  const dates = useMemo(() => {
    if (!activeRoster || activeRoster.entries.length === 0) return [];
    const set = new Set(activeRoster.entries.map((e) => e.work_date));
    return Array.from(set).sort();
  }, [activeRoster]);

  const entryMap = useMemo(() => {
    const map = new Map<string, RosterEntry>();
    if (activeRoster) {
      for (const e of activeRoster.entries) {
        map.set(`${e.employee_id}:${e.work_date}`, e);
      }
    }
    return map;
  }, [activeRoster]);

  const conflictsByEmpDate = useMemo(() => {
    const map = new Map<string, RosterConflict[]>();
    if (activeRoster) {
      for (const c of activeRoster.conflicts) {
        if (c.is_resolved) continue;
        if (c.employee_id) {
          const k = `${c.employee_id}:${c.conflict_date}`;
          const arr = map.get(k) ?? [];
          arr.push(c);
          map.set(k, arr);
        }
      }
    }
    return map;
  }, [activeRoster]);

  const filteredEmployees = useMemo(() => {
    return employees.filter((emp) => {
      if (podFilter !== "ALL" && emp.pod_id !== podFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        if (!emp.name.toLowerCase().includes(q) && !emp.employee_code.toLowerCase().includes(q)) {
          return false;
        }
      }
      return true;
    });
  }, [employees, podFilter, search]);

  const effectiveBrandId = selectedBrandId ?? brands[0]?.id ?? null;
  const effectiveProcessId = selectedProcessId ?? processes[0]?.id ?? null;
  const effectiveEmployeeId = selectedEmployeeId ?? employees[0]?.id ?? null;

  const readOnly = activeRoster?.status === "PUBLISHED" || activeRoster?.status === "ARCHIVED";

  const runAction = async (label: string, fn: () => Promise<void>, refresh = true) => {
    setBusyAction(label);
    setFeedback(null);
    try {
      await fn();
      if (refresh) await refreshAll();
    } catch (err) {
      setFeedback({ type: "err", msg: err instanceof Error ? err.message : `${label} failed` });
    } finally {
      setBusyAction(null);
    }
  };

  const handleGenerate = () =>
    runAction("generate", async () => {
      const res = await api.generateRoster({ month });
      await refreshAll();
      setSelectedRosterId(res.roster.id);
      setFeedback({ type: "ok", msg: `Generated ${res.roster.name} via OR-Tools CP-SAT.` });
    }, false);

  const handleValidate = () => {
    if (!activeRoster) return;
    return runAction("validate", async () => {
      const res = await api.validateRoster(activeRoster.id);
      setFeedback({
        type: res.error_count === 0 ? "ok" : "err",
        msg: `Validation complete: ${res.coverage_percentage}% slot coverage, ${res.error_count} error(s), ${res.warning_count} warning(s).`,
      });
    });
  };

  const handlePublish = () => {
    if (!activeRoster) return;
    return runAction("publish", async () => {
      await api.publishRoster(activeRoster.id, activeRoster.version_id);
      setFeedback({ type: "ok", msg: `Published Revision ${activeRoster.revision_number} successfully.` });
    });
  };

  const handleRevise = () => {
    if (!activeRoster) return;
    return runAction("revise", async () => {
      const newRev = await api.reviseRoster(activeRoster.id);
      await refreshAll();
      setSelectedRosterId(newRev.id);
      setFeedback({ type: "ok", msg: `Created editable draft Revision ${newRev.revision_number}.` });
    }, false);
  };

  const renderMatrix = (rows: Employee[]) => (
    <Card className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-100">
              <th className="sticky left-0 z-20 min-w-[210px] border-r border-slate-200 bg-slate-100 px-3 py-2.5 font-semibold text-slate-700">
                Employee / Pod
              </th>
              {dates.map((dStr) => {
                const dt = new Date(`${dStr}T00:00:00`);
                const isSun = dt.getDay() === 0;
                const isSat = dt.getDay() === 6;
                const isHol = holidaySet.has(dStr);
                return (
                  <th
                    key={dStr}
                    className={cn(
                      "min-w-[68px] border-r border-slate-200 px-1.5 py-2 text-center font-medium",
                      isHol ? "bg-sky-100 text-sky-900" : isSun || isSat ? "bg-slate-200/70 text-slate-700" : "text-slate-600"
                    )}
                  >
                    <div className="text-[10px] uppercase">
                      {dt.toLocaleDateString("en-US", { weekday: "short" })}
                    </div>
                    <div className="font-semibold">{dStr.slice(8)}</div>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((emp) => {
              const pod = podMap.get(emp.pod_id);
              return (
                <tr key={emp.id} className="border-b border-slate-200 hover:bg-slate-50/70">
                  <td className="sticky left-0 z-10 border-r border-slate-200 bg-white px-3 py-2">
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-semibold text-slate-800">{emp.name}</span>
                      <Badge tone={emp.employee_type === "RELIEF" ? "info" : "neutral"} className="text-[10px]">
                        {emp.employee_type === "RELIEF" ? "REL" : emp.role === "POD_LEAD" ? "LEAD" : "PRI"}
                      </Badge>
                    </div>
                    <div className="text-[10px] text-slate-500">
                      {emp.employee_code} • {pod?.code.replace("POD-", "")} • {emp.shift_type}
                    </div>
                  </td>
                  {dates.map((dStr) => {
                    const entry = entryMap.get(`${emp.id}:${dStr}`);
                    const cellConflicts = conflictsByEmpDate.get(`${emp.id}:${dStr}`) ?? [];
                    const hasErr = cellConflicts.some((c) => c.severity === "ERROR");
                    const hasWarn = cellConflicts.some((c) => c.severity === "WARNING");
                    const dt = new Date(`${dStr}T00:00:00`);
                    const isWeekend = dt.getDay() === 0 || dt.getDay() === 6;

                    if (!entry) {
                      return (
                        <td key={dStr} className={cn("border-r border-slate-100 p-1 text-center", isWeekend && "bg-slate-50")}>
                          —
                        </td>
                      );
                    }

                    const uniqueBrands = Array.from(
                      new Set(entry.allocations.map((a) => brandMap.get(a.brand_id)?.code ?? String(a.brand_id)))
                    );
                    const hasBackup = entry.allocations.some((a) => a.allocation_source === "BACKUP");

                    return (
                      <td
                        key={dStr}
                        onClick={() => setEditingEntry(entry)}
                        title={
                          entry.daily_status === "WORKING"
                            ? `${uniqueBrands.join(", ")} (${entry.total_workload_units}u)`
                            : entry.daily_status
                        }
                        className={cn(
                          "cursor-pointer border-r border-slate-100 p-1 align-top transition-colors hover:ring-1 hover:ring-indigo-400",
                          isWeekend && "bg-slate-50/70"
                        )}
                      >
                        <div
                          className={cn(
                            "relative flex min-h-[40px] flex-col items-center justify-center rounded border px-1 py-0.5 text-[10px]",
                            STATUS_STYLE[entry.daily_status] ?? "bg-white",
                            hasErr && "ring-2 ring-rose-500",
                            !hasErr && hasWarn && "ring-1 ring-amber-500"
                          )}
                        >
                          <div className="flex items-center gap-0.5 font-semibold">
                            <span>{SHORT_STATUS[entry.daily_status] ?? entry.daily_status}</span>
                            {entry.is_locked && <Lock className="h-2.5 w-2.5 text-slate-600" />}
                            {hasBackup && <span className="rounded bg-amber-200 px-0.5 text-[8px] text-amber-900">BK</span>}
                          </div>
                          {entry.daily_status === "WORKING" && uniqueBrands.length > 0 && (
                            <div className="max-w-[58px] truncate text-[9px] font-medium opacity-90">
                              {uniqueBrands.join("+")}
                            </div>
                          )}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );

  const editingEmployee = editingEntry ? employees.find((e) => e.id === editingEntry.employee_id) ?? null : null;

  return (
    <div className="space-y-4">
      {/* Top Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Monthly Roster Planner</h1>
          <p className="text-xs text-slate-500">
            Generate constraint-verified schedules, switch across 5 stakeholder views, edit shifts, and publish validated revisions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {rosters.length > 0 && (
            <select
              value={selectedRosterId ?? ""}
              onChange={(e) => setSelectedRosterId(Number(e.target.value))}
              className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700"
            >
              {rosters.map((r) => (
                <option key={r.id} value={r.id}>
                  Rev {r.revision_number} ({r.status})
                </option>
              ))}
            </select>
          )}
          <Button size="sm" onClick={handleGenerate} disabled={busyAction !== null || isLoadingRoster || rosterLoadFailed}>
            <Play className="h-3.5 w-3.5" />
            {busyAction === "generate" ? "Generating..." : "Generate Roster"}
          </Button>
          {activeRoster && (
            <>
              <Button size="sm" variant="outline" onClick={handleValidate} disabled={readOnly || busyAction !== null}>
                <RefreshCw className="h-3.5 w-3.5" /> Validate
              </Button>
              <Button size="sm" variant="outline" onClick={() => setWhatIfOpen(true)}>
                <FlaskConical className="h-3.5 w-3.5" /> What-If Simulator
              </Button>
              {activeRoster.status === "ARCHIVED" ? <span className="text-xs text-slate-500">Archived (read-only)</span> : activeRoster.status === "PUBLISHED" ? (
                <Button size="sm" variant="secondary" onClick={handleRevise} disabled={busyAction !== null}>
                  <GitBranch className="h-3.5 w-3.5" /> Create Draft Revision
                </Button>
              ) : (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={handlePublish}
                  disabled={busyAction !== null || (activeRoster.summary_metrics?.error_count ?? 0) > 0}
                  title={
                    (activeRoster.summary_metrics?.error_count ?? 0) > 0
                      ? "Resolve all mandatory errors before publishing"
                      : "Publish roster"
                  }
                >
                  <Send className="h-3.5 w-3.5" /> Publish
                </Button>
              )}
              <button
                type="button"
                disabled={busyAction !== null}
                onClick={() => runAction("CSV export", () => api.downloadCsv(activeRoster.id), false)}
                className="inline-flex h-8 items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" /> {busyAction === "CSV export" ? "Exporting..." : "CSV"}
              </button>
            </>
          )}
        </div>
      </div>

      {feedback && (
        <div
          className={`flex items-center gap-2 rounded-md border px-3 py-2 text-xs ${
            feedback.type === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {feedback.type === "ok" ? <CheckCircle2 className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
          <span>{feedback.msg}</span>
        </div>
      )}

      {/* Stakeholder View Tabs & Filters */}
      <Card className="p-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-1">
            {(
              [
                ["COMPANY", "Company-Wide"],
                ["POD", "Pod-Wise"],
                ["BRAND", "Brand-Wise"],
                ["PROCESS", "Process-Wise"],
                ["EMPLOYEE", "Employee-Wise"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                onClick={() => setViewMode(key)}
                className={cn(
                  "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                  viewMode === key ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                )}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {(viewMode === "COMPANY" || viewMode === "POD") && (
              <>
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter employee..."
                  className="h-8 rounded-md border border-slate-300 px-2.5 text-xs focus:border-indigo-500 focus:outline-none"
                />
                <select
                  value={podFilter}
                  onChange={(e) => setPodFilter(e.target.value === "ALL" ? "ALL" : Number(e.target.value))}
                  className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs"
                >
                  <option value="ALL">All Pods</option>
                  {pods.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </>
            )}

            {viewMode === "BRAND" && (
              <select
                value={effectiveBrandId ?? ""}
                onChange={(e) => setSelectedBrandId(Number(e.target.value))}
                className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium"
              >
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({b.is_single_resource ? "Single-Resource" : "Multi-Resource"})
                  </option>
                ))}
              </select>
            )}

            {viewMode === "PROCESS" && (
              <select
                value={effectiveProcessId ?? ""}
                onChange={(e) => setSelectedProcessId(Number(e.target.value))}
                className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium"
              >
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.code} — {p.name}
                  </option>
                ))}
              </select>
            )}

            {viewMode === "EMPLOYEE" && (
              <select
                value={effectiveEmployeeId ?? ""}
                onChange={(e) => setSelectedEmployeeId(Number(e.target.value))}
                className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs font-medium"
              >
                {employees.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.employee_code} — {e.name}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Status Legend */}
        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-slate-100 pt-2.5 text-[11px] text-slate-600">
          <span className="font-semibold">Legend:</span>
          <span className="inline-flex items-center gap-1"><Badge tone="info">W</Badge> Working</span>
          <span className="inline-flex items-center gap-1"><span className="rounded border border-violet-200 bg-violet-50 px-1.5 py-0.5 text-[10px] font-medium text-violet-800">SBY</span> Relief Standby</span>
          <span className="inline-flex items-center gap-1"><Badge tone="neutral">OFF</Badge> Weekly Off</span>
          <span className="inline-flex items-center gap-1"><Badge tone="warning">LV</Badge> Planned Leave</span>
          <span className="inline-flex items-center gap-1"><span className="rounded border border-teal-200 bg-teal-50 px-1.5 py-0.5 text-[10px] font-medium text-teal-800">CO</span> Comp-Off</span>
          <span className="inline-flex items-center gap-1"><span className="rounded bg-amber-200 px-1 text-[9px] font-semibold text-amber-900">BK</span> Backup Relief</span>
          <span className="inline-flex items-center gap-1"><Lock className="h-3 w-3" /> Manual Lock</span>
          <span className="inline-flex items-center gap-1"><span className="h-3 w-3 rounded ring-2 ring-rose-500" /> Conflict Error</span>
        </div>
      </Card>

      {rosterLoadFailed ? (
        <Card className="p-8 text-sm text-rose-700">Unable to load the roster. Refresh before generating a revision.</Card>
      ) : isLoadingRoster ? (
        <Card className="p-8 text-center text-sm text-slate-500">Loading roster schedule...</Card>
      ) : !activeRoster ? (
        <Card className="p-8 text-center">
          <p className="text-sm text-slate-600">No roster generated for {month} yet.</p>
          <Button className="mt-3" onClick={handleGenerate} disabled={busyAction !== null}>
            Generate {month} Roster
          </Button>
        </Card>
      ) : (
        <>
          {viewMode === "COMPANY" && renderMatrix(filteredEmployees)}

          {viewMode === "POD" && (
            <div className="space-y-4">
              {pods
                .filter((p) => podFilter === "ALL" || p.id === podFilter)
                .map((pod) => {
                  const lead = employees.find((e) => e.id === pod.lead_employee_id);
                  const members = filteredEmployees.filter((e) => e.pod_id === pod.id);
                  if (members.length === 0) return null;
                  return (
                    <div key={pod.id} className="space-y-2">
                      <div className="flex items-center justify-between">
                        <div>
                          <h2 className="text-sm font-semibold text-slate-800">{pod.name}</h2>
                          <p className="text-xs text-slate-500">
                            Pod Lead: <strong>{lead?.name ?? "Unassigned"}</strong> • {members.length} member(s)
                          </p>
                        </div>
                      </div>
                      {renderMatrix(members)}
                    </div>
                  );
                })}
            </div>
          )}

          {viewMode === "BRAND" && effectiveBrandId && (
            <div className="space-y-4">
              {(() => {
                const brand = brandMap.get(effectiveBrandId);
                const brandRows = (coverageQuery.data?.rows ?? []).filter((r) => r.brand_id === effectiveBrandId);
                const brandAllocs = allocations.filter((a) => a.brand_id === effectiveBrandId);
                const assignedEmpIds = Array.from(new Set(brandAllocs.map((a) => a.employee_id)));
                const assignedEmps = employees.filter((e) => assignedEmpIds.includes(e.id));

                return (
                  <>
                    <Card className="p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="flex items-center gap-2">
                            <h2 className="text-base font-semibold text-slate-900">{brand?.name}</h2>
                            <Badge tone={brand?.is_single_resource ? "warning" : "info"}>
                              {brand?.is_single_resource ? "Single-Resource Brand" : "Multi-Resource Brand"}
                            </Badge>
                          </div>
                          <p className="mt-0.5 text-xs text-slate-500">{brand?.notes}</p>
                        </div>
                      </div>

                      <div className="mt-4 overflow-x-auto">
                        <table className="w-full border-collapse text-xs">
                          <thead>
                            <tr className="border-b border-slate-200 bg-slate-50">
                              <th className="sticky left-0 bg-slate-50 px-3 py-2 text-left font-semibold">Process / Rule</th>
                              {dates.map((d) => (
                                <th key={d} className="min-w-[44px] px-1 py-2 text-center font-medium text-slate-600">
                                  {d.slice(8)}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {brandRows.map((row) => (
                              <tr key={row.process_id} className="border-b border-slate-100">
                                <td className="sticky left-0 bg-white px-3 py-2">
                                  <div className="font-semibold text-slate-800">{row.process_code}</div>
                                  <div className="text-[10px] text-slate-500">
                                    {row.calendar_type} • {row.met_days}/{row.required_days}d met
                                  </div>
                                </td>
                                {row.daily.map((cell) => (
                                  <td key={cell.date} className="p-1 text-center">
                                    <span
                                      className={cn(
                                        "inline-block w-9 rounded py-0.5 text-[10px] font-semibold",
                                        cell.status === "COVERED" && "bg-emerald-100 text-emerald-800",
                                        cell.status === "UNDERSTAFFED" && "bg-amber-100 text-amber-800",
                                        cell.status === "GAP" && "bg-rose-100 text-rose-800",
                                        cell.status === "CLOSED" && "bg-slate-100 text-slate-400"
                                      )}
                                    >
                                      {cell.status === "CLOSED" ? "—" : `${cell.actual}/${cell.required}`}
                                    </span>
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </Card>
                    <div>
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Assigned Primary & Backup Employees for {brand?.name}
                      </h3>
                      {renderMatrix(assignedEmps)}
                    </div>
                  </>
                );
              })()}
            </div>
          )}

          {viewMode === "PROCESS" && effectiveProcessId && (
            <Card className="overflow-hidden p-4">
              <div className="mb-3">
                <h2 className="text-sm font-semibold text-slate-900">
                  {procMap.get(effectiveProcessId)?.name} ({procMap.get(effectiveProcessId)?.code}) — Daily Staffing Across Brands
                </h2>
                <p className="text-xs text-slate-500">Actual assigned agents vs minimum required coverage per brand.</p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50">
                      <th className="sticky left-0 min-w-[180px] bg-slate-50 px-3 py-2 text-left font-semibold">Brand</th>
                      {dates.map((d) => (
                        <th key={d} className="min-w-[44px] px-1 py-2 text-center font-medium text-slate-600">
                          {d.slice(8)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {(coverageQuery.data?.rows ?? [])
                      .filter((r) => r.process_id === effectiveProcessId)
                      .map((row) => (
                        <tr key={row.brand_id} className="border-b border-slate-100">
                          <td className="sticky left-0 bg-white px-3 py-2 font-medium text-slate-800">
                            {row.brand_name}
                            <div className="text-[10px] text-slate-500">{row.calendar_type}</div>
                          </td>
                          {row.daily.map((cell) => (
                            <td key={cell.date} className="p-1 text-center">
                              <span
                                className={cn(
                                  "inline-block w-9 rounded py-0.5 text-[10px] font-semibold",
                                  cell.status === "COVERED" && "bg-emerald-100 text-emerald-800",
                                  cell.status === "UNDERSTAFFED" && "bg-amber-100 text-amber-800",
                                  cell.status === "GAP" && "bg-rose-100 text-rose-800",
                                  cell.status === "CLOSED" && "bg-slate-100 text-slate-400"
                                )}
                              >
                                {cell.status === "CLOSED" ? "—" : `${cell.actual}/${cell.required}`}
                              </span>
                            </td>
                          ))}
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {viewMode === "EMPLOYEE" && effectiveEmployeeId && (
            <div className="space-y-4">
              {(() => {
                const emp = employees.find((e) => e.id === effectiveEmployeeId);
                if (!emp) return null;
                const empEntries = activeRoster.entries
                  .filter((e) => e.employee_id === emp.id)
                  .sort((a, b) => a.work_date.localeCompare(b.work_date));
                const workCount = empEntries.filter((e) => e.daily_status === "WORKING").length;
                const offCount = empEntries.filter((e) => e.daily_status === "WEEKLY_OFF").length;
                const leaveCount = empEntries.filter((e) =>
                  ["PLANNED_LEAVE", "COMP_OFF", "UNAVAILABLE"].includes(e.daily_status)
                ).length;

                return (
                  <Card className="p-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                      <div>
                        <h2 className="text-base font-semibold text-slate-900">
                          {emp.name} ({emp.employee_code})
                        </h2>
                        <p className="text-xs text-slate-500">
                          {podMap.get(emp.pod_id)?.name} • {emp.employee_type} • {emp.shift_type} Shift • Max {emp.max_daily_workload_units}u / {emp.max_brands_per_day} brands/day
                        </p>
                      </div>
                      <div className="flex gap-2">
                        <Badge tone="info">{workCount} Working</Badge>
                        <Badge tone="neutral">{offCount} Weekly Off</Badge>
                        <Badge tone="warning">{leaveCount} Leave/Comp-Off</Badge>
                      </div>
                    </div>

                    <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4 md:grid-cols-7">
                      {empEntries.map((ent) => {
                        const dt = new Date(`${ent.work_date}T00:00:00`);
                        const weekday = dt.toLocaleDateString("en-US", { weekday: "short" });
                        const isPref = emp.preferred_off_days.includes((dt.getDay() + 6) % 7);
                        return (
                          <button
                            key={ent.id}
                            onClick={() => setEditingEntry(ent)}
                            className={cn(
                              "flex flex-col rounded-md border p-2 text-left text-xs transition hover:ring-1 hover:ring-indigo-400",
                              STATUS_STYLE[ent.daily_status] ?? "bg-white border-slate-200"
                            )}
                          >
                            <div className="flex items-center justify-between font-semibold">
                              <span>
                                {weekday} {ent.work_date.slice(8)}
                              </span>
                              {ent.is_locked && <Lock className="h-3 w-3" />}
                            </div>
                            <div className="mt-1 text-[11px] font-medium">
                              {ent.daily_status.replace(/_/g, " ")}
                            </div>
                            {ent.allocations.length > 0 && (
                              <div className="mt-1.5 space-y-0.5 text-[10px]">
                                {ent.allocations.map((a) => (
                                  <div key={a.id} className="truncate rounded bg-white/70 px-1 py-0.5">
                                    {brandMap.get(a.brand_id)?.code}:{procMap.get(a.process_id)?.code}
                                  </div>
                                ))}
                              </div>
                            )}
                            {isPref && ent.daily_status === "WORKING" && (
                              <div className="mt-1 text-[9px] font-medium text-amber-700">Preferred off overridden</div>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </Card>
                );
              })()}
            </div>
          )}
        </>
      )}

      <EditEntryDrawer
        open={editingEntry !== null}
        onClose={() => setEditingEntry(null)}
        rosterId={activeRoster?.id ?? 0}
        isPublished={readOnly}
        entry={editingEntry}
        employee={editingEmployee}
        brands={brands}
        processes={processes}
        configs={configs}
        allocations={allocations}
        onSaved={refreshAll}
      />

      {activeRoster && whatIfOpen && (
        <WhatIfModal
          key={[activeRoster.id, activeRoster.version_id, whatIfOpen].join(":")}
          open={whatIfOpen}
          onClose={() => setWhatIfOpen(false)}
          rosterId={activeRoster.id}
          month={activeRoster.month}
          isPublished={readOnly}
          employees={employees}
          brands={brands}
          processes={processes}
          onApplied={refreshAll}
        />
      )}
    </div>
  );
};
