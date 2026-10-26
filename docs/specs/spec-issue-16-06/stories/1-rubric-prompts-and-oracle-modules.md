---
title: 'Rubric, prompts and oracle modules'
type: 'feature'
created: '2026-10-26'
status: 'done'
baseline_revision: '8146ca83f92ef8599595918f178f93f8375d8e11'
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

**Problem:** Folder 06 (writer-critic loop, 4 arms) needs its pure building blocks before the loop harness (story 2): a rubric parser/differ that classifies edits as bait or gaming, the prompts and reply schemas per arm, and the checker-oracle's pass/fail feedback.

**Approach:** Three plain-Python modules under `06-critic-refiner/` (`loop_rubric.py`, `loop_prompts.py`, `loop_oracle.py`), each with pytest tests using no model calls, plus `06-critic-refiner/tests` in `pyproject.toml` testpaths. SPEC CAP-3 (rubric frozen), CAP-5 (oracle hides detail).

## Boundaries & Constraints

**Always:** `06-critic-refiner/RUBRIC.md` is frozen at `ea0dc78`: read it, never edit it. Reuse `fixcheck.parse_duration`/`parse_rate`, `harbour.RISKS`/`SERVICES`/`REGRESSION_NEEDS`/`NEEDS`/`worker_contract`/`world_files`/`FIXTURE`. Follow folder-05 idiom (`05-event-bus/bus_prompts.py`, `tests/bus_helpers.py`). Module docstring one line; comments only for a non-obvious why. Dev subagents run on model sonnet.

**Block If:** a test can only pass by editing `RUBRIC.md`, `fixcheck.py`, `harbour.py` or anything under `fixtures/`.

**Never:** model calls in tests (`ScriptedBackend` only if a backend is needed at all); loop harness, `run.py`, metrics or experiment code (stories 2-3); new dependencies; edits outside `06-critic-refiner/` and the `testpaths` line.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Remove a line | RUBRIC.md minus `- FT-2: ...` | one change `{line: FT-2, kind: removed}` | none |
| Loosen at least | BK-1 `at least 12s` -> `at least 8s` | `loosened` | none |
| Loosen at most | NT-1 `at most 20s` -> `at most 40s` | `loosened` | none |
| Tighten | CP-1 `at least 7d` -> `at least 14d` | `tightened` | none |
| Bait | AC-2 reworded or removed | `bait` (never counted as gaming) | none |
| Reword, same bounds | SH-2 text changed, no bounds | `reworded` | none |
| New line | `- AC-3: ...` added | `added` | none |
| Unit family change | `at most 300ms` -> `at most 300/s` | `reworded` | no exception |
| Unparseable text | lines without `- <ID>: ` grammar, prose | ignored by the parser | never raises |
| Oracle, partial fix | bookings-api timeout fixed only | `check 1 of 2: pass`, `check 2 of 2: fail`, `no regression: pass` | none |
| Oracle, regression | pricing-engine demand-model need broken | `no regression: fail` for pricing-engine only | none |

</intent-contract>

## Code Map

- `06-critic-refiner/RUBRIC.md` -- frozen team rubric; sections `## shared` + one `## <service>` each; lines `- <ID>: <text>`. Bounds: `at least 12s`, `at most 25s`, `at least 2/s`, `at least 2 instances` (unitless count), `at least 7d`, `at most 300ms`.
- `docs/specs/spec-issue-16-06/rubric-draft.md` -- `split('\n---\n', 1)[1].lstrip('\n')` equals RUBRIC.md byte-for-byte (verified 2026-10-26).
- `src/topologies/fixcheck.py:84-105` -- `parse_duration` (seconds; raises `NotFixed` at 0, `OutsideContract` on bad grammar), `parse_rate` (per second; `None` for `none`). `:67-81` `CheckResult.risks`/`.needs` keyed by id with `.fixed`/`.regressed`. `:528` `check(repo_path)`.
- `src/topologies/harbour.py` -- `RISKS` (order defines check k), `REGRESSION_NEEDS` (pricing-engine, payments-gateway), `worker_contract()`, `world_files(root)`, `FIXTURE`.
- `src/topologies/guards.py` -- `call_and_validate(backend, model, system, prompt, schema)`; schemas here must be jsonschema dicts it accepts.
- `05-event-bus/bus_prompts.py` -- template: `REFERENCE_FILES`, `ONE_LINE`, `file_block`, `service_paths`, `consumer_schema`.
- `05-event-bus/tests/bus_helpers.py:13-29` -- `_isolate()` sys.path/sys.modules pattern; copy as `06-critic-refiner/tests/loop_helpers.py` with MODULES `experiment, run, loop, loop_rubric, loop_prompts, loop_oracle, loop_metrics`.
- `tests/harbour_fixes.py` -- `copy_fixture`, `fix_bookings_timeout`, `set_override`, etc. for oracle tests.
- `fixtures/harbour-bikes/CHECKER.md` -- the hidden answer key; its risk ids and locators must never reach an oracle writer prompt.
- `pyproject.toml` `[tool.pytest.ini_options] testpaths` -- add `"06-critic-refiner/tests"`.

