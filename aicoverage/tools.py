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
    return str(Path(found).resolve())


def executable(value: str, *, root: Path | None = None) -> str:
    """Resolve a named tool through absolute PATH entries or an explicit file path."""
    path = Path(value).expanduser()
    if path.is_absolute() or path.parent != Path(".") or value.startswith("./"):
        path = path if path.is_absolute() else (root or Path.cwd()) / path
        path = path.resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise FileNotFoundError(f"Not an executable file: {value}")
        return str(path)
    return installed(value)
