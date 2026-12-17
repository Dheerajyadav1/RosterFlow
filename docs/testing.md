# Testing & Verification Guide

## 1. Automated Backend Suite (`pytest`)
Covers 24+ scheduling, validation, API, concurrency, and persistence checks:
- Run locally or inside Docker backend container:
  ```bash
  docker compose exec backend pytest -v
  ```
- Run against PostgreSQL 16 (configured via `TEST_DATABASE_URL`):
  ```bash
  docker compose exec -e TEST_DATABASE_URL=postgresql+psycopg://rosterflow:rosterflow_local_dev@postgres:5432/rosterflow backend pytest -v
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
