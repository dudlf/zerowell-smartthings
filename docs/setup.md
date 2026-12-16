# 처음 설치하기 · Windows와 macOS

[첫 화면](../README.md) · [막혔을 때](help.md)

준비물은 가습기, 집 Wi-Fi, 휴대폰과 컴퓨터(Windows PC 또는 Mac)입니다. 휴대폰은 Smart Life와 SmartThings, 컴퓨터는 Tuya·삼성·Cloudflare 설정에 사용합니다. **이미 연동한 분은 [업데이트 안내](../cloudflare/README.md)부터 확인하세요.** 처음부터 다시 등록하면 기존 연결에 영향을 줄 수 있습니다.

## 1. 휴대폰에서 가습기 확인하기

1. 제품 라벨에서 모델을 확인합니다. 기존 제로웰 앱을 사용 중이면 예약 설정과 연결 정보를 먼저 기록하세요. Wi-Fi 재등록으로 기존 앱의 연결이 풀릴 수 있습니다.
2. 휴대폰 앱스토어에서 **Smart Life – Smart Living**을 설치하고 로그인합니다. 이미 여기서 가습기가 보이면 4번으로 가세요.
3. 제품 설명서에 따라 Wi-Fi 연결 대기 상태로 만들고 Smart Life 오른쪽 위 **+ → 기기 추가**를 누릅니다. 가습기를 선택하고 집 Wi-Fi에 연결합니다.
4. 현재 습도와 전원 상태를 확인합니다. 무드등을 한 단계 바꿔 본체가 반응하면 원래대로 되돌립니다.

**확인**　Smart Life에서 작동해야 다음 단계로 넘어갈 수 있습니다. 이후에도 이 앱에서 기기를 삭제하지 마세요.

<a id="tuya"></a>
## 2. 컴퓨터에서 Tuya가 가습기를 볼 수 있게 하기

Tuya는 Smart Life와 가습기를 연결하는 서비스입니다. 컴퓨터의 개발자 계정과 휴대폰의 Smart Life 계정은 QR 코드로 연결합니다.

