"""Deterministic evaluation harness (Kubernetes Job entry point) for regression gating."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from libs.schemas import ClaimCheckRequest, EvidenceItem, StudentProfile
from services.critic.src.claim_checker import check_claims
from services.validators.src.config import Settings as ValidatorSettings
from services.validators.src.demand_scorer import compute_demand_features, score_demand
from services.validators.src.scorer_client import (
    AdaptiveScorerClient,
    LLMClient,
    LLMCompletion,
)


class EvalMetrics(BaseModel):
    """Quality, reliability, latency, and cost metrics produced by eval_harness."""

    total_cases: int
    schema_validity_rate: float
    evidence_citation_rate: float
    abstention_rate: float
    avg_latency_ms: float
    cost_per_verdict_usd: float


class EvalReport(BaseModel):
    """Comparison report written by eval_harness."""

    status: str
    metrics: EvalMetrics
    baseline: EvalMetrics
    regressions: list[str]
    generated_at: str


class _DeterministicEvalLLM(LLMClient):
    """Zero-spend deterministic LLM client used by the offline evaluation harness."""

    async def complete_json(
        self, *, system_prompt: str, user_prompt: str, model: str
    ) -> LLMCompletion:
        _ = (system_prompt, model)
        req = json.loads(user_prompt)
        dim = str(req["rubric"]["dimension"])
        ev_ids = [item["evidence_id"] for item in req.get("evidence", [])]
        payload = {
            "dimension": dim,
            "score": 4.0,
            "confidence": 0.85,
            "evidence_ids": ev_ids,
            "features": req["rubric"]["computed_features"],
            "reason": "Engineering teams lose 4+ hours weekly manually triaging flaky CI.",
            "rubric_version": f"{dim}@v1",
            "model": "eval-deterministic-v1",
        }
        return LLMCompletion(
            content=json.dumps(payload),
            tokens_in=150,
            tokens_out=50,
            cost_usd=0.0005,
            model="eval-deterministic-v1",
        )


def _default_eval_profile() -> StudentProfile:
    return StudentProfile(
        user_id="eval_user",
        skills=["python", "fastapi", "react"],
        weeks_available=8,
        hours_per_week=15,
        team_size=2,
        compute="laptop",
        goal="portfolio",
        interests=["devtools"],
    )


def _default_eval_evidence() -> list[EvidenceItem]:
    return [
        EvidenceItem(
            evidence_id="ev_eval_1",
            card_id="card_eval_1",
            quote="Engineering teams lose 4+ hours weekly manually triaging flaky CI builds.",
            source="hackernews",
            url="https://news.ycombinator.com/item?id=101",
            retrieved_at="2026-12-04T00:00:00Z",
        ),
        EvidenceItem(
            evidence_id="ev_eval_2",
            card_id="card_eval_2",
            quote="Flaky CI test logs waste hours of engineering time on GitHub Actions.",
            source="github",
            url="https://github.com/example/ci-triage",
            retrieved_at="2026-12-04T00:00:01Z",
        ),
    ]


async def run_eval_suite(rubrics_dir: Path = Path("rubrics")) -> EvalMetrics:
    """Execute deterministic quality, citation, abstention, latency, and cost checks."""
    profile = _default_eval_profile()
    evidence = _default_eval_evidence()
    settings = ValidatorSettings(
        scorer_url="",
        llm_api_key="eval-key",
        llm_base_url="https://eval.local/v1",
        llm_model="eval-deterministic-v1",
        kb_url="",
        analyst_url="",
        critic_url="",
        agentops_url="",
        rubrics_dir=rubrics_dir,
        scorer_timeout_seconds=10.0,
    )
    scorer = AdaptiveScorerClient(settings=settings, llm_client=_DeterministicEvalLLM())

    total_cases = 4
    valid_schemas = 0
    citation_passes = 0
    citation_total = 0
    abstention_passes = 0
    abstention_total = 0
    latencies: list[float] = []
    costs: list[float] = []

    # Case 1 & 2: Evidence-backed scoring + Critic citation verification
    for idx in range(2):
        t0 = time.perf_counter()
        results = await score_demand(
            idea=f"CI flaky test triage bot #{idx + 1}",
            profile=profile,
            evidence=evidence,
            scorer_client=scorer,
            rubrics_dir=rubrics_dir,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        res = results[0]
        costs.append(res.meta.cost_usd)
        valid_schemas += 1

        citation_total += 1
        cited = ", ".join(res.score.evidence_ids)
        claim_text = f"{res.score.reason} [{cited}]"
        check_resp = check_claims(
            ClaimCheckRequest(claims=[claim_text], evidence=evidence)
        )
        if check_resp.passed:
            citation_passes += 1

    # Case 3 & 4: Empty-evidence abstention verification
    for idx in range(2):
        t0 = time.perf_counter()
        _ = compute_demand_features([])
        results = await score_demand(
            idea=f"Unsupported speculative idea #{idx + 1}",
            profile=profile,
            evidence=[],
            scorer_client=scorer,
            rubrics_dir=rubrics_dir,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        res = results[0]
        costs.append(res.meta.cost_usd)
        valid_schemas += 1

        abstention_total += 1
        if res.score.confidence == 0.0 and res.score.evidence_ids == []:
            abstention_passes += 1

    return EvalMetrics(
        total_cases=total_cases,
        schema_validity_rate=round(valid_schemas / total_cases, 4),
        evidence_citation_rate=round(citation_passes / max(1, citation_total), 4),
        abstention_rate=round(abstention_passes / max(1, abstention_total), 4),
        avg_latency_ms=round(sum(latencies) / total_cases, 3),
        cost_per_verdict_usd=round(sum(costs) / total_cases, 6),
    )


def compare_against_baseline(
    metrics: EvalMetrics,
    baseline: EvalMetrics,
    *,
    rate_tolerance: float = 0.02,
    cost_tolerance_ratio: float = 0.25,
    max_latency_ms: float = 5000.0,
) -> list[str]:
    """Compare current EvalMetrics against baseline and return regression reasons."""
    regressions: list[str] = []

    if metrics.schema_validity_rate < baseline.schema_validity_rate - rate_tolerance:
        regressions.append(
            f"schema_validity_rate regressed: {metrics.schema_validity_rate} < "
            f"{baseline.schema_validity_rate} (tol {rate_tolerance})"
        )
    if metrics.evidence_citation_rate < baseline.evidence_citation_rate - rate_tolerance:
        regressions.append(
            f"evidence_citation_rate regressed: {metrics.evidence_citation_rate} < "
            f"{baseline.evidence_citation_rate} (tol {rate_tolerance})"
        )
    if metrics.abstention_rate < baseline.abstention_rate - rate_tolerance:
        regressions.append(
            f"abstention_rate regressed: {metrics.abstention_rate} < "
            f"{baseline.abstention_rate} (tol {rate_tolerance})"
        )

    allowed_cost = baseline.cost_per_verdict_usd * (1.0 + cost_tolerance_ratio)
    if baseline.cost_per_verdict_usd > 0 and metrics.cost_per_verdict_usd > allowed_cost:
        regressions.append(
            f"cost_per_verdict_usd regressed: {metrics.cost_per_verdict_usd} > {allowed_cost}"
        )

    if metrics.avg_latency_ms > max_latency_ms:
        regressions.append(
            f"avg_latency_ms exceeded ceiling: {metrics.avg_latency_ms} > {max_latency_ms}"
        )

    return regressions


def execute_harness(
    *,
    baseline_path: Path,
    output_path: Path,
    init_baseline: bool = False,
    rubrics_dir: Path = Path("rubrics"),
    rate_tolerance: float = 0.02,
) -> tuple[int, EvalReport]:
    """Run evaluation suite, compare with baseline, write output, and return exit code."""
    metrics = asyncio.run(run_eval_suite(rubrics_dir=rubrics_dir))

    if not baseline_path.is_file():
        if not init_baseline:
            raise FileNotFoundError(
                f"Baseline file not found: {baseline_path} (pass --init-baseline to create)"
            )
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(
            metrics.model_dump_json(indent=2), encoding="utf-8"
        )
        baseline = metrics
    else:
        baseline = EvalMetrics.model_validate_json(
            baseline_path.read_text(encoding="utf-8")
        )

    regressions = compare_against_baseline(
        metrics, baseline, rate_tolerance=rate_tolerance
    )
    passed = len(regressions) == 0
    report = EvalReport(
        status="pass" if passed else "fail",
        metrics=metrics,
        baseline=baseline,
        regressions=regressions,
        generated_at=datetime.now(UTC).isoformat(),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return (0 if passed else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run AgenticOps evaluation harness.")
    parser.add_argument(
        "--baseline", type=Path, default=Path("eval/results/baseline.json")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("eval/results/latest_eval.json")
    )
    parser.add_argument("--rubrics-dir", type=Path, default=Path("rubrics"))
    parser.add_argument("--init-baseline", action="store_true")
    parser.add_argument("--tolerance", type=float, default=0.02)
    args = parser.parse_args(argv)

    try:
        exit_code, report = execute_harness(
            baseline_path=args.baseline,
            output_path=args.output,
            init_baseline=args.init_baseline,
            rubrics_dir=args.rubrics_dir,
            rate_tolerance=args.tolerance,
        )
    except FileNotFoundError as exc:
        print(f"Evaluation failed: {exc}")
        return 1

    print(
        f"Eval status={report.status} schema={report.metrics.schema_validity_rate} "
        f"citation={report.metrics.evidence_citation_rate} "
        f"abstention={report.metrics.abstention_rate}"
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
