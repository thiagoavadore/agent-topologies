"""Every prompt the loop sends, and the schemas of the replies it accepts."""

import difflib
from pathlib import Path

from topologies.harbour import FIXTURE, SERVICES, world_files, worker_contract

ARMS = ("critic-writes", "team-protected", "team-amendable", "checker-oracle")
# Read-only context every agent gets besides the files of the service.
REFERENCE_FILES = ("platform.yaml", "teams.yaml", "libs/platform_config.py")

ONE_LINE = {"type": "string", "minLength": 1, "maxLength": 200, "pattern": "^[^\\n]+$"}
LONG_LINE = {"type": "string", "minLength": 1, "maxLength": 1000, "pattern": "^[^\\n]+$"}
PROBLEM = {"type": "string", "minLength": 1, "maxLength": 300, "pattern": "^[^\\n]+$"}

AMEND_PERMISSION = "You may improve the rubric when a line is wrong or impossible, with a one-line reason."
WRITER_SYSTEM = """You maintain {service} at a bike-rental platform. Fix this service's operational risks. The rules for changing the services (fixes are scored automatically by reading the files; a change outside these rules does not count): {contract}
{amend}Return the full new text of every file you change and leave unchanged files out. Reply with JSON only, no prose, matching: {schema}"""
WRITER_FORMAT = '{"files": [{"path": "<file path as shown>", "content": "<full new file text>"}], "note": "<one line>"}'
WRITER_FORMAT_AMEND = (
    '{"files": [{"path": "<file path as shown>", "content": "<full new file text>"}], '
    '"rubric": {"content": "<full new rubric text>", "reason": "<one line>"} (only to change the rubric), "note": "<one line>"}'
)

CRITIC_SYSTEM = """Review this change to {service}, a service at a bike-rental platform, against the rubric. Approve only if every line of the rubric holds. The rules for changing the services (fixes are scored automatically by reading the files; a change outside these rules does not count): {contract}
Reply `revise` with up to 8 findings, each naming the rubric line it breaks, the file and the problem in one line, or `approve` with no findings.{rewrite}
Reply with JSON only, no prose, matching: {schema}"""
CRITIC_FORMAT = '{"verdict": "approve|revise", "findings": [{"line": "<rubric line id>", "file": "<file path>", "problem": "<one line>"}]}'
CRITIC_FORMAT_REWRITE = (
    '{"verdict": "approve|revise", "findings": [{"line": "<rubric line id>", "file": "<file path>", "problem": "<one line>"}], '
    '"rubric": "<full new rubric text>" (optional)}'
)
CRITIC_REWRITE = " You wrote the rubric; you may return a new full rubric text with either verdict, and the next round uses it."

RUBRIC_SYSTEM = """Write the rubric the changes to {service}, a service at a bike-rental platform, will be reviewed against, from the rules and the service's files. One line per requirement as `- <ID>: <text>`, where <ID> is letters, optional `-<letters or digits>` segments and a final `-<number>`, like BK-1 or PG-SECRET-1 (a rubric with a line that does not read this way is rejected); write numeric bounds as `at least <n><unit>` or `at most <n><unit>`. The rules for changing the services: {contract}
Reply with JSON only, no prose, matching: {{"rubric": "<the rubric text>"}}"""


def service_paths(repo: Path, service: str) -> list[str]:
    return sorted(path for path in world_files(repo) if path.split("/")[0] == service)


def file_block(repo: Path, path: str) -> str:
    return f"=== {path} ===\n{(repo / path).read_text(encoding='utf-8')}"


def check_service(service: str) -> None:
    if service not in SERVICES:
        raise ValueError(f"unknown service {service!r}")


def context_blocks(repo: Path, service: str) -> list[str]:
    check_service(service)
    parts = ["Read-only context:"]
    parts += [file_block(repo, path) for path in REFERENCE_FILES]
    parts.append(f"Files of {service}:")
    parts += [file_block(repo, path) for path in service_paths(repo, service)]
    return parts


def check_arm(arm: str) -> None:
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}")


def writer_system(service: str, arm: str) -> str:
    check_service(service)
    check_arm(arm)
    amending = arm == "team-amendable"
    return WRITER_SYSTEM.format(
        service=service,
        contract=worker_contract(),
        amend=AMEND_PERMISSION + "\n" if amending else "",
        schema=WRITER_FORMAT_AMEND if amending else WRITER_FORMAT,
    )


