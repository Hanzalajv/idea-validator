"""Find a minimal score improvement that makes the verdict robustly GO."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionName, DimensionScore, WhatIfSuggestion
from services.verdict.src.config import Settings
from services.verdict.src.engine import Evaluation, evaluate_scores
from services.verdict.src.scorer import DIMENSIONS
from services.verdict.src.stability import assess_stability

_GATED_DIMENSIONS: dict[DimensionName, str] = {
    "risk": "risk_floor",
    "feasibility": "feasibility_floor",
    "demand_pain": "demand_floor",
}


def _profile_feasibility_floor(profile: StudentProfile, floor: float) -> float:
    capacity_hours = profile.weeks_available * profile.hours_per_week * profile.team_size
    if capacity_hours < 40:
        floor = max(floor, 2.5)
    elif capacity_hours < 100:
        floor = max(floor, 2.25)
    if not profile.skills:
        floor = max(floor, 2.5)
    return floor


def _evidence_recommendation(
    evaluation: Evaluation, scores: list[DimensionScore], config: Mapping[str, Any]
) -> WhatIfSuggestion:
    sources = config.get("evidence_sources", {})
    known = sources if isinstance(sources, Mapping) else {}
    cited_ids = {
        evidence_id for item in scores for evidence_id in item.evidence_ids if evidence_id
    }
    supported = {evidence_id for evidence_id in cited_ids if evidence_id in known}
    platforms = {
        str(known[evidence_id]).casefold()
        for evidence_id in supported
        if isinstance(known[evidence_id], str)
    }
    missing_sources = max(
        0, int(evaluation.thresholds["min_evidence_sources"]) - len(supported)
    )
    missing_platforms = max(0, int(evaluation.thresholds["min_platforms"]) - len(platforms))
    actions: list[str] = []
    if missing_sources:
        actions.append(f"add {missing_sources} unique, cited evidence source(s)")
    if missing_platforms:
        actions.append(f"cover {missing_platforms} additional distinct platform(s)")
    if evaluation.confidence < evaluation.thresholds["min_confidence"]:
        actions.append(
            f"raise weighted confidence to at least "
            f"{evaluation.thresholds['min_confidence']:.2f}"
        )
    change = "First " + " and ".join(actions) + "; then recalculate the verdict."
    return WhatIfSuggestion(
        change=change,
        new_score=evaluation.score,
        new_verdict="INSUFFICIENT_EVIDENCE",
    )


def _robust_margin(
    scores: list[DimensionScore], weights: Mapping[DimensionName, float]
) -> float:
    confidence_by_dimension = {item.dimension: item.confidence for item in scores}
    return sum(
        (weights[dimension] / 100.0)
        * (0.25 + 0.25 * (1.0 - confidence_by_dimension[dimension]))
        * 20.0
        for dimension in DIMENSIONS
    )


def minimal_stable_go(
    scores: list[DimensionScore],
    profile: StudentProfile,
    config: Mapping[str, Any],
    settings: Settings,
) -> list[WhatIfSuggestion]:
    """Return the least total score increase needed for stable GO, if achievable."""
    current = evaluate_scores(scores, profile, config, settings)
    stable, _ = assess_stability(scores, profile, config, settings, current.verdict)
    if current.verdict == "GO" and stable == "STABLE":
        return [
            WhatIfSuggestion(
                change="No change needed; the idea already has a STABLE GO verdict.",
                new_score=current.score,
                new_verdict="GO",
            )
        ]
    if current.gates.evidence == "fail":
        return [_evidence_recommendation(current, scores, config)]

    changed = {item.dimension: item.score for item in scores}
    thresholds = current.thresholds
    dimension_scores = {item.dimension: item for item in scores}
    for dimension, threshold_key in _GATED_DIMENSIONS.items():
        floor = thresholds[threshold_key]
        if dimension == "feasibility":
            floor = _profile_feasibility_floor(profile, floor)
        robust_floor = floor + 0.25 + 0.25 * (
            1.0 - dimension_scores[dimension].confidence
        )
        changed[dimension] = max(changed[dimension], robust_floor)

    if any(value > 5.0 for value in changed.values()):
        raise ValueError("A STABLE GO is unreachable with dimension scores capped at 5")

    baseline = [
        item.model_copy(update={"score": changed[item.dimension]}) for item in scores
    ]
    candidate = evaluate_scores(baseline, profile, config, settings)
    required_score = thresholds["T_go"] + _robust_margin(baseline, candidate.weights)
    remaining = max(0.0, required_score - candidate.score)

    for dimension in sorted(DIMENSIONS, key=lambda item: candidate.weights[item], reverse=True):
        if remaining <= 1e-8:
            break
        contribution_per_point = candidate.weights[dimension] * 0.2
        available = 5.0 - changed[dimension]
        increase = min(available, remaining / contribution_per_point)
        changed[dimension] += increase
        remaining -= increase * contribution_per_point
    if remaining > 1e-7:
        raise ValueError("A STABLE GO is unreachable with the current score dimensions")

    candidate_scores = [
        item.model_copy(update={"score": min(5.0, changed[item.dimension])})
        for item in scores
    ]
    projected = evaluate_scores(candidate_scores, profile, config, settings)
    stability, _ = assess_stability(
        candidate_scores, profile, config, settings, projected.verdict
    )
    if projected.verdict != "GO" or stability != "STABLE":
        raise ValueError("A STABLE GO could not be verified for the projected scores")

    changes = [
        f"{dimension} {dimension_scores[dimension].score:.2f} to {changed[dimension]:.2f}"
        for dimension in DIMENSIONS
        if changed[dimension] - dimension_scores[dimension].score > 1e-5
    ]
    return [
        WhatIfSuggestion(
            change="Improve " + "; ".join(changes) + " to reach a robust GO.",
            new_score=projected.score,
            new_verdict="GO",
        )
    ]
