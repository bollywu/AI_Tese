"""Check every introduced text line in a Git range. Never print matched text."""
import subprocess
import sys

from detect_secrets.core.scan import scan_line
from detect_secrets.settings import default_settings


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def check(base, head):
    base, head = [git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip().decode()
                  for ref in (base, head)]
    git("merge-base", "--is-ancestor", base, head)
    commits = git("rev-list", base + ".." + head).splitlines()
    hits = 0
    with default_settings():
        for sha in commits:
            patch = git("show", "--format=", "--diff-merges=first-parent", "--no-ext-diff",
                        "--no-textconv", "--no-renames", "--unified=0", sha.decode())
            for line in patch.splitlines():
                if line.startswith(b"Binary files "):
                    raise ValueError("Binary change requires separate review")
                if line.startswith(b"+"):
                    hits += int(any(scan_line(line[1:].decode("utf-8"))))
    print(f"History: {len(commits)} commits, {hits} flagged lines")
    return int(bool(hits))


if __name__ == "__main__":
    try:
        sys.exit(check(*sys.argv[1:]))
    except (ValueError, subprocess.SubprocessError):
        sys.exit("History unavailable or unsupported. Review required.")
