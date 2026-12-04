"""FastAPI application for Module M4 (Tools Service) on port 8002."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response, status

from libs.schemas.api import FetchRequest, FetchResponse
from services.tools.src.config import Settings
from services.tools.src.fetcher import (
    DomainRateLimiter,
    FetchBlockedError,
    FetchTimeoutError,
    FetchUpstreamError,
    Resolver,
    fetch_url,
    resolve_host,
)


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _client(request: Request) -> httpx.AsyncClient:
    return cast(httpx.AsyncClient, request.app.state.http_client)


def create_app(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
    resolver: Resolver = resolve_host,
) -> FastAPI:
    """Create the Tools API with injectable HTTP and DNS interfaces."""
    resolved_settings = settings or Settings.from_env()
    resolved_settings.validate()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if http_client is not None:
            application.state.http_client = http_client
            try:
                yield
            finally:
                await http_client.aclose()
        else:
            async with httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
            ) as client:
                application.state.http_client = client
                yield

    application = FastAPI(
        title="Idea Validator Tools (M4)",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.resolver = resolver
    application.state.rate_limiter = DomainRateLimiter(
        resolved_settings.rate_limit_rps
    )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    @application.post("/fetch", response_model=FetchResponse)
    async def fetch(
        request: FetchRequest,
        req: Request,
        response: Response,
    ) -> FetchResponse:
        try:
            result = await fetch_url(
                request.url,
                max_chars=request.max_chars,
                client=_client(req),
                settings=_settings(req),
                resolver=cast(Resolver, req.app.state.resolver),
                rate_limiter=cast(DomainRateLimiter, req.app.state.rate_limiter),
            )
        except FetchBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except FetchTimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail=str(exc),
            ) from exc
        except FetchUpstreamError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        response.headers["X-Page-Title"] = result.title
        response.headers["X-Source-Domain"] = result.domain
        response.headers["X-Fetched-At"] = result.fetched_at
        return FetchResponse(
            url=result.url,
            status_code=result.status_code,
            content_type="text/plain",
            text=result.text,
            sanitized=True,
            fetched_at=result.fetched_at,
        )

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.tools.src.main:app", host="0.0.0.0", port=8002)
