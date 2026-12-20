"""Zenoh 연결 없이 실제 결함 집계와 스크립트 경계를 검사한다."""

import json

import can
import pytest

from controls import load_controls
from mapping import DATA_DIR, GEAR_PATH, POWER_PATH, SPEED_PATH, FaultPlan, FrameMapper, load_dbc, load_definitions
import provider
from provider import replay, scripted_frames

EPOCH = 1767225600.0
PARK_PATH = "Vehicle.Powertrain.Transmission.IsParkLockEngaged"
UNIT_PATH = "Vehicle.Cabin.Infotainment.HMI.SpeedUnit"
EMPTY = {
    "drop": [], "range": 0, "range_unsent": [], "format": 0, "missing": [], "noise": False,
}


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


def test_neutral_extends_drive_without_fault(dependencies, tmp_path, caplog):
    facts, trace = capture_drive(dependencies, 100, {80: {"gear": "N"}}, tmp_path)
    assert facts == EMPTY
    assert max(row["t"] for row in trace if row["k"] == "f") == round(EPOCH + 1.29, 6)
    assert "DI_GEAR_N" not in caplog.text


def test_park_and_neutral_publish_continuously(dependencies, tmp_path):
    facts, trace = capture_drive(dependencies, 200, {50: {"gear": "N"}}, tmp_path)
    assert facts == EMPTY
    expected_times = [EPOCH + tick / 100 for tick in range(0, 200, 10)]
    gears = [row for row in trace if row.get("path") == GEAR_PATH]
    locks = [row for row in trace if row.get("path") == PARK_PATH]
    assert [row["t"] for row in gears] == expected_times
    assert [row["t"] for row in locks] == expected_times
    assert all(type(row["v"]) is int and row["v"] == 0 for row in gears)
    assert all(row["v"] is True for row in locks[:5])
    assert all(row["v"] is False for row in locks[5:])


def test_unmapped_gear_sna_warns_once_per_path(dependencies, caplog):
    mapper = FrameMapper(*dependencies, "normal")
    # 0x118의 21~23번 비트에 DI_GEAR_SNA(7)를 넣는다.
    data = (7 << 21).to_bytes(8, "little")
    for offset in (0.0, 0.1, 0.2):
        frame = can.Message(timestamp=EPOCH + offset, arbitration_id=0x118,
                            data=data, is_extended_id=False)
        assert list(mapper.samples(frame, EPOCH)) == []

    warnings = [r.message for r in caplog.records
                if r.levelname == "WARNING" and "DI_GEAR_SNA" in r.message]
    assert len(warnings) == 2
    for path in (GEAR_PATH, PARK_PATH):
        assert sum(path in message for message in warnings) == 1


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


def test_range_shot_during_speed_drop(dependencies, tmp_path):
    controls = {10: {"faults": {"drop": [599]}}, 23: {"shots": {"range": 1}},
                150: {"faults": {"drop": []}}}
    facts, trace = capture_drive(dependencies, 180, controls, tmp_path)
    assert facts["range"] == 0
    assert facts["range_unsent"] == [{"from": 0.23, "to": 1.23}]
    assert not any(row.get("v") == 999.0 for row in trace)


def test_range_shot_after_partial_speed_drop(dependencies, tmp_path):
    controls = {20: {"faults": {"drop": [599]}, "shots": {"range": 1}},
                70: {"faults": {"drop": []}}}
    facts, trace = capture_drive(dependencies, 130, controls, tmp_path)
    assert facts["range"] == sum(row.get("v") == 999.0 for row in trace) == 5
    assert facts["range_unsent"] == []


def test_range_shot_without_drop(dependencies, tmp_path):
    facts, trace = capture_drive(dependencies, 130, {20: {"shots": {"range": 1}}}, tmp_path)
    assert facts["range"] == sum(row.get("v") == 999.0 for row in trace) == 10
    assert facts["range_unsent"] == []


def test_unsent_range_closes_at_drive_end(dependencies, tmp_path):
    controls = {0: {"faults": {"drop": [599]}}, 80: {"shots": {"range": 1}}}
    facts, _ = capture_drive(dependencies, 100, controls, tmp_path)
    assert facts["range"] == 0
    assert facts["range_unsent"] == [{"from": 0.8, "to": 0.99}]


def test_unsent_range_closes_on_next_shot(dependencies, tmp_path):
    controls = {0: {"faults": {"drop": [599]}}, 15: {"shots": {"range": 1}},
                43: {"shots": {"range": 2}}, 160: {"shots": {"range": 3}},
                180: {"faults": {"drop": []}}}
    facts, _ = capture_drive(dependencies, 270, controls, tmp_path)
    assert facts["range"] == 8
    assert facts["range_unsent"] == [{"from": 0.15, "to": 0.43}, {"from": 0.43, "to": 1.43}]


