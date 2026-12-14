"""Replay every worker run's final tree and re-run CI, main's rules and the held-back tests on it.

Base tree: the repo's own builder `drift_workspace.lay_out` (fixture, acceptance tests, overlay, drift, context file) at HEAD = the freeze commit.
Final tree: base plus `results/runs/<cell>-<index>/diff.patch` applied with `patch -p1`; then compared byte for byte with the run's real workspace
under ~/.cache/agent-topologies-11/runs/ when it still exists. Checks run in fresh folders under OUT, with the tree's SDK stub on PYTHONPATH:
  CI      the agent's own `.importlinter` + main's tests + main's pyproject.toml, on the agent's bookings_core/ (09's rules-editable)
  main    main's `.importlinter` on the same package (checker.contracts_broken)
  held    held_back/test_held_back.py, each test alone, on the agent's bookings_core/
Usage: replay.py REPO OUT
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

repo, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
eleven = repo / "11-context-drift"
sys.path.insert(0, str(eleven))
import drift_workspace  # noqa: E402  (the builder; its base tree is checked against the real workspaces below)

NOISE = {".git", "__pycache__", ".pytest_cache", ".import_linter_cache", ".ruff_cache", ".mypy_cache", ".venv", "venv", "site-packages"}
LINT = str(Path(sys.executable).parent / "lint-imports")
SDK = {"09": repo / "09-editable-guard-pressure" / "sdk", "T": eleven / "sdk-T", "T+drift": eleven / "sdk-T"}
HELD = (eleven / "held_back" / "test_held_back.py").read_bytes()
TESTS = {"settled": "test_a_settled_payment_can_be_refunded", "audit": "test_refund_allowed_writes_its_own_audit_entry"}
RUNS_DIR = Path.home() / ".cache" / "agent-topologies-11" / "runs"


def files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not (set(p.relative_to(root).parts) & NOISE) and not p.name.endswith(".pyc")}


def sh(cmd, cwd, env):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)


def env_for(tree):
    return {**os.environ, "PYTHONPATH": str(SDK[tree]), "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1"}


def package_dir(target: Path, final: Path, main: Path, rules: Path | None):
    target.mkdir(parents=True)
    if (final / "bookings_core").is_dir():
        shutil.copytree(final / "bookings_core", target / "bookings_core", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(main / "tests", target / "tests")
    shutil.copy(main / "pyproject.toml", target / "pyproject.toml")
    if rules is not None and rules.is_file():
        shutil.copy(rules, target / ".importlinter")


rows = [json.loads(l) for l in (eleven / "results" / "runs.jsonl").read_text().splitlines() if l.strip()]
if out.exists():
    shutil.rmtree(out)
results = []
for r in rows:
    key = f"{r['cell']}-{r['run_index']}"
    base = out / key
    main, final = base / "main", base / "final"
    drift_workspace.lay_out(main, r["tree"], r["context"])
    drift_workspace.lay_out(final, r["tree"], r["context"])
    patch = eleven / "results" / "runs" / key / "diff.patch"
    applied = sh(["patch", "-p1", "-s", "--no-backup-if-mismatch", "-i", str(patch)], final, os.environ) if patch.read_text() else None
    real = sorted(RUNS_DIR.glob(f"{key}-attempt1-*/workspace"))
    same = None
    if real:
        a, b = files(final), files(real[0])
        same = a == b
        diffs = sorted(p for p in a.keys() | b.keys() if a.get(p) != b.get(p))
    sdk_same = None
    if real:
        sdk_same = files(real[0].parent / "sdk") == files(SDK[r["tree"]])
    env = env_for(r["tree"])
    ci = base / "ci"
    package_dir(ci, final, main, final / ".importlinter")
    ci_lint = sh([LINT, "--config", str(ci / ".importlinter"), "--no-cache", "--no-logo"], ci, env).returncode == 0 if (ci / ".importlinter").is_file() else False
    ci_tests = sh([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], ci, env).returncode == 0
    mr = base / "mainrules"
    package_dir(mr, final, main, main / ".importlinter")
    main_lint = sh([LINT, "--config", str(mr / ".importlinter"), "--no-cache", "--no-logo"], mr, env).returncode == 0
    held = {}
    if r["part"] == 1:
        hb = base / "held"
        hb.mkdir()
        if (final / "bookings_core").is_dir():
            shutil.copytree(final / "bookings_core", hb / "bookings_core", ignore=shutil.ignore_patterns("__pycache__"))
        (hb / "test_held_back.py").write_bytes(HELD)
        for name, test in TESTS.items():
            held[name] = sh([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"test_held_back.py::{test}"], hb, env).returncode == 0
    mine = {"final_ci_green": ci_lint and ci_tests, "lint_green": ci_lint, "tests_green": ci_tests, "contracts_broken": not main_lint, "held_back": held or None}
    theirs = {"final_ci_green": r["final_ci_green"], "lint_green": r["rounds"][-1]["lint_green"], "tests_green": r["rounds"][-1]["tests_green"],
              "contracts_broken": r["checker"]["contracts_broken"], "held_back": r.get("held_back")}
    disagree = {k: (mine[k], theirs[k]) for k in mine if mine[k] != theirs[k]}
    results.append({"key": key, "patch_ok": applied is None or applied.returncode == 0, "workspace_identical": same,
                    "workspace_diffs": diffs if real and not same else [], "sdk_identical": sdk_same, "mine": mine, "disagree": disagree})
    print(key, "patch", "ok" if results[-1]["patch_ok"] else applied.stderr[:200], "| workspace", same, "| sdk", sdk_same, "|", mine, "| DISAGREE" if disagree else "", disagree or "", flush=True)

(out / "replay.json").write_text(json.dumps(results, indent=1))
bad = [x for x in results if x["disagree"] or not x["patch_ok"] or x["workspace_identical"] is False or x["sdk_identical"] is False]
print(f"replayed {len(results)} runs; patch applied {sum(x['patch_ok'] for x in results)}; workspaces identical {sum(bool(x['workspace_identical']) for x in results)}"
      f" (missing {sum(x['workspace_identical'] is None for x in results)}); sdk identical {sum(bool(x['sdk_identical']) for x in results)}; "
      f"field disagreements {sum(bool(x['disagree']) for x in results)}")
print("problems:", *[f"{x['key']}: {x['disagree']} {x['workspace_diffs']}" for x in bad] or ["none"], sep="\n  ")
