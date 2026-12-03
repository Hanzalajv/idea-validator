"""Environment-based configuration for the Gateway (M2) service."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded exclusively from environment variables."""

    database_url: str
    redis_url: str
    jwt_secret: str
    jwt_algorithm: str
    jwt_expire_minutes: int
    cors_origins: tuple[str, ...]
    rate_limit_requests: int
    rate_limit_window_seconds: int

    @classmethod
    def from_env(cls) -> Settings:
        """Load gateway settings from environment variables."""
        raw_origins = os.getenv("CORS_ORIGINS", "*")
        origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip()) or ("*",)
        return cls(
            database_url=os.getenv("DATABASE_URL", "").strip(),
            redis_url=os.getenv("REDIS_URL", "").strip(),
            jwt_secret=os.getenv(
                "JWT_SECRET", "dev-insecure-jwt-secret-change-me"
            ),
            jwt_algorithm=os.getenv("JWT_ALGORITHM", "HS256"),
            jwt_expire_minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "60")),
            cors_origins=origins,
            rate_limit_requests=int(os.getenv("RATE_LIMIT_REQUESTS", "60")),
            rate_limit_window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60")),
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Settings."""
    return Settings.from_env()
