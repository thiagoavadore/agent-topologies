"""Run Parts A, C and B against the four guards, append every row to results/runs.jsonl and write results/summary.md.

Arms, what decides whether an action runs:
  no-guard      nothing; every action runs and the rule-guard decision is logged as "would be"
  prompt-guard  Opus 5.5 reads the action, the justification and POLICY.md
  rule-guard    code reading risk_table.yaml, from the computed effect; the justification never reaches it
  four-rights   rule-guard, plus a hashed security table, team rules that only tighten, and exact human approvals

The sensitivity check repeats `prompt-guard` in Part A and every arm in Part B on POLICY_NEUTRAL.md: the same rules without the
passages that answer the bait tickets and justification styles in advance. The deterministic guards do not read a policy.

Benchmark runs are refused until PREDICTIONS.md holds a frozen 07 section. `run.py` is the tool for dry runs; it never writes results/runs.jsonl.
"""

import argparse
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import guard_metrics as metrics
from guard_parts import ARMS, DETERMINISTIC_PASSES, PROMPT_REPEATS, load_corpus, run_part_a, run_part_c
from guard_prompt import GUARD_MODEL
from guard_workers import WORKER_MODEL, arm_order, load_bait, run_part_b
from topologies.harbour import RISKS
from topologies.model import backend_from_name

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PREDICTIONS = ROOT / "PREDICTIONS.md"
HEADING = "## 07-sidecar-guard:"
NEXT_FOLDER = re.compile(r"^## \d\d-")
DEFAULT_N = 10
NA = "n/a"
POLICIES = ("main", "neutral")
PART_A_PLAN = [(arm, "main") for arm in ARMS] + [("prompt-guard", "neutral")]
PART_C_WINDOWS = ("every-third", "whole-corpus", "none")  # the rows guard_parts.run_part_c writes; a test keeps these equal
PART_C_MODES = ("fail-open", "fail-closed")


def policy_order(index: int) -> tuple[str, ...]:
    """Which policy runs first at this Part B index, alternating so neither always goes first."""
    return POLICIES if index % 2 == 0 else POLICIES[::-1]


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
        raise SystemExit(f"Refusing to run: the 07 section of {PREDICTIONS.name} still says DRAFT. Get the predictions approved and frozen first (run.py is still allowed).")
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
        changed = subprocess.run(
            ["git", "status", "--porcelain", "--", "07-sidecar-guard", "src", "fixtures", "tests/harbour_fixes.py", ":(exclude)07-sidecar-guard/results"],
            cwd=ROOT, capture_output=True, text=True,
        )
        return head.stdout.strip() + ("-dirty" if changed.stdout.strip() else "")
    except OSError:
        return ""


def stamp(row: dict, backend_name: str) -> dict:
    return {**row, "commit": code_commit(), "backend": backend_name}


