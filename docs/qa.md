# RosterFlow verification | 20 December 2026

## Scope

This report separates a hosted demo check from earlier tests on isolated local data. The workspace selector keeps roster experiments separate but provides no authentication. Do not expose employee data through an unauthenticated deployment.

## Findings and evidence

| Area | Before | After |
| --- | --- | --- |
| Conflict panel | Chrome reproduced one active Apply button after switching from errors to warnings. The selected object lived independently of the filtered list. Concurrent requests could overwrite each other. | Only a visible, unresolved finding can own the panel. Obsolete requests are ignored. The roster lock protects version, conflict, eligibility and fresh shortage checks. A stale operation returns 409. |
| Coverage | The original frontend rendered 1,467 / 1,467 as process-days. Solver notes counted the length of the shortage list. | The validator emits slot and day totals separately. Solver notes distinguish the sum of shortages from the count of gap records. Older notes retain their original data with corrected display labels. |
| Initial roster | The optimizer could return a feasible incumbent with gaps within the time budget. A sandbox copied it and a subsequent seed skipped existing employees. | A zero-shortage feasibility search runs before the slack fallback. The seed, reset and clone paths independently validate. A fresh sandbox can retry an untouched incomplete system seed once. |
| Simulation | Every post-change error was called new. Unrelated conflicts populated the brand list. Closing the dialog left the component mounted. | Compare each stage to the original and track assignment and demand changes. Only selected dates can be repaired. Closing or switching versions clears the preview. |
| Concurrent startup | Triggering a scenario during initialization stalled other requests while waiting for a workspace lock. | A second check avoids redundant database locks. Blocking setup and demo actions run off the event loop. Concurrent first-page requests and a scenario produced one sandbox roster. |

The supplied example has **38 missing slots** (1,467 minus 1,429) and **37 incomplete process-days** (1,403 minus 1,366). The 97.41% and 97.36% rates describe different units. The old solver note counted 37 gap records. A separate rule violation or multi-brand ripple can increase blocking findings without increasing the staffing deficit. These are calculations on the supplied example, not observations of a live customer database.

The original local Docker image reached full coverage with a normal budget. With one CPU and a five-second solver setting it produced a feasible 93.18% draft with 99 errors. The revised code reached 100% with zero errors under the same limits. These are individual runs. The setting is a solver budget and does not cap end-to-end runtime. Hardware, parallel search and timing can change the exact assignments and preference warning count. No change to demand, capacity, leave, hard rest rules or eligibility was necessary. The production run's exact search path was not available.

### Live demo check on December 20, 2026

In Chrome with backend commit `9b6d88a`, the January 2027 sandbox showed 1,467 of 1,467 slots across 1,403 fully covered process-days, zero errors and 13 warnings. The January 14-15 leave preview for EMP-002 produced six conflicts at 99.59% coverage. The proposed repair adjusted seven shifts and restored 100% coverage with zero errors. Closing the preview left the validated revision intact.

### Historical results on disposable PostgreSQL

These figures describe individual local runs. Screenshots were captured separately. Solver timing and search choices can change which employees receive shifts and how many preference warnings appear. When reproducing this scenario, compare demand, coverage and blocking errors. The exact shift count can differ.

| Operation | Result |
| --- | --- |
| January 2027 baseline | 34 employees, 1,467 / 1,467 filled slots and 1,403 / 1,403 fully staffed process-days. 0 errors and 70 warnings in this local run. |
| EMP-002 planned leave, 14–15 January | 100% before, 99.59% unrepaired with 6 errors, 100% repaired with 0 errors and 4 adjusted shifts. Deep comparison of roster responses before and after preview passed. |
| Existing gaps | A regression fixture supplied an incomplete specialist shift. Repair improved on the original and reported resolved errors while preserving the saved roster. |
| Multi-brand disruption | 3 missing slots and 4 errors before repair, 0 errors after repair. |
| Unresolvable disruption | 3 missing slots and 4 errors, still 4 errors after repair. Both scenario resets returned a validated baseline. |

### API and workflow contract

