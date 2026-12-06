"""Validate, Discover, and What-If v2 orchestration state machines."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from libs.schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    GateResults,
    SearchRequest,
    SensitivityResult,
    StudentProfile,
    TraceRecord,
    Verdict,
    VerdictRequest,
)
from services.critic.src.claim_checker import ChallengeRequest, SkepticObjection
from services.ideation.src.debate import run_debate
from services.ideation.src.gap_analyst import enrich_ideas
from services.ideation.src.ideator import propose_ideas
from services.ideation.src.models import CandidateIdea, DebateResult, DroppedCandidate
from services.ideation.src.skeptic import challenge_scores
from services.orchestrator.src.cache import make_validate_cache_key
from services.orchestrator.src.clients import DownstreamError, ServiceClients
from services.orchestrator.src.run_manager import RunManager
from services.validators.src.base import score_dimension_with_abstention
from services.validators.src.competition_scorer import (
    compute_competition_features,
    compute_differentiation_features,
)
from services.validators.src.demand_scorer import compute_demand_features
from services.validators.src.feasibility_scorer import (
    compute_feasibility_features,
    compute_learning_features,
)
from services.validators.src.risk_scorer import compute_risk_features
from services.validators.src.runner import run_validation
from services.validators.src.scorer_client import ScorerParseError, ScorerResult

_ESTIMATED_VALIDATION_COST_USD = 0.02
_ESTIMATED_DISCOVER_ROUND_COST_USD = 0.03


class ValidateRequestBody(BaseModel):
    """Input payload for POST /validate."""

    model_config = ConfigDict(extra="forbid")

    idea_id: str = "idea_custom"
    idea_text: str = ""
    version: int = 1
    profile: StudentProfile
    budget_cap_usd: float | None = None
    run_id: str | None = None
    background: bool = False


class ValidateOutcome(BaseModel):
    """Output payload returned by the Validate workflow."""

    run_id: str
    status: Literal[
        "completed",
        "needs_clarification",
        "rejected",
        "declined",
        "failed",
    ]
    verdict: Verdict | None = None
    clarifying_questions: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    cache_hit: bool = False
    error: str | None = None
    traces_emitted: int = 0


class DiscoverRequestBody(BaseModel):
    """Input payload for POST /discover."""

    model_config = ConfigDict(extra="forbid")

    profile: StudentProfile
    query: str = ""
    max_ideas: int = Field(default=3, ge=1, le=5)
    budget_cap_usd: float | None = None
    run_id: str | None = None
    background: bool = False


class RankedIdeaResult(BaseModel):
    """Single validated candidate idea in Discover output."""

    idea: CandidateIdea
    verdict: Verdict | None = None
    status: str
    reason: str


class DiscoverOutcome(BaseModel):
    """Output payload returned by the Discover workflow."""

    run_id: str
    status: str
    debate: DebateResult | None = None
    ranked_ideas: list[RankedIdeaResult] = Field(default_factory=list)
    dropped_candidates: list[DroppedCandidate] = Field(default_factory=list)
    dropped_count: int = 0
    error: str | None = None


class WhatIfRequestBody(BaseModel):
    """Input payload for POST /ideas/{idea_id}/whatif."""

    model_config = ConfigDict(extra="forbid")

    idea_text: str
    prior_version: int = 1
    prior_scores: list[DimensionScore]
    prior_verdict: Verdict | None = None
    profile: StudentProfile
    evidence: list[EvidenceItem] = Field(default_factory=list)
    change: str = ""
    target_dimensions: list[DimensionName] = Field(default_factory=list)
    budget_cap_usd: float | None = None
    run_id: str | None = None


class WhatIfOutcome(BaseModel):
    """Output payload returned by partial re-run What-If v2."""

    run_id: str
    idea_id: str
    version: int
    rerun_dimensions: list[DimensionName]
    verdict: Verdict
    score_diff: float | None = None
    verdict_changed: bool = False


async def _emit_trace(
    *,
    clients: ServiceClients,
    run_manager: RunManager,
    run_id: str,
    agent: str,
    kind: Literal["tool_call", "llm_call", "decision"],
    tool: str | None,
    input_text: str,
    output_text: str,
    cost_usd: float = 0.0,
    latency_ms: int = 0,
    retries: int = 0,
    model: str | None = None,
    cache_hit: bool = False,
    error: str | None = None,
) -> None:
    record = TraceRecord(
        run_id=run_id,
        step_id=run_manager.next_step_id(run_id),
        parent_step=None,
        agent=agent,
        kind=kind,
        tool=tool,
        input=input_text,
        output=output_text,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        retries=retries,
        model=model,
        cache_hit=cache_hit,
        error=error,
        ts=datetime.now(UTC).isoformat(),
    )
    await clients.agentops.emit_trace(record)


def _missing_intake_questions(body: ValidateRequestBody) -> list[str]:
    questions: list[str] = []
    text = body.idea_text.strip()
    if not text:
        questions.append("Please provide a short description of your project idea.")
    elif len(text) < 12:
        questions.append(
            "Your idea description is very brief. Who is the target user and what problem "
            "does it solve?"
        )
    if not body.profile.skills:
        questions.append("Which programming languages or frameworks do you know?")
    return questions


def _fallback_abstained_scores(reason: str) -> list[DimensionScore]:
    dims: tuple[DimensionName, ...] = (
        "demand_pain",
        "competition",
        "differentiation",
        "feasibility",
        "risk",
        "learning",
    )
    return [
        DimensionScore(
            dimension=dim,
            score=0.0,
            confidence=0.0,
            evidence_ids=[],
            features={},
            reason=reason,
            rubric_version=f"{dim}@v1",
            model="fallback",
        )
        for dim in dims
    ]


def _make_insufficient_evidence_verdict(
    *,
    idea_id: str,
    version: int,
    run_id: str,
    scores: list[DimensionScore],
    goal: str,
) -> Verdict:
    weights_by_goal: dict[str, dict[DimensionName, float]] = {
        "startup": {
            "demand_pain": 25.0,
            "competition": 20.0,
            "differentiation": 20.0,
            "feasibility": 15.0,
            "risk": 15.0,
            "learning": 5.0,
        },
        "portfolio": {
            "demand_pain": 15.0,
            "competition": 15.0,
            "differentiation": 15.0,
            "feasibility": 25.0,
            "risk": 10.0,
            "learning": 20.0,
        },
        "course_project": {
            "demand_pain": 10.0,
            "competition": 10.0,
            "differentiation": 15.0,
            "feasibility": 35.0,
            "risk": 10.0,
            "learning": 20.0,
        },
    }
    return Verdict(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        verdict="INSUFFICIENT_EVIDENCE",
        stability="BORDERLINE",
        score=0.0,
        confidence=0.0,
        gates=GateResults(
            evidence="fail",
            feasibility="pass",
            risk="pass",
            duplicate="pass",
            details={"evidence": "No verified evidence retrieved."},
        ),
        weights=weights_by_goal.get(goal, weights_by_goal["startup"]),
        thresholds={"T_go": 70.0, "T_no": 50.0, "floor": 1.5, "min_confidence": 0.5},
        scores=scores,
        weakest_dimension=None,
        what_would_make_go=[],
        sensitivity=SensitivityResult(runs=0, flipped=0, flipped_by=[]),
        versions={"rubric": "v1", "config": "v1"},
    )


async def _sanitize_evidence(
    *,
    evidence: list[EvidenceItem],
    clients: ServiceClients,
    run_manager: RunManager,
    run_id: str,
) -> list[EvidenceItem]:
    sanitized_items: list[EvidenceItem] = []
    for item in evidence:
        scan = await clients.critic.guard_scan(item.quote)
        if scan.flagged:
            await _emit_trace(
                clients=clients,
                run_manager=run_manager,
                run_id=run_id,
                agent="critic.guard",
                kind="decision",
                tool="guard_scan",
                input_text=item.evidence_id,
                output_text=f"blocked_injection: {','.join(scan.matches)}",
                error="blocked_injection",
            )
            run_manager.emit_event(
                run_id,
                "tool_call",
                agent="critic.guard",
                step="sanitize_evidence",
                payload={
                    "evidence_id": item.evidence_id,
                    "blocked_injection": True,
                    "matches": scan.matches,
                },
            )
        cleaned_quote = scan.sanitized_text.strip()
        if cleaned_quote:
            sanitized_items.append(item.model_copy(update={"quote": cleaned_quote}))
    return sanitized_items


def _build_evidence_sources(evidence: Sequence[EvidenceItem]) -> dict[str, str]:
    """Map evidence IDs to normalized platform names for M11 evidence gate checks."""
    return {
        item.evidence_id: item.source.strip().casefold()
        for item in evidence
        if item.evidence_id.strip() and item.source.strip()
    }


async def _retrieve_diverse_evidence(
    kb_client: Any,
    *,
    query: str,
    top_k: int = 10,
) -> list[EvidenceItem]:
    """Retrieve KB evidence, ensuring >=2 platforms when available in the KB."""
    search_resp = await kb_client.search(SearchRequest(query=query, top_k=top_k))
    items: list[EvidenceItem] = list(search_resp.items)
    seen_ids = {item.evidence_id for item in items}
    present_platforms = {
        item.source.strip().casefold() for item in items if item.source.strip()
    }
    if not items or len(present_platforms) >= 2:
        return items

    supplementary: list[EvidenceItem] = []
    for platform in ("reddit", "hackernews", "github"):
        if platform in present_platforms:
            continue
        try:
            extra_resp = await kb_client.search(
                SearchRequest(
                    query=query,
                    filters={"source": platform},
                    top_k=min(4, top_k),
                )
            )
        except DownstreamError:
            continue
        for item in extra_resp.items:
            if item.evidence_id not in seen_ids:
                seen_ids.add(item.evidence_id)
                supplementary.append(item)
                if item.source.strip():
                    present_platforms.add(item.source.strip().casefold())

    if not supplementary:
        return items

    # Interleave supplementary platform items near the front while keeping total <= top_k.
    keep_primary = max(1, top_k - len(supplementary))
    return (items[:keep_primary] + supplementary)[:top_k]


async def run_validate(
    *,
    body: ValidateRequestBody,
    run_id: str,
    clients: ServiceClients,
    run_manager: RunManager,
    rubrics_dir: Path | None = None,
) -> ValidateOutcome:
    """Execute the 7-step Validate workflow state machine."""
    run_state = run_manager.get_run(run_id)
    traces_count = 0

    # 1. Intake & Input Rail
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="orchestrator",
        step="intake",
        payload={"idea_id": body.idea_id},
    )
    questions = _missing_intake_questions(body)
    if questions:
        outcome = ValidateOutcome(
            run_id=run_id,
            status="needs_clarification",
            clarifying_questions=questions,
        )
        run_manager.finish_run(
            run_id,
            status="needs_clarification",
            result=outcome.model_dump(mode="json"),
        )
        return outcome

    input_scan = await clients.critic.guard_scan(body.idea_text)
    if not input_scan.valid:
        await _emit_trace(
            clients=clients,
            run_manager=run_manager,
            run_id=run_id,
            agent="critic.guard",
            kind="decision",
            tool="guard_scan",
            input_text=body.idea_text[:200],
            output_text=input_scan.reason,
            error="blocked_injection" if input_scan.flagged else "invalid_input",
        )
        outcome = ValidateOutcome(
            run_id=run_id,
            status="rejected",
            error=input_scan.reason,
            traces_emitted=1,
        )
        run_manager.finish_run(
            run_id,
            status="rejected",
            result=outcome.model_dump(mode="json"),
            error=input_scan.reason,
        )
        return outcome

    clean_idea = input_scan.sanitized_text

    # 1b. Redis Verdict Cache lookup (zero LLM calls on identical input/profile/rubric)
    cache_key: str | None = None
    if clients.verdict_cache is not None:
        cache_key = make_validate_cache_key(
            idea_id=body.idea_id,
            idea_text=clean_idea,
            profile=body.profile,
            rubrics_dir=rubrics_dir,
        )
        cached_payload, cache_hit = clients.verdict_cache.get_json(cache_key)
        if cache_hit and cached_payload and "verdict" in cached_payload:
            cached_verdict = Verdict.model_validate(
                cached_payload["verdict"]
            ).model_copy(update={"run_id": run_id, "version": body.version})
            cached_evidence = [
                EvidenceItem.model_validate(item)
                for item in cached_payload.get("evidence", [])
            ]
            run_manager.emit_event(
                run_id,
                "tool_call",
                agent="orchestrator",
                step="verdict_cache",
                payload={"cache_hit": True, "cache_key": cache_key},
            )
            await _emit_trace(
                clients=clients,
                run_manager=run_manager,
                run_id=run_id,
                agent="orchestrator",
                kind="decision",
                tool="redis_cache",
                input_text=body.idea_id,
                output_text=(
                    f"cache_hit=True verdict={cached_verdict.verdict} "
                    f"score={cached_verdict.score}"
                ),
                cost_usd=0.0,
                cache_hit=True,
            )
            outcome = ValidateOutcome(
                run_id=run_id,
                status="completed",
                verdict=cached_verdict,
                evidence=cached_evidence,
                cache_hit=True,
                traces_emitted=1,
            )
            run_manager.finish_run(
                run_id,
                status="completed",
                result=outcome.model_dump(mode="json"),
            )
            return outcome

    # 2. Evidence Retrieval + Poisoned Webpage Guardrail
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="kb",
        step="retrieve_evidence",
        payload={"query": clean_idea[:120]},
    )
    raw_evidence: list[EvidenceItem] = []
    kb_timed_out = False
    try:
        raw_evidence = await _retrieve_diverse_evidence(
            clients.kb, query=clean_idea, top_k=10
        )
        await _emit_trace(
            clients=clients,
            run_manager=run_manager,
            run_id=run_id,
            agent="kb",
            kind="tool_call",
            tool="kb.search",
            input_text=clean_idea[:200],
            output_text=f"retrieved={len(raw_evidence)}",
        )
        traces_count += 1
    except DownstreamError as exc:
        kb_timed_out = True
        await _emit_trace(
            clients=clients,
            run_manager=run_manager,
            run_id=run_id,
            agent="kb",
            kind="tool_call",
            tool="kb.search",
            input_text=clean_idea[:200],
            output_text="timeout_or_error",
            error=str(exc),
        )
        traces_count += 1
        run_manager.emit_event(
            run_id,
            "tool_call",
            agent="kb",
            step="retrieve_evidence",
            payload={"timeout": True, "error": str(exc)},
        )

    sanitized_evidence = await _sanitize_evidence(
        evidence=raw_evidence,
        clients=clients,
        run_manager=run_manager,
        run_id=run_id,
    )

    # 3. Budget Check (U4)
    budget_res = await clients.critic.check_budget(
        spent_usd=run_state.spent_usd,
        estimated_cost_usd=_ESTIMATED_VALIDATION_COST_USD,
        budget_cap_usd=run_state.budget_cap_usd,
    )
    if budget_res.requires_approval:
        approved = await run_manager.require_approval(
            run_id,
            agent="critic.budget",
            step="validate_scoring",
            estimated_cost_usd=budget_res.estimated_cost_usd,
            reason=budget_res.reason,
        )
        if not approved:
            outcome = ValidateOutcome(
                run_id=run_id,
                status="declined",
                error="Run declined at budget approval gate.",
                traces_emitted=traces_count,
            )
            run_manager.finish_run(
                run_id,
                status="declined",
                result=outcome.model_dump(mode="json"),
            )
            return outcome

    # 4. 4 Parallel M9 Scorers
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="validators",
        step="parallel_scoring",
        payload={"evidence_count": len(sanitized_evidence)},
    )
    scores: list[DimensionScore]
    try:
        val_res = await run_validation(
            idea=clean_idea,
            profile=body.profile,
            evidence=sanitized_evidence,
            scorer_client=clients.scorer,
            run_id=run_id,
            rubrics_dir=rubrics_dir,
        )
        scores = val_res.scores
        run_manager.add_spend(run_id, val_res.total_cost_usd)
        for trace in val_res.traces:
            fixed_trace = trace.model_copy(
                update={"step_id": run_manager.next_step_id(run_id)}
            )
            await clients.agentops.emit_trace(fixed_trace)
            traces_count += 1
    except ScorerParseError as exc:
        await _emit_trace(
            clients=clients,
            run_manager=run_manager,
            run_id=run_id,
            agent="validators",
            kind="llm_call",
            tool="scorer",
            input_text=clean_idea[:200],
            output_text="fallback_after_parse_error",
            retries=1,
            error=str(exc),
        )
        traces_count += 1
        scores = _fallback_abstained_scores(f"Fallback after scorer parse error: {exc}")

    # 5. M11 Verdict
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="verdict",
        step="compute_verdict",
        payload={"scores_count": len(scores)},
    )
    evidence_sources = _build_evidence_sources(sanitized_evidence)
    verdict_req = VerdictRequest(
        idea_id=body.idea_id,
        version=body.version,
        run_id=run_id,
        scores=scores,
        profile=body.profile,
        config={
            "kb_timed_out": kb_timed_out,
            "evidence_count": len(sanitized_evidence),
            "evidence_sources": evidence_sources,
        },
    )
    try:
        verdict_obj = await clients.verdict.verdict(verdict_req)
    except DownstreamError:
        verdict_obj = _make_insufficient_evidence_verdict(
            idea_id=body.idea_id,
            version=body.version,
            run_id=run_id,
            scores=scores,
            goal=body.profile.goal,
        )

    if not sanitized_evidence or all(len(s.evidence_ids) == 0 for s in scores):
        if verdict_obj.verdict != "INSUFFICIENT_EVIDENCE":
            failed_gates = verdict_obj.gates.model_copy(update={"evidence": "fail"})
            verdict_obj = verdict_obj.model_copy(
                update={
                    "verdict": "INSUFFICIENT_EVIDENCE",
                    "gates": failed_gates,
                    "scores": scores,
                }
            )

    # 6. Challenge Pass (only when evidence exists and verdict is not INSUFFICIENT_EVIDENCE)
    if sanitized_evidence and verdict_obj.verdict != "INSUFFICIENT_EVIDENCE":
        run_manager.emit_event(
            run_id,
            "step_started",
            agent="critic.challenge",
            step="challenge_pass",
            payload={"initial_score": verdict_obj.score},
        )
        try:
            raw_objections = await challenge_scores(
                idea_id=body.idea_id,
                idea_text=clean_idea,
                scores=scores,
                evidence=sanitized_evidence,
                llm_client=clients.ideation_llm,
            )
        except Exception:
            raw_objections = []

        if raw_objections:
            critic_objections = [
                SkepticObjection(
                    dimension=obj.dimension or "demand_pain",
                    claim=obj.claim,
                    evidence_ids=obj.evidence_ids,
                )
                for obj in raw_objections
            ]
            challenge_resp = await clients.critic.challenge(
                ChallengeRequest(
                    scores=scores,
                    objections=critic_objections,
                    evidence=sanitized_evidence,
                )
            )
            changed = any(
                after.score != before.score
                for before, after in zip(scores, challenge_resp.scores, strict=True)
            )
            if changed:
                scores = challenge_resp.scores
                verdict_obj = await clients.verdict.verdict(
                    VerdictRequest(
                        idea_id=body.idea_id,
                        version=body.version,
                        run_id=run_id,
                        scores=scores,
                        profile=body.profile,
                        config={
                            "challenged": True,
                            "evidence_sources": evidence_sources,
                        },
                    )
                )

    if (
        verdict_obj.verdict in ("PIVOT", "NO-GO")
        or verdict_obj.stability == "BORDERLINE"
    ) and not verdict_obj.what_would_make_go:
        try:
            verdict_obj = await clients.verdict.whatif(
                VerdictRequest(
                    idea_id=body.idea_id,
                    version=body.version,
                    run_id=run_id,
                    scores=verdict_obj.scores,
                    profile=body.profile,
                    config={
                        "evidence_sources": evidence_sources,
                    },
                )
            )
        except DownstreamError:
            pass

    # 7. Final Trace & Return
    await _emit_trace(
        clients=clients,
        run_manager=run_manager,
        run_id=run_id,
        agent="orchestrator",
        kind="decision",
        tool="verdict",
        input_text=body.idea_id,
        output_text=f"verdict={verdict_obj.verdict} score={verdict_obj.score}",
    )
    traces_count += 1

    outcome = ValidateOutcome(
        run_id=run_id,
        status="completed",
        verdict=verdict_obj,
        evidence=sanitized_evidence,
        cache_hit=False,
        traces_emitted=traces_count,
    )
    if clients.verdict_cache is not None and cache_key is not None and not kb_timed_out:
        clients.verdict_cache.set_json(
            cache_key,
            {
                "verdict": verdict_obj.model_dump(mode="json"),
                "evidence": [ev.model_dump(mode="json") for ev in sanitized_evidence],
            },
        )
    run_manager.finish_run(
        run_id,
        status="completed",
        result=outcome.model_dump(mode="json"),
    )
    return outcome


async def run_discover(
    *,
    body: DiscoverRequestBody,
    run_id: str,
    clients: ServiceClients,
    run_manager: RunManager,
    rubrics_dir: Path | None = None,
) -> DiscoverOutcome:
    """Execute the Discover workflow: niches -> debate -> validate survivors -> rank."""
    run_state = run_manager.get_run(run_id)
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="analyst",
        step="fetch_niches",
        payload={"query": body.query},
    )

    try:
        niches = await clients.analyst.get_niches()
    except DownstreamError:
        niches = []
    query_text = body.query.strip() or ", ".join(body.profile.interests) or "developer tools"
    try:
        raw_evidence = await _retrieve_diverse_evidence(
            clients.kb, query=query_text, top_k=10
        )
    except DownstreamError:
        raw_evidence = []

    sanitized_evidence = await _sanitize_evidence(
        evidence=raw_evidence,
        clients=clients,
        run_manager=run_manager,
        run_id=run_id,
    )

    # U4 Budget check before ideation + debate
    budget_res = await clients.critic.check_budget(
        spent_usd=run_state.spent_usd,
        estimated_cost_usd=_ESTIMATED_DISCOVER_ROUND_COST_USD,
        budget_cap_usd=run_state.budget_cap_usd,
    )
    if budget_res.requires_approval:
        approved = await run_manager.require_approval(
            run_id,
            agent="critic.budget",
            step="discover_debate",
            estimated_cost_usd=budget_res.estimated_cost_usd,
            reason=budget_res.reason,
        )
        if not approved:
            outcome = DiscoverOutcome(
                run_id=run_id,
                status="declined",
                error="Discover declined at budget approval gate.",
            )
            run_manager.finish_run(
                run_id, status="declined", result=outcome.model_dump(mode="json")
            )
            return outcome

    run_manager.emit_event(
        run_id,
        "step_started",
        agent="ideation",
        step="propose_and_debate",
        payload={"niches_count": len(niches)},
    )
    try:
        proposed = await propose_ideas(
            profile=body.profile,
            niches=niches,
            evidence=sanitized_evidence,
            llm_client=clients.ideation_llm,
            count=body.max_ideas,
        )
        enriched = await enrich_ideas(
            ideas=proposed,
            evidence=sanitized_evidence,
            llm_client=clients.ideation_llm,
        )
        debate_res = await run_debate(
            ideas=enriched,
            evidence=sanitized_evidence,
            llm_client=clients.ideation_llm,
            critic_client=clients.critic,
            max_rounds=3,
        )
    except Exception as exc:
        outcome = DiscoverOutcome(
            run_id=run_id,
            status="failed",
            error=f"Discover ideation/debate failed: {exc}",
        )
        run_manager.finish_run(
            run_id,
            status="failed",
            result=outcome.model_dump(mode="json"),
            error=outcome.error,
        )
        return outcome

    ranked: list[RankedIdeaResult] = []
    for candidate in debate_res.surviving_ideas:
        sub_run_id = f"{run_id}_{candidate.idea_id}"
        run_manager.create_run(
            run_id=sub_run_id,
            mode="validate",
            budget_cap_usd=run_state.budget_cap_usd,
        )
        val_outcome = await run_validate(
            body=ValidateRequestBody(
                idea_id=candidate.idea_id,
                idea_text=f"{candidate.title}: {candidate.summary}",
                version=1,
                profile=body.profile,
                budget_cap_usd=run_state.budget_cap_usd,
            ),
            run_id=sub_run_id,
            clients=clients,
            run_manager=run_manager,
            rubrics_dir=rubrics_dir,
        )
        verdict = val_outcome.verdict
        reason = (
            f"{verdict.verdict} ({verdict.score}/100, {verdict.stability})"
            if verdict is not None
            else (val_outcome.error or val_outcome.status)
        )
        ranked.append(
            RankedIdeaResult(
                idea=candidate,
                verdict=verdict,
                status=val_outcome.status,
                reason=reason,
            )
        )

    ranked.sort(
        key=lambda item: item.verdict.score if item.verdict is not None else -1.0,
        reverse=True,
    )

    outcome = DiscoverOutcome(
        run_id=run_id,
        status="completed",
        debate=debate_res,
        ranked_ideas=ranked,
        dropped_candidates=debate_res.dropped_candidates,
        dropped_count=len(debate_res.dropped_candidates),
    )
    run_manager.finish_run(
        run_id,
        status="completed",
        result=outcome.model_dump(mode="json"),
    )
    return outcome


def _infer_affected_dimensions(
    change: str, explicit: list[DimensionName]
) -> list[DimensionName]:
    if explicit:
        return list(dict.fromkeys(explicit))

    lower = change.lower()
    inferred: list[DimensionName] = []
    if any(k in lower for k in ("hour", "week", "team", "compute", "scope", "feasib")):
        inferred.append("feasibility")
    if any(k in lower for k in ("learn", "skill", "portfolio")):
        inferred.append("learning")
    if any(k in lower for k in ("demand", "pain", "complaint", "user")):
        inferred.append("demand_pain")
    if any(k in lower for k in ("compet", "incumbent", "rival")):
        inferred.append("competition")
    if any(k in lower for k in ("diff", "wedge", "unique", "gap")):
        inferred.append("differentiation")
    if any(k in lower for k in ("risk", "privacy", "pii", "legal", "tos")):
        inferred.append("risk")
    return inferred or ["feasibility"]


def _features_for_dimension(
    dimension: DimensionName,
    idea_text: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
) -> dict[str, float | int | str]:
    if dimension == "demand_pain":
        return compute_demand_features(evidence)
    if dimension == "competition":
        return compute_competition_features(evidence)
    if dimension == "differentiation":
        return compute_differentiation_features(evidence)
    if dimension == "feasibility":
        return compute_feasibility_features(idea_text, profile)
    if dimension == "learning":
        return compute_learning_features(idea_text, profile)
    return compute_risk_features(idea_text, evidence)


async def run_whatif(
    *,
    idea_id: str,
    body: WhatIfRequestBody,
    run_id: str,
    clients: ServiceClients,
    run_manager: RunManager,
    rubrics_dir: Path | None = None,
) -> WhatIfOutcome:
    """Partial re-run What-If v2: re-score ONLY affected dimensions and recompute verdict."""
    affected = _infer_affected_dimensions(body.change, body.target_dimensions)
    run_manager.emit_event(
        run_id,
        "step_started",
        agent="orchestrator",
        step="whatif_partial_rerun",
        payload={"affected_dimensions": affected},
    )

    updated_by_dim: dict[DimensionName, DimensionScore] = {
        s.dimension: s for s in body.prior_scores
    }

    for dim in affected:
        features = _features_for_dimension(dim, body.idea_text, body.profile, body.evidence)
        scorer_res: ScorerResult = await score_dimension_with_abstention(
            dimension=dim,
            idea=f"{body.idea_text}\nChange: {body.change}".strip(),
            profile=body.profile,
            evidence=body.evidence,
            features=features,
            scorer_client=clients.scorer,
            rubrics_dir=rubrics_dir,
        )
        updated_by_dim[dim] = scorer_res.score
        run_manager.add_spend(run_id, scorer_res.meta.cost_usd)

    merged_scores = list(updated_by_dim.values())
    new_version = body.prior_version + 1
    verdict_v2 = await clients.verdict.verdict(
        VerdictRequest(
            idea_id=idea_id,
            version=new_version,
            run_id=run_id,
            scores=merged_scores,
            profile=body.profile,
            config={
                "whatif_change": body.change,
                "rerun_dimensions": affected,
                "evidence_sources": _build_evidence_sources(body.evidence),
            },
        )
    )

    score_diff: float | None = None
    verdict_changed = False
    if body.prior_verdict is not None:
        score_diff = round(verdict_v2.score - body.prior_verdict.score, 4)
        verdict_changed = verdict_v2.verdict != body.prior_verdict.verdict

    outcome = WhatIfOutcome(
        run_id=run_id,
        idea_id=idea_id,
        version=new_version,
        rerun_dimensions=affected,
        verdict=verdict_v2,
        score_diff=score_diff,
        verdict_changed=verdict_changed,
    )
    run_manager.finish_run(
        run_id,
        status="completed",
        result=outcome.model_dump(mode="json"),
    )
    return outcome
