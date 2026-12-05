"""Business logic for idea history, versions, verdicts, and side-by-side comparison."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from libs.db.models import DimensionScore as DimensionScoreRow
from libs.db.models import Idea, IdeaVersion, VerdictRecord
from libs.schemas import EvidenceItem, StudentProfile, Verdict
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


def save_idea_verdict(
    db: Session,
    user_id: uuid.UUID,
    *,
    idea_id: uuid.UUID | None,
    title: str,
    text: str,
    source: str,
    requested_version: int | None,
    verdict: Verdict,
    evidence: list[EvidenceItem],
    profile: StudentProfile | None,
) -> dict[str, Any]:
    """Create or version-append an Idea, IdeaVersion, VerdictRecord, and DimensionScores."""
    if idea_id is not None:
        idea = _require_owned_idea(db, user_id, idea_id)
    else:
        idea = Idea(
            user_id=user_id,
            title=title.strip()[:255],
            source=source,
        )
        db.add(idea)
        db.flush()

    existing_versions = list(
        db.scalars(select(IdeaVersion).where(IdeaVersion.idea_id == idea.id)).all()
    )
    by_ver_num = {ver.version: ver for ver in existing_versions}
    max_ver = max(by_ver_num.keys(), default=0)

    if requested_version is not None and requested_version not in by_ver_num:
        target_version = requested_version
    elif (
        requested_version is not None
        and requested_version in by_ver_num
        and by_ver_num[requested_version].text.strip() == text.strip()
    ):
        target_version = requested_version
    else:
        target_version = max_ver + 1

    if target_version in by_ver_num:
        version_row = by_ver_num[target_version]
    else:
        version_row = IdeaVersion(
            idea_id=idea.id,
            version=target_version,
            text=text,
        )
        db.add(version_row)
        db.flush()

    payload_dict: dict[str, Any] = verdict.model_dump(mode="json")
    if profile is not None:
        payload_dict["profile_snapshot"] = profile.model_dump(mode="json")

    verdict_row = VerdictRecord(
        version_id=version_row.id,
        run_id=verdict.run_id[:64],
        verdict=verdict.verdict,
        stability=verdict.stability,
        score=float(verdict.score),
        confidence=float(verdict.confidence),
        payload=payload_dict,
    )
    db.add(verdict_row)
    db.flush()

    ev_by_id = {item.evidence_id: item.model_dump(mode="json") for item in evidence}
    for dim_score in verdict.scores:
        dim_evidence: list[Any] = [
            ev_by_id.get(ev_id, {"evidence_id": ev_id})
            for ev_id in dim_score.evidence_ids
        ]
        db.add(
            DimensionScoreRow(
                verdict_id=verdict_row.id,
                dimension=dim_score.dimension,
                score=float(dim_score.score),
                confidence=float(dim_score.confidence),
                evidence=dim_evidence,
                reason=dim_score.reason,
                rubric_version=dim_score.rubric_version[:32],
                model=dim_score.model[:128],
            )
        )

    db.commit()
    return {
        "idea_id": str(idea.id),
        "version_id": str(version_row.id),
        "verdict_id": str(verdict_row.id),
        "version": version_row.version,
        "title": idea.title,
        "verdict": verdict_row.verdict,
        "score": verdict_row.score,
    }
