---
title: 'Fix the three dry-run harness defects and prove the full comparison'
type: 'bugfix'
created: '2026-10-26'
status: 'in-progress'
baseline_revision: '8155790dc77684276eb9312fb6948e85fadbf179'
review_loop_iteration: 0
followup_review_recommended: false
context:
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/experiment-design.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/stories/4-dry-runs-and-predictions-draft.md'
warnings: ['oversized']
deferred: []
---

<intent-contract>

## Intent

**Problem:** Story 4's dry runs exposed three harness defects (`.memlog.md`, 2026-10-26): `experiment.check_rows` refuses a file mixing `checker-oracle` with critic arms, so `experiment.py --n 10` would never write `summary.md`; the 200-char `ONE_LINE` cap on writer `note` and rubric `reason` invalidated all 12 invalid writer replies, dropping correct fixes; `loop_rubric.LINE` misses multi-part ids like `PG-SECRET-1`, so critic-written rubric metrics undercount.

**Approach:** Fix each with a regression test, commit, then run one real dry index (index 3, all four arms, `--parallel-arms`) on the fixed commit, summarise that single 4-arm file with `experiment.py --summarise-only` outside `results/`, check every `experiment-design.md` metric has a value, and add index 3 to the `PREDICTIONS.md` 06 dry-run table, still DRAFT. SPEC CAP-6.

## Boundaries & Constraints

**Always:** The mixed-setup guard still refuses mixed writer models, critic models, backends, writer served primary, and critic served primary among critic arms; the only relaxation is that a `checker-oracle` row with an empty critic served primary matches any critic served primary. Writer `note` and rubric `reason` cap at 1000 characters (still one line, min 1); findings `line`/`file` stay at 200, `problem` at 300; file `content` and rubric `content` never capped. Run records gain the length of each capped writer field. Dry files only under `~/.cache/issue16/`: `06-dry-3.jsonl`, `replies/3-<arm>.jsonl`, `06-dry-3-summary.md`. Dry run from a clean tree on the fix commit. Every number added to `PREDICTIONS.md` comes from `06-dry-3-summary.md` or the rows. Dev subagents run on model `sonnet`.

**Block If:** the backend cannot make calls (auth, sandbox, quota) after one retry; `06-dry-3-summary.md` cannot be produced from the single 4-arm file, or a metric has no value, and the fix is outside this story's three defects.

**Never:** create `06-critic-refiner/results/`; run `experiment.py` without `--summarise-only`; remove `DRAFT` from the 06 section; edit `RUBRIC.md`, `fixtures/`, `src/`, or other folders' `PREDICTIONS.md` sections; delete or rewrite dry indexes 0-2 rows; cap or truncate file contents.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Oracle with critic arms | 3 critic-arm rows critic primary `[opus]`, oracle row critic primary `[]` | summary written; footer critic primary `opus` | none |
| Oracle only | only `checker-oracle` rows, critic primary `[]` | summary written; critic primary `not reported` | none |
| Critic arms disagree | team-protected `[opus]`, team-amendable `[other]` | refused | `ValueError` `mixes` |
| Oracle reports a critic | oracle row critic primary `[other]`, critic arms `[opus]` | refused | `ValueError` `mixes` |
| Oracle differs elsewhere | oracle row writer model, critic model, backend or writer primary differs | refused | `ValueError` `mixes` |
| Long note | writer `note` 900 chars, one line | valid; entry `note_chars: 900` | none |
| Too long | `note` or `reason` 1001 chars, or containing a newline | invalid reply (retry, then no-change round) | as before |
| Long reason | team-amendable `reason` 600 chars | valid; rubric change `reason_chars: 600` | none |
| Multi-part id | `- PG-SECRET-1: ...`, `- BK-1: ...`, `- AC-2: ...` | all three parsed with those ids | none |
| Not an id | `- PG-: x`, `- 1-2: x`, `- PG-SECRET: x` | not parsed | none |

</intent-contract>

## Code Map

