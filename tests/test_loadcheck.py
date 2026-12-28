import pytest

from aicoverage.loadcheck import Window, stats, validate_metrics
from aicoverage.quality import result


@pytest.mark.parametrize("total,bad,stop,enough", [
    (19, 1, False, False), (20, 1, False, True), (20, 2, True, True)])
def test_threshold(total, bad, stop, enough):
    window = Window()
    for i in range(total):
        stopped = window.add(i/10, "error" if i < bad else "ok")
    assert stopped is stop
    assert window.sufficient is enough


def test_timeouts_and_cutoff():
    w = Window()
    for i in range(19):
        w.add(i/10, "ok")
    assert not w.add(10, "timeout")
    assert not w.sufficient
    assert not w.add(11, "timeout")
    assert w.add(12, "timeout")


def test_metrics():
    row = stats(1, [(1, "ok", 100)]*30, 15)
    assert row["rps"] == 2 and "p99_us" not in row
    payload = dict(metrics=[row], checks=[result("smoke", count=30), result("staged", "disabled")])
    assert validate_metrics("smoke", payload) == [row]
    for key, value in (("errors", 1), ("requests", 31), ("note", "private")):
        with pytest.raises(ValueError):
            validate_metrics("smoke", {**payload, "metrics": [{**row, key: value}]})


def test_smoke_stops_at_first_error(monkeypatch):
    from aicoverage import loadcheck
    class Fake:
        server_port = 0
        def __init__(self, *args):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def serve_forever(self):
            pass
        def shutdown(self):
            pass
    monkeypatch.setattr(loadcheck, "ThreadingHTTPServer", Fake)
    monkeypatch.setattr(loadcheck, "request", lambda _: (1, "error", 1))
    report = loadcheck.measure("smoke")
    assert report["checks"][0] == result("smoke", "threshold", 1)
