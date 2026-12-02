# Kubernetes Pod CrashLoopBackOff & OOMKilled Runbook

## Symptoms and Detection
- Pod status cycles between `Running`, `Error`, and `CrashLoopBackOff`.
- `kubectl describe pod` shows `Last State: Terminated`, `Reason: OOMKilled`, or `Exit Code: 137`.
- Application logs show heap exhaustion, retry storms, or sudden termination without graceful shutdown.

## Root Cause Analysis
ExitCode 137 indicates the Linux kernel Out-Of-Memory (OOM) killer terminated the container because its memory usage exceeded `resources.limits.memory`. Common triggers include upstream database retry storms buffering requests in RAM or undersized container memory limits (e.g., 64Mi for JVM/Python workers).

## Remediation Steps
1. Verify pod termination reason using `kubectl describe pod <pod-name> -n <namespace>`.
2. Check previous container logs with `kubectl logs <pod-name> -n <namespace> --previous`.
3. If caused by a transient retry storm after an upstream dependency recovered, trigger a rolling restart: `kubectl rollout restart deployment/<deployment-name> -n <namespace>`.
4. If memory limit is chronically undersized, increase `resources.limits.memory` in the deployment manifest and redeploy.