1. [Tuya 개발자 사이트](https://platform.tuya.com/)에 가입하고 **Cloud → Project Management** 또는 **Development → Create Cloud Project**를 엽니다.
2. 이름은 `zerowell-home`, 업종과 개발 방식은 **Smart Home**으로 선택합니다. 이 프로젝트 코드는 **Western America Data Center**를 사용합니다. 계정에 맞는 데이터센터가 다르면 이 안내서대로 배포하지 마세요.
3. IoT Core, Authorization Token Management, Smart Home Basic Service 등 기기 조회와 제어 권한을 확인하고 승인합니다. 유료 결제 화면이 뜨면 중단하고 무료 체험 가능 여부와 만료일을 확인하세요.
4. 프로젝트 **Devices → Link App Account → Add App Account**에서 QR을 표시합니다. 휴대폰 Smart Life의 **나 → 스캔**으로 읽고 승인합니다. 가능하면 가습기만 선택하고 **Controllable** 권한을 줍니다.
5. **All Devices**에서 가습기를 엽니다. 제품 종류를 나타내는 Product ID가 `kah29v0h4wdut7pc`인지 확인합니다. 내 기기만의 번호인 **Device ID**는 별개입니다.
6. **Overview → Authorization Key**에서 Access ID와 Access Secret 위치를 확인합니다. 컴퓨터 브라우저를 열어 두세요.

**확인**　미국 서부의 기기 목록에서 내 가습기가 온라인이고 Product ID도 일치합니다. 기기가 없으면 [문제 해결](help.md)을 먼저 보세요.

## 3. 컴퓨터에 설치 도구 준비하기

1. GitHub에서 초록색 **Code → Download ZIP**을 누르고 압축을 풉니다. 클라우드에 자동 공유되지 않는 개인 폴더를 쓰세요. Git 프로그램은 필요 없습니다.
2. [Windows용 Python](https://www.python.org/downloads/windows/) 또는 [macOS용 Python](https://www.python.org/downloads/macos/)에서 Python 3.12 설치 파일을 받아 설치합니다. Windows에서 실행 경로 추가 옵션이 나오면 선택합니다.
3. [Node.js 다운로드](https://nodejs.org/en/download)에서 운영체제에 맞는 설치 파일을 받습니다. Windows는 22.19 이상 LTS, Mac은 **24.22.1 이상과 npm 11.4.2 이상**이 필요합니다. Mac에서는 [SmartThings CLI 공식 설치법](https://github.com/SmartThingsCommunity/smartthings-cli#installation)의 npm 패키지를 이 프로젝트 안에 설치합니다.

이제부터 **내 컴퓨터에 해당하는 명령 묶음만** 한 줄씩 실행하세요. 입력한 줄의 작업이 끝나고 다음 입력 표시가 나오면 다음 줄을 실행합니다. 오류가 뜨면 [문제 해결](help.md)부터 확인하세요.

### 3-1. 삼성 계정 연결

**Windows · PowerShell**

[SmartThings CLI 릴리스](https://github.com/SmartThingsCommunity/smartthings-cli/releases)에서 일반 인텔·AMD PC용 `smartthings-windows-x64.zip`을 받아 압축을 풉니다. `smartthings.exe`를 **README.md가 있는 폴더**에 둡니다. 그 폴더의 탐색기 주소 표시줄에 `powershell`을 입력하고 Enter를 누릅니다.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\smartthings.exe locations
```

**macOS · 터미널**

Finder에서 **README.md가 있는 폴더**를 엽니다. ⌘+스페이스로 터미널을 검색해 실행합니다. 터미널에 `cd`를 입력하고 스페이스를 한 번 누른 뒤, Finder에서 해당 폴더를 터미널로 끌어 놓고 Return을 누릅니다. 첫 세 줄에서 Python 3.11 이상, Node.js 24.22.1 이상, npm 11.4.2 이상인지 확인하세요.

```zsh
python3 --version
node --version
npm --version
python3 -m venv .venv
./.venv/bin/python -m pip install -e .
mkdir -p .local/st
npm install --prefix .local/st @smartthings/cli@3.0.1
./.local/st/node_modules/.bin/smartthings locations
```

**공통 확인**　브라우저가 열리면 휴대폰 SmartThings와 **같은 삼성 계정**으로 승인합니다. 장소 목록에서 가습기를 둘 집이 보이는지 확인하세요.

### 3-2. Cloudflare 로그인과 설정 파일 열기

같은 창에서 계속합니다. 첫 줄은 프로젝트 안의 `cloudflare` 폴더로 이동하는 명령입니다.

**Windows · PowerShell**

```powershell
Set-Location cloudflare
npm.cmd ci
.\node_modules\.bin\wrangler.cmd login
..\.venv\Scripts\python.exe prepare.py
notepad.exe .local\setup.env
```

**macOS · 터미널**

```zsh
cd cloudflare
npm ci
./node_modules/.bin/wrangler login
../.venv/bin/python prepare.py
open -e .local/setup.env
```

Cloudflare 로그인이 열리면 본인 계정을 확인하고 허용합니다. 계정이 없다면 [가입](https://dash.cloudflare.com/sign-up)하세요. **이후 모든 명령은 cloudflare 폴더에서** 실행합니다. 창을 닫았다면 3-1에서 창을 연 방법대로 이번에는 `cloudflare` 폴더에서 PowerShell이나 터미널을 엽니다.

열린 `setup.env` 파일의 각 줄에서 `=` 오른쪽에만 값을 붙여넣고 Windows 메모장은 Ctrl+S, Mac 텍스트 편집기는 ⌘+S로 저장합니다. Mac에서는 일반 텍스트 형식을 유지하세요. 파일 이름은 바꾸지 않습니다.

| 입력할 줄 | 어디서 가져오나요? |
|---|---|
| TUYA_ACCESS_ID | 2단계 Overview의 Access ID |
| TUYA_ACCESS_SECRET | 같은 화면의 Access Secret |
| DEVICE_ID | All Devices의 Device ID |

나머지 빈 줄은 뒤에서 채웁니다. **OAUTH로 시작하는 두 줄은 자동으로 만들어졌으므로 유지하세요.** 이 파일과 PIN은 누구에게도 보내지 마세요.

## 4. 가습기 화면을 삼성 계정에 등록하기

첫 명령은 컴퓨터에서 파일만 만듭니다. 두 번째 명령은 로그인한 삼성 계정에 기능 10개와 한·영 번역, 화면 구성, 기기 프로필을 등록합니다. 프로필은 가습기 카드에서 어떤 버튼과 센서를 보여줄지 정하는 설계도입니다.

**Windows · PowerShell**

```powershell
..\.venv\Scripts\python.exe register.py
..\.venv\Scripts\python.exe register.py --register --cli ..\smartthings.exe
```

**macOS · 터미널**

```zsh
../.venv/bin/python register.py
../.venv/bin/python register.py --register --cli ../.local/st/node_modules/.bin/smartthings
```

**확인**　마지막에 `ST_DEVICE_PROFILE_ID`와 `ST_ZEROWELL_NAMESPACE`가 나옵니다. 두 값을 `setup.env`의 같은 이름 옆에 각각 넣고 저장합니다. 오류가 나면 [재시도 안내](help.md)를 참고하세요. 다른 사람의 프로필 번호는 사용하지 마세요.

## 5. 삼성에서 내 서버로 연결할 주소 등록하기

1. [Cloudflare 대시보드](https://dash.cloudflare.com/)에서 **Workers & Pages**를 엽니다. 계정의 `workers.dev` 하위 도메인을 확인합니다. 처음이면 사용 가능한 이름을 등록합니다. 본인 계정에 이미 `nuckelavee`라는 Worker가 있다면 덮어쓰지 말고 중단하세요.
2. 예를 들어 내 하위 도메인이 `my-room.workers.dev`이면 서버 주소는 `https://nuckelavee.my-room.workers.dev`입니다. **아래 my-room은 모두 본인 이름으로 바꿉니다.** 별도로 도메인을 구매할 필요가 없습니다.
3. [SmartThings 개발자 콘솔](https://developer.smartthings.com/console/integrations)에서 같은 삼성 계정과 조직을 선택합니다. **Schema Apps**에서 새 앱을 만들고 **Webhook Endpoint**를 선택합니다. 이 앱은 SmartThings가 내 서버에 명령을 보낼 때 사용합니다.

| 삼성 화면의 항목 | 넣을 값 |
|---|---|
| Display Name | ZEROWELL Humidifier |
| Target URL | `https://nuckelavee.my-room.workers.dev/st/schema` |
| OAuth Client ID | `setup.env`의 OAUTH_CLIENT_ID 값 |
| OAuth Client Secret | `setup.env`의 OAUTH_CLIENT_SECRET 값 |
| Authorization URI | `https://nuckelavee.my-room.workers.dev/oauth/authorize` |
| Token URI | `https://nuckelavee.my-room.workers.dev/oauth/token` |
| Partner OAuth Scope | `app` |
| Alert Notification Email | 본인이 확인 가능한 이메일 |

4. **Register Schema App**을 누릅니다. 결과 화면을 닫기 전에 **삼성이 새로 발급한** Client ID와 Secret을 `setup.env`의 `ST_CLIENT_ID`, `ST_CLIENT_SECRET`에 넣고 저장합니다. Secret은 한 번만 보일 수 있습니다. 위 표의 OAUTH 값은 그대로 두세요.
5. 콘솔 **Products → 새 제품 → Cloud Connected**에서 제품 이름은 `ZEROWELL Humidifier`, 모델은 `ZWH-820WI_V3`로 입력합니다. **Schema App**에서 방금 등록한 앱을 선택합니다. 프로필 선택란이 있으면 4단계의 프로필을 선택하고 **Save as draft**로 저장합니다. 공개 출시할 필요는 없습니다.

**확인**　두 종류의 Client ID와 Secret이 각각 들어 있고 `setup.env`에 빈 항목이 없습니다. [삼성의 테스트 제품 등록 안내](https://developer.smartthings.com/docs/devices/cloud-connected/test-your-integration)

## 6. 서버 올리기

첫 줄은 입력값을 확인하고 임의의 6자리 PIN을 만듭니다. 두 번째 줄은 코드를 내 Cloudflare 계정에 올리고 비밀값을 [Worker Secrets](https://developers.cloudflare.com/workers/configuration/secrets/)로 등록합니다.

**Windows · PowerShell**

```powershell
..\.venv\Scripts\python.exe prepare.py --finish
npm.cmd run deploy -- --secrets-file .local/secrets.json
```

**macOS · 터미널**

```zsh
../.venv/bin/python prepare.py --finish
npm run deploy -- --secrets-file .local/secrets.json
```

출력된 주소가 5단계와 같은지 대조하세요. 주소 뒤에 `/healthz`를 붙여 브라우저에서 엽니다.

**확인**　`"status":"ok"`가 보이면 서버가 응답합니다. 아직 휴대폰을 연결하지 않아 `linked`는 false일 수 있습니다. 이 화면만으로 Tuya 연결 성공을 판단할 수는 없습니다.

## 7. 내 휴대폰에서 가습기 추가하기

1. SmartThings 하단 **메뉴 → 설정 → SmartThings 정보** 항목을 **10초간 길게** 누릅니다. 개발자 모드를 켜고 앱을 다시 엽니다. [삼성 공식 안내](https://developer.smartthings.com/docs/devices/enable-developer-mode)
2. 가습기를 둘 장소에서 **+ → 기기 추가 → 파트너 기기 → 내 테스트 기기(My Testing Devices) → ZEROWELL Humidifier**를 선택합니다.
3. 컴퓨터에서 아래 명령을 실행합니다. 열린 파일의 6자리 숫자를 **본인의 Worker 주소에서 열린 연결 승인 화면**에 입력하고 승인합니다. 삼성 계정 비밀번호는 이 화면에 입력하지 않습니다.

**Windows · PowerShell**

```powershell
notepad.exe .local\PIN.txt
```

**macOS · 터미널**

```zsh
open -e .local/PIN.txt
```

4. 가습기 카드 하나가 나타나면 습도가 Smart Life와 비슷한지 확인합니다. 본체에서 무드등을 바꿔 약 30초 후 카드에도 반영되는지 보고 원래 설정으로 되돌립니다.
5. `/healthz`를 다시 열어 `authorized`, `linked`, `polling`이 모두 true이고 `sync_error`가 false인지 봅니다. 1분 뒤 새로고침했을 때 `last_read` 숫자가 커지면 주기적으로 상태를 읽고 있습니다.

이제 컴퓨터를 꺼도 됩니다. **cloudflare/.local 폴더는 비밀값이 들어 있는 개인 설정 백업**이므로 안전하게 보관하세요. [문제 해결](help.md) · [사용 가능한 기능](features.md)
