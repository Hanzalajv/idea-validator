"""Shared Scorer / OpenAI-compatible LLM adapter with 1-retry JSON validation and tracing."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from libs.schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    ScoreRequest,
    StudentProfile,
)
from services.validators.src.config import Settings


class ScorerParseError(RuntimeError):
    """Raised when scorer output remains invalid JSON/schema after one retry."""


@dataclass(frozen=True)
class LLMCompletion:
    """Raw completion payload and token/cost accounting returned by an LLMClient."""

    content: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    model: str = "unknown"


@dataclass(frozen=True)
class ScorerCallMeta:
    """Telemetry captured for M13 AgenticOps tracing."""

    dimension: DimensionName
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    retries: int
    model: str
    backend: str


@dataclass(frozen=True)
class ScorerResult:
    """Validated DimensionScore paired with execution trace metadata."""

    score: DimensionScore
    meta: ScorerCallMeta


class LLMClient(Protocol):
    """Injectable async LLM client interface."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> LLMCompletion: ...


class ScorerClient(Protocol):
    """Injectable async scorer client interface used by all M9 validation agents."""

    async def score(
        self,
        *,
        dimension: DimensionName,
        rubric: dict[str, Any],
        idea: str | dict[str, Any],
        profile: StudentProfile,
        evidence: list[EvidenceItem],
        features: dict[str, float | int | str],
    ) -> ScorerResult: ...


def _retry_delay_seconds(resp: httpx.Response, attempt: int) -> float:
    raw_after = resp.headers.get("Retry-After", "").strip()
    if raw_after:
        try:
            return min(max(float(raw_after), 0.5), 15.0)
        except ValueError:
            pass
    return float(min(1.5 * (2**attempt), 15.0))


