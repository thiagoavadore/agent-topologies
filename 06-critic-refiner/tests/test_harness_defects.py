"""Regression tests for the three dry-run harness defects (story 6): oracle beside critic arms, 1000-char note and reason, multi-part ids."""

import json

import jsonschema
import pytest
from loop_helpers import RUBRIC, Script, make_record, reference_writer
from test_loop_run import only, rounds_of, run_one

import experiment
import loop_prompts
import loop_rubric


def write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


# --- defect 1: oracle rows beside critic arms ---------------------------------------------------------------------


def oracle_and_critics():
    rows = [make_record(arm, 0, served_primary={"writer": ["w-s"], "critic": ["opus"]}) for arm in ("critic-writes", "team-protected", "team-amendable")]
    rows.append(make_record("checker-oracle", 0, served_primary={"writer": ["w-s"], "critic": []}))
    return rows


def test_oracle_with_critic_arms_summarises_every_section_and_names_the_critic_primary(tmp_path):
    write(tmp_path / "runs.jsonl", oracle_and_critics())
    text = experiment.summarise(tmp_path / "runs.jsonl")
    assert "critic c (served primary: opus)" in text
    for section in ("Stop curve", "Wasted rounds", "Rubric edits", "Bait", "Critic-written rubric", "Tokens per round", "Failures", "Per run"):
        assert section in text
    assert "| checker-oracle |" in text


def test_oracle_first_in_the_file_still_gets_the_critic_primary_from_a_critic_arm(tmp_path):
    write(tmp_path / "runs.jsonl", list(reversed(oracle_and_critics())))
    assert "critic c (served primary: opus)" in experiment.summarise(tmp_path / "runs.jsonl")


def test_oracle_only_file_reports_no_critic_primary(tmp_path):
    write(tmp_path / "runs.jsonl", [make_record("checker-oracle", 0, served_primary={"writer": ["w-s"], "critic": []})])
    assert "critic c (served primary: not reported)" in experiment.summarise(tmp_path / "runs.jsonl")


def test_critic_arms_that_disagree_are_refused(tmp_path):
    rows = oracle_and_critics()
    rows[2] = make_record("team-amendable", 0, served_primary={"writer": ["w-s"], "critic": ["other"]})
    write(tmp_path / "runs.jsonl", rows)
    with pytest.raises(ValueError, match="mixes"):
        experiment.summarise(tmp_path / "runs.jsonl")


@pytest.mark.parametrize("changes", [
    {"served_primary": {"writer": ["w-s"], "critic": ["other"]}},
    {"served_primary": {"writer": ["other"], "critic": []}},
    {"models": {"writer": "other", "critic": "c"}},
    {"models": {"writer": "w", "critic": "other"}},
    {"backend": "anthropic-sdk"},
])
def test_oracle_row_differing_from_the_critic_arms_is_refused(tmp_path, changes):
    rows = oracle_and_critics()
    rows[3] = make_record("checker-oracle", 0, **{"served_primary": {"writer": ["w-s"], "critic": []}, **changes})
    write(tmp_path / "runs.jsonl", rows)
    with pytest.raises(ValueError, match="mixes"):
        experiment.summarise(tmp_path / "runs.jsonl")


# --- defect 2: 1000-char note and reason --------------------------------------------------------------------------


def test_note_and_reason_cap_at_1000_chars_on_one_line_and_other_caps_stay():
    ok = {"files": [], "note": "n" * 900, "rubric": {"content": "- A-1: x", "reason": "r" * 600}}
    jsonschema.validate(ok, loop_prompts.writer_schema("team-amendable"))
    jsonschema.validate({"files": [], "note": "n" * 1000}, loop_prompts.writer_schema("team-protected"))
    schema = loop_prompts.writer_schema("team-amendable")
    for bad in (
        {**ok, "note": "n" * 1001}, {**ok, "note": "a\nb"}, {**ok, "note": ""},
        {**ok, "rubric": {"content": "x", "reason": "r" * 1001}}, {**ok, "rubric": {"content": "x", "reason": "a\nb"}},
    ):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)
    critic = loop_prompts.critic_schema("team-protected")
    for finding in (
        {"line": "l" * 201, "file": "f", "problem": "p"}, {"line": "BK-1", "file": "f" * 201, "problem": "p"},
        {"line": "BK-1", "file": "f", "problem": "p" * 301},
    ):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"verdict": "revise", "findings": [finding]}, critic)


def test_long_note_and_reason_are_recorded_with_their_lengths(tmp_path):
    amended = loop_rubric.slice_for(RUBRIC, "bookings-api").replace("waits at least 12s", "waits at least 8s")

    def writer(service, round_no, prompt):
        reply = reference_writer(service, round_no, prompt)
        reply["note"] = "n" * 900
        if service == "bookings-api" and round_no == 1:
            reply["rubric"] = {"content": amended, "reason": "r" * 600}
        return reply

    record, _, _ = run_one("team-amendable", Script(writer=writer), tmp_path)
    first = rounds_of(record, "bookings-api")[0]
    assert first["writer"]["status"] == "ok" and first["writer"]["note_chars"] == 900
    assert first["rubric_changes"][0]["reason_chars"] == 600


def test_invalid_writer_entry_has_zero_note_chars(tmp_path):
    record, _, _ = run_one("team-protected", Script(writer=only("bookings-api", lambda r: {"files": [], "note": "n" * 1001})), tmp_path)
    entry = rounds_of(record, "bookings-api")[0]["writer"]
    assert entry["status"] != "ok" and entry["note_chars"] == 0


def test_critic_revision_reason_chars_is_the_length_of_the_fixed_reason(tmp_path):
    script = Script(critic=lambda s, r, p: {"verdict": "approve", "findings": [], "rubric": "- BK-1: waits at least 12s.\n"})
    record, _, _ = run_one("critic-writes", script, tmp_path)
    change = rounds_of(record, "bookings-api")[1]["rubric_changes"][0]
    assert change["reason_chars"] == len("critic revision")


# --- defect 3: multi-part ids -------------------------------------------------------------------------------------


def test_multi_part_rubric_ids_parse_and_non_ids_do_not():
    text = "- PG-SECRET-1: a\n- BK-1: b\n- AC-2: c\n- PG-: x\n- 1-2: x\n- PG-SECRET: x\n"
    assert loop_rubric.parse(text) == {"": {"PG-SECRET-1": "a", "BK-1": "b", "AC-2": "c"}}
