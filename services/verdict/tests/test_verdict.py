"""Tests for M11 weighted verdicts, hard gates, sensitivity, and what-if results."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from libs.schemas import Verdict
from services.verdict.src.config import Settings
from services.verdict.src.main import create_app

_DIMENSIONS = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)


def _request(
    *,
    scores: dict[str, float] | None = None,
    evidence_sources: dict[str, str] | None = None,
    goal: str = "startup",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    score_values = scores or dict.fromkeys(_DIMENSIONS, 4.0)
    evidence_sources = evidence_sources or {
        "ev_hn_1": "hackernews",
        "ev_gh_1": "github",
        "ev_rd_1": "reddit",
    }
    payload_config = {
        "evidence_sources": evidence_sources,
        "T_go": 70.0,
        "T_no": 50.0,
    }
    if config:
        payload_config.update(config)
    return {
        "idea_id": "idea_test",
        "version": 1,
        "run_id": "run_test",
        "scores": [
            {
                "dimension": dimension,
                "score": score_values[dimension],
                "confidence": 0.9,
                "evidence_ids": list(evidence_sources),
                "features": {},
                "reason": f"Test score for {dimension}",
                "rubric_version": "v1.0",
                "model": "test",
            }
            for dimension in _DIMENSIONS
        ],
        "profile": {
            "user_id": "user_test",
            "skills": ["python"],
            "weeks_available": 12,
            "hours_per_week": 15,
            "team_size": 2,
            "compute": "laptop",
            "goal": goal,
            "interests": ["testing"],
        },
        "config": payload_config,
    }


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app(Settings(agentops_url="")))


def test_clear_go_is_stable(client: TestClient) -> None:
    response = client.post("/verdict", json=_request())
    assert response.status_code == 200
    verdict = Verdict.model_validate(response.json())
    assert verdict.verdict == "GO"
    assert verdict.stability == "STABLE"
    assert verdict.gates.evidence == "pass"


@pytest.mark.parametrize(
    ("score", "expected"),
    [(3.2, "PIVOT"), (2.0, "NO-GO")],
)
def test_pivot_and_low_score_no_go(
    client: TestClient, score: float, expected: str
) -> None:
    response = client.post(
        "/verdict",
        json=_request(scores=dict.fromkeys(_DIMENSIONS, score)),
    )
    assert response.status_code == 200
    assert response.json()["verdict"] == expected


@pytest.mark.parametrize(
    ("dimension", "score", "gate"),
    [
        ("risk", 1.0, "risk"),
        ("feasibility", 1.0, "feasibility"),
        ("demand_pain", 1.0, "demand"),
    ],
)
def test_risk_and_feasibility_hard_gates(
    client: TestClient, dimension: str, score: float, gate: str
) -> None:
    scores = dict.fromkeys(_DIMENSIONS, 4.5)
    scores[dimension] = score
    response = client.post("/verdict", json=_request(scores=scores))
    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "NO-GO"
    if gate == "demand":
        assert body["gates"]["details"]["demand"].startswith("fail:")
    else:
        assert body["gates"][gate] == "fail"


@pytest.mark.parametrize(
    "evidence_sources",
    [
        {"ev_hn_1": "hackernews", "ev_hn_2": "hackernews"},
        {"ev_hn_1": "hackernews", "ev_hn_2": "hackernews", "ev_hn_3": "hackernews"},
    ],
)
def test_insufficient_evidence_never_guesses_go_or_no_go(
    client: TestClient, evidence_sources: dict[str, str]
) -> None:
    response = client.post(
        "/verdict",
        json=_request(evidence_sources=evidence_sources),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert body["gates"]["evidence"] == "fail"


def test_borderline_names_sensitive_dimension(client: TestClient) -> None:
    scores = dict.fromkeys(_DIMENSIONS, 4.0)
    scores["risk"] = 2.1
    response = client.post("/verdict", json=_request(scores=scores))
    assert response.status_code == 200
    body = response.json()
    assert body["stability"] == "BORDERLINE"
    assert "risk" in body["sensitivity"]["flipped_by"]


def test_whatif_finds_minimal_change_for_stable_go(client: TestClient) -> None:
    response = client.post(
        "/whatif",
        json=_request(scores=dict.fromkeys(_DIMENSIONS, 3.0)),
    )
    assert response.status_code == 200
    verdict = Verdict.model_validate(response.json())
    assert verdict.what_would_make_go
    suggestion = verdict.what_would_make_go[0]
    assert suggestion.new_verdict == "GO"
    assert suggestion.new_score >= verdict.thresholds["T_go"] + 5.5
    assert "Improve " in suggestion.change


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_environment_threshold_overrides_request_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VERDICT_T_GO", "75")
    settings = Settings.from_env()
    response = TestClient(create_app(settings)).post("/verdict", json=_request())
    assert response.status_code == 200
    assert response.json()["thresholds"]["T_go"] == 75.0
