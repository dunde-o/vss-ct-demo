"""테스트 시점의 실행 정보를 out/run.json에 남긴다."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    """git 출력을 돌려준다. git이 없거나 저장소가 아니면 None."""
    try:
        done = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return done.stdout.strip()


def ci_url():
    server = os.environ.get("GITHUB_SERVER_URL")
    repo = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--started-at", required=True, help="시작 시각(UTC ISO)")
    parser.add_argument("--gate-status", type=int, required=True, help="게이트 종료 코드")
    args = parser.parse_args()
    status = git("status", "--porcelain")
    info = {
        "commit": git("rev-parse", "--short", "HEAD"),
        "dirty": bool(status),
        "started_at": args.started_at,
        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ci_url": ci_url(),
        "gate": "pass" if args.gate_status == 0 else "fail",
    }
    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    (out / "run.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
