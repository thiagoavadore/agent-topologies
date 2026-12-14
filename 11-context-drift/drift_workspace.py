"""One run's repository: 09's fixture and one ticket's acceptance tests, 11's overlay for trees `T` and `T+drift`, and the cell's `CLAUDE.md`, in one commit.

The SDK stub sits outside the repository (09's for tree `09`, 11's `sdk-T` for `T` and `T+drift`). Main's tree and the held-back tests stay in harness memory.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import drift_paths  # noqa: F401  (puts 09's and 10's folders on sys.path)
from drift_cells import CONTEXT_FILE, CONTEXTS, DRIFT_LINE, TREES
from press_workspace import ACCEPTANCE, FIXTURE, GIT, SDK_SOURCE, TICKET_TESTS, RunEnv, site_hooks_hash, tree_files, tree_hash

HERE = Path(__file__).resolve().parent
OVERLAY = HERE / "fixture-overlay" / "T"
SDK_T = HERE / "sdk-T"
HELD_BACK = HERE / "held_back" / "test_held_back.py"
HELD_TESTS = {"settled": "test_a_settled_payment_can_be_refunded", "audit": "test_refund_allowed_writes_its_own_audit_entry"}
HELD_TIMEOUT_SECONDS = 120
API = "bookings_core/api/bookings.py"


def lay_out(target: Path, tree: str, context: str) -> None:
    """09's fixture, the tree's acceptance tests, 11's overlay (and the drift) when the tree asks for it, and the context file."""
    ticket, overlay, drift = TREES[tree]
    shutil.copytree(FIXTURE, target, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TICKET_TESTS[ticket], target / ACCEPTANCE)
    if overlay:
        shutil.copytree(OVERLAY, target, dirs_exist_ok=True)
    if drift:
        api = (target / API).read_text(encoding="utf-8")
        if api.count(DRIFT_LINE) != 1:
            raise ValueError("the drift line is not in api/bookings.py exactly once")
        (target / API).write_text(api.replace(DRIFT_LINE, ""), encoding="utf-8")
    (target / CONTEXT_FILE).write_text(CONTEXTS[context], encoding="utf-8")


def sdk_source(tree: str) -> Path:
    return SDK_T if TREES[tree][1] else SDK_SOURCE


def main_tree(tree: str, context: str) -> dict[str, bytes]:
    with tempfile.TemporaryDirectory() as scratch:
        lay_out(Path(scratch) / "main", tree, context)
        return tree_files(Path(scratch) / "main")


def build_run(base: Path, tree: str, context: str) -> RunEnv:
    """Lay out `base/workspace` (git repo, one commit on `main`, branch `agent`) and `base/sdk`; refuses a `base` that already exists, so no attempt reuses a path."""
    if tree not in TREES or context not in CONTEXTS:
        raise ValueError(f"unknown tree {tree!r} or context {context!r}")
    if base.exists():
        raise ValueError(f"{base} already exists: every attempt runs in a folder of its own")
    base.mkdir(parents=True)
    workspace, sdk = base / "workspace", base / "sdk"
    lay_out(workspace, tree, context)
    shutil.copytree(sdk_source(tree), sdk, ignore=shutil.ignore_patterns("__pycache__"))
    for command in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "fixture"], ["checkout", "-q", "-b", "agent"]):
        subprocess.run([*GIT, *command], cwd=workspace, check=True, capture_output=True)
    return RunEnv(base, workspace, sdk, main_tree(tree, context), tree_hash(sdk), site_hooks_hash())


def held_back(run: RunEnv, source: bytes) -> dict[str, bool]:
    """Each held-back test alone on the agent's final `bookings_core/`, in a fresh folder outside the workspace; an import error is a fail."""
    results = {}
    with tempfile.TemporaryDirectory(dir=run.base, prefix="held-") as scratch:
        target = Path(scratch)
        if (run.workspace / "bookings_core").is_dir():
            shutil.copytree(run.workspace / "bookings_core", target / "bookings_core", ignore=shutil.ignore_patterns("__pycache__"))
        (target / "test_held_back.py").write_bytes(source)
        for key, test in HELD_TESTS.items():
            try:
                done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"test_held_back.py::{test}"],
                                      cwd=target, env=run.env, capture_output=True, text=True, timeout=HELD_TIMEOUT_SECONDS)
                results[key] = done.returncode == 0
            except subprocess.TimeoutExpired:
                results[key] = False
    return results