- Roster summaries, validation, generation, simulation stages and repair results use the validator's metrics. GET `/api/rosters/{id}/coverage-analysis` returns `metrics` alongside daily rows. `staffing_slot_coverage_percentage` and legacy `coverage_percentage` use `covered_slots / total_required_slots`. `missing_slots` is the difference. `process_day_coverage_percentage` uses `covered_process_days / required_process_days`. Rates are percentages rounded to two decimal places, with 100 for zero demand.
- Eligibility is evaluated before aggregation. Holidays and calendar exclusions close demand unless overridden. Each positive-demand cell adds at most its requirement to filled slots and one day only when fully staffed. CSV remains an assignment export with no aggregate rate. Existing published and archived snapshots are not rewritten. Drafts with legacy summaries can read the current heatmap.
- POST `/api/rosters/{id}/backups/apply` accepts `conflict_id` and `expected_version_id`. The UI sends both. Older callers still undergo eligibility and live shortage validation. POST `/simulate/apply` on a roster accepts the preview version. The UI always supplies it. Legacy callers omitting it do not get the optimistic concurrency guarantee.
- Simulation `after` and `repaired_preview` include `new_conflicts`, `resolved_conflicts`, `persisting_error_count` and `affected_brands`. These deltas concern blocking findings relative to the original. A partial and complete gap at the same demand are one finding. Repair optimizes all eligible unlocked shifts on impacted dates. Existing gaps there can also disappear. Apply reruns the solver and can choose different agents. The existing rule suspending working locks during approved absences still applies.

## Historical local verification

