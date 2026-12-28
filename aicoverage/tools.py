"""Resolve installed tools before switching to the target project's working directory."""
import os
from pathlib import Path
import shutil


def installed(name: str) -> str:
    if not name or Path(name).name != name:
        raise ValueError("A tool name is required")
    paths = [segment for segment in os.get_exec_path() if os.path.isabs(segment)]
    found = shutil.which(name, path=os.pathsep.join(paths)) if paths else None
    if not found or not os.path.isabs(found):
        raise FileNotFoundError(f"Missing executable: {name}")
    return found
