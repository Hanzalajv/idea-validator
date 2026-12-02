"""Validation tests for all shared Pydantic v2 schemas in libs/schemas/."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from libs.schemas import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionScore,
    EvidenceItem,
    FetchRequest,
    FetchResponse,
    GateResults,
    IdeaCard,
    ScoreRequest,
    SearchRequest,
    SearchResponse,
    SensitivityResult,
    StudentProfile,
    TraceRecord,
    Verdict,
    VerdictRequest,
    WhatIfSuggestion,
)


def _sample_evidence() -> dict[str, Any]:
    return {
        "evidence_id": "ev_001",
        "card_id": "card_hn_101",
        "quote": "Teams spend 4+ hours per week manually triaging flaky CI logs.",
        "source": "hackernews",
        "url": "https://news.ycombinator.com/item?id=123456",
        "retrieved_at": "2026-12-02T10:00:00Z",
    }


def _sample_profile() -> dict[str, Any]:
    return {
        "user_id": "user_42",
        "skills": ["python", "fastapi", "react"],
        "weeks_available": 8,
        "hours_per_week": 15,
        "team_size": 2,
        "compute": "laptop",
        "goal": "portfolio",
        "interests": ["devtools", "ai-agents"],
    }


def _sample_dimension_score(dimension: str = "demand_pain") -> dict[str, Any]:
    return {
        "dimension": dimension,
        "score": 3.8,
        "confidence": 0.82,
        "evidence_ids": ["ev_001"],
        "features": {"mentions_30d": 14, "avg_upvotes": 42.5, "trend": "rising"},
        "reason": "Clear recurring developer pain across HN threads.",
        "rubric_version": "v1.0",
        "model": "gpt-4o-mini",
    }


def _sample_verdict() -> dict[str, Any]:
    return {
        "idea_id": "idea_001",
        "version": 1,
        "run_id": "run_20261202_001",
        "verdict": "GO",
        "stability": "BORDERLINE",
        "score": 70.5,
        "confidence": 0.78,
        "gates": {
            "evidence": "pass",
            "feasibility": "pass",
            "risk": "pass",
            "duplicate": "pass",
            "details": {"evidence": "4 items across 2 platforms"},
        },
        "weights": {
            "demand_pain": 25.0,
            "competition": 20.0,
            "differentiation": 20.0,
            "feasibility": 15.0,
            "risk": 15.0,
            "learning": 5.0,
        },
        "thresholds": {"T_go": 70.0, "T_no": 50.0, "floor": 1.5, "min_confidence": 0.5},
        "scores": [
            _sample_dimension_score("demand_pain"),
            _sample_dimension_score("feasibility"),
        ],
        "weakest_dimension": "competition",
        "what_would_make_go": [
            {
                "change": "Narrow ICP to GitHub Actions monorepo maintainers",
                "new_score": 76.0,
                "new_verdict": "GO",
            }
        ],
        "sensitivity": {
            "runs": 10,
            "flipped": 3,
            "flipped_by": ["competition", "differentiation"],
        },
        "versions": {"rubric": "v1.0", "config": "v1.0"},
    }


def test_idea_card_and_evidence_item_valid() -> None:
    card_json = json.dumps(
        {
            "id": "card_hn_101",
            "name": "CI Triage Bot",
            "summary": "Summarizes flaky CI logs directly on PRs.",
            "problem": "Developers waste hours reading noisy CI logs.",
            "customer": "Small engineering teams using GitHub Actions",
            "niche_tags": ["devtools", "ci-cd"],
            "stage": "launched",
            "funding_usd": None,
            "source": "hackernews",
            "url": "https://news.ycombinator.com/item?id=123456",
            "published_at": "2026-11-15T12:00:00Z",
            "fetched_at": "2026-12-02T10:00:00Z",
            "text": "Full normalized text of the Show HN post.",
        }
    )
    card = IdeaCard.model_validate_json(card_json)
    assert card.stage == "launched"
    assert card.funding_usd is None

    ev = EvidenceItem.model_validate_json(json.dumps(_sample_evidence()))
    assert ev.evidence_id == "ev_001"


def test_student_profile_valid_and_invalid() -> None:
    profile = StudentProfile.model_validate_json(json.dumps(_sample_profile()))
    assert profile.goal == "portfolio"

    bad_weeks = _sample_profile()
    bad_weeks["weeks_available"] = 0
    with pytest.raises(ValidationError):
        StudentProfile.model_validate(bad_weeks)

    bad_compute = _sample_profile()
    bad_compute["compute"] = "supercomputer"
    with pytest.raises(ValidationError):
        StudentProfile.model_validate(bad_compute)


def test_verdict_and_dimension_score_valid() -> None:
    gate = GateResults.model_validate(_sample_verdict()["gates"])
    assert gate.evidence == "pass"

    suggestion = WhatIfSuggestion.model_validate(_sample_verdict()["what_would_make_go"][0])
    assert suggestion.new_verdict == "GO"

    sensitivity = SensitivityResult.model_validate(_sample_verdict()["sensitivity"])
    assert sensitivity.runs == 10

    verdict = Verdict.model_validate_json(json.dumps(_sample_verdict()))
    assert verdict.score == 70.5
    assert verdict.stability == "BORDERLINE"


def test_invalid_dimension_score_above_5_raises() -> None:
    bad_score = _sample_dimension_score()
    bad_score["score"] = 5.5
    with pytest.raises(ValidationError):
        DimensionScore.model_validate(bad_score)

    bad_low = _sample_dimension_score()
    bad_low["score"] = -0.1
    with pytest.raises(ValidationError):
        DimensionScore.model_validate(bad_low)


def test_invalid_verdict_value_raises() -> None:
    bad_verdict = _sample_verdict()
    bad_verdict["verdict"] = "MAYBE"
    with pytest.raises(ValidationError):
        Verdict.model_validate(bad_verdict)

    bad_stability = _sample_verdict()
    bad_stability["stability"] = "VOLATILE"
    with pytest.raises(ValidationError):
        Verdict.model_validate(bad_stability)

    bad_total_score = _sample_verdict()
    bad_total_score["score"] = 105.0
    with pytest.raises(ValidationError):
        Verdict.model_validate(bad_total_score)


def test_trace_record_valid_and_invalid() -> None:
    trace_json = json.dumps(
        {
            "run_id": "run_20261202_001",
            "step_id": 1,
            "parent_step": None,
            "agent": "kb",
            "kind": "tool_call",
            "tool": "qdrant.search",
            "input": "CI triage devtools",
            "output": "4 evidence items",
            "tokens_in": 0,
            "tokens_out": 0,
            "cost_usd": 0.0,
            "latency_ms": 42,
            "retries": 0,
            "model": None,
            "cache_hit": False,
            "error": None,
            "ts": "2026-12-02T10:00:01Z",
        }
    )
    trace = TraceRecord.model_validate_json(trace_json)
    assert trace.kind == "tool_call"

    with pytest.raises(ValidationError):
        TraceRecord.model_validate({**json.loads(trace_json), "kind": "unknown"})


def test_api_contracts_valid() -> None:
    fetch_req = FetchRequest.model_validate_json(json.dumps({"url": "https://example.com"}))
    assert fetch_req.max_chars == 8000

    fetch_resp = FetchResponse.model_validate_json(
        json.dumps(
            {
                "url": "https://example.com",
                "status_code": 200,
                "content_type": "text/plain",
                "text": "Sanitized page summary.",
                "sanitized": True,
                "fetched_at": "2026-12-02T10:00:00Z",
            }
        )
    )
    assert fetch_resp.sanitized is True

    search_req = SearchRequest.model_validate_json(
        json.dumps({"query": "ci log triage", "filters": {"source": "github"}, "top_k": 4})
    )
    assert search_req.top_k == 4

    search_resp = SearchResponse.model_validate_json(
        json.dumps({"items": [_sample_evidence()], "total": 1})
    )
    assert len(search_resp.items) == 1

    score_req = ScoreRequest.model_validate_json(
        json.dumps(
            {
                "rubric": {"dimension": "demand_pain", "version": "v1.0"},
                "idea": "CI log triage assistant",
                "profile": _sample_profile(),
                "evidence": [_sample_evidence()],
            }
        )
    )
    assert score_req.profile.user_id == "user_42"

    verdict_req = VerdictRequest.model_validate_json(
        json.dumps(
            {
                "idea_id": "idea_001",
                "version": 1,
                "run_id": "run_20261202_001",
                "scores": [_sample_dimension_score()],
                "profile": _sample_profile(),
                "config": {"T_go": 70, "T_no": 50},
            }
        )
    )
    assert verdict_req.version == 1

    check_req = ClaimCheckRequest.model_validate_json(
        json.dumps(
            {
                "claims": ["Teams spend 4+ hours per week triaging flaky CI logs."],
                "evidence": [_sample_evidence()],
                "verdict": _sample_verdict(),
            }
        )
    )
    assert len(check_req.claims) == 1

    check_resp = ClaimCheckResponse.model_validate_json(
        json.dumps(
            {
                "passed": True,
                "unsupported_claims": [],
                "checked_count": 1,
                "details": [],
            }
        )
    )
    assert check_resp.passed is True
