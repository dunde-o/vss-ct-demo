"""CAN 기록이나 가상 차량에서 다섯 VSS 신호와 종료 표식을 발행한다."""

import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import time

import can
import zenoh

from controls import DRIVES_DIR, _control, _header, load_controls
from mapping import DATA_DIR, SIGNAL_PATHS, SPEED_PATH, FaultPlan, FrameMapper, load_dbc, load_definitions, load_scenarios
from vehicle import drive_frames


def put_json(session, key, payload, *, drop=False):
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    session.put(
        key,
        raw,
        encoding=zenoh.Encoding.APPLICATION_JSON,
        congestion_control=zenoh.CongestionControl.DROP if drop else zenoh.CongestionControl.BLOCK,
    )
    return raw


def put_bad_format(session, ts, trace):
    key = SPEED_PATH.replace(".", "/")
    raw = "JSON 아님"
    session.put(key, raw, congestion_control=zenoh.CongestionControl.BLOCK)
    trace.append({"k": "b", "t": ts, "key": key, "raw": raw})
    for payload in (
        {"path": SPEED_PATH, "value": 0.0},
        {"path": SPEED_PATH, "ts": ts},
        {"path": "Vehicle.SpeedX", "value": 0.0, "ts": ts},
        [],
    ):
        raw = put_json(session, key, payload)
        trace.append({"k": "b", "t": ts, "key": key, "raw": raw})
    return 5


def write_trace(path, trace, *, required=False):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as output:
            for record in trace:
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as error:
        if required:
            raise
        logging.warning("provider 처리 기록을 쓰지 못했습니다: %s", error)


def wait_until(deadline):
    delay = deadline - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def replay(session, frames, mapper, speed, trace_path=None, *, include_injected=False, live=None):
    published = dict.fromkeys(mapper.definitions, 0)
    trace = []
    recording_start = recording_end = first_ts = last_ts = None
    started = live.started if live else time.monotonic()
    for frame in frames:
        ts = frame.timestamp
        if recording_start is None:
            recording_start = ts
        # 첫 프레임 기준으로 예약해 sleep과 프레임 처리 비용이 쌓이지 않게 한다.
        elapsed = round(ts - recording_start, 6)
        if live and elapsed >= live.next_view / 10:
            live.flush(trace)
        for due in mapper.plan.due_format(elapsed):
            wait_until(started + due / speed)
            sent = put_bad_format(session, round(recording_start + due, 6), trace)
            mapper.plan.record_format(sent)
        wait_until(started + (ts - recording_start) / speed)
        dropped, samples = mapper.map_frame(frame, recording_start)
        frame_record = {
            "k": "f", "t": ts, "id": frame.arbitration_id,
            "d": frame.data.hex().upper(), "a": "d" if dropped else "i",
        }
        trace.append(frame_record)
        for sample, mark in samples:
            path = sample["path"]
            put_json(session, path.replace(".", "/"), sample)
            frame_record["a"] = "s"
            published[path] += 1
            sample_ts = sample["ts"]
            trace.append({"k": "p", "t": sample_ts, "path": path, "v": sample["value"], "m": mark})
            if first_ts is None:
                first_ts = last_ts = sample_ts
            else:
                last_ts = max(last_ts, sample_ts)
        recording_end = ts
    if recording_end is None:
        raise ValueError("재생할 CAN 프레임이 없습니다.")
    marker = {
        "published": published,
        "first_ts": first_ts,
        "last_ts": last_ts if last_ts is not None else recording_end,
    }
    if include_injected:
        marker["injected"] = mapper.plan.injected(recording_end - recording_start)
    if live:
        live.finish(trace, marker)
    put_json(session, "ct/control/end", marker)
    if live:
        return
    if trace_path is not None:
        write_trace(trace_path, trace)
    time.sleep(0.5)
    logging.info("발행 완료: %s", json.dumps(published, ensure_ascii=False))


