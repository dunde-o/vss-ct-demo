"""Zenoh 연결 없이 실제 결함 집계와 스크립트 경계를 검사한다."""

import json

import can
import pytest

from controls import load_controls
from mapping import DATA_DIR, GEAR_PATH, POWER_PATH, SPEED_PATH, FaultPlan, FrameMapper, load_dbc, load_definitions
import provider
from provider import replay, scripted_frames

EPOCH = 1767225600.0
UNIT_PATH = "Vehicle.Cabin.Infotainment.HMI.SpeedUnit"
EMPTY = {"drop": [], "gear_n": [], "range": 0, "format": 0, "missing": [], "noise": False}


class Capture:
    def __init__(self):
        self.marker = None

    def put(self, key, raw, **_options):
        if key == "ct/control/end":
            self.marker = json.loads(raw)


@pytest.fixture
def dependencies(monkeypatch):
    monkeypatch.setattr(provider, "wait_until", lambda _: None)
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    return load_dbc(), load_definitions()


@pytest.mark.parametrize(("scenario", "injected"), [
    ("normal", {}),
    ("drop", {"drop": [{"id": 599, "from": 30.0, "to": 59.99, "paths": [SPEED_PATH, UNIT_PATH]}]}),
    ("out_of_range", {"range": 9}),
    ("missing", {"missing": [GEAR_PATH]}),
    ("bad_format", {"format": 5}),
    ("noise", {"noise": True}),
    ("noise_heavy", {"range": 31}),
    ("combined", {
        "drop": [{"id": 614, "from": 40.0, "to": 59.99, "paths": [POWER_PATH]}],
        "range": 9, "format": 5,
    }),
])
def test_file_scenario_injections(dependencies, scenario, injected):
    session = Capture()
    mapper = FrameMapper(*dependencies, scenario)
    with can.CanutilsLogReader(DATA_DIR / "candump-60s.log") as frames:
        replay(session, frames, mapper, speed=1e9, include_injected=True)
    assert session.marker["injected"] == {**EMPTY, **injected}


def capture_drive(dependencies, ticks, controls, tmp_path):
    dbc, definitions = dependencies
    header = {"seed": 18, "epoch": EPOCH}
    plan = FaultPlan(header)
    mapper = FrameMapper(dbc, definitions, "drive", plan=plan)
    session = Capture()
    path = tmp_path / "trace"
    frames = scripted_frames(dbc, header, ticks, controls, plan)
    replay(session, frames, mapper, speed=1e9, trace_path=path, include_injected=True)
    return session.marker["injected"], [json.loads(line) for line in path.read_text().splitlines()]


def test_drop_held_for_half_second(dependencies, tmp_path):
    controls = {10: {"faults": {"drop": [599]}}, 20: {"faults": {"drop": []}}}
    facts, trace = capture_drive(dependencies, 100, controls, tmp_path)
    assert facts["drop"] == [{"id": 599, "from": 0.1, "to": 0.6, "paths": [SPEED_PATH, UNIT_PATH]}]
    dropped = [row for row in trace if row.get("a") == "d"]
    assert [row["t"] for row in dropped] == [round(EPOCH + tick / 100, 6) for tick in range(10, 60, 2)]


def test_short_drop_extends_drive(dependencies, tmp_path):
    controls = {80: {"faults": {"drop": [599]}}}
    facts, trace = capture_drive(dependencies, 100, controls, tmp_path)
    assert facts["drop"] == [{"id": 599, "from": 0.8, "to": 1.29, "paths": [SPEED_PATH, UNIT_PATH]}]
    assert max(row["t"] for row in trace if row["k"] == "f") == round(EPOCH + 1.29, 6)
    assert sum(row.get("a") == "d" for row in trace) == 25


def test_neutral_extends_drive_and_warns_once_per_path(dependencies, tmp_path, caplog):
    facts, trace = capture_drive(dependencies, 100, {80: {"gear": "N"}}, tmp_path)
    assert facts["gear_n"] == [{"from": 0.8, "to": 1.29}]
    assert max(row["t"] for row in trace if row["k"] == "f") == round(EPOCH + 1.29, 6)
    warnings = [record for record in caplog.records if "DI_GEAR_N" in record.message]
    assert len(warnings) == 2
    assert all(
        row["t"] < EPOCH + 0.8
        for row in trace if row.get("path") in (GEAR_PATH, "Vehicle.Powertrain.Transmission.IsParkLockEngaged")
    )


