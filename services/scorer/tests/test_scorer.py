"""Unit tests for Module M10 (Scoring Model Server)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from libs.schemas import DimensionScore, TraceRecord
from services.scorer.src.backends import (
    BackendError,
    LLMChatCompletion,
    ScorerBackends,
)
from services.scorer.src.config import Settings
from services.scorer.src.main import create_app

REPO_RUBRICS_DIR = Path(__file__).resolve().parents[3] / "rubrics"


class ScriptedBackend:
    """Mock ScoringBackendClient returning scripted completions or raising errors."""

    def __init__(
        self,
        responses: list[LLMChatCompletion | Exception],
        *,
        healthy: bool = True,
    ) -> None:
        self._responses = list(responses)
        self._healthy = healthy
        self.calls: list[dict[str, str]] = []

    async def is_healthy(self) -> bool:
        return self._healthy

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMChatCompletion:
        self.calls.append({"system_prompt": system_prompt, "user_prompt": user_prompt})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class RecordingTracer:
    """In-memory TraceReporter double."""

    def __init__(self) -> None:
        self.records: list[TraceRecord] = []

    async def emit(self, record: TraceRecord) -> bool:
        self.records.append(record)
        return True


def _sample_score_payload() -> dict[str, Any]:
    return {
        "idea": "GitHub Actions flaky CI root-cause analyzer in Python/FastAPI.",
        "dimension": "demand_pain",
        "profile": {
            "user_id": "user_1",
            "skills": ["python", "fastapi"],
            "weeks_available": 8,
            "hours_per_week": 15,
            "team_size": 2,
            "compute": "laptop",
            "goal": "portfolio",
            "interests": ["devtools"],
        },
        "features": {
            "n_sources": 4,
            "n_platforms": 2,
            "complaint_count": 6,
            "trend_growth": 0.4,
        },
        "evidence": [
            {
                "evidence_id": "ev_hn_001",
                "card_id": "card_hn_1",
                "quote": "Teams lose 4+ hours weekly manually triaging flaky CI builds.",
                "source": "hackernews",
                "url": "https://news.ycombinator.com/item?id=101",
                "retrieved_at": "2026-12-04T00:00:00Z",
            }
        ],
    }


def _valid_completion(model: str, *, ev_id: str = "ev_hn_001") -> LLMChatCompletion:
    return LLMChatCompletion(
        content=json.dumps(
            {
                "dimension": "demand_pain",
                "score": 4.0,
                "confidence": 0.85,
                "evidence_ids": [ev_id],
                "features": {"n_sources": 4},
                "reason": "Strong developer complaint density.",
                "rubric_version": "demand_pain@v1",
                "model": model,
            }
        ),
        tokens_in=150,
        tokens_out=45,
        cost_usd=0.0 if "local" in model else 0.0002,
        model=model,
    )


def _make_client(
    local: ScriptedBackend,
    fallback: ScriptedBackend,
    tracer: RecordingTracer,
) -> TestClient:
    settings = Settings(
        llama_server_url="http://llama.mock",
        local_model_name="qwen2.5-1.5b-scorer",
        llm_base_url="https://hosted.mock/v1",
        llm_api_key="test-key",
        llm_model="hosted-fallback",
        agentops_url="http://agentops.mock",
        kb_url="",
        rubrics_dir=REPO_RUBRICS_DIR,
        timeout_seconds=10.0,
    )
    app = create_app(
        settings,
        backends=ScorerBackends(local=local, fallback=fallback, tracer=tracer),
    )
    return TestClient(app)


def test_score_happy_path_from_local_client() -> None:
    local = ScriptedBackend([_valid_completion("qwen2.5-1.5b-scorer-local")])
    fallback = ScriptedBackend([])
    tracer = RecordingTracer()
    client = _make_client(local, fallback, tracer)

    assert client.get("/health").status_code == 200
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["local_ready"] is True

    resp = client.post("/score", json=_sample_score_payload())
    assert resp.status_code == 200
    body = resp.json()
    score = DimensionScore.model_validate(body["score"])
    assert score.score == 4.0
    assert body["used_fallback"] is False
    assert body["retries"] == 0
    assert len(local.calls) == 1
    assert len(fallback.calls) == 0
    assert len(tracer.records) == 1
    assert json.loads(tracer.records[0].output)["fallback"] is False


def test_invalid_json_from_local_triggers_one_retry_without_fallback() -> None:
    local = ScriptedBackend(
        [
            LLMChatCompletion(content="not-json{{{", model="qwen2.5-1.5b-scorer-local"),
            _valid_completion("qwen2.5-1.5b-scorer-local"),
        ]
    )
    fallback = ScriptedBackend([])
    tracer = RecordingTracer()
    client = _make_client(local, fallback, tracer)

    resp = client.post("/score", json=_sample_score_payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["used_fallback"] is False
    assert body["retries"] == 1
    assert len(local.calls) == 2
    assert len(fallback.calls) == 0
    assert "REPAIR HINT" in local.calls[1]["user_prompt"]


def test_local_failure_twice_or_timeout_falls_back_to_hosted_and_logs_trace() -> None:
    # Case A: local fails twice with invalid JSON / fabricated evidence_id
    local_bad = ScriptedBackend(
        [
            _valid_completion("qwen2.5-1.5b-scorer-local", ev_id="ev_fabricated"),
            LLMChatCompletion(content="{bad-json", model="qwen2.5-1.5b-scorer-local"),
        ]
    )
    fallback_ok = ScriptedBackend([_valid_completion("hosted-fallback-model")])
    tracer_a = RecordingTracer()
    client_a = _make_client(local_bad, fallback_ok, tracer_a)

    resp_a = client_a.post("/score", json=_sample_score_payload())
    assert resp_a.status_code == 200
    body_a = resp_a.json()
    assert body_a["used_fallback"] is True
    assert body_a["retries"] == 1
    assert body_a["model"] == "hosted-fallback-model"
    assert len(local_bad.calls) == 2
    assert len(fallback_ok.calls) == 1
    assert json.loads(tracer_a.records[0].output)["fallback"] is True

    # Case B: local times out / BackendError -> immediate hosted fallback
    local_timeout = ScriptedBackend([BackendError("Local llama server timed out")])
    fallback_ok_b = ScriptedBackend([_valid_completion("hosted-fallback-model")])
    tracer_b = RecordingTracer()
    client_b = _make_client(local_timeout, fallback_ok_b, tracer_b)

    resp_b = client_b.post("/score", json=_sample_score_payload())
    assert resp_b.status_code == 200
    assert resp_b.json()["used_fallback"] is True
    assert json.loads(tracer_b.records[0].output)["fallback"] is True
    assert tracer_b.records[0].error == "Local llama server timed out"
    _: Any = pytest


def test_hosted_first_skips_local_when_use_local_scorer_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When USE_LOCAL_SCORER=false, hosted backend is called directly with zero local calls."""
    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    monkeypatch.setenv("LLM_API_KEY", "test-gemini-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setenv("USE_LOCAL_SCORER", "false")
    monkeypatch.setenv("LOCAL_SCORER_URL", "http://dead-local-ollama:11434")

    cfg = Settings.from_env()
    assert cfg.use_local_scorer is False

    # Backends: local would raise BackendError if touched, proving zero local delay/calls.
    local_dead = ScriptedBackend([BackendError("Should not be called")], healthy=False)
    fenced_response = LLMChatCompletion(
        content=f"```json\n{_valid_completion('gemini-3.5-flash-lite').content}\n```",
        tokens_in=110,
        tokens_out=40,
        cost_usd=0.00004,
        model="gemini-3.5-flash-lite",
    )
    hosted = ScriptedBackend([fenced_response], healthy=True)
    tracer = RecordingTracer()

    app = create_app(
        cfg,
        backends=ScorerBackends(local=local_dead, fallback=hosted, tracer=tracer),
    )
    client = TestClient(app)

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["use_local_scorer"] is False
    assert ready.json()["fallback_ready"] is True

    resp = client.post("/score", json=_sample_score_payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == "gemini-3.5-flash-lite"
    assert body["used_fallback"] is False
    assert len(local_dead.calls) == 0
    assert len(hosted.calls) == 1
    assert len(tracer.records) == 1
    assert tracer.records[0].tool == "hosted_llm"

    from services.scorer.src.backends import HostedFallbackClient

    hc = HostedFallbackClient(
        base_url=cfg.llm_base_url,
        api_key=cfg.llm_api_key,
        model_name=cfg.llm_model,
    )
    assert hc._base_url == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_scorer_backend_env_routing_and_graceful_default(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from services.scorer.src.backends import HostedFallbackClient, LocalLoraClient

    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    monkeypatch.setenv("LLM_API_KEY", "test-gemini-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.delenv("LOCAL_SCORER_URL", raising=False)
    monkeypatch.delenv("LLAMA_SERVER_URL", raising=False)
    monkeypatch.delenv("USE_LOCAL_SCORER", raising=False)

    # Unset SCORER_BACKEND with missing weights -> defaults gracefully to hosted
    monkeypatch.delenv("SCORER_BACKEND", raising=False)
    monkeypatch.setenv("LORA_ADAPTER_DIR", str(tmp_path / "missing_adapter"))
    default_cfg = Settings.from_env()
    assert default_cfg.scorer_backend == "hosted"
    assert default_cfg.use_local_scorer is False

    # Explicit SCORER_BACKEND=local_lora selects LocalLoraClient and falls back cleanly
    monkeypatch.setenv("SCORER_BACKEND", "local_lora")
    lora_cfg = Settings.from_env()
    assert lora_cfg.scorer_backend == "local_lora"
    assert lora_cfg.use_local_scorer is True
    backends = ScorerBackends.from_settings(lora_cfg)
    assert isinstance(backends.local, LocalLoraClient)
    assert isinstance(backends.fallback, HostedFallbackClient)


def test_local_lora_schema_error_retries_once_and_missing_weights_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from services.scorer.src.backends import LocalLoraClient

    # 1) Schema error (score out of [0, 5]) from local LoRA triggers 1 retry and succeeds
    bad_schema = LLMChatCompletion(
        content=json.dumps(
            {
                "dimension": "demand_pain",
                "score": 9.5,
                "confidence": 0.9,
                "evidence_ids": ["ev_hn_001"],
                "features": {"n_sources": 4},
                "reason": "Score exceeded 5.0.",
                "rubric_version": "demand_pain@v1",
                "model": "scorer-qwen2.5-1.5b-lora",
            }
        ),
        model="scorer-qwen2.5-1.5b-lora",
    )
    local_lora = ScriptedBackend([bad_schema, _valid_completion("scorer-qwen2.5-1.5b-lora")])
    hosted_unused = ScriptedBackend([])
    tracer = RecordingTracer()
    lora_settings = Settings(
        llama_server_url="",
        local_model_name="scorer-qwen2.5-1.5b-lora",
        llm_base_url="https://hosted.mock/v1",
        llm_api_key="test-key",
        llm_model="gemini-3.5-flash-lite",
        agentops_url="http://agentops.mock",
        kb_url="",
        rubrics_dir=REPO_RUBRICS_DIR,
        timeout_seconds=10.0,
        use_local_scorer=True,
        scorer_backend="local_lora",
        lora_adapter_dir=tmp_path / "missing_adapter",
    )
    app = create_app(
        lora_settings,
        backends=ScorerBackends(local=local_lora, fallback=hosted_unused, tracer=tracer),
    )
    client = TestClient(app)

    resp = client.post("/score", json=_sample_score_payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["used_fallback"] is False
    assert body["retries"] == 1
    assert len(local_lora.calls) == 2
    assert len(hosted_unused.calls) == 0
    assert tracer.records[0].tool == "local_lora"

    # 2) Missing LoRA adapter weights raise BackendError -> /ready stays healthy
    #    via fallback and POST /score falls back to hosted Gemini + logs warning
    _ = monkeypatch
    real_missing_lora = LocalLoraClient(adapter_dir=tmp_path / "does_not_exist")
    hosted_ok = ScriptedBackend([_valid_completion("gemini-3.5-flash-lite")], healthy=True)
    tracer_fb = RecordingTracer()
    app_fb = create_app(
        lora_settings,
        backends=ScorerBackends(local=real_missing_lora, fallback=hosted_ok, tracer=tracer_fb),
    )
    client_fb = TestClient(app_fb)

    ready_resp = client_fb.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["scorer_backend"] == "local_lora"
    assert ready_resp.json()["local_ready"] is False
    assert ready_resp.json()["fallback_ready"] is True

    with caplog.at_level("WARNING"):
        score_resp = client_fb.post("/score", json=_sample_score_payload())
    assert score_resp.status_code == 200
    fb_body = score_resp.json()
    assert fb_body["used_fallback"] is True
    assert fb_body["model"] == "gemini-3.5-flash-lite"
    assert len(hosted_ok.calls) == 1
    assert tracer_fb.records[0].tool == "hosted_fallback"
    assert "not found" in (tracer_fb.records[0].error or "")
    assert "falling back to hosted model" in caplog.text
