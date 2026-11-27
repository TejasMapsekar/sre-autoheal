# Runbook: HighLatency

**Alert:** p95 `/orders` latency above 500 ms for 1 minute · **Severity:** warning ·
**Auto-action:** none (notify only)

## Why there is no automatic restart
Slow but working is different from broken. A restart drops in-flight requests,
and if the cause is load or a slow dependency, it makes things worse. A human
decides.

## Manual steps
1. In Grafana, **"Requests per second by status"**: is traffic higher than usual?
   If so, scale out. That's a capacity problem.
2. Is latency high on every request or only some? Compare p95 with the
   average (`http_request_duration_seconds_sum / _count`).
3. Check `curl -s localhost:8080/chaos` for injected latency (this demo's
   stand-in for a slow downstream dependency).
4. Check the dependencies: database, cache and external APIs.
5. If the latency comes with errors, follow [high-error-rate](high-error-rate.md).
