<!-- CS4032 Merge Conflict Demo: Incoming PR Update (Discard) -->
# Idea Generator with Go/No-Go

Phase 0 workspace scaffold for a 14-module Python/FastAPI + React multi-agent system that generates, researches, validates, scores, and issues Go/No-Go verdicts on project ideas.

m10 release link : https://github.com/Hanzalajv/idea-validator/releases/tag/v1.0.0-m10t-adapter

## Local Setup

1. **Copy environment variables** (and fill in your API keys/tokens):

   ```bash
   cp .env.example .env
   ```

2. **Create a Python virtual environment and install dev dependencies**:

   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   # source .venv/bin/activate

   pip install -r requirements-dev.txt
   ```

3. **Start backing infrastructure** (PostgreSQL, Redis, Qdrant):

   ```bash
   docker compose config
   docker compose up -d
   ```

4. **Stop infrastructure** when finished:

   ```bash
   docker compose down
   ```

## Repository Structure

- `libs/schemas/` — Shared Pydantic schemas and contracts
- `services/` — 13 microservice modules (`gateway`, `ui`, `orchestrator`, `scouts`, `tools`, `kb`, `analyst`, `ideation`, `validators`, `scorer`, `verdict`, `critic`, `agentops`)
- `jobs/` — Offline and batch jobs (`ingestion`, `finetune`, `evaluation`)
- `config/` — Default thresholds and goal-specific scoring weights (`verdict_defaults.yaml`)
- `rubrics/` — Evaluation rubrics
- `eval/` — Retrieval and verdict evaluation datasets and results
- `mocks/` — Mock fixtures for testing
- `k8s/` — Kubernetes manifests
- `docs/` — Architecture decision records (`decisions/`) and screenshots
- `.github/workflows/` — CI/CD workflows