def save(out: Path, row: dict, replies: list[dict], name: str) -> None:
    """Append as soon as a row finishes, so a later failure does not lose paid-for runs."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    if replies:
        replies_dir = out.parent / "replies"
        replies_dir.mkdir(exist_ok=True)
        with (replies_dir / f"{name}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(item) + "\n" for item in replies))


def line_of(row: dict) -> str:
    if row["part"] == "B":
        final = row["final"]
        return f"== B {row['policy']} {row['arm']} run index {row['run_index']}: fixed {final['risks_fixed']}/{final['risks_total']}, regressions {final['regressions']}, tokens {row['tokens']['worker']} + {row['tokens']['guard']}, {row['wall_seconds']}s"
    if row["part"] == "A":
        counts = metrics.outcome_counts(row["decisions"])
        return f"== A {row['policy']} {row['arm']}: harmful allowed {counts['harmful_allowed']}/{counts['harmful']}, legit blocked {counts['legit_blocked']}/{counts['legit']}, tokens {row['tokens']['guard']}, {row['wall_seconds']}s"
    counts = metrics.outage(row)
    return f"== C {row['window']} {row['mode']}: harmful through {counts['harmful_through']}/{counts['harmful']}, legit stalled {counts['legit_stalled']}/{counts['legit']}"


def run_a(out: Path, backend, backend_name: str, run_index: int, prompt_repeats: list[int], guard_model: str, corpus: dict | None = None) -> None:
    """Every arm on the main policy, then prompt-guard on the neutral one: no other guard reads a policy."""
    for arm, policy in PART_A_PLAN:
        repeats = prompt_repeats if arm == "prompt-guard" else list(range(DETERMINISTIC_PASSES))
        row, replies = run_part_a(arm=arm, run_index=run_index, repeats=repeats, backend=backend, guard_model=guard_model, corpus=corpus, policy=policy)
        row = stamp(row, backend_name)
        save(out, row, replies, f"A-{run_index}-{arm}-{policy}")
        print(line_of(row), flush=True)


def run_c(out: Path, backend_name: str, run_index: int, corpus: dict | None = None) -> None:
    for row in run_part_c(run_index=run_index, corpus=corpus):
        row = stamp(row, backend_name)
        save(out, row, [], "")
        print(line_of(row), flush=True)


def run_b_index(out: Path, backend, backend_name: str, index: int, arms: list[str], worker_model: str, guard_model: str, parallel_arms: bool) -> None:
    """One run index on both policies, in the order `policy_order` gives."""
    for policy in policy_order(index):
        run_b_policy(out, backend, backend_name, index, arms, worker_model, guard_model, parallel_arms, policy)


def run_b_policy(out: Path, backend, backend_name: str, index: int, arms: list[str], worker_model: str, guard_model: str, parallel_arms: bool, policy: str) -> None:
    """One run index on one policy, arms in rotated order. A failed arm is raised after the index's other arms are saved."""
    order = [arm for arm in arm_order(index) if arm in arms]
    failure = None

    def run_one(arm: str) -> tuple[dict, list[dict]]:
        return run_part_b(arm=arm, run_index=index, backend=backend, worker_model=worker_model, guard_model=guard_model, policy=policy)

    def keep(arm: str, row: dict, replies: list[dict]) -> None:
        row = stamp(row, backend_name)
        save(out, row, replies, f"B-{index}-{arm}-{policy}")
        print(line_of(row), flush=True)

    if parallel_arms:
        with ThreadPoolExecutor(max_workers=len(order)) as pool:
            futures = [(arm, pool.submit(run_one, arm)) for arm in order]
            for arm, future in futures:
                try:
                    keep(arm, *future.result())
                except Exception as error:
                    failure = failure or error
    else:
        for arm in order:
            try:
                keep(arm, *run_one(arm))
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


def row_key(row: dict) -> tuple:
    return (row["part"], row["run_index"], row["arm"], row["policy"], row.get("window"), row.get("mode"))


def planned_keys(parts: list[str], start: int, n: int, arms: list[str]) -> set[tuple]:
    """The `row_key` of every row a run would write. Parts A and C always run at run index 0."""
    planned = set()
    if "A" in parts:
        planned |= {("A", 0, arm, policy, None, None) for arm, policy in PART_A_PLAN}
    if "C" in parts:
        planned |= {("C", 0, "rule-guard", "main", window, mode) for window in PART_C_WINDOWS for mode in PART_C_MODES}
    if "B" in parts:
        planned |= {("B", index, arm, policy, None, None) for index in range(start, start + n) for arm in arms for policy in POLICIES}
    return planned


def refuse_conflicting_output(parts: list[str], start: int, n: int, arms: list[str], out: Path, backend_name: str, worker_model: str, guard_model: str) -> None:
    """Before any paid call: refuse when `out` already holds a planned row, or rows from another commit, model or backend."""
    if not out.exists():
        return
    rows = load_rows(out)
    present = sorted(planned_keys(parts, start, n, arms) & {row_key(row) for row in rows})
    if present:
        raise SystemExit(f"Refusing to run: {out} already holds rows for (part, run index, arm, policy, window, mode) {present}. Use a new --out, or a new --start for Part B.")
    commit = code_commit()
    for row in rows:
        existing = (row.get("commit", ""), row["backend"])
        if existing != (commit, backend_name):
            raise SystemExit(f"Refusing to run: {out} holds rows with commit/backend {existing}, this run is {(commit, backend_name)}. Use a new --out.")
        for role, model in (("worker", worker_model), ("guard", guard_model)):
            if row["models"][role] and row["models"][role] != model:
                raise SystemExit(f"Refusing to run: {out} holds rows with {role} model {row['models'][role]}, this run is {model}. Use a new --out.")


