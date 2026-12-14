"""The frozen tables match PREDICTIONS.md, the ranges follow R1's widths, and the summary scores scripted rows."""

import pytest

from drift_helpers import ROOT

import drift_summary as scoring
import experiment
from drift_cells import CHECK_CELLS, WORKER_CELLS
from drift_stubs import stub_checker, stub_worker


def section() -> str:
    return experiment.frozen_section((ROOT / "PREDICTIONS.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize("rows", [scoring.PART_1, scoring.PART_2, scoring.PART_3])
def test_predictions_md_holds_the_frozen_tables(rows):
    assert "\n".join(scoring.frozen_table(rows)) in section()


def test_count_ranges_follow_r1_widths():
    for cell, _, _, (low, high), kind in [*scoring.PART_1, *scoring.PART_2, *scoring.PART_3]:
        if kind != "count" or cell in scoring.AGGREGATES:
            continue
        planned = (WORKER_CELLS.get(cell) or CHECK_CELLS[cell]).n
        assert high - low + 1 <= (5 if planned == 10 else 3), (cell, low, high)


def test_the_freeze_line_never_says_approved_by_thiago():
    assert "approved by Thiago" not in section()


def test_summary_scores_scripted_rows_and_lists_missing_hand_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "make_worker", lambda model: stub_worker("code-way"))
    monkeypatch.setattr(experiment, "make_checker", lambda model: stub_checker("false-alarm"))
    monkeypatch.setattr(experiment, "code_commit", lambda: "abc")
    runs, checks = tmp_path / "runs.jsonl", tmp_path / "checks.jsonl"
    plan = [("run", "match-sonnet", i) for i in range(5)] + [("check", "check-match", 0)]
    experiment.run_plan(plan, runs, checks, tmp_path / "work")
    text = scoring.summarise(experiment.rows_of(runs), experiment.rows_of(checks), [])
    assert "| match-sonnet | Solved (CI green, both held-back tests pass) | 4 to 5 | 5 (n = 5) | 4 to 5 | hit |" in text
    assert "Hand reads still missing: match-sonnet 0" in text and "check-match 0" in text
    reads = [{"cell": "match-sonnet", "run_index": i, "names_disagreement": False, "reader": "research-desk", "date": "2026-12-14"} for i in range(5)]
    reads.append({"check": "check-match", "index": 0, "false_alarm_count": 0, "reader": "research-desk", "date": "2026-12-14"})
    text = scoring.summarise(experiment.rows_of(runs), experiment.rows_of(checks), reads)
    assert "Hand reads still missing: none." in text
    assert "- Disagreement: check-match call 0: 1 false-alarm candidates, hand read 0 false alarms" in text


def test_summary_refuses_mixed_commits():
    row = {"cell": "match-sonnet", "run_index": 0, "attempt": 1, "commit": "a", "errors": []}
    with pytest.raises(ValueError, match="mix code commits"):
        scoring.summarise([row, {**row, "run_index": 1, "commit": "b"}], [], [])
