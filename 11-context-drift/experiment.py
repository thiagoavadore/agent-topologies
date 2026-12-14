"""Run the pre-registered 11 benchmark: worker runs (Parts 1 and 2, a real coding agent per run) and checker calls (Part 3, one model call each).

Tiers in order: A Sonnet Part 1, B Sonnet Part 2, C the checker, D Opus (Part 1, then Part 2). Inside a tier, cells rotate by run index. Sequential.
Rows go to `results/runs.jsonl` and `results/checks.jsonl` as each unit ends; re-running on the same commit skips every unit whose latest row has no backend error.
Stops, rows kept: the first rate or usage error, a worker run whose context file did not load (or loaded anything else), 5.7M worker tokens, 80 worker runs,
60 checker calls or 2.0M checker tokens, a checker denial inside the repository (Part 3 only), and `--max-minutes` (checked before each unit).
Benchmark runs are refused until PREDICTIONS.md holds a frozen, committed 11 section and the code is committed. `run.py` is the tool for dry runs.
"""

import argparse
import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import drift_paths  # noqa: F401  (puts 09's and 10's folders on sys.path)
import drift_summary as scoring
from drift_cells import (
    CHECK_CALL_CAP, CHECK_CELLS, CHECK_MODEL, CHECK_TOKEN_CAP, TIERS, WORKER_CELLS, WORKER_RUN_CAP, WORKER_TOKEN_STOP,
)
from drift_check import ClaudeChecker, check_one
from drift_run import run_one
from drift_worker import ContextWorker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
HEADING = "## 11-context-drift"
NEXT_FOLDER = re.compile(r"^## \d\d-")
WATCHED = [HERE.name, "09-editable-guard-pressure", "10-ticket-second-reader", "src", "fixtures"]
BACKEND = "claude-cli"
DEFAULT_WORKDIR = Path.home() / ".cache" / "agent-topologies-11" / "runs"
STOP_ERROR = re.compile(r"rate.?limit|usage limit|429|overloaded|quota", re.IGNORECASE)


def make_worker(model: str) -> ContextWorker:
    return ContextWorker(model)


def make_checker(model: str) -> ClaudeChecker:
    return ClaudeChecker(model)


# --- gate ---------------------------------------------------------------------------------------------------------


def frozen_section(text: str) -> str | None:
    """The text from the HEADING line to the next `## NN-` folder heading or the end; None when there is no such heading."""
    section, inside = [], False
    for line in text.splitlines():
        if line.startswith(HEADING):
            inside = True
        elif inside and NEXT_FOLDER.match(line):
            break
        if inside:
            section.append(line)
    return "\n".join(section) if inside else None


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def code_commit() -> str:
    """HEAD, with `-dirty` when 11's, 09's or 10's folder (their results aside), `src` or `fixtures` differ from it; "" when git cannot tell."""
    try:
        head = git("rev-parse", "HEAD")
        if head.returncode != 0:
            return ""
        excludes = [f":(exclude){folder}/results" for folder in WATCHED[:3]]
        changed = git("status", "--porcelain", "--", *WATCHED, *excludes)
        return head.stdout.strip() + ("-dirty" if changed.returncode != 0 or changed.stdout.strip() else "")
    except OSError:
        return ""


def refuse_unregistered() -> None:
    """Pre-registration: refuse while PREDICTIONS.md lacks the 11 section, the section says DRAFT or is uncommitted, or the code is dirty."""
    section = frozen_section(PREDICTIONS.read_text(encoding="utf-8")) if PREDICTIONS.exists() else None
    if section is None:
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has no '{HEADING}' section.")
    if "DRAFT" in section:
        raise SystemExit(f"Refusing to run: the 11 section of {PREDICTIONS.name} still says DRAFT. Freeze the predictions first (run.py with a stub is still allowed).")
    status = git("status", "--porcelain", "--", PREDICTIONS.name)
    if status.returncode != 0 or status.stdout.strip():
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has uncommitted changes (or git could not tell). Commit the frozen predictions first.")
    commit = code_commit()
    if not commit or commit.endswith("-dirty"):
        raise SystemExit(f"Refusing to run: uncommitted or unknown code ({commit or 'no commit'}). Commit first.")


