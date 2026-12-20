"""실제 CAN 표본과 합성 시각으로 변환, 주기, 결함 경계를 검사한다."""

from collections import Counter
import json

import can
import pytest

from mapping import DATA_DIR, SIGNAL_PATHS, FrameMapper, load_dbc, load_definitions
from provider import replay

SPEED, POWER, GEAR, PARK, UNIT = SIGNAL_PATHS
SPEED_FRAME = "257#03E9564822010000"
FIRST_TS = 1597242930.652423


@pytest.fixture(scope="module")
def dbc():
    return load_dbc()


@pytest.fixture(scope="module")
def definitions():
    return load_definitions()


def frame(encoded, offset=0):
    can_id, data = encoded.split("#")
    return can.Message(
        arbitration_id=int(can_id, 16),
        data=bytes.fromhex(data),
        timestamp=FIRST_TS + offset,
        is_extended_id=False,
    )


def values(mapper, encoded, offset=0):
    return {
        sample["path"]: sample["value"]
        for sample in mapper.samples(frame(encoded, offset), FIRST_TS)
    }


def test_speed_and_unit(dbc, definitions):
    # DI_vehicleSpeed는 비트 12~23이다. 0x56E × 0.08 - 40 = 71.2 km/h(표시 속도 72).
    # DI_uiSpeedUnits는 비트 33, 즉 바이트4의 둘째 비트 1이므로 KPH다.
    actual = values(FrameMapper(dbc, definitions, "normal"), SPEED_FRAME)
    assert actual == {SPEED: 71.2, UNIT: "KILOMETERS_PER_HOUR"}
    assert type(actual[SPEED]) is float


def test_gear_and_park_lock(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "normal")
    park = values(mapper, "118#5502221800000000")
    assert park[GEAR] == 0 and park[PARK] is True
    drive = values(mapper, "118#3D07851800800000", 1)
    assert drive[GEAR] == 1 and drive[PARK] is False
    reverse = values(mapper, "118#A0024D1800200000", 2)
    assert reverse[GEAR] == -1 and reverse[PARK] is False


# 파이썬 round는 .5를 짝수 쪽으로 보낸다(0.5→0, 1.5→2).
@pytest.mark.parametrize(("encoded", "decoded_power", "expected"), [
    ("266#0100032203009401", 0.5, 0),
    ("266#0300062506009401", 1.5, 2),
])
def test_fractional_power(dbc, definitions, encoded, decoded_power, expected):
    decoded = dbc.decode_message(0x266, frame(encoded).data)
    assert decoded["RearPower266"] == decoded_power
    power = values(FrameMapper(dbc, definitions, "normal"), encoded)[POWER]
    assert power == expected
    assert type(power) is int


def test_interval(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "normal")
    sent = [
        sample["ts"]
        for index in range(31)
        for sample in mapper.samples(frame(SPEED_FRAME, index / 100), FIRST_TS)
        if sample["path"] == SPEED
    ]
    assert len(sent) == 4
    assert all(round(right - left, 6) >= 0.1 for left, right in zip(sent, sent[1:]))


def test_drop_boundary(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "drop")
    assert set(values(mapper, SPEED_FRAME, 29.9)) == {SPEED, UNIT}
    assert values(mapper, SPEED_FRAME, 30) == {}
    assert values(mapper, SPEED_FRAME, 30.1) == {}
    assert POWER in values(mapper, "266#0100032203009401", 30)


def test_out_of_range_boundaries(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "out_of_range")
    assert values(mapper, SPEED_FRAME, 29.9)[SPEED] == 71.2
    assert values(mapper, SPEED_FRAME, 30) == {SPEED: 999.0, UNIT: "KILOMETERS_PER_HOUR"}
    assert values(mapper, SPEED_FRAME, 30.9)[SPEED] == 999.0
    assert values(mapper, SPEED_FRAME, 31)[SPEED] == 71.2


def test_missing_gear_keeps_park_lock(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "missing")
    assert values(mapper, "118#5502221800000000") == {PARK: True}
    assert values(mapper, "118#3D07851800800000", 1) == {PARK: False}


@pytest.mark.parametrize("scenario", ["noise", "noise_heavy"])
def test_noise_is_repeatable(dbc, definitions, scenario):
    def replay_samples(name):
        mapper = FrameMapper(dbc, definitions, name)
        return [
            sample
            for index in range(120)
            for encoded in (SPEED_FRAME, "266#0300062506009401")
            for sample in mapper.samples(frame(encoded, index / 10), FIRST_TS)
        ]

    actual = replay_samples(scenario)
    assert actual == replay_samples(scenario)
    assert actual != replay_samples("normal")


def test_noise_clamps_speed_at_signed_lower_bound(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "noise")
    speeds = [
        values(mapper, "257#0309000022010000", index / 10)[SPEED]
        for index in range(20)
    ]
    assert min(speeds) == -40.0
    assert -40.0 < max(speeds) <= -39.5


def test_speed_sna_warns_once_and_preserves_unit(dbc, definitions, caplog):
    mapper = FrameMapper(dbc, definitions, "normal")
    for offset in (0, 0.1, 0.2):
        assert values(mapper, "257#03F9FF4822010000", offset) == {UNIT: "KILOMETERS_PER_HOUR"}
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and "SNA" in r.message]
    assert len(warnings) == 1 and SPEED in warnings[0].message
    assert values(mapper, SPEED_FRAME, 0.3)[SPEED] == 71.2


