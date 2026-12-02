import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api", tags=["Incidents & Alerts"])


class AlertCreateRequest(BaseModel):
    alert_name: str = Field(..., examples=["PodCrashLoopBackOff"])
    severity: str = Field(default="critical", examples=["critical", "warning"])
    service_name: str = Field(default="payment-worker", examples=["payment-worker"])
    namespace: str = Field(default="default", examples=["default"])
    summary: str = Field(
        default="Pod payment-worker is restarting repeatedly with ExitCode 137.",
        examples=["Container exceeded memory limit and crashed."],
    )
    labels: dict[str, str] = Field(default_factory=dict)


@router.post("/alerts", status_code=201)
async def ingest_alert(alert: AlertCreateRequest, request: Request) -> dict[str, Any]:
    """Receives an alert, registers an incident, and initializes a persistent LangGraph thread."""
    pool = request.app.state.db_pool
    graph = request.app.state.graph

    thread_id = f"inc-{uuid.uuid4().hex[:8]}"
    payload_dict = alert.model_dump()

    # 1. Register incident in the fast PostgreSQL app table
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO incidents (thread_id, alert_name, severity, service_name, namespace, status, payload)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    thread_id,
                    alert.alert_name,
                    alert.severity,
                    alert.service_name,
                    alert.namespace,
                    "INGESTED",
                    Jsonb(payload_dict),
                ),
            )

    # 2. Run the LangGraph workflow tied to this exact thread_id
    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {
        "thread_id": thread_id,
        "alert_name": alert.alert_name,
        "severity": alert.severity,
        "service_name": alert.service_name,
        "namespace": alert.namespace,
        "summary": alert.summary,
        "alert_payload": payload_dict,
        "status": "INGESTED",
        "iteration_count": 0,
        "audit_trail": [],
    }
    result = await graph.ainvoke(initial_state, config=config)

    # 3. Sync the updated status back to the incidents table
    new_status = result.get("status", "TRIAGE_PENDING")
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE incidents
                SET status = %s, updated_at = NOW()
                WHERE thread_id = %s
                """,
                (new_status, thread_id),
            )

    # 4. Read back the saved checkpoint ID from PostgreSQL
    snapshot = await graph.aget_state(config)
    checkpoint_id = snapshot.config.get("configurable", {}).get("checkpoint_id")

    return {
        "thread_id": thread_id,
        "status": new_status,
        "cache_hit": result.get("cache_hit", False),
        "cache_similarity": result.get("cache_similarity", 0.0),
        "log_compression_pct": result.get("log_compression_pct"),
        "rca_summary": result.get("rca_summary"),
        "confidence_score": result.get("confidence_score"),
        "action_type": result.get("action_type"),
        "proposed_action": result.get("proposed_action"),
        "checkpoint_id": checkpoint_id,
        "audit_trail": result.get("audit_trail", []),
    }


@router.get("/incidents")
async def list_incidents(request: Request) -> list[dict[str, Any]]:
    """Lists all recorded incidents from PostgreSQL, newest first."""
    pool = request.app.state.db_pool

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT thread_id, alert_name, severity, service_name, namespace, status, created_at, updated_at
                FROM incidents
                ORDER BY created_at DESC
                LIMIT 50;
                """
            )
            rows = await cur.fetchall()

    return rows


@router.get("/incidents/{thread_id}")
async def get_incident_detail(thread_id: str, request: Request) -> dict[str, Any]:
    """Returns both the Postgres incident record and its durable LangGraph checkpoint state."""
    pool = request.app.state.db_pool
    graph = request.app.state.graph

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT * FROM incidents WHERE thread_id = %s;",
                (thread_id,),
            )
            incident = await cur.fetchone()

    if not incident:
        raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")

    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await graph.aget_state(config)
    checkpoint_id = snapshot.config.get("configurable", {}).get("checkpoint_id")

    return {
        "incident": incident,
        "checkpoint_id": checkpoint_id,
        "graph_state": snapshot.values,
    }