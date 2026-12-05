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