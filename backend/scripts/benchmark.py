"""
Benchmark Google OR-Tools CP-SAT scheduling performance on:
  1) 34 employees / 20 brands (baseline scale)
  2) 68 employees / 40 brands (2x scale test)
"""
from datetime import date
from typing import List

from app.scheduling.calendar_service import parse_month_dates
from app.scheduling.solver_service import RosterSolverService
from app.scheduling.types import (
    AllocationSpec,
    CalendarConfigSpec,
    EmployeeSpec,
    SolverInput,
)
from app.scheduling.validator_service import EntrySnapshot, IndependentValidatorService


def build_synthetic_scale(scale_factor: int) -> SolverInput:
    dates = parse_month_dates("2027-01")
    holidays = {date(2027, 1, 1), date(2027, 1, 26)}

    employees: List[EmployeeSpec] = []
    configs: List[CalendarConfigSpec] = []
    allocations: List[AllocationSpec] = []

    emp_seq = 1
    brand_seq = 1
    cfg_seq = 1

    for s in range(scale_factor):
        for pod in range(1, 5):
            pod_id = s * 4 + pod
            relief_cnt = 2 if pod in (1, 3) else 1
            prim_ids = []
            for p_idx in range(7):
                # Mirror Mon-Sat fixed off on 2 primary agents per pod (like seed.py)
                fixed_off = 6 if p_idx in (2, 3) else None
                employees.append(
                    EmployeeSpec(
                        id=emp_seq,
                        employee_code=f"EMP-{emp_seq:03d}",
                        name=f"Primary {emp_seq}",
                        pod_id=pod_id,
                        role="POD_LEAD" if p_idx == 0 else "AGENT",
                        employee_type="PRIMARY",
                        shift_type="DAY",
                        max_brands_per_day=2,
                        max_daily_workload_units=10,
                        max_consecutive_days=6,
                        weekly_off_count=1,
                        fixed_off_day=fixed_off,
                        preferred_off_days=((emp_seq % 7),),
                    )
                )
                prim_ids.append(emp_seq)
                emp_seq += 1

            relief_ids = []
            for _ in range(relief_cnt):
                employees.append(
                    EmployeeSpec(
                        id=emp_seq,
                        employee_code=f"EMP-{emp_seq:03d}",
                        name=f"Relief {emp_seq}",
                        pod_id=pod_id,
                        role="AGENT",
                        employee_type="RELIEF",
                        shift_type="FLEX",
                        max_brands_per_day=2,
                        max_daily_workload_units=12,
                        max_consecutive_days=6,
                        weekly_off_count=1,
                        fixed_off_day=None,
                        preferred_off_days=((emp_seq % 7),),
                    )
                )
                relief_ids.append(emp_seq)
                emp_seq += 1

            for b_idx in range(5):
                b_id = brand_seq
                brand_seq += 1
                is_single = b_idx < 4
                procs = (
                    [(1, "CS", 4), (2, "ACC", 2), (4, "NDR", 2)]
                    if is_single
                    else [(1, "CS", 4), (2, "ACC", 2), (3, "RETENTION", 2), (4, "NDR", 2)]
                )
                for p_id, p_code, units in procs:
                    # Single-resource brands 2 & 3 operate Mon-Sat except holidays; flagship 0 & 4 operate 365 on CS
                    if b_idx in (2, 3):
                        cal = "MON_SAT_EXCEPT_HOLIDAYS"
                    elif p_code == "CS" and b_idx in (0, 4):
                        cal = "365_DAYS"
                    else:
                        cal = "ALL_EXCEPT_HOLIDAYS"

                    min_c = 2 if (not is_single and p_code == "CS") else 1
                    c_id = cfg_seq
                    cfg_seq += 1
                    configs.append(
                        CalendarConfigSpec(
                            config_id=c_id,
                            brand_id=b_id,
                            brand_code=f"B{b_id:02d}",
                            brand_name=f"Brand {b_id}",
                            brand_pod_id=pod_id,
                            is_single_resource=is_single,
                            process_id=p_id,
                            process_code=p_code,
                            process_name=p_code,
                            calendar_type=cal,
                            active_weekdays=(0, 1, 2, 3, 4, 5) if cal == "MON_SAT_EXCEPT_HOLIDAYS" else (0, 1, 2, 3, 4, 5, 6),
                            min_coverage_default=min_c,
                            required_shift_type="DAY",
                            workload_units=units,
                        )
                    )
                    if is_single:
                        owner = prim_ids[b_idx]
                        allocations.append(AllocationSpec(owner, c_id, b_id, p_id, "PRIMARY", 1))
                    else:
                        if p_code == "CS":
                            allocations.append(AllocationSpec(prim_ids[4], c_id, b_id, p_id, "SHARED", 1))
                            allocations.append(AllocationSpec(prim_ids[5], c_id, b_id, p_id, "SHARED", 1))
                            allocations.append(AllocationSpec(prim_ids[6], c_id, b_id, p_id, "BACKUP", 2))
                        else:
                            allocations.append(AllocationSpec(prim_ids[6], c_id, b_id, p_id, "PRIMARY", 1))
                    for r_id in relief_ids:
                        allocations.append(AllocationSpec(r_id, c_id, b_id, p_id, "BACKUP", 2))

    return SolverInput(
        month="2027-01",
        dates=dates,
        employees=employees,
        configs=configs,
        allocations=allocations,
        absences=[],
        public_holidays=holidays,
        timeout_seconds=15,
    )


def run_benchmark() -> None:
    solver = RosterSolverService()
    validator = IndependentValidatorService()

    for factor in (1, 2):
        inp = build_synthetic_scale(factor)
        out = solver.solve(inp)
        snaps = [
            EntrySnapshot(
                e.employee_id,
                e.work_date,
                e.daily_status,
                [(a.brand_process_config_id, a.brand_id, a.process_id, a.allocation_source, a.workload_units) for a in e.allocations],
            )
            for e in out.entries
        ]
        val = validator.validate(
            inp.dates,
            inp.employees,
            inp.configs,
            inp.allocations,
            inp.absences,
            inp.public_holidays,
            snaps,
        )
        print(
            f"Scale {factor}x ({len(inp.employees)} employees, {len(inp.configs)} brand-process configs): "
            f"status={out.solver_status}, solve_ms={out.duration_ms}, "
            f"coverage={val.coverage_percentage}%, errors={val.error_count}, warnings={val.warning_count}"
        )


if __name__ == "__main__":
    run_benchmark()