def test_fixed_range_without_speed_ignores_random_spikes():
    plan = FaultPlan({"range": (30.0, 31.0), "seed": 1, "range_p": 1})
    assert plan.injected(29.999)["range_unsent"] == []
    plan.modify(POWER_PATH, 0, EPOCH + 30, 30)
    facts = plan.injected(60)
    assert facts["range"] == 1
    assert facts["range_unsent"] == [{"from": 30.0, "to": 31.0}]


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


def test_live_replay_and_timeout(tmp_path, dependencies, monkeypatch):
    dbc, definitions = dependencies
    monkeypatch.setattr(provider.time, "time", lambda: EPOCH)
    start = dict(session="demo", seed=12, max_s=300, missing=[], noise=False)
    cmd = dict(session="demo", seq=1, gear="D", throttle=0.6, brake=0,
               faults=dict(noise=True, range_p=0.1), shots=dict(range=1, format=1))

    class CheckedCapture(Capture):
        def put(self, key, raw, **options):
            if key == "ct/control/end":
                assert trace.stat().st_size > 0
                assert load_controls(path, definitions)[1] == 230
            super().put(key, raw, **options)

    results = []
    for index in range(2):
        directory = tmp_path / str(index)
        trace = directory / "demo/provider-trace.jsonl"
        path = directory / "demo/controls.jsonl"
        inputs = {0: [("cmd", dict(cmd, seq=0, gear="P")), ("cmd", cmd)],
                  12: [("cmd", cmd)], 230: [("end", dict(session="demo"))]}
        ticks = iter(range(30000))
        session = CheckedCapture()
        live = provider.LiveDrive(session, start, directory, lambda: inputs.get(next(ticks), ()))
        live.run(dbc, definitions)
        assert session.marker["session"] == "demo"
        results.append(trace.read_bytes())
    assert results[0] == results[1]
    header, count, controls = load_controls(path, definitions)
    assert list(controls) == [0, 200]
    assert controls[0]["gear"] == "D"
    assert controls[200] == dict(tick=200, throttle=0, brake=0.3)
    plan = FaultPlan(header)
    mapper = FrameMapper(dbc, definitions, "drive", plan=plan)
    frames = scripted_frames(dbc, header, count, controls, plan)
    replay(Capture(), frames, mapper, 1, tmp_path / "replayed")
    assert (tmp_path / "replayed").read_bytes() == results[0]


def test_live_idle_stops_after_braking(tmp_path, monkeypatch):
    monkeypatch.setattr(provider, "wait_until", lambda _: None)
    start = dict(session="idle", seed=1, max_s=300, missing=[], noise=False)
    live = provider.LiveDrive(Capture(), start, tmp_path, lambda: ())
    assert all(live.before_tick(tick) for tick in range(3200))
    assert live.controls == {200: dict(tick=200, throttle=0, brake=0.3)}
    assert not live.before_tick(3200)


def test_live_cmd_and_end_same_tick(tmp_path, dependencies):
    from hashlib import sha256

    dbc, definitions = dependencies
    start = dict(session="same_tick", seed=18, max_s=300, missing=[], noise=False)
    cmd = dict(session=start["session"], seq=1, throttle=0.6, brake=0, gear="D",
               faults={}, shots={})
    inputs = iter([
        [("cmd", cmd)],
        [("cmd", dict(cmd, seq=2, brake=1)), ("end", dict(session=start["session"], reason="user"))],
    ])
    session = Capture()
    live = provider.LiveDrive(session, start, tmp_path, lambda: next(inputs))
    live.run(dbc, definitions)
    header, ticks, controls = load_controls(live.output / "controls.jsonl", definitions)
    assert ticks == 1 and list(controls) == [0]
    assert session.marker["reason"] == "user"
    plan = FaultPlan(header)
    frames = scripted_frames(dbc, header, ticks, controls, plan)
    mapper = FrameMapper(dbc, definitions, "drive", plan=plan)
    replay(Capture(), frames, mapper, 1, tmp_path / "replayed")
    original = (live.output / "provider-trace.jsonl").read_bytes()
    assert sha256(original).digest() == sha256((tmp_path / "replayed").read_bytes()).digest()


@pytest.mark.parametrize(("ticks", "reason"), [(2, "limit"), (3200, "idle")])
def test_live_provider_end_reason(tmp_path, dependencies, ticks, reason):
    session = Capture()
    start = dict(session="demo", seed=1, max_s=300 if reason == "idle" else 0.02,
                 missing=[], noise=False)
    live = provider.LiveDrive(session, start, tmp_path, lambda: ())
    live.run(*dependencies)
    assert session.marker["reason"] == reason
    assert live.ticks == ticks


