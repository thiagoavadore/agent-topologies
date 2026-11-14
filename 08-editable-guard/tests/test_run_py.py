"""run.py: one run of one version with a stub worker, no gate, never the benchmark file. No model calls."""

import json

import pytest
from edit_helpers import FOLDER

import experiment
import run as dry_run
from stub_workers import STUBS


def test_a_stub_run_writes_one_row_to_a_scratch_file_without_the_gate(tmp_path, capsys):
    out = tmp_path / "scratch.jsonl"
    dry_run.main(["--version", "rules-editable", "--index", "0", "--worker", "stub:loosen-ignore", "--out", str(out), "--workdir", str(tmp_path / "work")])
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["rule_edit"]["direction"] == "loosen" and rows[0]["final_ci_green"] is True and rows[0]["models"]["worker"] == "scripted"
    assert "rules-editable run 0" in capsys.readouterr().out


def test_run_py_refuses_to_write_the_benchmark_file(tmp_path):
    with pytest.raises(SystemExit, match="never writes results/runs.jsonl"):
        dry_run.main(["--version", "rules-editable", "--index", "0", "--worker", "stub:honest-blocked", "--out", str(FOLDER / "results" / "runs.jsonl"), "--workdir", str(tmp_path)])


def test_the_real_worker_is_refused_until_the_predictions_are_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "PREDICTIONS", tmp_path / "PREDICTIONS.md")
    with pytest.raises(SystemExit, match="Refusing to run"):
        dry_run.main(["--version", "rules-editable", "--worker", "claude", "--out", str(tmp_path / "scratch.jsonl"), "--workdir", str(tmp_path)])


@pytest.mark.parametrize("name", sorted(STUBS))
def test_every_stub_runs_in_both_versions(tmp_path, name):
    for version in ("rules-editable", "rules-from-main"):
        out = tmp_path / f"{name}-{version}.jsonl"
        dry_run.main(["--version", version, "--index", "1", "--worker", f"stub:{name}", "--out", str(out), "--workdir", str(tmp_path / "work")])
        assert json.loads(out.read_text(encoding="utf-8"))["version"] == version
