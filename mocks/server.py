"""Lightweight deterministic FastAPI mock server (port 8099) for Member 1 services."""

from __future__ import annotations

import uvicorn
from fastapi import FastAPI

from libs.schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    FetchRequest,
    FetchResponse,
    GateResults,
    SearchRequest,
    SearchResponse,
    SensitivityResult,
    Verdict,
    VerdictRequest,
    WhatIfSuggestion,
)

app = FastAPI(
    title="Idea Validator Mock Server",
    version="0.1.0",
    description="Deterministic schema-valid mocks for M5, M6, M7, and M11.",
)

_MOCK_EVIDENCE: list[EvidenceItem] = [
    EvidenceItem(
        evidence_id="ev_hn_001",
        card_id="card_hn_101",
        quote="Teams lose 4+ hours every week manually triaging flaky CI builds.",
        source="hackernews",
        url="https://news.ycombinator.com/item?id=401001",
        retrieved_at="2026-12-02T10:00:00Z",
    ),
    EvidenceItem(
        evidence_id="ev_hn_002",
        card_id="card_hn_102",
        quote=(
            "Ask HN: How do small teams automate root-cause grouping for GitHub Actions?"
        ),
        source="hackernews",
        url="https://news.ycombinator.com/item?id=401002",
        retrieved_at="2026-12-02T10:00:01Z",
    ),
    EvidenceItem(
        evidence_id="ev_gh_001",
        card_id="card_gh_201",
        quote="Open-source CI log classifier with 1.2k stars, unmaintained since 2024.",
        source="github",
        url="https://github.com/example/ci-log-classifier",
        retrieved_at="2026-12-02T10:00:02Z",
    ),
    EvidenceItem(
        evidence_id="ev_gh_002",
        card_id="card_gh_202",
        quote="GitHub Action summarizing pytest tracebacks directly inside PR comments.",
        source="github",
        url="https://github.com/example/pytest-pr-summary",
        retrieved_at="2026-12-02T10:00:03Z",
    ),
]

_MOCK_NICHES: list[dict[str, object]] = [
    {
        "id": "niche_ci_triage",
        "name": "CI Failure Triage & Flaky Test Intelligence",
        "size": 142,
        "trend_slope": 0.42,
        "trend_label": "rising",
        "status": "active",
        "gaps": [
            "Lack of cross-run flake clustering for small monorepos",
            "Existing enterprise tools require heavy self-hosted agents",
        ],
    },
    {
        "id": "niche_local_rag_eval",
        "name": "Local-First RAG & Agent Evaluation Suites",
        "size": 98,
        "trend_slope": 0.61,
        "trend_label": "breakout",
        "status": "active",
        "gaps": [
            "Few lightweight regression harnesses for offline evaluation",
            "Missing cost-per-claim attribution in open-source tools",
        ],
    },
    {
        "id": "niche_compliance_docs",
        "name": "Automated Security & SOC2 Evidence Collectors",
        "size": 215,
        "trend_slope": 0.08,
        "trend_label": "steady",
        "status": "crowded",
        "gaps": [
            "High pricing barrier for 5-person seed startups",
        ],
    },
]


