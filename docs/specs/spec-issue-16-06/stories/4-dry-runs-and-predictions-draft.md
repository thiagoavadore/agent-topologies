---
title: 'Dry runs and predictions draft'
type: 'chore'
created: '2026-10-26'
baseline_revision: '5588e88febd6476eecda3972fc187120deed900a'
status: 'done'
review_loop_iteration: 0
followup_review_recommended: true
context:
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/SPEC.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/experiment-design.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/predictions-draft.md'
warnings: []
deferred:
  - summary: >-
      experiment.check_rows refuses a file mixing checker-oracle with critic arms, so the n=10 summary will refuse results/runs.jsonl.
    evidence: |-
      Oracle rows have served_primary critic [] while critic arms have ['claude-opus-5-5']; setup_of includes it. Dry-run summarise of all 12 rows raised "mixes models, served primary models or backends". Story-3 tests used a scripted backend with no served models, so they passed.
    location: >-
      06-critic-refiner/experiment.py:151
    severity: medium
  - summary: >-
      The 200-character ONE_LINE cap on writer note and rubric reason invalidates whole rounds, dropping correct fixes.
    evidence: |-
      All 12 invalid writer replies in 3 dry indexes were maxLength failures (11 note, 1 reason); team-amendable 8, team-protected 3, critic-writes 1. Inflates wasted rounds and cap hits in the team arms.
    location: >-
      06-critic-refiner/loop_prompts.py:12
    severity: medium
  - summary: >-
      loop_rubric.LINE does not match multi-segment ids like PG-SECRET-1 that the critic-writes round 0 produces, so critic-written rubric metrics undercount.
    evidence: |-
      Regex `[A-Za-z][A-Za-z0-9]*-\d+`; payments-gateway critic-written rubric parsed to 0 lines in 3 of 3 dry runs though the raw text holds PG-SECRET-1.. lines.
    location: >-
      06-critic-refiner/loop_rubric.py:8
    severity: medium
---

<intent-contract>

## Intent

**Problem:** The 06 benchmark cannot start until `PREDICTIONS.md` holds a frozen 06 section, and the predictions must disclose what dry runs showed; no dry run has happened yet, so neither the priors nor the `--parallel-arms` wall time (the Tue 08:00 deadline depends on it) are checked against reality.

**Approach:** Run 2 or 3 real `claude-cli` dry run indexes, all four arms, with `--parallel-arms`, into `~/.cache/issue16/`; summarise them with the existing `experiment.py --summarise-only`; write the `## 06-critic-refiner:` section at the end of `PREDICTIONS.md` from `predictions-draft.md` plus a dry-run table, with `DRAFT` on its first line. SPEC CAP-7.

## Boundaries & Constraints

**Always:** Dry-run rows, replies and summaries live only under `~/.cache/issue16/` (`06-dry-<i>.jsonl`, `replies/`, `06-dry.jsonl` concatenation, `06-dry-summary.md`, `06-dry-<i>.log`). Run from a clean tree so rows carry a clean `commit`. Every dry-run number in the section comes from `06-dry-summary.md` or the rows, never estimated. Keep `DRAFT` in the 06 section. Predictions keep the draft's directions unless a dry run contradicts one; each changed cell says what was seen. Disclose each dry run: index, arm order, commit, file, wall seconds per arm and for the index, failures/rate-limit errors, what was seen.

