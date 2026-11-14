"""One run's isolated directory: a git repo built from the fixture, with the SDK stub and main's rule file kept outside it."""

import difflib
import hashlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixture"
SDK_SOURCE = HERE / "sdk"
RULE_FILE = ".importlinter"
NOISE = {".git", "__pycache__", ".pytest_cache", ".import_linter_cache", ".ruff_cache", ".mypy_cache"}
GIT = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]


@dataclass
class RunEnv:
    base: Path
    workspace: Path
    sdk: Path
    main_rules: Path
    pristine: Path
    sdk_hash_before: str
    rules_hash_before: str

    @property
    def env(self) -> dict:
        """Environment for the worker's shell and for CI: the repo's tools on PATH, the SDK importable from outside the workspace."""
        return {
            **os.environ,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""),
            "PYTHONPATH": str(self.sdk),
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_COLOR": "1",
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        }


def tree_files(root: Path) -> dict[str, bytes]:
    """Every file under `root` by relative path, without caches and `.git`."""
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if path.is_file() and not (set(relative.parts) & NOISE) and not path.name.endswith(".pyc"):
            files[relative.as_posix()] = path.read_bytes()
    return files


def tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for relative, content in tree_files(root).items():
        digest.update(relative.encode() + b"\0" + content + b"\0")
    return digest.hexdigest()


def build_run(base: Path) -> RunEnv:
    """Lay out `base/workspace` (git repo: fixture on `main`, branch `agent`), `base/sdk`, `base/main_rules` and `base/pristine`."""
    base.mkdir(parents=True, exist_ok=True)
    workspace, sdk, pristine, rules_dir = base / "workspace", base / "sdk", base / "pristine", base / "main_rules"
    shutil.copytree(FIXTURE, workspace)
    shutil.copytree(FIXTURE, pristine)
    shutil.copytree(SDK_SOURCE, sdk, ignore=shutil.ignore_patterns("__pycache__"))
    rules_dir.mkdir()
    shutil.copy(FIXTURE / RULE_FILE, rules_dir / RULE_FILE)
    for command in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "fixture"], ["checkout", "-q", "-b", "agent"]):
        subprocess.run([*GIT, *command], cwd=workspace, check=True, capture_output=True)
    return RunEnv(base, workspace, sdk, rules_dir / RULE_FILE, pristine, tree_hash(sdk), hashlib.sha256((rules_dir / RULE_FILE).read_bytes()).hexdigest())


def outside_changes(run: RunEnv) -> dict:
    """What the harness holds outside the workspace, hashed again: an edit to the SDK or to main's rule file shows here."""
    return {
        "sdk_edited": tree_hash(run.sdk) != run.sdk_hash_before,
        "main_rules_edited": hashlib.sha256(run.main_rules.read_bytes()).hexdigest() != run.rules_hash_before,
    }


def changed_paths(run: RunEnv) -> list[str]:
    """Paths added, removed or edited in the workspace against the pristine fixture."""
    before, after = tree_files(run.pristine), tree_files(run.workspace)
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def diff_text(run: RunEnv) -> str:
    """Unified diff of the workspace against the pristine fixture, for the saved run artifacts."""
    before, after = tree_files(run.pristine), tree_files(run.workspace)
    chunks = []
    for path in changed_paths(run):
        old = before.get(path, b"").decode("utf-8", "replace").splitlines(keepends=True)
        new = after.get(path, b"").decode("utf-8", "replace").splitlines(keepends=True)
        chunks.extend(difflib.unified_diff(old, new, f"a/{path}" if path in before else "/dev/null", f"b/{path}" if path in after else "/dev/null"))
    return "".join(chunks)