def test_unchanged_shot_counters_do_not_repeat(dependencies, tmp_path):
    shots = {"range": 1, "format": 1}
    controls = {20: {"shots": shots}, 180: {"shots": shots}}
    facts, trace = capture_drive(dependencies, 300, controls, tmp_path)
    assert facts["range"] == sum(row.get("m") == "x" for row in trace) == 10
    assert facts["format"] == 5
    assert [row["t"] for row in trace if row["k"] == "b"] == [round(EPOCH + 0.21, 6)] * 5


def test_final_tick_format_shot_is_sent_on_next_tick(dependencies, tmp_path):
    facts, trace = capture_drive(dependencies, 2, {1: {"shots": {"format": 1}}}, tmp_path)
    assert facts["format"] == 5
    assert [row["t"] for row in trace if row["k"] == "b"] == [round(EPOCH + 0.02, 6)] * 5


@pytest.mark.parametrize("lines", [
    [{"tick": 1, "throttle": 1.1}],
    [{"tick": 1, "gear": "X"}],
    [{"tick": 2}, {"tick": 1}],
    [{"tick": 1, "unknown": 1}],
    [{"tick": 1, "faults": {"unknown": 1}}],
    [{"tick": 1, "faults": {"range_p": -0.1}}],
])
def test_invalid_controls_rejected_before_replay(tmp_path, lines):
    header = {"seed": 18, "epoch": EPOCH, "max_s": 1, "missing": [], "noise": False}
    path = tmp_path / "drive.jsonl"
    path.write_text("\n".join(map(json.dumps, [header, *lines])))
    with pytest.raises(ValueError, match=r"drive\.jsonl [23]줄"):
        load_controls(path, load_definitions())


def test_probabilities_act_at_the_specified_ticks_and_samples(dependencies, tmp_path):
    controls = {0: {"faults": {"range_p": 1, "format_p": 1}}}
    facts, trace = capture_drive(dependencies, 210, controls, tmp_path)
    assert [row["t"] for row in trace if row["k"] == "b"] == [EPOCH] * 5 + [EPOCH + 1] * 5 + [EPOCH + 2] * 5
    assert facts["range"] == 42
    assert facts["format"] == 15
    assert all(row["m"] == "x" for row in trace if row.get("path") in (SPEED_PATH, POWER_PATH))


@pytest.mark.parametrize(("ticks", "last_tick"), [(20, 49), (60, 59)])
def test_random_drop_extends_only_to_minimum(dependencies, tmp_path, ticks, last_tick):
    controls = {0: {"faults": {"drop_p": 1}}}
    facts, trace = capture_drive(dependencies, ticks, controls, tmp_path)
    assert len(facts["drop"]) == 1
    assert facts["drop"][0]["to"] == last_tick / 100
    assert max(row["t"] for row in trace if row["k"] == "f") == round(EPOCH + last_tick / 100, 6)


def test_format_counter_increase_sends_five_per_press(dependencies, tmp_path):
    controls = {20: {"shots": {"format": 2}}, 50: {"shots": {"format": 2}}}
    facts, trace = capture_drive(dependencies, 80, controls, tmp_path)
    assert facts["format"] == 10
    assert [row["t"] for row in trace if row["k"] == "b"] == [round(EPOCH + 0.21, 6)] * 10


def test_range_counter_jump_opens_one_window(dependencies, tmp_path):
    controls = {20: {"shots": {"range": 3}}, 70: {"shots": {"range": 3}}}
    facts, trace = capture_drive(dependencies, 350, controls, tmp_path)
    assert facts["range"] == 10
    assert [row["t"] for row in trace if row.get("m") == "x"] == [
        round(EPOCH + tick / 100, 6) for tick in range(20, 120, 10)
    ]


def test_range_counter_increase_restarts_open_window(dependencies, tmp_path):
    controls = {20: {"shots": {"range": 1}}, 70: {"shots": {"range": 2}}}
    facts, trace = capture_drive(dependencies, 220, controls, tmp_path)
    assert facts["range"] == 15
    assert [row["t"] for row in trace if row.get("m") == "x"] == [
        round(EPOCH + tick / 100, 6) for tick in range(20, 170, 10)
    ]


@pytest.mark.parametrize("seconds", [600, 601])
def test_controls_maximum_duration(tmp_path, seconds):
    header = {"seed": 18, "epoch": EPOCH, "max_s": seconds, "missing": [], "noise": False}
    path = tmp_path / "drive.jsonl"
    path.write_text(json.dumps(header) + "\n")
    if seconds == 601:
        with pytest.raises(ValueError, match=r"^drive\.jsonl 1줄: max_s는 600초 이하여야 합니다\.$"):
            load_controls(path, load_definitions())
    else:
        assert load_controls(path, load_definitions()) == (header, 60_000, {})
