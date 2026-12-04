"""FastAPI application for Module M3 (Orchestrator) on port 8001."""

from __future__ import annotations

import asyncio
import uuid
from typing import Annotated, Any, cast

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict

from services.orchestrator.src.clients import ServiceClients
from services.orchestrator.src.config import Settings, get_settings
from services.orchestrator.src.run_manager import RunManager, RunNotFoundError
from services.orchestrator.src.workflows import (
    DiscoverOutcome,
    DiscoverRequestBody,
    ValidateOutcome,
    ValidateRequestBody,
    WhatIfOutcome,
    WhatIfRequestBody,
    run_discover,
    run_validate,
    run_whatif,
)


class ApprovalDecisionBody(BaseModel):
    """Request body for POST /runs/{run_id}/approve."""

    model_config = ConfigDict(extra="forbid")

    approved: bool


def _get_effective_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def _get_run_manager(request: Request) -> RunManager:
    return cast(RunManager, request.app.state.run_manager)


def _get_clients(request: Request) -> ServiceClients:
    return cast(ServiceClients, request.app.state.clients)


def create_app(
    settings: Settings | None = None,
    *,
    clients: ServiceClients | None = None,
    run_manager: RunManager | None = None,
) -> FastAPI:
    """Create and configure the Orchestrator FastAPI application."""
    resolved_settings = settings or get_settings()
    resolved_clients = clients or ServiceClients.from_settings(resolved_settings)
    resolved_manager = run_manager or RunManager()

    application = FastAPI(
        title="Idea Validator Orchestrator (M3)",
        version="0.1.0",
        description="Validate, Discover, and What-If v2 orchestration with U4 approvals and SSE.",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.state.settings = resolved_settings
    application.state.clients = resolved_clients
    application.state.run_manager = resolved_manager
    application.state.tasks = set()

    @application.get("/health")
    def health() -> dict[str, str]:
        """Liveness check returning HTTP 200."""
        return {"status": "ok"}

    @application.get("/ready")
    def ready(
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> dict[str, str]:
        """Readiness check verifying rubrics directory is available."""
        if not cfg.rubrics_dir.is_dir():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Rubrics directory missing: {cfg.rubrics_dir}",
            )
        return {"status": "ready", "rubrics_dir": str(cfg.rubrics_dir)}

    @application.post("/validate", response_model=ValidateOutcome)
    async def post_validate(
        body: ValidateRequestBody,
        request: Request,
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
        svc_clients: Annotated[ServiceClients, Depends(_get_clients)],
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> ValidateOutcome | JSONResponse:
        """Execute Validate workflow (or start in background if background=True)."""
        run_id = body.run_id or f"run_{uuid.uuid4().hex[:12]}"
        budget_cap = (
            body.budget_cap_usd
            if body.budget_cap_usd is not None
            else cfg.default_run_budget_usd
        )
        manager.create_run(run_id=run_id, mode="validate", budget_cap_usd=budget_cap)

        if body.background:
            async def _bg_validate() -> None:
                try:
                    await run_validate(
                        body=body,
                        run_id=run_id,
                        clients=svc_clients,
                        run_manager=manager,
                        rubrics_dir=cfg.rubrics_dir,
                    )
                except Exception as exc:
                    manager.finish_run(run_id, status="failed", error=str(exc))

            task: asyncio.Task[Any] = asyncio.create_task(_bg_validate())
            bg_tasks = cast(set[asyncio.Task[Any]], request.app.state.tasks)
            bg_tasks.add(task)
            task.add_done_callback(bg_tasks.discard)
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={"run_id": run_id, "status": "running"},
            )

        return await run_validate(
            body=body,
            run_id=run_id,
            clients=svc_clients,
            run_manager=manager,
            rubrics_dir=cfg.rubrics_dir,
        )

    @application.post("/discover", response_model=DiscoverOutcome)
    async def post_discover(
        body: DiscoverRequestBody,
        request: Request,
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
        svc_clients: Annotated[ServiceClients, Depends(_get_clients)],
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> DiscoverOutcome | JSONResponse:
        """Execute Discover workflow (or start in background if background=True)."""
        run_id = body.run_id or f"run_{uuid.uuid4().hex[:12]}"
        budget_cap = (
            body.budget_cap_usd
            if body.budget_cap_usd is not None
            else cfg.default_run_budget_usd
        )
        manager.create_run(run_id=run_id, mode="discover", budget_cap_usd=budget_cap)

        if body.background:
            async def _bg_discover() -> None:
                try:
                    await run_discover(
                        body=body,
                        run_id=run_id,
                        clients=svc_clients,
                        run_manager=manager,
                        rubrics_dir=cfg.rubrics_dir,
                    )
                except Exception as exc:
                    manager.finish_run(run_id, status="failed", error=str(exc))

            task: asyncio.Task[Any] = asyncio.create_task(_bg_discover())
            bg_tasks = cast(set[asyncio.Task[Any]], request.app.state.tasks)
            bg_tasks.add(task)
            task.add_done_callback(bg_tasks.discard)
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content={"run_id": run_id, "status": "running"},
            )

        return await run_discover(
            body=body,
            run_id=run_id,
            clients=svc_clients,
            run_manager=manager,
            rubrics_dir=cfg.rubrics_dir,
        )

    @application.post("/ideas/{idea_id}/whatif", response_model=WhatIfOutcome)
    async def post_whatif(
        idea_id: str,
        body: WhatIfRequestBody,
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
        svc_clients: Annotated[ServiceClients, Depends(_get_clients)],
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> WhatIfOutcome:
        """Re-run only affected dimension scorers and return What-If Version 2 verdict."""
        run_id = body.run_id or f"run_{uuid.uuid4().hex[:12]}"
        budget_cap = (
            body.budget_cap_usd
            if body.budget_cap_usd is not None
            else cfg.default_run_budget_usd
        )
        manager.create_run(run_id=run_id, mode="whatif", budget_cap_usd=budget_cap)
        return await run_whatif(
            idea_id=idea_id,
            body=body,
            run_id=run_id,
            clients=svc_clients,
            run_manager=manager,
            rubrics_dir=cfg.rubrics_dir,
        )

    @application.get("/runs/{run_id}/events")
    async def get_run_events(
        run_id: str,
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> StreamingResponse:
        """Stream Server-Sent Events (SSE) for live run progress and spend."""
        try:
            manager.get_run(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

        return StreamingResponse(
            manager.stream_events(run_id),
            media_type="text/event-stream",
        )

    @application.post("/runs/{run_id}/approve")
    async def post_approve(
        run_id: str,
        body: ApprovalDecisionBody,
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> dict[str, object]:
        """Resolve a pending U4 budget approval gate."""
        try:
            state = manager.resolve_approval(run_id, approved=body.approved)
        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        return {
            "run_id": state.run_id,
            "approved": body.approved,
            "status": state.status,
        }

    @application.get("/runs/{run_id}")
    async def get_run(
        run_id: str,
        manager: Annotated[RunManager, Depends(_get_run_manager)],
    ) -> dict[str, Any]:
        """Return current run status, spend, events, and final result."""
        try:
            return manager.get_run(run_id).to_summary()
        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.orchestrator.src.main:app", host="0.0.0.0", port=8001)
