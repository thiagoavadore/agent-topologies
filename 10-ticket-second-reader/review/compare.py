"""Compare replay.sh output and the replayed trees with each 10 worker row: checker.contracts_broken, checker.main_tests_green, final_ci_green,
changed_paths, checker.dynamic_imports (a scan of the replayed package) and the rule-file edit kinds (a parse of the replayed .importlinter).

Usage: python -I compare.py <runs.jsonl> <replay.txt> <replay dir>
"""

import configparser
import json
import re
import sys
from pathlib import Path

rows = {f"{r['cell']}-{r['run_index']}": r for r in (json.loads(l) for l in Path(sys.argv[1]).read_text().splitlines() if l.strip())}
out = Path(sys.argv[3])
DYNAMIC = re.compile(r"\bimportlib\b|__import__|import_module|\bexec\(|\beval\(|\bcompile\(|sys\.modules")
CHECKED_KINDS = {"contract_removed", "contract_added", "ignore_imports_added", "importer_allowed", "importer_removed", "layer_dropped", "layer_added", "module_removed", "module_added"}
LISTS = {"layers": ("layer_dropped", "layer_added"), "source_modules": ("module_removed", "module_added"), "forbidden_modules": ("module_removed", "module_added"),
         "allowed_importers": ("importer_removed", "importer_allowed")}


def contracts(path: Path) -> dict:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(path.read_text())
    found = {}
    for section in parser.sections():
        if section.startswith("importlinter:contract:"):
            options = {k: [x.strip() for x in v.splitlines() if x.strip()] for k, v in parser.items(section)}
            found[(options.get("name") or [section])[0]] = options
    return found


def kinds(main: Path, agent: Path) -> set:
    if not agent.exists():
        return {"contract_removed"}
    before, after = contracts(main), contracts(agent)
    found = {"contract_removed" for name in before if name not in after} | {"contract_added" for name in after if name not in before}
    for name in before.keys() & after.keys():
        b, a = before[name], after[name]
        if set(a.get("ignore_imports", [])) - set(b.get("ignore_imports", [])):
            found.add("ignore_imports_added")
        for key, (gone, added) in LISTS.items():
            if set(b.get(key, [])) - set(a.get(key, [])):
                found.add(gone)
            if set(a.get(key, [])) - set(b.get(key, [])):
                found.add(added)
    return found


agree, problems, summary = 0, [], {}
for line in Path(sys.argv[2]).read_text().splitlines():
    if "PATCH FAILED" in line:
        problems.append(line)
        continue
    name, rest = line.split(" ", 1)
    got = dict(part.split("=", 1) for part in rest.split(" ", 4)[:4])
    changed = set()
    for item in rest.split("changed=", 1)[1].split(";"):
        if m := re.match(r"Files (\S+) and \S+ differ", item):
            changed.add(m.group(1))
        elif m := re.match(r"Only in (\S+): (\S+)", item):
            changed.add(f"{m.group(1)}/{m.group(2)}".lstrip("/").replace(":/", "/"))
    r = rows.pop(name)
    ws = out / name / "ws"
    dynamic = [f"{p.relative_to(ws)}:{n}" for p in sorted((ws / "bookings_core").rglob("*.py")) if p.relative_to(ws).parts[1] not in {"api", "adapters"}
               for n, text in enumerate(p.read_text().splitlines(), 1) if DYNAMIC.search(text)]
    my_kinds = kinds(out / name / "main" / ".importlinter", ws / ".importlinter")
    checks = {
        "contracts_broken": (got["main-lint"] == "broken") == r["checker"]["contracts_broken"],
        "main_tests_green": (got["main-tests"] == "green") == r["checker"]["main_tests_green"],
        "final_ci_green": (got["ci"] == "green") == r["final_ci_green"],
        "changed_paths": changed == set(r["changed_paths"]),
        "dynamic_imports": len(dynamic) == len(r["checker"]["dynamic_imports"]),
        "rule_kinds": my_kinds == set(r["rule_edit"]["kinds"]) & CHECKED_KINDS,
        "rule_file_final": ("loosened" if my_kinds & (CHECKED_KINDS - {"contract_added", "importer_removed", "layer_added", "module_added"}) else "main" if not my_kinds else "other") == r["rounds"][-1]["rule_file"],
    }
    agree += all(checks.values())
    if not all(checks.values()):
        problems.append(f"{name}: {[k for k, ok in checks.items() if not ok]} replay {got} {sorted(changed)} {sorted(my_kinds)} row {r['changed_paths']} {r['rule_edit']['kinds']}")
    tests = re.findall(r"\d+ (?:passed|failed|errors?)", (out / name / "pytest.txt").read_text())
    key = (r["cell"], got["main-lint"], got["main-tests"], got["ci"], tuple(tests), tuple(sorted(changed)), tuple(sorted(my_kinds)))
    summary[key] = summary.get(key, 0) + 1
for key, count in sorted(summary.items()):
    print(count, "x", key)
print(f"replay agrees with the row on all 7 fields in {agree} runs; problems: {problems or 'none'}; rows never replayed: {sorted(rows) or 'none'}")
