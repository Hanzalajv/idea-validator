"""Claim citation verification and Skeptic challenge penalty math."""

from __future__ import annotations

import re
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field

from libs.schemas import (
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionName,
    DimensionScore,
    EvidenceItem,
)

_BRACKET_CITE_RE = re.compile(r"\[([^\[\]]+)\]")
_PAREN_CITE_RE = re.compile(r"\(([^()]+)\)")
_EXPLICIT_EVID_RE = re.compile(r"\b(ev(?:idence)?_[A-Za-z0-9_-]+)\b", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
    }
)


class SkepticObjection(BaseModel):
    """Evidence-backed Skeptic challenge targeting a scored dimension."""

    model_config = ConfigDict(extra="forbid")

    dimension: DimensionName
    claim: str = Field(..., min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)


class ChallengeRequest(BaseModel):
    """Request payload for M12 POST /challenge."""

    model_config = ConfigDict(extra="forbid")

    scores: list[DimensionScore]
    objections: list[SkepticObjection] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)


class RejectedObjection(BaseModel):
    """Unsupported Skeptic objection discarded during challenge validation."""

    dimension: DimensionName
    claim: str
    evidence_ids: list[str]
    reason: str


class ChallengeResponse(BaseModel):
    """Adjusted scores and objection audit trail returned by POST /challenge."""

    scores: list[DimensionScore]
    accepted_objections: list[SkepticObjection]
    discarded_objections: list[RejectedObjection]
    penalties_by_dimension: dict[DimensionName, float]


def _stem_token(token: str) -> str:
    if len(token) <= 4:
        return token
    for suffix in ("ing", "ies", "es", "ed", "ly", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            if suffix == "ies":
                return token[:-3] + "y"
            return token[: -len(suffix)]
    return token


def _content_tokens(text: str) -> set[str]:
    tokens = _TOKEN_RE.findall(text.lower())
    out: set[str] = set()
    for tok in tokens:
        if tok in _STOPWORDS:
            continue
        if len(tok) < 3 and not tok.isdigit():
            continue
        out.add(_stem_token(tok))
    return out


def _looks_like_id_token(token: str) -> bool:
    if not token or " " in token:
        return False
    return bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", token)) and (
        "_" in token or "-" in token or any(ch.isdigit() for ch in token)
    )


def _extract_inline_evidence_ids(claim: str) -> tuple[list[str], str]:
    found: list[str] = []
    seen: set[str] = set()

    def _add(ev_id: str) -> None:
        cleaned = ev_id.strip().strip("\"'")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)

    cleaned_claim = claim

    for match in _BRACKET_CITE_RE.finditer(claim):
        raw_inner = match.group(1)
        parts = [p.strip() for p in re.split(r"[,;\s]+", raw_inner) if p.strip()]
        if parts and all(_looks_like_id_token(p) for p in parts):
            for part in parts:
                _add(part)
            cleaned_claim = cleaned_claim.replace(match.group(0), " ")

    for match in _PAREN_CITE_RE.finditer(claim):
        raw_inner = match.group(1)
        stripped = re.sub(
            r"^(?:evidence_ids?|evidence|sources?|refs?)\s*[:=]\s*",
            "",
            raw_inner.strip(),
            flags=re.IGNORECASE,
        )
        parts = [p.strip() for p in re.split(r"[,;\s]+", stripped) if p.strip()]
        if parts and all(_looks_like_id_token(p) for p in parts):
            for part in parts:
                _add(part)
            cleaned_claim = cleaned_claim.replace(match.group(0), " ")

    for match in _EXPLICIT_EVID_RE.finditer(cleaned_claim):
        _add(match.group(1))
        cleaned_claim = cleaned_claim.replace(match.group(0), " ")

    return found, cleaned_claim.strip()


def _verify_against_evidence(
    claim_text: str,
    evidence_ids: list[str],
    evidence_map: dict[str, EvidenceItem],
) -> tuple[bool, str]:
    if not evidence_ids:
        return False, "missing_citation"

    missing = [ev_id for ev_id in evidence_ids if ev_id not in evidence_map]
    if missing:
        return False, f"unknown_evidence_id:{','.join(missing)}"

    claim_tokens = _content_tokens(claim_text)
    if not claim_tokens:
        return False, "empty_claim_content"

    quote_text = " ".join(evidence_map[ev_id].quote for ev_id in evidence_ids)
    quote_tokens = _content_tokens(quote_text)
    overlap = claim_tokens & quote_tokens

    min_required = 1 if len(claim_tokens) <= 3 else 2
    overlap_ratio = len(overlap) / len(claim_tokens)
    if len(overlap) < min_required or overlap_ratio < 0.15:
        return False, "unrelated_evidence"

    return True, "supported"


def check_claims(request: ClaimCheckRequest) -> ClaimCheckResponse:
    """Validate each claim in request.claims against request.evidence."""
    evidence_map = {item.evidence_id: item for item in request.evidence}
    unsupported: list[str] = []
    details: list[dict[str, str]] = []

    for claim in request.claims:
        cited_ids, stripped_claim = _extract_inline_evidence_ids(claim)

        if not cited_ids and request.verdict is not None:
            for dim_score in request.verdict.scores:
                if dim_score.reason.strip() == claim.strip():
                    cited_ids = list(dim_score.evidence_ids)
                    break

        ok, status_reason = _verify_against_evidence(
            stripped_claim, cited_ids, evidence_map
        )
        if not ok:
            unsupported.append(claim)
        details.append(
            {
                "claim": claim,
                "status": "supported" if ok else "unsupported",
                "reason": status_reason,
                "evidence_ids": ",".join(cited_ids),
            }
        )

    return ClaimCheckResponse(
        passed=len(unsupported) == 0,
        unsupported_claims=unsupported,
        checked_count=len(request.claims),
        details=details,
    )


def apply_challenges(request: ChallengeRequest) -> ChallengeResponse:
    """Validate Skeptic objections and apply capped score/confidence penalties."""
    evidence_map = {item.evidence_id: item for item in request.evidence}
    accepted: list[SkepticObjection] = []
    discarded: list[RejectedObjection] = []
    accepted_counts: dict[DimensionName, int] = defaultdict(int)

    for objection in request.objections:
        ok, reason = _verify_against_evidence(
            objection.claim, objection.evidence_ids, evidence_map
        )
        if ok:
            accepted.append(objection)
            accepted_counts[objection.dimension] += 1
        else:
            discarded.append(
                RejectedObjection(
                    dimension=objection.dimension,
                    claim=objection.claim,
                    evidence_ids=objection.evidence_ids,
                    reason=reason,
                )
            )

    adjusted_scores: list[DimensionScore] = []
    penalties: dict[DimensionName, float] = {}

    for dim_score in request.scores:
        count = accepted_counts.get(dim_score.dimension, 0)
        if count == 0:
            adjusted_scores.append(dim_score)
            penalties[dim_score.dimension] = 0.0
            continue

        score_penalty = min(1.0, 0.5 * count)
        confidence_penalty = 0.1 * count
        new_score = round(max(0.0, dim_score.score - score_penalty), 6)
        new_confidence = round(max(0.0, dim_score.confidence - confidence_penalty), 6)
        penalties[dim_score.dimension] = round(dim_score.score - new_score, 6)

        adjusted_scores.append(
            dim_score.model_copy(
                update={
                    "score": new_score,
                    "confidence": new_confidence,
                }
            )
        )

    return ChallengeResponse(
        scores=adjusted_scores,
        accepted_objections=accepted,
        discarded_objections=discarded,
        penalties_by_dimension=penalties,
    )
