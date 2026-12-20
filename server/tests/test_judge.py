"""신호 손실, 타입 오류, 키 불일치 등을 넣어 네 판정을 검사한다."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import runner
from judge import INVALID_JSON, build_report, judge
from mapping import SIGNAL_PATHS, load_definitions

FIRST_TS = 1597242930.652423
VALUES = (72.0, 40, 1, False, "KILOMETERS_PER_HOUR")
SPEED_PATH = SIGNAL_PATHS[0]
GEAR_PATH = SIGNAL_PATHS[2]


@pytest.fixture(scope="module")
def definitions():
    return load_definitions()


@pytest.fixture
def messages():
    return [
        (path.replace(".", "/"), {"path": path, "value": value, "ts": FIRST_TS + index / 10})
        for path, value in zip(SIGNAL_PATHS, VALUES)
        for index in range(11)
    ]


def verdicts(definitions, samples):
    checks = judge(
        samples[::-1], {"last_ts": FIRST_TS + 1}, definitions,
        {SPEED_PATH: {"min": -40, "max": 300}},
    )
    return {check["name"]: check["verdict"] for check in checks}


def test_normal(definitions, messages):
    assert verdicts(definitions, messages) == dict(
        arrival="pass", range="pass", interval="pass", format="pass"
    )


def test_drop(definitions, messages):
    remaining = [
        (key, sample) for key, sample in messages
        if sample["path"] != SPEED_PATH or sample["ts"] < FIRST_TS + 0.5
    ]
    assert verdicts(definitions, remaining) == dict(
        arrival="pass", range="pass", interval="fail", format="pass"
    )


def test_out_of_range(definitions, messages):
    for _, sample in messages:
        if sample["path"] == SPEED_PATH and sample["ts"] == FIRST_TS + 0.5:
            sample["value"] = 999.0
    assert verdicts(definitions, messages) == dict(
        arrival="pass", range="fail", interval="pass", format="pass"
    )


def test_empty(definitions):
    assert verdicts(definitions, []) == dict(
        arrival="na", range="na", interval="na", format="na"
    )


def test_key_path_mismatch(definitions, messages):
    _, sample = messages[0]
    messages.append((GEAR_PATH.replace(".", "/"), sample))
    assert verdicts(definitions, messages) == dict(
        arrival="pass", range="pass", interval="pass", format="fail"
    )


def test_boolean_in_int8_signal(definitions, messages):
    for _, sample in messages:
        if sample["path"] == GEAR_PATH and sample["ts"] == FIRST_TS + 0.5:
            sample["value"] = True
    assert verdicts(definitions, messages) == dict(
        arrival="pass", range="fail", interval="pass", format="pass"
    )


def test_midstream_gap(definitions, messages):
    remaining = [
        (key, sample) for key, sample in messages
        if sample["path"] != SPEED_PATH or not FIRST_TS + 0.4 <= sample["ts"] < FIRST_TS + 0.8
    ]
    assert verdicts(definitions, remaining) == dict(
        arrival="pass", range="pass", interval="fail", format="pass"
    )


def test_one_signal_missing(definitions, messages):
    remaining = [(key, sample) for key, sample in messages if sample["path"] != GEAR_PATH]
    assert verdicts(definitions, remaining) == dict(
        arrival="fail", range="pass", interval="pass", format="pass"
    )


def test_malformed_messages_do_not_count_as_samples(definitions, messages):
    key, speed = messages[0]
    malformed = [
        INVALID_JSON,
        {"path": SPEED_PATH, "value": 999.0},
        {"path": SPEED_PATH, "ts": FIRST_TS + 2},
        {**speed, "path": "Vehicle.SpeedX", "value": 999.0, "ts": FIRST_TS + 2},
        [],
    ]
    expected_counts = dict.fromkeys(SIGNAL_PATHS, 11)
    end = {"last_ts": FIRST_TS + 1, "published": expected_counts}
    report, signals = build_report(
        "bad_format", messages + [(key, payload) for payload in malformed], end,
        definitions, {SPEED_PATH: {"min": -40, "max": 300}},
    )
    assert {check["name"]: check["verdict"] for check in report["checks"]} == dict(
        arrival="pass", range="pass", interval="pass", format="fail"
    )
    assert report["malformed"] == 5
    assert report["received"] == report["published"] == expected_counts
    assert {path: len(samples) for path, samples in signals.items()} == expected_counts
    reason = report["checks"][-1]["reason"]
    assert all(text in reason for text in (
        "형식 오류 메시지 5개", "JSON 파싱 오류", "누락 키 ts", "누락 키 value",
        "Zenoh 키와 path 불일치", "JSON 객체 아님",
    ))


def speed_report(definitions, offsets, last_offset, sent=None):
    key = SPEED_PATH.replace(".", "/")
    samples = [
        (key, {"path": SPEED_PATH, "value": 72.0, "ts": FIRST_TS + offset})
        for offset in offsets
    ]
    counts = {SPEED_PATH: len(samples) if sent is None else sent}
    end = {
        "first_ts": FIRST_TS,
        "last_ts": FIRST_TS + last_offset,
        "published": counts,
    }
    report, _ = build_report("test", samples, end, {SPEED_PATH: definitions[SPEED_PATH]}, {})
    return {check["name"]: check for check in report["checks"]}


@pytest.mark.parametrize(("gap", "expected"), [(0.3, "pass"), (0.300002, "fail")])
def test_midstream_interval_boundary(definitions, gap, expected):
    checks = speed_report(definitions, [0, gap, 0.5], 0.5)
    assert checks["interval"]["verdict"] == expected


@pytest.mark.parametrize(("gap", "expected"), [(0.3, "pass"), (0.300002, "fail")])
def test_last_sample_interval_boundary(definitions, gap, expected):
    checks = speed_report(definitions, [0, 0.1, 0.2], 0.2 + gap)
    assert checks["interval"]["verdict"] == expected


@pytest.mark.parametrize(("gap", "expected"), [(0.3, "pass"), (0.300002, "fail")])
def test_first_sample_interval_boundary(definitions, gap, expected):
    checks = speed_report(definitions, [gap, gap + 0.1], gap + 0.1)
    assert checks["interval"]["verdict"] == expected


@pytest.mark.parametrize(("sent", "expected"), [(4, "pass"), (5, "fail")])
def test_arrival_counts(definitions, sent, expected):
    checks = speed_report(definitions, [0, 0.1, 0.3, 0.4], 0.4, sent)
    assert checks["arrival"]["verdict"] == expected
    assert checks["interval"]["verdict"] == "pass"
    if expected == "fail":
        assert checks["arrival"]["failed_signals"] == [SPEED_PATH]
        assert checks["arrival"]["reason"] == f"{SPEED_PATH} 보냄 5, 받음 4"


def test_first_twenty_seconds_of_speed_missing(definitions):
    offsets = [index / 10 for index in range(200, 601)]
    checks = speed_report(definitions, offsets, 60)
    assert checks["arrival"]["verdict"] == "pass"
    assert checks["interval"]["verdict"] == "fail"
    assert checks["interval"]["failed_signals"] == [SPEED_PATH]
    assert "첫 표본 20초 늦음" in checks["interval"]["reason"]


def test_undefined_path_is_malformed(definitions, messages):
    messages.append(("Vehicle/SpeedX", {"path": "Vehicle.SpeedX", "value": 99.0, "ts": FIRST_TS}))
    counts = dict.fromkeys(SIGNAL_PATHS, 11)
    end = {
        "first_ts": FIRST_TS,
        "last_ts": FIRST_TS + 1,
        "published": counts,
    }
    report, signals = build_report("test", messages, end, definitions, {})
    assert report["malformed"] == 1
    assert "Vehicle.SpeedX" not in signals
    assert report["received"] == counts
    assert {check["name"]: check["verdict"] for check in report["checks"]} == dict(
        arrival="pass", range="pass", interval="pass", format="fail"
    )
    assert "정의에 없는 경로" in report["checks"][-1]["reason"]


def test_received_trace_preserves_order_and_judge_reasons(definitions, tmp_path, monkeypatch):
    key = SPEED_PATH.replace(".", "/")
    bad_raw = [
        "잘못된 JSON" * 30,
        '{"path":"Vehicle.Speed","value":0.0}',
        '{"path":"Vehicle.Speed","ts":1597242931}',
        '{"path":"Vehicle.SpeedX","value":0.0,"ts":1597242931}',
        "[]",
    ]
    reasons = ["JSON 파싱 오류", "누락 키 ts", "누락 키 value", "Zenoh 키와 path 불일치", "JSON 객체 아님"]
    good_samples = [
        {"path": SPEED_PATH, "value": 72.0, "ts": ts} for ts in (FIRST_TS + 0.1, FIRST_TS)
    ]
    end = {"last_ts": FIRST_TS + 0.1, "published": {SPEED_PATH: 2}}

    def sample(key, raw):
        return SimpleNamespace(key_expr=key, payload=SimpleNamespace(to_bytes=lambda: raw.encode("utf-8")))

    pending = iter([bad_raw[0], *(json.dumps(good) for good in good_samples), *bad_raw[1:]])
    now = 0

    def try_recv():
        nonlocal now
        raw = next(pending, None)
        if raw is None:
            now = 60
            return None
        return sample(key, raw)

    monkeypatch.setattr(runner, "READY_FILE", tmp_path / "ready")
    monkeypatch.setattr(runner, "time", SimpleNamespace(monotonic=lambda: now, sleep=lambda _: None))
    messages, marker = runner.receive(
        SimpleNamespace(try_recv=try_recv),
        SimpleNamespace(try_recv=lambda: sample("ct/control/end", json.dumps(end))),
        speed=10,
    )
    trace_path = tmp_path / "received.jsonl"
    runner._write_received(trace_path, messages, definitions)
    records = [json.loads(line) for line in trace_path.read_text().splitlines()]
    assert [record["k"] for record in records] == list("xrrxxxx")
    assert records[1:3] == [
        {"k": "r", "t": good["ts"], "path": SPEED_PATH, "v": 72.0} for good in good_samples
    ]
    assert [record for record in records if record["k"] == "x"] == [
        {"k": "x", "key": key, "raw": raw[:200], "why": reason, "after": after}
        for raw, reason, after in zip(bad_raw, reasons, [None, *([FIRST_TS] * 4)], strict=True)
    ]
    report, _ = build_report("bad_format", ((key, payload) for key, payload, _ in messages), marker, definitions, {})
    assert report["malformed"] == 5
    assert report["checks"][-1]["reason"] == "형식 오류 메시지 5개 (" + ", ".join(f"{reason} 1개" for reason in reasons) + ")"


def test_live_monitor_and_gate(definitions, messages):
    start = dict(session="demo", first_ts=FIRST_TS)
    monitor = runner.Monitor(start, definitions, {SPEED_PATH: {"max": 300}})
    key = SPEED_PATH.replace(".", "/")
    stale = dict(path=SPEED_PATH, value=999, ts=FIRST_TS - 1)
    assert monitor.accept(key, json.dumps(stale).encode()) == []
    assert not monitor.messages
    events = monitor.accept(key, b"{")
    counts = dict.fromkeys(definitions, 0)
    for key, sample in sorted(messages, key=lambda row: row[1]["ts"]):
        path = sample["path"]
        if path == GEAR_PATH or (path == SPEED_PATH and sample["ts"] > FIRST_TS + 0.5):
            continue
        if path == SPEED_PATH and sample["ts"] == FIRST_TS:
            sample["value"] = 999.0
        events.extend(monitor.accept(key, json.dumps(sample).encode()))
        counts[path] += 1
    assert [(e["check"], e["path"]) for e in events] == [
        ("format", SPEED_PATH), ("range", SPEED_PATH), ("silent", GEAR_PATH), ("silent", SPEED_PATH),
    ]
    assert all(check["verdict"] == "na" for check in monitor.report()[0]["checks"])
    monitor.end = dict(first_ts=FIRST_TS, last_ts=FIRST_TS + 1, published=counts,
                       injected=dict(range=1, format=1, drop=[dict(paths=[SPEED_PATH])]))
    report, _ = monitor.report()
    assert report["gate"] == "pass"
    for event in events:
        name = event["check"]
        if name == "silent":
            name = "interval" if counts[event["path"]] else "arrival"
        check = next(c for c in report["checks"] if c["name"] == name)
        assert check["verdict"] == "fail" and event["path"] in check["failed_signals"]
    monitor.end["injected"]["format"] = 0
    assert monitor.report()[0]["gate"] == "fail"


def test_live_silence_rearms(definitions):
    monitor = runner.Monitor(dict(session="demo", first_ts=0), definitions, {})
    events = []
    for ts, path in [(0.3, GEAR_PATH), (0.31, GEAR_PATH), (0.4, SPEED_PATH), (0.71, GEAR_PATH)]:
        raw = json.dumps(dict(path=path, value=1, ts=ts)).encode()
        events.extend(monitor.accept(path.replace(".", "/"), raw))
    assert [e["t"] for e in events if e["path"] == SPEED_PATH] == [0.31, 0.71]


@pytest.mark.parametrize(("speed", "expected"), [
    (-40.01, "fail"), (-40, "pass"), (-6.56, "pass"), (300, "pass"), (300.01, "fail"),
])
def test_signed_speed_range(definitions, messages, speed, expected):
    ranges = json.loads(Path("expectations.json").read_text(encoding="utf-8"))["signals"]
    messages[0][1]["value"] = speed
    checks = judge(messages, {"last_ts": FIRST_TS + 1}, definitions, ranges)
    assert next(c["verdict"] for c in checks if c["name"] == "range") == expected
