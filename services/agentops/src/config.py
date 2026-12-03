"""Environment configuration for Module M13 (AgenticOps)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    database_url: str
    traces_dir: Path

    @classmethod
    def from_env(cls) -> Settings:
        """Load AgentOps settings from environment variables."""
        raw_dir = os.getenv("TRACES_DIR", "./traces").strip() or "./traces"
        return cls(
            database_url=os.getenv("DATABASE_URL", "").strip(),
            traces_dir=Path(raw_dir),
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Settings."""
    return Settings.from_env()


def ensure_traces_dir(traces_dir: Path) -> Path:
    """Create TRACES_DIR if missing and return the resolved directory."""
    traces_dir.mkdir(parents=True, exist_ok=True)
    return traces_dir