def scripted_frames(dbc, header, ticks, controls, plan, *, live=None):
    previous_tick = -1
    for tick, frame, gear in drive_frames(
        dbc, controls, ticks, header["epoch"], extend=plan.needs_tick,
        before_tick=live.before_tick if live else None,
        on_shift_rejected=live.reject_gear if live else None,
    ):
        if tick != previous_tick:
            plan.advance(tick, controls.get(tick, {}), gear, allow_random=tick < (live.ticks if live else ticks))
            previous_tick = tick
        yield frame


# 웹의 PATH_NAMES 순서
VIEW_PATHS = (SIGNAL_PATHS[0], SIGNAL_PATHS[4], *SIGNAL_PATHS[1:4])


class LiveDrive:
    def __init__(self, session, start, output, poll):
        self.session = session
        self.id = start["session"]
        self.output = output / self.id
        self.poll = poll
        self.started = time.monotonic()
        self.header = {key: start[key] for key in ("seed", "max_s", "missing", "noise")}
        self.header["epoch"] = round(time.time(), 6)
        self.ticks = min(30000, _header(self.header, SIGNAL_PATHS))
        self.reason = "limit"
        self.controls = {}
        self.seq = -1
        self.last_cmd = 0
        self.next_view = 1
        self.offset = 0
        self.last_rejection = {}

    def reject_gear(self, tick, current, requested, kmh):
        pair = (current, requested)
        previous = self.last_rejection.get(pair)
        if previous is not None and tick - previous < 50:
            return
        self.last_rejection[pair] = tick
        put_json(self.session, "ct/live/reject", {
            "session": self.id, "why": "gear", "from": current, "to": requested, "kmh": round(kmh, 1),
        })

    def before_tick(self, tick):
        if tick >= self.ticks:
            return False
        wait_until(self.started + tick / 100)
        for kind, message in self.poll():
            if message["session"] != self.id:
                continue
            if kind == "end":
                self.reason = "limit" if message.get("reason") == "limit" else "user"
                # 연장 틱에도 종료 경계의 조작이 적용되지 않게 한다.
                self.controls.pop(tick, None)
                self.ticks = max(1, tick)
                return tick == 0
            if kind != "cmd":
                continue
            try:
                seq = message["seq"]
                if type(seq) is not int:
                    raise TypeError
                if seq <= self.seq:
                    continue
                control = dict(tick=tick, **{
                    key: message[key] for key in ("throttle", "brake", "gear", "faults", "shots")
                })
                _control(control, self.ticks, tick)
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                logging.warning("ct/drive/cmd 무시: %s", type(error).__name__)
                continue
            self.seq = seq
            self.last_cmd = tick
            self.controls[tick] = control
        idle = tick - self.last_cmd
        if idle == 200:
            self.controls[tick] = dict(tick=tick, throttle=0, brake=0.3)
        if idle >= 3200:
            self.reason = "idle"
            self.ticks = tick
        return tick < self.ticks

    def flush(self, trace):
        batch = dict(session=self.id, sim=self.next_view / 10, can=[], vss=[], bad=[])
        for row in trace[self.offset:]:
            t = round(row["t"] - self.header["epoch"], 3)
            if row["k"] == "f":
                batch["can"].append([t, row["id"], row["d"], row["a"]])
            elif row["k"] == "p":
                batch["vss"].append([t, VIEW_PATHS.index(row["path"]), row["v"], row["m"]])
            else:
                batch["bad"].append([t, row["key"], row["raw"]])
        self.offset = len(trace)
        self.next_view += 1
        put_json(self.session, "ct/view/tick", batch, drop=True)

    def finish(self, trace, marker):
        self.flush(trace)
        # 실제 기본 틱 수를 저장한다. 중립·결함 유지 연장은 재생할 때 다시 계산한다.
        self.header["max_s"] = self.ticks / 100
        write_trace(self.output / "provider-trace.jsonl", trace, required=True)
        write_trace(self.output / "controls.jsonl", [self.header, *self.controls.values()], required=True)
        marker.update(session=self.id, reason=self.reason)

    def run(self, dbc, definitions):
        plan = FaultPlan(self.header)
        mapper = FrameMapper(dbc, definitions, "live", plan=plan)
        put_json(self.session, "ct/control/start", dict(
            session=self.id, seed=self.header["seed"], first_ts=self.header["epoch"], source="vehicle",
        ))
        frames = scripted_frames(dbc, self.header, self.ticks, self.controls, plan, live=self)
        replay(self.session, frames, mapper, 1, include_injected=True, live=self)


