# watchdog — 홈 인프라 감시 + 폰 한 탭 복구

Python 표준 라이브러리만 쓴다. **Python ≥ 3.11**(`fromisoformat` 의 `Z`·오프셋 파싱 — google 플러그인의 `calendar_page` 가 실릴 때 막는다. 미만이면 콘솔은 뜨고 google 플러그인만 꺼진다, #162).

원본 저장소에서 작업하면 형제 `../watchdog-personal/CLAUDE.md` 를 먼저 읽는다.

## 구성요소

파일별 책임 표는 `docs/components.md` 로 옮겼다(2026-09-07, 200줄 룰, R23) — 머리의
`## 모듈 색인` 표(전 모듈 1행씩) + 그 아래 파일별 상세 절(노하우) 전부 그쪽에 있다.

## 용어

역할·세션·일 단위의 사람이 읽는 이름은 [`GLOSSARY.md`](GLOSSARY.md)가 정한다(이슈 #939) — 화면 문구·알림·지시문·문서에 새 이름을 쓰기 전에 연다.

## 상세 SOT (`docs/`)

본체는 **무엇이 어디 있는지**만 든다. 도메인 노하우는 아래로 분리했다(2026-08-15,
글로벌 "CLAUDE.md 200줄 초과 분리" 룰의 grandfather trigger). 본문은 옮기기만 했고
문장은 고치지 않았다 — 새 노하우는 본체가 아니라 해당 SOT 에 적어라.
이 폴더의 `.html`·`.md` 는 관제소 문서 화면(`/docs` 의 「관제소 문서」 카드)에 그대로 실린다 —
`.`·`_` 로 시작하는 이름만 빠진다(`console-screens.md` 「`/docs` 관제소 문서 묶음」).

| 문서 | 내용 |
|---|---|
| [`docs/components.md`](docs/components.md) | `## 구성요소` 표에서 분리한 파일별 노하우(2026-09-06, `ui.py` 행이 3천자를 넘겨 200줄을 다시 넘겼다) |
| [`docs/monitoring.md`](docs/monitoring.md) | 점검 세트 v1(ntfy·wg_tunnel·edgesquare_dev·disk) · 상태 전이 알림(소음 억제) |
| [`docs/console-screens.md`](docs/console-screens.md) | 웹 콘솔 화면별 노하우 — 이슈 트래커·결과 리포트·홈 타일·인박스·회차 카드·`/assist`·`/assist/chat`·fragment 비동기+SWR 캐시·배포 사본. **`/work`·AI 세션(`/ai`)·판정(`/verdict`)은 접혔다**(`/work`→`/merge`, 나머지는 `/issues` 로 302 — `/ai/s/<id>` 상세는 산다) · 세션 목록 `/sessions`(이슈 #1024). 판정은 이슈 #354(2026-09-05)로 세웠다가 **회차 204건에 판정 클릭 1건**으로 2026-09-08 되접었다 — 회차 카드는 이슈 상세에 산다 |
| [`docs/sessions.md`](docs/sessions.md) | `claude --bg` 세션 CLI 계약 — 발사 출력 id8·`stop` rc 함정·`agents --json` 캐시·정리 화이트리스트·env 2종 |
| [`docs/coordinator.md`](docs/coordinator.md) | 이슈 조정자(이슈 #841) — 관제소에 하나뿐인 이슈 조정자가 계획 원장으로 조각 이슈를 쪼개 띄우고 조각 사건을 받는다. 모든 이슈에 「산 세션은 하나」 가드(`sessguard`)와 인계 잠금 |
| [`docs/ntfy-channel.md`](docs/ntfy-channel.md) | ntfy 명령 채널 wire 포맷·hard 2-메시지 confirm · 토픽 관리(캐시 익명 열람 함정) · 대체 경로는 **없다** |
| [`docs/install-app.md`](docs/install-app.md) | 설치형 앱(이슈 #716, https 전환은 #732) — manifest 두 필드(standalone·navigate-new, 창 정책은 #776)·Chrome 정책·아이콘 재생성. 관제소가 mkcert leaf 한 장으로 https 라 origin 이 바뀌어 데스크톱은 재설치 + xdg `http`·`https` 핸들러(옛 http 링크는 고쳐 앱으로), 폰은 WebAPK 재설치 + 지원되는 링크 승인(이슈 #729 실측)으로 링크가 앱 창 하나에 모인다. 알려진 결과(옛 http 링크·localStorage 초기화 등)도 이 문서에 있다 |
| [`docs/icons.md`](docs/icons.md) | 아이콘 폰트 self-host subset — 없는 이름은 글자로 노출, 재생성·2겹 그물(이슈 #34) |
| [`docs/ux-profile.md`](docs/ux-profile.md) | 관제소 UX 프로필 — `ui-ux-expert` 에이전트가 읽는 제품 사실(사용자·기기, 사용 기록 읽는 법, 목표 그림, 아이콘, 크기·토큰, 손맛 상수, 사용자 반응). 발사 절차는 `~/.claude/notes/ux-agent.md`(이슈 #1215) |
| [`docs/deploy.md`](docs/deploy.md) | 배포(사무실타워 상주) — `bin/deploy-console`·ntfy 컨테이너·부팅 순서·systemd 유닛 · 팀 서버(「서버 모듈」)·사외 길 |
| [`plugins/meetings/MEETINGS.md`](plugins/meetings/MEETINGS.md) | 회의록·화자 식별 트랙(meetings 플러그인) |
| [`docs/mangru.md`](docs/mangru.md) | mangru 엔진(AI 세션 백엔드, 화면 없음 — 화면은 개인 플러그인 `../watchdog-personal/mangru/`) |

## 감시 점검·알림

점검 세트와 상태 전이 규칙 → [`docs/monitoring.md`](docs/monitoring.md) SOT.

## 복구·명령 경로(공리 2 준수)

실행은 `dispatch.py` 공유 코어(resolve·run_op·run_claude)를 **두 front-door**가
호출한다. 둘 다 **사용자 행동에만** 실행한다 — 공리 2(외부 영향 행동 컨펌) 충족.

**예외는 `batch.py` 하나다**(이슈 #68 5항, 2026-08-18; 스케줄 분리 이슈 #146).
주기 업무 트리거라 사람 손 없이 세션을 띄운다. 그 대가로 ① 무엇을 띄울지는
**코드**(`batch.CATALOG`)가 정하고 — 임의 프롬프트를 화면에서 등록하는 길은
일부러 안 열었다 ② 화면에서 언제든 끄고 ③ 발사마다 `batch_run` 이력이 남는다.
이 셋 중 하나라도 빠지면 "콘솔이 자동으로 뭘 했는지 아무도 모르는" 상태가 된다.

- **token + 허용 목록**(공통): token은 gitignore 파일(`~/.watchdog/token`)에서 읽고
  **URL에 두지 않는다**. 빈 토큰이면 fail-closed(403)·`hmac.compare_digest`(utf-8
  bytes) 상수시간 비교. 동작은 `ops`(핵심 relay 셋과 플러그인이 등록한 것 — home 의 복구 다섯, Claude 계정 전환)의 이름→명령으로만 — 임의 명령 불가, argv는
  `subprocess.run(shell=False)`. 파라미터 검증(슬롯 정수만)으로 셸 인젝션 차단.

### 웹 콘솔(`console.py`, wg0:8097, https)

- **https 다**(이슈 #732) — `tlsserve.py` 가 연결마다 TLS/평문을 가르고 평문은 308 로 돌려보낸다. 인증서 발급·배치·게이트는 [`docs/deploy.md`](docs/deploy.md) 「인증서」, 앱·링크는 [`docs/install-app.md`](docs/install-app.md).
- 화면별 노하우(이슈 트래커·결과 리포트·홈 타일·`/work`·`/assist`·fragment 캐시·
  배포 사본) → [`docs/console-screens.md`](docs/console-screens.md) SOT.
- 세션(`claude --bg`) CLI 계약 → [`docs/sessions.md`](docs/sessions.md) SOT.
- **이슈 출처는 `/issues` 에서 보인다**(이슈 #619) — `src_kind` 10종을
  `tracker.create`/`add_log` 목구멍 하나에서 잡아 상세 머리 카드와 로그 줄에
  낸다. CLI 를 새로 만들면 `config.cli_src_headers()` 를 POST 마다 실어라 —
  안 실으면 서버가 사람이 폼에서 친 것으로 기록한다(그물
  `tests/test_cli_src_headers.py`) → [`docs/console-screens.md`](docs/console-screens.md)
  `/issues` 절 SOT.
- **찾기는 검색 창 하나**(이슈 #619 → #1409) — 어느 화면 위에서나 뜨는 창(`/`·Shift 두 번·머리 단추·Ctrl+K 동작)이고
  `/search` 는 같은 부품의 페이지 꼴이다. 이름은 이름 색인(콘솔 메모리), 관제소 갈래와 대화 1층은 본문 색인
  (`~/.watchdog/search`, 이슈 #1382), 대화 2층은 mangru FTS(접두 `~`). 짓는 쪽은 둘이다 — 대화 캐시는
  `talk-index.timer`, 본문·이름 색인은 색인기(콘솔 스레드 + 같은 타이머의 `indexer.py once` 백업 — 이름 색인은 스레드만).
  **검색 경로는 절대 짓거나 갱신하지 않는다**(그물 `tests/test_talk.py`) →
  [`docs/console-screens.md`](docs/console-screens.md) `/search` 절 ·
  [`docs/components.md`](docs/components.md) 「본문 색인」·`talk.py` 절 SOT.
- **세션에 글을 넣는 경로는 둘** — `codesend`(/code 코드 코멘트 바구니, Stop 훅 우편함)와
  `sessionchat`(이슈 화면 세션 대화, 세션 수신 소켓 — 이슈 #807). 둘 다 사용자 행동(보내기)에만.
  콘솔이 띄우는 bg 세션은 wrapper 가 `crossSessionInbound: accept` 를 붙이고, 그 밖의 세션(사람이 띄운 세션과 그
  이어달리기)은 전역 설정 `~/.claude/settings.json` 의 같은 값이 받게 한다(2026-11-27) — 둘 다 없으면 소켓 글이
  승인 창에 붙들려 사람이 없는 세션은 서 있다(2026-09-30 실측). 결정 답·같은 이슈 깨우기 글이 그렇게 붙들리면
  `batch` 가 「전달했다」 대신 「승인 창에 걸렸다」로 적고 알린다(이슈 #2132).

- soft(멱등: 서비스 재시작 등): ntfy 알림 `http` **POST** 액션, URL엔 `name`만·토큰은
  `X-Watchdog-Token` 헤더 → 즉시 실행. ntfy 앱이 http 액션엔 토스트를 안 띄움(탭해도
  화면 무반응 정상) — 결과는 다음 주기 "✅ 복구" 알림으로 확인.
- hard(공유기 재부팅·orphan JVM 정리·슬롯 종료 slot-down): ntfy `view` 액션 → `/confirm?name=`(토큰 없는
  URL) → 브라우저 확인 폼(서버 주입 토큰)에서 `confirm=1` 제출 → 실행. `/op` 직접 호출은
  `confirm=1` 없으면 400.
- 화면: `/infra` 현황 대시보드(`snapshot.json`, 30초 자동 갱신 — 2026-08-11 이전엔
  `/`). `/claude-run` 은 이슈 #354로 내비 등재가 빠지고 `/inbox` 로 302 한다.
  `/sessions` 는 세션 목록(이슈 #1024)이다(`/sessions/stop`·`/cleanup` POST 는
  남는다 — 끄기 단추는 이슈 없는 백그라운드 세션에만 선다) — 상세 [`docs/console-screens.md`](docs/console-screens.md). 감사: `~/.watchdog/ops.log`.

### ntfy 명령 채널(`subexec.py`, claude-cmd 토픽 구독)

폰이 `claude-cmd` 토픽에 publish → 서버 구독자가 토큰 검증·파싱·실행. wire 포맷·
hard 2-메시지 confirm·claude-run·토픽 관리·대체 경로(없다)
→ [`docs/ntfy-channel.md`](docs/ntfy-channel.md) SOT.

## 일일 브리핑

평일 «개시»·«마감»(시각은 배치 화면 `/batch`가 정본). google 플러그인 몫이라(판 G, 이슈 #1022)
집계와 렌더, 발행은 `plugins/google/briefing.py` 가 하고, 배치 등록은 `plugins/google/gjobs.py` 의
`day-open`/`day-close`, 콘솔 라우트는 `/briefing/<날짜>/<슬롯>` 이다. 세션이
따를 note 작성 지침은 `briefing.py guide --slot <슬롯> --day <날짜>` 가 정본이다. 노하우 →
[`docs/components.md`](docs/components.md) `plugins/google/briefing.py` 절 SOT.

## 팀 서버(서버 모듈)

팀 이슈의 원본은 팀 서버(`server/`, `bin/watchdog-server`)가 든다 — 이슈 API·변경 일지·리포트와 첨부·포털·연결 토큰(이슈 #2294).
콘솔 모듈과 플러그인을 import 하지 않는다(`tests/test_server_boundary.py`). 콘솔에서는 `teamapi.py` 와
`watchdog team check` 로 닿는다. 팀 모드(실행기·팀 머지 큐·계정 풀)는 걷었고 되살리지 않는다(그물 `tests/test_no_team_mode.py`).
설치·사이트 키·유닛·nginx·백업과 되돌리기는 [`docs/deploy.md`](docs/deploy.md) 「서버 모듈」, 계약은
`specs/2026-12-03-team-shape-pan-b-server-module.md` 2.3·2.4.

## 테스트

pytest 단위 테스트. 순수 함수(점검·전이·파서·payload 빌드·복구 게이팅)만 검사하고,
네트워크 I/O(http·ssh·iptime)는 검사하지 않는다(라이브 검증은 배포 단계).

```bash
python3 -m pytest tests/test_<바꾼 모듈>.py -q   # 관제소 디렉터리에서 — 바꾼 곳의 시험만
python3 bin/claude-test --only precheck          # 머지 큐에 올리기 전 짧은 점검(보통 1분)
```

**전체 시험은 머지 게이트(`bin/claude-test`)가 돈다.** 게이트는 짧은 점검을 먼저 돌고 지면 전체 시험 없이 빨강으로 끝난다
(드는 시험은 그 파일의 `PRECHECK` 한 자리, 이슈 #20121). 게이트 밖 전체 시험은 루트 conftest 가 기계 전체 동시 2벌·워커 6으로
묶고 자리가 없으면 rc=4 로 거절한다(`fullslots.py`, [`docs/components.md`](docs/components.md)).

루트 conftest 의 바깥(개인) 플러그인 경로 기본값은 빈 값이다. 핵심
테스트는 플러그인을 켰든 껐든 같은 결과여야 한다 — 머지 행은 가짜 두 행(`tests/helpers.py` `FAKE_MERGE_REPOS`),
플러그인 자리는 `tmp_path` 의 가짜 플러그인이나 대역(`fake_sessions`·`fake_infra`·`fake_ops`)으로 잰다.
프로젝트 플러그인 밖 파일은 그 플러그인을 import·경로로 가리키지 않는다(`tests/test_layer_boundary.py`).

## 아이콘 폰트

화면 아이콘은 self-host MSR subset ligature 다 — **폰트에 없는 이름은 글자 그대로
노출된다**(이슈 #34). 재생성·그물 → [`docs/icons.md`](docs/icons.md) SOT.

## 배포

코드 반영은 **`bin/deploy-console`** 하나로. 유닛은 소유자의 `systemd/*.in` 템플릿에서 `bin/units` 가 렌더하고 설치는
사람이 한다(이슈 #1053). 상주 위치·ntfy 컨테이너·부팅 순서·systemd 유닛 → [`docs/deploy.md`](docs/deploy.md) SOT.

**설정 우선순위는 환경변수, 사이트 설정 `~/.watchdog/site.toml`, 중립 기본값 순이다**(이슈 #1050). 사용자 값의 정본은
claude-home 의 `tools/watchdog-personal/site.toml` 이고 배포가 깐다. 키와 기본값은 `site.example.toml`,
절차는 [`docs/deploy.md`](docs/deploy.md) 「사이트 설정」. 플러그인 값은 자기 절 `[plugins.<이름>]` 에 두고
`sitecfg.section("<이름>")` 으로 읽는다(이슈 #1051).

**발사문과 문서에 관제소 위치 글자를 적지 않는다**(이슈 #1052). 발사문·대화 글은 f-string 이든 정적 글이든 자리표시자
`{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 로 쓰고 실행기가 실행 직전 `prompt_pieces.fill_machine` 으로 채운다. 사람 글을 끼우는
자리는 `protect` 로 감싼다(이슈 #1153). 화면·CLI 출력으로만 나가는 안내는 `config.CLI_BIN` 을 잇고, 문서는 「관제소 디렉터리」·「배포 자리」라는 이름과 `<관제소>/bin/…` 꼴로 쓴다([`docs/deploy.md`](docs/deploy.md)).
