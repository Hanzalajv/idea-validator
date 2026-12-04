"""FastAPI application for Module M7 (Niche Analyst) on port 8004."""

from __future__ import annotations

import logging
from typing import cast

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, status

from services.analyst.src.clusterer import cluster_niches
from services.analyst.src.config import Settings
from services.analyst.src.models import NichesResponse
from services.analyst.src.repository import (
    AnalystRepository,
    SQLQdrantAnalystRepository,
    UnavailableAnalystRepository,
)

logger = logging.getLogger(__name__)


def _repository(request: Request) -> AnalystRepository:
    return cast(AnalystRepository, request.app.state.analyst_repository)


def create_app(
    settings: Settings | None = None,
    *,
    repository: AnalystRepository | None = None,
) -> FastAPI:
    """Create the Analyst API with an injectable offline-friendly repository."""
    resolved_settings = settings or Settings.from_env()
    resolved_settings.validate()
    if repository is None:
        if resolved_settings.database_url and resolved_settings.qdrant_url:
            repository = SQLQdrantAnalystRepository.from_settings(resolved_settings)
        else:
            repository = UnavailableAnalystRepository()

    application = FastAPI(title="Idea Validator Niche Analyst (M7)", version="0.1.0")
    application.state.settings = resolved_settings
    application.state.analyst_repository = repository

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/ready")
    def ready(request: Request) -> dict[str, str]:
        try:
            _repository(request).health_check()
        except Exception as exc:
            logger.exception("Analyst repository readiness check failed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Analyst repository is unavailable",
            ) from exc
        return {"status": "ready"}

    @application.get("/niches", response_model=NichesResponse)
    def niches(
        request: Request,
        limit: int = Query(default=10, ge=1, le=100),
        platform: str | None = Query(default=None, min_length=1),
        min_sources: int | None = Query(default=None, ge=1),
    ) -> NichesResponse:
        try:
            records = _repository(request).list_cards()
        except Exception as exc:
            logger.exception("Analyst could not load source-backed cards")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Analyst card repository is unavailable",
            ) from exc

        if platform is not None:
            normalized_platform = platform.strip().casefold()
            if not normalized_platform:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="platform must not be empty",
                )
            records = [
                record
                for record in records
                if record.source.casefold() == normalized_platform
            ]

        resolved_min_sources = min_sources or resolved_settings.min_niche_cards
        return NichesResponse(
            niches=cluster_niches(
                records,
                min_niche_cards=resolved_settings.min_niche_cards,
                min_sources=resolved_min_sources,
                limit=limit,
            )
        )

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.analyst.src.main:app", host="0.0.0.0", port=8004)
