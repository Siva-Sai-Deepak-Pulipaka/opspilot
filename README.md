# OpsPilot — Autonomous AI Incident Triage & Remediation Platform

OpsPilot is a zero-cost, locally runnable AI SRE platform that ingests infrastructure alerts, investigates container logs and internal SRE runbooks using Hybrid RAG and LangGraph, and pauses for human-in-the-loop approval before executing cluster remediation.

## Tech Stack
- **Orchestration & Durability:** FastAPI, LangGraph, PostgreSQL (`AsyncPostgresSaver`)
- **Hybrid RAG & Context Engineering:** `pgvector` + PostgreSQL Full-Text (`tsvector`) with Reciprocal Rank Fusion (RRF), structured LLM reranking, and token-budget log trimming
- **Caching & Local Cloud Emulation:** Redis Semantic Cache, LocalStack (AWS), Kubernetes (`Kind`/`Minikube`), Ollama (`llama3.1` + `nomic-embed-text`)
- **Frontend (In Progress):** React + TypeScript + Tailwind (Live SSE execution console)

## Current Build Progress
- [x] **Day 1:** Docker infrastructure (`pgvector`, Redis, LocalStack), FastAPI async pool, and LangGraph Postgres checkpointer
- [x] **Day 2:** Alert ingestion API (`POST /api/alerts`) and restart-durable LangGraph threads
- [x] **Day 3:** Hybrid RAG pipeline (`pgvector` + `tsvector` RRF + Llama 3.1 structured reranker)
- [x] **Day 4:** Context-engineering log trimmer (`pytest` verified) and Redis semantic cache
- [ ] **Days 5–10:** Multi-node LangGraph tools, HITL interrupts, SSE streaming, React Ops Console, Langfuse tracing, and Ragas evals

## Local Quick Start
1. Copy `.env.example` to `.env`.
2. Pull local models: `ollama pull llama3.1 && ollama pull nomic-embed-text`
3. Start backing services: `docker compose up -d`
4. Install and run backend:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -e ".[dev]"
   python -m app.rag.ingest
   python .\run.py