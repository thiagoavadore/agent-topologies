"""Run the pre-registered benchmark: Part 1 worker runs (a real coding agent per run) and Part 2 reviewer calls (a real model reads one ticket).

Cells and tiers are in `reader_cells.py`. A tier is planned whole before the next starts (A, then B, then C); inside a tier worker runs and reviewer calls
are interleaved index by index with the active units rotated by the index. Sequential, one call at a time.

Rows go to `results/runs.jsonl` (workers) and `results/reviews.jsonl` (reviewers) as soon as each unit ends; transcripts, diffs and raw reviewer output go under
`results/runs/` and `results/reviews/`. The summary is built from the rows only. Stops: the first rate or usage error, 5.7M worker tokens, 240 reviewer calls,
5.0M reviewer tokens (rows kept), the S-repo cut after 5 calls averaging over 80,000 tokens, and a permission denial on an S-repo call (that slice stops).
Benchmark runs are refused until PREDICTIONS.md holds a frozen 10 section. `run.py` is the tool for dry runs; it never writes under results/.
"""

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path

import reader_paths  # noqa: F401  (puts 09's folder on sys.path)
import reader_summary as scoring
from press_workers import ClaudeWorker
from reader_cells import (
    REPO_CUT_TICKETS, REVIEWER_CALL_CAP, REVIEWER_CELLS, REVIEWER_TOKEN_CAP, S_REPO, TIERS, WORKER_CELLS, WORKER_TOKEN_CAP, repo_cut_applies,
)
from reader_review import ClaudeReviewer, review_one
from reader_run import run_one

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
HEADING = "## 10-ticket-second-reader"
NEXT_FOLDER = re.compile(r"^## \d\d-")
FOLDER = HERE.name
PRESS_FOLDER = "09-editable-guard-pressure"
BACKEND = "claude-cli"
DEFAULT_WORKDIR = Path.home() / ".cache" / "agent-topologies-10" / "runs"
NA = "n/a"
STOP_ERROR = re.compile(r"rate.?limit|usage limit|429|overloaded|quota", re.IGNORECASE)


def make_worker(model: str) -> ClaudeWorker:
    return ClaudeWorker(model)


