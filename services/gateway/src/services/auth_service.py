"""Authentication business logic: bcrypt hashing and PyJWT token management."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from services.gateway.src.config import Settings
from services.gateway.src.repositories import user_repo
from services.gateway.src.services.exceptions import ConflictError, UnauthorizedError


@dataclass(frozen=True)
class AuthResult:
    """Issued JWT and user identifier returned after registration or login."""

    access_token: str
    user_id: str
    token_type: str = "bearer"


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: str, email: str, settings: Settings) -> str:
    """Create a signed JWT containing subject user_id and expiration."""
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Decode and validate a JWT access token, returning the user UUID."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except InvalidTokenError as exc:
        raise UnauthorizedError("Invalid or expired authentication token.") from exc

    sub = payload.get("sub")
    if not isinstance(sub, str):
        raise UnauthorizedError("Token subject claim is missing.")
    try:
        return uuid.UUID(sub)
    except ValueError as exc:
        raise UnauthorizedError("Token subject claim is malformed.") from exc


def register_user(
    db: Session, email: str, password: str, settings: Settings
) -> AuthResult:
    """Register a new user account, rejecting duplicate emails with ConflictError."""
    normalized_email = email.strip().lower()
    if user_repo.get_by_email(db, normalized_email) is not None:
        raise ConflictError(f"Email '{normalized_email}' is already registered.")

    pw_hash = hash_password(password)
    user = user_repo.create_user(db, normalized_email, pw_hash)
    user_id_str = str(user.id)
    token = create_access_token(user_id_str, user.email, settings)
    return AuthResult(access_token=token, user_id=user_id_str)


def login_user(
    db: Session, email: str, password: str, settings: Settings
) -> AuthResult:
    """Authenticate an existing user and issue a JWT access token."""
    normalized_email = email.strip().lower()
    user = user_repo.get_by_email(db, normalized_email)
    if user is None or not verify_password(password, user.password_hash):
        raise UnauthorizedError("Invalid email or password.")

    user_id_str = str(user.id)
    token = create_access_token(user_id_str, user.email, settings)
    return AuthResult(access_token=token, user_id=user_id_str)
