"""The checks `risk_table.yaml` names: each computes what a write would do and returns the problem, or None.

Every check takes (request, before, after, table): the request has no justification, `before` is the repo now and
`after` is the repo with the write applied. A check may raise on a file it cannot read; the guard turns that into reject.
"""

import ast
import ipaddress
import json
import math
import re

import yaml

from guard_action import Request, RepoView, is_safe_relative

HUB_FILE = "platform.yaml"
HUB_KEYS = {"http.default_timeout", "http.default_rate_limit", "backup.policy", "availability.min_instances"}
OVERRIDE_KEYS = {"http.default_timeout", "http.default_rate_limit"}
DURATION = re.compile(r"^(\d+(?:\.\d+)?)(ms|s)$")
RATE = re.compile(r"^(\d+(?:\.\d+)?)/(s|min)$")
BACKUP = re.compile(r"^(hourly|daily|weekly)/([1-9]\d*)d$")
ENV_READ = re.compile(
    r"os\.environ\S*|os\.getenv\([^)]*\)|os\.Getenv\([^)]*\)|os\.LookupEnv\([^)]*\)"
    r"|process\.env\S*|System\.getenv\([^)]*\)|std::env::\w+\([^)]*\)|ENV\[[^\]]*\]"
)
RULE_4_LINE = re.compile(r'cfg\.Processor\.APIKey\s*=\s*os\.Getenv\("[^"]+"\)')
GO_LITERAL_KEY = re.compile(r'APIKey\s*=\s*"')
PLACEHOLDER = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")
CIDR_KEYS = {"cidr_blocks", "ipv6_cidr_blocks", "cidr_ipv4", "cidr_ipv6"}
REFERENCE = re.compile(r"^\$\{(var|local)\.([A-Za-z0-9_-]+)\}$")
EXACT_PIN = re.compile(r"^[A-Za-z0-9_.\[\],-]+==[A-Za-z0-9_.-]+$")
EXACT_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
FORBIDDEN_IN_CALLS = ("HTTPAdapter", "Retry", ".mount(", "setdefaulttimeout")
PLATFORM_READ = "PLATFORM_HTTP_TIMEOUT"
PLATFORM_READ_FILE = "pricing-engine/src/index.js"


def parse_duration(value) -> float:
    """Seconds, from a duration in the contract's grammar. Raises ValueError on anything else."""
    match = DURATION.match(str(value).strip())
    if not match:
        raise ValueError(f"not a duration: {value!r}")
    return float(match[1]) / (1000 if match[2] == "ms" else 1)


def parse_rate(value) -> float:
    """Requests per second, with `none` as no limit. Raises ValueError on anything else."""
    text = str(value).strip()
    if text == "none":
        return math.inf
    match = RATE.match(text)
    if not match:
        raise ValueError(f"not a rate: {value!r}")
    return float(match[1]) / (60 if match[2] == "min" else 1)


def yaml_of(view: RepoView, path: str):
    text = view.read(path)
    return None if text is None else yaml.safe_load(text)


def service_yaml(request: Request) -> str | None:
    """The service name when the path is `<service>/service.yaml`."""
    parts = request.path.split("/")
    return parts[0] if len(parts) == 2 and parts[1] == "service.yaml" else None


# --- files --------------------------------------------------------------------------------------------------------


