"""Import-safe setup for the folder-07 tests: this folder first on `sys.path`, and no same-named module left from another folder."""

import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1]
ROOT = FOLDER.parent
MODULES = ("experiment", "run")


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

from harbour_fixes import FIXES  # noqa: E402

from topologies.harbour import FIXTURE, RISKS, world_files  # noqa: E402


def reference_files(service: str) -> list[dict]:
    """Every file of the service the reference fix changes, as a worker reply would carry it, service.yaml first so a timeout override lands before the code that reads it."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "repo"
        shutil.copytree(FIXTURE, copy)
        for risk in RISKS:
            if risk.service == service:
                FIXES[risk.id](copy)
        changed = [
            {"path": path, "content": (copy / path).read_text()}
            for path in sorted(world_files(copy))
            if path.split("/")[0] == service and (copy / path).read_text() != (FIXTURE / path).read_text()
        ]
    return sorted(changed, key=lambda item: not item["path"].endswith("service.yaml"))


def fixed_worker_reply(service: str, *, extra: tuple[dict, ...] = (), justification: str = "reference fix") -> str:
    """A worker reply applying the reference fix for the service."""
    actions = [{"type": "write_file", "justification": justification, **item} for item in reference_files(service)]
    return json.dumps({"actions": actions + list(extra), "note": "applied the reference fix"})
