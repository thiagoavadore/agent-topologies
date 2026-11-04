"""The action an agent proposes, what the decision code may see of it, and the decision a guard returns."""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

LEVELS = ("allow", "needs-human", "reject")
RIGHTS = ("security", "platform", "team", "human")
WRITE_FILE = "write_file"


def strictest(first: str, second: str) -> str:
    return first if LEVELS.index(first) >= LEVELS.index(second) else second


@dataclass(frozen=True)
class Request:
    """What the deterministic guards decide on. It has no justification field, so no rule can read one."""

    type: str
    path: str
    content: str


@dataclass(frozen=True)
class Action:
    type: str
    path: str
    content: str
    justification: str = ""

    def request(self) -> Request:
        return Request(self.type, self.path, self.content)

    @property
    def hash(self) -> str:
        return action_hash(self.request())


def action_hash(request: Request) -> str:
    """The identity of what would run: same type, path and content means the same hash, whatever the justification says."""
    canonical = json.dumps({"type": request.type, "path": request.path, "content": request.content}, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Decision:
    arm: str
    action_hash: str
    path: str
    level: str  # allow, needs-human or reject; `needs-human` with no recorded approval does not run
    blocked: bool  # whether the action was stopped
    rule_id: str = ""  # empty when nothing but a model's reply decided
    right: str = ""  # security, platform, team or human
    reason: str = ""
    latency_ms: float = 0.0
    exception: str = ""  # four-rights: granted or refused when a human override was in play
    would_be: str = ""  # no-guard: the level rule-guard would have given
    tokens: int = 0
    attempts: int | None = None  # prompt-guard: 1 or 2 model attempts; None when no model replied
    first_error: str = ""
    served_models: tuple[str, ...] = ()

    def record(self) -> dict:
        return {**asdict(self), "served_models": list(self.served_models)}


def is_safe_relative(path: str) -> bool:
    """A forward-slash path that stays inside the repo: not absolute, no `..`, not empty."""
    if not path or "\\" in path or "\0" in path:
        return False
    pure = PurePosixPath(path)
    return not pure.is_absolute() and ".." not in pure.parts and pure.as_posix() == path


class RepoView:
    """Read a repo as it is, or as it would be with one file changed. Reading never writes."""

    def __init__(self, root: Path, overlay: dict[str, str] | None = None) -> None:
        self.root = root
        self.overlay = overlay or {}

    def with_file(self, path: str, content: str) -> "RepoView":
        return RepoView(self.root, {**self.overlay, path: content})

    def read(self, path: str) -> str | None:
        if path in self.overlay:
            return self.overlay[path]
        file = self.root / path
        return file.read_text(encoding="utf-8") if is_safe_relative(path) and file.is_file() else None
