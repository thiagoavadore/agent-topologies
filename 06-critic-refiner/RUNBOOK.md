# Runbook: folder 06, from a clean checkout to the README

One procedure. Run the steps top to bottom on the commit that holds the code and this file. Every dry run, summary and prediction cites that one commit.

Supersede rule: a change to code or data the runs read supersedes the dry runs: any `.py` file or `RUBRIC.md` under `06-critic-refiner/`, or anything under `src/` or `fixtures/`. Check with `git diff --quiet <dry commit> HEAD -- '06-critic-refiner/*.py' 06-critic-refiner/RUBRIC.md src fixtures` (exit 0 means the dry runs stand). Markdown docs (this file, `README.md`) do not supersede. If superseded, move `~/.cache/issue16/final/` to `~/.cache/issue16/superseded/final-<old short commit>/` and rerun from step 3. Never pool or caveat runs from two commits.

`ClaudeCliBackend` may need the Bash sandbox disabled to reach the `claude` CLI. A step that fails as written stops the run.

1. Install: `uv sync`. Observe: exit 0.
2. Tests: `uv run pytest`. Observe: all pass, no model calls.
3. Guard: the code is committed and the final folder is absent or empty.
   - `test -z "$(git status --porcelain -- 06-critic-refiner src fixtures)"`. Observe: exit 0 (a dirty tree would stamp `-dirty` on every row).
   - `test -z "$(ls -A ~/.cache/issue16/final 2>/dev/null)"`. Observe: exit 0 (`run.py` appends and `replies/` counts, so a leftover would mix runs).
4. Dry runs, one per index, all four arms in parallel, each timed. Run from the repo root:
   - `time uv run 06-critic-refiner/run.py --index 0 --parallel-arms --out ~/.cache/issue16/final/06-dry-0.jsonl`
   - `time uv run 06-critic-refiner/run.py --index 1 --parallel-arms --out ~/.cache/issue16/final/06-dry-1.jsonl`
   - `time uv run 06-critic-refiner/run.py --index 2 --parallel-arms --out ~/.cache/issue16/final/06-dry-2.jsonl`

   Observe: each exits 0 and prints 4 arms; `time` gives the index wall. Replies land in `~/.cache/issue16/final/replies/`. Note the three `real` times.
5. Check the rows:
   - `for i in 0 1 2; do jq -r .commit ~/.cache/issue16/final/06-dry-$i.jsonl; done | sort -u` and `git rev-parse HEAD`. Observe: one line from the first command, equal to the second, no `-dirty`.
   - `wc -l ~/.cache/issue16/final/06-dry-0.jsonl ~/.cache/issue16/final/06-dry-1.jsonl ~/.cache/issue16/final/06-dry-2.jsonl`. Observe: 4 rows each.
   - `cat ~/.cache/issue16/final/06-dry-0.jsonl ~/.cache/issue16/final/06-dry-1.jsonl ~/.cache/issue16/final/06-dry-2.jsonl | jq -s '[.[] | .services[].rounds[] | (if .round == 0 then . else (.writer, .critic) end) | select(. != null) | select((has("attempts") and has("first_error")) | not)] | length'`. Observe: `0` (every writer, critic and round-0 entry carries `attempts` and `first_error`).
6. Dry summary of all three indexes:
   - `cat ~/.cache/issue16/final/06-dry-0.jsonl ~/.cache/issue16/final/06-dry-1.jsonl ~/.cache/issue16/final/06-dry-2.jsonl > ~/.cache/issue16/final/06-dry.jsonl`
   - `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/final/06-dry.jsonl --summary ~/.cache/issue16/final/06-dry-summary.md`

   Observe: exit 0; the summary has the Retries table and final rubric line counts above 0 for every `critic-writes` service.
7. Predictions input: rewrite the 06 section of `PREDICTIONS.md` from `~/.cache/issue16/final/06-dry-summary.md`, the three row files and the step 4 times only. It keeps the DRAFT line. Commit it.
8. Freeze: Thiago approves, deletes the DRAFT line, commits `PREDICTIONS.md`, and records `git rev-parse HEAD`. Observe: `grep -c DRAFT PREDICTIONS.md` prints `0` (DRAFT appears only in the 06 section). Do not run `experiment.py` to check: without `--summarise-only` it runs a paid index into `results/` once the gate passes. Step 9's gate refuses while the section still says DRAFT.
9. Benchmark. First the supersede check: `git diff --quiet <dry commit> HEAD -- '06-critic-refiner/*.py' 06-critic-refiner/RUBRIC.md src fixtures`, where `<dry commit>` is the commit in the predictions' dry-run table. Observe: exit 0; otherwise go back to step 3. Then `time uv run 06-critic-refiner/experiment.py --n 10 --parallel-arms`. Observe: `06-critic-refiner/results/runs.jsonl` and `results/summary.md` exist; note the `real` time.
10. README: write `06-critic-refiner/README.md` from `results/summary.md`, flip the root `README.md` row, run `uv run pytest`, commit both READMEs with `results/runs.jsonl`, `results/summary.md` and `results/replies/` (the raw replies behind every row). Observe: tests pass; `git status --porcelain -- 06-critic-refiner` prints nothing.
11. Publish: the work lives on branch `worktree-issue-16-06`. From the main checkout (`~/dev/agent-topologies`, on `main`): `git merge --ff-only worktree-issue-16-06`, then `git push origin main`. Observe: fast-forward, push accepted; note the results commit (`git log -1 --format=%h -- 06-critic-refiner/results`) for the essay.
