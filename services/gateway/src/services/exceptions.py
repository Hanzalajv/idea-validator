"""Domain exceptions for the Gateway service layer."""

from __future__ import annotations


class GatewayError(Exception):
    """Base exception for gateway domain errors."""


class ConflictError(GatewayError):
    """Raised when attempting to create a duplicate unique resource."""


class UnauthorizedError(GatewayError):
    """Raised when authentication credentials or token are invalid."""


class ForbiddenError(GatewayError):
    """Raised when an authenticated user does not own the requested resource."""


class NotFoundError(GatewayError):
    """Raised when a requested resource does not exist."""
