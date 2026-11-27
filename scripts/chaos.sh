#!/usr/bin/env bash
# Break the app on purpose and watch the stack detect and fix it.
#   ./scripts/chaos.sh unhealthy   health check fails        -> auto restart
#   ./scripts/chaos.sh errors      50% of requests fail      -> auto restart
#   ./scripts/chaos.sh slow        800 ms latency            -> alert only, human decides
#   ./scripts/chaos.sh reset       clear injected faults
set -euo pipefail
APP=${APP:-http://localhost:8080}

case "${1:-}" in
  unhealthy) body='{"unhealthy": true}' ;;
  errors)    body='{"error_rate": 0.5}' ;;
  slow)      body='{"latency_ms": 800}' ;;
  reset)     curl -s -X DELETE "$APP/chaos"; echo; exit 0 ;;
  *) echo "usage: $0 unhealthy|errors|slow|reset" >&2; exit 2 ;;
esac

curl -s -X POST -H 'Content-Type: application/json' -d "$body" "$APP/chaos"; echo
echo "Fault injected. Watch:"
echo "  Grafana       http://localhost:3000"
echo "  Alerts        http://localhost:9090/alerts"
echo "  Remediation   curl -s localhost:9095/incidents"
