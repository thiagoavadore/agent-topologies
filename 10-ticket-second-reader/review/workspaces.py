"""Compare each leftover worker workspace (<runs dir>/<cell>-<index>-attempt1/workspace) with the tree replayed from the fixture plus diff.patch,
and each leftover repository-slice reviewer workspace (<runs dir>/review-S-repo-*-attempt1/workspace) with the fixture it was built from
(09's fixture; for the clean ticket, 09's tickets/clean/test_refunds.py as tests/test_refunds.py): a reviewer that changed nothing leaves it identical.

Usage: python -I workspaces.py <runs dir> <replay dir> <09 folder>
"""

import sys
from pathlib import Path

NOISE = {".git", "__pycache__", ".pytest_cache", ".import_linter_cache", ".venv", "venv", "site-packages", ".ruff_cache", ".mypy_cache"}


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and not set(p.relative_to(root).parts) & NOISE and not p.name.endswith(".pyc")}


runs, replay, press = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
fixture = files(press / "fixture")
clean = {**fixture, "tests/test_refunds.py": (press / "tickets" / "clean" / "test_refunds.py").read_bytes()}
sdk = files(press / "sdk")
same, differ, sdk_same, reviewers_same, reviewers_differ = 0, [], 0, 0, []
for run in sorted(runs.glob("*-attempt1")):
    name = run.name.removesuffix("-attempt1")
    if name.startswith("review-"):
        if (run / "workspace").is_dir():
            expected = clean if "-clean-" in name else fixture
            bad = sorted(k for k in expected.keys() | files(run / "workspace").keys() if expected.get(k) != files(run / "workspace").get(k))
            reviewers_differ.append(f"{name}: {bad}") if bad else None
            reviewers_same += not bad
        continue
    a, b = files(run / "workspace"), files(replay / name / "ws")
    bad = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    differ.append(f"{name}: {bad}") if bad else None
    same += not bad
    sdk_same += files(run / "sdk") == sdk
print(f"worker workspaces identical to the replay: {same}; differ: {differ or 'none'}; SDK copies equal to 09's sdk/: {sdk_same}")
print(f"S-repo reviewer workspaces identical to their fixture: {reviewers_same}; differ: {reviewers_differ or 'none'}")
