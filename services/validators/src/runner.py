"""Concurrent runner executing all 4 validation scorers via asyncio.gather."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from libs.schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    StudentProfile,
    TraceRecord,
)
from services.validators.src.competition_scorer import score_competition_and_differentiation
from services.validators.src.demand_scorer import score_demand
from services.validators.src.feasibility_scorer import score_feasibility_and_learning
from services.validators.src.risk_scorer import score_risk
from services.validators.src.scorer_client import ScorerCallMeta, ScorerClient, ScorerResult

_DIMENSION_ORDER: dict[DimensionName, int] = {
    "demand_pain": 0,
    "competition": 1,
    "differentiation": 2,
    "feasibility": 3,
    "risk": 4,
    "learning": 5,
}


@dataclass(frozen=True)
class ValidationRunResult:
    """Aggregated output of all 6 DimensionScore results plus M13 trace records."""

    scores: list[DimensionScore]
    metas: list[ScorerCallMeta]
    traces: list[TraceRecord]
    total_cost_usd: float
    total_latency_ms: int
    total_tokens_in: int
    total_tokens_out: int


async def run_validation(
    *,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    scorer_client: ScorerClient,
    run_id: str = "run_validation",
    rubrics_dir: Path | None = None,
    timeout_seconds: float = 45.0,
) -> ValidationRunResult:
    """Execute all 4 validation scorers concurrently with per-scorer timeouts."""
    tasks = [
        asyncio.wait_for(
            score_demand(
                idea=idea,
                profile=profile,
                evidence=evidence,
                scorer_client=scorer_client,
                rubrics_dir=rubrics_dir,
            ),
            timeout=timeout_seconds,
        ),
        asyncio.wait_for(
            score_competition_and_differentiation(
                idea=idea,
                profile=profile,
                evidence=evidence,
                scorer_client=scorer_client,
                rubrics_dir=rubrics_dir,
            ),
            timeout=timeout_seconds,
        ),
        asyncio.wait_for(
            score_feasibility_and_learning(
                idea=idea,
                profile=profile,
                evidence=evidence,
                scorer_client=scorer_client,
                rubrics_dir=rubrics_dir,
            ),
            timeout=timeout_seconds,
        ),
        asyncio.wait_for(
            score_risk(
                idea=idea,
                profile=profile,
                evidence=evidence,
                scorer_client=scorer_client,
                rubrics_dir=rubrics_dir,
            ),
            timeout=timeout_seconds,
        ),
    ]

    grouped_results: list[list[ScorerResult]] = list(await asyncio.gather(*tasks))
    flat_results = [item for group in grouped_results for item in group]
    flat_results.sort(key=lambda r: _DIMENSION_ORDER[r.score.dimension])

    ts = datetime.now(UTC).isoformat()
    traces = [
        TraceRecord(
            run_id=run_id,
            step_id=idx + 1,
            parent_step=None,
            agent=f"validator.{res.score.dimension}",
            kind="llm_call" if res.meta.backend != "abstention" else "decision",
            tool=res.meta.backend,
            input=f"dimension={res.score.dimension} evidence={len(evidence)}",
            output=res.score.model_dump_json(),
            tokens_in=res.meta.tokens_in,
            tokens_out=res.meta.tokens_out,
            cost_usd=res.meta.cost_usd,
            latency_ms=res.meta.latency_ms,
            retries=res.meta.retries,
            model=res.meta.model,
            cache_hit=False,
            error=None,
            ts=ts,
        )
        for idx, res in enumerate(flat_results)
    ]

    metas = [res.meta for res in flat_results]
    return ValidationRunResult(
        scores=[res.score for res in flat_results],
        metas=metas,
        traces=traces,
        total_cost_usd=round(sum(m.cost_usd for m in metas), 8),
        total_latency_ms=max((m.latency_ms for m in metas), default=0),
        total_tokens_in=sum(m.tokens_in for m in metas),
        total_tokens_out=sum(m.tokens_out for m in metas),
    )