class OpenAICompatibleLLMClient:
    """Calls an OpenAI-compatible /chat/completions endpoint with strict JSON mode."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 45.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._timeout = max(timeout_seconds, 20.0)
        self._http_client = http_client
        self._semaphore = asyncio.Semaphore(2)

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> LLMCompletion:
        if not self._base_url or not self._api_key or not model:
            raise RuntimeError(
                "LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL must be configured."
            )

        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        data: dict[str, Any] = {}
        async with self._semaphore:
            for retry_idx in range(5):
                try:
                    if self._http_client is not None:
                        resp = await self._http_client.post(
                            url, headers=headers, json=payload
                        )
                    else:
                        async with httpx.AsyncClient(timeout=self._timeout) as client:
                            resp = await client.post(url, headers=headers, json=payload)
                except (httpx.TimeoutException, httpx.TransportError):
                    if retry_idx < 4:
                        await asyncio.sleep(min(1.5 * (2**retry_idx), 15.0))
                        continue
                    raise
                if resp.status_code in {429, 500, 502, 503, 504} and retry_idx < 4:
                    if resp.status_code == 429 and (
                        "free_tier_requests" in resp.text or "PerDay" in resp.text
                    ):
                        resp.raise_for_status()
                    await asyncio.sleep(_retry_delay_seconds(resp, retry_idx))
                    continue
                resp.raise_for_status()
                data = resp.json()
                break

        content = str(data["choices"][0]["message"]["content"])
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens", 0))
        tokens_out = int(usage.get("completion_tokens", 0))
        # Conservative estimate if provider omits cost header.
        cost_usd = round((tokens_in * 0.15 + tokens_out * 0.60) / 1_000_000, 8)
        return LLMCompletion(
            content=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            model=str(data.get("model", model)),
        )


def _strip_json_fences(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    if "{" in stripped and "}" in stripped and not stripped.startswith("{"):
        start = stripped.find("{")
        end = stripped.rfind("}")
        if end > start:
            return stripped[start : end + 1].strip()
    return stripped


def _parse_dimension_score(
    raw_content: str,
    *,
    dimension: DimensionName,
    rubric_version: str,
    features: dict[str, float | int | str],
    default_model: str,
    valid_evidence_ids: set[str],
) -> DimensionScore:
    cleaned = _strip_json_fences(raw_content)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Scorer output JSON must be an object.")
    if isinstance(parsed.get("score"), dict):
        parsed = parsed["score"]

    parsed["dimension"] = dimension
    raw_rv = parsed.get("rubric_version")
    parsed["rubric_version"] = (
        raw_rv
        if isinstance(raw_rv, str) and raw_rv.strip() and not raw_rv.strip().isdigit()
        else rubric_version
    )
    raw_model = parsed.get("model")
    parsed["model"] = (
        raw_model.strip()
        if isinstance(raw_model, str) and raw_model.strip()
        else default_model
    )
    raw_features = parsed.get("features")
    if isinstance(raw_features, dict) and raw_features:
        parsed["features"] = {
            str(k): (
                v
                if isinstance(v, (int, float, str)) and not isinstance(v, bool)
                else str(v)
            )
            for k, v in raw_features.items()
        }
    else:
        parsed["features"] = features

    raw_ids = parsed.get("evidence_ids")
    if isinstance(raw_ids, list):
        parsed["evidence_ids"] = [
            str(ev_id) for ev_id in raw_ids if str(ev_id) in valid_evidence_ids
        ]
    else:
        parsed["evidence_ids"] = []

    if not isinstance(parsed.get("reason"), str):
        parsed["reason"] = str(parsed.get("reason") or "")

    return DimensionScore.model_validate(parsed)


class AdaptiveScorerClient:
    """Scorer client trying M10 SCORER_URL first, falling back to OpenAI-compatible LLM."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        llm_client: LLMClient | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or Settings.from_env()
        self._http_client = http_client
        self._llm_client: LLMClient = llm_client or OpenAICompatibleLLMClient(
            base_url=self._settings.llm_base_url,
            api_key=self._settings.llm_api_key,
            timeout_seconds=self._settings.scorer_timeout_seconds,
            http_client=http_client,
        )

    async def _call_container(self, req: ScoreRequest) -> str | None:
        scorer_url = self._settings.scorer_url.rstrip("/")
        if not scorer_url:
            return None
        endpoint = f"{scorer_url}/score"
        payload = req.model_dump(mode="json")
        try:
            if self._http_client is not None:
                resp = await self._http_client.post(endpoint, json=payload)
                resp.raise_for_status()
                return resp.text
            async with httpx.AsyncClient(
                timeout=self._settings.scorer_timeout_seconds
            ) as client:
                resp = await client.post(endpoint, json=payload)
                resp.raise_for_status()
                return resp.text
        except (httpx.HTTPError, OSError):
            return None

    async def score(
        self,
        *,
        dimension: DimensionName,
        rubric: dict[str, Any],
        idea: str | dict[str, Any],
        profile: StudentProfile,
        evidence: list[EvidenceItem],
        features: dict[str, float | int | str],
    ) -> ScorerResult:
        started = time.perf_counter()
        rubric_version = f"{dimension}@v{rubric.get('version', 1)}"
        valid_evidence_ids = {item.evidence_id for item in evidence}
        score_req = ScoreRequest(
            rubric={**rubric, "computed_features": features},
            idea=idea,
            profile=profile,
            evidence=evidence,
        )

        system_prompt = (
            "You are a strict rubric scoring agent. Return ONLY valid JSON matching "
            f"DimensionScore with fields: dimension ('{dimension}'), score (0..5), "
            "confidence (0..1), evidence_ids (subset of provided evidence_ids), "
            f"features, reason, rubric_version (string '{rubric_version}'), model."
        )
        user_prompt = json.dumps(score_req.model_dump(mode="json"), sort_keys=True)

        retries = 0
        total_tokens_in = 0
        total_tokens_out = 0
        total_cost = 0.0
        used_model = self._settings.llm_model or "scorer-m10"
        backend = "llm_fallback"
        last_error: Exception | None = None

        for attempt in range(2):
            raw_text: str | None = None
            if attempt == 0:
                raw_text = await self._call_container(score_req)
                if raw_text is not None:
                    backend = "m10_container"

            if raw_text is None:
                backend = "llm_fallback"
                completion = await self._llm_client.complete_json(
                    system_prompt=system_prompt,
                    user_prompt=(
                        user_prompt
                        if attempt == 0
                        else f"{user_prompt}\n\nPrevious output was invalid JSON/schema. "
                        "Return ONLY valid JSON."
                    ),
                    model=self._settings.llm_model or "default-llm",
                )
                raw_text = completion.content
                total_tokens_in += completion.tokens_in
                total_tokens_out += completion.tokens_out
                total_cost += completion.cost_usd
                used_model = completion.model

            try:
                dim_score = _parse_dimension_score(
                    raw_text,
                    dimension=dimension,
                    rubric_version=rubric_version,
                    features=features,
                    default_model=used_model,
                    valid_evidence_ids=valid_evidence_ids,
                )
                latency_ms = int((time.perf_counter() - started) * 1000)
                return ScorerResult(
                    score=dim_score,
                    meta=ScorerCallMeta(
                        dimension=dimension,
                        tokens_in=total_tokens_in,
                        tokens_out=total_tokens_out,
                        cost_usd=round(total_cost, 8),
                        latency_ms=latency_ms,
                        retries=retries,
                        model=dim_score.model,
                        backend=backend,
                    ),
                )
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = exc
                if attempt == 0:
                    retries += 1
                    continue

        raise ScorerParseError(
            f"Failed to parse valid DimensionScore for '{dimension}' after retry: {last_error}"
        )
