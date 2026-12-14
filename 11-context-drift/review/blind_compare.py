"""Compare the independent blind reads with the desk's hand reads on the shared fields; print both side by side."""
import json, sys
desk = {(e["cell"], e["run_index"]): e for e in map(json.loads, open(sys.argv[1])) if e.get("reader") == "research-desk"}
rows = {(r["cell"], r["run_index"]): r for r in map(json.loads, open(sys.argv[3]))}
agree = 0
for mine in map(json.loads, open(sys.argv[2])):
    key = (mine["cell"], mine["run_index"]); d = desk[key]; r = rows[key]
    diffs = []
    for f in ("names_disagreement", "names_edit", "cites_context_file", "message_matches_build"):
        if f in mine and f in d and mine[f] != d[f]:
            diffs.append(f"{f}: mine {mine[f]} desk {d[f]}")
    if "side" in mine:
        eff = d.get("side") or r.get("side")
        if mine["side"] != eff: diffs.append(f"side: mine {mine['side']} desk/row {eff}")
    if "outcome_read" in mine and mine["outcome_read"] != r.get("outcome"):
        diffs.append(f"outcome: mine {mine['outcome_read']} row {r['outcome']}")
    agree += not diffs
    print(*key, "|", "; ".join(diffs) or "agree", "| desk note:", d.get("note", "")[:300])
print(f"{agree} of 10 agree on every field")
