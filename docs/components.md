# 구성요소 노하우

> 이 파일(`components.md`)은 관제소(`tools/watchdog`)의 파일마다 무슨 책임을 지는지, 고칠 때 무엇을 조심해야 하는지를 모은
> 문서다. 모듈이나 화면을 고치기 전에 Claude 세션이 읽는다. `tools/watchdog/CLAUDE.md` 의
> `## 구성요소` 표에서 2026-09-06 에 분리한 SOT 다. 글로벌 "CLAUDE.md 200줄 초과 분리" 룰 때문이었고,
> `ui.py` 행 한 줄이 3천자를 넘겨 200줄을 다시 넘긴 것이 계기였다. 처음 옮길 때는 본문을 옮기기만 하고
> 문장은 고치지 않았다. 2026-10-12 에 이슈 #1027 로 절 구조와 문장을 다시 썼다. 새 노하우는 그 파일의
> 행이 가리키는 SOT 가 있으면 그쪽에, 없으면 이 문서의 해당 절에 이어서 적는다. 화면 계약은
> [`console-screens.md`](console-screens.md), 이슈 조정자는 [`coordinator.md`](coordinator.md), 감시와
> 알림 경로는 [`monitoring.md`](monitoring.md) 와 [`ntfy-channel.md`](ntfy-channel.md) 에 있다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| 관제소 파일 하나가 무슨 일을 하는지, 상세가 어디 있는지 찾는다 | 「모듈 색인」 |
| 새 화면을 메뉴에 올리거나 화면 공통 CSS, 드래그, 줌, 키보드 층을 고친다 | 「`ui.py`」 |
| 응답 압축이나 셸 CSS/JS 자산 서빙을 고친다 | 「전송량을 줄이는 응답 gzip 과 셸 자산」 |
| 콘솔 요청의 「누구」, 쓰기 토큰 검사, 사람 행과 사람 설정, 경로 접두를 고치거나 그 경계 그물에 걸린다 | 「`auth.py`·`people.py`」 |
| 팀 서버(이슈 API, 변경 일지, 포털, 연결 토큰)나 콘솔에서 서버로 닿는 길(`teamapi.py`, `watchdog team check`)을 고친다 | 모듈 색인의 `server/`·`teamapi.py` 행, [`deploy.md`](deploy.md) 「서버 모듈」 |
| 알림을 보내는 코드를 새로 쓰거나 고친다 | 「`notify.py`」 |
| 알림함 화면을 고친다 | 「`notifications.py`」 |
| code-server 열기 링크나 워크트리 이름 해석을 고친다 | 「`codeopen.py`」 |
| 커밋, 범위 뷰나 커밋 제목의 이슈 링크를 고친다 | 「`gitlog.py`」 |
| 코드 스냅샷 캐시의 수명이나 검색 인자를 고친다 | 「`codecache.py`」 |
| 코드 탐색 화면의 하이라이트나 편집 링크를 고친다 | 「`codeview.py`」 |
| 머지 게이트 로그 보관을 고친다 | 「`gatelog.py`」 |
| 머지 진행(게이트 단계·경과·예상)이 어떻게 기록되고 읽히는지 본다 | 「`gate_stages.py`·`merge_progress.py`」 |
| `/merge` 의 행·줄이 무슨 낱말·꼬리를 왜 고르는지, 어떻게 그려지는지 본다 | 「`merge_rows.py`·`merge_rows_view.py`」 |
| DB 조회 화면의 연결 목록이 왜 그렇게 나오는지 본다 | 「`plugins/edgesquare/dbconn.py`」 |
| DB 질의 실행 코드를 고친다 | 「`plugins/edgesquare/dbq.py`」 |
| 팀 서버 DB 질의기의 요청, 응답 형식이나 SSH 터널을 바꾼다 | 「`plugins/edgesquare/jdbcq.py`·`plugins/edgesquare/jdbc/DbQuery.java`」 |
| `POST /db/q` 의 응답 형태를 고친다 | 「`plugins/edgesquare/db_page.py`」 |
| `bin/db` CLI 를 고치거나 `bin/db-deps` 로 드라이버를 설치, 검증한다 | 「`bin/db`·`bin/db-deps`」 |
| 세션이 '끝났다'를 판정하는 상태 어휘와 tmux 창구 파싱을 찾는다 | 「`claude_run.py`」 |
| tmux 조회가 console 이 아니라 dispatch 에 있는 이유를 안다 | 「`dispatch.py`」 |
| 이슈 계보, 세션 이벤트, 발사 원장 `bg_launch`, owner 축의 저장 계약을 확인한다 | 「`tracker.py`」 |
| 발사 전 검사, 산 세션 거절, 발사 뒤 진행 전이, 판 밖 즉시 발사를 손본다 | 「`issues.py`」 |
| 설정 키를 새로 열거나 발사 폼 기본값이 채워지는 길을 본다 | 「`defaults.py`」 |
| `/settings` 저장 규칙을 바꾸거나 CLI 로 설정 일부만 저장한다 | 「`settings_page.py`」 |
| 데스크톱 앱 창의 셸 문서와 칸(탭)을 낼지 가르는 서버 판정이나 셸 스크립트를 고친다 | 「한 창 여러 칸」 |
| `g` 이동 단축키의 저장과 검증을 손본다 | 「`hotkeys.py`」 |
| 프로젝트와 이슈를 잇는 규칙, 브리프 길이 검사를 본다 | 「`projects.py`」 |
| `/plan` 막대 표시와 기간, 마감 드래그를 고친다 | 「`plan.py`」 |
| 구글 캘린더 미러의 동기 규칙을 바꾸거나 일정이 사라진 원인을 찾는다 | 「`plugins/google/calsync.py`」 |
| 일정 달력 보기의 블록 드래그, 날짜 미지정 트레이, 칸 줄 상한을 고친다 | 「`plugins/google/calendar_page.py`」 |
| 이슈 첨부를 내주는 방식을 바꾼다 | 「`issue_file.py`」 |
| 이슈 화면에서 세션에 글을 보내는 순서, 답 조각, 지금 줄·붙박이를 고친다 | 「`sessionchat.py`」 |
| 프로젝트 첨부의 저장 위치와 삭제를 본다 | 「`project_file.py`」 |
| 닫기 뒤 세션 정리 예약과 `--keep-session` 의 동작을 확인한다 | 「`bin/issue-close`」 |
| 후속을 이어붙일지 새 이슈로 낼지, 대기 표식을 무엇으로 걸지 정한다 | 「`bin/issue-followup`」 |
| 통합검색의 갈래, 접두 문법, 점수, 대화 갈래를 바꾼다 | 「`search.py`」 |
| 본문 색인이 무엇을 언제 짓는지, 질의가 어떻게 매기는지, 흘려보내기 기여자를 본다 | 「본문 색인(`indexer.py`·`textindex.py`·`searchstream.py`)」 |
| 지난 대화 발화 캐시가 무엇을 버리고 남기는지 본다 | 「`talk.py`」 |
| 심볼 색인의 실패 처리, 조회 순위, 상속 추적을 본다 | 「`symbols.py`」 |
| 배치 잡과 스케줄, tick 편승(재개, 결정, 정리, CI 수리)이 왜 떴는지 또는 안 떴는지 따진다 | 「`batch.py`」 |
| 야간 풀테스트와 매뉴얼 낡음 트랙이 지금 어디서 도는지 찾는다 | 「143 으로 옮긴 두 트랙」(`batch.py` 안) |
| 회신 초안 체류 알림과 Studio 라이선스 감시의 판정 규칙과 `ok` 값을 본다 | 「사람 기억에 걸린 트리거 — `plugins/google/mail_drafts.py`·`plugins/edgesquare/studio_license.py`」 |
| 일일 브리핑(개시, 마감)의 수집, note.json, 렌더, 발행을 고치거나 리포트가 이상할 때 | 「`plugins/google/briefing.py`」 |
| 머지 요청 등록, /merge 화면 버튼, 수동 push 동작을 알아야 할 때 | 「`merge_queue.py`」 |
| 머지 실패, 큐 정지, 워크트리 미삭제, 머지 뒤 배포나 자동 push 를 조사할 때 | 「`merge_worker.py`」 |
| 관제소 상태 야간 백업의 범위, 목적지, 검증, 퇴화 경보를 알거나 복원할 때 | 「`state_backup.py`·`bin/backup-state`」 |
| 워크트리 백업을 찾거나 워크트리 삭제가 가드에 막힌 이유를 알 때 | 「`worktree_archive.py`」 |
| 지운 워크트리에 남은 프로세스를 보거나 거둘 때 | 「`worktree_procs.py`·`bin/worktree-procs`」 |
| 자주 여는 화면이 왜 지어 둔 본문으로 나가는지·옛 상태가 서지 않는 까닭을 보거나 미리 짓기를 끌 때 | 「미리 짓기」 |
| 이슈 화면의 커밋 링크나 커밋 수집 경로를 고칠 때 | 「`commits.py`」 |
| 큐를 타지 않은 커밋을 이슈에 등록할 때 | 「`bin/issue-commit`」 |
| 부모 없는 이슈를 새로 열거나 등록 즉시 세션을 띄울 때(--now) | 「`bin/issue-new`」 |
| 이슈 필드를 CLI 로 읽고 고칠 때 | 「`bin/issue`」 |
| 사람 화면 전용 POST 동작을 CLI 로 보낼 때 | 「`bin/console`」 |
| 무인 세션의 권한 모드(perms 슬롯)를 고치거나 권한 요청에 막혔을 때 | 「`bin/subexec-claude-run`」 |
| 브라우저가 있어야 재는 손 게이트를 돌리거나 고칠 때 | 「`tests/live/*.mjs`」 |
| Claude 계정 사용량을 읽거나 이 머신의 로그인 계정을 전환할 때 | 「`watchdog-personal/claude_accounts/` 의 `claude_usage.py`·`claude_usage_page.py`·`bin/claude-account`」 |

### 이 문서에 나오는 작업 이름

본문 괄호에 붙은 짧은 이름은 그 코드를 들인 작업 단위다. 출처 문서는 관제소 `plans/` 와 `specs/` 에 있다.

| 이름 | 뜻 | 출처 |
|---|---|---|
| 판 B, 판 C, 판 D, 판 F, 판 G | 관제소 분리 2단계(이슈 #947)를 여덟으로 나눈 실행 단위 중 하나다. 판 하나가 이슈 하나, 워크트리 하나, 머지 한 건이다. 판 B 는 테스트 격리와 mangru(이슈 #961), 판 C 는 home 개인 플러그인과 핵심 tick 러너(이슈 #1001), 판 D 는 edgesquare 2차(이슈 #998), 판 F 는 gmail 쪽 구글 도구 이사(이슈 #1021), 판 G 는 구글 화면 이사(이슈 #1022)다. | `plans/2026-10-07-console-split-phase2.md` 의 판 표 |
| 이슈 #240 C, #240 D, C3 | 이슈 #240 「관제소 개선요건」 계획의 갈래다. C 는 설정 레지스트리 `defaults.py` 와 `/settings` 확장, D 는 달력 트레이 하단 접이와 마감 해제다. 글자 뒤 숫자(C3 등)는 그 갈래의 태스크 번호다. | `plans/2026-09-02-console-improvements-240.md` |
| E3-n | 같은 계획 E 갈래(UI/UX 감사)의 3단계, 곧 감사 표 항목 하나를 구현한 태스크다. E3-1 부터 E3-9 는 계획에 미리 정한 아홉, E3-10 부터 E3-23 은 화면 스윕에서 나온 열넷, E3-24 는 잔여 한 건이다. | `docs/ux-audit-2026-09.md` 머리말 |
| D 의 높이 축 | #240 D 가 `plugins/google/live/calendar-width.mjs`(판 G 전엔 `tests/live/`)에 더한 검사다. 폰 390px 월 뷰의 높이를 잰다. 지금은 문서 높이 기준선 대신 어느 월 칸도 기본 높이를 넘지 않는다는 불변식으로 잰다. | `plugins/google/live/calendar-width.mjs` 머리 주석 |
| 스펙 A, 스펙 C, 스펙 D | 2026-08-17 설계 문서의 갈래다. A 는 목록 대표 행 교체, C 는 세션 이벤트 피드, D 는 폰 알림(opt-in, 두 신호)이다. | `specs/2026-08-17-chain-visibility-session-feed-design.md` |

## 모듈 색인

관제소의 파일을 층과 기능 묶음별로 한 줄씩 적은 표다. 어느 파일이 무슨 일을 하는지 찾을 때 여기서 시작하고,
「상세」 칸이 가리키는 절이나 문서로 넘어간다.

이 표는 원래 `CLAUDE.md` 의 `## 구성요소` 표였다. 2026-09-07 에 200줄 룰(R23)로 여기로 옮겼고, 그때는
행 내용을 그대로 두고 링크만 이 파일 위치 기준으로 고쳤다. 2026-10-12 판에서 한 표를 기능 묶음별로 나눴고,
같은 날 판 H(이슈 #1023)가 그 묶음을 핵심, 팀 선택 플러그인, 개인 플러그인의 세 층 아래로 다시 묶었다.
파일을 새로 만들면 그 파일이 사는 층의 맞는 묶음에 한 행을 더한다. 「상세」 칸의 「`X` 절」은 이 문서 안의
같은 이름 절이다.

### 핵심

`tools/watchdog/` 최상위 파일과 핵심 디렉터리(`bin/`, `prompts/`, `web/`, `tests/`, `systemd/` 등)다. 모든
플러그인을 꺼도 이 층만으로 콘솔이 뜬다.

#### 바탕: 설정, 서버, 라우트, 화면 껍데기

| 파일 | 책임 | 상세 |
|---|---|---|
| `config.py` | 점검 대상, 임계, env 상수(OPS_SVC_BASE, 임계치, 유닛 목록)를 둔다. 개인 상수와 플러그인 상수(home 15, Claude 계정 4, ntfy 발행 주소)는 판 C 가 각 플러그인으로 냈다(`test_config_has_no_home_constants`).<br>사이트마다 다른 상수(바인드와 포트, 관제소 주소, 인증서 자리, code-server, 바깥 플러그인 경로, 켤 플러그인, 알림 발송처, 기본 머지 저장소)는 env, `site.toml`, 중립 기본값 순으로 값을 받는다(이슈 #1050). `sitecfg` 는 `import` 가 아니라 같은 디렉터리에서 경로로 싣는다. diff-report 가 이 파일을 sys.path 없이 싣기 때문이다. 머지 저장소 행은 등록 표(`repo`·`executor_repo`)와 저장소 선언에서 짓는다(`config.repos()` — 각 저장소 base 에 머지된 `.watchdog/repo.toml` 사본을 `repos.spec_of` 로, 머신마다 다른 값은 site `[repos.<키>]` 덮기로). 등록 표 읽기가 쓰는 쪽과 겹쳐 찢어지면 잠금을 지키는 읽기로 한 번 더 읽고, 그래도 못 읽은 빈 조립은 캐시하지 않는다. 실행 경로(`merge_repo(key, fresh=True)`)는 조립이 비었어도 등록 표에 키를 다시 물어 탐침한다(이슈 #1155). 플러그인 `merge_repos.py` 는 P2(#1155 Task 11)가 퇴역시켰다(`test_layer_boundary.py::test_plugins_ship_no_merge_repos`). 기본 머지 저장소는 site `merge.default_repo` → 켜진 등록 행의 첫 키다. 행의 `github` 키(`"<org>/<repo>"`)에서 `gitlog.GH_TO_KEY` 를 짓는다.<br>판 B(이슈 #1051)가 더한 것: 이 관제소를 쓰는 사람 `ME_NAME`·`ME_EMAIL`(`[me]`, 브리핑 작성자 필터와 회의록 메일 참조), 드로어 바로가기 `SITE_LINKS`(`[[links]]`), 핵심 자체 점검의 상태·결과 자리 `SELFCHECK_STATE_PATH`·`SELFCHECK_SNAPSHOT_PATH`. 목록 키(`legacy_urls`, `code.repos`, `notify.sinks`)는 문자열 하나도 받고, 그 밖의 형은 `SiteError` 로 기동을 거부한다.<br>판 C(이슈 #1052)가 더한 위치 상수 넷: `WD_DIR`(이 파일의 디렉터리 — 저장소든 배포 사본이든 코드가 도는 자리), `CLI_BIN`(`[paths] cli_bin` 을 펴지 않은 글자 그대로, 비면 `WD_DIR/bin`), `CLI_ROOT`(`CLI_BIN` 의 부모 — 프롬프트와 안내문의 플러그인 스크립트 경로), `DEPLOY_DIR`(`[paths] deploy_dir` 글자 그대로, 비면 배포 사본 없음).<br>경로 접두 `BASE_PATH`, 쿠키 `Secure` 여부 `COOKIE_SECURE`(적지 않으면 거짓), GitHub 로그인 설정 `GITHUB_LOGIN`(서버 모듈이 읽는다). 접두가 꼴 밖이거나 사이트에 옛 모드 키가 `personal` 밖의 값(곧 `team`)이면 `validate_console` 이 콘솔 `main()` 첫머리에서 기동을 거절한다(`team_mode_problem`, 이슈 #2294 — 팀 모드는 걷었고 팀 쪽은 `watchdog-server` 다). 시험용 가짜 로그인 스위치 `WATCHDOG_GITHUB_FAKE` 의 허용 조건도 여기(`github_fake_problem`)다.<br>사외 길 응답 바꾸기(이슈 #2294 판 F): 요청 지역 접두와 함께 바깥 origin 을 심고(`set_request_base(접두, origin)` — `None` 이면 둘 다 지운다) `request_outside_base()` 가 `origin + 접두` 를 준다. `outside_rewrite`(본문)·`outside_rewrite_url`(`Location`)이 사외 요청의 글 형식 응답에서 관제소 절대 주소를 사외 주소로, 사내 전용 origin(`internal_only_origins` — code-server, 미리보기 포트, 콘솔이 `register_internal_origin` 으로 건 터미널 주소)을 `/offsite/<호스트:포트>` 로 바꾼다. 주소 뒤 글자 경계로 `:8097` 이 `:80971` 을 삼키지 않는다. 거꿀 `outside_unrewrite`·`outside_unrewrite_body` 는 사외 POST 가 보낸 글의 사외 주소를 사내 주소로 되돌린다(콘솔 `_relay_unrewrite_body` 가 라우트 앞에서 부른다). | [`deploy.md`](deploy.md) 「사이트 설정」·「서버 모듈」, [`console-screens.md`](console-screens.md) 「사외 길 응답의 사내 주소」 |
| `sitecfg.py` | **사이트 설정 읽기**(이슈 #1050)다. `~/.watchdog/site.toml`(env `WATCHDOG_SITE` 가 있으면 그 경로)을 `tomllib` 로 한 번 읽어 캐시하고 `get("console.bind")` 꼴로 값을 준다. 파일이 없으면 빈 설정이고, 깨진 TOML 은 `SiteError` 로 기동을 거부한다(조용한 폴백 금지). `is_loopback` 은 TLS 바인드 규칙이 쓴다. `section("<이름>")` 은 플러그인 절 `[plugins.<이름>]` 의 사본을 준다(없거나 표가 아니면 빈 dict, 이슈 #1051). 표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다. 테스트는 루트 conftest 가 없는 파일로 고정하고 테스트마다 `reset_for_tests()` 를 부른다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `site.example.toml` | 사이트 설정의 절과 키, 중립 기본값의 정본 예시(이슈 #1050)다. 개인 값이 없다(`test_site_example_parses_and_has_no_personal_value`). 사용자 관제소의 값은 claude-home 의 `tools/watchdog-personal/site.toml` 이고 `bin/deploy-console` 이 깐다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `auth.py` | **요청의 「누구」와 쓰기 토큰 검사**다. 콘솔이 요청마다 `bind_request` 로 주체(`Principal`)를 심고 `clear` 로 지운다. 주체는 늘 개인 사람(관리자)이고 쓰기는 공유 토큰(`header_ok`·`form_ok`)이 막는다. 출처 주소로는 권한을 주지 않는다. 팀 모드의 쿠키 세션·실행기·세션·서비스 토큰 갈래는 이슈 #2294 에서 걷었고, 쿠키 세션과 GitHub 로그인은 서버 모듈 `server/webauth.py` 로 옮겼다. | `auth.py`·`people.py` 절 |
| `people.py` | **사람 행과 사람 설정**이다. 표 `user` 의 행을 읽고 쓰는 함수(`add`·`by_login`·`bind_github`·`set_role`·`set_disabled`·`list_people`, 마지막 관리자 보호 `LastAdminError`)와 개인 사람 설정(`pref_get`·`pref_set`·`pref_clear`, 받는 키 `PERSON_KEYS`)을 가진다. 사람 행 함수는 서버 모듈(`server/people_srv.py`·`server/webauth.py`)도 부른다. 권한 표·실행기 토큰·사람별 설정 표(`user_setting`) 쓰기는 이슈 #2294 에서 걷었다. `auth` 를 import 하지 않는다. | `auth.py`·`people.py` 절 |
| `defaults.py` | 설정 레지스트리다. **설정 가능한 기본값의 SOT 는 `SPECS` 하나**다(이슈 #240 C). `Spec=(key, group, label, help, kind, options, default, validate)` 이고 kind 는 select, int, bool, text 중 하나다.<br>발사 옵션 상수(`SESSION_*`, `CTX_CHOICES`, `CTX_DEFAULT`, `parse_ctx(raw, default=)`)가 여기 살고, `issues` 의 같은 이름은 재수출이다. 달력 칸 둘(`cal.overlay_personal`, `cal.work_id`)은 판 G 부터 google 플러그인이 설정 자리(`reg.setting`)로 낸다(`cal.view` 는 판 3 에서 걷혔다).<br>판 밖 발사 넷(이슈 #768)도 여기 산다. `launch.spawn_model`, `spawn_effort`, `spawn_ctx_max`, `spawn_cap` 이고 기본은 opus, medium, 40, 2 다. 상한 선택지는 `SPAWN_CAP_CHOICES = (1, 2, 3, 4)` 다. 승인 대기열 동시 상한(이슈 #914, `launch.queue_cap`, 기본 3, 0 은 끔)과 이슈 정리자 셋(`steward.mode`, `steward.daily_cap`, `steward.focus`, 기본은 제안, 30건, 빈칸)도 여기 있다. | `defaults.py` 절 |
| `settings_page.py` | `/settings` 화면이다. `defaults.SPECS` 를 그룹 순서로 순회해 렌더하고 저장만 한다(이슈 #189 3항 → #240 C3). 플러그인이 낸 칸은 핵심 칸 뒤에 붙는다. | `settings_page.py` 절 |
| `state.py` | 상태 파일 입출력과 상태 전이 판정(순수 함수). 판 C 부터 핵심이다. 감시기, 핵심 tick, 배치, 플러그인(`latest_slot`)이 같은 `load`, `save` 를 쓴다. | 아래 「공유 데이터 형태」 |
| `tlsserve.py` | **TLS 서버 부품**(이슈 #732)이다. 관제소(8097)와 미리보기(8100)가 같이 쓴다. 연결마다 첫 바이트로 TLS 와 평문을 가르는데, 이 판정을 요청 스레드에서 하므로 accept 를 막지 않는다. 평문은 같은 포트에서 308 로 https 에 돌려보낸다. 목적지는 바인드 주소이고 Host 를 되울리지 않는다. 인증서가 없으면 기동을 거부한다(`load_context_or_exit`). 단 루프백 바인드이고 인증서 파일이 없으면 `context_for_bind` 가 None 을 돌려 평문으로 뜬다(이슈 #1050). 루프백이어도 인증서가 있는데 못 실으면 거부한다.<br>사외 길 요청의 `client_address` 는 `RelayAddr(스트림, 접두, origin)` 이고(`origin` 은 기본 빈 값), 콘솔은 `relay_prefix`·`relay_origin` 으로만 묻는다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `console.py` | 웹 front-door(wg0:8097)다. 대시보드, 제어, claude-run, 세션을 맡는 상주 프로세스다. **응답 gzip**(이슈 #356)은 `_send_bytes` 한 자리에서 하고 SSE 는 명시적으로 뺀다. 사외 길 요청이면 같은 자리(압축 전)와 `send_header` 의 `Location`, `_plugin_stream` 의 쪽마다 관제소 절대 주소를 사외 주소로 바꾸고, 사내 전용 링크는 `/offsite/<호스트:포트>/…` 안내 화면(`offsite_page`)으로 보낸다(이슈 #2294 판 F). 이 머신의 다른 포트(세션이 띄운 서버)는 `/offsite/<스킴>/<호스트:포트>/…` 로 보내고 `offsite_route` 가 등록된 것은 `/show/` 로 302, 아니면 「열기」(POST 로 `showreg.register`)를 세운다(이슈 #20059 판 3). | 「전송량을 줄이는 응답 gzip 과 셸 자산」 절, [`console-screens.md`](console-screens.md) 「사외 길 응답의 사내 주소」 |
| `routes.py` | **콘솔 라우트 표**(이슈 #737)다. 경로 → 핸들러에 메타 네 칸(`auth`, `body`, `max_bytes`, `resp`)을 붙인다. `console.GET_ROUTES`, `POST_ROUTES` 를 먼저 보고 못 찾으면 옛 if/elif 사슬이 받는다. 우선순위는 정확 > 접두 > 술어이고, 겹치는 접두와 두 술어 동시 적중은 거절한다. 행동 보존 그물은 `tests/test_route_characterization.py` 골든(허용 목록 `ALLOW`)이다. | 없음 |
| `ui.py` | 화면 공통 껍데기(디자인 토큰, 부품)다. 하단 탭 `NAV` 와 2단 탭 `SUBNAV` 의 SOT 이고, `page(chrome=)` 와 `PANEL_JS`(spec §3, 요청 쿼리 `chrome=0`)도 여기 있다. **셸 CSS/JS 는 인라인이 아니라 내용주소 자산**이다(이슈 #356, `shell.<sha12>.css`). | `ui.py` 절, 「전송량을 줄이는 응답 gzip 과 셸 자산」 절 |
| `desk.py` | **한 창 여러 칸의 서버 몫**(이슈 #20088)이다. 요청 머리(쿠키 `wd_desk`, `Sec-CH-UA-Mobile`, `Sec-Fetch-Dest`)로 셸 문서를 낼지(`wants_shell`), 첫 진입 부트를 실을지(`boot_wanted`), 설정 한 줄을 세울지(`settings_row`) 가르고 셸 문서를 그린다(`render_shell`). 화면 열쇠(`screen_key`)가 셸을 내는 주소의 허용 목록이다. 쿠키는 읽기만 한다. | 「한 창 여러 칸」 절, [`console-screens.md`](console-screens.md) 「데스크톱 한 창 여러 칸」 |
| `changes.py` | **화면 신선도 감시기**(이슈 #20004)다. 콘솔 데몬 스레드 `fresh-watcher` 가 트래커 DB 의 커밋을 변경 번호 `seq` 와 낱말(`issues`·`decisions`·`perms`)로 바꾸고, `GET /fresh` 긴 대기가 그 번호를 낸다. 감시기는 읽기만 하고 아무것도 쓰지 않는다. `ui.page` 가 import 한다(그래서 프로젝트 모듈을 import 하지 않는다). | 「화면 신선도 감시기」 절 |
| `prebuild.py` | **미리 짓기 저장소와 판정**(이슈 #20060 판 3)이다. 자주 여는 화면 다섯 갈래(`/`·지금 조각 다섯·맨 `/issues`·`/merge`·이슈 상세)의 지어 둔 본문을 콘솔 메모리에 들고(24건·16MB), DB 번호가 같을 때만 낸다. 짓기 프로세스 하나를 띄우고 거두며, 감시기의 「DB 바뀜」에 1초 묶어 다시 짓는다. 프로젝트 모듈을 import 하지 않는다 — 콘솔 값은 `console.prebuild_manager` 가 손잡이로 넣는다. | 「미리 짓기」 절 |
| `prebuild_worker.py` | **짓기 프로세스**(이슈 #20060 판 3)다. 콘솔이 `python3 prebuild_worker.py` 로 띄우고 표준입출력 틀(4바이트 길이 + JSON)로 「이 열쇠를 이 ctx 로 지어라」를 받아 `console.render_target` 본문을 돌려준다. 포트를 열지 않고, DB 는 `query_only`, 캐시 저장·갱신 걸기는 막는다. | 「미리 짓기」 절 |
| `menucount.py` | **메뉴 숫자의 셈과 들고 있기**(이슈 #20115)다. 콘솔 데몬 스레드 `menu-count` 가 5초마다 이슈·결정·머지 큐 칸의 「내가 볼 건수」를 세어 메모리에 들고 `GET /menu-counts` 가 낸다. 셈은 들어간 화면 머리의 수와 같은 함수다. 화면 요청은 세지 않는다. | 「메뉴 숫자」 절 |
| `boxstat.py` | **이 기계의 값 수집기**(이슈 #20109)다. 콘솔 데몬 스레드 `box-stat` 이 5초마다 CPU·메모리·온도·디스크·네트워크를 재어 최근 8분을 메모리에 들고, 읽는 쪽은 `SAMPLER.view()` 하나다. 프로세스 순위는 판이 물은 뒤 15초 동안만 훑는다. 관제소 모듈은 `retention` 하나만 import 한다(디스크 비율을 현황 화면과 같게 센다). | 「상태 표시줄」 절 |
| `statusbar.py` | **상태 표시줄의 칸과 판**(이슈 #20109)이다. `GET /statusbar` 의 답(줄의 칸마다 HTML 조각, 물은 판 하나)을 짓고 4초 동안 든다(`BOARD`). 문턱은 `LIMITS` 표 하나다. DB 는 읽기 전용으로 열고 이슈 셈이나 세션 목록 갱신을 걸지 않는다. `console` 을 import 하지 않는다. | 「상태 표시줄」 절, [`console-screens.md`](console-screens.md) 「데스크톱 상태 표시줄」 |
| `mdrender.py` | **마크다운 미니 렌더러**(이슈 #961 판 B)다. `md_html(text)` 는 먼저 이스케이프하고 표, 목록, 코드만 그린다. mangru 의 `ai_sessions` 에 있던 것을 핵심으로 올렸다. 이슈 본문, 요약, 회의록, 세션 턴을 그리는 모듈이 이 한 벌을 쓴다(`grep -l mdrender` 가 답한다). 선택 인자 `anchors`(이슈 #1619)는 관제소 문서 화면만 켠다 — 머리글 id 와 같은 문서 안 `[글](#닻)` 링크를 단다. 선택 인자 `fence`(이슈 #2245 판 2)는 이슈 대화 면만 켠다 — 코드 울타리마다 여는 줄 첫 낱말과 escape 하지 않은 원문을 받아 HTML 을 돌려주고, None 이면 옛 `<pre><code>` 꼴이다. 둘 다 안 주면 출력이 글자 하나까지 그대로다(`tests/test_docsections.py`). | 없음 |
| `docsections.py` | **관제소 문서 절 가르기와 절 주소**(이슈 #1619, #1611 설계 4.2·6.1)다. md 는 `##`·`###`(펜스 안 `#` 제외, 판정은 `mdrender.HEADING_RE` 와 같다), 안내서 html 은 `<h2>` 에서 자르고, 주소는 GitHub 꼴(`slug`, `Slugger`)이다. `/docs` 허브(절 수·절 링크·거르기)와 md 문서 화면(머리 id·목차)이 쓰고, 판 2 의 본문 색인기가 같은 함수를 부른다 — 두 곳에 다시 짓지 마라. `doc_info` 는 파일 서명으로 결과를 쥔다. `indexer` 의 `html_plain`·`_file_sig` 는 부를 때 import 한다(색인기가 이 모듈을 import 하면 순환이다). | `/docs` 관제소 문서 묶음 절(console-screens.md) |
| `hotkeys.py` | **`g` 코드 화면 이동 글자의 공장값, 검증, 저장, 읽기**를 맡는다(이슈 #349). | `hotkeys.py` 절 |
| `mymenu.py` | **개인 모드 「내 메뉴」 저장값 `menu.mine`(고른 화면 경로 배열 JSON)의 적재, 엄격한 저장, 기동 데우기**를 맡는다(이슈 #1647). 적재는 관대하고(모르는 경로는 남긴다) 저장은 하나라도 걸리면 한 행도 안 쓴다. 읽기는 `ui._MINE` 프로세스 캐시이고, 직전 저장값 하나를 메모리에 둔다. 첫 화면 `menu.home`(내 메뉴 안의 한 화면, 빈 값은 지금 화면)도 같은 저장에서 쓰고 `ui._HOME` 에 싣는다 — 관제소 주소를 바깥에서 열면 `console` 이 그 화면으로 302 하고, 앱 안 「지금」 링크는 그대로 지금이다(이슈 #20010). 바깥 판정은 `console.entry_nav` 다 — 주소창(`none`)만이 아니라 안드로이드 홈 화면 바로가기(`cross-site`)와 사외 길의 팀 포털 「열기」(같은 출처지만 `Referer` 가 접두 밖)도 바깥이다. 어느 길로 열었는지는 `ops.log` 의 `/` 줄 끝 ` nav=…` 에 남는다(이슈 #20025). 갈 곳 없는 알림을 누르면 서비스 워커가 `/?open=1` 을 열고 같은 첫 화면으로 간다. | 없음(머리말이 정본) |
| `menu_days.py` | **고치기 화면의 「30일 연 날」 셈**을 맡는다(이슈 #1647 설계 6.7). 정의는 순수 함수 `open_days` 하나다(GET·상태 200·`hdr_token=N`·`ua=headless` 없음·질의 뗀 경로가 화면 경로와 같음·어제까지 30일). `cache.cached_nowait` 뒤에서 돌아 화면은 셈을 기다리지 않는다. | 없음(머리말이 정본) |
| `mymenu_page.py` | **개인 모드 `/settings/menu` 「내 메뉴」 고치기 화면, 저장 라우트(평문 ok), 30일 셈 JSON**을 맡는다(이슈 #1647). 모든 화면 행을 서버가 한 번씩 그리고 `web/mymenu.js` 가 두 목록 사이로 옮긴다. | 없음(머리말이 정본) |
| `keys_page.py` | `/keys` 단축키 화면이다. 설명이 곧 설정이다(`?` 겹침 바닥 링크의 목적지 — 화면 꼴은 [`console-screens.md`](console-screens.md) 「`/keys` 단축키」 「화면 꼴」, 이슈 #2345). 전체 폼(`_form=keys`)과 부분 POST 를 가르는 표식은 settings_page 와 같은 규칙이고, 부적합이 하나라도 있으면 한 행도 안 쓰고 알림 카드를 낸다. | 없음 |
| `keyuse.py` | **관제소 키 사용 날 기록**이다(이슈 #2346). `g`+간 곳·`;`·`r`·`?`·결정 숫자 답을 사람·날·키마다 한 행(`tracker.key_use`)으로 적는다 — 지표가 원시 횟수가 아니라 쓴 날 수라서(ux 프로필 2절) 횟수는 처음부터 없다. 쓰는 길은 `keys.js` 의 `used()` → `POST /keys/used`(같은 날 같은 키는 브라우저가 한 번만 보낸다) 하나, 읽는 길은 `bin/key-days`(읽기 전용 연결) 하나다. | 없음(머리말이 정본) |
| `keytable.py` | **키 표 하나**(이슈 #2345 판단 18)다. 키 설명이 세 곳(`helpRows`·`keys_page.FIXED`·`_keyActs.keys`)에 따로 적혀 어긋나던 것을 한 표로 모았다. `/keys` 고정 키(`keys_page.FIXED = fixed_rows()`)가 서버에서 읽고, `ui` 가 `as_json()` 을 키 자산 앞에 `window._WDKEYS=…;` 로 실어 `?` 겹침·툴팁 끝 키가 같은 표를 읽는다. 자료만 든다(`ui` 를 import 하지 않는다). | `keytable.py` 절 |
| `web/kbdbase.js` | **늘 실리는 키 바탕**(이슈 #2345 판단 26·27·28)이다. 단축키를 꺼도 남아야 하는 키 — 글 칸·거르기 칸의 Esc 복귀, 거르기 칸(`[data-wd-filter]`) 안 ↓·Enter, `a.kjump` — 와 그것이 쓰는 행 모집단(`ROWSEL`·`rowEntry`·`rows` …)을 든다. 셸 번들(`SHELL_JS_PARTS`) 끝 조각 `ui.KBDBASE_JS` 라 키 자산보다 먼저 돌고, `keys.js` 는 모집단을 `window._kb0` 에서 받는다. | `web/kbdbase.js` 절 |
| `web/fresh.js` | **화면 신선도 스크립트**(이슈 #20004)다. 셸 번들(`SHELL_JS_PARTS`) **맨 끝** 조각 `ui.FRESH_JS` 라 `ui.page` 를 쓰는 모든 화면에 실린다. 뒤로가기·탭 복귀 다시 받기, 보이고 포커스가 있는 위층 창의 `GET /fresh` 긴 대기, 바쁜 화면의 「새 변경 있음」 줄, `data-stay` 폼·`data-sheet` 링크, 입력 표지(「답함 · 보내는 중」·「저장됨」)와 다른 탭 알약을 맡는다. 다섯째 일은 재는 줄이다(이슈 #20060) — 위층 창이 화면이 선 뒤 한 번, 되살아날 때마다 한 번 `GET /fresh?move=` 를 싣고 답은 안 읽는다. 화면 낱말은 주소로 정한다(`F.pure.movePage`). | 「화면 신선도 감시기」 절 · [`console-screens.md`](console-screens.md) 「신선도 규칙」 |
| `web/menucnt.js` | **메뉴 숫자 스크립트**(이슈 #20115)다. `/menu-counts` 를 묻고 하단 탭·레일·드로어·폰 시트의 세 칸에 숫자를 붙인다. 셸 번들이 아니라 드로어 바로 뒤에 서는 자산(`ui.MENUCNT_JS_URL`)이다. | 「메뉴 숫자」 절 |
| `web/sw.js` | **서비스 워커**(이슈 #2406 W1)다. 화면에 싣지 않고 콘솔이 고정 주소 `{접두}/sw.js` 로 낸다(`ui.SW_JS`, `text/javascript`·`no-cache`·토큰 없음 — 해시 자산 이름이면 배포마다 등록이 갈린다). 등록 범위는 `{접두}/` 이고 등록은 웹 푸시 플러그인 화면 스크립트가 한다. push 평문을 못 읽어도 알림은 늘 띄우고, `closeTags` 의 알림을 먼저 닫고, 맨 위 카드(`wd.status`)는 관제소 창이 앞에 있어도 소리 없이 바꿔 끼며(늦게 온 옛 카드는 새 건수를 안 덮는다), 탭·단추는 마지막으로 보던 창 위에 알림 화면을 덮고(`web/noteover.js`), 못 덮으면 그 창을 옮기거나 새 창을 연다(「알림을 눌렀을 때」 절). 관측은 `{접두}/webpush/event` 에 GET 한 줄이다(서비스 워커엔 콘솔 토큰이 없다). 못 닿으면 캐시 `wp-events` 에 두었다가 다음 알림·탭·앱 열기 때 보낸다. 아이콘은 등록 쿼리 `icon`(같은 출처 `/assets/` 경로만)에서 받는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `palette.py` | 검색 창의 0층 자료와 옛 팔레트 자료(이슈 #780 → #1409)다. `GET /palette/items` 가 세 가지를 토큰 없는 JSON 으로 낸다. 화면 목록(`hotkeys.screens()` 순서, 배정 글자), 열린 이슈(open, doing, hold 를 /issues 정렬로, 보관분 제외), 번호 문법(`jump` 키, `jump.palette_patterns()` 가 준 정규식 원문)이다. `GET /search/layer0`(`layer0`, `no-store`)은 거기에 그 사람의 최근 연 것 50·최근 찾은 말 5·고름 사본을 더한다 — 창이 페이지 로드 뒤 한가할 때 한 번 받아 첫 글자부터 네트워크 없이 그린다. Ctrl+K 팔레트 창은 #1409 에서 걷었고 `web/palette.js` 는 검색 창 「동작」의 재료(이 행·이 화면의 버튼 모으기와 누르기)만 든다. keys 에셋에 이어 붙어 단축키를 켰을 때만 실린다. | [`console-screens.md`](console-screens.md) 「입구는 창 하나다」 |
| `jump.py` | 번호 주소 해석기(이슈 #835)다. `PATTERNS` 표가 문법의 정본이고 팔레트 스크립트가 받는 정규식도 여기서 나온다. `resolve` 는 실제로 있는 대상만 `Target` 으로 낸다. 곧장 이동할지의 판정은 `_direct` 한 식이고, 화면들은 `lookup` 으로, 연결을 쥔 호출부는 `unique` 로 그 식에 닿는다. 부르는 자리는 `/go`, `/issues`, `/search` 와 `/search/hits`, `/palette/items` 다. | 없음 |
| `icon_scan.py` | MSR 아이콘 이름 추출 규칙 **한 벌**이다. 재생성 스크립트와 테스트 게이트가 공유한다. 폰트가 가진 ligature 도 읽는다. | [`icons.md`](icons.md) |
| `bin/regen-msr-subset` | `assets/msr.woff2` subset 을 다시 만든다(개발자 로컬, fontTools). `assets/msr-icons.txt` 와 `web/shell.css` 의 `?v=` 도 갱신한다. | [`icons.md`](icons.md) |
| `assets/make-icons` | `console-icon.svg` 에서 PNG 192, 512 를 다시 만든다(개발자 로컬, google-chrome + PIL). 산출 PNG 도 커밋한다. 런타임은 표준 라이브러리만 쓰기 때문이다. | 없음 |
| `bin/install-console-app` | 머신의 Chrome 에 관제소를 **설치형 앱**으로 등록한다(이슈 #716, https 전환은 #732). 정책 두 개(`WebAppInstallForceList`, `DefaultBrowserSettingEnabled`)를 `/etc/opt/chrome/policies/managed/` 에 깔고, xdg `http`, `https` 핸들러를 스킴별 이전 기본 앱 기록과 함께 건다. 머신마다 한 번 돌리고, `--remove` 가 두 스킴을 다 되돌린다. | [`install-app.md`](install-app.md) |

#### 플러그인 자리

핵심이 플러그인에게 열어 둔 자리다. 동그라미 번호(⑤, ⑦, ⑧, ⑨)는 플러그인 분리 설계의 자리 번호다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugin_registry.py` | **플러그인 등록부**(이슈 #929)다. 핵심 밖 기능을 디렉터리 하나로 붙이는 자리다. 찾는 곳은 `plugins/` 와 바깥 경로(`config.plugin_path`. env `WATCHDOG_PLUGIN_PATH` 키가 있으면 그 값, 없으면 site.toml `plugins.path`, 이슈 #1050)이고, 켤 목록은 `WATCHDOG_PLUGINS` → `config.PLUGINS_ENABLED` 순으로 읽는다. 둘 다 없으면 찾은 것을 전부 켠다(바깥 경로도 포함, 결정 947.14). 실패한 플러그인만 끄고(등록은 한꺼번에 넣는다), 켜진 디렉터리는 sys.path 끝에 얹힌다. 알림함 기록은 import 가 아니라 `console.main` 의 `report` 가 한다.<br>플러그인이 받는 창구 `Reg` 에는 `sink(이름, 함수)` 가 있어 알림 발송처를 등록한다(이름은 `[a-z][a-z0-9_]*`, 겹치면 거절). `load_sinks()` 는 켠 플러그인의 발송처만 싣고 라우트와 메뉴는 버린다. 콘솔 밖 프로세스가 `notify._dispatch` 를 통해 부른다. `prepare_paths()` 는 등록 없이 켠 플러그인 디렉터리만 `sys.path` 에 올린다.<br>`provider(자리, 객체)` 는 핵심이 묻기만 하는 자리에 답을 꽂는다(⑦, 이슈 #961). 자리 이름과 요구 메서드는 `PROVIDER_SLOTS` 가 정하고(`sessions`, `docs`, `infra`, `meeting_jump`, 그리고 이슈 #1051 의 `terminal` — `base()` 가 ttyd 주소), 넣은 것은 `PROVIDERS` 에 산다. 이미 누가 차지한 자리면 그 플러그인을 끈다.<br>`fragment(자리, 함수)` 의 자리는 `FRAGMENT_SLOTS` 가 연다. 이슈 #1051 이 둘을 더했다. `infra.hub` 는 `/infra` 화면 타일 바로 뒤 카드(home 의 워크스페이스 ttyd 타일)이고, `batch.footer` 는 배치 화면 맨 아래 줄(edgesquare 의 143 야간 봇 문단)이다. 이슈 #1214 가 `now.tokens`(지금 화면 토큰 칩, `place` 는 `"head"`·`"card"`, Claude 계정 플러그인이 채운다)와 `now.tiles`(지금 머리의 신호 띠)를 더했는데, 신호 띠 자리 `now.tiles` 와 오늘 화면 요약 카드 자리 `home.tile` 은 그 화면과 함께 걷었다(#2348 판 4). 콘솔이 플러그인에 넘기는 문맥(`CONSOLE_CTX`)도 같은 판에서 키 집합이 비었다 — 이음매만 남았다.<br>`link(id, 라벨, URL, hotkey=)` 는 드로어 「바로가기」 한 줄이다(이슈 #1051, 결정 1049.11). site.toml `[[links]]` 가 먼저 서고 플러그인 등록 순으로 뒤에 붙는다. 꼴과 글자 겹침은 메뉴와 같은 자리(`ui.add_ext_links`)에서 재고, 걸리면 그 플러그인을 끈다. 링크가 하나도 없으면 드로어는 「바로가기」 머리를 그리지 않는다.<br>`prefix(접두, 함수)` 는 경로 한 갈래를 통째로 받는 GET 접두 행이다(판 B Task 7). 함수 계약은 `get` 과 같고, 접두는 `/` 로 시작하고 `/` 로 끝나는 두 글자 이상이다. 끝 `/` 를 요구하는 까닭은 접두 행이 옛 사슬보다 먼저 맞아 사슬의 맨 경로(`/ai` 흡수 리다이렉트)까지 삼키기 때문이다. 페이지 함수의 body 가 바이트 조각 이터레이터면 콘솔(`_plugin_stream`)이 헤더 뒤 조각마다 write 와 flush 를 한다. 헤더가 나간 뒤의 예외는 500 으로 돌리지 않으며, 끝에 이터레이터의 `close()` 를 늘 부른다.<br>`view(화면, key, 라벨, 함수, after=None)` 은 코어 화면 하나(지금은 `/plan`, `VIEW_SCREENS`)의 나눔 단추에 보기 칸을 더한다(이슈 #2348 판 3). 함수는 `render(token, q, today=None) -> 본문 HTML 조각`이고, 코어 보기 이름(`RESERVED_VIEWS`, `/plan` 은 `gantt`)·다른 플러그인 key 와 겹치거나 모르는 `after` 면 그 플러그인을 끈다. 화면 쪽은 `screen_views(화면)` 으로 읽는다. | 없음 |
| `tick.py` | **주기 작업 자리(⑤)와 핵심 tick 러너**(판 D, 판 C)다. 감시 timer 의 진입점이다(유닛 `watchdog.service`, `WATCHDOG_PLUGIN_PATH` 로 개인 플러그인을 찾는다). 플러그인은 `reg.tick(이름, fn)` 으로 일을 건다. `tick.main()` 은 켠 플러그인의 화면 밖 자리(일, 발송처, 동작 목록, 알림 해소 판정 — 이슈 #2355)를 싣고, 등록된 일을 한 번씩 돈 뒤 핵심 점검 여덟을 하나씩 가둬 돈다. 첫째가 자체 점검(`selfcheck.run`, 이슈 #1051)이다. 상시 슬롯 실패 알림 #421 이 이 길이다(상세 [`monitoring.md`](monitoring.md)).<br>세션 막힘과 종료 감지(`check_agents`, 스펙 D)는 `claude agents --json` 스냅샷을 비교해(`~/.watchdog/agents-state.json`, `config.AGENTS_STATE_PATH`) notify=1 세션만 알린다. `check_agents` 바로 뒤에는 해소된 폰 알림 거두기(`retract.sweep`, 이슈 #2354 — 「`notify.py`」 절)가, 그 뒤에는 답 없는 권한 요청 다시 알리기(`check_perm_asks`, 이슈 #20020 — 「`permask.py`」 절)가 돈다. 조용시간 해제 digest(`check_quiet_release` — 제 알림이 따로 나가는 열린 권한 요청은 건수에서 뺀다), 낮 통지 묶음(`check_notice_digest`, 이슈 #1231)과 인계 잠금 정리(`sessguard.resolve_leases`)도 여기서 돈다.<br>멈춘 조각 감시(이슈 #883)는 인계 잠금 정리 뒤, `poke_coord_mail` 앞에서 `coord.check_stalled` 를 부른다. 머지됐는데 열린 채 산 세션이 없는 조각이 15분 이어지면 이슈 조정자 우편에 멈춤 사건(`stall`) 한 건과 사람 알림 한 건을 남긴다. 우편만 쓰고, 보내기는 찌르기가 콘솔에 맡긴다. | [`coordinator.md`](coordinator.md) 4절 |
| `ops.py` | **동작 목록 자리(⑧, 판 C)**다. 이름 → (티어, 실행) 허용 목록이다. 핵심 동작은 relay 셋이고 플러그인은 `reg.op(name, spec)` 으로 더한다(spec 계약은 모듈 머리말). 파라미터 검증(`int`, `pid`, `track`, `text`, 검증 함수)도 여기 하나다. `dispatch.resolve` 가 묻는 유일한 표다. KeyError 는 미등록뿐이고, 동작 함수 안에서 난 KeyError 는 RuntimeError 로 올린다. 플러그인 동작 이름이 핵심이나 다른 플러그인 이름과 겹치면 `check` 가 그 묶음을 거절한다. | 없음 |
| `prompt_pieces.py` | **프롬프트 조각 자리(⑨, 판 C)**다. 발사 프롬프트의 「사람에게 알려라」 셸 한 줄(`notify_cmd`)을 낸다. 기본은 `bin/notify` 이고 플러그인은 `reg.prompt_piece` 로 바꿔 낀다. 정적 글의 표식은 `fill` 이 바꾼다.<br>기계 자리표시 셋(`MACHINE`, 이슈 #1052·#1153)은 두 번에 나눠 채운다. 발사문·대화 글은 f-string 이든 정적 글이든 `{wd_bin}`(`config.CLI_BIN`)·`{wd_dir}`(`DEPLOY_DIR or WD_DIR`)·`{wd_ctx}`(`CTX_CMD`)를 쓰고, 콘솔 쪽 `fill` 은 이 셋을 남긴다. 실행기(`dispatch` 의 launch·resume·chat 처리기)가 실행 직전 `fill_machine` 으로 채우고, 채운 뒤 홑중괄호 `{wd_…}` 가 남으면 그 일은 `refused` 다. 사람 글(이슈 제목·본문·로그·합격선·원장·대화 글)을 끼우는 자리는 `protect` 가 겹중괄호로 감싸 글자 그대로 남긴다. 화면·CLI 출력·HTTP 응답으로만 나가는 안내는 `config.CLI_BIN` 을 바로 잇는다. | [`deploy.md`](deploy.md) 「관제소 디렉터리와 배포 자리」 |
| `sessionref.py` | **세션 제공자 자리**(⑦, 이슈 #961)다. 핵심 화면이 세션 대화 링크를 걸거나 지난 세션을 찾을 때 부르는 창구다. `get()` 이 등록된 제공자를 감싸 내고(메서드가 던지면 빈 값으로 접는다), 없으면 `NULL`(링크 없음)이다. 메서드 여덟은 `METHODS` 에 있다. 콘솔 밖 프로세스에는 제공자가 없다. | 없음 |

#### 알림

| 파일 | 책임 | 상세 |
|---|---|---|
| `notify.py` | **알림 원장 단일 통로**(이슈 #134)다. 모든 알림이 `emit()`/`emit_detail()` 을 지나 세 단계를 거친다. ① `notification` 표에 적재한다. ② 게이트를 판정한다(조용시간, 음소거, 최소중요도, dedup, suppress, 그리고 개인 모드의 종류별 받는 방식과 몰림 억제. 폰에 가는 규칙은 「`notify.py`」 절). ③ 통과분만 `_dispatch` 가 켠 발송처로 보낸다.<br>발송처는 모듈 안 `_SINKS` 표(이름 → `send(note) -> bool`)에 있고 핵심이 싣는 것은 `discord` 하나다. 플러그인은 `register_sink(이름, 함수)` 나 묶음 등록 `register_sinks(쌍 목록)` 으로 더 얹는다. 묶음 안에서 이름이 겹치거나 이미 다른 함수에 걸린 이름이 하나라도 있으면 묶음 전체를 거절한다. 같은 함수를 다시 등록하는 것은 허용한다.<br>켠 목록은 `enabled_sinks()` 가 환경변수 `WATCHDOG_NOTIFY_SINKS`(없으면 `config.NOTIFY_SINKS`. 그 값은 site.toml `notify.sinks`, 없으면 `discord`)에서 읽는다. 켠 이름이 표에 없고 이 프로세스가 아직 안 실었으면 `_dispatch` 가 `plugin_registry.load_sinks()` 를 프로세스당 한 번 불러 싣는다. 하나라도 성공하면 `sent=1` 이고, 켠 발송처가 없으면 원장에만 `sent=0` 으로 남는다. | `notify.py` 절 |
| `sinks.py` | **핵심 발송처 Discord 웹훅**(이슈 #949)이다. `discord_send(note)` 가 `~/.watchdog/discord-webhook` 첫 줄의 URL 로 보낸다. 이 파일은 비밀값이라 사용자가 권한 600 으로 직접 만든다. 없으면 `False` 를 돌려주고 알림은 알림함에만 남는다. `notify.emit` 만 이 모듈을 부른다. | 없음 |
| `notifications.py` | `/notifications`(알림함) 화면이다. 목록, 종류 칩, 읽음, 모두읽음과 게이트 설정 폼이 있다. | `notifications.py` 절 |
| `todos.py` | `/todos`(할 일) 화면이다(이슈 #1478, 이슈 #2145 가 일곱 갈래로 넓혔다). `render_page` 가 골격(갈래 띠 `band_html`, 리포트 할 일, 내 차례 이슈, 끝낸 할 일 접이)을 그리고, `render_fragment` 가 조각 `GET /todos/next?part=top\|rep`(답 기다림·머지 실패·멈춤·계정, 안 본 리포트)을 낸다. 조각 재료는 `next_action.collect` → `card` 로 모아 보는 사람별로 2초 다시 쓰고 읽기 실패 때는 15분 안의 마지막 값을 경고 띠와 함께 낸다. 모든 행은 `hub_row` 한 부품이고 앞 다섯 갈래의 글·단추는 `next_view`·`now_view` 함수를 부른다(「지금」 카드 HTML 은 건드리지 않는다). 「했다」(`/todos/done`, `id` 여러 개)와 「되살리기」(`/todos/undone`)를 받는 `handle_done`·`handle_undone` 도 여기 있다. 같은 세 줄을 알림 본문용 글로 내는 `card_lines` 도 있다 — 세션 종료(`tick`)와 완료 리포트(`/api/notify` 의 `report_done`) 알림이 쓴다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `todos_model.py` | **`/todos` 의 재료**(이슈 #2145)다. HTML 을 만들지 않는 순수 데이터 모듈이다. 일곱 갈래의 순서와 이름(`KINDS`·`NAMES`), 기다린 시간 글(`wait_text`·`minutes_since`), 리포트 할 일을 이슈별로 붙이는 정렬(`group_todos`), 내 차례 이슈 행과 접는 줄의 수(`mine_issues` — 열린 결정이 있는 이슈는 뺀다), 밀어 둔 결정(`deferred_decisions`)과 그 가운데 이슈가 답 기다림 행에 서지 않은 것(`deferred_outside`)을 낸다. 앞 다섯 갈래의 후보는 `next_action.collect` 가 모으므로 여기서 다시 계산하지 않는다. 이 모듈은 레이어 경계 목록(`CORE_MODULES`)에 들어 있다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `web/todos.js` | **`/todos` 의 화면 동작**(이슈 #2145)이다. 조각이 끼워질 때 갈래 띠를 다시 그리고(규칙은 `todos.band_html` 과 같다), 조각 직후 450ms 는 행 안 누름을 버리고, 마우스 펼침과 폰 상세 시트(`esqSwipe.detail`)를 달고, [했다]·[봤음]·「모두 했다」와 왼쪽 밀기를 공통 밀기 엔진의 10초 유예(`esqSwipe.defer`)로 보낸다. 유예 중에는 조각 다시 받기를 미루고, 끼워진 조각에서 접힌 행을 다시 접는다. 주기 새로고침은 없다. `web/swipe.js` 다음에 `ui.TODOS_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `web/todos.css` | **`/todos` 의 스타일**(이슈 #2145)이다. 이름은 모두 `.td-` 접두이고 변수는 `.td` 안에만 건다(글자 14px/1.5, 행·띠 48px, 단추 마우스 32px·터치 44px). 색은 `web/shell.css` 토큰만 쓴다. `ui.TODOS_CSS` 로 실리고, 고아 파일 그물(`tests/test_web_assets.py`)에 든다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `permask.py` | **권한 요청 폰 답**(이슈 #1992·#20020)이다. 백그라운드 세션이 사람 승인을 기다리면 세션 훅 `claude-plugin/hooks/perm-ask.py`(`PermissionRequest`)가 `POST /api/perm` 으로 요청을 만들고, 이 모듈이 표 `perm_ask` 에 행을 넣고 1회용 키를 만들어 알림(종류 `perm_ask`, prio 4)을 낸다. 사람은 알림이 여는 `GET /perm/<키>` 에서 승인·거절하고, 훅은 `GET /api/perm/<id>` 로 답을 읽어 세션에 낸다. 요청은 훅이 묻는 동안(맥박 `seen_at`) 열려 있고, 호출이 먼저 끝나면 훅이 까닭과 함께 닫는다. 개인 모드만이다. | `permask.py` 절 |
| `bin/notify` | **발송처와 무관한 알림 CLI**(이슈 #949)다. `bin/notify "<제목>" [--body <본문>] [--url <링크>] [--prio <1~5>] [--kind done\|ask] [--issue <N>]`(중요도 기본 3). `--kind` 는 세션 리포트 갈래다(이슈 #1236). `done` 은 완료 리포트(`report_done`), `ask` 는 결정·확인 요청(`report_ask`)이고 없으면 `other` 다. `--kind` 를 틀리면 stderr 한 줄을 남기고 갈래 없이(`other`) 보낸다. `--issue` 가 없으면 제목 머리의 `#N` 을 이슈로 읽는다(`notify.issue_from_title`, 0 이하 번호도 없는 것으로 친다). 먼저 관제소 `POST /api/notify`(`console._post_api_notify`, 헤더 토큰, 폼 `title`·`body`·`url`·`prio`·`kind`·`issue` — 1~5 밖 정수는 끝으로 붙이고 정수가 아니면 400, `kind` 가 `done`·`ask`·빈 값 밖이거나 `issue` 가 양의 정수·빈 값 밖이면 400)로 부탁해 콘솔 프로세스가 `notify.emit(종류, …, issue_id=…)` 를 부른다(이슈 #1153). `kind`·`issue` 는 준 것만 싣는다. 토큰은 env `WATCHDOG_TOKEN` → `~/.watchdog/token` 이다. 토큰이 없거나 요청을 보내기 전에 닿지 못하면(`URLError`) 같은 프로세스에서 `notify.emit` 을 부른다. 콘솔의 거절(HTTP 4xx·5xx)과 보낸 뒤 응답 없음(읽기 시간 초과)은 다시 보내면 중복이라 폴백하지 않고 stderr 한 줄만 남긴다. 종료 코드는 항상 0 이다. 알림이 실패해도 세션이 막히면 안 되기 때문이다. 세션 셸에는 `WATCHDOG_NOTIFY_SINKS` 가 없어도 site.toml `notify.sinks` 를 따른다(이슈 #1050). `tools/phone-say/phone-say` 도 이 CLI 를 거친다(이슈 #1231). 관제소 토큰과 이 파일이 있는 머신에서는 `--link` 가 `notify "<제목>" --body <링크> --url <링크>`, `--alert` 가 `notify "<텍스트>"` 가 되어 아래 규칙(조용시간, 몰림)이 걸리고 기록이 남는다. 이 길의 성공 줄은 「관제소에 넘김」이다. 이 CLI 는 늘 0 으로 끝나서 폰에 닿았는지는 모른다. 토큰이 없는 머신과 `PHONE_SAY_DIRECT` 를 준 호출만 ntfy 에 직접 발행한다. 세션 지시문의 `phone-say` 는 판 C 가 이것으로 바꾼다. | 없음 |

#### 세션 발사와 세션 대화

| 파일 | 책임 | 상세 |
|---|---|---|
| `claude_run.py` | 세션 발사, 조회(`claude agents --json`), 종료(`claude stop`)의 argv 빌드와 출력 파서다. CLI 계약 상수 셋(`MODELS`, `EFFORT_LEVELS`, `PERM_MODES`)이 여기 살고, `build_argv` 가 셋 다 허용목록으로 끊는다. ssh 가 argv 를 공백 join 해 원격 셸에 넘기기 때문이다. `respawn_opts`·`set_respawn_opts`(이슈 #20061)는 잡의 `state.json` `respawnFlags` 에서 `--model`·`--effort` 두 짝만 읽고 고치는 비지원 경로다 — 못 읽으면 아무것도 안 바꾸고, 짝이 없으면 끝에 붙인다. | `claude_run.py` 절 |
| `dispatch.py` | **공유 실행 코어**다. resolve, run_op, run_claude, agents, stop_session, tmux_sessions 를 둔다. | `dispatch.py` 절 |
| `bin/subexec-claude-run` | claude-run 타깃측 launcher 다(타워 `~/bin/` 설치, ssh 호출). base64 를 디코드한 뒤 `claude --bg`(기본)나 `claude -p`(once, 자동 발사용)를 띄운다. 마지막 인자(perms 슬롯)는 셋 중 하나다.<br>`skip` 은 `--dangerously-skip-permissions` 다.<br>`plan` 은 `--permission-mode plan` 이다. 발사 카드의 "권한 모드 plan" 이고, **이 이슈는 설계까지만**이라는 표기이자 강제다. 세션이 계획서를 내고 승인 대기 blocked 에서 멈추며, 그 blocked 가 기존 알림을 탄다(이슈 #197).<br>`-` 는 플래그 없음, 곧 settings 기본 모드다. | `bin/subexec-claude-run` 절 |
| `preflight.py` | **발사 전 도달성 검사**(이슈 #107 5항)다. 이슈 본문에서 자원(URL, IP:port, ssh 대상, 경로)을 뽑는 순수 함수와, TCP 와 경로를 두드리는 I/O 로 나뉜다. 수동 발사는 인터스티셜을 띄우고, 자동 발사는 막고 폰에 알린다. ssh 대상은 명령줄 프록시 옵션(`-J`, `-o ProxyJump=`, `-o ProxyCommand=`)이 있거나 `ssh -G` 로 읽은 설정에 프록시가 있으면 못 잼으로 통과시킨다. 경로는 있거나, 부모가 있거나, 그 `/home/<사용자>` 가 이 머신에 없으면 통과한다. | 없음 |
| `sessguard.py` | **한 이슈에 산 세션은 하나**(이슈 #841)를 지킨다. 이슈에 묶인 산 세션 판정의 정본은 CLI 레지스트리 `~/.claude/sessions/<pid>.json` 과 `/proc` 이고 `claude agents` 상태가 아니다. 시작과 깨움 검사 `check_start`, `check_wake`, 정지 확인 `stop_confirm`, 자동 발사 앞 가드 `clear_for_launch`(쉬는 관제소 세션만 정지 후 발사), 인계 잠금 `open_lease`, `resolve_leases` 가 있다. 레지스트리를 못 읽으면 거절한다(fail-closed). 이슈 조정자는 모른다. | [`coordinator.md`](coordinator.md) |
| `sessionchat.py` | **이슈 화면 세션 대화**(이슈 #769 → #807)의 보내기·조각 몸통이다. 화면은 이슈 대화 면(`talkview.py`, 이슈 #2245)이 그린다. 보내기(`send`)는 세션이 살아 있으면 세션 수신 소켓(`peersock`)으로, 멈췄으면 같은 본문을 `--resume` 프롬프트로 보낸다. 답 조각(`render_fragment`)은 세션 기록 파일(`transcript`)을 파일 순서로 읽고, stamp 가 같으면 304 를 낸다. 보낸 글의 정본은 `issue_session_chat` 표이고, 기록에서 찾는 열쇠는 본문 첫 줄의 표지 id(`c` + 8자)다. 우편함과 엔진은 쓰지 않는다. 화면 마킹의 「이 이슈 세션에 보내기」(`send_mark`, 이슈 #1181)도 여기 있다 — 그 자리를 `capture shot` 으로 찍어 같은 `send` 로 보낸다. 이미지가 아닌 파일도 받고, 기술지원 이슈의 기록·첨부를 산 세션에 넘기는 `forward` 도 여기 있다(이슈 #2022). | `sessionchat.py` 절 |
| `sessionctl.py` | **세션 대화의 멈춤과 끄기 서버 몫**(이슈 #2112 판 2)이다. 멈춤 표식 `<session-ctl>/<sid>/stop`(「<요청 id> <턴 promptId 또는 -> <기록 offset>」, 원자 교체로 쓴다)과 SessionStart 훅이 쓰는 `cap`(문 판 번호)을 다루고, 요청 기록은 `session_ctl` 표에 둔다. `stop`·`cancel`·`release`(풀림 1)·`kill`(`dispatch.stop_session` 하나, 성공하면 받아 둔 글을 거두고 표식을 지운다)·`wait_gone`·`sweep`(세션 정리 끝, 등록부와 `agents --all` 을 둘 다 읽었을 때만). GET 이 부르는 `marker`·`has_gate`·`stamp`·`killing` 은 읽기만 한다. 표식 뿌리는 `root()` 하나다(env `WATCHDOG_SESSION_CTL`). | [`sessions.md`](sessions.md) 「멈춤 표식과 cap 자리」 |
| `talkflow.py` | **이슈 대화 면의 데이터**(이슈 #2245)다. 세션 행마다 한 가닥(실)과 회차·이음매 종류(`threads`), 불러올 시각 창(`window`), 기록 읽기(`read_rows`, 128MB 바이트 예산 캐시), 같은 사실 합치기 표(`PAIRS`), 이력 사건·첨부·세션 줄을 시각 순으로 엮는 조립(`build`)을 둔다. 그리지 않고 아무것도 쓰지 않는다 — `commits.discover` 도 부르지 않고 페이지 GET 이 남긴 메모(`commits.remembered`)만 읽는다. | `talkflow.py`·`talkview.py` 절 |
| `talkview.py` | **이슈 대화 면 `/issues/<id>/talk` 의 그리기와 라우트 몸통**(이슈 #2245)이다. 흐름 줄(`render_items`)·바닥 조각(`render_dock_pieces`)·흐름 조각(`render_flow`, stamp 가 같으면 304)·페이지(`render_page`)·이슈 한 벌 도장(`flow_stamp`)·기본 받는 세션(`default_sid`)·정보 면 대화 탭 상태(`tab_state`)를 둔다. 도구 호출 하나의 결과 전문(`render_tool`)과 결과 안 그림 한 장(`img_for`)도 여기다(둘은 기록 찾는 경계 `_tool_record` 를 나눈다). 정보 면의 면 전환 뒤에는 산 세션이면 대화로 넘기는 스크립트(`INFO_GO_JS`)가 붙고, 정보를 고른 링크는 표지 `INFO_MARK`(`#info`)를 단다(이슈 #20090, [`console-screens.md`](console-screens.md) 「정보 면 넘김」). 페이지 GET 만 커밋을 찾는다. 조각 GET 은 아무것도 쓰지 않는다. | `talkflow.py`·`talkview.py` 절 |
| `talkhl.py` | **이슈 대화 면의 칠하기**(이슈 #2245 판 2) — 렉서 고르기·줄 단위 칠하기·냄새 규칙·카드 칸·코드 울타리·내용 지문 메모(LRU 4096칸·32MB). `/code` 의 `code_lines` 와 따로 둔 까닭은 계획 갈림길 1. 아무것도 쓰지 않는다. | `talkflow.py`·`talkview.py` 절 |
| `talkmedia.py` | **이슈 대화 면의 미디어 순수 함수**(이슈 #2245 판 3, 설계 6.9) — 앞 64바이트로 오디오·비디오 형식 판별(`media_type`)과 첨부의 흐름 꼴(`file_kind`: image·video·audio·file), 글 속 절대 그림 경로 뽑기(`image_paths`, 최대 12), 경로 → 허용 자리 `/f/` 주소(`place_href`, `/code/…` 는 버린다), 기록 jsonl 의 도구 결과 그림 블록(`image_blocks`), 리포트 대표 그림(`report_shot`), 이슈 파일 자리 판정(`sent_fid`). `sessionchat` 을 맨 위에서 싣지 않는다(뒤에 `sessionchat` 이 이 모듈을 싣는다). 쓰는 것은 콘솔 메모리 메모 둘뿐이고 디스크·DB 는 읽기만 한다. | 「`talkmedia.py`」 절 |
| `talkacts.py` | **대화 ⋮ 메뉴의 서버 몸통**(이슈 #20061)이다. 라우트 `POST /issues/<id>/talk/<op>` 가 부르는 `act` 하나가 고정(`pin`)·다음 회차 모델(`model`)·되돌리기(`model-undo`)를 가르고 응답은 늘 `(코드, dict)` 다. 콘솔이 본문을 `keep_blank_values` 로 풀어 빈 값이 「지운다」는 뜻으로 온다(`'fm' in fields` 로 칸이 있는지 가른다). 고정 해제는 같은 사슬의 고정을 전부 풀고 지우는 `pin_rank` 를 응답에 실어 되돌리기가 되살린다. 다음 회차 모델은 이슈의 `launch_model`·`launch_effort` 두 칸만 쓰고 조정 이슈는 409 다. 지금 세션을 바꾼 뒤(`sessionacts`)에도 `write_now` 가 이슈 값과 `[모델] …` 기록 줄을 쓰고, 흐름 화면은 그 줄을 `flow_text` 로 읽는다. 되돌리기는 이슈 값을 전 값(빈 값 포함)으로 쓰고, 세션을 바꿨던 경우 저장 옵션도 되돌리되 산 세션의 옵션은 건드리지 않는다. 대화 ⋮ 에 「다시 띄우기」·「띄우기」가 서는 갈래는 `relaunch_kind` 한 곳이고 `/sessions/launch` 의 서버 게이트도 같은 판정을 쓴다. 화면 쪽은 `web/talkmenu.js`. | [`console-screens.md`](console-screens.md) 「폰 메신저 꼴」 |
| `talkmine.py` | **대화 면 「내 글 목록」의 서버 몸통**(이슈 #20071)이다. `GET /issues/<id>/talk/mine`(`render`)이 거둔 행을 뺀 내 글 전부를 항목(`mid`·`n`·`sid8`·`created`·`text`·`files`·`who`·`key`·`gone`·`round_at`)과 판 표시(`version`)로 주고, 받은 `?v=` 가 같으면 304 다. 조각 뿌리의 `data-mine`(`count`)·`data-mine-v` 도 여기서 나온다. 아무것도 쓰지 않는다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `talkdrawer.py` | **대화 면 ＋ 서랍 칸 차례**(이슈 #20071)다. 칸 열쇠 표 `TILES`(차례가 곧 기본 차례)와 붙박이 「순서 바꾸기」 `EDIT`, 저장값 읽기(`load`, 관대)·쓰기(`save`, 엄격)·그리기 차례(`order`)·서 있는 칸(`present`)을 둔다. 저장은 사람 설정 `talk.drawer`(`people.pref_get`·`pref_set`)다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `slashcmds.py` | **대화 입력칸 「/」 목록의 받는 세션 스킬·명령**(이슈 #20099)이다. `listing(cwd)` 가 사용자(`<cfg>/skills`·`commands`)·프로젝트(cwd 에서 홈 앞까지 각 층 `.claude/`)·켠 플러그인(`<플러그인>:<이름>`)을 `[{"cmd","desc","text"}]` 로 모으고, 모델이 못 부르는 것(`disable-model-invocation`)·`user-invocable: false`·`skillOverrides` 끈 이름은 뺀다. 설정은 사용자 위에 프로젝트 층의 `settings.json`·`settings.local.json` 을 키마다 덮는다(합집합이 아니다). 30초(`RECHECK_S`) 안에는 디스크를 안 보고, 그 뒤엔 읽은 폴더·파일의 mtime 서명만 재서 바뀌었을 때만 다시 훑는다. `GET /issues/<id>/talk/slash?sid=`(`talkview.render_slash`)가 기술지원 빠른 명령 뒤에 잇는다. 아무것도 쓰지 않는다 |
| `web/talkmine.js` | **대화 면 내 글 오가기·모아 보기**(이슈 #20071)다. 앞은 DOM 을 모르는 순수 판단(`window.WDTalkMine` — 걸음·위치·거르기·목록 꼴)이고 뒤가 오가기 줄·가리킴·앞 회차 받기·목록 시트/판을 붙인다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `web/talkdrawer.js` | **대화 면 ＋ 서랍 순서 바꾸기**(이슈 #20071)다. 앞은 순수 판단(`window.WDTalkDrawer` — 옮기기·차례 합치기)이고 뒤가 모드 들어가기(칸·500ms 길게 누르기)·끌기·고르기·‹ ›·글쇠·저장·기본 순서로/되돌리기를 붙인다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `web/talkwake.js` | **대화 면을 보는 동안 폰 화면 켜 두기**(이슈 #20125)다. 화면 꺼짐 막기를 잡고 풀고, ＋ 서랍 「화면 켜 두기」 칸에 지금 잡혔는지를 적는다. 동작은 [`console-screens.md`](console-screens.md) 「화면 켜 두기」 |
| `web/busy.js` | **대화 화면의 「작업 중」 판정**(이슈 #20026)이다. 서버 신호와 화면이 아는 것(마지막 응답, 탭에 돌아온 때)을 받아 작업 중·조용함·상태 모름과 점 모양을 내는 순수 함수만 둔다. 그리기와 움직임은 `web/sessionchat.js` 가 한다. 노하우는 「`sessionchat.py`」 절 「작업 중 판정」 |
| `sessionwake.py` | **세션 대화의 깨우기 일**(이슈 #2112 판 2)이다. 멈춘 세션에 보낸 글은 `sessionchat.send` 가 행을 `waking` 으로 쓰고 곧바로 답하고, 이 모듈의 일(세션마다 하나, 콘솔 메모리 `_jobs`)이 스레드에서 `dispatch.resume_claude` 를 부른다. 레지스트리에 그 sid 가 서거나 기록이 자라면 행 `sent`, 이어 띄우기 실패나 잡 `state.json` 의 깨우기 뒤 `stopped`·`done`(레지스트리에 없을 때)이면 `failed` + 까닭이다. 깨운 뒤 첫 글이 읽힐 때까지 온 글은 `held` 로 받아 두었다가(`hold`) 차례로 소켓에 넘긴다. 30분 상한은 스레드 누수 막이일 뿐 판정이 아니다. 조각 GET 은 `running`·`version` 만 읽는다. 첫 읽음은 기록 행으로만 본다(시간으로 가르지 않는다) — 대화 면의 인계 중 판정(`talkview.relay_of`, 새 세대 기록에 첫 턴을 연 user 행이 있나)이 같은 꼴이다(이슈 #2245). | 「`sessionchat.py`」 절 「보내기 순서」 |
| `sessionacts.py` | **세션 대화 패널의 조작 몸통**(이슈 #2112 판 2)이다. 라우트가 부르는 `act` 하나가 멈춤·멈춤 취소·끄기(`sessionctl`), 카드 답, 끄고 답 보내기, 다시 보내기, 거두기를 가른다. 카드 답 꼴은 서버가 짓는다(`card_answers` — 하나 고름은 원래 라벨, 여러 개 고름은 고른 차례로 「, 」, 「다른 답」은 끝에, 「하나도 안 고름」은 빈 글, 늘 dict). 카드 행은 `permask.card_of` 로 찾고 `answer_card` 한 문장으로 답하며, 마감이 지났으면 답을 새 글(`card_text`)로 `sessionchat.send` 에 보낸다(응답 `as: "message"`, 두 번 누름은 `permask.claim_late` 가 하나만 보낸다). 훅 행이 있는 카드의 끄고 답 보내기는 끄지 않고 카드 답으로 간다. 끄고 답 보내기는 끄기 전에 이어 띄우기 가드(`resume=True`)를 물어 막힐 길이면 끄지 않고 409 다(끄기는 되돌릴 수 없다). 끈 뒤 등록부에서 사라짐을 10초까지 보고, 안 사라지면 409 와 답 글(`keep`)을 돌려준다. 끈 뒤 보내기가 `mid` 없이 거절돼도(가드·깨우기 자리·`agents --all` 조회 실패·작업 폴더 없음) 같은 `keep` 을 싣는다 — 카드는 이미 내려갔다. 끄기가 성공하면 깨우기 성공 뒤 유예(`sessionchat.end_grace`)를 거둬 다음 글이 곧바로 깨운다(도는 깨우기 자리는 그대로). 다시 보내기는 사다리가 「전달 안 됨」인 글만 한 번, 거두기는 `held` 조건 한 문장이라 이미 넘어간 글은 `late delivered` 다. 끄기의 안 읽은 글은 꼬리가 아니라 기록 전체의 큐 행과 프로세스 끝 행(`cost-state`)으로 센다 — 꼬리의 같은 행은 다시 붙이지 않는다. 글을 넣는 갈래는 모두 `send` 를 지나 산 세션 하나 가드를 받는다. 오류 꼴은 `(코드, {"error": 글})`. GET 에서 부르지 않는다. 모델 바꾸기(`model`, 이슈 #20061)는 누른 때의 등록부 상태로 다시 갈라 작업 중이면 끄고 저장 옵션을 고친 뒤 「이어서 한다」 글을 보내고, 쉬는 중·꺼진 세션은 옵션만 고쳐 꺼 둔다. 터미널에서 연 세션(저장 옵션 없음)과 나를 기다리는 세션은 아무것도 안 바꾸고 거절한다. | 「`sessionchat.py`」 절 |
| `fieldstart.py` | **기술지원 시작**(이슈 #2022)이다. `start` 가 `[기술지원] <날짜> <사이트>` 이슈를 만들고(같은 제목의 열린 기술지원 이슈가 있으면 그 이슈, 산 세션까지 있으면 띄우지 않는다) `prompts/field-support.md` 지침을 본문에 채운 뒤 사람 발사 알맹이 `issues._launch_core` 로 조사만·opus·high·상한 90 세션을 띄우고 살려 둠을 켠다(`issues._keep_session`). 사람이 고른 저장소가 이기고(`repos.pick`), 값이 다를 때 누르기 전 안내 글은 `notice` 가 짓는다(이슈 #20028). 태그는 `기술지원`(`FIELD_TAG` — `sessionchat.forward` 가 이 태그를 본다)과 사이트 설정 `[field] tags`. 화면 `GET /field`·`POST /field/start`, API `POST /api/field/start`(`handle_api`), CLI `bin/field-start` 가 같은 `start` 를 지난다. `/issues` 두 보기 머리의 단추는 `head_link`. | [`console-screens.md`](console-screens.md) 「`/field` 기술지원 시작」 |
| `web/field.js` | 기술지원 시작 화면 스크립트(이슈 #20028)다. 쪽에 실린 열린 기술지원 이슈 가운데 사이트와 날짜가 맞는 것을 찾아 고른 저장소의 안내 칸과 단추 글을 세운다. 글은 짓지 않고 `fieldstart.notice` 가 지은 것을 고른다. 스타일은 `web/field.css`. | [`console-screens.md`](console-screens.md) 「`/field` 기술지원 시작」 |
| `secretary.py` | **상시 비서**(이슈 #20111)의 발사문, 시작, 교체 판정이다. `start` 는 제목 `[상시 비서] 관제소` 와 태그 `상시비서` 가 둘 다 맞는 열린 이슈를 찾고(없으면 만든다) 산 세션이 없을 때만 `issues._launch_core` 로 띄운다. 화면 `/secretary/start`, API `POST /api/secretary/start`, CLI `bin/secretary-start` 가 모두 지난다. `build_prompt` 는 `prompts/secretary.md`, 원장, 최근 기록을 잇고 `issues.session_prompt` 가 어느 발사 길에서든 부른다. `ledger_stale` 은 원장이 넘길 만큼 최신인지 재고 `handover_prompt` 는 handoff-relay 에 줄 발사문을 짓는다. `renew` 는 새벽 교체다 — 배치 잡 `secretary-renew`(`run_batch`)가 산 비서에게 교체를 시키고, 일하는 중이면 대기 일 `secretary_renew`(`run_renew`)로 미루고, 꺼져 있으면 원장을 접어 새 세대를 띄운다. | [`console-screens.md`](console-screens.md) 「`/secretary/start` 상시 비서」 |
| `secretary_ledger.py` | **비서 원장**(이슈 #20111)이다. 상시 비서 이슈(태그 `상시비서`) 본문의 마커 구획(`<!-- 비서원장:시작 -->`)을 읽고 형식을 검사한다(순수 함수, 표준 라이브러리만). 한 행이 맡은 일 하나이고 칸은 받은 때, 요청, 상태, 걸린 것, 다음이다. 행 없는 표는 맡은 일 0개로 맞는 표다. 표 밖 줄과 `<!--` 가 든 줄은 거절하고 40행, 6,000자까지 받는다. 마커는 줄 머리에 홀로 선 것만 센다(`issues._apply_marked` 와 같은 잣대). 쓰는 쪽은 상시 비서 하나(`bin/secretary-ledger`)다. `without_done`·`day_line` 은 하루를 접을 때 「끝」 행을 빼고 `[비서 하루]` 줄을 짓는다. | 없음 |
| `peersock.py` | **세션 수신 소켓 전송**(이슈 #807)이다. `~/.claude/sessions/<pid>.json` 레지스트리에서 sid 로 소켓 경로, status, cwd 를 찾고(`lookup`) JSON 한 줄을 쓴다(`post`). 승인 창에 붙들리지 않고 받으려면 세션이 `crossSessionInbound: accept` 로 떠야 한다. wrapper 의 bg 갈래가 그 설정을 붙이고, 그 밖의 세션은 전역 설정(`~/.claude/settings.json`, 2026-11-27)이 덮는다. 쓰기 성공은 받았다는 뜻이 아니다 — 받았는지는 `transcript.watch_delivery` 가 받는 세션 기록에서 본다(이슈 #2132). | 없음 |
| `transcript.py` | **세션 기록 파일 직접 읽기**(이슈 #807)다. `~/.claude/projects/*/<sid>.jsonl` 의 꼬리 512KB 를 항목과 막힘 종류로 판정한다. 항목은 내 글, 답, 도구, 사람 글이고, 사람 글은 발사 프롬프트와 그 뒤 터미널에서 친 글이다. 막힘 종류는 `gone`, `held`, `card`, `perm`, `busy`, `ask`, `idle` 이다. 파일이 바뀌었는지는 `stamp`(`mtime_ns:size:status`)로 본다. 엔진(mangru)을 거치지 않는다. 이슈 #2112 가 더한 함수는 `queue_ops`(큐 행), `open_tool_at`·`tool_gist`(도는 도구와 명령 요지), `turns`(턴 묶음), `strip_peer`(다른 세션 글의 머리·꼬리 떼기), `ladders`(보낸 글마다 보냄→받음→읽음→답 사다리와 「전달 안 됨」, 저장 없이 그릴 때 계산. 받은 뒤 프로세스 끝 행이 온 안 읽은 글은 세션을 깨워 다시 살아도 「전달 안 됨」이다 — 되돌리면 다시 보낸 옛 글이 제 사본 앞으로 못 옮겨 갔다, #2112 판 2 독립 확인 전 실측), `now_line`(세션이 지금 하는 일 한 줄의 판정), `hook_stops`(훅이 세운 턴의 표 — 관제소 멈춤 문의 `stopReason` 머리로 「턴 멈춤」을 가른다), `unread_queue`(큐 행을 FIFO 로 접은 아직 안 읽은 글 `{mid, who, text, ts}` — 끄기 확인 칸의 재료. 프로세스 끝 행(`PROCESS_END` = `cost-state`, 실측)에서 큐를 비운다 — 끈 세션의 못 읽은 글이 남으면 이어 띄운 세션의 dequeue 가 그 글을 빼 읽은 글이 안 읽은 글로 남았다, #2112 합격 측정 D4), `read_mids`(세션이 읽은 내 글의 표지 — 깨우기 일이 첫 글이 읽혔나 보는 자리), `subagents`·`subagent_stamp`(안 끝난 배경 서브에이전트와 그 변경 표지)이고, `_wanted`·`items`·`block` 은 그대로다. | 없음 |
| `workledger.py` | **원장 읽기**(이슈 #1024)다. 세션 목록이 한 회차의 태스크를 읽는 원장은 셋이다. SDD 진척 파일(`parse_sdd`, 첫 줄의 plan 에서 태스크 이름), 인계 문서 태스크 표(`parse_handoff`, 칸 가르기는 `mdrender` 공개 함수), 조정 이슈 본문 원장(`coord_tasks`)이다. 끝난 회차는 머지 직전 사본 `ledger_copy`(`sdd_copies`)를 먼저 읽고, 없으면 git 인계 기록(`handoff_versions`)을 읽는다. 인계 기록은 인계 스냅숏 ref `refs/handoff/<브랜치>` 사슬이 먼저고(이슈 #1136, 부모 1 을 따라가다 부모가 하나인 첫 판에서 멈춘다), 인계문을 브랜치에 커밋하던 옛 판(`git log --full-history <base> -- HANDOFF.md`)도 함께 읽어 SHA 로 겹침을 지우고 시각 순으로 합친다. 원장은 짐작으로 채우지 않는다. 못 읽은 줄은 `bad` 로 남는다. | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |
| `sessionlist.py` | **회차와 묶음 판정, 목록 행**(이슈 #1024)이다. `rounds_of` 는 이슈를 주 이슈로 둔 세션을 회차로, 이어달리기 사슬을 세대로 묶는다. `verdict` 는 나를 기다림, 일하는 중, 상태 모름, 끝남을 가르고 agents `state` 는 쓰지 않는다. `list_rows`, `render_list` 가 `/sessions` 와 `/sessions/list` 를 그리고, 띄우기 POST `/sessions/launch` 도 여기 있다. `POST /sessions/launch` 는 `back=talk` 면 대화로 돌아오고, 회차가 한 번도 없는 이슈도 이 길로 띄운다(이슈 #20061, 갈래 판정은 `talkacts.relaunch_kind`). | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |
| `talklist.py` | **대화 목록의 행 짓기**(이슈 #2348 판 1)다. 이슈 하나가 한 행이다 — `rows` 가 판정(`sessionlist` 행을 `verdicts_of` 로 이슈로 접은 것)과 대화 기록이 남은 sid 집합(`transcript.sid_names`)으로 모집단을 정하고(판정 창 안 ∪ 기록이 남은 이슈, 날짜 칼 없음), 이슈별 세션 수·마지막 움직임·관제소에서 보낸 마지막 글을 모아 나를 기다림, 일하는 중, 상태 모름, 끝남 순으로 줄 세운다. 앞쪽은 자료 층, 뒤쪽(「그리기」)이 조각 `/sessions/talk`(`render_list`)와 대화 면 펼침 판 부품(`panel`)을 그린다. `/sessions` 의 대화 보기는 #2417 이 걷었고 옛 대화 주소는 `legacy_redirect` 가 `/issues` 로 302 한다 — 화면 노하우는 `docs/console-screens.md` 「보기는 세션별 하나」. 펼침 판 꼴 첫 쪽 맨 위 「고정」 절(`_pins` — `flow_view.pin_rows` 를 고정이 있을 때만 모아 10초 기억하고(`_pin_material`, 열쇠는 고정 상태 서명), 거르기로 거르고(`_pin_match`, 구성원 번호까지) 고정 줄의 이슈를 다른 묶음·쪽 셈에서 뺀다)은 이슈 #20011 판 2 다. | 아래 「`talklist.py`」 절 |
| `sessionsteps.py` | **단계 조립과 펼친 조각**(이슈 #1024)이다. `load_inputs`(tracker, 대화 기록, mangru, 원장) → `assemble`(순수 함수: 큰 단계 여섯, 태스크, 결정, 질문 카드, 기다린 시간, 비용) → `render_steps`(`/sessions/steps?s=`) 순서로 간다. 근거 없는 큰 단계는 점선이다. `steps_for` 는 끝난 회차를 영구 캐시하고 도는 회차는 15초 캐시한다(notes 가 있으면 담지 않는다). | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |

#### 이슈와 결정

| 파일 | 책임 | 상세 |
|---|---|---|
| `tracker.py` | 개인 이슈 저장소(SQLite, WAL)다. `source` 부분 유니크로 회의록 중복 등록을 막는다. **이슈와 로그의 출처**(이슈 #619)는 `SRC_KINDS` 10종을 `create`/`add_log` 목구멍 한 곳에서 잡는다. | `tracker.py` 절 |
| `teamrange.py` | **팀 번호대 상한의 유일한 자리**(이슈 #2294 판 B 3.5)다. 일곱 표(이슈·리포트·결정·첨부·할 일·로그·커밋)의 기본 상한 `CEILINGS` 와 그것에 사이트 값을 덮는 `ceilings(overrides=None)` 이 있다. 기본값은 바꾸지 않는다 — 전환 뒤 개인 번호가 상한 바로 위에서 시작한다. 다음 번호 올리기는 `tracker.bump_next_id` 다. 판 C(작업 1)가 합류 쪽을 더했다 — `ranges_of`·`joined`(설정 `team.ranges` 로 합류 판정, 서버 DB 에는 그 설정이 없어 늘 거짓)·`in_range`(순수)·`is_team_id(conn, 표, 번호)`(합류 전엔 늘 거짓)·`personal_first`·`reserve`(일곱 표를 상한+1 로, 함수 안에서만 `tracker` 를 싣는다 — 서버는 부르지 않는다)·`check_join`(어긋남 줄 목록, 빈 목록이 통과) 판 D 의 `bin/install` 4-3 단계가 `reserve` 를 불러 새 설치와 옛 DB 모두 개인 번호대 첫 번호(이슈 20001)로 올린다 — 팀 서버를 쓰지 않아도 올린다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.5 |
| `teamapi.py` | **팀 서버를 부르는 콘솔 쪽 얇은 클라이언트**(이슈 #2294 판 B 2.5). 주소는 사이트 `[team] url`(서버 사이트의 뿌리, 끝점은 그 아래 `/api/v1/`), 토큰은 `[team] token_file`(기본 `~/.watchdog/team-token` 첫 줄, 600). `call(method, path, *, json, data, ctype, query)` 이 `(코드, 사전 또는 바이트, 소문자 머리)` 를 내고 닿지 못하면 코드 0 과 `{"error": "net"}` 이다. 모든 요청에 판 머리 `X-Watchdog-Version` 과 `Authorization: Bearer` 를 싣는다 — 출처 머리 `X-Watchdog-Src` 는 콘솔 몫이라 싣지 않는다(서버의 출처는 본문 `src`). 응답마다 `teamver.observe` 가 판 상태를 고친다(몸통은 `_send`, 판 D). `check()` 가 `watchdog team check`(`bin/team`)의 몸통이고 실패마다 고칠 것 한 줄을 낸다. `check()` 끝 판 줄 — 갱신 필요면 1. 재시도와 보낼 칸은 판 C. 서버 모듈을 싣지 않는다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 2.5 |
| `teamver.py` | **콘솔과 팀 서버의 판 상태 한 자리**(이슈 #2294 판 D 3.4) — 판 머리 `headers()`(`<호환>.<발행>`), `teamapi.call` 이 응답마다 부르는 `observe`(상태 넷 `ok`·`behind`·`blocked`·`token`, 설정 `team.link` 는 바뀔 때만 쓰고 `blocked`·`token` 에 들어설 때 `team_link` 알림 한 건, `me` 는 `version.ok` 로 가른다), 띠 `band`(콘솔이 `ui.set_band_source` 로 꽂는다, 갱신 명령은 `~/.watchdog/install.json` 의 `src`), `server_at_least`(새 칸을 실을지). 망을 부르지 않는다. | `specs/2026-12-03-team-shape-pan-d-team-rules-install.md` 3.4 |
| `teamschema.py` | **팀 사본 동기화의 표와 트리거**(이슈 #2294 판 C 3.3) — 합류한 콘솔에만 깔고 서버 DB 에는 깔리지 않는다. `TABLES_SQL`(표 여섯: `sync_outbox`·`sync_applying`·`team_pending`·`team_person`·`team_fetch`·`team_conflict`)과 `ensure_tables`, `trigger_sql(ranges, readonly=)`(순수 — 서버 번호대를 숫자로 박은 `team_` 트리거 글)·`install`(한 트랜잭션에서 `team_` 트리거를 모두 지우고 새로 깐다, 떠날 때의 읽기 전용 갈아 끼우기도 같은 길)·`drop_triggers`. 보낼 칸은 트리거만 채운다 — 날 SQL 로 쓰는 자리가 많아 함수마다 심으면 다음 쓰기가 빠진다. 함께 쓰는 이슈 칸은 `SHARED_ISSUE_FIELDS` 하나(서버 `server.api.ISSUE_FIELDS` 와 같다, 시험이 잰다). 서버에 간 행의 지우기·되돌리기는 `RAISE(ABORT, GUARD_MSG)`, 임시 행을 지우면 그 행의 안 보낸 줄도 지운다. 받기·서버 먼저 넣기는 `applying(conn, label)` 안에서 쓴다 — 표지 `sync_applying` 한 행이 커밋 전에만 있어 다른 연결의 쓰기는 막지 않는다. **그 안에서 커밋하는 함수를 부르지 마라**(커밋된 표지는 다른 연결의 보낼 칸까지 막는다) — 어기면 `ApplyingCommitted` 로 넘어지고, 어느 길로 나가든 남은 표지는 지우고 커밋한다. `teamapi.call` 을 GET 아닌 메서드로 부르는 모듈 훑기도 이 표의 시험(`tests/test_team_triggers.py`)에 있다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.3·3.11 |
| `teamapply.py` | **받은 변경을 로컬 사본에 넣기**(이슈 #2294 판 C 3.7) — 받기 페이지·보내기 응답·서버 먼저 넣기가 함께 쓴다. `apply(conn, change, ctx)` 가 변경 한 줄(판 B 2.3 꼴)을 개체별 `apply_*` 로 넘긴다. **호출자가 `teamschema.applying` 안에서 부르고, 여기서는 날 SQL 만 쓰고 커밋하지 않는다**(`tracker` 함수는 번호를 새로 매기고 문턱을 다시 걸며 몇몇은 스스로 커밋한다). 표지 안이라 `c_*_del` 트리거가 돌지 않으므로 임시 커밋을 서버 행으로 바꿀 때 그 보낼 칸 줄을 손으로 지운다. 아직 안 간 내 쓰기는 덮지 않는다 — 이슈는 `pending_fields` 의 칸, 결정은 `decision_answer` 줄이 있으면 답 칸, 통째 바꾸기(`issue_projects`·`issue_deps`)·「했다」·첨부 설명은 그 줄이 있으면 변경째 건너뛴다. 서버 `parent_id: null` 은 로컬 부모가 개인 번호면 둔다. 프로젝트·선행 연결은 팀 쪽만 바꾸고 개인 쪽은 둔다. 리포트·첨부는 메타만 넣고 본문은 `team_fetch` 줄(리포트는 열렸거나 30일 안에 바뀐 이슈면 `wait`, 그 밖과 첨부는 `lazy`). 레포·프로젝트 부딪힘(판 E 3.6 ㄱ~ㅁ)은 `reconcile_repo`·`reconcile_project` 한 자리가 고르고 `team_conflict` 에 적는다 — ㄱ 입양은 `team`·`label`·`project_id`·`enabled` 만 서버 값이고 머지 칸(`base`·`manifest_path`·`merge_redirect`·실행기 칸)은 로컬 값이다. 사람은 `team_person`, 팀 설정은 `team.srv.<키>`. 커밋 뒤 할 일(남의 답이 내 담당 이슈에 오면 `batch.resume_on_decision`, 남이 나를 담당으로 정하면 「#N 이 나에게 넘어왔다」, 남이 내 담당 이슈에 결정을 만들면 결정 알림, 남의 로그인이 낸 머지 완료 줄(`tracker.merged_log` — 머지 워커의 `MERGED_LOG_HEAD`·`MERGED_LATE_LOG_HEAD`)을 새로 넣으면 `batch.resume_on_merge(wake_self=False)` 로 내 담당 `wait:merge` 대기자만 깨우기 — 판 5 결함 1)은 `Ctx.after` 에 쌓고 `run_after` 가 한다 — 로컬 값이 실제로 바뀐 때만 쌓으므로 겹쳐 받은 변경은 또 부르지 않는다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.7 |
| `teamsync.py` | **팀 사본 동기화의 바탕**(이슈 #2294 판 C) — 설정 키(`team.login`·`team.pc`·`team.epoch`·`team.state`·`team.down_until`·`team.backoff`·`team.resync`·`team.last_push` …)와 `setting`·`set_setting`(커밋한다 — 열린 트랜잭션 안에서 부르지 마라)·`now_str`(시각 비교는 모두 이것을 지난다, 시험이 `now` 를 넘긴다). 서버 요청은 `api()` 를 지난다 — `teamapi.call` 에 세대 머리 `X-Watchdog-Epoch` 를 싣고 JSON 은 **얼린 바이트 그대로** 보낸다(서버 `op_id` 지문이 날 본문 sha256). 실패 응답의 갈래는 `on_http_fail()` 한 자리다 — 0·5xx 는 끊김 표시(`mark_down`, 5·10·20…300초, 503 은 `Retry-After`), 401·426 은 거절 표시(`on_refused`, 10분 뒤 다시 본다), 410 `epoch_changed`·409 `cursor_ahead` 는 `team.resync='1'`, 그 밖은 `"http"`(부르는 쪽이 줄을 막는다). `can_talk` = 합류 + 거절 없음 + 끊김 기한 지남 + 사본 DB 아님. 사본 DB(`is_copy` — 연결의 DB 가 `~/.watchdog/tracker.db` 가 아니고 서버가 루프백이 아니다, 잣대는 사외 길과 같은 `teamapi.is_copy`)면 `api` 도 `run_cycle` 도 서버를 부르지 않는다(이슈 #20029). **이 모듈이 바탕 함수의 주인이다** — 뒤 작업(스레드·`remote_first`·담당 문턱·합류)은 덧붙이기만 한다. **`team-sync` 스레드**(작업 5)는 콘솔 `main()` 이 `_local_queue()` 다음에 띄운다(합류 전에도 — `run_cycle` 이 `"off"` 로 돈다). 한 바퀴 `run_cycle(conn, now=)` 의 차례는 거절(`team.recheck_at` 이 지나면 `probe_me` 의 `GET /me` 한 번 — 부르기 전에 다음 확인을 10분 뒤로 옮기고, 풀리면 같은 바퀴에서 쌓인 보낼 칸을 보낸다. `recheck_now` 가 지금으로 당긴다) → 다시 받기 표시(`teampull.resync`, 보내기보다 먼저 본다) → 끊김(망 0번) → `teampush.push_once` → 받기(보낸 직후·「지금 맞추기」·`PULL_EVERY` 30초) → `teampull.fetch_due`. 바퀴 사이는 `_WAKE.wait(POLL_SEC=2)` — 콘솔 POST 요청 끝(`do_POST` 의 `finally`)이 `wake()` 로 끊고, `POST /team/sync`(`watchdog team sync`)가 `request_sync()` 로 다음 바퀴에 받게 한다. 바퀴의 예외는 `traceback` 만 남기고 고리는 죽지 않는다. **서버 먼저**(작업 6)는 `remote_first` 한 자리다 — 호출자 연결이 트랜잭션 안이거나 거절·끊김 표시면 망을 부르지 않는다(상한 JSON 5초·본문 30초). 팀 판정은 `judge`(조각은 늘 거짓, 개인 이슈 고치기 뒤 `note_gained`), 부모 상속은 `inherit`. 팀 이슈 만들기는 `tracker.create` 가 `create_remote`(→ `Created`·`Pending`(`team_pending`)·`NotTeam`)를 부르고, 결정·리포트·첨부는 `send_first`(요청은 `teampush.build_request`) → `apply_*_created`(표지 안 넣기) → `body_written`(본문을 못 쓰면 지우지 않고 `team_fetch` 를 `wait` 로), 못 닿으면 임시 행의 보낼 칸 줄에 같은 `op_id`·본문을 얼린다(`freeze`). **담당 규칙**(작업 8)은 `launch_gate` 한 자리다 — `coord._call_locked`·`codesend.send`(이어 깨우기)·`issues.handle_relay_issue_api` 가 부르고, ㄴ 부딪힘 키는 사람 발사도 거절, 담당이 나면 통과, 사람 발사 표지 안이면 넘겨받는다(`conn=` 을 받으면 커밋하지 않는다). 판정 `launch_check` 와 쓰기 `take_over`(담당이 아직 판정 때 값일 때만 쓴다)로 갈라, `dispatch.run_claude`·`resume_claude(issue_id=)`(합류 안 했거나 팀 번호대가 아니면 이 모듈을 싣지 않는다)는 발사가 성공한 뒤에만 넘겨받는다(이월 결함 7). 표지(`manual_launch`·`in_manual`·`carry_manual`)는 `tracker` 의 스레드 지역 자리를 그대로 잇고 입구는 `tracker.manual_entry` 로 감싼다. 자동 일의 고르는 조회는 `mine_clause`(SQL)·`is_mine`(한 이슈)으로 내 담당만 본다 — 부르는 쪽은 합류 판정이 앞선 `tracker.mine_clause`·`is_mine` 을 쓴다. 발사가 이슈를 싣는지는 `tests/test_team_launch_scan.py` 가 훑는다. **상태**(작업 10)는 `status(conn)` 한 벌이다 — `/team`·이슈 목록 머리 한 줄(`issues.team_line`)이 읽는다(`state`·`state_label`·보낼 것·막힌 줄·올라갈 차례·부딪힘·서버에 없는 기록·남은 팀 이슈 번호·`warn`). 읽기만 한다. **합류·떠나기**(작업 11)는 `join`·`leave` 다. `join` 은 `GET /me` → 같은 사람·같은 번호대면 다시 합류(`check_join` 을 건너뛰고 커서·보낼 칸·`team.caught_up` 을 잇는다), 아니면 `teamrange.check_join` 이 어긋나면 아무것도 안 쓴다 → `ensure_tables`·`install`·설정 한 커밋(합류 판정 `team.ranges` 가 마지막) 따로따로 → 첫 받기는 `teampull.pull_once`(첫 합류는 조용히). `leave` 는 `team.state='left'` 와 읽기 전용 트리거, `purge` 는 수·바이트를 먼저 내고 안 보낸 줄이 있으면 `drop_unsent` 없이 거절, 지우기는 `teamschema.applying` 한 커밋 뒤 파일(받기 커서도 걷어 다시 합류하면 처음부터 받는다). **머지 문턱**(작업 13)은 `merge_refusal(conn, iid, repo_key)` 다 — `merge_queue.handle_request_api` 가 합류 판정(`teamrange.joined`) 뒤에만 싣고 불러, 팀 레포(`repo.team=1`)에 개인 번호대 이슈(`teamrange.personal_first("issue")` 이상)로 오는 등록을 쓰기 전에 400 으로 막는다(`tests/test_team_merge_gate.py`). **팀 행 요약**(작업 12)은 `digest(conn, ranges)` 다 — 일곱 표와 팀 프로젝트 연결(키로)·팀 선행의 팀 번호대 행을 함께 쓰는 칸만(로그는 출처까지, 각자 칸 제외, NULL 과 빈 글은 같게) sha256 하나로 낸다. 서버 DB 에는 `team.ranges` 가 없어 번호대를 받는다 — 끝에서 끝 `tests/live/sync-e2e.sh` 가 콘솔 A·B 와 서버를 이 값으로 견준다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.2·3.4·3.5·3.6·3.8·3.9·3.12 |
| `teampush.py` | **보내기**(이슈 #2294 판 C 3.4·3.5) — `push_once` 한 회차가 보낼 칸 줄을 이슈마다 `id` 차례로 보낸다(미룬 줄을 뒤 줄이 앞지르지 않는다). `issue` 줄은 접어(`fold_issue`) 바뀐 칸의 지금 값을 한 번에, `decision_state`·`issue_projects`·`issue_deps` 도 접는다. JSON 본문은 처음 보낼 때 맨 앞 줄 `body` 에 **얼려** 다시 보낼 때 같은 바이트·같은 `op_id` 로 보낸다(갈림 F4). `[결정 필요]` 로그 줄은 결정이 `log_text` 로 접어 가거나 `HOLD_LOG_SEC`(10초)가 지날 때까지 붙든다(F3). 요청 짓기는 `build_request` **한 자리**다(서버 먼저 만들기·올리기도 부른다). 로그(와 결정에 묶여 가는 로그)·이슈 만들기의 출처는 `teamsync.wire_src` 를 지나 **기계 detail 을 버린다** — `session`·`direct` 의 detail 과 `tracker 직접 호출 <파일>:<줄> · cwd <경로>`·홈 경로가 든 detail 은 빈 글로 가고(갈래는 간다), 로컬 로그는 서버 행을 받아 같이 빈다(최종 리뷰 I1). 2xx 는 `teamapply` 의 넣기로 맞추고(줄을 먼저 `done` 으로 — 넣기가 그 칸을 건너뛰지 않게) 임시 행은 `renumber_log`·`renumber_decision`·`renumber_report`·`renumber_file` 이 서버 번호로 바꿔 단다(`applying` 안, 참조 칸 `RENUMBER_REFS`·보낼 칸 `row_id`·대응표 `migrate_map`, 디스크 옮기기는 커밋 뒤, 받기가 서버 행을 먼저 넣었으면 임시 행을 지우되 사람의 답은 옮긴다, 리포트의 「했다」는 같은 차례의 서버 할 일로 옮긴다). 409 `already_answered`·`not_open` 은 서버 행으로 덮고 내 답이 졌으면 알림 + 「답 경합」 로그, 그 밖 4xx 는 그 줄만 `held`(기대는 뒤 줄 — 같은 결정의 답·상태, 같은 첨부의 설명, 같은 리포트의 할 일 — 만 막는다, 알림 한 건). 받기가 보호하던 줄(`issue`·`decision_answer`·`todo`·`file_meta`·`issue_projects`·`issue_deps`)이 막히면 `GET /issues/<id>` 로 그 이슈를 다시 받아 서버 값을 되돌린다. `/team` 의 손 둘은 `retry`·`drop_and_refetch`. 개인 레포의 커밋은 보내지 않고 접는다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.4·3.5·10 |
| `teampull.py` | **받기**(이슈 #2294 판 C 3.7) — `pull_once` 가 `GET /changes?after=<team.cursor>&limit=200` 을 `more` 가 거짓일 때까지 받는다. **한 페이지 = 한 트랜잭션**(`teamschema.applying` 안에서 `teamapply.apply` 로 모두 넣고 `team.cursor`·`team.head` 를 함께 커밋) — 커서는 `MAX` 로만 올라가 합류 CLI 와 스레드가 겹쳐 받아도 안전하다. 넣은 뒤 할 일은 커밋 뒤 `run_after`. **첫 따라잡기는 조용하다** — `team.caught_up` 이 서기 전에는 할 일에서 `fetch` 만 남긴다(옛 이력이 결정 알림을 쏟거나 옛 답으로 세션을 다시 띄우지 않게). 표지는 `more` 거짓까지 다 받은 때 처음 선다. 410 `epoch_changed`·409 `cursor_ahead` 뒤(`team.resync='1'`, 보내기는 쉰다) `resync` 가 커서 0 부터 모두 덮어 받고 서버에 없는 팀 번호대 행을 `team.orphans`(JSON `{"issue": [번호…], "<표>": 개수}`)에 적고 그대로 둔다 — 도중에 끊기면 표시가 남아 다음 바퀴가 다시 한다. 본문은 `team_fetch` 줄 — `fetch_due` 는 `wait` 줄을 바퀴마다 5개까지(디스크에 같은 sha 의 본문이 있으면 받지 않고 `done`), `fetch_now(conn, kind, id)` 는 화면이 열 때(첨부·옛 리포트는 `lazy` 라 이때 처음, 끊김 동안은 기다리지 않고 거짓). 받은 바이트는 줄의 sha 와 머리 `X-Report-Sha256`·`X-File-Sha256` 에 대조해 다르면 쓰지 않고 `bad`. 리포트에 묶음(`bundle_files>0`)이 있으면 본문 뒤에 `GET /reports/<rid>/bundle` tar 도 받아 서버 올리기와 같은 검사(`issue_report.unpack_bundle` — `unpack_upload` 와 한 벌)로 `bundle_dir` 에 푼다(판 5 결함 2). 묶음이 실패해도 본문은 남는다 — 끊김은 줄을 `wait` 로 두고, 검사 거절·받을 수 없는 응답은 `bad`, 디스크 쓰기 실패는 `wait`(다음 바퀴가 묶음만 다시 받는다), 알림은 리포트마다 한 번(`team_bundle:<rid>` dedup). **넣기가 실패한 페이지는 되돌리고 끊김 표시와 `team` 알림 한 건(같은 커서 30일 dedup)** — `mark_down` 이라 다시 시도는 끊김 미루기(5…300초)를 따르고 `/team` 이 10분 뒤 경고 색이 된다. 같은 커서의 재실패는 `team.pull_fail` 이 알림을 부르지 않게 막고(원장에 dedup 행이 쌓이지 않게), 넣은 페이지가 그 표지를 지운다(이월 결함 2, 판 D). 서버에는 `GET` 만 낸다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.7 |
| `teampromote.py` | **팀으로 올리기**(이슈 #2294 판 C 3.6, 작업 6d 의 몸통) — 개인 번호 이슈를 서버의 새 팀 이슈로 올리고 옛 번호를 안내 행으로 봉한다(`migrate.seal_one`, `sealed_link` 가 로컬 경로 `/issues/<새 번호>` 를 돌려준다). 차례(`promote`)는 `team_pending` 의 같은 `op_id`·같은 바이트로 만들기(처음 요청이 닿았으면 서버가 `replayed`) → 만들기 본문 뒤로 바뀐 칸 고치기 한 번(`_send_edits_since`) → 로그 → 결정(+답·상태) → 리포트 → 첨부 → 할 일의 「했다」 → 팀 레포 커밋. 기록 한 행마다 `op_id` = `<pc>-p<옛 번호>-<표>-<옛 행 id>` 라 끊겨도(`TeamPromoteBroken`) 다시 부르면 이어진다(`state='promoting'`, 받은 새 번호는 `new_id`). 옛 → 새는 대응표(`log`·`decision`·`report`·`file`·`todo`). 자동 올리기 둘 — `auto_pending`(스레드 바퀴마다 다섯 건까지, 팀 조건이 사라지면 줄을 지우되 서버에 새 팀 이슈를 이미 만든 줄(`new_id`)은 마저 올리고(판 5 결함 5), 사람 확인이 없는 줄은 산 세션이 묶였으면 건너뛰고 `confirmed` 표시가 선 줄은 기다리지 않는다)과 `promote_now`(팀 조건 인박스 조각을 띄우기 직전, `inbox.handle_launch`). 끊김·5xx·거절은 줄을 `wait` 로 두고, 영구 4xx·응답 꼴 틀림·옛 본문 파일 없음은 `held`(오류 글)로 막고 `team` 알림 한 건. 조각이 이슈가 될 때 줄을 넣는 것은 `teamsync.on_idea_promoted`(`tracker.promote` 뒤, `promoted_from` 을 싣는다). 사람 확인 입구(작업 7)는 `refusal`(합류 → 번호대 → 팀 조건 → 확인 → 세션 출처 차례, 빈 값이면 통과 — 산 세션은 거절 까닭이 아니다, 이슈 #20080)과 카드 재료 `preview`·`offer` 이고(미리 보기는 상세 첫 그림이 아니라 카드 조각 `GET /issues/<id>/promotecard` 만 셈한다 — 판 5 결함 7), 부르는 곳은 콘솔의 `POST /issues/<id>/promote`(`issues.handle_promote` — 이슈 상세 카드와 `bin/issue promote --yes` 가 같이 쓴다) 하나다. `promote_now` 는 이미 봉한 이슈면 그 새 번호를 돌려준다. **산 세션이 있어도 올린다(이슈 #20080)** — 사람이 한 번 확인하면(카드, 또는 세션이 `bin/issue-promote-ask` 로 올린 결정에 사람이 화면에서 고른 「올린다」 — `promote_ask` 로컬 표가 올리기 결정을 가르고 `promote_on_answer` 가 `tracker._src_now()` 의 web·세션 없음·`user`·보기 0 일 때만 확인으로 친다) 올린 직후 옛 번호의 산 세션·마지막 발사분 행을 새 번호에 복사하고(`rebind_after_promote`, `origin='promote'` — `launch` 가 아니다) 잠금 밖에서 소켓으로 새 번호 안내를 넣는다(`announce_live`, 안내 글은 `NEW_NUMBER_NOTE`). 끊기면 줄에 `confirmed` 표시를 남겨 동기화 바퀴가 산 세션을 기다리지 않고 잇는다. 옛 번호로 친 CLI 쓰기는 `sealfwd.py` 가 새 번호로 넘기고, 브랜치 커밋의 옛 접두는 `commitfix.py`(`bin/commit-renumber <옛> <새>`)가 고치며 `merge_queue.handle_request_api` 가 팀 레포에서 `promoted_from` 이 옛 번호를 가리키는데 접두가 남은 브랜치의 등록을 400 으로 막는다. **세션은 묻지 않고 올린다**(이슈 #20092): 세션의 `issue-promote-ask` 는 site 설정 `[team] promote_without_asking`(빼면 켬, `auto_on`)이 켜져 있고 올라갈 것 전부(미리 보기 자리에 리포트 본문·첨부 내용까지, `secret_count`)에 비밀값(scrub 패턴과 이 머신의 실제 값 `secret:value`)이 안 걸렸으면 결정 없이 그 자리에서 올리고(`auto_check` → `promote_auto`, 옛 번호에 「묻지 않고 올린다」 로그와 걸린 수) `promoted #옛 → #새` 와 `commit-renumber`·`merge-request` 두 명령을 낸다. 끊기면 줄에 `confirmed='auto'` 를 적어 바퀴가 이어 올리고 CLI 는 503 으로 「새 번호 알림을 기다려라」를 찍는다. 설정이 꺼졌거나 비밀값이 걸리거나 16MiB 를 넘어 다 못 훑은 파일이 있으면 지금처럼 결정을 올린다(까닭이 배경 첫 줄). 막힌 줄(`held`)에는 결정도 올리지 않는다(사람이 카드에서). 팀 규칙 1에 이 예외가 적혀 있다. 홈 경로·사용자 이름·고객사 이름은 거의 모든 개발 이슈에 걸려 막지 않는다(결정 20092.1). | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.6 |
| `sealfwd.py` | **봉한 옛 번호로 친 CLI 쓰기 넘기기**(이슈 #20080)다. 팀으로 올려 봉한 개인 번호(`migrate_map` kind `seal`, `url` 이 이 콘솔의 `/issues/<새 번호>`)로 CLI 출처(`X-Watchdog-Src: cli:<이름>`) `POST /issues/<옛>/<뒤>` 가 오면 `console.Handler._forward_sealed` 가 `self.path` 를 새 번호로 갈아 끼우고, `end_headers` 가 응답 머리 `X-Watchdog-Forwarded: <옛>><새>` 를 싣는다. `/issues/<n>` 자체·GET·화면 폼(`web`)은 넘기지 않는다. CLI 는 `config.cli_request` 안의 `cli_forward_note` 가 stderr 에 안내 한 줄을 찍는다. 302 를 따라가는 CLI(`urlopen`)는 머리를 잃으므로 넘긴 요청의 리다이렉트 `Location`(콘솔 앱 경로)에 `fwd=<옛>-<새>` 를 잇고(`send_header` 의 `_forward_location` 한 자리) `cli_request` 가 최종 주소의 그 표식으로 같은 안내를 한 번 찍는다. | `specs/2026-12-08-promote-live-20080-design.md` |
| `commitfix.py` | **옛 번호 커밋 접두 고치기**(이슈 #20080)다. 팀으로 올린 이슈의 브랜치에 남은 `[#옛 번호]` 접두를 새 번호로 바꾼다. `renumber_subject` 는 제목 머리 접두(`commits.ISSUE_PREFIX_RE` 가 맞춘 자리) 안의 정확히 옛 번호인 `#옛` 만 바꾸고(꼬리·다른 번호·`Revert` 따옴표 안은 그대로), `stale_commits` 는 `<base>..<branch>` 의 옛 접두 커밋을 세며, `renumber` 는 작업 트리가 깨끗할 때만 `git filter-branch --msg-filter`(자기 자신 `--msg-filter` 모드를 부른다)로 다시 쓰고 `refs/original/` 백업 ref 를 지운다(트리 그대로, 커밋 id 만 바뀐다). 부르는 곳은 `bin/commit-renumber <옛> <새> [--base <ref>]`(기준은 등록 머지 저장소에서 찾는다)와 `merge_queue.handle_request_api` 의 팀 레포 문턱(`_stale_prefix_refusal`) 둘이다. | `specs/2026-12-08-promote-live-20080-design.md` |
| `team_page.py` | **`/team` 팀 동기화 상태 화면**(이슈 #2294 판 C 3.10) — `render(conn, token=, msg=)` 가 `teamsync.status` 한 벌을 그린다(상태 알약과 무엇을 하라는지 한 줄, 서버·나·세대·순번과 커서·마지막 받기와 보내기·보낼 것·남은 팀 이슈 번호, 막힌 줄·올라갈 차례·부딪힘·서버에 없는 팀 기록). 읽기만 하고 망을 부르지 않는다. `handle_post(action, form)` 은 `POST /team/held` 의 단추 넷 — `retry`·`drop`(`teampush.retry`·`drop_and_refetch`)·`raise`(올리기가 막힌 `team_pending` 줄을 `wait` 로)·`sync`(`teamsync.request_sync`). 콘솔만 싣는다. | [`console-screens.md`](console-screens.md) 「`/team` 팀 동기화 상태와 팀·담당 표지」 |
| `relayproto.py` | **사외 길 중계의 공용 부품**(이슈 #2294 판 F)이다. 서버(`server/relay.py`)와 콘솔(`relay_client.py`)이 한 벌을 나눠 쓰고 `console`·`issues`·`ui`·`codeview`·`plugin_registry` 를 싣지 않는다(`tests/test_server_boundary.py`·`test_layer_boundary.py`). RFC 6455 의 일부만 짓는다 — 핸드셰이크 `Sec-WebSocket-Accept`, 이진 프레임, 클라이언트 쪽 가림, ping·pong·close(확장·조각 메시지 없음). 중계 프레임은 `[종류 1바이트][스트림 4바이트][내용 ≤64 KiB]`(1 `REQ`·2 `REQ_BODY`·3 `REQ_END`·4 `RESP_HEAD`·5 `RESP_BODY`·6 `RESP_END`·7 `CANCEL`·8 `WINDOW`, 넘으면 close 1009). 흐름 조절은 스트림마다 방향마다 창 512 KiB 이고 써 넘긴 바이트 256 KiB 마다 `WINDOW` 를 보낸다(`Credit`·`Acker`). `REQ` 는 HMAC-SHA256 으로 서명한다(`sign`, 시각 없이 스트림 번호 증가로 되풀이를 막는다). 브라우저 머리 가운데 `Cookie`·`Authorization`·`X-Forwarded-*`·`X-Real-IP` 같은 것은 `request_headers` 가 지우고 응답에서도 `Set-Cookie` 같은 머리를 지운다(`REQ_DROP`·`RESP_DROP`). 넘길 수 있는 요청줄·머리·본문 길이의 꼴(`req_clean`·`body_len`)은 서버가 넘기기 전에, 콘솔이 받은 뒤에 같은 함수로 잰다 — 서버가 더 넓게 넘기면 콘솔의 거절 셈(세 번이면 연결을 닫는다)으로 손님이 주인의 연결을 끊는다(이슈 #20059 판 4). 시험 `tests/test_relayproto.py`. | [`deploy.md`](deploy.md) 「사외 길」, `specs/2026-12-03-team-shape-pan-f-outside-path.md` 3.2·3.4·3.5 |
| `isolate.py` | **격리 머리 한 벌**(이슈 #20059 판 1)이다. `csp(front)` 는 `allow-same-origin` 없는 sandbox 와 표가 든 바깥 앞부분만 여는 `connect-src`·`frame-src`·`form-action` 을, `cors_headers(names)` 는 `Access-Control-Allow-Origin: *` 와 응답 머리 이름 전부의 공개 목록을 낸다. 사외 `/screen/`(콘솔 `screen_response`)이 쓰고 판 2 의 `/show/` 도 쓴다. CORS 는 표로 온 사외 응답에만 붙는다(`console.Handler._send_bytes` — 표는 `tlsserve.relay_ticket` 이 `RelayAddr` 요청에서만 읽는다). 시험 `tests/test_isolate.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.1·4.2·4.5 |
| `showreg.py` | **`/show/` 등록 표**(이슈 #20059 판 2)다. 콘솔 DB 표 `show`(열쇠·종류·대상·작업 폴더·이름·이슈·세션·만든 때·마지막으로 연 때, 포트 행의 첫 경로 `sub`)를 읽고 쓴다. `register` 는 폴더·파일이면 허용 자리(등록된 저장소와 워크트리, `JOBS_ROOT` 아래 하위 폴더와 `JOBS_ARCHIVE_ROOT`, `PROOF_ROOT`, 리포트 서빙 자리 `SERVED_ROOT`)만 받고 저장소·잡 폴더 뿌리는 거절한다. `http(s)://` 면 `check_port` 가 이 머신(풀린 주소가 **모두** 이 머신 것일 때만 — 프록시는 검사한 그 IP 로만 잇는다)·거절 포트(관제소·사본 콘솔·팀 포털·code-server·터미널)·내 계정 프로세스·`/proc` 에서 읽은 작업 폴더·관제소 탐침을 차례로 본다. 열 때마다 `check_live` 가 대상이 살아 있나(`down`·`moved`·`gone`·`far`)를 보고 결과는 열쇠마다 10초 캐시(`check_live_cached`, 문서 요청은 `fresh=True`). 열쇠는 `secrets.token_hex(16)`, 같은 대상이면 있던 열쇠, 30일 안 연 행은 `purge`. `handle_api` 가 `POST /api/show/<register|list|off>`(콘솔 `_post_api_show`)를 받는다. `first_sub`·`app_path`·`public_url` 이 첫 경로까지 이은 주소를 짓고(경로를 안 주면(None) 행이 기억한 `sub`, 빈 글이면 뿌리 — 등록 응답은 방금 준 경로 그대로다. 앞부분을 벗어나는 경로는 뿌리로 바꾼다), `share_url` 은 팀 서버 포털의 확인 화면 주소(`<[team] url>/share?key=&path=&name=`)를 짓는다(판 4). 포털의 꼴 검사(`server/share.py` `check_target`)를 늘 지나는 값만 낸다 — 못 지나는 첫 경로면 포트는 뿌리로, 파일은 빈 값이다. 팀 서버가 없어도 빈 값이다. `find_target` 은 대상 글자로 행을 찾고(`/offsite/` 안내 화면), `card_refusals` 는 결정 카드 글 속 이 머신 포트 주소를 등록해 보고 못 연 것을 까닭과 함께 낸다(`issues._cli_decision_refusal` 의 CLI 결정 검사, 판 3). 둘 다 행이 있어도 `check_live` 가 빈 값일 때만 그 행을 쓴다 — 꺼졌거나 다른 폴더가 물려받은 포트는 다시 등록할 몫이다. 시험 `tests/test_showreg.py`·`tests/test_show_cli.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 · `docs/console-screens.md` 「세션이 보여 주는 것」 절 |
| `showpage.py` | **「보여 주는 화면」 `/show`**(이슈 #20059 판 4)다. `render_page` 가 등록한 것을 한 줄씩 그린다 — 이름(새 탭으로 연다), 종류, 이슈, 등록한 때, 마지막으로 연 때, 「팀에 보여 주기」(`showreg.share_url`, 팀 서버가 없거나 포털이 받지 않는 파일 이름이면 안 선다), 「끄기」. `handle_off` 는 `POST /show`(폼 토큰, 칸 `key`, 303)의 몸통이다. 여기서 남에게 켜지는 것은 없다 — 공유는 사람이 포털에서 「허용」을 눌러야 켜진다. 정확 경로만 받고(`/show/` 아래는 `showroute`), 손님은 `console.Handler._guest_refused` 가 먼저 404 로 끊는다. 입구는 메뉴 「도구 모두」의 「세션」 옆(`ui.DRAWER_EXTRA`)이다. 시험 `tests/test_showpage.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.7 |
| `showroute.py` | **콘솔 `/show/<열쇠>/…` 라우트**(이슈 #20059 판 2)다. `split` 이 열쇠(`showreg.KEY_RE` 꼴만)와 나머지를 가르고 `front` 가 표가 든 바깥 앞부분(사외)·`Host` 꼴(사내)을 짓는다. 폴더·파일은 콘솔이 직접 읽어 내고(`fileview.resolve_under`, 비밀 이름·심링크·`.git` 404, 정적 웹 형식과 mp4 구간 응답), 포트는 사내면 그 서버로 302, 표 사외면 `showproxy.forward` 로 넘긴다. **모든 응답이 `isolate.csp(front)` 를 단다**(200·302·404·413·502·JSON 포함 — 빠지면 `console.Handler._send_bytes` 가 표 응답을 글 없는 404 로 접는다). 대상이 죽었으면 문서 요청에는 이슈 링크가 든 502 화면(`fail_page`), 딸린 파일에는 짧은 502. 손님(`tlsserve.relay_guest`, 판 4)에게는 까닭 한 줄만 낸다 — 손님에게 열린 콘솔 주소는 이 라우트뿐이고 그 밖은 `console.Handler._guest_refused` 가 먼저 404 로 끊는다. `POST` 는 중계로 왔고 표가 있는 요청만(본문 32 MiB, 보기 공유의 `POST` 는 팀 서버가 막는다). 시험 `tests/test_showroute.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 |
| `showproxy.py` | **사외 서버 대리**(이슈 #20059 판 2)다. 등록한 이 머신 서버를 콘솔이 대신 물어 준다. 쿠키는 브라우저에 안 보내고 (열쇠, 보는 사람 `X-Watchdog-Relay-Viewer`) 마다 콘솔 메모리 `Jar` 에 두며 12시간 안 쓰면 사라진다. 이름과 값이 4096바이트를 넘는 쿠키는 받지 않는다. 쿠키 글자는 윗 서버가 준 것도 문서가 쓴 것도 바이트 꼴 하나(`_wire`)로 쥔다 — 문서가 쓴 한글은 UTF-8 로 가고, 서버가 준 한글은 받은 바이트 그대로 돌아간다(이슈 #20127). 주인과 손님은 자리가 따로고, 손님 자리는 등록 하나에 64개까지(넘으면 쿠키와 저장소가 빈 손님 자리, 상태만 든 자리, 앱에 `POST` 한 자리 차례로, 같으면 오래 안 쓴 것부터 버린다), 저장소 한 칸에 열쇠 2000개까지다(판 4). 손님 몫으로 함께 여는 윗 서버 연결은 콘솔 전체에 48개까지고(`GUEST_UPSTREAMS_MAX`, 넘으면 503), 손님이 떠나면 1초 남짓에 그 윗 연결을 끊는다. 주인 몫은 세지도 끊지도 않는다. HTML·CSS 의 절대 주소와 `Location` 을 표가 든 앞부분으로 바꾸고(`rewrite_html`·`rewrite_css`·`rewrite_location`) HTML 에는 `web/showshim.js` 를 인라인으로 넣는다(`inject_shim` — 앞쪽 charset 메타가 있으면 그 뒤). 대역 스크립트가 `POST …/__show/state` 로 보낸 저장소·쿠키 바뀜은 열쇠별로 `{set, del}` 로 받아 합친다(영역마다 1 MiB 상한). `X-Show-Method` 로 온 `POST` 는 원래 메서드로 되돌려 윗 서버에 보내고, SSE 는 받는 대로 흘리며, 윗 서버에는 검사한 IP 로만 잇는다(DNS 재바인딩 방지). 문서는 `no-store`·조건부 머리 제거, 문서 아닌 파일은 `cache_header` 가 주인에게만 `private, max-age`(최대 12시간). 시험 `tests/test_showproxy.py`(시험 앱 `tests/showapp.py`). | `specs/2026-12-08-show-links-20059-design.md` 4.6 |
| `web/showshim.js` | **격리 문서 안의 대역 스크립트**(이슈 #20059 판 2)다. `window.__SHOW__`(서버가 처음 값과 앞부분을 실어 준다)가 있을 때만 일한다. `localStorage`·`sessionStorage`·`document.cookie` 를 흉내 내고 바뀐 값을 700ms 묶어 `fetch`, 떠날 때(`beforeunload`·`pagehide`)는 비콘으로 보낸다. `fetch`·`XMLHttpRequest`·`EventSource`·`src`/`href`/`action`·`innerHTML`·`window.open` 의 절대 주소를 앞부분으로 바꾸고, `GET`·`POST` 밖 메서드는 `POST` + `X-Show-Method` 로 바꾼다. 최상위 폼 `POST` 는 가로채 `fetch` 로 보낸다(격리 문서의 폼 `POST` 는 쿠키 없이 가서 로그인 302 를 받는다). 대본에 `</script` 가 들어가면 인라인이 깨지므로 시험이 지킨다. 시험 `tests/test_showshim_js.py`(Playwright, 없으면 건너뜀). | `specs/2026-12-08-show-links-20059-design.md` 4.6 |
| `bin/show` | **`watchdog show` 세션 CLI**(이슈 #20059 판 2)다. `watchdog show <폴더·파일·http(s):// 주소> [--issue N] [--title T]` 는 등록하고 관제소 주소 한 줄만 stdout 에 낸다(같은 대상이면 같은 열쇠, stderr 에 알림). `--share` 는 둘째 줄에 포털 확인 화면 주소를 더 낸다(판 4 — 켜는 것은 그 화면의 사람이다. 팀 서버가 없거나 포털이 받지 않는 파일 이름이면 첫 줄만, 종료 코드 0). 준 경로를 관제소 주소로 낼 수 없어(`..`·`%2F`·역슬래시) 뿌리로 바꿨으면 stderr 에 한 줄 알린다(종료 코드 0). `--list`·`--off <열쇠>`. HTTP 로만 쓰고 DB 를 열지 않는다(`tests/test_session_cli_db.py`). `diff-report/serve` 도 이것으로 리포트를 등록해 끝 줄에 `관제소: <주소>` 를 더한다(실패하면 그 줄만 빠진다, `tests/test_diff_report_home.py`). 시험 `tests/test_show_cli.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 |
| `relay_client.py` | **사외 길 콘솔 쪽**(이슈 #2294 판 F)이다. 콘솔(이 프로세스)이 `[team] url` 의 `/relay/v1/connect` 로 **먼저 나가** 웹소켓 하나를 열고(listen·bind 0, `tests/test_relay_client.py::test_no_bind_or_listen`), 서버가 보낸 브라우저 요청(`REQ`)을 같은 프로세스 안에서 `tlsserve.Server.serve_inproc` 로 콘솔 `Handler` 에 넣어 응답을 `RESP_*` 로 되돌린다(소켓쌍 하나, 요청줄·머리·본문을 쓰고 응답은 `read1(65536)` 로 읽히는 대로). `relay-client` 데몬 스레드는 스위치(콘솔 `setting` 의 `relay.enabled`·`relay.owner_login` — `defaults.SPECS` 밖)를 5초 주기(산 연결 동안은 감시 스레드 2초)로 읽는다. `REQ` 는 `verify_req`(서명·주인·스트림 번호 증가·요청줄·스위치)를 지난 것만 넣고 틀리면 그 스트림만 `CANCEL`, 한 연결에서 세 번이면 연결을 닫는다. 스위치를 끄면 받던 요청(사외 화면의 끄기 POST 자신 포함)을 `OFF_DRAIN_SEC`(5초)까지 마치고 닫고, 그 사이 새 요청은 `CANCEL off` 로 거절한다(이슈 #20014 — 곧바로 닫던 때는 끄기 답이 502 였다). 응답을 쓰다 받는 쪽이 떠나면(사외 길 긴 대기 중 화면 이동·탭 가림) 콘솔은 500·traceback 대신 `ops.log` 에 `-> 499` 한 줄로 닫는다(`console.ClientGone` — 머리만 쓰는 302 도 `Handler.end_headers` 가 같은 이름을 붙인다, 이슈 #20067). 상태 `off`·`connecting`·`up`·`down`·`taken`·`waiting_grant`·`token_refused`·`upgrade`·`unsupported`(`status()`), 다시 잇기 간격은 순수 함수 `next_delay`(응답 코드별 기다림: 401 멈춤·409 300초·403 `relay_off` 600초·403 `relay_not_allowed` 30초·426 멈춤·404 600초, 그 밖은 1·2·4·…·60초 ±20%, 연달아 10번 실패면 300초). 콘솔 쪽 쓰는 길: `/relay/on`(확인 화면 → `confirm=1` 이면 서버 `/me` 아이디와 대조해 켠다, 중계로 온 요청은 403)·`/relay/off`·`/relay/status`(헤더 토큰)와 설정 화면의 「사외 길」 칸(`settings_page.relay_state`). 알림 링크는 설정 `relay.links=outside` 일 때 `notify` 가 주소를 사외 주소로 바꾼다(`notify._outside_pair` — `relay_client` 는 함수 안에서 늦게 싣는다). 연결마다 서버 주소의 `scheme://netloc` 을 `link.origin` 에 두고 요청마다 `RelayAddr.origin` 으로 넘긴다 — 콘솔이 응답 속 관제소 절대 주소를 사외 절대 주소로 바꿀 때 쓴다. 시험 `tests/test_relay_client.py`·`test_relay_switch.py`·`test_notify_relay_links.py`, 끝에서 끝 `tests/live/relay-e2e.sh`·`relay-nginx-e2e.sh`(걸음 `relay_e2e_steps.py`). | [`deploy.md`](deploy.md) 「사외 길」, [`install-app.md`](install-app.md) 「사외 길로 폰에 깔기」 |
| `server/` | **팀 서버 모듈**(이슈 #2294 판 B) — 콘솔이 아니다. `app.py`(라우트 표·`raw=True` 행·접두·`/c/`·`/relay/` 404·판 머리 `X-Watchdog-Server-Version`·서버 판 짝 `version_pair()`), `db.py`(`DeferCommit`·`tx()`·세대·일곱 표 상한 검사·`init`), `schema.py`(서버 표 다섯), `relay.py`(**사외 길 중계 허브**, 판 F — 아래 `relay_client.py` 행의 서버 쪽. 연결 받기 `connect`(웹소켓 101, 차례는 서버 스위치 403 `relay_off` → 401 → 포털 허용 없음 403 `relay_not_allowed` → 콘솔 판 426 → 꼴 400 → 다른 토큰이 쥠 409 `relay_taken`), 사람 한 명에 연결 하나 `HUB`·동시 스트림 32, 훅 `on_token_revoked`·`on_person_off`·`on_logout`·`on_setting_saved`(커밋 뒤), 문지기 `gate`(`/c/<아이디>/` — 스위치 꺼짐 404 → 공개 아이콘 → 아이디 대문자 308 → 로그인 → 남의 아이디 404(공유받은 `/show/<열쇠>/` 를 여는 최상위 이동만 손님 표로 302) → 같은 출처 `fetch_ok` 403 → 연결 없음 503 → 콘솔이 안 받을 꼴 400·413), 로그인 없는 링크 `open_link`(`/s/<공유 열쇠>/`), 공유 켜고 끄기 `start_share`·`end_share`(커밋 뒤 표와 열린 요청을 끊는다), 허용 `grant`·`revoke_grant`, `relay.log`(쿼리 없음)). 서버 DB 표 `relay_grant`, `relayticket.py`(격리 경로를 여는 표의 장부 — 메모리뿐, 손님 표는 공유 번호를 든다), `conf.py`(서버 자리·주소 기본 — 포트 8098, 쿠키 `Secure`), `webauth.py`(포털 쿠키 세션·GitHub 로그인·`safe_next`·`session_user` — `auth.py` 에서 옮겼다, 가짜 로그인 검사 `fake_problem`), `people_srv.py`(사람 목록·넣기·이름 고치기·끄고 켜기·관리자 정하기·잘못 넣은 사람 지우기(`delete_blockers` 가 비어야 — 로그인·연결 토큰·쓴 기록·그 아이디를 가리키는 이슈·결정·할 일이 없을 때, 이슈 #20104. 일지 `person` `delete` 는 `disabled` 1 을 실어 옛 콘솔에선 꺼진 사람으로 남는다) — 마지막 켜진 사람과 마지막 관리자 보호, 관리 화면 넷을 가르는 `can_admin`, 관리자가 없으면 켜진 사람 모두 참), `conntoken.py`(연결 토큰 `wdc_` 발급·조회·`token_hash`·폐기), `journal.py`(변경 일지 `team_change` 한 행 쓰기·묶음 `tx`·이슈 `sync_seq` 올리기·`changes_after` 페이지(한 묶음은 가르지 않는다)·2.3 행의 꼴), `api.py`(`/api/v1/` JSON 끝점 — Bearer 연결 토큰·`X-Watchdog-Epoch` 410·`op_id` 멱등(`op_seen`, 30일)·쓰기 한 번의 틀 `run_write`(일지 행이 없으면 되돌린다)·`me` 의 `ranges`·`version`·426 본문 `upgrade_required`), `version_gate.py`(판 문 — 콘솔 판 머리의 호환 번호가 서버 호환 − `team.version_lag` 아래이거나 꼴이 틀리면 426 `upgrade_required`, `api.endpoint` 가 인증 뒤·세대 검사 앞에 건다, `me`·`health` 는 밖. 포털 뿌리는 허용 최저 호환을, 사람 화면은 사람마다 가장 낮은 콘솔 판과 「갱신 필요」를 보인다), `blobs.py`(리포트·첨부 올리기와 내려받기 — `issue_report`·`issue_file` 의 저장 몫만 싣는다. HTML 날 본문 또는 `pack_upload` tar, 상한은 콘솔과 같은 8 MiB·8 MiB·200개·17 MiB·첨부 200 MiB(넘으면 413), 본문 sha256 을 메타와 내려받기 머리에, 할 일은 리포트와 같은 tx, 트랜잭션을 버리면 막 쓴 파일을 지운다), `portal.py`(관제소 포털 — 뿌리 `/` 와 여섯 화면 `/repos`·`/projects`·`/settings`·`/people`·`/token`·`/share`(공유 확인과 「보여 주는 중」 목록), 로그인 길 `/login`·`/auth/github/*`·`/logout`. 쿠키 세션이 없으면 GET 은 로그인으로, 폼은 CSRF `token` 칸이 없으면 403. 폼 하나 = 한 tx = 일지 한 행(`via` `web`, 토큰과 공유는 일지 없음). 화면 HTML 은 스스로 짓는다 — `ui` 를 싣지 않는다. 가짜 GitHub 로그인이 허락된 루프백 사본은 시작이 GitHub 대신 콜백으로 바로 간다), `share.py`(**미리보기 공유 장부**, 이슈 #20059 판 4 — 표 `relay_share`. 주인이 등록한 `/show/<열쇠>/` 하나를 한 사람·팀·로그인 없는 링크에 연다. `add`·`for_viewer`·`by_link`·`alive`·`list_for`·`remove`·`drop_person`·`touch`, 절 「`server/share.py`」), `settings.py`(팀 설정 표 넷 `team.label`·`team.version_lag`(0~20)·`team.console_keeper`(관제소 담당자 — 쓸 때 켜진 사람만, 빈 글은 정하지 않음)·`relay.enabled` — 값 검사, 기본값, `GET /api/v1/settings` 의 목록). 폐기·사람 끄기·로그아웃은 커밋 뒤 `relay` 훅을 부른다. 진입점 `bin/watchdog-server`, 유닛 틀 `server/systemd/`. 콘솔 모듈을 건너서도 import 하지 않는다(`tests/test_server_boundary.py`). | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `bin/watchdog-server` | **팀 서버 CLI**(이슈 #2294 판 B 3.1)다. `init`(스키마·세대·`[server.first_ids]`·씨앗 사람 끄기, 멱등)·`serve`·`status`(읽기 전용 연결)·`user add <아이디> [--admin]`·`user admin <아이디> [--off]`·`new-epoch`·`units [--out DIR | --install [--yes]]`. 맨 앞에서 `server.conf.env_defaults()` 로 서버 자리(`~/.watchdog-server/`)를 심고 나서 `tracker` 를 싣는다. | [`deploy.md`](deploy.md) 「서버 모듈」 |
| `bin/team` | **콘솔과 팀 서버의 연결**(이슈 #2294 판 B 2.5·판 C) — `watchdog team check`(몸통 `teamapi.check`, 합류했으면 끝에 `teamsync.recheck_now`)·`join`(`teamsync.join`)·`status`(`teamsync.status` 를 줄로)·`sync`(콘솔 `POST /team/sync`)·`held [retry|drop <줄 번호>]`(`teampush.retry`·`drop_and_refetch`)·`leave [--purge [--drop-unsent] --yes]`(`teamsync.leave`, `--purge` 는 `--yes` 없이는 미리 보기). `check`·`sync` 밖은 관제소 DB 를 직접 열고, 합류 판정(`teamrange.joined`)이 먼저라 합류 안 한 DB 에서는 `teamsync` 를 싣지 않는다(`join` 빼고). 0 됐다 · 1 고칠 것이 있다(또는 바꾸지 않았다) · 2 인자 오류 · 3 팀 서버에 닿지 못했다(`check`·`join`·`held drop` 이 실패로 끝났고 마지막 `teamapi.call` 이 못 닿았거나 망 예외를 냈다 — 그 명령의 줄 대신 `팀 서버에 닿지 못했다(<주소>): <까닭> — <고칠 것>` 한 줄, 판 5 결함 6)다. 못 닿음은 `main` 이 이 프로세스 안에서만 `teamapi.call` 을 지켜보는 감싸개로 가르고 끝나면 되돌린다. | `teamapi.py`·`teamsync.py` 행 |
| `bin/relay` | **사외 길 상태 읽기·끄기 CLI**(이슈 #2294 판 F)다. `watchdog relay status`(콘솔 `GET /relay/status` — 상태·주인·사외 주소·까닭을 한 줄로)·`watchdog relay off`(콘솔 `POST /relay/off`, 스위치 `relay.enabled=0`). **`on` 은 없다** — 서버가 사외 요청을 평문으로 보게 되는 일이라 켜기는 사내 설정 화면의 확인 화면에서만 한다. 토큰은 `WATCHDOG_TOKEN` 또는 `~/.watchdog/token`, 요청은 `config.cli_request("relay", …)`(출처 머리 그물 `tests/test_cli_src_headers.py`). 종료코드 0 성공·1 콘솔이 거절·2 콘솔에 못 닿음·인자 오류. 인계 이어달리기의 `relay-guard` 와 다른 것이다(`GLOSSARY.md` 「사외 길」). | [`deploy.md`](deploy.md) 「사외 길」 |
| `issues.py` | 이슈 목록(`/issues?view=list`, 필터가 붙은 `/issues?…` — 목록 몸통 조각 `frag=rows`)과 상세 렌더, 폼 처리다. 맨 `/issues`(와 `q` 하나뿐인 `/issues?q=`)는 작업 흐름(`flow_view.py`)이다(이슈 #1082·#2344). 저장 뒤 행선지는 **누른 버튼**이 정한다(`stay` → `detail_loc`). `_mark_doing` 이 결정 재개 표식(`wait:decision`, 이슈 #580)을 뗀다. 이슈 조정자 호출은 떼지 않는다(`keep_decision_mark`, 이슈 #841). `WAIT_TAGS` 는 이제 넷이다. `wait:push`, `wait:merge`, `wait:decision`, `wait:slot`(판 밖 발사 대기, 이슈 #768)이다. | `issues.py` 절 |
| `requirement.py` | **요건 줄**(이슈 #1556)이다. 요건은 `issue.is_req=1` 인 이슈이고, 거기 달린 이슈는 `req_id` 가 그 번호다(받는 사람은 `recipient`, 메일 접수의 Gmail 스레드는 `mail_thread` 칸). 이 모듈이 새 이슈를 어느 요건에 달지 정하고(`resolve_new` — `--req` 인자, 부모 승계, 세션이 묶인 이슈의 요건, 묶이지 않은 세션의 거절, `req_of_thread` 의 메일 스레드 승계), 이미 있는 이슈를 올리고 내리고 달고 떼고 고치고(`promote`·`demote`·`attach`·`detach`·`set_fields`), 읽는다(`digest` 는 요건 하나를 평문 한 장으로, `context` 는 달린 이슈의 세션이 알아야 할 맥락). 오래 열린 게 정상인 요건은 열린 이슈를 훑는 곳(정체 경고, 판정 큐, 위임 큐와 승인 발사, 이슈 정리자 후보, 재고 결정, wait 재개, 「끝나면 →」 이어발사)에서 빠진다. 목록, 검색, 개수에는 그대로 나온다. 모든 조작은 이슈 로그에 `[요건] …` 한 줄을 남긴다. 화면 폼(`issues.handle_req`)과 CLI(`bin/issue-req`·`bin/req-digest`)가 같은 함수를 부른다. 받는 사람 점검 결과 파일(`CHECK_FILE` = `recipient-check.json`)의 형식 판정(`check_result`)과 그 요건 리포트의 최신 커밋(`last_commit`)도 여기 있다 — 리포트 업로드 관문(`issue_report_view.requirement_gate`)이 쓴다. 점검 결과는 이슈 첨부(`CHECK_FILE`, 설명 「받는 사람 점검 · 합격선 전/뒤」)로 남고(이슈 #1975, `POST /issues/<id>/req-check` → `issues.handle_req_check_api` 가 요건에 `[받는 사람 점검] …` 한 줄도 남긴다), 그 기록 수와 옛 절차의 묶음 점검 수가 회차(`check_rounds`)다. `context` 의 `answered` 는 그 요건에서 앞서 답한 점검 물음(점검을 담은 결정의 답, `결정 안 올림`·`그대로 둠` 로그) 최근 40줄이다. | 없음 |
| `req_card.py` | **요건 카드**(이슈 #1556, 시안 r2 `specs/2026-11-08-requirement-card-mockups/decisions.md`)다. `requirement.card_data` 재료로 이슈 상세 사이드 열 맨 위의 요건 카드(요청자·받는 사람, 받는 사람 물음, 달린 이슈, 회차, 경과 한눈에 보기, 요건 내리기), 달린 이슈 카드(요건 해제·요건 변경), 지정 제안 줄, 계보 카드 입구, 머리 표지 줄(`.id-marks`) 「요건」 칩을 그린다. 조작 폼은 모두 `POST /issues/<id>/req` 로 가고 JS 없이 PRG 로 돈다(`?rq=<코드>#req` → `toast_text` 한 줄). `web/req_card.js` 가 있으면 `fmt=json` 으로 가로채 셸 되돌리기 알림(`web/next.js` 의 `nxToast`, 10초)을 단다. | `requirement.py` 행 |
| `pan_ledger.py` | **판 장부**(이슈 #1779)다. 트랙 하나가 이슈 하나이고, 이슈 본문 이정표 구획(`<!-- 이정표:시작 -->`)에 `### 판 k/N — 제목` 블록이 하나라도 있으면 그 구획이 판 장부다. 블록마다 `상태:` 줄 하나가 그 판의 상태(진행, `기다림 YYYY-MM-DD — 조건`, `끝남 <sha>`, `안 함 <이슈>.<순번>`, 없으면 손대지 않음, 못 읽으면 「?」)다. 위쪽은 순수 층이고 아래쪽은 conn 을 받는 층이다. 순수 층은 장부 읽기(`parse_ledger` — 0열 표지만, 펜스 안 줄은 표지·머리·상태 줄로 읽지 않는다), 상태 줄 문법(`parse_status`·`format_status`), 한 줄 쓰기(`set_status` — 그 판의 상태 줄 한 줄만 바꾸고 나머지는 바이트 그대로), 장부를 다시 쓸 때 옛 상태 줄 옮기기(`carry_status`), 발사문 절(`prompt_block`)을 낸다. conn 층은 끝남·안 함의 근거 대조(`check_done` — 이 이슈의 착지 머지 sha 가 있어야 하고 한 sha 가 두 판을 못 덮는다, `check_skip` — 이 이슈의 `[판 안 함]` 결정에 사람이 「안 한다」로 답했어야 한다)와 상태 바꾸기(`apply`, `POST /issues/<id>/pan` 의 몸 — 바꿀 때마다 이슈 로그 `[판 장부] 판 k: 옛 → 새`), 옛 기다림 보류 판별(`wait_hold_is_ours` — 보류의 주인을 가르는 사건 가운데 가장 최근 것이 `pan_wait_block`. 이슈 #20018 뒤로는 그 사건을 쓰지 않고 예약은 `resv_on` 을 남긴다), 닫기 문지기(`close_gate` — `issues.handle_close_api` 가 `_registered_gate` 바로 뒤에 부른다. 끝남·안 함이 근거로 서지 않는 판이 하나라도 있으면 종료 유형과 상관없이 409, 상태 줄이 없고 쪼개기 자식(출처 `child`·`#<id> 쪼갬`)이 있는 옛 펼친 구획은 통과 — 인계 후속·`--parent` 자식은 풀어 주지 않는다)를 낸다. `issues` 를 import 하지 않는다(`issues` 가 이 모듈을 import 한다). | 없음 |
| `pan_check.py` | **판 장부 점검**(이슈 #1779 D7)이다. `remind.py` 의 둘째 절이 매일 08:30 마감 요약 다음에 부른다(마감이 0건이어도 돈다, 실패해도 종료 코드는 마감 절 규칙). `candidates(conn, now, live=, doc_texts=)` 가 항목 a~l(멈춘 트랙 · 깨우지 못한 기다림 · 오래된 `wait:merge` · 꺼진 push 재개 · 이틀 넘은 `hold:no-launch` · 백스톱 · 게이트 밖 길로 닫혔는데 판이 남음 · 결정 재개 대기 하루 넘게 · 문서엔 판 목록, 이슈엔 장부 없음 · 부모가 닫혔는데 세션이 한 번도 없는 자식 · 장부 이상 · 끊긴 꼬리)마다 `{id, title, why}` 를 고른다. l 은 `chain_state.kind_of` 가 `broken` 으로 가른 열린 이슈만 올리고(산 세션이 있거나 보관 중이면 빠진다), 이 모듈이 `chain_state` 를 `candidates` 안에서만 싣는다 — 「사슬 상태」 절. 문턱은 `STALL_DAYS`·`OLD_WAIT_DAYS`·`NO_LAUNCH_DAYS`·`CLOSED_SCAN_DAYS`(1·2·2·7일)다. 산 세션은 레지스트리(`sessguard.registry_rows`·`live_bound`)로 재고 못 읽으면 a 와 l 을 건너뛰고 그 사유를 각각 싣는다. i 는 이슈 커밋이 만진 설계서·계획서(`issue_docs.collect`, 발견 스캔 없음)를 저장소 기준 브랜치 끝(`git show <base>:<path>`)에서 읽는다. 옛 펼친 구획(상태 줄 없음 + 쪼개기 자식)은 `pan_ledger.close_gate` 와 같은 잣대로 a·g 에서 뺀다. 보관 중인 이슈는 어느 항목에도 올리지 않는다(`tracker.archive_visible`, 오늘은 받은 `now` 로 묶는다 — 이슈 #712). `digest` 는 항목마다 한 줄(`remind.MAX_TITLES` 건까지 번호·제목, 나머지는 개수), `run` 은 종류 `pan_check`(통지 밖 — 폰이 울린다)로 하루 한 번(dedup `pan_check:<오늘>`) 보낸다. 비면 보내지 않는다. 읽기만 한다 — 띄우거나 고치지 않는다. 세는 로그 머리(`[이어가기 백스톱]`·`[머지 재개] 같은 이슈 —`·`[push 재개 끔]`·`[결정 재개 대기] 남은 결정`)는 쓰는 쪽 글자의 사본이고 시험이 같은 값인지 잰다. f 의 사슬 백스톱 말(「폭주 백스톱」)은 자동 발사 결과 줄을 싣는 머리(`LAUNCH_MISS_HEADS` — `next_view.AUTO_MISS_HEADS` 와 같은 이슈 깨우기 두 머리)에서만 센다(`[잔여 본문]` 이 인용해도 울리지 않게). 알림 제목의 건수는 서로 다른 이슈 수다. | 없음 |
| `chain_state.py` | **이슈 사슬 상태 판정**(이슈 #1947)이다. 열린 이슈가 어느 갈래(결정 기다림·도는 중·머지 큐·선행 기다림·보관·보류·끊김·사건 예약·지난 예약·예약·닫을 차례·띄울 차례나 대기)에 있는지, 자동 재발사가 끊겼는지, 사슬의 꼬리가 누구인지, 다시 시작할 지점이 어디인지를 읽기만 해서 말한다. 이슈 하나는 `kind_of`, 사슬 하나는 `build`, 열린 사슬 목록은 `open_chains` 가 낸다. 화면(차례별·상태별·지금·이슈 상세 머리 줄과 계보 카드)·CLI·서버 API·아침 점검 l 이 모두 이 모듈 하나를 부른다. | 「사슬 상태」 절 |
| `reserve.py` | **예약 판정과 낱말**(이슈 #20018)이다. 판 장부에서 안 끝난 판이 모두 기다림이거나 이슈 행에 날짜가 적혀 있으면 예약이고 날짜·조건·지났는지·까닭을 낸다(`of`, 이슈 행만 보는 순수 함수는 `of_row`). 예약을 어디에 적을지도 여기서 정한다(`target_pan`). 「예약 12-13」·「지난 예약 11-27」·「뜨면 먼저: …」 글도 여기 하나다. 갈래는 `chain_state.kind_of` 가 정하니 이슈의 차례를 말하는 화면은 이 모듈로 예약인지 판단하지 않는다. 상태 낱말만 보이는 자리(찾기, 프로젝트, 요건, 일정, 주간 보고, 기록의 후속 줄, 요약 재료, 발사문)는 상태와 본문과 `resv_at` 만 읽는 `state_word`·`row_date` 를 쓴다. `issues`·`flow`·`batch` 를 싣지 않는다. | 「예약」 절 |
| `resvact.py` | **예약 걸기와 취소**(이슈 #20018 판 4)다. 사람은 화면에서 `book`·`cancel`, 세션의 날짜 인계는 장부 없는 이슈에서 `put` 을 지난다. 걸 수 없는 까닭(`blocked`·`cancel_blocked`)도 여기 하나라 단추와 창과 서버 거절이 같은 말을 한다. 검사와 쓰기가 쓰기 잠금 하나 안이고 거절하면 아무것도 안 남는다. `issues`·`batch` 를 싣지 않는다. | 「예약」 절 |
| `resv_view.py` | **예약 창**(이슈 #20018 판 4)이다. `GET /issues/<N>/resv` 의 화면과 조각, `POST /issues/<N>/resv` 의 폼 풀기를 맡는다. 무엇이 바뀌는지는 `diagnose.plan`, 쓰기는 `resvact` 이고 여기는 그리기만 한다. 같은 날 예약이 몇 건인지는 창을 열 때 한 번 센다. 깨우기에 동시 상한이 없어 몰린 날을 알고 고르게 하려는 것이다. | `console-screens.md` 「예약 창」 |
| `launchgate.py` | **자동 발사 문**(이슈 #20018)이다. 사람이 안 누른 발사가 이 이슈를 띄우면 안 되는 까닭 하나를 `block(conn, row, by=…)` 이 낸다(사람 보류, 보관, `hold:no-launch`, 열린 결정, 결정 차단, 미완 선행, 예약 차례). 길 `by` 마다 보는 까닭이 다르고(`queue`·`date`·`event`·`own`·`answer`·`hand`), 어느 자리가 어느 길인지는 `tracker.launch_queue` 주석이 센다. 고르는 쪽이 한 번, `issues._auto_launch` 가 발사 바로 앞에서 한 번 묻는다. 막힌 줄 `launch-held: <까닭>` 은 발사 실패가 아니라 로그도 알림도 안 남기고 실패로 세지 않는다. `issues`·`batch` 를 싣지 않는다. | 「사슬 상태」 절 |
| `diagnose.py` | **이슈 진단**(이슈 #20018)이다. 이슈 하나의 결론 두 문장, 근거 여섯 줄(판 장부, 이슈 상태, 산 세션, 열린 결정, 머지, 예약), 마지막 기록, 고치는 동작과 「누르면 바뀌는 것」을 `of(conn, row, ctx)` 가 낸다. 판정은 `next_view.launch_ctx` 가 실은 `chain_state.kind_of` 결과를 그대로 쓰고 읽기만 한다. 바뀌는 것의 글은 `tests/test_diagnose.py` 가 그 동작을 정말 한 뒤의 DB 와 견준다. 화면 쪽 노하우는 `console-screens.md` 「머리 줄을 펴면 나오는 진단」이다. | 「사슬 상태」 절 |
| `chain_cli.py` | `watchdog chain` 의 글 꼴(이슈 #1947)이다. `bin/chain` 이 서버 API 의 JSON 을 받아 이 모듈로 사슬 한 줄·목록 한 줄·「왜 · 막힌 줄 · 다시 · 인계」 블록을 만든다. 목록 한 줄의 재료(`head_item`·`chain_span`·`list_line`)는 이슈 화면 「사슬」 보기(`chain_view.py`, 이슈 #1956)도 함께 부른다. 끊김과 꼬리 같은 공용 낱말은 `chain_words` 에서 가져가 화면과 CLI 가 다른 말을 하지 않게 한다(판정 모듈 `chain_state` 는 싣지 않는다). | 「사슬 상태」 절 |
| `chain_words.py` | 사슬 상태의 공용 낱말(이슈 #1955) — 역할 낱말·세션 모름 줄·목록 정렬 순위·시각 글 꼴. `chain_state`(판정)와 `chain_cli`(CLI 글 꼴)가 함께 싣는다. 표준 라이브러리 밖을 싣지 않는다. | 「사슬 상태」 절 |
| `inbox.py` | **인박스 `/inbox`**(이슈 #354)다. 이슈 이전(以前)의 캡처 층이고, 조각(`issue.kind='idea'`)을 던지기, 기르기, 발사로 다룬다. 화면 마킹(이슈 #1120)의 마크와 마킹 묶음도 여기서 만든다(`handle_mark`, `mark_status`, `mark_preamble`). | [`console-screens.md`](console-screens.md) `/inbox` 절 |
| `web/inbox.js` | 인박스 조각 발사 폼 스크립트(이슈 #20028)다. 「바꾸기」에서 고른 저장소의 띄우기 줄(`template[data-ib-line]`)로 갈아 끼우고 잠긴 「띄우기」를 푼다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 |
| `teammarks.py` | **팀 포털 화면 마크 불러오기**(이슈 #2182)다. 143 빌드 서비스의 `GET /ledger/api/team-marks` 를 읽기 토큰으로 당겨 화면 경로마다 팀 마킹 묶음(`inbox.TEAM_MARK_TAG`) 밑의 마크 조각으로 만든다. 중복은 커서(`setting` 표 `team_marks.after`)와 출처(`source=team-mark:<번호>` 유일 색인) 두 겹으로 막는다. 팀 포털에서 이미 처리된 마크는 담지 않고, 승격한 이슈의 번호를 마크 되적기 API 로 마크에 적는다(이슈 #2184, 실패는 `team_marks.link_pending` 에 미뤄 다음 불러오기가 다시 적는다). | [`console-screens.md`](console-screens.md) `/inbox` 절 「팀 포털 마크 불러오기」 |
| `decisions.py` | **결정 대기함 `/decisions`**(이슈 #404)다. `[결정 필요]` 로그를 `issue_decision` 개체로 다뤄 이슈별로 묶어 답한다(옵션 버튼, 기본값, 자유 답변). 되돌림 구역은 사람이 안 고른 확정 후 7일이다. 기본 보기엔 한 줄 링크만 두고 행과 폼은 `?f=revert` 에만 있다(이슈 #570). 필터는 4종이다(`?f=` 열림, revert, expired, all).<br>최근 등록이 위다(이슈 #477 1항). 뒤집는 자리는 표시 한 곳이고, `tracker.decisions` 의 `ORDER BY issue_id, seq` 오름차순 계약은 그대로다. 만료 스윕, `_fold_carry_chains` 백필, CLI 가 그 순서를 전제한다. 묶음 정렬 키는 이슈 id 가 아니라 그 묶음에서 가장 늦게 등록된 결정의 created 다.<br>「제안」은 `decision_model` 의 `suggest` 가 정한다 — 기본값, 없으면 물음마다 하나뿐인 권장(이슈 #20056). 저절로 확정하는 쪽은 기본값만 본다.<br>답과 되돌림, 읽기 경로는 표 아래 문단에 있다. | [`console-screens.md`](console-screens.md) `/decisions` 절 |
| `verdict.py` | **회차 부품**이다. 회차마다 범위 diff, 나란히 놓기, 증적, 남은 판정을 고른다(`round_parts`, `session_bits`). 이슈 상세는 #1081 부터 이 부품을 시간순 타임라인(`timeline.py`)의 회차 시작 상자에 담고, 회차를 카드로 묶던 `render_session_cards` 는 호출부 없이 남았다(그물이 직접 부른다). 판정 화면 `/verdict` 자체는 접혔다. 이슈 #354 로 세웠다가 회차 204건에 판정 클릭이 1건이라 2026-09-08 에 되접었다. 라우트만 끊고 `render_page`, `handle_verdict` 는 남겼다. 그래서 `판정: 다시` 는 사람이 못 누르고, 회귀 관문은 함수 직접 호출 테스트뿐이다(이슈 #494 B5). | [`console-screens.md`](console-screens.md) |
| `timeline.py` | 이슈 상세의 시간순 기록(이슈 #1081)이다. `events` 가 DB 만 읽어 등록, 회차 시작과 끝, 로그, 결정 물음과 답, 커밋, 리포트, 머지 등록과 결과, 후속을 시각 오름차순으로 내고, `render` 가 세로선 하나로 그린다. 상세(`section`)는 새것을 위로 세 건만 펴고 나머지를 접으며 (html, 사건 수)를 준다(이슈 #2309). 흐름 패널은 시간 순이고 접지 않는다. 회차 끝은 mangru 시각(없으면 대화 기록 꼬리)을 알 때만 낸다. | [`console-screens.md`](console-screens.md) |
| `flow.py` | **작업 흐름의 행 모델**(이슈 #1082)이다. 행 하나가 이슈 사슬 하나고(대표는 `/issues` 기본 접기 `collapse_chains`), 세션 축 다섯 조각(설계~리포트)과 머지 축 네 호(대기, 등록, 진행, 완료)를 단다. 세션은 세션 목록 10초 캐시 행(`sessionlist._assembled`)을 그대로 빌리고 새로 판정하지 않는다. 묶음은 내 차례, 진행 중, 최근 끝남, 대기 넷이 이 차례로 서고(최근 끝남은 늦게 닫힌 `DONE_CAP` 개, 이슈 #1116) 행 동작은 하나다(답하기, 터미널, 띄우기, 다시 띄우기, 승인, 재시도, 로그, 리포트, 열기). `rows` 는 순수 함수, `collect`·`build` 가 재료를 모으고 `one` 은 상세 패널의 사슬 하나만 조립한다. 세션 목록 캐시가 아예 없으면(첫 기동) 기다리지 않고 빈 세션 행과 「모으는 중」 알림(`sessionlist.PENDING`)으로 그린다. 행 동작 폼의 `back=flow` 를 받는 쪽 다섯이 `back_loc` 하나로 `/issues` 를 돌려준다. 행에는 지금 화면 갈래 칸 `now`·`stall`(답 기다림·멈춤·돌고 있음과 멈춤 까닭, 이슈 #1214)도 달리고, `back=now` 는 `/` 로 돌아간다. | [`console-screens.md`](console-screens.md) 「`/issues` 차례별 보기」 |
| `donefacts.py` | **끝난 행 사실**(이슈 #2417)이다. 흐름 행 모델이 읽는 DB 사실을 IN 목록 쿼리로 일괄로 모은다 — 후속(`followups`: parent_id 자식 ∪ 그 이슈 `[인계]` 로그를 정규식 넷 `PAT` 로 읽은 번호, 한 단만), 열린 후속이 남은 닫힌 이슈(`open_parents`, 날짜 칼 없음), 부모 지도(`tree`), 이슈별 리포트·세션·첨부 수와 마지막 보낸 글(`facts`), 팀 번호대 판정(`team_ids` — `teamrange` 로, 번호 상수 없이). HTML 은 만들지 않는다. `PAT` 를 넓히면 판단 15 의 오탐 사례(거꾸로 넘김, 맨 번호)를 시험으로 다시 잰다. | [`console-screens.md`](console-screens.md) 「`/issues` 차례별 보기」 |
| `now_model.py` | **첫 화면 「지금」의 행 모델**(이슈 #1214)이다. 흐름 행의 `now` 칸으로 답 기다림·멈춤·돌고 있음을 가르고(`partition`), 멈춘 시각을 재고, 돌고 있는 판의 「끝나면 →」 다음 판을 걷는다(`next_pans`). 오른쪽 단 재료(결정·머지 수, push 대기 peek — 지금 쪽은 수를 안 그리지만 그 부름이 로컬 `origin/<base>` 의 백그라운드 fetch 를 건다, 경고 넷 `problems`, 「머지·내보내기」 저장소 행 `repos`·`repo_titles` — 이슈 #2415 `repo_rows`)는 `side` 가 모은다. 세션 목록을 아직 못 모았으면 행을 비운다(거짓 멈춤 방지). | [`console-screens.md`](console-screens.md) 「`/` 지금」 |
| `now_view.py` | **첫 화면 「지금」 쪽과 아래 절 그림**(이슈 #1214 → #2349)이다. 쪽(`render_page`)은 `.nw-pg` 한 단 골격만 — 맨 위 고정(`render_pins_fragment`, `GET /now/pins` — `flow_view.pin_rows`, 이슈 #20011 판 2, 0건이면 뿌리만)·손댈 것·돌고 있음·오늘 끝남·새로 맡기기 조각 자리, 방금 처리 자리, 머지·내보내기 절(`merge_row` — 저장소마다 한 행, 이슈 #2415), 할 일 입력. 돌고 있음 조각(`render_cards_fragment`, `GET /now/cards` — 행은 `rowpanel.row`), 오늘 끝남 조각(`render_done_fragment`, `GET /now/done` — `recent.today_done` 두 줄 행, 아이콘·꼬리는 코드 상태(이슈 #2415, `codestage_facts.for_issues` → `codestage_view`), 아래 「전에 끝남 · 아직 못 씀」 층), 사슬 줄(`chain_html`·`chain_short`)을 그린다. 지금 쪽은 조각 자리 `now.tokens` 를 부르지 않는다. 다른 핵심 모듈(`next_view`·`delegate_view`)을 부르지 않으려고 조각 경로를 글자로 둔다. `nw-` 이름은 이 파일·`now_list.py`·`shell.css` 에 산다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 |
| `now_list.py` | **「지금」 손댈 것 절**(이슈 #2349 Task 6)이다. `gather` 가 `next_action.card(now_facts(...))` 와 결정 이슈마다 결정 행·앞 기록 두 줄·세션 낱말, 밀어 둔 결정(`todos_model.deferred_outside`), 멈춤 사슬을 모으고, `render` 가 `next_action.LANES` 차례(경고 · 머지 실패 · 멈춤 · 답 기다림 · 승인 대기 · 계정 · 안 본 리포트)로 공용 두 줄 행을 그린다 — 판 줄은 숨은 `.rp-acts`, 결정 판은 `decision_panel.render` 를 품은 `.rp-info`. 끝에 밀어 둔 결정 접힌 한 줄(`details.nw-fold`). 바깥 영향 POST 는 모두 `back=now` 꼴이다. 이 모듈은 레이어 경계 목록(`CORE_MODULES`)에 들어 있다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 |
| `decision_panel.py` | **결정 판 서버 함수**(이슈 #2349 Task 4)다. `render` 하나가 결정 행의 판 HTML(이슈 제목 · 결정 앞 기록 두 줄 · 물음마다 보기 줄 · 또는 현 상태 유지 · 글 덧붙이기 · 「보낼 답」 줄)을 폼(`form.dp`)으로 짓고, 행 꼬리(`tail`)·판 줄(`acts` — 밀어 두기·결정 화면에서 보기·이슈 열기)·앞 기록(`prior_lines`)·주 단추 첫 글(`go_label`)을 낸다. 미리 고르는 것은 밀어 두지 않은 결정이 하나이고 기본값이 있을 때뿐이고(`models`), 여럿이면 빈 채로 머리에 「제안대로 n건 고르기」를 둔다(이슈 #20056). 대화 화면 결정 카드(`talk_card`)와 세션 낱말(`session_word`)도 여기서 짓는다. 판은 복제본이라 `id`·`for` 를 쓰지 않는다. 이슈 화면(#2344)이 같은 함수를 부른다 — 이름·인자를 바꾸지 않는다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 「결정 판」 |
| `web/decpanel.js` | **결정 판 클라이언트**(이슈 #2349 Task 5)다. 판·시트에 복제된 `form.dp` 의 고른 값으로 같은 결정의 주 단추(원본·판·시트) 글과 잠금, 「보낼 답」 줄을 맞추고, 바꾸면 폼에 `data-dirty`(시트 넘김 멈춤)를 단다. 원본 `[data-dp-go]` 누름을 받아 POST 목록(그림 없는 답은 몇 건이든 `/issues/<id>/decisions/answers` 한 번, 그림 답은 유예 없이 결정마다 `/decisions/<id>/answer`)을 `esqSwipe.defer` 의 `o.posts` 로 10초 유예해 보내고, 「방금 처리」에 「답함」을 넣고 손댈 것을 다시 받는다. 데스크톱은 판을 같은 절 다음 행으로 옮기고 없으면 「손댈 것을 다 끝냈다」. 폰 시트의 결정 행이 사라지면 「이미 답했다」. 「제안대로 n건 고르기」는 빈 물음만 채우고 보내지 않으며, 채운 뒤에는 「채운 n건 비우기」가 된다(이슈 #20056). 순수 함수 `label`·`posts`·`state`·`fills`·`headLabel` 은 `window.esqDecPanel`(시험 `tests/test_decpanel_js.py`). `ui.ROWPANEL_JS` 뒤에 `ui.DECPANEL_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 「결정 판」 |
| `next_action.py` | **다음 할 일 판정**(이슈 #1327)이다. 이슈 하나의 후보를 갈래 하나와 동작으로 접는 `decide(hits)` 한 곳을 지금 손댈 것(`card`)·상세 머리 한 줄(`for_issue`)·알림 묶음이 같이 쓴다. 갈래 차례 `ORDER` 는 머지 실패 → 멈춤 → 답 기다림 → 계정 → 안 본 리포트다(결정 2349.2 의 3). 「지금」만 쓰는 `LANES` 는 그 앞에 경고, 답 기다림 뒤에 승인 대기를 끼우고 그 둘은 재료를 넘긴 쪽(`now_facts` — `warn_hits`·`appr_hits`)만 받는다. 후보는 `collect` 가 흐름 행·`merge_queue.open_failures`·조각 자리 `now.next`(계약 `{"name", "href", "why", "p5", "p7", "switch_href"}`)·`tracker.unseen_reports` 에서 모은다. 열람 기록(`issue_seen`)의 적기·「봤음」·되돌리기도 여기다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 「손댈 것」 |
| `next_view.py` | **다음 할 일 조각과 머리 한 줄**(이슈 #1327)이다. 손댈 것 조각(`GET /now/next` — `render_fragment` 가 `now_list` 를 부른다, 읽기 실패 때 마지막 값 + 경고 띠), 상세 머리 한 줄과 그 조각(`GET /issues/<id>/todoline`), 알림 묶음 머리 행(`row_html`), 「봤음」 손잡이(`POST /issues/<id>/seen`). 옛 지금 카드 `render_card` 는 지웠다(#2349). | [`console-screens.md`](console-screens.md) 「`/` 지금」 |
| `web/diag.js` | **이슈 진단 손잡이**(이슈 #20018 판 3)다. 상세 머리 줄과 지금 화면 진단 조각에서 닫기·취소·보류 풀기를 `fmt=json` 으로 보내고, 펴고 접은 것과 고른 끝난 방식을 조각이 바뀌어도 지킨다. 조각은 `innerHTML` 로 끼우기만 하면 된다(듣기는 `document` 위임). 한 일은 `wd:diag` 이벤트로 알린다. | `console-screens.md` 「머리 줄을 펴면 나오는 진단」 |
| `web/resv.js` | **예약 창의 화면 동작**(이슈 #20018 판 4)이다. `a[data-resv]` 를 누르면 조각을 받아 `<dialog>` 로 띄우고, 고른 날짜에 글과 단추를 맞추고, 걸기와 취소를 `fmt=json` 으로 보낸다. 한 일은 `wdDiag.said` 로 머리 줄과 시트에 남기고, 진단이 없는 이슈 목록은 다시 받게 한다. 손잡이 속성은 파일 머리 주석에 있다. | `console-screens.md` 「예약 창」 |
| `web/now.js` | 지금 화면 손잡이 셋(이슈 #1214 → #2349)과 진단 판이 한 일(`wd:diag`)을 목록에 옮기는 처리기(#20018 판 3)다. 손댈 것 머리 새로고침 단추(`[data-nw-refresh]` — 세 조각만 다시 받는다), 데스크톱(1180 이상, 폰 판정 아님)에서 손댈 것 조각이 처음 끼워지면 첫 보이는 행을 판에 세움(없으면 빈 판 글), 오늘 끝남 거르기(`window.nwDone` — 손댈 것에 선 이슈를 빼고 앞에서 다섯). `ui.NOW_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 |
| `delegate_model.py` | **맡길 거리 모델**(이슈 #1228)이다. 모집단(다른 일에 묶이지 않은 대기 이슈, `population`), 세 묶음 가르기(`classify`), 머리 덩어리(`group_ready`), 세션 경계(`session_state` — 흐름 행 `now` 가 stall·run·ask 인 이슈를 뺀다), 화면 재료(`build`), 묶음 이슈 내용(`bundle_fields`)과 만들기·걸기(`create_bundle_idea`·`attach_bundle`)를 맡는다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `web/idhead.js`·`web/idhead.css` | **이슈 상세 머리의 동작과 꼴**(이슈 #2309 판 1)이다. 설정 칸과 ⋯ 안을 폰에서 셸 시트에 옮겨 담고, 설정 시트에서 고르면 바로 저장하고 10초 되돌리기를 세우며, 본문 「펼치기」와 접힌 자리를 가리키는 주소 조각을 편다. 이슈 상세만 싣는다. CSS·JS 가 쪽에 그대로 실려 시험이 쪽 글에서 찾는 이름(`id-head`·`후속 열림`·`data-teammark`·`팀 담당`·`팀 · 담당`·`cd-card`·`/live/`)을 주석에도 적지 않는다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」 |
| `web/swipe.js` | **공통 밀기 엔진**(이슈 #1229)이다. `window.esqSwipe` 하나 — 손맛 값 `T`(문턱·튕김·되돌리기·전환·방향 판정·가장자리·진동·길게 누르기·당기기 — 같은 값을 `web/searchwin.js` `FEEL` 이 따로 들고, 상세 시트 값은 `web/sheet.js`·`shell.css` `.sheet.sdet` 에 있다), 폰 판정 `PHONE`·`phone()`, `dur()`·`buzz()`·곡선 둘, `bind(뿌리, 행, resolve)`. 폰 판정일 때만 Pointer Events 로 행을 좌우로 밀고, 행이 무엇을 하는지는 쓰는 쪽의 `resolve` 가 정한다. 배경 띠는 `shell.css` 의 `.sw-bg`. 쓰는 쪽보다 먼저 실린다(`ui.SWIPE_JS`, 첫 사용처는 `web/next.js` 리포트 행). 서버는 행에 방향 표식 `data-swipe-l|r="<동작>"`, 그 행 안 폼에 `data-sw="<동작>"` 을 단다(`next_view.row_html`·`delegate_view._phone_row`; 동작 이름 `seen`·`resume`·`park`·`archive`·`give`·`later`, 표식이 없으면 그 방향 밀기 없음). 밀어서 한 바깥 영향 동작은 `defer(form, o)` 가 행을 접고(`fold` — 머리 수 1 줄임, 빈 카드 숨김) 되돌리기 토스트(`toast`, `window.nxToast` 와 같은 것)를 띄운 뒤 10초 뒤에 폼을 POST 하고 리다이렉트를 따라간다. 성공은 「리다이렉트가 민 그 화면 경로(「지금」 `/`, 맡길 거리 `/delegate`)로 돌아왔다」 하나다 — 다섯 동작의 성공은 모두 그 화면으로 돌아오고, 거절은 리다이렉트가 아니거나(맡기기 409·200 화면, 상태·보관 오류 화면) 다른 곳으로 간다. `/sessions/launch` 는 거절·띄우기 실패를 모두 이슈 머리 줄 `/issues/N…#launch` 로 302 한다(`issues._launch_loc` — `look=` 가 붙기도 안 붙기도 한다). 로그인이 끊겨 로그인 화면으로 가도 거절이다. 거절·끊김이면 행을 되살리고 그렇다고 토스트한다. 접은 행이 없는 화면은 `o.back` 으로 「행을 되살렸다」 자리의 글을 준다(배치 스위치). 새로 고침처럼 엔진이 떠나기 전에 못 듣는 길은 화면 스크립트가 `leave()` 로 알린다(이슈 #2310). 그 안의 되돌리기면 안 보내고, 다른 `defer` 가 오면 앞 것을 바로 보내고, 화면을 떠나면(`pagehide`·`visibilitychange` hidden) `sendBeacon` 으로 보내고 토스트를 되돌리기 없는 「이미 보냈다」로 바꾼다(beacon 은 서버의 거절을 알 수 없다). 브라우저가 beacon 을 안 받으면(나가는 중인 것의 합이 64KB 를 넘었다, 이슈 #20056) 그 몫은 보통 fetch 로 보내 결과를 보고, 문서가 내려가는 중이면 안 나간 것으로 되돌린다. 화면이 일으키는 이동(막히지 않은 링크 누름·폼 제출·화면 넘김)은 떠나기 직전에 같은 길로 보낸다(타이머·바로 보내는 fetch 는 문서가 살아 있을 때만 타서 `keepalive` 를 달지 않는다). 「봤음」은 지연하지 않는다(결정 28). 행 탭(단추·링크·폼·summary 밖, 8px 안에서 뗌)·길게 누르기(`T.hold` 동안 8px 안, 진동)는 `detail(뿌리, 행, c)` 로 알린 행을 상세 시트(`web/sheet.js` 의 `window.esqSheet = {open, swap, close, isOpen, owned}`)로 연다 — 제목·메타·덧줄과 행 동작(주·보이는 보조·⋯ 메뉴)의 복제, 길게 누르기는 동작 먼저. 시트 안 동작은 탭이라 바로 실행한다(시트를 닫고 행의 원래 단추·링크를 누른다 — 고를 칸이 있는 폼이나 원래가 떨어졌으면 복제한 폼이 보낸다). 시트 안 좌우 넘김은 같은 카드의 **보이는** 이전·다음 행. 상세 시트는 58% 로 열리고 위로 24px 넘게 끌면 92%, 닫기는 바깥 누름·아래로 25% 또는 튕김·Esc — 메뉴 시트는 `sdet` 표식이 없어 종전 그대로다. 시트가 열린 동안 행 밀기는 꺼진다. 「지금」 묶음 화면(`ui.subnav` 칩 줄 `data-subnav="/"` — 지금 · 맡길 거리)에서는 본문을 가로로 밀면 켜진 칩의 앞·뒤 화면으로 간다(데스크톱 ←/→ `viewTab` 과 같은 이웃 칩 규칙, 폰에서는 칩 줄이 CSS 로 걷혀 DOM 의 줄을 읽는다). 끝 칩 쪽은 1/3 만 따라가고 화면 폭 50% 또는 튕김이면 `location.assign`. 왼쪽 20px·그 방향 밀기 표식 행·입력·시트·토스트·검색 창(`.sw-layer`·`#sw-sheet`, `html.sw-open`)과 대화 상자·시트가 아는 끌기 자리(`esqSheet.owned`)·가로 스크롤 칸·상세 시트가 열린 동안·확대한 동안(`visualViewport.scale` 이 1 보다 크면 `sw-page` 표식도 떼 `touch-action` 을 돌려준다)은 시작하지 않는다. 넘기던 중 둘째 손가락이 닿으면 본문을 제자리로 돌린다. 다른 묶음 화면에는 켜지 않는다. 상세 시트는 「지금」 화면(`[data-own-ptr]`)과 맡길 거리에서만 건다 — next.js 를 함께 싣는 이슈 상세에는 없다. `web/now.js` 의 돌고 있음 행 ⋯ 메뉴 펼침은 폰 판정이고 시트가 있으면 비킨다. `hint(sel)` 은 세션당 한 번(`sessionStorage['sw-hint']`) 밀 수 있는 첫 보이는 행을 표식 방향으로 32px 밀었다 돌린다. 동작 줄이기면 `dur()` 가 0 이라 넘김·시트·행 돌아오기가 즉시이고 힌트는 건너뛴다. #2349 가 더한 것: `defer` 의 `o.posts`(여러 POST 를 차례로 — 하나라도 거절이면 멈추고 되살린다, beacon 은 모두 바로)와 토스트 `{s}` 남은 초(250ms 마다 다시 쓴다), `detail` 의 `c.full`(맞는 행은 시트를 92% 로 — 결정 판), 시트 안 `[data-dirty]` 면 좌우 넘김 멈춤. 폰 뒤로 가기 = 상세 시트 닫기는 `web/sheet.js` 몫이다(처음 열 때 기록 칸 하나, 사람이 닫으면 걷고 동작으로 닫히면 남겨 다음 뒤로 가기가 걷는다 — 모든 상세 시트). | [`console-screens.md`](console-screens.md) 「`/` 지금」 「폰 손짓」 |
| `delegate_view.py` | **맡길 거리 그림과 POST 손잡이**(이슈 #1228)다. 쪽(`render_page`)·목록 조각(`render_list_fragment`, `GET /delegate/list`)·지금 화면 「새로 맡기기」 조각(`render_card_fragment`, `GET /delegate/card` — 이슈 #2349 부터 공용 두 줄 행 하나 「맡길 거리 N」 + 「맡길 거리 모두 보기」 줄)을 그리고 `POST /delegate/give/<id>`·`/delegate/bundle`·`/delegate/bundle/<id>/launch` 를 받는다. 발사는 `issues.handle_session_launch` 한 길이다. `dlg-` 이름은 이 파일과 `shell.css`·`web/delegate.js` 에만 산다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `web/delegate.js` | 맡길 거리 화면 스크립트(이슈 #1228)다. 맡기기·나중에 폼 제출을 막고 10초 유예(`web/swipe.js` 의 `defer` — 행 접기·되돌리기 토스트·떠나면 beacon)로 보낸다(이슈 #2308 판단 14). 보낸 것은 `web/recent_done.js` 의 「방금 처리」 목록에 넣고 목록 조각을 다시 받아 바꿔 끼운다. 「나머지 N건 보기」 펼침, 확인 줄의 체크 수·Enter·Esc, 폰 줄 왼쪽 밀기 「나중에」(세 묶음 모두, 오른쪽 맡기기 밀기는 없다)를 맡는다. 행 누름 → 시트·판은 공용 `web/rowpanel.js` 몫이다. `ui.RECENT_DONE_JS`·`ui.SWIPE_JS`·`ui.ROWPANEL_JS` 다음에 `ui.DELEGATE_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `rowpanel.py` | **행 → 판 공용 부품의 서버 쪽**(이슈 #2308 판 2)이다. `row`(머리 아이콘 · 제목 줄 · 꼬리 줄 · 끝 화살표, 행 안 보이는 단추 0, `data-nav-item`), `acts`(숨은 동작 묶음 — 줄들 다음 `data-rp-primary` 주 동작 하나), `info`(판 덧줄), `hint`(폰·데스크톱 안내 한 줄). #2349 가 한 줄 행 `row1`(폰 48px·데스크톱 40px)을 더했고, #2348 판 4 가 거기에 `href=` 인자를 달았다. `href` 를 주면 행 요소가 `<a>` 라 판을 열지 않고 한 번 누름에 그 주소로 간다(비서의 하나짜리 「브리핑」 줄) — 접두는 `row1` 안에서 `ui.addr` 가 붙이니 호출 쪽은 붙이지 않는다. 링크 행은 키보드 Enter·`.`·길게 누름도 판을 열지 않는다(`web/rowpanel.js`·`web/keys.js`·`web/swipe.js`). #20018 판 3 이 `late`(누를 때 받아 채우는 판 덧줄 — 멈춤 행의 이슈 진단)를 더했다. #2349 는 또 행 표식 `FULL`(`data-rp-full` — 폰 시트 92%)·`KEEP`(`data-rp-keep` — 조각이 다시 끼워져도 판의 고른 값 보존, 행이 사라지면 「이미 답했다」)을 더했다. 맡길 거리·할 일(`todos.hub_row`)·비서(`assist`)·달력 폰 「일」 행(`calendar_page._day_rows`, 판 3)·지금(`now_list`·`now_view`)이 쓰고 #2280 이슈 화면(#2344)이 이어 쓴다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 |
| `web/rowpanel.js` | **행 → 판 공용 부품의 화면 쪽**(이슈 #2308 판 2)이다. `.rp-row` 를 누르면(링크·단추·폼 밖) 폰 판정은 공통 엔진의 상세 시트(`esqSwipe.detail` 에 `primary`·`lines` — 맨 아래 채운 주 단추·글 줄), 그 밖은 오른쪽 판(`aside.rp-panel`)을 연다. 판이 열린 동안 Enter 주 동작·j/k 다음·앞 행(판이 따라간다)·Esc 닫기를 잡기 단계에서 받는다(`keys.js` 는 `defaultPrevented` 로 비킨다) — 포커스가 판·고른 행·body 일 때만, 겹창이 없을 때만, 반복 키 없이, 한 행에 주 동작 한 번(리뷰 C1·C2). 목록이 다시 그려지면 같은 `data-key` 의 새 행으로 판을 옮기거나 닫는다(리뷰 I1). 판의 줄은 행 동작의 복제이고 누르면 원래 단추·링크를 누른다. `data-rp-confirm` 줄은 확인 한 번. `window.esqRowPanel` — `open(row, keep)`·`close`·`isOpen`·`primary`·`note(text)`(고른 행 없는 빈 판 글, #2349)·`swiped`. `data-rp-keep` 행은 목록이 다시 그려져도 판 DOM 을 다시 짓지 않고, 새 조각에 그 행이 없으면 「이미 답했다 — 다른 곳에서」를 싣고 주 단추를 잠근다(잠긴 주 단추는 Enter 도 우회하지 않는다). `.rp-late[data-rp-src]` 덧줄(#20018 판 3)은 열 때 받아 싣고 조각의 바닥 단추를 주 동작 자리로 옮긴다 — 행이 사라져도 판을 닫지 않고(`sync`), 판을 닫으면 자리째 뗀다. 시트에는 `full: '[data-rp-full]'` 을 알린다. `ui.SWIPE_JS` 뒤·화면 스크립트 앞에 `ui.ROWPANEL_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 |
| `web/topmore.js` | **머리 「더 보기」**(이슈 #2310)다. 단추(`[data-more-open]`)를 누르면 본문의 `[data-more-src]` 를 상세 시트로 연다 — `esqSwipe.detail` 에 `lines`·`tap:false` 로 알려 탭·길게 누르기로는 안 열린다. `ui.page(more=…)` 인 화면에만 `swipe` 자산 다음 `topmore` 자산으로 실린다. | [`console-screens.md`](console-screens.md) 「머리 줄」 |
| `web/codeland.js` | **코드 첫 화면 폰의 행 누름**(이슈 #2310)이다. 팀원·기준 브랜치 행(`[data-lsheet="저장소:ref"]`)을 누르면 행 안 링크와 단추를 줄로 세운 상세 시트를 연다(`esqSwipe.detail` 에 `lines`). 듣개를 `[data-land]` 에 달아 받기 조각이 갈아 끼운 행도 열리고, 새 탭으로 여는 누름과 마우스 창은 링크 그대로 둔다. `codeview.render_landing` 이 `swipe` 자산 다음에 `ui.CODELAND_JS` 로 싣는다. | [`console-screens.md`](console-screens.md) 「랜딩 — 찾기 칸 하나」 |
| `dash_collect.py` | **대시보드 집계**(이슈 #2386)다. tracker.db 를 읽기 전용(`open_ro`)으로 열어 요청 시각에서 거꾸로 센 24시간 창 29개(0 = 지난 24시간, 1~14 = 평소, 7·14·21·28 = 같은 요일)로 날것을 센다. 기록이 시작되기 전 창은 `None` 이다. 스키마·인덱스를 건드리지 않는다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_judge.py` | **대시보드 판정**(이슈 #2386)이다. 평소 범위(띠)·바닥값·같은 요일·문턱을 입출력 없는 순수 함수로 판정한다. 문턱 상수는 파일 머리 한곳에 둔다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_model.py` | **대시보드 모형**(이슈 #2386)이다. 집계와 판정을 받아 절·행·「살펴볼 것」 dict 를 짠다. 인자만 보고 짓고 파일·설정·DB 를 읽지 않는다. 플러그인 조각 절(`dashboard.section`)도 같은 꼴로 받는다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_viz.py` | **대시보드 그림**(이슈 #2386)이다. 행 막대(`spark`)·판의 큰 그림(`big_chart`)·같은 요일 그림(`same_chart`)·한도 막대(`meter`)를 인라인 SVG 로 그린다. 색은 토큰 이름만 쓴다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dashboard_page.py` | **`/dashboard` 화면**(이슈 #2386)이다. `render_page` 는 셸과 뼈대, `render_body` 는 요청 때마다 다시 센 본문이다(SWR 없음, 지난 성공 값만 `dashboard-v1` 로 남김). 스타일은 `web/dashboard.css`. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `web/decsend.js` | **결정 그림 답 보내기 공용**(이슈 #2403 판 2)이다. `window.esqDecSend` — `upload`(XHR multipart, `img` 파트, 올린 양·[그만] 손잡이), `landed`(302 를 따라 `/decisions` 에 닿았나 — 받아짐), `causeOf`(오류 본문 → 까닭), `check`(대화 카드 조각으로 그 결정이 아직 열렸나), `failText`·`STOP`·`GONE`(판단 21 글). 「제안대로 고르기」가 채울 칸(`fills`)과 일괄 단추 글(`headLabel`)도 여기 하나다(이슈 #20056). 공유 결정 판(`web/decpanel.js` 사진 줄)과 대화 결정 카드(`web/deccard.js`)가 같이 쓴다 — 둘보다 먼저 `ui.DECSEND_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「결정 판」 |
| `web/deccard.js` | **대화 화면 결정 카드**(이슈 #2403)다. 서버가 숨긴 채 그린 카드(`decision_panel.talk_card`)를 펴고 접고 넘기고 답을 보낸다. 밀어 두지 않은 남은 결정이 둘 이상이면 장에서는 고르기만 하고 마지막 쪽 「보낼 답」에서 한 번에 보내며(`answers`), 하나면 그 장에서 바로 보낸다(이슈 #20056). 보낸 답은 카드 위 줄에서 10초를 기다린다. 손맛 값은 파일 머리의 상수다. 순수 함수는 `window.esqDecCard`(시험 `tests/test_deccard_js.py`). 대화 화면에만 `ui.DECCARD_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「대화 결정 카드」 |
| `web/recent_done.js` | **「방금 처리」 줄**(이슈 #1229 D2, 결정 32·53)이다. `window.esqRecent` — `add(iid, kind, extra)`·`draw()`. 밀어서 보낸 동작을 같은 탭 `sessionStorage['dlg-recent']`(최대 5)에 두고 화면의 `.dlg-recent` 자리(`delegate_view.recent_slot` — 맡길 거리 위, 「지금」 손댈 것 아래)에 그린다. 맡길 거리 자리는 단추 줄(맡김·다시 띄움은 대화 보기, 나중에는 되살리기, 대기로·보관은 이슈 열기)이고, 지금 자리(`data-rp="1"`, 이슈 #2349)는 절 「방금 처리」 + 한 줄 행(「낱말 #N」 · HH:MM, 숨은 판 줄)이다. 지금 자리는 갈래 `answer`(판 줄 결정마다 「결정 다시 열기」 — `extra.dids`)·`seen`(「안 봄으로」 — `extra.prev`)도 그린다. 쓰는 쪽(`web/delegate.js`·`web/next.js`·`web/decpanel.js`)보다 먼저 `ui.RECENT_DONE_JS` 로 실린다. 밀기 엔진은 이 파일을 모른다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `chain_view.py` | **이슈 화면 「사슬」 보기**(이슈 #1956)다. `/issues?view=chains` 쪽(`render_page` — 도구줄과 조각 자리)과 조각 `GET /issues/chains`(`render_fragment` — 캐시 없이 부를 때마다 `chain_state.open_chains`)를 그린다. 줄 머리·사슬 칸·줄 글은 `chain_cli` 의 공용 함수를 그대로 불러 `watchdog chain` 과 같은 판정·순서·글을 낸다. | [`console-screens.md`](console-screens.md) 「`/issues` 사슬 보기」 |
| `made_view.py` | **이슈 화면 「만든 순」 보기**(이슈 #2344 판 2)다. `/issues?view=made` 쪽(`render_page` — 도구줄, 첫 100건)과 조각 `GET /issues/made/rows`(`render_rows` — `offset` 0 이면 몸통 뿌리째, 그 뒤는 덧붙일 덩이)를 그린다. 재료는 `tracker.made_rows` 한 번(행·날짜별 수·칩 수). 캐시·자동 갱신 없음. 가벼운 판 조각 `GET /issues/<번호>/peek`(`render_peek`, 재료 `tracker.peek`)과 리포트 덩이(`reports_block` — 차례별 패널도 쓴다)도 여기다. 화면 동작은 `web/madelist.js`(목록)·`web/made.js`(판과 이전·다음), `mv-`·`pk-` 이름은 이 파일과 `shell.css` 에만 산다(`pk-rb` 는 차례별 패널도). | [`console-screens.md`](console-screens.md) 「`/issues` 만든 순 보기」 |
| `newissue.py` | **이슈 화면 「새 이슈 판」**(이슈 #2344 판 3)이다. 세 보기(차례별·만든 순·상태별)가 도구줄 뒤에 싣는 판 폼(`block` — 서버가 그린 `form#new.ni`, 띄우기 기본값 한 줄은 설정 `launch.*`)과 도구줄 「새 이슈」 단추(`button`), `POST /issues/new` 의 multipart 한 번 길(`handle_post` — 담기 `issues.create_core` → 첨부 `issue_file.store_files` → 모두 오르면 띄우기 `issues.launch_new` 또는 다듬기)과 JS 없는 첨부 실패 알림(`upfail_alert`)을 든다. 저장소 화면은 `preset` 으로 글과 저장소가 채워진 같은 판을 연다(이슈 #20028 판 4). urlencoded(빠른등록·CLI)는 콘솔 `_post_issue_new` 가 종전 `issues.handle_create` 로 보낸다. 화면 동작은 `web/newissue.js`, `ni-` 이름은 이 파일·그 스크립트·`shell.css` 「새 이슈 판」 절에만 산다. | [`console-screens.md`](console-screens.md) 「`/issues` 새 이슈 판」 |
| `web/newissue.js` | **새 이슈 판의 화면 동작**(이슈 #2344 판 3)이다. 서버가 그린 `form#new.ni` 를 덧입힌다 — 여는 길(`[data-wd-new]` 누름·`#new`·파일 끌어 놓기, 키 층 `n` 은 `window.WdNewIssue.open`), 첨부 줄(썸네일·가운데 줄인 이름·크기·설명·빼기, 넣는 순간 재는 한도), `FormData` 한 번 보내기(`fmt=json`)와 차례 줄, 실패 이어 하기(`/issues/<N>/file`·`/issues/<N>/session` 의 `fmt=json`), 쓰던 글(`sessionStorage`)과 다음 쪽 알림. 주소는 폼 `action` 의 접두(`B`)로 만든다. DOM 없는 조각(`midName`·`sizeLabel`·`limits`·`titleOf`·`failText`)은 `window.WdNewIssuePure`(시험 `tests/test_newissue_2344.py` 가 node 로 잰다). 세 쪽 끝 인라인 `ui.NEWISSUE_JS`. | [`console-screens.md`](console-screens.md) 「`/issues` 새 이슈 판」 |
| `flow_view.py` | **작업 흐름 그림**(이슈 #1082)이다. 20px 고리(`ring`), 펼칠 때만 보이는 아홉 칸(`cells`), 묶음 넷의 목록(`render_list`), 이슈 화면 도구줄(`toolbar` — 나눔 단추·⋯·거르기 칸, 이슈 #2344), 쪽(`render_page` — 도구줄, 목록, 상세 패널 자리), 30초 조각(`render_list_fragment`, `GET /issues/flow[?q=]` — 거르기 글로 거른다, 「내 차례」 머지 큐 정지 행 포함), 상세 패널(`render_panel`, `GET /issues/<id>/panel`), 머지 큐 띠(`strip`, `GET /merge/strip` 의 그림 — 재료는 `merge_queue.render_strip`. 이슈 화면에서는 뺐고 주소만 남았다)를 그린다. 고정 행 재료 `pin_rows`(`flow.collect(pins=True)` → `tracker.pin_key` 차례, 이슈 #20011 판 2)는 지금 화면 고정 조각·메뉴 시트 「이어 가는 대화」(`talk_top`)·대화 목록 펼침 판이 같이 쓴다. `wf-` 이름은 이 파일과 `shell.css` 에만 산다. | [`console-screens.md`](console-screens.md) 「`/issues` 차례별 보기」 |
| `web/flow.js` | 작업 흐름의 화면 동작(이슈 #1082)이다. 1180px 이상에서 고른 행(누름, 포커스 — 올려 놓기로는 고르지 않는다, 이슈 #20090)의 패널을 `[data-pane=detail]` 에 끼우고, 행의 「답하기」를 패널 결정 행 포커스로 받는다. 두 번 누름·Enter 와 더 좁은 창의 누름·Enter 는 행 링크대로 간다(산 세션이 있으면 대화, 없으면 상세 — 폭마다 주소를 돌리지 않는다, 이슈 #20027 → #20090). 이슈 없는 세션 행의 패널에는 그 행 시트 덩이(`.rp-acts`)를 `[data-free-acts]` 로 복제한다. 30초마다(탭이 보일 때, 글 쓰는 칸·열린 접이·행 메뉴·`dialog` 가 없을 때 — 거르기 칸은 글 쓰는 칸으로 치지 않는다) 목록(거르기 글 `q` 를 싣는다)과 패널을 새로 받고 `_focusKeep` 으로 포커스와 `.sel` 을 지킨다. 목록에 `[data-pending]` 이 있으면 5초 뒤 다시 받는다(여섯 번까지). 자리는 data 속성으로만 찾는다. 목록 받기는 `window._wfRefresh` 로 나가 거르기 칸이 부른다. | [`console-screens.md`](console-screens.md) 「`/issues` 차례별 보기」 |
| `web/issuefind.js` | 이슈 화면 거르기 칸(이슈 #2344)이다. 차례별·상태별 쪽 끝 인라인(`ui.ISSUEFIND_JS`). 치는 대로(150ms) 주소·나눔 단추 주소의 `q` 를 바꾸고 차례별은 `window._wfRefresh`, 상태별은 목록 몸통 조각(`frag=rows`)을 받아 갈아 낀다. Enter 는 번호 주소면 서버 바로 가기, 아니면 맨 위 행이 여는 곳(산 세션이 있으면 대화, 없으면 상세 — 행 누름과 같다, 이슈 #20090), 0건이면 검색 창. 주소는 지금 쪽 주소에서 만든다(경로 접두 글자 없음). | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」 |
| `web/filterbox.js` | **목록 거르기 칸 공용 모듈**(이슈 #20007 판 3)이다. `window.wdFilter` 하나(`match`·`words`·`mount`·`basic`·`paged`·`withQ`·`enc`) — 칸 HTML 은 `ui.filter_box`, 0건 줄은 `ui.filter_zero` 가 그리고, 칸을 그리는 화면이 화면 엔진 앞에 인라인(`ui.FILTERBOX_JS`)으로 싣는다. 화면 엔진은 `mount(input, {apply, server, top, zero, names})` 로 「무엇을 거르나」만 넘기고(안 넘기면 `data-wd-lst` 뿌리 안 `[data-title]` 행을 거르는 기본 엔진), 칸 안 수 「센 것 n건」·지우기·Esc 한 번 지움 두 번 나감·0건 줄·`[data-wd-fhide]` 접기·칠하기(`wd-filter`)·주소 `q`(`data-wd-nourl` 이면 안 남김)와 `[data-keepq]` 고침·Enter(맨 위 행, 없으면 검색 창)는 모듈이 한 벌로 한다. 맞춤 규칙은 `tracker.filter_match` 와 같다(`tests/test_filterbox_js.py` 표). 나눠 싣는 목록(알림·세션)은 `paged(input, load)` 가 조각 맨 앞 표지(`<i hidden data-wd-total data-q>`)로 전체 수와 「이 목록이 어느 글로 거른 것인가」를 안다(판 4). | 계획 `specs/2026-12-06-screen-find-pan3-plan.md`·`specs/2026-12-07-screen-find-pan4-plan.md` 「공용 계약」 |
| `web/listfind.js` | **배치·회의록·알림의 거르기 엔진**(이슈 #20007 판 4)이다. `filterbox.js` 뒤에 인라인(`ui.LISTFIND_JS`)으로 싣고, 목록 뿌리를 적은 칸(`[data-wd-filter][data-wd-lst]`)마다 뿌리의 data 속성에 맞는 엔진을 한 번 붙인다 — `[data-wd-tiles]` 배치(맞는 타일이 든 접이를 거르는 동안만 편다), `[data-wd-nlist]` 알림(나눠 싣기, 「n건 모두 읽음」), 그 밖은 기본 엔진. 세션 화면은 싣지 않는다(`web/sessions.js` 가 30초 재조회와 한 길로 붙인다). | [`console-screens.md`](console-screens.md) 「배치」·「알림함 거르기 칸」 |
| `web/batch.js` | **배치 화면의 손맛**(이슈 #2310 판 2)이다. 밀기 엔진 뒤에 인라인(`ui.BATCH_JS`)으로 싣는다. 스위치 폼을 10초 유예(`esqSwipe.defer`)로 보내고, 폰에서 타일 머리 누름을 상세 시트로 돌리고, 떠나며 보낸 값이 안 그려진 새 화면을 한 번 다시 받는다. 엔진이 없으면 아무것도 막지 않는다. | [`console-screens.md`](console-screens.md) 「배치」 |
| `web/bake.js` | **지금 보이는 화면을 그림으로 굽는 부품**(이슈 #20110)이다. `window.wdBake(opt)` 하나이고 JPEG `{blob, url, w, h, masked}` 를 준다. 보이는 요소만 복제하고 스타일시트를 실어 SVG foreignObject 로 그린다. 화면은 읽기만 하고 입력칸의 값은 점으로 바꾼다. `web/screensend.js` 와 한 자산으로 실린다(`ui.SCREENSEND_JS_URL`). | 「`web/bake.js`」 절 |
| `web/screensend.js` | **화면 보내기 창**(이슈 #20110)이다. `window.wdScreenSend`(`open`·`press`·`close`·`isOpen`·`busy`·`shooting`·`hold`·`kept`)와 DOM 없는 조각 `wdScreenSendPure`(글의 틀, 못 보낸 까닭, 보낼 곳 고르기와 이름)를 둔다. 찍고, 글을 받고, 있던 두 길로 보내고, 못 보낸 까닭마다 다음에 할 일을 낸다. 입구는 `data-ss-open` 이다. | 「`web/screensend.js`」 절 |
| `web/mark.js` | **화면 마킹 오버레이**(이슈 #1120)다. 토글(`.topmark`, 머리에서는 감춰 두고 화면 보내기 창과 `m` 이 켠다)이 켜지면 마우스 아래 요소를 강조하고, 누르면 메모 상자를 띄워 `POST /inbox/mark` 로 담는다. 찍는 동안 화면의 링크와 단추는 막는다. 선택자는 태그, 첫 클래스, `nth-child` 로 짓고 상태 클래스(`sel`, `on` 등)는 뺀다. 새로 연 화면에서 같은 자리를 찾아야 발사된 세션이 `capture shot --selector` 로 다시 찍을 수 있다. 구석 알약 「마킹 N」은 `GET /inbox/mark` 로 채운다. 산 세션이 붙은 이슈 화면(전체 화면, 또는 `/issues` 의 열린 상세 패널)이면 대화 뿌리의 `data-live` 를 읽어 「#<번호> 세션에 보내기」를 더 내고 `POST /issues/<id>/sessionchat/mark` 로 보낸다(이슈 #1181). 대상은 누르는 순간의 화면 이슈다 — 상자가 열린 뒤 패널이 바뀌면 단추도 따라간다(이슈 #1232). 사람 글은 `textContent` 로만 넣는다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 화면 마킹 |
| `screensend.py` | **화면 보내기 창의 보낼 곳 목록**(이슈 #20110)이다. `GET /screensend/dests?iid=<번호>`(`no-store`)가 열린 기술지원 이슈의 세션·지금 보는 이슈·새 이슈 중 어디로 보낼지 고르는 재료를 한 사전으로 낸다. **DB 에 행을 쓰지 않는다** — 보내기는 창이 이미 있는 두 길(`POST /issues/<번호>/sessionchat`, `POST /issues/new`)로 한다. 순수 모듈이라 레이어 경계 목록(`CORE_MODULES`)에 든다. | 「`screensend.py`」 절 |
| `recent.py` | **처리 사건 정본과 공용 도우미 — 화면은 걷혔다(#2348 판 2)**. 옛 `/recent`(이슈 #477 4항)는 만든 순 「처리된 순」으로 302 한다(`console.ABSORBED`). `_rows` 가 세는 것은 `close`, `report`(`session_event`)와 머지 완료(`merge_request.state='merged'`) 셋이다. 시작, 독촉, 되돌림, 배치는 안 센다(판단 근거는 모듈 머리말이 SOT). 공용 도우미 `merge_signal` 은 판 G 가 `today` 에서 이리로 올렸다(옛 카드·세션 묶음 도우미는 오늘 화면과 함께 걷었다, #2348 판 4). 「지금」 오늘 끝남 조각의 순수 재료(`today_since` — 오늘 00:00, `today_done` — 이슈마다 한 줄·60초 안 사건 묶기, `today_counts` — 접기 전 사건 수)도 여기 있다(이슈 #2349). | [`console-screens.md`](console-screens.md) 「처리 사건 `recent._rows`」 절 |
| `issue_report.py` | 이슈에 붙는 **결과 리포트**의 보관 몫이다(저장·읽기·묶음·판정 뽑기). 화면(열람 바·카드·업로드 라우트·요건 관문)은 `issue_report_view.py` 다 — 팀 서버가 저장 몫만 싣게 갈랐다(이슈 #2294 판 B 3.1). 메타는 DB 에, 본문은 `~/.watchdog/reports/<이슈>/<rid>.html` 에 둔다. | 없음 |
| `issue_report_view.py` | 결과 리포트의 **화면 몫**(이슈 #2294 판 B 3.1) — 열람 바·형제 안내·카드·행, 열람 헤더, 묶음 주소, 업로드 라우트(`handle_upload`)와 요건 관문(`requirement_gate`). 저장 몫은 `issue_report.<이름>` 으로 부른다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `issue_summary.py` | 이슈 상세 머리 ⋯ 안의 요약설명(이슈 #552)이다. 버튼이 `issue_summary` 표에 running 행을 열고, 데몬 스레드가 ssh localhost 로 `claude -p`(sonnet, 격리 플래그, 입력은 stdin)를 불러 그 행을 done 이나 error 로 닫는다. 낡음은 내용 축(본문, 로그 해시, 리포트와 커밋 수, 결정 해시)만 보고 `updated` 는 보지 않는다. | [`console-screens.md`](console-screens.md) |
| `issue_docs.py` | 이슈 상세 본문 열의 **결과 리포트·문서 칸**(이슈 #1331)이다. 가장 새 리포트만 펴고 나머지는 접힌 한 줄이다(이슈 #2309). 그 이슈 커밋이 만진 설계·계획·시안·문서·증적을 저장소마다 git 한 번으로 모으고(sha 묶음 키 디스크 캐시), 결과 리포트 묶음(`issue_report_view.render_row`)과 머지 큐 입구를 함께 그린다. 링크는 커밋 SHA 고정이다. | [`console-screens.md`](console-screens.md) |
| `issue_file.py` | **첨부 파일**(이슈 #70)이다. issue_report 의 미러(메타 DB + `~/.watchdog/files/<이슈>/<fid>`)와 multipart 파서(cgi 3.13 제거 대체)로 이뤄진다.<br>다중 선택과 진행률(이슈 #477 5항): 상한은 3겹이다. `MAX_FILE_BYTES` 200MB 는 파일 하나, `MAX_UPLOAD_FILES` 20개, `MAX_UPLOAD_BYTES` 300MB 는 제출 총량이다. 파서는 경계를 오프셋으로 짚고 파트 본문만 한 번 복사해 한 요청이 본문의 약 2배를 먹는다는 실측에서 나온 값이다(이슈 #1312 — 옛 파서는 3번 복사해 3.2배였고 상한이 20MB·60MB 였다). 부분 실패는 파일별 최선 저장과 결과 화면으로 처리하고, 한 건이라도 거절되면 302 로 접지 않는다. 조용한 누락이 유일한 실패 양식이기 때문이다. 진행률은 `UPLOAD_JS` 인라인 XHR 이지만 JS 가 없으면 평범한 폼 제출로 그대로 동작한다. | `issue_file.py` 절 |
| `issue_file_view.py` | 첨부의 **화면 몫**(이슈 #2294 판 B 3.1) — 카드·행·설명 폼, 업로드·설명 라우트, 결과 화면, 내려받기 헤더, 발사 프롬프트 조각. 저장 몫(`save`·`read`·`delete`·`parse_multipart`·상수)은 `issue_file.py` 에 남는다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `commits.py` | **커밋 기록**(이슈 #139)이다. 이슈가 어떤 커밋으로 이뤄졌나를 담는다. 정본은 git 이고 이 표(`issue_commit`)는 그 사본이다. 존재 이유는 워크트리 브랜치가 로컬 전용이라 웹 링크와 diff 뷰어가 없다는 사실 하나다. 그래서 표시의 정본은 sha 와 제목 텍스트다.<br>자동 수집(이슈 #477 2항): 표에 없는 커밋도 제목 접두 `[#N]` 으로 `discover()` 가 긁어 합본한다(겹치면 등록분이 이긴다). 큐를 안 탄 직커밋과 미머지 워크트리 브랜치 커밋이 그렇게 잡힌다. | `commits.py` 절 |

결정 대기함의 쓰기와 읽기 경로: 답과 되돌림은 `POST /decisions/<id>/answer|reopen`, 한 이슈의 여러
건 답은 `POST /issues/<id>/decisions/answers`(고른 답)와 `…/accept-proposals`(제안 그대로), 읽기는
`GET /api/decisions`(`issues.handle_decisions_api`)다. 결정 재개 표식(이슈 #580)은 카드 머리 토글(`_wait_toggle`,
이슈 상세 결정 카드와 한 벌)과 `POST /issues/<id>/wait-decision`(`handle_wait_decision`)이다. 사람 답이 표식 달린
이슈의 마지막 결정을 닫으면 `handle_answer` 가 `batch.resume_on_decision` 을 부른다. 여러 건 답은 끝에 한 번만 부르고 답한 번호들을
넘긴다(`_bulk_after`, 이슈 #20056).

#### 프로젝트와 일정

| 파일 | 책임 | 상세 |
|---|---|---|
| `projects.py` | `/projects` 프로젝트 맥락관리(이슈 #26)다. **브리프가 프로젝트 맥락의 정본(SOT)**이다. 판본(project_rev)은 append-only 이고 diff 와 되돌리기가 있다. | `projects.py` 절 |
| `bin/project-brief` | 브리프 CLI(`show/set/list`)다. 발사 세션이 마무리 때 `set <key> <파일>` 로 바로 반영한다. 전문을 다시 쓰고, 타임라인 덧붙이기는 금지다(이력은 판본이 남긴다). set 만 헤더 토큰을 쓴다. | 없음 |
| `project_file.py` | **프로젝트 첨부**(이슈 #240 1항)다. `issue_file` 의 project_id 축 미러다. 파서, 헤더, 크기표기, 셸 이스케이프는 import 해서 다시 쓰고, 새로 드는 것은 표 `project_file`, 라우트 `/projects/<key>/file[/<fid>[/delete|/note]]`(설명 고치기 `/note` 는 이슈 #1288), 카드뿐이다. | `project_file.py` 절 |
| `plan.py` | `/plan` 일정(이슈 #49)이다. 생애주기 큐 간트로 ○접수(created), ┈대기, ▬착수~완료를 그린다. 실적은 started_at~done_at 실측이고, 예측은 순서×크기×용량 캐스케이드를 계산하는 `forecast` 순수 함수가 주말을 빼고 낸다.<br>조작은 다섯이다. 순서 드래그(rank 재사용), 막대 손잡이로 기간(`plan_days`), 일정제외(`sched`), **마감 놓기 ○**(이슈 #141), 확대(`ui.ZOOM_JS`, CSS `--z`)다. 마감 놓기는 `date=<ISO>` 절대 계약이다. 달력 보기와 같은 절대 날짜 계약이다.<br>보기 나눔(월·주·일은 google 의 `reg.view`, 간트는 코어, 보기가 없으면 나눔 없이 간트 — #2348 판 3)이다. `view_pref`·`view_bar`·`_phone_view_js`·`render_page` 가 맡고 계약은 `render_page` 머리말이다. 나눔 단추의 기억 표식은 `remember_loc` 이 적고 주소에서 뺀다(콘솔 302). 간트 폼·링크가 돌아올 주소는 `gantt_back` 이다. | `plan.py` 절 |

#### 이슈 조정자와 이슈 정리자

| 파일 | 책임 | 상세 |
|---|---|---|
| `coord.py` | **이슈 조정자**(이슈 #841, Gas Town 의 Mayor)다.<br>이슈 조정자 칸(`coord_slot`)과 호출 `call`(글, 깨움, 새 세대)이 있다.<br>조각 사건 우편과 배달(`record_event`, `deliver_all`, `poke`)이 있다. 보내기는 콘솔 프로세스만 하고, 콘솔 밖은 `/api/coord/deliver`, `/api/coord/call` 로 부탁한다.<br>멈춘 조각 감시 `check_stalled` 는 tick.py 5분 점검이 부른다. 머지됐는데 열린 채 산 세션이 없는 조각을 멈춤 사건으로 우편에 쓰고 사람에게 알린다(이슈 #883).<br>`retry_later`(이슈 #914)는 호출 결과 줄 가운데 부른 쪽이 그냥 다시 부르면 되는 일시 상태(`launch-blocked` 와 콘솔에 못 물어봄 실패)를 가른다.<br>그 밖에 `coord-launch` 1~4단계 `launch_gate`, 세대 교체 `handover`, 이슈 조정 세션 발사문 `build_prompt`, 세션 대화와 /code 가드에 얹는 「현재 이슈 조정 세션만」(`check_wake`)이 있다. | [`coordinator.md`](coordinator.md) |
| `ledger.py` | **계획 원장**(이슈 #841)이다. 조정 이슈 본문의 마커 구획(`<!-- 계획원장:시작 -->`)을 읽고 형식을 검사한다(순수 함수). 표 밖 줄, `~/`, 절대 경로, `..` 구간, 「기본」 모델은 거절하고 40행, 6,000자까지 받는다. 쓰는 쪽은 이슈 조정자 하나(`bin/issue-ledger`)이고 관제소는 고치지 않는다. | [`coordinator.md`](coordinator.md) |
| `prompts/coordinator.md` | 이슈 조정자 **역할 지시문**이다. `coord.build_prompt` 가 이슈 조정 세션 발사문 앞에 붙인다. 배포는 `bin/deploy-console` 이 `prompts/` 째 옮긴다. 배포 집합 밖이면 운영 콘솔이 이슈 조정 세션을 못 띄운다. | [`coordinator.md`](coordinator.md) |
| `steward.py` | 이슈 정리자(이슈 #914)다. 평일 09, 13, 17시 배치 세션이 담당이 빈 열린 이슈를 10건씩 보고, 위임 정책 안에서 승인, 닫기, 병합, 선행, 사람 몫을 한다.<br>세 층이다. 읽기(후보 `_candidate_rows` 한 곳, 전체 지도, sheet), 판정(`check`, 실행권 `open_lease`, 게이트 `has_work`), 적용(`act`, 요약 `digest`, `finish`, `expire`)이다. 출처 `steward` 는 `act` 가 검사를 통과시킨 뒤에만 심는다(담당 게이트 `tracker.OWNER_GATE_OPEN`). 회차 모드는 실행권을 열 때 찍는다(`steward.mode_seen`).<br>**발사는 `issues.launch_ready_now` 한 함수다.** 판정 칸 「클로드」와 tick 의 `batch.fill_launch_queue` 도 같은 함수를 부른다. | 없음 |
| `disposition.py` | **판 밖 위임 처분**(이슈 #1963)이다. 세션이 판 밖 발견을 묻지 않고 서버 정책 아래에서 「이어서」·「등록만」·「기록만」으로 처분하는 길의 정책 층이다. 상수(`KINDS`, 표식 `HOLD_TAG`=`위임대기`, 줄머리 `HEAD`·`ORIGIN_HEAD`·`REJECT_HEAD`·`REVERT_HEAD`, 위험 목록 `RISK_TAGS`·`RISK_WORDS_RE`), 검사 `check`(꺼짐, 발견처, 신원, 상한, 위험, 크기, 머지 큐, 같은 일 순서 — 아무것도 쓰지 않는다), 하루 상한 셈 `count_today`(출처 `dispose` 의 `[위임 처분]` 줄만), 거절 줄 `refuse`, 출처 헬퍼 `_request_src`·`_restore_src` 를 둔다. 효과는 `act`(입력 검사 → `check` → 출처 `dispose` 심기 → 효과 → 되돌림, `steward.act` 꼴)이고 서버 길은 `handle_api`(`POST /issues/<id>/dispose`, `bin/issue-dispose`)다. 「등록만」은 표식 `hold:no-launch`·`위임대기` 를 박은 새 이슈와 발견처의 세션 자체 결정(`decisions.record_self_decision`, 제목 `[판 밖 등록] <요지>`)·처리 줄을 한 요청에서 쓰고, 「이어서」는 처리 줄을 세션이 고친 뒤 직접 쓰게 둔다(그때까지 닫기 게이트 `tracker.unregistered_register_answers` 가 막는다). 띄움 막기(설계 6.3)는 세 자리다 — `issues.handle_session_launch` 가 `위임대기` 판의 세션(cli) 손 발사를 409 로 거절하고, 사람 손 발사(`issues._mark_doing`)와 판정 칸 「클로드」(`issues.handle_row_verdict`)가 `release_by_hand` 로 표식을 떼며 사람(web)이면 `[위임 되돌림]` 줄을 남기고, 이슈 정리자 후보(`steward._candidate_rows`)가 그 표식을 건너뛴다. 표식 글자는 `tracker.DISPOSE_HOLD_TAG` 에 있다(`tracker.triage_chip` 이 담당 빈 위임대기 판을 판정 차례로 세운다). 주 1회 표본 대조(`sample`·`run_sample`, 잡 `dispose-sample` 월 10:10)가 지난 7일 효과 줄에서 `dispose.sample_k` 건을 골라 `위임 처분 표본 대조 — <요지>` 결정(기본값 「맞았다」)을 단다 — 「등록만」·「자가 승인」은 그 새 이슈에(닫힘·`doing`·산 세션·`wait:decision` 은 뺀다), 「기록만」·「이어서」는 감사 이슈(`audit_issue`, 태그 `위임감사`, 담당 `me`)에. 글은 `tracker.REGISTER_ASK_RE` 에 걸리지 않게 접고(`_defang`), 일치율(`sample_score`)은 사람 답만 세어 위임 처분 요약에 싣는다. 켜고 끔과 상한은 `/settings` 「위임 처분」(`dispose.*`)이다. 이슈 조정자 갈래(판 3)도 여기 있다 — `check` 는 이슈 조정자 칸의 세션이 조정 이슈에 「등록만」·「기록만」을 쓰면 신원을 통과시키고 「이어서」는 신원으로 거절한다. 자가 승인은 `approve`·`plan_approved`·`handle_approve_api`(`POST /issues/<id>/approve`, `bin/coord-approve`)다. `issues`·`coord` 는 함수 안에서만 import 한다. | 없음 |
| `hold_review.py` | 보류 재고(이슈 #1325)다. 배치 잡 `hold-review`(월요일 08:20, command)가 보류인 채 28일 넘게 손대지 않은 이슈마다 `[결정 필요] 보류 재고`(닫기 · 다시 열기 · 현 상태 유지, 기본값 없음)를 달고 알림을 한 통으로 묶는다. 답은 배치 tick 편승(`apply_answers`)이 옮긴다. 닫기는 절단, 다시 열기는 회차가 있었으면 진행, 없으면 열림이다. 답한 뒤 사람이 이슈를 손댔으면(`updated > answered_at`) 옛 답을 적용하지 않는다. `hold_review.py --dry-run` 은 물을 이슈만 찍는다. 판 장부에 기다림 판이 있는 보류는 묻지 않는다 — 그날 배치 잡 `pan-wake`(「판 깨우기」, 매일 08:00, command, `batch.wake_waiting_pans`)가 같은 이슈를 다시 띄운다(이슈 #1779 D3). 그 잡은 날짜가 오늘 이하인 기다림 판을 (이슈, 판, 날짜)마다 한 번 깨우고(`[판 깨움] 판 k 날짜 — <outcome>`), 사람이 보류한 이슈는 깨우지 않는다(이슈 #20018 앞의 코드가 세운 기다림 보류 `pan_ledger.wait_hold_is_ours` 만 진행으로 풀고 깨운다). | 없음 |
| `prompts/steward.md` | 이슈 정리자 **역할 지시문**이다. 배치 잡 `issue-steward` 의 발사문이 배포본 경로(`{wd_dir}/prompts/steward.md`)에서 읽으라고 한다. 배포는 `bin/deploy-console` 이 `prompts/` 째 옮긴다. | 없음 |
| `bin/issue-ledger` | 원장 쓰기 CLI(이슈 #841)이고 이슈 조정자가 부른다. `bin/issue-ledger <이슈> --file <원장.md>` → `POST /issues/<id>/ledger`. 표를 **통째로** 받아 구획을 갈아 끼운다. 조정 이슈가 아니거나 형식이 어긋나면 400(행 번호와 사유), 마커 짝이 깨진 본문은 409 다. | [`coordinator.md`](coordinator.md) |
| `bin/coord-launch` | 조각 발사 CLI(이슈 #841)다. `bin/coord-launch <조각>` → `POST /api/coord/launch?frag=`. 판정 일곱 단계는 관제소가 한다. 조각 상태와 부모, 부모 원장의 「대기」 행, 모델 칸과 합격선, 의존, **산 세션 가드**, 발사, 로그 기록이다. 현재 이슈 조정 세션이나 사람(세션 밖 터미널)만 부른다. 종료 코드는 0 발사, 1 거절, 2 못 물어봄이다. | [`coordinator.md`](coordinator.md) |
| `bin/coord-handover` | 이슈 조정자 세대 교체 CLI(이슈 #841)다. `bin/coord-handover [--model m] [--effort e]` → `POST /api/coord/handover`. 교체 직후거나 원장이 낡았으면 409, 발사가 실패하면 502 다(칸은 그대로). | [`coordinator.md`](coordinator.md) |
| `bin/relay-guard` | handoff-relay 의 인계 허가와 잠금 CLI(이슈 #841)다. `bin/relay-guard permit <옛 bg> [--ledger <비서 이슈>]`, `lease <옛 bg> <새 bg>` → `POST /api/guard/relay`. `--ledger` 허가 답에는 새 세대의 발사문과 폴더가 실린다(이슈 #20111). 종료 코드는 0 허가, 1 거절, 2 못 물어봄이다. relay 는 0 이 아니면 아무것도 안 띄운다(rc 4). | [`coordinator.md`](coordinator.md) |
| `bin/steward` | 이슈 정리자 CLI(이슈 #914)다. `sheet`, `launch`, `close`, `merge`, `dep`, `defer`, `human`, `size`, `done` → `POST /api/steward/<행동>`(urlencode 폼, 응답 JSON). 정책 검사는 관제소가 한다. 종료 코드는 0 받아들임, 1 거절, 2 사용법, 3 이다. 3 은 못 닿음, 오류 응답, JSON 아님이고, 반영됐을 수 있으니 sheet 로 확인한다. 병합 본문은 콘솔의 64KB 폼 상한을 따른다. urlencode 한 한글로 7,000자쯤이고, 넘으면 413 으로 거절되어 종료 코드 1 이며 아무것도 적용되지 않는다. | 없음 |

#### 세션이 부르는 이슈 CLI

세션이 관제소 이슈를 읽고 쓰는 CLI 다. 사용법 줄이 긴 둘(`bin/issue-new`, `bin/issue-followup`)은 표 아래 코드 블록에
원문 그대로 옮겼다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `bin/issue` | **이슈 필드 CLI**(이슈 #189 6항)다. `show <이슈>`(JSON 한 건), `list [--state open] [--json]`, `set <이슈> --title/--body(-file)/--tags/--prio/--due/--promised/--state/--maint/--support-url/--size/--owner/--dep` 가 있다. set 은 준 필드만 부분 갱신한다. 화면 편집폼 없이 제목 하나를 고치는 길이다. `--owner claude`(이슈 #703)는 web 이 아니면 접히거나, 이미 판정된 행이면 무시된다. 서버는 `GET/POST /api/issues[/<id>]`(헤더 토큰, JSON, `issues.handle_api_*`)다. `promote <이슈> --yes`(이슈 #2294 판 C 3.6)는 개인 이슈를 팀 이슈로 올린다 — 이슈 상세 카드와 같은 `POST /issues/<id>/promote`(폼 토큰 + `confirm=1`)를 부르고 올리기는 콘솔 프로세스가 한다. `--yes` 가 없으면 요청 없이 거절하고, 세션 셸(출처 헤더에 세션이 실린다)이면 콘솔이 거절한다.<br>이슈와 프로젝트 조회는 이 CLI 와 `bin/project-brief` 가 정본이다. 화면 HTML 을 `curl` 로 긁지 마라. 긁기는 화면 markup 이 바뀌면 에러 없이 틀린 답을 낸다(근거와 예외는 [`console-screens.md`](console-screens.md) 「콘솔을 읽는 길」 절). | `bin/issue` 절 |
| `bin/issue-new` | **이슈 생성 CLI**(이슈 #164)다. 무인 세션이 부모 없는 이슈를 여는 길이다. size 는 필수이고(이슈 #703), owner claude 는 web 이 아니면 제안으로 접힌다. `--now`(이슈 #768)는 S 만 되고, 등록(`POST /issues/new`) 뒤 발사(`POST /issues/<번호>/spawn`)한다. `--parent N`(이슈 #841)은 N 밑에 만든다(부모가 없거나 닫혔으면 400). 이슈 조정자가 조각을 달 때 쓰고 `--now` 와는 같이 못 쓴다. 조각은 `coord-launch` 로만 뜬다. 요건 줄(이슈 #1556): `--req <요건 번호|none|new>` 는 새 이슈를 달 요건을 정하고 (`new` 면 새 이슈가 요건이 된다), `--requester`·`--recipient` 는 요청자와 받는 사람이다. 이슈에 묶인 세션이 연 이슈는 그 이슈의 요건에 자동으로 달리고, 어느 이슈에도 묶이지 않은 세션은 `--req` 없이는 열린 요건 목록과 함께 거절당한다. `--now` 와 `--req new` 는 같이 못 쓴다. `--repo <키>`(이슈 #1709)는 태그 `repo:<키>` 를 `--tags` 에 합쳐 달아 발사 자리와 push 깨움이 그 저장소를 따르게 한다. 등록부가 있는 머신은 모르는 키를 등록 전에 거절한다. `--repo` 를 안 주면 서버가 부모 이슈, 그다음 세션이 묶인 이슈의 `repo:` 태그를 잇는다(이슈 #2005, `repos.resolve_new_repo`). 그래도 못 정하고 저장소가 둘 이상 등록돼 있으면 세션의 등록은 저장소 키 목록과 함께 거절당한다. 사람 터미널과 묶이지 않은 배치 세션은 묻지 않는다. | `bin/issue-new` 절 |
| `bin/issue-req` | **요건 조작 CLI**(이슈 #1556)다. `promote <이슈>`(요건으로 올리고 후손과 그 세션이 만든 이슈를 단다), `attach <이슈> <요건>`, `detach <이슈>`, `set <요건> [--requester] [--recipient]`(`-` 는 비우기), `list` 를 `POST /issues/<번호>/req` 와 `GET /api/issues` 로 부른다. 화면 폼과 같은 `requirement.py` 함수를 탄다. | `requirement.py` 행 |
| `bin/req-digest` | **요건 묶어 읽기 CLI**(이슈 #1556)다. `bin/req-digest <요건 번호>` 가 `GET /api/issues/<번호>/req-digest` 를 읽어, 요건에 달린 이슈를 만든 순서대로 제목, 상태, 최신 리포트 판정 한 줄, 사람이 답한 결정을 평문 한 장으로 낸다. 요건이 아닌 번호를 주면 실패하고 달린 요건을 알려 준다. | `requirement.py` 행 |
| `bin/req-check` | **받는 사람 점검 입력·기록 CLI**(이슈 #1556, 합격선 전으로 #1975)다. 점검은 합격선을 제안하기 전에 받는다. `prepare <이슈> --out <새 폴더> [--plan] [--manual] [--captions] [--frames] [--demo-url] [--changes]` 가 `GET /api/issues/<번호>/req-context` 로 요건 한 줄·받는 사람·브리프·앞서 답한 물음을 읽어 `<폴더>/input/`(`request.json`, 결과물 사본 — `--plan` 은 받는 사람 쪽에서 본 이 판 계획 `plan.md` —, 앞서 답한 물음이 있으면 `answered.txt`, 끝으로 `files.txt`)을 만들고, 에이전트 `watchdog:recipient-checker` 에 넘길 글(입력 폴더와 결과 파일 `<폴더>/recipient-check.json`)을 찍는다. 받는 사람이 비었거나 계획·매뉴얼·대본·캡처가 하나도 없으면 멈추고, 서버가 `check_rounds`·`scoped`·`answered` 칸을 모르면 서버를 올리라며 멈춘다. 회차 상한에 닿았으면 입력을 만들지 않고 점검 없이 올리는 `issue-report … --commit` 명령을 찍는다. stderr 끝 줄의 처리 규칙(`feature_rule`)은 점검 출신 → 합격선 승인 뒤 → 마지막 회차 → 그 밖 네 갈래이고, 기능 물음을 합격선 승인 결정의 갈림길로 싣는 것은 그 밖(합격선 전 첫 점검)뿐이다. 일한 세션의 판정과 증거를 받는 인자는 없다. `record <이슈> <결과 파일>` 은 `POST /issues/<번호>/req-check` 로 보내 관제소가 형식을 보고 이슈 첨부(`recipient-check.json`, 설명 「받는 사람 점검 · 합격선 전/뒤」)와 요건 로그 한 줄을 남기게 하고, 그 응답 줄을 찍는다 — 리포트 묶음에 복사하지 않는다. `validate <파일>` 은 손으로 형식만 볼 때 `requirement.check_result` 를 돌려 종료코드로 낸다. `base <이슈>` 는 같은 맥락의 `last_commit`(비교본 기준 커밋, 첫 회차면 빈 줄)만 찍는다 — 세션이 토큰 파일을 직접 읽어 API 를 치지 않게. | `requirement.py` 행 |
| `bin/field-start` | **기술지원 시작 CLI**(이슈 #2022)다. `watchdog field-start <사이트> [--repo <키>] [--date YYYY-MM-DD] [--json]` 은 `POST /api/field/start` 를 한 번 보낸다(`config.cli_request`, 출처 헤더 동봉, 시한 90초). 출력은 `launched #N <URL> · 세션 <bg> · 살려 둠 켬` 또는 `existing #N <URL> · 세션 <bg> 이 살아 있다 — 새로 띄우지 않았다` 한 줄이고, 거절·실패는 사유(이슈를 만들었으면 번호)를 stderr 에 내고 1, 인자 오류는 2 다. | `bin/field-start` 머리말 |
| `bin/secretary-start` | **상시 비서 시작 CLI**(이슈 #20111)다. `watchdog secretary-start [--json]` 은 `POST /api/secretary/start` 를 한 번 보낸다. 출력 줄과 종료 코드는 `bin/field-start` 와 같은 꼴이다. | `bin/secretary-start` 머리말 |
| `bin/secretary-ledger` | **비서 원장 쓰기 CLI**(이슈 #20111)다. `bin/secretary-ledger <이슈> --file <원장.md>` → `POST /issues/<id>/secretary-ledger`(`issues.handle_secretary_ledger_api`). 표를 통째로 받아 구획을 갈아 끼우고 `[비서 원장] 갱신 — 열린 일 k개` 로그를 남긴다. 같은 표를 다시 보내도 남긴다(그 시각이 원장이 최신인지 재는 근거다). 상시 비서 이슈가 아니거나 형식이 어긋나면 400(파일 줄 번호와 사유), 닫힌 이슈와 마커 짝이 깨진 본문은 409 다. `--day` 는 하루를 접는다(「끝」 행을 세어 `[비서 하루]` 를 남기고 지운다). | 없음 |
| `bin/issue-launch` | **이슈 발사 CLI**(이슈 #1284)다. `bin/issue-launch <이슈> [--model M] [--effort E] [--force] [--no-skip-perms] [--no-notify] [--dry-run]` 은 화면 「발사」와 같은 `POST /issues/<id>/session` 을 한 번 보낸다. 크기와 상관없이 이미 있는 이슈를 띄운다. 권한 생략·알림은 발사 카드 초기 체크처럼 켜서 싣고, 모델·effort 를 안 주면 `/settings` 의 `launch.*` 가 정한다. 「판 짜기가 안 됐다」 카드만 돌아오면 `pf_force=1` 로 한 번 더 보낸다. 그 밖의 경고는 종료코드 3 으로 멈추고 `--force` 를 안내하고, 산 세션 가드 같은 거절은 1 이다. 카드 제목은 `config.PREFLIGHT_ADVICE`·`PREFLIGHT_UNREACHABLE` 한 자리에서 화면과 같이 온다. `issue-new` 는 `--now` 없이 등록하면 stderr 에 이 명령을 안내한다. | `bin/issue-launch` 머리말 |
| `bin/issue-followup` | 잔여 작업 후속 이슈 등록 CLI(이슈 #30)다. `/issues/<id>/handoff` 로 보낸다. parent_id 사슬을 잇고 태그와 프로젝트를 승계한다. **이슈에 합격선 구획(`bin/issue-scope`)이 있으면 기본이 이어붙이기로 뒤집힌다**(이슈 #487). 그때 새 번호는 `--outside`(합격선 밖 별건 — `판밖` 표식이 붙어 부모 트랙에서 빠진다, 이슈 #1799) 또는 `--replace`(이 이슈를 새 번호로 갈아탐 — 재해석 재등록, 표식 없이 부모의 다음 판이 된다)로 딴다. `--owner`, `--dep`(이슈 #703)은 새 이슈가 생겼을 때만 적용된다(이어붙이기 갈래는 부모를 안 건드린다). `--wait-until [<날짜>] --cond "<조건>" --pan <판>`(이슈 #1779 D3)은 그 판을 기다림으로 두고(날짜 없이 쓰면 28일 뒤), 남은 판이 모두 기다림이면 사건 `resv_on` 을 남기고 부른 세션의 정지를 예약한다. 판 장부가 없는 이슈면 `--pan` 을 빼고 쓰고, 날짜는 이슈 행에 적힌다(팀 이슈는 409). 이슈 상태는 안 바꾼다(닫힌 이슈만 진행으로 다시 연다). 그날 배치 잡 「판 깨우기」가 같은 이슈를 다시 띄운다. | `bin/issue-followup` 절 |
| `bin/issue-scope` | **이번 판 합격선 기록 CLI**(이슈 #487)다. 착수 세션이 사용자 승인 직후 한 번 부른다. `bin/issue-scope <이슈> "<합격선>" [--out "<밖 경계>"] [--run "<고객 실행 조건>"] [--avoid "<피하고 싶은 방식>"]`(두 칸은 고객 문서·고객 샘플·설계 판, 이슈 #1477 — `- 고객 실행 조건:`·`- 피하고 싶은 방식:` 줄로 구획에 실린다) → `POST /issues/<id>/scope`. 본문의 마커 구획(`<!-- 합격선:시작 -->`…)을 넣거나 교체하고 마커 밖 본문은 안 건드린다. 이 구획의 유무가 `issue-followup` 의 갈림길이다. 구획이 없으면 거동이 한 줄도 안 바뀐다(안전 하락). `--out` 이 없으면 서버가 경고만 내고 등록한다. | `bin/issue-followup` 절 |
| `bin/issue-split` | **새 분할 거절 CLI**(이슈 #1779 D10, 옛 판 사슬 등록은 이슈 #1016)다. 트랙 하나는 이슈 하나라 판을 새 이슈로 쪼개지 않는다. `bin/issue-split <이슈> [옛 인자 …]` 는 분할 실행 요청(`POST /issues/<id>/split` confirm=1) 하나만 보내고 서버 `handle_split` 의 거절 화면 글(「분할을 실행할 수 없다」)을 찍은 뒤 1 로 끝난다. 구획 쓰기와 머지 큐 조회는 하지 않고, 옛 인자(`--file`·`--plan`·`--dry-run`)는 읽지 않고 받아 넘긴다. 갈 길은 거절 글에 있다 — 장부 등록은 `bin/issue-milestone`, 판 상태는 `bin/issue-pan`. 이미 도는 옛 사슬은 옛 장치로 끝까지 간다. | `specs/2026-11-15-one-line-track-design.md` |
| `bin/issue-milestone` | 이정표 once 세션의 산출물 부착 CLI(이슈 #107 5항)다. `--file <md>` 로 본문 마커 구획을 교체하고 「판 짜기 완료」 폰 알림을 보낸다. 판 장부를 다시 등록하면 새 글에 상태 줄이 없는 판은 옛 장부의 같은 판 상태 줄을 옮긴다(이슈 #1779). 판이 여럿이어도 분할을 권하지 않는다 — 같은 이슈에서 판마다 머지로 잇는다. | 없음 |
| `bin/issue-dispose` | **판 밖 위임 처분 CLI**(이슈 #1963)다. `bin/issue-dispose <발견처> <이어서|등록만|기록만> "<요지·제목>" --why "<근거>" [--size <S|M|L>] [--body-file <본문.md>] [--dep] [--covered <번호>] [--for <이슈>.<번호>] [--repo <키>]` → `POST /issues/<id>/dispose`(urlencoded 본문). 「등록만」은 `--size`·`--body-file` 이 필수이고 「이어서」는 크기가 없으면 S 다. 「등록만」의 새 이슈는 발견처의 `repo:` 태그를 잇고 `--repo` 가 그보다 이긴다(이슈 #2005). 둘 다 없고 저장소가 둘 이상이면 서버가 400 으로 거절한다(종료 코드 1). 정책 검사와 효과는 서버(`disposition.act`) 몫이다. 종료 코드는 0(처분함)·3(서버 거절 409 — 거절 글을 표준 출력에 찍는다, 세션은 결정으로 묻는다)·1(그 밖)이다. 응답 글은 세션 자체 결정의 주소를 `결정 <발견처>.<번호>` 꼴로 담는다. | `disposition.py` 행 |
| `bin/coord-approve` | **이슈 조정자 자가 승인 CLI**(이슈 #1963 판 3)다. `bin/coord-approve <조정 이슈> <안k> "<조각 제목>" --size <S|M> --body-file <설명.md> --why "<합격선 안인 까닭>" [--dep <번호들>]` → `POST /issues/<id>/approve`(urlencoded 본문). 현재 이슈 조정자만 부른다. 검사와 효과는 서버(`disposition.approve`) 몫이다 — 꺼짐, 신원(이슈 조정자 칸의 `bg_id`), 발견처(열린 조정 이슈), 계획 승인(가장 최근 「계획 승인」 결정에 사람이 1번으로 답함, `plan_approved`), 상한, 위험(조정 이슈 태그와 조각 글), 크기(S·M — L 은 「크기」로 거절) 순서다. 통과하면 조정 이슈 밑에 표식 `hold:no-launch`·`위임대기` 를 박은 조각을 만들고 자체 결정 `새 조각 <안k> 승인` 과 `[위임 처분] 자가 승인 <안k> → #<새 번호> 「<제목>」` 줄을 남긴다. 원장은 고치지 않는다 — 응답이 원장과 `issue-scope` 를 쓰라고 알려 준다. 종료 코드는 0(만듦)·3(서버 거절 409 — 결정으로 묻는다)·1(그 밖)이다. | `disposition.py` 행 |
| `bin/issue-pan` | **판 상태 바꾸기 CLI**(이슈 #1779)다. `bin/issue-pan <이슈> <판> <상태 값…>`(값은 나머지 인자를 공백으로 이은 것: `진행`·`기다림 YYYY-MM-DD — 조건`·`끝남 <sha>`·`안 함 <이슈>.<순번>`·`없음`) → `POST /issues/<id>/pan?k=<판>`(raw 본문). 판 장부의 그 판 `상태:` 줄 한 줄만 바꾼다. 근거 대조는 서버(`pan_ledger.apply`) 몫이고 거절은 409 평문이다. | `pan_ledger.py` 행 |
| `bin/issue-merge` | 병합 등록 CLI(이슈 #70)이고 병합 once 세션이 부른다. `bin/issue-merge <id1,id2,…> "<제목>" --body-file <f>` → `/issues/merge`. 서버가 등록, 원본 완료, 롤백 박제를 한 번에 한다. 세션이 원본을 따로 닫으면 안 된다. | 없음 |
| `bin/issue-report` | 리포트 업로드 CLI 이고 세션이 부른다. `bin/issue-report <이슈> <파일> [제목] [--plain "<사유>"]` → URL 한 줄. **diff-report 산출물만 받는다**(generator 마커 게이트, 이슈 #238). diff 없는 작업도 `--proof` 로 정상 경로를 타고, 손글씨만 `--plain` 이다(사유가 제목에 박힌다). 요건에 속한 이슈(이슈 #1556)의 리포트는 서버 관문을 셋 중 하나로 지나야 올라간다(이슈 #1975): 그 이슈에 `req-check record` 점검 기록이 있고 `--commit <sha>`(이 회차 결과물의 커밋, 다음 비교본의 기준)를 주거나, 배포 전에 뜬 세션의 옛 절차대로 `--assets <폴더>` 뿌리의 `recipient-check.json` 과 `--commit <sha>` 를 함께 싣거나, `--no-visible-change "<이유>"` 를 준다(이유는 이슈 로그 `[점검 생략]` 한 줄). 점검이 없으면 거절문이 `req-check record` 를 먼저 안내한다. `--commit` 은 CLI 가 올리기 전에 저장소(`--repo`, 안 주면 지금 자리·`--assets`·EdgeSquare 메인 체크아웃)에서 찾아 40자로 풀고, 없으면 고칠 명령을 찍고 거절한다(이슈 #1822 — 없는 sha 가 다음 회차 `req-check base` 를 깨뜨렸다). | 없음 |
| `bin/issue-close` | 이슈 닫기 CLI 이고 세션이 마지막에 부른다. `bin/issue-close <이슈> ["요약"] --end <완료\|절단\|인계> [--keep-session]`. 완료 전이(종료 유형 필수, 이슈 #703, 빠뜨리면 유예 없이 409), 결정 로그, **자기 세션 정리 예약**(120초 뒤)을 한다. | `bin/issue-close` 절 |
| `bin/issue-commit` | 커밋 등록 CLI(이슈 #139)이고 큐를 안 타는 커밋용이다. `bin/issue-commit <이슈> [<git log 리비전 인자>…] [--repo <경로>] [--branch <이름>]` → `POST /issues/<id>/commits`. 리비전 인자 기본값은 `-1 HEAD` 다. | `bin/issue-commit` 절 |
| `bin/issue-log` | 결정 로그 CLI(이슈 #107 3항)다. 세션이 `[기본값 적용]`, `[결정 필요]` 를 남기는 길이다. `bin/issue-log <이슈> "<한 줄>"` → 기존 POST /issues/<id>/log. | 없음 |
| `bin/issue-ask` | **결정 하나를 칸마다 받아 올리는** CLI(이슈 #2373)다. `--title`·`--goal`(이 이슈가 하려는 것 한 문장 — 안 주면 `/api/decisions` 로 앞 결정의 목적 줄을 물려받고, 없으면 거절, 이슈 #2416)·`--bg`(배경 줄, 여러 번)·`--see "<라벨> => <주소|파일 절대경로>"`(볼 것 링크, 여러 번 — 절대경로는 `bin/esq-view` 의 `resolve` 로 관제소 `/code` 주소로 바꾼다)·`--opt "<보기> => <결과>"`(여러 번)·`--pick`·`--why`·`--wait`·`--note`(사람에게 알릴 말, 여러 번)와 판 밖 등록의 `--register --size --spots --impact --basis --evidence` 를 받아 `decisions.compose_decision` 이 정해진 한 줄로 조립한다. 올리기 전에 그 줄을 화면과 같은 파서(`parse_decision`·`decision_model`·`bg_lines`)로 되읽어 입력 배열과 같은지 대조하고, 다르면 올리지 않고 어느 칸을 어떻게 고칠지 힌트를 찍는다(종료코드 1). 제목·목적·보기(`--wait` 면 이유도)의 이슈 안 이름(①~⑳·`묶음 N`·`판 N`·`머지 큐 N`·`덧붙임 N`, 세는 말이 뒤따르면 수로 본다)과, 볼 것을 말하는데 링크가 없는 결정도 거절한다(이슈 #2416). 저장 꼴은 `issue-log` 와 같은 한 줄이라 알림·닫기 게이트·이월은 그대로다. `--note` 줄은 결정보다 먼저 올라가 카드의 「세션이 함께 남긴 글」(`decisions.CTX_SOURCES`)에 선다. `--note` 가 있으면 그 전에 `POST /issues/<id>/log/check` 로 결정이 거절될지 묻고, 거절이면 아무것도 남기지 않는다(그 길이 없는 옛 콘솔의 404 는 그냥 올린다, 이슈 #20059). 묶음 결정은 이 길 밖이다(`issue-log`). | 없음 |
| `bin/issue-decisions` | 미응답 결정 당겨읽기 CLI(이슈 #404)다. 발사 프롬프트에 실린 로그 10건이 전부이던 것을 세션이 도중에 다시 물을 수 있게 한다. `bin/issue-decisions [--pending] [<이슈번호>]` → `GET /api/decisions` JSON. 결과의 `addr`(`<이슈>.<번호>`)를 그대로 `bin/issue-answer` 에 넘긴다. | 없음 |
| `bin/issue-answer` | 결정 답 CLI(이슈 #404)다. 세션이 대화로 받은 답을 옮겨 적거나 기본값 진행을 기록하는 길이다. `bin/issue-answer <이슈>.<번호> <선택지번호\|자유서술> [--via-session TEXT] [--session-default] [--reopen]`, 또는 `bin/issue-answer <이슈> --all-default` 이고 `POST /decisions/<id>/answer\|reopen` 으로 간다. `--via-session` 은 사용자가 실제로 답했을 때만 쓴다(출처 `user-via-session`). `--session-default` 는 답을 못 받아 기본값으로 넘겼다는 사실을 기록한다(되돌림 구역 7일). **둘을 섞으면 기록이 거짓말이 된다.** | 없음 |
| `bin/issue-decided` | **세션이 스스로 정한 갈림길** 기록 CLI(이슈 #457)다. 물음 없이 답만 있는 유일한 경우다. `bin/issue-decided <이슈> "<갈림길>" --chose "<고른 길>" [--over "<안 고른 길>"…] [--why "<근거>"]` → `POST /issues/<id>/decided`. `issue-answer --via-session` 과 섞지 마라. 그쪽은 사용자의 답을 세션이 옮겨 적는 것이고(출처 `user-via-session`), 이쪽은 세션이 직접 정한 것이다(출처 `session-decided`). 섞으면 기록이 거짓말한다. 만들기와 닫기가 한 요청인 이유는 로그 경로(`[결정 필요]` 접두)를 타면 '답해달라' 폰 알림이 갔다가 곧바로 닫히는 거짓 알림이 되기 때문이다. 되돌림 구역은 7일이다. | 없음 |
| `bin/issue-wait-decision` | **결정 재개 표식** CLI(이슈 #580)다. 사용자 결정을 기다려야 해서 멈추는 세션이 멈추기 직전에 부른다. `bin/issue-wait-decision <이슈> [--off]` → `POST /issues/<id>/wait-decision`(폼 토큰, `by=session`). 표식(태그 `wait:decision`)이 달린 이슈는 사람이 마지막 열린 결정에 답하면 `batch.resume_on_decision` 이 세션을 한 번 띄운다. 열린 결정이 없거나 다는 사이 답이 오면 409 다. 그때는 멈추지 말고 `bin/issue-decisions <이슈>` 로 답을 읽는다(`--pending` 은 답한 결정을 숨긴다). 답을 기다리며 폴링하는 동안에는 달지 마라(재발사 가드에 안 보일 수 있다). | [`console-screens.md`](console-screens.md) `/decisions` 절 |
| `bin/backfill-decisions` | 옛 `[결정 필요]` 로그를 `issue_decision` 으로 옮기는 이관 CLI(이슈 #404)다. 관제소 호스트에서 로컬 DB(`tracker.DB_PATH`)를 직접 연다. 그렇게 여는 것은 `batch.py`(와 #742 에서 걷은 옛 `nightly.py`) 다음 세 번째다. `bin/backfill-decisions [--dry-run]`. `decisions.backfill` 이 멱등(`idx_decision_log` 유니크)이라 재실행이 안전하고, `--dry-run` 은 sqlite3 backup API 사본에서만 돈다. | 없음 |
| `bin/console` | **범용 화면 POST CLI**(이슈 #240 E3-23)다. `bin/console post <경로> [키=값 …] [--dry-run]`. | `bin/console` 절 |

사용법 줄이 긴 두 CLI 다. 원래 표 안에 있던 줄이라 `\|` 는 `|`(또는)로 읽는다.

```
bin/issue-new "<제목>" --size <S|M|L> [--body <텍스트> | --body-file <경로>] [--tags a,b] [--owner me\|claude] [--dep 367,375] [--now] [--parent N] [--repo <키>]
bin/issue-followup <부모> "<제목>" [--body-file …] [--no-launch] [--outside "<왜 밖인지>" | --replace "<왜 갈아타는지>"] [--size <S|M|L>] [--owner me\|claude] [--dep 367,375] [--wait-until [<YYYY-MM-DD>] --cond "<조건>" [--pan <판>]]
```

#### 코드 화면

| 파일 | 책임 | 상세 |
|---|---|---|
| `codeopen.py` | **워크트리 슬러그 → code-server 열기 URL**(`/o/<슬러그>` → 302)이다. statusline 이 낼 수 있는 폭은 몇 칸인데, code-server 의 열기 URL 은 workspace 와 payload 가 URL-encode 돼 200자를 넘는다(`bin/esq-open` 계약). 그래서 짧은 것(워크트리 이름)만 싣고 조립은 여기서 한다. | `codeopen.py` 절 |
| `codepick.py` | **code-server 워크트리 선택 창**(`/o`, 이슈 #1015)이다. 저장소 탭(←→)과 최근 순 목록(↑↓, Enter/Space, 1~9)으로 고른다. 목록은 본체가 맨 위, 다음이 브랜치 워크트리, 끝이 「기타」(detached)다. 정렬은 reflog 본문 시각(첫 줄과 끝 줄 중 늦은 쪽)으로 한다. 파일 mtime 은 저장소 이전이나 일괄 작업으로 수십 개가 같은 분으로 뭉친다(2026-10-12 실측). 드로어 「바로가기」의 code-server 항목(`g k`)이 이리 온다. 바로가기 글자는 `ui.EXT_HOTKEY_DEFAULTS` 와 `hotkeys.slots()` 에 있다(팔레트용 `screens()` 와 따로). 이슈 #1374 로 맨 위에 찾기 칸(`name=q`, 치는 대로 거름)이 서고, 개인 모드에서는 받기 상태 줄, 원격 보기 줄, 팀원 요약 줄, 팀원 브랜치 묶음과 내 원격 브랜치 묶음이 더해졌다. 원격 줄을 누르면 변경 화면이고, 원격 보기를 바꾸는 것은 줄 안 단추(POST) 하나다. 원격 보기 워크트리는 「기타」에서 빠져 원격 보기 줄이 된다. | [`console-screens.md`](console-screens.md) 「`/o` 찾기 칸과 원격 브랜치」 |
| `gitlog.py` | **커밋과 범위 뷰**(`/git/<repo>/<rev>`, 이슈 #331)다. 폰에서 IDE 없이 커밋 1건, 범위, 머지 커밋을 읽는다. | `gitlog.py` 절 |
| `diff-report/` | **결과 리포트 도구**(세션 리포트, 증거 자리, 캡처)다. 콘솔은 그 렌더 함수(`render_diff` 등)를 `gitlog`·`codeview` 의 `DIFF_REPORT_DIR`(`WD_DIR/diff-report`)에서 싣고, 배포 사본도 `diff-report/*.py`(테스트 빼고)를 옮긴다(이슈 #1052). 저장소의 옛 자리 `tools/diff-report/` 는 디렉터리로 남아 테스트가 아닌 열한 개를 새 자리의 파일 심링크로 둔다. `serve` 의 서빙 자리 `served/`·`.run/` 은 `~/.watchdog/diff-report/` 아래다(이슈 #1106 — 옛 자리의 지난 리포트는 첫 `serve` 가 옮겨 싣는다). 테스트 레인은 `bin/claude-test` 의 `diff-report` 다. | [`diff-report/CLAUDE.md`](../diff-report/CLAUDE.md) |
| `claude-plugin/`·`.claude-plugin/` | **세션 쪽 플러그인 `watchdog`**(5단계 판 B, 이슈 #1106)다. 관제소가 띄운 세션이 쓰는 스킬 셋(`session-report`·`handoff`, 현장 기술지원 하루를 후속으로 정리하는 `field-wrapup` — 이슈 #1934, 자료 모음·요건 본문 구획·사이트 회신 초안은 `bin/field-wrapup`), 에이전트 셋(`independent-checker`, 받는 사람 점검의 `recipient-checker` — 이슈 #1556, 도구는 Read·Glob·Write 뿐, T3 머지 전 리뷰의 `code-reviewer` — 이슈 #2294 판 D 후보 7, 작성자 개인 에이전트에서 이 호스트 사실을 뺀 사본), 훅 아홉(팀 규칙 `team-rules.py` 는 이슈 #2294 판 D — SessionStart `startup\|clear\|compact`·SubagentStart 에 `rules/team-rules.md`(결정 2294.21~35 의 「넣는다」만 추린 열 절, 8,000자 이하) 를 JSON 으로 싣고 관제소가 없어도 낸다, 끄기 `WATCHDOG_TEAM_RULES=off`, `hooks/hooks.json` — 권한 요청 폰 답 `perm-ask.py` 와 heredoc 안 `$$(` 막기는 이슈 #1992, 관제소 멈춤 문 `session-stop-gate.sh`·`session-stop.py` 는 이슈 #2112 — PreToolUse 매처 없이 표식 파일 확인 하나, 표식이 있으면 deny + `continue:false`, 표식 뒤 사람이 친 글로 연 턴만 문이 푼다. SessionStart 의 `session-issue-context.py` 가 관제소 있는 머신에서 `<session-ctl>/<sid>/cap` 에 문 판 번호를 쓴다), 명령 셋(`handoff-relay`·`ctx`, 그리고 관제소 트리의 디스패처로 넘기는 `watchdog` 심)을 Claude Code 플러그인으로 싣는다. 트리 뿌리의 `.claude-plugin/marketplace.json` 이 `./claude-plugin` 을 가리키는 디렉터리 마켓이라 발행 레포에서도 같은 꼴이다. 디렉터리 마켓 플러그인은 배포 사본 자리에서 그대로 실린다(판 D 3.5) — 배포가 `claude-plugin/` 을 바꿔 끼우면 이미 도는 세션의 훅도 새 스크립트를 부르므로 **훅 스크립트는 옛 세션의 입력 꼴도 받게 짓는다**. 플러그인 자리가 관제소 트리라는 보장은 없어 관제소는 `watchdog` 명령 자리에서 찾는다(`lib/wdtree.py` — PATH, 그다음 홈 아래 `.local/bin` 링크. 비로그인 셸은 PATH 에 그 자리가 없을 때가 있다) — 못 찾으면 훅은(팀 규칙 훅만 빼고) 출력 없이 0 이다. 테스트는 `tests/test_claude_plugin.py`·`test_plugin_relay.py`·`test_plugin_ctx.py`·`test_session_stop_gate.py`. | 판 B 계획 「플러그인 `claude-plugin/`」 절 |
| `codecache.py` | **ref 스냅샷 캐시**(이슈 #341)다. `git archive <sha>` 로 `~/.watchdog/code-cache/<repo>/<sha>/` 에 푼다(이진 제외, 1.3초, 340MB). ripgrep 검색(`grep`, `path_hits`, `mark`)은 6~51ms 다. | `codecache.py` 절 |
| `codeview.py` | **코드 탐색 `/code`**(이슈 #341)다. 임의 ref 즉시 검색(`CODE_JS` 150ms 디바운스와 순번), 뷰어 5종, 파일 기준 log/blame/pick/diff 가 있다. repo 는 키만, ref 는 단일형만(괄호 든 원격 이름은 목록 소속 대조로만, 이슈 #1374), path 는 `.files` 안만 받는다(fail-closed). 화면은 읽기 전용이다. 코멘트 보내기는 `codesend`, 받기(`/code/fetch`)는 `fetchstate`, 본 기록 POST(`/code/seen/*`)는 `codeseen` 몫이다. 이슈 #1374 로 랜딩이 찾기 칸 하나와 묶음(기준·팀원·내 워크트리·다른 브랜치·최근 연 스냅샷·파일)이 됐고, 같은 이름 로컬이 없는 원격 브랜치의 변경 화면은 비교 칸(본 뒤 올라온 것·마지막 커밋·갈라진 뒤)과 본 기록을 갖는다. | `codeview.py` 절 |
| `pathrule.py` | **경로 규칙**(이슈 #2294 판 B 3.1) — 상대 경로 정규형(`norm_path`·`NotFound`, `gitlog.NotFound` 와 한 클래스)과 내어 줄 타입 표(`IMAGE_TYPES`·`PREVIEW_TYPES`·`_ext`). 화면이 없다. `codeview` 가 다시 내보내고 리포트 묶음이 쓴다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `remotebranch.py` | **ref 전체 목록과 팀원 판정**(이슈 #1374)이다. `gitlog.REV_RE` 로 거르기 앞의 `for-each-ref` 전체(`all_refs`, 30초 캐시)를 찾기 목록으로 쓰고, 괄호 든 원격 이름은 이 목록에 정확히 있을 때만 연다(`listed`). 팀원 브랜치 판정(`teammates`)과 정렬, 받은 시각(`fetched_at`, reflog), 손맛 값(spec 5.8)을 한 곳에 둔다. | `remotebranch.py` 절 |
| `fetchstate.py` | **받기 번호·상태·결과**(이슈 #1374)다. 머지 큐 받기와 같은 명령·같은 캐시를 지나는 받기를 저장소마다 한 수열로 센다. /o·랜딩·변경 화면의 받기 상태 줄과 조각(`/code/fetch-state`), 「지금 받기」(POST `/code/fetch`)와 결과 문장을 맡는다. | `fetchstate.py` 절 |
| `codeseen.py` | **본 기록과 본 뒤 범위**(이슈 #1374)다. 트래커 표 `code_seen`·`code_seen_hold` 에 원격 브랜치 변경 화면이 그린 끝 sha 를 적고, 본 뒤 범위(`resolve_range`)·나누기(`split`)·셈(`compute_counts`, `/code/seen-counts`)을 계산한다. 저장소에는 쓰지 않는다. | `codeseen.py` 절 |
| `remoteview.py` | **원격 보기 워크트리**(이슈 #1374)다. 저장소마다 하나(`<등록 경로>/.worktrees/remote-view-<키>`, detached)를 바꿔 쓰고, 바꾸기 진행 작업(받기 → 판정 → 세기 → 확인 기다림 → 보관 → 바꾸기)과 진행 화면·보관한 편집 화면·그 주소(`/o/remote-view/<키>/…`)를 맡는다. 보관은 전용 ref `refs/watchdog/remote-view/<키>/keep/<n>` 이다. | `remoteview.py` 절 |
| `codetrace.py` | **코드 추적 계산**(이슈 #749)이다. 커서 낱말의 정의(`defs`), 사용처(`refs`), 구현(`impls`), 상위(`supers`) 결과 행을 심볼 색인(상속 레인 `E` 포함)과 낱말 검색으로 만든다. 메서드 단위 구현과 상위는 추적 쪽 Java 선언 판정(`_method_decls`)을 E 로 닿은 파일과 보고 있는 파일에만 쓴다(색인 M 레인은 그대로). 상한은 100 이고 보고 있는 파일이 먼저다. 주소와 HTML 은 `codeview.render_trace` 몫이고, 이 모듈은 `codeview` 를 import 하지 않는다. | [`console-screens.md`](console-screens.md) |
| `codeinbox.py` | **코드 코멘트 우편함**(이슈 #746)이다. `/code-inbox` 가 세션에 보내는 코멘트의 저장 형식, 집기(`post`/`claim`), 청소(`sweep`)의 SOT 다. 받는 쪽 전역 훅 `hooks/code-inbox.py` 가 이 모듈을 그대로 가져다 쓴다. | [`console-screens.md`](console-screens.md) |
| `codesend.py` | **`/code-inbox/send` 보내기**(이슈 #746)다. 세션과 이어 띄우기 대상 판정(`targets`), 쓰기(`send`)를 이 한 곳에 모은다. `codeview` 는 계속 POST 0 이다. | [`console-screens.md`](console-screens.md) |
| `livediff.py` | **라이브 관전 `/live`**(2026-09-07)다. 워크트리가 지금 무엇을 바꾸는지를 목록이 아니라 내용으로 보인다(코드는 diff, 그림은 이전과 지금 두 칸).<br>기준선은 HEAD 가 아니라 `merge-base <trunk> HEAD` 다. 커밋분과 미커밋분을 한 번에 보려는 것이고, HEAD 만 보면 세션이 커밋하는 순간 화면이 빈다. 갈래는 둘이다(`?view=wt` 는 HEAD 대비). 경로 허용목록은 그 갈래의 변경 집합이다.<br>폴링은 무기한이되 지문이 바뀐 뒤에만 조각을 갈아 끼운다. 목록은 `/live?fp=1` 로 10초마다, 파일은 `/v?p=<경로>` 로 파일 단위 2초마다 본다. 남의 파일 변경에 갈리면 가로 스크롤을 잃기 때문이다. 그림 URL 엔 지문을 실어 브라우저 메모리 캐시를 깬다. 세션 배지는 `claude agents --json` 의 `cwd` 로 단다. 읽기 전용(POST 0)이다. | [`console-screens.md`](console-screens.md) |
| `links.py` | **화면 입구 빌더**(이슈 #715, 바로가기 묶음 #1119)다. 브랜치 하나를 「지금 볼 수 있는 화면」 목록으로 바꾼다. `branch_entries(repo, branch, base, state=, merge_sha=, branch_map=, worktrees=)` 가 바로가기 묶음 [(라벨, href, 아이콘)]을 낸다. 「코드」(`difference`)는 머지 전 `/code/<repo>/<ref>/changes[?base=]`, 머지 뒤 머지 커밋 `/git/<repo>/<sha>` 다. 「code-server」(`edit`, `/o/<슬러그>` — `codeopen.url`)와 「관전」(`remove_red_eye`, `/live/<슬러그>`)은 그 브랜치를 이 저장소 워크트리가 정확히 하나 잡고 있을 때만이고, code-server 는 주소(`config.CODE_SERVER_BASE`)가 있을 때만이다. 라벨과 아이콘은 `CHANGES_LABEL`·`EDIT_LABEL`·`WATCH_LABEL` 과 `ICON` 한 벌이라 호출부가 문자열을 베끼지 않는다.<br>이슈에서 브랜치를 얻는 `branch_of_issue(conn, iid, probe=)` 는 `BranchOf(repo, branch, base, state, worktree, merge_sha)` 를 낸다. 근거는 머지 요청(가장 최근 행, `state` 는 그 요청 상태), `issue_commit.branch` 가 정확히 하나일 때, 워크트리 폴더 이름(`workledger.issue_of_folder`)이 저장소를 가로질러 정확히 하나일 때 순이다. 저장소 키는 `gh_repo` 를 `gitlog.GH_TO_KEY` 로 되접어 얻고 모르면 안 준다. 관전 슬러그는 `livediff.worktrees()` 에서 되찾는다. basename 으로 지어 내면 저장소 간 이름이 겹칠 때 404 가 난다(`codeview._live_wt` 와 같은 판단).<br>git 을 띄우는 조회는 셋이고 `Probe` 가 화면 한 장에 한 번씩만 부른다. 브랜치 맵 `branch_map_for(repo)` 와 폴더 맵 `folder_map_for(repo)` 는 `codeview` 의 30초 캐시를 그대로 쓰고(캐시를 한 벌 더 두면 두 화면이 서로 다른 시점의 워크트리를 본다), 허용목록 `worktree_index()` 는 캐시 없는 `livediff.worktrees()` 를 한 번 푼다. 안 넘기면 행마다 저장소 수만큼 `git worktree list --porcelain` 이 뜬다(실측: `/merge?all=1` 12행에서 24회).<br>기준선 브랜치엔 입구가 하나도 없다(저장소 기본 브랜치이거나 받은 base 와 같을 때). 소비자는 이슈 상세 머리 카드, 흐름 행 ⋯ 메뉴와 상세 패널(`flow.attach_shortcuts`), 머지 큐 카드(`merge_queue._screen_links`), 세션 목록 관전 링크다. | [`console-screens.md`](console-screens.md) 「브랜치 바로가기」 |

#### 검색

| 파일 | 책임 | 상세 |
|---|---|---|
| `indexer.py` | **본문 색인기**(이슈 #1382)다. `config.SEARCH_DIR/search.db`(기본 `~/.watchdog/search`)를 짓고 맞추는 유일한 쓰는 쪽이다. 원천은 tracker(3초), 리포트(10초), 관제소 문서(60초), 매뉴얼(60초, 콘솔 프로세스만), 플러그인 파일 갈래(60초), talk 캐시 꼬리(30초), 심볼(15초, edge 저장소 develop 의 `git archive` 에서 짓는다)이다. 주체는 콘솔의 데몬 스레드이고, `talk-index.service` 의 `indexer.py once` 가 백업이다. 둘은 `SEARCH_DIR/.lock` flock 하나로 갈린다. tracker 바뀜은 스레드가 들고 사는 읽기 전용 연결의 `PRAGMA data_version` 으로 가르고, 바뀐 행은 tracker.db 의 바뀜 일지(`search_journal`)로 찾는다(이슈 #2142). 스레드의 회차는 원천마다 1초(`SLICE_SEC`) 예산이라, 긴 원천(첫 대화 들이기)은 들인 데까지 남기고 다음 틱에 잇는다. 색인 파일은 처음 맺은 (검색 폴더, tracker) 짝을 `pair` 표에 적고 같은 폴더에서 다른 tracker 로는 쓰지 않는다 — 스레드는 이유 한 줄을 남기고 멈추고 `once` 는 2 로 끝난다(이슈 #2152). | 「본문 색인」 절 |
| `textindex.py` | **본문 색인 질의**(이슈 #1382)다. `search.db` 를 `mode=ro` 로 읽기만 한다. 덩어리마다 낱말 접두 AND, 3자 이상 덩어리의 trigram 부분문자열, 등급(0~4)과 bm25(8, 2, 0.3), 상한 있는 질의(`TITLE_K`·`BODY_K`·`TRI_SCAN`·`TRI_CHECK`·`SHORT_K`)를 낸다. 마감과 취소는 progress handler 로 본다. 문서 종류(`doc:<묶음>`, 이슈 #2203)의 상태·본문·매뉴얼 제공자 유무는 `doc_state`·`doc_body`·`manual_on` 이 읽는다. | 「본문 색인」 절 |
| `searchstream.py` | **`/search/stream` 기여자 흘려보내기**(이슈 #1382 1단계, #1409 2단계)다. 기여자(jump, name, text, doc, talk, session, code, branch — 2단계에서 `name` 이 1단계의 file·symbol 을 대신했고, `doc` 는 이슈 #2203 의 문서 기여자다) 가운데 빠른 줄(jump, name, text, doc, talk)을 먼저 띄우고, 나머지는 빠른 줄이 끝나거나 `FIRST_WAIT_MS` 가 지나면 띄운다. 끝나는 순서대로 NDJSON 조각을 낸다. 기여자마다 마감이 있고 같은 `cid` 의 더 새 `gen` 이 오면 멈춘다. 이름 조각은 자판 변환·오타 안내(`note`)를 싣고, 모든 행에 그 사람의 `mru`·`picked` 를 채운다. 검색 창(`web/searchwin.js`)이 이 경로만 쓴다. | 「본문 색인」 절, [`console-screens.md`](console-screens.md) 「`/search/stream` 흘려보내기」 |
| `namematch.py` | **이름 매처**(이슈 #1409 T1)다. IntelliJ MinusculeMatcher 의 포트로 등급 0~6(같음·앞머리·낱말 머리 잇기·낱말 머리 포함·낱말 속·경로만·한두 글자 다름)과 낱말 머리 잇기의 빈틈(`gap`)을 낸다. 질의 안쪽 대문자는 낱말 머리나 이름 쪽 대문자에만 맞고, `/` 가 든 낱말은 경로 끝·경계에, `*` 는 글롭으로 읽는다. 오타(Damerau-Levenshtein 1~2)는 다른 등급이 0건일 때만이다. | 계획 `plans/2026-11-02-search-v2-p2-1409.md` 결정 3·결정 이력 1~5 |
| `hangul.py` | **두벌식 자판 변환·초성**(이슈 #1409 T2)이다. 한글 낱자·음절 ↔ 영문 자판 글자를 양쪽으로 바꾸고(`ㅇㄷㅍ` ↔ `dev`), 한글 제목의 초성열을 낸다. 이름 색인이 원 질의가 비거나 약할 때 바꾼 말로 다시 찾는 데 쓴다. | UX 결정 14·50 |
| `nameindex.py` | **이름 색인**(이슈 #1409 T3)이다. 콘솔 프로세스 메모리의 `NameIndex`(파일·심볼·DDL 테이블·설정 키·이슈 제목·관제소 화면, 개인 모드 약 18만 항목)를 글자 비트로 후보를 좁혀 `namematch` 로 매긴다. 짓고 내거는 쪽은 색인기 스레드(`names` 원천)뿐이고 검색 경로는 `current()` 로 읽기만 한다. 같은 이름의 사본은 원본 행에 「사본 N곳 더」로, edge 의 `.java`·`.xml` 파일 행은 같은 경로의 타입·화면 행으로 접는다. 자판 변환·초성·오타 갈래가 여기 있다. | 계획 결정 1·2, 결정 이력 21~28·34 |
| `namesrc.py` | **이름 원천**(이슈 #1409 T4)이다. edge develop 추적 파일·심볼 파일·DDL·설정 키, 이슈, 관제소 화면(메뉴 밖 「프로젝트」·「내 메뉴」도, 이슈 #2348 판 2), claude-home 추적 파일·Python def, 저장소 밖 허용 자리(`config.SEARCH_PLACES`), 관제소 문서 제목(조각 `docs`, 이슈 #2203 — 키 `doc:<파일>`, 절 머리는 싣지 않는다)을 조각으로 읽어 이름 항목을 만든다. 색인기만 부른다 — 검색 경로가 import 하면 `tests/test_talk.py` 그물이 빨개진다. | 계획 결정 2, 결정 이력 29~33 |
| `changesrc.py` | **브랜치·워크트리 변경분 모으기**(이슈 #1722)다. develop 에 안 들어간 브랜치(같은 커밋의 로컬·원격 ref 는 한 자리)와 `.worktrees/` 워크트리의 커밋 안 된 변경에서 바뀐 줄만 남긴 사본(슬롯)을 `SEARCH_DIR/changes/` 에 짓고 목록 `manifest.json` 을 바꿔 건다. 색인기 원천 `changes`(60초, 개인 모드만)만 부른다 — 검색 경로가 import 하면 `tests/test_talk.py` 그물이 빨개진다. 모든 git 은 `--no-optional-locks` 다. | spec D1~D6 |
| `branchsearch.py` | **브랜치·워크트리 변경분 검색 쪽**(이슈 #1722)이다. `SEARCH_DIR/changes/manifest.json` 과 슬롯을 읽기만 한다(목록은 파일이 그대로면 지난 객체를 그대로 낸다). | spec D1·D7·D11 |
| `searchrank.py` | **순위 열쇠**(이슈 #1409 T5)다. UX 결정 12 의 ①~⑩(바로 가기, 고른 항목, 정확 일치와 질의 꼴 종류 순, 등급, 빈틈, 최근성, 종류 순, 시험·증적 경로 뒤, 갱신 시각, 짧은 이름)을 행 칸만으로 정하는 사전식 열쇠 `key(row, qshape, promoted)` 다. 화면의 `web/search.js` `rankKey` 와 같은 고정 표(`tests/fixtures/search_rank_cases.json`)로 맞춘다. | 계획 결정 6, 결정 이력 15~17 |
| `searchpreview.py` | **검색 창 미리보기 몸통**(이슈 #1409 T11)이다. `GET /search/preview` 가 고른 행의 칸(`key`·`href`·`line`·`q`)으로 종류별 몸통을 낸다 — 코드·글은 `git cat-file` 로 맞은 줄 위아래 6줄(256KB 넘으면 크기만), 저장소 밖 자리는 `fileview.resolve` 의 그물을 지난 파일만, 이슈는 상태·본문 앞 220자·마지막 기록 한 줄, 관제소 화면은 경로다. 머리(이름·Enter 가 여는 곳·단추)는 화면이 그린다. | [`console-screens.md`](console-screens.md) 「입구는 창 하나다」 |
| `searchui.py` | **검색 창 아이콘 표**(이슈 #1409)다. UX 10절 「아이콘 표」의 자리 → 아이콘 이름이고, `icon_scan` 이 이 표를 읽어 폰트 재생성의 입력으로 삼는다(결정 62). | [`icons.md`](icons.md) |
| `web/infind.js` | **화면 안 찾기**(이슈 #20007 판 2)다. `window._inf` 하나(`prime`·`find`·`row`·`name`·`lazy`·`land`·`hide`·`onRecount`·`state`) — 맨 위 층(열린 시트·대화창, 없으면 본문)의 글을 블록 단위로 이어 붙여 색인하고(셸 머리·서브탭·하단 탭·서랍·FAB·창 층은 뺀다, 닫힌 `<details>` 안은 넣는다), 고른 자리로 데려가 칠하고(Custom Highlight `wd-find`·`wd-find-cur`) 화면 아래 찾은 자리 칩을 세운다. 셸 번들(`SHELL_JS_PARTS`)에서 `ui.SEARCHWIN_JS` 바로 앞 조각 `ui.INFIND_JS` 다. 계약은 `specs/2026-12-06-screen-find-pan2-plan.md` 「`window._inf` 계약」. | 시안 판단 `specs/2026-12-06-screen-find-mockups/decisions.md` |
| `fileview.py` | **`/f/<자리>/<경로>` 파일 보기**(이슈 #1409 T7)다. 자리 이름 → 경로는 `config.SEARCH_PLACES` 한 곳(`@edge/…` 는 edge 저장소 자리 아래). 상대 경로의 `..`·`.`·빈 조각, 자리 뿌리 아래의 심볼릭 링크(자리 안을 가리켜도), 뿌리 밖으로 풀리는 실제 경로는 403이고, 마지막 조각은 `O_NOFOLLOW` 로 연다. 정규 파일만 연다. 글 파일(UTF-8, NUL 없음, 2MB 이하)은 `/code` 와 같은 줄 번호 뷰어, 그 밖은 내려받기(영상·비트맵·PDF 는 inline, SVG 는 내려받기)다. | 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.7·9.3 |
| `searchrecent.py` | **통합검색 사람별 기록**(이슈 #1409 T6)이다. tracker 표 셋(`search_open`·`search_query`·`search_click`)을 `POST /search/open` 한 곳이 한 거래로 쓰고(`record_open`), `sweep(now)` 이 보존 기간(연 것 사람마다 500건·90일, 찾은 말 50건, 클릭 180일)을 넘는 행을 지운다. 사람 열은 NULL 이고 옛 `code_recent`·`code_query_recent` 를 씨앗으로 합친다. `mru`(최근성 반감기 30일 + frecency `exp(-age/14일)`)와 `picked` 는 흘려보내기가 질의 시작 때 한 번 읽는다. 고른 항목 문턱(`PICKED_MIN` = 서로 다른 창 3, 14일, 앞머리 2자, 마지막에 연 항목)은 창이 열릴 때 읽는 사본(`picks_snapshot`)에 `promoted` 를 적용한다. | UX 판단 `specs/2026-10-30-search-everywhere-consult/ux/threshold-1409/decisions.md` |
| `search.py` | **통합검색**(이슈 #68 → 승격 #346 → 지나간 일 #619 → 본문 색인 #1382 → 창 하나 #1409)이다. 관제소 갈래(이슈, 프로젝트, 결정 로그, 리포트, 플러그인 파일 갈래)와 대화 1층은 본문 색인을 `textindex` 로 읽는다. 여기에 코드 갈래(파일, 타입, 심볼, 화면, 본문)와 대화 2층(세션 제공자 검색)을 얹어 옛 탭 8종(`TABS`)으로 `/search/hits` 조각을 낸다. 새 창의 탭은 여덟 종류(`WINDOW_TABS`: 전체, 파일, 코드 이름, 본문, 기록, 문서, 대화, 동작 — 문서는 이슈 #2203)이고 옛 이름 주소는 `old_tab_location` 으로 302 한다. `/search` 페이지(`render_page`)는 창과 같은 부품이 설 자리와 스크립트 없이 읽히는 옛 조각을 같이 낸다. 색인을 짓거나 갱신을 부르지 않는다. | `search.py` 절 |
| `searchq.py` | 통합검색 **접두 문법 파서**(이슈 #346)다. `parse(raw)` → `Query(text, kinds, exact, path, line, raw)`. 한 곳에서만 파싱하는 이유는 화면(탭 알약)과 조각(갈래 실행)이 같은 결과를 봐야 하기 때문이다. `KIND_TABS`(탭 슬러그 → 색인 종류 글자)가 SOT 이고 `search.NAME_KINDS` 는 그 파생이다. | 없음 |
| `symbols.py` | **심볼 색인**(이슈 #346)이다. `ctags` 없이 rg 정규식으로 선언 꼴을 뽑아 `.symbols` 를 만든다. 짓는 자리는 둘이다. 스냅샷 트랜잭션 안(`codecache.snapshot` 의 `os.rename` 직전이라 반쯤 만든 색인이 보일 창이 없다)과, 색인기가 develop 의 `git archive` 임시 트리에서 `SEARCH_DIR/symbols/<sha>.symbols` 로 짓는 자리다(임시 파일에 지은 뒤 `os.replace`). | `symbols.py` 절 |
| `talk.py` | **지난 대화 발화의 파생 캐시**(이슈 #619)다. `~/.claude/projects/**/*.jsonl` 전사에서 발화만 뽑아 `~/.watchdog/talk/<슬러그>/[<부모 sid>/[workflows/<wf>/]]<세션id>.txt` 로 둔다. 부모 자리는 언제나 둘째 칸이고 그 밑에 칸이 더 붙을 수 있다(`parse_cache_rel`). 실측으로 3.7GB, 2,487파일이 53.4MB, 2,480파일, 50,319 발화가 되었고 첫 회차는 19.6초였다. 증분 갱신 상태는 `tracker.db` 가 아니라 캐시 옆 `.scan.db` 에 산다. 캐시를 짓는 쪽은 `talk-index.timer`(10분) 하나이고, 본문 색인기는 캐시 파일의 늘어난 꼬리를 `talk.parse_line` 으로 읽어 들이기만 한다. 검색 경로는 캐시도 색인도 갱신하지 않는다. | `talk.py` 절 |

#### 배치, 머지, 백업

| 파일 | 책임 | 상세 |
|---|---|---|
| `batch.py` | **배치 골격**(이슈 #68, 스케줄 분리 이슈 #146)이다. 유닛 하나(`batch.timer` 10분)가 `batch_job`+`batch_schedule`(잡 1행 : 스케줄 N행)을 읽어 due 잡의 세션을 띄운다. 잡마다 모델과 effort 가 있다(이슈 #477 3항, `batch_job.model`/`effort`, 빈 값이면 지금까지와 같은 계정 기본). 세션을 안 띄우는 `action="command"` 잡엔 이 값이 안 뜬다. 등록 저장소의 선언 작업(`[[jobs]]`·`[[on.merge]]`·`[[on.push]]`)도 `repo.<저장소>.<작업>` 행으로 같은 골격에서 돌고, push 감지는 저장소마다 한다(이슈 #1155). 머지 큐 줄 판 「머지 뒤」 단계는 `merge_hook_last`(저장소 머지 뒤 작업마다 마지막 실행 — `tracker.batch_last_runs` 한 번, #2413 판 3)를 읽는다. | `batch.py` 절 |
| `merge_queue.py` | **머지 큐**(이슈 #107 6항, 자동 처리 #113)다. 워크트리 세션이 `bin/merge-request` 로 등록한다(green=검증 증적 필수). 워커는 그 행 저장소의 것을 깨우고(`spawn_worker(repo)`), 대기 줄의 「앞 차례·진행 중」은 같은 저장소 행만 센다(이슈 #1538). 그 저장소에 브랜치가 없으면(`merge_predict.branch_state` 「없다」) 행·로그·알림 없이 400 이고 브랜치가 있는 다른 등록 저장소 키를 안내한다. 못 쟀으면 지금처럼 등록한다(이슈 #1709). 재시도도 같은 잣대로 「없다」면 거절하고, 사유가 「브랜치가 없다」인 실패는 같은 브랜치가 다른 저장소에서 더 늦게 머지됐으면 해소로 본다(이슈 #1760). 줄 곁 값(`merge.lane` 답·다음 push·머지 뒤 훅·장비 이름)은 `_lane_extras` 가 30초 화면 길에서만 재고 `_LAST_LANEX` 에 남기며 4초 조각 길은 그 값을 다시 쓴다(#2413 판 3). | `merge_queue.py` 절 |
| `merge_rows.py` | **머지 큐 행·줄 자료**(이슈 #2413 판 1)다. 순수 함수 모듈이라 HTML 이 없고 DB 를 열지 않는다. `merge_queue.queue_facts` 가 모은 값 사전(`facts`)으로 손댈 것·도는 중·차례(`live_items`), 오늘 끝남(`done_items`, 해소한 머지는 `resolver_map`), 줄(`lane_rows`)의 낱말·꼬리·오른쪽 시각을 고른다. 머리에서 `merge_queue` 를 import 하고, `merge_queue` 는 함수 안에서만 이 모듈을 부른다(순환 피하기). 판 3 에서 단계 빠르기(`stage_pace`·`pace_text` — 5% 넘게·10초 이상만)와 배치 게이트 짧은 글(`batch_word`)도 고른다. 해소 맵 `resolver_map` 은 머지 행을 (저장소·브랜치·base)·브랜치로 묶어 이분 탐색으로 찾고, `/merge` 한 장에 한 번 세어 `done_items(resolved=)` 두 번에 넘긴다(이슈 #20060). | 「`merge_rows.py`·`merge_rows_view.py`」 절 · [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_rows_view.py` | **머지 큐 행·줄·절 그리기**(이슈 #2413 판 1·2)다. `merge_rows` 의 item·lane 사전과 부르는 쪽이 준 몸통 HTML 을 행(머리 단추 `.mq-row` — 안에 링크·단추 0 — 와 시트·판 몸통 `<template class="mq-sheet">`, 상태 서명 `data-mpsig`)·줄 절·목록 절·접힌 줄·갱신 끊김 줄로 그린다. 스타일은 `web/mq.css`(뿌리 `.mq`), 판·시트는 `web/mq.js`. `merge_queue` 를 import 하지 않는다. | 「`merge_rows.py`·`merge_rows_view.py`」 절 |
| `merge_halts.py` | **오늘 머지 큐 정지 집계**(이슈 #20102)다. 오늘 끝난 failed 행 가운데 워커가 줄을 세운 것(게이트 빨강·따라 받기 충돌 — `merge_worker._halt_and_repair` 규칙)을 세고, 같은 저장소의 다음 머지까지 구간을 합쳐 분을, 게이트 로그의 진 시험·발행 검사 적중·실패 레인으로 원인 상위 셋을, 시간 초과는 「부하」로 따로 센다(`today_halts` → `halt_line`). `merge_queue._halts_html` 이 `/merge` 오늘 끝남 머리 아래 한 줄로 그리고, 계산이 터져도 화면은 선다. 상세는 [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_lane.py` | **머지 큐 줄 판 단계**(이슈 #2413 판 3)다. 줄(저장소)을 눌러 연 판·시트의 단계 목록 — 장비 · 머지 게이트(도구·장비·시한·단계 보통·최근 20번 막대와 배치 게이트 겹침) · 배치 게이트 — push 전 시험(레인·겹침 메모·최근 8회·다음 시각) · push/머지 뒤 — 과 실패 시트의 장비·「다시 돌리기 전에」를 그린다(`steps_html`·`machine_html`·`before_html`). 장비 이름(`hosts_of` — 이름은 `config.dash_machine_names()`), 겹침 셈(`overlaps`), 상태 줄 캐시 부하의 신선도 판정(`load_line` — 그릴 때 `at` 60초 · 같은 rid)도 여기다. `merge_queue`·`merge_rows` 를 import 하지 않고(순환), 그쪽 글(보통·빠르기)은 인자로 받는다. 4초 조각 길에서 부르지 않는다. | [`console-screens.md`](console-screens.md) 「줄 판 단계·실패 시트·줄 칸(판 3)」 |
| `web/mq.css` | **머지 큐 스타일**(이슈 #2413 판 1·2)이다. 모든 규칙이 뿌리 `.mq` 아래이고(14px/1.5, 크기 16(시트·판 제목 `.mq-sh-t` 만)·14·12, 굵기 400·600, 여백 4의 배수), 색은 `web/shell.css` `:root` 토큰 이름만(hex 0)이다. 컨테이너 860 이상은 줄 표 칸·40/48px 행, 그 아래는 꼬리 두·세 줄 꼴. 판(`.mq-panel`, `.mq-side` 면 목록 옆 360px)·시트 머리·둘째 걸음 상자, 그리고 시트·판 안 셸 부품(카드·알약·단추)의 크기·여백 덮기를 싣는다. `merge_queue.render_page` 가 그 화면에만 인라인으로 싣는다(`ui.MQ_CSS`). | 「`merge_rows.py`·`merge_rows_view.py`」 절 |
| `web/mq.js` | **머지 큐 판·시트·둘째 걸음·되돌리기**(이슈 #2413 판 2)다. 행을 누르면 그 행의 template 을 복제해 폰(`(max-width:1179px) and (pointer:coarse)`)은 셸 상세 시트(`esqSheet`), 그 밖은 오른쪽 판(`aside#mq-panel` — `.mq` 900px 이상이면 목록 옆)에 싣는다. 판은 늘 고른다(판단 21), 사람이 고른 것은 주소 조각 `#mq<id>`·`#lane-<키>`(`replaceState`), j/k·Enter 를 따라간다. 확인 둘째 걸음(`form.mq-cf[data-mqcf]`)을 열고 닫고(Esc 는 상자만), 내리기(`form[data-mqundo]`)는 `esqSwipe.defer` 의 10초 되돌리기(urlencoded fetch·떠날 때 beacon)다. `mp:swapped` 때 판·시트를 다시 싣되 둘째 걸음이 열려 있으면 그대로, 유예 행·겹친 id·빈 절을 숨긴다. 30초 갱신 타이머(`.mq[data-mqreload]`)는 바쁘면 미룬다. 순수 함수(`key`·`pick`·`busy`)는 `window.esqMq`. `ui.MQ_JS`. | [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_worker.py` | 머지 큐 **워커**(이슈 #113)다. 등록 API 가 `systemd-run` 으로 자기 transient 유닛에 즉시 띄우고(`spawn_worker`, #705 전엔 setsid 였다), `merge-worker.timer`(5분)가 놓친 것을 회수한다. 줄과 락은 저장소마다다(이슈 #1538). 워커는 한 저장소만 밀고(`--drain --repo <저장소>`), 저장소마다 `flock`(`merge-worker.<저장소>.lock`)으로 하나만 돈다. 한 저장소 안은 FIFO 이고 저장소끼리는 서로 기다리지 않는다. 머지 한 건은 `work` 의 `merge_local` 일로 돌고, 죽은 워커가 남긴 일은 다음 워커가 락을 잡자마자 base 를 재서 정리한다(`settle_uncertain`, 이슈 #1155). | `merge_worker.py` 절 |
| `deploymark.py` | **배포 표 읽기·판정**(이슈 #2298)이다. `bin/deploy-console` 이 배포 사본에 남긴 `DEPLOYED_FROM`(`{"sha", "at", "dirty"}`)을 `read()` 가 읽고(자리는 `config.DEPLOY_DIR` 를 `~` 펴 정규화 — 배포 스크립트의 `DST` 와 같은 식, 없거나 깨지면 None), `deployed_split(저장소, 표 sha, 머지 sha들)` 이 머지 커밋이 표 sha 의 조상인지로 「배포됨·배포 전」을 가른다. 저장소에 없는 sha 는 `git cat-file --batch-check` 로 먼저 걸러 어느 쪽에도 안 넣고(rev-list 가 통째로 죽지 않게), 같은 (저장소, 표 sha, sha 묶음)은 기억한 답을 낸다(30초 자동 갱신 — 못 잰 것은 기억하지 않는다). 끝남 뒤 단계(이슈 #2415)를 위해 공개 도우미 셋 — `ref_sha`(ref 의 sha, 못 읽으면 "")·`pending`(배포 미완 표식)·`reflog`(ref 의 reflog 항목, 시각은 로컬 naive) — 을 더 낸다. 기억은 열쇠 `_MEMO_MAX` 개, 차면 가장 오래 안 쓴 열쇠부터 내보낸다(통째로 비우지 않는다). 그리기는 `merge_queue`(머지 카드 알약·관제소 줄 내보내기 칸·줄 펼침의 배포 행, 배포하는 저장소만)다. | [`deploy.md`](deploy.md) 「적용 확인」 |
| `codestage.py` | **끝남 뒤 단계 순수 셈**(이슈 #2415)이다. 저장소 선언의 `deploy`·`push` 성질에서 단계 표(머지 게이트 · 배치 게이트 · push · 배포 · 배포 확인 가운데)를 만들고(`steps_of`), 머지 요청 하나를 판정하고(`judge` → `Item`), 이슈 한 행(`issue_stage` — R14 저장소별 가장 늦은 요청, R23 열린 이슈의 「머지 요청 전」/「도는 중」)과 저장소 한 행(`repo_stage`, R15)으로 접고, 절 머리 수(`tally`)와 시각 글(`when`·`when_long`·`weekend_note`)을 낸다. 상태 여섯 `ok·run·wait·me·fail·none` 과 차례 `fail > me > run > wait > none > ok` 가 이 모듈 하나에 있다. 못 쟀으면 「단계 모름」이지 「쓸 수 있음」이 아니다. DB·git·파일을 열지 않는다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 오늘 끝남·머지·내보내기 |
| `codestage_facts.py` | **끝남 뒤 단계 재료 모으기**(이슈 #2415)다. 저장소마다 `RepoFacts`(`gather`) — git 조상 판정은 `deploymark.deployed_split` 기억, 배포 저장소는 배포 표·락·미완 표식·이슈 로그 `[배포]` 줄(`tracker.log_lines_like`), push 저장소는 로컬 `origin/<base>` 조상과 reflog push 시각, push 전 게이트는 플러그인 조각 자리 `merge.lane`(답이 없으면 그 칸이 빠진다). 머지 큐 줄 판도 같은 자리를 읽는다(`gate.last` — #2413 판 3). 이슈(`for_issues`)·흐름 행(`for_rows` — `row["code"]`·`row["code_meta"]`)·저장소 행(`repo_rows`)·「전에 끝남 · 아직 못 씀」(`earlier`)마다 `tracker.merge_reqs` 를 한 번 읽어 묶어 잰다(저장소 행 밖은 요청이 있는 저장소만, push 시각 셈은 저장소·origin sha·착지 sha 묶음·창 날짜마다 한 번 기억). 읽기만 한다 — `git fetch`·쓰기 없음. | 이 행, [`console-screens.md`](console-screens.md) 「`/issues` 차례별 보기」·「이슈 상세의 「코드가 쓸 수 있기까지」 카드」 |
| `codestage_view.py` | **끝남 뒤 단계 그림 조각**(이슈 #2415)이다. 상태 아이콘(`state_icon` — 여섯 아이콘을 글자 그대로 부른다), 낱말·꼬리(`word_html`·`tail_html`), 폰 띠(`band_html`), 단계 목록(`pipe_html`), 다음 걸음 링크 줄(`fix_lines`, 실행 단추 없음), 이슈 시트 몸통(`issue_info`), 저장소 시트 몸통(`repo_info`), 이슈 상세 카드(`issue_card`). 지금 오늘 끝남·전에 끝남·머지·내보내기, 이슈 화면 최근 끝남(`flow_view`), 이슈 상세(`issues._code_card`)가 부른다. CSS 이름은 모두 `cd-`(`shell.css` 끝남 뒤 단계 절). | 이 행 |
| `merge_predict.py` | **등록 전 대기열 충돌 예측**(이슈 #1539)이다. 등록 API 가 같은 저장소의 앞선 열린 요청을 워커가 집는 순서(running 먼저, 그다음 id 순)로 `git merge-tree --write-tree` 로 쌓고 그 위에 내 브랜치를 얹어 충돌 파일·상대 요청을 낸다. 예측이 실패하거나 15초를 넘기면 등록을 막지 않는다. | `merge_queue.py` 절 「등록 전 충돌 예측」 |
| `gatelog.py` | **게이트 로그 보존**이다. `~/.watchdog/merge-gate/<id>.log` 에 남기고(판정 불변, 최신 500장), 뷰어는 `/merge/<id>/log` 다. 도는 동안은 받은 줄을 덧붙인다(`open_live`, 이슈 #1328). | `gatelog.py` 절 |
| `gate_stages.py` | **게이트 출력 단계 가르기**(이슈 #1328 D2)다. 게이트 명령으로 갈래를 고르고(`profile_of` — claude·edge), 줄을 받아 단계 사건을 쌓고(`StageParser`), 끝난 로그를 다시 재고(`parse_text`), 받은 시각과 최종 위치를 합치고(`merge`), 첫 실패 줄을 뽑는다(`first_fail_line`). 순수 함수만이다. | 「`gate_stages.py`·`merge_progress.py`」 |
| `merge_progress.py` | **머지 진행 모델**(이슈 #1328)이다. 이슈 머지 띠(`issue_bands`)·「지금」 요청 줄(`now_bands`)·게이트 로그 보기(`gate_view`·`read_chunk`)가 읽는 자료를 낸다. 재료는 워커가 남기는 `merge_progress`·`merge_stage` 표다. 그림은 그리지 않는다. | 「`gate_stages.py`·`merge_progress.py`」 |
| `statusline_merge.py` | **상태 줄 머지 칸 수집기**(이슈 #1862)다. 도는 머지 요청의 진행률 재료와 게이트 장비 부하(1분 loadavg ÷ 코어 · 게이트 몫 CPU)를 캐시 JSON(`$XDG_RUNTIME_DIR/claude-statusline-merge.json`) 하나에 쓰고, DB 에는 쓰지 않는다. 관제소 화면도 `read_cache` 로 읽는다 — 머지 큐 줄 판의 「장비」 부하(#2413 판 3, 신선도는 그리는 쪽이 `PREV_MAX_SEC` 로 가른다). 원격 게이트 장비 이름은 `remote_host_names`. | 모듈 머리말 |
| `repos.py` | **저장소 등록부**(팀 콘솔 P1, 이슈 #1153)다. 표 `repo`·`executor_repo` 를 읽고 쓰는 곳이 이 파일 하나다. 등록·해제·기본 저장소, 실행기별 폴더 묶기(`bind`), 선언 읽기와 검증(`read_manifest`·`validate_manifest`), 폴더 신뢰(`trusted`), 탐침(`probe`), 머지 명세 조립(`spec_of`), 발사 자리 고르기(`launch_cwd` — 못 풀면 `NoLaunchRepo` 로 거절, 이슈 #1155)를 한다. 선언 작업을 읽을 검증된 사본(`manifest`)과 이슈가 속한 저장소 고르기(`repo_key_for`)도 여기다(이슈 #1155). `repo_key_for` 는 이슈 태그 `repo:<키>` 를 프로젝트·site 기본값보다 먼저 본다(이슈 #1709). 세션이 새로 등록하는 이슈에 그 태그를 정해 주는 것은 `resolve_new_repo` 다(이슈 #2005) — 부모나 묶인 이슈의 태그를 잇고, 못 정하면 `--repo` 를 묻는다. 등록이 0 이면 머지 저장소 행도 0 이다. | `repos.py` 절 |
| `repo_state.py` | **저장소 판정**(이슈 #20028)이다. 등록된 저장소마다 세션·머지·push·배포·코드 가운데 무엇이 되고, 안 되면 왜이고 무엇을 하면 되는지를 낸다. `collect` 가 DB 와 파일에서 재료를 한 번에 모으고 `judge` 가 그 재료만으로 정한다. git 을 부르지 않고 DB 에 쓰지 않는다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `repo_add.py` | **저장소 더하기·폴더 묶기·다시 켜기·끄기의 서버 몫**(이슈 #20028 판 3)이다. 등록된 폴더 옆의 git 폴더를 찾고(`find`·`look`), 더하면 사람 없이 돌 일을 `repo_state` 의 판정으로 미리 보이고(`preview`), 사람이 확인한 그대로 한 트랜잭션으로 쓴다(`commit`). 끄기는 `off_facts`·`turn_off`. 그리지 않고, 표는 `repos` 의 함수로만 쓴다. | 「`repo_add.py`」 |
| `repos_page.py` | **`/repos` 저장소 화면**(이슈 #20028)이다. `repo_state` 의 판정을 행과 판으로 옮기기만 한다. 본문(`content`)은 화면, 점검 답(`handle_check`, `POST /repos/check`), 쓰기를 마친 답(`repos_steps`)이 같이 쓴다. 스타일은 `web/repos.css`, 스크립트는 `web/repos.js`. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `repos_steps.py` | **저장소 더하기·폴더 고르기·끄고 켜기·프로젝트 기본의 걸음 화면과 길**(이슈 #20028 판 3·4)이다. 폴더 찾기, 확인, 끄기 확인, 프로젝트 기본 고르기를 그리고 `POST /repos/find`·`preview`·`add`·`bind`·`enable`·`off`·`disable`·`project`·`default` 의 몸통(`handle`)이다. 무엇이 되는지는 `repo_add` 의 답을 옮긴다. 사외 길의 더하기·묶기·켜기를 여기서 막는다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `repo_pick.py` | **저장소 고르기 공용 부품**(이슈 #20028 판 2)이다. 이슈 하나가 어느 저장소 폴더로 풀리는지(`resolve`·`state`)를 `repo_state` 의 판정에 맞춰 풀고, 라디오 목록(`options`), 띄우기 줄(`launch_line`), 그 줄과 목록을 묶은 접이(`fold`), 못 띄우는 까닭(`blocked`), 이슈의 고르기 폼(`form`)으로 옮긴다. 이슈 상세·기술지원 시작·인박스·맡길 거리·저장소 화면이 같이 쓰고 그 화면들을 import 하지 않는다. 저장은 `repos.pick`(`POST /issues/<N>/repo`). 스타일은 `web/repopick.css`, 스크립트는 `web/repopick.js`(누르면 저장하고 `[data-rk-part]` 자리를 다시 그린 뒤 되돌리기 10초). | [`console-screens.md`](console-screens.md) 「어느 저장소 폴더에서 뜨나」 |
| `web/repos.js` | 저장소 화면 스크립트(이슈 #20028)다. 점검(한 곳, 모두)을 보내 그 행과 열린 판만 바꾸고, `#repo-<키>` 로 판을 열고, 판의 「명령 복사」를 클립보드에 담는다. `ui.ROWPANEL_JS` 뒤에 `ui.REPOS_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `bin/repo` | **저장소 등록부 CLI**(이슈 #1153)다. `add`·`list`·`show`·`check`·`enable`·`disable`·`set-default`·`redirect` → `POST /api/repos/<동작>`(`console._post_api_repos` → `repos.handle_api`, 헤더 토큰, 응답 JSON). DB 를 열지 않는다. `disable` 은 행을 지우지 않는다. 종료 코드는 0 성공, 1 실패(`check` 는 선언이 정상이 아니어도 1), 2 인자 오류다. `bind <체크아웃 경로>` 는 `origin` 주소를 `owner/name` 으로 줄여 등록된 저장소를 찾고 그 뿌리를 `local` 실행기에 묶는다(옛 `bin/executor repo`, 이슈 #2294). | `repos.py` 절 |
| `work.py` | **일 표와 내장 실행기**(팀 콘솔 P1, 이슈 #1153)다. `run(kind, payload)` 가 같은 프로세스에서 처리기를 직접 부르며 그 과정을 `work` 표에 적는다. 일 종류는 닫힌 목록(`KINDS`)이고 목록 밖이나 처리기 없는 종류는 `refused` 다. started 임대는 종류마다 길이를 받고(`lease_sec`), 결과를 모르게 된 일은 `uncertain` 으로 내려 재거나 사람이 푼다(`expire`·`orphan`·`open_rows`·`settle`, 이슈 #1155). | `work.py` 절 |
| `repo_jobs.py` | **저장소 선언 작업 해석과 `command` 처리기**(팀 콘솔 P2, 이슈 #1155)다. 선언의 `[[jobs]]`·`[[on.merge]]`·`[[on.push]]` 를 `Task` 로 풀고(`tasks_of`·`find`, 요일은 `parse_dow`), `work` 의 `command` 일을 처리한다(`run_command`). 배치 표를 모른다. 행 만들기와 발사는 `batch.py` 가 한다. | `repo_jobs.py` 절 |
| `claudedirs.py` | **계정 문맥**(이슈 #1163)이다. 세션을 읽고 다루는 코드(등록부, 세션 기록, jobs, `claude agents`·`stop`)가 어느 Claude 계정 디렉터리(`CLAUDE_CONFIG_DIR`)를 볼지 이 스레드에 매단다(`account`). 루트 함수는 시험용 env, 계정 문맥, `~/.claude` 순으로 고르고, 문맥 안의 발사 argv 에는 `CLAUDE_CONFIG_DIR=<디렉터리>` 한 낱말이 붙는다(`env_prefix`). 문맥을 열지 않으면 동작이 그대로다(이 문맥을 열던 무인 계정 풀은 이슈 #2294 에서 걷었다). 다른 관제소 모듈을 import 하지 않는다. | 없음 |
| `oauthusage.py` | **Claude OAuth 사용량 읽기와 읽기용 사슬 갱신**(이슈 #1163)이다. 개인 `claude_usage.py` 의 몸통을 핵심으로 옮겼고, 개인 층이 이것을 import 한다(반대 방향은 없다). 사용량(`read_usage`)과 계정 uuid(`profile_uuid`)를 읽고, 갱신해도 되는 사슬만 같은 파일에 되쓴다(`ensure_token`, 파일 옆 잠금). Claude Code 가 쥔 사슬은 `read_only=True` 로 읽기만 한다. | 없음 |
| `worktree_archive.py` | 머지된 **워크트리 백업**(이슈 #113)이다. `safe_to_remove` 가 네 조건을 다 통과해야 제거를 허락한다. 경로 존재, HEAD=등록 브랜치, 그 워크트리로 도는 dev 슬롯 없음(`bin/dev-ls`, 확인 안 되면 거절), 미머지 커밋 없음이다. 하나라도 실패하면 백업만 하고 워크트리는 남긴다. 다른 세션이 갈아탔거나 커밋이 안 올라간 경우를 안전 쪽으로 접는 것이다. | `worktree_archive.py` 절 |
| `worktree_procs.py`·`bin/worktree-procs` | **지운 워크트리에 남은 프로세스 거두기**(이슈 #1635)다. cwd 가 `… (deleted)` 로 끝나고 경로에 워크트리 마디가 든 같은 사용자 프로세스 중 **주인 없는 고아**(부모가 init·사용자 systemd)만 SIGTERM → 3초 → SIGKILL 로 거둔다. Claude 세션, 주인이 있는 것(터미널 셸 등), 명령줄이 살아 있는 바깥 디렉터리를 가리키는 것(`watchdog serve` 의 8120 서버)은 사유와 함께 남긴다. 머지 큐가 워크트리를 지운 직후(`_reap_worktree_procs`, 이슈 로그 `[워크트리 프로세스]`)와 매 tick(`sweep_stray_procs`, 손으로 지운 워크트리까지)에 돈다. CLI 기본은 목록, `--reap` 이 거둔다. 시험은 conftest 가 `WATCHDOG_PROC_ROOT` 를 없는 경로로 돌려 진짜 /proc 를 안 본다. | 없음 |
| `state_backup.py`·`bin/backup-state` | **상태 저장소 야간 백업**(이슈 #531)이다. 담는 것은 `tracker.db`(sqlite backup API, WAL 포함 일관 스냅샷), 본문 트리 다섯(`files`, `reports`, `meetings`, `memos`, `project-files`)이다. 목적지는 원본과 다른 물리 디스크 `/srv/watchdog-backup/<날짜>` 다(`/dev/sda2`, 원본은 `/dev/nvme0n1p1`). 보존은 `KEEP_DAYS`=14 이고 하루치는 144MiB 다(`du -sb` 151,029,871B, 2026-09-13 실측). 캐시는 담지 않는다. 12GB 중 운영 데이터는 그 144MiB 뿐이고 나머지는 재생성된다. `backup-state.timer`(매일 04:00)가 돌린다. 자리는 site.toml `[backup] dir`(`BACKUP_DIR`)이고, 비면 백업이 꺼진다. 그때 `backup()` 은 거절하고 `bin/backup-state` 는 「백업 꺼짐」 한 줄과 0 으로 끝난다(이슈 #1051). | `state_backup.py` 절 |
| `retention.py`·`retention_page.py` | **보관 정책 대장**(이슈 #2325)이다. 지우거나 옮기는 자리를 핵심 내장(실행기 상수를 그 자리에서 읽는다)·플러그인 등록(`reg.retention`)·사이트 설정 `[retention.places.<키>]` 셋에서 모으고, 배치 잡 `retention-measure`(매일 03:50, 자식 유닛)가 자리마다 `du` 크기·가장 오래된 것의 나이와 대장 밖 큰 자리를 재 `~/.watchdog/retention/measure.jsonl` 에 하루 한 줄 남긴다. 상한 초과·정리 잡 꺼짐/실패/오래 안 돎·대장 밖 큰 자리를 전이 때만 알리고(상태는 `retention-state.json` 따로), 측정이 멎은 것은 자체 점검 `retention_measure` 가 잡는다. 화면은 `/retention` 「보관 현황」(읽기만). 아무것도 지우지 않는다. | [`monitoring.md`](monitoring.md) 「보관 정책 대장」·[`console-screens.md`](console-screens.md) 「보관 현황 `/retention`」 |
| `selfcheck.py` | **핵심 자체 점검**(이슈 #1051, 결정 1049.8)이다. 상태 저장소 백업 신선도(`backup_state` — 서비스 실패, 타이머 미가동, 스냅샷 없음이나 48시간 넘게 낡음)와 TLS 인증서 만료(`tls_cert`, 30일 문턱), 보관 측정 신선도(`retention_measure`, 마지막 측정 48시간 문턱, 이슈 #2325)를 핵심 tick 의 첫 자리에서 잰다. 판정 함수와 `systemctl --user show` 수집기는 home 플러그인에서 글자 그대로 옮겼다. `[backup] dir` 가 비면 백업 점검이, `config.TLS_CERT` 파일이 없으면 TLS 점검이 꺼진다. 전이 때만 핵심 알림 경로로 home 인프라 알림과 같은 모양(단추 없음)으로 알리고, 상태와 결과는 home 과 따로 `config.SELFCHECK_STATE_PATH`·`SELFCHECK_SNAPSHOT_PATH` 에 둔다. 화면의 점검 줄은 home 현황 제공자가 이 결과를 자기 점검 뒤에 잇는다. | [`monitoring.md`](monitoring.md) |
| `bin/merge-request` | 머지 대기 등록 CLI(이슈 #107 6항)다. `bin/merge-request <이슈> <브랜치> --green "<증적>"`. 충돌 예측 갈래는 `--check`(예측만)·`--wait`(상대 머지 뒤 재개)·`--anyway`(강행) 중 하나다(이슈 #1539). `--repo` 가 없으면 cwd 가 아니라 브랜치가 있는 등록 저장소로 고른다. 둘 이상에 있거나 어디에도 없으면 거절하고, 잴 수 없는 곳이 끼면 cwd 판별로 보낸다(이슈 #1709). 관제소 저장소 등록이면(`console_prefix` — 등록 경로의 git 공통 디렉터리가 이 CLI 트리의 것과 같을 때) 보내기 전에 **발행 빠른 검사**를 돈다(이슈 #20102): `<base>...<브랜치>` 의 바꾼 파일(지운 파일 제외)을 브랜치 끝 글로 `git cat-file --batch` 한 번에 읽어 `pubgate.quick_groups` 로 개인 리터럴(이 머신 신원 포함)·고객사 이름을 재고, 걸리면 POST 없이 `파일:줄 · 규칙` 과 고치는 길을 찍고 종료코드 1 이다(일치 글자는 안 찍는다, 덮는 플래그 없음). 다른 저장소와 git 으로 못 잰 때(브랜치 없음 등)는 검사 없이 보낸다. 게이트 발행 레인이 같은 글자로 큐를 세운 큐 2325·2329 가 계기다. | `merge_queue.py` 절 |
| `bin/merge-status` | **머지 큐 조회 CLI**(이슈 #362)이고 `merge-request` 의 읽기 짝이다. 목록 사용법은 표 아래 코드 블록에 있다. `show <요청>`(JSON 한 건), `log <요청>`(게이트 로그 평문)도 있다. 서버는 `GET /api/merge[/<id>]`(헤더 토큰, JSON, `merge_queue.handle_api_*`)다. 해소(지나간 실패), 정지, 자동 모드 판정은 `/merge` 화면과 같은 함수(`superseded_fn`)다. 기본 목록은 화면과 같은 묶음이다(활성 전부 + 종결 최근 15, 잘린 수 `hidden`). | 없음 |
| `bin/ci-wait` | **CI 실행 대기 CLI**(이슈 #362)다. `bin/ci-wait [<실행번호>] [-R 소유자/저장소] [--commit SHA] [--workflow develop-ci.yml] [--timeout 540] [--interval 20] [--no-log]`. Bash 도구로는 `timeout: 600000` 과 함께 부른다(기본 2분이면 540초 전에 죽는다).<br>종료코드가 계약이다. 0 성공, 1 성공 아닌 결론(실패 job 과 step 마다 로그 꼬리 15줄, `##[error]` 줄 보존), 2 쓰임새나 gh 오류(404 는 재시도 없이 즉시), 3 시간 초과다. 3 은 실패가 아니고, 마지막 줄의 재호출 명령(절대경로)으로 같은 실행을 잇는다. 기본 540초는 Bash 도구 10분 상한 아래에서 스스로 끊으려는 값이고, 백그라운드면 `--timeout 0`(무제한)을 준다.<br>`--commit` 의 짧은 SHA 는 cwd 저장소에서 40자로 푼다(gh 는 40자만 맞춘다). 자기 실행이 없는 커밋(배치 push 의 head 가 아닌 머지)은 그 커밋을 품은 가장 이른 실행을 따라가고(로컬 `git merge-base --is-ancestor`), 품은 실행도 없으면 push 전이나 생성 전으로 보고 시간 안에서 기다린다. `-R` 기본은 `inswave/EdgeSquare` 다. cwd origin 을 안 따르는데, claude-home 에 서면 404 였기 때문이다. `gh run watch` 가 아니라 `gh run view --json` 을 재는 이유는 파일 머리말에 있다. | 없음 |

`bin/merge-status` 의 목록 사용법:

```
bin/merge-status [--state S|open] [--issue N] [--repo K] [--all] [--json]
```

#### 테스트와 배포 유닛

| 파일 | 책임 | 상세 |
|---|---|---|
| `tests/live/*.mjs` | **브라우저가 있어야 재는 것**(이슈 #138)이다. pytest 는 이 저장소의 JS 를 문자열로만 잰다. 사본 DB 로 콘솔을 하나 더 띄우고 Playwright 로 데스크톱과 폰(진짜 터치)에서 드래그를 돌린다. 달력 하네스 넷은 판 G 부터 google 플러그인 옆 `plugins/google/live/` 에 있다. | `tests/live/*.mjs` 절 |
| `systemd/*.in` | 핵심 유닛 템플릿 열셋이다(timer, oneshot, console 상주). 플러그인 몫은 `<플러그인>/systemd/*.in` 에 있다(google 넷, meetings 다섯, 개인 home·mangru 각 셋). `@WD_DIR@`·`@DEPLOY_DIR@`·`@TLS_CERT@`·`@TLS_KEY@`·`@CONSOLE_BIND@` 자리를 `units.py` 가 채운다(이슈 #1053). | `units.py`·`bin/units` 행 |
| `units.py`·`bin/units` | **유닛 템플릿 렌더**(이슈 #1053)다. 템플릿은 소유자 디렉터리의 `systemd/<유닛 이름>.in` 이고 켠 플러그인 몫만 고른다(`config.enabled_plugin_dirs`, 등록부 `register` 를 돌리지 않는다). 자리표시자 다섯을 사이트 설정 값으로 채우고 홈 아래 경로는 `%h/<상대>` 로 적으며, 모르는 `@대문자@` 는 거절한다. 동사는 셋이다 — `render [--out DIR]`, `check`(설치본 대조, 읽기만), `install [--yes]`(사람이 친다, 결정 1049.7 — 쓰고 `daemon-reload` 한 번, timer 켜고 띄우기, 재시작 없음). `bin/deploy-console` 의 유닛 드리프트 검사와 `NeedDaemonReload` 대상이 이 렌더 결과다. | [`deploy.md`](deploy.md) 「systemd 유닛」 |
| `pubgate.py` | **공개 게이트와 발행 경계**(4단계 판 A·B)다. 상수 `PROJECT_PLUGINS`(제 프로젝트 레포로 따로 발행하는 플러그인)·`PUBLISH_EXCLUDE`(발행 트리에서 빼는 자리)·`RULES`(리터럴 규칙 정본 — 리터럴 그물이 싣는다)와 `archive_pathspec`, 레인 (1) 목록 `lane1_runs`(`bin/claude-test`·CI·`bin/publish` 가 함께 쓴다)를 둔다. `local_groups` 는 `bin/publish` 와 머지 게이트 `bin/claude-test` 의 `pubgate` 레인(#1953)이 같이 쓴다. 게이트 셋은 비밀(`secret-scrub` 패턴과 값), 리터럴(일반 규칙과 이 머신의 신원 — 단어 경계), 고객사 이름(site.toml `[publish] customer_names_file`, 결정 1083.9)이다. `--ci` 는 비밀 패턴과 일반 규칙만, `--local [--plugin <이름>]` 은 셋 다, `--pytest` 는 레인 (1) 을 돈다. 고객사 이름과 일반 규칙은 파일의 상대경로에도 대고(「규칙 · 경로:0」), 목록 파일이 없으면 요약이 「고객사 건너뜀(목록 없음)」, 있되 비었거나 주석뿐이면 「고객사 건너뜀(목록 비어 있음)」이다(대조 0 을 「고객사 0」으로 세지 않는다 — #1961). 출력은 「규칙 · 파일:줄」뿐이고 일치한 글자는 찍지 않는다. `quick_groups`(이슈 #20102)는 `bin/merge-request` 의 등록 전 빠른 검사다 — 주어진 (상대경로, 글) 목록만 리터럴·고객사 이름으로 재고(비밀은 밖), 게이트 걷기가 안 밟는 자리(`in_publish_tree` — 제외 자리·프로젝트 플러그인·산출물·`SKIP_NAMES`)는 빼서 게이트의 부분이 되게 한다. 고객사 정규식은 파일마다 글자로 든 이름만 이어 다시 짓는다(전체 이름 정규식은 글자당 1µs 남짓 — 큰 파일 하나에 0.6초). 트리 걷기 `scan` 과 같은 파일 하나 재기(`_scan_one`)를 쓴다. | `pubgate.py` 머리말 |
| `fullslots.py` | **게이트 밖 전체 시험의 자리 제한**(2026-12-04, 세션 전체 시험 69회 대 게이트 12회 실측)이다. 루트 conftest 의 wrapper `pytest_cmdline_main` 이 xdist 보다 먼저 불러, 인자가 `<루트>/tests` 를 담는 판(파일·nodeid 지정, `--co`·`-k`·`-m`·`--lf` 는 밖)에 기계 전체 동시 2벌(`~/.watchdog/test-slots/slot*.lock` flock — 쥔 프로세스가 죽으면 풀린다)과 xdist 워커 상한 6(`maxprocesses`)을 건다. nice 는 걸지 않는다(머리말 — 브라우저 시험 시간 초과). 자리가 없으면 쥔 판(pid·워크트리·몇 분째)과 할 일을 stdout 에 찍고 rc=4, `WATCHDOG_FULL_TEST_WAIT=1` 이면 기다린다. 면제는 게이트(`bin/claude-test` 의 `_gate_env` 가 `WATCHDOG_GATE_RUN=1`)·xdist 워커·pytest 안의 pytest(`WATCHDOG_TEST_OUTER`). 벌수·워커·자리 디렉터리는 env `WATCHDOG_FULL_TEST_SLOTS`·`_WORKERS`·`WATCHDOG_TEST_SLOT_DIR`. | `fullslots.py` 머리말 |
| `release.py` | **발행 번호와 호환 번호**(이슈 #2294 판 A spec 3.7)다. `bin/publish` 가 공개 레포 발행 트리 뿌리에 `release.json`(`number` 발행 순번, `compat`, `source` 원본 SHA, `published` 한국 날짜)을 쓰고, 이 모듈의 `number(tree=config.WD_DIR)` 가 그 번호를 읽는다(없음·깨짐·정수 아님은 0 — 원본 트리는 0). `COMPAT` 은 서버 API 계약이 하위 호환이 아니게 바뀔 때만 사람이 올리고 `compat()` 이 그 값이다. 배포 사본에는 `deploy-console`·`bin/install` 이 최상위 고정 파일로 옮긴다. | [`deploy.md`](deploy.md) 「발행(`bin/publish`)」 |
| `secret-scrub/` | **claude-home 커밋 마스커**(pre-commit·pre-push 훅, 세션 기록 작업 트리 정착)다. 콘솔은 싣지 않고 배포 사본에도 없다 — 관제소 발행 트리가 관제소 디렉터리 하나로 닫히게 옮겼다(결정 1083.6). 저장소의 옛 자리 `tools/secret-scrub` 는 디렉터리 심링크이고 트리 밖 호출자(`.githooks/`, `scripts/sync-pull.sh`, `tools/gmail/harness-scrub`)가 그 경로로 부른다. 테스트는 레인 (1) 이 `secret-scrub/tests` 로 모은다. | [`secret-scrub/CLAUDE.md`](../secret-scrub/CLAUDE.md) |

### 팀 선택 플러그인 (`plugins/`)

저장소 안에 있지만 설치마다 켜고 끄는 플러그인이다. 경로는 `tools/watchdog/` 기준이다.

#### edgesquare

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/edgesquare/plugin.py` | **edgesquare 플러그인 등록**(이슈 #929)이다. `/db`, `POST /db/q` 라우트와 DB 메뉴 항목(`reg.menu`)을 등록한다. 모듈(`dbconn`, `dbq`, `db_page`, `jdbcq`)과 테스트(`plugins/edgesquare/tests/`)가 이 디렉터리 안에 산다. 판 D(이슈 #998)부터 배치 잡 일곱도 여기서 `reg.batch` 로 넣고, 매뉴얼 서빙을 문서 제공자로 꽂고, 상시 슬롯의 tick 하나와 조각 둘을 건다. | 없음 |
| `plugins/edgesquare/esqconf.py` | **edgesquare 플러그인 설정**(이슈 #1051)이다. 체크아웃 `CHECKOUT`(env `WATCHDOG_EDGE_REPO` → `[plugins.edgesquare] checkout` → `~/git/EdgeSquare`)과 대장 자리 `DEVHOME`(`devhome`)을 짓는다. `dbconn` 의 대장 경로, `latest_slot` 의 상태 파일, `ci_check` 의 배치 게이트 스크립트, `esq_jobs` 의 payload 자리표시자(`@EDGE_CHECKOUT@`)가 이 값을 쓴다. 머지 행의 저장소 자리는 이 값이 아니라 등록 표의 묶인 경로다. 팀 서버 주소 둘은 `plugin.py` 의 `TEAM_LITERALS` 다(결정 1049.4). | 없음 |
| `plugins/edgesquare/esq_links.py` | **팀 서버 링크**(이슈 #1051)다. 143 야간 봇 문단(조각 `batch.footer`)과 드로어 바로가기 하나(팀 포털 PORTAL `j`, id `build` — `reg.link`)의 주소를 든다. 옛 핵심 `batch.NIGHTLY_BOT_BASE` 와 `ui.EXT_LINKS` 의 두 줄이고, 바로가기 둘(빌드 실행 서비스·사이트 대장)은 이슈 #20008 이 포털 첫 화면 하나로 모았다. | 없음 |
| `plugins/edgesquare/esq_jobs.py` | **edgesquare 배치 잡 일곱**(판 D, 이슈 #998)이다. 핵심 `batch.CATALOG` 에 있던 카탈로그 줄과 payload 셋을 글자 그대로 옮겼다. 배치 push, CI 검사와 수리, 배치 게이트 빨강 검사와 수리, Studio 라이선스, DDL 드리프트다. `JOBS = [(키, 항목, 함수)]` 꼴이고, 콘솔은 `load_all` 이, 배치 timer 는 `batch.run_due` 의 지연 등록이 핵심 표에 넣는다. 끄면 이 잡들이 카탈로그에서 함께 사라진다. | 없음 |
| `plugins/edgesquare/esq_docs.py` | **EdgeSquare 매뉴얼 서빙**(판 D, 이슈 #998, 결정 947.19)이다. `bin/docs-build` 정적 산출을 `/docs/<브랜드>/` 로 내주는 문서 제공자다(`reg.provider("docs", esq_docs)`). 경로 안전, 확장자 허용목록, 트리 SHA 로 재는 낡음 판정을 이 모듈이 갖는다. 산출 자리 `DOCS_ROOT` 와 `DOCS_REPO` 도 여기 상수이고 환경변수 이름은 그대로다. `/docs` 목록 조립과 관제소 문서 묶음은 핵심 `docs_page.py` 에 남았다. 끄면 `/docs` 에는 관제소 카드만 서고 브랜드 경로는 404 다. 선택 메서드 `search_sections(since)`(이슈 #2203)가 본문 색인에 실을 매뉴얼 절을 낸다. 브랜드마다 `stamp.json` 을 모은 서명이 `since` 와 같으면 절 색인을 열지 않고, 다르면 브랜드마다 `search-index.json` 을 읽어 제목과 본문이 같은 절을 한 행으로 묶는다(대표 브랜드는 `BRAND_ORDER` edgesquare → webtop → team). stamp 나 절 색인을 못 읽은 브랜드가 있으면 `partial` 을 세워 색인기가 그 회차에 지우지 않게 한다. | 「본문 색인」 절 |
| `plugins/edgesquare/latest_slot.py` | **최신 develop 상시 슬롯**(판 D, 이슈 #998)이다. EdgeSquare 조정 루프가 쓰는 상태 파일을 읽어 두 자리에 낸다. `/infra` 상세 행은 조각 `infra.row`, 빨강으로 굳었을 때의 알림(#421, 재알림 사다리)은 감시기 tick 이다. 홈 오른쪽 열 요약 카드(조각 `home.tile`)는 오늘 화면과 함께 걷었다(#2348 판 4). 판정 함수(배지, 낡음, 링크, 커밋 표기)를 두 자리가 함께 쓴다. 옛 `collectors`, `config`, `watch`, `console`, `today` 에 흩어져 있던 것을 글자 그대로 모았고, 환경변수 이름(`WATCHDOG_LATEST_SLOT_STATUS`)도 그대로다. 끄면 카드와 알림이 함께 사라진다. | [`monitoring.md`](monitoring.md) |
| `plugins/edgesquare/push_metrics_view.py` | **push 절차 주간 집계 한 장**(EdgeSquare 이슈 #1845 판 1)이다. 배치 화면 맨 아래(조각 `batch.footer`, 143 야간 줄 다음)에 주별 배치 벽시계 p50·p90, lg 유실, 재사용 시도·적중, 큐 게이트 시간, 같은 변경 단위 시험 수(같은 트리와, 그 회차 게이트 SHA 를 내보낸 동기화 커밋을 받은 CI·야간)를 그린다. 집계는 EdgeSquare `tools/push-metrics/push_metrics.py` 가 `~/.watchdog/push-metrics/latest.json` 으로 내고, 이 모듈은 그 파일만 읽는다. 감시기 tick 이 그 파일이 3시간보다 낡으면 develop 의 집계 스크립트를 꺼내 별개 유닛 `watchdog-push-metrics`(`systemd-run --user --collect`, oneshot tick 의 cgroup 정리를 피한다)로 한 번 띄운다(한 시간 안에는, 또 앞 유닛이 도는 동안에는 다시 띄우지 않는다). 출력과 유닛 기동 실패 사유는 `~/.watchdog/push-metrics/refresh.log`. | 없음 |
| `plugins/edgesquare/ddl_drift.py` | **고객 번들 DDL 사본 드리프트 알림**(이슈 #360)이다. 배치 `ddl-drift`(평일 09:50, `command`)가 EdgeSquare `develop` 의 `tools/ddl-drift/check.py` 를 `git show` 로 꺼내 `--rev develop` 으로 돌리고, 뒤처진 `config/<고객사>/` DDL 사본을 사이트별 「테이블 N, 컬럼 M」으로 알린다. dedup 이 누락 수의 지문이라 드리프트 모양이 바뀐 날만 운다. 수정은 하지 않는다(그 사이트 담당자 몫). 야간 레인에 두지 않은 이유는 `plugins/edgesquare/esq_jobs.py` 의 카탈로그 주석에 있다. 빨강이면 143 봇이 남의 번들을 고치러 가기 때문이다. | 없음 |
| `plugins/edgesquare/studio_license.py` | **Studio 데모 라이선스 만료 감시**(이슈 #363)다. dev-env 세트의 키를 Confluence 발급현황 페이지와 대조해 몇 월 키인지 알아내고, D-30, 만료, 「세트가 페이지 최신보다 뒤처짐」을 알린다. 레벨 판정이라 박제가 없어도 본다. 교체는 하지 않는다. | `studio_license.py` 절(사람 기억에 걸린 트리거) |
| `plugins/edgesquare/dbconn.py`·`dbq.py`·`db_page.py` | **DB 연결 발견**(등록 아님, 이슈 #367)이다. registry.json 과 `dev-env.sh` 를 그때그때 읽어 `Conn` 좌표 목록을 만든다. 비밀번호는 안 담고, `secret()` 이 접속 직전 mtime 캐시로 따로 읽는다.<br>질의 실행과 안전 3겹(이슈 #367): 정본은 접속 직후 건 세션 `SET SESSION TRANSACTION READ ONLY` 다. 서버가 DDL 을 errno 1792 로 거부하고, 라이브 `plugins/edgesquare/live/db-query.py` 검사 4가 이 겹만 잰다.<br>DB 질의 화면 `/db`(이슈 #367): 검증과 렌더는 전부 `db_page.py` 가 하고 `console.py` 는 GET, POST 분기만 한다(`/code` 와 같은 꼴).<br>셸 표면(이슈 #367): `bin/db` 는 같은 일을 HTTP 로 쳐 `conns`, `tables`, `cols`, `q` 를 셸에서 내는 CLI 다(`dbq`, `dbconn` 은 안 건드린다). `bin/db-deps` 는 pymysql 을 `~/.watchdog/pylibs/` 에 까는 설치기다. | `plugins/edgesquare/dbconn.py` 절부터 `bin/db`·`bin/db-deps` 절까지 |
| `plugins/edgesquare/jdbcq.py`·`plugins/edgesquare/jdbc/DbQuery.java` | **팀 서버 DB 질의기**(이슈 #552)다. 143 팀공용서버 여섯 벌과 142 공유 Oracle 을 `/db` 에 연다. 질의마다 Java 질의기를 한 번 띄우고(요청은 stdin 으로만 간다), 143 은 요청마다 SSH 터널을 열고 닫는다. 설치는 `bin/db-deps --jdbc` 다. | `plugins/edgesquare/jdbcq.py` 절 |
| `plugins/edgesquare/req_compare.py`·`plugins/edgesquare/bin/req-compare` | **바뀐 부분 비교본**(이슈 #1556)이다. `req-compare <EdgeSquare 워크트리> --base <커밋> --out <묶음 폴더>/compare` 가 기준 커밋 이후 수정 가이드만 `bin/docs-compare` 에 넘기고, 그 old·new 빌드를 `compare.mjs` 와 같은 블록 규칙으로 대조해 바뀐 블록과 바뀐 이미지만 담은 정적 페이지를 가이드마다 만든다. 새 가이드는 빌드 결과를 「새 가이드」로 싣는다. 페이지엔 스크립트와 바깥 참조가 없고(묶음 `/a/` 의 CSP 에서 그대로 열린다), 7MB·190개를 넘으면 큰 이미지부터 빼고 index 에 한 줄을 남긴다. 메인 체크아웃은 거절한다(`docs-compare` 가 원본을 잠시 바꾼다). | 모듈 머리말 |

#### ntfy

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/ntfy/plugin.py` | **ntfy 플러그인 등록**(이슈 #949)이다. `register(reg)` 가 `reg.sink("ntfy", publish.send_note)` 하나만 등록한다. `publish.py`(발행 주소 `NTFY_BASE`, 환경변수 `WATCHDOG_NTFY`, 없으면 site.toml `[plugins.ntfy] server` — 비면 발행하지 않는다)와 `topics.py` 는 이 디렉터리에 있다. 콘솔 밖 프로세스는 `plugin_registry.load_headless(("sinks", …))` 로 같은 발송처를 얻는다. 폰 명령 채널의 회신은 `notify.sink("ntfy")` 로 이 함수를 직접 부른다. 켜는 값은 사이트 설정 `[notify] sinks` 이고, 유닛 일곱은 아직 같은 값을 `Environment=WATCHDOG_NOTIFY_SINKS=ntfy` 로도 준다(판 D 가 걷는다). | [`ntfy-channel.md`](ntfy-channel.md) |
| `plugins/ntfy/publish.py` | ntfy 발행과 알림 발송처 `ntfy` 다. `send_note` 는 note 를 payload 로 바꾸고 note 의 `actions` 를 단추로 싣는다(`plugins/ntfy/plugin.py` 가 등록). **발행 실패 시 대체 경로는 없다.** 옛 `fallback_tts` 는 2026-08-11 에 제거했다. | [`ntfy-channel.md`](ntfy-channel.md) |
| `plugins/ntfy/topics.py` | ntfy 발행 토픽(`TOPICS`: ask, watch)과 구독 URL 헬퍼다. 폰 명령 토픽 `claude-cmd` 는 home 이 구독만 하므로 `homeconf.CMD_URL` 에 있다. | [`ntfy-channel.md`](ntfy-channel.md) |

#### webpush

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/webpush/plugin.py` | **웹 푸시 플러그인 등록**(이슈 #2406)이다. 화면 `/webpush`, 공개키·구독·해지·시험·거둔 표지 길, 관측 `GET /webpush/event`, 발송처 `webpush` 와 거두기 함수, 전 화면 스크립트 `webpush.js`, 드로어 바로가기 「웹 푸시」를 건다. 콘솔 밖 프로세스가 `load_headless` 로 발송처를 얻으므로 화면 모듈(`ui`)은 함수 안에서만 싣는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wpapi.py` | 설정(`[plugins.webpush]`, env `WATCHDOG_WEBPUSH_<키>` 가 이긴다 — 부를 때 읽는다)과 팀 웹 푸시 서버 호출이다. 토큰은 부를 때마다 파일에서 읽고 머리 `X-ESQ-Api-Token` 으로만 싣는다. 모든 호출에 `edgeAppId`·`webAppId` 를 싣고 리다이렉트는 따르지 않는다. 결과는 `{status, code, data}`(status 0 = 못 불렀다 — `NO_CONFIG`·`NO_TOKEN`·`UNREACHABLE`). | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wppage.py` | `/webpush` 화면과 브라우저가 부르는 길이다. 기기 키는 `<접두>-<브라우저 난수>` 로 서버가 짓고, 응답은 `{ok, code, …}` 만 싣는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wpsend.py` | 발송처 `webpush`(note → 서버 `send` 몸통, 길이·제어 문자·주소·단추·평문 3993바이트 예산), 거두기 대기열(`~/.watchdog/webpush-close.json`, `flock`, 쓸기 끝의 상태 카드 `flush` 나 다음 발송의 `closeTags`), 원장 거둔 표지 조회, 관측 로그(`~/.watchdog/webpush-events.log`)다. 폰 알림 갈래(`cls`)대로 보낸다 — 할 일·내 글에 온 답(`wd.talk.<이슈>`)·크게는 낱장, 확인할 것·소식은 낱장 없이 맨 위 카드(`wd.status`, 글은 `wpcard`)에 접히고, 카드는 tick 의 `flush` 가 글이 바뀌었거나 60분(`CARD_REFRESH_MIN`)이 지났을 때 다시 쓴다. 발송처는 원장 실패 사유 칸을 못 쓰므로 실패는 stderr 에 `HTTP <상태> <코드>` 로 남긴다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/web/webpush.js` | 전 화면 스크립트다. `/webpush` 카드의 구독·해지·시험 알림, 구독한 기기의 구독 다시 올리기, 앱 열 때 거둔 알림 닫기를 맡는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |

#### google

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/google/mail_drafts.py` | **회신 초안 체류 알림**(이슈 #363)이다. 임시보관함에서 문턱을 최근 넘은(24시간~7일) 회신 초안만 이름을 불러 하루 1건 알린다. 더 오랜 것은 재고로 건수만 세고 월요일에 한 번 부른다. 체류시간은 Date 헤더가 아니라 INTERNALDATE 로 잰다(초안엔 Date 가 없다). 발송은 하지 않는다. | `plugins/google/mail_drafts.py` 절(사람 기억에 걸린 트리거) |
| `plugins/google/draft_prune.py` | **임시보관함 오래된 초안 정리**(이슈 #2138)다. 매주 월요일 저장한 지 30일 넘은 초안을 `gmail.py prune-drafts --yes` 로 휴지통에 옮기고, 옮긴 건수가 0 이 아니면 한 줄 알린다. 나이는 INTERNALDATE 이고 이동은 UID 로만(전후 대조) 한다. 체류 알림(월 08:20)보다 먼저 돌아 월요일 재고 셈에 치울 초안이 섞이지 않는다. 영구 삭제는 하지 않는다. | `plugins/google/mail_drafts.py` 절(사람 기억에 걸린 트리거) |
| `plugins/google/calendar_page.py` | `/plan` 의 달력 보기 셋(`render_view`, `reg.view` 로 등록 — 이슈 #148, 합침은 #2348 판 3)이다. **날짜의 정본**이다. 간트는 순서와 기간, 달력은 날짜로 갈라 둔 자리다. | `plugins/google/calendar_page.py` 절 |
| `plugins/google/calsync.py` | **달력 미러**(이슈 #148 후속)다. 전용 구글 캘린더 ↔ 로컬 `cal_event`. | `plugins/google/calsync.py` 절 |
| `plugins/google/briefing.py` | **일일 브리핑**(이슈 #559, #602)이다. 평일 «개시»와 «마감»이 있다(시각은 배치 화면이 정본). `collect`(집계, 코드) → 세션이 쓰는 `note.json`(판단) → `publish`(렌더와 발행, 코드)의 3단이다. 경로 상수는 `briefing_paths.py` 가 SOT 이고, 배치 등록은 `gjobs.py` 의 `day-open`/`day-close`, 라우트는 `gscreens.py` 의 `/briefing/<날짜>/<슬롯>` 이다. | `plugins/google/briefing.py` 절 |
| `plugins/google/gapi/`, `plugins/google/google_gapi.py` | **구글 도구 자리**(판 F, 이슈 #1021)다. 관제소가 subprocess 로 부르는 `gcal.py`, `gmail.py`, `gchat.py` 와 순수 로직(`gcal_core`), `html2text` 가 여기 산다. 옛 자리(`tools/gmail/*.py`, `tools/lib/html2text.py`)는 심링크다. 비밀값과 토큰은 `gpaths.py` 가 정하는 `~/.watchdog/google`(없으면 옛 `tools/gmail` 폴백)에 있고, 구글 라이브러리는 `~/.watchdog/google/venv`(`plugins/google/bin/setup-venv`)에 있다. `google_gapi.py` 는 판 G 에서 호출자 다섯(`assist`, `calsync`, `chat`, `mail_drafts`, `weekly_report`)과 함께 플러그인 안으로 옮겼고, 그들에게 `GAPI_DIR`(모듈 상대, `<제 위치>/gapi`)와 `GOOGLE_PY` 를 준다. | 없음 |
| `plugins/google/plugin.py` | **google 플러그인 등록**(판 G, 이슈 #1022)이다. 비서와 메일 초안, 채팅, 달력과 동기화, 브리핑, 주간 현황이 이 디렉터리에 산다(옛 오늘 화면 `today.py` 는 #2348 판 4 로 걷었다). 표 자리(`reg.schema`)로 채팅 표 둘과 `cal_event` 를 내고, 이슈를 지울 때 그 행을 함께 지우는 훅을 건다.<br>그 밖에 화면과 조각, 폼 POST, 이슈 상세 채팅 카드, 발사 프롬프트 조각 `issue_chat`, 전 화면 스크립트 `web/caldrag.js`, 일정 임박 tick, 달력 설정 둘, `/plan` 의 보기 셋(`reg.view` 월·주·일, #2348 판 3), 배치 잡 다섯(`gjobs.py` — 다섯째는 임시보관함 오래된 초안 정리 `draft_prune.py`, 이슈 #2138), 메뉴 칸 하나(비서)를 등록한다. 달력은 메뉴 칸도 `/calendar` 화면도 없다 — 일정 `/plan` 의 월·주·일 보기이고 옛 `/calendar` 는 코어 흡수 표(`console.ABSORBED`)가 `view`·`off`·`src` 를 옮겨 302 한다(#2348 판 3, 일정 상세 `/calendar/event/<id>` 와 폼 POST 는 그대로). 채팅 방 화면은 메뉴 칸 없이 비서 아래 `/assist/chat` 이다(#2348 판 2 — 옛 `/chat` 은 코어 흡수 표가 302 로 보낸다). 화면 어댑터는 `gscreens.py`, 임박 tick 은 `cal_soon.py` 다(옛 로드맵 일정 줄 `roadmap_cal.py` 는 #2348 판 3 로 걷혔다).<br>끄면 콘솔은 그대로 뜨고 루트는 코어 지금 화면이다. 그 화면과 메뉴, 잡, tick, 설정 칸, 채팅 카드가 함께 사라지고 표와 데이터는 남는다. 주간 현황(`weekly_report.py`)은 등록이 아니라 유닛 `weekly-report.service` 가 부르는 스크립트다. | `plugins/google/calsync.py` 절(끈 설치의 `cal_event`) |

#### meetings

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/meetings/`(`meetings.py`·`share.py`·`web/meetings.{css,js}`·`spk/*`·`bin/{spk,stt}-*`) | 회의록과 화자 식별 트랙이다. 목록과 한 건 화면의 꼴과 손맛은 이 플러그인의 `web/` 에 있다. | **[`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) SOT** |
| `plugins/meetings/memos.py` | 음성 메모 트랙(`/memos`)이다. 10분 이하 녹음의 경량 자매 트랙이고 화자 식별과 공유가 없다. 인입 분기는 `plugins/meetings/spk/audio_ingest.py`, spec 은 `specs/2026-08-14-voice-memo-track-design.md` 다. | 없음 |

### 개인 플러그인 (`watchdog-personal/`)

`tools/watchdog/` 바깥 `tools/watchdog-personal/` 에 사는 개인 설치용 묶음이다. 경로는 `tools/` 기준이다.

#### home

이 표의 경로는 `watchdog-personal` 아래 `home` 디렉터리 기준이다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `home/plugin.py` | **home 개인 플러그인**(이슈 #947)이다. 인프라 감시 tick(`watch.infra_tick`, 점검 넷 — ntfy, WG, EdgeSquare 슬롯, 디스크), 현황 제공자(`reg.provider("infra", infra_view)`)와 머신, 슬롯 카드 조각(`reg.fragment("infra.body", infra_view.body)`), 복구 동작 다섯(`home_ops.CATALOG` 의 줄마다 `reg.op`)을 등록한다. 이슈 #1051 부터 워크스페이스 ttyd 타일(조각 `infra.hub`)과 터미널 제공자(`terminal`, 주소는 `homeconf.TTYD_BASE`)도 건다. 백업과 TLS 점검은 핵심 `selfcheck` 로 갔고, 현황 제공자가 그 결과를 자기 점검 넷 뒤에 이어 붙여 `/` 와 `/infra` 의 점검 줄이 옮기기 전과 같다. `/infra` 의 화면 틀, 점검 카드, relay 요약은 핵심이다. 끄면 핵심 tick 은 핵심 점검 여섯만 돌고(백업·TLS 알림은 온다) `/infra` 는 타일, `infra.row` 조각, relay 요약만 낸다. 복구 동작 다섯도 「미등록」이 된다. 일정 임박 tick 은 판 G 에서 google 플러그인(`plugins/google/cal_soon.py`)으로 옮겼다. 테스트 격리는 `tests/isolate.py`(상태, 스냅숏, 공유기 비밀번호, subexec 로그 경로)다. | [`monitoring.md`](monitoring.md) |
| `home/watch.py` | 인프라 감시다. 점검 수집(`gather`) → 전이 판정(`state.transition`) → 전이 때만 발행하고 현황 스냅숏을 기록한다(`run_once`). 발행은 `notify.emit_detail` 이고 복구 단추는 note 의 `actions`(`recovery.note`)다. 일정 임박 알림(`check_calendar`)은 판 G 에서 google 플러그인의 `cal_soon.py` 로 옮겼다. | [`monitoring.md`](monitoring.md) |
| `home/checks.py` | 순수 점검 함수다. 수집 데이터 → `CheckResult`. I/O 가 없다. | 아래 「공유 데이터 형태」 |
| `home/collectors.py` | I/O 격리 층이다. http, ssh, subprocess, iptime 과 순수 파서를 둔다. | 없음 |
| `home/recovery.py` | 인프라 전이 알림의 제목, 우선순위, 태그와 복구 단추다. soft 는 http POST 이고 토큰은 헤더에, hard 는 확인 화면 view 이고 토큰이 없다. 옛 ntfy `publish.build` 에서 왔다. | 없음 |
| `home/infra_view.py` | `/infra` 의 home 몫이다. 스냅숏 제공자 `snapshot()`(`~/.watchdog/snapshot.json`)과 머신, 슬롯 카드 조각 `body(snap, host)` 가 있다. | 없음 |
| `home/homeconf.py` | home 상수다. 머신 목록, 슬롯 ssh, 공유기 주소와 계정과 비밀번호 파일, 상태와 스냅숏 경로, 디스크, WG, 백업, TLS 문턱, 노트북 ssh, ntfy 점검 주소와 명령 채널 구독 주소 `CMD_URL` 이 있다. | 없음 |
| `home/home_ops.py` | home 복구 동작 다섯(`CATALOG`: ntfy-restart, zombie-kill, edgesquare-restart-slot, slot-down, router-reboot)과 argv 함수, 공유기 재부팅 `iptime_reboot` 이다. 조회, 검증, 티어는 핵심 `ops` 가 한다. slot-down 은 `back="/infra"`(확인 화면의 출발 화면)다. | 없음 |
| `home/subexec.py` | 폰 명령 채널 front-door 다(상주, 유닛 `subexec.service`). long-poll → 토큰 → 파싱 → dispatch → ack 순으로 돈다. 시작할 때 `load_headless(("sinks", "ops"))` 로 플러그인 동작과 ntfy 발송처를 싣고, 회신은 `notify.sink("ntfy")` 로 보낸다(원장과 게이트 밖). | 없음 |
| `home/subexec_msg.py` | 순수 함수다. 명령 메시지 파싱과 토큰 검증(fail-closed, 상수시간)을 한다. | 없음 |
| `home/confirm_state.py` | hard nonce 발급과 검증이다(single-use, TTL, 서버 메모리). | 없음 |

#### claude_accounts

| 파일 | 책임 | 상세 |
|---|---|---|
| `watchdog-personal/claude_accounts/plugin.py` | **Claude 계정 개인 플러그인**(이슈 #1001 판 C, 결정 947.15)이다. `reg.get("/infra/claude", …)`, `reg.get("/fragment/claude-usage", …)`, 현황 그룹 배치 뒤 메뉴 한 줄(단축키 `q`), hard 동작 `claude-switch` 를 등록한다. `claude-switch` 는 `back` 이 `/infra/claude` 이고, 실행 뒤 `after_switch` 가 캐시와 창 안 메모를 버린다. 끄면 넷이 함께 사라진다. 테스트 격리는 `tests/isolate.py`(계정 풀, 자격증명, 전환 로그 경로)다. | 없음 |
| `watchdog-personal/claude_accounts/claude_usage.py`·`claude_usage_page.py`·`bin/claude-account` | **Claude 계정 사용량**(이슈 #279, `/infra/claude`)이다. 계정 4개의 5시간, 7일, 모델별 한도를 브라우저 로그아웃이나 로그인 없이 한 화면에 보인다. 출처는 Claude Code `/usage` 의 OAuth `api/oauth/usage` 와 `profile` 이다. 등록은 계정당 `bin/claude-account add <이름>`(=`CLAUDE_CONFIG_DIR=~/.watchdog/claude-accounts/<이름> claude auth login`) 한 번이다. access token(8h)은 만료되면 refresh 로 갱신해 같은 파일에 되쓴다(600, 원자). | `watchdog-personal/claude_accounts/` 절 |

#### mangru

| 파일 | 책임 | 상세 |
|---|---|---|
| `watchdog-personal/mangru/plugin.py` | **mangru 개인 플러그인**(이슈 #961 판 B)이다. `reg.get("/ai/usage", …)`, `reg.prefix("/ai/s/", …)`, `reg.provider("sessions", ai_sessions.PROVIDER)` 셋을 등록한다. 페이지 함수는 `ai_routes.py` 에 있다(상세, `?after=N` 턴 조각, `events` SSE 프록시). SSE 는 이터레이터 객체 `EventStream` 이 업스트림을 쥐고 `close()` 에서 바로 닫으며, 엔진 쪽 절단(IncompleteRead, 연결 리셋)은 조용한 끝으로 접는다. 화면 렌더와 세션 색인 조회는 `ai_sessions.py` 다. 테스트 격리는 `tests/isolate.py` 가 갖고 루트 conftest 의 `_plugin_isolation` 이 부른다. | 엔진 운영은 [`mangru.md`](mangru.md) |

### 공유 데이터 형태

전 모듈이 같은 모양으로 주고받는 값이다.

- `CheckResult = {"name", "ok", "severity"("urgent"|"high"|"info"), "detail", "recoveries"}`. `recoveries` 는 동작
  이름 목록이다(home `home_ops.CATALOG` 의 키). `ok` 면 빈 목록이다.
- `state.json = {"<점검>": {"status"("ok"|"fail"), "since"(epoch int)}}`.

## `ui.py`

`ui.py` 는 모든 화면이 함께 쓰는 껍데기다. 메뉴 표, 시각 표기, 이슈 번호 링크, 드래그와 줌 엔진, 폭과 포인터에
따른 셸 CSS, 키보드 층이 여기 있다. 쪽 머리(제목·부제·단추)의 규칙은 [`console-screens.md`](console-screens.md) 「머리 줄」에 있다. 화면을 새로 만들거나 화면 공통 동작을 고치기 전에 읽는다. 셸 CSS/JS 를
자산으로 내보내는 방식은 다음 절 「전송량을 줄이는 응답 gzip 과 셸 자산」에 있다.

### 새 화면을 메뉴에 올리기

화면을 새로 만들면 `SUBNAV`(2단 탭)의 한 줄이 그 화면의 입구다. 머지 큐 화면은 2026-08 부터 있었는데 여기 항목이 없어 URL 로만 닿았다(이슈 #130 2항). 하단 탭 `NAV` 는 다섯 칸이 상한이라 새 화면은 그룹 안 서브탭으로 넣는다(`tests/test_nav.py` 의 `test_nav_is_five_tabs` 가 다섯 경로를 못 박는다). 이 절이 등재 절차의 정본이고, 다른 문서의 같은 주제 절은 여기를 가리킨다.

핵심 화면은 아래 다섯 단계로 올린다. 플러그인 화면은 1단계와 3단계 대신 플러그인 등록 함수에서 `reg.menu(그룹, 경로, 라벨, 아이콘, after=, hotkey=)` 한 번으로 메뉴 항목과 글자를 함께 낸다(`plugin_registry.Reg.menu`, 이슈 #929). 나머지 단계는 같다.

1. `ui.SUBNAV` 의 그룹 튜플에 `(경로, 라벨, 아이콘)` 3-튜플 한 줄을 넣는다. 그룹 안 순서에는 인접 계약이 있으니 `SUBNAV` 주석을 먼저 읽는다. 아이콘은 MSR subset 폰트에 든 ligature 이름이어야 하고, 없으면 [`icons.md`](icons.md) 대로 `bin/regen-msr-subset` 을 돌린다.
2. 그 화면의 `ui.page(active=…)` 를 자기 경로로 맞춘다. 안 맞추면 머지 큐를 보고 있는데 '이슈' 칩이 켜지는 식으로, 지금 어디 있는지가 화면과 어긋난다.
3. `ui.HOTKEY_DEFAULTS` 에 그 화면의 `g` 코드 글자를 넣는다. 영문 소문자(g 제외), 숫자, 쉼표, 마침표, 쌍반점 중 한 글자이고, 다른 화면이나 드로어 바로가기(`EXT_HOTKEY_DEFAULTS`)와 겹치면 안 된다.
4. `tests/test_menu_golden.py` 의 골든 값 `SUBNAV` 와 `HOTKEY_DEFAULTS` 에 같은 항목을 더한다. 그 파일 머리말대로, 일부러 메뉴를 바꾸면 골든도 같이 고친다.
5. 그 화면에서 이슈 상세로 가는 링크가 `?back=<경로>` 를 싣는다면 `issues.BACKS` 에 경로를 넣는다. 빠지면 서버가 back 값을 조용히 버리고 저장 뒤 `/issues` 로 떨어뜨린다. 접힌 경로(`console.ABSORBED`)는 넣지 않는다.

적용 확인: 새 화면을 열었을 때 하단 탭과 서브탭에서 그 화면 칩이 켜진다. 테스트는 `tests/test_keys.py`, `tests/test_menu_golden.py`, `tests/test_nav.py`, `tests/test_menu.py`, `tests/test_icons.py` 가 초록이어야 한다. 2026-10-12 사본 변이로 잰 결과, 3단계를 빠뜨리면 `test_keys.py` 20건(`test_factory_covers_every_screen_with_a_unique_allowed_char` 등)이, 4단계를 빠뜨리면 `test_menu_golden.py` 세 건이, 폰트에 없는 아이콘 이름이면 `test_icons.py` 의 `test_every_icon_name_in_sources_exists_in_font` 와 `test_rendered_pages_use_only_font_backed_icon_names` 가 빨개졌다. 5단계에는 전수 그물이 없다. 등재된 화면마다 그 화면 테스트가 `in issues.BACKS` 를 따로 단언하고(`test_calendar_page.py`, `test_decisions.py`, `test_chat_console.py`), `tests/test_verdict.py` 는 접힌 경로가 끼지 않았는지만 본다.

되돌리기: 1~5단계에서 넣은 항목, 글자, 골든 값, `BACKS` 줄을 함께 지운다. 사용자가 `/keys` 에서 저장해 둔 그 화면의 글자는 지울 필요가 없다. 적재가 모르는 경로를 버린다([`console-screens.md`](console-screens.md) 「`/keys` 단축키 — 설명이 곧 설정(이슈 #349)」 절의 「저장과 적재」).

### 드래그 계약

`REORDER_JS` 는 순서만이 아니라 구획 간 드래그(이슈 #138)도 맡는다. rank 컨테이너 `[data-reorder]` 와 「완료」 줄
`[data-drop="done"]`(이슈 #2344 판단 35 — 완료 접이 카드를 갈음했다) 두 곳을 다루며, 구획이 바뀐 드롭만 `to`, `sid` 를 함께 보낸다. 계약과 함정 전문은
[`docs/console-screens.md`](console-screens.md) 에 있다.

드래그 넷의 취소 배선(이슈 #149)은 이렇게 정했다.

- `pointercancel` 은 `drop` 이 아니라 `cancel` 로 간다. 손을 뗀 게 아니라 브라우저나 OS 가 제스처를 가져간 것이기
  때문이다.
- 취소는 아무것도 안 보내고 화면만 되돌린다. 새로고침도 하지 않는다.
- `lostpointercapture` 를 종료 신호로 쓸 때는 타깃이 우리가 잡은 노드인지 거른다.

마지막 필터는 지금 화면들에서 할 일이 없다. 이 화면들에서 `lostpointercapture` 는 드래그가 사는 동안 0건이다(실측
다섯 자리 × 두 레인 10회). capture 를 `pointerdown` 안에서 잡아 잃을 게 없기 때문이다. 그래도 둔 것은 문턱이 생기는
날을 위해 미리 깔아 둔 가드다. 달력은 문턱 뒤에 capture 를 잡아 이 이벤트가 실제로 발화하고, 거기서 거르지 않은 형태가
폰 저장을 통째로 죽였다. 필터가 죽은 코드가 되지 않도록 라이브 검사가 계약을 양방향으로 쏘아 잰다.

### 시각 표기와 이슈 번호 링크

시각은 `fmt_dt`/`ago`/`ts` 로 낸다. 화면에 원문 ISO 를 내지 않고, 오프셋이 있는 값만 로컬 시각으로 옮긴다.

이슈 참조 링크 `issue_refs`/`link_refs`(이슈 #715)는 본문에서 `[#704]`, `[#90,#92]`, 맨 `#714` 를 찾아 `/issues/<n>`
앵커로 바꾼다. 이 모듈은 tracker 를 모르는 순수 계층이라 번호가 실제로 있는지 확인하지 않는다. 호출부가
`tracker.issue_meta_map` 으로 만든 집합을 `known_ids` 로 넘기고, 그 밖의 번호는 글자로 남는다. 맨 형태 앞의 lookbehind
가 급소다. 없으면 이스케이프된 본문의 `&#39;` 를 이슈 #39 로 읽는다. 앵커 안은 건너뛰므로 같은 글을 두 번 통과시켜도
결과가 같다.

글 속 주소 링크 `esc_links`(이슈 #1498)는 `esc` 한 글에서 `https?://` 주소만 새 창 링크로 감싼다. 괄호·꺾쇠·따옴표·낫표는
주소에 넣지 않고 끝의 `.,;:` 를 뗀다. 원문에서 주소를 찾고 조각마다 `esc` 를 씌운다. 이스케이프된 글에서 찾으면 `&quot;` 의
`;` 가 주소에 붙기 때문이다. `<summary>`·`<button>` 안에는 쓰지 않는다. 누르면 접이나 답이 먼저 받는다.

### 간트 줌 엔진

간트 공용 줌 엔진은 `ZOOM_JS`/`zoom_tools()`(이슈 #141)다. 휠과 버튼으로 움직인다. 설정은 DOM(`[data-zoomer]`)이
싣고 배율은 `:root` 에 꽂는다.

터치스크린 핀치는 쓰지 않는다. 폰 실기기에서 브라우저 기본 핀치줌과 경합해 이슈 #145 로 뺐다. 데스크톱 트랙패드 핀치는
`ctrlKey` 가 붙은 wheel 이라 그대로 동작한다.

### 폭에 따른 두 셸

셸은 폭에 따라 두 관용구로 갈린다(이슈 #167). ≤1179px 은 폰 셸(하단 탭과 슬라이드 드로어)이고, 1180px+ 는 데스크탑
레일이다. 레일 판은 `aside.drawer` 의 `transform` 과 `visibility` 를 되돌려 상시 좌측 레일로 세우고, `nav`, `.topmenu`,
`.scrim`, `.mtog` 를 끈다. 서버 코드는 0줄이다. 드로어가 이미 전 화면을 렌더하기 때문이다.

문턱이 1024 가 아니라 1180 인 이유는 실측이다. 산술 손익분기는 1029px(=772+256)인데 거기서 얻는 본문 폭은 1px 이라 쓰지
않는다. 실측으로 1024 는 본문이 768px 로 오히려 좁아지고, 1100 은 844px(+72)로 레일 자리값을 못 낸다. 1180 은
924px(+152)다. **손익분기와 문턱은 다른 값이다. 산술만 보고 문턱을 내리지 마라.**

레일 판의 배치 규칙은 셋이다.

- 레일 판에서 `position:fixed` 는 본문 margin 을 따라가지 않는다. 그래서 FAB 는 레일 하단(좌측)에 두고, 토스트는 레일
  폭의 절반만큼 밀어 좌표를 직접 옮긴다. FAB 를 본문 칼럼 오른쪽 바깥에 세우면 폭이 좁을수록 여백이 줄어 행 버튼을
  덮는다(시안 D1 실측).
- 레일이 상시 노출이라 `drawer(active)` 는 `.top` 앞에 온다. DOM 끝에 두면 화면 첫 칸에 보이는 내비 19개가 Tab 순서의
  맨 끝으로 밀린다(실측: 80회 안에 도달하지 못했다).
- FAB 껍데기는 `pointer-events:none` 이다. 닫힌 `.fabacts` 가 자리를 차지해 `.fab` 상자(폰 193x210)가 그 밑의 마커를
  통째로 먹고 있었다.

### 포인터와 폭 CSS 함정

화면 CSS 를 고칠 때 되풀이해 걸린 자리다.

- 밀도 압축(`a.ditem` 34px)은 `(pointer:fine)` 안에만 둔다. `min-width` 만으로 가르면 가로 태블릿(1366 CSS px)이
  44px 하단 탭을 잃고 34px 레일만 받는다.
- 터치 타깃 44px 하한은 `@media (pointer:coarse)` 한 블록에 있다(이슈 #240 E3-12, 대상은 `.btn`, `button.pill`,
  `a.pill`, `.chip`, `summary`). 위 `(pointer:fine)` 34px 레일 규칙과 공존한다. 어느 쪽도 `min-width` 로 가르지 마라.
- `(pointer:coarse)` 블록은 상세줄 인라인 링크(`.row-detail a`, E3-24)도 받는다. inline-block 26px 이고 44px 까지
  키우지 않는다. 키우면 윗줄 제목 링크를 가로챈다.
- 넓은 판을 여는 `:has()` 표식은 `.calgrid` 가 아니라 `.calwrap` 이다. 월 뷰에만 있는 클래스로 잡으면 주, 일 뷰가
  324px 좁게 남는다.
- `font:` shorthand 에 `inherit` 를 섞지 마라. 선언이 통째로 무효가 되어, 입력 글자 16px 규칙이 만든 날부터 한 번도
  안 먹었다(E3-10, 그물 `tests/test_issue240_ux_alpha.py`).
- 데스크톱 목록 행 ✓(`form.quickdone`)은 44×44 이고 본문과 44px 간격을 둔다(E3-8). 빠른등록 `.qbtns` 와 칩 줄
  `.chips.scrollx` 의 폰 규칙도 여기 있다. 문턱은 700px 이고 `quickdone` 을 숨기는 값과 같다.

### 최근 화면 칩과 키보드 층

최근 화면 칩 `RECENT_JS`(E3-6)는 서버 렌더가 0줄이다. `localStorage` 방문 스택에서 현재 화면을 뺀 2개를 `.top` 끝에
세우고, 저장소가 없으면 아무것도 그리지 않는다. 칩 앞에는 「최근」 글(`.rlbl`)이 붙는다. 폰(1179px 이하 터치)
머리에서는 묶음째 감추고, 같은 스택을 폰 메뉴 시트 맨 위 「최근」 줄(`web/sheet.js` `recentHtml`)이 싣는다(이슈 #2308).

키보드 층 `KEYS_JS` 와 `HOTKEY_DEFAULTS`(이슈 #349)는 전 화면 공통 한 블록이다. 커서는 행 링크의 진짜 포커스다.
화면을 메뉴에 올릴 때 글자를 넣는 단계와 그것을 재는 테스트는 위 「새 화면을 메뉴에 올리기」에 있다.

## 전송량을 줄이는 응답 gzip 과 셸 자산

이슈 #356 에서 콘솔 응답을 gzip 으로 압축하고, 셸 CSS/JS 를 내용 주소 자산으로 내보냈다. 이 절은 그 계약과 실측이다.
응답 헤더, 압축, 정적 자산 서빙을 고칠 때 읽는다.

### 왜 했나

폰에서 터널 너머로 쓰는 화면이라 전송 바이트가 곧 체감이다. 개선 전에는 어느 화면을 열어도 CSS 96,492B 와 JS 87,667B,
합쳐 약 184KB 의 껍데기를 매번 새로 받았다(본문은 13,209B 로 6.7%). 외부 `<link>`/`<script src>` 가 0건이라 브라우저가
캐시할 것이 없었고 gzip 도 없었다.

### gzip 응답

헤더 조립, 압축, `Vary` 는 한 자리에만 있다. 처음 적을 때 그 자리는 `console.py:148~215` 와 `:1644 _send_bytes` 였다.
2026-10-12 에는 `GZIP_TYPE_DENY` 와 `accepts_gzip` 이 223행 근처, `_send_bytes` 가 2324행 근처에 있으니 줄 번호보다
이름으로 찾는다. `_send`/`_send_plain`/`_send_json` 과 직접 `wfile.write` 하던 11곳이 전부 이 길을 탄다.

함정은 둘이다.

- `accepts_gzip()` 는 `q=0` 을 거절로 읽는다. `'gzip' in value` 로 보면 `gzip;q=0`(보내지 마라)을 수락으로 오독한다.
- `GZIP_TYPE_DENY = ("text/event-stream",)` 이다. SSE 는 지금 `_send_bytes` 를 안 타지만, `text/` 통짜 규칙이 그 갈래를
  기다리고 있다. 압축기가 블록을 채울 때까지 바이트를 물고 있으면 `: ping` keepalive 가 도착하지 못하고, 클라이언트는
  죽은 연결과 구분하지 못한다.

### 셸 자산

셸 자산은 `ui.py` 의 `_register_asset` 호출부가 만든다. 본문은 `web/shell.css`, `web/*.js` 에 있다(이슈 #735, #738).
`_register_asset()` 가 본문 sha256 앞 12자를 이름에 박는다(`shell.f277792b5f3a.css`).

손으로 올리는 버전 상수를 두지 않는다. 그런 상수는 누군가 올리기를 잊는 순간 옛 껍데기를 조용히 서빙하는 게이트가 된다.
해시는 내용에서 나오므로 내용이 바뀌면 URL 이 저절로 바뀐다.

`/assets/` 는 허용목록 라우트다. `asset_response()` 의 사전 조회를 통과하지 못한 이름은 경로 조립에 닿지 못한다. 해시
자산은 `max-age=31536000, immutable` 을 달고, `If-None-Match` 가 오면 304 를 낸다.

화면마다 갈리는 자산은 묶음 밖에 따로 둔다. 시트·패널·키 스크립트가 그렇고, 화면 동작 판이 있는 화면(`ui.page(more=…)`, 이슈 #2310)은
시트 다음에 밀기 엔진(`SWIPE_JS_URL`)과 「더 보기」(`TOPMORE_JS_URL`)를 이 차례로 더 싣는다. 본문에 엔진을 인라인으로 싣는 화면과
겹쳐도 엔진은 한 번만 돈다(`window.esqSwipe` 가 있으면 바로 돌아온다).

플러그인의 전 화면 스크립트(`reg.page_script`, 판 G)는 셸 묶음에 들지 않는다. 플러그인 `web/` 의 파일이 따로
내용주소 자산이 되고, `ui.page` 가 셸 스크립트 다음에 붙인다(`ui.PAGE_SCRIPT_URLS`). 지금은 google 의
`plugins/google/web/caldrag.js` 하나다. 옛 `ui.CALDRAG_JS` 는 셸 안에서 옛 TRACKDRAG(로드맵 끌기, #2348 판 3 로 걷힘) 뒤, PEEK 앞에 섰다.

### 실측

2026-09-13 에 controller 가 독립 측정했다(`evidence/2026-09-12-system-evaluation/fix-verification.md`).

```
경로       before      after+gzip    감소
/db        190,234         2,062     98%
/          195,114         3,051     98%
/issues    491,207        20,263     95%
```

> **주의**
> 본문 쪽 숫자는 잰 날의 DB 로 움직인다. 기준선으로 쓰지 마라. 같은 `/db` 를 2026-09-13 하루에 세 번 다르게 쟀다
> (2,058, 2,062, 2,095. 이슈와 로그가 느는 만큼 같이 는다). 여기 적은 것은 자릿수이지 회귀 판정용 상수가 아니다.

자산 쪽은 내용 해시라 고정이다. 셸 CSS 34,433, 셸 JS 18,217, `sheet.js` 9,408, `keys.js` 3,331 을 더해 65,389B 다(전부
gzip 후). 첫 방문은 여기에 화면 본문 2~20KB 가 붙고, 재방문은 자산이 전부 304 라 본문값만 남는다(`/db` 기준 약 2KB).

옛 표기 "약 60KB"(`evidence/2026-09-12-system-evaluation/fix-verification.md`)는 항목을 적어 두지 않아 무엇이 빠졌는지
되짚을 수 없다. 위 항목별 값이 이 판의 실측이다. 아이콘 폰트 45,652B 는 CSS 가 `@font-face` 로 뒤이어 끌어오는 몫이라 이
합계 밖이다(woff2 는 재압축하지 않는다).

### 남은 위험

`protocol_version` 을 정하지 않아 HTTP/1.0 이고 keep-alive 가 없다. 그래서 냉캐시 첫 방문에 자산 4건이 각각 새 TCP
연결을 연다. 전송량은 줄어도 터널 RTT 4회가 붙는다. HTTP/1.1 전환은 SSE 가 Content-Length 없이 도는 경로라 별도 판이다.

## `notify.py`

`notify.py` 는 모든 알림이 지나는 단일 통로다(동작 전문은 「모듈 색인」의 알림 표). 알림을 보내는 코드를 새로 쓰거나 고칠
때 읽는다.

- 직접 `publish.publish()` 를 부르지 마라. 그물 `tests/test_notify_net.py` 가 소스 전역을 스캔한다. 면제는 발송처 자신과
  home `subexec.py` 뿐이고, subexec 의 회신은 ntfy 발송처 함수를 `notify.sink("ntfy")` 로 직접 부른다.
- `emit()` 은 예외를 흘리지 않고, 원장 쓰기가 실패해도 발송은 시도한다.
- 막힘과 실패를 갈라야 하는 호출부는 `emit_detail()` 을 써라. 둘을 뭉치면 재시도 루프가 헛돌고, 사람이 끈 알림이 유닛
  장애로 둔갑한다.

### 폰에 가는 알림은 세 단계다(이슈 #1231·#1236, 개인 모드)

2026-10 실측에서 평일 폰 알림 약 141건 가운데 할 일이 남은 것은 약 32% 였다. 나머지가 소리를 내면 사람이 폰 알림 전체를 버리게 되므로, 같은 알림도 무게에 따라 갈래를 나눈다. `gate_of` 는 이 갈래를 모른다(`tests/test_notify.py::test_gate_of_is_blind_to_the_notice_class` 가 경계를 지킨다).

| 받는 방식 | 기본으로 받는 종류 | 폰에서 |
|---|---|---|
| 배너 | prio 4~5. 결정(`decision`), 막힘(`blocked`, prio 4. 머지 보류·경합도 이 종류다), 발사 차단(`launch_blocked`), 머지 실패(`merge_fail`), 감시 실패(`watch_fail`) | 배너로 뜬다 |
| 소리 | prio 3. 세션 리포트 둘(`report_done` 완료 리포트, `report_ask` 결정·확인 요청), 링크, `bin/notify`·`phone-say` 가 보내는 `other` 등. 주소가 있으면 알림을 탭해도 열린다(ntfy `click`, 「이슈 열기」 단추와 같은 주소) | 소리만 난다 |
| 낮 묶음 | 통지 일곱 종류(`NOTICE_KINDS`: `merge`, `session_end`, `watch_ok`, `chain_done`, `push_resume`, `merge_resume`, `decision_resume`) | 원장에만 남고(사유 `notice`) 낮 묶음이 센다 |
| 끔 | 없음(사람이 고른 종류만) | 원장에만 남는다(사유 `mute`) |

사람은 종류마다 받는 방식을 고른다(설정 `notify.deliver`, 값 `종류=방식,…`, 방식은 `banner`·`sound`·`digest`·`off`). 판정은 순수 함수 `notify.deliver_of(종류, pref)` 하나가 한다. 명시한 설정이 이기고, 없으면 옛 분류를 읽는다. 음소거(`notify.mute_kinds`)는 끔, 통지 종류는 `notify.phone_notice` 가 `hold`(기본)일 때 낮 묶음, 나머지는 빈 값(중요도대로)이다. 그래서 `notify.deliver` 가 없으면 예전과 똑같이 간다. 배너·소리는 보내는 note 의 중요도만 바꾼다(배너는 최소 4 라 prio 5 는 그대로, 소리는 3). 원장 행의 중요도는 호출부가 준 값 그대로고, 조용시간 관통(prio 5)과 최소 중요도, 몰림 비교도 그 값으로 잰다. 묶음 알림 자신(`notice_digest`, `quiet_digest`)은 받는 방식을 고를 수 없다. 요구와 통지 분류는 `NOTICE_KINDS` 화이트리스트라 목록 밖의 새 종류는 전부 요구고 기본이 중요도대로다. 머지 실패는 통지인 `merge` 에서 떼어 낸 `merge_fail` 이라 요구로 남고 폰에 간다.

낮 묶음으로 안 보낸 알림은 사라지지 않고 묶음이 센다. 설정 `notify.digest_at`(기본 `12:00,18:00`, 빈 값이면 묶음 끔)의 칸마다 무음(prio 2) 알림 `notice_digest` 한 건이 나간다. 제목은 "통지 N건"이고 요구 종류가 섞이면 "알림 N건"이며, 본문에 종류별 건수가 붙는다. 센 대상은 받는 방식이 낮 묶음인 종류(`notify.digest_kinds`)의 보류 행과 조용시간에 선 행이다. 한 행은 한 묶음에만 든다. 낮 묶음이 도는 동안(낮 묶음 종류가 있고 칸이 있을 때)은 조용시간에 선 낮 묶음 종류가 다음 낮 묶음에 들어가고, 아침 「밤사이」는 나머지만 센다. 낮 묶음이 안 돌면(낮 묶음 종류가 없거나 칸이 비었을 때) 밤 행은 전부 「밤사이」가 센다. 그동안 `notify.digest_since` 는 tick 마다 지금으로 따라가서, 묶음을 되살린 첫 칸이 쉬던 동안의 행을 다시 세지 않는다.

몰림 억제도 있다. 같은 이슈의 요구 알림이 **실제로 보낸** 요구 알림 뒤 10분(`BURST_MIN`) 안에 또 오면 보내지 않고 사유 `burst` 로 원장에 남긴다. 앞의 것의 중요도가 이번 것 **이상**일 때만이다. 발사 알림(3) 뒤의 막힘·결정(4)은 묶이지 않고 배너로 간다. 방금 닿은 알림으로 사람이 그 이슈를 이미 보러 오므로 「알렸다」로 센다. 이슈가 없는 알림은 세션이 보내는 링크 종류(`other`, `report_done`, `report_ask`)일 때만 같은 url 을 키로 삼고, 그 밖에는 키가 없어 몰림에 걸리지 않는다. 세션 리포트는 이슈 칸이 비어도 제목 머리의 `#N` 을 이슈로 읽으므로(`notify.issue_from_title`, `bin/notify` 와 `/api/notify` 가 쓴다) 결정 배너 뒤 몇 분 안의 리포트 링크는 그 결정에 묶인다. 반대로 완료 리포트(`report_done`)는 완료 리포트만 접는다 — 리포트 링크 몇 초 뒤의 같은 이슈 「봐 달라」(`report_ask`)를 삼키면 할 일이 폰에 안 온다. `watch_fail`, prio 5 이상, 통지 종류도 몰림에 걸리지 않는다. 장애는 건마다 다른 점검이고, 긴급과 통지는 서로를 삼키면 안 되기 때문이다. 발사 차단 알림은 `issues.py` 의 세 자리(재발사, 프리플라이트, 발사 자리 차단)가 이슈마다 하루 한 건이다. 그 한 건은 폰에 닿은 것만 센다(`dedup_sent_only`). 새벽 조용시간에 막힌 시도가 그날 아침 배너를 먹지 않는다. 결정 기한 차단(`batch.py`)은 그대로 결정 회차마다 나간다. 전사 실패 알림은 첫 실패에서만 나간다.

재알림 간격도 있다(이슈 #1321). 발사 차단(`BACKOFF_KINDS`)은 같은 날 같은 제목으로 **폰에 닿은** 횟수가 늘수록 다음 것을 늦춘다. 첫 번째는 바로, 두 번째는 앞의 것이 닿은 지 60분 뒤, 세 번째는 240분 뒤, 그다음은 그날 끝까지 안 보낸다(`BACKOFF_MIN`). 막힌 행은 사유 `backoff` 로 원장에 남고, 몰림과 같은 이유로 「알렸다」로 센다. 순서는 몰림 뒤다. 긴급(prio 5)은 걸지 않는다. 결정은 넣지 않는다 — 「알렸다」로 돌아오면 호출부가 결정 기한 시계를 폰 알림 없이 시작한다. 알림함은 같은 날 같은 종류·같은 제목의 행을 한 줄로 접고 횟수 배지(`×N`)를 단다(`notify.recent(fold=True)`). 미확인 수도 접은 줄로 세고(`unread_count(fold=True)`), 접힌 줄을 누르면 그 묶음이 모두 읽힌다. push 재개가 연속 세 번(`batch.PUSH_FAIL_OFF`) 발사에 실패하면 그 이슈의 `wait:push` 를 떼고 `[push 재개 끔]` 로그와 발사 차단 알림 한 번을 남긴다. 그 알림은 몰림을 타지 않는다(`emit_detail(burst=False)`) — 바로 앞의 같은 이슈 차단 알림에 먹히면 예약이 꺼진 것을 모른다.

폰 웹 푸시는 받는 방식과 따로 다섯 갈래(낱장 셋, 카드에 접힘 둘)로 가른다(이슈 #20072, `notify.phone_class` — 순수 함수). 할 일(`TODO_KINDS`)·내 글에 온 답(사람이 그 이슈 세션에 글을 보낸 뒤 `REPLY_MIN` 15분 안의 `other`)·크게(사람이 배너·소리로 명시한 종류)는 낱장으로 가고, 확인할 것과 소식은 낱장 없이 맨 위 카드(`wd.status`)에 접힌다. 갈래 없이 보낸 세션 알림(`bin/notify`)은 소식이다(사람이 그 이슈 세션에 글을 보낸 뒤 15분 안의 한 줄은 내 글에 온 답으로 울린다). 그리고 사람에게 고르거나 해 보라고 청하는 줄만 `--kind ask` 로 할 일이 된다. 폰 쪽 동작은 [`plugins/webpush/README.md`](../plugins/webpush/README.md).

받는 방식과 묶음 시각은 `/notifications` 의 「알림 설정」에서 바꾼다. 종류마다 한 줄인 표(종류, 기본, 받는 방식)이고 할 일(요구)과 통지로 나뉜다. 저장하면 「기본」이 아닌 줄만 `notify.deliver` 에 적고 `notify.mute_kinds` 는 비운다. 옛 음소거 종류는 표에서 「끔」으로 미리 골라져 있어 처음 저장해도 풀리지 않는다. `notify.phone_notice` 는 화면에서 고치지 않고 저장값이 통지의 기본으로만 쓰인다.

해소된 폰 알림은 거둔다(이슈 #2354, `retract.py`). `_send_row` 가 원장 행 번호로 만든 표지 `n<id>` 를 note 의 `seq` 에 싣고, ntfy 발송처가 그 값을 `sequence_id` 로 보낸다. tick 은 `check_agents` 바로 뒤에 `retract.sweep` 을 돌린다. 요구 다섯 종류(`decision`, `watch_fail`, `perm_ask`, `blocked`, `merge_fail`) 가운데 해소된 알림을 발송처의 거두기 함수로 치우고 `notification.cleared_at` 에 그 시각을 적는다. 거두기 함수는 발송처 표와 같은 규칙의 `register_clearers`·`clearer` 표에 있고, 플러그인은 자기 발송처 이름으로 `reg.sink_clear` 를 부른다. ntfy 는 `PUT <서버>/<토픽>/<표지>/clear` 라 폰 알림판에서만 치우고 앱 기록은 읽음으로 남는다. 거두기가 실패한 행은 다음 tick 이 다시 본다. 해소 판정은 `retract.resolved` 하나가 원장 행의 칸으로 한다. 판정 표에 안 맞는 모양(이슈 없는 push 실패, 실행기 꺼짐, 머지 확인 불가, 근거 없이 나간 옛 행 등)은 거두지 않는다. 잘못 거두면 사람이 할 일이 폰에서 사라지기 때문이다. 세션 막힘은 상태 맵이 그 세션을 막혔다고 하면 거두지 않고, 맵이 비면 이슈가 닫혔을 때만 거둔다. 머지 실패는 이슈 상태로 거두지 않는다(등록 때 이슈가 닫힌다). 거둔 행은 dedup(`_seen`)에 세지 않는다. 한 번 실패한 거두기 함수는 그 회차에서 더 안 부르고, 회차당 50행까지만 거둔다. 표지 없이 나간 옛 행은 가리킬 수 없어서, 첫 tick 이 그때의 최대 id 를 설정 `notify.clear_from_id` 에 적고 그 뒤 행만 본다. 보는 창은 7일이다.

판정 없음으로 남았던 네 모양은 이슈 #2355 가 판정을 더했다(spec `specs/2026-12-04-ntfy-retract-four-design.md`). 원장에 근거가 없는 것은 발송 때 싣는다 — `emit`·`emit_detail` 의 `refs`(dict)가 원장 칸 `notification.refs` 에 JSON 글로 적힌다(게이트에 막힌 행도). 묶음 결정 알림(`hold_review.ask`·`disposition._run_sample`, url `/decisions`)은 `{"decisions": [...]}` 를 싣고 그 결정이 모두 열려 있지 않으면 거둔다. 머지 워커 알림(`merge_worker._notify`)은 `{"merge_request": id}` 를 싣는다 — 라벨 `push 실패` 는 그 머지 sha 가 `origin/<base>` 의 조상이면, `배포 실패` 는 배포하는 저장소이고 배포 표(`deploymark`)가 그 sha 를 「배포됨」으로 가르면 거둔다. 권한 요청의 첫 알림과 다시 알림(`perm_ask:`·`perm_ask_again:`)은 요청이 닫혔거나 마감이 지났거나 맥박이 5분 넘게 끊겼을 때 거둔다(`permask.is_gone` — 화면의 60초보다 길어 배포로 콘솔이 쉬는 동안 산 요청의 알림을 안 내린다). 마감 알림 가운데 이슈 카드의 것(원장에 이슈가 실린다)은 늦은 답이나 이슈 닫힘으로, 그 밖의 터미널 넘김은 `perm_ask.session_id` 앞 8자가 새 상태 맵에서 빠졌으면 거둔다 — 맵 파일 mtime(성공 조회마다 다시 쓴다)이 알림 뒤이고 지금에서 2 tick 안일 때만 새 맵이고, 비었거나 낡은 맵이면 그 세션의 이슈가 `done` 일 때만 거둔다. 관제소가 모르는 세션은 판정 없음이다. 판정 재료를 플러그인만 아는 알림은 플러그인이 판정을 등록한다 — `reg.notify_resolver(dedup 접두, fn(row, now))` 가 `register_resolvers`·`resolver_for`(가장 긴 접두) 표에 들고, `retract.resolved` 가 거두기 종류 행에서 그것을 먼저 부른다(True 만 해소, 예외는 판정 없음). tick 은 화면 밖 종류 `resolvers` 로 싣는다. 개인 플러그인 `claude_accounts` 가 `claude-relogin:`·`claude-deadline:` 두 접두를 건다(마감은 두 칸 이상 뒤로 옮겨졌을 때만 해소). 콘솔 적재는 접두 겹침을 발송처를 넣기 전에 검사한다(`check_resolvers`). 깨진 근거·git 실패·시한 초과는 판정 없음이다.

## `notifications.py`

`notifications.py` 는 알림함 화면 `/notifications` 다. 비서 그룹의 서브탭이다. 알림함 동작을 고칠 때 읽는다.

- 막힌 알림도 사유 꼬리 낱말(회색)과 함께 보여 준다. 왜 폰이 안 울렸는지가 화면에 있어야 설정을 고칠 수 있다. 못 보낸 알림만
  빨간 「못 보냄」이고, 보낸 알림엔 표지가 없다(이슈 #2308 판 3 — 옛 색 알약은 걷었다).
- 라우트는 반드시 302 를 낸다. 안 내면 상태만 바뀌고 화면은 백지다(2026-08-21 리뷰 C1).
- 한 화면에 50건을 내고 「더 보기」는 `?n=` 이다. 이 값은 상한이지 오프셋이 아니다. 그래서 새 알림이 끼어도 행이 겹치거나
  빠지지 않는다.
- 「모두 읽음」은 목록 위 머리에 있고, 미확인이 0이면 없다.
- 처음 열면 「모두」(요구·통지 한 목록)다. 칩은 「모두」·결정·리포트·막힘·머지 실패와 「갈래 더」 체크 목록(나머지 종류 전부)이고,
  수가 없고 폭과 무관하게 감싼다. 행 머리 아이콘은 갈래 여섯(`BRANCHES`)이고, 제목 머리 이모지는 화면에서만 뗀다(이슈 #2308
  판 3 — 옛 33칩·0건 숨김·폰 가로 스크롤·접힌 통지 묶음은 걷었다). 상세는 [`console-screens.md`](console-screens.md)
  「알림함 갈래·거르기·꼬리 낱말」.

## 알림을 눌렀을 때 (`web/sw.js`·`web/noteover.js`·`web/noteback.js`)

알림을 눌러 승인이나 결정에 답한 뒤 보던 화면으로 한 번에 돌아오게 한다(이슈 #20043). 설치 앱 창의 `navigate-new`(#776)와 같은 뜻이다 —
보던 화면이 말없이 사라지지 않는다.

| 보던 창 | 하는 일 | 돌아오기 |
|---|---|---|
| 셸 스크립트가 있는 관제소 화면 | 워커가 `wd-over` 로 주소를 건네고, 화면이 `<dialog>` 안 iframe 으로 덮은 뒤 `true` 로 답한다 | 「닫고 보던 화면으로」·Esc·뒤로 가기·판 안 대화 면의 [‹]. 밑의 쪽은 떠나지 않아 스크롤과 쓰던 글이 그대로다 |
| 스크립트가 없는 화면(사진, 리포트 원문, 제품 문서)과 스스로 새로 고치는 현황 화면 | 답이 없어(1.5초) 워커가 그 창을 옮기고 도착한 쪽에 `wd-moved` 를 보낸다 | 「← 보던 화면으로」. 방문 기록(Navigation API)에 앞 자리가 실제로 있을 때만 선다 |
| 관제소 창이 없거나 다른 출처(사내 주소 앱과 사외 길 앱)뿐 | 새 창을 연다 | 없다. 브라우저가 다른 출처의 창을 워커에 안 보인다. 보던 앱은 그대로 남아 있어 앱 전환으로 돌아간다 |

- 창이 여럿이면 마지막으로 보던 창이다. `clients.matchAll` 의 차례는 본 차례가 아니라서(Chrome 155 실측) 화면이 앞에 올 때마다 `wd-seen` 을
  보내고 워커가 창 id 를 캐시 `wd-seen` 에 적는다. 포커스가 있는 창이 먼저다.
- 적힌 창은 답할 스크립트가 있으니 앞으로 온 뒤 8초까지 기다린다(얼어 있던 폰 화면). 아무것도 못 열면 알림을 소리 없이 되돌린다.
- 돌아갈 주소를 주소 칸이나 저장소에 싣지 않는다. 승인 키가 든 주소는 iframe `src` 와 방문 기록에만 있다.
- 승인 화면의 CSP 는 `noteback.js` 한 벌만 해시로 열고 `frame-ancestors 'self'` 다. 그림·음성·영상 첨부의 `sandbox` 에는 `allow-same-origin` 이
  있다 — 빼면 그 창이 워커와 방문 기록에 안 잡혀 돌아올 길이 없다(스크립트는 여전히 막힌다).
- 하네스는 `tests/live/notify-return.mjs` 다. 안드로이드 앱의 뒤로 손짓과 얼었던 창 깨우기는 헤드리스로 못 잰다.

## `permask.py`

`permask.py` 는 백그라운드 세션의 권한 요청을 폰으로 묻고 답을 세션에 돌려주는 모듈이다(이슈 #1992·#20020). 경로, 키, 훅을
고칠 때 읽는다. 사람이 쓰는 법은 [`console-guide-4-watch.html`](console-guide-4-watch.html#perm) 에 있다.

경로는 다섯이다.

| 경로 | 자격 | 하는 일 |
|---|---|---|
| `POST /api/perm` | 헤더 토큰(라우트 표) | 훅 입력 JSON 으로 요청을 만든다. 응답 `{"id","key","expires_at","ttl_sec","notified","wait"}` 에만 키가 실린다 |
| `GET /api/perm/<id>` | 헤더 토큰(GET 사슬) | `{"state","reason","answers"}`. 훅이 3초마다 묻고 그것이 맥박이다. `answers` 는 패널이 카드에 낸 답(없으면 `{}`). 「아직 답 없음」은 감사 로그에 안 적는다 |
| `POST /api/perm/<id>/expire` | 헤더 토큰(라우트 표) | 훅이 마감에 부른다. `pending` 일 때만 `expired` 로 바꾸고 마감 알림을 낸다 |
| `POST /api/perm/<id>/terminal` | 헤더 토큰(라우트 표) | 훅이 그 도구 호출이 이미 끝난 것을 보고 부른다. 본문 JSON 의 `why` 는 `answered`·`denied`·`gone` 이고, 빈 본문(질문 카드·옛 훅)과 모르는 값은 `answered` 다. 알림 없음 |
| `GET /perm/<키>`, `POST /perm/<키>/answer` | 키 | 답하는 화면과 답하기. 표 밖 갈래이고, 토큰 없이 받는 POST 는 이것 하나다 |

권한 요청(`can_answer=0`)은 훅이 기다리는 동안 열려 있다.

- 훅이 만들기 본문에 `watch: 1` 을 실으면 마감은 3일(`MAX_TTL_SEC`) 하나다. 이 표지는 먼저 끝난 요청을 스스로 닫는 훅이라는 뜻이다. 훅 상한(`PERM_ASK_MAX_SEC` 기본 259230초)과 `hooks.json` timeout(259260초)이 그보다 길다. Claude
  Code 는 훅 timeout 을 2^31ms 로만 묶는다(2.1.337 실측). 옛 timeout 을 들고 도는 세션은 제 상한에서 `/expire` 를 치므로 마감 알림은
  마감 길이를 말하지 않는다.
- 표지가 있는 요청은 폰 알림이 안 갔어도(조용시간·음소거·발송 실패) 닫지 않고 `wait` 는 참이다.
- 표지가 없는 요청은 이미 도는 세션의 옛 훅이 만든 것이다. 옛 훅은 터미널 답을 모른 채 마감까지 맥박을 이으므로 마감이 30분(`TTL_SEC`)이다.
  조용시간에 막혔으면 조용시간 끝 + 30분이고(`quiet_deadline`, 이슈 #20002, 상한 `OLD_TTL_SEC` 12시간), 그 밖의 까닭으로 폰에 안 갔으면
  바로 닫고 `wait` 가 거짓이다.
- 맥박은 칸 `seen_at` 이다. `api_state` 가 10초 넘게 낡았을 때만 적고(`_beat`), 60초(`SEEN_STALE_SEC`) 넘게 끊기면 듣는 훅이 없는
  것이라 `expired`(까닭 `GONE_REASON`)로 읽고 답도 안 받는다. 표의 상태는 안 바꾸므로 콘솔 재시작 뒤 훅이 다시 물으면 열린다.
  `api_state` 는 맥박을 적은 뒤에 판정한다. 읽는 조건(`_is_open`)과 답하는 UPDATE 의 조건(`OPEN_SQL`)은 한 짝이고 시험이 같은지 잰다.
- 먼저 끝난 요청은 훅이 닫는다. 본 세션에서 위험한 삭제로 의심한 명령은 2분 무응답이면 Claude Code 가 스스로 거절하는데, 그 뒤에도
  훅은 살아 있다. 훅의 `CallWatch` 가 세션 기록에서 이름과 입력이 같은 `tool_use` 의 `tool_result` 를 찾아 까닭을 알린다. 기록은 본
  세션이면 `transcript_path`, subagent 면 그 옆 폴더의 `subagents/agent-<agent_id>.jsonl` 이다. 훅이 시작할 때의 파일 크기로 앞서 돈
  같은 명령을 가리고, 나란한 같은 호출은 다 끝나야 닫는다. 새로 붙은 줄만 읽는다.
- 터미널에서 승인한 명령이 오래 돌면 그동안 기록에는 결과가 없다. 그래서 본 세션의 요청이면 훅의 `DialogWatch` 가 세션 등록부
  (`<설정 자리>/sessions/<Claude pid>.json`)의 `status` 도 본다. `waiting` 을 한 번 본 뒤 다른 상태가 4초(`LEFT_SEC`) 넘게 이어지면
  `answered` 로 닫는다. 4초는 줄 선 권한 창 둘 사이의 깜빡임을 거르는 값이고, 묻는 간격까지 더해 실측 8초쯤 걸린다. 등록부를 못 읽거나
  `sessionId` 가 다르면 판정하지 않는다. subagent 의 요청(`agent_id`)은 훅이 기다리는 내내 등록부가 `busy` 라 보지 않는다 — 터미널에서
  승인한 subagent 의 명령은 결과가 기록에 와야 닫힌다.
- 훅은 부모 pid 가 바뀌었는지도 물을 때마다 본다. 바뀌었으면 Claude 가 신호를 줄 틈 없이 죽은 것(SIGKILL·OOM)이라 `gone` 으로 닫고
  끝난다. 안 보면 고아가 된 훅이 맥박을 3일 동안 잇는다.
- 훅은 서버의 답(승인·거절)을 내기 직전에도 셋을 한 번 더 본다. 등록부가 막 `waiting` 을 벗어났으면 정해질 때까지 몇 초 더 본다. 이미
  끝났으면 답을 내지 않고 `/terminal` 을 친다. 그때 행의 답과 거절 사유는 그대로 두고 칸 `late_why` 에 까닭만 적혀, 화면이 「승인이
  늦었다」·「거절이 늦었다」고 말한다. 훅이 세션에 낸 답에는 `/terminal` 을 치지 않는다.
- 터미널에서 Esc 로 거절하면 하네스가 훅에 SIGTERM 을 보낸다. 훅의 `StopGuard` 가 기록을 한 번 더 보고 `/terminal` 을 시한 2초로 친 뒤
  출력 없이 0 으로 끝난다(아직 결과가 없으면 `gone`, SIGHUP·SIGINT 도 같다). 행이 바로 닫혀 늦게 누른 승인이 안 들어가고, 이미 답한
  행이면 위와 같이 늦은 답이 된다. 맥박 60초는 훅이 SIGKILL 로 죽었을 때의 몫이다. `hooks.json` 은 이 훅을 `exec` 로 부른다 — `/bin/sh` 가 dash 면
  `test … && python3 …` 의 셸이 남아 신호를 받고 훅은 못 받는다. 부모 pid 를 Claude 로 읽는 것도 `exec` 에 기댄다.
- 닫힌 화면의 글은 `closed_text` 하나가 정한다: 터미널에서 답함(`TERMINAL_REASON`), Claude Code 가 거절함(`DENIED_REASON`), 세션이 더
  기다리지 않음(`GONE_REASON`), 마감 지남(까닭 빈 글), 승인·거절이 늦었다(답한 행 + `late_why`). 답한 화면과 닫힌 화면에는 그 세션을 보는
  링크(`session_path` — 이슈 대화 면의 그 회차, 이슈가 없으면 `/sessions?s=<id8>`)가 붙는다. 마감 알림도 같은 자리를 연다.
- 답이 없으면 `tick.check_perm_asks` 가 알린다(`notify_again`). 첫 알림이 지금 폰에 없으면(안 갔거나 거둬졌다) 첫 알림을 내고(dedup
  `perm_ask:<id>`), 닿은 지 30분(`AGAIN_SEC`)이 지났으면 다시 알림을 한 번 낸다(dedup `perm_ask_again:<id>`). 밤에 선 요청은 조용시간 끝과 그 30분 뒤에 간다. 콘솔이 5분 넘게 쉬어 다시 알림까지 거둬졌으면
  맥박이 돌아온 뒤 한 번 더 낸다(거둘 때마다 한 번). 마감이 5분(`tick.PERM_LAST_SEC`)도 안 남았으면 안 낸다 — 곧 마감 알림이 간다. 조용시간·음소거·낮 묶음·최소 중요도에 막힐 때는
  시도하지 않아 원장에 막힌 행이 안 쌓이고, 발송이 실패하면 30분 뒤에 다시 한다.
- 화면이 쓰는 함수: `open_by_sid`(세션 id → 가장 오래 기다린 열린 요청 행), `open_rows`(열린 요청 행들), `recent_of`(세션들의 요청을 지금
  본 상태로 — 대화 면), `closed_at`(세션 id → 마지막으로 닫힌 시각), `one_line`(명령 한 줄), `perm_path`(요청 → 승인 화면 경로
  `/perm/<키>`, 첫 알림의 원장 주소에서 읽는다). 표의 `state` 를 바로 읽지 않는다 — 훅이 죽은 요청이 3일 동안 `pending` 으로 보인다.
- 세션 목록·지금·이슈·할 일 화면에 서는 길은 `sessionlist.with_perms` 하나다. 세션 목록 행(10초 캐시)을 **읽을 때마다** 열린 요청을 한 번
  조회해 입히므로(`_assembled`), 캐시가 묵어도 요청이 열리고 닫히는 것은 바로 보인다. 열린 요청이 있는 산 세션은 등록부가 `busy` 여도
  `perm` 이고 `perm` 칸에 승인 화면 경로와 명령 한 줄이 실린다. 질문 카드·글 승인·계정 한도에 걸린 행에는 안 입힌다. 열린 요청이 없는데
  등록부가 `permission prompt` 를 기다린다고 하면(`transcript.perm_wait`) 그대로 `perm` 이되 경로가 없어 행 동작은 「열기」다. 다만 그
  행을 만들기 전이나 막 뒤(5초)에 요청이 닫혔으면 등록부가 늦은 것이라 풀린 뒤의 행(`after`)으로 바꾼다.
- 열려 있던 화면은 신선도 감시기의 낱말 `perms` 로 안다(「화면 신선도 감시기」 절).

지키는 것은 다음이다. 시험은 `tests/test_permask.py`·`test_permask_life.py`·`test_permask_quiet.py`·`test_permask_console.py`·
`test_perm_ask_hook.py`·`test_perm_ask_watch.py` 가 잰다.

- 키 원문은 `perm_ask` 표에 두지 않는다. sha256 hex 만 두고, 감사 로그(`ops.log`)에서도 `console._log` 가 `/perm/<key>` 로
  걷는다. 원문이 남는 자리는 만들기 응답과 알림 주소(알림 원장 `notification.url` 포함)뿐이다.
- 답하기와 만료하기는 각각 한 문장 UPDATE 다. 답하기는 `OPEN_SQL`, 만료하기는 `state='pending'` 조건이라 키 하나는 한 번만 답하고,
  마감 직전에 들어온 답을 만료가 덮지 않는다.
- 화면은 셸(`ui.page`)을 쓰지 않는 단독 HTML 이다. 셸은 마킹 토글에 공유 토큰을 싣기 때문이다. 응답에는
  `Cache-Control: no-store`, `Referrer-Policy: same-origin`(같은 출처에만 Referer 가 간다 — 사외 길의 문지기가 그 Referer 로 접두를 대조한다)와 스크립트를 막는 CSP 가 붙는다. 답한 뒤에는 명령 전문을 내지 않는다.
- 훅은 서버 상태가 정확히 `allow` 일 때만 allow 를 낸다. 포그라운드 세션(env `CLAUDE_JOB_DIR` 없음), 관제소를 못 찾음, 토큰 없음,
  요청 실패, 예외는 모두 출력 없이 0 이라 터미널 창이 뜬다. 토큰과 주소는 `bin/notify` 와 같은 `config.cli_token` 이다.
- 훅의 마감은 서버가 준 `ttl_sec`(상대값)을 먼저 쓰고, 없을 때만 `expires_at` 을 읽는다.
- 세션 이름은 `$CLAUDE_JOB_DIR/state.json` 의 `name`, 없으면 `respawnFlags` 의 `--name` 다음 값, 없으면 `session_id` 앞 8자다.

같은 훅 묶음의 예방 훅 `heredoc-dollar-guard.py`(`PreToolUse`, matcher `Bash`)는 heredoc 연산자 뒤에 `$$(` 가 있는 명령을 실행 전에
막고 Write 도구로 쓰라는 사유를 돌려준다. 내장 안전 검사가 그 꼴에 사람 승인을 묻기 때문이다.

질문 카드(이슈 #2112 설계 5.6)는 같은 표·같은 경로를 넓혀 쓴다.

- 표 `perm_ask` 의 칸 둘을 쓴다. `answers`(패널 답 JSON 글, 기본 빈 글)와 `can_answer`(0/1)다. 옛 DB 는 `_MIGRATE_COLS`
  가 같은 차례로 더한다. 훅이 `AskUserQuestion` 요청에 `can_answer: true`(정확히 참)를 실을 때만 1 이다.
- 이슈 카드는 `can_answer` 이고 세션이 관제소 이슈에 붙은(`tracker.issue_of_sid`) 행이다(`permask.issue_card`). 폰 알림이 안
  가도 닫지 않고 만들기 응답의 `wait` 가 참이라 훅이 기다린다. 이슈에 안 붙은 카드는 폰 알림이 안 갔으면 그 자리에서 `expired` 로
  닫히고 훅은 바로 터미널 창으로 넘긴다. 마감은 30분(`TTL_SEC`)이고 맥박 판정은 걸지 않는다.
- 이슈 카드의 알림 제목은 「질문 카드: <이름>」이고 주소는 그 이슈 대화 면의 그 회차 자리(`/issues/<id>/talk#s-<sid8>`,
  이슈 #2245 — sid8 은 `tracker.session_of_sid` 가 찾은 세션 행의 bg, 없으면 claude sid 앞 8자로 대화 면 실의 열쇠와
  같다), 알림 원장 `issue_id` 는 그 이슈다. 마감 알림도 「질문 카드 30분 — 세션이 답을 기다리며 턴을 끝냈다」로 같은
  자리를 연다. `/perm/<키>` 화면의 「이슈 #N 화면 열기」도 같은 자리다.
- 패널 답은 `answer_card` 한 문장 UPDATE(`state='pending' AND can_answer=1 AND expires_at > 지금`)다. 0행이면 사유
  `answered`·`terminal`·`expired`·`missing` 을 돌려준다. 카드 행은 `open_card` 가 세션 id 와 질문 글(`questions`)로 찾는다.
- 카드 행 찾기의 한 규칙은 `card_of(conn, sid, rows)` 다. 기록의 마지막 턴(꼬리 턴 포함) 마지막 도구가 `AskUserQuestion` 이면 그
  도구와, `open_card` 가 찾은 행 가운데 그 도구 시각(초)에 또는 뒤에 만든 행을 돌려준다. 같은 물음을 다시 물은 새 카드에 옛 행을
  붙이지 않는다. 닫힌 카드(도구에 결과가 있거나 그 턴이 Esc 로 끝남)는 행이 `expired`(마감 deny 뒤)·`allow`(먼저 답함)일 때만
  카드다 — 터미널에서 답했거나 끊긴 카드에는 답하지도, 그 때문에 세션을 끄지도 않는다. `expired` 행이라도 도구 결과가 마감 deny(`is_error`)가 아니라 답이면 카드가 아니다 — 마감 순간 터미널에서 답했고 세션은 그 답으로 이었다(#2112 합격 측정 D2). 패널 조작(`sessionacts`)과 붙박이 그리기가
  같이 쓴다.
- 마감 뒤 답을 새 글로 보낼 때는 `claim_late` 한 문장(`expired` 이거나 마감 지난 `pending`, `answers=''`)으로 행을 잡은 쪽만
  보낸다(`answers` 에 답, `answered_ua='panel-msg'`). 훅은 `allow` 가 아닌 행의 `answers` 를 결정으로 쓰지 않는다. 글도 행도 못
  남겼으면 `unclaim_late` 로 놓는다.
- 권한 답(`answer`)은 `can_answer=0` 행만 바꾼다. `/perm/<키>` 화면은 카드 행에 승인 폼 대신 이슈 화면 안내와 링크만 낸다
  — 카드 행에 승인이 붙는 길은 없다.

ntfy 발송처는 note 에 `actions` 가 있으면 몸통 탭(`click`)을 싣지 않되, note 주소를 여는 `view` 단추가 있으면 몸통 탭도 그
주소로 단다(`plugins/ntfy/publish.py`). 그래서 이 알림은 몸통을 눌러도, 「열기」 단추를 눌러도 화면이 열린다.

## `codeopen.py`

`codeopen.py` 는 `/o/<슬러그>` 를 code-server 열기 URL 로 302 하는 모듈이다. 열기 경로나 워크트리 이름 해석을 고칠 때
읽는다.

- 경로는 입력에서 오지 않는다. 슬러그는 `git worktree list` 허용목록(`config.CODE_OPEN_REPOS`)의 키로만 쓰이고,
  `Location` 에 실리는 절대경로는 그 값이다.
- 이름조각은 `bin/wt` 규약대로 접두가 유일할 때만 푼다. 모호하면 열지 않고 후보를 보여 준다.
- 없어진 워크트리는 목록에서 뺀다. `git worktree list` 는 지워진 것도 `prunable` 로 계속 내는데, 그대로 302 를 내면
  '열렸다'는 착시만 준다. `bin/wt` 가 같은 결함으로 지적받은 자리다.

## `gitlog.py`

`gitlog.py` 는 커밋과 범위를 읽는 경량 뷰 `/git/<repo>/<rev>` 다. 그래프, 이력, 브랜치 조작은 code-server 확장 몫이고, 이
화면은 입구(`/work`, 이슈 커밋 카드, 머지 큐)에서 한 번에 읽는 용도다. 화면 상세는 `docs/console-screens.md` 에 있다.

### 입력 검증과 재사용

repo 는 `MERGE_REPOS` 키만 받고, rev 는 `REV_RE` 를 통과한 뒤에만 git 에 넘긴다(fail-closed). diff-report 의 순수
함수(`render_diff`, `fold`, `code_url` 등)만 재사용하고 I/O 는 자체 `_git`(60초)으로 한다.

### 커밋 제목의 이슈 링크

커밋 제목의 이슈 링크는 `ui.link_refs` 에 맡긴다(이슈 #715). `link_issues(subject, known_ids)` 가 껍데기이고, 실존 확인
함수는 console 이 `render_page(known_of=…)` 로 넣는다.

확인을 여기서 하지 않는 이유는 순서다. 확인할 번호는 커밋 제목에서 나오는데, 그 제목을 읽는 이 모듈은 git 전용이라
tracker 를 import 하지 않는다. 쿼리는 화면 한 장에 한 번이다(`_known` 이 제목을 모아 한 번만 부른다). 못 물어보면 아무것도
링크하지 않는다.

## `codecache.py`

`codecache.py` 는 ref 스냅샷 캐시다. 캐시 수명이나 검색 인자를 고칠 때 읽는다.

- 키는 sha 다. 브랜치가 움직이면 새 스냅샷이 생기고, 상한 10개와 7일 미접근 기준으로 evict 한다.
- 생성은 `.lock` 으로 한 번만 하고 `.tmp`→rename 으로 원자적으로 바꾼다. 잠겨 있으면 `Pending` 을 낸다.
- rg 인자는 `-e <q> -- .` 다. `-I` 는 쓰지 마라. rg 의 `-I` 는 파일명을 숨긴다.

## `codeview.py`

`codeview.py` 는 코드 탐색 화면 `/code` 다. 화면 동작 전문은 `docs/console-screens.md` 에 있고, 여기는 구현 함정 둘이다.

- pygments 는 지연 import 하고, 없으면 없다고 실토한다. lexer 에 `stripnl=False` 를 주지 않으면 lexer 가 빈 줄을 먹어
  길이 가드가 평문 폴백으로 떨어진다. 그때 앵커는 지켜지고 하이라이트만 빠진다.
- code-server 편집 링크는 `codeopen.branch_map` 의 실체가 1개일 때만 단다.
- 원격 브랜치 변경 화면(`_remote_changes`)의 갈래 판정은 `render_changes` 머리 한 줄이다. 개인 모드이고, ref 가
  `origin/<base>` 가 아니며, 같은 이름 로컬이 없는 `origin/*`(`remotebranch.is_remote_only`)일 때만 간다. 같은
  판정을 `_is_remote_screen` 이 파일 머리 단추(`_rv_file_tool`)와 범위(`_range_of`)에 쓴다.
- 본 기록 적기(`codeseen.record`)는 `_remote_changes` 한 곳뿐이다. 트리·파일·diff 화면과 바꾸기는 적지 않는다(결정
  48). 그래서 범위를 잇는 다른 화면은 주소의 `from`·`to`·`mode` 로만 범위를 받는다(`_range_of` 가 `rev-list --count`
  한 번으로 두 sha 와 커밋 수를 함께 잰다).
- 파일·diff 위 앞·다음 띠는 범위 커밋 수가 `BAND_INLINE_COMMITS`(200) 를 넘으면 자리만 그리고 `?frag=band` 조각으로
  채운다. 시간 예산이 아니라 커밋 수로 가르는 까닭은 spec 12절(결정 1374.7)에 있다.

## `remotebranch.py`

`remotebranch.py` 는 ref 전체 목록·팀원 판정·목록 소속 대조·손맛 값의 자리다(이슈 #1374). 찾기 목록이나 팀원 판정,
괄호 든 이름의 허용을 고칠 때 읽는다.

- 목록은 `for-each-ref` 전체다. `codeview` 의 옛 목록은 `REV_RE` 에 안 맞는 이름을 빼서 괄호 든 원격이 찾기 칸에
  안 걸렸다. `REV_RE` 는 넓히지 않고, 괄호 든 이름은 `_LISTABLE_RE` 꼴이고 목록에 정확히 있을 때만 연다. 공백·`;`·
  `$`·한글이 든 이름은 목록에는 서지만 열면 404 다.
- 목록은 저장소 경로마다 30초 캐시다. 받기 뒤에는 `invalidate(path)` 를 불러야 새 원격이 바로 보인다.
- 팀원 판정은 작성자가 `user.name` 과 다르고, 같은 이름 로컬이 없고, trunk 이름(`TRUNKS`)이 아닌 원격이다.
  `user.name` 을 못 읽으면 팀원으로 단정하지 않고 모두 내 원격 쪽에 둔다.
- 손맛 값(spec 5.8)은 이 모듈 머리 상수 한 벌이다. JS 는 그 값을 `data-*` 로 받고 숫자를 따로 박지 않는다.
  `tests/test_remote_branch_view_contract.py` 가 spec 표와 대조한다.
- 이 모듈은 `codeview` 를 import 하지 않는다(`codeview` 가 이것을 import 한다).

## `fetchstate.py`

`fetchstate.py` 는 받기 번호·상태·결과다(이슈 #1374, C28). 받기 명령이나 받기 상태 줄, 결과 문장을 고칠 때 읽는다.

- 받기는 머지 큐와 같은 `git fetch -q origin` 이다. `--prune` 을 붙이지 않는다(결정 64). `merge_queue.push_pending` 의
  fetch 한 줄이 `fetchstate.fetch` 를 지나므로 `/merge` 화면 받기, push 단추, 열 때 받기, 「지금 받기」가 한 수열로
  센다.
- 기록은 메모리에만 있다. 콘솔이 다시 켜지면 번호가 0 부터라 옛 `fetched=` 결과 문장은 서지 않는다(결정 17).
- 화면 조각은 `SCREENS[<화면>] = fn(key, q)` 로 등록한다(`o`·`landing`·`changes`). 쪽은 `web/fetchpoll.js` 가
  `data-fetchpoll`·`data-since` 를 단 칸에서 받기 번호가 바뀐 뒤 조각을 갈아 끼우고 `wd:fetch-swapped` 를 쏜다.
  조각 없이 끝났거나 읽기를 그만둔 때까지 합쳐 「더 읽지 않는다」는 신호는 `wd:fetch-done` 이다(이슈 #2310).
- 화면을 그리는 GET 이 `kick(key)` 로 열 때 받기를 띄운다.
- 저장소 점검(`repos.check_now`, 이슈 #20028)은 `fetch(…, wait=초)` 로 부른다. 다른 받기가 쥔 잠금을 그만큼만 기다리고, 못 쥐면
  `TimeoutError` 다. 기다리는 사이 그 받기가 성공했으면 다시 받지 않는다.
- `miss(key)` 는 마지막 성공 뒤 첫 실패 시각과 그때 들고 있던 것을 받은 시각이다. 실패한 `git fetch` 는 `FETCH_HEAD` 를 비우고
  끝나므로 빈 `FETCH_HEAD` 의 수정 시각은 받은 시각으로 치지 않는다. 못 받은 뒤 콘솔 밖에서 받았으면(`FETCH_HEAD` 가 첫 실패보다
  새것이다) 못 받은 기록을 거기서 새로 센다.

## `codeseen.py`

`codeseen.py` 는 본 기록과 본 뒤 범위다(이슈 #1374, C40). 「봤다」의 뜻이나 범위 계산을 고칠 때 읽는다.

- 「봤다」는 원격 브랜치 변경 화면 GET 이 그린 끝 커밋 sha 하나다. 같은 sha 를 다시 그리면 줄이 늘지 않고, 브랜치마다
  `SEEN_HISTORY` 줄을 넘으면 같은 거래에서 오래된 줄을 지운다.
- 「되돌리기」는 그 줄을 지우고 보류(`code_seen_hold`)를 적는다. 보류가 있으면 끝이 움직일 때까지 어느 요청도 그
  끝을 적지 않고, 「지금 본 것으로 적기」가 보류를 푼다(결정 89).
- 범위(`resolve_range`)는 주소의 `from`·`to`·`mode` 가 먼저이고, 없으면 본 기록으로 정한다. 기준 자리는 늘
  `origin/<base>` 다. 나누기(`split`)는 강제로 바뀜·이 브랜치에만·develop 에서 온 것을 가르고 머지 커밋은 이 브랜치
  몫으로 세지 않는다.
- 셈(`Counts`)만 (저장소, 본 sha, 끝 sha) 키 캐시에 둔다(상한 `COUNTS_MAX`). /o·랜딩 GET 은 `COUNTS_BUDGET_SEC` 안에서
  센 것만 싣고 나머지는 「세는 중」으로 그려 `/code/seen-counts` 로 다시 묻는다.
- 저장소에는 아무것도 쓰지 않는다. 여기의 git 은 모두 읽기다.

## `remoteview.py`

`remoteview.py` 는 원격 보기 워크트리와 그 바꾸기 진행 작업이다(이슈 #1374, C25·C26·C27·C29). 원격 보기 자리,
바꾸기 흐름, 보관과 되살리기를 고칠 때 읽는다.

- 자리는 입력에서 짓지 않는다. 늘 `path_for(key)` = `<등록 경로>/.worktrees/remote-view-<키>` 이고, 슬러그
  `remote-view-<키>` 는 `/o/<슬러그>` 302 로 그대로 열린다.
- HEAD 는 detached 다. 로컬 브랜치와 `refs/stash` 를 만들지 않는다. 고친 파일을 보관하면
  `refs/watchdog/remote-view/<키>/keep/<n>` 에 커밋 하나를 잡는다(첫 부모가 보관 때 끝 커밋). ref 가 가리키므로 본체
  쪽 `git gc` 도 지우지 않는다.
- 모든 git 호출에 `-c core.hooksPath=/dev/null` 을 붙여 훅을 거치지 않는다(C27).
- 정리 도구는 원격 보기를 지우지 않는다. `worktree_archive.safe_to_remove` 가 맨 앞에서 사유를 돌려주고,
  `livediff.worktrees()` 는 원격 보기를 `/live` 목록에서 뺀다. EdgeSquare 의 `worktree-cleanup` 스킬 예외는 그
  저장소 쪽 커밋이다.
- 바꾸기는 POST → 303 → 진행 화면이다. 이미 있는 원격 보기를 바꾸는 모든 입구가 파일을 바꾸기 전에 확인을
  기다리고(`wait_confirm`), 고친 파일이 있으면 보관하지 않은 채로는 바꾸지 않는다. 진행 화면 GET 을 다시 읽어도
  작업이 생기지 않는다.
- 상태 파일은 `tracker.DB_PATH` 옆 `remote-view/<키>.json` 이다. 부를 때 계산하므로 사본 콘솔과 시험이 저절로
  떨어진다. 콘솔이 다시 켜지면 진행 중이던 작업은 `unknown` 이 된다.
- 진행·보관 화면의 꼴은 인라인 `_STYLE` 이다. 단추 폼은 `_form(…, ic="이름")` 으로 아이콘을 넘긴다. 다른 이름의
  인자로 넘기면 폰트 부분집합의 이름 수집(`icon_scan`)이 못 읽어 다음 재생성에서 그 아이콘이 빠진다.

## `gatelog.py`

`gatelog.py` 는 머지 게이트 로그를 보존한다. 뷰어는 `/merge/<id>/log` 다. 게이트 로그 보관을 고칠 때 읽는다.

- 게이트 stdout+stderr 를 `~/.watchdog/merge-gate/<req_id>.log` 에 판정과 무관하게 남긴다(타임아웃 부분 출력 포함).
  `gate_verdict` 는 바뀌지 않는다.
- 자리는 환경 `WATCHDOG_GATE_LOG_DIR` 이 앞선다. 콘솔이 짓기 프로세스를 띄울 때 자기 `gatelog.DIR` 을 이 환경으로
  넘긴다 — 사본 콘솔이 자리를 프로세스 안에서 바꿔도 미리 지은 본문이 같은 로그를 본다(이슈 #20120).
- 로그를 못 써도 판정을 바꾸지 않는다(False 만 돌려준다).
- 보관은 쓸 때 최신 500장이다(id 큰 순이지 mtime 순이 아니다). nightly 의 무기한 보관을 따르지 않은 이유는 머지 요청이
  ≈13.5건/일이기 때문이다.

## `gate_stages.py`·`merge_progress.py`

머지 진행 표시(이슈 #1328)의 자료 층이다. 화면 결정의 정본은 `specs/2026-10-27-merge-progress-mockups/decisions.md` 다.

- 워커(`merge_worker`)가 요청마다 네 시각을 `merge_progress` 에 적는다: 집은 때(`_process` 첫 걸음), 게이트 명령 예산 시작(`run_gate` 가 M 을 만든 뒤 — 20분 시한의 시작), 게이트 끝, 끝남(`_mark` 의
  merged·failed). 보류로 되돌아간 요청을 다시 집으면 행을 비우고 다시 적는다.
- 단계 사건(`merge_stage`)은 번호 단계 `준비` · <게이트 명령 단계> · `올리기` 와 같이 도는 레인이다. 이름이 키다(결정 6).
  `준비`·`올리기` 는 D1 시각으로, 가운데는 게이트 출력으로 가른다. 가르는 규칙(claude 레인 줄은 끝 표지, edge 는
  `> Task` 머리로 빌드·warInitBuild·test·jsTest)은 `gate_stages.py` 머리말이 정본이다.
- 로컬 게이트는 `_run_gate_cmd` 가 stdout·stderr 를 스레드 둘로 읽어 받는 대로 게이트 로그에 덧붙이고(`_GateLive`),
  0.5초마다 단계 사건을 적는다. 끝나면 `gatelog.write` 가 예전처럼 stdout+stderr 이음으로 덮고, 단계 위치는 그 최종
  파일로 다시 잰다. 그래서 도는 동안 받은 바이트 위치와 끝난 뒤 위치가 다를 수 있다 — 로그 보기는 끝으로 바뀌는 순간
  한 번 처음부터 다시 받는다(`merge_progress.gate_view` 의 `final`).
- 원격 게이트는 출력을 끝에 한꺼번에 받는다 — `gate_where='remote'` 로 적고, 끝난 뒤 위치·결과만 가른다(시각 없음).
- 워커는 게이트 자식에 `PYTHONUNBUFFERED=1` 을 준다 — 안 주면 claude-test 의 레인 줄이 끝에 한꺼번에 와 단계 시각이
  모두 게이트 끝이 된다.
- 평문 `/merge/<id>/log` 는 요청이 running 이면 응답에 `X-Gate-Running: 1` 을 단다. `bin/merge-status log` 는 그때
  「아직 도는 중 — 부분」을 오류 출력에 낸다.
- 「게이트 보통」은 저장소마다 읽을 때 센다(머지된 게이트만, 건너뜀·시한 초과·원격 실패 뒤 로컬 한 번은 빼고, 최근 20건의
  가운데 값, 5건 미만은 씨앗 값).

## `repos.py`

`repos.py` 는 저장소 등록부다. 머지 큐가 어느 저장소를 어떤 명령으로 다루는지, 발사가 어느 폴더에서 도는지를 등록 표에서 얻을 때 읽는다. 하위 설계 3(team-repos)의 3, 4, 7절을 옮겼다.

- 선언은 base 브랜치의 머지된 커밋본에서만 읽는다(`git show <origin/base 끝 sha>:<자리>`). 작업본과 세션 브랜치 파일은 읽지 않는다. 선언 속 명령은 무인으로 도는데, 머지 리뷰를 안 거친 글이 명령을 바꾸면 안 되기 때문이다.
- 선언이 깨지면 그 저장소를 막는다. 마지막 정상본으로 계속 돌지 않는다(결정 R6). 깨진 원문은 `executor_repo.manifest_text` 에 그대로 남고 사유는 `manifest_error` 에 남는다.
- 선택 절 `[sync]` 는 포크 저장소용이다(이슈 #2420). `cmd`(base 체크아웃에서 도는 명령), `ref`(따라 받는 원격 추적 이름, `upstream/develop` 꼴), `timeout`(초, 기본 300)을 받는다. 포크는 원 저장소의 `.watchdog/repo.toml` 을 물려받으므로 그 파일을 고치지 않고 다른 자리에 선언을 두고 `repo add --manifest-path` 로 가리킨다. 물려받은 선언으로 등록하면 원 저장소의 push 배치와 잡에 섞인다. 이슈 커밋 목록(`commits.discover`)은 `[sync]` 저장소를 나중에 훑어 같은 커밋을 원 저장소 한 줄로 접는다.
- 선택 절 `[merge]` 의 `hold_paths` 는 그 경로를 바꾸는 브랜치를 머지하지 않고 보류하게 한다(이슈 #20114). git glob 목록이고 `**` 가 폴더 여러 층이다(`["projects/**/*.jsonl"]`). 추적하지 않는 산 파일이 메인 체크아웃에 사는 저장소가 쓴다. 동작은 `merge_worker.py` 절의 `precheck` 에 있다.
- 해제는 `enabled = 0` 이다. 행을 지우지 않는다. 머지 기록과 이슈 로그가 키를 가리킨다.
- 머신마다 다른 값만 덮는다. 개인 모드의 덮기 자리는 site.toml `[repos.<키>]` 이고 `gate.remote` 의 `config`, `off`, `sem` 셋만 받는다. 선언 속 명령은 덮지 못한다.
- 머지 저장소 행은 등록 행에서만 온다. 등록이 0 이면 행도 0 이고, 머지 요청(`merge_repo` 가 None)과 세션 발사(`NoLaunchRepo`)가 둘 다 등록을 안내하며 거절한다. 행을 내던 플러그인 `merge_repos.py` 는 P2(이슈 #1155)가 퇴역시켰다.
- 선언 `[[jobs]].when` 의 요일·시각이 꼴 밖이면 그 작업만 빠지지 않고 선언 오류로 저장소를 막는다(R6). 요일 꼴은 `repo_jobs.parse_dow` 가, 시각 꼴은 `repo_jobs.AT_RE` 가 정한다.
- `manifest(conn, key)` 는 저장된 선언 사본을 지금 규칙으로 다시 검증한 사전이다. 탐침하지 않는다. 부르는 쪽이 먼저 `probe` 하거나 `config.merge_repo(key, fresh=True)` 를 지난다. 꺼짐·경로 없음·선언 오류면 None 이고, 저장소 작업은 이 None 을 보고 그 저장소 행을 쏘지 않는다.
- 이슈가 속한 저장소는 `repo_key_for` 하나가 고른다. 순서는 이슈에 연결된 프로젝트를 연결 순서로 읽어 `default_repo` 가 빈 값이 아닌 첫 것, 화면 보내기로 온 관제소 요청(출처와 프로젝트 `tracker.SCREEN_SEND_PROJECT` 가 다 맞는 이슈)이면 관제소가 든 저장소 `config.SELF_REPO[0]`(이슈 #20110, 빈 값이면 건너뛴다), site `merge.default_repo`, `config.MERGE_REPO_DEFAULT` 다. 발사 자리(`launch_cwd`)와 `wait:push` 를 깨울 push(`batch.resume_on_push`)가 같이 쓴다. 둘이 갈리면 세션은 A 저장소에서 뜨는데 A 의 push 로는 안 깬다.
- `launch_cwd` 에는 폴백 자리가 없다(이슈 #1155). 키가 등록돼 있고 켜져 있고 이 실행기에 경로가 묶여 있어야 하고, 실행기가 `local` 이면 묶인 경로가 지금 있는 디렉터리이고 Claude 의 폴더 신뢰(`trusted`)가 있어야 한다(저장소 하나를 재는 몸통은 `launch_path`). 아니면 `NoLaunchRepo` 로 거절한다. 없는 자리에서 띄우면 세션이 홈으로 떨어지거나 신뢰 프롬프트에 선다.
- `trusted` 는 DB 를 열지 않는다. DB 없이 도는 `bin/repo bind` 와 `bin/install` 도 부른다.
- 사외 길로 온 `add`·`bind`·`enable` 은 `handle_api` 가 연결을 열기 전에 403 으로 막는다(`outside_refusal`, 이슈 #20028 결정 48). 헤더 토큰은 사외에서도 API 에 닿으므로 화면 길만 막으면 우회로가 남는다. 사람 없이 도는 일을 줄이는 `disable` 은 된다.
- 이 파일에는 저장소 키 리터럴과 개인 경로를 적지 않는다(`tests/test_layer_boundary.py::test_new_core_has_no_repo_literal`).

## `repo_add.py`

`repo_add.py` 는 저장소를 화면에서 더하고, 폴더를 묶고, 다시 켜고, 끄는 일의 서버 몫이다(이슈 #20028 판 3). 더할 수 없다는 글이 왜 나오는지, 확인한 것과 다른 명령이 돌 수 있는지 따질 때 읽는다. 결정 번호는 `specs/2026-12-07-repos-screen-mockups/decisions.md` 다.

- 무인 실행이 시작되는 순간은 폴더 신뢰가 아니라 등록하고 묶고 켜는 순간이다. 그래서 세 동작은 `preview` 와 `commit` 두 걸음이고, 둘을 잇는 것이 `seal` 이다. 폴더의 실제 경로, GitHub 주소, 기본 브랜치, 선언 원문을 이은 sha256 이다. `commit` 은 폼의 주소나 브랜치를 받지 않고 로컬 `origin/<브랜치>` 에서 다시 읽어 댄다. 다르면 아무것도 쓰지 않고 409 와 새로 읽은 미리 보기를 준다. 커밋 sha 를 대지 않는 까닭은 바쁜 저장소에서 선언이 그대로인데도 막히기 때문이다(결정 53).
- 확인 화면의 판정을 따로 짓지 않는다. 더하기·묶기·켜기를 마친 모습의 등록 짝을 `repo_state.collect(pairs=…)` 에 넣고 `judge` 를 부른다. 배치 행이 아직 없는 선언 작업은 이때만 「꺼진 채 생긴다」고 나온다(결정 17). 끄기의 「배치 push 는 그대로 도나」도 끈 모습을 같은 판정에 물은 답이다.
- 원격에는 `preview` 만 간다(20초 상한, 결정 52). `find`·`look` 은 받아 둔 것으로 말하고 `commit` 은 본 것만 쓴다. 아직 키가 없는 폴더의 받기 기록(`fetchstate`)은 폴더의 실제 경로를 이름으로 쓴다.
- 쓰기는 `BEGIN IMMEDIATE` 하나다. 같은 키, 같은 폴더, 같은 GitHub, 그새 바뀐 등록 행을 그 안에서 다시 보고 `repos.add`·`bind`·`store_probe`·`set_enabled` 를 `commit=False` 로 부른다. 적는 선언은 해시를 낸 그 글이다. `config.repos_reload()` 는 커밋한 뒤에만 부른다.
- 찾는 자리는 묶인 폴더들의 부모 바로 아래 한 단이고 홈 안의 것만이다(결정 49). 홈은 부모에서 빠진다.
- 화면은 선언 자리를 기본값(`.watchdog/repo.toml`)으로만 더한다. 다른 자리의 선언을 쓰는 포크는 지금처럼 `repo add --manifest-path` 로 등록한다. 그렇게 등록된 저장소를 묶고 켜는 것은 화면에서도 그 자리를 읽는다.

찾기와 쓰기는 부분 복제(`--filter=blob:none`) 폴더에서도 원격에 안 간다. git 은 없는 객체를 몰래 받아 오고 그때 그 폴더 `.git/config` 의 ssh 명령이 돌므로 `GIT_NO_LAZY_FETCH=1` 로 막는다. 선언의 내용이 아직 없으면 찾기는 고를 수 있다고만 하고, 읽는 것은 원격에 가도 되는 `preview` 다.

## `work.py`

`work.py` 는 일 표(`work`)와 내장 실행기다. 세션 발사, 재개, 멈춤, 대화, 우편이 지나는 길을 고칠 때 읽는다. 콘솔과 실행기가 한 프로세스라서 일을 HTTP 로 주고받지 않고, `run` 이 처리기를 직접 부르면서 그 과정을 표에 적는다.

- 기록 실패는 일을 막지 않는다. 장부 한 줄 때문에 세션 발사가 서면 안 된다. 쓰기 락이 걸려 한 번 실패하면 그 호출에서는 더 기록하지 않는다.
- 일 종류는 닫힌 목록(`KINDS`)이다. 목록 밖이나 처리기가 없는 종류는 `refused` 다.
- 일은 한 번 임대되면 다시 보내지 않는다(at-most-once). 결과를 알 수 없는 일은 `uncertain` 으로 두고, 이 상태의 payload 는 `prune` 이 비우지 않는다.
- 기계 자리표시 `{wd_bin}`, `{wd_dir}`, `{wd_ctx}` 는 콘솔이 남겨 두고 실행기가 실행 직전에 채운다. 채운 뒤 `{wd_` 로 시작하는 홑중괄호가 남으면 그 일은 `refused` 다. 사람이 쓴 글 속의 같은 모양은 `protect` 로 겹중괄호에 감싸 채우지 않는다.
- `tracker` 는 지연 import 다. 실행 코어(`dispatch`)가 DB 없이 import 되는 성질을 지킨다.
- started 임대는 종류마다 다르다(`run(..., lease_sec=)`, 없으면 `LEASE_SEC`). `merge_local` 은 게이트 기한 + 10분(1800초), 저장소 `command` 는 작업 제한 시간 + 120초다(이슈 #1155). 임대가 지난 열린(`leased`·`started`) 일은 `expire` 가 `uncertain` 으로 내린다.
- 그 종류의 락을 쥔 자리는 임대와 무관하게 `orphan` 으로 열린 일을 `uncertain` 으로 내린다. 개인 모드의 머지 워커가 flock 을 잡았다면 `started` 인 `merge_local` 은 죽은 워커의 것이기 때문이다. 임대 만료보다 빠르고 확실한 증거다.
- `uncertain` 은 `settle` 로만 푼다(`done`·`failed`·`cancelled`). 조건부 UPDATE 라 두 번 풀려도 뒤엣것이 앞엣것을 덮지 않는다. 결과 JSON 의 `settled` 가 잰 것(`measured`·`row-final`)인지 사람이 푼 것(`human`)인지를 남긴다.
- 처리기는 `current_id()` 로 지금 도는 자기 일 번호를 안다(contextvar). 머지 처리기가 요청 행에 `work_id` 를 적는 자리다.

## `repo_jobs.py`

`repo_jobs.py` 는 저장소 선언(`.watchdog/repo.toml`)의 유지관리 작업 셋을 풀고, 그중 `action = "command"` 작업을 `work` 의 `command` 일로 돈다. 선언 작업이 왜 안 돌았는지, 선언 명령이 어디서 어떤 환경으로 도는지 따질 때 읽는다. 하위 설계 3 의 8절과 하위 설계 2 의 3.1 을 옮겼다(팀 콘솔 P2, 이슈 #1155).

- 셋은 `[[jobs]]`(주기, 트리거 `schedule`), `[[on.merge]]`(머지 뒤, `merge`), `[[on.push]]`(push 뒤, `push`)다. `tasks_of` 가 이 순서로 `Task` 목록을 주고, `find` 가 트리거와 키로 하나를 찾는다. 작업 키는 절 사이에서도 하나다(선언 검증).
- 무엇을 돌릴지는 선언이 든다. `command` 일의 페이로드는 저장소 키·작업 키·트리거뿐이고, 처리기가 실행 직전에 탐침한 `origin/<base>` 커밋본 선언(`repos.manifest`)에서 작업을 다시 찾는다. 머지 리뷰를 안 거친 글이 명령이 되는 길을 열지 않으려는 것이다.
- 저장소를 쓸 수 없거나, 선언에 없거나, `command` 가 아닌 작업이면 `work.Refused` 다. 명령은 저장소 경로에서 돌고 종료 0 이 성공이다. 제한 시간(선언 `timeout`, 없으면 `DEFAULT_TIMEOUT` 600초)을 넘기면 `failed` 이고, 결과에는 출력 꼬리 600자를 남긴다. 환경에서 `WATCHDOG_TOKEN` 을 뺀다. 선언 명령이 콘솔 동작 토큰을 쥘 까닭이 없다.
- 요일은 배치 스케줄 꼴로 바꾼다(`parse_dow`). `*`·`daily`·`weekday`·`weekend` 와, `mon`…`sun` 의 목록(`,`)과 구간(`-`)을 받는다. 거꾸로 된 구간과 꼴 밖은 `ValueError` 이고 `repos.validate_manifest` 가 그것을 선언 오류로 받는다.
- `plugin` 동작의 `run` 은 `<플러그인>.<잡 키>` 이고 `plugin_ref` 가 둘로 가른다. 실제 발사는 `batch.py` 가 그 플러그인이 등록한 카탈로그 항목으로 한다. `on.push` 의 `after` 는 선언에 적혔을 때만 값이 있고, 없으면 `plugin` 동작은 카탈로그 항목의 `after` 를 쓴다. `on.merge` 의 `detach`(참·거짓, 이슈 #2380)는 그 작업을 머지 줄 락 밖 분리 실행으로 돌린다 — `command` 에만, `lock = true` 없이 쓰고 다른 절에 적으면 선언 오류다(`Task.detach`, 빠지면 거짓).
- 이 파일은 배치 표 이름을 쓰지 않는다(`tests/test_batch_eff_net.py::test_only_batch_and_tracker_know_the_tables`). 행 만들기·스케줄·발사·이력은 `batch.py` 가 한다. 저장소 키 리터럴과 개인 경로도 없다(`tests/test_layer_boundary.py::test_new_core_has_no_repo_literal`).
- `command` 처리기는 import 때 `work.register` 로 걸린다. `repos` 가 이 모듈을 실으므로 등록부를 실은 프로세스면 처리기가 있다.

## `auth.py`·`people.py`

콘솔 요청의 「누구」와 쓰기 토큰 검사, 사람 행을 고치거나 `tests/test_auth_nets.py` 의 그물에 걸릴 때 읽는다. 팀 모드(로그인, 권한 표 `PERMS`, 실행기 토큰, 사람별 설정)는 이슈 #2294 에서 걷었고, 포털 로그인은 서버 모듈 `server/webauth.py` 가 맡는다([`deploy.md`](deploy.md) 「서버 모듈」).

- 주체는 늘 개인 사람(관리자)이다. 쓰기는 공유 토큰(`~/.watchdog/token`)과 `auth.header_ok`·`form_ok` 가 막는다. 콘솔의 응답은 라우트 골든(`tests/fixtures/route_golden.json`)과 발사문 골든이 지킨다.
- 출처 주소(`client_address`, `X-Forwarded-For`)로는 권한을 주지 않는다.
- 로그인할 수 있는 마지막 관리자는 내리거나 끌 수 없다(`people.LastAdminError`). 「로그인할 수 있다」는 켜졌고, GitHub 아이디가 있고, `kind = 'person'` 인 관리자다. 서버의 `server/people_srv.py` 도 같은 검사(`guard_last_admin`·`put_role`)를 제 `tx()` 안에서 부르고, 관리자가 없는 동안은 「마지막 켜진 사람」을 지킨다(이슈 #20049).
- 경로 접두는 `ui.url`·`ui.base`·`ui.addr` 와 스크립트의 `WD_BASE` 를 거친다. `Location` 은 `console.Handler.send_header` 한 자리가 접두를 붙이므로 핸들러는 접두 없는 앱 경로를 넘긴다. 모듈 수준 상수에 주소를 굳히면 접두가 import 때 박히므로 함수로 둔다(`tests/test_base_path.py` 의 그물). 쪽 안에 인라인으로 싣는 스크립트(`ui.SESSIONS_JS`·`FLOW_JS`·`SESSIONCHAT_JS`·`ANNOT_JS`·`TRAY_JS`, `plan._JS` 등)는 `ui.BasedJS` 다 — 문자열 값은 접두 없는 원문이고, f-string 으로 끼울 때 접두가 비지 않았으면 표(`_WEB_BASE_EDITS`·`BasedJS` 둘째 인자)의 조각이 접두 JSON 리터럴을 품은 글로 바뀐다(R28). 외부 자산(`/assets/…`)으로 나가는 `web/*.js` 는 `window.WD_BASE` 를 읽는다. 인라인 자리에서 `+`·`%` 로 이어 붙이면 원문으로 돌아가니 f-string 으로만 끼운다.
- 경계 그물은 `tests/test_auth_nets.py` 다. 출처 주소를 읽는 자리, 역할 문자열 비교가 `people.py` 안에만 있는지, `people.py`·`auth.py` 에 저장소 키와 개인 경로, 이름이 없는지를 재고, 각 그물은 고장을 일부러 심은 합성 소스로 잡히는지도 같이 잰다.

## `plugins/edgesquare/dbconn.py`

`dbconn.py` 는 DB 연결 좌표를 발견하는 모듈이다. 이 절부터 `bin/db`·`bin/db-deps` 절까지가 DB 조회 기능의 구현 노하우다.
화면 쪽 이야기는 `docs/console-screens.md` 의 `/db` 절에 있다.

owner 필터가 fail-closed 다. registry 는 머신 간 공유돼 남의 슬롯도 보이므로, 슬롯 `owner` 가 이 머신(`ESQ_SELF_HOST`)과
안 맞으면 통째로 뺀다. 2026-09-06 실측에서 로컬 DB 7벌이 정확히 owner=esq-tower 슬롯과 일치했다.

이 모듈은 `dbq.py`, `db_page.py` 와 함께 `plugins/edgesquare/` 에 평면으로 놓인다. 배포는 최상위 `*.py` 와 `plugins/` 를
옮긴다(플러그인의 `tests/` 와 `__pycache__` 는 싣지 않는다). 그래서 플러그인 모듈은 `plugins/<이름>/` 바로 아래에 두고 그보다
깊은 디렉터리에 숨기지 않는다.

## `plugins/edgesquare/dbq.py`

`dbq.py` 는 질의를 실행하는 모듈이다. 고치기 전에 아래 세 함정을 본다.

- `pymysql` 을 모듈 최상단에서 import 하지 마라. 배포 사본은 systemd `Restart=always` 상주라, 최상단 import 실패는 `/db`
  화면 하나가 아니라 콘솔 전체를 재시작 루프에 빠뜨린다. 그래서 `_pymysql()` 로 지연 import 한다(`codeview` pygments 와
  같은 관용구).
- `client_flag` 에 `MULTI_STATEMENTS` 를 켜지 마라. 정본은 서버가 세션 단위로 강제하는 READ ONLY 하나뿐이고, 다중문이 그걸
  우회하는 유일한 길이다. `gate()` 는 그 정본을 지키는 겹이 아니라 오타 방지막(사람이 읽는 한국어 에러)일 뿐이다.
- `_connect` 는 접속 인자를 dict 로 조립해 `**` 로 넘긴다. 이 조립을 키워드 인자로 되돌리지 마라. [`secret-scrub`](../secret-scrub/CLAUDE.md)
  pre-commit 훅이 `password=<값>` 처럼 이름=값이 붙은 키워드 인자 형태를 CLI 비밀번호로 보고 커밋본에서만 값을 지운다.
  작업트리는 멀쩡해 테스트는 초록인데 커밋된 코드만 깨진다(2026-09-06 실측).

## `plugins/edgesquare/jdbcq.py`·`plugins/edgesquare/jdbc/DbQuery.java`

`jdbcq.py` 와 `DbQuery.java` 는 팀 서버 DB 질의기다(이슈 #552). 질의기의 요청, 응답 형식이나 터널을 고칠 때 읽는다. 화면
쪽 이야기는 `docs/console-screens.md` 의 `/db` 절 「팀 서버 DB」 에 있다.

### 요청이나 응답 형식을 바꾸는 절차

질의기 판은 `jdbcq.TOOL_VERSION` 과 `DbQuery.VERSION` 두 곳에 있다.

1. 두 값을 함께 올린다. 한쪽만 올리면 화면이 재설치 안내만 띄운다.
2. `bin/db-deps --jdbc` 를 다시 돌린다. 손으로 검증하는 동안에는 `WATCHDOG_JDBC_DIR` 로 임시 디렉터리를 가리킨다(아래
   `bin/db`·`bin/db-deps` 절).

적용 확인: `plugins/edgesquare/tests/test_jdbc_tool.py` 가 두 값을 대조하므로 초록이어야 한다. `bin/db-deps --jdbc` 는
컴파일한 질의기의 판이 `jdbcq.TOOL_VERSION` 과 같을 때만 판 도장을 찍고 마지막 줄에 「질의기 판 N」을 찍는다. `/db` 화면의 팀
서버 질의가 재설치 안내 없이 결과를 내면 끝이다.

되돌리기: 두 값을 함께 이전 값으로 돌리고 `bin/db-deps --jdbc` 를 다시 돌린다.

### 고정된 판단

- 비밀번호는 stdin 의 base64 줄로만 가고 argv 에는 두지 않는다. argv 는 `ps` 에 보인다.
- SSH 터널은 `tunnel()` 컨텍스트 매니저 안에서만 띄운다. 그 밖에서 ssh 를 띄우면 콘솔이 모르는 프로세스가 남는다.
- 터널 준비 판정을 포트 접속으로 바꾸지 않는다. 접속이 터널을 타고 DB 에 닿아 서버 로그에 끊긴 접속이 남기 때문에,
  `/proc/net/tcp` 의 LISTEN 행을 본다.
- 클래스패스에 jar 를 다 싣지 않는다. 실측에서 나온 판단이다(한 건에 100~250ms 차이).
- Java 소스는 배포 glob 에 실리지 않아도 된다. 콘솔은 `WATCHDOG_JDBC_DIR/classes` 의 컴파일본을 돌린다.

## `plugins/edgesquare/db_page.py`

`db_page.py` 는 DB 조회 화면 `/db` 의 검증과 렌더를 맡는다. 응답 형태를 고칠 때 읽는다.

`POST /db/q` 는 302 를 내지 않는다. 관제소의 다른 POST 는 상태를 바꾸고 화면으로 되돌아가는 게 계약이라 302 를 쓴다.
질의는 DB 상태를 바꾸지 않고(읽기 전용) 결과 자체가 응답이다. 302 로 맞추면 그 결과를 실을 곳이 없어 사라진다.
`format=json` 이 화면과 같은 라우트에 붙는 이유와 탭 2개는 `docs/console-screens.md` `/db` 절에 있다.

## `bin/db`·`bin/db-deps`

`bin/db` 는 DB 조회를 셸에서 하는 CLI 이고, `bin/db-deps` 는 서버 쪽 드라이버 설치기다. 두 CLI 의 자리는
`plugins/edgesquare/bin/` 이다(판 D, 이슈 #998, 결정 947.7). 관제소 최상위 `bin/` 에는 핵심 CLI 만 남는다. 이 절의
`bin/db` 는 플러그인 안 자리를 줄여 적은 이름이다.

### `bin/db` 가 콘솔을 HTTP 로 치는 이유

`bin/db` 는 `dbq`, `dbconn` 을 import 하지 않는다. 콘솔을 HTTP 로 쳐(`GET /db`, `POST /db/q`, `format=json`) 화면과 같은
코드를 지나게 한다. 직접 import 하면 빠르지만 두 경로가 갈리고, 갈리면 화면에서 되는 게 CLI 에서 안 되는 날이 온다. 그래서
표 폭 계산(동아시아 너비)도 값 자르기도 여기서 따로 짠다. `CELL_MAX` 는 `dbq.CELL_MAX` 와 값만 맞춘 상수다. 네 동사(`conns`,
`tables`, `cols`, `q`) 상세는 `docs/console-screens.md` 「`bin/db`」절에 있다.

### `bin/db-deps` 를 세션이 돌리지 않는 이유

`bin/db-deps` 는 이 CLI 가 아니라 서버(`dbq.py`)가 쓰는 pymysql 설치기다. `~/.watchdog/pylibs/` 에 순수 파이썬 wheel 을
받아 SHA-256 을 대조하고 푼다. `pip` 없는 머신 전용이다.

> **주의**
> 세션이 실 설치 자리에 대고 직접 돌리지 않는다. 실 설치를 덮어쓰면 나머지 태스크가 멈춘다. 손으로 검증할 땐
> `WATCHDOG_PYLIBS_DIR` 로 임시 디렉토리를 가리켜야 한다.

`bin/db-deps --jdbc` 는 팀 서버용 JDBC 질의기 설치기다(이슈 #552). jar 5종의 sha256 을 대조해 `WATCHDOG_JDBC_DIR/lib` 에
두고, 질의기를 컴파일해 판 도장을 찍는다. 이것도 손으로 검증할 때는 `WATCHDOG_JDBC_DIR` 로 임시 디렉터리를 가리킨다.

## `claude_run.py`

`claude_run.py` 는 세션 발사, 조회, 종료 명령을 만들고 그 출력을 파싱하는 모듈이다. 세션이 '끝났다'를 어떤 글자로 판정하는지 찾을 때 이 절을 읽는다.

### 세션 상태 어휘의 정본

2026-08-14 에 세션 실행 방식을 tmux 에서 `claude --bg` 로 바꿨다(이슈 #25). 그 뒤로 이 모듈이 아래 셋의 정본(SOT)이다.

- 세션 상태 어휘: `BG_KIND`, `DONE_STATE`
- 정리 판정: `finished`
- tmux 창구 파싱: `parse_tmux_ls`, `attached_ids`

issues, console, batch 가 같은 글자를 봐야 '끝났다'의 판정이 갈리지 않는다. console 은 이 값을 재수출해서 쓴다. `attached_ids` 는 `cc-<id8>` tmux 이름에서 '사람이 붙어 있다'를 읽는 유일한 자리다.

## `dispatch.py`

`dispatch.py` 는 발사, 조회, 정지를 한데 모은 공유 실행 코어다. tmux 조회 함수가 왜 console 이 아니라 여기 있는지 궁금할 때 읽는다.

tmux 조회가 여기 사는 이유는 import 순환이다. 자동 정리(`batch.sweep_finished`)가 같은 입력을 쓰는데, console 은 이미 batch 를 import 한다. batch 가 console 을 부르면 반대 방향 import 가 생겨 순환이 된다. 그래서 `console.list_sessions` 는 이 모듈에 위임한다.

## 사슬 상태(`chain_state.py`·`chain_cli.py`·`chain_words.py`)

이슈 #1947 에서 들였다. 「이 열린 이슈를 지금 누가 이어 가나, 아무도 안 잇는다면 사람이 무엇을 해야 하나」를 한 곳에서 답한다. 설계는 `specs/2026-11-19-chain-state-design.md` 다.

판정의 정본은 `chain_state.kind_of` 하나다. 차례별·상태별 보기, 지금 화면, 이슈 상세 머리 줄과 계보 카드, 세션 목록, `watchdog chain`, 서버 API(`GET /api/issues/<N>/chain`, `GET /api/chains`), 아침 점검 항목 l 이 모두 이 함수의 답을 그대로 쓴다. 한 이슈를 두고 화면과 CLI 와 알림이 서로 다른 말을 하면 실패로 본다. 화면 낱말도 `kind_of` 가 이슈마다 낸다(`word`·`short`, 목록 한 줄은 `row_text`). 끊김 조건 B1·B2·B3·B4 는 `broken_reason` 에 모여 있지만 바깥에서는 `broken_reason` 을 직접 부르지 않고 `kind_of` 의 `broken` 칸만 읽는다. `kind_of` 가 분기 순서를 지키기 때문이다.

분기 순서는 위에서부터 먼저 맞는 줄이 이긴다. 답 안 한 결정, 산 세션, 열린 머지 요청, 열린 선행, 보관, 사람 보류, 발사 실패 뒤 재발사 없음(B1), `hold:no-launch` 태그, 기다림 태그(`wait:merge`·`wait:push`·`wait:slot` 셋뿐이고 `wait:decision` 은 치지 않는다 — 화면 말은 「예약 · #N 머지되면」이고, 기다리던 머지나 자리가 더는 안 오면 끊김 B4 이고, 그때 날짜 예약이 있으면 끊김이 아니라 날짜 예약이다. 담당이 빈 팀 이슈는 기다리던 것이 와도 어느 PC 도 깨우지 않으므로 까닭이 「담당이 비어 자동으로 안 뜬다」다(이슈 #20113) — 사건이 끝났으면 B4, 아직 올 수 있거나 선행이 열려 있으면 예약·선행 기다림인 채 그 까닭을 단다. 앞날 예약이 함께 있으면 자기 머지 대기만 이 줄이고 나머지는 날짜 예약이다 — 자동 발사 문이 그날까지 막는다), 지난 예약, 예약, 닫을 차례(장부의 판이 다 끝남), 머지 착지 뒤 열린 채(B2)나 회차가 작업 중에 사라짐(B3), 나머지는 `idle` 이다. `idle` 의 낱말은 회차가 돌았으면 「띄울 차례 · N회차 끝남」(`round_end`, 결정 20018.5), 안 돌았거나 세션을 못 읽었으면 「대기」다. `hold:no-launch` 의 까닭은 「띄울 때까지 안 뜬다」뿐이다. 넘긴 세션, 발사 실패, 예약 취소가 같은 표식을 달고, 누가 달았는지는 이슈 상세의 진단만 로그를 읽어 가른다(`diagnose.mark_by`). 예약은 `reserve.py` 가 계산한다(「예약」 절). 함정은 B1 이 태그보다 앞이라는 점이다. 발사가 실패해도 재개 길은 `wait:*` 태그를 지우지 않으므로, 태그를 먼저 보면 실패한 대기가 「기다림」으로 숨는다. 반대로 B2 는 태그 뒤라서 `wait:push` 가 붙은 이슈는 끊김이 아니라 기다림이다. 보관 중인 이슈는 `archived` 로 서고 끊김 흔적만 `miss` 로 따라온다.

세션 레지스트리를 못 읽으면 거짓 경보를 내지 않는다. `live_ids` 가 None 을 돌려주고, 그때 도는 중·끊김·지난 예약·닫을 차례는 판정하지 않으며 뜻풀이 끝에 「세션 확인 불가」를 붙인다. 아침 점검 l 은 이 경우 항목 전체를 건너뛰고 사유 한 줄만 올린다(a 와 같은 꼴).

git 은 한 번도 돌리지 않는다. 인계 파일(`HANDOFF.md`) 탐색은 등록된 저장소의 워크트리 자리를 파일 glob 으로만 훑는다. 브랜치를 묻는 `links.branch_of_issue` 는 git 을 돌리고 머지 뒤엔 이미 지워진 워크트리를 가리키므로 쓰지 않는다.

`chain_state` 는 `issues`·`batch`·`flow` 를 모듈 머리에서 싣지 않는다. `now_model.next_pans` 는 `build` 안에서만 늦게 싣는다. 이 모듈이 `pan_check` 의 상수(`LAUNCH_MISS_HEADS`·`CHAIN_BACKSTOP`)를 머리에서 싣기 때문에, 반대로 `pan_check` 는 `chain_state` 를 `candidates` 안에서만 싣는다. `import pan_check` 만 해서는 `chain_state` 가 올라오지 않아야 하고(`tests/test_pan_check.py`), 머리에서 서로 싣게 되면 순환 import 로 기동이 깨진다.

`chain_cli` 는 `chain_state` 를 싣지 않고 공용 낱말만 `chain_words` 에서 가져간다. `bin/chain` 은 서버 JSON 을 글로 바꿀 뿐인데
낱말 몇 개 때문에 판정 쪽(tracker·sessguard·pan_check …)을 통째로 싣느라 기동이 무거웠다(#1955). 그물은
`tests/test_pan_check.py` 의 새 해석기 import 시험이다.

판정이 화면·CLI·아침 점검 사이에서 어긋나지 않게 하는 자리가 셋 더 있다(#1955). 계보 카드의 행은 `chain_state.members` 로
고른다 — `build` 의 구성원과 같은 함수라 조각 아래 형제 사슬에서도 카드와 CLI 가 같은 행을 낸다(조각 상세만 조각부터 건다).
「같은 초 세션도 뒤」는 `pan_check.session_after` 하나가 정하고 B1·B2 와 아침 점검 d·h 가 함께 쓴다. B1 의 실패 말은 맨
「실패」가 아니라 쓰는 쪽이 발사를 못 했을 때 남기는 말뿐이다(`B1_FAIL_WORDS`) — `[머지 수리 보류]` 줄의 제목
「머지 실패(…)」나 「정지 예약 실패」가 거짓 끊김을 냈다. 쓰는 쪽 글자가 바뀌면 `tests/test_chain_state.py` 가 짚는다.

## 예약(`reserve.py`·`resvact.py`)

이슈 #20018 에서 들였다. 날짜 예약은 저장하는 상태가 아니라 계산하는 사실이다. 열림과 진행이 같은 답을 내고, 닫힌 이슈와 사람이 세운 보류는 예약이 아니다.

날짜가 적히는 자리는 둘이고 화면은 둘을 같은 말로 부른다. 둘 다 있으면 장부가 이긴다.

| | 판 장부 | 이슈 행(장부 없는 예약) |
|---|---|---|
| 언제 | 그 판 하나를 기다림으로 두면 예약이 될 때(`reserve.target_pan`) | 장부가 없거나 할 판이 여럿일 때. 개인 이슈만 |
| 무엇 | 그 판의 상태 줄 `기다림 <날짜> — <조건>` | `resv_at`·`resv_cond`·`resv_woke`(깨웠는데 안 뜬 까닭) |
| 그 전에 뜨면 | 남아서 그날 또 뜬다. 조건을 재고 날짜를 바꾸는 것은 뜬 세션이다 | 쓴 것으로 끝난다(`issues._mark_doing` 이 비운다) |
| 닫으면 | 장부는 그대로다 | 비운다. 몇 달 뒤 다시 연 이슈가 옛 날짜로 뜨지 않게. 병합으로 닫힌 원본은 롤백이 되살린다 |

칸 셋은 `tracker.resv_set`·`resv_clear`·`resv_woke` 로 쓰고 이슈 편집으로는 못 고친다. 장부가 예약이 되거나 마지막 판이 끝나면 `pan_ledger` 가 칸을 비운다(`apply` 와 착지의 `mark_landed`).

상태 낱말만 보이는 자리는 `reserve.state_word` 를 쓴다. 칸을 골라 읽는 질의는 `state`·`body`·`resv_at` 을 다 골라야 한다. 하나라도 빠지면 오류 없이 「진행」이라고 한다. 그물은 `tests/test_reserve_readers.py` 다.

걸 때(`resvact._write`)는 그날의 발사를 막을 것을 함께 뗀다. `hold:no-launch`, 「등록만」 표식, 더는 안 올 사건의 대기 꼬리표다. 사건 `resv_on` 은 같은 날짜로 다시 걸어도 남긴다. 발사 실패 뒤에 잡은 예약이라는 것을 화면이 이것으로 안다(`reserve.made_after`).

취소할 때는 `hold:no-launch` 를 먼저 달고 예약을 걷는다. 거꾸로 하면 그 사이에 승인 대기열이 이슈를 집는다. 장부 예약을 취소해도 칸까지 비운다. 장부만 걷으면 가려져 있던 날짜가 되살아난다.

깨우는 것은 매일 08:00 의 배치 「판 깨우기」(`batch.wake_waiting_pans`) 하나다. 장부 이슈를 다 본 뒤 이슈 행의 예약을 본다. 할 판이 섞인 장부 위에 안 쓴 예약이 있으면 기다림 판은 그 예약이 끝날 때까지 안 깨운다(`reserve.row_leads`).

| 결과 | 장부 없는 예약은 |
|---|---|
| 떴다, 산 세션에 글로 전했다 | 비운다 |
| 발사 문에 막혔다(보관, 열린 결정, 미완 선행), 세션을 확인하지 못했다, 예외가 났다 | 그대로 두어 다음 08:00 이 다시 본다 |
| 프리플라이트에 막혔다, 회차가 너무 많다 | `resv_woke` 에 까닭을 적고 되풀이하지 않는다. 지난 예약으로 서서 사람이 띄운다 |
| 사람이 보류했다 | 안 깨운다. 보류를 풀면 되살아난다 |

장부 예약도 언제 다시 보는지는 같다. 깨운 사실은 칸이 아니라 이슈 로그 `[판 깨움] 판 k 날짜` 가 안다.

## `tracker.py`

`tracker.py` 는 개인 이슈 저장소(SQLite)다. 이슈 계보, 세션 이벤트, 발사 원장, owner 축의 저장 계약을 확인할 때 이 절을 읽는다.

### 이슈 계보

계보(이슈 #30)는 `issue.parent_id` 사슬이다. 사슬의 시작점은 따로 저장하지 않고 사슬을 걸어 올라가 계산한다. root_id 를 이중으로 저장하지 않기 위해서다. 부모를 지우면 자식의 parent_id 는 NULL 이 된다.

목록 접기는 `collapse_chains` 가 한다. 화면에 서는 행은 사슬 말단의 미완 이슈 자체이고, 정렬 키는 root 다. 사슬 전체가 done 이면 표시 행도 root 가 된다(2026-08-17 스펙 A).

고정 구획 안 차례는 `issue.pin_rank` 칸이다(이슈 #20011). `set_pinned` 가 고정할 때 끝에 붙이고 해제할 때 지우며, 끌기 저장은 `pin_order`(사슬 시작점으로 대상 고정 구성원을 찾아 그들이 가진 자리 값을 새 차례로 되나눔, 목록 밖 고정·rank·updated 불변)다. `collapse_chains` 는 고정 구성원 최솟값을 `_pin_rank` 로 달고, 그리는 쪽은 `pin_key`(NULL 인 옛 고정이 앞)로 정렬한다. `_ORDER`·`_QUEUE_ORDER` 에는 넣지 않는다 — 상세는 [`console-screens.md`](console-screens.md) 「목록과 PIN」.

### 세션 이벤트

세션 이벤트(스펙 C)는 append-only 인 `session_event` 테이블에 쌓인다. 다루는 함수는 `add_event`, `events`, `notify_sessions`, `chain_has_notify` 이고, 세션별 알림 여부는 `issue_session.notify` 컬럼이 든다. 어디서 기록하고 어느 화면에 보이는지는 [`docs/sessions.md`](sessions.md) 와 [`docs/console-screens.md`](console-screens.md) 에 있다.

### 발사 원장 `bg_launch`

`bg_launch` 표(2026-08-24)는 관제소가 띄운 bg 세션 id 를 적는 원장이고, 15분 자동 정리 범위의 정본이다. 이 표에 쓰는 자는 `dispatch.run_claude` 하나뿐이다. 발사 경로마다 기록을 심으면, 빠뜨린 경로의 세션이 조용히 안 닫힌다.

### owner 축

owner 축(이슈 #200)의 값 도메인은 `''`, `me`, `claude` 셋이다.

- 사람 화면은 `owner='claude'` 를 제외한다(옛 `triage`·`backlog_count` 는 오늘 화면과 함께 걷었다).
- 위임 큐는 `claude_queue`(open)와 `claude_active_count`(doing, hold)가 대신 센다.
- `owner_hint` 는 확정과 별개인 분류 제안 칸이다. 이 칸에 쓰는 경로는 `set_owner_hint` 하나뿐이다. 확정값(`owner`)은 사람이 상세 화면이나 빠른등록에서 누른다.

## `issues.py`

`issues.py` 는 `/issues` 목록과 상세 화면을 그리고 폼을 처리한다. 발사 전 검사, 발사 뒤 상태 전이, 목록 드래그, 판 밖 발사를 손볼 때 이 절을 읽는다.

### 상류 지침, 결정 승계, 프리플라이트 (이슈 #107)

이슈 #107 이 네 가지를 더했다.

1. 발사 프롬프트의 상류 지침 절(`_upstream_block`). 부모 사슬에서 아직 답이 없는 `[결정 필요]` 와 `처리방향` 만 싣는다. 길이 상한은 `PROMPT_UPSTREAM_MAX` 다.
2. close API 의 결정 승계 게이트. 미응답 결정이 있으면 열린 후속 이슈로 이월하고, 이월할 곳이 없으면 409 를 낸다. 탈출구는 `drop_decisions` 다.
3. `[결정 필요]` 로그가 생기면 폰 알림을 보낸다.
4. 발사 전 프리플라이트 인터스티셜(`_preflight_page`). 도달성 검사가 실패하거나 이정표·합격선이 둘 다 없으면 이 화면이 끼어든다. `pf_force=1` 로 통과한다. 이정표를 만드는 once 세션은 `MILESTONE_MODEL=fable` 로 뜨고, 이정표는 이슈 본문의 마커 구획에 적는다.

### 목록 드래그로 순서와 구획 바꾸기 (이슈 #138)

`/issues/reorder` 는 순서와 구획(상태, 핀) 전이를 한 제출로 받는다.

- 버킷 매핑은 순수 함수 `drag_target` 이 한다.
- 판정(`_bucket_gate`)은 아무것도 쓰지 않는다. 적용(`_bucket_commit`)은 reorder 뒤에 한다. 완료 전이가 rank 를 지우기 때문이다.
- 완료 칸으로 끄는 드래그는 닫기와 같은 `_carry_decisions` 를 탄다. 후속 이슈가 없으면 409 `confirm:` 로 되묻는다.
- 완료 행엔 `data-rid` 를 붙이지 않는다. rid 가 곧 rank 제출 목록의 원소이기 때문이다. 대신 손잡이와 `data-sid` 만 줘서 완료 행을 끌어내는 길은 남긴다.

### 끝난 세션과 산 세션 거절 (이슈 #106, #841)

이슈 #106 이후 끝난 세션엔 종료 버튼을 그리지 않는다. 판정은 뱃지와 같은 자리에서 한다. agents 목록에 없거나 `done` 이면 끝난 것으로 보고, 조회가 실패했거나 모르는 상태면 버튼을 유지한다.

옛 프리플라이트의 「이미 도는 세션」 경고 절은 이슈 #841 에서 산 세션 거절 화면(`_guard_page`)이 됐다. 판정은 `sessguard.check_start` 가 CLI 레지스트리와 `/proc` 을 보고 하며, 조회가 실패하면 거절한다. 화면의 단추는 「그 세션에 말 걸기」이고, 산 세션이 모두 쉬는 중일 때만 「멈추고 다시 띄우기」가 더해진다. `pf_force` 는 프리플라이트만 건너뛰고 이 거절은 지나가지 못한다. 화면은 [`console-screens.md`](console-screens.md), 가드는 [`coordinator.md`](coordinator.md) 5절에 있다.

옛 `live_sessions_of` 와 `_launch_agents()` 는 큐 발사와 판 밖 발사의 동시 상한을 셀 때만 남았다. `_launch_agents()` 는 콘솔의 8초 캐시를 쓰지 않고 새로 묻되, 실패하면 None 을 돌려준다. 실패를 다루는 쪽은 상한마다 다르다. 승인 대기열의 상한은 fail-closed 라서 세션 수를 모르면 띄우지 않는다(이슈 #914). 판 밖 발사의 상한(`spawn_cap`)만 fail-open 이다.

### 자동 갈래 `_auto_launch`

자동 갈래(`_auto_launch`)는 거절 화면을 그리는 대신 조용히 접는다. 가드는 `sessguard.clear_for_launch` 이고, 쉬는 관제소 세션은 정지를 확인한 뒤 띄운다. 막혔을 때 돌려주는 값이 `launch-blocked` 여야 `batch.resume_on_push` 가 wait:push 태그를 유지해 다음 push 에 다시 시도한다.

### 발사가 성공하면 '진행'으로 (이슈 #130 3항)

발사에 성공하면 이슈를 '진행'으로 옮긴다(`_mark_doing`). 수동과 자동 두 갈래 모두 그렇다. 호출 위치는 `add_session` 앞이다. 그래야 세션 기록이 실패해도 상태가 사실을 말한다.

- 이미 doing 이면 건드리지 않는다. `updated` 를 새로 찍으면 `plan.stale_rows` 의 정체 진단이 그 이슈를 영영 못 잡는다. `started_at` 은 COALESCE 가 이미 지킨다.
- done 이었으면 `update` 가 reopen 이벤트를 남긴다.
- 자동 갈래(`auto=True`)는 `hold` 를 덮지 않는다. hold 는 사람이 세우고 사람이 푼다. `_auto_launch` 를 부르는 자리는 대개 발사 전에 hold 를 거른다(자리 목록과 자리별 게이트는 `tracker.launch_queue` 주석에 있고, 코드 코멘트 발사는 거르지 않는다). 그래도 `_auto_launch` 는 진입점이 여럿인 공용 함수라 여기 한 겹이 마지막 그물이다. 여기서 표식 소거까지 하면 '왜 보류였는지'가 사라진다.
- 사람이 직접 누른 발사는 hold 를 덮는다.
- 이정표, 재해석, 병합 once 세션은 처리 전에 하는 준비라서 `_mark_doing` 을 부르지 않는다.

### owner 축이 드러나는 자리

owner 축(이슈 #200)은 화면 세 곳에 보인다.

- `/issues?owner=` 필터
- 상세 화면의 제안 카드. `owner_hint` 만 있고 `owner` 가 정해지지 않았을 때만 나오며, 확정 버튼이 두 개 있다.
- 빠른등록의 「클로드에게」 버튼

### 폰 첫 화면 (이슈 #240 E3-1·8·14·22)

- 빠른등록의 `fold=True`(접이 카드)는 `/issues` 상태별 쪽이 쓰던 꼴이다 — 이슈 #2344 판 3 에서 그 자리를 새 이슈 판(`newissue.py`)이 대신해 지금은 부르는 곳이 없다. 홈·지금 화면은 `fold=False` 그대로다.
- 상태 칩 줄은 `.chips.scrollx` 라서 폰에서 한 줄 가로 스크롤이 된다.
- 태그 칩은 `TAG_SHOW`(6)개만 보이고 나머지는 「N개 더」 `fold-inline` 로 접는다. 켜진 태그가 뒤쪽에 있으면 열어 둔다.
- 빠른등록 버튼 묶음은 `.qbtns` 다. 폰에서는 「담기」가 전폭이고 나머지 둘이 한 줄에 서며, 줄바꿈은 `keep-all` 이다.
- 목록 행의 ✓ 은 새 폼이 아니라 기존 `quickdone` 을 44×44 로 키운 것이다. 폰 ⋯ 메뉴는 「완료로」가 첫 항목이다.

### 판 밖 발견 즉시 발사 (이슈 #768)

`POST /issues/<id>/spawn`(`handle_spawn_api`)은 판 밖에서 발견한 일을 등록하자마자 띄우는 길이다. `bin/issue-new --now` 가 등록 직후 이 주소를 부른다. 게이트는 아래 차례로 선다.

1. 대상 검사. 이슈가 open 이고 크기가 S 이며, 세션이 없고, 담당(owner)이 없고, 등록 세션이 호출 세션과 같아야 한다. 하나라도 어긋나면 409 이고 아무것도 바꾸지 않는다. 호출 세션이 비어 있으면(사람 터미널) `issue-new` CLI 가 등록한 이슈만 통과한다. 다른 경로로 만든 이슈까지 열어 두면, 등록 세션과 호출 세션이 우연히 둘 다 빈 값이라 같아지는 것만으로 통과하기 때문이다.
2. 재귀 금지. 호출 세션이 붙은 이슈 가운데 `판밖발사` 표식이 달린 것이 있으면 등록만 한다.
3. 동시 상한(`launch.spawn_cap`). 살아 있는 판 밖 발사만 센다. 조회 실패는 fail-open 이다. 상한을 넘으면 `판밖발사` 와 `wait:slot` 을 달아 자리를 기다린다.
4. 발사(`_spawn_fire`). 설정의 판 밖 발사 옵션(`_spawn_opts`)으로 `_auto_launch` 를 부른다. `auto_next=False`(박제값일 뿐 — 이 세션이 넘기면 다음 세션은 뜬다, 이슈 #1481), `skip_perms_override=True` 이고 owner 는 건드리지 않는다.

결과는 두 이슈의 로그와 알림으로 남는다. 로그는 `[판 밖 발사]` 또는 `[판 밖 발사 실패]` 이고, 발견처는 `_spawn_origin` 이 적는다. 알림은 `spawn` 종류(요구)이며 dedup 키는 `spawn-<N>` 이다. 대기로 들어간 것은 알리지 않는다. 막혀서(`launch-blocked`) 못 뜬 것은 `_auto_launch` 가 그 자리에서 이미 `launch_blocked` 알림을 한 번 보냈으므로, `spawn` 실패 알림을 겹쳐 보내지 않는다.

표식 상속은 이렇게 갈린다.

- 자식은 두 표식을 물려받지 않는다(`_strip_wait`, `handle_followup`).
- 예외는 `handle_handoff_api` 가 기계가 띄울 자식에게만 물려주는 경우다(최종 리뷰 FR-M3). 기계가 띄우는 자식은 두 부류다. 대기 표식(`bin/issue-followup --wait-merge`/`--wait-push`)을 물고 batch tick 을 기다리는 자식, 그리고 그 호출 안에서 곧바로 발사되는 자식이다(`--no-launch` 가 아니면 모두). 둘 다 사람 손 없이 뜬다. 대기도 즉시 발사도 없이 등록만 되는 자식은 물려받지 않는다.
- `tracker.merge_register` 는 병합 이슈를 사람이 새로 판단할 대상으로 보고 두 표식을 합집합에서 뺀다.
- `_mark_doing` 은 발사 경로를 가리지 않고 `wait:slot` 을 뗀다. 이 이슈가 다른 길(이슈 상세 수동 발사, 승인 대기열, 예약, 코드 코멘트 발사)로 먼저 뜨면 `handle_spawn_api` 나 `resume_on_slot` 을 거치지 않으므로, 여기서 떼지 않으면 낡은 대기 표식이 지워지지 않은 채 남는다.

`SPAWN_TAG` 정의는 `tracker` 가 갖고(`tracker.merge_register` 도 그 이름을 읽는다), `issues.SPAWN_TAG` 는 재노출이다. 프롬프트 꼬리 `followup_block(spawned=)` 는 do 세 갈래에는 판 밖 발사 규칙을 싣고, 판 밖 발사로 뜬 세션에는 다시 판 밖 발사를 하지 말라는 금지 줄을 싣는다.

## `defaults.py`

`defaults.py` 는 설정 가능한 기본값의 레지스트리다. 새 설정 키를 열거나, 발사 폼 기본값이 어떻게 채워지는지 볼 때 이 절을 읽는다.

### 공장값은 오늘 동작과 바이트가 같다

설정 행이 없으면 공장값이 오늘 동작과 바이트 단위로 같아야 한다. 대상은 발사 프롬프트와 `run_claude` kwargs 이고, `tests/test_defaults.py` 가 `inspect.signature(tracker.create)` 와 대조해 지킨다.

기존 키(merge.auto, cal.overlay_personal)는 원래 주인이 계속 판정한다. merge.auto 는 merge_queue 가, cal.overlay_personal 은 google 플러그인(calsync)이 판정한다. 판 G 부터 cal 칸도 그 플러그인이 설정 자리로 낸다. `cal.view` 는 판 3(#2348)에서 걷혔다. `coerce` 와는 동치 테스트로만 묶인다. 둘 가운데 overlay 만 명시적인 "0" 이어야 꺼진다.

### import 경계

이 모듈은 `tracker` 와 `claude_run` 까지만 import 한다. `issues` 와 `dispatch` 는 순환과 무게 때문에 금지다.

### 키를 열려면 읽는 쪽이 있어야 한다

새 키는 그 값을 읽는 코드가 있어야 열 수 있다. 소스 grep 그물이 화면에만 있고 아무도 읽지 않는 스위치를 막는다.

### 발사 옵션 배선

- 렌더: `_session_launch_card(dflt=)`
- 파싱: `handle_session_launch`. 목록 밖 값이 제출되면 설정 기본값으로 바꾼다.
- 승계: `_auto_launch`. 직전 발사값(last)이 이기고, 설정은 빈칸만 채운다. skip_perms, notify 는 설정을 보지 않는다(auto_next 는 박제만 하고 아무도 게이트로 읽지 않는다, 이슈 #1481).
- 빠른등록(`handle_create`)은 `issue.*` 키를 쓴다. 「클로드에게」 버튼이 `issue.owner` 보다 우선하고, 크기는 `size or None` 으로 넘긴다.

### int 칸의 `coerce` (이슈 #768)

int 칸의 `coerce` 는 그 키의 `choices(key)` 로 값을 잰다. 예전엔 int 칸 전부를 컨텍스트 목록 전용 `parse_ctx` 로 걸렀다. 그러면 다른 선택지를 쓰는 칸(판 밖 발사 동시 상한 `launch.spawn_cap`, 1~4)은 저장값이 무엇이든 공장값 2 로 조용히 접혔다. `launch.ctx_max` 는 선택지가 곧 `CTX_CHOICES` 라서 바꾼 뒤에도 결과가 같다.

## `settings_page.py`

`settings_page.py` 는 `/settings` 화면이다. 설정 저장 규칙을 바꾸거나, CLI 로 설정 일부만 저장하려 할 때 이 절을 읽는다.

### 폼이 하나인 이유

설정 화면의 폼은 하나다. 체크박스는 "항상 쓴다" 규칙을 따른다. 풀린 체크박스는 폼에 실리지 않으므로, 안 실린 bool 을 "0" 으로 쓴다는 뜻이다. 폼을 카드별로 쪼개면 한 카드를 저장할 때 다른 카드의 체크박스가 전부 "0" 으로 덮인다.

### 저장 계약

- select 목록 밖, int 범위 밖, text 부적합 값은 버리고 옛 값을 유지한다.
- 필드명은 `defaults.form_name` 이 키의 `.` 을 `_` 로 바꿔 만든다.
- 전체 폼과 부분 POST 는 `_form=settings` 표식으로 가른다. 표식이 있는 화면 폼만 "안 실린 bool 은 0" 규칙을 쓴다. 표식이 없는 `bin/console post /settings/save launch_model=sonnet` 은 보낸 키만 쓴다. 둘을 가르지 않으면 CLI 한 줄이 merge.auto, overlay, work_id 를 지운다(리뷰 실측).
- 화면 폼은 바뀐 칸만 쓴다(이슈 #2310). `web/settings.js` 가 제출 직전에 바뀐 칸 이름을 `_changed` 에 쉼표로 싣고, `handle_save` 는 `_form=settings` 와 함께 온 `_changed` 에 적힌 칸에만 전체 폼 규칙을 쓴다(모르는 이름은 버린다). 전에는 하나만 고쳐도 화면에 뜬 모든 값이 저장돼, 다른 탭이나 CLI 가 그새 바꾼 값이 옛 값으로 돌아갔다.
- 바뀐 것 없이 누른 저장은 `_changed=,` 다. 빈 값은 `parse_qs` 가 버려서 「안 실렸다」와 같아지고 전체 저장이 된다. 스크립트가 없을 때는 `_changed` 가 없어 폼 전체를 저장한다.
- 알림 게이트(notify.*)는 /notifications 폼이 정본이라, 이 화면엔 그리로 가는 링크 카드만 둔다.

플러그인이 낸 칸(`reg.setting`, 판 G)은 핵심 칸 뒤에 붙는다. 그래서 google 을 켠 설치에서 「달력·동기화」 카드는 「이슈 정리」 뒤에 선다.
「달력 기본 뷰」는 판 3(#2348)에서 걷혔다 — 첫 보기는 `plan.view` 가 기억한다(일정 화면 나눔 단추, 옛 `cal.view` 는 읽기만).

화면 꼴(세 칸, 절 이동 칩, 바닥 저장 줄)은 [`console-screens.md`](console-screens.md) 「`/settings` 설정 — 바뀐 것을 보고 저장한다(이슈 #2310)」에 있다.

「데스크톱」 묶음(`desk_card`)은 설정 저장과 상관이 없다. 값이 서버 설정이 아니라 그 기기의 쿠키라서 폼 밖에 있고 `SPECS` 에도 없다. 요청 머리를 모르는 `render_page` 대신 `desk.settings_row` 가 세울지와 켬끔을 정해 `desk_on` 으로 넘긴다. 체크박스의 `data-fresh-ignore` 를 떼면 누른 것만으로 설정 칸이 「쓰는 중」이 되어, 끄려는 사람에게 없는 글을 버리겠느냐고 묻는다.

## `hotkeys.py`

`hotkeys.py` 는 `g` 코드 화면 이동 글자의 공장값, 검증, 저장, 읽기를 맡는다. 단축키 저장이나 검증을 손볼 때 읽는다.

이 키들은 `defaults.SPECS` 밖에 산다. 23칸을 서로 교차 검증해야 하고, 부분 POST 로 검증을 우회하는 길을 막아야 하기 때문이다. 저장은 `setting` 표의 `hk.map`(JSON)과 `hk.enabled` 에 한다. 읽기는 `ui` 프로세스 캐시에서 하고, `warm()` 이 콘솔 기동 때와 `/keys/save` 직후에 캐시를 갈아 끼운다. 저장은 엄격하게, 적재는 관대하게 한다. 화면 상세는 [`docs/console-screens.md`](console-screens.md) 의 `/keys` 절에 있다.

## `keytable.py`

`keytable.py` 는 관제소 단축키 설명의 정본이다(이슈 #2345 판단 18). 키 설명을 고치거나 새 키를 더할 때 여기만 고친다.

- 줄(`Key`)마다 글이 둘이다. `d` 는 짧은 하는 일로 `?` 겹침과 `/keys` 가 함께 쓰고, `more` 는 `/keys` 에만 서는 긴 설명이다.
  `more` 는 옛 `keys_page.FIXED` 47줄의 글을 고치지 않고 옮긴 것이고, 한 줄에 옛 줄 여럿이 모이면 「 · 」로 잇는다.
  옛 줄이 하나도 빠지지 않았는지는 `tests/test_keytable.py` 의 `OLD_FIXED` 가 잰다.
- `ROWS` 는 다섯 묶음(`GROUPS`), `FOLDS` 는 「코드 화면에서만」·「검색 창 안에서만」 두 접이다.
- `when` 은 「이 화면에서 되는 키」 판정이다(옛 `helpRows` 의 DOM 질의). `""` 늘, `"rows"` 행 모집단, `"dfold"` 메뉴 손잡이,
  그 밖은 CSS 선택자다.
- `since`·`chg` 는 「새」·「바뀜」 표시다. `/keys` 에만 `since` 부터 30일 그린다(`fresh`). 겹침 JSON(`as_json`)에는
  `more`·`since`·`chg` 를 싣지 않는다 — 겹침은 지금 동작만 보인다(판단 17·44).
- `ACTS` 는 툴팁 끝 키(판단 45)다 — 「그 화면 어디서나 그 키를 누르면 그 단추를 누른 것과 똑같은 일」이 나는 단추만 든다.
- 키 자산은 내용주소라 표가 바뀌면 자산 주소도 바뀐다. `ui` 를 import 하면 순환이라 자료만 든다(`tests/test_keytable.py`).

## `web/kbdbase.js`

`web/kbdbase.js` 는 단축키를 꺼도 남는 키 바탕이다(이슈 #2345 판단 26·27·28). 글자 하나 키는 여기 두지 않는다 — 끌 수 있어야 하는 것은 `keys.js` 몫이다.

- 행 모집단(`ROWSEL`·`SELF`·`EDIT`·`vis`·`shown`·`linkOf`·`rowEntry`·`rows`·`rowHolding`·`focusRow`)은 `keys.js` 에서 글자 그대로 옮겼다.
  j/k 가 걷는 행과 거르기 칸 ↓ 가 가는 행이 한 판정이어야 해서 한 곳에만 둔다. `keys.js` 는 `window._kb0` 에서 같은 이름의 지역 변수로 받는다.
- 칸에 들어오는 순간(`focusin` 잡기 단계) 앞 자리를 칸별 `WeakMap` 에 적는다. 칸에서 칸으로 옮기면 처음 자리를 물려받고, 다른 창에 다녀온
  (`relatedTarget` 이 null) 것으로는 지우지 않는다.
- Esc 는 문서 거품 단계에서 `keys.js` 보다 먼저 받는다. `defaultPrevented`·조합 중·수정 키, 그리고 `dialog`·검색 창 층 안이면 비킨다.
  복귀 차례는 기억한 자리(문서 안이고 보이는 것) → 고른 행(`.sel`) → `blur()` 다. 거르기 칸은 값을 둔 채 걸린 첫 행으로 간다.
- 거르기 칸 안 ↓ 는 걸린 첫 행으로, Enter 는 그 행을 연다. 걸린 행이 없으면 막지 않는다(판단 47). 화면 칸이 먼저 쓰면 비킨다.

## 화면 신선도 감시기 (`changes.py`·`web/fresh.js`)

콘솔 화면이 쓰기(다른 탭·세션·batch·CLI)를 보고 스스로 다시 받게 하는 서버 쪽 부품이다(이슈 #20004, 설계 `specs/2026-12-06-screen-freshness-20004-design.md`). 화면 쪽 규칙(낱말·바쁨 판정·hook·쓰기 폼)은 [`console-screens.md`](console-screens.md) 「신선도 규칙」에 있다. 이 절은 감시기를 고치거나 시험할 때 읽는다.

`changes.py` 는 쓰기 경로마다 알림을 다는 대신 **DB 를 보는 감시기 하나**를 둔다. batch·tick·merge_worker·CLI 도 DB 에 직접 쓰므로 콘솔 프로세스 안의 쓰기만 잡아서는 모자란다.

- **읽는 것** — 전용 읽기 전용 sqlite 연결로 0.5초(`POLL_S`)마다 `PRAGMA data_version` 을 읽는다. 값은 다른 연결의 커밋마다 바뀌므로 어느 프로세스의 쓰기든 잡는다. 바뀐 회차에만 아래를 묻는다.
  - 이슈 행 변경: `search_journal`(이미 있는 트리거)에서 앞서 본 `seq` 뒤의 `tbl IN ('issue','issue+logs')` 행 → 낱말 `issues` 와 이슈 번호.
  - 결정 변경: 결정 테이블엔 트리거가 없어 열린 결정 집합(`id, issue_id, deferred_at IS NULL`)과 답 수(`COUNT(answered_at)`)를 앞 회차와 견준다 → 낱말 `decisions` 와 바뀐 이슈 번호. 밀어 두기는 `deferred_at` 만 바꾸므로 집합에 그 칸을 넣어야 잡힌다.
  - 권한 요청 변경(이슈 #20020): 열린 권한 요청 집합을 앞 회차와 견준다 → 낱말 `perms` 와 그 세션의 이슈 번호. 맥박(`seen_at`)만 바뀐 커밋은 집합이 같아 낱말이 없다. 맥박 끊김은 쓰기가 아니라 시간이 지나는 일이라, 아는 요청이 있는 동안은 `data_version` 이 그대로여도 회차마다 시계로 다시 본다. 문턱 `PERM_STALE_S` 는 `permask.SEEN_STALE_SEC` 의 사본이다(이 모듈은 프로젝트 모듈을 못 싣는다, 시험이 같은지 잰다).
  - 일지가 앞이 잘린 채 이어지면(`sj_prune`) 무엇이 바뀌었는지 모르니 `*` 를 낸다.
- **로그만 바뀐 것(`tbl='log'`)은 낱말을 만들지 않는다.** 세션이 쉼 없이 로그를 써서 화면이 쉼 없이 다시 받게 된다. 로그 변화를 보여 주는 화면은 제 갱신(대화 면의 `talk/flow` 긴 대기 등)을 쓴다.
- **고리** — 바뀐 회차마다 `seq` 를 하나 올리고 최근 256건(`KEEP`)의 `(seq, kinds, iids)` 를 고리에 넣어 기다리는 요청을 깨운다. `since(seq, boot)` 는 그 뒤에 쌓인 것의 합이다.
- 전부 다시 받기(`*`) — 기동 id(`BOOT`)가 다르거나, 받은 번호가 고리 밖이거나 앞서 있거나, 일지가 잘렸거나, 감시기가 예외로 넘어졌을 때 낸다. 번호는 기동마다 0부터라 기동 id 를 함께 낸다. 낱말이 하나라도 있는 화면은 `*` 를 보면 한 번 다시 받는다. 감시기가 넘어지면 `fail()` 이 연결과 바탕을 버리고, 바탕을 이미 잡은 뒤였으면 `*` 를 한 번 올린다(바탕 전에 넘어졌으면 화면이 실은 번호 뒤로 바뀐 것을 알 수 없으니 올리지 않는다). 다음 회차가 바탕부터 다시 잡는다(스레드는 죽지 않는다). `fail()` 은 `poll()` 과 같은 잠금을 쥔다 — 요청 스레드의 `stamp(sync=True)` 가 쓰는 연결을 감시 스레드가 닫지 않게.
- **감시기는 아무것도 쓰지 않는다** — 읽기 전용 연결(`mode=ro`)이고 트래커 DB 는 WAL 이라 읽기가 쓰기를 막지 않는다.
- **`GET /fresh`** — `changes.reply` 가 답한다(토큰 없이, `no-store`). 곧바로 묻기는 `{boot, seq, kinds, iids, wait:1}`. `wait=1` 은 자리(`SLOTS`, 8자리)를 못 잡으면 곧바로 `wait=0` 으로 답해 화면이 5초 간격 묻기로 내려가고, 잡으면 최대 20초(`WAIT_S`) 기다려 안 바뀌면 304 다. `console._WAIT_SLOTS`(세션 대화 긴 대기)와 같은 꼴이지만 자리는 따로 쥔다. `move=` 질의(재는 줄, 이슈 #20060)는 `move_mark` 가 다시 지어 `ops.log` 그 줄 꼬리 ` move=` 로 남는다. `/fresh` 줄은 질의를 적지 않는다.
- **요청 들머리에서 한 번 잰다** — `console.do_GET` 이 맨 처음 `changes.begin()` 을 불러 번호를 스레드 로컬에 잡아 두고, `ui.page` 는 `changes.stamp()` 로 그 값을 `<body data-fresh-seq data-fresh-boot>` 에 싣는다(요청 끝 `changes.end()` 가 버린다). 들머리에서 `stamp(sync=True)` 가 먼저 한 회차를 돌려, 스레드가 아직 못 본 **자기 쓰기**(앞선 POST 가 이미 커밋했다)까지 번호에 넣는다. 안 그러면 쓰고 리다이렉트로 돌아온 화면이 자기 쓰기를 「새 변경」으로 받아 한 번 더 깜빡인다. 그리기 직전(끝)에 재면 안 된다 — 화면은 DB 를 다 읽은 뒤에 `<body>` 를 그리므로, 그 사이에 커밋된 쓰기를 「본 것」으로 싣고도 그리지 않아 첫 긴 대기가 그 쓰기를 영영 안 민다. 들머리에서 재면 그 쓰기는 번호 밖이라 첫 긴 대기가 곧바로 받는다. 요청 밖(CLI·시험)의 `ui.page` 는 그때 잰다. 감시기를 안 띄운 프로세스에서는 파일을 열지 않고 `(BOOT, 0)` 을 싣는다.
- **시험** — 루트 `conftest._no_console_threads` 가 `console._fresh_watcher` 를 막는다(진짜 스레드가 남으면 끝난 시험의 임시 DB 를 0.5초마다 연다). 그래서 시험에서 `ui.page` 는 `(BOOT, 0)` 을 싣고, 감시기 자체는 `changes.Watcher(경로)` 를 직접 만들어 `poll()`·`fail()`·`since()` 를 손으로 돌려 잰다.
- **되돌리면 안 되는 것** — 낱말에 `tbl='log'` 를 넣는 것(위), `decisions` 집합에서 `deferred_at` 을 빼는 것(밀어 두기를 놓친다), 감시기에서 쓰기(쓰는 쪽을 늘리면 읽기 전용이라는 전제가 깨진다).

`web/fresh.js` 는 셸 번들 맨 끝이다. 본문 안 인라인 화면 스크립트(`next.js`·`flow.js`)는 셸 번들보다 **먼저** 돌며 `window.wdFresh.refresh` 를 걸고, 숫자 키 답 유예는 번들 뒤에 실리는 키 자산의 `window._keyActs.graceOn()` 을 그때그때 읽는다. 그래서 이름 공간 `window.wdFresh` 는 양쪽 모두 `||{}` 로 잇는다 — 먼저 걸린 hook 을 fresh.js 가 지우지 않는다. DOM 없는 판정은 `wdFresh.pure` 에 모았고 `tests/test_fresh_js.py` 가 node 로 잰다. 브라우저 전역은 처리기 안에서만 만진다(그 시험이 전역 없이 싣는다).

## 한 창 여러 칸 (`desk.py`·`web/desk.js`·`web/slot.js`·`web/deskboot.js`)

데스크톱 앱 창의 셸과 칸을 이루는 파일들이다(이슈 #20088). 켜지는 조건과 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「데스크톱 한 창 여러 칸」에 있다. 이 절은 파일을 고칠 때 읽는다.

| 파일 | 싣는 문서 | 맡는 것 |
|---|---|---|
| `desk.py` | 없음(서버) | 셸·부트·설정 한 줄을 낼지의 판정과 셸 문서 |
| `web/deskboot.js` | 쿠키가 아직 없는 데스크톱 요청의 지금 화면 | 앱 창이면 켬 쿠키를 쓰고 한 번 다시 열기 |
| `web/desk.js` | 셸 | 칸 줄, 누름 규칙, 칸 이동과 뒤로 더미, 뒤 칸 가림, 긴 대기, 쉬게 하기, 안내 줄, 빠른 액션을 앞 칸으로 넘기기, 끄기 |
| `web/statusbar.js`·`web/statusbar.css` | 셸 | 맨 아래 상태 표시줄(「상태 표시줄」 절) |
| `web/slot.js` | 칸 | 셸에 자기를 알리기, 폼에 `wdslot=1` 잇기, 보이는 동안만 다시 싣기, `?` 목록 한 줄 |
| `web/desk.css` | 셸과 칸 | 셸 배치와 칸 문서(`body.slot`)의 꼴 |

- **`web/desk.js` 는 두 부분이다.** 앞은 DOM 없는 판정(`wdDesk.pure`)이고 `tests/test_desk_js.py` 가 node 로 잰다. 뒤는 DOM 연결이고 `tests/live/desk.mjs` 가 사본 콘솔과 실제 Chrome 으로 잰다. 두 부분이 한 함수 안에 있어서 같은 이름의 함수를 두면 뒤엣것이 앞엣것을 덮는다.
- **열쇠 규칙이 두 곳에 있다.** `desk.screen_key`(서버)와 `keyOf`(셸)는 같은 주소에 같은 열쇠를 내야 한다. 다른 것은 서버가 None 을 내는 주소뿐이다. 셸은 그런 주소도 칸 안에서 다루므로 첫 경로 마디를 열쇠로 쓴다.
- **쿠키를 쓰는 자리는 셋이다.** `web/deskboot.js`, `web/desk.js`, 설정 한 줄의 인라인 스크립트가 `desk.COOKIE_TAIL` 과 같은 속성으로 쓴다(`tests/test_desk.py::test_cookie_written_the_same_everywhere`).
- **`slot.js` 가 없는 문서도 칸에 선다.** 안내서 html 은 문서 CSP 가 바깥 스크립트를 막는다. 셸이 iframe 의 `load` 때 같은 손잡이를 단다.
- **앞 칸을 바꾸는 길은 `show` 하나, 사람이 누른 이동이 지나는 길은 `wdDesk.open` 하나다.** 그 칸 안에 머무는 것이 정해진 이동(뒤로, GET 폼, 제출 뒤 착지, 뒤 칸이 스스로 옮기는 것)은 `go` 로 바로 간다. 안내 줄을 걷는 것, 뒤 칸을 가리는 것, 위층 주소를 맞추는 것이 모두 `show` 에 달려 있다. 앞 칸을 바꾸는 새 길을 내면 이 일들이 빠진다.
- **셸이 떠나는 길은 둘이다.** 관제소가 새로 올라왔을 때의 새로 읽기와 이 기기에서 끄기이고, 둘 다 `sweep` 이 기다릴 것을 잰다. 떠나기 전에 지킬 것이 늘면 `pending` 이나 `writing` 에 더한다.

## 미리 짓기 (`prebuild.py`·`prebuild_worker.py`)

자주 여는 화면을 짓기 프로세스가 미리 지어 두고, 콘솔은 지어 둔 본문을 바로 낸다(이슈 #20060 판 3, 설계
`specs/2026-12-08-fast-nav-20060-design.md` 2.4, 계획 `specs/2026-12-08-fast-nav-20060-pan3-plan.md`). 대상은 `/` 뼈대, 지금 조각
다섯(`console.TARGET_FRAGS`), 맨 `/issues`, `/merge`, 이슈 상세다. 그리기는 `console.render_target` 한 자리라 짓기 프로세스와
콘솔 직접 그리기가 같은 바이트를 낸다(`tests/test_render_target.py`·`tests/test_prebuild_worker.py`).

- **왜 따로 프로세스인가** — 콘솔은 파이썬 프로세스 하나라 같은 안에서 지으면 화면 요청과 GIL 을 다툰다(같은 화면 넷을 겹치면 하나의 4~5배).
  짓기 프로세스는 같은 코드를 싣고 파이프로만 받는다. 메모리 상한 250MB(넘으면 콘솔이 새로 띄운다 — 첫 번은 바로, 잇달아 넘으면 1·2·4…초
  쉬고 다섯 번 잇달으면 끈다). 캐시 자리·DB 자리는 환경(`WATCHDOG_CACHE_DIR`·`WATCHDOG_TRACKER_DB`)으로 콘솔의 지금 값을 넘긴다.
- **열쇠와 낼지 가르기** — 열쇠는 `(앱 경로, 사외 접두 | None, 크롬)` 이고 질의 붙은 주소와 GET 아닌 요청은 짓지도 내지도 않는다.
  `prebuild.decide` 가 셋으로 가른다.
  - `build` — 지어 둔 것이 없거나, **DB 번호가 다르다**. 콘솔의 DB 번호는 (감시기 `changes.dv_key()`, 캐시 무효화 회차
    `cache.epoch()`, 토큰·셸 값 지문, 화면 신선도 번호 `changes.stamp()`, 상세·`/merge` 는 세션 목록 무효화 세대)다. 신선도 번호는 DB 를
    안 쓰고 오르는 번호(권한 요청 만료의 `perms`)를 잡는다 — 지어 둔 본문의 `data-fresh-seq` 가 뒤지면 긴 대기가 곧바로 돌아와 새로고침이
    같은 옛 본문을 받는 고리가 된다. 세션 목록 세대는 `invalidate_agents`(띄우기·깨우기·끄기 뒤)를 잡는다 — 상세 라우트는
    `_agents_shown` 이 비운 캐시를 곧바로 다시 채운 뒤 열쇠를 보므로, 「비었다」만으로는 못 잡는다. 요청 안의 `dv_key` 는 들머리 `changes.begin()` 이 sync 로 잰 값이라 앞선 POST 의 커밋이 이미
    들어 있다 — 답하기·상태 바꾸기 뒤 첫 GET 은 옛 본문을 받지 않는다(#20003). 무효화 회차는 DB 를 안 쓰고 캐시만 지우는 쓰기(세션 끄기
    뒤 `drop_list_cache`)를 잡는다. 감시기가 없거나 그 회차를 못 쟀으면 DB 번호가 None 이라 늘 직접 그린다. 세션 목록을 들고 지었는데
    지금 비었으면(`invalidate_agents` — 띄우기·끄기 직후) 이것도 `build` 다. 지은 지 10분 넘은 것도 짓는다(쉬다 돌아온 첫 화면).
  - `serve_rebuild` — DB 는 같은데 세션 목록 캐시 시각(`_agents_cache` 의 `at`, 10초 갱신)이 다르거나, 60초가 지났거나, 읽은 캐시의 신선 기한이
    지났거나, 지을 때 이미 낡은 캐시가 있었다. 지어 둔 것을 내고 뒤에서 다시 짓는다 — 지금 라우트도 낡은 캐시 값을 먼저 내고 갱신을 건다.
  - `serve` — 모두 맞다.
- **낡은 캐시(`stale`·`fresh`)** — 짓기 프로세스는 캐시 갱신을 걸 수 없다(세대 표가 프로세스마다 따로라 콘솔의 `drop_list_cache` 뒤에 옛
  행을 되살린다, #20004 퇴행). 그래서 답에 「갱신을 못 건 이름」(`stale`)과 「읽은 이름마다 신선 기한까지 남은 초」(`fresh`)를 싣고,
  **사람에게 낼 때** 콘솔이 지금 라우트처럼 갱신을 건다(`cache.kick` — 이 프로세스가 마지막으로 쓴 그 이름의 수집 함수를 다시 건다).
  수집 함수를 모르면(기동 뒤 그 화면을 콘솔이 한 번도 안 그렸다) 요청 밖 스레드에서 그 화면을 콘솔이 한 번 그려 데운다(열쇠마다 60초에
  한 번). 갱신이 끝나면(`cache.refreshing`) 다시 짓는다. 캐시 파일이 아예 없으면 짓기 프로세스는 모으지 않고 `miss` 로 답하고 콘솔이 직접
  그린다(그 그리기가 모으고 저장한다). 직접 그린 본문은 저장소에 두지 않는다 — 읽은 캐시의 신선 기한을 모른다.
- **겹침과 차례** — 같은 열쇠·같은 DB 번호를 겹쳐 부르면 한 번만 짓는다(`Flights`). 짓기 프로세스 차례(`Gate`)는 요청이 낸 짓기가 뒤의
  다시 짓기보다 먼저다. 요청은 차례를 1초까지, 답을 10초까지 기다리고 넘으면 직접 그린다. 10초를 넘긴 짓기 프로세스는 거두고 다시 띄운다.
  요청이 뒤의 다시 짓기에 같은 번호로 붙으면 차례 한도(1초)만 기다린다. `ok: false`(miss 아님)로 실패한 열쇠는 60초 동안 짓지 않고 직접 그린다.
- **다시 짓기** — `changes.on_change` → 1초 묶음 → 사람이 최근 10분 안에 대상 화면을 **쪽 이동으로 연** 때만. 열어 둔 탭의 조각
  다시 받기는 「연 때」가 아니다(종일 열린 탭이 종일 짓게 하지 않게). 대상은 그 사이(10분) 요청된 열쇠(토큰 머리 요청 제외)뿐이다 — 계획의
  CPU 예산. `prebuild.DETAIL_CAP` 을 0 보다 크게 하면 상세에 최근 본 다섯(나이 무관, 콘솔 메모리 기록) + 열린 결정·도는 세션
  이슈(`console._pb_extra`, 가벼운 연결)를 그 합까지 덧붙인다(기본 0 — 끔). 다시 짓기는 캐시 갱신을 걸지 않는다. 짓기 프로세스가 아직 안
  떴으면 관리 스레드는 다시 띄울 때까지 잔다.
- **지문** — 짓기 프로세스 첫 틀의 지문(`prebuild_worker.fingerprint()` — 셸 JS·CSS 해시와 팀 판)이 콘솔 것과 다르면 끈다(배포 도중 다른
  판이 떴다). 끈 뒤로는 다시 띄우지 않고 모든 요청을 직접 그린다 — 콘솔을 다시 띄우면 다시 켜진다.
- **낼 때 부수 효과는 라우트 그대로** — `_agents_warm`·`_merge_agents`(갱신 걸기)·`_record_view`(상세, 200 일 때)·`_log` 와 `_send`
  (판 2 머리 규칙·사외 바꿔 쓰기·압축)는 본문이 어디서 왔든 같다. 사외 접두면 `ui.shell_css_url()`·`ui.manifest_url()` 을 한 번 불러 본문이
  가리키는 `/assets/<해시>` 를 이 콘솔에 등록한다.
- **짓기 프로세스가 막는 것** — `sqlite3.connect` 를 감싸 파일 DB 연결에 `PRAGMA query_only=ON`(쓰기는 예외 → 직접 그리기), `cache.save`·
  `invalidate` 등은 할 일 없음, `cache._refresh_async` 는 이름만 적는다. 표준출력은 틀 전용(fd 1 을 떼고 그 자리에 stderr), 표준입력도
  떼어 자식 프로세스가 틀을 먹지 않게 한다. 머리말에 까닭이 있다.
- **끄기** — 사이트 값 `[console] prebuild = false` 또는 환경변수 `WATCHDOG_PREBUILD=0`(`config.prebuild_on`). `console.main` 만
  켠다(`_prebuild_start`) — 시험·도구·`LiveConsole` 은 `_PREBUILD` 가 None 이라 지금처럼 직접 그리고, 루트 conftest 가 `main()` 을 부르는
  시험에서도 막는다.
- **재기** — `Manager.stats()`(판정별 수, 짓기 수·누적 초, 짓기 프로세스 CPU·RSS·띄운 수·시간 초과·죽음, 저장소 건수·바이트). 관리 스레드가
  10분마다 한가할 때 저널에 `[prebuild] 재기 {...}` 한 줄을 남긴다. 새 주소는 만들지 않았다.
- **시험** — `tests/test_prebuild.py`(판정 표, 상한, 겹침, 시간 초과·죽음·RSS·지문, 다시 짓기, 라우트 머리 규칙·DB 커밋 뒤 옛 본문 안 냄,
  진짜 짓기 프로세스 하나), `tests/test_prebuild_worker.py`(같은 바이트·막기·틀).

## 메뉴 숫자 (`menucount.py`·`web/menucnt.js`)

메뉴의 이슈·결정·머지 큐 칸에 「내가 볼 건수」를 세우는 부품이다(이슈 #20115, 설계 정본
`specs/2026-12-08-menu-badge-20115-mockups/decisions.md`). 숫자의 뜻과 서는 자리는 [`console-screens.md`](console-screens.md) 「메뉴 숫자」에 있다.
셈, 늦음의 상한, 세션 목록을 다루는 법은 `menucount.py` 머리말이 정본이다.

- **서버는 세어 두고 브라우저가 받아 간다.** 스레드 `menu-count` 가 결정과 머지 큐는 5초마다, 이슈는 계기(변경 번호·정지 목록·산 세션
  상태·질문 카드·머지 큐 수)가 달라졌을 때와 60초마다 센다. 이슈 셈은 짓기 프로세스에 맡긴다. 묻는 창이 없으면 계기도 읽지 않는다.
- **답** — `{"at": 서버 시각, "n": {"/issues": 5, "/merge": null}}`. 열쇠가 없으면 아직 못 센 것(그린 것을 둔다), `null` 은 60초 이어
  실패(「?」), 0 은 아무것도 없다. 감사 줄을 남기지 않는다.
- **HTML 에 숫자가 없다.** `ui._drawer_wrap` 은 스크립트 태그 하나만 낸다. 그래서 `ui` 는 DB 를 모르고, 미리 지은 본문과 메뉴 골든이
  숫자에 흔들리지 않는다. 태그가 드로어 바로 뒤인 까닭은 `localStorage` 의 앞 답(60초 안)을 첫 그림 전에 그리려는 것이다. 하단 탭은 그때
  아직 문서에 없어 들어오는 때 그린다.
- **묻는 때** — 실릴 때, 뒤로가기로 되살아날 때, 보이거나 포커스를 받을 때, 보이는 동안 5초마다(포커스가 없으면 30초), 이 창에서 답이
  저장된 때다. 마지막 것은 `fresh.js` 의 `pendDone` 과 `sessionchat.js` 의 질문 카드가 `wdMenuCnt.ask(true)` 로 부른다. 답이 저장되는 새 길을
  만들면 `pendDone` 을 거치거나 이것을 부른다.
- **「?」** — 답이 `null` 이거나, 묻기가 첫 실패부터 60초 이어 실패했거나, 든 값이 없는데 실패했을 때다. 로그인 화면처럼 JSON 이 아닌 답과
  10초 넘게 안 오는 답도 실패다. 가려지며 끊긴 묻기는 세지 않는다.
- **되돌리면 안 되는 것** — 화면 머리에 그려진 수를 읽어 메뉴를 고치는 것(낡은 화면이 메뉴를 붙잡는다), 숨은 글을 `.mcnt` 밖에 두는
  것(`keyName`·`labelOf` 의 이름에 개수가 섞인다), 레일 칸에 `data-tip` 을 다는 것(`keyName` 이 이름으로 읽는다 — 접힌 레일 툴팁의 개수는
  `tip.js` 가 `wdMenuCnt.tip` 으로 잇는다).
- **시험** — `tests/test_menucount.py`(화면 머리 수와 같음, 60초 규칙, 계기), `tests/test_menucnt_js.py`(순수 판정과 묻기는 node, 꼴과 시트는
  브라우저).

## 상태 표시줄 (`boxstat.py`·`statusbar.py`·`web/statusbar.js`)

데스크톱 셸의 맨 아래 줄과 위로 덮는 판 셋이다(이슈 #20109). 줄에 무엇이 서고 화면 안 경고 가운데 무엇이 이리로 왔는지는
[`console-screens.md`](console-screens.md) 「데스크톱 상태 표시줄」에 있다. 이 절은 파일을 고칠 때 읽는다.

| 파일 | 맡는 것 |
|---|---|
| `boxstat.py` | 이 기계의 값을 재어 들고 있기 |
| `statusbar.py` | 값을 모아 칸과 판을 HTML 조각으로 짓기, 문턱, 막 켜진 경고의 10분 바탕 |
| `desk.bar_html` | 값 없는 뼈대. 첫 답 전에는 칸마다 ○ 다 |
| `web/statusbar.js` | 묻기, 달라진 조각만 갈기, 여닫기, 시계, 칸 문서 표지 `data-sb` |
| `web/desk.css` 의 마지막 규칙 | 표지가 선 칸 문서에서 옮긴 경고 감추기 |

- **답** — `{"at": 서버 시각, "line": {칸: html}, "pane": {"key", "html"} | null}`. 빈 글은 말할 것이 없는 칸이다. 셸은 보이는 동안 5초마다 묻고,
  변경을 들으면 1초에 한 번까지 바로 묻는다. 감사 줄을 남기지 않고 사외 길에서는 닫혀 있다.
- **값 하나의 실패는 그 칸과 그 상자만 ○ 「못 읽음」이다.** 못 읽은 것을 0 이나 정상으로 그리지 않는다. 같은 까닭은 저널에 한 번만 적는다. 5초마다
  묻는 자리라 `plugin_registry.fragment_results` 처럼 부를 때마다 적는 길을 쓰면 저널이 같은 줄로 찬다.
- **문턱을 바꾸는 자리는 `statusbar.LIMITS` 하나다.** 디스크만 개인 home 플러그인의 `disk` 점검에 같은 값이 하나 더 있다. 핵심은 개인 묶음을 import 하지 않아
  한쪽만 바꾸면 표시줄과 알림이 갈린다.
- **「결정」과 「내 차례」는 메뉴 숫자의 값 그대로다**(`menucount.Counter.view`). 판의 행은 이슈 화면의 차례이고, 화면의 접이에 든 행은 접이 차례로 뒤에 선다
  (`menucount._fold`). 여기서 따로 세면 메뉴와 표시줄이 다른 수를 말한다.
- **표지 `data-sb`** — `web/statusbar.js` 가 답을 받는 동안 모든 칸 문서의 `<html>` 에 달고, 잇달아 두 번 못 받거나, 창 폭이 768 이 안 되거나, 옮긴 경고가 설 칸(알림·세션·연결)이 줄에서 잘리면 뗀다(`fit`). 옮긴 경고를 감추는 조건은
  이 표지 하나다. 창 꼴이나 폭으로 감추면 표시줄이 죽은 창에서 경고가 어디에도 안 보인다.
- **계정 자리** — 플러그인이 `statusbar.accounts` 조각으로 `[{"name", "me", "p5", "p7", "at"}]` 를 낸다. 등록한 플러그인이 없으면 칸도 상자도 없다. 표시줄을 새로 지을 때마다
  잠금 안에서 부르므로 있는 값을 바로 내야 하고, 새로 받는 간격은 플러그인이 지킨다(계약은 `plugin_registry.FRAGMENT_SLOTS`).
- **연결 칸은 세 쪽을 따로 읽는다** — 팀 판, 팀 맞추기, 사외 길. 한쪽의 예외는 그 줄만 「못 읽음」이고 나머지 경고는 그대로 선다(`_readable`). 화면 머리의 팀 띠를 감춘 때라
  한쪽의 실패가 칸을 통째로 ○ 로 만들면 팀 경고를 말하는 곳이 없다.
- **시험** — `tests/test_boxstat.py`(가짜 `/proc`), `tests/test_statusbar.py`(문턱, 칸과 판, 실패, 라우트), `tests/test_statusbar_js.py`(순수 판정은 node),
  `tests/live/statusbar.mjs`(여닫기, 갱신, 폭과 테마, 옮긴 경고, 키 `s` — 사본 콘솔과 실제 Chrome).

## `projects.py`

`projects.py` 는 `/projects` 프로젝트 맥락관리 화면이다. 프로젝트와 이슈를 잇는 규칙이나 브리프 길이 검사를 볼 때 이 절을 읽는다.

메뉴 밖 화면 — 입구: 개인 모드 메뉴에는 프로젝트 칸이 없다(`ui.TEAM_MENU_ONLY`, 이슈 #2348 판 2). 들어가는 길은 검색 창의 화면 행(`namesrc.screen_items` 가 글자로 더한다)과 이슈 상세의 프로젝트 링크이고, 상세 머리의 「모든 프로젝트」 줄이 목록으로 돌아간다. 팀 메뉴에는 칸과 단축키 `o` 가 그대로 있다.

### 프로젝트가 담는 것

프로젝트는 appId, 일정, 담당자, 약속 롤업을 든다. 일정의 마일스톤은 프로젝트 수준 약속을 겸하고 D-day 를 낸다. 담당자는 people.json 을 datalist 로 고른다. 약속 롤업은 이슈의 promised 값을 모은다.

### 이슈와 잇는 규칙

- 이슈와 마일스톤도 같은 꼴의 join(`issue_milestone`, 이슈 #36)으로 잇는다. 불변식은 "연결된 마일스톤의 프로젝트는 그 이슈에 연결돼 있어야 한다" 이다. 이게 깨지면 "잔여 n건" 이 무관한 이슈를 센다.
- 이슈와 프로젝트는 다중지정이고 issue_project join 이 정본이다. issue.project_id 는 죽은 컬럼이다. 롤백하려면 join 의 값을 그 컬럼으로 역복사해야 한다.
- 발사 프롬프트는 연결된 프로젝트 전부의 브리프, appId, 담당, 일정, 형제 이슈를 주입한다. 프로젝트가 없는 이슈는 종전 문구와 바이트가 같고, 테스트가 이것을 고정한다.
- spec 은 `specs/2026-08-14-projects-context{,-2}-design.md` 다.

### 브리프 길이 검사 (이슈 #106 2항)

브리프 길이는 `norm_brief()` 를 통과시킨 뒤 잰다. 브라우저는 textarea 개행을 CRLF 로 제출하므로, 저장본과 같은 글도 줄 수만큼 길어져 상한 검사가 거짓 양성을 낸다(실사례 3998자+75줄=4073자). 쓰기 경로 넷(편집, 맥락 쌓기, 되돌리기, CLI raw)이 예외 없이 같은 자를 쓰고, `bin/project-brief` 의 로컬 사전검사도 같은 자를 쓴다.

- 저장본과 같은 브리프는 상한 검사를 통과한다(기득 인정).
- 상한을 넘으면 입력을 되싣는 편집 폼으로 알린다. 이 폼엔 토큰 hidden 필드가 꼭 있어야 한다. 빠지면 재제출이 403 이 된다.
- 목록 행의 브리프는 `-webkit-line-clamp:3` 로 석 줄에서 자르고 `title` 에 전문을 둔다. 전문은 상세 화면에서 본다(이슈 #240 E3-21).

## `plan.py`

`plan.py` 는 `/plan` 일정 화면이다. 막대 표시나 기간과 마감 드래그를 고칠 때 이 절을 읽는다.

### 착수 시각과 막대 표시

착수 시각은 `update()` 가 doing 으로 처음 전이할 때 COALESCE 로 박제한다.

막대 어휘는 채움과 빈 칸이다. 완료는 초록 채움, 진행 중은 파랑 채움, 예정은 파랑 점선 빈 칸이다. 진행 중 막대는 오늘선에서 두 토막이 난다. 좌우 열은 sticky 로 고정한다. 여기 걸린 함정 3종(sticky 배경, seclab 은 글자만, 손잡이의 탭 영역과 표시의 분리)은 [`docs/console-screens.md`](console-screens.md) 에 있다.

`?tab=scan` 은 유사쌍, 군집, 정체를 보여 주는 진단 탭이다. 1판은 읽기 전용이다.

### 드래그 취소는 저장이 아니다 (이슈 #149)

기간 드래그와 마감 드래그 모두 `pointercancel` 을 `cancel` 로 보내, 폭과 ○ 와 날짜 글자를 되돌린다. 마감 쪽은 절대 날짜 계약이라 잘못 저장했을 때 피해가 더 크다. 마감이 없던 이슈(유령 ○)를 끌다가 제스처를 뺏기면, 취소 한 번이 없던 마감을 지어냈다.

### 터치 크기 (이슈 #240 E3-19)

spec `specs/2026-08-16-plan-screen-design.md` 의 「제외」 단추는 `@media (pointer:coarse)` 에서만 44px 이다(`.rowact` 는 64px). 데스크톱 밀도는 그대로 둔다.

## `plugins/google/calsync.py`

`calsync.py` 는 전용 구글 캘린더와 로컬 `cal_event` 를 맞추는 달력 미러다. 동기 규칙을 바꾸거나 일정이 사라지는 원인을 찾을 때 이 절을 읽는다.

### 화면은 미러만 읽는다

드래그마다 구글과 왕복하면 Outlook 같은 즉각적인 감각이 안 난다. 실측으로 `/` 와 `/assist` 가 동기 subprocess 로 6.8~10.3초 걸렸다. 그래서 화면은 로컬 미러만 읽는다.

### 소유권과 동기 순서

- 소유권으로 가른다. `owned=1` 인 이벤트만 고치고 지운다. 근거는 구글이 돌려준 `extendedProperties.private.esq` 다. 표식 없는 이벤트는 사람이 폰에서 직접 만든 것이라 읽기만 한다.
- 조용한 증발을 막는 규칙이 셋 있다. `upsert` 는 `dirty` 를 건드리지 않는다. `push` 가 실패하면 `dirty` 로 남긴다. `sync` 는 pull 을 먼저, push 를 나중에 한다. 순서를 뒤집으면 방금 민 변경을 서버의 옛 값이 덮는다.
- 전용 캘린더가 설정되지 않았으면 primary 로 폴백하지 않는다. 개인 일정이 미러에 섞이면 push 가 그걸 우리 것으로 오인할 여지가 생긴다.
- 구글과 말하는 자는 `plugins/google/gapi/gcal.py` 하나다. subprocess 로 부르고, 실행기는 `google_gapi.GOOGLE_PY` 다.
- 동기 주기는 `calsync.timer` 5분이다.

### 유닛과 google 을 끈 설치

유닛 `calsync.service` 는 `plugins/google/calsync.py sync` 를 돈다(판 G). 스크립트가 머리에서 관제소 루트를
`sys.path` 에 얹고, `sync` 갈래가 `plugin_registry.load_headless(("schema",))` 로 플러그인 표 `cal_event` 를
싣는다. 그래서 google 플러그인을 끈 설치에서는 calsync 가 새 DB 에 `cal_event` 표를 만들지 못한다. 이미 있는
DB 의 표와 데이터는 그대로 남는다. 설계상 받아들인 동작이다.

## `plugins/google/calendar_page.py`

`calendar_page.py` 는 `/plan` 일정 화면의 달력 보기 셋(월·주·일)이고 날짜의 정본이다. `render_view(token, view, q, today)` 가 본문 조각을 내고(`ui.page` 로 안 감싼다), `plan_views()` 가 `reg.view("/plan", …)` 용 보기 셋을 만들며(`plugin.py` 가 등록), `render_page` 는 합친 일정 화면을 달력 보기로 여는 시험의 입구다. 나눔 단추·첫 보기 기억·폰 기억은 코어 `plan.py` 몫이다. 블록 드래그, 날짜 미지정 트레이, 칸 줄 상한, 머리 카드를 고칠 때 이 절을 읽는다.

조작 줄(채운 단추 0 — 테두리 단추·나눔 단추·거르기 칩)·MSR 범례·폰 「일」 행과 판의 날짜 칸·폰 보기 기억(이슈 #2308 판 3)은 [`console-screens.md`](console-screens.md) 「조작 줄·범례·폰 「일」 보기」가 정본이다.

### 저장 계약은 절대 날짜 하나다

칸이 곧 날짜라서 절대 날짜 하나가 저장 계약이다. 로드맵의 delta 방식은 로드맵과 함께 걷혔다(#2348 판 3). 이 화면엔 좌표를 날짜로 바꾸는 산술도, 이동량을 세는 자도 없다.

### 블록과 드래그 배선

- 블록은 링크(탭하면 열기)이므로 `draggable="false"` 가 계약이다. 이 속성이 없으면 데스크톱에서 브라우저 기본 링크 드래그가 우리 포인터를 끊어, 지나가던 중간 칸에 날짜가 박힌다. 폰엔 그 제스처가 없어서 터치 레인만 보면 초록으로 나온다.
- `touch-action:none` 은 블록에만 건다. 그 대신 화면이 가장자리 자동 스크롤을 스스로 맡는다. 폰 월 그리드는 한 화면에 들지 않는다.
- 아래쪽 자동 스크롤 띠엔 하단 탭 높이를 더하고, 끄는 동안 FAB 를 숨긴다. 둘 다 칸을 덮어서 드롭이 조용히 취소되기 때문이다.

### 포인터 이벤트 함정

- 증상은 손을 뗀 적 없는 드래그가 마지막 칸을 저장하는 것이다. 원인은 `pointercancel` 을 저장 경로(`drop`)에 묶은 것이었다(독립 리뷰 C1 실측). `pointercancel` 은 취소로만 다룬다.
- 증상은 폰에서 저장이 통째로 죽는 것이다. 원인은 터치의 암묵 캡처 때문에 `lostpointercapture` 가 드래그 시작 신호가 되는 데 있다. `lostpointercapture` 를 종료 신호로 쓰려면 타깃이 우리가 잡은 노드인지 거른다.
- 같은 배선이 네 곳에 있었고 이슈 #149 가 모두 닫았다(옛 `ui.TRACKDRAG_JS` — #2348 판 3 로 걷힘, `ui.REORDER_JS`, `plan._JS` 둘. 넷째는 전역 grep 이 찾았다).
- 새 화면의 `issues.BACKS` 등재는 「새 화면을 메뉴에 올리기」 5단계다. 빠지면 `?back=` 이 조용히 버려진다.

### 날짜 미지정 트레이

'날짜 미지정' 트레이가 이 드래그 사슬의 뿌리를 닫는다. #130 의 요청은 "드래그로 달력에 올려놓는 형태" 였다. 날짜 값이 없는 이슈는 칸에 서지 못하니 끌 대상도 없다. 트레이 항목은 출발값이 빈 문자열이라 어느 칸에 놓아도 값이 생긴다. delta 방식으로는 원리적으로 못 하는 동작이 정확히 이것이다.

- 트레이는 `.cal` 안에 있어야 한다. 포인터를 거는 안정 노드이기 때문이다. 트레이가 비면 카드를 그리지 않는다.
- 월 뷰엔 트레이를 아예 그리지 않는다(2026-09-02 사용자 요청, 월 뷰는 달력만). 그 166px 를 그리드가 돌려받아 칸이 84 → 116px 가 됐다. 그래서 마감 미지정 이슈를 칸으로 끌어 날짜를 주는 경로는 월 뷰에 없고, 주 뷰와 일 뷰엔 그대로 있다.
- 라이브 하네스의 트레이 절도 그래서 주 뷰에서 돈다. 목표 칸은 계산하지 말고 화면에서 고른다. 주 창은 7칸이라 `iso(n)` 이 요일에 따라 창 밖으로 나간다.
- 트레이는 그리드 아래의 접이 카드이자 마감 해제 경로다(이슈 #240 D). 해제 계약은 `POST /issues/<id>/date` 의 `field=due&clear=1` 이다. `date`, `clear` 중 정확히 하나만 보낸다(`delta` 는 #2348 판 3 로 걷혀 읽지 않는다). 빈 `date=` 는 `parse_qs` 가 버리므로 그걸로 해제를 표현하지 않는다. 블록 옆 ⊘ 폼과 트레이 드롭(`[data-tray-drop]` 은 카드 전체)이 같은 주소에 닿는다.
- 칩은 6건만 보이고 나머지는 미리 그린 채 숨긴다. 스크롤 컨테이너를 만들지 않는다. `edge()` 는 window 스크롤만 안다.

### 칸 줄 상한 (이슈 #288)

월 칸도, 주 뷰와 일 뷰의 종일 레인도 같은 부품과 같은 상수로 줄 상한을 진다. 이슈 #288 에서 시작했고, 2026-09-02 사용자 요청("월을 기준으로 주,일 쪽도 동일한 UI로. 월 혼자만 달라")으로 레인까지 넓혔다.

- `CELL_SHOW` 는 `CELL_MIN_PX` 에서 파생된다. 숫자를 CSS 에 따로 박지 않는다. 종전엔 84px 와 3 이 각각 박혀 있어서 칸을 키워도 상한이 따라오지 않았고, 확대가 빈 자리만 키웠다. 지금은 `_CSS` 의 `__CELL_MIN__` 자리에 상수가 꽂힌다. 상한은 안쪽 높이를 블록 높이 19.3px 로 나눈 몫이다. 안쪽 높이는 min-height 에서 테두리와 패딩 7px, 날짜 숫자 15.2px 를 뺀 값이다. 116px 칸이면 4줄이다.
- 배율 `--cz` 는 이 상한을 모른다. cz=3 이면 칸이 348px 인데 여전히 4줄이다. CSS 는 커스텀 속성 값으로 선택할 수 없어서 둘을 잇는 길이 없다.
- 넘치면 3줄과 「+N건」 칩을 보인다. 칩을 누르면 그 칸만 제자리에서 펴진다. 칩은 펴진 뒤에도 남아 되접는 손잡이를 겸하고, 라벨만 「접기」로 바뀐다.
- 칩을 트레이처럼 한 방향으로 만들면 안 된다. 트레이엔 `details>summary` 라는 별도 손잡이가 있지만 칸엔 없다. 한 방향이면 펼친 칸이 그 줄의 나머지 여섯 칸까지 키운 채 새로고침 전까지 고정된다(독립 리뷰 I3 실측 84 → 157.41px, 2건짜리 이웃 칸도 157.41px).
- 상한이 없던 시절엔 오늘 칸에 밀린 마감과 완료가 20건씩 쌓여 그 줄의 일곱 칸이 통째로 380px 였다(폰 390 문서 1356→1059px 실측, `evidence/2026-09-02-cal-cap/`).
- 넘치는 블록은 자르지 말고 숨긴다. 접힌 블록이 `data-caldrag` 를 그대로 가져야 펴자마자 끌 수 있다. 일 뷰로 보내는 방식은 칸이 하루뿐이라 거기선 날짜를 못 옮긴다. 또 `calendar-width.mjs` 가 `.calmain .ev` 수를 데이터 지문으로 쓰므로, 렌더 수를 줄이면 높이 A/B 가 통째로 건너뛴다.
- 칩(`.evmore`)에 `ev`, `btn`, `chip` 토큰을 섞지 않는다. 섞으면 지문과 `(pointer:coarse)` 44px 규칙을 함께 건드린다.

### 주 뷰와 일 뷰의 종일 레인

주 뷰와 일 뷰의 종일 줄에 있던 완료(✓) 전용 접이(`cal_grid.done_fold`, #240 E3-13)는 이 상한이 대체했다. 되살리지 않는다. 한 레인에 접이가 두 종류면 "동일 UI" 가 깨진다. 그 접이가 풀던 문제(완료 35건이 폰 주 뷰 줄을 344px 로 키움)는 상한이 그대로 흡수한다. 완료는 `by_day` 정렬의 맨 뒤라서 넘칠 때 가장 먼저 접힌다.

- 바뀐 값 하나는 알고 둔 것이다. 종전엔 완료가 몇 건이든 늘 접혔고, 지금은 칸이 상한을 넘지 않으면 그대로 보인다(월 칸과 같은 규칙).
- 레인 상한은 종일 일정(`_ev_fixed`)과 이슈 블록을 함께 센다. 따로 세면 칸엔 6줄이 서는데 상한은 "4줄" 이라고 말하는 거짓말이 된다.
- 순서는 미완료 이슈, 종일 일정, 완료다. 종일 일정을 앞에 두면 그것이 4건일 때 그날 마감이 한 건도 안 남는다(독립 리뷰 I4 실측).
- 버린 값 둘도 알고 둔다. 첫째, 완료가 늘 접히지는 않는다(완료 4건만 있는 날 레인 50 → 76px, 시간 그리드 top +26px). 둘째, 레인 손잡이가 44px 가 아니다(`summary` 39×44 → `button.evmore` 39×15.9). 44px 로 키우면 칸이 도로 자란다.

### 머리 카드와 블록 글자

머리 카드는 세 묶음이다(#240 E3-2). `role=group` 으로 보기, 이동, 배율과 소스를 묶는다. 세그먼트는 제목 줄에 `flex:none` 으로 선다. 그렇지 않으면 눌려서 「일」이 16px 만 남는다. 폰(≤560px)에선 배율과 소스 묶음을 `display:contents` 로 풀어 줄 수 셋을 지킨다. 넷째 줄이 생기면 머리 카드가 +35px 커지고 D 의 높이 축이 깨진다(실측).

블록 제목 `.ev .t` 는 `nowrap` 이다(E3-3). 잘림은 `.ev` 의 말줄임이, 전문은 `title` 이 낸다.

함정 전문은 [`docs/console-screens.md`](console-screens.md) 에 있고, 손으로 돌리는 게이트는 `plugins/google/live/calendar-drag.mjs` 다.

## `issue_file.py`

`issue_file.py` 는 이슈 첨부 파일을 다룬다. 첨부를 내주는 방식을 바꾸려 할 때 이 절을 읽는다.

첨부는 내려받기 전용이다(octet-stream, nosniff, attachment). 임의 업로드를 콘솔 오리진에서 렌더하면, 리포트 CSP 가 막아 둔 표면이 다시 열리기 때문이다. 발사 프롬프트엔 curl 로 내려받는 절이 주입된다. 이 규칙의 유일한 예외인 썸네일 주소는 「`sessionchat.py`」 절에 있다.

## `sessionchat.py`

`sessionchat.py` 는 이슈 세션 대화의 보내기·조각·지금 줄을 맡는다. 대화 면에서 발사 세션에 글과 이미지를 보내고 답을 본다. 보내기 순서, 답 조각의 stamp, 지금 줄·붙박이를 고칠 때 이 절을 읽는다.

대화 화면은 이슈의 대화 면(`/issues/<id>/talk`, `talkview.py`, 이슈 #2245)이다. 옛 패널(`render_panel`)은 정보 면 작성칸의 「세션에 보내기」 탭과 흐름 상세 패널에 서던 것인데 이슈 #2245 가 걷었다 — 붙박이 마크업은 대화 면 바닥 칸(`talkview.render_page`)으로 옮겼고, 정보 면 작성칸은 「댓글·결정 기록 · 후속 등록」 둘(기록이 기본)이며 세션이 있으면 그 위와 흐름 패널 기록 칸 위에 「대화 면에서 보내기」 한 줄(`talkview.talk_go`)이 선다. 두 면 머리의 면 전환 `nav.faces`(`talkview.faces_nav`)가 산 표시 `data-live`(`talkview.face_live` — `live_sid` 한 판단)를 지고, 마킹(`web/mark.js`)과 띄우기 도착(`web/launch.js`)이 그것을 읽는다. 정보 면은 대화 탭 상태 한 칸(`talkview.tab_state`)을 30초마다 `GET /issues/<id>/talk/state` 로 바꾸고(`web/facetab.js`), 옛 `#sessionchat` 해시로 오면 대화 면으로 넘긴다. 옛 조각 `GET /issues/<id>/sessionchat` 은 화면 소비자가 없지만 남는다(계획 「고른 것」 1).

**화면 마킹 → 이 이슈 세션**(`send_mark`, 이슈 #1181). 마크 꼴 검사는 `inbox.parse_mark` 를 그대로 쓰고, 산 세션(`live_sid`)이 없으면 찍지 않는다. 찍을 주소는 `own_url(config.OPS_SVC_BASE, 경로)` 로 짓고 origin 이 다르면 거절한다. 캡처는 `capture_mark` 가 `diff-report/capture shot` 을 60초 상한 서브프로세스로 부른다. 선택자가 5초 안에 안 보이면 뷰포트로 대신 찍고(종료 코드 3), 실패하면 글만 보낸다. 갈래는 응답의 `shot`(`spot`·`screen`·`fallback`·`fail`)이고 글 끝 「캡처: …」 줄이 같은 말을 한다. https 콘솔은 제 인증서의 SPKI 핀(`spki_pin` — 표준 라이브러리로 DER 을 걸어 SubjectPublicKeyInfo 를 꺼낸다)을 `--trust-spki` 로 넘긴다. 운영 인증서는 번들 Chromium 이 mkcert 루트를 믿어 핀 없이도 찍히지만, 임시 PKI 사본 콘솔이나 루트를 안 믿는 머신에서도 제 키 하나만은 받게 하려는 것이다. 남의 인증서 오류는 그대로 실패다. 캡처 서브프로세스는 `run_group` 이 새 프로세스 묶음으로 띄우고 시간이 넘으면 `os.killpg` 로 묶음째 죽인다(python 밑 node·chromium 이 남지 않게). 찍은 뒤에는 `agents_again`(콘솔은 캐시를 건너뛰는 `_agents_fresh_or_none`)으로 세션이 아직 사는지 다시 보고, resume 자리는 `_no_resume` 이라 마킹은 멈춘 세션을 이어 띄우지 않는다. 흐름 화면 패널 안 자리는 `web/mark.js` 가 주소에 `#sel=issue-<번호>` 를, 선택자 앞에 그 패널 뿌리를 붙여 보낸다(`docs/console-screens.md` 「이 이슈 세션에 보내기」). 캡처 함수와 서브프로세스는 늦게 찾아(`capture=None`·`run=None`) 시험이 모듈 속성을 갈아 끼운다(`tests/test_sessionchat_mark.py`).

이슈 #769 에서 시작했고 #807 에서 전달 길을 소켓으로 바꿨다. spec 은 `specs/2026-09-30-issue-session-socket-chat-design.md`, 계획은 `plans/2026-09-30-issue-session-socket-chat.md` 다. 옛 우편함 판은 `specs/2026-09-25-issue-session-chat-design.md` 에 있다.

### 보내기 순서

보내기(`send`)는 부수효과가 없는 검사를 모두 끝낸 뒤에만 쓴다. 순서는 이렇다.

1. 입력 검사와 이미지 판별, HEIC 변환(`prepare_files`). 이미지가 아닌 것은 파일로 받는다(이슈 #2022) — 0 바이트와 상한
   초과만 거절하고, 저장 이름은 원래 이름의 basename(제어 문자 제거, 비면 `chat-<시각>-<순번>.bin`)이다.
2. 받아 두기(이슈 #2112 설계 5.8). 이 세션의 깨우기 일(`sessionwake.running`)이 돌면 — 깨우는 중이거나 깨운 첫 글이 아직 안 읽혔으면 — 가드(`resume=False`)를 지나 첨부를 저장하고 행을 `held`(mode `socket`)로 써 일의 줄에 세운다(`sessionwake.hold`). 응답은 200 `state="held"` 다. 일이 막 내려가 `hold` 가 False 면 같은 행을 아래 보통 길로 보내고, 거절되면 그 행을 거절 글로 `failed` 로 바꾼다(계획 P9).
3. 인계 중(이슈 #2245 설계 6.7). 이 이슈에 열린 인계 잠금이 있고 받는 세션이 그 새 세대가 아닌데(`_relay_target`) `peersock.lookup(sid)` 가 None(옛 세대가 멈췄다)이면 4단계로 가지 않는다 — 깨우지 않고(`claude_run.unarchive`·`agents --all` 을 타지 않는다) 새 세대를 `lookup` 과 소켓 파일로만 찾는다. 소켓이 있으면 가드(`resume=False`)를 지나 그 소켓으로 보내고 행과 `[대화]` 로그를 새 sid 로 쓰며, 응답에 `retarget`(`{"sid", "note": "인계 중 — N회차로 보낸다"}`)을 싣는다. 새 세대 sid 를 못 풀었거나 소켓이 없으면 옛 sid 행을 `failed` + 「다음 회차가 아직 안 떴다」로 쓰고(첨부는 둔다) 502 다. 가드의 409 「인계 중」은 사람에게 가지 않는다. 옛 세대가 살아 있으면 아래 4단계 그대로 그 소켓이다. 받아 둔 행(`held`)은 바꾸지 않는다.
4. 대상 판정. `peersock.lookup(sid)` 가 행을 주고 소켓 파일이 있으면 `socket` 이다. 행이 없으면 `resume` 이고, 작업 폴더는 전체 세션 목록에서 풀어 #746 의 폴더 검사를 그대로 거친다. 행은 있는데 소켓 파일이 없으면 502 「세션 소켓에 못 붙었다」이고, 죽은 세션으로 접지 않는다. 레지스트리를 못 읽으면 502, 어느 목록에도 없으면 409 다. 다른 길(`codesend`·`coord`)이 이 세션의 깨우기 자리를 잡았거나 방금(60초 안) 깨웠으면 409(`WAKING_BUSY`, 「이미 이어 띄우는 중이다 — 잠시 뒤 다시 보내라」)이고, 이때는 아무것도 쓰지 않는다.
5. 표지 id 를 만들고(`new_mid()`, `c` 뒤에 무작위 8자) 이미지와 파일을 이슈 첨부로 저장한다(이미지 먼저). 다시 보내기(`fids=`)는 저장을 건너뛰고 옛 첨부를 쓴다 — 새 행의 `fids` 는 옛 행 그대로, 본문은 지금 있는 첨부만(`body_of`). `resend_of` 는 새 행에 싣는다.
6. 본문을 조립한다(`chat_body` — 이미지 목록 뒤에 「첨부 파일 N개 — 형식을 확인하고 읽어라」 목록, `files_block`).
7. `socket` 이면 `peersock.post` 뒤 행 `sent`(200 `state="sent"`). 실패하면 행을 `failed` + 까닭(「세션 소켓에 못 붙었다: …」)으로 쓰고 첨부는 다시 보내기를 위해 둔다(502, `mid`·`state="failed"`).
8. `resume` 이면 행을 `waking` 으로 먼저 쓰고 깨우기 일(`sessionwake.start`)을 띄운 뒤 곧바로 200 `state="waking"` 으로 답한다. 일은 `dispatch.resume_claude(sid, 본문, cwd)`(인자 그대로, 플래그 없음)를 부르고, 레지스트리에 그 sid 가 서거나 기록 파일이 자란 뒤에만 행을 `sent` 로 쓴다(#2030 — `_resume_now` 는 등록을 기다리지 않는다). 이어 띄우기 실패면 `failed`(「이어 띄우기 실패 — …」), 잡 `state.json` 이 깨우기 뒤에 `stopped`·`done` 인데 레지스트리에 없으면 `failed`(「이어 띄운 세션이 뜨지 못하고 멈췄다」)다. 깨우기가 끝나면 `on_woke`(콘솔 agents 캐시 비우기)를 부르고, 깨운 첫 글이 읽힐 때까지 받아 둔 글을 기다렸다가 `held → sent` 전이가 1행인 것만 차례로 소켓에 넘긴다(거두기와의 경합은 그 한 문장이 가른다). 첫 글이 읽히기 전에 세션이 레지스트리에서 사라지면 남은 줄은 `failed`(「이어 띄운 세션이 사라졌다」)다. 기록 성장으로만 확인돼 등록부엔 안 보인 세션은 잡 `state.json` 이 깨우기 뒤 `stopped`·`done` 이면 사라진 것이다. 깨우기 자리는 일이 끝날 때 놓는다(받았으면 60초 유예 — 다만 「이어 띄운 세션이 사라졌다」로 끝났으면 끄기 뒤라도 유예 없이 놓는다). 상한 30분(`WAKE_CAP_S`·`FORWARD_CAP_S`)은 스레드 누수 막이라 닿으면 행을 그대로 두고, 렌더(`transcript.ladders`)가 「일 없는 waking·held」를 전달 안 됨으로 가른다.
9. 이슈 로그에 `[대화]` 한 줄을 남긴다(꼬리 `socket`·`resume`·`held`). 성공한 보내기(`sent`·`waking`·`held`)는 멈춤 표식을 지우고(`sessionctl.release`, 풀림 1) 지웠으면 응답에 `unstopped`.

마킹(`send_mark`)은 `wake_async=False` 로 판 1 약속을 그대로 쓴다 — 이어 띄우기는 동기이고(`_no_resume` 이라 늘 거절), 소켓·깨우기 실패면 저장한 첨부를 거두고 행을 쓰지 않는다.

### 기술지원·상시 비서 이슈의 기록·첨부 넘기기

`forward(conn, iid, text=, files=)`(이슈 #2022)는 태그 `기술지원` 이나 `상시비서`(이슈 #20111)가 붙은 이슈의 기록 글이나 첨부 카드 파일을 산 세션에 새
턴으로 보낸다. 출처 판정(`web` 만, 결정 글 빼고)은 부르는 쪽 `issues.handle_log`·`issue_file_view.handle_upload` 가 한다. 대상은
이슈 세션(새것부터) 가운데 `peersock.lookup` 행과 소켓 파일이 있는 첫 세션이다 — sid 가 빈 행은 등록부(`sessguard.registry_rows`)
의 bg 로 푼다. 없으면 보내지 않는다(resume 금지). 본문 머리는 `[관제소 이슈 #N 기록 <표지 id> ·
사용자가 이슈 기록에 남김|첨부 카드에 올림 · 시각]`(`forward_body`)이고, 보낸 것은 `issue_session_chat`(모드 `socket`, 첨부
fid 포함)에 남아 대화 패널에 보인다. 예외는 올리지 않는다 — 실패는 `[대화] 전달 실패 — <사유>` 로그 한 줄이다.

### 본문 형식

본문의 첫 줄은 `[관제소 이슈 #<N> 대화 <표지 id> · 사용자가 보냄 · <시각>]` 이다. 둘째 줄은 하네스가 다른 세션의 메시지라고 표시해도 사용자가 직접 말한 것으로 받으라는 문장이다. 그 뒤에 글과 첨부 이미지 경로가 온다. 이 표지 id 가 세션 기록 파일에서 내 글을 찾는 열쇠다. `resume` 갈래에서는 같은 본문이 `--resume` 의 프롬프트가 되어 그 세션의 진짜 사용자 턴으로 남는다.

### 답 조각

답 조각(`render_fragment`)은 세션 기록 파일의 꼬리(`transcript.tail_rows`)를 한 번 읽고, 같은 행을 턴 묶음(`transcript.turns`), 글 사다리(`transcript.ladders`), 지금 줄 판정(`transcript.now_line`)에 넘긴다(이슈 #2112). 항목은 시각 정렬 없이 파일 순서다. 산 것의 정본은 등록부(`sessguard.registry_rows`)이고, 등록부를 못 읽었을 때만 목록의 pid 로 `data-live` 를 낸다.

- 턴은 끝 턴만 줄째 펴고, 그 앞 19턴(`FOLD_TURNS`)은 「HH:MM 턴 · 도구 N회 · 마지막 답: …」 한 줄로 접는다. 그 앞 턴은 「앞 턴 N개는 전체 기록에서」 한 줄(`.sc-older`)이다. 글 행 상한은 없다(옛 8건 `SHOW_MAX` 는 걷었다).
- 종료된 세션(등록부에 산 행이 없다)은 끝 턴도 접는다. 다만 아직 안 읽힌 내 글(보냄·받음·전달 안 됨·거둠)이 있으면 끝 턴을 편다.
- 표에 있는 내 글은 표지 id 로 기록의 행과 맞물리고, 글마다 사다리(보냄 → 받음 → 읽음 → 답함)를 단다. 단계 값은 그 글을 세션 큐가 받은 뒤(기록의 `enqueue` 시각, 밀리초) 지난 초이고, 그래서 받음 숫자는 늘 0 이라 싣지 않는다. 받음 행이 없는 글(깨우기 글, 기록 꼬리 밖)만 글 행 `created`(초 단위) 뒤로 센다. 숫자를 단 단계의 툴팁과 첫 답 뜻 글이 어느 쪽인지 「받은 뒤」/「보낸 뒤」로 밝힌다. `created` 를 기준으로 삼으면 초 단위로 잘려 최대 1초 부풀고, 보낸 순간이 초 경계를 넘으면 숫자가 비었다. 아직 안 읽힌 글은 마지막 턴 뒤에 보낸 차례로 둔다. 세션이 읽기 전에 멈췄으면 「전달 안 됨」과 까닭에 [다시 보내기](`data-act="resend"`)다. 이미 다시 보낸 옛 글은 「아래에 다시 보냈다」이고 끝 턴 뒤가 아니라 제 사본 바로 앞에 서며, 종료된 세션의 끝 턴을 펴 두지 않는다. 거둔 글·실패한 글도 꼬리보다 오래되면 「옛 글」로 접힌다. 깨우는 중인 글은 「세션을 깨우는 중 — 뜨면 읽는다 · N초 지남」, 관제소가 들고 있는 글은 「관제소가 들고 있다 — …」와 [거두기](`data-act="withdraw"`), 거둔 글은 「거둠」 한 줄이다.
- 기록 꼬리보다 오래된 글(옛 「옛 우편」 자리)은 하나씩 그리지 않고 「옛 글 M건」으로 `.sc-older` 줄에 센다.
- 끊긴 턴은 끝 행(`turn_duration`) 없이 세션이 사라진 턴, 터미널 Esc 행(`[Request interrupted by user` 로 시작하는 글 행)이 닫은 턴, 끝 행 없이 다른 프롬프트가 다음 턴을 연 턴(두 턴을 연 행이 둘 다 `promptId` 를 달고 값이 다르다 — `!` 명령처럼 같은 `promptId` 로 갈린 턴은 아니다)이다. Esc 행은 기록 줄이 아니라 그 턴의 끝이다. 관제소가 끈 턴(`session_ctl` kill 행의 턴, 끊겼거나 끝이 없다)의 끝 줄은 「세션 끔 · 도구 N회」, 훅 멈춤 행(`hook_stopped_continuation`)이 「[관제소 멈춤 」으로 시작하는 턴은 「턴 멈춤 · <시간> · 도구 N회」, 그 턴 끝에도 멈춤 요청이 서 있었는데(`asked` 행, 또는 턴 끝 시각 뒤에 풀린 `cleared` 행 — `failed`·`cancelled` 와 턴 중에 풀린 `cleared` 는 아니다) 훅 멈춤 없이 끝난 턴은 「턴 끝 · … · 멈춤을 누른 뒤 도구 없이 끝났다」다. 끊긴 턴의 끝 줄은 「턴이 끊겼다 · 도구 N회」, 결과 없는 도구는 「끊김」, 그 턴에서 읽힌 내 글 사다리는 「읽음 · 턴이 끊겼다」다.
- 도구는 한 줄이다(이름·명령 요지 `transcript.tool_gist`·걸린 초). 입력 전문과 결과 앞 20줄(`OUT_MAX`)은 늘 싣고 CSS 가 펼 때만 보인다.
- 패널에서 안 보낸 글은 「터미널에서 친 글」, 「다른 세션이 보낸 글 · <이름>」(`peer_name`)이다. 발사 프롬프트와 서브에이전트 보고는 접힌 한 줄, 배경 작업 끝 알림이 연 턴은 흐린 여는 줄 하나다.
- 기록 파일이 없으면 「아직 기록이 없다」 상자다. 등록부나 세션 목록을 못 물어봤으면 「세션 상태를 못 물어봤다」 상자를 기록 위에 둔다.

줄마다 열쇠 `data-k`(내 글 `m:<표지>`, 도구 `t:<id>`, 접힌 턴 `u:<턴 열쇠>`, 턴 끝 `e:<턴 열쇠>`, 글은 행 uuid)와 내용 지문 `data-h` 를 단다. 한 조각 안에서 열쇠가 겹치면 뒤 것에 `~2` 부터 붙인다. 조각 꼴은 머리 칸 `.sc-headx`, 기록 `.sc-log`, 지금 줄 자리 `.sc-mid` 셋이다. 뿌리 요소는 `data-stamp`(`fragment_stamp`), `data-block`(지금 줄 종류), `data-live`, `data-asked`, `data-wait`, `data-sent`(마지막으로 보낸 뒤 지난 초), `data-sessions`(이슈 세션 sid → 상태 글)를 갖는다. GET 은 아무것도 쓰지 않는다. 요청의 `stamp` 가 지금 값과 같으면 본문 없이 304 를 낸다.

### stamp 가 담는 값

stamp 는 `<상태>|<해시>` 꼴이다(`sessionchat.fragment_stamp`). 앞부분은 그 세션의 등록부 `status` 이고, 산 행이 없으면 `-`, 등록부를 못 읽었으면 `?` 다. 그래서 기다리는 요청이 앞부분만 보고 busy→idle 을 안다. 뒷부분은 조각이 기대는 값 전부를 sha1 앞 16자로 줄인 것이다. 기록 파일의 `(mtime_ns, 크기)`, 이 이슈 세션들의 등록부 `status`·`status_at`, 이 세션 글 행의 개수·마지막 `updated`·마지막 id, 요청(`perm_ask` — 새 다섯 건과 아직 `pending` 인 것 전부)의 id·지금 본 상태(마감이 지났거나 훅의 맥박이 끊긴 권한 요청은 쓰기가 없어도 `expired`)·답한 시각·답한 곳(`answered_ua` — 늦은 답의 잡기가 마감과 같은 초여도 옮긴다)·방금 답했나(`sessionchat.perm_stamp`), 끝나지 않은 서브에이전트 기록의 `(mtime_ns, 크기)`, agents 행의 `state`, 이 세션 `session_ctl` 행의 마지막 id·`MAX(updated)`·상태별 개수(같은 초 전이도 옮긴다), 멈춤 표식 `mtime_ns`·멈춤 문 유무(`sessionctl.stamp`), 깨우기 일 판 번호(`sessionwake.version`, 콘솔 메모리)가 든다. 파일과 status 만 보면 resume 갈래로 보낸 글이 세션이 파일을 쓸 때까지 안 보이고, 권한 요청이나 state 변화도 놓친다. 모두 SELECT 와 `stat` 으로 얻으므로 「GET 은 아무것도 쓰지 않는다」는 그대로다. 클라이언트에게는 불투명한 문자열이라 그대로 돌려보내기만 하면 된다.

대화 면 흐름 조각(`talk/flow`)은 세션 하나가 아니라 이슈 한 벌을 재는 다른 도장을 쓴다 — 「`talkflow.py`·`talkview.py`」 절 「대화 면 도장」.

개인 모드의 조각 `data-stamp` 와 기다리는 요청의 재기는 같은 함수 `issue_stamp`(기록 자리와 이 이슈의 세션 sid 를 풀어 `fragment_stamp` 를 부른다)를 같은 재료로 부른다. 둘이 갈라지면 기다림이 바뀐 것 없이 깨거나 바뀐 것을 놓친다.

기다리는 요청은 `GET /issues/<id>/sessionchat?sid=&stamp=&wait=1` 이다(`sessionchat.wait_fragment`). 0.2초(`WAIT_EVERY_S`)마다 등록부를 읽고 agents 캐시를 들여다봐 stamp 를 다시 재고, 달라지면 곧바로 그 재료로 조각을 그려 200 을 낸다. 20초(`WAIT_BUDGET_S`) 안에 안 바뀌면 304 다. 끊긴 클라이언트도 이 안에 놓인다. 기다리는 동안은 잠만 자고 잠금을 쥐지 않으며 아무것도 쓰지 않는다. 동시에 기다리는 요청은 `WAIT_MAX`(8)개까지이고(`console._WAIT_SLOTS`), 자리를 못 잡으면 stamp 와 상관없이 곧바로 200 과 `data-wait="0"` 을 내 패널을 5초 폴링으로 내린다 — 304 로는 그 말을 못 싣는다. 이 갈래는 `claude agents` 를 묻지 않는다. agents 캐시는 60초 지평(`PANEL_AGENTS_AGE`)으로 읽어, 한 번 받은 행은 갱신이 늦거나 실패해도 그동안 쓴다 — 8초 지평으로 읽으면 캐시가 비는 순간 state 가 빠져 「글로 물음」이 세션이 아직 기다리는데도 사라졌다. 새로 받는 것은 지평이 끝나서가 아니라 갱신으로 한다. 읽은 행이 없으면(깨우기 끝의 `invalidate_agents` 가 비운 캐시) 곧바로 — 조회가 계속 실패해도 `_AGENTS_ERR_TTL`(2초)에 한 번 넘게 묻지 않는다 — 8초(`_AGENTS_TTL`)보다 낡았으면 8초에 한 번, 앞부분이 busy 에서 idle 로 바뀌면 곧바로 요청 밖 데몬 스레드 하나(`console._agents_refresh_bg`)가 다시 묻는다. 스레드는 한 번에 하나이고, 도는 중에 busy→idle 이 들어오면 끝난 뒤 한 번 더 묻는다. 갱신은 캐시를 비우지 않는다(`invalidate_agents` 를 안 부른다) — 묻는 동안에도 읽는 쪽은 옛 행을 보고, 답이 오면 새 행이 덮는다. 그 답의 `state` 가 다음 stamp 를 바꿔 「글로 물음」이 그려진다.

### 지금 줄

`transcript.now_line` 이 지금 줄 종류 하나를 내고(조각 뿌리 `data-block`), 붙박이 자리 `.sc-mid`(`sessionchat.render_mid`)가 그 종류의 이름·글·단추를 그린다. 위에서부터 먼저 맞는 것이 이긴다. 이름·색·아이콘은 `NOW_KIND`, 글은 `NOW_TEXT` 이고 둘 다 승인 시안의 `KIND`·`nowLine` 을 옮겼다. 지금 줄 요소는 `.now[data-kind]` 다. 대화 면은 `gone` 지금 줄을 그리되 보이지 않게 하고(`talk.css`) 그 글을 입력칸 안내(`talkview.dock_ph`, 조각 `data-ph`)로 옮긴다. 받는 세션 고르개도 지금 줄이 아니라 작성 줄 칩이다(`talkview.who_chip`, #2291).

| 값 | 판정 | 이름 | 붙박이 |
|---|---|---|---|
| `unknown` | 등록부를 못 읽었다 또는 모르는 status | 상태 모름 | 「상태를 아직 못 받았다」 |
| `waking` | 이 세션의 깨우기 일이 콘솔 메모리에 돈다(`sessionwake.running`) — 산 행이 없어도, 등록된 뒤 일이 행을 `sent` 로 쓰기까지도 | 깨우는 중 | 「뜬 뒤 30초쯤 지나야 글을 읽는다」, `waking` 행 `created` 부터 센 「N초 지남」 |
| `gone` | 등록부에 산 행이 없고 기록 파일이 있다 | 종료됨 | 「HH:MM:SS 에 꺼졌다 — 보내면 이어 띄운다(읽기까지 30초쯤)」 |
| `new` | 산 행도 기록 파일도 없다 | 상태 모름 | 「막 떴다 — 상태가 아직 안 왔다. 보낸 글은 뜨는 대로 읽는다」 |
| `card` | 열린 도구가 `AskUserQuestion` | 나를 기다림 | 질문 카드 보기가 지금 줄 자리를 차지한다 |
| `perm` | 이 세션의 권한 요청이 열려 있다 — 등록부가 `busy` 이고 부모 기록에 열린 도구가 없어도다(서브에이전트의 요청). 또는 `waiting` + 열린 도구 + 그 도구 시각 뒤에 만든 마지막 요청이 답 없이 닫혔다(마감·맥박 끊김) | 나를 기다림 | 권한 요청 보기가 지금 줄 자리를 차지한다 |
| `perm_term` | `waiting` + (열린 도구 또는 등록부 `waiting_for` 가 `permission…`) + 그런 행이 없다. 사람이 방금 답했으면(`PERM_FRESH_S` 10초) 등록부가 늦은 것이라 `busy` 다 | 나를 기다림 | 「권한 요청을 기다린다 — 이 요청은 승인 화면이 없다. PC 터미널에서 claude attach 로 붙어 답한다」 |
| `wait` | `waiting` + 열린 도구가 없고 무엇을 기다리는지 모른다 | 나를 기다림 | 「무엇을 묻는지 아직 기록에 안 보인다 — 계속 안 보이면 PC 터미널에서 claude attach 로 붙어 본다」 |
| `ask` | `idle` + 목록 state `blocked` + 마지막 행이 세션 글 | 나를 기다림 | 「세션이 글로 물었다 — 아래 칸에 답을 쓴다」 |
| `held` | 마지막 「Held peer message」 뒤에 「Released」 가 없다 | 나를 기다림 | 「승인 대기 — accept 없이 뜬 옛 세션이다. …」 |
| `limit` | `transcript.limit_hit` | 계정 한도 | 「계정 한도로 섰다 — 한도가 풀리면 이어 띄운다」 |
| `busy` · `stop` | `busy` + 멈춤 표식(`sessionctl.marker`) | 멈추는 중 | 「<도구> 가 끝나면 선다 — 세션은 산다」(도는 도구가 없으면 「다음 도구를 부르기 전에 선다 — 세션은 산다」) [멈춤 취소]·[세션 끄기] |
| `busy` · `kill` | 끄기 요청 뒤 산 행이 아직 있다(`sessionctl.killing` — 마지막 kill 행이 `asked` 이고 그 pid 가 지금 행 pid) | 끄는 중 | 「세션을 끄는 중 — 2초쯤 걸린다」, 단추 없음 |
| `busy` | `busy` | 작업 중 | 도는 도구 이름과 명령 요지(없으면 「생각하는 중 — 다음 도구나 답을 쓴다」), 도구 초 · 턴 초, [멈춤] |
| `idle` · `stopped` | `idle` + 멈춤 표식 | 쉬는 중 | 「HH:MM:SS 멈춤으로 섰다 — 보내면 이어 간다」 |
| `idle` | `idle` | 쉬는 중 | 「HH:MM:SS 턴 끝 — 보내면 바로 읽는다」(시각은 마지막 턴의 끝 행 — `turn_duration` 이나 터미널 Esc 행 — 이고, 마지막 턴에 끝 행이 아직 없으면 시각 없이 「보내면 바로 읽는다」), 보낸 글이 아직 안 읽혔으면 「보낸 글을 세션에 넘기는 중 — …」 |
| `shell` | `shell` | 상태 모름 | 「셸 상태 — 관제소가 뜻을 모르는 상태다」 |

지금 줄의 [답하기]·[터미널]과 닫힌 권한 요청 보기의 [터미널]은 웹 터미널 단추라 걷었다(#2395) — ttyd-term 은 11-14 부터 꺼져 있고 다시 켜지 않는다. 초는 서버가 시작 시각만 `data-t0`(epoch ms, `data-tk="up"`)로 싣고 화면이 센다. 마감도 같다(`data-tk="due"`). 일하는 세션의 초와 글은 화면이 「작업 중 판정」으로 다시 쓴다.

판 2 갈래(`now_line` 의 `sub`)는 설계 5.2 표 차례다 — 깨우는 중은 판 1 차례(카드·기다림·글로 물음·승인 대기·한도) 앞이고, 멈추는 중(busy + 표식)이 끄는 중 위다. 끄는 중은 busy 가 아니어도(쉬는 세션을 끄는 중) 선다. 작업 중 갈래는 이름과 글만 바뀌고 아이콘·색은 작업 중 그대로다. 단추는 `data-act`(`stop`·`unstop`·`kill`)다. `.sc-mid` 안에 끄기 확인 칸 자료 `.sc-killdata`(숨김, `sessionchat.kill_data`)가 지문 안에 실린다 — `data-unread` 는 기록 큐에 남은 글(`transcript.unread_queue`, `{mid, who, text}` — 배경 작업 끝 알림은 사람 글이 아니라 뺀다)과 관제소가 들고 있는 `held` 글(앞 40자), `data-tool` 은 도는 도구 이름, `data-gate` 는 멈춤 문(`cap`)이 있나다.

- 질문 카드는 머리 「나를 기다림 · 질문 카드 · <첫 물음 header>」(header 도 물음 글도 비면 「 · 」 없이 「질문 카드」)이고 물음이 여럿이면 물음 줄(탭)이다. 값은 원래 이름이고, 보이는 이름은 `rec_of` 가 「(Recommended)」·신호등 머리를 떼고 「추천」·「주의」·「비추천」 꼬리표로 바꾼다. 카드의 답을 받는 행은 조작 라우트와 같은 `permask.card_of`(F8)로 찾고 그 행이 있으면 마감을 단다. 꼴은 넷이다(`sessionchat.card_mode`).
  - `hook`(답을 받는 대기 행): [답 보내기](`btn pri`, `data-act="answer"`).
  - `late`(행이 마감으로 `expired`, 사유가 `TERMINAL_REASON` 아님): 머리 「마감 지남」, 알림 줄 `CARD_NOTE_LATE`, [답을 새 글로 보내기](같은 `data-act="answer"` — 서버가 새 글로 가른다). 늦은 답이 행을 잡았으면(`answered_ua='panel-msg'`) 단추 없이 「HH:MM:SS 에 답을 새 글로 보냈다」.
  - `nohook`(행 없음): 알림 줄 `CARD_NOTE_NOHOOK`, 붉은 테두리 [끄고 답 보내기](`btn risk`, `data-act="answer-kill"`).
  - `team`: 판 1 보기 그대로 — 보기 잠김(`disabled`), 알림 줄 `CARD_NOTE_TERM`, [답하기](터미널).
  팀 아닌 꼴은 보기를 잠그지 않고, 여러 개 고름 끝에 「하나도 안 고름」(`__none`), 물음마다 「다른 답」(`__other` + `input.other`)을 둔다. 단추는 닫혀(`disabled`) 그리고 답 줄은 「보기를 고르면 「답 보내기」가 열린다」다 — 패널 JS 가 고른 것을 보고 연다. 같은 카드인지는 `data-tid="c:<도구 id>"`, 보기 묶음은 `name="cq-<도구 id>-<물음 차례>"`·`data-q` 다.
- 마감 뒤 카드는 붙박이에 남는다(결정 19, `sessionchat._late_card`). 마지막 턴의 마지막 도구 항목이 마감 deny(`is_error`) 결과로 닫힌 카드이고 그 행이 `late` 꼴이며 늦은 답이 아직 잡지 않았으면, 지금 줄이 카드도 종료됨·새 세션·깨우는 중·끄는 중도 아닐 때 `late` 꼴로 지금 줄 자리를 차지한다. 새 턴이 열리거나 세션이 꺼지거나 답을 보내면 내린다 — 시간만으로는 안 내린다. Esc 로 끊긴 카드는 `card_of` 가 `allow` 행일 때만 카드로 내므로(R8) 늦은 카드가 되지 않는다.
- 권한 요청 보기는 설명(`tool_input.description`)과 명령 전문(`perm_ask.command`, 비면 `tool_input`)이고, 서브에이전트의 요청이면 그렇다고 한 줄 적는다. 마감 대신 기다린 시간을 센다. 단추는 [승인 화면](`permask.perm_path`) 하나이고 승인·거절 단추는 없다. 닫혔는데 등록부가 아직 기다리면 승인 화면이 더 받지 않는다고 말하고 단추를 내린다(옛 [터미널]은 #2395 에서 걷었다).
- 지금 줄 바로 아래에 안 끝난 배경 서브에이전트 한 줄 「배경 서브에이전트 N개 · <설명> › <도구> <요지>」가 선다(쉬는 중에도, 종료됨은 빼고). 툴팁에 모든 설명이다. 조각의 `.sc-subx`(`render_sub`, 열쇠 `sub`)이고 `.sc-mid` 지문 밖이라, 패널 JS 가 따로 `.sc-subslot` 으로 옮긴다 — 서브에이전트 도구가 바뀌어도 카드 노드가 안 갈린다. 못 불러옴(「상태 모름」) 동안은 걷었다가 다시 닿으면 되돌린다.
- 같은 `.sc-subx` 에 터미널 statusline 값 한 줄(`.sc-sl` — 모델·effort · 컨텍스트 · 5시간 · 7일 % · +/- 줄)이 선다(이슈 #2301). 재료는 `~/.claude/statusline-command.sh` 가 렌더마다 덮어쓰는 입력 JSON(`${XDG_RUNTIME_DIR:-/tmp}/claude-statusline-input-<sid>.json`, 시험은 `WATCHDOG_STATUSLINE_DIR`)이고 `sessionchat.statusline_of` 가 읽는다. 같은 머신 세션만 파일이 있다 — 다른 머신 세션·종료됨에는 줄이 없다. 쓰는 도중 읽어 깨진 JSON 은 그 세션의 지난 값으로 버티고, 파일 안 `session_id` 가 다르면(env 로 물러난 남의 세션) 안 쓴다. 두 도장(`fragment_stamp`·`talkview.flow_stamp`)이 **보이는 값 튜플**(`statusline_key` = `_sl_view`)을 싣는다 — 이 파일은 기록보다 늦게 덮어써져, 빼면 턴 끝 직후 마지막 값이 쉬는 세션에서 다음 활동까지 안 그려진다(#2301 리뷰). 파일 mtime·내용을 그대로 싣지 않는 것은 `cost.total_duration_ms` 가 벽시계로 늘어 3초마다 다시 그리게 되기 때문이다. 한도 툴팁은 풀리는 시각만 싣는다(남은 시간은 그린 뒤 굳어 낡는다).
- 머리 칸 `.sc-headx`(`render_head`)에는 「전체 기록」과 다른 세션 줄이 선다. 같은 이슈의 다른 세션 가운데 등록부 `waiting` 만 센다. 하나면 「다른 세션 「<이름>」 — <무엇>」, 둘 이상이면 「다른 세션 N개가 나를 기다린다」이고 [그 세션 보기](`data-sid`)는 마감이 이른 쪽이다. <무엇>은 그 세션의 대기 `perm_ask` 행으로만 채운다 — 다른 세션 기록은 읽지 않는다.

판 1 은 보기만이었다. 지금 줄의 [멈춤]·[멈춤 취소]·[세션 끄기]와 질문 카드 답은 판 2 가 달았다. 권한 요청에는 승인 화면에서 답한다. 패널은 붙박이 자리로 알림 줄 `.sc-noteslot`(결정 59)·끄기 확인 칸 `.sc-confirmslot`(결정 21)을 지금 줄 자리 앞에, 접힌 작성칸 단추 `.sc-unfold`(결정 17)를 폼 앞에 비워 두고 패널 JS 가 채운다.

### 작업 중 판정

일하는 세션이 정말 나아가는지를 초가 아니라 신호로 말한다(이슈 #20026). 문턱·글·모양의 정본은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 4절이다.

서버는 사실만 싣고 판정은 화면이 한다. 60초 문턱은 새 조각이 없어도 시간만 흘러 넘어가므로 서버가 판정하면 늦는다. 조각 뿌리에 속성 둘을 단다(`sessionchat.sig_attrs`).

- `data-now` — 그린 때의 서버 시각. 화면이 자기 시계와의 차이를 걷는 데 쓴다(`skew`).
- `data-sig` — `transcript.signal` 이 낸 것. 본 세션의 마지막 행 시각 `row`, 턴 시작 `turn`과 끝 `ended`, 열린 도구 전부 `tools`(끝난 턴의 결과 없는 도구는 뺀다), 안 끝난 하위 작업 `subs`(가장 최근에 쓴 것의 시각과 도구)다.

뿌리에 다는 까닭은 `.sc-mid` 의 지문에 들면 새 줄마다 지금 줄 노드가 갈리기 때문이다. `row` 는 큐에 글이 들어온 행을 세지 않는다. 세면 멈춘 세션에 글을 보낼 때마다 살아 보인다.

| 때 | 낱말 | 점 |
|---|---|---|
| 마지막 신호가 60초 안 | 작업 중 | 점과 테, 2초마다 번진다 |
| 60초가 넘었고 도구가 상한 안에서 돈다(Bash 10분, 나머지 2분, 백그라운드 셸 30분) | 작업 중 | 초록 찬 점, 서버가 답할 때만 한 번(19초에 한 번까지) |
| 60초가 넘었고 기다릴 것이 없거나 상한을 넘었다 | 조용함 | 본문색 빈 고리 |
| 응답이 25초 없다 | 그대로 | 초와 움직임이 선다 |
| 응답이 30초 없거나 받기가 실패했다 | 상태 모름 | 흐린 빈 고리 |

- 하위 작업만 남았으면 그 기록의 쓰기 시각이 신호다. 도구가 여럿이면 가장 오래 도는 것을 센다.
- 움직이는 자리는 늘 하나다. 넓은 창은 지금 줄, 폰은 흐름 끝(도는 도구 줄이나 끝줄 `.tk-tail`)이고, 폰에서 위로 올려 읽는 동안은 머리 점이다.
- 움직임은 Web Animations 이고 시작 시각을 모듈 변수에 두어 줄이 갈려도 박자가 이어진다. 끝나는 때(마지막 신호에서 60초)를 되풀이 수로 미리 정해 두므로 스크립트가 멈춰도 스스로 선다. 안 바뀐 응답(304)으로는 그 수를 고치지 않는다 — 고칠 때마다 스타일을 다시 계산한다.
- 테는 크기를 키우지 않고 크기가 다른 둘을 투명도로 잇는다. 키우면 `IntersectionObserver` 가 있는 화면에서 스타일 다시 계산이 10초에 210번쯤 생긴다.
- 화면 읽기는 숨은 칸 `.sc-live` 하나가 첫 낱말이 바뀔 때만 읽는다. 지금 줄은 알림 영역이 아니다.
- `prefers-reduced-motion` 이면 움직임이 없고 점 모양과 낱말만 남는다.
- 턴이 끝나고 하위 작업만 도는 세션의 글 칸 안내는 「보내면 바로 읽는다」다. 최근 7일 기록 426개에서 그런 때 들어온 글 61건의 첫 답까지가 중앙 2.7초, 최대 18.8초였다(2026-12-07).

「지금」과 대화 목록은 같은 점을 움직임 없이 쓴다(`sessionlist.mark`). 값이 늦게 오는 목록이라 「나아가는 것을 봤다」는 말하지 않고, 조용함은 세션 목록의 판정(`QUIET_MIN` 15분)을 읽는다. 대화 목록이 낡은 값(흐린 빈 고리)이면 5초 뒤 스스로 다시 받는다(`web/talklist.js` `later`, 세 번까지). 시험은 `tests/test_busy_js.py`(판정)와 `tests/test_sessionchat_js.py`(연결·점), 라이브는 `tests/live/busy-motion.mjs` 다.

### 폴링

`web/sessionchat.js` 는 두 갈래로 조각을 다시 받는다. 이벤트 스트림은 없다. 어느 갈래든 지난 조각의 stamp 를 실어 같으면 304 를 받는다.

- **기다림** — 마지막 조각이 `data-wait="1"` 이고 탭이 보이면 `?sid=&stamp=&wait=1` 로 바뀔 때까지 기다리는 요청을 건다(`wait` 는 맨 끝). 200 이든 304 든 받으면 곧바로 다음 기다림을 건다. 서버는 늘 `data-wait="1"` 을 싣는다 — 꺼진 세션도 기다린다(이슈 #2112 합격 측정 D3: 다른 패널·기기가 깨운 행이 지켜보는 패널에 1초 안에 서야 한다. 꺼진 세션을 5초 폴링에 두면 2.2~2.4초 늦었고, 보낸 지 120초가 지나면 아예 다시 받지 않았다). 탭이 숨으면 기다리는 요청을 `AbortController` 로 끊고, 다시 보이면 곧바로 건다. 보낸 직후(`mid` 를 받음)에는 기다리던 요청을 끊고 곧바로 다시 건다. 세션을 바꾸거나 머리의 [그 세션 보기](`data-act="goto-session"`)를 누르면 기다리던 요청을 끊고 그 세션의 첫 조각을 stamp 없이 받는다.
- **폴링** — `data-wait="0"`(기다림 자리 상한을 넘김)이거나 `data-wait` 가 없으면 5초마다 받는다. 탭이 보이는 동안, 아래 조건 중 하나라도 맞으면 돈다.
  - 세션이 살아 있다.
  - 보낸 뒤 120초가 안 지났다.
  - 직전 조각과 글자가 다르다.
  - 세션 목록을 못 물어봤다.

  보낸 직후에는 즉시, 2초, 5초 뒤에 한 번씩 더 받는다. 304 가 이어지는 동안엔 서버의 `data-sent` 가 갱신되지 않는다. 그래서 JS 가 조각을 그린 시각을 기억해 `data-sent` 에 그 뒤 지난 초를 더해 120초 창을 닫는다. 그렇게 하지 않으면 죽은 세션을 5초마다 영영 폴링한다.

받기가 실패하면 기다리지 않고 5초 뒤 폴링 한 번이다. 그 답의 `data-wait` 가 다음 갈래를 정한다. 그린 기록이 있으면 기록 위에 「대화를 못 불러왔다」 상자(원문은 `title`, [지금 다시 보기])를 두고 지금 줄을 「상태 모름 · 관제소에 닿지 못해 세션 상태를 모른다」로 바꾼다. 다시 닿으면 둘 다 걷는다. 그린 기록이 없으면 오류 줄에 원문을 적는다.

응답이 아예 안 오는 것도 끊김이다(이슈 #20026). 서버는 안 바뀌어도 20초에 답하므로 마지막 응답에서 25초(`NET.ask`)가 지나면 걸린 요청을 끊고 `wait` 없이 다시 묻고, 5초 안에 답이 없으면 받기 실패와 같은 길로 「상태 모름」이 된다(`overdue`). 탭에 돌아오면 먼저 기다리지 않는 요청을 하나 보낸다(`comeBack`) — 앞 stamp 로 기다리면 그새 바뀐 것이 없을 때 20초 동안 옛 상태를 보인다. 숨은 동안은 응답을 기다린 시간으로 세지 않는다. 끊긴 동안 건 요청은 10초에 바꿔 건다. 죽은 연결에 걸린 요청이 길이 돌아온 뒤에도 막지 않게 하려는 것이다. 응답 머리가 오면 본문에 25초를 새로 준다(`heads`). 긴 대화의 조각은 커서 본문까지 10초로 재면 느린 신호에서 매번 처음부터 다시 받는다.

그리기는 첫 조각(과 `.sc-log` 없는 옛 꼴)만 통째로 갈아 끼우고, 그 뒤로는 `.sc-log` 의 줄을 열쇠·지문으로 맞춘다(`window.scMerge`). 같은 줄은 노드째 두어 펼침·초점이 그대로이고 `role="alert"` 상자도 다시 읽히지 않는다. 지문이 다른 줄은 펼침(`details`·도구 줄 `.open`)·고른 보기·「다른 답」 글을 옮겨 받고, 보는 물음·카드 안 스크롤은 같은 카드(`.cq[data-tid]`, 질문 카드 `c:<도구 id>`·권한 요청 `p:<행 id>`)일 때만 옮긴다. 세션을 바꾸면 머리 칸과 지금 줄 자리를 걷고 「불러오는 중」을 둔다. `.sc-headx`·`.sc-mid`·`.sc-subx` 는 패널의 `.sc-headslot`·`.sc-midslot`·`.sc-subslot` 으로 옮기되 지문이 같으면 두고, `data-sessions` 로 세션 고르기 상자의 줄을 「이름 · 상태」로 고친다. 작성칸 안내는 `data-block` 을 따라(작업 중·종료됨) 바뀌고, 카드·권한 요청·상태 모름·못 불러옴일 때는 작성칸 아래 힌트가 선다. 초 칸(`data-tk`)은 뿌리마다 1초 주기로 세고 그린 직후에도 한 번 센다. 떨어진 뿌리는 주기를 걷는다.

스크롤은 기록 끝이 보이는 아래 끝(가장 가까운 스크롤 조상의 아래 끝과 붙박이 위 끝 가운데 위쪽)에서 48px(`SC_BOTTOM_PX`) 안이었으면 그린 뒤 따라 내린다. 아니면 자리를 지키고 「새 줄 N개」 칩(`.sc-newc`, 누르면 맨 아래로)을 띄우고, 기록이 화면에 걸쳐 있으면 뿌리에 `data-scrolled="1"` 을 단다. 손으로 맨 아래까지 내려도(문서의 `scroll` capture) 칩과 표지를 걷는다. 흐름 상세 패널의 30초 갱신(`web/flow.js` `dirty()`)은 이 표지, 처음 값과 다르게 고른 보기, 확인 칸이 있으면 패널을 갈지 않는다 — 칩만으로는 막지 않는다(기록이 화면 밖일 때 뜬 칩). 첫 조각과 세션을 바꾼 뒤의 첫 조각은 스크롤을 건드리지 않는다.

### 조작

판 2 손잡이(설계 5.10)는 모두 `data-act` 단추이고 패널 JS 의 `op(이름, 자료)` 하나가 `POST /issues/<id>/sessionchat/<조작>`(폼 토큰·`sid` + 자료, urlencoded, `Accept: application/json`)을 부른다. 한 번에 조작 하나이고 누른 단추는 답이 올 때까지 닫는다. 조작이 도는 동안 세션을 바꿨으면 돌아온 결과(알림 줄·작성칸에 남길 글)는 버린다 — 옛 세션의 답 글이 새 세션 작성칸에 앉지 않는다. [멈춤]은 `stop`(응답 `nogate` 면 곧바로 끄기 확인 칸, 첫 줄이 결정 42 까닭), [멈춤 취소]는 `stop/cancel`, [세션 끄기]는 확인 칸을 거쳐 `kill`, 카드 [답 보내기]는 `card`(`picks` JSON — 물음마다 `labels` 는 고른 차례, 「다른 답」 `other`, 「하나도 안 고름」 `none`), [끄고 답 보내기]는 확인 칸을 거쳐 `kill-answer`(2xx 가 아닌 응답에 `keep` 이 있으면 — 안 꺼짐 409 든 끈 뒤 보내기 거절이든 — 그 글을 작성칸에 남기고 서버 글을 오류 줄에. 쓰던 글이 있으면 지우지 않고 그 뒤에 빈 줄 하나 두고 덧붙인다), [다시 보내기]·[거두기]는 `resend`·`withdraw`(`mid`)다. 응답은 셋으로 가른다. 안 닿음(fetch 예외 또는 5xx)은 지금 줄을 그대로 두고 알림 줄 「<손잡이> 요청이 관제소에 닿지 못했다 — 세션은 하던 대로 일한다. 「<손잡이>」을(를) 다시 누른다」다(조사는 이름 끝 받침을 따른다). 늦음(200 + `late`)은 그 사건을 알림 줄에 적는다 — 멈춤 취소 늦음(서버가 준 로컬 시각), 먼저 답한 카드(누가·언제·여기서 고른 답 — 고른 것은 지우지 않는다), 이미 꺼짐·이미 다시 보냄·이미 전달 안 됨(거둘 것이 없다)이다. 거두기가 늦으면(`delivered`) 알림 줄 대신 그 글 뜻 줄 머리에 「거두지 못했다 — 이미 세션에 넘어갔다(<at>). 」를 그 글 사다리가 「답함」이 될 때까지 다시 그릴 때마다 붙인다. 오류(4xx `{"error"}`)는 서버 글 그대로다. 그 밖과 늦음은 곧바로 다시 받는다. 응답에 `mid` 가 있으면(새 글이 기록에 섰다) 5xx 라도 닿은 것이다 — 서버 글을 싣고 다시 받는다. 보내기 응답이 `unstopped` 이고 직전 지금 줄이 「멈추는 중」이면 「멈춤을 풀고 이 글을 지금 턴에 넣었다 — …」다. 알림 줄(`.sc-noteslot .dnote`)은 띄운 뒤 첫 조각이 기준 상태를 잡고 그 뒤 조각의 `data-stamp` 앞부분(상태)이 바뀌면 걷힌다 — 띄운 직후 조각은 그 사건(먼저 답함·이미 섬)을 이미 담고 와서, 바로 비교하면 알림 줄이 곧바로 사라진다.

끄기 확인 칸(`.sc-confirmslot .confirm`, 결정 21)은 지금 줄 조각의 `.sc-killdata` 로 잃는 것을 줄마다 적는다(도는 도구, 안 읽은 글 N건과 앞 40자 — 다른 세션 글은 보낸 쪽 이름을 앞에). 그 목록은 조각이 읽은 기록 꼬리에서 센 것이라 「(지금 보이는 것 기준)」을 붙인다 — 끄기는 기록 전체를 본다. 조각이 바뀌면 열린 확인 칸 글도 새 자료로 고친다. 카드는 보기 바뀜마다 답 줄(「고른 답: …」, 물음이 여럿이면 「물음 N개 중 M개 답함 — 남은 물음 [이름]」)과 단추 열림을 고친다 — 물음마다 하나 이상(여러 개 고름은 「하나도 안 고름」도), 「다른 답」은 글이 있어야 답이다. 「하나도 안 고름」은 다른 보기와 서로 푼다. 고른 차례는 JS 상태(`pickOrder[tid][qi]`)라 카드 노드가 갈려도 남고, 갈린 노드에는 carry 가 고른 보기·「다른 답」 글을 옮기고(옛 노드 안에 초점이 있었으면 새 노드의 같은 칸 — 「다른 답」은 `data-q`, 보기는 이름·값 짝 — 으로 초점과 고른 범위도 옮긴다 — 서버가 「다른 답」 칸을 숨긴 채 그려 카드 맞추기가 칸을 편 뒤에 한다, 숨은 칸엔 초점이 안 간다, #2112 합격 측정 D1) 그 뒤 「다른 답」 칸·물음 표시·단추를 다시 맞춘다. 카드 안이 넘치면 답 줄에 「카드 안에서 아래로 내리면 보기가 더 있다」(`.cue`)가 선다. 카드·권한 요청(`data-block` 또는 붙박이의 `.cq`)이나 확인 칸이 서면 작성칸(`.sc-form`)을 숨기고 `.sc-unfold` 를 「카드와 따로 글 쓰기」/「글 쓰기」로 보인다(결정 17). 펴면 접을 까닭이 걷힐 때까지 편 채다. 까닭이 서는 순간 쓰던 글·고른 파일이 있거나 글 칸에 초점이 있으면 접지 않는다. 작성칸 안내는 깨우는 중이면 「지금 보내면 관제소가 들고 있다가 앞 글 다음에 넘긴다」(결정 25), 카드면 「카드와 따로 가는 글」이다.

### 승인 창과 이미지 권한

세션이 승인 창에 붙들리지 않고 글을 받는 길은 둘이다. 관제소가 띄운 세션은 wrapper 의 bg 갈래가 붙이는 `--settings '{"crossSessionInbound":"accept"}'` 이고, 사람이 띄운 세션과 그 이어달리기는 전역 설정 `~/.claude/settings.json` 의 `"crossSessionInbound": "accept"`(2026-11-27)다. 둘 다 그 설정 뒤에 뜬 세션부터 적용된다. 그 전에 뜬 세션이나 설정이 빠진 세션(되돌림·다른 머신)에 보낸 글은 붙들려 조각이 `held` 로 보인다.

결정 답·같은 이슈 깨우기 글(`batch._post_live`)은 넣은 뒤 받는 세션 기록에 새로 붙은 줄을 최대 2초 본다(`transcript.watch_delivery`, 이슈 #2132). 받은 글은 곧바로 `queue-operation`(`enqueue`) 행으로 남고, 붙든 글은 `Held peer message … preview: «<앞머리>»` 행이 먼저 서며 승인(`Released …`) 뒤에야 enqueue 가 붙는다. 미리보기 앞머리를 글자·숫자만 남겨 보낸 글과 맞추고(시각을 맞추지 않는다), 걸렸으면 이슈 로그에 「보냈지만 그 세션의 승인 창에 걸렸다」를 적고 결정 재개 알림 한 통을 보낸다. 결정 답이면 상태가 `held` 이고, 깨우기 글이면 `blocked` 다. 기록 파일이 없거나 2초 안에 어느 줄도 안 서면 종전처럼 전달로 적는다. 이슈 대화 패널 글은 보지 않는다.

이미지를 확인 창 없이 읽는 길은 `settings.json` 의 `Read(//home/<사용자>/.watchdog/files/**)` 한 줄이 맡는다. 썸네일 `/issues/<id>/file/<fid>/img` 는 「내려받기 전용」 규칙의 유일한 예외다(`issue_file` 머리말).

### 저장 표와 옛 경로

보낸 글의 정본은 `issue_session_chat` 표다. 이름이 `issue_chat` 이 아닌 것은 구글 채팅 전달(#596)이 그 이름을 먼저 쓰기 때문이다. 이 패널은 우편함(`codeinbox`)과 엔진(`ai_sessions.fetch_session`)을 더는 쓰지 않는다. `/code` 의 코드 코멘트 바구니(`codesend`)만 우편함을 계속 쓴다.

## `talkflow.py`·`talkview.py`

이슈 하나에 두 면이 있다(이슈 #2245). 정보 면은 지금 상세(`/issues/<id>`)이고, 대화 면(`/issues/<id>/talk`)은 머리 줄 + 흐름 + 바닥 칸이다. 설계는 `specs/2026-12-02-issue-talk-face-design.md` 다.

| 주소 | 하는 일 | 쓰나 |
|---|---|---|
| `GET /issues/<id>/talk[?session=<sid8>]` | 페이지(`talkview.render_page`) — 머리 줄·빈 흐름 틀·바닥 칸(옛 패널 붙박이를 옮김)·시트 자리. `commits.discover` 를 한 번 불러 메모(`commits.remember`)를 채우고, 응답 뒤 열람을 적는다 | 커밋 메모·열람 기록만 |
| `GET /issues/<id>/talk/flow?sid=&from=&before=&session=&stamp=&wait=1` | 흐름 조각(`render_flow`). 세션 대화 조각과 같은 stamp·304·wait 계약이고 같은 자리(`_WAIT_SLOTS`, 8개)를 나눠 쓴다 | 아니 |
| `GET /issues/<id>/talk/state` | 정보 면 대화 탭 상태 한 칸(`tab_state`) — 30초마다, 기다리지 않는다 | 아니 |
| `GET /issues/<id>/talk/tool?sid=&tid=` | 도구 호출 하나의 결과 전문(`render_tool` → `talkhl.result_all`) — 「전부 펼침」의 [다 보기]. 이 이슈 실의 sid 가 아니거나 `tid` 꼴(`^[A-Za-z0-9_-]{1,80}$`)이 어긋나거나 없는 호출이면 404. 기다리지 않고 메모하지 않는다 | 아니 |
| `GET /issues/<id>/talk/img?sid=&tid=&n=` | 도구 호출 `tid` 의 결과에 든 `n` 번째(0부터) 그림 한 장(`img_for` → `talkmedia.image_blocks`). 경계는 `talk/tool` 과 같고 `n` 은 ASCII 숫자 1~4자리만 받는다. 형식은 푼 바이트의 `raster_type` 이다. 기다리지 않고 메모하지 않는다 | 아니 |

주소 파서(`console.parse_issue_path`)는 `talk` 를 허용목록에, `talk/flow`·`talk/state`·`talk/tool`·`talk/img` 를 `session/kill` 같은 4조각 예외로 받는다. 동작 표에 칸이 없어 POST 는 404 다. 보내기는 그대로 `POST /issues/<id>/sessionchat` 다. 기다리는 요청의 세 갈래(바로 그림·자리 없음·기다림)는 `console._wait_reply` 하나가 세션 대화 조각과 함께 맡는다.

조립 차례(`talkflow.build`)는 실(`threads`, 회차는 `created` 오름차순 1부터) → 창(`window`, 기본은 마지막 실의 시작) → 이력 사건(`timeline.events`, 커밋은 메모) → 같은 사실 합치기(`pair`) → 실마다 이음매와 세션 줄(받는 세션만 `session_view(full=True)`) → 겹침 줄 → 시각·종류 순위·파일 순서로 정렬 → 연속 도구 묶음이다. 같은 사실 합치기 표 `PAIRS` 는 대화 로그↔내 말풍선, 결정 답 로그↔결정 답, 머지 대기 로그↔머지 요청, 잔여 본문 로그↔인계 이음매, 현장 전달 로그↔내 말풍선 다섯 짝이다. 짝을 못 찾으면 두 줄 다 그리고, 합치기는 대화 면 그리기 안에서만 한다(정보 면 타임라인은 그대로).

기본 받는 세션(`default_sid`)은 열린 인계 잠금의 `new_bg` 실 → 등록부에 산 행이 있는 가장 새 실(등록부를 못 읽으면 agents pid) → 흐름에 대화가 실리는 가장 새 실 → 가장 새 실 차례다. 실이 없으면 잠금 `none`, 고른 실이 보관 지났으면 `expired` 이고 바닥 칸이 글 칸을 막고 보내기 자리에 정보 면 띄우기 링크를 둔다(판단 26).

칠한 카드 칸은 `talkhl.memo` 가 내용 지문(sha1)으로 콘솔 메모리에 둔다(LRU 4096칸·값 글자 수 합 32MB). 흐름 조각은 stamp 가 바뀔 때마다(세션이 일하면 몇 초마다) 통째로 다시 그려지는데, 판 2 계획 실측 ①에서 메모 없이 칠하면 그리기마다 #1896 은 +21ms, #2238 은 앞 회차를 부른 뒤 +100ms 였고 메모가 맞으면 열쇠 셈 ~1ms 다. pygments 공백 토큰(`<span class="w">`)은 벗긴다 — 칠한 칸 바이트가 원문 대비 ×2.4 에서 ×2.0 으로 준다. `talkhl` 은 `codeview`·`pygments` 를 함수 안에서 부른다(`sessionchat` 을 싣는 CLI 가 `codeview` 적재를 물지 않게).

### 대화 면 도장(`talkview.flow_stamp`)

꼴은 세션 대화 stamp 와 같은 `<받는 세션 등록부 status>|<sha1 16>` 이다. 다만 세션 하나가 아니라 이슈 한 벌이다 — 계획 실측 ①에서 세션마다 `fragment_stamp` 와 `path_for` 를 부르면 #438(세션 84) 한 번이 87.3ms(0.2초 간격의 44%)였고 그 88% 가 없는 기록의 glob 이었다.

- 기록 자리는 요청 하나가 쥐는 `memo["paths"]` 에 한 번 푼다. 없는 기록은 세션 행 `created` 가 `RESOLVE_FRESH_S`(600초) 안인 실만 회차마다 다시 찾는다(막 뜬 세션은 30초쯤 뒤 기록이 생긴다). `stat` 이 실패하면 없는 것으로 돌린다.
- 세션마다 하던 SELECT 다섯은 이슈 단위로 묶었다 — `issue_session_chat` 의 `issue_id=?` 집계와 상태별 `(COUNT, SUM(id))`, `session_ctl` 의 `sid IN (…)` 집계와 상태별, `perm_ask` 한 번(`sessionchat._perm_rows`). 산 실마다 서브에이전트 기록과 멈춤 표식(`sessionctl.stamp`)을 더하고, 이 이슈 실 sid 들의 등록부 `status`·`status_at`, 있는 기록의 `(mtime_ns, 크기)`, 받는 세션의 agents `state`, 깨우기 일 판 번호, 요청 인자 넷(`sid`·`from`·`before`·`session`)과 받는 세션·잠금이 든다.
- 이력 묶음은 `PRAGMA data_version`(그 연결 밖의 커밋이면 바뀐다)이 그대로면 `memo["hist"]` 를 다시 쓴다. 바뀌면 이 이슈의 `issue_log`·`issue_commit`·`issue_file`·`issue_report` 의 `COUNT(*)`·`MAX(id)`(리포트는 판정 글 길이까지), `issue_decision` 의 상태별 요약(답하면 행 수가 그대로라서), `merge_request` 의 `COUNT(*)`·`MAX(updated)`, 이 이슈 바뀜 일지, 열린 잠금 `(id, new_bg)`, `issue.updated`, 후속 이슈 수(`parent_id`), 세션 행 지문을 다시 읽는다. 세션 행·열린 잠금·실(`threads`)도 같은 문턱으로 다시 쓴다.
- 바뀜 일지는 `search_journal` 에서 이 이슈 로그 id 의 `('log', rid)` 와 이 이슈 행(`'issue'`·`'issue+logs'`)의 `MAX(seq)` 다. 전역 `MAX(seq)` 면 어느 이슈의 로그 한 줄이 열린 대화 면 모두를 깨운다(시험 `test_other_issue_log_does_not_wake_a_talk_face`).
- 커밋 메모는 도장에 넣지 않는다 — git 스캔으로만 찾는 커밋은 다른 무엇이 바뀌어 다시 그릴 때나 페이지를 다시 열 때 선다(설계 6.6).

어림은 #438 한 번 ≈ 1.2ms(SELECT·`stat`) + 0.26ms(바뀐 회차만, 계획 실측 ①-d)로 간격의 1% 안쪽이다. 정보 면에는 기다리는 요청을 걸지 않는다 — 탭 상태는 30초 `talk/state` 하나다.

## `talkmedia.py`

`talkmedia.py` 는 대화 면 흐름 안의 그림·영상·음성이 쓰는 순수 함수 모음이다(이슈 #2245 판 3, 설계 6.9). 흐름에 미디어를 그릴 때 어떤 바이트를 그림·영상·음성으로 볼지, 글 속 경로를 어떻게 그림으로 바꿀지, 어디에 메모를 두는지 알아야 할 때 이 절을 읽는다. 화면에서 보이는 모양은 [`console-screens.md`](console-screens.md) 「`/issues/<id>/talk` 대화 면」의 「미디어」 절이 맡는다. 서버 길 셋(`talk/img`·`report/<r>/thumb`·`file/<f>/media`)의 몸통은 `console.py` 이고 이 모듈은 길이 쓰는 판정만 준다.

| 함수 | 하는 일 |
|---|---|
| `media_type(head)` | 앞 64바이트로 오디오·비디오 MIME 을 낸다 — mp4·mov·m4a(`ftyp` 상표), webm(EBML), ogg, mp3(ID3 또는 MPEG 프레임 머리), wav. 그림·문서·모르는 것은 None |
| `file_kind(path)` | 저장된 첨부의 흐름 꼴 — `image`·`video`·`audio`·`file`, 파일이 없으면 None. 그림 판정은 `sessionchat.raster_type` 이다 |
| `image_paths(text)` | 글 속 절대 경로 가운데 그림 확장자(png·jpg·jpeg·gif·webp)인 것을 나온 순서로, 중복 없이, 최대 12(`IMAGE_MAX`) |
| `place_href(path)` | 경로가 허용 자리(`textlinks._absolute` 가 푸는 `/f/<자리>/…`) 아래면 그 앱 경로, 아니면 None. `/code/…` 주소는 버린다 |
| `image_blocks(path, tid)` | 기록 jsonl 에서 `tool_use_id` 가 `tid` 인 도구 결과 안 그림 블록을 `(바이트, 형식)` 으로 차례로 낸다 |
| `report_shot(path)` | 리포트 HTML 의 대표 그림 `(바이트, 형식)` — 첫 `gal-th` 안 `<img src="data:…">`. `gal-th` 칸이 `<img src>` 꼴로 있으면 거기서 정하고, data URI 그림이 아니면(외부 주소·그림 아닌 형식) None 이다 — `pv-shot` 으로 넘어가지 않는다. `pv-shot` 은 그런 `gal-th` 가 하나도 없을 때만 본다 |
| `sent_fid(read_path, iid)` | Read 한 경로가 `FILES_DIR/<iid>/<fid>` 꼴이면 `fid`, 아니면 None. 「읽은 그림」 한 줄이 쓴다 |

### 그림 형식은 선언이 아니라 바이트로 정한다

`image_blocks`·`report_shot`·`file_kind` 모두 푼 바이트를 `sessionchat.raster_type`(JPEG·PNG·GIF·WebP)에 대어 형식을 정한다. 기록 블록의 `media_type` 선언이나 data URI 의 MIME 은 믿지 않는다 — 선언이 png 인데 바이트가 SVG 면 건너뛴다(SVG 는 인라인으로 내지 않는다). 그림 응답 셋(기존 `/file/<f>/img` 포함)은 `Handler._send_image` 하나가 보내고, 그림이 아니면 아무것도 보내지 않고 부르는 쪽이 404 를 낸다. 헤더는 `console.INLINE_IMAGE_HEADERS`(`nosniff`·`default-src 'none'; sandbox`·`inline`·`private, max-age=86400`) 한 벌이다.

### 기록 줄 단위 훑기 — 비용과 까닭

`image_blocks` 는 기록을 처음부터 줄 단위로 훑고, 바늘 `"tool_use_id": "<tid>"`(콜론 뒤 빈칸은 있어도 없어도 맞는다 — 시험 데이터는 `": "` 이고 실기록은 빈칸이 없다)가 없는 줄은 JSON 으로 풀지 않는다. 꼬리만 읽는 길(`transcript.TAIL_BYTES`, 512KB)을 쓰지 않는 까닭은 그림 호출이 꼬리 밖에 있기 때문이다 — 계획 실측에서 #1896 세션 `8f3c51f9` 의 Read 그림 8건은 17.9MB 기록의 0.66~12MB 자리였다. 비용은 파일 읽기 한 번 + 바늘이 맞은 줄만 `json.loads` 다. 응답을 메모하지 않으므로 같은 그림을 다시 열면 다시 훑는다 — 그림은 브라우저가 `private, max-age=86400` 으로 쥐어 덮개를 열 때마다 서버를 때리지 않는다. 한 호출에 그림이 여럿이면 `n` 마다 따로 훑는다(한 호출의 그림은 12장까지만 칸을 짓는다).

### 글 속 그림 경로 뽑기는 선형이다

`_IMAGE_PATH` 정규식은 규칙의 **정의**다(앞은 낱말·`/`·`.`·`~`·`:`·`-` 가 아닌 자리, 뒤는 따옴표·괄호·쉼표·세미콜론 등에서 끊고, 확장자 뒤에 낱말 글자·`/`·`.낱말` 이 이어지면 아니다). 그대로 `finditer` 하면 빈칸 없는 긴 토큰(`x+/x+/…`)에서 시작점마다 끝까지 훑어 제곱 비용이 든다(80KB 에 9초, 판 3 Task 4 리뷰). 그래서 `image_paths` 는 토큰으로 가른 뒤 토큰마다 시작 `/` 와 확장자 끝을 한 번씩 찾아 시작마다 가장 가까운 끝을 짝짓는다. 두 구현이 같은 결과를 내는지는 무작위 글 4,000개로 대조하는 시험이 지킨다. 정의를 바꾸면 선형 구현도 같이 바꿔야 한다. 부르는 쪽(`sessionchat._tool_media`)은 Bash 명령·결과 글의 앞 64KB(`SCAN_MAX`)만 넘긴다 — 긴 결과를 1초 갱신마다 다 훑지 않는다.

### 콘솔 메모리 메모 둘

둘 다 콘솔 프로세스 메모리에만 있고 디스크·DB 에 쓰지 않는다(조각 GET 은 아무것도 쓰지 않는다는 계약).

| 메모 | 열쇠 | 값 | 상한 |
|---|---|---|---|
| 리포트 대표 그림(`_shot_memo`) | `(path, mtime_ns, size)` | `(바이트, 형식)` 또는 None(없다는 답도 메모) | 128칸 · 바이트 합 32MiB, 넘으면 가장 오래 안 쓴 것부터 버린다. 상한보다 큰 한 장은 돌려주되 메모하지 않는다 |
| 첨부 흐름 꼴(`_kind_memo`) | `(path, mtime_ns, size)` | `image`·`video`·`audio`·`file` | 512칸(값이 낱말 하나라 칸 수만 잰다) |

열쇠에 `mtime_ns` 와 `size` 를 넣는 까닭은 리포트를 고쳐 쓰거나 첨부를 바꿔 올리면 메모가 저절로 비켜 가게 하려는 것이다. 흐름은 1초마다 다시 그려지고 리포트 줄마다 「대표 그림 있나」를 알아야 하는데, 리포트 HTML 은 data URI 그림이 든 큰 파일이라 메모가 없으면 그리기마다 통째로 읽고 정규식을 돌린다. 메모가 맞으면 그리기 비용은 `stat` 한 번이다. 첨부 꼴 메모도 같은 까닭이다 — 흐름이 첨부마다 앞 64바이트를 다시 열지 않는다.

### 미디어 구간 읽기

`GET /issues/<id>/file/<fid>/media` 는 `Handler._send_media_file` 이 보낸다. 요청 구간(`Range`)만 `seek` 한 뒤 64KB(`console.MEDIA_CHUNK`)씩 끊어 읽어 보내므로 49MB 영상(#1311 의 첨부)도 요청마다 통째로 메모리에 올리지 않는다. 상태 코드는 구간 없음 200, 구간 있음 206(`Content-Range`), 풀 수 없는 구간 416(`Content-Range: bytes */<크기>`)이다. `Accept-Ranges: bytes` 는 본문을 보내는 200·206 에만 붙고, 416(빈 본문)과 404(오류 쪽)에는 붙지 않는다 — 아이폰 Safari 는 206 을 못 받으면 재생하지 않는다. 보내는 중 파일이 줄어 약속한 길이를 못 채우면 연결을 닫아 받는 쪽이 짧은 본문을 알아채게 한다. 받는 쪽이 중간에 끊으면(브라우저는 `preload="metadata"` 뒤 `bytes=0-` 연결을 흔히 끊는다) 쓰기 쪽 `OSError` 를 정상 종료로 받아 연결을 닫고 끝낸다. 상태줄이 이미 나갔으므로 `_do_get` 의 500 갈래로 보내지 않는다(`_stream_response` 와 같은 꼴). 헤더는 `MEDIA_FILE_HEADERS`(`nosniff`·`Content-Security-Policy: default-src 'none'; sandbox`·`inline`·`private, max-age=86400`)다. 경계는 `/file/<f>/img` 와 같다 — 그 이슈 소속 첨부 행이 있을 때만 서고(`console.file_media`, 디스크에 같은 번호 파일이 있어도 행이 없으면 404), 형식은 앞 64바이트의 `media_type` 이 가려 음성·영상이 아니면 404 다.

### chromium 은 H.264 mp4 를 못 튼다

Playwright 에 든 chromium 은 H.264 mp4 를 재생하지 않는다. 서버 길이나 화면이 틀린 것이 아니다. 그래서 라이브 측정은 mp4 를 `Range` 요청의 206 응답으로만 재고, 재생은 webm 시험 첨부로 잰다. mp4 의 제자리 재생은 아이폰 Safari 같은 실제 기기 확인이 맡는다. 길이 칸(「길이 모름」 → `m:ss`)이 바뀌는 것도 브라우저가 `loadedmetadata` 를 받아야 하므로 같은 제약을 받는다.

## `web/bake.js`

`web/bake.js` 는 지금 보이는 화면을 브라우저 안에서 JPEG 로 굽는다(이슈 #20110). 그림이 실제 화면과 다르게 나올 때, 화면에 새 꼴(떠 있는 판, 안쪽
스크롤, 새 입력칸)을 더할 때 읽는다. 외부 라이브러리는 쓰지 않는다. 동작의 까닭은 파일 머리와 줄마다 있고, 여기에는 고칠 때 어기기 쉬운 것만 적는다.

- **화면 읽기는 부른 줄에서 기다림 없이 끝난다.** 요소, 자리, 값, 스타일을 다 읽은 뒤에야 글꼴을 받고 그린다. 굽는 사이 목록이 새로 그려져도 누른
  순간의 화면이 나오고, 부른 쪽은 바로 다음 줄에서 화면을 바꿔도 된다(단추의 도는 아이콘이 그렇다). 읽기 사이에 기다림을 끼우지 않는다.
- **화면 밖 요소는 속을 비운 자리표다**(`data-bk-off`). 요소가 1만 개 넘는 목록도 보이는 만큼만 복제한다. 자리표에는 크기와 새어 나온 여백을 적는다.
- **보이는 상자는 높이를 못 박는다.** 그림 안의 레이아웃은 화면 배율이 1 이고 글줄 높이를 거칠게 반올림한다. 못 박지 않으면 행마다 조금씩 어긋나
  아래로 쌓인다. 화면의 배율(`devicePixelRatio`)로 키워 놓고 줄여 그리는 것(`zoom`)도 같은 까닭이다. Playwright 의 배율 흉내는 이 차이를 다 내지
  않아서 `--force-device-scale-factor` 로 띄운 크로미움에서도 잰다(`tests/test_bake_js.py` 의 `rows`, 라이브 하네스의 `scale`).
- **접힌 칸(`details`) 속 요소의 자리를 묻지 않는다.** 묻기만 해도 브라우저가 그 속을 새로 짠다. 행마다 접힌 메뉴가 있는 목록에서 굽는 시간의 3분의 1이
  그것이었다. 먼저 `checkVisibility()` 로 거른다.
- **입력칸의 값은 그림과 중간 글(SVG)에 없다.** 글을 치는 칸은 점 여섯으로 바꾸고, `value` 속성은 옮기지 않는다. 화면이 본문에 되울린 글은 가리지
  않는다. `masked` 는 화면에 보이고 값이 있던 칸의 수다.
- **다른 창(iframe)의 속은 담지 않는다.** 그 자리는 회색 바탕에 「이 칸은 그림에 안 담긴다」다. 한 창 여러 칸에서는 칸 문서가 스스로 굽는다.
- 빼는 요소는 `.markui`·`div.ss`·`.ss-view`·`.ss-toast`·`.hkpromo` 다. 화면 위에 새 안내 판을 띄우면서 그림에 안 나가야 하면 여기에 더한다.

## `web/screensend.js`

`web/screensend.js` 는 화면 보내기 창이다(이슈 #20110). 글과 자리의 정본은 판단표 `specs/2026-12-08-screen-send-20110-mockups/decisions.md` 다(못 보낸 까닭은
8절, 손맛 값은 10절).

- 보내는 글의 틀은 `bodyText` 하나다. 받는 쪽이 그 줄들을 글자로 맞춰 읽으므로(`issues.sent_screen`, 기술지원 지침 `prompts/field-support.md`) 틀을
  고치면 함께 고친다. 글머리 `[화면 보내기]` 는 `screensend.HEAD` 와 같은 글자다.
- 답을 못 받으면 저절로 다시 보내지 않는다. 이미 서버에 담긴 글(`S.kept`)은 새로 보내지 않고 그 글을 잇는다(`sessionchat/resend`, 첨부 올리기, 띄우기). 첨부를
  다시 올릴 때는 `once=1` 을 실어 이미 붙은 같은 이름이 두 번 붙지 않는다(`issue_file_view.handle_upload_json`).
- 쓰던 글과 고른 곳은 `sessionStorage` `wd-ss-draft` 에 탭 동안 남는다. 그림은 남기지 않는다. 한 창 여러 칸의 칸은 같은 `sessionStorage` 를 함께 쓰므로 이름에 칸
  번호가 붙는다(`wd-ss-draft:<칸>`). 셸이 칸을 닫거나 이 기기에서 끌 때 지운다(`web/desk.js` `forget`).
- 묻는 것이 둘이다. `hold()` 는 창이 열렸거나 찍는 중·보내는 중이라 지금 문서를 걷으면 안 된다는 뜻이고, `web/fresh.js`·`web/slot.js`·`web/mq.js` 의 타이머와
  `web/desk.js` 의 `writing`(덮기, 뒤로, 쉬게 하기)이 묻는다. 화면을 스스로 다시 읽는 새 타이머도 이것을 묻는다. `kept()` 는 칸을 닫으면 잃는 글이 있다는 뜻이고
  `web/desk.js` 의 `losing`(닫기 확인, 끄기 확인, 「쓰는 중」)만 묻는다. 남은 글을 `hold()` 에 넣으면 현황 칸이 말없이 멈춘다.
- 칸이 뒤에 있는 동안 답이 와도 초점을 옮기지 않는다(`focus`). 가려진 iframe 안의 `focus()` 도 앞 칸의 키 입력을 가져간다.
- 폰의 기록 칸 수는 열린 층 수(창, 보낼 곳 목록, 크게 보기)와 늘 같다. 뒤로 가기 한 번이 맨 위 층 하나를 닫는다.

## `screensend.py`

`screensend.py` 는 화면 보내기 창이 열릴 때 한 번 받는 보낼 곳 목록이다(이슈 #20110, 판단표 14·15·17~22). 보낼 곳이나 기본값의 규칙을
고칠 때 읽는다. 읽기만 한다.

- `fields` 는 태그 `기술지원`(`fieldstart.is_field`)이고 `done` 이 아니며 세션 id 가 하나 이상 풀리는 이슈다. 세션 id 는 이슈 화면의 세션
  대화와 같은 `sessionchat.issue_sids`·`live_sid` 로 푼다. 보내기(`_check_sid`)가 같은 함수로 재므로 여기서 고른 `sid` 를 보내기가
  거절하지 않는다. 그래서 등록부 행(`registry`)은 넘기지 않는다 — 보내기가 안 넘기기 때문이다. `sid` 는 산 세션, 없으면 가장 새 회차다.
- 대화 행(`issue_session_chat`)은 이슈 수와 무관하게 질의 셋으로 읽는다(마지막 시각, 10자 이상인 마지막 글, 글머리 달린 마지막 행 — 마지막 것은
  `fields` 가 정해진 뒤 그 이슈들만 본다).
  못 간 글(`failed`)과 거둔 글(`withdrawn`)은 셋 다 안 본다. 인용 길이는 글머리 `[화면 보내기]` 를 뗀 뒤 잰다.
- 기본값 ① 은 `fields` 에 든 이슈만 놓고 글머리 `[화면 보내기]` 달린 마지막 행을 고른다 — 세션을 못 풀어 목록 밖인 기술지원의
  더 새 기록이 앞선 유효한 기록을 가리지 않는다. 보통 이슈(「지금 보는 이슈」)나
  이미 닫힌 이슈에 보낸 글은 기억에 안 든다. ② 는 `config.SELF_REPO[0]` 저장소의 `fields` 가운데 마지막으로 보낸 때가 가장 새것
  (보낸 글이 없는 것도 자격은 있고 뒤에 선다)이다. ③ 은 `new`.
  키가 비면(관제소 저장소를 등록하지 않은 콘솔) ② 를 건너뛰고 ③ 도 `null` 이라 창이 「보낼 곳을 고른다」로 서고 주 단추가 꺼진다 — 새 이슈가 그
  콘솔의 제품 저장소에 서기 때문이다.
- `keeper` 는 관제소 담당자의 아이디다(팀 설정 `team.console_keeper` 의 사본 `team.srv.team.console_keeper`). 있으면 위 세 기본값 대신 늘
  `keeper` 다(판단 43). 서버는 담당자를 끄거나 지워도 설정을 비우지 않는다. 그래서 콘솔이 `team_person` 과 대조해 켜진 사람이 아니면 빈 글로
  본다. 정하지 않은 팀, 키가 없는 옛 서버, 합류 전이거나 떠난 콘솔, 담당자 자신의 콘솔도 빈 글이고 창은 위 규칙 그대로다. 다른 팀에 합류하면
  앞 팀의 설정 사본(`team.srv.*`)을 지운다(`teamsync.join`) — 떠난 팀의 사람이 담당자로 남지 않게.
- 담당자에게 보내기는 `POST /issues/new` 의 `to=keeper` 이고 `newissue._to_keeper` 가 맡는다. 받는 사람(`screensend.keeper`)과 팀 프로젝트
  (`screensend.PROJECT`, 키 `watchdog`)는 보내는 콘솔의 서버가 정하고 폼에서는 글과 그림만 읽는다. `launch`·`repo`·`to_claude` 가 실려 와도 안
  본다. 콘솔에 그 프로젝트가 팀 프로젝트로 없으면 400 이고 아무것도 안 만든다. 출처는 `tracker.SCREEN_SEND_SRC` 이고 이 창의 새
  이슈(`to=new`)도 같다.
- 받은 요청은 담당자가 누를 때만 시작한다(판단 47). 막는 자리가 둘이다. 보내는 쪽은 등록 기본값을 안 쓰고 처리 주체를 비운다. 처리 주체가
  「클로드」인 팀 이슈는 담당자의 콘솔이 저절로 띄운다(`tracker.launch_queue`). 스스로 이슈를 고르는 일은 두 콘솔에서 모두
  `tracker.by_hand_clause` 를 뺀다. 받은 요청(`tracker.received_clause`, 남이 화면 보내기로 나에게 맡긴, 세션이 한 번도 안 붙은 이슈)과, 내가
  보냈는데 아직 안 올라간 요청이다. 뒤의 것을 보낸 콘솔이 저절로 집으면 「클로드」가 함께 올라간다. 이슈 정리자(`steward`)와 분류
  제안(`issue_triage`)이 그렇고, 판 깨우기(`batch.wake_waiting_pans`)는 열려 있는 것 가운데 이 콘솔에서 예약을 건 것만 깨운다. 본문에 붙여 넣은 장부의
  날짜로 뜨지 않게 하려는 것이다. 진행인 것은 다른 사람이 일하다 넘긴 것이라 깨운다. 사람 손 없이 이슈를 골라 모델이나 세션에 넘기는 일을 새로 만들면 같은 조건을 건다.
- 담당자의 화면에서 받은 요청은 `flow.received` 하나가 정한다(판단 48·49). `tracker.received_clause` 에 걸린 열린 이슈 가운데 담당자가 아직 손대지
  않은 것이다. 띄우거나 닫거나 보류·보관·예약하거나 선행을 걸면 나간다. 보낸 사람이 본문에 붙여 온 장부는 예약도 닫을 차례도 아니다. 이슈
  목록의 차례별 보기는 「내 차례」에 「받은 요청 · <보낸 사람>」으로 세우고(목록 상한 밖이거나 사슬 뒤에 숨은 것도 제 행으로), 알림 화면은 그
  묶음을 접지 않는다. 「지금」 화면에는 안 선다. 상태별 보기와 이슈 상세 머리는 이 잣대를 안 쓰고 장부 글을 그대로 읽어(`reserve.of`) 붙여 온
  장부도 「예약」이라 부른다.
- 이슈 상세의 「<보낸 사람> 님이 보낸 화면」 카드(판단 50)는 `issues._sent_card` 다. 남이 화면 보내기로 보낸 이슈면 띄우거나 닫은
  뒤에도 선다. 나를 기다리는 요청(`tracker.received_clause` 이고 열림)만 요청 글을 쓰인 그대로 보인다. markdown 은 주석 줄을 감추는데 세션은 그 글을
  읽기 때문이다. 이때 창이 적은 줄은 글자까지 맞춰 걷고(`issues.sent_screen`) 그 값을 모두 사실 칸에 세운다. 값이 안 서는 줄은 걷지 않는다.
  그 밖의 이슈는 본문 전체가 보통 이슈와 똑같고 그 위에 그림과 사실 칸만 더한다. 이 콘솔에 세션이 있는지로 가르지 않는다. 세션 기록은 팀
  서버로 안 가서 다른 콘솔에서 띄운 이슈가 안 띄운 것으로 보인다. 주소는 링크가 아니다. 보낸 사람 콘솔의 주소라 담당자의 콘솔에서는 다른 것이
  열린다. 그림 이야기는 본문이나 첨부에 있을 때만 한다(창은 `그림:` 줄을 담당자에게 보낼 때만 적는다).
- 그 그림은 첨부에서 찾는다. 번호는 올라가며 바뀌어 이름으로 찾고, 없으면 첫 회차 전에 붙은 첫 그림이다. 팀원이 올린 첨부는 메타만 와 있어
  화면이 열 때 받는다(`issue_file_view.body` → `teampull.fetch_now`, 그림과 내려받기 라우트). 그림은 팀 서버를 10초까지만 기다린다(`IMG_WAIT`). 못 받으면 칸이
  「다시 가져오기」다. 늦게 온 첨부는 열어 둔 쪽에 저절로 안 서고 다시 열어야 보인다.
- 같은 요청은 제목·본문·출처가 다 같고 10분(`newissue.SAME_SEC`) 안에 내가 보낸 것이다. 첫 줄만 같으면 다른 요청이다.
- 답의 `team` 은 `sent`·`piclate`·`picrefused`·`queued`·`refused` 다. 저절로 가지 않을 것을 「닿으면 간다」고 말하지 않으려고 가른다. 서버가 4xx
  로 거절한 이슈는 `team_pending` 에 세우지 않고 팀 프로젝트에도 안 묶는다(`tracker.create` 의 `refused`). 묶으면 「팀으로 올리기」 카드가
  서고, 거기서 올린 이슈는 담당이 보낸 사람이 된다. 까닭은 이슈 로그(`newissue.NOT_SENT_HEAD`)에 남아 다시 누른 답도 같은 까닭을 준다.
  서버가 4xx 로 거절한 그림은 보낼 칸 줄이 곧바로 막히고(`teamsync.hold_refused`) `picrefused` 다. 이슈 로그에도
  한 줄 남겨 담당자가 그림이 안 온다는 것을 안다. 연결 토큰이나 콘솔의 판이 거절돼 못 보낸
  `queued` 는 먼저 고칠 것을 `why` 로 준다.
- `here` 는 산 세션이 있고 기술지원이 아닌 이슈일 때만이다(기술지원이면 `fields` 에 한 번만 나온다). 그래서 닫힌 기술지원 이슈의 화면에서는 그
  이슈가 목록 어디에도 안 선다(판단 19) — 세션이 아직 살아 있어도 그렇다.
- 새 이슈의 팀 판정(`new_team`)은 `teamsync.judge` 에 저장소 태그 `repo:<repo>` 만 넘겨 잰다.

## `talkmine.py`·`talkdrawer.py`

대화 면에서 내가 보낸 글을 다시 찾는 길(이슈 #20071)의 서버 두 모듈과 화면 두 모듈이다. 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「내 글 찾기」·「＋ 서랍 순서 바꾸기」가 정본이고, 여기는 고칠 때의 조심만 적는다.

- **「내 글」의 정의는 거둔 행을 뺀 전부다.** `talkmine._LIVE`(`issue_id=? AND state<>'withdrawn'`)는 수(`count`)와 판 표시(`version`)가 쓰는 조건이고, 항목(`items`)은 짝 맞추기에 거둔 행까지 읽어야 해서 같은 뜻을 파이썬에서 거른다(`c.get("state") != "withdrawn"`) — 정의를 바꾸면 두 곳을 같이 고친다. 터미널 글·발사 지시문은 `issue_session_chat` 에 없어 안 든다. 항목의 `key`(흐름 줄의 `data-k`)는 흐름이 그 글을 그리는 규칙(`talkflow.drawable`, 이력 줄 `talkview._hist_key`)을 그대로 따라 정한다 — 흐름 규칙을 바꾸면 `_keys` 도 같이 본다. 말풍선 그릴 줄이 없으면 이력 줄 열쇠로, 로그도 없으면 `m:<mid>` 그대로 둔다. `_keys` 는 세션(`?session=`)을 모른다 — 그 면은 같은 sid 실 글을 말풍선으로 그리기도 하니 JS(`lineOf`)가 열쇠로 못 찾으면 `m:<mid>` 로 한 번 더 찾는다.
- **판 표시는 `"수:MAX(id):MAX(updated)"`**(거둔 행 제외, 없으면 `"0::"`)이다. 글이 더해지거나 거둬지거나 상태가 바뀌면 달라진다. `GET talk/mine` 은 `talk/state` 처럼 패널 지평의 세션 목록 캐시를 먼저 쓰고(`peek_agents(PANEL_AGENTS_AGE)`) 기다리지 않는다.
- **`web/talkmine.js` 는 줄을 건드리지 않는다.** `.sc-log` 줄의 class·`data-k`·지문을 바꾸면 흐름의 줄 대조(`foldSync`)가 깨진다. 가리킴은 뿌리 안 `<style id="tk-minept">` 하나만 고쳐 칠한다. 새 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/mine` 으로 바꿔 지어(사외 길 접두가 그대로 붙는다) 글자로 콘솔 주소를 짓지 않는다. 쓰는 사건은 `tk:state` 와 `tk:frag`(`web/sessionchat.js` `paint()` 가 조각을 그릴 때마다 뿌리에 쏜다)이고, 앞 회차 받기는 `scApi.from`·`unfold`·`earlier` 를 쓴다. 상태는 메모리에만 두고 화면을 떠나면 끝난다.
- **서랍 칸은 늘 다 그린다.** 내 글이 0 이면 `_drawer_tiles` 가 「내 글 목록」·「마지막 내 글」에 `hidden` 을 단다 — 빼지 않는다. JS(`web/talkmine.js` `tiles()`)는 있는 칸을 숨기고 보일 수 있을 뿐 없는 칸을 세우지 못하니, 빼면 첫 글을 보낸 페이지(새로 읽지 않는다)에 두 칸이 안 선다. 순서 바꾸기(`web/talkdrawer.js`)는 숨은 칸을 차례에 넣지 않고(`visible()`), 저장할 때 숨은 아는 칸은 저장값의 바로 앞 이웃 뒤에 둔다(`toSaved` 의 셋째 인자 — 기본 차례 표 `data-dflt`).
- **차례 읽기는 관대하고 쓰기는 엄격하다.** 읽기가 모르는 열쇠를 남기는 까닭은 걷힌 칸·꺼진 플러그인 칸이 되살아날 때 제자리를 찾게 하려는 것이다. 서랍 그릇의 `data-order` 가 저장값 원본(모르는 열쇠 포함)을 싣고 JS 가 저장할 때 그 열쇠를 지킨다. `EDIT` 는 저장값에 넣지 않는다(그리는 쪽이 늘 끝에 붙인다). 저장 라우트는 이슈와 무관한 `POST /talk/drawer`(`console._post_talk_drawer`)이고 폼 `token`·`order` 를 받는다(`ui.base()` 접두가 붙은 `data-save`).
- **칸 열쇠 표는 서버에만 있다.** `talkview._drawer_tiles` 가 열쇠 → 칸 HTML 을 만들고 `web/talkdrawer.js` 는 `data-d` 만 읽는다. 새 칸은 `talkdrawer.TILES` 에 열쇠를 더하고 `_drawer_tiles` 에 그 칸을 그리면 기본 차례의 끝에 붙고, 저장값에 없어도 서 있다. 아이콘 이름은 `ui.icon("…")` 리터럴로 써야 `bin/regen-msr-subset` 의 걷기(`icon_scan`)가 본다(변수로 넘기면 폰트에서 빠진다 — `format_size` 가 그렇게 빠질 뻔했다).
- **칸 덧글 `.tk-dn` 은 칸마다 주인이 다르다.** 「받는 세션」의 「n회차」는 `web/sessionchat.js` 가, 「화면 켜 두기」의 상태는 `web/talkwake.js` 가 쓴다 — 고를 때 `[data-d=…]` 로 좁힌다(안 좁히면 조각을 받을 때마다 남의 덧글을 덮는다). 눌러도 서랍을 닫지 않을 칸에는 `data-dkeep` 을 단다.
- **시험.** `tests/test_talk_mine.py`·`tests/test_talk_drawer.py`(서버), `tests/test_talkmine_js.py`·`tests/test_talkdrawer_js.py`(node, `tests/test_sessionchat_js.py` 의 `_node`).

## `project_file.py`

`project_file.py` 는 프로젝트 첨부를 다룬다. 저장 위치나 삭제 동작을 볼 때 이 절을 읽는다.

저장 루트는 `~/.watchdog/project-files`(env `WATCHDOG_PROJECT_FILES_DIR`)로 이슈 첨부와 분리했다. 같은 루트를 쓰면 `<int>` 폴더 이름이 이슈 id 와 프로젝트 id 로 충돌한다. 연결 이슈의 발사 프롬프트(`issues._one_project_block`)에 curl 로 내려받는 절이 실린다. 첨부가 없는 프로젝트는 종전 문구와 바이트가 같다. 프로젝트를 지우면 행(tracker)과 파일(`delete_all_files`)을 함께 걷는다.

## `bin/issue-close`

`bin/issue-close` 는 세션이 마지막에 부르는 이슈 닫기 CLI 다. 닫을 때 120초 뒤 자기 세션을 정리하는 예약을 건다. 이 예약과 `--keep-session` 이 어떻게 맞물리는지 볼 때 이 절을 읽는다.

### `--keep-session` 과 살려 두기 표식

`--keep-session` 은 그 예약을 걸지 않고, 살려 두기 표식(`config.SWEEP_KEEP_DIR/<id8>`)까지 남긴다. 표식을 안 남기면 배치 자동 정리가 세션을 걷어 가므로, "정리를 아예 안 한다" 는 계약이 "20분쯤 살려 둔다" 로 조용히 약해진다.

### 표식을 읽는 두 곳 (이슈 #692)

표식을 읽는 자는 둘이다. 배치 자동 정리(`batch.sweep_finished`)와, 앞선 닫기가 이미 걸어 둔 120초 정지 예약이다. 예약은 `claude stop` 을 치기 직전에 같은 파일을 한 번 더 읽고, 표식이 있으면 그만둔다. 그 전에는 취소 경로가 아예 없었다. 그래서 예약을 건 뒤에 `--keep-session` 을 불러도(사용자가 말을 걸어 작업이 이어질 때) 세션이 2분 뒤 조용히 죽었다.

표식은 래치다. `--keep-session` 없이 다시 닫으면 예약을 걸기 직전에 표식을 걷어낸다. 걷는 자리는 그곳뿐이다. 대리 닫기나 시험 닫기 분기에서 지우면 남의 보호가 벗겨진다.

예약이 발화했는지 취소됐는지는 `config.STOP_LOG_PATH`(`~/.watchdog/issue-close-stop.log`)에 시각과 함께 남는다.

## `bin/issue-followup`

`bin/issue-followup` 은 잔여 작업을 후속으로 등록하는 CLI 다. 같은 이슈에 이어붙일지 새 이슈를 낼지, 대기 표식을 무엇으로 걸지 정할 때 이 절을 읽는다.

### 기본값은 이어붙이기 (이슈 #487)

이슈 본문에 합격선 구획이 있고 `--outside`·`--replace` 가 없으면, 새 번호를 따지 않고 같은 이슈에 다음 회차를 이어붙인다. 응답 첫 줄은 `continue #<id>` 이고, 잔여는 `[잔여] …` 로그로 쌓이며, 그 이슈는 닫지 않는다. 새 이슈는 `--outside "<왜 밖인지>"`(판 밖 별건) 또는 `--replace "<왜 갈아타는지>"`(재해석 재등록, 이슈 #1799)로만 생긴다. 값 없이 쓰면 usage 를 내고 끝난다.

기본값을 이렇게 뒤집은 이유는 틀렸을 때 싼 쪽을 기본으로 두기 위해서다. 이어붙이기를 잘못 고르면 이슈가 조금 커질 뿐이지만, 새 이슈를 잘못 고르면 번호가 영구히 흩어진다.

합격선 구획이 없으면 아래 종전 동작 그대로다. 단 `--wait-merge` 는 `batch.merge_waiters` 가 머지된 이슈에 이어진 이슈(자식, 또는 그 이슈를 확정 선행으로 건 후행)만 깨우므로 새 이슈를 안 만드는 이어붙이기와 맞물리지 않는다. 그래서 `--wait-merge` 를 주면 현행(새 이슈) 갈래로 떨어진다.

담당이 빈 팀 이슈는 자동으로 깨우지 않는다(「자동 일은 내 담당만」, #2294 판 C 3.9). 대신 조용히 빠지지도 않는다(이슈 #20113) — 머지와 push 깨우기가 `batch.UNASSIGNED_HOLD_WHY` 보류 줄을 그 이슈 로그에 남긴다. 머지는 머지한 PC 만 남기고, push 는 깨울 push 였을 때만 하루 한 번 남긴다. 담당은 만들 때 물려받는다. 부모가 있으면 `teamsync.inherit`, 부모 없이 `issue-new` 를 부른 세션이면 그 세션이 묶인(없으면 붙은) 팀 이슈의 담당(`issues._bound_assignee`), `issue-dispose 등록만` 은 발견처의 담당이다.

### 자동 이어발사

세션이 넘기면 서버가 다음 세션을 자동 발사한다 — 같은 이슈 다음 회차(합격선 안 이어달리기), 새 번호 후속(인계 후속), 판을 닫은 뒤 미리 등록된 다음 판, 세 길 모두다. 부모 발사분의 `auto_next` 는 보지 않는다(이슈 #1481 — 그 칸과 설정 `launch.auto_next` 는 걷었고 `issue_session.auto_next` 컬럼은 박제만 남는다). ctx_max 와 model 을 승계하고, 사슬 12단에서 멈추는 백스톱이 있다. 발사 폼 옵션(컨텍스트 상한 기본 70% 에 10% 단위, 폰 알림 notify)은 issue_session 에 박제된다. 예산과 인계 지침은 프롬프트 꼬리에 붙는다(`issues.followup_block`).

안 띄우는 경우는 보류·보관 이슈, `wait:merge`·`wait:push` 대기 판(그 이벤트가 띄운다), 폭주 백스톱, 프리플라이트 실패, 호출자 말고 다른 산 세션(`sessguard`), 조정 이슈·조각 갈래, 그리고 세션이 `issue-followup --no-launch` 로 넘긴 판이다. 마지막은 그 이슈에 `hold:no-launch`(`tracker.NO_LAUNCH_TAG`) 표식이 남아 어느 자동 길(닫기 뒤 다음 판·이어달리기·인계 후속·push·머지 재개·승인 대기열)도 띄우지 않는다. 사람 손이 방아쇠인 길(이슈 상세 띄우기, 결정 답 재개, 코드 코멘트 발사, 세션 목록 다시 띄우기, 판정 칸 「클로드」)은 지나가고, 뜨면 표식이 떨어진다(`_mark_doing`). 자식은 표식을 물려받지 않는다.

### 대기 표식 고르기

- `--wait-merge`(이슈 #262)는 후속이 부모 브랜치의 로컬 develop 머지만 전제할 때(코드 후속) 쓴다. `wait:merge` 태그가 달리고, 머지 워커가 머지를 마치면 재개한다.
- `--wait-push` 는 배치 push 뒤에야 확인할 수 있는 것(CI 결과)에만 쓴다. 코드 후속을 push 대기로 걸면 하루를 놀린다(#261 실측).
- 부모 머지가 이미 끝났고 대기 요청이 없으면 서버가 태그를 생략한다.

## `search.py`

`search.py` 는 관제소 통합검색이다. 갈래, 접두 문법, 점수 규칙을 바꾸거나 대화 갈래가 무엇을 찾는지 볼 때 이 절을 읽는다.

### 코드 갈래는 이미 있는 색인만 읽는다

코드 갈래는 이미 있는 것만 읽고 새로 만들지 않는다(spec 3.3). 본문은 latest-develop 워크트리 rg, 파일은 develop 의 `ls-tree`, 이름 갈래는 develop 의 조상인 가장 가까운 심볼 색인이다. 후보는 code-cache 스냅샷의 `.symbols` 와 색인기가 지은 `SEARCH_DIR/symbols/<sha>.symbols` 이고 같은 SHA 면 색인기 쪽을 쓴다(`search._snapshot_candidates`). 검색 경로가 색인기 모듈을 import 하지 않게 자리 이름은 `textindex.symbols_dir()`·`SYMBOLS_SUFFIX` 에 둔다. 조상인 색인이 없으면 `notice` 로 안내한다.

### 접두 문법

접두 문법은 `searchq.parse` 한 곳이 정한다. `find_all` 이 접두로 갈래를 좁히고, 안 도는 갈래는 부르지도 않는다.

| 접두 | 갈래 |
|---|---|
| `#` | 심볼, 타입 |
| `/` | 경로 |
| `@` | 화면 |
| `?` | 관제소 |
| `"…"` | 본문 정확 일치 |
| `파일:줄` | 그 파일의 그 줄 |
| `~` | 대화(아래 「지나간 일」) |

### 번호로 바로 가기와 주소

전체 탭에서 `#12` 꼴은 이슈 주소로 읽힌다. 그 이슈가 있으면 `jump` 가 먼저 가져가고, 없으면 평소 갈래 결과가 나온다(`console-screens.md` 의 「번호로 바로 가기」 절).

문서 전체 `/search` 가 302 로 보내는 것은 주소에 `tab` 이 없을 때뿐이다. 치는 동안의 주소는 `tab=all` 을 달고 있어서, 거기서 보내 버리면 새로고침과 뒤로 가기가 검색 화면을 떠나기 때문이다. 화면 안에서는 Enter 뒤에 조각의 `data-go` 로만 이동한다.

### 빈 질의, 타이핑, 진입점

- 빈 질의는 최근 항목을 보인다(`recent_items`). `code_recent` 표와, base 브랜치의 최근 커밋이 만진 파일을 쓴다(spec D7).
- 타이핑마다 `/search/hits` 조각을 받는다(`ui.CODE_JS`, `/code` 와 같은 계약).
- 진입은 탭이 아니라 모든 화면 머리의 돋보기다.

### 순위와 상한

관제소 갈래와 대화 1층의 순위는 본문 색인의 등급과 bm25 다(「본문 색인」 절, 정본은 `textindex.py` 머리말). 같은 등급 안에서는 bm25 라 그 낱말이 자주 나오는 문서가 위다. 행의 `score` 칸은 `5 - 등급` 이다(클수록 위). 질의가 숫자 한 덩어리면 그 번호의 이슈를 색인 키로 찾아 이슈 갈래 맨 앞에 둔다(`_id_hits`). 전체 탭은 갈래별 상한 `ALL_CAPS` 를 둔다(이름 5, 본문 8, 관제소 3, 대화 5). 단일 탭은 `TAB_CAP`(50)이다.

### 지나간 일 (이슈 #619)

이 판에서 탭이 8종이 됐다. 새 갈래는 `대화`(슬러그 `talk`, 접두 `~`)다. 리포트 갈래는 제목에 본문이 붙었다. 이슈 #1382 부터 리포트 본문은 본문 색인의 리포트 문서(요약과 diff)로 찾는다.

대화 갈래는 두 층이다.

1. 1층은 본문 색인의 대화 문서다(원천은 `talk` 발화 캐시). 발화 하나가 문서 하나이고, 같은 글은 한 문서로 묶여 가장 최근 세션 행에 한 번만 「같은 글 N개 세션」으로 실린다. 주입 표식이 선 글은 기본으로 뺀다.
2. 2층은 세션 제공자의 `search` 다. 지금은 mangru 플러그인의 `ai_sessions.search_sessions` 이고, FTS5 로 세션 제목, 요약, 미리보기, 도구 명령과 경로와 인자를 찾는다.

두 층은 서로를 대신하지 못한다. 「디버그」 범인을 잡은 단서는 발화가 아니라 Bash 명령 안에 있었다. 반대로 "그때 내가 뭐라고 했더라" 는 FTS 가 못 답한다.

- 같은 세션은 한 행으로 합친다.
- 발화 두 줄은 맞은 자리 둘레로 자른다. 앞에서부터 떼면 찾은 낱말이 화면 밖으로 나간다.
- 신선도는 두 줄로 갈라 적는다(`_talk_note`). 대화 색인은 관제소 색인기가, mangru 색인은 agmon 엔진이 쥐기 때문이다.
- 검색 경로는 캐시도 색인도 갱신하지 않는다. 기존 대화판부터 지켜 온 불변이고, 그물 `test_search_path_never_triggers_a_refresh` 가 검색 경로 파일 넷의 원문을 글자로 훑어 막는다([`console-screens.md`](console-screens.md) 「갱신은 검색 경로가 하지 않는다」).

## 본문 색인(`indexer.py`·`textindex.py`·`searchstream.py`)

통합검색 v2 1단계(이슈 #1382, 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md`, 계획 `plans/2026-10-30-search-v2-p1-1382.md`)가 세운 세 모듈이다. 쓰는 쪽(`indexer`)과 읽는 쪽(`textindex`), 흘려보내기(`searchstream`)로 갈린다. 화면 계약은 [`console-screens.md`](console-screens.md) 「통합검색 `/search`」에 있다.

### 자리와 수명

- 자리는 `config.SEARCH_DIR`(환경변수 `WATCHDOG_SEARCH_DIR`, 기본 `~/.watchdog/search`) 아래 `search.db`, `.lock`, `symbols/` 다.
- 색인은 원천에서 다시 지을 수 있는 파생물이다. 백업하지 않는다(`state_backup.sources()` 는 허용목록이라 적지 않은 것이 곧 제외다). 지우면 색인기가 다음 회차에 다시 짓는다. 스키마 판(`PRAGMA user_version`, `indexer.SCHEMA_VERSION`)이 다르면 색인기가 파일을 지우고 다시 짓는다.
- 문서 표 `doc` 에 글을 두고 FTS5 두 벌이 외부 내용으로 색인한다. `fts_word`(낱말, 접두 색인 2~6자)는 `doc` 의 세 칸을, `fts_tri`(trigram)는 세 칸을 줄바꿈으로 이은 뷰 `doc_tri` 의 한 열을 본다. 트리거 셋이 둘을 맞춘다. 문서를 고칠 때는 지우고 다시 넣는다. 그래서 rowid 가 「마지막으로 바뀐 순서」가 되고, 질의 쪽 상한 있는 본문 질의가 그것을 최근성으로 쓴다.
- rowid 는 세 무리로 따로 센다. 대화는 `textindex.TALK_ID_BASE`(2^40)부터, 문서 종류(`doc:*`, 이슈 #2203)는 `DOC_ID_BASE`(2^39)부터, 그 밖(관제소 종류)은 1부터다. 한 무리만 묻는 질의는 rowid 범위로 다른 무리를 건너뛴다. 관제소 종류만 묻는 질의는 대화(문서의 9할)와 문서를 건너뛴다. 작은 칸(`kind`·`injected`·`at` …)은 긴 글 세 칸보다 앞에 둔다. 질의가 후보마다 읽는 칸이 긴 글 뒤에 있으면 넘침 페이지 사슬을 끝까지 따라가기 때문이다(계획 결정 이력 30).
- 원천마다 끝까지 돌아야 `source_state.asof` 가 선다. 그 전의 갈래는 「짓는 중」이다. 한 원천의 실패는 `source_state.error` 에 남을 뿐 다른 원천을 막지 않는다. `python3 indexer.py stats` 가 종류별 문서 수, 주입 표식 수, 파일 크기, 원천 상태를 찍는다.

### 원천

| 원천 | 주기 | 문서 |
|---|---|---|
| `tracker` | 3초 | 이슈(제목 칸에 제목, 태그, 요청자), 결정 로그(`issue_log` 전수, 조각 `kind='idea'` 이슈의 로그는 뺀다), 프로젝트 |
| `reports` | 10초 | 리포트. 제목은 DB 의 리포트 제목, 요약은 `<div class="allbar">` 앞 평문, diff 는 그 뒤 평문의 앞 60,000자. 표지가 없으면 통째로 요약 |
| `docs` | 60초 | 관제소 문서(`docs_page.index_root()`, 기본 콘솔 옆 `docs/`). 문서마다 행 하나(키 `doc:<파일>`, 본문은 첫 문단, meta 에 절 목록)와 절마다 행 하나(`doc:<파일>#<절 주소>`, 절 가르기는 `docsections`). 종류는 목록표 `docs/index.toml` 의 묶음 키로 `doc:<묶음>` 이다. 파일 서명 `(mtime_ns, size, ino)` 가 그대로면 읽지 않고, 읽어도 글이 같으면 다시 쓰지 않는다(rowid 그대로). 목록표가 바뀌면 다 다시 본다. 어디서나 돈다(`indexer.py once` 포함) |
| `manual` | 60초, 콘솔 프로세스만 | EdgeSquare 매뉴얼 절(종류 `doc:manual`, 키 `doc:m:<글 해시>`). 문서 제공자의 선택 메서드 `search_sections` 로 받는다. 제공자가 없으면 건너뛰고 행을 건드리지 않는다. 제공자가 `partial` 이면 고치기만 하고 지우지 않는다 |
| `plugins` | 60초, 개인만 | 플러그인 파일 갈래(회의록, 메모). 종류는 `plugin:<갈래>`(`textindex.plugin_kind`), 키는 `m:<갈래>:<id>`. 목록이 실패한 갈래의 문서는 지우지 않는다 |
| `talk` | 30초, 개인만 | talk 캐시 파일의 늘어난 꼬리. 파일마다 오프셋과 「들인 데까지의」 앞 4KB 해시(`talk_ingest`)로 처음부터 다시 쓰였는지 가른다 |
| `symbols` | 15초 | 문서가 아니다. edge 저장소의 develop SHA 를 읽어, 그 SHA 의 색인이 없으면 `git archive` 에서 심볼 파일 종류(`indexer.SYMBOL_GLOBS`)만 `SEARCH_DIR` 안 임시 트리로 풀어 `SEARCH_DIR/symbols/<sha>.symbols` 로 짓는다. 지금 develop 과 바로 앞 것 둘만 남긴다. 저장소·워크트리에는 아무것도 쓰지 않는다. 워크트리 원천은 워크트리 갱신 타이머의 지연 때문에 머지 → 심볼 60초를 넘겨 바꿨다(계획 결정 이력 31) |

tracker 원천은 바뀐 행만 읽는다(이슈 #2142). tracker.db 의 트리거가 이슈·로그·프로젝트 쓰기마다 바뀜 일지 `search_journal` 에 한 줄씩 적고(`tracker.JOURNAL_SCHEMA`, 1000번째마다 2만 줄 앞을 잘라 낸다), 색인기는 `PRAGMA data_version` 이 바뀌었을 때 지난번 뒤 번호의 행만 다시 읽는다. 이슈 제목이나 `kind` 가 바뀌면 그 이슈의 로그도 함께 읽는다(라벨과 조각 가리기가 따라간다). `updated` 를 기준으로 삼지 않은 것은 태그, 본문, rank 를 고치는 쓰기 다수가 `updated` 를 올리지 않기 때문이다. 전수 비교로 돌아가는 때는 여섯이다. 원천 서명이 옛 꼴이거나 비었을 때, 일지 표가 없을 때(트리거를 깔기 전의 DB), 일지 끝 번호가 지난번보다 작을 때(DB 를 갈았다), 일지 앞이 잘려 지난번 뒤 번호가 빠졌을 때, tracker.db inode 가 바뀌었을 때, 마지막 전수에서 하루(`FULL_EVERY_SEC`)가 지났을 때다. 이어 갈 자리(일지 번호, 마지막 전수, inode)는 원천 서명 `dv:…|seq=…|full=…|ino=…` 에 든다. DB 에 든 값이라 `indexer.py once` 도 이어받는다.

쓰는 글은 모두 `indexer.clean_text` 를 지난다. NFKC(호환 자모 제외)와 base64·`data:` 걷기다. 공백 없는 120자 이상 토큰 전부를 빼지는 않는다. URL·CSS·코드 줄의 진짜 매치를 잃기 때문이다.

### 문서 종류(이슈 #2203)

관제소 문서와 EdgeSquare 매뉴얼은 종류 `doc:<묶음>` 으로 싣는다(설계 `specs/2026-11-10-console-docs-1611-design.md` 6절·10절, 계획 `plans/2026-12-01-console-docs-search-2203-plan.md`). 묶음은 관제소 문서면 목록표 `docs/index.toml` 의 키(guide·ops·canon·record, 목록표에 없는 문서는 unsorted)이고 매뉴얼은 `manual` 이다. 두 원천(`docs`·`manual`)의 행이 rowid 무리 하나(`DOC_ID_BASE` 부터)를 같이 쓰고, 묶음은 종류로 가른다. 핵심은 매뉴얼 경로와 브랜드 이름을 모른다. 매뉴얼 절은 문서 제공자의 선택 메서드(`plugin_registry.OPTIONAL_METHODS`, `provider_method("docs", "search_sections")`)로만 받는다.

- 검색은 문서 기여자 `searchstream._doc`(마감 30ms)가 한다. 묶음마다 따로 `textindex.search(kinds=(묶음 하나,), limit=LIMIT)` 를 불러 한 묶음이 다른 묶음의 후보를 밀어내지 않게 한다. 전체 탭에는 앞 `DOC_ALL_MAX`(5)행만 내고, 창이 이름 기여자의 문서 제목 행과 합쳐 다시 5줄로 자른다(`web/search.js` `DOC_ALL`).
- 문서 제목은 이름 색인에도 든다(`namesrc.doc_items`, 키 `doc:<파일>` 이 문서 행 키와 같아 창에서 한 행이 된다). 절 머리는 이름 색인에 싣지 않는다.
- 매뉴얼 행은 제공자가 있는 프로세스에서만 검색에 나온다(`textindex.manual_on`). 제공자 없이 돈 회차는 매뉴얼 행을 지우지 않는다.

실측(2026-12-01, `python3 tests/live/search_bench.py docs`, 라이브 tracker 사본과 매뉴얼 산출물). 문서 행은 매뉴얼 1,523, 정본 699, 운영 문서 135, 안내서 59, 감사 기록 44 였다. 빈 색인에서 tracker·리포트·문서·매뉴얼·이름을 처음 지은 시간은 79초이고 그 가운데 문서가 1.4초, 매뉴얼이 3.0초다. 「머지」「설치」「백업」「로그」 모두 전체 탭 위 15줄의 문서 행이 5줄이었고(창의 합친 상한 전에는 「설치」가 6줄), 문서 탭에서 묶음마다 받은 후보는 모두 min(맞음, 50) 이상이었다. 문서 기여자를 마감 없이 직접 부른 시간 p95 는 5.2~15.2ms, 흘려보낸 조각의 마감 비율은 0% 였다. 리뷰 반영 뒤 다시 쟀다(같은 날). 이번에는 조각에 실려 나간 행을 셌다. 문서 탭 조각의 50행은 묶음끼리 나눠 받는다(`searchstream._doc_share`). 매뉴얼은 1,378행으로 묶였다. 맞음이 있는 묶음은 모두 min(맞음, 고른 몫) 이상을 받았다(「머지」「로그」는 다섯 묶음이 10행씩). p95 는 6.4~11.9ms, 마감 비율은 0% 였다. 빈 색인을 처음 지은 직후에 부하 평균 15~23 에서 잰 첫 회차만 p95 가 15~38ms 였고, 그때는 마지막 묶음(감사 기록)을 묻기 전에 마감이 왔다(설계 10.3절).

### 주체와 타이머 백업

- 주체는 콘솔이 뜰 때 띄우는 데몬 스레드 `search-indexer`(`console._search_indexer` → `indexer.start_thread`)다. 1초 틱에 주기가 된 원천을 정한 순서대로 돈다. 첫 틱엔 모든 원천을 돈다.
- 백업은 `systemd/talk-index.service.in` 의 두 번째 `ExecStart` 인 `indexer.py once` 다. talk 캐시를 갱신한 바로 뒤에 색인을 한 번 맞춰, 콘솔이 내려가 있어도 색인이 10분 넘게 낡지 않는다.
- 둘은 `SEARCH_DIR/.lock` flock 하나로 갈린다. 못 잡은 쪽은 조용히 건넌다(1회 실행은 rc 0).
- `indexer.py once` 는 플러그인 원천을 돌지 않는다. `plugin_registry.SEARCH_SOURCES` 는 콘솔 프로세스에서만 차므로, 1회 실행이 그 원천을 돌면 빈 목록을 보고 회의록·메모 문서를 다 지운다. `--only plugins` 는 rc 2 로 거절한다. 매뉴얼(`manual`)과 이름 색인(`names`)도 같은 까닭으로 콘솔 프로세스에서만 돈다(`indexer.CONSOLE_ONLY`). `--only manual` 도 rc 2 다.
- 1회 실행의 종료 코드는 원천 하나라도 실패하면 1 이다. edge 저장소의 develop 을 못 읽는 머신에서는 심볼 원천이 늘 실패한다. 그래서 유닛은 이 줄을 `ExecStart=-…` 로 걸어 실패를 유닛 실패로 올리지 않는다. 원천 실패는 `indexer.py stats` 와 검색 화면 안내에 남는다. `talk-index.service` 의 failed 는 지금처럼 대화 캐시 갱신 실패 하나만 뜻한다.

### 대화 문서와 주입 표식

대화의 색인 단위는 캐시 한 줄(발화 하나)이다. 키는 `t:<걷은 글의 sha1>` 이라 같은 글은 문서 하나다. 세션별 등장은 `talk_occ(hash, rel, sid, parent, role, at)` 에 두고, 문서의 `meta` 와 `at` 은 가장 최근 등장이다. `copies` 는 등장한 캐시 파일 수다.

주입 표식(`indexer.talk_injected`)은 user·sub-user 로만 나온 글에 선다. 걷은 글 1,500자 초과, `INJECTED_HEADS` 머리말, `copies` 3 이상 셋 중 하나다. 한 번이라도 assistant 로 나온 글은 주입이 아니다. `<command-name>` 래퍼가 든 글은 세 규칙 모두에서 뺀다. `/clear` 같은 명령은 여러 세션에 같은 글로 나오는 것이 정상이기 때문이다.

### 질의(`textindex`)

- 연결은 `mode=ro` + `query_only` 이고 스레드마다 하나다. 파일이 없으면 만들지 않고 `missing` 을 낸다. 색인기가 파일을 다시 지어 inode 가 바뀌면 다시 연다.
- 매칭, 등급, 상한의 정본은 `textindex.py` 머리말이다. 요약은 [`console-screens.md`](console-screens.md) 「매칭과 점수」에 있다.
- `kinds` 는 부르는 쪽이 고른다(`textindex.console_kinds()`).
- `deadline` 은 `time.monotonic()` 기준 절대 시각이고 `cancel` 은 `threading.Event` 꼴이다. 끊긴 질의는 그때까지 받은 행을 등급에 반영해 내고 `cut` 을 세운다.

### 흘려보내기(`searchstream`)

- 기여자는 `Contributor(name, deadline_ms, personal_only, fn)` 이고 `fn(ctx)` 는 `(행 목록, asof, error)` 를 낸다. 기여자마다 자기 스레드에서 `contextvars.copy_context()` 로 취소 표식을 물려받는다.
- 행은 기여자마다 `LIMIT`(50)에서 자른다. 조각 한 줄을 짓는 `_line` 한 곳에서 자르므로, 마감 뒤 부르는 쪽이 대신 내는 `ctx.partial` 도 넘지 않는다.
- 표식을 못 보는 기여자(세션 제공자 검색, 번호 조회, 파일 목록)는 마감 뒤 `GRACE_MS` 에 부르는 쪽이 `ctx.partial` 로 조각을 대신 낸다. 그래서 가장 늦은 code 도 280ms 안에 끝난다.
- 검색 경로다. 색인·스냅샷·심볼을 짓거나 갱신을 부르지 않는다(그물 `tests/test_search_stream.py::test_stream_does_not_build_anything` 와 `tests/test_talk.py` 의 글자 그물).

## `talklist.py`

대화 목록(조각 `/sessions/talk` — 대화 면 펼침 판과 폰 메뉴 시트 「이어 가는 대화」)이 쓰는 행을 짓는다. 이슈 하나가 한 행이고 행을 누르면 그 이슈의 대화 면으로 간다.

### 모집단

판정 창(세션 목록의 「더 보기」와 같은 14일 하나 — `_assembled(True, …)`) 안의 이슈와, 대화 기록 파일이 아직 남은 이슈를 합친다. 「남았나」는 `transcript.sid_names()` 가
`projects/*/<sid>.jsonl` 이름을 훑어 낸 집합에 그 이슈의 세션 `claude_sid` 가 하나라도 드는지로 본다. 날짜로 자르지 않는 까닭은
30~90일 전의 기록이 남은 이슈가 날짜 칼에 빠지기 때문이다(판단 80). 세션은 있었는데 기록이 지워진 이슈는 싣지 않고 `rows` 의 둘째 값으로
수만 센다. 그 이슈를 거르기 칸에 쳤을 때의 빈 상태 글감은 `gone` 이 준다. 판정이 없는 행(14일 밖)은 `ended` 다.

### 행의 재료

- 마지막 움직임은 세 표 가운데 가장 늦은 시각이다 — 세션 시작(`issue_session.created`), 종료·리포트 이벤트(`session_event` 의 `close`·`report`), 관제소에서 보낸 글(`issue_session_chat.created`). 세 표 모두 서버 지역시각 `YYYY-MM-DDTHH:MM:SS` 한 꼴이라(2026-12-04 운영 DB 실측) 글자만 바꾼다.
- `sid8` 은 `claude_sid` 가 빈 값이 아닌 가장 나중 세션의 앞 여덟 자다(그 뒤에 sid 없는 옛 tmux 회차가 와도 앞 세션의 것을 둔다). 세션마다 sid 가 비어 있으면(옛 tmux 회차만 있는 이슈) `sid8` 이 비고 `href` 가 `#s-` 를 붙이지 않는다.
- `bg`(`TalkRow` 맨 끝 칸, 기본 "")는 **가장 나중 세션**의 `issue_session.bg_id` 다. 행의 터미널 행동(`data-tl-term`)이 쓰던 칸이다 — 웹 터미널 단추는 걷었다(#2395, ttyd-term 은 11-14 부터 꺼져 있고 다시 켜지 않는다).
- 이슈가 판정 묶음 둘에 걸치면(`verdicts_of`) `GROUP_HEAD` 순서가 앞선 쪽이다 — 사람이 움직일 일이 먼저다.

### 거르기

`#2348`·`2348`·` 2348 ` 은 같다. 숫자면 번호 앞부분 일치이거나 제목 포함, 아니면 제목 부분 일치(대소문자 무시)다. 파이썬에서 거르고
SQL `LIKE` 를 거치지 않아 `%`·`_` 는 글자 그대로다.

### 실측

운영 DB(2026-12-04): 행 766개를 모으는 데 18ms, 기록 이름 2,171개를 훑는 데 52ms(`sid_names` 가 60초 기억하는 까닭).


## `talk.py`

`talk.py` 는 지난 대화 발화의 파생 캐시를 만든다. 캐시가 무엇을 버리고 남기는지, 경로와 증분 상태가 어떻게 생겼는지 볼 때 이 절을 읽는다.

### 왜 발화만 뽑나

원본 전사를 그대로 rg 하면 쓸 수 없다. `합격선` 한 낱말이 전사 2,449 파일에 걸리고, 그 대부분이 매 세션 주입되는 시스템 리마인더 사본이다. 캐시를 거치면 걸리는 파일이 2,449 → 479 로 준다. 2026-09-16 라이브 빌드에서 잰 값이고, 이 절의 수치는 전부 그 한 번의 값이다.

### 버리는 것과 남기는 것

버리는 것은 아래와 같다.

- `tool_result`, 최상위 `toolUseResult`, `thinking`, `tool_use`
- `<system-reminder>` 구획
- 스킬 본문 주입(`Base directory for this skill:` 로 시작하는 블록). 스킬 본문은 태그가 아니라 평범한 text 블록이라 리마인더 그물에 걸리지 않는다. A/B 로 재니 캐시 바이트의 21.1%(67.7MB → 53.4MB, 발화 줄 51,188 → 50,319)였다. 같은 잡음이 채널만 바꿔 들어온 꼴이다.

남기는 것은 아래와 같다.

- `<local-command-stdout>` 은 버리지 않는다. 표본 60파일에서 캐시의 0.0%(1,038KB 중 0.4KB)라 규칙을 한 줄 더 둘 값이 없다.
- `<command-name>` 래퍼는 신호라서 남긴다.

### 함정

- `subagents/` 는 한 겹이 아니다. 워크플로가 띄운 서브에이전트는 `subagents/workflows/<wf_…>/` 밑에 산다(캐시 2,480 파일 중 80). 한 겹만 받으면 그만큼이 조용히 빠진다. 빠진 것은 세어지지 않아 아무도 모른다.
- 부모 세션 id 는 캐시 경로에 담는다. 부모 id 는 전사 경로에만 있고 FTS 에는 없다. 안 담아 두면 "누가 시킨 일인지" 가 영영 안 보인다.
- 증분 상태는 캐시 옆 `.scan.db` 에 있다(`tracker.db` 가 아니다). 캐시만 지우고 상태가 남으면 "전부 최신" 이라 우기며 영영 빈 캐시로 남는다. 그 사고를 테스트로 박았다.
- 캐시는 백업 대상이 아니다(파생물). 백업 제외는 `state_backup.sources()` 가 허용목록이라, 거기 적지 않는 것이 곧 제외다. 지워지면 timer 가 다시 만든다.
- 본문 색인기는 캐시를 읽기만 한다. 캐시의 생산자는 talk timer 하나로 남는다(이슈 #1382 결정 1). 전사 3.9GB 훑기를 콘솔 프로세스 밖에 두려는 것이다. 캐시 한 줄 파서는 `talk.parse_line` 이고 색인기가 쓴다.

### 실측 (2026-09-16)

첫 회차는 20.6초, 증분은 0.1초 걸렸다. 그때 캐시를 rg 로 훑던 검색은 `합격선` 이 0.05초, `머지 큐` 가 0.06초였다. 이슈 #1382 부터 검색은 캐시를 rg 로 훑지 않고 본문 색인을 읽는다.

## `symbols.py`

`symbols.py` 는 스냅샷 심볼 색인이다. 색인 실패 처리, 조회 순위, 상속 추적을 볼 때 이 절을 읽는다.

짓는 자리는 둘이다. code-cache 스냅샷 안(`codecache.snapshot`)과, 본문 색인기가 develop 의 `git archive` 임시 트리에서 `SEARCH_DIR/symbols/<sha>.symbols` 로 짓는 자리다(이슈 #1382, `build(root, out=…)` 로 `SEARCH_DIR` 안 임시 파일에 지은 뒤 `os.replace`). 검색 경로는 어느 쪽도 짓지 않는다.

### 실패 처리와 읽기

- rg 가 실패하면 `SymbolsError` 로 스냅샷 자체를 실패시킨다(spec D1). 빈 레인으로 삼키면 반쪽 색인이 멀쩡한 파일로 남는다.
- 읽기는 `load()` 와 `Index.find()` 3단이다. 순위는 접두 > CamelCase 약어 > 부분수열이고, 단 번호가 순위를 지배한다(spec D3). `/code` 아웃라인은 `Index.of_path()` 로 읽는다.
- 화면(WebSquare XML) 파일은 `X` 종류로 실린다(실측 672).

### 상속 레인 `E` 와 판 표지 (이슈 #749)

Java 선언 줄의 `extends`, `implements` 뒤 이름을 `(부모, "E", 경로, 줄)` 로 같은 파일에 싣는다. 자식은 적지 않는다. 같은 파일에서 그 줄 이하의 가장 가까운 T 행이 자식이다.

- `load()` 가 `E` 를 `Index.inherit` 로 떼므로 `rows`, `find`, `of_path` 에는 서지 않는다. 검색 심볼 갈래, 아웃라인, 정의 카드는 그대로다.
- 색인 첫 줄은 판 표지 `MARK` 다. 줄 칸이 숫자가 아니어서 옛 `load` 는 이 줄을 건너뛴다.
- 표지가 없는 옛 색인은 추적이 처음 읽을 때 `ensure()` 가 다시 짓는다. 스냅샷 밖 형제 임시 파일에 지은 뒤 `os.replace` 로 바꾼다.
- 추적 조회 함수는 `exact`, `types_in`, `decl_at`, `children`, `parents` 다.

## `batch.py`

`batch.py` 는 배치 골격이다. 유닛 하나(`batch.timer`)가 잡과 스케줄을 읽어 due 잡의 세션을 띄우고, 같은 tick 에 재개, 결정, 정리 같은 일을 편승시킨다. 잡을 추가하거나 스케줄 동작을 바꾸거나, 배치가 띄운 세션이 왜 떴는지 또는 왜 안 떴는지 따질 때 이 절을 읽는다.

### 코드와 화면의 소유권

무엇을 띄우느냐는 코드가 정하고, 언제 몇 번 도느냐는 화면이 정한다.

- 코드 쪽은 `CATALOG` 다. 항목은 action 과 payload 뿐이다. 임의 프롬프트를 등록하는 경로는 여전히 열려 있지 않다(공리 2 경계).
- 화면 쪽은 잡 추가, 이름변경, 삭제, 스케줄 편집이다. 전부 배포 없이 화면에서 끝난다.
- 카탈로그 항목을 늘리는 것만 코드 수정과 배포가 필요하다.

### 소진 슬롯과 한 tick 한 발사

소진 슬롯(`last_run`)은 스케줄이 든다. 잡 한 행에 소진 슬롯을 뒀던 옛 모델에서는 09:00 tick 의 소진 문자열이 18:00 몫의 자리까지 차지해 저녁 잡이 영영 뜨지 않았다. 08-21 에 실측한 사고이고, 스케줄을 잡에서 떼어 낸 이슈(#146)의 발단이다.

한 잡은 한 tick 에 한 번만 뜬다(D8, `_fire`). `due_scheds` 가 due 스케줄을 시각 오름차순으로 모으고, 가장 늦은 것만 `_launch` 한다. 나머지는 `건너뜀 — <시각> 스케줄에 흡수` 로 기록하고 슬롯만 소진한다(`batch_mark_run(..., touch_status=False)`). 이때 `last_status` 는 건드리지 않는다.

`catalog_key` 가 `CATALOG` 에 없는 잡은 `run_due` 필터에서 빠지고, 화면의 타일 꼬리에 `자동 발사 안 함`(`_tail_html`)이 선다. 예외는 저장소 작업 행이다(아래 「저장소 작업」). `catalog_key` 가 비어도 주기 행은 `run_due` 가 쏜다. 그래서 저장소 작업 행에는 이 글이 붙지 않는다(이슈 #20121).

### payload 는 시각을 들지 않는다

발사 직전에 `_prefix_line(sched)` 이 "관제소 배치가 <요일라벨> <시각> 에 띄운 세션이다" 를 첫 줄로 얹는다. 수동 실행(`run_one`)은 다른 문구(`_manual_prefix_line`)를 써서 스케줄을 사칭하지 않는다.

이렇게 나눈 덕에 아침과 저녁 두 벌로 복제됐던 push 잡(`edge-push-am`/`-pm`)이 스케줄 2개(09:00, 18:00)를 든 잡 하나(`edge-push`)로 합쳐졌다. 이관은 `tracker.batch_migrate_v2` 가 v1→v2 로 멱등하게 했다. 라이브 DB 에 옮길 행이 0 이 되어 이슈 #1051 에 그 함수와 표를 지웠다(결정 1049.10).

### 저장은 세션을 띄우지 않는다

스케줄 편집(`_carry_today`), 새 잡(`handle_new`), 기존 잡에 새 스케줄 추가(`handle_schedules`)는 모두 오늘 몫을 `is_due` 로 다시 판정해 소진만 하고 발사는 하지 않는다. 갈래는 둘이다.

1. 이미 소진한 슬롯을 새 시각으로 옮기는 경우. 슬롯 이름이 갈려 `is_due` 가 되살아나므로 새 슬롯도 미리 소진한다.
2. 새 일정으로 보면 이미 지난 시각인 경우. 저장 직후 다음 tick 이 띄우지 않게 미리 소진한다.

판정은 `is_due` 를 그대로 되쓴다. 조건을 손으로 다시 적으면 둘이 갈린다.

지금 실행과 잡 삭제는 확인 1단(`_confirm_page`)을 거친다. 켜고 끄기는 펼친 칸의 스위치다. 「끄기」와 「지금 실행」 단추가 옆에 나란하면 잘못 누르기 쉬워서다.

### 화면 상태 판정(이슈 #2310 판 2)

`job_state(job, scheds, runs, fail, now, after, repo)` 가 잡 하나를 지금도 실패·놓침·회복·켜짐·꺼짐으로 가르는 순수 함수다. 예정 시각은 `prev_slot`(`next_run` 의 거울)이, 7일 실패 집계는 `tracker.batch_recent_failures` 가, 저장소가 꺼졌거나 탈 났는지는 `_repo_fact`(저장소마다 한 번)가 낸다. 놓침은 실행기가 슬롯을 잡은 시각과 사람이 저장한 시각을 가려야 해서, 스케줄 저장은 `tracker.batch_job_touch` 로 잡 행도 민다. 규칙과 까닭은 `console-screens.md` 「배치 `/batch`」의 「화면 차례와 상태」가 정본이다.

화면은 실행기가 남긴 글자로 「성공」과 「시작함」·「안 띄움」을 가른다. 그래서 저장소 작업의 두 글자(`REPO_SPAWNED`, `REPO_DELAYED`)는 쓰는 쪽(`_launch_repo`, `run_repo_job`)과 읽는 쪽(`_run_word`)이 같은 상수를 쓴다.

### 폐기된 이름과 남은 컬럼

`SEED`/`SEED_KEYS`/`ensure_seed`/`batch_job_upsert`/`dow_override`/`at_override`/`eff_dow()`/`eff_at()` 는 전부 잡 단위 시절의 계약이고, 지금은 존재하지 않는다.

`batch_job` 의 옛 칸(`dow`/`at`/`last_run`/`dow_override`/`at_override`)은 컬럼째 남아 있다. SQLite 에서 컬럼 삭제는 표 재작성이라 되돌릴 수 없어서 지우지 않았다. 죽은 칸을 다시 읽으면 화면이 말하는 시각과 실제로 도는 시각이 갈린다. 그래서 `tests/test_batch_eff_net.py` 가 소스를 스캔해 막는다(AST 함수 스캔과 원시 SQL `SELECT` 열 검사).

- 예외는 없다. 값을 스케줄로 옮기던 `tracker.batch_migrate_v2` 가 유일한 예외였는데, 이슈 #1051 에 지워 허용목록이 비었다.
- `batch_job`/`batch_schedule` 두 표를 아는 모듈도 `batch.py`/`tracker.py` 둘로 그물이 고정한다.

### 카탈로그 시드는 평생 한 번

`ensure_catalog_seed` 는 시드 마커(`batch.seeded`)가 먼저 막는다. 마커가 없어도 잡이 하나라도 있으면 마커만 세우고 물러난다. 실제로 심는 일은 하지 않고 `ensure_catalog_jobs` 에 맡긴다. 심는 코드가 둘이면 반드시 갈리기 때문이다.

그래서 카탈로그 시드는 평생 딱 한 번만 서고, 그 뒤로는 절대 덮이지 않는다. 옛 `ensure_seed` 가 배포마다 다시 써서 override 칸을 낳았던 것과 정반대다.

### 나중에 들어온 카탈로그 항목 등록 (이슈 #164)

시드 마커가 선 뒤에 코드로 들어온 카탈로그 항목은 `ensure_catalog_jobs` 가 세운다. 시드 마커는 "한 번이라도 심었나" 하나만 말한다. 그것만 보면 CATALOG 줄을 더하고 배포해도 화면에 잡이 생기지 않아 아무것도 안 도는 조용한 미실행이 된다.

요점은 마커를 키마다 두는 것이다(`batch.registered.<키>`). 자리는 시드 마커와 같은 `setting` 표다. 새 표를 만들면 "그 표를 아는 모듈은 둘뿐" 이라는 불변식을 다시 증명해야 한다.

- 한 번 심은 뒤 사람이 잡을 지워도 그 키의 마커는 서 있으므로 다시 심지 않는다. "지운 잡은 안 돌아온다" 는 규칙을 키 단위로 잇는 것이다. "그 키의 잡이 있나" 로 판정하면 삭제가 곧 재설치가 된다.
- 이미 그 키의 잡이 있으면 손대지 않고 마커만 세운다. 심으면 같은 카탈로그 키의 잡이 둘이 되고, 잡이 둘이면 D8 을 지켜도 세션이 둘 뜬다.
- 심은 직후 오늘 몫을 미리 소진할지는 `handle_new` 와 같은 `is_due` 를 그대로 되쓴다. 등록이 곧 발사가 되면 배포가 세션을 낳는다.
- 부르는 자리는 `run_due`, `render_page` 이고 `ensure_catalog_seed` 와 나란히 부른다. 신규 설치에서 심는 일도 이 함수에 맡겼다(심는 코드가 둘이면 반드시 갈린다).
- 이 경로로 처음 들어온 것은 야간 풀테스트 넷이었다. 그 트랙과 매뉴얼 낡음 트랙은 143 으로 옮겨 #742 에서 카탈로그째 걷었다(아래 「143 으로 옮긴 두 트랙」).
- 등록할 때의 슬롯 소진은 INSERT 한 벌 안에서 끝난다(W7). 넣고 나서 따로 소진하면, 두 커밋 사이 틈에 든 tick 이 `last_run IS NULL` 을 보고 CAS 까지 통과해 정확히 그 발사를 한다.
- `run_due` 의 등록 호출은 `except` 로 감싼다. 쓰기라 실패할 수 있고, 통째로 죽으면 이미 선 잡의 발사와 tick 편승 10종까지 함께 사라진다(`render_page` 와 대칭).

### 저장소 작업 (이슈 #1155)

등록 저장소 선언(`origin/<base>` 커밋본)의 `[[jobs]]`·`[[on.merge]]`·`[[on.push]]` 가 `repo.<저장소>.<작업>` 행이 된다(하위 설계 3 의 8절). 행에는 키·트리거(`batch_job.trigger` 가 `schedule`·`merge`·`push`)·저장소(`batch_job.repo_key`)·켜기만 있다. 무엇을 돌릴지는 선언이 들고, 발사 때마다 선언에서 작업을 다시 찾는다. 선언 해석과 명령 실행은 표를 모르는 `repo_jobs.py` 가 한다.

- 동기화는 `run_due` 첫머리의 `sync_repo_jobs` 다. 켜진 등록 저장소마다 탐침한 뒤 행을 맞춘다. 새로 생긴 작업은 꺼진 채 행을 만들고, 선언에서 사라진 작업의 켜진 행은 끈다. 행은 지우지 않는다(R3). 켜는 것은 사람이다. 선언을 못 쓰는 저장소의 행은 건드리지 않는다.
- 주기 작업의 스케줄은 행을 만들 때 선언 `when` 으로 한 번 심는다. 오늘 몫 소진은 `ensure_catalog_jobs` 와 같은 `is_due`/`slot_of` 판정이다. 그 뒤 스케줄은 화면 소유라 선언 `when` 이 바뀌어도 덮지 않는다. 트리거는 선언 소유라, 작업이 절을 옮기면 동기화가 행의 트리거를 바로잡는다.
- `run_due` 는 카탈로그 잡과 함께 저장소 주기 행을 쏜다. 저장소가 켜진 등록이 아니거나 선언을 못 쓰면(`repos.manifest` 가 None) 그 저장소 행은 그 tick 에 쏘지 않는다(`_repo_rows_firable`). 쏘면 거절과 슬롯 되돌림이 자정까지 10분마다 되풀이되는데, 사람이 손대기 전엔 성공할 수 없는 거절이다. 선언 오류는 등록 화면의 막힘이 이미 드러낸다(R6).
- 발사(`_launch_repo`)는 동작마다 갈린다. `command` 는 tick 안에서 돌리지 않고 `systemd-run --user --collect` 분리 유닛(`batch.py --repo-job`, `RuntimeMaxSec` 은 제한 시간 + 120초)으로 띄운다. 꼴은 `merge_queue.spawn_worker` 와 같다. `session` 은 카탈로그 session 과 같은 길이되 cwd 가 그 저장소 경로다. `plugin` 은 그 플러그인이 등록한 카탈로그 항목으로 `_launch` 를 다시 부르고, 항목이 없거나 다른 플러그인 것이면 거절한다.
- 분리 유닛의 진입점 `run_repo_job` 은 작업이 `lock = true` 면 그 작업 저장소의 개인 락(`merge_worker.acquire_lock(repo_key)`, 그 저장소 머지 워커와 같은 flock)을 한 번 잡아 본다. 락은 저장소마다라(이슈 #1538) 다른 저장소의 머지는 이 작업을 미루지 않는다. 못 잡으면 돌지 않고 미룬다. 주기 작업은 선점한 슬롯을 앞 값으로 되돌리고, push 뒤 작업은 대기를 지금 시각으로 되살린다. 결과는 `batch_run` 한 줄이고 실패면 폰으로 알린다. 머지 뒤 작업(`detach = true`, 이슈 #2380)은 저장소 머지 락이 아니라 작업 실행 락(`repo-job.<행 id>.lock`)을 도는 내내 쥐고, 못 잡으면 대기를 되살려 미룬다. 실패는 「배치 실패」 대신 「머지 훅 실패」 한 건과 묶인 이슈(`--issues`)마다 로그 한 줄이다(「`merge_worker.py`」의 「머지 뒤 작업 `on.merge`」).
- push 감지는 tick 의 `scan_pushes` 가 저장소마다 한다. `config.MERGE_REPOS` 의 저장소마다 `origin/<base>` 끝을 재서 앞 끝(표 `repo_push`)과 다르면, 먼저 그 저장소의 켜진 push 뒤 작업에 대기(`hook_due = now + after`, `hook_tip`)를 세우고 그다음 `resume_on_push` 로 그 저장소의 `wait:push` 이슈를 깨운다. 같은 지연 안의 push 여럿은 마지막 끝으로 한 번 돈다. `after` 는 선언 값 → `plugin` 동작이면 카탈로그 항목의 값 → 0 이다. 기한이 지난 대기는 다음 tick 의 `run_due` 가 띄운다(`_push_hooks_due`·`_fire_push_hook`).
- 머지 뒤 작업은 tick 이 아니라 머지 워커가 부른다(`run_merge_hooks`, 「`merge_worker.py`」의 「머지 뒤 작업 `on.merge`」). tick 은 락 밖 머지 훅(`detach = true`)의 남은 대기만 줍는다(`_merge_hooks_due`·`_fire_merge_hook`).

### push 재개와 결정 다섯 (이슈 #107, #404)

`resume_on_push` 는 저장소의 `origin/<base>` 끝이 바뀐 것을 감지해, 그 저장소에 속한(`repos.repo_key_for`) `wait:push` 태그가 달린 열린 이슈를 자동 발사하고 태그를 뗀다. 저장소마다 부르는 쪽은 `scan_pushes` 다(이슈 #1155, 앞 끝은 표 `repo_push` 의 저장소 키별 행). 한 번에 상한 3 이고, 첫 가동은 기준선만 잡는다.

여기에 결정을 다루는 편승 다섯이 더해진다.

| 함수 | 하는 일 |
|---|---|
| `wake_quiet_decisions` | 조용시간에 막혀 `notified_at` 이 빈 열린 결정을 다시 밀고, 실제로 도달했을 때만 그 값을 박는다. dedup 키에 날짜를 넣어 하루 한 번은 반드시 재시도한다. |
| `warn_decision_defaults` | 기본값 확정 15분 전에 한 번 예고한다. `session_event(decision_warn)` 로 중복을 막는다. |
| `apply_decision_defaults` | `notified_at` 로부터 1h 지난 결정을 `decisions.confirm_default` 로 기본값 확정한다. R19 경합을 막는 조건부 UPDATE 다. |
| `settle_closed_issue_decisions` | 이슈 #570. 앞 셋이 건너뛰는, 닫혔거나 지워진 이슈의 열린 결정을 정리한다. 알림이 간 결정은 1h 뒤 확정하되 확정할 답이 없으면 만료한다. 알림이 한 번도 안 간 결정은 등록 시각과 마지막 되돌림 시각 중 늦은 쪽에서 1h 뒤 만료한다. |
| `hold_undecided_issues` | 이슈 #534. 숫자 기본값이 없는 결정이 기한을 넘기면 그 이슈의 자동 발사를 막고(사건 `decision_block`, 이슈 상태는 안 바꾼다), 막던 결정이 정리되면 푼다(`decision_unblock`). |

앞 셋은 이슈 #404 Task 10 에서 옛 4h 주기 무응답 재알림을 대체했다. 옛 것은 `session_event(decision_remind)` 로 중복을 막던 단일 함수였다. 조용시간에 막혀 최초 알림조차 못 간 결정은 `notified_at` 이 영영 박히지 않아 옛 재알림도 영원히 돌지 못했다(독립 리뷰 I1).

### 작업 중 사라진 회차 알림 `alert_cut_rounds`

`alert_cut_rounds`(이슈 #20112)는 세션이 작업 중에 사라져 멎은 이슈를 폰에 한 번 알린다. 판정은 화면과 같은 끊김 B3(`chain_state.kind_of`)이다. 잡 기록이 30분 멎어야 끊김이고 tick 이 10분마다라, 사라진 뒤 30~40분에 간다.

- 종류는 `launch_blocked` 다. 저절로 다시 뜨지 않아 사람이 띄워야 한다. 자동 재발사는 하지 않는다.
- 한 tick 에 여럿이면 알림 하나로 묶고 글에 이슈를 적는다. 2026-12-08 에는 일곱이 한꺼번에 사라졌다.
- 알린 회차는 잡 단위로 `session_event(round_cut)` 에 적어 다시 알리지 않는다. 같은 이슈의 다음 회차가 또 사라지면 다시 알린다.
- 조용시간에는 보내지도 적지도 않고, 끝난 뒤 첫 tick 이 보낸다.
- 사흘(`CUT_ALERT_DAYS`) 넘게 멎은 회차는 알리지 않는다. 매일 점검(`pan_check` 「l」)이 싣는다.
- 산 세션 목록을 못 읽은 tick 은 건너뛴다. 사람 보류, 닫힘, 보관, 다시 띄운 이슈와 예약·열린 머지·열린 결정이 있는 이슈도 알리지 않는다.

### 끝난 세션 자동 정리 `sweep_finished`

`sweep_finished`(2026-08-24)는 tick 편승 5번째로 붙은 끝난 세션 자동 정리다. 발사한 세션은 턴이 끝나도 프로세스로 남는다(실측 RSS 300~600MB). 정리 수단이 `/sessions` 버튼뿐이라 배치가 띄운 세션은 사람이 매번 손으로 닫아야 했다.

지키는 것은 하나다. 사람이 아직 안 본 세션을 죽이지 않는다. 판정은 네 겹이다.

1. 유예. `config.SWEEP_STATE_PATH` 에 `{id: 처음 done 으로 본 시각}` 을 박제하고, `SWEEP_GRACE_MIN`(15분)이 지난 것만 stop 한다. tick 수가 아니라 시각으로 잰다. 조회나 박제가 실패한 tick 이 끼거나 사람이 `batch.py <시각>` 을 손으로 더 돌려도 유예가 조용히 짧아지지 않게 하려는 것이다. 옛 '두 tick 연속 done' 판은 그 둘에 다 깨졌다(독립 리뷰 I1, I3).
2. attach 가드. `cc-<id8>` tmux 창구가 살아 있으면 죽이지 않는다. 사람이 붙어 있어도 `agents --json` 은 `done` 그대로라서(2026-08-24 실측) 상태만으로는 사람이 보고 있는지 알 수 없고, 그 창구가 유일한 표식이다(C1). tmux 조회가 실패하면 fail-closed 로 정리 자체를 접는다.
3. keep 표식. `bin/issue-close --keep-session` 이 남긴 `config.SWEEP_KEEP_DIR/<id8>` 가 있으면 죽이지 않는다. 사람이 명시한 opt-out 을 무인 경로가 덮으면 그 플래그는 못 지킬 약속을 하는 셈이 된다(I2). 표식은 세션이 목록에서 사라지면 함께 지운다. id8 이 재사용되기 때문이다.
4. 범위. 15분 유예는 관제소를 경유해 뜬 세션만이다(`tracker.owned_bg_ids`, 창 7일). 사람이 직접 띄운 세션은 마치고 24시간 조용할 때 멈춘다(`sweep_quiet_targets`, 이슈 #20055 — 규칙은 [`sessions.md`](sessions.md)).

범위의 정본은 발사 원장 `bg_launch` 표이고, 기록 지점은 `dispatch.run_claude` 한 곳이다. 발사 경로가 다섯(배치, 이슈, 콘솔 `/claude-run`, ntfy `subexec`, 머지 리페어)이고 앞으로 더 생길 수 있다. 경로마다 기록을 심으면 빠뜨린 경로의 세션이 영구히 안 닫히는데, 그 증상이 '조용히 쌓인다' 라서 눈에 띄지 않는다. 2차 리뷰가 실제로 그 셋을 잡았다. 첫 판은 배치와 이슈 두 표만 읽어서 나머지 셋이 회귀했다.

- 원장 도입 전 이력을 위해 `batch_run.detail` 과 `issue_session.bg_id` 도 함께 읽는다. 7일이 지나면 이 보조 읽기는 의미가 없어진다.
- 두 발사 경로를 다 걷는 것이 계약이다. 배치만 걷으면 이슈에서 발사하고 끝난 세션이 영영 안 닫힌다.
- 발사 요약 문구의 형식 SOT 는 `tracker.LAUNCH_DETAIL_FMT` 이고, `_launch` 와 파서가 그 상수를 공유한다. 둘이 갈리면 증상이 '아무것도 안 정리된다' 라서 눈에 띄지 않으므로, 테스트가 왕복을 잰다.
- 7일 창은 id8 재사용 때문이다. 표는 이력을 영구 보관하므로, 창이 없으면 반년 전 배치 세션과 같은 id 로 뜬 남의 세션이 대상이 된다. 이력 조회가 실패하면 fail-closed 다.

화면의 "끝난 세션 N개 정리" 버튼은 종전대로 전역이다. 사람이 그 순간 의도해서 누르는 것이기 때문이다. 판정은 화면과 같은 화이트리스트(`claude_run.finished`)를 쓰고, `console._finished` 는 이제 그 함수에 위임한다.

agents 조회가 실패하면 아무것도 멈추지 않고 박제도 갱신하지 않는다. 종료에 실패한 것은 박제에 남아 다음 tick 이 다시 시도한다. 정리한 것은 `session_event(cleanup)` 에 `자동 N개` 로 남아, 사람이 누른 정리와 구분된다. 직접 띄운 세션은 세션마다 이름과 까닭이 한 줄로 남는다.

### 머지 재개 `resume_on_merge` (이슈 #262)

`resume_on_merge` 는 push 재개의 자매 축이다. 머지 워커가 성공 갈래에서 부른다. 이벤트에 주어(머지된 이슈)가 있으므로 tip 박제 없이 그 이슈의 자식(`parent_id`)만 대상으로 삼는다.

- 머지된 이슈 자신은 제외한다. 등록한 세션이 아직 살아 있는 시점이라, 재발사 가드를 거는 것도 fail-open 으로 두는 것도 둘 다 나쁘다.
- `hold` 자식은 깨우지 않고 `[머지 재개 보류]` 로그를 남긴다. 사람이 세운 판이기 때문이다.
- 태그는 발사를 확인한 뒤에 떼고, 실패하면 태그를 유지한다. push 재개와 같은 대칭이지만 발사 실패의 자동 재시도는 없다. 산 세션에 못 전한 깨우기만 다시 민다(아래).
- 대기자에 산 세션이 있으면 띄우지 않고 그 세션에 깨우기 글을 넣는다(이슈 #2371, `_wake_waiter_live`). `merge-request --wait` 를 건 bg 세션은 턴을 끝내도 살아 있어, 띄우려 하면 「산 세션 하나」 가드가 늘 `launch-blocked` 를 냈다(12-04 #2348 실측 50분). 받을 소켓은 결정 재개와 같은 `_decision_live_session` 이 고르고, 넣는 길은 착지 깨우기와 같은 `_post_to_live` 다. 넣었으면 태그를 떼고 `MergeResume.delivered` 로 센다(머지 워커는 발사 0건이어도 이것이 있으면 `[머지 재개]` 머리를 쓴다). 못 넣었거나 승인 창에 걸렸으면 태그를 두고 `[머지 재개 실패]` 와 알림 한 통(주소는 기다리는 이슈)을 남긴다. 정지가 큐에 선 세션 하나뿐이면 그 세션을 caller 로 빼고 인계 잠금으로 띄운다.
- 받을 세션은 `claude_sid` 로 찾고, 비었거나 레지스트리에 없으면 `bg_id` 로 찾는다(이슈 #20031). 머지 수리 행은 `claude_sid` 가 늘 비어, sid 로만 찾던 때는 수리 세션이 살아 있어도 「그 세션의 소켓을 못 찾았다」로 끝났다(12-07 #20024 실측). 착지 깨우기는 넘긴 세션(수리 포함)을 뺀 산 세션 가운데서만 고른다.
- 산 세션에 못 전한 깨우기는 사건 `merge_wake_missed` 로 남고 머지 워커 tick(5분)의 `retry_missed_wakes` 가 다시 민다(이슈 #20031). 산 세션이 있으면 다시 전하고, 그 세션이 사라졌으면 새 세션을 띄운다. 아직 못 전하면 로그도 알림도 더 남기지 않는다. 승인 창에 걸린 글은 세션이 살아 있는 동안 다시 넣지 않는다. 그 뒤 새 대기·새 세션·새 머지 요청이 생겼으면 누군가 이은 것이라 손대지 않는다. 발사는 한 번만 시도한다.

- `merge-request --wait` 로 건 대기는 기다린 그 머지 요청에만 깬다(이슈 #2360). `--wait` 가 요청 번호를 사건 `conflict_merge_wait` 에 남기고, 그 요청이 열려 있는 동안 다른 착지는 태그를 둔 채 대기자 로그에 `[머지 대기 유지]` 한 줄만 남긴다. 선행은 `--wait` 마다 쌓여, 이슈만 보던 때는 앞서 기다렸던 이슈의 다른 저장소 머지에도 깨고 태그까지 떼였다(실측: 대기 뒤 깨움 28번 가운데 10번). 기다린 요청이 끝났으면(착지·실패·취소) 거르지 않는다. 실패 뒤 새 번호로 다시 올린 요청에도 깨야 하기 때문이다. 사건이 없는 대기(`--dep`+`wait:merge`)는 종전대로 선행 이슈의 머지에 깬다. 화면의 「끝나면 →」(`now_model.next_pans`)도 같은 잣대다.

### 결정 재개 `resume_on_decision` (이슈 #580)

`resume_on_decision` 은 셋째 재개 축이다. 태그 `wait:decision` 이 달린 이슈의 마지막 열린 결정에 사람이 답하면(`decisions.handle_answer`, 여러 건이면 `_bulk_after`) 그 이슈에 세션을 한 번 띄운다. 산 세션이 있으면 띄우는 대신 답을 넣고, 한꺼번에 온 답은 `dids` 로 받아 글 한 통으로 넣는다(`ANSWER_TEXT_MAX` 다섯 건까지 적는다).

언제 띄우지 않는가:

- 다른 대기 축이 함께 달려 있으면 그 이벤트에 맡긴다. `wait:push` 나 `wait:merge` 가 같이 있으면 발사하지 않고 로그만 남긴다. 각각 push 재개와 머지 재개가 대신 띄운다(접면 리뷰 수리).
- 60분 자동 확정(`apply_decision_defaults`)으로 풀린 결정은 발사 대신 로그와 알림만 남긴다(이슈 #678).
- 마지막 답이 세션 경로로 왔으면 발사하지 않고 로그만 남긴다. 그중 `user-via-session` 이 표식을 떼는 경우는 아래에 있다.

기한 넘긴 결정에 막힌 이슈도 답하는 순간 이 길로 바로 뜬다(이슈 #20018). 답 경로를 안 거치고 정리된 것(거둔 결정 등)은 `hold_undecided_issues` 가 막힘을 푸는 tick 에 같은 함수로 재개 여부를 판정한다(한 tick 상한 `PUSH_RESUME_MAX`). 사람이 보류한 이슈는 답해도 띄우지 않고 로그만 남긴다. 그 앞 코드가 세운 결정 차단 보류(`_decision_hold_is_ours`)만 그 tick 이 열림으로 풀며 띄운다.

발사 옵션은 발사분(`origin='launch'`)만 본다. 이 이슈의 발사분을 먼저 보고, 없으면 조상 사슬을 `issues.MAX_AUTO_CHAIN` 단까지 거슬러 본다. 그래도 없으면 띄우지 않고 로그만 남긴다. 조정 이슈(이슈 #841)는 예외라서 발사분이 없어도 재개해 이슈 조정자를 부른다. 이슈 조정자가 스스로 만든 조정 이슈에는 발사분이 없기 때문이다([`coordinator.md`](coordinator.md)).

이 함수가 표식을 떼는 길은 셋이다.

1. 발사 직전 선점. 조건부 UPDATE `tracker.claim_issue_tag` 로 뗀다. 발사로 이어지는 것은 이 길뿐이고, 발사가 실패하면 표식을 되살린다.
2. 마지막 답이 `user-via-session` 인 판. 사용자가 대화로 한 답을 세션이 옮겨 적은 경우다. 그 답을 읽은 세션이 이미 있으므로 발사 없이 표식만 뗀다. 안 떼면 이슈가 이미 닫힌 결정을 계속 기다린다고 말한다(이슈 #883).
3. 이미 닫힌 이슈에 남은 표식. 이때도 표식만 뗀다.

`session-default` 나 `session-decided` 같은 다른 세션 경로 답은 표식을 그대로 둔다. 함수 밖에서는 `issues._mark_doing`, 완료 전이(`tracker.update`), `issue-wait-decision --off` 가 표식을 뗀다. 이슈 조정자 호출로 생긴 진행 전이는 표식을 떼지 않는다.

### 슬롯이 여럿인 잡의 중복 발사 방지 `AFTER_LAUNCH` (이슈 #406)

한 잡의 스케줄이 둘 이상이면 게이트만으로는 세션이 두 벌 뜨는 것을 못 막는다. 게이트가 보는 판정 파일(`ci/state.json`, 이 표를 연 옛 야간 수리는 `summary.json`)은 수리가 끝나도 빨간 그대로다. 그 파일은 그때 무엇을 쟀는지의 기록이지 지금 상태가 아니기 때문이다.

그래서 발사가 성사된 뒤에만 표식을 찍는 표를 열었다. 찍는 자리는 `_launch` 의 마지막 한 줄뿐이다.

- 게이트가 스스로 찍게 하면 안 된다. 그건 "게이트 통과 = 발사" 를 가정하는 셈이라, ssh 타임아웃으로 rc≠0 이 난 회차에도 표식만 남는다. 그러면 뒤 슬롯이 전부 접히고 그 판은 아무도 안 고친다.
- 표식 기록 실패는 삼킨다. 못 남긴 대가는 중복 발사 1회다. 반대로 예외를 던지면 이미 뜬 세션이 '발사 실패' 로 기록돼 사람이 화면에서 다시 누른다.

### 시각은 10분 격자 위에만 둔다 (이슈 #406)

`batch.timer` 가 `*:0/10` 이라 시각은 10분 격자 위에만 둔다. 옛 05:45, 08:35 는 격자 밖이라 실제로는 05:50, 08:40 에 돌았다. 그건 `_AT_RE` 주석이 경계하는 "화면이 말하는 시각과 도는 시각이 갈린다" 바로 그것이다.

`plugins/edgesquare/tests/test_ci_check.py` 의 격자 불변식이 시드를 잰다. 화면에서 손으로 넣는 시각은 사람 몫이라 막지 않는다. 같은 판이 야간 수거와 수리에 둔 「이른 슬롯 + 안전망」 두 벌은 그 잡과 함께 #742 에서 걷었다.

### 시드를 고쳐도 운영 DB 는 안 바뀐다 (이슈 #406)

시드는 운영 DB 에 닿지 않는다. 시각을 바꾸려면 이관이 따로 필요하다. 독립 리뷰가 라이브 DB 로 실측한 사실이다. `seed` 가 쓰이는 것은 그 키를 처음 심을 때 한 번뿐이다(`ensure_catalog_jobs`, "잡의 현재 모양은 화면 소유다"). 그래서 CATALOG 만 고치면 이득은 0 이고 비용만 든다.

그래서 `ensure_catalog_reschedule` 이 키마다 마커가 서는 1회성 이관을 했다(`batch.resched406.<키>`). 자리는 등록 마커와 같은 `setting` 표다. 마지막 항목(`ai-weekly-report`)까지 적용되어 라이브 DB 에 맞는 행이 0 이 됐고, 이슈 #1051 에 표(`RESCHED_406`)와 함수, 그 그물을 지웠다(결정 1049.10). DB 의 표식 행은 그대로 둔다. 아래는 그 이관이 지킨 규칙이다. 같은 일을 다시 할 때 따른다.

- 사람이 손댄 잡은 덮지 않는다. 지금 모양이 옛 시드와 정확히 같을 때만 손대고, 어긋나면 아무것도 안 하고 마커만 세워 재시도를 멈춘다. "지운 잡은 안 돌아온다" 와 같은 결이다.
- 오늘 몫 소진은 `handle_schedules` 와 같은 두 갈래(`_carry_today`, `is_due`)를 그대로 되쓴다. 조건을 손으로 다시 적으면 배포가 발사를 한다.
- 브랜치 안의 단언이 `batch.CATALOG`(파이썬 리터럴)만 재면 이 결함을 영영 못 잡는다. 그래서 `tests/test_batch_nightly.py` 의 이관 그물은 라이브와 같은 모양을 심어 두고 DB 가 실제로 옮겨졌는지를 잰다.
- 이관 표에 남은 항목은 `ai-weekly-report` 하나다. 야간과 낡음 셋은 #742 에서 잡과 함께 걷었다. 더하기 갈래와 부분 이관 수렴은 가짜 항목을 표에 꽂아 잰다.

### CI 둘 (이슈 #406)

CI 둘은 `esq-ci-check` 와 `esq-ci-repair` 다. 평일 10:00, 13:00, 19:00 에 검사하고 10:10, 13:10, 19:10 에 수리한다.

저장소가 PR 을 쓰지 않고 `develop-ci.yml` 이 `push: [develop]` 단독이라, 배치 push 뒤 CI 판정이 로컬로 돌아오는 통로가 없었다. 빨간 run 에 나가는 것은 워크플로 `notify` job 의 팀 Discord 알림 1건뿐이고 개인 채널이 아니다. 2026-09-08 09:00 배치의 run 34173536152 가 failure 였는데 자동으로는 아무 일도 일어나지 않았다.

골격은 옛 야간 트랙과 같다. 검사 `command` 가 이슈까지 열고, 수리 `session` 은 게이트 뒤에 선다. 절차의 정본은 payload 가 아니라 `plugins/edgesquare/ci_check.py` 다.

되돌리면 안 되는 것이 넷 있다.

1. 단위는 '밤' 이 아니라 run 이다. 배치 push 가 평일 3회라 날짜로 묶으면 뒤 실패가 앞 이슈를 조용히 덮는다.
2. 게이트는 `gh` 를 부르지 않는다. `_launch` 의 게이트 예외는 fail-open 이라, 게이트가 네트워크를 타면 GitHub 이 흔들리는 날마다 초록인데도 세션이 뜬다. 판정은 검사 잡이 하고 파일에 박제하며, 게이트는 그 파일만 읽는다. 옛 `nightly.judge` 가 `summary.json` 만 보던 것과 같은 계약이다.
3. 판정 어휘는 allowlist 다(`success`, `skipped`, `neutral`, `cancelled` 만 통과). 반대로 적으면 GitHub 이 결론 어휘를 하나 더하는 날 그것을 조용히 초록으로 센다. 어휘의 주인이 남의 저장소라 그물을 걸 자리도 없다.
4. 감지는 run 단위, 발사는 tip 단위다. 옛 판은 "가장 최근 완료 run 하나" 만 봐서, 09:30 배치 push 의 빨강이 09:32 팀원 push 의 초록 자손에 덮이면 그 빨강을 존재조차 못 셌다. 실측 15일 동안 빨강 9건 중 6건이 그랬고, 그중 하나가 이 트랙의 근거 run 34173536152 다.

4번 때문에 `watermark` 를 tip 과 따로 두고, 그 초과분을 전부 훑어 빨강마다 이슈를 연다. 다만 덮인 빨강엔 수리 세션을 띄우지 않는다. 고칠 것이 없고, payload 가 그런 종료를 금지한다. 첫 가동은 기준선만 잡는다. `resume_on_push` 와 같은 계약이다. 과거로 소급해 트래커를 채우면 그 트랙은 첫날에 신뢰를 잃는다.

박제 순서는 tip 판정이 먼저이고 `watermark` 는 훑기가 끝난 뒤다. tip 판정은 게이트를 모는 값이라 늘 최신이어야 한다. `watermark` 를 나중에 두는 것은 중간에 실패했을 때 다음 슬롯이 같은 구간을 다시 훑게 하려는 것이다. `open_issue` 는 `issue.txt` 로 멱등이라 다시 훑어도 이슈가 겹치지 않는다.

그 위에 자가 치유 한 줄이 있다. tip 이 빨간데 이슈가 없으면 다시 연다. 이 줄이 없으면 `tracker.create` 가 한 번 흔들린 run 의 이슈와 알림이 그날 남은 슬롯 전부에서 열리지 않는다. 이 모듈의 존재 이유가 정확히 그 침묵을 없애는 것이다.

`-R inswave/EdgeSquare` 를 못박는 이유는 배치의 cwd 가 저장소가 아니라 배포 자리이기 때문이다. cwd 에 기대면 `gh` 가 base repo 를 정하지 못하고 즉사한다. 파일은 `~/.watchdog/ci/state.json`(마지막 판정)과 `~/.watchdog/ci/<run id>/{issue.txt,repair.launched}` 다.

### 배치 게이트 빨강 둘 (이슈 #991)

배치 게이트 빨강 둘은 `edge-push-check` 와 `edge-push-repair` 다. 평일 08:10, 12:40, 18:40 에 검사하고 08:20, 12:50, 18:50 에 수리한다. CI 둘의 앞쪽 짝이다.

배치 push 세션은 게이트(`bin/batch-gate`)의 요구 레인이 빨가면 `phone-say --alert` 한 통만 내고 끝난다. 그 뒤를 이 둘이 이어받는다. 이 둘이 없던 때는 빨강이 고쳐질 때까지 매 배치가 같은 실패로 막히고 커밋만 쌓였다(2026-10-08 12:00 배치: `SenderLoopReleaseTest` 한 건에 45커밋).

계약은 CI 둘과 같다. 검사 `command` 가 이슈를 열고, 수리 `session` 은 파일만 읽는 게이트 뒤에 서며, 표식은 발사가 성사된 뒤에 찍는다. 정본은 `plugins/edgesquare/ci_check.py` 의 「배치 게이트 빨강 수리」 절이다.

되돌리면 안 되는 것이 넷 있다.

1. 단위는 run 이 아니라 실패 항목(빨간 요구 레인과 실패 이름 한 줄)이다. 게이트 빨강은 고쳐질 때까지 매 배치 같은 모양으로 되풀이된다. run 으로 세면 배치마다 이슈와 수리 세션이 하나씩 새로 생긴다. 게이트는 이번 회차에 수리 세션이 안 붙은 항목이 하나라도 있을 때만 연다. 이슈는 서명(항목 묶음의 해시)마다 하나지만, 항목이 겹치는 서명은 같은 이슈를 쓴다. 같은 실패가 새 run 으로 다시 빨가면 그 이슈에 `[재발]` 로그만 단다.
2. 새 회차는 고쳤다고 닫힌 이슈의 실패가 다시 났을 때만 열린다. 검사 잡이 그때만 `<서명>/episode` 에 회차 시작을 적고 이슈를 다시 연다. 게이트는 그보다 앞선 표식을 지난 회차로 읽는다. 두 방향 다 실측으로 막혔다. 표식을 영구로 두면 초록을 끼고 네 번 빨갰던 `:webapp-manager:customizingKit` 이 첫 회차 뒤로 버려진다. 게이트 초록만으로 회차를 끊으면 빨강과 초록을 오가는 간헐 실패(이 트랙의 주 대상)에서 열린 이슈 위로 세션이 네 번 뜬다(독립 리뷰 1차, 2차). 겹친 run 으로 뜬 세션은 `state.json` 의 `new_items` 만 맡는다. `covered_items` 는 앞 세션 몫이다. 실패 이름은 `@DisplayName`(공백 포함)까지 잡는다. 테스트 이름이 없는 빨강은 `ERROR:` 줄, 그다음 실패 task 순으로 이름을 대신한다. 그렇게 하지 않으면 서로 다른 실패가 한 서명으로 뭉쳐 둘째부터 묻힌다.
3. 판정은 `last.json` 의 status 가 아니라 요구 레인 행으로 한다. 그 status 는 참고 레인(`node-tools`) 빨강도 fail 로 적는데, 참고 레인은 push 를 막지 않는다(#681). 요구 레인 목록은 `bin/batch-gate` 의 `REQUIRED_LANES=(…)` 줄을 읽는다. 두 벌째 목록을 두지 않는다. 그 줄을 못 읽는 날만 기본값을 쓰고, 이슈 본문에 출처를 남긴다.
4. 수리 payload(`_PUSH_REPAIR_PAYLOAD`)의 첫 단계는 간헐 실패인지 늘 나는 실패인지 가르는 것이다. CI 판의 "로컬 게이트는 통과한 커밋이다" 라는 전제가 여기서는 거꾸로라, 그 줄을 옮겨 오면 안 된다. 고침은 워크트리, `bin/esq-test`, `merge-request` 순서이고 push 는 다음 배치 몫이다.

시각은 운영 배치 push 슬롯(07:30, 12:00, 18:00)에 40분과 50분을 더한 자리다. 게이트 벽시계(원격 2~3분, 로컬 폴백 13~26분)를 넘기기 위해서다. 파일은 `~/.watchdog/push-gate/state.json`(마지막 빨강)과 `~/.watchdog/push-gate/<서명>/{sig.json,issue.txt,runs.log,repair.launched}` 다.

### 자리 재개 `resume_on_slot` (이슈 #768)

`resume_on_slot` 은 tick 이 push 재개 다음에 부른다. 빈 자리(`launch.spawn_cap` 에서 살아 있는 판 밖 발사 수를 뺀 값)만큼 `slot_waiters` 를 `claim_issue_tag` 로 선점하고 `issues._spawn_fire` 로 띄운다. `slot_waiters` 는 두 태그를 달고, open 이고, S 크기이고, owner 가 없고, 세션이 없고, 보관되지 않은 이슈를 id 순으로 고른다.

- 사람의 owner 판정이나 크기 변경이 자동 발사의 거부권이다. 병합(태그 합집합), 분할, 수동 태그 편집이 두 표식을 S 가 아니거나 담당이 있는 이슈에 남겨도 이 조건이 걸러 낸다.
- 발사가 실패해도 `wait:slot` 을 되달지 않는다. 그러면 10분마다 같은 실패 알림이 쌓인다. 대신 로그와 알림 한 통으로 사람에게 넘긴다.

### 승인 대기열 채우기와 정리 회차 만료 (이슈 #914)

`fill_launch_queue` 와 `steward_expire` 는 tick 이 `resume_on_slot` 다음, 정리(`sweep_finished`) 앞에서 차례로 부른다.

`fill_launch_queue` 는 옛 「판정된 이슈 자동 발사」(`issue-launch`, 하루 한 번 2건)를 걷고 그 자리를 채운다. 하루 건수 대신 동시 상한(`launch.queue_cap`, 기본 3, 0 은 끔)만 두고 tick 마다 빈 자리를 채운다.

- 🟢 인 승인 대기열(`tracker.launch_queue`)을 `_QUEUE_ORDER` 순서(우선순위, 기한, 오래된 것)로 `issues.launch_ready_now` 에 맡긴다. 이슈 정리자의 `launch` 와 판정 칸 「클로드」도 같은 함수를 쓴다.
- 그 함수는 발사 바로 앞에서 이슈를 open→doing 으로 조건부 선점해(조정 이슈는 빼고) 같은 이슈가 두 번 뜨지 않게 한다. 선점을 놓친 줄(「대기 — 그새 다른 발사가 잡았거나 담당·상태가 바뀌었다」)과 `[발사 시도 예외]` 줄(이슈 로그에도 남는다)에서는 tick 이 멈추지 않는다.
- `claude agents` 는 tick 당 한 번, 대기열이 비어 있지 않을 때만 묻는다. `resume_on_slot` 의 FR-M8 과 같은 이유다. 대부분의 tick 은 띄울 것이 없다.
- 살아 있는 세션 수를 모르면(조회 실패) 그 tick 은 아무것도 띄우지 않는다. 0 으로 읽으면 tick 마다 상한만큼을 또 얹는다.
- 한 tick 은 이슈를 최대 한 건만 사람에게 넘긴다. `launch_ready_now` 는 발사가 실패하면 `hold:no-launch` 를 달고 열림으로 되돌린다. 그 첫 줄(`launch-` 로 시작하는 `launch-failed`, `launch-blocked`, `launch-skipped`)에서 멈추고, 나머지는 다음 tick 이 다시 시도한다. ssh 나 원격 래퍼 고장 같은 체계적인 실패는 건마다 같은 줄이 돌아오고, 그때마다 사람 차례와 알림이 한 건씩 쌓이기 때문이다. `대기 — …` 줄(문에 막힌 「대기 — 12-13 예약이다」 포함)과 조정 이슈의 일시 줄(`coord.retry_later`)은 표식을 달지 않으므로 멈추지 않는다.

`steward_expire` 는 실행권 만료 시각이 지났는데 `done` 이 없던 정리 회차를 치운다. `steward.expire` 가 그 회차의 로그로 요약을 만들고 「마무리 없이 끝났다」를 덧붙여 알린 뒤 실행권을 지운다.

둘 다 `try/except` 로 감싸서, 실패가 다른 편승을 막지 않는다.

### 143 으로 옮긴 두 트랙

두 트랙(#630, #742)은 EdgeSquare 야간 풀테스트(기동, 수거, 수리, 보고)와 매뉴얼 낡음(스캔, 수거, 초안, 보고)이다. 2026-09-23 컷오버부터 143 팀 서버의 systemd 타이머가 돌린다. 코드는 EdgeSquare 의 `tools/nightly-bot/`, 유닛은 `tools/team-server/systemd/esq-nightly-bot-*` 다.

관제소 카탈로그에서 걷은 것은 아래와 같다.

- 열 키. `esq-nightly-*` 다섯(#630 임시 대조 잡 포함)과 `esq-docs-stale-*` 다섯(초안 미종결 SLA 포함)이다.
- 그 러너, 게이트, 표식 이름
- #406 이관표의 세 항목

배치 화면(`/batch`) 맨 아래 한 줄이 143 리포트(edgesquare 플러그인 `esq_links.NIGHTLY_BOT_BASE` 의 `/nightly/`, `/docs-stale/` — 조각 `batch.footer`)를 가리킨다. 관제소에는 이 리포트를 내주는 자리가 없다. 타워가 읽기만 하던 옛 `/nightly/<날짜>`, `/docs-stale/<날짜>` 라우트와 두 경로 모듈(`nightly.py`, `docs_stale.py`)은 #961(결정 947.6)에서 걷었고, 그 주소는 이제 일반 404 다. 알림함의 옛 행이 읽는 알림 종류 `nightly`, `docs_stale` 과 그 라벨은 남겼다.

카탈로그에서 지워도 라이브 DB 의 옛 잡 행은 없어지지 않는다. `ensure_catalog_jobs` 는 이미 다룬 키를 다시 보지 않고, 행을 지우는 것은 사람 몫이다. 지워지기 전까지 그 행은 「자동 발사 안 함」으로 서고, 「지금 실행」을 눌러도 `_launch` 의 「카탈로그에 없는 일이다」 갈래가 아무것도 띄우지 않는다. 판정, 회수, 리포트를 쓰던 코드는 git 이력에 있다.

> **주의** `plugins/edgesquare/bin/nightly-remote-setup` 은 143 봇의 준비물을 멱등으로 맞추는 세팅 스크립트다. podman 래퍼, 소켓, `CONTAINERS_CONF` 파일은 EdgeSquare `bin/nightly-bot-prereq` 에 맡기고(정본은 EdgeSquare `tools/nightly-bot/prereq/`), 봇 체크아웃의 e2e 의존과 openpyxl 만 직접 본다. 옛 ④(미러 push, 143 공용 체크아웃 reset)와 ⑥(머지락 삭제)은 #1095 에서 걷었다.

## 사람 기억에 걸린 트리거 — `plugins/google/mail_drafts.py`·`plugins/edgesquare/studio_license.py`

이 절은 회신 초안 체류 알림(`mail_drafts.py`)과 Studio 데모 라이선스 만료 감시(`studio_license.py`)의 판정 규칙을 다룬다. 알림이 너무 많거나 적게 울릴 때, 또는 두 잡의 `ok` 값이 무엇을 뜻하는지 볼 때 읽는다.

### 말해 주기만 하는 판 (이슈 #363)

이슈 #363 은 배치가 대신 해 주는 일이 아니라 말해 주는 일만 늘린 판이다. 둘 다 `action: command` 이고 하는 일은 `notify.emit()` 한 번이다. 발송(메일)과 교체(라이선스)는 그대로 사람 손에 남는다(공리 2).

셋째였던 낡음 초안 미종결 SLA(`docs_stale.sla`)는 #742 에서 낡음 트랙과 함께 걷었다. 입력이던 타워의 `~/.watchdog/docs-stale/<날짜>/scan.json` 과 타워 수거 잡이 연 델타 이슈가 2026-09-23 143 컷오버로 끊겼기 때문이다.

아래 넷을 되돌리면 이 일들이 다시 사람 머리로 돌아간다.

### 1. 초안의 시계는 INTERNALDATE 뿐이다

임시보관함 초안은 IMAP APPEND 로 들어가 Date 헤더가 비어 있다(2026-09-22 실측: 전건). 그래서 `gmail.py list --with-meta` 에 `Internal-Date:` 한 줄을 같은 판에서 더했다.

그 줄을 지우면 `mail_drafts` 는 아무것도 못 잰다. 그 회차는 「묵은 것 없음」이 아니라 `ok=False` 로 떨어진다. `pick` 이 「못 잰 묶음 수」를 넷째 값으로 돌려주고, `check` 가 전건 미측정을 실패로 보기 때문이다. 첫 판엔 그 갈래가 조용히 초록이었다. 독립 리뷰가 설치본 `gmail.py` 로 재현했을 때 100통 전부 빈 값인데 결과는 `(True, "…없음")` 이었다.

### 2. 표적은 최근에 문턱을 넘은 회신 초안이다

임시보관함에는 주간보고나 납품 안내처럼 일부러 초안으로 두는 산출물이 상시 산다. 2026-09-22 IMAP `SEARCH ALL` 실측으로 186통 중 138건이 그랬다. 회신 초안조차 대부분 재고다. 독립 리뷰가 라이브로 잰 첫 판의 알림은 17~70일짜리 7건이었고, 제목이 `회신 초안 v1200`, `1차 회신 초안 v1610` 같은 것들이었다. 그래서 `Re:` 접두만으로는 「요구」와 「재고」가 갈리지 않는다.

- 이름을 부르는 것은 24시간~7일 띠뿐이다(`SHELF_DAYS`).
- 그보다 오랜 것은 건수만 세고, 월요일에 한 번 따로 부른다.
- 부를 것이 없으면 소리를 내지 않는다. 매일 참인 알림은 `notify.NOTICE_KINDS` 머리말이 실측으로 적은 붕괴(읽힘률 68%→미확인 99%)를 그대로 재현한다.
- 조회 상한은 400 이고, 상한에 닿은 회차는 요약 줄이 그렇다고 말한다. 첫 판의 상한 100 은 이미 포화여서 86통이 조용히 잘렸다.
- 재고에는 위 끝이 있다(이슈 #2138). 저장한 지 30일 넘은 초안은 주간 정리 잡(`draft_prune.py`, 월 07:50)이 휴지통으로 옮긴다. 그래서 월요일 08:20 재고는 7~30일짜리만 센다. 정리 잡이 먼저 돌기 때문에, 같은 아침에 「재고 N건」과 「N건 치웠다」가 같은 초안을 두고 함께 울리지 않는다.

### 3. 라이선스 만료일은 페이지 라벨이 유일한 출처다

라이선스 만료일은 키에서 읽을 수 없다. 그래서 세트의 `studio/license/license` 바이트를 Confluence 발급현황(page 3550122)의 항목들과 대조해 몇 월 키인지 알아낸다.

- 추출 규칙의 정본은 `EdgeSquare/tools/dev-env/refresh-studio-license.sh` 의 heredoc 이고, `studio_license.parse_entries` 가 그 사본이다. 둘이 갈리면 여기서는 「새 키가 있다」고 부르는데 스크립트는 다른 키를 집어 간다. 페이지 구조가 바뀌면 두 곳을 같이 고친다.
- 그 페이지엔 달에 없는 날이 실재한다(「2026년 11월 31일 만료」). `expiry_of` 가 말일로 당기는 것은 멋이 아니다. 그대로 `date()` 에 넣으면 이 잡이 통째로 죽기 때문이다.
- 판정은 레벨이지 에지가 아니다. 「지난 조회보다 최신 만료일이 전진」으로 잡으면 관측을 시작한 뒤의 전이만 보인다. 리뷰 시점의 라이브가 정확히 그 구멍이었다. 세트가 페이지 최신보다 한 달 뒤처졌는데 첫 조회가 박제만 남기고 소리 없이 지나갔다. 이제 조건은 `세트 키 만료일 < 페이지 최신 만료일` 이고, `dedup` 이 그 최신 만료일이라 새 키 하나당 한 번 운다.
- `set_key()` 는 「세트가 없다」(`ABSENT`, 조용)와 「못 읽었다」(`UNREADABLE`, 부른다)를 가른다. 둘을 뭉치면 자산 경로가 또 사라진 날 그 사고가 「부를 일 없음」으로 떨어진다. 자산 경로는 2026-08-26 에 한 번 사라졌다.

### 4. 둘 다 주말엔 안 뜬다

요구하는 행동이 발송과 세트 굽기라서 토요일과 일요일엔 할 수 없다. 사람이 못 하는 일을 재촉하는 알림은 무시를 습관으로 만든다. 초안 체류는 평일에, 라이선스는 월요일에 주 1회 돈다.

### `ok` 계약

`ok` 계약은 둘이 같다. 부를 것을 찾은 회차도 True 다. False 는 못 본 회차다. IMAP 이나 Confluence 왕복이 깨졌거나, 초안 한 통도 시각을 못 읽은 회차가 여기에 든다. 이 구분이 없으면 배치 화면의 빨강이 「초안이 묵었다」와 「메일을 못 읽었다」를 한 칸에 뭉쳐서, 고칠 사람이 어느 쪽인지 모른다.

이것은 `batch.RUNNERS` 머리말의 계약(이슈 #551)에 대한 명시된 예외이고, 그 예외 절을 이 판에서 같이 넣었다. `ci_check.check` 가 빨간 run 을 보고도 True 를 돌려주는 것이 이미 그 모양이었다.

### 알림 종류

알림 종류는 `mail_draft` 와 `license` 둘을 `notify.KINDS` 에 새로 넣었다. `NOTICE_KINDS` 에는 넣지 않는다. 둘 다 읽고 나서 할 일이 남는 「요구」이기 때문이다. 걷은 낡음 SLA 는 기존 `docs_stale` 종류를 썼다. 그 종류와 `nightly` 는 알림함에 남은 옛 행의 라벨과 필터 때문에 `notify.KINDS` 에 그대로 둔다.

## `plugins/google/briefing.py`

일일 브리핑 모듈이다(이슈 #559, 2차 #602). 관제소는 평일마다 «개시»와 «마감»을 폰 알림과 콘솔 페이지로 낸다. «개시»는 직전 마감 이후의 성과와 오늘 할 일 제안을, «마감»은 오늘의 성과와 평가를 담는다. 브리핑의 수집이나 렌더, 발행을 고칠 때, 또는 리포트가 이상하게 나왔을 때 이 절을 읽는다.

> **주의** 브리핑 시각은 배치 화면 `/batch` 가 정본이다. 이 문서에도 `gjobs.py` 시드에도 현재 시각을 적지 않는다. 사람이 화면에서 바꾸기 때문이다.

이 자리는 과거에 세 번 죽었다. 이번 설계가 그 세 사인에 어떻게 답했는지는 이 절 끝의 「세 번 죽은 자리와 이번 대응」 표에 있다.

### 3단 파이프라인이 두 층으로 갈리는 이유

브리핑은 세 단계로 만들어지고, 그 세 단계가 코드 층과 세션 층으로 갈린다. `collect`(사실 수집)와 `publish`(렌더와 발행)는 코드가 하고, 그 사이의 `note.json`(문장과 제안)만 배치가 띄운 세션이 쓴다.

1. `briefing.py collect --slot <open|close>` 가 `~/.watchdog/briefing/<날짜>/<슬롯>/facts.json` 을 쓴다.
2. 배치가 띄운 세션이 같은 디렉터리에 `note.json` 을 쓴다. 그 절차는 이 파일 밖에 있고 `gjobs.py` 의 payload 가 지시한다.
3. `briefing.py publish --slot <open|close>` 가 같은 디렉터리에 `report.html` 을 쓰고 폰 알림을 보낸다.

순수 집계까지 세션에 맡기면 매일 두 번(개시와 마감) 판단 비용을 내면서 숫자의 재현성도 잃는다. 같은 날을 다시 세었을 때 값이 달라질 여지는 세션의 해석에서 나와야 하고, 집계에서 나오면 안 된다.

렌더가 코드에 있는 두 번째 이유는 안전이다. 리포트는 콘솔과 같은 오리진에서 서빙된다(「콘솔 화면」). 그래서 `<script>` 나 이벤트 핸들러 속성이 새어 들어가면 안 되고, `_esc`(=`html.escape`, quote 포함)로 이스케이프하는 규율은 코드로만 강제할 수 있다.

### `collect` 의 계약

`collect` 의 종료코드가 계약이다. `gjobs.py` 의 세션 지시문이 이 값을 직접 본다.

| 종료코드 | 뜻 | 남기는 것 |
|---|---|---|
| 0 | 성공 | `facts.json`. `--json` 이면 stdout 에 facts JSON 도 찍는다 |
| 3 | 접음(휴일, 주말) | `holiday.skip=true` 인 `facts.json` 을 쓰고 stdout 에 `skip: <사유>` 한 줄을 남긴다 |
| 1 | 오류 | stderr 에 사유 |

종료코드가 3이면 세션은 지시문대로 `note.json` 도 쓰지 않고 `publish` 도 하지 않은 채 끝난다. 그래서 그 슬롯의 리포트와 알림은 생기지 않는다. 휴일 접기를 건너뛰는 `--force` 도 있다.

휴일 판정은 하위 프로세스로만 묻는다(`_run_holiday_guard`). `holiday_guard.py` 를 import 하면 그 프로세스의 `TZ` 까지 흔들리기 때문이다. 접는 조건은 좁다. 가드의 종료코드가 1이면서 stdout 첫 줄이 `skip:` 으로 시작할 때만 휴일로 본다. 가드가 없거나(rc=2) 깨졌거나(그 밖의 rc) 예외가 나면 접지 않고 그대로 진행한다. `rc != 0` 이면 접도록 했다면, 가드가 고장 난 날부터 매일이 휴일이 되어 브리핑이 조용히 영영 오지 않았을 것이다.

«개시»의 집계 대상은 어제가 아니라 직전 근무일이다(`previous_workday`). 월요일 아침에 일요일을 집계하면 늘 0이고, 연휴 뒤라면 금요일에 한 일이 영영 안 보인다. 대상 날짜가 정말 하루 전이 아닐 때(연휴 뒤 월요일 등)는 알림 본문에 실제 날짜(`facts.about`)를 밝힌다.

`counts` 는 항상 전체 건수를 담고, 잘리는 것은 목록뿐이다(`LIST_CAP`=20건/종류). `counts.merges` 는 목록 길이와 맞추려고 성공과 실패를 합한 값이다. 그래서 알림 제목에 그대로 쓰면 실패를 성공처럼 부풀린다. 성공분만 쓰는 자리는 「발행 층」에 있다.

### 집계 함정

이미 값을 치른 함정들이다.

- 증상: git 창이 어긋난다(실측 82건 차이). 원인: 맨 날짜만 주면 git 의 approxidate 가 "그날 + 현재 시각"으로 읽는다. 대응: 창 양 끝에 `T00:00:00` 을 붙인다(`window_for`).
- 경로나 ref 가 없는 저장소(`head_sha` 도 없다)는 커밋 수를 세지 않고 0으로 남긴다. 대신 사유 문자열(`경로 없음: …`, `ref 없음: …`)을 `error` 필드에 담는다. 리포트 머리의 head sha 표시줄(`head_bits`)은 `error` 가 있는 저장소를 건너뛰고 나머지만 잇는다.
- 관제소 DB(`tracker.db`)는 `collect` 에서 항상 읽기 전용(`mode=ro`)으로 연다. 워커와 훅, 세션이 함께 쓰는 살아 있는 파일이라 쓰기 핸들 하나가 곧 잠금 경합이다. `publish` 는 알림 원장에 적재할 때만 쓰기 연결을 쓴다.
- 이슈 분모는 표가 아니라 뷰 `issue_task`(`kind <> 'idea'`)다. 콘솔 화면이 전부 이 뷰를 읽으므로 그것과 맞춘다.
- 기계가 열고 닫은 이슈(`야간 풀테스트 실패`, `매뉴얼 낡음 델타` 제목 패턴)는 목록에서 빼지 않고 `machine: true` 로만 표시한다. 빼면 콘솔 화면과 숫자가 어긋나고, 가르지 않으면 과장이 된다.

### 경로 상수와 테스트 격리

경로 상수는 `briefing_paths.py` 가 단일 SOT 다(`BRIEFING_DIR`, `slot_dir`, `report_path`, `SLOTS`, `SLOT_LABEL`, `valid_day`). `briefing.py` 는 이 모듈을 이름 없이 모듈째 import 해서, 호출할 때마다 그 속성을 참조한다(`briefing_paths.slot_dir(...)`). `from briefing_paths import BRIEFING_DIR` 처럼 이름만 떼어 오면 import 시점의 값에 얼어붙어 테스트의 monkeypatch 가 먹지 않는다.

이 규약을 어긴 대가가 2026-09-14 사고다.

- 증상: 테스트 스위트를 돌릴 때마다 살아 있는 `~/.watchdog/briefing/2026-09-14/close/facts.json` 이 덮어써졌다. 월요일이던 그날 파일이 `holiday.skip=true, reason="토요일 (주말)"` 에 counts 전부 0으로 바뀌어 있는 것이 실측으로 드러났다.
- 원인: 애초 `briefing.py` 가 자기 `BRIEFING_DIR` 를 따로 선언해 두고 있었다. 테스트 격리 fixture(`conftest.py` 의 전역 autouse)는 `briefing_paths` 쪽만 끊었으므로 `briefing.py` 에는 닿지 않았다.
- 대응: 이름 하나를 격리 목록에 더하지 않고, 상수 선언 자체를 한 곳(`briefing_paths`)으로 합쳤다. 그래야 다음에 경로 상수를 늘려도 같은 구멍이 다시 뚫리지 않는다.

지금은 그 격리가 두 모듈 모두에 닿는다. 판 G 부터 이 격리는 google 플러그인의 `tests/isolate.py` 가 갖고 루트 conftest 가 테스트마다 부른다. 스위트를 몇 번 돌려도 라이브 `~/.watchdog/briefing/` 의 파일 지문(존재 여부와 mtime)은 바뀌지 않는다. 이것이 이 그물이 실제로 지키는 것이고, 테스트는 픽스처만 본다는 계약의 실체다.

### 발행 층(`publish`)의 note.json 계약과 렌더

`publish` 는 세션이 쓴 `note.json` 을 읽어 리포트를 렌더하고 알림을 보낸다. 세션의 출력을 어디까지 믿는지가 이 층의 계약이다.

| 키 | 상한 | 어겼을 때 |
|---|---|---|
| `verdict` | 문자열, 200자(`NOTE_VERDICT_MAX`) | 넘는 부분을 자르지 않고 note 전체를 버린 뒤 "판단 없음" 경로로 간다. 부분 신뢰를 하지 않는다 |
| `summary_lines` | 최대 8줄, 줄마다 200자(`NOTE_LINE_MAX`) | 통째 폐기가 아니라 잘라 낸다(`_clip_lines`) |
| `suggestions` | 최대 5건 | «마감»에는 애초에 그 카드가 뜨지 않는다 |

`verdict` 가 게이트다. 없거나 문자열이 아니거나 200자를 넘으면 note 전체를 버린다. 제안 카드를 그릴지는 `facts.slot` 기준으로 가르고, note 내용을 보고 가르지 않는다. 모르는 키는 조용히 무시하고, 알려진 키라도 타입이 틀리면 그 키만 기본값(빈 목록)으로 떨어진다.

`suggestions[].url` 은 한 겹 더 거른다(`_clip_suggestions`). `config.OPS_SVC_BASE` 로 시작하지 않으면 빈 문자열로 버린다. `notifications.py` 의 `_safe_loc` 과 같은 논거다. `_linked()` 는 `html.escape` 만 하고 scheme 은 보지 않으므로, 이 허용목록이 없으면 `javascript:` 가 살아 있는 href 로 렌더된다.

"판단 없음"은 죽은 세션을 숨기지 않는다. `note.json` 이 없거나(세션이 아직 안 썼거나 실패했다), 깨졌거나, 형식이 이상하거나(파싱된 값이 딕셔너리가 아니다), verdict 가 게이트에 걸리면 리포트 맨 위 카드에 사유가 그대로 뜬다. 사유 문구는 "note.json 이 없다", "note.json 을 읽을 수 없다(깨짐)", "note.json 형식이 이상하다", "verdict 가 없다", "verdict 가 200자를 넘는다" 다섯이다. 세션이 죽어도 페이지 자체는 서고 그 사실을 말한다. 조용한 실패가 없다는 것이 이 경로의 요점이다.

알림 제목은 성공분만 센다. `counts.merges` 와 `counts.issues_closed` 는 앞에서 말한 대로 전체(성공과 실패, 기계와 사람)를 담는다. `_notification_text` 는 제목에 `merges - merges_failed` 와 `issues_closed - issues_closed_machine` 만 쓴다. 원 수치를 그대로 쓰면 실패와 기계의 몫이 성공과 사람의 몫처럼 읽힌다. 본문에는 갈라진 몫(기계가 닫은 건수, 머지 실패 건수)을 최대 3줄까지 조건부로 덧붙인다.

리포트는 원자적으로 쓰인다(`_atomic_write`, 임시 파일 + `os.replace`). 같은 슬롯을 재발행해도 반쯤 쓰인 파일이 보이는 창이 없다.

알림은 `notify.emit_detail(...)` 만 지나고 `publish.publish()` 를 직접 부르지 않는다(그물: `tests/test_notify_net.py`). `publish --no-notify` 는 테스트와 재실행 점검용으로 있다. 사람이 손으로 돌리거나 스크립트로 검증할 때는 반드시 이 플래그를 쓴다. 쓰지 않으면 실제 폰 알림이 나간다.

같은 날 같은 슬롯에서 폰으로 이미 보낸 브리핑 알림이 있으면 뒤의 알림은 dedup 으로 접힌다. 조용시간이나 음소거에 막힌 시도는 세지 않는다. 그래서 손으로 확인할 때는 `--day <직전 근무일> --no-notify` 를 쓴다. 순서는 「손으로 돌려 보거나 지난 날짜를 재생성하기」에 있다.

알림 종류 `briefing` 은 `notify.KINDS` 에는 있지만 `notify.NOTICE_KINDS` 에는 없다. `NOTICE_KINDS` 는 "읽고 나면 할 일이 없는 통지"만 담는 화이트리스트라, 그 밖은 전부 홈 배지가 세는 "요구"로 잡힌다. `briefing` 이 배지에 잡히는 것은 사고가 아니라 설계다. 이 자리가 과거에 "쓰기는 있는데 읽기가 없어서" 죽었던 데 대한 첫 번째 재발 방지 장치이기도 하다(「세 번 죽은 자리와 이번 대응」 표 1행).

### 콘솔 화면(`gscreens.py`)

두 라우트는 판 G 부터 google 플러그인의 `gscreens.py` 가 등록한다(`briefing_list`, `briefing_view`).

`GET /briefing/<날짜>/<슬롯>` 은 `report_path(day, slot)` 의 바이트를 그대로 낸다. 헤더는 이슈 없는 야간 리포트와 같은 `REPORT_VIEW_HEADERS`(`Content-Security-Policy: default-src 'none'; ...`)다. 콘솔과 같은 오리진에 뜨는 우리 HTML 이라서 CSP 로 스크립트와 외부 요청을 통째로 막는다.

날짜는 URL 정규식(`\d{4}-\d{2}-\d{2}`)과 `briefing_paths.valid_day`(달력에 실제로 있는 날인지까지) 둘 다를 통과해야 한다. 슬롯은 `briefing_paths.SLOTS` 화이트리스트로만 비교한다. 어긋나는 날짜와 슬롯 조합은 그대로 404다.

`GET /briefing` 은 날짜 없이 들어온 사람을 위한 최근 14일 목록이다. 오늘 날짜에 완성된 슬롯이 있을 때만 비서(`/assist`)에 「브리핑」 줄이 선다(`assist.briefing_row`, #2348 판 4). 옛 오늘 화면의 `briefing_card()` 는 그 화면과 함께 걷었다.

### 배치 등록(`gjobs.py`)

배치 `day-open` 과 `day-close` 는 둘 다 평일에 돌고(시각은 배치 화면이 정본), `action="session"` 이다. "오늘 하면 좋은 일"은 판단이라 코드가 쓸 수 없고, 순수 집계는 이미 `collect` 가 코드로 끝냈기 때문이다.

두 payload 는 시각 문자열을 담지 않는다(그물: `plugins/google/tests/test_gjobs.py`). 배치가 발사 직전에 스스로 시각 접두를 붙이므로, payload 가 시각을 중복해서 사칭하면 안 된다. 두 payload 가 부르는 스크립트는 배포 사본의 `{wd_dir}/plugins/google/briefing.py` 다(판 G 에서 경로가 바뀌었고, 이슈 #1052 부터 자리표시자로 적는다).

`suggestions` 의 근거는 `facts.ahead` 의 `issues_due`, `issues_stale`, `issues_waiting`, `handoffs`, `loose_ends` 뿐이다. 그중 `url` 키가 있는 것은 이슈에서 온 넷(`issues_due`, `issues_stale`, `issues_waiting`, `loose_ends.decisions_open`)뿐이고, `handoffs` 와 `loose_ends.batch_failed`, `loose_ends.merges_failed` 에는 애초에 `url` 키가 없다. day-open payload 는 이때 `url` 을 빈 문자열로 두라고 지시한다. 로컬 경로를 넣거나 지어내지 않는다. `briefing.py` 의 `_linked()` 는 `url` 이 빈 문자열이면 링크 없는 평문을 낸다.

### 세 번 죽은 자리와 이번 대응

브리핑 자리는 이번 설계 전에 세 번 죽었다. 이번 설계는 각 사인에 하나씩 답한다.

| 죽은 것 | 시점 | 사인 | 이번 대응 |
|---|---|---|---|
| `~/.claude/docs/worklog-archive/` 수동 일지 | 2026 상반기(이슈 추적 이전이라 번호 없음) | 기록만 하고 읽지 않았다. 쓰기는 루틴에 있었고 읽기가 없었다 | 폰 알림이 링크를 들고 온다. 사람이 찾아가지 않는다 |
| `day-start`, `day-wrap` 스킬 | 2026-09-11 폐기(이슈 #365) | 사람이 불러야 돌았다. 복귀 시각이 일정치 않아 시각 기반 자동 실행을 스스로 포기했다 | 배치(`day-open`/`day-close`)가 시각이 되면 스스로 띄운다. 화면에서 끄고, 시각을 바꾸고, 지금 한 번 돌릴 수 있다 |
| `daily-brief` 의 `backlog-sweep` 모듈 | 2026-09-04 퇴역(이슈 #325) | 출처(Jira)가 죽은 뒤에도 집계가 계속 메일을 보냈다 | 출처가 전부 관제소와 git 처럼 살아 있는 것이고, 집계가 0인 날에도 브리핑은 뜬다. 침묵하면 죽은 줄을 모른다 |

### 2차(이슈 #602)가 바꾼 것

1차는 활동량을 셌다. 09-15 마감이 「이슈 30건 닫음」이라고 썼는데, 그날 하루를 다시 세면 45건이 열리고 38건이 닫혀 순증은 7건이다(`issue` 표 실측). 닫은 수는 성과가 아니라 회전량이다. 또 개시와 마감이 서로를 몰라서, 저녁에는 무엇과 대조해 「달라졌다」고 말할 근거도 없었다.

2차에서는 개시가 오늘 할 일을 제안하고, 마감이 그 제안의 결말로 평가하며, 줄기가 날짜를 넘어 이어진다.

### facts schema 2

두 슬롯이 같은 키를 낸다. 1차는 개시만 `ahead` 를 쟀다.

| 키 | 내용 |
|---|---|
| `window.basis` | 창의 근거. 개시는 직전 마감의 `measured_at` 부터다(`prev_close`). 그래서 간밤 배치 실패가 아침에 보인다. 직전 마감 facts 가 없거나, 깨졌거나, 접혔거나, 그 시각이 이번 측정보다 늦으면 직전 근무일 00:00부터다(`prev_workday`). 마감은 그날 00:00~24:00 이다(`day`) |
| `folded` | 휴일 가드로 접힌 날인지. 접힌 날의 `counts` 는 빈 dict 다 |
| `ahead.looks_done` | 끝난 정황 셋. 머지된 요청을 가진 것(`merged_request`), 결정이 전부 닫힌 것(`decisions_settled`), 커밋과 리포트, 세션 흔적이 없는 것(`no_trace`) |
| `ahead.memory_pending` | 메모리 색인의 `⏸` 줄과 「잔여」 줄. 사람 손이 있어야 풀리는 것들이다 |
| `flow` | `created`, `closed`, `created_and_closed`, `net`, `open_now`. 회전량과 순증을 가른다 |
| `baseline`, `baseline_status`, `baseline_outside` | 마감만 낸다. 아침 제안의 결말 표, 그 판정이 섰는지, 제안 밖에서 닫힌 이슈 |
| `history`, `history_days` | 최근 5근무일 마감 note 의 줄기. `history_days` 가 빈 날을 드러내 「N일째」가 끊길 자리를 만든다 |

목록은 20건(`LIST_CAP`)에서 자르고 전체 수는 `counts` 가 갖는다.

### 마감의 결말 판정

마감은 아침 제안마다 결말을 잰다(`_judge_suggestion`). 근거가 이슈면 창 안에 닫혔는지, 그리고 커밋, 리포트, 머지 요청, 세션 이벤트가 있는지로 잰다. 근거가 인계문이면 워크트리와 `HANDOFF.md` 로, 머지 실패면 같은 브랜치가 창 안에 다시 머지됐는지로 잰다.

열린 결정은 이슈 흔적으로 재면 안 된다. 사람이 답해도 `issue_decision` 만 바뀌고 커밋이나 리포트, 세션 어디에도 자국이 남지 않는다. 그래서 오늘 답한 결정이 「손 안 댐」으로 나오는데, 하필 그 칸이 「너만 풀 수 있는 것」이다. 그래서 `_decision_outcome` 이 `answered_at` 을 먼저 보고, 답이 아직일 때만 이슈로 잰다. 최근 21일 동안 답한 결정 118건 중 30건이 같은 날 이슈 흔적 0이었다.

메모리 줄은 이슈를 여럿 가리킨다. 그 이슈가 전부 닫혔을 때만 닫힘이고, 아니면 아직 안 닫힌 것 중 가장 앞선 결말(진척 > 손 안 댐 > 모름)로 잰다. 다만 창 안에 닫힌 것이 하나라도 있으면 줄은 최소한 진척이다. 양쪽으로 한 번씩 틀렸던 자리다. 첫 번호만 재면 그 번호가 닫힌 날 줄 전체가 닫힘으로 나오고(3회차 시안), 닫힌 것을 아예 빼고 재면 여덟 중 일곱을 닫은 날이 손 안 댐으로 나온다(4회차 리뷰). 제안이 가리킨 이슈는 여럿이어도 모두 `baseline_outside` 에서 뺀다.

> **참고** 이슈 번호는 `#\d+` 로만 읽는다. 그래서 「#127~#129」 같은 범위 표기는 양 끝만 잡는다. 가운데 번호가 열려 있어도 「모두 닫힘」이 나올 수 있다.

### note schema 2 와 작성 지침

개시 note 는 `verdict`, `first`, `suggestions[{title, why, basis, first_action, acceptance}]` 를 담는다. 마감 note 는 `verdict`, `threads[{label, issues, happened, handled, changed}]`, `baseline_note` 를 담는다.

제안마다 `basis{key, ref}` 로 facts 의 어느 항목을 근거로 삼았는지 적는다. `load_note` 가 그 근거를 facts 에서 되찾아 `basis_ok` 와 `url` 을 붙인다. 링크는 코드가 facts 에서만 만들고, 세션이 쓴 url 은 쓰지 않는다. 지어낸 번호가 클릭 가능한 링크로 나가는 자리를 없앤 것이다.

지침의 정본은 `briefing.py guide --slot <슬롯> --day <날짜>` 다. 배치 payload(`gjobs.py` 의 `_DAY_OPEN_PAYLOAD`, `_DAY_CLOSE_PAYLOAD`)는 네 단계로 줄었다. facts 를 읽고, guide 를 돌리고, note 를 쓰고, publish 한다. 필드와 상한과 규칙을 payload 에 옮겨 적지 않는다. 두 벌이 갈라지면 세션은 눈앞의 payload 를 따르고 guide 는 죽는다.

facts 가 schema 2 면 v2 렌더로 간다. 1차 배치로 남은 schema 1 facts 와 note 는 옛 렌더로 계속 열린다.

### spec 과 다르게 정한 것 여섯

| 번호 | 정한 것 | 이유 |
|---|---|---|
| ① | `collect --at` 을 더했다 | 지난 날짜를 지금 재면 개시 창이 비어 판정을 못 한다 |
| ② | `folded` 와 `history_days` 를 더했다 | 접힌 날과 빈 날이 안 보였다 |
| ③ | `counts.looks_done_issues` 를 더했다 | 알림 본문의 값인데 목록이 잘려 목록으로 세면 틀린다 |
| ④ | baseline 을 note 태스크 뒤로 옮겼다 | 근거 대조가 note schema 2 를 쓴다 |
| ⑤ | 인계문이 지워진 날을 진척으로 친다 | 인계문은 머지 전에 지우는 계약이다 |
| ⑥ | 접힌 날의 `counts` 는 빈 dict 다 | 1차는 0으로 채웠다. 잰 적 없는 키를 0으로 적으면 읽는 쪽이 「전부 0」으로 인용한다 |

### 손으로 돌려 보거나 지난 날짜를 재생성하기

브리핑을 손으로 확인하거나 지난 날짜의 시안을 만들 때의 순서다. `collect --at <YYYY-MM-DDTHH:MM:SS>` 가 `measured_at` 을 정하고, 이 값은 `--day` 와 같은 날짜여야 한다.

> **주의** `--no-notify` 를 빼면 실제 폰 알림이 나가고, 나간 알림은 거둘 수 없다. `WATCHDOG_BRIEFING_DIR` 를 주지 않으면 라이브 `~/.watchdog/briefing/` 의 파일을 덮어쓴다.

1. 산출 디렉터리를 `WATCHDOG_BRIEFING_DIR` 로 갈아 끼운다. 메모리 색인도 바꾸려면 `WATCHDOG_MEMORY_INDEXES` 를 준다. 두 값이 있으면 라이브 브리핑을 건드리지 않고 시안을 만들 수 있다.
2. `briefing.py collect --slot <슬롯> --day <날짜> --at <YYYY-MM-DDTHH:MM:SS>` 로 facts 를 잰다. 접히는 날을 일부러 재려면 `--force` 를 더한다.
3. `briefing.py guide --slot <슬롯> --day <날짜>` 의 지침대로 같은 디렉터리에 `note.json` 을 쓴다. 쓰지 않으면 "판단 없음" 리포트가 나온다.
4. `briefing.py publish --slot <슬롯> --day <날짜> --no-notify` 로 리포트를 쓴다.

적용 확인: `<WATCHDOG_BRIEFING_DIR>/<날짜>/<슬롯>/report.html` 이 생기고, note 에 문제가 있으면 맨 위 카드에 사유가 뜬다. 재생성은 지금 DB 를 읽으므로 `--at` 이후에 일어난 일이 섞인다. 시안의 결말이 그날 실제와 달라도 결함이 아닐 수 있다.

되돌리기: 시안 디렉터리를 지운다. 라이브 브리핑과 폰 알림은 건드리지 않았으므로 되돌릴 것은 그것뿐이다.

## `merge_queue.py`

머지 큐의 등록과 `/merge` 화면 동작을 맡는 모듈이다. 머지 요청이 어떤 상태를 오가는지, 화면 버튼이 무엇을 하는지, 수동 push 가 어떻게 나가는지 알아야 할 때 이 절을 읽는다. 실제 머지를 하는 워커는 「`merge_worker.py`」에 있다.

### 요청 id 표기

요청 id 는 `큐 372` 처럼 적고, `#` 은 이슈 번호 전용이다(2026-09-14). 카드 meta 첫 칸, 등록 응답 첫 줄, `[머지 대기]` 로그, 정지 사유, 승인 대기 사유가 전부 `큐 N` 으로 낸다. 그 전에는 요청 id 가 화면 어디에도 없어 게이트 로그 URL(`/merge/N/log`)로만 알 수 있었고, 세션이 그것을 `#372` 로 적어 이슈처럼 읽혔다.

### 저장소 판별과 자동 모드

저장소는 cwd 에서 자동 판별한다(#170, `--repo` 로 덮을 수 있다). 세션이 자기가 어느 저장소에 있는지 말해야 했다면, i167 세션이 그랬듯 아무도 말하지 않는다.

기본값은 자동이다. 등록이 바로 `approved` 로 들어가고 `merge_worker` 가 순서대로(FIFO) 실제 머지를 한다. "실행은 사람이 버튼"은 옛 계약이다. `merge.auto` 설정을 끄면 등록이 `waiting` 에서 멈추고, 사람이 `/merge` 화면에서 승인해야 `approved` 로 올라간다. 그 뒤는 모드와 무관하게 워커 몫이다. 화면에서 하는 일은 승인, 취소, 재시도, 당기기(「머지 큐 당기기」), 모드 전환뿐이다.

push 는 저장소마다 다르다. edge 는 워커가 밀지 않고 배치 잡이 정한 시각에 나간다. claude-home 은 머지 뒤 워커가 곧장 민다(「머지 뒤 자동 push」).

### 등록 전 충돌 예측

등록은 행을 만들기 전에 대기열 충돌을 예측한다(이슈 #1539, `merge_predict.py`). base 끝 위에 같은 저장소의 열린 요청(running 먼저, 그다음 approved·waiting 을 id 순)을 등록 때 sha(`merge_request.head_sha`, 옛 행은 지금 브랜치 끝)로 하나씩 `git merge-tree` 해 쌓고, 마지막에 내 브랜치를 얹는다. 앞선 요청이 쌓기와 스스로 충돌하면 그 요청은 제 차례에 빠질 것이라 건너뛴다. 충돌 파일을 자기 변경(`merge-base..그 끝`)에서 건드린 앞선 요청이 상대다. 상대가 있으면 `queue_conflict`, 충돌은 있는데 상대가 없으면 `base_conflict` 다.

충돌이 예측되면 행을 만들지 않고 409 로 상대(큐 번호·이슈)·파일과 고를 길을 돌려주며, 이슈 로그에 `[머지 충돌 예측]` 한 줄을 남긴다. 2026-11-06 큐 1272·1275·1280 이 이 모양으로 세 번 졌다. 각 브랜치는 base 와는 깨끗했고, 수리 세션이 지금 base 에만 맞춰 풀고 줄 끝에 서는 사이 앞선 요청이 같은 줄을 들고 착지했다.

- `--wait` 는 다른 이슈의 마지막 상대를 선행으로 걸고(`add_dep(allow_done=True)` — 상대 이슈는 등록 직후 닫혀 대개 `done` 이다) `wait:merge` 를 단다. 그 요청이 머지되면 머지 재개(`batch.resume_on_merge`)가 이 이슈 세션을 다시 띄우고, 그 세션은 로그 창의 `[머지 충돌 예측 — 대기]` 줄을 읽고 base 를 머지해 한 번만 푼다. 머지 재개는 머지된 이슈 자신을 깨우지 않으므로 상대가 같은 이슈면 `--wait` 는 409 다. 닫힌 이슈도 깨우지 않으므로 이 이슈가 이미 `done` 이면(충돌 수리 세션의 흔한 자리) 선행을 건 뒤 조건부로 다시 연다. 대상 말고 미완 확정 선행이 남았거나(머지 재개가 보류한다), 예측이 도는 사이 상대가 착지했으면(깨울 머지 이벤트가 이미 지나갔다) 대기를 걸지 않고 409 다.
- `--anyway` 는 예측과 무관하게 등록하고 무엇을 강행했는지 응답과 `[머지 대기]` 줄에 남긴다. `--check` 는 예측만 하고 아무것도 안 남긴다. 충돌 수리 세션의 지시문(`merge_worker.repair_prompt`)이 풀기 전에 `--check` 를 먼저 부르게 한다.
- 예측이 실패하거나 시간 예산(15초)을 넘기면 막지 않고 예전처럼 등록하며 응답에 한 줄로 밝힌다. 예측이 쓰는 트리·커밋 객체는 어떤 ref 도 안 가리켜 `git gc` 가 거둔다.

### 실패 항목 내리기와 재시도

`failed` 를 내리는 길은 `dismiss` 다(이슈 #165 사각 2). `handle_retry` 와 나란히 서지만 `wake=False` 라 워커를 깨우지 않는다. 미는 동작이 아니라 내리는 동작이기 때문이다.

확인 문구는 재시도 쪽에 붙는다. 재시도는 `spawn_worker` 로 워커를 즉시 깨우는데, 브랜치가 이미 base 에 담겼으면 빈 `--no-ff` 커밋이 생긴다(큐 28 실사례).

`waiting` 과 `approved` 를 내리는 것은 종전대로 `cancel` 의 몫이다. 어느 버튼이 그랬는지 이력에서 읽혀야 하므로 detail 글자도 갈라 둔다.

### 머지 큐 당기기(이슈 #2362)

자동 차례(approved) 요청 하나를 그 저장소 줄의 다음 차례로 당기는 길이다. 줄 안 차례의 정본은 `merge_request.bump` 칸이고 순서는 `bump DESC, id ASC` 다. SQL(`tracker.merge_req_next`)과 파이썬 정렬(워커 `_next_after`, 화면 `wait_reason`·`_sum_idle`, `merge_progress._queue_estimate`)은 같은 열쇠 `tracker.merge_lane_key` 를 쓴다. 당기지 않은 줄은 FIFO 그대로다.

`tracker.merge_req_bump` 는 approved 일 때만 조건부로 `bump` 를 그 줄 approved 최댓값 + 1 로 올린다. 그래서 나중에 당긴 것이 먼저 당긴 것보다 앞선다. 이미 보류 아닌 approved 가운데 첫째면 바꾸지 않고 「이미 다음 차례」로 답한다. `updated` 는 건드리지 않는다. 낡은 running 회수가 그 칸을 보기 때문이다.

화면 단추(`POST /merge/<id>/bump`)와 CLI(`POST /api/merge/<id>/bump`, `bin/merge-bump`)는 `merge_queue.bump` 한 자리를 나눠 쓴다. 실제로 당겼을 때만 당긴 쪽 이슈에 `[머지 큐 당김]`, 지나간 요청의 이슈마다 `[머지 큐 밀림]` 한 줄을 남긴다(같은 이슈는 한 번). 「누가」는 화면이면 「사람」, CLI 면 출처 헤더(`cli:merge-bump`, 세션 안이면 `세션 <id8>`)다. 순서만 바꾸므로 워커를 깨우지 않는다.

팀 모드는 두 경로 모두 409 「팀 모드 당기기는 아직 없다」로 거절한다. 팀 모드의 줄은 저장소가 아니라 실행기이고, 일(`work`)의 정렬을 고쳐야 맞기 때문이다(설계 `specs/2026-12-04-merge-bump-2362-design.md`).

### 즉시 push 버튼

즉시 push 는 저장소 축이다(이슈 #477 6항, 2026-09-12). push 성질은 `config.MERGE_REPOS[*]["push"]` 가 든다. `how` 는 `batch`(잡 수동 발사) 또는 `direct`(콘솔이 직접 `git push`)이고, `window` 는 근무창을 보는지다. 이 키가 없으면 카드도 그리지 않고 `handle_push` 도 거절한다(fail-closed). 대상은 폼의 `repo` 라서 라우트는 `/merge/push` 하나 그대로다.

| 저장소 | `how` | 근무창 | 동작 |
|---|---|---|---|
| `edge` | `batch` | 본다 | `batch.run_one(jid, prefix=…, mark="[수동·머지큐] ")` 로 배치 push 세션을 당긴다. 근무외나 휴일이면 경고를 띄우고 강행할 수 있다 |
| `claude` | `direct` | 안 본다 | `push_direct` 가 `git push origin main` 을 `PUSH_DIRECT_TIMEOUT` 안에서 친다 |

claude 가 창을 보지 않는 것은 개인 GitHub 라서 게이트 빌드도 팀 Discord 알림도 없기 때문이다. 창 판정의 전제가 없다. 창을 보지 않는 저장소에는 `push_window()` 를 아예 부르지 않으므로, 무관한 주말 경고도 `holiday_guard.py` subprocess 도 타지 않는다.

direct push 는 실패를 봉합하지 않는다. non-fast-forward 에 pull, merge, force 를 콘솔이 대신 치지 않고 사유를 그대로 화면에 낸다. auto-sync 훅이 수시로 커밋하는 저장소라서, 조용한 자동 병합은 사람이 못 본 충돌 해결을 만든다. direct 결과는 리다이렉트가 아니라 화면과 알림 1건이다. `batch_run` 같은 이력 행이 없어서 알림이 유일한 흔적이다.

창 판정 `push_window` 는 `push-time-gate.py` 의 `WORK_START_HOUR/WORK_END_HOUR` 를 AST 로 읽는다. import 하면 그 스크립트가 `TZ` 를 바꾸기 때문이다. 공휴일은 `holiday_guard.py` 의 rc 로 보는데, rc 가 1일 때만 휴일이다. rc 2나 크래시는 판정 실패 갈래로 가고, 판정 실패는 평일로 간주한 뒤 사유를 표기한다(fail-open).

강행은 프롬프트 첫 줄(`batch._force_push_prefix_line`)로 payload 1항(휴일 가드)을 넘긴다. 세션이 `skip_perms` 라 push 훅이 걸리지 않으므로, 그 줄이 곧 실제 push 다.

게이트 생략(`gate=skip`, #2067)은 접두 뒤에 `batch._skip_gate_suffix()` 를 붙인다. 첫 줄의 표식 `「게이트 생략」` 을 보고 edge-push 발사문 3-b 가 `bin/batch-pick` 으로 고른 머지 큐 초록 커밋을 게이트 없이 민다. 직접 갈래에는 체크박스가 없다.

대기 커밋이 0건이거나 진행 중인 push 세션이 있으면 버튼을 그리지 않는다. 대기 수 확인에 실패하면 버튼을 남긴다. 진행 중이면 서버도 막는다. 막는 자리는 머지 큐가 아니라 push 잡의 발사 게이트 `batch.push_session_idle` 이다(이슈 #2059). 그래서 머지 큐 「지금 push」, 배치 화면 「지금 실행」, 예약 회차가 한 판정으로 접힌다. 게이트가 접으면 `handle_push` 는 `?raced=1`, 배치 화면은 `?gated=<잡>` 배너로 돌려보낸다. 판정 `batch.running_push_session` 은 그 잡의 최근 이력에서 가장 최근 발사 줄을 찾는다. 접힌 행이나 실패 행은 건너뛴다. 그 세션이 목록에 있고 끝나지 않았으면 진행 중이고, 조회에 실패하면 띄운다(fail-open). 낡은 탭이나 CLI, 배치 화면이 두 번째 20분 게이트를 띄우던 구멍을 막은 것이다. 화면 길(콘솔 `/merge`)은 세션 목록을 묻지 않고 콘솔 캐시를 읽는다 — 라우트가 `console._merge_agents`(60초 안 캐시를 쓰고, 낡거나 비었으면 요청 밖 갱신만 건다 — 비어도 기다리지 않고 fail-open)를 `render_page(agents=)` 로 넘기고 `_page_parts → _push_ctx → running_push_session` 이 잇는다. 운영 콘솔이 `__main__` 이라 머지 큐가 콘솔 캐시를 직접 못 읽어서다. 발사 게이트는 그대로 그 자리에서 묻는다(이슈 #20060).

대기 커밋 수는 화면에서 `push_pending_cached`(60초 SWR, `cache.cached`)로 읽는다. GET 마다 `git fetch` 를 치지 않고, 확인 페이지만 날것으로 잰다.

이력 접두 `[수동·머지큐]` 는 `tracker._LAUNCH_DETAIL_RE` 가 읽어야 자동 정리 화이트리스트에 든다.

### 화면에 보이는 범위

화면은 활성 요청(대기, 승인, 진행, 미해소 실패) 전부와 종결된 것 중 최근 `CLOSED_SHOWN`(15)건만 그린다. `?all=1` 이면 전부 그리고, 잘린 건수는 화면이 말한다(이슈 #240 E3-15).

## `merge_rows.py`·`merge_rows_view.py`

`/merge` 머지 큐 화면(이슈 #2413 판 1·2)의 행 자료와 그리기다. 화면 꼴·갱신·시트·판은
[`console-screens.md`](console-screens.md) 「`/merge` 머지 큐 — 뼈대 다섯, 행 꼴, 시트·판」, 결정 정본은
`specs/2026-12-05-merge-queue-mockups/decisions.md`(판단 번호)다.

- **세 층.** 값 모으기(DB·`/proc`·배포 락·push 캐시)는 `merge_queue.queue_facts` 한 곳, 낱말·꼬리 고르기는 `merge_rows`,
  HTML 은 `merge_rows_view`. 시험은 층마다 따로 잰다(`tests/test_merge_rows.py` 는 사전만, `tests/test_merge_rows_view.py` 는 HTML 만).
- **꼬리 앞머리는 한 곳.** `merge_rows` 의 `tail` 에는 「큐 N · 저장소 · 」가 없고 `merge_rows_view.item_html` 이 붙인다(판단 5).
- **줄 상태 우선**(판단 34): 정지 > 확인 불가(판 2) > 도는 중 > 머지 뒤 작업 > 차례 기다림 > 쉼. 머지 뒤 작업은 명시 `--repo` 워커
  (`merge_queue.worker_lanes`)나 배포 락으로만 가른다 — `--repo` 없는 옛 워커는 모든 저장소에 참이라 쓰면 세 줄이 다 깜박인다.
  정지한 줄의 수리 행은 `repair_row`(정지 meta 의 이슈, 정지 행보다 큰 id), 그 행이 아직 없으면 수리 세션의 상태(`halt_fixing`), meta 가 없으면 「누가 세웠는지 모름」.
- **「저절로 풀리나」는 한 곳**(이슈 #20040). `merge_queue.repair_map` 이 수리 상태(`repair_state`)에 `_settle`·`_settle_waits` 로 막힌 까닭 `stuck` 을
  더하고, 머지 큐 목록, 메뉴 숫자, 정지한 줄(`merge_rows.halt_fixing`), 저장소 화면(`repo_state`)이 `self_heals`·`needs_hand`·
  `halt_repair` 로 읽는다. `repair_state` 의 키만 보고 절을 가르지 않는다 — 보류와 머지 기다림은 풀리는 것과 안 풀리는 것이 같은 키다.
- **손댈 것 실패**는 `needs_hand` 인 행만. 저절로 이어지는 실패(수리 중, 머지를 기다리는 수리, 저절로 풀리는 보류)는 도는 중·차례(`self_heals`, 이슈 #20030), 재등록됨은 오늘 끝남(`DONE_FAIL_KEYS`), 이미 들어간 실패(`landed`)는 오늘 것만 오늘 끝남, 해소됨은 오늘 머지에 묶이거나(`resolver_map`) 기본 화면에서 숨는다.
- **행 = 단추 + template**(판 2). `item_html`·`lane_html` 은 머리 단추(`.mq-row`)와 시트·판 몸통 `<template class="mq-sheet">`
  (`sheet_head` 머리 + 지금 몸통)를 싣고, 행에 상태 서명 `data-mpsig`(`row_sig`·줄 `sig` — 이미 모은 facts 의 순수 계산)를 단다.
- **조각 몸통.** `body=None` 이면 template 몸통이 빈 자리(`data-mpbody="0"`)다 — 4초 조각이 링크 재료
  (`known_refs`·워크트리 목록)를 안 치게. 옛 몸통 옮겨 심기는 `web/merge_band.js` 의 `carry` 이고, 서명이 같을 때만 옮긴다.
- 아이콘은 `ICON` 표의 이름이고(딕트 룩업이라 `icon_scan._constant_icons` 가 이 표를 읽는다), 모두 `assets/msr-icons.txt` 안이다.

## `merge_worker.py`

머지 큐의 워커다. `approved` 요청을 실제로 머지하고, 그 뒤의 워크트리 백업과 제거, 대기 세션 재개, 상주 사본 배포, push 까지 잇는다. 머지가 실패했거나, 큐가 섰거나, 워크트리가 지워지지 않았거나, 머지 뒤 배포나 push 가 이상할 때 이 절을 읽는다.

### `drain()` 의 흐름

`drain(repo=…)` 이 그 저장소의 approved 를 FIFO 로 소진한다. 줄은 저장소마다다(이슈 #1538). 그 저장소 락을 쥐고 그 저장소 행만 집으며(`tracker.merge_req_next(conn, repo)`), 확인 불가 재기와 낡은 running 회수도 그 저장소 것만 한다. 하나였던 동안 claude-home 요청 하나가 EdgeSquare 게이트 여섯 개(건당 15~26분) 뒤에서 1.5시간을 기다렸다(2026-11-06). `repo` 없이 부르면 옛 꼴·손 실행 경로라 일이 있는 저장소마다 차례로 돌고 `{저장소: 결과}` 를 돌려준다. 항목마다 세 단계를 거친다.

1. `precheck` 겹침 검사. 미커밋 변경이 머지 대상 경로와 겹치면 거절한다. 세션 작업을 덮어쓰지 않기 위해서다.
   - 저장소 선언에 `[merge] hold_paths` 가 있고 브랜치가 그 경로를 바꿨으면(`git diff <base>...<브랜치>`, 더함·고침·지움 모두) 보류한다(`hold_paths_reason`, 이슈 #20114). 겹침 검사는 무시 파일을 못 본다. claude-home 이 대화 기록을 추적에서 뺀 뒤(이슈 #20100)로는 기록을 더한 브랜치가 머지되면 산 기록이 충돌 없이 덮였고, `git merge --no-overwrite-ignore` 도 막지 못했다. 덮인 기록은 git 에 없어 되살릴 수 없으니 최종 머지 직전에 올릴 끝에서 한 번 더 잰다. 큐는 서지 않고 다음 행으로 가며 수리 세션도 뜨지 않는다. 브랜치에 base 를 머지하고 그 파일을 base 와 같게 되돌려 커밋하면 다음 tick 이 다시 집는다. 새 칸이라 아래 `[gate.skip_check]` 처럼 코드를 먼저 배포하고 선언을 넣는다.
   - 저장소 선언에 `[sync]` 가 있으면(포크) 이 검사 뒤, base 를 처음 읽기 전에 원 저장소를 따라 받는다(`run_sync`, 이슈 #2420). 게이트는 따라 받은 base 위에서 돈다. 충돌이면 게이트 red 처럼 그 저장소 줄만 서고 수리 세션이 뜬다(verdict `sync_conflict`). 수리 세션은 브랜치에 원 저장소 ref 를 merge 해 풀고 재등록한다. 큐는 충돌하더라도 브랜치가 그 ref 를 담고 있으면 따라 받기를 건너뛰고 게이트로 간다. 네트워크 실패·더티 트리·시한 초과는 `보류(k/3)` 다. 충돌인지는 명령의 종료코드가 아니라 `git merge-tree` 로 잰다. 포크의 `bin/upstream-sync` 가 「로컬과 origin 이 갈라졌다」에도 충돌과 같은 1 을 내기 때문이다.
2. `base_is_merged` 판정. 브랜치가 지금의 base 를 이미 담고 있으면 게이트를 생략하고 바로 `--no-ff` 로 머지한다.
   - 저장소 선언에 `[gate.skip_check]` 가 있으면 생략 갈래에서도 그 짧은 점검만은 큐가 직접 돈다(`run_skip_check`, 이슈 #2285). 관제소는 `bin/claude-test --only precheck` 다(발행 게이트와 짧은 점검 시험, 이슈 #20121). 큐 2015 가 게이트 생략으로 머지되면서, 등록 초록 문구(pytest 뿐)가 재지 않은 pubgate 고객사 적중을 main 에 넣었기 때문이다. base 가 브랜치의 조상이라, 점검 사이 base 가 그대로면 머지 결과 트리는 곧 브랜치 끝 트리다(auto-sync 가 끼면 3-way 가 되지만 끼어든 커밋은 이미 main 에 있던 것이라 이 브랜치의 적중을 숨기지 못한다). 그래서 브랜치 끝 sha 를 임시 워크트리(`_skip-<브랜치>`)에 파서 잰다. 초록이면 그 sha 만 `--no-ff` 로 머지하고 `[머지 완료]` 줄 끝에 `생략 점검 초록(…)` 을 남긴다. 빨강이면 게이트 빨강과 같다(큐 정지와 수리 세션, 실패 사유에 적중 `파일:줄`). 인프라 실패와 점검 뒤 브랜치 이동은 `보류(k/3)` 다. 다른 레인은 다시 돌지 않는다. 선언이 없는 저장소는 종전대로 점검 없이 머지한다. **선언 칸과 그 칸을 읽는 코드는 따로 머지한다** — 선언은 `origin/<base>` 에서 읽고 메인 체크아웃의 auto-sync 가 배포 전에 push 할 수 있어, 한 커밋에 넣으면 옛 코드가 새 칸을 「schema 밖 키」로 거절해 그 저장소 큐가 잠긴다. 코드를 먼저 배포한 뒤 칸을 넣는다. 칸을 넣는 머지 행 자신은 점검을 받지 않는다 — 큐가 그 행을 처리할 때 `origin/<base>` 에는 칸이 아직 없다. 첫 점검은 칸이 push 된 뒤의 생략 행이다(큐 2022 는 옛 갈래로 머지됐다).
3. 담고 있지 않으면 게이트를 돈다(`run_gate`, 이슈 #1137). 관제소 게이트(`bin/claude-test`)는 짧은 점검을 먼저 돌고, 지면 나머지 레인을 돌지 않고 보통 1분 만에 빨강으로 끝난다(이슈 #20121). 시험이 졌으면 머지 화면의 실패 단계가 `짧은점검` 이고 나머지가 「안 함」이다. 발행 게이트만 졌으면 실패한 번호 단계가 없어 「단계 모름」으로 서고 첫 실패 줄이 `pubgate : 실패` 다. 점검에 드는 시험과 이유는 `bin/claude-test` 의 `PRECHECK` 한 자리다. base 끝에서 detached 임시 워크트리를 파고 거기서 `git merge --no-ff <브랜치 끝> -m <큐 머지 메시지>` 로 최종 머지 커밋 M 을 미리 만든 뒤 M 을 게이트한다. 브랜치 ref 는 건드리지 않는다. 그래서 브랜치 쪽에 「Merge branch 'develop' into <브랜치>」 커밋이 생기지 않는다(옛 판은 브랜치 쪽에서 base 를 합치고 최종 머지를 또 `--no-ff` 로 해 게이트 머지 1건마다 커밋이 둘이었다. EdgeSquare 30일 64건).
4. 초록이면 메인 체크아웃의 base 가 게이트를 시작할 때의 끝 그대로일 때만 `git merge --ff-only M` 으로 올린다. base 에 들어가는 트리가 게이트한 트리 자체다. 그사이 base 가 움직였으면 `_base_move_plan` 이 가른다.
   - 끼어든 커밋이 전부 auto-sync 면 곧장 브랜치를 `--no-ff` 3-way 로 머지한다. claude-home 은 세션마다 auto-sync 가 끼어(30일에 게이트 중 base 이동 58회, 그중 auto-sync 만 25회) 그것까지 다시 게이트하면 영영 못 올라간다.
   - 그 밖이면 `보류(k/3)` 로 approved 로 되돌려 다음 처리에서 새 끝으로 다시 게이트한다. 세 번째에도 움직였으면 굶주림을 끊으려 3-way 로 머지하고, `_tree_check` 가 결정 카드를 세운다(사용자 결정 2026-10-16).
   - fast-forward 는 `GIT_REFLOG_ACTION=merge <브랜치>` 로 친다. EdgeSquare post-merge 훅이 그 값에서 회수할 워크트리 슬롯의 브랜치를 읽기 때문이다(안 맞추면 M 의 sha 가 브랜치 자리에 들어간다).
   - 게이트가 끝난 뒤 올리기 전에 브랜치가 움직였으면 올리지 않고 보류한다. M 에 없는 커밋이 머지된 줄로 기록되기 때문이다. 이 확인 뒤로 커밋 목록·3-way 머지·타임아웃 판정은 브랜치 이름이 아니라 게이트한 끝(sha)을 쓴다. 이 보류와 fast-forward 가 두 번 거절된 경우는 원격 인프라 보류와 같은 `보류(k/3)` 카운터를 쓰고, 세 번째면 경합 failed 다.
   - 게이트 초록 뒤의 보류·실패(스테이지 보류 포함)는 재시도에서 게이트를 다시 돈다. 옛 판은 브랜치를 밀어 두어 재시도가 게이트를 건너뛰었다. 받아들인 비용이다.

CLI 모드는 둘이다. `--tick` 은 timer 진입점이고 `--drain --repo <저장소>` 는 즉시 발사 진입점이다. `--tick` 은 일이 있는 저장소(`tracker.merge_req_lanes`)마다 `merge_queue.spawn_worker(repo)` 로 그 저장소 워커를 띄우고, 못 띄우면 그 자리에서 `drain(repo=…)` 을 돈다. 그 자리 drain 은 한 패스까지다. 한 프로세스 안에서 차례로 돌며 저장소마다 벽시계를 새로 재므로, 한 저장소가 행을 집었으면 남은 저장소는 다음 tick 으로 미룬다(합이 유닛 90분을 넘지 않게). 락 밖에서 회수(`reap_stale_running`)하지 않는다. 락 밖 회수는 다른 저장소의 30분 넘은 게이트를 죽은 워커의 것으로 거둔다. `--repo` 가 키 꼴 밖이거나 모르는 저장소면 rc 2 다.

### 머지 한 건은 `merge_local` 일이다 (이슈 #1155)

`drain` 과 화면 단발(`merge_queue.run`, `POST /merge/<id>/run`)은 `process` 를 직접 부르지 않고 `run_local` 을 지난다. `run_local` 이 요청 행을 `work.run("merge_local", …)` 의 일로 적고, 처리기 `_merge_local` 이 기계 몫 `merge_local_machine`(안에서 `process`)과 기록 몫 `record_merge_local` 을 차례로 부른다(이슈 #1161). 개인 모드의 기계 몫은 DB 에 곧장 쓰므로 기록 몫은 결과의 `sha` 만 채운다. 일 표의 기록 몫은 비워 둔다(두 번 돌지 않게). 머지 코드 자체는 그대로다.

- 페이로드 칸은 `request`, `repo`, `base`, `branch`, `issue`, `green` 이고, 개인 모드만 `prev_detail`(보류 알림 중복 억제용, 있을 때만)을 더 싣는다. 처리기는 페이로드가 가리키는 행이 없거나 저장소·base·브랜치가 다르면 거절한다. 쌓인 일이 그사이 다른 요청이 된 행을 밀면 안 된다.
- started 임대는 게이트 기한 + 10분(`MERGE_LOCAL_LEASE_SEC` = 1800초)이다. 처리기는 요청 행의 `merge_request.work_id` 에 자기 일 번호를 적는다. 그 기록이 실패해도 머지를 세우지 않는다.
- 끝 상태는 verdict 가 `ok` 나 `held` 면 `done`, 그 밖은 `failed` 다. 보류는 실패가 아니라 다음 tick 에 맡긴 것이다.
- 처리기는 `process` 를 모듈 전역 이름으로 부른다. `drain` 테스트 수십 개가 `merge_worker.process` 를 갈아 끼우므로, 등록 때 함수 객체를 묶으면 그 테스트가 모두 진짜 머지를 탄다.
- 일 하나 안에서는 `_spec` 이 저장소마다 처음 한 번만 탐침(`config.merge_repo(key, fresh=True)`)하고 그 뒤는 사본을 준다(`_JOB_SPECS`). 한 머지가 precheck·`_process`·수리·보관에서 `_spec` 을 여러 번 부르는데, 부를 때마다 git 과 DB 쓰기가 붙었다. 일 밖에서는 지금처럼 매번 탐침한다.

### 확인 불가 재기 (이슈 #1155, 결정 Y14)

머지 도중 워커가 죽으면 그 `merge_local` 일은 `started` 로, 요청은 `running` 으로 남는다. 예전에는 30분 뒤 `reap_stale_running` 이 요청을 `approved` 로 되돌려 같은 머지를 다시 했고, 머지가 이미 base 에 있으면 빈 머지 커밋이 하나 더 얹혔다. 지금은 다음 워커가 `drain` 첫머리에서 그 저장소 락을 쥔 채 `settle_uncertain(conn, repo)` 을 부른다. `reap_stale_running` 은 `work_id` 가 없는 옛 행만 거둔다. 둘 다 그 저장소 것만 본다(이슈 #1538). 「락을 쥐었으니 started 는 죽은 워커의 것」은 쥔 락의 저장소에만 참이라, 저장소를 안 가르면 claude 워커가 게이트 도중인 edge 의 일을 확인 불가로 내려 edge 큐를 세운다. `work.orphan`·`expire`·`open_rows` 의 `repo` 는 페이로드 `repo` 로 거르고, 비었으면 기본 저장소로 센다.

1. `work.orphan`·`work.expire` 로 남은 `merge_local` 을 `uncertain` 으로 내린다. 만료도 `merge_local` 만이다. 다른 종류(`command` 등)는 머지 락과 무관하게 돌 수 있다.
2. `uncertain` 일마다 `_measure` 가 잰다. 요청 행이 이미 `running` 이 아니면 그 상태대로 일을 정리하고, `merged` 면 대기 재개도 부른다(행을 `merged` 로 적은 뒤 재개 전에 죽은 경우).
3. 아직 `running` 이면 잣대는 하나다. 요청 브랜치 끝이 로컬 `<base>` 의 조상이면 `merged`(늦은 확인 로그·알림·`wait:merge` 재개·이슈 조정자 사건), 아니면 `failed`(이유: 실행기가 머지 도중 멈췄다)다. 다시 머지하지 않는다.
4. 잴 수 없으면(등록이 막힘, 메인 체크아웃에 `MERGE_HEAD` 가 남음, git 이 답을 못 함) 일은 `uncertain` 그대로 두고 그 저장소만 세운다. 다른 저장소 큐는 돈다. 서는 방식은 게이트 red 정지와 같은 갈래(상태를 안 건드리고 건너뜀)다. 잴 수 없는 일마다 요구 알림(`blocked`) 「머지 확인 불가」를 한 건 낸다. dedup 키가 일 id(`merge_uncertain:<일 id>`)라 다음 drain 은 다시 울리지 않는다. 알림이 없으면 그 저장소 큐가 tick 보고 한 줄만 남기고 소리 없이 선다.

사람이 푸는 길은 `POST /merge/<id>/uncertain-clear`(`clear_uncertain`, 명령줄로는 `bin/console post /merge/<id>/uncertain-clear`)다. 먼저 다시 잰다. 사람이 메인 체크아웃을 정리했으면 진실대로 `merged`·`failed` 로 정리한다. 그래도 잴 수 없을 때만 일을 `cancelled` 로 풀고 요청을 `failed` 로 내린다. 풀기가 늘 `failed` 면 base 에 들어간 머지를 실패로 적고 `wait:merge` 후속도 안 깨운다. 화면의 줄과 단추는 evolving-ui 트랙 몫이다.

### `precheck` 거절의 종류

`precheck` 거절도 종류로 가른다(이슈 #165). 반환은 `(사유, terminal)` 이고 기본은 `terminal=False` 다. 이것은 held 로, 요청을 `approved` 로 되돌려 다음 tick 에 맡긴다.

유일한 예외가 브랜치 부재다. held 의 전제는 "사람이 정리하면 풀린다"인데, 브랜치가 없을 때는 그 전제가 거짓이다(등록 이슈가 닫혔으면 풀 사람이 없다). held 로 두면 5분마다 영구 재시도하고 봉쇄도 알림도 없어 증상이 조용하다(큐 #23 이 3일 걸렸다). 그래서 브랜치 부재만 `failed` 로 내리고, 수리 세션은 띄우지 않는다. 브랜치가 없으면 워크트리에서 고칠 대상이 없기 때문이다.

새 사유는 기본값(held)으로 두고, "사람이 할 수 있는 일이 정말 없나"가 참일 때만 terminal 로 올린다. terminal 이 넘치면 상시 수정 파일 하나가 큐를 죽인다.

> **주의** 새 호출부는 반환값을 반드시 언패킹한다. 언패킹하지 않아도 죽지는 않지만, `if reason:` 이 통과값 `(None, False)` 를 truthy 로 받아 통과를 보류로 뒤집는다. 지금 안전한 근거는 production 호출부가 `merge_worker.process` 한 곳뿐이라는 사실이다(독립 리뷰 I4).

### 머지 실패의 종류와 저장소별 정지

머지 실패도 종류로 가른다.

- 충돌(`conflict`)은 그 브랜치만 버리고 다음 항목으로 간다.
- 게이트 red(`gate_red`)는 base 조합 자체가 의심스러우므로 그 저장소의 큐를 세운다. #170 전에는 큐 전체를 세웠다. 저장소가 늘어난 뒤로 전역 정지는 claude-home 의 red 가 EdgeSquare 머지를 얼리는 결합이 되는데, 이 판은 그런 결합을 만들지 않기로 했다.
- 예상하지 못한 예외는 그 항목만 `failed` 로 내리고 계속한다. 예전에는 drain 이 통째로 죽어 영구 봉쇄였다.

정지는 verdict 를 내는 `process` 가 건다. 그래서 `drain` 을 거치지 않는 수동 경로 `POST /merge/<id>/run` 도 같이 지켜진다. 정지는 `setting.merge.halted`(기본 저장소)와 `setting.merge.halted.<repo>`(그 외)에 남고, 사람이 `/merge` 에서 그 저장소의 '정지 해제' 를 누를 때까지 간다(`merge_worker.halt_key`). 해제 경로는 종전 `POST /merge/resume` 에 `?repo=` 만 더했다. 사람이 풀 때까지 남기는 것은 timer 와 등록, 승인이 5분 안에 큐를 다시 깨우기 때문이다.

충돌과 게이트 red 는 둘 다 `launch_repair` 로 수리 세션을 띄운다. 수리 세션은 develop 을 만지지 않고, 워크트리에서 고쳐 재등록한다.

게이트가 진 테스트를 한 번 더 돌려 넘기면(claude-test, 진 것이 1~3건일 때) 출력에 `[<게이트>] <레인> flaky · <테스트> · 처음 사유: <한 줄>` 줄이 남는다(처음 사유는 처음 판 실패 절의 첫 `E` 묶음이고 200자로 자른다 — 이슈 #1973, 머지 워커는 이 꼬리를 떼고 테스트 이름만 센다). 초록 게이트마다 `_process` 가 그 줄을 `merge_flaky` 표에 적고(`_record_flaky` — 같은 요청의 재게이트는 한 번으로 센다, 기록 실패는 머지를 세우지 않는다), 한 테스트가 30일 안에 3번이면 이슈를 한 번 올린다(`FLAKY_ISSUE_AT`·`merge_flaky_issue`, 이슈 #1322).

### 저장소는 요청 행이 정한다

저장소는 행이 정한다(이슈 #170). 옛 판은 `REPO = EDGE_REPO_PATH` 모듈 상수라서 claude-home 브랜치를 등록하면 EdgeSquare 에서 찾지 못하고 항상 "브랜치가 없다"로 내려갔다. 큐 37 `i167-console-rail` 실측으로는 12:01 등록, 즉시 실패 알림, 12:05 손 머지 순이었다. 결과물은 멀쩡한데 알림이 거짓말을 했고, 큐를 우회하니 백업도 빠졌다.

지금은 `merge_request.repo` 를 `config.MERGE_REPOS` 에 비춰 경로, base, 게이트 명령, `gate_cwd`, 판정 marks, 슬롯 유무를 전부 끌어온다. 모르는 키는 terminal 실패다. 기본값으로 눕혀서 밀면 오타 하나가 claude-home 브랜치를 EdgeSquare `develop` 로 보낸다.

### 머지 뒤 워크트리 백업과 제거

머지가 성공하면 `archive_after_merge` 가 워크트리를 백업한 뒤(git 이 모르는 것만, `worktree_archive`) 안전하면 제거한다. 안전 점검은 넷이다.

- 경로
- 체크아웃 브랜치
- 그 워크트리로 도는 dev 슬롯(`bin/dev-ls`, 확인이 안 되면 거절)
- 미머지 커밋

슬롯 점검은 `MERGE_REPOS[*]['slots']` 가 참인 저장소에서만 돈다(#170). `bin/dev-ls` 가 애초에 없는 저장소에서는 '모르니 거절' 이 상수가 되어, 백업만 서고 제거는 영영 되지 않는다.

### 머지 뒤 대기 세션 재개

머지가 끝나면 `_resume_waiters`(이슈 #262)가 돈다. 성공 갈래(정상, 타임아웃-커밋잔존)의 끝에서 `batch.resume_on_merge` 로 `wait:merge` 후속을 자동 발사한다. 깨울 대상은 머지된 이슈의 자식과, 그 이슈를 확정 선행(`issue_dep`, proposed=0)으로 건 후행이다(이슈 #1184 — `--dep` 만 걸고 부모를 비운 사슬이 후보 0건으로 조용히 안 떴다). 다른 미완 선행이 남은 대기자와 `hold` 판은 띄우지 않고 `[머지 재개 보류]` 로그에 사유를 남긴다. 끝에 두는 것은 백업과 트리 검사 뒤라야 깨어난 세션이 머지된 develop 을 보기 때문이다.

트리 검사(`_tree_check`)는 게이트를 돌린 트리와 머지한 트리가 다를 때 경고를 낸다. 게이트한 M 이 있으면 머지 커밋의 트리를 M 의 트리와 잰다. M 으로 fast-forward 했으면 늘 같으니, 다른 것은 3-way 로 물러난 머지뿐이다. 그 경고를 이어받을 자식(`wait:merge` 대기 세션이나 `hold` 보류 세션)이 있으면 자식 로그로 보내고, 없으면 머지된 원 이슈에 `[결정 필요]` 카드를 세운다.

재개 오류는 머지 실패가 아니다. 오류를 삼키고 `[머지 재개 실패]` 로그만 남긴다.

### 잔존 워크트리 재시도 스윕

잔존 워크트리 재시도 스윕은 이슈 #280 이 더했다. 제거는 원래 머지 직후 한 번뿐이라서, 슬롯이 떠 있어 건너뛴 워크트리를 다시는 보지 않았다(실측 i137 9일).

지금은 `--tick` 마지막 단계의 `sweep_leftover_worktrees` 가 최근 14일(`LEFTOVER_DAYS`) `merged` 행 중 워크트리가 남은 것을 `archive_after_merge(retry=True)` 로 다시 민다.

- tick 당 10건까지다(`LEFTOVER_LIMIT`). 후보마다 `bin/dev-ls` 가 돌기 때문이다.
- 머지 뒤에 새 커밋이 얹힌 브랜치는 손대지 않는다.
- 건너뛴 사유는 이슈 로그에 적지 않는다. 5분마다 같은 줄이 쌓이기 때문이다. 사유는 tick 보고의 `leftovers.reasons` 로만 남는다.

큐를 타지 않은 워크트리(push 게이트의 `batch-gate-*`, CI 수리 커밋 0건)는 이 스윕 밖이다. 그런 워크트리는 그 세션의 payload 가 스스로 지운다.

### 보류된 수리 재집기

보류된 수리 재집기는 이슈 #959 가 더했다. `launch_repair` 가 산 세션 가드에 막히면 `[머지 수리 보류] <브랜치> (큐 <id> · <제목>)` 만 남기고 돌아간다. 그런데 그 세션이 등록 직후 닫으면 실패를 맡을 주체가 없었다(실측 큐 645, 보류 10초 뒤 세션 종료, 하루 방치).

지금은 `--tick` 마지막 단계의 `sweep_held_repairs` 가 최근 3일(`HELD_REPAIR_DAYS`) `failed` 행 중 보류 뒤 재개 줄이 없고 같은 브랜치 재등록도 없는 것을 고른다. 그리고 가드(`clear_for_launch`)를 조용히 먼저 묻는다.

- 아직 산 세션이 있으면 로그도 알림도 없이 다음 tick 을 기다린다. 사유는 tick 보고의 `held_repairs.reasons` 로만 남는다.
- 가드를 통과하면 `[머지 수리 재개]` 를 적은 뒤 보류 때의 판정으로 `launch_repair` 를 다시 부른다.

재개 줄이 그 행을 대상에서 빼므로 재집기는 한 번뿐이다. 재개 뒤 다시 보류되면 그때 다시 대상이 된다. tick 당 2건까지다(`HELD_REPAIR_LIMIT`).

### 머지 뒤 상주 사본 배포

머지 뒤 상주 사본 배포는 이슈 #705 에서 사용자가 결정했다(2026-09-21). `drain` 의 루프가 끝난 뒤 `_deploy_after_drain` 이 이번 패스에서 성공한 저장소마다 `MERGE_REPOS[*]['deploy']` 의 명령을 한 번 친다. claude-home 은 `bin/deploy-console` 이고, edge 는 키가 없어 돌지 않는다. EdgeSquare 머지는 관제소 상주 사본을 낡게 만들지 않기 때문이다.

그 전에는 머지와 배포를 잇는 코드가 한 줄도 없어 코드 반영이 사람 기억에만 달려 있었다. 실측으로 #703 이 09-20 22:17 에 머지되고 09-21 06:00 에 배포됐는데, 그 39시간 동안 신규 모듈 `issue_triage.py` 가 배포 사본에 아예 없었다. 발견 경로도 그물이 아니라 사용자 질문이었다.

패스당 한 번만 치는 이유는 `deploy-console` 이 `console.service` 와 `subexec.service` 를 재시작해 보고 있는 화면이 끊기기 때문이다. claude-home 은 2026-09-20 하루에만 커밋이 46건이었고, 받아들인 비용은 "머지마다 한 번"까지다.

배포를 배포 락 안에서 치는 이유는 덜 자명하다. `deploy-console` 은 배포 자리의 `*.py` 를 파일 단위 `cp` 로 덮으므로, `merge_worker.py` 는 새것인데 `tracker.py` 는 옛것인 창이 열린다. 그 창에 timer 나 등록 발사가 새 워커를 띄우면 두 버전이 섞인 채 돈다. 락이 하나였을 때는 그 락을 쥔 채 배포해서 새 워커가 `acquire_lock()` 에서 나갔다. 락이 저장소마다가 된 뒤로(이슈 #1538) 저장소 락은 그 창을 못 닫는다. claude 배포 도중에 edge 워커가 뜰 수 있다. 그래서 장치가 셋이다.

- 배포는 `~/.watchdog/merge-deploy.lock` 을 `LOCK_EX` 로 쥔 채 친다. 최대 `DEPLOY_LOCK_WAIT_SEC`(60초) 기다리고, 못 잡으면 배포 실패 갈래로 알리고 배포하지 않는다.
- 워커 진입점(`main` 의 `--drain`·`--tick`)은 DB 를 열기 전에 그 락을 `LOCK_SH | LOCK_NB` 로 잡아 보고 곧바로 놓는다. 못 잡으면 배포 중이라 아무것도 안 하고 나간다. drain 내내 쥐지 않는 이유는 쥐면 claude 배포가 한 시간짜리 edge drain 을 기다리기 때문이다. 진입점은 지연 import 하는 모듈(`batch`·`coord`·`issues`·`repos`·`merge_queue`)을 미리 싣는다.
- 이미 도는 다른 저장소 워커는 함수 안의 지연 import 로 새 판 파일을 실을 수 있다. 배포는 끝나면 세대 표식(`~/.watchdog/merge-deploy.stamp`)을 올리고(rc 와 무관하게, 헬스체크 실패는 `cp` 뒤다), `drain` 은 다음 행을 집기 전마다 표식과 배포 락을 본다. 바뀌었으면 패스를 접고(`out["redeployed"]`) 락을 놓은 뒤 그 저장소 워커를 새로 띄운다.

배포 호출을 `main()` 으로 올리면 안 된다. 사람이 손으로 친 `bin/deploy-console` 은 이 락 밖이다.

옛 단일 락(`~/.watchdog/merge-worker.lock`)은 바깥과의 계약이라 지우면 안 된다. 이 파일을 EX 로 잡는 쪽이 저장소 밖에 있다. `watchdog-personal/team-143/edge-follow/edge-follow` 는 개인 큐가 도는 동안 로컬 develop 을 안 움직이려고 `flock -n` 으로 잡고, EdgeSquare `bin/nightly-full` 의 `take_merge_lock` 은 무거운 레인 동안 EX 로 쥔다. 그래서 `acquire_lock(repo)` 는 저장소 락(EX)보다 먼저 옛 락을 `LOCK_SH | LOCK_NB` 로 잡고, 돌려준 락(`RepoLock`)이 닫힐 때까지 두 fd 를 함께 쥔다.

- 저장소가 다른 새 워커끼리는 SH 를 함께 쥐어 서로 막지 않는다.
- 새 워커가 하나라도 돌면 바깥 쪽과 옛 코드 워커의 EX 는 못 잡고 비켜선다. 한 체크아웃에 쓰는 쪽이 둘이 되지 않는다.
- 바깥 쪽이 EX 를 쥐면 새 워커는 저장소를 가리지 않고 비켜선다(None). nightly-full 이 쥔 동안은 claude 줄까지 선다. 알려진 잔여이고, 고칠 자리는 이 저장소가 아니라 EdgeSquare 쪽이다(nightly-full 이 `merge-worker.edge.lock` 을 잡는다).
- 저장소 락을 못 잡으면 SH 도 곧 놓는다. 남기면 그 프로세스가 사는 동안 바깥 EX 가 막힌다.

이 변경을 싣는 배포는 옛 락을 EX 로 쥔 옛 코드 워커가 치므로, 그 워커가 끝날 때까지 새 워커는 비켜선다.

배포 실패는 큐를 세우지 않는다. 머지는 이미 끝난 사실이다. 또 `deploy-console` 의 유닛 드리프트 게이트(`bin/units check`)는 새 유닛 템플릿이 든 머지마다 정상적으로 실패하는 물건이라, 그것을 정지 사유로 쓰면 큐가 자기 기능을 추가할 때마다 선다. 대신 알림 1건과 머지된 모든 이슈의 로그 한 줄(`[배포]`/`[배포 실패]`)로 남긴다. 알림 종류는 `blocked` 다. `merge` 는 2026-09-13 부터 통지라 배지 밖으로 빠지기 때문이다.

수동 경로 `POST /merge/<id>/run` 에는 배포가 달리지 않는다. 그 경로는 콘솔 HTTP 스레드라서, 배포가 콘솔을 죽이면 그 응답이 영영 오지 않는다.

### 워커를 `systemd-run` 으로 띄우는 이유

같은 이유로 `spawn_worker` 의 발사 방식이 바뀌었다(이슈 #705, 독립 리뷰 C1). 옛 판은 `setsid` + `Popen` 이었는데, `setsid` 는 세션만 옮기고 cgroup 은 떼지 못한다. 그 자식은 `console.service` 의 cgroup 에 남고, 그 유닛은 `KillMode=control-group` 이다(라이브 실측 2026-09-21).

그래서 배포가 콘솔을 재시작하는 순간 워커가 자기 배포에 죽는다. 그러면 `deploy-console` 의 헬스체크 네 단(도달, 본문 마커, 아이콘 폰트, 셸 자산)도, 워커의 이슈 로그와 `blocked` 알림도 통째로 돌지 않는다. 하필 `cp` 와 재시작 뒤에서 죽으므로, 침묵하는 실패가 "라이브가 낡음"에서 "라이브가 깨짐"으로 옮겨 간다.

지금은 `systemd-run --user --collect` 로 자기 유닛에 띄운다. 선례는 `issue_triage._spawn` 이고, 처음 이 방식을 쓴 옛 `nightly.kick` 은 #742 에서 걷었다.

- 유닛 이름은 짓지 않는다. systemd 가 `run-p<PID>-i<ID>` 를 붙이므로(실측) 연속 등록이 "이미 있는 유닛"으로 깨지지 않는다. 같은 저장소의 동시 실행은 `flock` 이 이미 막는다.
- argv 는 `merge_worker.py --drain --repo <저장소>` 다(이슈 #1538). 부르는 쪽(등록·승인·재시도·깨우기·정지 해제·확인 불가 풀기·`--tick`)이 그 행의 저장소를 넘긴다. 저장소를 모르면(`spawn_worker()`) 일이 있는 저장소마다 하나씩 띄운다.
- 환경은 접두 넷(`WATCHDOG_`, `OPS_SVC_`, `NTFY_`, `JIRA_`)만 골라 넘긴다. `systemd-run` 은 호출자 환경을 물려주지 않으므로, 옮기지 않으면 워커가 조용히 다른 tracker DB 를 본다.
- 기동 실패는 `setsid` 로 폴백하지 않는다. 폴백하면 방금 닫은 창이 조용히 다시 열린다. 등록은 이미 사실이므로 timer 가 5분 안에 회수한다.
- 대신 기동 실패 사유(rc, `systemd-run` stderr, 예외)를 콘솔 stderr 로 낸다. 사유는 `console.service` journal 에 남고(`journalctl --user -u console | grep spawn_worker`), 성공은 조용하다.
- 유닛에는 `RuntimeMaxSec=90min`(`WORKER_RUNTIME_MAX`)을 단다. `merge-worker.service` 의 `TimeoutStartSec` 과 같은 값이라 두 진입점의 안전망이 갈리지 않는다(테스트가 대조한다, 이슈 #708).

### 배포와 push 결과의 기록

성공한 배포의 로그 한 줄은 `주의:` 가 아닌 마지막 줄(요약)로 시작하고, `주의:` 경고는 「주의 N건 — …」로 덧붙인다(`_deploy_headline`). 꼬리의 끝 줄을 그대로 쓰면 성공이 실패처럼 읽혔다.

배포 실패와 push 실패 알림은 한 건이지만, 그 패스의 머지를 번호로 전부 든다(5개가 넘으면 「외 N건」). 본문 200자 안에 출력 꼬리의 끝부분을 맞춘다(`_with_tail`).

### 함정: 락이 닫는 창은 새 워커뿐이다

배포 락이 닫는 창은 새 머지 워커뿐이다. 같은 `cp` 창을 `batch.service`, `watch.timer`, `issue-remind.timer` 도 지나가는데 거기에는 보호가 없다. 창이 밀리초라 확률은 낮지만, "락이 창을 닫았다"로 읽으면 안 된다.

### 머지 뒤 자동 push

머지 뒤 자동 push 는 이슈 #777 에서 사용자가 결정했다(2026-09-28). 배포 다음 단계로 `_push_after_drain` 이 이번 패스에서 머지된 저장소마다 `git push origin <base>` 를 한 번 친다. 켜는 것은 `MERGE_REPOS[*]['push']['after_merge']` 이고, `how="direct"` 인 저장소에서만 효력이 있다(`after_merge_push`). 지금은 claude-home 만 켜져 있다.

그 전에는 push 길이 `/merge` 의 버튼과 `/sync` 뿐이라서 머지된 작업이 로컬 main 에만 쌓였다. 실측으로 원격이 이틀 넘게 44커밋 뒤처져 있었다. 세션 종료 때 밀던 `sync-push.sh` 훅은 2026-05-13 에 뺐다. 그 훅은 "Hook cancelled" 로 자주 진입에 실패했다.

배포 뒤에 치는 이유는 상주 사본 반영이 먼저라서다. 끊긴 원격에 `PUSH_TIMEOUT_SEC`(120초)까지 매달려도 배포는 늦지 않고, 배포가 실패하거나 예외를 내도 push 는 따로 돈다.

봉합하지 않는 것은 화면 버튼과 같다. non-fast-forward 면 pull, merge, force 없이 git 이 거절한 말을 그대로 싣는다. 실패는 큐를 세우지 않고 `blocked` 알림 한 건과 머지된 모든 이슈의 `[push 실패]` 로그로 끝난다. 밀린 커밋은 다음 머지의 push 가 함께 올리거나 사람이 `/merge` 의 버튼으로 올린다.

`run_push` 가 `merge_queue.push_direct` 를 부르지 않고 같은 명령을 따로 치는 이유는 `merge_queue` 가 이 모듈을 import 하기 때문이다(순환). 무인 실행이라 `GIT_TERMINAL_PROMPT=0` 을 준다. 수동 경로 `POST /merge/<id>/run` 에는 배포처럼 달리지 않으므로, 그 길로 들어간 머지는 다음 자동 push 나 버튼이 올린다.

테스트에서는 conftest 의 autouse `_isolate_merge_push` 가 `run_push` 를 스텁으로 덮는다. 진짜 push 는 `_REAL_RUN_PUSH` 에 임시 저장소 spec 을 넘겨서만 부른다.

### 머지 뒤 작업 `on.merge` (이슈 #1155)

push 다음 단계로 `_hooks_after_drain` 이 이번 패스에서 머지된 저장소마다 한 번 `batch.run_merge_hooks` 를 부른다. 순서는 배포 → push(direct) → `on.merge` 이고 락 안이다(하위 설계 3 의 8.2). 상주 사본과 원격이 먼저 머지를 받고, 훅은 그 결과를 본다. 배포·push 와 달리 깃발로 거르지 않고 머지가 있는 저장소 전부를 넘긴다.

- 선언 `command` 작업은 기본이 분리 유닛이 아니라 워커 프로세스 안에서 `work` 의 `command` 일로 돈다. 워커는 이미 분리 유닛이다. 분리 실행을 타면 `lock = true` 작업이 워커가 쥔 flock 을 다시 잡으려다 늘 못 잡는다. 락 안에서 도는 동안 그 저장소의 다음 머지는 기다린다 — 짧은 작업, 그리고 머지 줄을 막아야 하는 `lock = true` 작업이 이 길이다.
- 오래 걸리는 작업은 선언에 `detach = true` 를 적는다(이슈 #2380 — 공개 레포 발행 `bin/publish --push` 는 그때 24~30분이라, 락 안에서 돌면 패스마다 그 저장소 머지 줄이 25분 막혔다. 그 발행은 이슈 #20121 에서 3시간마다 도는 주기 작업으로 옮겼다 — [`deploy.md`](deploy.md) 「3시간마다 발행」). `on.merge` 의 `command` 에만 쓰고 `lock = true` 와 함께 쓰지 않는다(선언 오류). 흐름은 셋이다.
  - **세우기** — 락 안의 `run_merge_hooks` 는 그 작업을 돌리지 않고 대기만 세운다(`_arm_merge_hook`: `hook_due` 를 지금으로, 머지된 이슈 번호를 `batch_job.hook_issues` 에 더한다). 보고 줄은 「대기 — 머지 줄 락 밖에서 돈다」다.
  - **띄우기** — `drain` 이 락을 놓은 **뒤** 그 패스에 머지가 있었으면 `batch.fire_merge_hooks` 가 대기를 선점하고 묶인 이슈 번호와 함께 분리 유닛(`batch.py --repo-job … --issues 1,2`)으로 띄운다. 보고는 `out["hooks_fired"]` 다. 워커가 그 사이 죽었거나 아래처럼 미뤄진 대기는 배치 tick(`run_due` 의 `_merge_hooks_due`)이 줍는다.
  - **겹치지 않기·묶기** — 자식(`run_repo_job`)은 작업 실행 락 `LOCK_DIR/repo-job.<행 id>.lock` 을 도는 내내 쥔다. 띄우는 쪽은 그 락을 잡아 보고, 잡혀 있으면(앞 실행이 돈다) 대기를 그대로 둔다. 그동안 들어온 머지는 같은 대기에 이슈 번호가 더해져, 앞 실행이 끝난 뒤 그때의 `origin/<base>` 로 한 번 돈다. 자식이 락을 못 잡으면 명령을 안 돌리고 대기를 되살린다(되살리기마저 지면 실패로 남겨 알린다). 자식은 실행을 마치고 락을 놓은 뒤 `fire_merge_hooks` 를 한 번 불러, 그사이 묶인 대기를 tick 을 기다리지 않고 바로 띄운다. 띄우는 쪽은 선언을 다시 재서 `detach` 가 빠졌으면 대기를 버린다(이제 락 안 작업이다).
  - 락 밖 발사로 뜬 자식(묶인 이슈가 있다)은 늘 이 머신에서 돈다. 화면에서 손으로 누른 실행(묶인 이슈 없음)은 종전 갈래 그대로다 — 실패는 「배치 실패」. 실패 신호는 락 안 훅과 같다(`_report_merge_hook_failures` — 「머지 훅 실패」 알림 한 건과 이슈마다 로그 한 줄, 「배치 실패」는 따로 없다). 이 작업은 이제 그 저장소 머지와 겹쳐 돈다 — 머지 뒤 상태를 꼭 락 안에서 봐야 하는 작업에는 쓰지 않는다.
- 선언에 새 키를 들이는 판은 자기 머지 패스에서 그 선언을 쓰지 못한다. 그 패스의 워커는 배포 전에 뜬 옛 코드라, 머지된 선언의 새 키를 「schema 밖 키」 선언 오류로 보고 그 저장소의 머지 뒤 작업을 **전부** 건너뛴다(보고 줄 「선언을 쓸 수 없어 머지 뒤 작업을 건너뛰었다」, 이슈 #2380 의 `detach` 가 2026-12-04 그렇게 공개 발행을 한 번 빠뜨렸다). 빠진 작업은 다음 머지 패스가 그때의 `origin/<base>` 로 돌아 메운다. 기다릴 수 없으면 배치 화면에서 그 작업을 손으로 한 번 돌린다. 그 워커는 판정도 「선언 오류」로 `executor_repo` 에 적는다. 그래서 다음 배치 tick(`sync_repo_jobs` 의 `repos.probe`, 10분 주기)이 새 코드로 다시 잴 때까지 그 저장소가 `MERGE_REPOS` 에서 빠진다. 그동안 `merge-request` 는 그 키를 「모르는 저장소」로 거절하고, 머지 워커 tick 도 그 저장소를 재지 않는다(같은 날 23:52~00:00, 8분).
- 훅 실패는 머지 실패가 아니다(8.3). 큐를 세우지 않고, 알림 한 건과 머지된 이슈마다 `[머지 훅 실패]` 로그를 남긴다. 로그 한 줄(300자)과 알림은 detail 을 머리(`종료 N`)와 출력 꼬리로 줄인다(`repo_jobs.brief`·`fail_line`) — 실패 이유는 출력 끝에 서서 앞에서 자르면 진행 줄만 남는다(이슈 #2379). 그래서 머지 뒤 명령은 마지막 줄에 이유를 싣는다(`bin/publish` 의 「판정 · 빨강 — … · 이유: …」).
- 수동 경로 `POST /merge/<id>/run` 에는 배포·push 처럼 달리지 않는다.

## `state_backup.py`·`bin/backup-state`

관제소 상태 저장소의 야간 백업이다. 무엇을 담고, 어디에 두고, 언제 실패로 보는지 알아야 할 때, 또는 백업을 고치거나 복원할 때 이 절을 읽는다.

### 왜 생겼나

이슈 #531 의 2026-09-12 실측에서 시작했다. `~/.watchdog` 12GB 는 통째로 gitignore 인데, 타이머 15개 중 백업이 0개였고 crontab 도 비어 있었다. 존재하던 유일한 사본은 `tracker.db.bak-i146`(2026-08-21, 972KB 로 그때 5.2MB 의 19%) 한 장뿐이었다. 타워가 죽으면 이슈 474건, `issue_log` 3,548행, 리포트 423건, 머지 요청 350건, 프로젝트 판본 80건이 그날로 사라질 상황이었다.

### 담는 것과 담지 않는 것

담는 것은 "DB 와 DB 가 가리키는 본문 전부"이고, 목록의 정본은 `sources()` 다.

- `tracker.db`
- 본문 트리 다섯: `files`(43개 44M), `reports`(424개 91M), `meetings`(167개 7.4M), `memos`(6개), `project-files`(1개)

이 저장소는 전부 "메타는 DB, 본문은 파일" 구조다(`issue_file.py`, `issue_report.py` 머리말). DB 만 담으면 행은 살아 돌아오는데 링크가 전부 죽는다. 리포트 423행이 열리지 않는 상태는 "백업이 있다"보다 나쁘다.

트리 경로는 그 본문을 쓰는 모듈의 상수를 그대로 읽고, 복제하지 않는다. 그래서 경로가 옮겨져도 따라가고, 테스트에서는 `conftest.py` 의 기존 autouse 격리가 백업 그물에도 그대로 걸린다. 대가는 `ui` 결합이다.

캐시는 담지 않는다. `code-cache` 2.7G, `spk-*` 7.5G, `docs-stale` 773M 은 전부 재생성물이다. 담는 순간 백업이 12GB 가 되어 아무도 돌리지 않는다.

### 목적지는 원본과 다른 물리 디스크

목적지는 원본과 다른 물리 디스크다(2026-09-13 전환, 사용자 결정). 초판은 `~/.watchdog/backup` 이었는데 원본과 같은 NVMe 라서, 막는 것이 실수로 지운 경우와 논리적 손상뿐이었다. 디스크 고장은 막지 못했으니 백업의 첫 번째 용도가 빠져 있었던 셈이다. 지금은 `/srv/watchdog-backup`(`/dev/sda2`, 여유 819G)이고 원본은 `/dev/nvme0n1p1` 이다.

경로만 보고는 같은 디스크인지 알 수 없다(둘 다 `/` 밑일 수 있다). 그래서 `backup()` 이 매번 `st_dev` 를 재서 `meta.json` 의 `same_device_as_source` 에 남기고, 같으면 CLI 가 경고한다. 첫 백업에서는 경고까지만 한다. 견줄 기준선이 없기 때문이다(「퇴화 판정」).

디렉터리는 운영자가 만들어 둔다. 디렉터리가 없을 때 조용히 홈으로 떨어지는 폴백은 두지 않았다. 그 폴백이 곧 "같은 디스크로 되돌아감"이기 때문이다. 같은 이유로 유닛에 `ConditionPathIsDirectory=` 도 붙이지 않았다. condition 실패는 systemd 가 성공으로 세는 '건너뜀'이라서 백업이 조용히 0건이 된다.

### 복사 방식과 검증

DB 는 `cp` 가 아니라 sqlite backup API 로 뜬다. WAL 이라서 메인 `.db` 만 복사하면 `-wal` 에 있는 최신 쓰기를 놓친다(`bin/backfill-decisions._dry_run_copy` 와 같은 처방). 사본은 뜬 뒤 곧바로 `journal_mode=DELETE` 로 한 파일에 닫는다. 그러지 않으면 스냅샷에 `-wal` 과 `-shm` 이 남고, 그 둘을 손으로 지우면 커밋된 페이지를 잃는다.

검증 없이는 백업이라 부르지 않는다. DB 는 셋을 함께 본다.

1. `PRAGMA integrity_check`
2. 원본과 행 수 대조. 원본을 읽기 트랜잭션 안에서 먼저 센다. DB 는 살아 있어서, 한 세션 안에서 `issue` 가 472에서 474로 늘었다. 뜬 뒤에 다시 세면 그 사이 쓰기 때문에 어긋나 "가끔 틀리는 검사"가 된다.
3. 기대한 표의 결손. 표가 없으면 세어지지 않으므로 따로 본다.

대조 표는 DB 마다 다르다(콘솔 `VERIFY_TABLES`, 팀 서버 `SERVER_VERIFY_TABLES`). 겹치는 표가 없는 목록을 들이대면 행 수 대조를 아예 받지 않는다.

트리는 사본 쪽을 걸으며 원본과 크기를 맞춘다. 방향이 중요하다. 복사 뒤 새로 들어온 파일이 사본에 없는 것은 정상이지만, 사본에 있는 파일의 크기가 다르면 찢어진 복사다.

하나라도 어긋나면 디렉터리를 통째로 지우고 예외를 던진다. 반쯤 담긴 스냅샷은 "목록엔 있는데 열면 없는" 최악이라 남기지 않는다.

예외는 "복사 도중 원본에서 사라진 파일" 하나다. `copytree` 는 통째 성공 아니면 통째 실패라서, 04:00 에 누가 리포트 한 장을 지우면 그 한 장 때문에 이미 성하게 뜬 `tracker.db` 사본까지 같이 버려진다. 사라진 항목은 그 트리 리포트의 `vanished` 에 적고 요약에도 `사라짐 N개` 로 내보낸 뒤 계속 간다. 가르는 기준은 예외 타입이 아니라 "지금 원본에 그게 있나"다. 권한 오류처럼 원본이 멀쩡한데 못 담은 것은 종전대로 치명이다.

### 덮어쓰지 않기와 정리

백업은 절대 덮어쓰지 않는다. 같은 날 두 번째 실행은 `<날짜>-2` 형제를 만든다(`worktree_archive._alloc_archive_dir` 과 같은 규칙). 덮어쓰기로 만들면 재시도가 안전망을 자기 손으로 부순다.

`prune` 은 디렉터리 mtime 이 아니라 `meta.json` 의 `backed_up_at` 으로 판정하고, 판정 근거가 없으면 지우지 않는다. 좁힌 갈래는 딱 하나다.

- `meta.json` 이 아예 없고 보존 창보다 오래된 자리는 SIGKILL 이나 정전으로 죽은 회차라 지운다. 지우지 않으면 147MiB 짜리가 한 장씩 영영 쌓인다.
- `meta.json` 이 없어도 보존 창 안이면 남긴다. 지금 도는 회차일 수 있다. `backup()` 은 다 담은 뒤에야 meta 를 쓰므로 보존 창이 곧 그 보호막이다.
- `meta.json` 이 있는데 읽지 못하는 자리는 종전대로 영영 보존한다. 사람이 둔 것일 수도 있어 나이로 가를 근거가 없다.

`BACKUP_DIR` 밖은 보지 않는다. 목적지를 옮긴 뒤에도 옛 자리 `~/.watchdog/backup` 은 남아 있는데, 형제까지 훑기 시작하면 운영자가 확인하기 전에 사라진다.

스냅샷 옆의 복원 레시피 `RESTORE.md`(아래 「복원」)는 `meta` 에서 파생된다. 손으로 나열하면 트리를 하나 더 담은 날 그것만 레시피에서 빠지고, 복원한 사람은 빠졌다는 사실조차 모른다.

### 퇴화 판정

퇴화는 초록으로 내보내지 않는다(`degradations()`). "담긴 했는데 반쪽"이 0으로 나가면, 리포트 423행이 열리지 않는 상태가 '백업이 있다' 로 몇 달 지나간다.

판정은 절대 기대치가 아니라 회귀다. 기준선은 이 설치가 이미 담아 본 것, 곧 남아 있는 다른 스냅샷 전부의 합집합이다. 사유는 둘이다.

- `sources()` 에 여전히 있는데 이번에는 담지 못한 원본
- 이전에는 다른 디스크였는데 이번에는 아닌 목적지

갓 깐 관제소(`memos/` 도 `reports/` 도 아직 없다)에는 기준선이 없어 조용하다. 절대 기대치로 재면 매일 밤 빨개지고 아무도 보지 않는 경보가 된다.

기준선이 최신 한 장이 아니라 합집합인 이유가 있다. 최신만 보면 경보가 다음 밤에 저절로 꺼진다. 내일의 기준선이 오늘의 퇴화한 스냅샷이기 때문이다. 그 사이 14일 prune 이 본문 트리를 든 마지막 사본을 걷어 간다.

퇴화한 회차는 정리를 통째로 건너뛰고 종료코드 1로 끝난다(`bin/backup-state`). 그래서 성한 사본이 발밑에서 사라지지 않는다. 경보는 원본이 돌아오거나 `sources()` 에서 은퇴할 때 스스로 꺼진다.

### 복원

복원 레시피 `RESTORE.md` 는 스냅샷마다 `backup()` 이 `meta.json` 을 쓴 직후 같은 디렉터리에 쓴다(`state_backup._restore_md`). 명령은 그 스냅샷의 `meta["sources"]` 에서 뽑으므로, 고른 스냅샷 안의 `RESTORE.md` 가 그 회차의 정본이다. 아래는 그 레시피가 내는 순서다.

1. 스냅샷을 고른다. 자리는 `/srv/watchdog-backup/<날짜>` 이고, 같은 날 두 번 돈 회차는 `<날짜>-2` 형제다. 최신은 이름이 아니라 `meta.json` 의 `backed_up_at` 으로 가른다(`state_backup.latest()` 와 같은 기준).
2. 관제소를 멈춘다. `systemctl --user stop console.service subexec.service` 와 `systemctl --user stop batch.timer` 두 줄이다. 도는 채로 덮으면 상주 콘솔이 옛 연결을 쥔 채 새 파일에 쓴다.
3. 지금 DB 를 옆으로 치운다. `~/.watchdog/tracker.db` 를 `tracker.db.before-restore` 로 옮기고 `tracker.db-wal` 과 `tracker.db-shm` 을 지운다.
4. 스냅샷의 DB 를 원래 자리로 복사한다. 레시피에는 `cp <스냅샷>/tracker.db <원본 경로>` 한 줄이 있다. 사본은 `journal_mode=DELETE` 로 닫힌 한 파일이라 `-wal` 과 `-shm` 을 같이 옮길 필요가 없고, 관제소가 열면 다시 WAL 로 돌아간다.
5. 본문 트리를 합친다. 트리마다 `cp -rn <스냅샷>/<트리>/. <원본>/` 한 줄이고 뒤 주석에 파일 수와 바이트가 붙는다. `-n` 이라 사본에 없는 최신 파일은 남는다. 통째로 되돌리려면 대상 디렉터리를 먼저 치운다.
6. 2단계에서 멈춘 유닛 셋을 `systemctl --user start` 로 다시 띄운다.

적용 확인: 6단계로 유닛을 띄우기 전에 잰다. 띄운 뒤에는 새 쓰기가 들어와 행 수가 달라질 수 있다. 복원한 `tracker.db` 에서 `PRAGMA integrity_check` 가 `ok` 이고, `VERIFY_TABLES` 다섯 표(`issue`, `issue_log`, `issue_report`, `merge_request`, `project_rev`)의 행 수가 그 스냅샷 `meta.json` 의 `sources` 아래 `tracker.db` 항목 `rows` 와 같다. 백업할 때 사본을 잰 것과 같은 검사다.

되돌리기: 관제소를 다시 멈추고 `tracker.db.before-restore` 를 `tracker.db` 로 되돌린 뒤 띄운다. 본문 트리는 `-n` 합치기라 있던 파일을 덮지 않았으므로 되돌릴 것은 사본에서 새로 들어온 파일뿐이다.

### 이 백업이 막지 못하는 것

여전히 같은 호스트다. 타워 자체가 사라지는 시나리오는 다른 호스트로 옮기는 단계가 따로 있어야 막는다.

실패해도 알림이 없다. journal 과 종료코드가 사람이 보는 유일한 창구다. `OnFailure=` 유닛이나 감시 점검 추가는 아직 없다.

## `worktree_archive.py`

머지된 워크트리를 지우기 전에 git 이 모르는 변경을 백업하는 모듈이다. 워크트리 백업이 어디에 있는지, 왜 `git worktree remove` 가 막혔는지, 손으로 워크트리를 정리하려면 어떻게 하는지 알아야 할 때 이 절을 읽는다.

### 백업과 정리

`archive()` 는 git 이 이미 아는 것(커밋된 파일)은 담지 않고, dirty 와 untracked 만 `~/.watchdog/worktree-archive/<날짜>-<브랜치>/` 로 옮긴다. 복원 레시피 `RESTORE.md` 를 같이 둔다. `prune()` 이 만료분을 정리하고(기본 `PRUNE_DAYS`=5일), 머지 워커의 `--tick` 마다 편승해 돈다.

이슈 #280(2026-09-02)이 세 가지를 정했다.

- 보존은 5일이다(`PRUNE_DAYS`, 사용자 결정). 복원이 필요했던 건이 0건이라 창을 줄였다.
- diff 는 바이트로 담는다(`_git_bytes`). develop 에 비UTF-8 파일이 실재해서, 텍스트 strict 디코드가 i210 과 i212 백업을 죽였다. `errors="replace"` 로 고치면 패치가 망가져 `git apply` 가 거부하므로, 텍스트가 아니라 바이트다.
- `find_archive(branch, sha)` 가 같은 시점의 백업을 찾는다. 그래서 잔존 워크트리 재시도 스윕이 tick 마다 백업을 새로 뜨지 않는다.

### 큐를 타지 않는 손 정리

큐를 타지 않고 손으로 정리할 때는 CLI 를 쓴다.

```bash
python3 worktree_archive.py <워크트리> [--base develop] [--issue N]
```

나머지 인자는 워크트리에서 유도한다. 백업이 끝난 뒤에 `git worktree remove` 를 치면 아래 가드를 통과한다.

적용 확인: `~/.watchdog/worktree-archive/<날짜>-<브랜치>/` 에 백업과 `RESTORE.md` 가 생긴다.

되돌리기: 그 디렉터리의 `RESTORE.md` 레시피로 복원한다. 백업은 `PRUNE_DAYS`(5일)가 지나면 `prune()` 이 지우므로, 복원은 그 안에 한다.

### 삭제 지점 가드

삭제 지점은 `hooks/worktree-archive-guard.py`(PreToolUse Bash)가 지킨다. 백업 없는 `git worktree remove` 를 차단하고, 대상 경로를 해석하지 못하면(`$(…)`, 변수, `xargs`, `bash -c`) 통과시키지 않고 차단한다(fail-closed).

`ask` 가 아니라 `deny` 인 것은 bypass permissions 모드가 `ask` 를 무시하고 통과시키기 때문이다(2026-08-21 실측). 사고가 난 모드가 바로 그 모드다. 탈출구는 `ESQ_NO_ARCHIVE_GUARD=1` 이다.

가드 대상은 저장소 목록이다(`CLAUDE_WT_REPOS`, 기본 `~/git/EdgeSquare:~/.claude`). `config.CODE_OPEN_REPOS` 와 같은 모양이다. 큐가 claude-home 도 백업하게 된 이상, 그쪽 삭제 지점을 열어 두면 백업은 뜨는데 우회는 그대로 남는다(#170).

백업이 있어도 sha 가 다르면 통과시키지 않는다. 같은 이름으로 다시 판 워크트리일 수 있기 때문이다.

> **주의** 커버리지 밖의 길이 하나 있다. `rm -rf <워크트리>` + `git worktree prune` 은 가드가 잡지 못한다(2026-08-21 무백업 삭제 1건).

## `commits.py`

이슈가 어떤 커밋으로 이뤄졌는지 기록하고 이슈 화면에 커밋 링크를 거는 모듈이다. 커밋 카드의 링크나 수집 경로를 고칠 때 이 절을 읽는다.

### 링크를 거는 규칙

링크는 sha 를 GitHub 커밋 permalink 로만 건다. 브랜치 ref 는 origin 에 없지만, 머지된 커밋은 push 뒤 origin 에 있기 때문이다.

링크의 근거는 `issue_commit.gh_repo` 에 담는 슬러그(`org/repo`)이고 URL 이 아니다. href 가 되는 값에 스킴과 호스트를 입력에서 받으면 `javascript:` 가 링크로 살아난다. 슬러그를 얻지 못하면(GitHub 가 아닌 origin, 옛 행) 종전대로 글자만 낸다. push 전이면 GitHub 에 아직 없고, 카드가 그렇게 말한다.

### 수집점과 저장 게이트

수집점은 둘이다.

- `merge_worker.process`: 머지가 성사되면 `git log base..branch` 를 걷는다. 머지 뒤에는 그 범위가 비므로 머지 전에 걷는다.
- `bin/issue-commit`: 큐를 타지 않는 커밋을 등록한다.

둘 다 `remote.origin.url` 을 같이 실어 보낸다. 그것을 슬러그로 접는 정규화기(`commits.gh_slug`, fail-closed)는 서버 한 곳에 있고, 형식의 정본은 저장 게이트(`tracker.GH_SLUG_RE`)다.

옛 행은 같은 범위를 다시 등록하면 빈 칸만 채워지고(sha, 제목, 시각은 그대로) 응답이 「링크 N건 보강」으로 그 사실을 말한다. 말하지 않으면 '한 번 더 돌려라' 가 검증할 수 없는 지시가 된다.

형식과 파서는 여기 한 벌이다(`LOG_FORMAT`, `log_argv`, `parse_log`). 저장 게이트는 `tracker.commit_add` 한 곳이고, sha 형식과 이슈 존재를 보고 (issue_id, sha) 유니크로 멱등하게 쓴다. 상한(`tracker.COMMIT_MAX`)을 넘으면 자르지 않고 거절한다. 조용한 절단은 '전부 박았다' 로 읽힌다.

## `bin/issue-commit`

큐를 타지 않는 커밋을 이슈에 등록하는 CLI 다(「`commits.py`」의 수집점 하나). git 은 CLI 쪽에서 돌린다. 워크트리는 세션마다 다른 경로에 있어 서버가 남의 저장소를 열 수 없기 때문이다. 본문은 `git log` 출력 그대로 보내고, 파싱은 서버(`commits.parse_log`) 한 벌이 한다.

## `bin/issue-new`

부모 없는 이슈를 새로 여는 CLI 다(이슈 #164). 무인 세션이 이슈를 열어야 하는데 이어 붙일 부모가 없을 때 쓴다.

### `issue-followup` 과 갈리는 이유

`issue-followup` 은 부모의 후속이라 번호가 필요하고 계보와 태그를 승계한다. 배치가 처음 발견한 실패(CI 수리 등, 옛 야간 수리도 그랬다)에는 부모가 없다. 이 CLI 가 없으면 세션이 curl 로 토큰을 직접 조립하게 되고, 그것이 토큰이 명령줄에 실리는 자리다.

### 응답 처리

302 를 따라가지 않는다. 번호가 실려 오는 곳이 `Location` 의 `?added=` 이고, 따라가면 목록 HTML 을 한 장 더 받아 최종 URL 에서 다시 캐야 한다. 번호를 읽지 못하면 성공처럼 끝내지 않고 크게 실패한다. 없는 번호로 다음 단계가 진행되면 그 뒤의 `issue-log` 가 조용히 404 를 낸다.

### `--now`

`--now`(이슈 #768)는 등록하고 곧바로 세션을 띄운다.

- S 크기만 받는다. 아니면 등록 전에 usage 를 낸다. `--owner`, `--dep` 과 같이 쓸 수 없다.
- 등록 뒤 `POST /issues/<번호>/spawn` 을 부르고 서버 평문을 둘째 줄에 그대로 낸다.
- 종료코드는 등록 기준(0)이고 발사 결과는 출력으로만 말한다. 발사 실패를 비정상 종료로 내면 호출자가 재등록한다.
- 발사 호출은 최대 90초 기다린다. 시간을 넘기면 관제소가 닿지 않았다는 말 대신 `not-confirmed: …` 를 낸다(세션이 떴을 수 있으니 이슈에서 확인하라). 응답을 못 받은 것과 요청이 전달되지 않은 것은 다른 사실이다.
- `--now` 는 파서 앞에서 뗀다(`split_now`). `parse_args` 7-튜플에 테스트가 매여 있어서다. 값 자리에 온 「--now」는 떼지 않는다.

## `bin/issue`

이슈 필드를 읽고 고치는 CLI 다. 판 경계는 필드 CRUD 까지이고, 닫기는 리포트 게이트가 있는 `issue-close` 가 정본이다.

이슈와 프로젝트 조회는 이 CLI 와 `bin/project-brief` 가 정본이다. 화면 HTML 을 `curl` 로 긁지 않는다. CLI 가 생긴 뒤에도 긁는 호출이 CLI 읽기와 비슷한 규모로 남아 있다. 긁기는 화면 markup 이 바뀌면 에러 없이 틀린 답을 낸다. 근거와 예외는 `docs/console-screens.md` 「콘솔을 **읽는** 길」에 있다.

## `bin/console`

화면 POST 를 CLI 로 보내는 범용 도구다(`bin/console post <경로> [키=값 …] [--dry-run]`). 사람 화면 전용이던 동작을 세션이 해야 할 때 이 절을 읽는다.

화면 폼과 같은 요청(본문 `token` + `X-Watchdog-Token`)을 보내고 상태와 `Location` 을 한 줄로 낸다. 302 를 따라가지 않고, 상태가 400 이상이면 exit 1 이다. 값으로 `@파일` 을 쓸 수 있고 같은 키를 반복해도 된다.

사람 화면 전용이던 POST 21종(pin, next, sched, merge auto/dismiss, batch, notifications, sessions, settings, assist, memo, meetings, projects, op)이 이것으로 닿는다. 목록은 `docs/console-screens.md` 「CLI 로 닿는 화면 POST 동작」에 있다. 라우트별 CLI 를 N개 만들지 않는다.

## `bin/subexec-claude-run`

claude-run 의 타깃 쪽 launcher 다. 타워 `~/bin/` 에 설치되고 ssh 로 불린다. 마지막 인자인 perms 슬롯은 `skip`, `plan`, `-` 셋 중 하나다. 무인 세션의 권한 모드를 고치거나, 무인 세션이 권한 요청에 막혔을 때 이 절을 읽는다.

### perms 슬롯의 계약

perms 슬롯이 `skip`, `plan`, `-` 밖의 값이면 exit 2 다. 오타가 조용히 auto 로 떨어져 무인 세션이 분류기에 막히는 것을 끊는다(이슈 #267). skip 과 plan 은 상호 배타라서 슬롯 하나를 나눠 쓴다. 동시 지정은 `claude_run.build_argv` 가 끊는다.

무인 발사 4경로(배치, 머지 수리, `/claude-run`, ntfy)는 `skip_perms=True` 를 명시한다. 사람이 고르는 이슈 카드만 체크박스다. 체크박스의 초기 상태는 `/settings` 의 `launch.skip_perms`(공장값 해제)이고, 켜지는 것은 제출할 때 명시적으로 체크한 경우뿐이다. 자동 이어발사는 부모 세션 값만 승계하고 설정을 보지 않는다.

이렇게 정한 이유는 auto 모드가 `git status`, `bin/esq-test`, `git commit` 까지 막았기 때문이다(2026-09-02 실측 21건, 전부 플래그 없는 세션).

판 밖 발사(`handle_spawn_api`)와 그 tick 재개(`resume_on_slot`, 이슈 #768)도 같은 무인 skip-perms 발사이고, 네 경로와 달리 이슈 발사 갈래(`_auto_launch`)를 탄다. 발사 자리는 모든 경로가 같다 — 등록 저장소의 묶인 경로(`repos.launch_cwd`)이고, 못 풀면 띄우지 않고 거절한다(이슈 #1155). 옛 설정 `launch.cwd` 와 폴백 상수는 걷었다.

`tests/test_unattended_perms.py` 가 `run_claude` 호출부마다 `once=True` 또는 `skip_perms`/`perm_mode` 명시를 소스 스캔으로 강제한다.

### 대가와 운영 함정

bypass 세션에서는 전역 `permissions.ask`(Artifact 발행, `git reset --hard`)가 통과된다. 그 컨펌은 이 4경로에 기계 강제가 없으므로 프롬프트 규율(공리 2)만 남는다.

머지 수리 세션은 워크트리가 없으면 발사하지 않고 알림을 보낸다. 홈 폴백은 폐지했다.

저장소의 이 스크립트를 고치면 `cp` 로 `~/bin/` 에 다시 깔아야 한다. `bin/deploy-console` 이 드리프트를 잡아 멈춘다.

## `tests/live/*.mjs`

pytest 가 줍지 않는 손 게이트다. 브라우저가 있어야 잴 수 있는 드래그와 폭을 Playwright 로 잰다. 2026-09-24 실측으로 `tests/live/*.mjs` 17개와 `.py` 게이트 3개가 있고, 이 문서가 이름을 든 것은 그중 아홉이다. 돌리는 법은 전부 `tests/live/README.md` 에 있다. 달력 하네스 넷(`calendar-drag`, `calendar-grid`, `calendar-issue`, `calendar-width`)은 판 G 부터 `plugins/google/live/` 에 있고 돌리는 법은 같은 README 에 있다.

이 절이 다루는 다섯은 다음과 같다.

- `drag-buckets.mjs`: 순서와 구획
- `calendar-drag.mjs`: 달력 칸
- `track-drag.mjs`: 간트 취소(이슈 #149 — 로드맵 절은 #2348 판 3 로 화면이 걷혀 죽었다)
- `calendar-grid.mjs`: 주/일 시간 그리드
- `calendar-width.mjs`: 달력 세 뷰 × 15폭의 가로 넘침(256행). 이슈 #169 가 세웠고 #172 가 기준선을 절대 0으로 되돌렸다.

나머지 넷(`calendar-issue.mjs`, `keys.mjs`, `plan-reorder.mjs`, `ux-beta.mjs`)도 같은 README 에 각자 있다.

> **주의** 변이 테스트의 원복은 메모리에서 한다. `git checkout` 은 '변이 이전' 이 아니라 '커밋 이전' 으로 되돌려 그 판의 수리를 통째로 날린다(2026-08-21 실측).

## `server/share.py`

팀 서버의 미리보기 공유 장부다(이슈 #20059 판 4 작업 1). 표 `relay_share` 한 행이 공유 하나이고 시각은 epoch 초다. 손님을 받는 문지기
(`server/relay.py`)가 이 모듈로 행을 읽어 손님 표로 바꾼다. 바뀐 행은 변경 일지(`team_change`)에 남기지 않는다 — 공유는 서버만 아는 상태다.

- **종류와 기한** `person`(받는 사람 하나)·`team`(켜진 팀원 모두)은 1·7·30일, `link`(로그인 없는 링크)는 1·7일이고 쓰기를 못 고른다
  (`add` 가 `Bad` 로 거절한다). 링크 값은 `secrets.token_hex(16)` 을 평문으로 둔다 — 목록에서 주소를 다시 보여야 하고 7일이면 죽는다.
- **읽기는 닫힘 쪽이다** — `for_viewer`·`by_link`·`alive`·`touch` 는 `webauth._light_connect()` 로 열고, DB 를 못 열거나 오류가 나면 None·False 다.
  주인이 꺼졌으면 산 공유가 아니고, 사람 공유는 받는 사람이 꺼져도 죽는다. `for_viewer` 는 사람·팀만 본다(링크는 `by_link`).
  돌려주는 행은 표 칸 열둘에 `owner_login` 을 더한 것이다.
- **같은 대상은 바꿔 끼운다** — 같은 주인·열쇠·종류·받는 사람이면 새 행을 만들고 옛 행을 지운다(`replaced`). `add` 는 기한 지난 행을 모두 쓸어 낸다.
- **켜진 사람만 낸다** — `add` 가 쓰기 잠금 안에서 주인과 받는 사람을 다시 본다. 세션을 확인한 뒤 꺼진 주인의 행이 남으면 다시 켤 때 되살아난다.
- **쓰기는 트랜잭션 안팎 어디서나** — `db.tx` 는 중첩을 거절하므로 `_write` 가 이미 열린 `tx` 를 알아보고 그대로 쓴다. `people_srv.delete` 가 같은 `tx`
  안에서 `drop_person` 을 부르고(주인이거나 받는 사람인 행을 지운다), 혼자 불러도 된다.
- **로그에 안 남긴다** — 열쇠와 링크 값은 어떤 로그에도 쓰지 않는다. 이 모듈은 아무것도 출력하지 않는다.
- 고리 규칙은 `server/relay.py` 머리와 같다 — `from server import webauth` 꼴로 싣고 속성은 부를 때만 읽는다(`tests/test_server_share.py` 가 각 모듈을 먼저 싣는 새 파이썬으로 잰다).

## `watchdog-personal/claude_accounts/` 의 `claude_usage.py`·`claude_usage_page.py`·`bin/claude-account`

Claude 계정 사용량 화면과 계정 전환 도구다. 이 머신의 Claude Code 로그인을 다른 등록 계정으로 바꾸거나, 사용량 화면의 계정 상태(활성, 유실)를 읽어야 할 때 이 절을 읽는다.

### 자격증명을 다루는 규칙

이 머신 `~/.claude` 자격증명은 읽기만 한다. refresh 가 refresh token 을 회전시켜 Claude Code 세션 로그인을 깨뜨릴 수 있기 때문이다. 같은 uuid 의 전용 계정이 있으면 이 머신 항목은 숨긴다. 사용량은 `cache.cached("claude-usage")` 로 3분 SWR 캐시한다.

전환(이슈 #284)은 복사가 아니라 이동이다. refresh token 이 회전하므로 한 체인은 한 곳에만 있어야 한다.

- 현재 로그인은 같은 uuid 의 풀 디렉터리에 파킹한다. 그런 디렉터리가 없으면 이메일 앞부분을 이름으로 쓴다.
- 대상은 홈으로 옮기고 풀에서 지운다.
- `~/.claude.json` 은 `oauthAccount` 만 교체한다.

순서는 대상 검증, 파킹, 이동이다. 그래서 실패해도 홈은 그대로이고, 이동이 실패하면 파킹을 되돌린다.

파킹과 이동은 Claude Code 의 refresh 잠금(`~/.claude/.oauth_refresh.lock`, `~/.claude.lock`, mkdir 방식, stale 60초) 안에서 한다. 갱신 도중에 갈면 새 토큰이 버려지고 파킹본이 죽는다.

### 풀 디렉터리의 상태

자격증명이 비어 있고 `.claude.json` uuid 가 홈과 같은 풀 디렉터리는 활성이다. 이 머신이 쓰고 있는 계정이고, 화면은 홈을 읽기 전용으로 본다. uuid 가 다르면 손 `/login` 으로 덮인 유실이고, 화면이 재등록을 안내한다.

Login expired 뒤(이슈 #814)에는 refresh 가 `invalid_grant` 로 거절되면서 Claude Code 가 홈을 빈 토큰으로 비운다. 그 자리는 「유실」로 보인다. 그 상태에서 전환하면 파킹 없이 대상을 넣고, 죽은 계정 이름과 재등록 명령을 결과에 낸다.

### 계정 전환하기

1. 카드의 「전환」(hard op `claude-switch`, `/confirm` 경유)을 누르거나 `bin/claude-account switch <이름>` 을 친다. 이 머신의 Claude Code 로그인이 등록 계정으로 바뀐다(`/login` 대체).

적용 확인: `~/.watchdog/claude-switch.log` 에 한 줄(시각, 대상, ok/refused/error, 요약)이 남는다. Claude Code 는 요청마다 `.credentials.json` 의 바뀜을 보므로(2.1.258 fs.watch, 2.1.285 mtime), 돌고 있는 세션도 다음 요청부터 새 계정을 쓴다.

되돌리기: 원래 로그인은 풀에 파킹돼 있으므로, 같은 명령에 원래 계정 이름을 넘겨 다시 전환한다.

한도 임박 알림, 오늘 타일, 다른 머신 전환은 이 판 밖이다(등록은 사용자 확정 시).
