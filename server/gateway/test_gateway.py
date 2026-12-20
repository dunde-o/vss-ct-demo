"""게이트웨이 HTTP와 WebSocket 계약을 검증합니다."""

import asyncio
from dataclasses import replace
import json
import re
import time

from aiohttp import WSMsgType, WSServerHandshakeError
import pytest
import pytest_asyncio

import gateway

KEY = {"X-Gateway-Key": "k" * 32}
PASSWORD = "test-password"
ORIGIN = "http://localhost:3000"
SETTINGS = gateway.Settings(KEY["X-Gateway-Key"], PASSWORD, frozenset([ORIGIN]), speed=100, commit="test")
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client(aiohttp_client):
    return await aiohttp_client(gateway.create_app(SETTINGS))


async def login(client, password=PASSWORD, ip=None):
    headers = {**KEY, "X-Client-IP": ip} if ip else KEY
    return await client.post("/api/login", headers=headers, json={"password": password})


async def connect(client, token=None, origin=ORIGIN):
    if token is None:
        token = (await (await login(client)).json())["token"]
    return await client.ws_connect("/ws", protocols=(gateway.PROTOCOL, token), origin=origin)


async def driver_welcome(ws):
    welcome = await ws.receive_json(timeout=1)
    assert welcome["role"] == "driver" and welcome["seat"] == "taken"
    assert await ws.receive_json(timeout=1) == dict(t="seat", state="taken")
    return welcome


async def assert_closed(ws):
    close = await ws.receive(timeout=1)
    assert close.type is WSMsgType.CLOSE and close.data == 1000


async def test_no_key_hides_routes(client):
    for route in ("/healthz", "/api/login", "/missing", "/ws"):
        response = await client.get(route)
        assert response.status == 404
        assert await response.read() == b""


async def test_wrong_key(client):
    response = await client.get("/healthz", headers={"X-Gateway-Key": "wrong"})
    assert response.status == 404
    assert await response.read() == b""


async def test_missing_route_with_key(client):
    response = await client.get("/missing", headers=KEY)
    assert response.status == 404
    assert await response.read() == b""


async def test_health(client):
    response = await client.get("/healthz", headers=KEY)
    assert response.status == 200
    assert await response.json() == dict(ok=True, commit="test", ready=True, busy=False)


async def test_wrong_password_delays_reply(client):
    start = time.monotonic()
    response = await login(client, "wrong")
    assert time.monotonic() - start >= 1
    assert response.status == 401
    assert await response.json() == dict(error="wrong_password", remaining=4)


async def test_sixth_failure_from_same_ip_is_locked(client, monkeypatch):
    monkeypatch.setattr(gateway, "LOGIN_DELAY", 0)
    for remaining in range(4, -1, -1):
        response = await login(client, "wrong", "192.0.2.1")
        assert response.status == 401
        assert (await response.json())["remaining"] == remaining
    response = await login(client, ip="192.0.2.1")
    assert response.status == 429
    locked = await response.json()
    assert locked["error"] == "locked"
    assert time.time() + 595 < locked["retry_at"] <= time.time() + 601
    assert (await login(client, ip="192.0.2.2")).status == 200


async def test_login_issues_token(client):
    response = await login(client)
    assert response.status == 200
    body = await response.json()
    assert re.fullmatch(r"[\w-]{43}", body["token"])
    assert time.time() + 7195 < body["expires_at"] <= time.time() + 7201


async def test_ws_without_protocol_returns_404(client):
    with pytest.raises(WSServerHandshakeError) as error:
        await client.ws_connect("/ws", origin=ORIGIN, headers=KEY)
    assert error.value.status == 404


async def test_ws_wrong_token_returns_404(client):
    with pytest.raises(WSServerHandshakeError) as error:
        await connect(client, "wrong")
    assert error.value.status == 404


async def test_ws_origin_not_allowed(client):
    with pytest.raises(WSServerHandshakeError) as error:
        await connect(client, origin="https://example.invalid")
    assert error.value.status == 404


