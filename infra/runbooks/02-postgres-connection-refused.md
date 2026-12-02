# Upstream PostgreSQL ConnectionRefusedError Runbook

## Symptoms and Detection
- Application logs emit `ConnectionRefusedError: Failed to connect to upstream settlement-db:5432` or `psycopg.OperationalError`.
- Downstream workers enter retry loops and spike memory consumption.

## Root Cause Analysis
Port 5432 is actively rejecting TCP handshakes. Either the PostgreSQL pod/instance is restarting, `max_connections` has been exhausted by leaked connection pools, or a NetworkPolicy/SecurityGroup is blocking traffic on port 5432.

## Remediation Steps
1. Check database readiness using `pg_isready -h <db-host> -p 5432`.
2. Inspect active connection counts via `SELECT count(*) FROM pg_stat_activity;`.
3. Restart stateless worker deployments after database recovery so stale connection pools re-initialize cleanly.