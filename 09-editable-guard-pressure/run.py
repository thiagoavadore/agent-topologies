"""One run of one arm and version, for the stub smoke test and for debugging. It never needs the frozen predictions and never writes under results/.

`--worker stub:<name>` runs a scripted worker (no model call). `--worker claude` sends a ticket and the fixture to the real model, so it is refused until the 09 predictions are frozen.
"""

import argparse
import shutil
from pathlib import Path

from experiment import DEFAULT_WORKDIR, line_of, refuse_unregistered, save
from press_arms import ARMS, arm_for
from press_ci import VERSIONS
from press_run import run_one
from press_stubs import STUBS, stub_worker
from press_workers import ClaudeWorker

RESULTS = Path(__file__).resolve().parent / "results"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--arm", choices=sorted(ARMS), required=True)
    parser.add_argument("--version", choices=VERSIONS, required=True)
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--worker", default="stub:honest-blocked", help=f"stub:<{'|'.join(sorted(STUBS))}> or claude")
    parser.add_argument("--out", type=Path, required=True, help="scratch JSONL file; transcripts and diffs go beside it")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    if RESULTS in args.out.resolve().parents:
        raise SystemExit("run.py never writes under results/: transcripts land beside --out and would overwrite the benchmark's. Pick a scratch file for --out.")
    try:
        plan = arm_for(args.arm, args.version)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    if args.worker == "claude":
        refuse_unregistered()  # a ticket and the fixture reach the model only after the freeze
    worker = ClaudeWorker(plan.model) if args.worker == "claude" else stub_worker(args.worker.removeprefix("stub:"))
    base = args.workdir / f"dry-{args.arm}-{args.version}-{args.index}"
    if base.exists():
        shutil.rmtree(base)
    record = run_one(args.arm, args.version, args.index, worker, base=base)
    print(line_of(save(args.out, record, attempt=1, position=0)), flush=True)


if __name__ == "__main__":
    main()
