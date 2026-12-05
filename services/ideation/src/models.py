"""Pydantic models and injectable async client interfaces for M8 Ideation."""

from __future__ import annotations

import asyncio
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


class DebateResult(BaseModel):
    """Outcome of the bounded Discover debate loop."""

    rounds_executed: int
    surviving_ideas: list[CandidateIdea]
    dropped_ideas: list[CandidateIdea]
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


class OpenAIIdeationLLMClient:
    """OpenAI-compatible /chat/completions client for M8 ideation agents."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._timeout = timeout_seconds
        self._http_client = http_client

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
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        for retry_idx in range(3):
            if self._http_client is not None:
                resp = await self._http_client.post(url, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code in {429, 500, 502, 503, 504} and retry_idx < 2:
                await asyncio.sleep(0.8 * (retry_idx + 1))
                continue
            resp.raise_for_status()
            data = resp.json()
            break
        return str(data["choices"][0]["message"]["content"])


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
