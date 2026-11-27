"""Steady background traffic so error-rate and latency alerts have data."""
import os
import time
import urllib.error
import urllib.request

URL = os.environ.get("TARGET", "http://app:8080/orders")
RPS = float(os.environ.get("RPS", "10"))

while True:
    t0 = time.time()
    try:
        urllib.request.urlopen(URL, timeout=3).read()
    except (urllib.error.URLError, OSError):
        pass  # errors are what we are here to measure, not to crash on
    time.sleep(max(0.0, 1 / RPS - (time.time() - t0)))
