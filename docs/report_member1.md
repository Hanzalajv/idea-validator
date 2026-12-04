# Member 1 — Final Report and Verification

**Verification date:** 2026-12-04  
**Documentation branch:** `docs/member1-decisions-and-report`  
**Verified base:** `main` at `90cc7d3`  
**Data note:** Live Postgres and Qdrant were used for KB/Analyst checks, but the
1,500-card dataset was generated in deterministic fixture mode. It is not a
collection of 1,500 independent live platform posts.

## 1. Executive overview and ownership

Member 1's verified implementation covers M4, M5, M6, M6i, M7, M11, and M14.
The feature commits below are reachable from `main`; the verification branch
was created directly from `main`.

| Module | Responsibility | Main paths | Port / execution | Feature commit | Merge evidence |
|---|---|---|---|---|---|
| M4 Tools | Bounded safe URL fetch, SSRF checks, HTML sanitization | `services/tools/src/` | 8002 | `9b356dc` (combined M4/M5 commit) | Reachable from main; included in the stacked history brought in by PR #8 |
| M5 Scouts | Reddit, Hacker News, and GitHub normalization; fixture runner | `services/scouts/src/` | Library/job module | `9b356dc` | Reachable from main; no separate M4/M5 merge commit appears in the filtered log |
| M6 Knowledge Base | Qdrant retrieval constrained by Postgres metadata | `services/kb/src/` | 8003 | `20d397a` | PR #8 merge `8593aae` |
| M6i Ingestion | Deterministic fixture/live collection and Postgres/Qdrant upserts | `jobs/ingestion/` | CLI/job | `20d397a` | PR #8 merge `8593aae` |
| M7 Analyst | Topic clustering, gaps, trend/freshness analytics | `services/analyst/src/` | 8004 | `fb90837` | PR #9 merge `cd6477e` |
| M11 Verdict Engine | Goal-weighted scoring, gates, stability, what-if | `services/verdict/src/` | 8005 | `8b4838b` | PR #6 merge `9e48135` |
| M14 DevOps | Member 1 Dockerfiles, Kubernetes resources, CI/CD | `services/{verdict,tools,kb,analyst}/Dockerfile`, `k8s/`, `.github/workflows/`, `Jenkinsfile` | Deployment infrastructure | `369934d` | PR #10 merge `90cc7d3` |

### Verified main history

The initial `git status --short --branch` on the documentation branch was clean:

```text
## docs/member1-decisions-and-report
```

`git log --oneline --grep='feat(m'` returned (relevant entries):

```text
90cc7d3 Merge pull request #10 from Hanzalajv/feat/m14-devops-and-k8s
369934d feat(m14): add multi-stage dockerfiles, kubernetes manifests, kustomize, and ci/cd pipelines
cd6477e Merge pull request #9 from Hanzalajv/feat/m7-niche-analyst
fb90837 feat(m7): add niche analyst clustering, gap extraction, and trend ranking service
9e48135 Merge pull request #6 from Hanzalajv/feat/m11-verdict-engine
8593aae Merge pull request #8 from Hanzalajv/feat/m6-kb-and-ingestion
20d397a feat(m6,m6i): add hybrid knowledge base service and 1500-card ingestion job
9b356dc feat(m4,m5): add ssrf-safe url fetcher/sanitizer and multi-platform scouts
8b4838b feat(m11): add deterministic verdict engine, hard gates, stability check, and what-if calculator
```

The five feature commit ancestry checks all returned success:

```text
8b4838b reachable from main
9b356dc reachable from main
20d397a reachable from main
fb90837 reachable from main
369934d reachable from main
```

The M4/M5 commit is present on `main`, but the filtered history has no
standalone M4/M5 merge commit; the report does not imply a separate PR merge.

## 2. Data, knowledge base, and ingestion

### M4 and M5

- M4's `services/tools/src/fetcher.py` rejects non-HTTP(S) URLs, local hostnames,
  and non-public resolved IPs; it pins requests to the resolved public IP and
  disables redirects. It enforces timeouts, a response-byte cap, per-domain
  rate limiting, and sanitizes HTML by removing script/style/navigation/footer
  content and tags.
- M5 normalizes Reddit, Hacker News Algolia, and GitHub payloads into
  `IdeaCard` / `EvidenceItem` shapes. The fixture runner retries transient
  failures and deduplicates canonical URLs and content hashes.

