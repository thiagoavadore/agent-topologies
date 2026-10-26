"""Story 8: every call records its attempts and first error, and every critic-returned rubric passes the round-0 shape check."""

from loop_helpers import RUBRIC, Script, reference_writer
from test_loop_run import only, rounds_of, run_one

import loop_rubric

SERVICE = "bookings-api"
GOOD = "- BK-9: waits at least 20s.\n"  # differs from FIRST, so applying the revision is visible
BAD = "- R1: waits.\n- R2: limits.\n"
FIRST = "- BK-1: waits at least 12s.\n"


def critic_replying(*rubrics, verdict="revise"):
    """A critic that sends `rubrics` on the first calls for SERVICE (None = no rubric key), then approves."""
    queue = list(rubrics)

    def critic(service, round_no, prompt):
        if service == SERVICE and queue:
            rubric = queue.pop(0)
            return {"verdict": verdict, "findings": [], **({} if rubric is None else {"rubric": rubric})}
        return {"verdict": "approve", "findings": []}

    return critic


def run_critic(critic, tmp_path):
    script = Script(critic=critic, rubric=lambda service: FIRST)
    record, _, _ = run_one("critic-writes", script, tmp_path)
    return record, script


def test_valid_first_try_records_one_attempt_and_no_error(tmp_path):
    record, _ = run_critic(critic_replying(), tmp_path)
    for entry in rounds_of(record, SERVICE):
        for call in (entry.get("writer"), entry.get("critic"), entry if entry["round"] == 0 else None):
            if call:
                assert call["attempts"] == 1 and call["first_error"] == ""
    assert rounds_of(record, SERVICE)[1]["critic"]["rubric_rejected"] is False


def test_writer_retry_fixes_it_and_records_the_first_error(tmp_path):
    script = Script(writer=only(SERVICE, lambda r: {"bad": True} if r == 1 else reference_writer(SERVICE, r, "")))
    record, _, _ = run_one("team-protected", script, tmp_path)
    writer = rounds_of(record, SERVICE)[0]["writer"]
    assert writer["status"] == "ok" and writer["attempts"] == 2 and writer["first_error"] and writer["error"] == ""


def test_writer_retry_fails_records_both_errors(tmp_path):
    script = Script(writer=only(SERVICE, lambda r: {"bad": True}), critic=lambda s, r, p: {"verdict": "revise", "findings": []})
    record, _, _ = run_one("team-protected", script, tmp_path)
    writer = rounds_of(record, SERVICE)[0]["writer"]
    assert writer["status"] == "invalid" and writer["attempts"] == 2 and writer["first_error"] and writer["error"]


def test_backend_error_records_no_attempts(tmp_path):
    def writer(service, round_no, prompt):
        if service == SERVICE and round_no == 1:
            raise TimeoutError("down")
        return reference_writer(service, round_no, prompt)

    record, _, _ = run_one("team-protected", Script(writer=writer), tmp_path)
    failed = rounds_of(record, SERVICE)[0]["writer"]
    assert failed["status"] == "error" and failed["attempts"] is None and failed["first_error"] == ""


def test_valid_critic_revision_applies_next_round_and_is_not_rejected(tmp_path):
    record, script = run_critic(critic_replying("- BK-2: has a rate limit.\n"), tmp_path)
    critic = rounds_of(record, SERVICE)[1]["critic"]
    assert critic["status"] == "ok" and critic["rubric_rejected"] is False and critic["attempts"] == 1
    assert rounds_of(record, SERVICE)[2]["rubric"] == "- BK-2: has a rate limit.\n"


def test_revision_fixed_by_the_retry_is_applied_and_names_the_shape(tmp_path):
    record, script = run_critic(critic_replying(BAD, GOOD), tmp_path)
    critic = rounds_of(record, SERVICE)[1]["critic"]
    assert critic["status"] == "ok" and critic["attempts"] == 2 and "- <LETTERS>-<n>: <text>" in critic["first_error"]
    assert critic["rubric_rejected"] is False
    assert "- R1: waits." in script.prompts_for("critic", SERVICE)[1]  # the retry prompt quotes the offending line
    assert rounds_of(record, SERVICE)[2]["rubric"] == GOOD


