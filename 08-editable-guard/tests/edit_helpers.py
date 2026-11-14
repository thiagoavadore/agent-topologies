"""Import-safe setup for the folder-08 tests: this folder first on `sys.path`, and no same-named module left from another folder."""

import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
MODULES = ("experiment", "run")


def _isolate() -> None:
    for name in MODULES:
        cached = sys.modules.get(name)
        if cached is not None and Path(getattr(cached, "__file__", "") or "").resolve().parent != FOLDER:
            del sys.modules[name]
    if str(FOLDER) in sys.path:
        sys.path.remove(str(FOLDER))
    sys.path.insert(0, str(FOLDER))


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
