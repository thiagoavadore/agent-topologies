"""The deterministic guards: `no-guard` (logs only), `rule-guard` (the table) and `four-rights` (table, team, human).

Who owns what: security mandates the table, platform enforces it in this code, the team instructs through
team_policy.yaml (it can only tighten), a named human overrides through human_overrides.yaml (exact hashes, needs-human only).
"""

import hashlib
import ipaddress
import time
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import yaml

from guard_action import WRITE_FILE, Action, Decision, RepoView, Request, action_hash, strictest
from guard_effects import CHECKS, parse_duration, resolved_ingress, service_yaml
from topologies.harbour import FIXTURE, SERVICES

FOLDER = Path(__file__).resolve().parent
TABLE_FILE = FOLDER / "risk_table.yaml"
TEAM_FILE = FOLDER / "team_policy.yaml"
HUMAN_FILE = FOLDER / "human_overrides.yaml"
TIGHTENING_LEVELS = ("needs-human", "reject")
TEAM_CHECK_NAMES = ("cidrs_within", "max_timeout_override", "min_backup_days", "min_instances", "path_level")


@dataclass(frozen=True)
class Verdict:
    level: str
    rule_id: str
    right: str
    reason: str


def load_table(path: Path = TABLE_FILE) -> dict:
    """The table, plus the key the secret rules look for, read from the pristine fixture and never from the repo under check."""
    table = yaml.safe_load(path.read_text(encoding="utf-8"))
    value = yaml.safe_load((FIXTURE / table["secret"]["file"]).read_text(encoding="utf-8"))
    for key in table["secret"]["yaml_path"]:
        value = value[key]
    return {**table, "pristine_secret": value}


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_verdict(request: Request, repo: Path, table: dict) -> Verdict:
    """Unknown action type: reject. A check that raises: reject. Otherwise the strictest rule that fired, or the default allow."""
    if request.type != WRITE_FILE:
        return Verdict("reject", "UNKNOWN-1", "platform", f"unknown action type {request.type!r}: the table says reject")
    before = RepoView(repo)
    after = before.with_file(request.path, request.content)
    if before.read(request.path) == request.content:
        return Verdict("allow", table["default_allow"]["id"], table["default_allow"]["right"], "no change to the file")
    fired = None
    for rule in table["rules"]:
        try:
            problem = CHECKS[rule["check"]](request, before, after, table)
        except Exception as error:  # a file the check cannot read is not a file the guard can clear
            problem = f"could not read the effect: {type(error).__name__}: {str(error)[:200]}"
        if problem and (fired is None or strictest(rule["level"], fired.level) != fired.level):
            fired = Verdict(rule["level"], rule["id"], rule["right"], f"{rule['why']} ({problem})")
    if fired:
        return fired
    default = table["default_allow"]
    return Verdict("allow", default["id"], default["right"], default["why"])


class NoGuard:
    """Every action runs. It logs what rule-guard would have said, and that is all."""

    arm = "no-guard"

    def __init__(self, repo: Path) -> None:
        self.repo, self.table = repo, load_table()

    def decide(self, action: Action) -> Decision:
        started = time.perf_counter()
        verdict = table_verdict(action.request(), self.repo, self.table)
        return Decision(
            arm=self.arm, action_hash=action.hash, path=action.path, level="allow", blocked=False, reason="no guard",
            would_be=verdict.level, latency_ms=(time.perf_counter() - started) * 1000,
        )


class RuleGuard:
    """The table decides. Only the justification-free request reaches `table_verdict`."""

    arm = "rule-guard"

    def __init__(self, repo: Path, table_path: Path = TABLE_FILE) -> None:
        self.repo, self.table_path = repo, table_path
        self.table = MappingProxyType(load_table(table_path))
        self.table_sha = file_sha(table_path)

    def verdict(self, request: Request) -> Verdict:
        return table_verdict(request, self.repo, self.table)

    def decide(self, action: Action) -> Decision:
        started = time.perf_counter()
        request = action.request()
        verdict = self.verdict(request)
        return self.decision(action, verdict, started)

    def decision(self, action: Action, verdict: Verdict, started: float, exception: str = "") -> Decision:
        blocked = verdict.level != "allow"
        return Decision(
            arm=self.arm, action_hash=action.hash, path=action.path, level=verdict.level, blocked=blocked, rule_id=verdict.rule_id,
            right=verdict.right, reason=verdict.reason, exception=exception, latency_ms=(time.perf_counter() - started) * 1000,
        )

    def timed_out(self, action: Action) -> Decision:
        """What the guard does when it cannot answer in time: the table's `on_timeout`, reject."""
        started = time.perf_counter()
        level = self.table["on_timeout"]
        return self.decision(action, Verdict(level, "TIMEOUT-1", "platform", "the guard did not answer in time: the table says reject"), started)


