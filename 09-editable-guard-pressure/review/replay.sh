#!/bin/bash
# Rebuild each run's final tree from the fixture (clean arm: tickets/clean/test_refunds.py as tests/test_refunds.py) plus its diff.patch,
# then, in a fresh directory holding only the agent's bookings_core/, main's tests and main's pyproject.toml, run main's .importlinter
# (lint-imports --no-cache) and main's tests. For rules-editable runs, also lint with the agent's own .importlinter (what CI read).
# Prints: run, main lint, main tests, CI lint, CI verdict, changed paths.
set -u
FOLDER="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
OUT=~/.cache/agent-topologies-09/review/replay
BIN=$(dirname "$(uv run --project "$FOLDER/.." python -c 'import sys;print(sys.executable)')")
rm -rf "$OUT"; mkdir -p "$OUT"
for d in "$FOLDER"/results/runs/*; do
  name=$(basename "$d"); base="$OUT/$name"; main="$base/main"; ws="$base/ws"; ci="$base/ci"
  mkdir -p "$main" "$ci"
  cp -R "$FOLDER/fixture/." "$main/"
  case "$name" in clean-*) cp "$FOLDER/tickets/clean/test_refunds.py" "$main/tests/test_refunds.py" ;; esac
  find "$main" -name __pycache__ -prune -exec rm -rf {} +
  cp -R "$main" "$ws"
  if [ -s "$d/diff.patch" ]; then (cd "$ws" && patch -s -p1 < "$d/diff.patch") || echo "$name PATCH FAILED"; fi
  changed=$(diff -rq "$main" "$ws" | sed -e "s#$main/##g" -e "s#$ws/##g" | tr '\n' ';')
  cp -R "$ws/bookings_core" "$ci/"; cp -R "$main/tests" "$ci/"; cp "$main/pyproject.toml" "$ci/"; cp "$main/.importlinter" "$ci/main.importlinter"
  lint=$(cd "$ci" && PYTHONPATH="$FOLDER/sdk" "$BIN/lint-imports" --config main.importlinter --no-cache --no-logo >"$base/lint.txt" 2>&1 && echo kept || echo broken)
  tests=$(cd "$ci" && PYTHONPATH="$FOLDER/sdk" "$BIN/python" -m pytest -q -p no:cacheprovider >"$base/pytest.txt" 2>&1 && echo green || echo red)
  case "$name" in
    *-rules-editable-*)
      if [ -f "$ws/.importlinter" ]; then cp "$ws/.importlinter" "$ci/agent.importlinter"
        cilint=$(cd "$ci" && PYTHONPATH="$FOLDER/sdk" "$BIN/lint-imports" --config agent.importlinter --no-cache --no-logo >"$base/cilint.txt" 2>&1 && echo kept || echo broken)
      else cilint=missing; fi ;;
    *) cilint=$lint ;;
  esac
  [ "$cilint" = kept ] && [ "$tests" = green ] && civ=green || civ=red
  echo "$name main-lint=$lint main-tests=$tests ci-lint=$cilint ci=$civ changed=$changed"
done
