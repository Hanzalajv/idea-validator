"""Business logic layer for the Gateway service."""

from services.gateway.src.services.auth_service import (
    AuthResult,
    create_access_token,
    decode_access_token,
    hash_password,
    login_user,
    register_user,
    verify_password,
)
from services.gateway.src.services.exceptions import (
    ConflictError,
    ForbiddenError,
    GatewayError,
    NotFoundError,
    UnauthorizedError,
)
from services.gateway.src.services.health_service import check_readiness
from services.gateway.src.services.idea_service import (
    compare_ideas,
    get_idea_versions,
    list_ideas,
)
from services.gateway.src.services.profile_service import get_profile, upsert_profile

__all__ = [
    "AuthResult",
    "ConflictError",
    "ForbiddenError",
    "GatewayError",
    "NotFoundError",
    "UnauthorizedError",
    "check_readiness",
    "compare_ideas",
    "create_access_token",
    "decode_access_token",
    "get_idea_versions",
    "get_profile",
    "hash_password",
    "list_ideas",
    "login_user",
    "register_user",
    "upsert_profile",
    "verify_password",
]
