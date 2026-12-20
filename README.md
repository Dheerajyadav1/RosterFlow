# RosterFlow — Smart Operations Roster Management System

[Open the live demo](https://roster-flow-rouge.vercel.app/) | [GitHub repository](https://github.com/Dheerajyadav1/RosterFlow) | [Approach note](docs/approach.md) | [Testing guide](docs/testing.md)

**RosterFlow** is a containerized, constraint-driven workforce scheduling and conflict-resolution platform built for D2C operations teams managing multiple brands, processes, and operational pods.

Unlike static calendar spreadsheets, RosterFlow separates **brand-process operating calendars**, **employee eligibility & integer workload capacities**, and **daily roster states**, solving monthly schedules via **Google OR-Tools CP-SAT** and validating every edit, leave, and rule change through an **independent deterministic audit engine** backed by **PostgreSQL 16**.

## Try the live demo in two minutes

1. Open the [deployed app](https://roster-flow-rouge.vercel.app/). The API may take a minute to wake up. Use a fresh sandbox for experiments. Each sandbox starts from the shared demo and keeps its own roster edits.
2. Select **January 2027**. On Overview, look for **1,467 filled slots across 1,403 process-days** in the validated baseline. UrbanPulse Fashion needs three Customer Support staff on January 15 and 16, up from two.
3. In **Roster Planner > What-If Simulator**, preview leave for Ananya Sharma on January 14-15. Compare the uncovered work with the proposed repair. Close the preview to leave the roster unchanged.
4. In **Roster History**, compare solver stages with validation. Hard violations block publication. Soft preferences can produce warnings even at full coverage.

[Three-minute walkthrough](docs/walkthrough.md) | [Overview](docs/qa-shots/dashboard.png) | [Simulation](docs/qa-shots/simulation.png) | [Warnings](docs/qa-shots/warnings.png) | [Coverage gaps](docs/qa-shots/gaps.png)

---

## 1. Quick Start (One-Command Docker Startup)

Check the database target before starting Compose. A repository `.env` can redirect the initializer to a hosted database. For an isolated demonstration with local PostgreSQL, use the [disposable verification commands](docs/qa.md#reproduce-in-powershell).

### Prerequisites
- Docker and Docker Compose (`docker compose` or `docker-compose`)

No local Python, Node.js, or PostgreSQL installation or manual `.env` file creation is required for local evaluation:

```bash
git clone https://github.com/Dheerajyadav1/RosterFlow.git
cd RosterFlow
docker compose up --build
```

Startup sequence (fully automated via dedicated `init` container):
1. `postgres` (`postgres:16-alpine`) starts with persistent named volume `rosterflow_pgdata` and passes `pg_isready`.
2. `init` waits for `postgres` health, runs `alembic upgrade head`, runs idempotent `scripts/seed.py` (never overwrites existing reviewer modifications), generates the baseline **January 2027** demonstration roster via CP-SAT, and exits `0`.
3. `backend` (FastAPI + Uvicorn, non-root user) starts and exposes `/api/health`, `/api/ready`, and Swagger UI.
4. `frontend` (React 18 + TypeScript + Vite production build served by Nginx) starts on **`http://localhost:3000`** with SPA fallback and `/api/*` reverse proxy.

### Key Local URLs
- **Web Application:** `http://localhost:3000`
- **Swagger / OpenAPI Docs:** `http://localhost:3000/api/docs`
- **Readiness Check:** `http://localhost:3000/api/ready`

Use the same walkthrough above at [localhost:3000](http://localhost:3000).

### Useful Docker Lifecycle Commands
```bash
docker compose config          # Validate compose configuration
docker compose up --build -d   # Build and start all services in background
docker compose ps              # Inspect service health status
docker compose logs -f         # Stream structured JSON logs
docker compose restart         # Verify state persistence across restarts
docker compose down            # Stop containers while preserving named volume
```
> **Explicit Destructive Reset (Deletes Local Volume Data):**  
> `docker compose down -v`

---

## 2. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, TypeScript (strict mode), Vite, Tailwind CSS, TanStack Query, TanStack Table, React Hook Form, Zod, Lucide React, Recharts, Nginx |
| **Backend** | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, Google OR-Tools CP-SAT (`9.11.4210`), Pytest |
| **Database** | PostgreSQL 16 (`psycopg3`) |
| **CI & Containers** | Docker, Docker Compose, GitHub Actions |

---

## 3. System Architecture & Database ER Diagram

```mermaid
flowchart LR
    U["Operations Manager Browser"] -->|HTTP :3000| N["Nginx Static SPA + Reverse Proxy"]
    N -->|"/ (SPA fallback)"| R["React 18 + TypeScript Bundle"]
    N -->|"/api/* proxy"| F["FastAPI + Uvicorn (Python 3.11)"]
    F --> S["OR-Tools CP-SAT Solver Service"]
    F --> V["Independent Deterministic Validator"]
    F --> DB[("PostgreSQL 16 (rosterflow_pgdata)")]
```

```mermaid
erDiagram
    PODS ||--|| POD_LEADS : led_by
    PODS ||--o{ EMPLOYEES : contains
    PODS ||--o{ BRANDS : owns
    BRANDS ||--o{ BRAND_PROCESS_CONFIGS : configures
    PROCESSES ||--o{ BRAND_PROCESS_CONFIGS : defines
    BRAND_PROCESS_CONFIGS ||--o{ COVERAGE_OVERRIDES : overrides
    EMPLOYEES ||--o{ EMPLOYEE_ALLOCATIONS : authorized_for
    BRAND_PROCESS_CONFIGS ||--o{ EMPLOYEE_ALLOCATIONS : staffed_by
    EMPLOYEES ||--o{ EMPLOYEE_ABSENCES : logs
    ROSTERS ||--o{ ROSTER_ENTRIES : contains
    ROSTERS ||--o{ ROSTER_CONFLICTS : tracks
    ROSTERS ||--o{ SCHEDULING_RUNS : records
    ROSTER_ENTRIES ||--o{ ROSTER_ALLOCATIONS : assigns
    BRAND_PROCESS_CONFIGS ||--o{ ROSTER_ALLOCATIONS : fulfilled_by
```

See [docs/architecture.md](docs/architecture.md) and [docs/scheduling-logic.md](docs/scheduling-logic.md) for deeper technical details.

---

## 4. Core Scheduling, Validation & Operations Features

- **Rule Precedence (`policy_resolver.py`):** Shared deterministically by both CP-SAT and the validator: `Employee override > Pod configuration > Company default`.
- **Daily Statuses & `STANDBY` Semantics:** Supports `WORKING`, `STANDBY` (eligible `RELIEF` agents on duty without an active assignment), `WEEKLY_OFF`, `PLANNED_LEAVE`, `COMP_OFF`, `PUBLIC_HOLIDAY_OFF`, and `UNAVAILABLE`. `STANDBY` does **not** count toward mandatory weekly-off rest quotas (`weekly_off_count`), ensuring relief agents always receive full weekly rest, while `max_consecutive_days` counts active `WORKING` shifts.
- **Staffing slots.** For each required brand, process and date, count the smaller of eligible assignments and required staff. Divide the total filled slots by total demand.
- **Fully staffed process-days.** Divide the count of required combinations at or above demand by all required combinations. A process with one of three agents contributes one filled slot and zero fully staffed process-days. Both measures exclude closed and zero-demand combinations, round to two decimal places and return 100% when nothing is required.
- **Errors and shortages.** A gap can represent multiple missing agents. A separate ripple finding can describe several gaps. Only the slot deficit measures missing staff. See the [API notes and verification report](docs/qa.md).
- **Lexicographic CP-SAT Optimization:**
  1. Minimize uncovered mandatory staffing (`unmet` slack variables).
  2. Minimize deviations from baseline schedule during localized partial repair.
  3. Minimize `BACKUP` usage, employee preferred off-day violations, and off/Sunday distribution spread.
- **Independent Deterministic Validation:** Audits persisted and simulated rosters after generation, manual edits, leave approvals/cancellations, calendar updates, and prior to publication (`DRAFT` → `VALIDATED` → `PUBLISHED`). Publication is strictly blocked if any `ERROR` exists; non-blocking `WARNING`s (e.g., preferred off-day overrides) are allowed with visibility.
- **All 5 Stakeholder Views:** Company-wide, Pod-wise, Brand-wise, Process-wise, and Employee-wise views inside the Roster Planner, plus Coverage Analysis, Conflict Resolution, What-If Simulator, Master Data CRUD, CSV Export, and Immutable Roster Revision History.
- **Reviewer workspaces** keep roster history, leave, holidays and daily coverage overrides separate. Use the workspace selector to switch between your sandbox and **Shared Baseline**. Employee profiles, pods, allocations, calendars and weekly rules are shared. Only Shared Baseline can edit those settings, and changes revalidate active drafts across workspaces.
- **Reset** replaces the selected workspace's planning data and history. A new or reset sandbox starts with an editable, independently validated copy even when the baseline is published. Resetting the baseline restores the seeded calendar and regenerates a roster using current organization settings. It preserves the other workspaces.
- **Revision history** is read-only for published and archived rosters. Create a draft revision from the published version to edit it. The next month uses published attendance first and falls back to the latest draft when no published version exists.

---

## 5. Seed Dataset (`January 2027` Default Demo)

- **34 Employees** across **4 Operational Pods** (`POD-ALPHA`, `POD-BETA`, `POD-GAMMA`, `POD-DELTA`), with **28 primary staff** and **6 cross-trained relief staff**. Four employees also serve as pod leads.
- **53 brand-process configurations** define recurring demand. Two dated overrides add one staffing slot each.
- **20 Fictional D2C Brands** (`16` single-primary-resource = 80%, `4` multi-resource = 20% covering both process-split and shared high-volume CS) across **5 Processes** (`CS`, `ACC`, `RETENTION`, `NDR`, `OM`).
- **5 Reproducible Demo Scenarios** accessible from the Overview dashboard (`Normal Baseline`, `Single-Resource Leave Emergency`, `Multi-Brand Ripple Disruption`, `No Eligible Backup Shortage`, `Localized Partial Recovery`).

### Scheduling assumptions

- The demo uses fictional employees and brands. A single-resource brand has one primary owner. Eligible backups can still cover that owner's absence.
- Each employee has one daily status. Compatible processes can share a working day within the employee's workload and distinct-brand limits. The planner models days and shift compatibility, without minute-by-minute scheduling.
- A process calendar defines demand separately from employee availability. A dated override takes priority over the recurring calendar. One process on one brand on one date counts as one required process-day if demand is positive. A minimum of three creates three staffing slots on that day.
- Approved absences, mandatory rest and eligibility restrict assignments. Unfilled demand remains visible and blocks publication. Preferred days off and fairness guide optimization. A preference warning alone does not block publication.
- A preview leaves saved data unchanged. Applying a repair reruns the solver on the affected dates. Exact assignments and warning counts can vary between runs.

---

## 6. Automated Tests & Performance Benchmarks

### Automated checks

The [CI workflow](.github/workflows/ci.yml) defines PostgreSQL 16 migrations and tests, TypeScript, ESLint, frontend API tests, a production build and Docker image builds. Check [GitHub Actions](https://github.com/Dheerajyadav1/RosterFlow/actions/workflows/ci.yml) for the result associated with the commit you are reviewing. The [testing guide](docs/testing.md) explains how to reproduce the checks safely.

### Reading solver results

Stage 1 minimizes coverage gaps and excess staffing. During repairs, Stage 2 minimizes assignment changes. Stage 3 optimizes backup use, preferences and fairness. An overall `OPTIMAL` requires proof for every applicable stage. `FEASIBLE` means a solution was found. A later `UNKNOWN` means that stage returned no conclusive result, and `SKIPPED` means it did not run. The solver keeps the last usable assignment. The independent validator determines whether it can be published.

For a separate synthetic scaling experiment, run `docker compose run --rm backend python -m scripts.benchmark`. Its generated configuration counts and timings describe that workload only.

### Repairing older demo data

With the backend configured for the intended database, run `python -m scripts.restore_demo_overrides --workspace default` from the backend directory. This previews the repair and rolls back. Append `--apply` to save. The command requires one validated January 2027 revision, preserves existing overrides, repairs only missing peak dates and rolls back unless validation confirms all 1,467 slots. Existing sandboxes are independent. Target one explicitly with its workspace ID if needed.

---

## 7. Tell Us How You Think (Section 8 Assessment Answers)

### 1. How did you model employees, brands, processes, pods, and their relationships?
I modeled the organization in normalized PostgreSQL 16 tables separating **structure**, **authorization**, **operating rules**, and **daily execution**:
- `pods` and `pod_leads` group employees and brands under dedicated leadership without circular foreign keys.
- `brand_process_configs` defines which processes (`CS`, `ACC`, `RETENTION`, `NDR`, `OM`) are active for each brand, along with their operating calendar, required shift, default minimum coverage, and integer workload units. `coverage_overrides` handles date-specific peaks.
- `employee_allocations` links `employees` to `brand_process_configs` with an explicit role (`PRIMARY`, `SHARED`, `BACKUP`) and rank. Single-resource vs. multi-resource brand classification is derived dynamically from active `PRIMARY`/`SHARED` allocations rather than stored as a mutable flag.
- `roster_entries` stores each employee's daily status (`WORKING`, `STANDBY`, `WEEKLY_OFF`, `PLANNED_LEAVE`, `COMP_OFF`, `PUBLIC_HOLIDAY_OFF`, `UNAVAILABLE`) and links to `roster_allocations` (`brand_process_config_id` FK).

### 2. How does your system generate a roster and determine whether it satisfies the required constraints?
`RosterSolverService` formulates the month as an exact **OR-Tools CP-SAT** constraint-programming model decoupled from FastAPI and SQLAlchemy. It enforces hard constraints (active eligibility, approved absences, `Employee > Pod > Company` weekly-off and consecutive-day rules across month boundaries, shift compatibility, max distinct brands per day, integer workload limits, operating calendars, and manual locks) and optimizes lexicographically: coverage fulfillment first, then minimal repair diff, then backup avoidance, off-day preferences, and fair off distribution. Immediately afterward, `IndependentValidatorService` audits the persisted `RosterEntry` and `RosterAllocation` records from scratch—verifying zero reliance on solver flags before allowing `VALIDATED` or `PUBLISHED` transitions.

### 3. How did you handle the difference between single-resource brands and brands with multiple employees?
Both use the exact same relational schema and solver equations—no fragile `if single_resource:` branches. The key modeling insight is **brand-level grouping**: in CP-SAT, `works_brand[e, b, d]` activates when employee `e` covers *any* process of brand `b` on day `d`. Therefore, a dedicated single-resource specialist managing `CS (4u) + ACC (2u) + NDR (2u)` for one brand counts as **1 brand** and **8 workload units**, whereas covering processes across two distinct brands counts as **2 brands**. On multi-resource brands, distinct specialists or shared `CS` cohorts (`min_coverage >= 2`) naturally share the brand's daily demand independently per process.

### 4. What happens when an employee manages all processes for a brand but is unavailable on a required working day?
When a single-resource specialist takes a weekly off, planned leave, or comp-off on an operating day:
1. During full generation, CP-SAT dispatches an eligible `BACKUP` / pod `RELIEF` employee (`STANDBY` pool) who has shift compatibility, remaining brand/workload capacity, and valid weekly-off slack.
2. If unavailability occurs *after* generation (or no eligible backup exists), `IndependentValidatorService` flags exact `COVERAGE_GAP` `ERROR` records for each uncovered process on that brand, blocks publication (`HTTP 422`), and `backup_service.recommend_backups` ranks valid replacement candidates with projected workload impact so the manager can assign a backup in one click or run localized partial repair.

### 5. How does your system handle conflicting requirements or insufficient staffing?
Rather than failing silently or returning an invalid schedule, CP-SAT includes non-negative `unmet` slack variables per `(brand_process_config, date)` with the highest lexicographic penalty. When full coverage is mathematically impossible (such as simultaneous primary and relief absence), the solver produces the best valid draft possible while honoring all hard rest/leave constraints, and `IndependentValidatorService` writes structured `RosterConflict` rows with severity (`ERROR` vs. `WARNING`), expected vs. actual headcount, exact shortage, root cause, and corrective actions. Mandatory client coverage overrides soft `preferred_off_days` (logged as non-blocking `PREFERENCE_VIOLATION` warnings).

### 6. Which parts of the process did you automate, and which did you leave under human control? Why?
- **Automated:** Monthly CP-SAT optimization across all 34 employees and 53 brand-process configurations, boundary-aware rest/consecutive-day enforcement, instant deterministic validation after every mutation, candidate filtering/ranking for backups, and localized partial repair on impacted dates.
- **Human-Controlled:** Approving/cancelling leaves, adjusting client rules and overrides, choosing between ranked backup candidates (where human context like client rapport or burnout matters), simulating What-If trade-offs before committing, manually locking overrides, and final roster publication. Automation eliminates combinatorial drudgery while keeping accountability and client-facing exceptions with the operations manager.

### 7. If the company doubled its team and brand count, what would you change about your solution?
At twice the team and brand count, I would measure coverage, validation failures and solve times under a fixed budget before changing the scheduling model. I would then take these steps.
1. **Partition CP-SAT solves by Pod** (solving 8 independent ~8-employee subproblems in parallel in <1s each, then running a lightweight cross-pod relief pass only for remaining shortages).
2. **Move full-month generation to an async background task queue** returning a `SchedulingRun` job ID polled by TanStack Query.
3. **Add read-optimized SQL projections / pagination** for the Company-Wide matrix and archive historical entries older than 6 months.

### 8. If you had one additional week to work on this, what would you improve first?
1. Pod-partitioned parallel CP-SAT solving with warm-started cross-pod relief spillover.
2. Multi-day shift-swap recommendations (e.g., swapping a relief agent's Tuesday standby with Thursday off automatically to resolve a multi-day leave).
3. Role-based authentication (`Ops Manager` vs `Pod Lead` approval sign-off workflow) and webhook/Slack alerts when a published roster requires a draft revision.
4. Automated Playwright E2E regression suite inside GitHub Actions alongside visual coverage diffing between revisions.

---

## 8. Environment Variables & Production Deployment

See [`.env.example`](.env.example). Local Docker Compose provides development defaults automatically; when `APP_ENV=production`, `app/core/config.py` enforces non-default `DATABASE_URL` and `SECRET_KEY` (>= 24 chars).

**Recommended Free/Low-Cost Public Deployment Topology:**
- **Database:** Managed PostgreSQL 16 (Neon or Supabase)
- **Backend:** Container host (Render or Railway) pointing to `backend/Dockerfile` (`alembic upgrade head` + `python -m scripts.seed` as a release step before starting Uvicorn, `APP_ENV=production`, `CORS_ORIGINS=https://<your-vercel-domain>`)
- **Frontend:** Vercel (`frontend/` root directory, `VITE_API_BASE_URL=https://<your-backend-domain>/api` at build time). `vercel.json` serves the SPA on direct navigation. The browser calls the backend directly, so include the exact frontend origin in `CORS_ORIGINS`. Local Docker uses Nginx to proxy `/api`.

---

## 9. Known Limitations

- Monolithic single-model CP-SAT solve across all pods can approach the 15s default timeout at `2x`+ scale; authentication/RBAC is omitted intentionally for frictionless reviewer evaluation (using `X-Workspace-Id` sandboxes instead); optional LLM conflict explanation requires `GEMINI_API_KEY` and gracefully falls back to the deterministic diagnostic engine when unset.
