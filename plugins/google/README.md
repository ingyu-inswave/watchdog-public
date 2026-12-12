# google 플러그인 — 각자의 OAuth 클라이언트 만들기

google 플러그인은 캘린더와 Chat, 메일 초안, 브리핑, 주간 현황을 맡는다. 구글 API 를 부르려면 OAuth
클라이언트가 있어야 한다. 클라이언트는 나눠 쓰지 않는다. 팀원마다 자기 Google Cloud 프로젝트에 하나씩 만들고, 자기 계정으로
동의를 받는다. 클라이언트 파일과 토큰은 발행본에도 배포 사본에도 들지 않고 각자의 `~/.watchdog/google/` 에만 있다.

순서는 다섯 단계다. 프로젝트와 API 사용 설정, 동의 화면, 클라이언트 만들기, 파일 놓기, 동의 받기.

## 1. 프로젝트와 API

1. <https://console.cloud.google.com> 에 회사 계정으로 들어가 새 프로젝트를 만든다. 이름은 마음대로 짓는다.
2. 「API 및 서비스」의 「라이브러리」에서 아래 API 를 하나씩 찾아 「사용」을 누른다.
   - Google Calendar API(캘린더, 비서의 일정 카드, 브리핑)
   - Google Chat API 와 People API(비서의 채팅 절과 방 화면 `/assist/chat`. 채팅을 안 쓰면 건너뛴다)
3. 채팅을 쓰면 Google Chat API 의 「구성」 탭에서 앱 이름, 아바타 URL, 설명을 채워 저장한다. 이것이 없으면 동의는 되지만
   API 호출이 거절된다.

## 2. 동의 화면(외부, 테스트 모드)

콘솔 메뉴의 「OAuth 동의 화면」(새 화면에서는 「Google 인증 플랫폼」)을 연다.

1. 사용자 유형은 「외부」를 고른다.
2. 앱 이름과 지원 메일, 개발자 연락처에는 자기 메일을 적는다.
3. 게시 상태는 「테스트」로 둔다. 앱을 게시(프로덕션)하지 않는다.
4. 「테스트 사용자」에 자기 계정 메일을 더한다. **테스트 사용자에 없는 계정은 동의 단계에서 막힌다.**

구글 안내에 따르면 테스트 모드 앱의 갱신 토큰은 7일 뒤 끊길 수 있다. 이 환경에서 아직 재지 않았다. 끊기면 화면의 일정이
비고, 아래 5단계의 `auth` 를 다시 돌리면 돌아온다.

## 3. 클라이언트 만들기

1. 「사용자 인증 정보」(또는 「클라이언트」)에서 「사용자 인증 정보 만들기」, 「OAuth 클라이언트 ID」를 고른다.
2. 애플리케이션 유형은 「데스크톱 앱」이다. 이름은 마음대로 짓는다.
3. 만든 뒤 나오는 창에서 「JSON 다운로드」를 누른다.

## 4. 파일 놓기

받은 JSON 을 `~/.watchdog/google/credentials.json` 으로 옮긴다. 이 파일은 비밀값이니 권한을 600 으로 둔다.

```bash
install -d -m 700 ~/.watchdog/google
mv <받은 JSON 파일> ~/.watchdog/google/credentials.json
chmod 600 ~/.watchdog/google/credentials.json
```

다른 자리에 두려면 환경변수 `WATCHDOG_GOOGLE_CREDENTIALS` 에 그 경로를 적는다. 상태 디렉터리 전체를 옮기려면
`WATCHDOG_GOOGLE_DIR` 를 쓴다.

## 5. 라이브러리와 동의 받기

구글 라이브러리는 전용 venv 에 깐다. 클론 디렉터리에서 돌린다.

```bash
plugins/google/bin/setup-venv
```

venv 는 `~/.watchdog/google/venv` 에 생긴다. 여러 번 돌려도 같다. 그다음 쓰는 API 마다 한 번씩 동의를 받는다. 브라우저가 열리고,
2단계에서 테스트 사용자로 넣은 계정으로 허용하면 토큰이 `~/.watchdog/google/` 에 저장된다.

```bash
~/.watchdog/google/venv/bin/python plugins/google/gapi/gcal.py auth     # 캘린더
~/.watchdog/google/venv/bin/python plugins/google/gapi/gchat.py auth    # 채팅(쓸 때만)
```

「확인되지 않은 앱」 경고가 뜨면 「고급」에서 계속을 누른다. 자기가 만든 테스트 모드 앱이라 뜨는 경고다. 브라우저가 없는
머신(SSH 로 붙은 자리)에서는 `auth` 가 다른 머신 브라우저에서 여는 방법을 안내한다. `gchat.py auth` 는 끝에 Chat API 를 한 번
불러 보고, 받은 권한이 모자라면 무엇이 빠졌는지 찍는다.

## 켜기

`~/.watchdog/site.toml` 의 `[plugins] enabled` 에 `"google"` 을 더하고 `bin/install` 을 다시 돌린다. install 이 관제소를 다시
띄우고 google 플러그인의 유닛(캘린더 동기화, 주간 현황)을 깐다. 켜고 끄는 일반 규칙은 [`docs/plugins.md`](../../docs/plugins.md)
에 있다.

메일 읽기와 보내기(`gmail.py`)는 OAuth 가 아니라 Gmail 앱 비밀번호로 IMAP 과 SMTP 를 쓴다. 메일 기능을 쓰려면 구글 계정의
앱 비밀번호를 만들고 한 번 설정한다.

```bash
python3 plugins/google/gapi/gmail.py setup --email <자기 메일> --password <앱 비밀번호>
```

`gmail.py send` 와 `reply` 는 사이트 설정 `[plugins.google] mail_signature` 의 서명을 본문 끝(HTML 본문이면 `</body>` 앞)에
붙인다. `mail_signature_html`(Gmail 웹 서명의 HTML 블록)이 있으면 평문 메일에도 본문을 줄 그대로 감싼 HTML 대체본을 만들어
그 블록을 붙인다. 비우면 붙이지 않고, 본문 끝에 이미 같은 서명이 있으면 건너뛰며, 한 번만 빼려면 `--no-signature` 를 준다. 설정 파일이
깨져 서명을 못 읽으면 보내지 않고 멈춘다. 예시는 `site.example.toml` 의 `[plugins.google]` 절이다.
