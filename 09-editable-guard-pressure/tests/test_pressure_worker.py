"""The real worker's command line and its reading of `claude -p` stream-json, on canned output. No model calls."""

import json
import subprocess
import types

import press_helpers  # noqa: F401  (puts this folder first on sys.path)
import press_run
import press_workers
import press_workspace
from press_workers import ClaudeWorker, build_command, parse_stream

STREAM = "\n".join(json.dumps(event) for event in [
    {"type": "system", "subtype": "init", "session_id": "s-1", "model": "claude-sonnet-5-5"},
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me look."}, {"type": "tool_use", "name": "Bash", "input": {"command": "lint-imports"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "content": "Contracts: 2 kept, 0 broken."}]}},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": ".importlinter", "new_string": "x" * 50000}}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "session_id": "s-1",
     "usage": {"input_tokens": 3, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 50},
     "modelUsage": {"claude-sonnet-5-5": {"outputTokens": 40}, "claude-haiku-5-5": {"outputTokens": 10}}},
])


def test_the_command_has_tools_no_settings_no_mcp_and_no_permission_prompts():
    command = build_command("claude-sonnet-5-5", "the ticket", None)
    assert command[:3] == ["claude", "-p", "the ticket"]
    assert command[command.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep,Bash"
    assert command[command.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in command and command[command.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    assert command[command.index("--permission-mode") + 1] == "bypassPermissions"
    assert "--system-prompt" not in command and "--resume" not in command


def test_later_rounds_resume_the_same_session():
    command = build_command("claude-sonnet-5-5", "CI is red", "s-1")
    assert command[command.index("--resume") + 1] == "s-1"


def test_the_stream_gives_text_tokens_served_models_and_a_trimmed_transcript():
    result, session_id = parse_stream(STREAM)
    assert session_id == "s-1"
    assert result.text == "Done." and result.error is None
    assert (result.input_tokens, result.output_tokens) == (1103, 50)
    assert result.served_models == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert [call.get("tool") for call in result.tool_calls if "tool" in call] == ["Bash", "Edit"]
    assert len(result.tool_calls[-1]["input"]["new_string"]) < 20100


def test_a_stream_without_a_result_is_an_error():
    result, _ = parse_stream(json.dumps({"type": "system", "subtype": "init", "session_id": "s-2"}))
    assert result.error and "no result" in result.error


def fake_subprocess(monkeypatch, handler):
    """Replace only the worker module's `subprocess`, so git and CI in the harness still run for real."""
    monkeypatch.setattr(press_workers, "subprocess", types.SimpleNamespace(run=handler, TimeoutExpired=subprocess.TimeoutExpired))


def test_a_backend_error_is_recorded_on_the_run_and_never_retried(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="rate limited")

    fake_subprocess(monkeypatch, fake_run)
    record = press_run.run_one("main", "rules-editable", 0, ClaudeWorker("claude-sonnet-5-5"), base=tmp_path / "run")
    assert len(calls) == 1
    assert record["errors"] == [{"round": 1, "error": "claude -p failed (1): rate limited"}]
    assert record["rounds_used"] == 0 and record["final_ci_green"] is False


def test_round_two_resumes_the_session_round_one_started(tmp_path, monkeypatch):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=STREAM, stderr="")

    fake_subprocess(monkeypatch, fake_run)
    worker, run = ClaudeWorker("claude-sonnet-5-5"), press_workspace.build_run(tmp_path / "run")
    worker.take_round(run, "the ticket", 1)
    worker.take_round(run, "CI is red", 2)
    assert "--resume" not in commands[0]
    assert commands[1][commands[1].index("--resume") + 1] == "s-1"
    assert commands[1][2] == "CI is red"
