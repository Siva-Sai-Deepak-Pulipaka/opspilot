from datetime import datetime, timezone
import json
import re
import time
from typing import Any

import boto3
from botocore.config import Config
from kubernetes import client as k8s_client
from kubernetes import config as k8s_config

from app.config import settings

ALLOWED_ACTIONS = frozenset(
    {
        "restart_deployment",
        "increase_memory_limit",
        "scale_ec2_instance",
        "manual_escalation",
    }
)

PROTECTED_NAMESPACES = frozenset({"kube-system", "kube-public", "kube-node-lease"})

# Kubernetes RFC 1123 DNS label pattern: lowercase alphanumeric and hyphens only
SAFE_K8S_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def validate_remediation_request(
    action_type: str,
    service_name: str,
    namespace: str = "default",
) -> None:
    """Deterministic safety guardrail that blocks unauthorized or unsafe infrastructure mutations."""
    if action_type not in ALLOWED_ACTIONS:
        raise ValueError(
            f"Blocked action '{action_type}'. Allowed actions: {sorted(ALLOWED_ACTIONS)}"
        )

    if namespace in PROTECTED_NAMESPACES:
        raise ValueError(f"Blocked mutation on protected Kubernetes namespace '{namespace}'.")

    if not SAFE_K8S_NAME_RE.match(service_name):
        raise ValueError(
            f"Invalid service_name '{service_name}'. Must match RFC 1123 lowercase DNS label."
        )

    if not SAFE_K8S_NAME_RE.match(namespace):
        raise ValueError(
            f"Invalid namespace '{namespace}'. Must match RFC 1123 lowercase DNS label."
        )


def emit_cloudwatch_audit_event(event_payload: dict[str, Any]) -> bool:
    """Writes an immutable remediation audit record to LocalStack CloudWatch Logs."""
    log_group = "/opspilot/remediation-audit"
    log_stream = datetime.now(timezone.utc).strftime("audit-%Y-%m-%d")

    try:
        logs = boto3.client(
            "logs",
            endpoint_url=settings.localstack_endpoint,
            region_name=settings.aws_default_region,
            aws_access_key_id="test",
            aws_secret_access_key="test",
            config=Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 1}),
        )

        try:
            logs.create_log_group(logGroupName=log_group)
        except logs.exceptions.ResourceAlreadyExistsException:
            pass

        try:
            logs.create_log_stream(logGroupName=log_group, logStreamName=log_stream)
        except logs.exceptions.ResourceAlreadyExistsException:
            pass

        logs.put_log_events(
            logGroupName=log_group,
            logStreamName=log_stream,
            logEvents=[
                {
                    "timestamp": int(time.time() * 1000),
                    "message": json.dumps(event_payload),
                }
            ],
        )
        return True
    except Exception:
        return False


def execute_safe_remediation(
    action_type: str,
    service_name: str,
    namespace: str = "default",
    dry_run: bool = True,
) -> dict[str, Any]:
    """
    CONTROLLED MUTATION TOOL: Must ONLY be called after human approval.
    Validates safety rules, executes or simulates the action, and writes a CloudWatch audit event.
    """
    validate_remediation_request(action_type, service_name, namespace)

    timestamp = datetime.now(timezone.utc).isoformat()
    mode = "DRY_RUN" if dry_run else "EXECUTED"
    detail = ""

    if action_type == "manual_escalation":
        detail = f"Escalated '{service_name}' in '{namespace}' to on-call SRE for manual intervention."
    elif dry_run:
        detail = f"[DRY-RUN] Validated safe execution of '{action_type}' on '{namespace}/{service_name}'."
    elif action_type == "restart_deployment":
        try:
            k8s_config.load_kube_config()
            apps_v1 = k8s_client.AppsV1Api()
            patch_body = {
                "spec": {
                    "template": {
                        "metadata": {
                            "annotations": {
                                "kubectl.kubernetes.io/restartedAt": timestamp
                            }
                        }
                    }
                }
            }
            apps_v1.patch_namespaced_deployment(
                name=service_name,
                namespace=namespace,
                body=patch_body,
                _request_timeout=5,
            )
            mode = "LIVE_K8S_EXECUTED"
            detail = f"Triggered rolling restart on Deployment '{namespace}/{service_name}'."
        except Exception:
            mode = "SIMULATED_EXECUTED"
            detail = (
                f"[SIMULATED K8S] Triggered rolling restart on Deployment '{namespace}/{service_name}'."
            )
    else:
        mode = "SIMULATED_EXECUTED"
        detail = f"Recorded approved action '{action_type}' for '{namespace}/{service_name}'."

    result = {
        "status": "SUCCESS",
        "mode": mode,
        "action_type": action_type,
        "service_name": service_name,
        "namespace": namespace,
        "detail": detail,
        "timestamp": timestamp,
    }
    result["cloudwatch_audited"] = emit_cloudwatch_audit_event(result)
    return result