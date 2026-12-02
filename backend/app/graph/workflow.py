import asyncio
from datetime import datetime, timezone
from typing import Literal

from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from app.config import settings
from app.graph.state import IncidentState
from app.observability.cache import SemanticCache
from app.rag.context_trimmer import trim_logs
from app.rag.retriever import hybrid_search
from app.tools.diagnostics import (
    check_aws_localstack_health,
    describe_k8s_pod_status,
    get_k8s_pod_logs,
)
from app.tools.remediation import execute_safe_remediation


class DiagnosisPlan(BaseModel):
    rca_summary: str = Field(
        ...,
        description="Concise 2-3 sentence root cause analysis grounded strictly in the logs and runbooks.",
    )
    confidence_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence from 0.0 to 1.0 based on evidence quality.",
    )
    action_type: Literal[
        "restart_deployment",
        "increase_memory_limit",
        "scale_ec2_instance",
        "manual_escalation",
    ] = Field(..., description="Safest allowlisted remediation category.")
    proposed_action: str = Field(
        ...,
        description="Exact human-readable command or remediation step for the SRE to approve.",
    )


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%SZ")


def _build_alert_signature(state: IncidentState) -> str:
    return (
        f"{state.get('alert_name', '')} on {state.get('service_name', '')} "
        f"in {state.get('namespace', 'default')}: {state.get('summary', '')}"
    ).strip()


