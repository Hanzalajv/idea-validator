"""End-to-end unit tests for Module M3 (Orchestrator)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from libs.schemas import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionName,
    DimensionScore,
    EvidenceItem,
    GateResults,
    SearchRequest,
    SearchResponse,
    SensitivityResult,
    StudentProfile,
    TraceRecord,
    Verdict,
    VerdictRequest,
)
from services.critic.src.claim_checker import (
    ChallengeRequest,
    ChallengeResponse,
    apply_challenges,
    check_claims,
)
from services.critic.src.guardrails import (
    BudgetCheckResult,
    InputValidationResult,
    check_budget,
    validate_user_input,
)
from services.ideation.src.models import NicheGap
from services.orchestrator.src.clients import ServiceClients
from services.orchestrator.src.config import Settings
from services.orchestrator.src.main import create_app
from services.validators.src.scorer_client import ScorerCallMeta, ScorerResult

REPO_RUBRICS_DIR = Path(__file__).resolve().parents[3] / "rubrics"


def _sample_profile() -> dict[str, Any]:
    return {
        "user_id": "user_orch_1",
        "skills": ["python", "fastapi", "react"],
        "weeks_available": 8,
        "hours_per_week": 15,
        "team_size": 2,
        "compute": "laptop",
        "goal": "startup",
        "interests": ["devtools", "ci"],
    }


def _sample_evidence() -> list[EvidenceItem]:
    return [
        EvidenceItem(
            evidence_id="ev_hn_001",
            card_id="card_hn_1",
            quote="Engineering teams lose 4+ hours weekly manually triaging flaky CI builds.",
            source="hackernews",
            url="https://news.ycombinator.com/item?id=101",
            retrieved_at="2026-12-04T00:00:00Z",
        ),
        EvidenceItem(
            evidence_id="ev_gh_001",
            card_id="card_gh_1",
            quote="Generic PR summary bots already exist on GitHub Marketplace.",
            source="github",
            url="https://github.com/example/pr-summary-bot",
            retrieved_at="2026-12-04T00:00:01Z",
        ),
    ]


class FakeKBClient:
    def __init__(self, items: list[EvidenceItem] | None = None) -> None:
        self._items = items if items is not None else _sample_evidence()

    async def search(self, request: SearchRequest) -> SearchResponse:
        _ = request
        return SearchResponse(items=self._items, total=len(self._items))


class FakeAnalystClient:
    async def get_niches(self) -> list[NicheGap]:
        return [
            NicheGap(
                niche_id="niche_ci",
                name="CI Failure Intelligence",
                trend_label="rising",
                gaps=["Cross-run flaky test clustering"],
            )
        ]


class FakeVerdictClient:
    def __init__(self) -> None:
        self.calls: list[VerdictRequest] = []

    async def verdict(self, request: VerdictRequest) -> Verdict:
        self.calls.append(request)
        avg_5 = (
            sum(s.score for s in request.scores) / len(request.scores)
            if request.scores
            else 0.0
        )
        score_100 = round((avg_5 / 5.0) * 100.0, 2)
        verdict_label = "GO" if score_100 >= 70.0 else "PIVOT"
        return Verdict(
            idea_id=request.idea_id,
            version=request.version,
            run_id=request.run_id,
            verdict=verdict_label,
            stability="STABLE" if score_100 >= 75.0 else "BORDERLINE",
            score=score_100,
            confidence=0.82,
            gates=GateResults(
                evidence="pass",
                feasibility="pass",
                risk="pass",
                duplicate="pass",
                details={},
            ),
            weights={
                "demand_pain": 25.0,
                "competition": 20.0,
                "differentiation": 20.0,
                "feasibility": 15.0,
                "risk": 15.0,
                "learning": 5.0,
            },
            thresholds={"T_go": 70.0, "T_no": 50.0, "floor": 1.5, "min_confidence": 0.5},
            scores=request.scores,
            weakest_dimension="competition",
            what_would_make_go=[],
            sensitivity=SensitivityResult(runs=10, flipped=1, flipped_by=[]),
            versions={"rubric": "v1", "config": "v1"},
        )

    async def whatif(self, request: VerdictRequest) -> Verdict:
        return await self.verdict(request)


class LocalCriticClient:
    async def check_claims(self, request: ClaimCheckRequest) -> ClaimCheckResponse:
        return check_claims(request)

    async def challenge(self, request: ChallengeRequest) -> ChallengeResponse:
        return apply_challenges(request)

    async def guard_scan(
        self, text: str, max_length: int = 8000
    ) -> InputValidationResult:
        return validate_user_input(text, max_length=max_length)

    async def check_budget(
        self, spent_usd: float, estimated_cost_usd: float, budget_cap_usd: float
    ) -> BudgetCheckResult:
        return check_budget(spent_usd, estimated_cost_usd, budget_cap_usd)


class FakeAgentOpsClient:
    def __init__(self) -> None:
        self.traces: list[TraceRecord] = []

    async def emit_trace(self, record: TraceRecord) -> bool:
        self.traces.append(record)
        return True


class RecordingScorerClient:
    def __init__(
        self,
        score_by_dim: dict[DimensionName, float] | None = None,
        *,
        cite_all: bool = False,
    ) -> None:
        self.called_dimensions: list[DimensionName] = []
        self._scores = score_by_dim or {}
        self._cite_all = cite_all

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
        _ = (idea, profile)
        self.called_dimensions.append(dimension)
        val = self._scores.get(dimension, 4.0)
        if evidence:
            ev_ids = (
                [item.evidence_id for item in evidence]
                if self._cite_all
                else [evidence[0].evidence_id]
            )
        else:
            ev_ids = []
        return ScorerResult(
            score=DimensionScore(
                dimension=dimension,
                score=val,
                confidence=0.85,
                evidence_ids=ev_ids,
                features=features,
                reason=f"Scored {dimension} at {val}",
                rubric_version=f"{dimension}@v{rubric.get('version', 1)}",
                model="mock-scorer",
            ),
            meta=ScorerCallMeta(
                dimension=dimension,
                tokens_in=100,
                tokens_out=40,
                cost_usd=0.001,
                latency_ms=10,
                retries=0,
                model="mock-scorer",
                backend="mock",
            ),
        )


class ScriptedIdeationLLM:
    def __init__(self, *, empty_challenge: bool = True) -> None:
        self._empty_challenge = empty_challenge

    async def complete_json(
        self, *, system_prompt: str, user_prompt: str, model: str
    ) -> str:
        _ = (user_prompt, model)
        if "Ideator agent" in system_prompt:
            return json.dumps(
                {
                    "ideas": [
                        {
                            "idea_id": "idea_weak",
                            "title": "Generic PR Summary Bot",
                            "summary": "Summarizes PR diffs.",
                            "target_user": "Developers",
                            "niche": "CI Failure Intelligence",
                            "evidence_ids": ["ev_gh_001"],
                            "gaps_addressed": [],
                        },
                        {
                            "idea_id": "idea_strong",
                            "title": "Pytest Flake Root-Cause Clusterer",
                            "summary": "Clusters recurring flaky CI failures across PR runs.",
                            "target_user": "Python teams",
                            "niche": "CI Failure Intelligence",
                            "evidence_ids": ["ev_hn_001"],
                            "gaps_addressed": ["Cross-run flaky test clustering"],
                        },
                    ]
                }
            )
        if "Gap Analyst agent" in system_prompt:
            return json.dumps(
                {
                    "enrichments": [
                        {
                            "idea_id": "idea_strong",
                            "complaints": ["4+ hours lost triaging flaky CI"],
                            "missing_features": ["Cross-run flake clustering"],
                            "evidence_ids": ["ev_hn_001"],
                        }
                    ]
                }
            )
        if "reviewing dimension scores" in system_prompt:
            if self._empty_challenge:
                return json.dumps({"objections": []})
            return json.dumps(
                {
                    "objections": [
                        {
                            "idea_id": "idea_strong",
                            "dimension": "competition",
                            "claim": "Generic PR summary bots already exist on GitHub Marketplace.",
                            "evidence_ids": ["ev_gh_001"],
                        }
                    ]
                }
            )
        # Discover debate Skeptic
        return json.dumps(
            {
                "objections": [
                    {
                        "idea_id": "idea_weak",
                        "dimension": None,
                        "claim": "Generic PR summary bots already exist on GitHub Marketplace.",
                        "evidence_ids": ["ev_gh_001"],
                    },
                    {
                        "idea_id": "idea_strong",
                        "dimension": None,
                        "claim": "Unsupported claim with no matching evidence.",
                        "evidence_ids": ["ev_missing"],
                    },
                ]
            }
        )


def _make_settings(budget: float = 0.50) -> Settings:
    return Settings(
        kb_url="http://kb.mock",
        analyst_url="http://analyst.mock",
        verdict_url="http://verdict.mock",
        critic_url="http://critic.mock",
        agentops_url="http://agentops.mock",
        scorer_url="",
        database_url="",
        redis_url="",
        llm_api_key="test-key",
        llm_base_url="https://mock.llm.local/v1",
        llm_model="mock-llm",
        default_run_budget_usd=budget,
        rubrics_dir=REPO_RUBRICS_DIR,
        http_timeout_seconds=10.0,
    )


def _make_clients(
    *,
    scorer: RecordingScorerClient | None = None,
    agentops: FakeAgentOpsClient | None = None,
    empty_challenge: bool = True,
) -> ServiceClients:
    return ServiceClients(
        kb=FakeKBClient(),
        analyst=FakeAnalystClient(),
        verdict=FakeVerdictClient(),
        critic=LocalCriticClient(),
        agentops=agentops or FakeAgentOpsClient(),
        scorer=scorer or RecordingScorerClient(),
        ideation_llm=ScriptedIdeationLLM(empty_challenge=empty_challenge),
    )


@pytest.mark.asyncio
async def test_validate_end_to_end_returns_verdict_and_logs_traces() -> None:
    agentops = FakeAgentOpsClient()
    app = create_app(_make_settings(), clients=_make_clients(agentops=agentops))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/validate",
            json={
                "idea_id": "idea_ci_1",
                "idea_text": "FastAPI GitHub Actions flaky CI root-cause analyzer for Python.",
                "profile": _sample_profile(),
                "run_id": "run_val_e2e",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"
        verdict = Verdict.model_validate(data["verdict"])
        assert verdict.score == 80.0
        assert verdict.verdict == "GO"
        assert len(agentops.traces) >= 7

        sse_resp = await ac.get("/runs/run_val_e2e/events")
        assert sse_resp.status_code == 200
        assert "event: completed" in sse_resp.text


@pytest.mark.asyncio
async def test_discover_end_to_end_runs_debate_and_ranks_survivors() -> None:
    app = create_app(_make_settings(), clients=_make_clients())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/discover",
            json={
                "profile": _sample_profile(),
                "query": "ci flaky tests",
                "max_ideas": 2,
                "run_id": "run_disc_e2e",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert [i["idea_id"] for i in body["debate"]["dropped_ideas"]] == ["idea_weak"]
        assert body["debate"]["dropped_count"] == 1
        assert len(body["debate"]["dropped_candidates"]) == 1
        dropped = body["debate"]["dropped_candidates"][0]
        assert dropped["idea_id"] == "idea_weak"
        assert dropped["round"] == 1
        assert "GitHub Marketplace" in dropped["reason"]
        assert dropped["evidence_ids"] == ["ev_gh_001"]
        assert [i["idea_id"] for i in body["debate"]["surviving_ideas"]] == ["idea_strong"]
        assert len(body["ranked_ideas"]) == 1
        assert body["ranked_ideas"][0]["verdict"]["verdict"] == "GO"


@pytest.mark.asyncio
async def test_u4_budget_approval_pauses_emits_event_and_resumes() -> None:
    app = create_app(_make_settings(budget=0.005), clients=_make_clients())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        start_resp = await ac.post(
            "/validate",
            json={
                "idea_id": "idea_budget_1",
                "idea_text": "Python FastAPI CI flake analyzer tool for small engineering teams.",
                "profile": _sample_profile(),
                "budget_cap_usd": 0.005,
                "run_id": "run_budget_ok",
                "background": True,
            },
        )
        assert start_resp.status_code == 202

        # Wait until the background workflow hits the U4 approval pause
        for _ in range(30):
            run_resp = await ac.get("/runs/run_budget_ok")
            if run_resp.json()["status"] == "awaiting_approval":
                break
            await asyncio.sleep(0.02)

        paused = (await ac.get("/runs/run_budget_ok")).json()
        assert paused["status"] == "awaiting_approval"
        assert any(ev["event_type"] == "approval_required" for ev in paused["events"])

        approve_resp = await ac.post(
            "/runs/run_budget_ok/approve", json={"approved": True}
        )
        assert approve_resp.status_code == 200

        for _ in range(50):
            done = (await ac.get("/runs/run_budget_ok")).json()
            if done["status"] == "completed":
                break
            await asyncio.sleep(0.02)

        final_state = (await ac.get("/runs/run_budget_ok")).json()
        assert final_state["status"] == "completed"
        assert final_state["result"]["verdict"]["verdict"] == "GO"


@pytest.mark.asyncio
async def test_whatif_v2_calls_only_affected_scorer() -> None:
    scorer = RecordingScorerClient(score_by_dim={"feasibility": 4.5})
    app = create_app(_make_settings(), clients=_make_clients(scorer=scorer))
    transport = httpx.ASGITransport(app=app)

    prior_scores = [
        DimensionScore(
            dimension=dim,
            score=3.5,
            confidence=0.8,
            evidence_ids=["ev_hn_001"],
            features={},
            reason="Initial score",
            rubric_version=f"{dim}@v1",
            model="mock",
        ).model_dump(mode="json")
        for dim in (
            "demand_pain",
            "competition",
            "differentiation",
            "feasibility",
            "risk",
            "learning",
        )
    ]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/ideas/idea_whatif_1/whatif",
            json={
                "idea_text": "Python FastAPI CI flake analyzer.",
                "prior_version": 1,
                "prior_scores": prior_scores,
                "profile": _sample_profile(),
                "evidence": [e.model_dump(mode="json") for e in _sample_evidence()],
                "change": "Increase hours_per_week from 15 to 30",
                "target_dimensions": ["feasibility"],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["version"] == 2
        assert body["rerun_dimensions"] == ["feasibility"]
        assert scorer.called_dimensions == ["feasibility"]
        assert len(scorer.called_dimensions) == 1


@pytest.mark.asyncio
async def test_validate_forwards_multiplatform_evidence_sources_to_verdict() -> None:
    """Ensure M3 forwards evidence_sources so real M11 passes the evidence gate."""
    from services.orchestrator.src.clients import VerdictClient
    from services.verdict.src.config import Settings as VerdictSettings
    from services.verdict.src.main import create_app as create_verdict_app

    multi_platform_evidence = [
        EvidenceItem(
            evidence_id="ev_gh_multi_1",
            card_id="card_gh_1",
            quote="Flaky CI test tracker repository hits 1,200 stars.",
            source="github",
            url="https://github.com/example/flaky-ci",
            retrieved_at="2026-12-04T00:00:00Z",
        ),
        EvidenceItem(
            evidence_id="ev_hn_multi_2",
            card_id="card_hn_2",
            quote="Ask HN: Engineers spend hours chasing intermittent pytest flakes.",
            source="hackernews",
            url="https://news.ycombinator.com/item?id=202",
            retrieved_at="2026-12-04T00:00:01Z",
        ),
        EvidenceItem(
            evidence_id="ev_rd_multi_3",
            card_id="card_rd_3",
            quote="r/devops thread complaining about flaky builds in GitHub Actions.",
            source="reddit",
            url="https://reddit.com/r/devops/comments/abc123",
            retrieved_at="2026-12-04T00:00:02Z",
        ),
    ]

    verdict_app = create_verdict_app(VerdictSettings(agentops_url=""))
    verdict_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=verdict_app),
        base_url="http://verdict.local",
    )
    clients = ServiceClients(
        kb=FakeKBClient(items=multi_platform_evidence),
        analyst=FakeAnalystClient(),
        verdict=VerdictClient("http://verdict.local", http_client=verdict_http),
        critic=LocalCriticClient(),
        agentops=FakeAgentOpsClient(),
        scorer=RecordingScorerClient(
            score_by_dim={
                "demand_pain": 4.3,
                "competition": 3.6,
                "differentiation": 4.1,
                "feasibility": 4.2,
                "risk": 4.0,
                "learning": 4.0,
            },
            cite_all=True,
        ),
        ideation_llm=ScriptedIdeationLLM(empty_challenge=True),
    )
    app = create_app(_make_settings(), clients=clients)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as ac:
            resp = await ac.post(
                "/validate",
                json={
                    "idea_id": "idea_multi_1",
                    "idea_text": (
                        "Pytest Flaky Test Root-Cause Clusterer for small engineering teams."
                    ),
                    "profile": _sample_profile(),
                    "run_id": "run_val_multiplatform",
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "completed"
            verdict = Verdict.model_validate(body["verdict"])
            assert verdict.gates.evidence == "pass"
            assert verdict.verdict == "GO"
            assert len(body["evidence"]) == 3

            cors_resp = await ac.options(
                "/validate",
                headers={
                    "Origin": "http://127.0.0.1:5173",
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert cors_resp.status_code == 200
            assert "access-control-allow-origin" in cors_resp.headers
    finally:
        await verdict_http.aclose()


class InMemoryVerdictCache:
    """Deterministic in-memory VerdictCacheProtocol double for cache unit tests."""

    def __init__(self) -> None:
        self.store: dict[str, dict[str, Any]] = {}

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        payload = self.store.get(key)
        if payload is None:
            return None, False
        return payload, True

    def set_json(
        self, key: str, payload: dict[str, Any], ttl_seconds: int = 3600
    ) -> None:
        _ = ttl_seconds
        self.store[key] = payload


@pytest.mark.asyncio
async def test_validate_redis_verdict_cache_hit_and_invalidation() -> None:
    cache = InMemoryVerdictCache()
    scorer = RecordingScorerClient()
    agentops = FakeAgentOpsClient()
    clients = _make_clients(scorer=scorer, agentops=agentops)
    clients.verdict_cache = cache

    app = create_app(_make_settings(), clients=clients)
    transport = httpx.ASGITransport(app=app)

    base_payload = {
        "idea_id": "idea_cache_01",
        "idea_text": "FastAPI GitHub Actions flaky CI root-cause analyzer for Python.",
        "profile": _sample_profile(),
    }

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        first_resp = await ac.post(
            "/validate",
            json={**base_payload, "run_id": "run_cache_1"},
        )
        assert first_resp.status_code == 200
        first_body = first_resp.json()
        assert first_body["cache_hit"] is False
        assert len(scorer.called_dimensions) == 6
        assert len(cache.store) == 1

        second_resp = await ac.post(
            "/validate",
            json={**base_payload, "run_id": "run_cache_2"},
        )
        assert second_resp.status_code == 200
        second_body = second_resp.json()
        assert second_body["cache_hit"] is True
        assert second_body["verdict"]["score"] == first_body["verdict"]["score"]
        assert len(scorer.called_dimensions) == 6
        assert agentops.traces[-1].cache_hit is True
        assert agentops.traces[-1].cost_usd == 0.0

        changed_profile = dict(_sample_profile(), hours_per_week=25)
        third_resp = await ac.post(
            "/validate",
            json={**base_payload, "profile": changed_profile, "run_id": "run_cache_3"},
        )
        assert third_resp.status_code == 200
        assert third_resp.json()["cache_hit"] is False
        assert len(scorer.called_dimensions) == 12

        fourth_resp = await ac.post(
            "/validate",
            json={
                **base_payload,
                "idea_text": "FastAPI flaky CI analyzer with Slack digests.",
                "run_id": "run_cache_4",
            },
        )
        assert fourth_resp.status_code == 200
        assert fourth_resp.json()["cache_hit"] is False
        assert len(scorer.called_dimensions) == 18
