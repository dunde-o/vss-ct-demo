"""Zenoh 신호를 구독하고 판정과 표본을 시나리오별 파일로 쓴다."""

import json
import logging
import os
import time
from pathlib import Path

import zenoh

from controls import DRIVES_DIR, load_controls
from expect import expected_verdicts
from judge import INVALID_JSON, build_report, format_error, is_finite_number
from mapping import load_definitions, load_scenarios

READY_FILE = Path("/tmp/ready")
SIGNALS_LIMIT_BYTES = 200_000
RECORDING_SECONDS = 60
TIMEOUT_MARGIN_SECONDS = 30


def _reject_constant(token):
    raise ValueError(f"JSON에 없는 숫자 표기: {token}")


def _parse_payload(raw):
    return json.loads(raw, parse_constant=_reject_constant)


def receive(signals, control, speed, *, require_injected=False, recording_seconds=RECORDING_SECONDS):
    messages = []
    end = None
    deadline = time.monotonic() + recording_seconds / speed + TIMEOUT_MARGIN_SECONDS
    READY_FILE.touch()
    while time.monotonic() < deadline:
        if end is None and (event := control.try_recv()) is not None:
            end = _parse_payload(event.payload.to_bytes())
            if (
                not isinstance(end, dict)
                or not isinstance(end.get("published"), dict)
                or not is_finite_number(end.get("last_ts"))
                or (end.get("first_ts") is not None and not is_finite_number(end["first_ts"]))
            ):
                raise ValueError("종료 표식의 시각 또는 발행 개수 형식이 잘못됐습니다.")
            if (require_injected or "injected" in end) and not isinstance(end.get("injected"), dict):
                raise ValueError("종료 표식의 injected는 JSON 객체여야 합니다.")
            deadline = time.monotonic() + 1

        sample = signals.try_recv()
        if sample is None:
            time.sleep(0.005)
            continue
        raw = sample.payload.to_bytes()
        try:
            payload = _parse_payload(raw)
        except (ValueError, RecursionError):
            payload = INVALID_JSON
        messages.append((str(sample.key_expr), payload, raw))
    return messages, end


def _write_received(path, messages, definitions):
    after = None
    with path.open("w", encoding="utf-8") as output:
        for key, payload, raw in messages:
            reason = format_error(key, payload, definitions)
            if reason:
                record = {
                    "k": "x", "key": key, "raw": raw.decode("utf-8", errors="replace")[:200],
                    "why": reason, "after": after,
                }
            else:
                after = payload["ts"]
                record = {"k": "r", "t": after, "path": payload["path"], "v": payload["value"]}
            output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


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
    recording_seconds = RECORDING_SECONDS
    drive = DRIVES_DIR / f"{scenario}.jsonl"
    if drive.is_file():
        try:
            _, ticks, _ = load_controls(drive, definitions)
            recording_seconds = ticks / 100 + 1  # 주행 끝의 결함 유지 시간을 포함한다.
        except ValueError:
            # provider에서 조작 파일 오류를 보고한다.
            pass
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
        messages, end = receive(
            signals, control, speed, require_injected=True, recording_seconds=recording_seconds,
        )

    report, grouped = build_report(
        scenario, ((key, payload) for key, payload, _ in messages), end, definitions, project_ranges,
    )
    report["injected"] = end["injected"] if end is not None else {}
    report["expected_rule"] = expected_verdicts(report["injected"], report["published"], definitions)
    output = Path("/out") / scenario
    output.mkdir(parents=True, exist_ok=True)
    _write_signals(output / "signals.json", grouped)
    (output / "report.json").write_text(
        f"{json.dumps(report, ensure_ascii=False, indent=2)}\n", encoding="utf-8"
    )
    _write_received(output / "received.jsonl", messages, definitions)
    logging.info("판정 완료: %s", {check["name"]: check["verdict"] for check in report["checks"]})


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    main()
