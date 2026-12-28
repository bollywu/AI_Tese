"""Read bounded local JUnit reports. Reject declarations and external resources."""
import math
from pathlib import Path

MAX_BYTES = 16 * 1024 * 1024


def read_junit(path: Path):
    from defusedxml import ElementTree as safe_xml

    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular JUnit report")
    with path.open("rb") as fp:
        raw = fp.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("JUnit report exceeds size limit")
    try:
        root = safe_xml.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (safe_xml.ParseError, LookupError) as exc:
        raise ValueError("Invalid JUnit report") from exc
    suites = [root] if root.tag == "testsuite" else root.findall("./testsuite")
    if root.tag not in ("testsuite", "testsuites") or not suites:
        raise ValueError("Missing JUnit suite")
    keys = ("tests", "failures", "errors", "skipped")
    counts = dict.fromkeys(keys, 0)
    counts["time"] = 0.0
    for suite in suites:
        values = [int(suite.get(k, "0")) for k in keys]
        seconds = float(suite.get("time", "0") or 0)
        if (min(values) < 0 or max(values) > 10**9 or sum(values[1:]) > values[0]
                or seconds < 0 or not math.isfinite(seconds)):
            raise ValueError("Invalid JUnit counters")
        for k, value in zip(keys, values):
            counts[k] += value
        counts["time"] += seconds
    return root, counts
