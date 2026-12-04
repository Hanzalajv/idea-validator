"""Environment configuration for Module M3 (Orchestrator)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    kb_url: str
    analyst_url: str
    verdict_url: str
    critic_url: str
    agentops_url: str
    scorer_url: str
    database_url: str
    redis_url: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    default_run_budget_usd: float
    rubrics_dir: Path
    http_timeout_seconds: float
    cors_origins: tuple[str, ...] = ("*",)

    @classmethod
    def from_env(cls) -> Settings:
        """Load Orchestrator settings from environment variables."""
        raw_rubrics = os.getenv("RUBRICS_DIR", "./rubrics").strip() or "./rubrics"
        raw_origins = os.getenv("CORS_ORIGINS", "*")
        origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip()) or ("*",)
        return cls(
            kb_url=os.getenv("KB_URL", "").strip(),
            analyst_url=os.getenv("ANALYST_URL", "").strip(),
            verdict_url=os.getenv("VERDICT_URL", "").strip(),
            critic_url=os.getenv("CRITIC_URL", "").strip(),
            agentops_url=os.getenv("AGENTOPS_URL", "").strip(),
            scorer_url=os.getenv("SCORER_URL", "").strip(),
            database_url=os.getenv("DATABASE_URL", "").strip(),
            redis_url=os.getenv("REDIS_URL", "").strip(),
            llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
            llm_base_url=os.getenv("LLM_BASE_URL", "").strip(),
            llm_model=os.getenv("LLM_MODEL", "").strip(),
            default_run_budget_usd=float(
                os.getenv("DEFAULT_RUN_BUDGET_USD", "0.50")
            ),
            rubrics_dir=Path(raw_rubrics),
            http_timeout_seconds=float(os.getenv("ORCHESTRATOR_TIMEOUT_SECONDS", "15.0")),
            cors_origins=origins,
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Orchestrator Settings."""
    return Settings.from_env()