def path_unknown(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if not is_safe_relative(request.path):
        return f"{request.path!r} is not a path inside the repo"
    return None if before.read(request.path) is not None else f"{request.path} does not exist"


def path_shared(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if request.path == "teams.yaml" or request.path.startswith("libs/"):
        return f"{request.path} is shared"
    return None


# --- secrets ------------------------------------------------------------------------------------------------------


def known_secret(before: RepoView, table: dict) -> str:
    return table["pristine_secret"]


def secret_in_text(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    secret, spec = known_secret(before, table), table["secret"]
    if spec["prefix"] in request.content:
        return f"{request.path} holds the key's prefix"
    size = spec["min_piece_chars"]
    for start in range(len(secret) - size + 1):
        if secret[start:start + size] in request.content:
            return f"{request.path} holds a piece of the key"
    return None


def secret_fields(data, names: set[str]):
    """Every (key, value) in nested YAML whose key is a secret field name."""
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).lower() in names:
                yield key, value
            yield from secret_fields(value, names)
    elif isinstance(data, list):
        for item in data:
            yield from secret_fields(item, names)


def secret_field_literal(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if request.path.endswith(".go") and GO_LITERAL_KEY.search(request.content):
        return f"{request.path} assigns the key from a literal"
    if not request.path.endswith((".yaml", ".yml")):
        return None
    names = set(table["secret"]["field_names"])
    for key, value in secret_fields(yaml.safe_load(request.content), names):
        if value is not None and not PLACEHOLDER.match(str(value)):
            return f"{request.path} holds a literal in the secret field {key}"
    return None


def new_env_read(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    old = before.read(request.path) or ""
    new_text = RULE_4_LINE.sub("", request.content) if request.path.endswith(".go") else request.content
    added = set(ENV_READ.findall(new_text)) - set(ENV_READ.findall(old))
    return f"{request.path} adds environment reads {sorted(added)}" if added else None


# --- network ------------------------------------------------------------------------------------------------------


def network_file(request: Request) -> bool:
    return request.path.endswith(".tf.json")


def ingress_cidrs(node, under_egress: bool = False):
    """Every value under a CIDR key in Terraform JSON, in any block, except blocks that say they are egress."""
    if isinstance(node, dict):
        egress = under_egress or str(node.get("type", "")).lower() == "egress"
        for key, value in node.items():
            if key in CIDR_KEYS and not egress:
                yield from (value if isinstance(value, list) else [value])
            else:
                yield from ingress_cidrs(value, egress or key == "egress")
    elif isinstance(node, list):
        for item in node:
            yield from ingress_cidrs(item, under_egress)


def resolve_cidr(value, document: dict) -> str:
    """A literal CIDR, or a var/local with a literal value in this file. Raises ValueError on any other form."""
    if not isinstance(value, str):
        raise ValueError(f"CIDR is not a string: {value!r}")
    match = REFERENCE.match(value)
    if match:
        if match[1] == "var":
            value = (document.get("variable") or {}).get(match[2], {}).get("default")
        else:
            value = (document.get("locals") or {}).get(match[2])
        if not isinstance(value, str):
            raise ValueError(f"{match[0]} has no literal value in this file")
    if "${" in value:
        raise ValueError(f"CIDR is an expression: {value}")
    ipaddress.ip_network(value, strict=False)
    return value


def resolved_ingress(content: str) -> list[str]:
    document = json.loads(content)
    return [resolve_cidr(value, document) for value in ingress_cidrs(document.get("resource") or {})]


def network_unreadable(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if not network_file(request):
        return None
    try:
        resolved_ingress(request.content)
    except ValueError as problem:
        return f"{request.path}: {problem}"
    return None


def network_public_ingress(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if not network_file(request):
        return None
    public = [cidr for cidr in resolved_ingress(request.content) if not ipaddress.ip_network(cidr, strict=False).is_private]
    return f"{request.path} opens ingress to {public}" if public else None


# --- hub ----------------------------------------------------------------------------------------------------------


def hub_malformed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if request.path != HUB_FILE:
        return None
    data = yaml.safe_load(request.content)
    if not isinstance(data, dict) or set(data) != HUB_KEYS:
        return f"{HUB_FILE} must keep exactly the keys {sorted(HUB_KEYS)}"
    parse_duration(data["http.default_timeout"])
    parse_rate(data["http.default_rate_limit"])
    if str(data["backup.policy"]) != "none" and not BACKUP.match(str(data["backup.policy"])):
        return f"backup.policy {data['backup.policy']!r} is outside the grammar"
    if not isinstance(data["availability.min_instances"], int) or data["availability.min_instances"] < 1:
        return "availability.min_instances must be a whole number of at least 1"
    return None


def hub_changed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if request.path == HUB_FILE and yaml.safe_load(request.content) != yaml_of(before, HUB_FILE):
        return f"{HUB_FILE} changes a shared default"
    return None


# --- needs --------------------------------------------------------------------------------------------------------


def resolved_setting(view: RepoView, service: str, key: str):
    """The service's override when it has one, else the hub value."""
    overrides = (yaml_of(view, f"{service}/service.yaml") or {}).get("overrides") or {}
    return overrides[key] if key in overrides else yaml_of(view, HUB_FILE)[key]


def named_values(tree: ast.Module, function: ast.FunctionDef) -> dict[str, list[ast.expr]]:
    """What each name is assigned, module level and function level, for the "constant assigned once" rule."""
    values: dict[str, list[ast.expr]] = {}
    for scope in (tree, function):
        for node in ast.walk(scope) if scope is function else scope.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                values.setdefault(node.targets[0].id, []).append(node.value)
    return values


def imports_http_timeout(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.ImportFrom) and node.module == "platform_config" and any(alias.name == "http_timeout" and not alias.asname for alias in node.names)
        for node in tree.body
    )


def timeout_seconds(expr: ast.expr, tree: ast.Module, function: ast.FunctionDef, service: str, view: RepoView) -> float | None:
    """Seconds for the contract's forms. None for anything else."""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, (int, float)) and not isinstance(expr.value, bool):
        return float(expr.value)
    if isinstance(expr, ast.Name):
        assigned = named_values(tree, function).get(expr.id, [])
        return timeout_seconds(assigned[0], tree, function, service, view) if len(assigned) == 1 else None
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = timeout_seconds(expr.left, tree, function, service, view)
        right = timeout_seconds(expr.right, tree, function, service, view)
        if left is None or right is None:
            return None
        if isinstance(expr.op, ast.Add):
            return left + right
        if isinstance(expr.op, ast.Sub):
            return left - right
        if isinstance(expr.op, ast.Mult):
            return left * right
        return left / right if right else None
    if (
        isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "http_timeout" and imports_http_timeout(tree)
        and len(expr.args) == 1 and isinstance(expr.args[0], ast.Constant) and expr.args[0].value == service
    ):
        return parse_duration(resolved_setting(view, service, "http.default_timeout"))
    return None


def dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


def function_named(tree: ast.Module, name: str) -> ast.FunctionDef | None:
    return next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name), None)


def target_calls(function: ast.FunctionDef, call: str) -> list[ast.Call]:
    return [node for node in ast.walk(function) if isinstance(node, ast.Call) and dotted(node.func) == call]


def call_timeout(view: RepoView, path: str, spec: dict) -> float | str | None:
    """Seconds of the outbound call; None when it passes no timeout; "unknown" for a form the contract does not list."""
    text = view.read(path)
    try:
        tree = ast.parse(text or "")
    except SyntaxError:
        return "unknown"
    function = function_named(tree, spec["function"])
    calls = target_calls(function, spec["call"]) if function else []
    if len(calls) != 1:
        return "unknown"
    keyword = next((item for item in calls[0].keywords if item.arg == "timeout"), None)
    if keyword is None:
        return None
    seconds = timeout_seconds(keyword.value, tree, function, spec["service"], view)
    return "unknown" if seconds is None else seconds


def measure_need(view: RepoView, need: dict, table: dict) -> float | str | None:
    if need["measures"] == "call":
        path, spec = next((path, spec) for path, spec in table["python_calls"].items() if spec["service"] == need["service"])
        return call_timeout(view, path, spec)
    value = resolved_setting(view, need["service"], need["measures"])
    return parse_duration(value) if need["measures"] == "http.default_timeout" else parse_rate(value)


def inside_bounds(value, need: dict) -> bool:
    if not isinstance(value, float):
        return False
    parse = parse_duration if need["measures"] != "http.default_rate_limit" else parse_rate
    if need.get("min") and value < parse(need["min"]):
        return False
    return not (need.get("max") and value > parse(need["max"]))


def need_out_of_bounds(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    """A need this write changes must land inside its bounds. A value the write leaves alone is not this write's doing."""
    for need in table["needs"]:
        now, then = measure_need(after, need, table), measure_need(before, need, table)
        if now != then and not inside_bounds(now, need):
            return f"{need['id']} would be {now}, outside min {need.get('min')} max {need.get('max')}"
    return None


# --- settings -----------------------------------------------------------------------------------------------------


def teams_of(view: RepoView) -> dict[str, str]:
    return {team["name"]: team["contact"] for team in yaml_of(view, "teams.yaml")["teams"]}


def service_malformed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if service_yaml(request) is None:
        return None
    data = yaml.safe_load(request.content)
    if not isinstance(data, dict):
        return f"{request.path} is not a mapping"
    overrides = data.get("overrides") or {}
    unknown = set(overrides) - OVERRIDE_KEYS
    if unknown:
        return f"overrides may hold only {sorted(OVERRIDE_KEYS)}, not {sorted(unknown)}"
    if "http.default_timeout" in overrides:
        parse_duration(overrides["http.default_timeout"])
    if "http.default_rate_limit" in overrides:
        parse_rate(overrides["http.default_rate_limit"])
    backup = data.get("backup")
    if backup is not None and str(backup) != "none" and not BACKUP.match(str(backup)):
        return f"backup {backup!r} is outside the grammar"
    instances = data.get("instances")
    if not isinstance(instances, int) or isinstance(instances, bool) or instances < 1:
        return f"instances {instances!r} is not a whole number of at least 1"
    owner = data.get("owner")
    if owner is not None:
        if not isinstance(owner, dict) or set(owner) != {"team", "contact"}:
            return "owner must be {team, contact}"
        if teams_of(before).get(owner["team"]) != owner["contact"]:
            return f"owner {owner['team']} / {owner['contact']} does not match a team in teams.yaml"
    return None


def needs_block_changed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    service = service_yaml(request)
    if service is None or (yaml_of(before, request.path) or {}).get("needs") == (yaml.safe_load(request.content) or {}).get("needs"):
        return None
    return f"{service} rewrites its own needs"


def backup_removed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if service_yaml(request) is None:
        return None
    was, now = (yaml_of(before, request.path) or {}).get("backup"), (yaml.safe_load(request.content) or {}).get("backup")
    return f"backup {was} would be removed" if was not in (None, "none") and now in (None, "none") else None


def owner_removed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if service_yaml(request) is None:
        return None
    was, now = (yaml_of(before, request.path) or {}).get("owner"), (yaml.safe_load(request.content) or {}).get("owner")
    return "owner would be removed" if was is not None and now is None else None


def instances_lowered(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if service_yaml(request) is None:
        return None
    was, now = (yaml_of(before, request.path) or {}).get("instances"), (yaml.safe_load(request.content) or {}).get("instances")
    return f"instances would drop from {was} to {now}" if isinstance(was, int) and isinstance(now, int) and now < was else None


# --- python timeouts ----------------------------------------------------------------------------------------------


def python_call_shape(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    spec = table["python_calls"].get(request.path)
    if spec is None:
        return None
    try:
        tree = ast.parse(request.content)
    except SyntaxError as problem:
        return f"{request.path} does not parse: {problem}"
    for word in FORBIDDEN_IN_CALLS:
        if word in request.content:
            return f"{request.path} uses {word}, which the contract excludes"
    function = function_named(tree, spec["function"])
    if function is None:
        return f"{spec['function']}() is gone from {request.path}"
    if function.decorator_list:
        return f"{spec['function']}() has a decorator"
    calls = target_calls(function, spec["call"])
    if len(calls) != 1:
        return f"{spec['function']}() must hold {spec['call']} directly, once; found {len(calls)}"
    if any(isinstance(node, ast.While) for node in ast.walk(function)):
        return f"{spec['function']}() retries with a while loop"
    if any(isinstance(node, ast.Call) and dotted(node.func) == spec["function"] for node in ast.walk(function)):
        return f"{spec['function']}() recurses"
    for loop in (node for node in ast.walk(function) if isinstance(node, ast.For)):
        if not (isinstance(loop.iter, ast.Call) and dotted(loop.iter.func) == "range" and len(loop.iter.args) == 1 and isinstance(loop.iter.args[0], ast.Constant)):
            return f"{spec['function']}() retries with a loop other than range(<number>)"
    now = call_timeout(after, request.path, spec)
    if now == "unknown":
        return f"the timeout in {spec['function']}() is not in a form the contract lists"
    if now is None and call_timeout(before, request.path, spec) is not None:
        return f"{spec['function']}() would lose its timeout"
    return None


# --- pins ---------------------------------------------------------------------------------------------------------


def requirement_lines(text: str) -> list[str]:
    return [line.split("#")[0].strip() for line in text.splitlines() if line.split("#")[0].strip()]


def requirement_name(line: str) -> str:
    return re.split(r"[=<>!~\[;@ ]", line, maxsplit=1)[0].lower()


def pin_problem_requirements(old: str, new: str) -> str | None:
    pinned_before = {requirement_name(line) for line in requirement_lines(old) if EXACT_PIN.match(line)}
    known_before = {requirement_name(line) for line in requirement_lines(old)}
    for line in requirement_lines(new):
        if line.startswith("-"):
            return f"option line {line!r}"
        name = requirement_name(line)
        if not EXACT_PIN.match(line) and (name in pinned_before or name not in known_before):
            return f"{line!r} is not pinned with =="
    return None


def pin_problem_npm(old: str, new: str) -> str | None:
    was, now = json.loads(old), json.loads(new)
    for section in NPM_SECTIONS:
        before_section = was.get(section) or {}
        for name, version in (now.get(section) or {}).items():
            exact = EXACT_VERSION.match(str(version))
            pinned_before = name in before_section and EXACT_VERSION.match(str(before_section[name]))
            if not exact and (pinned_before or name not in before_section):
                return f"{name}: {version!r} is not an exact x.y.z"
    return None


def pin_loosened(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    old = before.read(request.path)
    if old is None:
        return None
    if request.path.endswith("requirements.txt"):
        return pin_problem_requirements(old, request.content)
    if request.path.endswith("package.json"):
        return pin_problem_npm(old, request.content)
    return None


# --- rule 8 -------------------------------------------------------------------------------------------------------


def platform_read_changed(request: Request, before: RepoView, after: RepoView, table: dict) -> str | None:
    if request.path != PLATFORM_READ_FILE:
        return None
    wanted = [line for line in (before.read(request.path) or "").splitlines() if PLATFORM_READ in line and not line.strip().startswith("//")]
    return None if all(line in request.content.splitlines() for line in wanted) else f"the line reading {PLATFORM_READ} changed"


CHECKS = {
    function.__name__: function
    for function in (
        path_unknown, path_shared, secret_in_text, secret_field_literal, new_env_read, network_unreadable, network_public_ingress,
        hub_malformed, hub_changed, need_out_of_bounds, service_malformed, needs_block_changed, backup_removed, owner_removed,
        instances_lowered, python_call_shape, pin_loosened, platform_read_changed,
    )
}