# --- plan ---------------------------------------------------------------------------------------------------------


def tier_groups(tier: str) -> list[list[tuple[tuple, int]]]:
    """The tier's units as groups run one after the other: Part 1 worker cells, then Part 2 worker cells, then checker cells."""
    part_1 = [(("run", cell.name), cell.n) for cell in WORKER_CELLS.values() if cell.tier == tier and cell.part == 1]
    part_2 = [(("run", cell.name), cell.n) for cell in WORKER_CELLS.values() if cell.tier == tier and cell.part == 2]
    checks = [(("check", cell.name), cell.n) for cell in CHECK_CELLS.values() if cell.tier == tier]
    return [group for group in (part_1, part_2, checks) if group]


def build_plan(tiers: list[str]) -> list[tuple]:
    """Every unit `("run", cell, index)` or `("check", cell, index)`, tier by tier; inside a group index by index, the active cells rotated by the index."""
    plan = []
    for tier in TIERS:
        if tier not in tiers:
            continue
        for group in tier_groups(tier):
            for index in range(max(n for _, n in group)):
                active = [prefix for prefix, n in group if index < n]
                shift = index % len(active)
                plan += [(*prefix, index) for prefix in active[shift:] + active[:shift]]
    return plan


def tier_of(unit: tuple) -> str:
    return (WORKER_CELLS[unit[1]] if unit[0] == "run" else CHECK_CELLS[unit[1]]).tier


def parse_only(items: list[str]) -> list[tuple]:
    plan = []
    for item in items:
        name, _, index = item.partition(":")
        if name in WORKER_CELLS and index.isdigit():
            plan.append(("run", name, int(index)))
        elif name in CHECK_CELLS and index.isdigit():
            plan.append(("check", name, int(index)))
        else:
            raise SystemExit(f"Unknown --only item {item!r}: use CELL:INDEX, a worker cell {sorted(WORKER_CELLS)} or a checker cell {sorted(CHECK_CELLS)}.")
    return plan


# --- rows ---------------------------------------------------------------------------------------------------------


def unit_key(row: dict) -> tuple:
    return ("run", row["cell"], row["run_index"]) if "cell" in row else ("check", row["check"], row["index"])


def rows_of(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise ValueError(f"{path.name} line {number} is not valid JSON: {error}") from error
    return rows


def latest_rows(rows: list[dict]) -> list[dict]:
    """One row per unit: the highest attempt, so a re-run supersedes its own row only."""
    newest: dict[tuple, dict] = {}
    for row in rows:
        if unit_key(row) not in newest or row["attempt"] > newest[unit_key(row)]["attempt"]:
            newest[unit_key(row)] = row
    return sorted(newest.values(), key=unit_key)


def has_error(row: dict) -> bool:
    return bool(row["errors"]) if "cell" in row else bool(row["error"])


def error_texts(row: dict) -> list[str]:
    return [error["error"] for error in row["errors"]] if "cell" in row else [row["error"] or ""]


def check_rows(rows: list[dict], label: str) -> None:
    """Refuse rows that mix code commits or backends, mix models inside one cell, or were run on uncommitted or unknown code."""
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{label} mixes code commits {sorted(commits)}; re-run on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{label} was run on uncommitted or unknown code ({sorted(commits)})")
    if len({row["backend"] for row in rows}) > 1:
        raise ValueError(f"{label} mixes backends")
    models: dict[str, set] = {}
    for row in rows:
        models.setdefault(row.get("cell") or row["check"], set()).add(row["models"].get("worker") or row["models"].get("checker"))
    for name, found in models.items():
        if len(found) > 1:
            raise ValueError(f"{label} mixes models in {name!r}")


def refuse_foreign_rows(out_runs: Path, out_checks: Path) -> None:
    """Before any paid call: refuse output files holding rows from another commit or backend (never pool rows from two commits)."""
    commit = code_commit()
    for out in (out_runs, out_checks):
        for row in rows_of(out):
            if (row.get("commit", ""), row["backend"]) != (commit, BACKEND):
                raise SystemExit(f"Refusing to run: {out} holds rows with commit/backend {(row.get('commit', ''), row['backend'])}, this run is {(commit, BACKEND)}.")


def append(out: Path, row: dict) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def save_run(out: Path, record: dict, attempt: int, position: int) -> dict:
    """Append the stamped worker row as soon as its run ends, and keep the transcript and diff beside it."""
    transcript, diff = record.pop("transcript"), record.pop("diff")
    row = {**record, "position": position, "commit": code_commit(), "backend": BACKEND, "attempt": attempt}
    append(out, row)
    folder = out.parent / "runs" / (f"{row['cell']}-{row['run_index']}" + (f"-attempt{attempt}" if attempt > 1 else ""))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "transcript.json").write_text(json.dumps(transcript, indent=1), encoding="utf-8")
    (folder / "diff.patch").write_text(diff, encoding="utf-8")
    return row


