from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from ortools.sat.python import cp_model
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.demo import router as demo_router
from app.api.org import router as org_router
from app.api.rosters import router as rosters_router
from app.api.rules import router as rules_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.session import get_db

configure_logging()
settings = get_settings()

app = FastAPI(
    title="RosterFlow — Smart Roster Management API",
    version="1.0.0",
    description="OR-Tools CP-SAT multi-brand, multi-process roster scheduling, validation, and what-if simulation API.",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["System"])
def health():
    return {"status": "ok", "app": settings.APP_NAME, "env": settings.APP_ENV}


@app.get("/api/ready", tags=["System"])
def ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT id FROM rosters LIMIT 0"))
    # Verify OR-Tools initializes cleanly
    _ = cp_model.CpModel()
    return {"status": "ready", "database": "connected", "ortools": "available"}


app.include_router(org_router, prefix="/api")
app.include_router(rules_router, prefix="/api")
app.include_router(rosters_router, prefix="/api")
app.include_router(demo_router, prefix="/api")
