"""Shared Pydantic v2 schemas exported for all Idea Validator services."""

from libs.schemas.api import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    FetchRequest,
    FetchResponse,
    ScoreRequest,
    SearchRequest,
    SearchResponse,
    VerdictRequest,
)
from libs.schemas.cards import EvidenceItem, IdeaCard
from libs.schemas.profile import StudentProfile
from libs.schemas.trace import TraceRecord
from libs.schemas.verdict import (
    DimensionName,
    DimensionScore,
    GateResults,
    SensitivityResult,
    Verdict,
    VerdictLabel,
    WhatIfSuggestion,
)

__all__ = [
    "ClaimCheckRequest",
    "ClaimCheckResponse",
    "DimensionName",
    "DimensionScore",
    "EvidenceItem",
    "FetchRequest",
    "FetchResponse",
    "GateResults",
    "IdeaCard",
    "ScoreRequest",
    "SearchRequest",
    "SearchResponse",
    "SensitivityResult",
    "StudentProfile",
    "TraceRecord",
    "Verdict",
    "VerdictLabel",
    "VerdictRequest",
    "WhatIfSuggestion",
]
