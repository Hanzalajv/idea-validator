"""Deterministic weighted aggregation of the six verdict dimensions."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

import yaml

from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionName, DimensionScore

DIMENSIONS: tuple[DimensionName, ...] = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)


def _load_goal_weights() -> dict[str, dict[DimensionName, float]]:
    config_path = Path(__file__).resolve().parents[3] / "config" / "verdict_defaults.yaml"
    with config_path.open(encoding="utf-8") as config_file:
        defaults = yaml.safe_load(config_file)
    raw_weights = defaults.get("weights") if isinstance(defaults, dict) else None
    if not isinstance(raw_weights, dict):
        raise ValueError(f"Missing weights in verdict defaults: {config_path}")

    result: dict[str, dict[DimensionName, float]] = {}
    for goal in ("startup", "portfolio", "course_project"):
        goal_weights = raw_weights.get(goal)
        if not isinstance(goal_weights, dict) or set(goal_weights) != set(DIMENSIONS):
            raise ValueError(f"Invalid {goal} weights in verdict defaults")
        result[goal] = {
            dimension: float(goal_weights[dimension]) for dimension in DIMENSIONS
        }
    return result


GOAL_WEIGHTS = _load_goal_weights()


def weights_for(
    profile: StudentProfile, config: Mapping[str, object] | None = None
) -> dict[DimensionName, float]:
    """Return normalized percentage weights, allowing request-level policy overrides."""
    raw: object = GOAL_WEIGHTS[profile.goal]
    if config is not None and "weights" in config:
        configured = config["weights"]
        if not isinstance(configured, Mapping):
            raise ValueError("config.weights must be a dimension mapping")
        if profile.goal in configured and isinstance(configured[profile.goal], Mapping):
            raw = configured[profile.goal]
        else:
            raw = configured

    if not isinstance(raw, Mapping) or set(raw) != set(DIMENSIONS):
        raise ValueError("Weights must define each of the six score dimensions")
    values = {dimension: float(cast(float, raw[dimension])) for dimension in DIMENSIONS}
    if any(value < 0.0 for value in values.values()):
        raise ValueError("Weights must be non-negative")
    total = sum(values.values())
    if total <= 0.0:
        raise ValueError("At least one dimension weight must be positive")
    return {dimension: values[dimension] * 100.0 / total for dimension in DIMENSIONS}


def _scores_by_dimension(
    scores: list[DimensionScore],
) -> dict[DimensionName, DimensionScore]:
    by_dimension = {score.dimension: score for score in scores}
    if len(by_dimension) != len(scores) or set(by_dimension) != set(DIMENSIONS):
        raise ValueError("Exactly one score for each of the six dimensions is required")
    return by_dimension


def weighted_score(
    scores: list[DimensionScore], weights: Mapping[DimensionName, float]
) -> float:
    """Convert the weighted 0–5 dimension scores to a deterministic 0–100 score."""
    by_dimension = _scores_by_dimension(scores)
    total = sum(
        (by_dimension[dimension].score / 5.0) * weights[dimension]
        for dimension in DIMENSIONS
    )
    return round(total, 2)


def weighted_confidence(
    scores: list[DimensionScore], weights: Mapping[DimensionName, float]
) -> float:
    """Return confidence averaged using the same weights as the overall score."""
    by_dimension = _scores_by_dimension(scores)
    confidence = sum(
        by_dimension[dimension].confidence * weights[dimension]
        for dimension in DIMENSIONS
    ) / 100.0
    return round(confidence, 4)