def build_graph(
    checkpointer,
    db_pool: AsyncConnectionPool | None,
    semantic_cache: SemanticCache,
):
    """Compiles the 7-node OpsPilot StateGraph with HITL interrupt and Postgres checkpointing."""

    async def ingest_alert_node(state: IncidentState) -> dict:
        alert_name = state.get("alert_name", "UnknownAlert")
        service = state.get("service_name", "unknown-service")
        namespace = state.get("namespace", "default")
        return {
            "status": "INVESTIGATING",
            "audit_trail": [
                f"[{_utc_now()}] Ingested '{alert_name}' for '{service}' (namespace={namespace})."
            ],
        }

    async def check_semantic_cache_node(state: IncidentState) -> dict:
        signature = _build_alert_signature(state)
        lookup = await semantic_cache.lookup(signature)

        if lookup["hit"] and lookup["diagnosis"]:
            diag = lookup["diagnosis"]
            score = lookup["similarity_score"]
            return {
                "cache_hit": True,
                "cache_similarity": score,
                "status": "AWAITING_APPROVAL",
                "rca_summary": diag.get("rca_summary"),
                "action_type": diag.get("action_type", "restart_deployment"),
                "proposed_action": diag.get("proposed_action"),
                "confidence_score": float(diag.get("confidence_score", 0.9)),
                "audit_trail": [
                    f"[{_utc_now()}] Semantic Cache HIT (similarity={score}, {lookup['latency_ms']}ms). "
                    "Skipped LLM diagnosis; routing to human approval gate."
                ],
            }

        return {
            "cache_hit": False,
            "cache_similarity": lookup["similarity_score"],
            "audit_trail": [
                f"[{_utc_now()}] Semantic Cache MISS (best={lookup['similarity_score']}). Starting live diagnostics."
            ],
        }

    def route_after_cache(state: IncidentState) -> str:
        """Cache hits skip diagnostics/LLM but still require human approval before remediation."""
        return "human_approval_gate" if state.get("cache_hit") else "gather_diagnostics"

    async def gather_diagnostics_node(state: IncidentState) -> dict:
        service = state.get("service_name", "payment-worker")
        namespace = state.get("namespace", "default")

        pod_status, log_bundle, aws_status = await asyncio.gather(
            asyncio.to_thread(describe_k8s_pod_status, service, namespace),
            asyncio.to_thread(get_k8s_pod_logs, service, namespace),
            asyncio.to_thread(check_aws_localstack_health, service),
        )

        trim_result = trim_logs(log_bundle["raw_logs"], max_tokens=250)

        return {
            "pod_status": pod_status,
            "aws_status": aws_status,
            "logs_retrieved": trim_result.cleaned_logs.splitlines(),
            "log_compression_pct": trim_result.compression_pct,
            "audit_trail": [
                (
                    f"[{_utc_now()}] Diagnostics ({pod_status['mode']}, {aws_status['mode']}): "
                    f"pod={pod_status.get('reason')}, logs trimmed {trim_result.original_line_count} -> "
                    f"{trim_result.kept_line_count} lines ({trim_result.compression_pct}% saved)."
                )
            ],
        }

    async def retrieve_runbooks_node(state: IncidentState) -> dict:
        trimmed_log_snippet = " ".join(state.get("logs_retrieved", [])[-3:])
        rag_query = f"{_build_alert_signature(state)} {trimmed_log_snippet}".strip()

        matches = await hybrid_search(
            pool=db_pool,
            query=rag_query,
            top_k=3,
            use_reranker=True,
        )

        formatted_runbooks = [
            f"[{m['section_title']} | rerank={m.get('rerank_score')}]\n{m['content']}"
            for m in matches
        ]
        top_title = matches[0]["section_title"] if matches else "None"

        return {
            "runbook_context": formatted_runbooks,
            "audit_trail": [
                f"[{_utc_now()}] Hybrid RAG retrieved {len(matches)} runbook sections (top: '{top_title}')."
            ],
        }

    async def diagnose_and_plan_node(state: IncidentState) -> dict:
        service = state.get("service_name", "payment-worker")
        namespace = state.get("namespace", "default")
        pod_status = state.get("pod_status", {})
        aws_status = state.get("aws_status", {})
        logs_text = "\n".join(state.get("logs_retrieved", []))
        runbooks_text = "\n\n---\n\n".join(state.get("runbook_context", []))

        prompt = (
            "You are a Senior Site Reliability Engineer (SRE) diagnosing a live production incident.\n"
            "Use ONLY the diagnostic telemetry and SRE runbooks provided below.\n\n"
            f"Alert: {state.get('alert_name')} (severity={state.get('severity')})\n"
            f"Service: {service} | Namespace: {namespace}\n"
            f"Summary: {state.get('summary')}\n"
            f"Pod Status: {pod_status}\n"
            f"AWS/LocalStack Status: {aws_status}\n\n"
            f"Trimmed Container Logs:\n{logs_text}\n\n"
            f"Relevant SRE Runbooks:\n{runbooks_text}\n\n"
            "Provide a grounded root cause analysis, confidence score, allowlisted action_type, "
            "and exact proposed_action for human approval."
        )

        try:
            llm = ChatOllama(
                model=settings.ollama_chat_model,
                base_url=settings.ollama_base_url,
                temperature=0,
            ).with_structured_output(DiagnosisPlan)

            plan: DiagnosisPlan = await llm.ainvoke(prompt)
            rca_summary = plan.rca_summary
            confidence = round(plan.confidence_score, 2)
            action_type = plan.action_type
            proposed_action = plan.proposed_action
        except Exception as exc:
            rca_summary = (
                f"Automated diagnosis fallback ({exc.__class__.__name__}): "
                f"{service} reported {pod_status.get('reason', 'container errors')}."
            )
            confidence = 0.5
            action_type = "manual_escalation"
            proposed_action = f"kubectl describe pod -l app={service} -n {namespace}"

        signature = _build_alert_signature(state)
        await semantic_cache.store(
            query_text=signature,
            diagnosis_payload={
                "rca_summary": rca_summary,
                "action_type": action_type,
                "proposed_action": proposed_action,
                "confidence_score": confidence,
            },
        )

        return {
            "status": "AWAITING_APPROVAL",
            "rca_summary": rca_summary,
            "confidence_score": confidence,
            "action_type": action_type,
            "proposed_action": proposed_action,
            "iteration_count": 1,
            "audit_trail": [
                (
                    f"[{_utc_now()}] Llama 3.1 synthesized RCA (confidence={confidence}, "
                    f"action={action_type}) and cached diagnosis in Redis. Ready for human approval."
                )
            ],
        }

    async def human_approval_gate_node(state: IncidentState) -> dict:
        """
        HITL Gate: Pauses the LangGraph thread in PostgreSQL until an SRE submits
        Approve or Reject via POST /api/incidents/{thread_id}/decision.
        """
        decision = interrupt(
            {
                "thread_id": state.get("thread_id"),
                "service_name": state.get("service_name"),
                "namespace": state.get("namespace", "default"),
                "action_type": state.get("action_type"),
                "proposed_action": state.get("proposed_action"),
                "rca_summary": state.get("rca_summary"),
                "confidence_score": state.get("confidence_score"),
                "message": "Review the RCA and approve or reject remediation to resume this thread.",
            }
        )

        approved = bool(decision.get("approved", False))
        reviewer_note = str(decision.get("reviewer_note", "")).strip()
        dry_run = bool(decision.get("dry_run", True))

        if approved:
            return {
                "human_approved": True,
                "reviewer_note": reviewer_note,
                "dry_run": dry_run,
                "status": "EXECUTING",
                "audit_trail": [
                    f"[{_utc_now()}] Human APPROVED action '{state.get('action_type')}' "
                    f"(dry_run={dry_run}). Note: {reviewer_note or 'None'}"
                ],
            }

        return {
            "human_approved": False,
            "reviewer_note": reviewer_note,
            "dry_run": dry_run,
            "status": "REJECTED",
            "execution_result": "Remediation rejected by human operator. No infrastructure changes made.",
            "audit_trail": [
                f"[{_utc_now()}] Human REJECTED proposed action. Note: {reviewer_note or 'None'}"
            ],
        }

    def route_after_approval(state: IncidentState) -> str:
        """Executes remediation ONLY when human_approved is explicitly True."""
        return "execute_remediation" if state.get("human_approved") else END

    async def execute_remediation_node(state: IncidentState) -> dict:
        """Runs the guardrailed remediation tool off the event loop and audits to CloudWatch."""
        action_type = state.get("action_type") or "manual_escalation"
        service = state.get("service_name", "payment-worker")
        namespace = state.get("namespace", "default")
        dry_run = bool(state.get("dry_run", True))

        try:
            outcome = await asyncio.to_thread(
                execute_safe_remediation,
                action_type=action_type,
                service_name=service,
                namespace=namespace,
                dry_run=dry_run,
            )
            return {
                "status": "RESOLVED",
                "execution_result": outcome["detail"],
                "remediation_details": outcome,
                "audit_trail": [
                    f"[{_utc_now()}] Remediation {outcome['mode']}: {outcome['detail']} "
                    f"(cloudwatch_audited={outcome['cloudwatch_audited']})."
                ],
            }
        except Exception as exc:
            return {
                "status": "EXECUTION_FAILED",
                "execution_result": f"Guardrail or execution error: {exc}",
                "remediation_details": {"status": "FAILED", "error": str(exc)},
                "audit_trail": [
                    f"[{_utc_now()}] Remediation BLOCKED/FAILED: {exc}"
                ],
            }

    workflow = StateGraph(IncidentState)

    workflow.add_node("ingest_alert", ingest_alert_node)
    workflow.add_node("check_semantic_cache", check_semantic_cache_node)
    workflow.add_node("gather_diagnostics", gather_diagnostics_node)
    workflow.add_node("retrieve_runbooks", retrieve_runbooks_node)
    workflow.add_node("diagnose_and_plan", diagnose_and_plan_node)
    workflow.add_node("human_approval_gate", human_approval_gate_node)
    workflow.add_node("execute_remediation", execute_remediation_node)

    workflow.add_edge(START, "ingest_alert")
    workflow.add_edge("ingest_alert", "check_semantic_cache")
    workflow.add_conditional_edges(
        "check_semantic_cache",
        route_after_cache,
        {
            "human_approval_gate": "human_approval_gate",
            "gather_diagnostics": "gather_diagnostics",
        },
    )
    workflow.add_edge("gather_diagnostics", "retrieve_runbooks")
    workflow.add_edge("retrieve_runbooks", "diagnose_and_plan")
    workflow.add_edge("diagnose_and_plan", "human_approval_gate")
    workflow.add_conditional_edges(
        "human_approval_gate",
        route_after_approval,
        {
            "execute_remediation": "execute_remediation",
            END: END,
        },
    )
    workflow.add_edge("execute_remediation", END)

    return workflow.compile(checkpointer=checkpointer)