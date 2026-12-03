"""Unit and behavior tests for Module M9 (Validation Agents)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from libs.schemas import EvidenceItem, StudentProfile
from services.validators.src.config import Settings
from services.validators.src.runner import run_validation
from services.validators.src.scorer_client import (
    AdaptiveScorerClient,
    LLMCompletion,
    ScorerParseError,
)

REPO_RUBRICS_DIR = Path(__file__).resolve().parents[3] / "rubrics"


def _sample_profile() -> StudentProfile:
    return StudentProfile(
        user_id="user_1",
        skills=["python", "fastapi", "react"],
        weeks_available=8,
        hours_per_week=15,
        team_size=2,
        compute="laptop",
        goal="portfolio",
        interests=["devtools", "ci"],
    )


def _sample_evidence() -> list[EvidenceItem]:
    return [
        EvidenceItem(
            evidence_id="ev_hn_001",
            card_id="card_hn_1",
            quote="Developers lose 4+ hours weekly manually triaging flaky CI builds.",
            source="hackernews",
            url="https://news.ycombinator.com/item?id=101",
            retrieved_at="2026-12-04T00:00:00Z",
        ),
        EvidenceItem(
            evidence_id="ev_gh_001",
            card_id="card_gh_1",
            quote="Existing open-source CI bot is unmaintained and lacks flake clustering.",
            source="github",
            url="https://github.com/example/ci-bot",
            retrieved_at="2026-12-04T00:00:01Z",
        ),
    ]


class RecordedLLMClient:
    """Mock async LLMClient returning deterministic JSON responses."""

    def __init__(self, responses: list[str] | None = None) -> None:
        self._responses = list(responses) if responses is not None else []
        self.calls: list[dict[str, str]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> LLMCompletion:
        self.calls.append(
            {"system_prompt": system_prompt, "user_prompt": user_prompt, "model": model}
        )
        if self._responses:
            content = self._responses.pop(0)
        else:
            req_data = json.loads(user_prompt)
            dim = str(req_data["rubric"]["dimension"])
            features = req_data["rubric"]["computed_features"]
            content = json.dumps(
                {
                    "dimension": dim,
                    "score": 4.0,
                    "confidence": 0.85,
                    "evidence_ids": ["ev_hn_001", "ev_gh_001"],
                    "features": features,
                    "reason": f"Evidence-backed score for {dim}.",
                    "rubric_version": f"{dim}@v{req_data['rubric']['version']}",
                    "model": "mock-llm-v1",
                }
            )
        return LLMCompletion(
            content=content,
            tokens_in=250,
            tokens_out=80,
            cost_usd=0.0005,
            model="mock-llm-v1",
        )


@pytest.mark.asyncio
async def test_parallel_runner_returns_all_six_dimensions_and_features() -> None:
    llm = RecordedLLMClient()
    settings = Settings(
        scorer_url="",
        llm_api_key="test-key",
        llm_base_url="https://mock.llm.local/v1",
        llm_model="mock-llm-v1",
        kb_url="",
        analyst_url="",
        critic_url="",
        agentops_url="",
        rubrics_dir=REPO_RUBRICS_DIR,
        scorer_timeout_seconds=10.0,
    )
    client = AdaptiveScorerClient(settings=settings, llm_client=llm)

    result = await run_validation(
        idea="Python FastAPI GitHub Actions flaky CI root-cause analyzer",
        profile=_sample_profile(),
        evidence=_sample_evidence(),
        scorer_client=client,
        run_id="run_val_001",
        rubrics_dir=REPO_RUBRICS_DIR,
    )

    assert len(result.scores) == 6
    assert [s.dimension for s in result.scores] == [
        "demand_pain",
        "competition",
        "differentiation",
        "feasibility",
        "risk",
        "learning",
    ]
    by_dim = {s.dimension: s for s in result.scores}
    assert by_dim["demand_pain"].features["n_sources"] == 2
    assert by_dim["demand_pain"].features["n_platforms"] == 2
    assert by_dim["feasibility"].features["available_hours_total"] == 240
    assert by_dim["competition"].features["oss_alternatives"] == 1
    assert len(result.traces) == 6
    assert result.total_cost_usd > 0.0
    assert len(llm.calls) == 6


@pytest.mark.asyncio
async def test_abstention_rule_on_empty_evidence() -> None:
    llm = RecordedLLMClient()
    settings = Settings(
        scorer_url="",
        llm_api_key="test-key",
        llm_base_url="https://mock.llm.local/v1",
        llm_model="mock-llm-v1",
        kb_url="",
        analyst_url="",
        critic_url="",
        agentops_url="",
        rubrics_dir=REPO_RUBRICS_DIR,
        scorer_timeout_seconds=10.0,
    )
    client = AdaptiveScorerClient(settings=settings, llm_client=llm)

    result = await run_validation(
        idea="Speculative idea with zero evidence",
        profile=_sample_profile(),
        evidence=[],
        scorer_client=client,
        run_id="run_abstain_001",
        rubrics_dir=REPO_RUBRICS_DIR,
    )

    assert len(llm.calls) == 0
    assert len(result.scores) == 6
    for dim_score in result.scores:
        assert dim_score.confidence == 0.0
        assert dim_score.evidence_ids == []
        assert dim_score.reason == "Abstained: no supporting evidence"


@pytest.mark.asyncio
async def test_invalid_json_retries_once_and_raises_after_second_failure() -> None:
    settings = Settings(
        scorer_url="",
        llm_api_key="test-key",
        llm_base_url="https://mock.llm.local/v1",
        llm_model="mock-llm-v1",
        kb_url="",
        analyst_url="",
        critic_url="",
        agentops_url="",
        rubrics_dir=REPO_RUBRICS_DIR,
        scorer_timeout_seconds=10.0,
    )

    valid_payload = json.dumps(
        {
            "dimension": "demand_pain",
            "score": 4.0,
            "confidence": 0.8,
            "evidence_ids": ["ev_hn_001"],
            "features": {"n_sources": 2},
            "reason": "Recovered after single retry.",
            "rubric_version": "demand_pain@v1",
            "model": "mock-llm-v1",
        }
    )
    llm_recover = RecordedLLMClient(responses=["not-valid-json{{{", valid_payload])
    client_recover = AdaptiveScorerClient(settings=settings, llm_client=llm_recover)

    recovered = await client_recover.score(
        dimension="demand_pain",
        rubric={"dimension": "demand_pain", "version": 1},
        idea="CI flake triage",
        profile=_sample_profile(),
        evidence=_sample_evidence(),
        features={"n_sources": 2},
    )
    assert len(llm_recover.calls) == 2
    assert recovered.meta.retries == 1
    assert recovered.score.score == 4.0

    llm_fail = RecordedLLMClient(responses=["bad json 1", '{"score": 99}'])
    client_fail = AdaptiveScorerClient(settings=settings, llm_client=llm_fail)

    with pytest.raises(ScorerParseError):
        await client_fail.score(
            dimension="demand_pain",
            rubric={"dimension": "demand_pain", "version": 1},
            idea="CI flake triage",
            profile=_sample_profile(),
            evidence=_sample_evidence(),
            features={"n_sources": 2},
        )
    assert len(llm_fail.calls) == 2


def test_config_loads_without_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCORER_URL", raising=False)
    cfg = Settings.from_env()
    assert isinstance(cfg.rubrics_dir, Path)
    assert "localhost" not in cfg.scorer_url
    _: Any = cfg
