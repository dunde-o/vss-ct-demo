"""주행 식, CAN 인코딩, 기어 전환과 재현성을 검사한다."""

from collections import Counter

import pytest

from mapping import SPEED_PATH, FaultPlan, FrameMapper, load_dbc, load_definitions
from provider import scripted_frames
from vehicle import Vehicle, drive_frames

EPOCH = 1767225600.0


@pytest.fixture(scope="module")
def dbc():
    return load_dbc()


def test_speed_checkpoints():
    vehicle = Vehicle()
    controls = {
        0: {"gear": "D", "throttle": 1},
        2000: {"throttle": 0},
        2500: {"brake": 1},
    }
    checkpoints = {499: 67.5, 999: 125.8, 1999: 187.6, 2499: 163.7, 2799: 78.8}
    for tick in range(2800):
        vehicle.step(tick, controls.get(tick, {}))
        if tick in checkpoints:
            assert vehicle.speed * 3.6 == pytest.approx(checkpoints[tick], abs=1)


def test_frame_count_and_timestamps(dbc):
    frames = [(tick, frame) for tick, frame, _ in drive_frames(dbc, {}, 6000, EPOCH)]
    assert Counter(frame.arbitration_id for _, frame in frames) == {0x118: 6000, 0x266: 6000, 0x257: 3000}
    for tick, frame in frames:
        assert frame.timestamp == round(EPOCH + tick / 100, 6)
        if frame.arbitration_id == 0x257:
            assert tick % 2 == 0


def test_generated_speed_uses_vehicle_signal(dbc):
    frames = drive_frames(dbc, {0: {"gear": "D", "throttle": 1}}, 600, EPOCH)
    frame = next(
        frame for _, frame, _ in frames if frame.arbitration_id == 0x257
        and dbc.decode_message(0x257, frame.data)["DI_uiSpeed"] == 72
    )
    mapper = FrameMapper(dbc, load_definitions(), "normal")
    speeds = [sample["value"] for sample in mapper.samples(frame, EPOCH) if sample["path"] == SPEED_PATH]
    actual = dbc.decode_message(0x257, frame.data)["DI_vehicleSpeed"]
    assert 71.5 <= actual < 72.0
    assert speeds == [actual]


@pytest.mark.parametrize(("current", "target"), [("D", "R"), ("D", "P"), ("R", "D"), ("R", "P")])
def test_unsafe_gear_change_is_ignored(current, target, caplog):
    vehicle = Vehicle()
    vehicle.gear = current
    vehicle.speed = (-2 if current == "R" else 2) / 3.6
    vehicle.step(0, {"gear": target})
    assert vehicle.gear == current
    assert len(caplog.records) == 1
    assert "전환 거부" in caplog.text


def test_neutral_holds_for_50_ticks():
    vehicle = Vehicle()
    vehicle.step(0, {"gear": "N"})
    for tick in range(1, 50):
        vehicle.step(tick, {"gear": "D"} if tick == 1 else {})
        assert vehicle.gear == "N"
    vehicle.step(50, {})
    assert vehicle.gear == "D"


def test_frame_and_random_drop_repeat_for_same_seed(dbc):
    controls = {0: {"gear": "D", "throttle": 1, "faults": {"drop_p": 0.75}}}

    def capture(seed):
        header = {"epoch": EPOCH, "seed": seed}
        plan = FaultPlan(header)
        mapper = FrameMapper(dbc, load_definitions(), "drive", plan=plan)
        trace = []
        for frame in scripted_frames(dbc, header, 300, controls, plan):
            dropped, samples = mapper.map_frame(frame, EPOCH)
            list(samples)
            trace.append((frame.arbitration_id, frame.timestamp, bytes(frame.data), dropped))
        return trace

    first = capture(12)
    assert any(dropped for _, _, _, dropped in first)
    assert first == capture(12)
    assert [row[:3] for row in first] == [row[:3] for row in capture(13)]


def test_neutral_to_drive_at_50_kph():
    vehicle = Vehicle()
    vehicle.speed = 50 / 3.6
    vehicle.step(0, {"gear": "N"})
    vehicle.speed = 50 / 3.6
    vehicle.step(50, {"gear": "D"})
    assert vehicle.gear == "D"


