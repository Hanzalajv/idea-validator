"""Environment configuration for Module M10 (Scoring Model Server)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    llama_server_url: str
    local_model_name: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    agentops_url: str
    kb_url: str
    rubrics_dir: Path
    timeout_seconds: float
    use_local_scorer: bool = True

    @classmethod
    def from_env(cls) -> Settings:
        """Load Scorer settings from environment variables."""
        raw_rubrics = os.getenv("RUBRICS_DIR", "./rubrics").strip() or "./rubrics"
        local_url = (
            os.getenv("LOCAL_SCORER_URL", "").strip()
            or os.getenv("LLAMA_SERVER_URL", "").strip()
        )
        raw_flag = os.getenv("USE_LOCAL_SCORER", "").strip().lower()
        if raw_flag in {"true", "1", "yes"}:
            use_local = bool(local_url)
        elif raw_flag in {"false", "0", "no"}:
            use_local = False
        else:
            use_local = bool(local_url)
        return cls(
            llama_server_url=local_url,
            local_model_name=os.getenv("LOCAL_MODEL_NAME", "").strip(),
            llm_base_url=os.getenv("LLM_BASE_URL", "").strip(),
            llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
            llm_model=os.getenv("LLM_MODEL", "").strip(),
            agentops_url=os.getenv("AGENTOPS_URL", "").strip(),
            kb_url=os.getenv("KB_URL", "").strip(),
            rubrics_dir=Path(raw_rubrics),
            timeout_seconds=float(os.getenv("SCORER_TIMEOUT_SECONDS", "20.0")),
            use_local_scorer=use_local,
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Scorer settings."""
    return Settings.from_env()
