"""FastAPI application for Module M10 (Scoring Model Server) on port 8006."""

from __future__ import annotations

from typing import Annotated, cast

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status

from services.critic.src.rubric_loader import EXPECTED_DIMENSIONS
from services.scorer.src.backends import BackendError, ScorerBackends
from services.scorer.src.config import Settings, get_settings
from services.scorer.src.scoring_service import (
    ScorerEndpointRequest,
    ScorerEndpointResponse,
    load_rubric_for_dimension,
    score_request,
)


def _get_effective_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _get_backends(request: Request) -> ScorerBackends:
    return cast(ScorerBackends, request.app.state.backends)


def create_app(
    settings: Settings | None = None,
    *,
    backends: ScorerBackends | None = None,
) -> FastAPI:
    """Create and configure the Scoring Model Server FastAPI application."""
    resolved_settings = settings or get_settings()
    resolved_backends = backends or ScorerBackends.from_settings(resolved_settings)

    application = FastAPI(
        title="Idea Validator Scorer (M10)",
        version="0.1.0",
        description="Local llama.cpp rubric scorer with 1-retry repair and hosted fallback.",
    )
    application.state.settings = resolved_settings
    application.state.backends = resolved_backends

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness check returning HTTP 200."""
        return {"status": "ok"}

    @application.get("/ready")
    async def ready(
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
        svc_backends: Annotated[ScorerBackends, Depends(_get_backends)],
    ) -> dict[str, object]:
        """Readiness check verifying rubrics and local/fallback scoring backend."""
        try:
            for dim in EXPECTED_DIMENSIONS:
                load_rubric_for_dimension(dim, cfg.rubrics_dir)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Rubrics not ready: {exc}",
            ) from exc

        local_ok = await svc_backends.local.is_healthy() if cfg.use_local_scorer else False
        fallback_ok = await svc_backends.fallback.is_healthy()
        if not local_ok and not fallback_ok:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Scoring backend is not ready.",
            )
        return {
            "status": "ready",
            "scorer_backend": cfg.scorer_backend,
            "use_local_scorer": cfg.use_local_scorer,
            "local_ready": local_ok,
            "fallback_ready": fallback_ok,
        }

    @application.post("/score", response_model=ScorerEndpointResponse)
    async def post_score(
        body: ScorerEndpointRequest,
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
        svc_backends: Annotated[ScorerBackends, Depends(_get_backends)],
    ) -> ScorerEndpointResponse:
        """Score an idea dimension via local model with 1 retry and hosted fallback."""
        try:
            return await score_request(
                body,
                backends=svc_backends,
                rubrics_dir=cfg.rubrics_dir,
                use_local_scorer=cfg.use_local_scorer,
                scorer_backend=cfg.scorer_backend,
            )
        except BackendError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.scorer.src.main:app", host="0.0.0.0", port=8006)