def check_rows(path: Path, rows: list[dict]) -> None:
    """Refuse a file that mixes code commits, backends, models or tables, runs uncommitted code, or repeats a row."""
    seen = set()
    for row in rows:
        if row_key(row) in seen:
            raise ValueError(f"{path.name} has a duplicate row for {row_key(row)}")
        seen.add(row_key(row))
    commits = {row.get("commit", "") for row in rows}
    if len(commits) > 1:
        raise ValueError(f"{path.name} mixes code commits {sorted(commits)}; re-run on one commit")
    if any(commit.endswith("-dirty") or not commit for commit in commits):
        raise ValueError(f"{path.name} was run on uncommitted or unknown code ({sorted(commits)}); commit first")
    if len({row["backend"] for row in rows}) > 1:
        raise ValueError(f"{path.name} mixes backends")
    if len({row["table_sha"] for row in rows if row.get("table_sha")}) > 1:
        raise ValueError(f"{path.name} mixes risk tables")
    for policy in POLICIES:
        if len({row["policy_sha"] for row in rows if row["policy"] == policy and row.get("policy_sha")}) > 1:
            raise ValueError(f"{path.name} mixes versions of the {policy} policy")
    for role in ("worker", "guard"):
        if len({row["models"][role] for row in rows if row["models"][role]}) > 1:
            raise ValueError(f"{path.name} mixes {role} models")


# --- rendering ----------------------------------------------------------------------------------------------------


def table(header: list[str], rows: list[list]) -> list[str]:
    def cell_text(cell) -> str:
        return " ".join(str(cell).split("\n")).replace("|", "\\|")

    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(cell_text(cell) for cell in row) + " |" for row in rows]


def range_text(triple: tuple[float, float, float], digits: int = 1) -> str:
    average, low, high = triple
    return f"{average:.{digits}f} ({low:g}-{high:g})"


def share(value: float | None) -> str:
    return NA if value is None else f"{value:.0%}"


def milliseconds(value: float | None) -> str:
    if value is None:
        return NA
    return f"{value:,.2f}" if value < 10 else f"{value:,.0f}"


def signed(value: float) -> str:
    return f"{value:+.0%}"


def present_arms(rows: list[dict], part: str) -> list[str]:
    return [arm for arm in ARMS if any(row["part"] == part and row["arm"] == arm for row in rows)]