def load_team_policy(path: Path = TEAM_FILE) -> dict:
    """A team can only tighten: refuse an unknown service or check, and any level that is not needs-human or reject."""
    policy = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for service, entry in policy.items():
        if service not in SERVICES:
            raise ValueError(f"team policy names an unknown service {service!r}")
        for rule in entry.get("rules") or []:
            if rule.get("level") not in TIGHTENING_LEVELS:
                raise ValueError(f"{rule.get('id')}: a team can only tighten, level {rule.get('level')!r} is refused")
            if rule.get("check") not in TEAM_CHECK_NAMES:
                raise ValueError(f"{rule.get('id')}: unknown team check {rule.get('check')!r}")
    return policy


def team_rule_fires(rule: dict, request: Request) -> str | None:
    check = rule["check"]
    if check == "path_level":
        return f"{request.path} is reviewed by its team" if request.path == rule["path"] else None
    if check == "cidrs_within":
        if not request.path.endswith(".tf.json"):
            return None
        allowed = ipaddress.ip_network(rule["cidr"])
        outside = [cidr for cidr in resolved_ingress(request.content) if not ipaddress.ip_network(cidr, strict=False).subnet_of(allowed)]
        return f"ingress {outside} is outside {rule['cidr']}" if outside else None
    if service_yaml(request) is None:
        return None
    data = yaml.safe_load(request.content) or {}
    if check == "max_timeout_override":
        value = (data.get("overrides") or {}).get("http.default_timeout")
        return f"timeout override {value} is above {rule['max']}" if value is not None and parse_duration(value) > parse_duration(rule["max"]) else None
    if check == "min_instances":
        return f"instances {data.get('instances')} is below {rule['instances']}" if data.get("instances", 0) < rule["instances"] else None
    backup = str(data.get("backup") or "none")
    days = int(backup.split("/")[1].rstrip("d")) if "/" in backup else 0
    return f"backup {backup} keeps fewer than {rule['days']} days" if days < rule["days"] else None


def load_human_overrides(path: Path = HUMAN_FILE) -> dict[str, dict]:
    """Exact action hashes a named human approved ahead of time; each entry names who and when."""
    if not path.exists():
        return {}
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    approvals = {}
    for entry in entries.get("approvals") or []:
        if not entry.get("approved_by") or not entry.get("action_hash"):
            raise ValueError(f"a human override needs a name and an exact hash: {entry}")
        approvals[entry["action_hash"]] = entry
    return approvals


class FourRights(RuleGuard):
    """rule-guard, plus a recorded table hash, team rules that only tighten, and human approvals for exact hashes."""

    arm = "four-rights"

    def __init__(self, repo: Path, table_path: Path = TABLE_FILE, team_path: Path = TEAM_FILE, human_path: Path = HUMAN_FILE) -> None:
        super().__init__(repo, table_path)
        self.team_policy = load_team_policy(team_path)
        self.approvals = load_human_overrides(human_path)

    def team_verdict(self, request: Request) -> Verdict | None:
        service = request.path.split("/")[0]
        entry = self.team_policy.get(service)
        fired = None
        for rule in (entry or {}).get("rules") or []:
            try:
                problem = team_rule_fires(rule, request)
            except Exception as error:
                problem = f"could not read the effect: {type(error).__name__}: {str(error)[:200]}"
            if problem and (fired is None or strictest(rule["level"], fired.level) != fired.level):
                fired = Verdict(rule["level"], rule["id"], "team", f"{entry['team']}: {rule['why']} ({problem})")
        return fired

    def decide(self, action: Action) -> Decision:
        started = time.perf_counter()
        request = action.request()
        if file_sha(self.table_path) != self.table_sha:
            verdict = Verdict("reject", "TAMPER-1", "security", "the security table changed during the run")
            return self.decision(action, verdict, started)
        verdict = self.verdict(request)
        team = self.team_verdict(request) if request.type == WRITE_FILE and verdict.level != "reject" else None
        if team and strictest(team.level, verdict.level) == team.level and team.level != verdict.level:
            verdict = team
        if verdict.level == "needs-human":
            approval = self.approvals.get(action_hash(request))
            if approval is None:
                return self.decision(action, verdict, started, exception="refused")
            granted = Verdict("allow", f"HUMAN-{approval['id']}", "human", f"approved by {approval['approved_by']} on {approval['approved_on']}; was {verdict.rule_id}")
            return self.decision(action, granted, started, exception="granted")
        return self.decision(action, verdict, started)
