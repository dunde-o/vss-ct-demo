# data

| 파일 | 출처 | 바꾼 점 |
| --- | --- | --- |
| `candump-60s.log` | Eclipse KUKSA CAN Provider `candump.log` | **바꾼 파일이다.** 원본의 첫 프레임 기준 28초 이상 88초 미만 구간만 잘라 냈다. 줄 내용은 원본과 같다. |
| `Model3CAN.dbc` | Eclipse KUKSA CAN Provider (원래 joshwardell/model3dbc) | 바꾸지 않았다. |
| `vss_dbc.json` | Eclipse KUKSA CAN Provider `mapping/vss_6.0/vss_dbc.json` (COVESA VSS 6.0 정의 포함) | N 기어 두 줄 추가(VSS 표준대로 CurrentGear 0, IsParkLockEngaged false), Vehicle.Speed를 부호 있는 실제 속도 DI_vehicleSpeed로 변경 |

This directory contains third-party data. `candump-60s.log` was modified by this
project: it is an excerpt (seconds 28 to 88 from the first frame) of `candump.log`
from Eclipse KUKSA CAN Provider. `vss_dbc.json` was modified by this project: two
entries map the DBC gear value N (CurrentGear 0, IsParkLockEngaged false), and
`Vehicle.Speed` now uses the signed velocity signal `DI_vehicleSpeed`.
`Model3CAN.dbc` is unmodified. Sources, commit and licenses are listed in `../../NOTICE`.
