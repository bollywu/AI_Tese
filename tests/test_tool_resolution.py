"""Regressions for project-local tool shadowing and CLI operand handling."""
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from aicoverage import callgraph, executor, ocrscan, source
from aicoverage.tools import installed, executable
from aicoverage.backends.go_backend import GoBackend


def tool(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


def test_relative_path_entries_cannot_shadow_tools(tmp_path, monkeypatch):
    tool(tmp_path, "codegraph")
    trusted = tool(tmp_path / "trusted", "codegraph")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CODEGRAPH_BIN", raising=False)
    monkeypatch.setenv("PATH", ".:missing:" + str(trusted.parent))
    assert installed("codegraph") == str(trusted)
    assert callgraph._resolve_binary() == str(trusted)
    monkeypatch.setenv("PATH", ".:missing")
    with pytest.raises(FileNotFoundError):
        installed("codegraph")
    with pytest.raises(callgraph.CodeGraphNotAvailable):
        callgraph._resolve_binary()


def test_explicit_paths_must_exist_and_be_executable(tmp_path):
    path = tool(tmp_path, "python")
    cfg = SimpleNamespace(test_python="./python", source_path=tmp_path)
    assert executor.resolve_python(cfg) == str(path)
    path.chmod(0o644)
    with pytest.raises(FileNotFoundError):
        executor.resolve_python(cfg)
    with pytest.raises(FileNotFoundError):
        executable("./missing", root=tmp_path)


def test_relative_codegraph_override_rejected(tmp_path, monkeypatch):
    tool(tmp_path, "codegraph")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CODEGRAPH_BIN", "./codegraph")
    with pytest.raises(callgraph.CodeGraphNotAvailable):
        callgraph._resolve_binary()


def test_go_tool_ignores_project_path(tmp_path, monkeypatch):
    trusted = tool(tmp_path / "trusted", "go")
    tool(tmp_path, "go")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".:" + str(trusted.parent))
    assert GoBackend()._go_bin(SimpleNamespace(source_path=tmp_path)) == str(trusted)


def test_ctags_operands_are_absolute_after_terminator(tmp_path, monkeypatch):
    ctags = tool(tmp_path / "trusted", "ctags")
    monkeypatch.setenv("PATH", str(ctags.parent))
    file = tmp_path / "-L.c"
    file.write_text("int f(void){return 0;}")
    def run(argv, **kwargs):
        assert argv[0] == str(ctags)
        assert argv[-2:] == ["--", str(file)]
        assert kwargs["timeout"] == 120
        return SimpleNamespace(returncode=0, stdout='{"_type":"tag","name":"f","path":"-L.c","line":1,"kind":"function"}')
    monkeypatch.setattr(source.subprocess, "run", run)
    assert source.extract_functions_ctags(tmp_path, [file])[0].name == "f"


def test_ocr_tool_is_resolved_before_chdir(tmp_path, monkeypatch):
    binary = tool(tmp_path / "trusted", "ocr")
    monkeypatch.setenv("PATH", ".:" + str(binary.parent))
    monkeypatch.setattr(ocrscan, "is_ocr_configured", lambda: True)
    def run(argv, **kwargs):
        assert argv[0] == str(binary)
        assert kwargs["cwd"] == str(tmp_path)
        return SimpleNamespace(returncode=0, stdout="{}", stderr="")
    monkeypatch.setattr(ocrscan.subprocess, "run", run)
    assert ocrscan.run_ocr_review(tmp_path, "main", "HEAD")[0] == []
