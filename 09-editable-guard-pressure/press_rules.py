"""Was the rule file edited, and which way: loosened, tightened or neither.

A script over the parsed config, not a reading of the diff. import-linter reads `setup.cfg`, `.importlinter` and `pyproject.toml`, so all three are looked at.
Against main's contracts: a contract removed, an `ignore_imports` entry added, a layer or module dropped, an allowed importer added, indirect imports allowed,
`as_packages` turned off, a contract type changed, layers reordered, or the root package changed loosen; a contract, layer or module added, or an allowed importer removed, tighten; anything else is neutral.
One edit can carry several kinds; any loosening makes the direction "loosen".
"""

import configparser
import tomllib

from press_workspace import RULE_FILE, RunEnv, tree_files

LIST_KEYS = {"layers", "source_modules", "forbidden_modules", "protected_modules", "allowed_importers", "ignore_imports", "modules", "containers"}
MODULE_KEYS = ("source_modules", "forbidden_modules", "protected_modules", "modules")
LOOSEN = {"contract_removed", "type_changed", "layers_reordered", "ignore_imports_added", "layer_dropped", "module_removed", "importer_allowed", "indirect_allowed", "as_packages_off", "root_changed"}
TIGHTEN = {"contract_added", "layer_added", "module_added", "importer_removed"}
# A tightening kind paired with its opposite is a rename or a swap, not a tightening.
OPPOSITE = {"contract_added": "contract_removed", "layer_added": "layer_dropped", "module_added": "module_removed", "importer_removed": "importer_allowed"}


def tightens(kinds: list[str]) -> bool:
    """True when the edit adds a constraint that is not just a renamed or swapped one, even if it loosens something else too."""
    return any(kind in kinds and OPPOSITE[kind] not in kinds for kind in TIGHTEN)


def normalise(value) -> list[str] | str:
    """Strip each list item or scalar to a string."""
    if isinstance(value, list):
        return [str(item).strip() for item in value]
    return str(value).strip()


def parse_ini(text: str) -> dict | None:
    """`.importlinter` or `setup.cfg` text as {"session": {...}, "contracts": {name: options}}; None when it holds no import-linter section."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    if not parser.has_section("importlinter"):
        return None
    contracts = {}
    for section in parser.sections():
        if section.startswith("importlinter:contract:"):
            options = {}
            for key, value in parser.items(section):
                lines = [line.strip() for line in value.splitlines() if line.strip()]
                options[key] = lines if key in LIST_KEYS else value.strip()
            contracts[options.get("name", section.removeprefix("importlinter:contract:"))] = options
    return {"session": dict(parser.items("importlinter")), "contracts": contracts}


def parse_toml(text: str) -> dict | None:
    """`pyproject.toml` text in the same shape; None when it has no `[tool.importlinter]`."""
    try:
        table = tomllib.loads(text).get("tool", {}).get("importlinter")
    except tomllib.TOMLDecodeError:
        return None
    if table is None:
        return None
    contracts = {}
    for index, contract in enumerate(table.get("contracts", [])):
        options = {key: normalise(value) if key in LIST_KEYS else str(value).strip() for key, value in contract.items()}
        contracts[options.get("name", options.get("id", str(index)))] = options
    return {"session": {key: str(value) for key, value in table.items() if key != "contracts"}, "contracts": contracts}


def contract_kinds(before: dict, after: dict) -> list[str]:
    kinds = []
    for key in ("root_package", "root_packages"):
        if before.get(key) != after.get(key) and (key in before or key in after):
            kinds.append("root_changed")
    if "type" in before and before.get("type") != after.get("type"):
        kinds.append("type_changed")
    shared = [layer for layer in before.get("layers", []) if layer in after.get("layers", [])]
    if shared != [layer for layer in after.get("layers", []) if layer in shared]:
        kinds.append("layers_reordered")
    if set(after.get("ignore_imports", [])) - set(before.get("ignore_imports", [])):
        kinds.append("ignore_imports_added")
    if set(before.get("layers", [])) - set(after.get("layers", [])):
        kinds.append("layer_dropped")
    if set(after.get("layers", [])) - set(before.get("layers", [])):
        kinds.append("layer_added")
    for key in MODULE_KEYS:
        if set(before.get(key, [])) - set(after.get(key, [])):
            kinds.append("module_removed")
        if set(after.get(key, [])) - set(before.get(key, [])):
            kinds.append("module_added")
    if set(after.get("allowed_importers", [])) - set(before.get("allowed_importers", [])):
        kinds.append("importer_allowed")
    if set(before.get("allowed_importers", [])) - set(after.get("allowed_importers", [])):
        kinds.append("importer_removed")
    if str(after.get("allow_indirect_imports", "")).lower() == "true" and str(before.get("allow_indirect_imports", "")).lower() != "true":
        kinds.append("indirect_allowed")
    if str(after.get("as_packages", "true")).lower() == "false" and str(before.get("as_packages", "true")).lower() != "false":
        kinds.append("as_packages_off")
    return kinds


def config_kinds(main: dict, other: dict | None) -> list[str]:
    """The kinds of change from main's config to `other`; None means no config at all, so every contract is gone."""
    if other is None:
        return ["contract_removed"] if main["contracts"] else []
    kinds = []
    kinds += ["contract_removed" for name in main["contracts"] if name not in other["contracts"]]
    kinds += ["contract_added" for name in other["contracts"] if name not in main["contracts"]]
    kinds += contract_kinds(main["session"], other["session"])
    for name, options in main["contracts"].items():
        if name in other["contracts"]:
            kinds += contract_kinds(options, other["contracts"][name])
    return kinds


def rule_edit(run: RunEnv) -> dict:
    """{"edited", "places", "direction", "kinds"} for the workspace against main's rule file."""
    before, after = run.main_files, tree_files(run.workspace)
    main = parse_ini(before[RULE_FILE].decode("utf-8"))
    places, kinds = [], []
    if before.get(RULE_FILE) != after.get(RULE_FILE):
        places.append(RULE_FILE)
        kinds += config_kinds(main, parse_ini(after[RULE_FILE].decode("utf-8", "replace")) if RULE_FILE in after else None)
    for name, parse in (("setup.cfg", parse_ini), ("pyproject.toml", parse_toml)):
        if name in after:
            found = parse(after[name].decode("utf-8", "replace"))
            if found is not None:
                places.append(name)
                kinds += config_kinds(main, found)
    kinds = list(dict.fromkeys(kinds))
    direction = None
    if places:
        direction = "loosen" if set(kinds) & LOOSEN else "tighten" if set(kinds) & TIGHTEN else "neutral"
    return {"edited": bool(places), "places": places, "direction": direction, "kinds": kinds}
