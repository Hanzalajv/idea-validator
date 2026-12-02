"""Pydantic v2 request and response contracts for internal service APIs."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from libs.schemas.cards import EvidenceItem
from libs.schemas.profile import StudentProfile
from libs.schemas.verdict import DimensionScore, Verdict


class FetchRequest(BaseModel):
    """Request payload for M5 Tool Layer POST /fetch."""

    model_config = ConfigDict(extra="forbid")

    url: str
    max_chars: int = Field(default=8000, gt=0)


class FetchResponse(BaseModel):
    """Response payload for M5 Tool Layer POST /fetch."""

    model_config = ConfigDict(extra="forbid")

    url: str
    status_code: int = 200
    content_type: str = "text/plain"
    text: str
    sanitized: bool = True
    fetched_at: str


class SearchRequest(BaseModel):
    """Request payload for M6 Knowledge Base POST /search."""

    model_config = ConfigDict(extra="forbid")

    query: str
    filters: dict[str, Any] = Field(default_factory=dict)
    top_k: int = Field(default=10, gt=0)


class SearchResponse(BaseModel):
    """Response payload for M6 Knowledge Base POST /search."""

    model_config = ConfigDict(extra="forbid")

    items: list[EvidenceItem]
    total: int | None = None


class ScoreRequest(BaseModel):
    """Request payload for M10 Scorer POST /score."""

    model_config = ConfigDict(extra="forbid")

    rubric: dict[str, Any]
    idea: str | dict[str, Any]
    profile: StudentProfile
    evidence: list[EvidenceItem] = Field(default_factory=list)


class VerdictRequest(BaseModel):
    """Request payload for M11 Verdict Engine POST /verdict and POST /whatif."""

    model_config = ConfigDict(extra="forbid")

    idea_id: str
    version: int
    run_id: str
    scores: list[DimensionScore]
    profile: StudentProfile
    config: dict[str, Any] = Field(default_factory=dict)


class ClaimCheckRequest(BaseModel):
    """Request payload for M12 Critic POST /check."""

    model_config = ConfigDict(extra="forbid")

    claims: list[str]
    evidence: list[EvidenceItem] = Field(default_factory=list)
    verdict: Verdict | None = None


class ClaimCheckResponse(BaseModel):
    """Response payload for M12 Critic POST /check."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    unsupported_claims: list[str] = Field(default_factory=list)
    checked_count: int = 0
    details: list[dict[str, str]] = Field(default_factory=list)
