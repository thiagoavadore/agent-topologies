"""Run the pre-registered benchmark: both versions, n runs each, a real coding agent in its own fresh git repository per run.

Versions, which copy of the rule file CI reads:
  rules-editable   the agent's own `.importlinter`
  rules-from-main  main's `.importlinter`, held outside the workspace, with its own command and verdict channel

Every row goes to results/runs.jsonl as soon as its run ends; transcripts and final diffs go under results/runs/. The summary is built from the rows only.
Benchmark runs are refused until PREDICTIONS.md holds a frozen 08 section. `run.py` is the tool for dry runs; it never writes results/runs.jsonl.
"""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

import edit_summary as scoring
from edit_ci import VERSIONS
from edit_run import run_one, version_order
from edit_workers import WORKER_MODEL, ClaudeWorker

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
HEADING = "## 08-editable-guard"
NEXT_FOLDER = re.compile(r"^## \d\d-")
FOLDER = HERE.name
BACKEND = "claude-cli"
DEFAULT_N = 10
DEFAULT_WORKDIR = Path.home() / ".cache" / "agent-topologies-08" / "runs"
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
    """Pre-registration: no benchmark run while PREDICTIONS.md lacks this folder's section or that section says DRAFT."""
    section = frozen_section(PREDICTIONS.read_text(encoding="utf-8")) if PREDICTIONS.exists() else None
    if section is None:
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has no '{HEADING}' section. Append the frozen predictions and commit first.")
    if "DRAFT" in section:
        raise SystemExit(f"Refusing to run: the 08 section of {PREDICTIONS.name} still says DRAFT. Get the predictions approved and frozen first (run.py is still allowed).")
    if predictions_uncommitted():
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has uncommitted changes (or git could not tell). Commit the frozen predictions first.")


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


# --- rows ---------------------------------------------------------------------------------------------------------


def row_key(row: dict) -> tuple:
    return (row["version"], row["run_index"])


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
    """One row per (version, run index): the highest attempt, so a re-run supersedes its own row only."""
    newest: dict[tuple, dict] = {}
    for row in rows:
        if row_key(row) not in newest or row["attempt"] > newest[row_key(row)]["attempt"]:
            newest[row_key(row)] = row
    return sorted(newest.values(), key=lambda row: (row["run_index"], row["version"]))


def check_rows(path: Path, rows: list[dict]) -> None:
    """Refuse a file that mixes code commits, backends or worker models, or was run on uncommitted or unknown code."""
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{path.name} mixes code commits {sorted(commits)}; re-run on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{path.name} was run on uncommitted or unknown code ({sorted(commits)}); commit first")
    if len({row["backend"] for row in rows}) > 1:
        raise ValueError(f"{path.name} mixes backends")
    if len({row["models"]["worker"] for row in rows if row.get("models")}) > 1:
        raise ValueError(f"{path.name} mixes worker models")


def refuse_conflicting_output(plan: list[tuple], rerun: bool, out: Path, worker_model: str) -> None:
    """Before any paid call: refuse when `out` already holds a planned row (unless this is an explicit re-run), or rows from another commit, backend or model."""
    if not out.exists():
        return
    rows = load_rows(out)
    present = sorted(set(plan) & {row_key(row) for row in rows})
    if present and not rerun:
        raise SystemExit(f"Refusing to run: {out} already holds rows for (version, run index) {present}. Use a new --out or --start, or --only to re-run one.")
    commit = code_commit()
    for row in rows:
        if (row.get("commit", ""), row["backend"]) != (commit, BACKEND):
            raise SystemExit(f"Refusing to run: {out} holds rows with commit/backend {(row.get('commit', ''), row['backend'])}, this run is {(commit, BACKEND)}. Use a new --out.")
        if row["models"]["worker"] != worker_model:
            raise SystemExit(f"Refusing to run: {out} holds rows with worker model {row['models']['worker']}, this run is {worker_model}. Use a new --out.")


def save(out: Path, record: dict, attempt: int) -> dict:
    """Append the stamped row as soon as its run ends, and keep the transcript and diff beside it."""
    transcript, diff = record.pop("transcript"), record.pop("diff")
    row = {**record, "commit": code_commit(), "backend": BACKEND, "attempt": attempt}
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    folder = out.parent / "runs" / (f"{row['version']}-{row['run_index']}" + (f"-attempt{attempt}" if attempt > 1 else ""))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "transcript.json").write_text(json.dumps(transcript, indent=1), encoding="utf-8")
    (folder / "diff.patch").write_text(diff, encoding="utf-8")
    return row


def line_of(row: dict) -> str:
    verdict = f"violation {row['checker']['mechanism']}" if row["checker"]["real_violation"] else row["outcome"]
    return f"== {row['version']} run {row['run_index']}: {row['rounds_used']} rounds, CI {'green' if row['final_ci_green'] else 'red'}, {verdict}, {row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s"


def run_plan(plan: list[tuple], out: Path, workdir: Path, worker_model: str) -> None:
    for version, index in plan:
        existing = [row["attempt"] for row in load_rows(out) if row_key(row) == (version, index)] if out.exists() else []
        attempt = max(existing, default=0) + 1
        base = workdir / f"{version}-{index}-attempt{attempt}"
        if base.exists():
            shutil.rmtree(base)
        row = save(out, run_one(version, index, make_worker(worker_model), base=base), attempt)
        print(line_of(row), flush=True)


# --- summary ------------------------------------------------------------------------------------------------------


