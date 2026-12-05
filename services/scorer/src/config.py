"""Environment configuration for Module M10 (Scoring Model Server)."""

from __future__ import annotations

import importlib.util
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv(override=False)

logger = logging.getLogger(__name__)

ScorerBackendKind = Literal["local_lora", "local_llama", "hosted"]
DEFAULT_LORA_ADAPTER_DIR = Path("models/scorer-qwen2.5-1.5b-lora/adapter")
DEFAULT_LORA_BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"


def lora_weights_available(adapter_dir: Path) -> bool:
    """Return True if PEFT LoRA adapter config and weights exist on disk."""
    has_config = (adapter_dir / "adapter_config.json").is_file()
    has_weights = (adapter_dir / "adapter_model.safetensors").is_file() or (
        adapter_dir / "adapter_model.bin"
    ).is_file()
    return has_config and has_weights


def ml_runtime_available() -> bool:
    """Return True if torch, transformers, and peft are installed."""
    return all(
        importlib.util.find_spec(pkg) is not None
        for pkg in ("torch", "transformers", "peft")
    )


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
    scorer_backend: ScorerBackendKind = "local_llama"
    lora_adapter_dir: Path = DEFAULT_LORA_ADAPTER_DIR
    lora_base_model: str = DEFAULT_LORA_BASE_MODEL
    lora_max_new_tokens: int = 384

    @classmethod
    def from_env(cls) -> Settings:
        """Load Scorer settings from environment variables."""
        raw_rubrics = os.getenv("RUBRICS_DIR", "./rubrics").strip() or "./rubrics"
        local_url = (
            os.getenv("LOCAL_SCORER_URL", "").strip()
            or os.getenv("LLAMA_SERVER_URL", "").strip()
        )
        raw_adapter_dir = (
            os.getenv("LORA_ADAPTER_DIR", "").strip() or str(DEFAULT_LORA_ADAPTER_DIR)
        )
        lora_adapter_dir = Path(raw_adapter_dir)
        lora_base_model = (
            os.getenv("LORA_BASE_MODEL", "").strip() or DEFAULT_LORA_BASE_MODEL
        )
        lora_max_new_tokens = int(os.getenv("LORA_MAX_NEW_TOKENS", "384"))

        raw_backend = os.getenv("SCORER_BACKEND", "").strip().lower()
        raw_flag = os.getenv("USE_LOCAL_SCORER", "").strip().lower()

        if raw_backend == "hosted":
            scorer_backend: ScorerBackendKind = "hosted"
            use_local = False
        elif raw_backend == "local_lora":
            scorer_backend = "local_lora"
            use_local = True
        elif raw_backend == "local_llama":
            scorer_backend = "local_llama"
            use_local = bool(local_url)
        elif raw_backend:
            logger.warning(
                "Unknown SCORER_BACKEND=%r; defaulting gracefully to hosted backend.",
                raw_backend,
            )
            scorer_backend = "hosted"
            use_local = False
        elif raw_flag in {"false", "0", "no"}:
            scorer_backend = "hosted"
            use_local = False
        elif raw_flag in {"true", "1", "yes"}:
            if local_url:
                scorer_backend = "local_llama"
                use_local = True
            elif lora_weights_available(lora_adapter_dir) and ml_runtime_available():
                scorer_backend = "local_lora"
                use_local = True
            else:
                scorer_backend = "hosted"
                use_local = False
        elif local_url:
            scorer_backend = "local_llama"
            use_local = True
        elif lora_weights_available(lora_adapter_dir) and ml_runtime_available():
            scorer_backend = "local_lora"
            use_local = True
        else:
            scorer_backend = "hosted"
            use_local = False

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
            scorer_backend=scorer_backend,
            lora_adapter_dir=lora_adapter_dir,
            lora_base_model=lora_base_model,
            lora_max_new_tokens=lora_max_new_tokens,
        )


def get_settings() -> Settings:
    """FastAPI dependency returning current Scorer settings."""
    return Settings.from_env()
