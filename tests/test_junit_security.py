from types import SimpleNamespace

import pytest

from aicoverage import executor, finalreport, junit
from aicoverage.config import ProjectConfig


@pytest.mark.parametrize("xml", [
    '<!DOCTYPE testsuite><testsuite tests="1"/>',
    '<testsuite tests="-1"/>', '<testsuite tests="1" errors="2"/>',
    '<testsuite tests="1" time="NaN"/>', '<testsuite', '<unknown/>'])
def test_invalid_evidence_ignored(tmp_path, xml):
    p = tmp_path / "report.xml"
    p.write_text(xml)
    assert executor._parse_junit(p) == (0, 0, 0, 0)
    assert finalreport._junit_cases(p)[0]["tests"] == 0


def test_report_limit_and_links(tmp_path, monkeypatch):
    p = tmp_path / "report.xml"
    p.write_text('<testsuite tests="1"/>')
    link = tmp_path / "link.xml"
    link.symlink_to(p)
    with pytest.raises(ValueError):
        junit.read_junit(link)
    monkeypatch.setattr(junit, "MAX_BYTES", 8)
    with pytest.raises(ValueError):
        junit.read_junit(p)


def test_missing_or_stale_results_never_pass(tmp_path, monkeypatch):
    cfg = ProjectConfig.minimal(tmp_path)
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(executor.subprocess, "run", lambda *a, **k:
                        SimpleNamespace(returncode=0, stdout="", stderr=""))
    for _ in range(2):
        result = executor.run_tests(cfg, run, python="python", collect_coverage=False)
        assert result.verdict == "BLOCKED"
        (run / "junit.xml").write_text('<testsuite tests="1"/>')
    with pytest.raises(ValueError):
        executor.run_tests(cfg, run, python="python", timeout=0, collect_coverage=False)
