import React, { useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { ActionForm, Badge, Button, Card, Modal } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api } from "@/services/api";

export const LeaveHolidayPage: React.FC = () => {
  const { absences, holidays, employees, month, refreshAll } = useRosterContext();
  const [leaveModal, setLeaveModal] = useState(false);
  const [holModal, setHolModal] = useState(false);

  const [empId, setEmpId] = useState<number>(employees[0]?.id ?? 1);
  const [startDate, setStartDate] = useState(`${month}-10`);
  const [endDate, setEndDate] = useState(`${month}-10`);
  const [abType, setAbType] = useState("PLANNED_LEAVE");
  const [reason, setReason] = useState("");

  const [holDate, setHolDate] = useState(`${month}-15`);
  const [holName, setHolName] = useState("");

  const empMap = useMemo(() => new Map(employees.map((e) => [e.id, e])), [employees]);

  const handleCreateAbsence = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createAbsence({
      employee_id: empId,
      start_date: startDate,
      end_date: endDate,
      absence_type: abType,
      status: "APPROVED",
      reason: reason || undefined,
    });
    setReason("");
    setLeaveModal(false);
    await refreshAll();
  };

  const handleCreateHoliday = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.createHoliday({ holiday_date: holDate, name: holName, region: "NATIONAL" });
    setHolName("");
    setHolModal(false);
    await refreshAll();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Leave, Comp-Off & Public Holiday Management</h1>
          <p className="text-xs text-slate-500">
            Approving or cancelling leaves automatically revalidates active draft rosters and flags coverage gaps.
          </p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => setHolModal(true)}>
            <Plus className="h-3.5 w-3.5" /> Add Holiday
          </Button>
          <Button size="sm" onClick={() => setLeaveModal(true)}>
            <Plus className="h-3.5 w-3.5" /> Log Leave / Comp-Off
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2 overflow-hidden">
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700">
            Employee Leaves, Comp-Offs & Unavailability ({absences.length})
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-100 text-slate-600">
                <tr>
                  <th className="px-4 py-2 font-semibold">Employee</th>
                  <th className="px-4 py-2 font-semibold">Dates</th>
                  <th className="px-4 py-2 font-semibold">Type</th>
                  <th className="px-4 py-2 font-semibold">Status</th>
                  <th className="px-4 py-2 text-right font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {absences.map((ab) => (
                  <tr key={ab.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-slate-800">{empMap.get(ab.employee_id)?.name ?? ab.employee_id}</div>
                      {ab.reason && <div className="text-[11px] text-slate-500">{ab.reason}</div>}
                    </td>
                    <td className="px-4 py-2.5 text-slate-700">
                      {ab.start_date === ab.end_date ? ab.start_date : `${ab.start_date} → ${ab.end_date}`}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge tone="neutral">{ab.absence_type.replace(/_/g, " ")}</Badge>
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge tone={ab.status === "APPROVED" ? "success" : ab.status === "CANCELLED" ? "neutral" : "warning"}>
                        {ab.status}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      {ab.status !== "CANCELLED" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            await api.updateAbsence(ab.id, { status: "CANCELLED" });
                            await refreshAll();
                          }}
                        >
                          Cancel
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await api.updateAbsence(ab.id, { status: "APPROVED" });
                            await refreshAll();
                          }}
                        >
                          Re-Approve
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-800">Public Holidays ({holidays.length})</h2>
          <p className="text-xs text-slate-500">Applies to ALL_EXCEPT_HOLIDAYS & MON_SAT_EXCEPT_HOLIDAYS calendars.</p>
          <div className="mt-3 space-y-2">
            {holidays.map((h) => (
              <div key={h.id} className="flex items-center justify-between rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
                <div>
                  <div className="font-semibold text-slate-800">{h.name}</div>
                  <div className="text-[11px] text-slate-500">
                    {h.holiday_date} • {h.region}
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={async () => {
                    await api.deleteHoliday(h.id);
                    await refreshAll();
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                </Button>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Modal open={leaveModal} onClose={() => setLeaveModal(false)} title="Log Employee Leave / Comp-Off">
        <ActionForm onSubmit={handleCreateAbsence} className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600">Employee</label>
            <select value={empId} onChange={(e) => setEmpId(Number(e.target.value))} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              {employees.map((e) => (
                <option key={e.id} value={e.id}>{e.employee_code} — {e.name}</option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Start Date</label>
              <input type="date" required value={startDate} onChange={(e) => setStartDate(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">End Date</label>
              <input type="date" required min={startDate} value={endDate} onChange={(e) => setEndDate(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2" />
            </div>
          </div>
          <div>
            <label className="font-semibold text-slate-600">Absence Type</label>
            <select value={abType} onChange={(e) => setAbType(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
              <option value="PLANNED_LEAVE">PLANNED_LEAVE</option>
              <option value="APPROVED_COMP_OFF">APPROVED_COMP_OFF</option>
              <option value="UNAVAILABLE">UNAVAILABLE</option>
            </select>
          </div>
          <div>
            <label className="font-semibold text-slate-600">Reason</label>
            <input value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setLeaveModal(false)}>Cancel</Button>
            <Button type="submit">Approve & Revalidate</Button>
          </div>
        </ActionForm>
      </Modal>

      <Modal open={holModal} onClose={() => setHolModal(false)} title="Add Public Holiday">
        <ActionForm onSubmit={handleCreateHoliday} className="space-y-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600">Date</label>
            <input type="date" required value={holDate} onChange={(e) => setHolDate(e.target.value)} className="mt-1 h-8 w-full rounded border border-slate-300 px-2" />
          </div>
          <div>
            <label className="font-semibold text-slate-600">Holiday Name</label>
            <input required value={holName} onChange={(e) => setHolName(e.target.value)} placeholder="Regional Holiday" className="mt-1 h-8 w-full rounded border border-slate-300 px-2" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setHolModal(false)}>Cancel</Button>
            <Button type="submit">Save Holiday</Button>
          </div>
        </ActionForm>
      </Modal>
    </div>
  );
};