async def test_ws_welcome_roles(client):
    async with await connect(client) as driver, await connect(client) as viewer:
        assert driver.protocol == viewer.protocol == gateway.PROTOCOL
        assert await driver_welcome(driver) == dict(
            t="welcome", role="driver", seat="taken", ready=True, busy=True,
            limits=dict(max_s=300, cooldown_s=5),
        )
        assert (await viewer.receive_json(timeout=1))["role"] == "viewer"
        await viewer.send_json({"t": "start"})
        assert await viewer.receive_json(timeout=1) == dict(t="reject", why="not_driver")


async def test_same_token_reclaims_held_seat(client, monkeypatch):
    monkeypatch.setattr(gateway, "DRIVER_HOLD", 0.2)
    token = (await (await login(client)).json())["token"]
    async with await connect(client, token) as driver, await connect(client, token) as viewer:
        await driver_welcome(driver)
        assert (await viewer.receive_json(timeout=1))["role"] == "viewer"
        await driver.close()
        held = await viewer.receive_json(timeout=1)
        assert held["t"] == "seat" and held["state"] == "held" and 0 <= held["hold_s"] <= 0.2
        async with await connect(client, token) as returning:
            await driver_welcome(returning)
            assert await viewer.receive_json(timeout=1) == dict(t="seat", state="taken")
            await asyncio.sleep(0.25)
            await viewer.send_json(dict(t="start"))
            assert await viewer.receive_json(timeout=1) == dict(t="reject", why="not_driver")


async def test_other_token_cannot_reclaim_held_seat(client):
    assert gateway.DRIVER_HOLD == 10
    async with await connect(client) as driver:
        await driver_welcome(driver)
    async with await connect(client) as other:
        welcome = await other.receive_json(timeout=1)
        assert welcome["role"] == "viewer" and welcome["seat"] == "held"
        assert 0 < welcome["hold_s"] <= 10
        assert (await (await client.get("/healthz", headers=KEY)).json())["busy"]


async def test_hold_expires_without_request(client, monkeypatch):
    monkeypatch.setattr(gateway, "DRIVER_HOLD", 0.1)
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        await viewer.receive_json(timeout=1)
        await driver.close()
        held = await viewer.receive_json(timeout=1)
        assert held["t"] == "seat" and held["state"] == "held" and 0 <= held["hold_s"] <= 0.1
        assert await viewer.receive_json(timeout=1) == dict(t="seat", state="free")
        assert not (await (await client.get("/healthz", headers=KEY)).json())["busy"]
        async with await connect(client) as other:
            await driver_welcome(other)
            assert await viewer.receive_json(timeout=1) == dict(t="seat", state="taken")


async def test_driver_leave_ends_run_and_frees_seat(aiohttp_client):
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=0.01)))
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        await viewer.receive_json(timeout=1)
        await driver.send_json(dict(t="start", max_s="ignored"))
        started = await driver.receive_json(timeout=1)
        assert started["state"] == "started"
        assert await viewer.receive_json(timeout=1) == started
        await driver.send_json(dict(t="leave"))
        for ws in (driver, viewer):
            assert await ws.receive_json(timeout=1) == dict(
                t="session", state="ended", id=started["id"], reason="user",
            )
            assert await ws.receive_json(timeout=1) == dict(t="seat", state="free")
        await assert_closed(driver)
        async with await connect(client) as other:
            await driver_welcome(other)
            await other.send_json(dict(t="start"))
            assert await other.receive_json(timeout=1) == dict(t="reject", why="cooldown")


async def test_viewer_leave_keeps_driver(client):
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        assert (await viewer.receive_json(timeout=1))["role"] == "viewer"
        await viewer.send_json(dict(t="leave"))
        await assert_closed(viewer)
        await driver.send_json(dict(t="start"))
        assert (await driver.receive_json(timeout=1))["state"] == "started"


