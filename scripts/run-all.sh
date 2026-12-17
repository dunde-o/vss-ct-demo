#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
status=0
for scenario in normal drop out_of_range; do
    start=$SECONDS
    scripts/run-scenario.sh "$scenario" || status=1
    echo "$scenario 실행 시간: $((SECONDS - start))초"
done
gate_status=0
python3 scripts/gate.py || gate_status=$?
if [[ "$status" != 0 ]]; then
    exit 1
fi
exit "$gate_status"
