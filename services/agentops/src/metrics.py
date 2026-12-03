"""Metrics aggregation and Prometheus text exposition for AgenticOps."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from libs.db.models import Approval, TraceIndex
from libs.schemas import TraceRecord
from services.agentops.src.storage import iter_all_traces


class AgentOpsMetrics(BaseModel):
    """Aggregated AgentOps operational metrics."""

    total_runs: int
    cost_per_verdict_avg: float
    latency_ms_by_agent: dict[str, float]
    cache_hit_rate: float
    fallback_count: int
    approval_count: int
    blocked_injection_count: int


def _is_fallback(record: TraceRecord) -> bool:
    model_lower = (record.model or "").lower()
    output_lower = record.output.lower()
    return "fallback" in model_lower or "fallback" in output_lower


def _is_blocked_injection(record: TraceRecord) -> bool:
    error_lower = (record.error or "").lower()
    output_lower = record.output.lower()
    combined = f"{error_lower} {output_lower}"
    return "blocked_injection" in combined or (
        "injection" in combined and "block" in combined
    )


def compute_metrics(
    db: Session,
    traces_dir: Path | None = None,
) -> AgentOpsMetrics:
    """Aggregate live metrics across stored JSONL traces and Postgres tables."""
    traces_by_run = iter_all_traces(traces_dir=traces_dir)
    index_rows = list(db.scalars(select(TraceIndex)).all())
    approval_count = int(
        db.scalar(select(func.count()).select_from(Approval)) or 0
    )

    all_records: list[TraceRecord] = [
        rec for records in traces_by_run.values() for rec in records
    ]

    if index_rows:
        total_runs = max(len(index_rows), len(traces_by_run))
        total_cost = sum(row.total_cost_usd for row in index_rows)
    else:
        total_runs = len(traces_by_run)
        total_cost = sum(rec.cost_usd for rec in all_records)

    cost_per_verdict_avg = (total_cost / total_runs) if total_runs > 0 else 0.0

    latencies: dict[str, list[int]] = defaultdict(list)
    for rec in all_records:
        latencies[rec.agent].append(rec.latency_ms)

    latency_ms_by_agent = {
        agent: round(sum(vals) / len(vals), 2)
        for agent, vals in sorted(latencies.items())
    }

    total_steps = len(all_records)
    cache_hits = sum(1 for rec in all_records if rec.cache_hit)
    cache_hit_rate = (cache_hits / total_steps) if total_steps > 0 else 0.0

    fallback_count = sum(1 for rec in all_records if _is_fallback(rec))
    blocked_injection_count = sum(
        1 for rec in all_records if _is_blocked_injection(rec)
    )

    return AgentOpsMetrics(
        total_runs=total_runs,
        cost_per_verdict_avg=round(cost_per_verdict_avg, 6),
        latency_ms_by_agent=latency_ms_by_agent,
        cache_hit_rate=round(cache_hit_rate, 6),
        fallback_count=fallback_count,
        approval_count=approval_count,
        blocked_injection_count=blocked_injection_count,
    )


def format_prometheus(metrics: AgentOpsMetrics) -> str:
    """Render AgentOpsMetrics in Prometheus text exposition format."""
    lines = [
        "# HELP agentops_total_runs Total number of recorded agent runs.",
        "# TYPE agentops_total_runs gauge",
        f"agentops_total_runs {metrics.total_runs}",
        "# HELP agentops_cost_per_verdict_avg Average total USD cost per run.",
        "# TYPE agentops_cost_per_verdict_avg gauge",
        f"agentops_cost_per_verdict_avg {metrics.cost_per_verdict_avg}",
        "# HELP agentops_cache_hit_rate Fraction of trace steps served from cache.",
        "# TYPE agentops_cache_hit_rate gauge",
        f"agentops_cache_hit_rate {metrics.cache_hit_rate}",
        "# HELP agentops_fallback_count Count of trace steps using fallback models/paths.",
        "# TYPE agentops_fallback_count gauge",
        f"agentops_fallback_count {metrics.fallback_count}",
        "# HELP agentops_approval_count Total recorded human-in-the-loop approvals.",
        "# TYPE agentops_approval_count gauge",
        f"agentops_approval_count {metrics.approval_count}",
        "# HELP agentops_blocked_injection_count Count of blocked prompt-injection events.",
        "# TYPE agentops_blocked_injection_count gauge",
        f"agentops_blocked_injection_count {metrics.blocked_injection_count}",
        "# HELP agentops_agent_latency_ms_avg Average step latency in ms by agent.",
        "# TYPE agentops_agent_latency_ms_avg gauge",
    ]
    for agent, avg_ms in metrics.latency_ms_by_agent.items():
        escaped_agent = agent.replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'agentops_agent_latency_ms_avg{{agent="{escaped_agent}"}} {avg_ms}')
    return "\n".join(lines) + "\n"
