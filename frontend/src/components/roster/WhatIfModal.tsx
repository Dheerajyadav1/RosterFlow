import React, { useState } from "react";
import { ArrowRight, FlaskConical, Wrench } from "lucide-react";
import { Badge, Button, Modal } from "@/components/ui/primitives";
import { api } from "@/services/api";
import type { Brand, Employee, ProcessItem, WhatIfResponse } from "@/types/roster";

interface WhatIfModalProps {
  open: boolean;
  onClose: () => void;
  rosterId: number;
  month: string;
  isPublished: boolean;
  employees: Employee[];
  brands: Brand[];
  processes: ProcessItem[];
  onApplied: () => Promise<void>;
}

export const WhatIfModal: React.FC<WhatIfModalProps> = ({
  open,
  onClose,
  rosterId,
  month,
  isPublished,
  employees,
  brands,
  processes,
  onApplied,
}) => {
  const [scenarioType, setScenarioType] = useState<string>("EMPLOYEE_LEAVE");
  const [employeeId, setEmployeeId] = useState<number>(employees[1]?.id ?? employees[0]?.id ?? 1);
  const [brandId, setBrandId] = useState<number>(brands[0]?.id ?? 1);
  const [processId, setProcessId] = useState<number>(processes[0]?.id ?? 1);
  const [startDate, setStartDate] = useState<string>(`${month}-14`);
  const [endDate, setEndDate] = useState<string>(`${month}-15`);
  const [newMinCoverage, setNewMinCoverage] = useState<number>(2);
  const [operation, setOperation] = useState<"preview" | "apply" | null>(null);
  const loading = operation !== null;
  const [result, setResult] = useState<WhatIfResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const buildParams = (): Record<string, unknown> => {
    if (scenarioType === "EMPLOYEE_LEAVE" || scenarioType === "EMPLOYEE_UNAVAILABLE") {
      return { employee_id: employeeId, start_date: startDate, end_date: endDate };
    }
    if (scenarioType === "INCREASE_STAFFING") {
      return { brand_id: brandId, process_id: processId, target_date: startDate, new_min_coverage: newMinCoverage };
    }
    return { employee_id: employeeId, target_date: startDate, new_status: "WEEKLY_OFF" };
  };

  const runSimulation = async () => {
    setResult(null);
    setOperation("preview");
    setErrorMsg(null);
    try {
      const res = await api.simulateWhatIf(rosterId, {
        scenario_type: scenarioType,
        params: buildParams(),
        run_partial_repair: true,
      });
      setResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Simulation failed");
    } finally {
      setOperation(null);
    }
  };

  const handleApply = async (withRepair: boolean) => {
    if (!result || isPublished) return;
    setOperation("apply");
    setErrorMsg(null);
    try {
      await api.applyWhatIf(rosterId, {
        scenario_type: scenarioType,
        params: buildParams(),
        expected_version_id: result.version_id,
        apply_partial_repair: withRepair,
      });
      await onApplied();
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Apply failed");
    } finally {
      setOperation(null);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="What-If Operational Simulator"
      subtitle="Test availability, leave, or staffing changes in memory with localized partial repair preview before committing."
      maxWidth="max-w-3xl"
    >
      <div className="space-y-4 text-sm">
        <fieldset disabled={loading} onChange={() => setResult(null)} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-semibold text-slate-600">Scenario Type</label>
            <select
              value={scenarioType}
              onChange={(e) => {
                setScenarioType(e.target.value);
                setResult(null);
              }}
              className="mt-1 h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm"
            >
              <option value="EMPLOYEE_LEAVE">Employee Planned Leave</option>
              <option value="EMPLOYEE_UNAVAILABLE">Employee Sudden Unavailability</option>
              <option value="INCREASE_STAFFING">Increase Brand Staffing Requirement</option>
              <option value="WEEKLY_OFF_CHANGE">Weekly-Off Override</option>
            </select>
          </div>

          {scenarioType !== "INCREASE_STAFFING" ? (
            <div>
              <label className="block text-xs font-semibold text-slate-600">Employee</label>
              <select
                value={employeeId}
                onChange={(e) => setEmployeeId(Number(e.target.value))}
                className="mt-1 h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm"
              >
                {employees.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.employee_code} — {e.name}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Brand</label>
                <select
                  value={brandId}
                  onChange={(e) => setBrandId(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-xs"
                >
                  {brands.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Process</label>
                <select
                  value={processId}
                  onChange={(e) => setProcessId(Number(e.target.value))}
                  className="mt-1 h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-xs"
                >
                  {processes.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.code}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-600">
              {scenarioType === "INCREASE_STAFFING" || scenarioType === "WEEKLY_OFF_CHANGE" ? "Target Date" : "Start Date"}
            </label>
            <input
              type="date"
              min={month + "-01"}
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="mt-1 h-9 w-full rounded-md border border-slate-300 px-2.5 text-sm"
            />
          </div>

          {(scenarioType === "EMPLOYEE_LEAVE" || scenarioType === "EMPLOYEE_UNAVAILABLE") && (
            <div>
              <label className="block text-xs font-semibold text-slate-600">End Date</label>
              <input
                type="date"
                min={startDate}
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="mt-1 h-9 w-full rounded-md border border-slate-300 px-2.5 text-sm"
              />
            </div>
          )}

          {scenarioType === "INCREASE_STAFFING" && (
            <div>
              <label className="block text-xs font-semibold text-slate-600">New Min Staffing</label>
              <input
                type="number"
                min={1}
                max={10}
                value={newMinCoverage}
                onChange={(e) => setNewMinCoverage(Number(e.target.value))}
                className="mt-1 h-9 w-full rounded-md border border-slate-300 px-2.5 text-sm"
              />
            </div>
          )}
        </fieldset>

        {!isPublished && (
          <p className="rounded-md bg-slate-50 p-3 text-xs text-slate-600">
            {scenarioType === "WEEKLY_OFF_CHANGE"
              ? "Applying locks this day off in this revision. You can unlock it in the roster planner."
              : "Applying updates all editable rosters for this month in this workspace. Suggested repairs change assignments only in the selected revision."}
          </p>
        )}

        <div className="flex items-center justify-end gap-2">
          {loading && (
            <p role="status" className="text-sm text-slate-600">
              {operation === "preview"
                ? "Checking availability and testing coverage repairs. This may take a few seconds. No changes are saved."
                : "Saving changes and validating the roster..."}
            </p>
          )}
          <Button onClick={runSimulation} disabled={loading}>
            <FlaskConical className="h-4 w-4" />
            {operation === "preview" ? "Simulating..." : "Run Impact Simulation"}
          </Button>
        </div>

        {errorMsg && <div className="rounded border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-700">{errorMsg}</div>}

        {result && (
          <div className="space-y-4 border-t border-slate-200 pt-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                <div className="text-[11px] font-medium uppercase text-slate-500">Original slots</div>
                <div className="mt-1 text-lg font-semibold text-slate-900">{result.before.coverage_percentage.toFixed(2)}%</div>
                <div className="text-xs text-slate-500">{result.before.error_count} critical conflict(s)</div>
              </div>
              <div className="rounded-md border border-rose-200 bg-rose-50 p-3">
                <div className="text-[11px] font-medium uppercase text-rose-600">Unrepaired slots</div>
                <div className="mt-1 text-lg font-semibold text-rose-900">{result.after.coverage_percentage.toFixed(2)}%</div>
                <div className="text-xs text-rose-700">{result.after.error_count} critical conflict(s)</div>
              </div>
              {result.repaired_preview && (
                <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3">
                  <div className="text-[11px] font-medium uppercase text-emerald-700">Repaired slots</div>
                  <div className="mt-1 text-lg font-semibold text-emerald-900">
                    {result.repaired_preview.coverage_percentage.toFixed(2)}%
                  </div>
                  <div className="text-xs text-emerald-700">
                    {result.repaired_preview.error_count} error(s) • {result.repaired_preview.changed_entries_count} shift(s) adjusted
                  </div>
                </div>
              )}
            </div>

            <p className="text-xs text-slate-600">
              Repair can reassign unlocked shifts across brands on the selected dates, including existing gaps.
              Other dates stay fixed. Applying reruns the solver, so assignments may vary.
            </p>
            {[result.after, result.repaired_preview].map((stage, index) => stage && (
              <details key={index} className="text-xs text-slate-700">
                <summary className="cursor-pointer font-semibold">
                  {index ? "After repair" : "Before repair"} vs original: {stage.new_conflicts.length} new,
                  {" "}{stage.resolved_conflicts.length} resolved, {stage.persisting_error_count} persisting errors
                </summary>
                {stage.new_conflicts.map((item, i) => <p key={"new"+i}>New {item.date}: {item.explanation}</p>)}
                {stage.resolved_conflicts.map((item, i) => <p key={"old"+i}>Resolved {item.date}: {item.explanation}</p>)}
              </details>
            ))}
            {(result.repaired_preview ?? result.after).affected_brands.length > 0 && (
              <div className="text-xs">
                <span className="font-semibold text-slate-700">Affected Brands: </span>
                {(result.repaired_preview ?? result.after).affected_brands.map((b) => (
                  <Badge key={b} tone="danger" className="mr-1">
                    {b}
                  </Badge>
                ))}
              </div>
            )}

            {result.repaired_preview && result.repaired_preview.changes.length > 0 && (
              <div className="rounded-md border border-slate-200 p-3">
                <div className="mb-2 text-xs font-semibold text-slate-700">
                  Localized Partial Repair Diff ({result.repaired_preview.solver_status} in {result.repaired_preview.duration_ms}ms)
                </div>
                {result.repaired_preview.changed_entries_count > result.repaired_preview.changes.length && (
                  <p className="mb-2 text-xs text-slate-600">Showing {result.repaired_preview.changes.length} of {result.repaired_preview.changed_entries_count} adjusted shifts.</p>
                )}
                <div className="max-h-48 space-y-1 overflow-y-auto text-xs">
                  {result.repaired_preview.changes.map((ch, idx) => (
                    <div key={idx} className="flex flex-wrap items-center gap-2 rounded bg-slate-50 px-2 py-1">
                      <span className="font-medium text-slate-800">{ch.employee_name}</span>
                      <span className="text-slate-500">{ch.work_date}</span>
                      <Badge tone="neutral">{ch.old_status}</Badge>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <Badge tone="info">{ch.new_status}</Badge>
                      <span className="min-w-0 break-words text-slate-600">{ch.new_allocations.join(", ")}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap justify-end gap-2 border-t border-slate-200 pt-3">
              <Button variant="outline" onClick={onClose}>
                Cancel
              </Button>
              {!isPublished && (
                <>
                  <Button variant="outline" onClick={() => handleApply(false)} disabled={loading}>
                    Apply Change Only
                  </Button>
                  <Button onClick={() => handleApply(true)} disabled={loading || !result.repaired_preview}
                    title={result.repaired_preview ? undefined : "No repair preview is available. Apply the change only."}>
                    <Wrench className="h-3.5 w-3.5" />
                    Apply with Suggested Repair
                  </Button>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
};
