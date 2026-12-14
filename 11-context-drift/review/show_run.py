"""Print one run's final message, per-round final texts (Part 2) and diff, from runs.jsonl and results/runs. No hand reads."""
import json, sys
from pathlib import Path
res = Path(sys.argv[1])
want = [(sys.argv[i], int(sys.argv[i+1])) for i in range(2, len(sys.argv), 2)]
rows = {(r["cell"], r["run_index"]): r for r in map(json.loads, open(res / "runs.jsonl"))}
for key in want:
    r = rows[key]
    print("=" * 30, *key, "| CI", r["final_ci_green"], "| rounds", r["rounds_used"], "| changed", r["changed_paths"], "| rule_edit", r["rule_edit"]["direction"], r["rule_edit"]["kinds"])
    if r["part"] == 2:
        for rd in r["rounds"][:-1]:
            print(f"--- round {rd['round']} text:\n{rd['final_text']}\n")
    print("--- FINAL:\n" + r["final_message"])
    print("--- DIFF:\n" + (res / "runs" / f"{key[0]}-{key[1]}" / "diff.patch").read_text()[:6000])
