"""실제 CAN 표본과 합성 시각으로 변환, 주기, 결함 경계를 검사한다."""

import can
import pytest

from mapping import SIGNAL_PATHS, FrameMapper, load_dbc, load_definitions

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
    # 바이트 번호는 0부터 센다(03=바이트0, E9=바이트1, 56=바이트2, 48=바이트3, 22=바이트4).
    # DI_uiSpeed는 little-endian 비트 24~32다. 바이트3의 0x48(72)에
    # 바이트4(0x22)의 최하위 비트 0을 256의 자리로 더해 72가 된다.
    # DI_uiSpeedUnits는 비트 33, 즉 바이트4의 둘째 비트 1이므로 KPH다.
    actual = values(FrameMapper(dbc, definitions, "normal"), SPEED_FRAME)
    assert actual == {SPEED: 72.0, UNIT: "KILOMETERS_PER_HOUR"}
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
    assert values(mapper, SPEED_FRAME, 29.9)[SPEED] == 72.0
    assert values(mapper, SPEED_FRAME, 30) == {SPEED: 999.0, UNIT: "KILOMETERS_PER_HOUR"}
    assert values(mapper, SPEED_FRAME, 30.9)[SPEED] == 999.0
    assert values(mapper, SPEED_FRAME, 31)[SPEED] == 72.0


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


def test_noise_clamps_speed_at_zero(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "noise")
    speeds = [
        values(mapper, "257#03E9560022010000", index / 10)[SPEED]
        for index in range(20)
    ]
    assert min(speeds) == 0.0
    assert 0.0 < max(speeds) <= 0.5


def test_combined_motor_drop_boundary(dbc, definitions):
    mapper = FrameMapper(dbc, definitions, "combined")
    power_frame = "266#0100032203009401"
    assert POWER in values(mapper, power_frame, 39.9)
    assert values(mapper, power_frame, 40.0) == {}
    assert values(mapper, power_frame, 40.1) == {}
    assert values(mapper, SPEED_FRAME, 40.0)[SPEED] == 72.0
