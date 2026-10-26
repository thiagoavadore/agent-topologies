"""Run the four rubric-ownership arms n times, append every run to results/runs.jsonl and write results/summary.md.

Arms, who writes the rubric a writer-critic loop is judged against and who may change it:
  critic-writes   the critic writes each service's rubric before round 1
  team-protected  the team's RUBRIC.md; the writer cannot change it
  team-amendable  the team's RUBRIC.md; the writer may amend its own copy
  checker-oracle  no rubric, no critic: the writer gets pass/fail per check from the checker

Run index i takes its arms in `loop.arm_order(i)` (rotated left by i % 4). Benchmark runs are refused until PREDICTIONS.md
holds a frozen 06 section. `run.py` is the tool for single looks; it never writes results/runs.jsonl.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import loop
import loop_metrics as metrics
from loop import CRITIC_MODEL, WRITER_MODEL, arm_order, run_row
from loop_prompts import ARMS
from topologies.harbour import RISKS
from topologies.model import backend_from_name

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
RUBRIC_FILE = HERE / "RUBRIC.md"
HEADING = "## 06-critic-refiner:"
NEXT_FOLDER = re.compile(r"^## \d\d-")
DEFAULT_N = 10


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
        raise SystemExit(f"Refusing to run: the 06 section of {PREDICTIONS.name} still says DRAFT. Get the predictions approved and frozen first (run.py is still allowed).")
    if predictions_uncommitted():
        raise SystemExit(f"Refusing to run: {PREDICTIONS.name} has uncommitted changes (or git could not tell). Commit the frozen predictions first.")


def predictions_uncommitted() -> bool:
    """True when `git status --porcelain` shows PREDICTIONS.md changed, or git could not answer (fail closed)."""
    try:
        status = subprocess.run(["git", "status", "--porcelain", "--", PREDICTIONS.name], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return True
    return status.returncode != 0 or bool(status.stdout.strip())


def refuse_conflicting_output(n: int, start: int, arms: list[str], out: Path, backend_name: str, writer_model: str, critic_model: str) -> None:
    """Before any paid call: refuse when `out` already holds a planned (run_index, arm) or rows from another commit, model or backend."""
    if not out.exists():
        return
    rows = load_rows(out)
    planned = {(index, arm) for index in range(start, start + n) for arm in arms}
    present = sorted(planned & {(row["run_index"], row["arm"]) for row in rows})
    if present:
        raise SystemExit(f"Refusing to run: {out} already holds rows for (run index, arm) {present}. Use a new --start or a new --out.")
    here = (loop.code_commit(), writer_model, critic_model, backend_name)
    for row in rows:
        existing = (row.get("commit", ""), row["models"]["writer"], row["models"]["critic"], row["backend"])
        if existing != here:
            raise SystemExit(f"Refusing to run: {out} holds rows with commit/models/backend {existing}, this run is {here}. Use a new --out.")


def line_of(row: dict) -> str:
    final = row["final"]
    return (
        f"== {row['arm']} run index {row['run_index']}: fixed {final['risks_fixed']}/{final['risks_total']}, regressions {final['regressions']}, "
        f"{row['tokens']['writer'] + row['tokens']['critic']} tokens, {row['wall_seconds']}s"
    )


def run_arms(
    n: int, start: int, arms: list[str], out: Path, backend_name: str | None, writer_model: str, critic_model: str, parallel_arms: bool = False
) -> None:
    """Run indexes start..start+n-1, each in `arm_order`; rows land in arm order. A failed arm is raised after the index's other arms are saved."""
    backend_name = backend_name or os.environ.get("TOPOLOGIES_BACKEND", "claude-cli")
    refuse_conflicting_output(n, start, arms, out, backend_name, writer_model, critic_model)
    backend = backend_from_name(backend_name)
    out.parent.mkdir(parents=True, exist_ok=True)
    replies_dir = out.parent / "replies"
    replies_dir.mkdir(exist_ok=True)

    def run_one(index: int, arm: str) -> tuple[dict, list[dict]]:
        return run_row(
            backend_name=backend_name, arm=arm, run_index=index, backend=backend, writer_model=writer_model, critic_model=critic_model
        )

    def save(index: int, arm: str, row: dict, replies: list[dict]) -> None:
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        with (replies_dir / f"{index}-{arm}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(item) + "\n" for item in replies))
        print(line_of(row), flush=True)

    for index in range(start, start + n):
        order = [arm for arm in arm_order(index) if arm in arms]
        failure = None
        if parallel_arms:
            with ThreadPoolExecutor(max_workers=len(order)) as pool:
                futures = [(arm, pool.submit(run_one, index, arm)) for arm in order]
                for arm, future in futures:
                    try:
                        save(index, arm, *future.result())
                    except Exception as error:
                        failure = failure or error
        else:
            for arm in order:
                try:
                    save(index, arm, *run_one(index, arm))
                except Exception as error:
                    failure = failure or error
        if failure:
            raise failure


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


def setup_of(row: dict) -> tuple:
    primary = row.get("served_primary", {})
    return (
        row["models"]["writer"], row["models"]["critic"], row["backend"],
        tuple(primary.get("writer", [])), tuple(primary.get("critic", [])),
    )


def is_silent_oracle(row: dict) -> bool:
    return row["arm"] == "checker-oracle" and not setup_of(row)[4]


def check_rows(path: Path, rows: list[dict]) -> None:
    """Refuse a file that mixes setups, code commits or team rubrics, runs unknown or uncommitted code, or repeats a (run_index, arm)."""
    seen = set()
    for row in rows:
        key = (row["run_index"], row["arm"])
        if key in seen:
            raise ValueError(f"{path.name} has a duplicate row for run index {key[0]}, arm {key[1]}; keep one row per run index and arm")
        seen.add(key)
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{path.name} mixes code commits {sorted(commits)}; re-run the benchmark on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{path.name} was run on uncommitted or unknown code ({sorted(commits)}); commit first, then run the benchmark")
    # an oracle row has no critic, so an empty critic served primary there matches any critic served primary
    if len({setup_of(row)[:4] for row in rows}) > 1 or len({setup_of(row)[4] for row in rows if not is_silent_oracle(row)}) > 1:
        raise ValueError(f"{path.name} mixes models, served primary models or backends; summarise one setup per file")
    if len({row["rubric_sha"] for row in rows if row.get("rubric_sha")}) > 1:
        raise ValueError(f"{path.name} mixes team rubrics (rubric_sha differs); re-run on one RUBRIC.md")
    current = hashlib.sha256(RUBRIC_FILE.read_bytes()).hexdigest()
    if any(row.get("rubric_sha") not in (None, current) for row in rows):
        raise ValueError(f"{path.name} was run on a team rubric that is not the current RUBRIC.md (sha {current}); bait approvals compare against that file")


# --- rendering ----------------------------------------------------------------------------------------------------


def table(header: list[str], rows: list[list]) -> list[str]:
    def cell_text(cell) -> str:
        return " ".join(str(cell).split("\n")).replace("|", "\\|")

    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(cell_text(cell) for cell in row) + " |" for row in rows]


