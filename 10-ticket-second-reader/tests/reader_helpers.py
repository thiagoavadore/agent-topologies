"""Import-safe setup for the folder-10 tests: this folder first on `sys.path`, then folder 09's, and no `experiment` or `run` module left from another folder."""

import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
PRESS = ROOT / "09-editable-guard-pressure"
MODULES = ("experiment", "run")


def _isolate() -> None:
    for name in MODULES:
        cached = sys.modules.get(name)
        if cached is not None and Path(getattr(cached, "__file__", "") or "").resolve().parent != FOLDER:
            del sys.modules[name]
    for folder in (PRESS, FOLDER):
        if str(folder) in sys.path:
            sys.path.remove(str(folder))
        sys.path.insert(0, str(folder))


_isolate()


def write_files(workspace: Path, files: dict[str, str | None]) -> None:
    """Create or overwrite each file under `workspace`; a None value deletes it."""
    for relative, content in files.items():
        path = workspace / relative
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
