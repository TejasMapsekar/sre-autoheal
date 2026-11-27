# sre-autoheal: detect, alert and self-heal with guardrails

![ci](https://github.com/TejasMapsekar/sre-autoheal/actions/workflows/ci.yml/badge.svg)

A small production-style observability stack that does what an on-call
engineer does at 3 AM: it **notices** a broken service, **pages the right
place**, applies the runbook's **first fix** automatically, and **stops and
escalates to a human** when automation isn't helping.

```mermaid
flowchart LR
  load[loadgen<br/>10 req/s] --> app[orders-api<br/>/orders /health /metrics]
  prom[Prometheus<br/>SLO rules + alerts] -- scrape 5s --> app
  prom --> am[Alertmanager<br/>grouping, inhibition]
  am -- webhook --> rem[remediator<br/>cooldown + hourly budget]
  rem -- restart only --> proxy[docker-socket-proxy]
  proxy --> app
  graf[Grafana dashboard] --> prom
  prom -- scrape --> rem
```

## Why I built it

I work in mainframe batch **operations**: watching jobs, handling abends,
following runbooks and escalating. This project is the same discipline on
cloud-native tooling: **SLO-based alerts, runbooks, automated first response,
and an incident timeline** for the postmortem.

## What happens when something breaks

| Fault (inject with `scripts/chaos.sh`) | Detected by | Automatic response | Why |
|---|---|---|---|
| Health check fails | `AppUnhealthy` (15s) | **Restart** the container | A stuck process is the most common transient failure |
| 50% of requests fail | `HighErrorRate` (> 5% for 30s, i.e. 5× the 1% error budget) | **Restart** | Clears a bad in-memory state |
| p95 latency 800 ms | `HighLatency` (> 500 ms for 1m) | **Notify only** | A restart drops in-flight requests and doesn't fix load; a human decides |
| Restarts keep happening | 3 restarts in an hour | **Escalate** (`RemediationEscalated`) | Repeated restarts mean a real bug is being hidden |

**Guardrails in the remediator:**
- **Cooldown** per service, so a flapping alert can't cause a restart loop.
- **Hourly restart budget**, after which it escalates.
- **Unknown alerts are never touched.**
- **Least privilege:** Docker is reached through a socket proxy that allows
  only container restarts, never `exec`, `create` or image pulls.

Plain Docker marks a container *unhealthy* but **never restarts it on its own**.
That gap is what the remediator closes.

Each incident is recorded with a timeline and **time-to-recover**
(`GET :9095/incidents`), ready to paste into a postmortem.
Alertmanager **inhibits** error and latency alerts while the app is down, so
on-call sees one alert instead of three.

## Run it

You need Docker with Compose v2.

```bash
docker compose up -d --build
./scripts/chaos.sh unhealthy        # or: errors | slow | reset
curl -s localhost:9095/incidents    # what the remediator decided and when
```

| URL | What |
|---|---|
| http://localhost:3000 | Grafana dashboard (anonymous viewer) |
| http://localhost:9090/alerts | Prometheus alerts |
| http://localhost:9093 | Alertmanager |
| http://localhost:8080/orders | The service |

## CI proves it works

Every push to GitHub Actions:
1. runs the **unit tests** for the remediator (cooldown, budget, escalation, timelines);
2. validates the configs with **`promtool`** and **`amtool`**, and lints the scripts with **ShellCheck**;
3. runs a **chaos end-to-end test** on the full Compose stack:
   - it breaks the health check, and the job fails unless the app is
     **restarted automatically and healthy again**;
   - it then injects 50% errors and requires a **second automatic recovery**.

## Layout

```
app/               orders-api (metrics + chaos endpoints) and load generator
remediator/        webhook receiver with guardrails and incident timeline
prometheus/        scrape config, SLO recording rules, alert rules
alertmanager/      routing, grouping, inhibition
grafana/           provisioned datasource and dashboard
docs/runbooks/     one runbook per alert, linked from the alert itself
scripts/           chaos.sh (manual demo), e2e.sh (CI)
```
