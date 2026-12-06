#!/usr/bin/env bash
set -euo pipefail
if [ "$#" -ne 2 ]; then
  echo 'usage: bash run_known_regression.sh FINAL_CANDIDATE_ROOT BASELINE_ROOT' >&2
  exit 64
fi
cd /workspace/scratch/74ef6df24410/workflow-b3-regression-private
exec env PYTHONDONTWRITEBYTECODE=1 python3 assets/harness.py run \
  --subject-a "$1" --subject-b "$2" \
  > run.console.log 2> run.console.stderr