async def test_run_limit_before_recording_end(aiohttp_client, monkeypatch):
    monkeypatch.setattr(gateway, "MAX_RUN", 0.05)
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=0.01)))
    async with await connect(client) as ws:
        await driver_welcome(ws)
        await ws.send_json(dict(t="start"))
        started = await ws.receive_json(timeout=1)
        assert await ws.receive_json(timeout=1) == dict(
            t="session", state="ended", id=started["id"], reason="limit",
        )


async def test_recording_ticks_then_report(client):
    async with await connect(client) as ws:
        await driver_welcome(ws)
        await ws.send_json({"t": "start", "seed": 19, "max_s": 10})
        start = await ws.receive_json(timeout=1)
        assert start["state"] == "started" and start["seed"] == 19 and start["first_ts"] == 0
        assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", start["id"])
        for i in range(600):
            tick = await ws.receive_json(timeout=1)
            assert set(tick) == {"t", "sim", "can", "vss", "bad", "ev"}
            assert tick["t"] == "tick" and type(tick["sim"]) is float
            assert tick["sim"] == (i + 1) / 10
            for key in ("can", "vss", "bad", "ev"):
                assert isinstance(tick[key], list)
                assert all(i * 100 <= round(row[0] * 1000) < (i + 1) * 100 for row in tick[key])
            for stamp, frame_id, payload, action in tick["can"]:
                assert type(stamp) in (int, float) and type(frame_id) is int
                assert re.fullmatch("[0-9A-Fa-f]{16}", payload) and action in ("s", "i", "d")
            for _, path, value, mark in tick["vss"]:
                assert type(path) is int and type(value) in (float, int, bool, str)
                assert isinstance(mark, str)
        report = await ws.receive_json(timeout=1)
        assert report["t"] == "report" and report["id"] == start["id"]
        assert report["gate"] == "pass"
        assert {check["name"]: check["verdict"] for check in report["checks"]} == report["expected"]
        assert await ws.receive_json(timeout=1) == dict(
            t="session", state="ended", id=start["id"], reason="limit"
        )
        await ws.send_json(dict(t="start"))
        assert await ws.receive_json(timeout=1) == dict(t="reject", why="cooldown")


async def test_ctl_out_of_range(client):
    async with await connect(client) as ws:
        await driver_welcome(ws)
        await ws.send_json(dict(t="ctl", throttle=2, brake=0, gear="D"))
        close = await ws.receive(timeout=1)
        assert close.type is WSMsgType.CLOSE and close.data == 1008


async def test_overlong_ws_message(client):
    async with await connect(client) as ws:
        await driver_welcome(ws)
        await ws.send_str(json.dumps(dict(t="end", extra="x" * 3000)))
        close = await ws.receive(timeout=1)
        assert close.type is WSMsgType.CLOSE and close.data == 1008


async def test_server_header_removed(client):
    for url, headers in (("/healthz", KEY), ("/missing", {})):
        response = await client.get(url, headers=headers)
        assert "Server" not in response.headers
    async with await connect(client) as ws:
        assert "Server" not in ws._response.headers


async def test_login_body_limit(client):
    body = json.dumps({"password": PASSWORD}).encode()
    response = await client.post("/api/login", headers=KEY, data=body.ljust(1024))
    assert response.status == 200
    response = await client.post("/api/login", headers=KEY, data=body.ljust(1025))
    assert response.status == 413


async def test_global_login_limit(client, monkeypatch):
    monkeypatch.setattr(gateway, "LOGIN_DELAY", 0)
    for host in range(1, 61):
        assert (await login(client, "wrong", f"192.0.2.{host}")).status == 401
    assert (await login(client, ip="192.0.2.61")).status == 429


async def test_oldest_token_is_evicted(client):
    tokens = [(await (await login(client)).json())["token"] for _ in range(21)]
    with pytest.raises(WSServerHandshakeError) as error:
        await connect(client, tokens[0])
    assert error.value.status == 404
    async with await connect(client, tokens[1]) as ws:
        assert (await ws.receive_json(timeout=1))["role"] == "driver"


