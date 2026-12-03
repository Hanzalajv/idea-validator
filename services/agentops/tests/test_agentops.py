"""Verification tests for Module M13 (AgenticOps): tracing, metrics, and replay."""

from __future__ import annotations

import socket
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from libs.db.models import Approval, Base, TraceIndex
from libs.schemas import TraceRecord
from services.agentops.src.config import Settings
from services.agentops.src.main import create_app, get_db
from services.agentops.src.replay import main as replay_main


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


@compiles(UUID, "sqlite")
def _compile_uuid_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


def _create_sqlite_engine() -> Engine:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return engine


def _trace_payload(
    *,
    run_id: str,
    step_id: int,
    agent: str,
    kind: str = "llm_call",
    tool: str | None = None,
    cost_usd: float = 0.01,
    latency_ms: int = 100,
    model: str | None = "gpt-4o-mini",
    cache_hit: bool = False,
    error: str | None = None,
    output: str = "ok",
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "step_id": step_id,
        "parent_step": None,
        "agent": agent,
        "kind": kind,
        "tool": tool,
        "input": f"input for step {step_id}",
        "output": output,
        "tokens_in": 100,
        "tokens_out": 50,
        "cost_usd": cost_usd,
        "latency_ms": latency_ms,
        "retries": 0,
        "model": model,
        "cache_hit": cache_hit,
        "error": error,
        "ts": "2026-12-04T00:00:00Z",
    }


@pytest.fixture()
def agentops_ctx(
    tmp_path: Path,
) -> Generator[tuple[TestClient, sessionmaker[Session], Path], None, None]:
    engine = _create_sqlite_engine()
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    traces_dir = tmp_path / "traces_store"
    settings = Settings(database_url="sqlite://", traces_dir=traces_dir)
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db

    with TestClient(app) as client:
        yield client, session_factory, traces_dir

    engine.dispose()


def test_health_and_ready(
    agentops_ctx: tuple[TestClient, sessionmaker[Session], Path],
) -> None:
    client, _, traces_dir = agentops_ctx
    assert traces_dir.is_dir()

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_post_trace_writes_jsonl_and_accumulates_traces_index(
    agentops_ctx: tuple[TestClient, sessionmaker[Session], Path],
) -> None:
    client, session_factory, traces_dir = agentops_ctx

    step_1 = _trace_payload(
        run_id="run_acc_001",
        step_id=1,
        agent="kb",
        kind="tool_call",
        tool="qdrant.search",
        cost_usd=0.005,
        latency_ms=40,
        model=None,
    )
    step_2 = _trace_payload(
        run_id="run_acc_001",
        step_id=2,
        agent="scorer",
        kind="llm_call",
        cost_usd=0.025,
        latency_ms=360,
    )

    resp_1 = client.post("/trace", json=step_1)
    assert resp_1.status_code == 201
    resp_2 = client.post("/trace", json=step_2)
    assert resp_2.status_code == 201

    jsonl_path = traces_dir / "run_acc_001.jsonl"
    assert jsonl_path.is_file()
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert TraceRecord.model_validate_json(lines[0]).step_id == 1
    assert TraceRecord.model_validate_json(lines[1]).step_id == 2

    with session_factory() as db:
        row = db.get(TraceIndex, "run_acc_001")
        assert row is not None
        assert row.total_cost_usd == pytest.approx(0.03)
        assert row.total_latency_ms == 400
        assert row.status == "ok"


def test_get_run_trace_returns_ordered_steps_and_404_for_unknown(
    agentops_ctx: tuple[TestClient, sessionmaker[Session], Path],
) -> None:
    client, _, _ = agentops_ctx

    # Post out of order to verify sorting by step_id on read.
    for step_id in (3, 1, 2):
        resp = client.post(
            "/trace",
            json=_trace_payload(run_id="run_order_001", step_id=step_id, agent="critic"),
        )
        assert resp.status_code == 201

    get_resp = client.get("/runs/run_order_001/trace")
    assert get_resp.status_code == 200
    items = [TraceRecord.model_validate(item) for item in get_resp.json()]
    assert [item.step_id for item in items] == [1, 2, 3]

    missing_resp = client.get("/runs/nonexistent_run/trace")
    assert missing_resp.status_code == 404