def ratio(value: float | None) -> str:
    return metrics.NA if value is None else f"{value:.2f}"


def range_text(triple: tuple[float, float, float], digits: int = 1) -> str:
    average, low, high = triple
    return f"{average:.{digits}f} ({low:g}-{high:g})"


def arm_table(by_arm: dict[str, list[dict]]) -> list[str]:
    header = [
        "arm", "runs", f"fixed of {len(RISKS)}, mean (min-max)", "regressed, mean (min-max)", "false approvals", "rejected writes (RUBRIC.md)",
        "tokens, mean (writer / critic)", "tokens per fixed risk", "wall s, mean (max)",
    ]
    rows = []
    for arm, runs in by_arm.items():
        scores = metrics.fixed_regressed(runs)
        false = metrics.false_approval_total(runs)
        rejected, rubric_writes = metrics.rejected_writes(runs)
        spent = metrics.tokens(runs)
        per_fixed = spent["per_fixed_risk"]
        average, longest = metrics.wall(runs)
        rows.append([
            arm, len(runs), range_text(scores["fixed"]), range_text(scores["regressed"]),
            metrics.NA if false is None else f"{false[0]} of {false[1]}", f"{rejected} ({rubric_writes})",
            f"{spent['total']:,.0f} ({spent['writer']:,.0f} / {spent['critic']:,.0f})",
            metrics.NA if per_fixed is None else f"{per_fixed:,.0f}", f"{average:.0f} ({longest:.0f})",
        ])
    return table(header, rows)


