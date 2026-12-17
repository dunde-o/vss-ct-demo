# vss-ct-demo

## 신호 표

| DBC 신호 이름 | CAN ID | VSS 경로 | VSS datatype | VSS allowed·min·max | 프로젝트 범위(VSS에 없을 때) | DBC 단위 | VSS 단위 | interval_ms | transform |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DI_uiSpeed | 0x257 | Vehicle.Speed | float | - | 0~300 | - | km/h | 100 | - |
| RearPower266 | 0x266 | Vehicle.Powertrain.ElectricMotor.Power | int16 | - | -500~500 | kW | kW | 100 | - |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.CurrentGear | int8 | - | - | - | - | 100 | DI_GEAR_D→1, DI_GEAR_P→0, DI_GEAR_INVALID→0, DI_GEAR_R→-1 |
| DI_gear | 0x118 | Vehicle.Powertrain.Transmission.IsParkLockEngaged | boolean | - | - | - | - | 100 | DI_GEAR_D→false, DI_GEAR_P→true, DI_GEAR_INVALID→false, DI_GEAR_R→false |
| DI_uiSpeedUnits | 0x257 | Vehicle.Cabin.Infotainment.HMI.SpeedUnit | string | METERS_PER_SECOND, MILES_PER_HOUR, KILOMETERS_PER_HOUR | - | - | - | 100 | DI_SPEED_MPH→MILES_PER_HOUR, DI_SPEED_KPH→KILOMETERS_PER_HOUR |

- `Vehicle.Cabin.Infotainment.Media.Played.Album`과 `Vehicle.Cabin.Infotainment.Media.Volume`은 속도 단위 비트를 재사용하는 예제 매핑이어서 제외했습니다.
- 정수형 값은 Python `round()`로 가장 가까운 정수로 반올림하며 정확히 절반이면 짝수를 택합니다. `RearPower266`의 DBC 배율은 0.5입니다.
- 기록 전체의 속도 단위 비트가 1(KPH)이므로 `Vehicle.Speed`는 변환 없이 km/h로 보냅니다.
