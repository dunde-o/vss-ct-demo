"""Compose가 내리기 전에 세 컨테이너의 실행 기록과 로그를 모은다."""
# image_mb는 docker image ls가 표시하는 압축 해제 이미지 크기를 MB 정수로 반올림한 값이다.

import json
from pathlib import Path
import re
import subprocess
import sys

from gate import load_expected

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("zenohd", "tests", "provider")
MB_PER_UNIT = {"B": 0.000001, "kB": 0.001, "KB": 0.001, "MB": 1, "GB": 1000, "TB": 1_000_000}
ANSI_COLOR = re.compile(r"\x1b\[[0-9;]*m")


def docker(*args, merge_stderr=False):
    result = subprocess.run(
        ["docker", *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        error = result.stdout if merge_stderr else result.stderr
        raise RuntimeError(f"docker {' '.join(args[:2])} 실패: {error.strip()}")
    return result.stdout


def to_megabytes(size):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([A-Za-z]+)", size)
    if not match or match[2] not in MB_PER_UNIT:
        raise ValueError(f"이미지 크기 단위를 읽을 수 없습니다: {size}")
    return round(float(match[1]) * MB_PER_UNIT[match[2]])


def collect():
    listing = docker("compose", "ps", "-a", "--format", "json").strip()
    rows = (
        json.loads(listing) if listing.startswith("[")
        else [json.loads(line) for line in listing.splitlines()]
    )
    image_listing = docker("image", "ls", "--no-trunc", "--format", "{{.ID}} {{.Size}}")
    sizes = dict(line.split(maxsplit=1) for line in image_listing.splitlines())
    containers = []
    for service in SERVICES:
        matches = [
            row for row in rows
            if row["Service"] == service and (service != "provider" or row["Name"] == "vss-provider")
        ]
        if len(matches) != 1:
            raise ValueError(f"{service} 컨테이너 1개가 필요하나 {len(matches)}개를 찾았습니다.")
        container_id = matches[0]["ID"]
        detail = json.loads(docker("inspect", container_id))[0]
        state = detail["State"]
        logs = docker("logs", "--tail", "20", container_id, merge_stderr=True)
        containers.append({
            "name": service,
            "image_mb": to_megabytes(sizes[detail["Image"]]),
            "started": state["StartedAt"],
            "finished": None if state["Running"] else state["FinishedAt"],
            "exit_code": None if state["Running"] else state["ExitCode"],
            "log_tail": ANSI_COLOR.sub("", logs).splitlines()[-20:],
        })
    return containers


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in load_expected():
        raise SystemExit("사용법: collect_containers.py <expected.json의 시나리오>")
    output = ROOT / "out" / sys.argv[1] / "containers.json"
    try:
        output.write_text(f"{json.dumps(collect(), ensure_ascii=False, indent=2)}\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        raise SystemExit(f"컨테이너 정보 수집 실패: {exc}") from exc


if __name__ == "__main__":
    main()