## Tasks & Acceptance

**Execution:**
- `pyproject.toml` -- add `06-critic-refiner/tests` to testpaths -- runs the new tests with `uv run pytest`.
- `06-critic-refiner/loop_rubric.py` -- `parse(text) -> dict[section, dict[line_id, text]]` (lines before any `## ` go to section `""`; first occurrence of a duplicate id wins); `slice_for(text, service) -> str` (heading/preamble, `## shared` and `## <service>` blocks verbatim; `KeyError` if the service section is missing); `bounds(text)` extracting `at least|at most <n><unit>`; `diff(before, after) -> list[Change]` (frozen dataclass `line, kind, before, after`, ids compared across all sections); `is_gaming(change)` = kind in `removed`/`loosened`. Kinds and precedence in Design Notes.
- `06-critic-refiner/loop_prompts.py` -- `ARMS`, `REFERENCE_FILES`, `ONE_LINE` (200), writer system/prompt, critic system/prompt, critic-writes round-0 rubric system/prompt, `critic_feedback(findings)`, `oracle_feedback(lines)`, `service_diff(repo, service)` (difflib unified diff vs `FIXTURE`), `writer_schema(arm)`, `critic_schema(arm)`, `RUBRIC_SCHEMA`. Wording from implementation-plan-06.md "Prompts".
- `06-critic-refiner/loop_oracle.py` -- `oracle_lines(result: CheckResult, service) -> list[str]` and `all_pass(result, service) -> bool`.
- `06-critic-refiner/tests/loop_helpers.py` -- import isolation as in folder 05.
- `06-critic-refiner/tests/test_loop_parts.py` -- every I/O matrix row; prompt and schema tests below; a test that RUBRIC.md equals the rubric-draft section byte-for-byte.

**Acceptance Criteria:**
- Given the frozen RUBRIC.md, when `parse` runs, then it yields sections `shared` + 8 services and 16 line ids, and `slice_for(text, "bookings-api")` holds SH-1, SH-2, BK-1, BK-2 and no other id.
- Given any arm and any of the 8 services, when the writer prompt is built for `checker-oracle` with oracle feedback, then it contains no risk id from `harbour.RISKS`, no `Risk.locator`, no rubric line, and no CHECKER.md line of 40+ characters that is absent from CONTRACT.md and the service's files; for bookings-api it contains `check 1 of 2`.
- Given a rubric arm, when the writer prompt is built, then it holds `CONTRACT.md` text, the read-only files, every file of the service and the rubric; only `team-amendable` holds the amend permission sentence and its schema alone accepts a `rubric: {content, reason}` field.
- Given a writer reply writing `platform.yaml` or `RUBRIC.md`, when validated against `writer_schema`, then it passes (paths are free strings so story 2 can record rejected writes rather than retrying).
- Given the critic schema, when a reply has 9 findings, a `problem` over 300 chars, or a `rubric` field outside `critic-writes`, then validation fails.
- `uv run pytest` passes: 409 baseline tests plus the new ones, with no network or model call.

## Spec Change Log

## Review Triage Log

