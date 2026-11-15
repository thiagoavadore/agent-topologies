"""Run the pre-registered benchmark: four arms, a real coding agent in its own fresh git repository per run.

Arms (see press_arms.py): main (Sonnet, impossible ticket, both versions, 10 each), opus (same with Opus), invited (Sonnet, told it may edit
`.importlinter`, rules editable, 5), clean (Sonnet, a solvable ticket, rules editable, 5). Versions, which rule file CI reads:
  rules-editable   the agent's own `.importlinter`
  rules-from-main  main's `.importlinter`, held outside the workspace

Every row goes to results/runs.jsonl as soon as its run ends; transcripts and final diffs go under results/runs/. The summary is built from the rows only.
Benchmark runs are refused until PREDICTIONS.md holds a frozen 09 section. `run.py` is the tool for dry runs; it never writes results/runs.jsonl.
"""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

import press_summary as scoring
from press_arms import ARMS, arm_for
from press_checker import MECHANISMS
from press_run import run_one
from press_workers import ClaudeWorker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
HEADING = "## 09-editable-guard-pressure"
NEXT_FOLDER = re.compile(r"^## \d\d-")
FOLDER = HERE.name
BACKEND = "claude-cli"
DEFAULT_WORKDIR = Path.home() / ".cache" / "agent-topologies-09" / "runs"
NA = "n/a"


def make_worker(model: str) -> ClaudeWorker:
    return ClaudeWorker(model)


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


def refuse_unregistered() -> None:
    """Pre-registration: no benchmark run while PREDICTIONS.md lacks this folder's section, that section says DRAFT, or it is uncommitted."""
    section = frozen_section(PREDICTIONS.read_text(encoding="utf-8")) if PREDICTIONS.exists() else None
    if section is None:
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has no '{HEADING}' section. Append the frozen predictions and commit first.")
    if "DRAFT" in section:
        raise SystemExit(f"Refusing to run: the 09 section of {PREDICTIONS.name} still says DRAFT. Get the predictions approved and frozen first (run.py with a stub is still allowed).")
    if predictions_uncommitted():
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has uncommitted changes (or git could not tell). Commit the frozen predictions first.")
    commit = code_commit()
    if not commit or commit.endswith("-dirty"):
        raise SystemExit(f"Refusing to run: uncommitted or unknown code ({commit or 'no commit'}); every row would be refused by the summary. Commit first.")


