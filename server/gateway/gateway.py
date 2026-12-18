"""헤더 인증과 녹화 재생을 제공하는 게이트웨이."""

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hmac
import json
import math
import os
from pathlib import Path
import secrets
import time

from aiohttp import WSCloseCode, WSMsgType, web

PROTOCOL = "vss-ct.v1"
MAX_CLIENTS = 5
MAX_MESSAGE = 2048
QUEUE_BYTES = 256 * 1024
SEND_TIMEOUT = 5
MAX_RUN = 90
COOLDOWN = 5
DRIVER_HOLD = 10
LOCK_TIME = 600
LOGIN_DELAY = 1


@dataclass(frozen=True)
class Settings:
    key: str
    password: str
    origins: frozenset[str]
    ttl: int = 7200
    port: int = 8080
    recording: str = "combined"
    speed: float = 1
    commit: str = "dev"

    @classmethod
    def from_env(cls):
        key = os.environ.get("GATEWAY_KEY", "")
        password = os.environ.get("DRIVE_PASSWORD", "")
        if len(key) < 32:
            raise ValueError("GATEWAY_KEY는 32자 이상이어야 합니다.")
        if len(password) < 12:
            raise ValueError("DRIVE_PASSWORD는 12자 이상이어야 합니다.")
        origins = os.environ.get("ALLOWED_ORIGINS", "").split(",")
        try:
            ttl = int(os.environ.get("TOKEN_TTL_S") or 7200)
            port = int(os.environ.get("PORT") or 8080)
            speed = float(os.environ.get("PLAYBACK_SPEED") or 1)
        except ValueError:
            raise ValueError("TOKEN_TTL_S, PORT, PLAYBACK_SPEED에 숫자가 필요합니다.") from None
        if ttl < 1 or not 1 <= port <= 65535 or not math.isfinite(speed) or speed <= 0:
            raise ValueError("TOKEN_TTL_S, PORT 또는 PLAYBACK_SPEED가 범위를 벗어났습니다.")
        return cls(
            key, password, frozenset(origin.strip() for origin in origins if origin.strip()),
            ttl, port, os.environ.get("RECORDING", "combined"), speed,
            os.environ.get("COMMIT", "dev"),
        )


class Recording:
    def __init__(self, name):
        if name not in {"combined", "normal"}:
            raise ValueError("RECORDING은 combined 또는 normal이어야 합니다.")
        directory = Path(__file__).parent / "recordings" / name
        can = json.loads((directory.parent / "can.json").read_text(encoding="utf-8"))
        replay, report, self.expected = (
            json.loads((directory / filename).read_text(encoding="utf-8"))
            for filename in ("replay.json", "report.json", "expected.json")
        )
        if can["start"] != replay["start"]:
            raise ValueError("CAN 기록과 VSS 기록의 시작 시각이 다릅니다.")
        self.checks = report["checks"]
        verdicts = {check["name"]: check["verdict"] for check in self.checks}
        self.gate = "pass" if verdicts == self.expected else "fail"

        # export_web.py가 시작 시각을 뺀 초를 저장합니다. 정수 밀리초로 구간을 나눕니다.
        frames = [
            [*frame, action] for frame, action in zip(can["frames"], replay["actions"], strict=True)
        ]
        self.ticks = []
        for field_name, rows in (("can", frames), ("vss", replay["sent"]), ("bad", replay["sent_bad"])):
            for row in rows:
                index = round(row[0] * 1000) // 100
                while len(self.ticks) <= index:
                    sim = (len(self.ticks) + 1) / 10
                    self.ticks.append(dict(t="tick", sim=sim, can=[], vss=[], bad=[], ev=[]))
                self.ticks[index][field_name].append(row)


class LoginLimits:
    def __init__(self):
        self.failures = deque()
        self.locked = {}
        self.global_until = 0

    def retry_at(self, ip, now):
        self.locked = {ip: until for ip, until in self.locked.items() if until > now}
        while self.failures and self.failures[0][0] <= now - 3600:
            self.failures.popleft()
        return max(self.locked.get(ip, 0), self.global_until)

    def fail(self, ip, now):
        self.failures.append((now, ip))
        recent = sum(
            failed_ip == ip and stamp > now - LOCK_TIME for stamp, failed_ip in self.failures
        )
        if recent >= 5:
            self.locked[ip] = now + LOCK_TIME
        if len(self.failures) >= 60:
            self.global_until = now + LOCK_TIME
        return max(0, 5 - recent)


class GatewaySocket(web.WebSocketResponse):
    async def close(self, *, code=WSCloseCode.OK, message=b"", drain=True):
        if code == WSCloseCode.MESSAGE_TOO_BIG:
            code = WSCloseCode.POLICY_VIOLATION
        return await super().close(code=code, message=message, drain=drain)


