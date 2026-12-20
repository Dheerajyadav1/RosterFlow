import { useQuery } from "@tanstack/react-query";
import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Play,
  RotateCcw,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";

const SCENARIOS = [
  {
    key: "normal",
    label: "1. Normal Operations Baseline",
    desc: "Restore the January 2027 baseline and check validated coverage and remaining gaps.",
  },
  {
    key: "single_resource_leave",
    label: "2. Single-Resource Leave Emergency",
    desc: "Places GlowAura specialist (EMP-002) on sudden leave Jan 14-15 to trigger gap & backup ranking.",
  },
  {
    key: "multi_brand_disruption",
    label: "3. Multi-Brand Ripple Disruption",
    desc: "Marks cross-brand primary EMP-004 unavailable Jan 19, impacting Kaya Pure + Zest Organics.",
  },
  {
    key: "no_eligible_backup",
    label: "4. Unresolvable Shortage (No Backup)",
    desc: "Simultaneous unavailability of primary + pod relief on Jan 20 showing exact shortage reporting.",
  },
  {
    key: "backup_recovery",
    label: "5. Run Localized Partial Recovery",
    desc: "Executes CP-SAT partial repair on conflicted days while preserving unaffected assignments.",
  },
];

export const OverviewPage: React.FC = () => {
  const { activeRoster, isLoadingRoster, rosterLoadFailed, month, setMonth, pods, employees, brands, processes, refreshAll } = useRosterContext();
  const [scenarioMsg, setScenarioMsg] = useState<string | null>(null);
  const [runningKey, setRunningKey] = useState<string | null>(null);
  const isDemoMonth = month === "2027-01";

  const stored = activeRoster?.summary_metrics;
  // Old drafts predate process-day counters. Do not rewrite revision history.
  const legacy = useQuery({
    queryKey: ["coverage-analysis", activeRoster?.id],
    queryFn: () => api.getCoverageAnalysis(activeRoster!.id),
    enabled: !!activeRoster && stored?.required_process_days == null &&
      (activeRoster.status === "DRAFT" || activeRoster.status === "VALIDATED"),
  });
  const metrics = useMemo(() => stored && stored.required_process_days == null &&
    legacy.data?.metrics && activeRoster?.status !== "PUBLISHED" && activeRoster?.status !== "ARCHIVED"
    ? { ...stored, ...legacy.data.metrics } : stored, [stored, legacy.data, activeRoster?.status]);

  const podChartData = useMemo(() => {
    if (!activeRoster) return [];
    const empPod = new Map(employees.map((e) => [e.id, e.pod_id]));
    const counts = new Map<number, { working: number; standby: number; off: number }>();
    for (const p of pods) counts.set(p.id, { working: 0, standby: 0, off: 0 });
    for (const ent of activeRoster.entries) {
      const pid = empPod.get(ent.employee_id);
      if (!pid || !counts.has(pid)) continue;
      const bucket = counts.get(pid)!;
      if (ent.daily_status === "WORKING") bucket.working += 1;
      else if (ent.daily_status === "STANDBY") bucket.standby += 1;
      else bucket.off += 1;
    }
    return pods.map((p) => ({
      name: p.code.replace("POD-", ""),
      Working: counts.get(p.id)?.working ?? 0,
      Standby: counts.get(p.id)?.standby ?? 0,
      OffLeave: counts.get(p.id)?.off ?? 0,
    }));
  }, [activeRoster, employees, pods]);

  const { statusBreakdown, backupShifts, backupAllocations } = useMemo(() => {
    const counts = new Map<string, number>();
    let shifts = 0;
    let allocations = 0;
    for (const entry of activeRoster?.entries ?? []) {
      counts.set(entry.daily_status, (counts.get(entry.daily_status) ?? 0) + 1);
      const backups = entry.allocations.filter(a => a.allocation_source === "BACKUP").length;
      if (backups) shifts++;
      allocations += backups;
    }
    const categories = [
      ["WORKING", "Working", "#4f46e5"],
      ["STANDBY", "Standby", "#8b5cf6"],
      ["WEEKLY_OFF", "Weekly Off", "#94a3b8"],
      ["PLANNED_LEAVE", "Leave", "#f59e0b"],
      ["COMP_OFF", "Comp-Off", "#0d9488"],
      ["PUBLIC_HOLIDAY_OFF", "Holiday", "#0284c7"],
      ["UNAVAILABLE", "Unavailable", "#e11d48"],
    ];
    return {
      statusBreakdown: categories.map(([status, name, color]) => ({
        name, color, value: counts.get(status) ?? 0,
      })).filter(item => item.value > 0),
      backupShifts: shifts,
      backupAllocations: allocations,
    };
  }, [activeRoster]);

  const triggerScenario = async (key: string) => {
    if (key === "normal" && !window.confirm("Reset the entire active workspace? This replaces all roster revisions, audit history, leave, holidays and overrides across all months.")) {
      return;
    }
    setRunningKey(key);
    setScenarioMsg(null);
    try {
      const res = await api.triggerDemoScenario(key);
      if (key === "normal") setMonth("2027-01");
      setScenarioMsg(res.message);
      await refreshAll();
    } catch (err) {
      setScenarioMsg(err instanceof Error ? err.message : "Scenario failed");
    } finally {
      setRunningKey(null);
    }
  };

  const singleBrands = brands.filter((b) => b.is_single_resource).length;
  const multiBrands = brands.length - singleBrands;
  const primaryEmps = employees.filter((e) => e.employee_type === "PRIMARY").length;
  const reliefEmps = employees.filter((e) => e.employee_type === "RELIEF").length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Operations Command Overview</h1>
          <p className="text-xs text-slate-500">
            Real-time metrics computed directly from PostgreSQL schedule allocations and deterministic conflict audits.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/planner">
            <Button size="sm">
              Open Roster Planner <ArrowUpRight className="h-3.5 w-3.5" />
            </Button>
          </Link>
          <Button
            size="sm"
            variant="outline"
            onClick={() => triggerScenario("normal")}
            disabled={runningKey !== null}
          >
            <RotateCcw className="h-3.5 w-3.5" /> Reset Demo Data
          </Button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Workforce & Pods</span>
            <Users className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">{employees.length} Employees</div>
          <div className="mt-1 text-xs text-slate-500">
            {primaryEmps} primary • {reliefEmps} relief across {pods.length} pods
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Brand Portfolio</span>
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">{brands.length} D2C Brands</div>
          <div className="mt-1 text-xs text-slate-500">
            {singleBrands} single-resource • {multiBrands} multi-resource • {processes.length} processes
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span title="Each filled staffing slot counts up to the required headcount per process and date.">Staffing slot coverage</span>
            <CheckCircle2 className="h-4 w-4 text-indigo-600" />
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900">
            {metrics?.coverage_percentage != null ? metrics.coverage_percentage + "%" : "N/A"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {metrics ? metrics.covered_slots + " / " + metrics.total_required_slots + " staffing slots filled"
              : rosterLoadFailed ? "Unable to load roster. Refresh to retry."
              : isLoadingRoster ? "Loading roster..." : "Generate a roster in the planner."}
            {metrics?.missing_slots != null && <> ({metrics.missing_slots} missing)</>}
            {metrics?.required_process_days != null && (
              <span className="block" title="A required brand, process and date counts only when fully staffed. Closed and zero-demand days are excluded.">
                Process-days: {metrics.covered_process_days} / {metrics.required_process_days} ({metrics.process_day_coverage_percentage}%)
              </span>
            )}
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Validation Health</span>
            <AlertTriangle
              className={`h-4 w-4 ${(metrics?.error_count ?? 0) > 0 ? "text-rose-600" : "text-emerald-600"}`}
            />
          </div>
          {!metrics ? (
            <p className="mt-3 text-sm text-slate-500">No validation results available.</p>
          ) : (
            <>
              <div className="mt-2 flex items-baseline gap-2">
                <span className="text-2xl font-semibold text-slate-900">{metrics.error_count} Errors</span>
                <span className="text-xs text-amber-700">{metrics.warning_count} Warnings</span>
              </div>
              <div className="mt-1 text-xs text-slate-500" title="One employee working backup on one date counts as one shift, even across several processes.">
                {backupShifts} backup shifts across {backupAllocations} process assignments
              </div>
            </>
          )}
        </Card>
      </div>

      {activeRoster?.status === "DRAFT" && (metrics?.missing_slots ?? 0) > 0 &&
        activeRoster.scheduling_runs.some(run => run.notes?.includes("Stage 1 coverage=FEASIBLE")) && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
          This saved draft has staffing gaps. The solver did not prove that these gaps are unavoidable.{" "}
          <Link className="font-semibold underline" to="/planner">Generate a new revision in the planner</Link>
          {" "}to try again while retaining the original, or{" "}
          <Link className="font-semibold underline" to="/conflicts">review the current gaps</Link>.
        </div>
      )}

      {/* Charts */}
      {activeRoster && <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="p-4 lg:col-span-2">
          <h2 className="text-sm font-semibold text-slate-800">Pod Shift Distribution</h2>
          <p className="text-xs text-slate-500">Calculated from persisted daily roster entries for {activeRoster?.month ?? "selected month"}.</p>
          <div className="mt-3 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={podChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar isAnimationActive={false} dataKey="Working" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="Standby" fill="#8b5cf6" radius={[4, 4, 0, 0]} />
                <Bar isAnimationActive={false} dataKey="OffLeave" name="Off / Leave / Unavailable" fill="#cbd5e1" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-800">Monthly Entry Mix</h2>
          <p className="text-xs text-slate-500">Total employee-days across active roster.</p>
          <div className="mt-3 h-64">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie isAnimationActive={false} data={statusBreakdown} dataKey="value" nameKey="name" innerRadius={48} outerRadius={78} paddingAngle={2}>
                  {statusBreakdown.map((entry, idx) => (
                    <Cell key={idx} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex flex-wrap justify-center gap-3 text-xs">
            {statusBreakdown.map((s) => (
              <span key={s.name} className="flex items-center gap-1.5 text-slate-600">
                <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: s.color }} />
                {s.name}: <strong>{s.value}</strong>
              </span>
            ))}
          </div>
        </Card>
      </div>}

      {/* Reproducible Demonstration Scenarios */}
      <Card className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">Reproducible Operational Scenarios</h2>
            <p className="text-xs text-slate-500">
              Trigger real scheduling disruptions on the January 2027 dataset to inspect conflict detection, multi-brand ripples, and recovery.
            </p>
          </div>
          {activeRoster && (
            <Badge tone={activeRoster.summary_metrics?.error_count === 0 ? "success" : "danger"}>
              Current State: {activeRoster.summary_metrics?.error_count ?? 0} Error(s)
            </Badge>
          )}
        </div>

        {!isDemoMonth && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            <span>Demo scenarios target the seeded <strong>2027-01</strong> dataset (active month is {month}).</span>
            <button
              type="button"
              onClick={() => setMonth("2027-01")}
              className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-medium text-amber-800 hover:bg-amber-100"
            >
              Switch to 2027-01
            </button>
          </div>
        )}

        {scenarioMsg && (
          <div className="mt-3 rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
            {scenarioMsg}
          </div>
        )}

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {SCENARIOS.map((sc) => (
            <div key={sc.key} className="flex flex-col justify-between rounded-md border border-slate-200 bg-slate-50/70 p-3">
              <div>
                <div className="text-xs font-semibold text-slate-800">{sc.label}</div>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{sc.desc}</p>
              </div>
              <div className="mt-3 flex items-center justify-between">
                <Button
                  size="sm"
                  variant={sc.key === "backup_recovery" || sc.key === "normal" ? "primary" : "outline"}
                  onClick={() => triggerScenario(sc.key)}
                  disabled={runningKey !== null || (!isDemoMonth && sc.key !== "normal")}
                >
                  <Play className="h-3 w-3" />
                  {runningKey === sc.key ? "Running..." : "Run Scenario"}
                </Button>
                {sc.key !== "normal" && sc.key !== "backup_recovery" && (
                  <Link to="/conflicts" className="text-[11px] font-medium text-indigo-600 hover:underline">
                    View Conflicts →
                  </Link>
                )}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
};
