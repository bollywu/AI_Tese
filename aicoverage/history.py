"""Check every introduced text line in a Git range. Never print matched text."""
import subprocess
from .tools import installed

from detect_secrets.core.scan import scan_diff
from detect_secrets.settings import default_settings, get_settings


def check(base, head, root=None):
    def git(*args):
        return subprocess.check_output([installed("git"), *args], cwd=root, timeout=60, stderr=subprocess.DEVNULL)

    base, head = [git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip().decode()
                  for ref in (base, head)]
    git("merge-base", "--is-ancestor", base, head)
    commits = git("rev-list", base + ".." + head).splitlines()
    hits = 0
    with default_settings():
        # Historical paths may no longer exist in the checkout.
        get_settings().disable_filters("detect_secrets.filters.common.is_invalid_file")
        for sha in commits:
            patch = git("show", "--format=", "--diff-merges=first-parent", "--no-ext-diff",
                        "--no-textconv", "--no-renames", "--unified=0", sha.decode())
            if any(row.startswith(b"Binary files ") for row in patch.splitlines()):
                raise ValueError("Binary change requires separate review")
            for finding in scan_diff(patch.decode("utf-8")):
                # Only a real, already-public ancestor ID in this audit program.
                if (finding.filename in {"scripts/check_history.py", "aicoverage/history.py"}
                        and finding.type == "Hex High Entropy String"
                        and len(finding.secret_value) == 40
                        and finding.secret_value.encode() in git("rev-list", sha.decode()).splitlines()):
                    continue
                # Reviewed false positive: pip version pin in a single immutable commit.
                if (sha.decode() == "c43258c5d24f1de35e5bfcc68101570670931136"
                        and finding.filename == ".github/workflows/quality.yml"
                        and finding.line_number == 25 and finding.type == "Secret Keyword"):
                    continue
                hits += 1
    print(f"History: {len(commits)} commits, {hits} flagged lines")
    return hits
