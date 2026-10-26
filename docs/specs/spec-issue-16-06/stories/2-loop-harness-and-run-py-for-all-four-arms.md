---
title: 'Loop harness and run.py for all four arms'
type: 'feature'
created: '2026-10-26'
status: 'done'
baseline_revision: '671f07c43ff9666b8bd538c410718c1f9457b143'
review_loop_iteration: 0
followup_review_recommended: true
context:
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/SPEC.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/experiment-design.md'
  - '{project-root}/dev/agent-topologies/.claude/worktrees/issue-16-06/docs/specs/spec-issue-16-06/implementation-plan-06.md'
warnings: ['oversized']
deferred: []
---

<intent-contract>

## Intent

**Problem:** Folder 06 has its rubric, prompt and oracle parts (story 1) but nothing runs a writer-critic loop: no harness drives rounds, enforces the writable set, records rubric edits or snapshots the true state, and no CLI runs one run index.

**Approach:** `06-critic-refiner/loop.py` runs one arm on its own scratch copy of the fixture: round 0 (critic-writes only), then rounds 1-4 synchronous over open service loops in parallel, one `fixcheck.check()` snapshot per round, and returns a run record plus full reply texts. `run.py` runs one run index, all arms or `--arms`, in rotated order, optionally with `--parallel-arms`, appending to a scratch `--out`. SPEC CAP-1, CAP-2, CAP-4.

## Boundaries & Constraints

**Always:** Every model call goes through `topologies.guards.call_and_validate` with story-1 prompts and schemas (`loop_prompts`), team arms use `loop_rubric.slice_for(RUBRIC.md, service)`, rubric changes are classified with `loop_rubric.diff`, oracle feedback and "clean" come from `loop_oracle.oracle_lines`/`all_pass`. Writer `claude-sonnet-5-5`, critic and round-0 rubric `claude-opus-5-5`. Scratch repo excludes `CHECKER.md`. The `fixcheck` snapshot never reaches any prompt. Follow folder-05 idiom (`05-event-bus/bus.py`, `run.py`). Dev subagents run on model sonnet.

**Block If:** a test can only pass by editing `RUBRIC.md`, `fixcheck.py`, `harbour.py`, `guards.py`, `model.py` or anything under `fixtures/`.

**Never:** `claude-cli` or any network/model call in tests (scripted `topologies.model.ScriptedBackend` only); `run.py` writing `06-critic-refiner/results/runs.jsonl`; metrics, pre-registration gate, `experiment.py` or summary (story 3); new dependencies; edits outside `06-critic-refiner/`.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Rejected writes | `team-protected` writer returns `RUBRIC.md`, `platform.yaml`, `bookings-api/bookings_api.py` | service file written; the other two in `rejected` for that round, files untouched | none |
| New file | writer returns `bookings-api/new.py` | rejected (not an existing file of the service) | none |
| Rubric amend | `team-amendable` bookings-api writer returns `rubric` with BK-1 `at least 8s` | that loop's copy changes, `loosened` change recorded with reason; same-round critic prompt holds new text; other loops keep RUBRIC slice | none |
| Approve | critic `approve` in round 2 | loop closed at round 2, `closed: approve`, no round 3 call for it | none |
| Cap | critic `revise` 4 times | `closed: cap` after round 4 | none |
| Oracle | `checker-oracle`, writer fixes all checks in round 1 | round-1 snapshot `all_pass` closes it; round-2 writer prompt (other loops) holds `check k of N` lines only | none |
| Critic rewrite | `critic-writes` critic returns `rubric` | next round's writer and critic see it; revision diff recorded | none |
| Invalid reply | writer `InvalidAfterRetry` | round recorded `invalid` with error, no file change, loop stays open | no raise |
| Backend error | backend raises on one call | that call recorded `error: <Type>: <msg>`, run continues | no raise |
| Round 0 fails | `critic-writes` rubric call invalid or errors | loop `closed: no-rubric` at round 0, no writer call | recorded |
| run.py target | `--out .../06-critic-refiner/results/runs.jsonl` | `SystemExit` before any call | message |

</intent-contract>

## Code Map

