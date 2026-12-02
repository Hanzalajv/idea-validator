"""Pydantic v2 schemas for knowledge-base idea cards and evidence items."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class IdeaCard(BaseModel):
    """Normalized product or market signal card stored in the KB."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    summary: str
    problem: str
    customer: str
    niche_tags: list[str]
    stage: Literal["launched", "seed", "unknown"]
    funding_usd: int | None = None
    source: str
    url: str
    published_at: str | None = None
    fetched_at: str
    text: str


class EvidenceItem(BaseModel):
    """Retrieved evidence snippet cited during scoring and verification."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: str
