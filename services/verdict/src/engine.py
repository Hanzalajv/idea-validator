"""Core verdict evaluation shared by the API, stability check, and what-if tool."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionName, DimensionScore, GateResults, VerdictLabel
from services.verdict.src.config import Settings
from services.verdict.src.gates import check_gates
from services.verdict.src.scorer import weighted_confidence, weighted_score, weights_for


@dataclass(frozen=True)
class Evaluation:
    """Calculated verdict components before assembling the public response model."""

    score: float
    confidence: float
    weights: dict[DimensionName, float]
    gates: GateResults
    thresholds: dict[str, float]
    verdict: VerdictLabel


def determine_verdict(
    score: float,
    confidence: float,
    gates: GateResults,
    thresholds: Mapping[str, float],
    scores: list[DimensionScore],
) -> VerdictLabel:
    """Apply evidence abstention, hard gates, then the weighted-score thresholds."""
    if gates.evidence == "fail" or confidence < thresholds["min_confidence"]:
        return "INSUFFICIENT_EVIDENCE"
    if gates.risk == "fail" or gates.feasibility == "fail":
        return "NO-GO"
    demand_score = next(item.score for item in scores if item.dimension == "demand_pain")
    if demand_score < thresholds["demand_floor"]:
        return "NO-GO"
    if score >= thresholds["T_go"]:
        return "GO"
    if score >= thresholds["T_no"]:
        return "PIVOT"
    return "NO-GO"


def evaluate_scores(
    scores: list[DimensionScore],
    profile: StudentProfile,
    config: Mapping[str, Any],
    settings: Settings,
) -> Evaluation:
    """Validate all six dimensions and calculate their deterministic verdict."""
    weights = weights_for(profile, config)
    score = weighted_score(scores, weights)
    confidence = weighted_confidence(scores, weights)
    gates, thresholds = check_gates(scores, profile, config, settings, confidence)
    verdict = determine_verdict(score, confidence, gates, thresholds, scores)
    return Evaluation(
        score=score,
        confidence=confidence,
        weights=weights,
        gates=gates,
        thresholds=thresholds,
        verdict=verdict,
    )