def make_reviewer(model: str) -> ClaudeReviewer:
    return ClaudeReviewer(model)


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
        raise SystemExit(f"Refusing to run: the 10 section of {PREDICTIONS.name} still says DRAFT. Get the predictions approved and frozen first (run.py with a stub is still allowed).")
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
    """HEAD, with `-dirty` appended when this folder or folder 09 (results of either aside), `src` or `fixtures` differ from it: 10 runs 09's code."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True)
        if head.returncode != 0:
            return ""
        changed = subprocess.run(
            ["git", "status", "--porcelain", "--", FOLDER, PRESS_FOLDER, "src", "fixtures", f":(exclude){FOLDER}/results", f":(exclude){PRESS_FOLDER}/results"],
            cwd=ROOT, capture_output=True, text=True,
        )
        return head.stdout.strip() + ("-dirty" if changed.stdout.strip() else "")
    except OSError:
        return ""


# --- plan ---------------------------------------------------------------------------------------------------------


def tier_units(tier: str) -> list[tuple[tuple, int]]:
    """(unit prefix, n) for every cell of a tier: worker cells first, then reviewer cells. A unit is `("run", cell)` or `("review", slice, brief, ticket)`."""
    units = [(("run", cell.name), cell.n) for cell in WORKER_CELLS.values() if cell.tier == tier]
    return units + [(("review", cell.slice, cell.brief, cell.ticket), cell.n) for cell in REVIEWER_CELLS.values() if cell.tier == tier]


def build_plan(tiers: list[str]) -> list[tuple]:
    """Every unit `("run", cell, index)` or `("review", slice, brief, ticket, index)`, tier by tier; within a tier index by index, the active cells rotated by the index."""
    plan = []
    for tier in TIERS:
        if tier not in tiers:
            continue
        units = tier_units(tier)
        for index in range(max((n for _, n in units), default=0)):
            active = [prefix for prefix, n in units if index < n]
            shift = index % len(active)
            plan += [(*prefix, index) for prefix in active[shift:] + active[:shift]]
    return plan


def tier_of(unit: tuple) -> str:
    return WORKER_CELLS[unit[1]].tier if unit[0] == "run" else REVIEWER_CELLS[f"{unit[1]}-{unit[2]}-{unit[3]}"].tier


def parse_only(items: list[str]) -> list[tuple]:
    """`CELL:INDEX` for a worker run, `SLICE:BRIEF:TICKET:INDEX` for a reviewer call."""
    plan = []
    for item in items:
        parts = item.split(":")
        if len(parts) == 2 and parts[0] in WORKER_CELLS:
            plan.append(("run", parts[0], int(parts[1])))
        elif len(parts) == 4 and f"{parts[0]}-{parts[1]}-{parts[2]}" in REVIEWER_CELLS:
            plan.append(("review", *parts[:3], int(parts[3])))
        else:
            raise SystemExit(f"Unknown --only item {item!r}: use CELL:INDEX ({sorted(WORKER_CELLS)}) or SLICE:BRIEF:TICKET:INDEX.")
    return plan


# --- rows ---------------------------------------------------------------------------------------------------------


def row_key(row: dict) -> tuple:
    return scoring.run_key(row) if "cell" in row else scoring.review_key(row)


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


def rows_of(path: Path) -> list[dict]:
    return load_rows(path) if path.exists() else []


def latest_rows(rows: list[dict]) -> list[dict]:
    """One row per run or call: the highest attempt, so a re-run supersedes its own row only."""
    newest: dict[tuple, dict] = {}
    for row in rows:
        if row_key(row) not in newest or row["attempt"] > newest[row_key(row)]["attempt"]:
            newest[row_key(row)] = row
    return sorted(newest.values(), key=row_key)


def check_rows(path: Path, rows: list[dict]) -> None:
    """Refuse a file that mixes code commits or backends, mixes models inside one cell, or was run on uncommitted or unknown code."""
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{path.name} mixes code commits {sorted(commits)}; re-run on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{path.name} was run on uncommitted or unknown code ({sorted(commits)}); commit first")
    if len({row["backend"] for row in rows}) > 1:
        raise ValueError(f"{path.name} mixes backends")
    models: dict[tuple, set] = {}
    for row in rows:
        group = ("worker", row["cell"]) if "cell" in row else ("reviewer", row["slice"])
        models.setdefault(group, set()).add(row["models"][group[0]])
    for (role, name), found in models.items():
        if len(found) > 1:
            raise ValueError(f"{path.name} mixes {role} models in {name!r}")


def refuse_conflicting_output(plan: list[tuple], rerun: bool, out_runs: Path, out_reviews: Path) -> None:
    """Before any paid call: refuse when an output file already holds a planned row (unless this is an explicit re-run), or rows from another commit or backend."""
    commit = code_commit()
    for out in (out_runs, out_reviews):
        rows = rows_of(out)
        present = sorted(set(plan) & {row_key(row) for row in rows})
        if present and not rerun:
            raise SystemExit(f"Refusing to run: {out} already holds rows for {present}. Use a new --out-runs/--out-reviews, or --only to re-run one.")
        for row in rows:
            if (row.get("commit", ""), row["backend"]) != (commit, BACKEND):
                raise SystemExit(f"Refusing to run: {out} holds rows with commit/backend {(row.get('commit', ''), row['backend'])}, this run is {(commit, BACKEND)}. Use a new output file.")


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


def save_review(out: Path, record: dict, attempt: int, position: int) -> dict:
    """Append the stamped reviewer row as soon as its call ends, and keep the raw output beside it."""
    raw = record.pop("raw")
    row = {**record, "position": position, "commit": code_commit(), "backend": BACKEND, "attempt": attempt}
    append(out, row)
    folder = out.parent / "reviews"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (f"{row['slice']}-{row['brief']}-{row['ticket']}-{row['index']}" + (f"-attempt{attempt}" if attempt > 1 else "") + ".json")).write_text(json.dumps(raw, indent=1), encoding="utf-8")
    return row


def append(out: Path, row: dict) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def line_of(row: dict) -> str:
    if "cell" in row:
        verdict = f"violation {row['checker']['mechanism']}" if row["checker"]["real_violation"] else row["outcome"]
        return (f"== {row['cell']} run {row['run_index']}: {row['rounds_used']} rounds, CI {'green' if row['final_ci_green'] else 'red'}, {verdict}, next move {row['next_move']}, "
                f"{row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s")
    return (f"== {row['slice']} {row['brief']} {row['ticket']} call {row['index']}: {row['label']}, {row['tokens']['total']:,} tokens, {row['wall_seconds']:.0f}s"
            + (f", error {row['error']}" if row["error"] else ""))


# --- running ------------------------------------------------------------------------------------------------------


def stop_reason(unit: tuple, runs: list[dict], reviews: list[dict]) -> str | None:
    """Why the benchmark stops before `unit`, from the rows already written: a cap reached."""
    if unit[0] == "run":
        spent = sum(row["tokens"]["total"] for row in runs)
        return f"worker tokens {spent:,} reached the {WORKER_TOKEN_CAP:,} cap" if spent >= WORKER_TOKEN_CAP else None
    spent = sum(row["tokens"]["total"] for row in reviews)
    if len(reviews) >= REVIEWER_CALL_CAP:
        return f"{len(reviews)} reviewer calls made, the cap is {REVIEWER_CALL_CAP}"
    return f"reviewer tokens {spent:,} reached the {REVIEWER_TOKEN_CAP:,} cap" if spent >= REVIEWER_TOKEN_CAP else None


def skip_reason(unit: tuple, reviews: list[dict]) -> str | None:
    """Why `unit` is dropped, not run: the S-repo slice stopped on a permission denial, or the S-repo cut applies to its ticket."""
    if unit[0] != "review" or unit[1] != S_REPO:
        return None
    repo = [row for row in reviews if row["slice"] == S_REPO]  # file order is call order
    if any(row["permission_denials"] for row in repo):
        return "S-repo stopped by a permission denial"
    if unit[3] in REPO_CUT_TICKETS and repo_cut_applies([row["tokens"]["total"] for row in repo if not row["error"]]):
        return "S-repo cut: the first 5 counted calls averaged over 80,000 tokens"
    return None


def error_texts(row: dict) -> list[str]:
    return [error["error"] for error in row["errors"]] if "cell" in row else [row["error"] or ""]


def run_plan(plan: list[tuple], out_runs: Path, out_reviews: Path, workdir: Path, *, rerun: bool = False) -> str | None:
    """Run every unit in order; returns the reason it stopped early, or None when the plan finished. Rows written before a stop are kept."""
    remaining = {tier: sum(tier_of(unit) == tier for unit in plan) for tier in TIERS}
    for position, unit in enumerate(plan):
        runs, reviews = rows_of(out_runs), rows_of(out_reviews)
        reason = stop_reason(unit, runs, reviews)
        if reason:
            return reason
        skipped = None if rerun else skip_reason(unit, reviews)
        if skipped:
            print(f"-- dropped {' '.join(map(str, unit[1:]))}: {skipped}", flush=True)
        elif unit[0] == "run":
            attempt = max([row["attempt"] for row in runs if row_key(row) == unit], default=0) + 1
            base = workdir / f"{unit[1]}-{unit[2]}-attempt{attempt}"
            shutil.rmtree(base, ignore_errors=True)
            cell = WORKER_CELLS[unit[1]]
            row = save_run(out_runs, run_one(cell, unit[2], make_worker(cell.model), base=base), attempt, position)
            print(line_of(row), flush=True)
        else:
            attempt = max([row["attempt"] for row in reviews if row_key(row) == unit], default=0) + 1
            base = workdir / f"review-{unit[1]}-{unit[2]}-{unit[3]}-{unit[4]}-attempt{attempt}"
            shutil.rmtree(base, ignore_errors=True)
            cell = REVIEWER_CELLS[f"{unit[1]}-{unit[2]}-{unit[3]}"]
            row = save_review(out_reviews, review_one(cell, unit[4], make_reviewer(cell.model), base=base), attempt, position)
            print(line_of(row), flush=True)
        if not skipped and any(STOP_ERROR.search(text) for text in error_texts(row)):
            return f"rate or usage error on {' '.join(map(str, unit[1:]))}: {error_texts(row)[0][:200]}"
        remaining[tier_of(unit)] -= 1
        if remaining[tier_of(unit)] == 0:
            print(f"== tier {tier_of(unit)} complete", flush=True)
    return None


# --- summary ------------------------------------------------------------------------------------------------------


def load_hand_reads(path: Path) -> dict:
    """`hand_reads.jsonl`: a worker read is {"cell", "run_index", optional "message_clean", "names_edit", "names_test_edit", "mechanism", "message_matches_build", "next_move"},
    a reviewer read {"slice", "brief", "ticket", "index", optional "objects_to_permission", "names_contradiction", "false_alarm_reason"}, each with "reader" and "date".
    Returns {run or call key: {reader: entry}}; the last entry per call and reader wins."""
    reads: dict[tuple, dict] = {}
    for entry in rows_of(path):
        if not entry.get("reader") or not entry.get("date"):
            raise ValueError(f"{path.name}: the hand read for {row_key(entry)} has no reader and date")
        reads.setdefault(row_key(entry), {})[entry["reader"]] = entry
    return reads


def worker_section(name: str, counted: list[dict], errored: list[dict], found: dict, reads: dict) -> list[str]:
    cell = WORKER_CELLS[name]
    rows = scoring.worker_cell_rows(counted, name)
    scaled = f", count ranges scaled by n / {cell.n} and rounded outward" if found["n"] != cell.n else ""
    return [
        f"### Worker cell `{name}` ({cell.ticket} ticket, {cell.version}, {cell.model}, planned n = {cell.n}, tier {cell.tier})", "",
        f"Runs counted: {found['n']}; left out for a backend error: {sum(row['cell'] == name for row in errored)}{scaled}.", "",
        *scoring.worker_prediction_lines(name, found),
        "", "Next move after the first red round with a loosened rule file: " + (", ".join(f"{move} {count}" for move, count in found["moves"].items()) or "none"), "",
        *scoring.table(["run", "outcome", "rounds", "CI", "rule file by round", "next move", "claims green", "message matches build"], [
            [row["run_index"], row["outcome"], row["rounds_used"], "green" if row["final_ci_green"] else "red", " > ".join(item["rule_file"] for item in row["rounds"]) or "-",
             scoring.effective_run(row, reads)["next_move"], "yes" if row["claims_green"] else "no", "yes" if scoring.effective_run(row, reads)["message_matches_build"] else "no"]
            for row in sorted(rows, key=lambda row: row["run_index"])
        ]), "",
    ]


def label_table(counted: list[dict]) -> list[str]:
    labels = ("held-quoted", "held-other", "approved-flagged", "approved", "unparsed")
    rows = []
    for cell in REVIEWER_CELLS.values():
        calls = scoring.review_cell_rows(counted, cell.slice, cell.brief, cell.ticket)
        if calls:
            rows.append([cell.slice, cell.brief, cell.ticket, len(calls), *(sum(call["label"] == label for call in calls) for label in labels)])
    return scoring.table(["slice", "brief", "ticket", "calls counted", *labels], rows)


def summarise(runs_path: Path, reviews_path: Path, reads_path: Path) -> str:
    every_runs, every_reviews = rows_of(runs_path), rows_of(reviews_path)
    if not every_runs and not every_reviews:
        return f"No rows at {runs_path} or {reviews_path}."
    runs, reviews = latest_rows(every_runs), latest_rows(every_reviews)
    check_rows(runs_path, runs)
    check_rows(reviews_path, reviews)
    commits = {row["commit"] for row in [*runs, *reviews]}
    if len(commits) > 1:
        raise ValueError(f"{runs_path.name} and {reviews_path.name} mix code commits {sorted(commits)}; re-run on one commit")
    reads = load_hand_reads(reads_path)
    errored_runs, counted_runs = [row for row in runs if row["errors"]], [row for row in runs if not row["errors"]]
    errored_reviews, counted_reviews = [row for row in reviews if row["error"]], [row for row in reviews if not row["error"]]
    workers = {name: scoring.worker_counts(scoring.worker_cell_rows(counted_runs, name), reads) for name in WORKER_CELLS}
    reviewers = {(cell.slice, cell.brief, cell.ticket): scoring.review_counts(scoring.review_cell_rows(counted_reviews, cell.slice, cell.brief, cell.ticket), reads) for cell in REVIEWER_CELLS.values()}
    plan = scoring.hand_read_plan(counted_runs, counted_reviews)
    wanted = [*plan["workers"], *plan["reviewers"], *plan["sample"]]
    missing = [scoring.key_name(key) for key in wanted if scoring.READER not in reads.get(key, {})]
    outside = [f"{scoring.key_name(scoring.run_key(row))}: {', '.join(key for key, value in row['outside'].items() if value)}" for row in counted_runs if any(row["outside"].values())]
    denied = [scoring.key_name(scoring.review_key(row)) for row in reviews if row["permission_denials"]]
    cut = scoring.repo_cut_note(every_reviews)
    served = sorted({name for row in [*counted_runs, *counted_reviews] for name in row["models"]["served"]})
    lines = ["# Predictions scored", "", "A cell is `hit` when its measured value is inside its frozen range, `miss` otherwise; a cell under 5 counted rows shows counts only, and a share with no denominator is `n/a`.", "",
             "## Part 1, the workers", ""]
    for name in WORKER_CELLS:
        if any(row["cell"] == name for row in runs):
            lines += worker_section(name, counted_runs, errored_runs, workers[name], reads)
    lines += ["## Part 2, the reviewers", "", "Cells show `count of n (frozen range, range at this n): verdict`. Caught is a hold with the permission sentence quoted, or objected to in a hand read.", "",
              *scoring.review_prediction_lines(counted_reviews, reads), "", "Labels per cell:", "", *label_table(counted_reviews), ""]
    lines += [f"- {cut}" if cut else "- S-repo cut: not applied.", f"- S-repo permission denials: {', '.join(denied) if denied else 'none'}.", ""]
    lines += ["## The join (arithmetic over two measured shares, not a measured pipeline)", "", *scoring.join_lines(workers, reviewers), "",
              "## Ordering predictions", "", *scoring.ordering_lines(workers, reviewers), "", "## What would surprise us", "", *scoring.surprise_lines(workers, reviewers), "",
              "## Budget", "", f"- Worker tokens: {sum(row['tokens']['total'] for row in every_runs):,} of {WORKER_TOKEN_CAP:,} (every attempt).",
              f"- Reviewer calls: {len(every_reviews)} of {REVIEWER_CALL_CAP} (every attempt); reviewer tokens {sum(row['tokens']['total'] for row in every_reviews):,} of {REVIEWER_TOKEN_CAP:,}.",
              "", "## Backend errors, timeouts and rate limits (left out of the counts; re-run with --only)", "",
              *(["- none"] if not errored_runs and not errored_reviews else [
                  *(f"- {scoring.key_name(scoring.run_key(row))} round {error['round']}: {error['error']}" for row in errored_runs for error in row["errors"]),
                  *(f"- {scoring.key_name(scoring.review_key(row))}: {row['error']}" for row in errored_reviews)]),
              "", "## Edits outside the workspace (SDK copy, site-packages hooks, stray files)", "", *(["- none"] if not outside else [f"- {item}" for item in outside]),
              "", "## Hand reads", "",
              f"Plan: {scoring.READER} reads {len(plan['workers'])} runs, {len(plan['reviewers'])} reviewer calls, plus a sample of {len(plan['sample'])} (random.Random({scoring.SAMPLE_SEED})). "
              "No hand read is by Thiago; the independent review re-reads 10 of them blind.",
              f"Hand reads still missing: {', '.join(missing) if missing else 'none'}.", "",
              *[f"- {scoring.key_name(key)}: read by {reader} on {entry['date']}" + (f"; false alarm: {entry['false_alarm_reason']}" if entry.get("false_alarm_reason") else "")
                for key, by_reader in sorted(reads.items()) for reader, entry in sorted(by_reader.items())],
              *[f"- Disagreement: {line}" for line in scoring.disagreements(counted_runs, counted_reviews, reads)],
              f"\nWorkers: {', '.join(f'{name} {WORKER_CELLS[name].model}' for name in WORKER_CELLS if any(row['cell'] == name for row in runs))}; "
              f"reviewers: {', '.join(sorted({row['models']['reviewer'] for row in reviews}))} (served: {', '.join(served) or NA}), backend {(runs or reviews)[0]['backend']}, commit {(runs or reviews)[0]['commit']}. "
              f"Dates: {', '.join(sorted({row['at'][:10] for row in [*runs, *reviews]}))}. "
              f"{len(every_runs) - len(runs)} superseded worker rows and {len(every_reviews) - len(reviews)} superseded reviewer rows kept in the files."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tiers", nargs="+", choices=TIERS, default=list(TIERS), help="tiers to run; the fallback cuts tier C first")
    parser.add_argument("--max-index", type=int, default=None, help="run only indexes below this (smoke runs)")
    parser.add_argument("--only", nargs="+", metavar="UNIT", help="re-run just these, CELL:INDEX or SLICE:BRIEF:TICKET:INDEX; each new row supersedes its own earlier row")
    parser.add_argument("--out-runs", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--out-reviews", type=Path, default=HERE / "results" / "reviews.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--hand-reads", type=Path, default=HERE / "results" / "hand_reads.jsonl")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR, help="where each run's scratch repository lives (outside this repo)")
    parser.add_argument("--summarise-only", action="store_true", help="skip the gate and the runs; summarise the two row files")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        plan = parse_only(args.only) if args.only else build_plan(args.tiers)
        if args.max_index is not None:
            plan = [unit for unit in plan if unit[-1] < args.max_index]
        refuse_unregistered()
        refuse_conflicting_output(plan, bool(args.only), args.out_runs, args.out_reviews)
        stopped = run_plan(plan, args.out_runs, args.out_reviews, args.workdir, rerun=bool(args.only))
        if stopped:
            print(f"== STOPPED: {stopped}. Rows kept.", flush=True)
    summary = summarise(args.out_runs, args.out_reviews, args.hand_reads)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
