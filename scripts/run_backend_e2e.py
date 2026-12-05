"""Live backend E2E verification across all 8 microservices against the real Gemini API."""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
OUT_PATH = REPO_ROOT / "eval" / "results" / "live_backend_e2e.json"

SERVICES: tuple[tuple[int, str, str], ...] = (
    (8000, "gateway", "services.gateway.src.main:app"),
    (8001, "orchestrator", "services.orchestrator.src.main:app"),
    (8002, "tools", "services.tools.src.main:app"),
    (8003, "kb", "services.kb.src.main:app"),
    (8004, "analyst", "services.analyst.src.main:app"),
    (8005, "verdict", "services.verdict.src.main:app"),
    (8007, "critic", "services.critic.src.main:app"),
    (8008, "agentops", "services.agentops.src.main:app"),
)

_PLACEHOLDER_KEYS = {"", "your-llm-api-key", "changeme", "replace-me"}
_PLACEHOLDER_MODELS = {"", "your-llm-model"}


def _require_real_llm_config() -> tuple[str, str, str]:
    """Ensure .env / environment provides a real LLM API key, base URL, and model."""
    load_dotenv(REPO_ROOT / ".env", override=False)
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()

    if api_key.lower() in _PLACEHOLDER_KEYS or api_key.startswith("your-"):
        raise RuntimeError(
            "LLM_API_KEY is missing or still a placeholder in .env. "
            "Configure your real Gemini API key in .env before running live E2E."
        )
    if not base_url:
        raise RuntimeError("LLM_BASE_URL must be configured in .env.")
    if model.lower() in _PLACEHOLDER_MODELS or model.startswith("your-"):
        raise RuntimeError(
            "LLM_MODEL is missing or still a placeholder in .env "
            "(e.g. gemini-3.5-flash-lite)."
        )
    return base_url, api_key, model


def _wait_ready(client: httpx.Client, port: int, name: str) -> dict[str, Any]:
    last_err = ""
    for _ in range(45):
        try:
            h = client.get(f"http://127.0.0.1:{port}/health", timeout=2.0)
            r = client.get(f"http://127.0.0.1:{port}/ready", timeout=2.0)
            if h.status_code == 200 and r.status_code == 200:
                return {
                    "port": port,
                    "service": name,
                    "health_status": h.status_code,
                    "ready_status": r.status_code,
                    "ready_body": r.json(),
                }
            last_err = f"health={h.status_code} ready={r.status_code}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"Service {name} (port {port}) failed readiness: {last_err}")


