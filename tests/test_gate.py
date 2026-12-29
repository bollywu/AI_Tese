"""Adversarial evidence combinations for the local decision, without running a nested test suite."""
import json
import pytest
from aicoverage import gate


def test_decision_rejects_missing_duplicate_and_unknown():
    rows = [gate.item(key, "pass", "") for key in gate.REQUIRED]
    assert gate.decide(rows) == "pass"
    for bad in [[], rows[1:], rows + rows[:1], rows + [gate.item("future", "pass", "")],
                rows[1:] + [gate.item("snapshot", "skipped", "")]]:
        assert gate.decide(bad) == "incomplete"
    assert gate.decide([gate.item("tests", "block", ""), gate.item("static", "incomplete", "")]) == "block"


@pytest.mark.parametrize("level,expected", [("LOW", "pass"), ("HIGH", "block"), ("MEDIUM", "block")])
def test_bandit_effect(level, expected):
    assert gate.inspect_bandit([{"severity": level}], 1)["state"] == expected
    with pytest.raises(ValueError):
        gate.inspect_bandit([], 1)
    with pytest.raises(ValueError):
        gate.inspect_bandit([{"severity": "unknown"}], 1)


@pytest.mark.parametrize("rc,total,skip,child,expected", [
    (0, 194, 0, "", "pass"), (1, 194, 0, "", "block"),
    (0, 194, 0, "<failure/>", "block"), (0, 194, 0, "<skipped/>", "incomplete"),
    (0, 194, 1, "", "incomplete"), (0, 0, 0, "", "incomplete"),
    (0, 193, 0, "", "incomplete"), (5, 194, 0, "", "incomplete")])
def test_no_green_on_bad_junit(tmp_path, rc, total, skip, child, expected):
    path = tmp_path / "test.xml"
    path.write_text(f'<testsuite tests="{total}" skipped="{skip}">' +
                    f"<testcase>{child}</testcase>" * total + "</testsuite>")
    assert gate.inspect_tests(path, rc)["state"] == expected


@pytest.mark.parametrize("change", ["version", "dirty", "unchanged", "timeout", "missing"])
def test_bound_evidence(tmp_path, monkeypatch, change):
    snapshots = iter([("a", True), ("b" if change == "version" else "a", change != "dirty")])
    monkeypatch.setattr(gate, "snapshot", lambda root: next(snapshots))
    monkeypatch.setattr(gate, "scope", lambda *args: ("before", 1, []))
    monkeypatch.setattr(gate.scanning, "history", lambda *args: {"status": "passed"})
    def scan(*args):
        if change != "missing":
            (tmp_path / "bandit.json").write_text("[]")
        return {"status": "passed", "count": 0}
    def tests(*args):
        if change == "timeout":
            raise TimeoutError
        return gate.item("tests", "pass", "ok")
    monkeypatch.setattr(gate.scanning, "code", scan)
    monkeypatch.setattr(gate, "regression", tests)
    result = gate.run(tmp_path, None, tmp_path, lambda k: None)
    assert result["verdict"] == ("pass" if change == "unchanged" else "incomplete")
    assert json.loads((tmp_path / "result.json").read_text()) == result


def test_dirty_tree_stops_before_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "snapshot", lambda root: ("a", False))
    result = gate.run(tmp_path, None, tmp_path, lambda k: None)
    assert result["verdict"] == "incomplete"
    assert all(x["state"] == "incomplete" for x in result["checks"])


@pytest.mark.parametrize("verdict,code", [("FAIL", 1), ("BLOCKED", 2), ("PASS", 2)])
def test_standalone_never_accepts_failure_or_empty_coverage(tmp_path, monkeypatch, verdict, code):
    from types import SimpleNamespace as Obj
    from aicoverage import cli, executor, sandbox, gcov
    path = tmp_path / "c.json"
    gcov.CoverageReport().save(path)
    monkeypatch.setattr(executor, "run_tests", lambda *a, **kw:
                        Obj(verdict=verdict, tests=1, failures=int(verdict == "FAIL"), duration_s=0, coverage_path=path))
    monkeypatch.setattr(sandbox, "get_sandbox", lambda cfg: None)
    assert cli._cmd_coverage(Obj(workspace=tmp_path), Obj(run_tests=True, html=None)) == code


def test_full_coverage_cannot_override_failure():
    from aicoverage.state import check_threshold
    row = {"iter": 1, "execute_verdict": "FAIL",
           "coverage_after": {"func_pct": 100, "func_total": 2, "cond_pct": 100}}
    state = {"iterations": [row], "thresholds": {"func_pct": 90, "cond_pct": 80}}
    assert not check_threshold(state, 1)
    row["execute_verdict"] = "PASS"
    assert check_threshold(state, 1)
    row["coverage_after"]["func_total"] = 0
    assert not check_threshold(state, 1)


def test_missing_reproduction_never_runs_full_suite(tmp_path):
    from aicoverage.scanverify import repro_files, render_scan_markdown
    root = tmp_path / "tests"
    root.mkdir()
    (root / "ok.py").touch()
    (tmp_path / "other.py").touch()
    assert not repro_files(root, ["ok.py", "missing.py"])
    assert not repro_files(root, ["../other.py"])
    assert repro_files(root, ["ok.py"]) == [root / "ok.py"]
    assert "未发现问题" not in render_scan_markdown({"issues": [], "incomplete": True})


def test_aggregate_execution_is_not_individual_evidence():
    from aicoverage.scanverify import compute_verdicts
    from types import SimpleNamespace
    issues = [{"issue_id": "a"}, {"issue_id": "b"}]
    disp = {name: {"disposition": "e2e", "test_function": name} for name in ("a", "b")}
    results = compute_verdicts(issues, {}, disp, SimpleNamespace(verdict="FAIL"), {"verdict": "pass"})
    assert {r["verdict"] for r in results.values()} == {"inconclusive"}


def test_mr_review_blocks_unresolved_and_missing_evidence():
    from aicoverage.mr_loop import review_reasons
    scan = {"issues": [{"issue_id": "a"}], "verdicts": {"a": {"verdict": "confirmed"}}}
    assert review_reasons(scan, {"status": "failed"}, True) == [
        "unresolved_changes", "quality_not_passed", "scan_needs_review"]
    assert review_reasons(None, None, False) == ["scan_incomplete"]
    assert review_reasons({"issues": []}, None, False) == []
