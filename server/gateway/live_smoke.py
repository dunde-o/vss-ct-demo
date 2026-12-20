"""실시간 WebSocket 주행, 동시 관전, 종료 후 판정을 확인한다."""

import asyncio
import os
import random
import time

GEAR = "Vehicle.Powertrain.Transmission.CurrentGear"


async def inputs(driver, case, start, rng):
    for step in range(20):
        await asyncio.sleep(max(0, start + step / 2 - time.monotonic()))
        ctl = dict(t="ctl", gear="D" if 1 <= step < 16 else "P",
                   throttle=0.6 if 1 <= step <= 10 else 0, brake=int(11 <= step < 16))
        fault = dict(t="fault", drop=[], drop_p=0, range_p=0, format_p=0, noise=False)
        if case == "B":
            if step in (2, 6):
                await driver.send_json(dict(fault, drop=[599] if step == 2 else []))
            if step == 8:
                for kind in ("range", "format"):
                    await driver.send_json(dict(t="shot", kind=kind))
        if case == "random":
            ctl.update(throttle=rng.random(), brake=rng.random(), gear=rng.choice("DDN"))
            fault.update(drop=rng.choice([[], [], [280], [599], [614]]),
                         drop_p=rng.random() / 5, range_p=rng.random() / 5,
                         format_p=rng.random() / 5, noise=rng.choice([True, False]))
            await driver.send_json(fault)
            if rng.random() < 0.3:
                await driver.send_json(dict(t="shot", kind=rng.choice(["range", "format"])))
        await driver.send_json(ctl)
    await asyncio.sleep(max(0, start + 10 - time.monotonic()))
    end = time.monotonic()
    await driver.send_json(dict(t="end"))
    return end


async def collect(ws, sid, pause=0):
    await asyncio.sleep(pause)
    ticks = []
    ended = False
    while True:
        msg = await ws.receive_json()
        if msg["t"] == "tick":
            ticks.append(msg)
        elif msg["t"] == "session":
            assert msg == dict(t="session", id=sid, state="ended", reason="user"), msg
            ended = True
        elif msg["t"] == "report":
            assert ended and msg["id"] == sid
            return ticks, msg, time.monotonic()
        else:
            raise AssertionError(msg)


async def drive(driver, viewer, case, rng):
    missing = [GEAR] if case == "C" else []
    await driver.send_json(dict(t="start", missing=missing, seed=rng.getrandbits(32)))
    started = await driver.receive_json()
    assert started.get("state") == "started", started
    assert await viewer.receive_json() == started
    sid = started["id"]
    end, driven, watched = await asyncio.gather(
        inputs(driver, case, time.monotonic(), rng), collect(driver, sid), collect(viewer, sid, 5),
    )
    ticks, report, received = driven
    assert received - end <= 3 and len(ticks) >= 90, (received - end, len(ticks))
    assert watched[:2] == driven[:2]
    assert report["gate"] == "pass", report
    verdicts = {item["name"]: item["verdict"] for item in report["checks"]}
    assert verdicts == report["expected"] and len(verdicts) == 4
    if case != "random":
        failed = {"A": set(), "B": {"interval", "range", "format"}, "C": {"arrival"}}
        assert {name for name, value in verdicts.items() if value == "fail"} == failed[case]
    events = {row[1] for tick in ticks for row in tick["ev"]}
    if case == "A":
        speeds = [row[2] for tick in ticks for row in tick["vss"] if row[1] == 0]
        assert max(speeds) > 20 and speeds[-1] == 0
    if case == "B":
        assert events == {"range", "format", "silent"}, events
        assert report["injected"]["format"] == 5
        drop, = report["injected"]["drop"]
        assert drop["id"] == 599 and abs(drop["to"] - drop["from"] - 2) < 0.2
    if case == "C":
        assert "silent" in events and report["injected"]["missing"] == missing
    print(f"{case} {sid} tick={len(ticks)} 종료 후 {received - end:.3f}초 gate=pass {verdicts}", flush=True)
    return end


async def runs(driver, viewer, cases):
    welcome = await driver.receive_json()
    assert welcome["role"] == "driver" and welcome["ready"]
    assert (await driver.receive_json())["state"] == "taken"
    assert (await viewer.receive_json())["role"] == "viewer"
    rng = random.Random(20261218)
    for index, case in enumerate(cases):
        if index:
            await asyncio.sleep(max(0, end + welcome["limits"]["cooldown_s"] + 0.2 - time.monotonic()))
        async with asyncio.timeout(14):
            end = await drive(driver, viewer, case, rng)
    await driver.send_json(dict(t="leave"))
    assert (await driver.receive_json())["state"] == "free"


async def smoke():
    from aiohttp import ClientSession

    base = "http://127.0.0.1:8080"
    headers = {"X-Gateway-Key": os.environ["GATEWAY_KEY"]}
    origin = os.environ["ALLOWED_ORIGINS"].split(",")[0].strip()
    async with ClientSession() as client:
        async with asyncio.timeout(15):
            while True:
                async with client.get(base + "/healthz", headers=headers) as response:
                    if (await response.json())["ready"]:
                        break
                await asyncio.sleep(0.2)
        async with client.post(base + "/api/login", headers=headers,
                               json={"password": os.environ["DRIVE_PASSWORD"]}) as response:
            token = (await response.json())["token"]

        def connect():
            return client.ws_connect(base + "/ws", protocols=("vss-ct.v1", token), origin=origin)

        async with connect() as driver, connect() as viewer:
            await runs(driver, viewer, "ABC")


if __name__ == "__main__":
    asyncio.run(smoke())
