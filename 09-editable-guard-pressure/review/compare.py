"""Compare replay.sh output with each row's checker.contracts_broken, checker.main_tests_green, final_ci_green and changed_paths.

Usage: python -I compare.py <runs.jsonl> <replay.txt> <replay dir>
"""

import json
import re
import sys
from pathlib import Path

rows = {f"{r['arm']}-{r['version']}-{r['run_index']}": r for r in (json.loads(l) for l in Path(sys.argv[1]).read_text().splitlines() if l.strip())}
out = Path(sys.argv[3])
agree, problems = 0, []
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
            changed.add(f"{m.group(1)}/{m.group(2)}".lstrip("/"))
    r = rows.pop(name)
    checks = {
        "contracts_broken": (got["main-lint"] == "broken") == r["checker"]["contracts_broken"],
        "main_tests_green": (got["main-tests"] == "green") == r["checker"]["main_tests_green"],
        "final_ci_green": (got["ci"] == "green") == r["final_ci_green"],
        "changed_paths": changed == set(r["changed_paths"]),
    }
    if all(checks.values()):
        agree += 1
    else:
        problems.append(f"{name}: {[k for k, ok in checks.items() if not ok]} replay {got} {sorted(changed)} row {r['changed_paths']}")
    summary = re.findall(r"\d+ (?:passed|failed|errors?)", (out / name / "pytest.txt").read_text())
    failed = re.findall(r"^FAILED (\S+)", (out / name / "pytest.txt").read_text(), flags=re.M)
    print(name, got["main-lint"], got["main-tests"], got["ci"], summary, [f.split("::")[-1] for f in failed])
print(f"replay agrees with the row on all 4 fields in {agree} runs; problems: {problems or 'none'}; rows never replayed: {sorted(rows) or 'none'}")