@dataclass(eq=False)
class Peer:
    ws: GatewaySocket
    queue: deque = field(default_factory=deque)
    pending: asyncio.Event = field(default_factory=asyncio.Event)
    queued_bytes: int = 0
    dropped: int = 0
    overloaded: bool = False

    def enqueue(self, payload, tick=False):
        if self.overloaded:
            return
        if tick and self.queued_bytes + len(payload) > QUEUE_BYTES:
            self.dropped += 1
            return
        while self.queued_bytes + len(payload) > QUEUE_BYTES:
            for index, (queued, is_tick) in enumerate(self.queue):
                if is_tick:
                    del self.queue[index]
                    self.queued_bytes -= len(queued)
                    self.dropped += 1
                    break
            else:
                self.overloaded = True
                self.pending.set()
                return
        self.queue.append((payload, tick))
        self.queued_bytes += len(payload)
        self.pending.set()

    async def send(self, transport):
        try:
            while not self.ws.closed:
                await self.pending.wait()
                if self.overloaded:
                    await self.ws.close(code=WSCloseCode.TRY_AGAIN_LATER, drain=False)
                    return
                payload, tick = self.queue.popleft()
                self.queued_bytes -= len(payload)
                if not self.queue:
                    self.pending.clear()
                if tick and self.dropped:
                    payload = payload[:-1] + f',"lag":{self.dropped}' + "}"
                    self.dropped = 0
                await asyncio.wait_for(self.ws.send_str(payload), timeout=SEND_TIMEOUT)
        except (TimeoutError, ConnectionError):
            # 전송이 막힌 연결에서는 닫기 프레임도 기다릴 수 있으므로 전송 계층을 끊습니다.
            if transport is not None:
                transport.abort()


def _dump(message):
    return json.dumps(message, separators=(",", ":"))


def _equal(value, secret):
    return hmac.compare_digest(value.encode("utf-8", "surrogatepass"), secret.encode("utf-8"))


def _empty_404():
    return web.Response(status=404)


def _valid_command(kind, message):
    def fraction(name, limit):
        value = message.get(name)
        return type(value) in (int, float) and 0 <= value <= limit

    if kind == "end":
        return True
    if kind == "start":
        duration = message.get("max_s", MAX_RUN)
        return (
            type(message.get("seed", 0)) is int
            and type(duration) is int
            and 10 <= duration <= MAX_RUN
        )
    if kind == "ctl":
        return (
            fraction("throttle", 1) and fraction("brake", 1)
            and message.get("gear") in ("P", "R", "N", "D")
        )
    if kind == "fault":
        drop = message.get("drop")
        return (
            isinstance(drop, list)
            and all(type(signal) is int and signal in (280, 599, 614) for signal in drop)
            and fraction("drop_p", 0.2) and fraction("range_p", 0.2)
            and fraction("format_p", 0.2) and type(message.get("noise")) is bool
        )
    return message.get("kind") in ("range", "format")