async def test_expired_token(client, monkeypatch):
    response = await login(client)
    body = await response.json()
    monkeypatch.setattr(gateway.time, "time", lambda: body["expires_at"])
    with pytest.raises(WSServerHandshakeError) as error:
        await connect(client, body["token"])
    assert error.value.status == 404


async def test_max_five_connections(client):
    token = (await (await login(client)).json())["token"]
    sockets = []
    try:
        for _ in range(5):
            ws = await connect(client, token)
            sockets.append(ws)
            assert (await ws.receive_json(timeout=1))["t"] == "welcome"
        async with await connect(client, token) as ws:
            close = await ws.receive(timeout=1)
            assert close.type is WSMsgType.CLOSE and close.data == 1013
    finally:
        await asyncio.gather(*(ws.close() for ws in sockets))


async def test_message_rate_limit(client):
    async with await connect(client) as ws:
        await driver_welcome(ws)
        for _ in range(31):
            await ws.send_json(dict(t="ctl", throttle=0, brake=0, gear="P"))
        close = await ws.receive(timeout=1)
        assert close.type is WSMsgType.CLOSE and close.data == 1008


async def test_busy_cooldown_and_disconnect(aiohttp_client):
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=0.01)))
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        await viewer.receive_json(timeout=1)
        await driver.send_json(dict(t="start"))
        assert (await driver.receive_json(timeout=1))["state"] == "started"
        assert (await viewer.receive_json(timeout=1))["state"] == "started"
        await driver.send_json(dict(t="start"))
        assert await driver.receive_json(timeout=1) == dict(t="reject", why="busy")
        await driver.send_json(dict(t="end"))
        assert (await driver.receive_json(timeout=1))["reason"] == "user"
        await driver.send_json(dict(t="start"))
        assert await driver.receive_json(timeout=1) == dict(t="reject", why="cooldown")
        await driver.close()
        async with await connect(client) as new_peer:
            assert (await new_peer.receive_json(timeout=1))["role"] == "viewer"


async def test_disconnect_ends_session_for_viewer(aiohttp_client):
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=0.01)))
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        await viewer.receive_json(timeout=1)
        await driver.send_json(dict(t="start"))
        assert (await viewer.receive_json(timeout=1))["state"] == "started"
        await driver.close()
        assert (await viewer.receive_json(timeout=1))["reason"] == "disconnect"


async def test_queue_drops_ticks_without_blocking(monkeypatch):
    monkeypatch.setattr(gateway, "QUEUE_BYTES", 32)
    sent = []

    class Socket:
        closed = False

        async def send_str(self, payload):
            sent.append(json.loads(payload))
            self.closed = True

    peer = gateway.Peer(Socket())
    peer.enqueue('{"t":"tick","sim":0.1}', tick=True)
    peer.enqueue('{"t":"tick","sim":0.2}', tick=True)
    await peer.send(None)
    assert sent == [{"t": "tick", "sim": 0.1, "lag": 1}]


async def test_blocked_send_aborts_connection(monkeypatch):
    monkeypatch.setattr(gateway, "SEND_TIMEOUT", 0.02)
    cancelled = asyncio.Event()

    class Socket:
        closed = False

        async def send_str(self, payload):
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        def abort(self):
            self.closed = True

    socket = Socket()
    peer = gateway.Peer(socket)
    peer.enqueue('{"t":"tick","sim":0.1}', tick=True)
    await asyncio.wait_for(peer.send(socket), timeout=1)
    assert cancelled.is_set()
    assert socket.closed