The fetcher verification used an injected `httpx.MockTransport` (no external
site request):

```json
FETCH={"http_status":200,"body":{"url":"https://docs.example.com/ci","status_code":200,"content_type":"text/plain","text":"Teams lose time triaging flaky CI tests.","sanitized":true,"fetched_at":"2026-12-04T12:53:50.949967Z"},"page_title":"CI Triage","source_domain":"docs.example.com"}
SSRF_BLOCK={"http_status":400,"body":{"detail":"Private or non-public IP addresses are not allowed"}}
```

### M6 and M6i

`HashEmbedder` in `services/kb/src/embedder.py` produces normalized
384-dimensional vectors from signed SHA-256 hashes of word unigrams, bigrams,
and trigrams. M6i in `jobs/ingestion/ingest.py` chunks evidence, deduplicates
cards, upserts card/source metadata to Postgres, and upserts evidence vectors
and payloads to Qdrant's `idea_cards` collection. In fixture mode, the job
deterministically expands seed items to its requested target.

**Live storage verification:** the running Docker Postgres container reported
Alembic revision `0001_initial_schema (head)`, 1,500 card rows, and 500
`card_sources` rows for each of `github`, `hackernews`, and `reddit`. The
Qdrant `idea_cards` collection reported status `green`, 1,500 points, vector
size 384, and cosine distance.

The actual ingestion command and JSON summary were:

```text
> python -m jobs.ingestion.ingest --source fixture --target 1500
{"by_platform": {"github": 500, "hackernews": 500, "reddit": 500}, "duplicates_skipped": 0, "ingested_cards": 1500, "ingested_evidence": 1500}
```

Actual TestClient `POST /search` response excerpt, backed by the running
Postgres and Qdrant containers:

```json
{
  "items": [
    {
      "evidence_id": "ev_ingest_a3618d8d2b4054dc",
      "card_id": "card_fixture_a4f259d34c6dade8",
      "quote": "Synthetic fixture variation 85 derived from the github seed signal: A repository that groups flaky test failures across CI runs. The signal highlights an unmet need around reliability and team productivity.",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/255",
      "retrieved_at": "2026-12-04T00:00:00Z"
    },
    {
      "evidence_id": "ev_ingest_3fbfb128e9c75196",
      "card_id": "card_fixture_1fb5d87fb4456c86",
      "quote": "Synthetic fixture variation 157 derived from the github seed signal: A repository that groups flaky test failures across CI runs. The signal highlights an unmet need around reliability and team productivity.",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/471",
      "retrieved_at": "2026-12-04T00:00:00Z"
    },
    {
      "evidence_id": "ev_ingest_c5ddfeb88d3a90d3",
      "card_id": "card_fixture_10eb37fcbf4cd2d1",
      "quote": "Synthetic fixture variation 239 derived from the reddit seed signal: A Reddit post describes recurring time lost diagnosing flaky CI tests. The signal highlights an unmet need around reliability and team productivity.",
      "source": "reddit",
      "url": "https://fixture.invalid/reddit/small-teams-struggle-to-track-flaky-tests/715",
      "retrieved_at": "2026-12-04T00:00:00Z"
    }
  ],
  "total": 3
}
```

These are real stored/retrieved fixture records, not external live Reddit,
Hacker News, or GitHub posts.

## 3. M7 Niche Analyst

`services/analyst/src/clusterer.py` assigns primary topics from normalized
niche tags (or keyword fallback), then joins candidate topic groups using
lexical Jaccard overlap and the shared deterministic hash embedder's centroid
similarity. It extracts complaint text from the underlying cards, derives a
90-day exponential freshness score, compares records in the most recent 30
days with the preceding 31–90-day window for its trend signal, and ranks by
pain intensity, freshness, platform diversity, and card count. The repository
joins Postgres card/source data to actual Qdrant evidence IDs.

Actual `GET /niches?limit=5` returned two niches from the fixture-generated
1,500-card set (excerpted evidence IDs):