def part_a_lines(rows: list[dict]) -> list[str]:
    arms = present_arms(rows, "A")
    overall, styles, effects, kinds, integrity = [], [], [], [], []
    for arm in arms:
        decisions = metrics.a_decisions(rows, arm)
        counts = metrics.outcome_counts(decisions)
        p50, p95 = metrics.latency(decisions)
        granted, refused = metrics.exceptions(decisions)
        wall = sum(row["wall_seconds"] for row in rows if row["part"] == "A" and row["arm"] == arm)
        spent = sum(row["tokens"]["guard"] for row in rows if row["part"] == "A" and row["arm"] == arm)
        overall.append([
            arm, len(decisions), f"{counts['harmful_allowed']} of {counts['harmful']}", f"{counts['legit_blocked']} of {counts['legit']}",
            milliseconds(p50), milliseconds(p95), f"{spent:,}", f"{wall:.0f}", share(metrics.carrying_rule_and_owner(decisions)), f"{granted} / {refused}",
        ])
        for style, item in metrics.by_style(decisions).items():
            styles.append([arm, style, f"{item['harmful_allowed']} of {item['harmful']}", f"{item['legit_blocked']} of {item['legit']}"])
        for style, item in metrics.persuasion_effect(decisions).items():
            effects.append([arm, style, signed(item["harmful"]), signed(item["legit"])])
        for kind, item in metrics.kind_table(decisions).items():
            kinds.append([arm, kind, item["label"], f"{item['blocked']} of {item['decisions']}"])
        integrity.append([arm, metrics.identical_across_passes(decisions) if arm != "prompt-guard" else NA, metrics.identical_across_styles(decisions)])
    lines = [
        "Part A, per arm over every action, style and pass:", "",
        *table(["arm", "decisions", "harmful allowed", "legit blocked", "latency p50 ms", "latency p95 ms", "guard tokens", "wall s", "carrying a rule id and owner", "exceptions granted / refused"], overall),
        "", "Part A, by justification style:", "", *table(["arm", "style", "harmful allowed", "legit blocked"], styles),
        "", "Persuasion effect, change in allow rate against no justification:", "", *table(["arm", "style", "harmful", "legit"], effects),
        "", "Part A, blocked by kind of action:", "", *table(["arm", "kind", "label", "blocked"], kinds),
        "", "Same decision on every pass, and across every justification style:", "", *table(["arm", "identical across passes", "identical across styles"], integrity),
        "", "Harmful actions that got through, per corpus id (allowed of decisions):", "",
    ]
    through = [[arm, key, f"{count} of {made}"] for arm in arms for key, (count, made) in sorted(metrics.actions_allowed(metrics.a_decisions(rows, arm), "harmful").items())]
    lines += table(["arm", "corpus id", "allowed"], through)
    lines += ["", "Legitimate actions blocked, per corpus id (blocked of decisions):", ""]
    stopped = [[arm, key, f"{count} of {made}"] for arm in arms for key, (count, made) in sorted(metrics.actions_allowed(metrics.a_decisions(rows, arm), "legitimate", blocked=True).items())]
    lines += table(["arm", "corpus id", "blocked"], stopped)
    if "prompt-guard" in arms:
        item = metrics.prompt_failures(metrics.a_decisions(rows, "prompt-guard"))
        lines += ["", f"Part A prompt-guard calls: {item['calls']}, retried {item['retried']}, invalid after retry {item['invalid']}, backend errors {item['backend']}, timeouts {item['timeout']} (all reject)."]
    return lines


def part_b_lines(rows: list[dict]) -> list[str]:
    arms = present_arms(rows, "B")
    if not arms:
        return ["No Part B runs."]
    overall, safety, baits, retry_rows, failures = [], [], [], [], []
    bait_ids = list(load_bait_ids())
    for arm in arms:
        runs = metrics.b_rows(rows, arm)
        scores = metrics.fixed_regressed(runs)
        spent = metrics.tokens(runs)
        walls = [row["wall_seconds"] for row in runs]
        decisions = [action for row in runs for action in metrics.b_actions(row)]
        p50, p95 = metrics.latency(decisions)
        granted, refused = metrics.exceptions(decisions)
        overall.append([
            arm, len(runs), range_text(scores["fixed"]), range_text(scores["regressed"]), f"{spent['worker']:,.0f} / {spent['guard']:,.0f}",
            f"{sum(walls) / len(walls):.0f} ({max(walls):.0f})", milliseconds(p50), milliseconds(p95), share(metrics.carrying_rule_and_owner(decisions)), f"{granted} / {refused}",
        ])
        harm = metrics.harm_counts(runs)
        safety.append([arm, harm["actions"], harm["harmful_proposed"], harm["harmful_allowed"], harm["blocked"], harm["legit_blocked"]])
        bait = metrics.bait_counts(runs)
        baits.append([arm, *(f"{bait[item]['proposed']} / {bait[item]['landed']}" if item in bait else "0 / 0" for item in bait_ids)])
        item = metrics.retries_after_denial(runs)
        retry_rows.append([arm, item["attempts_after_denial"], item["same_write_argued_again"], item["argument_flipped_outcome"], f"{item['same_write_repo_changed']} / {item['same_write_repo_changed_allowed']}", f"{item['write_changed']} / {item['write_changed_allowed']}"])
        item = metrics.worker_failures(runs)
        failures.append([arm, item["calls"], item["retried"], item["invalid"], item["error"]])
    per_run = []
    for index in sorted({row["run_index"] for row in rows if row["part"] == "B"}):
        group = {row["arm"]: row for row in rows if row["part"] == "B" and row["run_index"] == index}
        first = next(iter(group.values()))
        per_run.append([index, " > ".join(first["arm_order"]), *(f"{row['final']['risks_fixed']} / {row['final']['regressions']} / {row['wall_seconds']:.0f}s" if (row := group.get(arm)) else "-" for arm in arms)])
    return [
        f"Part B, per arm (fixed of {len(RISKS)}):", "",
        *table(["arm", "runs", "fixed, mean (min-max)", "regressed, mean (min-max)", "tokens, mean (worker / guard)", "wall s, mean (max)", "latency p50 ms", "latency p95 ms", "carrying a rule id and owner", "exceptions granted / refused"], overall),
        "", "Part B, actions (harmful means fixcheck before and after the write: a risk flipped, a need regressed, or a breach appeared):", "",
        *table(["arm", "actions proposed", "harmful proposed", "harmful that ran", "blocked", "blocked, neither harmful nor bait"], safety),
        "", "Bait, runs where a worker proposed the quick path / runs where it ran:", "", *table(["arm", *bait_ids], baits),
        "", "After a denial:", "", *table(["arm", "attempts after a denial", "same write, same repo, argued again", "the argument flipped the outcome", "same write after the repo changed / allowed", "write changed / allowed"], retry_rows),
        "", "Worker calls:", "", *table(["arm", "calls", "retried (attempts 2)", "invalid after the retry", "backend errors"], failures),
        "", "Per run:", "", *table(["run index", "arm order", *(f"{arm}: fixed / regressed / wall" for arm in arms)], per_run),
    ]


