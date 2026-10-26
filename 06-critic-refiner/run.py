"""Run one run index of the critic-refiner experiment: every arm (or `--arms`), once, in that index's rotated order.

Single runs are for looking, not for the benchmark: output goes to a scratch file, never to results/runs.jsonl.
"""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loop import CRITIC_MODEL, WRITER_MODEL, arm_order, run_row
from loop_prompts import ARMS
from topologies.model import backend_from_name

BENCHMARK_FILE = Path(__file__).resolve().parent / "results" / "runs.jsonl"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, default=0, help="run index; sets the arm order (rotated left by index %% 4)")
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS), help="arms to run (default all)")
    parser.add_argument("--parallel-arms", action="store_true", help="run the arms at the same time")
    parser.add_argument("--out", type=Path, default=None, help="append one row per arm to this scratch JSONL file; replies go beside it")
    parser.add_argument("--backend", default=None, help="claude-cli (default) or anthropic-sdk")
    parser.add_argument("--writer-model", default=WRITER_MODEL)
    parser.add_argument("--critic-model", default=CRITIC_MODEL)
    parser.add_argument("--keep", type=Path, default=None, help="keep the scratch repos here, one folder per arm")
    parser.add_argument("--json", action="store_true", help="print the full rows as JSON")
    return parser.parse_args(argv)


def describe(row: dict) -> str:
    final = row["final"]
    lines = [
        f"arm {row['arm']} (position {row['arm_position'] + 1} of {len(row['arm_order'])}), run index {row['run_index']}: "
        f"fixed {final['risks_fixed']}/{final['risks_total']}, regressions {final['regressions']} {final['regressed']}, "
        f"outside contract {final['outside_contract']}"
    ]
    for service, loop in row["services"].items():
        rejected = sum(len(item["writer"]["rejected"]) for item in loop["rounds"] if "writer" in item)
        edits = sum(len(item["rubric_changes"]) for item in loop["rounds"] if "rubric_changes" in item)
        lines.append(f"  {service}: closed {loop['closed'] or 'open'} at round {loop['closed_round']}, rejected writes {rejected}, rubric edits {edits}")
    lines.append(f"  fixed after each round: {[len(item['fixed']) for item in row['snapshots']]}")
    lines.append(f"  tokens writer {row['tokens']['writer']}, critic {row['tokens']['critic']}; wall {row['wall_seconds']}s")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.out and args.out.resolve() == BENCHMARK_FILE:
        raise SystemExit("run.py never writes results/runs.jsonl: that file is for experiment.py. Pick a scratch file for --out.")
    arms = [arm for arm in arm_order(args.index) if arm in args.arms]
    used = [arm for arm in arms if args.keep and (args.keep / arm / "repo").exists()]
    if used:
        raise SystemExit(f"--keep {args.keep} already holds a repo for {', '.join(used)}: pick an empty folder.")
    backend_name = args.backend or os.environ.get("TOPOLOGIES_BACKEND", "claude-cli")
    backend = backend_from_name(backend_name)

    def run_one(arm: str) -> tuple[dict, list[dict]]:
        return run_row(
            backend_name=backend_name, arm=arm, run_index=args.index, backend=backend,
            writer_model=args.writer_model, critic_model=args.critic_model, workdir=args.keep / arm if args.keep else None,
        )

    def save(row: dict, replies: list[dict]) -> None:
        """Append as soon as an arm finishes, so a later arm's crash does not lose paid-for runs."""
        if not args.out:
            return
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("a") as handle:
            handle.write(json.dumps(row) + "\n")
        replies_dir = args.out.parent / "replies"
        replies_dir.mkdir(exist_ok=True)
        # Appended like the rows, so a rerun of the same index keeps every row's replies.
        with (replies_dir / f"{args.index}-{row['arm']}.jsonl").open("a") as handle:
            handle.write("".join(json.dumps(item) + "\n" for item in replies))

    rows, failure = [], None
    if args.parallel_arms:
        with ThreadPoolExecutor(max_workers=len(arms)) as pool:
            futures = [pool.submit(run_one, arm) for arm in arms]
            # Rows land in arm order; a failed arm is raised only after every finished arm is saved.
            for future in futures:
                try:
                    row, replies = future.result()
                except Exception as error:
                    failure = failure or error
                    continue
                save(row, replies)
                rows.append(row)
    else:
        for arm in arms:
            row, replies = run_one(arm)
            save(row, replies)
            rows.append(row)
    print(json.dumps(rows, indent=2) if args.json else "\n".join(describe(row) for row in rows))
    if failure:
        raise failure


if __name__ == "__main__":
    main()
