"""Pydantic v2 schemas for dimension scores, gates, sensitivity, and verdicts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DimensionName = Literal[
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
]

VerdictLabel = Literal["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]


class DimensionScore(BaseModel):
    """Score and evidence justification for a single evaluation dimension."""

    model_config = ConfigDict(extra="forbid")

    dimension: DimensionName
    score: float = Field(..., ge=0.0, le=5.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence_ids: list[str]
    features: dict[str, float | int | str]
    reason: str
    rubric_version: str
    model: str


class GateResults(BaseModel):
    """Hard gate check outcomes evaluated before finalizing a verdict."""

    model_config = ConfigDict(extra="forbid")

    evidence: Literal["pass", "fail"]
    feasibility: Literal["pass", "fail"]
    risk: Literal["pass", "fail"]
    duplicate: Literal["pass", "fail"]
    details: dict[str, str] = Field(default_factory=dict)


class WhatIfSuggestion(BaseModel):
    """Actionable change showing how an idea could reach a GO verdict."""

    model_config = ConfigDict(extra="forbid")

    change: str
    new_score: float
    new_verdict: VerdictLabel


class SensitivityResult(BaseModel):
    """Summary of weight-perturbation sensitivity runs."""

    model_config = ConfigDict(extra="forbid")

    runs: int
    flipped: int
    flipped_by: list[str] = Field(default_factory=list)


class Verdict(BaseModel):
    """Final aggregated Go/No-Go verdict payload."""

    model_config = ConfigDict(extra="forbid")

    idea_id: str
    version: int
    run_id: str
    verdict: VerdictLabel
    stability: Literal["STABLE", "BORDERLINE"]
    score: float = Field(..., ge=0.0, le=100.0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    gates: GateResults
    weights: dict[DimensionName, float]
    thresholds: dict[str, float]
    scores: list[DimensionScore]
    weakest_dimension: DimensionName | None = None
    what_would_make_go: list[WhatIfSuggestion] = Field(default_factory=list)
    sensitivity: SensitivityResult
    versions: dict[str, str]
