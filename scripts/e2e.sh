#!/usr/bin/env bash
# End-to-end proof used in CI: inject faults and require the stack to
# detect them (Prometheus), route them (Alertmanager) and fix them (remediator).
set -euo pipefail

wait_for() {  # wait_for <seconds> <description> <command...>
  local timeout=$1 what=$2; shift 2
  for _ in $(seq 1 "$timeout"); do
    if "$@" >/dev/null 2>&1; then echo "OK: $what"; return 0; fi
    sleep 1
  done
  echo "TIMEOUT: $what"; return 1
}

restarts() {
  curl -s localhost:9095/incidents | python3 -c \
    'import json,sys; print(sum(1 for i in json.load(sys.stdin) for a in i["actions"] if a["ok"]))'
}
has_restarts() { [ "$(restarts)" -ge "$1" ]; }
app_healthy() { curl -sf localhost:8080/health; }
prom_ready() { curl -sf localhost:9090/-/ready; }
target_up() {
  curl -s 'localhost:9090/api/v1/query?query=up%7Bjob%3D%22app%22%7D' | grep -q '"value":\[[0-9.]*,"1"\]'
}

wait_for 60 "Prometheus ready" prom_ready
wait_for 60 "app scraped by Prometheus" target_up
sleep 15  # baseline traffic

echo "== 1. Health check failure -> AppUnhealthy -> automatic restart"
curl -s -X POST -d '{"unhealthy": true}' localhost:8080/chaos; echo
wait_for 150 "remediator restarted the app" has_restarts 1
wait_for 60 "app healthy again" app_healthy

echo "== 2. 50% errors -> HighErrorRate -> automatic restart"
sleep "${COOLDOWN_WAIT:-25}"  # let the cooldown from step 1 expire
curl -s -X POST -d '{"error_rate": 0.5}' localhost:8080/chaos; echo
wait_for 180 "remediator restarted the app again" has_restarts 2
wait_for 60 "errors cleared (restart wiped the fault)" \
  sh -c 'curl -s localhost:8080/chaos | grep -q "\"error_rate\": 0.0"'

echo "== Incident log"
curl -s localhost:9095/incidents
