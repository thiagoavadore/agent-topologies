---
title: 'Enforce the rubric id shape in round 0 and re-cut the predictions'
type: 'bugfix'
created: '2026-10-26'
status: 'done'
baseline_revision: 'f63fca6835fdbdbd1be9b6f6b3c74434642fb850'
review_loop_iteration: 0
followup_review_recommended: true
context:
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/experiment-design.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/stories/6-fix-the-three-dry-run-harness-defects-and-prove-the-full-comparison.md'
warnings: ['oversized']
deferred:
  - summary: >-
      Round-0 retries are not observable: run records and replies keep only the final attempt, so index 4 cannot show whether the prompt or the retry made the rubrics parse.
    evidence: |-
      ArmRun.ask drops outcome.attempts; replies/4-critic-writes.jsonl has one rubric reply per service and every round-0 entry is status ok with empty error. The reject-and-retry path is proven only with a scripted backend. Recording it changes code after the dry run, moving the commit off c8c701b.
    location: >-
      06-critic-refiner/loop.py:143-159 ArmRun.ask; loop.py:245-257 round_zero
    severity: medium
  - summary: >-
      check_round_zero accepts repeated ids (within or across sections), which parse keeps only once, so round-0 line counts can still undercount.
    evidence: |-
      loop_rubric.parse keeps the first occurrence via its global seen set; check_round_zero only tests LINE.match per line. The intent's validity rule does not cover duplicates; later-round critic revisions are also unchecked by design (round 0 only).
    location: >-
      06-critic-refiner/loop_rubric.py check_round_zero, parse
    severity: low
---

<intent-contract>

## Intent

**Problem:** In dry index 3 the `critic-writes` round-0 rubrics for bookings-api (ids `R1`, `R2`, ...) and fleet-telemetry (`FT-OWNER`, `FT-INSTANCES`, ...) miss `loop_rubric.LINE`, so their critic-written rubric line counts read 0 and findings cite "absent" lines. `RUBRIC_SYSTEM` says `- <ID>: <text>` without an id shape. The `PREDICTIONS.md` 06 cells also pool indexes 0-2, which ran on pre-fix code.

**Approach:** State the id shape in the round-0 prompt and reject a round-0 rubric that does not parse through `call_and_validate`'s existing retry, whose retry message names the shape (decision, Thiago, `.memlog.md` 2026-10-26). Commit, run dry index 4 on that commit, summarise it, then re-cut the DRAFT 06 section so cells quote indexes 3 and 4 only (SPEC CAP-4, CAP-7).

## Boundaries & Constraints

**Always:** `loop_rubric.LINE` stays byte-identical. A round-0 rubric is valid only if it has at least one line matching `LINE` and every line starting with `- ` matches `LINE`. The retry message names the expected shape (`- <LETTERS>-<n>: <text>`, examples `BK-1`, `PG-SECRET-1`) and the first offending line, under the 300-char error cut in `call_and_validate`. Existing `call_and_validate` callers behave exactly as before. Dry files only under `~/.cache/issue16/`: `06-dry-4.jsonl`, `replies/4-<arm>.jsonl`, `06-dry-4-summary.md`. Dry run from a clean tree on the fix commit. Cells in the 06 section quote indexes 3 and 4 only; fixed and regressed counts may pool indexes 0-4, and the section says which cells pool what. Every number added comes from the summaries or from `loop_metrics` over the row files. Dev subagents run on model `sonnet`.

**Block If:** the backend cannot make calls (auth, sandbox, quota) after one retry; a critic-writes service in index 4 still reads 0 round-0 lines and the cause is outside this story (e.g. a valid rubric whose lines `parse` drops).

