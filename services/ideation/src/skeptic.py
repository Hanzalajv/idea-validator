"""Skeptic agent: produces evidence-citing objections for Discover and Validate."""

from __future__ import annotations

import json

from libs.schemas import DimensionScore, EvidenceItem
from services.ideation.src.config import Settings
from services.ideation.src.models import (
    CandidateIdea,
    IdeationLLMClient,
    SkepticObjection,
    complete_json_object,
)


async def critique_ideas(
    *,
    ideas: list[CandidateIdea],
    evidence: list[EvidenceItem],
    llm_client: IdeationLLMClient,
    round_num: int = 1,
    model: str | None = None,
) -> list[SkepticObjection]:
    """Generate Skeptic objections against candidate ideas during Discover debate."""
    if not ideas:
        return []

    resolved_model = model or Settings.from_env().llm_model or "default-llm"
    system_prompt = (
        "You are a Skeptic agent. Argue against weak or saturated ideas using "
        "evidence_ids from the supplied evidence. Return JSON: {\"objections\": "
        "[{\"idea_id\": ..., \"dimension\": null, \"claim\": ..., \"evidence_ids\": [...]}]}."
    )
    user_prompt = json.dumps(
        {
            "round": round_num,
            "ideas": [idea.model_dump(mode="json") for idea in ideas],
            "evidence": [item.model_dump(mode="json") for item in evidence],
        },
        sort_keys=True,
    )
    data = await complete_json_object(
        llm_client,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=resolved_model,
    )
    raw_objections = data.get("objections", [])
    if not isinstance(raw_objections, list):
        raise ValueError("Skeptic response 'objections' field must be a list.")

    objections: list[SkepticObjection] = []
    for item in raw_objections:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or "").strip()
        idea_id = str(item.get("idea_id") or "").strip()
        if not claim or not idea_id:
            continue
        objections.append(
            SkepticObjection.model_validate(
                {
                    "idea_id": idea_id,
                    "dimension": item.get("dimension"),
                    "claim": claim,
                    "evidence_ids": [
                        str(ev) for ev in (item.get("evidence_ids") or []) if ev
                    ],
                }
            )
        )
    return objections


async def challenge_scores(
    *,
    idea_id: str,
    idea_text: str,
    scores: list[DimensionScore],
    evidence: list[EvidenceItem],
    llm_client: IdeationLLMClient,
    model: str | None = None,
) -> list[SkepticObjection]:
    """Generate evidence-citing objections targeting scored dimensions in Validate."""
    resolved_model = model or Settings.from_env().llm_model or "default-llm"
    system_prompt = (
        "You are a Skeptic agent reviewing dimension scores. Produce counter-arguments "
        "citing valid evidence_ids where scores appear optimistic. Return JSON: "
        "{\"objections\": [{\"idea_id\": ..., \"dimension\": ..., \"claim\": ..., "
        "\"evidence_ids\": [...]}]}."
    )
    user_prompt = json.dumps(
        {
            "idea_id": idea_id,
            "idea_text": idea_text,
            "scores": [s.model_dump(mode="json") for s in scores],
            "evidence": [e.model_dump(mode="json") for e in evidence],
        },
        sort_keys=True,
    )
    data = await complete_json_object(
        llm_client,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=resolved_model,
    )
    raw_objections = data.get("objections", [])
    if not isinstance(raw_objections, list):
        raise ValueError("Skeptic challenge response 'objections' field must be a list.")

    objections: list[SkepticObjection] = []
    for item in raw_objections:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or "").strip()
        idea_id = str(item.get("idea_id") or "").strip()
        if not claim or not idea_id:
            continue
        objections.append(
            SkepticObjection.model_validate(
                {
                    "idea_id": idea_id,
                    "dimension": item.get("dimension"),
                    "claim": claim,
                    "evidence_ids": [
                        str(ev) for ev in (item.get("evidence_ids") or []) if ev
                    ],
                }
            )
        )
    return objections
