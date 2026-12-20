"""헤더 인증과 실시간 주행·녹화 재생을 제공하는 게이트웨이."""

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hmac
import json
import logging
import math
import os
from pathlib import Path
import queue
import secrets
import time

import zenoh
from aiohttp import WSCloseCode, WSMsgType, web

PROTOCOL = "vss-ct.v1"
MAX_CLIENTS = 5
MAX_MESSAGE = 2048
QUEUE_BYTES = 256 * 1024
SEND_TIMEOUT = 5
MAX_RUN = 300
COOLDOWN = 5
DRIVER_HOLD = 10
LOCK_TIME = 600
LOGIN_DELAY = 1
PATH_NAMES = (
    "Vehicle.Speed",
    "Vehicle.Cabin.Infotainment.HMI.SpeedUnit",
    "Vehicle.Powertrain.ElectricMotor.Power",
    "Vehicle.Powertrain.Transmission.CurrentGear",
    "Vehicle.Powertrain.Transmission.IsParkLockEngaged",
)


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
    source: str = "recording"
    trust_caddy: bool = False

    @classmethod
    def from_env(cls):
        key = os.environ.get("GATEWAY_KEY", "")
        password = os.environ.get("DRIVE_PASSWORD", "")
        if len(key) < 32:
            raise ValueError("GATEWAY_KEY는 32자 이상이어야 합니다.")
        if len(password) < 8:
            raise ValueError("DRIVE_PASSWORD는 8자 이상이어야 합니다.")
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
            os.environ.get("COMMIT", "dev"), os.environ.get("GATEWAY_SOURCE", "recording"),
            os.environ.get("TRUST_CADDY") == "1",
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

        # 녹화 데이터는 시작 시각을 뺀 초로 저장돼 있습니다. 정수 밀리초로 구간을 나눕니다.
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

    def finish(self):
        # leave 직전까지 쌓인 메시지를 보낸 뒤 전송 루프를 끝냅니다.
        self.queue.append((None, False))
        self.pending.set()

    async def send(self, transport):
        try:
            while not self.ws.closed:
                await self.pending.wait()
                if self.overloaded:
                    await self.ws.close(code=WSCloseCode.TRY_AGAIN_LATER, drain=False)
                    return
                payload, tick = self.queue.popleft()
                if payload is None:
                    return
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
        return type(message.get("seed", 0)) is int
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
        if settings.source not in ("recording", "live"):
            raise ValueError("GATEWAY_SOURCE는 recording 또는 live여야 합니다.")
        self.live = settings.source == "live"
        self.recording = None if self.live else Recording(settings.recording)
        self.alive = {}
        self.previous_id = None
        self.events = deque(maxlen=1024)
        self.reset_controls()
        self.tokens = {}
        self.limits = LoginLimits()
        self.peers = set()
        self.driver = None
        self.held_token = None
        self.hold_timer = None
        self.cooldown_until = 0
        self.session_id = None
        self.playback = None

    def reset_controls(self):
        self.seq = 0
        self.controls = dict(
            throttle=0, brake=0, gear="P",
            faults=dict(drop=[], drop_p=0, range_p=0, format_p=0, noise=False),
            shots=dict(range=0, format=0),
        )

    def ready(self):
        if not self.live:
            return True
        now = time.monotonic()
        return all(name in self.alive and now - self.alive[name] < 5 for name in ("provider", "tests"))

    def publish(self, kind, **payload):
        self.zenoh.put(
            f"ct/drive/{kind}", _dump(dict(session=self.session_id, **payload)),
            encoding=zenoh.Encoding.APPLICATION_JSON, congestion_control=zenoh.CongestionControl.BLOCK,
        )

    def command(self, kind, message):
        if kind == "ctl":
            self.controls.update({key: message[key] for key in ("throttle", "brake", "gear")})
        elif kind == "fault":
            self.controls["faults"] = {key: message[key] for key in self.controls["faults"]}
        elif kind == "shot":
            self.controls["shots"][message["kind"]] += 1
        if self.session_id:
            self.send_controls()

    def send_controls(self):
        self.seq += 1
        self.publish("cmd", seq=self.seq, **self.controls)

    def on_sample(self, key, data, received):
        if key.startswith("ct/alive/"):
            if not isinstance(data["commit"], str):
                raise TypeError
            self.alive[key.split("/")[-1]] = received
            return
        sid = data["session"]
        if key == "ct/live/reject":
            if not isinstance(sid, str) or not sid:
                raise ValueError
            if sid != self.session_id or self.driver is None:
                return
            kmh = data["kmh"]
            if (data["why"] != "gear" or data["from"] not in ("P", "R", "N", "D")
                    or data["to"] not in ("P", "R", "D") or data["from"] == data["to"]
                    or type(kmh) not in (float, int) or not math.isfinite(kmh)):
                raise ValueError
            # 차량의 실제 기어(from)와 거부된 기어(to)를 함께 보내 화면이 실제 기어로 되돌리게 한다.
            self.driver.enqueue(_dump({"t": "reject", "why": "gear", "from": data["from"], "to": data["to"]}))
            return
        if key == "ct/report":
            if sid == (self.session_id or self.previous_id):
                self.broadcast(dict(t="report", id=sid, **{
                    name: data[name] for name in ("checks", "expected", "gate", "injected")
                }))
            return
        if sid != self.session_id:
            return
        if key == "ct/live/event" and data["path"] in PATH_NAMES:
            self.events.append([
                data["t"], data["check"], PATH_NAMES.index(data["path"]), data["detail"],
            ])
        elif key == "ct/view/tick":
            self.broadcast(dict(t="tick", sim=data["sim"], can=data["can"], vss=data["vss"],
                                bad=data["bad"], ev=list(self.events)))
            self.events.clear()
        elif key == "ct/control/end":
            reason = data["reason"]
            if reason not in ("user", "limit", "idle"):
                raise ValueError
            self.end(reason, notify=False)

    async def bridge(self, app):
        config = zenoh.Config.from_json5(json.dumps({
            "mode": "client",
            "connect": {"endpoints": [os.getenv("ZENOH_CONNECT", "tcp/zenohd:7447")]},
        }))
        inbox = queue.Queue(maxsize=1024)
        reports = queue.Queue(maxsize=16)

        def enqueue(target):
            def callback(sample):
                try:
                    target.put_nowait((sample, time.monotonic()))
                except queue.Full:
                    pass
            return callback

        async def consume():
            while True:
                for target in (reports, inbox):
                    for _ in range(128):
                        try:
                            sample, stamp = target.get_nowait()
                        except queue.Empty:
                            break
                        key = str(sample.key_expr)
                        try:
                            self.on_sample(key, json.loads(sample.payload.to_bytes()), stamp)
                        except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as error:
                            logging.warning("%s 무시: %s", key, type(error).__name__)
                if self.session_id is not None and not self.ready():
                    self.end("server")
                await asyncio.sleep(0.005)

        with zenoh.open(config) as self.zenoh:
            subscriptions = [
                self.zenoh.declare_subscriber(key, enqueue(inbox))
                for key in ("ct/alive/*", "ct/control/*", "ct/view/tick", "ct/live/event", "ct/live/reject")
            ]
            subscriptions.append(self.zenoh.declare_subscriber("ct/report", enqueue(reports)))
            task = asyncio.create_task(consume())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def limit(self):
        await asyncio.sleep(MAX_RUN)
        self.end("limit")

    def seat(self):
        if self.driver is not None:
            return "taken"
        return "held" if self.hold_timer is not None else "free"

    def hold_fields(self):
        if self.hold_timer is None:
            return {}
        remaining = self.hold_timer.when() - asyncio.get_running_loop().time()
        return {"hold_s": round(max(0, remaining), 1)}

    def broadcast_seat(self):
        self.broadcast(dict(t="seat", state=self.seat(), **self.hold_fields()))

    def cancel_hold(self):
        if self.hold_timer is not None:
            self.hold_timer.cancel()
            self.hold_timer = None
            self.held_token = None

    def expire_hold(self):
        self.cancel_hold()
        self.broadcast_seat()

    def join(self, peer, token):
        if self.driver is None and (self.held_token is None or _equal(token, self.held_token)):
            self.cancel_hold()
            if self.live:
                self.reset_controls()
            self.driver = peer
        self.peers.add(peer)
        role = "driver" if self.driver is peer else "viewer"
        seat = self.seat()
        peer.enqueue(_dump(dict(
            t="welcome", role=role, seat=seat, busy=seat != "free", ready=self.ready(),
            limits=dict(max_s=MAX_RUN, cooldown_s=COOLDOWN), **self.hold_fields(),
        )))
        if role == "driver":
            self.broadcast_seat()

    def depart(self, peer, token, left):
        if self.driver is peer:
            self.end("user" if left else "disconnect")
            self.driver = None
            if not left:
                self.held_token = token
                self.hold_timer = asyncio.get_running_loop().call_later(DRIVER_HOLD, self.expire_hold)
            self.broadcast_seat()
        self.peers.remove(peer)

    async def health(self, request):
        return web.json_response(dict(
            ok=True, commit=self.settings.commit, ready=self.ready(), busy=self.seat() != "free",
        ))

    async def login(self, request):
        # 인증된 웹 서버의 IP를 우선하고, 배포 환경에서만 Caddy가 덮어쓴 헤더를 사용한다.
        peer = request.headers.get("X-Real-IP") if self.settings.trust_caddy else None
        ip = request.headers.get("X-Client-IP") or peer or request.remote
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

    def end(self, reason, *, notify=True):
        if self.session_id is None:
            return
        if self.live:
            if notify:
                self.publish("end", reason=reason)
            self.previous_id = self.session_id
            self.reset_controls()
            self.events.clear()
        session_id, self.session_id = self.session_id, None
        task, self.playback = self.playback, None
        if task is not asyncio.current_task():
            task.cancel()
        self.cooldown_until = time.monotonic() + COOLDOWN
        self.broadcast(dict(t="session", state="ended", id=session_id, reason=reason))

    async def play(self, session_id):
        origin = time.monotonic()
        clock = self.settings.speed
        try:
            async with asyncio.timeout(MAX_RUN):
                for tick in self.recording.ticks:
                    await asyncio.sleep(max(0, origin + tick["sim"] / clock - time.monotonic()))
                    self.broadcast(tick)
        except TimeoutError:
            self.end("limit")
            return
        self.broadcast(dict(
            t="report", id=session_id, checks=self.recording.checks,
            expected=self.recording.expected, gate=self.recording.gate,
        ))
        self.end("limit")

    def start(self, peer, message):
        if self.session_id is not None:
            peer.enqueue(_dump(dict(t="reject", why="busy")))
        elif not self.ready():
            peer.enqueue(_dump(dict(t="reject", why="not_ready")))
        elif time.monotonic() < self.cooldown_until:
            peer.enqueue(_dump(dict(t="reject", why="cooldown")))
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            self.session_id = f"{stamp}-{secrets.token_hex(2)}"
            seed = message.get("seed", secrets.randbits(32))
            if self.live:
                self.controls["shots"] = dict(range=0, format=0)
                self.publish("start", seed=seed, max_s=MAX_RUN, missing=message.get("missing", []),
                             noise=False)
                self.send_controls()
            self.broadcast(dict(t="session", state="started", id=self.session_id, seed=seed, first_ts=0))
            self.playback = asyncio.create_task(self.limit() if self.live else self.play(self.session_id))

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
            if kind == "leave":
                return True
            if kind not in ("start", "ctl", "fault", "shot", "end"):
                break
            if peer is not self.driver:
                peer.enqueue(_dump(dict(t="reject", why="not_driver")))
                continue
            if not _valid_command(kind, message):
                break
            if kind == "start":
                missing = message.get("missing", [])
                if self.live and (not isinstance(missing, list) or any(p not in PATH_NAMES for p in missing)):
                    break
                self.start(peer, message)
            elif kind == "end":
                self.end("user")
            elif self.live:
                self.command(kind, message)
        if not peer.ws.closed:
            await peer.ws.close(code=WSCloseCode.POLICY_VIOLATION, drain=False)
        return False

    async def serve_peer(self, peer, token, transport):
        self.join(peer, token)
        sender = asyncio.create_task(peer.send(transport))
        left = False
        try:
            left = await self.receive(peer)
        finally:
            self.depart(peer, token, left)
            if left:
                peer.finish()
                await sender
                await peer.ws.close(code=WSCloseCode.OK)
            else:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)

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
        await self.serve_peer(Peer(ws), offered[1], request.transport)
        return ws

    async def shutdown(self, app):
        self.cancel_hold()
        self.end("disconnect")
        self.driver = None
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
    if gateway.live:
        app.cleanup_ctx.append(gateway.bridge)
    app.router.add_get("/healthz", gateway.health)
    app.router.add_get("/api/health", gateway.health)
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
