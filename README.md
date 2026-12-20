# vss-ct-demo

실차 CAN 기록을 VSS 신호로 바꿔 Zenoh로 보내고, 테스트 컨테이너가 받은 신호를 검사해 판정하는 작은 지속 테스트(CT) 데모다. 일부러 결함을 넣은 시나리오가 기대한 검사에서만 실패하는지까지 자동으로 확인한다.

## 구성

| 경로 | 내용 |
| --- | --- |
| `server/` | 도커 쪽 전부. provider(CAN을 VSS로 바꿔 보내고 결함을 넣음), tests(검사 4종으로 판정), gateway(웹이 붙는 입구), 시나리오와 기대표, 실행 스크립트 |
| `web/` | Next.js 운전 화면(`/`). 로그인, 실시간 주행과 관전, 결과지 |
| `.github/workflows/ct.yml` | `server/`가 바뀐 main push에서 단위 테스트, 시나리오 10개와 게이트, 실시간 주행 스모크를 돌리고 통과하면 이미지를 올린다 |

## 실행

필요한 것: Docker(Compose v2 포함), python3. 호스트에서 도는 스크립트는 파이썬 표준 라이브러리만 쓴다.

### 시나리오와 게이트

```sh
(
cd server
scripts/run-all.sh   # 시나리오 10개를 차례로 돌리고 게이트로 판정한다
)
```

- 한 번에 하나만 실행한다. compose 프로젝트 이름(`vss-ct-demo`)과 provider 컨테이너 이름이 고정돼 있다.
- 기록은 기본 10배속으로 재생한다. `SPEED=1 scripts/run-all.sh`처럼 바꿀 수 있다.
- 결과는 `server/out/<시나리오>/`에 남는다. 게이트는 실제 판정이 `expected.json`과 같으면 통과다.

### 실시간 주행과 운전 화면

Node 24(`web/.nvmrc`)와 pnpm이 필요하다.

```sh
cp server/.env.example server/.env    # GATEWAY_KEY, DRIVE_PASSWORD, ALLOWED_ORIGINS(http://localhost:3000)를 채운다
docker compose -f server/compose.live.yaml up -d --build   # zenohd, provider, tests, gateway(127.0.0.1:8080)
cp web/.env.example web/.env.local    # 같은 GATEWAY_KEY와 로컬 주소를 채운다
(cd web && pnpm install && pnpm dev)  # http://localhost:3000
```

- 왼쪽 입력 콘솔에서 기어, 가속·브레이크 페달, 결함 주입을 조작하면 gateway가 provider로 전달하고, provider의 가상 차량이 그 조작으로 CAN 프레임을 만든다. 오른쪽 출력 기록지는 계기, 신호 그래프, CAN·VSS 로그, 주행 중 감지를 보여 준다.
- 주행을 끝내면 tests가 판정한 결과지(검사 4종, 서버 기대값과의 일치, 주입한 결함)가 온다.
- 운전석은 한 명이다. 같은 주소로 들어온 다른 사람은 같은 주행을 관전한다. 나가기나 주행 종료는 운전석을 바로 비우고, 연결이 갑자기 끊기면 같은 로그인에만 10초 동안 맡아 둔다.
- 주행은 종료할 때까지 이어지고 안전 상한은 5분이다. 조작 명령이 2초 끊기면 페달을 놓고 약하게 제동하며, 32초 끊기면 주행을 끝낸다.

- gateway는 `X-Gateway-Key` 헤더가 맞는 HTTP 요청에만 답하고, 나머지는 본문 없는 404로 답한다. 키는 Next 서버 쪽 Route Handler만 들고 있다.
- WebSocket은 로그인 토큰과 허용 Origin이 맞아야 열린다.

### 이미지

```sh
server/scripts/images.sh build            # provider, tests, gateway
server/scripts/images.sh push gateway     # 이름을 주면 그것만
```

- `REGISTRY`(기본 `ghcr.io/dunde-o`), `TAG`(기본 커밋 해시 12자리), `ALSO_LATEST=1`, `PLATFORM`으로 바꾼다.
- 커밋되지 않은 변경이 있으면 올리지 않는다.

## 신호 표

| DBC 신호 이름 | CAN ID | VSS 경로 | VSS datatype | VSS allowed·min·max | 프로젝트 범위(VSS에 없을 때) | DBC 단위 | VSS 단위 | interval_ms | transform |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DI_vehicleSpeed | 0x257 | Vehicle.Speed | float | - | -40~300 | kph | km/h | 100 | - |
| RearPower266 | 0x266 | Vehicle.Powertrain.ElectricMotor.Power | int16 | - | -500~500 | kW | kW | 100 | - |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.CurrentGear | int8 | - | - | - | - | 100 | DI_GEAR_D→1, DI_GEAR_P→0, DI_GEAR_N→0, DI_GEAR_INVALID→0, DI_GEAR_R→-1 |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.IsParkLockEngaged | boolean | - | - | - | - | 100 | DI_GEAR_D→false, DI_GEAR_P→true, DI_GEAR_N→false, DI_GEAR_INVALID→false, DI_GEAR_R→false |
| DI_uiSpeedUnits | 0x257 | Vehicle.Cabin.Infotainment.HMI.SpeedUnit | string | METERS_PER_SECOND, MILES_PER_HOUR, KILOMETERS_PER_HOUR | - | - | - | 100 | DI_SPEED_MPH→MILES_PER_HOUR, DI_SPEED_KPH→KILOMETERS_PER_HOUR |