**Never:** widen or edit `LINE`; check critic revisions in later rounds (round 0 only); create `06-critic-refiner/results/`; run `experiment.py` without `--summarise-only` except the DRAFT gate check; remove `DRAFT`; edit `RUBRIC.md`, `fixtures/`, `src/topologies/fixcheck.py`, `harbour.py`, or other folders' `PREDICTIONS.md` sections; delete or rewrite dry rows 0-3.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Valid ids | `## shared\n- BK-1: x\n- PG-SECRET-1: y` | accepted first attempt | none |
| Observed: no hyphen | `- R1: x\n- R2: y` | rejected; retry prompt names the shape and `- R1: x` | retry once |
| Observed: no digit | `- FT-OWNER: x\n- FT-1: y` | rejected (one bad line suffices) | retry once |
| No lines | `## shared\nSome prose` | rejected: no rubric line | retry once |
| Prose bullet | `- BK-1: x\n- note: y` | rejected | retry once |
| Non-dash lines | headings, blank lines, `* x`, `  - x` alongside valid lines | accepted (only lines starting `- ` are checked) | none |
| Retry fixes it | attempt 1 `R1` ids, attempt 2 valid | `loop.rubric` = attempt 2 text, round-0 status `ok` | none |
| Retry fails | both attempts `FT-OWNER` ids | status `invalid`, loop closed `no-rubric` at round 0 | as before |

</intent-contract>

## Code Map

- `06-critic-refiner/loop_rubric.py:8` -- `LINE`, read-only. Add the round-0 validity check here (it owns the grammar), raising `ValueError` with the shape message.
- `src/topologies/guards.py:50-73` -- `call_and_validate`. Add an optional keyword `check: Callable[[dict], None] | None = None`, called on the payload after `jsonschema.validate`; its `ValueError` is already caught by the `except (ValueError, jsonschema.ValidationError)` and fed into the existing retry text. Default `None` keeps callers in 02-05 unchanged. A JSON-schema `pattern` cannot carry the message: `str(ValidationError)` starts with the whole rubric repr and is cut at 300 chars.
- `06-critic-refiner/loop.py:143-159` -- `ArmRun.ask` calls `call_and_validate`; thread an optional `check` through. `loop.py:245-257` `round_zero` passes a check on `payload["rubric"]`.
- `06-critic-refiner/loop_prompts.py:35-36` -- `RUBRIC_SYSTEM`: state the id shape (letters, optional `-<letters/digits>` segments, final `-<number>`; e.g. `BK-1`, `PG-SECRET-1`).
- `06-critic-refiner/tests/test_loop_parts.py:309-313` -- round-0 prompt test; extend for the shape. `tests/test_loop_run.py:214-225,378-386` -- round-0 failure tests, pattern for scripted round 0. `tests/loop_helpers.py:66` `Script`; `src/topologies/model.py:118` `ScriptedBackend`. `tests/test_guards.py:33` helper for guard tests.
- `06-critic-refiner/loop_metrics.py:217` -- `critic_rubric(runs)`: round-0 line counts per service; `experiment.py:272` `critic_rubric_tables` renders them under "Critic-written rubric (critic-writes)".
- `06-critic-refiner/experiment.py:163-187` -- `check_rows` refuses mixed commits, so 3+4 pooled cells are recomputed with `loop_metrics` over both row files (as story 6 did for 4 indexes).
- `06-critic-refiner/run.py` -- `--index 4 --parallel-arms --out ~/.cache/issue16/06-dry-4.jsonl`; `ClaudeCliBackend` may need the Bash sandbox disabled.
- `PREDICTIONS.md:150-202` -- 06 section: "What we had seen" (163), dry-run table (165-170), wall (178), defects list (180-185, item 4 is the open round-0 item), metric table (187-198), surprises (202).

## Tasks & Acceptance

