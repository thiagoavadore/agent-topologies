"""Story 8: the Retries table and the critic-rubric table render the retry and final-rubric fields exactly."""

from loop_helpers import make_entry, make_loop, make_record

import experiment

RUBRIC_TWO = "- BK-1: a\n- BK-2: b\n"


def record_with_a_retried_writer_and_a_rejected_revision():
    zero = {"round": 0, "status": "ok", "error": "", "attempts": 1, "first_error": "", "tokens": {"writer": 0, "critic": 5}, "rubric": RUBRIC_TWO}
    entry = make_entry("bookings-api", 1, fixed=2, verdict="revise", rubric=RUBRIC_TWO, critic_status="invalid")
    entry["writer"]["attempts"] = 2
    entry["writer"]["first_error"] = "x"
    entry["critic"].update(attempts=2, first_error="y", error="z", rubric_rejected=True)
    loop = make_loop([zero, entry], "cap", 1, final_rubric=RUBRIC_TWO)
    return make_record("critic-writes", 0, {"bookings-api": loop})


def test_retry_table_renders_calls_retried_invalid_and_errors_per_arm_and_role():
    lines = experiment.retry_table({"critic-writes": [record_with_a_retried_writer_and_a_rejected_revision()]})
    assert lines[0] == "| arm | role | calls | retried (attempts 2) | still invalid after the retry | backend errors |"
    assert lines[2:] == [
        "| critic-writes | writer | 8 | 1 | 0 | 0 |",
        "| critic-writes | critic | 8 | 1 | 1 | 0 |",
        "| critic-writes | round 0 | 1 | 0 | 0 | 0 |",
    ]


def test_critic_rubric_table_renders_final_lines_and_rejected_revisions():
    lines = experiment.critic_rubric_tables([record_with_a_retried_writer_and_a_rejected_revision()])
    assert lines[0] == (
        "| service | final rubric lines, mean (min-max) | critic revisions per loop, mean | rejected revisions per loop, mean "
        "| findings citing a line absent from the rubric judged |"
    )
    assert "| admin-console | 0.0 (0-0) | 0.0 | 0.0 | 0 |" in lines  # a loop with no final rubric has no line count
    assert "| bookings-api | 2.0 (2-2) | 0.0 | 1.0 | 0 |" in lines
