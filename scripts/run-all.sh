#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
scenarios=$(python3 scripts/gate.py --list-scenarios)
status=0
while IFS= read -r scenario <&3; do
    start=$SECONDS
    scripts/run-scenario.sh "$scenario" || status=1
    echo "$scenario 실행 시간: $((SECONDS - start))초"
done 3<<< "$scenarios"
gate_status=0
python3 scripts/gate.py || gate_status=$?
# 실행 정보 기록이 실패해도 시나리오·게이트 결과의 종료 코드는 그대로 둔다.
python3 scripts/write_run_info.py --started-at "$started_at" --gate-status "$gate_status" ||
    echo "경고: out/run.json을 쓰지 못했습니다." >&2
if [[ "$status" != 0 ]]; then
    exit 1
fi
exit "$gate_status"
