"""SQLAlchemy 2.0 queries for student profiles."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from libs.db.models import Profile


def get_by_user_id(db: Session, user_id: uuid.UUID) -> Profile | None:
    """Fetch a profile by user_id."""
    stmt = select(Profile).where(Profile.user_id == user_id)
    return db.scalar(stmt)


def upsert_profile(
    db: Session,
    *,
    user_id: uuid.UUID,
    skills: list[str],
    weeks_available: int,
    hours_per_week: int,
    team_size: int,
    compute: str,
    goal: str,
    interests: list[str],
) -> Profile:
    """Insert or update a user's profile row."""
    existing = get_by_user_id(db, user_id)
    if existing is None:
        profile = Profile(
            user_id=user_id,
            skills=skills,
            weeks_available=weeks_available,
            hours_per_week=hours_per_week,
            team_size=team_size,
            compute=compute,
            goal=goal,
            interests=interests,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
        return profile

    existing.skills = skills
    existing.weeks_available = weeks_available
    existing.hours_per_week = hours_per_week
    existing.team_size = team_size
    existing.compute = compute
    existing.goal = goal
    existing.interests = interests
    db.commit()
    db.refresh(existing)
    return existing
