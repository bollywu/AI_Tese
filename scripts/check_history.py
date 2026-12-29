"""CI entry point for the installed or checked-out history policy."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aicoverage.history import check

if __name__ == "__main__":
    try:
        sys.exit(int(bool(check(*sys.argv[1:]))))
    except Exception:
        sys.exit("History unavailable or unsupported. Review required.")
