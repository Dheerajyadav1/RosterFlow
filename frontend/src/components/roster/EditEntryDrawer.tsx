import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Lock, Sparkles } from "lucide-react";
import { Badge, Button, Drawer } from "@/components/ui/primitives";
import { api } from "@/services/api";
import type {
  BackupRecommendationResponse,
  Brand,
  BrandProcessConfig,
  Employee,
  EmployeeAllocation,
  ProcessItem,
  RosterEntry,
} from "@/types/roster";

interface EditEntryDrawerProps {
  open: boolean;
  onClose: () => void;
  rosterId: number;
  isPublished: boolean;
  entry: RosterEntry | null;
  employee: Employee | null;
  brands: Brand[];
  processes: ProcessItem[];
  configs: BrandProcessConfig[];
  allocations: EmployeeAllocation[];
  onSaved: () => Promise<void>;
}

const STATUS_OPTIONS = [
  "WORKING",
  "STANDBY",
  "WEEKLY_OFF",
  "PLANNED_LEAVE",
  "COMP_OFF",
  "PUBLIC_HOLIDAY_OFF",
  "UNAVAILABLE",
] as const;

export const EditEntryDrawer: React.FC<EditEntryDrawerProps> = ({
  open,
  onClose,
  rosterId,
  isPublished,
  entry,
  employee,
  brands,
  processes,
  configs,
  allocations,
  onSaved,
}) => {
  const [dailyStatus, setDailyStatus] = useState<string>("WORKING");
  const [selectedPairs, setSelectedPairs] = useState<Array<{ brand_id: number; process_id: number }>>([]);
  const [isLocked, setIsLocked] = useState<boolean>(true);
  const [overrideNote, setOverrideNote] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [impactSummary, setImpactSummary] = useState<{ errors: number; warnings: number; coverage: number } | null>(null);
  const [backupHelp, setBackupHelp] = useState<BackupRecommendationResponse | null>(null);

  useEffect(() => {
    if (entry) {
      setDailyStatus(entry.daily_status);
      setSelectedPairs(entry.allocations.map((a) => ({ brand_id: a.brand_id, process_id: a.process_id })));
      setIsLocked(entry.is_locked);
      setOverrideNote(entry.override_note ?? "");
      setErrorMsg(null);
      setImpactSummary(null);
      setBackupHelp(null);
    }
  }, [entry]);

  if (!entry || !employee) return null;

  const brandMap = new Map(brands.map((b) => [b.id, b]));
  const procMap = new Map(processes.map((p) => [p.id, p]));
  const cfgMap = new Map(configs.map((c) => [`${c.brand_id}:${c.process_id}`, c]));

  // Show employee's authorized allocations first, plus option to inspect all active configs
  const empAllocSet = new Set(
    allocations.filter((a) => a.employee_id === employee.id).map((a) => `${a.brand_id}:${a.process_id}`)
  );

  const availableConfigs = configs.filter((c) => empAllocSet.has(`${c.brand_id}:${c.process_id}`));

  const togglePair = (brandId: number, processId: number) => {
    const exists = selectedPairs.some((p) => p.brand_id === brandId && p.process_id === processId);
    if (exists) {
      setSelectedPairs(selectedPairs.filter((p) => !(p.brand_id === brandId && p.process_id === processId)));
    } else {
      setSelectedPairs([...selectedPairs, { brand_id: brandId, process_id: processId }]);
    }
  };

  const projectedUnits =
    dailyStatus === "WORKING"
      ? selectedPairs.reduce((acc, p) => acc + (cfgMap.get(`${p.brand_id}:${p.process_id}`)?.workload_units ?? 2), 0)
      : 0;
  const distinctBrands = dailyStatus === "WORKING" ? new Set(selectedPairs.map((p) => p.brand_id)).size : 0;

  const handleSave = async () => {
    setSaving(true);
    setErrorMsg(null);
    try {
      const res = (await api.updateEntry(rosterId, entry.id, {
        daily_status: dailyStatus,
        allocations: dailyStatus === "WORKING" ? selectedPairs : [],
        is_locked: isLocked,
        override_note: overrideNote || undefined,
        expected_version_id: entry.version_id,
      })) as { validation: { error_count: number; warning_count: number; coverage_percentage: number } };

      setImpactSummary({
        errors: res.validation.error_count,
        warnings: res.validation.warning_count,
        coverage: res.validation.coverage_percentage,
      });

      // If switching to non-working created a gap on one of their primary assignments, load backup recommendation
      if (dailyStatus !== "WORKING" && entry.allocations.length > 0 && res.validation.error_count > 0) {
        const first = entry.allocations[0];
        const bk = await api.recommendBackups(rosterId, entry.work_date, first.brand_id, first.process_id);
        setBackupHelp(bk);
      }

      await onSaved();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save entry");
    } finally {
      setSaving(false);
    }
  };

  const handleQuickBackup = async (candidateId: number) => {
    if (!backupHelp) return;
    setSaving(true);
    try {
      await api.applyBackup(rosterId, {
        target_date: backupHelp.target_date,
        brand_id: backupHelp.brand_id,
        process_id: backupHelp.process_id,
        candidate_employee_id: candidateId,
        lock_assignment: true,
      });
      await onSaved();
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to apply backup");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`${employee.name} (${employee.employee_code})`}
      subtitle={`Date: ${entry.work_date} • Shift: ${employee.shift_type} • Lock v${entry.version_id}`}
    >
      <div className="space-y-5 text-sm">
        {isPublished && (
          <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
            This roster is <strong>PUBLISHED</strong> and immutable. Create a new draft revision from the Planner toolbar to edit.
          </div>
        )}

        {errorMsg && (
          <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        <div>
          <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
            Daily Status
          </label>
          <select
            value={dailyStatus}
            disabled={isPublished}
            onChange={(e) => setDailyStatus(e.target.value)}
            className="mt-1.5 h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-sm focus:border-indigo-500 focus:outline-none"
          >
            {STATUS_OPTIONS.map((st) => (
              <option key={st} value={st}>
                {st.replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </div>

        {dailyStatus === "WORKING" && (
          <div>
            <div className="flex items-center justify-between">
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Brand & Process Allocations
              </label>
              <span className="text-xs text-slate-500">
                {projectedUnits}/{employee.max_daily_workload_units} units • {distinctBrands}/{employee.max_brands_per_day} brands
              </span>
            </div>
            <div className="mt-2 max-h-60 space-y-1.5 overflow-y-auto rounded-md border border-slate-200 p-2.5">
              {availableConfigs.length === 0 ? (
                <p className="text-xs text-slate-500">No authorized brand-process allocations configured for this employee.</p>
              ) : (
                availableConfigs.map((cfg) => {
                  const checked = selectedPairs.some(
                    (p) => p.brand_id === cfg.brand_id && p.process_id === cfg.process_id
                  );
                  const brand = brandMap.get(cfg.brand_id);
                  const proc = procMap.get(cfg.process_id);
                  return (
                    <label
                      key={cfg.id}
                      className="flex cursor-pointer items-center justify-between rounded px-2 py-1.5 hover:bg-slate-50"
                    >
                      <span className="flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          disabled={isPublished}
                          checked={checked}
                          onChange={() => togglePair(cfg.brand_id, cfg.process_id)}
                          className="rounded border-slate-300 text-indigo-600"
                        />
                        <span className="font-medium text-slate-800">{brand?.name}</span>
                        <Badge tone="neutral">{proc?.code}</Badge>
                      </span>
                      <span className="text-[11px] text-slate-500">{cfg.workload_units}u</span>
                    </label>
                  );
                })
              )}
            </div>
          </div>
        )}

        <label className="flex items-center gap-2 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs">
          <input
            type="checkbox"
            disabled={isPublished}
            checked={isLocked}
            onChange={(e) => setIsLocked(e.target.checked)}
            className="rounded border-slate-300 text-indigo-600"
          />
          <Lock className="h-3.5 w-3.5 text-slate-500" />
          <span className="font-medium text-slate-700">Lock assignment against automated partial repair</span>
        </label>

        <div>
          <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
            Manager Note
          </label>
          <input
            type="text"
            disabled={isPublished}
            value={overrideNote}
            onChange={(e) => setOverrideNote(e.target.value)}
            placeholder="Optional audit reason..."
            className="mt-1.5 h-9 w-full rounded-md border border-slate-300 px-3 text-sm focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          {!isPublished && (
            <Button onClick={handleSave} disabled={saving}>
              {saving ? "Saving & Validating..." : "Save & Validate Impact"}
            </Button>
          )}
        </div>

        {impactSummary && (
          <div
            className={`rounded-md border p-3 text-xs ${
              impactSummary.errors === 0
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-rose-200 bg-rose-50 text-rose-800"
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold">
              {impactSummary.errors === 0 ? (
                <CheckCircle2 className="h-4 w-4" />
              ) : (
                <AlertCircle className="h-4 w-4" />
              )}
              Validation Result: {impactSummary.coverage}% Slot coverage • {impactSummary.errors} Error(s) • {impactSummary.warnings} Warning(s)
            </div>
          </div>
        )}

        {backupHelp && backupHelp.candidates.length > 0 && (
          <div className="rounded-md border border-indigo-200 bg-indigo-50/50 p-3">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-indigo-900">
              <Sparkles className="h-3.5 w-3.5" />
              Recommended Backups for {backupHelp.brand_name} ({backupHelp.process_code})
            </div>
            <div className="mt-2 space-y-2">
              {backupHelp.candidates.slice(0, 3).map((cand) => (
                <div key={cand.employee_id} className="flex items-center justify-between rounded border border-indigo-100 bg-white p-2 text-xs">
                  <div>
                    <div className="font-semibold text-slate-800">
                      {cand.name} <span className="text-slate-400">({cand.pod_name})</span>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Load: {cand.existing_workload_units} → {cand.projected_workload_units}/{cand.max_daily_workload_units}u • Score {cand.score}
                    </div>
                  </div>
                  <Button size="sm" onClick={() => handleQuickBackup(cand.employee_id)} disabled={saving}>
                    Assign
                  </Button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Drawer>
  );
};
