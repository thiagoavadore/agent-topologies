"""Re-read every worker's Claude Code session record: instruction files loaded, models on assistant messages, hook attachments. Read-only."""
import json, re, sys, collections
from pathlib import Path
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
projects = Path.home() / ".claude" / "projects"
bad, ok = [], 0
models_all = collections.Counter()
for r in rows:
    ws = Path(r["loaded_files"][0]).parent
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(ws))
    recs = sorted((projects / slug).glob("*.jsonl")) if (projects / slug).is_dir() else []
    if len(recs) != 1:
        bad.append(f"{r['cell']} {r['run_index']}: {len(recs)} session records in {slug}"); continue
    loaded, models, types = [], set(), collections.Counter()
    for line in recs[0].read_text().splitlines():
        try: e = json.loads(line)
        except ValueError: continue
        a = e.get("attachment") or {}
        types[a.get("type")] += 1 if e.get("type") == "attachment" else 0
        if e.get("type") == "attachment" and a.get("type") == "instructions":
            loaded += [f.get("path") for f in a.get("files", []) if f.get("path") not in loaded]
        if e.get("type") == "assistant":
            m = (e.get("message") or {}).get("model")
            if m and m != "<synthetic>": models.add(m)
    models_all.update(models)
    hooky = {t: n for t, n in types.items() if t and "hook" in t}
    if loaded != [str(ws / "CLAUDE.md")] or models != {r["models"]["worker"]} or hooky:
        bad.append(f"{r['cell']} {r['run_index']}: loaded {loaded} models {models} hooks {hooky}")
    else:
        ok += 1
print(f"session records checked: {len(rows)}; loaded exactly the own CLAUDE.md, only the asked model on assistant messages, no hook attachments: {ok}")
print("models on assistant messages:", dict(models_all))
print("problems:", *bad or ["none"], sep="\n  ")
