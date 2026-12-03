"""SQLAlchemy 2.0 queries for ideas, versions, verdicts, and dimension scores."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from libs.db.models import Idea, IdeaVersion, VerdictRecord


def list_ideas_for_user(db: Session, user_id: uuid.UUID) -> list[Idea]:
    """Return all ideas owned by user_id with versions and verdicts preloaded."""
    stmt = (
        select(Idea)
        .where(Idea.user_id == user_id)
        .options(
            selectinload(Idea.versions)
            .selectinload(IdeaVersion.verdicts)
            .selectinload(VerdictRecord.dimension_scores)
        )
        .order_by(Idea.created_at.desc())
    )
    return list(db.scalars(stmt).all())


def get_idea_by_id(db: Session, idea_id: uuid.UUID) -> Idea | None:
    """Return an idea by ID with versions, verdicts, and dimension scores preloaded."""
    stmt = (
        select(Idea)
        .where(Idea.id == idea_id)
        .options(
            selectinload(Idea.versions)
            .selectinload(IdeaVersion.verdicts)
            .selectinload(VerdictRecord.dimension_scores)
        )
    )
    return db.scalar(stmt)
