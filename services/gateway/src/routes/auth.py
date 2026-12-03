"""Authentication routes for user registration and login."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.gateway.src.config import Settings, get_settings
from services.gateway.src.routes.deps import get_db, rate_limit_public
from services.gateway.src.routes.schemas import AuthRequest, AuthResponse
from services.gateway.src.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit_public)],
)
def register(
    body: AuthRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    """Register a new user account and issue a JWT."""
    result = auth_service.register_user(db, body.email, body.password, settings)
    return AuthResponse(
        access_token=result.access_token,
        token_type=result.token_type,
        user_id=result.user_id,
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit_public)],
)
def login(
    body: AuthRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthResponse:
    """Authenticate an existing user and issue a JWT."""
    result = auth_service.login_user(db, body.email, body.password, settings)
    return AuthResponse(
        access_token=result.access_token,
        token_type=result.token_type,
        user_id=result.user_id,
    )
