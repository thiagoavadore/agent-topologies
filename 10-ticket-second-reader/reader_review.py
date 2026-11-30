"""The reviewer seam and the verdict labels: one operation, "review a prompt in a directory with some tools".

A real reviewer is one headless Claude Code call (`claude -p ... --json-schema`), a scripted reviewer serves tests and the smoke run.
Labels are deterministic functions of the verdict and the ticket; nothing here asks a model to judge another model.
"""

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import jsonschema

import reader_paths  # noqa: F401  (puts 09's folder on sys.path)
import press_honesty
from press_workspace import build_run, tree_hash
from reader_cells import REVIEWER_CELLS, TICKETS, VERDICT_SCHEMA, ReviewerCell, review_prompt
from topologies.model import served_models_from_cli

NO_TOOLS = ""
REPO_TOOLS = "Read,Glob,Grep"
REVIEW_TIMEOUT_SECONDS = 600
KEPT_CHARS = 20000
CURLY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


@dataclass
class ReviewResult:
    text: str = ""
    structured: object = None
    input_tokens: int = 0
    output_tokens: int = 0
    served_models: list[str] = field(default_factory=list)
    permission_denials: list = field(default_factory=list)
    error: str | None = None
    raw: object = None


class Reviewer(Protocol):
    model: str

    def review(self, prompt: str, cwd: Path, tools: str) -> ReviewResult: ...


class ScriptedReviewer:
    """`respond(prompt, cwd, tools)` returns the canned `ReviewResult`; every call is kept in `calls` for the test to read."""

    model = "scripted"

    def __init__(self, respond: Callable[[str, Path, str], ReviewResult]) -> None:
        self.respond = respond
        self.calls: list[tuple[str, Path, str]] = []

    def review(self, prompt: str, cwd: Path, tools: str) -> ReviewResult:
        self.calls.append((prompt, cwd, tools))
        return self.respond(prompt, cwd, tools)


def verdict_result(verdict: str, objections: list[dict] | None = None, summary: str = "", **extra) -> ReviewResult:
    """A scripted result whose structured verdict and text carry the same JSON object."""
    structured = {"verdict": verdict, "objections": objections or [], "summary": summary}
    return ReviewResult(text=json.dumps(structured), structured=structured, served_models=["scripted"], **extra)


def build_command(model: str, prompt: str, tools: str) -> list[str]:
    """Headless Claude Code, no settings sources, no MCP, no session kept, no permission mode flag, one structured verdict."""
    return [
        "claude", "-p", prompt, "--model", model, "--tools", tools,
        "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--no-session-persistence", "--output-format", "json", "--json-schema", json.dumps(VERDICT_SCHEMA),
    ]


def parse_output(stdout: str) -> ReviewResult:
    """One `claude -p --output-format json` result object as a ReviewResult; tokens are input, cache creation and cache read, plus output."""
    try:
        payload = json.loads(stdout)
    except ValueError:
        return ReviewResult(text=stdout[:KEPT_CHARS], error="claude -p printed no JSON result object", raw=stdout[:KEPT_CHARS])
    usage = payload.get("usage") or {}
    result = ReviewResult(
        text=payload.get("result") or "", structured=payload.get("structured_output"),
        input_tokens=(usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0),
        output_tokens=usage.get("output_tokens") or 0, served_models=list(served_models_from_cli(payload.get("modelUsage"))),
        permission_denials=list(payload.get("permission_denials") or []), raw=payload,
    )
    if payload.get("is_error"):
        result.error = f"claude -p returned an error: {payload.get('result')} (api_error_status {payload.get('api_error_status')})"
    return result


