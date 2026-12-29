"""Core CLI imports and push policy work independently of the agent SDK."""
import subprocess
import sys
from pathlib import Path

import pytest


def test_without_sdk():
    subprocess.run([sys.executable, "-S", "-c",
                    "import aicoverage.cli, aicoverage.runner, aicoverage.agents"],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)
    for command in ("loop", "mr", "report"):
        subprocess.run([sys.executable, "-S", "-m", "aicoverage", command, "--help"],
                       cwd=Path(__file__).resolve().parents[1], check=True, capture_output=True, timeout=30)


def test_deleted_path_still_scanned(monkeypatch, capsys):
    pytest.importorskip("detect_secrets")
    pytest.importorskip("unidiff")
    from aicoverage import history as check_history
    value = b"Tn34Vz!" + b"94vLsQnw2"
    sample = (b"--- a/removed.py\n+++ b/removed.py\n@@ -0,0 +1 @@\n+"
              + b"pass" + b'word = "' + value + b'"\n')
    outputs = iter([b"a", b"b", b"", b"b", sample])
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: next(outputs))
    assert check_history.check("a", "b") == 1
    assert value.decode() not in capsys.readouterr().out
