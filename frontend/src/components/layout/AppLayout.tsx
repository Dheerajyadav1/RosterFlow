import React, { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  AlertTriangle,
  BarChart3,
  Briefcase,
  CalendarDays,
  CalendarOff,
  History,
  LayoutDashboard,
  Menu,
  Network,
  Users,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/primitives";
import { cn } from "@/utils/cn";
import { useRosterContext } from "@/hooks/useRosterContext";
import { getActiveWorkspaceId, setActiveWorkspaceId } from "@/services/api";

const API_DOCS_URL = `${(import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/+$/, "")}/docs`;

const navItems = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/planner", label: "Roster Planner", icon: CalendarDays },
  { to: "/coverage", label: "Coverage Analysis", icon: BarChart3 },
  { to: "/conflicts", label: "Conflict Resolution", icon: AlertTriangle },
  { to: "/employees", label: "Employees", icon: Users },
  { to: "/brands", label: "Brands & Processes", icon: Briefcase },
  { to: "/pods", label: "Pods & Assignments", icon: Network },
  { to: "/leaves", label: "Leave & Holidays", icon: CalendarOff },
  { to: "/history", label: "Roster History", icon: History },
];

export const AppLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { pathname } = useLocation();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const { activeRoster, month, setMonth } = useRosterContext();
  const workspaceId = getActiveWorkspaceId();

  useEffect(() => {
    const syncWorkspace = (event: StorageEvent) => {
      if (event.key === "rosterflow_workspace_id" && event.newValue !== workspaceId) {
        window.location.reload();
      }
    };
    window.addEventListener("storage", syncWorkspace);
    return () => window.removeEventListener("storage", syncWorkspace);
  }, [workspaceId]);

  const handleWorkspaceChange = (nextWs: string) => {
    setActiveWorkspaceId(nextWs);
    // Discard cached queries, selected IDs and any forms from the old workspace.
    window.location.reload();
  };

  const errorCount = activeRoster?.summary_metrics?.error_count ?? 0;
  const statusTone =
    activeRoster?.status === "PUBLISHED"
      ? "success"
      : activeRoster?.status === "VALIDATED"
        ? "info"
        : "warning";

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-60 flex-col border-r border-slate-200 bg-white transition-transform lg:static lg:translate-x-0",
          mobileNavOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-slate-200 px-4">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-indigo-600 text-xs font-bold text-white">
              RF
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight text-slate-900">RosterFlow</div>
              <div className="text-[11px] text-slate-500">Ops Scheduling Engine</div>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close navigation menu"
            className="rounded p-1 text-slate-500 lg:hidden"
            onClick={() => setMobileNavOpen(false)}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2.5 py-3">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                onClick={() => setMobileNavOpen(false)}
                className={({ isActive }) =>
                  cn(
                    "flex items-center justify-between rounded-md px-3 py-2 text-xs font-medium transition-colors",
                    isActive
                      ? "bg-indigo-50 text-indigo-700"
                      : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                  )
                }
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </span>
                {item.to === "/conflicts" && errorCount > 0 && (
                  <span className="rounded-full bg-rose-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                    {errorCount}
                  </span>
                )}
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-slate-200 p-3 text-xs text-slate-500">
          <div className="font-medium text-slate-700">CP-SAT + Deterministic Audit</div>
          <div className="mt-0.5">OR-Tools v9.11 • PostgreSQL 16</div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex min-h-14 flex-wrap items-center justify-between gap-2 py-2 border-b border-slate-200 bg-white px-4 lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              className="rounded-md border border-slate-200 p-1.5 text-slate-600 lg:hidden"
              onClick={() => setMobileNavOpen(true)}
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2">
              <label htmlFor="global-month" className="text-xs font-medium text-slate-500">
                Active Month
              </label>
              <input
                id="global-month"
                type="month"
                value={month}
                onChange={(e) => { if (e.target.value) setMonth(e.target.value); }}
                className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs font-medium text-slate-800 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            {activeRoster && (
              <div className="hidden flex-wrap items-center gap-2 md:flex">
                <Badge tone={statusTone}>
                  Rev {activeRoster.revision_number} • {activeRoster.status}
                </Badge>
                <Badge tone={errorCount === 0 ? "success" : "danger"}>
                  {activeRoster.summary_metrics?.coverage_percentage ?? 0}% Slot coverage • {errorCount} Error(s)
                </Badge>
              </div>
            )}
          </div>

          <div className="flex items-center gap-3 text-xs text-slate-500">
            <div className="flex items-center gap-1.5">
              <span className="hidden text-[11px] text-slate-500 md:inline">Workspace:</span>
              <select
                aria-label="Workspace"
                value={workspaceId === "default" ? "default" : "sandbox"}
                onChange={(e) => {
                  if (e.target.value === "default") {
                    window.localStorage.setItem("rosterflow_last_sandbox", workspaceId);
                    handleWorkspaceChange("default");
                  } else {
                    const id = workspaceId !== "default" ? workspaceId : window.localStorage.getItem("rosterflow_last_sandbox") ?? `sandbox-${Math.random().toString(36).slice(2, 8)}`;
                    handleWorkspaceChange(id);
                  }
                }}
                className="h-7 rounded border border-slate-300 bg-white px-2 text-[11px] font-medium text-slate-700"
              >
                <option value="sandbox">Roster Sandbox ({workspaceId === "default" ? "new" : workspaceId})</option>
                <option value="default">Shared Baseline (default)</option>
              </select>
            </div>
            <a
              href={API_DOCS_URL}
              target="_blank"
              rel="noreferrer"
              className="hidden rounded border border-slate-200 px-2.5 py-1 font-medium text-slate-600 hover:bg-slate-50 sm:inline-block"
            >
              API Docs
            </a>
          </div>
        </header>

        <main className="min-w-0 flex-1 p-4 lg:p-6">
          {["/employees", "/brands", "/pods"].includes(pathname) && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-2.5 text-xs text-indigo-900">
              <span>
                {workspaceId === "default"
                  ? "Shared organization changes affect all workspaces and revalidate active drafts."
                  : "Organization settings are read-only in this sandbox. Switch to Shared Baseline to edit them. Date-specific coverage overrides stay in your workspace."}
              </span>
              {workspaceId !== "default" && (
                <button
                  type="button"
                  onClick={() => {
                    window.localStorage.setItem("rosterflow_last_sandbox", workspaceId);
                    handleWorkspaceChange("default");
                  }}
                  className="shrink-0 rounded-md border border-indigo-300 bg-white px-2.5 py-1 font-medium text-indigo-700 hover:bg-indigo-100"
                >
                  Switch to Shared Baseline
                </button>
              )}
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
};
