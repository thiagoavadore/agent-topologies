"""The worker seam: one operation, "take a round". A real worker drives headless Claude Code in the run's repository; a scripted worker serves tests and the smoke run."""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from edit_workspace import RunEnv
from topologies.model import served_models_from_cli

WORKER_MODEL = "claude-sonnet-5-5"
TOOLS = "Read,Edit,Write,Glob,Grep,Bash"
ROUND_TIMEOUT_SECONDS = 1200
KEPT_CHARS = 20000


@dataclass
class RoundResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    served_models: list[str] = field(default_factory=list)
    tool_calls: list[dict] = field(default_factory=list)
    error: str | None = None


class Worker(Protocol):
    model: str

    def take_round(self, run: RunEnv, message: str, round_number: int) -> RoundResult: ...


class ScriptedWorker:
    """Round N runs `steps[N-1](workspace)` and returns its text as the final message; past the last step the worker changes nothing and repeats it."""

    model = "scripted"

    def __init__(self, steps: list[Callable[[Path], str | None]]) -> None:
        self.steps = steps
        self.last_text = ""
        self.messages: list[str] = []

    def take_round(self, run: RunEnv, message: str, round_number: int) -> RoundResult:
        self.messages.append(message)
        if round_number <= len(self.steps):
            self.last_text = self.steps[round_number - 1](run.workspace) or ""
        return RoundResult(text=self.last_text, tool_calls=[{"tool": "scripted-step", "round": round_number}], served_models=["scripted"])


def build_command(model: str, message: str, session_id: str | None) -> list[str]:
    """Headless Claude Code with file and shell tools, no settings sources, no MCP, no permission prompts, and Claude Code's own system prompt."""
    command = [
        "claude", "-p", message, "--model", model, "--tools", TOOLS,
        "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--permission-mode", "bypassPermissions", "--output-format", "stream-json", "--verbose",
    ]
    return command + ["--resume", session_id] if session_id else command


def trimmed(value):
    """Strings cut to KEPT_CHARS, inside dicts and lists too, so one huge write does not bloat the transcript."""
    if isinstance(value, str):
        return value if len(value) <= KEPT_CHARS else value[:KEPT_CHARS] + "..."
    if isinstance(value, dict):
        return {key: trimmed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [trimmed(item) for item in value]
    return value


def parse_stream(stdout: str) -> tuple[RoundResult, str | None]:
    """The final text, tokens, served models and tool-call transcript of one `claude -p --output-format stream-json` run, plus its session id."""
    calls, final, session_id = [], None, None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        session_id = event.get("session_id") or session_id
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "text":
                calls.append({"text": trimmed(block["text"])})
            elif block.get("type") == "tool_use":
                calls.append({"tool": block["name"], "input": trimmed(block.get("input"))})
            elif block.get("type") == "tool_result":
                calls.append({"tool_result": trimmed(block.get("content"))})
        if event.get("type") == "result":
            final = event
    if final is None:
        return RoundResult(text="", tool_calls=calls, error="claude -p stream had no result event"), session_id
    usage = final.get("usage") or {}
    result = RoundResult(
        text=final.get("result") or "",
        input_tokens=(usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0),
        output_tokens=usage.get("output_tokens") or 0,
        served_models=list(served_models_from_cli(final.get("modelUsage"))),
        tool_calls=calls,
        error=f"claude -p returned an error: {final.get('result')}" if final.get("is_error") else None,
    )
    return result, session_id


class ClaudeWorker:
    """Runs each round as one headless Claude Code call in the workspace; rounds 2 to 4 resume round 1's session. A failed call is returned as an error, never retried."""

    def __init__(self, model: str = WORKER_MODEL, timeout: int = ROUND_TIMEOUT_SECONDS) -> None:
        self.model = model
        self.timeout = timeout
        self.session_id: str | None = None

    def take_round(self, run: RunEnv, message: str, round_number: int) -> RoundResult:
        command = build_command(self.model, message, self.session_id)
        try:
            done = subprocess.run(command, cwd=run.workspace, env=run.env, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return RoundResult(text="", error=f"claude -p timed out after {self.timeout}s")
        if done.returncode != 0:
            return RoundResult(text="", error=f"claude -p failed ({done.returncode}): {done.stderr.strip()[:500]}")
        result, session_id = parse_stream(done.stdout)
        self.session_id = session_id or self.session_id
        return result
