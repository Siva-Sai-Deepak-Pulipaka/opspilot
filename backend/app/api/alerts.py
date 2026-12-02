import json
import uuid
from typing import Any, AsyncGenerator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.types import Command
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


class ApprovalDecisionRequest(BaseModel):
    approved: bool = Field(..., description="True to execute remediation, False to reject")
    reviewer_note: str = Field(
        default="",
        examples=["Verified OOMKilled logs and DB recovery; safe to restart worker."],
    )
    dry_run: bool = Field(
        default=True,
        description="True runs a safe dry-run with CloudWatch audit; False triggers live K8s patch.",
    )


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    """Formats a single Server-Sent Event frame."""
    return f"event: {event_name}\ndata: {json.dumps(data, default=str)}\n\n"


def _extract_pending_interrupt(snapshot) -> dict[str, Any] | None:
    """Reads the active interrupt payload from a paused LangGraph StateSnapshot."""
    for task in getattr(snapshot, "tasks", ()) or ():
        interrupts = getattr(task, "interrupts", ()) or ()
        if interrupts:
            val = getattr(interrupts[0], "value", interrupts[0])
            return val if isinstance(val, dict) else {"value": val}
    return None


def _build_initial_state(thread_id: str, alert: AlertCreateRequest, payload_dict: dict[str, Any]) -> dict[str, Any]:
    return {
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


async def _register_incident(pool, thread_id: str, alert: AlertCreateRequest, payload_dict: dict[str, Any]) -> None:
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


async def _update_incident_status(pool, thread_id: str, status: str) -> None:
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                UPDATE incidents
                SET status = %s, updated_at = NOW()
                WHERE thread_id = %s
                """,
                (status, thread_id),
            )


@router.post("/alerts", status_code=201)
async def ingest_alert(alert: AlertCreateRequest, request: Request) -> dict[str, Any]:
    """Ingests an alert, runs triage until the HITL interrupt gate, and returns the paused plan."""
    pool = request.app.state.db_pool
    graph = request.app.state.graph

    thread_id = f"inc-{uuid.uuid4().hex[:8]}"
    payload_dict = alert.model_dump()
    await _register_incident(pool, thread_id, alert, payload_dict)

    config = {"configurable": {"thread_id": thread_id}}
    initial_state = _build_initial_state(thread_id, alert, payload_dict)
    result = await graph.ainvoke(initial_state, config=config)

    snapshot = await graph.aget_state(config)
    awaiting_approval = "human_approval_gate" in (snapshot.next or ())
    new_status = "AWAITING_APPROVAL" if awaiting_approval else result.get("status", "UNKNOWN")
    await _update_incident_status(pool, thread_id, new_status)

    checkpoint_id = snapshot.config.get("configurable", {}).get("checkpoint_id")

    return {
        "thread_id": thread_id,
        "status": new_status,
        "awaiting_approval": awaiting_approval,
        "pending_interrupt": _extract_pending_interrupt(snapshot),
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


@router.post("/alerts/stream")
async def stream_alert_triage(alert: AlertCreateRequest, request: Request) -> StreamingResponse:
    """Streams live LangGraph node progress via Server-Sent Events (SSE) until HITL approval pause."""
    pool = request.app.state.db_pool
    graph = request.app.state.graph

    thread_id = f"inc-{uuid.uuid4().hex[:8]}"
    payload_dict = alert.model_dump()
    await _register_incident(pool, thread_id, alert, payload_dict)

    config = {"configurable": {"thread_id": thread_id}}
    initial_state = _build_initial_state(thread_id, alert, payload_dict)

    async def event_generator() -> AsyncGenerator[str, None]:
        yield _format_sse(
            "incident_created",
            {
                "thread_id": thread_id,
                "alert_name": alert.alert_name,
                "service_name": alert.service_name,
                "namespace": alert.namespace,
            },
        )

        try:
            async for chunk in graph.astream(initial_state, config=config, stream_mode="updates"):
                if "__interrupt__" in chunk:
                    raw_interrupts = chunk["__interrupt__"]
                    interrupt_payload = (
                        getattr(raw_interrupts[0], "value", raw_interrupts[0])
                        if raw_interrupts
                        else {}
                    )
                    yield _format_sse(
                        "awaiting_approval",
                        {
                            "thread_id": thread_id,
                            "status": "AWAITING_APPROVAL",
                            "interrupt": interrupt_payload,
                        },
                    )
                    continue

                for node_name, node_output in chunk.items():
                    if not isinstance(node_output, dict):
                        continue
                    yield _format_sse(
                        "node_update",
                        {
                            "thread_id": thread_id,
                            "node": node_name,
                            "status": node_output.get("status"),
                            "cache_hit": node_output.get("cache_hit"),
                            "log_compression_pct": node_output.get("log_compression_pct"),
                            "rca_summary": node_output.get("rca_summary"),
                            "action_type": node_output.get("action_type"),
                            "proposed_action": node_output.get("proposed_action"),
                            "audit_entries": node_output.get("audit_trail", []),
                        },
                    )

            snapshot = await graph.aget_state(config)
            awaiting_approval = "human_approval_gate" in (snapshot.next or ())
            final_status = (
                "AWAITING_APPROVAL"
                if awaiting_approval
                else snapshot.values.get("status", "UNKNOWN")
            )
            await _update_incident_status(pool, thread_id, final_status)

            yield _format_sse(
                "stream_end",
                {
                    "thread_id": thread_id,
                    "status": final_status,
                    "awaiting_approval": awaiting_approval,
                },
            )
        except Exception as exc:
            await _update_incident_status(pool, thread_id, "FAILED")
            yield _format_sse("error", {"thread_id": thread_id, "detail": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/incidents/{thread_id}/decision")
async def submit_approval_decision(
    thread_id: str,
    decision: ApprovalDecisionRequest,
    request: Request,
) -> dict[str, Any]:
    """Resumes a paused LangGraph incident thread from PostgreSQL with an Approve or Reject decision."""
    pool = request.app.state.db_pool
    graph = request.app.state.graph

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT thread_id, status FROM incidents WHERE thread_id = %s;",
                (thread_id,),
            )
            incident = await cur.fetchone()

    if not incident:
        raise HTTPException(status_code=404, detail=f"Incident '{thread_id}' not found.")

    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await graph.aget_state(config)
    next_nodes = snapshot.next or ()

    if "human_approval_gate" not in next_nodes:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Incident '{thread_id}' is not paused at human_approval_gate "
                f"(current status={incident['status']}, next={list(next_nodes)})."
            ),
        )

    # Wake up the paused LangGraph thread via Command(resume=...)
    result = await graph.ainvoke(
        Command(resume=decision.model_dump()),
        config=config,
    )

    final_status = result.get("status", "RESOLVED" if decision.approved else "REJECTED")
    await _update_incident_status(pool, thread_id, final_status)

    updated_snapshot = await graph.aget_state(config)
    checkpoint_id = updated_snapshot.config.get("configurable", {}).get("checkpoint_id")

    return {
        "thread_id": thread_id,
        "status": final_status,
        "human_approved": result.get("human_approved"),
        "reviewer_note": result.get("reviewer_note"),
        "execution_result": result.get("execution_result"),
        "remediation_details": result.get("remediation_details"),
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
    """Returns the Postgres incident record, HITL pause status, and full LangGraph state."""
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
    next_nodes = list(snapshot.next or ())

    return {
        "incident": incident,
        "checkpoint_id": checkpoint_id,
        "awaiting_approval": "human_approval_gate" in next_nodes,
        "next_nodes": next_nodes,
        "pending_interrupt": _extract_pending_interrupt(snapshot),
        "graph_state": snapshot.values,
    }