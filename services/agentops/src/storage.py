"""JSONL trace storage, stdout log emission, and Postgres traces_index upsert."""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy.orm import Session

from libs.db.models import TraceIndex
from libs.schemas import TraceRecord
from services.agentops.src.config import Settings, ensure_traces_dir

_VALID_RUN_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class TraceNotFoundError(FileNotFoundError):
    """Raised when the JSONL trace file for a run_id does not exist."""


def _trace_file_path(run_id: str, traces_dir: Path) -> Path:
    if not run_id or not _VALID_RUN_ID.match(run_id):
        raise ValueError(f"Invalid run_id: {run_id!r}")
    return traces_dir / f"{run_id}.jsonl"


def _resolve_dir(traces_dir: Path | None) -> Path:
    return traces_dir if traces_dir is not None else Settings.from_env().traces_dir


def append_trace(
    record: TraceRecord,
    db: Session,
    traces_dir: Path | None = None,
) -> TraceIndex:
    """Append a TraceRecord as JSONL, emit to stdout, and upsert traces_index."""
    target_dir = ensure_traces_dir(_resolve_dir(traces_dir))
    trace_path = _trace_file_path(record.run_id, target_dir)

    line = record.model_dump_json()
    with trace_path.open("a", encoding="utf-8") as fh:
        fh.write(f"{line}\n")

    # Emit structured JSON line to stdout for Kubernetes log aggregation.
    print(line, flush=True)

    status = "error" if record.error is not None else "ok"
    existing = db.get(TraceIndex, record.run_id)
    if existing is None:
        index_row = TraceIndex(
            run_id=record.run_id,
            total_cost_usd=record.cost_usd,
            total_latency_ms=record.latency_ms,
            status=status,
        )
        db.add(index_row)
    else:
        existing.total_cost_usd += record.cost_usd
        existing.total_latency_ms += record.latency_ms
        existing.status = status
        index_row = existing

    db.commit()
    db.refresh(index_row)
    return index_row


def read_trace(
    run_id: str,
    traces_dir: Path | None = None,
) -> list[TraceRecord]:
    """Read, validate, and step-sort all TraceRecord lines for run_id."""
    target_dir = _resolve_dir(traces_dir)
    trace_path = _trace_file_path(run_id, target_dir)
    if not trace_path.is_file():
        raise TraceNotFoundError(f"Trace not found for run_id '{run_id}'.")

    records: list[TraceRecord] = []
    with trace_path.open("r", encoding="utf-8") as fh:
        for raw_line in fh:
            stripped = raw_line.strip()
            if not stripped:
                continue
            records.append(TraceRecord.model_validate_json(stripped))

    records.sort(key=lambda rec: rec.step_id)
    return records


def iter_all_traces(
    traces_dir: Path | None = None,
) -> dict[str, list[TraceRecord]]:
    """Load and validate all JSONL trace files in TRACES_DIR keyed by run_id."""
    target_dir = ensure_traces_dir(_resolve_dir(traces_dir))
    grouped: dict[str, list[TraceRecord]] = {}
    for path in sorted(target_dir.glob("*.jsonl")):
        run_id = path.stem
        grouped[run_id] = read_trace(run_id, traces_dir=target_dir)
    return grouped
