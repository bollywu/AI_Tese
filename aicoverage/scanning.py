"""Local checks only. Imported reports are data, never commands."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from .tools import installed
import sys
import time

from .quality import result


def read(path):
    if path.is_symlink() or path.stat().st_size > 8_000_000:
        raise ValueError
    data = json.loads(path.read_text(encoding="utf-8"))
    if type(data) is not dict or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError
    return data


def audit(lock, evidence, approved_digest, now):
    if (not lock.is_file() or not 0 < lock.stat().st_size <= 8_000_000
            or not evidence.is_file() or not 0 < evidence.stat().st_size <= 8_000_000):
        return result("audit", "invalid")
    raw = evidence.read_bytes()
    if hashlib.sha256(raw).hexdigest() != approved_digest:
        return result("audit", "invalid")
    doc = json.loads(raw)
    if not isinstance(doc, dict) or type(doc.get("version")) is not int or doc["version"] != 1:
        return result("audit", "invalid")
    issued, expires = doc["issued"], doc["expires"]
    if (doc["issuer"] != "reviewed-offline" or type(issued) is not int or type(expires) is not int
            or not issued <= now < expires <= issued + 7 * 86400
            or doc["lock_sha256"] != hashlib.sha256(lock.read_bytes()).hexdigest()
            or type(doc["packages"]) is not int or doc["packages"] < 1
            or type(doc["covered"]) is not int or doc["covered"] != doc["packages"]
            or type(doc["findings"]) is not int or not 0 <= doc["findings"] <= 10**9):
        return result("audit", "invalid")
    n = doc["findings"]
    return result("audit", "findings" if n else "ok", n)


def diagnostics(path, previous, folder):
    def parse(p):
        data = read(p)
        if not isinstance(data["context"], str) or not data["context"].strip():
            raise ValueError
        rows = data["diagnostics"]
        if not isinstance(rows, list):
            raise ValueError
        ids = []
        for row in rows:
            fields = tuple(row[key] for key in ("rule", "file", "symbol", "context"))
            if not all(type(s) is str and s.strip() for s in fields):
                raise ValueError
            if Path(fields[1]).is_absolute() or ".." in Path(fields[1]).parts:
                raise ValueError
            ids.append(fields)
        return data["context"], ids
    context, current = parse(path)
    counts = {"total": len(current)}
    if previous:
        old_context, old = parse(previous)
        if (old_context != context or len(set(old)) != len(old)
                or len(set(current)) != len(current)):
            return result("diagnostics", "incomparable")
        counts.update(new=len(set(current) - set(old)), retained=len(set(current) & set(old)),
                      unverified=len(set(old) - set(current)))
    (folder / "diagnostics.json").write_text(json.dumps(counts))
    return result("diagnostics", count=len(current))


def git(root, *args):
    return subprocess.check_output([installed("git"), *args], cwd=root, timeout=30, stderr=subprocess.DEVNULL)


def code(root, base, folder):
    if base:
        sha = git(root, "rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip().decode()
        git(root, "merge-base", "--is-ancestor", sha, "HEAD")
        names = git(root, "diff", "--name-only", "-z", "--diff-filter=ACMRT", sha, "--", "*.py")
    else:
        names = git(root, "ls-files", "-z", "--", "*.py")
    files = [root / os.fsdecode(s) for s in names.split(b"\0") if s]
    if not files:
        return result("bandit", "empty")
    if any(not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root) for p in files):
        return result("bandit", "invalid")
    findings = []
    for start in range(0, len(files), 100):
        batch = files[start:start+100]
        proc = subprocess.run([sys.executable, "-I", "-m", "bandit", "-q", "-f", "json",
                               *map(str, batch)], capture_output=True, timeout=90)
        if proc.returncode not in (0, 1) or not proc.stdout:
            return result("bandit", "unavailable")
        doc = json.loads(proc.stdout)
        if (not isinstance(doc, dict) or doc["errors"] or not isinstance(doc["results"], list)
                or not all(str(p) in doc["metrics"] for p in batch)):
            return result("bandit", "invalid")
        for hit in doc["results"]:
            filename = Path(hit["filename"])
            if filename not in batch:
                raise ValueError
            findings.append(dict(file=str(filename.relative_to(root)), line=int(hit["line_number"]),
                                 rule=hit["test_id"], severity=hit["issue_severity"]))
    (folder / "bandit.json").write_text(json.dumps(findings))
    # Baseline observations do not block merges.
    return result("bandit", count=len(findings))


def history(root, base):
    from .history import check
    from unidiff.errors import UnidiffParseError
    try:
        hits = check(base, "HEAD", root)
    except UnidiffParseError:
        return result("history", "invalid")
    return result("history", "findings" if hits else "ok", hits)


def scan(root, args, folder):
    checks = {
        "bandit": (True, lambda: code(root, args.base, folder)),
        "history": (args.base, lambda: history(root, args.base)),
        "audit": (args.audit or args.lock or args.approved_sha256,
                  lambda: audit(args.lock, args.audit, args.approved_sha256, time.time())
                  if args.audit and args.lock and args.approved_sha256 else result("audit", "missing")),
        "diagnostics": (args.diagnostics or args.previous,
                        lambda: diagnostics(args.diagnostics, args.previous, folder)
                        if args.diagnostics else result("diagnostics", "missing")),
    }
    rows = []
    for name, (enabled, run) in checks.items():
        try:
            rows.append(run() if enabled else result(name, "disabled"))
        except ImportError:
            rows.append(result(name, "unavailable"))
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, RecursionError):
            rows.append(result(name, "invalid"))
    return rows
