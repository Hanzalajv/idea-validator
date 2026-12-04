"""Hard-gate evaluation for evidence quality and minimum viability."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionScore, GateResults
from services.verdict.src.config import Settings


def effective_thresholds(
    settings: Settings, config: Mapping[str, Any]
) -> dict[str, float]:
    """Use environment settings as defaults and apply request-specific overrides."""
    thresholds = {
        "T_go": settings.t_go,
        "T_no": settings.t_no,
        "floor": settings.score_floor,
        "min_confidence": settings.min_confidence,
        "min_evidence_sources": float(settings.min_evidence_sources),
        "min_platforms": float(settings.min_platforms),
        "risk_floor": settings.risk_floor,
        "feasibility_floor": settings.feasibility_floor,
        "demand_floor": settings.demand_floor,
    }
    for key in thresholds:
        if key in config:
            thresholds[key] = float(config[key])
    thresholds.update(settings.threshold_overrides)

    if not 0.0 <= thresholds["T_no"] < thresholds["T_go"] <= 100.0:
        raise ValueError("Verdict thresholds must satisfy 0 <= T_no < T_go <= 100")
    if not 0.0 <= thresholds["min_confidence"] <= 1.0:
        raise ValueError("min_confidence must be between 0 and 1")
    for key in ("floor", "risk_floor", "feasibility_floor", "demand_floor"):
        if not 0.0 <= thresholds[key] <= 5.0:
            raise ValueError(f"{key} must be between 0 and 5")
    if thresholds["min_evidence_sources"] < 1 or thresholds["min_platforms"] < 1:
        raise ValueError("Evidence and platform minimums must be positive")
    return thresholds


def _evidence_sources(config: Mapping[str, Any]) -> dict[str, str]:
    """Read evidence ID-to-platform metadata from the existing request config field."""
    sources = config.get("evidence_sources", {})
    if not isinstance(sources, Mapping):
        raise ValueError("config.evidence_sources must map evidence IDs to source names")
    result: dict[str, str] = {}
    for evidence_id, source in sources.items():
        if isinstance(evidence_id, str) and isinstance(source, str) and source.strip():
            result[evidence_id] = source.strip().casefold()
    return result


def check_gates(
    scores: list[DimensionScore],
    profile: StudentProfile,
    config: Mapping[str, Any],
    settings: Settings,
    confidence: float,
) -> tuple[GateResults, dict[str, float]]:
    """Evaluate the evidence, risk, feasibility, and demand gates."""
    thresholds = effective_thresholds(settings, config)
    by_dimension = {score.dimension: score for score in scores}

    cited_ids = {
        evidence_id
        for dimension_score in scores
        for evidence_id in dimension_score.evidence_ids
        if evidence_id.strip()
    }
    evidence_sources = _evidence_sources(config)
    supported_ids = cited_ids.intersection(evidence_sources)
    platforms = {evidence_sources[evidence_id] for evidence_id in supported_ids}
    evidence_ok = (
        len(supported_ids) >= thresholds["min_evidence_sources"]
        and len(platforms) >= thresholds["min_platforms"]
        and confidence >= thresholds["min_confidence"]
    )

    capacity_hours = profile.weeks_available * profile.hours_per_week * profile.team_size
    feasibility_floor = thresholds["feasibility_floor"]
    if capacity_hours < 40:
        feasibility_floor = max(feasibility_floor, 2.5)
    elif capacity_hours < 100:
        feasibility_floor = max(feasibility_floor, 2.25)
    if not profile.skills:
        feasibility_floor = max(feasibility_floor, 2.5)

    risk_score = by_dimension["risk"].score
    feasibility_score = by_dimension["feasibility"].score
    demand_score = by_dimension["demand_pain"].score
    risk_ok = risk_score >= thresholds["risk_floor"]
    feasibility_ok = feasibility_score >= feasibility_floor
    demand_ok = demand_score >= thresholds["demand_floor"]

    details = {
        "evidence": (
            f"{len(supported_ids)} unique cited evidence sources across "
            f"{len(platforms)} distinct platforms; confidence {confidence:.2f} "
            f"(minimum {thresholds['min_confidence']:.2f})"
        ),
        "risk": (
            f"Risk score {risk_score:.2f}; required at least "
            f"{thresholds['risk_floor']:.2f}"
        ),
        "feasibility": (
            f"Feasibility score {feasibility_score:.2f}; profile-adjusted floor "
            f"{feasibility_floor:.2f} for {capacity_hours} available team-hours"
        ),
        "demand": (
            f"{'pass' if demand_ok else 'fail'}: demand/pain score {demand_score:.2f}; "
            f"required at least "
            f"{thresholds['demand_floor']:.2f}"
        ),
        "duplicate": "No duplicate gate is configured.",
    }
    gates = GateResults(
        evidence="pass" if evidence_ok else "fail",
        feasibility="pass" if feasibility_ok else "fail",
        risk="pass" if risk_ok else "fail",
        duplicate="pass",
        details=details,
    )
    return gates, thresholds