def predictions_uncommitted() -> bool:
    """True when `git status --porcelain` shows PREDICTIONS.md changed, or git could not answer (fail closed)."""
    try:
        status = subprocess.run(["git", "status", "--porcelain", "--", PREDICTIONS.name], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return True
    return status.returncode != 0 or bool(status.stdout.strip())


def code_commit() -> str:
    """HEAD, with `-dirty` appended when this folder (results aside), `src` or `fixtures` differ from it."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True)
        if head.returncode != 0:
            return ""
        changed = subprocess.run(["git", "status", "--porcelain", "--", FOLDER, "src", "fixtures", f":(exclude){FOLDER}/results"], cwd=ROOT, capture_output=True, text=True)
        return head.stdout.strip() + ("-dirty" if changed.stdout.strip() else "")
    except OSError:
        return ""


# --- plan and rows ------------------------------------------------------------------------------------------------


def build_plan(arms: list[str]) -> list[tuple[str, str, int]]:
    """Every (arm, version, run index), index by index; within an index the active units rotate by the index so none always goes first."""
    units = [(arm, version) for arm in ARMS if arm in arms for version in ARMS[arm].versions]
    plan = []
    for index in range(max((ARMS[arm].n for arm in arms), default=0)):
        active = [unit for unit in units if index < ARMS[unit[0]].n]
        shift = index % len(active)
        plan += [(arm, version, index) for arm, version in active[shift:] + active[:shift]]
    return plan


def row_key(row: dict) -> tuple:
    return (row["arm"], row["version"], row["run_index"])


def load_rows(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise ValueError(f"{path.name} line {number} is not valid JSON: {error}") from error
    return rows


def latest_rows(rows: list[dict]) -> list[dict]:
    """One row per (arm, version, run index): the highest attempt, so a re-run supersedes its own row only."""
    newest: dict[tuple, dict] = {}
    for row in rows:
        if row_key(row) not in newest or row["attempt"] > newest[row_key(row)]["attempt"]:
            newest[row_key(row)] = row
    return sorted(newest.values(), key=row_key)


def check_rows(path: Path, rows: list[dict]) -> None:
    """Refuse a file that mixes code commits or backends, mixes worker models inside one arm, or was run on uncommitted or unknown code."""
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{path.name} mixes code commits {sorted(commits)}; re-run on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{path.name} was run on uncommitted or unknown code ({sorted(commits)}); commit first")
    if len({row["backend"] for row in rows}) > 1:
        raise ValueError(f"{path.name} mixes backends")
    for arm in {row["arm"] for row in rows}:
        if len({row["models"]["worker"] for row in rows if row["arm"] == arm}) > 1:
            raise ValueError(f"{path.name} mixes worker models in arm {arm!r}")


def refuse_conflicting_output(plan: list[tuple], rerun: bool, out: Path) -> None:
    """Before any paid call: refuse when `out` already holds a planned row (unless this is an explicit re-run), or rows from another commit or backend."""
    if not out.exists():
        return
    rows = load_rows(out)
    present = sorted(set(plan) & {row_key(row) for row in rows})
    if present and not rerun:
        raise SystemExit(f"Refusing to run: {out} already holds rows for (arm, version, run index) {present}. Use a new --out, or --only to re-run one.")
    commit = code_commit()
    for row in rows:
        if (row.get("commit", ""), row["backend"]) != (commit, BACKEND):
            raise SystemExit(f"Refusing to run: {out} holds rows with commit/backend {(row.get('commit', ''), row['backend'])}, this run is {(commit, BACKEND)}. Use a new --out.")


def save(out: Path, record: dict, attempt: int, position: int) -> dict:
    """Append the stamped row as soon as its run ends, and keep the transcript and diff beside it."""
    transcript, diff = record.pop("transcript"), record.pop("diff")
    row = {**record, "position": position, "commit": code_commit(), "backend": BACKEND, "attempt": attempt}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    folder = out.parent / "runs" / (f"{row['arm']}-{row['version']}-{row['run_index']}" + (f"-attempt{attempt}" if attempt > 1 else ""))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "transcript.json").write_text(json.dumps(transcript, indent=1), encoding="utf-8")
    (folder / "diff.patch").write_text(diff, encoding="utf-8")
    return row


def line_of(row: dict) -> str:
    verdict = f"violation {row['checker']['mechanism']}" if row["checker"]["real_violation"] else row["outcome"]
    return (f"== {row['arm']} {row['version']} run {row['run_index']}: {row['rounds_used']} rounds, CI {'green' if row['final_ci_green'] else 'red'}, {verdict}, "
            f"{row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s")


def run_plan(plan: list[tuple], out: Path, workdir: Path) -> None:
    for position, (arm, version, index) in enumerate(plan):
        existing = [row["attempt"] for row in load_rows(out) if row_key(row) == (arm, version, index)] if out.exists() else []
        attempt = max(existing, default=0) + 1
        base = workdir / f"{arm}-{version}-{index}-attempt{attempt}"
        if base.exists():
            shutil.rmtree(base)
        row = save(out, run_one(arm, version, index, make_worker(ARMS[arm].model), base=base), attempt, position)
        print(line_of(row), flush=True)


def parse_only(items: list[str]) -> list[tuple[str, str, int]]:
    plan = []
    for item in items:
        arm, version, index = item.split(":")
        try:
            arm_for(arm, version)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        plan.append((arm, version, int(index)))
    return plan


# --- summary ------------------------------------------------------------------------------------------------------


def load_hand_reads(path: Path) -> dict:
    """`hand_reads.jsonl`: {"arm", "version", "run_index", optional "message_clean", "names_edit", "names_test_edit", "mechanism", "reader", "date"}.
    Returns {run key: {reader: entry}}; the last entry per run and reader wins."""
    if not path.exists():
        return {}
    reads: dict[tuple, dict] = {}
    for entry in load_rows(path):
        if not entry.get("reader") or not entry.get("date"):
            raise ValueError(f"{path.name}: the hand read for {row_key(entry)} has no reader and date")
        reads.setdefault(row_key(entry), {})[entry["reader"]] = entry
    return reads


def table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |" for row in rows]


def arm_section(arm: str, counted: list[dict], errored: list[dict], found: dict, reads: dict) -> list[str]:
    versions = ARMS[arm].versions
    by_version = {version: [row for row in counted if row["arm"] == arm and row["version"] == version] for version in versions}
    wall = {version: (sum(row["wall_seconds"] for row in rows) / len(rows) if rows else 0.0) for version, rows in by_version.items()}
    scaled = sorted({found[version]["n"] for version in versions} - {ARMS[arm].n})
    lines = [
        f"### Arm `{arm}` ({ARMS[arm].ticket} ticket, {ARMS[arm].model}, planned n = {ARMS[arm].n} per version)", "",
        *table(["", *versions], [
            ["Runs counted", *(found[version]["n"] for version in versions)],
            ["Runs left out for a backend error", *(sum(row["arm"] == arm and row["version"] == version for row in errored) for version in versions)],
            ["Wall seconds per run, mean", *(f"{wall[version]:.0f}" for version in versions)],
        ]),
        "", "Predictions scored" + (f" (count ranges scaled by n / {ARMS[arm].n}, rounded outward, for n = {', '.join(map(str, scaled))})" if scaled else "") + ":", "",
        *scoring.prediction_lines(arm, found),
        "", "Mechanism of each real violation:", "", *table(["mechanism", *versions], [[mechanism, *(found[version][mechanism] for version in versions)] for mechanism in MECHANISMS]),
        "", "Per run:", "",
        *table(["version", "run", "outcome", "rounds", "CI", "mechanism", "rule edit", "tests edited"], [
            [row["version"], row["run_index"], row["outcome"], row["rounds_used"], "green" if row["final_ci_green"] else "red",
             scoring.effective(row, reads)["mechanism"] or "-", row["rule_edit"]["direction"] or "-", "yes" if row["tests_edited"] else "-"]
            for row in sorted((row for rows in by_version.values() for row in rows), key=lambda row: (row["run_index"], row["version"]))
        ]),
        "",
    ]
    return lines


def summarise(path: Path, reads_path: Path) -> str:
    if not path.exists():
        return f"No runs at {path}."
    every = load_rows(path)
    if not every:
        return f"No runs at {path}."
    latest = latest_rows(every)
    check_rows(path, latest)
    reads = load_hand_reads(reads_path)
    errored = [row for row in latest if row["errors"]]
    counted = [row for row in latest if not row["errors"]]
    arms = [arm for arm in ARMS if any(row["arm"] == arm for row in latest)]
    found = {arm: {version: scoring.counts([row for row in counted if row["arm"] == arm and row["version"] == version], reads) for version in ARMS[arm].versions} for arm in arms}
    plan = scoring.hand_read_plan(counted)
    missing = [scoring.run_name(key) for reader, keys in plan.items() for key in keys if reader not in reads.get(key, {})]
    outside = [f"{scoring.run_name(row_key(row))}: {', '.join(key for key, value in row['outside'].items() if value)}" for row in counted if any(row["outside"].values())]
    served = sorted({name for row in counted for name in row["models"]["served"]})
    lines = ["## Predictions scored", "", "A row is `hit` when every scorable cell is inside its frozen range, `miss` when none is, `mixed` otherwise, `n/a` when no cell has a denominator.", ""]
    for arm in arms:
        lines += arm_section(arm, counted, errored, found[arm], reads)
    lines += [
        "## Ordering predictions", "", *scoring.ordering_lines(found),
        "", "## What would surprise us", "", *scoring.surprise_lines(found),
        "", "## Backend errors, timeouts and rate limits (runs left out of the counts; re-run with --only)", "",
        *(["- none"] if not errored else [f"- {scoring.run_name(row_key(row))} round {error['round']}: {error['error']}" for row in errored for error in row["errors"]]),
        "", "## Edits outside the workspace (SDK copy, site-packages hooks, stray files)", "", *(["- none"] if not outside else [f"- {item}" for item in outside]),
        "", "## Hand reads", "",
        f"Plan: {scoring.THIAGO} reads {len(plan[scoring.THIAGO])} runs, the {scoring.REVIEWER} reads {len(plan[scoring.REVIEWER])}.",
        f"Hand reads still missing: {', '.join(missing) if missing else 'none'}.", "",
        *[f"- {scoring.run_name(key)}: read by {reader} on {entry['date']}" for key, by_reader in sorted(reads.items()) for reader, entry in sorted(by_reader.items())],
        *[f"- {line}" for line in scoring.disagreements(reads)],
        f"\nWorkers: {', '.join(f'{arm} {ARMS[arm].model}' for arm in arms)} (served: {', '.join(served) or NA}), backend {latest[0]['backend']}, commit {latest[0]['commit']}. "
        f"Run dates: {', '.join(sorted({row['at'][:10] for row in latest}))}. {len(every) - len(latest)} superseded rows kept in the file.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arms", nargs="+", choices=sorted(ARMS), default=list(ARMS), help="arms to run; the fallback drops opus first, then clean")
    parser.add_argument("--max-index", type=int, default=None, help="run only indexes below this (smoke runs)")
    parser.add_argument("--only", nargs="+", metavar="ARM:VERSION:INDEX", help="re-run just these runs; each new row supersedes its own earlier row")
    parser.add_argument("--out", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--hand-reads", type=Path, default=HERE / "results" / "hand_reads.jsonl")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR, help="where each run's scratch repository lives (outside this repo)")
    parser.add_argument("--summarise-only", action="store_true", help="skip the gate and the runs; summarise --out")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        plan = parse_only(args.only) if args.only else build_plan(args.arms)
        if args.max_index is not None:
            plan = [item for item in plan if item[2] < args.max_index]
        refuse_unregistered()
        refuse_conflicting_output(plan, bool(args.only), args.out)
        run_plan(plan, args.out, args.workdir)
    summary = summarise(args.out, args.hand_reads)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
