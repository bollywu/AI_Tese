"""Closed reporting schema shared by quality commands, CI and the dashboard."""
import json
import platform
import time
from importlib import metadata
import re
import subprocess
from .tools import installed
import uuid
from datetime import datetime, timezone

EXIT = {"passed": 0, "failed": 1, "incomplete": 2, "skipped": 3}
CHECKS = {"scan": {"bandit", "history", "audit", "diagnostics"},
          "security": {"policy", "privacy", "isolation"}, "load": {"smoke", "staged"}}
REASONS = {"ok", "disabled", "findings", "missing", "invalid", "unavailable", "cancelled",
           "insufficient", "timeout", "threshold", "assertion", "incomparable", "empty"}


def result(name, reason="ok", count=0):
    if reason == "ok":
        state = "passed"
    elif reason == "disabled":
        state = "skipped"
    elif reason in {"findings", "threshold", "assertion"}:
        state = "failed"
    else:
        state = "incomplete"
    return dict(name=name, status=state, reason=reason, count=count)


def valid(kind, rows):
    if not isinstance(rows, list):
        return False
    if not isinstance(kind, str) or kind not in CHECKS:
        return False
    for x in rows:
        if (not isinstance(x, dict) or set(x) != {"name", "reason", "count", "status"}
                or type(x["name"]) is not str or type(x["reason"]) is not str):
            return False
        if (kind in {"security", "load"} and x["reason"] == "ok"
                and (type(x["count"]) is not int or x["count"] < 1)):
            return False
    expected = CHECKS[kind]
    if (len(rows) != len(expected) or {x["name"] for x in rows} != expected
            or any(x["reason"] not in REASONS or type(x["count"]) is not int
                   or not 0 <= x["count"] <= 10**9
                   or x != result(x["name"], x["reason"], x["count"]) for x in rows)):
        return False
    return True


def verdict(kind, rows):
    if not valid(kind, rows):
        return "incomplete"
    states = {x["status"] for x in rows}
    if kind == "security" and "skipped" in states:
        return "incomplete"
    return next(s for s in ("incomplete", "failed", "passed", "skipped") if s in states)


def render(data):
    lines = [f"## {data['kind']} · {data['status']}", "", "| Check | Result | Reason | Count |",
             "|---|---|---|---:|"]
    for x in data["checks"]:
        lines.append("| {name} | {status} | {reason} | {count} |".format(**x))
    return "\n".join(lines) + "\n"


def read_summary(folder):
    try:
        path = folder / "quality_summary.json"
        if path.is_symlink() or folder.is_symlink() or path.stat().st_size > 16384:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if (set(data) != {"version", "run_id", "kind", "created_at", "status", "checks"}
                or type(data["version"]) is not int or data["version"] != 1
                or data["run_id"] != folder.name or not re.fullmatch(r"Q_[a-f0-9]{32}", folder.name)
                or datetime.fromisoformat(data["created_at"]).isoformat() != data["created_at"]
                or data["status"] != verdict(data["kind"], data["checks"])):
            return None
        if not valid(data["kind"], data["checks"]):
            return None
        return data
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        return None


def run(cfg, args):
    kind = args.command
    folder = cfg.runs_dir / ("Q_" + uuid.uuid4().hex)
    folder.mkdir(mode=0o700, parents=True)
    created = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    evidence = provenance(cfg.source_path, args)
    try:
        if kind == "scan":
            from .scanning import scan
            rows = scan(cfg.source_path, args, folder)
        else:
            from .isolated import execute
            rows = execute(kind, args, folder)
    except (KeyboardInterrupt, OSError, ValueError, subprocess.SubprocessError) as exc:
        reason = "cancelled" if isinstance(exc, KeyboardInterrupt) else "invalid"
        rows = [result(n, reason) for n in sorted(CHECKS[kind])]
    evidence["duration_ms"] = round((time.monotonic() - started) * 1000)
    (folder / "provenance.json").write_text(json.dumps(evidence), encoding="utf-8")
    data = dict(version=1, run_id=folder.name, kind=kind, created_at=created,
                status=verdict(kind, rows), checks=rows)
    for name, content in [("events.jsonl", "".join(json.dumps(r) + "\n" for r in rows)),
                          ("report.md", render(data)), ("quality_summary.json", json.dumps(data))]:
        temp = folder / (name + ".tmp")
        temp.write_text(content, encoding="utf-8")
        temp.replace(folder / name)
    print(folder.name)
    print(render(data))
    return EXIT[data["status"]]


def lookup(runs, run_id):
    if not re.fullmatch(r"Q_[a-f0-9]{32}", run_id):
        return None
    return read_summary(runs / run_id)


def provenance(root, args):
    """Local-only evidence. Never include environment variables, refs or file contents."""
    info = {"python": platform.python_version(), "tools": {}}
    for tool in ("bandit", "detect-secrets", "unidiff"):
        try:
            info["tools"][tool] = metadata.version(tool)
        except metadata.PackageNotFoundError:
            continue
    image = getattr(args, "image_id", None)
    if image and re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        info["image"] = image
    for field, ref in (("commit", "HEAD"), ("base", getattr(args, "base", None))):
        if ref:
            try:
                info[field] = subprocess.check_output(
                    [installed("git"), "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
                    cwd=root, timeout=5, stderr=subprocess.DEVNULL, text=True).strip()
            except (OSError, subprocess.SubprocessError):
                info[field] = None
    return info
