"""candump 기록을 재생해 다섯 VSS 신호와 종료 표식을 Zenoh로 발행한다."""

import json
import logging
import math
import os
from pathlib import Path
import time

import can
import zenoh

from mapping import DATA_DIR, SPEED_PATH, FrameMapper, load_dbc, load_definitions, load_scenarios


def put_json(session, key, payload):
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    session.put(
        key,
        raw,
        encoding=zenoh.Encoding.APPLICATION_JSON,
        congestion_control=zenoh.CongestionControl.BLOCK,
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


def write_trace(path, trace):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as output:
            for record in trace:
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError as error:
        logging.warning("provider 처리 기록을 쓰지 못했습니다: %s", error)


def wait_until(deadline):
    delay = deadline - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def replay(session, frames, mapper, speed, trace_path=None):
    published = dict.fromkeys(mapper.definitions, 0)
    trace = []
    recording_start = recording_end = first_ts = last_ts = None
    bad_format_pending = mapper.scenario in ("bad_format", "combined")
    started = time.monotonic()
    for frame in frames:
        ts = frame.timestamp
        if recording_start is None:
            recording_start = ts
        # 첫 프레임 기준으로 예약해 sleep과 프레임 처리 비용이 쌓이지 않게 한다.
        if bad_format_pending and ts >= recording_start + 30:
            wait_until(started + 30 / speed)
            put_bad_format(session, recording_start + 30, trace)
            bad_format_pending = False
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
    put_json(session, "ct/control/end", {
        "published": published,
        "first_ts": first_ts,
        "last_ts": last_ts if last_ts is not None else recording_end,
    })
    if trace_path is not None:
        write_trace(trace_path, trace)
    time.sleep(0.5)
    logging.info("발행 완료: %s", json.dumps(published, ensure_ascii=False))


def main():
    scenario = os.environ.get("SCENARIO", "normal")
    if scenario not in load_scenarios():
        raise SystemExit(f"알 수 없는 SCENARIO: {scenario}")
    speed = float(os.environ.get("SPEED", "10"))
    if not math.isfinite(speed) or speed <= 0:
        raise SystemExit("SPEED는 유한한 양수여야 합니다.")

    mapper = FrameMapper(load_dbc(), load_definitions(), scenario)
    endpoint = os.environ.get("ZENOH_CONNECT", "tcp/zenohd:7447")
    config = zenoh.Config.from_json5(json.dumps({
        "mode": "client",
        "connect": {"endpoints": [endpoint]},
    }))
    with (
        zenoh.open(config) as session,
        can.CanutilsLogReader(DATA_DIR / "candump-60s.log") as frames,
    ):
        replay(session, frames, mapper, speed, Path("/out") / scenario / "provider-trace.jsonl")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    main()
