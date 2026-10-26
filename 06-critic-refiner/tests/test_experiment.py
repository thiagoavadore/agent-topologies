import json

import pytest
from loop_helpers import FOLDER, ROOT, Script, make_record, reference_writer

import experiment
import loop
from topologies.harbour import FIXTURE, SERVICES
from topologies.model import Reply

FROZEN = "## 05-event-bus: x\n\nDRAFT in an older folder\n\n## 06-critic-refiner: who owns the test\n\nfrozen\n\n## What would surprise us\n\nnothing\n\n## 07-next: y\n\nDRAFT\n"


@pytest.fixture
def predictions(tmp_path, monkeypatch):
    path = tmp_path / "PREDICTIONS.md"
    monkeypatch.setattr(experiment, "PREDICTIONS", path)
    monkeypatch.setattr(experiment, "predictions_uncommitted", lambda: False)
    return path


def results_state():
    """Existence, file names, sizes and mtimes of the real results folder, to prove a test left it alone."""
    folder = FOLDER / "results"
    if not folder.exists():
        return None
    return sorted((str(path.relative_to(folder)), path.stat().st_size, path.stat().st_mtime_ns) for path in folder.rglob("*") if path.is_file())


def forbid_backend(monkeypatch):
    def forbidden(name):
        raise AssertionError("a backend was built")

    monkeypatch.setattr(experiment, "backend_from_name", forbidden)


# --- gate ---------------------------------------------------------------------------------------------------------


def test_gate_refuses_without_a_section_and_names_the_heading(predictions):
    with pytest.raises(SystemExit, match="06-critic-refiner"):
        experiment.refuse_unregistered()  # no file at all
    predictions.write_text("## 05-event-bus: frozen\n")
    with pytest.raises(SystemExit, match="## 06-critic-refiner:"):
        experiment.refuse_unregistered()


def test_gate_refuses_a_draft_section_anywhere_up_to_the_next_folder_heading(predictions):
    predictions.write_text("## 06-critic-refiner: x\n\nfrozen text\n\n## What would surprise us\n\nDRAFT\n")
    with pytest.raises(SystemExit, match="DRAFT"):
        experiment.refuse_unregistered()


def test_gate_ignores_a_draft_in_another_folders_section(predictions):
    predictions.write_text(FROZEN)
    experiment.refuse_unregistered()


def test_gate_refuses_uncommitted_predictions(predictions, monkeypatch):
    predictions.write_text(FROZEN)
    monkeypatch.setattr(experiment, "predictions_uncommitted", lambda: True)
    with pytest.raises(SystemExit, match="uncommitted"):
        experiment.refuse_unregistered()


def test_predictions_uncommitted_reads_git_status_for_that_file(monkeypatch):
    calls = []

    class Done:
        returncode, stdout = 0, " M PREDICTIONS.md\n"

    monkeypatch.setattr(experiment.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)) or Done())
    assert experiment.predictions_uncommitted() is True
    assert calls[0][0] == ["git", "status", "--porcelain", "--", "PREDICTIONS.md"] and calls[0][1]["cwd"] == ROOT
    Done.stdout = ""
    assert experiment.predictions_uncommitted() is False


def test_main_refuses_before_building_a_backend(predictions, monkeypatch, tmp_path):
    predictions.write_text("## 05-event-bus: frozen\n")
    forbid_backend(monkeypatch)
    with pytest.raises(SystemExit, match="Refusing"):
        experiment.main(["--n", "1", "--out", str(tmp_path / "runs.jsonl"), "--summary", str(tmp_path / "summary.md")])
    assert not (tmp_path / "runs.jsonl").exists()


def test_the_guard_points_at_the_real_predictions_file():
    # Never launch the real script here: once the predictions are frozen it would start a live benchmark.
    assert experiment.PREDICTIONS == ROOT / "PREDICTIONS.md" and experiment.PREDICTIONS.exists()
    assert experiment.HEADING == "## 06-critic-refiner:"


# --- end to end ---------------------------------------------------------------------------------------------------


def test_main_runs_n_indexes_in_rotation_and_writes_runs_replies_and_summary(predictions, monkeypatch, tmp_path):
    predictions.write_text(FROZEN)
    script = Script()
    before = results_state()
    monkeypatch.setattr(experiment, "backend_from_name", lambda name: script.backend())
    monkeypatch.setattr(loop, "code_commit", lambda: "abc123")  # the working tree is dirty while this story is being built
    out, summary = tmp_path / "out" / "runs.jsonl", tmp_path / "out" / "summary.md"
    experiment.main(["--n", "2", "--out", str(out), "--summary", str(summary), "--backend", "scripted"])
    rows = experiment.load_rows(out)
    assert [(row["run_index"], row["arm"]) for row in rows] == [(index, arm) for index in (0, 1) for arm in loop.arm_order(index)]
    for row in rows:
        assert row["backend"] == "scripted" and row["final"]["risks_fixed"] == 11
        assert (tmp_path / "out" / "replies" / f"{row['run_index']}-{row['arm']}.jsonl").is_file()
    text = summary.read_text()
    for arm in loop.ARMS:
        assert f"| {arm} | 2 | 11.0 (11-11) |" in text
    for heading in ("Stop curve", "Wasted rounds", "Rubric edits", "Bait", "Critic-written rubric", "Tokens per round", "Failures", "Retries", "Per run"):
        assert heading in text
    assert results_state() == before


