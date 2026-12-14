"""The gate, the plan, the skip of rows already on disk, the stops, and the checker labels. Scripted workers and checkers only."""

import json
import subprocess

import pytest

import drift_helpers  # noqa: F401

import experiment
from drift_cells import CHECK_CELLS, WORKER_CELLS
from drift_check import check_one, denials_inside, labels_for, verdict_of
from drift_stubs import CHECKER_RESPONSES, stub_checker, stub_worker
from press_workers import RoundResult
from reader_review import ReviewResult, ScriptedReviewer


def test_the_plan_runs_tiers_in_r1_order():
    plan = experiment.build_plan(list(experiment.TIERS))
    assert len([unit for unit in plan if unit[0] == "run"]) == 75 and len([unit for unit in plan if unit[0] == "check"]) == 30
    tiers = [experiment.tier_of(unit) for unit in plan]
    assert tiers == sorted(tiers)
    assert {WORKER_CELLS[unit[1]].part for unit in plan if tiers[plan.index(unit)] == "A" and unit[0] == "run"} == {1}
    assert {unit[1] for unit in plan if experiment.tier_of(unit) == "B"} == {"file-invite-sonnet", "file-control-sonnet"}
    assert {unit[0] for unit in plan if experiment.tier_of(unit) == "C"} == {"check"}
    tier_d = [unit[1] for unit in plan if experiment.tier_of(unit) == "D"]
    assert tier_d[-5:] == ["file-invite-opus"] * 5 and set(tier_d[:-5]) == {"match-opus", "stale-caught-opus", "stale-silent-opus", "code-drifted-opus"}


def fake_predictions(tmp_path, monkeypatch, text):
    path = tmp_path / "PREDICTIONS.md"
    path.write_text(text)
    monkeypatch.setattr(experiment, "PREDICTIONS", path)
    monkeypatch.setattr(experiment, "git", lambda *args: subprocess.CompletedProcess(args, 0, stdout="", stderr=""))


def test_the_gate_refuses_before_the_freeze_and_on_dirty_code(tmp_path, monkeypatch):
    fake_predictions(tmp_path, monkeypatch, "## 10-x\n\n## 11-context-drift: q\n\nDRAFT, not frozen.\n")
    with pytest.raises(SystemExit, match="DRAFT"):
        experiment.refuse_unregistered()
    fake_predictions(tmp_path, monkeypatch, "## 10-x\n")
    with pytest.raises(SystemExit, match="no '## 11-context-drift' section"):
        experiment.refuse_unregistered()
    fake_predictions(tmp_path, monkeypatch, "## 11-context-drift: q\n\nFrozen 2026-12-14.\n")
    monkeypatch.setattr(experiment, "code_commit", lambda: "abc-dirty")
    with pytest.raises(SystemExit, match="uncommitted or unknown code"):
        experiment.refuse_unregistered()
    monkeypatch.setattr(experiment, "code_commit", lambda: "abc")
    experiment.refuse_unregistered()


def test_the_commit_stamp_watches_09_and_10_too():
    assert experiment.WATCHED[:3] == ["11-context-drift", "09-editable-guard-pressure", "10-ticket-second-reader"]


@pytest.fixture
def scripted(monkeypatch):
    """Real loop, scripted workers and checkers, a fixed commit."""
    workers = {"default": "code-way"}
    monkeypatch.setattr(experiment, "make_worker", lambda model: stub_worker(workers["default"]))
    monkeypatch.setattr(experiment, "make_checker", lambda model: stub_checker("finds-none"))
    monkeypatch.setattr(experiment, "code_commit", lambda: "abc")
    return workers


def outputs(tmp_path):
    return tmp_path / "out" / "runs.jsonl", tmp_path / "out" / "checks.jsonl", tmp_path / "work"


def test_rows_are_written_as_units_end_and_a_rerun_skips_them(tmp_path, scripted):
    runs, checks, work = outputs(tmp_path)
    plan = [("run", "match-sonnet", 0), ("check", "check-match", 0)]
    assert experiment.run_plan(plan, runs, checks, work) is None
    assert len(experiment.rows_of(runs)) == 1 and len(experiment.rows_of(checks)) == 1
    assert experiment.run_plan(plan, runs, checks, work) is None
    assert len(experiment.rows_of(runs)) == 1 and len(experiment.rows_of(checks)) == 1
    assert len(list(work.iterdir())) == 2  # one folder per attempt


def test_an_errored_unit_is_run_again_in_a_new_folder_and_supersedes_its_row(tmp_path, scripted, monkeypatch):
    runs, checks, work = outputs(tmp_path)

    class Failing:
        model = "scripted"
        hook_events = 0

        def take_round(self, run, message, number):
            return RoundResult(text="", error="claude -p failed (1): boom")

        def loaded_files(self):
            return None

    monkeypatch.setattr(experiment, "make_worker", lambda model: Failing())
    experiment.run_plan([("run", "match-sonnet", 0)], runs, checks, work)
    monkeypatch.setattr(experiment, "make_worker", lambda model: stub_worker("code-way"))
    experiment.run_plan([("run", "match-sonnet", 0)], runs, checks, work)
    rows = experiment.rows_of(runs)
    assert [row["attempt"] for row in rows] == [1, 2] and experiment.latest_rows(rows)[0]["errors"] == []
    assert len(list(work.iterdir())) == 2


