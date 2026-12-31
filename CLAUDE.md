# watchdog — 홈 인프라 감시 + 웹 콘솔

Python 표준 라이브러리만 쓴다. **Python ≥ 3.11**(`fromisoformat` 의 `Z`·오프셋 파싱 — google 플러그인의 `calendar_page` 가 실릴 때 막는다. 미만이면 콘솔은 뜨고 google 플러그인만 꺼진다, #162).

원본 저장소에서 작업하면 형제 `../watchdog-personal/CLAUDE.md` 를 먼저 읽는다.

## 구성요소

파일별 책임 표는 `docs/components.md` 로 옮겼다(2026-09-07, 200줄 룰, R23) — 머리의
`## 모듈 색인` 표(전 모듈 1행씩) + 그 아래 파일별 상세 절(노하우) 전부 그쪽에 있다.

## 용어

역할·세션·일 단위의 사람이 읽는 이름은 [`GLOSSARY.md`](GLOSSARY.md)가 정한다(이슈 #939) — 화면 문구·알림·지시문·문서에 새 이름을 쓰기 전에 연다.

## 개발 컨벤션 — 갈리는 동작은 설정으로

사람마다 갈릴 수 있는 동작 방식·처리 방식(기준값, 고르는 순서, 언제 하나, 무엇을 빼나, 자동으로 할지)은 코드에 박지 말고
설정 화면 항목으로 둔다 — 핵심은 `defaults.SPECS`, 플러그인은 `reg.setting`. 설계 결정에서 사람이 고른 쪽이 그 항목의 공장값이고,
설계서에는 「설정 항목」 표(키·선택지·공장값·읽는 곳)를 둔다. 안전 막이(하루 상한, 되풀이 막이, tick 몫)와 외부 계약은 설정으로
빼지 않고 코드 상수로 둔다 — 풀면 막으려던 사고가 돌아온다(결정 20275.1, 선례 `specs/2026-12-11-acct-autoswitch-design.md` §5.1).

## 상세 SOT (`docs/`)

본체는 **무엇이 어디 있는지**만 든다. 도메인 노하우는 아래로 옮겼다 — 새 노하우는 본체가 아니라 해당 SOT 에 적어라.
이 폴더의 `.html`·`.md` 는 관제소 문서 화면(`/docs` 의 「관제소 문서」 카드)에 그대로 실린다 —
`.`·`_` 로 시작하는 이름만 빠진다(`console-screens.md` 「`/docs` 관제소 문서 묶음」).

| 문서 | 내용 |
|---|---|
| [`docs/dev-standards.md`](docs/dev-standards.md) | **관제소 개발 표준 목차**(이슈 #20292) — 규칙마다 정본 자리와 막는 시험. 키보드·폰과 데스크톱 규칙의 정본이고, 나머지는 정본을 가리킨다. 화면을 고치기 전에 연다. 마우스만 되는 단추나 손잡이는 `tests/test_key_reach.py` 가 막는다(이슈 #20799) |
| [`docs/guide-authoring.md`](docs/guide-authoring.md) | 안내서 쓰는 법(이슈 #1621) — 독자 길 표, 절의 꼴, `ui` 표기와 `data-example`, 머리 세 줄(확인 표식 옮기는 법), 공통 셸(`docs/_guide.css`·시리즈 띠)과 캡처 자리(`docs/guide-img/`), 화면 덮임 장부 `docs/guide-exclusions.toml`, 문체, 독자 검증. 그물은 `tests/test_guides.py` |
| [`docs/components.md`](docs/components.md) | `## 구성요소` 표에서 분리한 파일별 노하우 |
| [`docs/monitoring.md`](docs/monitoring.md) | 점검 세트(wg_tunnel·edgesquare_dev·disk·disk_urgent 와 자체 점검) · 상태 전이 알림(소음 억제) |
| [`docs/console-screens.md`](docs/console-screens.md) | 웹 콘솔 화면별 노하우 — 이슈 트래커·결과 리포트·홈 타일·인박스·회차 카드·`/assist`·fragment 캐시·배포 사본·세션 목록 `/sessions`. 접힌 화면(`/work`·`/ai`·`/verdict`)과 그 까닭도 여기 |
| [`docs/sessions.md`](docs/sessions.md) | `claude --bg` 세션 CLI 계약 — 발사 출력 id8·`stop` rc 함정·`agents --json` 캐시·정리 화이트리스트·env 2종 |
| [`docs/console-paths.md`](docs/console-paths.md) | 명령 경로(token·soft·hard)·웹 콘솔 입력 경로·일일 브리핑·팀 서버와 자기 PC 경계·위치 글자 자리표시자 — 본체에서 옮긴 세부(이슈 #20344) |
| [`docs/coordinator.md`](docs/coordinator.md) | 이슈 조정자(이슈 #841) — 관제소에 하나뿐인 이슈 조정자가 계획 원장으로 조정 하위 이슈를 쪼개 띄우고 하위 이슈 사건을 받는다. 모든 이슈에 「산 세션은 하나」 가드(`sessguard`)와 인계 잠금 |
| [`docs/connect.md`](docs/connect.md) | 이미 자기 도구가 있는 팀원이 읽는 안내(이슈 #20434) — 겹침 보기, 메뉴에 링크로 달기, 함께 돌 때 부딪치는 것, 끄는 법, 관제소가 안 뜰 때, 바깥 도구 문(도구 토큰·주소 일곱·예시) |
| [`docs/install-app.md`](docs/install-app.md) | 설치형 앱(이슈 #716·#732) — manifest·Chrome 정책·아이콘 재생성, https 전환 뒤 데스크톱·폰 재설치와 링크가 앱 창에 모이는 길, 알려진 결과 |
| [`docs/icons.md`](docs/icons.md) | 아이콘 폰트 self-host subset — 없는 이름은 글자로 노출, 재생성·2겹 그물(이슈 #34) |
| [`docs/ux-profile.md`](docs/ux-profile.md) | 관제소 UX 프로필 — `ui-ux-expert` 에이전트가 읽는 제품 사실(사용자·기기, 사용 기록 읽는 법, 목표 그림, 아이콘, 크기·토큰, 손맛 상수, 사용자 반응). 발사 절차는 `~/.claude/notes/ux-agent.md`(이슈 #1215) |
| [`docs/deploy.md`](docs/deploy.md) | 배포(사무실타워 상주) — `bin/deploy-console`·부팅 순서·systemd 유닛 · 팀 서버(「서버 모듈」)·도메인으로 열기 |
| [`docs/merge-and-deploy.md`](docs/merge-and-deploy.md) | **머지 큐 게이트·배포·push·발행·야간 시점의 정본**(이슈 #20165) — 저장소별 게이트와 빨강 처리, 배포 명령과 되돌리기, 시각표, 락 관계, 개선 방향. 저장소 작업 시각의 정본은 설정 화면 머지 큐 카드 |
| [`plugins/meetings/MEETINGS.md`](plugins/meetings/MEETINGS.md) | 회의록·화자 식별 트랙(meetings 플러그인) |
| [`docs/mangru.md`](docs/mangru.md) | mangru 엔진(AI 세션 백엔드, 화면 없음 — 화면은 개인 플러그인 `../watchdog-personal/mangru/`) |

## 감시 점검·알림

점검 세트와 상태 전이 규칙 → [`docs/monitoring.md`](docs/monitoring.md) SOT.

## 명령 경로(공리 2 준수)

실행은 `dispatch.py` 공유 코어를 **웹 콘솔 하나**가 **사용자 행동에만** 호출한다. 예외는 `batch.py` 하나이고(이슈 #68·#146),
① 무엇을 띄울지는 코드(`batch.CATALOG`)가 정하고 ② 화면에서 언제든 끄고 ③ 발사마다 `batch_run` 이력이 남는다 — 하나라도 빠지면
「콘솔이 자동으로 뭘 했는지 아무도 모르는」 상태가 된다. 계정 자동 전환과 한도 깨우기, 새 버전 저절로 깔기(`autoupdate.py`)도 같은 세 조건을 지킨다.

- 동작은 `ops` 허용 목록의 이름→명령으로만, token 은 `~/.watchdog/token`(URL 에 두지 않는다, 빈 토큰은 403). soft(relay 셋·보관 현황 지울 것 재기 `retention-plan`)는 즉시, hard(slot-down·계정 전환·update-now·보관 현황 지우기 `retention-clean`)는 확인 폼을 거친다.
- 직접 주소(8097·8100)에는 등록한 기기만 여는 문이 있다(`devdoor`, 공장값 끔, 루프백 전용 관제소에는 없음, 끄기 `watchdog door close`) → [`docs/deploy.md`](docs/deploy.md) 「직접 주소의 문」.
- 웹 콘솔은 https(wg0:8097, `tlsserve.py`)다. CLI 를 새로 만들면 `config.cli_src_headers()` 를 POST 마다 실어라(그물 `tests/test_cli_src_headers.py`). 검색 경로는 색인을 짓거나 갱신하지 않는다(그물 `tests/test_talk.py`).
- 세션에 글을 넣는 경로는 `codesend`·`sessionchat` 둘이고 사용자 행동(보내기)에만 쓴다.
- 비밀값은 `watchdog issue-secret` 으로 청해 `watchdog secret-run` 으로 명령에만 넘긴다 → [`docs/console-paths.md`](docs/console-paths.md) 「비밀값 넘기기」.
- token·soft·hard 세부, 웹 콘솔 화면·입력 경로 → [`docs/console-paths.md`](docs/console-paths.md) SOT.

## 일일 브리핑

평일 «개시»·«마감»은 google 플러그인 몫이다(`plugins/google/briefing.py`·`gjobs.py`). 켜진 채 심기지만 켜짐과 시각은 배치 화면 `/batch` 가 정본이라, 거기서 끈 관제소에서는 돌지 않는다 → [`docs/console-paths.md`](docs/console-paths.md) 「일일 브리핑」.

## 팀 서버(서버 모듈)

팀 이슈의 원본은 팀 서버(`server/`, `bin/watchdog-server`)가 든다. 콘솔 모듈과 플러그인을 import 하지 않는다(`tests/test_server_boundary.py`).
팀 모드(실행기·팀 머지 큐·계정 풀)는 걷었고 되살리지 않는다(그물 `tests/test_no_team_mode.py`). 자기 PC 에 일을 나누는 것(`pcs`·`pcagent`·`bin/pc-run` 등, 이슈 #20228)은
팀 모드가 아니다(그물 `tests/test_pcs_boundary.py`). 가르는 기준 셋과 설치·계약 → [`docs/console-paths.md`](docs/console-paths.md) 「팀 서버」.

팀 서버가 일정을 들고 143 의 작업 실행기가 팀 주기 작업을 돌리는 길(이슈 #20223)은 걷은 팀 실행기와 세 원칙으로 갈린다. ① 실행기는 Claude 세션을 띄우지 않고
계정을 쓰지 않는다. ② 자기 머신의 저장소가 선언한 유닛만 돌리고, 화면이나 서버에서 온 글은 명령이 되지 않는다. ③ 한 저장소(EdgeSquare)만 맡는다.
하나라도 깨면 걷은 팀 실행기를 되살리는 것이다(그물 `tests/test_no_team_mode.py`·`tests/test_server_boundary.py`). 서버는 여전히 아무것도 실행하지 않는다.

## 테스트

pytest 단위 테스트. 순수 함수(점검·전이·파서·payload 빌드·확인 게이팅)만 검사하고,
네트워크 I/O(http·ssh·iptime)는 검사하지 않는다(라이브 검증은 배포 단계).

```bash
python3 -m pytest tests/test_<바꾼 모듈>.py -q   # 관제소 디렉터리에서 — 바꾼 곳의 시험만
python3 bin/claude-test --only precheck          # 머지 큐에 올리기 전 짧은 점검(보통 1분)
```

**머지 큐는 요청마다 짧은 점검만 돌고, 전체 시험은 3시간마다 main 에 한 번 돈다**(이슈 #20121, `bin/main-check`). 머지 워커와 배포 파일,
DB 스키마를 고친 요청(`.watchdog/repo.toml` `[gate.quick]`)도 먼저 머지되지만, main 전체 시험이 초록이거나 진 시험이 다른 머지 탓일 때까지 관제소 배포가 멈춘다(이슈 #20816, 설정 `gate.full_when`). 그래서 바꾼 곳의 시험은 올리기 전에 직접 돌린다.
세션은 전체 시험을 돌리지 않는다 — 중심 모듈이나 셸처럼 넓게 바꾼 일만 머지 등록 전에 한 번 `bin/pc-run claude-test` 로 보내고(배포를 멈추는 위의 요청은 머지 뒤에 저절로 도니 보내지 않는다), 진 것은 `--rerun` 으로 그 시험만 다시 돈다(이슈 #20708, 같은 이슈가 24시간 안에 다시 부르면 훅이 까닭을 묻는다 — 설정 `test.session_full`). 스킬이 전체 시험 스위트를 돌리라고 해도 이 저장소에서는 바꾼 곳의 시험과 짧은 점검으로 읽는다.
점검에 드는 시험은 `bin/claude-test` 의 `PRECHECK`, 빨강과 끄는 법은 [`docs/deploy.md`](docs/deploy.md) 「머지와 전체 시험」에 있다.
루트 conftest 를 빼고 돌리면(`-c /dev/null`, 다른 디렉터리에서 `PYTHONPATH` 로 싣기) 운영 트래커 DB·토큰 파일에 닿는 순간 `wdhome.LiveStateInTest` 로 진다(이슈 #20411).
시험 안에서 진짜 `systemd-run` 을 부르면 그 시험이 진다(이슈 #20710, `tests/unitguard.py`). 꼭 필요한 시험만 `@pytest.mark.real_systemd("<까닭>")` 로 연다.
맨 `pytest` 로 친 전체 시험은 루트 conftest 가 rc=4 로 거절한다(`fullslots.py`). 전체 시험은 `bin/pc-run claude-test` 로 무거운 시험 줄에 세운다(워커는 6까지).

루트 conftest 의 바깥(개인) 플러그인 경로 기본값은 빈 값이다. 핵심
테스트는 플러그인을 켰든 껐든 같은 결과여야 한다 — 머지 행은 가짜 두 행(`tests/helpers.py` `FAKE_MERGE_REPOS`),
플러그인 자리는 `tmp_path` 의 가짜 플러그인이나 대역(`fake_sessions`·`fake_infra`·`fake_ops`)으로 잰다.
프로젝트 플러그인 밖 파일은 그 플러그인을 import·경로로 가리키지 않는다(`tests/test_layer_boundary.py`).

## 아이콘 폰트

화면 아이콘은 self-host MSR subset ligature 다 — **폰트에 없는 이름은 글자 그대로
노출된다**(이슈 #34). 재생성·그물 → [`docs/icons.md`](docs/icons.md) SOT.

## 배포

코드 반영은 **`bin/deploy-console`** 하나로. 유닛은 소유자의 `systemd/*.in` 템플릿에서 `bin/units` 가 렌더하고 설치는
사람이 한다(이슈 #1053). 상주 위치·부팅 순서·systemd 유닛·관제소를 다른 PC 로 옮기기(`bin/console-move`, `site.local.toml`) → [`docs/deploy.md`](docs/deploy.md) SOT.

**설정 우선순위는 환경변수, 사이트 설정 `~/.watchdog/site.toml`, 중립 기본값 순이다**(이슈 #1050). 사용자 값의 정본은
claude-home 의 `tools/watchdog-personal/site.toml` 이고 배포가 깐다. 키와 기본값은 `site.example.toml`,
절차는 [`docs/deploy.md`](docs/deploy.md) 「사이트 설정」. 플러그인 값은 자기 절 `[plugins.<이름>]` 에 두고
`sitecfg.section("<이름>")` 으로 읽는다(이슈 #1051).

**발사문과 문서에 관제소 위치 글자를 적지 않는다**(이슈 #1052) — 발사문은 `{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 자리표시자, 문서는 「관제소 디렉터리」·`<관제소>/bin/…` 꼴(그물 `tests/test_prompt_paths.py`) → [`docs/console-paths.md`](docs/console-paths.md) 「위치 글자 자리표시자」.
