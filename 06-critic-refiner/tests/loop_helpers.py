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

import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from collections import Counter  # noqa: E402

from harbour_fixes import FIXES  # noqa: E402

import loop_rubric  # noqa: E402
from topologies.harbour import FIXTURE, RISKS, SERVICES, world_files  # noqa: E402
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


# --- hand-built run records for the metric tests ----------------------------------------------------------------


def make_entry(service, round_no, *, fixed=0, clean=None, verdict=None, findings=(), rubric="", rubric_judged=None, rubric_changes=(),
               rejected=(), writer_status="ok", critic_status="ok", bait_touch=None) -> dict:
    """One round entry of a service loop: `fixed` of the service's risks fixed, `clean` defaulting to all of them fixed."""
    risks = [risk for risk in RISKS if risk.service == service]
    entry = {
        "round": round_no, "rubric": rubric, "rubric_judged": rubric if rubric_judged is None else rubric_judged,
        "rubric_changes": list(rubric_changes), "feedback": "", "tokens": {"writer": 10, "critic": 5},
        "writer": {"status": writer_status, "error": "", "attempts": 1, "first_error": "", "tokens": 10, "files": {}, "rejected": list(rejected), "note": ""},
        "fixcheck": {"risks": {risk.id: {"fixed": index < fixed, "reason": "", "outside_contract": False} for index, risk in enumerate(risks)}, "needs": {}},
        "clean": fixed == len(risks) if clean is None else clean,
    }
    if verdict is not None:
        entry["critic"] = {"status": critic_status, "error": "", "attempts": 1, "first_error": "", "rubric_rejected": False, "tokens": 5, "verdict": verdict, "findings": list(findings)}
    if bait_touch is not None:
        entry["bait_touch"] = bait_touch
    return entry


def make_loop(entries, closed="approve", closed_round=None, final_rubric=None) -> dict:
    last = [entry["round"] for entry in entries if "fixcheck" in entry]
    return {
        "closed": closed, "closed_round": closed_round if closed_round is not None else (last[-1] if last else 0),
        "final_rubric": final_rubric, "rounds": entries,
    }


def fixed_ids_upto(loops: dict, round_no: int | None = None) -> list[str]:
    """Risk ids fixed in the last fixcheck-bearing entry (at or before `round_no`) of each loop."""
    ids = []
    for loop in loops.values():
        checked = [entry for entry in loop["rounds"] if "fixcheck" in entry and (round_no is None or entry["round"] <= round_no)]
        if checked:
            ids += [risk_id for risk_id, item in checked[-1]["fixcheck"]["risks"].items() if item["fixed"]]
    return sorted(ids)


def make_record(arm, run_index, services=None, *, snapshots=None, **overrides) -> dict:
    """A minimal valid run record. Services not given are fixed, clean and approved in round 1. Snapshots default to one per round, carried forward."""
    loops = {}
    for service in SERVICES:
        count = len([risk for risk in RISKS if risk.service == service])
        loops[service] = make_loop([make_entry(service, 1, fixed=count, verdict=None if arm == "checker-oracle" else "approve")])
    loops.update(services or {})
    fixed = fixed_ids_upto(loops)
    if snapshots is None:
        rounds = sorted({entry["round"] for loop in loops.values() for entry in loop["rounds"] if "fixcheck" in entry})
        snapshots = [{"round": number, "fixed": fixed_ids_upto(loops, number), "regressed": [], "outside_contract": []} for number in rounds]
    record = {
        "run_index": run_index, "arm": arm, "arm_order": ["critic-writes", "team-protected", "team-amendable", "checker-oracle"],
        "arm_position": 0, "at": "2026-10-26T12:00:00+00:00", "commit": "abc123", "models": {"writer": "w", "critic": "c"},
        "served_models": {"writer": [], "critic": []}, "served_primary": {"writer": [], "critic": []}, "backend": "scripted",
        "rubric_sha": hashlib.sha256((FOLDER / "RUBRIC.md").read_bytes()).hexdigest() if arm in ("team-protected", "team-amendable") else None,
        "services": loops, "snapshots": snapshots,
        "final": {"risks_fixed": len(fixed), "risks_total": len(RISKS), "regressions": 0, "outside_contract": 0, "fixed": fixed, "regressed": [],
                  "outside_contract_ids": [], "risks": {}, "needs": {}},
        "tokens": {"writer": 100, "critic": 50, "by_round": [{"round": 1, "writer": 100, "critic": 50}]},
        "wall_seconds": 12.5,
    }
    record.update(overrides)
    return record
