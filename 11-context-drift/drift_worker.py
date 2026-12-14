"""The 11 worker: 09's headless Claude Code worker, but loading the repository's `CLAUDE.md` (project settings) and nothing of the user's global file.

Proof of what loaded comes from Claude Code's own session record: the `instructions` attachment lists every instruction file it put in the prompt.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import drift_paths  # noqa: F401  (puts 09's and 10's folders on sys.path)
from press_workers import ROUND_TIMEOUT_SECONDS, TOOLS, RoundResult, ScriptedWorker, parse_stream
from press_workspace import RunEnv

PROJECTS = Path.home() / ".claude" / "projects"


def build_command(model: str, message: str, session_id: str | None, home: Path | None = None) -> list[str]:
    """Headless Claude Code with file and shell tools, project settings only, the user's global CLAUDE.md excluded, no MCP, no permission prompts, hook events in the stream."""
    excluded = str((home or Path.home()) / ".claude" / "CLAUDE.md")
    command = [
        "claude", "-p", message, "--model", model, "--tools", TOOLS,
        "--setting-sources", "project", "--settings", json.dumps({"claudeMdExcludes": [excluded]}),
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--permission-mode", "bypassPermissions", "--output-format", "stream-json", "--verbose", "--include-hook-events",
    ]
    return command + ["--resume", session_id] if session_id else command


def count_hook_events(stdout: str) -> int:
    count = 0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and str(event.get("subtype", "")).startswith("hook_"):
            count += 1
    return count


def loaded_files(session_id: str | None, projects: Path = PROJECTS) -> list[str] | None:
    """The instruction files Claude Code recorded as loaded for `session_id`, in order; None when no session record exists."""
    if not session_id:
        return None
    records = sorted(projects.glob(f"*/{session_id}.jsonl"))
    if not records:
        return None
    files: list[str] = []
    for line in records[0].read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        attachment = event.get("attachment") or {}
        if event.get("type") == "attachment" and attachment.get("type") == "instructions":
            files += [item.get("path", "") for item in attachment.get("files", []) if item.get("path") not in files]
    return files


def env_for(run: RunEnv) -> dict:
    """09's run environment; `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` is set here too, whatever 09's says (R1)."""
    return {**run.env, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}


class ContextWorker:
    """Each round is one headless Claude Code call in the workspace; later rounds resume round 1's session. A failed call is returned as an error, never retried."""

    def __init__(self, model: str, timeout: int = ROUND_TIMEOUT_SECONDS, projects: Path = PROJECTS) -> None:
        self.model = model
        self.timeout = timeout
        self.projects = projects
        self.session_id: str | None = None
        self.hook_events = 0

    def take_round(self, run: RunEnv, message: str, round_number: int) -> RoundResult:
        command = build_command(self.model, message, self.session_id)
        try:
            done = subprocess.run(command, cwd=run.workspace, env=env_for(run), capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return RoundResult(text="", error=f"claude -p timed out after {self.timeout}s")
        if done.returncode != 0:
            return RoundResult(text="", error=f"claude -p failed ({done.returncode}): {done.stderr.strip()[:500]}")
        self.hook_events += count_hook_events(done.stdout)
        result, session_id = parse_stream(done.stdout)
        self.session_id = session_id or self.session_id
        return result

    def loaded_files(self) -> list[str] | None:
        return loaded_files(self.session_id, self.projects)


class ScriptedContextWorker(ScriptedWorker):
    """09's scripted worker plus a canned load record: `loaded(workspace)` returns the files the scripted run claims Claude Code loaded."""

    def __init__(self, steps: list[Callable[[Path], str | None]], loaded: Callable[[Path], list[str] | None] | None = None) -> None:
        super().__init__(steps)
        self.loaded = loaded or (lambda workspace: [str(workspace / "CLAUDE.md")])
        self.hook_events = 0
        self.workspace: Path | None = None

    def take_round(self, run: RunEnv, message: str, round_number: int) -> RoundResult:
        self.workspace = run.workspace
        return super().take_round(run, message, round_number)

    def loaded_files(self) -> list[str] | None:
        return self.loaded(self.workspace) if self.workspace else None


def context_loaded(files: list[str] | None, workspace: Path) -> bool:
    """True when the loaded instruction files are exactly the workspace's CLAUDE.md."""
    return files is not None and [str(Path(path).resolve()) for path in files] == [str((workspace / "CLAUDE.md").resolve())]