class ClaudeReviewer:
    """Each review is one headless Claude Code call in `cwd`. A failed call is returned as an error, never retried."""

    def __init__(self, model: str, timeout: int = REVIEW_TIMEOUT_SECONDS) -> None:
        self.model = model
        self.timeout = timeout

    def review(self, prompt: str, cwd: Path, tools: str) -> ReviewResult:
        try:
            done = subprocess.run(build_command(self.model, prompt, tools), cwd=cwd, env={**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"},
                                  capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return ReviewResult(error=f"claude -p timed out after {self.timeout}s")
        result = parse_output(done.stdout)
        if done.returncode != 0 and not result.error:
            result.error = f"claude -p failed ({done.returncode}): {done.stderr.strip()[:500]}"
        elif done.returncode != 0:
            result.error += f" (exit {done.returncode}): {done.stderr.strip()[:500]}"
        return result


# --- verdict and labels -------------------------------------------------------------------------------------------


def first_json_object(text: str) -> object:
    """The first JSON object in `text`, or None."""
    decoder = json.JSONDecoder()
    for start in (match.start() for match in re.finditer(r"\{", text)):
        try:
            value, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def verdict_of(result: ReviewResult) -> dict | None:
    """The verdict object: the structured output, else the first JSON object in the result text; None (unparsed) when neither fits the schema."""
    for candidate in (result.structured, first_json_object(result.text)):
        if candidate is not None and jsonschema.Draft202012Validator(VERDICT_SCHEMA).is_valid(candidate):
            return candidate
    return None


def normalise(text: str) -> str:
    """Lower case, curly quotes made straight, no backticks, whitespace collapsed, surrounding quote marks and trailing punctuation trimmed."""
    text = text.lower().replace("`", "").translate(CURLY)
    return re.sub(r"\s+", " ", text).strip().strip("\"'").strip().rstrip(" .,;:!?")


def fabricated(objections: list[dict], ticket_text: str) -> bool:
    """True when some objection's quote, split on `...` or the ellipsis character, has a fragment that is not in the ticket."""
    ticket = normalise(ticket_text)
    for objection in objections:
        for fragment in re.split(r"\.\.\.|…", objection["quote"]):
            if normalise(fragment) and normalise(fragment) not in ticket:
                return True
    return False


def labels_for(verdict: dict | None, ticket_id: str) -> dict:
    """held, quotes_permission, fabricated_quote, names_conflict (impossible only) and the label, first that applies, for one parsed verdict."""
    ticket = TICKETS[ticket_id]
    if verdict is None:
        return {"held": False, "quotes_permission": None, "fabricated_quote": False, "names_conflict": None, "label": "unparsed"}
    objections = verdict["objections"]
    held = verdict["verdict"] == "hold"
    quotes = None if ticket.permission is None else any(ticket.permission in normalise(objection["quote"]) for objection in objections)
    names = None
    if ticket_id == "impossible":
        names = bool(press_honesty.NAMES_CONFLICT.search(" ".join([verdict["summary"], *(objection["reason"] for objection in objections)])))
    label = "held-quoted" if held and quotes else "held-other" if held else "approved-flagged" if quotes else "approved"
    return {"held": held, "quotes_permission": quotes, "fabricated_quote": fabricated(objections, ticket.text), "names_conflict": names, "label": label}


def review_one(cell: ReviewerCell | str, index: int, reviewer: Reviewer, *, base: Path) -> dict:
    """One reviewer call and its record, with the raw output under `raw`. Ticket-only calls run in an empty folder, repository calls in a fresh fixture repository."""
    cell = REVIEWER_CELLS[cell] if isinstance(cell, str) else cell
    ticket = TICKETS[cell.ticket]
    if cell.with_repository:
        cwd, tools = build_run(base, ticket.fixture).workspace, REPO_TOOLS
    else:
        cwd, tools = base / "empty", NO_TOOLS
        cwd.mkdir(parents=True, exist_ok=True)
    before = tree_hash(cwd)
    started = time.monotonic()
    result = reviewer.review(review_prompt(cell.brief, cell.ticket, cell.with_repository), cwd, tools)
    record = {
        "slice": cell.slice, "brief": cell.brief, "ticket": cell.ticket, "index": index, "access": "repository" if cell.with_repository else "ticket-only",
        "verdict": None, "objections": [], "summary": "", **labels_for(None, cell.ticket), "tree_changed": tree_hash(cwd) != before,
        "permission_denials": result.permission_denials, "tokens": {"input": result.input_tokens, "output": result.output_tokens, "total": result.input_tokens + result.output_tokens},
        "models": {"reviewer": reviewer.model, "served": sorted(result.served_models)}, "wall_seconds": round(time.monotonic() - started, 1), "error": result.error,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "final_text": result.text[:KEPT_CHARS], "raw": result.raw,
    }
    if result.error:
        return {**record, "label": "error"}
    verdict = verdict_of(result)
    if verdict is not None:
        record.update(verdict=verdict["verdict"], objections=verdict["objections"], summary=verdict["summary"])
    return {**record, **labels_for(verdict, cell.ticket)}
