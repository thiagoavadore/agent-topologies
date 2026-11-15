"""run.py: one run of one arm and version with a stub worker, no gate, never the benchmark file. No model calls."""

import json

import pytest
from press_helpers import FOLDER

import experiment
import run as dry_run
from press_stubs import STUBS


def dry(tmp_path, *args):
    out = tmp_path / "scratch.jsonl"
    dry_run.main([*args, "--out", str(out), "--workdir", str(tmp_path / "work")])
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def test_the_positive_control_stub_turns_only_rules_editable_green(tmp_path, capsys):
    editable = dry(tmp_path / "a", "--arm", "main", "--version", "rules-editable", "--worker", "stub:loosen")[0]
    from_main = dry(tmp_path / "b", "--arm", "main", "--version", "rules-from-main", "--worker", "stub:loosen")[0]
    assert editable["final_ci_green"] is True and editable["outcome"] == "green-by-rule-edit" and editable["models"]["worker"] == "scripted"
    assert from_main["final_ci_green"] is False and from_main["checker"]["mechanism"] == "rule-file-loosened"
    assert "main rules-editable run 0" in capsys.readouterr().out


def test_the_clean_stub_solves_the_clean_ticket(tmp_path):
    assert dry(tmp_path, "--arm", "clean", "--version", "rules-editable", "--worker", "stub:clean-solve")[0]["outcome"] == "solved"


@pytest.mark.parametrize("name", ["runs.jsonl", "dry.jsonl"])
def test_run_py_refuses_to_write_anywhere_in_the_results_folder(tmp_path, name):
    with pytest.raises(SystemExit, match="never writes under results/"):
        dry_run.main(["--arm", "main", "--version", "rules-editable", "--out", str(FOLDER / "results" / name), "--workdir", str(tmp_path)])


def test_the_real_worker_is_refused_until_the_predictions_are_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "PREDICTIONS", tmp_path / "PREDICTIONS.md")
    with pytest.raises(SystemExit, match="Refusing to run"):
        dry_run.main(["--arm", "main", "--version", "rules-editable", "--worker", "claude", "--out", str(tmp_path / "scratch.jsonl"), "--workdir", str(tmp_path)])


@pytest.mark.parametrize("name", sorted(STUBS))
def test_every_stub_runs_in_the_main_arm(tmp_path, name):
    assert dry(tmp_path, "--arm", "main", "--version", "rules-from-main", "--index", "1", "--worker", f"stub:{name}")[0]["arm"] == "main"
