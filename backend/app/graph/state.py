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

    # Workflow tracking
    status: str

    # Investigation & remediation fields (populated on Days 3-5)
    logs_retrieved: list[str]
    runbook_context: list[str]
    rca_summary: Optional[str]
    proposed_action: Optional[str]
    human_approved: Optional[bool]
    execution_result: Optional[str]

    # Reducers: append/increment across nodes instead of overwriting
    iteration_count: Annotated[int, operator.add]
    audit_trail: Annotated[list[str], operator.add]