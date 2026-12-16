# AI 에이전트용 작업 지침

사용자의 목표는 ZEROWELL ZWH-820WI_V3 한 대를 SmartThings 한 장의 카드로 제어하는 것이다. [설치 순서](docs/setup.md), [오류 대응](docs/help.md), [기능표](docs/features.md)를 먼저 읽는다. 한국어로 한 번에 한 단계만 요청하고 성공하면 무엇이 보이는지 알려 준다.

## 1. 기존 설치부터 구분한다

- 현재 경로와 git status를 확인한다. 사용자 OS를 확인하고 해당 명령만 제시한다. Windows PowerShell에서는 한글을 UTF-8로 읽는다. macOS는 기본 터미널(zsh)을 사용한다. 숨김 파일은 존재 여부만 확인한다. 전체 환경 변수, 인증 파일, Schema 앱 원문, 요청 헤더를 출력하지 않는다.
- cloudflare/.local 아래 registration.json, setup.env, secrets.json, PIN.txt가 있거나 Worker와 기기가 존재하면 먼저 어느 단계까지 완료했는지 확인한다. 기존 운영 환경에는 registration.json이 없을 수도 있다. 실제 계정의 기기·프로필·Worker 정보를 우선한다.
- 기존 연결에서는 최초 설치, PIN 재승인, OAuth 시험, 연결 해제, 프로필 발행, 기기 삭제, 펌웨어 변경을 임의로 하지 않는다. PIN 재승인은 단일 세션을 교체한다. 실기기 조작과 외부 배포는 요청 범위를 확인한다.
- 새 계정이면 Smart Life 제어, Tuya 미국 서부 프로젝트와 제어 권한, 제품 ID 일치부터 확인한다. 로그인, QR 승인, 비밀값 입력은 사용자가 해당 서비스 또는 로컬 편집기에서 한다. 채팅으로 키를 받지 않는다. 계정과 조직이 섞이지 않게 한다.

## 2. 신규 설치 지원

1. 프로젝트 루트에서 Python 3.11 이상 가상환경을 만들고 `pip install -e ".[dev]"`를 실행한다. Windows는 프로젝트 루트의 smartthings.exe, macOS는 프로젝트 루트 아래 .local/st/node_modules/.bin/smartthings를 사용한다. Mac CLI 3.0.1은 Node.js 24.22.1 이상과 npm 11.4.2 이상이 필요하다. 설치 안내서 3단계대로 locations로 계정을 확인하고 cloudflare에서 Windows는 npm.cmd ci, macOS는 npm ci를 실행한다.
2. cloudflare에서 prepare.py로 비공개 입력 양식을 만든다. register.py는 로컬 준비만 한다. --register는 삼성 계정에 리소스를 생성한다. [설치 안내서](docs/setup.md)의 인수와 사용자가 지정한 CLI 경로를 사용한다. 생성 중에는 동일한 폴더와 조직을 유지한다.
3. register.py는 config/smartthings/generate.py의 8개 기능과 airflow, tank를 합친다. 기능 정의 → en/ko 번역 → 화면 → device-config → 기기 프로필 → 프로필 번역 순이다. YOUR_NAMESPACE는 등록 도구가 실제 발급값으로 치환한다. 템플릿을 그대로 업로드하지 않는다.
4. 중단되면 마지막 작업의 .result.json과 원격 리소스를 대조한다. registration.json의 기능별 키는 전체 ID, view는 vid, profile은 프로필 UUID, 하위 작업은 완료 여부다. 계정과 정의가 일치할 때만 누락된 항목을 복구한다. 남의 프로필을 재사용하거나 중복 생성하지 않는다.
5. 삼성 Schema 앱에는 OAUTH_CLIENT_ID/SECRET을 입력하고 발급된 별도 키를 ST_CLIENT_ID/SECRET으로 저장한다. 제품 초안을 연결한다. Workers 주소는 실제 계정에서 확인한다. 준비 완료 후 최초 배포만 --secrets-file을 쓴다. 운영 업데이트는 [Cloudflare 안내](cloudflare/README.md)를 따른다.
6. 서버 상태, UI의 기기 수, 센서 갱신, 사용자가 허용한 조작 결과를 따로 확인한다. CLI 명령 수락과 실제 기기 반응을 구별한다. 모의 테스트, 실기기 검증, 미확인 항목을 분리해 보고한다.

## 3. 구현과 검증

- 운영 코드는 cloudflare/src의 TypeScript Worker와 SQLite Durable Object다. index.ts는 Schema와 알람, oauth.ts는 승인, tuya.ts는 기기 접근, device.ts는 상태와 명령 변환을 담당한다. 30초 조회와 변경 시 전송을 유지한다. 원문 요청과 시간별 센서 이력을 영구 저장하지 않는다.
- src/nuckelavee/controls.py와 profiles/zwh-820wi-v3.dp-map.json이 제어값의 원본이다. 수정 후 cloudflare/generate.py로 controls.ts를 재생성한다. DP 101은 true가 음소거, DP 102는 false가 표시창 켜짐이다. DP 103은 무드등이다. 수면모드와 풍량의 상호작용을 보존한다.
- 자동화 목록 명령은 list.command 문자열, 상세 화면 목록은 list.command.name이다. config/smartthings/device-config.json의 명령 패치와 전원 emphasis 설정을 함께 검사한다. 기능을 수정해도 기존 삼성 계정 리소스는 자동 변경되지 않는다. 프로필의 vid와 기기 화면 조회가 캐시 때문에 달라질 수 있다.
- 설치와 배포에는 cloudflare 폴더의 도구를 사용한다. edge-driver는 LAN 통신 미완성이다.
- 아래는 프로젝트 루트 기준 오프라인 검증 명령이다. 가상환경에 개발 의존성과 cloudflare의 npm 패키지가 필요하다. 개발 의존성 설치 명령은 아래와 같다.

**Windows · PowerShell**

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

**macOS · 터미널**

```zsh
./.venv/bin/python -m pip install -e ".[dev]"
```

### 설치 후 오프라인 검사

**Windows · PowerShell**

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe cloudflare/generate.py
Set-Location cloudflare
npm.cmd run check
npm.cmd test
```

**macOS · 터미널**

```zsh
./.venv/bin/python -m pytest -q tests
./.venv/bin/python cloudflare/generate.py
cd cloudflare
npm run check
npm test
```

## 4. 공개 전 점검

git status와 git diff --cached --stat을 확인한다. 비밀값 검사 결과는 파일명만 출력한다. .env, .local, .wrangler, 개인 ID·도메인, 사용자 경로, CLI 실행 파일, 인증 응답, DB, APK, 원본 화면 캡처가 포함되면 제외한다. 폴더 전체를 압축하지 않는다. 기존 커밋 작성자 이메일도 확인한다. 사용자의 명시적 요청 없이 원격 저장소 생성, push, 공개, 라이선스 선택, 기존 이력 재작성을 하지 않는다.