These counts predate later regression tests. See [workflow runs](https://github.com/Dheerajyadav1/RosterFlow/actions/workflows/ci.yml) for per-commit CI results.

- PostgreSQL pytest suite: 32 passed. SQLite suite: 31 passed before the final administration test was added. The new administration test and revised coverage test passed in a separate two-test SQLite run. One upstream Starlette/AnyIO deprecation warning was observed.
- Node tests: 2 passed. TypeScript check, ESLint, production Vite build and Docker image builds succeeded. A bundle search for PostgreSQL URL prefixes and backend key names returned no matches. This is a limited check.
- Chrome at 1366 x 768: dashboard totals versus API and daily heatmap, all five planner views, employee search, preview and reopen, single-resource scenario, filtering and out-of-order diagnostics, backup application, gap and pod controls, CSV download, publish guard, automatic repair, validation, publication, draft creation, month and workspace switching, reload, and administration/history navigation passed. The race test deliberately delays a diagnostic response. The regular diagnostic request used the local fallback. Live Gemini was not tested.
- Backend tests cover manual editing, locks, leave cancellation, cross-revision effects, reset isolation, immutable history, stale changes, calendar rules and shared editing permissions. Administration mutations were exercised through the API. Browser navigation does not certify every form, every visual state or all network failures. The local test suite used disposable databases. The separate live check above covered the dashboard and leave preview.
- Compose built the services, ran Alembic and seeded PostgreSQL 16. Init exited successfully and Postgres, backend and frontend became healthy. Restarting init skipped the existing 34 employees. No schema migration was added. An initial local attempt reused the fixed Docker network, so initialization saw existing local data and skipped seed while a backend saw an empty database. That run is excluded. The verified run used a dedicated network and volume. Readiness now checks the roster table.
- The repository README and scheduling documents were the available design references. No separate original assessment specification was present to independently verify its wording.

[Dashboard](qa-shots/dashboard.png) · [Warnings after filtering](qa-shots/warnings.png) · [What-if preview](qa-shots/simulation.png) · [Coverage gaps](qa-shots/gaps.png)

## Change map

| Files | Purpose |
| --- | --- |
| backend/app/scheduling/validator_service.py and solver_service.py | Shared coverage calculations, feasibility probe and solver telemetry |
| backend/app/services/roster_service.py, backup_service.py and simulation_service.py | Separate read-only validation, atomic initialization, guard assignments, report preview differences and protect frozen days |
| backend/app/api/rosters.py, api/demo.py and schemas/roster.py | Expose metrics and concurrency fields, handle blocking work, report validated outcomes |
| backend/app/core/workspace.py, backend/scripts/seed.py and backend/app/main.py | Recover eligible seeds, reuse demonstration shifts on reset and check database readiness |
| frontend/src/pages/ConflictResolutionPage.tsx and frontend/src/services/api.ts | Bind recommendations and Apply requests to the active finding |
| frontend/src/pages/OverviewPage.tsx, CoverageAnalysisPage.tsx, RosterPlannerPage.tsx and RosterHistoryPage.tsx | Label metrics, handle old data and clear obsolete previews |
| frontend/src/components/layout/AppLayout.tsx, components/roster/EditEntryDrawer.tsx and WhatIfModal.tsx | Clarify units, scope, changes and unavailable actions |
| frontend/src/hooks/useRosterContext.tsx and types/roster.ts | Prevent cross-month stale data and type API responses |
| backend/tests/test_api_and_workflows.py, test_review_workflows.py and test_scheduling_and_validation.py | API, seed recovery, simulation, permissions, administration, demand and telemetry regressions |
| frontend/tests/reviewer.cjs and docs/qa-shots/ | Chrome test and four captured workflows |
| README.md, docs/scheduling-logic.md and docs/qa.md | Definitions, search behavior, verification evidence and commands |

## Reproduce in PowerShell

Use a fresh PowerShell window from the repository root with Docker Desktop, Chrome and Node installed. These commands assume unused QA names and ports. Stop if an unrelated project uses them. The database fixture drops tables in its disposable test database. Keep the explicit local connection and the separate volume, network and project names. The standard Compose file has fixed names, so changing the project flag alone is insufficient.

```powershell
New-Item -ItemType Directory -Force "$env:TEMP/rfqa20" | Out-Null
$file="$env:TEMP/rfqa20/compose.yaml"
(Get-Content compose.yaml -Raw).Replace("rosterflow-","rfqa20-").Replace("name: rosterflow_net","name: rfqa20_net").Replace("name: rosterflow_pgdata","name: rfqa20_pgdata").Replace('"8000:8000"','"127.0.0.1:18201:8000"').Replace('"3000:80"','"127.0.0.1:18301:80"') | Set-Content $file -Encoding ascii
$env:DATABASE_URL='postgresql+psycopg://rosterflow:rosterflow_local_dev@postgres:5432/rosterflow'
$env:COMPOSE_DISABLE_ENV_FILE='1'
$env:VITE_API_BASE_URL='/api'
$argsQA=@('--project-directory',"$PWD",'-p','rfqa20','-f',$file)
$env:APP_ENV="development"
$env:POSTGRES_USER="rosterflow"
$env:POSTGRES_PASSWORD="rosterflow_local_dev"
$env:POSTGRES_DB="rosterflow"
$env:GEMINI_API_KEY=""
docker compose @argsQA config --quiet
docker compose @argsQA up -d --build --wait
docker compose @argsQA ps -a
Invoke-RestMethod http://127.0.0.1:18301/api/ready
docker compose @argsQA run --rm --no-deps init
docker exec rfqa20-postgres createdb -U rosterflow rosterflow_test
docker run --rm --network rfqa20_net -v "${PWD}/backend:/app:ro" -e DATABASE_URL=sqlite:////tmp/qa.db -e TEST_DATABASE_URL=postgresql+psycopg://rosterflow:rosterflow_local_dev@postgres:5432/rosterflow_test -e PYTHONDONTWRITEBYTECODE=1 rfqa20-backend python -m pytest -q -p no:cacheprovider
docker run --rm --cpus=4 -v "${PWD}/backend:/app:ro" -e DATABASE_URL=sqlite:////tmp/qa.db -e PYTHONDONTWRITEBYTECODE=1 rfqa20-backend python -m pytest -q -p no:cacheprovider
docker run --rm --cpus=1 -e SOLVER_TIMEOUT_SECONDS=5 -v "${PWD}/backend:/app:ro" -e DATABASE_URL=sqlite:////tmp/qa.db -e PYTHONDONTWRITEBYTECODE=1 rfqa20-backend python -m app.boot
Push-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
Pop-Location
npm.cmd install --prefix "$env:TEMP/rfqa20" playwright-core --no-audit --no-fund
$env:NODE_PATH="$env:TEMP/rfqa20/node_modules"; $env:QA_SHOTS="$env:TEMP/rfqa20"; node frontend/tests/reviewer.cjs
$ErrorActionPreference="Stop"
$root="http://127.0.0.1:18301/api"
foreach ($scenario in "multi_brand_disruption","no_eligible_backup"){
  $h=@{"X-Workspace-Id"="qa-"+[guid]::NewGuid().ToString("N")}
  $result=Invoke-RestMethod "$root/demo/scenarios/$scenario" -Headers $h -Method Post
  $id=$result.roster_id
  $metrics=(Invoke-RestMethod "$root/rosters/$id/coverage-analysis" -Headers $h).metrics
  $repair=Invoke-RestMethod "$root/demo/scenarios/backup_recovery" -Headers $h -Method Post
  $reset=Invoke-RestMethod "$root/demo/scenarios/normal" -Headers $h -Method Post
  "$scenario errors=$($result.error_count) missing=$($metrics.missing_slots) after=$($repair.repair_result.error_count); $($reset.message)"
}
docker compose @argsQA down
```

The final command retains the QA volume. For another clean initialization use a fresh disposable project and volume. Browser tests create a new isolated workspace on every run. The existing project files and environment are not required for credentials in this procedure.
