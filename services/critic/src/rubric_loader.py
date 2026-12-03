"""YAML rubric loader and validator for the 6 scoring dimensions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from libs.schemas import DimensionName

EXPECTED_DIMENSIONS: tuple[DimensionName, ...] = (
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
)
EXPECTED_OUTPUT_SCHEMA = ["score", "confidence", "evidence_ids", "reason"]


class RubricExampleExpected(BaseModel):
    """Expected output for a worked rubric example."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(..., ge=0, le=5)
    evidence_ids: list[str]
    reason: str = Field(..., min_length=1)


class RubricExample(BaseModel):
    """Worked example pairing an input scenario with expected score output."""

    model_config = ConfigDict(extra="forbid")

    input: dict[str, Any] | str
    expected: RubricExampleExpected


class RubricDefinition(BaseModel):
    """Validated structure of a versioned dimension scoring rubric."""

    model_config = ConfigDict(extra="forbid")

    dimension: DimensionName
    version: int = Field(..., ge=1)
    scale: Literal["0-5"]
    anchors: dict[int, str]
    features: list[str] = Field(..., min_length=1)
    output_schema: list[str]
    examples: list[RubricExample] = Field(..., min_length=6)

    @field_validator("anchors")
    @classmethod
    def _validate_anchors(cls, value: dict[int, str]) -> dict[int, str]:
        required = {0, 1, 2, 3, 4, 5}
        if set(value.keys()) != required:
            raise ValueError(
                f"anchors must define exact integer keys 0..5; got {sorted(value.keys())}"
            )
        for score, desc in value.items():
            if not desc.strip():
                raise ValueError(f"anchor description for score {score} must be non-empty")
        return value

    @field_validator("output_schema")
    @classmethod
    def _validate_output_schema(cls, value: list[str]) -> list[str]:
        if value != EXPECTED_OUTPUT_SCHEMA:
            raise ValueError(
                f"output_schema must equal {EXPECTED_OUTPUT_SCHEMA}; got {value}"
            )
        return value

    @model_validator(mode="after")
    def _validate_examples_cover_all_scores(self) -> RubricDefinition:
        covered = {ex.expected.score for ex in self.examples}
        required = {0, 1, 2, 3, 4, 5}
        if not required.issubset(covered):
            missing = sorted(required - covered)
            raise ValueError(f"examples must cover scores 0..5; missing {missing}")
        return self


@dataclass(frozen=True)
class LoadedRubrics:
    """Container holding all validated dimension rubrics."""

    rubrics: dict[DimensionName, RubricDefinition]

    def manifest(self) -> dict[DimensionName, str]:
        """Return version manifest mapping each dimension to '<dim>@v<version>'."""
        return {
            dim: f"{dim}@v{rubric.version}"
            for dim, rubric in self.rubrics.items()
        }


def load_rubrics(rubrics_dir: Path) -> LoadedRubrics:
    """Load and validate all 6 dimension YAML rubrics from rubrics_dir."""
    if not rubrics_dir.is_dir():
        raise FileNotFoundError(f"Rubrics directory not found: {rubrics_dir}")

    loaded: dict[DimensionName, RubricDefinition] = {}
    for dimension in EXPECTED_DIMENSIONS:
        yaml_path = rubrics_dir / f"{dimension}.yaml"
        if not yaml_path.is_file():
            raise FileNotFoundError(f"Missing rubric file: {yaml_path}")
        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        rubric = RubricDefinition.model_validate(raw)
        if rubric.dimension != dimension:
            raise ValueError(
                f"{yaml_path.name} declares dimension={rubric.dimension!r}, "
                f"expected {dimension!r}"
            )
        loaded[dimension] = rubric

    return LoadedRubrics(rubrics=loaded)
