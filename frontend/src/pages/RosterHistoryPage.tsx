import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { GitBranch, RotateCcw } from "lucide-react";
import { Badge, Button, Card } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api, getActiveWorkspaceId } from "@/services/api";

export const RosterHistoryPage: React.FC = () => {
  const { rosters, selectedRosterId, setSelectedRosterId, activeRoster, refreshAll } = useRosterContext();
  const shared = getActiveWorkspaceId() === "default";
  const [actionError, setActionError] = useState<string | null>(null);
  const [resetting, setResetting] = useState(false);

  const auditQuery = useQuery({
    queryKey: ["audit-logs", selectedRosterId],
    queryFn: () => api.getAuditLogs(selectedRosterId!),
    enabled: selectedRosterId !== null,
  });

  const handleResetDemo = async () => {
    if (!window.confirm("Replace this workspace's roster history, leave, holidays and coverage overrides? Shared organization settings and other workspaces will be preserved.")) {
      return;
    }
    setActionError(null);
    setResetting(true);
    try {
      await api.resetDemo();
      await refreshAll();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Reset failed. Refresh before retrying.");
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Roster Versions, Solver Runs & Audit History</h1>
          <p className="text-xs text-slate-500">
            Immutable published revisions, CP-SAT solver telemetry, and chronological audit trail.
          </p>
        </div>
        <Button size="sm" variant="outline" onClick={handleResetDemo} disabled={resetting}>
          <RotateCcw className="h-3.5 w-3.5" />
          {resetting ? "Resetting..." : shared ? "Reset Shared Baseline" : "Reset Sandbox"}
        </Button>
      </div>

      {actionError && <p role="alert" className="text-sm text-rose-700">{actionError}</p>}
      {/* Revisions Table */}
      <Card className="overflow-hidden">
        <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700">
          Roster Revisions ({rosters.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-100 text-slate-600">
              <tr>
                <th className="px-4 py-2 font-semibold">Revision</th>
                <th className="px-4 py-2 font-semibold">Status</th>
                <th className="px-4 py-2 font-semibold">Slot coverage</th>
                <th className="px-4 py-2 font-semibold">Errors / Warnings</th>
                <th className="px-4 py-2 font-semibold">Created</th>
                <th className="px-4 py-2 text-right font-semibold">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rosters.map((r) => (
                <tr key={r.id} className={r.id === selectedRosterId ? "bg-indigo-50/40" : "hover:bg-slate-50"}>
                  <td className="px-4 py-2.5 font-medium text-slate-800">
                    {r.name} <span className="text-slate-400">(#{r.revision_number})</span>
                  </td>
                  <td className="px-4 py-2.5">
                    <Badge
                      tone={
                        r.status === "PUBLISHED"
                          ? "success"
                          : r.status === "VALIDATED"
                            ? "info"
                            : r.status === "ARCHIVED"
                              ? "neutral"
                              : "warning"
                      }
                    >
                      {r.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-2.5 font-semibold">{r.summary_metrics?.coverage_percentage ?? 0}%</td>
                  <td className="px-4 py-2.5">
                    {r.summary_metrics?.error_count ?? 0} err / {r.summary_metrics?.warning_count ?? 0} warn
                  </td>
                  <td className="px-4 py-2.5 text-slate-500">{new Date(r.created_at).toLocaleString()}</td>
                  <td className="px-4 py-2.5 text-right">
                    <div className="flex justify-end gap-1.5">
                      <Button size="sm" variant="outline" onClick={() => setSelectedRosterId(r.id)}>
                        Inspect
                      </Button>
                      {r.status === "PUBLISHED" && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            setActionError(null);
                            try {
                              const created = await api.reviseRoster(r.id);
                              await refreshAll();
                              setSelectedRosterId(created.id);
                            } catch (error) {
                              setActionError(error instanceof Error ? error.message : "Could not create revision.");
                            }
                          }}
                        >
                          <GitBranch className="h-3.5 w-3.5" /> Branch Draft
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Scheduling Runs & Audit Logs */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-800">CP-SAT Scheduling Runs</h2>
          <p className="mt-1 text-xs text-slate-600">
            Coverage is optimized first. Repairs then minimize changes. The last stage balances
            backup use, preferences and fairness. UNKNOWN or SKIPPED leaves that stage unproven.
            Check validation for staffing gaps and publishing eligibility.
          </p>
          <div className="mt-3 space-y-2 text-xs">
            {(activeRoster?.scheduling_runs ?? []).map((run) => (
              <div key={run.id} className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-800">{run.run_type}</span>
                  <Badge tone={run.solver_status === "OPTIMAL" || run.solver_status === "FEASIBLE" ? "success" : "danger"}>
                    {run.solver_status === "OPTIMAL" && run.notes?.includes("Stage 1 coverage=") &&
                    (!run.notes.includes("Stage 3 soft=OPTIMAL") || /=(UNKNOWN|FEASIBLE|SKIPPED)/.test(run.notes))
                      ? "FEASIBLE" : run.solver_status} • {run.duration_ms}ms
                  </Badge>
                </div>
                {run.notes && <p className="mt-1 text-slate-600">{run.notes.replace(/unmet slots=(\d+); Stage/, "gap process-days=$1 (legacy); Stage")}</p>}
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-800">Audit Trail</h2>
          <div className="mt-3 max-h-80 space-y-2 overflow-y-auto text-xs">
            {(auditQuery.data ?? []).map((log) => (
              <div key={log.id} className="rounded-md border border-slate-200 p-2.5">
                <div className="flex items-center justify-between">
                  <Badge tone="info">{log.action_type}</Badge>
                  <span className="text-[11px] text-slate-400">{new Date(log.created_at).toLocaleString()}</span>
                </div>
                <div className="mt-1 text-[11px] text-slate-600">
                  {log.entity_type} #{log.entity_id} • by {log.actor}
                </div>
                <pre className="mt-1 overflow-x-auto rounded bg-slate-50 p-1.5 text-[10px] text-slate-600">
                  {JSON.stringify(log.details)}
                </pre>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
};
