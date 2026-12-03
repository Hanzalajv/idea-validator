"""Deterministic offline trace replay CLI (no network calls)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from libs.schemas import TraceRecord
from services.agentops.src.storage import TraceNotFoundError, read_trace


@dataclass(frozen=True)
class ReplayStep:
    """Single replayed step using recorded outputs without external calls."""

    step_id: int
    agent: str
    kind: str
    target: str
    output: str
    cost_usd: float
    latency_ms: int
    cache_hit: bool
    error: str | None


@dataclass(frozen=True)
class ReplaySummary:
    """Aggregated summary produced by deterministic replay."""

    run_id: str
    total_steps: int
    total_cost_usd: float
    total_latency_ms: int
    cache_hits: int
    errors: int
    steps: list[ReplayStep]


def _replay_record(record: TraceRecord) -> ReplayStep:
    target = record.tool or record.model or "-"
    return ReplayStep(
        step_id=record.step_id,
        agent=record.agent,
        kind=record.kind,
        target=target,
        output=record.output,
        cost_usd=record.cost_usd,
        latency_ms=record.latency_ms,
        cache_hit=record.cache_hit,
        error=record.error,
    )


def replay_run(run_id: str, traces_dir: Path | None = None) -> ReplaySummary:
    """Load trace JSONL for run_id and deterministically replay each step."""
    records = read_trace(run_id, traces_dir=traces_dir)
    steps = [_replay_record(rec) for rec in records]
    return ReplaySummary(
        run_id=run_id,
        total_steps=len(steps),
        total_cost_usd=round(sum(step.cost_usd for step in steps), 6),
        total_latency_ms=sum(step.latency_ms for step in steps),
        cache_hits=sum(1 for step in steps if step.cache_hit),
        errors=sum(1 for step in steps if step.error is not None),
        steps=steps,
    )


def format_replay_report(summary: ReplaySummary) -> str:
    """Format a human-readable step-by-step replay report."""
    lines = [f"Replay for run_id={summary.run_id}"]
    for step in summary.steps:
        preview = step.output.replace("\n", " ")[:120]
        err_note = f" error={step.error}" if step.error else ""
        lines.append(
            f"  step={step.step_id} agent={step.agent} kind={step.kind} "
            f"target={step.target} cache_hit={step.cache_hit} "
            f"latency_ms={step.latency_ms} cost_usd={step.cost_usd:.6f}"
            f"{err_note} output={preview!r}"
        )
    lines.append(
        "Summary: "
        f"total_steps={summary.total_steps} "
        f"total_cost_usd={summary.total_cost_usd:.6f} "
        f"total_latency_ms={summary.total_latency_ms} "
        f"cache_hits={summary.cache_hits} "
        f"errors={summary.errors}"
    )
    return "\n".join(lines)


def main(
    argv: Sequence[str] | None = None,
    traces_dir: Path | None = None,
) -> int:
    """CLI entry point: python -m services.agentops.src.replay <run_id>."""
    parser = argparse.ArgumentParser(
        prog="python -m services.agentops.src.replay",
        description="Deterministically replay an AgentOps trace without network calls.",
    )
    parser.add_argument("run_id", help="Run ID whose JSONL trace should be replayed.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        summary = replay_run(args.run_id, traces_dir=traces_dir)
    except (TraceNotFoundError, ValidationError, ValueError, OSError) as exc:
        print(f"Replay failed for run_id={args.run_id}: {exc}", file=sys.stderr)
        return 1

    print(format_replay_report(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