- `Vehicle.Cabin.Infotainment.Media.Played.Album`과 `Vehicle.Cabin.Infotainment.Media.Volume`은 속도 단위 비트를 재사용하는 예제 매핑이어서 뺐다.
- 정수형 값은 Python `round()`로 가장 가까운 정수로 반올림하고, 정확히 절반이면 짝수를 고른다. `RearPower266`의 DBC 배율은 0.5다.
- 기록 전체의 속도 단위 비트가 1(KPH)이므로 `Vehicle.Speed`는 변환 없이 km/h로 보낸다.

## 시나리오

| 이름 | 결함을 넣는 곳 | 무엇을 하나 | 기대 판정 |
| --- | --- | --- | --- |
| normal | - | 원본 프레임을 변환해 다섯 신호를 보낸다. | 모두 통과 |
| drop | 변환 앞 | 30초부터 0x257 프레임을 버려 속도와 속도 단위 표본이 끊긴다. | 간격만 실패 |
| out_of_range | 변환 뒤 | 30초부터 31초 직전까지 속도를 999.0 km/h로 바꾼다. | 값 범위만 실패 |
| missing | 변환 뒤 | 기어 표본을 처음부터 끝까지 보내지 않는다. 주차 잠금 표본은 보낸다. | 도착만 실패 |
| bad_format | 변환 뒤 | 정상 표본과 함께 30초에 형식이 깨진 메시지 5개를 보낸다. | 형식만 실패 |
| noise | 변환 뒤 | 속도 ±0.5 km/h, 모터 출력 ±2 kW, 모든 신호의 기록 시각에 0~0.08초의 균등 잡음을 더한다. | 모두 통과 |
| noise_heavy | 변환 뒤 | 전체 기록에서 속도와 모터 출력 표본을 각각 3% 확률로 골라 속도에 400 km/h, 출력에 ±800 kW를 더한다. | 값 범위만 실패 |
| combined | 변환 앞과 뒤 | 40초부터 0x266 프레임을 버리고, 30~31초 구간 속도를 999.0 km/h로 바꾸며, 30초에 형식이 깨진 메시지 5개를 보낸다. | 값 범위·간격·형식 실패 |
| drive_clean | - | 가상 차량 30초 주행. D로 가속, 타력, 제동, 정지 뒤 R로 후진, P. | 모두 통과 |
| drive_faults | 변환 앞과 뒤 | 가상 차량 20초 주행 중 0x257을 2초 끊고, 속도를 1초 동안 999.0 km/h로 바꾸고, 깨진 메시지 5개를 보낸다. | 값 범위·간격·형식 실패 |

- 시나리오 설명은 `server/scenarios.json`에 있다.
- 표본이 없는 신호는 도착 검사가 잡고 간격 검사는 건너뛴다.
- 무작위는 고정 seed라 결과가 매번 같다.
- 게이트는 실제 판정이 `expected.json`과 같은지에 더해, 넣은 결함으로 계산한 기대 판정(`server/tests/expect.py`)이 `expected.json`과 같은지도 본다.

## 가상 차량

`server/drives/<시나리오>.jsonl`이 있는 시나리오는 기록 재생 대신 가상 차량(`server/provider/vehicle.py`)이 CAN 프레임을 만든다.

- 10ms 틱마다 가속·브레이크·기어로 속도와 모터 출력을 계산하고, 기록과 같은 ID·주기(0x118·0x266 매 틱, 0x257 2틱마다)로 DBC 인코딩한다. 다른 신호는 기록의 첫 프레임 값을 쓰고, 체크섬은 재현하지 않는다.
- 시각은 틱 번호로 정하므로 같은 조작 파일이면 프레임과 판정이 매번 같다.
- 실제 속도(`Vehicle.Speed`)는 기어와 관계없이 전진할 때 양수, 후진할 때 음수다. 계기판 표시 속도(`DI_uiSpeed`)는 속도의 크기를 반올림한 값이다.
- 실제 속도가 2 km/h 미만이면 R, -2 km/h 초과이면 D로 전환할 수 있다. P는 -2 km/h 초과, 2 km/h 미만일 때만 허용한다. N은 언제든 선택할 수 있고 최소 0.5초간 유지한다. N에서는 VSS 표준대로 기어 0, 주차 잠금 false를 보내 P(기어 0, 주차 잠금 true)와 구분한다.

조작 파일은 첫 줄 머리와 바뀌는 틱만 적는다.

```json
{"seed": 2026121802, "epoch": 1767225600.0, "max_s": 20, "missing": [], "noise": false}
{"tick": 100, "gear": "D", "throttle": 1}
{"tick": 500, "faults": {"drop": [599], "drop_p": 0, "range_p": 0, "format_p": 0, "noise": false}}
```

- `faults`: 끊을 CAN ID(`drop`, 켜면 최소 0.5초), 확률 결함(`drop_p`·`format_p`는 매 초, `range_p`는 표본마다), 약한 잡음(`noise`).
- `shots`: 버튼 누른 횟수 누계. `range`가 늘면 그 틱부터 1초 동안 속도 999.0, `format`이 늘면 누름마다 깨진 메시지 5개.
  범위 이탈 버튼을 누른 뒤 속도 프레임이 끊겨 999.0을 한 번도 보내지 못하면 해당 구간을 결과의 `injected.range_unsent`에 기록한다.
- `max_s`는 600초 이하. 잘못된 값은 시작 전에 거부한다.

## 출처와 라이선스

CAN 기록, DBC, VSS 매핑은 외부 프로젝트에서 가져왔다. 출처, 커밋, 라이선스는 `NOTICE`에, 바꾼 파일은 `server/data/README.md`에 적었다.
