# Kubernetes ImagePullBackOff & ErrImagePull Runbook

## Symptoms and Detection
- Newly deployed pod remains stuck in `Pending` or `Waiting` with reason `ErrImagePull` or `ImagePullBackOff`.
- `kubectl describe pod` events show `Failed to pull image` or `unauthorized: authentication required`.

## Root Cause Analysis
Kubernetes cannot download the container image from the container registry because the image tag does not exist, the registry URL has a typo, or the namespace lacks a valid `imagePullSecrets` credential.

## Remediation Steps
1. Inspect exact pull error message with `kubectl describe pod <pod-name> -n <namespace>`.
2. Verify the image name and tag exist in the container registry.
3. Confirm `imagePullSecrets` is attached to the pod spec or default ServiceAccount and roll back to the previous healthy deployment revision if needed (`kubectl rollout undo deployment/<deployment-name>`).