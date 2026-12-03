"""Business logic for reading and upserting builder profiles."""

from __future__ import annotations

import uuid
from typing import Literal, cast

from sqlalchemy.orm import Session

from libs.db.models import Profile
from libs.schemas import StudentProfile
from services.gateway.src.repositories import profile_repo
from services.gateway.src.services.exceptions import NotFoundError


def _to_schema(row: Profile) -> StudentProfile:
    return StudentProfile(
        user_id=str(row.user_id),
        skills=[str(s) for s in row.skills],
        weeks_available=row.weeks_available,
        hours_per_week=row.hours_per_week,
        team_size=row.team_size,
        compute=cast(Literal["laptop", "free_gpu", "paid"], row.compute),
        goal=cast(Literal["startup", "portfolio", "course_project"], row.goal),
        interests=[str(i) for i in row.interests],
    )


def get_profile(db: Session, user_id: uuid.UUID) -> StudentProfile:
    """Retrieve a user's StudentProfile or raise NotFoundError."""
    row = profile_repo.get_by_user_id(db, user_id)
    if row is None:
        raise NotFoundError("Profile not found for current user.")
    return _to_schema(row)


def upsert_profile(
    db: Session, user_id: uuid.UUID, profile: StudentProfile
) -> StudentProfile:
    """Create or update the authenticated user's StudentProfile."""
    row = profile_repo.upsert_profile(
        db,
        user_id=user_id,
        skills=list(profile.skills),
        weeks_available=profile.weeks_available,
        hours_per_week=profile.hours_per_week,
        team_size=profile.team_size,
        compute=profile.compute,
        goal=profile.goal,
        interests=list(profile.interests),
    )
    return _to_schema(row)
