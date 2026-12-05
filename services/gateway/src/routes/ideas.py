"""Authenticated idea history, versions, and side-by-side comparison routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from services.gateway.src.routes.deps import get_current_user_id, get_db
from services.gateway.src.routes.schemas import (
    CompareResponse,
    IdeaListResponse,
    IdeaSaveRequest,
    IdeaSaveResponse,
    IdeaVersionsResponse,
)
from services.gateway.src.services import idea_service

router = APIRouter(tags=["ideas"])


@router.post("/ideas", response_model=IdeaSaveResponse, status_code=status.HTTP_201_CREATED)
def save_idea(
    body: IdeaSaveRequest,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> IdeaSaveResponse:
    """Persist a validated or What-If idea version and verdict for the signed-in user."""
    payload = idea_service.save_idea_verdict(
        db,
        user_id,
        idea_id=body.idea_id,
        title=body.title,
        text=body.text,
        source=body.source,
        requested_version=body.version,
        verdict=body.verdict,
        evidence=body.evidence,
        profile=body.profile,
    )
    return IdeaSaveResponse.model_validate(payload)


@router.get("/ideas", response_model=IdeaListResponse)
def list_ideas(
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> IdeaListResponse:
    """List ideas owned by the authenticated user with latest version and verdict."""
    items = idea_service.list_ideas(db, user_id)
    return IdeaListResponse.model_validate({"ideas": items})


@router.get("/ideas/{idea_id}/versions", response_model=IdeaVersionsResponse)
def get_idea_versions(
    idea_id: uuid.UUID,
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> IdeaVersionsResponse:
    """Return all versions and verdicts for an idea owned by the authenticated user."""
    payload = idea_service.get_idea_versions(db, user_id, idea_id)
    return IdeaVersionsResponse.model_validate(payload)


@router.get("/compare", response_model=CompareResponse)
def compare_ideas(
    a: Annotated[uuid.UUID, Query(..., description="First idea UUID")],
    b: Annotated[uuid.UUID, Query(..., description="Second idea UUID")],
    user_id: Annotated[uuid.UUID, Depends(get_current_user_id)],
    db: Annotated[Session, Depends(get_db)],
) -> CompareResponse:
    """Return side-by-side latest verdicts and dimension scores for two ideas."""
    payload = idea_service.compare_ideas(db, user_id, a, b)
    return CompareResponse.model_validate(payload)
