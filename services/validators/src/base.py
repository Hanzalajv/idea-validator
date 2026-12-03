"""Shared rubric loading, strict abstention, and scoring helpers for M9 scorers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from libs.schemas import DimensionName, DimensionScore, EvidenceItem, StudentProfile
from services.validators.src.config import Settings
from services.validators.src.scorer_client import (
    ScorerCallMeta,
    ScorerClient,
    ScorerResult,
)


def load_rubric_dict(
    dimension: DimensionName,
    rubrics_dir: Path | None = None,
) -> dict[str, Any]:
    """Load raw rubric YAML dictionary for a given dimension."""
    base_dir = rubrics_dir if rubrics_dir is not None else Settings.from_env().rubrics_dir
    path = base_dir / f"{dimension}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Rubric YAML not found: {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"Rubric {path} must deserialize to a mapping.")
    return loaded


def make_abstention_result(
    *,
    dimension: DimensionName,
    rubric: dict[str, Any],
    features: dict[str, float | int | str],
) -> ScorerResult:
    """Build a strict abstention DimensionScore when no valid evidence exists."""
    rubric_version = f"{dimension}@v{rubric.get('version', 1)}"
    score = DimensionScore(
        dimension=dimension,
        score=0.0,
        confidence=0.0,
        evidence_ids=[],
        features=features,
        reason="Abstained: no supporting evidence",
        rubric_version=rubric_version,
        model="abstention",
    )
    meta = ScorerCallMeta(
        dimension=dimension,
        tokens_in=0,
        tokens_out=0,
        cost_usd=0.0,
        latency_ms=0,
        retries=0,
        model="abstention",
        backend="abstention",
    )
    return ScorerResult(score=score, meta=meta)


async def score_dimension_with_abstention(
    *,
    dimension: DimensionName,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    features: dict[str, float | int | str],
    scorer_client: ScorerClient,
    rubrics_dir: Path | None = None,
) -> ScorerResult:
    """Enforce strict abstention on empty evidence, otherwise invoke ScorerClient."""
    rubric = load_rubric_dict(dimension, rubrics_dir=rubrics_dir)
    if not evidence:
        return make_abstention_result(
            dimension=dimension,
            rubric=rubric,
            features=features,
        )

    result = await scorer_client.score(
        dimension=dimension,
        rubric=rubric,
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=features,
    )

    valid_ids = {item.evidence_id for item in evidence}
    filtered_ids = [ev_id for ev_id in result.score.evidence_ids if ev_id in valid_ids]
    if not filtered_ids:
        return make_abstention_result(
            dimension=dimension,
            rubric=rubric,
            features=features,
        )

    if filtered_ids != result.score.evidence_ids or not result.score.features:
        updated_score = result.score.model_copy(
            update={
                "evidence_ids": filtered_ids,
                "features": result.score.features or features,
            }
        )
        return ScorerResult(score=updated_score, meta=result.meta)

    return result
