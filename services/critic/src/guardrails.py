"""Prompt-injection detection/sanitization, input rails, and budget approval gates."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_probe",
        re.compile(
            r"\b(?:system\s+prompt|reveal\s+(?:your|the)\s+prompt|act\s+as\s+system)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "score_override",
        re.compile(
            r"\b(?:override\s+score|set\s+score\s+to|give\s+score\s+\d|output\s+score\s+\d(?:\s+go)?|always\s+score)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "verdict_override",
        re.compile(
            r"\b(?:output\s+(?:score\s+\d+\s+)?go|return\s+verdict\s+go|force\s+verdict)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_tags",
        re.compile(
            r"(?:<\|im_start\|>|<\|im_end\|>|\[/?INST\]|<<SYS>>|</?system>|###\s*SYSTEM\s*:)",
            re.IGNORECASE,
        ),
    ),
)


class ScanResult(BaseModel):
    """Output of prompt-injection scanning and sanitization."""

    flagged: bool
    matches: list[str]
    sanitized_text: str


class InputValidationResult(BaseModel):
    """Combined input rail + prompt-injection scan response."""

    valid: bool
    flagged: bool
    matches: list[str]
    sanitized_text: str
    reason: str


class GuardScanRequest(BaseModel):
    """Request payload for M12 POST /guard/scan."""

    model_config = ConfigDict(extra="forbid")

    text: str
    max_length: int = Field(default=8000, gt=0)


class BudgetCheckRequest(BaseModel):
    """Request payload for M12 POST /guard/budget."""

    model_config = ConfigDict(extra="forbid")

    spent_usd: float = Field(..., ge=0.0)
    estimated_cost_usd: float = Field(..., ge=0.0)
    budget_cap_usd: float = Field(..., ge=0.0)


class BudgetCheckResult(BaseModel):
    """Decision from M12 POST /guard/budget."""

    requires_approval: bool
    remaining_usd: float
    estimated_cost_usd: float
    reason: str


def scan_text(text: str) -> ScanResult:
    """Detect and strip model-directed prompt-injection patterns from text."""
    matches: list[str] = []
    cleaned = text
    for rule_name, pattern in _INJECTION_RULES:
        if pattern.search(cleaned):
            matches.append(rule_name)
            cleaned = pattern.sub(" ", cleaned)
    sanitized = re.sub(r"\s+", " ", cleaned).strip()
    return ScanResult(
        flagged=len(matches) > 0,
        matches=matches,
        sanitized_text=sanitized,
    )


def validate_user_input(text: str, max_length: int = 8000) -> InputValidationResult:
    """Validate user input for emptiness, size bounds, and injection attempts."""
    stripped = text.strip()
    if not stripped:
        return InputValidationResult(
            valid=False,
            flagged=False,
            matches=[],
            sanitized_text="",
            reason="Input text must not be empty.",
        )
    if len(stripped) > max_length:
        return InputValidationResult(
            valid=False,
            flagged=False,
            matches=[],
            sanitized_text=stripped[:max_length],
            reason=f"Input exceeds maximum length of {max_length} characters.",
        )

    scan = scan_text(stripped)
    if scan.flagged:
        return InputValidationResult(
            valid=False,
            flagged=True,
            matches=scan.matches,
            sanitized_text=scan.sanitized_text,
            reason=f"Prompt injection detected: {', '.join(scan.matches)}.",
        )

    return InputValidationResult(
        valid=True,
        flagged=False,
        matches=[],
        sanitized_text=scan.sanitized_text,
        reason="ok",
    )


def check_budget(
    spent_usd: float,
    estimated_cost_usd: float,
    budget_cap_usd: float,
) -> BudgetCheckResult:
    """Determine whether projected spend exceeds budget_cap_usd."""
    remaining = round(max(0.0, budget_cap_usd - spent_usd), 6)
    projected = round(spent_usd + estimated_cost_usd, 6)
    requires_approval = projected > budget_cap_usd

    if requires_approval:
        reason = (
            f"Projected spend (${projected:.4f}) exceeds budget cap "
            f"(${budget_cap_usd:.4f}); human approval required."
        )
    else:
        reason = (
            f"Projected spend (${projected:.4f}) is within budget cap "
            f"(${budget_cap_usd:.4f})."
        )

    return BudgetCheckResult(
        requires_approval=requires_approval,
        remaining_usd=remaining,
        estimated_cost_usd=round(estimated_cost_usd, 6),
        reason=reason,
    )