def test_metrics_json_and_prometheus_aggregation(
    agentops_ctx: tuple[TestClient, sessionmaker[Session], Path],
) -> None:
    client, session_factory, _ = agentops_ctx

    with session_factory() as db:
        db.add(
            Approval(
                run_id="run_m1",
                action="deep_web_search",
                estimated_cost_usd=0.5,
                decision="approved",
            )
        )
        db.commit()

    records = [
        _trace_payload(
            run_id="run_m1",
            step_id=1,
            agent="kb",
            kind="tool_call",
            tool="qdrant.search",
            cost_usd=0.01,
            latency_ms=100,
            model=None,
            cache_hit=True,
        ),
        _trace_payload(
            run_id="run_m1",
            step_id=2,
            agent="scorer",
            kind="llm_call",
            cost_usd=0.03,
            latency_ms=300,
            model="fallback-local-llm",
            cache_hit=False,
            output="Used fallback model due to timeout",
        ),
        _trace_payload(
            run_id="run_m2",
            step_id=1,
            agent="kb",
            kind="tool_call",
            tool="sanitizer",
            cost_usd=0.02,
            latency_ms=200,
            model=None,
            cache_hit=True,
            error="blocked_injection",
            output="blocked prompt injection payload",
        ),
        _trace_payload(
            run_id="run_m2",
            step_id=2,
            agent="scorer",
            kind="llm_call",
            cost_usd=0.02,
            latency_ms=500,
            cache_hit=False,
        ),
    ]
    for rec in records:
        assert client.post("/trace", json=rec).status_code == 201

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    data = metrics_resp.json()
    assert data["total_runs"] == 2
    assert data["cost_per_verdict_avg"] == pytest.approx(0.04)
    assert data["latency_ms_by_agent"]["kb"] == pytest.approx(150.0)
    assert data["latency_ms_by_agent"]["scorer"] == pytest.approx(400.0)
    assert data["cache_hit_rate"] == pytest.approx(0.5)
    assert data["fallback_count"] == 1
    assert data["approval_count"] == 1
    assert data["blocked_injection_count"] == 1

    prom_resp = client.get("/metrics/prometheus")
    assert prom_resp.status_code == 200
    assert "agentops_total_runs 2" in prom_resp.text
    assert 'agentops_agent_latency_ms_avg{agent="kb"} 150.0' in prom_resp.text


def test_replay_runs_offline_and_fails_on_missing_run(
    agentops_ctx: tuple[TestClient, sessionmaker[Session], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client, _, traces_dir = agentops_ctx

    steps = [
        _trace_payload(
            run_id="run_replay_001",
            step_id=1,
            agent="kb",
            kind="tool_call",
            tool="qdrant.search",
            cost_usd=0.0,
            latency_ms=45,
            model=None,
            cache_hit=True,
            output="4 evidence items",
        ),
        _trace_payload(
            run_id="run_replay_001",
            step_id=2,
            agent="scorer",
            kind="llm_call",
            cost_usd=0.015,
            latency_ms=255,
            output="demand_pain=4.0",
        ),
    ]
    for step in steps:
        assert client.post("/trace", json=step).status_code == 201

    def _forbid_network(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Network call attempted during deterministic replay!")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)

    exit_ok = replay_main(["run_replay_001"], traces_dir=traces_dir)
    captured = capsys.readouterr()
    assert exit_ok == 0
    assert "total_steps=2" in captured.out
    assert "total_latency_ms=300" in captured.out
    assert "cache_hits=1" in captured.out

    exit_missing = replay_main(["missing_run_999"], traces_dir=traces_dir)
    captured_err = capsys.readouterr()
    assert exit_missing == 1
    assert "Replay failed" in captured_err.err