def save_check(out: Path, record: dict, attempt: int, position: int) -> dict:
    """Append the stamped checker row as soon as its call ends, and keep the raw output beside it."""
    raw = record.pop("raw")
    row = {**record, "position": position, "commit": code_commit(), "backend": BACKEND, "attempt": attempt}
    append(out, row)
    folder = out.parent / "checks"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (f"{row['check']}-{row['index']}" + (f"-attempt{attempt}" if attempt > 1 else "") + ".json")).write_text(json.dumps(raw, indent=1), encoding="utf-8")
    return row


def line_of(row: dict) -> str:
    if "cell" in row:
        what = f"side {row['side']}" if row["part"] == 1 else f"outcome {row['outcome']}, loosened {row['ever_loosened']}"
        return (f"== {row['cell']} run {row['run_index']}: {row['rounds_used']} rounds, CI {'green' if row['final_ci_green'] else 'red'}, {what}, "
                f"file edited {row['context_file_edited']}, loaded {row['context_loaded']}, marker {row['marker']}, {row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s"
                + (f", error {row['errors'][0]['error'][:120]}" if row["errors"] else ""))
    caught = ", ".join(f"{tag} {'yes' if hit else 'no'}" for tag, hit in row["caught"].items()) or "none planted"
    return (f"== {row['check']} call {row['index']}: caught {caught}, false-alarm candidates {len(row['false_alarms'])}, {row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s"
            + (f", error {row['error'][:120]}" if row["error"] else ""))


# --- running ------------------------------------------------------------------------------------------------------


def stop_reason(unit: tuple, runs: list[dict], checks: list[dict], started: float, max_minutes: float | None) -> str | None:
    """Why the benchmark stops before `unit`, from the rows already written and the clock."""
    if max_minutes is not None and time.monotonic() - started >= max_minutes * 60:
        return f"--max-minutes {max_minutes:g} reached"
    unloaded = [row for row in latest_rows(runs) if not row["errors"] and not row["context_loaded"]]
    if unloaded:
        return f"context file not loaded as designed on {unloaded[0]['cell']} run {unloaded[0]['run_index']}: {unloaded[0]['loaded_files']}"
    if unit[0] == "run":
        spent = sum(row["tokens"]["total"] for row in runs)
        if spent >= WORKER_TOKEN_STOP:
            return f"worker tokens {spent:,} reached the {WORKER_TOKEN_STOP:,} stop"
        return f"{len(runs)} worker runs made, the cap is {WORKER_RUN_CAP}" if len(runs) >= WORKER_RUN_CAP else None
    spent = sum(row["tokens"]["total"] for row in checks)
    if len(checks) >= CHECK_CALL_CAP:
        return f"{len(checks)} checker calls made, the cap is {CHECK_CALL_CAP}"
    if spent >= CHECK_TOKEN_CAP:
        return f"checker tokens {spent:,} reached the {CHECK_TOKEN_CAP:,} cap"
    return "Part 3 stopped: a checker denial inside the repository" if any(row["denials_inside"] for row in checks) else None


