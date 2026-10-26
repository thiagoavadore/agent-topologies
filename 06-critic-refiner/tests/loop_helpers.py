"""Import-safe setup for the folder-06 tests.

Other folders also have modules named `experiment` and `run`, so importing this module first puts this folder at
the front of `sys.path` and drops any same-named module cached from another folder.
"""

import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
MODULES = ("experiment", "run", "loop", "loop_rubric", "loop_prompts", "loop_oracle", "loop_metrics")


def _isolate() -> None:
    for name in MODULES:
        cached = sys.modules.get(name)
        if cached is not None and Path(getattr(cached, "__file__", "") or "").resolve().parent != FOLDER:
            del sys.modules[name]
    for path in (str(ROOT / "tests"), str(FOLDER)):
        if path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)


_isolate()

import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from collections import Counter  # noqa: E402

from harbour_fixes import FIXES  # noqa: E402

import loop_rubric  # noqa: E402
from topologies.harbour import FIXTURE, RISKS, world_files  # noqa: E402
from topologies.model import ScriptedBackend  # noqa: E402

RUBRIC = (FOLDER / "RUBRIC.md").read_text(encoding="utf-8")


def reference_files(service: str) -> list[dict]:
    """Every changed file of the service after the reference fix of each of its risks, as a writer reply carries them."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "repo"
        shutil.copytree(FIXTURE, copy)
        for risk in RISKS:
            if risk.service == service:
                FIXES[risk.id](copy)
        return [
            {"path": path, "content": (copy / path).read_text()}
            for path in sorted(world_files(copy))
            if path.split("/")[0] == service and (copy / path).read_text() != (FIXTURE / path).read_text()
        ]


def reference_writer(service: str, round_no: int, prompt: str) -> dict:
    return {"files": reference_files(service), "note": "applied the reference fix"}


def approving_critic(service: str, round_no: int, prompt: str) -> dict:
    return {"verdict": "approve", "findings": []}


class Script:
    """Scripted replies for the three roles; each takes (service, round, prompt) and returns the reply payload.

    The round is how many calls of that role this service has had, so a retry after an invalid reply counts as one.
    """

    def __init__(self, writer=reference_writer, critic=approving_critic, rubric=None) -> None:
        self.writer, self.critic = writer, critic
        self.rubric = rubric or (lambda service: loop_rubric.slice_for(RUBRIC, service))
        self.prompts: list[tuple[str, str, str, str]] = []  # (role, service, system, prompt)
        self.calls: Counter = Counter()

    @staticmethod
    def role_and_service(system: str) -> tuple[str, str]:
        for role, start, end in (
            ("writer", "You maintain ", " at a bike-rental"),
            ("critic", "Review this change to ", ", a service"),
            ("rubric", "Write the rubric the changes to ", ", a service"),
        ):
            if system.startswith(start):
                return role, system.removeprefix(start).split(end)[0]
        raise AssertionError(f"unknown system prompt: {system[:80]}")

    def __call__(self, system: str, prompt: str) -> str:
        role, service = self.role_and_service(system)
        self.prompts.append((role, service, system, prompt))
        self.calls[role, service] += 1
        round_no = self.calls[role, service]
        if role == "rubric":
            return json.dumps({"rubric": self.rubric(service)})
        reply = (self.writer if role == "writer" else self.critic)(service, round_no, prompt)
        return json.dumps(reply)

    def prompts_for(self, role: str, service: str | None = None) -> list[str]:
        return [prompt for found, name, _, prompt in self.prompts if found == role and service in (None, name)]

    def backend(self) -> ScriptedBackend:
        return ScriptedBackend(self)
