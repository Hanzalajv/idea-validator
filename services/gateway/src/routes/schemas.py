"""HTTP request and response models for the Gateway routes."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from libs.schemas import EvidenceItem, StudentProfile, Verdict


class AuthRequest(BaseModel):
    """Registration and login payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)


class AuthResponse(BaseModel):
    """Issued access token and user identifier."""

    access_token: str
    token_type: str = "bearer"
    user_id: str


class ProfileUpsertRequest(BaseModel):
    """Request body for PUT /profile (user_id is derived from JWT if omitted)."""

    model_config = ConfigDict(extra="forbid")

    user_id: str | None = None
    skills: list[str]
    weeks_available: int = Field(..., gt=0)
    hours_per_week: int = Field(..., gt=0)
    team_size: int = Field(..., gt=0)
    compute: Literal["laptop", "free_gpu", "paid"]
    goal: Literal["startup", "portfolio", "course_project"]
    interests: list[str]


class VerdictSummaryResponse(BaseModel):
    """Condensed verdict metadata for list and version endpoints."""

    id: str
    run_id: str
    verdict: str
    stability: str
    score: float
    confidence: float
    created_at: str


class IdeaVersionSummaryResponse(BaseModel):
    """Latest version snapshot included in GET /ideas."""

    id: str
    version: int
    text: str
    created_at: str


class IdeaListItemResponse(BaseModel):
    """Single idea item returned by GET /ideas."""

    id: str
    title: str
    source: str
    created_at: str
    latest_version: IdeaVersionSummaryResponse | None
    latest_verdict: VerdictSummaryResponse | None


class IdeaListResponse(BaseModel):
    """Response payload for GET /ideas."""

    ideas: list[IdeaListItemResponse]


class IdeaVersionDetailResponse(BaseModel):
    """Version entry with associated verdicts returned by GET /ideas/{id}/versions."""

    id: str
    version: int
    text: str
    created_at: str
    verdicts: list[VerdictSummaryResponse]


class IdeaVersionsResponse(BaseModel):
    """Response payload for GET /ideas/{id}/versions."""

    idea_id: str
    title: str
    source: str
    versions: list[IdeaVersionDetailResponse]


class DimensionScoreCompareResponse(BaseModel):
    """Serialized dimension score returned in GET /compare."""

    dimension: str
    score: float
    confidence: float
    evidence: list[Any]
    reason: str
    rubric_version: str
    model: str


class ComparedIdeaResponse(BaseModel):
    """One side of the GET /compare payload."""

    idea_id: str
    title: str
    source: str
    latest_version: int | None
    latest_verdict: VerdictSummaryResponse | None
    dimension_scores: list[DimensionScoreCompareResponse]


class CompareResponse(BaseModel):
    """Side-by-side comparison payload for GET /compare."""

    a: ComparedIdeaResponse
    b: ComparedIdeaResponse


class IdeaSaveRequest(BaseModel):
    """Persist a validated or refined idea version and verdict to Postgres."""

    model_config = ConfigDict(extra="forbid")

    idea_id: uuid.UUID | None = None
    title: str = Field(..., min_length=1, max_length=255)
    text: str = Field(..., min_length=1)
    source: Literal["own", "generated"] = "own"
    version: int | None = Field(default=None, ge=1)
    verdict: Verdict
    evidence: list[EvidenceItem] = Field(default_factory=list)
    profile: StudentProfile | None = None


class IdeaSaveResponse(BaseModel):
    """Confirmation payload returned by POST /ideas."""

    idea_id: str
    version_id: str
    verdict_id: str
    version: int
    title: str
    verdict: str
    score: float