def test_combined_motor_drop_boundary(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "combined")
    power_frame = "266#0100032203009401"
    assert POWER in values(mapper, power_frame, 39.9)
    assert values(mapper, power_frame, 40.0) == {}
    assert values(mapper, power_frame, 40.1) == {}
    assert values(mapper, SPEED_FRAME, 40.0)[SPEED] == 71.2


def test_heavy_noise_injection_counts(dbc, definitions):
    def replay_samples(scenario):
        mapper = FrameMapper(dbc, definitions, scenario)
        with can.CanutilsLogReader(DATA_DIR / "candump-60s.log") as frames:
            for can_frame in frames:
                yield from mapper.samples(can_frame, FIRST_TS)

    changes = Counter()
    for baseline, noisy in zip(replay_samples("normal"), replay_samples("noise_heavy"), strict=True):
        assert (baseline["path"], baseline["ts"]) == (noisy["path"], noisy["ts"])
        if noisy["value"] != baseline["value"]:
            changes[noisy["path"]] += 1
    assert changes == {SPEED: 17, POWER: 14}


class RecordingSession:
    """재생 중 put에 전달된 키와 원문을 기록한다."""

    def __init__(self):
        self.calls = []

    def put(self, key, payload, **_options):
        self.calls.append((key, payload))


def captured_replay(dbc, definitions, scenario, trace_path=None):
    session = RecordingSession()
    mapper = FrameMapper(dbc, definitions, scenario)
    with can.CanutilsLogReader(DATA_DIR / "candump-60s.log") as frames:
        replay(session, frames, mapper, speed=1e9, trace_path=trace_path)
    end_key, end_payload = session.calls[-1]
    assert end_key == "ct/control/end"
    end = json.loads(end_payload)
    assert set(end) == {"published", "first_ts", "last_ts"}
    return session.calls[:-1], end


def test_replay_noise_uses_published_timestamps(dbc, definitions):
    calls, end = captured_replay(dbc, definitions, "noise")
    timestamps = [json.loads(payload)["ts"] for _, payload in calls]

    assert end["first_ts"] == timestamps[0]
    assert end["last_ts"] == max(timestamps)


def test_replay_bad_format_counts_only_normal_publications(dbc, definitions):
    calls, end = captured_replay(dbc, definitions, "bad_format")
    counts = Counter()
    for key, raw in calls:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or not {"path", "value", "ts"} <= payload.keys():
            continue
        path = payload["path"]
        if path in definitions and key == path.replace(".", "/"):
            counts[path] += 1

    assert counts.keys() == definitions.keys()
    assert len(calls) - counts.total() == 5
    assert end["published"] == dict(counts)


@pytest.fixture(scope="module")
def traced_replays(dbc, definitions, tmp_path_factory):
    output = tmp_path_factory.mktemp("traced-replays")
    replays = {}
    for scenario in ("normal", "drop", "out_of_range", "missing", "bad_format", "noise", "noise_heavy", "combined"):
        trace_path = output / scenario / "provider-trace.jsonl"
        calls, end = captured_replay(dbc, definitions, scenario, trace_path)
        replays[scenario] = ([json.loads(line) for line in trace_path.read_text().splitlines()], calls, end)
    return replays


def test_trace_marks_only_dropped_frames(traced_replays):
    expected_drops = {"drop": (0x257, 30), "combined": (0x266, 40)}
    for scenario, (records, _, _) in traced_replays.items():
        frames = [record for record in records if record["k"] == "f"]
        assert len(frames) == 14_997
        assert all(frame["a"] in {"s", "i", "d"} for frame in frames)
        dropped = [frame for frame in frames if frame["a"] == "d"]
        if scenario in expected_drops:
            can_id, offset = expected_drops[scenario]
            assert dropped == [
                frame for frame in frames if frame["id"] == can_id and frame["t"] >= frames[0]["t"] + offset
            ]
            assert dropped
        else:
            assert not dropped


def test_trace_matches_publications_and_end_marker(traced_replays):
    for records, calls, end in traced_replays.values():
        publications = [record for record in records if record["k"] in {"p", "b"}]
        sent = Counter(record["path"] for record in publications if record["k"] == "p")
        assert sum(sent.values()) == sum(end["published"].values())
        assert {path: sent[path] for path in end["published"]} == end["published"]
        for record, (key, raw) in zip(publications, calls, strict=True):
            if record["k"] == "b":
                assert (record["key"], record["raw"]) == (key, raw)
            else:
                assert record["path"].replace(".", "/") == key
                assert {"path": record["path"], "ts": record["t"], "value": record["v"]} == json.loads(raw)


def test_trace_marks_fault_changes(traced_replays):
    def marked(scenario):
        return [record for record in traced_replays[scenario][0] if record.get("m") == "x"]

    assert not marked("normal")
    assert not marked("noise")
    for scenario in ("out_of_range", "combined"):
        changed = marked(scenario)
        assert changed
        assert all(record["path"] == SPEED and record["v"] == 999.0 for record in changed)
        assert all(30 <= round(record["t"] - FIRST_TS, 6) < 31 for record in changed)
    assert Counter(record["path"] for record in marked("noise_heavy")) == {SPEED: 17, POWER: 14}


def test_trace_records_five_broken_publications(traced_replays):
    for scenario, (records, _, _) in traced_replays.items():
        broken = [record for record in records if record["k"] == "b"]
        assert len(broken) == (5 if scenario in {"bad_format", "combined"} else 0)
        assert all(record["t"] == FIRST_TS + 30 for record in broken)
