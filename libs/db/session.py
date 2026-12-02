"""SQLAlchemy engine and session management configured via DATABASE_URL."""

from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def get_database_url() -> str:
    """Return DATABASE_URL from the environment or raise if missing."""
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL environment variable is not set. "
            "Configure it in .env or the environment before connecting to Postgres."
        )
    return url


def get_engine(url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured Postgres database."""
    db_url = url or get_database_url()
    return create_engine(db_url, pool_pre_ping=True)


def SessionLocal(url: str | None = None) -> Session:
    """Create a new SQLAlchemy Session bound to the configured engine."""
    factory = sessionmaker(autocommit=False, autoflush=False, bind=get_engine(url))
    return factory()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session and closing it afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
