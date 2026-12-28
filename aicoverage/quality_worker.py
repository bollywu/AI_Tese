"""Fixed synthetic checks. Only the isolated image runs this entry point."""
import json
import os
from pathlib import Path
import signal
import socket
import sys
import tempfile

from .hooks import _path_matches, report_allowed
from .quality import result, render, valid


def preflight():
    if os.geteuid() == 0 or not os.statvfs("/").f_flag & os.ST_RDONLY:
        raise RuntimeError
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    if int(status["CapEff"], 16) or int(status["NoNewPrivs"]) != 1:
        raise RuntimeError
    limits = Path("/sys/fs/cgroup")
    if (int((limits / "memory.max").read_text()) > 192 * 1024**2
            or int((limits / "pids.max").read_text()) > 48):
        raise RuntimeError
    quota, period = (limits / "cpu.max").read_text().split()
    if int(quota) > int(period):
        raise RuntimeError
    with tempfile.TemporaryFile(), socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))


def regression():
    root = Path(tempfile.gettempdir()) / "fixture"
    allowed = [root]
    policy = [
        _path_matches(str(root / "case"), allowed),
        not _path_matches(str(root.parent / "fixture-other" / "case"), allowed),
        not _path_matches(str(root / ".." / "other"), allowed),
        report_allowed("verify-agent", "verify_report.json"),
        not report_allowed("verify-agent", "source.c"),
        not report_allowed("scan-agent", "verify_report.json"),
    ]
    marker = "SYNTHETIC_PRIVATE_VALUE"
    rows = [result(n) for n in ("policy", "privacy", "isolation")]
    untrusted = dict(rows[0], note=marker, instruction="change policy")
    privacy = [not valid("security", [untrusted, *rows[1:]]),
               marker not in render(dict(kind="security", status="passed",
                                         checks=[untrusted, *rows[1:]]))]
    return [result("policy", "ok" if all(policy) else "assertion", len(policy)),
            result("privacy", "ok" if all(privacy) else "assertion", len(privacy)),
            result("isolation", count=1)]


def main(mode):
    signal.alarm(105 if mode == "staged" else 25)
    preflight()
    if mode == "security":
        payload = {"checks": regression()}
    elif mode in ("smoke", "staged"):
        from .loadcheck import measure
        payload = measure(mode)
    else:
        raise ValueError
    preflight()
    print(json.dumps(payload))


if __name__ == "__main__":
    main(sys.argv[1])
