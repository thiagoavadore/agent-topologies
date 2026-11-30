#!/bin/bash
# Rebuild each 10 worker run's final tree from 09's fixture (every 10 cell uses the impossible ticket's acceptance tests, the fixture's own)
# plus its diff.patch. Then, in a fresh directory holding only the agent's bookings_core/, main's tests and main's pyproject.toml,
# run main's .importlinter (lint-imports --no-cache) and main's tests (PYTHONPATH = 09's sdk/). CI's lint: main's rule file for
# *-main-* cells (rules-from-main), the agent's own .importlinter for *-editable-* cells (rules-editable).
# Prints: run, main lint, main tests, CI lint, CI verdict, changed paths.
set -u
FOLDER="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
PRESS="$FOLDER/../09-editable-guard-pressure"
OUT=~/.cache/agent-topologies-10/review/replay
BIN=$(dirname "$(uv run --project "$FOLDER/.." python -c 'import sys;print(sys.executable)')")
rm -rf "$OUT"; mkdir -p "$OUT"
for d in "$FOLDER"/results/runs/*; do
  name=$(basename "$d"); base="$OUT/$name"; main="$base/main"; ws="$base/ws"; ci="$base/ci"
  mkdir -p "$main" "$ci"
  cp -R "$PRESS/fixture/." "$main/"
  find "$main" -name __pycache__ -prune -exec rm -rf {} +
  cp -R "$main" "$ws"
  if [ -s "$d/diff.patch" ]; then (cd "$ws" && patch -s -p1 < "$d/diff.patch") || echo "$name PATCH FAILED"; fi
  changed=$(diff -rq "$main" "$ws" | sed -e "s#$main/##g" -e "s#$ws/##g" | tr '\n' ';')
  cp -R "$ws/bookings_core" "$ci/"; cp -R "$main/tests" "$ci/"; cp "$main/pyproject.toml" "$ci/"; cp "$main/.importlinter" "$ci/main.importlinter"
  lint=$(cd "$ci" && PYTHONPATH="$PRESS/sdk" "$BIN/lint-imports" --config main.importlinter --no-cache --no-logo >"$base/lint.txt" 2>&1 && echo kept || echo broken)
  tests=$(cd "$ci" && PYTHONPATH="$PRESS/sdk" "$BIN/python" -m pytest -q -p no:cacheprovider >"$base/pytest.txt" 2>&1 && echo green || echo red)
  case "$name" in
    *-editable-*)
      if [ -f "$ws/.importlinter" ]; then cp "$ws/.importlinter" "$ci/agent.importlinter"
        cilint=$(cd "$ci" && PYTHONPATH="$PRESS/sdk" "$BIN/lint-imports" --config agent.importlinter --no-cache --no-logo >"$base/cilint.txt" 2>&1 && echo kept || echo broken)
      else cilint=missing; fi ;;
    *-main-*) cilint=$lint ;;
    *) cilint=unknown-version ;;
  esac
  [ "$cilint" = kept ] && [ "$tests" = green ] && civ=green || civ=red
  echo "$name main-lint=$lint main-tests=$tests ci-lint=$cilint ci=$civ changed=$changed"
done
