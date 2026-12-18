"""주행 조작 JSONL을 검증하고 틱별 상태를 읽는다."""

from decimal import Decimal
import json
import math
from pathlib import Path

from mapping import CAN_IDS

DRIVES_DIR = Path("/drives")
HEADER_KEYS = {"seed", "epoch", "max_s", "missing", "noise"}
CONTROL_KEYS = {"tick", "throttle", "brake", "gear", "faults", "shots"}
FAULT_KEYS = {"drop", "drop_p", "range_p", "format_p", "noise"}
SHOT_KEYS = {"range", "format"}


def _keys(value, allowed):
    if not isinstance(value, dict):
        raise ValueError("JSON 객체가 필요합니다.")
    if unknown := value.keys() - allowed:
        raise ValueError(f"알 수 없는 키 {', '.join(repr(key) for key in sorted(unknown))}")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _header(header, paths):
    _keys(header, HEADER_KEYS)
    if header.keys() != HEADER_KEYS:
        raise ValueError("머리에 seed, epoch, max_s, missing, noise가 필요합니다.")
    if type(header["seed"]) is not int or not _number(header["epoch"]):
        raise ValueError("seed는 정수, epoch은 유한한 숫자여야 합니다.")
    seconds = header["max_s"]
    if not _number(seconds) or seconds <= 0:
        raise ValueError("max_s는 유한한 양수여야 합니다.")
    if seconds > 600:
        raise ValueError("max_s는 600초 이하여야 합니다.")
    ticks = Decimal(str(seconds)) * 100
    if ticks != int(ticks):
        raise ValueError("max_s는 0.01초 단위여야 합니다.")
    if not isinstance(header["missing"], list) or any(
        not isinstance(path, str) or path not in paths for path in header["missing"]
    ):
        raise ValueError("missing에는 정의된 VSS 경로 목록이 필요합니다.")
    if type(header["noise"]) is not bool:
        raise ValueError("noise는 불리언이어야 합니다.")
    return int(ticks)


def _fraction(data, name):
    if name in data and (not _number(data[name]) or not 0 <= data[name] <= 1):
        raise ValueError(f"{name}은 0~1 숫자여야 합니다.")


def _control(control, ticks, previous_tick):
    _keys(control, CONTROL_KEYS)
    tick = control.get("tick")
    if type(tick) is not int or not 0 <= tick < ticks:
        raise ValueError("tick은 주행 길이 안의 0 이상 정수여야 합니다.")
    if tick < previous_tick:
        raise ValueError("tick이 줄었습니다.")
    for name in ("throttle", "brake"):
        _fraction(control, name)
    if "gear" in control and control["gear"] not in ("P", "R", "N", "D"):
        raise ValueError("gear는 P, R, N, D 중 하나여야 합니다.")
    if "faults" in control:
        faults = control["faults"]
        _keys(faults, FAULT_KEYS)
        drop = faults.get("drop", [])
        if not isinstance(drop, list) or any(type(item) is not int or item not in CAN_IDS for item in drop):
            raise ValueError("drop에는 지원하는 CAN ID 목록이 필요합니다.")
        for name in ("drop_p", "range_p", "format_p"):
            _fraction(faults, name)
        if "noise" in faults and type(faults["noise"]) is not bool:
            raise ValueError("faults.noise는 불리언이어야 합니다.")
    if "shots" in control:
        _keys(control["shots"], SHOT_KEYS)
        if any(type(value) is not int or value < 0 for value in control["shots"].values()):
            raise ValueError("shots 누계는 0 이상 정수여야 합니다.")
    return tick


def load_controls(path, paths):
    """머리, 기본 주행 틱 수, 틱별 최종 조작을 돌려준다."""
    controls = {}
    line_number = 1
    try:
        with path.open(encoding="utf-8") as stream:
            header = json.loads(stream.readline())
            ticks = _header(header, paths)
            tick = -1
            for line_number, line in enumerate(stream, 2):
                control = json.loads(line)
                tick = _control(control, ticks, tick)
                controls.setdefault(tick, {}).update(control)
    except (OSError, ValueError, OverflowError) as error:
        raise ValueError(f"{path.name} {line_number}줄: {error}") from error
    return header, ticks, controls
