"""Environment configuration for Module M12 (Critic & Guardrails)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    agentops_url: str
    rubrics_dir: Path

    @classmethod
    def from_env(cls) -> Settings:
        """Load Critic settings from environment variables."""
        raw_rubrics_dir = os.getenv("RUBRICS_DIR", "./rubrics").strip() or "./rubrics"
        return cls(
            agentops_url=os.getenv("AGENTOPS_URL", "").strip(),
            rubrics_dir=Path(raw_rubrics_dir),
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Settings."""
    return Settings.from_env()
