import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { ActionForm, Badge, Button, Card, Modal } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api, getActiveWorkspaceId } from "@/services/api";

export const BrandsProcessesPage: React.FC = () => {
  const shared = getActiveWorkspaceId() === "default";
  const { brands, processes, configs, pods, refreshAll } = useRosterContext();
  const [processModal, setProcessModal] = useState(false);
  const [message, setMessage] = useState("");
  const [brandModal, setBrandModal] = useState(false);
  const [ruleModal, setRuleModal] = useState(false);
  const [overrideModal, setOverrideModal] = useState(false);

  const [bCode, setBCode] = useState("");
  const [bName, setBName] = useState("");
  const [bPod, setBPod] = useState<number>(pods[0]?.id ?? 1);
  const [bSingle, setBSingle] = useState(true);

  const [rBrand, setRBrand] = useState<number>(brands[0]?.id ?? 1);
  const [rProc, setRProc] = useState<number>(processes[0]?.id ?? 1);
  const [rCal, setRCal] = useState("365_DAYS");
  const [weekdays, setWeekdays] = useState([0, 1, 2, 3, 4]);
  const [rMinCov, setRMinCov] = useState(1);
  const [rShift, setRShift] = useState("DAY");

  const [ovCfg, setOvCfg] = useState<number>(configs[0]?.id ?? 1);
  const [ovDate, setOvDate] = useState("2027-01-20");
  const [ovMin, setOvMin] = useState(2);
  const [ovReason, setOvReason] = useState("");

  const overridesQuery = useQuery({ queryKey: ["overrides"], queryFn: api.listOverrides });

  const podMap = useMemo(() => new Map(pods.map((p) => [p.id, p.name])), [pods]);
  const brandMap = useMemo(() => new Map(brands.map((b) => [b.id, b])), [brands]);
  const procMap = useMemo(() => new Map(processes.map((p) => [p.id, p])), [processes]);

  const handleCreateBrand = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createBrand({ code: bCode, name: bName, pod_id: bPod, is_single_resource: bSingle });
    setBCode("");
    setBName("");
    setBrandModal(false);
    await refreshAll();
  };

  const loadRule = (brand: number, process: number) => {
    const current = configs.find(c => c.brand_id === brand && c.process_id === process);
    setRBrand(brand);
    setRProc(process);
    setRCal(current?.calendar_type ?? "365_DAYS");
    setRMinCov(current?.min_coverage_default ?? 1);
    setRShift(current?.required_shift_type ?? "DAY");
    setWeekdays(current?.active_weekdays ?? [0, 1, 2, 3, 4]);
  };

  const handleSaveRule = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.upsertConfig({
      brand_id: rBrand,
      process_id: rProc,
      calendar_type: rCal as "365_DAYS",
      active_weekdays: rCal === "CUSTOM_DAYS" ? weekdays : rCal === "MON_SAT_EXCEPT_HOLIDAYS" ? [0, 1, 2, 3, 4, 5] : [0, 1, 2, 3, 4, 5, 6],
      min_coverage_default: rMinCov,
      required_shift_type: rShift as "DAY",
      workload_units: configs.find(c => c.brand_id === rBrand && c.process_id === rProc)?.workload_units
        ?? procMap.get(rProc)?.default_workload_units ?? 2,
    });
    setRuleModal(false);
    await refreshAll();
  };

  const handleSaveOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createOverride({
      brand_process_config_id: ovCfg,
      override_date: ovDate,
      min_coverage: ovMin,
      reason: ovReason || undefined,
    });
    setOvReason("");
    setOverrideModal(false);
    await overridesQuery.refetch();
    await refreshAll();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Brands, Operating Calendars & Coverage Rules</h1>
          <p className="text-xs text-slate-500">
            Configure brand-process operating calendars, minimum daily staffing, and date-specific flash-sale overrides.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {shared && <Button size="sm" variant="outline" onClick={() => {setMessage(""); setProcessModal(true);}}>Add Process</Button>}
          <Button size="sm" variant="outline" onClick={() => setOverrideModal(true)}>
            <Plus className="h-3.5 w-3.5" /> Date Override
          </Button>
          <Button size="sm" variant="outline" disabled={!shared} onClick={() => {loadRule(rBrand, rProc); setRuleModal(true);}}>
            <Plus className="h-3.5 w-3.5" /> Process Rule
          </Button>
          <Button size="sm" disabled={!shared} onClick={() => setBrandModal(true)}>
            <Plus className="h-3.5 w-3.5" /> Add Brand
          </Button>
        </div>
      </div>

      {/* Brands & Process Rules Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-100 text-slate-600">
              <tr>
                <th className="px-4 py-2.5 font-semibold">Brand</th>
                <th className="px-4 py-2.5 font-semibold">Pod / Model</th>
                <th className="px-4 py-2.5 font-semibold">Configured Processes & Operating Calendars</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {brands.map((brand) => {
                const bConfigs = configs.filter((c) => c.brand_id === brand.id);
                return (
                  <tr key={brand.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 align-top">
                      <div className="font-semibold text-slate-900">{brand.name}</div>
                      <div className="text-[11px] text-slate-500">
                        {brand.code} • {brand.tier}
                      </div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="text-slate-700">{podMap.get(brand.pod_id)}</div>
                      <Badge tone={brand.is_single_resource ? "warning" : "info"} className="mt-1">
                        {brand.is_single_resource ? "Single-Resource" : "Multi-Resource"}
                      </Badge>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-2">
                        {bConfigs.map((cfg) => (
                          <div
                            key={cfg.id}
                            className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-[11px]"
                          >
                            <span className="font-semibold text-slate-800">{procMap.get(cfg.process_id)?.code}</span>
                            <span className="mx-1 text-slate-400">•</span>
                            <span className="text-slate-600">{cfg.calendar_type}</span>
                            <span className="mx-1 text-slate-400">•</span>
                            <span className="font-medium text-indigo-700">Min {cfg.min_coverage_default}</span>
                          </div>
                        ))}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Date-Specific Overrides */}
      <Card className="p-4">
        <h2 className="text-sm font-semibold text-slate-800">Date-Specific Staffing Overrides</h2>
        <div className="mt-3 space-y-2 text-xs">
          {(overridesQuery.data ?? []).map((ov) => {
            const cfg = configs.find((c) => c.id === ov.brand_process_config_id);
            const brand = cfg ? brandMap.get(cfg.brand_id) : undefined;
            const proc = cfg ? procMap.get(cfg.process_id) : undefined;
            return (
              <div key={ov.id} className="flex items-center justify-between rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
                <div>
                  <span className="font-semibold text-slate-800">{ov.override_date}</span> —{" "}
                  <span>
                    {brand?.name} ({proc?.code})
                  </span>{" "}
                  → Min staffing: <Badge tone="info">{ov.min_coverage}</Badge>
                  {ov.reason && <span className="ml-2 text-slate-500">({ov.reason})</span>}
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={async () => {
                    await api.deleteOverride(ov.id);
                    await overridesQuery.refetch();
                    await refreshAll();
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                </Button>
              </div>
            );
          })}
        </div>
      </Card>

      <Modal open={processModal} title="Add process" onClose={() => setProcessModal(false)}>
        <form className="grid gap-3 text-sm [&_input]:block [&_input]:w-full [&_input]:rounded [&_input]:border [&_input]:p-2"
          onSubmit={async event => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            try {
              const process = await api.createProcess({
                code: String(values.get("code")).trim().toUpperCase(),
                name: String(values.get("name")).trim(),
                default_workload_units: Number(values.get("units")),
              });
              await refreshAll();
              setProcessModal(false);
              loadRule(rBrand, process.id);
              setRuleModal(true);
            } catch (error) {
              setMessage(error instanceof Error ? error.message : "Unable to create process");
            }
          }}>
          <label>Code<input name="code" required minLength={2} maxLength={32} /></label>
          <label>Process name<input name="name" required minLength={2} maxLength={120} /></label>
          <label>Workload units<input name="units" required type="number" min={1} max={20} defaultValue={2} /></label>
          {message && <p role="alert" className="text-rose-700">{message}</p>}
          <Button type="submit">Create and configure</Button>
        </form>
      </Modal>

      <Modal open={brandModal} onClose={() => setBrandModal(false)} title="Add D2C Brand">
        <ActionForm onSubmit={handleCreateBrand} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Code</label>
              <input required value={bCode} onChange={(e) => setBCode(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">Brand Name</label>
              <input required value={bName} onChange={(e) => setBName(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">Pod</label>
              <select value={bPod} onChange={(e) => setBPod(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {pods.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-end pb-1">
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" checked={bSingle} onChange={(e) => setBSingle(e.target.checked)} />
                Single-Resource Brand
              </label>
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setBrandModal(false)}>Cancel</Button>
            <Button type="submit">Create Brand</Button>
          </div>
        </ActionForm>
      </Modal>

      <Modal open={ruleModal} onClose={() => setRuleModal(false)} title="Configure Brand-Process Calendar Rule">
        <ActionForm onSubmit={handleSaveRule} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Brand</label>
              <select value={rBrand} onChange={(e) => loadRule(Number(e.target.value), rProc)} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Process</label>
              <select value={rProc} onChange={(e) => loadRule(rBrand, Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>{p.code} — {p.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Operating Calendar</label>
              <select value={rCal} onChange={(e) => setRCal(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="CUSTOM_DAYS">Custom weekdays except holidays</option>
                <option value="365_DAYS">365_DAYS (Incl. Sun & Holidays)</option>
                <option value="ALL_EXCEPT_HOLIDAYS">ALL_EXCEPT_HOLIDAYS</option>
                <option value="MON_SAT_EXCEPT_HOLIDAYS">MON_SAT_EXCEPT_HOLIDAYS</option>
              </select>
            </div>
            <div>
              {rCal === "CUSTOM_DAYS" && <div className="mb-3 flex flex-wrap gap-2">
                {["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((day, i) =>
                  <label key={day}><input type="checkbox" checked={weekdays.includes(i)}
                    onChange={e => setWeekdays(e.target.checked ? [...weekdays, i] : weekdays.filter(d => d !== i))} /> {day}</label>)}
              </div>}
              <label className="font-semibold text-slate-600">Min Daily Staffing</label>
              <input type="number" min={0} max={20} value={rMinCov} onChange={(e) => setRMinCov(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">Required Shift</label>
              <select value={rShift} onChange={(e) => setRShift(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="DAY">DAY</option>
                <option value="EVENING">EVENING</option>
                <option value="FLEX">FLEX</option>
              </select>
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setRuleModal(false)}>Cancel</Button>
            <Button type="submit" disabled={rCal === "CUSTOM_DAYS" && !weekdays.length}>Save Rule</Button>
          </div>
        </ActionForm>
      </Modal>

      <Modal open={overrideModal} onClose={() => setOverrideModal(false)} title="Add Date-Specific Coverage Override">
        <ActionForm onSubmit={handleSaveOverride} className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600">Brand & Process</label>
            <select value={ovCfg} onChange={(e) => setOvCfg(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              {configs.map((c) => (
                <option key={c.id} value={c.id}>
                  {brandMap.get(c.brand_id)?.name} — {procMap.get(c.process_id)?.code}
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Date</label>
              <input type="date" required value={ovDate} onChange={(e) => setOvDate(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">Min Coverage</label>
              <input type="number" min={0} max={20} value={ovMin} onChange={(e) => setOvMin(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
          </div>
          <div>
            <label className="font-semibold text-slate-600">Reason</label>
            <input value={ovReason} onChange={(e) => setOvReason(e.target.value)} placeholder="Flash sale / holiday campaign" className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setOverrideModal(false)}>Cancel</Button>
            <Button type="submit">Save Override</Button>
          </div>
        </ActionForm>
      </Modal>
    </div>
  );
};