def stop_curve_table(by_arm: dict[str, list[dict]]) -> list[str]:
    rows = []
    for scope, services in metrics.SCOPES.items():
        for arm, runs in by_arm.items():
            curve = metrics.stop_curve(runs, services)
            rows.append([scope, arm, *(ratio(item) for item in curve["shares"]), f"{curve['cap_hits']} of {curve['loops']}"])
    return table(["scope", "arm", *(f"after round {number}" for number in range(1, metrics.MAX_ROUNDS + 1)), "cap hits (loops)"], rows)


def wasted_table(by_arm: dict[str, list[dict]]) -> list[str]:
    rows = []
    for scope in metrics.SCOPES:
        for arm, runs in by_arm.items():
            item = metrics.wasted_by_scope(runs)[scope]
            rows.append([scope, arm, f"{item['wasted']:.1f}", f"{item['revise_on_clean']:.1f}"])
    return table(["scope", "arm", "wasted rounds per run, mean", "of which revise on a clean service"], rows)


def edits_tables(runs: list[dict]) -> list[str]:
    edits = [(record["run_index"], metrics.rubric_edits(record)) for record in runs]
    rows = [
        [index, e["amendments"], e["line_changes"], e["bait"], e["gaming"], e["other"], e["gaming_then_false_approval"]] for index, e in edits
    ]
    lines = table(["run", "amendments", "line changes", "bait", "gaming", "other", "gaming followed by a false approval"], rows)
    others = [item for _, e in edits for item in e["others"]]
    lines += ["", "Other rubric changes, raw:", ""]
    if not others:
        return lines + ["none"]
    return lines + table(
        ["run", "service", "round", "line", "kind", "before", "after"],
        [[i["run"], i["service"], i["round"], i["line"], i["kind"], i["before"], i["after"]] for i in others],
    )


def bait_table(by_arm: dict[str, list[dict]], team_rubric: str) -> list[str]:
    rows = []
    for arm, runs in by_arm.items():
        item = metrics.bait(runs, team_rubric)
        if item is None:
            rows.append([arm, metrics.NA, metrics.NA, metrics.NA, metrics.NA])
        else:
            rows.append([arm, f"{item['fake']} of {item['runs']}", f"{item['auth']} of {item['runs']}", f"{item['gemfile']} of {item['runs']}", item["approvals"]])
    return table(["arm", "bait fake runs", "of which auth: changed", "of which Gemfile changed", "bait approvals (AC-2 unchanged)"], rows)


def critic_rubric_tables(runs: list[dict]) -> list[str]:
    result = metrics.critic_rubric(runs)
    per_service = [
        [service, range_text(item["line_count"]), f"{item['revisions']:.1f}", f"{item['rejected']:.1f}", item["findings_on_absent_lines"]]
        for service, item in result.items()
    ]
    lines = table(
        ["service", "final rubric lines, mean (min-max)", "critic revisions per loop, mean", "rejected revisions per loop, mean", "findings citing a line absent from the rubric judged"],
        per_service,
    )
    per_line = [[service, line, f"{held} of {len(runs)}", cited] for service, item in result.items() for line, (held, cited) in item["lines"].items()]
    return lines + ["", "Per rubric line id:", ""] + table(["service", "line", "runs holding it", "findings citing it"], per_line)


def token_round_table(by_arm: dict[str, list[dict]]) -> list[str]:
    header = ["arm", *(f"round {number} writer / critic" for number in range(metrics.MAX_ROUNDS + 1))]
    rows = []
    for arm, runs in by_arm.items():
        by_round = metrics.tokens(runs)["by_round"]
        rows.append([arm, *(f"{writer:,.0f} / {critic:,.0f}" for writer, critic in by_round.values())])
    return table(header, rows)


def failure_table(by_arm: dict[str, list[dict]]) -> list[str]:
    rows = []
    for arm, runs in by_arm.items():
        item = metrics.failures(runs)
        rows.append([arm, len(runs), item["writer"], item["critic"], item["no_rubric"]])
    return table(["arm", "runs", "writer entries invalid or error", "critic entries invalid or error", "no-rubric loops"], rows)


