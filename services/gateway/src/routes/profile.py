"""Authenticated user profile routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from libs.schemas import StudentProfile
from services.gateway.src.routes.deps import get_current_user_id, get_db
from services.gateway.src.routes.schemas import ProfileUpsertRequest
from services.gateway.src.services import profile_service

router = APIRouter(tags=["profile"])


@router.get("/profile", response_model=StudentProfile)
def get_profile(
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> StudentProfile:
    """Return the authenticated user's StudentProfile."""
    return profile_service.get_profile(db, user_id)


@router.put("/profile", response_model=StudentProfile)
def put_profile(
    body: ProfileUpsertRequest,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> StudentProfile:
    """Create or update the authenticated user's StudentProfile."""
    profile = StudentProfile(
        user_id=str(user_id),
        skills=body.skills,
        weeks_available=body.weeks_available,
        hours_per_week=body.hours_per_week,
        team_size=body.team_size,
        compute=body.compute,
        goal=body.goal,
        interests=body.interests,
    )
    return profile_service.upsert_profile(db, user_id, profile)
