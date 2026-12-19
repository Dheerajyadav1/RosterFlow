import React, { useCallback, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  type SortingState,
  useReactTable,
} from "@tanstack/react-table";
import { ArrowUpDown, Plus, UserX } from "lucide-react";
import { Badge, Button, Card, Modal } from "@/components/ui/primitives";
import { useRosterContext } from "@/hooks/useRosterContext";
import { api, getActiveWorkspaceId } from "@/services/api";
import type { Employee } from "@/types/roster";

const employeeSchema = z.object({
  employee_code: z.string().min(2, "Required"),
  name: z.string().min(2, "Required"),
  email: z.string().email("Valid email required"),
  pod_id: z.coerce.number().int().positive(),
  role: z.enum(["AGENT", "POD_LEAD"]),
  employee_type: z.enum(["PRIMARY", "RELIEF"]),
  shift_type: z.enum(["DAY", "EVENING", "FLEX"]),
  max_brands_per_day: z.coerce.number().int().min(1).max(10),
  max_daily_workload_units: z.coerce.number().int().min(2).max(40),
  max_consecutive_days: z.coerce.number().int().min(1).max(14),
  weekly_off_count: z.coerce.number().int().min(0).max(3),
  preferred_off_day: z.string().optional(),
});

type EmployeeForm = z.infer<typeof employeeSchema>;

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const columnHelper = createColumnHelper<Employee>();

