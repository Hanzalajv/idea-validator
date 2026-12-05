"""Unit and behavior tests for Module M8 (Idea Generator Agents)."""

from __future__ import annotations

import json

import httpx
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
from services.ideation.src.models import (
    CandidateIdea,
    NicheGap,
    OpenAIIdeationLLMClient,
    parse_json_payload,
)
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
        self.system_prompts: list[str] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str:
        _ = (user_prompt, model)
        self.calls += 1
        self.system_prompts.append(system_prompt)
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
    assert result.dropped_count == 1
    assert len(result.dropped_candidates) == 1
    dropped = result.dropped_candidates[0]
    assert dropped.idea_id == "idea_weak"
    assert dropped.title == "Generic PR Summary Bot"
    assert dropped.round == 1
    assert dropped.reason == "Generic PR summary bots already exist on GitHub Marketplace."
    assert dropped.evidence_ids == ["ev_gh_001"]
    assert result.history[0].accepted_objections == 1
    assert result.history[0].rejected_objections == 1


@pytest.mark.asyncio
async def test_json_sanitization_strips_fences_and_trailing_commas() -> None:
    evidence = _sample_evidence()
    niches = [
        NicheGap(
            niche_id="niche_ci",
            name="CI Failure Intelligence",
            trend_label="rising",
            gaps=["Missing cross-run flake clustering"],
        )
    ]

    fenced_with_trailing_commas = """Here are the candidates:
```json
{
  "ideas": [
    {
      "idea_id": "idea_clean_1",
      "title": "CI Triage Studio",
      "summary": "Clusters recurring CI failures with root-cause citations.",
      "target_user": "Python teams",
      "niche": "CI Failure Intelligence",
      "evidence_ids": ["ev_hn_001",],
      "gaps_addressed": ["Missing cross-run flake clustering",],
    },
  ],
}
```
Hope this helps!"""

    llm = ScriptedIdeationLLM(responses=[fenced_with_trailing_commas])
    ideas = await propose_ideas(
        profile=_sample_profile(),
        niches=niches,
        evidence=evidence,
        llm_client=llm,
        count=1,
    )
    assert llm.calls == 1
    assert len(ideas) == 1
    assert ideas[0].idea_id == "idea_clean_1"
    assert ideas[0].evidence_ids == ["ev_hn_001"]
    assert parse_json_payload('```json\n[\n  {"ok": true,},\n]\n```') == [{"ok": True}]


@pytest.mark.asyncio
async def test_json_decode_error_retries_and_hardens_openai_request() -> None:
    evidence = _sample_evidence()
    niches = [
        NicheGap(
            niche_id="niche_ci",
            name="CI Failure Intelligence",
            trend_label="rising",
            gaps=["Flake clustering"],
        )
    ]

    malformed = '{\n  ideas: [\n    {title: "unquoted"}\n  ]\n}'
    valid_after_retry = json.dumps(
        {
            "ideas": [
                {
                    "idea_id": "idea_retried",
                    "title": "Flake Cluster Bot",
                    "summary": "Automated CI flake clustering.",
                    "target_user": "Backend devs",
                    "niche": "CI Failure Intelligence",
                    "evidence_ids": ["ev_hn_001"],
                    "gaps_addressed": ["Flake clustering"],
                }
            ]
        }
    )

    llm = ScriptedIdeationLLM(responses=[malformed, valid_after_retry])
    ideas = await propose_ideas(
        profile=_sample_profile(),
        niches=niches,
        evidence=evidence,
        llm_client=llm,
        count=1,
    )
    assert llm.calls == 2
    assert "RFC 8259 JSON" in llm.system_prompts[1]
    assert ideas[0].idea_id == "idea_retried"

    sent_payloads: list[dict[str, object]] = []
    http_responses = [
        malformed,
        "```json\n{\n  \"ideas\": [{\"idea_id\": \"ok\",}],\n}\n```",
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        sent_payloads.append(json.loads(request.content.decode("utf-8")))
        content = http_responses.pop(0)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        openai_client = OpenAIIdeationLLMClient(
            base_url="https://mock.llm.local/v1",
            api_key="test-key",
            http_client=http_client,
        )
        raw_json = await openai_client.complete_json(
            system_prompt="Return JSON.",
            user_prompt="Generate ideas.",
            model="gemini-3.5-flash-lite",
        )

    assert len(sent_payloads) == 2
    assert sent_payloads[0]["response_format"] == {"type": "json_object"}
    assert int(sent_payloads[0]["max_tokens"]) >= 4096  # type: ignore[call-overload]
    retry_messages = sent_payloads[1]["messages"]
    assert isinstance(retry_messages, list)
    assert "RFC 8259 JSON" in str(retry_messages[0]["content"])
    assert json.loads(raw_json) == {"ideas": [{"idea_id": "ok"}]}
