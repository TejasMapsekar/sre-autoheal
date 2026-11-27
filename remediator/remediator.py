"""remediator: receives Alertmanager webhooks and runs the runbook's first
response automatically, with the guardrails a human on-call would insist on.

  * Only alerts with a known policy are touched; unknown alerts just escalate.
  * Cooldown per target: never restart the same service twice in N seconds.
  * Budget: at most M automatic restarts per hour, after that escalate to a
    human (the problem is not transient and restarting is hiding it).
  * Every action is recorded as an incident timeline with time-to-recover,
    the raw material for a postmortem.

Docker is reached through a socket proxy that only allows container restarts,
never the full Docker API.
Standard library only.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POLICIES = {
    # alertname: what to do automatically
    "AppUnhealthy": {"action": "restart", "runbook": "docs/runbooks/app-unhealthy.md"},
    "HighErrorRate": {"action": "restart", "runbook": "docs/runbooks/high-error-rate.md"},
    # Slow but working: restarting would drop in-flight requests and rarely fixes
    # load problems, so a human decides (scale out, check dependencies).
    "HighLatency": {"action": "notify", "runbook": "docs/runbooks/high-latency.md"},
    # Automation gave up: this one is for humans only.
    "RemediationEscalated": {"action": "notify",
                             "runbook": "docs/runbooks/app-unhealthy.md#when-auto-remediation-escalates"},
}


class Remediator:
    def __init__(self, restart_fn, cooldown: float = 120, max_per_hour: int = 3,
                 clock=time.time, policies=None):
        self.restart_fn = restart_fn
        self.cooldown = cooldown
        self.max_per_hour = max_per_hour
        self.clock = clock
        self.policies = policies or POLICIES
        self.lock = threading.Lock()
        self.last_restart: dict[str, float] = {}
        self.history: deque[float] = deque()
        self.incidents: list[dict] = []
        self.open: dict[str, dict] = {}  # fingerprint -> incident
        self.counters: dict[tuple[str, str, str], int] = {}

    def _count(self, alert: str, action: str, result: str):
        k = (alert, action, result)
        self.counters[k] = self.counters.get(k, 0) + 1

    def handle(self, payload: dict) -> list[dict]:
        """Process one Alertmanager webhook payload; returns the decisions."""
        decisions = []
        with self.lock:
            for alert in payload.get("alerts", []):
                decisions.append(self._handle_one(alert))
        return decisions

    def _handle_one(self, alert: dict) -> dict:
        name = alert.get("labels", {}).get("alertname", "unknown")
        target = alert.get("labels", {}).get("service", "app")
        fp = alert.get("fingerprint") or f"{name}/{target}"
        now = self.clock()

        if alert.get("status") == "resolved":
            inc = self.open.pop(fp, None)
            if inc:
                inc["resolved_at"] = now
                inc["time_to_recover_s"] = round(now - inc["started_at"], 1)
                inc["timeline"].append(f"{now:.0f} resolved")
            return {"alert": name, "decision": "resolved"}

        inc = self.open.get(fp)
        if inc is None:
            inc = {"id": len(self.incidents) + 1, "alert": name, "service": target,
                   "summary": alert.get("annotations", {}).get("summary", ""),
                   "started_at": now, "resolved_at": None, "actions": [], "timeline": []}
            inc["timeline"].append(f"{now:.0f} firing: {inc['summary']}")
            self.incidents.append(inc)
            self.open[fp] = inc

        policy = self.policies.get(name)
        if policy is None:
            decision = "escalate: no automatic policy"
        elif policy["action"] == "notify":
            decision = f"notify only, see {policy['runbook']}"
        else:
            while self.history and now - self.history[0] > 3600:
                self.history.popleft()
            since = now - self.last_restart.get(target, -1e9)
            if since < self.cooldown:
                decision = f"skip: {target} restarted {since:.0f}s ago (cooldown {self.cooldown:.0f}s)"
            elif len(self.history) >= self.max_per_hour:
                decision = (f"escalate: {self.max_per_hour} automatic restarts in the last hour - "
                            f"page on-call, see {policy['runbook']}")
            else:
                ok, detail = self.restart_fn(target)
                self.last_restart[target] = now
                self.history.append(now)
                decision = f"restart {target}: {'ok' if ok else 'FAILED'} {detail}".strip()
                self._count(name, "restart", "ok" if ok else "failed")
                inc["actions"].append({"at": now, "action": "restart", "ok": ok})
        if decision.startswith("escalate"):
            self._count(name, "escalate", "paged")
        if not inc["timeline"] or not inc["timeline"][-1].endswith(decision):
            inc["timeline"].append(f"{now:.0f} {decision}")
        print(json.dumps({"event": "decision", "alert": name, "service": target,
                          "decision": decision}), flush=True)
        return {"alert": name, "decision": decision}

    def metrics(self) -> str:
        with self.lock:
            lines = ["# HELP remediation_actions_total Automatic actions by alert and result.",
                     "# TYPE remediation_actions_total counter"]
            for (a, act, res), n in sorted(self.counters.items()):
                lines.append(f'remediation_actions_total{{alert="{a}",action="{act}",result="{res}"}} {n}')
            lines += ["# HELP remediation_open_incidents Incidents currently open.",
                      "# TYPE remediation_open_incidents gauge",
                      f"remediation_open_incidents {len(self.open)}"]
        return "\n".join(lines) + "\n"


def docker_restart(container_prefix: str, docker_url: str):
    def restart(target: str):
        name = f"{container_prefix}{target}"
        req = urllib.request.Request(f"{docker_url}/containers/{name}/restart?t=5", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status == 204, ""
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except OSError as e:
            return False, str(e)
    return restart


def serve(rem: Remediator, port: int):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = (json.dumps(body, indent=2) if ctype == "application/json" else body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/alerts":
                return self._send(404, {"error": "not found"})
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            except ValueError:
                return self._send(400, {"error": "bad JSON"})
            self._send(200, rem.handle(payload))

        def do_GET(self):
            if self.path == "/incidents":
                with rem.lock:
                    self._send(200, rem.incidents)
            elif self.path == "/metrics":
                self._send(200, rem.metrics(), "text/plain; version=0.0.4")
            elif self.path == "/health":
                self._send(200, {"status": "ok"})
            else:
                self._send(404, {"error": "not found"})

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    rem = Remediator(
        docker_restart(os.environ.get("CONTAINER_PREFIX", "sre-"),
                       os.environ.get("DOCKER_URL", "http://docker-proxy:2375")),
        cooldown=float(os.environ.get("COOLDOWN_SECONDS", "120")),
        max_per_hour=int(os.environ.get("MAX_RESTARTS_PER_HOUR", "3")))
    print(json.dumps({"event": "start", "cooldown": rem.cooldown,
                      "max_per_hour": rem.max_per_hour}), flush=True)
    serve(rem, int(os.environ.get("PORT", "9095")))
