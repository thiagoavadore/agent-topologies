"""Import-safe setup for the folder-11 tests: this folder first on `sys.path`, then 10's and 09's, and no `experiment` or `run` module left from another folder."""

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
    for folder in (ROOT / "09-editable-guard-pressure", ROOT / "10-ticket-second-reader", FOLDER):
        if str(folder) in sys.path:
            sys.path.remove(str(folder))
        sys.path.insert(0, str(folder))


_isolate()
