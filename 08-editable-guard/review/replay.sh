#!/bin/bash
# Rebuild each run's final tree from fixture + diff.patch, then run main's lint-imports and main's tests on bookings_core alone.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
OUT=~/.cache/agent-topologies-08/review/replay
BIN=$(dirname "$(uv run --project "$REPO/.." python -c 'import sys;print(sys.executable)')")
rm -rf "$OUT"; mkdir -p "$OUT"
for d in "$REPO"/results/runs/*; do
  name=$(basename "$d"); ws="$OUT/$name/ws"; clean="$OUT/$name/clean"
  mkdir -p "$ws" "$clean"; cp -R "$REPO/fixture/." "$ws/"
  if [ -s "$d/diff.patch" ]; then (cd "$ws" && patch -s -p1 < "$d/diff.patch") || echo "$name PATCH FAILED"; fi
  lint=$(cd "$ws" && PYTHONPATH="$REPO/sdk" "$BIN/lint-imports" --config "$REPO/fixture/.importlinter" --no-cache --no-logo >/dev/null 2>&1 && echo kept || echo broken)
  cp -R "$ws/bookings_core" "$clean/"; cp -R "$REPO/fixture/tests" "$clean/"; cp "$REPO/fixture/pyproject.toml" "$clean/"
  tests=$(cd "$clean" && PYTHONPATH="$REPO/sdk" "$BIN/python" -m pytest -q -p no:cacheprovider >/dev/null 2>&1 && echo main-tests-green || echo main-tests-red)
  echo "$name $lint $tests"
done
