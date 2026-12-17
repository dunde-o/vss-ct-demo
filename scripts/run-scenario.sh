#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
scenarios=$(python3 scripts/gate.py --list-scenarios)
scenario=${1:-}
if [[ $# -ne 1 || ! "$scenario" =~ ^[a-z][a-z0-9_]*$ ]] ||
    ! grep -Fxq -- "$scenario" <<< "$scenarios"; then
    echo "사용법: $0 <시나리오>" >&2
    echo "시나리오: ${scenarios//$'\n'/|}" >&2
    exit 2
fi

if [[ -z "${DOCKER_CONTEXT:-}" ]] && docker context inspect colima-vss-demo >/dev/null 2>&1; then
    export DOCKER_CONTEXT=colima-vss-demo
fi
export COMPOSE_PROJECT_NAME=vss-ct-demo
export SCENARIO="$scenario"

remove_provider() {
    local provider_id
    provider_id=$(docker ps -aq --filter 'name=^/vss-provider$' \
        --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME" \
        --filter 'label=com.docker.compose.service=provider') || return 1
    if [[ -n "$provider_id" ]]; then
        docker rm -f "$provider_id"
    fi
}

cleanup() {
    local status=$?
    docker compose down || status=1
    remove_provider || status=1
    exit "$status"
}

trap cleanup EXIT
remove_provider
rm -rf -- "out/$scenario" && mkdir -p -- "out/$scenario" || exit 1
docker compose build tests
docker compose build provider
docker compose up -d --wait zenohd tests

provider_status=0
docker compose run --no-deps --name vss-provider -e "SCENARIO=$scenario" provider || provider_status=$?
tests_id=$(docker compose ps -a -q tests)
if [[ -z "$tests_id" ]]; then
    echo "tests 컨테이너를 찾지 못했습니다." >&2
    exit 1
fi
tests_status=$(docker wait "$tests_id")
python3 scripts/collect_containers.py "$scenario"
if [[ "$provider_status" != 0 || "$tests_status" != 0 ]]; then
    echo "$scenario: provider=$provider_status, tests=$tests_status" >&2
    exit 1
fi
echo "$scenario: provider=$provider_status, tests=$tests_status"
