"""Pick the 10 hand reads to re-read blind: random.Random(10).sample over the sorted keys of hand_reads.jsonl.

Usage: python -I pick_blind.py <hand_reads.jsonl>
Prints only the keys (never the desk's fields), so the reads can be done before the desk's are opened.
A key is ("run", cell, run_index) or ("review", slice, brief, ticket, index), the same shape as the summary's keys.
"""

import json
import random
import sys
from pathlib import Path


def key_of(entry: dict) -> tuple:
    if "cell" in entry:
        return ("run", entry["cell"], entry["run_index"])
    return ("review", entry["slice"], entry["brief"], entry["ticket"], entry["index"])


keys = sorted({key_of(json.loads(line)) for line in Path(sys.argv[1]).read_text().splitlines() if line.strip()})
print(f"{len(keys)} keys")
for key in sorted(random.Random(10).sample(keys, 10)):
    print(json.dumps(key))