def main() -> int:
    llm_base_url, llm_api_key, llm_model = _require_real_llm_config()

    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(REPO_ROOT),
            "SCORER_URL": "",
            "USE_LOCAL_SCORER": "false",
            "TOOLS_URL": "http://127.0.0.1:8002",
            "KB_URL": "http://127.0.0.1:8003",
            "ANALYST_URL": "http://127.0.0.1:8004",
            "VERDICT_URL": "http://127.0.0.1:8005",
            "CRITIC_URL": "http://127.0.0.1:8007",
            "AGENTOPS_URL": "http://127.0.0.1:8008",
            "LLM_API_KEY": llm_api_key,
            "LLM_BASE_URL": llm_base_url,
            "LLM_MODEL": llm_model,
            "RUBRICS_DIR": str(REPO_ROOT / "rubrics"),
            "TRACES_DIR": str(REPO_ROOT / "traces"),
            "ORCHESTRATOR_TIMEOUT_SECONDS": "60.0",
        }
    )

    log_dir = REPO_ROOT / "traces" / "e2e_service_logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    procs: list[subprocess.Popen[bytes]] = []
    log_handles: list[Any] = []
    report: dict[str, Any] = {
        "llm_mode": "real_gemini_api",
        "llm_base_url": llm_base_url,
        "llm_model": llm_model,
        "mocks_disabled": True,
    }

    try:
        for port, name, module_path in SERVICES:
            fh = (log_dir / f"{port}_{name}.log").open("wb")
            log_handles.append(fh)
            procs.append(
                subprocess.Popen(
                    [
                        str(VENV_PYTHON),
                        "-m",
                        "uvicorn",
                        module_path,
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                    ],
                    cwd=str(REPO_ROOT),
                    env=env,
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                )
            )

        with httpx.Client(timeout=180.0) as client:
            report["health_ready"] = [
                _wait_ready(client, port, name) for port, name, _ in SERVICES
            ]
            print("All 8 services healthy and ready.", flush=True)

            # TC-1: Auth & Profile round-trip via Gateway (8000)
            email = f"student_{uuid.uuid4().hex[:8]}@example.edu"
            password = "e2e-test-password-123"
            reg_resp = client.post(
                "http://127.0.0.1:8000/auth/register",
                json={"email": email, "password": password},
            )
            reg_resp.raise_for_status()
            login_resp = client.post(
                "http://127.0.0.1:8000/auth/login",
                json={"email": email, "password": password},
            )
            login_resp.raise_for_status()
            auth_data = login_resp.json()
            headers = {"Authorization": f"Bearer {auth_data['access_token']}"}
            put_prof_resp = client.put(
                "http://127.0.0.1:8000/profile",
                headers=headers,
                json={
                    "skills": ["python", "react", "postgres"],
                    "weeks_available": 8,
                    "hours_per_week": 12,
                    "team_size": 1,
                    "compute": "laptop",
                    "goal": "startup",
                    "interests": ["devtools", "ci"],
                },
            )
            put_prof_resp.raise_for_status()
            get_prof_resp = client.get(
                "http://127.0.0.1:8000/profile",
                headers=headers,
            )
            get_prof_resp.raise_for_status()
            profile = get_prof_resp.json()
            assert profile["skills"] == ["python", "react", "postgres"]
            assert profile["hours_per_week"] == 12
            assert profile["goal"] == "startup"
            report["TC-1_auth_profile"] = {
                "passed": True,
                "user_id": auth_data["user_id"],
                "budget_cap_usd": 50.0,
                "profile": profile,
            }
            print("TC-1 passed.", flush=True)

            # TC-2: Validate — Clear GO (real Gemini scoring)
            tc2_run_id = f"run_tc2_{uuid.uuid4().hex[:8]}"
            tc2_resp = client.post(
                "http://127.0.0.1:8001/validate",
                json={
                    "idea_id": "tc2_pytest_clusterer",
                    "idea_text": (
                        "Pytest Flaky Test Root-Cause Clusterer: CLI + GitHub Action "
                        "that groups intermittent CI test failures by stack trace and "
                        "recent git diff for small dev teams."
                    ),
                    "version": 1,
                    "profile": profile,
                    "budget_cap_usd": 50.0,
                    "run_id": tc2_run_id,
                    "background": False,
                },
            )
            tc2_resp.raise_for_status()
            tc2_body = tc2_resp.json()
            tc2_verdict = tc2_body["verdict"]
            assert tc2_body["status"] == "completed"
            assert tc2_verdict["verdict"] == "GO", tc2_verdict
            assert tc2_verdict["gates"]["evidence"] == "pass", tc2_verdict
            report["TC-2_validate_go"] = {
                "passed": True,
                "run_id": tc2_run_id,
                "verdict": tc2_verdict["verdict"],
                "stability": tc2_verdict["stability"],
                "score": tc2_verdict["score"],
                "confidence": tc2_verdict["confidence"],
                "gates": tc2_verdict["gates"],
                "evidence_count": len(tc2_body.get("evidence", [])),
                "dimension_scores": [
                    {
                        "dimension": s["dimension"],
                        "score": s["score"],
                        "model": s["model"],
                        "evidence_ids": s["evidence_ids"],
                    }
                    for s in tc2_verdict["scores"]
                ],
            }
            print(
                f"TC-2 passed: {tc2_verdict['verdict']} ({tc2_verdict['score']}).",
                flush=True,
            )

            # TC-3: Validate — NO-GO / PIVOT
            tc3_profile = {
                **profile,
                "weeks_available": 4,
                "hours_per_week": 12,
                "team_size": 1,
            }
            tc3_run_id = f"run_tc3_{uuid.uuid4().hex[:8]}"
            tc3_idea_text = (
                "Global Enterprise SAP ERP Competitor: Full multi-currency supply-chain "
                "ERP with custom hardware barcode scanners built by one student in 4 weeks."
            )
            tc3_resp = client.post(
                "http://127.0.0.1:8001/validate",
                json={
                    "idea_id": "tc3_sap_erp",
                    "idea_text": tc3_idea_text,
                    "version": 1,
                    "profile": tc3_profile,
                    "budget_cap_usd": 50.0,
                    "run_id": tc3_run_id,
                    "background": False,
                },
            )
            tc3_resp.raise_for_status()
            tc3_body = tc3_resp.json()
            tc3_verdict = tc3_body["verdict"]
            assert tc3_body["status"] == "completed"
            assert tc3_verdict["verdict"] in {"NO-GO", "PIVOT", "INSUFFICIENT_EVIDENCE"}
            report["TC-3_validate_nogo_pivot"] = {
                "passed": True,
                "run_id": tc3_run_id,
                "verdict": tc3_verdict["verdict"],
                "stability": tc3_verdict["stability"],
                "score": tc3_verdict["score"],
                "gates": tc3_verdict["gates"],
                "dimension_scores": [
                    {"dimension": s["dimension"], "score": s["score"]}
                    for s in tc3_verdict["scores"]
                ],
            }
            print(
                f"TC-3 completed: {tc3_verdict['verdict']} ({tc3_verdict['score']}).",
                flush=True,
            )

            # TC-4: Validate — INSUFFICIENT_EVIDENCE
            tc4_run_id = f"run_tc4_{uuid.uuid4().hex[:8]}"
            tc4_resp = client.post(
                "http://127.0.0.1:8001/validate",
                json={
                    "idea_id": "tc4_origami",
                    "idea_text": (
                        "Underwater Quantum Origami Marketplace: Peer-to-peer trading "
                        "platform for deep-sea folded paper sculptures."
                    ),
                    "version": 1,
                    "profile": profile,
                    "budget_cap_usd": 50.0,
                    "run_id": tc4_run_id,
                    "background": False,
                },
            )
            tc4_resp.raise_for_status()
            tc4_body = tc4_resp.json()
            tc4_verdict = tc4_body["verdict"]
            assert tc4_verdict["verdict"] == "INSUFFICIENT_EVIDENCE", tc4_verdict
            report["TC-4_validate_insufficient"] = {
                "passed": True,
                "run_id": tc4_run_id,
                "verdict": tc4_verdict["verdict"],
                "score": tc4_verdict["score"],
                "gates": tc4_verdict["gates"],
            }
            print(f"TC-4 passed: {tc4_verdict['verdict']}.", flush=True)

            # TC-5: What-If v2 & Version Comparison Deltas on TC-3
            tc5_profile = {**tc3_profile, "hours_per_week": 25}
            tc5_run_id = f"run_tc5_{uuid.uuid4().hex[:8]}"
            tc5_resp = client.post(
                "http://127.0.0.1:8001/ideas/tc3_sap_erp/whatif",
                json={
                    "idea_text": tc3_idea_text,
                    "prior_version": 1,
                    "prior_scores": tc3_verdict["scores"],
                    "prior_verdict": tc3_verdict,
                    "profile": tc5_profile,
                    "evidence": tc3_body.get("evidence", []),
                    "change": (
                        "Increase hours_per_week to 25 and narrow scope to "
                        "software-only CSV inventory sync MVP."
                    ),
                    "target_dimensions": ["feasibility"],
                    "budget_cap_usd": 50.0,
                    "run_id": tc5_run_id,
                },
            )
            tc5_resp.raise_for_status()
            tc5_body = tc5_resp.json()
            assert tc5_body["version"] == 2
            report["TC-5_whatif_v2"] = {
                "passed": True,
                "run_id": tc5_run_id,
                "version": tc5_body["version"],
                "rerun_dimensions": tc5_body["rerun_dimensions"],
                "prior_verdict": tc3_verdict["verdict"],
                "prior_score": tc3_verdict["score"],
                "new_verdict": tc5_body["verdict"]["verdict"],
                "new_score": tc5_body["verdict"]["score"],
                "score_diff": tc5_body["score_diff"],
                "verdict_changed": tc5_body["verdict_changed"],
                "new_gates": tc5_body["verdict"]["gates"],
            }
            print(
                f"TC-5 passed: {tc3_verdict['verdict']} ({tc3_verdict['score']}) -> "
                f"{tc5_body['verdict']['verdict']} ({tc5_body['verdict']['score']}), "
                f"diff={tc5_body['score_diff']}.",
                flush=True,
            )

            # TC-6: Discover + AgentOps Trace & Metrics
            tc6_run_id = f"run_tc6_{uuid.uuid4().hex[:8]}"
            disc_resp = client.post(
                "http://127.0.0.1:8001/discover",
                json={
                    "profile": profile,
                    "query": "flaky ci test failures",
                    "max_ideas": 2,
                    "budget_cap_usd": 50.0,
                    "run_id": tc6_run_id,
                    "background": False,
                },
            )
            disc_resp.raise_for_status()
            disc_body = disc_resp.json()

            niches_resp = client.get("http://127.0.0.1:8004/niches?limit=3")
            niches_resp.raise_for_status()
            niches_count = len(niches_resp.json().get("niches", []))

            metrics_resp = client.get("http://127.0.0.1:8008/metrics")
            metrics_resp.raise_for_status()
            trace_resp = client.get(f"http://127.0.0.1:8008/runs/{tc2_run_id}/trace")
            trace_resp.raise_for_status()
            trace_steps = trace_resp.json()
            assert len(trace_steps) >= 7
            report["TC-6_discover_agentops"] = {
                "passed": True,
                "discover_run_id": tc6_run_id,
                "live_niches_returned": niches_count,
                "debate": {
                    "rounds_executed": disc_body["debate"]["rounds_executed"],
                    "surviving_ids": [
                        item["idea_id"]
                        for item in disc_body["debate"]["surviving_ideas"]
                    ],
                    "dropped_ids": [
                        item["idea_id"] for item in disc_body["debate"]["dropped_ideas"]
                    ],
                },
                "ranked_ideas": [
                    {
                        "idea_id": r["idea"]["idea_id"],
                        "title": r["idea"]["title"],
                        "verdict": r["verdict"]["verdict"] if r.get("verdict") else None,
                        "score": r["verdict"]["score"] if r.get("verdict") else None,
                    }
                    for r in disc_body.get("ranked_ideas", [])
                ],
                "agentops_metrics": metrics_resp.json(),
                "tc2_trace_run_id": tc2_run_id,
                "tc2_trace_steps_count": len(trace_steps),
                "tc2_trace_agents": [step["agent"] for step in trace_steps],
            }
            print("TC-6 passed.", flush=True)

        OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Saved live Gemini E2E report to {OUT_PATH}", flush=True)
        return 0
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        for fh in log_handles:
            fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
