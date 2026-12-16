# 운영 및 개발 참고

처음 설치할 때는 [설치 안내서](../docs/setup.md)를 따르세요. 한 사용자와 한 대만 지원합니다. PIN으로 재인증하면 기존 세션을 대체합니다.

연결 후 `linked`와 `polling`이 true가 되고 `last_read`가 약 30초마다 갱신됩니다. `last_push`는 변경된 상태를 SmartThings가 수락한 시각입니다. 두 값의 단위는 Unix 밀리초입니다. `sync_error`가 true이면 다음 조회를 60초 후에 재시도합니다. 연결 해제 시 알람과 콜백 정보를 제거합니다.

`authorized`는 OAuth 세션 보유 여부입니다. 이 값만 true이고 `linked`가 false라면 `callback_status`를 확인합니다. 콜백 자격증명이 없을 때는 SmartThings 앱의 연결된 서비스에서 ZEROWELL Humidifier를 새로고침하면 기기 검색 응답으로 새 권한을 요청합니다. 요청은 1분 간격으로 제한합니다. 기기 상세 화면에서 새로고침하면 상태만 조회합니다.

Tuya 미국 리전에서 속성은 매 주기 조회하고 온라인 상태는 5분 동안 캐시합니다. 직접 새로고침하거나 명령을 보내면 온라인 상태도 새로 읽습니다. 가습기 타이머는 DP 19로 처리합니다. Durable Object 알람은 상태 동기화만 담당합니다.

## 개발 및 재배포

설치 안내서 3단계에서 만든 가상환경을 사용합니다. 프로젝트 안의 `cloudflare` 폴더에서 본인 운영체제에 해당하는 명령만 실행하세요. 마지막 줄은 실제 배포이므로 계정과 Worker 이름을 확인하고 위 검사가 모두 통과한 뒤 실행하세요.

**Windows · PowerShell**

```powershell
npm.cmd ci
..\.venv\Scripts\python.exe generate.py
npm.cmd run check
npm.cmd test
npm.cmd run deploy -- --keep-vars
```

**macOS · 터미널**

```zsh
npm ci
../.venv/bin/python generate.py
npm run check
npm test
npm run deploy -- --keep-vars
```

`generate.py`는 기존 Python 제어 정의와 DP 프로필에서 `src/controls.ts`를 생성합니다.

기존 비밀값은 유지합니다. 새 설치용 파일로 덮어쓰면 인증이 끊길 수 있습니다.
