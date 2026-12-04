"""FastAPI application for Module M13 (AgenticOps) on port 8008."""

from __future__ import annotations

import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Annotated, cast

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from libs.db.session import SessionLocal
from libs.schemas import TraceRecord
from services.agentops.src.config import Settings, ensure_traces_dir, get_settings
from services.agentops.src.metrics import (
    AgentOpsMetrics,
    compute_metrics,
    format_prometheus,
)
from services.agentops.src.storage import TraceNotFoundError, append_trace, read_trace


def get_db(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Generator[Session, None, None]:
    """Yield a SQLAlchemy Session bound to DATABASE_URL."""
    db = SessionLocal(url=settings.database_url or None)
    try:
        yield db
    finally:
        db.close()


def _get_effective_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _verify_traces_dir_writable(traces_dir: Path) -> None:
    resolved = ensure_traces_dir(traces_dir)
    with tempfile.NamedTemporaryFile(dir=resolved, prefix=".ready_", delete=True):
        pass


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the AgenticOps FastAPI application."""
    resolved_settings = settings or get_settings()
    ensure_traces_dir(resolved_settings.traces_dir)

    application = FastAPI(
        title="Idea Validator AgenticOps (M13)",
        version="0.1.0",
        description="Structured JSONL tracing, metrics aggregation, and deterministic replay.",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.state.settings = resolved_settings

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness check returning HTTP 200."""
        return {"status": "ok"}

    @application.get("/ready")
    def ready(
        db: Annotated[Session, Depends(get_db)],
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> dict[str, str]:
        """Readiness check verifying Postgres SELECT 1 and writable TRACES_DIR."""
        try:
            db.execute(text("SELECT 1"))
            _verify_traces_dir_writable(cfg.traces_dir)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"AgentOps dependency not ready: {exc}",
            ) from exc
        return {
            "status": "ready",
            "postgres": "ok",
            "traces_dir": str(cfg.traces_dir),
        }

    @application.post("/trace", status_code=status.HTTP_201_CREATED)
    def post_trace(
        record: TraceRecord,
        db: Annotated[Session, Depends(get_db)],
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> dict[str, object]:
        """Append a TraceRecord to JSONL, stdout, and Postgres traces_index."""
        try:
            index_row = append_trace(record, db, traces_dir=cfg.traces_dir)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        return {
            "status": "recorded",
            "run_id": index_row.run_id,
            "step_id": record.step_id,
            "total_cost_usd": index_row.total_cost_usd,
            "total_latency_ms": index_row.total_latency_ms,
            "run_status": index_row.status,
        }

    @application.get("/runs/{run_id}/trace", response_model=list[TraceRecord])
    def get_run_trace(
        run_id: str,
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> list[TraceRecord]:
        """Return all ordered TraceRecord steps for run_id."""
        try:
            return read_trace(run_id, traces_dir=cfg.traces_dir)
        except TraceNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    @application.get("/metrics", response_model=AgentOpsMetrics)
    def get_metrics(
        db: Annotated[Session, Depends(get_db)],
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> AgentOpsMetrics:
        """Return aggregated AgentOps metrics in JSON format."""
        return compute_metrics(db, traces_dir=cfg.traces_dir)

    @application.get("/metrics/prometheus", response_class=PlainTextResponse)
    def get_metrics_prometheus(
        db: Annotated[Session, Depends(get_db)],
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> PlainTextResponse:
        """Return aggregated AgentOps metrics in Prometheus text exposition format."""
        metrics = compute_metrics(db, traces_dir=cfg.traces_dir)
        return PlainTextResponse(
            content=format_prometheus(metrics),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.agentops.src.main:app", host="0.0.0.0", port=8008)
