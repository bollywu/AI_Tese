import json
import pytest
from aicoverage.business_evidence import summarize


def report(tmp_path, text):
    path = tmp_path / "result"
    path.write_text(text)
    return path


@pytest.mark.parametrize("body,rc,state", [
    ('<testsuite tests="1"><testcase name="case"/></testsuite>', 0, "passed"),
    ('<testsuite tests="1"><testcase name="case"/></testsuite>', 2, "incomplete"),
    ('<testsuite tests="0"/>', 0, "incomplete"),
    ('<testsuite tests="1" skipped="1"><testcase name="case"><skipped/></testcase></testsuite>', 0, "incomplete"),
    ('<testsuite tests="1" failures="1"><testcase name="case"><failure/></testcase></testsuite>', 0, "blocked")
])
def test_junit_result(tmp_path, body, rc, state):
    assert summarize("junit", [report(tmp_path, body)], rc)["status"] == state


@pytest.mark.parametrize("text", [
    '<testsuite tests="2"><testcase name="a"/></testsuite>',
    '<testsuite tests="1"><testcase name="a"><failure/></testcase></testsuite>',
    '<testsuite tests="2"><testcase name="a"/><testcase name="a"/></testsuite>',
    '<!DOCTYPE testsuite><testsuite tests="0"/>'
])
def test_junit_bad_evidence(tmp_path, text):
    with pytest.raises(ValueError):
        summarize("junit", [report(tmp_path, text)], 0)


def go_report(tmp_path, actions):
    return report(tmp_path, "\n".join(json.dumps(dict(Package="synthetic", Action=a, **({"Test": n} if n else {})))
                                    for a, n in actions))


@pytest.mark.parametrize("outcome,state", [("pass", "passed"), ("fail", "blocked"), ("skip", "incomplete")])
def test_go_stream(tmp_path, outcome, state):
    path = go_report(tmp_path, [("start", None), ("run", "TestBusiness"),
                               (outcome, "TestBusiness"), ("fail" if outcome == "fail" else "pass", None)])
    assert summarize("go-json", [path], 0)["status"] == state


@pytest.mark.parametrize("actions", [
    [], [("start", None)], [("start", None), ("pass", None)],
    [("start", None), ("pass", "T"), ("pass", None)],
    [("start", None), ("run", "T"), ("pass", None)],
    [("start", None), ("run", "T"), ("fail", "T"), ("pass", None)]
])
def test_go_no_false_pass(tmp_path, actions):
    path = go_report(tmp_path, actions)
    try:
        result = summarize("go-json", [path], 0)
        assert result["status"] != "passed"
    except ValueError:
        pass
