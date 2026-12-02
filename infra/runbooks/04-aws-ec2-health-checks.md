# AWS EC2 Instance Status Check Failure Runbook

## Symptoms and Detection
- CloudWatch alarm `StatusCheckFailed_Instance` or `StatusCheckFailed_System` triggers.
- EC2 instance state shows `running` but `2/2 checks passed` fails, or SSH/SSM connections time out.

## Root Cause Analysis
`StatusCheckFailed_System` indicates underlying AWS hypervisor or host hardware issues. `StatusCheckFailed_Instance` indicates OS-level kernel panic, full root disk, or `t3.micro` CPU credit exhaustion under sustained load.

## Remediation Steps
1. Query EC2 instance status via `aws ec2 describe-instance-status --instance-ids <instance-id>`.
2. For `StatusCheckFailed_System`, stop and start (not just reboot) the EC2 instance to migrate it to healthy underlying hardware.
3. For `StatusCheckFailed_Instance` caused by CPU credit starvation on burstable `t3` instances, enable T3 Unlimited or scale instance type to `t3.small`.