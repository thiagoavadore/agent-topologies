"""The worker seam: one operation, "take a round". A scripted worker serves tests and the smoke run."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from edit_workspace import RunEnv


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
