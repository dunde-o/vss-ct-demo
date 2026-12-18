"""선택한 VSS 신호 정의를 읽고 DBC 프레임을 발행 표본으로 바꾼다."""

import json
import logging
from pathlib import Path
import random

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
NOISE_SEEDS = {"noise": 2026121701, "noise_heavy": 2026121702}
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


class FrameMapper:
    """프레임을 해석하고 신호별 기록 시각으로 발행 주기를 제한한다."""

    def __init__(self, dbc, definitions, scenario):
        self.dbc = dbc
        self.definitions = definitions
        self.scenario = scenario
        self.last_sent = {}
        self.rng = random.Random(NOISE_SEEDS[scenario]) if scenario in NOISE_SEEDS else None

    def _noisy_sample(self, path, value, ts):
        mark = ""
        if self.scenario == "noise":
            if path == SPEED_PATH:
                value = max(0.0, value + self.rng.uniform(-0.5, 0.5))
            elif path == POWER_PATH:
                value = round(value + self.rng.uniform(-2, 2))
            ts += self.rng.uniform(0, 0.08)
        elif path in (SPEED_PATH, POWER_PATH) and self.rng.random() < 0.03:
            value += 400 if path == SPEED_PATH else self.rng.choice((-800, 800))
            mark = "x"
        return value, ts, mark

    def samples(self, frame, first_ts):
        _, samples = self.map_frame(frame, first_ts)
        for sample, _ in samples:
            yield sample

    def map_frame(self, frame, first_ts):
        """프레임 폐기 여부와 (발행 표본, 값 변경 표시) 반복자를 돌려준다."""
        ts = frame.timestamp
        # candump 기록의 마이크로초 정밀도로 경계의 부동소수점 오차를 없앤다.
        elapsed = round(ts - first_ts, 6)
        if self.scenario == "drop" and frame.arbitration_id == 0x257 and elapsed >= 30:
            return True, iter(())
        if self.scenario == "combined" and frame.arbitration_id == 0x266 and elapsed >= 40:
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
                    logging.warning("%s: 매핑에 없는 값 %s (ts=%.6f)", path, choice, ts)
                    continue
            last_ts = self.last_sent.get(path)
            if last_ts is not None and round(ts - last_ts, 6) < binding["interval_ms"] / 1000:
                continue

            value = CONVERTERS[definition["datatype"]](value)
            if self.scenario == "missing" and path == GEAR_PATH:
                continue
            mark = ""
            if self.scenario in ("out_of_range", "combined") and path == SPEED_PATH:
                if 30 <= elapsed < 31:
                    value = 999.0
                    mark = "x"
            self.last_sent[path] = ts
            sample_ts = ts
            if self.rng is not None:
                value, sample_ts, mark = self._noisy_sample(path, value, ts)
            yield {"path": path, "value": value, "ts": sample_ts}, mark
