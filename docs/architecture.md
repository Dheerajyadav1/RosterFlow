# RosterFlow System Architecture

## 1. High-Level Container Topology

```mermaid
flowchart LR
    U["Operations Manager Browser"] -->|HTTP :3000| N["Nginx Static SPA + Reverse Proxy"]
    N -->|"/ (SPA fallback)"| R["React 18 + TypeScript + Vite Bundle"]
    N -->|"/api/* proxy"| F["FastAPI + Uvicorn (Python 3.11)"]
    F --> S["OR-Tools CP-SAT Solver Service"]
    F --> V["Independent Deterministic Validator"]
    F --> DB[("PostgreSQL 16 + Named Volume")]
```

## 2. Backend Service Boundaries

- **`app/api/`**: Thin HTTP transport layer with Pydantic v2 schema validation, status codes (`409 Conflict` for optimistic concurrency / immutable published rosters, `422 Unprocessable Entity` for invalid publish attempts).
- **`app/scheduling/`**: Pure Python optimization and validation core (`solver_service.py`, `validator_service.py`, `calendar_service.py`). Completely decoupled from SQLAlchemy and FastAPI so it can be unit-tested and benchmarked independently.
- **`app/services/`**: Transactional orchestration (`roster_service.py`, `backup_service.py`, `simulation_service.py`, `ai_explainer.py`), managing versioned snapshots, audit logs, and conflict reconciliation.
- **`app/models/`**: Normalized SQLAlchemy 2.0 relational entities governed by Alembic migrations (`0001_initial_schema.py`).

## 3. Database Entity Relationship Diagram

```mermaid
erDiagram
    PODS ||--o{ EMPLOYEES : contains
    PODS ||--o{ BRANDS : owns
    EMPLOYEES ||--o{ EMPLOYEE_ALLOCATIONS : holds
    BRANDS ||--o{ EMPLOYEE_ALLOCATIONS : receives
    PROCESSES ||--o{ EMPLOYEE_ALLOCATIONS : covers
    BRANDS ||--o{ BRAND_PROCESS_CONFIGS : defines
    PROCESSES ||--o{ BRAND_PROCESS_CONFIGS : configures
    BRAND_PROCESS_CONFIGS ||--o{ COVERAGE_OVERRIDES : overrides
    EMPLOYEES ||--o{ EMPLOYEE_ABSENCES : logs
    ROSTERS ||--o{ ROSTER_ENTRIES : contains
    ROSTERS ||--o{ ROSTER_CONFLICTS : tracks
    ROSTERS ||--o{ SCHEDULING_RUNS : records
    ROSTERS ||--o{ ROSTER_AUDIT_LOGS : audits
    ROSTER_ENTRIES ||--o{ ROSTER_ALLOCATIONS : assigns
    EMPLOYEES ||--o{ ROSTER_ENTRIES : works
    BRANDS ||--o{ ROSTER_ALLOCATIONS : staffed_by
    PROCESSES ||--o{ ROSTER_ALLOCATIONS : executed_for
```
