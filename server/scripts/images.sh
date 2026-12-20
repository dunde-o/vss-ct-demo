#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
action=${1:-}
case "$action" in
    build|push) shift ;;
    *) echo "사용법: $0 {build|push} [provider|tests|gateway ...]" >&2; exit 2 ;;
esac
if [[ $# -eq 0 ]]; then
    set -- provider tests gateway
fi
for name in "$@"; do
    case "$name" in
        provider|tests|gateway) ;;
        *) echo "알 수 없는 이미지 이름: $name" >&2; exit 2 ;;
    esac
done
if [[ "$action" == push ]]; then
    status=$(git status --porcelain --untracked-files=normal)
    if [[ -n "$status" ]]; then
        echo "커밋되지 않은 변경이 있어 이미지 업로드를 중단합니다." >&2
        exit 1
    fi
fi

registry=${REGISTRY:?REGISTRY에 이미지 저장소 주소를 지정하세요.}
tag=${TAG:-$(git log -1 --format=%h --abbrev=12 HEAD)}

build_image() {
    local name=$1 image=$2 context=$1 dockerfile=$1/Dockerfile
    if [[ "$name" != gateway ]]; then
        context=.
    fi
    set -- -f "$dockerfile" -t "$image:$tag"
    if [[ ${ALSO_LATEST:-0} == 1 && "$tag" != latest ]]; then
        set -- "$@" -t "$image:latest"
    fi
    if [[ -n ${PLATFORM:-} ]]; then
        set -- "$@" --platform "$PLATFORM"
    fi
    docker build "$@" "$context"
}

push_image() {
    local ref=$1 output
    if output=$(docker push "$ref" 2>&1); then
        printf '%s\n' "$output"
    elif grep -Eiq 'unauthorized|denied|authentication required|authorization failed|insufficient[ _]scope|no basic auth credentials' <<< "$output"; then
        echo "레지스트리 인증에 실패했습니다. $registry 로그인과 업로드 권한을 확인해 주세요." >&2
        return 1
    else
        printf '%s\n' "$output" >&2
        return 1
    fi
}

for name in "$@"; do
    image="${registry%/}/vss-ct-$name"
    if [[ "$action" == build ]]; then
        build_image "$name" "$image"
    else
        push_image "$image:$tag"
        if [[ ${ALSO_LATEST:-0} == 1 && "$tag" != latest ]]; then
            push_image "$image:latest"
        fi
    fi
done