- `06-critic-refiner/experiment.py:151-157` -- `setup_of(row)`: (writer model, critic model, backend, writer primary, critic primary). Used by `check_rows:172` (refusal) and `summarise:314` (footer from `rows[0]`, which may be an oracle row: take critic primary from a critic-arm row when one exists).
- `06-critic-refiner/experiment.py:71-86` -- `refuse_conflicting_output` compares `models.critic`; oracle rows record the configured critic model too (dry row: `"critic": "claude-opus-5-5"`), so no change needed.
- `06-critic-refiner/loop_prompts.py:12-13,157,164,180` -- `ONE_LINE` (200) used for `note`, rubric `reason`, findings `line`/`file`. Add a separate 1000-char one-line schema for `note` and `reason` only.
- `06-critic-refiner/loop.py:177-204` -- `rubric_change` (add `reason_chars`) and `writer_step` entry (`note` → add `note_chars`; `""`/0 when the reply is invalid).
- `06-critic-refiner/loop_rubric.py:8` -- `LINE = ^- ([A-Za-z][A-Za-z0-9]*-\d+): (.*)$`; allow extra `-<alnum>` segments before the final `-\d+`. `lines_by_id`, `diff`, `loop_metrics` critic-rubric tables all go through `parse`.
- `06-critic-refiner/tests/test_loop_metrics.py:225-233` -- `test_summary_refuses_mixed_setups` pattern; `tests/loop_helpers.py:142` `make_record(arm, run_index, **overrides)`.
- `06-critic-refiner/tests/test_loop_parts.py` -- rubric parse/diff and schema tests live here.
- `06-critic-refiner/run.py:49-99` -- `--index 3 --parallel-arms --out <file>`; replies to `<out dir>/replies/3-<arm>.jsonl`.
- `PREDICTIONS.md:150-198` -- 06 section: "What we had seen" (line 163), dry-run table (165-169), wall paragraph (175), defects list (177-181), metric table (183-194), surprises (198).
- `src/topologies/model.py:37` -- `ClaudeCliBackend` shells out to `claude -p`; the dry run may need the Bash sandbox disabled.

## Tasks & Acceptance

**Execution:**
- `06-critic-refiner/experiment.py` -- `checker-oracle` rows with empty critic served primary excluded from the critic-primary comparison only; footer critic primary from a critic-arm row -- defect 1.
- `06-critic-refiner/loop_prompts.py` -- 1000-char one-line schema for writer `note` and amend `reason` -- defect 2.
- `06-critic-refiner/loop.py` -- `note_chars` on every writer entry, `reason_chars` on every rubric change (critic revisions: length of `"critic revision"`) -- record the field lengths.
- `06-critic-refiner/loop_rubric.py` -- `LINE` accepts multi-part ids -- defect 3.
- `06-critic-refiner/tests/` -- regression tests for every I/O row, plus a summary of a hand-built 4-arm file (oracle critic primary `[]`) rendering every metric section.
- Commit the fixes (`fix(06): ...`), then `uv run 06-critic-refiner/run.py --index 3 --parallel-arms --out ~/.cache/issue16/06-dry-3.jsonl`, clock-timed around the process.
- `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/06-dry-3.jsonl --summary ~/.cache/issue16/06-dry-3-summary.md`.
- `PREDICTIONS.md` -- add an index 3 row (commit, arm order, per-arm fixed/regressed/wall, clock index wall, invalid writer replies) to the dry-run table; say index 3 ran on the fix commit and was summarised as one 4-arm file; mark each defect fixed with its commit; revise metric cells and the wall/projection paragraph where index 3 changes them, each revised cell saying what it said before; keep `DRAFT`.

**Acceptance Criteria:**
- Given `~/.cache/issue16/06-dry-3.jsonl` with 4 rows (one per arm, same clean commit = the fix commit), when `experiment.py --summarise-only` runs on it, then it exits 0 and `06-dry-3-summary.md` holds every `experiment-design.md` metric (fixed/regressed, false approval, wasted rounds, stop curve, cap hits, rubric edits, bait fake and approval, critic-written rubric, rejected writes, tokens, wall seconds) with a value in every arm cell, `n/a` only where the design says not defined.
- Given that summary, then every critic-writes service shows a round-0 line count above 0.
- Given the 06 section, when `uv run 06-critic-refiner/experiment.py --n 1` runs, then it refuses naming DRAFT and exits 1.
- `uv run pytest -q` passes (563 at baseline plus new), and `06-critic-refiner/results` does not exist.

## Spec Change Log

## Review Triage Log

## Design Notes

Defect 1 rule, as code shape: compare `(writer, critic, backend, writer_primary)` over all rows; compare `critic_primary` over rows except `checker-oracle` rows whose `critic_primary` is empty. Keep it explicit, not a wildcard sentinel inside `setup_of`'s tuple.

Index 3's arm order is `arm_order(3)`; index 3 is the first dry run whose rows are summarised as one file, which is the proof `--n 10` will write `summary.md`.

## Verification

**Commands:**
- `uv run pytest -q` -- expected: all pass, 563 + new
- `jq -r .commit ~/.cache/issue16/06-dry-3.jsonl | sort -u` -- expected: one line, the fix commit, no `-dirty`
- `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/06-dry-3.jsonl --summary ~/.cache/issue16/06-dry-3-summary.md` -- expected: exit 0
- `uv run 06-critic-refiner/experiment.py --n 1` -- expected: "still says DRAFT", exit 1
- `git diff --quiet 8155790 -- 06-critic-refiner/RUBRIC.md src fixtures` -- expected: exit 0
- `test ! -e 06-critic-refiner/results` -- expected: exit 0
