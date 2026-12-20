"""선택한 VSS 신호 정의를 읽고 DBC 프레임을 발행 표본으로 바꾼다."""

from collections import deque
import json
import logging
from pathlib import Path
import random

CAN_IDS = (0x118, 0x266, 0x257)
MIN_TICKS = 50
DATA_DIR = Path("/data")
SPEED_PATH = "Vehicle.Speed"
POWER_PATH = "Vehicle.Powertrain.ElectricMotor.Power"
GEAR_PATH = "Vehicle.Powertrain.Transmission.CurrentGear"
SIGNAL_PATHS = (
    SPEED_PATH,
    POWER_PATH,
    GEAR_PATH,
    "Vehicle.Powertrain.Transmission.IsParkLockEngaged",
    "Vehicle.Cabin.Infotainment.HMI.SpeedUnit",
)
FILE_PLANS = {
    "normal": {},
    "drop": {"drop": {0x257: 30.0}},
    "out_of_range": {"range": (30.0, 31.0)},
    "missing": {"missing": [GEAR_PATH]},
    "bad_format": {"format": [30.0]},
    "noise": {"seed": 2026121701, "noise": True},
    "noise_heavy": {"seed": 2026121702, "range_p": 0.03},
    "combined": {"drop": {0x266: 40.0}, "range": (30.0, 31.0), "format": [30.0]},
}
CONVERTERS = {"int8": round, "int16": round, "boolean": bool, "float": float, "string": str}


def load_scenarios():
    path = Path(__file__).with_name("expected.json")
    return json.loads(path.read_text(encoding="utf-8")).keys()


def load_definitions(path=DATA_DIR / "vss_dbc.json"):
    root = json.loads(path.read_text(encoding="utf-8"))["Vehicle"]
    definitions = {}
    for signal_path in SIGNAL_PATHS:
        node = root
        for segment in signal_path.split(".")[1:]:
            node = node["children"][segment]
        definitions[signal_path] = node
    return definitions


def load_dbc(path=DATA_DIR / "Model3CAN.dbc"):
    import cantools

    try:
        return cantools.database.load_file(path)
    except cantools.database.UnsupportedDatabaseFormatError:
        logging.warning("DBC 기본 로드 실패, strict=False로 다시 시도합니다.")
        return cantools.database.load_file(path, strict=False)


class FaultPlan:
    """기록 또는 틱 조작에서 결함을 예약하고 실제 적용 내역을 모은다."""

    def __init__(self, settings):
        self.fixed_drop = settings.get("drop", {})
        self.range_window = settings.get("range", (0.0, 0.0))
        self.range_sent = False
        self.range_unsent = []
        self.format_times = deque((due, 1) for due in settings.get("format", ()))
        self.missing = set(settings.get("missing", ()))
        self.noise = settings.get("noise", False)
        self.rng = random.Random(settings["seed"]) if "seed" in settings else None
        self.faults = {"range_p": settings.get("range_p", 0)}
        self.shots = {"range": 0, "format": 0}
        self.drop_until = {}
        self.drop_since = {}
        self.open_drops = {}
        self.drops = []
        self.neutral_since = None
        self.neutral = []
        self.range_count = self.format_count = 0
        self.missing_paths = set()
        self.noise_applied = False

    def _roll(self, probability):
        return probability > 0 and self.rng.random() < probability

    def _advance_drop(self, tick, *, random_faults):
        for can_id in self.faults.get("drop", ()):
            if can_id not in self.drop_until:
                self.drop_since[can_id] = tick
                self.drop_until[can_id] = tick + MIN_TICKS
            self.drop_until[can_id] = max(self.drop_until[can_id], tick + 1)
        if random_faults and self._roll(self.faults.get("drop_p", 0)):
            can_id = self.rng.choice(CAN_IDS)
            self.drop_since.setdefault(can_id, tick)
            self.drop_until[can_id] = tick + 100
        for can_id, until in list(self.drop_until.items()):
            if tick >= until:
                del self.drop_until[can_id]
                del self.drop_since[can_id]
                if event := self.open_drops.pop(can_id, None):
                    self.drops.append({**event, "to": until / 100})

    def _unsent_range(self, elapsed):
        start, stop = self.range_window
        if self.range_sent or start >= stop or elapsed < start:
            return None
        # 속도 프레임이 전부 끊겨도 다음 누름이나 주행 종료 때 원래 만료 시각을 지킨다.
        return {"from": round(start, 2), "to": round(min(stop, elapsed), 2)}

    def advance(self, tick, control, gear, *, allow_random=True):
        """한 틱의 조작을 첫 프레임 전에 적용한다."""
        elapsed = tick / 100
        self.faults = control.get("faults", self.faults)
        random_faults = allow_random and tick % 100 == 0
        self._advance_drop(tick, random_faults=random_faults)
        if random_faults and self._roll(self.faults.get("format_p", 0)):
            self.format_times.append((elapsed, 1))
        shots = control.get("shots", {})
        for name in ("range", "format"):
            total = shots.get(name, 0)
            increase = total - self.shots[name]
            if increase <= 0:
                continue
            self.shots[name] = total
            if name == "range":
                if unsent := self._unsent_range(elapsed):
                    self.range_unsent.append(unsent)
                self.range_window = (elapsed, (tick + 100) / 100)
                self.range_sent = False
            else:
                self.format_times.append(((tick + 1) / 100, increase))
        if gear == "N" and self.neutral_since is None:
            self.neutral_since = elapsed
        if gear != "N" and self.neutral_since is not None:
            self.neutral.append({"from": self.neutral_since, "to": elapsed})
            self.neutral_since = None

    def needs_tick(self, tick):
        return bool(self.format_times) or any(
            tick - start < MIN_TICKS for start in self.drop_since.values()
        )

    def drop_start(self, can_id, elapsed):
        if can_id in self.drop_since:
            return self.drop_since[can_id] / 100
        start = self.fixed_drop.get(can_id)
        return start if start is not None and elapsed >= start else None

    def record_drop(self, can_id, start, paths):
        self.open_drops.setdefault(can_id, {"id": can_id, "from": start, "paths": paths})

    def due_format(self, elapsed):
        while self.format_times and self.format_times[0][0] <= elapsed:
            due, presses = self.format_times.popleft()
            for _ in range(presses):
                yield due

    def record_format(self, count):
        self.format_count += count

    def modify(self, path, value, ts, elapsed):
        forced = path == SPEED_PATH and self.range_window[0] <= elapsed < self.range_window[1]
        spike = path in (SPEED_PATH, POWER_PATH) and self._roll(self.faults.get("range_p", 0))
        if self.faults.get("noise", self.noise):
            if path == SPEED_PATH:
                value = max(0.0, value + self.rng.uniform(-0.5, 0.5))
            elif path == POWER_PATH:
                value = round(value + self.rng.uniform(-2, 2))
            ts += self.rng.uniform(0, 0.08)
            self.noise_applied = True
        if spike:
            value += 400 if path == SPEED_PATH else self.rng.choice((-800, 800))
        if forced:
            value = 999.0
            self.range_sent = True
        marked = forced or spike
        self.range_count += int(marked)
        return value, ts, "x" if marked else ""

    def injected(self, elapsed):
        end = round(elapsed, 2)
        drops = self.drops + [{**event, "to": end} for event in self.open_drops.values()]
        unsent = self.range_unsent.copy()
        if window := self._unsent_range(round(elapsed, 6)):
            unsent.append(window)
        neutral = self.neutral.copy()
        if self.neutral_since is not None:
            neutral.append({"from": self.neutral_since, "to": end})
        return {
            "drop": sorted(drops, key=lambda event: (event["from"], event["id"])),
            "gear_n": neutral,
            "range": self.range_count,
            "range_unsent": unsent,
            "format": self.format_count,
            "missing": sorted(self.missing_paths),
            "noise": self.noise_applied,
        }