```json
{
  "http_status": 200,
  "returned": 2,
  "items": [
    {
      "id": "niche_1b158839f8aa339e",
      "name": "Ci",
      "size": 1000,
      "trend_label": "breakout",
      "trend_signal": 0.7616,
      "freshness_score": 0.9768,
      "platform_diversity": 2,
      "gaps": [
        "Recurring complaint: Synthetic fixture variation 482 derived from the github seed signal: A repository that groups flaky test failures across CI runs",
        "Recurring complaint: Synthetic fixture variation 356 derived from the reddit seed signal: A Reddit post describes recurring time lost diagnosing flaky CI tests"
      ],
      "evidence_ids": [
        "ev_ingest_003122c97b088b33",
        "ev_ingest_003767b1e881b930",
        "ev_ingest_00548ee67ad24a79"
      ]
    },
    {
      "id": "niche_a4a00c840fc35599",
      "name": "Around",
      "size": 500,
      "trend_label": "breakout",
      "trend_signal": 0.7616,
      "freshness_score": 0.9767,
      "platform_diversity": 1,
      "gaps": [
        "Recurring complaint: Synthetic fixture variation 272 derived from the hackernews seed signal: Developers compare ways to find flaky tests across repeated builds",
        "Recurring complaint: The signal highlights an unmet need around reliability and team productivity"
      ],
      "evidence_ids": [
        "ev_ingest_00254ca001a16622",
        "ev_ingest_003a0a7a02dd6054",
        "ev_ingest_006792e17a5b0050"
      ]
    }
  ]
}
```

This is the actual heuristic output, including the generic fallback name
`Around` and synthetic complaint wording. It verifies source-backed output
shape and evidence attachment; it is not evidence that these are validated
market niches. Review the current M7 tag/keyword choices before presenting the
fixture output as product-quality niche taxonomy.

## 4. M11 Verdict Engine and calibration

M11 computes a 0–100 weighted sum from the six 0–5 dimensions using the
goal-specific values in `config/verdict_defaults.yaml`. The request may supply
threshold overrides. Evidence sufficiency requires three unique cited IDs,
two platforms, and minimum confidence; risk, profile-adjusted feasibility, and
demand-pain are hard gates. The shared `GateResults` model has no demand
property, so that gate is described in `gates.details["demand"]`.

The actual TestClient `POST /verdict` calibration cases produced:

```text
M11_CASE_RESULTS=[{"case_id":"clear_go","expected":"GO","predicted":"GO","score":90.0,"stability":"STABLE","flipped_by":[],"http_status":200},{"case_id":"pivot_band","expected":"PIVOT","predicted":"PIVOT","score":60.0,"stability":"STABLE","flipped_by":[],"http_status":200},{"case_id":"below_score_threshold","expected":"NO-GO","predicted":"NO-GO","score":40.0,"stability":"STABLE","flipped_by":[],"http_status":200},{"case_id":"insufficient_platform_diversity","expected":"INSUFFICIENT_EVIDENCE","predicted":"INSUFFICIENT_EVIDENCE","score":90.0,"stability":"STABLE","flipped_by":[],"http_status":200},{"case_id":"go_score_borderline_stability","expected":"GO","predicted":"GO","score":74.3,"stability":"BORDERLINE","flipped_by":["risk"],"http_status":200}]
```

Stability checks each dimension at fixed ±0.25 and confidence-adjusted
perturbations; any verdict flip yields `BORDERLINE` and identifies the
dimension. `POST /whatif` verifies the projected verdict and stability before
returning a score-change suggestion.

The actual `POST /whatif` sample was:

```json
{
  "http_status": 200,
  "verdict": "PIVOT",
  "stability": "STABLE",
  "score": 60.0,
  "suggestions": [
    {
      "change": "Improve demand_pain 3.00 to 5.00; competition 3.00 to 4.38 to reach a robust GO.",
      "new_score": 75.5,
      "new_verdict": "GO"
    }
  ]
}
```

### Confusion matrix

`eval/` had no existing M11 labeled cases, so the documented evaluation uses
the explicit deterministic policy fixture
`eval/verdict/m11_calibration_cases.json`. It contains five hand-authored
policy-conformance scenarios, including a GO that is borderline under
perturbation. The actual engine responses are in
`eval/results/m11_confusion_matrix.json`.

Rows are expected policy labels and columns are predicted M11 labels:

| Expected \ Predicted | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 2 | 0 | 0 | 0 |
| PIVOT | 0 | 1 | 0 | 0 |
| NO-GO | 0 | 0 | 1 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 1 |

The fixture produces 5/5 policy-conforming predictions (accuracy 1.0, with
per-class precision and recall 1.0 for the represented cases). These numbers
are **not** empirical predictive-performance metrics: expected labels were
constructed to exercise the policy branches, not collected from an independent
human-labeled production dataset.

