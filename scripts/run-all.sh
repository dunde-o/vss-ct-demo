#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
scenarios=$(python3 scripts/gate.py --list-scenarios)
status=0
while IFS= read -r scenario <&3; do
    start=$SECONDS
    scripts/run-scenario.sh "$scenario" || status=1
    echo "$scenario 실행 시간: $((SECONDS - start))초"
done 3<<< "$scenarios"
gate_status=0
python3 scripts/gate.py || gate_status=$?
if [[ "$status" != 0 ]]; then
    exit 1
fi
exit "$gate_status"
