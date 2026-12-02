"""Tests verifying every mock endpoint returns HTTP 200 and validates against libs/schemas/."""

from __future__ import annotations

from fastapi.testclient import TestClient

from libs.schemas import FetchResponse, SearchResponse, Verdict
from mocks.server import app

client = TestClient(app)


def _sample_verdict_request() -> dict[str, object]:
    return {
        "idea_id": "idea_ci_001",
        "version": 1,
        "run_id": "run_mock_001",
        "scores": [
            {
                "dimension": "demand_pain",
                "score": 4.0,
                "confidence": 0.84,
                "evidence_ids": ["ev_hn_001"],
                "features": {"mentions_30d": 18},
                "reason": "Strong developer demand.",
                "rubric_version": "v1.0",
                "model": "mock-scorer-v1",
            }
        ],
        "profile": {
            "user_id": "user_1",
            "skills": ["python", "fastapi", "react"],
            "weeks_available": 8,
            "hours_per_week": 15,
            "team_size": 2,
            "compute": "laptop",
            "goal": "startup",
            "interests": ["devtools"],
        },
        "config": {"T_go": 70, "T_no": 50},
    }


def test_health_and_ready() -> None:
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready"}


def test_search_returns_four_items_across_two_platforms() -> None:
    resp = client.post("/search", json={"query": "flaky ci triage", "filters": {}, "top_k": 10})
    assert resp.status_code == 200
    parsed = SearchResponse.model_validate(resp.json())
    assert len(parsed.items) == 4
    assert {item.source for item in parsed.items} == {"hackernews", "github"}


def test_niches_returns_three_samples_with_gaps_and_trends() -> None:
    resp = client.get("/niches")
    assert resp.status_code == 200
    body = resp.json()
    niches = body["niches"]
    assert len(niches) == 3
    for niche in niches:
        assert "trend_label" in niche
        assert isinstance(niche["gaps"], list) and len(niche["gaps"]) >= 1


def test_verdict_and_whatif_validate_against_verdict_schema() -> None:
    payload = _sample_verdict_request()

    verdict_resp = client.post("/verdict", json=payload)
    assert verdict_resp.status_code == 200
    verdict_obj = Verdict.model_validate(verdict_resp.json())
    assert verdict_obj.score == 70.5
    assert verdict_obj.stability == "BORDERLINE"
    assert verdict_obj.idea_id == "idea_ci_001"

    whatif_resp = client.post("/whatif", json=payload)
    assert whatif_resp.status_code == 200
    whatif_obj = Verdict.model_validate(whatif_resp.json())
    assert whatif_obj.score == 70.5
    assert whatif_obj.stability == "BORDERLINE"


def test_fetch_returns_sanitized_text() -> None:
    resp = client.post("/fetch", json={"url": "https://news.ycombinator.com/item?id=401001"})
    assert resp.status_code == 200
    parsed = FetchResponse.model_validate(resp.json())
    assert parsed.sanitized is True
    assert parsed.status_code == 200
    assert len(parsed.text) > 0
