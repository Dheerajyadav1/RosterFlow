import time
from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from app.scheduling.calendar_service import is_shift_compatible, required_staffing_on_date
from app.scheduling.policy_resolver import resolve_employee_policy
from app.scheduling.types import (
    SolvedAllocationItem,
    SolvedEntryItem,
    SolverInput,
    SolverOutput,
    UnmetDemandItem,
)

STATUS_MAP = {
    cp_model.OPTIMAL: "OPTIMAL",
    cp_model.FEASIBLE: "FEASIBLE",
    cp_model.INFEASIBLE: "INFEASIBLE",
    cp_model.UNKNOWN: "UNKNOWN",
    cp_model.MODEL_INVALID: "MODEL_INVALID",
}


def _stage_summary(coverage: int, repair: bool, changes: Optional[int], soft: Optional[int]) -> tuple[str, str]:
    """Summarize a usable solution without promoting a single stage to overall optimality."""
    stages = [("Stage 1 coverage", coverage)]
    if repair:
        stages.append(("Stage 2 changes", changes))
    stages.append(("Stage 3 soft", soft))
    optimal = all(status == cp_model.OPTIMAL for _, status in stages)
    note = ", ".join(f"{name}={STATUS_MAP.get(status, 'SKIPPED')}" for name, status in stages)
    return ("OPTIMAL" if optimal else "FEASIBLE"), note


