# Scheduling Logic & Mathematical Formulation

## 1. Domain Separation
RosterFlow separates three distinct concepts that spreadsheet rosters often conflate:
1. **Brand-Process Operating Calendar (`BrandProcessConfig` + `CoverageOverride` + `PublicHoliday`):** Defines *when* a specific process on a brand operates and how many agents are required (`365_DAYS`, `ALL_EXCEPT_HOLIDAYS`, `MON_SAT_EXCEPT_HOLIDAYS`, `CUSTOM_DAYS`).
2. **Employee Authorization & Capacity (`Employee` + `EmployeeAllocation`):** Defines *who* is trained/eligible (`PRIMARY`, `SHARED`, `BACKUP`), their shift (`DAY`, `EVENING`, `FLEX`), daily brand limit (`max_brands_per_day`), and integer daily workload ceiling (`max_daily_workload_units`).
3. **Daily Roster State (`RosterEntry` + `RosterAllocation`):** Records *what actually happened* on each calendar date (`WORKING`, `WEEKLY_OFF`, `PLANNED_LEAVE`, `COMP_OFF`, `PUBLIC_HOLIDAY_OFF`, `UNAVAILABLE`).

A key domain constraint is **brand-level grouping**: a dedicated single-resource employee covering `CS (4u) + ACC (2u) + NDR (2u)` on Brand A consumes **1 distinct brand** and **8 workload units**, not 3 conflicting shifts.

## 2. CP-SAT Variables & Hard Constraints
For each active employee $e$, date $d$, and authorized `(brand b, process p)`:
- $w_{e,d} \in \{0, 1\}$: employee $e$ works on date $d$.
- $c_{e,b,p,d} \in \{0, 1\}$: employee $e$ covers $(b,p)$ on date $d$.
- $wb_{e,b,d} \in \{0, 1\}$: employee $e$ works on brand $b$ on date $d$.
- $u_{b,p,d} \in [0, \text{req}_{b,p,d}]$: unmet coverage slack variable.

Hard constraints enforced by `RosterSolverService`:
- **Absences:** Approved leave / comp-off / unavailability forces $w_{e,d} = 0$.
- **Manual Locks & Partial Repair:** Locked or frozen dates fix $w_{e,d}$ and $c_{e,b,p,d}$ to their baseline values.
- **Closed Processes:** If $\text{req}_{b,p,d} = 0$, $c_{e,b,p,d} = 0$.
- **Work Coupling:** $c_{e,b,p,d} \le w_{e,d}$ and $\sum_{b,p} c_{e,b,p,d} \ge w_{e,d}$.
- **Brand & Workload Capacity:** $\sum_b wb_{e,b,d} \le \text{max\_brands}_e$ and $\sum_{b,p} c_{e,b,p,d} \cdot \text{units}_{b,p} \le \text{max\_units}_e$.
- **Weekly Offs & Consecutive Days (Boundary-Aware):** Using trailing days from the prior month's schedule, every 7-day rolling window satisfies $\sum w_{e,d} \le 7 - \text{off\_count}_e$, and every $(\text{max\_consec}_e + 1)$-day window satisfies $\sum w_{e,d} \le \text{max\_consec}_e$.
- **Coverage Balance:** $\sum_e c_{e,b,p,d} + u_{b,p,d} - o_{b,p,d} = \text{req}_{b,p,d}$.

## 3. Lexicographic Optimization Priorities
Executed in chained CP-SAT stages with warm-start hints:
1. **Minimize $\sum u_{b,p,d}$** (mandatory client coverage always overrides preferences).
2. **Minimize baseline deviations** (during localized partial repair).
3. **Minimize backup (`BACKUP`) assignments**, followed by **employee weekly-off preference violations**, followed by **min-max spread of total workdays & Sunday offs** for equitable off distribution.

## 4. Independent Deterministic Validation
`IndependentValidatorService` validates the persisted schedule independently of the solver:
- Blocking `ERROR`s: `COVERAGE_GAP`, `UNDERSTAFFED_PROCESS`, `LEAVE_CONFLICT`, `INCOMPATIBLE_SHIFT`, `UNAUTHORIZED_ALLOCATION`, `EMPLOYEE_OVERLOAD`, `DUPLICATE_ASSIGNMENT`, `WEEKLY_OFF_VIOLATION`, `CONSECUTIVE_DAYS_EXCEEDED`, `MULTI_BRAND_RIPPLE`.
- Non-blocking `WARNING`s: `PREFERENCE_VIOLATION`, `CLOSED_PROCESS_ASSIGNMENT`, `IDLE_WORKING_DAY`.
- Publication (`DRAFT`/`VALIDATED` → `PUBLISHED`) is strictly blocked whenever `error_count > 0`.
