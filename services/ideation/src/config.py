"""Environment configuration for Module M8 (Idea Generator Agents)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    llm_api_key: str
    llm_base_url: str
    llm_model: str
    kb_url: str
    analyst_url: str
    critic_url: str
    agentops_url: str
    rubrics_dir: Path
    http_timeout_seconds: float

    @classmethod
    def from_env(cls) -> Settings:
        """Load Ideation settings from environment variables."""
        raw_rubrics = os.getenv("RUBRICS_DIR", "./rubrics").strip() or "./rubrics"
        return cls(
            llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
            llm_base_url=os.getenv("LLM_BASE_URL", "").strip(),
            llm_model=os.getenv("LLM_MODEL", "").strip(),
            kb_url=os.getenv("KB_URL", "").strip(),
            analyst_url=os.getenv("ANALYST_URL", "").strip(),
            critic_url=os.getenv("CRITIC_URL", "").strip(),
            agentops_url=os.getenv("AGENTOPS_URL", "").strip(),
            rubrics_dir=Path(raw_rubrics),
            http_timeout_seconds=float(os.getenv("IDEATION_TIMEOUT_SECONDS", "20.0")),
        )


def get_settings() -> Settings:
    """Return current Ideation settings from environment variables."""
    return Settings.from_env()
