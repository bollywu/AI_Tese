"""Hooks security constraints (generalized).

Iron-rule-hardening principle: even if the LLM wants to violate, it is programmatically
blocked. Interception design:

| Interception item                            | Handling                                    |
|----------------------------------------------|---------------------------------------------|
| Binary-specific fake-arg whitelist            | removed -- CLI args differ wildly across     |
|                                              | projects, no unified whitelist possible; use |
|                                              | [guard] custom blacklist instead            |
| Skill tool whitelist                          | removed -- AIcoverage doesn't depend on the  |
|                                              | skill system                                |
| benchmark anti-leak                          | removed -- no closed eval scenario          |
| Dangerous command blacklist (rm -rf/sudo/...) | kept                                         |
| gen-agent forbidden from running pytest       | kept (execution belongs to deterministic executor) |
| write_guard write-dir whitelist               | kept, role-differentiated (see _write_allowed) |

"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import ProjectConfig

# Global dangerous-command blacklist
BLOCKED_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bsudo\b",
    r"\bchmod\s+777\b",
    r">\s*/dev/sd",
    r"\bmkfs\b",
    r"\bdd\s+if=",
]

# gen-agent forbidden from running test commands (iron rule: execution belongs only to the
# deterministic executor)
GEN_BLOCKED = [
    r"\bpytest\b",
    r"\bpython\s+-m\s+pytest\b",
    r"\buv\s+run\s+pytest\b",
    r"\bgit\s+(push|reset|checkout\s+--)\b",
]

# verify-agent is read-only (may only write the report JSON)
_VERIFY_WRITABLE = ("verify_report.json",)

# scan-agent is read-only (may only write the scan-artifact JSON)
_SCAN_WRITABLE = ("scan_issues.json",)

# kb-agent: may only write the wiki/ dir and the root AGENTS.md (knowledge-base build)
_KB_WRITABLE_FILES = ("AGENTS.md",)


def _path_matches(path_str: str, allowed: list[Path]) -> bool:
    try:
        path = Path(path_str)
        return path.is_absolute() and any(path.resolve().is_relative_to(root.resolve())
                                          for root in allowed)
    except (OSError, ValueError, RuntimeError, TypeError):
        return False


def _write_allowed(agent, cfg, path, run_dir=None, iter_dir=None):
    """Only resolved targets within the current project and assigned role roots."""
    try:
        src = cfg.source_path.resolve()
        target = Path(path)
        if not target.is_absolute() or target.is_symlink():
            return False
        target = target.resolve()
        if not target.is_relative_to(src) or target == src:
            return False
        if agent == "kb-agent":
            return target.is_relative_to(src / "wiki") or target == src / "AGENTS.md"
        if agent == "gen-agent" and target.is_relative_to(cfg.test_dir):
            return True
        root = Path(iter_dir or run_dir).resolve() if iter_dir or run_dir else None
        if (not root or root == cfg.runs_dir or not root.is_relative_to(cfg.runs_dir)
                or not target.is_relative_to(root) or target == root):
            return False
        if agent in ("verify-agent", "scan-agent"):
            return report_allowed(agent, str(target))
        if agent == "gen-agent":
            return target.name == "manifest.json"
        return agent in {"quality-agent", "coverage-agent", "analyzer-agent"}
    except (OSError, ValueError, RuntimeError, TypeError):
        return False


def report_allowed(agent_name: str, file_path: str) -> bool:
    names = {"verify-agent": _VERIFY_WRITABLE, "scan-agent": _SCAN_WRITABLE}
    return Path(file_path).name in names.get(agent_name, ())


def make_security_hooks(agent_name: str, cfg: ProjectConfig, *, run_dir=None, iter_dir=None):
    """Build the SDK hooks config for a given agent.

    Returns dict[HookEvent, list[HookMatcher]] (SDK dataclass; 2026-08-21 gotcha:
    passing a bare dict raises 'dict' object has no attribute 'hooks'), passed into
    CodeBuddyAgentOptions(hooks=...).
    """
    from codebuddy_agent_sdk import HookMatcher
    return build_policy_hooks(agent_name, cfg, HookMatcher, run_dir=run_dir, iter_dir=iter_dir)


def build_policy_hooks(agent_name: str, cfg: ProjectConfig, matcher_factory, *, run_dir=None, iter_dir=None):
    """Construct the same guards for SDK adapters and offline regression tests."""

    extra_blocked = [re.compile(p) for p in cfg.extra_blocked_commands]
    binary = cfg.binary_path
    binary_name = binary.name if binary else ""

    async def bash_guard(input_data: Any, tool_name: str | None, context: Any) -> dict:
        if tool_name not in ("Bash", "execute_command"):
            return {}
        cmd = ""
        if isinstance(input_data, dict):
            cmd = input_data.get("command", "") or input_data.get("tool_input", {}).get("command", "")
        elif isinstance(input_data, str):
            cmd = input_data
        if not cmd:
            return {}

        for pattern in BLOCKED_PATTERNS:
            if re.search(pattern, cmd):
                return {"decision": "block",
                        "reason": f"命令被安全策略拦截（匹配 {pattern}）"}
        for pattern in extra_blocked:
            if pattern.search(cmd):
                return {"decision": "block",
                        "reason": f"命令被项目 guard.blocked_commands 拦截（匹配 {pattern.pattern}）"}

        # gen-agent extra bans: no test execution, no git ops
        if agent_name == "gen-agent":
            for pattern in GEN_BLOCKED:
                if re.search(pattern, cmd):
                    return {
                        "decision": "block",
                        "reason": (f"gen-agent 铁律：禁止执行测试/git 命令（匹配 {pattern}）。"
                                   "只生成/修改用例文件，执行由确定性 executor 负责。"),
                    }
        # verify-agent ban: must not run the target binary (static review does not execute)
        if agent_name == "verify-agent" and binary_name and re.search(rf"\b{re.escape(binary_name)}\b", cmd):
            return {"decision": "block",
                    "reason": "verify-agent 铁律：静态审查阶段禁止运行被测二进制。"}
        return {}

    async def write_guard(input_data: Any, tool_name: str | None, context: Any) -> dict:
        if tool_name not in ("Write", "Edit", "replace_in_file", "MultiEdit", "delete_file"):
            return {}
        blocked = {"decision": "block", "reason": "缺少明确的授权写入路径或路径超出当前角色范围"}
        if not isinstance(input_data, dict):
            return blocked
        fields = [input_data, input_data.get("tool_input", {})]
        paths = [item[key] for item in fields if isinstance(item, dict)
                 for key in ("filePath", "file_path", "path") if key in item]
        if not paths or not all(isinstance(v, str) and v == paths[0] for v in paths):
            return blocked
        if not _write_allowed(agent_name, cfg, paths[0], run_dir, iter_dir):
            return blocked
        return {}

    return {
        "PreToolUse": [
            matcher_factory(matcher="Bash|execute_command", hooks=[bash_guard]),
            matcher_factory(
                matcher="Write|Edit|MultiEdit|replace_in_file|delete_file",
                hooks=[write_guard],
            ),
        ],
    }
