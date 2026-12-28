import hashlib
import json
from types import SimpleNamespace


from aicoverage import quality, scanning


def test_states():
    rows = [quality.result(name, "disabled") for name in quality.CHECKS["scan"]]
    assert quality.verdict("scan", []) == "incomplete"
    assert quality.verdict("scan", rows) == "skipped"
    rows[0] = quality.result(rows[0]["name"], "findings", 1)
    assert quality.verdict("scan", rows) == "failed"
    rows[1] = quality.result(rows[1]["name"], "missing")
    assert quality.verdict("scan", rows) == "incomplete"
    assert quality.verdict("scan", rows + rows) == "incomplete"


def test_audit(tmp_path):
    evidence = tmp_path / "audit"
    lock = tmp_path / "lock"
    lock.write_bytes(b"example==1")
    doc = dict(version=1, issued=10, expires=100, issuer="reviewed-offline",
               lock_sha256=hashlib.sha256(lock.read_bytes()).hexdigest(),
               packages=2, covered=2, findings=0)

    def status(now):
        evidence.write_text(json.dumps(doc))
        digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
        return scanning.audit(lock, evidence, digest, now)["status"]

    assert status(10) == "passed"
    assert status(100) == "incomplete"
    doc["covered"] = 1
    assert status(11) == "incomplete"
    doc.update(covered=2, findings=1)
    assert status(11) == "failed"
    lock.write_bytes(b"changed")
    assert status(11) == "incomplete"


def test_duplicate_diagnostic(tmp_path):
    report = tmp_path / "sample"
    row = dict(file="sample.cpp", rule="WARN", context="f()", symbol="f")
    report.write_text(json.dumps(dict(version=1, context="gcc-v1", diagnostics=[row, row])))
    assert scanning.diagnostics(report, report, tmp_path)["reason"] == "incomparable"


def test_strict_public_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(scanning, "scan", lambda *a: [
        quality.result(n) for n in sorted(quality.CHECKS["scan"])])
    args = SimpleNamespace(command="scan")
    assert quality.run(SimpleNamespace(source_path=tmp_path, runs_dir=tmp_path), args) == 0
    folder, = tmp_path.iterdir()
    data = quality.read_summary(folder)
    assert data["status"] == "passed"
    for field, value in [("version", 2), ("note", "private"), ("checks", []),
                         ("checks", [{"name": "unknown"}]), ("status", "failed")]:
        (folder / "quality_summary.json").write_text(json.dumps({**data, field: value}))
        assert quality.read_summary(folder) is None


def test_missing_scan_inputs(tmp_path):
    args = SimpleNamespace(base=None, audit=tmp_path, lock=None, approved_sha256=None,
                           diagnostics=None, previous=None)
    rows = scanning.scan(tmp_path, args, tmp_path)
    assert quality.verdict("scan", rows) == "incomplete"


def test_empty_or_malformed_dynamic_evidence():
    for row in [None, {}, {"name": []}, "bad"]:
        assert quality.verdict("security", [row] * 3) == "incomplete"
    for kind in ("security", "load"):
        rows = [quality.result(n) for n in quality.CHECKS[kind]]
        assert quality.verdict(kind, rows) == "incomplete"
