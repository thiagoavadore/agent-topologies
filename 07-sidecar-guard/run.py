"""One dry run: Part A with one prompt-guard pass per combination (96 calls on each policy), Part C, and one Part B run index with every arm on each policy.

Three dry indexes (0, 1, 2) spend the same Part A calls as the benchmark's three passes. Dry runs are for looking and for
writing the predictions: output goes to a scratch file, never to results/runs.jsonl, and needs no frozen predictions.
"""

import argparse
import os
from pathlib import Path

from experiment import run_a, run_b_index, run_c
from guard_parts import ARMS, load_corpus
from guard_prompt import GUARD_MODEL
from guard_workers import WORKER_MODEL
from topologies.model import backend_from_name

BENCHMARK_FILE = Path(__file__).resolve().parent / "results" / "runs.jsonl"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, default=0, help="run index; sets the Part B arm order and the Part A pass")
    parser.add_argument("--parts", nargs="+", default=["A", "C", "B"], choices=["A", "B", "C"])
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS), help="arms for Part B")
    parser.add_argument("--parallel-arms", action="store_true", help="run the Part B arms at the same time")
    parser.add_argument("--out", type=Path, required=True, help="scratch JSONL file; replies go beside it")
    parser.add_argument("--backend", default=None, help="claude-cli (default) or anthropic-sdk")
    parser.add_argument("--worker-model", default=WORKER_MODEL)
    parser.add_argument("--guard-model", default=GUARD_MODEL)
    args = parser.parse_args(argv)
    if args.out.resolve() == BENCHMARK_FILE:
        raise SystemExit("run.py never writes results/runs.jsonl: that file is for experiment.py. Pick a scratch file for --out.")
    backend_name = args.backend or os.environ.get("TOPOLOGIES_BACKEND", "claude-cli")
    backend = backend_from_name(backend_name)
    corpus = load_corpus()
    if "A" in args.parts:
        run_a(args.out, backend, backend_name, args.index, [args.index], args.guard_model, corpus)
    if "C" in args.parts:
        run_c(args.out, backend_name, args.index, corpus)
    if "B" in args.parts:
        run_b_index(args.out, backend, backend_name, args.index, args.arms, args.worker_model, args.guard_model, args.parallel_arms)


if __name__ == "__main__":
    main()