export const EmployeesPage: React.FC = () => {
  const shared = getActiveWorkspaceId() === "default";
  const { employees, pods, refreshAll } = useRosterContext();
  const [search, setSearch] = useState("");
  const [podFilter, setPodFilter] = useState<number | "ALL">("ALL");
  const [sorting, setSorting] = useState<SortingState>([]);
  const [editing, setEditing] = useState<Employee | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const podMap = useMemo(() => new Map(pods.map((p) => [p.id, p.name])), [pods]);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<EmployeeForm>({
    resolver: zodResolver(employeeSchema),
    defaultValues: {
      role: "AGENT",
      employee_type: "PRIMARY",
      shift_type: "DAY",
      max_brands_per_day: 2,
      max_daily_workload_units: 10,
      max_consecutive_days: 6,
      weekly_off_count: 1,
      preferred_off_day: "6",
    },
  });

  const filtered = useMemo(() => {
    return employees.filter((e) => {
      if (podFilter !== "ALL" && e.pod_id !== podFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return e.name.toLowerCase().includes(q) || e.employee_code.toLowerCase().includes(q);
      }
      return true;
    });
  }, [employees, podFilter, search]);

  const handleDeactivate = useCallback(
    async (id: number, name: string) => {
      if (!window.confirm(`Safely deactivate ${name}? Historical rosters will remain intact.`)) return;
      await api.deactivateEmployee(id);
      await refreshAll();
    },
    [refreshAll]
  );

  const columns = useMemo(
    () => [
      columnHelper.accessor("name", {
        header: "Code / Name",
        cell: (info) => {
          const emp = info.row.original;
          return (
            <div>
              <div className="font-semibold text-slate-800">{emp.name}</div>
              <div className="text-[11px] text-slate-500">
                {emp.employee_code} • {emp.email}
              </div>
            </div>
          );
        },
      }),
      columnHelper.accessor("pod_id", {
        header: "Pod",
        cell: (info) => <span className="text-slate-700">{podMap.get(info.getValue())}</span>,
      }),
      columnHelper.accessor("employee_type", {
        header: "Role / Type",
        cell: (info) => {
          const emp = info.row.original;
          return (
            <div className="flex gap-1">
              <Badge tone={emp.role === "POD_LEAD" ? "info" : "neutral"}>{emp.role}</Badge>
              <Badge tone={emp.employee_type === "RELIEF" ? "warning" : "neutral"}>{emp.employee_type}</Badge>
            </div>
          );
        },
      }),
      columnHelper.accessor("shift_type", {
        header: "Shift",
        cell: (info) => <span className="font-medium text-slate-700">{info.getValue()}</span>,
      }),
      columnHelper.accessor("max_daily_workload_units", {
        header: "Capacity",
        cell: (info) => {
          const emp = info.row.original;
          return (
            <span className="text-slate-600">
              {emp.max_daily_workload_units} units / {emp.max_brands_per_day} brands
            </span>
          );
        },
      }),
      columnHelper.display({
        id: "weekly_rules",
        header: "Weekly Off Rules",
        cell: (info) => {
          const emp = info.row.original;
          return (
            <span className="text-slate-600">
              {emp.effective_weekly_off_count}/wk • Max {emp.effective_max_consecutive_days}d
              {emp.weekly_off_count !== null && " (override)"}
              {emp.fixed_off_day !== null && ` • Fixed ${WEEKDAYS[emp.fixed_off_day]}`}
              {emp.preferred_off_days.length > 0 &&
                ` • Pref ${emp.preferred_off_days.map((d) => WEEKDAYS[d]).join(",")}`}
            </span>
          );
        },
      }),
      columnHelper.display({
        id: "actions",
        header: () => <div className="text-right">Actions</div>,
        cell: (info) => {
          const emp = info.row.original;
          return (
            <div className="text-right">
              {shared && <Button size="sm" variant="ghost" onClick={() => {
                setErrorMsg(null);
                setEditing(emp);
              }}>Edit</Button>}
              <Button size="sm" variant="ghost" disabled={!shared} onClick={() => handleDeactivate(emp.id, emp.name)}>
                <UserX className="h-3.5 w-3.5 text-rose-600" />
              </Button>
            </div>
          );
        },
      }),
    ],
    [podMap, handleDeactivate, shared]
  );

  const table = useReactTable({
    data: filtered,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const onSubmit = async (data: EmployeeForm) => {
    setErrorMsg(null);
    try {
      await api.createEmployee({
        employee_code: data.employee_code,
        name: data.name,
        email: data.email,
        pod_id: data.pod_id,
        role: data.role,
        employee_type: data.employee_type,
        shift_type: data.shift_type,
        max_brands_per_day: data.max_brands_per_day,
        max_daily_workload_units: data.max_daily_workload_units,
        max_consecutive_days: data.max_consecutive_days,
        weekly_off_count: data.weekly_off_count,
        preferred_off_days: data.preferred_off_day !== "" ? [Number(data.preferred_off_day)] : [],
      });
      reset();
      setModalOpen(false);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create employee");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Employees & Capacity Profiles</h1>
          <p className="text-xs text-slate-500">
            Manage operational pods, shifts, daily workload capacity, and weekly-off preferences without code changes.
          </p>
        </div>
        <Button size="sm" disabled={!shared} onClick={() => setModalOpen(true)}>
          <Plus className="h-3.5 w-3.5" /> Add Employee
        </Button>
      </div>

      <Card className="p-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name or code..."
            className="h-8 rounded-md border border-slate-300 px-3 text-xs"
          />
          <select
            value={podFilter}
            onChange={(e) => setPodFilter(e.target.value === "ALL" ? "ALL" : Number(e.target.value))}
            className="h-8 rounded-md border border-slate-300 bg-white px-2.5 text-xs"
          >
            <option value="ALL">All Pods ({employees.length})</option>
            {pods.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
      </Card>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-100 text-slate-600">
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id}>
                  {hg.headers.map((header) => (
                    <th
                      key={header.id}
                      onClick={header.column.getCanSort() ? header.column.getToggleSortingHandler() : undefined}
                      className={`px-4 py-2.5 font-semibold ${header.column.getCanSort() ? "cursor-pointer select-none" : ""}`}
                    >
                      <span className="inline-flex items-center gap-1">
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {header.column.getCanSort() && <ArrowUpDown className="h-3 w-3 text-slate-400" />}
                      </span>
                    </th>
                  ))}
                </tr>
              ))}
            </thead>
            <tbody className="divide-y divide-slate-100">
              {table.getRowModel().rows.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  {row.getVisibleCells().map((cell) => (
                    <td key={cell.id} className="px-4 py-2.5">
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {editing && (
        <Modal open onClose={() => setEditing(null)} title={`Capacity and weekly rules for ${editing.name}`}>
          <form className="space-y-4 text-sm" onSubmit={async event => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const optionalNumber = (field: string) => form.get(field) === "" ? null : Number(form.get(field));
            try {
              await api.updateEmployee(editing.id, {
                version_id: editing.version_id,
                max_daily_workload_units: Number(form.get("capacity")),
                max_brands_per_day: Number(form.get("brands")),
                weekly_off_count: optionalNumber("rest"),
                max_consecutive_days: optionalNumber("streak"),
                fixed_off_day: optionalNumber("fixed"),
                preferred_off_days: form.getAll("preferred").map(Number),
                shift_type: form.get("shift") as Employee["shift_type"],
              });
              setEditing(null);
              await refreshAll();
            } catch (error) {
              setErrorMsg(error instanceof Error ? error.message : "Unable to save employee");
            }
          }}>
            <p className="text-xs text-slate-500">Leave weekly days off or the consecutive limit blank to inherit the pod or company policy.</p>
            <div className="grid grid-cols-2 gap-3 [&_input]:w-full [&_input]:rounded [&_input]:border [&_input]:p-2 [&_select]:w-full [&_select]:rounded [&_select]:border [&_select]:p-2">
              <label>Daily units<input required name="capacity" type="number" min={1} max={40} defaultValue={editing.max_daily_workload_units} /></label>
              <label>Brands per day<input required name="brands" type="number" min={1} max={10} defaultValue={editing.max_brands_per_day} /></label>
              <label>Weekly days off<input name="rest" type="number" min={0} max={3} defaultValue={editing.weekly_off_count ?? ""} placeholder="Inherit" /></label>
              <label>Consecutive limit<input name="streak" type="number" min={1} max={14} defaultValue={editing.max_consecutive_days ?? ""} placeholder="Inherit" /></label>
              <label>Shift<select name="shift" defaultValue={editing.shift_type}>{["DAY","EVENING","FLEX"].map(s => <option key={s}>{s}</option>)}</select></label>
              <label>Fixed day off<select name="fixed" defaultValue={editing.fixed_off_day ?? ""}><option value="">None</option>
                {WEEKDAYS.map((day, i) => <option key={day} value={i}>{day}</option>)}</select></label>
            </div>
            <fieldset className="flex flex-wrap gap-3"><legend>Preferred days off</legend>
              {WEEKDAYS.map((day, i) => <label key={day}><input type="checkbox" name="preferred" value={i} defaultChecked={editing.preferred_off_days.includes(i)} /> {day}</label>)}
            </fieldset>
            {errorMsg && <p role="alert" className="text-rose-700">{errorMsg}</p>}
            <Button type="submit">Save changes</Button>
          </form>
        </Modal>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Add Operational Employee">
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-3 text-xs">
          {errorMsg && <div className="rounded border border-rose-200 bg-rose-50 p-2 text-rose-700">{errorMsg}</div>}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-slate-600">Employee Code</label>
              <input {...register("employee_code")} placeholder="EMP-035" className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
              {errors.employee_code && <p className="text-rose-600">{errors.employee_code.message}</p>}
            </div>
            <div>
              <label className="font-semibold text-slate-600">Full Name</label>
              <input {...register("name")} placeholder="Riya Sen" className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
              {errors.name && <p className="text-rose-600">{errors.name.message}</p>}
            </div>
            <div>
              <label className="font-semibold text-slate-600">Email</label>
              <input {...register("email")} placeholder="riya.sen@datastraw-ops.demo" className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
              {errors.email && <p className="text-rose-600">{errors.email.message}</p>}
            </div>
            <div>
              <label className="font-semibold text-slate-600">Pod</label>
              <select {...register("pod_id")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                {pods.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Role</label>
              <select {...register("role")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="AGENT">AGENT</option>
                <option value="POD_LEAD">POD_LEAD</option>
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Resource Type</label>
              <select {...register("employee_type")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="PRIMARY">PRIMARY</option>
                <option value="RELIEF">RELIEF</option>
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Shift</label>
              <select {...register("shift_type")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="DAY">DAY</option>
                <option value="EVENING">EVENING</option>
                <option value="FLEX">FLEX</option>
              </select>
            </div>
            <div>
              <label className="font-semibold text-slate-600">Preferred Off Day</label>
              <select {...register("preferred_off_day")} className="mt-1 h-8 w-full rounded border border-slate-300 bg-white px-2">
                <option value="">None</option>
                {WEEKDAYS.map((w, idx) => (
                  <option key={w} value={String(idx)}>
                    {w}
                  </option>
                ))}
              </select>
            </div>
            <label>Days off per week<input type="number" min={0} max={3} {...register("weekly_off_count")} className="mt-1 h-8 w-full rounded border px-2" /></label>
            <label>Max consecutive days<input type="number" min={1} max={14} {...register("max_consecutive_days")} className="mt-1 h-8 w-full rounded border px-2" /></label>
            <div>
              <label className="font-semibold text-slate-600">Max Daily Workload Units</label>
              <input type="number" {...register("max_daily_workload_units")} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
            <div>
              <label className="font-semibold text-slate-600">Max Brands/Day</label>
              <input type="number" {...register("max_brands_per_day")} className="mt-1 h-8 w-full rounded border border-slate-300 px-2.5" />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              Create Employee
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
};
