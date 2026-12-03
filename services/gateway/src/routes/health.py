"""Liveness and readiness routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from services.gateway.src.cache import RedisLike
from services.gateway.src.routes.deps import get_db, get_redis
from services.gateway.src.services import health_service

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness check returning HTTP 200."""
    return {"status": "ok"}


@router.get("/ready")
def ready(
    db: Annotated[Session, Depends(get_db)],
    redis_client: Annotated[RedisLike, Depends(get_redis)],
) -> dict[str, str]:
    """Readiness check verifying Postgres SELECT 1 and Redis PING."""
    try:
        return health_service.check_readiness(db, redis_client)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Service dependency not ready: {exc}",
        ) from exc
