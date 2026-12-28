"""Bounded loopback fixture. No user-supplied targets, scripts or redirects."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
import threading
import time

from .quality import result

PROFILES = {"smoke": ((1,), 15, 2), "staged": ((1, 3, 5), 30, 10)}


class Window:
    def __init__(self):
        self.samples = deque()
        self.sufficient = False
        self.timeouts = 0

    def add(self, at, status):
        self.timeouts = self.timeouts + 1 if status == "timeout" else 0
        while self.samples and self.samples[0][0] <= at - 10:
            self.samples.popleft()
        self.samples.append((at, status != "ok"))
        if len(self.samples) >= 20:
            self.sufficient = True
            if 20 * sum(bad for _, bad in self.samples) > len(self.samples):
                return True
        return self.timeouts >= 3


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *args):
        pass


def request(port):
    start = time.monotonic()
    conn = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/health")
        status = "ok" if conn.getresponse().status == 204 else "error"
    except TimeoutError:
        status = "timeout"
    except (OSError, HTTPException):
        status = "error"
    finally:
        conn.close()
    end = time.monotonic()
    return end, status, round((end-start) * 1000000)


def stats(users, samples, seconds):
    times = sorted(t for _, _, t in samples)
    n = len(times)
    out = dict(users=users, requests=n, errors=sum(x != "ok" for _, x, _ in samples),
               timeouts=sum(x == "timeout" for _, x, _ in samples),
               elapsed_ms=round(seconds*1000), rps=round(n/max(seconds, 0.001), 2))
    for p in (50, 95, 99):
        if n and (p != 99 or n >= 100):
            out[f"p{p}_us"] = times[math.ceil(n*p/100)-1]
    return out


def measure(mode):
    users, duration, rate = PROFILES[mode]
    started = time.monotonic()
    next_at = started
    metrics = []
    reason = "ok"
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for number in users:
                start = time.monotonic()
                window = Window()
                samples, pending = [], set()
                count = 0
                with ThreadPoolExecutor(max_workers=number) as pool:
                    while True:
                        now = time.monotonic()
                        remaining = start + duration - now
                        if remaining <= 0 or count >= duration * rate:
                            if not pending:
                                break
                            delay = None
                        elif len(pending) == number:
                            delay = None
                        elif now >= next_at:
                            pending.add(pool.submit(request, server.server_port))
                            count += 1
                            next_at = time.monotonic() + 1/rate
                            continue
                        else:
                            delay = min(remaining, next_at-now)
                        if not pending:
                            time.sleep(delay)
                            continue
                        done, pending = wait(pending, timeout=delay, return_when=FIRST_COMPLETED)
                        for sample in sorted(f.result() for f in done):
                            samples.append(sample)
                            if window.add(*sample[:2]) or (mode == "smoke" and sample[1] != "ok"):
                                reason = "threshold"
                        if reason == "threshold":
                            samples.extend(f.result() for f in pending)
                            break
                metrics.append(stats(number, samples, time.monotonic()-start))
                if reason == "threshold":
                    break
                if not samples or (mode == "staged" and not window.sufficient):
                    reason = "insufficient"
                    break
        finally:
            server.shutdown()
            thread.join(timeout=2)
    return {"metrics": metrics, "checks": [
        result(key, reason, sum(m["requests"] for m in metrics)) if key == mode
        else result(key, "disabled") for key in PROFILES]}


def validate_metrics(mode, payload):
    users, duration, rate = PROFILES[mode]
    rows = payload.get("metrics")
    if not isinstance(rows, list) or not 1 <= len(rows) <= len(users):
        raise ValueError
    selected = {x["name"]: x for x in payload["checks"]}
    check = selected[mode]
    if any(x["status"] != "skipped" for k, x in selected.items() if k != mode):
        raise ValueError
    passed = check["status"] == "passed"
    if check["status"] == "skipped" or (passed and len(rows) != len(users)):
        raise ValueError
    for n, row in zip(users, rows):
        required = {"users", "requests", "errors", "timeouts", "elapsed_ms", "rps"}
        if not isinstance(row, dict) or not required <= row.keys() <= required | {"p50_us", "p95_us", "p99_us"}:
            raise ValueError
        if any(type(v) not in (int, float) or not 0 <= v <= 10**9 for v in row.values()):
            raise ValueError
        if (row["users"] != n or not row["timeouts"] <= row["errors"] <= row["requests"] <= duration*rate
                or (passed and row["requests"] < (1 if mode == "smoke" else 20))
                or (passed and mode == "smoke" and row["errors"])
                or (row["requests"] < 100 and "p99_us" in row)):
            raise ValueError
    if sum(r["requests"] for r in rows) != check["count"]:
        raise ValueError
    return rows
