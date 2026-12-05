"""Scoring service orchestrating local llama.cpp, 1-retry repair, and hosted fallback."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from libs.schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    StudentProfile,
    TraceRecord,
)
from services.scorer.src.backends import (
    BackendError,
    LLMChatCompletion,
    ScorerBackends,
)

logger = logging.getLogger(__name__)


class ScorerEndpointRequest(BaseModel):
    """Request payload accepted by M10 POST /score."""

    model_config = ConfigDict(extra="forbid")

    idea: str | dict[str, Any]
    dimension: DimensionName | None = None
    profile: StudentProfile
    features: dict[str, float | int | str] = Field(default_factory=dict)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    rubric: dict[str, Any] | None = None
    run_id: str = "scorer_run"
    step_id: int = 1


class ScorerEndpointResponse(BaseModel):
    """Validated DimensionScore plus execution metadata returned by POST /score."""

    score: DimensionScore
    used_fallback: bool
    retries: int
    latency_ms: int
    model: str


def load_rubric_for_dimension(
    dimension: DimensionName,
    rubrics_dir: Path,
) -> dict[str, Any]:
    """Load rubric YAML dictionary for the requested dimension."""
    path = rubrics_dir / f"{dimension}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Rubric YAML not found: {path}")
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"Rubric {path} must deserialize to a mapping.")
    return loaded


def _strip_json_fences(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    if "{" in stripped and "}" in stripped and not stripped.startswith("{"):
        start = stripped.find("{")
        end = stripped.rfind("}")
        if end > start:
            return stripped[start : end + 1].strip()
    return stripped


def _validate_score_json(
    raw_content: str,
    *,
    dimension: DimensionName,
    rubric_version: str,
    features: dict[str, float | int | str],
    model_name: str,
    valid_evidence_ids: set[str],
) -> DimensionScore:
    cleaned = re.sub(r",\s*([}\]])", r"\1", _strip_json_fences(raw_content))
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Scorer response must be a JSON object.")

    parsed["dimension"] = dimension
    raw_rv = parsed.get("rubric_version")
    parsed["rubric_version"] = (
        raw_rv
        if isinstance(raw_rv, str) and raw_rv.strip() and not raw_rv.strip().isdigit()
        else rubric_version
    )
    raw_model = parsed.get("model")
    parsed["model"] = (
        raw_model.strip()
        if isinstance(raw_model, str) and raw_model.strip()
        else model_name
    )
    raw_features = parsed.get("features")
    if isinstance(raw_features, dict) and raw_features:
        parsed["features"] = {
            str(k): (
                v
                if isinstance(v, (int, float, str)) and not isinstance(v, bool)
                else str(v)
            )
            for k, v in raw_features.items()
        }
    else:
        parsed["features"] = features
    if not isinstance(parsed.get("evidence_ids"), list):
        parsed["evidence_ids"] = []
    if not isinstance(parsed.get("reason"), str):
        parsed["reason"] = str(parsed.get("reason") or "")

    score_obj = DimensionScore.model_validate(parsed)
    hallucinated = [
        ev_id for ev_id in score_obj.evidence_ids if ev_id not in valid_evidence_ids
    ]
    if hallucinated:
        raise ValueError(f"Hallucinated evidence_ids not in input: {hallucinated}")
    return score_obj


def _build_prompts(
    *,
    rubric: dict[str, Any],
    idea: str | dict[str, Any],
    profile: StudentProfile,
    features: dict[str, float | int | str],
    evidence: list[EvidenceItem],
) -> tuple[str, str]:
    dim_name = str(rubric.get("dimension") or "demand_pain")
    rv_str = f"{dim_name}@v{rubric.get('version', 1)}"
    system_prompt = (
        "You are an objective rubric scoring model. Score the idea strictly "
        "using the provided rubric anchors, computed features, and evidence. "
        "Cite ONLY evidence_ids present in the input. Return ONLY valid JSON "
        f"matching DimensionScore (dimension='{dim_name}', score, confidence, "
        f"evidence_ids, features, reason, rubric_version='{rv_str}', model)."
    )
    user_payload = {
        "rubric": {
            "dimension": rubric.get("dimension"),
            "version": rubric.get("version", 1),
            "scale": rubric.get("scale", "0-5"),
            "anchors": rubric.get("anchors", {}),
        },
        "idea": idea,
        "profile": profile.model_dump(mode="json"),
        "features": features,
        "evidence": [item.model_dump(mode="json") for item in evidence],
    }
    return system_prompt, json.dumps(user_payload, sort_keys=True)


async def score_request(
    req: ScorerEndpointRequest,
    *,
    backends: ScorerBackends,
    rubrics_dir: Path,
    use_local_scorer: bool = True,
    scorer_backend: str = "local_llama",
) -> ScorerEndpointResponse:
    """Score a dimension via local LoRA/llama.cpp with 1 retry and hosted fallback."""
    started = time.perf_counter()

    resolved_dim = req.dimension or (
        req.rubric.get("dimension") if req.rubric is not None else None
    )
    if resolved_dim is None:
        raise ValueError("Either 'dimension' or 'rubric.dimension' must be provided.")
    dimension: DimensionName = resolved_dim

    rubric = (
        req.rubric
        if req.rubric is not None
        else load_rubric_for_dimension(dimension, rubrics_dir)
    )
    features = req.features or dict(rubric.get("computed_features", {}))
    rubric_version = f"{dimension}@v{rubric.get('version', 1)}"
    valid_ids = {item.evidence_id for item in req.evidence}

    system_prompt, base_user_prompt = _build_prompts(
        rubric=rubric,
        idea=req.idea,
        profile=req.profile,
        features=features,
        evidence=req.evidence,
    )

    retries = 0
    tokens_in = 0
    tokens_out = 0
    cost_usd = 0.0
    used_fallback = False
    final_score: DimensionScore | None = None
    last_error: str | None = None
    tool_name = scorer_backend if scorer_backend in {"local_lora", "local_llama"} else "local_llama"

    if use_local_scorer:
        # Primary path: Local backend with 1 retry on parse/validation/hallucination error
        for attempt in range(2):
            prompt = (
                base_user_prompt
                if attempt == 0
                else (
                    f"{base_user_prompt}\n\nREPAIR HINT: Previous output failed validation "
                    f"({last_error}). Return ONLY valid DimensionScore JSON citing only "
                    f"evidence_ids from {sorted(valid_ids)}."
                )
            )
            try:
                completion: LLMChatCompletion = await backends.local.complete_json(
                    system_prompt=system_prompt,
                    user_prompt=prompt,
                )
                tokens_in += completion.tokens_in
                tokens_out += completion.tokens_out
                cost_usd += completion.cost_usd
                final_score = _validate_score_json(
                    completion.content,
                    dimension=dimension,
                    rubric_version=rubric_version,
                    features=features,
                    model_name=completion.model,
                    valid_evidence_ids=valid_ids,
                )
                break
            except BackendError as exc:
                last_error = str(exc)
                break
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = str(exc)
                if attempt == 0:
                    retries += 1
                    continue

        # Fallback path: HostedFallbackClient when local failed twice or errored
        if final_score is None:
            used_fallback = True
            tool_name = "hosted_fallback"
            logger.warning(
                "Local scorer (%s) failed for dimension=%s run_id=%s (%s); "
                "falling back to hosted model.",
                scorer_backend,
                dimension,
                req.run_id,
                last_error,
            )
            fb_completion = await backends.fallback.complete_json(
                system_prompt=system_prompt,
                user_prompt=base_user_prompt,
            )
            tokens_in += fb_completion.tokens_in
            tokens_out += fb_completion.tokens_out
            cost_usd += fb_completion.cost_usd
            final_score = _validate_score_json(
                fb_completion.content,
                dimension=dimension,
                rubric_version=rubric_version,
                features=features,
                model_name=fb_completion.model,
                valid_evidence_ids=valid_ids,
            )
    else:
        # Hosted-first path (USE_LOCAL_SCORER=false): skip local llama.cpp completely
        tool_name = "hosted_llm"
        for attempt in range(2):
            prompt = (
                base_user_prompt
                if attempt == 0
                else (
                    f"{base_user_prompt}\n\nREPAIR HINT: Previous output failed validation "
                    f"({last_error}). Return ONLY valid DimensionScore JSON citing only "
                    f"evidence_ids from {sorted(valid_ids)}."
                )
            )
            hosted_completion = await backends.fallback.complete_json(
                system_prompt=system_prompt,
                user_prompt=prompt,
            )
            tokens_in += hosted_completion.tokens_in
            tokens_out += hosted_completion.tokens_out
            cost_usd += hosted_completion.cost_usd
            try:
                final_score = _validate_score_json(
                    hosted_completion.content,
                    dimension=dimension,
                    rubric_version=rubric_version,
                    features=features,
                    model_name=hosted_completion.model,
                    valid_evidence_ids=valid_ids,
                )
                break
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = str(exc)
                if attempt == 0:
                    retries += 1
                    continue
                raise

    assert final_score is not None
    latency_ms = int((time.perf_counter() - started) * 1000)

    output_payload: dict[str, Any] = {
        "fallback": used_fallback,
        "dimension_score": final_score.model_dump(mode="json"),
    }
    trace = TraceRecord(
        run_id=req.run_id,
        step_id=req.step_id,
        parent_step=None,
        agent="scorer.m10",
        kind="llm_call",
        tool=tool_name,
        input=f"dimension={dimension} evidence={len(req.evidence)}",
        output=json.dumps(output_payload),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=round(cost_usd, 8),
        latency_ms=latency_ms,
        retries=retries,
        model=final_score.model,
        cache_hit=False,
        error=last_error if used_fallback else None,
        ts=datetime.now(UTC).isoformat(),
    )
    await backends.tracer.emit(trace)

    return ScorerEndpointResponse(
        score=final_score,
        used_fallback=used_fallback,
        retries=retries,
        latency_ms=latency_ms,
        model=final_score.model,
    )
