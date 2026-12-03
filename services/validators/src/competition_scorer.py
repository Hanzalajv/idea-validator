"""Competition & Differentiation validation scorer."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from libs.schemas import EvidenceItem, StudentProfile
from services.validators.src.base import score_dimension_with_abstention
from services.validators.src.scorer_client import ScorerClient, ScorerResult

_COMPETITOR_MARKERS: tuple[str, ...] = (
    "competitor",
    "alternative",
    "existing",
    "already",
    "tool",
    "platform",
    "bot",
    "saas",
    "open-source",
)
_GAP_MARKERS: tuple[str, ...] = (
    "lack",
    "missing",
    "gap",
    "unmaintained",
    "manual",
    "expensive",
    "overbuilt",
    "offline",
)


def compute_competition_features(
    evidence: list[EvidenceItem],
) -> dict[str, float | int | str]:
    """Compute deterministic competition features from evidence."""
    competitor_count = sum(
        1
        for item in evidence
        if any(marker in item.quote.lower() for marker in _COMPETITOR_MARKERS)
    )
    oss_alternatives = sum(1 for item in evidence if item.source.lower() == "github")
    funded_incumbents = sum(
        1
        for item in evidence
        if "funded" in item.quote.lower() or "enterprise" in item.quote.lower()
    )
    market_saturation = round(min(1.0, competitor_count / max(1, len(evidence) + 2)), 3)
    return {
        "competitor_count": competitor_count,
        "oss_alternatives": oss_alternatives,
        "funded_incumbents": funded_incumbents,
        "market_saturation": market_saturation,
    }


def compute_differentiation_features(
    evidence: list[EvidenceItem],
) -> dict[str, float | int | str]:
    """Compute deterministic differentiation features from evidence."""
    gap_hits = sum(
        1
        for item in evidence
        if any(marker in item.quote.lower() for marker in _GAP_MARKERS)
    )
    n = max(1, len(evidence))
    gap_match_score = round(min(1.0, gap_hits / n), 3)
    niche_overlap_ratio = round(max(0.0, 1.0 - gap_match_score * 0.6), 3)
    switching_barrier = round(min(1.0, 0.25 * gap_hits), 3)
    return {
        "gap_match_score": gap_match_score,
        "unique_wedge_count": gap_hits,
        "niche_overlap_ratio": niche_overlap_ratio,
        "switching_barrier": switching_barrier,
    }


async def score_competition_and_differentiation(
    *,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    scorer_client: ScorerClient,
    rubrics_dir: Path | None = None,
) -> list[ScorerResult]:
    """Score 'competition' and 'differentiation' dimensions."""
    comp_features = compute_competition_features(evidence)
    diff_features = compute_differentiation_features(evidence)

    comp_task = score_dimension_with_abstention(
        dimension="competition",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=comp_features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    diff_task = score_dimension_with_abstention(
        dimension="differentiation",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=diff_features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    comp_res, diff_res = await asyncio.gather(comp_task, diff_task)
    return [comp_res, diff_res]
