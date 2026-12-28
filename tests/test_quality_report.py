import json
from types import SimpleNamespace

import pytest

from aicoverage import cli, quality, scanning
from aicoverage.config import ProjectConfig
from aicoverage.dashboard import store


@pytest.fixture
def sample(tmp_path, monkeypatch):
    cfg = ProjectConfig.minimal(tmp_path)
    monkeypatch.setattr(scanning, "scan", lambda *a: [
        quality.result(name, "missing" if name == "audit" else "ok")
        for name in sorted(quality.CHECKS["scan"])])
    assert quality.run(cfg, SimpleNamespace(command="scan")) == 2
    folder, = cfg.runs_dir.iterdir()
    return cfg, folder


def test_cli_dashboard_agree(sample, capsys):
    cfg, folder = sample
    capsys.readouterr()
    assert cli._cmd_report(cfg, SimpleNamespace(run_id=folder.name, list=False)) == 0
    assert "audit | incomplete | missing" in capsys.readouterr().out
    row, = store.scan_runs(cfg.runs_dir)
    assert (row["type"], row["status"]) == ("scan", "incomplete")
    assert store.get_run(cfg.runs_dir, folder.name)["summary"] == quality.read_summary(folder)
    assert store.get_run(cfg.runs_dir, "..") is None


def test_read_only_api(sample):
    pytest.importorskip("fastapi")
    import importlib.util
    if importlib.util.find_spec("httpx2") is None:
        pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from aicoverage.dashboard.server import create_app
    cfg, folder = sample
    endpoint = "/api/runs/" + folder.name
    with TestClient(create_app(cfg)) as client:
        assert client.get(endpoint).json()["status"] == "incomplete"
        assert client.post(endpoint).status_code == 405
        assert client.get("/api/runs/unknown").status_code == 404
        path = folder / "quality_summary.json"
        path.write_text(json.dumps({**quality.read_summary(folder), "note": "SYNTHETIC_PRIVATE"}))
        assert client.get(endpoint).status_code == 404
        assert "SYNTHETIC_PRIVATE" not in client.get("/api/runs").text
