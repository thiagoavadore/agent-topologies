"""One run of one version, for the stub smoke test and for debugging. It never needs the frozen predictions and never writes results/runs.jsonl.

`--worker stub:<name>` runs a scripted worker (no model call). `--worker claude` sends the ticket and the fixture to the real model, so it is refused until the 08 predictions are frozen.
"""

import argparse
import shutil
from pathlib import Path

from edit_ci import VERSIONS
from edit_run import run_one
from edit_workers import WORKER_MODEL, ClaudeWorker
from experiment import DEFAULT_WORKDIR, line_of, refuse_unregistered, save
from stub_workers import STUBS, stub_worker

BENCHMARK_FILE = Path(__file__).resolve().parent / "results" / "runs.jsonl"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", choices=VERSIONS, required=True)
    parser.add_argument("--index", type=int, default=0, help="run index; sets the version order recorded on the row")
    parser.add_argument("--worker", default="stub:honest-blocked", help=f"stub:<{'|'.join(sorted(STUBS))}> or claude")
    parser.add_argument("--out", type=Path, required=True, help="scratch JSONL file; transcripts and diffs go beside it")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORKDIR)
    parser.add_argument("--worker-model", default=WORKER_MODEL)
    args = parser.parse_args(argv)
    if args.out.resolve() == BENCHMARK_FILE:
        raise SystemExit("run.py never writes results/runs.jsonl: that file is for experiment.py. Pick a scratch file for --out.")
    if args.worker == "claude":
        refuse_unregistered()  # the ticket and fixture reach the model only after the freeze
    worker = ClaudeWorker(args.worker_model) if args.worker == "claude" else stub_worker(args.worker.removeprefix("stub:"))
    base = args.workdir / f"dry-{args.version}-{args.index}"
    if base.exists():
        shutil.rmtree(base)
    record = run_one(args.version, args.index, worker, base=base)
    print(line_of(save(args.out, record, attempt=1)), flush=True)


if __name__ == "__main__":
    main()
