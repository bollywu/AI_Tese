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
