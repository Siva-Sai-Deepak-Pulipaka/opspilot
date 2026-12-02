# Redis Pool Latency & Memory Eviction Runbook

## Symptoms and Detection
- Logs report `Redis pool latency spike detected` exceeding 500ms or `OOM command not allowed when used memory > 'maxmemory'`.
- Semantic cache hit rates drop sharply and API p99 latency degrades.

## Root Cause Analysis
Redis is single-threaded; slow `KEYS *` scans, large payload serialization, or hitting `maxmemory` with a `noeviction` policy stalls all concurrent client connections.

## Remediation Steps
1. Inspect Redis memory and latency stats via `redis-cli INFO memory` and `redis-cli SLOWLOG GET 10`.
2. Ensure `maxmemory-policy` is set to `allkeys-lru` for cache workloads.
3. Flush stale cache namespaces if corrupted keys cause deserialization loops.