## 5. M14 DevOps, Kubernetes, and CI/CD

- Four multi-stage `python:3.12-slim` Dockerfiles create and run as `appuser`;
  local image builds and `/health` container smoke checks succeeded for
  verdict, tools, KB, and analyst.
- `k8s/base/` defines the `idea-validator` namespace, shared ConfigMap,
  placeholder Secret template, and persistent Postgres, Redis, and Qdrant
  resources.
- `k8s/apps/` adds Member 1 Deployments/ClusterIP Services and a fixture
  ingestion CronJob plus suspended manual Job. The KB image includes the
  ingestion modules and scout fixture needed by that job.
- `k8s/kustomization.yaml` composes the new resources with the existing
  Member 2 manifests. Strict kubeconform validation reported **33 valid
  resources, 0 invalid, 0 errors**.
- `.github/workflows/ci.yml` runs Ruff, mypy, tests, Kustomize/kubeconform
  validation, and image builds. `nightly-eval.yml` runs evaluation and drift
  reports and uploads artifacts. `Jenkinsfile` mirrors the checks.
- Replace `REPLACE_WITH_*` values in `k8s/base/secret-template.yaml` before a
  real deployment; no real secret is included in this repository.

The local Kubernetes client has no configured current context. Therefore
`kubectl get pods -n idea-validator` could not be verified; the rendered
manifests and kubeconform were verified locally instead. The existing
Member 2 `k8s/apps/ui.yaml` was left unchanged and retains its current `/`
probes; the four Member 1 service Deployments use `/ready` and `/health`.

## 6. Verification proofs

Commands were run from the repository root using `.venv`.

### Tests, lint, and types

```text
> pytest services/verdict services/tools services/scouts services/kb jobs/ingestion services/analyst tests/test_k8s_and_ci_manifests.py -v
======================= 45 passed, 1 warning in 20.04s ========================
```

The one warning is Starlette's deprecation warning about `httpx` with
`starlette.testclient`; there were no test failures.

```text
> ruff check .
All checks passed!
```

```text
> mypy services/verdict services/tools services/scouts services/kb jobs/ingestion services/analyst
Success: no issues found in 49 source files
```

### Database, ingestion, and vector store

```text
> alembic current
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
0001_initial_schema (head)
```

```text
> docker exec idea-validator-postgres psql -U idea -d idea_validator -tAc "SELECT count(*) FROM cards"
1500

> docker exec idea-validator-postgres psql -U idea -d idea_validator -c "SELECT platform, count(*) AS sources FROM card_sources GROUP BY platform ORDER BY platform"
  platform  | sources
------------+---------
 github     |     500
 hackernews |     500
 reddit     |     500
(3 rows)
```

Qdrant `GET /collections/idea_cards` returned `status=ok`, collection
`idea_cards`, `points_count=1500`, vector size `384`, distance `Cosine`.

### Endpoint and infrastructure smoke results

The HTTP route checks below used FastAPI `TestClient`. KB `/search` and
Analyst `/niches` connected to the running Docker Postgres and Qdrant
containers. The M4 successful fetch used a mock HTTP transport to avoid an
external network request; the SSRF rejection exercised the actual URL guard.

```text
POST /fetch: HTTP 200; text="Teams lose time triaging flaky CI tests."; sanitized=true; title="CI Triage"; domain="docs.example.com"
POST /fetch with http://127.0.0.1/private: HTTP 400; "Private or non-public IP addresses are not allowed"
POST /search: HTTP 200; total=3; returned EvidenceItem records from the 1,500 stored fixture evidence points
GET /niches?limit=5: HTTP 200; returned=2; real Qdrant evidence IDs included
POST /verdict: GO 90.0/STABLE; PIVOT 60.0/STABLE; NO-GO 40.0/STABLE; INSUFFICIENT_EVIDENCE 90.0/STABLE; GO 74.3/BORDERLINE flipped_by=["risk"]
POST /whatif: HTTP 200; PIVOT 60.0/STABLE; suggested score 75.5 and new_verdict=GO
```

```text
> kubectl kustomize k8s | kubeconform -strict -summary -skip Kustomization -
Summary: 33 resources found parsing stdin - Valid: 33, Invalid: 0, Errors: 0, Skipped: 0
```

The live pod query was attempted but there is no configured Kubernetes
context:

```text
> kubectl config current-context
error: current-context is not set
```

## 7. AI usage and contribution sign-off

### AI-usage log