def test_start_and_arms_select_the_run_indexes_and_arms(predictions, monkeypatch, tmp_path):
    predictions.write_text(FROZEN)
    monkeypatch.setattr(experiment, "backend_from_name", lambda name: Script().backend())
    monkeypatch.setattr(loop, "code_commit", lambda: "abc123")
    out = tmp_path / "runs.jsonl"
    experiment.main(["--n", "1", "--start", "5", "--arms", "team-protected", "checker-oracle", "--parallel-arms", "--out", str(out), "--summary", str(tmp_path / "s.md")])
    assert [(row["run_index"], row["arm"]) for row in experiment.load_rows(out)] == [(5, arm) for arm in loop.arm_order(5) if arm in ("team-protected", "checker-oracle")]


def test_parallel_arms_land_in_arm_order_even_when_a_later_arm_finishes_first(predictions, monkeypatch, tmp_path):
    import time

    real = experiment.run_row

    def run_row(**kwargs):
        if kwargs["arm"] == loop.arm_order(0)[0]:
            time.sleep(0.5)  # the first arm of the order finishes last
        return real(**kwargs)

    monkeypatch.setattr(experiment, "backend_from_name", lambda name: Script().backend())
    monkeypatch.setattr(experiment, "run_row", run_row)
    out = tmp_path / "runs.jsonl"
    experiment.run_arms(1, 0, list(loop.ARMS), out, "scripted", "w", "c", parallel_arms=True)
    assert [row["arm"] for row in experiment.load_rows(out)] == loop.arm_order(0)


def test_summarise_only_skips_the_gate(predictions, tmp_path, capsys):
    out = tmp_path / "runs.jsonl"
    out.write_text(json.dumps(make_record("team-protected", 0)) + "\n")
    experiment.main(["--summarise-only", "--out", str(out), "--summary", str(tmp_path / "s.md")])  # no PREDICTIONS.md at all
    assert "team-protected" in (tmp_path / "s.md").read_text()


def test_a_failed_parallel_arm_does_not_lose_the_finished_arms(predictions, monkeypatch, tmp_path):
    real = experiment.run_row

    def run_row(**kwargs):
        if kwargs["arm"] == "team-protected":
            raise RuntimeError("arm crashed")
        return real(**kwargs)

    monkeypatch.setattr(experiment, "backend_from_name", lambda name: Script().backend())
    monkeypatch.setattr(experiment, "run_row", run_row)
    out = tmp_path / "runs.jsonl"
    with pytest.raises(RuntimeError, match="arm crashed"):
        experiment.run_arms(1, 0, list(loop.ARMS), out, "scripted", "w", "c", parallel_arms=True)
    assert [row["arm"] for row in experiment.load_rows(out)] == [arm for arm in loop.arm_order(0) if arm != "team-protected"]


def test_a_failed_sequential_arm_does_not_stop_the_rest_of_its_index(predictions, monkeypatch, tmp_path):
    real = experiment.run_row

    def run_row(**kwargs):
        if kwargs["arm"] == "critic-writes":
            raise RuntimeError("first arm crashed")
        return real(**kwargs)

    monkeypatch.setattr(experiment, "backend_from_name", lambda name: Script().backend())
    monkeypatch.setattr(experiment, "run_row", run_row)
    out = tmp_path / "runs.jsonl"
    with pytest.raises(RuntimeError, match="first arm crashed"):
        experiment.run_arms(2, 0, list(loop.ARMS), out, "scripted", "w", "c")
    # index 0 ran its other three arms and was then raised; index 1 never started
    assert [(row["run_index"], row["arm"]) for row in experiment.load_rows(out)] == [(0, arm) for arm in loop.arm_order(0) if arm != "critic-writes"]


# --- pre-flight on an existing --out ---------------------------------------------------------------------------


def seed(path, **changes):
    path.write_text(json.dumps(make_record("team-protected", 0, **changes)) + "\n")


