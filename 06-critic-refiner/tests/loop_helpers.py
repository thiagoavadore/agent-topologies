"""Import-safe setup for the folder-06 tests.

Other folders also have modules named `experiment` and `run`, so importing this module first puts this folder at
the front of `sys.path` and drops any same-named module cached from another folder.
"""

import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
MODULES = ("experiment", "run", "loop", "loop_rubric", "loop_prompts", "loop_oracle", "loop_metrics")


def _isolate() -> None:
    for name in MODULES:
        cached = sys.modules.get(name)
        if cached is not None and Path(getattr(cached, "__file__", "") or "").resolve().parent != FOLDER:
            del sys.modules[name]
    for path in (str(ROOT / "tests"), str(FOLDER)):
        if path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)


_isolate()
