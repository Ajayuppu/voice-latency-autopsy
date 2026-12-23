#!/usr/bin/env bash
# Generate the 20 caller WAV files, run Pipeline A and Pipeline B, and plot the results.
#
#   bash scripts/run_benchmark.sh                 # all 20 calls, both pipelines
#   LIMIT=2 bash scripts/run_benchmark.sh         # smoke test with 2 calls
#   PIPELINE=a bash scripts/run_benchmark.sh      # only Pipeline A (a | b | both)
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

PIPELINE="${PIPELINE:-both}"
LIMIT_ARGS=()
if [ -n "${LIMIT:-}" ]; then
  LIMIT_ARGS=(--limit "${LIMIT}")
fi

cd "${PROJECT_ROOT}"
[ -f .env ] || die ".env not found. Run scripts/deploy.sh first."
[ -d .venv ] || die ".venv not found. Run scripts/deploy.sh first."
# shellcheck disable=SC1091
source .venv/bin/activate

mkdir -p results audio

log "Step 1/3: Generating the 20 caller WAV files with Amazon Polly (cached after the first run)"
python -m src.generate_audio

log "Step 2/3: Running the benchmark (pipeline=${PIPELINE})"
set +e
python -m src.benchmark --pipeline "${PIPELINE}" "${LIMIT_ARGS[@]}"
BENCH_STATUS=$?
set -e
if [ "${BENCH_STATUS}" -ne 0 ]; then
  warn "Some calls failed. See results/benchmark_summary.json for the errors."
fi

log "Step 3/3: Plotting the latency breakdown"
python -m src.plot_results

log "Done. Outputs:"
ls -1 results
