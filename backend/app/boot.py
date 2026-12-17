import logging
import subprocess
import time
from sqlalchemy import text

from app.core.logging import configure_logging
from app.database.session import SessionLocal, engine
from scripts.seed import seed_database

configure_logging()
logger = logging.getLogger("app.boot")


def wait_for_postgres(max_attempts: int = 30, delay_seconds: float = 1.5) -> None:
    for attempt in range(1, max_attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("Database connection verified on attempt %d.", attempt)
            return
        except Exception as exc:
            logger.warning("Waiting for database (attempt %d/%d): %s", attempt, max_attempts, exc)
            time.sleep(delay_seconds)
    raise RuntimeError("Database did not become ready in time.")


def run_migrations() -> None:
    logger.info("Running Alembic migrations (upgrade head)...")
    subprocess.run(["alembic", "upgrade", "head"], check=True)
    logger.info("Alembic migrations completed.")


def run_seed() -> None:
    db = SessionLocal()
    try:
        result = seed_database(db, generate_initial_roster=True)
        logger.info("Seed step finished: %s", result)
    finally:
        db.close()


def main() -> None:
    wait_for_postgres()
    run_migrations()
    run_seed()


if __name__ == "__main__":
    main()
