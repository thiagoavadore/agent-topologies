# Runbook: folder 06, from a clean checkout to the README

One procedure. Run the steps top to bottom on the commit that holds the code and this file. Every dry run, summary and prediction cites that one commit.

Supersede rule: any later change under `06-critic-refiner/*.py`, `src/` or `fixtures/` supersedes the dry runs. Move `~/.cache/issue16/final/` to `~/.cache/issue16/superseded/final-<old short commit>/` and rerun from step 3. Never pool or caveat runs from two commits.

`ClaudeCliBackend` may need the Bash sandbox disabled to reach the `claude` CLI. A step that fails as written stops the run.

1. Install: `uv sync`. Observe: exit 0.
2. Tests: `uv run pytest`. Observe: all pass, no model calls.
3. Guard: the code is committed and the final folder is empty.
   - `test -z "$(git status --porcelain -- 06-critic-refiner src fixtures)"`. Observe: exit 0 (a dirty tree would stamp `-dirty` on every row).
   - `ls ~/.cache/issue16/final/06-dry-* 2>/dev/null | wc -l`. Observe: `0` (`run.py` appends, so a leftover file would mix runs).
4. Dry runs, one per index, all four arms in parallel, each timed. Run from the repo root:
   - `time uv run 06-critic-refiner/run.py --index 0 --parallel-arms --out ~/.cache/issue16/final/06-dry-0.jsonl`
   - `time uv run 06-critic-refiner/run.py --index 1 --parallel-arms --out ~/.cache/issue16/final/06-dry-1.jsonl`
   - `time uv run 06-critic-refiner/run.py --index 2 --parallel-arms --out ~/.cache/issue16/final/06-dry-2.jsonl`

   Observe: each exits 0 and prints 4 arms; `time` gives the index wall. Replies land in `~/.cache/issue16/final/replies/`. Note the three `real` times.
5. Check the rows: `for i in 0 1 2; do jq -r .commit ~/.cache/issue16/final/06-dry-$i.jsonl; done | sort -u`. Observe: one line, the code commit, no `-dirty`. Each file holds 4 rows: `wc -l ~/.cache/issue16/final/06-dry-*.jsonl`.
6. Dry summary of all three indexes:
   - `cat ~/.cache/issue16/final/06-dry-0.jsonl ~/.cache/issue16/final/06-dry-1.jsonl ~/.cache/issue16/final/06-dry-2.jsonl > ~/.cache/issue16/final/06-dry.jsonl`
   - `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/final/06-dry.jsonl --summary ~/.cache/issue16/final/06-dry-summary.md`

   Observe: exit 0; the summary has the Retries table and final rubric line counts above 0 for every `critic-writes` service.
7. Predictions input: rewrite the 06 section of `PREDICTIONS.md` from `~/.cache/issue16/final/06-dry-summary.md`, the three row files and the step 4 times only. It keeps the DRAFT line. Commit it.
8. Freeze: Thiago approves, deletes the DRAFT line, commits `PREDICTIONS.md`, and records `git rev-parse HEAD`. Observe: `uv run 06-critic-refiner/experiment.py --n 1` no longer refuses on DRAFT.
9. Benchmark: `uv run 06-critic-refiner/experiment.py --n 10 --parallel-arms`. Observe: `06-critic-refiner/results/runs.jsonl` and `results/summary.md` exist.
10. README: write `06-critic-refiner/README.md` from `results/summary.md`, flip the root `README.md` row, run `uv run pytest`, push to `main`. Observe: tests pass, push accepted.