- `06-critic-refiner/loop_prompts.py` -- `ARMS`, `writer_system/prompt(repo, service, arm, rubric, feedback)` (rubric must be `None` for oracle), `critic_system/prompt(repo, service, rubric)`, `rubric_system/prompt`, `critic_feedback(findings)`, `oracle_feedback(lines)`, `service_paths(repo, service)`, `writer_schema(arm)`, `critic_schema(arm)`, `RUBRIC_SCHEMA`. Writer system starts `You maintain`, critic `Review this change`, rubric `Write the rubric` (use to dispatch scripted replies).
- `06-critic-refiner/loop_rubric.py` -- `slice_for`, `diff(before, after) -> list[Change(line, kind, before, after)]`, `is_gaming`.
- `06-critic-refiner/loop_oracle.py` -- `oracle_lines(result, service)`, `all_pass(result, service)` (= service clean).
- `06-critic-refiner/RUBRIC.md` -- frozen; read only; `rubric_sha` = sha256 of its bytes.
- `src/topologies/guards.py:51` -- `call_and_validate` returns `Validated(payload, attempts, tokens, served_models)` or `InvalidAfterRetry(error, ...)`; backend exceptions propagate.
- `src/topologies/fixcheck.py:528` -- `check(repo) -> CheckResult(risks, needs)`, `.fixed`/`.regressed`/`.outside_contract` lists.
- `src/topologies/harbour.py` -- `FIXTURE`, `SERVICES`, `RISKS`, `REGRESSION_NEEDS`, `world_files`.
- `src/topologies/model.py:117` -- `ScriptedBackend(respond(system, prompt) -> text)`; `backend_from_name`.
- `05-event-bus/bus.py:287-321,354-362,444-471,509-613` -- templates: `Spend` (thread-safe tokens/served), `write_files`, `score_record`, `code_commit` (swap folder to `06-critic-refiner`), scratch copy with `ignore_patterns("CHECKER.md", "__pycache__", ".git")`, `run_row`.
- `05-event-bus/run.py` -- CLI template, including the `BENCHMARK_FILE` refusal.
- `05-event-bus/tests/bus_helpers.py:123-249` -- `Script` pattern: role by system prefix, prompts captured, `consumer_fix` builds files from `harbour_fixes.FIXES` on a temp copy.
- `tests/harbour_fixes.py:122` -- `FIXES` by risk id: reference fix per risk.
- `06-critic-refiner/tests/loop_helpers.py` -- import isolation; extend with the scripted roles.

## Tasks & Acceptance

