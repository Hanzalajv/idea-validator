"""FastAPI application for Module M12 (Critic & Guardrails) on port 8007."""

from __future__ import annotations

from typing import Annotated, cast

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware

from libs.schemas import ClaimCheckRequest, ClaimCheckResponse
from services.critic.src.claim_checker import (
    ChallengeRequest,
    ChallengeResponse,
    apply_challenges,
    check_claims,
)
from services.critic.src.config import Settings, get_settings
from services.critic.src.guardrails import (
    BudgetCheckRequest,
    BudgetCheckResult,
    GuardScanRequest,
    InputValidationResult,
    check_budget,
    validate_user_input,
)
from services.critic.src.rubric_loader import load_rubrics


def _get_effective_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the Critic & Guardrails FastAPI application."""
    resolved_settings = settings or get_settings()
    application = FastAPI(
        title="Idea Validator Critic & Guardrails (M12)",
        version="0.1.0",
        description="Rubric validation, claim/citation checking, challenge math, and guardrails.",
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
        cfg: Annotated[Settings, Depends(_get_effective_settings)],
    ) -> dict[str, object]:
        """Readiness check verifying all 6 YAML rubrics load and validate cleanly."""
        try:
            loaded = load_rubrics(cfg.rubrics_dir)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Rubrics not ready: {exc}",
            ) from exc
        return {
            "status": "ready",
            "rubrics": loaded.manifest(),
        }

    @application.post("/check", response_model=ClaimCheckResponse)
    def post_check(body: ClaimCheckRequest) -> ClaimCheckResponse:
        """Verify claims are grounded in valid, non-fabricated evidence citations."""
        return check_claims(body)

    @application.post("/challenge", response_model=ChallengeResponse)
    def post_challenge(body: ChallengeRequest) -> ChallengeResponse:
        """Apply Skeptic evidence-backed penalties to dimension scores."""
        return apply_challenges(body)

    @application.post("/guard/scan", response_model=InputValidationResult)
    def post_guard_scan(body: GuardScanRequest) -> InputValidationResult:
        """Run prompt-injection detection and user input rail validation."""
        return validate_user_input(body.text, max_length=body.max_length)

    @application.post("/guard/budget", response_model=BudgetCheckResult)
    def post_guard_budget(body: BudgetCheckRequest) -> BudgetCheckResult:
        """Evaluate whether projected run cost requires human approval."""
        return check_budget(
            spent_usd=body.spent_usd,
            estimated_cost_usd=body.estimated_cost_usd,
            budget_cap_usd=body.budget_cap_usd,
        )

    return application


app = create_app()


if __name__ == "__main__":
    uvicorn.run("services.critic.src.main:app", host="0.0.0.0", port=8007)