class FrameMapper:
    """프레임을 해석하고 신호별 기록 시각으로 발행 주기를 제한한다."""

    def __init__(self, dbc, definitions, scenario, *, plan=None):
        self.dbc = dbc
        self.definitions = definitions
        self.scenario = scenario
        self.plan = plan if plan is not None else FaultPlan(FILE_PLANS.get(scenario, {}))
        self.last_sent = {}
        self.warned_choices = set()
        self.paths_by_id = {}

    def samples(self, frame, first_ts):
        _, samples = self.map_frame(frame, first_ts)
        for sample, _ in samples:
            yield sample

    def map_frame(self, frame, first_ts):
        """프레임 폐기 여부와 (발행 표본, 값 변경 표시) 반복자를 돌려준다."""
        can_id = frame.arbitration_id
        # candump 기록의 마이크로초 정밀도로 경계의 부동소수점 오차를 없앤다.
        elapsed = round(frame.timestamp - first_ts, 6)
        if (start := self.plan.drop_start(can_id, elapsed)) is not None:
            if can_id not in self.paths_by_id:
                signals = {signal.name for signal in self.dbc.get_message_by_frame_id(can_id).signals}
                self.paths_by_id[can_id] = [
                    path for path, definition in self.definitions.items()
                    if definition["dbc2vss"]["signal"] in signals
                ]
            self.plan.record_drop(can_id, start, self.paths_by_id[can_id])
            return True, iter(())
        return False, self._marked_samples(frame, elapsed)

    def _marked_samples(self, frame, elapsed):
        ts = frame.timestamp
        decoded = self.dbc.decode_message(
            frame.arbitration_id, frame.data, decode_choices=True
        )
        for path, definition in self.definitions.items():
            binding = definition["dbc2vss"]
            signal = binding["signal"]
            if signal not in decoded:
                continue
            value = decoded[signal]
            transform = binding.get("transform")
            if transform:
                choice = str(value)
                for entry in transform["mapping"]:
                    if choice == entry["from"]:
                        value = entry["to"]
                        break
                else:
                    if (path, choice) not in self.warned_choices:
                        logging.warning("%s: 매핑에 없는 값 %s (ts=%.6f)", path, choice, ts)
                        self.warned_choices.add((path, choice))
                    continue
            last_ts = self.last_sent.get(path)
            if last_ts is not None and round(ts - last_ts, 6) < binding["interval_ms"] / 1000:
                continue

            value = CONVERTERS[definition["datatype"]](value)
            if path in self.plan.missing:
                self.plan.missing_paths.add(path)
                continue
            self.last_sent[path] = ts
            value, sample_ts, mark = self.plan.modify(path, value, ts, elapsed)
            yield {"path": path, "value": value, "ts": sample_ts}, mark
