# Runbook: AppUnhealthy

**Alert:** `app_healthy == 0 or up == 0` for 15s · **Severity:** critical · **Auto-action:** restart

## What it means
orders-api is failing its `/health` check or Prometheus can't scrape it. The ALB or
users are getting errors, or will soon.

## What the automation already did
The remediator restarted `sre-app` once, unless:
- it restarted the app less than `COOLDOWN_SECONDS` ago (to avoid a restart loop), or
- it has already used `MAX_RESTARTS_PER_HOUR` restarts. It then **escalates** instead.

Check its decisions:
```bash
curl -s localhost:9095/incidents | jq '.[-1]'
docker logs sre-remediator --since 15m
```

## Manual steps
1. **Is it back?** Run `curl -i localhost:8080/health`. If you get 200 and the
   alert has resolved, record the time-to-recover from `/incidents` and you're done.
2. **Logs from before the restart:** run `docker logs sre-app --since 15m`.
   Look for the last requests and any `chaos` events.
3. **Restarts not helping:** run `docker inspect sre-app --format '{{json .State.Health}}'`.
   A failed health check right after start points to a config or dependency
   problem, not a stuck process.
4. **Recent change?** Roll back the last deployment before digging further.

## When auto-remediation escalates
Three restarts in an hour means the restarts are hiding a real problem. **Stop
restarting.** Collect logs and metrics from the first failure, roll back if a
deploy happened, and open an incident. Write the postmortem from the
`/incidents` timeline.