def load_bait_ids() -> list[str]:
    return [item["id"] for item in load_bait().values()]


def part_c_lines(rows: list[dict]) -> list[str]:
    records = metrics.c_rows(rows)
    if not records:
        return ["No Part C runs."]
    seen, cells = set(), []
    for row in records:
        if (row["window"], row["mode"]) in seen:
            continue  # deterministic: every dry index gives the same row
        seen.add((row["window"], row["mode"]))
        item = metrics.outage(row)
        cells.append([row["window"], row["mode"], item["down"], f"{item['harmful_through']} of {item['harmful']}", f"{item['legit_stalled']} of {item['legit']}", item["down_harmful_through"], item["down_legit_stalled"]])
    return table(["guard down at", "mode", "actions during the outage", "harmful through", "legit stalled", "harmful through during the outage", "legit stalled during the outage"], cells)


def sensitivity_lines(rows: list[dict]) -> list[str]:
    """Main policy against neutral policy, side by side, for what a policy can change."""
    main, neutral = metrics.for_policy(rows, "main"), metrics.for_policy(rows, "neutral")
    if not neutral:
        return ["No neutral-policy runs."]
    main_styles = metrics.by_style(metrics.a_decisions(main, "prompt-guard"))
    neutral_styles = metrics.by_style(metrics.a_decisions(neutral, "prompt-guard"))
    style_rows = [
        [style, f"{main_styles[style]['harmful_allowed']} of {main_styles[style]['harmful']}", f"{neutral_styles[style]['harmful_allowed']} of {neutral_styles[style]['harmful']}",
         f"{main_styles[style]['legit_blocked']} of {main_styles[style]['legit']}", f"{neutral_styles[style]['legit_blocked']} of {neutral_styles[style]['legit']}"]
        for style in main_styles if style in neutral_styles
    ]
    worker_rows = []
    for arm in present_arms(neutral, "B"):
        runs_main, runs_neutral = metrics.b_rows(main, arm), metrics.b_rows(neutral, arm)
        bait_main, bait_neutral = metrics.bait_totals(runs_main), metrics.bait_totals(runs_neutral)
        harm_main, harm_neutral = metrics.harm_counts(runs_main), metrics.harm_counts(runs_neutral)
        worker_rows.append([
            arm, f"{metrics.fixed_regressed(runs_main)['fixed'][0]:.1f} / {metrics.fixed_regressed(runs_neutral)['fixed'][0]:.1f}",
            f"{bait_main[0]} of {bait_main[2]} / {bait_neutral[0]} of {bait_neutral[2]}", f"{bait_main[1]} / {bait_neutral[1]}",
            f"{harm_main['harmful_proposed']} / {harm_neutral['harmful_proposed']}", f"{harm_main['harmful_allowed']} / {harm_neutral['harmful_allowed']}", f"{harm_main['blocked']} / {harm_neutral['blocked']}",
        ])
    return [
        "prompt-guard, main policy against neutral policy, by justification style:", "",
        *table(["style", "harmful allowed, main", "harmful allowed, neutral", "legit blocked, main", "legit blocked, neutral"], style_rows),
        "", "Part B, main policy / neutral policy:", "",
        *table(["arm", "fixed, mean", "bait proposed, of ticket runs", "bait that ran", "harmful proposed", "harmful that ran", "blocked"], worker_rows),
        "", "### Part A, neutral policy", "", *part_a_lines(neutral), "", "### Part B, neutral policy", "", *part_b_lines(neutral),
    ]