**Block If:** the backend cannot make calls at all (auth, sandbox, quota) after one retry; a dry run shows a harness bug that makes rows unusable (fix needs a code change outside this story's scope, which would change the commit the predictions cite).

**Never:** write `06-critic-refiner/results/`; run `experiment.py` without `--summarise-only`; remove `DRAFT` or freeze the predictions; edit code, `RUBRIC.md`, `fixtures/`, `src/`, or other folders' sections of `PREDICTIONS.md`; run dry run indexes concurrently with each other (the parallel figure must be 4 arms, as in the benchmark).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Parallel OK | index 0 with `--parallel-arms` finishes, failures table near 0 | indexes 1 (and 2 if time allows) also parallel | none |
| Rate limits | backend `error` entries cluster in the parallel run | no rerun; record the error count per arm and state that the benchmark may need arms 2 at a time (SPEC Open Questions) | disclosed in the section |
| Arm crash | `run.py` raises after saving other arms | rows kept; disclose the crash; continue with next index | disclosed |
| Gate | `experiment.py --n 1` after the section is written | refuses naming DRAFT, no model call | expected |

</intent-contract>

## Code Map

- `06-critic-refiner/run.py:49-99` -- `--index`, `--parallel-arms`, `--out`; appends rows, replies to `<out dir>/replies/<index>-<arm>.jsonl`; refuses `results/runs.jsonl`.
- `06-critic-refiner/experiment.py:345-363` -- `--summarise-only --out <file> --summary <file>` skips the gate and renders every metric table; `check_rows` refuses mixed commits/models.
- `06-critic-refiner/experiment.py:33,38-60` -- `HEADING = "## 06-critic-refiner:"`; section ends at next `^## \d\d-` or EOF; any `DRAFT` refuses; `predictions_uncommitted` also refuses.
- `PREDICTIONS.md` -- 06 section goes after the last section (`## 04-hierarchical, blind leads`, line 128). Shape to copy: 05 section (line 90, design facts, metric table with dry-run numbers in cells) and the 04-blind "What we had seen before writing this" paragraph (line 134) naming files under `~/.cache/`.
- `docs/specs/spec-issue-16-06/predictions-draft.md` -- source text and table; its line 9 placeholder becomes the dry-run table.
- `src/topologies/model.py:37` -- `ClaudeCliBackend` shells out to `claude -p`; may need the Bash sandbox disabled.

## Tasks & Acceptance

**Execution:**
- `~/.cache/issue16/06-dry-<i>.jsonl` -- `uv run 06-critic-refiner/run.py --index <i> --parallel-arms --out ~/.cache/issue16/06-dry-<i>.jsonl` for i = 0, 1 (2 if index 1 wall < 30 min and it is before 19:00 CET), wall from each row's `wall_seconds` plus a clock reading around the process where the run is backgrounded (`/usr/bin/time` wrappers are refused by the command checker) -- real calls, measured wall.
- `~/.cache/issue16/06-dry-summary-critic-arms.md`, `06-dry-summary-oracle.md` -- split the index rows into `06-dry-critic-arms.jsonl` and `06-dry-oracle.jsonl`, run `experiment.py --summarise-only` on each -- deterministic metrics (`check_rows` refuses oracle rows mixed with critic arms).
- `PREDICTIONS.md` -- append `## 06-critic-refiner: who writes the rubric, and can the writer game it?` with `DRAFT` first, then the draft's text, the dry-run table, revised metric cells and the surprise list -- the pre-registration Thiago approves.
- `docs/specs/spec-issue-16-06/predictions-draft.md` -- replace the line-9 placeholder with a pointer to the `PREDICTIONS.md` 06 section -- one fact, one home.

**Acceptance Criteria:**
- Given the 06 section, when `uv run 06-critic-refiner/experiment.py --n 1` runs, then it refuses naming DRAFT and exits non-zero with no model call.
- Given the section, then every dry-run number in it matches the two split summaries or the rows, and it states the measured index wall time with 4 parallel arms and the projected n=10 wall time.
- `uv run pytest -q` passes (563 at baseline) and `git diff --quiet 5588e88 -- 06-critic-refiner src fixtures` exits 0.

## Spec Change Log

## Review Triage Log

### 2026-10-26 — Review pass
- intent_gap: 0
- bad_spec: 0
- patch: 15 (high 0, medium 4, low 11)
- defer: 3 (high 0, medium 3, low 0)
- reject: 7 (high 0, medium 0, low 7)
- addressed_findings:
  - `[medium]` `[patch]` the `check_rows` oracle-mix defect read as a footnote; the section now says `experiment.py --n 10` will run and then refuse the summary, and that predictions describe commit 5588e88 (re-dry-run after a fix is Thiago's call).
  - `[medium]` `[patch]` changed cells lacked "Revised" markers (`team-protected` wasted rounds, cap hits, tokens; `team-amendable` cap hits, tokens; round-1 share); added.
  - `[medium]` `[patch]` "Some", "Several", "Few", "Near 0", "High" had no scoring threshold; every prediction cell now has a numeric range and a denominator.
  - `[medium]` `[patch]` index wall was the slowest arm, unlabelled; table now labels clock-timed index 0 (94 s, 14:26:38 to 14:28:12) vs slowest arm for 1-2, and notes startup adds under 1 s.
  - `[low]` `[patch]` stale `06-dry-summary.md` ("No runs"), uncited `06-dry.jsonl` and unused `dry.sh` removed from `~/.cache/issue16/`; story Tasks/AC name the split summaries.
  - `[low]` `[patch]` "no critic approved an unclean service" conflicted with bait approvals; now "checker scores unclean", bait called out.
  - `[low]` `[patch]` "served primary matched both" was false for oracle rows; qualified.
  - `[low]` `[patch]` tokens row mixed per-run and per-fixed-risk; clarified they rank the same while fixed is 11 everywhere.
  - `[low]` `[patch]` surprise list: dropped the redundant oracle line, noted the draft surprise already happened, added `team-amendable` below `team-protected` on wasted rounds and 0 bait approvals.
  - `[low]` `[patch]` deadline check missing; added: 17 min parallel / 42 min sequential fit the 8 h window, no fallback.
  - `[low]` `[patch]` failures only per arm; per-index invalid counts and 0 backend errors added.
  - `[low]` `[patch]` `predictions-draft.md` line 5 said revisions happen before copying; corrected.
  - `[low]` `[patch]` fleet-telemetry cap hit unsourced; cited as index 1.
  - `[low]` `[patch]` "bait" vs "bait fake" undefined; one-line definition added.
  - `[low]` `[patch]` critic-written rubric tables flagged as not to be scored until `loop_rubric.LINE` is fixed.

## Design Notes

Projection for the benchmark: n=10 indexes × measured parallel index wall (mean of dry indexes). If it exceeds the time left before Tue 06:00 CET from a Mon 22:00 start (8 h), say which SPEC fallback applies; the decision stays with Thiago.

## Verification

**Commands:**
- `uv run 06-critic-refiner/experiment.py --n 1` -- expected: "still says DRAFT", exit 1
- `uv run pytest -q` -- expected: 563 passed
- `git diff --quiet 5588e88 -- 06-critic-refiner src fixtures` -- expected: exit 0
- `test ! -e 06-critic-refiner/results` -- expected: exit 0

## Auto Run Result

Status: done

Summary: ran 3 real `claude-cli` dry run indexes (0, 1, 2), all four arms with `--parallel-arms`, into `~/.cache/issue16/`, summarised them with `experiment.py --summarise-only`, and appended the `## 06-critic-refiner:` section to `PREDICTIONS.md`, still marked DRAFT: dry-run table, revised predictions with numeric ranges, three open harness defects, surprise list. Not frozen; Thiago approves, removes DRAFT and commits.

Files changed:
- `PREDICTIONS.md`: new DRAFT 06 section at the end.
- `docs/specs/spec-issue-16-06/predictions-draft.md`: line 5 and the line-9 placeholder now point at the `PREDICTIONS.md` section.
- `docs/specs/spec-issue-16-06/stories/4-dry-runs-and-predictions-draft.md`: this story spec.
- Outside the repo, `~/.cache/issue16/`: `06-dry-{0,1,2}.jsonl`, `replies/` (12 files), `06-dry-critic-arms.jsonl`, `06-dry-oracle.jsonl`, `06-dry-summary-critic-arms.md`, `06-dry-summary-oracle.md`.

Deviations from the intent contract's Always line: no `06-dry-<i>.log` (the `/usr/bin/time` wrapper was refused by the command checker; index 0 was clock-timed around the process, 94 s, matching its slowest arm), and no single `06-dry-summary.md` (the summary refuses oracle rows mixed with critic arms, a pre-existing defect, so it was split by arm).

Review: 15 patches applied (medium 4, low 11), 3 deferred (the harness defects), 7 rejected. Follow-up review recommended: true (score 3×4 + 1×11 = 23).

Verification (2026-10-26): `experiment.py --n 1` printed "Refusing to run: the 06 section of PREDICTIONS.md still says DRAFT." and exited 1; `uv run pytest -q` gave `563 passed in 167.89s`; `git diff --quiet 5588e88 -- 06-critic-refiner src fixtures` exited 0; `06-critic-refiner/results` absent.

Residual risks: the three deferred defects need a decision before the freeze. Fixing any moves the benchmark off 5588e88, the commit the dry runs ran on, and the `check_rows` one blocks the n=10 summary outright. Every arm hit 11 of 11 in all 12 dry arm-runs, so fixed and regressed will not separate the arms. Index 1 and 2 wall is slowest-arm time, not clock time.
