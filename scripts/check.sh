#!/usr/bin/env bash
# Local gate for Prophet. CI is not used (Actions billing blocked).
#   scripts/check.sh            offline tests (no model, no network)
#   scripts/check.sh --real     also runs the real TimesFM 3 tests (needs cached weights, Apple silicon)
# The console's node tests and typecheck run too (web/ needs its node_modules installed).
# After the tests, the corpus check re-runs the answer checks over every kept panel mission (data/panel_corpus) and fails
# when a verdict differs from tests/prophet_agent/corpus_expectations.json. It is skipped where no corpus exists.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=".venv/bin/python"
export PYTHONPATH=src
# OpenMP (sklearn's HistGradientBoosting, threadpoolctl) spin-waits by default. On a busy machine that turned a 1 s fit
# into minutes and stalled the run. PASSIVE only changes how idle threads wait; results are unchanged.
export OMP_WAIT_POLICY="${OMP_WAIT_POLICY:-PASSIVE}"
# Two OpenMP threads per process, the same as global_gbm's own threadpool limit. The default (one per core) across the
# xdist workers oversubscribed the machine and stalled the run.
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"

# Test files run four at a time when pytest-xdist is installed (a dev dependency); PROPHET_TEST_WORKERS=0 runs them in order.
SPREAD=()
if "$PY" -c "import xdist" 2>/dev/null; then SPREAD=(-n "${PROPHET_TEST_WORKERS:-4}" --dist loadfile); fi
"$PY" -m pytest -q -m "not timesfm" ${SPREAD[@]+"${SPREAD[@]}"}
(cd web && node --experimental-strip-types --test tests/*.test.ts && npm run --silent typecheck)
"$PY" -m prophet_agent.corpus_check

if [[ "${1:-}" == "--real" ]]; then
  "$PY" -m pytest -q -m timesfm
fi
