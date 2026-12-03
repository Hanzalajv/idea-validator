"""HTTP routing layer for the Gateway service."""

from services.gateway.src.routes.auth import router as auth_router
from services.gateway.src.routes.health import router as health_router
from services.gateway.src.routes.ideas import router as ideas_router
from services.gateway.src.routes.profile import router as profile_router

__all__ = [
    "auth_router",
    "health_router",
    "ideas_router",
    "profile_router",
]