def serve_live(session, dbc, definitions):
    output = Path("/out/live")
    commands = session.declare_subscriber("ct/drive/*")
    heartbeat = 0

    def poll():
        nonlocal heartbeat
        now = time.monotonic()
        if now >= heartbeat:
            put_json(session, "ct/alive/provider", {"commit": os.getenv("COMMIT", "dev")}, drop=True)
            heartbeat = now + 2
        while (sample := commands.try_recv()) is not None:
            key = str(sample.key_expr)
            try:
                message = json.loads(sample.payload.to_bytes())
                if not re.fullmatch(r"[A-Za-z0-9_-]+", message["session"]):
                    raise ValueError
            except (KeyError, TypeError, ValueError, RecursionError) as error:
                logging.warning("%s 무시: %s", key, type(error).__name__)
                continue
            yield key.split("/")[-1], message

    while True:
        for kind, start in poll():
            if kind != "start":
                continue
            try:
                drive = LiveDrive(session, start, output, poll)
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                logging.warning("ct/drive/start 무시: %s", type(error).__name__)
                continue
            drive.run(dbc, definitions)
            runs = [path.parent for path in output.glob("*/controls.jsonl")]
            for old in sorted(runs, key=lambda path: path.stat().st_mtime, reverse=True)[20:]:
                shutil.rmtree(old)
        time.sleep(0.005)


def main():
    scenario = os.environ.get("SCENARIO", "normal")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", scenario):
        raise SystemExit(f"알 수 없는 SCENARIO: {scenario}")
    drive = DRIVES_DIR / f"{scenario}.jsonl"
    scripted = drive.is_file()
    live = os.environ.get("SOURCE") == "live"
    if not live and not scripted and scenario not in load_scenarios():
        raise SystemExit(f"알 수 없는 SCENARIO: {scenario}")
    speed = float(os.environ.get("SPEED", "10"))
    if not math.isfinite(speed) or speed <= 0:
        raise SystemExit("SPEED는 유한한 양수여야 합니다.")

    definitions = load_definitions()
    plan = None
    if scripted and not live:
        try:
            header, ticks, controls = load_controls(drive, definitions)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        plan = FaultPlan(header)

    if not live:
        logging.info("%s: %s", scenario, "스크립트 주행" if scripted else "기록 파일 재생")
    dbc = load_dbc()
    mapper = FrameMapper(dbc, definitions, scenario, plan=plan)
    output = Path("/out") / scenario
    endpoint = os.environ.get("ZENOH_CONNECT", "tcp/zenohd:7447")
    config = zenoh.Config.from_json5(json.dumps({
        "mode": "client",
        "connect": {"endpoints": [endpoint]},
    }))
    with zenoh.open(config) as session:
        if live:
            serve_live(session, dbc, definitions)
        elif scripted:
            frames = scripted_frames(dbc, header, ticks, controls, plan)
            replay(session, frames, mapper, speed, output / "provider-trace.jsonl", include_injected=True)
            write_trace(output / "controls.jsonl", [header, *controls.values()])
        else:
            with can.CanutilsLogReader(DATA_DIR / "candump-60s.log") as frames:
                replay(session, frames, mapper, speed, output / "provider-trace.jsonl", include_injected=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    main()
