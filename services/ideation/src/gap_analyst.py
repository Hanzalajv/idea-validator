"""Gap Analyst agent: enriches candidate ideas with evidence-backed complaints and gaps."""

from __future__ import annotations

import json
from typing import Any

from libs.schemas import EvidenceItem
from services.ideation.src.config import Settings
from services.ideation.src.models import (
    CandidateIdea,
    IdeationLLMClient,
    complete_json_object,
)


async def enrich_ideas(
    *,
    ideas: list[CandidateIdea],
    evidence: list[EvidenceItem],
    llm_client: IdeationLLMClient,
    model: str | None = None,
) -> list[CandidateIdea]:
    """Enrich candidate ideas with user complaints and missing features backed by evidence."""
    if not ideas:
        return []

    resolved_model = model or Settings.from_env().llm_model or "default-llm"
    valid_ids = {item.evidence_id for item in evidence}

    system_prompt = (
        "You are a Gap Analyst agent. For each candidate idea, extract specific "
        "user complaints and missing features strictly from the supplied evidence. "
        "Return JSON: {\"enrichments\": [{\"idea_id\": ..., \"complaints\": [...], "
        "\"missing_features\": [...], \"evidence_ids\": [...]}]}."
    )
    user_prompt = json.dumps(
        {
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
    raw_enrichments = data.get("enrichments", [])
    if not isinstance(raw_enrichments, list):
        raise ValueError("Gap Analyst response 'enrichments' field must be a list.")

    by_id: dict[str, dict[str, Any]] = {
        str(item.get("idea_id")): item
        for item in raw_enrichments
        if isinstance(item, dict) and item.get("idea_id")
    }

    enriched: list[CandidateIdea] = []
    for idea in ideas:
        patch = by_id.get(idea.idea_id)
        if patch is None:
            enriched.append(idea)
            continue

        complaints = [str(c) for c in (patch.get("complaints") or []) if c is not None]
        missing_features = [
            str(f) for f in (patch.get("missing_features") or []) if f is not None
        ]
        extra_ids = [
            str(ev_id)
            for ev_id in (patch.get("evidence_ids") or [])
            if str(ev_id) in valid_ids
        ]
        merged_ids = list(dict.fromkeys([*idea.evidence_ids, *extra_ids]))
        enriched.append(
            idea.model_copy(
                update={
                    "complaints": complaints,
                    "missing_features": missing_features,
                    "evidence_ids": merged_ids,
                }
            )
        )
    return enriched
