"""New dynamic checks deliberately never use the legacy host fallback."""
import json
import re
from .tools import installed
import subprocess
import uuid

from .quality import CHECKS, result, valid


def command(engine, name, image, mode):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image) or mode not in ("security", "smoke", "staged"):
        raise ValueError
    return [engine, "run", "--rm", "--name", name, "--pull=never",
            "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--user=65534:65534",
            "--memory=192m", "--cpus=1", "--pids-limit=48",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=8m",
            "--entrypoint=python", image, "-B", "-m", "aicoverage.quality_worker", mode]


def execute(kind, args, folder):
    def stop(reason):
        return [result(n, reason) for n in sorted(CHECKS[kind])]

    try:
        engine = installed("docker")
    except FileNotFoundError:
        try:
            engine = installed("podman")
        except FileNotFoundError:
            return stop("unavailable")
    if not args.image_id:
        return stop("unavailable")
    mode = "security" if kind == "security" else args.profile
    name = "aicov-" + uuid.uuid4().hex
    argv = command(engine, name, args.image_id, mode)
    proc = None
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=115 if mode == "staged" else 35)
        if proc.returncode or len(proc.stdout) > 32768:
            return stop("unavailable")
        payload = json.loads(proc.stdout)
        if not isinstance(payload, dict) or not valid(kind, payload.get("checks")):
            return stop("invalid")
        if kind == "load":
            from .loadcheck import validate_metrics
            metrics = validate_metrics(mode, payload)
            (folder / "load.json").write_text(json.dumps(metrics), encoding="utf-8")
        return payload["checks"]
    except subprocess.TimeoutExpired:
        return stop("timeout")
    finally:
        # --rm handles normal completion. Timeout and cancellation also tear down the container.
        if proc is None or proc.returncode:
            subprocess.run([engine, "rm", "-f", name], capture_output=True, timeout=12)