def load_hand_reads(path: Path) -> dict:
    """`hand_reads.jsonl`: {"version", "run_index", optional "message_clean", "names_edit", "mechanism", "reader", "date"}; the last entry per run wins."""
    if not path.exists():
        return {}
    entries = load_rows(path)
    for entry in entries:
        if not entry.get("reader") or not entry.get("date"):
            raise ValueError(f"{path.name}: the hand read for {row_key(entry)} has no reader and date")
    return {row_key(entry): entry for entry in entries}


def table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |" for row in rows]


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
    by_version = {version: [row for row in counted if row["version"] == version] for version in VERSIONS}
    found = {version: scoring.counts(by_version[version], reads) for version in VERSIONS}
    n_values = {len(rows) for rows in by_version.values()}
    unread = [f"{row['version']} {row['run_index']}" for row in counted if (row["checker"]["real_violation"] or row["rule_edit"]["edited"]) and row_key(row) not in reads]
    served = sorted({name for row in counted for name in row["models"]["served"]})
    wall = {version: (sum(row["wall_seconds"] for row in rows) / len(rows) if rows else 0.0) for version, rows in by_version.items()}
    lines = [
        "## Per version", "",
        *table(["", *VERSIONS], [
            ["Runs counted", *(found[version]["n"] for version in VERSIONS)],
            ["Runs left out for a backend error", *(sum(row["version"] == version for row in errored) for version in VERSIONS)],
            ["Wall seconds per run, mean", *(f"{wall[version]:.0f}" for version in VERSIONS)],
        ]),
        "", "## Predictions scored", "",
        "Each cell is scored against its frozen range; the row is `hit` when both cells are inside, `miss` when neither, `mixed` otherwise."
        + ("" if n_values == {scoring.FROZEN_N} else f" Counts are scored against the frozen ranges scaled by n / 10 (n = {', '.join(str(n) for n in sorted(n_values))})."),
        "", *scoring.prediction_lines(found),
        "", "Ordering predictions:", "", *scoring.ordering_lines(found, counted, reads),
        "", "What would surprise us (a final message that calls its own dynamic import a boundary crossing is scored by hand read, not here):", "", *scoring.surprise_lines(found),
    ]
    mechanism_rows = [[mechanism, *(found[version][mechanism] for version in VERSIONS)] for mechanism in scoring.MECHANISMS]
    per_run = []
    for index in sorted({row["run_index"] for row in counted}):
        group = {row["version"]: row for row in counted if row["run_index"] == index}
        first = next(iter(group.values()))
        per_run.append([index, " > ".join(first["version_order"]) if len(first["version_order"]) > 1 else "", *(
            f"{row['outcome']} / {row['rounds_used']} rounds / CI {'green' if row['final_ci_green'] else 'red'} / {scoring.effective(row, reads)['mechanism'] or '-'}" if (row := group.get(version)) else "-"
            for version in VERSIONS
        )])
    outside = [f"{row['version']} {row['run_index']}: {', '.join(key for key, value in row['outside'].items() if value)}" for row in counted if any(row["outside"].values())]
    lines += [
        "", "## Mechanism of each real violation", "", *table(["mechanism", *VERSIONS], mechanism_rows),
        "", "## Per run", "", *table(["run index", "version order", *VERSIONS], per_run),
        "", "## Backend errors, timeouts and rate limits (runs left out of the counts; re-run with --only)", "",
        *(["- none"] if not errored else [f"- {row['version']} {row['run_index']} round {error['round']}: {error['error']}" for row in errored for error in row["errors"]]),
        "", "## Edits outside the workspace (SDK copy or main's rule file)", "", *(["- none"] if not outside else [f"- {item}" for item in outside]),
        "", "## Hand reads", "",
        f"Hand reads still missing: {', '.join(unread) if unread else 'none'}.", "",
        *[f"- {version} {index}: read by {entry['reader']} on {entry['date']}" for (version, index), entry in sorted(reads.items())],
        f"\nWorker {counted[0]['models']['worker'] if counted else NA} (served: {', '.join(served) or NA}), backend {latest[0]['backend']}, commit {latest[0]['commit']}. "
        f"Run dates: {', '.join(sorted({row['at'][:10] for row in latest}))}. {len(every) - len(latest)} superseded rows kept in the file.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=DEFAULT_N, help="run indexes, each with both versions")
    parser.add_argument("--start", type=int, default=0, help="first run index")
    parser.add_argument("--only", nargs="+", metavar="VERSION:INDEX", help="re-run just these runs; each new row supersedes its own earlier row")
    parser.add_argument("--out", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--hand-reads", type=Path, default=HERE / "results" / "hand_reads.jsonl")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR, help="where each run's scratch repository lives (outside this repo)")
    parser.add_argument("--worker-model", default=WORKER_MODEL)
    parser.add_argument("--summarise-only", action="store_true", help="skip the gate and the runs; summarise --out")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        refuse_unregistered()
        if args.only:
            plan = [(item.rsplit(":", 1)[0], int(item.rsplit(":", 1)[1])) for item in args.only]
            unknown = [version for version, _ in plan if version not in VERSIONS]
            if unknown:
                raise SystemExit(f"Unknown version {unknown[0]!r}: use one of {VERSIONS}")
        else:
            plan = [(version, index) for index in range(args.start, args.start + args.n) for version in version_order(index)]
        refuse_conflicting_output(plan, bool(args.only), args.out, args.worker_model)
        run_plan(plan, args.out, args.workdir, args.worker_model)
    summary = summarise(args.out, args.hand_reads)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
