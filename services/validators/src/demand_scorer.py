"""Demand & Pain validation scorer covering dimension 'demand_pain'."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from libs.schemas import EvidenceItem, StudentProfile
from services.validators.src.base import score_dimension_with_abstention
from services.validators.src.scorer_client import ScorerClient, ScorerResult

_COMPLAINT_KEYWORDS: tuple[str, ...] = (
    "pain",
    "waste",
    "lose",
    "hours",
    "flaky",
    "manual",
    "slow",
    "broken",
    "frustrat",
    "problem",
    "issue",
    "cost",
    "struggle",
    "missing",
    "tedious",
)


def compute_demand_features(
    evidence: list[EvidenceItem],
) -> dict[str, float | int | str]:
    """Compute deterministic demand_pain numeric features from retrieved evidence."""
    n_sources = len(evidence)
    n_platforms = len({item.source for item in evidence})
    complaint_count = sum(
        1
        for item in evidence
        if any(kw in item.quote.lower() for kw in _COMPLAINT_KEYWORDS)
    )
    trend_growth = round(min(1.0, 0.08 * n_sources + 0.06 * complaint_count), 3)
    return {
        "n_sources": n_sources,
        "n_platforms": n_platforms,
        "complaint_count": complaint_count,
        "trend_growth": trend_growth,
    }


async def score_demand(
    *,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    scorer_client: ScorerClient,
    rubrics_dir: Path | None = None,
) -> list[ScorerResult]:
    """Score the 'demand_pain' dimension."""
    features = compute_demand_features(evidence)
    result = await score_dimension_with_abstention(
        dimension="demand_pain",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    return [result]
