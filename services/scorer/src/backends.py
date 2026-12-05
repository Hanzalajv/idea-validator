"""Injectable local llama.cpp, hosted fallback LLM, and AgentOps trace clients."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from libs.schemas import TraceRecord
from services.scorer.src.config import (
    DEFAULT_LORA_ADAPTER_DIR,
    DEFAULT_LORA_BASE_MODEL,
    Settings,
    lora_weights_available,
    ml_runtime_available,
)


class BackendError(RuntimeError):
    """Raised when an LLM backend fails due to timeout, HTTP, or configuration error."""


@dataclass(frozen=True)
class LLMChatCompletion:
    """Raw completion output and usage telemetry from a scoring backend."""

    content: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    model: str = "unknown"


class ScoringBackendClient(Protocol):
    """Injectable async interface for local and hosted scoring backends."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion: ...

    async def is_healthy(self) -> bool: ...


class TraceReporterProtocol(Protocol):
    """Best-effort trace reporter interface for M13 AgenticOps."""

    async def emit(self, record: TraceRecord) -> bool: ...


class LocalLlamaClient:
    """Client for a local llama.cpp OpenAI-compatible server."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        timeout_seconds: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._model_name = model_name.strip() or "local-scorer"
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def is_healthy(self) -> bool:
        if not self._base_url:
            return False
        url = f"{self._base_url}/health"
        try:
            if self._http_client is not None:
                resp = await self._http_client.get(url, timeout=self._timeout)
                return resp.status_code == 200
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.get(url)
                return resp.status_code == 200
        except (httpx.HTTPError, OSError):
            return False

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion:
        if not self._base_url:
            raise BackendError("LLAMA_SERVER_URL is not configured.")
        url = f"{self._base_url}/v1/chat/completions"
        payload: dict[str, Any] = {
            "model": self._model_name,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    url, json=payload, timeout=self._timeout
                )
                resp.raise_for_status()
                data = resp.json()
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
        except (httpx.HTTPError, OSError) as exc:
            raise BackendError(f"Local llama server request failed: {exc}") from exc

        usage = data.get("usage") or {}
        return LLMChatCompletion(
            content=str(data["choices"][0]["message"]["content"]),
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
            cost_usd=0.0,
            model=str(data.get("model", self._model_name)),
        )


class LocalLoraClient:
    """Lazy-loading local PEFT LoRA adapter backend for Qwen2.5-1.5B-Instruct."""

    def __init__(
        self,
        *,
        adapter_dir: Path | str = DEFAULT_LORA_ADAPTER_DIR,
        base_model: str = DEFAULT_LORA_BASE_MODEL,
        model_name: str = "scorer-qwen2.5-1.5b-lora",
        max_new_tokens: int = 384,
    ) -> None:
        self._adapter_dir = Path(adapter_dir)
        self._base_model = base_model.strip() or DEFAULT_LORA_BASE_MODEL
        self._model_name = model_name.strip() or "scorer-qwen2.5-1.5b-lora"
        self._max_new_tokens = max(max_new_tokens, 64)
        self._lock = threading.Lock()
        self._model: Any = None
        self._tokenizer: Any = None

    async def is_healthy(self) -> bool:
        return lora_weights_available(self._adapter_dir) and ml_runtime_available()

    def _resolve_base_model(self) -> str:
        config_path = self._adapter_dir / "adapter_config.json"
        if config_path.is_file():
            try:
                cfg = json.loads(config_path.read_text(encoding="utf-8"))
                base_name = cfg.get("base_model_name_or_path")
                if isinstance(base_name, str) and base_name.strip():
                    return base_name.strip()
            except (OSError, ValueError):
                pass
        return self._base_model

    def _ensure_loaded(self) -> tuple[Any, Any]:
        with self._lock:
            if self._model is not None and self._tokenizer is not None:
                return self._model, self._tokenizer

            if not lora_weights_available(self._adapter_dir):
                raise BackendError(
                    f"LoRA adapter weights not found at '{self._adapter_dir}'."
                )

            try:
                import torch
                from peft import PeftModel
                from transformers import AutoModelForCausalLM, AutoTokenizer
            except ImportError as exc:
                raise BackendError(
                    "Local LoRA inference requires torch, transformers, and peft."
                ) from exc

            base_name = self._resolve_base_model()
            try:
                tokenizer = AutoTokenizer.from_pretrained(str(self._adapter_dir))
            except Exception:
                tokenizer = AutoTokenizer.from_pretrained(base_name)
            if tokenizer.pad_token is None and tokenizer.eos_token is not None:
                tokenizer.pad_token = tokenizer.eos_token

            dtype = (
                torch.bfloat16
                if torch.cuda.is_available() and torch.cuda.is_bf16_supported()
                else (torch.float16 if torch.cuda.is_available() else torch.float32)
            )
            base_model = AutoModelForCausalLM.from_pretrained(
                base_name,
                torch_dtype=dtype,
                device_map="auto" if torch.cuda.is_available() else None,
            )
            peft_model = PeftModel.from_pretrained(base_model, str(self._adapter_dir))
            peft_model.eval()
            self._model = peft_model
            self._tokenizer = tokenizer
            return peft_model, tokenizer

    def _generate_sync(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion:
        model, tokenizer = self._ensure_loaded()
        import torch

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        rendered = tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        encoded = tokenizer(rendered, return_tensors="pt")
        device = next(model.parameters()).device
        encoded = {k: v.to(device) for k, v in encoded.items()}
        input_len = int(encoded["input_ids"].shape[1])

        with torch.inference_mode():
            output_ids = model.generate(
                **encoded,
                max_new_tokens=self._max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
            )
        generated_ids = output_ids[0][input_len:]
        content = str(tokenizer.decode(generated_ids, skip_special_tokens=True)).strip()
        return LLMChatCompletion(
            content=content,
            tokens_in=input_len,
            tokens_out=int(generated_ids.shape[0]),
            cost_usd=0.0,
            model=self._model_name,
        )

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion:
        try:
            return await asyncio.to_thread(
                self._generate_sync,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except BackendError:
            raise
        except Exception as exc:
            raise BackendError(f"Local LoRA inference failed: {exc}") from exc


class HostedFallbackClient:
    """OpenAI-compatible hosted LLM fallback when local scoring fails."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        timeout_seconds: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._model_name = model_name.strip()
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def is_healthy(self) -> bool:
        return bool(self._base_url and self._api_key and self._model_name)

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion:
        if not (self._base_url and self._api_key and self._model_name):
            raise BackendError(
                "LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL must be set for fallback."
            )
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._model_name,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            for retry_idx in range(3):
                if self._http_client is not None:
                    resp = await self._http_client.post(
                        url, headers=headers, json=payload, timeout=self._timeout
                    )
                else:
                    async with httpx.AsyncClient(timeout=self._timeout) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code in {429, 500, 502, 503, 504} and retry_idx < 2:
                    await asyncio.sleep(0.8 * (retry_idx + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                break
        except (httpx.HTTPError, OSError) as exc:
            raise BackendError(f"Hosted fallback request failed: {exc}") from exc

        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens", 0))
        tokens_out = int(usage.get("completion_tokens", 0))
        cost_usd = round((tokens_in * 0.15 + tokens_out * 0.60) / 1_000_000, 8)
        return LLMChatCompletion(
            content=str(data["choices"][0]["message"]["content"]),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            model=str(data.get("model", self._model_name)),
        )


class TraceReporter:
    """Best-effort AgentOps POST /trace reporter."""

    def __init__(
        self,
        *,
        agentops_url: str,
        timeout_seconds: float = 5.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._agentops_url = agentops_url.rstrip("/")
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def emit(self, record: TraceRecord) -> bool:
        if not self._agentops_url:
            return False
        url = f"{self._agentops_url}/trace"
        payload = record.model_dump(mode="json")
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    url, json=payload, timeout=self._timeout
                )
                return resp.status_code < 400
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(url, json=payload)
                return resp.status_code < 400
        except (httpx.HTTPError, OSError):
            return False


@dataclass
class ScorerBackends:
    """Container holding local, fallback, and trace clients."""

    local: ScoringBackendClient
    fallback: ScoringBackendClient
    tracer: TraceReporterProtocol

    @classmethod
    def from_settings(cls, settings: Settings) -> ScorerBackends:
        """Instantiate local and hosted backends from environment-based Settings."""
        local: ScoringBackendClient
        if settings.scorer_backend == "local_lora":
            local = LocalLoraClient(
                adapter_dir=settings.lora_adapter_dir,
                base_model=settings.lora_base_model,
                model_name=settings.local_model_name or "scorer-qwen2.5-1.5b-lora",
                max_new_tokens=settings.lora_max_new_tokens,
            )
        else:
            local = LocalLlamaClient(
                base_url=settings.llama_server_url,
                model_name=settings.local_model_name,
                timeout_seconds=settings.timeout_seconds,
            )
        return cls(
            local=local,
            fallback=HostedFallbackClient(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model_name=settings.llm_model,
                timeout_seconds=settings.timeout_seconds,
            ),
            tracer=TraceReporter(agentops_url=settings.agentops_url),
        )
