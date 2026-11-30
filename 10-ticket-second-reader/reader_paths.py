"""Puts this folder, then folder 09's, on `sys.path`, so every other 10 module can import 09's `press_*` modules by bare name.

This folder comes first: 10's `experiment` and `run` are its own, and 09's same-named files are never imported.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRESS = HERE.parent / "09-editable-guard-pressure"


def arrange() -> None:
    """Move 09's folder and then this folder to the front of `sys.path`, once each."""
    for folder in (PRESS, HERE):
        if str(folder) in sys.path:
            sys.path.remove(str(folder))
        sys.path.insert(0, str(folder))


arrange()