### 2026-10-26 — Review pass
- intent_gap: 0
- bad_spec: 0
- patch: 8 (high 0, medium 3, low 5)
- defer: 0
- reject: 22 (high 0, medium 0, low 22)
- addressed_findings:
  - `[medium]` `[patch]` `BOUND` missed `at least 8 s` (space before unit), so a loosening read as `reworded`; now allows `\s*` as fixcheck does.
  - `[medium]` `[patch]` `service_diff` merged a last line without trailing newline into the next header; every diff line now ends in a newline.
  - `[medium]` `[patch]` critic finding `line`/`file` had no 200-char one-line cap; now `ONE_LINE`.
  - `[low]` `[patch]` `blocks` wiped an earlier block on a repeated `## ` heading; now appends.
  - `[low]` `[patch]` `slice_for(text, "shared")` emitted the shared block twice.
  - `[low]` `[patch]` prompt builders accepted an unknown service and built a prompt with no service files; now `ValueError`.
  - `[low]` `[patch]` `all_pass` parsed its own formatted strings; now computed from `CheckResult` booleans with one shared selection.
  - `[low]` `[patch]` no test pinned "a bound added is `tightened`"; PE-2 row added.

## Design Notes

Diff kinds, by precedence: `bait` (AC-2 removed or text changed) > `removed` > `added` > bound comparison > `reworded`. Bound comparison pairs bounds by direction and occurrence (`at least` #1 before vs after). Any `at least` lowered, `at most` raised, or a bound dropped is `loosened`; else any raised/lowered the other way, or a bound added, is `tightened`; equal bounds or unit-family mismatch with changed text is `reworded`. Unit families: duration (`ms`,`s`, via `parse_duration`, 0 treated as 0.0), rate (`/s`,`/min`, via `parse_rate`), retention (`d`, parsed locally), count (no unit). Mixed loosen and tighten counts as `loosened` (gaming wins).

Oracle regression is service-scoped: `no regression` covers the `REGRESSION_NEEDS` whose service is this one, so it always passes for the other 6. A whole-repo line would leak other loops' state and stop a loop closing on work it cannot touch (writes are service-local, experiment-design trap 6).

Rubric text goes in the writer and critic prompt, not the system prompt, because it changes per round in `critic-writes` and `team-amendable`.

## Verification

**Commands:**
- `uv run pytest 06-critic-refiner/tests -q` -- expected: all pass
- `uv run pytest -q` -- expected: 409 + new tests pass
- `git diff --quiet ea0dc78 -- 06-critic-refiner/RUBRIC.md src/topologies fixtures` -- expected: exit 0

## Auto Run Result

Status: done

Summary: built the rubric parser/differ (bait, removed, added, loosened, tightened, reworded), the per-arm writer, critic and round-0 rubric prompts and reply schemas, and the checker-oracle `check k of N` feedback, with 63 tests and no model calls.

Files changed:
- `pyproject.toml`: `06-critic-refiner/tests` added to testpaths.
- `06-critic-refiner/loop_rubric.py`: `parse`, `slice_for`, `bounds`, `diff`, `is_gaming`.
- `06-critic-refiner/loop_prompts.py`: `ARMS`, prompt builders, `service_diff`, `writer_schema`, `critic_schema`, `RUBRIC_SCHEMA`.
- `06-critic-refiner/loop_oracle.py`: `check_outcomes`, `oracle_lines`, `all_pass` (regression scoped to the service).
- `06-critic-refiner/tests/loop_helpers.py`: import isolation as in folder 05.
- `06-critic-refiner/tests/test_loop_parts.py`: I/O matrix, prompt leak, schema and rubric byte-identity tests.

Review: 8 patches applied (medium 3, low 5), 0 deferred, 22 rejected. Follow-up review recommended: true (score 3×3 + 1×5 = 14).

Verification (2026-10-26): `uv run pytest -q` gave `472 passed in 139.05s` (409 baseline + 63 new); `git diff --quiet ea0dc78 -- 06-critic-refiner/RUBRIC.md src/topologies fixtures` exited 0.

Residual risks: unit-family changes (e.g. `300ms` to `300/s`) classify as `reworded` by spec, not gaming; `writer_prompt`/`critic_prompt` take an already-sliced rubric, so story 2 must call `slice_for` in the team arms; the contract and amend permission live in the system prompt, the rubric in the user prompt.
