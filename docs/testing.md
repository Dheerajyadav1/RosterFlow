# Testing & Verification Guide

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
npm run build
```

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
