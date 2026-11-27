"""orders-api: a small service that exposes Prometheus metrics and lets you
inject failures (chaos) so the monitoring and auto-remediation can be tested.

  GET  /orders   business endpoint (latency + errors follow the chaos settings)
  GET  /health   200 healthy / 503 unhealthy
  GET  /metrics  Prometheus text format
  POST /chaos    {"error_rate": 0.5, "latency_ms": 800, "unhealthy": true}
  DELETE /chaos  clear all injected faults

Chaos state lives in memory, so a restart clears it - exactly like a real
process that has leaked into a bad state and is fixed by restarting it.
Standard library only.
"""
from __future__ import annotations

import json
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
START = time.time()


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests: dict[tuple[str, str], int] = {}
        self.hist = [0] * len(BUCKETS)
        self.hist_sum = 0.0
        self.hist_count = 0

    def observe(self, path: str, code: int, seconds: float):
        with self.lock:
            key = (path, str(code))
            self.requests[key] = self.requests.get(key, 0) + 1
            if path == "/orders":
                for i, b in enumerate(BUCKETS):
                    if seconds <= b:
                        self.hist[i] += 1
                self.hist_sum += seconds
                self.hist_count += 1

    def render(self, healthy: bool, chaos: dict) -> str:
        with self.lock:
            out = ["# HELP http_requests_total HTTP requests by path and status code.",
                   "# TYPE http_requests_total counter"]
            for (path, code), n in sorted(self.requests.items()):
                out.append(f'http_requests_total{{path="{path}",code="{code}"}} {n}')
            out += ["# HELP http_request_duration_seconds /orders latency.",
                    "# TYPE http_request_duration_seconds histogram"]
            for b, n in zip(BUCKETS, self.hist):
                out.append(f'http_request_duration_seconds_bucket{{le="{b}"}} {n}')
            out.append(f'http_request_duration_seconds_bucket{{le="+Inf"}} {self.hist_count}')
            out.append(f"http_request_duration_seconds_sum {self.hist_sum:.6f}")
            out.append(f"http_request_duration_seconds_count {self.hist_count}")
        out += ["# HELP app_healthy 1 if the health check passes.", "# TYPE app_healthy gauge",
                f"app_healthy {1 if healthy else 0}",
                "# HELP app_start_time_seconds Process start time.",
                "# TYPE app_start_time_seconds gauge", f"app_start_time_seconds {START:.0f}",
                "# HELP app_chaos_error_rate Injected error rate.",
                "# TYPE app_chaos_error_rate gauge", f"app_chaos_error_rate {chaos['error_rate']}"]
        return "\n".join(out) + "\n"


METRICS = Metrics()
CHAOS = {"error_rate": 0.0, "latency_ms": 0, "unhealthy": False}
CHAOS_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "orders-api/1.0"

    def log_message(self, fmt, *args):  # one compact JSON line per request
        pass

    def _send(self, code: int, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (
            json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        t0 = time.perf_counter()
        with CHAOS_LOCK:
            chaos = dict(CHAOS)
        path = self.path.split("?")[0]
        if path == "/orders":
            if chaos["latency_ms"]:
                time.sleep(chaos["latency_ms"] / 1000 * random.uniform(0.8, 1.2))
            if random.random() < chaos["error_rate"]:
                code, body = 500, {"error": "order store unavailable"}
            else:
                code, body = 200, {"orders": [{"id": random.randint(1000, 9999), "status": "OK"}]}
        elif path == "/health":
            code, body = (503, {"status": "unhealthy"}) if chaos["unhealthy"] else (200, {"status": "ok"})
        elif path == "/metrics":
            self._send(200, METRICS.render(not chaos["unhealthy"], chaos),
                       "text/plain; version=0.0.4")
            return
        elif path == "/chaos":
            code, body = 200, chaos
        else:
            code, body = 404, {"error": "not found"}
        self._send(code, body)
        elapsed = time.perf_counter() - t0
        METRICS.observe(path, code, elapsed)
        if path != "/health":
            print(json.dumps({"ts": round(time.time(), 3), "path": path, "code": code,
                              "ms": round(elapsed * 1000, 1)}), flush=True)

    def do_POST(self):
        if self.path != "/chaos":
            return self._send(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            update = {}
            if "error_rate" in req:
                update["error_rate"] = min(1.0, max(0.0, float(req["error_rate"])))
            if "latency_ms" in req:
                update["latency_ms"] = min(10000, max(0, int(req["latency_ms"])))
            if "unhealthy" in req:
                update["unhealthy"] = bool(req["unhealthy"])
        except (ValueError, TypeError):
            return self._send(400, {"error": "expected JSON with error_rate/latency_ms/unhealthy"})
        with CHAOS_LOCK:
            CHAOS.update(update)
            state = dict(CHAOS)
        print(json.dumps({"event": "chaos", "state": state}), flush=True)
        self._send(200, state)

    def do_DELETE(self):
        if self.path != "/chaos":
            return self._send(404, {"error": "not found"})
        with CHAOS_LOCK:
            CHAOS.update(error_rate=0.0, latency_ms=0, unhealthy=False)
            state = dict(CHAOS)
        self._send(200, state)


def main():
    port = int(os.environ.get("PORT", "8080"))
    print(json.dumps({"event": "start", "port": port}), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
