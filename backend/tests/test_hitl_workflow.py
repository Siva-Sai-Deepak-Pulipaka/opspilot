import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.graph.workflow import build_graph


class _FakeHitSemanticCache:
    """Forces a semantic cache hit so unit tests verify HITL routing offline in milliseconds."""

    async def lookup(self, query_text: str) -> dict:
        return {
            "hit": True,
            "similarity_score": 0.96,
            "latency_ms": 4.2,
            "diagnosis": {
                "rca_summary": "Container hit 64Mi memory limit during retry storm.",
                "action_type": "restart_deployment",
                "proposed_action": "kubectl rollout restart deployment/payment-worker -n default",
                "confidence_score": 0.95,
            },
        }


def _sample_state(thread_id: str) -> dict:
    return {
        "thread_id": thread_id,
        "alert_name": "PodCrashLoopBackOff",
        "severity": "critical",
        "service_name": "payment-worker",
        "namespace": "default",
        "summary": "payment-worker exited with code 137",
        "alert_payload": {},
        "status": "INGESTED",
        "iteration_count": 0,
        "audit_trail": [],
    }


@pytest.mark.asyncio
async def test_hitl_pause_and_approve_executes_remediation():
    graph = build_graph(
        checkpointer=MemorySaver(),
        db_pool=None,
        semantic_cache=_FakeHitSemanticCache(),
    )
    config = {"configurable": {"thread_id": "test-approve-1"}}

    # 1. Run graph -> must pause at human_approval_gate
    await graph.ainvoke(_sample_state("test-approve-1"), config=config)
    paused = await graph.aget_state(config)
    assert "human_approval_gate" in paused.next
    assert paused.values["status"] == "AWAITING_APPROVAL"

    # 2. Resume with approval -> must execute remediation and mark RESOLVED
    resumed = await graph.ainvoke(
        Command(resume={"approved": True, "reviewer_note": "LGTM", "dry_run": True}),
        config=config,
    )
    assert resumed["status"] == "RESOLVED"
    assert resumed["human_approved"] is True
    assert "[DRY-RUN]" in resumed["execution_result"]

    finished = await graph.aget_state(config)
    assert finished.next == ()


@pytest.mark.asyncio
async def test_hitl_pause_and_reject_skips_remediation():
    graph = build_graph(
        checkpointer=MemorySaver(),
        db_pool=None,
        semantic_cache=_FakeHitSemanticCache(),
    )
    config = {"configurable": {"thread_id": "test-reject-1"}}

    # 1. Run graph -> must pause at human_approval_gate
    await graph.ainvoke(_sample_state("test-reject-1"), config=config)
    paused = await graph.aget_state(config)
    assert "human_approval_gate" in paused.next

    # 2. Resume with rejection -> must end cleanly with REJECTED and zero remediation
    resumed = await graph.ainvoke(
        Command(resume={"approved": False, "reviewer_note": "Planned maintenance window"}),
        config=config,
    )
    assert resumed["status"] == "REJECTED"
    assert resumed["human_approved"] is False
    assert "No infrastructure changes made" in resumed["execution_result"]
    assert resumed.get("remediation_details") is None