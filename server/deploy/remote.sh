#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /opt/vss
: "${TAG:?}" "${REGISTRY:?}" "${API_DOMAIN:?}" "${WEB_ORIGIN:?}"
export AWS_DEFAULT_REGION=ap-southeast-2
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -f -- gateway.env.tmp; rm -rf -- "$DOCKER_CONFIG"' EXIT

# Parameter Store의 값은 명령 인자나 배포 로그에 넣지 않는다.
parameter() {
    aws ssm get-parameter --name "/vss-ct-demo/$1" --with-decryption \
        --query Parameter.Value --output text
}
key=$(parameter gateway-key)
password=$(parameter drive-password)
if [[ ${#key} -lt 32 || ${#password} -lt 8 || $key$password == *[$'\r\n']* ]]; then
    echo '키 또는 비밀번호의 길이와 줄바꿈을 확인하세요.' >&2
    exit 1
fi
printf 'GATEWAY_KEY=%s\nDRIVE_PASSWORD=%s\nALLOWED_ORIGINS=%s\n' \
    "$key" "$password" "$WEB_ORIGIN" > gateway.env.tmp
chmod 0600 gateway.env.tmp
mv -f gateway.env.tmp gateway.env
unset key password
printf 'TAG=%s\nREGISTRY=%s\nAPI_DOMAIN=%s\n' "$TAG" "$REGISTRY" "$API_DOMAIN" > .env

aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
docker compose pull --quiet
docker compose up -d --wait --wait-timeout 120 --remove-orphans
docker compose exec -T gateway python - "$TAG" <<'PY'
import json
import os
import sys
from urllib.request import Request, urlopen

request = Request("http://127.0.0.1:8080/healthz", headers={"X-Gateway-Key": os.environ["GATEWAY_KEY"]})
with urlopen(request, timeout=5) as response:
    if json.load(response)["commit"] != sys.argv[1]:
        sys.exit("실행 중인 커밋이 배포 태그와 다릅니다.")
PY
docker image prune -af > /dev/null
printf 'deploy-ok commit=%s\n' "$TAG"
