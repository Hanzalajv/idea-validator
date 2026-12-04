"""FastAPI application for Module M6 (Knowledge Base) on port 8003."""

from __future__ import annotations

import logging
from typing import cast

import uvicorn
from fastapi import FastAPI, HTTPException, Request, status

from libs.schemas.api import SearchRequest, SearchResponse
from services.kb.src.config import Settings
from services.kb.src.embedder import Embedder, create_embedder
from services.kb.src.store import (
    KnowledgeBaseStore,
    MetadataRepository,
    QdrantVectorStore,
    SQLAlchemyMetadataRepository,
    UnavailableMetadataRepository,
    VectorStore,
)

logger = logging.getLogger(__name__)


def _metadata(request: Request) -> MetadataRepository:
    return cast(MetadataRepository, request.app.state.metadata_repository)


def _vectors(request: Request) -> VectorStore:
    return cast(VectorStore, request.app.state.vector_store)


def _kb_store(request: Request) -> KnowledgeBaseStore:
    return cast(KnowledgeBaseStore, request.app.state.kb_store)


def create_app(
    settings: Settings | None = None,
    *,
    metadata_repository: MetadataRepository | None = None,
    vector_store: VectorStore | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    """Create the Knowledge Base API with injectable persistence adapters."""
    resolved_settings = settings or Settings.from_env()
    resolved_settings.validate()
    resolved_embedder = embedder or create_embedder(resolved_settings.embedding_model)

    if metadata_repository is None:
        if resolved_settings.database_url:
            metadata_repository = SQLAlchemyMetadataRepository.from_url(
                resolved_settings.database_url
            )
        else:
            metadata_repository = UnavailableMetadataRepository()
    if vector_store is None:
        vector_store = QdrantVectorStore(
            url=resolved_settings.qdrant_url,
            collection=resolved_settings.qdrant_collection,
            dimension=resolved_embedder.dimension,
        )

    application = FastAPI(
        title="Idea Validator Knowledge Base (M6)",
        version="0.1.0",
    )
    application.state.settings = resolved_settings
    application.state.metadata_repository = metadata_repository
    application.state.vector_store = vector_store
    application.state.kb_store = KnowledgeBaseStore(
        metadata_repository,
        vector_store,
        resolved_embedder,
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/ready")
    def ready(request: Request) -> dict[str, str]:
        try:
            _metadata(request).health_check()
        except Exception as exc:
            logger.exception("Postgres readiness check failed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Postgres dependency is unavailable",
            ) from exc
        try:
            _vectors(request).health_check()
        except Exception as exc:
            logger.exception("Qdrant readiness check failed")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Qdrant dependency is unavailable",
            ) from exc
        return {"status": "ready"}

    @application.post("/search", response_model=SearchResponse)
    def search(request: SearchRequest, req: Request) -> SearchResponse:
        try:
            items = _kb_store(req).search(
                request.query,
                request.top_k,
                request.filters,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        return SearchResponse(items=items, total=len(items))

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.kb.src.main:app", host="0.0.0.0", port=8003)
