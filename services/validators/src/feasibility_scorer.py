"""Feasibility & Learning validation scorer factoring in StudentProfile."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from libs.schemas import EvidenceItem, StudentProfile
from services.validators.src.base import score_dimension_with_abstention
from services.validators.src.scorer_client import ScorerClient, ScorerResult

_TECH_KEYWORDS: tuple[str, ...] = (
    "python",
    "fastapi",
    "react",
    "typescript",
    "postgres",
    "redis",
    "qdrant",
    "docker",
    "llm",
    "kubernetes",
    "rust",
    "c++",
    "cuda",
    "pytorch",
)
_HEAVY_COMPUTE_KEYWORDS: tuple[str, ...] = (
    "train",
    "pretrain",
    "70b",
    "foundation model",
    "cluster",
    "multi-gpu",
)


def _idea_text(idea: str | dict[str, Any]) -> str:
    if isinstance(idea, str):
        return idea
    return " ".join(str(v) for v in idea.values())


def compute_feasibility_features(
    idea: str | dict[str, Any],
    profile: StudentProfile,
) -> dict[str, float | int | str]:
    """Compute deterministic feasibility features comparing scope vs StudentProfile."""
    text = _idea_text(idea).lower()
    available_hours_total = (
        profile.weeks_available * profile.hours_per_week * profile.team_size
    )
    word_count = len(re.findall(r"[a-z0-9]+", text))
    estimated_weeks = max(2, min(16, 3 + word_count // 18))

    skill_set = {s.strip().lower() for s in profile.skills}
    mentioned_tech = {kw for kw in _TECH_KEYWORDS if kw in text}
    if mentioned_tech:
        matched = len(mentioned_tech & skill_set)
        skill_coverage_ratio = round(matched / len(mentioned_tech), 3)
    else:
        skill_coverage_ratio = 0.8 if skill_set else 0.5

    heavy_compute = any(kw in text for kw in _HEAVY_COMPUTE_KEYWORDS)
    if heavy_compute and profile.compute == "laptop":
        compute_fit = 0.1
    elif heavy_compute and profile.compute == "free_gpu":
        compute_fit = 0.5
    else:
        compute_fit = 1.0

    return {
        "estimated_weeks": estimated_weeks,
        "available_hours_total": available_hours_total,
        "skill_coverage_ratio": skill_coverage_ratio,
        "compute_fit": compute_fit,
    }


def compute_learning_features(
    idea: str | dict[str, Any],
    profile: StudentProfile,
) -> dict[str, float | int | str]:
    """Compute deterministic learning & portfolio-value features."""
    text = _idea_text(idea).lower()
    skill_set = {s.strip().lower() for s in profile.skills}
    mentioned_tech = {kw for kw in _TECH_KEYWORDS if kw in text}
    new_skills = mentioned_tech - skill_set

    interest_hits = sum(
        1 for interest in profile.interests if interest.lower() in text
    )
    goal_bonus = 0.25 if profile.goal in {"portfolio", "course_project"} else 0.15
    architecture_depth = round(min(1.0, 0.25 * max(1, len(mentioned_tech)) + 0.15), 3)
    portfolio_signal_score = round(
        min(1.0, architecture_depth * 0.7 + goal_bonus + 0.1 * interest_hits), 3
    )
    stretch_ratio = round(
        min(1.0, len(new_skills) / max(1, len(mentioned_tech) or 2)), 3
    )

    return {
        "new_skill_count": len(new_skills),
        "portfolio_signal_score": portfolio_signal_score,
        "architecture_depth": architecture_depth,
        "stretch_ratio": stretch_ratio,
    }


async def score_feasibility_and_learning(
    *,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    scorer_client: ScorerClient,
    rubrics_dir: Path | None = None,
) -> list[ScorerResult]:
    """Score 'feasibility' and 'learning' dimensions."""
    feas_features = compute_feasibility_features(idea, profile)
    learn_features = compute_learning_features(idea, profile)

    feas_task = score_dimension_with_abstention(
        dimension="feasibility",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=feas_features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    learn_task = score_dimension_with_abstention(
        dimension="learning",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=learn_features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    feas_res, learn_res = await asyncio.gather(feas_task, learn_task)
    return [feas_res, learn_res]
