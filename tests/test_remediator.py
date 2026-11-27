import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "remediator"))
from remediator import Remediator  # noqa: E402


def alert(name, status="firing", fp=None):
    return {"alerts": [{"status": status, "fingerprint": fp or name,
                        "labels": {"alertname": name, "service": "app"},
                        "annotations": {"summary": f"{name} summary"}}]}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class RemediatorTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.calls = []
        self.rem = Remediator(lambda t: (self.calls.append(t) or True, ""),
                              cooldown=60, max_per_hour=2, clock=self.clock)

    def decide(self, payload):
        return self.rem.handle(payload)[0]["decision"]

    def test_restart_then_cooldown(self):
        self.assertTrue(self.decide(alert("AppUnhealthy")).startswith("restart app: ok"))
        self.clock.t += 30
        self.assertIn("cooldown", self.decide(alert("AppUnhealthy")))
        self.assertEqual(self.calls, ["app"])

    def test_budget_escalates(self):
        for i in range(2):
            self.decide(alert("AppUnhealthy", fp=f"f{i}"))
            self.clock.t += 61
        self.assertTrue(self.decide(alert("AppUnhealthy", fp="f3")).startswith("escalate"))
        self.assertEqual(len(self.calls), 2)
        self.clock.t += 3600  # budget window slides
        self.assertTrue(self.decide(alert("AppUnhealthy", fp="f4")).startswith("restart"))

    def test_latency_is_notify_only(self):
        self.assertTrue(self.decide(alert("HighLatency")).startswith("notify only"))
        self.assertEqual(self.calls, [])

    def test_unknown_alert_escalates(self):
        self.assertTrue(self.decide(alert("DiskFull")).startswith("escalate"))
        self.assertIn('action="escalate"', self.rem.metrics())

    def test_incident_timeline_and_ttr(self):
        self.decide(alert("HighErrorRate"))
        self.clock.t += 42
        self.assertEqual(self.decide(alert("HighErrorRate", status="resolved")), "resolved")
        inc = self.rem.incidents[0]
        self.assertEqual(inc["time_to_recover_s"], 42.0)
        self.assertEqual(len(inc["actions"]), 1)
        self.assertIn("resolved", inc["timeline"][-1])
        self.assertIn("remediation_open_incidents 0", self.rem.metrics())

    def test_failed_restart_recorded(self):
        rem = Remediator(lambda t: (False, "HTTP 404"), cooldown=0, clock=self.clock)
        d = rem.handle(alert("AppUnhealthy"))[0]["decision"]
        self.assertIn("FAILED HTTP 404", d)
        self.assertIn('result="failed"', rem.metrics())


if __name__ == "__main__":
    unittest.main()
