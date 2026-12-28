import subprocess
from types import SimpleNamespace

import pytest

from aicoverage import isolated, quality, quality_worker


def test_synthetic_policy_and_privacy():
    assert quality.verdict("security", quality_worker.regression()) == "passed"


def test_no_runtime(monkeypatch, tmp_path):
    def missing(_):
        raise FileNotFoundError
    monkeypatch.setattr(isolated, "installed", missing)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("host fallback"))
    assert quality.verdict("security", isolated.execute("security", SimpleNamespace(), tmp_path)) == "incomplete"


def test_isolation_flags_and_cleanup(monkeypatch, tmp_path):
    calls = []

    def fake(argv, **kwargs):
        calls.append(argv)
        if argv[1] == "run":
            raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(isolated, "installed", lambda _: "/usr/bin/docker")
    args = SimpleNamespace(image_id="sha256:" + "1"*64)
    rows = isolated.execute("security", args, tmp_path)
    assert all(x["reason"] == "timeout" for x in rows)
    run, clean = calls
    assert {"--network=none", "--read-only", "--pull=never", "--cap-drop=ALL"} <= set(run)
    assert not {"-v", "--mount", "-e", "--privileged"} & set(run)
    assert clean[1:3] == ["rm", "-f"] and clean[-1] == run[run.index("--name")+1]
    with pytest.raises(ValueError):
        isolated.command("docker", "case", "latest", "security")


def test_preflight_rejects_root(monkeypatch):
    monkeypatch.setattr(quality_worker.os, "geteuid", lambda: 0)
    with pytest.raises(RuntimeError):
        quality_worker.preflight()
