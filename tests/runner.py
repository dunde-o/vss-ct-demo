"""Zenoh 신호를 구독하고 판정과 표본을 시나리오별 파일로 쓴다."""

import json
import logging
import os
import time
from pathlib import Path

import zenoh

from judge import INVALID_JSON, build_report, is_finite_number
from mapping import load_definitions, load_scenarios

READY_FILE = Path("/tmp/ready")
SIGNALS_LIMIT_BYTES = 200_000
RECORDING_SECONDS = 60
TIMEOUT_MARGIN_SECONDS = 30


def _reject_constant(token):
    raise ValueError(f"JSON에 없는 숫자 표기: {token}")


def _payload(sample):
    return json.loads(sample.payload.to_bytes(), parse_constant=_reject_constant)


def receive(signals, control, speed):
    messages = []
    end = None
    deadline = time.monotonic() + RECORDING_SECONDS / speed + TIMEOUT_MARGIN_SECONDS
    READY_FILE.touch()
    while time.monotonic() < deadline:
        if end is None and (event := control.try_recv()) is not None:
            end = _payload(event)
            if (
                not isinstance(end, dict)
                or not isinstance(end.get("published"), dict)
                or not is_finite_number(end.get("last_ts"))
                or (end.get("first_ts") is not None and not is_finite_number(end["first_ts"]))
            ):
                raise ValueError("종료 표식의 시각 또는 발행 개수 형식이 잘못됐습니다.")
            deadline = time.monotonic() + 1

        sample = signals.try_recv()
        if sample is None:
            time.sleep(0.005)
            continue
        try:
            payload = _payload(sample)
        except (ValueError, RecursionError):
            payload = INVALID_JSON
        messages.append((str(sample.key_expr), payload))
    return messages, end


def _write_signals(path, signals):
    # ponytail: 표본과 인코딩을 메모리에 둔다. 더 큰 기록에는 스트리밍 인코딩을 쓴다.
    stride = 1
    while True:
        compact = {}
        for name, samples in signals.items():
            count = (len(samples) + stride - 1) // stride
            if count <= 1:
                compact[name] = samples[:count]
            else:
                compact[name] = [
                    samples[index * (len(samples) - 1) // (count - 1)]
                    for index in range(count)
                ]
        data = json.dumps(compact, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        encoded = data.encode("utf-8")
        if len(encoded) <= SIGNALS_LIMIT_BYTES:
            path.write_bytes(encoded)
            return
        if all(len(samples) <= 1 for samples in compact.values()):
            raise ValueError("신호별 최소 표본을 담아도 signals.json 크기 제한을 초과합니다.")
        stride *= 2


def main():
    scenario = os.environ.get("SCENARIO", "normal")
    if scenario not in load_scenarios():
        raise SystemExit(f"알 수 없는 SCENARIO: {scenario}")
    speed = float(os.environ.get("SPEED", "10"))
    if not is_finite_number(speed) or speed <= 0:
        raise SystemExit("SPEED는 유한한 양수여야 합니다.")
    definitions = load_definitions()
    project_ranges = json.loads(Path("expectations.json").read_text(encoding="utf-8"))["signals"]
    endpoint = os.environ.get("ZENOH_CONNECT", "tcp/zenohd:7447")
    config = zenoh.Config.from_json5(json.dumps({
        "mode": "client",
        "connect": {"endpoints": [endpoint], "timeout_ms": 10000},
    }))
    READY_FILE.unlink(missing_ok=True)
    with zenoh.open(config) as session:
        signals = session.declare_subscriber("Vehicle/**")
        control = session.declare_subscriber("ct/control/end")
        messages, end = receive(signals, control, speed)

    report, grouped = build_report(scenario, messages, end, definitions, project_ranges)
    output = Path("/out") / scenario
    output.mkdir(parents=True, exist_ok=True)
    _write_signals(output / "signals.json", grouped)
    (output / "report.json").write_text(
        f"{json.dumps(report, ensure_ascii=False, indent=2)}\n", encoding="utf-8"
    )
    logging.info("판정 완료: %s", {check["name"]: check["verdict"] for check in report["checks"]})


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    main()
