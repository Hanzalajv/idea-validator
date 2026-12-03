"""Business logic for idea history, versions, verdicts, and side-by-side comparison."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from libs.db.models import DimensionScore as DimensionScoreRow
from libs.db.models import Idea, IdeaVersion, VerdictRecord
from services.gateway.src.repositories import idea_repo
from services.gateway.src.services.exceptions import ForbiddenError, NotFoundError

_DIMENSION_ORDER: dict[str, int] = {
    "demand_pain": 0,
    "competition": 1,
    "differentiation": 2,
    "feasibility": 3,
    "risk": 4,
    "learning": 5,
}


def _latest_version(idea: Idea) -> IdeaVersion | None:
    if not idea.versions:
        return None
    return max(idea.versions, key=lambda v: v.version)


def _latest_verdict(version: IdeaVersion | None) -> VerdictRecord | None:
    if version is None or not version.verdicts:
        return None
    return max(version.verdicts, key=lambda vd: vd.created_at)


def _verdict_summary(verdict: VerdictRecord | None) -> dict[str, Any] | None:
    if verdict is None:
        return None
    return {
        "id": str(verdict.id),
        "run_id": verdict.run_id,
        "verdict": verdict.verdict,
        "stability": verdict.stability,
        "score": verdict.score,
        "confidence": verdict.confidence,
        "created_at": verdict.created_at.isoformat(),
    }


def _dimension_sort_key(row: DimensionScoreRow) -> tuple[int, str]:
    return (_DIMENSION_ORDER.get(row.dimension, 99), row.dimension)


def _serialize_dimension_scores(verdict: VerdictRecord | None) -> list[dict[str, Any]]:
    if verdict is None:
        return []
    ordered = sorted(verdict.dimension_scores, key=_dimension_sort_key)
    return [
        {
            "dimension": row.dimension,
            "score": row.score,
            "confidence": row.confidence,
            "evidence": list(row.evidence),
            "reason": row.reason,
            "rubric_version": row.rubric_version,
            "model": row.model,
        }
        for row in ordered
    ]


def _require_owned_idea(
    db: Session, user_id: uuid.UUID, idea_id: uuid.UUID
) -> Idea:
    idea = idea_repo.get_idea_by_id(db, idea_id)
    if idea is None:
        raise NotFoundError(f"Idea '{idea_id}' not found.")
    if idea.user_id != user_id:
        raise ForbiddenError(f"You do not have access to idea '{idea_id}'.")
    return idea


def list_ideas(db: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    """List ideas owned by user_id with their latest version and verdict summary."""
    ideas = idea_repo.list_ideas_for_user(db, user_id)
    results: list[dict[str, Any]] = []
    for idea in ideas:
        latest_ver = _latest_version(idea)
        latest_vd = _latest_verdict(latest_ver)
        results.append(
            {
                "id": str(idea.id),
                "title": idea.title,
                "source": idea.source,
                "created_at": idea.created_at.isoformat(),
                "latest_version": (
                    {
                        "id": str(latest_ver.id),
                        "version": latest_ver.version,
                        "text": latest_ver.text,
                        "created_at": latest_ver.created_at.isoformat(),
                    }
                    if latest_ver is not None
                    else None
                ),
                "latest_verdict": _verdict_summary(latest_vd),
            }
        )
    return results


def get_idea_versions(
    db: Session, user_id: uuid.UUID, idea_id: uuid.UUID
) -> dict[str, Any]:
    """Return all versions and verdicts for an idea owned by user_id."""
    idea = _require_owned_idea(db, user_id, idea_id)
    sorted_versions = sorted(idea.versions, key=lambda v: v.version)
    return {
        "idea_id": str(idea.id),
        "title": idea.title,
        "source": idea.source,
        "versions": [
            {
                "id": str(ver.id),
                "version": ver.version,
                "text": ver.text,
                "created_at": ver.created_at.isoformat(),
                "verdicts": [
                    summary
                    for vd in sorted(ver.verdicts, key=lambda x: x.created_at)
                    if (summary := _verdict_summary(vd)) is not None
                ],
            }
            for ver in sorted_versions
        ],
    }


def compare_ideas(
    db: Session,
    user_id: uuid.UUID,
    idea_a_id: uuid.UUID,
    idea_b_id: uuid.UUID,
) -> dict[str, Any]:
    """Return side-by-side latest verdicts and dimension scores for two owned ideas."""
    idea_a = _require_owned_idea(db, user_id, idea_a_id)
    idea_b = _require_owned_idea(db, user_id, idea_b_id)

    def _build_side(idea: Idea) -> dict[str, Any]:
        latest_ver = _latest_version(idea)
        latest_vd = _latest_verdict(latest_ver)
        return {
            "idea_id": str(idea.id),
            "title": idea.title,
            "source": idea.source,
            "latest_version": latest_ver.version if latest_ver is not None else None,
            "latest_verdict": _verdict_summary(latest_vd),
            "dimension_scores": _serialize_dimension_scores(latest_vd),
        }

    return {
        "a": _build_side(idea_a),
        "b": _build_side(idea_b),
    }
