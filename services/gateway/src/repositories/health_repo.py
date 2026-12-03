"""Database health-check queries."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


def ping_db(db: Session) -> None:
    """Execute a lightweight SELECT 1 against Postgres."""
    db.execute(text("SELECT 1"))
