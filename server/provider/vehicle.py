"""조작을 10 ms 간격의 차량 상태와 CAN 프레임으로 바꾼다."""

import logging

import can

from mapping import CAN_IDS, DATA_DIR, MIN_TICKS

GEARS = {"P": 1, "R": 2, "N": 3, "D": 4}
SPEED_LIMITS = {"D": 200 / 3.6, "R": 30 / 3.6}


class Vehicle:
    def __init__(self, on_shift_rejected=None):
        self.on_shift_rejected = on_shift_rejected
        self.speed = 0.0
        self.gear = "P"
        self.throttle = self.brake = 0.0
        self.power = 0.0
        self.neutral_since = 0
        self.requested_gear = None

    def _shift(self, tick):
        gear = self.requested_gear
        if gear is None:
            return
        if self.gear == "N" and gear != "N" and tick - self.neutral_since < MIN_TICKS:
            return
        self.requested_gear = None
        if gear == self.gear:
            return
        kmh = self.speed * 3.6
        if gear == "N":
            self.neutral_since = tick
        elif ((gear == "R" and kmh >= 2) or (gear == "D" and kmh <= -2)
              or (gear == "P" and abs(kmh) >= 2)):
            logging.warning("%s틱: %.2f km/h에서 %s → %s 전환 거부", tick,
                            kmh, self.gear, gear)
            if self.on_shift_rejected is not None:
                self.on_shift_rejected(tick, self.gear, gear, kmh)
            return
        self.gear = gear

    def step(self, tick, control):
        self.throttle = control.get("throttle", self.throttle)
        self.brake = control.get("brake", self.brake)
        self.requested_gear = control.get("gear", self.requested_gear)
        self._shift(tick)
        if self.gear == "P":
            self.speed = self.power = 0.0
            return

        speed = abs(self.speed)
        # 저속에서 반대 기어를 선택해도 먼저 멈춘 뒤 다음 틱부터 반대 방향으로 가속한다.
        reverse = self.speed < 0 or (self.speed == 0 and self.gear == "R")
        drive_force = 0.0
        if self.gear in SPEED_LIMITS and self.throttle > 0:
            drive_force = min(7000 * self.throttle, 180000 * self.throttle / max(speed, 1))
        elif self.gear == "D" and speed * 3.6 > 5:
            drive_force = -min(1500, 60000 / speed)
        resistance = 0.4 * speed ** 2 + 200 if speed > 0 else 0.0
        self.power = max(-60.0, min(180.0, drive_force * speed / 1000))
        if drive_force > 0 and reverse != (self.gear == "R"):
            drive_force = -drive_force
        force = drive_force - resistance - 12000 * self.brake
        speed = max(0.0, speed + force / 1800 * 0.01)
        if self.gear in SPEED_LIMITS:
            speed = min(speed, SPEED_LIMITS[self.gear])
        self.speed = -speed if reverse else speed


def _templates(dbc, recording):
    templates = {}
    with can.CanutilsLogReader(recording) as frames:
        for frame in frames:
            can_id = frame.arbitration_id
            if can_id in CAN_IDS and can_id not in templates:
                values = dbc.decode_message(can_id, frame.data, decode_choices=False)
                for name in values:
                    if "Checksum" in name or "CRC" in name:
                        values[name] = 0
                templates[can_id] = values
                if len(templates) == len(CAN_IDS):
                    return templates
    raise ValueError("기록에서 가상 차량에 필요한 CAN 프레임을 찾지 못했습니다.")


def drive_frames(dbc, controls, ticks, epoch, *, extend=None, before_tick=None,
                 on_shift_rejected=None, recording=DATA_DIR / "candump-60s.log"):
    """틱 번호, CAN 프레임, 적용된 기어를 발행 순서대로 돌려준다."""
    vehicle = Vehicle(on_shift_rejected=on_shift_rejected)
    templates = _templates(dbc, recording)
    counters = {
        can_id: [name for name in values if "Counter" in name]
        for can_id, values in templates.items()
    }
    tick = 0
    while True:
        if tick < ticks and before_tick is not None and not before_tick(tick):
            ticks = tick
        if tick >= ticks and not (
            (vehicle.gear == "N" and tick - vehicle.neutral_since < MIN_TICKS)
            or (extend is not None and extend(tick))
        ):
            break
        vehicle.step(tick, controls.get(tick, {}))
        changes = {
            0x118: {
                "DI_gear": GEARS[vehicle.gear],
                "DI_accelPedalPos": vehicle.throttle * 100,
                "DI_brakePedalState": int(vehicle.brake > 0),
            },
            0x266: {"RearPower266": vehicle.power},
            0x257: {
                "DI_vehicleSpeed": max(-40.0, min(285.0, vehicle.speed * 3.6)),
                "DI_uiSpeed": round(abs(vehicle.speed) * 3.6),
                "DI_uiSpeedUnits": 1,
            },
        }
        for can_id in CAN_IDS if tick % 2 == 0 else CAN_IDS[:2]:
            values = templates[can_id]
            values.update(changes[can_id])
            for name in counters[can_id]:
                values[name] = (values[name] + 1) % 16
            frame = can.Message(
                timestamp=round(epoch + tick / 100, 6),
                arbitration_id=can_id,
                data=dbc.encode_message(can_id, values, strict=False),
                is_extended_id=False,
            )
            yield tick, frame, vehicle.gear
        tick += 1
