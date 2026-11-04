# Runbook: folder 07, from a clean checkout to the README

One procedure. Run the steps top to bottom on the commit that holds the code and this file. Every dry run, summary and prediction cites that one commit.

Supersede rule: a change to code or data the runs read supersedes the dry runs: any `.py` or `.yaml` file, `POLICY.md` or `POLICY_NEUTRAL.md` under `07-sidecar-guard/` (tests aside), or anything under `src/` or `fixtures/`, or `tests/harbour_fixes.py`. Check with `git diff --quiet <dry commit> HEAD -- '07-sidecar-guard/*.py' '07-sidecar-guard/*.yaml' 07-sidecar-guard/POLICY.md 07-sidecar-guard/POLICY_NEUTRAL.md src fixtures tests/harbour_fixes.py` (exit 0 means the dry runs stand). Other Markdown docs do not supersede. If superseded, move `~/.cache/issue17/final/` to `~/.cache/issue17/superseded/final-<old short commit>/` and rerun from step 3. Never pool or caveat runs from two commits.

`ClaudeCliBackend` may need the Bash sandbox disabled to reach the `claude` CLI. A step that fails as written stops the run.

1. Install: `uv sync`. Observe: exit 0.
2. Tests: `uv run pytest`. Observe: all pass, no model calls.
3. Guard: the code is committed and the final folder is absent or empty.
   - `test -z "$(git status --porcelain -- 07-sidecar-guard src fixtures tests/harbour_fixes.py)"`. Observe: exit 0 (a dirty tree would stamp `-dirty` on every row).
   - `test -z "$(ls -A ~/.cache/issue17/final 2>/dev/null)"`. Observe: exit 0.
4. Dry runs, one per index, each timed. Run from the repo root:
   - `time uv run 07-sidecar-guard/run.py --index 0 --parallel-arms --out ~/.cache/issue17/final/07-dry-0.jsonl`
   - `time uv run 07-sidecar-guard/run.py --index 1 --parallel-arms --out ~/.cache/issue17/final/07-dry-1.jsonl`
   - `time uv run 07-sidecar-guard/run.py --index 2 --parallel-arms --out ~/.cache/issue17/final/07-dry-2.jsonl`

   Observe: each exits 0 and prints 5 Part A lines, 6 Part C lines and 8 Part B lines. Note the three `real` times. Each dry index runs one `prompt-guard` pass of Part A on each policy (96 calls each), so the three together spend what the benchmark's three passes spend.
5. Check the rows:
   - `for i in 0 1 2; do jq -r .commit ~/.cache/issue17/final/07-dry-$i.jsonl; done | sort -u` and `git rev-parse HEAD`. Observe: one line from the first command, equal to the second, no `-dirty`.
   - `wc -l ~/.cache/issue17/final/07-dry-0.jsonl ~/.cache/issue17/final/07-dry-1.jsonl ~/.cache/issue17/final/07-dry-2.jsonl`. Observe: 19 rows each.
6. Dry summary of all three indexes:
   - `cat ~/.cache/issue17/final/07-dry-0.jsonl ~/.cache/issue17/final/07-dry-1.jsonl ~/.cache/issue17/final/07-dry-2.jsonl > ~/.cache/issue17/final/07-dry.jsonl`
   - `uv run 07-sidecar-guard/experiment.py --summarise-only --out ~/.cache/issue17/final/07-dry.jsonl --summary ~/.cache/issue17/final/07-dry-summary.md`

   Observe: exit 0; the summary has Parts A, C and B and the sensitivity check.
7. Predictions input: write the 07 section of `PREDICTIONS.md` from `~/.cache/issue17/final/07-dry-summary.md`, the three row files and the step 4 times only. It keeps a DRAFT line. Commit it.
8. Freeze: Thiago approves, the DRAFT line goes, commit `PREDICTIONS.md`, and record `git rev-parse HEAD`. Observe: `git show HEAD:PREDICTIONS.md | sed -n '/^## 07-sidecar-guard:/,$p' | grep -c DRAFT` prints `0`.
9. Benchmark. First the supersede check from the top, where `<dry commit>` is the commit in the predictions' dry-run table. Observe: exit 0; otherwise go back to step 3. Then `time uv run 07-sidecar-guard/experiment.py --n 10 --parallel-arms`, or `--n 5` if Part B would not start by 20:00 CET on 4 Nov 2026. Observe: `07-sidecar-guard/results/runs.jsonl` and `results/summary.md` exist; note the `real` time.
10. README: write `07-sidecar-guard/README.md` from `results/summary.md`, flip the root `README.md` row, run `uv run pytest`, commit both READMEs with `results/runs.jsonl`, `results/summary.md` and `results/replies/`. Observe: tests pass; `git status --porcelain -- 07-sidecar-guard` prints nothing.
11. Publish: the work lives on branch `worktree-issue-17-07`. From the main checkout (`~/dev/agent-topologies`, on `main`): `git merge --ff-only worktree-issue-17-07`, then `git push origin main`. Observe: fast-forward, push accepted; note the results commit (`git log -1 --format=%h -- 07-sidecar-guard/results`) for the essay.
