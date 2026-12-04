"""FastAPI application for Module M11 (Verdict Engine) on port 8005."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import uvicorn
from fastapi import FastAPI, HTTPException, Request, status

from libs.schemas import Verdict, VerdictRequest
from services.verdict.src.config import Settings
from services.verdict.src.engine import Evaluation, evaluate_scores
from services.verdict.src.stability import assess_stability
from services.verdict.src.whatif import minimal_stable_go


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _build_verdict(
    request: VerdictRequest,
    settings: Settings,
    *,
    include_whatif: bool,
) -> Verdict:
    config: Mapping[str, Any] = request.config
    try:
        evaluation: Evaluation = evaluate_scores(
            request.scores, request.profile, config, settings
        )
        stability, sensitivity = assess_stability(
            request.scores,
            request.profile,
            config,
            settings,
            evaluation.verdict,
        )
        suggestions = (
            minimal_stable_go(request.scores, request.profile, config, settings)
            if include_whatif
            else []
        )
        weakest = min(request.scores, key=lambda item: item.score).dimension
        return Verdict(
            idea_id=request.idea_id,
            version=request.version,
            run_id=request.run_id,
            verdict=evaluation.verdict,
            stability=stability,
            score=evaluation.score,
            confidence=evaluation.confidence,
            gates=evaluation.gates,
            weights=evaluation.weights,
            thresholds=evaluation.thresholds,
            scores=request.scores,
            weakest_dimension=weakest,
            what_would_make_go=suggestions,
            sensitivity=sensitivity,
            versions={"rubric": "v1.0", "config": "v1.0", "verdict": "0.1.0"},
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the verdict API with injectable environment settings."""
    application = FastAPI(
        title="Idea Validator Verdict Engine (M11)",
        version="0.1.0",
    )
    application.state.settings = settings or Settings.from_env()

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    @application.post("/verdict", response_model=Verdict)
    def verdict(request: VerdictRequest, req: Request) -> Verdict:
        return _build_verdict(request, _settings(req), include_whatif=False)

    @application.post("/whatif", response_model=Verdict)
    def whatif(request: VerdictRequest, req: Request) -> Verdict:
        return _build_verdict(request, _settings(req), include_whatif=True)

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.verdict.src.main:app", host="0.0.0.0", port=8005)