class RosterSolverService:
    """Pure OR-Tools CP-SAT scheduling engine decoupled from FastAPI and SQLAlchemy."""

    def solve(self, data: SolverInput) -> SolverOutput:
        start_time = time.perf_counter()

        dates = data.dates
        num_days = len(dates)
        date_to_idx: Dict[date, int] = {d: i for i, d in enumerate(dates)}

        active_employees = [e for e in data.employees if e.is_active]
        emp_by_id = {e.id: e for e in active_employees}
        cfg_by_id = {c.config_id: c for c in data.configs}

        alloc_map: Dict[Tuple[int, int], str] = {}
        emp_cfgs: Dict[int, List[int]] = defaultdict(list)
        cfg_emps: Dict[int, List[int]] = defaultdict(list)

        for alloc in data.allocations:
            if alloc.employee_id not in emp_by_id or alloc.brand_process_config_id not in cfg_by_id:
                continue
            emp = emp_by_id[alloc.employee_id]
            cfg = cfg_by_id[alloc.brand_process_config_id]
            if not is_shift_compatible(emp.shift_type, cfg.required_shift_type):
                continue
            key = (alloc.employee_id, alloc.brand_process_config_id)
            if key not in alloc_map:
                alloc_map[key] = alloc.allocation_role
                emp_cfgs[alloc.employee_id].append(alloc.brand_process_config_id)
                cfg_emps[alloc.brand_process_config_id].append(alloc.employee_id)

        absence_lookup: Dict[Tuple[int, int], str] = {}
        for ab in data.absences:
            for d_idx, d in enumerate(dates):
                if ab.start_date <= d <= ab.end_date:
                    absence_lookup[(ab.employee_id, d_idx)] = ab.absence_type

        lock_lookup: Dict[Tuple[int, int], Tuple[str, Tuple[int, ...]]] = {}
        for lk in data.locks:
            if lk.lock_date in date_to_idx:
                lock_lookup[(lk.employee_id, date_to_idx[lk.lock_date])] = (
                    lk.locked_status,
                    lk.locked_config_ids,
                )

        model = cp_model.CpModel()

        work_day: Dict[Tuple[int, int], cp_model.IntVar] = {}
        rest_off: Dict[Tuple[int, int], cp_model.IntVar] = {}
        cover: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
        works_brand: Dict[Tuple[int, int, int], cp_model.IntVar] = {}
        unmet: Dict[Tuple[int, int], cp_model.IntVar] = {}
        overstaff: Dict[Tuple[int, int], cp_model.IntVar] = {}

        demand: Dict[Tuple[int, int], int] = {}
        for cfg_id, cfg in cfg_by_id.items():
            for d_idx, d in enumerate(dates):
                _, req = required_staffing_on_date(cfg, d, data.public_holidays)
                demand[(cfg_id, d_idx)] = req

        locked_cfg_dates = set()
        for lk in data.locks:
            if lk.lock_date in date_to_idx:
                d_i = date_to_idx[lk.lock_date]
                if (lk.employee_id, d_i) in absence_lookup:
                    continue
                for c_id in lk.locked_config_ids:
                    locked_cfg_dates.add((c_id, d_i))

        for emp in active_employees:
            e_id = emp.id
            policy = resolve_employee_policy(emp, data.pod_rules, data.company_default_rule)
            c_ids = emp_cfgs.get(e_id, [])
            brand_to_cfgs: Dict[int, List[int]] = defaultdict(list)
            for c_id in c_ids:
                brand_to_cfgs[cfg_by_id[c_id].brand_id].append(c_id)

            needs_brand_cap = len(brand_to_cfgs) > emp.max_brands_per_day

            for d_idx, d in enumerate(dates):
                w_var = model.NewBoolVar(f"w_{e_id}_{d_idx}")
                r_var = model.NewBoolVar(f"r_{e_id}_{d_idx}")
                work_day[(e_id, d_idx)] = w_var
                rest_off[(e_id, d_idx)] = r_var

                model.Add(w_var + r_var <= 1)
                if emp.employee_type != "RELIEF":
                    model.Add(w_var + r_var == 1)

                is_absent = (e_id, d_idx) in absence_lookup
                # An approved absence suspends the assignment without deleting its lock.
                lock_info = None if is_absent else lock_lookup.get((e_id, d_idx))
                is_frozen = d in data.frozen_dates
                baseline = data.baseline_entries.get((e_id, d))

                for c_id in c_ids:
                    cv = model.NewBoolVar(f"c_{e_id}_{c_id}_{d_idx}")
                    cover[(e_id, c_id, d_idx)] = cv
                    model.Add(cv <= w_var)
                    if demand[(c_id, d_idx)] == 0 and lock_info is None:
                        model.Add(cv == 0)

                if c_ids:
                    model.Add(sum(cover[(e_id, c_id, d_idx)] for c_id in c_ids) >= w_var)
                else:
                    model.Add(w_var == 0)

                if needs_brand_cap:
                    for b_id, b_cfgs in brand_to_cfgs.items():
                        wb_var = model.NewBoolVar(f"wb_{e_id}_{b_id}_{d_idx}")
                        works_brand[(e_id, b_id, d_idx)] = wb_var
                        for c_id in b_cfgs:
                            model.Add(cover[(e_id, c_id, d_idx)] <= wb_var)
                        model.Add(wb_var <= sum(cover[(e_id, c_id, d_idx)] for c_id in b_cfgs))
                    model.Add(sum(works_brand[(e_id, b_id, d_idx)] for b_id in brand_to_cfgs) <= emp.max_brands_per_day)

                if c_ids:
                    total_possible_units = sum(cfg_by_id[c_id].workload_units for c_id in c_ids)
                    if total_possible_units > emp.max_daily_workload_units:
                        model.Add(
                            sum(cover[(e_id, c_id, d_idx)] * cfg_by_id[c_id].workload_units for c_id in c_ids)
                            <= emp.max_daily_workload_units
                        )

                if lock_info is not None:
                    locked_status, locked_cids = lock_info
                    if locked_status == "WORKING":
                        model.Add(w_var == 1)
                        model.Add(r_var == 0)
                        locked_set = set(locked_cids)
                        for c_id in c_ids:
                            model.Add(cover[(e_id, c_id, d_idx)] == (1 if c_id in locked_set else 0))
                    elif locked_status == "STANDBY":
                        model.Add(w_var == 0)
                        model.Add(r_var == 0)
                    else:
                        model.Add(w_var == 0)
                        model.Add(r_var == 1)
                elif is_absent:
                    model.Add(w_var == 0)
                    model.Add(r_var == 1)
                elif is_frozen and baseline is not None:
                    if baseline.daily_status == "WORKING":
                        model.Add(w_var == 1)
                        model.Add(r_var == 0)
                        base_set = set(baseline.config_ids)
                        for c_id in c_ids:
                            model.Add(cover[(e_id, c_id, d_idx)] == (1 if c_id in base_set else 0))
                    elif baseline.daily_status == "STANDBY":
                        model.Add(w_var == 0)
                        model.Add(r_var == 0)
                    else:
                        model.Add(w_var == 0)
                        model.Add(r_var == 1)
                elif policy.enforce_fixed_off and emp.fixed_off_day is not None and d.weekday() == emp.fixed_off_day:
                    model.Add(w_var == 0)
                    model.Add(r_var == 1)
                elif baseline is None and emp.employee_type == "PRIMARY" and c_ids:
                    # Domain warm-start hint for primary specialists
                    off_hint = (emp.preferred_off_days[0] if emp.preferred_off_days else (e_id % 7))
                    hint_work = 0 if d.weekday() == off_hint else 1
                    model.AddHint(w_var, hint_work)
                    model.AddHint(r_var, 1 - hint_work)
                    for c_id in c_ids:
                        if alloc_map.get((e_id, c_id)) in ("PRIMARY", "SHARED") and demand[(c_id, d_idx)] > 0:
                            model.AddHint(cover[(e_id, c_id, d_idx)], hint_work)

            t_work = data.trailing_working.get(e_id, [])
            t_rest = data.trailing_off_rest.get(e_id, [])
            t_len = len(t_work)

            combined_work: List[cp_model.LinearExprT] = [1 if v else 0 for v in t_work] + [
                work_day[(e_id, idx)] for idx in range(num_days)
            ]
            combined_rest: List[cp_model.LinearExprT] = [1 if v else 0 for v in (t_rest if t_rest else [not v for v in t_work])] + [
                rest_off[(e_id, idx)] for idx in range(num_days)
            ]

            if len(combined_rest) >= 7:
                for start in range(0, len(combined_rest) - 6):
                    if start + 7 > t_len:
                        model.Add(sum(combined_rest[start : start + 7]) >= policy.weekly_off_count)
                        if emp.employee_type == "RELIEF" or policy.max_working_days_per_week < 7 - policy.weekly_off_count:
                            model.Add(sum(combined_work[start : start + 7]) <= policy.max_working_days_per_week)

            max_c = max(1, policy.max_consecutive_working_days)
            win_len = max_c + 1
            if len(combined_work) >= win_len and not (win_len == 7 and policy.weekly_off_count >= 1 and emp.employee_type != "RELIEF"):
                for start in range(0, len(combined_work) - win_len + 1):
                    if start + win_len > t_len:
                        model.Add(sum(combined_work[start : start + win_len]) <= max_c)

        unmet_terms: List[cp_model.IntVar] = []
        overstaff_terms: List[cp_model.IntVar] = []

        for cfg_id in cfg_by_id:
            eligible_emps = cfg_emps.get(cfg_id, [])
            for d_idx in range(num_days):
                req = demand[(cfg_id, d_idx)]
                if req <= 0:
                    continue
                u_var = model.NewIntVar(0, req, f"unmet_{cfg_id}_{d_idx}")
                unmet[(cfg_id, d_idx)] = u_var
                unmet_terms.append(u_var)

                assigned_sum = sum(cover[(e_id, cfg_id, d_idx)] for e_id in eligible_emps)
                if (cfg_id, d_idx) in locked_cfg_dates:
                    o_var = model.NewIntVar(0, max(1, len(eligible_emps)), f"over_{cfg_id}_{d_idx}")
                    overstaff[(cfg_id, d_idx)] = o_var
                    overstaff_terms.append(o_var)
                    model.Add(assigned_sum + u_var - o_var == req)
                else:
                    model.Add(assigned_sum + u_var == req)

        unmet_expr = sum(unmet_terms) if unmet_terms else 0
        overstaff_expr = sum(overstaff_terms) if overstaff_terms else 0

        repair_diff_terms: List[cp_model.IntVar] = []
        if data.baseline_entries:
            for emp in active_employees:
                e_id = emp.id
                c_ids = emp_cfgs.get(e_id, [])
                for d_idx, d in enumerate(dates):
                    base = data.baseline_entries.get((e_id, d))
                    if base is None or d in data.frozen_dates:
                        continue
                    was_w = 1 if base.daily_status == "WORKING" else 0
                    dw = model.NewBoolVar(f"dw_{e_id}_{d_idx}")
                    model.Add(dw == (1 - work_day[(e_id, d_idx)] if was_w == 1 else work_day[(e_id, d_idx)]))
                    repair_diff_terms.append(dw)
                    base_set = set(base.config_ids)
                    for c_id in c_ids:
                        was_c = 1 if c_id in base_set else 0
                        dc = model.NewBoolVar(f"dc_{e_id}_{c_id}_{d_idx}")
                        model.Add(dc == (1 - cover[(e_id, c_id, d_idx)] if was_c == 1 else cover[(e_id, c_id, d_idx)]))
                        repair_diff_terms.append(dc)
        repair_expr = sum(repair_diff_terms) if repair_diff_terms else 0

        backup_terms: List[cp_model.IntVar] = []
        for (e_id, c_id), role in alloc_map.items():
            if role == "BACKUP":
                for d_idx in range(num_days):
                    backup_terms.append(cover[(e_id, c_id, d_idx)])
        backup_expr = sum(backup_terms) if backup_terms else 0

        pref_terms: List[cp_model.IntVar] = []
        for emp in active_employees:
            if not emp.preferred_off_days:
                continue
            pref_set = set(emp.preferred_off_days)
            for d_idx, d in enumerate(dates):
                if d.weekday() in pref_set:
                    pref_terms.append(work_day[(emp.id, d_idx)])
        pref_expr = sum(pref_terms) if pref_terms else 0

        total_budget = max(1.0, float(data.timeout_seconds))
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 0

        def run_stage(budget_s: float) -> int:
            solver.parameters.max_time_in_seconds = max(0.5, budget_s)
            return solver.Solve(model)

        # Stage 1: Pure coverage minimization (terminates immediately as OPTIMAL when unmet == 0)
        model.Minimize(unmet_expr * 1000 + overstaff_expr)
        # A feasibility search propagates mandatory demand immediately. Keep
        # slack in the original model for shortages or an inconclusive probe.
        coverage_budget = total_budget * 0.70
        status = cp_model.UNKNOWN
        if not repair_diff_terms and unmet_terms:
            full = model.Clone()
            full.Add(unmet_expr == 0)
            solver.parameters.max_time_in_seconds = coverage_budget * 0.45
            status = solver.Solve(full)
            coverage_budget -= solver.WallTime()
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            status = run_stage(coverage_budget)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            return SolverOutput(
                solver_status=STATUS_MAP.get(status, "UNKNOWN"),
                duration_ms=elapsed_ms,
                objective_value=None,
                entries=[],
                unmet_demands=[],
                notes=f"Solver terminated at Stage 1 with status {STATUS_MAP.get(status, 'UNKNOWN')}.",
            )

        # Snapshot valid solution immediately so subsequent timeouts NEVER lose valid values
        stage1_status = status
        st2 = None
        best_obj = float(solver.ObjectiveValue())
        best_w = {k: solver.Value(v) for k, v in work_day.items()}
        best_r = {k: solver.Value(v) for k, v in rest_off.items()}
        best_c = {k: solver.Value(v) for k, v in cover.items()}
        best_u = {k: solver.Value(v) for k, v in unmet.items()}

        best_unmet = sum(best_u.values())
        best_over = sum(solver.Value(v) for v in overstaff.values()) if overstaff else 0
        if unmet_terms:
            model.Add(unmet_expr <= best_unmet)
        if overstaff_terms:
            model.Add(overstaff_expr <= best_over)

        def apply_best_hints() -> None:
            model.ClearHints()
            for k, val in best_w.items():
                model.AddHint(work_day[k], val)
            for k, val in best_r.items():
                model.AddHint(rest_off[k], val)
            for k, val in best_c.items():
                model.AddHint(cover[k], val)

        # Stage 2: Minimal diff during repair
        if repair_diff_terms and (time.perf_counter() - start_time) < total_budget * 0.85:
            apply_best_hints()
            model.Minimize(repair_expr)
            st2 = run_stage(max(0.5, total_budget * 0.15))
            if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                best_obj = float(solver.ObjectiveValue())
                best_w = {k: solver.Value(v) for k, v in work_day.items()}
                best_r = {k: solver.Value(v) for k, v in rest_off.items()}
                best_c = {k: solver.Value(v) for k, v in cover.items()}
                best_u = {k: solver.Value(v) for k, v in unmet.items()}
                model.Add(repair_expr <= int(solver.Value(repair_expr)))

        # Stage 3: Backup minimization -> Preferred offs -> Linear Fairness
        stage3_status: Optional[int] = None
        rem = total_budget - (time.perf_counter() - start_time)
        if rem > 0.4:
            fairness_terms: List[cp_model.IntVar] = []
            sunday_indices = [i for i, d in enumerate(dates) if d.weekday() == 6]
            target_sun = max(0, len(sunday_indices) // 2)
            for emp in active_employees:
                if not emp_cfgs.get(emp.id):
                    continue
                policy = resolve_employee_policy(emp, data.pod_rules, data.company_default_rule)
                target_off = max(0, (num_days * policy.weekly_off_count + 6) // 7)
                off_sum = sum(rest_off[(emp.id, d_idx)] for d_idx in range(num_days))
                dev_off = model.NewIntVar(0, num_days, f"dev_off_{emp.id}")
                model.Add(off_sum - target_off <= dev_off)
                model.Add(target_off - off_sum <= dev_off)
                fairness_terms.append(dev_off)
                if sunday_indices:
                    sw_sum = sum(work_day[(emp.id, d_idx)] for d_idx in sunday_indices)
                    dev_sw = model.NewIntVar(0, len(sunday_indices), f"dev_sw_{emp.id}")
                    model.Add(sw_sum - target_sun <= dev_sw)
                    model.Add(target_sun - sw_sum <= dev_sw)
                    fairness_terms.append(dev_sw)
            fairness_expr = sum(fairness_terms) if fairness_terms else 0

            apply_best_hints()
            model.Minimize(backup_expr * 10000 + pref_expr * 200 + fairness_expr * 10)
            st3 = run_stage(min(2.5, rem))
            stage3_status = st3
            if st3 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                best_obj = float(solver.ObjectiveValue())
                best_w = {k: solver.Value(v) for k, v in work_day.items()}
                best_r = {k: solver.Value(v) for k, v in rest_off.items()}
                best_c = {k: solver.Value(v) for k, v in cover.items()}
                best_u = {k: solver.Value(v) for k, v in unmet.items()}

        elapsed_ms = int((time.perf_counter() - start_time) * 1000)

        entries: List[SolvedEntryItem] = []
        for emp in active_employees:
            e_id = emp.id
            c_ids = emp_cfgs.get(e_id, [])
            for d_idx, d in enumerate(dates):
                is_working = best_w[(e_id, d_idx)] == 1
                is_rest = best_r[(e_id, d_idx)] == 1
                lock_info = lock_lookup.get((e_id, d_idx))
                is_locked = lock_info is not None

                alloc_items: List[SolvedAllocationItem] = []
                total_units = 0
                if is_working:
                    for c_id in c_ids:
                        if best_c[(e_id, c_id, d_idx)] == 1:
                            cfg = cfg_by_id[c_id]
                            role = alloc_map.get((e_id, c_id), "MANUAL")
                            alloc_items.append(
                                SolvedAllocationItem(
                                    brand_process_config_id=c_id,
                                    brand_id=cfg.brand_id,
                                    process_id=cfg.process_id,
                                    allocation_source=role,
                                    workload_units=cfg.workload_units,
                                )
                            )
                            total_units += cfg.workload_units
                    daily_status = "WORKING"
                else:
                    if (e_id, d_idx) in absence_lookup:
                        ab_type = absence_lookup[(e_id, d_idx)]
                        daily_status = (
                            "COMP_OFF"
                            if ab_type == "APPROVED_COMP_OFF"
                            else ("PLANNED_LEAVE" if ab_type == "PLANNED_LEAVE" else "UNAVAILABLE")
                        )
                    elif lock_info is not None:
                        daily_status = lock_info[0]
                    elif not is_rest and emp.employee_type == "RELIEF":
                        daily_status = "STANDBY"
                    else:
                        daily_status = "WEEKLY_OFF"

                entries.append(
                    SolvedEntryItem(
                        employee_id=e_id,
                        work_date=d,
                        daily_status=daily_status,
                        total_workload_units=total_units,
                        is_locked=is_locked,
                        allocations=alloc_items,
                    )
                )

        unmet_demands: List[UnmetDemandItem] = []
        for (cfg_id, d_idx), shortage in best_u.items():
            if shortage > 0:
                cfg = cfg_by_id[cfg_id]
                req = demand[(cfg_id, d_idx)]
                unmet_demands.append(
                    UnmetDemandItem(
                        work_date=dates[d_idx],
                        brand_id=cfg.brand_id,
                        process_id=cfg.process_id,
                        expected_staffing=req,
                        actual_staffing=req - shortage,
                        shortage=shortage,
                    )
                )

        overall, stage_note = _stage_summary(stage1_status, bool(repair_diff_terms), st2, stage3_status)

        return SolverOutput(
            solver_status=overall,
            duration_ms=elapsed_ms,
            objective_value=best_obj,
            entries=entries,
            unmet_demands=unmet_demands,
            notes=f"Solved {len(active_employees)} employees across {num_days} days; unmet slots={sum(item.shortage for item in unmet_demands)}; gap process-days={len(unmet_demands)}; {stage_note}.",
        )
