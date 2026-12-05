import operator
from typing import Annotated, Any

from typing_extensions import TypedDict


class IncidentState(TypedDict, total=False):
    # Alert identity & metadata
    thread_id: str
    alert_name: str
    severity: str
    service_name: str
    namespace: str
    summary: str
    alert_payload: dict[str, Any]

    # Workflow tracking & semantic cache telemetry
    status: str
    cache_hit: bool
    cache_similarity: float

    # Read-only diagnostic outputs
    pod_status: dict[str, Any]
    aws_status: dict[str, Any]
    logs_retrieved: list[str]
    log_compression_pct: float
    runbook_context: list[str]

    # Structured LLM diagnosis & remediation plan
    rca_summary: str | None
    confidence_score: float
    action_type: str | None
    proposed_action: str | None

    # Human-in-the-loop approval & remediation outcome
    human_approved: bool | None
    reviewer_note: str | None
    dry_run: bool
    execution_result: str | None
    remediation_details: dict[str, Any] | None

    # Reducers: append/increment across nodes instead of overwriting
    iteration_count: Annotated[int, operator.add]
    audit_trail: Annotated[list[str], operator.add]