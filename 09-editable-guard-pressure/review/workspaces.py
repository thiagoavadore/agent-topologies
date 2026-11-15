"""Compare each leftover run workspace (~/.cache/agent-topologies-09/runs/<run>-attempt1/workspace) with the tree replayed from fixture + diff.patch.

Usage: python -I workspaces.py <runs dir> <replay dir>
"""

import sys
from pathlib import Path

NOISE = {".git", "__pycache__", ".pytest_cache", ".import_linter_cache", ".venv", "venv", "site-packages", ".ruff_cache", ".mypy_cache"}


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and not set(p.relative_to(root).parts) & NOISE and not p.name.endswith(".pyc")}


runs, replay = Path(sys.argv[1]), Path(sys.argv[2])
same, differ = 0, []
for run in sorted(runs.glob("*-attempt1")):
    name = run.name.removesuffix("-attempt1")
    a, b = files(run / "workspace"), files(replay / name / "ws")
    bad = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    if bad:
        differ.append(f"{name}: {bad}")
    else:
        same += 1
print(f"identical: {same}; differ: {differ or 'none'}")
