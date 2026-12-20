"""Zenoh 신호를 구독하고 판정과 표본을 시나리오별 파일로 쓴다."""

import json
import logging
import os
import re
import time
from pathlib import Path

import zenoh

from controls import DRIVES_DIR, load_controls
from expect import expected_verdicts
from judge import INVALID_JSON, _value_reason, build_report, format_error, is_finite_number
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


def _publish(session, key, payload, *, drop=False):
    session.put(
        key, json.dumps(payload, ensure_ascii=False, allow_nan=False),
        encoding=zenoh.Encoding.APPLICATION_JSON,
        congestion_control=zenoh.CongestionControl.DROP if drop else zenoh.CongestionControl.BLOCK,
    )


class Monitor:
    def __init__(self, start, definitions, ranges):
        self.id = start["session"]
        self.first = self.latest = start["first_ts"]
        self.last = dict.fromkeys(definitions, self.first)
        self.silent = set()
        self.definitions = definitions
        self.ranges = ranges
        self.messages = []
        self.end = None
        self.deadline = time.monotonic() + 300 + TIMEOUT_MARGIN_SECONDS

    def event(self, check, path, detail, ts):
        return dict(session=self.id, t=round(ts - self.first, 3), check=check,
                    path=path, detail=detail)

    def accept(self, key, raw):
        try:
            payload = _parse_payload(raw)
        except (ValueError, RecursionError):
            payload = INVALID_JSON
        if isinstance(payload, dict) and is_finite_number(payload.get("ts")):
            if payload["ts"] < self.first:
                return []
        self.messages.append((key, payload, raw))
        reason = format_error(key, payload, self.definitions)
        if reason:
            return [self.event("format", key.replace("/", "."), reason, self.latest)]
        path, ts = payload["path"], payload["ts"]
        self.latest = max(self.latest, ts)
        events = []
        reason = _value_reason(payload["value"], self.definitions[path], self.ranges.get(path, {}))
        if reason:
            events.append(self.event("range", path, reason, ts))
        for name, last in self.last.items():
            if name not in self.silent and round(self.latest - last, 6) > 0.3:
                events.append(self.event("silent", name, "", self.latest))
                self.silent.add(name)
        self.last[path] = max(self.last[path], ts)
        self.silent.discard(path)
        return events

    def report(self):
        report, grouped = make_report("live", self.messages, self.end, self.definitions, self.ranges)
        verdicts = {check["name"]: check["verdict"] for check in report["checks"]}
        report.update(session=self.id, expected=report["expected_rule"],
                      gate="pass" if verdicts == report["expected_rule"] else "fail")
        return report, grouped


def serve_live(session, definitions, ranges):
    # 시작·신호·종료를 한 큐에서 발행 순서대로 받는다.
    incoming = session.declare_subscriber("**")
    current = None
    heartbeat = 0
    while True:
        now = time.monotonic()
        if now >= heartbeat:
            _publish(session, "ct/alive/tests", {"commit": os.getenv("COMMIT", "dev")}, drop=True)
            heartbeat = now + 2
        if current and now >= current.deadline:
            report, grouped = current.report()
            _publish(session, "ct/report", report)
            write_results(Path("/out/live") / current.id, report, grouped, current.messages, definitions)
            current = None
        sample = incoming.try_recv()
        if sample is None:
            time.sleep(0.005)
            continue
        key = str(sample.key_expr)
        if key == "ct/control/start":
            start = _parse_payload(sample.payload.to_bytes())
            if re.fullmatch(r"[A-Za-z0-9_-]+", start["session"]):
                current = Monitor(start, definitions, ranges)
        elif current and key == "ct/control/end":
            marker = _parse_payload(sample.payload.to_bytes())
            if marker["session"] == current.id and current.end is None:
                current.end = marker
                current.deadline = now + 1
        elif current and key.startswith("Vehicle/"):
            for event in current.accept(key, sample.payload.to_bytes()):
                _publish(session, "ct/live/event", event, drop=True)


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
        if os.getenv("MODE") == "live":
            return serve_live(session, definitions, project_ranges)
        signals = session.declare_subscriber("Vehicle/**")
        control = session.declare_subscriber("ct/control/end")
        messages, end = receive(
            signals, control, speed, require_injected=True, recording_seconds=recording_seconds,
        )

    report, grouped = make_report(scenario, messages, end, definitions, project_ranges)
    write_results(Path("/out") / scenario, report, grouped, messages, definitions)


def make_report(scenario, messages, end, definitions, project_ranges):
    report, grouped = build_report(
        scenario, ((key, payload) for key, payload, _ in messages), end, definitions, project_ranges,
    )
    report["injected"] = end["injected"] if end is not None else {}
    report["expected_rule"] = expected_verdicts(report["injected"], report["published"], definitions)
    return report, grouped


def write_results(output, report, grouped, messages, definitions):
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
