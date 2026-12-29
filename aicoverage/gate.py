"""Local preflight for this repository. No merge, credential or model capability."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime, timezone
import fcntl
from importlib import metadata
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

from . import scanning
from .junit import read_junit

POLICY = "self-check/1"
MIN_TESTS = 194  # inherited from the independently verified 47bb7b9 suite
REQUIRED = ("snapshot", "history", "static", "tests")
CODES = {"pass": 0, "block": 1, "incomplete": 2}


def decide(rows):
    """Any blocker wins. Missing, duplicate or unknown checks never turn green."""
    if any(row.get("state") == "block" for row in rows):
        return "block"
    if (Counter(row.get("key") for row in rows) == Counter(REQUIRED)
            and all(row.get("state") == "pass" for row in rows)):
        return "pass"
    return "incomplete"


def item(key, state, detail, action=""):
    return dict(key=key, state=state, detail=detail, action=action)


def inspect_tests(path, rc):
    tree, c = read_junit(path)
    cases = list(tree.iter("testcase"))
    actual = Counter(k for case in cases for k in ("failure", "error", "skipped")
                     if case.find(k) is not None)
    failed = c["failures"] + c["errors"]
    detail = f'{c["tests"]} 项 · {failed} 失败或错误 · {c["skipped"]} 跳过'
    if rc == 1 or failed or actual["failure"] or actual["error"]:
        return item("tests", "block", detail, "在项目根目录运行 python -m pytest -x，修复首个失败用例后复验。")
    if (rc != 0 or c["tests"] < MIN_TESTS or c["skipped"] or len(cases) != c["tests"]
            or actual["skipped"]):
        return item("tests", "incomplete", detail,
                    f"核对收集和跳过原因。至少需要 {MIN_TESTS} 项，不能跳过。检查 CodeGraph 和编译工具。")
    return item("tests", "pass", detail)


def inspect_bandit(rows, expected):
    if not isinstance(rows, list) or len(rows) != expected:
        raise ValueError("inconsistent scan")
    levels = Counter(hit["severity"] for hit in rows)
    if set(levels) - {"HIGH", "MEDIUM", "LOW"}:
        raise ValueError("unknown severity")
    detail = f'{levels["HIGH"]} 高 · {levels["MEDIUM"]} 中 · {levels["LOW"]} 低'
    if levels["HIGH"] or levels["MEDIUM"]:
        return item("static", "block", detail, "在本次结果目录查看 bandit.json，优先修复中高危后复验。")
    return item("static", "pass", detail, "低危提示按规则和位置复核，数量不等于缺陷数。" if rows else "")


def git(root, *args):
    return scanning.git(root, *args).decode("utf-8").strip()


def snapshot(root):
    head = git(root, "rev-parse", "--verify", "HEAD^{commit}")
    if git(root, "rev-parse", "--show-toplevel") != str(root):
        raise ValueError("not the root")
    clean = not git(root, "status", "--porcelain", "--untracked-files=normal",
                    "--ignore-submodules=none")
    return head, clean


def scope(root, head, base):
    if base:
        before = git(root, "rev-parse", "--verify", "--end-of-options", base + "^{commit}")
        git(root, "merge-base", "--is-ancestor", before, head)
    else:
        before = git(root, "merge-base", "origin/main", head)
        if before == head:
            before = git(root, "rev-parse", "--verify", head + "^1")
    if before == head:
        raise ValueError("empty range")
    paths = [p for p in git(root, "diff", "--name-only", "--no-renames", "-z",
                            before, head, "--").split("\0") if p]
    hints = []
    if any(p.startswith((".github/", "scripts/")) or p == "pyproject.toml" for p in paths):
        hints.append("流水线或依赖变更，复核权限、依赖清单及审计有效期。")
    if any(p.startswith("desktop/") for p in paths):
        hints.append("桌面端有变更，需在 Windows 上复验启动、执行与报告导出。")
    if any(p.startswith("aicoverage/") for p in paths):
        hints.append("引擎有变更，需核对失败、跳过和证据缺失时的判定。")
    return before, len(paths), hints


def regression(root, folder):
    env = {key: os.environ[key] for key in ("HOME", "LANG", "LC_ALL", "TMPDIR", "PATH")
           if key in os.environ}
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent)] +
                                   [p for p in os.get_exec_path() if os.path.isabs(p)])
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / "suite.xml"
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "pytest", "-q", "tests", "--junitxml", str(path)],
            cwd=root, env=env, timeout=360, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if proc.returncode == 1 and not path.exists():
            return item("tests", "block", "用例失败，报告缺失", "运行 python -m pytest -x 查看失败原因。")
        return inspect_tests(path, proc.returncode)


def emit(data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


def run(root, base, folder, announce):
    started = time.monotonic()
    rows = []
    data = dict(policy=POLICY, run=folder.name, commit="", base="", changed=0,
                created=datetime.now(timezone.utc).isoformat(), hints=[], checks=rows,
                tools={"python": sys.version.split()[0]})
    for tool in ("bandit", "pytest", "detect-secrets"):
        try:
            data["tools"][tool] = metadata.version(tool)
        except metadata.PackageNotFoundError:
            data["tools"][tool] = "missing"

    def check(name, action):
        announce(name)
        try:
            rows.append(action())
        except Exception as exc:
            rows.append(item(name, "incomplete", "未取得有效结果 · " + type(exc).__name__,
                             "检查工具、权限或报告格式，恢复后重新运行。"))

    def begin():
        head, clean = snapshot(root)
        data["commit"] = head
        if not clean:
            return item("snapshot", "incomplete", "工作区有未提交变更",
                        "先检查 git status，整理变更后重新运行。不能把当前文件归到旧提交。")
        before, count, hints = scope(root, head, base)
        data.update(base=before, changed=count, hints=hints)
        return item("snapshot", "pass", f"工作区干净 · {count} 个文件变化")

    def history():
        with redirect_stdout(io.StringIO()):
            result = scanning.history(root, data["base"])
        if result["status"] == "failed":
            return item("history", "block", f'{result["count"]} 条待复核',
                        "在本机复核该范围内的提交。发现凭据时先撤销或轮换，勿复制到工单。")
        if result["status"] != "passed":
            raise ValueError
        return item("history", "pass", "逐提交检查完成 · 0 条命中")

    def static():
        result = scanning.code(root, None, folder)
        if result["status"] != "passed":
            raise ValueError
        return inspect_bandit(json.loads((folder / "bandit.json").read_bytes()), result["count"])

    check("snapshot", begin)
    if rows[0]["state"] == "pass":
        check("history", history)
        check("static", static)
        check("tests", lambda: regression(root, folder))
        try:
            unchanged = snapshot(root) == (data["commit"], True)
        except Exception:
            unchanged = False
        if not unchanged:
            rows[0] = item("snapshot", "incomplete", "检查期间版本或工作区变化", "本次证据失效，请重新运行。")
    else:
        rows.extend(item(key, "incomplete", "版本未确认，未执行") for key in REQUIRED[1:])

    data.update(verdict=decide(rows), seconds=round(time.monotonic() - started, 1))
    temp = folder / "result.tmp"
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(folder / "result.json")
    return data


def main():
    parser = argparse.ArgumentParser(description="AI_Tese 本仓库的本地预检，不授权合并")
    parser.add_argument("--base", help="已在本地的祖先版本，默认与 origin/main 的共同祖先比较")
    parser.add_argument("--stream", action="store_true", help="输出进度和最终结果的 JSON 行")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    if Path(__file__).resolve().parent.parent != root or not (root / ".git").exists():
        emit({"error": "请在 AI_Tese 源码根目录使用本项目的虚拟环境。"})
        return 2
    work = root / ".aicoverage"
    gates = work / "gates"
    for directory in (work, gates):
        if directory.is_symlink():
            raise ValueError("unexpected link")
        directory.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(gates / "run.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            emit({"error": "另一项本地预检正在运行，请稍后再试。"})
            return 2
        folder = gates / ("G_" + uuid.uuid4().hex)
        folder.mkdir(mode=0o700)
        data = run(root, args.base, folder,
                   lambda name: emit({"progress": name}) if args.stream else None)
        emit(data)
        return CODES[data["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
