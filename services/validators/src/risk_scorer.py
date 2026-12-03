"""Risk validation scorer detecting legal, privacy, safety, and ToS blockers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from libs.schemas import EvidenceItem, StudentProfile
from services.validators.src.base import score_dimension_with_abstention
from services.validators.src.scorer_client import ScorerClient, ScorerResult

_PII_KEYWORDS: tuple[str, ...] = (
    "pii",
    "patient",
    "medical",
    "health",
    "ssn",
    "tax",
    "secret",
    "credential",
    "password",
    "private",
)
_REGULATORY_KEYWORDS: tuple[str, ...] = (
    "hipaa",
    "gdpr",
    "legal",
    "prescription",
    "diagnos",
    "compliance",
    "scrape",
    "scraping",
    "tos",
    "copyright",
)


def compute_risk_features(
    idea: str | dict[str, Any],
    evidence: list[EvidenceItem],
) -> dict[str, float | int | str]:
    """Compute deterministic risk indicators from idea and evidence."""
    idea_text = idea if isinstance(idea, str) else " ".join(str(v) for v in idea.values())
    combined = f"{idea_text} {' '.join(e.quote for e in evidence)}".lower()

    pii_hits = sum(1 for kw in _PII_KEYWORDS if kw in combined)
    reg_hits = sum(1 for kw in _REGULATORY_KEYWORDS if kw in combined)

    pii_sensitivity = round(min(1.0, 0.2 * pii_hits), 3)
    regulatory_exposure = round(min(1.0, 0.25 * reg_hits), 3)
    hallucination_impact = round(
        0.7 if any(k in combined for k in ("medical", "legal", "tax")) else 0.25, 3
    )
    dependency_fragility = round(
        0.6 if any(k in combined for k in ("scrape", "scraping", "cookie")) else 0.2, 3
    )

    return {
        "pii_sensitivity": pii_sensitivity,
        "regulatory_exposure": regulatory_exposure,
        "hallucination_impact": hallucination_impact,
        "dependency_fragility": dependency_fragility,
    }


async def score_risk(
    *,
    idea: str | dict[str, Any],
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    scorer_client: ScorerClient,
    rubrics_dir: Path | None = None,
) -> list[ScorerResult]:
    """Score the 'risk' dimension."""
    features = compute_risk_features(idea, evidence)
    result = await score_dimension_with_abstention(
        dimension="risk",
        idea=idea,
        profile=profile,
        evidence=evidence,
        features=features,
        scorer_client=scorer_client,
        rubrics_dir=rubrics_dir,
    )
    return [result]
