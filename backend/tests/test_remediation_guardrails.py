import pytest

from app.tools.remediation import execute_safe_remediation, validate_remediation_request


def test_blocks_protected_kube_system_namespace():
    with pytest.raises(ValueError, match="protected Kubernetes namespace"):
        validate_remediation_request("restart_deployment", "coredns", "kube-system")


def test_blocks_shell_injection_in_service_name():
    with pytest.raises(ValueError, match="Invalid service_name"):
        validate_remediation_request("restart_deployment", "payment-worker; rm -rf /", "default")


def test_blocks_unlisted_destructive_action():
    with pytest.raises(ValueError, match="Blocked action"):
        validate_remediation_request("delete_cluster", "payment-worker", "default")


def test_allows_safe_dry_run_remediation():
    result = execute_safe_remediation(
        action_type="restart_deployment",
        service_name="payment-worker",
        namespace="default",
        dry_run=True,
    )
    assert result["status"] == "SUCCESS"
    assert result["mode"] == "DRY_RUN"
    assert "payment-worker" in result["detail"]