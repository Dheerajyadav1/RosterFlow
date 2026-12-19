import os
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("APP_ENV", "test")

from app.database.session import Base, get_db
from app.main import app


def check_test_database(engine):
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Unset TEST_DATABASE_URL to use temporary SQLite databases.")
    with engine.connect() as conn:
        if conn.scalar(text("SELECT current_database()")) != "rosterflow_test":
            raise RuntimeError("Refusing to reset any database except rosterflow_test.")


@pytest.fixture(scope="function")
def db_session(tmp_path) -> Generator[Session, None, None]:
    db_url = os.environ.get("TEST_DATABASE_URL")
    if db_url:
        engine = create_engine(db_url, pool_pre_ping=True)
        check_test_database(engine)
    else:
        db_file = tmp_path / "test_rosterflow.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture(scope="function")
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
