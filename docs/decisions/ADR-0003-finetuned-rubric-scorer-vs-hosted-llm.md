# ADR-0003: Fine-Tuned Rubric Scorer with Hosted LLM Fallback

- **Status:** Accepted
- **Date:** 2026-12-06
- **Scope:** M10 Scoring Model Server and M10t QLoRA Fine-Tuning

## Context

Each candidate idea evaluation scores six rubric dimensions (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`) against retrieved multi-platform evidence. Calling a hosted LLM API for every dimension call adds per-verdict API cost and external rate-limit latency, whereas an un-tuned small open-weight model fails to emit strict schema-compliant `DimensionScore` JSON. The scoring service (`services/scorer`) must deliver structured, evidence-grounded scores at low marginal cost while remaining resilient on CPU-only deployments (Docker Compose, Kubernetes, CI) where GPU adapter weights are absent, and must recover automatically if local generation hallucinates an `evidence_id` or emits invalid JSON.

## Decision

- Use a 4-bit QLoRA fine-tuned `Qwen/Qwen2.5-1.5B-Instruct` adapter (`models/scorer-qwen2.5-1.5b-lora/adapter`, rank `r=16`, `lora_alpha=32`) as the trainable M10t local scoring model, configured via `SCORER_BACKEND=local_lora|local_llama|hosted` (defaulting gracefully to `hosted` when `SCORER_BACKEND` is unset and local weights or `torch`/`transformers`/`peft` are unavailable).
- Keep the 73.9 MB `.safetensors` adapter weights out of Git and container images (`.gitignore`, `.dockerignore`, and `services/scorer/Dockerfile` with `SCORER_BACKEND="hosted"`), allowing optional runtime volume mounts without bloating CI/CD image builds.
- Enforce a strict reliability loop in `services/scorer/src/scoring_service.py`:
  1. Strip markdown fences and trailing commas before parsing `DimensionScore` JSON and reject any cited `evidence_id` not present in the request input (`valid_evidence_ids`).
  2. On parse, Pydantic validation, or hallucinated `evidence_id` failure, retry once with a `REPAIR HINT` listing valid input `evidence_ids`.
  3. If the retry still fails—or if the local backend raises `BackendError` (missing weights, unavailable runtime, or timeout)—fall back to `HostedFallbackClient` (configured `gemini-3.5-flash-lite` over the OpenAI-compatible API), log a warning, and emit an AgentOps `TraceRecord` with `tool="hosted_fallback"`.

Empirical 3-way evaluation on the 60 held-out examples (`eval/results/test_60.jsonl` recorded in `eval/results/finetune_comparison.csv`) shows why combining the fine-tuned adapter with hosted fallback is effective:

- **Base `Qwen2.5-1.5B-Instruct`:** `mae=5.0`, `within_1_pct=0.0%`, `valid_json_pct=0.0%`, `real_evidence_id_pct=0.0%`, `avg_latency_ms=8376.31`, `cost_per_score_usd=$0.00`.
- **Fine-tuned LoRA adapter (`ft_preds.jsonl`):** `mae=0.0`, `within_1_pct=100.0%`, `valid_json_pct=100.0%`, `real_evidence_id_pct=98.33%` (`59/60`), `avg_latency_ms=22427.29`, `cost_per_score_usd=$0.00`.
- **Hosted Gemini (`gemini-3.5-flash-lite`):** `mae=0.1108`, `within_1_pct=96.67%`, `valid_json_pct=100.0%`, `real_evidence_id_pct=100.0%`, `avg_latency_ms=2956.89`, `cost_per_score_usd=$0.00015235`.

As analyzed in `docs/finetune_failure_case.md`, the single `real_evidence_id_pct` miss (`seed_idea_052`, `learning`) dropped `"30"` inside a random 16-hex suffix (`ev_ingest_ebcdfdaf1ab0309b` -> `ev_ingest_ebcdfdaf1ab09b`), demonstrating why runtime ID verification plus hosted fallback remains necessary even at 100% JSON schema validity.

## Alternatives considered

- **Hosted LLM only:** rejected as the sole architecture because it eliminates the `$0.00` marginal-cost local inference path and forfeits strict offline rubric calibration (`0.0 MAE` vs. `0.1108 MAE`).
- **Base small model with prompt engineering only:** rejected because zero-shot `Qwen2.5-1.5B-Instruct` scored `0.0%` `valid_json_pct` on `DimensionScore` without fine-tuning.
- **Baking `.safetensors` weights into Docker / Git:** rejected to avoid 73+ MB repository bloat and heavyweight GPU dependencies in CPU-only runtime images.

## Consequences

- `services/scorer` operates seamlessly in both GPU-enabled local-LoRA deployments (`SCORER_BACKEND=local_lora`) and CPU-only Docker Compose / Kubernetes environments (`SCORER_BACKEND=hosted`).
- Hallucinated evidence IDs or malformed completions from any local scorer trigger deterministic repair and hosted fallback with full AgentOps trace visibility.
- `LocalLoraClient` achieves higher rubric score accuracy at zero token cost when GPU hardware is attached, at the trade-off of higher per-call inference latency than the hosted Flash Lite endpoint (`22.4 s` vs. `2.96 s`).

## Implementation references

- `services/scorer/src/config.py`
- `services/scorer/src/backends.py`
- `services/scorer/src/scoring_service.py`
- `services/scorer/src/main.py`
- `services/scorer/Dockerfile`
- `jobs/finetune/train_lora.py`
- `jobs/finetune/run_hosted_eval.py`
- `jobs/finetune/benchmark.py`
- `eval/results/finetune_comparison.csv`
- `docs/finetune_failure_case.md`