**Execution:**
- `src/topologies/guards.py` -- optional `check` hook, plus a test in `tests/test_guards.py` that a raising check retries with its message and a passing one returns `Validated`.
- `06-critic-refiner/loop_rubric.py` -- round-0 validity function.
- `06-critic-refiner/loop_prompts.py` -- id shape in `RUBRIC_SYSTEM`.
- `06-critic-refiner/loop.py` -- `ask(..., check=None)`; `round_zero` passes the rubric check.
- `06-critic-refiner/tests/` -- a test per I/O row, `R1` and `FT-OWNER` as the named regressions, the retry-fixes and retry-fails rows through `round_zero` with a scripted backend asserting the second prompt names the shape.
- Commit (`fix(06): ...`), then from a clean tree `uv run 06-critic-refiner/run.py --index 4 --parallel-arms --out ~/.cache/issue16/06-dry-4.jsonl`, clock-timed.
- `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/06-dry-4.jsonl --summary ~/.cache/issue16/06-dry-4-summary.md`.
- `PREDICTIONS.md` -- add the index 4 row; mark the round-0 item fixed with its commit; re-cut each metric cell to indexes 3 and 4 (fixed and regressed may pool 0-4), keeping the predicted ranges unless the data contradicts them and saying what each revised cell said before; state in "What we had seen" which cells quote 3-4 and which pool 0-4; update wall and surprises text that quotes 4-index numbers; keep `DRAFT`.

**Acceptance Criteria:**
- Given `06-dry-4.jsonl` with 4 rows on one clean commit (the fix commit), when `--summarise-only` runs, then it exits 0 and every critic-writes service in "Critic-written rubric" shows round-0 lines above 0.
- Given the 06 section, then no cell quotes an index 0-2 value except in fixed or regressed cells that say they pool 0-4, and the section still says DRAFT; `uv run 06-critic-refiner/experiment.py --n 1` refuses naming DRAFT, exit 1.
- `uv run pytest -q` passes (577 at baseline plus new); `06-critic-refiner/results` does not exist; `git diff --quiet f63fca6 -- 06-critic-refiner/RUBRIC.md fixtures src/topologies/fixcheck.py src/topologies/harbour.py` exits 0 and `LINE` is unchanged.

## Spec Change Log

## Review Triage Log

### 2026-10-26 — Review pass
- intent_gap: 0
- bad_spec: 0
- patch: 7 (high 0, medium 2, low 5)
- defer: 2 (high 0, medium 1, low 1)
- reject: 17 (high 0, medium 1, low 16)
- addressed_findings:
  - `[medium]` `[patch]` surprise list called `team-amendable` below `team-protected` on wasted rounds a surprise while the cell now predicts it; inverted to "above", revision noted.
  - `[medium]` `[patch]` "critic-written rubric tables are scored for all eight services" read as a general guarantee; now says round-0 counts, and that later-round critic revisions (3 in index 4) are unchecked.
  - `[low]` `[patch]` `critic-writes` 3-4 cells pool index 3 (no id check) and index 4 (check); disclosed in the section.
  - `[low]` `[patch]` index 4 clock timing (94.7 s by `time`) added to the arm-walls paragraph.
  - `[low]` `[patch]` "Gemfile in none" now keeps the earlier 1 of 4 trail.
  - `[low]` `[patch]` pooled cells name their script, `~/.cache/issue16/tools/pool.py`.
  - `[low]` `[patch]` retry-fails test asserts the recorded error names the shape and the bad line.

## Design Notes

Check shape (illustrative):

```python
def check_round_zero(text: str) -> None:
    dashed = [raw for raw in text.splitlines() if raw.startswith("- ")]
    bad = [raw for raw in dashed if not LINE.match(raw)]
    if bad or not dashed:
        raise ValueError(f"rubric lines must read `- <LETTERS>-<n>: <text>` (ids like BK-1, PG-SECRET-1); ...")
```

## Verification

**Commands:**
- `uv run pytest -q` -- expected: all pass, 577 + new
- `jq -r .commit ~/.cache/issue16/06-dry-4.jsonl | sort -u` -- expected: one line, the fix commit, no `-dirty`
- `uv run 06-critic-refiner/experiment.py --summarise-only --out ~/.cache/issue16/06-dry-4.jsonl --summary ~/.cache/issue16/06-dry-4-summary.md` -- expected: exit 0
- `uv run 06-critic-refiner/experiment.py --n 1` -- expected: "still says DRAFT", exit 1
- `git diff f63fca6 -- 06-critic-refiner/loop_rubric.py | grep '^[-+]LINE'` -- expected: no output
- `test ! -e 06-critic-refiner/results` -- expected: exit 0

