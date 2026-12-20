import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Badge, Card } from "@/components/ui/primitives";
import { cn } from "@/utils/cn";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";

const WEEKDAY_INITIAL = ["S", "M", "T", "W", "T", "F", "S"];

export const CoverageAnalysisPage: React.FC = () => {
  const { selectedRosterId, pods, month, rosterLoadFailed, isLoadingRoster } = useRosterContext();
  const [podFilter, setPodFilter] = useState<number | "ALL">("ALL");
  const [onlyGaps, setOnlyGaps] = useState(false);

  const query = useQuery({
    queryKey: ["coverage-analysis", selectedRosterId],
    queryFn: () => api.getCoverageAnalysis(selectedRosterId!),
    enabled: selectedRosterId !== null,
  });

  const rows = useMemo(() => {
    const raw = query.data?.rows ?? [];
    return raw.filter((r) => {
      if (podFilter !== "ALL" && r.pod_id !== podFilter) return false;
      if (onlyGaps && r.met_days === r.required_days) return false;
      return true;
    });
  }, [query.data, podFilter, onlyGaps]);

  const dates = query.data?.dates ?? [];
  const metrics = query.data?.metrics;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Brand & Process Coverage Analysis</h1>
          <p className="text-xs text-slate-500">
            {metrics ? (
              <>Whole month: {metrics.staffing_slot_coverage_percentage}% of staffing slots filled
                {" / "}{metrics.process_day_coverage_percentage}% of required process-days fully staffed
                {" / "}{metrics.missing_slots} missing slots</>
            ) : "Daily staffing against operating calendars and date overrides."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="hidden items-center gap-2 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600 sm:flex">
            <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-emerald-200" /> Covered</span>
            <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-amber-400" /> Understaffed</span>
            <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-rose-600" /> Gap</span>
            <span className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm bg-slate-200" /> Closed</span>
          </div>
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
          <label className="flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs">
            <input type="checkbox" checked={onlyGaps} onChange={(e) => setOnlyGaps(e.target.checked)} />
            Show gaps only
          </label>
        </div>
      </div>

      <Card className="overflow-hidden">
        {rosterLoadFailed ? (
          <p role="alert" className="p-8 text-sm text-rose-700">Unable to load roster. Refresh to retry.</p>
        ) : !selectedRosterId && !isLoadingRoster ? (
          <p className="p-8 text-center text-sm text-slate-500">No roster generated for {month} yet.</p>
        ) : query.isError ? (
          <div role="alert" className="p-6 text-sm text-rose-700">
            Coverage could not be loaded. <button className="underline" onClick={() => query.refetch()}>Retry</button>
          </div>
        ) : query.isLoading || isLoadingRoster ? (
          <div className="p-8 text-center text-sm text-slate-500">Computing coverage heatmap...</div>
        ) : rows.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">No matching brand-process rows.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-100">
                  <th className="sticky left-0 z-10 min-w-[220px] border-r border-slate-200 bg-slate-100 px-3 py-2 text-left font-semibold">
                    Brand / Process
                  </th>
                  <th className="min-w-[80px] border-r border-slate-200 px-2 py-2 text-center font-semibold">Met Days</th>
                  {dates.map((d) => {
                    const dow = new Date(`${d}T00:00:00`).getDay();
                    const isWeekend = dow === 0 || dow === 6;
                    return (
                      <th
                        key={d}
                        className={cn(
                          "min-w-[38px] border-r border-slate-200 px-1 py-1.5 text-center font-medium",
                          isWeekend && "bg-slate-200/70 text-slate-700"
                        )}
                      >
                        <div>{d.slice(8)}</div>
                        <div className="text-[10px] font-normal text-slate-500">{WEEKDAY_INITIAL[dow]}</div>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={`${row.brand_id}-${row.process_id}`} className="border-b border-slate-100 hover:bg-slate-50">
                    <td className="sticky left-0 z-10 border-r border-slate-200 bg-white px-3 py-2">
                      <div className="flex items-center justify-between gap-1">
                        <span className="font-semibold text-slate-800">{row.brand_name}</span>
                        <Badge tone="neutral">{row.process_code}</Badge>
                      </div>
                      <div className="text-[10px] text-slate-500">
                        {row.is_single_resource ? "Single-Resource" : "Multi-Resource"} • {row.calendar_type}
                      </div>
                    </td>
                    <td className="border-r border-slate-200 px-2 py-2 text-center font-semibold">
                      <span className={row.met_days < row.required_days ? "text-rose-600" : "text-emerald-700"}>
                        {row.met_days}/{row.required_days}
                      </span>
                    </td>
                    {row.daily.map((cell) => (
                      <td key={cell.date} className="border-r border-slate-100 p-1 text-center">
                        {cell.status === "GAP" || cell.status === "UNDERSTAFFED" ? (
                          <Link
                            to={`/conflicts?date=${encodeURIComponent(cell.date)}&brandId=${row.brand_id}&processId=${row.process_id}`}
                            title={`${row.brand_name} ${row.process_code} on ${cell.date}: ${cell.actual}/${cell.required} — click to resolve`}
                            className={cn(
                              "inline-block w-8 rounded py-0.5 text-[10px] font-semibold transition-transform hover:scale-105",
                              cell.status === "GAP" ? "bg-rose-600 text-white" : "bg-amber-400 text-amber-950"
                            )}
                          >
                            {cell.actual}/{cell.required}
                          </Link>
                        ) : (
                          <span
                            className={cn(
                              "inline-block w-8 rounded py-0.5 text-[10px] font-medium",
                              cell.status === "COVERED" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-400"
                            )}
                          >
                            {cell.status === "CLOSED" ? "—" : `${cell.actual}/${cell.required}`}
                          </span>
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
};