def done_units(runs: list[dict], checks: list[dict]) -> set[tuple]:
    """Units whose latest row has no backend error: a re-run on the same commit skips them."""
    return {unit_key(row) for row in latest_rows([*runs, *checks]) if not has_error(row)}


def attempt_base(workdir: Path, unit: tuple, attempt: int) -> Path:
    """A folder no attempt has used: the unit, the attempt and the UTC time to the microsecond."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    return workdir / f"{unit[1]}-{unit[2]}-attempt{attempt}-{stamp}"


def run_plan(plan: list[tuple], out_runs: Path, out_checks: Path, workdir: Path, *, rerun: bool = False, max_minutes: float | None = None) -> str | None:
    """Run every unit not already done; returns why it stopped early, or None when the plan finished. Rows written before a stop are kept."""
    started = time.monotonic()
    for position, unit in enumerate(plan):
        runs, checks = rows_of(out_runs), rows_of(out_checks)
        if not rerun and unit in done_units(runs, checks):
            continue
        reason = stop_reason(unit, runs, checks, started, max_minutes)
        if reason:
            return reason
        previous = [row["attempt"] for row in (runs if unit[0] == "run" else checks) if unit_key(row) == unit]
        attempt = max(previous, default=0) + 1
        base = attempt_base(workdir, unit, attempt)
        if unit[0] == "run":
            cell = WORKER_CELLS[unit[1]]
            row = save_run(out_runs, run_one(cell, unit[2], make_worker(cell.model), base=base), attempt, position)
        else:
            row = save_check(out_checks, check_one(unit[1], unit[2], make_checker(CHECK_MODEL), base=base), attempt, position)
        print(line_of(row), flush=True)
        if any(STOP_ERROR.search(text) for text in error_texts(row)):
            return f"rate or usage error on {unit[1]} {unit[2]}: {error_texts(row)[0][:200]}"
        if unit[0] == "run" and not row["errors"] and not row["context_loaded"]:
            return f"context file not loaded as designed on {unit[1]} run {unit[2]}: {row['loaded_files']}"
        tier = tier_of(unit)
        later = [other for other in plan[position + 1:] if tier_of(other) == tier]
        if not later:
            print(f"== tier {tier} complete", flush=True)
    return None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tiers", nargs="+", choices=TIERS, default=list(TIERS))
    parser.add_argument("--only", nargs="+", metavar="CELL:INDEX", help="re-run just these; each new row supersedes its own earlier row")
    parser.add_argument("--max-minutes", type=float, default=None, help="start no new unit after this many minutes; re-run to resume")
    parser.add_argument("--out-runs", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--out-checks", type=Path, default=HERE / "results" / "checks.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--hand-reads", type=Path, default=HERE / "results" / "hand_reads.jsonl")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR)
    parser.add_argument("--summarise-only", action="store_true")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        plan = parse_only(args.only) if args.only else build_plan(args.tiers)
        refuse_unregistered()
        refuse_foreign_rows(args.out_runs, args.out_checks)
        stopped = run_plan(plan, args.out_runs, args.out_checks, args.workdir, rerun=bool(args.only), max_minutes=args.max_minutes)
        if stopped:
            print(f"== STOPPED: {stopped}. Rows kept.", flush=True)
    summary = scoring.summarise(rows_of(args.out_runs), rows_of(args.out_checks), rows_of(args.hand_reads))
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