def test_neutral_to_reverse_is_rejected_at_50_kph(caplog):
    vehicle = Vehicle()
    vehicle.speed = 50 / 3.6
    vehicle.step(0, {"gear": "N"})
    vehicle.speed = 50 / 3.6
    vehicle.step(50, {"gear": "R"})
    assert vehicle.gear == "N"
    assert "50.00 km/h에서 N → R 전환 거부" in caplog.text


def test_neutral_to_drive_while_moving_waits_until_tick_50():
    vehicle = Vehicle()
    vehicle.speed = 50 / 3.6
    vehicle.step(0, {"gear": "N"})
    for tick in range(1, 50):
        vehicle.step(tick, {"gear": "D"} if tick == 1 else {})
        assert vehicle.gear == "N"
    assert vehicle.speed * 3.6 > 2
    vehicle.step(50, {})
    assert vehicle.gear == "D"


@pytest.mark.parametrize(("kmh", "requested", "expected"), [
    (30, "D", "D"), (30, "R", "N"), (-10, "R", "R"), (-10, "P", "N"),
    (1.5, "R", "R"), (-1.5, "D", "D"), (1.5, "P", "P"), (-1.5, "P", "P"),
])
def test_signed_shift_from_neutral(kmh, requested, expected):
    vehicle = Vehicle()
    vehicle.speed = kmh / 3.6
    vehicle.step(0, {"gear": "N"})
    for tick in range(1, 50):
        vehicle.step(tick, {})
    vehicle.step(50, {"gear": requested})
    assert vehicle.gear == expected
    if expected == "P":
        assert vehicle.speed == vehicle.power == 0
    else:
        assert vehicle.speed * kmh > 0


def test_reverse_coasting_rejects_drive_after_neutral():
    rejected = []
    vehicle = Vehicle(on_shift_rejected=lambda *args: rejected.append(args))
    vehicle.step(0, {"gear": "R", "throttle": 1})
    for tick in range(1, 300):
        vehicle.step(tick, {})
    assert vehicle.speed * 3.6 == pytest.approx(-30)
    assert vehicle.power > 0
    vehicle.step(300, {"gear": "N", "throttle": 0})
    for tick in range(301, 350):
        vehicle.step(tick, {"gear": "D"})
    assert not rejected
    kmh = vehicle.speed * 3.6
    assert -30 < kmh < -10
    vehicle.step(350, {})
    assert rejected == [(350, "N", "D", kmh)]
    assert vehicle.gear == "N" and vehicle.speed < 0


@pytest.mark.parametrize(("gear", "kmh"), [("D", 30), ("R", -30), ("N", -10)])
def test_braking_stops_without_reversing(gear, kmh):
    vehicle = Vehicle()
    vehicle.gear = gear
    vehicle.speed = kmh / 3.6
    for tick in range(250):
        previous = vehicle.speed
        vehicle.step(tick, {"brake": 1})
        assert abs(vehicle.speed) <= abs(previous)
        assert vehicle.speed * kmh >= 0
    assert vehicle.speed == 0


def test_reverse_speed_is_negative_in_vss(dbc):
    mapper = FrameMapper(dbc, load_definitions(), "drive")
    speeds = []
    controls = {0: {"gear": "R", "throttle": 1}, 300: {"gear": "N", "throttle": 0}}
    for tick, frame, _ in drive_frames(dbc, controls, 400, EPOCH):
        if frame.arbitration_id != 0x257:
            continue
        decoded = dbc.decode_message(0x257, frame.data)
        if tick == 300:
            assert decoded["DI_uiSpeed"] == 30
        for sample in mapper.samples(frame, EPOCH):
            if sample["path"] == SPEED_PATH:
                assert sample["value"] == decoded["DI_vehicleSpeed"]
                speeds.append(sample["value"])
    assert len(speeds) == 40
    assert min(speeds) == pytest.approx(-30)
    assert all(-30 <= speed < 0 for speed in speeds)
    assert speeds[-1] > speeds[30]


def test_drive_regeneration_slows_forward_motion():
    vehicle = Vehicle()
    vehicle.gear = "D"
    vehicle.speed = 20
    vehicle.step(0, {})
    assert 0 < vehicle.speed < 20
    assert vehicle.power < 0
