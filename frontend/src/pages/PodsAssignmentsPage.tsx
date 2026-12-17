import React, { useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Badge, Button, Card, Modal } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";

export const PodsAssignmentsPage: React.FC = () => {
  const { pods, employees, brands, processes, allocations, refreshAll } = useRosterContext();
  const [modalOpen, setModalOpen] = useState(false);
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
    await api.createAllocation({
      employee_id: empId,
      brand_id: brandId,
      process_id: procId,
      allocation_role: role,
      priority_rank: role === "BACKUP" ? 2 : 1,
    });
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
        <Button size="sm" onClick={() => setModalOpen(true)}>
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
                Lead: <strong>{lead?.name ?? "Unassigned"}</strong>
              </div>
              <div className="mt-2 flex gap-2 text-[11px] text-slate-500">
                <Badge tone="neutral">{podEmps.length} Employees</Badge>
                <Badge tone="info">{podBrands.length} Brands</Badge>
              </div>
            </Card>
          );
        })}
      </div>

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
                      <Button
                        size="sm"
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

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Assign Employee to Brand & Process">
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600">Employee</label>
            <select value={empId} onChange={(e) => setEmpId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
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
              <select value={brandId} onChange={(e) => setBrandId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Process</label>
              <select value={procId} onChange={(e) => setProcId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {processes.map((p) => (
                  <option key={p.id} value={p.id}>{p.code} — {p.name}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className="font-semibold text-slate-600">Allocation Role</label>
            <select value={role} onChange={(e) => setRole(e.target.value as "PRIMARY")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              <option value="PRIMARY">PRIMARY</option>
              <option value="SHARED">SHARED</option>
              <option value="BACKUP">BACKUP</option>
            </select>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit">Save Assignment</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