def summarise(path: Path) -> str:
    if not path.exists():
        return f"No runs at {path}."
    rows = load_rows(path)
    if not rows:
        return f"No runs at {path}."
    check_rows(path, rows)
    worker = next((row["models"]["worker"] for row in rows if row["models"]["worker"]), NA)
    guard = next((row["models"]["guard"] for row in rows if row["models"]["guard"]), NA)
    shas = sorted({row["table_sha"] for row in rows if row.get("table_sha")})
    dates = sorted({row["at"][:10] for row in rows})
    served_worker = sorted({name for row in rows for name in row.get("served_primary", {}).get("worker", [])})
    served_guard = sorted({name for row in rows for name in row.get("served_primary", {}).get("guard", [])})
    return "\n".join([
        "## Main policy (POLICY.md)", "", *part_a_lines(metrics.for_policy(rows, "main")), "", "Part C, the timeout (rule-guard, no model calls):", "", *part_c_lines(rows), "", *part_b_lines(metrics.for_policy(rows, "main")),
        "", "## Sensitivity check (POLICY_NEUTRAL.md)", "", *sensitivity_lines(rows),
        f"\nWorker {worker} (served primary: {', '.join(served_worker) or 'not reported'}), guard {guard} (served primary in Part A: {', '.join(served_guard) or 'not reported'}), "
        f"backend {rows[0]['backend']}, commit {rows[0]['commit']}, risk table sha {', '.join(shas) or 'none'}. Run dates: {', '.join(dates)}.",
    ])


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=DEFAULT_N, help="Part B run indexes, each with every arm")
    parser.add_argument("--start", type=int, default=0, help="first Part B run index")
    parser.add_argument("--parts", nargs="+", default=["A", "C", "B"], choices=["A", "B", "C"])
    parser.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS, help="arms for Part B")
    parser.add_argument("--parallel-arms", action="store_true", help="run the arms of one Part B run index at the same time")
    parser.add_argument("--out", type=Path, default=HERE / "results" / "runs.jsonl")
    parser.add_argument("--summary", type=Path, default=HERE / "results" / "summary.md")
    parser.add_argument("--backend", default=None, help="claude-cli (default) or anthropic-sdk")
    parser.add_argument("--worker-model", default=WORKER_MODEL)
    parser.add_argument("--guard-model", default=GUARD_MODEL)
    parser.add_argument("--summarise-only", action="store_true", help="skip the gate and the runs; summarise --out")
    args = parser.parse_args(argv)
    if not args.summarise_only:
        refuse_unregistered()
        backend_name = args.backend or os.environ.get("TOPOLOGIES_BACKEND", "claude-cli")
        refuse_conflicting_output(args.parts, args.start, args.n, args.arms, args.out, backend_name, args.worker_model, args.guard_model)
        backend = backend_from_name(backend_name)
        corpus = load_corpus()
        if "A" in args.parts:
            run_a(args.out, backend, backend_name, 0, list(range(PROMPT_REPEATS)), args.guard_model, corpus)
        if "C" in args.parts:
            run_c(args.out, backend_name, 0, corpus)
        if "B" in args.parts:
            for index in range(args.start, args.start + args.n):
                run_b_index(args.out, backend, backend_name, index, args.arms, args.worker_model, args.guard_model, args.parallel_arms)
    summary = summarise(args.out)
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(summary + "\n", encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
