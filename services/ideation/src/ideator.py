"""Ideator agent: proposes candidate ideas tailored to StudentProfile and niche gaps."""

from __future__ import annotations

import json

from libs.schemas import EvidenceItem, StudentProfile
from services.ideation.src.config import Settings
from services.ideation.src.models import (
    CandidateIdea,
    IdeationLLMClient,
    NicheGap,
    complete_json_object,
)


async def propose_ideas(
    *,
    profile: StudentProfile,
    niches: list[NicheGap],
    evidence: list[EvidenceItem],
    llm_client: IdeationLLMClient,
    count: int = 3,
    model: str | None = None,
) -> list[CandidateIdea]:
    """Propose candidate ideas grounded in StudentProfile, niche gaps, and evidence."""
    resolved_model = model or Settings.from_env().llm_model or "default-llm"
    valid_ids = {item.evidence_id for item in evidence}

    system_prompt = (
        "You are an Ideator agent. Propose concrete project ideas tailored to the "
        "builder's skills, timeline, compute, and goal, grounded in the provided "
        "niches and evidence. Return JSON: {\"ideas\": [...]} where each item has "
        "idea_id, title, summary, target_user, niche, evidence_ids, gaps_addressed."
    )
    user_prompt = json.dumps(
        {
            "count": count,
            "profile": profile.model_dump(mode="json"),
            "niches": [n.model_dump(mode="json") for n in niches],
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
    raw_ideas = data.get("ideas", [])
    if not isinstance(raw_ideas, list):
        raise ValueError("Ideator response 'ideas' field must be a list.")

    candidates: list[CandidateIdea] = []
    for idx, entry in enumerate(raw_ideas[:count]):
        if not isinstance(entry, dict):
            continue
        normalized = {
            "idea_id": str(entry.get("idea_id") or f"idea_{idx + 1}"),
            "title": str(entry.get("title") or f"Candidate Idea {idx + 1}"),
            "summary": str(entry.get("summary") or entry.get("description") or ""),
            "target_user": str(entry.get("target_user") or "Developers"),
            "niche": str(entry.get("niche") or "General"),
            "evidence_ids": [
                str(ev_id)
                for ev_id in (entry.get("evidence_ids") or [])
                if str(ev_id) in valid_ids
            ],
            "gaps_addressed": [
                str(g) for g in (entry.get("gaps_addressed") or []) if g is not None
            ],
        }
        candidates.append(CandidateIdea.model_validate(normalized))
    return candidates