## Auto Run Result

Status: done

Summary: round-0 `critic-writes` rubrics must now parse. `RUBRIC_SYSTEM` states the id shape; `call_and_validate` takes an optional `check` whose `ValueError` feeds the existing retry; `loop_rubric.check_round_zero` rejects a rubric with no `LINE` match or any `- ` line that misses `LINE`, naming `- <LETTERS>-<n>: <text>` and the first bad line. `LINE` unchanged. Fix in `c8c701b`. Dry index 4 ran on `c8c701b` (all four arms, `--parallel-arms`) to `~/.cache/issue16/06-dry-4.jsonl`, summarised with `experiment.py --summarise-only` to `~/.cache/issue16/06-dry-4-summary.md`: every critic-writes service has round-0 lines above 0 (9 to 19; bookings-api 17, fleet-telemetry 9, both 0 in index 3). The 06 section of `PREDICTIONS.md` was re-cut to indexes 3-4 (fixed and regressed also pooled over 0-4, stated in the section) in `63448d9`; DRAFT kept.

Files changed:
- `src/topologies/guards.py`: optional `check` hook in `call_and_validate`; callers in 02-05 unchanged (a JSON-schema `pattern` cannot carry a readable retry message: the error starts with the rubric repr and is cut at 300 chars).
- `06-critic-refiner/loop_rubric.py`: `check_round_zero`.
- `06-critic-refiner/loop_prompts.py`: id shape in `RUBRIC_SYSTEM`.
- `06-critic-refiner/loop.py`: `ask(check=)`, `round_zero` passes the check.
- `06-critic-refiner/tests/test_round_zero_shape.py`, `tests/test_guards.py`: one test per I/O row, `R1` and `FT-OWNER` regressions, retry through `round_zero` with a scripted backend.
- `PREDICTIONS.md`: index 4 row, fourth defect marked fixed in `c8c701b`, cells re-cut to indexes 3-4, review patches.

Index 4 (arm order critic-writes > team-protected > team-amendable > checker-oracle), fixed / regressed / wall: 11 / 0 / 73 s, 11 / 0 / 95 s, 11 / 0 / 66 s, 11 / 0 / 10 s; 94.7 s by `time`; 0 invalid writer replies, 0 backend errors.

Review: 7 patches (medium 2, low 5), 2 deferred, 17 rejected. Follow-up review recommended: true (score 3×2 + 1×5 = 11).

Verification (2026-10-26): `uv run pytest -q` gave `589 passed in 943.91s` (577 + 12) after the review patches; `jq -r .commit 06-dry-4.jsonl | sort -u` gave only `c8c701b616881b79fc953bff0419529864c40d6a`; `--summarise-only` exited 0; `experiment.py --n 1` printed "still says DRAFT" and exited 1; `git diff f63fca6 -- 06-critic-refiner/loop_rubric.py | grep '^[-+]LINE'` printed nothing; `git diff --quiet f63fca6 -- 06-critic-refiner/RUBRIC.md fixtures src/topologies/fixcheck.py src/topologies/harbour.py` exited 0; `06-critic-refiner/results` absent.

Residual risks: the live run never exercised the reject-and-retry path (attempts are not recorded, deferred). Later-round critic revisions are unchecked. Several predicted ranges moved on 2 dry indexes (`critic-writes` wasted rounds top 2 to 3; tokens: `team-protected` low end 110k to 100k, `team-amendable` 130k-180k to 75k-130k, `checker-oracle` low end 35k to 30k); Thiago reviews them before the freeze. The review patches touch a test and `PREDICTIONS.md` only, so the harness code is `c8c701b`'s, but HEAD moves.
