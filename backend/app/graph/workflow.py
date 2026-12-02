from datetime import datetime, timezone
from langgraph.graph import END, START, StateGraph

from app.graph.state import IncidentState


async def ingest_alert_node(state: IncidentState) -> dict:
    """First node in the workflow: records ingestion and marks incident ready for triage."""
    timestamp = datetime.now(timezone.utc).isoformat()
    alert_name = state.get("alert_name", "UnknownAlert")
    service = state.get("service_name", "unknown-service")
    namespace = state.get("namespace", "default")

    return {
        "status": "TRIAGE_PENDING",
        "audit_trail": [
            f"[{timestamp}] Ingested alert '{alert_name}' for '{service}' in namespace '{namespace}'."
        ],
    }


def build_graph(checkpointer):
    """Compiles the LangGraph StateGraph with durable PostgreSQL checkpointing."""
    workflow = StateGraph(IncidentState)

    workflow.add_node("ingest_alert", ingest_alert_node)
    workflow.add_edge(START, "ingest_alert")
    workflow.add_edge("ingest_alert", END)

    return workflow.compile(checkpointer=checkpointer)