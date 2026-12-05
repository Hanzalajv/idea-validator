"""Injectable async HTTP clients for downstream services (M6, M7, M11, M12, M13)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from libs.schemas import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    SearchRequest,
    SearchResponse,
    TraceRecord,
    Verdict,
    VerdictRequest,
)
from services.critic.src.claim_checker import ChallengeRequest, ChallengeResponse
from services.critic.src.guardrails import BudgetCheckResult, InputValidationResult
from services.ideation.src.models import (
    IdeationLLMClient,
    NicheGap,
    OpenAIIdeationLLMClient,
)
from services.orchestrator.src.cache import SafeRedisVerdictCache, VerdictCacheProtocol
from services.orchestrator.src.config import Settings
from services.validators.src.config import Settings as ValidatorSettings
from services.validators.src.scorer_client import AdaptiveScorerClient, ScorerClient


class DownstreamError(RuntimeError):
    """Base error raised when a downstream service call fails."""


class DownstreamTimeoutError(DownstreamError):
    """Raised when a downstream HTTP call times out."""


class DownstreamHTTPError(DownstreamError):
    """Raised when a downstream service returns an HTTP error or unreachable failure."""


class KBClientProtocol(Protocol):
    """Interface for M6 Knowledge Base search."""

    async def search(self, request: SearchRequest) -> SearchResponse: ...


class AnalystClientProtocol(Protocol):
    """Interface for M7 Analyst niches endpoint."""

    async def get_niches(self) -> list[NicheGap]: ...


class VerdictClientProtocol(Protocol):
    """Interface for M11 Verdict Engine."""

    async def verdict(self, request: VerdictRequest) -> Verdict: ...

    async def whatif(self, request: VerdictRequest) -> Verdict: ...


class CriticClientProtocol(Protocol):
    """Interface for M12 Critic & Guardrails."""

    async def check_claims(self, request: ClaimCheckRequest) -> ClaimCheckResponse: ...

    async def challenge(self, request: ChallengeRequest) -> ChallengeResponse: ...

    async def guard_scan(
        self, text: str, max_length: int = 8000
    ) -> InputValidationResult: ...

    async def check_budget(
        self, spent_usd: float, estimated_cost_usd: float, budget_cap_usd: float
    ) -> BudgetCheckResult: ...


class AgentOpsClientProtocol(Protocol):
    """Best-effort interface for M13 AgenticOps tracing."""

    async def emit_trace(self, record: TraceRecord) -> bool: ...


async def _post_json(
    *,
    base_url: str,
    path: str,
    payload: dict[str, Any],
    timeout_seconds: float,
    http_client: httpx.AsyncClient | None,
) -> Any:
    if not base_url:
        raise DownstreamHTTPError(f"Service base URL is not configured for {path}.")
    url = f"{base_url.rstrip('/')}{path}"
    try:
        if http_client is not None:
            resp = await http_client.post(url, json=payload, timeout=timeout_seconds)
            resp.raise_for_status()
            return resp.json()
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException as exc:
        raise DownstreamTimeoutError(f"Timeout calling POST {url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise DownstreamHTTPError(f"HTTP error calling POST {url}: {exc}") from exc


async def _get_json(
    *,
    base_url: str,
    path: str,
    timeout_seconds: float,
    http_client: httpx.AsyncClient | None,
) -> Any:
    if not base_url:
        raise DownstreamHTTPError(f"Service base URL is not configured for {path}.")
    url = f"{base_url.rstrip('/')}{path}"
    try:
        if http_client is not None:
            resp = await http_client.get(url, timeout=timeout_seconds)
            resp.raise_for_status()
            return resp.json()
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException as exc:
        raise DownstreamTimeoutError(f"Timeout calling GET {url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise DownstreamHTTPError(f"HTTP error calling GET {url}: {exc}") from exc


class KBClient:
    """Async HTTP client for M6 Knowledge Base POST /search."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def search(self, request: SearchRequest) -> SearchResponse:
        data = await _post_json(
            base_url=self._base_url,
            path="/search",
            payload=request.model_dump(mode="json"),
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return SearchResponse.model_validate(data)


class AnalystClient:
    """Async HTTP client for M7 Analyst GET /niches."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def get_niches(self) -> list[NicheGap]:
        data = await _get_json(
            base_url=self._base_url,
            path="/niches",
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        raw_niches = data.get("niches", []) if isinstance(data, dict) else data
        out: list[NicheGap] = []
        for entry in raw_niches:
            niche_id = str(entry.get("niche_id") or entry.get("id") or "")
            out.append(
                NicheGap(
                    niche_id=niche_id,
                    name=str(entry.get("name", "")),
                    trend_label=str(entry.get("trend_label", "rising")),
                    gaps=[str(g) for g in entry.get("gaps", [])],
                )
            )
        return out


class VerdictClient:
    """Async HTTP client for M11 Verdict Engine."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 15.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def verdict(self, request: VerdictRequest) -> Verdict:
        data = await _post_json(
            base_url=self._base_url,
            path="/verdict",
            payload=request.model_dump(mode="json"),
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return Verdict.model_validate(data)

    async def whatif(self, request: VerdictRequest) -> Verdict:
        data = await _post_json(
            base_url=self._base_url,
            path="/whatif",
            payload=request.model_dump(mode="json"),
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return Verdict.model_validate(data)


class CriticClient:
    """Async HTTP client for M12 Critic & Guardrails."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def check_claims(self, request: ClaimCheckRequest) -> ClaimCheckResponse:
        data = await _post_json(
            base_url=self._base_url,
            path="/check",
            payload=request.model_dump(mode="json"),
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return ClaimCheckResponse.model_validate(data)

    async def challenge(self, request: ChallengeRequest) -> ChallengeResponse:
        data = await _post_json(
            base_url=self._base_url,
            path="/challenge",
            payload=request.model_dump(mode="json"),
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return ChallengeResponse.model_validate(data)

    async def guard_scan(
        self, text: str, max_length: int = 8000
    ) -> InputValidationResult:
        data = await _post_json(
            base_url=self._base_url,
            path="/guard/scan",
            payload={"text": text, "max_length": max_length},
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return InputValidationResult.model_validate(data)

    async def check_budget(
        self,
        spent_usd: float,
        estimated_cost_usd: float,
        budget_cap_usd: float,
    ) -> BudgetCheckResult:
        data = await _post_json(
            base_url=self._base_url,
            path="/guard/budget",
            payload={
                "spent_usd": spent_usd,
                "estimated_cost_usd": estimated_cost_usd,
                "budget_cap_usd": budget_cap_usd,
            },
            timeout_seconds=self._timeout,
            http_client=self._http_client,
        )
        return BudgetCheckResult.model_validate(data)


class AgentOpsClient:
    """Best-effort async HTTP client for M13 AgenticOps POST /trace."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 5.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._http_client = http_client

    async def emit_trace(self, record: TraceRecord) -> bool:
        if not self._base_url:
            return False
        try:
            await _post_json(
                base_url=self._base_url,
                path="/trace",
                payload=record.model_dump(mode="json"),
                timeout_seconds=self._timeout,
                http_client=self._http_client,
            )
            return True
        except DownstreamError:
            return False


@dataclass
class ServiceClients:
    """Bundle of injectable downstream clients used by Orchestrator workflows."""

    kb: KBClientProtocol
    analyst: AnalystClientProtocol
    verdict: VerdictClientProtocol
    critic: CriticClientProtocol
    agentops: AgentOpsClientProtocol
    scorer: ScorerClient
    ideation_llm: IdeationLLMClient
    verdict_cache: VerdictCacheProtocol | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> ServiceClients:
        """Build HTTP clients from environment-driven Orchestrator settings."""
        val_settings = ValidatorSettings(
            scorer_url=settings.scorer_url,
            llm_api_key=settings.llm_api_key,
            llm_base_url=settings.llm_base_url,
            llm_model=settings.llm_model,
            kb_url=settings.kb_url,
            analyst_url=settings.analyst_url,
            critic_url=settings.critic_url,
            agentops_url=settings.agentops_url,
            rubrics_dir=settings.rubrics_dir,
            scorer_timeout_seconds=settings.http_timeout_seconds,
        )
        cache_backend: VerdictCacheProtocol | None = (
            SafeRedisVerdictCache.from_url(settings.redis_url)
            if settings.redis_url
            else None
        )
        return cls(
            kb=KBClient(settings.kb_url, timeout_seconds=settings.http_timeout_seconds),
            analyst=AnalystClient(
                settings.analyst_url, timeout_seconds=settings.http_timeout_seconds
            ),
            verdict=VerdictClient(
                settings.verdict_url, timeout_seconds=settings.http_timeout_seconds
            ),
            critic=CriticClient(
                settings.critic_url, timeout_seconds=settings.http_timeout_seconds
            ),
            agentops=AgentOpsClient(settings.agentops_url, timeout_seconds=5.0),
            scorer=AdaptiveScorerClient(settings=val_settings),
            ideation_llm=OpenAIIdeationLLMClient(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                timeout_seconds=settings.http_timeout_seconds,
            ),
            verdict_cache=cache_backend,
        )
