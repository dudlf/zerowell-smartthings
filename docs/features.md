# 지원 기능 매핑 (`ZWH-820WI_V3` 실기기 `kah29v0h4wdut7pc` 16-DP 스펙 확정)

| 제로웰 가습기 기능 (실제 DP) | SmartThings 컴포넌트 · Capability | 동작 설명 |
| --- | --- | --- |
| 전원 On / Off (`DP 1` `switch`) | `main` · `st.switch` | 가습기 전원 켜기 / 끄기 |
| 풍량 (`DP 23` `level`) | `main` · `zerowellAirflow` | 자동풍 / 1단 / 2단 / 3단 목록. 풍량 선택 시 수면모드가 해제됩니다. |
| 현재 실내 습도 (`DP 14` `humidity_current`, 0.1% 스케일) | `main` · `st.relativeHumidityMeasurement` (`%`) | 현재 습도 센서 표시 및 습도 기반 SmartThings 루틴 트리거 |
| 현재 실내 온도 (`DP 10` `temp_current`, 0.1℃ 스케일) | `main` · `st.temperatureMeasurement` (`C`) | 내장 온도 센서 표시 및 온도 기반 루틴 트리거 |
| 실내 공기질 TVOC (`DP 32` `tvoc` / `DP 106` `tvoc_quality_value`) | `main` · `st.tvocMeasurement` (`ppm`) & `st.airQualityHealthConcern` | 실시간 TVOC 농도 수치(`ppm`) 및 공기질 등급 (`good` / `moderate` / `unhealthy` / `veryUnhealthy`) |
| 새로고침 & 연결 상태 | `main` · `st.refresh` & `st.healthCheck` | 앱에서 아래로 당겨 즉시 상태 동기화 및 온라인 상태 표시 |
| 무드등 (`DP 103` `ramp_rate`) | `zerowellLight` | 꺼짐 / 자동 / 낮음 / 중간 / 높음 |
| 타이머 (`DP 19` `countdown_set`) | `zerowellTimer` | 예약 취소 및 1~6시간 설정. 표시값은 설정 시간이며 남은 시간을 제공하지 않습니다. |
| 자동풍 목표 습도 (`DP 105` `auto_humidity_adj`) | `zerowellTarget` | 50~70% 중 5% 간격. 풍량 모드는 변경하지 않습니다. |
| 버튼음 음소거 (`DP 101` `switch_1`) | `zerowellMute` | 켜짐 = `true` (무음), 꺼짐 = `false` (버튼음 사용) |
| 습도 표시 보정 (`DP 104` `adjust_humidity`) | `zerowellOffset` | -30%, -20%, -10%, 기본, +10%, +15% |
| 디스플레이 (`DP 102` `switch_8`) | `zerowellDisplay` | 본체 표시창 켜짐은 false, 꺼짐은 true입니다. 무드등과 독립적으로 작동합니다. |
| 수면모드 (`DP 16` `sleep`) | `zerowellSleep` | 단일 기기 상세 화면 내 취침 초저소음 모드 스위치 |
| 차일드락 (`DP 29` `child_lock`) | `zerowellLock` | 단일 기기 상세 화면 내 본체 버튼 잠금 스위치 |
| 수위센서 (`DP 22` `fault`) | `main` · `zerowellTank` | 물 부족 / 물 충분. 본체 결합 오류는 별도 안내하며 데이터가 없으면 확인 불가로 표시합니다. 잔량 측정값은 제공되지 않습니다. |
