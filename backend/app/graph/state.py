import operator
from typing import Annotated, Any, Optional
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
    rca_summary: Optional[str]
    confidence_score: float
    action_type: Optional[str]
    proposed_action: Optional[str]

    # Human-in-the-loop approval & remediation outcome
    human_approved: Optional[bool]
    reviewer_note: Optional[str]
    dry_run: bool
    execution_result: Optional[str]
    remediation_details: Optional[dict[str, Any]]

    # Reducers: append/increment across nodes instead of overwriting
    iteration_count: Annotated[int, operator.add]
    audit_trail: Annotated[list[str], operator.add]