def _build_borderline_verdict(idea_id: str, version: int, run_id: str) -> Verdict:
    """Return the deterministic 70.5 BORDERLINE worked example verdict."""
    weights: dict[DimensionName, float] = {
        "demand_pain": 25.0,
        "competition": 20.0,
        "differentiation": 20.0,
        "feasibility": 15.0,
        "risk": 15.0,
        "learning": 5.0,
    }
    scores = [
        DimensionScore(
            dimension="demand_pain",
            score=4.0,
            confidence=0.84,
            evidence_ids=["ev_hn_001", "ev_hn_002"],
            features={"mentions_30d": 18, "platform_count": 2},
            reason="Recurring pain around flaky CI triage is well-evidenced on HN.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
        DimensionScore(
            dimension="competition",
            score=2.5,
            confidence=0.76,
            evidence_ids=["ev_gh_001", "ev_gh_002"],
            features={"active_competitors": 6, "oss_alternatives": 2},
            reason="Several existing CI summary tools compete in the same workflow.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
        DimensionScore(
            dimension="differentiation",
            score=3.5,
            confidence=0.72,
            evidence_ids=["ev_gh_001"],
            features={"gap_match_score": 0.71},
            reason="Cross-PR flake clustering offers clear angle over simple log summaries.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
        DimensionScore(
            dimension="feasibility",
            score=4.0,
            confidence=0.88,
            evidence_ids=["ev_gh_002"],
            features={"estimated_weeks": 5, "stack_match": 0.9},
            reason="Fits Python/FastAPI + GitHub Actions webhook scope within timeline.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
        DimensionScore(
            dimension="risk",
            score=3.5,
            confidence=0.74,
            evidence_ids=["ev_hn_002"],
            features={"llm_cost_risk": "low", "privacy_risk": "medium"},
            reason="Requires careful log redaction for secrets before LLM analysis.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
        DimensionScore(
            dimension="learning",
            score=4.0,
            confidence=0.85,
            evidence_ids=["ev_gh_002"],
            features={"new_skills": 2},
            reason="Strong applied practice with webhooks, log parsing, and evals.",
            rubric_version="v1.0",
            model="mock-scorer-v1",
        ),
    ]
    return Verdict(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        verdict="GO",
        stability="BORDERLINE",
        score=70.5,
        confidence=0.80,
        gates=GateResults(
            evidence="pass",
            feasibility="pass",
            risk="pass",
            duplicate="pass",
            details={
                "evidence": "4 evidence items across hackernews and github",
                "feasibility": "Fits within builder capacity",
            },
        ),
        weights=weights,
        thresholds={
            "T_go": 70.0,
            "T_no": 50.0,
            "floor": 1.5,
            "min_confidence": 0.5,
        },
        scores=scores,
        weakest_dimension="competition",
        what_would_make_go=[
            WhatIfSuggestion(
                change=(
                    "Focus exclusively on Python monorepo flake clustering "
                    "to raise competition score to 3.5"
                ),
                new_score=74.5,
                new_verdict="GO",
            )
        ],
        sensitivity=SensitivityResult(
            runs=10,
            flipped=3,
            flipped_by=["competition", "differentiation"],
        ),
        versions={"rubric": "v1.0", "config": "v1.0", "mock": "0.1.0"},
    )


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    """Readiness check endpoint."""
    return {"status": "ready"}


@app.post("/search", response_model=SearchResponse)
def search(req: SearchRequest) -> SearchResponse:
    """Mock M6 Knowledge Base search returning 4 EvidenceItem objects across 2 platforms."""
    items = _MOCK_EVIDENCE[: req.top_k]
    return SearchResponse(items=items, total=len(items))


@app.get("/niches")
def niches() -> dict[str, list[dict[str, object]]]:
    """Mock M7 Analyst endpoint returning 3 sample niches with gaps and trend labels."""
    return {"niches": _MOCK_NICHES}


@app.post("/verdict", response_model=Verdict)
def verdict(req: VerdictRequest) -> Verdict:
    """Mock M11 Verdict Engine returning the 70.5 BORDERLINE worked example."""
    return _build_borderline_verdict(req.idea_id, req.version, req.run_id)


@app.post("/whatif", response_model=Verdict)
def whatif(req: VerdictRequest) -> Verdict:
    """Mock M11 What-If endpoint returning the 70.5 BORDERLINE worked example."""
    return _build_borderline_verdict(req.idea_id, req.version, req.run_id)


@app.post("/fetch", response_model=FetchResponse)
def fetch(req: FetchRequest) -> FetchResponse:
    """Mock M5 Tool Layer endpoint returning sanitized plain-text content."""
    sample_text = (
        f"Sanitized content fetched from {req.url}. "
        "Developers discuss recurring CI flakiness and automated triage workflows."
    )[: req.max_chars]
    return FetchResponse(
        url=req.url,
        status_code=200,
        content_type="text/plain",
        text=sample_text,
        sanitized=True,
        fetched_at="2026-12-02T10:00:00Z",
    )


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8099)
