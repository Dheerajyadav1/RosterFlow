# RosterFlow verification

## January 2027 demo

Use the [three-minute walkthrough](walkthrough.md) to check the [live demo](https://roster-flow-rouge.vercel.app/) without changing the saved roster. Use fictional data only. Workspaces separate roster edits but do not authenticate users.

| Check | Expected result |
| --- | --- |
| [Overview](qa-shots/dashboard.png) | 34 employees, 20 brands, four pods and five processes. The validated baseline has 1,467 filled slots across 1,403 process-days and zero errors. |
| Peak demand | UrbanPulse Customer Support requires three people on January 15 and 16 and two on ordinary days. |
| [Leave preview](qa-shots/simulation.png) | Preview leave for EMP-002 on January 14-15. Check the conflicts before repair, then close the preview and confirm the saved roster is unchanged. |
| [Warnings](qa-shots/warnings.png) | Preference warnings can coexist with full coverage. Blocking errors prevent publication. |
| [Coverage gaps](qa-shots/gaps.png) | If no eligible backup exists, the gap remains visible for a manager to resolve. |

On December 20, 2026, Chrome showed 13 warnings on the hosted baseline with backend `9b6d88a`. The leave preview reduced coverage to 99.59% with six errors. The proposed repair adjusted seven shifts and restored 100% coverage with zero errors. Screenshots come from separate local runs. Assignments, warning counts and repair sizes can vary.

### Local scenario checks

In separate disposable workspaces, both the multi-brand disruption and no-eligible-backup scenarios produced three missing slots and four blocking errors. Backup recovery cleared all four errors in the first case. In the second, all four remained visible because no eligible backup was available. Resetting each workspace restored a validated baseline with both January overrides.

## Reading the results

- **Staffing slots** count people required. For each brand, process and date, filled slots are capped at demand. Extra staff elsewhere cannot offset a shortage.
- **Process-days** count positive-demand combinations of brand, process and date. A day with two of three required people has two filled slots and zero fully covered process-days.
- **API metrics** in `GET /api/rosters/{id}/coverage-analysis` include `covered_slots`, `total_required_slots`, `missing_slots`, `covered_process_days` and `required_process_days`. A single conflict may represent several missing slots.
- **Solver status** describes the optimization result. The [independent validator](scheduling-logic.md) checks coverage and mandatory rules before publication.

## Reproduce in PowerShell

For individual checks see the [testing guide](testing.md). For the full browser walkthrough, start in the repository root in a fresh PowerShell window with Docker Desktop, Chrome and Node.js installed. Reserve ports 18201 and 18301 and use unused `rfqa20` resources. The commands isolate the database, network and ports from the normal Compose stack.

### Start the local stack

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
```

### Run the regression tests

Continue in the same window after the services are healthy. The backend tests recreate tables in the disposable `rosterflow_test` database. Keep the explicit test connection. The [Chrome test](../frontend/tests/reviewer.cjs) uses a new workspace and checks the leave preview, conflict handling and mobile width across all nine routes.

```powershell
docker exec rfqa20-postgres createdb -U rosterflow rosterflow_test
docker run --rm --network rfqa20_net -v "${PWD}/backend:/app:ro" -e DATABASE_URL=sqlite:////tmp/qa.db -e TEST_DATABASE_URL=postgresql+psycopg://rosterflow:rosterflow_local_dev@postgres:5432/rosterflow_test -e PYTHONDONTWRITEBYTECODE=1 rfqa20-backend python -m pytest -q -p no:cacheprovider
npm.cmd install --prefix "$env:TEMP/rfqa20" playwright-core --no-audit --no-fund
$env:NODE_PATH="$env:TEMP/rfqa20/node_modules"; $env:QA_SHOTS="$env:TEMP/rfqa20"; node frontend/tests/reviewer.cjs
```

### Stop the stack

```powershell
docker compose @argsQA down
```

This retains the test volume. Use a fresh volume for another first-run test. Browser screenshots are saved under `$env:TEMP/rfqa20`.
