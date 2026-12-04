"""Single-dimension sensitivity checks for verdict stability."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionScore, SensitivityResult, VerdictLabel
from services.verdict.src.config import Settings
from services.verdict.src.engine import evaluate_scores


def assess_stability(
    scores: list[DimensionScore],
    profile: StudentProfile,
    config: Mapping[str, Any],
    settings: Settings,
    verdict: VerdictLabel,
) -> tuple[Literal["STABLE", "BORDERLINE"], SensitivityResult]:
    """Re-evaluate each score at fixed and confidence-adjusted ± perturbations."""
    flipped_by: set[str] = set()
    flipped = 0
    runs = 0

    for index, dimension_score in enumerate(scores):
        magnitudes = (0.25, 0.25 * (1.0 - dimension_score.confidence))
        for magnitude_index, magnitude in enumerate(magnitudes):
            if magnitude == 0.0 or (magnitude_index == 1 and magnitude == magnitudes[0]):
                continue
            for delta in (-magnitude, magnitude):
                perturbed = list(scores)
                perturbed[index] = dimension_score.model_copy(
                    update={"score": min(5.0, max(0.0, dimension_score.score + delta))}
                )
                result = evaluate_scores(perturbed, profile, config, settings)
                runs += 1
                if result.verdict != verdict:
                    flipped += 1
                    flipped_by.add(dimension_score.dimension)

    ordered_flips = [score.dimension for score in scores if score.dimension in flipped_by]
    sensitivity = SensitivityResult(
        runs=runs,
        flipped=flipped,
        flipped_by=ordered_flips,
    )
    return ("BORDERLINE" if ordered_flips else "STABLE", sensitivity)