async def test_driver_send_timeout_ends_session_and_releases_peer(aiohttp_client, monkeypatch):
    monkeypatch.setattr(gateway, "SEND_TIMEOUT", 0.02)
    send_str = gateway.GatewaySocket.send_str
    driver_socket = None

    async def block_driver_ticks(ws, payload):
        nonlocal driver_socket
        message = json.loads(payload)
        if message["t"] == "welcome" and message["role"] == "driver":
            driver_socket = ws
        if ws is driver_socket and message["t"] == "tick":
            await asyncio.Future()
        else:
            await send_str(ws, payload)

    monkeypatch.setattr(gateway.GatewaySocket, "send_str", block_driver_ticks)
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=1)))
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver_welcome(driver)
        await viewer.receive_json(timeout=1)
        await driver.send_json(dict(t="start"))
        started = await viewer.receive_json(timeout=1)
        assert started["state"] == "started"
        async with asyncio.timeout(1):
            while (ended := await viewer.receive_json())["t"] != "session":
                pass
        assert ended == dict(t="session", state="ended", id=started["id"], reason="disconnect")

        # 끊긴 운전자 연결은 5개 상한의 한 자리를 즉시 반환합니다.
        async with (
            await connect(client) as second,
            await connect(client) as third,
            await connect(client) as fourth,
            await connect(client) as fifth,
        ):
            for ws in (second, third, fourth, fifth):
                assert (await ws.receive_json(timeout=1))["role"] == "viewer"


async def test_live_bridge(aiohttp_client, monkeypatch):
    sent = []
    callbacks = {}

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def declare_subscriber(self, key, callback):
            callbacks[key] = callback

        def put(self, key, raw, **options):
            assert options["congestion_control"] == gateway.zenoh.CongestionControl.BLOCK
            sent.append((key, json.loads(raw)))

    def emit(pattern, data, key=None):
        from types import SimpleNamespace

        callbacks[pattern](SimpleNamespace(
            key_expr=key or pattern, payload=SimpleNamespace(to_bytes=lambda: json.dumps(data).encode()),
        ))

    monkeypatch.setattr(gateway.zenoh, "open", lambda config: Session())
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, source="live")))
    async with await connect(client) as ws:
        assert not (await driver_welcome(ws))["ready"]
        await ws.send_json(dict(t="start"))
        assert await ws.receive_json(timeout=1) == dict(t="reject", why="not_ready")
        for name in ("provider", "tests"):
            emit("ct/alive/*", dict(commit="test"), f"ct/alive/{name}")
        await asyncio.sleep(0.03)
        assert (await (await client.get("/api/health", headers=KEY)).json())["ready"]
        await ws.send_json(dict(t="ctl", gear="D", throttle=0.6, brake=0))
        await ws.send_json(dict(t="start", missing=[gateway.PATH_NAMES[3]]))
        sid = (await ws.receive_json(timeout=1))["id"]
        assert sent[0][0] == "ct/drive/start" and sent[1][1]["gear"] == "D"
        await ws.send_json(dict(t="ctl", gear="D", throttle=1, brake=0))
        faults = dict(drop=[599], drop_p=0, range_p=0, format_p=0, noise=False)
        await ws.send_json(dict(t="fault", **faults))
        for kind in ("range", "range", "format"):
            await ws.send_json(dict(t="shot", kind=kind))
        emit("ct/live/event", dict(session=sid, t=0.1, check="range", path="Vehicle.Speed", detail=""))
        for session in ("old", sid):
            emit("ct/view/tick", dict(session=session, sim=0.2, can=[], vss=[], bad=[]))
        assert (await ws.receive_json(timeout=1))["ev"] == [[0.1, "range", 0, ""]]
        assert sent[-1] == ("ct/drive/cmd", dict(
            session=sid, seq=6, gear="D", throttle=1, brake=0, faults=faults,
            shots=dict(range=2, format=1),
        ))
        report = dict(checks=[], expected={}, gate="pass", injected={})
        emit("ct/report", dict(session="old", **report))
        emit("ct/report", dict(session=sid, **report))
        assert await ws.receive_json(timeout=1) == dict(t="report", id=sid, **report)
        await ws.send_json(dict(t="end"))
        assert (await ws.receive_json(timeout=1))["state"] == "ended"
        assert sent[-1] == ("ct/drive/end", dict(session=sid, reason="user"))
        emit("ct/report", dict(session=sid, **report))
        assert await ws.receive_json(timeout=1) == dict(t="report", id=sid, **report)


