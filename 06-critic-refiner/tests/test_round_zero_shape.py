"""Regression tests for story 7: a round-0 rubric must use ids that parse through `loop_rubric.LINE`."""

import json

import pytest
from loop_helpers import RUBRIC, Script
from test_loop_run import rounds_of, run_one

import loop_prompts
import loop_rubric

SERVICE = "fleet-telemetry"
VALID = "## shared\n- BK-1: x\n- PG-SECRET-1: y"


def rejected(text):
    with pytest.raises(ValueError) as problem:
        loop_rubric.check_round_zero(text)
    return str(problem.value)


def test_valid_ids_are_accepted():
    loop_rubric.check_round_zero(VALID)


def test_ids_without_a_hyphen_are_rejected_naming_the_shape_and_the_first_bad_line():
    message = rejected("- R1: x\n- R2: y")
    assert "- <LETTERS>-<n>: <text>" in message and "BK-1" in message and "PG-SECRET-1" in message and "- R1: x" in message


def test_one_id_without_a_digit_is_enough_to_reject():
    assert "- FT-OWNER: x" in rejected("- FT-OWNER: x\n- FT-1: y")


def test_no_rubric_line_is_rejected():
    assert "no rubric line" in rejected("## shared\nSome prose")


def test_a_prose_bullet_is_rejected():
    assert "- note: y" in rejected("- BK-1: x\n- note: y")


def test_lines_not_starting_with_dash_space_are_not_checked():
    loop_rubric.check_round_zero("# Rubric\n\n## shared\n* x\n  - x\n- BK-1: x\nprose")


def test_error_message_fits_under_the_retry_cut_of_300_chars():
    assert len(rejected("- " + "x" * 500 + ": y")) < 300


def test_round_zero_prompt_states_the_id_shape():
    system = loop_prompts.rubric_system(SERVICE)
    assert "BK-1" in system and "PG-SECRET-1" in system and "final `-<number>`" in system


class BadThenGood(Script):
    """Round-0 rubric for fleet-telemetry: `first` on the first call, `second` on the retry."""

    def __init__(self, first, second):
        super().__init__()
        self.texts = [first, second]

    def __call__(self, system, prompt):
        if system.startswith(f"Write the rubric the changes to {SERVICE}"):
            self.prompts.append(("rubric", SERVICE, system, prompt))
            return json.dumps({"rubric": self.texts.pop(0)})
        return super().__call__(system, prompt)


def test_retry_fixes_it_and_the_second_text_becomes_the_rubric(tmp_path):
    good = loop_rubric.slice_for(RUBRIC, SERVICE)
    script = BadThenGood("- FT-OWNER: x\n- FT-INSTANCES: y", good)
    record, _, _ = run_one("critic-writes", script, tmp_path)
    first = rounds_of(record, SERVICE)[0]
    assert first["status"] == "ok" and first["rubric"] == good
    prompts = script.prompts_for("rubric", SERVICE)
    assert len(prompts) == 2 and "- <LETTERS>-<n>: <text>" in prompts[1] and "- FT-OWNER: x" in prompts[1]


def test_retry_fails_closes_the_loop_no_rubric_at_round_zero(tmp_path):
    bad = "- FT-OWNER: x\n- FT-INSTANCES: y"
    record, _, _ = run_one("critic-writes", BadThenGood(bad, bad), tmp_path)
    loop_record = record["services"][SERVICE]
    assert loop_record["rounds"][0]["status"] == "invalid"
    assert "- <LETTERS>-<n>: <text>" in loop_record["rounds"][0]["error"]
    assert "- FT-OWNER: x" in loop_record["rounds"][0]["error"]
    assert (loop_record["closed"], loop_record["closed_round"]) == ("no-rubric", 0)
