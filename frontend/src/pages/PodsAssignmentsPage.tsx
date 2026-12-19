import { useQuery } from "@tanstack/react-query";
import React, { useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { ActionForm, Badge, Button, Card, Modal } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api, getActiveWorkspaceId } from "@/services/api";

export const PodsAssignmentsPage: React.FC = () => {
  const shared = getActiveWorkspaceId() === "default";
  const { pods, employees, brands, processes, allocations, refreshAll } = useRosterContext();
  const rules = useQuery({ queryKey: ["weekly-rules"], queryFn: api.listWeeklyRules });
  const [message, setMessage] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [priority, setPriority] = useState(1);
  const [empId, setEmpId] = useState<number>(employees[0]?.id ?? 1);
  const [brandId, setBrandId] = useState<number>(brands[0]?.id ?? 1);
  const [procId, setProcId] = useState<number>(processes[0]?.id ?? 1);
  const [role, setRole] = useState<"PRIMARY" | "SHARED" | "BACKUP">("PRIMARY");
  const [brandFilter, setBrandFilter] = useState<number | "ALL">("ALL");

  const empMap = useMemo(() => new Map(employees.map((e) => [e.id, e])), [employees]);
  const brandMap = useMemo(() => new Map(brands.map((b) => [b.id, b])), [brands]);
  const procMap = useMemo(() => new Map(processes.map((p) => [p.id, p])), [processes]);

  const filteredAllocs = useMemo(() => {
    return allocations.filter((a) => brandFilter === "ALL" || a.brand_id === brandFilter);
  }, [allocations, brandFilter]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (editingId !== null) {
      await api.updateAllocation(editingId, {allocation_role: role, priority_rank: priority});
    } else {
      await api.createAllocation({
        employee_id: empId,
        brand_id: brandId,
        process_id: procId,
        allocation_role: role,
        priority_rank: priority,
      });
    }
    setModalOpen(false);
    await refreshAll();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Operational Pods & Resource Allocations</h1>
          <p className="text-xs text-slate-500">
            View pod leadership structures and edit primary, shared, or backup brand-process assignments dynamically.
          </p>
        </div>
        <Button size="sm" disabled={!shared} onClick={() => {setEditingId(null); setRole("PRIMARY"); setPriority(1); setModalOpen(true);}}>
          <Plus className="h-3.5 w-3.5" /> Assign Resource
        </Button>
      </div>

      {/* Pods Summary */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        {pods.map((pod) => {
          const lead = employees.find((e) => e.id === pod.lead_employee_id);
          const podEmps = employees.filter((e) => e.pod_id === pod.id);
          const podBrands = brands.filter((b) => b.pod_id === pod.id);
          return (
            <Card key={pod.id} className="p-4">
              <div className="text-xs font-semibold text-indigo-600">{pod.code}</div>
              <div className="mt-0.5 text-sm font-semibold text-slate-900">{pod.name}</div>
              <div className="mt-2 text-xs text-slate-600">
                {shared ? (
                  <label>Lead
                    <select className="ml-2 max-w-full rounded border bg-white p-1" value={pod.lead_employee_id ?? ""}
                      onChange={async e => {
                        await api.updatePod(pod.id, {lead_employee_id: Number(e.target.value) || null});
                        await refreshAll();
                      }}>
                      <option value="">Unassigned</option>
                      {podEmps.map(emp => <option key={emp.id} value={emp.id}>{emp.name}</option>)}
                    </select>
                  </label>
                ) : <>Lead: <strong>{lead?.name ?? "Unassigned"}</strong></>}
              </div>
              <div className="mt-2 flex gap-2 text-[11px] text-slate-500">
                <Badge tone="neutral">{podEmps.length} Employees</Badge>
                <Badge tone="info">{podBrands.length} Brands</Badge>
              </div>
            </Card>
          );
        })}
      </div>

      <Card className="p-4">
        <h2 className="mb-3 font-semibold">Weekly scheduling rules</h2>
        {rules.data?.map(rule => (
          <form key={JSON.stringify(rule)} className="mb-3 flex flex-wrap items-end gap-3 text-xs"
            onSubmit={async event => {
              event.preventDefault();
              const values = new FormData(event.currentTarget);
              try {
                await api.updateWeeklyRule(rule.id, {
                  min_offs_per_week: Number(values.get("rest")),
                  max_working_days_per_week: Number(values.get("work")),
                  max_consecutive_working_days: Number(values.get("streak")),
                  enforce_fixed_off: values.has("fixed"),
                });
                await refreshAll();
                setMessage("Rules saved and drafts revalidated.");
              } catch (error) {
                setMessage(error instanceof Error ? error.message : "Unable to save rules");
              }
            }}>
            <span className="w-48 font-medium">{rule.name}</span>
            <fieldset disabled={!shared} className="flex flex-wrap items-end gap-3 [&_input[type=number]]:block [&_input[type=number]]:w-20 [&_input]:rounded [&_input]:border [&_input]:p-1">
              <label>Min days off<input type="number" required name="rest" min={0} max={3} defaultValue={rule.min_offs_per_week} /></label>
              <label>Max days per week<input type="number" required name="work" min={1} max={7} defaultValue={rule.max_working_days_per_week} /></label>
              <label>Max consecutive days<input type="number" required name="streak" min={1} max={14} defaultValue={rule.max_consecutive_working_days} /></label>
              <label><input type="checkbox" name="fixed" defaultChecked={rule.enforce_fixed_off} /> Enforce fixed off</label>
              {shared && <Button size="sm" type="submit">Save</Button>}
            </fieldset>
          </form>
        ))}
        {message && <p role="status" className="text-sm">{message}</p>}
      </Card>

      {/* Allocations Table */}
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5">
          <span className="text-xs font-semibold text-slate-700">
            Authorized Brand-Process Allocations ({filteredAllocs.length})
          </span>
          <select
            value={brandFilter}
            onChange={(e) => setBrandFilter(e.target.value === "ALL" ? "ALL" : Number(e.target.value))}
            className="h-7 rounded border border-slate-300 bg-white px-2 text-xs"
          >
            <option value="ALL">All Brands</option>
            {brands.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
        <div className="max-h-[480px] overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 border-b border-slate-200 bg-slate-100 text-slate-600">
              <tr>
                <th className="px-4 py-2 font-semibold">Employee</th>
                <th className="px-4 py-2 font-semibold">Brand</th>
                <th className="px-4 py-2 font-semibold">Process</th>
                <th className="px-4 py-2 font-semibold">Role</th>
                <th className="px-4 py-2 text-right font-semibold">Remove</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredAllocs.map((al) => {
                const emp = empMap.get(al.employee_id);
                const brand = brandMap.get(al.brand_id);
                const proc = procMap.get(al.process_id);
                return (
                  <tr key={al.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2 font-medium text-slate-800">
                      {emp?.name} <span className="text-slate-400">({emp?.employee_code})</span>
                    </td>
                    <td className="px-4 py-2 text-slate-700">{brand?.name}</td>
                    <td className="px-4 py-2">
                      <Badge tone="neutral">{proc?.code}</Badge>
                    </td>
                    <td className="px-4 py-2">
                      <Badge tone={al.allocation_role === "BACKUP" ? "warning" : al.allocation_role === "SHARED" ? "info" : "success"}>
                        {al.allocation_role}
                      </Badge>
                    </td>
                    <td className="px-4 py-2 text-right">
                      {shared && <Button size="sm" variant="ghost" onClick={() => {
                        setEditingId(al.id);
                        setPriority(al.priority_rank);
                        setEmpId(al.employee_id);
                        setBrandId(al.brand_id);
                        setProcId(al.process_id);
                        setRole(al.allocation_role);
                        setModalOpen(true);
                      }}>Edit</Button>}
                      <Button
                        size="sm"
                        disabled={!shared}
                        variant="ghost"
                        onClick={async () => {
                          await api.deactivateAllocation(al.id);
                          await refreshAll();
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title={editingId ? "Edit assignment" : "Assign Employee to Brand & Process"}>
        <ActionForm onSubmit={handleCreate} className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600">Employee</label>
            <select disabled={editingId !== null} value={empId} onChange={(e) => setEmpId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              {employees.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.employee_code} — {e.name} ({e.employee_type})
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Brand</label>
              <select disabled={editingId !== null} value={brandId} onChange={(e) => setBrandId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Process</label>
              <select disabled={editingId !== null} value={procId} onChange={(e) => setProcId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>{p.code} — {p.name}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="font-semibold text-slate-600">Allocation Role</label>
            <select value={role} onChange={(e) => {setRole(e.target.value as typeof role); if (!editingId) setPriority(e.target.value === "BACKUP" ? 2 : 1);}} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              <option value="PRIMARY">PRIMARY</option>
              <option value="SHARED">SHARED</option>
              <option value="BACKUP">BACKUP</option>
            </select>
          </div>
          <label className="block">Priority rank
            <input className="ml-3 rounded border p-1" type="number" required min={1} max={10} value={priority} onChange={e => setPriority(Number(e.target.value))} />
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit">Save Assignment</Button>
          </div>
        </ActionForm>
      </Modal>
    </div>
  );
};
