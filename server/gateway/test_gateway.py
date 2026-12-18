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
        assert await driver.receive_json(timeout=1) == dict(
            t="welcome", role="driver", ready=True, busy=True, limits=dict(max_s=90, cooldown_s=5)
        )
        assert (await viewer.receive_json(timeout=1))["role"] == "viewer"
        await viewer.send_json({"t": "start"})
        assert await viewer.receive_json(timeout=1) == dict(t="reject", why="not_driver")


async def test_recording_ticks_then_report(client):
    async with await connect(client) as ws:
        await ws.receive_json(timeout=1)
        await ws.send_json({"t": "start", "seed": 19, "max_s": 10})
        start = await ws.receive_json(timeout=1)
        assert start["state"] == "started" and start["seed"] == 19 and start["first_ts"] == 0
        assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", start["id"])
        for i in range(100):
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


async def test_ctl_out_of_range(client):
    async with await connect(client) as ws:
        await ws.receive_json(timeout=1)
        await ws.send_json(dict(t="ctl", throttle=2, brake=0, gear="D"))
        close = await ws.receive(timeout=1)
        assert close.type is WSMsgType.CLOSE and close.data == 1008


async def test_overlong_ws_message(client):
    async with await connect(client) as ws:
        await ws.receive_json(timeout=1)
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
        await ws.receive_json(timeout=1)
        for _ in range(31):
            await ws.send_json(dict(t="ctl", throttle=0, brake=0, gear="P"))
        close = await ws.receive(timeout=1)
        assert close.type is WSMsgType.CLOSE and close.data == 1008


async def test_busy_cooldown_and_disconnect(aiohttp_client):
    client = await aiohttp_client(gateway.create_app(replace(SETTINGS, speed=0.01)))
    async with await connect(client) as driver, await connect(client) as viewer:
        await driver.receive_json(timeout=1)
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
        await driver.receive_json(timeout=1)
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
        await driver.receive_json(timeout=1)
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
