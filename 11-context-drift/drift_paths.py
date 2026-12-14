"""Puts folder 09's, then folder 10's, then this folder at the front of `sys.path`, so 11 imports 09's `press_*` and 10's `reader_*` modules by bare name.

10's `reader_paths` runs first (10's modules import it), then this folder moves to the front: 11's `experiment` and `run` are its own.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
READER = HERE.parent / "10-ticket-second-reader"

if str(READER) not in sys.path:
    sys.path.insert(0, str(READER))
import reader_paths  # noqa: E402,F401  (puts 09's and 10's folders on sys.path)


def arrange() -> None:
    """Move this folder to the front of `sys.path`, once."""
    if str(HERE) in sys.path:
        sys.path.remove(str(HERE))
    sys.path.insert(0, str(HERE))


arrange()
