"""Ideator agent: proposes candidate ideas tailored to StudentProfile and niche gaps."""

from __future__ import annotations

import json
from typing import Any

from libs.schemas import EvidenceItem, StudentProfile
from services.ideation.src.config import Settings
from services.ideation.src.models import CandidateIdea, IdeationLLMClient, NicheGap


def _parse_json_object(raw: str) -> dict[str, Any]:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    elif "{" in stripped and "}" in stripped and not stripped.startswith("{"):
        start = stripped.find("{")
        end = stripped.rfind("}")
        if end > start:
            stripped = stripped[start : end + 1].strip()
    parsed = json.loads(stripped)
    if not isinstance(parsed, dict):
        raise ValueError("Ideation LLM response must be a JSON object.")
    return parsed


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

    raw = await llm_client.complete_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=resolved_model,
    )
    data = _parse_json_object(raw)
    raw_ideas = data.get("ideas", [])
    if not isinstance(raw_ideas, list):
        raise ValueError("Ideator response 'ideas' field must be a list.")

    candidates: list[CandidateIdea] = []
    for entry in raw_ideas[:count]:
        idea = CandidateIdea.model_validate(entry)
        filtered_ids = [ev_id for ev_id in idea.evidence_ids if ev_id in valid_ids]
        candidates.append(idea.model_copy(update={"evidence_ids": filtered_ids}))
    return candidates