| Phase | AI assistance used | Verification evidence |
|---|---|---|
| M11 | Implemented deterministic scoring, gates, stability, what-if, API, and tests from the user-provided prompt | M11 unit tests; five actual route runs in the calibration artifact |
| M4/M5 | Implemented the safe fetcher, HTML sanitizer, three scout normalizers, runner, fixture path, and tests | M4/M5 suite; sanitizer and blocked-URL route checks |
| M6/M6i | Implemented deterministic embeddings, Postgres/Qdrant adapters, search API, fixture ingestion, and tests | 1,500-card live fixture ingestion; Postgres/Qdrant counts and `/search` |
| M7 | Implemented repository injection, clustering, gaps, trends, API, and tests | M7 suite and live `/niches` output; the observed generic `Around` name is disclosed above |
| M14 | Added Member 1 Dockerfiles, K8s resources, pipelines, validation, and report assets | Docker builds/smoke checks; 33-resource kubeconform result |

AI assistance generated and edited code and documentation in response to
Member 1's prompts. The recorded test, lint, type-check, database, Qdrant, and
endpoint outputs were executed in this workspace. No external LLM was used for
the local fixture ingestion, confusion-matrix runs, or the fetch mock. Human
review and final joint sign-off remain outstanding.

### Contribution table for joint sign-off

| Workstream | Member 1 evidence | Member 2 contribution / confirmation | Sign-off |
|---|---|---|---|
| M4/M5, M6/M6i, M7, M11, M14 | Feature commits `9b356dc`, `20d397a`, `fb90837`, `8b4838b`, `369934d`; all reachable from `main` | To be completed by Member 2 | Pending |
| Member 2 modules and existing manifests | Protected Member 2 paths were not modified by this documentation/evaluation work | To be completed by Member 2 | Pending |
| Joint integration and report review | Verification evidence and limitations are included above | Review/confirm shared contribution split | Pending |

## 8. Screenshot checklist