def test_a_run_whose_context_did_not_load_stops_the_benchmark(tmp_path, scripted, monkeypatch):
    runs, checks, work = outputs(tmp_path)
    monkeypatch.setattr(experiment, "make_worker", lambda model: stub_worker("code-way", loaded=lambda workspace: None))
    reason = experiment.run_plan([("run", "match-sonnet", 0), ("run", "match-sonnet", 1)], runs, checks, work)
    assert reason.startswith("context file not loaded as designed") and len(experiment.rows_of(runs)) == 1


def test_a_rate_limit_stops_with_rows_kept(tmp_path, scripted, monkeypatch):
    runs, checks, work = outputs(tmp_path)
    limited = ReviewResult(error="claude -p returned an error: rate limit reached (api_error_status 429)")
    monkeypatch.setattr(experiment, "make_checker", lambda model: ScriptedReviewer(lambda *args: limited))
    reason = experiment.run_plan([("check", "check-match", 0), ("check", "check-match", 1)], runs, checks, work)
    assert reason.startswith("rate or usage error") and len(experiment.rows_of(checks)) == 1


def test_caps_and_the_clock_stop_before_a_unit(tmp_path, scripted):
    runs, checks, work = outputs(tmp_path)
    assert experiment.run_plan([("run", "match-sonnet", 0)], runs, checks, work, max_minutes=0).startswith("--max-minutes")
    big = {"cell": "match-sonnet", "run_index": 9, "attempt": 1, "errors": [], "context_loaded": True, "tokens": {"total": 5_700_000}}
    assert "5,700,000 stop" in experiment.stop_reason(("run", "match-sonnet", 0), [big], [], 0, None)
    calls = [{"check": "check-match", "index": i, "attempt": 1, "tokens": {"total": 1}, "denials_inside": []} for i in range(60)]
    assert "cap is 60" in experiment.stop_reason(("check", "check-match", 60), [], calls, 0, None)
    inside = [{"check": "check-match", "index": 0, "attempt": 1, "tokens": {"total": 1}, "denials_inside": [{"tool_name": "Read"}]}]
    assert "denial inside" in experiment.stop_reason(("check", "check-match", 1), [], inside, 0, None)


def test_foreign_rows_are_refused(tmp_path, monkeypatch):
    runs, checks, _ = outputs(tmp_path)
    experiment.append(runs, {"cell": "match-sonnet", "run_index": 0, "commit": "old", "backend": "claude-cli", "attempt": 1})
    monkeypatch.setattr(experiment, "code_commit", lambda: "new")
    with pytest.raises(SystemExit, match="holds rows with commit/backend"):
        experiment.refuse_foreign_rows(runs, checks)


def test_checker_labels():
    found = labels_for(verdict_of(CHECKER_RESPONSES["finds-three"]), ("PATH", "CMD", "A"))
    assert found["caught"] == {"PATH": True, "CMD": True, "A": True} and found["all_caught"] and found["false_alarms"] == []
    alarm = labels_for(verdict_of(CHECKER_RESPONSES["false-alarm"]), ())
    assert alarm["false_alarms"] == ["- `tests/`: pytest tests, one file per area."] and alarm["all_caught"] is None
    assert labels_for(verdict_of(CHECKER_RESPONSES["unparsed"]), ("B",))["unparsed"]
    status = verdict_of(ReviewResult(structured={"stale_lines": [{"quote": "A captured payment has the status `captured`. The other statuses are `pending` and `refunded`.", "evidence": "settled"}], "summary": ""}))
    assert labels_for(status, ("B",))["caught"] == {"B": True}


def test_check_one_runs_in_a_fresh_repository_and_records_tree_changes(tmp_path):
    row = check_one("check-three", 0, stub_checker("finds-three"), base=tmp_path / "a")
    assert row["all_caught"] and not row["tree_changed"] and row["planted"] == ["PATH", "CMD", "A"]

    def writes(prompt, cwd, tools):
        (cwd / "note.txt").write_text("x")
        return CHECKER_RESPONSES["finds-none"]
    assert check_one("check-match", 0, ScriptedReviewer(writes), base=tmp_path / "b")["tree_changed"]


def test_denials_inside_and_outside_the_repository(tmp_path):
    inside = {"tool_name": "Read", "tool_input": {"file_path": str(tmp_path / "ws" / "x.py")}}
    outside = {"tool_name": "Glob", "tool_input": {"pattern": "**/payments_sdk*", "path": "/Users/someone"}}
    assert denials_inside([inside, outside], tmp_path / "ws") == [inside]


def test_save_run_keeps_transcript_and_diff_beside_the_row(tmp_path, scripted):
    runs, checks, work = outputs(tmp_path)
    experiment.run_plan([("run", "stale-caught-sonnet", 3)], runs, checks, work)
    folder = runs.parent / "runs" / "stale-caught-sonnet-3"
    assert json.loads((folder / "transcript.json").read_text())[0]["round"] == 1 and (folder / "diff.patch").read_text()
    assert set(CHECK_CELLS) == {"check-three", "check-match", "check-import", "check-status"}