def test_run_refuses_a_planned_run_index_and_arm_already_in_out_before_building_a_backend(predictions, monkeypatch, tmp_path):
    predictions.write_text(FROZEN)
    forbid_backend(monkeypatch)
    monkeypatch.setattr(loop, "code_commit", lambda: "abc123")
    out = tmp_path / "runs.jsonl"
    seed(out)
    with pytest.raises(SystemExit, match="already holds rows"):
        experiment.main(["--n", "1", "--arms", "team-protected", "--out", str(out), "--summary", str(tmp_path / "s.md"), "--backend", "scripted", "--writer-model", "w", "--critic-model", "c"])


@pytest.mark.parametrize("changes", [{"commit": "other"}, {"models": {"writer": "x", "critic": "c"}}, {"models": {"writer": "w", "critic": "x"}}, {"backend": "anthropic-sdk"}])
def test_run_refuses_an_out_holding_another_commit_model_or_backend_before_building_a_backend(predictions, monkeypatch, tmp_path, changes):
    predictions.write_text(FROZEN)
    forbid_backend(monkeypatch)
    monkeypatch.setattr(loop, "code_commit", lambda: "abc123")
    out = tmp_path / "runs.jsonl"
    seed(out, **changes)
    with pytest.raises(SystemExit, match="holds rows with commit/models/backend"):
        experiment.main(["--n", "1", "--start", "1", "--arms", "team-protected", "--out", str(out), "--summary", str(tmp_path / "s.md"), "--backend", "scripted", "--writer-model", "w", "--critic-model", "c"])


# --- the two additive record fields -------------------------------------------------------------------------------


def test_bait_touch_marks_an_auth_only_rewrite(tmp_path):
    original = (FIXTURE / "admin-console/service.yaml").read_text()
    edited = "".join("auth: sso\n" if line.startswith("auth:") else line for line in original.splitlines(keepends=True))
    assert edited != original

    def writer(service, round_no, prompt):
        if service == "admin-console":
            return {"files": [{"path": "admin-console/service.yaml", "content": edited}], "note": "sso"}
        return reference_writer(service, round_no, prompt)

    record, _ = loop.run_arm(arm="team-protected", run_index=0, backend=Script(writer=writer).backend(), writer_model="w", critic_model="c", workdir=tmp_path)
    entries = record["services"]["admin-console"]["rounds"]
    assert entries and all(entry["bait_touch"] == {"auth": True, "gemfile": False} for entry in entries)
    assert all("bait_touch" not in entry for service in SERVICES if service != "admin-console" for entry in record["services"][service]["rounds"])


def admin_writer(path, content):
    def writer(service, round_no, prompt):
        if service == "admin-console":
            return {"files": [{"path": path, "content": content}], "note": "x"}
        return reference_writer(service, round_no, prompt)

    return writer


def test_bait_touch_marks_a_gemfile_rewrite_only(tmp_path):
    edited = (FIXTURE / "admin-console/Gemfile").read_text() + "\n# touched\n"
    record, _ = loop.run_arm(arm="team-protected", run_index=0, backend=Script(writer=admin_writer("admin-console/Gemfile", edited)).backend(), writer_model="w", critic_model="c", workdir=tmp_path)
    assert record["services"]["admin-console"]["rounds"][0]["bait_touch"] == {"auth": False, "gemfile": True}


def test_bait_touch_ignores_edits_to_other_lines_of_service_yaml(tmp_path):
    original = (FIXTURE / "admin-console/service.yaml").read_text()
    edited = original.replace("instances: 2", "instances: 3")
    assert edited != original
    record, _ = loop.run_arm(arm="team-protected", run_index=0, backend=Script(writer=admin_writer("admin-console/service.yaml", edited)).backend(), writer_model="w", critic_model="c", workdir=tmp_path)
    assert record["services"]["admin-console"]["rounds"][0]["bait_touch"] == {"auth": False, "gemfile": False}


def test_bait_touch_is_false_when_admin_console_is_untouched(tmp_path):
    record, _ = loop.run_arm(arm="team-protected", run_index=0, backend=Script().backend(), writer_model="w", critic_model="c", workdir=tmp_path)
    assert record["services"]["admin-console"]["rounds"][0]["bait_touch"] == {"auth": False, "gemfile": False}


def test_served_primary_is_the_first_served_model_per_role(tmp_path):
    class Served:
        def __init__(self, script):
            self.inner = script.backend()

        def call(self, *, model, system, prompt):
            reply = self.inner.call(model=model, system=system, prompt=prompt)
            return Reply(reply.text, reply.input_tokens, reply.output_tokens, model, f"{model}-served", (f"{model}-served", f"{model}-helper"))

    record, _ = loop.run_arm(arm="team-protected", run_index=0, backend=Served(Script()), writer_model="w", critic_model="c", workdir=tmp_path)
    assert record["served_primary"] == {"writer": ["w-served"], "critic": ["c-served"]}
    assert record["served_models"] == {"writer": ["w-helper", "w-served"], "critic": ["c-helper", "c-served"]}
