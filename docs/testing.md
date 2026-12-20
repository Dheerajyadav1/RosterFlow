# Testing & Verification Guide

## Checking GitHub Actions

Open [RosterFlow CI](https://github.com/Dheerajyadav1/RosterFlow/actions/workflows/ci.yml) and match the run to the commit SHA. The workflow targets pushes and pull requests to `main` or `master`. Backend and frontend checks run independently. The Docker job waits for both to pass. If the run list is empty, check the repository Actions tab for an enablement notice. A registered workflow file alone does not confirm that tests ran.

## 1. Automated Backend Suite (`pytest`)
The suite covers scheduling, validation, database safeguards and API workflows. From the repository root, run the tests with a fresh temporary SQLite database per test.

```bash
docker compose run --rm --no-deps -e TEST_DATABASE_URL= backend python -m pytest -v
```

For PostgreSQL 16, use a disposable database named `rosterflow_test`. **The fixture drops and recreates application tables.** Never point it at a database containing data you need. The fixture checks the connected database name before resetting tables.

With the default Compose credentials and the local PostgreSQL service running, create the test database once.

```bash
docker compose exec postgres createdb -U rosterflow rosterflow_test
```

Run the suite against that database.

```bash
docker compose run --rm --no-deps -e APP_ENV=test -e TEST_DATABASE_URL=postgresql+psycopg://rosterflow:rosterflow_local_dev@postgres:5432/rosterflow_test backend python -m pytest -v
```

The workflow tests in `backend/tests/test_review_workflows.py` cover simulator weekly offs across repairs, absence cancellation on locked assignments, updates across multiple drafts, and editable sandboxes cloned from published schedules. They also check that creating a revision or sandbox during leave preserves the original assignment for cancellation.

## 2. Scheduling Benchmarks
Run the built-in benchmark comparing `34 employees / 20 brands` vs `68 employees / 40 brands`:
```bash
docker compose exec backend python -m scripts.benchmark
```

## 3. Frontend Verification
```bash
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

The Node tests load the frontend API client through Vite and mock browser downloads and HTTP responses. They cover workspace headers, CSV success and failure paths, and stale simulation handling.

For a manual check, open the planner in a sandbox and export a CSV. Run a what-if simulation, change the date and confirm the old preview disappears. Switch to Shared Baseline to edit an employee or pod policy, then switch back to confirm that the previous sandbox is selected. Shared settings affect all draft rosters.

## 4. Docker Lifecycle Verification
```bash
docker compose config
docker compose up --build -d
docker compose ps
docker compose logs --tail=50
docker compose restart
docker compose down
```
*(To perform an explicit destructive reset of the local volume: `docker compose down -v` — never run automatically.)*