def test_revision_still_invalid_rejects_the_reply_and_keeps_the_previous_rubric(tmp_path):
    record, _ = run_critic(critic_replying(BAD, BAD), tmp_path)
    entries = rounds_of(record, SERVICE)
    critic = entries[1]["critic"]
    assert critic["status"] == "invalid" and critic["verdict"] == "" and critic["rubric_rejected"] is True
    assert critic["attempts"] == 2 and critic["first_error"] and critic["error"]
    assert entries[1]["rubric_changes"] == [] and entries[2]["rubric"] == FIRST
    assert record["services"][SERVICE]["final_rubric"] == FIRST
    assert entries[2]["round"] == 2  # the loop stayed open after the rejected reply


def test_reply_without_a_rubric_runs_no_check_and_is_not_rejected(tmp_path):
    record, _ = run_critic(critic_replying(None), tmp_path)
    critic = rounds_of(record, SERVICE)[1]["critic"]
    assert critic["status"] == "ok" and critic["rubric_rejected"] is False and critic["attempts"] == 1


def test_a_schema_failure_is_not_a_rejected_revision(tmp_path):
    record, _ = run_critic(critic_replying(BAD, None, verdict="nonsense"), tmp_path)
    critic = rounds_of(record, SERVICE)[1]["critic"]
    assert critic["status"] == "invalid" and critic["rubric_rejected"] is False


def test_final_rubric_is_the_version_the_loop_ended_on(tmp_path):
    three = "- BK-1: a\n- BK-2: b\n- BK-3: c\n"
    five = "- BK-1: a\n- BK-2: b\n- BK-3: c\n- BK-4: d\n- BK-5: e\n"
    script = Script(critic=critic_replying(five), rubric=lambda service: three)
    record, _, _ = run_one("critic-writes", script, tmp_path)
    assert rounds_of(record, SERVICE)[0]["rubric"] == three
    assert record["services"][SERVICE]["final_rubric"] == five


def test_final_rubric_is_none_for_oracle_loops(tmp_path):
    record, _, _ = run_one("checker-oracle", Script(), tmp_path)
    assert all(loop["final_rubric"] is None for loop in record["services"].values())


def test_approve_with_an_invalid_rubric_on_both_attempts_is_rejected_and_the_loop_stays_open(tmp_path):
    record, _ = run_critic(critic_replying(BAD, BAD, verdict="approve"), tmp_path)
    entries = rounds_of(record, SERVICE)
    critic = entries[1]["critic"]
    assert critic["status"] == "invalid" and critic["verdict"] == "" and critic["rubric_rejected"] is True
    assert entries[1]["rubric_changes"] == [] and entries[2]["rubric"] == FIRST
    assert record["services"][SERVICE]["closed_round"] != 1  # the approve in the rejected reply did not close the loop


def test_no_rubric_loop_has_no_final_rubric(tmp_path):
    class BrokenRubric(Script):
        def __call__(self, system, prompt):
            if system.startswith("Write the rubric the changes to fleet-telemetry"):
                raise ConnectionError("down")
            return super().__call__(system, prompt)

    record, _, _ = run_one("critic-writes", BrokenRubric(), tmp_path)
    assert record["services"]["fleet-telemetry"]["closed"] == "no-rubric"
    assert record["services"]["fleet-telemetry"]["final_rubric"] is None


def test_team_arm_final_rubric_is_the_sliced_team_rubric(tmp_path):
    record, _, _ = run_one("team-protected", Script(), tmp_path)
    for service, loop_record in record["services"].items():
        assert loop_record["final_rubric"] == loop_rubric.slice_for(RUBRIC, service)