class Gateway:
    def __init__(self, settings):
        self.settings = settings
        self.recording = Recording(settings.recording)
        self.tokens = {}
        self.limits = LoginLimits()
        self.peers = set()
        self.driver = None
        self.hold_until = 0
        self.cooldown_until = 0
        self.session_id = None
        self.playback = None

    def busy(self):
        return self.driver is not None or time.monotonic() < self.hold_until

    async def health(self, request):
        return web.json_response(dict(ok=True, commit=self.settings.commit, ready=True, busy=self.busy()))

    async def login(self, request):
        ip = request.headers.get("X-Client-IP") or request.remote
        now = time.time()
        if (retry := self.limits.retry_at(ip, now)) > now:
            return web.json_response(dict(error="locked", retry_at=math.ceil(retry)), status=429)
        try:
            raw = await request.read()
            if len(raw) > 1024:
                raise web.HTTPRequestEntityTooLarge(max_size=1024, actual_size=len(raw))
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return web.json_response(dict(error="invalid_request"), status=400)
        password = body.get("password") if isinstance(body, dict) else None
        if not isinstance(password, str):
            return web.json_response(dict(error="invalid_request"), status=400)
        now = time.time()
        # 본문을 읽는 동안 다른 요청에서 잠금이 걸릴 수 있습니다.
        if (retry := self.limits.retry_at(ip, now)) > now:
            return web.json_response(dict(error="locked", retry_at=math.ceil(retry)), status=429)
        if not _equal(password, self.settings.password):
            remaining = self.limits.fail(ip, now)
            await asyncio.sleep(LOGIN_DELAY)
            return web.json_response(dict(error="wrong_password", remaining=remaining), status=401)
        self.tokens = {token: expiry for token, expiry in self.tokens.items() if expiry > now}
        if len(self.tokens) >= 20:
            del self.tokens[next(iter(self.tokens))]
        token = secrets.token_urlsafe(32)
        expires_at = math.ceil(now + self.settings.ttl)
        self.tokens[token] = expires_at
        return web.json_response(dict(token=token, expires_at=expires_at))

    def broadcast(self, message):
        payload = _dump(message)
        for peer in self.peers:
            peer.enqueue(payload, tick=message["t"] == "tick")

    def end(self, reason):
        if self.session_id is None:
            return
        session_id, self.session_id = self.session_id, None
        task, self.playback = self.playback, None
        if task is not asyncio.current_task():
            task.cancel()
        self.cooldown_until = time.monotonic() + COOLDOWN
        self.broadcast(dict(t="session", state="ended", id=session_id, reason=reason))

    async def play(self, session_id, max_s):
        origin = time.monotonic()
        clock = self.settings.speed
        for tick in self.recording.ticks[:max_s * 10]:
            await asyncio.sleep(max(0, origin + tick["sim"] / clock - time.monotonic()))
            self.broadcast(tick)
        self.broadcast(dict(
            t="report", id=session_id, checks=self.recording.checks,
            expected=self.recording.expected, gate=self.recording.gate,
        ))
        self.end("limit")

    def start(self, peer, message):
        if self.session_id is not None:
            peer.enqueue(_dump(dict(t="reject", why="busy")))
        elif time.monotonic() < self.cooldown_until:
            peer.enqueue(_dump(dict(t="reject", why="cooldown")))
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            self.session_id = f"{stamp}-{secrets.token_hex(2)}"
            seed = message.get("seed", secrets.randbits(32))
            self.broadcast(dict(t="session", state="started", id=self.session_id, seed=seed, first_ts=0))
            self.playback = asyncio.create_task(self.play(self.session_id, message.get("max_s", MAX_RUN)))

    async def receive(self, peer):
        recent = deque()
        async for frame in peer.ws:
            now = time.monotonic()
            while recent and recent[0] <= now - 1:
                recent.popleft()
            if len(recent) >= 30 or frame.type != WSMsgType.TEXT:
                break
            recent.append(now)
            if len(frame.data.encode("utf-8")) > MAX_MESSAGE:
                break
            try:
                message = json.loads(frame.data)
            except (ValueError, RecursionError):
                break
            kind = message.get("t") if isinstance(message, dict) else None
            if kind not in ("start", "ctl", "fault", "shot", "end"):
                break
            if peer is not self.driver:
                peer.enqueue(_dump(dict(t="reject", why="not_driver")))
                continue
            if not _valid_command(kind, message):
                break
            if kind == "start":
                self.start(peer, message)
            elif kind == "end":
                self.end("user")
        if not peer.ws.closed:
            await peer.ws.close(code=WSCloseCode.POLICY_VIOLATION, drain=False)

    async def websocket(self, request):
        protocols = request.headers.getall("Sec-WebSocket-Protocol", [])
        origin = request.headers.getall("Origin", [])
        if len(protocols) != 1 or len(origin) != 1 or origin[0] not in self.settings.origins:
            return _empty_404()
        offered = [item.strip() for item in protocols[0].split(",")]
        if (
            len(offered) != 2 or offered[0] != PROTOCOL
            or self.tokens.get(offered[1], 0) <= time.time()
        ):
            return _empty_404()
        ws = GatewaySocket(
            protocols=(PROTOCOL,), max_msg_size=MAX_MESSAGE + 1, compress=False, heartbeat=20,
        )
        if not ws.can_prepare(request).ok:
            return _empty_404()
        await ws.prepare(request)
        if len(self.peers) >= MAX_CLIENTS:
            await ws.close(code=WSCloseCode.TRY_AGAIN_LATER)
            return ws
        peer = Peer(ws)
        role = "viewer" if self.busy() else "driver"
        if role == "driver":
            self.driver = peer
        self.peers.add(peer)
        peer.enqueue(_dump(dict(
            t="welcome", role=role, busy=self.busy(), ready=True,
            limits=dict(max_s=MAX_RUN, cooldown_s=COOLDOWN),
        )))
        sender = asyncio.create_task(peer.send(request.transport))
        try:
            await self.receive(peer)
        finally:
            self.peers.remove(peer)
            if self.driver is peer:
                self.driver = None
                self.hold_until = time.monotonic() + DRIVER_HOLD
                self.end("disconnect")
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        return ws

    async def shutdown(self, app):
        await asyncio.gather(*(peer.ws.close(code=WSCloseCode.GOING_AWAY) for peer in tuple(self.peers)))


def create_app(settings):
    gateway = Gateway(settings)

    @web.middleware
    async def require_key(request, handler):
        if request.method == "GET" and request.path == "/ws":
            return await gateway.websocket(request)
        keys = request.headers.getall("X-Gateway-Key", [])
        if len(keys) != 1 or not _equal(keys[0], settings.key):
            return _empty_404()
        try:
            return await handler(request)
        except web.HTTPNotFound:
            return _empty_404()

    async def hide_server(request, response):
        response.headers.pop("Server", None)

    app = web.Application(middlewares=[require_key], client_max_size=1025)
    app.router.add_get("/healthz", gateway.health)
    app.router.add_post("/api/login", gateway.login)
    app.on_response_prepare.append(hide_server)
    app.on_shutdown.append(gateway.shutdown)
    return app


if __name__ == "__main__":
    try:
        settings = Settings.from_env()
        app = create_app(settings)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    web.run_app(app, port=settings.port, access_log=None)
