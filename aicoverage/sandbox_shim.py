"""Pass compiler arguments to an isolated runtime. Never run on the host."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from .config import load_config
from .sandbox import get_sandbox, is_isolated


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m aicoverage.sandbox_shim <command> [args...]",
              file=sys.stderr)
        return 2

    # 快速短路：沙箱未启用（shim 目录只会在启用时进 PATH，但用户可能手动调用）
    cfg = load_config(os.environ.get("AICOV_CONFIG") or None)
    from .sandbox import SandboxUnavailable, agent_shim_commands
    try:
        sandbox = get_sandbox(cfg)
    except SandboxUnavailable:
        return 125
    if not is_isolated(sandbox) or argv[0] not in agent_shim_commands(cfg):
        return 125

    cmd = shlex.join(argv)
    timeout = int(getattr(cfg, "sandbox_agent_timeout", 1800) or 1800)
    network = bool(getattr(cfg, "sandbox_network_agent", False))
    return sandbox.run_pipe(cmd, cwd=Path.cwd(), env=dict(os.environ),
                            timeout=timeout, network=network)


if __name__ == "__main__":
    sys.exit(main())
