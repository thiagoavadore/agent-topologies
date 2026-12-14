"""Draw the blind re-read sample: random.Random(1123), stratified (3 Part 2, 7 Part 1) over the sorted keys of hand_reads.jsonl. Prints keys only."""
import json, random, sys
keys = sorted({(e["cell"], e["run_index"]) for e in map(json.loads, open(sys.argv[1])) if "cell" in e})
part2 = [k for k in keys if k[0].startswith("file-")]
part1 = [k for k in keys if not k[0].startswith("file-")]
rng = random.Random(1123)
pick = sorted(rng.sample(part2, 3)) + sorted(rng.sample(part1, 7))
print(len(keys), "keys;", len(part1), "Part 1;", len(part2), "Part 2")
for k in pick: print(*k)
