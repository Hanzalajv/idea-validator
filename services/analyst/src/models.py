"""Service-local models for stored card signals and niche responses."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AnalystRecord(BaseModel):
    """One source-backed card and its Qdrant evidence identifiers."""

    model_config = ConfigDict(frozen=True)

    card_id: str
    name: str
    summary: str
    problem: str
    customer: str
    niche_tags: tuple[str, ...] = ()
    source: str
    url: str
    published_at: datetime | str | None = None
    fetched_at: datetime | str | None = None
    text: str = ""
    evidence_ids: tuple[str, ...] = ()


class NicheResult(BaseModel):
    """Niche payload retaining mock fields plus M7 analytics."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    size: int
    trend_slope: float
    trend_label: Literal["breakout", "rising", "steady", "declining"]
    status: Literal["active", "crowded"]
    gaps: list[str] = Field(min_length=1)
    trend_signal: float
    card_count: int
    freshness_score: float
    platform_diversity: int
    evidence_ids: list[str]
    source_count: int
    pain_intensity: float


class NichesResponse(BaseModel):
    """Top-level response shape used by the mock M7 endpoint."""

    model_config = ConfigDict(extra="forbid")

    niches: list[NicheResult]
