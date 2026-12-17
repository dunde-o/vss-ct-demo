"""선택한 VSS 신호 정의를 읽고 DBC 프레임을 발행 표본으로 바꾼다."""

import json
import logging
from pathlib import Path

DATA_DIR = Path("/data")
SPEED_PATH = "Vehicle.Speed"
SIGNAL_PATHS = (
    SPEED_PATH,
    "Vehicle.Powertrain.ElectricMotor.Power",
    "Vehicle.Powertrain.Transmission.CurrentGear",
    "Vehicle.Powertrain.Transmission.IsParkLockEngaged",
    "Vehicle.Cabin.Infotainment.HMI.SpeedUnit",
)
SCENARIOS = ("normal", "drop", "out_of_range")
CONVERTERS = {"int8": round, "int16": round, "boolean": bool, "float": float, "string": str}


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

    def samples(self, frame, first_ts):
        ts = frame.timestamp
        # candump 기록의 마이크로초 정밀도로 경계의 부동소수점 오차를 없앤다.
        elapsed = round(ts - first_ts, 6)
        if self.scenario == "drop" and frame.arbitration_id == 0x257 and elapsed >= 30:
            return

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
            if self.scenario == "out_of_range" and path == SPEED_PATH and 30 <= elapsed < 31:
                value = 999.0
            self.last_sent[path] = ts
            yield {"path": path, "value": value, "ts": ts}
