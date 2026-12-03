"""FastAPI dependencies for DB sessions, Redis clients, auth, and rate limiting."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from libs.db.session import SessionLocal
from services.gateway.src.cache import (
    FixedWindowRateLimiter,
    RedisLike,
    create_redis_client,
)
from services.gateway.src.config import Settings, get_settings
from services.gateway.src.services.auth_service import decode_access_token
from services.gateway.src.services.exceptions import UnauthorizedError

_bearer_scheme = HTTPBearer(auto_error=False)


def get_db(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy Session bound to DATABASE_URL."""
    db = SessionLocal(url=settings.database_url or None)
    try:
        yield db
    finally:
        db.close()


def get_redis(
    settings: Annotated[Settings, Depends(get_settings)],
) -> RedisLike:
    """Return a Redis client configured from REDIS_URL."""
    return create_redis_client(settings.redis_url)


def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> uuid.UUID:
    """Validate Bearer JWT and return the authenticated user's UUID."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing Bearer authentication token.")
    return decode_access_token(credentials.credentials, settings)


def rate_limit_public(
    request: Request,
    redis_client: Annotated[RedisLike, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Apply a Redis fixed-window rate limit to public routes."""
    client_ip = request.client.host if request.client is not None else "unknown"
    identifier = f"{request.url.path}:{client_ip}"
    limiter = FixedWindowRateLimiter(
        redis_client,
        max_requests=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not limiter.is_allowed(identifier):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please try again later.",
        )
