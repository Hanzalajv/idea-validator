"""Verification tests for Phase 5: eval_harness, drift_report, and k8s/apps manifests."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobs.evaluation.drift_report import build_drift_report
from jobs.evaluation.drift_report import main as drift_main
from jobs.evaluation.eval_harness import EvalMetrics, execute_harness
from jobs.evaluation.eval_harness import main as harness_main

REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_RUBRICS_DIR = REPO_ROOT / "rubrics"
K8S_APPS_DIR = REPO_ROOT / "k8s" / "apps"


def test_eval_harness_passes_on_baseline_and_fails_on_regression(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline_path = tmp_path / "baseline.json"
    output_path = tmp_path / "latest_eval.json"

    # First run initializes baseline and exits 0
    exit_init = harness_main(
        [
            "--baseline",
            str(baseline_path),
            "--output",
            str(output_path),
            "--rubrics-dir",
            str(REPO_RUBRICS_DIR),
            "--init-baseline",
        ]
    )
    assert exit_init == 0
    assert baseline_path.is_file()
    assert output_path.is_file()
    report_ok = json.loads(output_path.read_text(encoding="utf-8"))
    assert report_ok["status"] == "pass"
    assert report_ok["metrics"]["schema_validity_rate"] == 1.0
    assert report_ok["metrics"]["evidence_citation_rate"] == 1.0
    assert report_ok["metrics"]["abstention_rate"] == 1.0

    # Simulate regression: current run has degraded evidence_citation_rate < baseline
    async def _regressed_eval(*_args: Any, **_kwargs: Any) -> EvalMetrics:
        return EvalMetrics(
            total_cases=4,
            schema_validity_rate=1.0,
            evidence_citation_rate=0.50,
            abstention_rate=1.0,
            avg_latency_ms=12.0,
            cost_per_verdict_usd=0.00025,
        )

    monkeypatch.setattr(
        "jobs.evaluation.eval_harness.run_eval_suite", _regressed_eval
    )
    exit_fail, report_fail = execute_harness(
        baseline_path=baseline_path,
        output_path=output_path,
        rubrics_dir=REPO_RUBRICS_DIR,
    )
    assert exit_fail == 1
    assert report_fail.status == "fail"
    assert any("evidence_citation_rate" in msg for msg in report_fail.regressions)


def test_drift_report_freshness_coverage_and_l1_shift_flag(tmp_path: Path) -> None:
    now = datetime(2026, 12, 4, tzinfo=UTC)

    # Stale cards (> 30d) + large verdict shift (L1 > 0.15)
    stale_report = build_drift_report(
        card_dates=[now - timedelta(days=d) for d in (5, 35, 45)],
        niche_statuses=["active", "active", "crowded"],
        source_counts_per_query=[4, 3, 1, 5],
        historical_verdicts=["GO", "GO", "GO", "PIVOT"],
        recent_verdicts=["NO-GO", "NO-GO", "INSUFFICIENT_EVIDENCE", "PIVOT"],
        now=now,
    )
    assert stale_report.freshness.median_age_days == pytest.approx(35.0)
    assert stale_report.freshness.max_age_days == pytest.approx(45.0)
    assert stale_report.freshness.stale_flagged is True
    assert stale_report.niche_coverage.active_niches_count == 2
    assert stale_report.niche_coverage.pct_queries_with_3plus_sources == 75.0
    assert stale_report.verdict_shift.l1_shift > 0.15
    assert stale_report.verdict_shift.drift_flagged is True

    # Fresh cards + identical verdict distribution (no drift)
    stable_report = build_drift_report(
        card_dates=[now - timedelta(days=d) for d in (1, 4, 7)],
        niche_statuses=["active"],
        source_counts_per_query=[4],
        historical_verdicts=["GO", "PIVOT"],
        recent_verdicts=["GO", "PIVOT"],
        now=now,
    )
    assert stable_report.freshness.stale_flagged is False
    assert stable_report.verdict_shift.l1_shift == 0.0
    assert stable_report.verdict_shift.drift_flagged is False

    # CLI run writes both JSON and Markdown
    out_json = tmp_path / "drift_report.json"
    exit_code = drift_main(["--source", "sample", "--output", str(out_json)])
    assert exit_code == 0
    assert out_json.is_file()
    assert out_json.with_suffix(".md").is_file()


def test_k8s_apps_manifests_valid_namespace_probes_and_resources() -> None:
    expected_files = {
        "gateway.yaml",
        "ui.yaml",
        "orchestrator.yaml",
        "scorer.yaml",
        "critic.yaml",
        "agentops.yaml",
        "eval-job.yaml",
    }
    actual_files = {p.name for p in K8S_APPS_DIR.glob("*.yaml")}
    assert expected_files.issubset(actual_files)

    deployments_checked = 0
    hpa_found = False
    job_found = False

    for fname in sorted(expected_files):
        docs = [
            doc
            for doc in yaml.safe_load_all((K8S_APPS_DIR / fname).read_text(encoding="utf-8"))
            if doc is not None
        ]
        assert len(docs) >= 1
        for doc in docs:
            assert doc["metadata"]["namespace"] == "idea-validator"
            kind = doc["kind"]
            if kind == "Deployment":
                deployments_checked += 1
                strategy = doc["spec"]["strategy"]
                assert strategy["type"] == "RollingUpdate"
                assert strategy["rollingUpdate"]["maxUnavailable"] == 0
                container = doc["spec"]["template"]["spec"]["containers"][0]
                assert "livenessProbe" in container
                assert "readinessProbe" in container
                assert "requests" in container["resources"]
                assert "limits" in container["resources"]
                assert "envFrom" in container
            elif kind == "HorizontalPodAutoscaler":
                hpa_found = True
                assert doc["spec"]["minReplicas"] == 1
                assert doc["spec"]["maxReplicas"] == 4
            elif kind == "Job":
                job_found = True
                container = doc["spec"]["template"]["spec"]["containers"][0]
                assert "jobs.evaluation.eval_harness" in container["command"]

    assert deployments_checked == 6
    assert hpa_found is True
    assert job_found is True
