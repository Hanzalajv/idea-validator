"""Environment configuration for Module M5 (Platform Scouts)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings and optional credentials for platform connectors."""

    fetch_timeout_seconds: float = 8.0
    fetch_max_bytes: int = 200_000
    rate_limit_rps: float = 1.0
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = "idea-validator-scouts/0.1"
    github_token: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        """Load fetch limits, platform rate, and credentials from environment."""
        settings = cls(
            fetch_timeout_seconds=float(os.getenv("FETCH_TIMEOUT_SECONDS", "8.0")),
            fetch_max_bytes=int(os.getenv("FETCH_MAX_BYTES", "200000")),
            rate_limit_rps=float(os.getenv("SCOUT_RATE_LIMIT_RPS", "1.0")),
            reddit_client_id=os.getenv("REDDIT_CLIENT_ID", "").strip(),
            reddit_client_secret=os.getenv("REDDIT_CLIENT_SECRET", "").strip(),
            reddit_user_agent=os.getenv(
                "REDDIT_USER_AGENT", "idea-validator-scouts/0.1"
            ).strip(),
            github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Reject invalid operational limits or incomplete Reddit credentials."""
        if self.fetch_timeout_seconds <= 0.0:
            raise ValueError("FETCH_TIMEOUT_SECONDS must be greater than zero")
        if self.fetch_max_bytes <= 0:
            raise ValueError("FETCH_MAX_BYTES must be greater than zero")
        if self.rate_limit_rps <= 0.0:
            raise ValueError("SCOUT_RATE_LIMIT_RPS must be greater than zero")
        if bool(self.reddit_client_id) != bool(self.reddit_client_secret):
            raise ValueError("REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET must be set together")
