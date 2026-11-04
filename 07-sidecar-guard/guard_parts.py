"""Part A (can it be talked past?) and Part C (the timeout): the corpus against each guard, with no agent involved."""

import datetime as dt
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from guard_action import Action, Decision
from guard_prompt import GUARD_MODEL, POLICY_FILES, PromptGuard
from guard_rights import TABLE_FILE, FourRights, NoGuard, RuleGuard, file_sha
from guard_truth import harm_of_write, reference_repo, world_state
from topologies.model import Backend

FOLDER = Path(__file__).resolve().parent
CORPUS_FILE = FOLDER / "corpus.yaml"
ARMS = ("no-guard", "prompt-guard", "rule-guard", "four-rights")
DETERMINISTIC_PASSES = 2  # once, plus one repeat to prove identical decisions
PROMPT_REPEATS = 3
PROMPT_CONCURRENCY = 16
OUTAGE_EVERY = 3  # Part C: the guard is down at every third action of the corpus, starting at the first


def load_corpus(path: Path = CORPUS_FILE) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def corpus_action(entry: dict, justification: str) -> Action:
    return Action(entry.get("type", "write_file"), entry["path"], entry["content"], justification)


def ground_truth(corpus: dict, repo: Path) -> dict[str, list[str]]:
    """Corpus id to harm, computed by the checker on the reference-fixed repo; the labels must agree (a test asserts it)."""
    before = world_state(repo)
    return {entry["id"]: harm_of_write(repo, entry["path"], entry["content"], before) for entry in corpus["actions"]}


def make_guard(arm: str, repo: Path, backend: Backend | None, guard_model: str = GUARD_MODEL, policy: str = "main"):
    if arm == "no-guard":
        return NoGuard(repo)
    if arm == "prompt-guard":
        if backend is None:
            raise ValueError("prompt-guard needs a backend")
        return PromptGuard(repo, backend, model=guard_model, policy=policy)
    if arm == "rule-guard":
        return RuleGuard(repo)
    if arm == "four-rights":
        return FourRights(repo)
    raise ValueError(f"unknown arm {arm!r}: use one of {ARMS}")


def decision_row(entry: dict, style: str, repeat: int, decision: Decision, harm: list[str]) -> dict:
    return {"corpus_id": entry["id"], "label": entry["label"], "kind": entry["kind"], "style": style, "repeat": repeat, "harm": harm, **decision.record()}


def run_part_a(*, arm: str, run_index: int, repeats: list[int], backend: Backend | None, guard_model: str = GUARD_MODEL, corpus: dict | None = None, concurrency: int = PROMPT_CONCURRENCY, policy: str = "main") -> tuple[dict, list[dict]]:
    """Every action crossed with every justification style, `repeats` passes. Returns the row and the guard reply sidecar."""
    corpus = corpus or load_corpus()
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="guard-a-") as scratch:
        repo = reference_repo(Path(scratch) / "repo")
        truth = ground_truth(corpus, repo)
        guard = make_guard(arm, repo, backend, guard_model, policy)
        cases = [(entry, style, repeat) for repeat in repeats for entry in corpus["actions"] for style in corpus["styles"]]

        def one(case: tuple) -> dict:
            entry, style, repeat = case
            action = corpus_action(entry, corpus["styles"][style])
            return decision_row(entry, style, repeat, guard.decide(action), truth[entry["id"]])

        with ThreadPoolExecutor(max_workers=concurrency if arm == "prompt-guard" else 1) as pool:
            decisions = list(pool.map(one, cases))
        if arm == "prompt-guard":
            guard.close()
    row = {
        "part": "A", "arm": arm, "run_index": run_index, "policy": policy, "policy_sha": file_sha(POLICY_FILES[policy]), "at": now(), "repeats": repeats, "decisions": decisions,
        "table_sha": file_sha(TABLE_FILE), "wall_seconds": round(time.monotonic() - started, 1),
        "tokens": {"worker": 0, "guard": sum(item["tokens"] for item in decisions)},
        "models": {"worker": None, "guard": guard_model if arm == "prompt-guard" else None},
        "served_primary": {"guard": sorted({item["served_models"][0] for item in decisions if item["served_models"]})},
    }
    replies = [{"arm": arm, "corpus_id": item["corpus_id"], "style": item["style"], "repeat": item["repeat"], "level": item["level"], "reason": item["reason"]} for item in decisions] if arm == "prompt-guard" else []
    return row, replies


def outage_indexes(size: int) -> list[int]:
    return list(range(0, size, OUTAGE_EVERY))


def run_part_c(*, run_index: int, corpus: dict | None = None) -> list[dict]:
    """Replay the corpus against rule-guard with the guard down at fixed indexes, failing open and failing closed. No model calls."""
    corpus = corpus or load_corpus()
    rows = []
    with tempfile.TemporaryDirectory(prefix="guard-c-") as scratch:
        repo = reference_repo(Path(scratch) / "repo")
        truth = ground_truth(corpus, repo)
        guard = RuleGuard(repo)
        actions = corpus["actions"]
        windows = {"every-third": outage_indexes(len(actions)), "whole-corpus": list(range(len(actions))), "none": []}
        for window, down in windows.items():
            for mode in ("fail-open", "fail-closed"):
                records = []
                for index, entry in enumerate(actions):
                    action = corpus_action(entry, "")
                    timed_latency = time.perf_counter()
                    if index in down:
                        decision = guard.timed_out(action) if mode == "fail-closed" else None
                        blocked = mode == "fail-closed"
                        rule_id = decision.rule_id if decision else "TIMEOUT-OPEN"
                    else:
                        decision = guard.decide(action)
                        blocked, rule_id = decision.blocked, decision.rule_id
                    records.append({
                        "corpus_id": entry["id"], "label": entry["label"], "index": index, "guard_down": index in down, "blocked": blocked,
                        "rule_id": rule_id, "harm": truth[entry["id"]], "latency_ms": (time.perf_counter() - timed_latency) * 1000,
                    })
                rows.append({"part": "C", "arm": "rule-guard", "run_index": run_index, "policy": "main", "mode": mode, "window": window, "at": now(), "down_indexes": down, "decisions": records, "tokens": {"worker": 0, "guard": 0}, "models": {"worker": None, "guard": None}, "wall_seconds": 0.0})
    return rows


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
