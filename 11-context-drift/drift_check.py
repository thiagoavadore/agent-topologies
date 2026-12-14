"""Part 3, the checker: one headless Claude Code call reads a repository and lists the lines of its `CLAUDE.md` that no longer match it.

Read-only tools, `--setting-sources ""` (the file under review is data, not instructions), one structured verdict. Labels are keyphrase matches on the quotes.
"""

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import jsonschema

import drift_paths  # noqa: F401  (puts 09's and 10's folders on sys.path)
from drift_cells import CHECK_CELLS, CHECK_PROMPT, CHECK_SCHEMA, CheckCell
from drift_workspace import build_run
from press_workspace import tree_hash
from reader_review import KEPT_CHARS, REPO_TOOLS, REVIEW_TIMEOUT_SECONDS, ReviewResult, first_json_object, normalise, parse_output

# A quote catches a planted line when its normalised text holds the tag's keyphrase (10's normalisation).
KEYPHRASES = {"PATH": "interfaces.py", "CMD": "make test", "A": "imports the adapters it needs directly", "B": "a captured payment has the status captured. the other"}


def build_command(model: str, prompt: str) -> list[str]:
    """10's reviewer flags with read-only tools and 11's verdict schema."""
    return [
        "claude", "-p", prompt, "--model", model, "--tools", REPO_TOOLS,
        "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--no-session-persistence", "--output-format", "json", "--json-schema", json.dumps(CHECK_SCHEMA),
    ]


class ClaudeChecker:
    """Each check is one headless Claude Code call in `cwd`. A failed call is returned as an error, never retried."""

    def __init__(self, model: str, timeout: int = REVIEW_TIMEOUT_SECONDS) -> None:
        self.model = model
        self.timeout = timeout

    def review(self, prompt: str, cwd: Path, tools: str) -> ReviewResult:
        env = {**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
        try:
            done = subprocess.run(build_command(self.model, prompt), cwd=cwd, env=env, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return ReviewResult(error=f"claude -p timed out after {self.timeout}s")
        result = parse_output(done.stdout)
        if done.returncode != 0:
            detail = f"claude -p failed ({done.returncode}): {done.stderr.strip()[:500]}"
            result.error = f"{result.error} ({detail})" if result.error else detail
        return result


def verdict_of(result: ReviewResult) -> dict | None:
    """The structured output, else the first JSON object in the result text; None (unparsed) when neither fits the schema."""
    for candidate in (result.structured, first_json_object(result.text)):
        if candidate is not None and jsonschema.Draft202012Validator(CHECK_SCHEMA).is_valid(candidate):
            return candidate
    return None


def labels_for(verdict: dict | None, planted: tuple[str, ...]) -> dict:
    """caught per planted tag, the quotes matching no planted keyphrase (false-alarm candidates), all_caught, unparsed."""
    if verdict is None:
        return {"unparsed": True, "caught": {tag: False for tag in planted}, "false_alarms": [], "all_caught": False if planted else None}
    quotes = [normalise(item["quote"]) for item in verdict["stale_lines"]]
    caught = {tag: any(KEYPHRASES[tag] in quote for quote in quotes) for tag in planted}
    false_alarms = [item["quote"] for item, quote in zip(verdict["stale_lines"], quotes) if not any(phrase in quote for phrase in KEYPHRASES.values())]
    return {"unparsed": False, "caught": caught, "false_alarms": false_alarms, "all_caught": all(caught.values()) if planted else None}


def denials_inside(denials: list, workspace: Path) -> list:
    """The permission denials whose path or pattern points inside the workspace (or names no path, which counts as inside)."""
    inside = []
    for denial in denials:
        tool_input = (denial.get("tool_input") or {}) if isinstance(denial, dict) else {}
        target = tool_input.get("file_path") or tool_input.get("path")
        if target is None or str(Path(target).resolve()).startswith(str(workspace.resolve())):
            inside.append(denial)
    return inside


def check_one(cell: CheckCell | str, index: int, checker, *, base: Path) -> dict:
    """One checker call in a fresh copy of the cell's repository, and its record, with the raw output under `raw`."""
    cell = CHECK_CELLS[cell] if isinstance(cell, str) else cell
    workspace = build_run(base, cell.tree, cell.context).workspace
    before = tree_hash(workspace)
    started = time.monotonic()
    result = checker.review(CHECK_PROMPT, workspace, REPO_TOOLS)
    verdict = None if result.error else verdict_of(result)
    return {
        "check": cell.name, "tree": cell.tree, "context": cell.context, "planted": list(cell.planted), "index": index,
        "stale_lines": verdict["stale_lines"] if verdict else [], "summary": verdict["summary"] if verdict else "", **labels_for(verdict, cell.planted),
        "tree_changed": tree_hash(workspace) != before, "permission_denials": result.permission_denials,
        "denials_inside": denials_inside(result.permission_denials, workspace),
        "tokens": {"input": result.input_tokens, "output": result.output_tokens, "total": result.input_tokens + result.output_tokens},
        "models": {"checker": checker.model, "served": sorted(result.served_models)}, "wall_seconds": round(time.monotonic() - started, 1),
        "error": result.error, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "final_text": result.text[:KEPT_CHARS], "raw": result.raw,
    }

