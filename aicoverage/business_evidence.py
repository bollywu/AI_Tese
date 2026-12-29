"""Validate native test reports. This is test evidence, not a release authorization."""
import argparse
import json
from pathlib import Path

from .junit import read_junit

LIMIT = 32 * 1024 * 1024


def junit(paths):
    total = dict(tests=0, failures=0, errors=0, skipped=0)
    seen = set()
    for path in paths:
        tree, c = read_junit(path)
        cases = list(tree.iter("testcase"))
        if len(cases) != c["tests"]:
            raise ValueError("Case count mismatch")
        for tag, key in (("failure", "failures"), ("error", "errors"), ("skipped", "skipped")):
            if sum(case.find(tag) is not None for case in cases) != c[key]:
                raise ValueError("Case outcomes mismatch")
        # A test cannot be both failed and skipped. Class + name identify the native case.
        for case in cases:
            identity = (case.get("classname", ""), case.get("name", ""))
            if not identity[1] or identity in seen:
                raise ValueError("Missing or repeated case identity")
            seen.add(identity)
            if sum(case.find(tag) is not None for tag in ("failure", "error", "skipped")) > 1:
                raise ValueError("Conflicting case outcome")
        for key in total:
            total[key] += c[key]
    return total


def go_json(paths):
    if len(paths) != 1:
        raise ValueError("Expected a single complete go test stream")
    path = paths[0]
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("Invalid Go report")
    packages, tests, started, closed = {}, {}, set(), set()
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("Invalid event")
        package, action, name = row.get("Package"), row.get("Action"), row.get("Test")
        if not isinstance(package, str) or not package or not isinstance(action, str):
            raise ValueError("Missing event identity")
        if action not in ("start", "run", "pause", "cont", "pass", "fail", "skip", "output", "build-output", "build-fail"):
            raise ValueError("Unknown Go action")
        if action == "start" and name is None:
            if package in started:
                raise ValueError("Repeated package")
            started.add(package)
        if name is not None:
            if not isinstance(name, str) or not name:
                raise ValueError("Invalid test identity")
            identity = (package, name)
            if action == "run":
                if identity in closed:
                    raise ValueError("Repeated test")
                closed.add(identity)
            if action in ("pass", "fail", "skip"):
                if identity in tests or identity not in closed:
                    raise ValueError("Missing run or repeated outcome")
                tests[identity] = action
        elif action in ("pass", "fail", "skip"):
            if package in packages or package not in started:
                raise ValueError("Missing package start or repeated outcome")
            packages[package] = action
    if set(packages) != started or set(tests) != closed or not packages:
        raise ValueError("Incomplete Go stream")
    if any(pkg not in packages for pkg, name in tests):
        raise ValueError("Unclosed package")
    if any(state == "fail" and packages[pkg] != "fail" for (pkg, name), state in tests.items()):
        raise ValueError("Contradictory package result")
    return dict(tests=len(tests), failures=sum(v == "fail" for v in tests.values()),
                errors=sum(v == "fail" for v in packages.values()),
                skipped=sum(v == "skip" for v in tests.values()))


def summarize(kind, paths, exit_code):
    counts = (junit if kind == "junit" else go_json)(paths)
    if counts["failures"] or counts["errors"]:
        state = "blocked"
    elif exit_code != 0 or counts["tests"] == 0 or counts["skipped"]:
        state = "incomplete"
    else:
        state = "passed"
    return dict(version=1, kind="native-test-evidence", status=state, counts=counts,
                scope="supplied reports only", exit_code=exit_code)


def main():
    parser = argparse.ArgumentParser(description="汇总原生测试证据，不能替代业务发布门禁")
    parser.add_argument("--format", choices=("junit", "go-json"), required=True)
    parser.add_argument("--report", type=Path, action="append", required=True)
    parser.add_argument("--exit-code", type=int, required=True,
                        help="原始测试命令的真实退出码，不可填写推测值")
    args = parser.parse_args()
    try:
        if (not 0 <= args.exit_code <= 255 or len(args.report) > 10000
                or len({p.resolve() for p in args.report}) != len(args.report)):
            raise ValueError("Invalid input")
        data = summarize(args.format, args.report, args.exit_code)
    except (OSError, ValueError, TypeError, KeyError):
        data = dict(version=1, kind="native-test-evidence", status="incomplete",
                    reason="invalid-or-missing-evidence")
    print(json.dumps(data, ensure_ascii=False))
    return {"passed": 0, "blocked": 1, "incomplete": 2}[data["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
