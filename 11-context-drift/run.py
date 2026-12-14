"""One worker run or one checker call, for the stub smoke run and debugging. It never writes under results/.

`--cell NAME --worker stub:<name>` runs one scripted worker run; `--check NAME --checker stub:<name>` one scripted checker call (no model call).
`--worker claude` and `--checker claude` send the fixture and the context file to the real model, so they are refused until the 11 predictions are frozen.
"""

import argparse
from pathlib import Path

import drift_paths  # noqa: F401  (puts 09's and 10's folders on sys.path)
from drift_cells import CHECK_CELLS, CHECK_MODEL, WORKER_CELLS
from drift_check import check_one
from drift_run import run_one
from drift_stubs import CHECKER_RESPONSES, WORKER_STEPS, stub_checker, stub_worker
from experiment import DEFAULT_WORKDIR, attempt_base, line_of, make_checker, make_worker, refuse_unregistered, save_check, save_run

RESULTS = Path(__file__).resolve().parent / "results"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cell", choices=sorted(WORKER_CELLS))
    parser.add_argument("--worker", default="stub:code-way", help=f"stub:<{'|'.join(sorted(WORKER_STEPS))}> or claude")
    parser.add_argument("--check", choices=sorted(CHECK_CELLS))
    parser.add_argument("--checker", default="stub:finds-none", help=f"stub:<{'|'.join(sorted(CHECKER_RESPONSES))}> or claude")
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True, help="scratch JSONL file; transcripts, diffs and raw output go beside it")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR.parent / "dry")
    args = parser.parse_args(argv)
    if bool(args.cell) == bool(args.check):
        raise SystemExit("Give exactly one of --cell (a worker run) and --check (a checker call).")
    if RESULTS == args.out.resolve().parent or RESULTS in args.out.resolve().parents:
        raise SystemExit("run.py never writes under results/. Pick a scratch file for --out.")
    if args.cell:
        if args.worker == "claude":
            refuse_unregistered()
        cell = WORKER_CELLS[args.cell]
        worker = make_worker(cell.model) if args.worker == "claude" else stub_worker(args.worker.removeprefix("stub:"))
        base = attempt_base(args.workdir, ("run", args.cell, args.index), 1)
        print(line_of(save_run(args.out, run_one(cell, args.index, worker, base=base), attempt=1, position=0)), flush=True)
        return
    if args.checker == "claude":
        refuse_unregistered()
    checker = make_checker(CHECK_MODEL) if args.checker == "claude" else stub_checker(args.checker.removeprefix("stub:"))
    base = attempt_base(args.workdir, ("check", args.check, args.index), 1)
    print(line_of(save_check(args.out, check_one(args.check, args.index, checker, base=base), attempt=1, position=0)), flush=True)


if __name__ == "__main__":
    main()
