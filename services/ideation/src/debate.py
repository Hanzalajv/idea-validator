"""Bounded Discover debate loop (max 3 rounds) gated by M12 Critic."""

from __future__ import annotations

from libs.schemas import ClaimCheckRequest, EvidenceItem
from services.ideation.src.models import (
    CandidateIdea,
    CriticClient,
    DebateResult,
    DebateRoundLog,
    DroppedCandidate,
    IdeationLLMClient,
    SkepticObjection,
)
from services.ideation.src.skeptic import critique_ideas

HARD_MAX_ROUNDS = 3


def _format_claim_with_citations(objection: SkepticObjection) -> str:
    if not objection.evidence_ids:
        return objection.claim
    joined = ", ".join(objection.evidence_ids)
    return f"{objection.claim} [{joined}]"


async def run_debate(
    *,
    ideas: list[CandidateIdea],
    evidence: list[EvidenceItem],
    llm_client: IdeationLLMClient,
    critic_client: CriticClient,
    max_rounds: int = HARD_MAX_ROUNDS,
    model: str | None = None,
) -> DebateResult:
    """Run bounded Skeptic vs. Critic debate (capped at 3 rounds)."""
    if max_rounds <= 0:
        raise ValueError("max_rounds must be >= 1")

    capped_rounds = min(max_rounds, HARD_MAX_ROUNDS)
    surviving: list[CandidateIdea] = list(ideas)
    dropped: list[CandidateIdea] = []
    dropped_candidates: list[DroppedCandidate] = []
    history: list[DebateRoundLog] = []

    for round_num in range(1, capped_rounds + 1):
        if not surviving:
            break

        objections = await critique_ideas(
            ideas=surviving,
            evidence=evidence,
            llm_client=llm_client,
            round_num=round_num,
            model=model,
        )
        if not objections:
            history.append(
                DebateRoundLog(
                    round_num=round_num,
                    objections_count=0,
                    accepted_objections=0,
                    rejected_objections=0,
                    dropped_idea_ids=[],
                    surviving_idea_ids=[idea.idea_id for idea in surviving],
                )
            )
            break

        formatted_claims = [_format_claim_with_citations(obj) for obj in objections]
        check_resp = await critic_client.check_claims(
            ClaimCheckRequest(claims=formatted_claims, evidence=evidence)
        )
        unsupported_set = set(check_resp.unsupported_claims)

        defeated_reasons: dict[str, tuple[list[str], list[str]]] = {}
        accepted_count = 0
        rejected_count = 0
        for obj, claim_text in zip(objections, formatted_claims, strict=True):
            if claim_text in unsupported_set:
                rejected_count += 1
            else:
                accepted_count += 1
                claims_list, ev_list = defeated_reasons.setdefault(
                    obj.idea_id, ([], [])
                )
                claims_list.append(obj.claim)
                for ev_id in obj.evidence_ids:
                    if ev_id not in ev_list:
                        ev_list.append(ev_id)

        next_surviving: list[CandidateIdea] = []
        round_dropped_ids: list[str] = []
        for idea in surviving:
            if idea.idea_id in defeated_reasons:
                claims_list, ev_list = defeated_reasons[idea.idea_id]
                dropped.append(idea)
                dropped_candidates.append(
                    DroppedCandidate(
                        idea_id=idea.idea_id,
                        title=idea.title,
                        summary=idea.summary,
                        description=idea.summary,
                        round=round_num,
                        reason="; ".join(claims_list),
                        evidence_ids=ev_list,
                    )
                )
                round_dropped_ids.append(idea.idea_id)
            else:
                next_surviving.append(idea)

        surviving = next_surviving
        history.append(
            DebateRoundLog(
                round_num=round_num,
                objections_count=len(objections),
                accepted_objections=accepted_count,
                rejected_objections=rejected_count,
                dropped_idea_ids=round_dropped_ids,
                surviving_idea_ids=[idea.idea_id for idea in surviving],
            )
        )

    return DebateResult(
        rounds_executed=len(history),
        surviving_ideas=surviving,
        dropped_ideas=dropped,
        dropped_candidates=dropped_candidates,
        dropped_count=len(dropped_candidates),
        history=history,
    )