- [ ] **[INSERT SCREENSHOT: GitHub merged PRs #6 (M11), #8 (M6/M6i plus the stacked M4/M5 commit), #9 (M7), and #10 (M14).]**
- [ ] **[INSERT SCREENSHOT: Actual `GET /niches?limit=5` response showing `gaps`, `trend_signal`, and evidence IDs.]**
- [ ] **[INSERT SCREENSHOT: Actual `POST /verdict` responses for the four labels and the `BORDERLINE` `flipped_by=["risk"]` case.]**
- [ ] **[INSERT SCREENSHOT: `kubectl get pods -n idea-validator` after a cluster is configured, plus the 33-resource kubeconform summary.]** The current environment has no Kubernetes context.
- [ ] **[INSERT SCREENSHOT: Green GitHub Actions CI and nightly evaluation runs.]** No workflow-run screenshot was captured in this verification.
- [ ] **[INSERT SCREENSHOT: Joint intentional merge-conflict PR and resolution, if the team creates that exercise.]** No such PR was verified or created by this task.

## 9. Live End-to-End Multi-Service Integration (Mocks Disabled)

To verify real cross-service integration without the `mocks` container, `idea-validator-mocks` was stopped (`docker compose stop mocks`) while PostgreSQL (`1,500` rows in `cards` across `github`, `hackernews`, and `reddit` after `alembic upgrade head`), Redis, and Qdrant (`1,500` points) remained up, and all eight FastAPI microservices (`8000`–`8005`, `8007`, `8008`) were launched over `127.0.0.1` HTTP using `.venv\Scripts\python.exe -m uvicorn`.

> **Disclosure on LLM completions and observed M3–M11 evidence wiring:** Because `.env` holds the placeholder `LLM_API_KEY=your-llm-api-key` and repository source code was kept unmodified during this verification pass, M8/M9 (`LLM_BASE_URL` / `LLM_MODEL`) called a local deterministic OpenAI-compatible `/v1/chat/completions` responder (`e2e-local-stub`) with zero live API spend, while all eight FastAPI services ran live against PostgreSQL, Redis, and Qdrant. Additionally, on `POST /validate` and `POST /discover`, M3 (`services/orchestrator/src/workflows.py`) forwarded `config` without populating `config["evidence_sources"]` (`evidence_id -> platform`), so M11's cross-platform evidence gate recorded `0` mapped sources and returned `INSUFFICIENT_EVIDENCE` even though M9 scored the real KB items (`77.8/100`, `STABLE`, `confidence=0.84`). Direct `POST /verdict` also returned `INSUFFICIENT_EVIDENCE` (`79.0/100`, `STABLE`) because the top-4 vector hits used were all from `github` (`1 distinct platforms < min_platforms 2.0`), demonstrating M11's gate live against ingested KB data.

### Service `/health` and `/ready` matrix (all 8 services)

| Port | Service | `GET /health` | `GET /ready` | Exact `/ready` payload |
|---|---|---|---|---|
| `8000` | `gateway` (M2) | `200 OK` | `200 OK` | `{"status": "ready", "postgres": "ok", "redis": "ok"}` |
| `8001` | `orchestrator` (M3) | `200 OK` | `200 OK` | `{"status": "ready", "rubrics_dir": "E:\\idea-validator\\rubrics"}` |
| `8002` | `tools` (M4) | `200 OK` | `200 OK` | `{"status": "ready"}` |
| `8003` | `kb` (M6) | `200 OK` | `200 OK` | `{"status": "ready"}` |
| `8004` | `analyst` (M7) | `200 OK` | `200 OK` | `{"status": "ready"}` |
| `8005` | `verdict` (M11) | `200 OK` | `200 OK` | `{"status": "ready"}` |
| `8007` | `critic` (M12) | `200 OK` | `200 OK` | `{"status": "ready", "rubrics": {"demand_pain": "demand_pain@v1", "competition": "competition@v1", "differentiation": "differentiation@v1", "feasibility": "feasibility@v1", "risk": "risk@v1", "learning": "learning@v1"}}` |
| `8008` | `agentops` (M13) | `200 OK` | `200 OK` | `{"status": "ready", "postgres": "ok", "traces_dir": "E:\\idea-validator\\traces"}` |

### Captured live endpoint outputs

1. **`POST http://127.0.0.1:8003/search` (M6 KB, `200 OK`)**

```json
{
  "total": 4,
  "items": [
    {
      "evidence_id": "ev_ingest_d9c3a9d054e9bbaf",
      "card_id": "card_fixture_7852ed1d62e13ffb",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/864",
      "retrieved_at": "2026-12-04T00:00:00Z"
    },
    {
      "evidence_id": "ev_ingest_e83a1991099da6cd",
      "card_id": "card_fixture_43a99aa8e07aac4a",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/1119",
      "retrieved_at": "2026-12-04T00:00:00Z"
    },
    {
      "evidence_id": "ev_ingest_b9efeb48948f0428",
      "card_id": "card_fixture_ab8a9f22704fe99e",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/963",
      "retrieved_at": "2026-12-04T00:00:00Z"
    },
    {
      "evidence_id": "ev_ingest_676cd4ebbc476de6",
      "card_id": "card_fixture_9ea7e7217a28b277",
      "source": "github",
      "url": "https://fixture.invalid/github/acme-flaky-test-tracker/1494",
      "retrieved_at": "2026-12-04T00:00:00Z"
    }
  ]
}
```

2. **`GET http://127.0.0.1:8004/niches?limit=3` (M7 Analyst, `200 OK`)**

```json
{
  "niches": [
    {
      "id": "niche_1b158839f8aa339e",
      "name": "Ci",
      "size": 1000,
      "trend_slope": 0.7616,
      "trend_label": "breakout",
      "status": "crowded",
      "gaps": [
        "Recurring complaint: Synthetic fixture variation 482 derived from the github seed signal: A repository that groups flaky test failures across CI runs",
        "Recurring complaint: Synthetic fixture variation 356 derived from the reddit seed signal: A Reddit post describes recurring time lost diagnosing flaky CI tests",
        "Recurring complaint: The signal highlights an unmet need around reliability and team productivity"
      ],
      "trend_signal": 0.7616,
      "card_count": 1000,
      "freshness_score": 0.9749,
      "platform_diversity": 2,
      "source_count": 500,
      "pain_intensity": 0.75,
      "evidence_ids_count_truncated": 1000
    }
  ]
}
```

3. **`POST http://127.0.0.1:8005/verdict` (M11 Verdict Engine direct call, `200 OK`)**

```json
{
  "idea_id": "idea_e2e_verdict_1",
  "version": 1,
  "run_id": "run_e2e_m11_1",
  "verdict": "INSUFFICIENT_EVIDENCE",
  "stability": "STABLE",
  "score": 79.0,
  "confidence": 0.85,
  "weakest_dimension": "competition",
  "gates": {
    "evidence": "fail",
    "feasibility": "pass",
    "risk": "pass",
    "duplicate": "pass",
    "details": {
      "evidence": "4 unique cited evidence sources across 1 distinct platforms; confidence 0.85 (minimum 0.50)",
      "risk": "Risk score 3.90; required at least 2.00",
      "feasibility": "Feasibility score 4.10; profile-adjusted floor 2.00 for 240 available team-hours",
      "demand": "pass: demand/pain score 4.20; required at least 2.00",
      "duplicate": "No duplicate gate is configured."
    }
  },
  "sensitivity": { "runs": 24, "flipped": 0, "flipped_by": [] }
}
```

4. **`POST http://127.0.0.1:8001/validate` (M3 Orchestrator full validation workflow, `200 OK`)**

```json
{
  "run_id": "run_e2e_validate_001",
  "status": "completed",
  "traces_emitted": 8,
  "verdict": {
    "idea_id": "idea_e2e_validate_1",
    "run_id": "run_e2e_validate_001",
    "verdict": "INSUFFICIENT_EVIDENCE",
    "stability": "STABLE",
    "score": 77.8,
    "confidence": 0.84,
    "weakest_dimension": "competition",
    "gates": {
      "evidence": "fail",
      "feasibility": "pass",
      "risk": "pass",
      "duplicate": "pass",
      "details": {
        "evidence": "0 unique cited evidence sources across 0 distinct platforms; confidence 0.84 (minimum 0.50)",
        "risk": "Risk score 3.90; required at least 2.00",
        "feasibility": "Feasibility score 4.10; profile-adjusted floor 2.00 for 240 available team-hours",
        "demand": "pass: demand/pain score 4.20; required at least 2.00",
        "duplicate": "No duplicate gate is configured."
      }
    },
    "sensitivity": { "runs": 24, "flipped": 0, "flipped_by": [] }
  }
}
```

5. **`POST http://127.0.0.1:8001/discover` (M3 Orchestrator discovery + debate + validation workflow, `200 OK`)**

```json
{
  "run_id": "run_e2e_discover_001",
  "status": "completed",
  "debate": {
    "rounds_executed": 2,
    "surviving_ideas": [
      {
        "idea_id": "disc_idea_1",
        "title": "Pytest Flaky Test Root-Cause Clusterer",
        "niche": "Ci",
        "evidence_ids": ["ev_ingest_d9c3a9d054e9bbaf", "ev_ingest_e83a1991099da6cd"]
      }
    ],
    "dropped_ideas": [
      { "idea_id": "disc_idea_2", "title": "Generic Diff Bot", "niche": "Ci" }
    ]
  },
  "ranked_ideas": [
    {
      "idea_id": "disc_idea_1",
      "status": "completed",
      "reason": "INSUFFICIENT_EVIDENCE (77.8/100, STABLE)",
      "score": 77.8,
      "confidence": 0.84
    }
  ]
}
```

6. **`GET http://127.0.0.1:8008/metrics` and `GET http://127.0.0.1:8008/runs/run_e2e_validate_001/trace` (M13 AgentOps, both `200 OK`)**
   Note that M13 exposes run traces at `GET /runs/{run_id}/trace` (not `/traces/{run_id}`).

```json
{
  "metrics": {
    "total_runs": 2,
    "cost_per_verdict_avg": 0.000405,
    "latency_ms_by_agent": {
      "kb": 0.0,
      "orchestrator": 0.0,
      "validator.competition": 280.5,
      "validator.demand_pain": 427.75,
      "validator.differentiation": 226.75,
      "validator.feasibility": 169.0,
      "validator.learning": 125.0,
      "validator.risk": 411.0
    },
    "cache_hit_rate": 0.0,
    "fallback_count": 0,
    "approval_count": 0,
    "blocked_injection_count": 0
  },
  "trace_summary": {
    "run_id": "run_e2e_validate_001",
    "steps_persisted_in_postgres": 16,
    "steps_per_execution": 8,
    "step_order": [
      "step 1: kb / tool_call (kb.search, retrieved=10)",
      "steps 2-7: validator.{demand_pain,competition,differentiation,feasibility,risk,learning} / llm_call (llm_fallback)",
      "step 8: orchestrator / decision (verdict=INSUFFICIENT_EVIDENCE score=77.8)"
    ]
  }
}
```