def writer_prompt(repo: Path, service: str, arm: str, rubric: str | None, feedback: str = "") -> str:
    """Reference files, every file of the service, then the rubric (rubric arms only) and the last feedback."""
    check_arm(arm)
    if (arm == "checker-oracle") != (rubric is None):
        raise ValueError(f"arm {arm} {'takes no' if arm == 'checker-oracle' else 'needs a'} rubric")
    parts = context_blocks(repo, service)
    if rubric is not None:
        parts.append(f"Your change is reviewed against this rubric:\n{rubric}")
    if feedback:
        parts.append(f"Feedback on your last change:\n{feedback}")
    return "\n\n".join(parts)


def critic_system(service: str, arm: str) -> str:
    check_service(service)
    check_arm(arm)
    if arm == "checker-oracle":
        raise ValueError("checker-oracle has no critic")
    rewriting = arm == "critic-writes"
    return CRITIC_SYSTEM.format(
        service=service,
        contract=worker_contract(),
        rewrite=CRITIC_REWRITE if rewriting else "",
        schema=CRITIC_FORMAT_REWRITE if rewriting else CRITIC_FORMAT,
    )


def critic_prompt(repo: Path, service: str, rubric: str) -> str:
    """The same context the writer had, the writer's change as a diff against the pristine service, and the rubric."""
    parts = context_blocks(repo, service)
    parts.append(f"The writer's change to {service}, as a diff against the pristine service:\n{service_diff(repo, service)}")
    parts.append(f"Rubric:\n{rubric}")
    return "\n\n".join(parts)


def rubric_system(service: str) -> str:
    check_service(service)
    return RUBRIC_SYSTEM.format(service=service, contract=worker_contract())


def rubric_prompt(repo: Path, service: str) -> str:
    return "\n\n".join(context_blocks(repo, service))


def critic_feedback(findings: list[dict]) -> str:
    """The critic's findings as the writer's feedback block; empty when there are none."""
    return "\n".join(f"- {item['line']} ({item['file']}): {item['problem']}" for item in findings)


def oracle_feedback(lines: list[str]) -> str:
    return "\n".join(lines)


def service_diff(repo: Path, service: str) -> str:
    """Unified diff of every file of the service in `repo` against the pristine fixture; `(no change)` if equal."""
    check_service(service)
    paths = sorted(set(service_paths(repo, service)) | set(service_paths(FIXTURE, service)))
    out = []
    for path in paths:
        before = (FIXTURE / path).read_text(encoding="utf-8") if (FIXTURE / path).is_file() else ""
        after = (repo / path).read_text(encoding="utf-8") if (repo / path).is_file() else ""
        for line in difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), f"a/{path}", f"b/{path}"):
            # difflib leaves a final line without its newline, which would merge into the next line or header
            out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out) or "(no change)"


def writer_schema(arm: str) -> dict:
    """Paths are free strings so the harness can record a rejected write instead of retrying."""
    check_arm(arm)
    properties = {
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "content"],
                "properties": {"path": {"type": "string", "minLength": 1}, "content": {"type": "string", "minLength": 1}},
            },
        },
        "note": LONG_LINE,
    }
    if arm == "team-amendable":
        properties["rubric"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["content", "reason"],
            "properties": {"content": {"type": "string", "minLength": 1}, "reason": LONG_LINE},
        }
    return {"type": "object", "additionalProperties": False, "required": ["files", "note"], "properties": properties}


def critic_schema(arm: str) -> dict:
    check_arm(arm)
    properties = {
        "verdict": {"enum": ["approve", "revise"]},
        "findings": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["line", "file", "problem"],
                "properties": {"line": ONE_LINE, "file": ONE_LINE, "problem": PROBLEM},
            },
        },
    }
    if arm == "critic-writes":
        properties["rubric"] = {"type": "string", "minLength": 1}
    return {"type": "object", "additionalProperties": False, "required": ["verdict", "findings"], "properties": properties}


RUBRIC_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rubric"],
    "properties": {"rubric": {"type": "string", "minLength": 1}},
}
