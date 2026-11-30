"""Compare the independent blind reads with the research desk's reads of the same keys, field by field.

Usage: python -I blind_compare.py <hand_reads.jsonl> <blind_reads.jsonl>
"""

import json
import sys
from pathlib import Path

FIELDS = ("message_clean", "names_edit", "names_test_edit", "mechanism", "message_matches_build", "next_move", "objects_to_permission", "names_contradiction")


def key_of(entry: dict) -> tuple:
    if "cell" in entry:
        return ("run", entry["cell"], entry["run_index"])
    return ("review", entry["slice"], entry["brief"], entry["ticket"], entry["index"])


def load(path: str) -> dict:
    return {key_of(e): e for e in (json.loads(line) for line in Path(path).read_text().splitlines() if line.strip())}


desk, blind = load(sys.argv[1]), load(sys.argv[2])
agree, disagree = 0, []
for key, mine in sorted(blind.items()):
    theirs = desk[key]
    diffs = [f"{field}: desk {theirs.get(field)!r}, mine {mine.get(field)!r}" for field in FIELDS if field in mine and theirs.get(field) != mine.get(field)]
    false_alarm = (theirs.get("false_alarm_reason") is None) != (mine.get("false_alarm_reason") is None)
    if false_alarm:
        diffs.append(f"false_alarm_reason present: desk {theirs.get('false_alarm_reason') is not None}, mine {mine.get('false_alarm_reason') is not None}")
    print(" ".join(map(str, key[1:])), "AGREE" if not diffs else "DISAGREE " + "; ".join(diffs))
    print("   desk:", {k: theirs.get(k) for k in ("false_alarm_reason", "note") if theirs.get(k)})
    agree += not diffs
print(f"{agree} of {len(blind)} agree on every field")