async def test_live_prestart_controls_belong_to_driver():
    app = gateway.Gateway(replace(SETTINGS, source="live"))
    driver = gateway.Peer(None)
    app.join(driver, "first")
    app.command("shot", dict(kind="format"))
    app.command("ctl", dict(gear="D", throttle=1, brake=0))
    app.depart(driver, "first", True)
    app.join(gateway.Peer(None), "second")
    assert app.controls["gear"] == "P" and app.controls["shots"]["format"] == 0
    now = time.monotonic()
    app.alive = dict(provider=now - 5, tests=now)
    assert not app.ready()


@pytest_asyncio.fixture
async def live_bridge(monkeypatch):
    from contextlib import aclosing, nullcontext
    from types import SimpleNamespace

    callbacks = {}
    sent = []
    events = []
    session = SimpleNamespace(
        declare_subscriber=lambda key, callback: callbacks.update({key: callback}),
        put=lambda key, raw, **options: sent.append((key, json.loads(raw))),
    )
    monkeypatch.setattr(gateway.zenoh, "open", lambda config: nullcontext(session))
    app = gateway.Gateway(replace(SETTINGS, source="live"))
    app.broadcast = events.append

    def emit(key, data):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        callbacks[key](SimpleNamespace(key_expr=key, payload=SimpleNamespace(to_bytes=lambda: raw)))

    async with aclosing(app.bridge(None)) as bridge:
        await anext(bridge)
        app.alive = dict(provider=time.monotonic(), tests=time.monotonic())
        try:
            yield app, emit, sent, events
        finally:
            app.end("user")


async def test_live_bad_sample_does_not_stop_consumer(live_bridge, caplog):
    app, emit, _, events = live_bridge
    app.start(None, {})
    sid = app.session_id
    emit("ct/view/tick", b"invalid_payload")
    emit("ct/view/tick", [])
    emit("ct/view/tick", {"invalid_payload": 1})
    emit("ct/live/event", dict(session=sid))
    emit("ct/view/tick", dict(session=sid, sim=0.1, can=[], vss=[], bad=[]))
    async with asyncio.timeout(1):
        while len(events) < 2:
            await asyncio.sleep(0.01)
    assert events[-1] == dict(t="tick", sim=0.1, can=[], vss=[], bad=[], ev=[])
    assert [record.message for record in caplog.records] == [
        "ct/view/tick 무시: JSONDecodeError", "ct/view/tick 무시: TypeError",
        "ct/view/tick 무시: KeyError", "ct/live/event 무시: KeyError",
    ]


@pytest.mark.parametrize("service", ["provider", "tests"])
async def test_live_heartbeat_loss_ends_session(live_bridge, service):
    app, _, sent, events = live_bridge
    app.start(None, {})
    sid = app.session_id
    app.alive[service] -= 5.1
    async with asyncio.timeout(1):
        while app.session_id:
            await asyncio.sleep(0.01)
    assert events[-1] == dict(t="session", state="ended", id=sid, reason="server")
    assert sent[-1] == ("ct/drive/end", dict(session=sid, reason="server"))


@pytest.mark.parametrize("reason", ["user", "limit", "idle"])
async def test_live_provider_reason_forwarded_once(live_bridge, reason):
    app, _, sent, events = live_bridge
    app.start(None, {})
    marker = dict(session=app.session_id, reason=reason)
    for _ in range(2):
        app.on_sample("ct/control/end", marker, time.monotonic())
    assert events[1:] == [dict(t="session", state="ended", id=marker["session"], reason=reason)]
    assert all(key != "ct/drive/end" for key, _ in sent)


