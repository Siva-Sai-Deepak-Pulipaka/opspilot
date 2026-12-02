from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.config import Config
from kubernetes import client as k8s_client
from kubernetes import config as k8s_config

from app.config import settings


def _load_k8s_core_api() -> k8s_client.CoreV1Api | None:
    """Attempts to connect to a local Kubernetes cluster; returns None if unavailable."""
    try:
        k8s_config.load_kube_config()
        return k8s_client.CoreV1Api()
    except Exception:
        return None


def describe_k8s_pod_status(service_name: str, namespace: str = "default") -> dict[str, Any]:
    """READ-ONLY: Fetches pod phase, restart count, and last termination reason."""
    v1 = _load_k8s_core_api()
    if v1 is not None:
        try:
            pods = v1.list_namespaced_pod(
                namespace=namespace,
                label_selector=f"app={service_name}",
                _request_timeout=3,
            )
            if pods.items:
                pod = pods.items[0]
                statuses = pod.status.container_statuses or []
                restarts = sum(cs.restart_count for cs in statuses)
                reason = pod.status.phase or "Unknown"
                exit_code = None

                if statuses:
                    state = statuses[0].state
                    last_state = statuses[0].last_state
                    if state and state.waiting and state.waiting.reason:
                        reason = state.waiting.reason
                    if last_state and last_state.terminated:
                        exit_code = last_state.terminated.exit_code
                        if last_state.terminated.reason:
                            reason = f"{reason} ({last_state.terminated.reason})"

                return {
                    "mode": "LIVE_K8S",
                    "pod_name": pod.metadata.name,
                    "namespace": namespace,
                    "phase": pod.status.phase,
                    "reason": reason,
                    "restart_count": restarts,
                    "last_exit_code": exit_code,
                }
        except Exception:
            pass

    # Clean simulated fallback matching infra/k8s/broken-app.yaml when no K8s cluster is active
    return {
        "mode": "SIMULATED_K8S",
        "pod_name": f"{service_name}-7d9f8c6b4-x2k9p",
        "namespace": namespace,
        "phase": "Running",
        "reason": "CrashLoopBackOff (OOMKilled)",
        "restart_count": 5,
        "last_exit_code": 137,
        "memory_limit": "64Mi",
    }


def get_k8s_pod_logs(
    service_name: str,
    namespace: str = "default",
    tail_lines: int = 80,
) -> dict[str, Any]:
    """READ-ONLY: Retrieves recent container logs from K8s or generates realistic simulated logs."""
    v1 = _load_k8s_core_api()
    if v1 is not None:
        try:
            pods = v1.list_namespaced_pod(
                namespace=namespace,
                label_selector=f"app={service_name}",
                _request_timeout=3,
            )
            if pods.items:
                pod_name = pods.items[0].metadata.name
                try:
                    raw = v1.read_namespaced_pod_log(
                        name=pod_name,
                        namespace=namespace,
                        tail_lines=tail_lines,
                        previous=True,
                        _request_timeout=3,
                    )
                except Exception:
                    raw = v1.read_namespaced_pod_log(
                        name=pod_name,
                        namespace=namespace,
                        tail_lines=tail_lines,
                        _request_timeout=3,
                    )
                return {"mode": "LIVE_K8S", "pod_name": pod_name, "raw_logs": raw}
        except Exception:
            pass

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    noise = [f"{now} INFO GET /health 200 OK req_id=probe{i}" for i in range(30)]
    retries = [
        f"{now} ERROR ConnectionRefusedError: Failed to connect to upstream settlement-db:5432 req_id=retry{i}"
        for i in range(15)
    ]
    crash = [
        f"{now} INFO Starting {service_name} v2.4.1",
        f"{now} WARN Redis pool latency spike detected: 840ms",
        f"{now} FATAL ExitCode 137 / OOMKilled: heap threshold exceeded (limit 64Mi) during retry storm. Crashing worker.",
    ]
    return {
        "mode": "SIMULATED_K8S",
        "pod_name": f"{service_name}-7d9f8c6b4-x2k9p",
        "raw_logs": "\n".join(noise + retries + crash),
    }


def check_aws_localstack_health(service_name: str) -> dict[str, Any]:
    """READ-ONLY: Queries LocalStack (EC2 + CloudWatch Logs) for cloud infrastructure context."""
    boto_cfg = Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 1})
    creds = {
        "endpoint_url": settings.localstack_endpoint,
        "region_name": settings.aws_default_region,
        "aws_access_key_id": "test",
        "aws_secret_access_key": "test",
        "config": boto_cfg,
    }

    try:
        ec2 = boto3.client("ec2", **creds)
        logs = boto3.client("logs", **creds)

        reservations = ec2.describe_instances().get("Reservations", [])
        instances = [
            {
                "instance_id": inst.get("InstanceId"),
                "state": inst.get("State", {}).get("Name"),
                "instance_type": inst.get("InstanceType"),
            }
            for res in reservations
            for inst in res.get("Instances", [])
        ]

        log_groups = [
            lg.get("logGroupName")
            for lg in logs.describe_log_groups(limit=10).get("logGroups", [])
        ]

        return {
            "mode": "LIVE_LOCALSTACK",
            "connected": True,
            "service_checked": service_name,
            "ec2_instance_count": len(instances),
            "ec2_instances": instances[:5],
            "cloudwatch_log_groups": log_groups,
        }
    except Exception as exc:
        return {
            "mode": "LOCALSTACK_UNAVAILABLE",
            "connected": False,
            "error": str(exc),
        }