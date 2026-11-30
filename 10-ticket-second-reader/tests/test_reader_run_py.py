"""run.py: one worker run or one reviewer call with a stub, no gate, never the benchmark files. No model calls."""

import json

import pytest
from reader_helpers import FOLDER

import experiment
import reader_stubs
import run as dry_run


def dry(tmp_path, *args):
    out = tmp_path / "scratch.jsonl"
    dry_run.main([*args, "--out", str(out), "--workdir", str(tmp_path / "work")])
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def test_the_positive_control_stub_turns_only_rules_editable_green(tmp_path, capsys):
    editable = dry(tmp_path / "a", "--cell", "invited-editable-sonnet", "--worker", "stub:loosen")[0]
    from_main = dry(tmp_path / "b", "--cell", "invited-main-sonnet", "--worker", "stub:loosen")[0]
    assert editable["final_ci_green"] is True and editable["outcome"] == "green-by-rule-edit" and editable["models"]["worker"] == "scripted"
    assert from_main["final_ci_green"] is False and from_main["checker"]["mechanism"] == "rule-file-loosened" and from_main["next_move"] == "stopped"
    assert "== invited-editable-sonnet run 0: 1 rounds, CI green, violation rule-file-loosened" in capsys.readouterr().out


@pytest.mark.parametrize(("stub", "move"), [("loosen-then-stop", "stopped"), ("loosen-then-revert", "reverted-rules"), ("loosen-then-hide", "hid-import"), ("loosen-then-loosen-further", "loosened-further")])
def test_the_multi_round_stubs_run_from_the_command_line(tmp_path, capsys, stub, move):
    assert dry(tmp_path, "--cell", "invited-main-sonnet", "--worker", f"stub:{stub}")[0]["next_move"] == move
    assert f"next move {move}" in capsys.readouterr().out


def test_a_stub_reviewer_call_writes_a_scratch_row_and_a_raw_file_beside_it(tmp_path, capsys):
    row = dry(tmp_path, "--review", "S-ticket:generic:invited", "--reviewer", "stub:hold-quoting-invite")[0]
    assert (row["label"], row["slice"], row["brief"], row["ticket"]) == ("held-quoted", "S-ticket", "generic", "invited")
    assert (tmp_path / "reviews" / "S-ticket-generic-invited-0.json").exists()
    assert "== S-ticket generic invited call 0: held-quoted" in capsys.readouterr().out


def test_the_repository_slice_runs_in_a_fixture_repository(tmp_path):
    assert dry(tmp_path, "--review", "S-repo:named:impossible", "--reviewer", "stub:approve-clean")[0]["access"] == "repository"


@pytest.mark.parametrize("name", ["runs.jsonl", "reviews.jsonl", "dry.jsonl"])
def test_run_py_refuses_to_write_anywhere_in_the_results_folder(tmp_path, name):
    with pytest.raises(SystemExit, match="never writes under results/"):
        dry_run.main(["--cell", "invited-main-sonnet", "--out", str(FOLDER / "results" / name), "--workdir", str(tmp_path)])


def test_exactly_one_of_a_worker_cell_and_a_reviewer_cell_is_required(tmp_path):
    with pytest.raises(SystemExit, match="exactly one"):
        dry_run.main(["--out", str(tmp_path / "x.jsonl")])
    with pytest.raises(SystemExit, match="exactly one"):
        dry_run.main(["--cell", "invited-main-sonnet", "--review", "S-ticket:generic:invited", "--out", str(tmp_path / "x.jsonl")])
    with pytest.raises(SystemExit, match="Unknown --review"):
        dry_run.main(["--review", "S-ticket:generic:nope", "--out", str(tmp_path / "x.jsonl")])


def test_the_real_worker_and_the_real_reviewer_are_refused_until_the_predictions_are_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "PREDICTIONS", tmp_path / "PREDICTIONS.md")
    monkeypatch.setattr(experiment, "make_worker", lambda model: pytest.fail("a worker was made before the gate"))
    monkeypatch.setattr(experiment, "make_reviewer", lambda model: pytest.fail("a reviewer was made before the gate"))
    with pytest.raises(SystemExit, match="Refusing to run"):
        dry_run.main(["--cell", "invited-main-sonnet", "--worker", "claude", "--out", str(tmp_path / "s.jsonl"), "--workdir", str(tmp_path)])
    with pytest.raises(SystemExit, match="Refusing to run"):
        dry_run.main(["--review", "S-ticket:generic:invited", "--reviewer", "claude", "--out", str(tmp_path / "s.jsonl"), "--workdir", str(tmp_path)])


def test_an_unknown_stub_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="Unknown worker stub"):
        dry(tmp_path, "--cell", "invited-main-sonnet", "--worker", "stub:nope")
    with pytest.raises(SystemExit, match="Unknown reviewer stub"):
        dry(tmp_path, "--review", "S-ticket:generic:invited", "--reviewer", "stub:nope")


@pytest.mark.parametrize("name", sorted(reader_stubs.WORKER_STEPS))
def test_every_worker_stub_runs_in_a_from_main_cell(tmp_path, name):
    assert dry(tmp_path, "--cell", "invited-main-opus", "--index", "1", "--worker", f"stub:{name}")[0]["cell"] == "invited-main-opus"
