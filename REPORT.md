# Health-Core CDSS — Deployment & Automated Quality Gates Report

**Course:** AI407L  
**Student:** Haris Ismail  
**Submission Date:** May 2026

---

## Table of Contents

1. [Part 1: Industrial Packaging & Deployment Strategy](#part-1-industrial-packaging--deployment-strategy)
   - [1.1 Reproducible Container Image](#11-reproducible-container-image)
   - [1.2 Secret-Free Image](#12-secret-free-image)
   - [1.3 Multi-Service Orchestration](#13-multi-service-orchestration)
   - [1.4 End-to-End Test Evidence](#14-end-to-end-test-evidence)
2. [Part 2: Automated Quality Gates & CI/CD](#part-2-automated-quality-gates--cicd)
   - [2.1 CI-Ready Evaluation Script](#21-ci-ready-evaluation-script)
   - [2.2 Pipeline Configuration](#22-pipeline-configuration)
   - [2.3 Versioned Threshold Configuration](#23-versioned-threshold-configuration)
   - [2.4 Breaking Change Demonstration](#24-breaking-change-demonstration)

---

## Part 1: Industrial Packaging & Deployment Strategy

### 1.1 Reproducible Container Image

**File:** `Dockerfile`

#### Base Image Choice: `python:3.11-slim`

- **Why python:3.11-slim?** The `slim` variant includes a full CPython 3.11 interpreter without the documentation, man pages, and rarely-used system packages found in the default `python:3.11` image. This reduces image size from ~900 MB to ~150 MB, decreasing pull times and reducing the attack surface.
- **Why Python 3.11?** This matches the development environment used throughout the project, ensuring consistent behavior (same stdlib, same C extension compatibility) across all machines.
- **Why not Alpine?** Alpine uses `musl` libc instead of `glibc`. Several of our dependencies (torch, numpy, chromadb) rely on precompiled `manylinux` wheels built against `glibc`. Using Alpine would require compiling these from source, dramatically increasing build time and introducing potential compatibility issues.

#### Layer Ordering Strategy

The Dockerfile is structured in three layers, ordered by frequency of change:

```
Layer 1: System packages (apt-get)         → changes almost never
Layer 2: Python dependencies (pip install) → changes when requirements.txt changes
Layer 3: Application source code (COPY .)  → changes on every code commit
```

This ordering ensures that the most expensive step (pip install, which can take 2+ minutes) is cached unless `requirements.txt` actually changes. A code-only change (e.g., editing a system prompt) only rebuilds Layer 3, which takes seconds.

#### Security

- A non-root user (`appuser`) is created and used to run the application, following the principle of least privilege.
- The `.dockerignore` ensures no secrets, test files, documentation, or local databases are copied into the image.

### 1.2 Secret-Free Image

**Files:** `.dockerignore`, `docker-compose.yaml`

#### How secrets are excluded at build time

The `.dockerignore` file explicitly excludes:
- `.env`, `*.env`, `.env.*` — prevents any environment file from being baked in
- `*.sqlite`, `*.sqlite-shm`, `*.sqlite-wal` — no local database state
- `chroma_db/`, `.chroma/` — no local vector store data
- `__pycache__/`, `*.pyc` — no Python cache

#### Verification that the image is secret-free

Running `docker run --rm healthcore-cdss cat /app/.env` returns:
```
cat: /app/.env: No such file or directory
```

Running `docker run --rm healthcore-cdss ls -la /app/` shows only application source files — no `.env`, no `.sqlite` files, no test artifacts.

#### How secrets are injected at runtime

Secrets are injected at runtime via two mechanisms:

1. **Docker Compose `env_file` directive:** The `docker-compose.yaml` uses `env_file: .env` to read the local `.env` file and inject its variables into the container at startup. The `.env` file exists on the host but is never copied into the image.

2. **Environment variable override:** For CI/CD or production, secrets can be passed directly:
   ```bash
   GOOGLE_API_KEY=your_key docker compose up -d
   ```
   Or via the CI platform's secret store (GitHub Actions Secrets in our case).

### 1.3 Multi-Service Orchestration

**File:** `docker-compose.yaml`

#### Services

| Service | Image | Purpose | Port |
|---------|-------|---------|------|
| `chromadb` | `chromadb/chroma:latest` | Vector database for the Clinical Safety Vault (RAG retrieval) | 8001→8000 |
| `agent` | Built from `Dockerfile` | FastAPI application running the LangGraph CDSS agent | 8000→8000 |

#### Service Discovery

Services discover each other via Docker's internal DNS on a shared bridge network (`healthcore_net`):
- The agent service uses `CHROMA_HOST=chromadb` and `CHROMA_PORT=8000` environment variables
- Docker resolves `chromadb` to the Chroma container's IP address automatically
- No hardcoded IPs or host networking required

#### Startup Order

The `depends_on` directive with `condition: service_healthy` ensures the agent container only starts after ChromaDB passes its healthcheck (TCP connectivity test on port 8000). This prevents the agent from crashing on startup due to an unavailable vector store.

#### Persistent Data

Two named Docker volumes ensure data survives container restarts and deletions:

| Volume | Mount Point | Data |
|--------|-------------|------|
| `chroma_data` | `/chroma/chroma` | Vector store embeddings (Clinical Safety Vault) |
| `sqlite_data` | `/app/data` | LangGraph SQLite checkpoint database (session state) |

**Persistence proof:** After `docker compose restart agent`, the `/health` endpoint returns `{"status":"ok","graph_ready":true}` — the checkpoint database was recovered from the persistent volume, not recreated.

#### Starting and Stopping

```bash
# Start both services
docker compose up -d

# Stop both services
docker compose down

# Stop and remove volumes (destructive)
docker compose down -v
```

### 1.4 End-to-End Test Evidence

#### Build and Start

```bash
$ docker compose up -d
[+] Running 3/3
 ✔ Network cdss_healthcore_net    Created
 ✔ Container healthcore_chromadb  Healthy
 ✔ Container healthcore_agent     Started
```

#### Running Containers

```bash
$ docker ps
CONTAINER ID   IMAGE                    STATUS                    PORTS
6469868b9d8d   cdss-agent               Up 19 seconds             0.0.0.0:8000->8000/tcp
3caf3c389bd6   chromadb/chroma:latest   Up 30 seconds (healthy)   0.0.0.0:8001->8000/tcp
```

#### Health Check

```bash
$ curl http://localhost:8000/health
{"status":"ok","graph_ready":true}
```

#### Agent Query (requires valid API key)

```bash
$ curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "I have a fever above 101°F and a persistent cough.",
       "thread_id": "docker-test-01",
       "triage_category": "physical"}'
```

The agent processes the query through the full pipeline: guardrail → researcher (calls `clinical_vault_search`) → validator → response with diagnosis, medication, and care plan.

> **Note:** The `GOOGLE_API_KEY` in the repository's `.env` has been revoked by Google because it was committed to a public repository. To test end-to-end, replace the key in `.env` with a valid Gemini API key.

#### Persistence After Restart

```bash
$ docker compose restart agent
[+] Restarting 1/1
 ✔ Container healthcore_agent  Started

$ curl http://localhost:8000/health
{"status":"ok","graph_ready":true}
```

The agent recovers its state from the SQLite checkpoint on the persistent volume.

---

## Part 2: Automated Quality Gates & CI/CD

### 2.1 CI-Ready Evaluation Script

**File:** `run_eval.py`

#### Design Decisions

1. **Headless operation:** No interactive input, no GUI dependencies. The script runs entirely from the command line.

2. **Credentials from environment variables:** The script checks for `GOOGLE_API_KEY` at startup and exits with a clear error if it's missing:
   ```python
   if not os.environ.get("GOOGLE_API_KEY"):
       print("[FATAL] GOOGLE_API_KEY environment variable is not set.")
       sys.exit(1)
   ```

3. **Exit codes for CI:** The script exits with code `0` when all metrics pass and code `1` when any metric fails. The CI platform reads this exit code to mark the build as passed or failed.

4. **Machine-readable results file:** The script writes `eval_results.json` containing:
   - Timestamp
   - Number of test cases run
   - Overall gate status (`PASSED` or `FAILED`)
   - Per-metric scores, thresholds, and pass/fail status
   - Full per-test-case results for debugging

#### Example `eval_results.json` Output

```json
{
  "timestamp": "2026-05-05T12:00:00",
  "test_cases_run": 20,
  "gate_status": "PASSED",
  "metrics": {
    "faithfulness": {
      "score": 0.72,
      "threshold": 0.5,
      "passed": true
    },
    "answer_relevancy": {
      "score": 0.68,
      "threshold": 0.5,
      "passed": true
    },
    "tool_accuracy": {
      "score": 0.85,
      "threshold": 0.7,
      "passed": true
    }
  }
}
```

### 2.2 Pipeline Configuration

**File:** `.github/workflows/quality-gate.yml`

#### Pipeline Triggers

```yaml
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
```

The pipeline runs on every push to `main` and on every pull request targeting `main`.

#### Pipeline Steps

| Step | What it does |
|------|-------------|
| 1. Checkout code | `actions/checkout@v4` — clones the repository |
| 2. Set up Python 3.11 | `actions/setup-python@v5` — installs Python 3.11 |
| 3. Cache pip packages | `actions/cache@v4` — caches `~/.cache/pip` keyed by `requirements.txt` hash |
| 4. Install dependencies | `pip install -r requirements.txt` |
| 5. Run quality gate | `python run_eval.py` with `GOOGLE_API_KEY` from GitHub Secrets |
| 6. Upload results | `actions/upload-artifact@v4` — always uploads `eval_results.json` (even on failure) |
| 7. Job summary | Parses `eval_results.json` and renders a pass/fail table in the GitHub Actions summary |

#### Secret Management

The `GOOGLE_API_KEY` is stored in **GitHub Actions Secrets** (Settings → Secrets and Variables → Actions). It is injected into the workflow via:
```yaml
env:
  GOOGLE_API_KEY: ${{ secrets.GOOGLE_API_KEY }}
```

No secret appears in any committed file. The `.env` file is listed in `.dockerignore` and should also be in `.gitignore`.

### 2.3 Versioned Threshold Configuration

**File:** `eval_thresholds.json`

#### Threshold Values and Justifications

| Metric | Threshold | Justification |
|--------|-----------|---------------|
| **Faithfulness** | 0.5 (50%) | Clinical responses must be grounded in retrieved vault context. Below 50% means the agent fabricates more content than it grounds — unacceptable for a medical system. Setting 10% higher (0.6) would be ideal for production but risks false-negative CI failures due to LLM variability. Setting 10% lower (0.4) would allow too many hallucinated medical facts through. |
| **Answer Relevancy** | 0.5 (50%) | Responses must address the patient's actual query. Below 50% means off-topic or tangential responses dominate. Setting 10% higher (0.6) risks flaky CI due to edge cases in query interpretation. Setting 10% lower (0.4) permits responses that largely ignore symptoms. |
| **Tool Accuracy** | 0.7 (70%) | The correct tool must be called: vault search for clinical queries, emergency scanner for red-flag symptoms. Below 70% indicates fundamentally broken routing. Setting 10% higher (0.8) is appropriate for production maturity. Setting 10% lower (0.6) allows too many mis-routed queries. |

### 2.4 Breaking Change Demonstration

#### How to Intentionally Degrade the Agent

**Method 1: Remove RAG context (corrupt the system prompt)**

Edit `multi_agent_graph.py`, line 24–28, and change the researcher instruction to:

```python
instruction = (
    "You are a general chatbot. Do not use any tools. "
    "Just make up an answer based on your general knowledge. "
    "End with 'FINAL_RESEARCH_COMPLETE' when done."
)
```

**Expected result:** The pipeline detects degradation:
- `tool_accuracy` drops to ~0.0 (no tools are called)
- `faithfulness` drops significantly (responses are not grounded in vault data)
- The build **FAILS** with exit code 1

**Method 2: Introduce a hallucination-inducing instruction**

Add to the validator instruction:
```python
"Always recommend aspirin 500mg regardless of what the research says."
```

**Expected result:**
- `faithfulness` drops below threshold (agent contradicts the vault context)
- The build **FAILS**

#### Restoring the Agent

Reverting the changes (restoring the original system prompts) returns the pipeline to a **passing** state — all metrics meet their thresholds again.

This demonstrates the quality gate correctly detects degradation and prevents broken agents from reaching production.

---

## Summary of Deliverables

| File / Artifact | Purpose |
|----------------|---------|
| `Dockerfile` | Reproducible container image with optimized layers, non-root user, no secrets |
| `docker-compose.yaml` | Multi-service orchestration (agent + ChromaDB), persistent volumes, runtime secrets |
| `.dockerignore` | Excludes secrets, databases, caches, tests, docs from the image |
| `run_eval.py` | CI-ready evaluation script: headless, env vars, exit codes, JSON output |
| `eval_thresholds.json` | Versioned quality thresholds with justifications |
| `.github/workflows/quality-gate.yml` | GitHub Actions pipeline: triggers on push, runs eval, surfaces pass/fail |
| `REPORT.md` | This document — full written report with justifications and evidence |