def test_live_ignores_invalid_drive_messages(tmp_path, dependencies, monkeypatch, caplog):
    from types import SimpleNamespace

    def sample(kind, raw):
        return SimpleNamespace(key_expr=f"ct/drive/{kind}",
                               payload=SimpleNamespace(to_bytes=lambda: raw))

    start = dict(session="demo", seed=1, max_s=1, missing=[], noise=False)
    cmd = dict(session="demo", seq=1, gear="D", throttle=0.6, brake=0, faults={}, shots={})
    messages = iter([
        sample("start", b"{}"), sample("start", b'{"session":"demo"}'),
        sample("start", json.dumps(start).encode()), sample("cmd", b"invalid_payload"),
        sample("cmd", b'{"session":"demo","seq":5}'),
        sample("cmd", json.dumps(dict(cmd, faults=None)).encode()),
        sample("cmd", json.dumps(cmd).encode()), None,
        sample("end", b'{"session":"demo","reason":"user"}'), None,
    ])

    class StopLoop(Exception):
        pass

    def receive():
        try:
            return next(messages)
        except StopIteration:
            raise StopLoop

    session = Capture()
    session.declare_subscriber = lambda _: SimpleNamespace(try_recv=receive)
    monkeypatch.setattr(provider, "Path", lambda _: tmp_path)
    with pytest.raises(StopLoop):
        provider.serve_live(session, *dependencies)
    assert session.marker["reason"] == "user"
    assert load_controls(tmp_path / "demo/controls.jsonl", dependencies[1])[2][0]["gear"] == "D"
    assert len([r for r in caplog.records if "ct/drive/" in r.message]) == 5
    assert "invalid_payload" not in caplog.text


class ShiftCapture(Capture):
    def __init__(self):
        super().__init__()
        self.rejections = []

    def put(self, key, raw, **options):
        if key == "ct/live/reject":
            self.rejections.append(json.loads(raw))
        super().put(key, raw, **options)


def test_live_gear_rejection_throttled(tmp_path, dependencies, monkeypatch):
    import vehicle

    class MovingVehicle(vehicle.Vehicle):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.speed = 40 / 3.6
            self.gear = "D"

    monkeypatch.setattr(vehicle, "Vehicle", MovingVehicle)
    session = ShiftCapture()
    start = dict(session="moving", seed=1, max_s=1.1, missing=[], noise=False)
    requests = dict.fromkeys(range(10), "R")
    requests.update({49: "R", 50: "R", 51: "N", 52: "D"})
    ticks = iter(range(110))

    def poll():
        tick = next(ticks)
        if tick in (10, 50):
            assert len(session.rejections) == 1
        if tick == 51:
            assert len(session.rejections) == 2
        if tick in requests:
            yield "cmd", dict(session="moving", seq=tick, throttle=0, brake=0,
                              gear=requests[tick], faults={}, shots={})

    provider.LiveDrive(session, start, tmp_path, poll).run(*dependencies)
    expected = {"session": "moving", "why": "gear", "from": "D", "to": "R", "kmh": 40.0}
    assert session.rejections == [expected, dict(expected, kmh=38.3)]


def test_live_gear_rejection_per_pair(tmp_path):
    session = ShiftCapture()
    start = dict(session="pairs", seed=1, max_s=1, missing=[], noise=False)
    live = provider.LiveDrive(session, start, tmp_path, lambda: ())
    for tick, gear in enumerate(("R", "P", "R", "P")):
        live.reject_gear(tick, "D", gear, 40)
    assert [event["to"] for event in session.rejections] == ["R", "P"]


def test_live_rejection_keeps_signed_speed(tmp_path):
    session = ShiftCapture()
    start = dict(session="reverse", seed=1, max_s=1, missing=[], noise=False)
    live = provider.LiveDrive(session, start, tmp_path, lambda: ())
    live.reject_gear(50, "N", "D", -12.36)
    assert session.rejections == [
        {"session": "reverse", "why": "gear", "from": "N", "to": "D", "kmh": -12.4},
    ]


def test_scripted_gear_rejection_is_silent(dependencies, caplog):
    dbc, definitions = dependencies
    header = dict(epoch=EPOCH, seed=1)
    controls = {0: dict(gear="D", throttle=1), 100: dict(gear="R")}
    plan = FaultPlan(header)
    frames = scripted_frames(dbc, header, 110, controls, plan)
    session = ShiftCapture()
    replay(session, frames, FrameMapper(dbc, definitions, "drive", plan=plan), 1)
    assert "D → R 전환 거부" in caplog.text
    assert session.rejections == []
