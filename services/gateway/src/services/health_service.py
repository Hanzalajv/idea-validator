"""Readiness check orchestration across Postgres and Redis."""

from __future__ import annotations

from sqlalchemy.orm import Session

from services.gateway.src.cache import RedisLike
from services.gateway.src.repositories import health_repo


def check_readiness(db: Session, redis_client: RedisLike) -> dict[str, str]:
    """Verify Postgres (SELECT 1) and Redis (PING); raise on failure."""
    health_repo.ping_db(db)
    pong = redis_client.ping()
    if not pong:
        raise RuntimeError("Redis PING returned falsy response.")
    return {"status": "ready", "postgres": "ok", "redis": "ok"}
