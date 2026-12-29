import asyncio
from types import SimpleNamespace

from aicoverage.config import ProjectConfig
from aicoverage.hooks import build_policy_hooks


def test_role_paths(tmp_path):
    cfg = ProjectConfig.minimal(tmp_path)
    run = cfg.runs_dir / "one"
    iteration = run / "iter_1"
    iteration.mkdir(parents=True)
    cfg.test_dir.mkdir()
    (cfg.test_dir / "alias").symlink_to(tmp_path, target_is_directory=True)

    def allowed(role, path):
        hooks = build_policy_hooks(role, cfg, SimpleNamespace, run_dir=run, iter_dir=iteration)
        guard = hooks["PreToolUse"][1].hooks[0]
        payload = path if isinstance(path, dict) else {"tool_input": {"file_path": str(path)}}
        return asyncio.run(guard(payload, "Write", None)) == {}

    assert allowed("gen-agent", cfg.test_dir / "case.py")
    assert allowed("gen-agent", iteration / "manifest.json")
    assert allowed("verify-agent", iteration / "verify_report.json")
    assert allowed("scan-agent", iteration / "scan_issues.json")
    assert allowed("quality-agent", iteration / "quality_report.json")
    assert not allowed("verify-agent", tmp_path / "verify_report.json")
    assert not allowed("verify-agent", run / "iter_2" / "verify_report.json")
    assert not allowed("gen-agent", cfg.test_dir / "alias" / "source.c")
    assert not allowed("gen-agent", "relative")
    assert not allowed("gen-agent", {})
    assert not allowed("gen-agent", {"path": str(cfg.test_dir / "x"), "file_path": "other"})
    assert not allowed("other", iteration / "artifact.json")
