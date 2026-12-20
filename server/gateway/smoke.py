"""실행 중인 게이트웨이에서 로그인과 녹화 재생을 확인합니다."""

import asyncio
import os

from aiohttp import ClientError, ClientSession, ClientTimeout


async def smoke():
    base = f"http://127.0.0.1:{os.environ.get('PORT') or 8080}"
    origins = os.environ["ALLOWED_ORIGINS"].split(",")
    origin = next((item.strip() for item in origins if item.strip()), None)
    if origin is None:
        raise SystemExit("스모크 테스트에 허용 Origin이 하나 이상 필요합니다.")

    async with ClientSession(timeout=ClientTimeout(total=10)) as client:
        async with client.post(
            f"{base}/api/login",
            headers={"X-Gateway-Key": os.environ["GATEWAY_KEY"]},
            json={"password": os.environ["DRIVE_PASSWORD"]},
        ) as login:
            if login.status != 200:
                raise SystemExit(f"로그인 HTTP {login.status}")
            token = (await login.json())["token"]

        async with client.ws_connect(
            f"{base}/ws", protocols=("vss-ct.v1", token), origin=origin
        ) as ws:
            welcome = await ws.receive_json(timeout=3)
            if welcome.get("role") != "driver":
                raise SystemExit("스모크 테스트에 빈 운전자 자리가 필요합니다.")
            assert welcome["seat"] == "taken" and welcome["limits"]["max_s"] == 300
            assert await ws.receive_json(timeout=3) == {"t": "seat", "state": "taken"}
            await ws.send_json({"t": "start"})
            started = await ws.receive_json(timeout=3)
            assert started["state"] == "started"
            loop = asyncio.get_running_loop()
            start = loop.time()
            ticks = 0
            async with asyncio.timeout(welcome["limits"]["max_s"] + 5):
                while True:
                    message = await ws.receive_json()
                    if message["t"] == "tick" and loop.time() - start <= 6:
                        ticks += 1
                    if message["t"] == "report":
                        assert message["id"] == started["id"]
                        assert ticks >= 50, ticks
                        ended = await ws.receive_json()
                        assert ended["t"] == "session" and ended["reason"] == "limit"
                        await ws.send_json({"t": "leave"})
                        assert await ws.receive_json() == {"t": "seat", "state": "free"}
                        assert (await ws.receive()).data == 1000
                        print(f"로그인·WS·start 성공, 첫 6초 tick {ticks}개, report={message['gate']}, ended=limit")
                        return


if __name__ == "__main__":
    try:
        asyncio.run(smoke())
    except ClientError as error:
        raise SystemExit(f"게이트웨이 요청 실패 ({type(error).__name__})") from None
