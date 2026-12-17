# vss-ct-demo

## 실행

필요한 것: Docker(Compose v2 포함), python3. 호스트에서 도는 스크립트는 파이썬 표준 라이브러리만 쓴다.

```sh
scripts/run-all.sh             # 시나리오 8개를 차례로 돌리고 게이트로 판정한다
python3 scripts/export_web.py  # out/의 결과를 web/public/runs/로 내보낸다
```

- 한 번에 하나만 실행한다. compose 프로젝트 이름(`vss-ct-demo`)과 provider 컨테이너 이름이 고정돼 있다.
- 기록은 기본 10배속으로 재생한다. `SPEED=1 scripts/run-all.sh`처럼 바꿀 수 있다.
- 결과는 `out/<시나리오>/`에 남는다. 게이트는 실제 판정이 `expected.json`과 같으면 통과다.

### 결과 화면

Node 24(`web/.nvmrc`)와 pnpm이 필요하다.

```sh
cd web
pnpm install
pnpm dev   # http://localhost:3000
```

## 신호 표

| DBC 신호 이름 | CAN ID | VSS 경로 | VSS datatype | VSS allowed·min·max | 프로젝트 범위(VSS에 없을 때) | DBC 단위 | VSS 단위 | interval_ms | transform |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DI_uiSpeed | 0x257 | Vehicle.Speed | float | - | 0~300 | - | km/h | 100 | - |
| RearPower266 | 0x266 | Vehicle.Powertrain.ElectricMotor.Power | int16 | - | -500~500 | kW | kW | 100 | - |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.CurrentGear | int8 | - | - | - | - | 100 | DI_GEAR_D→1, DI_GEAR_P→0, DI_GEAR_INVALID→0, DI_GEAR_R→-1 |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.IsParkLockEngaged | boolean | - | - | - | - | 100 | DI_GEAR_D→false, DI_GEAR_P→true, DI_GEAR_INVALID→false, DI_GEAR_R→false |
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

- 화면이 쓰는 시나리오 설명은 `scenarios.json`에 있다.
- 표본이 없는 신호는 도착 검사가 잡고 간격 검사는 건너뛴다.
- 무작위는 고정 seed라 결과가 매번 같다.

## 출처와 라이선스

CAN 기록, DBC, VSS 매핑은 외부 프로젝트에서 가져왔다. 출처, 커밋, 라이선스는 `NOTICE`에, 바꾼 파일은 `data/README.md`에 적었다.
