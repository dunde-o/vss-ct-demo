"""신호 손실, 타입 오류, 키 불일치 등을 넣어 네 판정을 검사한다."""

import pytest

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
        {SPEED_PATH: {"min": 0, "max": 300}},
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
        definitions, {SPEED_PATH: {"min": 0, "max": 300}},
    )
    assert {check["name"]: check["verdict"] for check in report["checks"]} == dict(
        arrival="pass", range="pass", interval="pass", format="fail"
    )
    assert report["malformed"] == 5
    assert report["received"] == report["published"] == expected_counts
    assert {path: len(samples) for path, samples in signals.items()} == expected_counts
    reason = report["checks"][-1]["reason"]
    assert all(text in reason for text in (
        "깨진 메시지 5개", "JSON 파싱 오류", "누락 키 ts", "누락 키 value",
        "Zenoh 키와 path 불일치", "JSON 객체 아님",
    ))