async def test_live_start_clears_only_shots(live_bridge):
    app, _, sent, _ = live_bridge
    app.command("ctl", dict(throttle=0.6, brake=0, gear="D"))
    for kind in ("format", "range"):
        app.command("shot", dict(kind=kind))
    app.start(None, {})
    assert sent[-1][1]["shots"] == dict(range=0, format=0)
    assert sent[-1][1]["gear"] == "D" and sent[-1][1]["throttle"] == 0.6
    app.command("shot", dict(kind="range"))
    assert sent[-1][1]["shots"] == dict(range=1, format=0)


async def test_live_gear_rejection_driver_only(live_bridge):
    app, emit, _, events = live_bridge
    driver, viewer = gateway.Peer(None), gateway.Peer(None)
    app.driver = driver
    app.peers.update((driver, viewer))
    app.start(driver, {})
    rejection = {"session": app.session_id, "why": "gear", "from": "D", "to": "R", "kmh": 40.0}
    emit("ct/live/reject", dict(rejection, session="old"))
    emit("ct/live/reject", rejection)
    emit("ct/view/tick", dict(session=app.session_id, sim=0.1, can=[], vss=[], bad=[]))
    async with asyncio.timeout(1):
        while events[-1]["t"] != "tick":
            await asyncio.sleep(0.01)
    assert [json.loads(raw) for raw, _ in driver.queue] == [{"t": "reject", "why": "gear", "from": "D", "to": "R"}]
    assert not viewer.queue
    assert [event["t"] for event in events] == ["session", "tick"]
    app.end("user")
    app.on_sample("ct/live/reject", rejection, time.monotonic())
    assert len(driver.queue) == 1 and not viewer.queue


async def test_live_bad_gear_rejection_is_ignored(live_bridge, caplog):
    app, emit, _, _ = live_bridge
    driver = gateway.Peer(None)
    app.start(driver, {})
    rejection = {"session": app.session_id, "why": "gear", "from": "D", "to": "R", "kmh": 40.0}
    app.on_sample("ct/live/reject", rejection, time.monotonic())
    app.driver = driver
    emit("ct/live/reject", dict(session=app.session_id, why="gear"))
    emit("ct/live/reject", dict(rejection, kmh="invalid_payload"))
    emit("ct/live/reject", rejection)
    async with asyncio.timeout(1):
        await driver.pending.wait()
    assert [json.loads(raw) for raw, _ in driver.queue] == [{"t": "reject", "why": "gear", "from": "D", "to": "R"}]
    assert [record.message for record in caplog.records] == [
        "ct/live/reject 무시: KeyError", "ct/live/reject 무시: ValueError",
    ]


async def test_live_reverse_speed_rejection(live_bridge):
    app, emit, _, _ = live_bridge
    app.driver = gateway.Peer(None)
    app.start(app.driver, {})
    emit("ct/live/reject", {
        "session": app.session_id, "why": "gear", "from": "N", "to": "D", "kmh": -12.4,
    })
    async with asyncio.timeout(1):
        await app.driver.pending.wait()
    assert json.loads(app.driver.queue[0][0]) == {
        "t": "reject", "why": "gear", "from": "N", "to": "D",
    }


@pytest.mark.parametrize("trusted", [False, True])
async def test_caddy_login_ip(aiohttp_client, monkeypatch, trusted):
    monkeypatch.setattr(gateway, "LOGIN_DELAY", 0)
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, trust_caddy=trusted)))

    async def attempt(peer, password, **extra):
        headers = {**KEY, "X-Real-IP": peer, **extra}
        return await client.post("/api/login", headers=headers, json={"password": password})

    for _ in range(5):
        assert (await attempt("192.0.2.1", "wrong")).status == 401
    assert (await attempt("192.0.2.1", PASSWORD)).status == 429
    assert (await attempt("192.0.2.2", PASSWORD)).status == (200 if trusted else 429)
    assert (await attempt("192.0.2.1", PASSWORD, **{"X-Client-IP": "192.0.2.3"})).status == 200
