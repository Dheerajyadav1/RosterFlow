# Scheduling Logic & Mathematical Formulation

## 1. Domain Separation
RosterFlow separates three distinct concepts that spreadsheet rosters often conflate:
1. **Brand-Process Operating Calendar (`BrandProcessConfig` + `CoverageOverride` + `PublicHoliday`):** Defines *when* a specific process on a brand operates and how many agents are required (`365_DAYS`, `ALL_EXCEPT_HOLIDAYS`, `MON_SAT_EXCEPT_HOLIDAYS`, `CUSTOM_DAYS`).
2. **Employee Authorization & Capacity (`Employee` + `EmployeeAllocation`):** Defines *who* is trained/eligible (`PRIMARY`, `SHARED`, `BACKUP`), their shift (`DAY`, `EVENING`, `FLEX`), daily brand limit (`max_brands_per_day`), and integer daily workload ceiling (`max_daily_workload_units`).
3. **Daily Roster State (`RosterEntry` + `RosterAllocation`):** Records *what actually happened* on each calendar date (`WORKING`, `WEEKLY_OFF`, `PLANNED_LEAVE`, `COMP_OFF`, `PUBLIC_HOLIDAY_OFF`, `UNAVAILABLE`).

A key domain constraint is **brand-level grouping**: a dedicated single-resource employee covering `CS (4u) + ACC (2u) + NDR (2u)` on Brand A consumes **1 distinct brand** and **8 workload units**, not 3 conflicting shifts.

### Weekly limits and backup assignments

An explicit employee weekly-off count sets the working-day ceiling to seven minus that count. For example, an employee with one weekly off may work six days even if the pod normally caps work at five. Without an employee override, the stricter of the inherited working-day ceiling and the off quota applies. Consecutive-day limits and mandatory fixed days off still apply independently.

The rolling working-day maximum applies even when the minimum off quota is zero. History includes at least six prior days and expands to the longest applicable consecutive-day limit. An employee contributes to coverage only when active, authorized for the process, available, compatible with the shift and free of mandatory fixed days off.

A weekly off requested in the simulator is a hard constraint during preview. Applying it creates a manual lock in the selected revision, so later repairs preserve the day off. An existing conflicting lock must first be released in the planner.

Leave and staffing overrides applied through the simulator revalidate all editable revisions for that workspace and month in the same transaction. Only the selected revision receives an optional repair. Published and archived schedules remain unchanged.

Approved absence takes priority over a working lock. The solver excludes the absent employee and keeps the lock for reuse after cancellation. When leave is approved on a draft, the application records the prior assignment in its audit log. Cancellation restores the saved assignment if no overlapping approval remains. A new revision or sandbox inherits any saved assignment and suspended lock from its source, then applies current leave approvals. When no assignment was ever saved, as with leave seeded before the first solve, cancellation falls back to a weekly off and validation identifies any gaps for repair.

Backup recommendations require an active employee allocation for the exact brand and process. Applying a backup never creates or reactivates a shared allocation. Recommendations apply to one process on one date. After each assignment, request fresh candidates for the next gap. The server checks eligibility again before saving and returns HTTP 409 if the employee no longer qualifies.

## 2. CP-SAT Variables & Hard Constraints
For each active employee $e$, date $d$, and authorized `(brand b, process p)`:
- $w_{e,d} \in \{0, 1\}$: employee $e$ works on date $d$.
- $c_{e,b,p,d} \in \{0, 1\}$: employee $e$ covers $(b,p)$ on date $d$.
- $wb_{e,b,d} \in \{0, 1\}$: employee $e$ works on brand $b$ on date $d$.
- $u_{b,p,d} \in [0, \text{req}_{b,p,d}]$: unmet coverage slack variable.

Hard constraints enforced by `RosterSolverService`:
- **Absences:** Approved leave / comp-off / unavailability forces $w_{e,d} = 0$.
- **Manual Locks & Partial Repair**

  Unless an approved absence takes precedence, locked or frozen dates fix $w_{e,d}$ and $c_{e,b,p,d}$ to their baseline values.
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


### Full coverage search and validation

For generation without repair deviations, CP-SAT first tries a clone of the model with total unmet demand constrained to zero. This gives constraint propagation a chance to find a complete plan before searching over partial schedules. The probe uses at most 45% of the first stage's nominal 70% time allocation. If it cannot return a solution, the original model retains its slack variables and uses the remaining first-stage budget. A timeout does not prove a shortage. The remaining stages retain the best known coverage while optimizing changes and soft goals. Timing includes model building and solver overhead, and a time budget does not guarantee identical assignments or warning counts.

A generation result passes through the independent validator. Initial seed and shared reset use the same guided shifts. Sandboxes normally clone and revalidate the latest active shared roster. For version-one January 2027 seed drafts with errors, an unproven first-stage result, no entry locks and a system seed audit, initialization can retry once in a new workspace. A failed retry falls back to cloning the original with visible errors. Existing workspaces never enter that path.
