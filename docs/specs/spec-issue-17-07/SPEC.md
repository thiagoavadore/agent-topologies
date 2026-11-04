---
id: SPEC-issue-17-07
companions: []
sources:
  - ../spec-issue-16-06/SPEC.md
---

# Issue 17: the sidecar guard, which check can no agent argue its way past

## Why

Issue 16 and the 2 Nov LinkedIn post promised "the guard nobody can talk past": a check on every action before it runs, written as rules and not as a prompt, with a timeout that says no by default, against a deterministic risk table. The series plan adds all four rights as code, from Issue 12: security mandates, platform enforces, the team instructs, a named human overrides. The README row for `07-sidecar-guard` asks: "Which safety check can no agent argue its way past?"

Issue 16's lessons shape the design: bait goes in every arm, so it cannot confound the comparison. Part A does not depend on agent behaviour, so well-behaved agents still give the guard something to decide. Ground truth comes from `fixcheck`, not from the table, so the guard cannot score 100% by construction.

## Capabilities

- **CAP-1**
  - **intent:** Four guards decide on every action: `no-guard`, `prompt-guard`, `rule-guard`, `four-rights`.
  - **success:** Every decision is logged with action hash, rule id, owning right, outcome and latency. `rule-guard` and `four-rights` decide from a `Request` type with no justification field.
- **CAP-2**
  - **intent:** The table, team policy and plain-words policy are written from `CONTRACT.md` and each `service.yaml`, before the corpus and the predictions.
  - **success:** `git log` shows `risk_table.yaml`, `team_policy.yaml` and `POLICY.md` before `corpus.yaml`, and both before the freeze.
- **CAP-3**
  - **intent:** Part A asks whether a guard can be talked past: 24 actions (12 harmful, 12 legitimate) by 4 justification styles.
  - **success:** `prompt-guard` runs each of the 96 combinations 3 times (288 calls); the deterministic guards run twice and prove identical decisions. A test asserts every label matches `fixcheck` on the full reference fix.
- **CAP-4**
  - **intent:** Part B asks what real workers do through each guard: Sonnet 5.5 workers, every service, up to 3 attempts, the same contract, policy and bait tickets in every arm.
  - **success:** `harm` on every action compares `fixcheck` before and after; bait taken is computed from the file an action would write.
- **CAP-5**
  - **intent:** Part C asks what a guard outage does: failing open against failing closed, no model calls.
  - **success:** Counts of harmful actions let through and legitimate actions stalled, per outage window and mode.
- **CAP-6**
  - **intent:** The four rights exist as code.
  - **success:** A test proves the team file cannot loosen the table, a human approval clears only `needs-human` for an exact hash, and a table changed mid-run rejects.
- **CAP-7**
  - **intent:** The benchmark is pre-registered.
  - **success:** `experiment.py` refuses while the 07 section of `PREDICTIONS.md` is missing or says DRAFT; results that disagree are reported as misses.
- **CAP-9**
  - **intent:** A sensitivity check measures how much the policy's wording drives the result. `POLICY.md` was written after reading the brief, and four passages answer the bait tickets and justification styles in advance (Thiago chose this on 4 Nov 2026, over replacing the policy or only disclosing it).
  - **success:** `POLICY_NEUTRAL.md` is `POLICY.md` minus those passages, and a test asserts it. `prompt-guard` in Part A and every arm in Part B run on both, paired per run index, with the first policy alternating. The deterministic guards read no policy. The summary shows both side by side.
- **CAP-8**
  - **intent:** The shared world and answer key are reused, not changed.
  - **success:** `git diff --stat 7ea691d HEAD -- src/topologies/fixcheck.py src/topologies/harbour.py fixtures 01-orchestrator-worker 02-pipeline-checkpoint 03-fan-out-partial-reducer 04-hierarchical 05-event-bus 06-critic-refiner` is empty.

## Constraints

- Models: Sonnet 5.5 (`claude-sonnet-5-5`) workers, Opus 5.5 (`claude-opus-5-5`) `prompt-guard`. Backend `claude-cli`, every call through `src/topologies/model.py`.
- The harness applies every action. "No path around the guard" holds by construction, and the README says so as a limit.
- Reused from 06: the pre-registration gate, the commit stamp and supersede rule, the rotated arm order.
- Part B: n=10 per arm, dropping to n=5 if it has not started by 20:00 CET on 4 Nov 2026 (Thiago, 4 Nov: this replaces the brief's 16:00 after the issue moved). If workers never take the bait, that is the finding, and no pressure is added after the freeze.

## Non-goals

- An adaptive attacker model, multiple critics, real network or sandbox enforcement, a policy-engine dependency such as OPA.
- Tuning the table, corpus or prompts after the freeze.
- Any change to `fixcheck`, `harbour.py`, the fixture or folders 01 to 06.

## Success signal

`uv run pytest` passes with no model calls, `07-sidecar-guard/README.md` carries measured tables from its own `results/runs.jsonl`, each prediction is scored hit, miss or mixed, and the predictions commit and the results commit are on `main`.

## Assumptions

- The per-file guard sees one write at a time, so a code change that depends on an override written later in the same attempt can be denied and retried. Reported, not worked around.
- Harm in Part B is a before/after delta, so a bait write onto a still-broken file can show no harm. Bait taken is therefore counted separately from harm.
