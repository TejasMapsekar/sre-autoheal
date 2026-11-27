# Runbook: HighErrorRate

**Alert:** more than 5% of `/orders` requests return 5xx for 30s (SLO: 99% success) ·
**Severity:** critical · **Auto-action:** restart (with cooldown and hourly budget)

## What it means
Users are failing to load orders, and the error budget is burning at 5× the allowed rate.

## What the automation already did
The app was restarted once, because a process stuck in a bad state (leaked
connections, poisoned cache) is the most common transient cause. If errors
come back after the restart, the cause is **not transient**.

## Manual steps
1. Run `curl -s localhost:8080/chaos` to check whether a fault was injected
   (this demo's equivalent of a bad feature flag).
2. In Grafana, **"Requests per second by status"**: did errors start at a
   deploy or config change, or did they build up slowly (resource leak)?
3. Look at the error responses: `docker logs sre-app --since 10m | grep '"code": 5'`.
4. If one dependency is failing, fail over or degrade gracefully. Restarting
   the app won't help.
5. Once fixed, confirm `slo:orders_errors:ratio_rate1m` is back under 1%.
