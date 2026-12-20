from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Neon CLI writes to the repo root. Local backend overrides take precedence.
    model_config = SettingsConfigDict(
        env_file=(Path(__file__).resolve().parents[3] / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "RosterFlow API"
    APP_ENV: str = "development"  # development | test | production
    DATABASE_URL: str = "postgresql+psycopg://rosterflow:rosterflow_local_dev@localhost:5432/rosterflow"
    SECRET_KEY: str = "local-dev-only-secret-key-not-for-prod"
    SOLVER_TIMEOUT_SECONDS: int = 15
    DEFAULT_DEMO_MONTH: str = "2027-01"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173"
    GEMINI_API_KEY: str = ""
    AI_MODEL_NAME: str = "gemini-2.5-flash"

    @field_validator("DATABASE_URL")
    @classmethod
    def use_psycopg(cls, value: str) -> str:
        if value.startswith(("postgresql://", "postgres://")):
            return "postgresql+psycopg://" + value.split("://", 1)[1]
        return value

    @field_validator("APP_ENV")
    @classmethod
    def validate_env(cls, v: str) -> str:
        allowed = {"development", "test", "production"}
        if v not in allowed:
            raise ValueError(f"APP_ENV must be one of {allowed}")
        return v

    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def validate_production_security(self) -> None:
        if self.APP_ENV == "production":
            if "rosterflow_local_dev" in self.DATABASE_URL or "localhost" in self.DATABASE_URL:
                raise RuntimeError("Production DATABASE_URL must not use local demo defaults.")
            if self.SECRET_KEY == "local-dev-only-secret-key-not-for-prod" or len(self.SECRET_KEY) < 24:
                raise RuntimeError("Production SECRET_KEY must be securely configured (>= 24 chars).")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_production_security()
    return settings