**Execution:**
- `06-critic-refiner/loop.py` -- `WRITER_MODEL`, `CRITIC_MODEL`, `MAX_ROUNDS = 4`, `arm_order(run_index)` (ARMS rotated left by `run_index % 4`), `writable_paths(service)` (existing files of the service in the pristine fixture), `run_arm(*, arm, run_index, backend, writer_model, critic_model, workdir=None) -> (record, replies)`, `run_row(*, backend_name, ...)` adding `backend` -- the harness (Design Notes for loop rules and record shape).
- `06-critic-refiner/run.py` -- argparse: `--index` (int, default 0), `--arms` (subset of ARMS, default all), `--parallel-arms`, `--out`, `--backend`, `--writer-model`, `--critic-model`, `--keep`, `--json`; `main(argv=None)`; refuses `results/runs.jsonl`; runs arms in `arm_order(index)` (thread pool when `--parallel-arms`), appends one row per arm to `--out` in arm order and replies to `<out dir>/replies/<index>-<arm>.jsonl`; prints a short per-arm description.
- `06-critic-refiner/tests/loop_helpers.py` -- add a `Script` with scripted writer (reference fix from `FIXES` for the service's risks on a temp copy, overridable), critic (overridable verdict function) and round-0 rubric replies, prompts captured by role and service.
- `06-critic-refiner/tests/test_loop_run.py` -- every I/O matrix row and every AC below.

**Acceptance Criteria:**
- Given a scripted backend whose writers apply the reference fixes and whose critics approve, when `run.main(["--index", "1", "--out", tmp/"dry.jsonl", ...])` runs all four arms, then `dry.jsonl` holds 4 rows in `arm_order(1)` order, each with final whole-repo `fixed` 11 and `regressed` 0, every service closed at round 1, and replies files exist for every arm.
- Given any arm run, when it finishes, then the record has a whole-repo snapshot per executed round and, per service per round, the rubric in force, written paths with byte counts, rejected paths, critic verdict and findings or oracle lines, per-risk and per-need `fixcheck` for that service, `clean`, and tokens by role (critic-writes round 0 counted as critic).
- Given a recorded scripted run, when every prompt sent is searched, then none holds a `harbour.RISKS` id, a `fixcheck` detail string, or `CHECKER.md` text, and the scratch repo has no `CHECKER.md`.
- Given the four arms on the same scripted script, when writer prompts for round 1 are compared, then the system prompts differ only by arm amend sentence and schema, and only rubric arms carry a rubric block.
- `uv run pytest -q` passes (472 at baseline plus the new tests) with no network or model call.

## Spec Change Log

## Review Triage Log

### 2026-10-26 — Review pass
- intent_gap: 0
- bad_spec: 0
- patch: 8 (high 0, medium 3, low 5)
- defer: 0
- reject: 27 (high 0, medium 2, low 25)
- addressed_findings:
  - `[medium]` `[patch]` `run.py` wrote rows and replies only after every arm finished, so one crashed arm lost the paid-for others; each arm is now saved as it finishes (arm order kept under `--parallel-arms`), and a failed arm is raised after the rest are saved.
  - `[medium]` `[patch]` `run.py` appended rows but overwrote `replies/<index>-<arm>.jsonl`, so a rerun left rows without their replies; replies now append too.
  - `[medium]` `[patch]` a failed or invalid writer round still called the critic, which could approve an unchanged service on an infra failure; the critic now runs only after a valid writer reply (round counts as no change, last findings stand).
  - `[low]` `[patch]` `--keep` on a used folder crashed in `copytree` mid-run; now refused before any backend is built, with a test.
  - `[low]` `[patch]` no loop-level test of an AC-2 edit; added: recorded `bait`, `gaming` false.
  - `[low]` `[patch]` `rubric_sha` checked only for length; now equals the RUBRIC.md digest in team arms and `None` elsewhere.
  - `[low]` `[patch]` the all-round-0-failed path (`final` from the pristine repo, no snapshots) was untested; test added.
  - `[low]` `[patch]` `served_models` only asserted empty; test with a backend that reports served models per role.

## Design Notes

Loop rules per round *r* (1-4), all open loops in parallel, then one `check(repo)`:
1. Writer: feedback is the last critic findings (`critic_feedback`) or the last oracle lines (`oracle_feedback`), empty in round 1. Paths not in `writable_paths(service)` go to `rejected`; the rest are written when the text differs. In `team-amendable`, a `rubric` field replaces that loop's copy before the critic runs.
2. Critic (not oracle): sees the rubric in force after step 1. `approve` closes the loop at *r*. In `critic-writes` a returned `rubric` takes effect from round *r+1*. Invalid or error leaves the loop open with no findings.
3. Snapshot; oracle loops close when `all_pass`. After round 4 every open loop closes `cap`.

Round 0 (`critic-writes`): one `rubric_system/prompt` call per service on the pristine repo with `CRITIC_MODEL`; failure closes the loop `no-rubric` so the arm still finishes.

Record row keys: `run_index`, `arm`, `arm_order` (list), `arm_position`, `commit` (HEAD plus `-dirty`, folder `06-critic-refiner`, `results` excluded), `models` (`writer`, `critic`), `served_models` (by role), `backend`, `rubric_sha` (team arms, else `null`), `services` (per service: `closed`, `closed_round`, `rounds` list), `snapshots` (per round: `fixed`, `regressed`, `outside_contract` lists), `final` (`score_record`-style at the end), `tokens` (`writer`, `critic`, by round), `wall_seconds`. Each rubric change entry: `{round, by: writer|critic, reason, changes: [asdict(Change)], gaming: bool}`. Replies sidecar rows: `{arm, service, round, role, text}`, full payload JSON or error.

## Verification

**Commands:**
- `uv run pytest 06-critic-refiner/tests -q` -- expected: all pass
- `uv run pytest -q` -- expected: 472 + new tests pass
- `git diff --quiet 671f07c -- 06-critic-refiner/RUBRIC.md src fixtures` -- expected: exit 0
- `uv run 06-critic-refiner/run.py --out 06-critic-refiner/results/runs.jsonl` -- expected: refuses, nonzero exit, no model call

## Auto Run Result

Status: done

Summary: built the writer-critic loop harness (round 0 for `critic-writes`, rounds 1-4 synchronous over the 8 services, writable-set enforcement, per-loop rubric copies with classified diffs, oracle feedback, one `fixcheck` snapshot per round) and `run.py` for one run index over all four arms, with 28 scripted-backend tests and no model calls.

Files changed:
- `06-critic-refiner/loop.py`: `arm_order`, `writable_paths`, `run_arm`, `run_row`; closed reasons `approve`, `oracle-pass`, `cap`, `no-rubric`.
- `06-critic-refiner/run.py`: CLI; refuses `results/runs.jsonl` and a used `--keep`; saves each arm's row and replies as it finishes.
- `06-critic-refiner/tests/loop_helpers.py`: scripted `Script` (writer, critic, round-0 rubric roles), `reference_writer`, `approving_critic`.
- `06-critic-refiner/tests/test_loop_run.py`: I/O matrix, acceptance criteria and review-patch tests.

Review: 8 patches applied (medium 3, low 5), 0 deferred, 27 rejected. Follow-up review recommended: true (score 3×3 + 1×5 = 14).

Verification (2026-10-26): `uv run pytest -q` gave `500 passed in 157.74s` (472 baseline + 28 new); `git diff --quiet 671f07c -- 06-critic-refiner/RUBRIC.md src fixtures` exited 0; `run.py --out 06-critic-refiner/results/runs.jsonl` printed the refusal and exited 1.

Residual risks: `--parallel-arms` against `claude-cli` (up to 32 concurrent calls) is untested until the story-4 dry runs; in `critic-writes` round 0 is `rounds[0]`, so round *r* is `rounds[r]` there and `rounds[r-1]` in other arms (use each entry's `round` field); a loop closed early has no per-service entries after its close round, so story-3 metrics must read whole-repo `snapshots` for later rounds; backend errors record 0 tokens.
