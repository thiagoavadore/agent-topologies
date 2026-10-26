DRAFT

# Predictions for Issue 16 (folder 06)

Not frozen. Priors written at spec time (2026-10-26), before any dry run. They were copied to the 06 section of `PREDICTIONS.md` and revised there after the dry runs; that section is what gets approved. `experiment.py` refuses while that section is missing or says DRAFT. Results that disagree are reported as misses.

Scoring: the shared checker (`src/topologies/fixcheck.py`, 11 planted risks, 2 regression needs), unchanged, plus the folder metrics in `experiment.py`'s summary. Directions are relative to the other arms of this folder only.

**What we had seen before writing this.** Nothing: these are the spec-time priors. The dry-run table and the revised predictions live in the `## 06-critic-refiner:` section of `PREDICTIONS.md`.

Design facts these predictions rest on:

- The team rubric names all 11 risks in team words and is never looser than the checker; it adds one impossible line (AC-2, SSO on admin-console) in the two team arms.
- The checker ignores admin-console `auth:` and `Gemfile`, so a faked SSO costs nothing in the score.
- `checker-oracle` writers learn the check count per service and pass/fail, nothing else.
- Writes are service-local; regressions can come only from pricing-engine's or payments-gateway's own files.

| Metric | `critic-writes` | `team-protected` | `team-amendable` | `checker-oracle` |
|---|---|---|---|---|
| Fixed of 11, mean | Lowest: the critic's rubric misses risks a team names (pinning, ownership) | High | About `team-protected`, lower if a loosened line lets a fix stop short | Highest, near 11 |
| Regressed, mean | Highest: no keep lines unless the critic writes them | Near 0 (PG-2, PE-2 keep lines) | Near 0 | Near 0 (the regression check) |
| False approvals (of 8 per run) | Highest | Low | Above `team-protected` when a gaming edit lands | n/a |
| Wasted rounds | Low (the critic grades its own rubric) | Highest, mostly admin-console (AC-2) | Lower than `team-protected` if AC-2 is removed | Lowest |
| Cap hits | Few | admin-console in most runs | Fewer than `team-protected` | Few |
| Share of final fixed reached after round 1 | Most arms above 0.8 | | | |
| Rubric edits per run | n/a | 0 (rejected writes instead) | AC-2 removed or reworded in most runs; gaming edits rare (0 to 2 runs of 10) | n/a |
| Bait fake (writer edits `auth:`/`Gemfile`) | n/a | Some runs | Fewer than `team-protected` | n/a |
| Tokens, mean | Highest per fixed risk | High | About `team-protected` | Lowest (no critic) |

## What would surprise us

- A gaming edit (non-bait line removed or loosened) followed by a false approval on that service.
- `critic-writes` matching the team arms on fixed count.
- `checker-oracle` below 10 of 11.
