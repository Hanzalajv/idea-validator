"""Pydantic models and injectable async client interfaces for M8 Ideation."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from libs.schemas import ClaimCheckRequest, ClaimCheckResponse, DimensionName


class NicheGap(BaseModel):
    """Market niche and identified gaps produced by M7 Analyst."""

    model_config = ConfigDict(extra="forbid")

    niche_id: str
    name: str
    trend_label: str = "rising"
    gaps: list[str] = Field(default_factory=list)


class CandidateIdea(BaseModel):
    """Candidate project idea generated and enriched during Discover."""

    model_config = ConfigDict(extra="forbid")

    idea_id: str
    title: str
    summary: str
    target_user: str
    niche: str
    evidence_ids: list[str] = Field(default_factory=list)
    gaps_addressed: list[str] = Field(default_factory=list)
    complaints: list[str] = Field(default_factory=list)
    missing_features: list[str] = Field(default_factory=list)


class SkepticObjection(BaseModel):
    """Skeptic counter-argument against an idea or dimension score."""

    model_config = ConfigDict(extra="forbid")

    idea_id: str
    dimension: DimensionName | None = None
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)


class DebateRoundLog(BaseModel):
    """Audit log for one round of the bounded Discover debate loop."""

    round_num: int
    objections_count: int
    accepted_objections: int
    rejected_objections: int
    dropped_idea_ids: list[str]
    surviving_idea_ids: list[str]


class DroppedCandidate(BaseModel):
    """Candidate rejected during Discover debate along with Skeptic/Critic rationale."""

    idea_id: str
    title: str
    summary: str
    description: str
    round: int
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)


class DebateResult(BaseModel):
    """Outcome of the bounded Discover debate loop."""

    rounds_executed: int
    surviving_ideas: list[CandidateIdea]
    dropped_ideas: list[CandidateIdea]
    dropped_candidates: list[DroppedCandidate] = Field(default_factory=list)
    dropped_count: int = 0
    history: list[DebateRoundLog]


class IdeationLLMClient(Protocol):
    """Injectable async LLM client returning JSON strings."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str: ...


class CriticClient(Protocol):
    """Injectable async client for M12 Critic POST /check."""

    async def check_claims(
        self, request: ClaimCheckRequest
    ) -> ClaimCheckResponse: ...


_STRICT_JSON_REMINDER = (
    "Return ONLY valid RFC 8259 JSON with double-quoted keys and no trailing commas."
)
_DEFAULT_MAX_TOKENS = 4096
_DEFAULT_JSON_RETRIES = 2


def extract_json_block(raw: str) -> str:
    """Strip markdown code fences and extract the outermost {...} or [...] block."""
    text = raw.strip()
    fence_match = re.search(
        r"```(?:[a-zA-Z0-9_-]+)?\s*\n?([\s\S]*?)```",
        text,
    )
    if fence_match is not None:
        text = fence_match.group(1).strip()
    elif text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    obj_start = text.find("{")
    arr_start = text.find("[")
    candidates = [idx for idx in (obj_start, arr_start) if idx != -1]
    if not candidates:
        return text

    start = min(candidates)
    close_char = "}" if start == obj_start else "]"
    end = text.rfind(close_char)
    if end > start:
        return text[start : end + 1].strip()
    return text


def parse_json_payload(raw: str) -> Any:
    """Parse JSON from an LLM response after stripping fences and trailing commas."""
    extracted = extract_json_block(raw)
    try:
        return json.loads(extracted)
    except json.JSONDecodeError:
        sanitized = re.sub(r",\s*([}\]])", r"\1", extracted)
        return json.loads(sanitized)


def parse_json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM output, raising ValueError if not a dict."""
    parsed = parse_json_payload(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Ideation LLM response must be a JSON object.")
    return parsed


async def complete_json_object(
    llm_client: IdeationLLMClient,
    *,
    system_prompt: str,
    user_prompt: str,
    model: str,
    max_json_retries: int = _DEFAULT_JSON_RETRIES,
) -> dict[str, Any]:
    """Call an IdeationLLMClient and parse a JSON object, retrying on malformed JSON."""
    current_system = system_prompt
    for attempt in range(max_json_retries + 1):
        raw = await llm_client.complete_json(
            system_prompt=current_system,
            user_prompt=user_prompt,
            model=model,
        )
        try:
            return parse_json_object(raw)
        except json.JSONDecodeError:
            if attempt >= max_json_retries:
                raise
            current_system = f"{system_prompt}\n\n{_STRICT_JSON_REMINDER}"
    raise AssertionError("unreachable")


def _retry_delay_seconds(resp: httpx.Response, attempt: int) -> float:
    raw_after = resp.headers.get("Retry-After", "").strip()
    if raw_after:
        try:
            return min(max(float(raw_after), 0.5), 15.0)
        except ValueError:
            pass
    return float(min(2.0 * (2**attempt), 15.0))


class OpenAIIdeationLLMClient:
    """OpenAI-compatible /chat/completions client for M8 ideation agents."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 45.0,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
        json_retries: int = _DEFAULT_JSON_RETRIES,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._timeout = max(timeout_seconds, 20.0)
        self._max_tokens = max(max_tokens, 512)
        self._json_retries = max(json_retries, 0)
        self._http_client = http_client
        self._semaphore = asyncio.Semaphore(2)

    async def _post_chat_completion(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.2,
            "max_tokens": self._max_tokens,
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
                        await asyncio.sleep(min(2.0 * (2**retry_idx), 15.0))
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
        return str(data["choices"][0]["message"]["content"])

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str:
        if not self._base_url or not self._api_key or not model:
            raise RuntimeError(
                "LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL must be configured."
            )
        current_system = system_prompt
        current_user = user_prompt
        for attempt in range(self._json_retries + 1):
            raw = await self._post_chat_completion(
                system_prompt=current_system,
                user_prompt=current_user,
                model=model,
            )
            try:
                parsed = parse_json_payload(raw)
                return json.dumps(parsed)
            except json.JSONDecodeError:
                if attempt >= self._json_retries:
                    raise
                current_system = f"{system_prompt}\n\n{_STRICT_JSON_REMINDER}"
                current_user = (
                    f"{_STRICT_JSON_REMINDER}\n\n{user_prompt}"
                )
        raise AssertionError("unreachable")


class HttpCriticClient:
    """HTTP client calling M12 Critic POST /check."""

    def __init__(
        self,
        *,
        critic_url: str,
        timeout_seconds: float = 15.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._critic_url = critic_url.rstrip("/")
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def check_claims(
        self, request: ClaimCheckRequest
    ) -> ClaimCheckResponse:
        if not self._critic_url:
            raise RuntimeError("CRITIC_URL environment variable is not set.")
        endpoint = f"{self._critic_url}/check"
        payload = request.model_dump(mode="json")
        if self._http_client is not None:
            resp = await self._http_client.post(endpoint, json=payload)
            resp.raise_for_status()
            return ClaimCheckResponse.model_validate(resp.json())
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(endpoint, json=payload)
            resp.raise_for_status()
            return ClaimCheckResponse.model_validate(resp.json())
