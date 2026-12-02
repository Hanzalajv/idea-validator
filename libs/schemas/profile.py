"""Pydantic v2 schema for student/builder profile constraints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StudentProfile(BaseModel):
    """Builder skills, availability, compute, and project goal."""

    model_config = ConfigDict(extra="forbid")

    user_id: str
    skills: list[str]
    weeks_available: int = Field(..., gt=0)
    hours_per_week: int = Field(..., gt=0)
    team_size: int = Field(..., gt=0)
    compute: Literal["laptop", "free_gpu", "paid"]
    goal: Literal["startup", "portfolio", "course_project"]
    interests: list[str]