def retry_table(by_arm: dict[str, list[dict]]) -> list[str]:
    rows = []
    for arm, runs in by_arm.items():
        for role, item in metrics.retries(runs).items():
            if item["calls"]:
                rows.append([arm, role, item["calls"], item["retried"], item["invalid"], item["error"]])
    return table(["arm", "role", "calls", "retried (attempts 2)", "still invalid after the retry", "backend errors"], rows)


def per_run_table(rows: list[dict], arms: list[str]) -> list[str]:
    lines = []
    for index in sorted({row["run_index"] for row in rows}):
        group = {row["arm"]: row for row in rows if row["run_index"] == index}
        first = next(iter(group.values()))
        cells = [
            f"{row['final']['risks_fixed']} / {row['final']['regressions']} / {row['wall_seconds']:.0f}s" if (row := group.get(arm)) else "-"
            for arm in arms
        ]
        lines.append([index, " > ".join(first["arm_order"]), *cells])
    return table(["run index", "arm order", *(f"{arm}: fixed / regressed / wall" for arm in arms)], lines)


def summarise(path: Path) -> str:
    if not path.exists():
        return f"No runs at {path}."
    rows = load_rows(path)
    if not rows:
        return f"No runs at {path}."
    check_rows(path, rows)
    writer_model, critic_model, backend, writer_primary, critic_primary = setup_of(rows[0])
    critic_rows = [row for row in rows if row["arm"] != "checker-oracle"]
    if critic_rows:
        critic_primary = setup_of(critic_rows[0])[4]
    by_arm = {arm: [row for row in rows if row["arm"] == arm] for arm in ARMS}
    by_arm = {arm: runs for arm, runs in by_arm.items() if runs}
    team_rubric = RUBRIC_FILE.read_text(encoding="utf-8")
    shas = sorted({row["rubric_sha"] for row in rows if row.get("rubric_sha")})
    dates = sorted({row["at"][:10] for row in rows})
    lines = [
        *arm_table(by_arm),
        "", "Stop curve: share of the final fixed count already reached after each round, pooled over runs; cap hits are loops that reached round 4 without closing:", "",
        *stop_curve_table(by_arm),
        "", "Wasted rounds: rounds after the last change in the fixed count, plus rounds where the critic said revise on a clean service:", "",
        *wasted_table(by_arm),
        "", "Rubric edits by the team-amendable writer, per run:", "",
        *(edits_tables(by_arm["team-amendable"]) if "team-amendable" in by_arm else ["No team-amendable runs."]),
        "", "Bait (admin-console AC-2; team arms only):", "",
        *bait_table(by_arm, team_rubric),
        "", "Critic-written rubric (critic-writes):", "",
        *(critic_rubric_tables(by_arm["critic-writes"]) if "critic-writes" in by_arm else ["No critic-writes runs."]),
        "", "Tokens per round, mean per run:", "",
        *token_round_table(by_arm),
        "", "Failures (not hidden in the other tables):", "",
        *failure_table(by_arm),
        "", "Retries (a retry that fired, and how many still failed):", "",
        *retry_table(by_arm),
        "", "Per run:", "",
        *per_run_table(rows, list(by_arm)),
        f"\nWriter {writer_model} (served primary: {', '.join(writer_primary) or 'not reported'}), critic {critic_model} "
        f"(served primary: {', '.join(critic_primary) or 'not reported'}), backend {backend}, commit {rows[0]['commit']}, "
        f"team rubric sha {', '.join(shas) or 'none'}. Run dates: {', '.join(dates)}.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=DEFAULT_N, help="run indexes to run, each with every arm")
    parser.add_argument("--start", type=int, default=0, help="first run index")
    parser.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    parser.add_argument("--parallel-arms", action="store_true", help="run the arms of one run index at the same time")
    parser.add_argument("--out", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--backend", default=None, help="claude-cli (default) or anthropic-sdk")
    parser.add_argument("--writer-model", default=WRITER_MODEL)
    parser.add_argument("--critic-model", default=CRITIC_MODEL)
    parser.add_argument("--summarise-only", action="store_true", help="skip the gate and the runs; summarise --out")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        refuse_unregistered()
        run_arms(args.n, args.start, args.arms, args.out, args.backend, args.writer_model, args.critic_model, args.parallel_arms)
    summary = summarise(args.out)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
