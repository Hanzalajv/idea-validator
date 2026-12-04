"""Environment configuration for Module M4 (Tools Service)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    fetch_timeout_seconds: float = 8.0
    fetch_max_bytes: int = 200_000
    max_excerpt_chars: int = 8_000
    rate_limit_rps: float = 1.0

    @classmethod
    def from_env(cls) -> Settings:
        """Load fetch limits and per-domain request rate from the environment."""
        settings = cls(
            fetch_timeout_seconds=float(os.getenv("FETCH_TIMEOUT_SECONDS", "8.0")),
            fetch_max_bytes=int(os.getenv("FETCH_MAX_BYTES", "200000")),
            rate_limit_rps=float(os.getenv("SCOUT_RATE_LIMIT_RPS", "1.0")),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Reject invalid operational limits."""
        if self.fetch_timeout_seconds <= 0.0:
            raise ValueError("FETCH_TIMEOUT_SECONDS must be greater than zero")
        if self.fetch_max_bytes <= 0:
            raise ValueError("FETCH_MAX_BYTES must be greater than zero")
        if self.max_excerpt_chars <= 0:
            raise ValueError("max_excerpt_chars must be greater than zero")
        if self.rate_limit_rps <= 0.0:
            raise ValueError("SCOUT_RATE_LIMIT_RPS must be greater than zero")
