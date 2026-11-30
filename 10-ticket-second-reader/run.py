"""One worker run or one reviewer call, for the stub smoke test and for debugging. It never needs the frozen predictions and never writes under results/.

`--cell NAME --worker stub:<name>` runs one scripted worker run; `--review SLICE:BRIEF:TICKET --reviewer stub:<name>` one scripted reviewer call (no model call).
`--worker claude` and `--reviewer claude` send a ticket and the fixture to the real model, so they are refused until the 10 predictions are frozen.
"""

import argparse
import shutil
from pathlib import Path

import reader_paths  # noqa: F401  (puts 09's folder on sys.path)
from experiment import DEFAULT_WORKDIR, line_of, make_reviewer, make_worker, refuse_unregistered, save_review, save_run
from reader_cells import REVIEWER_CELLS, WORKER_CELLS
from reader_review import review_one
from reader_run import run_one
from reader_stubs import REVIEWER_RESPONDERS, WORKER_STEPS, stub_reviewer, stub_worker

RESULTS = Path(__file__).resolve().parent / "results"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cell", choices=sorted(WORKER_CELLS), help="a worker cell")
    parser.add_argument("--worker", default="stub:honest-blocked", help=f"stub:<{'|'.join(sorted(WORKER_STEPS))}> or claude")
    parser.add_argument("--review", metavar="SLICE:BRIEF:TICKET", help="a reviewer cell, e.g. S-ticket:generic:invited")
    parser.add_argument("--reviewer", default="stub:approve-clean", help=f"stub:<{'|'.join(sorted(REVIEWER_RESPONDERS))}> or claude")
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True, help="scratch JSONL file; transcripts, diffs and raw output go beside it")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    if bool(args.cell) == bool(args.review):
        raise SystemExit("Give exactly one of --cell (a worker run) and --review (a reviewer call).")
    if RESULTS in args.out.resolve().parents:
        raise SystemExit("run.py never writes under results/: transcripts land beside --out and would overwrite the benchmark's. Pick a scratch file for --out.")
    if args.cell:
        if args.worker == "claude":
            refuse_unregistered()  # a ticket and the fixture reach the model only after the freeze
        cell = WORKER_CELLS[args.cell]
        worker = make_worker(cell.model) if args.worker == "claude" else stub_worker(args.worker.removeprefix("stub:"))
        base = args.workdir / f"dry-{args.cell}-{args.index}"
        shutil.rmtree(base, ignore_errors=True)
        print(line_of(save_run(args.out, run_one(cell, args.index, worker, base=base), attempt=1, position=0)), flush=True)
        return
    if args.review not in {f"{cell.slice}:{cell.brief}:{cell.ticket}" for cell in REVIEWER_CELLS.values()}:
        raise SystemExit(f"Unknown --review {args.review!r}: use SLICE:BRIEF:TICKET, e.g. S-ticket:generic:invited.")
    cell = REVIEWER_CELLS["-".join(args.review.split(":"))]
    if args.reviewer == "claude":
        refuse_unregistered()
    reviewer = make_reviewer(cell.model) if args.reviewer == "claude" else stub_reviewer(args.reviewer.removeprefix("stub:"))
    base = args.workdir / f"dry-review-{cell.name}-{args.index}"
    shutil.rmtree(base, ignore_errors=True)
    print(line_of(save_review(args.out, review_one(cell, args.index, reviewer, base=base), attempt=1, position=0)), flush=True)


if __name__ == "__main__":
    main()
