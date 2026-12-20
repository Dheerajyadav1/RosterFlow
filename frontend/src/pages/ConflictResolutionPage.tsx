import React, { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Sparkles, UserCheck, Wrench, X } from "lucide-react";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";
import type { BackupRecommendationResponse, RosterConflict } from "@/types/roster";

export const ConflictResolutionPage: React.FC = () => {
  const { month, activeRoster } = useRosterContext();
  return <ConflictView key={[month, activeRoster?.id].join(":")} />;
};

const ConflictView: React.FC = () => {
  const { activeRoster } = useRosterContext();
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  return <ConflictPanel key={activeRoster?.version_id} statusMsg={statusMsg} setStatusMsg={setStatusMsg} />;
};

const ConflictPanel: React.FC<{
  statusMsg: string | null;
  setStatusMsg: (message: string | null) => void;
}> = ({ statusMsg, setStatusMsg }) => {
  const { activeRoster, month, isLoadingRoster, rosterLoadFailed, brands, processes, employees, refreshAll } = useRosterContext();
  const [searchParams, setSearchParams] = useSearchParams();
  const dateFilter = searchParams.get("date");
  const brandFilter = searchParams.get("brandId");
  const processFilter = searchParams.get("processId");
  const hasFocusFilter = Boolean(dateFilter || brandFilter || processFilter);
  const autoInspectedKey = useRef<string | null>(null);

  const [severityFilter, setSeverityFilter] = useState<"ALL" | "ERROR" | "WARNING">("ALL");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [inspection, setInspection] = useState<{
    conflict: RosterConflict;
    backups: BackupRecommendationResponse | null;
    explanation: { source: string; summary: string };
  } | null>(null);
  const [busy, setBusy] = useState(false);

  const brandMap = useMemo(() => new Map(brands.map((b) => [b.id, b])), [brands]);
  const procMap = useMemo(() => new Map(processes.map((p) => [p.id, p])), [processes]);
  const empMap = useMemo(() => new Map(employees.map((e) => [e.id, e])), [employees]);

  const openConflicts = useMemo(() => {
    if (!activeRoster) return [];
    return activeRoster.conflicts
      .filter((c) => !c.is_resolved)
      .filter((c) => severityFilter === "ALL" || c.severity === severityFilter)
      .filter((c) => !dateFilter || c.conflict_date === dateFilter)
      .filter((c) => !brandFilter || String(c.brand_id ?? "") === brandFilter)
      .filter((c) => !processFilter || String(c.process_id ?? "") === processFilter)
      .sort((a, b) => (a.severity === b.severity ? a.conflict_date.localeCompare(b.conflict_date) : a.severity === "ERROR" ? -1 : 1));
  }, [activeRoster, severityFilter, dateFilter, brandFilter, processFilter]);

  const selectedConflict = openConflicts.find(c => c.id === selectedId);
  const currentInspection = inspection?.conflict === selectedConflict ? inspection : null;
  const backupData = currentInspection?.backups;
  const aiExplanation = currentInspection?.explanation;

  const inspectConflict = (conflict: RosterConflict) => {
    if (conflict.id === selectedId || busy) return;
    setInspection(null);
    setStatusMsg(null);
    setSelectedId(conflict.id);
  };

  useEffect(() => {
    let current = true;
    setInspection(null);
    if (!activeRoster || !selectedConflict) {
      setSelectedId(null);
      setInspecting(false);
      return;
    }
    const c = selectedConflict;
    setInspecting(true);
    const gap = c.severity === "ERROR" && ["COVERAGE_GAP", "UNDERSTAFFED_PROCESS"].includes(c.conflict_type);
    Promise.all([
      api.explainConflict(activeRoster.id, c.id),
      gap && c.brand_id && c.process_id
        ? api.recommendBackups(activeRoster.id, c.conflict_date, c.brand_id, c.process_id)
        : Promise.resolve(null),
    ]).then(([explanation, backups]) => {
      if (!current) return;
      setInspection({ conflict: c, explanation, backups });
    }).catch(err => {
      if (current) setStatusMsg(err instanceof Error ? err.message : "Failed to load recommendations");
    }).finally(() => {
      if (current) setInspecting(false);
    });
    return () => { current = false; };
  }, [activeRoster, selectedConflict, setStatusMsg]);

  useEffect(() => {
    if (!hasFocusFilter || !activeRoster || openConflicts.length === 0) return;
    const key = `${activeRoster.id}|${dateFilter ?? ""}|${brandFilter ?? ""}|${processFilter ?? ""}`;
    if (autoInspectedKey.current === key) return;
    autoInspectedKey.current = key;
    setSelectedId(openConflicts[0].id);
  }, [hasFocusFilter, activeRoster, openConflicts, dateFilter, brandFilter, processFilter]);

  const applyCandidate = async (candidateId: number) => {
    if (!activeRoster || !selectedConflict || !backupData || busy || inspecting || isPublished) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      await api.applyBackup(activeRoster.id, {
        conflict_id: selectedConflict.id,
        expected_version_id: activeRoster.version_id,
        target_date: backupData.target_date,
        brand_id: backupData.brand_id,
        process_id: backupData.process_id,
        candidate_employee_id: candidateId,
        lock_assignment: true,
      });
      setStatusMsg("Backup assigned and roster revalidated successfully.");
      setSelectedId(null);
      setInspection(null);
      await refreshAll();
    } catch (err) {
      setSelectedId(null);
      setStatusMsg(err instanceof Error ? err.message : "Failed to apply backup");
      await refreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handlePartialRepair = async () => {
    if (!activeRoster) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = (await api.partialRepair(activeRoster.id)) as {
        changed_entries: number;
        error_count: number;
        coverage_percentage: number;
      };
      setStatusMsg(
        `Partial repair adjusted ${res.changed_entries} entries. Slot coverage: ${res.coverage_percentage}%. Remaining errors: ${res.error_count}.` +
        (res.error_count ? " Review remaining gaps manually. Locked shifts were preserved." : "")
      );
      await refreshAll();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Partial repair failed");
    } finally {
      setBusy(false);
    }
  };

  const isPublished = activeRoster?.status === "PUBLISHED" || activeRoster?.status === "ARCHIVED";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Conflict Detection & Backup Resolution</h1>
          <p className="text-xs text-slate-500">
            Deterministic conflict audit separating mandatory blocking errors from soft preference warnings.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Conflict severity"
            disabled={!activeRoster || rosterLoadFailed}
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value as "ALL" | "ERROR" | "WARNING")}
            className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs"
          >
            <option value="ALL">All Severities</option>
            <option value="ERROR">Errors Only</option>
            <option value="WARNING">Preference Warnings</option>
          </select>
          {activeRoster && !isPublished && (
            <Button size="sm" onClick={handlePartialRepair} disabled={busy || !activeRoster.conflicts.some(c => !c.is_resolved && c.severity === "ERROR")}
              title="Repairs all open errors across this revision, regardless of filters">
              <Wrench className="h-3.5 w-3.5" />
              Auto-Repair Open Gaps
            </Button>
          )}
        </div>
      </div>

      {hasFocusFilter && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
          <span>
            Filtered from Coverage Analysis
            {dateFilter && <> • Date: <strong>{dateFilter}</strong></>}
            {brandFilter && <> • Brand: <strong>{brandMap.get(Number(brandFilter))?.name ?? `#${brandFilter}`}</strong></>}
            {processFilter && <> • Process: <strong>{procMap.get(Number(processFilter))?.code ?? `#${processFilter}`}</strong></>}
          </span>
          <button
            type="button"
            onClick={() => {
              autoInspectedKey.current = null;
              setSearchParams({});
            }}
            className="inline-flex items-center gap-1 rounded border border-indigo-300 bg-white px-2 py-0.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
          >
            <X className="h-3 w-3" /> Clear filter
          </button>
        </div>
      )}

      {statusMsg && (
        <div className="rounded-md border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs text-indigo-900">
          {statusMsg}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Conflict Queue */}
        <Card className="lg:col-span-7 overflow-hidden">
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700">
            Active Validation Findings ({openConflicts.length})
          </div>
          {!activeRoster || rosterLoadFailed ? (
            <p role="status" className="p-8 text-center text-sm text-slate-600">
              {rosterLoadFailed ? "Unable to load the roster. Refresh to retry." :
                isLoadingRoster ? "Loading findings..." : "No roster generated for " + month + " yet."}
            </p>
          ) : openConflicts.length === 0 && activeRoster.conflicts.some(c => !c.is_resolved) ? (
            <p className="p-8 text-center text-sm text-slate-600">No findings match these filters. Other findings remain open.</p>
          ) : openConflicts.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-10 text-center">
              <CheckCircle2 className="h-8 w-8 text-emerald-600" />
              <div className="mt-2 text-sm font-semibold text-slate-800">Zero Open Conflicts</div>
              <p className="mt-1 text-xs text-slate-500">All mandatory coverage, capacity, and leave rules are satisfied.</p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 max-h-[650px] overflow-y-auto">
              {openConflicts.map((c) => (
                <div
                  role="button"
                  tabIndex={0}
                  onKeyDown={e => { if (e.key === "Enter") inspectConflict(c); }}
                  key={c.id}
                  onClick={() => inspectConflict(c)}
                  className={`cursor-pointer p-3.5 transition-colors hover:bg-slate-50 ${
                    selectedConflict?.id === c.id ? "bg-indigo-50/70" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Badge tone={c.severity === "ERROR" ? "danger" : "warning"}>{c.severity}</Badge>
                      <span className="text-xs font-semibold text-slate-800">{c.conflict_type}</span>
                      <span className="text-xs text-slate-500">{c.conflict_date}</span>
                    </div>
                    {c.shortage !== null && c.shortage > 0 && (
                      <span className="text-xs font-semibold text-rose-700">Shortage: {c.shortage}</span>
                    )}
                  </div>
                  <p className="mt-1.5 text-xs text-slate-700">{c.explanation}</p>
                  <div className="mt-1.5 flex flex-wrap gap-2 text-[11px] text-slate-500">
                    {c.brand_id && <span>Brand: <strong>{brandMap.get(c.brand_id)?.name}</strong></span>}
                    {c.process_id && <span>Process: <strong>{procMap.get(c.process_id)?.code}</strong></span>}
                    {c.employee_id && <span>Employee: <strong>{empMap.get(c.employee_id)?.name}</strong></span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Resolution & Backup Panel */}
        <Card className="lg:col-span-5 p-4">
          {!selectedConflict ? (
            <div className="flex h-64 flex-col items-center justify-center text-center text-xs text-slate-500">
              <AlertTriangle className="h-6 w-6 text-slate-300" />
              <p className="mt-2">Select any conflict on the left to inspect its root cause and ranked backup candidates.</p>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="border-b border-slate-200 pb-3">
                <div className="flex items-center gap-2">
                  <Badge tone={selectedConflict.severity === "ERROR" ? "danger" : "warning"}>
                    {selectedConflict.severity}
                  </Badge>
                  <span className="text-sm font-semibold text-slate-900">{selectedConflict.conflict_type}</span>
                </div>
                <p className="mt-1 text-xs text-slate-600">{selectedConflict.explanation}</p>
              </div>

              {aiExplanation && (
                <div className="rounded-md border border-indigo-200 bg-indigo-50/60 p-3 text-xs text-indigo-950">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                    Diagnostic Brief ({aiExplanation.source === "gemini_ai" ? "AI-Assisted" : "Deterministic Engine"})
                  </div>
                  <p className="mt-1 leading-relaxed">{aiExplanation.summary}</p>
                </div>
              )}

              {inspecting && <div className="text-xs text-slate-500">Evaluating eligible backup candidates...</div>}

              {backupData && (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Ranked Backup Candidates ({backupData.candidates.length})
                    </h3>
                    <span className="text-[11px] text-slate-400">
                      {backupData.eliminated_count} ineligible filtered out
                    </span>
                  </div>

                  {!isPublished && backupData.candidates.length > 0 && (
                    <p className="text-xs text-slate-600">
                      Apply covers this process and locks the full shift. Automatic repair preserves that lock.
                      To cover several gaps together, run automatic repair first.
                    </p>
                  )}
                  {backupData.candidates.length === 0 ? (
                    <div className="rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
                      No eligible backup candidate passes all hard shift, capacity, and weekly-off constraints on {backupData.target_date}.
                    </div>
                  ) : (
                    backupData.candidates.map((cand) => (
                      <div key={cand.employee_id} className="rounded-md border border-slate-200 p-3 text-xs">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="font-semibold text-slate-900">
                              {cand.name} <span className="text-slate-400">({cand.employee_code})</span>
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {cand.pod_name} • {cand.employee_type} • Score <strong>{cand.score}</strong>
                            </div>
                          </div>
                          {!isPublished && (
                            <Button size="sm" onClick={() => applyCandidate(cand.employee_id)} disabled={busy}>
                              <UserCheck className="h-3.5 w-3.5" /> Apply
                            </Button>
                          )}
                        </div>
                        <div className="mt-2 flex flex-wrap gap-2 text-[11px]">
                          <Badge tone="info">
                            Workload: {cand.existing_workload_units} → {cand.projected_workload_units}/{cand.max_daily_workload_units}u
                          </Badge>
                          <Badge tone="success">{cand.coverage_improvement}</Badge>
                        </div>
                        <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[11px] text-slate-600">
                          {cand.reasons.slice(0, 3).map((r, i) => (
                            <li key={i}>{r}</li>
                          ))}
                        </ul>
                        {cand.additional_conflicts.length > 0 && (
                          <div className="mt-1.5 text-[11px] text-amber-700">
                            Note: {cand.additional_conflicts.join("; ")}
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
};
