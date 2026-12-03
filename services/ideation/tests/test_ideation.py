"""Unit and behavior tests for Module M8 (Idea Generator Agents)."""

from __future__ import annotations

import json

import pytest

from libs.schemas import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionScore,
    EvidenceItem,
    StudentProfile,
)
from services.critic.src.claim_checker import check_claims
from services.ideation.src.debate import HARD_MAX_ROUNDS, run_debate
from services.ideation.src.gap_analyst import enrich_ideas
from services.ideation.src.ideator import propose_ideas
from services.ideation.src.models import CandidateIdea, NicheGap
from services.ideation.src.skeptic import challenge_scores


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
            quote="Several generic PR summary bots already exist on GitHub Marketplace.",
            source="github",
            url="https://github.com/example/pr-summary-bot",
            retrieved_at="2026-12-04T00:00:01Z",
        ),
    ]


class ScriptedIdeationLLM:
    """Deterministic mock IdeationLLMClient returning scripted JSON responses."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: int = 0

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str:
        _ = (system_prompt, user_prompt, model)
        self.calls += 1
        return self._responses.pop(0)


class LocalCriticAdapter:
    """In-process CriticClient delegating to M12 check_claims."""

    async def check_claims(
        self, request: ClaimCheckRequest
    ) -> ClaimCheckResponse:
        return check_claims(request)


@pytest.mark.asyncio
async def test_ideator_gap_analyst_and_skeptic_pipeline() -> None:
    evidence = _sample_evidence()
    niches = [
        NicheGap(
            niche_id="niche_ci",
            name="CI Failure Intelligence",
            trend_label="rising",
            gaps=["Missing cross-run flake clustering"],
        )
    ]

    llm = ScriptedIdeationLLM(
        responses=[
            json.dumps(
                {
                    "ideas": [
                        {
                            "idea_id": "idea_1",
                            "title": "Pytest Flake Clusterer",
                            "summary": "Groups recurring CI flakes across PR runs.",
                            "target_user": "Python teams on GitHub Actions",
                            "niche": "CI Failure Intelligence",
                            "evidence_ids": ["ev_hn_001", "ev_fabricated"],
                            "gaps_addressed": ["Missing cross-run flake clustering"],
                        }
                    ]
                }
            ),
            json.dumps(
                {
                    "enrichments": [
                        {
                            "idea_id": "idea_1",
                            "complaints": ["4+ hours lost weekly triaging flaky CI"],
                            "missing_features": ["Automatic flake history grouping"],
                            "evidence_ids": ["ev_gh_001", "ev_bogus"],
                        }
                    ]
                }
            ),
            json.dumps(
                {
                    "objections": [
                        {
                            "idea_id": "idea_1",
                            "dimension": "competition",
                            "claim": "Generic PR summary bots already exist on GitHub Marketplace.",
                            "evidence_ids": ["ev_gh_001"],
                        }
                    ]
                }
            ),
        ]
    )

    proposed = await propose_ideas(
        profile=_sample_profile(),
        niches=niches,
        evidence=evidence,
        llm_client=llm,
    )
    assert len(proposed) == 1
    assert proposed[0].evidence_ids == ["ev_hn_001"]

    enriched = await enrich_ideas(ideas=proposed, evidence=evidence, llm_client=llm)
    assert enriched[0].complaints == ["4+ hours lost weekly triaging flaky CI"]
    assert enriched[0].evidence_ids == ["ev_hn_001", "ev_gh_001"]

    scores = [
        DimensionScore(
            dimension="competition",
            score=4.0,
            confidence=0.8,
            evidence_ids=["ev_gh_001"],
            features={"competitor_count": 2},
            reason="Light competition.",
            rubric_version="competition@v1",
            model="mock",
        )
    ]
    objections = await challenge_scores(
        idea_id="idea_1",
        idea_text=enriched[0].summary,
        scores=scores,
        evidence=evidence,
        llm_client=llm,
    )
    assert len(objections) == 1
    assert objections[0].dimension == "competition"


@pytest.mark.asyncio
async def test_debate_respects_max_3_rounds_and_critic_filtering() -> None:
    evidence = _sample_evidence()
    ideas = [
        CandidateIdea(
            idea_id="idea_weak",
            title="Generic PR Summary Bot",
            summary="Posts simple diffs on PRs.",
            target_user="GitHub developers",
            niche="CI Failure Intelligence",
            evidence_ids=["ev_gh_001"],
        ),
        CandidateIdea(
            idea_id="idea_strong",
            title="Flake Root-Cause Clusterer",
            summary="Clusters flaky CI builds across runs.",
            target_user="Python teams",
            niche="CI Failure Intelligence",
            evidence_ids=["ev_hn_001"],
        ),
    ]

    # Round 1: evidence-backed objection defeats idea_weak; fabricated/unrelated
    # objection against idea_strong is rejected by Critic.
    # Rounds 2 and 3: unsupported objections against idea_strong are rejected.
    # Round 4 is NEVER reached even though max_rounds=5 is passed.
    round_1 = json.dumps(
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
                    "claim": "Martian satellites prohibit CI tools completely.",
                    "evidence_ids": ["ev_hn_001"],
                },
            ]
        }
    )
    round_2 = json.dumps(
        {
            "objections": [
                {
                    "idea_id": "idea_strong",
                    "dimension": None,
                    "claim": "Fabricated claim with missing evidence id.",
                    "evidence_ids": ["ev_does_not_exist"],
                }
            ]
        }
    )
    round_3 = json.dumps(
        {
            "objections": [
                {
                    "idea_id": "idea_strong",
                    "dimension": None,
                    "claim": "Uncited claim against idea_strong.",
                    "evidence_ids": [],
                }
            ]
        }
    )
    round_4_should_not_run = json.dumps({"objections": []})

    llm = ScriptedIdeationLLM(
        responses=[round_1, round_2, round_3, round_4_should_not_run]
    )
    critic = LocalCriticAdapter()

    result = await run_debate(
        ideas=ideas,
        evidence=evidence,
        llm_client=llm,
        critic_client=critic,
        max_rounds=5,
    )

    assert result.rounds_executed == HARD_MAX_ROUNDS == 3
    assert llm.calls == 3
    assert [i.idea_id for i in result.dropped_ideas] == ["idea_weak"]
    assert [i.idea_id for i in result.surviving_ideas] == ["idea_strong"]
    assert result.history[0].accepted_objections == 1
    assert result.history[0].rejected_objections == 1
