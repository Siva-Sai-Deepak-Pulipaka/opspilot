# OpsPilot — Autonomous AI Incident Triage & Human-Gated Remediation

[![OpsPilot CI](https://github.com/Siva-Sai-Deepak-Pulipaka/opspilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Siva-Sai-Deepak-Pulipaka/opspilot/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688)
![LangGraph](https://img.shields.io/badge/LangGraph-Durable%20HITL-orange)
![React + TypeScript](https://img.shields.io/badge/React-TypeScript%20%2B%20Vite-61dafb)

**OpsPilot** is a zero-cost, locally runnable AI Site Reliability Engineering (SRE) platform that ingests infrastructure alerts, investigates container logs and internal runbooks via **Hybrid RAG**, compresses noisy telemetry within strict token budgets, and **pauses on a durable PostgreSQL checkpoint** for human approval before executing guardrailed cluster remediation.


![OpsPilot Live Operations Dashboard](docs/dashboard-preview.png)
![OpsPilot Live Operations Console](docs/image.png)

---

## System Architecture

```mermaid
flowchart TD
    A["Monitoring Alert / Simulator"] -->|"POST /api/alerts/stream (SSE)"| B["FastAPI Async API"]
    B --> C["LangGraph StateGraph<br/>(AsyncPostgresSaver Checkpoints)"]

    C --> D["1. ingest_alert"]
    D --> E["2. check_semantic_cache<br/>(Redis Cosine Similarity >= 0.82)"]

    E -->|"Cache MISS"| F["3. gather_diagnostics<br/>(Read-Only K8s + LocalStack + Log Trimmer)"]
    F --> G["4. retrieve_runbooks<br/>(pgvector + tsvector OR + RRF + Llama 3.1 Reranker)"]
    G --> H["5. diagnose_and_plan<br/>(Llama 3.1 Structured RCA + Cache Write)"]
    H --> I["6. human_approval_gate<br/>(LangGraph interrupt - Paused in Postgres)"]

    E -->|"Cache HIT"| I

    I -->|"POST /decision (Command resume)"| J{"SRE Decision"}
    J -->|"Approved"| K["7. execute_remediation<br/>(Allowlist + RFC 1123 Guardrails)"]
    K --> L["LocalStack CloudWatch Audit Trail"]
    J -->|"Rejected"| M["Close Incident<br/>(Zero Mutations)"]

    B -.->|"Live Node Stream + Telemetry Tabs"| N["React + TypeScript + Tailwind Console"]

```
---

## Step-by-Step Local Execution Guide (Zero API Cost)

### Prerequisites
Install these four tools before starting:
* **Docker Desktop** (running PostgreSQL `pgvector`, Redis, and LocalStack)
* **Python 3.11+**
* **Node.js 20+** (includes `npm`)
* **[Ollama](https://ollama.com/)** (runs `llama3.1` and `nomic-embed-text` locally with zero API keys)

---

### 1. Clone the Repository & Configure Environment Files
```powershell
git clone [https://github.com/Siva-Sai-Deepak-Pulipaka/opspilot.git](https://github.com/Siva-Sai-Deepak-Pulipaka/opspilot.git)
cd opspilot
copy .env.example .env
copy frontend\.env.example frontend\.env
```
*(On macOS/Linux, use `cp` instead of `copy`.)*

---

### 2. Pull Local Open-Source Models in Ollama
```powershell
ollama pull llama3.1
ollama pull nomic-embed-text
ollama list
```
Confirm both `llama3.1` and `nomic-embed-text` appear in `ollama list`.

---

### 3. Start Backing Infrastructure (PostgreSQL, Redis, LocalStack)
From the root `opspilot/` folder:
```powershell
docker compose up -d
docker ps
```
Wait ~10 seconds and confirm all three containers show `Up`:
* `opspilot-postgres` (`5432`, healthy with `pgvector` and `init-db.sql` tables created)
* `opspilot-redis` (`6379`)
* `opspilot-localstack` (`4566`)

---

### 4. Set Up Backend, Index Runbooks & Start FastAPI (Terminal 1)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```
*(On macOS/Linux, activate the virtual environment with `source .venv/bin/activate`.)*

Index the 5 SRE runbooks from `infra/runbooks/` into PostgreSQL (`pgvector` + `tsvector`):
```powershell
python -m app.rag.ingest
```

Start the FastAPI backend server on port `8000`:
```powershell
python .\run.py
```

Verify the backend is healthy by opening **`http://localhost:8000/health`** (all four checks should return `true`) or browse the interactive Swagger UI at **`http://localhost:8000/docs`**.

---

### 5. Start the React Operations Console (Terminal 2)
Open a **second terminal** from the root `opspilot/` folder:
```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser:
1. Verify green status badges for **Postgres + pgvector** and **Redis Cache** in the top bar.
2. Click **Clear Cache**, then click **Fire OOMKilled Alert** to watch each LangGraph node stream live via SSE until pausing at `human_approval_gate`.
3. Inspect **Audit Trail**, **Trimmed Logs**, **RAG Runbooks**, and **Cluster & AWS** tabs.
4. Enter a Reviewer Note, leave **Dry-Run Mode (Safe)** checked, and click **Approve & Run Dry-Run** to resume the checkpointed thread and emit a LocalStack CloudWatch audit event.
5. Click **Fire OOMKilled Alert** a second time to observe an instant **Redis Semantic Cache Hit**.

---

### 6. Run Automated Unit Tests, Linting & Benchmarks
From `opspilot/backend` with `(.venv)` active:
```powershell
# Lint Python code
ruff check app tests

# Run 11 offline unit tests (Log Trimmer, Guardrails, HITL routing, Eval metrics)
pytest -v

# Run Hybrid RAG + Log Trimmer + Redis Semantic Cache evaluation benchmark
python ..\evals\run_evals.py --no-reranker
python ..\evals\run_evals.py --with-judge
```

To verify the frontend TypeScript types and production bundle from `opspilot/frontend`:
```powershell
npm run build
```

---

### 7. Stop or Reset Local Containers
```powershell
# Stop containers while keeping PostgreSQL data intact
docker compose down

# Stop containers AND wipe database volumes for a completely clean reset
docker compose down -v
```

---

## Production Engineering Decisions

* **Two-Layer PostgreSQL Persistence:** Lightweight incident metadata lives in the `incidents` table for fast sidebar queries, while full LangGraph execution state is checkpointed in `AsyncPostgresSaver` under the same `thread_id`. Paused approvals survive complete API server restarts.
* **True Hybrid RAG (OR-Keyword + Vector + RRF):** Pure vector search misses exact infrastructure codes (`ExitCode 137`, `ImagePullBackOff`), while strict `AND` full-text search fails when alerts contain service names absent from generic runbooks. Converting `plainto_tsquery` to `OR` matching, fusing with `pgvector` via Reciprocal Rank Fusion (RRF), and reranking with Pydantic-structured `llama3.1` solves both.
* **Character-Budget Context Trimming:** Strips volatile ISO timestamps, UUIDs, and `/health` probe noise, collapses repeated errors into `[repeated Nx]`, and enforces exact character budgets (`max_tokens * 4`, accounting for newline separators) before prompting the LLM.
* **Deterministic Remediation Guardrails:** Read-only diagnostic tools are strictly isolated from mutation tools. Mutations never execute raw shell strings; they validate against an explicit action allowlist, block protected namespaces (`kube-system`), enforce RFC 1123 naming regex, default to safe `dry_run=True`, and emit audit events to LocalStack CloudWatch Logs.
* **SSE over `POST`:** Streams LangGraph node progress in real time over standard HTTP (`StreamingResponse`) using a custom browser `ReadableStream` SSE frame parser that handles TCP chunk boundaries cleanly without requiring WebSockets.

---