# 구성요소 노하우

> 이 파일(`components.md`)은 관제소(`tools/watchdog`)의 파일마다 무슨 책임을 지는지, 고칠 때 무엇을 조심해야 하는지를 모은
> 문서다. 모듈이나 화면을 고치기 전에 Claude 세션이 읽는다. `tools/watchdog/CLAUDE.md` 의
> `## 구성요소` 표에서 2026-09-06 에 분리한 SOT 다. 글로벌 "CLAUDE.md 200줄 초과 분리" 룰 때문이었고,
> `ui.py` 행 한 줄이 3천자를 넘겨 200줄을 다시 넘긴 것이 계기였다. 처음 옮길 때는 본문을 옮기기만 하고
> 문장은 고치지 않았다. 2026-10-12 에 이슈 #1027 로 절 구조와 문장을 다시 썼다. 새 노하우는 그 파일의
> 행이 가리키는 SOT 가 있으면 그쪽에, 없으면 이 문서의 해당 절에 이어서 적는다. 화면 계약은
> [`console-screens.md`](console-screens.md), 이슈 조정자는 [`coordinator.md`](coordinator.md), 감시와
> 알림 경로는 [`monitoring.md`](monitoring.md) 에 있다.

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
| `bin/db-move` 가 읽는 DB 연결 출처 표(dev 슬롯 발견·143 팀 서버 표)를 본다 | 「`plugins/edgesquare/dbconn.py`」 |
| 세션이 DB 를 읽는 CLI(`bin/db`)나 연결 옮기기(`bin/db-move`)를 고친다 | 「`bin/db`·`bin/db-move`·`esq_dbclient.py`」 |
| DB 화면의 SSH 터널, 다리가 내려갈 때 터널이 내려가는 길, 세션 읽기 길(`POST /dbbench/api/read`)을 고친다 | 「#### dbbench」 표의 `dbb_tunnel.py`·`dbb_api.py` 행 |
| 세션이 '끝났다'를 판정하는 상태 어휘와 tmux 창구 파싱을 찾는다 | 「`claude_run.py`」 |
| tmux 조회가 console 이 아니라 dispatch 에 있는 이유를 안다 | 「`dispatch.py`」 |
| 세션을 띄우고 읽는 일이 구동기로 갈리는 자리, 둘째 구동기가 지킬 계약을 확인한다 | 「`driver.py`」 |
| 세션이 일 하나를 다른 구동기의 일꾼에게 맡기는 `side-run` 의 고르기, 다시 하기, Claude 일꾼을 고친다 | 「`siderun.py`」 |
| 이슈 계보, 세션 이벤트, 발사 원장 `bg_launch`, owner 축의 저장 계약을 확인한다 | 「`tracker.py`」 |
| 발사 전 검사, 산 세션 거절, 발사 뒤 진행 전이, 판 밖 즉시 발사를 손본다 | 「`issues.py`」 |
| 설정 키를 새로 열거나 발사 폼 기본값이 채워지는 길을 본다 | 「`defaults.py`」 |
| `/settings` 저장 규칙을 바꾸거나 CLI 로 설정 일부만 저장한다 | 「`settings_page.py`」 |
| 데스크톱 창의 셸 문서와 칸(탭)을 낼지 가르는 서버 판정이나 셸 스크립트를 고친다 | 「한 창 여러 칸」 |
| `g` 이동 단축키의 저장과 검증을 손본다 | 「`hotkeys.py`」 |
| 프로젝트와 이슈를 잇는 규칙, 브리프 길이 검사를 본다 | 「`projects.py`」 |
| `/plan` 막대 표시와 기간, 마감 드래그를 고친다 | 「`plan.py`」 |
| 구글 캘린더 미러의 동기 규칙을 바꾸거나 일정이 사라진 원인을 찾는다 | 「`plugins/google/calsync.py`」 |
| 일정 달력 보기의 블록 드래그, 날짜 미지정 트레이, 칸 줄 상한을 고친다 | 「`plugins/google/calendar_page.py`」 |
| 이슈 첨부를 내주는 방식을 바꾼다 | 「`issue_file.py`」 |
| 세션에 주는 첨부 그림의 크기나 줄이는 방법을 바꾼다 | 「`imgcap.py`」 |
| HEIC 사진을 JPEG 로 바꾸는 길을 고친다 | 「`heic.py`」 |
| 이슈 화면에서 세션에 글을 보내는 순서, 답 조각, 지금 줄·붙박이를 고친다 | 「`sessionchat.py`」 |
| 프로젝트 첨부의 저장 위치와 삭제를 본다 | 「`project_file.py`」 |
| 닫기 뒤 세션 정리 예약과 `--keep-session` 의 동작을 확인한다 | 「`bin/issue-close`」 |
| 후속을 이어붙일지 새 이슈로 낼지, 대기 표식을 무엇으로 걸지 정한다 | 「`bin/issue-followup`」 |
| 통합검색의 갈래, 접두 문법, 점수, 대화 갈래를 바꾼다 | 「`search.py`」 |
| 본문 색인이 무엇을 언제 짓는지, 질의가 어떻게 매기는지, 흘려보내기 기여자를 본다 | 「본문 색인(`indexer.py`·`textindex.py`·`searchstream.py`)」 |
| 지난 대화 발화 캐시가 무엇을 버리고 남기는지 본다 | 「`talk.py`」 |
| 심볼 색인의 실패 처리, 조회 순위, 상속 추적을 본다 | 「`symbols.py`」 |
| 배치 잡과 스케줄, tick 편승(재개, 결정, 정리, CI 수리)이 왜 떴는지 또는 안 떴는지 따진다 | 「`batch.py`」 |
| 배치 세션·자동 수리 이슈의 줄이 왜 막힘인지, 어느 화면에 서는지, 막힘 알림이 왜 갔는지 따진다 | 「`autorepair.py`」 |
| 야간 풀테스트와 매뉴얼 낡음 트랙이 지금 어디서 도는지 찾는다 | 「143 으로 옮긴 두 트랙」(`batch.py` 안) |
| 회신 초안 체류 알림과 Studio 라이선스 감시의 판정 규칙과 `ok` 값을 본다 | 「사람 기억에 걸린 트리거 — `plugins/google/mail_drafts.py`·`plugins/edgesquare/studio_license.py`」 |
| 일일 브리핑(개시, 마감)의 수집, note.json, 렌더, 발행을 고치거나 리포트가 이상할 때 | 「`plugins/google/briefing.py`」 |
| 관제소가 다른 PC 에 있을 때 DB 를 여는 길, 끊김과 다시 잇기, 작은 읽기 사본을 고친다 | 「DB 문과 다리」 |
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
| `config.py` | 점검 대상, 임계, env 상수(OPS_SVC_BASE, 임계치, 유닛 목록)를 둔다. 개인 상수와 플러그인 상수(home 15, Claude 계정 4)는 판 C 가 각 플러그인으로 냈다(`test_config_has_no_home_constants`).<br>사이트마다 다른 상수(바인드와 포트, 관제소 주소, 인증서 자리, code-server, 바깥 플러그인 경로, 켤 플러그인, 알림 발송처, 기본 머지 저장소)는 env, `site.toml`, 중립 기본값 순으로 값을 받는다(이슈 #1050). `sitecfg` 는 `import` 가 아니라 같은 디렉터리에서 경로로 싣는다. diff-report 가 이 파일을 sys.path 없이 싣기 때문이다. 머지 저장소 행은 등록 표(`repo`·`executor_repo`)와 저장소 선언에서 짓는다(`config.repos()` — 각 저장소 base 에 머지된 `.watchdog/repo.toml` 사본을 `repos.spec_of` 로, 머신마다 다른 값은 site `[repos.<키>]` 덮기로). 등록 표 읽기가 쓰는 쪽과 겹쳐 찢어지면 잠금을 지키는 읽기로 한 번 더 읽고, 그래도 못 읽은 빈 조립은 캐시하지 않는다. 실행 경로(`merge_repo(key, fresh=True)`)는 조립이 비었어도 등록 표에 키를 다시 물어 탐침한다(이슈 #1155). 플러그인 `merge_repos.py` 는 P2(#1155 Task 11)가 퇴역시켰다(`test_layer_boundary.py::test_plugins_ship_no_merge_repos`). 기본 머지 저장소는 site `merge.default_repo` → 켜진 등록 행의 첫 키다. 이 값은 머지 줄·정지 키·push 기준선에만 쓰고 이슈의 저장소를 정하는 데는 안 쓴다(이슈 #20179, 읽는 자리는 `tests/test_no_default_judge.py` 의 허용 목록이 못 박는다). 행의 `github` 키(`"<org>/<repo>"`)에서 `gitlog.GH_TO_KEY` 를 짓는다.<br>판 B(이슈 #1051)가 더한 것: 이 관제소를 쓰는 사람 `ME_NAME`·`ME_EMAIL`(`[me]`, 브리핑 작성자 필터와 회의록 메일 참조), 드로어 바로가기 `SITE_LINKS`(`[[links]]`), 핵심 자체 점검의 상태·결과 자리 `SELFCHECK_STATE_PATH`·`SELFCHECK_SNAPSHOT_PATH`. 목록 키(`legacy_urls`, `code.repos`, `notify.sinks`)는 문자열 하나도 받고, 그 밖의 형은 `SiteError` 로 기동을 거부한다(단 `[[links]]` 줄은 예외 — 틀린 줄만 빼고 `SITE_LINK_BAD` 에 까닭을 적어 콘솔은 뜬다).<br>판 C(이슈 #1052)가 더한 위치 상수 넷: `WD_DIR`(이 파일의 디렉터리 — 저장소든 배포 사본이든 코드가 도는 자리), `CLI_BIN`(`[paths] cli_bin` 을 펴지 않은 글자 그대로, 비면 `WD_DIR/bin`), `CLI_ROOT`(`CLI_BIN` 의 부모 — 프롬프트와 안내문의 플러그인 스크립트 경로), `DEPLOY_DIR`(`[paths] deploy_dir` 글자 그대로, 비면 배포 사본 없음).<br>경로 접두 `BASE_PATH`, 쿠키 `Secure` 여부 `COOKIE_SECURE`(적지 않으면 거짓), GitHub 로그인 설정 `GITHUB_LOGIN`(서버 모듈이 읽는다). 접두가 꼴 밖이거나 사이트에 옛 모드 키가 `personal` 밖의 값(곧 `team`)이면 `validate_console` 이 콘솔 `main()` 첫머리에서 기동을 거절한다(`team_mode_problem`, 이슈 #2294 — 팀 모드는 걷었고 팀 쪽은 `watchdog-server` 다). 시험용 가짜 로그인 스위치 `WATCHDOG_GITHUB_FAKE` 의 허용 조건도 여기(`github_fake_problem`)다.<br>도메인 길 응답 바꾸기(이슈 #2294 판 F): 요청 지역 접두와 함께 바깥 origin 을 심고(`set_request_base(접두, origin)` — `None` 이면 둘 다 지운다) `request_outside_base()` 가 `origin + 접두` 를 준다. `outside_rewrite`(본문)·`outside_rewrite_url`(`Location`)이 중계로 온 요청의 글 형식 응답에서 관제소 절대 주소를 도메인 주소로, 사내 전용 origin(`internal_only_origins` — code-server, 미리보기 포트, 콘솔이 `register_internal_origin` 으로 건 터미널 주소)을 `/offsite/<호스트:포트>` 로 바꾼다. 주소 뒤 글자 경계로 `:8097` 이 `:80971` 을 삼키지 않는다. 사람이 읽고 복사하는 코드와 명령의 주소는 쓴 대로 둔다(이슈 #20149) — `<code>`·`<pre>`·`<textarea>` 와 `AS_WRITTEN` 표지 짝(`ui.as_written` — 소스 줄, diff, 검색 줄) 안의 글자, `data-copy` 속성 값이다. 그 안의 여는 태그(`<a href>`)는 바꾼다. 원문 형식(`OUTSIDE_AS_IS_TYPES` — text/plain·csv·markdown)과 내려받기 응답은 통째로 안 바꾼다. 시험 `tests/test_as_written.py`. 거꿀 `outside_unrewrite`·`outside_unrewrite_body` 는 도메인으로 연 화면의 POST 가 보낸 글에서 도메인 주소를 직접 주소로 되돌린다(콘솔 `_relay_unrewrite_body` 가 라우트 앞에서 부른다). | [`deploy.md`](deploy.md) 「사이트 설정」·「서버 모듈」, [`console-screens.md`](console-screens.md) 「도메인 응답의 직접 주소」 |
| `sitecfg.py` | **사이트 설정 읽기**(이슈 #1050)다. `~/.watchdog/site.toml`(env `WATCHDOG_SITE` 가 있으면 그 경로)을 `tomllib` 로 한 번 읽어 캐시하고 `get("console.bind")` 꼴로 값을 준다. 파일이 없으면 빈 설정이고, 깨진 TOML 은 `SiteError` 로 기동을 거부한다(조용한 폴백 금지). `is_loopback` 은 TLS 바인드 규칙이 쓴다. `section("<이름>")` 은 플러그인 절 `[plugins.<이름>]` 의 사본을 준다(없거나 표가 아니면 빈 dict, 이슈 #1051). 표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다. 테스트는 루트 conftest 가 없는 파일로 고정하고 테스트마다 `reset_for_tests()` 를 부른다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `site.example.toml` | 사이트 설정의 절과 키, 중립 기본값의 정본 예시(이슈 #1050)다. 개인 값이 없다(`test_site_example_parses_and_has_no_personal_value`). 사용자 관제소의 값은 claude-home 의 `tools/watchdog-personal/site.toml` 이고 `bin/deploy-console` 이 깐다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `auth.py` | **요청의 「누구」와 쓰기 토큰 검사**다. 콘솔이 요청마다 `bind_request` 로 주체(`Principal`)를 심고 `clear` 로 지운다. 주체는 늘 개인 사람(관리자)이고 쓰기는 공유 토큰(`header_ok`·`form_ok`)이 막는다. 출처 주소로는 권한을 주지 않는다. 팀 모드의 쿠키 세션·실행기·세션·서비스 토큰 갈래는 이슈 #2294 에서 걷었고, 쿠키 세션과 GitHub 로그인은 서버 모듈 `server/webauth.py` 로 옮겼다. | `auth.py`·`people.py` 절 |
| `devdoor.py` | **직접 주소의 문**(이슈 #20757)이다. 등록한 기기만 직접 주소(8097)와 미리보기(8100)를 열게 하는 기기 표 `door_device`(쿠키 값은 sha256 만), 5분 한 번짜리 등록 코드(콘솔 메모리, 글자는 `applink.CODE_ALPHABET`), 쿠키 `wd_dev_<콘솔 포트>`(기기 `wdd_`·통과 `wds_`), 격리 문서용 표 32자, 화면용 토큰 `page_token`, 판정(`can_stand`·`active`·`who`·`public_path`·`own_token_path`)을 든다. 스위치는 설정 `door.on`(`defaults.SPECS` 밖)이고 `set_on` 은 등록한 뒤 쓴 기기가 없으면 거절한다. `who` 는 문이 꺼져 있어도 `last_at` 을 10분에 한 번 적고, 표를 못 읽으면 `sqlite3.Error` 를 올린다. | `specs/2026-12-27-device-door-20757-design.md` |
| `door_page.py` | **기기 등록 화면** `/device`(이슈 #20757)다. 직접 주소의 문이 등록하지 않은 기기의 화면 이동에 401 과 함께 내는 유일한 화면이다. 셸, 쓰기 토큰, 관제소 자산을 싣지 않는 스스로 완결한 HTML 이고 머리(`HEADERS`)의 CSP 는 스크립트와 스타일을 해시로만 연다. QR 의 코드는 주소의 `#` 뒤에서 읽고 지운다. 막고 여는 판정과 등록 처리는 `console.Handler._door_refused`·`_get_device`·`_post_device` 에 있다. | `specs/2026-12-27-device-door-20757-design.md` |
| `door_view.py` | **설정 「등록한 기기」 카드**(`/settings#sec-door`, 이슈 #20757)다. 문이 설 수 있는 관제소에만 선다. 켜고 끄기(`/settings/door/on`·`close`, 켜기는 `<details>` 확인과 기기 목록), 기기 끊기(`off`), 이 기기 등록(`POST /device`), 「코드 받기」(`web/doorcard.js` 가 `POST /api/door/code` 로 받아 QR·코드·남은 시간을 채운다)를 그린다. 도메인으로 연 카드는 직접 주소로 가는 링크를 내고 `direct_href` 로 적어 주소 바꿔 쓰기에 안 걸린다. JSON 끝점 `/api/door/<code·list·status·on·close·off·pass>` 는 `console.Handler._post_api_door` 가 받고 `pass` 는 토큰 파일의 값만 받는다. | `specs/2026-12-27-device-door-20757-design.md` |
| `tokenturn.py` | **토큰 바꾸기**(이슈 #20757)다. `turn(path)` 이 토큰 파일을 새 값으로 갈아 끼운다(`POST /api/door/rotate` 의 몸통, 토큰 파일의 값만 받는다). 심링크, 보통 파일이 아닌 것, 남의 파일은 `Refused` 다. 갈아 끼우기 앞에서 지면 옛 값이 그대로 산다. 토큰을 쓰는 쪽은 부를 때마다 파일을 읽어야 한다 — 오래 도는 프로세스가 값을 붙들면 바꾼 뒤 403 만 받는다 | `docs/deploy.md` 「직접 주소의 문」 |
| `putfile.py` | **파일을 통째로 갈아 끼우기**(이슈 #20757)다. `whole(path, mode=)` 의 몸통이 예외 없이 끝나야 그 이름이 된다. `tokenturn`·`bin/door`·`bin/fetch` 가 쓴다 | 없음(머리말이 정본) |
| `bin/door` | **직접 주소의 문을 다루는 CLI**(이슈 #20757)다. `status`·`code`·`list`·`off <번호>`·`on`·`close`·`rotate --yes`·`pass --out <파일>`. 도는 콘솔의 `/api/door/*` 에 부탁하고, 콘솔이 꺼졌으면 `status` 와 `close` 만 DB 로 직접 한다(그 주소가 이 PC 의 관제소일 때만, `config.own_console`). `close` 는 콘솔이 토큰을 거절해도 DB 로 한다 | `docs/deploy.md` 「직접 주소의 문」 |
| `bin/fetch` | **관제소의 파일이나 화면 하나를 받는 CLI**(이슈 #20757)다. `watchdog fetch <경로> [--out <파일>]`. 토큰을 머리에 싣고 작업자 PC 에서는 다리의 소켓으로 간다. 200 이 아니거나 덜 왔으면 파일을 안 만들고 rc 1, 관제소 밖으로 넘기는 302 는 안 따라간다 | 없음(머리말이 정본) |
| `people.py` | **사람 행과 사람 설정**이다. 표 `user` 의 행을 읽고 쓰는 함수(`add`·`by_login`·`bind_github`·`set_role`·`set_disabled`·`list_people`, 마지막 관리자 보호 `LastAdminError`)와 개인 사람 설정(`pref_get`·`pref_set`·`pref_clear`, 받는 키 `PERSON_KEYS`)을 가진다. 사람 행 함수는 서버 모듈(`server/people_srv.py`·`server/webauth.py`)도 부른다. 권한 표·실행기 토큰·사람별 설정 표(`user_setting`) 쓰기는 이슈 #2294 에서 걷었다. `auth` 를 import 하지 않는다. | `auth.py`·`people.py` 절 |
| `defaults.py` | 설정 레지스트리다. **설정 가능한 기본값의 SOT 는 `SPECS` 하나**다(이슈 #240 C). `Spec=(key, group, label, help, kind, options, default, validate)` 이고 kind 는 select, int, bool, text 중 하나다.<br>발사 옵션 상수(`SESSION_*`, `CTX_CHOICES`, `CTX_DEFAULT`, `parse_ctx(raw, default=)`)가 여기 살고, `issues` 의 같은 이름은 재수출이다. 달력 칸 둘(`cal.overlay_personal`, `cal.work_id`)은 판 G 부터 google 플러그인이 설정 자리(`reg.setting`)로 낸다(`cal.view` 는 판 3 에서 걷혔다).<br>판 밖 발사 넷(이슈 #768)도 여기 산다. `launch.spawn_model`, `spawn_effort`, `spawn_ctx_max`, `spawn_cap` 이고 기본은 opus, medium, 40, 2 다. 상한 선택지는 `SPAWN_CAP_CHOICES = (1, 2, 3, 4)` 다. 승인 대기열 동시 상한(이슈 #914, `launch.queue_cap`, 기본 3, 0 은 끔)과 이슈 정리자 셋(`steward.mode`, `steward.daily_cap`, `steward.focus`, 기본은 제안, 30건, 빈칸)도 여기 있다. 처리량 단계 두 키(`launch.pace` 공장값 auto — 예외, `launch.pace_room`)는 `pace` 가 읽는다(이슈 #20511 판 2).<br>**값의 차례**(잠금, 내 값, 팀 기본값, 공장값)는 `resolve_spec` 하나가 정하고 쓰는 길은 `put`·`follow_team` 이다(이슈 #20575). | `defaults.py` 절 |
| `settings_page.py` | `/settings` 화면이다. `defaults.SPECS` 를 그룹 순서로 순회해 렌더하고 저장만 한다(이슈 #189 3항 → #240 C3). 플러그인이 낸 칸은 핵심 칸 뒤에 붙는다. 「켤 때 빠진 것」(있을 때만 맨 위)과 「내 링크」 카드는 `mylinks_view` 가 그린다(이슈 #20434). | `settings_page.py` 절 |
| `merge_settings.py` | 설정 화면 「머지 큐」 절(이슈 #20168)이다. 저장소 선언을 읽어(줄 번호와 머지 게이트·내보내기 줄) 저장소마다 카드(`#merge-<키>`)를 짓고, 시점 블록에는 `batch` 가 짓는 저장소 작업 행을 싣는다. 읽기만 하고 잡 표는 `batch` 의 공개 함수로만 받는다. | [`console-screens.md`](console-screens.md) 「`/settings` 설정」 |
| `state.py` | 상태 파일 입출력과 상태 전이 판정(순수 함수). 판 C 부터 핵심이다. 감시기, 핵심 tick, 배치, 플러그인(`latest_slot`)이 같은 `load`, `save` 를 쓴다. | 아래 「공유 데이터 형태」 |
| `tlsserve.py` | **TLS 서버 부품**(이슈 #732)이다. 관제소(8097)와 미리보기(8100)가 같이 쓴다. 연결마다 첫 바이트로 TLS 와 평문을 가르는데, 이 판정을 요청 스레드에서 하므로 accept 를 막지 않는다. 평문은 같은 포트에서 308 로 https 에 돌려보낸다. 목적지는 바인드 주소이고 Host 를 되울리지 않는다. 인증서가 없으면 기동을 거부한다(`load_context_or_exit`). 단 루프백 바인드이고 인증서 파일이 없으면 `context_for_bind` 가 None 을 돌려 평문으로 뜬다(이슈 #1050). 루프백이어도 인증서가 있는데 못 실으면 거부한다.<br>`make_context` 는 실은 인증서 파일의 첫 인증서 지문을 적어 두고(`leaf_mark(cert)` — 파일을 다시 읽지 않는다, 읽는 사이 파일이 바뀌면 적지 않는다) 폰 앱 QR 이 쓴다(이슈 #20594 판 2).<br>중계로 온 요청의 `client_address` 는 `RelayAddr(스트림, 접두, origin)` 이고(`origin` 은 기본 빈 값), 콘솔은 `relay_prefix`·`relay_origin` 으로만 묻는다. | [`deploy.md`](deploy.md) 「사이트 설정」 |
| `console.py` | 웹 front-door(wg0:8097)다. 대시보드, 제어, claude-run, 세션을 맡는 상주 프로세스다. **응답 gzip**(이슈 #356)은 `_send_bytes` 한 자리에서 하고 SSE 는 명시적으로 뺀다. 중계로 온 요청이면 같은 자리(압축 전)와 `send_header` 의 `Location`, `_plugin_stream` 의 쪽마다 관제소 절대 주소를 도메인 주소로 바꾸고, 사내 전용 링크는 `/offsite/<호스트:포트>/…` 안내 화면(`offsite_page`)으로 보낸다(이슈 #2294 판 F). 이 머신의 다른 포트(세션이 띄운 서버)는 `/offsite/<스킴>/<호스트:포트>/…` 로 보내고 `offsite_route` 가 등록된 것은 `/show/` 로 302, 아니면 「열기」(POST 로 `showreg.register`)를 세운다(이슈 #20059 판 3). 설정 화면의 링크·플러그인 동작 `POST /settings/links/<동작>`·`/settings/plugins/release` 는 `_post_my_links` 가 폼 토큰을 재고 `mylinks_view.handle` 에 넘겨 JSON 으로 답한다(이슈 #20434). 바깥 도구 문 `/api/tool/<v>/<끝>`(GET·POST, 표의 `auth="tool"` 행)은 `_tool_door` 가 `tooldoor.handle` 에 통째로 넘기고 머리 셋(`tooldoor.HEADERS`)을 단다. 64KB 를 넘는 본문의 413 도 v1 오류 꼴이다. 도구 토큰 관리 `POST /api/tooltoken/<add|list|off>` 는 `_post_api_tooltoken` 이 헤더 토큰으로 받고, 원문 토큰은 `add` 의 201 답에만 싣는다(이슈 #20434 판 2). 모바일 앱 문 `POST /api/app/code`(화면 토큰 머리, 코드 하나)와 `/api/app/<link|push|seen|unlink>`(표의 `auth="tool"` 행, 16KB 상한)는 `_post_api_app_code`·`_app_door_post` 가 받는다 — 감사 줄엔 경로와 상태만 남긴다(이슈 #20594). | 「전송량을 줄이는 응답 gzip 과 셸 자산」 절, [`console-screens.md`](console-screens.md) 「도메인 응답의 직접 주소」 |
| `routes.py` | **콘솔 라우트 표**(이슈 #737)다. 경로 → 핸들러에 메타 네 칸(`auth`, `body`, `max_bytes`, `resp`)을 붙인다. `console.GET_ROUTES`, `POST_ROUTES` 를 먼저 보고 못 찾으면 옛 if/elif 사슬이 받는다. 우선순위는 정확 > 접두 > 술어이고, 겹치는 접두와 두 술어 동시 적중은 거절한다. 행동 보존 그물은 `tests/test_route_characterization.py` 골든(허용 목록 `ALLOW`)이다. | 없음 |
| `ui.py` | 화면 공통 껍데기(디자인 토큰, 부품)다. 하단 탭 `NAV` 와 2단 탭 `SUBNAV` 의 SOT 이고, `page(chrome=)` 와 `PANEL_JS`(spec §3, 요청 쿼리 `chrome=0`)도 여기 있다. 메뉴의 「바로가기」 절은 `ext_html()` 하나가 짓는다. 머리와 줄마다 `data-ext` 가 들어 「내 링크」 카드가 저장한 뒤 이 절만 갈아 끼운다(이슈 #20434). **셸 CSS/JS 는 인라인이 아니라 내용주소 자산**이다(이슈 #356, `shell.<sha12>.css`). 접힌 메뉴의 묶음(이름·차례·새 묶음·지운 묶음)은 `standing_groups`·`tools_groups` 가 내고, 한 화면이 든 묶음의 지금 이름은 `group_label_of`, 서브탭 형제는 `_team_sub` 가 내 묶음을 따른다(이슈 #20514). 내 메뉴가 빈 기본 모양은 `tools_groups(factory=True)` 로 공장 묶음이 선다. | `ui.py` 절, 「전송량을 줄이는 응답 gzip 과 셸 자산」 절 |
| `view.py` | **보기 설정**(이슈 #20317)이다. 글자 크기·테마와 대화 줄 간격·글꼴 사람 설정 다섯(`view.fz_desk`·`view.fz_phone`·`view.theme`·`view.talk_gap`·`view.talk_font`, 뒤의 둘은 이슈 #20662 로 대화 화면에만 걸린다, 설정 화면 「보기」 카드)의 정본 값(`THEMES`·`STEPS`·`LIGHT`·`SURFACE`·`TALK_GAPS`·`TALK_FONTS`)과 문서 뿌리 값 굽기다. `state` 가 `setting` 표를 읽어 접고(모르는 값은 공장값, 행 없는 키는 `unset`, 가장 늦은 `updated` 가 `at`), `root_attrs` 가 `<html>` 속성(`data-theme`·`data-scheme`·`data-fz-*`·`data-talk-gap`·`data-talk-font`·`data-view-at`·`data-view-unset`·`data-view-save`, 인라인이 서버 테마를 `data-view-srv-theme` 으로)을, `boot_script` 가 그리기 전에 기기 사본(`localStorage` `wd.view` — 못 남긴 키 목록과 맞춘 서버 시각 `srv`)과 가려 거는 머리 인라인을 낸다(더 늦게 안 쪽이 이기고, 옛 문서는 사본을 덮지 않는다). 요청마다 `ui.bind_request_view` 로 묶이고(`console` 들머리·미리 짓기 ctx), 못 읽으면 공장값이다. 표준 라이브러리만 싣는다 | `specs/2026-12-11-global-view-20317-design.md` |
| `web/view.js` | **보기 값 저장소와 보기 설정 판**(이슈 #20317, `window.wdView`)이다. 셸 번들(`SHELL_JS_PARTS`) 맨 앞 조각이라 `ui.page` 화면마다 실리고, 셸 문서(`desk.py`·`stageshell.py`)는 몸 끝에 `VIEW_JS_URL` 로 싣는다. 값 API `get`·`setTheme`·`setFz`·`setKey`(설정 화면 카드용)·`step`·`retry`·`on`(떼기 함수 리턴)·`THEMES`·`STEPS`, 대화 몫(이슈 #20662) `setGap`·`stepGap`·`bumpGap`(키 길, 알약도 띄운다)·`setFont`·`gapText`·`holdBy`(대화 면이 읽던 줄 지킴을 건다), 판 API `openPanel(단추, 끝글)`·`closePanel`·`opener`·`sum`·`themeRows`·`fontRows`. 값은 `localStorage` `wd.view` 에 먼저 쓰고 키마다 `POST /settings/save` 한 요청으로 남기며(못 남긴 키 목록 `pending`·`at`, 바로 남기기 표식 `_live=1` 에 빈 204 만 성공), 다른 창은 `storage`, 뒤로가기 캐시로 되살아난 창은 `pageshow` 로 따라간다. 테마가 바뀌면 앱 창 색(`theme-color`)도 바꾼다. 옛 `talk:fz`·`talk:theme` 는 서버 행이 없는 키만 한 번 옮기고 지운다. 입구는 `ui._view_row`(레일·드로어 바닥 줄)·`web/sheet.js` `viewHtml`(폰 메뉴 시트)·대화 면 `tune` 단추(`web/talkzoom.js`)이고, 대화 면 손잡이는 `wdView.setFz`·`setTheme` 로 남긴다. DOM 시험은 node 로 실제 인라인과 함께 돌린다(`tests/test_view_js.py`·`test_view_entry.py`). | [`console-screens.md`](console-screens.md) 「보기 설정 입구」 |
| `desk.py` | **한 창 여러 칸의 서버 몫**(이슈 #20088)이다. 요청 머리(`Sec-CH-UA-Mobile`, `Sec-Fetch-Dest`)와 질의 `desk=1`(켬 표지는 이것 하나, 쿠키는 쓰지도 읽지도 않는다, 이슈 #20219)로 셸 문서를 낼지(`wants_shell`), 첫 진입 부트를 실을지(`boot_wanted`) 가르고 셸 문서를 그린다(`render_shell`). 화면 열쇠(`screen_key`)가 셸을 내는 주소의 허용 목록이다. | 「한 창 여러 칸」 절, [`console-screens.md`](console-screens.md) 「데스크톱 한 창 여러 칸」 |
| `web/popout.js` | **따로 창 공용 부품**(이슈 #20297, `window.wdPopout`)이다. `open(href, 이름, 크기)` 는 `window.open('', 이름, 꼴)` 로 창을 먼저 잡고 `{win, how}` 를 돌려준다(막히면 null) — 빈 창이면 싣고(`opened`), 같은 화면이면 다시 싣지 않고(`same`), 다른 화면이면 그 창에 쓰던 글(`typing`)이 없을 때만 옮긴다(`moved`, 있으면 `kept`). 문서의 `a[data-popout]` 누름(머리 「따로 열기」)을 받고, 따로 창(`chrome=0`·최상위·`secwin` 아님)에서만 「다시 붙이기」(`dock` — 연 셸 → `wd-desk` 채널의 셸 → 새 창)와 채널 답(`pop-here`·`close-all`)을 한다. 따로 창이 아닌 문서는 `[data-dock]` 을 감춘다. 크기 표 `SIZES` 는 `ui.POPOUT_SIZES` 와 같은 값이다. 셸(`desk.render_shell`)·대화 면(`sessionchat.js`·`talkmenu.js`)·모든 `ui.page` 가 싣는다. DOM 없는 조각은 `pure`(`tests/test_popout.py`). | [`console-screens.md`](console-screens.md) 「따로 창」 저장소 파일 링크를 따로 창으로 여는 누름(`pure.fileWin`, `body[data-codewin]`, 이슈 #20581)과 새 창으로 여는 관제소 화면 링크(`pure.linkWin`, `body[data-linkwin]`, 이슈 #20665)도 여기서 받는다 — 둘 다 `follow` 하나를 지난다 |
| `stages.py` | **단계 지도**(이슈 #20200 판 1)다. 화면 경로를 단계 1(메뉴 화면)·2·3(이슈 안 문서)·0(칸 밖 문서)과 부모 주소·뒤로 단추 이름·꼴로 가르는 순수 모듈이다(`of(path, menu)`). `ui.page()` 가 요청 안에서 `<body>` 에 `data-stage`·`data-parent`·`data-stage-name` 을 싣고, 단계 2 이상 크롬 문서의 폰 머리 맨 앞에 뒤로 단추(`ui.stage_back_html`)를 둔다. | 「단계 지도」 절 |
| `web/backlayer.js` | **뜬 것이 쌓는 기록 한 칸**(이슈 #20682, `window.wdBack`)이다. 셸 번들 조각(`ui.BACKLAYER_JS`)이다. `modal(창)` 은 `showModal()` 바로 뒤에, `fold(details)` 는 접이에 한 번, `panel(판, 닫기, 열렸나)` 는 `hidden` 으로 여닫는 판에 여닫을 때마다 부르면 폰에서 뒤로 한 번이 그것 하나만 닫는다. 닫자마자 제출하거나 옮기는 자리는 `after(fn)` 으로 기다린다. 데스크톱에서는 아무 일도 안 한다. 새 `showModal()` 이 빠지면 `tests/test_modal_back.py` 가 진다. `panel` 의 넷째 값 `stay` 를 주면 링크를 눌러 떠나도 닫지 않는다(「아이디어」의 고르기, 이슈 #20744). | 「폰 단계 껍데기」의 뒤로 사다리 |
| `web/keep.js` | **쓰던 글을 이 기기에 남긴다**(이슈 #20683, `window.wdKeep`). 셸 번들 조각(`ui.KEEP_JS`)이다. 폼에 `data-draft="<이름>"` 을 달면 치는 대로 `localStorage` `wd.draft:<접두>:<이름>` 에 적고 다시 서면 되살린다(14일, 40개). 받아짐은 낸 폼의 답이 다른 주소로 돌려보내졌거나 스크립트가 `done(form)` 을 부른 때뿐이다 — 거절은 그 자리에서 그려야 하고, 돌려보내면 초안이 지워진다. 로그인 화면이나 관제소 밖(주소 접두 밖)으로 돌려보낸 것은 받아짐이 아니다(`pure.away`). 비밀번호·파일·숨은 칸은 적지 않는다. 폼을 스스로 끼우는 화면은 끼운 뒤 `restore(뿌리)` 를 부른다. 셸과 새로 받기는 `held(칸)` 으로 남긴 칸을 묻는 셈에서 뺀다. 그물 `tests/test_keep_js.py` |
| `web/stageback.js` | **단계 뒤로 단추 동작**(이슈 #20200 판 1)이다. 셸 번들(`SHELL_JS_PARTS`)의 `FRESH_JS` 바로 앞 조각이라 `ui.page` 를 쓰는 화면마다 실리고 `window.wdStage`(`go`·`pure`)를 연다. 폰 머리 `a.stg-back` 누름(문서 위임)과 대화 면 「‹」(`web/sessionchat.js` 가 넘긴다)이 `go` 를 쓴다 — 알림 판 안이면 판을 닫고, 같은 출처 앞 화면(`S.ref`)이 있으면 `history.back()`, 바로 들어왔으면 링크(부모)로 `location.replace`. 실릴 때 이 화면 이름(`data-stage-name`)을 sessionStorage `wd.stage.names`(접두 뗀 주소 열쇠, 50개)에 적고, 단추 이름을 앞 화면 이름으로, 바로 들어온 `#dec…`·`#d<번호>` 이슈 문서면 주소·이름을 결정으로 바꾼다. 실릴 때 이 화면의 들어온 곳을 `S.ref`(같은 출처 앞 화면의 앱 주소, 바로 들어왔으면 빈 값)·`S.hash`(들어올 때의 조각)로 연다. 폰 정보↔대화 면 넘기기(`location.replace` — `web/swipe.js` `faceGo`, `talkview.INFO_GO_JS`)는 넘긴 면의 referrer 가 형제 면이라, replace 하는 쪽이 옮기기 직전 제 들어온 곳을 sessionStorage `wd.stage.swap`(`{to, ref, hash}`)에 넘기고(`S.swap`) 받은 면이 쓰고 지운다(`pure.cameVia`). 이슈 면은 정한 들어온 곳을 sessionStorage `wd.stage.via` 에 기록 칸 열쇠(Navigation API `currentEntry.key`)로도 적어 두어, 새로 고침이나 뒤로 가기로 같은 칸이 다시 실리면 그것을 쓴다(그 API 가 없으면 경로 열쇠로 새로 고침일 때만, 이슈 #20722). swap 없이 형제 면에서 왔으면 면 칩·「대화로」 같은 push 라 그 형제 면이 앞 화면이다(판 1 의 `history.length` 셈 `wd.stage.came`·`faceName` 은 판 2 가 걷었다 — 앞으로 칸까지 세어 이름이 한 칸 어긋났다). 조수 위임(`web/secretary.js`)은 `[data-stage-back]` 누름을 건너뛴다. DOM 없는 판정은 `pure`(`tests/test_stageback_js.py`). | 「단계 지도」 절 |
| `stageshell.py` | **폰 단계 껍데기의 서버 몫**(이슈 #20200 판 2)이다. 주소 표지 `stage=1` 인 크롬 화면 문서 이동에 껍데기 문서(`render_shell` — 머리 줄·면 줄·빈 칸 자리·하단 탭, 몸 속성으로 칸 주소·깊은 진입 사슬·단계 지도 JSON(`stages.table`)·첫 화면·메뉴 판)를 내고(`wants_shell`, 쿠키·힌트는 안 본다), 갈아타기 부트를 실을지 가른다(`boot_wanted` — 사내는 쿠키가 정확히 `wd_stage=0` 이 아니면, 사외 길은 크롬 문서마다). 단계 지도의 「모르는 주소」 갈래(`/login`·`/confirm`·자산)와 격리 문서는 싸지 않는다. 쿠키는 설정 「폰」 카드(`settings_page.stage_card`)가 쓰고 서버는 읽기만 한다. | `tests/test_stage_shell.py` |
| `stagelog.py` | **단계 바뀜 기록**(이슈 #20328 덩어리 ①)이다. 추가 전용 표 `issue_stage_log` 에 이슈가 단계(`issuestage.judge` 의 `name`)를 옮긴 때와 까닭 사건(`kind`·`ref`, 사건 시각이면 `acc=rec`, 추정이면 `approx`)을 적는다. **쓰는 곳은 콘솔 데몬 스레드 `stage-log` 하나다** — 60초마다 깨어(`Worker.once`) DB 변경 번호·산 세션 표지(`menucount.issue_mark`)가 달라졌거나 확인을 기다리는 바뀜이 있거나 600초가 지났을 때만 이슈 목록과 같은 재료(`flow.collect`·`flow.rows`)로 단계를 세고, 마지막 줄과 다른 새 단계가 **잇달아 두 회차** 보인 이슈만 쓴다(한 회차 깜박임은 머문 시간을 깨지 않게 거른다). 단계가 그대로인 빨강·다음 판 착지·다시 엶은 120초 늦춰 from = to 되돌이 줄로 쓴다(늦추지 않으면 판정이 따라잡기 전에 되돌이로 써 버려 그 사건이 단계 바뀜의 까닭으로 못 쓰인다 — 유일 색인). 빨강은 번호 커서가 아니라 시각 창(6시간)으로 훑는다 — 팀 번호로 바뀌어 달린 로그(`teampush.renumber_log`, 같은 트랜잭션에서 `issue_stage_log.ref` 도 바꾼다)가 번호 커서 아래로 숨기 때문이다. 세션 목록이 `ok` 가 아니면(모으는 중·잇달아 실패) 그 회차는 쓰지 않는다(산 세션이 비면 가짜 바뀜이 생긴다). 표가 비어 있는 첫 회차에 지난 30일을 한 번 근사 복원한다(`stagelog.backfilled`). 읽는 함수 `current`(머문 시간 — 되돌이 줄이 아니라 단계가 바뀐 마지막 줄의 시각)·`window`(재생 원천)·`loop_counts`(칸마다 되돌이 수). 명령줄은 `backfill --dry-run --db <사본>` 뿐이다(`--db` 필수 — 세션 목록 재료가 그 DB 를 열어 캐시 파일을 쓸 수 있어 라이브 DB 가 아닌 사본으로 돌린다). | 설계서 `specs/2026-12-12-flow-dash-design.md` 2절 |
| `stagereplay.py` | **원천 기록으로 단계를 굴리는 순수 함수**(이슈 #20328) — `events` 가 이슈 하나의 원천 행(만듦·세션 사건·로그·머지 요청·결정)을 사건 목록으로, `roll` 이 단계 옮김과 되돌이로 바꾼다. 규칙의 정본은 시안 판단표 1회차 15.1(`specs/2026-12-12-flow-dash-mockups/`)이다. DB 를 열지 않는다 — `stagelog` 의 까닭 고르기·복원과 덩어리 ③ 재생이 쓴다. | 같음 |
| `web/pane.js` | **두 셸이 같이 쓰는 칸 판정·갈고리**(이슈 #20200 판 2, `window.wdPane`)다. 순수 `rel`·`pathOf`·`keyOf`·`apart`·`labelOf`·`anchorOf` 등과 기록 갈고리를 든다. 칸 사이 보는 저장소 따라가기(`scopeShell`·`hookScope`·`scopeFollow`, 이슈 #20179 판 6 작업 3)도 여기 한 벌이다 — 칸 문서의 `wd:scope`(by 'pick')를 받아 다른 산 칸의 `wdScope.follow`, 창 없는 칸 몫 `idle`, 셸 문서의 `wdScope.mirror` 를 부른다. 이동 가로채기·`fetch` 감싸개는 셸마다 둔다. 자산은 이어 붙인다(`PANE_JS + DESK_JS`, `PANE_JS + STAGEBACK_JS + STAGE_JS`). | 「한 창 여러 칸」 절 |
| `web/stage.js` | **폰 단계 껍데기 스크립트**(이슈 #20200 판 2, `window.wdStageShell`)다. 껍데기 문서만 싣는다(`ui.STAGE_JS_URL`). `restUrls(fn)` 은 창 없는 칸 기록의 주소를 갈고 더미를 다시 적는다(`pure.relayRest`, 이슈 #20179 판 6 — 사외 길에서 범위를 바꾸면 `web/stagescope.js` 가 부른다). 손맛 상수 `T` 는 실릴 때 `esqFeel.K` 에서 한 번 읽는다(그래서 껍데기 머리의 `feel.js` 는 동기로 앞에 선다). DOM 없는 판정은 `pure`(`tests/test_stage_js.py`). | 「단계 지도」 절 |
| `web/stageslot.js` | **단계 칸 문서 머리**(이슈 #20200 판 2)다. `wdstage=1` 칸 문서 머리 맨 앞에 실려 껍데기에 붙고, 첫 그림을 알리고, 칸 안 폼에 `wdstage=1` 을 싣는다. | 「단계 지도」 절 |
| `web/hold.js` | **보낸 답의 10초를 셸이 이어 센다**(이슈 #20683, `window.wdHold` 의 `put`·`take`·`answers`·`clear`·`has`·`sending`·`busy`·`unseen`). 폰 단계 껍데기와 데스크톱 셸 문서만 싣는다(`ui.HOLD_JS_URL`, 앞에 `web/decsend.js` 를 붙여 받아진 답의 초안을 지운다). 유예 중인 결정의 답은 칸이 가려지거나 걷힐 때 `deccard.js` `give`, `swipe.js` `defer` 의 `o.hand`(`decpanel.js`), `decide.js` `give` 가 건넨다. 대화 카드만 돌아왔을 때 도로 가져오고(`reclaim`·`claim`), 행 판과 결정 화면은 `wd:hold` 사건으로 끝을 듣는다. 셸이 든 답은 `answers(이슈)` 로 읽는다: 새로 실린 판도 그 답만 「보낼 답」으로 보이고 「곧 보냄」으로 잠기며, 새로 연 결정 화면은 그 결정을 접는다. `put` 은 보낼 때의 초안(`sigs`)도 받는다 — 그 뒤에 다른 창이 고친 초안은 받아져도 안 지운다(`draft.newer`). 칸 안에서 다시 보내 받아지면 칸이 `esqDecSend.settled` 로 셸의 「못 보냈다」 줄을 걷는다. 한 카드에서 세던 줄이 여럿이면 한 줄로 합쳐 가장 늦은 초까지 함께 센다. 줄은 칸을 덮지 않는다: 높이를 뿌리의 `--wd-hold` 에 적고 칸 자리가 그만큼 준다. 못 보낸 결정과 다른 곳에서 먼저 답한 결정은 사람이 닫을 때까지 줄로 남고, 들고 있는 답이나 그 줄이 있으면 두 셸이 새 기동에 스스로 새로 읽지 않는다. 셸이 가려지거나 내려가면 beacon 으로 바로 보낸다. 시험은 `tests/test_hold_js.py` |
| `web/stagescope.js` | **폰 단계 껍데기의 보는 저장소 이름표·「다른」 칩**(이슈 #20283, `window.wdStageScope`)이다. 껍데기 문서만 싣는다(`ui.STAGESCOPE_JS_URL`, 마크업은 `stageshell.scope_chip`). 폰 위 머리 칩은 #20420 ① 로 걷었다(`DRAW=false` — `#sg-scope` 는 감춘 채, 고르개는 칸 문서 메뉴 시트의 「보는 저장소」 줄이 연다 — 이슈 #20679). 칸 사이 따라가기는 데스크톱 셸과 같은 `wdPane.scopeShell`·`hookScope` 를 건다(이슈 #20179 판 6 작업 3 — 한 칸이 고르면 다른 산 칸이 `wdScope.follow`). 사외 길이면 창 없는 칸의 깰 주소를 `restUrl`(scope.js `relayHref`)로 갈아 `wdStageShell.restUrls` 에 넘긴다. 순수 판정은 `pure`(`view`·`restUrl`, `tests/test_stagescope_js.py`). | 「보는 저장소」 절 |
| `web/stageboot.js` | **폰 단계 갈아타기 부트**(이슈 #20200 판 2)다. 위층 창·폰 판정·켬 판정(`wd_stage` 가 `0` 이 아님, 쿠키가 없으면 Navigation API 가 있고 애플 브라우저가 아닐 때만)이 모두 맞으면 지금 주소에 `stage=1` 을 이어 `location.replace` 한다(데스크톱 셸 표지 `desk=1` 은 뗀다 — 남기면 껍데기도 부트도 없는 맨 화면에 선다). 쿠키는 읽기만 한다. | `tests/test_stage_shell.py` |
| `changes.py` | **화면 신선도 감시기**(이슈 #20004)다. 콘솔 데몬 스레드 `fresh-watcher` 가 트래커 DB 의 커밋을 변경 번호 `seq` 와 낱말(`issues`·`decisions`·`perms`)로 바꾸고, `GET /fresh` 긴 대기가 그 번호를 낸다. 감시기는 읽기만 하고 아무것도 쓰지 않는다. `ui.page` 가 import 한다(그래서 프로젝트 모듈을 import 하지 않는다). | 「화면 신선도 감시기」 절 |
| `prebuild.py` | **미리 짓기 저장소와 판정**(이슈 #20060 판 3)이다. 자주 여는 화면 세 갈래(맨 `/issues`·`/merge`·이슈 상세 — `/` 와 지금 조각 다섯은 「지금」을 이슈로 합치며 빠졌다, #20145 판 2)의 지어 둔 본문을 콘솔 메모리에 들고(24건·16MB), DB 번호가 같을 때만 낸다. 짓기 프로세스 하나를 띄우고 거두며, 감시기의 「DB 바뀜」에 1초 묶어 다시 짓는다. 프로젝트 모듈을 import 하지 않는다 — 콘솔 값은 `console.prebuild_manager` 가 손잡이로 넣는다. | 「미리 짓기」 절 |
| `prebuild_worker.py` | **짓기 프로세스**(이슈 #20060 판 3)다. 콘솔이 `python3 prebuild_worker.py` 로 띄우고 표준입출력 틀(4바이트 길이 + JSON)로 「이 열쇠를 이 ctx 로 지어라」를 받아 `console.render_target` 본문을 돌려준다. 포트를 열지 않고, DB 는 `query_only`, 캐시 저장·갱신 걸기는 막는다. | 「미리 짓기」 절 |
| `onelook.py` | **화면 하나를 짓는 동안 같은 것을 한 번만 읽기**(이슈 #20853)다. 읽기만 하는 그리기가 `look()` 을 열고, 읽는 자리는 `once(열쇠, 읽기)` 로 묻는다. 표준 라이브러리만 싣는다. | 「미리 짓기」 절 |
| `menucount.py` | **메뉴 숫자의 셈과 들고 있기**(이슈 #20115)다. 콘솔 데몬 스레드 `menu-count` 가 5초마다 이슈·결정·머지 큐 칸의 「내가 볼 건수」를 세어 메모리에 들고 `GET /menu-counts` 가 낸다. 셈은 들어간 화면 머리의 수와 같은 함수다. 화면 요청은 세지 않는다. | 「메뉴 숫자」 절 |
| `plainlist.py` | **대화 목록의 자료**(이슈 #20544)다. 기록 꼬리 다시 읽기(`refresh`), 상태와 묶음과 찾기(`build`), 메뉴 수의 재료(`marks`)를 낸다. 번호가 아직 없는 밖의 세션(`plainoutside.found`)을 날짜 묶음에 시각순으로 섞는다(`Row.sid`·`outside`). 그리지 않는다. | 모듈 머리 글 |
| `plainchat.py` | **대화의 값과 동작**(이슈 #20544)이다. 대화는 `issue` 표의 `kind='chat'` 행(뷰 `issue_task` 가 이슈 화면에서 가린다)이고 대화만의 값은 표 `plain_chat` 이 든다. 만들기(`create`, 보낸 열쇠 하나에 대화 하나)·보관·고정·읽음·이슈로 바꾸기(`promote`, 10초 안에 되돌린다)·세션 띄우기(`start`)가 여기 있고, 한 대화의 동작은 표 `OPS` 에 줄을 더해 `POST /talk/<번호>/<동작>` 으로 낸다(거절은 `Refused`). 세션을 띄우거나 글을 넣는 것은 사람이 보낸 요청에서만 부른다. 예외는 사람이 「여유가 돌아오면 보내기」로 예약한 글(`hold_at`)이고 배치 점검이 `start_held` 로 띄운다. 계정 여유 글은 `room`, 시작하지 못한 대화의 안내와 단추는 `start_card` 가 정한다. | 「`/talk` 대화」 |
| `plainoutside.py` | **관제소 밖에서 연 세션**(이슈 #20544 판 2)이다. 터미널이나 `claude agents` 에서 연 세션을 기록 폴더에서 찾고(`found`), 사람이 행을 누르면 대화 번호를 준다(`adopt`, `POST /talk/open`). 번호를 준 표지는 `plain_chat.nonce` 의 `out:<세션>` 이다. 다른 세션이 띄운 것은 기록 머리의 `derived-from` 줄(`via=launch`)로 가른다 — 첫 글에는 사람이 친 글과 같은 표지가 붙는다. 기록 머리는 한 번만 읽고 프로세스 메모리에 기억한다. | 모듈 머리 글 |
| `web/plainchat.js` | **`/talk` 화면의 스크립트**(이슈 #20544, `window.wdPlain = {open, fresh, list}`)다. 목록 고르기와 칸 바꾸기·주소 `pushState`, 30초 목록 다시 받기, 새 대화 칸(폴더·모델 판, 임시저장, 붙인 파일은 IndexedDB `watchdog-talk<경로 접두>`/`draft`), 보내기. 밖에서 온 시작(`/talk#new`, `sessionStorage['wd.talk.prefill']`)은 `arrive` 가 받아 글 칸에 커서를 둔다. 앞부분은 DOM 을 모르는 순수 판단(`wdPlain._p`)이다. | 「`/talk` 대화」 |
| `web/modelpick.js` | **모델과 effort 짝 맞추기**(이슈 #20644, `window.wdModelPick`)다. `fit(표, 쓰임, 모델, effort)` 가 실제로 도는 값, 못 고르는 단계, 안내 글을 낸다. 표는 `driver.pick_data` 가 짓고 `ui.modelpick_tags` 가 화면에 한 번 싣는다. 서버의 `driver.fit` 과 같은 답을 내야 한다. | 모듈 머리 글 |
| `web/plainrow.js` | **대화 목록의 행**(이슈 #20544, `window.wdPlainRow`)이다. 행 메뉴(마우스 오른쪽 누름·`.`·폰 길게 누르기, 몸은 `plainpage._rowmenu`), 왼쪽 밀기 보관(`web/swipe.js` 엔진, 보관할 수 있는 행만), 마우스를 올린 행 끝의 보관 단추(`.pc-qa`, 이슈 #20618), 글쇠 층(`web/keys.js`)이 부르는 `step`·`arrow`·`menu`·`pin`·`write`·`left`. 동작은 `wdPlainOps.run`, 판과 시트는 `wdPlain.lay` 를 쓰고 메뉴나 이름 칸이 열린 동안은 `wdPlain.hold` 로 목록 갈아 끼우기를 미룬다. 이슈가 된 대화의 칸(보통 이슈 화면)에는 글쇠를 넘길 길을 달아 준다(`wire`). | 「`/talk` 대화」 |
| `web/plainops.js` | **대화 한 건에 하는 일의 화면 몫**(이슈 #20544, `window.wdPlainOps.run(이름, ctx)`)이다. 이름 바꾸기·보관·지우기·고정·읽음 같은 동작을 `POST /talk/<번호>/<동작>` 으로 보내고 안 되는 까닭은 서버 글 그대로 세운다. 대화 칸 문서가 목록 문서에 `postMessage` 로 알린다(`changed`·`archived`·`deleted`·`key`). 대화 면(목록 옆 칸·폰·새 창)과 목록 화면이 함께 싣는다. | 「`/talk` 대화」 |
| `plaindiff.py` | **대화에서 고친 코드를 흐름에 보이는 줄과 판 둘**(이슈 #20544)이다. 커밋 줄의 「바뀐 파일 n개 보기」(`mark_files`), 세션이 작업 폴더를 처음 만든 자리의 「코드를 고치기 시작했다」 줄(`worktree_event`, 끝의 「이슈로 바꾸기」 링크는 설정 `chat.promote_hint`)을 `talkflow.build` 가 부른다. 판은 `GET /talk/<번호>/promote`·`/talk/<번호>/delete`(지우기 확인, 이슈 #20618)·`/talk/<번호>/files?sha=` 가 조각으로 주고 `web/plainops.js` 가 띄운다. sha 는 그 대화에 적힌 커밋만 받는다. 범위는 머지됐으면 머지 커밋 하나, 아니면 기준 브랜치에서 갈라진 자리부터다. 대화로 시작하지 않은 이슈에는 아무것도 더하지 않는다 |
| `plainpage.py` | **대화 화면 `/talk`**(이슈 #20544)이다. 목록 조각(`render_list`, `/talk/list`), 새 대화 칸과 폴더·모델 판, 대화를 싣는 iframe 칸을 그린다(`render_page`). 스크립트는 `web/plainchat.js`, 꾸밈은 `web/plainchat.css` 다. | 모듈 머리 글 |
| `phoneslot.py`·`web/phoneslot.js` | **폰 하단 오른쪽 끝 단추에 둘 것**(이슈 #20544, 지원과 고르개는 #20564)이다 — 조수·대화·지원 가운데 하나, 사람 설정 `chat.phone_slot`(설정 화면 「화면·동작」 카드). 서버 쪽은 값을 읽어 `ui.phone_slot` 캐시에 넣고(`warm`, 다시 누르기 설정 `nav.retap` 도 함께) `POST /talk/slot` 을 받는다(`handle`, 모르는 값은 400). 화면 쪽은 길게 누르기(0.5초)로 고르개를 세우고, 고르면 단추가 그것이 되어 바로 열리며, 저장이 안 됐을 때만 알림을 내고 단추를 되돌린다. 대화·지원일 때의 누름과 표지, 폰 메뉴의 조수 줄도 맡는다. 단계 껍데기 문서도 이 스크립트를 따로 싣는다. 조수일 때의 누름과 표지는 `web/secretary.js` 그대로다. | 「`/talk` 대화」 |
| `web/navpick.js` | **폰 하단 줄의 고르개**(이슈 #20564, `window.wdNavPick`)다. 누른 단추 바로 위에 서는 세로 목록 하나로, 끝 단추는 조수·대화·지원을, 하단 칸은 그 화면의 보기를 고른다. `open`·`close`·`isOpen`·`hold`(0.5초 길게 누르기, 8px 취소, 바닥 띠, 떼고 난 click 삼키기)와 DOM 없는 판정 `pure`(`tests/test_navpick.py`). 열 때 기록 칸 `{np:1}` 하나를 쌓아 기기의 뒤로가 고르개만 닫게 한다. 셸 번들과 단계 껍데기 문서가 함께 싣는다. | 「접힌 메뉴의 하단 칸」 |
| `web/navviews.js` | **폰 하단 칸으로 보기 바꾸기**(이슈 #20564, `window.wdNavViews`)다. 켜진 칸을 다시 누르면 다음 보기, 칸 아래 점, 길게 누르면 보기 고르개. 보기 목록은 칸의 `data-views`(서버 `ui.set_nav_views`)이고 바꾸는 일은 그 화면 보기 줄(`[data-viewbar]`)의 칩을 누르는 것과 같다. 판정은 `pure`(`tests/test_navviews.py`), 단계 껍데기에서는 `web/stage.js` `switchTab` 이 `viewNext` 로 먼저 본다. | 「접힌 메뉴의 하단 칸」 |
| `web/findpress.js` | **폰 하단 「검색」 칸의 누름**(이슈 #20619, `window.wdFind`)이다. 공장값 「바로 통합 검색」은 한 번에 창을 연다(이슈 #20646). 설정이 「화면 필터 먼저」면 첫 누름은 이 화면의 필터 칸, 그 칸에 커서가 있을 때는 친 글을 실은 통합 검색이다. 상태마다 할 일은 DOM 없는 `pure` 하나가 정한다. 셸 번들과 단계 껍데기 문서가 함께 싣고, 누름은 `web/stage.js` `onNavClick` 과 `web/searchwin.js` 의 `data-swopen` 듣개가 부른다. 설정 `nav.find` |
| `web/tabrow.js` | **이슈 탭 줄의 맞춤과 탭 위 ← →**(이슈 #20619)다. `flow.js` 를 안 싣는 쪽(만든 순·사슬·스카이라인)에서 켜진 탭을 보이는 자리로 옮기고 밀 수 있는 끝을 `data-ov` 로 알린다. 창 크기뿐 아니라 머리 폭이 바뀔 때도 다시 맞춘다(셸 없는 쪽의 조수 창, 이슈 #20906, `flow.js` 도 같다). |
| `plainpush.py` | **대화의 폰 알림**(이슈 #20544 판단 39)이다. 나가는 것은 셋이고 모두 `notify.emit_detail` 의 갈래로 간다 — 답 필요(`ask`, 물음이나 질문 카드로 턴이 끝나 사람을 기다린다), 이상(`alert`, 세션을 못 띄웠다), 결과(`result`, 아무 기기에서도 그 대화를 안 보는 동안 온 답 — 설정 `chat.answer_push` 가 끈다). 한 대화는 알림 한 장이라(표지 `wd.chat.<번호>`) 새 알림이 앞 알림을 바꿔 쓴다. **같은 일은 한 번만** — `plain_chat.pushed_at` 에 알린 사건을 적고, 알리기 전에 그 칸을 `UPDATE … WHERE pushed_at=<옛 값>` 으로 바꿔 쥔 쪽만 보낸다(콘솔 15초 고리 `_plain_push_step` 과 감시 점검 `tick.check_plain_chats` 가 함께 돌아도 한 번). 세션 목록이 늦을 수 있어 결과는 답이 끝난 지 `plainlist.AGENT_LAG_S` 뒤 세션 목록이 새로워질 때까지(길어야 `HOLD_MAX_S`) 기다린다. 이슈가 된 대화는 안 보낸다(이슈 목록이 센다). 세션 막힘·종료 알림(`tick._notify_targets`)도 대화를 뺀다 — 한 곳에서만 알린다. | 모듈 머리 글 |
| `servepy.py` | **콘솔을 다른 파이썬으로 갈아 태우기**(이슈 #20670)다. 콘솔이 본체를 싣기 전에 `switch()` 를 불러 site `[console] serve_python` 의 파이썬으로 `os.execve` 한다. 비면 아무것도 안 한다. 갈아타기 앞에 `serve-python.json`(`phase=trying`)을 적고 첫 화면을 스스로 열어 본 뒤 `up` 으로 바꾼다. `trying` 이 남은 채 다시 뜨면 `serve-python.hold` 를 놓고 지금 파이썬으로 뜬다. 코드가 깨져 못 뜬 것은 코드 지문으로 가른다. 갈아탄 프로세스는 `sys.executable` 을 지금 파이썬으로 되돌려(`adopt`) 자식이 모두 지금 파이썬으로 돌고, 짓기 프로세스만 `running()` 으로 콘솔을 따른다. 알림과 화면 줄은 `selfcheck.check_serve_python`. | [`deploy.md`](deploy.md) 「콘솔만 다른 파이썬으로」 |
| `malloctune.py` | **스레드별 C 메모리 구역 묶기**(이슈 #2168)다. 콘솔 `main()` 이 첫 스레드보다 먼저 `apply()` 로 glibc arena 를 둘로 묶는다. 요청마다 새 스레드라 묶지 않으면 구역이 코어 × 8 까지 늘고 비운 자리를 구역마다 쥔다(라이브 84분에 1.2GB). `MALLOC_ARENA_MAX` 를 준 자리는 그 값을 따른다. `trim()` 은 이름 색인을 새로 내건 뒤 비운 자리를 돌려주고(10분에 한 번), `start_sweep()` 은 GIL 없는 파이썬에서만 순환 쓰레기를 1분마다 거둔다(이슈 #20670). 다시 재는 하네스는 `tests/live/mem_copy_console.py`·`mem_replay.py`. | 없음 |
| `boxstat.py` | **이 기계의 값 수집기**(이슈 #20109)다. 콘솔 데몬 스레드 `box-stat` 이 5초마다 CPU·메모리·온도·디스크·네트워크를 재어 최근 8분을 메모리에 들고, 읽는 쪽은 `SAMPLER.view()` 하나다. 프로세스 순위는 판이나 현황 성능 탭이 물은 뒤 15초 동안만 훑는다. 성능 탭(이슈 #20163)을 위해 기다림(PSI)·swap 장치·디스크 입출력·프로세스 표·명령줄 가리기도 한다 — 프로세스별 표는 `proc_table()`, 가린 명령줄은 `cmdline()`(`mask_cmdline`)이다. 이 머신을 PC `local` 로 등록하면 `pcs.local_sample` 이 이 값을 읽는다 — 부하·메모리·디스크에 기다림 평균(PSI avg60)까지 PC 판정(`pcs.overloaded`)이 쓴다. 파일에 닿는 자리는 `OsFS` 한 클래스로 모았고 `Sampler(fs=…)` 로 갈아 끼운다(이슈 #20559). 다른 PC 의 수집기 `pcperf.RemoteSampler` 가 이 `Sampler` 를 물려받아 같은 셈을 하고, 갈리는 것은 파일 자리·`gap`·`hz`·`page` 와 고리에 넣는 `_push`·`_scan`·`cmdline` 뿐이다. 이 머신의 동작과 비용은 그대로다. GPU(이슈 #20864)는 성능 탭이 물을 때만(`gpu_wanted`) 잰다. 관제소 모듈은 `retention`(디스크 비율을 현황 화면과 같게 센다)과 GPU 몫의 `gpustat`·`pcagent` 만 import 한다. | 「상태 표시줄」 절, [`console-screens.md`](console-screens.md) 「`/infra` 현황」 |
| `gpustat.py` | **GPU 값 해석**(이슈 #20864)이다. `pcagent.gpu_raw` 가 모은 글(`nvidia-smi` 의 CSV, `amdgpu` 의 값 파일)을 `parse` 가 카드 줄과 프로세스 줄로 바꾸고, 못 읽었으면 까닭을 `why` 에 적는다. 이 머신과 등록 PC 가 이 한 벌을 쓴다. PC 마다 하나인 `Track` 이 언제 묻고 언제 쉬는지를 정한다 — 성능 탭이 물은 뒤 15초만 재고, GPU 가 없으면 10분, 실패하면 1분, 시한을 넘기면 5분 쉰다. 받은 글의 꼴은 믿지 않아 어긋난 줄은 버린다. `boxstat` 을 import 하지 않는다(거꾸로 싣는다). | [`console-screens.md`](console-screens.md) 「성능 탭 `/infra`」 |
| `statusbar.py` | **상태 표시줄의 칸과 판**(이슈 #20109)이다. `GET /statusbar` 의 답(줄의 칸마다 HTML 조각, 물은 판 하나)을 짓고 4초 동안 든다(`BOARD`). 문턱은 `LIMITS` 표 하나다. DB 는 읽기 전용으로 열고 이슈 셈이나 세션 목록 갱신을 걸지 않는다. `console` 을 import 하지 않는다. 팀 갈래 설치의 「버전」 칸은 `updateinfo.team_case` 의 장면으로 「팀 버전 r<n>」을 말한다(이슈 #20574). | 「상태 표시줄」 절, [`console-screens.md`](console-screens.md) 「데스크톱 상태 표시줄」 |
| `perf_view.py` | **현황 성능 탭**(이슈 #20163)이다. 수집기(`boxstat.SAMPLER`)의 값으로 `GET /infra/perf/data` 의 JSON 한 벌(`reply`), 성능 탭 뼈대(`render_page`, 주소 `/infra`), 세 탭이 함께 쓰는 탭 줄 「성능 · PC · 점검」(`tabs` — PC 탭 셋째 자리는 `pc_view.trouble` 이 센 위험 수로 표지를 단다)을 짓는다. 그리기는 `web/perf.js` 가 한다. 기다림 판정 `wait_level` 은 `statusbar.LIMITS["psi"]` 를 읽는다. 등록 PC 줄과 고른 PC 의 판(이슈 #20559)도 여기서 짓는다 — `seats(보드, 지금)` 이 견줄 PC 마다 (줄 값·수집기·한 회차의 값·도는 실행)을 묶고, `answer(질의, …)` 가 라우트 몫으로 `?pc=` 를 정해 `pcs.SAMPLER.watch` 로 그 PC 의 빠른 회차를 살린 뒤 `reply` 를 낸다. `warn`(탭 줄 성능 칸의 표지)과 `acts`(폰 「이 화면」의 PC 칸)도 같은 보드를 읽는다. `pcs`·`pcperf` 를 import 하고(이 머신 값은 `boxstat`) `console` 은 import 하지 않는다. | 「상태 표시줄」 절, [`console-screens.md`](console-screens.md) 「`/infra` 현황」 |
| `pcperf.py` | **다른 PC 의 성능 값 수집**(이슈 #20559)이다. PC 쪽 프로그램의 `perf` 가 보낸 `/proc`·`/sys` 글(`z`)을 이 머신과 같은 수집기로 셈한다. `SnapFS` 는 받은 사전으로 `boxstat.OsFS` 와 같은 메서드를 내고(풀린 크기 32MB·파일 하나 256KB 상한), `RemoteSampler` 는 `boxstat.Sampler` 를 물려받아 `feed(답, 벽시계)` 로 표본 하나를 먹는다. 사이 인정은 90초(`GAP_S`)이고, 고리는 5초 칸에 맞춰 표본 사이가 n칸이면 같은 값으로 채우고 90초 넘게 비면 빈칸이다. 프로세스는 받은 `procs` 로 같은 순위 셈을 하고 명령줄은 받은 자리에서 가려 원문의 해시와 가린 글만 든다. GPU 는 받은 답의 `gpu` 를 `gpustat` 에 넘기고, 같은 5초 칸에 안 물은 표본이 또 오면 앞의 값을 비우지 않는다. `RunAttr` 은 실행 id 를 `pc_run` 행의 이슈로 바꿔 이슈별 보기에 쓴다. `pcs` 를 import 하지 않는다(`pcs` 가 이것을 부른다). | 「상태 표시줄」 절, [`console-screens.md`](console-screens.md) 「성능 탭 `/infra`」 |
| `pcnet.py` | **PC 마다 주고받은 양 세기**(이슈 #20768)다. `Meter.feed` 가 표본의 누적 바이트(`/proc/net/dev` 의 실물 장치, `phys`)와 앞 표본의 차이를 그날 합과 1분 칸에 더하고, `look` 이 읽는 때의 날과 분으로 하루 합과 최근 1시간 합, 최근 7일의 가장 큰 날과 1시간을 낸다. 켜진 뒤 시간이 줄었거나 장치의 수가 줄었으면 지금 수 전부를 더하고, 같은 이름에 다른 기계가 붙으면 바탕만 다시 잡는다. 표본 사이가 10분(`GAP_S`)을 넘으면 1시간 합에는 안 넣고, 그 사이에 자정이 들면 그날 합에도 안 넣는다. 날 합 14일치까지 `~/.watchdog/pcs-net.json` 에 적어 관제소를 다시 띄워도 이어 센다. 한도를 넘었나는 `over` 가 까닭 코드 `cap_day`·`cap_hour` 와 글로 낸다. `boxstat` 만 import 하고 `pcs` 는 import 하지 않는다(`pcs` 가 이것을 부른다). | `2026-12-28-pc-traffic-20768-design.md` |
| `outpulse.py` | **세션이 얼마나 썼고 지금 나오고 있나**(이슈 #20699)다. `facts(sid, now)` 가 대화 기록에서 새로 붙은 바이트만 읽어 출력 총량, 최근 10분의 1분 칸 10개, 마지막 출력과 움직임, 열린 도구, 안 끝난 하위 작업을 낸다. `judge` 가 그 사실로 도구가 돈다(`tool`), 출력이 없다(`quiet`), 말할 것 없음을 가른다(순수). 상한 `LIM` 은 `web/busy.js` 의 `LIM` 과 같다(`test_limits_match_busy_js`). | `outpulse.py` 절 |
| `pulse_view.py` | **진행 중 줄의 출력 칸과 머리의 합**(이슈 #20699)이다. `outpulse.entry` 의 값을 받아 줄의 칸(`cell` — 작업 탭 「처리 중」 행은 `slim`), ⋯ 의 「처리 중 합계」(`total`), 값 표 두 줄(`table`)의 html 을 짓는다. 글은 `said` 한 곳에서만 짓는다. 순수 모듈이라 `outpulse` 를 import 하지 않는다. | `pulse_view.py` 절 |
| `issueload.py` | **프로세스를 이슈로 매기기**(이슈 #20268)다. 수집기(`boxstat`)의 프로세스 표 한 줄을 열쇠 하나로 바꾼다 — 그 밖 · 머지 게이트 · 공유(gradle·kotlin 데몬) · 이슈 · 이슈 없는 세션(`key_of`, 여섯 차례는 계획 §2.1, 게이트 꼴과 env 조건은 「실행 중 바뀐 것」). 세션 자식은 환경 `CLAUDE_JOB_DIR` 의 id8 → `sessionlist.primary_issue` 로, 세션 본체와 그 밖은 cwd 의 워크트리 이름으로 매긴다. environ·cwd·명령줄·실행 파일 읽기는 `(pid, 시작 틱)` 으로 60초 들고 있고(`Attr`), 묶기 한 번은 트래커 연결 하나로 읽는다(`Attr.held`). `groups`·`by_issue` 가 묶고 `load_reply` 가 `GET /issues/load` 의 몸을 짓는다. 세션 본체 판정 `is_session_body`(comm 판 번호·`claude`, 명령줄 첫 낱말 `claude`, 실행 파일 `…/claude/versions/…`)는 보이기에는 넣고 낮추기에서는 뺀다. `console` 을 import 하지 않는다. | [`console-screens.md`](console-screens.md) 「`/issues/load` 이슈별 CPU」 |
| `issuelow.py` | **이슈 낮추기·되돌리기**(이슈 #20268)다. 사람이 고른 이슈의 프로세스(`issueload` 열쇠 `("issue", N)`, 세션 본체·콘솔 줄·pid 1 제외 — `targets`, 이미 낮은 `esqgate.slice` 실행은 그대로)를 사용자 systemd 의 `wdlow.slice/wdlow-i<N>.scope`(`CPUWeight=1`) 로 옮기고 ionice idle, 되돌리기는 원래 cgroup 과 적어 둔 원래 ionice(모르면 best-effort 4) — 칸이 비어야 상태에서 빠진다(남으면 `restoring`). nice 는 일반 사용자가 못 되돌려(`RLIMIT_NICE` 0) 기본 길이 아니고 `NiceBackend` 로만 남았다(`BACKEND_KIND`). 상태 `issueload-low.json`(원래 cgroup·ionice 를 `pid:시작 틱` 으로), 지키는 스레드 `issue-low`(10초, `keep_once` — 새 프로세스 옮기기, 칸에서 태어난 남의 몫 내보내기, 되돌리는 중·닫힌 이슈 되돌리기). systemd 호출은 주입 가능한 실행기(`CgroupBackend(run=…)`)를 거친다. | [`console-screens.md`](console-screens.md) 「이슈 낮추기·되돌리기」 |
| `skyline_model.py` | **이슈 스카이라인 모형**(이슈 #20328 판 2)이다. tracker 연결(읽기만)·지금 시각·산 세션 이슈 집합으로 화면 한 장의 dict(`build`)를 낸다 — 단계 칸(`stagelog.current`)·기준선(`dwell_spans`·`pct`, 쓸 수 있음은 병목에서 뺀다)·머리 수(멈춤·진행·일하는 중·기다림·저장소)·문제 표지(`problems` — 빨강·사람 답·한도·충돌 차례)·되돌이 낱말(`loop_words`, 구현 칸만 「판」)·축 끝. 판단은 모두 여기서 하고 그리기는 `web/skyline.js` 다. 순수 함수이고 `stagelog`·`issuestage` 만 import 한다. | [`console-screens.md`](console-screens.md) 「`/skyline` 이슈 스카이라인」 |
| `skyline_replay.py` | **이슈 스카이라인 재생 모형**(이슈 #20328 판 3)이다. 지난 `window_h` 시간을 「처음 상태 `init` + 덮어쓰기 사건 `events`」 한 목록으로 낸다(`build`) — 단계 옮김·되돌이는 `stagelog.window`, 표지(결정·한도·충돌·세션 뜸과 섬·예약·기다림 표식·진행 시작·닫힘)는 원천 표(`stagelog._sources` → `stagereplay.events`). 무리·문제 규칙은 서버에서 굴리고 브라우저는 `set` 을 덮기만 한다(`apply` 와 같은 일). 창 끝에 「지금 판정과 맞춤」(`k = snap`, `est`) 사건을 붙여 끝 상태가 `skyline_model.build` 와 이슈마다 같다. 칸 폭 재료 `maxn`·시간 띠 `band`(30분 칸)도 여기서 세고, `cached` 가 같은 지금·창·DB 면 다시 짓지 않는다. 연결은 읽기만 한다. | [`console-screens.md`](console-screens.md) 「`/skyline` 이슈 스카이라인」 |
| `oldissues.py` | **없앤 상태별 목록의 옛 주소 표**(이슈 #20619)다. 순수 함수 `new_loc(질의 글)` 이 새 주소를 돌려주고, 옛 꼴이 아니면 None 이다. `GET /issues` 의 302 와 돌아올 주소(`issues.safe_back`)가 함께 쓴다. 없앤 필터의 알림 글(`GONE`)도 여기 있다. | [`console-screens.md`](console-screens.md) |
| `skyline_page.py` | **이슈 스카이라인 셸과 값 길**(이슈 #20328 판 2)이다. `GET /skyline` 뼈대(`render_page` — 지난 값을 쪽에 실어 흐리게 먼저 그린다), `GET /skyline/data` JSON(`reply` — 모형·판 행 HTML·설정, tracker 를 못 읽으면 `ok:false` 와 지난 값), 설정 넷 읽기(`settings`), 산 세션 이슈(`live_issues` — 세션 목록 캐시에서 기다리지 않고), 판 줄(`rows_html` — `rowpanel.row`). | [`console-screens.md`](console-screens.md) 「`/skyline` 이슈 스카이라인」 |
| `web/skyline.js`·`web/skyline.css` | **스카이라인 그리기와 꼴**(이슈 #20328 판 2)이다. 30초 받기·「갱신 멈춤」·건물 자리 재기·폰 세로 눕힘·칸 누름→`esqRowPanel`·전광판(번인 옮김·밤 흐림·Wake Lock)·키(`w`·Enter·Esc). 판단은 안 하고 모형 값을 그린다. 손맛 값은 `esqFeel.K` 의 `sky*`. `ui.SKYLINE_CSS`·`SKYLINE_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/skyline` 이슈 스카이라인」 |
| `pcs.py` | **PC 등록부와 표본·판정**(이슈 #20228 판 2)이다. `pc` 표(이름·ssh 대상·받는 일 `run`/`session`·자리·`on_mode` `always`/`sometimes`·차례·쓸 조건·`wd_dir`)의 읽기·쓰기·검증(`validate`)과 빼 두기(`set_off`·`set_on`·`parse_for`), 폼과 `POST /api/pcs/<동작>`(`handle_form`·`handle_api`)을 맡는다. ssh 한 번(`call` — 다중화를 끄고 `BatchMode`, 인증·호스트 키 실패를 가려 낸다)과 표본 정리(`normalize`), 「일을 받나」 까닭 판정(`reasons`·`board`, 과부하는 `overloaded`)이 있다. 바쁨(`crowded`, 이슈 #20545)은 일은 받되 작은 시험을 보낼 한가한 PC(`pcrun.idle_pc`)에서만 빼는 판정이고 문턱은 설정 `pc.busy_load` 다. `POST /api/pcs/list` 의 답은 `"line": true` 를 싣는다. 콘솔 데몬 스레드 `pc-stat`(`Sampler.tick`, 온 회차)이 30초마다 PC 를 한 번씩 불러 판정과 48분 고리를 만들고 `~/.watchdog/pcs.json` 에 쓴다 — 알림·화면은 그 파일과 `current_board` 를 읽는다. 데몬 스레드 `pc-fast`(`Sampler.fast`, 빠른 회차, 이슈 #20559)는 성능 탭이 `watch(이름, 프로세스도 보나)` 를 부른 뒤 15초 동안만 돌아 고른 PC 5초·나머지 닿는 PC 10초마다 `perf` 를 불러 그 PC 의 `pcperf.RemoteSampler`(PC 마다 하나, `remote(이름)`)와 상태의 `sample` 만 새로 한다. 48분 고리·`pcs.json`·`kind` 는 건드리지 않아서 알림과 일 고르기가 화면을 열었는지에 매이지 않는다. 앞 표본의 판이 5(`PERF_MIN`) 이상인 PC 는 `stat` 대신 `perf` 로 부르고, 이 머신(`ssh == local`)은 `boxstat.SAMPLER` 하나만 쓴다. 판 번호는 둘이다 — 일을 받을 수 있는 가장 낮은 판 `AGENT_MIN`(4)과 PC 쪽 파일의 판 `pcagent.AGENT_VERSION`(5)이고, `reasons` 는 `AGENT_MIN` 을 본다. `alerting(p)` 는 알릴 PC 인가(늘 켜 둠·빼 두지 않음·잰 적 있음·`reach` 거짓)를 정하고 PC 탭과 성능 탭이 같이 읽는다. `run_started`·`run_mins` 는 도는 실행의 시작과 몇 분째인가를 두 화면이 같게 센다. `bin/pc check` 의 보고(`check_report`)도 여기 있다. `check_report` 는 PC 쪽 프로그램 판이 `AGENT_MIN` 미만이면 ✘ 줄과 다시 복사할 `scp` 줄을, `AGENT_MIN` 이상 `AGENT_VERSION` 미만이면 「성능 탭의 CPU·프로세스 값은 판 5 부터다」 ✔ 줄과 `scp` 줄을(`bad` 로 세지 않는다), 사용자 매니저가 없으면 `sudo loginctl enable-linger <사용자>` 줄을 찍는다. **무거운 실행 원장**(`pc_run` 표, 판 3)도 여기 있다 — 부른 한 번에 한 행이고 `run_begin`·`run_update`(`beat` 는 늘 갱신, `note` 는 ` · ` 로 이음)·`live_runs`(`queued`·`running` 이고 마지막 소식이 `RUN_STALE_S` 120초 안인 행)·`runs_from_db` 와 `POST /api/pcs/list`(보드와 도는 실행 행, `root` 를 주면 저장소 키)·`run-begin`·`run-update`·`run-fix`·`run-turn` 이 있다. 줄의 원장 쪽(`line_rows`·`run_turn`·`run_fix`)도 여기다. `board` 가 `runs` 를 받으면 항목에 도는 행이 붙는다. `free` 는 받는 PC 이고 도는 것도 줄이 방금 부른 것도 없으면 1, 아니면 0 이다. 도는 실행이 있는 PC 는 지우지 못한다. 발사문의 「쓸 수 있는 PC」 절(`prompt_section`)과 `bin/pc` 목록의 「도는 실행 n」(`list_lines`)도 여기서 짓는다. 팀 서버(`teamapi`·`server`)를 import 하지 않고 걷은 표를 읽지 않는다(`tests/test_pcs_boundary.py`). `full-ask`(이슈 #20708)는 그 이슈가 지난 24시간 안에 끝까지 돈 세션 전체 시험(8분 이상, `full_runs_recent` — 달력 날짜가 아니다, 결정 20708.8)이 있으면 설정 `test.session_full` 대로 `ask`·`tell` 을 답하고, 까닭(`why`)을 받으면 마지막 행의 `note` 에 적고 지나가게 한다. 트래픽(이슈 #20768)은 온 회차가 `pcnet.Meter` 에 누적 바이트를 먹이고 상태와 보드의 `traffic` 칸으로 낸다. PC 행의 `net_cap_gb`·`net_hour_gb` 를 넘고 `net_over` 가 `hold` 면 `reasons` 가 `cap_day`·`cap_hour` 를 내는데 `TAKEN_OUT` 에는 없어 새 일만 안 가고 도는 시험은 끝까지 간다. **최대 속도**(이슈 #20768)는 PC 행의 `net_max_mbps`(0 은 제한 없음)다. 온 회차가 PC 가 말한 값·이름과 등록 값이 다르면 보내고(다른 PC 는 ssh `net-max`, 이 머신은 `pcagent.net_max_put`, 환경변수 `WATCHDOG_NET_MAX=off` 면 안 보낸다), `net_max_view` 가 카드·`bin/pc` 목록·`check` 의 말을 함께 정한다. 설치(`bin/install` 8-1)는 `hub_net_max` 로 이 PC 의 행에 적는다. | [`deploy.md`](deploy.md) 「PC 등록」, [`monitoring.md`](monitoring.md) |
| `heavyline.py` | **무거운 시험 한 줄의 판정**(이슈 #20701)이다. 순수 모듈이다. 줄의 행과 PC 목록으로 다음에 부를 것, 갈 수 있는 PC, 앞에 선 수와 까닭을 정한다. 원장에 적는 일은 `pcs.run_turn` 이 한다 |
| `lineseat.py` | **무거운 시험 한 줄의 자리**(이슈 #20701)다. 붙어 기다릴 수 없는 쪽(머지 워커, 배치 작업, 발행)이 원장 `pc_run` 에 `waiter` 가 있는 행을 두고 떠난다. 잡기 `stand`, 읽기 `seats`, 불린 뒤 집기 `take`, 펌프가 오래 안 돌거나 받는 PC 가 하나도 없을 때 이 머신에서 집기 `take_here`(`take_blind`), 줄로 돌려보내기 `back`, 닫기 `end`, 도는 동안 소식 잇기 `beating` 이 있다. 누가 자리를 두는지는 [`merge-and-deploy.md`](merge-and-deploy.md) 1.3 「한 줄」 |
| `linepump.py` | **그 자리들의 펌프**(이슈 #20701)다. 콘솔 스레드 `line-pump` 가 10초마다 자리의 소식을 잇고 차례를 묻고, 불리면 머지 워커나 배치 작업을 띄운다(한 부름에 한 번, `fired`). 까닭이 사라진 자리(내려간 요청, 정지했거나 확인 불가로 선 저장소, 꺼진 작업)는 거두고, 받는 PC 가 하나도 없는 채 2분이 이어진 자리는 차례 없이 띄운다(`line` 의 `alone`, 3분에 한 번). `pcrun-slots/line-on` 표지 파일을 있게 한다. 맨 앞이 60분 넘게 못 떠나면 한 번 알린다. 관제소 PC 의 운영 DB 에서만 돈다 |
| `lineshadow.py` | **겹쳐 돈 실행 세기**(이슈 #20701)다. 원장 `pc_run` 을 읽기 전용으로 열어 같은 PC 에 겹쳐 돈 둘을 센다(`ledger`·`overlaps`·`overlap_lines`) |
| `bin/line-shadow` | **그 셈의 CLI** 다. `line-shadow [--since <날짜>]` 가 PC 마다 겹친 건수와 겹친 둘의 id·종류·분을 찍는다. 읽기만 한다 |
| `mergebundle.py` | **한 게이트로 묶을 머지 요청 고르기**(이슈 #20701 판 3)다. 순수 모듈이고 `merge_request` 행 목록을 받는다. `riders` 가 앞장과 함께 태울 요청을 줄 차례로 고르고, `alone` 이 혼자 돌 까닭(갈라진 `pack`, 두 번 쌓인 보류, 브랜치 이동, 혼자 진 앞 요청)을 낸다. `split`·`pack_text` 는 빨강 묶음을 반씩 가를 때 쓴다 |
| `linestate.py` | **무거운 시험 줄의 자료**(이슈 #2669)다. 원장 `pc_run` 과 PC 판에서 화면이 그릴 줄의 모습(`line` — 도는 행, 기다리는 행, PC, 보통 시간, 못 떠남, 멈춤)을 읽는다. 읽기만 하고 git·ssh·네트워크를 부르지 않는다 | 「`linewords.py`·`linestate.py`·`line_view.py`」 절 |
| `linewords.py` | **무거운 시험 줄의 글**(이슈 #2669)이다. 순수 모듈이다. 머리, 까닭, 도는 행의 상태, PC 줄, 이슈 행 꼬리의 글을 여기서만 짓는다 | 「`linewords.py`·`linestate.py`·`line_view.py`」 절 |
| `line_view.py` | **머지 큐 맨 위 「무거운 시험 줄」 블록 그리기**(이슈 #2669)다. 고르지 않고 그리기만 한다. 못 읽은 것(`line` 이 None)도 그린다 | 「`linewords.py`·`linestate.py`·`line_view.py`」 절 |
| `web/line.js`·`web/line.css` | **그 블록의 손과 꼴**(이슈 #2669)이다. 행 펼침과 폰 시트, 「N건 더」, 키(`l`·화살표·Enter·Esc), 새로 받은 뒤 되살리기, 주소 `#line-<이슈>` | 「`linewords.py`·`linestate.py`·`line_view.py`」 절 |
| `pcaddr.py` | **이름이 안 풀리는 PC 에 마지막으로 닿은 주소로 가기**(이슈 #20797)다. `bin/pc-ssh`(`config.PC_SSH_BIN` 의 기본값)가 ssh 마다 `plan` 을 불러 더할 옵션을 받고 진짜 `ssh` 가 된다. 이름이 풀리면 아무것도 안 더하고, 안 풀리면 `HostName=<마지막 주소>`·`HostKeyAlias=<원래 이름>`·`StrictHostKeyChecking=yes` 를 더한다. 장부는 `~/.watchdog/pc-addr.json` 이고 열쇠는 ssh 대상에서 사용자를 뗀 것이다. 주소는 PC 의 답이 온 뒤 `pcs.call` 이 부르는 `met` 만 적고, 호스트 키가 다르면 `mark_other` 가 10분 쉬게 한다. `look` 은 이름이 지금 안 풀리면 그 사실을 내고 `pcs.board` 의 `way` 칸이 된다. 표준 라이브러리와 `wdhome` 만 쓰고, 어떤 실패도 그냥 `ssh` 로 떨어진다. | [`deploy.md`](deploy.md) 「이름이 안 풀릴 때」 |
| `pcagent.py` | **PC 에 복사되는 한 파일**(이슈 #20228, 판 3 에서 `AGENT_VERSION` 2, 판 4 에서 3, 판 6 에서 4, 이슈 #20559 에서 5)이다. 표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않으며 문법은 3.8 을 넘지 않는다. PC 의 `authorized_keys` 강제 명령으로 묶여 ssh 호출마다 뜨고 끝난다. 읽기 동사는 `version`·`stat`(부하·메모리·압력·홈 디스크·전원·주소·받는 중인지)·`perf [procs]`(판 5 — `stat` 의 칸 전부에 성능 셈에 쓸 `/proc`·`/sys` 글 원문을 `z` 한 글로 싣는다. 셈은 하지 않고 관제소의 `pcperf` 가 한다. `procs` 면 프로세스 표와 명령줄 원문(NUL 을 공백으로, 8000자에서 자름)과 실행 id 도 싣는다. 읽기만 하고 loop 장치와 `coretemp` 아닌 센서는 읽지 않는다. 판 13 부터 끝에 `gpu` 를 붙이면 GPU 값의 원문도 싣고(`gpu_raw`, `nvidia-smi` 시한 3초), `gpu-nosmi` 면 `nvidia-smi` 를, `gpu-noapps` 면 그 프로세스 목록만 안 부른다. GPU 는 `mono` 를 찍은 뒤에 재서 기다린 초가 다른 값에 안 섞인다)·`probe`(Python·git·claude·토큰 파일·관제소 닿기·사용자 매니저)이고, `open`·`close`(받기 스위치)는 PC 에서 사람이 칠 때만 받는다 — ssh 로는 거절한다. 스위치 파일이 없으면 받는다. **실행 동사**(판 3)는 `submit`(요청 검증·`needs_missing`·`admit`·`cond_refusal` 뒤 `systemd-run --user` 유닛 `watchdog-pc-<id>` 로 띄운다)·`poll`·`cancel`·`log`(위치부터 원본 바이트)·`sync-has`·`sync-put`(`<이름>.sha256` 과 `<이름>` 을 지운 뒤 `os.replace` 로 넣어 그 사이 잠깐 경로가 없다)과 스냅숏 push 를 받는 `git-receive-pack`(글자 그대로 한 꼴만)이다. 판 4 에서 `seed-has <키>`(받는 저장소의 `refs/pcrun/` 아래 커밋들 — 씨앗 먼저, 실행 ref 는 새것 먼저 64개까지)와 `results <id>`(끝난 실행의 캡처 자리 `<run>/out` 을 tar.gz 로 표준 출력에 흘린다, 일반 파일 합 256 MiB 상한 `RESULTS_MAX` — 유닛에는 `WATCHDOG_PCRUN_OUT=<run>/out` 을 준다)를 더했다. 유닛 환경(`run_env`)에는 표지 둘이 붙는다 — 되보내기 막이 `WATCHDOG_PCRUN_INSIDE=1`(타워 쪽 `pcrun.run_local` 도 붙인다)과 PC 에서 돈다는 `WATCHDOG_PCRUN_PC=1`(여기만 붙인다, `bin/claude-test` `lane_timeout` 이 이것으로 pytest 레인 시한을 1800초로 늘린다). 같은 판의 `live_tools` 는 라이브 하네스 준비를 읽기만 한다 — Node(자리·판), Playwright 모듈(`playwright_module`: `PLAYWRIGHT_MODULE` 다음 `<PC 쪽 자리>/node/node_modules/playwright`)의 판과 `browsers.json` 의 Chromium headless shell·Chromium 이 깔렸는지, `openssl`·Google Chrome 자리. `probe` 가 그 답을 `live` 칸에 싣고 `needs_missing` 이 `node>=`·`playwright>=`·`playwright-chromium` 낱말을 그것과 견준다. 판 6 에서 `java>=M.N` 낱말을 더했다 — `java_tool` 이 요청 env 의 `JAVA_HOME/bin/java` 를 먼저 보고 PATH 의 java 로 물러나 `java -version` 표준 오류의 큰 판(`17.0.9`→17.0, `1.8.0`→8.0)을 읽는다(`probe` 의 `java` 칸·`bin/pc check` 의 Java 줄도 같은 함수). submit 요청은 `pc_name`(`[A-Za-z0-9_-]{1,32}`, 아니면 거절)을 싣고 `run_env` 가 `WATCHDOG_PCRUN_PC_NAME` 으로 건다 — `WATCHDOG_PCRUN_PC=1` 은 참·거짓으로 읽히니 값을 바꾸지 않는다. 실행의 `TMPDIR` 은 `tmp_place` 가 고른다 — `/tmp` 가 tmpfs 이고 여유가 `max(mem_mb, TMPFS_FLOOR 4 GiB)` 이상이면 `/tmp/watchdog-pc-<uid>/<id>`(부모가 그 uid 의 디렉터리이고 심링크가 아닐 때만), 아니면 `<run>/tmp` 다. tmpfs 자리는 실행이 끝나면 `_drop_tmp` 가 바로 지운다. 받는 저장소는 만들 때와 받을 때마다 `receive.autogc false` 로 둔다 — 받은 뒤의 자동 repack 이 push 를 붙들지 않게 한다. 그 대신 `_gc` 가 inbox 마다 하루 한 번(`MAINT_EVERY_S`, 표지 `<inbox>/pcrun-maint.stamp`) 손질 유닛 `watchdog-pc-maint-<키>` 를 띄우기만 하고, 유닛 안의 `_maint` 가 `repack -d -l --geometric=2`(큰 바탕 pack 은 다시 싸지 않는다)와 `prune --expire=2.weeks.ago` 를 돈다. dispatch 잠금을 쥔 채 repack 하지 않는다 — submit 이 서고 관제소의 ssh 시한이 먼저 끝난다. 실패는 `<inbox>/pcrun-maint.log` 에 한 줄 남기고 넘어간다. `_run` 의 fetch 는 씨앗도 함께 받고, `_gc` 는 실행 ref 만 지우고 씨앗은 남긴다. 유닛 안의 `_run` 이 받은 트리를 워크트리로 내려 명령을 돌고 끝을 `end.json` 에 남기며, 자리 셈 `admit` 은 머지 한 자리를 늘 비워 둔다. 실행 디렉터리는 끝난 지 3일 뒤 거둔다(`_gc`). **`needs` 에는 최상위 모듈 이름만 쓴다** — `needs_missing` 은 점 있는 이름(`xml.etree`)에 `find_spec` 을 안 부르므로(부모를 import 해 버린다) 모듈이어도 없다고 나온다. **`sync-put` 은 그 묶음을 쓰는 실행이 도는 중이어도 `<이름>` 을 통째로 바꾼다**(설계 — 실행에는 묶음을 복사하지 않고 그 자리를 환경변수로 가리킬 뿐이다). 판 9 는 `link` 의 `feed=` 다 — `feeder.py` 를 자식으로 띄워 그 말을 나른다(이슈 #20676). 판 12 는 **최대 속도**(이슈 #20768)다. 사람이 PC 에서 root 로 치는 `net-max-install`·`net-max-remove` 가 관리자 유닛 `watchdog-netmax`(파일은 `/usr/local/sbin/watchdog-netmax`, 판은 `NET_MAX_VER`)를 깔고 걷는다. 유닛은 값 파일 `<ROOT>/state/net-max` 를 읽어 실물 장치에 `tc` 로 받기와 보내기의 위끝을 걸고 다시 읽은 값을 남긴다. ssh 동사는 `net-max <Mbps> <이름>` 이고 `stat` 의 `net_max` 칸이 그 상태다. ssh 로는 install·remove 를 거절한다. | [`deploy.md`](deploy.md) 「PC 등록」 |
| `pc_view.py` | **PC 화면**(이슈 #20228)이다. 현황 「PC」 탭(`/infra/pc`, 값 JSON `/infra/pc/data`, 30초마다 쪽 전체를 다시 그림)과 설정 화면 「PC」 카드(더하기·고치기·지우기·빼 두기 폼, 주소 `/settings/pc/<동작>`)를 짓는다. 상태 여섯(받는다·재는 중·닿지 않음·손볼 것·안 받는다·과부하)과 까닭마다 다음 할 일을 정한다. 카드에는 도는 실행 줄(`_pruns`, 오래 돈 순 셋까지)과 그 PC 의 성능 판으로 가는 「성능 보기」 링크(`_perf_link`, 현황 탭 카드에만)가 선다. 탭 표지(`trouble` → `{down, fix}`)는 알릴 PC(`pcs.alerting`, 성능 탭과 같은 함수)만 센다 — 늘 켜 둠·빼 두지 않음·잰 적 있음이고 `reach`(ssh 가 닿고 PC 쪽 프로그램이 답함)가 거짓인 PC 다. 닿고 답은 하는데 프로그램 판만 낮은 PC 는 `pc_setup` 알림이 울려도 세지 않는다. 그리기는 `web/pcs.js`(30초 다시 받기·빼 두기 메뉴·키), 꼴은 `web/pcs.css`(탭)와 `web/pcset.css`(설정 카드)다. `console` 은 import 하지 않는다. | [`deploy.md`](deploy.md) 「PC 등록」, [`console-screens.md`](console-screens.md) |
| `pcgoes.py` | **등록한 PC 로 무엇이 갈 수 있나**(이슈 #20730)다. 설정 「PC」 카드, 현황 「PC」 탭, `bin/pc list` 가 같은 값과 같은 글을 낸다. `look` 이 등록 저장소의 선언(`repo_rows`), 원장(`runs_seen`), 점검의 답(`pccheck.KEEPER`)을 읽고 순수 함수 `view` 가 저장소마다 종류와 갈 PC, 못 가는 까닭(`gap`), PC 마다 마지막 일, 노는 까닭(`idle_lines`)을 낸다. 까닭은 `pc-run` 이 거절할 것과 같은 함수로 잰다(`pcrun.remote_blocker`·`resolve_env`, `pcagent.needs_missing`). 모르는 것은 「확인 못 함」이고 「간다」고 하지 않는다. 선언을 못 읽은 저장소에는 「정해져 있지 않다」고 하지 않는다. `todo` 는 선언하는 이슈의 채운 글(`newissue.preset` 이 연다), `prompt_hint` 는 선언 없는 저장소의 발사문에 싣는 줄이다 | [`deploy.md`](deploy.md) 「등록했는데 PC 가 놀 때」 |
| `pccheck.py` | **등록한 PC 의 점검**(이슈 #20730)이다. `check` 가 `stat`·`probe`·`seed-has` 를 불러 `pcs.check_report`·`seed_report` 의 줄을 모으고 `bin/pc check` 와 콘솔이 함께 쓴다. 콘솔에서는 `KEEPER` 가 PC 마다 마지막 답을 메모리에 든다. 설정에서 저장하면 `kick` 이 그 PC 를 바로 점검하고, 데몬 스레드 `pc-check-loop` 가 표본이 닿은 PC 만 30분마다(모자란 것이 있으면 5분마다) 다시 본다. 저장이 잇따르면 앞 점검의 답은 버린다. 스레드를 시작하지 않은 프로세스에서 `kick` 은 ssh 를 부르지 않는다 | [`deploy.md`](deploy.md) 「점검과 받기 스위치」 |
| `pcpick.py` | **띄울 PC 고르기**(이슈 #20676)다. 앞 회차가 없는 이슈의 `pick` 과 앞 회차 PC 의 자리를 묻는 `full` 이다. 부르는 자리는 `sessguard.launch_spot` 하나라 가드, 미리 보기, 발사가 같은 답을 듣는다 | 「작업자 PC 의 고르기·갖출 것·빼기」 |
| `pcready.py` | **작업자의 갖출 것**(이슈 #20676)이다. 앞 단(다리 없이)과 뒤 단(창구의 `ready`)을 `run/pc-ready/<PC>.json` 에 적고 `pcpick` 과 「PC」 카드가 읽는다 | 「작업자 PC 의 고르기·갖출 것·빼기」 |
| `pcleave.py` | **빼기**(이슈 #20676)다. 새 발사 막기부터 로그인 거두기와 다리 끊기까지를 `pc.leaving` 하나로 잇는다. `view` 는 화면이 그릴 것이다 | 「작업자 PC 의 고르기·갖출 것·빼기」 |
| `repolay.py` | **저장소를 작업자에 놓기**(이슈 #20676)다. `bin/pc repo` 와 저장소 화면이 같은 몸통을 쓰고, 콘솔 밖 유닛이 돌며 걸음을 `run/repo-lay/` 에 적는다 | 「작업자 PC 의 고르기·갖출 것·빼기」 |
| `repos_pcs.py` | **저장소 화면의 PC 쪽**(이슈 #20676)이다. 어느 PC 에 있고 어디가 집인지, 놓기와 집 옮기기의 걸음을 그린다. 다른 세션 PC 가 없으면 `facts` 가 None 이다 | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 |
| `retention_far.py` | **다른 PC 의 보관 자리 비우기**(이슈 #20676)다. 관제소의 처리기와 그 PC 의 몸통이고, 화면은 갈래 키와 목록 id, 뺀 줄 번호만 보낸다 | [`console-screens.md`](console-screens.md) 「다른 PC 의 자리 비우기」 |
| `bin/pc` | **PC 목록·점검·빼 두기 CLI**(이슈 #20228)다. `pc`(목록 — 도는 실행이 있으면 「도는 실행 n」, PC 마다 갈 수 있는 일과 마지막 일, 끝에 저장소마다 PC 로 갈 일(`pcgoes`))·`pc check <이름>`·`pc seed <이름>`·`pc idle <종류>`·`pc repo <저장소> <이름>`·`pc home <저장소> [<이름>]`·`pc off <이름> --for <길이>`·`pc on <이름>`. `repo` 는 저장소가 없는 작업자 PC 에 같은 자리로 빈 저장소를 놓고(부탁 `repo_new`) 기준 브랜치를 보내 편다(`gather.lead`, 이슈 #20676). 이미 있으면 기준 브랜치만 맞춘다. 폴더 신뢰는 사람이 고르도록 명령을 찍는다. `home` 은 저장소의 집을 보거나 옮긴다(`repohome.py`). `idle` 은 타워가 바쁘거나 과부하이고 줄에 기다리는 시험이 없고 그 종류를 받을 한가한 PC 가 있으면 이름과 0, 없으면 까닭과 1 이다(이슈 #20545). `check` 를 저장소 안에서 부르면 그 저장소의 씨앗 줄(`pcs.seed_report` — `pc-run` 과 같은 잣대로 이 머신에 있는 커밋을 센다)이 더해진다. `seed`(판 4)는 저장소 안에서 부르고, 저장소 키를 `pc-run` 과 같이 콘솔에 물어 지금 HEAD 를 그 PC 의 씨앗 ref 로 민 뒤 걸린 초를 찍는다(실패면 종료코드 1). 콘솔에는 `POST /api/pcs/<동작>` 로만 닿고 DB 를 열지 않는다. `check` 만 이 머신에서 PC 를 ssh 로 직접 부르고, 고칠 명령을 **찍기만 한다**(키를 만들거나 파일을 복사하지 않는다). PC 를 더하고 고치고 지우는 일은 없다 — 설정 화면 카드에서만 한다. | [`deploy.md`](deploy.md) 「PC 등록」 |
| `pcrun.py` | **무거운 실행 보내기**(이슈 #20228 판 3)다. 머지 게이트의 전체 시험·`bin/main-check`·세션의 `bin/claude-test` 가 `bin/pc-run` 을 거쳐 부른다. 콘솔에는 API(`list`·`run-begin`·`run-update`·`run-fix`·`run-turn`)로만 닿고 DB 를 열지 않는다. 바깥과 닿는 셋(`api`·`ssh`·`local`)은 주입이다. **줄**(`line_loop`, 이슈 #20701) — 실행은 관제소 한 줄에 서고, 차례와 PC 는 콘솔의 `run-turn` 이 정한다. 부른 쪽이 자리를 받아 둔 실행은 차례표(`TICKET_ENV`)로 바로 돈다(`ticket_run`). 이 머신으로 불리면 `heavy.lock` 을 혼자 쥔다(`heavy_slot`). 콘솔에 10분 넘게 못 닿거나, 등록 안 된 저장소거나, 받는 PC 가 없으면 이 머신에서 `heavy.lock` 만 기다려 돈다(`line_blind`). 이 머신에서 못 도는 실행과 받는 PC 가 없는 머지는 그때 69 다. `idle_pc` 는 타워가 바쁠 때 작은 시험을 받을 한가한 PC 를 고른다(`bin/pc idle`). 원격은 `sync` 맞추기 → 씨앗 묻기(`seed-has`) → 스냅숏 push → `submit` → `poll`·`log` 고리이고(PC 가 돌려준 커밋 가운데 이 머신에 있는 것(`pcsnap.local_commits`)이 하나도 없으면 push 하지 않고 「씨앗 없음」이나 「씨앗이 이 머신에 없는 커밋이다」에 `<관제소>/bin/pc seed <PC>` 를 붙여 뺀다 — push 는 이 머신에 객체가 있는 ref 만 바탕으로 쓰기 때문이다. 판정은 `pcs.seed_verdict` 로 `bin/pc check` 와 같다), 거절·닿지 않음·`lost` 면 원장 `note` 에 `<PC> <까닭>` 을 잇고 온 때를 지닌 채 줄로 돌아간다. 도는 동안 30초마다 등록부를 다시 읽어 그 PC 가 사람·조건으로 빠졌으면 `cancel` 하고 줄로 돌아간다(과부하는 취소하지 않는다). 앞 시도가 출력을 흘렸으면 다음 시도 앞에 표지 줄 `RESEND_LINE` 을 찍고, 머지 워커의 pc-run 갈래는 마지막 표지 뒤만 판정한다(`last_attempt`, 로그는 전부). 끝난 뒤 출력 끝을 끝내 못 받으면 머지는 인프라 69, 그 밖은 경고 한 줄과 원래 rc 다. 종류 `env` 의 `site:<이름>` 은 보낼 PC 마다 푼다(`resolve_env`, 이슈 #20547) — `[pcrun.env.<PC 이름>]` 이 `[pcrun.env]` 보다 먼저이고, 그 PC 표가 빈 글로 비운 이름이 있으면 그 PC 만 건너뛴다(까닭은 `env_gap`, `bin/pc check` 와 같은 글). 원격 갈래는 `~/.watchdog/pcrun-off` 가 있거나 사이트 설정에 이름이 없으면 닫히고 이 머신의 차례만 받는다(`remote_blocker`). **종류 선언 칸** — `tower = false` 인 종류는 머지와 배치에게 이 머신의 차례를 주지 않는다. **`--ref <sha>`** 는 작업본 스냅숏 대신 이 머신 저장소의 그 커밋(꼴 `REF_RE`)을 잰다. **`--ref-late`·`--only-here`·`here_cmd`** — `pin_commit` 이 돌거나 보내기 바로 앞에 커밋을 정해 `--pin` 파일에 적고, `here_cmd` 가 있는 종류면 커밋을 정한 실행도 이 머신에서 돈다. **같은 시험에 붙기** — 작업본을 재는 세션 실행은 열쇠(`join_key`)를 원장에 싣고, 코드를 읽기 바로 앞에 `run-fix`(`pcs.run_fix`)로 줄에서 기다리던 같은 열쇠의 행을 맨다. 매인 호출은 앞 호출의 종료코드가 0 이나 1 일 때만 출력 사본(`~/.watchdog/pcrun-out/<id>.log`)과 종료코드를 받고, 그 밖에는 풀려 제 차례로 선다. 이 모듈이 찍는 줄은 `plain` 을 거쳐 게이트 마크(`X : 실행됨` 꼴)를 만들지 않고, 기반 실패의 끝 줄은 `infra_line`(「PC-RUN 인프라 실패 — …」, 종료코드 `INFRA_RC` 69)이다. 원장 호출은 실패해도 실행을 막지 않는다. 종류 선언의 `usage = "<인자> — <덧말>"` 은 발사문 「쓸 수 있는 PC」 절이 캡처 종류의 쓰는 법 줄에 싣는다(`pcs.prompt_section`). **캡처 받기**(판 4) — 선언에 `results = true` 인 종류는 `--out` 이 있어야 하고(없거나 다른 종류에 주면 사용법), 원격 실행이 끝나면 `results <id>` 를 받아(`RESULTS_TIMEOUT_S` 300초, `DRAIN_TRIES` 번) `unpack_results` 가 `--out` 아래 같은 상대 경로로 푼다. 끝내 못 받거나 못 풀면 rc 대신 인프라 69 다(빈 자리를 결과로 읽지 않게). 이 머신에서 돌면 `WATCHDOG_PCRUN_OUT` 이 `--out` 그 자리다. 이 머신에서 돌 때(`run_local`)는 되보내기 막이 `WATCHDOG_PCRUN_INSIDE=1` 만 붙이고 PC 표지 `WATCHDOG_PCRUN_PC` 는 붙이지 않는다 — 붙이면 이 머신의 레인 시한이 PC 값이 되어 머지 게이트 시한을 넘긴다. PC 쪽 프로그램 판을 따로 묻지는 않는다 — `AGENT_VERSION` 보다 낮은 PC 는 등록부 판정(`pcs.reasons`)에서 「손볼 것」이라 후보에 들지 않는다. | [`merge-and-deploy.md`](merge-and-deploy.md) 1.3, [`deploy.md`](deploy.md) 「PC 등록」 |
| `pcsnap.py` | **작업본 스냅숏과 PC 로 나르기**(이슈 #20228 판 3)다. EdgeSquare `tools/remote-run/snapshot.py` 의 `make` 를 옮겼다. 실제 index 를 바꾸지 않고 `<git-dir>/pcrun/` 의 임시 index 로 추적·미추적 파일을 담아 `commit-tree` 로 커밋을 만든다(같은 tree 는 같은 SHA). `CLAUDE.md`·`.env`·`.pem`·`.key`·`.p12`·`.jks` 는 뺀다. 크기 상한은 파일 5 MiB·합계 50 MiB 이고 넘으면 스냅숏 대신 폴백 사유를 돌려줘 원격이 닫힌다. `push` 는 그 커밋을 PC 의 받는 저장소에 `refs/pcrun/run/<id>` 로 밀고, 같은 push 에 작업본 HEAD 를 씨앗 ref `KEEP_REF`(`refs/pcrun/keep/head`)로도 민다. 성공은 `--porcelain` 결과 가운데 실행 ref 줄 하나로 가르고, 씨앗만 거절되면 실행은 가고 경고 한 줄이 붙는다. 실행 ref 는 PC 의 `_gc` 가 지우므로 씨앗이 없으면 push 마다 저장소 전체(판 4 실측 535 MiB)가 가서 60초 시한(`PUSH_TIMEOUT_S`)을 넘긴다. 첫 씨앗은 `seed` 가 1800초 시한(`SEED_TIMEOUT_S`)으로 심는다. 두 시한은 안전 상수라 설정으로 빼지 않는다. `pack` 은 `sync-put` 이 읽는 tar.gz 한 묶음을 만든다(같은 내용이면 같은 바이트, `__pycache__`·`*.pyc` 는 뺀다). | [`deploy.md`](deploy.md) 「PC 등록」 |
| `bin/pc-run` | **무거운 실행 보내기 CLI**(이슈 #20228 판 3)다. `pc-run <종류> [--priority merge\|batch\|session] [--wait] [--deadline 초] [--pc 이름] [--label 글] [--out 자리] [--ref sha \| --ref-late 브랜치 --pin 파일] [--only-here] [-- <종류 명령 뒤 인자>]`. `--out`(판 4)은 캡처를 돌려주는 종류(`results = true`, 관제소 저장소는 `live`)에 반드시 주고 그 밖의 종류에는 거절된다. `<종류>` 는 지금 작업본 뿌리 선언의 `[pcrun.kinds.<종류>]` 다. 고르기·자리·원격 고리는 `pcrun` 이 하고 이 명령은 바깥과 닿는 셋(콘솔 API·ssh·이 머신 실행)과 끊김만 맡는다. SIGTERM·Ctrl+C 를 받으면 도는 자식 프로세스 그룹에 SIGTERM(10초 뒤 SIGKILL)을 넘기고 원격 실행이 돌고 있으면 `cancel` 을 보내 원장을 `cancelled` 로 닫은 뒤 69 로 끝난다. 종료코드는 종류 명령의 rc 그대로 · 69 기반 실패 · 2 사용법(머지면 사용법도 69)이고 이 명령 안의 예기치 못한 예외도 69 다. 토큰은 `WATCHDOG_TOKEN` 또는 `~/.watchdog/token`, 주소는 `WATCHDOG_OPS` 로 `bin/pc` 와 같은 관례다. | [`merge-and-deploy.md`](merge-and-deploy.md) 1.3 |
| `mdrender.py` | **마크다운 미니 렌더러**(이슈 #961 판 B)다. `md_html(text)` 는 먼저 이스케이프하고 표, 목록, 코드만 그린다. mangru 의 `ai_sessions` 에 있던 것을 핵심으로 올렸다. 이슈 본문, 요약, 회의록, 세션 턴을 그리는 모듈이 이 한 벌을 쓴다(`grep -l mdrender` 가 답한다). 상자가 보낸 글도 지나므로 링크는 `_sub_links` 가 글 길이에 비례하는 시간에 찾고, 표가 채우는 빈 칸은 글 하나에 `MD_PAD_MAX` 까지다(이슈 #20643). 선택 인자 `anchors`(이슈 #1619)는 관제소 문서 화면만 켠다 — 머리글 id 와 같은 문서 안 `[글](#닻)` 링크를 단다. 선택 인자 `fence`(이슈 #2245 판 2)는 이슈 대화 면만 켠다 — 코드 울타리마다 여는 줄 첫 낱말과 escape 하지 않은 원문을 받아 HTML 을 돌려주고, None 이면 옛 `<pre><code>` 꼴이다. 둘 다 안 주면 출력이 글자 하나까지 그대로다(`tests/test_docsections.py`). | 없음 |
| `docsections.py` | **관제소 문서 절 가르기와 절 주소**(이슈 #1619, #1611 설계 4.2·6.1)다. md 는 `##`·`###`(펜스 안 `#` 제외, 판정은 `mdrender.HEADING_RE` 와 같다), 안내서 html 은 `<h2>` 에서 자르고, 주소는 GitHub 꼴(`slug`, `Slugger`)이다. `/docs` 허브(절 수·절 링크·거르기)와 md 문서 화면(머리 id·목차)이 쓰고, 판 2 의 본문 색인기가 같은 함수를 부른다 — 두 곳에 다시 짓지 마라. `doc_info` 는 파일 서명으로 결과를 쥔다. `indexer` 의 `html_plain`·`_file_sig` 는 부를 때 import 한다(색인기가 이 모듈을 import 하면 순환이다). | `/docs` 관제소 문서 묶음 절(console-screens.md) |
| `issuesec.py` | **이슈 본문의 절 주소**(이슈 #20839)다. 이슈 상세는 머리글마다 `sec-<절>` id 를 달고(`body_html`), 결정 카드는 `/issues/<번호>#sec-<절>` 인 볼 것을 카드 안에서 펼친다(`render`, `GET /issues/<번호>/sec?at=`, `web/seesec.js`). 절을 이름으로 찾는 `find` 는 `bin/issue-ask --see` 와 결정 올리기 검사(`issues._section_problems`)가 함께 쓴다. 절은 같은 단이나 윗단의 다음 머리글 앞까지다. |
| `hotkeys.py` | **`g` 코드 화면 이동 글자의 공장값, 검증, 저장, 읽기**를 맡는다(이슈 #349). | `hotkeys.py` 절 |
| `mymenu.py` | **개인 모드 「내 메뉴」 저장값 `menu.mine`(고른 화면 경로 배열 JSON)의 적재, 엄격한 저장, 기동 데우기**를 맡는다(이슈 #1647). 적재는 관대하고(모르는 경로는 남긴다) 저장은 하나라도 걸리면 한 행도 안 쓴다. 읽기는 `ui._MINE` 프로세스 캐시이고, 직전 저장값 하나를 메모리에 둔다. 첫 화면 `menu.home`(내 메뉴 안의 한 화면, 빈 값은 이슈 화면)도 같은 저장에서 쓰고 `ui._HOME` 에 싣는다 — 관제소 주소(`/`)는 어디서 열든 `console` 이 그 화면으로 302 한다(이슈 #20010 → #20145 판 2, 「지금」 쪽은 이슈 화면으로 합쳤다). 담기 뒤 `?added=`·머지 실패 행의 `?nx=` 는 `/issues` 로 옮겨 싣는다. 어느 길로 열었는지는 `ops.log` 의 `/` 줄 끝 ` nav=…` 에 남는다(이슈 #20025). 갈 곳 없는 알림을 누르면 서비스 워커가 `/?open=1` 을 열고 같은 첫 화면으로 간다. 두 행이 없을 때의 값은 사이트가 정한다(이슈 #20203) — `menu.mine` 행이 없으면 site.toml `[menu] default`, 없으면 `DEFAULT_MENU`(지금 `/` 은 뺐다), 첫 화면은 두 행이 다 없을 때만 `[menu] home`, 없으면 `DEFAULT_HOME`(`/issues`)이다. 행 없음과 빈 값은 `people.pref_get` 기본값 자리에 `None` 을 넘겨 가른다. 사이트 값의 꼴이 틀리면 그 키만 버리고 stderr 에 한 줄 남긴다. `[menu] hide` 는 `apply_site_hide` 가 기동(`console.main`·`prebuild_worker.warm`)에서 데우기 앞에 `ui.apply_hidden` 으로 모집단에서 걷는다. 「도구 모두」 사람 차례와 숨김은 `menu.tools` 한 행(`{"order": [[묶음, [화면…]]…], "hide": [화면…]}`, 이슈 #20252)이고 같은 저장에서 재고 쓴다 — `ui._TOOLS` 캐시를 `ui.tools_groups`(차례)와 드로어의 `fold_layout(drop_hidden=True)`(숨김)가 읽는다. 사이트 숨김이 먼저고, 사람 숨김은 메뉴에서만 뺀다(주소·g 키·팔레트·`/keys` 는 그대로). 묶음 고치기(이슈 #20514)는 같은 행에 `names`(묶음 열쇠 → 내 이름)·`gone`(지운 공장 묶음)을 비지 않을 때만 더하고, 새 묶음 열쇠는 `+n` 이다. 서는 묶음과 그 차례는 `ui.standing_groups`, 화면의 지금 묶음 이름은 `ui.group_label_of` 하나가 정하고, 이름 규칙은 `norm_group`·`group_clashes` 다(화면 스크립트와 `tests/group_name_cases.json` 을 함께 읽는다). 내 메뉴가 빈 기본 모양은 공장 묶음으로 선다. | 없음(머리말이 정본) |
| `mylinks.py` | **「내 링크」 저장값 `links.mine`(이름·주소·등록 열쇠 행의 JSON)의 적재, 엄격한 저장, 기동 데우기**를 맡는다(이슈 #20434). 화면은 없다. 적재는 걸리는 행만 버리고, 저장은 하나라도 걸리면 안 쓴다. 읽고 고쳐 쓰기가 `BEGIN IMMEDIATE` 하나 안이라 동시에 더해도 서로를 안 지운다. 메뉴에는 `ui.set_my_links` 로 사이트 링크 앞에 서고, 미리 짓기 프로세스는 ctx 의 `shell.links` 로 따라온다. 관제소를 거쳐 여는 링크는 `showreg` 열쇠를 쥔다 — `showreg.purge` 는 그 열쇠를 30일이 지나도 남기고, 다른 폴더가 포트를 다시 등록하면 `register` 가 `swap_key` 로 새 열쇠를 알린다. | 없음(머리말이 정본) |
| `mylinks_view.py` | **설정 화면의 카드 둘**(이슈 #20434)이다. 「내 링크」(`#sec-links`)와 「켤 때 빠진 것」(`#sec-skipped`, 멈추거나 실패한 플러그인과 site.toml 의 틀린 링크 줄, 있을 때만)을 그리고 `POST /settings/links/<동작>`·`/settings/plugins/release` 에 갈아 끼울 카드가 든 JSON 으로 답한다. **그릴 때는 포트를 묻거나 이름을 풀지 않는다** — 값싼 판정과 마지막으로 안 상태로 그리고 `look` 이 실린 뒤에 채운다. 못 읽으면 그 카드만 한 줄로 바뀐다. 꼴은 `web/mylinks.css`, 문구의 정본은 시안 `specs/2026-12-15-own-tools-links-mockups` 다. | 없음(머리말이 정본) |
| `connectstart.py` | **내 도구 이어 붙이기 시작**(이슈 #20434 판 4)이다. `start` 가 도구 폴더를 정리하고(`clean_folder` — 절대경로·실경로·읽을 수 있는 폴더, 관제소 상태 자리와 그 안은 거절) `[내 도구 잇기] <폴더 경로>` 이슈를 만들고(같은 제목·태그 `도구잇기` 의 열린 이슈가 있으면 그 이슈, 산 세션이 있으면 띄우지 않는다) `prompts/connect-tools.md` 를 본문에 채운 뒤 `issues._launch_core` 로 opus·high·상한 90·보통 모드 세션을 띄운다. `fieldstart.start` 를 줄인 꼴이다 — 저장소는 고르지 않고(기본 저장소) 살려 둠은 켜지 않는다. 조사 전용 모드는 닫기와 행동을 막아 쓰지 않는다. 설정 키는 없다(발사 값은 고정 꼴). 화면 폼 `POST /settings/connect`, API `POST /api/connect/start`(`handle_api`), CLI `bin/connect` 가 모두 `start` 를 지난다. | [`connect.md`](connect.md) 0절 |
| `connect_view.py` | 설정 화면 「내 도구 잇기」 카드(`#sec-connect`, 이슈 #20434 판 4)다. 「내 링크」 카드 바로 뒤, 저장 폼 밖에 서고 제 폼이 `POST /settings/connect` 로 간다. 꼴은 `.card.set-sec` 에 입력 줄 `.cn-row`(`web/settings.css`)를 더한 것이다 — 폰(390px)은 이름·칸·단추가 줄마다 서고 데스크톱은 한 줄이다. | `connect_view.py` 머리말 |
| `menu_days.py` | **고치기 화면의 「30일 연 날」 셈**을 맡는다(이슈 #1647 설계 6.7). 정의는 순수 함수 `open_days` 하나다(GET·상태 200·`hdr_token=N`·`ua=headless` 없음·질의 뗀 경로가 화면 경로와 같음·어제까지 30일). `cache.cached_nowait` 뒤에서 돌아 화면은 셈을 기다리지 않는다. | 없음(머리말이 정본) |
| `mymenu_page.py` | **개인 모드 `/settings/menu` 「내 메뉴」 고치기 화면, 저장 라우트(평문 ok), 30일 셈 JSON**을 맡는다(이슈 #1647). 모든 화면 행을 서버가 한 번씩 그리고 `web/mymenu.js` 가 세 목록(내 메뉴·「도구 모두 안」 묶음·숨긴 화면) 사이로 옮긴다. 「도구 모두 안」도 끌기와 ⋯ 옮기기로 차례와 묶음을 바꾸고 숨기기·되살리기·「기본 차례로」가 선다(이슈 #20252). 묶음은 상자(`.mm-grp`)마다 머리에서 이름·차례·지우기를 고치고 「묶음 더하기」가 카드 바닥에 선다(이슈 #20514 — 새 묶음 틀 `<template>`·뿌리 `data-g*` 값은 머리말). | 없음(머리말이 정본) |
| `keys_page.py` | `/keys` 단축키 화면이다. 설명이 곧 설정이다(`?` 겹침 바닥 링크의 목적지 — 화면 꼴은 [`console-screens.md`](console-screens.md) 「`/keys` 단축키」 「화면 꼴」, 이슈 #2345). 전체 폼(`_form=keys`)과 부분 POST 를 가르는 표식은 settings_page 와 같은 규칙이고, 부적합이 하나라도 있으면 한 행도 안 쓰고 알림 카드를 낸다. 접힌 메뉴의 묶음 머리는 `ui.fold_screens` 가 내 묶음 이름으로 낸다(이슈 #20514). | 없음 |
| `keyuse.py` | **관제소 키 사용 날 기록**이다(이슈 #2346). `g`+간 곳·`;`·`r`·`?`·결정 숫자 답·한 창 여러 칸의 묶음 키 다섯(`desk:group`·`desk:pane`·`desk:move`·`desk:count`·`desk:menu`, 이슈 #20156)과 테마를 사람이 고른 날(`theme:<값>`, 이슈 #20279 판단 11·42·75 — 보기 설정 판·대화 보기 설정 시트·설정 「보기」 카드가 `wdView.pickTheme`/`usedTheme` 로 적는다, 시작·되살림은 안 적는다. 30일 뒤 `bin/key-days` 의 `테마 고름 → …` 줄이나 `SELECT day,key FROM key_use WHERE key LIKE 'theme:%'`)을 사람·날·키마다 한 행(`tracker.key_use`)으로 적는다 — 지표가 원시 횟수가 아니라 쓴 날 수라서(ux 프로필 2절) 횟수는 처음부터 없다. 쓰는 길은 `keys.js` 의 `used()`(테마 고름은 `view.js` 의 `usedTheme`) → `POST /keys/used`(같은 날 같은 키는 브라우저가 한 번만 보낸다) 하나, 읽는 길은 `bin/key-days`(읽기 전용 연결) 하나다. | 없음(머리말이 정본) |
| `keytable.py` | **키 표 하나**(이슈 #2345 판단 18)다. 키 설명이 세 곳(`helpRows`·`keys_page.FIXED`·`_keyActs.keys`)에 따로 적혀 어긋나던 것을 한 표로 모았다. `/keys` 고정 키(`keys_page.FIXED = fixed_rows()`)가 서버에서 읽고, `ui` 가 `as_json()` 을 키 자산 앞에 `window._WDKEYS=…;` 로 실어 `?` 겹침·툴팁 끝 키가 같은 표를 읽는다. 자료만 든다(`ui` 를 import 하지 않는다). | `keytable.py` 절 |
| `web/kbdbase.js` | **늘 실리는 키 바탕**(이슈 #2345 판단 26·27·28)이다. 단축키를 꺼도 남아야 하는 키 — 글 칸·거르기 칸의 Esc 복귀, 거르기 칸(`[data-wd-filter]`) 안 ↓·Enter, `a.kjump` — 와 그것이 쓰는 행 모집단(`ROWSEL`·`rowEntry`·`rows` …)을 든다. 셸 번들(`SHELL_JS_PARTS`) 끝 조각 `ui.KBDBASE_JS` 라 키 자산보다 먼저 돌고, `keys.js` 는 모집단을 `window._kb0` 에서 받는다. | `web/kbdbase.js` 절 |
| `web/fresh.js` | **화면 신선도 스크립트**(이슈 #20004)다. 셸 번들(`SHELL_JS_PARTS`) **맨 끝** 조각 `ui.FRESH_JS` 라 `ui.page` 를 쓰는 모든 화면에 실린다. 뒤로가기·탭 복귀 다시 받기, 보이고 포커스가 있는 위층 창의 `GET /fresh` 긴 대기, 바쁜 화면의 「새 변경 있음」 줄, `data-stay` 폼·`data-sheet` 링크, 입력 표지(「답함 · 보내는 중」·「저장됨」)와 다른 탭 알약을 맡는다. 다섯째 일은 재는 줄이다(이슈 #20060) — 위층 창이 화면이 선 뒤 한 번, 되살아날 때마다 한 번 `GET /fresh?move=` 를 싣고 답은 안 읽는다. 화면 낱말은 주소로 정한다(`F.pure.movePage`). 필터 칸(`[data-wd-fbar]`)은 뿌리를 갈아 끼워도 옛 칸을 새 뿌리의 그 자리로 옮겨 산다(옮긴 뒤 초점·캐럿을 되돌린다) — 거기 친 글·초점은 바쁨이 아니고 한글 조합(`F.composing()`) 중만 미룬다(이슈 #20485). | 「화면 신선도 감시기」 절 · [`console-screens.md`](console-screens.md) 「신선도 규칙」 |
| `web/menucnt.js` | **메뉴 숫자 스크립트**(이슈 #20115)다. `/menu-counts` 를 묻고 하단 탭·레일·드로어·폰 시트의 세 칸에 숫자를 붙인다. 셸 번들이 아니라 드로어 바로 뒤에 서는 자산(`ui.MENUCNT_JS_URL`)이다. 답의 `load`(폰 ＋ 단추의 타워 부하, 이슈 #20679)는 새 답의 것만 옮기고 `wdMenuCnt.load()` 가 {v, t, lost} 를 낸다. | 「메뉴 숫자」 절 |
| `web/sw.js` | **서비스 워커**(이슈 #2406 W1)다. 화면에 싣지 않고 콘솔이 고정 주소 `{접두}/sw.js` 로 낸다(`ui.SW_JS`, `text/javascript`·`no-cache`·토큰 없음 — 해시 자산 이름이면 배포마다 등록이 갈린다). 등록 범위는 `{접두}/` 이고 등록은 웹 푸시 플러그인 화면 스크립트가 한다. push 평문을 못 읽어도 알림은 늘 띄우고, `closeTags` 의 알림을 먼저 닫고, 맨 위 카드(`wd.status`)는 관제소 창이 앞에 있어도 소리 없이 바꿔 끼며(늦게 온 옛 카드는 새 건수를 안 덮는다), 소리·그림은 `look(tag, url)` 이 표지와 주소 쿼리로 고른다(결정 장 `wd.dec.<이슈>` 는 `n<id>` 와 같은 할 일 그림에 소리·`renotify`, 쿼리 `wds=0` 은 `wd.status`·`wd.acct` 를 뺀 모든 표지의 소리만 끈다, 이슈 #20415), 탭·단추는 마지막으로 보던 창 위에 알림 화면을 덮고(`web/noteover.js`), 못 덮으면 그 창을 옮기거나 새 창을 연다(「알림을 눌렀을 때」 절). 따로 창(주소 질의 `chrome=0`)은 후보에서 뺀다(이슈 #20297). 관측은 `{접두}/webpush/event` 에 GET 한 줄이다(서비스 워커엔 콘솔 토큰이 없다). 못 닿으면 캐시 `wp-events` 에 두었다가 다음 알림·탭·앱 열기 때 보낸다. 아이콘은 등록 쿼리 `icon`(같은 출처 `/assets/` 경로만)에서 받는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `palette.py` | 검색 창의 0층 자료와 옛 팔레트 자료(이슈 #780 → #1409)다. `GET /palette/items` 가 세 가지를 토큰 없는 JSON 으로 낸다. 화면 목록(`hotkeys.screens()` 순서, 배정 글자), 열린 이슈(open, doing, hold 를 /issues 정렬로, 보관분 제외), 번호 문법(`jump` 키, `jump.palette_patterns()` 가 준 정규식 원문)이다. `GET /search/layer0`(`layer0`, `no-store`)은 거기에 그 사람의 최근 연 것 50·최근 찾은 말 5·고름 사본을 더한다 — 창이 페이지 로드 뒤 한가할 때 한 번 받아 첫 글자부터 네트워크 없이 그린다. Ctrl+K 팔레트 창은 #1409 에서 걷었고 `web/palette.js` 는 검색 창 「동작」의 재료(이 행·이 화면의 버튼 모으기와 누르기)만 든다. keys 에셋에 이어 붙어 단축키를 켰을 때만 실린다. | [`console-screens.md`](console-screens.md) 「입구는 창 하나다」 |
| `jump.py` | 번호 주소 해석기(이슈 #835)다. `PATTERNS` 표가 문법의 정본이고 팔레트 스크립트가 받는 정규식도 여기서 나온다. `resolve` 는 실제로 있는 대상만 `Target` 으로 낸다. 곧장 이동할지의 판정은 `_direct` 한 식이고, 화면들은 `lookup` 으로, 연결을 쥔 호출부는 `unique` 로 그 식에 닿는다. 부르는 자리는 `/go`, `/issues`, `/search` 와 `/search/hits`, `/palette/items` 다. | 없음 |
| `icon_scan.py` | MSR 아이콘 이름 추출 규칙 **한 벌**이다. 재생성 스크립트와 테스트 게이트가 공유한다. 폰트가 가진 ligature 도 읽는다. | [`icons.md`](icons.md) |
| `iconwords.py` | **아이콘 뜻 사전의 기계 읽는 꼴**(이슈 #20278)이다. `ICONS`(아이콘 → 글 이름 틀)·`KEEP`(글자를 남기는 단추의 갈래별 이름)·`as_json()`(라이브 하네스 `tests/live/button-rules.mjs` 가 읽는다). 표준 라이브러리만 쓴다. `docs/icons.md` 「뜻 사전」 표와 같은 아이콘을 들어야 하고, 그물은 `tests/test_button_rules.py` 다. | [`icons.md`](icons.md) |
| `bin/regen-msr-subset` | `assets/msr.woff2` subset 을 다시 만든다(개발자 로컬, fontTools). `assets/msr-icons.txt` 와 `web/shell.css` 의 `?v=` 도 갱신한다. | [`icons.md`](icons.md) |
| `assets/make-icons` | `console-icon.svg` 에서 PNG 192, 512 를 다시 만든다(개발자 로컬, google-chrome + PIL). 산출 PNG 도 커밋한다. 런타임은 표준 라이브러리만 쓰기 때문이다. | 없음 |
| `bin/install-console-app` | 머신의 Chrome 에 관제소를 **설치형 앱**으로 등록한다(이슈 #716, https 전환은 #732). 정책 두 개(`WebAppInstallForceList`, `DefaultBrowserSettingEnabled`)를 `/etc/opt/chrome/policies/managed/` 에 깔고, xdg `http`, `https` 핸들러를 스킴별 이전 기본 앱 기록과 함께 건다. 머신마다 한 번 돌리고, `--remove` 가 두 스킴을 다 되돌린다. 이슈 #20149 부터 이 머신 콘솔의 「도메인으로 열기」가 켜져 있고 도메인 주소가 서면(`notify.domain_base()`, 읽기만) 핸들러에 `--domain <도메인 주소>` 를 함께 건다. `--domain <주소>`·`--no-domain` 이 설정을 덮고, 꼴이 틀린 주소는 아무것도 고치기 전에 거절한다. 직접 주소는 env `WATCHDOG_OPS` 를 먼저 보고 없을 때만 `config.OPS_SVC_BASE` 를 읽는다(파일 몇 개만 복사한 노트북 몫). 다시 깔 때 걸리는 것이 지금과 다르면 먼저 보이고 묻는다. | [`install-app.md`](install-app.md) |
| `bin/console-app-open` | xdg `http`·`https` 핸들러다. 관제소 주소는 앱 창으로, 나머지는 Chrome 으로 보낸다. 저장소 모듈을 import 하지 않는다(`~/.local/bin/` 에 복사돼 돈다). `--domain` 을 받으면(이슈 #20149) 직접 주소의 화면과 내 도메인 주소를 도메인 앱으로 열고, 도메인(`<팀 서버>/api/v1/health`)이 0.5초 안에 안 닿고 직접 주소(TCP)가 닿을 때만 직접 앱으로 연다. 재는 것은 관제소 링크이고 답에 따라 갈 곳이 달라질 때뿐이다. 시험 `tests/test_pwa.py`·`tests/test_console_app_open.py`. | [`install-app.md`](install-app.md) 「핸들러가 링크를 가르는 규칙」 |

#### 플러그인 자리

핵심이 플러그인에게 열어 둔 자리다. 동그라미 번호(⑤, ⑦, ⑧, ⑨)는 플러그인 분리 설계의 자리 번호다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugin_registry.py` | **플러그인 등록부**(이슈 #929)다. 핵심 밖 기능을 디렉터리 하나로 붙이는 자리다. 찾는 곳은 `plugins/` 와 바깥 경로(`config.plugin_path`. env `WATCHDOG_PLUGIN_PATH` 키가 있으면 그 값, 없으면 site.toml `plugins.path`, 이슈 #1050)이고, 켤 목록은 `WATCHDOG_PLUGINS` → `config.PLUGINS_ENABLED` 순으로 읽는다. 둘 다 없으면 찾은 것을 켜되(바깥 경로도 포함, 결정 947.14) `OFF_BY_DEFAULT` 파일이 든 것은 빼고, 그것은 목록에 적거나 `[plugins.<이름>] enabled = true` 로 켠다(`config.wanted_plugins`, #20632). 실패한 플러그인만 끄고(등록은 한꺼번에 넣는다), 켜진 디렉터리는 sys.path 끝에 얹힌다. 알림함 기록은 import 가 아니라 `console.main` 의 `report` 가 한다.<br>등록 중 `sys.exit` 도 그 플러그인만 끈다. 등록이 20초(`REGISTER_LIMIT_SEC`)를 넘기면 상태 뿌리의 `plugin-held.json` 에 이름과 코드 해시를 한 번 적고 프로세스를 종료 코드 75 로 끝내며, 다음에 싣는 프로세스가 그 이름을 건너뛴다(이슈 #20434). 기록은 그 플러그인의 `*.py` 가 바뀔 때만 저절로 풀리고, 다른 것을 고쳤으면 `release(이름)`(설정 화면 「다시 켜기」)을 불러야 한다. 어느 쪽이든 다음에 싣는 프로세스부터다. 건너뛴 것의 알림은 콘솔은 `report`, 배치는 `run_due` 의 `report_held` 가 낸다. 기록을 못 쓰는 상태 뿌리와 프로세스째 죽는 플러그인은 못 막으므로 환경변수 `WATCHDOG_PLUGINS=` 로 플러그인 없이 띄운다. 마지막 `load_all` 결과는 `LAST_RESULTS` 에 남고, 멈춘 기록 때문에 건너뛴 것은 `Result.held` 가 참이라 그냥 실패와 갈린다. `skipped_rows()` 는 설정 화면 「켤 때 빠진 것」의 줄 `[(이름, 갈래, 까닭)]` 을 이름 순으로 준다. 갈래는 `hung`(멈춘 기록이 있어 다음에도 건너뛴다), `again`(기록이 풀려 다음에 띄울 때 다시 싣는다), `failed`(등록이 졌다)다.<br>플러그인이 받는 창구 `Reg` 에는 `sink(이름, 함수)` 가 있어 알림 발송처를 등록한다(이름은 `[a-z][a-z0-9_]*`, 겹치면 거절). `load_sinks()` 는 켠 플러그인의 발송처만 싣고 라우트와 메뉴는 버린다. 콘솔 밖 프로세스가 `notify._dispatch` 를 통해 부른다. `prepare_paths()` 는 등록 없이 켠 플러그인 디렉터리만 `sys.path` 에 올린다.<br>`provider(자리, 객체)` 는 핵심이 묻기만 하는 자리에 답을 꽂는다(⑦, 이슈 #961). 자리 이름과 요구 메서드는 `PROVIDER_SLOTS` 가 정하고(`sessions`, `docs`, `infra`, `meeting_jump`, 그리고 이슈 #1051 의 `terminal` — `base()` 가 ttyd 주소), 넣은 것은 `PROVIDERS` 에 산다. 이미 누가 차지한 자리면 그 플러그인을 끈다.<br>`fragment(자리, 함수)` 의 자리는 `FRAGMENT_SLOTS` 가 연다. 이슈 #1051 이 둘을 더했다. `infra.hub` 는 현황 점검 탭(`/infra/check`) 오른쪽 열 맨 위 판 자리이고(home 의 워크스페이스 ttyd 타일이 걸던 자리 — 이슈 #20163 에서 타일을 걷어 지금은 거는 플러그인이 없다), `batch.footer` 는 배치 화면 맨 아래 줄이다. 이슈 #20223 판 1 이 `batch.place` 를 더했다 — 함수는 `fn() -> {"place": 저장소 키, "at": "server"|"end", "html": 글}` 이고, 배치 화면이 그 저장소 판의 「공용 · 팀 서버가 돌린다」 갈래 안 한 줄(`server`)이나 판 끝(`end`)에 싣는다. 등록 안 된 키·판 없는 키·틀린 값은 `batch.footer` 자리(바닥)로 간다(edgesquare 의 143 야간 봇 문단과 push 집계가 이리로 옮겼다). 이슈 #1214 가 `now.tokens`(지금 화면 토큰 칩, `place` 는 `"head"`·`"card"`, Claude 계정 플러그인이 채운다)와 `now.tiles`(지금 머리의 신호 띠)를 더했는데, 신호 띠 자리 `now.tiles` 와 오늘 화면 요약 카드 자리 `home.tile` 은 그 화면과 함께 걷었다(#2348 판 4). 콘솔이 플러그인에 넘기는 문맥(`CONSOLE_CTX`)도 같은 판에서 키 집합이 비었다 — 이음매만 남았다. `now.tokens` 를 그리던 「지금」 쪽은 #20145 판 2 로 걷었고 자리 이름은 한 판 남겼다(`now.next` 의 계정 행은 할 일 화면 계정 묶음이 읽는다 — 이슈 밖 줄은 #20256 에서 걷었다).<br>`link(id, 라벨, URL, hotkey=)` 는 드로어 「바로가기」 한 줄이다(이슈 #1051, 결정 1049.11). site.toml `[[links]]` 가 먼저 서고 플러그인 등록 순으로 뒤에 붙는다. 꼴과 글자 겹침은 메뉴와 같은 자리(`ui.add_ext_links`)에서 재고, 걸리면 그 플러그인을 끈다. 링크가 하나도 없으면 드로어는 「바로가기」 머리를 그리지 않는다.<br>`prefix(접두, 함수)` 는 경로 한 갈래를 통째로 받는 GET 접두 행이다(판 B Task 7). 함수 계약은 `get` 과 같고, 접두는 `/` 로 시작하고 `/` 로 끝나는 두 글자 이상이다. 끝 `/` 를 요구하는 까닭은 접두 행이 옛 사슬보다 먼저 맞아 사슬의 맨 경로(`/ai` 흡수 리다이렉트)까지 삼키기 때문이다. 페이지 함수의 body 가 바이트 조각 이터레이터면 콘솔(`_plugin_stream`)이 헤더 뒤 조각마다 write 와 flush 를 한다. 헤더가 나간 뒤의 예외는 500 으로 돌리지 않으며, 끝에 이터레이터의 `close()` 를 늘 부른다.<br>`view(화면, key, 라벨, 함수, after=None)` 은 코어 화면 하나(지금은 `/plan`, `VIEW_SCREENS`)의 나눔 단추에 보기 칸을 더한다(이슈 #2348 판 3). 함수는 `render(token, q, today=None) -> 본문 HTML 조각`이고, 코어 보기 이름(`RESERVED_VIEWS`, `/plan` 은 `gantt`)·다른 플러그인 key 와 겹치거나 모르는 `after` 면 그 플러그인을 끈다. 화면 쪽은 `screen_views(화면)` 으로 읽는다.<br>조각 자리 `settings.domain`(이슈 #20149)은 설정 「도메인으로 열기」 카드의 옮기는 차례에 걸음을 더한다. 함수는 `fn(domain, direct) -> "<li>…</li>"`(없으면 빈 글)이고 `domain` 은 끝 `/` 없는 도메인 주소, `direct` 는 직접 주소로 연 화면이면 참이다. 도메인이 지금 열릴 때만 부르고, 첫 걸음(앱 깔기) 뒤에 선다(주소 설정을 바꾸는 걸음은 이슈 #20219 로 걷혔다). 웹 푸시 플러그인의 `wppage.move_steps` 가 채운다.<br>`scope_skip(접두)` 는 주소 질의 `repo=` 를 제 뜻으로 읽는 화면 경로를 등록한다(이슈 #20179 판 6 — gitbench 의 `/gitbench?repo=<첫 저장소>`). 사외 길에서는 `repo=` 가 탭이 기억한 보는 저장소라, 그 경로는 핵심 `scope.OTHER_REPO` 처럼 탭 범위를 `wdscope=` 로 싣는다. 접두는 `/` 로 시작하고 `/` 로 끝나지 않는 앱 경로이고, 싣는 자리(`_scope_skips_add` → `scope.add_other_repo`)가 넣으며 사외 길 문서의 `<html data-relay-skip>` 이 브라우저에 알린다.<br>`scope_follow(경로, 이름)` 은 보는 저장소를 따라가는 플러그인 화면을 등록한다(이슈 #20183 판 3 — DB 화면 `/dbbench`). 첫 값을 보는 저장소(`ui.peek`·`ui.scope`)로 정하고 고르개의 `wd:scope` 를 들어 따라가는 것은 화면 몫이고, 등록은 셸에 그 사실을 알린다 — 고르개 판 「따라가는 화면: …」 줄의 머지 큐 뒤에 이름이 든다(`scope_picker.follows_text`). 핵심 `scope.FOLLOW`(서버가 본문을 거르고 잠시 보기 띠가 서는 세 화면)에는 넣지 않는다. `scope_skip` 경로 아래는 거절하고, 싣는 자리(`_scope_follows_add` → `scope.add_follow_screen`)가 넣는다.<br>현황 점검 탭의 두 조각 자리는 꼴이 정해져 있다(이슈 #20163). `infra.row` 는 `ui.kv_row` 행(들)을 내고 현황이 「슬롯 · 서버」 판으로 싼다. `infra.body` 는 판(카드) 하나를 낸다. | 없음 |
| `tick.py` | **주기 작업 자리(⑤)와 핵심 tick 러너**(판 D, 판 C)다. 감시 timer 의 진입점이다(유닛 `watchdog.service`, `WATCHDOG_PLUGIN_PATH` 로 개인 플러그인을 찾는다). 플러그인은 `reg.tick(이름, fn)` 으로 일을 건다. `tick.main()` 은 켠 플러그인의 화면 밖 자리(일, 발송처, 동작 목록, 알림 해소 판정 — 이슈 #2355)를 싣고, 등록된 일을 한 번씩 돈 뒤 핵심 점검 열을 하나씩 가둬 돈다. 첫째가 자체 점검(`selfcheck.run`, 이슈 #1051)이다. 상시 슬롯 실패 알림 #421 이 이 길이다(상세 [`monitoring.md`](monitoring.md)).<br>세션 막힘과 종료 감지(`check_agents`, 스펙 D)는 `claude agents --json` 스냅샷을 비교해(`~/.watchdog/agents-state.json`, `config.AGENTS_STATE_PATH`) notify=1 세션만 알린다. `check_agents` 바로 뒤에는 막힌 자동 수리와 배치 세션을 막힘마다 한 번 알리는 `check_repairs`(이슈 #20277 — 「`autorepair.py`」 절)가, 그 뒤에는 해소된 폰 알림 거두기(`retract.sweep`, 이슈 #2354 — 「`notify.py`」 절)가, 그 뒤에는 답 없는 권한 요청 다시 알리기(`check_perm_asks`, 이슈 #20020 — 「`permask.py`」 절)와 일 끝남 그물(`workspan.sweep`, 이슈 #20134 — 닫기 처리기 밖에서 닫혀 끝난 일에 「일 끝남」을 보낸다)이 돈다. 조용시간 해제 digest(`check_quiet_release` — 제 알림이 따로 나가는 열린 권한 요청은 건수에서 뺀다), 낮 통지 묶음(`check_notice_digest`, 이슈 #1231)과 인계 잠금 정리(`sessguard.resolve_leases`)도 여기서 돈다.<br>멈춘 조정 하위 이슈 감시(이슈 #883)는 인계 잠금 정리 뒤, `poke_coord_mail` 앞에서 `coord.check_stalled` 를 부른다. 머지됐는데 열린 채 산 세션이 없는 하위 이슈가 15분 이어지면 이슈 조정자 우편에 멈춤 사건(`stall`) 한 건과 사람 알림 한 건을 남긴다. 우편만 쓰고, 보내기는 찌르기가 콘솔에 맡긴다.<br>끝의 두 일은 새 버전 확인 `update_check`(`updateinfo.tick_check`, 이슈 #20310 — 공개 설치에서 설정 간격이 지났을 때만 공개 저장소에 닿는다, 아래 「업데이트 읽기(`updateinfo.py`)」)와 새 버전 저절로 깔기 `auto_update`(`autoupdate.tick`, 이슈 #20877)다. | [`coordinator.md`](coordinator.md) 4절 |
| `ops.py` | **동작 목록 자리(⑧, 판 C)**다. 이름 → (티어, 실행) 허용 목록이다. 핵심 동작은 relay 셋이고 플러그인은 `reg.op(name, spec)` 으로 더한다(spec 계약은 모듈 머리말). 파라미터 검증(`int`, `pid`, `track`, `text`, 검증 함수)도 여기 하나다. `dispatch.resolve` 가 묻는 유일한 표다. KeyError 는 미등록뿐이고, 동작 함수 안에서 난 KeyError 는 RuntimeError 로 올린다. 플러그인 동작 이름이 핵심이나 다른 플러그인 이름과 겹치면 `check` 가 그 묶음을 거절한다. | 없음 |
| `posted.py` | **관제소가 세션에 넣은 글 알아보기**(이슈 #20899)다. 기록에는 다른 세션의 글이나 사람이 친 글로 남는 것을 글 머리로 가려 결정 답(`answer`)·팀원의 답(`ask`)·관제소 글(`note`)로 낸다. 세션에 넣는 글의 머리를 바꾸거나 새로 지으면 여기와 `tests/test_posted.py` 를 함께 고친다. | 모듈 docstring |
| `prompt_pieces.py` | **프롬프트 조각 자리(⑨, 판 C)**다. 발사 프롬프트의 「사람에게 알려라」 셸 한 줄(`notify_cmd`)을 낸다. 기본은 `bin/notify` 이고 플러그인은 `reg.prompt_piece` 로 바꿔 낀다. 정적 글의 표식은 `fill` 이 바꾼다.<br>기계 자리표시 셋(`MACHINE`, 이슈 #1052·#1153)은 두 번에 나눠 채운다. 발사문·대화 글은 f-string 이든 정적 글이든 `{wd_bin}`(`config.CLI_BIN`)·`{wd_dir}`(`DEPLOY_DIR or WD_DIR`)·`{wd_ctx}`(`CTX_CMD`)를 쓰고, 콘솔 쪽 `fill` 은 이 셋을 남긴다. 실행기(`dispatch` 의 launch·resume·chat 처리기)가 실행 직전 `fill_machine` 으로 채우고, 채운 뒤 홑중괄호 `{wd_…}` 가 남으면 그 일은 `refused` 다. 사람 글(이슈 제목·본문·로그·합격선·원장·대화 글)을 끼우는 자리는 `protect` 가 겹중괄호로 감싸 글자 그대로 남긴다. 화면·CLI 출력·HTTP 응답으로만 나가는 안내는 `config.CLI_BIN` 을 바로 잇는다. | [`deploy.md`](deploy.md) 「관제소 디렉터리와 배포 자리」 |
| `sessionref.py` | **세션 제공자 자리**(⑦, 이슈 #961)다. 핵심 화면이 세션 대화 링크를 걸거나 지난 세션을 찾을 때 부르는 창구다. `get()` 이 등록된 제공자를 감싸 내고(메서드가 던지면 빈 값으로 접는다), 없으면 `NULL`(링크 없음)이다. 메서드 여덟은 `METHODS` 에 있다. 콘솔 밖 프로세스에는 제공자가 없다. | 없음 이름과 링크만 필요하면 `names_by_id()` 로 부른다 — 제공자의 선택 메서드이고, 없으면 `by_id` 로 읽는다(이슈 #20443). |

#### 알림

| 파일 | 책임 | 상세 |
|---|---|---|
| `notify.py` | **알림 원장 단일 통로**(이슈 #134)다. 모든 알림이 `emit()`/`emit_detail()` 을 지나 세 단계를 거친다. ① `notification` 표에 적재한다. ② 게이트를 판정한다(조용시간, 음소거, 최소중요도, dedup, suppress, 그리고 개인 모드의 종류별 받는 방식과 몰림 억제. 폰에 가는 규칙은 「`notify.py`」 절). ③ 통과분만 `_dispatch` 가 켠 발송처로 보낸다.<br>발송처는 모듈 안 `_SINKS` 표(이름 → `send(note) -> bool`)에 있고 핵심이 싣는 것은 `discord` 하나다. 플러그인은 `register_sink(이름, 함수)` 나 묶음 등록 `register_sinks(쌍 목록)` 으로 더 얹는다. 묶음 안에서 이름이 겹치거나 이미 다른 함수에 걸린 이름이 하나라도 있으면 묶음 전체를 거절한다. 같은 함수를 다시 등록하는 것은 허용한다.<br>켠 목록은 `enabled_sinks()` 가 환경변수 `WATCHDOG_NOTIFY_SINKS`(없으면 `config.NOTIFY_SINKS`. 그 값은 site.toml `notify.sinks`, 없으면 `discord`)에서 읽는다. 켠 이름이 표에 없고 이 프로세스가 아직 안 실었으면 `_dispatch` 가 `plugin_registry.load_sinks()` 를 프로세스당 한 번 불러 싣는다. 하나라도 성공하면 `sent=1` 이고, 켠 발송처가 없으면 원장에만 `sent=0` 으로 남는다. | `notify.py` 절 |
| `notifshape.py` | **알림 꼴 하나**(이슈 #20415 판 3) 순수 함수 — 갈래·종류·제목·본문·주소·`about`·`gist` 를 받아 제목 `<갈래 머리 말> · <무엇이·어디서>`, 본문 `<요지>` 다음 줄 `→ <갈 곳 이름>` 을 낸다(`shape`·`place_of`·`scrub`·`strip_lead`, 갈 곳 표 `PLACES`). `notify.shape_note` 가 발송 직전 note 에만 건다(원장 행은 호출부가 준 그대로, 계정 종류 제외, 터지지 않음). | `notify.py` 절 |
| `sinks.py` | **핵심 발송처 Discord 웹훅**(이슈 #949)이다. `discord_send(note)` 가 `~/.watchdog/discord-webhook` 첫 줄의 URL 로 보낸다. 이 파일은 비밀값이라 사용자가 권한 600 으로 직접 만든다. 없으면 `False` 를 돌려주고 알림은 알림함에만 남는다. `notify.emit` 만 이 모듈을 부른다. | 없음 |
| `viewing.py` | **대화 면을 보는 중인가**(이슈 #20173)다. 대화 면(`web/sessionchat.js`)이 15초마다 보내는 `POST /issues/<id>/talk/seen` 을 `mark` 가 콘솔 메모리와 파일(`tracker.DB_PATH` 옆 `viewing.json`, 이슈마다 10초에 한 번)에 적고, `seen` 이 30초 안이면 참이다. 배치는 따로 도는 프로세스라 파일로 본다. DB 는 안 쓴다. 보는 중이면 새 결정의 첫 폰 알림(`batch.push_new_decision`)은 원장에 사유 `seen` 한 줄만 남기고 `defer` 로 1분마다 다시 재다 떠나면 보낸다. 묶음 깨우기(`batch.wake_quiet_decisions`)는 보는 중인 이슈를 건너뛴다. | [`console-screens.md`](console-screens.md) 「보는 중이면 결정 알림을 미룬다」 |
| `notifications.py` | `/notifications`(알림함) 화면이다. 목록, 종류 칩, 읽음, 모두읽음과 게이트 설정 폼이 있다. | `notifications.py` 절 |
| `todos.py` | `/todos`(할 일) 화면이다(이슈 #1478, 이슈 #2145 가 일곱, 이슈 #20787 이 여덟 갈래로 넓혔다). `render_page` 가 골격(갈래 띠 `band_html`, 내가 할 일, 리포트 할 일과 접은 할 일, 내 차례 이슈, 끝낸 할 일 접이)을 그리고, `render_fragment` 가 조각 `GET /todos/next?part=top\|rep`(답 기다림·머지 실패·멈춤·계정, 안 본 리포트)을 낸다. 조각 재료는 `next_action.collect` → `card` 로 모아 보는 사람별로 2초 다시 쓰고 읽기 실패 때는 15분 안의 마지막 값을 경고 띠와 함께 낸다. 맡길 거리에 선 이슈도 위 조각이 낸다(`data-give`, 골격은 작업 흐름을 모으지 않는다 — 이슈 #20619). 모든 행은 `hub_row` 한 부품이고 앞 다섯 갈래의 글·단추는 `next_view`·`now_view` 함수를 부른다(옛 「지금」 카드 HTML 은 건드리지 않았다 — 그 쪽은 #20145 판 2 로 걷었다). 「했다」(`/todos/done`, `id` 여러 개)와 「되살리기」(`/todos/undone`)를 받는 `handle_done`·`handle_undone` 도 여기 있다. 같은 세 줄을 알림 본문용 글로 내는 `card_lines` 도 있다 — 세션 종료(`tick`)와 완료 리포트(`/api/notify` 의 `report_done`) 알림이 쓴다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `todos_model.py` | **`/todos` 의 재료**(이슈 #2145)다. HTML 을 만들지 않는 순수 데이터 모듈이다. 여덟 갈래의 순서와 이름(`KINDS`·`NAMES`), 기다린 시간 글(`wait_text`·`minutes_since`), 리포트 할 일을 이슈별로 붙이는 정렬(`group_todos`), 내 차례 이슈 행과 접는 줄의 수(`mine_issues` — 열린 결정이 있는 이슈는 빼고, 담당 「직접」인 기술지원·조수 아닌 「내가 함」 행(`is_direct_row`)은 걷는다), 「내가 할 일」 행(`own_issues`), 접는 판정(`fold_rule`·`fold_why`·`split_todos`·`front_todos`, 이슈 #20787), 밀어 둔 결정(`deferred_decisions`)과 그 가운데 이슈가 답 기다림 행에 서지 않은 것(`deferred_outside`)을 낸다. 앞 다섯 갈래의 후보는 `next_action.collect` 가 모으므로 여기서 다시 계산하지 않는다. 이 모듈은 레이어 경계 목록(`CORE_MODULES`)에 들어 있다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `web/todos.js` | **`/todos` 의 화면 동작**(이슈 #2145)이다. 조각이 끼워질 때 갈래 띠를 다시 그리고(규칙은 `todos.band_html` 과 같다), 조각 직후 450ms 는 행 안 누름을 버리고, 마우스 펼침과 폰 상세 시트(`esqSwipe.detail`)를 달고, [했다]·[봤음]·「모두 했다」와 왼쪽 밀기를 공통 밀기 엔진의 10초 유예(`esqSwipe.defer`)로 보낸다. 유예 중에는 조각 다시 받기를 미루고, 끼워진 조각에서 접힌 행을 다시 접는다. 주기 새로고침은 없다. `web/swipe.js` 다음에 `ui.TODOS_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `web/todos.css` | **`/todos` 의 스타일**(이슈 #2145)이다. 이름은 모두 `.td-` 접두이고 변수는 `.td` 안에만 건다(글자 14px/1.5, 행·띠 48px, 단추 마우스 32px·터치 44px). 색은 `web/shell.css` 토큰만 쓴다. `ui.TODOS_CSS` 로 실리고, 고아 파일 그물(`tests/test_web_assets.py`)에 든다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」 절 |
| `permask.py` | **권한 요청 폰 답**(이슈 #1992·#20020)이다. 백그라운드 세션이 사람 승인을 기다리면 세션 훅 `claude-plugin/hooks/perm-ask.py`(`PermissionRequest`)가 `POST /api/perm` 으로 요청을 만들고, 이 모듈이 표 `perm_ask` 에 행을 넣고 1회용 키를 만들어 알림(종류 `perm_ask`, prio 4)을 낸다. 사람은 알림이 여는 `GET /perm/<키>` 에서 승인·거절하고, 훅은 `GET /api/perm/<id>` 로 답을 읽어 세션에 낸다. 요청은 훅이 묻는 동안(맥박 `seen_at`) 열려 있고, 호출이 먼저 끝나면 훅이 까닭과 함께 닫는다. 개인 모드만이다. | `permask.py` 절 |
| `bin/notify` | **발송처와 무관한 알림 CLI**(이슈 #949)다. `bin/notify "<제목>" [--body <본문>] [--url <링크>] [--prio <1~5>] [--kind done\|ask] [--issue <N>]`(중요도 기본 3). `--kind` 는 세션 리포트 갈래다(이슈 #1236). `done` 은 완료 리포트(`report_done`), `ask` 는 결정·확인 요청(`report_ask`)이고 없으면 `other` 다. `--kind` 를 틀리면 stderr 한 줄을 남기고 갈래 없이(`other`) 보낸다. `--issue` 가 없으면 제목 머리의 `#N` 을 이슈로 읽는다(`notify.issue_from_title`, 0 이하 번호도 없는 것으로 친다). 먼저 관제소 `POST /api/notify`(`console._post_api_notify`, 헤더 토큰, 폼 `title`·`body`·`url`·`prio`·`kind`·`issue` — 1~5 밖 정수는 끝으로 붙이고 정수가 아니면 400, `kind` 가 `done`·`ask`·빈 값 밖이거나 `issue` 가 양의 정수·빈 값 밖이면 400)로 부탁해 콘솔 프로세스가 `notify.emit(종류, …, issue_id=…)` 를 부른다(이슈 #1153). `kind`·`issue` 는 준 것만 싣는다. 토큰은 env `WATCHDOG_TOKEN` → `~/.watchdog/token` 이다. 토큰이 없거나 요청을 보내기 전에 닿지 못하면(`URLError`) 같은 프로세스에서 `notify.emit` 을 부른다. 콘솔의 거절(HTTP 4xx·5xx)과 보낸 뒤 응답 없음(읽기 시간 초과)은 다시 보내면 중복이라 폴백하지 않고 stderr 한 줄만 남긴다. 종료 코드는 항상 0 이다. 알림이 실패해도 세션이 막히면 안 되기 때문이다. 세션 셸에는 `WATCHDOG_NOTIFY_SINKS` 가 없어도 site.toml `notify.sinks` 를 따른다(이슈 #1050). 옛 `phone-say` 래퍼는 이슈 #2542 에서 걷었고, 세션은 이 CLI 를 바로 부른다. | 없음 |

#### 세션 발사와 세션 대화

| 파일 | 책임 | 상세 |
|---|---|---|
| `claude_run.py` | 세션 발사, 조회(`claude agents --json`), 종료(`claude stop`)의 argv 빌드와 출력 파서다. CLI 계약 상수 셋(`MODELS`, `EFFORT_LEVELS`, `PERM_MODES`)이 여기 살고, `build_argv` 가 셋 다 허용목록으로 끊는다. ssh 가 argv 를 공백 join 해 원격 셸에 넘기기 때문이다. `respawn_opts`·`set_respawn_opts`(이슈 #20061)는 잡의 `state.json` `respawnFlags` 에서 `--model`·`--effort` 두 짝만 읽고 고치는 비지원 경로다 — 못 읽으면 아무것도 안 바꾸고, 짝이 없으면 끝에 붙인다. 잡 파일 자리는 `job_path`(거울까지 읽기)와 `job_here`(이 PC, 고치기)로 갈리고, 다른 PC 의 세션의 잡 파일은 고치지 않는다(이슈 #20676). | `claude_run.py` 절 |
| `dispatch.py` | **공유 실행 코어**다. resolve, run_op, run_claude, agents, stop_session, tmux_sessions 를 둔다. `agents` 는 다른 PC 의 세션을 `pc`·`lost` 를 달아 뒤에 싣고, 정지·이어 띄우기·대화·우편 처리기는 그 세션이 있는 PC 에 시킨다(`_where`, `errand.call`). 닿지 않는 PC 면 `Elsewhere` 로 거절한다(이슈 #20676). | `dispatch.py` 절 |
| `driver.py` | **구동기 자리**(이슈 #20632)다. 세션을 띄우고 읽는 일을 누가 하는지 여기서 가른다. `claude` 는 핵심이 들고(`ClaudeDriver`) `api` 는 플러그인이 `reg.driver` 로 넣는다. 고르는 규칙(`pick`·`for_resume`), 모델과 노력 목록, 다른 구동기의 산 세션 읽기(`live_rows`), Claude 에만 있는 기능 가리기(`can`·`shows`)가 함께 있다. 공개 함수(`dispatch`·`sessguard`·`transcript`·`permask`)는 이름과 꼴을 두고 안에서 이 모듈로 가른다. | 「`driver.py`」 절 |
| `siderun.py`·`bin/side-run` | **일 하나를 일꾼에게 맡기고 보고 받기**(이슈 #20731)다. 구동기를 고르고(`_choose`), API 일꾼은 `driver.work` 로, Claude 일꾼은 `claude -p` 로 돌리고(`_claude`), API 일꾼이 지면 Claude 로 한 번 더 한다. 보고 파일(`save`)과 발사문의 「API 모델 일꾼」 절(`guide`)도 든다 | 아래 「`siderun.py`」 |
| `bin/subexec-claude-run` | claude-run 타깃측 launcher 다(타워 `~/bin/` 설치, ssh 호출). base64 를 디코드한 뒤 `claude --bg`(기본)나 `claude -p`(once, 자동 발사용)를 띄운다. 마지막 인자(perms 슬롯)는 셋 중 하나다.<br>`skip` 은 `--dangerously-skip-permissions` 다.<br>`plan` 은 `--permission-mode plan` 이다. 발사 카드의 "권한 모드 plan" 이고, **이 이슈는 설계까지만**이라는 표기이자 강제다. 세션이 계획서를 내고 승인 대기 blocked 에서 멈추며, 그 blocked 가 기존 알림을 탄다(이슈 #197).<br>`-` 는 플래그 없음, 곧 settings 기본 모드다. | `bin/subexec-claude-run` 절 |
| `preflight.py` | **발사 전 도달성 검사**(이슈 #107 5항)다. 이슈 본문에서 자원(URL, IP:port, ssh 대상, 경로)을 뽑는 순수 함수와, TCP 와 경로를 두드리는 I/O 로 나뉜다. 수동 발사는 인터스티셜을 띄우고, 자동 발사는 막고 폰에 알린다. ssh 대상은 명령줄 프록시 옵션(`-J`, `-o ProxyJump=`, `-o ProxyCommand=`)이 있거나 `ssh -G` 로 읽은 설정에 프록시가 있으면 못 잼으로 통과시킨다. 경로는 있거나, 부모가 있거나, 그 `/home/<사용자>` 가 이 머신에 없으면 통과한다. | 없음 |
| `pcmark.py` | **화면이 세션의 PC 를 말하는 꼴**(이슈 #20676)이다. 이름 표지(`label`), 닿지 않는 PC 의 글(`lost_text`·`lost_line`), 마지막 값을 잰 때(`as_of`), 도장의 눈금(`tick`)을 낸다. 거절하는 글은 `sessguard.elsewhere_why` 가 정본이라 여기서 짓지 않는다 | [`console-screens.md`](console-screens.md) 「다른 PC 의 세션(이슈 #20676)」 |
| `pclost_view.py` | **끊긴 PC 의 화면**(이슈 #20676)이다. 상자 하나(앞일, 까닭, 「기다린다」·「옮긴다」)를 이슈 목록의 머리, 행의 판, 이슈 상세, 대화, 「PC」 카드가 함께 쓴다. 판정과 글은 `pcmove` 의 것이고, 누른 답은 `web/pcmove.js` 가 그 상자만 갈아 끼운다. 노하우는 `docs/console-screens.md` 「끊긴 PC 의 고르기」 |
| `sessguard.py` | **한 이슈에 산 세션은 하나**(이슈 #841)를 지킨다. 이슈에 묶인 산 세션 판정의 정본은 CLI 레지스트리 `~/.claude/sessions/<pid>.json` 과 `/proc` 이고 `claude agents` 상태가 아니다. 시작과 깨움 검사 `check_start`, `check_wake`, 정지 확인 `stop_confirm`, 자동 발사 앞 가드 `clear_for_launch`(쉬는 관제소 세션만 정지 후 발사), 인계 잠금 `open_lease`, `resolve_leases` 가 있다. 넘기는 중 표식(이슈 #20300, `tracker.relay_active`)이 서 있으면 `check_start` 가 `RELAY_MARK_WHY` 로 거절한다 — 넘기는 일 자신만 `relay_ok=True` 로 지나고 300초 넘은 표식은 막지 않는다. 레지스트리를 못 읽으면 거절한다(fail-closed). 이슈 조정자는 모른다. 다른 PC 의 거울(이슈 #20676)이 있으면 산 목록에 그 PC 의 행이 서고, `elsewhere` 계열이 그 세션의 PC 를 말한다. 닿지 않는 PC 면 끄기·띄우기 앞에서 거절하고 닿으면 처리기가 거기에 시킨다. 새 세션이 뜰 PC 는 `launch_pc` 가 고른다. 거울이 없어도 세션 행에 다른 PC 가 적혀 있으면 다른 PC 가 있는 것으로 본다(`has_far`). 발사 문, `check_start`, 끄기 앞의 물음은 `_away` 하나로 판정한다. 그리기만 하는 자리는 `shown_rows` 다([`sessions.md`](sessions.md) 「다른 PC 의 세션」). | [`coordinator.md`](coordinator.md) |
| `subbrake.py` | **맥락 선 설정 내보내기**(이슈 #20341·#20692)다. 본 세션의 기본 상한(`launch.ctx_max` → `session_cut`, 토큰)과 설정 화면 「subagent 맥락」 다섯 칸(`subagent.*`)을 `<관제소 상태 뿌리>/subagent-brake.json` 으로 낸다(`export` — tmp + `os.replace`, 실패는 삼키고 False). 콘솔 기동과 설정 저장 뒤에 부른다. 읽는 쪽은 claude-home `hooks/context-budget-guard.py` 이고, 파일이 없거나 값이 틀리면 키마다 공장값으로 돈다. | [`sessions.md`](sessions.md) 「subagent 맥락 브레이크」 |
| `sessionchat.py` | **이슈 화면 세션 대화**(이슈 #769 → #807)의 보내기·조각 몸통이다. 화면은 이슈 대화 면(`talkview.py`, 이슈 #2245)이 그린다. 보내기(`send`)는 사람이 누른 글이면 「보내기 취소 시간」만큼 들고 있다가(`chathold`, 이슈 #20705) 넘긴다. 넘길 때 세션이 살아 있으면 세션 수신 소켓(`peersock`)으로, 멈췄으면 같은 본문을 `--resume` 프롬프트로 보낸다. 답 조각(`render_fragment`)은 세션 기록 파일(`transcript`)을 파일 순서로 읽고, stamp 가 같으면 304 를 낸다. 보낸 글의 정본은 `issue_session_chat` 표이고, 기록에서 찾는 열쇠는 본문 첫 줄의 표지 id(`c` + 8자)다. 우편함과 엔진은 쓰지 않는다. 화면 마킹의 「이 이슈 세션에 보내기」(`send_mark`, 이슈 #1181)도 여기 있다 — 브라우저가 오린 그림을 실어 오면 그 그림을, 안 오면 자리 하나일 때만 `capture shot` 으로 찍어 같은 `send` 로 보낸다(자리 둘 이상·그림 없음은 글만, 이슈 #20485 판 2). 도는 백그라운드 작업은 `bg_of` 가 `bgtasks` 에서 읽어 조각 뿌리의 신호(`sig_attrs`)에 싣는다(이슈 #20124). 이미지가 아닌 파일도 받고, 기술지원 이슈의 기록·첨부를 산 세션에 넘기는 `forward` 도 여기 있다(이슈 #2022). | `sessionchat.py` 절 |
| `sessionctl.py` | **세션 대화의 멈춤과 끄기 서버 몫**(이슈 #2112 판 2)이다. 멈춤 표식 `<session-ctl>/<sid>/stop`(「<요청 id> <턴 promptId 또는 -> <기록 offset>」, 원자 교체로 쓴다)과 SessionStart 훅이 쓰는 `cap`(문 판 번호)을 다루고, 요청 기록은 `session_ctl` 표에 둔다. `stop`·`cancel`·`release`(풀림 1 — 글을 넣기 전에 본 표식만, `seen`·`press`)·`kill`(`dispatch.stop_session` 하나, 성공하면 받아 둔 글을 거두고 표식을 지운다)·`wait_gone`·`sweep`(세션 정리 끝, 등록부와 `agents --all` 을 둘 다 읽었을 때만). 다른 구동기의 세션에는 문도 표식도 없고 `stop` 이 그 구동기의 `interrupt` 로 턴을 바로 끊는다(이슈 #20637). GET 이 부르는 `marker`·`has_gate`·`stoppable`·`stamp`·`killing` 은 읽기만 한다. 표식 뿌리는 `root()` 하나다(env `WATCHDOG_SESSION_CTL`). `marker`·`has_gate` 는 거울까지 읽고 `here=True` 면 이 PC 만 본다. 다른 PC 의 세션이면 표식을 그 PC 에 시켜 놓고 지우며, 닿지 않는 PC 면 409 다(이슈 #20676). 그 PC 가 마지막으로 답한 것은 `_HEARD` 가 들고 늦은 거울을 몇 초 이긴다. 못 놓았거나 못 풀었거나 모르면 `Stuck` 이고, 그 한 줄이 응답의 `stop_note` 나 이슈 기록에 선다. | [`sessions.md`](sessions.md) 「멈춤 표식과 cap 자리」 |
| `talkflow.py` | **이슈 대화 면의 데이터**(이슈 #2245)다. 세션 행마다 한 가닥(실)과 회차·이음매 종류(`threads`), 불러올 시각 창(`window`), 기록 읽기(`read_rows`, 128MB 바이트 예산 캐시), 같은 사실 합치기 표(`PAIRS`), 이력 사건·첨부·세션 줄을 시각 순으로 엮는 조립(`build`)을 둔다. 그리지 않고 아무것도 쓰지 않는다 — `commits.discover` 도 부르지 않고 페이지 GET 이 남긴 메모(`commits.remembered`)만 읽는다. | `talkflow.py`·`talkview.py` 절 |
| `talkview.py` | **이슈 대화 면 `/issues/<id>/talk` 의 그리기와 라우트 몸통**(이슈 #2245)이다. 흐름 줄(`render_items`)·바닥 조각(`render_dock_pieces`)·흐름 조각(`render_flow`, stamp 가 같으면 304)·페이지(`render_page`)·이슈 한 벌 도장(`flow_stamp`)·기본 받는 세션(`default_sid`)·정보 면 대화 탭 상태(`tab_state`)를 둔다. 도구 호출 하나의 결과 전문(`render_tool`)과 결과 안 그림 한 장(`img_for`)도 여기다(둘은 기록 찾는 경계 `_tool_record` 를 나눈다). 백그라운드 작업 하나의 상세(`render_task`, 이슈 #20124)도 같은 경계(`_tool_thread`)를 쓴다. 정보 면의 면 전환 뒤에는 산 세션이면 대화로 넘기는 스크립트(`INFO_GO_JS`)가 붙고, 정보를 고른 링크는 표지 `INFO_MARK`(`#info`)를 단다(이슈 #20090, [`console-screens.md`](console-screens.md) 「정보 면 넘김」). 대화 면은 밀기 엔진(`ui.SWIPE_JS`)을 싣고, 제목 덩이·＋ 서랍 「이슈 정보」·⋮ 「이슈 정보」에 `data-face-go` 를 달아 폰에서 면 넘김이 기록을 쌓지 않는다(이슈 #20111 판 4, 「두 면과 들어온 길」). 페이지 GET 만 커밋을 찾는다. 조각 GET 은 아무것도 쓰지 않는다. | `talkflow.py`·`talkview.py` 절 |
| `talkhl.py` | **이슈 대화 면의 칠하기**(이슈 #2245 판 2) — 렉서 고르기·줄 단위 칠하기·냄새 규칙·카드 칸·코드 울타리·내용 지문 메모(LRU 4096칸·32MB). `/code` 의 `code_lines` 와 따로 둔 까닭은 계획 갈림길 1. 아무것도 쓰지 않는다. | `talkflow.py`·`talkview.py` 절 |
| `talkmedia.py` | **이슈 대화 면의 미디어 순수 함수**(이슈 #2245 판 3, 설계 6.9) — 앞 64바이트로 오디오·비디오 형식 판별(`media_type`)과 첨부의 흐름 꼴(`file_kind`: image·video·audio·file), 글 속 절대 그림 경로 뽑기(`image_paths`, 최대 12), 경로 → 허용 자리 `/f/` 주소(`place_href`, `/code/…` 는 버린다), 기록 jsonl 의 도구 결과 그림 블록(`image_blocks`), 리포트 대표 그림(`report_shot`), 이슈 파일 자리 판정(`sent_fid`). `sessionchat` 을 맨 위에서 싣지 않는다(뒤에 `sessionchat` 이 이 모듈을 싣는다). 쓰는 것은 콘솔 메모리 메모 둘뿐이고 디스크·DB 는 읽기만 한다. | 「`talkmedia.py`」 절 |
| `talkacts.py` | **대화 ⋮ 메뉴의 서버 몸통**(이슈 #20061)이다. 라우트 `POST /issues/<id>/talk/<op>` 가 부르는 `act` 하나가 고정(`pin`)·다음 회차 모델(`model`)·되돌리기(`model-undo`)를 가르고 응답은 늘 `(코드, dict)` 다. 콘솔이 본문을 `keep_blank_values` 로 풀어 빈 값이 「지운다」는 뜻으로 온다(`'fm' in fields` 로 칸이 있는지 가른다). 고정 해제는 같은 사슬의 고정을 전부 풀고 지우는 `pin_rank` 를 응답에 실어 되돌리기가 되살린다. 다음 회차 모델은 이슈의 `launch_model`·`launch_effort` 두 칸만 쓰고 조정 이슈는 409 다. 지금 세션을 바꾼 뒤(`sessionacts`)에도 `write_now` 가 이슈 값과 `[모델] …` 기록 줄을 쓰고, 흐름 화면은 그 줄을 `flow_text` 로 읽는다. 되돌리기는 이슈 값을 전 값(빈 값 포함)으로 쓰고, 세션을 바꿨던 경우 저장 옵션도 되돌리되 산 세션의 옵션은 건드리지 않는다. 대화 ⋮ 에 「다시 띄우기」·「띄우기」가 서는 갈래는 `relaunch_kind` 한 곳이고 `/sessions/launch` 의 서버 게이트도 같은 판정을 쓴다. 화면 쪽은 `web/talkmenu.js`. | [`console-screens.md`](console-screens.md) 「폰 메신저 꼴」 |
| `talkmine.py` | **대화 면 「내 글 목록」의 서버 몸통**(이슈 #20071)이다. `GET /issues/<id>/talk/mine`(`render`)이 거둔 행(취소한 글)과 「이 글은 빼라」 글을 뺀 내 글 전부를 항목(`mid`·`n`·`sid8`·`created`·`text`·`files`·`who`·`key`·`gone`·`round_at`)과 판 표시(`version`)로 주고, 받은 `?v=` 가 같으면 304 다. 조각 뿌리의 `data-mine`(`count`)·`data-mine-v` 도 여기서 나온다. 아무것도 쓰지 않는다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `talkpair.py` | **내 글과 답 잇기**(이슈 #20883)다. 순수 함수 `link`(턴 → 내 글 묶음과 답·상태), 기록 읽기 `scan`(도구 결과 행은 풀지 않고, 결과를 기록 판마다 메모리에 둔다), 대화 한 벌 `Book`·마지막 글 `last`, 본 것 `mark_seen`(표 `pair_seen`, 팀 서버로 안 간다)을 둔다. 흐름·목록·알림이 모두 여기서 답을 읽으니 고르기를 다른 데서 다시 하지 않는다. | `console-screens.md` 「내 글과 답」 |
| `talkpair_view.py` | 내 글과 답의 그리기(이슈 #20883) — 흐름 끝 카드의 마크업과 상태 낱말 `WORDS`. 이미 본 것도 숨겨 그리고, 세울지는 화면이 정한다. 본 것은 그릇 속성이라 카드 지문을 바꾸지 않는다. | `console-screens.md` 「내 글과 답」 |
| `web/talkpair.js` | 흐름 끝 카드의 화면 몫(이슈 #20883) — 순수 판단 `window.WDTalkPair`(세우나·여나, 가는 자리, 지난 시간)과 펴기·걷기·본 것 보내기. 카드는 조각 뒤 형제 그릇에 살아 줄 맞추기가 모른다. 화면 쪽은 답 줄을 열쇠가 아니라 `data-ans` 로 찾는다(회차끼리 uuid 가 겹치면 열쇠에 `~2` 가 붙는다). | `console-screens.md` 「내 글과 답」 |
| `talkdraft.py` | **쓰던 글과 첨부의 서버 자리**(이슈 #20783)다. 대화 글 칸의 보내기 전 글과 첨부를 기기 사이에 잇는 상태, 판 번호 견주기, 첨부 받기와 꺼내기, 보내기의 열쇠(`sending`), 기한 지우기를 둔다. | 아래 「`talkdraft.py`」 절 |
| `talkfind.py` | **대화 면 「이 대화에서 찾기」의 서버 몸통**(이슈 #20301, 설계 `specs/2026-12-11-20253-pan3-relay-and-find.md` 4.1)이다. `GET /issues/<id>/talk/find?q=&scope=text|tool|all`(`render`)이 이 이슈의 모든 회차 전사·내 글·흐름의 이력 줄을 그 자리에서 훑어 흐름 `data-k` 와 같은 줄 열쇠(`k`)로 맞은 곳을 JSON 한 번에 준다 — 새 것부터 200곳, 5초 상한. 색인·캐시를 쓰지 않고 아무것도 쓰지 않는다. 노하우는 「`talkfind.py`」 절 |
| `web/talkfind.js` | 대화 면 「이 대화에서 찾기」(이슈 #20301) — 순수 판단 `window.WDTalkFind`(범위 칩 둘·누가·발췌·회차 묶음·노란 줄·판 꼴), 찾기 판(폰 셸 시트 92%·960px 이상 붙는 칸 480·뜬 판), 찾은 곳 오가기 줄 `.tk-fnav`(`WDTalkMine.seeker` 공유)·도구 칸 펴고 접기·CSS Highlight `tk-find`·Ctrl+F 알림. 서버는 `talkfind.py`. 시험 `tests/test_talkfind_js.py` |
| `talkdrawer.py` | **대화 면 ＋ 서랍 칸 차례**(이슈 #20071)다. 칸 열쇠 표 `TILES`(차례가 곧 기본 차례)와 붙박이 「순서 바꾸기」 `EDIT`, 저장값 읽기(`load`, 관대)·쓰기(`save`, 엄격)·그리기 차례(`order`)·서 있는 칸(`present`)을 둔다. 저장은 사람 설정 `talk.drawer`(`people.pref_get`·`pref_set`)다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `slashcmds.py` | **대화 입력칸 「/」 목록의 받는 세션 스킬·명령**(이슈 #20099)이다. `listing(cwd)` 가 사용자(`<cfg>/skills`·`commands`)·프로젝트(cwd 에서 홈 앞까지 각 층 `.claude/`)·켠 플러그인(`<플러그인>:<이름>`)을 `[{"cmd","desc","text","src","path"}]` 로 모으고(`src` 는 user·project·plugin, `path` 는 읽은 파일 — 규칙 화면용이라 `talkview.render_slash` 는 앞 셋만 낸다), 모델이 못 부르는 것(`disable-model-invocation`)·`user-invocable: false`·`skillOverrides` 끈 이름은 뺀다. 설정은 사용자 위에 프로젝트 층의 `settings.json`·`settings.local.json` 을 키마다 덮는다(합집합이 아니다). 30초(`RECHECK_S`) 안에는 디스크를 안 보고, 그 뒤엔 읽은 폴더·파일의 mtime 서명만 재서 바뀌었을 때만 다시 훑는다. `GET /issues/<id>/talk/slash?sid=`(`talkview.render_slash`)가 기술지원 빠른 명령 뒤에 잇는다. `plugin_roots(cwd)` 는 켠 플러그인의 `(이름, 설치 경로)` 를 낸다(이슈 #20293). 아무것도 쓰지 않는다 |
| `web/talkmine.js` | **대화 면 내 글 오가기·모아 보기**(이슈 #20071)다. 앞은 DOM 을 모르는 순수 판단(`window.WDTalkMine` — 걸음·위치·거르기·목록 꼴)이고 뒤가 오가기 줄·가리킴·앞 회차 받기·목록 시트/판을 붙인다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `web/talkdrawer.js` | **대화 면 ＋ 서랍 순서 바꾸기**(이슈 #20071)다. 앞은 순수 판단(`window.WDTalkDrawer` — 옮기기·차례 합치기)이고 뒤가 모드 들어가기(칸·500ms 길게 누르기)·끌기·고르기·‹ ›·글쇠·저장·기본 순서로/되돌리기를 붙인다. 노하우는 「`talkmine.py`·`talkdrawer.py`」 절 |
| `web/talkwake.js` | **대화 면을 보는 동안 폰 화면 켜 두기**(이슈 #20125)다. 화면 꺼짐 막기를 잡고 풀고, ＋ 서랍 「화면 켜 두기」 칸에 지금 잡혔는지를 적는다. 동작은 [`console-screens.md`](console-screens.md) 「화면 켜 두기」 |
| `web/talkrec.js` | **음성 메시지 녹음과 올리기**(이슈 #20347)다. 앞은 DOM 을 모르는 순수 판단(`window.WDTalkRec` — 시간 글, 소리 막대, 늦어짐, 오류 글, 상태 전이), 뒤가 녹음 줄, 폰 마이크를 누른 채 말하기, 기기 저장(IndexedDB `watchdog-voice`), 올리기와 다시 올리기, 말풍선 조작, 키를 붙인다. `chatstt.ready()` 가 참인 화면에만 실린다 | 「`chatstt_view.py`·`web/talkrec.js`」 절 |
| `web/talkvoice.js` | **음성 대화**(이슈 #20349)다. 앞은 DOM 을 모르는 순수 판단(`window.WDTalkVoice` — 들려줄 글 다듬기, 요점, 결정 문장, 말 끝 판정, 상태에서 글과 단추), 뒤가 고리, 들려주기, 모드 줄, 키를 붙인다. 녹음은 `web/talkrec.js` 의 `tkRec.open` 을 쓴다. `chatstt.ready()` 가 참인 화면에만 실린다 | [`console-screens.md`](console-screens.md) 「음성 대화」, 「`chatstt_view.py`·`web/talkrec.js`」 절 |
| `calldoor.py` | **통화 주소의 몸통**(이슈 #20871)이다. `/call/start`·`/call/up`·`/call/down`·`/call/act`·`/call/now`·`/call/words` 를 화면과 제공자 `call` 사이에서 잇는다. 제공자가 없으면 404, 모르는 통화는 410 이다. `{idea: true}` 면 이슈 없이 거는 아이디어 통화다(이슈 #20896). 소리와 오간 말은 로그에도 예외 글에도 싣지 않는다 | 「[통화](#통화)」 절 |
| `calllog.py` | **통화 기록**이다. 표 `issue_call`·`issue_call_line` 을 읽고 쓰는 곳은 여기 하나다. 표가 핵심(`tracker.SCHEMA`)에 있어 플러그인을 꺼도 지난 통화는 읽힌다. 글만 들고 팀 서버로 보내지 않는다 아이디어 통화가 이어 가는 것의 이름은 `issue_call.seed` 에 적고 나르기만 한다(이슈 #20896). | 「[통화](#통화)」 절 |
| `callhand.py` | **통화에서 맡긴 말을 세션에 넘기기**다. 화면의 보내기와 같은 `sessionchat.send` 를 써서 산 세션이면 끼워 넣고, 끝났으면 깨우고, 없으면 새 회차를 띄운다 | 「[통화](#통화)」 절 |
| `web/callwait.js` | **맡긴 일을 기다리는 동안의 낱말 표**(`window.WDCallWait`)다. 상태마다 표지, 첫 줄, 둘째 줄, 색을 들고 대기음을 낼 때인지(찾아보는 중 포함)도 여기서 정한다. 통화 줄과 통화 띠가 함께 읽고, 목소리의 글은 `plugins/call/call_wait.py` 가 쥔다. `call.js` 와 한 자산의 맨 앞이다 | 「[통화](#통화)」 절 |
| `web/call.js` | **통화를 쥐는 맨 위 문서**(`window.wdCall`, `WDCallTop()`)다. 폰은 화면을 옮기면 칸 문서가 갈려서 껍데기의 맨 위 문서가 쥔다 아이디어 통화의 찾은 것(`finds`)과 이어 가는 글(`from`, `seed`)도 여기가 쥐고, `WDCallIdea({from, line, kind})` 가 남긴 글로 거는 입구다. | 「[통화](#통화)」 절 |
| `web/callapp.js` | **관제소 앱과 말하는 다리**(`window.WDCallApp`, 이슈 #20871)다. 폰 앱이 통화를 쥐어 주면 화면을 꺼도 이어진다. `ask` 의 답을 30초까지 기다린다. `call.js` 와 한 자산이고 `callaudio.js` 앞에 붙는다 | 「[통화](#통화)」 절 |
| `web/callaudio.js` | **통화의 마이크와 소리**(`window.WDCallAudio`)다. 20ms 씩 받아 Opus 로 줄여 0.2초 조각으로 올리고, 문장마다 온 Ogg Opus 를 틈 없이 잇는다. 쪽이 하는 말도 같은 줄에 끼우고(`player.aside`), 대기음과 음소거의 소리를 되풀이한다. 어느 소리도 적어 두지 않는다 | 「[통화](#통화)」 절 |
| `web/talkcall.js` | **대화 면의 통화**다. 걸고 끝내는 단추, 폰의 통화 줄과 데스크톱의 상태 줄, 도는 말, 오류 줄, 처음 한 번 규칙, 지난 통화 펴기를 그린다. 앞의 `window.WDTalkCall` 은 DOM 없는 판단이다 | 「[통화](#통화)」 절 |
| `web/callbar.js` | **다른 화면의 통화 띠와 상태 표시줄 칸**이다. 통화를 쥔 문서의 상태만 읽는다. `call.js` 와 한 자산이다 | 「[통화](#통화)」 절 |
| `web/calldial.js` | **아이디어 통화를 거는 자리와, 통화가 끊길 때 묻는 작은 창**(이슈 #20896)이다. `[data-idea-call]` 누름과 Shift+C 를 받는다. `call.js` 와 한 자산이다. 고치면 `tests/live/ideacall.mjs --only entry,busy,swap` 남긴 글로 거는 것(`from`)은 아이디어 통화 중이어도 작은 창을 세운다. | [`console-screens.md`](console-screens.md) 「아이디어 통화」 |
| `web/talkfocus.js` | **대화 집중 보기**(이슈 #20741)다. 앞은 DOM 을 모르는 순수 판단(`window.WDTalkFocus.say` — 아래 줄의 글과 누를 일), 뒤는 들고 나기, 읽던 자리 지키기, 아래 줄, 뒤로와 Esc 다. 고리는 `web/sessionchat.js`(`root.scApi`), `web/deccard.js`(`root.dcApi`), `web/stage.js`, `web/swipe.js`, `web/keys.js`, `web/plainrow.js` 에 있다. 조수 창에는 싣지 않는다. 노하우는 [`console-screens.md`](console-screens.md) 「집중 보기」 |
| `web/busy.js` | **대화 화면의 「작업 중」 판정**(이슈 #20026)이다. 서버 신호와 화면이 아는 것(마지막 응답, 탭에 돌아온 때)을 받아 작업 중·조용함·상태 모름과 점 모양을 내는 순수 함수만 둔다. 그리기와 움직임은 `web/sessionchat.js` 가 한다. 노하우는 「`sessionchat.py`」 절 「작업 중 판정」 |
| `bgtasks.py` | **세션이 띄워 지금 도는 백그라운드 작업**(이슈 #20124)을 세션 기록에서 읽는다. 명령, 지켜보기, 하위 에이전트의 시작과 끝을 짝지어 도는 목록과 최근 끝을 내고(`running`), 작업 하나의 명령과 출력 끝부분이나 하위 에이전트가 하는 일을 낸다(`find`, `detail`). 기록과 출력 파일은 읽기만 하고 화면 글은 짓지 않는다. 출력 파일이 이 PC 에 없으면 다른 PC 의 거울에서 찾는다(이슈 #20676). | 「`bgtasks.py`·`web/talkbg.js`」 절 |
| `web/talkbg.js` | **대화 면의 백그라운드 작업 줄과 판**(이슈 #20124)이다. 앞은 목록의 차례, 세기, 글을 짓는 순수 함수(`window.WDTalkBg`)이고 뒤는 줄을 누르면 열리는 목록과 상세다. | 「`bgtasks.py`·`web/talkbg.js`」 절 |
| `web/draftsync.js` | **쓰던 글 맞추기의 화면 손**(이슈 #20783)이다. 앞은 DOM 을 모르는 순수 규칙(`window.WDDraft.pure`), 뒤는 대화 면 하나를 `talkdraft.py` 와 맞추는 올리기와 받기다. | 아래 「`web/draftsync.js`」 절 |
| `web/talkrelay.js` | **새 세션으로 넘어가기 화면 동작**(이슈 #20300) — 대화 면의 확인 칸(`confirmHtml`, 첫 초점 [취소])·여는 길(⋮ 줄, 보내는 때 메뉴 맨 위 줄)·연 동안 상태가 갈리면 다시 그리기(판단 35)·끄기 실패 때 쓴 글을 글 칸에 돌려놓기·강제 이음매 인계문 펼치기. 앞부분은 순수 판단이고 `window.WDTalkRelay` 로 내놓는다(시험 `tests/test_talkrelay_js.py`). `talkview` 가 `TALKMENU_JS` 뒤·`TALKSCHED_JS` 앞에 인라인으로 싣는다. | 「`forcerelay.py`」 절 |
| `sessionwake.py` | **세션 대화의 깨우기 일**(이슈 #2112 판 2)이다. 멈춘 세션에 보낸 글은 `sessionchat.send` 가 행을 `waking` 으로 쓰고 곧바로 답하고, 이 모듈의 일(세션마다 하나, 콘솔 메모리 `_jobs`)이 스레드에서 `dispatch.resume_claude` 를 부른다. 레지스트리에 그 sid 가 서거나 기록이 자라면 행 `sent`, 이어 띄우기 실패나 잡 `state.json` 이 깨우기 뒤 끝난 꼴(`ended_since`, 레지스트리에 없을 때)이면 `failed` + 까닭이다. 깨운 뒤 첫 글이 읽힐 때까지 온 글은 `held` 로 받아 두었다가(`hold`) 차례로 소켓에 넘긴다. 이어 띄웠는지 모르면 성공한 때처럼 등록을 기다리고, 이미 돌고 있어 안 띄웠으면 등록부에 보인 뒤 그 소켓에 넣는다(이슈 #20676). 30분 상한은 스레드 누수 막이이고, 떴는지 모르던 것만 그때 「들어갔는지 모른다」로 적는다. 조각 GET 은 `running`·`version` 만 읽는다. 첫 읽음은 기록 행으로만 본다(시간으로 가르지 않는다) — 대화 면의 인계 중 판정(`talkview.relay_of`, 새 세대 기록에 첫 턴을 연 user 행이 있나)이 같은 꼴이다(이슈 #2245). | 「`sessionchat.py`」 절 「보내기 순서」 |
| `sessionacts.py` | **세션 대화 패널의 조작 몸통**(이슈 #2112 판 2)이다. 라우트가 부르는 `act` 하나가 멈춤·멈춤 취소·끄기(`sessionctl`), 카드 답, 끄고 답 보내기, 다시 보내기, 취소(`withdraw`)를 가른다. 말풍선의 `mine/*` 셋은 `sentact.act` 로 넘긴다. 카드 답 꼴은 서버가 짓는다(`card_answers` — 하나 고름은 원래 라벨, 여러 개 고름은 고른 차례로 「, 」, 「다른 답」은 끝에, 「하나도 안 고름」은 빈 글, 늘 dict). 카드 행은 `permask.card_of` 로 찾고 `answer_card` 한 문장으로 답하며, 마감이 지났으면 답을 새 글(`card_text`)로 `sessionchat.send` 에 보낸다(응답 `as: "message"`, 두 번 누름은 `permask.claim_late` 가 하나만 보낸다). 훅 행이 있는 카드의 끄고 답 보내기는 끄지 않고 카드 답으로 간다. 끄고 답 보내기는 끄기 전에 이어 띄우기 가드(`resume=True`)를 물어 막힐 길이면 끄지 않고 409 다(끄기는 되돌릴 수 없다). 끈 뒤 등록부에서 사라짐을 10초까지 보고, 안 사라지면 409 와 답 글(`keep`)을 돌려준다. 끈 뒤 보내기가 `mid` 없이 거절돼도(가드·깨우기 자리·`agents --all` 조회 실패·작업 폴더 없음) 같은 `keep` 을 싣는다 — 카드는 이미 내려갔다. 끄기가 성공하면 깨우기 성공 뒤 유예(`sessionchat.end_grace`)를 거둬 다음 글이 곧바로 깨운다(도는 깨우기 자리는 그대로). 다시 보내기는 사다리가 「전달 안 됨」인 글만 한 번, 취소는 들고 있는 상태(`sessionctl.HELD_STATES`) 조건 한 문장이라 이미 넘어간 글은 `late delivered` 다. 끄기와 다시 보내기는 `chathold.lock` 을 쥔다. 끄기의 안 읽은 글은 꼬리가 아니라 기록 전체의 큐 행과 프로세스 끝 행(`cost-state`)으로 센다 — 꼬리의 같은 행은 다시 붙이지 않는다. 글을 넣는 갈래는 모두 `send` 를 지나 산 세션 하나 가드를 받는다. 오류 꼴은 `(코드, {"error": 글})`. GET 에서 부르지 않는다. 모델 바꾸기(`model`, 이슈 #20061)는 누른 때의 등록부 상태로 다시 갈라 작업 중이면 끄고 저장 옵션을 고친 뒤 「이어서 한다」 글을 보내고, 쉬는 중·꺼진 세션은 옵션만 고쳐 꺼 둔다. 터미널에서 연 세션(저장 옵션 없음)과 나를 기다리는 세션은 아무것도 안 바꾸고 거절한다. | 「`sessionchat.py`」 절 |
| `chatsched.py` | **보내기 전 글**(이슈 #20289) — 세션에 보낼 글의 임시저장(`kept`)·예약 발송(`sched`) 서버 몫. 행은 `issue_session_chat` 에 얹고 이슈에 묶인다(`sid` 는 바람). 만들기는 보내기 라우트의 `when=kept|sched`(`keep`, 5분~7일, 이슈당 50개), 조작은 패널 조작 라우트 `keep/when`·`keep/send`·`keep/delete`·`keep/take`(`act`). 예약은 대기 일 `chat_sched`(`run_sched`)가 받는 세션을 그때 고르고(`pick_sid`, 작성 줄 기본 규칙) 행을 그 자리에서 `sched → sent|waking` 으로 바꾼다(`tracker.claim_session_chat` 한 문장). 계정 한도로 선 세션이고 여유가 없으면 `sched`/`limit` 로 10분마다(`limit_held`), 첫 실패는 1분 뒤 한 번 더, 닫힌·보관 이슈와 6시간 넘긴 예약은 실패 + 알림 `sched_fail`. 「보낸 글」로 읽는 곳은 `tracker.CHAT_NOT_PRE` 로 이 행들과 들고 있는 글(`hold`)·받아쓰는 글(`stt`)을 빼고, 「내 글」로 읽는 곳은 빼라는 글까지 뺀 `tracker.CHAT_MINE` 이다. | 「`sessionchat.py`」 절 |
| `chatstt.py` | **음성 메시지 받아쓰기**(이슈 #20346) — 녹음 하나를 받아써 세션에 보내거나 임시저장으로 두는 서버 몫. 올리기(`upload`)가 `issue_session_chat` 에 `stt` 행을 세우고 소리를 쓰고 대기 일 `chat_stt` 를 넣는다. 일(`run`)은 받아쓰기 스레드를 하나만 띄우고, 글이 서면 `finish` 가 받는 세션을 그때 골라 `chatsched.deliver` 로 보낸다. 받아쓴 글은 `chathold` 의 5초 없이 가되 같은 이슈의 들고 있는 글을 먼저 넘긴다. 조작 넷 `voice/again`·`drop`·`undo`·`delete`(`act`), 콘솔이 뜰 때 다시 넣기(`recover`), 소리 자리 찾기(`sound`), 화면이 물을 `ready`. 받아쓰기 엔진은 제공자 자리 `stt` 로만 닿는다. | [`console-screens.md`](console-screens.md) 「음성 메시지 — 받아쓰기 길」 |
| `voicefile.py` | **음성 메시지 소리 자리와 보존**(이슈 #20346) — `<상태 뿌리>/voice/<이슈>/<행 id>.webm`. 첨부가 아니라 따로 둔다(팀 서버로 안 가고 백업에 안 담긴다). 설정 `talk.voice_keep` 뒤 5분 tick 이 하루 한 번 지우고(`prune`), 어떤 소리도 7일을 안 넘긴다. | [`console-screens.md`](console-screens.md) 「음성 메시지 — 받아쓰기 길」 |
| `chathold.py` | **보낸 글 들고 있기**(이슈 #20705) — 보낸 글을 「보내기 취소 시간」(`talk.hold_s`)만큼 행 `hold` 로 들고 있다가 넘긴다. 콘솔 타이머와 대기 일 `chat_hold`, 이슈마다의 잠금. | 「`chathold.py`·`sentact.py`」 절 |
| `sentact.py`·`web/sentact.js` | **내 말풍선의 취소·멈춤·다시 쓰기·다른 대화로**(이슈 #20705) — 상태 한 줄과 그림 하나와 점 셋을 가르는 순수 판정(`look`), 조작 `mine/undo`·`take`·`move`, 옮길 곳 `GET /talk/dests`. 화면 쪽은 누름·글쇠·남은 초·고르는 창이다. | 「`chathold.py`·`sentact.py`」 절 |
| `chatsched_view.py` | **보내기 전 글 화면 조각**(이슈 #20289 판 2) — 「보내는 때」 메뉴(`menu_html` — 작성 줄은 쉬는 세션·일하는 중 줄을 함께 그리고 `data-in` 으로 JS 가 가른다, 말풍선·이슈 목록 묶음 메뉴는 끝에 지우기), 예약 프리셋 시각(`presets`, `web/talksched.js` 와 같은 셈), 흐름 끝 보내기 전 말풍선(`pre_lines`, 셋부터 접힘, `id="m-<mid>"`), 보낸 뒤 「09:00 예약 발송」 표지(`via_html`), 「내 요청」 맨 위 「보내기 전」 묶음(`unsent_html`). 아무것도 쓰지 않는다. 화면 동작은 `web/sessionchat.js`·`web/talksched.js`, 줄 꼴은 `web/talksched.css`. | `docs/console-screens.md` 「보내는 때 — 예약 발송·임시저장」 |
| `chatstt_view.py` | **음성 메시지 화면 조각**(이슈 #20347) — 재생 줄(`play_html`), 간 뒤의 꼬리(`tail_html`), 받아쓰는 말풍선과 못 받아쓴 말풍선(`lines`), 예상 시간 글(`eta_text`). 아무것도 쓰지 않는다. 화면 동작은 `web/talkrec.js`, 서버 조작은 `chatstt.py` | 「`chatstt_view.py`·`web/talkrec.js`」 절 |
| `forcerelay.py` | **새 세션으로 넘어가기**(이슈 #20300, 기록 이름 「강제 이어달리기」) 서버 몫. 사람이 대화 면에서 이슈의 산 세션을 끄고 같은 이슈에 새 회차를 띄운다 — 옛 세션에게 묻지 않고 인계문을 기록으로 짓는다(`gather`·`build_brief`). 라우트 셋 `POST /issues/<id>/relay-now`(`handle_post` — 가드·표식·첫 글 받아 두기 뒤 202, 일은 스레드), `GET …/relay-now/preview`(확인 칸 재료), `GET …/relay-now/brief?sid8=`(이음매 인계문 전문). 받아 둔 글을 넘기는 길(`deliver`·`adopt`·`deliver_orphans`·`recover`, 들고 있는 글도 `park_row` 로 받아 둔다), 대화 면이 읽는 `stage_of`·`stamp`, `bin/session-tail` 의 `tail_main` 도 여기다. | 「`forcerelay.py`」 절 |
| `newround.py` | **이어 띄울 수 없는 대화에서 보낸 글이 새 회차를 띄운다**(이슈 #20808) — 판정 `need`(화면과 보내기가 같이 쓴다), 받아 두고 띄우기 `send`, 다시 띄우기 `retry`. 단계 행·받아 둔 글·실패 줄은 `forcerelay` 의 것이다(행 detail `round`) |
| `bin/session-tail` | 옛 세션 주 전사의 마지막 사람·세션 글을 「[역할 HH:MM] 글」 꼴로 찍는다(`<sid> [--n 40] [--before K]`) — 강제 이어달리기 인계문 「더 읽기」의 명령이다. 몸통은 `forcerelay.tail_main`. | 「`forcerelay.py`」 절 |
| `fieldstart.py` | **기술지원 시작**(이슈 #2022)이다. `start` 가 `[기술지원] <날짜> <사이트>` 이슈를 만들고(같은 제목의 열린 기술지원 이슈가 있으면 그 이슈, 산 세션까지 있으면 띄우지 않는다) `prompts/field-support.md` 지침을 본문에 채운 뒤 사람 발사 알맹이 `issues._launch_core` 로 조사만·opus·high·상한 90 세션을 띄우고 살려 둠을 켠다(`issues._keep_session`). 사람이 고른 저장소가 이기고(`repos.pick`), 값이 다를 때 누르기 전 안내 글은 `notice` 가 짓는다(이슈 #20028). 태그는 `기술지원`(`FIELD_TAG` — `sessionchat.forward` 가 이 태그를 본다)과 사이트 설정 `[field] tags`. 화면 `GET /field`·`POST /field/start`, API `POST /api/field/start`(`handle_api`), CLI `bin/field-start` 가 같은 `start` 를 지난다. `/issues` 두 보기 머리의 단추는 `head_link`. | [`console-screens.md`](console-screens.md) 「`/field` 기술지원」 |
| `web/field.js` | `/field` 스크립트 둘이다. 앞은 기술지원 시작 폼(이슈 #20028) — 쪽에 실린 열린 기술지원 이슈 가운데 사이트와 날짜가 맞는 것을 찾아 고른 저장소의 안내 칸과 단추 글을 세운다(글은 `fieldstart.notice` 가 지은 것을 고른다). 뒤는 기술지원 창 목록(이슈 #20243 판 3) — 폰 폼 펴기, 동작 판, 골라 닫기의 10초 유예·되돌리기·다시 열기. 스타일은 `web/field.css`. | 「기술지원 창 (`fieldwin.py`·`web/field.js`)」 절 |
| `fieldwin.py` | **기술지원 창**(이슈 #20243 판 3)이다. 태그 「기술지원」 이슈를 「날짜 × 사이트」 창 하나로 묶고(이어받은 세대는 n세대), 상태 낱말·날짜가 지난 열린 창·미리 고르기·목록 차례를 정하고(순수 함수), `/field` 의 정리 띠·확인 줄·창 표를 그린다(`render`). 트래커는 `collect`(목록)와 `read_windows`(메뉴 수) 둘만 읽는다(읽기 전용). | 「기술지원 창 (`fieldwin.py`·`web/field.js`)」 절 |
| `secretary.py` | **조수**(이슈 #20111)의 발사문, 시작, 교체 판정이다. 조수는 저장소마다 하나다(#20243) — 열쇠는 태그 `조수` + `repo:<키>`(`key_of`)이고 제목 `[조수] <저장소 이름>`(`title_for`)은 찾기에 쓰지 않는다. `start(repo=)` 는 그 열쇠의 열린 이슈를 찾고(`find_open`, 없으면 만든다) 산 세션이 없을 때만 `issues._launch_core` 로 띄운다. 저장소를 밝히지 않으면 `default_key`(`watchdog`, 못 띄우면 「저장소 없음」)이고, 밝힌 저장소를 못 고르면 대체하지 않고 거절한다. 시작 잠금 파일과 눈 밖 산 조수 가드(`_hidden`)도 열쇠마다다. `open_all` 은 열쇠마다 열린 조수 하나씩이다. 화면 `/secretary/start`(`?repo=`), API `POST /api/secretary/start`(`repo`), CLI `bin/secretary-start --repo` 가 모두 지난다. `build_prompt` 는 `prompts/secretary.md`, 원장, 최근 기록을 잇고 `issues.session_prompt` 가 어느 발사 길에서든 부른다. `ledger_stale` 은 원장이 넘길 만큼 최신인지 재고 `handover_prompt` 는 handoff-relay 에 줄 발사문을 짓는다. `renew` 는 새벽 교체다 — 배치 잡 `secretary-renew`(`run_batch`)가 산 조수에게 교체를 시키고, 일하는 중이면 대기 일 `secretary_renew`(`run_renew`)로 미루고, 꺼져 있으면 원장을 접어 새 세대를 띄운다. `swap_pass` 는 낮 교체다(#20568) — 맥락이 `secretary.swap_at` 을 넘고 `secretary.swap_idle` 분 조용한 산 조수에게만 시키고, 배치 tick(`batch.secretary_swap_tick`)과 잡 `secretary-swap`(`run_swap`)이 함께 부른다. | [`console-screens.md`](console-screens.md) 「`/secretary/start` 조수」 |
| `secretary_ledger.py` | **조수 원장**(이슈 #20111)이다. 조수 이슈(태그 `조수`) 본문의 마커 구획(`<!-- 조수원장:시작 -->`)을 읽고 형식을 검사한다(순수 함수, 표준 라이브러리만). 한 행이 맡은 일 하나이고 칸은 받은 때, 요청, 상태, 걸린 것, 다음이다. 행 없는 표는 맡은 일 0개로 맞는 표다. 표 밖 줄과 `<!--` 가 든 줄은 거절하고 40행, 6,000자까지 받는다. 마커는 줄 머리에 홀로 선 것만 센다(`issues._apply_marked` 와 같은 잣대). 쓰는 쪽은 조수 하나(`bin/secretary-ledger`)다. `without_done`·`day_line` 은 하루를 접을 때 「끝」 행을 빼고 `[조수 하루]` 줄을 짓는다. | 없음 |
| `tempsec.py` | **임시 조수**(이슈 #20111 판 3)의 서버 몫이다. 조수가 일하는 중에 부탁 하나를 맡는 자식 이슈(제목 `[임시 조수] <요지>`, 태그 `임시조수`, 부모는 조수 이슈)를 만들고(`create`) 띄운다(`launch`, 조수와 같은 발사 값에 꼬리 갈래 `secretary-temp`, 살려 둠 없음). 동시에 셋까지(`CAP`)이고 띄우기 직전에 잠금(`lock`) 안에서 다시 잰다. 「보내기 취소 시간」이 켜져 있으면 행에 `due` 를 적어 띄우기를 그만큼 늦추고(`waiting` 인 동안만 취소 `cancel`, 자리도 잡는다 `full`), `recover` 는 때가 안 된 행을 남겨 마저 띄운다(이슈 #20705). 조수 대화의 `when=temp` 행을 대기 일 `temp_give`(`give`)가 받아 자식을 만들고 첨부를 옮긴다 — 못 띄우면 자식을 닫고 글을 조수 차례로(`after/temp_fail`), 셋이 찼으면 `after/temp_full`, 떴는지 모르면 `unsure`. `fold`(사람이 접기)·`pass_back`(떴는지 모르는 것을 조수에게 넘기기)·`sweep`(콘솔 30초 고리 — 결과 없이 끝난 줄, 닫힌 뒤 산 세션 끄기)·`recover`(콘솔이 뜰 때 `temp` 로 남은 행 정리)가 있다. 결과 줄 `[임시 조수 결과]` 는 닫기(`issues.handle_close_api`)가 쓴다. 이름은 `NAME`(= `"임시 " + secretary.NAME`). | [`console-screens.md`](console-screens.md) 「`/secretary/start` 조수」 |
| `termend.py` | **터미널에서 연 세션을 사람이 화면에서 끄는 길**(이슈 #20729)이다. 목록 글과 확인 글의 재료(`facts`·`rest_text`·`ask`), 끄는 몸통(`end`)이 있다. `end` 는 pidfd 를 잡고 등록부의 세션 번호와 시작 시각을 다시 읽은 뒤 SIGTERM 을 보낸다. Ctrl+Z 로 멈춰 둔 것만 SIGKILL 이다. **부르는 자리는 `console._stop_terminal` 하나다** — 배치·정리·인계가 부르면 #20544 의 막이가 풀린다(그물 `tests/test_termend.py`). | [`console-screens.md`](console-screens.md) 「터미널에서 연 세션」 · [`sessions.md`](sessions.md) 「터미널에서 연 세션은 SIGTERM 으로 끝난다」 |
| `secretary_board.py` | **조수 판**(이슈 #20111 판 3)이다. 조수와 임시 조수의 상태 낱말(`word` — 작업 중·답 기다림·쉬는 중·종료됨·상태 모름·띄우는 중), 한 번에 짓는 목록과 사람마다의 「볼 것」 수(`board`), `/secretary` 가 갈 곳(`dest`)을 한 자리에서 짓는다. 조수는 저장소마다 하나라(#20243) 판은 열린 조수마다 한 줄(`secs`)을 싣고 여는 하나는 `choose` 가 고른다 — 「전체」면 관제소 조수, `/secretary?repo=<키>` 는 그 저장소 조수다. 화면 보내기는 볼 것을 안 세는 `home_row` 를 쓴다. `/secretary/state`, 상태 표시줄 `sec` 칸, 스크립트 없는 고르기 화면(`render_pick`)이 같은 값을 쓴다. 읽기만 하고, 등록부는 부르는 쪽이 읽어 넘긴다(못 읽었으면 None → 모두 「상태 모름」). | [`console-screens.md`](console-screens.md) 「`/secretary/start` 조수」 |
| `peersock.py` | **세션 수신 소켓 전송**(이슈 #807)이다. `~/.claude/sessions/<pid>.json` 레지스트리에서 sid 로 소켓 경로, status, cwd 를 찾고(`lookup`) JSON 한 줄을 쓴다(`post`). 승인 창에 붙들리지 않고 받으려면 세션이 `crossSessionInbound: accept` 로 떠야 한다. wrapper 의 bg 갈래가 그 설정을 붙이고, 그 밖의 세션은 전역 설정(`~/.claude/settings.json`, 2026-11-27)이 덮는다. 쓰기 성공은 받았다는 뜻이 아니다 — 받았는지는 `transcript.watch_delivery` 가 받는 세션 기록에서 본다(이슈 #2132). 다른 PC 의 소켓은 `<PC>!<자리>` 글 하나로 나르고(`far`·`split`) 있나는 `there` 로 본다. 닿지 않는 PC 의 세션이면 `lookup` 과 `there` 가 `peersock.Elsewhere` 를 던진다(이슈 #20676). | 없음 |
| `transcript.py` | **세션 기록 파일 직접 읽기**(이슈 #807)다. `~/.claude/projects/*/<sid>.jsonl` 의 꼬리 512KB 를 항목과 막힘 종류로 판정한다. 항목은 내 글, 답, 도구, 사람 글이고, 사람 글은 발사 프롬프트와 그 뒤 터미널에서 친 글이다. 막힘 종류는 `gone`, `held`, `card`, `perm`, `busy`, `ask`, `idle` 이다. 파일이 바뀌었는지는 `stamp`(`mtime_ns:size:status`)로 본다. 엔진(mangru)을 거치지 않는다. 이슈 #2112 가 더한 함수는 `queue_ops`(큐 행), `open_tool_at`·`tool_gist`(도는 도구와 명령 요지), `turns`(턴 묶음), `strip_peer`(다른 세션 글의 머리·꼬리 떼기), `ladders`(보낸 글마다 보냄→받음→읽음→답 사다리와 「전달 안 됨」, 저장 없이 그릴 때 계산. 받은 뒤 프로세스 끝 행이 온 안 읽은 글은 세션을 깨워 다시 살아도 「전달 안 됨」이다 — 되돌리면 다시 보낸 옛 글이 제 사본 앞으로 못 옮겨 갔다, #2112 판 2 독립 확인 전 실측), `now_line`(세션이 지금 하는 일 한 줄의 판정), `hook_stops`(훅이 세운 턴의 표 — 관제소 멈춤 문의 `stopReason` 머리로 「턴 멈춤」을 가른다), `unread_queue`(큐 행을 FIFO 로 접은 아직 안 읽은 글 `{mid, who, text, ts}` — 끄기 확인 칸의 재료. 프로세스 끝 행(`PROCESS_END` = `cost-state`, 실측)에서 큐를 비운다 — 끈 세션의 못 읽은 글이 남으면 이어 띄운 세션의 dequeue 가 그 글을 빼 읽은 글이 안 읽은 글로 남았다, #2112 합격 측정 D4), `read_mids`(세션이 읽은 내 글의 표지 — 깨우기 일이 첫 글이 읽혔나 보는 자리), `subagents`·`subagent_stamp`(안 끝난 배경 서브에이전트와 그 변경 표지)이고, `_wanted`·`items`·`block` 은 그대로다. `path_for` 는 거울까지, `path_sure` 는 자기 loopback 거울만 빼고(읽은 것으로 무엇을 정하는 자리), `path_here` 는 이 PC 만 찾고, 폴더 전체를 훑는 자리는 `one_copy` 로 같은 세션을 한 번만 센다(이슈 #20676). 사는 데가 아닌 PC 가 같은 번호로 올린 기록은 커도 이 PC 의 원본을 못 이긴다(`homes`). | 없음 |
| `workledger.py` | **원장 읽기**(이슈 #1024)다. 세션 목록이 한 회차의 태스크를 읽는 원장은 셋이다. SDD 진척 파일(`parse_sdd`, 첫 줄의 plan 에서 태스크 이름), 인계 문서 태스크 표(`parse_handoff`, 칸 가르기는 `mdrender` 공개 함수), 조정 이슈 본문 원장(`coord_tasks`)이다. 끝난 회차는 머지 직전 사본 `ledger_copy`(`sdd_copies`)를 먼저 읽고, 없으면 git 인계 기록(`handoff_versions`)을 읽는다. 인계 기록은 인계 스냅숏 ref `refs/handoff/<브랜치>` 사슬이 먼저고(이슈 #1136, 부모 1 을 따라가다 부모가 하나인 첫 판에서 멈춘다), 인계문을 브랜치에 커밋하던 옛 판(`git log --full-history <base> -- HANDOFF.md`)도 함께 읽어 SHA 로 겹침을 지우고 시각 순으로 합친다. 원장은 짐작으로 채우지 않는다. 못 읽은 줄은 `bad` 로 남는다. 세션 목록이 한 번 짓는 동안은 `shared_heads` 가 저장소의 지금 커밋과 인계 ref 표를 저장소마다 한 번만 묻게 한다(이슈 #20668). 시간으로 묶지 않는 까닭은 방금 저장한 인계문이 다음 목록에 바로 서야 해서다.<br>다른 PC 에서 도는 회차의 원장은 그 PC 에서 읽는다(`far_ledger`, 이슈 #20676). 화면은 기다리지 않고 마지막으로 읽은 것을 먼저 쓰고, 창구에는 PC 마다 한 번 묻는다. 못 읽은 것은 「원장 없음」이 아니라 까닭으로 선다. 닿았는데 워크트리가 없으면 앞서 읽은 것도 버린다. | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |
| `tailfacts.py` | **대화 기록 꼬리에서 뽑은 답의 기억**(이슈 #20664)이다. 세션 목록은 조립할 때마다 14일 회차 1,400여 개의 마지막 줄 시각과 한도 끝남을 묻는데, 파일의 (수정 시각, 크기)가 같으면 앞서 뽑은 답을 쓴다(`last_at`·`limit_case`). 산 세션의 막힌 까닭(`block`)은 `sessfacts.get` 에 묻는다. 줄은 쥐지 않는다. 답은 캐시 폴더 `tail-facts.json` 에도 남아(`save`, `sessionlist._list_fetch` 만 부른다) 다시 뜬 콘솔의 첫 조립도 안 바뀐 기록을 열지 않고, `transcript.py` 가 바뀌면 버린다. 지금 시각이나 다른 파일을 보는 판정은 넣지 않는다. 못 읽은 결과(빈 줄 목록)는 기억하지 않는다. | — |
| `sessfacts.py` | **대화 기록 하나에서 나오는 사실**(이슈 #20676)이다. 지금 줄과 막힌 까닭의 재료(`transcript.TailState`), 막혀 쉬는 까닭(`stuck.read`), 대화 줄 수, 지난 카드와 호출(`transcript.scan`)을 `compute` 하나로 뽑는다. 답은 순수한 JSON 이라 PC 사이를 그대로 오가고, `transcript.py`·`stuck.py`·`asktext.py`·`sessfacts.py` 가운데 하나라도 다르면(`VERSION`) 쓰지 않는다. 늘어난 몫만 읽는다. 도는 턴에 붙은 흔한 줄이면 꼬리의 답도 그 줄만으로 잇고(`transcript.tail_next`, 답이 기대는 줄이 읽는 창을 나가면 다시 읽는다), 기록이 줄거나 다시 쓰였으면 처음부터 읽는다. 콘솔은 `get` 으로 묻는다: 산 세션의 답을 기록 자리마다 기억해 안 바뀐 기록을 열지 않고, 10분 안 물은 것은 잊는다. 상태 표시줄(`sessionchat.head_kind`), 세션 목록, 단계 조립이 이것을 함께 쓴다. 처음 물으면 통째로 읽으므로 끝난 회차에는 쓰지 않는다. `turns`·`_held`·`late_card` 처럼 꼬리를 읽는 규칙을 고치면 `tail_marks`·`tail_next` 를 함께 고친다. 등록부, 트래커, 지금 시각을 보는 판정은 넣지 않으며 트래커를 싣지 않는다. | 「거울」 절 |
| `sessionlist.py` | **회차와 묶음 판정, 목록 행**(이슈 #1024)이다. `rounds_of` 는 이슈를 주 이슈로 둔 세션을 회차로, 이어달리기 사슬을 세대로 묶는다. `verdict` 는 나를 기다림, 일하는 중, 상태 모름, 끝남을 가르고 agents `state` 는 쓰지 않는다. `list_rows`, `render_list` 가 `/sessions` 와 `/sessions/list` 를 그리고, 띄우기 POST `/sessions/launch` 도 여기 있다. `POST /sessions/launch` 는 `back=talk` 면 대화로 돌아오고, 회차가 한 번도 없는 이슈도 이 길로 띄운다(이슈 #20061, 갈래 판정은 `talkacts.relaunch_kind`). | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |
| `talklist.py` | **대화 목록의 행 짓기**(이슈 #2348 판 1)다. 이슈 하나가 한 행이다 — `rows` 가 판정(`sessionlist` 행을 `verdicts_of` 로 이슈로 접은 것)과 대화 기록이 남은 sid 집합(`transcript.sid_names`)으로 모집단을 정하고(판정 창 안 ∪ 기록이 남은 이슈, 날짜 칼 없음), 이슈별 세션 수·마지막 움직임·관제소에서 보낸 마지막 글을 모아 나를 기다림, 일하는 중, 상태 모름, 끝남 순으로 줄 세운다. 앞쪽은 자료 층, 뒤쪽(「그리기」)이 조각 `/sessions/talk`(`render_list`)와 대화 면 펼침 판 부품(`panel`)을 그린다. `/sessions` 의 대화 보기는 #2417 이 걷었고 옛 대화 주소는 `legacy_redirect` 가 `/issues` 로 302 한다 — 화면 노하우는 `docs/console-screens.md` 「보기는 세션별 하나」. 펼침 판 꼴 첫 쪽 맨 위 「고정」 절(`_pins` — `flow_view.pin_rows` 를 고정이 있을 때만 모아 10초 기억하고(`_pin_material`, 열쇠는 고정 상태 서명), 거르기로 거르고(`_pin_match`, 구성원 번호까지) 고정 줄의 이슈를 다른 묶음·쪽 셈에서 뺀다)은 이슈 #20011 판 2 다. | 아래 「`talklist.py`」 절 |
| `sessionsteps.py` | **단계 조립과 펼친 조각**(이슈 #1024)이다. `load_inputs`(tracker, 대화 기록, mangru, 원장) → `assemble`(순수 함수: 큰 단계 여섯, 태스크, 결정, 질문 카드, 기다린 시간, 비용) → `render_steps`(`/sessions/steps?s=`) 순서로 간다. 근거 없는 큰 단계는 점선이다. `steps_for` 는 끝난 회차를 영구 캐시하고 도는 회차는 15초 캐시한다(notes 가 있으면 담지 않는다). | [`console-screens.md`](console-screens.md) 「세션 목록 `/sessions`」 |

#### 이슈와 결정

| 파일 | 책임 | 상세 |
|---|---|---|
| `tracker.py` | 개인 이슈 저장소(SQLite, WAL)다. `source` 부분 유니크로 회의록 중복 등록을 막는다. **이슈와 로그의 출처**(이슈 #619)는 `SRC_KINDS` 11종을 `create`/`add_log` 목구멍 한 곳에서 잡는다. 짝 기록 `src_mid`(이슈 #20161 판 2 — 그 이슈·줄을 만들게 한 사람 글의 번호)는 같은 두 표의 칸이고, 콘솔이 `X-Watchdog-Src-Mid` 로 심은 값(`set_src_mid`)을 핸들러가 명시 인자로 넘길 때만 적힌다. 이슈 #20134 가 `issue.from_id`(세션이 곁에서 만든 이슈를 하던 이슈에 잇는 이 PC 칸, 팀 서버로 안 보낸다. 만들 때 `_resolve_from` 이 채우고 지우거나 팀으로 올리거나 떠날 때 함께 정리한다)와 일 쪽 거르기(`filter_match(first=)`·`_filter_sql(conn)`)·사슬 접기(`collapse_chains(keep=)`)를 더했다. 일 판정은 `workspan.py` 다. 「내가 할 일」 매주 하는 일의 반복은 표 `issue_repeat`(이슈 하나에 한 줄 — 요일·초안 작업 키·끝낸 차례·띄운 날과 때, 작업 키 유일 색인 `idx_repeat_job`)와 `repeat_get`·`repeat_map`·`repeat_put`·`repeat_drop`·`repeat_by_job`·`repeat_take_job` 이고(이슈 #20152 판 3), 다시 열기(`update`)가 기한을 오늘부터 센 첫 요일로 다시 놓고 지우기가 반복 줄도 지운다. 누가 바랐나 `asker`(이슈 #20259 — `me`·`auto`, 빈 값은 `me`)는 `asker_of` 한 규칙으로 만들 때 적고 옛 행은 칸을 붙인 기동에 `fill_asker` 가 한 번 채운다. **팀원 요청(이슈 #20494 판 2)**: 요청인지는 `is_ask(conn, 이슈)`·`ask_clause(conn, 별칭)`·`asked_by_me(conn, 이슈)` 가 사본 표 `team_ask` 의 행으로만 가린다(표가 없는 DB 는 거짓·`"0"`). 출처 글 `ASK_SRC` 는 서버가 요청 이슈를 지을 때 싣는 글일 뿐 콘솔이 요청을 알아보는 근거가 아니다(M-4) — 그래서 `_SENT_SRCS`·`sent_src` 에 갈래를 더하지 않고 `received_clause` 에 `team_ask` 갈래(받은 사람이 나, 상태 `waiting`)를 더했다. `by_hand_clause` 는 요청을 누가 만들었든 뺀다. 열린 결정 셈(`open_decision_counts`)은 `askcopy.not_to_answer` 로 남의 요청의 물음을 뺀다(M-3). | `tracker.py` 절 |
| `tooltoken.py` | **바깥 도구 토큰**(이슈 #20434 판 2)이다. 팀원이 자기 도구에 쥐여 주는 도구별 토큰 표 `tool_token`(원문은 안 두고 sha256 16진만)과 하루 몫(`ISSUE_DAY_MAX` 50·`NOTE_DAY_MAX` 200·`DELETE_DAY_MAX` 500 — 안전 막이라 코드 상수), 판과 따로인 폰 파일 권한(`PHONES` off·list·delete, `set_phone`, 이슈 #20704)을 든다. `add`(원문은 이 답 한 번뿐, 꺼진 이름은 갈기)·`off`·`rows`·`who`(`wdt_` 꼴이 아니면 DB 를 열지 않는다)·`take`(UPDATE 한 줄이라 동시 요청에도 몫을 안 넘는다)·`give_back`, 이슈 `source` 열쇠 `source_of`·`parse_source`, 도구가 넣은 이슈의 발사문 머리 `wrap_for_prompt` 다. 출처 갈래 `tool` 은 `tracker.SRC_KINDS` 에 있다. `tracker` 만 import 한다. 팀원이 보낸 글은 `wrap_teammate(login, 글)` 한 함수로 감싼다(이슈 #20494 판 2) — 「자료로 읽는다」 머리와 끝 줄에 매번 새로 뽑는 난수 표지를 달아 글쓴이가 끝 줄을 흉내 내 빠져나오지 못하게 한다. `login` 은 글이 아니라 사본 행에서 읽어 넘기고 제어 문자는 지운다. | 없음(머리말이 정본) |
| `fcm.py` | **Firebase 푸시 한 건 보내기**(이슈 #20594 판 1)다. 서비스 계정 키 파일(`Sender(key_path)`)로 접근 토큰을 받아(JWT 서명은 `openssl dgst -sha256 -sign /dev/fd/N`, 키는 `pass_fds` 파이프로만 넘긴다) `messages:send` 에 data 메시지(`notification` 칸 없음)를 올린다. 토큰은 캐시 락(칸을 읽고 쓰는 순간만)과 갱신 락(받는 동안 한 스레드만)을 따로 두어 캐시하고, 만료 5분 앞에 새로 받는다 — 그동안 다른 스레드는 아직 유효한 옛 토큰을 쓴다. 받기가 지면 그 실패를 5초 기억해 같은 실패를 바로 내고, 키 파일은 mtime·크기가 바뀔 때만 다시 읽는다(바뀌면 옛 토큰·실패 기억도 버린다). 팀 서버가 `Sender` 하나를 여러 요청 스레드에서 쓰고 뒤 판에서 콘솔도 쓰므로 `server/`·콘솔 모듈을 import 하지 않는다. 실패는 `FcmError.code` — `no_key`·`key`·`gone`(404, 400 의 등록 토큰 오류)·`limit`(429)·`push`(그 밖, 401 은 새 토큰으로 한 번 더 해 보고). 예외 글은 코드별 고정 문구라 키·토큰·폰 주소가 안 실린다. `FcmError.maybe` 는 보내기 요청이 나간 뒤 답만 못 읽었다는 표시고(Firebase 가 받았을 수 있다), `send(timeout=)` 은 락 기다리기·서명·토큰 받기·보내기가 나눠 쓰는 시한 하나다(안 주면 요청마다 5초). 시험 `tests/test_fcm.py`(일회용 키·가짜 urlopen). | `plans/2026-12-21-mobile-app-20594-p1-*.md` |
| `wppush.py` | **관제소 자기 키로 웹 푸시 한 건 보내기**(이슈 #20775)다. `make_key` 가 P-256 키를 만들어 권한 600 으로 통째로 바꿔 쓰고(`config.APP_PUSH_KEY`), `Sender(key_path)` 가 `wp:` 주소에 `vapid` 서명(JWT 는 6시간 다시 쓴다)을 붙여 구글 푸시 끝점에 잠긴 글을 올린다. `frozen()` 은 지금 키를 쥔 사본이라 파일을 지운 뒤에도 보낸다. 실패는 `fcm.FcmError`(`gone`·`key`·`limit`·`size`·`unreached`·`push`·`no_key`)이고 비밀은 예외 글에 안 실린다. 되돌림(3xx)은 안 따라간다. 죽은 주소 표지는 `!wp:<sha256>` 이다. 키는 `openssl` 에 파이프로만 넘긴다 |
| `applink.py` | **모바일 앱에 폰 잇기**(이슈 #20594 판 1)다. 코드 `new_code`(8자·60초·메모리 20개, 한 번 쓰면 사라진다)로 `link` 가 앱 토큰(`wdp_…`)과 잠그는 열쇠를 한 번 내준다 — 토큰은 `app_phone` 에 sha256 16진만, 잠그는 열쇠와 팀 서버 허가증은 보낼 때 써야 해서 원문이고 끊으면(`off`) 비운다. 틀린·지난·쓴 코드는 모두 None. `who`(`wdp_` 꼴이 아니면 DB 를 안 연다, `last_at` 은 60초에 한 번)·`set_push`(푸시 실패 표시 `push_err` 를 지운다 — 행 고침과 스위치 쓰기는 한 트랜잭션, 스위치는 보낼 폰이 있나 읽는 것과 적는 것이 한 문장이고 조건은 `TARGET_WHERE` 하나를 `push_targets` 와 같이 쓴다)·`push_targets`(허가증이 있고 `gone` 이 아닌 산 폰)·`phones`(비밀 없는 설정 화면용 목록)·`sync_switch`(설정 `app.push` 를 보낼 폰이 있으면 "1")·`seen`(`app_seen` 에 표지마다 가장 늦은 때, 14일 지난 기록은 함께 지운다)·`console_id`(설정 `app.console_id`, 없으면 16진 16자를 만든다)·`marker_ok`(DB 밖 표지 파일 `app-console-id` 가 그 이름표와 같나 — `set_push` 가 산 폰일 때 이 파일을 다시 쓴다. 단 상태 뿌리를 산 콘솔과 함께 쓰는 사본 콘솔(DB 가 `teamapi.is_live_db` 가 아니다)은 파일에 다른 이름표가 적혀 있으면 덮지 않는다 — 덮으면 산 콘솔이 `relink` 로 멎는다, `apppush._own_gate` 와 같은 잣대). 표지가 새로 쓰일 때(`marker_ok` 가 거짓이었고 쓰기가 거절되지 않을 때)는 같은 트랜잭션에서 DB 를 복사해 온 다른 산 폰(길이 있고 `gone` 이 아닌 것)의 `push_err` 를 `held` 로 붙든다(`relink` 와 가른 낱말이다 — 표지를 한순간 못 읽어 적힌 `relink` 는 표지가 다시 맞으면 저절로 풀린다) — 표지는 이 PC 에 하나라 그냥 두면 앱을 연 적 없는 복사본 폰까지 한꺼번에 울린다. 순서는 DB 먼저 표지 나중이라 어느 쪽이 져도 닫힌 채다. 붙든 폰은 자기 `set_push` 만 푼다(`push_results` 도 안 덮는다). **바로 보내기**(이슈 #20775): 설정 `app.direct`·`app.direct_fallback`(`direct_on`·`fallback_on`)과 `vapid(conn)`(폰에 줄 공개 키), `WP_SENDER` 를 더한다. `set_push` 는 끈 관제소에 온 `wp:` 주소를 버리고, 물러서기가 꺼졌으면 `wp:` 주소를 적으며 허가증을 지우고, 옮긴 폰이 `wp:` 없이 알리면 적힌 주소를 그대로 둔다. `phones` 는 `way` 에 `wp` 를, 칸에 `moved`·`sent_at`·`got_at` 을 더한다. **판 2**: 폰의 길이 둘이다 — `set_push(conn, id, server, permit, addr)` 가 셋을 함께 적고(빈 값은 지운다) `TARGET_WHERE` 는 허가증이나 `addr` 중 하나면 보낼 폰으로 친다. `push_results` 는 늦게 온 옛 결과를 `(permit, addr)` 짝으로 가려 버리고, `off` 는 `addr` 도 비우며, `phones` 는 `way`(`own`·`server`·빈 글)와 `has_addr`(폰 주소를 알렸나, 주소는 안 낸다)를 더하고 `push` 는 허가증이 있거나 「폰 주소와 이 관제소의 키」가 둘 다 있을 때만 `on` 이다. `SENDER = fcm.Sender(config.FIREBASE_KEY)` 가 모듈에 하나(`own_push()` = 키가 있나), `cert_mark()` 는 콘솔이 TLS 를 실을 때 읽어 둔 첫 인증서의 지문(`tlsserve.leaf_mark` — 경로의 심링크를 풀지 않은 이름으로 찾아 인증서 심링크를 새 파일로 돌려도 실은 것을 말한다, 다른 프로세스면 None), `join_info()`·`qr_answer(conn)` 가 `POST /api/app/qr` 의 답을 낸다(`qr.svg` 로 `WDAPP1` 글을 그린다, 못 이으면 코드 없이 409 `loopback`·`http`·`long`·`cert`, 답 JSON 은 `config.json_as_written` 으로 적어 사외 길에서도 `url` 이 직접 주소 그대로다). `marks` 는 앱이 쓰면서 확인한 것(`MARK_KINDS` 다섯 낱말)을 `app_mark` 에 폰과 낱말마다 한 행으로 적고(처음 때는 가장 이른 것, 마지막 때는 가장 늦은 것), `phones` 가 폰마다 `marks` 로 낸다(끊은 폰의 행은 남는다). `/api/app/push` 의 답에는 열린 결정의 수와 센 때(`dec`·`dec_at`, `apppush.dec_count`)가 함께 간다(이슈 #20766). `console` 을 싣지 않는다. | `plans/2026-12-21-mobile-app-20594-p1-*.md` |
| `appdirect.py` | **폰에 바로 보내기의 켜기·끄기·키 갈기·물러서기와 시험 알림**(이슈 #20775)이다. 설정 「폰 앱」 카드의 `POST /settings/app/direct`(`act` = `on`·`off`·`new-key`·`fallback-on`·`fallback-off`)가 `turn_on`·`turn_off`·`new_key`·`set_fallback` 을 부른다. 길이 바뀌면 글 `{"v":1,"op":"way"}` 를 데몬 스레드로 보내고(결과는 안 적는다), 끄기와 키 갈기는 바꾸기 앞에 고른 길(옛 키를 쥔 `apppush.plan`)로 보낸다. 사본 관제소(`is_copy` — 제 키 자리를 `WATCHDOG_APP_PUSH_KEY` 로 안 준 것)는 넷 다 `Refused` 다(운영과 키 파일을 함께 쓸 수 있다). `test(conn, 폰)` 은 그 폰 하나에 실제 알림과 같은 길로 「시험 알림」을 보내 결과를 적고 `{ok, way, why, got}` 을 주며(`POST /api/app/test`), `got` 은 폰이 받았다고 알린 때다(`POST /api/app/test/got`, 화면 `web/apptest.js` 가 1초마다 스무 번까지 묻는다). `console` 을 싣지 않는다. | `plans/2026-12-28-app-own-push-20775-plan.md` |
| `pushrules.py` | **알림 싱크 공용 규칙**(이슈 #20594 판 1)이다 — 웹 푸시 플러그인에 있던 판정을 핵심으로 옮겨 웹 푸시와 폰 앱 싱크가 같은 것을 쓴다. `dec_open`(그 이슈에 열린 결정이 있나 — 결정 장 `wd.dec.<이슈>` 가 설 까닭)·`target`(원장 할 일 행 → (갈래, 열쇠, 이슈), 판단 13)과 `strip_glyphs`·`row_kinds`·`same_target`(같은 대상의 나간 앞 장 표지, 20개까지)·`talk_over`(답 카드를 닫을 때인가 — 사람이 글을 보냈거나 그 이슈를 연 때가 답 뒤)·`app_dismissed`(`app_seen` 의 표지 → 때, 14일만 믿는다 — 웹 푸시의 창은 7일)·`RING_GAP_MIN`(결정 장 울림 간격 15분). 플러그인을 import 하지 않고 웹 푸시의 표·파일도 읽지 않는다(읽는 표는 핵심 원장과 `app_seen`). `retract`·`notify` 는 함수 안에서 읽는다(싱크가 그쪽에서 불리는 길이 있어 순환을 막는다). 웹 푸시 쪽 `wpsend`·`wpcard` 는 같은 이름을 가져다 쓴다(`wpsend.dismissed` 는 앱에서 치운 것을 합쳐 늦은 때를 돌려준다). 시험 `tests/test_pushrules.py`. | `plans/2026-12-21-mobile-app-20594-p1-*.md` |
| `apppush.py` | **폰 앱 발송처 `app`**(이슈 #20594 판 1)이다. `send_note(note)` 가 `compose` 로 푼 글(JSON 2,800바이트 안, 넘치면 본문을 줄이고 `…`)을 짓고, 폰마다 스레드 하나가 `seal`(openssl AES-256-CBC 와 HMAC, 열쇠는 `pass_fds` 파이프)로 잠가 보낸다. 길은 셋이다(판 2, `_routes`·`_one`, 이슈 #20775). `wp:` 주소를 알린 폰(옮긴 폰)은 `wppush.Sender` 로 관제소 자기 키의 웹 푸시를 직접 보내고, 물러서기(`applink.fallback_on`)를 켰을 때만 지면 팀 서버로 돌린다. 그 밖의 폰은 아래 두 길이다. 이 관제소에 Firebase 키가 있고(`applink.SENDER.ready()`) 폰 주소(`addr`)가 있으면 `fcm.Sender.send` 로 직접 보내고, `no_key`·`key`·`push`·`limit` 으로 지면 남은 시한 안에서 허가증으로 그 폰의 팀 서버 `/api/app/send` 를 한 번 부른다(리다이렉트는 안 따른다). `gone` 도 물러선다 — 두 길의 폰 주소는 같다고 할 수 없다(앱이 팀 서버와 이 관제소에 따로 알린다). 키가 없으면 허가증 길로만 가고 오류를 적지 않는다. 허가증도 없으면 `no_key`(파일이 깨졌으면 `key`)를 적어 카드가 까닭을 말한다. 허가증 길이 남은 폰의 직접 길은 시한의 60%(`OWN_SHARE`)까지만 쓴다 — Firebase 가 막힌 망에서도 허가증 길이 산다. 직접 길의 `gone` 은 낱말과 따로 남아 `applink.push_results` 가 그 주소를 죽은 표지로 바꾸고 직접 길로는 다시 안 보낸다 — `renew` 를 실은 앱이 `/api/app/push` 로 그 주소를 또 알리면 답에 `gone: true` 가 들어 앱이 새 주소를 받는다(`applink.set_push`). 폰은 갈 수 있는 길이 **모두** `gone` 일 때만 죽는다(길이 하나뿐인 폰은 그 길의 답 그대로). 직접 길이 `gone` 이면 허가증 길의 결과가 남고(닿으면 성공), 직접 길이 다른 까닭으로 졌으면 허가증 길이 `gone` 이어도 직접 길의 낱말이 남는다. 어느 길이든 받았을 수 있는 `net` 은 그보다 앞선다. 부르는 쪽은 5초(`SEND_SEC`)까지만 기다리고 못 끝낸 폰은 `net` 이다. 폰 하나라도 받으면 True. `net` 뿐이면 False 지만 답만 늦었을 수 있어 선 장은 적는다. 받을 서버에 닿지 못한 폰(거절, 이름 풀기, 연결 시한, TLS 악수 실패, 앞단이 낸 502·503)은 안쪽 낱말 `unreached` 이고, 성공이나 `net` 이 하나도 없으면 선 장도 울린 때도 적지 않는다(DB 에는 `net` 으로 적는다). 결과는 `applink.push_results` 가 `push_err`(`gone`·`permit`·`old_server`·`net`·`limit`·`no_key`·`key`·`push`·`size`·`relink`·`held`)로 적고 `gone` 만 보낼 대상에서 빠진다. 502·503 은 앞단 서버도 내므로 본문의 낱말이 맞을 때만 `push`·`no_key` 로 읽고 아니면 `net` 이다. 울림·표지·제목 머리·갈아 끼우기는 웹 푸시 `send_note` 와 같은 규칙이고 맨 위 카드는 없다. `app_path` 는 관제소 주소(직접, 옮기기 전, 도메인, 사내)를 앱 경로로 바꾼다. 폰에 선 장은 표 `app_tag` 에 두고, `clear(표지)` 는 거둘 차례로 표시만 하며 쓸기 끝의 `flush` 가 열린 결정이 없는 결정 장과 이미 본 답 카드를 더해 100개, 2,800바이트까지 한 건으로 거둔다. 다시 쓰는 표지(`wd.*`)는 `[표지, 그 장의 때(에포크 밀리초)]` 로 보내, 거두기가 늦게 닿아도 뒤에 온 새 장은 남는다. 거둔 결정 장의 울린 때는 15분 동안 남긴다(`closing=2`) — 없애면 답하자마자 온 다음 결정이 또 울린다. `note` 와 `clear` 에는 열린 결정의 수와 센 때(`dec`·`dec_at`, `dec_count`, 셈은 `menucount.decision_count`)를 싣는다(이슈 #20766, 보낼 폰이 없으면 안 세고, 못 세면 두 칸 없이 간다). 마지막에 폰이 받은 수(`app.dec_sent`)와 달라졌으면 거둘 것이 없어도 `flush` 가 `close` 가 빈 `clear` 를 보통 급으로 보낸다. 아무 폰도 못 받은 같은 수는 한 시간 뒤에 다시 보낸다(`app.dec_try`, 허가증이 거두어진 폰에 쓸기마다 되풀이하지 않게). 등록 `/api/app/push` 의 답에도 두 칸이 든다. 사본 DB 는 루프백이 아닌 서버로도, 폰에 직접으로도 안 보낸다. 직접 길의 예외는 `WATCHDOG_FIREBASE_KEY`(웹 푸시 길은 `WATCHDOG_APP_PUSH_KEY`)를 준 프로세스뿐이고(시험 콘솔), 그때도 표지 파일이 제 것이어야 한다 — 상태 뿌리에 다른 DB(`teamapi.LIVE_DB`)가 있으면 표지는 그 DB 의 것으로 보고 `relink` 다(`_own_gate`). 그래서 시험 콘솔은 `WATCHDOG_HOME` 을 따로 준다. 운영 DB 가 다른 PC·뿌리에 통째로 놓인 것도 막는다 — 보낼 자격(허가증·열쇠)이 DB 안에 있어서, DB 밖 표지 파일 `app-console-id`(`config.APP_CONSOLE_ID_PATH`, 600, `applink.set_push` 만 쓴다)가 DB 의 `app.console_id` 와 같을 때만 보낸다. 다르거나 없으면 루프백이 아닌 서버로 보내기·거두기·시험 알림 모두 한 건도 안 나가고 폰 행에 `relink` 를 적는다(설정 「폰 앱」 카드가 폰에서 앱을 열라고 말한다, 앱을 열면 표지가 다시 쓰여 풀린다). 행이 `held` 인 폰(다른 폰을 이으며 붙든 것)은 표지가 맞아도 폰 자신이 앱을 열어 다시 알리기 전까지 두 길 모두 붙든다 — 루프백 서버의 면제만 그대로다. 상태 백업은 이 파일을 담지 않는다(DB 만 되돌리면 알림이 멈추는 쪽이 맞다). 콘솔을 PC 째 옮길 때는 상태 뿌리 째 가져가면 된다. 켜기는 `notify.enabled_sinks` 가 설정 `app.push` 로 정한다. 결과 묶음은 `(폰 번호, 허가증, 폰 주소, 낱말)` 이다. 시험 `tests/test_apppush.py`, 앱과 함께 쓰는 견본 `tests/fixtures/app_sealed.json`. | `plans/2026-12-21-mobile-app-20594-p1-*.md` |
| `appdoor.py` | **앱 문 `/api/app/`**(이슈 #20594 판 1)의 끝점 다섯(순수 함수, `marks` 는 20개까지)과 녹음 끝 다섯(`rec/…`, 판 3), 폰 파일 끝 셋(`files/beat`·`files/list`·`files/done`, 이슈 #20704, `phonefiles` 를 부른다)이다. 녹음 끝은 토큰을 잰 뒤 제공자 자리 `app_rec` 에 넘긴다(없으면 409 `off`). `rec/part` 만 본문이 날 바이트라 16KB 접두 행 앞의 정확 주소(4MB)다. `handle(conn, path, headers, body)` 가 경로(모르는 끝 404 `path`)와 토큰 머리 꼴(없거나 `wdp_` 꼴이 아니면 401 — 둘은 `precheck` 라 콘솔이 DB 를 열기 전에 먼저 가른다) → `link` 면 코드(403 `code`) · 나머지는 토큰(401 `token`) → JSON 본문(400 `input`, 깊이 겹친 글 포함) 차례로 재고 `(HTTP 코드, {"error","message"})` 를 돌려준다. `push` 의 서버 주소는 `https://` 거나, `http://` 면 루프백이거나 `teamapi.url()` 과 같을 때만 받는다(`server_ok`, 사용자 정보·질의·조각이 든 주소와 300자 넘는 주소는 400 `server`). DB 가 잠기면 503 `busy`, 디스크가 다 차면(ENOSPC·EDQUOT) 507 `disk`. 콘솔은 본문을 읽기 **전에** `refusal` 로 모르는 끝과 틀린 토큰을 거절하고 남은 본문은 답 뒤에 담지 않고 흘려버린다(`console._app_door_refused` — 안 읽고 닫으면 폰이 답을 못 받는다). `tooldoor` 와 달리 `files/` 셋을 뺀 끝은 사외 길(중계)에서도 받는다(`files/` 는 파일 이름이 팀 서버를 지나지 않게 토큰보다 먼저 403 `relay`) — 중계가 떼는 `Authorization` 대신 남겨 주는 `X-WD-App-Token` 에 토큰을 싣는다. `push` 본문은 폰의 길 전부(`server`·`permit` 짝과 `addr`, 빠진 길은 지우고 `{}` 는 모두 지움)이고 답 `{"own"}` 은 직접 보낼 키 유무이며 `link` 의 201 에도 `own` 이 든다. 플러그인 POST 는 폼 토큰을 강제해 이 문이 될 수 없어 핵심 라우트다. 화면 토큰 라우트 `POST /api/app/qr`(`console._post_api_app_qr` → `applink.qr_answer`)도 같은 문 곁에 있다. | `plans/2026-12-21-mobile-app-20594-p1-*.md` |
| `phoneanswer.py` | **폰 알림에서 바로 답하기**(이슈 #20790)다. 어느 결정에 답하는 단추를 다나(`why_not`, 알림 칸 `ask`), 누른 답을 10초 들고 있기와 되돌리기(`hold`·`undo`), 때가 되면 결정에 저장하기(`flush`)를 든다. 폰이 닿는 끝은 `appdoor.py` 의 `answer`·`answer/undo`, 켜기는 설정 `app.answer`, 시계 단추는 `app.answer_watch`(이슈 #20793), 표는 `app_answer`. 시험 `tests/test_phoneanswer.py`. | 「`phoneanswer.py`」 절 |
| `livewatch.py` | **이 일 지켜보기**(이슈 #20791)의 저장, 상태 판정, 알림 글, 도는 스레드 `live-watch` 다. | 「`livewatch.py`·`livewatch_view.py`」 절 |
| `livewatch_view.py` | 그 이슈 화면 몫(머리 단추, 더 보기의 줄, 켜짐 줄, `/issues/<번호>/watch`)이다. 누른 뒤의 화면은 `web/livewatch.js` 가 바꾼다. | 「`livewatch.py`·`livewatch_view.py`」 절 |
| `glance.py` | **한눈 알림**(이슈 #20886)의 값 모으기, 알림 글, 켠 폰(`glance_phone`), 도는 스레드 `glance` 다. 이 관제소의 처리 중 수, PC 부하, 결정 수를 켠 폰에만 보낸다. | 「`glance.py`」 절 |
| `phonefiles.py` | **폰에서 옮긴 파일 지우기의 저장과 규칙**(이슈 #20704 판 1)이다. 폰이 알린 폴더와 파일 목록, 도구가 넣은 지우기 부탁, 폰의 결과를 `phone_*` 표 넷에 둔다. 닫힌 부탁은 다시 나가지 않고, 폰의 결과가 관제소가 닫은 것을 이기며, 반쯤 온 목록은 안 보인다. 꺼졌거나 권한이 `delete` 가 아닌 도구의 부탁은 닫지 않고 멈춰 둔다. 「시험 폴더만」은 받기, 부탁, 읽기가 모두 `_taken` 하나로 가른다. `appdoor`(폰)·`tooldoor`(도구)·설정 카드(`summary`)가 부른다. `console` 을 싣지 않는다. | `specs/2026-12-24-phone-files-20704-design.md` |
| `app_view.py` **바로 보내기**(이슈 #20775): `wp` 값(`on`·`key`·`fallback`·`copy`)이 「폰 알림」 줄에 켜기 단추나, 켠 상태와 「키 새로 만들기」·「끄고 키 지우기」·물러서기 스위치를 그리고, 폰 줄마다 길·보낸 때·받은 때·「시험 알림」 단추를 둔다. 안 오는 까닭은 `why_text` 가 길에 따라 가른다(`WHY_WP`). | **설정 「폰 앱」 카드**(이슈 #20594 판 1)다. `settings_card(token, phones)` 가 `applink.phones` 의 줄마다 이름·이은 때·마지막으로 쓴 때·알림 상태(「알림이 온다」·「알림이 안 온다」와 까닭)와 「끊기」(확인 한 겹)를 그린다. 까닭 글 표 `WHY` 는 `push_err` 낱말(`permit`·`gone`·`limit`·`push`·`no_key`·`key`·`net`·`old_server`·`size`·`relink`·`held`)마다 한 줄이고, `no_key` 는 팀 서버의 키와 이 PC 의 키(`WHY_OWN_KEY`, 돌아온 뒤면 `WHY_KEY_BACK`)를 가른다. 모르는 낱말은 낱말을 싣지 않고 한 줄로 갈음한다. 폰 이름은 이스케이프하고 허가증·토큰 해시·잠그는 열쇠는 이 모듈에 오지도 않는다. 끊기는 `POST /settings/app/off`(`console._post_app_off`, 토큰은 본문 필드) — 번호가 글이 아니거나 없거나 이미 끊긴 폰이어도 303 으로 `/settings#sec-app` 에 돌아온다. 「앱 받기」 줄(판 5, `_get_html`)은 `settings_card(…, team)` 의 팀 서버 주소가 있으면 그 포털 `/app` 을 새 창으로 열고, 없으면 받는 링크를 부탁하라고 한다. 「폰 잇기」(판 2)는 `settings_card(…, join, own)` 가 단추와 닫힌 칸·못 잇는 까닭(`JOIN_WHY`)·「폰 알림」 줄(`push_line`)을 그리고 `web/appqr.js` 가 펼칠 때 `POST /api/app/qr` 로 채운다(`console-screens.md` 「설정 「폰 앱」 카드와 화면의 다리」). 폰 주소만 알리고 키가 없는 폰은 `WHY_ADDR_ONLY`(`applink.phones` 의 `has_addr`)가 까닭과 할 일을 말하고 「놓는 방법」(`docs/phone-app-key.md`)이 붙는다. 폰 줄 아래 「옮긴 파일 지우기」 접힌 줄(`files_line`, 이슈 #20704)은 `phonefiles.summary` 를 그리고 누르는 것이 없다. 도메인으로 연 화면(`direct=False`, 안 주면 이 값)은 HTML 에 폴더·파일·도구 이름과 사본 자리를 아예 싣지 않고 수와 때만 낸다. 시험 `tests/test_app_view.py`·`tests/test_appqr_js.py` |
| `web/photosend.js` | 브라우저가 사진을 줄여 한 장씩 올리는 공용 `window.WdPhotoSend` 다(이슈 #20792). 「사진 붙이기」와 「어디에 넣을까」가 함께 쓴다. 화면은 건드리지 않는다. | 머리말 |
| `share_page.py`·`web/share.js`·`web/share.css` | **「어디에 넣을까」 `/app/share`**(이슈 #20652)다. 폰의 「공유」로 관제소 앱에 온 파일과 글을 넣을 자리를 고르는 화면이다. 서버 쪽은 트래커를 읽어 목록만 그린다 — 자주 공유한 곳 `often`(표 `share_log`), 진행 중인 기술지원 `fields`, 최근 대화 `recent`, 답 기다리는 결정 `decisions`, 바닥의 조수 `secretary` 를 한 번 읽은 이슈(`_issues`)에서 가르고 `first` 가 겹침과 줄 수를 정한다. 찾기 `find`, 누를 때 확인 `check`, 보낸 기록 `sent`, 로그에 적을 주소 `redact`(파일 열쇠와 찾기 글을 뺀다)도 여기다. 파일은 여기 오지 않는다. 앱이 웹뷰의 요청(`/app/share/file/…`)을 가로채 답하고 서버는 404 다. 앱이 아니면 안내 한 장이 서고, `web/share.js` 가 어느 몸을 보일지 고르고, 앱이 든 파일과 글을 고른 작성 칸의 초안 뒤에 이어 넣고 그 자리를 연다. 뒤로 돌아오거나 못 넣으면 넣은 것만 뺀다(순수 판단은 `window.wdSharePick._p`, 시험 `tests/test_share_js.py`). 보낸 뒤는 `web/appbridge.js` 의 `wdShare.sent` 가 맡는다. | [`console-screens.md`](console-screens.md) 「`/app/share` 어디에 넣을까」 |
| `photonote.py`(+`plugins/meetings/photodoor.py`) | **사진을 받는 문 둘**(이슈 #20792)이다. 브라우저는 `POST /app/share/photo/<묶음>[/<n>]` 과 `GET /app/share/meets` 로 오고 `photonote` 가 제공자 `photo_note` 에 넘긴다. 폰 앱은 `/api/app/photo/new`·`part`·`state`·`drop` 으로 오고 `appdoor` 가 제공자 `app_photo` 에 넘긴다. 두 제공자는 `photodoor` 에 있다. |
| `tooldoor.py` | **바깥 도구 문 `/api/tool/v1/`**(이슈 #20434 판 2)의 끝점 일곱(순수 함수)이다. 폰 파일 끝점 셋(`phone-files` GET·`phone-deletes` GET/POST, 이슈 #20704)은 판이 아니라 폰 파일 권한만 보고, 목록은 읽기 트랜잭션 하나로 읽는다(사이에 폰이 새 목록을 보내면 폴더가 빈 것으로 나간다). 입구 `handle(method, path, headers, body)` 가 사외 길(404) → 경로·판(`v1` 밖·모르는 끝 404, 메서드 405) → `Authorization: Bearer` 도구 토큰(`tooltoken.who`, 공유 토큰은 401) → 판(read·write, 403) → 끝점 차례로 재고, 토큰을 재기 전에는 DB 도 끝점도 안 건드린다. 끝점은 `now`(답할 결정·안 본 리포트·멈춘 이슈·머지 실패 — 읽기만, 멈춘 이슈는 콘솔이 꽂는 `MENU` 의 이슈 셈, 없으면 null)·`issues`(목록, `key` 는 제 도구 열쇠만)·`put_issue`(같은 열쇠면 있던 번호로 200 — 하루 몫을 안 본다, 담당 `me`, 태그 안 받음, 이름은 토큰 행에서만)·`notify`(제목 앞 `[도구 이름]`, 설정 `tool.notify` 가 알림함에만이면 사유 `tool`) 다. 제목·본문의 `<!--`·`(바깥 도구 글 끝)` 은 400 — 발사문에서 자료가 지시로 바뀌지 않게. 답 꼴(오류 낱말 여덟 `ERRORS`, 머리 `HEADERS`)은 `tests/test_tooldoor_contract.py` 골든이 박는다. `console` 을 싣지 않는다. | 없음(머리말이 정본) |
| `plugin_api.py` | **플러그인 약속 창구**(이슈 #20434 판 3, API 1)다. 팀원이 만든 플러그인이 기대도 되는 것의 표(`PROMISED_REG` 등록 메서드 여덟·`PROMISED_FRAGMENTS`·`PROMISED_MODULES`)와 함수(`Spec`·`setting`·`page`·`section`·`data_dir`), 판 막이 `API`·`ACCEPTED`·`api_problem` 을 든다. 플러그인이 `API = 1` 을 적으면 `plugin_registry._check_api` 가 `exec_module` 직후(`load_all`·`_exec_register` 둘 다) 재서 안 맞으면 그 플러그인만 끄고, 줄이 없으면 옛날처럼 싣는다. 더하기는 판을 올리지 않고 빼거나 뜻을 바꿀 때만 올린다(옛 판은 다음 판 뒤 90일). 최상위 import 는 `os`·`re`·`sitecfg`·`wdhome` 뿐이고 `defaults`·`tracker`·`ui` 는 함수 안에서 싣는다. 표는 `tests/test_plugin_api_golden.py` 골든이 박는다. | 없음(머리말이 정본) |
| `plugin_check.py` | **플러그인 점검**(이슈 #20434 판 3, `bin/plugin check <폴더> [--run]`)이다. `static(d)` 는 코드를 돌리지 않고 `plugin.py` 를 ast 로 읽어 이름 꼴·`register` 유무·`API` 판(`plugin_api.api_problem`)·쓰는 등록 자리(`register` 첫 인자 이름을 따라 `reg.<자리>(...)` 호출을 센다)·핵심 모듈 직접 import·`sitecfg` 약속 밖 이름·핵심 모듈과 같은 이름의 `.py`·같은 이름의 다른 플러그인·마지막 커밋을 말한다. `Finding.level` 은 `막힘`·`약속 밖`·`알림` 셋이고 막힘이 있으면 종료 코드 1 이다. `run(d)` 는 `sys.executable -I` 로 따로 띄운 프로세스에서 `import console` 로 싣고 `plugin_registry.LAST_RESULTS` 의 이 이름 행을 한 줄로 받는다 — `WATCHDOG_HOME` 은 임시 자리이고 운영 DB·토큰 파일 환경변수(`WATCHDOG_TRACKER_DB`·`WATCHDOG_TOKEN_FILE`·`WATCHDOG_USAGE_DB`·`WATCHDOG_TOKEN`)는 뺀다. 종료 코드 `HELD_EXIT`(75)는 멈춤, 시한(`RUN_LIMIT_SEC` 90)을 넘기면 죽인다. 핵심 화면 주소(`/issues`·`/settings` 등)를 가로채는 플러그인은 `--run` 이 막힘으로 말한다 — 콘솔이 플러그인을 싣기 전에 핵심 메뉴 모집단(`/`·`ui.NAV`·`SUBNAV`·`DRAWER_EXTRA`)의 주소를 `console.CORE_SCREENS` 로 떠 두고, 핵심이 손으로 가르는 주소는 두 상수가 든다 — `console.CORE_HAND_ADDRS`(메뉴에 없는 단일 주소: `/projects`·`/search`·`/team`·`/sw.js`·`/favicon.ico`·`/go`·`/pending`·`/confirm`·`/op` 등, `CORE_SCREENS` 에 합쳐진다)와 `console.CORE_SUBTREES`(`/issues/`·`/decisions/`·`/api/`·`/search/`·`/o/`·`/assets/` 등 하위 주소 묶음, 갈래마다 근거 주석). `_claims_core` 한 함수가 그 주소를 정확 행으로 걸거나 접두 행이 어느 쪽으로든 덮으면(`/issues/` 접두도 `/issues/5` 정확 주소도) 그 플러그인 행을 거절해 그 플러그인만 끈다. 플러그인이 이어 쓰는 길(`/fragment/<이름>`·`/infra/claude` 같은 그룹 키 아래)은 묶음에서 뺐고, 켜진 플러그인 12개가 모두 묶음 밖임을 실제 사이트 설정으로 재었다. **남은 틈**은 `do_GET` 이 주소를 모듈 상수와 견주는 갈래(`statusbar.PATH`·`changes.PATH`·`perf_view.PATH`·`rules_page.PATH` 등)와 앞으로 손으로 더하는 갈래다 — 이 상수들이 모르므로 그 주소를 플러그인이 걸면 가로챈다. 이슈 #20454 가 맡는다. `--run` 은 플러그인 코드를 실제로 돌리므로 `TRUST_LINE` 을 함께 찍는다. | 없음(머리말이 정본) |
| `plugin_kit.py` | **플러그인 본보기와 사이트 설정 고치기**(이슈 #20434 판 3, `bin/plugin new <이름> [--dir <부모>] [--yes]`)다. `scaffold(name, parent)` 가 `<부모>/<이름>/` 에 `plugin.py`(`API = 1`, 화면 `GET /<이름>`·메뉴 `build` 아이콘·5분 일 `beat`·설정 `GREETING`)·`tests/conftest.py`·`tests/test_plugin.py`·`README.md`·`.gitignore` 를 만든다 — 본보기 글은 `string.Template` 이고 약속 밖 자리는 하나도 쓰지 않는다(`plugin_check.static` 이 막힘 0·약속 밖 0 으로 잰다). 이름이 `NAME_RE` 가 아니거나 핵심 모듈 이름이거나 이미 찾은 플러그인이거나 폴더가 있으면 `ValueError` 이고 덮지 않는다. 5분 일은 감시 timer 의 다른 프로세스(`tick.py`)에서 돌아 화면에 모듈 전역으로 값을 못 건네므로 `plugin_api.data_dir(<이름>)/last_tick.json` 으로 건넨다(본보기가 가르치는 첫 함정, README 에도 적는다). 본보기 시험의 conftest 는 import 보다 먼저 `WATCHDOG_HOME`·`WATCHDOG_TRACKER_DB` 등을 임시 자리로 돌리고 관제소 디렉터리를 `WATCHDOG_TREE` 또는 `watchdog tree` 로 찾으며 둘 다 없으면 까닭 한 줄로 `pytest.exit` 한다. `site_add(text, name, parent)` 는 `(새 글 또는 None, 넣을 줄)` 이다 — `[plugins] path` 에 부모를 더하고(글 하나면 목록으로), `enabled` 가 **목록일 때만** 이름을 더한다. `enabled` 키가 없으면 새로 적지 않는다(적으면 찾은 다른 플러그인이 꺼진다). 쉼표 글·여러 줄 배열·점 키는 손대지 않고 줄만 보인다. 고친 글을 `tomllib` 로 다시 읽어 `path`·`enabled` 밖이 하나라도 다르면 None 이다(`bin/install` 이 팀 주소를 더하는 방식과 같다). `apply(site, name, parent)` 는 600·임시 파일 뒤 `os.replace`(심볼릭 링크는 가리키는 파일을 바꾼다)로 쓴다. `new` 의 흐름: 본보기 만들기 → 읽기 점검 찍기 → 넣을 줄 찍기 → `--yes` 이거나 터미널에서 `[y/N]` 에 y 면 `plugin_check.run` 으로 실어 본다 → 막힘이면 적지 않고 종료 코드 1(핵심 화면 주소와 겹치는 이름이 여기서 걸린다) → `apply` → `systemctl --user restart <config.unit_name("console")>`(실패하면 손으로 하는 한 줄을 찍고 0). 터미널이 아니고 `--yes` 도 없으면 줄만 찍고 0 이다. 관제소 소유자 PC 의 사이트 설정은 정본이 따로 있어 배포가 덮어쓴다 — 코드로 가르지 않고 적은 뒤 안내 한 줄만 찍는다. `enable <자리> [--yes]`(판 4)는 이미 있는 플러그인 폴더에 같은 승인·실어 보기·적기·다시 띄우기를 한다 — `new --yes` 와 한 함수(`_enable`)이고, 본보기를 먼저 채운 뒤 켜는 길이다(이어 붙이기 세션이 쓴다). | 없음(머리말이 정본) |
| `workspan.py` | **이어 생긴 이슈와 일(work)**(이슈 #20134 판 2)이다. 저장은 세션이 곁에서 만든 이슈를 그 세션이 하던 이슈에 잇는 이 PC 칸 `issue.from_id` 이고, 옛 행에 한 번 채우는 명령 `backfill` 을 든다. 판정은 `work_of`(이슈 하나가 속한 일)와 목록용 일괄 색인 `index` 다. 화면 글은 이 모듈의 순수 함수가 한 곳에서 짓는다 — 목록 조각·거르기 줄·판과 시트의 일 줄·계보 카드 세 줄·검색 미리보기 메타 줄(`list_frag`·`filter_line`·`head_work`·`span_lines`·`preview_meta`) 과 닫힌 처음 이슈의 낱말 `pill_word`·`pending_word`. 알림은 일이 끝났을 때 한 번 보내는 `work_done`(`notify_end`·그물 `sweep`)이다. | 「이어 생긴 이슈와 일(`workspan.py`)」 절 |
| `customer.py` | **고객 이름표와 판정**(이슈 #20789)이다. 일정·회의록·이슈의 제목에 든 이름으로 어느 고객 일인지 정하고(`book(conn)` → `Book.judge`·`of`), 사람이 고친 연결이 늘 이긴다. 고객 화면(이슈 #20796)의 기록은 여섯 종류(`KINDS`)이고, 이슈의 고객은 `IssueBook` 한 자리에서 고친 것, 제목, 프로젝트, 나온 회의록의 차례로 정한다. 한 걸음 고치고 되돌리기는 `step`·`back` 이다. 표 `customer`·`customer_name`·`customer_fix` 는 `tracker.SCHEMA` 에 있고 팀 서버로 보내지 않는다. 고객이 없거나 둘 이상이면 정하지 않는다(고객이 다른 프로젝트에 함께 단 이슈만 둘에 선다). | `specs/2026-12-29-premeet-20789-design.md` 3.1절, `specs/2026-12-30-customer-20796-design.md` 3절 |
| `customer_log.py` | **고객 하나의 기록**(이슈 #20796)이다. 회의록·이슈·메일·납품을 플러그인 자리(`meeting_sheet`·`customer_mail`·`customer_event`·`deliveries`)로 읽어 때 순서의 한 줄 꼴로 모으고 안 끝난 것을 가른다(`gather`). 목록과 검색의 수(`overview`·`tally`)도 같은 읽기로 센다. 종류마다 따로 읽어 하나가 져도 나머지가 선다. 바깥 망에 가는 것은 `mail_fetch` 하나이고, 받은 메일은 표 `customer_mail` 에 두고 읽을 때마다 이름표로 다시 가린다. `story_todos`·`open_issues` 는 「지난번 이야기」도 쓴다. | `specs/2026-12-30-customer-20796-design.md` 4절 |
| `customer_edit.py` | 고객 화면의 **고치기와 끝내기**(이슈 #20796)이다. `/customers/` 아래의 POST 여섯과 고치는 판의 조각 셋(`pick`·`notes`·`sites`)을 받는다. 지금 누구의 것인지는 화면 말을 믿지 않고 쓰기 잠금 안에서 다시 정한다. 되돌릴 값은 고치기 앞뒤의 `customer_fix` 줄이라(`customer.step`·`back`) 두 번 뺀 이슈가 한 걸음씩 돌아온다. 그 값은 이 프로세스가 서명한 것만 받아, 콘솔을 다시 띄우면 만료된다. 할 일은 `meeting_sheet` 제공자의 `choose`·`undo` 로 적는다. `/assist/meet` 의 이름 저장도 `save_name` 하나로 간다 | [`console-screens.md`](console-screens.md) 「`/customers/<번호>` 고객 기록」 |
| `customer_page.py`·`web/customer.{css,js}` | **고객 하나의 화면** `/customers/<번호>`(이슈 #20796)이다. `customer_log.gather` 의 값을 그리기만 한다. 몸은 `#cu` 하나이고 `/body`(지금 값)와 `/mail`(메일을 받은 뒤)이 같은 몸을 조각으로 낸다. 메일을 받는 동안의 말은 세 형편(`wait`·`lost`·`still`)을 서버가 모두 그려 `data-cu-on` 에 적어 두고 뿌리의 `data-mail` 이 고른다. 그래서 스크립트에 화면 글이 없다. 주소와 로그에 고객 이름을 싣지 않는다. 누른 줄의 판은 서버가 종류마다 한 벌씩 `<template data-cu-tpl>` 로 싣고 스크립트가 줄의 `data-*` 를 채운다. 판이 서 있거나 보내는 중이면 몸을 갈지 않고 줄을 세워 두었다가 끝난 뒤에 간다. 바꾼 줄은 되돌리기 줄(`data-cu-keep`)이 되어 몸이 갈려도 제자리에 다시 끼운다 | [`console-screens.md`](console-screens.md) 「`/customers/<번호>` 고객 기록」 |
| `web/nameform.{css,js}` | 고객 이름 폼(`customer_page.name_form`)의 꼴, 칩, 빼기의 되묻기. 고객 화면과 google 플러그인의 `/assist/meet` 이 제 것보다 먼저 싣는다. 보내기와 닫기는 화면의 몫이다 | 없음 |
| `customer_doors.py` | **고객 화면으로 들어오는 길**(이슈 #20796)이다. 이슈 상세·회의록의 머리 줄, 「고객 고치기」·「고객 정하기」 단추(`data-cu-pick`), 비서의 메일 줄 「가온물산 기록 보기」를 그린다. 이름표가 비었거나 못 읽으면 아무것도 안 선다. 이슈 상세는 화면이 연 연결로 그 이슈 것만 읽고 회의록은 나온 것 하나만 연다(`meeting_sheet.title`). `OWN_SQL` 은 미리 지어 둔 상세의 지문에 들어 이름과 고친 것이 바뀌면 새로 짓게 한다 | [`console-screens.md`](console-screens.md) 「`/customers/<번호>` 고객 기록」 누름은 `web/cupick.js` 가 받고, 판의 몸통은 고객 화면과 함께 쓰는 `web/cupan.{js,css}` 다. |
| `teamrange.py` | **팀 번호대 상한의 유일한 자리**(이슈 #2294 판 B 3.5)다. 일곱 표(이슈·리포트·결정·첨부·할 일·로그·커밋)의 기본 상한 `CEILINGS` 와 그것에 사이트 값을 덮는 `ceilings(overrides=None)` 이 있다. 기본값은 바꾸지 않는다 — 전환 뒤 개인 번호가 상한 바로 위에서 시작한다. 다음 번호 올리기는 `tracker.bump_next_id` 다. 판 C(작업 1)가 합류 쪽을 더했다 — `ranges_of`·`joined`(설정 `team.ranges` 로 합류 판정, 서버 DB 에는 그 설정이 없어 늘 거짓)·`in_range`(순수)·`is_team_id(conn, 표, 번호)`(합류 전엔 늘 거짓)·`personal_first`·`reserve`(일곱 표를 상한+1 로, 함수 안에서만 `tracker` 를 싣는다 — 서버는 부르지 않는다)·`check_join`(어긋남 줄 목록, 빈 목록이 통과) 판 D 의 `bin/install` 4-3 단계가 `reserve` 를 불러 새 설치와 옛 DB 모두 개인 번호대 첫 번호(이슈 20001)로 올린다 — 팀 서버를 쓰지 않아도 올린다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.5 |
| `teamapi.py` | **팀 서버를 부르는 콘솔 쪽 얇은 클라이언트**(이슈 #2294 판 B 2.5). 주소는 사이트 `[team] url`(서버 사이트의 뿌리, 끝점은 그 아래 `/api/v1/`), 토큰은 `[team] token_file`(기본 `~/.watchdog/team-token` 첫 줄, 600). `call(method, path, *, json, data, ctype, query)` 이 `(코드, 사전 또는 바이트, 소문자 머리)` 를 내고 닿지 못하면 코드 0 과 `{"error": "net"}` 이다. 모든 요청에 판 머리 `X-Watchdog-Version` 과 `Authorization: Bearer` 를 싣는다 — 출처 머리 `X-Watchdog-Src` 는 콘솔 몫이라 싣지 않는다(서버의 출처는 본문 `src`). 응답마다 `teamver.observe` 가 판 상태를 고친다(몸통은 `_send`, 판 D). `check()` 가 `watchdog team check`(`bin/team`)의 몸통이고 실패마다 고칠 것 한 줄을 낸다. `check()` 끝 판 줄 — 갱신 필요면 1. 재시도와 보낼 칸은 판 C. 서버 모듈을 싣지 않는다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 2.5 |
| `teamver.py` | **콘솔과 팀 서버의 판 상태 한 자리**(이슈 #2294 판 D 3.4) — 판 머리 `headers()`(`<호환>.<발행>`), `teamapi.call` 이 응답마다 부르는 `observe`(상태 넷 `ok`·`behind`·`blocked`·`token`, 설정 `team.link` 는 바뀔 때만 쓰고 `blocked`·`token` 에 들어설 때 `team_link` 알림 한 건, `me` 는 `version.ok` 로 가른다), 띠 `band`(콘솔이 `ui.set_band_source` 로 꽂는다, 갱신 명령은 `~/.watchdog/install.json` 의 `src` — 팀 갈래는 `cd <src> && bin/install --update`, 공개는 `git pull --ff-only` 가 앞에 붙는다), `server_at_least`(새 칸을 실을지). 팀 갈래의 공개 설치(이슈 #20574)는 띠를 `updateinfo.team_case` 의 장면으로 고른다(받을 수 있음·막힘·끊김·받을 수 없음만 서고, 업데이트 화면에서는 안 선다). 망을 부르지 않는다. | `specs/2026-12-03-team-shape-pan-d-team-rules-install.md` 3.4 |
| `teamschema.py` | **팀 사본 동기화의 표와 트리거**(이슈 #2294 판 C 3.3) — 합류한 콘솔에만 깔고 서버 DB 에는 깔리지 않는다. `TABLES_SQL`(표 여섯: `sync_outbox`·`sync_applying`·`team_pending`·`team_person`·`team_fetch`·`team_conflict`)과 `ensure_tables`, `trigger_sql(ranges, readonly=)`(순수 — 서버 번호대를 숫자로 박은 `team_` 트리거 글)·`install`(한 트랜잭션에서 `team_` 트리거를 모두 지우고 새로 깐다, 떠날 때의 읽기 전용 갈아 끼우기도 같은 길)·`drop_triggers`. 보낼 칸은 트리거만 채운다 — 날 SQL 로 쓰는 자리가 많아 함수마다 심으면 다음 쓰기가 빠진다. 함께 쓰는 이슈 칸은 `SHARED_ISSUE_FIELDS` 하나(서버 `server.api.ISSUE_FIELDS` 와 같다, 시험이 잰다). 서버에 간 행의 지우기·되돌리기는 `RAISE(ABORT, GUARD_MSG)`, 임시 행을 지우면 그 행의 안 보낸 줄도 지운다. 받기·서버 먼저 넣기는 `applying(conn, label)` 안에서 쓴다 — 표지 `sync_applying` 한 행이 커밋 전에만 있어 다른 연결의 쓰기는 막지 않는다. **그 안에서 커밋하는 함수를 부르지 마라**(커밋된 표지는 다른 연결의 보낼 칸까지 막는다) — 어기면 `ApplyingCommitted` 로 넘어지고, 어느 길로 나가든 남은 표지는 지우고 커밋한다. `teamapi.call` 을 GET 아닌 메서드로 부르는 모듈 훑기도 이 표의 시험(`tests/test_team_triggers.py`)에 있다. **팀원 요청 표 셋**(이슈 #20494 판 2) — `ASK_SQL` 은 사본 `team_ask`(일지가 싣는 칸 그대로, `from_login`·`to_login`, JSON 칸 `items`·`viewers`·`files`)와 이 콘솔 장부 `ask_wait`(요청을 올린 세션이 답을 기다리는 줄 — 보낸 뒤 `ask_id`, 보내기 전 `draft_id`, 초안 줄은 부분 유일 색인으로 따로 막는다)·`ask_notice`(기한 알림을 이미 낸 표시)다. 뒤 둘은 서버가 모르는 이 콘솔 몫이라 일지에 안 실린다. 합류한 콘솔에만 서고(`TABLES_SQL` 에 붙는다), 이미 합류한 콘솔에는 `ensure_ask` 가 접속마다(`tracker._migrate`) 더한다 — `ensure_tjob` 과 같은 길이고 더하기만 한다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.3·3.11 |
| `teamapply.py` | **받은 변경을 로컬 사본에 넣기**(이슈 #2294 판 C 3.7) — 받기 페이지·보내기 응답·서버 먼저 넣기가 함께 쓴다. `apply(conn, change, ctx)` 가 변경 한 줄(판 B 2.3 꼴)을 개체별 `apply_*` 로 넘긴다. **호출자가 `teamschema.applying` 안에서 부르고, 여기서는 날 SQL 만 쓰고 커밋하지 않는다**(`tracker` 함수는 번호를 새로 매기고 문턱을 다시 걸며 몇몇은 스스로 커밋한다). 표지 안이라 `c_*_del` 트리거가 돌지 않으므로 임시 커밋을 서버 행으로 바꿀 때 그 보낼 칸 줄을 손으로 지운다. 아직 안 간 내 쓰기는 덮지 않는다 — 이슈는 `pending_fields` 의 칸, 결정은 `decision_answer` 줄이 있으면 답 칸, 통째 바꾸기(`issue_projects`·`issue_deps`)·「했다」·첨부 설명은 그 줄이 있으면 변경째 건너뛴다. 서버 `parent_id: null` 은 로컬 부모가 개인 번호면 둔다. 프로젝트·선행 연결은 팀 쪽만 바꾸고 개인 쪽은 둔다. 리포트·첨부는 메타만 넣고 본문은 `team_fetch` 줄(리포트는 열렸거나 30일 안에 바뀐 이슈면 `wait`, 그 밖과 첨부는 `lazy`). 레포·프로젝트 부딪힘(판 E 3.6 ㄱ~ㅁ)은 `reconcile_repo`·`reconcile_project` 한 자리가 고르고 `team_conflict` 에 적는다 — ㄱ 입양은 `team`·`label`·`project_id`·`enabled` 만 서버 값이고 머지 칸(`base`·`manifest_path`·`merge_redirect`·실행기 칸)은 로컬 값이다. 사람은 `team_person`, 팀 설정은 `team.srv.<키>`. 커밋 뒤 할 일(남의 답이 내 담당 이슈에 오면 `batch.resume_on_decision`, 남이 나를 담당으로 정하면 「#N 이 나에게 넘어왔다」, 남이 내 담당 이슈에 결정을 만들면 결정 알림, 남의 로그인이 낸 머지 완료 줄(`tracker.merged_log` — 머지 워커의 `MERGED_LOG_HEAD`·`MERGED_LATE_LOG_HEAD`)을 새로 넣으면 `batch.resume_on_merge(wake_self=False)` 로 내 담당 `wait:merge` 대기자만 깨우기 — 판 5 결함 1. 같은 줄은 push 축에서도 쓰인다 — 머지 큐 행이 없는 이슈의 확인 대상 머지는 이 줄의 sha 이고(`batch._remote_merge`), 그 커밋이 이 체크아웃에 아직 없으면 안 실린 push 로 읽는다, 이슈 #2398)은 `Ctx.after` 에 쌓고 `run_after` 가 한다 — 로컬 값이 실제로 바뀐 때만 쌓으므로 겹쳐 받은 변경은 또 부르지 않는다. **팀원 요청(이슈 #20494 판 2)**: 일지의 `ask` 줄은 `apply_ask` 가 사본 표 `team_ask` 에 넣는다(키가 이슈 번호라 `_upsert` 를 못 쓴다, JSON 칸은 글로) — 공이 넘어왔고 내 쓰기가 되돌아온 줄이 아니면 `Ctx.after` 에 `ask_turn` 을 쌓는다. 서버 일지가 한 묶음을 한 페이지에서 가르지 않고 `ask` 줄을 묶음의 마지막에 쓰므로 `run_after` 는 커밋 뒤에 `team_ask` 행을 보고 같은 번호의 `notify`·`notify_decision`·`resume` 을 건너뛴다(요청 알림은 `ask_turn` 하나, M-3). 공이 물은 사람(나)에게 돌아온 `ask_turn`(답·되물음·답하지 못함)은 알림 뒤 `batch.resume_on_ask` 로 기다리던 이슈를 이어 간다 — 요청 이슈를 깨우는 길은 이것 하나다. **저절로 뜨는 초안(판 3)**: `run_after` 는 공이 받은 사람(나)에게 넘어온 `ask_turn` 이면 알림 뒤 `askdraft.offer_auto` 를 부르고(판정을 지나면 `queued` 행 하나), 실패해도 받기를 깨지 않는다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.7 로그의 쓴 사람(`by`)은 `issue_log.by_login` 에 담는다(`apply_log_row`, 이미 있던 줄은 `fill_log_by` 가 빈 칸만 채운다, 이슈 #20519). |
| `teamsync.py` | **팀 사본 동기화의 바탕**(이슈 #2294 판 C) — 설정 키(`team.login`·`team.pc`·`team.epoch`·`team.state`·`team.down_until`·`team.backoff`·`team.resync`·`team.last_push` …)와 `setting`·`set_setting`(커밋한다 — 열린 트랜잭션 안에서 부르지 마라)·`now_str`(시각 비교는 모두 이것을 지난다, 시험이 `now` 를 넘긴다). 서버 요청은 `api()` 를 지난다 — `teamapi.call` 에 세대 머리 `X-Watchdog-Epoch` 를 싣고 JSON 은 **얼린 바이트 그대로** 보낸다(서버 `op_id` 지문이 날 본문 sha256). 실패 응답의 갈래는 `on_http_fail()` 한 자리다 — 0·5xx 는 끊김 표시(`mark_down`, 5·10·20…300초, 503 은 `Retry-After`), 401·426 은 거절 표시(`on_refused`, 10분 뒤 다시 본다), 410 `epoch_changed`·409 `cursor_ahead` 는 `team.resync='1'`, 그 밖은 `"http"`(부르는 쪽이 줄을 막는다). `can_talk` = 합류 + 거절 없음 + 끊김 기한 지남 + 사본 DB 아님. 사본 DB(`is_copy` — 연결의 DB 가 `~/.watchdog/tracker.db` 가 아니고 서버가 루프백이 아니다, 잣대는 도메인 길과 같은 `teamapi.is_copy`)면 `api` 도 `run_cycle` 도 서버를 부르지 않는다(이슈 #20029). **이 모듈이 바탕 함수의 주인이다** — 뒤 작업(스레드·`remote_first`·담당 문턱·합류)은 덧붙이기만 한다. **`team-sync` 스레드**(작업 5)는 콘솔 `main()` 이 `_local_queue()` 다음에 띄운다(합류 전에도 — `run_cycle` 이 `"off"` 로 돈다). 한 바퀴 `run_cycle(conn, now=)` 의 차례는 거절(`team.recheck_at` 이 지나면 `probe_me` 의 `GET /me` 한 번 — 부르기 전에 다음 확인을 10분 뒤로 옮기고, 풀리면 같은 바퀴에서 쌓인 보낼 칸을 보낸다. `recheck_now` 가 지금으로 당긴다) → 다시 받기 표시(`teampull.resync`, 보내기보다 먼저 본다) → 끊김(망 0번) → `teampush.push_once` → 받기(보낸 직후·「지금 맞추기」·`PULL_EVERY` 30초) → `teampull.fetch_due`. 바퀴 사이는 `_WAKE.wait(POLL_SEC=2)` — 콘솔 POST 요청 끝(`do_POST` 의 `finally`)이 `wake()` 로 끊고, `POST /team/sync`(`watchdog team sync`)가 `request_sync()` 로 다음 바퀴에 받게 한다. 바퀴의 예외는 `traceback` 만 남기고 고리는 죽지 않는다. **서버 먼저**(작업 6)는 `remote_first` 한 자리다 — 호출자 연결이 트랜잭션 안이거나 거절·끊김 표시면 망을 부르지 않는다(상한 JSON 5초·본문 30초). 팀 판정은 `judge`(조각은 늘 거짓, 개인 이슈 고치기 뒤 `note_gained`), 부모 상속은 `inherit`. 팀 이슈 만들기는 `tracker.create` 가 `create_remote`(→ `Created`·`Pending`(`team_pending`)·`NotTeam`)를 부르고, 결정·리포트·첨부는 `send_first`(요청은 `teampush.build_request`) → `apply_*_created`(표지 안 넣기) → `body_written`(본문을 못 쓰면 지우지 않고 `team_fetch` 를 `wait` 로), 못 닿으면 임시 행의 보낼 칸 줄에 같은 `op_id`·본문을 얼린다(`freeze`). **담당 규칙**(작업 8)은 `launch_gate` 한 자리다 — `coord._call_locked`·`codesend.send`(이어 깨우기)·`issues.handle_relay_issue_api` 가 부르고, ㄴ 부딪힘 키는 사람 발사도 거절, 담당이 나면 통과, 사람 발사 표지 안이면 넘겨받는다(`conn=` 을 받으면 커밋하지 않는다). 판정 `launch_check` 와 쓰기 `take_over`(담당이 아직 판정 때 값일 때만 쓴다)로 갈라, `dispatch.run_claude`·`resume_claude(issue_id=)`(합류 안 했거나 팀 번호대가 아니면 이 모듈을 싣지 않는다)는 발사가 성공한 뒤에만 넘겨받는다(이월 결함 7). 표지(`manual_launch`·`in_manual`·`carry_manual`)는 `tracker` 의 스레드 지역 자리를 그대로 잇고 입구는 `tracker.manual_entry` 로 감싼다. 자동 일의 고르는 조회는 `mine_clause`(SQL)·`is_mine`(한 이슈)으로 내 담당만 본다 — 부르는 쪽은 합류 판정이 앞선 `tracker.mine_clause`·`is_mine` 을 쓴다. 발사가 이슈를 싣는지는 `tests/test_team_launch_scan.py` 가 훑는다. **상태**(작업 10)는 `status(conn)` 한 벌이다 — `/team`·이슈 목록 머리 한 줄(`issues.team_line`)이 읽는다(`state`·`state_label`·보낼 것·막힌 줄·올라갈 차례·부딪힘·서버에 없는 기록·남은 팀 이슈 번호·`warn`). 읽기만 한다. **합류·떠나기**(작업 11)는 `join`·`leave` 다. `join` 은 `GET /me` → 같은 사람·같은 번호대면 다시 합류(`check_join` 을 건너뛰고 커서·보낼 칸·`team.caught_up` 을 잇는다), 아니면 `teamrange.check_join` 이 어긋나면 아무것도 안 쓴다 → `ensure_tables`·`install`·설정 한 커밋(합류 판정 `team.ranges` 가 마지막) 따로따로 → 첫 받기는 `teampull.pull_once`(첫 합류는 조용히). `leave` 는 `team.state='left'` 와 읽기 전용 트리거, `purge` 는 수·바이트를 먼저 내고 안 보낸 줄이 있으면 `drop_unsent` 없이 거절, 지우기는 `teamschema.applying` 한 커밋 뒤 파일(받기 커서도 걷어 다시 합류하면 처음부터 받는다). **머지 문턱**(작업 13)은 `merge_refusal(conn, iid, repo_key)` 다 — `merge_queue.handle_request_api` 가 합류 판정(`teamrange.joined`) 뒤에만 싣고 불러, 팀 레포(`repo.team=1`)에 개인 번호대 이슈(`teamrange.personal_first("issue")` 이상)로 오는 등록을 쓰기 전에 400 으로 막는다(`tests/test_team_merge_gate.py`). **팀 행 요약**(작업 12)은 `digest(conn, ranges)` 다 — 일곱 표와 팀 프로젝트 연결(키로)·팀 선행의 팀 번호대 행을 함께 쓰는 칸만(로그는 출처까지, 각자 칸 제외, NULL 과 빈 글은 같게) sha256 하나로 낸다. 서버 DB 에는 `team.ranges` 가 없어 번호대를 받는다 — 끝에서 끝 `tests/live/sync-e2e.sh` 가 콘솔 A·B 와 서버를 이 값으로 견준다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.2·3.4·3.5·3.6·3.8·3.9·3.12 |
| `teampush.py` | **보내기**(이슈 #2294 판 C 3.4·3.5) — `push_once` 한 회차가 보낼 칸 줄을 이슈마다 `id` 차례로 보낸다(미룬 줄을 뒤 줄이 앞지르지 않는다). `issue` 줄은 접어(`fold_issue`) 바뀐 칸의 지금 값을 한 번에, `decision_state`·`issue_projects`·`issue_deps` 도 접는다. JSON 본문은 처음 보낼 때 맨 앞 줄 `body` 에 **얼려** 다시 보낼 때 같은 바이트·같은 `op_id` 로 보낸다(갈림 F4). `[결정 필요]` 로그 줄은 결정이 `log_text` 로 접어 가거나 `HOLD_LOG_SEC`(10초)가 지날 때까지 붙든다(F3). 요청 짓기는 `build_request` **한 자리**다(서버 먼저 만들기·올리기도 부른다). 로그(와 결정에 묶여 가는 로그)·이슈 만들기의 출처는 `teamsync.wire_src` 를 지나 **기계 detail 을 버린다** — `session`·`direct` 의 detail 과 `tracker 직접 호출 <파일>:<줄> · cwd <경로>`·홈 경로가 든 detail 은 빈 글로 가고(갈래는 간다), 로컬 로그는 서버 행을 받아 같이 빈다(최종 리뷰 I1). 2xx 는 `teamapply` 의 넣기로 맞추고(줄을 먼저 `done` 으로 — 넣기가 그 칸을 건너뛰지 않게) 임시 행은 `renumber_log`·`renumber_decision`·`renumber_report`·`renumber_file` 이 서버 번호로 바꿔 단다(`applying` 안, 참조 칸 `RENUMBER_REFS`·보낼 칸 `row_id`·대응표 `migrate_map`, 디스크 옮기기는 커밋 뒤, 받기가 서버 행을 먼저 넣었으면 임시 행을 지우되 사람의 답은 옮긴다, 리포트의 「했다」는 같은 차례의 서버 할 일로 옮긴다). 409 `already_answered`·`not_open` 은 서버 행으로 덮고 내 답이 졌으면 알림 + 「답 경합」 로그, 그 밖 4xx 는 그 줄만 `held`(기대는 뒤 줄 — 같은 결정의 답·상태, 같은 첨부의 설명, 같은 리포트의 할 일 — 만 막는다, 알림 한 건). 받기가 보호하던 줄(`issue`·`decision_answer`·`todo`·`file_meta`·`issue_projects`·`issue_deps`)이 막히면 `GET /issues/<id>` 로 그 이슈를 다시 받아 서버 값을 되돌린다. `/team` 의 손 둘은 `retry`·`drop_and_refetch`. 개인 레포의 커밋은 보내지 않고 접는다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.4·3.5·10 |
| `teampull.py` | **받기**(이슈 #2294 판 C 3.7) — `pull_once` 가 `GET /changes?after=<team.cursor>&limit=200` 을 `more` 가 거짓일 때까지 받는다. **한 페이지 = 한 트랜잭션**(`teamschema.applying` 안에서 `teamapply.apply` 로 모두 넣고 `team.cursor`·`team.head` 를 함께 커밋) — 커서는 `MAX` 로만 올라가 합류 CLI 와 스레드가 겹쳐 받아도 안전하다. 넣은 뒤 할 일은 커밋 뒤 `run_after`. **첫 따라잡기는 조용하다** — `team.caught_up` 이 서기 전에는 할 일에서 `fetch` 만 남긴다(옛 이력이 결정 알림을 쏟거나 옛 답으로 세션을 다시 띄우지 않게). 표지는 `more` 거짓까지 다 받은 때 처음 선다. 410 `epoch_changed`·409 `cursor_ahead` 뒤(`team.resync='1'`, 보내기는 쉰다) `resync` 가 커서 0 부터 모두 덮어 받고 서버에 없는 팀 번호대 행을 `team.orphans`(JSON `{"issue": [번호…], "<표>": 개수}`)에 적고 그대로 둔다 — 도중에 끊기면 표시가 남아 다음 바퀴가 다시 한다. 본문은 `team_fetch` 줄 — `fetch_due` 는 `wait` 줄을 바퀴마다 5개까지(디스크에 같은 sha 의 본문이 있으면 받지 않고 `done`), `fetch_now(conn, kind, id)` 는 화면이 열 때(첨부·옛 리포트는 `lazy` 라 이때 처음, 끊김 동안은 기다리지 않고 거짓). 받은 바이트는 줄의 sha 와 머리 `X-Report-Sha256`·`X-File-Sha256` 에 대조해 다르면 쓰지 않고 `bad`. 리포트에 묶음(`bundle_files>0`)이 있으면 본문 뒤에 `GET /reports/<rid>/bundle` tar 도 받아 서버 올리기와 같은 검사(`issue_report.unpack_bundle` — `unpack_upload` 와 한 벌)로 `bundle_dir` 에 푼다(판 5 결함 2). 묶음이 실패해도 본문은 남는다 — 끊김은 줄을 `wait` 로 두고, 검사 거절·받을 수 없는 응답은 `bad`, 디스크 쓰기 실패는 `wait`(다음 바퀴가 묶음만 다시 받는다), 알림은 리포트마다 한 번(`team_bundle:<rid>` dedup). **넣기가 실패한 페이지는 되돌리고 끊김 표시와 `team` 알림 한 건(같은 커서 30일 dedup)** — `mark_down` 이라 다시 시도는 끊김 미루기(5…300초)를 따르고 `/team` 이 10분 뒤 경고 색이 된다. 같은 커서의 재실패는 `team.pull_fail` 이 알림을 부르지 않게 막고(원장에 dedup 행이 쌓이지 않게), 넣은 페이지가 그 표지를 지운다(이월 결함 2, 판 D). 서버에는 `GET` 만 낸다. | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.7 `fill_log_by` 는 쓴 사람 칸이 생기기 전에 받은 로그를 일지를 다시 읽어 한 번 채운다(자리 `team.log_by`, 다 채웠으면 `done`, 이슈 #20519). 채우기 전의 빈 칸은 남의 줄로 치지 않아 발사문에 맨글로 실린다. |
| `teampromote.py` | **팀으로 올리기**(이슈 #2294 판 C 3.6, 작업 6d 의 몸통) — 개인 번호 이슈를 서버의 새 팀 이슈로 올리고 옛 번호를 안내 행으로 봉한다(`migrate.seal_one`, `sealed_link` 가 로컬 경로 `/issues/<새 번호>` 를 돌려준다). 차례(`promote`)는 `team_pending` 의 같은 `op_id`·같은 바이트로 만들기(처음 요청이 닿았으면 서버가 `replayed`) → 만들기 본문 뒤로 바뀐 칸 고치기 한 번(`_send_edits_since`) → 로그 → 결정(+답·상태) → 리포트 → 첨부 → 할 일의 「했다」 → 팀 레포 커밋. 기록 한 행마다 `op_id` = `<pc>-p<옛 번호>-<표>-<옛 행 id>` 라 끊겨도(`TeamPromoteBroken`) 다시 부르면 이어진다(`state='promoting'`, 받은 새 번호는 `new_id`). 옛 → 새는 대응표(`log`·`decision`·`report`·`file`·`todo`). 자동 올리기 둘 — `auto_pending`(스레드 바퀴마다 다섯 건까지, 팀 조건이 사라지면 줄을 지우되 서버에 새 팀 이슈를 이미 만든 줄(`new_id`)은 마저 올리고(판 5 결함 5), 사람 확인이 없는 줄은 산 세션이 묶였으면 건너뛰고 `confirmed` 표시가 선 줄은 기다리지 않는다)과 `promote_now`(팀 조건 인박스 조각을 띄우기 직전, `inbox.handle_launch`). 끊김·5xx·거절은 줄을 `wait` 로 두고, 영구 4xx·응답 꼴 틀림·옛 본문 파일 없음은 `held`(오류 글)로 막고 `team` 알림 한 건. 조각이 이슈가 될 때 줄을 넣는 것은 `teamsync.on_idea_promoted`(`tracker.promote` 뒤, `promoted_from` 을 싣는다). 사람 확인 입구(작업 7)는 `refusal`(합류 → 번호대 → 팀 조건 → 확인 → 세션 출처 차례, 빈 값이면 통과 — 산 세션은 거절 까닭이 아니다, 이슈 #20080)과 카드 재료 `preview`·`offer` 이고(미리 보기는 상세 첫 그림이 아니라 카드 조각 `GET /issues/<id>/promotecard` 만 셈한다 — 판 5 결함 7), 부르는 곳은 콘솔의 `POST /issues/<id>/promote`(`issues.handle_promote` — 이슈 상세 카드와 `bin/issue promote --yes` 가 같이 쓴다) 하나다. `promote_now` 는 이미 봉한 이슈면 그 새 번호를 돌려준다. **산 세션이 있어도 올린다(이슈 #20080)** — 사람이 한 번 확인하면(카드, 또는 세션이 `bin/issue-promote-ask` 로 올린 결정에 사람이 화면에서 고른 「올린다」 — `promote_ask` 로컬 표가 올리기 결정을 가르고 `promote_on_answer` 가 `tracker._src_now()` 의 web·세션 없음·`user`·보기 0 일 때만 확인으로 친다) 올린 직후 옛 번호의 산 세션·마지막 발사분 행을 새 번호에 복사하고(`rebind_after_promote`, `origin='promote'` — `launch` 가 아니다) 잠금 밖에서 소켓으로 새 번호 안내를 넣는다(`announce_live`, 안내 글은 `NEW_NUMBER_NOTE`). 끊기면 줄에 `confirmed` 표시를 남겨 동기화 바퀴가 산 세션을 기다리지 않고 잇는다. 옛 번호로 친 CLI 쓰기는 `sealfwd.py` 가 새 번호로 넘기고, 브랜치 커밋의 옛 접두는 `commitfix.py`(`bin/commit-renumber <옛> <새>`)가 고치며 `merge_queue.handle_request_api` 가 팀 레포에서 `promoted_from` 이 옛 번호를 가리키는데 접두가 남은 브랜치의 등록을 400 으로 막는다. **세션은 묻지 않고 올린다**(이슈 #20092): 세션의 `issue-promote-ask` 는 site 설정 `[team] promote_without_asking`(빼면 켬, `auto_on`)이 켜져 있고 올라갈 것 전부(미리 보기 자리에 리포트 본문·첨부 내용까지, `secret_count`)에 비밀값(scrub 패턴과 이 머신의 실제 값 `secret:value`)이 안 걸렸으면 결정 없이 그 자리에서 올리고(`auto_check` → `promote_auto`, 옛 번호에 「묻지 않고 올린다」 로그와 걸린 수) `promoted #옛 → #새` 와 `commit-renumber`·`merge-request` 두 명령을 낸다. 끊기면 줄에 `confirmed='auto'` 를 적어 바퀴가 이어 올리고 CLI 는 503 으로 「새 번호 알림을 기다려라」를 찍는다. 설정이 꺼졌거나 비밀값이 걸리거나 16MiB 를 넘어 다 못 훑은 파일이 있으면 지금처럼 결정을 올린다(까닭이 배경 첫 줄). 막힌 줄(`held`)에는 결정도 올리지 않는다(사람이 카드에서). 팀 규칙 1에 이 예외가 적혀 있다. 홈 경로·사용자 이름·고객사 이름은 거의 모든 개발 이슈에 걸려 막지 않는다(결정 20092.1). | `specs/2026-12-03-team-shape-pan-c-sync.md` 3.6 |
| `sealfwd.py` | **봉한 옛 번호로 친 CLI 쓰기 넘기기**(이슈 #20080)다. 팀으로 올려 봉한 개인 번호(`migrate_map` kind `seal`, `url` 이 이 콘솔의 `/issues/<새 번호>`)로 CLI 출처(`X-Watchdog-Src: cli:<이름>`) `POST /issues/<옛>/<뒤>` 가 오면 `console.Handler._forward_sealed` 가 `self.path` 를 새 번호로 갈아 끼우고, `end_headers` 가 응답 머리 `X-Watchdog-Forwarded: <옛>><새>` 를 싣는다. `/issues/<n>` 자체·GET·화면 폼(`web`)은 넘기지 않는다. CLI 는 `config.cli_request` 안의 `cli_forward_note` 가 stderr 에 안내 한 줄을 찍는다. 302 를 따라가는 CLI(`urlopen`)는 머리를 잃으므로 넘긴 요청의 리다이렉트 `Location`(콘솔 앱 경로)에 `fwd=<옛>-<새>` 를 잇고(`send_header` 의 `_forward_location` 한 자리) `cli_request` 가 최종 주소의 그 표식으로 같은 안내를 한 번 찍는다. | `specs/2026-12-08-promote-live-20080-design.md` |
| `commitfix.py` | **옛 번호 커밋 접두 고치기**(이슈 #20080)다. 팀으로 올린 이슈의 브랜치에 남은 `[#옛 번호]` 접두를 새 번호로 바꾼다. `renumber_subject` 는 제목 머리 접두(`commits.ISSUE_PREFIX_RE` 가 맞춘 자리) 안의 정확히 옛 번호인 `#옛` 만 바꾸고(꼬리·다른 번호·`Revert` 따옴표 안은 그대로), `stale_commits` 는 `<base>..<branch>` 의 옛 접두 커밋을 세며, `renumber` 는 작업 트리가 깨끗할 때만 `git filter-branch --msg-filter`(자기 자신 `--msg-filter` 모드를 부른다)로 다시 쓰고 `refs/original/` 백업 ref 를 지운다(트리 그대로, 커밋 id 만 바뀐다). 부르는 곳은 `bin/commit-renumber <옛> <새> [--base <ref>]`(기준은 등록 머지 저장소에서 찾는다)와 `merge_queue.handle_request_api` 의 팀 레포 문턱(`_stale_prefix_refusal`) 둘이다. | `specs/2026-12-08-promote-live-20080-design.md` |
| `team_page.py` | **`/team` 팀 동기화 상태 화면**(이슈 #2294 판 C 3.10) — `render(conn, token=, msg=)` 가 `teamsync.status` 한 벌을 그린다(상태 알약과 무엇을 하라는지 한 줄, 서버·나·세대·순번과 커서·마지막 받기와 보내기·보낼 것·남은 팀 이슈 번호, 막힌 줄·올라갈 차례·부딪힘·서버에 없는 팀 기록). 읽기만 하고 망을 부르지 않는다. `handle_post(action, form)` 은 `POST /team/held` 의 단추 넷 — `retry`·`drop`(`teampush.retry`·`drop_and_refetch`)·`raise`(올리기가 막힌 `team_pending` 줄을 `wait` 로)·`sync`(`teamsync.request_sync`). 콘솔만 싣는다. | [`console-screens.md`](console-screens.md) 「`/team` 팀 동기화 상태와 팀·담당 표지」 |
| `relayproto.py` | **도메인 길 중계의 공용 부품**(이슈 #2294 판 F)이다. 서버(`server/relay.py`)와 콘솔(`relay_client.py`)이 한 벌을 나눠 쓰고 `console`·`issues`·`ui`·`codeview`·`plugin_registry` 를 싣지 않는다(`tests/test_server_boundary.py`·`test_layer_boundary.py`). RFC 6455 의 일부만 짓는다 — 핸드셰이크 `Sec-WebSocket-Accept`, 이진 프레임, 클라이언트 쪽 가림, ping·pong·close(확장·조각 메시지 없음). 중계 프레임은 `[종류 1바이트][스트림 4바이트][내용 ≤64 KiB]`(1 `REQ`·2 `REQ_BODY`·3 `REQ_END`·4 `RESP_HEAD`·5 `RESP_BODY`·6 `RESP_END`·7 `CANCEL`·8 `WINDOW`, 넘으면 close 1009). 흐름 조절은 스트림마다 방향마다 창 512 KiB 이고 써 넘긴 바이트 256 KiB 마다 `WINDOW` 를 보낸다(`Credit`·`Acker`). `REQ` 는 HMAC-SHA256 으로 서명한다(`sign`, 시각 없이 스트림 번호 증가로 되풀이를 막는다). 브라우저 머리 가운데 `Cookie`·`Authorization`·`X-Forwarded-*`·`X-Real-IP` 같은 것은 `request_headers` 가 지우고 응답에서도 `Set-Cookie` 같은 머리를 지운다(`REQ_DROP`·`RESP_DROP`). 넘길 수 있는 요청줄·머리·본문 길이의 꼴(`req_clean`·`body_len`)은 서버가 넘기기 전에, 콘솔이 받은 뒤에 같은 함수로 잰다 — 서버가 더 넓게 넘기면 콘솔의 거절 셈(세 번이면 연결을 닫는다)으로 손님이 주인의 연결을 끊는다(이슈 #20059 판 4). 시험 `tests/test_relayproto.py`. | [`deploy.md`](deploy.md) 「도메인으로 열기」, `specs/2026-12-03-team-shape-pan-f-outside-path.md` 3.2·3.4·3.5 |
| `isolate.py` | **격리 머리 한 벌**(이슈 #20059 판 1)이다. `csp(front)` 는 `allow-same-origin` 없는 sandbox 와 표가 든 바깥 앞부분만 여는 `connect-src`·`frame-src`·`form-action` 을, `cors_headers(names)` 는 `Access-Control-Allow-Origin: *` 와 응답 머리 이름 전부의 공개 목록을 낸다. 중계로 온 `/screen/`(콘솔 `screen_response`)이 쓰고 판 2 의 `/show/` 도 쓴다. CORS 는 표로 온 요청의 응답에만 붙는다(`console.Handler._send_bytes` — 표는 `tlsserve.relay_ticket` 이 `RelayAddr` 요청에서만 읽는다). 시험 `tests/test_isolate.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.1·4.2·4.5 |
| `seelook.py` | **결정 카드의 주소를 올리기 전에 열어 보기**(이슈 #20827)다. `targets` 가 카드 글에서 격리 문서와 이 머신의 포트 주소를 고르고, `look` 이 `diff-report/capture look`(Node Playwright, 폰 폭)을 부르고, `gate` 가 막을 글과 알릴 줄을 가른다. `bin/issue-ask`·`bin/issue-log` 가 `stop_if_bad` 한 줄로 쓴다. DB 를 열지 않는다. 시험 `tests/test_seelook.py`. | `docs/console-screens.md` 「카드를 올리기 전 점검」 절 |
| `showkept.py` | **지워진 `/show/` 등록을 커밋에서 되살리기**(이슈 #20827)다. `find(행)` 이 워크트리 경로를 저장소 안 경로로 바꾸고 그 워크트리의 마지막 커밋(이름이 같은 가지, 없으면 머지의 둘째 부모, 그것도 없으면 연 때까지의 커밋)에서 보통 파일만 꺼내 보관 자리(`~/.watchdog/cache/show-kept`)에 둔다. `showreg` 가 대상이 없을 때 부른다. 보관 자리는 지워도 다시 꺼낸다. 시험 `tests/test_showkept.py`. | `docs/console-screens.md` 「세션이 보여 주는 것」 절 |
| `showreg.py` | **`/show/` 등록 표**(이슈 #20059 판 2)다. 콘솔 DB 표 `show`(열쇠·종류·대상·작업 폴더·이름·이슈·세션·만든 때·마지막으로 연 때, 포트 행의 첫 경로 `sub`)를 읽고 쓴다. `register` 는 폴더·파일이면 허용 자리(등록된 저장소와 워크트리, `JOBS_ROOT` 아래 하위 폴더와 `JOBS_ARCHIVE_ROOT`, `PROOF_ROOT`, 리포트 서빙 자리 `SERVED_ROOT`)만 받고 저장소·잡 폴더 뿌리는 거절한다. `http(s)://` 면 `check_port` 가 이 머신(풀린 주소가 **모두** 이 머신 것일 때만 — 프록시는 검사한 그 IP 로만 잇는다)·거절 포트(관제소·사본 콘솔·팀 포털·code-server·터미널)·내 계정 프로세스·`/proc` 에서 읽은 작업 폴더·관제소 탐침을 차례로 본다. 열 때마다 `check_live` 가 대상이 살아 있나(`down`·`moved`·`gone`·`far`)를 보고 결과는 열쇠마다 10초 캐시(`check_live_cached`, 문서 요청은 `fresh=True`). 열쇠는 `secrets.token_hex(16)`, 같은 대상이면 있던 열쇠, 30일 안 연 행은 `purge`. `handle_api` 가 `POST /api/show/<register|list|off>`(콘솔 `_post_api_show`)를 받는다. `first_sub`·`app_path`·`public_url` 이 첫 경로까지 이은 주소를 짓고(경로를 안 주면(None) 행이 기억한 `sub`, 빈 글이면 뿌리 — 등록 응답은 방금 준 경로 그대로다. 앞부분을 벗어나는 경로는 뿌리로 바꾼다), `share_url` 은 팀 서버 포털의 확인 화면 주소(`<[team] url>/share?key=&path=&name=`)를 짓는다(판 4). 포털의 꼴 검사(`server/share.py` `check_target`)를 늘 지나는 값만 낸다 — 못 지나는 첫 경로면 포트는 뿌리로, 파일은 빈 값이다. 팀 서버가 없어도 빈 값이다. `find_target` 은 대상 글자로 행을 찾고(`/offsite/` 안내 화면), `card_refusals` 는 결정 카드 글 속 이 머신 포트 주소를 등록해 보고 못 연 것을 까닭과 함께 낸다(`issues._cli_decision_refusal` 의 CLI 결정 검사, 판 3). 둘 다 행이 있어도 `check_live` 가 빈 값일 때만 그 행을 쓴다 — 꺼졌거나 다른 폴더가 물려받은 포트는 다시 등록할 몫이다. 시험 `tests/test_showreg.py`·`tests/test_show_cli.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 · `docs/console-screens.md` 「세션이 보여 주는 것」 절 |
| `showpage.py` | **「보여 주는 화면」 `/show`**(이슈 #20059 판 4)다. `render_page` 가 등록한 것을 한 줄씩 그린다 — 이름(새 탭으로 연다), 종류, 이슈, 등록한 때, 마지막으로 연 때, 「팀에 보여 주기」(`showreg.share_url`, 팀 서버가 없거나 포털이 받지 않는 파일 이름이면 안 선다), 「끄기」. `handle_off` 는 `POST /show`(폼 토큰, 칸 `key`, 303)의 몸통이다. 여기서 남에게 켜지는 것은 없다 — 공유는 사람이 포털에서 「허용」을 눌러야 켜진다. 정확 경로만 받고(`/show/` 아래는 `showroute`), 손님은 `console.Handler._guest_refused` 가 먼저 404 로 끊는다. 입구는 메뉴 「도구 모두」의 「세션」 옆(`ui.DRAWER_EXTRA`)이다. 시험 `tests/test_showpage.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.7 |
| `repohome.py` | **저장소의 집을 보고 옮긴다**(이슈 #20676). 집은 머지가 도는 PC(`repo.home`)다. `bin/pc home` 이 `POST /api/pcs/home` 으로 부르고, 콘솔이 옛 집의 머지 잠금을 쥔 채 적는다. 옛 집이 작업자면 창구의 `home`(`hold`)을 이어 둔 동안 그 PC 가 잠금을 쥔다. 도는 머지나 집힌 요청이 있거나, 새 집에 기준 브랜치가 없거나 손댄 것이 있거나, push 하는 저장소인데 원격에 못 밀면(시늉만 한다) 한 문장으로 거절한다. push 하는 배치 세션이 관제소 PC 에서만 되는 저장소와 push 세션이 살아 있거나 떴는지 모르는 저장소는 못 옮긴다. 관제소 저장소와 배포 명령이 있는 저장소도 옮길 수 있다. | 모듈 docstring |
| `mergehome.py` | **머지가 도는 PC 를 따라간다**(이슈 #20676). 집(`repo.home`)이 이 PC 면 아무것도 안 한다. 작업자면 워커 띄우기·직접 push·받기를 부탁(`merge_spawn`·`git_push`·`git_fetch`)으로 시키고, 도는 중인가는 창구의 `home` 에 물어 짧게 기억한다. `not_here` 는 머지 잠금을 쥔 워커가 DB 의 집을 다시 읽는 막이다. 집의 워커가 남의 브랜치를 읽기 직전에는 `fresh` 가 콘솔의 `POST /api/gather/fresh`(`handle_api`)를 불러 관제소가 원천에서 받아 집으로 보내게 한다. 수리 세션, 기다리던 이슈 깨우기, 세션과 플러그인의 머지 훅은 집이 요청의 끝 상태와 한 트랜잭션에 `setting` 에 적고(`debt`, `merge.owed.*`, `merge_worker._owes`) `POST /api/gather/owed` 로 찌르면 관제소가 `merge_worker --owed` 로 하나씩 집어 한다(`pay`). 못 찌른 것은 5분 점검이 하고 두 번 하지 않는다. 집이 안 닿으면 그 저장소만 「머지가 섰다」이고 5분 점검이 다시 깨운다. 배포 명령이 있으면 배포도 할 일이다. 따로 도는 `merge_worker --owed` 가 관제소 체크아웃을 당겨 배포하고, 밀리거나 죽으면 알린 뒤 배포가 끝나면 기다리던 집의 워커를 깨운다(`wake_after_deploy`). 워커의 실패·보류 알림도 할 일(`notify`)로 관제소가 보낸다. | 모듈 docstring |
| `showhost.py` | **작업자 PC 가 `/show` 로 내주는 쪽**(이슈 #20676)이다. 부탁 `show_add` 로 제 것을 재어 `run/show/<열쇠>.json` 에 적고(`add`·`drop`), 창구의 `show`(파일, 폴더 목록, 포트의 바이트)와 `place`(저장소 밖 자리)는 적어 둔 열쇠와 이 PC 의 허용 자리만 열 때마다 다시 재어 낸다. 관제소는 열쇠와 상대 경로만 보내고 뿌리와 포트는 여기 적힌 것에서 온다. 막이는 `showreg`·`fileview` 의 함수를 그대로 쓰고 DB 는 안 연다. | 모듈 docstring |
| `showroute.py` | **콘솔 `/show/<열쇠>/…` 라우트**(이슈 #20059 판 2)다. `split` 이 열쇠(`showreg.KEY_RE` 꼴만)와 나머지를 가르고 `front` 가 표가 든 바깥 앞부분(중계)·`Host` 꼴(직접)을 짓는다. 폴더·파일은 콘솔이 직접 읽어 내고(`fileview.resolve_under`, 비밀 이름·심링크·`.git` 404, 정적 웹 형식과 mp4 구간 응답, 마크다운은 HTML 로 렌더 — 형식 밖 실제 파일은 404 글로 「파일은 있다」를 가른다, 이슈 #20180 · HTML 에는 머리 첫 자리에 메모리 저장소 대역 `web/showstore.js` 를 `showproxy.inject_tag` 로 끼운다, 이슈 #20166 · index.html 없는 폴더(`…/`)는 `listing_page` 가 그림 넘겨 보기·썸네일 모음·이름 목록으로 낸다, 이슈 #20398), 포트는 직접 주소로 왔으면 그 서버로 302, 표로 왔으면 `showproxy.forward` 로 넘긴다. **모든 응답이 `isolate.csp(front)` 를 단다**(200·302·404·413·502·JSON 포함 — 빠지면 `console.Handler._send_bytes` 가 표 응답을 글 없는 404 로 접는다). 대상이 죽었으면 문서 요청에는 이슈 링크가 든 502 화면(`fail_page`), 딸린 파일에는 짧은 502. 손님(`tlsserve.relay_guest`, 판 4)에게는 까닭 한 줄만 낸다 — 손님에게 열린 콘솔 주소는 이 라우트뿐이고 그 밖은 `console.Handler._guest_refused` 가 먼저 404 로 끊는다. `POST` 는 중계로 왔고 표가 있는 요청만(본문 32 MiB, 보기 공유의 `POST` 는 팀 서버가 막는다). 시험 `tests/test_showroute.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 |
| `showproxy.py` | **등록한 서버의 대리**(이슈 #20059 판 2)다. 등록한 이 머신 서버를 콘솔이 대신 물어 준다. 쿠키는 브라우저에 안 보내고 (열쇠, 보는 사람 `X-Watchdog-Relay-Viewer`) 마다 콘솔 메모리 `Jar` 에 두며 12시간 안 쓰면 사라진다. 이름과 값이 4096바이트를 넘는 쿠키는 받지 않는다. 쿠키 글자는 윗 서버가 준 것도 문서가 쓴 것도 바이트 꼴 하나(`_wire`)로 쥔다 — 문서가 쓴 한글은 UTF-8 로 가고, 서버가 준 한글은 받은 바이트 그대로 돌아간다(이슈 #20127). 주인과 손님은 자리가 따로고, 손님 자리는 등록 하나에 64개까지(넘으면 쿠키와 저장소가 빈 손님 자리, 상태만 든 자리, 앱에 `POST` 한 자리 차례로, 같으면 오래 안 쓴 것부터 버린다), 저장소 한 칸에 열쇠 2000개까지다(판 4). 손님 몫으로 함께 여는 윗 서버 연결은 콘솔 전체에 48개까지고(`GUEST_UPSTREAMS_MAX`, 넘으면 503), 손님이 떠나면 1초 남짓에 그 윗 연결을 끊는다. 주인 몫은 세지도 끊지도 않는다. HTML·CSS 의 절대 주소와 `Location` 을 표가 든 앞부분으로 바꾸고(`rewrite_html`·`rewrite_css`·`rewrite_location`) HTML 에는 `web/showshim.js` 를 인라인으로 넣는다(`inject_shim` — 앞쪽 charset 메타가 있으면 그 뒤). 대역 스크립트가 `POST …/__show/state` 로 보낸 저장소·쿠키 바뀜은 열쇠별로 `{set, del}` 로 받아 합친다(영역마다 1 MiB 상한). `X-Show-Method` 로 온 `POST` 는 원래 메서드로 되돌려 윗 서버에 보내고, SSE 는 받는 대로 흘리며, 윗 서버에는 검사한 IP 로만 잇는다(DNS 재바인딩 방지). 문서는 `no-store`·조건부 머리 제거, 문서 아닌 파일은 `cache_header` 가 주인에게만 `private, max-age`(최대 12시간). 시험 `tests/test_showproxy.py`(시험 앱 `tests/showapp.py`). | `specs/2026-12-08-show-links-20059-design.md` 4.6 |
| `web/showstore.js` | **폴더·파일 등록 HTML 의 메모리 저장소 대역**(이슈 #20166)이다. 격리 문서에서 `localStorage`·`sessionStorage` 가 던질 때만 그 문서 동안 사는 메모리 저장소로 갈음한다(`getItem` 등과 속성 쓰기·`length`). 서버로 보내지 않는다 — 문서 사이를 잇는 것은 포트 대리의 `web/showshim.js` 몫이다. 시험 `tests/test_showstore_js.py`(Playwright, 없으면 건너뜀). | — |
| `web/showshim.js` | **격리 문서 안의 대역 스크립트**(이슈 #20059 판 2)다. `window.__SHOW__`(서버가 처음 값과 앞부분을 실어 준다)가 있을 때만 일한다. `localStorage`·`sessionStorage`·`document.cookie` 를 흉내 내고 바뀐 값을 700ms 묶어 `fetch`, 떠날 때(`beforeunload`·`pagehide`)는 비콘으로 보낸다. `fetch`·`XMLHttpRequest`·`EventSource`·`src`/`href`/`action`·`innerHTML`·`window.open` 의 절대 주소를 앞부분으로 바꾸고, `GET`·`POST` 밖 메서드는 `POST` + `X-Show-Method` 로 바꾼다. 최상위 폼 `POST` 는 가로채 `fetch` 로 보낸다(격리 문서의 폼 `POST` 는 쿠키 없이 가서 로그인 302 를 받는다). 대본에 `</script` 가 들어가면 인라인이 깨지므로 시험이 지킨다. 시험 `tests/test_showshim_js.py`(Playwright, 없으면 건너뜀). | `specs/2026-12-08-show-links-20059-design.md` 4.6 |
| `bin/show` | **`watchdog show` 세션 CLI**(이슈 #20059 판 2)다. `watchdog show <폴더·파일·http(s):// 주소> [--issue N] [--title T]` 는 등록하고 관제소 주소 한 줄만 stdout 에 낸다(같은 대상이면 같은 열쇠, stderr 에 알림). `--share` 는 둘째 줄에 포털 확인 화면 주소를 더 낸다(판 4 — 켜는 것은 그 화면의 사람이다. 팀 서버가 없거나 포털이 받지 않는 파일 이름이면 첫 줄만, 종료 코드 0). 준 경로를 관제소 주소로 낼 수 없어(`..`·`%2F`·역슬래시) 뿌리로 바꿨으면 stderr 에 한 줄 알린다(종료 코드 0). `--list`·`--off <열쇠>`. HTTP 로만 쓰고 DB 를 열지 않는다(`tests/test_session_cli_db.py`). `diff-report/serve` 도 이것으로 리포트를 등록해 끝 줄에 `관제소: <주소>` 를 더한다(실패하면 그 줄만 빠진다, `tests/test_diff_report_home.py`). 시험 `tests/test_show_cli.py`. | `specs/2026-12-08-show-links-20059-design.md` 4.2 |
| `relayreach.py` | **알림·링크 물러서기**(이슈 #20219 판 3)다. 팀 서버 도메인이 안 닿는 날 링크를 어느 주소로 낼지 차례 도메인 주소 → 사내 주소 → 직접 주소로 고른다(`RUNGS`, `pick(relay_up, domain_ok, lan_ok)` — 중계가 안 이어졌으면 재지 않고 `direct`, 이어졌고 도메인이 되면 `domain`, 도메인이 안 되고 사내가 되면 `lan`, 그 밖은 `direct`). 콘솔 스레드 `relay-reach` 가 30초(`PERIOD_SEC`)마다 팀 서버 `GET /api/v1/health` 를 한 번 시한 2초(`PROBE_SEC`)로 잰다. 200 이고 JSON 의 `server` 가 팀 서버 이름일 때만 닿은 것이다. 도메인은 이름으로 잇고 시스템 신뢰 저장소로 확인하며 사내 길로 물러서지 않는다(물러서면 도메인이 죽은 날에도 산 것으로 보인다). 도메인이 안 닿을 때만 `team.lan_url` 의 호스트·포트로 TCP 를 맺고 TLS 이름은 도메인 호스트로 확인한다. `rung_now(on, state)` 가 마지막 잰 값(`_LAST`, 아직 안 잼이면 도메인이 된다고 본다)과 지금 중계 상태를 엮어 즉시 낸다 — 연결이 끊긴 순간 다음 재기를 기다리지 않고 `direct` 다. 화면(`console._domain_up` 의 띠 «도메인으로 열기», 설정 카드 `settings_page._relay_card_live`, `/relay/up`)이 이것을 본다. 칸 `relay.reach`(`{"rung","since"}`)는 다른 프로세스(알림)가 읽는 사본이고 단이 바뀔 때와 콘솔이 뜰 때만 쓴다(`record`, 쓰기 실패는 스레드를 죽이지 않는다). 스위치가 켜졌는데 중계가 아직 `up` 이 아니면 2초(`QUICK_SEC`)마다 다시 보고, 그 `direct` 는 60초(`GRACE_SEC`)를 이어간 뒤에야 쓴다 — 콘솔이 막 떠 중계가 잇는 중일 때 첫 쓰기가 `direct` 가 되지 않게(첫 쓰기도 같은 규칙, 스위치가 꺼진 `direct` 는 바로). 칸이 없거나 꼴이 틀리면 도메인으로 읽는다. 사내 단은 팀 서버 쪽 사람 손 일(143 사내 CA·leaf, nginx 사내 블록, `[server] lan_url`)과 팀 서버 배포가 선 뒤에야 고를 거리가 생긴다 — 그 전에는 도메인과 직접만 돈다. `relay_client` 가 맨 위에서 `notify` 를 싣고 이 모듈은 `relay_client` 를 함수 안에서만 싣는다. 시험 `tests/test_relay_reach.py`·`test_notify_relay_links.py`. | [`deploy.md`](deploy.md) 「도메인으로 열기」 알림·링크 물러서기, [`install-app.md`](install-app.md) 「핸들러가 링크를 가르는 규칙」, `GLOSSARY.md` 「사내 주소」 |
| `relay_client.py` | **도메인 길 콘솔 쪽**(이슈 #2294 판 F)이다. 콘솔(이 프로세스)이 `[team] url` 의 `/relay/v1/connect` 로 **먼저 나가** 웹소켓 하나를 열고(listen·bind 0, `tests/test_relay_client.py::test_no_bind_or_listen`), 서버가 보낸 브라우저 요청(`REQ`)을 같은 프로세스 안에서 `tlsserve.Server.serve_inproc` 로 콘솔 `Handler` 에 넣어 응답을 `RESP_*` 로 되돌린다(소켓쌍 하나, 요청줄·머리·본문을 쓰고 응답은 `read1(65536)` 로 읽히는 대로). `relay-client` 데몬 스레드는 스위치(콘솔 `setting` 의 `relay.enabled`·`relay.owner_login` — `defaults.SPECS` 밖)를 5초 주기(산 연결 동안은 감시 스레드 2초)로 읽는다. `REQ` 는 `verify_req`(서명·주인·스트림 번호 증가·요청줄·스위치)를 지난 것만 넣고 틀리면 그 스트림만 `CANCEL`, 한 연결에서 세 번이면 연결을 닫는다. 스위치를 끄면 받던 요청(도메인으로 연 화면의 끄기 POST 자신 포함)을 `OFF_DRAIN_SEC`(5초)까지 마치고 닫고, 그 사이 새 요청은 `CANCEL off` 로 거절한다(이슈 #20014 — 곧바로 닫던 때는 끄기 답이 502 였다). 응답을 쓰다 받는 쪽이 떠나면(도메인 길 긴 대기 중 화면 이동·탭 가림) 콘솔은 500·traceback 대신 `ops.log` 에 `-> 499` 한 줄로 닫는다(`console.ClientGone` — 머리만 쓰는 302 도 `Handler.end_headers` 가 같은 이름을 붙인다, 이슈 #20067). 상태 `off`·`connecting`·`up`·`down`·`taken`·`waiting_grant`·`token_refused`·`upgrade`·`unsupported`(`status()`), 다시 잇기 간격은 순수 함수 `next_delay`(응답 코드별 기다림: 401 멈춤·409 300초·403 `relay_off` 600초·403 `relay_not_allowed` 30초·426 멈춤·404 600초, 그 밖은 1·2·4·…·60초 ±20%, 연달아 10번 실패면 300초). 콘솔 쪽 쓰는 길: `/relay/on`(확인 화면 → `confirm=1` 이면 서버 `/me` 아이디와 대조해 켠다, 중계로 온 요청은 403)·`/relay/off`·`/relay/status`(헤더 토큰)·`/relay/up`(토큰 없는 길 — 켜짐과 이어짐 `up`, 지금 단 `rung`, 사내 화면 뿌리 `lan` 또는 빈 글. 데스크톱 링크 처리기가 묻는다, 이슈 #20162·#20219 판 3)과 설정 화면의 「도메인으로 열기」 칸(`settings_page.relay_state`). 「도메인으로 열기」가 켜져 있고 도메인 주소가 서면 `notify` 가 알림 주소를 바꾼다(`notify._outside_pair` — 스위치 `relay.enabled`·`relay.owner_login`·`team.lan_url` 과 칸 `relay.reach` 넷을 읽는다(주소를 고르는 설정 칸은 이슈 #20219 로 걷혔고 DB 에 남은 옛 행은 아무도 읽지 않는다) — `relay_client` 는 함수 안에서 늦게 싣는다). 도메인이 닿으면 도메인 주소, 안 닿고 사내 주소가 닿으면 사내 주소(`<team.lan_url>/c/<주인>` — `lan_url` 이 없거나 꼴이 틀리면 도메인 주소), 둘 다 안 닿으면 직접 주소다(고르는 쪽은 `relayreach.py` 행). `notify.domain_base()` 는 물러서기를 타지 않고 늘 도메인 주소를 내며 `bin/install-console-app` 이 데스크톱 링크 처리기에 건다(이슈 #20149). `domain()` 은 켜져 있을 때의 도메인 주소(`outside_base`)이고 이어져 있는지는 보지 않는다. 중계 스레드가 스스로 스위치를 끈 뒤(`_turn_off`)에는 고리 `ON_TURN_OFF` 를 부른다 — 콘솔이 `console._domain_sync` 를 걸어 `ui` 의 도메인 주소 캐시를 맞춘다. 알림 프로세스도 싣는 모듈이라 `ui` 를 import 하지 않는다. 연결마다 서버 주소의 `scheme://netloc` 을 `link.origin` 에 두고 요청마다 `RelayAddr.origin` 으로 넘긴다 — 콘솔이 응답 속 관제소 절대 주소를 도메인 절대 주소로 바꿀 때 쓴다. 시험 `tests/test_relay_client.py`·`test_relay_switch.py`·`test_notify_relay_links.py`, 끝에서 끝 `tests/live/relay-e2e.sh`·`relay-nginx-e2e.sh`(걸음 `relay_e2e_steps.py`). | [`deploy.md`](deploy.md) 「도메인으로 열기」, [`install-app.md`](install-app.md) 「도메인 주소로 폰에 깔기」 사내 주소 판(이슈 #20219 판 2): 직접 주소 머리·`team.lan_url`·요청 출처 고르기·`/lan-login`·IP 다이얼. |
| `server/` | **팀 서버 모듈**(이슈 #2294 판 B) — 콘솔이 아니다. `app.py`(라우트 표·`raw=True` 행·접두·`/c/`·`/relay/` 404·판 머리 `X-Watchdog-Server-Version`·서버 판 짝 `version_pair()`), `db.py`(`DeferCommit`·`tx()`·세대·일곱 표 상한 검사·`init`), `schema.py`(서버 표 열일곱 — 이슈 #20223 판 3 에서 `tjob`·`tjob_sched`·`tjob_run` 이, 이슈 #20494 에서 팀원 요청의 `ask`·`ask_draft`·`ask_file` 이, 이슈 #20572 에서 설치 코드 `install_code` 가, 이슈 #20575 에서 `console_setting` 이, 이슈 #20594 에서 폰 앱의 `app_permit`·`app_link` 가 더해졌다), `relay.py`(**도메인 길 중계 허브**, 판 F — 아래 `relay_client.py` 행의 서버 쪽. 연결 받기 `connect`(웹소켓 101, 차례는 서버 스위치 403 `relay_off` → 401 → 포털 허용 없음 403 `relay_not_allowed` → 콘솔 판 426 → 꼴 400 → 다른 토큰이 쥠 409 `relay_taken`), 사람 한 명에 연결 하나 `HUB`·동시 스트림 32, 훅 `on_token_revoked`·`on_person_off`·`on_logout`·`on_setting_saved`(커밋 뒤), 문지기 `gate`(`/c/<아이디>/` — 스위치 꺼짐 404 → 공개 아이콘 → 아이디 대문자 308 → 로그인 → 남의 아이디 404(공유받은 `/show/<열쇠>/` 를 여는 최상위 이동만 손님 표로 302) → 같은 출처 `fetch_ok` 403 → 연결 없음 503 → 콘솔이 안 받을 꼴 400·413), 로그인 없는 링크 `open_link`(`/s/<공유 열쇠>/`), 공유 켜고 끄기 `start_share`·`end_share`(커밋 뒤 표와 열린 요청을 끊는다), 허용 `grant`·`revoke_grant`, `relay.log`(쿼리 없음)). 서버 DB 표 `relay_grant`, `relayticket.py`(격리 경로를 여는 표의 장부 — 메모리뿐, 손님 표는 공유 번호를 든다), `conf.py`(서버 자리·주소 기본 — 포트 8098, 쿠키 `Secure`), `webauth.py`(포털 쿠키 세션·GitHub 로그인·`safe_next`·`session_user` — `auth.py` 에서 옮겼다, 가짜 로그인 검사 `fake_problem`), `people_srv.py`(사람 목록·넣기·이름 고치기·끄고 켜기·관리자 정하기·잘못 넣은 사람 지우기(`delete_blockers` 가 비어야 — 로그인·연결 토큰·쓴 기록·그 아이디를 가리키는 이슈·결정·할 일이 없을 때, 이슈 #20104. 팀원 요청 `ask` 에 물은 사람이나 받은 사람으로 남은 사람도 막는다. 일지 `person` `delete` 는 `disabled` 1 을 실어 옛 콘솔에선 꺼진 사람으로 남는다) — 마지막 켜진 사람과 마지막 관리자 보호, 관리 화면 넷을 가르는 `can_admin`, 관리자가 없으면 켜진 사람 모두 참), `conntoken.py`(연결 토큰 `wdc_` 발급·조회·`token_hash`·폐기. 요청 토큰 `wda_`(`scope='ask'`, 연결 토큰과 같은 열 개 상한)도 여기서 만들고, `lookup` 은 접두와 `scope` 가 어긋난 토큰을 거절한다), `journal.py`(변경 일지 `team_change` 한 행 쓰기·묶음 `tx`·이슈 `sync_seq` 올리기·`changes_after` 페이지(한 묶음은 가르지 않는다. 받는 사람이 못 보는 팀원 요청의 줄은 행을 다 읽은 뒤 거르되 `next`·`more` 는 거르기 전 행으로 잰다 — `hide` 인자, `asks.hidden_ids`)·2.3 행의 꼴), `api.py`(`/api/v1/` JSON 끝점 — Bearer 연결 토큰(`endpoint` 의 `who` 가 `ask` 인 팀원 요청 끝점만 요청 토큰도 받고, 그 밖의 사람 끝점에서 요청 토큰은 403 `ask_only`)·`X-Watchdog-Epoch` 410·`op_id` 멱등(`op_seen`, 30일)·쓰기 한 번의 틀 `run_write`(일지 행이 없으면 되돌린다)·`me` 의 `ranges`·`version`·426 본문 `upgrade_required`), `version_gate.py`(판 문 — 콘솔 판 머리의 호환 번호가 서버 호환 − `team.version_lag` 아래이거나 꼴이 틀리면 426 `upgrade_required`, `api.endpoint` 가 인증 뒤·세대 검사 앞에 건다, `me`·`health`·`install-code` 는 밖. 포털 뿌리는 허용 최저 호환을, 사람 화면은 사람마다 가장 낮은 콘솔 판과 「갱신 필요」를 보인다. 팀원 요청 끝점은 `gate=False` 라 판 문 밖이다), `blobs.py`(리포트·첨부 올리기와 내려받기 — `issue_report`·`issue_file` 의 저장 몫만 싣는다. HTML 날 본문 또는 `pack_upload` tar, 상한은 콘솔과 같은 8 MiB·8 MiB·200개·17 MiB·첨부 200 MiB(넘으면 413), 본문 sha256 을 메타와 내려받기 머리에, 할 일은 리포트와 같은 tx, 트랜잭션을 버리면 막 쓴 파일을 지운다), `portal.py`(관제소 포털 — 뿌리 `/` 와 여덟 화면 `/repos`·`/projects`·`/settings`·`/people`·`/install`(관제소 설치 — 그리기는 `install_portal.py` 가 맡는다, 이슈 #20572)·`/token`·`/share`(공유 확인과 「보여 주는 중」 목록)·`/asks`(팀원 요청 — 로그인한 누구나 열고 그리기는 `asks_portal.py` 가 맡는다, 이슈 #20494), 로그인 길 `/login`·`/auth/github/*`·`/logout`. 쿠키 세션이 없으면 GET 은 로그인으로, 폼은 CSRF `token` 칸이 없으면 403. 폼 하나 = 한 tx = 일지 한 행(`via` `web`, 토큰과 공유는 일지 없음). 화면 HTML 은 스스로 짓는다 — `ui` 를 싣지 않는다. 가짜 GitHub 로그인이 허락된 루프백 사본은 시작이 GitHub 대신 콜백으로 바로 간다), `share.py`(**미리보기 공유 장부**, 이슈 #20059 판 4 — 표 `relay_share`. 주인이 등록한 `/show/<열쇠>/` 하나를 한 사람·팀·로그인 없는 링크에 연다. `add`·`for_viewer`·`by_link`·`alive`·`list_for`·`remove`·`drop_person`·`touch`, 절 「`server/share.py`」), `settings.py`(팀 설정 표 여섯 `team.label`·`team.version_lag`(0~20)·`team.console_keeper`(관제소 담당자 — 쓸 때 켜진 사람만, 빈 글은 정하지 않음)·`relay.enabled`·`usage.visibility`·`install.release`(팀원에게 먼저 열 판, 0~100000) — 값 검사, 기본값, `GET /api/v1/settings` 의 목록). 폐기·사람 끄기·로그아웃은 커밋 뒤 `relay` 훅을 부른다. 진입점 `bin/watchdog-server`, 유닛 틀 `server/systemd/`. 콘솔 모듈을 건너서도 import 하지 않는다(`tests/test_server_boundary.py`). | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 사내 주소 판(이슈 #20219 판 2): `conf.lan_url`·`origin_for`, 표 `login_code`, `POST /api/v1/login-code`, 사내 출처 `/auth/code` 와 사내 로그인 화면, 101 머리·요청 출처 머리. |
| `server/tjobs.py`·`server/tjobs_sched.py` | **팀 주기 작업의 끝점과 차례 판정**(이슈 #20223 판 3) — 서버는 일정과 장부만 들고 아무것도 실행하지 않는다. `tjobs.py` 는 끝점 여덟이다 — 기계 토큰만(`api.endpoint(who="machine")`) `POST /teamjobs/register`(저장소가 선언한 작업을 만들고 빠진 작업을 끈다 — 다시 선언되면 켜되 관리자가 끈 작업(`disabled_by='admin'`)은 켜지 않는다, 빈 목록은 400, 있는 작업의 일정은 건드리지 않는다)·`/turn`(시한 넘긴 실행을 `timeout` 으로 닫고, 유예 넘긴 슬롯을 「놓침」 이력으로 적고, 차례인 작업을 선점해 낸다)·`/result`, 관리자 사람 토큰만 `POST /teamjobs/<id>/enabled`·`/schedule`·`/run-now`(403 `admin_only`, 기계는 `machine_not_allowed`, 사람이 실행기 끝점을 부르면 `machine_only`), 사람 누구나 `GET /teamjobs`(목록, 일정·끝난 결과·연락 없는 차례 `overdue_slot`)·`/teamjobs/<id>/runs`. 쓰기는 `op_id` 멱등이되 `api.run_write` 가 아니라 `_write` 를 쓴다 — 이력·선점·도는 중은 일지에 싣지 않아 일지 행이 없는 쓰기도 남아야 해서다. 일지 개체 `tjob` 은 작업 만들기·이름/유닛/시한/메모·켜짐·일정·끝난 결과가 바뀔 때만 한 행(`data.prev_result`)이다. 결과 없이 `timeout_s`+300초(`STALE_MARGIN_S`)를 넘긴 실행은 서버가 닫는다. `tjobs_sched.py` 는 순수 함수(`slot_of`·`due`·`missed`·`overdue_slot`·`parse_dow`·`parse_at`, 간격 `every_min` 은 슬롯을 `floor(분/every)*every` 로 잡고 유예는 15분)다 — 콘솔 `batch` 를 import 하지 않고 다시 짓는다. 기계 토큰은 `conntoken.lookup(machine=True)` 로 부른 곳에서만 받고(릴레이 길은 거절), 발급 때 정한 저장소 하나에 묶인다 — 다른 저장소면 403 `repo_mismatch`. `overdue_slot` 은 `last_slot` 다음 첫 슬롯으로 잰다(끊김 동안 고정). 시험 `tests/test_server_tjobs.py`·`tests/test_server_tjobs_sched.py`·`tests/test_server_api_contract.py`. | [`deploy.md`](deploy.md) 「서버 모듈」, [`console-paths.md`](console-paths.md) 「팀 서버」 |
| `server/usage_srv.py` | **팀 사용량 합계 끝점**(이슈 #20436 판 4) — `POST /usage`(날짜 하나의 내 행을 통째 바꾼다)·`GET /usage?since=&mid=&until=`(기간의 팀 행과 사람 목록)·`POST /usage/clear`(내가 올린 행 모두 지움) 셋을 표 `usage_day` 위에 얹는다. 사람 토큰만 받고(기계 토큰은 거절), 일지(`team_change`)에는 싣지 않는다 — 일지는 모든 콘솔이 받아 가서 보지 말아야 할 사람에게 간다. 누가 읽는지는 팀 설정 `usage.visibility`(`senders` 보낸 사람끼리·`admins` 관리자만·`totals` 합계만)가 정하고, 보내는 사람은 마지막으로 올린 지 `FRESH_H`(48)시간 안인 사람이다. 막이는 날짜 하나 `MAX_ROWS`(2000)줄, 읽는 기간 `MAX_SPAN_DAYS`(62)일, 받는 날짜는 오늘에서 `KEEP_DAYS`(62)일 안, 저장소는 빈 글이거나 팀 레포 키, 이슈 번호는 팀 번호대(1~상한 — 합류 전에 생긴 개인 번호는 상한 아래라 거르는 것은 콘솔 `teamrange.in_range` 다), 계정 구별값은 16자 16진이거나 빈 글, 금액은 0 이상 `MAX_USD`(10억) 이하. 받기는 사람마다 그 기간 행의 첫 날·끝 날(`first_day`·`last_day`)과 이번·앞 기간을 다 덮지 못한 사람 수(`partial`·`partial_before`)를 함께 낸다 | 「`usageshare.py`」 절 · [`deploy.md`](deploy.md) 「서버 모듈」 |
| `server/console_settings.py` | **팀 기본값과 잠금 끝점**(이슈 #20575, 설계서 `specs/2026-12-20-team-install-20569-design.md` 7절) — `GET /console-settings`(사람 누구나, 부른 토큰의 `conn_token.cs_seen` 을 비었거나 하루가 지났을 때만 적는다)·`POST /console-settings/<키>`(건다)·`POST /console-settings/<키>/clear`(푼다, 둘은 관리자 `people_srv.can_admin` 만, 아니면 403 `admin_only`)를 표 `console_setting`(키·값·`mode` `default`/`lock`·이름표·보일 글·메모·건 사람·때) 위에 얹는다. 서버는 칸의 뜻을 모른다. 글자 키 경로라 정수 디스패처를 안 지나고 접두 라우트 하나가 `post` 로 바로 받는다. 일지 개체 `console_setting`(`upsert`·`delete`, `delete` 의 `data` 는 풀린 행 그대로 — `last_cleared` 가 읽는다). 같은 글을 다시 걸거나 없는 키를 풀면 일지 0행·`seq` null. 포털이 쓰는 `put`·`clear`·`rows`·`last_cleared`·`reach`(닿음 셈 — 받음은 `cs_seen` 비지 않고 `last_used >= updated`, 못 받은 토큰의 `why` 는 `old`·`away`)가 있다 | [`deploy.md`](deploy.md) 「서버 모듈」 |
| `server/asks.py` | **팀원 요청의 규칙과 읽기**(이슈 #20494, 설계서 `specs/2026-12-17-ask-teammate-20492-design.md`) — 요청은 팀 이슈 하나와 표 `ask` 의 행 하나다. 「누가 보나」(`can_see`·`hidden_ids`·`private_ids`)의 판정은 이 모듈 하나에 있고 일지 받기, 번호로 읽고 쓰는 끝점, 포털이 같이 쓴다. 못 보는 요청은 없는 번호와 같은 404 로 보여야 하기 때문이다. 모르는 `visible` 값은 `pair`(물은 사람과 받은 사람)로 친다. 공 넘기기의 표 `TURNS`(동작별로 누가 하고 어느 상태에서 어느 상태로 가는지)와 `check_turn`(403 `not_yours`·409 `bad_state`·409 `back_limit`), 초안 저장 `draft_save`, 보내기 `send`와 `turn`이 여기 있다. 코드 상수는 한 번에 물음 `MAX_ITEMS`(8)·되묻기와 다시 묻기를 합친 `MAX_BACK`(3)·한 사람의 초안 `MAX_DRAFTS`(30)다. 물음에는 기본값이 없어 `default_opt` 는 늘 `None` 이다. 물은 사람이 꺼진 사람이면 받은 사람이 `close` 로 끝낼 수 있다(`_is_off`) — 담당이 꺼진 사람 몫으로 남지 않게 하려는 것이다. 시험 `tests/test_server_asks_draft.py`·`test_server_asks_turn.py`·`test_server_asks_gate.py`·`test_server_asks_fixround.py` | [`console-paths.md`](console-paths.md) 「팀 서버」 · [`deploy.md`](deploy.md) 「서버 모듈」 |
| `server/asks_api.py` | **팀원 요청 끝점**(이슈 #20494 설계서 5.2) — 초안 쓰기·버리기, 파일 달기·빼기, 목록·읽기, 보내기·공 넘기기·끝내기, 답 초안 저장. 모두 `gate=False` 라 판 문 밖이고 `who="ask"` 라 요청 토큰도 쓴다. 보내기와 공 넘기기만 사람 몫이다(요청 토큰은 403 `ask_only`, `src.kind` 가 `web` 이 아니면 403 `person_only`). 초안 쓰기는 일지 행이 없어 `api.run_write` 를 못 쓰므로 `run_draft` 가 같은 `op_id` 멱등을 직접 한다 — `op_seen` 에는 초안·파일 번호와 `rev` 만 적어 글이 30일 남지 않게 한다. 쓰기마다 시작할 때 `_tidy` 가 기한 지난 파일 본문을 치우되 막히거나 디스크가 실패해도 삼켜 사람이 친 글을 잃지 않는다. `do_send`·`do_turn`·`do_close` 는 포털도 바로 부르며, 상태·`rev`·받는 사람을 `BEGIN IMMEDIATE` 트랜잭션 안에서 다시 재서 둘이 함께 눌러도 하나만 이긴다. 비밀값 검사는 쓰기 잠금 밖에서 한다(파일까지 훑으면 길다). 시험 `tests/test_server_asks_*.py` | `asks.py`·`asksecret.py` 행 · `specs/2026-12-03-team-shape-pan-b-server-module.md` 2.3 |
| `server/askfile.py` | **팀원 요청에 달린 파일**(이슈 #20494 설계서 5.5) — 행은 표 `ask_file`, 본문은 서버 폴더 `ask-files/<행 번호>` 한 파일(폴더 0700, 파일 0600)이다. 폴더는 `issue_file.FILES_DIR` 옆에서 부를 때마다 계산한다. 서버 백업(`state_backup.server_sources`)에는 일부러 없다 — 14일 남는 사본에 기한을 넘긴 본문이 살아 있지 않게 하려는 것이다. 보내기 전 파일은 초안에 달려 `expires=0` 이고, 보낸 뒤에는 보낸 때부터 센 기한(1·7·30일, 기본 7일)이 정해진다. 기한이 지났거나 물은 사람이 끄면 링크는 410 이고 본문은 다음 쓰기의 `sweep` 이 지운다. 코드 상수는 파일 하나 20MB(`MAX_BYTES`)와 요청 하나 열 개(`MAX_FILES`)다. 보여 주는 꼴은 이름이 아니라 `view_type` 이 첫 바이트와 확장자 표로 가른다(그림·PDF·HTML·글, 나머지는 내려받기). 보인 HTML 은 `HTML_CSP` 로 스크립트·폼·바깥 자원을 막는다. 시험 `tests/test_server_asks_draft.py` | `asks_api.py` 행 |
| `server/asksecret.py` | **팀원 요청의 비밀값 검사**(이슈 #20494 설계서 5.3) — 보내기 직전 글과 글로 된 파일을 훑어 걸린 자리(`where`·`line`·`rule` 셋)만 낸다. 규칙은 발행 때 쓰는 `secret-scrub/scrub.py` 의 `PATTERNS` 를 `pubgate.scrub_module()` 로 읽고, 못 읽으면 빈 규칙으로 넘기지 않고 503 `scrub_missing` 으로 막는다. 걸린 글자는 응답·로그·예외 어디에도 싣지 않는다. 「비밀값이 아니다」(`allow`)는 걸린 목록 전체(자리와 값)의 sha256(`allow_of`)에만 듣는다. 큰 글은 `CHUNK` 단위로 끊어 훑고 덩어리마다 GIL 을 놓는다 — 20MB 를 정규식 하나로 훑으면 서버가 선다 | `asks_api.py` 행 |
| `server/install_srv.py` | **설치 코드와 팀원이 받을 판**(이슈 #20572, 설계서 `specs/2026-12-20-team-install-20569-design.md` 5절) — `create`(`wdi_` 코드, DB 엔 sha256 만, 안 쓴 옛 코드는 지운다)·`redeem`(코드 태우기와 연결 토큰 내기를 한 트랜잭션에. 없는 코드는 쓰기 잠금을 안 잡고 거절하고 거절 다섯은 글자까지 같다)·`mark_joined`(그 토큰의 첫 `GET /changes` 성공 때)·`info`(`GET /me` 의 `install` 칸 — 서버 발행 번호와 `install.release` 가운데 큰 쪽, 서버가 발행본이 아니면 None)·`tag_commit`(서버 클론의 `.git` 을 파일로 읽는다 — git 을 돌리지 않는다)·`state`(포털 화면 상태 아홉). 수명 30분(`LIFE_MIN`), 끝점은 `api.py` 의 `POST /install-code` 로 인증 없고 판 문 밖이다. 시험 `tests/test_server_install.py` |
| `server/install_portal.py` | **포털 「관제소 설치」 화면**(이슈 #20572) — `/install`(`render`)·`POST /install/new`(`new`, 명령을 만든 응답에만 평문 코드가 서고 주소를 `/install` 로 바꿔 적는다)·`GET /install/state`(`state_route`, 화면이 5초마다 묻는 상태 조각, `?at=cmd` 는 명령 화면의 상태 줄). 서버 공개 주소·공개 저장소 주소·발행 번호가 없으면 명령 대신 까닭(관리자 차례)을 낸다. `portal` 과는 `asks_portal` 처럼 서로 싣고 `portal` 의 이름은 부를 때 찾는다. 시험 `tests/test_server_install_portal.py`, 실물 `tests/live/portal-install.mjs` |
| `server/appapi.py` | **폰 앱 끝점**(이슈 #20594 판 1) — `/api/app/me`·`permit`(쿠키 끝점: `Sec-Fetch-Site: none` 과 `X-WD-App: 1` 을 로그인보다 먼저 잰다, 아니면 403 `app_only`)과 `permit/addr`·`permit/off`·`send`(허가증만으로 가른다). 허가증 `wdn_…` 은 sha256 만 두는 표 `app_permit`(일지에 안 싣는다)에 사람마다 산 것 10개이고 꺼지거나 지워진 사람은 곧바로 401 `permit` 이다. 사람을 끄면(`people_srv.set_disabled`) 그 사람의 허가증 행도 같은 트랜잭션에서 꺼져(`off_at`, `addr` 비움) 다시 켜도 옛 허가증은 안 산다. 한도는 Firebase 를 부르기 앞에서 허가증마다 1분 60건(메모리)·하루 2,000건(UPDATE 한 줄)을 재고, `fcm.Sender` 는 프로세스에 하나(`SENDER`, 처음 쓸 때 `conf.firebase_key_file()` 로 짓는다)이며 부르는 동안 DB 연결은 닫혀 있다. `send` 는 없어도 되는 칸 `ttl`(맡아 두는 초, 86,400 까지)과 `fold`(겹치는 표지, `fcm.FOLD_RE`)를 받아 그대로 넘긴다(이슈 #20791). `gone` 이면 `addr` 을 죽은 표지(`fcm.dead_mark`, `!`+sha256)로 바꿔 새 주소가 올 때까지 Firebase 를 안 부른다(410). 폰의 Firebase 는 죽은 주소를 산 것으로 들고 있어, `permit/addr` 에 `renew: true` 를 실은 앱(새 주소를 받을 줄 안다)이 그 주소를 또 알리면 200 `{"gone": true}` 로 답하고 죽은 채로 둔다. `renew` 가 없는 옛 앱의 주소는 전처럼 받는다. 앞 판이 빈 글로 죽여 둔 행은 어느 주소든 받는다. 허가증·폰 주소·잠근 글은 로그에 안 싣는다(그물 `tests/test_server_appapi.py`). 배포·끄기는 `docs/deploy.md` 「서버 사이트 키」. |
| `server/appfile.py` | **폰 앱 파일**(이슈 #20594 판 5) — DB 옆 `app/` 폴더(0700)의 `<번호>.apk` 와 `release.json`(지금 판, `prev` 앞 판, `top` 여태 올린 가장 큰 번호)을 읽고 쓴다. `current`(부를 때마다 읽는다. 못 읽거나 파일이 없거나 크기가 다르면 None)·`put`(1MB 씩 임시 파일로 받아 zip 첫 글자·200MB·sha256 을 재고 이름을 바꾼다)·`back`(앞 판을 다시 주고 거둔 판은 지운다)·`status`. 올리는 번호는 `top` 보다 커야 하고 `back` 뒤에도 `top` 은 안 내려간다 — 한 번 쓴 파일 이름이 다시 쓰이지 않아 받는 중인 파일이 안 섞인다. 쓰기는 폴더의 `flock` 을 처음부터 끝까지 쥐고 겹치면 거절한다. `release.json` 이 깨졌으면 쓰기도 거절한다(덮으면 `top` 을 잃는다). 서버 백업에 없다. 부르는 것은 `bin/watchdog-server app …` 뿐이다. 시험 `tests/test_server_appfile.py` | [`deploy.md`](deploy.md) 「폰 앱 파일 올리기」 |
| `server/applink_srv.py` | **앱 받는 링크**(이슈 #20594 판 5) — 표 `app_link`(일지에 안 싣는다). `create`(열쇠 `wdl_…` 는 sha256 만 두고 평문은 한 번, 7일, 한 사람이 산 것 10개를 넘으면 `TooMany`, 죽은 지 30일 지난 행을 치운다)·`live_links`·`off`(만든 사람만)·`lookup`(꼴·기한·끔·만든 사람의 처지가 하나라도 어긋나면 가르지 않고 None)·`used`(앱 파일을 처음부터 내려받은 수). 사람을 끄면 링크도 같은 트랜잭션에서 꺼지고 지우면 함께 지운다(`people_srv`). 요청 로그의 열쇠는 `app.log_path` 가 지운다. 시험 `tests/test_server_applink.py` | [`deploy.md`](deploy.md) 「폰 앱 파일 올리기」 |
| `server/appget.py` | **폰 앱 받기**(이슈 #20594 판 5) — `GET /api/app/latest`(로그인 없이, `appapi._app_only` 머리만)·`GET /app/get`(포털 로그인, 없으면 `/login?next=/app`)·`GET /app/l/<열쇠>/get`(링크)·`/app/l/<열쇠>`(화면 `link_page` — 그리는 것은 `app_portal`). 앱이 없으면 `/app/get` 은 `/app` 으로 보낸다. `send_apk` 가 1MB 씩 흘려보내고 `Range` 하나를 206 으로 잇는다(`If-Range` 는 `ETag`=sha256 과 같을 때만). DB 연결은 보내기 앞에서 닫고 파일은 한 번만 연다. 이어 받는 요청은 받은 수에 안 센다. `raw` 행이라 문(`_answer`)이 예외를 `Handler._call` 로 답으로 바꾼다. 시험 `tests/test_server_appget.py` | [`deploy.md`](deploy.md) 「폰 앱 파일 올리기」 |
| `server/app_portal.py` | **포털 「모바일 앱」 화면과 받는 링크 화면**(이슈 #20594 판 5) — `/app`(`render`)·`POST /app/link`(`new`, 만든 응답에만 평문 주소가 서고 주소 칸을 `/app` 으로 바꿔 적는다)·`POST /app/link/off`(`off` → `/app?off=1#link`)와, `appget` 이 부르는 로그인 없는 두 장 `link_screen`(`/app/l/<열쇠>`)·`dead_screen`(까닭을 안 가르는 404). 앱 파일이 없거나 공개 주소가 없거나 산 링크가 열 개면 그 자리에 까닭이 서고, 아이폰은 `User-Agent` 로 가른다. `?v=<폰의 버전>` 은 앱의 새 버전 줄이 붙이고 `appfile.VERSION_RE` 에 맞을 때만 쓴다. QR 은 뿌리 모듈 `qr` 로 그린다. 꼴과 스크립트는 `install_portal` 의 `.inst`·`COMMON_JS` 를 함께 쓰고, 링크 화면은 `portal.page(bare=True)` 라 메뉴도 로그인도 없다. 시험 `tests/test_server_app_portal.py` | [`deploy.md`](deploy.md) 「폰 앱 파일 올리기」 |
| `server/asks_portal.py` | **팀원 요청 포털 화면**(이슈 #20494 설계서 6.1) — 관제소도 에이전트도 없는 팀원이 폰과 PC 브라우저로 묻고 답한다. `/asks`(목록)·`/ask/draft/<초안>`·`/ask/<번호>` 와 파일 보기. 규칙은 여기 없고 `asks_api.do_send`·`do_turn`·`do_close` 가 지킨다 — 이 모듈은 폼을 그 본문으로 옮기고 거절을 친 글을 그대로 둔 같은 화면으로 바꾼다. 화면마다 폼은 `#ask-form` 하나이고 누른 단추(`do`)가 동작을 정한다. 단추가 여럿이어도 친 글이 함께 와서 「저장」·「파일 끄기」·되묻기로 쓰던 답이 사라지지 않는다. 그린 폼마다 `op_id` 를 두고, 보내기의 저장 쓰기는 폼의 것과 본문에서 짓는 `_sub_op` 을 써서 두 번 눌러도 처음 결과가 돌아온다. 한 사람의 쓰기는 `_lock` 으로 한 줄로 선다. 없는 번호·못 보는 요청·요청이 아닌 이슈는 같은 404 한 장이다. 시험 `tests/test_server_asks_portal.py`, 실물 하네스 `tests/live/ask_server.py`·`tests/live/ask-portal.mjs` | `portal.py` 행 |
| `askcopy.py` | **팀원 요청 사본 표 읽기와 알림·기다림 장부**(이슈 #20494 판 2) — 요청인지는 이슈 출처 글이 아니라 사본 표 `team_ask` 의 행으로 안다(출처 글만 흉내 낸 보통 팀 이슈가 요청 행세를 못 하게, M-4). `has_table`(합류 안 했거나 옛 사본이면 모든 읽기가 「요청 아님」)·`row`(JSON 칸 `items`·`viewers`·`files` 를 풀어 dict 로)·`me`(`team.login`)·`ask_ids`(번호 묶음 가운데 요청인 것 — 알림 막기가 한 번 부른다). **열린 결정 셈은 `not_to_answer` 한 함수로 뺀다**(M-3) — 「받은 사람이 나이고 `waiting`」이 아닌 요청 번호의 열린 물음은 내가 답할 것이 아니라서(물은 사람·볼 수만 있는 사람·되물음·답 옴 뒤) 메뉴 숫자·결정 목록·판·`next_action` 이 모두 이것으로 거른다. 알림은 `turn_notice`(공이 넘어온 요청의 `(제목, 본문, dedup)` — 받은 사람은 「물었다·다시 물었다」, 물은 사람은 「답했다·되물었다·답하지 못한다고 했다」, 볼 수만 있는 사람에게는 없다, dedup 키 `ask:<번호>:<turned_at>`)와 `deadline_tick`(물은 사람에게 기한 지남 `overdue`, 받은 사람에게 남은 시간이 `SOON_S`(3600초, 안전 막이라 설정이 아니라 코드 상수) 이하 `soon` 을 한 번씩 — 낸 것은 `ask_notice(이슈, 갈래, 기한)` 에 적어 기한이 바뀌면 다시 한 번). 이어 가기 장부는 `wait_add`(`ask_wait` 줄 — 보낸 뒤는 `ask_id`, 보내기 전은 `draft_id`)·`wait_bind`(보낸 뒤 초안 줄에 요청 번호를 채운다)·`take_waits`(`DELETE … RETURNING` 한 문장이라 둘이 불러도 줄마다 한쪽만 받는다)·`wait_move`(팀으로 올려 번호가 바뀌면 옮긴다)·`answer_text`(세션에 넘길 물음·답·메모 글, 감싸기는 부른 쪽). 표준 라이브러리만 싣고 `tracker` 를 싣지 않는다(tracker 가 이 모듈을 싣는다). 시험 `tests/test_askcopy_sync.py`·`test_askcopy_notice.py`·`test_ask_counts.py`·`test_ask_resume.py` | [`console-paths.md`](console-paths.md) 「팀 서버」 팀원 요청 `other_writer(로그 행, 내 로그인)` 은 그 줄을 쓴 다른 팀원의 로그인이다 — 발사문(`issues.prompt_log_text`)과 강제 이어달리기 인계문(`forcerelay._log_lines`)이 이 판정으로 남의 줄을 감싸고, 남이 쓴 `[잔여 본문]` 은 「이번 회차」 자리에 세우지 않는다(이슈 #20519). |
| `askweb.py` | **관제소 화면이 팀 서버의 요청 끝점을 부르는 얇은 층**(이슈 #20494 판 2) — 부르는 것은 사람이 화면에서 누른 폼뿐이다. `from_session(src)` 는 명령 출처(`cli`)나 세션 머리가 실린 요청이면 참이고, 부르는 쪽이 서버를 부르기 전에 403 으로 거절한다. **못 닿으면 쌓지 않는다** — 쓰기가 `Unreachable` 로 끝나면 `sync_outbox` 에도 아무것도 안 남고(나갔는지 모르는 답을 두지 않는다), 같은 `op_id` 로 다시 누르면 서버가 한 번만 받는다. 읽기(`read`·`box`·`drafts`·`draft`)는 `READ_TIMEOUT`(3초)로 짧게 끊는다. 쓰기는 `turn`(공 넘기기)·`close`·`save_fields`(`rev` 를 실어 초안 칸 저장)·`send`(`allow` 는 서버가 돌려준 것만). 서버에 가기 전 `local_hits` 가 이 PC 의 실제 비밀값 규칙(`teampromote._secret_rules`)으로 글을 먼저 훑는다 — 서버는 패턴만 아는 둘째 막이다. 규칙을 못 읽으면 `RuntimeError` 로 보내기를 막는다(못 닿음과 가른다). 시험 `tests/test_askweb.py` | `askcard.py`·`asks_page.py` 행 |
| `askcard.py` | **요청 카드**(이슈 #20494 판 2, 설계서 3·6.1·7.1) — 팀원 요청 이슈 화면 맨 위의 카드와 그 폼. 카드는 이슈 화면의 조각 `GET /issues/<번호>/ask-card`(`placeholder` 가 자리를 두고 `web/frag.js` 가 바꿔 끼운다)이고, 팀 서버의 `GET /asks/<번호>` 를 짧게 읽어 받은 사람의 답 초안까지 채운다. 못 닿으면 사본(`team_ask`·결정·로그)으로 그리되 「팀 서버에 닿지 않아 답을 보낼 수 없다」를 세우고 단추를 끈다. 누를 수 있는 동작은 역할과 상태가 정한다(`_acts`) — 받은 사람이 `waiting` 이면 답 보내기·되묻기·지금은 답하지 못한다, 물은 사람은 `waiting` 에 거두기, `asked_back` 에 다시 보내기·거두기, `answered` 에 확인하고 끝내기·다시 묻기, `declined` 에 끝내기. 되묻기와 다시 묻기를 합쳐 세 번까지(`MAX_BACK`), 한 번에 더하는 물음은 여덟까지. 폼은 `POST /issues/<번호>/ask-turn` 이고 사람이 누른 것만 받는다(명령·세션 머리는 403, 서버에 못 닿으면 503, 친 글은 되울려 그대로 둔다). 이 PC 비밀값 훑기에 걸리면 서버를 안 부르고 사람이 「비밀값이 아니다」로 확인하게 하며(`local_sum` 지문), 서버로 싣는 `allow` 는 서버 거절이 돌려준 것뿐이다. 보낸 사람 카드 첫머리에는 디스코드에 붙일 한 줄과 「복사」가 선다(`discord_line` — `[팀원 요청 #N] 제목 · 물음 K개 · 17:00까지 <링크>`, 본문·SQL 은 안 넣고 저절로 올리지도 않는다). 요청의 물음은 일반 결정 답 길(결정 대기·대화 면·이슈의 결정 카드)로 답이 가지 않고 `link_line` 의 「요청 카드에서 답하기」로 이 카드에 온다(일반 길에 온 답은 `decisions.ask_refusal` 이 409 로 막는다). 포털(`server/asks_portal.py`)의 같은 화면 글을 옮겨 적었다 — 콘솔은 `server` 를 싣지 않는다. 시험 `tests/test_askcard.py` **답 초안 세션 줄(판 3)**: 받은 사람이 `waiting` 이고 열린 사실 물음이 있으면 물음 위에 `askdraft.last` 의 이 차례 행 상태(없음·줄 섬·도는 중 N분째·끝남 모델·시간·값·버려짐·실패 까닭·중단됨)와 「답 초안 세션 띄우기」·「다시 띄우기」 단추가 선다. 단추는 `POST /issues/<번호>/ask-draft`(사람이 누른 것만, 명령·세션 머리 403)이고 못 띄우는 까닭(`askdraft.blocked_why`)은 단추 옆에 한 줄로 선다. 줄 서 있거나 도는 동안 조각은 `data-refetch-every`(5초)로 제 모습을 다시 읽는다. 요청 이슈 머리는 이슈 세션 줄 대신 요청 상태 한 줄이다 — 받은 사람 「내가 답할 차례 · 요청 카드에서 답하기」, 물은 사람 「<받은 사람> 님의 답을 기다린다」. 시험 `tests/test_askcard.py` | [`console-screens.md`](console-screens.md) 「팀원 요청 카드와 `/asks`」 |
| `askdraft.py` | **답 초안 세션**(이슈 #20494 판 3, 설계서 7.3) — 받은 요청의 사실 물음을 읽기 전용 `claude -p` 한 번이 이 PC 의 저장소에서 찾아 답 초안을 돌려주게 하는 층. `where` 가 저장소 경로를 `repos.pairs(conn, "local")` 에서 읽고(이 PC 에 없거나 꺼졌거나 폴더 신뢰가 없으면 까닭을 세운다), 세션을 다른 머신에서 띄우는 설치(`config.CLAUDE_RUN_LOCAL` 거짓)는 일하는 자리를 만들 길이 없어 띄우지 않고 까닭만 세운다. `blocked_why` 가 그 까닭과 계정 브레이크(`launchgate.acct_block(conn, "askdraft")`)와 이미 도는 세션을 묶어 읽는다. `start` 가 누르는 길의 `running` 행을 열고 `spawn` 이 데몬 스레드로 `run_job` 을 돌린다. `run_job` 은 일하는 자리(`<홈>/askdraft/wt/<키>` 분리 워크트리, 띄울 때마다 `fetch`·`checkout --detach -f`·`clean -fdx`)를 맞추고 첨부를 내려받아 `build_argv` 로 짠 인자로 부르며 발사문은 stdin 으로 준다. **인자는 `build_argv` 한 자리에서만 짠다** — `--tools Read,Grep,Glob`, `--allowedTools` 는 askgit 도구 둘뿐, `--setting-sources ""`·`--restricted`·`--strict-mcp-config`, Bash·Write·Edit 는 없고, 시험이 인자 목록을 그대로 잰다. 발사문(`build_prompt`)은 남의 글을 `tooltoken.wrap_teammate` 로 감싼다. 답은 `--json-schema` 꼴로 받고 근거(`basis`)가 빈 답은 「확인 못 함 — 근거가 없다」를 달아 `unsure` 로 넣는다. 서버에는 `POST /asks/<번호>/draft` 로만 넣는다 — 다시 돌릴 때는 우리 콘솔이 쓴 초안을 아무도 안 고쳤을 때(`rev` 가 같을 때)만 덮고, 아니면 행을 `dropped` 로 닫는다. 기록은 `ask_draft_run`(`queued`·`running`·`done`·`error`·`dropped`, 합류한 콘솔에만 선다)이고 시작 뒤 `RUN_LIMIT_S + 60` 초가 지난 `running` 은 화면에서 「중단됨 — 콘솔 재시작 추정」으로 읽는다. **저절로 뜨는 길**: `offer_auto` 가 설정 `ask.draft_mode`·`ask.draft_from` 과 상한 다섯(하루 10번·한 사람이 보낸 것 하루 5번·같은 요청은 공이 올 때마다 한 번·동시에 하나·한 번에 15분과 3달러, 모두 코드 상수)을 보고 `queued` 행을 넣고, 콘솔 상주 스레드 `askdraft`(`start_thread` → `step`, `LOOP_S` 30초마다, 콘솔이 뜰 때 `console._ask_draft` 가 하나 띄운다)가 `tick` 으로 `take_queued` 하나를 집어 `spawn` 한다 — 줄 선 행을 집는 곳은 이 스레드 하나다(배치는 짧게 사는 프로세스라 띄운 세션이 함께 죽는다). `run_job` 은 서버에서 읽은 요청이 아직 `waiting` 이고 행의 `turned_at` 과 같은 차례인지 다시 보고(아니면 「요청이 더는 이 차례가 아니다」), 세션을 부르기 직전 `started` 를 지금으로 다시 써 긴 준비가 「중단됨」으로 읽히지 않게 하며, 그 사이 행이 닫혔으면 부르지 않고 서버에도 쓰지 않는다. 고른 모델이 API 의 것이면 API 구동기의 일꾼이 쓴다(이슈 #20731) — 아래 「답 초안을 API 의 일꾼이 쓸 때」. API 만 켰는데 구동기가 일꾼을 못 내면 누르는 길도 저절로 뜨는 길도 띄우지 않고 까닭(`NO_CLAUDE`)을 말하며, 이미 줄 선 행은 그 까닭으로 닫는다. 설정이 `manual` 로 돌아가면 줄 선 행은 「설정이 꺼졌다」로, 같은 요청을 사람이 눌러 띄우면 「누른 실행이 대신했다」로 닫힌다. 띄우기 전에 닫힌 행은 하루 상한에 세지 않는다. | `tests/test_askdraft*.py` · [`sessions.md`](sessions.md) 「답 초안 세션은 이슈 세션이 아니다」 |
| `askgit_mcp.py` | **답 초안 세션의 git 도구 둘**(이슈 #20494 판 3) — `git_log`·`git_show` 만 가진 stdio MCP 서버다. 저장소 경로 하나를 인자로 받아 읽기만 하고, git 인자는 모두 이 코드가 짠다 — 모델이 정하는 값은 `ref`(정규식 `REF_RE`)와 `path`(`-` 시작 거절, `--` 뒤에 둔다)뿐이라 `--output=` 같은 옵션이나 저장소 밖 경로가 못 들어온다. 출력은 `CAP` 글자, git 한 번은 `TIMEOUT_S` 초로 끊는다. `askdraft.mcp_config_text` 가 서버 이름 `askgit` 로 `--mcp-config` 에 싣고, 세션은 `--allowedTools` 로 이 둘만 허락받는다. 파이썬 표준 라이브러리만 쓴다. | `tests/test_askgit_mcp.py` |
| `asks_page.py` | **`/asks` 화면**(이슈 #20494 판 2 Task 7) — 관제소의 팀원 요청 목록과, 세션이 올린 요청 초안을 사람이 보내는 폼. 목록 `render_list` 는 팀 서버의 받은 것·보낸 것(`askweb.box`)과 보내기 전 초안(`askweb.drafts`)을 읽어 「내 차례」를 맨 위에 두고, 못 닿으면 사본으로 받은·보낸 것만 그리며 보내기 전 구획에는 까닭 한 줄을 둔다(초안은 서버에만 있다). 보내기 전 화면 `GET /asks/draft/<초안>` 은 받는 사람·볼 수 있는 사람·답 기한만 고치고, 파일마다 남길 날수와 제목·근거·물음은 읽기만 한다 — 서버에 날수 끝점이 없고(포털은 `askfile.set_days` 를 직접 부른다) 더하면 143 재배포가 드니 「포털에서 고치기」 링크를 단다. 보내기 `POST /asks/draft/<초안>/send`(`handle_send`)는 사람이 누른 폼만 받고(명령·세션 머리는 403, 서버를 안 부른다) 칸을 고쳤으면 화면이 읽은 `rev` 로 먼저 저장하고(그사이 바뀌었으면 409 — 친 값과 새 초안을 나란히) 이 PC 비밀값을 훑은 뒤 보낸다. 보냈으면 초안을 기다리던 세션 줄에 요청 번호를 채우고(`askcopy.wait_bind`) 사본이 올 때까지 `SENT_WAIT_S`(4초) 안에서 기다린 뒤 그 요청 이슈 화면으로 303 이다. 합류 안 한 관제소는 합류 안내 한 줄이다. 메뉴 칸은 「팀원 요청」(업무 묶음의 결정 바로 뒤, 공장 글자 없음 — 소문자·숫자가 다 찼다)이다. 시험 `tests/test_asks_page.py` | [`console-screens.md`](console-screens.md) 「팀원 요청 카드와 `/asks`」 |
| `teamjobs.py` | **콘솔 팀 주기 작업 — 일지 보관·tick 새로 받기·손잡이 POST**(이슈 #20223 판 3). 팀 서버의 `tjob` 일지 행을 콘솔 쪽에 보관하고, tick 마다 `GET /teamjobs` 로 일정·도는 중·연락 없는 차례를 새로 받으며(사본에 도는 중·대기 작업이 있으면 `team-sync` 스레드가 `refresh_live` 로 1분에 한 번 더 읽는다 — 서버는 끝난 결과가 앞과 같으면 일지 행을 남기지 않아 끝남이 받기로 오지 않고, tick 만으로는 :x0 에 뜬 작업이 10분 동안 「도는 중」으로 남는다, 이슈 #20427), 관리자의 손잡이(켜고 끄기·일정 고치기·지금 돌리기)를 `POST /teamjobs/<id>/…` 로 보낸다. 결과가 성공에서 실패로 바뀌거나 놓침이 나면 이 콘솔이 자기 PC 에서 알린다(서버는 알리지 않는다). `/batch` EdgeSquare 자리의 「공용 · 팀 서버가 돌린다」 갈래가 이 보관을 읽는다. 손잡이 POST 는 `teamsync.remote_first` 를 거친다 — 그래서 이 모듈은 `tests/test_team_triggers.py` 의 `WRITE_ALLOWED` 에 오르지 않는다(그 목록에 오른 `teamsync` 의 길을 쓰고, 그 길이 더 엄격하다). 놓침 알림은 목록의 연락 없는 차례와 일지의 놓침이 같은 키(`tjob_missed:<id>:<끊김 첫 차례>`)라 한 번이고, 나쁜 → 나쁜 바뀜은 알리지 않으며, 콘솔의 첫 목록 읽기는 조용하다. 감사 줄 꼬리는 ` tjob=<id>:<동작>:ok` 다(`console._log`). | [`console-paths.md`](console-paths.md) 「팀 서버」, `specs/2026-12-10-periodic-jobs-20223-design.md` 2.4 |
| `teamnames.py` | **팀에 거는 메뉴 이름의 키, 사본 읽기, 겹침 검사**(이슈 #20622) — 화면 이름 `menu.name.<경로>`, 묶음 이름 `menu.group.<공장 묶음 열쇠>` 로 바꾸고(`key_of`·`parse`, 서버 키 꼴에 맞춘 `_<16진>_` 표기), 사본 행(`team.srv.cs.menu.*`)에서 꼴이 맞는 이름만 읽는다(`rows`). 값의 차례(잠금 → 내 이름 → 팀 기본값 → 공장 이름)와 `ui` 캐시 갈기는 `mymenu`(`heard`·`_hear`·`team_seats`), 묶음이 공장 꼴로 서는 자리의 이름은 `ui.nav_label` 이다. 걸고 풀 때의 겹침은 팀원 눈으로 잰다(`refuse`·`refuse_back` — 팀 이름, 없으면 공장 이름). 시험 `tests/test_teamnames.py`·`tests/test_teamnames_post.py` | `mymenu.py`·`teamset.py` 행 |
| `teamnames_view.py` | **`POST /settings/team` 의 메뉴·묶음 이름 갈래**(이슈 #20622, `kind=name·group`) — 걸기·풀기·보기와 거절 글, 누가·언제 글(`by_text`). `teamset_view.handle` 이 넘긴다. 내 메뉴 고치기의 팀 조각(이름 곁 표지·행 속성·⋯ 의 팀 구획은 `Seat`, 겹침 띠는 `bands`)도 여기서 짓고 `mymenu_page` 가 `context()` 로 한 번 묻는다. 포털 「바꾸기」의 `/settings?at=menu.*` 는 `console.py` 가 `/settings/menu` 로 302 한다 | `teamnames.py`·`teamset_view.py` 행 |
| `teamset.py` | **팀 기본값·잠금의 콘솔 사본**(이슈 #20575) — 서버가 든 걸린 칸을 설정 표의 `team.srv.cs.<키>` 행(JSON `{value,mode,by,at,seq}`, 풀린 자리는 `{mode:"",seq}` 표지)으로 둔다. 받기는 일지 개체 `console_setting`(`apply_change` — 채우기가 이미 센 순번 `team.srv.cs_head` 이하와 그 칸의 사본보다 작은 순번은 버린다. 다시 받는 동안에는 사본을 안 고치고 `ctx.held` 에 모아 `swap` 이 끝에서 한 번에 갈아 끼운다 — 쪽 사이나 끊긴 자리에서 이미 풀린 옛 잠금이 듣지 않게). **채우기** `fill` 은 `GET /console-settings` 한 번(404 면 `cs_api=old` 이고 사본은 그대로, `head` 를 순번으로 쓰고 목록에 없는 칸은 풀린 자리로) — `teamsync.run_cycle`(`cs_api` 가 빌 때, 못 마치면 60초 뒤)·`join` 의 첫 받기 앞·`teamjobs.tick`(10분)이 부른다. `teamsync.leave` 는 `forget` 으로 사본과 `cs_api`·`cs_head` 를 지운다(내 값으로 돌아온다). 사본의 `updated` 는 값이나 방식이 바뀐 때만 오른다(보기 칸의 `at`, `view.settle`). 걸기·풀기 `set_team`·`clear_team` 은 `teamsync.remote_first` 로 보내고 답의 행으로 사본을 바로 고친다(`can_set` = 합류+`cs_api=ok`+관리자, 실패 글은 「이제 팀 관리자가 아니다」·「팀 서버가 답하지 않는다」·「서버와 관제소의 판이 다를 수 있다」). `rows` 는 이 콘솔이 아는 칸이고 꼴에 맞는 것만 낸다. `warm`·`warm_if_changed` 는 설정 값에 기댄 캐시(`desk`·`phoneslot`·`subbrake`·`findlist`)를 데운다 — `run_cycle` 이 바퀴마다 사본 지문을 보고 부른다. 시험 `tests/test_teamset.py` | `defaults.py`(값의 차례)·`teamsync.py` 행 |
| `teamset_notes.py` | **팀에 거는 칸의 결과 문장**(이슈 #20575) — 핵심 칸은 확인받는 칸 `ASK`(값 → 문장)와 확인 없이 거는 `PLAIN` 둘 가운데 정확히 하나에 든다(새 칸이 생기면 `tests/test_teamset_notes.py` 가 진다). 문장은 서버로 가는 `note` 이고 포털 목록에도 선다. | `teamset.py` 행 |
| `teamset_view.py` | **설정 화면의 팀 값**(이슈 #20575) — 칸의 팀 줄·⋯ 메뉴·거는 판의 자료(`#team-specs`)·보기 단추와 경고 한 줄을 그리고 `POST /settings/team`(걸기·풀기·내 값으로·따르기)을 받는다. 여닫기와 판은 `web/teamset.js` 다 |
| `factory_basket.py` | **담은 공장값과 올린 벌**(이슈 #20509) — 설정 칸·화면 이름·묶음 이름을 담는 `put`, 거두는 `drop`, 담은 뒤 달라진 것 `notes`, 올릴 항목 `ready`, 만든 이슈에 올린 것을 적는 `file`, 모두 이미 열린 이슈로 올렸는지 보는 `filed_open`, 닫힌 벌을 지우는 `forget` 을 낸다. 올린 벌을 읽는 `load_filed` 는 이미 공장값이 된 항목을 빼고 주고, `prune` 은 그런 항목을 행에서도 지운다. `setting` 표의 `factory.basket`·`factory.filed` 두 행을 `people.pref_*` 로 읽고 쓰고, 읽고 고쳐 쓰는 함수는 모듈 자물쇠 안에서 돈다. 무엇을 담을 수 있는지도 여기서 정한다. `locked_why` 는 늘 못 담는 까닭(표 `WHY`, 열쇠 합집합은 `teamset_notes.ASK` 와 같다), `why_not` 은 지금 못 담는 까닭이다. 발행하는 관제소인지는 `publisher`(`updateinfo.publish_dir()`)가 답한다. 시험 `tests/test_factory_basket.py` | [`console-screens.md`](console-screens.md) 「공장값」 |
| `factory_issue.py` | **공장값 바꾸기 이슈의 글**(이슈 #20509) — `title` 이 바뀌는 칸을 셋까지 적은 제목을, `text` 가 바꿀 값 표와 하는 법, 다 된 모습까지 든 전체 글을 짓는다. `place` 는 코드에서 고칠 곳(핵심 칸은 `defaults.py`, 플러그인 칸은 그 플러그인, 이름은 `ui.py` 나 플러그인의 `reg.menu`), `literal` 은 코드에 적을 글자다. 본문은 공개될 수 있어 못 담는 칸과 없는 칸은 무엇을 받든 빼고 짓는다. `newissue.factory_preset` 이 이 글로 새 이슈 창을 채운다. 시험 `tests/test_factory_issue.py` | `factory_basket.py` 행 |
| `factory_view.py` | **설정 화면의 공장값**(이슈 #20509) — 칸의 공장값 줄 `line`, ⋯ 의 구획 `section`(내 메뉴 고치기는 `part`), 이름 곁 글 `mark`, 「공장값 바꾸기」 카드 `card`, 폰 「이 화면」 칸 `act` 를 그리고 `POST /settings/factory`(따르기·되돌리기·담기·담기 취소·지우기)를 `handle` 이 받는다. 답은 다시 그린 줄과 카드를 싣는다. 따르기와 되돌리기는 모든 관제소, 나머지는 발행하는 관제소만 된다. 시험 `tests/test_factory_view.py` | [`console-screens.md`](console-screens.md) 「공장값」 |
| `bin/watchdog-server` | **팀 서버 CLI**(이슈 #2294 판 B 3.1)다. `init`(스키마·세대·`[server.first_ids]`·씨앗 사람 끄기, 멱등)·`serve`·`status`(읽기 전용 연결)·`user add <아이디> [--admin]`·`user admin <아이디> [--off]`·`app put`·`app show`·`app back`(폰 앱 파일, 이슈 #20594 — `server/appfile.py`, DB 를 열지 않는다)·`new-epoch`·`units [--out DIR | --install [--yes]]`. 맨 앞에서 `server.conf.env_defaults()` 로 서버 자리(`~/.watchdog-server/`)를 심고 나서 `tracker` 를 싣는다. | [`deploy.md`](deploy.md) 「서버 모듈」 |
| `bin/team` | **콘솔과 팀 서버의 연결**(이슈 #2294 판 B 2.5·판 C) — `watchdog team check`(몸통 `teamapi.check`, 합류했으면 끝에 `teamsync.recheck_now`)·`join`(`teamsync.join`)·`status`(`teamsync.status` 를 줄로)·`sync`(콘솔 `POST /team/sync`)·`held [retry|drop <줄 번호>]`(`teampush.retry`·`drop_and_refetch`)·`leave [--purge [--drop-unsent] --yes]`(`teamsync.leave`, `--purge` 는 `--yes` 없이는 미리 보기). `check`·`sync` 밖은 관제소 DB 를 직접 열고, 합류 판정(`teamrange.joined`)이 먼저라 합류 안 한 DB 에서는 `teamsync` 를 싣지 않는다(`join` 빼고). 0 됐다 · 1 고칠 것이 있다(또는 바꾸지 않았다) · 2 인자 오류 · 3 팀 서버에 닿지 못했다(`check`·`join`·`held drop` 이 실패로 끝났고 마지막 `teamapi.call` 이 못 닿았거나 망 예외를 냈다 — 그 명령의 줄 대신 `팀 서버에 닿지 못했다(<주소>): <까닭> — <고칠 것>` 한 줄, 판 5 결함 6)다. 못 닿음은 `main` 이 이 프로세스 안에서만 `teamapi.call` 을 지켜보는 감싸개로 가르고 끝나면 되돌린다. `leave` 는 끝에 `installrec.after_leave()` 가 돌려 준 줄을 더 찍고, `join` 은 환경변수 `WATCHDOG_INSTALLING` 이 없을 때 `installrec.after_join()` 의 줄을 더 찍는다(이슈 #20573 — 설치 기록의 갈래를 맞춘다). | `teamapi.py`·`teamsync.py`·`installrec.py` 행 |
| `installrec.py` | **설치 기록 `install.json` 의 갈래와 클론을 `main` 에 세우는 일**(이슈 #20573, 설계서 6.1·6.5절)이다. 갈래 `channel` 은 `team` 이나 `public` 이고, 기록이 없는 설치(작성자 관제소, 손으로 깐 사본)는 갈래 밖이라 빈 글이다. 칸이 없는 옛 기록은 읽을 때 정한다 — 합류했고 떠나지 않았으면 `team`, 아니면 `public`(`joined` 는 DB 를 읽기 전용으로 연다). `write_channel` 은 다른 칸을 지키며 `channel` 만 고친다. `clash` 는 같은 클론을 쓰는 다른 갈래의 벌을 찾고, `bin/install` 이 쓰기 전에 `installrec.py check` 로 거절한다(rc 2). `to_main` 은 `git checkout -B main --track origin/main` 이고, 고친 추적 파일이나 `origin/main` 에 없는 커밋이 있으면 git 을 건드리지 않고 칠 명령(`main_cmd`)만 낸다. `after_leave`·`after_join` 은 `bin/team` 이 부르며 어느 경우에도 던지지 않는다 — 떠나기와 합류는 이 일이 실패해도 하던 일을 마친 뒤이기 때문이다. 표준 라이브러리와 `wdhome`·`instances` 만 맨 위에서 싣고 나머지는 함수 안에서 싣는다. | `specs/2026-12-20-team-install-20569-design.md` 6.1·6.5, `tests/test_installrec.py` |
| `installjoin.py` | **`bin/install --join` 의 합류 준비**(이슈 #20573, 설계서 6.2절)다. `prepare` 는 쓰기 전 검사 뒤 다른 것을 쓰기 전에 돈다 — 주소 꼴, 다른 팀에 이미 합류했는지, 서버 `health`, 고친 클론, 저장된 연결 토큰(이 서버 것일 때만 보낸다)이나 설치 코드를 토큰으로 바꾸기(받자마자 600 으로 저장하고 곧바로 `site.toml` 의 `[team] url` 도 맞춘다 — `set_team_url`), 클론을 팀 버전 태그로 옮기기(태그 커밋을 서버가 준 `commit` 과 견주고, 깔린 버전을 낮추지 않는다)를 차례로 한다. 코드는 환경변수 `WD_INSTALL_CODE` 로만 받고, 토큰과 코드는 어떤 출력에도 싣지 않는다. `LINES` 가 마지막 줄 여섯이고 `FIX` 가 고칠 것 다섯이며, `bin/install` 과 `tests/test_install_lines.py` 가 여기서 읽는다. 서버를 부를 때 `teamapi.call` 을 쓰지 않는다 — 그 길은 사이트 설정의 주소와 토큰을 스스로 읽고 관제소 DB 에 버전 상태를 적는다. | `specs/2026-12-20-team-install-20569-design.md` 6.2, `tests/test_installjoin.py` |
| `teamtake.py` | **팀 버전을 묻고, 공개 저장소의 그 발행과 견주고, 클론을 거기로 옮기는 일**(이슈 #20574, 설계서 6.3절)이다. `ask` 는 `teamapi.call("GET", "/me")` 로 `server`(`ok`·`down`·`token`·`none`)와 팀 버전 번호·커밋·서버 자신의 번호(`own`)를 낸다 — `install` 칸이 `null` 이면 `none`(발행본이 아닌 서버), 칸이 없는 옛 서버는 응답 머리 `x-watchdog-server-version` 의 발행 번호(커밋은 빈 값), 426(서버가 이 콘솔의 판을 안 받음)은 답의 `server_version` 의 발행 번호를 쓴다(번호 0 은 `none`). 401 의 `bad_token`·`no_token` 은 `token` 이고 0·5xx·404 와 그 밖은 `down` 이다. `probe` 는 `git fetch --tags origin`(`--quiet` 없이, `LC_ALL=C`)을 돌려 거절 줄(`would clobber existing tag`)에 팀 버전의 태그가 있으면 커밋 다름이라 안다 — 다른 번호의 태그만 바뀐 것은 말하지 않는다. 결과는 `take`(`ok`·`down`·`missing`·`mismatch`)이고 **못 닿았으면 태그가 로컬에 있어도 `down` 이다**. `take` 는 고친 추적 파일을 거절하고, 태그 커밋이 서버가 알려 준 커밋과 같은지 본 뒤 `git checkout --detach refs/tags/r<n>` 으로 옮기며, 어긋나면 옮기기 전 자리로 되돌린다(`installjoin._go_back`). 커밋 다름은 `Mismatch`(`installjoin.Fail` 의 하위)다. CLI `python3 teamtake.py update --src S --installed N [--dry-run]` 가 `bin/install --update` 의 0-1 팀 버전이고(결과 `<번호>\t<옮겼나>` 는 fd 3, 실패는 표준오류 끝줄 `실패: …` 와 rc 1) 깔린 버전보다 낮추지 않는다. 클론을 옮기면 이 파일도 바뀌므로 옮긴 뒤에 쓸 모듈은 옮기기 전에 싣는다. 못 받는 까닭 글의 정본은 시안 `decisions.md` 의 「까닭 글」 표다. | `specs/2026-12-20-team-install-20569-design.md` 6.3, 아래 「팀 버전 받기」, `tests/test_teamtake.py` |
| `bin/team-ask` | **세션이 팀원 요청 초안을 올리고 답을 기다리는 CLI**(이슈 #20494 판 2, 설계서 6.2) — `watchdog team-ask new`(요청 초안 저장 — 받는 사람·볼 수 있는 사람·파일·`--draft --rev` 로 다시 저장)·`show`(요청·물음·답·메모)·`file`(달린 파일을 임시 폴더에 내려받는다, 실행하지 않는다)·`draft`(받은 요청의 사실 물음에 답 초안)·`wait`·`close`. 보내기는 이 명령에 없다(`send` 는 인자 오류 2) — 사람이 관제소 `/asks` 에서 누른다. EdgeSquare 공용 스킬(`.claude-shared/skills/team-ask/team_ask.py`)과 하위 명령·인자·출력 글이 같고 종료코드는 그 일부만 쓰며(공용 스킬의 12·13 은 없다) 다른 점이 셋이다. ① 팀 서버를 요청 토큰이 아니라 **이 관제소의 연결 토큰**(`teamapi.call`)으로 부른다. ② `new` 가 올린 초안을 기다리는 이슈를 이 콘솔 DB 의 `ask_wait` 에 적고(이슈는 `--issue`, 없으면 `CLAUDE_CODE_SESSION_ID` 앞 8자로 찾는다) 관제소 화면 주소 `/asks/draft/<초안>` 과 포털 주소를 함께 찍는다. ③ `wait` 는 기다리지 않는다 — `ask_wait` 에 먼저 걸고 서버를 읽는다. 공이 이미 와 있으면(답 0·답하지 못함 11·끝남 14) 건 줄을 지우고 첫 줄 「기다림을 걸지 않았다 — 공이 이미 와 있다 …」 뒤에 감싼 결과를 찍는다. 되물음(10)과 못 닿음(1)은 줄을 남기고, 아직 기다리면 0 이다. 서버 거절·요청 꼴 아님(1)은 이 호출이 방금 건 줄만 거두고 `new`·보내기가 앞서 묶은 줄은 남긴다(404 면 그 줄도 지운다) — 첫 줄이 「기다림을 걸었다」로 시작할 때만 기다림이 걸렸다(답이 오면 관제소가 이슈의 다음 회차를 띄운다 — [`sessions.md`](sessions.md) 「팀원 요청 답으로 이어 가기」). 남의 글(제목·본문·물음·메모·답·파일 이름과 그 글을 되울린 서버 오류 글)은 `tooltoken.wrap_teammate` 머리로 감싸 낸다 — 보낸 사람 이름은 글이 아니라 서버가 준 행에서 읽는다. 연결 토큰은 어느 출력에도 찍지 않는다. 종료코드: 0 됐다·1 못 닿았거나 서버가 거절했다·2 쓰는 법이 틀렸다(`--issue` 를 못 찾은 것 포함). 시험 `tests/test_bin_team_ask.py` | `askcopy.py`·`askweb.py` 행 |
| `bin/relay` | **도메인으로 열기 상태 읽기·끄기 CLI**(이슈 #2294 판 F)다. `watchdog relay status`(콘솔 `GET /relay/status` — 상태·주인·도메인 주소·까닭을 한 줄로)·`watchdog relay off`(콘솔 `POST /relay/off`, 스위치 `relay.enabled=0`). **`on` 은 없다** — 켜면 팀 서버를 운영하는 사람이 도메인으로 오간 화면 내용을 볼 수 있어, 켜기는 직접 주소로 연 설정 화면의 확인 화면에서만 한다. 토큰은 `WATCHDOG_TOKEN` 또는 `~/.watchdog/token`, 요청은 `config.cli_request("relay", …)`(출처 머리 그물 `tests/test_cli_src_headers.py`). 종료코드 0 성공·1 콘솔이 거절·2 콘솔에 못 닿음·인자 오류. 인계 이어달리기의 `relay-guard` 와 다른 것이다(`GLOSSARY.md` 「도메인으로 열기」). | [`deploy.md`](deploy.md) 「도메인으로 열기」 |
| `issues.py` | 이슈 상세 렌더와 이슈 폼 처리, 발사다. 목록은 여기 없다 — 맨 `/issues` 는 작업 흐름(`flow_view.py`), 만든 순은 `made_view.py` 가 그리고, 상태별 목록은 걷었다(이슈 #1082·#2344·#20619). 사람이 누른 띄우기는 `_launch_once` 가 발사 앞에서 이슈를 선점한다. 저장 뒤 행선지는 **누른 버튼**이 정한다(`stay` → `detail_loc`). `_mark_doing` 이 결정 재개 표식(`wait:decision`, 이슈 #580)을 뗀다. 이슈 조정자 호출은 떼지 않는다(`keep_decision_mark`, 이슈 #841). `WAIT_TAGS` 는 이제 넷이다. `wait:push`, `wait:merge`, `wait:decision`, `wait:slot`(판 밖 발사 대기, 이슈 #768)이다. 상세의 폰 「이 화면」 칸은 `detail_acts` 가 짓는다(이슈 #20111 판 4, [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」). | `issues.py` 절 |
| `issue_rel.py` | **이슈 상세 옆 칸의 「관계」**(이슈 #20621)다. 요건·계보·선행·병합 네 카드를 한 칸으로 그린다: 갈래마다 한 줄(`rows`), 접이 「이 일 전체」·「병합 원본」·「관계 고치기」. 재료는 `issues.render_issue_detail` 이 읽어 넘긴다. 착지는 `web/lineage.js`, 폼 그물은 `tests/test_issue_rel.py` |
| `issuegraph.py` | **이슈 둘레의 자료**(이슈 #20806)다. 트래커를 읽어 이음 다섯의 그림(`load`)을 만들고 둘레 하나(`around`)와 찾기(`find`)를 낸다. 「최근 2주」의 두 주 창(`span`)과 그림(`river`), 그 화면이 세는 이슈(`counted`)도 여기다. 「그림으로 보기」를 세울지는 `worth` 가 따로 잰다. | `issuegraph.py` 절 |
| `around_page.py` | **이슈 둘레의 쪽과 JSON**(이슈 #20806)이다. `GET /issues/<번호>/around` 와 `around.json` 의 답을 짓고 읽은 그림을 3초 나눠 쓴다. 읽기만 한다. | `around_page.py` 절 |
| `web/graphkit.js`·`web/graphkit.css` | **끌고 키우는 이슈 그림의 바탕**(이슈 #20806, `window.GK`)이다. 무대와 손짓, 틀, 카드, 화면의 층, 찾기 칸, 자리 찾기, 주소의 `#`, 색을 든다. | `web/graphkit.js` 절 |
| `web/around_layout.js` | **이슈 둘레 그림의 셈**(이슈 #20806, `AroundLayout`)이다. 배치, 접기, 이름 자리, 가운데 문장을 DOM 없이 낸다. | `web/around_layout.js` 절 |
| `web/around.js`·`web/around.css` | **이슈 둘레 화면**(이슈 #20806)이다. 둘레 받기, 기록, 그리기, 단추, 키, 낭독으로 위 둘을 잇는다. | `web/around.js` 절, [`console-screens.md`](console-screens.md) 「이슈 둘레」 |
| `river_page.py` | **「최근 2주」의 쪽과 JSON**(이슈 #20806)이다. `GET /river` 와 `/river/data` 의 답을 짓는다. 읽기만 한다. | `river_page.py` 절 |
| `web/river_layout.js` | **「최근 2주」 그림의 셈**(이슈 #20806, `RiverLayout`)이다. 갈래, 자리, 물과 줄의 꼴, 이름과 날 이름을 DOM 없이 낸다. | `web/river_layout.js` 절 |
| `web/river.js`·`web/river.css` | **「최근 2주」 화면**(이슈 #20806)이다. 그리기, 하루 벌리기, 안 끝난 목록, 누르기, 키, 두 주 옮기기와 주소를 맡는다. | `web/river.js` 절, [`console-screens.md`](console-screens.md) 「최근 2주」 |
| `issuemap.py` | **「전체 지도」의 곳 나누기와 자리 셈**(이슈 #20806)이다. 이음의 무게, 어제의 곳에서 이어 나누기, 번호 물려주기, 안 든 이슈의 칸, 낱말 이름, 배치 뒤에 난 이슈의 자리를 DB 없이 낸다. | `issuemap.py` 절 |
| `manylaunch.py` | **이슈 여럿의 세션을 한 번에 띄우기**(이슈 #20897 판 2)다. `seats` 가 지금 뜰 수를 재고(사람 손의 상한에서 산 세션과 승인 대기열의 앞줄을 뺀다), `split` 이 지금·나중·안 뜸으로 가르고, `start` 가 지금 몫만 `issues.launch_new` 로 띄우고 나머지는 담당을 클로드로 두어 승인 대기열에 맡긴다. 하나면 지금의 「세션 시작」과 같아 형편을 안 본다. 지금 띄우는 것도 발사 앞에서 진행으로 선점한다(tick 이 같은 것을 또 띄우지 않게). 뒤 스레드에서 부르면 출처 `web` 이 심겨 있어야 한다. 시험 `tests/test_manylaunch.py` | `launchgate.py` 행 |
| `issuemap_shape.py` | **「전체 지도」의 모양 셈**(이슈 #20806)이다. 곳 안의 힘 배치와 겹침 풀기, 곳끼리 벌리기처럼 좌표만 만지는 일을 맡고 `issuemap` 만 쓴다. | `issuemap_shape.py` 절 |
| `issuemap_job.py` | **「전체 지도」의 저장과 자리 셈 배치**(이슈 #20806)다. `map_day` 를 읽고 쓰며 배치 `map-layout` 의 러너 `run_layout` 을 둔다. | `issuemap_job.py` 절 |
| `issuemap_names.py` | **「전체 지도」의 AI 곳 이름**(이슈 #20806)이다. 배치 `map-names` 의 러너, 지시문, 자식 프로세스, 모델 부름, 답 거르기를 갖는다. | `issuemap_names.py` 절 |
| `map_page.py` | **「전체 지도」의 쪽과 JSON**(이슈 #20806)이다. `GET /map` 과 `/map/data` 의 답을 짓는다. 읽기만 한다. | `map_page.py` 절 |
| `web/map_layout.js` | **「전체 지도」 그림의 셈**(이슈 #20806, `MapLayout`)이다. 답을 모형으로, 첫 문장, 자리와 카메라, 이름 놓기, 되감기의 날마다 수를 DOM 없이 낸다. | `web/map_layout.js` 절 |
| `web/map.js`·`web/map.css` | **「전체 지도」 화면**(이슈 #20806)이다. 그리기, 다가가기, 고르기, 누르기의 차례, 되감기, 키, 주소, 새 답 갈기, 빈 때를 맡는다. | `web/map.js` 절, [`console-screens.md`](console-screens.md) 「전체 지도」 |
| `issue_vals.py` | **이슈 상세에서 값 바꾸기의 고르는 판 속**(이슈 #20621 판 2)이다. `panels` 가 값마다(상태·크기·우선순위·담당·팀 담당·저장소·프로젝트·부류·태그·마감·약속일) 줄과 「고르면 생기는 일」을 그리고, 줄마다 보낼 칸(`data-body`)과 판마다 그새 바뀜 가드(`data-vp-guard`)를 실어 스크립트가 값의 뜻을 모른다. 보내는 곳은 지금 있는 `/state`·`/set`·`/repo` 뿐이다. `claude_note` 는 담당을 클로드로 고르면 뜨는지를 `tracker.launch_queue(as_claude=)`·`launchgate.block`·`pace.cap` 으로만 정하고 까닭 글을 고른다(조건을 다시 적지 않는다). `word` 는 꼬리 줄의 값 글이다. 마크업 계약은 머리말에 있다. | 없음 |
| `requirement.py` | **요건 줄**(이슈 #1556)이다. 요건은 `issue.is_req=1` 인 이슈이고, 거기 달린 이슈는 `req_id` 가 그 번호다(받는 사람은 `recipient`, 메일 접수의 Gmail 스레드는 `mail_thread` 칸). 이 모듈이 새 이슈를 어느 요건에 달지 정하고(`resolve_new` — `--req` 인자, 부모 승계, 세션이 묶인 이슈의 요건, 묶이지 않은 세션의 거절, `req_of_thread` 의 메일 스레드 승계), 이미 있는 이슈를 올리고 내리고 달고 떼고 고치고(`promote`·`demote`·`attach`·`detach`·`set_fields`), 읽는다(`digest` 는 요건 하나를 평문 한 장으로, `context` 는 달린 이슈의 세션이 알아야 할 맥락). 오래 열린 게 정상인 요건은 열린 이슈를 훑는 곳(정체 경고, 판정 큐, 위임 큐와 승인 발사, 이슈 정리자 후보, 재고 결정, wait 재개, 「끝나면 →」 이어발사)에서 빠진다. 목록, 검색, 개수에는 그대로 나온다. 모든 조작은 이슈 로그에 `[요건] …` 한 줄을 남긴다. 화면 폼(`issues.handle_req`)과 CLI(`bin/issue-req`·`bin/req-digest`)가 같은 함수를 부른다. 받는 사람 점검 결과 파일(`CHECK_FILE` = `recipient-check.json`)의 형식 판정(`check_result`)과 그 요건 리포트의 최신 커밋(`last_commit`)도 여기 있다 — 리포트 업로드 관문(`issue_report_view.requirement_gate`)이 쓴다. 점검 결과는 이슈 첨부(`CHECK_FILE`, 설명 「받는 사람 점검 · 합격선 전/뒤」)로 남고(이슈 #1975, `POST /issues/<id>/req-check` → `issues.handle_req_check_api` 가 요건에 `[받는 사람 점검] …` 한 줄도 남긴다), 그 기록 수와 옛 절차의 묶음 점검 수가 회차(`check_rounds`)다. `context` 의 `answered` 는 그 요건에서 앞서 답한 점검 물음(점검을 담은 결정의 답, `결정 안 올림`·`그대로 둠` 로그) 최근 40줄이다. | 없음 |
| `req_card.py` | **요건 카드**(이슈 #1556, 시안 r2 `specs/2026-11-08-requirement-card-mockups/decisions.md`)다. `requirement.card_data` 재료로 이슈 상세 사이드 열 맨 위의 요건 카드(요청자·받는 사람, 받는 사람 물음, 달린 이슈, 회차, 경과 한눈에 보기, 요건 내리기), 달린 이슈 카드(요건 해제·요건 변경), 지정 제안 줄, 계보 카드 입구, 머리 표지 줄(`.id-marks`) 「요건」 칩을 그린다. 조작 폼은 모두 `POST /issues/<id>/req` 로 가고 JS 없이 PRG 로 돈다(`?rq=<코드>#req` → `toast_text` 한 줄). `web/req_card.js` 가 있으면 `fmt=json` 으로 가로채 셸 되돌리기 알림(`web/next.js` 의 `nxToast`, 10초)을 단다. | `requirement.py` 행 |
| `pan_ledger.py` | **판 장부**(이슈 #1779)다. 트랙 하나가 이슈 하나이고, 이슈 본문 이정표 구획(`<!-- 이정표:시작 -->`)에 `### 판 k/N — 제목` 블록이 하나라도 있으면 그 구획이 판 장부다. 블록마다 `상태:` 줄 하나가 그 판의 상태(진행, `기다림 YYYY-MM-DD — 조건`, `끝남 <sha>`, `안 함 <이슈>.<순번>`, 없으면 손대지 않음, 못 읽으면 「?」)다. 위쪽은 순수 층이고 아래쪽은 conn 을 받는 층이다. 순수 층은 장부 읽기(`parse_ledger` — 0열 표지만, 펜스 안 줄은 표지·머리·상태 줄로 읽지 않는다), 상태 줄 문법(`parse_status`·`format_status`), 한 줄 쓰기(`set_status` — 그 판의 상태 줄 한 줄만 바꾸고 나머지는 바이트 그대로), 장부를 다시 쓸 때 옛 상태 줄 옮기기(`carry_status`), 발사문 절(`prompt_block`)을 낸다. conn 층은 끝남·안 함의 근거 대조(`check_done` — 이 이슈의 착지 머지 sha 가 있어야 하고 한 sha 가 두 판을 못 덮는다. 팀으로 올린 이슈는 옛 개인 번호로 착지한 머지도 이 이슈의 것이다(`_numbers`, 이슈 #20733), `check_skip` — 이 이슈의 `[판 안 함]` 결정에 사람이 「안 한다」로 답했어야 한다)와 상태 바꾸기(`apply`, `POST /issues/<id>/pan` 의 몸 — 바꿀 때마다 이슈 로그 `[판 장부] 판 k: 옛 → 새`), 옛 기다림 보류 판별(`wait_hold_is_ours` — 보류의 주인을 가르는 사건 가운데 가장 최근 것이 `pan_wait_block`. 이슈 #20018 뒤로는 그 사건을 쓰지 않고 예약은 `resv_on` 을 남긴다), 닫기 문지기(`close_gate` — `issues.handle_close_api` 가 `_registered_gate` 바로 뒤에 부른다. 끝남·안 함이 근거로 서지 않는 판이 하나라도 있으면 종료 유형과 상관없이 409, 상태 줄이 없고 쪼개기 자식(출처 `child`·`#<id> 쪼갬`)이 있는 옛 펼친 구획은 통과 — 인계 후속·`--parent` 자식은 풀어 주지 않는다)를 낸다. `issues` 를 import 하지 않는다(`issues` 가 이 모듈을 import 한다). | 없음 |
| `farwait.py` | **다른 PC 를 기다리며 맡겨 둔 것**(이슈 #20676)이다. 닿지 않는 PC 때문에 못 전한 답과 못 띄운 회차를 표식 `wait:pc` 와 사건 `pc_wait` 로 적고 고친다. 맡기는 것은 `batch._park_answer` 와 `issues._park_pc`, 다시 미는 것은 `batch.resume_on_pc`(배치 10분 차례)다. 팀으로 올리면 `teampromote._move_parked` 가 새 번호로 옮긴다. 한 번만 가게 하는 규칙은 모듈 머리에 있다. `tracker` 만 싣는다. | 없음 |
| `condwake.py` | **기다림의 깨울 대상 표지**(이슈 #20348)다. 조건 글(판 상태 줄 `기다림 <날짜> — <조건>`·이슈 행 `resv_cond`) 끝에 ` [깨울 대상: #N · #N 판 k · 큐 R]` 를 붙여 기계가 읽게 한다 — 스키마를 늘리지 않는다. `parse`(없거나 꼴이 틀리면 [])·`fmt`·`attach`(옛 표지는 갈아 끼운다)·`strip`·`describe`, 대상 상태 `state`(`met`·`failed`·`pending`·`missing`), 새 기다림 검사 `check_new`(없는 대상·자기 이슈·실패한 요청 400, 이미 다 끝났으면 409 — `issues._handoff_wait_until` 이 쓰기 앞에서 부른다), 표지 없이 `#숫자` 만 든 조건의 안내 `hint`, 안내 문장 `GUIDE`(정본은 `pan_ledger.WAIT_GUIDE`)를 낸다. `pan_ledger`·`tracker` 만 import 한다. 깨우는 쪽은 `batch.wake_cond_met`(머지 워커 `--tick` 의 한 단계 — 대상이 모두 끝나면 날짜 전에 `_wake_due(met=…)` 로 깨운다. 머지 요청 대상은 같은 일로 다시 올린 요청을 따라가고(`last_try`), 실패·취소로만 끝났으면 수리가 사람에게 넘어갔을 때 `[조건 대상 실패]` 한 번, 이슈 #20837), 「X 머지 뒤 깨운다」의 X 실패 알림은 `batch.notice_failed_merge_waits`. 거는 쪽은 `bin/issue-followup --cond-issue <번호>[:<판>] --cond-merge <요청번호>` → [`docs/sessions.md`](sessions.md) 「기다림과 깨우기」 | `pan_ledger.py` 행 |
| `pan_check.py` | **판 장부 점검**(이슈 #1779 D7)이다. `remind.py` 의 둘째 절이 매일 08:30 마감 요약 다음에 부른다(마감이 0건이어도 돈다, 실패해도 종료 코드는 마감 절 규칙). `candidates(conn, now, live=, doc_texts=)` 가 항목 a~l(멈춘 트랙 · 깨우지 못한 기다림 · 오래된 `wait:merge` · 꺼진 push 재개 · 이틀 넘은 `hold:no-launch` · 백스톱 · 게이트 밖 길로 닫혔는데 판이 남음 · 결정 재개 대기 하루 넘게 · 문서엔 판 목록, 이슈엔 장부 없음 · 부모가 닫혔는데 세션이 한 번도 없는 자식 · 장부 이상 · 끊긴 꼬리)마다 `{id, title, why}` 를 고른다. l 은 `chain_state.kind_of` 가 `broken` 으로 가른 열린 이슈만 올리고(산 세션이 있거나 보관 중이면 빠진다), 이 모듈이 `chain_state` 를 `candidates` 안에서만 싣는다 — 「사슬 상태」 절. 문턱은 `STALL_DAYS`·`OLD_WAIT_DAYS`·`NO_LAUNCH_DAYS`·`CLOSED_SCAN_DAYS`(1·2·2·7일)다. 산 세션은 레지스트리(`sessguard.registry_rows`·`live_bound`)로 재고 못 읽으면 a 와 l 을 건너뛰고 그 사유를 각각 싣는다. i 는 이슈 커밋이 만진 설계서·계획서(`issue_docs.collect`, 발견 스캔 없음)를 저장소 기준 브랜치 끝(`git show <base>:<path>`)에서 읽는다. 옛 펼친 구획(상태 줄 없음 + 쪼개기 자식)은 `pan_ledger.close_gate` 와 같은 잣대로 a·g 에서 뺀다. 보관 중인 이슈는 어느 항목에도 올리지 않는다(`tracker.archive_visible`, 오늘은 받은 `now` 로 묶는다 — 이슈 #712). `digest` 는 항목마다 한 줄(`remind.MAX_TITLES` 건까지 번호·제목, 나머지는 개수), `run` 은 종류 `pan_check`(통지 밖 — 폰이 울린다)로 하루 한 번(dedup `pan_check:<오늘>`) 보낸다. 비면 보내지 않는다. 읽기만 한다 — 띄우거나 고치지 않는다. 세는 로그 머리(`[이어가기 백스톱]`·`[머지 재개] 같은 이슈 —`·`[push 재개 끔]`·`[결정 재개 대기] 남은 결정`)는 쓰는 쪽 글자의 사본이고 시험이 같은 값인지 잰다. f 의 사슬 백스톱 말(「폭주 백스톱」)은 자동 발사 결과 줄을 싣는 머리(`LAUNCH_MISS_HEADS` — `next_view.AUTO_MISS_HEADS` 와 같은 이슈 깨우기 두 머리)에서만 센다(`[잔여 본문]` 이 인용해도 울리지 않게). 알림 제목의 건수는 서로 다른 이슈 수다. | 없음 |
| `chain_state.py` | **이슈 사슬 상태 판정**(이슈 #1947)이다. 열린 이슈가 어느 갈래(결정 기다림·도는 중·머지 큐·선행 기다림·보관·보류·끊김·사건 예약·지난 예약·예약·닫을 차례·띄울 차례나 대기)에 있는지, 자동 재발사가 끊겼는지, 사슬의 꼬리가 누구인지, 다시 시작할 지점이 어디인지를 읽기만 해서 말한다. 이슈 하나는 `kind_of`, 사슬 하나는 `build`, 열린 사슬 목록은 `open_chains` 가 낸다. 화면(작업 목록·만든 순·지금·이슈 상세 머리 줄과 계보 카드)·CLI·서버 API·아침 점검 l 이 모두 이 모듈 하나를 부른다. `build(work=True)` 는 키 `work`(이슈 #20134, 처음 이슈 아래 일의 막는 것·남겨 둔 것·끝)를 더한다 — 기존 키와 뜻은 그대로다. | 「사슬 상태」 절 |
| `recheck.py` | **다시 챙길 날의 판정과 글**(이슈 #20147)이다. 새 상태 없이 보관 날짜 `archived_until` 에 `wait_since`(기다린 첫날)와 `wait_note`(기다리는 것)를 더해, `wait_since` 가 차 있으면 다시 챙길 날로 읽는다. 자동 발사가 잡혀 있나(`held` — 날짜가 지나도 잡혀 있다), 챙길 차례인가(`due`), 행·판·보관함·메뉴·정보 면·폰 알림의 글, 내 차례 안의 차례와 접기(`order_key`·`layout`)를 여기 하나가 낸다. 자동 발사 문(`launchgate`)이 싣는 모듈이라 표준 라이브러리만 싣는다. `tracker`·`next_view`·`diagnose` 도 싣지 않는다. | 「다시 챙길 날」 절 |
| `recheckact.py` | **다시 챙길 날 넣기·지우기·되돌리기**(이슈 #20147)다. 창에서 누른 것을 검사하고 쓴다(`put`·`clear`·`undo`). 날짜를 지울 때 「사람이 띄울 판」 표식을 먼저 달지(`needs_manual`)와 지운 뒤 가는 구획(`dest`)도 여기서 정한다. 검사와 쓰기가 쓰기 잠금 하나 안이고 거절하면 아무것도 안 남는다. `issues`·`batch` 를 싣지 않는다. | 「다시 챙길 날」 절 |
| `recheck_view.py` | **다시 챙길 날 창과 입구 조각**(이슈 #20147)이다. `GET /issues/<N>/recheck` 의 화면과 조각, `POST /issues/<N>/recheck` 의 폼 풀기를 맡고, 행 메뉴 줄(`menu_items`), 판·시트의 사실 셋(`facts_html`)과 두 단추(`two_buttons`), 정보 면 줄(`head_line`)을 그린다. 쓰기는 `recheckact` 다. `issues` 를 싣는 모듈이라 `issues` 쪽은 이 모듈을 함수 안에서 늦게 싣는다. | `console-screens.md` 「다시 챙길 날 창」 |
| `reserve.py` | **예약 판정과 낱말**(이슈 #20018)이다. 판 장부에서 안 끝난 판이 모두 기다림이거나 이슈 행에 날짜가 적혀 있으면 예약이고 날짜·조건·지났는지·까닭을 낸다(`of`, 이슈 행만 보는 순수 함수는 `of_row`). 예약을 어디에 적을지도 여기서 정한다(`target_pan`). 「예약 12-13」·「지난 예약 11-27」·「뜨면 먼저: …」 글도 여기 하나다. 갈래는 `chain_state.kind_of` 가 정하니 이슈의 차례를 말하는 화면은 이 모듈로 예약인지 판단하지 않는다. 상태 낱말만 보이는 자리(찾기, 프로젝트, 요건, 일정, 주간 보고, 기록의 후속 줄, 요약 재료, 발사문)는 상태와 본문과 `resv_at` 만 읽는 `state_word`·`row_date` 를 쓴다. `issues`·`flow`·`batch` 를 싣지 않는다. | 「예약」 절 |
| `resvact.py` | **예약 걸기와 취소**(이슈 #20018 판 4)다. 사람은 화면에서 `book`·`cancel`, 세션의 날짜 인계는 장부 없는 이슈에서 `put` 을 지난다. 걸 수 없는 까닭(`blocked`·`cancel_blocked`)도 여기 하나라 단추와 창과 서버 거절이 같은 말을 한다. 검사와 쓰기가 쓰기 잠금 하나 안이고 거절하면 아무것도 안 남는다. `issues`·`batch` 를 싣지 않는다. | 「예약」 절 |
| `resv_view.py` | **예약 창**(이슈 #20018 판 4)이다. `GET /issues/<N>/resv` 의 화면과 조각, `POST /issues/<N>/resv` 의 폼 풀기를 맡는다. 무엇이 바뀌는지는 `diagnose.plan`, 쓰기는 `resvact` 이고 여기는 그리기만 한다. 같은 날 예약이 몇 건인지는 창을 열 때 한 번 센다. 깨우기에 동시 상한이 없어 몰린 날을 알고 고르게 하려는 것이다. | `console-screens.md` 「예약 창」 |
| `machinewait.py` | **기계가 깨울 세션인가**(이슈 #20142)다. `of(conn, 이슈 행)` 이 머지나 push 를 기다리는 이슈면 무엇을 기다리는지(`Wait` — 종류와 이슈 번호), 사람 몫이면 None 을 낸다. 꼬리표만 보지 않고 깨우는 쪽(`batch.merge_waiters`)과 같은 조건을 본다 — 깨우기가 막혔거나(`launchgate`) 열린 결정·승인 대기가 있거나, 기다리던 머지가 취소됐거나 실패해 저절로 안 풀리면(`merge_queue.self_heals`) 사람 몫이다. 세션 목록, 대화 면(`peek`, 5초 기억)이 부르고 폰 알림(`tick._stops`)은 세션 목록의 판정을 빌린다. 질문 카드·권한 요청·계정 한도는 부르는 쪽이 먼저 본다. 세션이 글로 물은 것(`ask`)과 막힘은 꼬리표가 이긴다 — 잡 상태로는 둘을 못 가른다. | 「지금 줄」 표 |
| `stuck.py` | **막혀 쉬는 세션이 무엇을 기다리나**(이슈 #20698)다. 대화 기록의 마지막 글을 읽어 사람에게 바란 문장(`Read.want` — 빈 글은 묻지 않음, None 은 못 읽음), 기다린다고 짚은 옆 세션(`peer`), 결정 답을 기다린다고 가리킨 이슈(`issue`)를 낸다. 물음 규칙은 멈춤 훅과 함께 쓰는 `claude-plugin/lib/asktext.py` 의 `wanted` 다. `peer_wait` 는 그 상대가 살아 있고 말을 주고받은 지 60분 안일 때만 `machinewait.Wait("peer", …)` 을 낸다. 세션 목록(`Signals.want`·`machine`), 대화 면(`sessionchat.rest_of`), 대화 목록(`plainlist`), 폰 알림(`tick._stops`)이 읽는다. 못 읽었으면 묻지 않은 것으로 치지 않고 옛 판정대로 둔다. | 「지금 줄」 표 |
| `acctroom.py` | **계정 여유 스냅숏**(이슈 #20259, 넓힘 #20275)이다. 개인 플러그인 tick 이 5분마다 계정별 주간 사용 %·초기화 시각·5시간 사용 %·활성 여부와 자동 전환 칸(`switch_pct` 기준·`next` 바꿀 계정·`switched_at` 마지막 전환 시각)을 `publish` 로 적고(`~/.watchdog/acct-room.json`, 원자 쓰기), 읽는 길이 둘이다. `read` 는 자동 발사 문(`launchgate.acct_block`)이 쓴다 — 판정 계정의 쓴 % 이고, 자동 전환이 켜져 있고(`switch_pct` > 0) 바꿀 계정의 % 를 알면 활성 계정과 바꿀 계정 중 덜 쓴 쪽이다(활성 계정이 기준에 닿았으면 5분 안에 바꿀 계정으로 바뀌고, 바꿀 계정이 더 썼으면 전환이 안 일어나므로). 아니면 활성 계정이고, 활성 표시가 없으면 가장 여유 있는 계정이다. `active` 는 한도 깨우기(`limitwake`)가 쓴다 — 활성 계정의 두 창(주간·5시간)과 자동 전환 칸이다. 초기화가 지났으면 0 이다. 파일이 없거나 45분 넘게 낡았거나 꼴이 깨졌으면 None — 브레이크도 깨우기도 꺼진 것과 같다. 새 칸이 없는 옛 꼴 파일도 그대로 읽는다. `config` 와 표준 라이브러리만 싣는다. 스냅숏을 쓸 때 계정 한 줄씩 표본 기록 `~/.watchdog/acct-room-log.jsonl` 에 덧붙인다 — 받은 때 `at` 기준, 그 계정 마지막 표본보다 60초 넘게 늦을 때만 적고(캐시의 옛 점은 안 적는다) 8일 넘은 줄은 걷는다, 실패는 삼킨다(이슈 #20511). `mark_active(이름)` 은 사람이 계정을 바꾼 바로 뒤에 활성 표시만 옮긴다(이슈 #20744) — `ts` 와 사용량은 그대로 두고 전환 기록과 표본도 안 적으며(다음 `publish` 몫), 못 적으면 False 다. | 「사슬 상태」 절 |
| `launch_answer.py` | **보통 결정 카드의 답으로 띄우기**(이슈 #20724)다. `check(conn, row, addr, reading)` 이 `issue-launch --decision` 이 댄 결정을 확인한다. 사람이 화면에서 한 답인지(`by_person` — 답 로그 줄의 출처와 라우트), 제목이 이 이슈를 물었는지, 보기 답이 정해진 꼴(`_OPT_RE`)인지, 글 답에 안 띄운다는 말이 없고 세션이 읽은 뜻을 댔는지 보고 모르면 거절한다. 쓰지 않는다 — 여닫기는 `launchmode.open_answer`·`close_answer` 다. | 없음 |
| `launchgate.py` | **자동 발사 문**(이슈 #20018)이다. 사람이 안 누른 발사가 이 이슈를 띄우면 안 되는 까닭 하나를 `block(conn, row, by=…)` 이 낸다(사람 보류, 보관, `hold:no-launch`, 열린 결정, 결정 차단, 미완 선행, 예약 차례). 길 `by` 마다 보는 까닭이 다르고(`queue`·`date`·`event`·`own`·`answer`·`hand`), 어느 자리가 어느 길인지는 `tracker.launch_queue` 주석이 센다. 고르는 쪽이 한 번, `issues._auto_launch` 가 발사 바로 앞에서 한 번 묻는다. 막힌 줄 `launch-held: <까닭>` 은 발사 실패가 아니라 로그도 알림도 안 남기고 실패로 세지 않는다. 계정 여유 브레이크(이슈 #20259)는 `block()` 밖의 `acct_block(conn, by)` 이다 — own·event·queue·date 길만, 판정 계정의 주간 사용이 `launch.acct_floor` 이상이면 까닭을 낸다(스냅숏 `acctroom`). 자동 전환이 켜져 있으면 활성 계정과 바꿀 계정 중 덜 쓴 쪽으로 판정한다 — 둘 중 하나에 여유가 있으면 막지 않고, 바꿀 계정이 없으면(하루 상한·후보 없음) 활성 계정으로 판정해 오늘처럼 막는다(이슈 #20275). `acct_block` 의 맨 앞은 구동기의 자리(`slot_block`, 이슈 #20731)이고, 짧은 호출(`askdraft`) 말고 사람이 시킨 길까지 모두 본다. `issues`·`batch` 를 싣지 않는다. | 「사슬 상태」 절 |
| `launchmode.py` | **이슈의 방향**(이슈 #20611)이다. 이슈 행의 `launch_mode`(조사만, 설계까지, 설계 확인, 머지 전 확인, 처리)를 읽고 적는 일(`recorded`, `record`)과 이번 회차의 방향을 고르는 규칙이 있다. 자동 회차는 `auto`(적힌 방향, 처음 뜨는 회차의 설정 칸, 낳은 이슈의 승인 방향, 설정 `launch.mode` 차례), 사람이 누르는 폼의 처음 값은 `manual`, 같은 일을 잇는 회차는 `carried` 다. 조수와 일반 대화, 조정 이슈에는 적지 않는다(`takes_mode`). 승인 카드를 올리고(`ask`) 사람의 답을 승인 표 `launch_ok` 에 적고(`approve_on_answer`), 거둔 승인으로 머지 큐에 선 요청을 내리고(`_pull`), 머지 등록의 거절 글을 낸다(`refusal`). 「위임대기」 이슈의 띄우기 승인을 적고 읽고 쓰는 것(`_answer_launch`, `launch_ok`, `spend_launch`)과 녹음 지우기 승인(`thought_cards`, `_answer_thoughts`, `thoughts_card`, `spend_thoughts`, 이슈 #20838)도 여기다. 승인 기록을 읽고(`design_ok`, `open_merge_ok`) 승인을 받는 방향의 발사문 「멈추는 자리」 절을 짓는다(`stop_section`). `issues` 를 싣지 않는다. | [`console-screens.md`](console-screens.md) 「방향 다섯과 승인」 |
| `limitcase.py` | **한도 세션 판정 하나**(이슈 #20290)다. `case`(순수)가 계정 한도·로그인 끊김으로 선 세션 하나를 관제소 몫(`console`)과 사람 몫(`human`)으로 가르고 깨울 시각·꼬리·머리·지금 줄 글을 낸다. `of_row` 가 세션 목록 행에서 설정(`launch.limit_wake`)·스냅숏(`acctroom`)·깨운 기록을 읽어 `case` 를 부르고, 읽기는 파일 변화와 30초 칸으로 되풀이를 막는다. 이슈 목록·세션 목록·대화 지금 줄·막힘 알림 거르기·`limitcard` 가 이 판정 하나를 읽는다. 개인 플러그인을 import 하지 않는다. | 「세션 판정과 알림 카드」 절, [`sessions.md`](sessions.md) 「판정 하나와 알림 카드」 |
| `limitcard.py` | **한도 알림 카드**(이슈 #20290)다. 한도·로그인 끊김 세션을 한 판에 카드 하나(표지 `wd.acct`)로 알린다. 판 상태 `config.LIMIT_CARD_PATH`, 차례 1·1′·1″·2, 소리는 소리 표지 실린 요구 `acct_limit` 에만, 조용한 고쳐 쓰기는 울린 판이면 표지 없는 `acct_limit`·아니면 통지 `limit_wake`. `batch.limit_card`(10분 tick)와 플러그인 `on_switch` 가 부른다. 개인 플러그인을 import 하지 않는다. | 「세션 판정과 알림 카드」 절 |
| `limitwake.py` | **한도로 선 세션 깨우기**(이슈 #20275)다. 배치 10분 tick 이 `resume_on_acct` 바로 앞에서 `batch.limit_wake` 로 부른다. 활성 계정의 주간·5시간이 둘 다 기준 밑이면(`acctroom.active`) 계정 한도 줄(`transcript.limit_hit`)로 멈춘 세션에 깨우는 글을 넣거나, 꺼졌으면 이어 띄운다. 판정(`pick`)·흐름(`run`)·수집(`collect_live`)이 나뉘고 부수효과는 모두 인자라 시험이 가짜로 돈다 — `batch` 를 import 하지 않는다(순환, `sessguard` 는 묶음 출처 표만 쓴다). 잡 이름을 모른다 — 빼는 잡은 잡 행 표지 `limit_wake: False`(`skip_jobs_of`)가 정한다. 안전 막이는 코드 상수다. | 「한도로 선 세션 깨우기」 절 |
| `diagnose.py` | **이슈 진단**(이슈 #20018)이다. 이슈 하나의 결론 두 문장, 근거 여섯 줄(판 장부, 이슈 상태, 산 세션, 열린 결정, 머지, 예약), 마지막 기록, 고치는 동작과 「누르면 바뀌는 것」을 `of(conn, row, ctx)` 가 낸다. 판정은 `next_view.launch_ctx` 가 실은 `chain_state.kind_of` 결과를 그대로 쓰고 읽기만 한다. 바뀌는 것의 글은 `tests/test_diagnose.py` 가 그 동작을 정말 한 뒤의 DB 와 견준다. 화면 쪽 노하우는 `console-screens.md` 「머리 줄을 펴면 나오는 진단」이다. | 「사슬 상태」 절 |
| `chain_cli.py` | `watchdog chain` 의 글 꼴(이슈 #1947)이다. `bin/chain` 이 서버 API 의 JSON 을 받아 이 모듈로 사슬 한 줄·목록 한 줄·「왜 · 막힌 줄 · 다시 · 인계」 블록을 만든다. 목록 한 줄의 재료(`head_item`·`chain_span`·`list_line`)는 이슈 화면 「사슬」 보기(`chain_view.py`, 이슈 #1956)도 함께 부른다. 끊김과 꼬리 같은 공용 낱말은 `chain_words` 에서 가져가 화면과 CLI 가 다른 말을 하지 않게 한다(판정 모듈 `chain_state` 는 싣지 않는다). | 「사슬 상태」 절 |
| `chain_words.py` | 사슬 상태의 공용 낱말(이슈 #1955) — 역할 낱말·세션 모름 줄·목록 정렬 순위·시각 글 꼴. `chain_state`(판정)와 `chain_cli`(CLI 글 꼴)가 함께 싣는다. 표준 라이브러리 밖을 싣지 않는다. | 「사슬 상태」 절 |
| `inbox.py` | **인박스 `/inbox`**(이슈 #354)다. 이슈 이전(以前)의 캡처 층이고, 조각(`issue.kind='idea'`)을 던지기, 기르기, 발사로 다룬다. 화면 마킹(이슈 #1120)의 마크와 마킹 묶음도 여기서 만든다(`handle_mark`, `mark_status`, `mark_preamble`). 한 마크의 자리 1~6곳(`parse_places`, 본문 `mark_body(places=)`)과 자리 그림(`take_pics` 검사, 마크 행 첨부 `mark-<번호>-<n>.jpg`, 발사 전 묶음으로 옮기기 `carry_mark_files`)도 여기다(이슈 #20485 판 2). | [`console-screens.md`](console-screens.md) `/inbox` 절 |
| `web/inbox.js` | 인박스 조각 발사 폼 스크립트(이슈 #20028)다. 「바꾸기」에서 고른 저장소의 띄우기 줄(`template[data-ib-line]`)로 갈아 끼우고 잠긴 「띄우기」를 푼다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 |
| `teammarks.py` | **팀 포털 화면 마크 불러오기**(이슈 #2182)다. 143 빌드 서비스의 `GET /ledger/api/team-marks` 를 읽기 토큰으로 당겨 화면 경로마다 팀 마킹 묶음(`inbox.TEAM_MARK_TAG`) 밑의 마크 조각으로 만든다. 중복은 커서(`setting` 표 `team_marks.after`)와 출처(`source=team-mark:<번호>` 유일 색인) 두 겹으로 막는다. 팀 포털에서 이미 처리된 마크는 담지 않고, 승격한 이슈의 번호를 마크 되적기 API 로 마크에 적는다(이슈 #2184, 실패는 `team_marks.link_pending` 에 미뤄 다음 불러오기가 다시 적는다). 찍은 사람이 내가 아니고 내 팀 로그인을 알면 인박스 조각이 아니라 찍은 사람마다 받은 요청 이슈(`markreq` 본문, 출처 `tracker.PORTAL_MARK_HEAD`, 20곳을 넘으면 이슈를 더)를 세운다(이슈 #20442). `auto_tick`(1분 고리 `start_thread`, 설정 `mark.portal`)이 담당자 콘솔에서 저절로 `pull` 하고(`_pull_lock` 하나로 손 단추와 안 겹친다, 결과는 `team_marks.auto`·`auto_state`), 되적기를 하려 한 이슈(`link_issue`)를 `team_marks.watch` 에 두었다가 닫히면 마크에 `{"state": "done"}` 만 적는다(`settle_closed`). | [`console-screens.md`](console-screens.md) `/inbox` 절 「팀 포털 마크 불러오기」 |
| `markonce.py` | **같은 마크를 한 번만 담는 막이**(이슈 #20568)다. 답을 듣기 전에 화면을 떠난 브라우저가 같은 마크를 또 보내면 앞의 답을 돌려주고 새로 만들지 않는다. 열쇠는 보낸 주소와 폼 칸 `id`(마크의 id)이고, 내용이 달라졌으면 새로 처리하며, 실패한 답은 기억하지 않는다. 처리 중이면 끝나기를 25초까지 기다린다. 프로세스 메모리에 100개, 24시간까지만 둔다. `console.py` 의 `/inbox/mark` 와 `/issues/<id>/sessionchat/mark` 가 `run` 을, `GET /inbox/mark?id=` 가 `state` 를 부른다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 화면 마킹 |
| `markbatch.py` | **보낼 마크 묶음**(이슈 #20442)이다. 팀원 콘솔이 화면에 찍은 마크와 그림을 DB 곁 `markbatch/` 폴더에 들고 있다가, 사람이 보내면 10초 유예 뒤에, 안 보내면 조용한 시간(`mark.quiet`)이 지나서 `newissue._to_keeper` 로 관제소 담당자에게 이슈 하나로 보낸다. 담당자가 없거나 다섯 번 실패하면 인박스에 담는다. 보내는 중인 묶음을 먼저 적고 부르므로 도중에 꺼져도 이슈가 둘이 되지 않는다. 라우트는 `GET /mark/batch`·`GET /mark/pic/<열쇠>`·`POST /mark/add`·`POST /mark/op`, 스레드는 `mark-batch`. | — |
| `markreq.py` | **화면 마킹 요청의 본문 꼴**(이슈 #20442)이다. 팀원이 화면에 찍은 마크를 관제소 담당자에게 보내는 이슈의 본문을 `body` 로 짓고 `parse` 로 읽는다. 메모는 줄마다 `> ` 를 붙여 본문 줄을 흉내 내지 못하고, `parse` 는 도로 지은 글이 한 글자라도 다르면 None 이다. 출처 둘(`tracker.MARK_SEND_SRC`·`PORTAL_MARK_HEAD`)과 받은 요청 조건은 `tracker.received_clause`. | — |
| `decisions.py` | **결정 대기함 `/decisions`**(이슈 #404)다. `[결정 필요]` 로그를 `issue_decision` 개체로 다뤄 이슈별로 묶어 답한다(옵션 버튼, 기본값, 자유 답변). 되돌림 구역은 사람이 안 고른 확정 후 7일이다. 기본 보기엔 한 줄 링크만 두고 행과 폼은 `?f=revert` 에만 있다(이슈 #570). 필터는 4종이다(`?f=` 열림, revert, expired, all).<br>최근 등록이 위다(이슈 #477 1항). 뒤집는 자리는 표시 한 곳이고, `tracker.decisions` 의 `ORDER BY issue_id, seq` 오름차순 계약은 그대로다. 만료 스윕, `_fold_carry_chains` 백필, CLI 가 그 순서를 전제한다. 묶음 정렬 키는 이슈 id 가 아니라 그 묶음에서 가장 늦게 등록된 결정의 created 다.<br>「제안」은 `decision_model` 의 `suggest` 가 정한다 — 기본값, 없으면 물음마다 하나뿐인 권장(이슈 #20056). 저절로 확정하는 쪽은 기본값만 본다.<br>답과 되돌림, 읽기 경로는 표 아래 문단에 있다. | [`console-screens.md`](console-screens.md) `/decisions` 절 |
| `settle.py`·`settleflip.py`·`settled_page.py` | **묻지 않고 정하기**(이슈 #20794)다. 종류를 단 물음을 관제소가 권한 보기로 정할지 물을지 서버에서 가르고(`settle`), 사람이 정한 것을 뒤집어 세션이나 후속 이슈에 전하고(`settleflip`), 저녁 한 장 `/decisions?f=revert` 를 그린다(`settled_page`). | `settle.py`·`settleflip.py`·`settled_page.py` 절 |
| `said.py` | **사람 말 목록과 처리**(이슈 #20836)다. 사람이 보낸 글, 글로 적은 결정 답, 옮긴 말, 뒤집기를 기록에서 뽑고(`asks`), 말마다 세션이 어떻게 받았는지를 표 `said_mark` 에서 읽는다. 다르게 한 줄을 사람이 뒤집은 뒤 어떻게 됐는지(`result`)와 산 세션에 답을 넣을 때 처리를 남기라는 글(`answer_note`), 새 회차 발사문의 「처리를 남길 사람 말」 절(`prompt_block`)도 여기서 짓는다. | `said.py` 절 |
| `scopeout.py` | **합격선의 「밖」**(이슈 #20836)이 열린 이슈가 이미 하는 일인지 낱말로 맞춘다(`same_work`). 낱말 둘 이상이 맞고 짧은 쪽의 절반 이상이면 세 건까지 거절문(`refusal`)에 싣는다. 부르는 곳은 세션 CLI 의 합격선 결정(`issues._cli_decision_refusal`, 제목에 「합격선」)과 `issue-scope --out`(`handle_scope_api`)뿐이고 사람의 화면 폼은 안 거친다. 지나는 길은 번호를 글에 적거나 `--not-same <번호>`다. | 없음 |
| `secretask.py` | **비밀값 카드와 값의 출입**(이슈 #20726)이다. 청하기(`ask`), 사람이 넣기·안 넣기·지우기(`fill`·`decline`·`drop`), 세션이 꺼내기(`take`), 쓸어 지우기(`sweep`, tick 이 부른다). 값을 두는 일과 답을 적는 일은 한 쓰기 거래 안에서 한다. 무엇을 청했나는 표 `secret_ask` 에 있고 팀 서버로 안 간다. 닫기 처리기에 걸지 않는 까닭은 이슈를 닫는 길이 여럿이라서다 — 꺼낼 때마다 이슈 상태와 시한을 다시 본다 | [`console-paths.md`](console-paths.md) 「비밀값 넘기기」 |
| `secretstore.py` | **비밀값 보관 자리**(이슈 #20726)다. DB 밖 0700 폴더에 값 하나를 조각 둘과 기록 하나로 둔다(json 이 없으면 없는 값). 폴더는 관제소마다(상태 뿌리와 DB 자리) 다르다 — 사본 콘솔의 지우기가 운영 값에 닿지 않게. 시험이 `WATCHDOG_SECRET_DIR` 없이 부르면 진다. 크기·최장 보관은 코드 상수다 | 없음(머리말이 정본) |
| `secretmask.py` | **명령 출력에서 비밀값 가리기**(이슈 #20726)다. 원문과 바뀐 꼴(`forms`)을 `[가림: 이름]` 으로 바꾸고, 조각나 오는 출력은 덜 온 꼴일 수 있는 꼬리만 붙든다. `bin/secret-run` 이 실으므로 관제소 모듈을 import 하지 않는다. 일부러 바꿔 찍는 것은 못 막는다 | 없음(머리말이 정본) |
| `secretgate.py` | **저장하기 앞에서 비밀값을 막는 문**(이슈 #20765)이다. 길 표(`ROUTES`·`PLUGIN_ROUTES`)가 POST 길마다 훑는지, 안 훑으면 까닭이 무엇인지를 적고 표에 없는 길은 훑는다 — 새 POST 길을 만들면 여기 한 줄을 적는다(`tests/test_secretgate.py`). `scan` 이 본문(폼·multipart·JSON·날 글)과 질의, 첨부를 `teampromote._secret_rules` 로 훑어 자리, 줄, 종류만 내고, 헛걸림 빼기(`_noise`)는 여기에만 둔다. 1MB 한 덩어리 글에서 느린 scrub 규칙 둘은 여기서만 상한을 둔 꼴(`_QUICK`)로 돌린다. 첨부는 UTF-16 과 CP949 도 읽는다. 녹음 자동 수거의 올리기는 빼고(`_intake`) 사람의 폼만 본다. 승인(`allow`·`allowed`)은 같은 길의 같은 칸에서 같은 값이 걸린 요청에 10분 듣는다. 결정 하나만 실은 `answers` 는 그 결정의 `/answer` 와 같은 길로 친다(`_place_key`). `place` 는 값 카드를 만들 수 있는지 판정하고 `make` 가 만든다. 규칙을 못 읽으면 `scan` 이 None 이고 부르는 쪽은 저장한다. 저장을 막는 자리는 `console.Handler._secret_gate` 하나이고 `/secret/check` 가 같은 `scan` 으로 보내기 전에 잰다. 막으면 422 이고, 사람 화면에는 `payload`(JSON)나 `page_html`, 명령에는 평문(`/api/` 는 `{"error"}`)이 간다. 쓰기 토큰이 없는 요청에는 걸렸다고 말하지 않는다. 「그대로 저장」은 저장된 뒤 그 이슈에 `[검사 넘김]` 한 줄을 남긴다(`_secret_gate_note`) | [`console-paths.md`](console-paths.md) 「비밀값 넘기기」 |
| `web/secretgate.js`·`web/secretgate.css`·`web/secretgate_float.css` | **비밀값으로 보여 막힌 알림**(이슈 #20765)이다. `window.wdSecret`(`answered`·`ask`·`check`)를 연다. 감싼 `fetch` 와 화면째 폼은 여기서 받고, `XMLHttpRequest` 로 보내는 화면은 직접 부른다. 10초 들고 있는 결정 답(`web/deccard.js`, `web/swipe.js` 의 `defer`)은 친 글이 있으면 들고 있기 시작할 때 `check` 로 묻는다. 셸 밖 창(리포트, 문서)에는 `ui.mark_float` 가 싣는다. 셸 번들 앞쪽에 둔다 — 맨 위에 뜨는 층이라 Esc 를 먼저 받아야 한다 | [`console-screens.md`](console-screens.md) 「비밀값으로 보여 막힌 알림」 |
| `secret_page.py`·`web/secret.js`·`web/secret.css` | **값 넣는 화면** `/secret/<번호>`(이슈 #20726)다. 친 값은 응답에 되돌리지 않는다 | [`console-screens.md`](console-screens.md) 「`/secret/<번호>` 비밀값 넣기」 |
| `proofask.py` | **API 세션이 청하는 독립 확인**(이슈 #20731)이다. 항목표를 받아 `proof.py` 규칙으로 재고 `<상태 뿌리>/proof-ask/<이슈>/<회차>/` 에 증거 자리를 짓고 카드를 올린다(`ask`). 사람이 누르면 발사문 그대로 Claude 확인자를 한 번 띄우고(`press`), 결과는 `outcome` 하나가 관제소 사본만 읽어 낸다. 받는 것만으로는 아무것도 안 뜬다. 확인자가 `RUN_MAX_S`(2시간)를 넘겨 살아 있으면 그 세션 번호의 프로세스만 끝내고 「확인 못 함」으로 적는다(결과를 묻는 자리와 tick 의 `sweep`). 띄웠는지는 `launch.json` 이 정본이라, 있는데 카드가 열려 있으면 `press`·`decline`·`ask`·`sweep` 이 답을 마저 적는다(`_settle_up`). 띄우는 부름이 돌아오기 전에는 `launching` 이 서 있고 120초(`BOOT_MAX_S`)까지 도는 것으로 친다. 닫는 이슈의 카드는 넘기지 않고 거둔다(`put_away`) | [`console-screens.md`](console-screens.md) 「`/proof-ask/<번호>` 확인자 띄우기」 |
| `proof_page.py`·`web/proof_ask.css` | **확인자 띄우기 화면** `/proof-ask/<번호>`(이슈 #20731)다. 발사문 전문을 글자 그대로 싣고 그 sha256 을 폼에 싣는다 | [`console-screens.md`](console-screens.md) 「`/proof-ask/<번호>` 확인자 띄우기」 |
| `boxreport.py` | **API 세션이 올린 리포트의 확인 수**(이슈 #20731)다. 중계가 올린 리포트면(`driver.pins()`) 받을 때 `proofask.outcome` 의 셈을 띠로 그려 파일 맨 앞에 적는다(`receive`). 리포트가 댄 항목표의 sha256(`dr-ask`)이 확인받은 것과 다르면 「독립 확인 없음」이다. 제목·판정·할 일의 「확인됨」은 모두 확인된 때만 받는다. 열람 화면은 상자의 글을 `srcdoc` 틀에 두고 띠를 그 밖에 그린다(`page`). 딸린 묶음의 HTML 도 띠 아래 틀에 둔다(`asset`). 사람 눈에 안 보이는 글자의 목록(`unseen`)도 여기 있고 `proofask` 가 항목표를 받을 때 함께 쓴다. 다른 리포트는 온 바이트 그대로다 | [`console-screens.md`](console-screens.md) 「결과 리포트 보관」 |
| `verdict.py` | **회차 부품**이다. 회차마다 범위 diff, 나란히 놓기, 증적, 남은 판정을 고른다(`round_parts`, `session_bits`). 이슈 상세는 #1081 부터 이 부품을 시간순 타임라인(`timeline.py`)의 회차 시작 상자에 담고, 회차를 카드로 묶던 `render_session_cards` 는 호출부 없이 남았다(그물이 직접 부른다). 판정 화면 `/verdict` 자체는 접혔다. 이슈 #354 로 세웠다가 회차 204건에 판정 클릭이 1건이라 2026-09-08 에 되접었다. 라우트만 끊고 `render_page`, `handle_verdict` 는 남겼다. 그래서 `판정: 다시` 는 사람이 못 누르고, 회귀 관문은 함수 직접 호출 테스트뿐이다(이슈 #494 B5). | [`console-screens.md`](console-screens.md) |
| `timeline.py` | 이슈 상세의 시간순 기록(이슈 #1081)이다. `events` 가 DB 만 읽어 등록, 회차 시작과 끝, 로그, 결정 물음과 답, 커밋, 리포트, 머지 등록과 결과, 후속을 시각 오름차순으로 내고, `render` 가 세로선 하나로 그린다. 상세(`section`)는 새것을 위로 세 건만 펴고 나머지를 접으며 (html, 사건 수)를 준다(이슈 #2309). 흐름 패널은 시간 순이고 접지 않는다. 회차 끝은 mangru 시각(없으면 대화 기록 꼬리)을 알 때만 낸다. | [`console-screens.md`](console-screens.md) |
| `flow.py` | **작업 흐름의 행 모델**(이슈 #1082)이다. 행 하나가 열린 이슈 하나고(닫힌 이슈는 `/issues` 기본 접기 `collapse_chains` 로 그 뒤에 접힌다), 세션 축 다섯 조각(설계~리포트)과 머지 축 네 호(대기, 등록, 진행, 완료)를 단다. 세션은 세션 목록 10초 캐시 행(`sessionlist._assembled`)을 그대로 빌리고 새로 판정하지 않는다. 행의 `bucket`(`BUCKETS` — 내 차례, 진행 중, 계정 한도, 예약, 최근 끝남, 대기)을 달고(최근 끝남은 늦게 닫힌 `DONE_CAP` 개, 이슈 #1116. 작업 탭이 어느 묶음에 세우는지는 `issuegroup` 이 행의 `grp` 로 다시 가른다) 행 동작은 하나다(답하기, 터미널, 띄우기, 다시 띄우기, 승인, 재시도, 로그, 리포트, 열기). `rows` 는 순수 함수, `collect`·`build` 가 재료를 모으고 `one` 은 상세 패널의 사슬 하나만 조립한다. 세션 목록 캐시가 아예 없으면(첫 기동) 기다리지 않고 빈 세션 행과 「모으는 중」 알림(`sessionlist.PENDING`)으로 그린다. 행 동작 폼의 `back=flow` 를 받는 쪽 다섯이 `back_loc` 하나로 `/issues` 를 돌려준다. 행에는 옛 「지금」 화면 갈래 칸 `now`·`stall`(답 기다림·멈춤·돌고 있음과 멈춤 까닭, 이슈 #1214 — 할 일·맡길 거리가 읽는다)도 달리고, `back=now` 는 `/issues` 로 돌아간다(#20145 판 2). | [`console-screens.md`](console-screens.md) 「`/issues` 작업 목록」 |
| `donefacts.py` | **끝난 행 사실**(이슈 #2417)이다. 흐름 행 모델이 읽는 DB 사실을 IN 목록 쿼리로 일괄로 모은다 — 후속(`followups`: parent_id 자식 ∪ 그 이슈 `[인계]` 로그를 정규식 넷 `PAT` 로 읽은 번호, 한 단만), 열린 후속이 남은 닫힌 이슈(`open_parents`, 날짜 칼 없음), 부모 지도(`tree`), 이슈별 세션 수와 가장 나중 세션(`sessions`), 거기에 리포트·첨부 수와 마지막 보낸 글까지(`facts`), 팀 번호대 판정(`team_ids` — `teamrange` 로, 번호 상수 없이). HTML 은 만들지 않는다. `PAT` 를 넓히면 판단 15 의 오탐 사례(거꾸로 넘김, 맨 번호)를 시험으로 다시 잰다. | [`console-screens.md`](console-screens.md) 「`/issues` 작업 목록」 |
| `handdep.py` | **선행 옮기기**(이슈 #20539)다. 「인계」로 닫힌 이슈를 확정 선행으로 기다리던 열린 이슈의 선행을 마지막 받은 이슈로 옮기고 `[선행 옮김]` 한 줄을 남긴다(`move`). 띄우지 않는다. 받은 이슈는 `direct` 가 팀으로 올린 번호, 가장 최근 `--to` 표지, 후속 등록 줄, `[인계]` 글의 하나뿐인 번호 차례로 하나를 고른다. 닫기(`issues._move_deps`)가 부르고, 닫기가 못 옮긴 것은 배치 tick 의 `sweep` 이 줍는다. | 이 문서 「머지 뒤 대기 세션 재개」 |
| `now_model.py` | **옛 첫 화면 「지금」의 행 모델 — 재료로 남았다**(이슈 #1214, 쪽은 #20145 판 2 로 걷었다)이다. 흐름 행의 `now` 칸으로 답 기다림·멈춤·돌고 있음을 가르고(`partition`), 멈춘 시각을 재고, 「끝나면 →」 다음 판을 걷는다(`next_pans` — 흐름 판 덧줄). 옛 오른쪽 단 재료 `side`(결정·머지 수, push 대기 peek, 경고 `problems`, 「머지·내보내기」 저장소 행)는 부르는 화면이 없어 걷었다(이슈 #20229) — 그 peek 이 걸던 백그라운드 받기는 이슈 목록의 `console._kick_stale_fetch` 가 건다. 세션 목록을 아직 못 모았으면 행을 비운다(거짓 멈춤 방지). | [`console-screens.md`](console-screens.md) 「`/` 와 옛 「지금」 주소」, [`console-screens.md`](console-screens.md) 「이슈 밖 줄 — 걷었다」 |
| `now_view.py` | **옛 「지금」 쪽의 남은 조각 함수**(이슈 #1214 → #2349)다. 쪽(`render_page`)과 조각 넷(`/now/pins`·`/now/cards`·`/now/done` 그리기)은 #20145 판 2 로 걷었고, 남은 것은 다른 화면이 빌려 쓰는 함수다 — 사슬 줄(`chain_html`·`chain_short`)과 머지 띠의 「끝나면」 한 줄(`next_line`), 멈춤 행 보조 동작과 글(`_stall_secondary`·`stall_archive`·`stall_closing`·`stall_left`), 폼·대화 주소 도우미(`_form`·`_talk_href`), 멈춤 나이 글(`_stall_age`·`_stall_meta`). `next_view`·`todos`·`flow_view`·`merge_band` 가 부른다. `nw-` 이름은 이 파일·`shell.css` 에 산다(손댈 것 행 조각 `now_list.py` 는 시험만 불러 #20192 로 걷었다). | [`console-screens.md`](console-screens.md) 「`/` 와 옛 「지금」 주소」 |
| `decision_panel.py` | **결정 판 서버 함수**(이슈 #2349 Task 4)다. `render` 하나가 결정 행의 판 HTML(이슈 제목 · 결정 앞 기록 두 줄 · 물음마다 보기 줄 · 또는 현 상태 유지 · 글 덧붙이기 · 「보낼 답」 줄)을 폼(`form.dp`)으로 짓고, 행 꼬리(`tail`)·판 줄(`acts` — 밀어 두기·결정 화면에서 보기·이슈 열기)·앞 기록(`prior_lines`)·주 단추 첫 글(`go_label`)을 낸다. 미리 고르는 것은 밀어 두지 않은 결정이 하나이고 기본값이 있을 때뿐이고(`models`), 여럿이면 빈 채로 머리에 「제안대로 n건 고르기」를 둔다(이슈 #20056). 대화 화면 결정 카드(`talk_card`)와 세션 낱말(`session_word`)도 여기서 짓는다. 판은 복제본이라 `id`·`for` 를 쓰지 않는다. 이슈 화면(#2344)이 같은 함수를 부른다 — 이름·인자를 바꾸지 않는다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 「공유 결정 판」 |
| `web/decpanel.js` | **결정 판 클라이언트**(이슈 #2349 Task 5)다. 주 단추(원본·판·시트)마다 제가 선 `form.dp` 의 고른 값으로 글과 잠금, 「보낼 답」 줄을 맞추고, 바꾸면 폼에 `data-dirty`(시트 넘김 멈춤)를 단다. 누른 순간 그 판의 폼을 뜨고(`snap`), 원본 `[data-dp-go]` 누름을 받아 뜬 것만 POST 목록(그림 없는 답은 몇 건이든 `/issues/<id>/decisions/answers` 한 번, 그림 답은 유예 없이 결정마다 `/decisions/<id>/answer`)을 `esqSwipe.defer` 의 `o.posts` 로 10초 유예해 보내고, 「방금 처리」에 「답함」을 넣고 목록을 다시 받는다. 보낸 뒤 알림은 「#N 답을 보냈다 — 되돌리려면 이슈 정보의 기록에서 「다시 열기」」다(#20145 판 2). 데스크톱은 판을 같은 절 다음 행으로 옮기고 없으면 「손댈 것을 다 끝냈다」. 폰 시트의 결정 행이 사라지면 「이미 답했다」. 「제안대로 n건 고르기」는 빈 물음만 채우고 보내지 않으며, 채운 뒤에는 「채운 n건 비우기」가 된다(이슈 #20056). 순수 함수 `label`·`posts`·`state`·`fills`·`headLabel` 은 `window.esqDecPanel`(시험 `tests/test_decpanel_js.py`). `ui.ROWPANEL_JS` 뒤에 `ui.DECPANEL_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 「공유 결정 판」 |
| `next_action.py` | **다음 할 일 판정**(이슈 #1327)이다. 이슈 하나의 후보를 갈래 하나와 동작으로 접는 `decide(hits)` 한 곳을 할 일 화면(`card`)·상세 머리 한 줄(`for_issue`)·알림 묶음이 같이 쓴다. 갈래 차례 `ORDER` 는 머지 실패 → 멈춤 → 답 기다림 → 계정 → 안 본 리포트다(결정 2349.2 의 3). 옛 「지금」만 쓰던 경고·승인 대기 갈래(`LANES`·`now_facts`)는 걷었다(이슈 #20235). 계정 행(`account_hits`, 조각 자리 `now.next`)은 할 일 화면 계정 묶음이 읽고(재로그인만 — 이슈 밖 줄은 #20256 에서 걷었다), 안 본 리포트(`report_hits`)는 작업 목록 행 표지가 같은 판정으로 읽는다. 후보는 `collect` 가 흐름 행·`merge_queue.open_failures`·조각 자리 `now.next`(계약 `{"name", "href", "why", "p5", "p7", "switch_href"}`)·`tracker.unseen_reports` 에서 모은다. 열람 기록(`issue_seen`)의 적기·「봤음」·되돌리기도 여기다. | [`console-screens.md`](console-screens.md) 「`/todos` 할 일」, 「`/issues` 작업 목록」의 「이슈 밖 줄 — 걷었다」·「안 본 리포트 표지와 「봤음」·「안 봄으로」」 |
| `next_view.py` | **다음 할 일 머리 한 줄과 단추 조각**(이슈 #1327)이다. 상세 머리 한 줄과 그 조각(`GET /issues/<id>/todoline`), 알림 묶음 머리 행(`row_html`), 「봤음」 손잡이(`POST /issues/<id>/seen` — `fmt=json` 답에 `said`·`prev`·`undo`), 진단 조각(`GET /issues/<id>/diag`). 옛 손댈 것 조각 입구(`render_fragment`, `GET /now/next`)는 「지금」 쪽과 함께 걷었고 `PATH` 는 콘솔이 빈 조각으로 답하는 옛 주소로 남았다. 옛 지금 카드 `render_card` 는 #2349 에서 지웠다. `mark_go`·`go_act` 는 머리 줄의 주 동작(`data-nav-main`, 없으면 첫 단추 — 잠긴 단추·대화 링크 제외)에 `data-pact="id-go"` 와 폰 「이 화면」 칸 이름(여덟 자에 맞춰 앞 낱말을 뗀다)·아이콘을 단다. 조각도 같은 표식이다(이슈 #20111 판 4). | [`console-screens.md`](console-screens.md) 「`/` 와 옛 「지금」 주소」 |
| `web/diag.js` | **이슈 진단 손잡이**(이슈 #20018 판 3)다. 상세 머리 줄과 진단 조각(판·시트)에서 닫기·취소·보류 풀기를 `fmt=json` 으로 보내고, 펴고 접은 것과 고른 끝난 방식을 조각이 바뀌어도 지킨다. 조각은 `innerHTML` 로 끼우기만 하면 된다(듣기는 `document` 위임). 한 일은 `wd:diag` 이벤트로 알린다. 그려지지 않은 머리 「완료」가 제출되면(폰 「이 화면」 칸이 누른 것, 이슈 #20111 판 4) 한 일을 아래 알림 줄에도 내고, 되돌리기는 진단 줄 「취소」와 같은 길이다. | `console-screens.md` 「머리 줄을 펴면 나오는 진단」 |
| `web/resv.js` | **예약 창의 화면 동작**(이슈 #20018 판 4)이다. `a[data-resv]` 를 누르면 조각을 받아 `<dialog>` 로 띄우고, 고른 날짜에 글과 단추를 맞추고, 걸기와 취소를 `fmt=json` 으로 보낸다. 한 일은 `wdDiag.said` 로 머리 줄과 시트에 남기고, 진단이 없는 이슈 목록은 다시 받게 한다. 손잡이 속성은 파일 머리 주석에 있다. | `console-screens.md` 「예약 창」 |
| `web/recheck.js` | **다시 챙길 날 창의 화면 동작**(이슈 #20147)이다. 창 여닫기는 `web/resv.js` 의 것을 빌리므로 그 뒤에 싣는다. 고른 날에 단추 글과 잠김을 맞추고(`recheck_view.go_label` 과 같은 규칙), 넣기·지우기와 판·시트의 「완료로」를 `fmt=json` 으로 보내고, 10초 되돌리기 알림 막대를 세운다. 손잡이 속성은 파일 머리 주석에 있다. | `console-screens.md` 「다시 챙길 날 창」 |
| `web/modewhy.js` | **「방향」 칸 아래 두 줄**(이슈 #20611)이다. 고른 방향의 「멈추는 곳」·「나가는 것」으로 글을 바꾼다. 다섯 방향의 글은 서버가 상자의 `data-mode-why` 에 내린다(`ui.mode_why`). 이슈 상세의 발사 접이와 설정 화면이 끝에 인라인으로 싣는다. | [`console-screens.md`](console-screens.md) 「방향 다섯과 승인」 |
| `delegate_model.py` | **맡길 거리 모델**(이슈 #1228)이다. 모집단(다른 일에 묶이지 않은 대기 이슈, `population`), 세 묶음 가르기(`classify`), 머리 덩어리(`group_ready`), 세션 경계(`session_state` — 흐름 행 `now` 가 stall·run·ask 인 이슈를 뺀다), 화면 재료(`build`), 묶음 이슈 내용(`bundle_fields`)과 만들기·걸기(`create_bundle_idea`·`attach_bundle`)를 맡는다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `web/idhead.js`·`web/idhead.css` | **이슈 상세 머리의 동작과 꼴**(이슈 #2309 판 1)이다. 설정 칸과 ⋯ 안을 폰에서 셸 시트에 옮겨 담고, 설정 시트에서 고르면 바로 저장하고 10초 되돌리기를 세우며, 본문 「모두 보기」·「접기」와 접힌 자리를 가리키는 주소 조각을 편다. 이슈 상세만 싣는다. CSS·JS 가 쪽에 그대로 실려 시험이 쪽 글에서 찾는 이름(`id-head`·`후속 열림`·`data-teammark`·`팀 담당`·`팀 · 담당`·`cd-card`·`/live/`)을 주석에도 적지 않는다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」 주소가 본문의 절(`#sec-…`)이면 접힌 본문을 펴고 그 절 전체를 칠한다. 굴리거나 글쇠를 누르면 칠은 걷히고 왼쪽 줄만 남는다. 절이 없으면 없어졌다는 줄을 맨 위에 세운다(이슈 #20839). |
| `web/seesec.js` | **「볼 것」을 카드 안에서 펼쳐 읽기**(이슈 #20839)다. 접이(`details[data-dsx]`)를 펼칠 때마다 그 절을 새로 받고, 펼친 동안 화면이 스스로 다시 읽지 않는다. 셸 묶음에 실린다. |
| `web/idinfo.css` | **이슈 상세 정보 면의 배치와 칸**(이슈 #20621 판 3)이다. 내용 폭으로 세 칸·두 칸·한 칸을 고르고(`@container iss`) 이 면의 폭 상한을 2,240px 로 연다. 칸 꼴 `.isec`·`.ish`, 접이 한 줄 `.ifo`, 기록 줄과 뒷정리 묶음, 관계, 첨부, 세션, 리포트 행의 꼴도 여기 있다. 이슈 상세만 싣는다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」 |
| `web/idvals.js`·`web/idvals.css` | **이슈 상세 꼬리 줄에서 값 바꾸기**(이슈 #20621 판 2)이다. 서버가 그린 판의 속(`issue_vals.py`)을 누른 값 아래에 띄우고, 고르면 한 줄로 차례차례 저장해 10초 되돌리기를 세우며, 못 바꾼 까닭을 꼬리 줄 아래에 남긴다. 다시 그리기는 `wdParts.redraw`(`web/repopick.js`)이고, 그 뒤의 `wd:parts` 사건으로 열린 판과 도는 표시를 새 꼬리 줄에 옮긴다. 이슈 상세만 싣는다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」 |
| `web/idacts.js` | **이슈 상세의 「이 화면」 칸 따라가기**(이슈 #20111 판 4)다. 지금 할 일 줄이 조각으로 바뀌면 「지금 할 일」 칸의 이름과 있고 없음을, 완료가 숨은 동안 완료 칸을, 고정 상태를 따라가 `ui.seat` 규칙으로 칸을 다시 앉힌다. 칸으로 누른 고정은 fetch 로 보내 제목 앞 핀·칸 이름을 바꾸고 아래 알림 줄에 10초 「되돌리기」(반대 뜻 `on` 의 같은 POST)를 세운다. 이슈 상세만 싣는다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 머리」 |
| `web/swipe.js` | **공통 밀기 엔진**(이슈 #1229)이다. `window.esqSwipe` 하나 — 손맛 값 `T`(공용 손맛 모듈 `web/feel.js` 의 `esqFeel.K` 를 가리키는 별칭이다, 이슈 #20186 — 엔진은 제 상수를 두지 않는다), 폰 판정 `PHONE`·`phone()`, `dur()`·`buzz()`·곡선 둘(`phone`·`buzz`·움직임 줄이기는 `esqFeel` 것을 내놓는다), `bind(뿌리, 행, resolve)`. 폰 판정일 때만 Pointer Events 로 행을 좌우로 밀고, 행이 무엇을 하는지는 쓰는 쪽의 `resolve` 가 정한다. 배경 띠는 `shell.css` 의 `.sw-bg`. 쓰는 쪽보다 먼저 실린다(`ui.SWIPE_JS`, 첫 사용처는 `web/next.js` 리포트 행). 서버는 행에 방향 표식 `data-swipe-l|r="<동작>"`, 그 행 안 폼에 `data-sw="<동작>"` 을 단다(`next_view.row_html`·`delegate_view._phone_row`; 동작 이름 `seen`·`resume`·`park`·`archive`·`give`·`later`, 표식이 없으면 그 방향 밀기 없음). 밀어서 한 바깥 영향 동작은 `defer(form, o)` 가 행을 접고(`fold` — 머리 수 1 줄임, 빈 카드 숨김) 되돌리기 토스트(`toast`, `window.nxToast` 와 같은 것)를 띄운 뒤 10초 뒤에 폼을 POST 하고 리다이렉트를 따라간다. 성공은 「리다이렉트가 민 그 화면 경로(맡길 거리 `/delegate`, 이슈 `/issues` 등 — 옛 「지금」 `/` 의 `back=now` 는 `/issues` 로 온다)로 돌아왔다」 하나다 — 다섯 동작의 성공은 모두 그 화면으로 돌아오고, 거절은 리다이렉트가 아니거나(맡기기 409·200 화면, 상태·보관 오류 화면) 다른 곳으로 간다. `/sessions/launch` 는 거절·띄우기 실패를 모두 이슈 머리 줄 `/issues/N…#launch` 로 302 한다(`issues._launch_loc` — `look=` 가 붙기도 안 붙기도 한다). 로그인이 끊겨 로그인 화면으로 가도 거절이다. 거절·끊김이면 행을 되살리고 그렇다고 토스트한다. 접은 행이 없는 화면은 `o.back` 으로 「행을 되살렸다」 자리의 글을 준다(배치 스위치). 새로 고침처럼 엔진이 떠나기 전에 못 듣는 길은 화면 스크립트가 `leave()` 로 알린다(이슈 #2310). 그 안의 되돌리기면 안 보내고, 다른 `defer` 가 오면 앞 것을 바로 보내고, 화면을 떠나면(`pagehide`·`visibilitychange` hidden) `sendBeacon` 으로 보내고 토스트를 되돌리기 없는 「이미 보냈다」로 바꾼다(beacon 은 서버의 거절을 알 수 없다). 브라우저가 beacon 을 안 받으면(나가는 중인 것의 합이 64KB 를 넘었다, 이슈 #20056) 그 몫은 보통 fetch 로 보내 결과를 보고, 문서가 내려가는 중이면 안 나간 것으로 되돌린다. 화면이 일으키는 이동(막히지 않은 링크 누름·폼 제출·화면 넘김)은 떠나기 직전에 같은 길로 보낸다(타이머·바로 보내는 fetch 는 문서가 살아 있을 때만 타서 `keepalive` 를 달지 않는다). 「봤음」은 지연하지 않는다(결정 28). 행 탭(단추·링크·폼·summary 밖, 8px 안에서 뗌)·길게 누르기(`K.hold` 500ms 동안 8px 안, 진동 — 누르는 동안 `esqFeel.hold` 진행)는 `detail(뿌리, 행, c)` 로 알린 행을 상세 시트(`web/sheet.js` 의 `window.esqSheet = {open, swap, close, isOpen, owned}`)로 연다 — 제목·메타·덧줄과 행 동작(주·보이는 보조·⋯ 메뉴)의 복제, 길게 누르기는 동작 먼저. 탭은 `c.go(행)` 이 도착지(누를 링크 요소 — `click()`, 또는 주소 글 — `location.assign`)를 내면 시트 없이 그리로 가고 null 이면 시트다(이슈 #20169 — 누름은 도착지, 길게 누르기는 시트, 도착지는 바꾸는 동작이 아닌 링크만). `c.tap:'hold'` 는 탭을 행 자신의 처리에 두고 길게 누르기만 시트(배치 타일), `c.tap:false` 는 둘 다 끈다(머리 「더 보기」). 시트 안 동작은 탭이라 바로 실행한다(시트를 닫고 행의 원래 단추·링크를 누른다 — 고를 칸이 있는 폼이나 원래가 떨어졌으면 복제한 폼이 보낸다). 시트 안 좌우 넘김은 같은 카드의 **보이는** 이전·다음 행. 상세 시트는 58% 로 열리고 위로 24px 넘게 끌면 92%, 닫기는 바깥 누름·아래로 25% 또는 튕김·Esc — 메뉴 시트는 `sdet` 표식이 없어 종전 그대로다. 시트가 열린 동안 행 밀기는 꺼진다. 「지금」 묶음 서브탭 줄은 그 묶음과 함께 걷혔다(#20145 판 2) — 본문 가로 넘기기는 아래 이슈 정보·대화 두 면에서만 돈다(칩 줄이 없으면 `neighbour` 가 면을 읽는다). 「지금」 화면 표식(`[data-own-ptr]`)과 `web/now.js` 는 그 쪽과 함께 걷었다. `hint(sel)` 은 세션당 한 번(`sessionStorage['sw-hint']`) 밀 수 있는 첫 보이는 행을 표식 방향으로 32px 밀었다 돌린다. 동작 줄이기면 스프링이 바로 끝자리로 가 시트·행 돌아오기가 즉시이고 힌트는 건너뛴다(놓는 순간 판정한다 — Motion 의 `onEnd` 는 다음 프레임에 와서다). #20186 이 바꾼 것: 행 끌기 판정(시작·따라가기·놓은 속도)은 누를 때 묶는 `esqFeel.drag` 이고 손짓 끝 다음 틱에 푼다. Motion 이 끄는 값은 문서 밖 그림자 요소(`ghost`)의 것이고 엔진의 8px 방향 판정이 가로라고 한 뒤에만 행의 `esqFeel.follow` 에 옮긴다(세로 손가락에 행이 흔들리지 않게). 놓으면 `|자리| >= 행 폭·K.swipe` 또는 놓는 순간 속도가 민 쪽으로 `K.flingV` 이상이고 `K.flingMin` 이상 움직였으면 실행 — 실행·제자리 모두 놓은 속도의 스프링이고 실행은 스프링이 끝자리에 닿았을 때만 한다. 문턱을 넘나들 때 띠에 `esqFeel.cross`(진동 10/5ms·`.crossed`). 되돌아가는 행을 누르면 그 자리에 잡히고(끌기가 없으면 손을 뗄 때 다시 제자리 스프링), 밀려 나가는 중인 행은 다시 묶지 않는다. 되돌리기 토스트는 `esqFeel.enter`·`leave` 로 들고 나고(토스트 가운데 맞춤은 `translate` 속성 — `transform` 은 들고 남이 쓴다). #2349 가 더한 것: `defer` 의 `o.posts`(여러 POST 를 차례로 — 하나라도 거절이면 멈추고 되살린다, beacon 은 모두 바로)와 토스트 `{s}` 남은 초(250ms 마다 다시 쓴다), `detail` 의 `c.full`(맞는 행은 시트를 92% 로 — 결정 판), 시트 안 `[data-dirty]` 면 좌우 넘김 멈춤. 폰 뒤로 가기 = 상세 시트 닫기는 `web/sheet.js` 몫이다(처음 열 때 기록 칸 하나, 사람이 닫으면 걷고 동작으로 닫히면 남겨 다음 뒤로 가기가 걷는다 — 모든 상세 시트). 이슈 #20111 판 4 가 서브탭 넘기기를 이슈의 정보·대화 두 면으로 넓혔다 — 이웃은 `nav.faces` 의 링크(`aria-current`), 문턱과 1/3 따라오기는 같다. 면 넘기기와 면 링크(`nav.faces`·`data-face-go`) 누름은 폰에서만 `location.replace` 라 뒤로 한 번이면 들어오기 전 화면이다. 글자를 고르는 중·대화 작성 줄·열린 ＋ 서랍·⋮ 메뉴·판 동안은 시작하지 않는다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 「손맛 값」 |
| `web/feel.js` | **공용 손맛 모듈**(이슈 #20186)이다. `window.esqFeel` 하나 — 손맛 상수 `K` 한 벌(판정 값·진동·시간·스프링 셋 `spring`·`sheet`·`pop`)과 Motion 둘레 도우미 `follow(el, axis)`(요소 하나에 따라가는 값 하나 — `set`·`get`·`velocity`·`to(끝, {velocity, spring})`·`stop`, `to` 의 약속은 닿으면 `true`·끊기면 `false`), `drag(el, o)`(Motion `drag()` 를 묶고 걷개를 준다 — `onStart`·`onMove`·`onEnd(자리, 놓은 속도)`·`onCancel`, 브라우저가 가져간 손짓은 `onCancel` 로만, `o.gate` 는 부르는 쪽 방향 판정 문 — 거짓인 동안 따라가는 값이 서 있다, 검색 창이 쓴다), `hold(el)`(길게 누르기 진행 `.holding`·`--hold` 0→1, `cancel()` 은 스프링 되감기, `end()`), `press(el, o)`(Motion `press` 의 진행이 발동까지 정한다 — 보내기 단추), `cross(el, on)`(문턱 신호 — 진동 10/5ms·`.crossed`), `glide(from, to, onUpdate)`(transform 이 아닌 수 하나 — 높이·불투명도), `enter`·`leave`(결과 요소 들고 남), `buzz`·`phone`·`still`. 엔진들은 이것만 부르고 `window.Motion` 을 직접 부르지 않는다(Motion 을 갈아 끼울 때 이 파일 하나만 바뀐다). 모든 문서 머리에 동기로 싣고(`ui.FEEL_JS`, 내용주소 자산), 도우미는 손짓 때 `window.Motion` 을 찾는다 — 없으면 CSS 전환·타이머로 물러서 손짓이 죽지 않는다. 움직임 줄이기는 부를 때마다 읽는다. 공용 꼴 `.holding`·`.crossed` 는 `web/shell.css` 에 있다. 시험 `tests/test_feel_js.py`(엔진에 손맛 상수가 없다는 그물 포함), 계약 글은 파일 머리 주석. | [`ux-profile.md`](ux-profile.md) 6절 「손맛 상수 현재값」 · [`console-screens.md`](console-screens.md) 「폰 손짓」 |
| `web/vendor/motion.js`·`web/vendor/MOTION-LICENSE.md` | **Motion 15.0.2**(`motion@15.0.2` 의 `dist/motion.js`, MIT, 전역 `Motion`) 원본 그대로다 — 원본과 바이트로 대조되게 머리에 판·출처 한 줄도 넣지 않는다. CDN 은 쓰지 않는다. 내용주소 자산(`ui.MOTION_JS_URL`)으로 모든 문서 머리에 `defer` 로 싣고, 부르는 곳은 `web/feel.js` 하나다. 폰은 처음 한 번 gzip 약 71KB 를 더 받는다. | `specs/2026-12-09-motion-gestures-20186-design.md` 1·2.4절 |
| `delegate_view.py` | **맡길 거리 그림과 POST 손잡이**(이슈 #1228)다. 쪽(`render_page`)·목록 조각(`render_list_fragment`, `GET /delegate/list`)을 그리고(옛 「지금」 「새로 맡기기」 조각 `GET /delegate/card` 는 #20145 판 2 로 걷었고 콘솔이 빈 조각으로 답한다) `POST /delegate/give/<id>`·`/delegate/bundle`·`/delegate/bundle/<id>/launch` 를 받는다. 발사는 `issues.handle_session_launch` 한 길이다. `dlg-` 이름은 이 파일과 `shell.css`·`web/delegate.js` 에만 산다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `web/delegate.js` | 맡길 거리 화면 스크립트(이슈 #1228)다. 맡기기·나중에 폼 제출을 막고 10초 유예(`web/swipe.js` 의 `defer` — 행 접기·되돌리기 토스트·떠나면 beacon)로 보낸다(이슈 #2308 판단 14). 보낸 것은 `web/recent_done.js` 의 「방금 처리」 목록에 넣고 목록 조각을 다시 받아 바꿔 끼운다. 「나머지 N건 보기」 펼침, 확인 줄의 체크 수·Enter·Esc, 폰 줄 왼쪽 밀기 「나중에」(세 묶음 모두, 오른쪽 맡기기 밀기는 없다)를 맡는다. 행 누름 → 시트·판은 공용 `web/rowpanel.js` 몫이다. `ui.RECENT_DONE_JS`·`ui.SWIPE_JS`·`ui.ROWPANEL_JS` 다음에 `ui.DELEGATE_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `rowpanel.py` | **행 → 판 공용 부품의 서버 쪽**(이슈 #2308 판 2)이다. `row`(머리 아이콘 · 제목 줄 · 꼬리 줄 · 끝 화살표, 행 안 보이는 단추 0, `data-nav-item`), `acts`(숨은 동작 묶음 — 줄들 다음 `data-rp-primary` 주 동작 하나), `info`(판 덧줄), `hint`(폰·데스크톱 안내 한 줄). #2349 가 한 줄 행 `row1`(폰 48px·데스크톱 40px)을 더했고, #2348 판 4 가 거기에 `href=` 인자를 달았다. `href` 를 주면 행 요소가 `<a>` 라 판을 열지 않고 한 번 누름에 그 주소로 간다(비서의 하나짜리 「브리핑」 줄) — 접두는 `row1` 안에서 `ui.addr` 가 붙이니 호출 쪽은 붙이지 않는다. 링크 행은 키보드 Enter·`.`·길게 누름도 판을 열지 않는다(`web/rowpanel.js`·`web/keys.js`·`web/swipe.js`). #20018 판 3 이 `late`(누를 때 받아 채우는 판 덧줄 — 멈춤 행의 이슈 진단)를 더했다. #2349 는 또 행 표식 `FULL`(`data-rp-full` — 폰 시트 92%)·`KEEP`(`data-rp-keep` — 조각이 다시 끼워져도 판의 고른 값 보존, 행이 사라지면 「이미 답했다」)을 더했다. #20169 가 판 줄 표식 `GO`(`data-rp-go` — 폰 행 누름의 도착지, 그냥 가는 링크에만)를 더했다 — 주 동작이 바꾸는 폼인 행(했다·맡기기·이슈로 만들기·지금 push 등)의 「열기」 줄에 단다. 맡길 거리·할 일(`todos.hub_row`)·비서(`assist`)·달력 폰 「일」 행(`calendar_page._day_rows`, 판 3)이 쓰고 #2280 이슈 화면(#2344)이 이어 쓴다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 |
| `web/rowpanel.js` | **행 → 판 공용 부품의 화면 쪽**(이슈 #2308 판 2)이다. `.rp-row` 를 누르면(링크·단추·폼 밖) 폰 판정은 그 행의 도착지(`dest` → 엔진 `go` — `data-rp-go` 줄의 링크, 없으면 링크 하나뿐인 주 동작, 이슈 #20169)로 가고 도착지가 없으면 공통 엔진의 상세 시트(`esqSwipe.detail` 에 `primary`·`lines` — 맨 아래 채운 주 단추·글 줄)다. 폰 길게 누르기는 늘 시트다. 그 밖(데스크톱)은 오른쪽 판(`aside.rp-panel`)을 연다. 판이 열린 동안 Enter 주 동작·j/k 다음·앞 행(판이 따라간다)·Esc 닫기를 잡기 단계에서 받는다(`keys.js` 는 `defaultPrevented` 로 비킨다) — 포커스가 판·고른 행·body 일 때만, 겹창이 없을 때만, 반복 키 없이, 한 행에 주 동작 한 번(리뷰 C1·C2). 목록이 다시 그려지면 같은 `data-key` 의 새 행으로 판을 옮기거나 닫는다(리뷰 I1). 판의 줄은 행 동작의 복제이고 누르면 원래 단추·링크를 누른다. `data-rp-confirm` 줄은 확인 한 번. `window.esqRowPanel` — `open(row, keep)`·`close`·`isOpen`·`primary`·`note(text)`(고른 행 없는 빈 판 글, #2349)·`swiped`. `data-rp-keep` 행은 목록이 다시 그려져도 판 DOM 을 다시 짓지 않고, 새 조각에 그 행이 없으면 「이미 답했다 — 다른 곳에서」를 싣고 주 단추를 잠근다(잠긴 주 단추는 Enter 도 우회하지 않는다). `.rp-late[data-rp-src]` 덧줄(#20018 판 3)은 열 때 받아 싣고 조각의 바닥 단추를 주 동작 자리로 옮긴다 — 행이 사라져도 판을 닫지 않고(`sync`), 판을 닫으면 자리째 뗀다. 시트에는 `full: '[data-rp-full]'` 을 알린다. `ui.SWIPE_JS` 뒤·화면 스크립트 앞에 `ui.ROWPANEL_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「행 → 판 공용 부품」 |
| `web/fab.js` | **빠른 액션과 폰 떠 있는 메뉴**(이슈 #143 → #20111 판 3)다. 데스크톱은 체크박스 다이얼(맨위로)이고 Esc 와 서랍 Tab 가두기는 `web/layerkeys.js` 다(칸 하나 꼴 셸도 싣는다, 이슈 #20445 판 2), 폰 판정에서는 같은 글자가 「어디서나」·「이 화면」 판이 된다 — 누른 채 밀기(8px), 펼 때 기록 칸 `{fab:1}`(칸 누름은 `{fab:2}` 로 바꿔 두고 다음 뒤로 가기가 마저 걷는다), 처음 안내(`wd.fab.hint`, `wd.fab.moved`), 판을 펴고 접을 때 `wdFabLoad.opened`·`closed`, 펼 때 「맨위로」를 정하는 `.fabshallow`, 내 메뉴를 안 고른 콘솔의 저장소 칸은 문서 캡처보다 먼저 창 캡처에서 판을 닫는다(이슈 #20679), `data-fab-pact` 칸이 본문 `[data-pact]` 를 대신 누른다. 경로와 질의가 지금 쪽과 같은 자리 링크(`/infra#cpu`)도 같은 길이다(안 걷으면 `#` 이동의 popstate 를 사람의 뒤로로 읽는다). 본문을 대신 누르는 칸은 우리 기록 칸을 먼저 걷고 그 popstate 뒤에 누르고(남은 `{fab:2}` 가 시트의 기록 칸·조각 주소와 엇갈려 시트를 닫거나 쪽을 물러섰다), 누른 뒤 누름 전파를 멈춘다(`web/rowmenu.js` 의 바깥 누름이 방금 연 판을 닫았다, 이슈 #20111 판 4). 칸 목록은 `ui.page(acts=…)`, 머리에 남아도 되는 것은 `ui.PHONE_TOP`. 머리 「더 보기」(`web/topmore.js`)는 이 판이 걷었다. | [`console-screens.md`](console-screens.md) 「머리 줄」 |
| `web/fabload.js` | **폰의 타워 부하 — ＋ 단추**(이슈 #20679·#20769, `window.wdFabLoad`)다. 셸 번들에서 `fab.js` 바로 뒤, `loadstrip.js` 앞에 싣는다. 고리·낱말과 판의 부하 줄(`.fabload`)·많이 쓰는 것을 그리고 처음 안내의 고리·띠 줄 글(`hint`)을 낸다. 그릴 때마다 값을 `wdLoadStrip.take` 에 넘긴다. DOM 없는 판정은 `pure`(`phase`·`ring`·`over`·`word`·`say`·`seats`·`strip`·`row`·`pcs`·`users`, PC 여럿의 띠는 `boxes`·`zone`·`layout`·`sayAll`·`places`, `tests/test_fabload_js.py`). 함정: 정도는 서버의 `load.lv`·`load.o` 만 쓰고 여기서 문턱을 두지 않는다. `pure.ring` 은 값이 있을 때만 부르고, 재는 중·못 읽음에는 묵은 `load().v` 를 `row` 에 넘겨 상자 이름이 선다. `row`·`users` 는 HTML 이스케이프를 하지 않는다(그리는 쪽이 `textContent` 로). 판의 줄 유무는 펼 때 한 번 정하고 닫을 때까지 글만 고친다. 자리 글(`.fabld-at`)이 서는지도 펼 때(첫 답 전에 폈으면 첫 값이 온 때) 정한다. `boxes` 의 맨 앞은 늘 관제소 PC 이고 `layout` 의 `held` 는 거기에만 걸린다. 알림의 기억 `wd.fab.over` 는 화면에 그려지는 문서만 적는다. ＋ 가 숨은 동안 빚진 알림은 `wd.fab.owe` 에 남아 화면을 옮겨도 다음 ＋ 가 알린다. 브라우저 시험은 `tests/test_fabload_web.py`, 손 게이트는 `tests/live/fab-load.mjs`. | [`console-screens.md`](console-screens.md) 「폰의 타워 부하」 |
| `web/loadstrip.js` | **폰 부하 띠**(이슈 #20769, `window.wdLoadStrip`)다. 셸 번들과 단계 껍데기의 자산(`ui.LOADSTRIP_JS_URL`, `fabload.js` 와 이은 것)에 싣는다. 요소 둘(`.loadstrip[data-at=top\|bot]`)은 `ui.loadstrip_html()` 이 감춘 채 싣고 이 파일은 class 와 값만 바꾼다. 셈과 글은 `wdFabLoad.pure` 가 정한다. 설정 `data-pcs` 를 읽어 `boxes` 가 둘 이상이면 `layout` 대로 구역이나 겹을 그리고, 하나면 여덟 칸이다. 껍데기 문서가 띠를 그리고, 칸 문서는 값을 위로 올리기만 하며, 껍데기를 끈 폰 문서는 제 띠를 그린다. 답 합치기는 `pure.join`(`tests/test_loadstrip_js.py`), 화면은 `tests/test_loadstrip_web.py`. 함정: 껍데기는 `wd.fab.over` 를 읽기만 한다(적으면 칸의 ＋ 가 넘는 순간을 안 알린다). 설정은 늦게 열린 문서가 이긴다(`at`, 뒤로 가기가 옛 칸을 다시 보인다). 아래 띠는 하단 줄보다 아래 층이고 하단 줄 바탕의 위 6px 을 비워 보인다(CSS). | [`console-screens.md`](console-screens.md) 「폰의 타워 부하」 |
| `web/secretary.js` | **조수 누름 규칙과 고르기**(이슈 #20111 판 3)다. 셸 번들에 실려 어느 화면에나 있고 `window.wdSec`(`press`·`claim`·`pick`·`state`·`on`·`ask`·`from`·`close`)을 연다. `/secretary` 로 가는 누름(폰 조수 단추, 머리 단추, 레일 링크, `g 9`, 검색 창, 상태 표시줄 칸, 대화 서랍)을 받아 열린 창이면 닫고, 조수 화면이 앞이면 돌아가고, 아니면 조수 창(`web/secwin.js`)을 연다(이슈 #20243 판단 20). 창 속 문서(창 모드 대화)의 누름은 부모의 창을 닫는다. `wdSecWin` 이 없는 문서에서만 옛 갈래(고르기·조수 대화·시작 화면, 시안 결정 10)가 남는다. 단추는 `role="button"` 이라 Space 도 누름이다. `GET /secretary/state` 를 실릴 때와 `wd:ask` 때 묻고, 값 없는 `data-sec` 자리를 칠한다(표시줄 칸은 서버가 그린다). 고르기는 폰 시트(`esqSheet`)나 400px 판이고, 조수가 작업 중이면 맨 아래 「임시 조수에게 바로 맡기기」 칸이 `when=temp`·`once` 로 보낸다. 칸 모드 문서에서는 누름을 칸 셸(`web/desk.js`)에 넘긴다. DOM 없는 판정은 `pure` 에 모았다(`tests/test_secretary_js.py`). 모양은 `web/secretary.css`. | [`console-screens.md`](console-screens.md) 「`/secretary/start` 조수」 |
| `web/secwin.js` | **조수 창**(이슈 #20243 판 2)이다. 셸 번들에 `web/secretary.js` 뒤로 실려 `window.wdSecWin`(`open`·`close`·`toggle`·`isOpen`·`width`·`host`·`blurOut`·`follow`·`raise`·`pick`·`pure`)을 연다. `pick` 은 조수 고르기 키 `Alt+0`(이슈 #20799)이다 — 이 스크립트가 실린 문서마다 키를 받아 창을 짓는 문서의 `pick` 으로 건넨다. 창을 짓는 문서(셸·보통 쪽·폰 — 칸·패널 문서는 빈 손)에 `#secwin` 하나를 짓는다. 데스크톱은 오른쪽 패널이다 — 셸은 `#desk-app` 격자 여섯째 열, 보통 쪽은 고정 판과 `body.secopen` 의 오른쪽 여백(`--secw`)이 본문을 민다. 폭은 시작 400·320~640, 손잡이 끌기와 ←→·Home·End(16px), 본문 최소 560 을 지키려고 창을 먼저 줄이고 그래도 모자라면 레일을 접는다(`pure.fit`). 폰(1179 이하·손가락)은 하단 줄 위 아래 시트다 — 낮은 58%·높은 92%, 막 없음, 손잡이·머리 끌기(방향 8px, 튕김 0.28px/ms, 낮은 높이의 25% 밑이면 닫힘), 기록 칸 `{sheet:1}` 하나와 고르개 칸 `{pick:1}`, 뒤로 가기는 시트만(내려앉은 칸이 제 칸이면 위에 쌓인 남의 층만 걷힌 것이라 그대로, `pure.historyPlan`), 저장소 고르개는 머리 칩이 연다(단추를 길게 누르기는 `web/phoneslot.js` 몫). 창 속은 조수 대화 면을 창 모드(`?chrome=0&secwin=1`, 사람 몫 줄만 — `talkflow.build(compact=)`)로 실은 같은 출처 iframe 이고 `location.replace` 로만 옮겨 탭 기록에 칸을 쌓지 않는다. 닫으면 `about:blank` — 닫힌 창은 열람을 적지 않는다. 머리는 저장소 칩(고르개)·상태 낱말·임시 조수 줄·크게 보기·닫기이고, 조수가 없는 저장소는 빈 꼴과 시작 단추(`POST /secretary/start`, `Accept: application/json`)다. 탭 기억은 폭(localStorage `wd.secwin.w`), 열림(데스크톱만 — 조수 대화 쪽 자체에서는 되살리지 않는다, `pure.restoreHere`)·고른 저장소(sessionStorage `wd.secwin.on`·`wd.secwin.repo`). DOM 없는 판정은 `pure`(`tests/test_secwin_js.py`), 실제 Chrome 은 `tests/live/secwin.mjs`. 모양은 `web/secwin.css`. | [`console-screens.md`](console-screens.md) 「`/secretary/start` 조수」 「조수 창(판 2)」 |
| `web/issuewin.js` | **이슈 창·따로 창·폰 넘김 자리**(이슈 #20445 판 1)이다. `window.wdIssueWin`(`pure`·`isOpen`·`open`·`step`·`close`·`follow`·`dirty`·`leave`·`inWindow`·`fromSec`·`focusPane`)을 연다. 셸 번들(`SHELL_JS_PARTS`)이 아니라 따로 등록한 내용주소 자산(`ui.ISSUEWIN_JS_URL`·`ISSUEWIN_CSS_URL`)이다 — 셸 번들에 한 글자만 넣어도 해시가 바뀌어 폰·사외 길 모든 화면의 바이트가 바뀌기 때문이다. 설정 「이슈 목록에서 열기」(`issues.open_in`)가 화면째가 아닐 때의 `/issues` 목록과 이슈 정보·대화 면, 표지 문서(`wdiw=1`, `body.iwin`)에만 `ui.issuewin_tags()` 로 선다. window capture 단계에서 `detail` 0 인 이슈 주 링크 누름(두 번 누름·Enter·`→`)과 동작 판 「대화 열기」·「정보 열기」만 받아 목록 오른쪽 판(iframe 하나)이나 따로 창(`wd-iw`)에 싣고, 폰은 판 없이 「정보·대화」 줄 오른쪽 끝에 n / N 과 위아래 화살표만 그린다(단계 이동 폰은 껍데기 `#sg-step` 이 그린다, 이슈 #20651). DOM 없는 판정(`faceOf`·`orderOf`·`stepOf`·`paneFit`·해시 `#iw=`)은 `pure` 에 모았다(`tests/test_issuewin_js.py`). 실제 Chrome 은 `tests/live/issuewin.mjs`, 여는 시간은 `tests/live/issue-open-timing.mjs`. 모양은 `web/issuewin.css`. | [`console-screens.md`](console-screens.md) 「이슈 창과 따로 창(이슈 #20445)」, 아래 「`web/issuewin.js` 가 지나온 칸」 절 |
| `web/codelate.js` | **안 푼 판으로 먼저 그린 파일 화면을 뒤에 채우기**(이슈 #20668)다. 제 태그의 `data-late-src` 조각을 1초마다 물어 아웃라인 자리(`[data-late]`)를 채우고 잠근 단추(`[data-late-btn]`)를 푼다. 풀기가 졌으면 까닭을 적고 단추는 잠근 채 둔다. 1분이 지나면 멈추고 그렇다고 적는다. `codeview.render_blob` 이 인라인으로 싣는다. | 「`codeview.py`」 |
| `web/codeland.js` | **코드 첫 화면 폰의 행 누름**(이슈 #2310)이다. 팀원·기준 브랜치 행(`[data-lsheet="저장소:ref"]`)을 누르면 그 행의 `a.row-main`(기준 줄 = 파일 트리, 팀원 줄 = 변경 화면)으로 가고, 길게 누르면 행 안 링크와 단추를 줄로 세운 상세 시트를 연다(`esqSwipe.detail` 에 `lines`·`go`, 이슈 #20169). 받기 조각이 갈아 끼운 행도 열리고, 새 탭으로 여는 누름과 마우스 창은 링크 그대로 둔다. `codeview.render_landing` 이 `swipe` 자산 다음에 `ui.CODELAND_JS` 로 싣는다. | [`console-screens.md`](console-screens.md) 「랜딩 — 찾기 칸 하나」 |
| `dash_collect.py` | **대시보드 집계**(이슈 #2386)다. tracker.db 를 읽기 전용(`open_ro`)으로 열어 요청 시각에서 거꾸로 센 24시간 창 29개(0 = 지난 24시간, 1~14 = 평소, 7·14·21·28 = 같은 요일)로 날것을 센다. 기록이 시작되기 전 창은 `None` 이다. 스키마·인덱스를 건드리지 않는다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_judge.py` | **대시보드 판정**(이슈 #2386)이다. 평소 범위(띠)·바닥값·같은 요일·문턱을 입출력 없는 순수 함수로 판정한다. 문턱 상수는 파일 머리 한곳에 둔다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_model.py` | **대시보드 모형**(이슈 #2386)이다. 집계와 판정을 받아 절·행·「살펴볼 것」 dict 를 짠다. 인자만 보고 짓고 파일·설정·DB 를 읽지 않는다. 플러그인 조각 절(`dashboard.section`)도 같은 꼴로 받는다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dash_viz.py` | **대시보드 그림**(이슈 #2386)이다. 행 막대(`spark`)·판의 큰 그림(`big_chart`)·같은 요일 그림(`same_chart`)·한도 막대(`meter`)를 인라인 SVG 로 그린다. 색은 토큰 이름만 쓴다. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `dashboard_page.py` | **`/dashboard` 화면**(이슈 #2386)이다. `render_page` 는 셸과 뼈대, `render_body` 는 요청 때마다 다시 센 본문이다(SWR 없음, 지난 성공 값만 `dashboard-v1` 로 남김). 스타일은 `web/dashboard.css`. | [`console-screens.md`](console-screens.md) 「`/dashboard` 대시보드」 절 |
| `usageprice.py` | **토큰 사용량 단가표와 금액 셈**(이슈 #20436 판 2, 설계서 3절)이다. `PRICES`(모델·시작일·`Rate`·프롬프트 10만 초과 단가) 에서 `rate(model, day, over100k)` 가 단가를, `parts(...)` 가 (새로 싣기, 되읽기, 쓰기) 달러를 낸다. 모델 이름은 `canon`(`[1m]`·`-YYYYMMDD` 뗌) 뒤 **완전 일치**로만 찾고(`opus-5` 가 `opus-5-5` 에 걸리면 안 된다), 모르는 모델은 0달러가 아니라 `None` 이다. 빠른 모드는 `FAST_X`(2배). 금액은 저장하지 않고 읽을 때 곱한다. 사이트 설정 `[usage.prices.<모델>]` 이 코드 표를 덮되 다섯 항목이 모두 0 이상의 수일 때만이고, 못 쓴 까닭은 `problems()` 가 말한다 | 「`usageprice.py`·`usagerole.py`·`usagescan.py`·`usagecalc.py`」 절 |
| `usagerole.py` | **하위 세션 역할 가르기**(이슈 #20436 판 2, 설계서 4절)다. `role(is_sub, agent_type, prompt)` 가 주 세션·구현·작업 리뷰·화면 설계·머지 리뷰·독립 확인·조사·그 밖 일꾼 중 하나를 낸다. 이름이 정해진 에이전트 종류는 이름대로, `general-purpose` 만 발사문 첫머리 낱말로 근사한다(시안 `gp_role`·`role()` 을 규칙 그대로 옮겼다 — 실제 하위 세션 기록 6,678건에서 어긋남 0). 규칙을 고치면 `ROLE_V` 를 올려 센 행을 다시 가르게 한다. 순수 함수 | 「`usageprice.py`·`usagerole.py`·`usagescan.py`·`usagecalc.py`」 절 |
| `usagescan.py` | **토큰 사용량 모으기**(이슈 #20436 판 2, 설계서 3절)다. `~/.claude/projects` 의 대화 기록을 이어 읽어 `usage.db`(`config.USAGE_DB_PATH`, 환경변수 `WATCHDOG_USAGE_DB`)에 시간 칸(한국 시간 앞 13자)·모델·노력·맥락 칸(`BANDS`)·빠른 모드별 합계 `use` 로 쌓는다. 읽기(`scan_file`, 순수)와 넣기(`_apply`, 파일 하나가 한 트랜잭션)를 가른다. 요청은 `requestId`(없으면 `message.id`)로 한 번만 세고 마지막 줄의 값이 이긴다. 같은 요청이 다른 파일에도 있으면 먼저 읽은 파일(`(mtime, 경로)` 오래된 순)이 임자라 `seen` 이 막는다. 크기·mtime 이 같으면 열지 않고, 자랐으면 `off` 부터 이어 읽는다 — 한 요청이 두 번에 걸치면 `file.tail`(마지막 요청 한 행)로 옛 값을 빼고 새 값을 넣는다(시험이 모든 바이트 자리에서 잘라 본다). 앞 4KB 해시가 달라지거나 줄었으면 그 파일의 행을 지우고 처음부터 읽는다. 디스크에서 사라진 파일의 행은 지우지 않는다(기록은 한 달쯤 뒤 지워진다 — 이 DB 가 상태 백업에 들어가야 하는 까닭). 발사문 글은 저장하지 않고 역할(`usagerole`)만 남긴다. `RUN_MAX_SEC`(600초, 안전 막이)를 넘기면 `partial=1` 로 멈추고 다음 회차가 잇는다. 읽을 양이 64MB 밑이면 Pool 없이 돈다. `old` 는 옛 회차 합계(`import_old`)다. 배치는 카탈로그 `usage-scan`(매시 :50, 켜진 채)이 `run_batch` 로 별개 유닛 `watchdog-usage-scan`(`Nice=10`·idle 입출력, 로그 `usage-scan.log`)을 띄우고 돌아온다. 유닛은 `usagescan.py scan [--json]` 을 `lock_path()`(`usage.db.lock`) 잠금 아래 돌리고, 남이 쥐었으면 한 줄만 찍고 0 으로 끝난다. `usage.db` 는 파일이 있을 때만 상태 백업(`state_backup`)에 담긴다. 다른 PC 의 거울 기록도 훑고 같은 세션은 한 번만 센다(이슈 #20676). | 「`usageprice.py`·`usagerole.py`·`usagescan.py`·`usagecalc.py`」 절 |
| `usagecalc.py` | **토큰 사용량 셈**(이슈 #20436 판 2, 설계서 2~4절)이다. `usage.db` 의 시간 칸에 단가를 곱하고 이슈 DB 와 잇는다. 둘 다 읽기 전용으로 연다. `cells` → `owners`(세션 → 이슈·저장소·띄운 쪽) → `add`·`by`·`axes`(합과 축 일곱) · `issue_uses`(이슈 합 = 회차 몫 `rounds_sum` + 머지 수리 `repair_sum`, 둘 다 `Sum` 이라 몫마다 `at_least`·`missing` 이 선다) · `missing`(못 센 회차와 까닭) · `same_work`(파일 하나를 한 건으로 친 중앙값, 20건 밑이면 `few`) 이고, `report()` 가 이것을 JSON 이 되는 dict 하나로 묶어 CLI 와 화면이 함께 쓴다. 기간은 `since` 부터 `until` **앞까지**다(`--until 2026-12-15` 는 12-15 를 안 싣는다, 기본은 오늘까지 7일). 주 이슈는 `sessionlist.primary_issue` 하나가 정한다 — 한 이슈에만 걸리고 커밋으로 붙은 행이 없는 세션만 묻지 않고 그 이슈로 둔다(2주 1,924세션에 1초 → 0.1초, 같은 답인지 시험이 본다). 단가를 모르는 몫이나 못 센 회차가 있으면 `at_least` 가 서고, 아는 몫이 없으면(못 센 회차만 있는 이슈도) 금액은 None 이다. 칸마다 단가를 다시 읽지 않도록 `cells` 가 (모델, 날, 10만 넘음)별로 한 번만 푼다(`usageprice.apply_rate` 가 `parts` 와 같은 식). 손으로 보는 길은 `usagecalc.py [--since D] [--until D] [--issue N]… [--json]` 이고, 아직 안 모았으면 1 로 끝난다 | 「`usageprice.py`·`usagerole.py`·`usagescan.py`·`usagecalc.py`」 절 |
| `usagewin.py` | **토큰 사용량 화면이 읽는 셈**(이슈 #20436 판 3 작업 2)이다. `usagecalc` 의 함수만 부르고 대화 기록은 열지 않는다. `window(now, 일수)` 가 오늘을 넣은 N일(시작은 0시, 끝은 지금 시각 칸까지)과 똑같이 N일 앞의 앞 기간을 낸다. `Book`(DB 둘과 `now` 를 쥔 읽기 한 벌, `open_book()` 이 읽기 전용으로 열고 `with` 로 닫는다)의 `win(since, until, iid=None)` 이 `Win`(칸·이슈 합·못 센 회차·`lossy`·`normal`·`axis`)을 내고, `change(앞, 이번)` 이 늘고 준 몫을 이슈 수·이슈마다 회차·회차 값·그 밖 넷으로 나눈다(넷의 합 = 차이). 같은 책에서 `accounts`(계정 몫·한도 어림 — 한도 어림은 `pace` 의 계정별 지금 속도로, 표본이 없으면 창 시작부터의 평균)·`token_speed`(이 PC 최근 세 칸의 시간당 토큰·금액)·`rounds`·`dear`(이슈 상세)·`state`·`setting`·`scan_state` 를 읽는다. 셈이 무거워 `Win` 은 모듈 캐시 12개(열쇠: 두 DB·기간·이슈·마지막으로 센 때·60초 칸)에 두고 여러 스레드가 함께 읽는다. 토큰 속도는 마지막으로 센 때까지의 시간으로 나눈다(이슈 #20511 판 2) | 「`usagewin.py`」 절 |
| `pace.py` | **계정 사용 속도와 판정**(이슈 #20511 판 1)이다. 표본 기록(`acct-room-log.jsonl`)과 스냅숏(`acctroom.rows`)에서 지금 속도(3~12시간을 넓혀 가며 3%p, 초기화 뒤 표본만)·적정 속도·소진 예상·5시간 창을 내고 판정 갈래 일곱(`STATES`)을 가른다. 여러 계정은 자동 전환 풀의 합(`pick_next` 와 같은 제외)이다. 표본·스냅숏은 읽기만 한다 — 그 둘을 쓰는 쪽은 `acctroom.publish` 하나. 사용량 화면 띠·계정 카드와 개인 플러그인 한도 화면 줄(`limit_line`)이 읽는다. `limit_line()` 은 개인 플러그인과의 함수 계약 — 인자 없이 부르면 HTML 한 덩이(자기 `<style>` 포함, 줄 꼴은 `usage_page.pace_line`) 또는 빈 글(스냅숏이 없을 때). 이름·인자·「HTML 또는 빈 글」을 판 2 도 지킨다. 판 2 — 단계 글·판(`#pace-pick`, `hidden`)·숨은 `[data-pact=pace]`·`web/pace.js` 를 함께 낸다. 판 2 — 처리량 단계: `scale`(설계 3.1 셈, 사람이 정한 수 `picks` 가 있으면 그 수 — 낮음은 기준 위로·높음은 기준 밑으로 안 간다, 끝은 `defaults.LEVEL_CAP_MAX`, 높음은 `launch.high_open` 으로 무제한까지 열되 메모리가 `OPEN_MEM_MIN` 밑이면 정한 수, 이슈 #20610)·`tick_cap`(tick 이 여럿을 잇따라 띄울 때 건마다 다시 묻는 상한 — 무제한이어도 한 tick 은 `OPEN_TICK_MAX` 4개까지만 더)·`cap(conn, kind, base, human)`(상한을 읽는 세 자리의 한 함수)·`level`(손 단계 또는 이력 마지막 자동 줄)·`want`(설계 3.2 표)·`tick`(10분 tick, 내림 바로·올림 30분)·`choose`/`note_hand`(손 줄)·`current`(화면 값). 이력은 `pace-log.jsonl` 덧붙이기, 덧붙일 때 8일 넘은 줄을 걷는다 | 「`/usage` 토큰 사용량」 절(`console-screens.md`) |
| `usage_page.py` | **토큰 사용량 화면 `/usage`**(이슈 #20436 판 3 작업 3)의 그리기다. `render_page(q)` 가 주소 값(`tab`·`by`·`pick`·`days`·`issue`·`n`, 아는 값만 — `_read`)을 받아 `Page`(요청 하나) 로 세 탭(「무엇이 먹었나」·「줄일 곳」·「가르기」)과 이슈 상세를 그린다. 셈은 `usagewin.open_book()` 이 낸 `Book` 에서만 읽고 대화 기록·쓰기는 없다. 모르는 값은 0 이 아니라 「단가 모름」·「이상」·「모름」·「못 센 회차」로 쓴다(`money`). 첫 기간은 설정 `usage.period`(사람마다). 되돌아가기는 `stages.usage_parent` 와 `Page.parent`(상세는 온 목록의 `#i<번호>`). 옛 `/ai/usage` 는 `console.ABSORBED` 로 온다 | 「`/usage` 토큰 사용량」 절(`console-screens.md`) · 「`usage_page.py`」 절 |
| `usageshare.py` | **토큰 사용량 팀에 보내기와 팀 합계 받기**(이슈 #20436 판 4)다. 배치 줄 `usage-share`(카탈로그 `batch.CATALOG`, 시각 09:00·13:00·19:00)가 `run_batch` 를 불러, 설정 `usage.team_share` 가 「합계를 보냄」일 때만 오늘을 넣은 31일(`SEND_DAYS`, 30일 탭의 이번 기간을 덮는다)을 날짜마다 한 요청으로 팀 서버에 올린다. 공장값은 「보내지 않음」이라 켠 적 없는 관제소는 아무것도 보내지 않는다. 올리는 칸은 `ROW_KEYS` 열둘뿐이고(`_guard` 가 런타임에 막는다) 제목·대화 글·발사문·파일 경로·개인 이슈 번호·시각·계정 메일은 행에 만들지 않는다. 받기(`fetch`·`summarize`)는 `/usage` 의 「팀」 탭이 부른다. 지우기(`clear`)는 서버에 올린 내 행을 모두 지운다 | 「`usageshare.py`」 절 · 「`/usage` 토큰 사용량」 절(`console-screens.md`) |
| `web/decsend.js` | **결정 파일 답 보내기 공용**(이슈 #2403 판 2, 그림이 아닌 파일은 #20600)이다. `window.esqDecSend` — `upload`(XHR multipart, `img` 파트, 올린 양·[그만] 손잡이), `landed`(302 를 따라 `/decisions` 에 닿았나 — 받아짐), `causeOf`(오류 본문 → 까닭), `check`(대화 카드 조각으로 그 결정이 아직 열렸나), `failText`·`STOP`·`GONE`(판단 21 글). 「제안대로 고르기」가 채울 칸(`fills`)과 일괄 단추 글(`headLabel`)도 여기 하나다(이슈 #20056). 공유 결정 판(`web/decpanel.js` 사진 줄)과 대화 결정 카드(`web/deccard.js`)가 같이 쓴다 — 둘보다 먼저 `ui.DECSEND_JS` 로 실린다. 결정 초안 `draft`(이슈마다 하나, 결정 화면 `web/decide.js` 와 공유 `web/share.js` 도 쓴다)와 그 초안이 나가는 규칙 `modeOf`·`fields`, 다른 창이 바꿨나를 재는 `moved` 도 여기다(이슈 #20683). | [`console-screens.md`](console-screens.md) 「결정 판」 |
| `web/deccard.js` | **대화 화면 결정 카드**(이슈 #2403)다. 서버가 숨긴 채 그린 카드(`decision_panel.talk_card`)를 펴고 접고 넘기고 답을 보낸다. 밀어 두지 않은 남은 결정이 둘 이상이면 장에서는 고르기만 하고 마지막 쪽 「보낼 답」에서 한 번에 보내며(`answers`), 하나면 그 장에서 바로 보낸다(이슈 #20056). 보낸 답은 카드 위 줄에서 10초를 기다린다. 쪽 바뀜 손맛 값은 파일 머리의 상수이고 둘째 누름 막기는 `esqFeel.K.again`(`againMs()`)이다. 순수 함수는 `window.esqDecCard`(시험 `tests/test_deccard_js.py`). 대화 화면에만 `ui.DECCARD_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「대화 결정 카드」 |
| `web/recent_done.js` | **「방금 처리」 줄**(이슈 #1229 D2, 결정 32·53)이다. `window.esqRecent` — `add(iid, kind, extra)`·`draw()`. 밀어서 보낸 동작을 같은 탭 `sessionStorage['dlg-recent']`(최대 5)에 두고 화면의 `.dlg-recent` 자리(`delegate_view.recent_slot` — 맡길 거리 위)에 그린다. 자리는 단추 줄(맡김·다시 띄움은 대화 보기, 나중에는 되살리기, 대기로·보관·답함·봤음은 이슈 열기)이다. 「지금」 자리(`data-rp="1"` — 절 「방금 처리」 + 한 줄 행, 「결정 다시 열기」·「안 봄으로」 판 줄)는 그 쪽과 함께 걷었다(#20145 판 2). 쓰는 쪽(`web/delegate.js`·`web/next.js`·`web/decpanel.js`)보다 먼저 `ui.RECENT_DONE_JS` 로 실린다. 밀기 엔진은 이 파일을 모른다. | [`console-screens.md`](console-screens.md) 「`/delegate` 맡길 거리」 |
| `chain_view.py` | **이슈 화면 「사슬」 보기**(이슈 #1956)다. `/issues?view=chains` 쪽(`render_page` — 도구줄과 조각 자리)과 조각 `GET /issues/chains`(`render_fragment` — 캐시 없이 부를 때마다 `chain_state.open_chains`)를 그린다. 줄 머리·사슬 칸·줄 글은 `chain_cli` 의 공용 함수를 그대로 불러 `watchdog chain` 과 같은 판정·순서·글을 낸다. | [`console-screens.md`](console-screens.md) 「`/issues` 사슬 보기」 |
| `oldissues.py` | **없앤 상태별 목록의 옛 주소 표**(이슈 #20619)다. `new_loc(질의)` 하나가 `/issues?view=list`·`owner=`·`tag=`·`state=` 같은 옛 꼴을 새 자리(작업·내가 할 일·만든 순·맡길 거리)로 바꾸고, 옛 주소가 아니면 None 이다. `GET /issues` 의 302 와 `issues.safe_back` 이 같이 써서 돌아올 주소가 두 번 튀지 않는다. 없앤 필터의 알림 글(`GONE`)은 `flow_view.NX_TOAST` 가 싣는다. | [`console-screens.md`](console-screens.md) 「없앤 상태별 목록과 옛 주소」 |
| `made_view.py` | **이슈 화면 「만든 순」 보기**(이슈 #2344 판 2)다. `/issues?view=made` 쪽(`render_page` — 도구줄, 첫 100건)과 조각 `GET /issues/made/rows`(`render_rows` — `offset` 0 이면 몸통 뿌리째, 그 뒤는 덧붙일 덩이)를 그린다. 재료는 `tracker.made_rows` 한 번(행·날짜별 수·칩 수). 캐시·자동 갱신 없음. 가벼운 판 조각 `GET /issues/<번호>/peek`(`render_peek`, 재료 `tracker.peek`)과 리포트 덩이(`reports_block` — 작업 목록 패널도 쓴다)도 여기다. 화면 동작은 `web/madelist.js`(목록)·`web/made.js`(판과 이전·다음), `mv-`·`pk-` 이름은 이 파일과 `shell.css` 에만 산다(`pk-rb` 는 작업 목록 패널도). 정리 칸은 만든 순에도 같다(`flow_view.repo_ctx`·`repo_mark` — 꼬리 글, 「안 정함」 범위의 어긋남 절 `_mis_section`, 머리 링크; 이슈 #20179 판 5 작업 2). 「내 요청」 칩(이슈 #20525 판 2)이 켜지면 `params` 가 `asked` 를 읽고 주소에 `order` 가 없을 때 차례가 보낸 순(`sent`, `tracker.made_rows(sent=)`)이며 뿌리 첫 자식에 보내기 전 묶음(`flow_view.unsent_box`)이 선다. | [`console-screens.md`](console-screens.md) 「`/issues` 만든 순 보기」 |
| `newissue.py` | **이슈 화면 「새 이슈 판」**(이슈 #2344 판 3) → **새 이슈 창의 폼**(이슈 #20485 판 2 — 창 조각 `frag`(`GET /issues/new?frag=1`), 보던 화면 한 줄 `where_line`, 설정 `newissue.*` 셋)이다. 두 보기(작업 목록·만든 순)가 도구줄 뒤에 싣는 판 폼(`block` — 서버가 그린 `form#new.ni`, 띄우기 기본값 한 줄은 설정 `launch.*`)과 도구줄 「새 이슈」 단추(`button`), `POST /issues/new` 의 multipart 한 번 길(`handle_post` — 담기 `file`(출처 열쇠와 앞뒤 물음을 받아 아이디어 여럿을 뒤에서 만드는 쪽도 쓴다, 이슈 #20897) → 첨부 `issue_file.store_files` → 모두 오르면 띄우기 `issues.launch_new` 또는 다듬기)과 JS 없는 첨부 실패 알림(`upfail_alert`)을 든다. 저장소 화면은 `preset` 으로 글과 저장소가 채워진 같은 판을 연다(이슈 #20028 판 4). 그 밖의 화면은 `pick_row` 의 「안 정함」 저장소 접이를 늘 세우고 고르지 않으면 담기만 된다(이슈 #20179 판 2). urlencoded(빠른등록·CLI)는 콘솔 `_post_issue_new` 가 종전 `issues.handle_create` 로 보낸다. 화면 동작은 `web/newissue.js`, `ni-` 이름은 이 파일·그 스크립트·`shell.css` 「새 이슈 판」 절에만 산다. **저장소 칸은 보는 저장소로 미리 채운다**(이슈 #20179 판 5 작업 5) — `scope_pick(judged, scope)` 가 `ui.shown_scope()` 를 보아 저장소·「저장소 없음」이면 그 줄, 「전체」·「안 정함」이거나 못 띄우는 줄이면 「안 정함」을 고른다(`pick_row(judged, tails, scope)`). 팀에 합류한 콘솔에서 팀 저장소 줄이 골라지면 접이 밖 한 줄 `TEAM_NOTE`(`data-ni-team`, `web/newissue.js` 가 켜고 끈다)가 선다 — `tracker.create` 가 만들 때 팀 서버에 먼저 만들기 때문이다. 접이 재료 메모의 지문(`_pick_key`)에 팀 합류 여부가 든다. | [`console-screens.md`](console-screens.md) 「새 이슈 창」 |
| `web/newdraft.js` | **새 이슈 창의 쓰던 글이 사는 자리**(이슈 #20683, `window.wdNewDraft` 의 `TEXT`·`FILES`·`get`·`set`·`add`). 창 속(`web/newissue.js`), 「여기서 묻기」(`web/herask.js`), 폰 「공유」(`web/share.js`)가 열쇠를 여기 한 곳에서만 얻는다. 저장은 `wdKeep` 하나이고, 너무 길거나 꽉 차 못 적으면 탭(`sessionStorage`)에 둔다. 탭에 남은 옛 초안은 기기에 글이 없을 때 한 번 옮긴다 | [`console-screens.md`](console-screens.md) 「새 이슈 창」 |
| `web/newissue.js` | **새 이슈 창 속**(이슈 #2344 판 3 → #20485 판 2)이다. 창 틀(`web/secwin.js` 새 이슈 종류)이 처음 열 때 따로 자산(`ui.NEWISSUE_JS_URL`)으로 싣고 `WdNewIssue.attach(자리, 환경)` 을 부른다 — 폼 조각(`GET /issues/new?frag=1`)을 받아 붙이고(앞 폼이 비었을 때만 바꿔 끼운다), 첨부 줄, `FormData` 한 번 보내기와 차례 줄, 실패 이어 하기(`/issues/<N>/file`·`/issues/<N>/session`), 상태 일곱, 담은 뒤 두 줄 알림(`div.niw-toast`), 보던 화면 함께 적기, 기억 넷(`sessionStorage`)을 맡는다. DOM 없는 조각(`midName`·`sizeLabel`·`limits`·`titleOf`·`failText`·`doneLines`·`swapOk`·`fresh`)은 `window.WdNewIssuePure`(시험 `tests/test_newissue_2344.py`·`tests/test_newissue_win_js.py`). | [`console-screens.md`](console-screens.md) 「새 이슈 창」 |
| `web/newissue_hook.js` | **새 이슈 창 갈고리**(이슈 #20485 판 2) — 이슈 화면 세 보기·저장소 채운 쪽 끝 인라인(`newissue.block`, `ui.NEWISSUE_HOOK_JS`). JS 가 돌면 쪽 폼(JS 없는 길)과 가림막을 걷고, `#new` 해시를 곧바로 떼어 `wdSecWin.newIssue` 로 창을 부르며(채운 쪽은 `data-ni-preset` 을 조각 질의로), 이슈 목록 화면에서 닫힌 창으로 파일을 끌어 오면 창을 연다(시험 `tests/test_newissue_focus_20136.py`). | [`console-screens.md`](console-screens.md) 「새 이슈 창」 |
| `flow_view.py` | **작업 흐름 그림**(이슈 #1082)이다. 행의 앞자리 표지(`lead_mark`)와 단계 열(`stage_col` — 판정은 `issuestage`, 이슈 #20145), 20px 고리(`ring` — 옛 「지금」 고정 행이 쓰던 그림, 지금 그리는 화면은 없다), 동작 판 끝 아홉 칸(`big_cells`), 목록(`render_list` — 작업 탭은 묶음 `_work_board`(판정 `issuegroup`, 그림 `group_view`)이고 끝남 탭은 구획 하나 `_done_tab`, 작업 탭 「끝남」 줄의 재료 `done_mirror`, 메뉴 수가 세는 줄 `me_order`), 이슈 화면 도구줄(`toolbar` — 거르기 칸·⋯·「새 이슈」, 이슈 #2344·#20762), 쪽(`render_page` — 도구줄, 목록, 동작 판 자리 — `?added=`·`?nx=` 토스트, #20145 판 2), 행 꼬리 맨 앞 안 본 리포트 표지(`unseen_mark` — 재료 `_attach_unseen`), 최근 끝남 끝 줄(`_done_ends` — 「안 본 리포트 n건 더 — 할 일에서」·「오늘 처리 전부」), 30초 조각(`render_list_fragment`, `GET /issues/flow[?q=]` — 거르기 글로 거른다, 「내 차례」 머지 큐 정지 행 포함), 부를 때만 여는 동작 판(`render_panel`, `GET /issues/<id>/panel` — 판과 폰 시트가 같은 줄 `panel_lines` 와 채운 단추 `panel_primary` 를 쓴다), 머지 큐 띠(`strip`, `GET /merge/strip` 의 그림 — 재료는 `merge_queue.render_strip`. 이슈 화면에서는 뺐고 주소만 남았다)를 그린다. 고정 행 재료 `pin_rows`(`flow.collect(pins=True)` → `tracker.pin_key` 차례, 이슈 #20011 판 2)는 작업 목록 고정 행·메뉴 시트 「이어 가는 대화」(`talk_top`)·대화 목록 펼침 판이 같이 쓴다. `wf-` 이름은 이 파일과 갈래 모듈 `group_view.py`, `shell.css` 에만 산다. 두 보기 쪽(작업 목록·만든 순)의 폰 「이 화면」 칸은 `view_acts(view, q)` 하나가 짓고(작업·만든 순·맡길 거리·더 보기, 「더 보기」는 도구줄 ⋯ 의 `data-pact="viewmore"` 를 누른다), 두 쪽이 `ui.page(acts=…, act_on=…)` 로 싣는다(이슈 #20111 판 4). **「안 정함」 정리 칸**(이슈 #20179 판 5 작업 2)의 목록 쪽도 이 파일이다 — `_repo_view`(작업 목록)·`repo_ctx`(만든 순)가 `repo_suggest.facts` 로 읽은 사실 한 벌을 `repo_note`·`repo_mark`·`_repo_decorate` 가 행에 달고(꼬리 앞 「제안 X · 까닭」·노란 「제목은 X」, 행 표지 `data-repo-iid`·`data-repo-pick` `sort`/`mis`), `sort_lead`(머리 글)·`mis_block`·`mis_section`(어긋남 절)·`scope_empty`(「저장소 없음」 빈 상태의 제안 줄)가 그린다. `unpicked_link` 는 머리 「안 정함 n · 어긋남 m」이고 목록 뿌리의 `data-unpicked`·`data-mis` 를 30초 조각이 `web/flow.js` `unlink` 로 읽어 고친다. `panel_scripts` 가 두 보기에 고르는 판 스크립트를 싣는다. **「내 요청」 칩**(이슈 #20525 판 2)의 서버 쪽도 여기다 — ⋯ 의 「내 요청만 보기」(`toolbar(asked=)`), 주소 읽기(`asked_param`)·읽기(`read_asked` → `Asked`)·뿌리 표식(`asked_attr`)·켜진 목록 맨 위 줄(`asked_on`)·빈 줄(`asked_line`)·보내기 전 묶음(`unsent_box`)·묶음 CSS(`asked_css`)와 작업 목록 `render_list(asked=)` 의 거르기. 두 보기가 같은 도우미를 쓴다. | [`console-screens.md`](console-screens.md) 「`/issues` 작업 목록」 |
| `issuegroup.py` | **이슈 목록의 묶음 판정**(이슈 #20762)이다. 순수 모듈이다. 흐름 행(`flow.rows`)의 `grp`(판정에 쓴 사실)를 읽어 서는 묶음(`group_of` — `GROUPS`), 내 차례의 갈래(`kind_of` — 결정·머지·이슈), 첫 칸(`when`), 사실 한 토막(`fact`), 묶음 안의 차례(`split`, 시작 전은 `start_key`), 먼저 보일 줄 수(`SHOW`), 이슈가 아닌 줄(`halt_row`·`lost_rows`)을 낸다. 단계 재료 없이 지은 행도 같은 묶음이다(배포 실패만 다르다) | [`console-screens.md`](console-screens.md) 「탭 셋과 작업 탭 묶음」, 설계 `specs/2026-12-28-issue-list-less-20762-design.md` 2절 |
| `stucksheet.py` | **막힌 이슈 한 장의 판정**(이슈 #20795)이다. 읽기만 한다. 목록의 「내 차례」(`issuegroup`)와 진단(`next_view._prep` 의 `diagnose.Diag`)을 읽어 「내가 풀 것」과 「저절로 풀릴 것」으로 가르고(`sheet`), 줄마다 까닭 문장과 단추(`Act`)를 정한다. 앞 이슈가 너무 늦어 못 뜨는 이슈는 `late`(기준은 설정 `stuck.late_days`), 기다리던 머지가 들어갔는데도 앞 이슈에 묶여 선 이슈는 `landed`, 뒤에서 함께 기다리는 이슈는 `behind` 가 낸다. 세션 목록이 없으면 `Unread` 를 던진다 | 설계 `specs/2026-12-30-stuck-20795-design.md` 3절 |
| `stuck_page.py`·`web/stuck.js`·`web/stuck.css` | **막힌 이슈 화면**(이슈 #20795)이다. `/issues/stuck` 의 쪽, 목록 조각, JSON 을 짓는다. 판정은 `stucksheet.sheet` 의 것이고 여기는 글과 폼으로 옮기기만 한다. `web/stuck.js` 는 폼 둘(띄우기, 앞 이슈 빼기)을 그 자리에서 보내고 결과나 까닭을 세우며, 밖에서 바뀌면 목록만 다시 받는다. JSON 은 새 세션 목록을 기다린 뒤 판정한다 | [`console-screens.md`](console-screens.md) 「막힌 이슈」 |
| `group_view.py` | **작업 탭의 묶음 그림**(이슈 #20762)이다. 묶음마다의 html(`sections`), 머리와 접이, 행의 속(`row_body`), 이슈가 아닌 줄(`made_row`)을 그리고 `draw` 가 짜임 셋(설정 `issues.layout` — 위에서 아래로 `_board`, 세 열 `_cols`, 시간 순 한 줄 `_timeline`)으로 늘어놓는다(짜임마다 첫 머리나 띠에 폰 앱 이름표 자리 `data-app-name-room`). 판정은 `issuegroup` 것을 읽기만 한다 | [`console-screens.md`](console-screens.md) 「행과 묶음」, 설계 `specs/2026-12-28-issue-list-less-20762-design.md` 3~5절 |
| `web/flow.js` | 작업 흐름의 화면 동작(이슈 #1082 → #20145)이다. 폰 판정이면 행을 한 번 누르면 행 링크대로 들어가고 동작은 길게 누름 시트다. 그 밖은 행을 한 번 누르면 동작 판을 `[data-pane=detail]` 에 열고 같은 행을 두 번 누르면 행 링크대로 들어간다(이슈 #20255 — 첫 누름 뒤 500ms 는 판이 누름을 지나 보낸다). 키 `.`·`r`(`window._wfPanel`)도 판을 연다 — `→` 는 판이 열려 있을 때만 판이고 닫혀 있으면 Enter 처럼 링크대로 들어가며, 들어간 이슈를 탭에 적어(`wd.talkfrom`) 대화 면 `←` 가 그 목록 행으로 돌아온다(이슈 #20252 판 4). 들어가는 누름 뒤와 목록을 간 직후 400ms 의 누름은 먹는다. 판·시트의 안 낸 글은 이 기기에 남고(기록은 `web/keep.js`, 결정은 `web/decsend.js` `draft`, 이슈 #20683), 완료·보관·고정·상태 줄은 JSON 으로 내고 10초 되돌리기를 세운다. 작업 탭 묶음의 접이(`button[data-sf]`)를 여닫고 편 것을 `wd.sfold` 에 기억한다. 이슈 없는 세션 행의 판에는 그 행 시트 덩이(`.rp-acts`)를 `[data-free-acts]` 로 복제한다. 30초마다(탭이 보일 때, 글 쓰는 칸·열린 접이·행 메뉴·`dialog` 가 없을 때 — 거르기 칸은 글 쓰는 칸으로 치지 않는다) 목록(거르기 글 `q` 를 싣는다)과 패널을 새로 받고 `_focusKeep` 으로 포커스와 `.sel` 을 지킨다. 목록에 `[data-pending]` 이 있으면 5초 뒤 다시 받는다(여섯 번까지). 자리는 data 속성으로만 찾는다. 목록 받기는 `window._wfRefresh` 로 나가 거르기 칸이 부른다. 처리 중 머리의 「다시 읽기」(`[data-reread]`)도 목록만 다시 받는다. | [`console-screens.md`](console-screens.md) 「`/issues` 작업 목록」 |
| `mine.py` | **「내가 할 일」 탭의 순수 모델**(이슈 #20152 판 1)이다. DB 를 읽지 않는다. 담당 「직접」 판정(`is_direct`)과 이 탭에 서는 행(`on_tab`), 갈래 태그(`mine:decide`·`mine:wait` → `gallery`), 구획(`section_of` — 날짜가 먼저)과 구획 안 차례(`order`), 「오늘 n」(`today_n`), 때 낱말·꼬리 낱말(`when_word`·`tail_word`), 메모 토막(`memo`·`memo_view` — 대괄호 머리 줄과 기계 표지 줄은 뺀다), 기다림 시작 날(`wait_from` — 되돌린 `[옮김]` 줄은 안 센다), 든 때의 지문(`was_of`), 옮기기 규칙의 정본(`move_plan` — 시안 2회차 4절 표, 칸 넷의 꺼짐·놓기 전 글은 `move_table`)을 둔다. 판 3 매주 몫은 item 의 `rec`·`draft`·`lead`(행에 실린 `week` 에서) — 「지금 할 것」 문턱이 `lead` 일이고 초안이 온 일은 기한과 상관없이 오늘 기한 무리 맨 앞에 서며 「오늘 n」에 든다, 꼬리 낱말 앞에 「매주 월·목」과 초안 말이 선다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `mine_view.py` | **「내가 할 일」 판 그림**(이슈 #20152 판 1)이다. `flow_view.render_list(tab="mine")` 가 부르는 `render_board`(구획 여섯·행·펼친 메모·「완료」 폼·빈 탭), 행 item(`item_of` — `flow_view._attach_mine` 이 DB 값으로 짓는다), 도구줄 「세로 · 가로」(`view_toggle`)와 데스크톱 처음 한 번 안내(`drag_hint`)를 그린다. 판 3 은 매주 행 표식 `data-mw-row`, 꼬리 조각 `span.mw-t`, 초안 표지(`MARK_DRAFT`)·「초안이 안 왔다」 행 바탕, 펼친 메모 맨 위 초안 한 줄(`div.mw-dl`)과 곁의 「이번 차례 끝」 폼·「초안 열기」/「배치에서 보기」 링크(`a.mw-go`)를 그린다. 클래스 접두는 `mb-`(매주 몫은 `mw-`)이고 행 꼴 `wf-` 몇 개를 빌린다(이름 겹침 그물의 허용 표). | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `mineact.py` | **옮기기 쓰기**(이슈 #20152 판 1) — `POST /issues/<id>/move`(`handle_move`, `issues.handle_move` 가 위임)다. `was` 지문이 다르면 409 로 아무것도 안 쓰고, 갈래 태그·고정·`[옮김]` 기록 한 줄을 한 트랜잭션(`BEGIN IMMEDIATE`)으로 쓴다. `undo=1` 은 앞 갈래·고정·차례를 되쓰고 `[되돌림]` 줄을 더한다. 답은 늘 JSON 이다. 메모 남기기 JSON(`/log` `fmt=json`)은 `issues.handle_log` 에 있다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `web/minememo.js` | **「내가 할 일」 메모 펴기·쓰기·끝내기**(이슈 #20152 판 1)다. 한 행 펴기와 구획 「메모 펴기」(기억 `wd.mine.fold`), 데스크톱 글 칸과 키 `r`(`_mineWrite`), 폰 쓰기 시트, 정할 것·기다리는 것의 「완료 · 할 일로 바꾸기」 한 줄, 폰 밀기(왼쪽 완료·오른쪽 정보), 처음 한 번 안내(`wd:mine-hint`), 30초 갱신 뒤 다시 걸기(`_mineApply`)를 한다. 옮기기를 보내는 길은 여기 `window._mineMove` 하나다(알림·10초 되돌리기·다시 받기·그새 바뀜). | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `web/minedrag.js` | **「내가 할 일」 가로 보기·끌어 옮기기**(이슈 #20152 판 1)다. 「세로 · 가로」(기억 `wd.mine.view`, 목록 폭 900px 밑이면 세로), 마우스·펜 4px 끌기와 폰 길게 눌러 들기(밀기 엔진 `c.lift`), 아래 네 칸과 한 줄, 칸 밖·Esc 그만두기, 놓은 자리 짚기(`_mineLanded`), 판·시트의 「옮기기」 단추, 가로의 `h`·`l`(`_mineSide`)을 한다. 손맛 상수는 머리 `var K`(길게 누름·되돌리기는 공용 `esqFeel.K`). 처음 한 번 안내 `wd:mine-drag-hint`. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `mineline.py` | **「내가 할 일」 한 줄 풀기의 정본**(이슈 #20152 판 2)이다. 순수 — DB·시계를 읽지 않는다. `parse(글, 이름, 오늘, lit)` 이 시안 1회차 5절 표대로 기한(`~오늘`·`~금`·`~12/22`, 시각은 제목 끝)·프로젝트(`#이름` — 같은 이름 → 앞 글자, 여럿이면 `pick`, 없으면 새 것과 비슷한 이름 `like`)·태그(`#이름/태그`)·매주(`~매주목`·`~매주 월,목` → `rec` 요일 글자, 기한은 오늘부터 첫 요일 — 판 3)·제목·글로 둔 까닭(`notes`)을 가른다. `web/mineline.js` 앞 절과 한 줄씩 같고 사례 표 `tests/mineline_cases.py` 로 대조한다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `mineadd.py` | **한 줄 담기 쓰기**(이슈 #20152 판 2) — `POST /issues/mine-add`(`handle_add`, console 의 `/issues/` POST 사슬)다. 화면이 본 값(`seen=1`)을 쓰고 다시 읽은 값과 다르면 `reread`, 담당 「직접」·크기 S·출처 「할 일 한 줄」, 모르는 프로젝트는 쓰기 잠금 안에서 찾고 만든다, 같은 제목 10초 가드, 기다리는 것은 `[담음]` 줄. `undo=1` 은 그 담기가 만든 것만 그새 아무것도 안 붙었을 때 지운다(120초 창). `rec`(판 3)이 오면 반복 줄을 함께 쓰고 알림 끝에 「. 매주 월·목」(팀 프로젝트면 반복 없이 「. 팀 이슈라 매주는 걸지 않았다」), 「지금 할 것」 문턱은 `mineweekact.lead`. `project_names` 가 프로젝트 단추 차례(사람 설정 `mine.proj_order`)다. 답은 JSON, JS 없는 폼은 302. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `web/mineline.js` | **「내가 할 일」 한 줄 담기 화면 손**(이슈 #20152 판 2)이다. 앞 절은 순수 함수 `window.wdMineLine`(`parse` — `mineline.py` 와 같은 규칙, `days`·`put`·`projButtons`), 뒤 절이 데스크톱 칸의 미리 보기·조각 닫기·단추 줄(「기한」·판 3 의 「매주」 요일 줄 `weekButtons`)·「다른 날」·담기·실패 줄·되돌리기와 폰 시트(`_mineLineOpen`)다. 보내기·알림·다시 받기는 `window._mineKit`(web/minememo.js), 짚기는 `_mineLanded`(web/minedrag.js)를 빌린다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `mineweek.py` | **「내가 할 일」 매주 하는 일의 순수 모델**(이슈 #20152 판 3)이다. DB·시계를 읽지 않는다. 요일 글자(`canon`·`valid`·`word`·`buttons` — 월~일 차례 글자, 배치 `WEEKDAYS` 와 같은 차례), 차례 셈(`first_on`·`next_due`·`change_due`·`reopen_due`), 발사 전 문(`gate` — 닫힘·기한 없음·지난 차례 안 끝냄·이번 차례 끝냄·이미 띄움·아직 이름, 띄우는 날은 `launch_on` 과 같다), 초안 상태(`draft_state` — `later`·`make`·`ready`·`fail`·`off`, 넘는 때 `DRAFT_GRACE_MIN`)와 그 말(`draft_word`·`draft_line`), 어긋남 줄(`mismatch`), 쓰기 지문(`was_of`), 초안 세션 발사문의 첫머리 한 줄(`prefix_line` — `{wd_bin}` 자리표시 그대로)과 화면 글 상수를 둔다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `rowacts.py` | **목록 행의 ⋯ 메뉴 정의 하나**(이슈 #20619)다. 작업, 내가 할 일, 끝남, 만든 순, 맡길 거리가 함께 부른다. 줄의 차례와 글(`LINES`), 행의 사실로 보일 줄을 고르는 `keys`, 행 끝 ⋯(`cell`), 행에 보이는 「맡기기」(`give_button`), 쪽에 한 벌인 메뉴 틀(`template`), ⋯ 가 없는 행의 판에 앞서 서는 세 줄(`side_lines`)을 둔다. 어느 목록이 부르는지 모르고, DB 를 읽지 않는다. | 아래 상세 절, [`console-screens.md`](console-screens.md) 「목록 행의 ⋯ 메뉴」 |
| `web/rowacts.js` | **⋯ 메뉴와 「맡기기」의 화면 손**(이슈 #20619)이다. 여는 순간 틀에서 줄을 옮겨 채우고, 폰에서는 짧은 시트로 연다. 완료·고정 같은 줄은 판과 같은 폼을 지어 내고, 맡기기는 10초 유예(`defer`)로 보낸다. 자리 잡기와 화살표, Esc 는 `web/rowmenu.js` 몫이다. | 아래 상세 절, [`console-screens.md`](console-screens.md) 「목록 행의 ⋯ 메뉴」 |
| `web/closeask.js` | **닫기 전 경고 화면의 「그래도 완료」**(이슈 #20619)다. 목록에서 닫을 때와 같은 JSON 길로 보내고, 되돌리기를 다음 화면의 알림(`wdFresh.note`)으로 넘긴다. 거절이나 끊김이면 보통 폼으로 낸다. | `issues._register_ask_gate`, 그물 `tests/test_state_close.py` |
| `mineweekact.py` | **매주 하는 일 쓰기**(이슈 #20152 판 3) — `POST /issues/<id>/week`(`handle_week`, `issues.handle_week` 가 위임)다. `do` 넷(`end` 이번 차례 끝·`skip` 건너뛰기·`day` 요일 하나 켜고 끄기·`job` 초안 작업 고르기와 떼기)을 `was` 지문과 함께 한 트랜잭션(`BEGIN IMMEDIATE`)으로 쓴다 — 이슈 기한, 반복 줄(`tracker.repeat_*`), 끝·건너뛰기의 메모 줄 하나. 작업 하나는 이슈 하나(`tracker.repeat_take_job`). `undo=1` 은 앞 상태(`snap`)를 바이트 그대로 되쓰고 쓴 메모 줄을 지운다(120초 창). 팀 이슈·닫힌 이슈는 409. 「지금 할 것」 문턱은 사람 설정 `mine.week_lead`(`lead`). 잡 표는 `batch.draft_jobs` 로만 읽는다. 답은 JSON, JS 없는 폼은 302. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `web/mineweek.js` | **「내가 할 일」 매주 하는 일의 화면 손**(이슈 #20152 판 3)이다. 판 바닥·판 줄·폰 시트·펼친 메모 곁의 매주 쓰기 폼(`form[data-mw]`)을 문서 위임 submit 하나로 받아 `window._mineKit.post` 로 보내고(누른 요일 단추의 값을 싣는다, 고를 수 없는 고르개 선택지는 안 낸다), 알림과 10초 되돌리기, 목록 다시 받기(판이 그 행 것이면 판도 — flow.js `_wfStay`)와 짚기(`_mineLanded`)를 한다. `window._mineWeekEnd(행)` 은 폰 왼쪽 밀기의 「이번 차례 끝」 — 바로 저장한다. 「반복 그만두기」는 `/state` 닫기 폼이라 flow.js 가 받는다. | [`console-screens.md`](console-screens.md) 「「내가 할 일」 탭」 |
| `web/issuefind.js` | 이슈 화면 거르기 칸(이슈 #2344)이다. 작업 목록·만든 순 쪽 끝 인라인(`ui.ISSUEFIND_JS`). 치는 대로(150ms) 주소·제목 줄 탭 주소의 `q` 를 바꾸고 작업 목록은 `window._wfRefresh`, 만든 순은 `window._mvRefresh` 로 몸통을 다시 받는다. 검색 창의 「화면 안」이 이 목록의 이슈를 찾는 손잡이 `window._wfHere`(`name`, `asked()`, `repo()`, `finds(q)`, `apply(q)`, 이슈 #20646)도 여기서 건다. 폰의 필터 줄 접기(`data-wf-fold`, 이슈 #20645)도 여기서 한다(글이나 「내 요청」이 있으면 접지 않고, `window._wfUnfold` 로 하단 「검색」·「필터 칸」·`f` 키가 편다). Enter 는 번호 주소면 서버 바로 가기, 아니면 맨 위 행이 여는 곳(산 세션이 있으면 대화, 없으면 상세 — 행 누름과 같다, 이슈 #20090), 0건이면 검색 창. 주소는 지금 쪽 주소에서 만든다(경로 접두 글자 없음). | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」 |
| `web/filterbox.js` | **목록 거르기 칸 공용 모듈**(이슈 #20007 판 3)이다. `window.wdFilter` 하나(`match`·`words`·`mount`·`basic`·`paged`·`withQ`·`enc`) — 칸 HTML 은 `ui.filter_box`, 0건 줄은 `ui.filter_zero` 가 그리고, 칸을 그리는 화면이 화면 엔진 앞에 인라인(`ui.FILTERBOX_JS`)으로 싣는다. 화면 엔진은 `mount(input, {apply, server, top, zero, names})` 로 「무엇을 거르나」만 넘기고(안 넘기면 `data-wd-lst` 뿌리 안 `[data-title]` 행을 거르는 기본 엔진), 칸 안 수 「센 것 n건」·지우기·Esc 한 번 지움 두 번 나감·0건 줄·`[data-wd-fhide]` 접기·칠하기(`wd-filter`)·주소 `q`(`data-wd-nourl` 이면 안 남김)와 `[data-keepq]` 고침·Enter(맨 위 행, 없으면 검색 창)는 모듈이 한 벌로 한다. 맞춤 규칙은 `tracker.filter_match` 와 같다(`tests/test_filterbox_js.py` 표). 나눠 싣는 목록(알림·세션, `rowfind.js` 의 머지 큐 전부 보기)은 `paged(input, load[, 바탕 엔진])` 이 조각 맨 앞 표지(`<i hidden data-wd-total data-q>`)로 전체 수와 「이 목록이 어느 글로 거른 것인가」를 안다(판 4). | 계획 `specs/2026-12-06-screen-find-pan3-plan.md`·`specs/2026-12-07-screen-find-pan4-plan.md` 「공용 계약」 |
| `web/listfind.js` | **배치·회의록·알림의 거르기 엔진**(이슈 #20007 판 4)이다. `filterbox.js` 뒤에 인라인(`ui.LISTFIND_JS`)으로 싣고, 목록 뿌리를 적은 칸(`[data-wd-filter][data-wd-lst]`)마다 뿌리의 data 속성에 맞는 엔진을 한 번 붙인다 — `[data-wd-tiles]` 배치(맞는 타일이 든 접이를 거르는 동안만 편다), `[data-wd-nlist]` 알림(나눠 싣기, 「n건 모두 읽음」), 그 밖은 기본 엔진. 세션 화면은 싣지 않는다(`web/sessions.js` 가 30초 재조회와 한 길로 붙인다). | [`console-screens.md`](console-screens.md) 「배치」·「알림함 거르기 칸」 |
| `web/rowfind.js` | **목록 화면의 필터 엔진**(이슈 #20485 6-1 판 2)이다. 행에 속성만 달면 되는 화면(할 일, 결정, 맡길 거리, 머지 큐 전부 보기, 관전, 일정)이 쓴다. 칸은 `ui.row_find_bar`, 뿌리는 `[data-wd-rows]`, 행은 `ui.find_attrs`(`data-title`·`data-ids`·`data-at`)이고 스크립트는 `ui.ROWFIND_SCRIPTS` 한 줄을 화면 스크립트 앞에 싣는다(`listfind.js` 와 같은 화면에 싣지 않는다). 안 맞은 행에 `data-wd-fout` 을 달고 `hidden` 은 건드리지 않는다. 수는 서로 다른 `data-at` 수라 표와 폰 목록에 두 벌로 서는 행이 1건이다. 설 행이 없는 `[data-wd-fgroup]` 은 함께 숨고, 거르는 동안 뿌리에 `data-wd-filtering` 이 선다. 늦게 온 행은 다시 거르되 칸 안 수 같은 글 바뀜은 보지 않는다(칸이 뿌리 안에 서면 끝없이 돈다). 뿌리의 `data-wd-paged` 는 나눠 싣는 목록이라, 쪽을 `q` 만 바꿔 받아 뿌리 안쪽을 간다(표지 `<i hidden data-wd-total data-q>` 가 뿌리 안에 있어야 한다). 주소 `at` 의 행은 필터와 상관없이 서고 초점이 떠나면 빠진다. 해시 `#find` 는 칸에 초점을 준다. 숨은 행은 제출에서도 빠진다 — 숨은 행 안의 입력과 `data-wd-for=<행 열쇠>` 를 단 입력(한 폼이 여러 행의 id 를 싣는 할 일 「모두 했다」)을 `disabled` 로 막고(`data-wd-fdis`) 글을 지우면 되돌리며, `form[data-wd-bulk]` 의 수 글(`data-wd-n`)은 보이는 행 몫으로 바뀌고 둘 미만이면 폼째 숨는다(이슈 #20485). | 그물 `tests/test_rowfind_js.py` |
| `web/fboxmenu.js` | **필터 칸의 필터 메뉴**(이슈 #20485 6-1)다. `window.wdFMenu` 하나이고, `ui.filter_box(menu=…)` 를 그린 화면이 `ui.FBOXMENU_JS` 로 싣는다. 칸 왼쪽 필터 단추, 메뉴 글쇠(↑↓·Home·End·Enter·Esc·Tab), 켜진 필터 칩을 맡고, 고르면 찾기 줄에 `wd:fmenu` 사건을 낸다. 무엇을 거르는지는 화면 엔진 몫이다. | [`console-screens.md`](console-screens.md) 「`/settings` 설정」 |
| `web/landing.js` | **착지 공용 모듈**(이슈 #20485 6-1)이다. `window.wdLand = {mark, scrollTo}`(`ui.LANDING_JS`). `mark(행, 초점 자리)` 는 행에 `data-wd-at` 표시와 초점을 주고 붙은 찾기 줄에 가리지 않게 굴린다. 표시는 초점이 행을 떠날 때까지다. 검색 창이 보낸 주소 `at` 을 받는 화면과 폰 ＋ 「필터 칸」이 쓴다. | 그 파일 머리 주석 |
| `web/settingsfind.js` | **설정 화면의 필터 엔진**(이슈 #20485 6-1)이다. 칸과 폼 밖 카드를 등급 차례로 세우고, 「공장값과 다름」·절 목록·절 판·착지·떠남 확인을 맡는다. 정규화는 `findlist.NORM_JS` 글자 그대로라 검색 창과 맞춤이 같다. `ui.SETTINGSFIND_JS` 를 공용 칸·메뉴·착지 뒤, `web/settings.js` 앞에 싣는다. | [`console-screens.md`](console-screens.md) 「`/settings` 설정」 |
| `web/setrow.js` | **설정 칸 줄 갈아 끼우기**(이슈 #20509, `web/teamset.js` 에서 뗐다)다. 서버가 새로 그린 칸 줄을 `wdSetRow.swap` 으로 바꿔 끼우고, 저장 전에 고친 값을 새 줄로 옮기고, 저장 줄과 필터를 다시 세게 한 뒤 뿌리로 `wd:row` 를 쏜다. `dirty` 는 그 칸이 저장 전인지 답한다. 폰에서 칸 이름을 길게 누르면 ⋯ 를 여는 것도 여기다. 모든 관제소의 설정 화면에 실리고 `ui.SETROW_JS` 가 `web/teamset.js`·`web/factory.js` 앞에 싣는다. | [`console-screens.md`](console-screens.md) 「공장값」 |
| `web/teamset.js` | **설정 화면의 팀 줄**(이슈 #20575)이다. 팀 줄 여닫기, ⋯ 의 두 동작, 거는 판에 줄 자료(판은 `web/teampanel.js`), 보내기(20초에 끊음)와 되돌리기를 맡는다. 마크업은 서버(`teamset_view.py`)가 그리고, 이 스크립트는 `…/settings/team` 으로 보낸 뒤 답의 줄을 `web/setrow.js` 의 `wdSetRow.swap` 에 넘겨 갈아 끼우고, 줄이 갈렸다는 `wd:row` 를 받아 화면 머리의 「팀이 정한 칸」 수를 다시 센다. 폰의 칸 이름 길게 누르기도 `web/setrow.js` 에 있다. 팀에 이어진 콘솔에만 실린다(`ui.TEAMSET_JS`, `web/setrow.js` 바로 뒤). | [`console-screens.md`](console-screens.md) 「팀 값」 |
| `web/teampanel.js` | **거는 판**(이슈 #20622, `web/teamset.js` 에서 뗐다)이다. 값과 방식을 고르는 판(데스크톱 오른쪽 440px, 폰 셸 시트)의 그림, 초점, Esc, 보내는 중과 실패를 맡는다. 무엇을 거는지는 모르고 부르는 쪽이 `wdTeamPanel.open({…})` 로 자료와 부름을 준다(꼴은 파일 머리말). 꾸밈은 `web/teampanel.css`. 설정 화면(`ui.TEAMSET_JS` 앞)과 내 메뉴 고치기(`ui.MYMENU_JS` 뒤)의 팀 관리자 화면에만 실린다. | `web/teamset.js`·`web/teamnames.js` 행 |
| `web/teamnames.js` | **메뉴·묶음 이름을 팀에 걸기·풀기·되돌리기**(이슈 #20622)다. 내 메뉴 고치기의 `data-ts` 단추(⋯ 의 팀 구획, 잠긴 까닭 줄, 관리자 겹침 띠, 행 밑 결과 줄)를 받아 `…/settings/team` 에 `kind=name·group` 으로 보내고, 답을 `window.wdMyMenu`(`setTeam`·`line`·`tell`)로 그 자리에만 옮긴다. 팀 관리자 화면에만 실린다(`ui.TEAMNAMES_JS`, `web/teampanel.js` 뒤). | `teamnames_view.py` 행 |
| `web/factory.js` | **공장값 따르기·담기·올리기**(이슈 #20509)다. 설정 화면과 내 메뉴 고치기 화면의 `data-fa` 단추를 받아 `…/settings/factory` 로 한 번에 하나씩 보내고(20초에 끊음), 답으로 칸 줄, 카드, 이름 곁 글을 바꾼다. ⋯ 가 열릴 때 저장 전 값이면 담기를 끄고 까닭을 세운다. 「이슈로 올리기」는 새 이슈 창을 채워 열고, 이슈가 만들어지면 오는 `wd:issue-made` 를 받아 카드를 다시 그린다. 마크업은 `factory_view.py` 가 그린다. `ui.FACTORY_JS` 가 설정 화면에서는 맨 뒤에, 내 메뉴 고치기 화면에서는 발행하는 관제소일 때만 싣는다. | [`console-screens.md`](console-screens.md) 「공장값」 |
| `web/batch.js` | **배치 화면의 손맛**(이슈 #2310 판 2)이다. 밀기 엔진 뒤에 인라인(`ui.BATCH_JS`)으로 싣는다. 스위치 폼을 10초 유예(`esqSwipe.defer`)로 보내고, 폰에서 타일 머리 누름을 상세 시트로 돌리고, 떠나며 보낸 값이 안 그려진 새 화면을 한 번 다시 받는다. 엔진이 없으면 아무것도 막지 않는다. 설정 화면 머지 큐 카드의 작업 행도 같은 스위치 유예를 쓴다(`[data-job][data-title]`, 이슈 #20168). | [`console-screens.md`](console-screens.md) 「배치」 |
| `web/mergeset.js` | **설정 화면 머지 큐 카드의 손맛**(이슈 #20168)이다. 밀기 엔진과 `web/batch.js` 뒤에 인라인(`ui.MERGESET_JS`)으로 싣는다. 폰은 작업 행을 상세 시트로 열고, 데스크톱은 제자리 펼침에서 Esc 로 접고, 좁은 폭은 선언 블록을 접은 채 열고, `#merge-<키>` 로 오면 그 카드에 초점을 둔다. | [`console-screens.md`](console-screens.md) 「`/settings` 설정」 |
| `web/bake.js` | **지금 보이는 화면을 그림으로 굽는 부품**(이슈 #20110)이다. `window.wdBake(opt)` 하나이고 JPEG `{blob, url, w, h, masked}` 를 준다. 보이는 요소만 복제하고 스타일시트를 실어 SVG foreignObject 로 그린다. 화면은 읽기만 하고 입력칸의 값은 점으로 바꾼다. `web/screensend.js` 와 한 자산으로 실린다(`ui.SCREENSEND_JS_URL`). | 「`web/bake.js`」 절 |
| `web/screensend.js` | **화면 보내기 창**(이슈 #20110)이다. `window.wdScreenSend`(`open`·`press`·`close`·`isOpen`·`busy`·`shooting`·`hold`·`kept`)와 DOM 없는 조각 `wdScreenSendPure`(글의 틀, 못 보낸 까닭, 보낼 곳 고르기와 이름)를 둔다. 찍고, 글을 받고, 있던 두 길로 보내고, 못 보낸 까닭마다 다음에 할 일을 낸다. 입구는 `data-ss-open` 이다. | 「`web/screensend.js`」 절 |
| `web/mark.js` | **화면 마킹 오버레이**(이슈 #1120)다. 토글(`.topmark`, 머리에서는 감춰 두고 화면 보내기 창과 `m` 이 켠다)이 켜지면 마우스 아래 요소를 강조하고, 누르거나 끌어서 자리를 고르면 고르기가 저절로 꺼지고, 고른 자리는 서로 다른 화면의 것을 12곳까지 한 마크(「쓰는 마크」)에 모아 메모 칸에서 `POST /inbox/mark` 로 담는다(이슈 #20485 판 2, #20568). 쓰는 마크는 `web/mark_store.js` 에 있어 화면을 옮기거나 새로 고쳐도 남고, 그림을 굽는 중에 옮기면 Navigation API 로 붙든다. 자리마다 그 순간 화면을 굽고(`wdBake`) 설정 `mark.shot` 대로 오려 JPEG 로 multipart 에 싣는다. 틀은 고른 요소를 닻으로 따라가고(안쪽 스크롤 판·sticky), 지금 자리만 손잡이 넷, 그림을 누르면 크게 보기, Esc 는 층마다 하나다. 찍는 동안 화면의 링크와 단추는 막는다. 선택자는 태그, 첫 클래스, `nth-child` 로 짓고 상태 클래스(`sel`, `on` 등)는 뺀다. 새로 연 화면에서 같은 자리를 찾아야 발사된 세션이 `capture shot --selector` 로 다시 찍을 수 있다. 구석 알약 「마킹 N」은 `GET /inbox/mark` 로 채운다. 산 세션이 붙은 이슈 화면(전체 화면, 또는 `/issues` 의 열린 상세 패널)이면 대화 뿌리의 `data-live` 를 읽어 「#<번호> 세션에 보내기」를 더 내고 `POST /issues/<id>/sessionchat/mark` 로 보낸다(이슈 #1181). 대상은 누르는 순간의 화면 이슈다 — 상자가 열린 뒤 패널이 바뀌면 단추도 따라간다(이슈 #1232). 사람 글은 `textContent` 로만 넣는다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 화면 마킹 |
| `web/mark_store.js` | **쓰는 마크의 브라우저 저장**(이슈 #20568 판 1)이다. `window.wdMarkStore` 하나이고 글과 좌표는 `localStorage['wd.mark'+WD_BASE]`, 그림은 IndexedDB `watchdog-mark` 의 `pics` 에 둔다(대화 작성 줄의 `watchdog-talk` 는 만지지 않는다). 같은 출처의 문서 여럿이 한 저장을 쓰므로 값을 들고 있지 않고 부를 때마다 다시 읽는다. 저장이 막힌 문서(리포트 창의 CSP, 비공개 창)는 그 문서의 메모리로 물러난다. 모든 화면과 별도 창이 `web/mark.js` 바로 앞에 싣는다. 값의 꼴은 `plans/2026-12-21-cross-mark-20568-p1-plan.md` 「계약 2」. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 화면 마킹 |
| `web/mark_keeper.js` | **팀원이 담은 마크의 묶음**(이슈 #20442·#20568)이다. `web/mark.js` 가 `/inbox/mark` 응답의 `to` 가 `keeper` 일 때 `wdMarkKeeper.start(ctx)` 로 켜고 그 손잡이를 `mail` 로 든다. 고르기·메모 칸·그림·저장은 mark.js 의 것이고, 이 파일은 담은 뒤의 일만 한다 — 알약 「보낼 마크 N」, 띠 안에 펴는 목록, 10초 되돌리기, 저절로 보내기, 결과 알림, 메모 칸이 열린 동안의 `hold`. 누른 곳의 글에서 입력칸 값을 빼는 `excerpt` 도 여기 있다. 순수 조각 `window.wdMarkKeeperPure`(알림 고르기·띠 글·메모 칸 단추 글·발췌)는 `tests/test_mark_keeper_js.py` 가 node 로 잰다. 별도 창은 `ui.mark_float()` 가 같은 스크립트를 싣고 꼴은 `web/mark_float.css` 다. | [`console-screens.md`](console-screens.md) 「`/inbox` 인박스」 화면 마킹 |
| `screensend.py` | **화면 보내기 창의 보낼 곳 목록**(이슈 #20110)이다. `GET /screensend/dests?iid=<번호>`(`no-store`)가 열린 기술지원 이슈의 세션·지금 보는 이슈·새 이슈 중 어디로 보낼지 고르는 재료를 한 사전으로 낸다. **DB 에 행을 쓰지 않는다** — 보내기는 창이 이미 있는 두 길(`POST /issues/<번호>/sessionchat`, `POST /issues/new`)로 한다. 순수 모듈이라 레이어 경계 목록(`CORE_MODULES`)에 든다. | 「`screensend.py`」 절 |
| `recent.py` | **처리 사건 정본과 공용 도우미 — 화면은 걷혔다(#2348 판 2)**. 옛 `/recent`(이슈 #477 4항)는 만든 순 「처리된 순」으로 302 한다(`console.ABSORBED`). `_rows` 가 세는 것은 `close`, `report`(`session_event`)와 머지 완료(`merge_request.state='merged'`) 셋이다. 시작, 독촉, 되돌림, 배치는 안 센다(판단 근거는 모듈 머리말이 SOT). 공용 도우미 `merge_signal` 은 판 G 가 `today` 에서 이리로 올렸다(옛 카드·세션 묶음 도우미는 오늘 화면과 함께 걷었다, #2348 판 4). 오늘 처리 수의 순수 재료(`today_since` — 오늘 00:00, `today_counts` — 접기 전 사건 수)도 여기 있고 작업 목록의 최근 끝남 끝 줄 「오늘 처리 전부」가 읽는다(이슈 #2349 → #20145 판 2 — 옛 「지금」 오늘 끝남의 `today_done` 은 그 쪽과 함께 걷었다). | [`console-screens.md`](console-screens.md) 「처리 사건 `recent._rows`」 절 |
| `issue_report.py` | 이슈에 붙는 **결과 리포트**의 보관 몫이다(저장·읽기·묶음·판정 뽑기). 화면(열람 바·카드·업로드 라우트·요건 관문)은 `issue_report_view.py` 다 — 팀 서버가 저장 몫만 싣게 갈랐다(이슈 #2294 판 B 3.1). 메타는 DB 에, 본문은 `~/.watchdog/reports/<이슈>/<rid>.html` 에 둔다. | 없음 |
| `issue_report_view.py` | 결과 리포트의 **화면 몫**(이슈 #2294 판 B 3.1) — 열람 바·형제 안내·카드·행, 열람 헤더, 묶음 주소, 이 PC 에서만 열리는 링크 바꾸기(`with_open_links`, 이슈 #20826), 업로드 라우트(`handle_upload`)와 요건 관문(`requirement_gate`). 저장 몫은 `issue_report.<이름>` 으로 부른다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `issue_summary.py` | 이슈 상세 머리 ⋯ 안의 요약설명(이슈 #552)이다. 버튼이 `issue_summary` 표에 running 행을 열고, 데몬 스레드가 ssh localhost 로 `claude -p`(설정 `brief.model`·`brief.effort`, 공장값 sonnet 과 「effort 기본」, 격리 플래그, 입력은 stdin)를 불러 그 행을 done 이나 error 로 닫는다. 새 세션이 API 로 가는 관제소에서는 그 구동기의 `short` 를 부르고(이슈 #20643), 행에는 실제로 부른 모델을 적는다. 낡음은 내용 축(본문, 로그 해시, 리포트와 커밋 수, 결정 해시)만 보고 `updated` 는 보지 않는다. | [`console-screens.md`](console-screens.md) |
| `issue_docs.py` | 이슈 상세 본문 열의 **결과 리포트·문서 칸**(이슈 #1331)이다. 가장 새 리포트만 펴고 나머지는 접힌 한 줄이다(이슈 #2309). 그 이슈 커밋이 만진 설계·계획·시안·문서·증적을 저장소마다 git 한 번으로 모으고(sha 묶음 키 디스크 캐시), 결과 리포트 묶음(`issue_report_view.render_row`)을 함께 그린다. 링크는 커밋 SHA 고정이다. | [`console-screens.md`](console-screens.md) |
| `issue_face.py` | 이슈 상세 정보 면의 **작은 사실**(이슈 #20621 판 3) — DB 와 파일을 읽어 값만 낸다(`issues`·`next_view` 를 import 하지 않는다). `report_facts` 는 리포트 행의 「확인됨 a/n · 확인 못 한 것 u」(맨 위 리포트 파일의 앞 64KB 만 읽는 `div.sumline`)와 「내 할 일 n」, `result_line` 은 닫힌 이슈 머리 줄의 결과 한 문장, `code_state` 는 그 이슈의 코드가 어디까지 왔는지(저장소마다 줄에 설지 진단에 설지)다. | [`console-screens.md`](console-screens.md) 「이슈 상세의 코드 줄」 |
| `issue_file.py` | **첨부 파일**(이슈 #70)이다. issue_report 의 미러(메타 DB + `~/.watchdog/files/<이슈>/<fid>`)와 multipart 파서(cgi 3.13 제거 대체)로 이뤄진다.<br>다중 선택과 진행률(이슈 #477 5항): 상한은 3겹이다. `MAX_FILE_BYTES` 200MB 는 파일 하나, `MAX_UPLOAD_FILES` 20개, `MAX_UPLOAD_BYTES` 300MB 는 제출 총량이다. 파서는 경계를 오프셋으로 짚고 파트 본문만 한 번 복사해 한 요청이 본문의 약 2배를 먹는다는 실측에서 나온 값이다(이슈 #1312 — 옛 파서는 3번 복사해 3.2배였고 상한이 20MB·60MB 였다). 부분 실패는 파일별 최선 저장과 결과 화면으로 처리하고, 한 건이라도 거절되면 302 로 접지 않는다. 조용한 누락이 유일한 실패 양식이기 때문이다. 진행률은 `UPLOAD_JS` 인라인 XHR 이지만 JS 가 없으면 평범한 폼 제출로 그대로 동작한다. | `issue_file.py` 절 |
| `heic.py` | **HEIC 를 `ffmpeg` 로 JPEG 로**(이슈 #20889) 바꾼다. HEVC 디코더 꾸러미가 없어 `heif-convert` 가 못 바꾸는 PC 의 길이다. 격자 타일을 이어 온전한 크기로 내고 바로 세운다. 상세는 아래 「`heic.py`」 |
| `imgcap.py` | **첨부 그림을 줄인 사본**(이슈 #20568 판 3)이다. 세션에 그림 경로를 건네는 자리 넷이 부른다. `swap(경로들)` 이 큰 그림의 경로를 사본으로 바꾸고 원본 자리를 알리는 말을 준다. 상한은 설정 `image.cap`(공장값 1,500토큰)이고 `ffmpeg` 가 없으면 원본을 준다. 상세는 아래 「`imgcap.py`」 |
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
| `projects.py` | `/projects` 프로젝트 맥락관리(이슈 #26)다. **브리프가 프로젝트 맥락의 정본(SOT)**이다. 판본(project_rev)은 append-only 이고 diff 와 되돌리기가 있다. 목록의 이름은 「고객과 프로젝트」이고 고객 줄과 고객을 안 정한 납품 사이트가 함께 선다(이슈 #20796). 상세 편집 폼의 「고객」 칸은 바꾼 때만 적는다. | `projects.py` 절 |
| `bin/project-brief` | 브리프 CLI(`show/set/list`)다. 발사 세션이 마무리 때 `set <key> <파일>` 로 바로 반영한다. 전문을 다시 쓰고, 타임라인 덧붙이기는 금지다(이력은 판본이 남긴다). set 만 헤더 토큰을 쓴다. | 없음 |
| `project_file.py` | **프로젝트 첨부**(이슈 #240 1항)다. `issue_file` 의 project_id 축 미러다. 파서, 헤더, 크기표기, 셸 이스케이프는 import 해서 다시 쓰고, 새로 드는 것은 표 `project_file`, 라우트 `/projects/<key>/file[/<fid>[/delete|/note]]`(설명 고치기 `/note` 는 이슈 #1288), 카드뿐이다. | `project_file.py` 절 |
| `plan.py` | `/plan` 일정(이슈 #49)이다. 생애주기 큐 간트로 ○접수(created), ┈대기, ▬착수~완료를 그린다. 실적은 started_at~done_at 실측이고, 예측은 순서×크기×용량 캐스케이드를 계산하는 `forecast` 순수 함수가 주말을 빼고 낸다.<br>조작은 다섯이다. 순서 드래그(rank 재사용), 막대 손잡이로 기간(`plan_days`), 일정제외(`sched`), **마감 놓기 ○**(이슈 #141), 확대(`ui.ZOOM_JS`, CSS `--z`)다. 마감 놓기는 `date=<ISO>` 절대 계약이다. 달력 보기와 같은 절대 날짜 계약이다.<br>보기 나눔(월·주·일은 google 의 `reg.view`, 간트는 코어, 보기가 없으면 나눔 없이 간트 — #2348 판 3)이다. `view_pref`·`view_bar`·`_phone_view_js`·`render_page` 가 맡고 계약은 `render_page` 머리말이다. 나눔 단추의 기억 표식은 `remember_loc` 이 적고 주소에서 뺀다(콘솔 302). 간트 폼·링크가 돌아올 주소는 `gantt_back` 이다. | `plan.py` 절 |

#### 이슈 조정자와 이슈 정리자

| 파일 | 책임 | 상세 |
|---|---|---|
| `coord.py` | **이슈 조정자**(이슈 #841, Gas Town 의 Mayor)다.<br>이슈 조정자 칸(`coord_slot`)과 호출 `call`(글, 깨움, 새 세대)이 있다.<br>조정 하위 이슈 사건 우편과 배달(`record_event`, `deliver_all`, `poke`)이 있다. 보내기는 콘솔 프로세스만 하고, 콘솔 밖은 `/api/coord/deliver`, `/api/coord/call` 로 부탁한다.<br>멈춘 하위 이슈 감시 `check_stalled` 는 tick.py 5분 점검이 부른다. 머지됐는데 열린 채 산 세션이 없는 하위 이슈를 멈춤 사건으로 우편에 쓰고 사람에게 알린다(이슈 #883).<br>`retry_later`(이슈 #914)는 호출 결과 줄 가운데 부른 쪽이 그냥 다시 부르면 되는 일시 상태(`launch-blocked` 와 콘솔에 못 물어봄 실패)를 가른다.<br>그 밖에 `coord-launch` 1~4단계 `launch_gate`, 세대 교체 `handover`, 이슈 조정 세션 발사문 `build_prompt`, 세션 대화와 /code 가드에 얹는 「현재 이슈 조정 세션만」(`check_wake`)이 있다. | [`coordinator.md`](coordinator.md) |
| `ledger.py` | **계획 원장**(이슈 #841)이다. 조정 이슈 본문의 마커 구획(`<!-- 계획원장:시작 -->`)을 읽고 형식을 검사한다(순수 함수). 표 밖 줄, `~/`, 절대 경로, `..` 구간, 「기본」 모델은 거절하고 40행, 6,000자까지 받는다. 쓰는 쪽은 이슈 조정자 하나(`bin/issue-ledger`)이고 관제소는 고치지 않는다. | [`coordinator.md`](coordinator.md) |
| `prompts/coordinator.md` | 이슈 조정자 **역할 지시문**이다. `coord.build_prompt` 가 이슈 조정 세션 발사문 앞에 붙인다. 배포는 `bin/deploy-console` 이 `prompts/` 째 옮긴다. 배포 집합 밖이면 운영 콘솔이 이슈 조정 세션을 못 띄운다. | [`coordinator.md`](coordinator.md) |
| `steward.py` | 이슈 정리자(이슈 #914)다. 평일 09, 13, 17시 배치 세션이 담당이 빈 열린 이슈를 10건씩 보고, 위임 정책 안에서 승인, 닫기, 병합, 선행, 사람 몫을 한다.<br>세 층이다. 읽기(후보 `_candidate_rows` 한 곳, 전체 지도, sheet), 판정(`check`, 실행권 `open_lease`, 게이트 `has_work`), 적용(`act`, 요약 `digest`, `finish`, `expire`)이다. 출처 `steward` 는 `act` 가 검사를 통과시킨 뒤에만 심는다(담당 게이트 `tracker.OWNER_GATE_OPEN`). 회차 모드는 실행권을 열 때 찍는다(`steward.mode_seen`).<br>**발사는 `issues.launch_ready_now` 한 함수다.** tick 의 `batch.fill_launch_queue` 도 같은 함수를 부른다. | 없음 |
| `disposition.py` | **판 밖 위임 처분**(이슈 #1963)이다. 세션이 판 밖 발견을 묻지 않고 서버 정책 아래에서 「이어서」·「등록만」·「기록만」으로 처분하는 길의 정책 층이다. 상수(`KINDS`, 표식 `HOLD_TAG`=`위임대기`, 줄머리 `HEAD`·`ORIGIN_HEAD`·`REJECT_HEAD`·`REVERT_HEAD`, 위험 목록 `RISK_TAGS`·`RISK_WORDS_RE`), 검사 `check`(꺼짐, 발견처, 신원, 상한, 위험, 크기, 머지 큐, 같은 일 순서 — 아무것도 쓰지 않는다), 하루 상한 셈 `count_today`(출처 `dispose` 의 `[위임 처분]` 줄만), 거절 줄 `refuse`, 출처 헬퍼 `_request_src`·`_restore_src` 를 둔다. 효과는 `act`(입력 검사 → `check` → 출처 `dispose` 심기 → 효과 → 되돌림, `steward.act` 꼴)이고 서버 길은 `handle_api`(`POST /issues/<id>/dispose`, `bin/issue-dispose`)다. 「등록만」은 표식 `hold:no-launch`·`위임대기` 를 박은 새 이슈와 발견처의 세션 자체 결정(`decisions.record_self_decision`, 제목 `[판 밖 등록] <요지>`)·처리 줄을 한 요청에서 쓰고, 「이어서」는 처리 줄을 세션이 고친 뒤 직접 쓰게 둔다(그때까지 닫기 게이트 `tracker.unregistered_register_answers` 가 막는다). 띄움 막기(설계 6.3)는 세 자리다 — `issues.handle_session_launch` 가 `위임대기` 판의 세션(cli) 손 발사를 409 로 거절하고, 사람 손 발사(`issues._mark_doing` — 맡길 거리의 「맡기기」 포함)와 예약 걸기(`resvact.py`)가 `release_by_hand` 로 표식을 떼며 사람(web)이면 `[위임 되돌림]` 줄을 남기고, 이슈 정리자 후보(`steward._candidate_rows`)가 그 표식을 건너뛴다. 표식 글자는 `tracker.DISPOSE_HOLD_TAG` 에 있다(`tracker.triage_chip` 이 담당 빈 위임대기 판을 판정 차례로 세운다). API 구동기의 상자가 만드는 새 이슈(`issue-new` 와 「등록만」, 이슈 #20643)는 `box_*` 가 맡는다 — `위임대기` 없이 `hold:no-launch` 와 구동기 표식을 만들 때 달아 아침 풀기에도 안 풀린다. 주 1회 표본 대조(`sample`·`run_sample`, 잡 `dispose-sample` 월 10:10)가 지난 7일 효과 줄에서 `dispose.sample_k` 건을 골라 `위임 처분 표본 대조 — <요지>` 결정(기본값 「맞았다」)을 단다 — 「등록만」·「자가 승인」은 그 새 이슈에(닫힘·`doing`·산 세션·`wait:decision` 은 뺀다), 「기록만」·「이어서」는 감사 이슈(`audit_issue`, 태그 `위임감사`, 담당 `me`)에. 글은 `tracker.REGISTER_ASK_RE` 에 걸리지 않게 접고(`_defang`), 일치율(`sample_score`)은 사람 답만 세어 저녁 알림에 싣는다. 저녁 알림 「세션이 정한 것」(`digest`·`run_digest`, 잡 `dispose-digest` 18:30, 이슈 #20794)이 종류별 수와 정한 것 한 줄씩(20줄까지)을 싣고 보낸 경우에만 `[위임 보고]` 줄을 찍는다. 아침 「위임대기 풀기」(`run_release`, 잡 `dispose-release` 09:10)가 전날까지 보고한 이슈의 표식을 떼고(`release`), `위임발사` 표식이 있고 묻지 않고 정한 결정이 만든 이슈는 승인 대기열의 동시 상한 안에서 띄운다(`_launch_marked`). 켜고 끔과 상한은 `/settings` 「위임 처분」(`dispose.*`)이다. 이슈 조정자 갈래(판 3)도 여기 있다 — `check` 는 이슈 조정자 칸의 세션이 조정 이슈에 「등록만」·「기록만」을 쓰면 신원을 통과시키고 「이어서」는 신원으로 거절한다. 자가 승인은 `approve`·`plan_approved`·`handle_approve_api`(`POST /issues/<id>/approve`, `bin/coord-approve`)다. `issues`·`coord` 는 함수 안에서만 import 한다. | 없음 |
| `hold_review.py` | 보류 재고(이슈 #1325)다. 배치 잡 `hold-review`(월요일 08:20, command)가 보류인 채 28일 넘게 손대지 않은 이슈마다 `[결정 필요] 보류 재고`(닫기 · 다시 열기 · 현 상태 유지, 기본값 없음)를 달고 알림을 한 통으로 묶는다. 답은 배치 tick 편승(`apply_answers`)이 옮긴다. 닫기는 절단, 다시 열기는 회차가 있었으면 진행, 없으면 열림이다. 답한 뒤 사람이 이슈를 손댔으면(`updated > answered_at`) 옛 답을 적용하지 않는다. `hold_review.py --dry-run` 은 물을 이슈만 찍는다. 판 장부에 기다림 판이 있는 보류는 묻지 않는다 — 때가 되면 배치 잡 `pan-wake`(「판 깨우기」, command, `batch.wake_waiting_pans`)가 같은 이슈를 다시 띄운다(이슈 #1779 D3, 깨우는 때는 이슈 #20485 3-2 로 10분 tick 이 됐다). 그 잡은 때(날짜·시각)가 지금 이하인 기다림 판을 (이슈, 판, 날짜)마다 한 번 깨우고(`[판 깨움] 판 k 날짜 — <outcome>`), 사람이 보류한 이슈는 깨우지 않는다(이슈 #20018 앞의 코드가 세운 기다림 보류 `pan_ledger.wait_hold_is_ours` 만 진행으로 풀고 깨운다). | 없음 |
| `stalesweep.py` | **묵은 이슈 주 1회 정리 카드**(이슈 #20259)다. 배치 잡 `stale-sweep`(월요일 10:40, command)이 한 번도 안 띄운 채 7일 넘게 `updated`·로그가 멈춘 열린 이슈(요건·아이디어·보류·고정·보관·다시 챙길 날·예약·열린 결정·미완 선행·카드와 감사 이슈 제외, 팀 이슈는 내 담당만)를 오래된 순으로 결정 「묵은 이슈 정리」 한 장(기본값 없음)에 싣는다. 카드는 태그 `묵은정리` 의 열린 이슈(담당 `me`, 띄우지 않는다)에 달고 답 없는 지난 카드는 거둔다. 본문은 머리에 지난 7일 세션이 연 이슈 셈 한 줄(`week_line`, 하위 갈래는 그릴 때 `why_auto` 로 — 등록만·일하던 이슈에서·이슈 조정자·배치·이슈 정리자·부모 따라·손으로 옮김, 카드·감사 이슈는 빼고 센다)을 두고 「세션이 연 이슈」(`tracker.is_auto`) 묶음을 먼저, 「내 목록」 묶음을 다음에 싣는다(세션이 연 쪽 줄 끝은 출처 대신 갈래의 까닭). 두 묶음이 다 있을 때만 보기 「세션이 연 이슈만 닫는다」가 맨 앞에 선다(설계 덧붙임 `specs/2026-12-11-issue-origin-split-design.md` 5절). 답은 배치 tick 편승(`apply_answers`)이 옮긴다 — 고른 보기는 번호가 아니라 글로 읽는다(옛 두 보기 카드도 그대로). 「목록 전부」는 목록 전부, 「세션이 연 이슈만」은 본문의 그 묶음 번호 가운데 지금도 세션이 연 쪽인 것(그새 사람이 옮긴 것은 건너뛴다), 선택지 밖 글은 그 안의 `#<번호>` 가운데 목록 번호만(`#` 없는 숫자는 안 읽는다), 지금도 대상이고 카드 뒤 `updated` 가 안 오른 것만 절단으로 닫는다. `[묵은 정리 적용] <이슈>.<seq>` 줄이 멱등 표지고, 카드 한 장의 닫기와 이 줄은 한 번에 커밋한다. `batch.hold_undecided_issues` 는 카드 이슈를 막지 않는다. | 없음 |
| `tmpsweep.py` | **임시 폴더 주기 정리와 전체 시험 앞의 자리 막이**(이슈 #20354)다. 배치 잡 `tmp-sweep`(매시 :10, command, 꺼진 채 심는다)이 `/tmp` 바로 아래에서 오래 안 바뀐 것을 지운다 — pytest 자리 3시간, 나머지 3일, 사용률 80% 를 넘으면 나머지도 하루(설정 `tmpsweep.*`). 산 소켓·프로세스가 가리키는 자리·남의 소유·바깥 저장소의 워크트리·마운트·컨테이너가 묶은 자리·보호 이름은 늘 빼고, 그 목록을 하나라도 못 뜨면 그 회차는 멈춘다(모듈 머리말이 정본). 지운 목록은 `~/.watchdog/tmp-sweep.jsonl` 에 남고 `python3 tmpsweep.py --last` 로 본다. `room_for_full` 은 머지 워커와 main 점검이 전체 시험 앞에서 부른다. |
| `prompts/steward.md` | 이슈 정리자 **역할 지시문**이다. 배치 잡 `issue-steward` 의 발사문이 배포본 경로(`{wd_dir}/prompts/steward.md`)에서 읽으라고 한다. 배포는 `bin/deploy-console` 이 `prompts/` 째 옮긴다. | 없음 |
| `bin/issue-ledger` | 원장 쓰기 CLI(이슈 #841)이고 이슈 조정자가 부른다. `bin/issue-ledger <이슈> --file <원장.md>` → `POST /issues/<id>/ledger`. 표를 **통째로** 받아 구획을 갈아 끼운다. 조정 이슈가 아니거나 형식이 어긋나면 400(행 번호와 사유), 마커 짝이 깨진 본문은 409 다. | [`coordinator.md`](coordinator.md) |
| `bin/coord-launch` | 조정 하위 이슈 발사 CLI(이슈 #841)다. `bin/coord-launch <하위 이슈>` → `POST /api/coord/launch?frag=`. 판정 일곱 단계는 관제소가 한다. 하위 이슈 상태와 부모, 부모 원장의 「대기」 행, 모델 칸과 합격선, 의존, **산 세션 가드**, 발사, 로그 기록이다. 현재 이슈 조정 세션이나 사람(세션 밖 터미널)만 부른다. 종료 코드는 0 발사, 1 거절, 2 못 물어봄이다. | [`coordinator.md`](coordinator.md) |
| `bin/coord-handover` | 이슈 조정자 세대 교체 CLI(이슈 #841)다. `bin/coord-handover [--model m] [--effort e]` → `POST /api/coord/handover`. 교체 직후거나 원장이 낡았으면 409, 발사가 실패하면 502 다(칸은 그대로). | [`coordinator.md`](coordinator.md) |
| `bin/relay-guard` | handoff-relay 의 인계 허가와 잠금 CLI(이슈 #841)다. `bin/relay-guard permit <옛 bg> [--ledger <조수 이슈>]`, `lease <옛 bg> <새 bg>` → `POST /api/guard/relay`. `--ledger` 허가 답에는 새 세대의 발사문과 폴더가 실린다(이슈 #20111). `mine <id8>`(그 세션에 붙은 이슈)과 `heir <N>`(관제소가 다음 세션까지 띄운다)은 API 세션의 상자 안에서 `handoff-relay` 가 부른다(이슈 #20643). 종료 코드는 0 허가, 1 거절, 2 못 물어봄이다. relay 는 0 이 아니면 아무것도 안 띄운다(rc 4). 띄운 뒤의 기록(`relay <N> …`)이 못 닿으면 남겨 두고 3 이며, `relay-guard late` 가 다시 보낸다(`relaylate.py`). | [`coordinator.md`](coordinator.md) |
| `relaylate.py` | **관제소에 못 적은 이어달리기 기록**(이슈 #20676)이다. handoff-relay 가 새 세대를 띄웠는데 콘솔이 다시 뜨는 중이거나 다리가 끊겨 기록을 못 적으면 `run/relay-late/` 에 남긴다. 다음 훅(`code-inbox-gate.sh`), 관제소 명령(`config.cli_request`), 다리가 다시 이어질 때의 부탁의 자식(`errand.serve`, 일을 받기 앞)이 오래된 것부터 다시 보낸다. 관제소는 같은 기록을 두 번 받아도 한 번 적는다. 사흘이 넘었거나 거절된 것은 `~/.local/state/watchdog/relay.log` 에 한 줄 남기고 버린다. 그동안 옛 세대의 이슈는 허가 때 새 세대를 비워 연 인계 잠금이 막는다. | [`deploy.md`](deploy.md) 「부탁 켜고 끄기」 |
| `bin/steward` | 이슈 정리자 CLI(이슈 #914)다. `sheet`, `launch`, `close`, `merge`, `dep`, `defer`, `human`, `size`, `done` → `POST /api/steward/<행동>`(urlencode 폼, 응답 JSON). 정책 검사는 관제소가 한다. 종료 코드는 0 받아들임, 1 거절, 2 사용법, 3 이다. 3 은 못 닿음, 오류 응답, JSON 아님이고, 반영됐을 수 있으니 sheet 로 확인한다. 병합 본문은 콘솔의 64KB 폼 상한을 따른다. urlencode 한 한글로 7,000자쯤이고, 넘으면 413 으로 거절되어 종료 코드 1 이며 아무것도 적용되지 않는다. | 없음 |

#### 세션이 부르는 이슈 CLI

세션이 관제소 이슈를 읽고 쓰는 CLI 다. 사용법 줄이 긴 둘(`bin/issue-new`, `bin/issue-followup`)은 표 아래 코드 블록에
원문 그대로 옮겼다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `bin/issue` | **이슈 필드 CLI**(이슈 #189 6항)다. `show <이슈>`(JSON 한 건), `list [--state open] [--json]`, `set <이슈> --title/--body(-file)/--tags/--prio/--due/--promised/--state/--maint/--support-url/--size/--owner/--dep` 가 있다. set 은 준 필드만 부분 갱신한다. 화면 편집폼 없이 제목 하나를 고치는 길이다. `--owner claude`(이슈 #703)는 web 이 아니면 접히거나, 이미 판정된 행이면 무시된다. 서버는 `GET/POST /api/issues[/<id>]`(헤더 토큰, JSON, `issues.handle_api_*`)다. `promote <이슈> --yes`(이슈 #2294 판 C 3.6)는 개인 이슈를 팀 이슈로 올린다 — 이슈 상세 카드와 같은 `POST /issues/<id>/promote`(폼 토큰 + `confirm=1`)를 부르고 올리기는 콘솔 프로세스가 한다. `--yes` 가 없으면 요청 없이 거절하고, 세션 셸(출처 헤더에 세션이 실린다)이면 콘솔이 거절한다.<br>이슈와 프로젝트 조회는 이 CLI 와 `bin/project-brief` 가 정본이다. 화면 HTML 을 `curl` 로 긁지 마라. 긁기는 화면 markup 이 바뀌면 에러 없이 틀린 답을 낸다(근거와 예외는 [`console-screens.md`](console-screens.md) 「콘솔을 읽는 길」 절). | `bin/issue` 절 |
| `bin/issue-new` | **이슈 생성 CLI**(이슈 #164)다. 무인 세션이 부모 없는 이슈를 여는 길이다. size 는 필수이고(이슈 #703), owner claude 는 web 이 아니면 제안으로 접힌다. `--now`(이슈 #768)는 S 만 되고, 등록(`POST /issues/new`) 뒤 발사(`POST /issues/<번호>/spawn`)한다. `--parent N`(이슈 #841)은 N 밑에 만든다(부모가 없거나 닫혔으면 400). 이슈 조정자가 조정 하위 이슈를 달 때 쓰고 `--now` 와는 같이 못 쓴다. 하위 이슈는 `coord-launch` 로만 뜬다. 요건 줄(이슈 #1556): `--req <요건 번호|none|new>` 는 새 이슈를 달 요건을 정하고 (`new` 면 새 이슈가 요건이 된다), `--requester`·`--recipient` 는 요청자와 받는 사람이다. 이슈에 묶인 세션이 연 이슈는 그 이슈의 요건에 자동으로 달리고, 어느 이슈에도 묶이지 않은 세션은 `--req` 없이는 열린 요건 목록과 함께 거절당한다. `--now` 와 `--req new` 는 같이 못 쓴다. `--repo <키>`(이슈 #1709)는 태그 `repo:<키>` 를 `--tags` 에 합쳐 달아 발사 자리와 push 깨움이 그 저장소를 따르게 한다. 등록부가 있는 머신은 모르는 키를 등록 전에 거절한다. `--repo` 를 안 주면 서버가 부모 이슈, 그다음 세션이 묶인 이슈의 `repo:` 태그를 잇는다(이슈 #2005, `repos.resolve_new_repo`). 그래도 못 정하고 저장소가 둘 이상 등록돼 있으면 세션의 등록은 저장소 키 목록과 함께 거절당한다. 사람 터미널과 묶이지 않은 배치 세션은 묻지 않는다. | `bin/issue-new` 절 |
| `bin/issue-req` | **요건 조작 CLI**(이슈 #1556)다. `promote <이슈>`(요건으로 올리고 후손과 그 세션이 만든 이슈를 단다), `attach <이슈> <요건>`, `detach <이슈>`, `set <요건> [--requester] [--recipient]`(`-` 는 비우기), `list` 를 `POST /issues/<번호>/req` 와 `GET /api/issues` 로 부른다. 화면 폼과 같은 `requirement.py` 함수를 탄다. | `requirement.py` 행 |
| `bin/talk-to-issue` | **대화를 이슈로 바꾸는 CLI**(이슈 #20544)다. `bin/talk-to-issue <대화번호> "<제목>" [--body-file <파일>]` 이 `POST /talk/<번호>/promote` 로 같은 번호의 대화를 이슈로 바꾼다(제목은 이슈 목록에 설 이름, 본문은 새로 쓴다 — 대화 글을 옮기면 팀으로 올리기가 거절된다). 이미 이슈가 된 대화면 제목과 본문만 고치고 여러 번 불러도 된다. 그 대화의 세션이 불렀으면 응답 글이 곧 안내라 관제소가 따로 알리지 않는다(`plainchat.to_issue(told=True)`). 토큰·주소는 `issue-promote-ask` 와 같은 관례다. | `plainchat.py` 의 `to_issue` |
| `bin/req-digest` | **요건 묶어 읽기 CLI**(이슈 #1556)다. `bin/req-digest <요건 번호>` 가 `GET /api/issues/<번호>/req-digest` 를 읽어, 요건에 달린 이슈를 만든 순서대로 제목, 상태, 최신 리포트 판정 한 줄, 사람이 답한 결정을 평문 한 장으로 낸다. 요건이 아닌 번호를 주면 실패하고 달린 요건을 알려 준다. | `requirement.py` 행 |
| `bin/req-check` | **받는 사람 점검 입력·기록 CLI**(이슈 #1556, 합격선 전으로 #1975)다. 점검은 합격선을 제안하기 전에 받는다. `prepare <이슈> --out <새 폴더> [--plan] [--manual] [--captions] [--frames] [--demo-url] [--changes]` 가 `GET /api/issues/<번호>/req-context` 로 요건 한 줄·받는 사람·브리프·앞서 답한 물음을 읽어 `<폴더>/input/`(`request.json`, 결과물 사본 — `--plan` 은 받는 사람 쪽에서 본 이 판 계획 `plan.md` —, 앞서 답한 물음이 있으면 `answered.txt`, 끝으로 `files.txt`)을 만들고, 에이전트 `watchdog:recipient-checker` 에 넘길 글(입력 폴더와 결과 파일 `<폴더>/recipient-check.json`)을 찍는다. 받는 사람이 비었거나 계획·매뉴얼·대본·캡처가 하나도 없으면 멈추고, 서버가 `check_rounds`·`scoped`·`answered` 칸을 모르면 서버를 올리라며 멈춘다. 회차 상한에 닿았으면 입력을 만들지 않고 점검 없이 올리는 `issue-report … --commit` 명령을 찍는다. stderr 끝 줄의 처리 규칙(`feature_rule`)은 점검 출신 → 합격선 승인 뒤 → 마지막 회차 → 그 밖 네 갈래이고, 기능 물음을 합격선 승인 결정의 갈림길로 싣는 것은 그 밖(합격선 전 첫 점검)뿐이다. 일한 세션의 판정과 증거를 받는 인자는 없다. `record <이슈> <결과 파일>` 은 `POST /issues/<번호>/req-check` 로 보내 관제소가 형식을 보고 이슈 첨부(`recipient-check.json`, 설명 「받는 사람 점검 · 합격선 전/뒤」)와 요건 로그 한 줄을 남기게 하고, 그 응답 줄을 찍는다 — 리포트 묶음에 복사하지 않는다. `validate <파일>` 은 손으로 형식만 볼 때 `requirement.check_result` 를 돌려 종료코드로 낸다. `base <이슈>` 는 같은 맥락의 `last_commit`(비교본 기준 커밋, 첫 회차면 빈 줄)만 찍는다 — 세션이 토큰 파일을 직접 읽어 API 를 치지 않게. | `requirement.py` 행 |
| `bin/field-start` | **기술지원 시작 CLI**(이슈 #2022)다. `watchdog field-start <사이트> [--repo <키>] [--date YYYY-MM-DD] [--json]` 은 `POST /api/field/start` 를 한 번 보낸다(`config.cli_request`, 출처 헤더 동봉, 시한 90초). 출력은 `launched #N <URL> · 세션 <bg> · 살려 둠 켬` 또는 `existing #N <URL> · 세션 <bg> 이 살아 있다 — 새로 띄우지 않았다` 한 줄이고, 거절·실패는 사유(이슈를 만들었으면 번호)를 stderr 에 내고 1, 인자 오류는 2 다. | `bin/field-start` 머리말 |
| `bin/secretary-start` | **조수 시작 CLI**(이슈 #20111)다. `watchdog secretary-start [--json]` 은 `POST /api/secretary/start` 를 한 번 보낸다. 출력 줄과 종료 코드는 `bin/field-start` 와 같은 꼴이다. | `bin/secretary-start` 머리말 |
| `bin/connect` | **내 도구 이어 붙이기 CLI**(이슈 #20434 판 4)다. `watchdog connect <도구 폴더> [--json]` 은 폴더를 절대경로로 바꿔 `POST /api/connect/start` 를 한 번 보낸다(`config.cli_request`, 출처 헤더 동봉, 시한 90초). 출력은 `launched #N <URL> · 세션 <bg>` 또는 `existing #N <URL> · 세션 <bg> 이 살아 있다 — 새로 띄우지 않았다` 한 줄이고 종료 코드는 `bin/field-start` 와 같은 꼴이다. | `bin/connect` 머리말 |
| `bin/mylink` | **내 링크 CLI**(이슈 #20434 판 4)다. `watchdog mylink add <이름> <주소> [--no-via]` 는 설정 화면 「더하기」와 같은 `POST /settings/links/add` 를 부른다(새 라우트 없음, 폼 토큰은 CLI 토큰). 이 PC 안의 주소는 기본이 「폰에서도 열기」(`via=1`)이고 `--no-via` 가 「적은 주소 그대로 열기」다. 거절 응답의 `errors`(칸마다 까닭)·`say`(카드 위 한 줄) 칸을 읽어 칸마다 한 줄 stderr 에 찍고 1 로 끝난다 — 두 칸은 `mylinks_view._reply` 가 있을 때만 싣는다. `list` 는 트래커 DB 를 읽기 전용으로 열어 이름·주소를 찍는다. | `bin/mylink` 머리말 |
| `bin/briefing` | **일일 브리핑 세 단의 CLI**(이슈 #20676)다. `watchdog briefing <collect|note|publish> <개시|마감>` 은 `POST /briefing/run/<단>`(google 플러그인 `gscreens.briefing_run`)을 부르고, 콘솔은 `briefing.py` 를 자식으로 돌려 `{rc, out, err}` 를 돌려준다. 수집이 저장소 git 과 휴일 가드로 수십 초 걸려 콘솔 프로세스에 싣지 않는다. 받는 것은 그 세 이름과 슬롯 둘뿐이고, 폼에서 온 글은 `note` 의 표준 입력으로만 간다. 종료코드는 `briefing.py` 그대로다(0, 접는 날 3, 오류 1). DB 를 열지 않는다. | `bin/briefing` 머리말 |
| `bin/secretary-ledger` | **조수 원장 쓰기 CLI**(이슈 #20111)다. `bin/secretary-ledger <이슈> --file <원장.md>` → `POST /issues/<id>/secretary-ledger`(`issues.handle_secretary_ledger_api`). 표를 통째로 받아 구획을 갈아 끼우고 `[조수 원장] 갱신 — 열린 일 k개` 로그를 남긴다. 같은 표를 다시 보내도 남긴다(그 시각이 원장이 최신인지 재는 근거다). 조수 이슈가 아니거나 형식이 어긋나면 400(파일 줄 번호와 사유), 닫힌 이슈와 마커 짝이 깨진 본문은 409 다. `--day` 는 하루를 접는다(「끝」 행을 세어 `[조수 하루]` 를 남기고 지운다). | 없음 |
| `bin/issue-launch` | **이슈 발사 CLI**(이슈 #1284)다. `bin/issue-launch <이슈> [--model M] [--effort E] [--force] [--decision <이슈>.<순번> [--reading "<읽은 뜻>"]] [--no-skip-perms] [--no-notify] [--dry-run]` 은 화면 「발사」와 같은 `POST /issues/<id>/session` 을 한 번 보낸다. 크기와 상관없이 이미 있는 이슈를 띄운다. 권한 생략·알림은 발사 카드 초기 체크처럼 켜서 싣고, 모델·effort 를 안 주면 `/settings` 의 `launch.*` 가 정한다. 「판 짜기가 안 됐다」 카드만 돌아오면 `pf_force=1` 로 한 번 더 보낸다. 그 밖의 경고는 종료코드 3 으로 멈추고 `--force` 를 안내하고, 산 세션 가드 같은 거절은 1 이다. API 자리가 없어 줄에 서면 0 과 `queued #<번호> …` 다(이슈 #20731). 카드 제목은 `config.PREFLIGHT_ADVICE`·`PREFLIGHT_UNREACHABLE` 한 자리에서 화면과 같이 온다. `issue-new` 는 `--now` 없이 등록하면 stderr 에 이 명령을 안내한다. | `bin/issue-launch` 머리말 |
| `bin/issue-followup` | 잔여 작업 후속 이슈 등록 CLI(이슈 #30)다. `/issues/<id>/handoff` 로 보낸다. parent_id 사슬을 잇고 태그와 프로젝트를 승계한다. **이슈에 합격선 구획(`bin/issue-scope`)이 있으면 기본이 이어붙이기로 뒤집힌다**(이슈 #487). 그때 새 번호는 `--outside`(합격선 밖 별건 — `판밖` 표식이 붙어 부모 트랙에서 빠진다, 이슈 #1799) 또는 `--replace`(이 이슈를 새 번호로 갈아탐 — 재해석 재등록, 표식 없이 부모의 다음 판이 된다)로 딴다. `--owner`, `--dep`(이슈 #703)은 새 이슈가 생겼을 때만 적용된다(이어붙이기 갈래는 부모를 안 건드린다). `--wait-until [<날짜>] --cond "<조건>" --pan <판>`(이슈 #1779 D3)은 그 판을 기다림으로 두고(날짜 없이 쓰면 28일 뒤), 남은 판이 모두 기다림이면 사건 `resv_on` 을 남기고 부른 세션의 정지를 예약한다. 판 장부가 없는 이슈면 `--pan` 을 빼고 쓰고, 날짜는 이슈 행에 적힌다(팀 이슈는 409). 이슈 상태는 안 바꾼다(닫힌 이슈만 진행으로 다시 연다). 그날 배치 잡 「판 깨우기」가 같은 이슈를 다시 띄운다. | `bin/issue-followup` 절 |
| `bin/issue-scope` | **이번 판 합격선 기록 CLI**(이슈 #487)다. 착수 세션이 사용자 승인 직후 한 번 부른다. `bin/issue-scope <이슈> "<합격선>" [--out "<밖 경계>"] [--run "<고객 실행 조건>"] [--avoid "<피하고 싶은 방식>"]`(두 칸은 고객 문서·고객 샘플·설계 판, 이슈 #1477 — `- 고객 실행 조건:`·`- 피하고 싶은 방식:` 줄로 구획에 실린다) → `POST /issues/<id>/scope`. 본문의 마커 구획(`<!-- 합격선:시작 -->`…)을 넣거나 교체하고 마커 밖 본문은 안 건드린다. 이 구획의 유무가 `issue-followup` 의 갈림길이다. 구획이 없으면 거동이 한 줄도 안 바뀐다(안전 하락). `--out` 이 없으면 서버가 경고만 내고 등록한다. | `bin/issue-followup` 절 |
| `bin/issue-split` | **새 분할 거절 CLI**(이슈 #1779 D10, 옛 판 사슬 등록은 이슈 #1016)다. 트랙 하나는 이슈 하나라 판을 새 이슈로 쪼개지 않는다. `bin/issue-split <이슈> [옛 인자 …]` 는 분할 실행 요청(`POST /issues/<id>/split` confirm=1) 하나만 보내고 서버 `handle_split` 의 거절 화면 글(「분할을 실행할 수 없다」)을 찍은 뒤 1 로 끝난다. 구획 쓰기와 머지 큐 조회는 하지 않고, 옛 인자(`--file`·`--plan`·`--dry-run`)는 읽지 않고 받아 넘긴다. 갈 길은 거절 글에 있다 — 장부 등록은 `bin/issue-milestone`, 판 상태는 `bin/issue-pan`. 이미 도는 옛 사슬은 옛 장치로 끝까지 간다. | `specs/2026-11-15-one-line-track-design.md` |
| `bin/issue-milestone` | 이정표 once 세션의 산출물 부착 CLI(이슈 #107 5항)다. `--file <md>` 로 본문 마커 구획을 교체하고 「판 짜기 완료」 폰 알림을 보낸다. 판 장부를 다시 등록하면 새 글에 상태 줄이 없는 판은 옛 장부의 같은 판 상태 줄을 옮긴다(이슈 #1779). 판이 여럿이어도 분할을 권하지 않는다 — 같은 이슈에서 판마다 머지로 잇는다. | 없음 |
| `bin/issue-dispose` | **판 밖 위임 처분 CLI**(이슈 #1963)다. `bin/issue-dispose <발견처> <이어서|등록만|기록만> "<요지·제목>" --why "<근거>" [--size <S|M|L>] [--body-file <본문.md>] [--dep] [--covered <번호>] [--for <이슈>.<번호>] [--repo <키>]` → `POST /issues/<id>/dispose`(urlencoded 본문). 「등록만」은 `--size`·`--body-file` 이 필수이고 「이어서」는 크기가 없으면 S 다. 「등록만」의 새 이슈는 발견처의 `repo:` 태그를 잇고 `--repo` 가 그보다 이긴다(이슈 #2005). 둘 다 없고 저장소가 둘 이상이면 서버가 400 으로 거절한다(종료 코드 1). 정책 검사와 효과는 서버(`disposition.act`) 몫이다. 종료 코드는 0(처분함)·3(서버 거절 409 — 거절 글을 표준 출력에 찍는다, 세션은 결정으로 묻는다)·1(그 밖)이다. 응답 글은 세션 자체 결정의 주소를 `결정 <발견처>.<번호>` 꼴로 담는다. | `disposition.py` 행 |
| `bin/coord-approve` | **이슈 조정자 자가 승인 CLI**(이슈 #1963 판 3)다. `bin/coord-approve <조정 이슈> <안k> "<조정 하위 이슈 제목>" --size <S|M> --body-file <설명.md> --why "<합격선 안인 까닭>" [--dep <번호들>]` → `POST /issues/<id>/approve`(urlencoded 본문). 현재 이슈 조정자만 부른다. 검사와 효과는 서버(`disposition.approve`) 몫이다 — 꺼짐, 신원(이슈 조정자 칸의 `bg_id`), 발견처(열린 조정 이슈), 계획 승인(가장 최근 「계획 승인」 결정에 사람이 1번으로 답함, `plan_approved`), 상한, 위험(조정 이슈 태그와 하위 이슈 글), 크기(S·M — L 은 「크기」로 거절) 순서다. 통과하면 조정 이슈 밑에 표식 `hold:no-launch`·`위임대기` 를 박은 하위 이슈를 만들고 자체 결정 `새 하위 이슈 <안k> 승인` 과 `[위임 처분] 자가 승인 <안k> → #<새 번호> 「<제목>」` 줄을 남긴다. 원장은 고치지 않는다 — 응답이 원장과 `issue-scope` 를 쓰라고 알려 준다. 종료 코드는 0(만듦)·3(서버 거절 409 — 결정으로 묻는다)·1(그 밖)이다. | `disposition.py` 행 |
| `bin/issue-pan` | **판 상태 바꾸기 CLI**(이슈 #1779)다. `bin/issue-pan <이슈> <판> <상태 값…>`(값은 나머지 인자를 공백으로 이은 것: `진행`·`기다림 YYYY-MM-DD — 조건`·`끝남 <sha>`·`안 함 <이슈>.<순번>`·`없음`) → `POST /issues/<id>/pan?k=<판>`(raw 본문). 판 장부의 그 판 `상태:` 줄 한 줄만 바꾼다. 근거 대조는 서버(`pan_ledger.apply`) 몫이고 거절은 409 평문이다. | `pan_ledger.py` 행 |
| `bin/issue-merge` | 병합 등록 CLI(이슈 #70)이고 병합 once 세션이 부른다. `bin/issue-merge <id1,id2,…> "<제목>" --body-file <f>` → `/issues/merge`. 서버가 등록, 원본 완료, 롤백 박제를 한 번에 한다. 세션이 원본을 따로 닫으면 안 된다. | 없음 |
| `bin/issue-report` | 리포트 업로드 CLI 이고 세션이 부른다. `bin/issue-report <이슈> <파일> [제목] [--plain "<사유>"]` → URL 한 줄. **diff-report 산출물만 받는다**(generator 마커 게이트, 이슈 #238). diff 없는 작업도 `--proof` 로 정상 경로를 타고, 손글씨만 `--plain` 이다(사유가 제목에 박힌다). 요건에 속한 이슈(이슈 #1556)의 리포트는 서버 관문을 셋 중 하나로 지나야 올라간다(이슈 #1975): 그 이슈에 `req-check record` 점검 기록이 있고 `--commit <sha>`(이 회차 결과물의 커밋, 다음 비교본의 기준)를 주거나, 배포 전에 뜬 세션의 옛 절차대로 `--assets <폴더>` 뿌리의 `recipient-check.json` 과 `--commit <sha>` 를 함께 싣거나, `--no-visible-change "<이유>"` 를 준다(이유는 이슈 로그 `[점검 생략]` 한 줄). 점검이 없으면 거절문이 `req-check record` 를 먼저 안내한다. `--commit` 은 CLI 가 올리기 전에 저장소(`--repo`, 안 주면 지금 자리·`--assets`·EdgeSquare 메인 체크아웃)에서 찾아 40자로 풀고, 없으면 고칠 명령을 찍고 거절한다(이슈 #1822 — 없는 sha 가 다음 회차 `req-check base` 를 깨뜨렸다). | 없음 |
| `bin/issue-close` | 이슈 닫기 CLI 이고 세션이 마지막에 부른다. `bin/issue-close <이슈> ["요약"] --end <완료\|절단\|인계> [--keep-session]`. 완료 전이(종료 유형 필수, 이슈 #703, 빠뜨리면 유예 없이 409), 결정 로그, **자기 세션 정리 예약**(120초 뒤)을 한다. | `bin/issue-close` 절 |
| `bin/issue-commit` | 커밋 등록 CLI(이슈 #139)이고 큐를 안 타는 커밋용이다. `bin/issue-commit <이슈> [<git log 리비전 인자>…] [--repo <경로>] [--branch <이름>]` → `POST /issues/<id>/commits`. 리비전 인자 기본값은 `-1 HEAD` 다. | `bin/issue-commit` 절 |
| `bin/issue-log` | 결정 로그 CLI(이슈 #107 3항)다. 세션이 `[기본값 적용]`, `[결정 필요]` 를 남기는 길이다. `bin/issue-log <이슈> "<한 줄>"` → 기존 POST /issues/<id>/log. | 없음 |
| `bin/issue-ask` | **결정 하나를 칸마다 받아 올리는** CLI(이슈 #2373)다. `--title`·`--goal`(이 이슈가 하려는 것 한 문장 — 안 주면 `/api/decisions` 로 앞 결정의 목적 줄을 물려받고, 없으면 거절, 이슈 #2416)·`--bg`(배경 줄, 여러 번)·`--see "<라벨> => <주소|파일 절대경로>"`(볼 것 링크, 여러 번 — 절대경로는 `bin/esq-view` 의 `resolve` 로 관제소 `/code` 주소로 바꾼다)·`--opt "<보기> => <결과>"`(여러 번)·`--pick`·`--why`·`--wait`·`--kind`(되돌릴 수 있는 물음의 종류, `settle.KINDS`. 주면 `POST /issues/<id>/settle` 로 보내고, 첫 줄이 「정했다」면 이어 가고 「물었다」면 답을 기다린다. `--register` 는 `outside` 로 저절로 올라가고, `--wait`·`--short`·`--approve`·`--register` 와는 함께 못 쓴다. 이슈 #20794)·`--note`(사람에게 알릴 말, 여러 번)와 판 밖 등록의 `--register --size --spots --impact --basis --evidence` 를 받아 `decisions.compose_decision` 이 정해진 한 줄로 조립한다. 올리기 전에 그 줄을 화면과 같은 파서(`parse_decision`·`decision_model`·`bg_lines`)로 되읽어 입력 배열과 같은지 대조하고, 다르면 올리지 않고 어느 칸을 어떻게 고칠지 힌트를 찍는다(종료코드 1). 제목·목적·보기(`--wait` 면 이유도)의 이슈 안 이름(①~⑳·`묶음 N`·`판 N`·`머지 큐 N`·`덧붙임 N`, 세는 말이 뒤따르면 수로 본다)과, 볼 것을 말하는데 링크가 없는 결정도 거절한다(이슈 #2416). 저장 꼴은 `issue-log` 와 같은 한 줄이라 알림·닫기 게이트·이월은 그대로다. `--note` 줄은 결정보다 먼저 올라가 카드의 「세션이 함께 남긴 글」(`decisions.CTX_SOURCES`)에 선다. `--note` 가 있으면 그 전에 `POST /issues/<id>/log/check` 로 결정이 거절될지 묻고, 거절이면 아무것도 남기지 않는다(그 길이 없는 옛 콘솔의 404 는 그냥 올린다, 이슈 #20059). 짧은 되묻기는 `--short "<물음>"` 한 줄이다(이슈 #20153, `decisions.compose_short`) — 배경·보기·목적이 없어도 되고, 기본값 메모 `없음 — 짧은 물음`(`decisions.SHORT_NOTE`)이 표지라 저장 칸이 늘지 않으며 자동 확정되지 않는다. 검사(`lint_decision`)도 그 표지를 보고 가벼운 잣대(`_lint_short`)로 간다. 판 밖 등록과 보기를 준 경계 결정은 이 꼴을 못 쓴다. 묶음 결정은 이 길 밖이다(`issue-log`). | 없음 `--see "보낼 글 => /issues/12#보낼 글"` 은 이슈 본문의 그 절을 가리키고, `#` 없이 적어도 라벨이 절 이름과 같으면 그 절로 잇는다. 없는 절이면 올리지 않는다(이슈 #20839). |
| `bin/issue-secret` | **비밀값 하나를 사람에게 청하는** CLI(이슈 #20726)다. `<이슈> <이름> --why` 이고 `--again` 은 들어 있는 값을 버리고 다시 청한다 | 없음(머리말이 정본) |
| `bin/secret-run` | **비밀값을 명령에만 넘기는** CLI(이슈 #20726)다. 환경변수·표준 입력·0600 파일·askpass 로 넘기고 출력을 가린다. 값은 헤더 토큰으로 `/api/secret/take` 에서 받는다 | 없음(머리말이 정본) |
| `bin/issue-decisions` | 미응답 결정 당겨읽기 CLI(이슈 #404)다. 발사 프롬프트에 실린 로그 10건이 전부이던 것을 세션이 도중에 다시 물을 수 있게 한다. `bin/issue-decisions [--pending] [<이슈번호>]` → `GET /api/decisions` JSON. 결과의 `addr`(`<이슈>.<번호>`)를 그대로 `bin/issue-answer` 에 넘긴다. | 없음 |
| `bin/issue-answer` | 결정 답 CLI(이슈 #404)다. 세션이 대화로 받은 답을 옮겨 적거나 기본값 진행을 기록하는 길이다. `bin/issue-answer <이슈>.<번호> <선택지번호\|자유서술> [--via-session TEXT] [--session-default] [--reopen]`, 또는 `bin/issue-answer <이슈> --all-default` 이고 `POST /decisions/<id>/answer\|reopen` 으로 간다. `--via-session` 은 사용자가 실제로 답했을 때만 쓴다(출처 `user-via-session`). `--session-default` 는 답을 못 받아 기본값으로 넘겼다는 사실을 기록한다(되돌림 구역 7일). **둘을 섞으면 기록이 거짓말이 된다.** | 없음 |
| `bin/issue-said` | 사람이 보낸 말 하나의 처리를 남기는 CLI(이슈 #20836)다. `POST /issues/<id>/said` → `said.mark`. 처리는 `그대로`, `요청아님`, `넘김`, `일부`, `미룸`, `안함` 여섯이고, 뒤의 넷은 세션 자체 결정과 종류 `said` 의 `settled` 줄을 함께 남기고 사람에게 바로 알린다(알림 종류 `said_off`). 거절은 평문과 종료 코드 1 이다. | 없음 |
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
| `claude-plugin/`·`.claude-plugin/` | **세션 쪽 플러그인 `watchdog`**(5단계 판 B, 이슈 #1106)다. 관제소가 띄운 세션이 쓰는 스킬 셋(`session-report`·`handoff`, 현장 기술지원 하루를 후속으로 정리하는 `field-wrapup` — 이슈 #1934, 자료 모음·요건 본문 구획·사이트 회신 초안은 `bin/field-wrapup`), 에이전트 셋(`independent-checker`, 받는 사람 점검의 `recipient-checker` — 이슈 #1556, 도구는 Read·Glob·Write 뿐, T3 머지 전 리뷰의 `code-reviewer` — 이슈 #2294 판 D 후보 7, 작성자 개인 에이전트에서 이 호스트 사실을 뺀 사본), 훅 열둘(처리를 안 남긴 사람 말이 있는 턴을 되돌리는 `said-gate.py` 는 이슈 #20836 — `docs/sessions.md` 「사람 말의 처리」, 환경변수 출력을 가리는 `env-mask.sh` 는 제 행에 있다, 대화 글로만 물은 턴을 결정 카드로 되돌리는 `ask-card.py` 는 이슈 #20153 — `docs/sessions.md` 「물음은 카드로」, 모델을 안 적은 subagent 호출(PreToolUse `Agent\|Task`)에 설정 「subagent 모델」 값을 채우는 `subagent-model.py` 는 이슈 #20339 — auto 모드는 deny 로 되돌리되 정의 고정값·전역 기본과 같은 값이면 건너뛰고, `allow` 는 내지 않는다, `specs/2026-12-12-subagent-models.md`, 팀 규칙 `team-rules.py` 는 이슈 #2294 판 D — SessionStart `startup\|clear\|compact`·SubagentStart 에 `rules/team-rules.md`(결정 2294.21~35 의 「넣는다」만 추린 열 절, 8,000자 이하) 를 JSON 으로 싣고 (SubagentStart 는 짧은 판 `rules/team-rules-subagent.md` — 이슈 #20340, 없으면 온 판) 관제소가 없어도 낸다, 끄기 `WATCHDOG_TEAM_RULES=off`, `hooks/hooks.json` — 권한 요청 폰 답 `perm-ask.py` 와 heredoc 안 `$$(` 막기는 이슈 #1992, 관제소 멈춤 문 `session-stop-gate.sh`·`session-stop.py` 는 이슈 #2112 — PreToolUse 매처 없이 표식 파일 확인 하나, 표식이 있으면 deny + `continue:false`, 표식 뒤 사람이 친 글로 연 턴만 문이 푼다. SessionStart 의 `session-issue-context.py` 가 관제소 있는 머신에서 `<session-ctl>/<sid>/cap` 에 문 판 번호를 쓴다. 아이디어의 폴더가 있으면 이 훅이 이슈·대화 세션의 주입문에 `watchdog thoughts` 한 줄도 붙인다, 이슈 #20744), 명령 셋(`handoff-relay`·`ctx`, 그리고 관제소 트리의 디스패처로 넘기는 `watchdog` 심)을 Claude Code 플러그인으로 싣는다. 트리 뿌리의 `.claude-plugin/marketplace.json` 이 `./claude-plugin` 을 가리키는 디렉터리 마켓이라 발행 레포에서도 같은 꼴이다. 디렉터리 마켓 플러그인은 배포 사본 자리에서 그대로 실린다(판 D 3.5) — 배포가 `claude-plugin/` 을 바꿔 끼우면 이미 도는 세션의 훅도 새 스크립트를 부르므로 **훅 스크립트는 옛 세션의 입력 꼴도 받게 짓는다**. 플러그인 자리가 관제소 트리라는 보장은 없어 관제소는 `watchdog` 명령 자리에서 찾는다(`lib/wdtree.py` — PATH, 그다음 홈 아래 `.local/bin` 링크. 비로그인 셸은 PATH 에 그 자리가 없을 때가 있다) — 못 찾으면 훅은(팀 규칙 훅만 빼고) 출력 없이 0 이다. 테스트는 `tests/test_claude_plugin.py`·`test_subagent_model_hook.py`·`test_plugin_relay.py`·`test_plugin_ctx.py`·`test_session_stop_gate.py`·`test_ask_card.py`. | 판 B 계획 「플러그인 `claude-plugin/`」 절 |
| `codecache.py` | **ref 스냅샷 캐시**(이슈 #341)다. `git archive <sha>` 로 `~/.watchdog/code-cache/<repo>/<sha>/` 에 푼다(이진 제외, 1.3초, 340MB). ripgrep 검색(`grep`, `path_hits`, `mark`)은 6~51ms 다. | `codecache.py` 절 |
| `codeview.py` | **코드 탐색 `/code`**(이슈 #341)다. 임의 ref 즉시 검색(`CODE_JS` 150ms 디바운스와 순번), 뷰어 5종, 파일 기준 log/blame/pick/diff 가 있다. repo 는 키만, ref 는 단일형만(괄호 든 원격 이름은 목록 소속 대조로만, 이슈 #1374), path 는 `.files` 안만 받는다(fail-closed). 화면은 읽기 전용이다. 코멘트 보내기는 `codesend`, 받기(`/code/fetch`)는 `fetchstate`, 본 기록 POST(`/code/seen/*`)는 `codeseen` 몫이다. 이슈 #1374 로 랜딩이 찾기 칸 하나와 묶음(기준·팀원·내 워크트리·다른 브랜치·최근 연 스냅샷·파일)이 됐고, 같은 이름 로컬이 없는 원격 브랜치의 변경 화면은 비교 칸(본 뒤 올라온 것·마지막 커밋·갈라진 뒤)과 본 기록을 갖는다. | `codeview.py` 절 |
| `pathrule.py` | **경로 규칙**(이슈 #2294 판 B 3.1) — 상대 경로 정규형(`norm_path`·`NotFound`, `gitlog.NotFound` 와 한 클래스)과 내어 줄 타입 표(`IMAGE_TYPES`·`PREVIEW_TYPES`·`_ext`). 화면이 없다. `codeview` 가 다시 내보내고 리포트 묶음이 쓴다. | `specs/2026-12-03-team-shape-pan-b-server-module.md` 3.1 |
| `remotebranch.py` | **ref 전체 목록과 팀원 판정**(이슈 #1374)이다. `gitlog.REV_RE` 로 거르기 앞의 `for-each-ref` 전체(`all_refs`, 30초 캐시)를 찾기 목록으로 쓰고, 괄호 든 원격 이름은 이 목록에 정확히 있을 때만 연다(`listed`). 팀원 브랜치 판정(`teammates`)과 정렬, 받은 시각(`fetched_at`, reflog), 손맛 값(spec 5.8)을 한 곳에 둔다. | `remotebranch.py` 절 |
| `fetchstate.py` | **받기 번호·상태·결과**(이슈 #1374)다. 머지 큐 받기와 같은 명령·같은 캐시를 지나는 받기를 저장소마다 한 수열로 센다. /o·랜딩·변경 화면의 받기 상태 줄과 조각(`/code/fetch-state`), 「가져오기」(POST `/code/fetch`)와 결과 문장을 맡는다. | `fetchstate.py` 절 |
| `codeseen.py` | **본 기록과 본 뒤 범위**(이슈 #1374)다. 트래커 표 `code_seen`·`code_seen_hold` 에 원격 브랜치 변경 화면이 그린 끝 sha 를 적고, 본 뒤 범위(`resolve_range`)·나누기(`split`)·셈(`compute_counts`, `/code/seen-counts`)을 계산한다. 저장소에는 쓰지 않는다. | `codeseen.py` 절 |
| `remoteview.py` | **원격 보기 워크트리**(이슈 #1374)다. 저장소마다 하나(`<등록 경로>/.worktrees/remote-view-<키>`, detached)를 바꿔 쓰고, 바꾸기 진행 작업(받기 → 판정 → 세기 → 확인 기다림 → 보관 → 바꾸기)과 진행 화면·보관한 편집 화면·그 주소(`/o/remote-view/<키>/…`)를 맡는다. 보관은 전용 ref `refs/watchdog/remote-view/<키>/keep/<n>` 이다. | `remoteview.py` 절 |
| `codetrace.py` | **코드 추적 계산**(이슈 #749)이다. 커서 낱말의 정의(`defs`), 사용처(`refs`), 구현(`impls`), 상위(`supers`) 결과 행을 심볼 색인(상속 레인 `E` 포함)과 낱말 검색으로 만든다. 메서드 단위 구현과 상위는 추적 쪽 Java 선언 판정(`_method_decls`)을 E 로 닿은 파일과 보고 있는 파일에만 쓴다(색인 M 레인은 그대로). 상한은 100 이고 보고 있는 파일이 먼저다. 주소와 HTML 은 `codeview.render_trace` 몫이고, 이 모듈은 `codeview` 를 import 하지 않는다. | [`console-screens.md`](console-screens.md) |
| `codeinbox.py` | **코드 코멘트 우편함**(이슈 #746)이다. `/code-inbox` 가 세션에 보내는 코멘트의 저장 형식, 집기(`post`/`claim`), 청소(`sweep`)의 SOT 다. 받는 쪽 전역 훅 `hooks/code-inbox.py` 가 이 모듈을 그대로 가져다 쓴다. `where_all` 은 다른 PC 의 세션을 거울에서 읽고 그 기록에 `pc` 를 단다(이슈 #20676). | [`console-screens.md`](console-screens.md) |
| `codesend.py` | **`/code-inbox/send` 보내기**(이슈 #746)다. 세션과 이어 띄우기 대상 판정(`targets`), 쓰기(`send`)를 이 한 곳에 모은다. `codeview` 는 계속 POST 0 이다. 다른 PC 의 세션은 그 이슈의 것이고 닿을 때만 받는 대상이다(이슈 #20676). API 세션에는 우편함 대신 글을 바로 넣고, 멈췄으면 그 글로 이어 띄운다(이슈 #20643). 글이 9,000자를 넘으면 뒤쪽 코드 조각부터 뺀다(`fit`). | [`console-screens.md`](console-screens.md) |
| `wtread.py` | **워크트리를 읽는 층**(이슈 #20676)이다. 다른 PC 의 워크트리 목록(`far_trees`), 바뀐 것, 내용, 셈, 원장을 그 PC 의 창구(`farside.py`)에 물어 이 PC 의 것과 같은 값으로 준다. 창구의 몸통 `do_*` 도 여기 있어 작업자에서 돈다. 안 닿으면 떠 둔 것(`refs/wip/<PC>/*`)과 그 시각을 내고, 떠 둔 것이 없으면 `livediff.Unknown` 이다. 「바뀐 것 없음」이라고 하지 않는다 | 파일 머리 설명 |
| `livediff.py` | **라이브 관전 `/live`**(2026-09-07)다. 워크트리가 지금 무엇을 바꾸는지를 목록이 아니라 내용으로 보인다(코드는 diff, 그림은 이전과 지금 두 칸).<br>기준선은 HEAD 가 아니라 `merge-base <trunk> HEAD` 다. 커밋분과 미커밋분을 한 번에 보려는 것이고, HEAD 만 보면 세션이 커밋하는 순간 화면이 빈다. 갈래는 둘이다(`?view=wt` 는 HEAD 대비). 경로 허용목록은 그 갈래의 변경 집합이다.<br>폴링은 무기한이되 지문이 바뀐 뒤에만 조각을 갈아 끼운다. 목록은 `/live?fp=1` 로 10초마다, 파일은 `/v?p=<경로>` 로 파일 단위 2초마다 본다. 남의 파일 변경에 갈리면 가로 스크롤을 잃기 때문이다. 그림 URL 엔 지문을 실어 브라우저 메모리 캐시를 깬다. 세션 배지는 `claude agents --json` 의 `cwd` 로 단다. 읽기 전용(POST 0)이다. | [`console-screens.md`](console-screens.md) |
| `links.py` | **화면 입구 빌더**(이슈 #715, 바로가기 묶음 #1119)다. 브랜치 하나를 「지금 볼 수 있는 화면」 목록으로 바꾼다. `branch_entries(repo, branch, base, state=, merge_sha=, branch_map=, worktrees=)` 가 바로가기 묶음 [(라벨, href, 아이콘)]을 낸다. 「코드」(`difference`)는 머지 전 `/code/<repo>/<ref>/changes[?base=]`, 머지 뒤 머지 커밋 `/git/<repo>/<sha>` 다. 「code-server」(`edit`, `/o/<슬러그>` — `codeopen.url`)와 「관전」(`remove_red_eye`, `/live/<슬러그>`)은 그 브랜치를 이 저장소 워크트리가 정확히 하나 잡고 있을 때만이고, code-server 는 주소(`config.CODE_SERVER_BASE`)가 있을 때만이다. 라벨과 아이콘은 `CHANGES_LABEL`·`EDIT_LABEL`·`WATCH_LABEL` 과 `ICON` 한 벌이라 호출부가 문자열을 베끼지 않는다.<br>이슈에서 브랜치를 얻는 `branch_of_issue(conn, iid, probe=)` 는 `BranchOf(repo, branch, base, state, worktree, merge_sha)` 를 낸다. 근거는 머지 요청(가장 최근 행, `state` 는 그 요청 상태), `issue_commit.branch` 가 정확히 하나일 때, 워크트리 폴더 이름(`workledger.issue_of_folder`)이 저장소를 가로질러 정확히 하나일 때 순이다. 저장소 키는 `gh_repo` 를 `gitlog.GH_TO_KEY` 로 되접어 얻고 모르면 안 준다. 관전 슬러그는 `livediff.worktrees()` 에서 되찾는다. basename 으로 지어 내면 저장소 간 이름이 겹칠 때 404 가 난다(`codeview._live_wt` 와 같은 판단).<br>git 을 띄우는 조회는 셋이고 `Probe` 가 화면 한 장에 한 번씩만 부른다. 브랜치 맵 `branch_map_for(repo)` 와 폴더 맵 `folder_map_for(repo)` 는 `codeview` 의 30초 캐시를 그대로 쓰고(캐시를 한 벌 더 두면 두 화면이 서로 다른 시점의 워크트리를 본다), 허용목록 `worktree_index()` 는 캐시 없는 `livediff.worktrees()` 를 한 번 푼다. 안 넘기면 행마다 저장소 수만큼 `git worktree list --porcelain` 이 뜬다(실측: `/merge?all=1` 12행에서 24회).<br>기준선 브랜치엔 입구가 하나도 없다(저장소 기본 브랜치이거나 받은 base 와 같을 때). 소비자는 이슈 상세 머리 카드, 흐름 행 ⋯ 메뉴와 상세 패널(`flow.attach_shortcuts`), 머지 큐 카드(`merge_queue._screen_links`), 세션 목록 관전 링크다.<br>다른 PC 의 워크트리도 센다(이슈 #20676). 관전과 「코드」는 `<PC>:<폴더>` 와 `codeview.far_name` 으로 가고, code-server 링크는 안 그린다. 두 PC 에 함께 펴진 브랜치에는 관전이 없다. 폴더의 상태(`far_state`)는 마지막 셈이고 모르면 「?」다. | [`console-screens.md`](console-screens.md) 「브랜치 바로가기」 |

#### 여기서 묻기

| 파일 | 책임 | 상세 |
|---|---|---|
| `herask.py` | **「여기서 묻기」의 순수 부분**(이슈 #20628)이다. 코드 상수(시한·글자·값 상한), 원문 자르기(`cut_text`), 호출 인자(`build_argv` — 도구 없는 호출이 기본이고 웹 찾기만 `WebSearch`), 발사문과 감싸기(`ask_prompt`·`more_prompt`·`web_prompt`), 흐르는 답을 `뜻`·`여기서` 토막으로 가르는 `Parts`·`Reader`. 파일·DB·프로세스에 닿지 않는다. | [`console-screens.md`](console-screens.md) 「여기서 묻기」 |
| `herask_src.py` | 주소에서 **함께 보낼 글**을 다시 읽는다(`load`·`identity`·`repo_of`·`locate`·`names`). 화면이 쓰는 함수로 읽고 아무것도 안 쓴다. `codeview`·`docs_page`·`transcript` 의 밑줄 함수를 부르므로 그 화면의 갈래를 고치면 여기도 함께 본다. | 「여기서 묻기」 |
| `herask_run.py` | 상한을 재고 배경 스레드에서 `claude` 를 부르고 받은 줄을 구독하는 쪽마다 흘린다(`ask`·`follow`·`stop`·`listing`·`names`). 동시 둘, 셸 래퍼로 끊기. | 「여기서 묻기」 |
| `herask_db.py` | 표 `here_ask`(정의는 `tracker.SCHEMA`), 하루 상한(100번 또는 10달러), 같은 물음 찾기, 오래된 것과 기록 파일 정리(`sweep`). | — |
| `web/herask.js` · `web/herask.css` | 읽는 칸(`data-ask`)의 묻기 단추와 판, 흐름 읽기, 지난 물음, 웹 찾기 확인. 화면마다 갈리는 것은 어댑터 하나다. 손맛 값의 정본은 `web/feel.js` 이고 파일 머리 값은 그것을 안 싣는 문서의 몫이다. 셸 묶음에는 안 넣고 `ui.herask_tags` 로 읽는 화면만 싣는다. | 「여기서 묻기」 |
| `web/herask_icons.js` · `web/herask_float.css` | 리포트 화면(셸 밖 섀도 DOM) 몫이다. 폰트 대신 쓰는 인라인 SVG 아이콘 표(판이 쓰는 이름만 든다)와, 셸 CSS 가 없는 창에 바탕(글꼴, 글쇠 표시, 아이콘 크기)을 주는 꾸밈이다. | 「여기서 묻기」 |

#### 검색

| 파일 | 책임 | 상세 |
|---|---|---|
| `indexer.py` | **본문 색인기**(이슈 #1382)다. `config.SEARCH_DIR/search.db`(기본 `~/.watchdog/search`)를 짓고 맞추는 유일한 쓰는 쪽이다. 원천은 tracker(3초), 리포트(10초), 관제소 문서(60초), 매뉴얼(60초, 콘솔 프로세스만), 플러그인 파일 갈래(60초), talk 캐시 꼬리(30초), 심볼(15초, edge 저장소 develop 의 `git archive` 에서 짓는다)이다. 주체는 콘솔의 데몬 스레드이고, `talk-index.service` 의 `indexer.py once` 가 백업이다. 둘은 `SEARCH_DIR/.lock` flock 하나로 갈린다. tracker 바뀜은 스레드가 들고 사는 읽기 전용 연결의 `PRAGMA data_version` 으로 가르고, 바뀐 행은 tracker.db 의 바뀜 일지(`search_journal`)로 찾는다(이슈 #2142). 스레드의 회차는 원천마다 1초(`SLICE_SEC`) 예산이라, 긴 원천(첫 대화 들이기)은 들인 데까지 남기고 다음 틱에 잇는다. 색인 파일은 처음 맺은 (검색 폴더, tracker) 짝을 `pair` 표에 적고 같은 폴더에서 다른 tracker 로는 쓰지 않는다 — 스레드는 이유 한 줄을 남기고 멈추고 `once` 는 2 로 끝난다(이슈 #2152). | 「본문 색인」 절 |
| `textindex.py` | **본문 색인 질의**(이슈 #1382)다. `search.db` 를 `mode=ro` 로 읽기만 한다. 덩어리마다 낱말 접두 AND, 3자 이상 덩어리의 trigram 부분문자열, 등급(0~4)과 bm25(8, 2, 0.3), 상한 있는 질의(`TITLE_K`·`BODY_K`·`TRI_SCAN`·`TRI_CHECK`·`SHORT_K`)를 낸다. 본문 후보 수는 `body_k` 인자로 늘릴 수 있다(기본 `BODY_K`, 이슈 탭만 2000). 마감과 취소는 progress handler 로 본다. 문서 종류(`doc:<묶음>`, 이슈 #2203)의 상태·본문·매뉴얼 제공자 유무는 `doc_state`·`doc_body`·`manual_on` 이 읽는다. | 「본문 색인」 절 |
| `searchscan.py` | **색인 원문 훑기**(이슈 #20646)다. 검색 창의 대소문자·낱말 단위·정규식 단추가 켜지면 이슈·기록·문서·대화를 색인 질의 대신 `search.db` 의 글에서 처음부터 찾는다. 부르는 쪽은 `scan(kinds, text, opts, limit=…)` 하나이고 `textindex.Result` 를 낸다. 훑는 일은 이 파일을 따로 띄운 파이썬이 한다 — 사람이 친 정규식이 폭주해도 콘솔의 GIL 을 쥐지 않고, 취소 표식이 서면 죽인다. 부모가 죽으면 커널이 자식을 죽인다(`PR_SET_PDEATHSIG`). 등급은 제목 1, 본문 2, 흩어짐·diff 3 이다. | 없음 |
| `linegrep.py` | **이름 줄 훑기**(이슈 #20646)다. 같은 단추가 켜졌을 때 파일·코드 이름·이슈 제목·세션 이름처럼 메모리에 있는 줄을 rg 표준 입력으로 거른다(`match`). 규칙과 오류 글이 코드 탭과 같다. 낱말이 여럿이면 하나씩 걸러 모두 든 줄만 남긴다. | 없음 |
| `searchstream.py` | **`/search/stream` 기여자 흘려보내기**(이슈 #1382 1단계, #1409 2단계)다. 기여자(jump, name, list, text, issue, here, doc, talk, session, code, branch — `issue` 는 이슈 탭에서만, `here` 는 이슈 목록에서 연 창의 「전체」·「화면 안」 에서만 돈다, 이슈 #20646) 가운데 빠른 줄(jump, name, list, text, issue, doc, talk)을 먼저 띄우고, 나머지는 빠른 줄이 끝나거나 `FIRST_WAIT_MS` 가 지나면 띄운다. 끝나는 순서대로 NDJSON 조각을 낸다. 시간이 됐다고 기여자를 세우지 않는다 — 늦으면 모은 것부터 `done: false` 조각으로 내고, 같은 `cid` 의 더 새 `gen`, 연결 끊김, 안전 상한 `STOP_SEC`(120초)만 세운다. 대소문자·낱말 단위·정규식 단추가 켜지면 색인 대신 `searchscan`·`linegrep` 으로 원문을 찾는다. 이름 조각은 자판 변환·오타 안내(`note`)를 싣고, 모든 행에 그 사람의 `mru`·`picked` 를 채운다. 검색 창(`web/searchwin.js`)이 이 경로만 쓴다. | 「본문 색인」 절, [`console-screens.md`](console-screens.md) 「`/search/stream` 흘려보내기」 |
| `findlist.py` | **화면 목록**(이슈 #20485 6-1)이다. 다른 화면의 목록을 검색 창에 싣는 원천 레지스트리(`SOURCES`)와 맞춤 규칙(`norm`·`match_rank`, 화면 쪽 쌍둥이 `NORM_JS`)이다. 원천은 일곱이다 — 고객(치면 첫 줄), 설정, 단축키, 배치(공장값 켬), 할 일, 머지 큐 요청, 관전 워크트리(공장값 끔). 켬끔은 `search.find.*` 설정이다. 색인기의 이름 갈래 회차(5초)가 `sync` 를 부르고, 검색 경로는 내건 표를 읽기만 한다. 회차마다 원천의 값싼 버전만 재고 바뀐 원천만 다시 짓는다. 버전 재기나 짓기가 던진 원천은 지난 항목을 두고 까닭을 `Table.error` 에 남긴다. 나머지 원천은 새것으로 서고 검색 창은 짓지 못했다고 말한다. 원천을 더할 때 `items` 는 회차에 태울 만큼 싸야 한다 — 관전은 변경 수를 세는 `livediff.probe_all_cached`(워크트리 185개에 15초)를 쓰지 않고 `git worktree list` 만 읽는다. | [`console-screens.md`](console-screens.md) 「`/search/stream` 흘려보내기」 |
| `namematch.py` | **이름 매처**(이슈 #1409 T1)다. IntelliJ MinusculeMatcher 의 포트로 등급 0~6(같음·앞머리·낱말 머리 잇기·낱말 머리 포함·낱말 속·경로만·한두 글자 다름)과 낱말 머리 잇기의 빈틈(`gap`)을 낸다. 질의 안쪽 대문자는 낱말 머리나 이름 쪽 대문자에만 맞고, `/` 가 든 낱말은 경로 끝·경계에, `*` 는 글롭으로 읽는다. 오타(Damerau-Levenshtein 1~2)는 다른 등급이 0건일 때만이다. | 계획 `plans/2026-11-02-search-v2-p2-1409.md` 결정 3·결정 이력 1~5 |
| `hangul.py` | **두벌식 자판 변환·초성**(이슈 #1409 T2)이다. 한글 낱자·음절 ↔ 영문 자판 글자를 양쪽으로 바꾸고(`ㅇㄷㅍ` ↔ `dev`), 한글 제목의 초성열을 낸다. 이름 색인이 원 질의가 비거나 약할 때 바꾼 말로 다시 찾는 데 쓴다. | UX 결정 14·50 |
| `nameindex.py` | **이름 색인**(이슈 #1409 T3)이다. 콘솔 프로세스 메모리의 `NameIndex`(파일·심볼·DDL 테이블·설정 키·이슈 제목·관제소 화면, 개인 모드 약 18만 항목)를 글자 비트로 후보를 좁혀 `namematch` 로 매긴다. 짓고 내거는 쪽은 색인기 스레드(`names` 원천)뿐이고 검색 경로는 `current()` 로 읽기만 한다. 같은 이름의 사본은 원본 행에 「사본 N곳 더」로, edge 의 `.java`·`.xml` 파일 행은 같은 경로의 타입·화면 행으로 접는다. 자판 변환·초성·오타 갈래가 여기 있다. | 계획 결정 1·2, 결정 이력 21~28·34 |
| `namesrc.py` | **이름 원천**(이슈 #1409 T4)이다. edge develop 추적 파일·심볼 파일·DDL·설정 키, 이슈, 관제소 화면(메뉴 밖 「프로젝트」·「내 메뉴」도, 이슈 #2348 판 2), claude-home 추적 파일·Python def, 저장소 밖 허용 자리(`config.SEARCH_PLACES`), 관제소 문서 제목(조각 `docs`, 이슈 #2203 — 키 `doc:<파일>`, 절 머리는 싣지 않는다)을 조각으로 읽어 이름 항목을 만든다. 색인기만 부른다 — 검색 경로가 import 하면 `tests/test_talk.py` 그물이 빨개진다. 검색 창 화면 행의 묶음 꼬리는 `ui.group_label_of` 가 낸 그 화면의 지금 묶음 이름이다(이슈 #20514). | 계획 결정 2, 결정 이력 29~33 |
| `changesrc.py` | **브랜치·워크트리 변경분 모으기**(이슈 #1722)다. develop 에 안 들어간 브랜치(같은 커밋의 로컬·원격 ref 는 한 자리)와 `.worktrees/` 워크트리의 커밋 안 된 변경에서 바뀐 줄만 남긴 사본(슬롯)을 `SEARCH_DIR/changes/` 에 짓고 목록 `manifest.json` 을 바꿔 건다. 다른 PC 의 워크트리는 떠 둔 커밋(`refs/wip/<PC>/*`)에서 같은 꼴로 모으고 창구에는 안 묻는다. 관제소 본체에서 심링크인 폴더 아래의 새 파일은 무시된 것인지 못 가려 그것만 빼고 `over` 에 `link` 로 적는다(이슈 #20676). 색인기 원천 `changes`(60초, 개인 모드만)만 부른다 — 검색 경로가 import 하면 `tests/test_talk.py` 그물이 빨개진다. 모든 git 은 `--no-optional-locks` 다. | spec D1~D6 |
| `branchsearch.py` | **브랜치·워크트리 변경분 검색 쪽**(이슈 #1722)이다. `SEARCH_DIR/changes/manifest.json` 과 슬롯을 읽기만 한다(목록은 파일이 그대로면 지난 객체를 그대로 낸다). | spec D1·D7·D11 |
| `searchrank.py` | **순위 열쇠**(이슈 #1409 T5)다. UX 결정 12 의 ①~⑩(바로 가기, 고른 항목, 정확 일치와 질의 꼴 종류 순, 등급, 빈틈, 최근성, 종류 순, 시험·증적 경로 뒤, 갱신 시각, 짧은 이름)을 행 칸만으로 정하는 사전식 열쇠 `key(row, qshape, promoted)` 다. 화면의 `web/search.js` `rankKey` 와 같은 고정 표(`tests/fixtures/search_rank_cases.json`)로 맞춘다. | 계획 결정 6, 결정 이력 15~17 |
| `searchpreview.py` | **검색 창 미리보기 몸통**(이슈 #1409 T11)이다. `GET /search/preview` 가 고른 행의 칸(`key`·`href`·`line`·`q`)으로 종류별 몸통을 낸다 — 코드·글은 `git cat-file` 로 맞은 줄 위아래 6줄(256KB 넘으면 크기만), 저장소 밖 자리는 `fileview.resolve` 의 그물을 지난 파일만, 이슈는 상태·본문 앞 220자·마지막 기록 한 줄, 관제소 화면은 경로다. 머리(이름·Enter 가 여는 곳·단추)는 화면이 그린다. | [`console-screens.md`](console-screens.md) 「입구는 창 하나다」 |
| `searchui.py` | **검색 창 아이콘 표**(이슈 #1409)다. UX 10절 「아이콘 표」의 자리 → 아이콘 이름이고, `icon_scan` 이 이 표를 읽어 폰트 재생성의 입력으로 삼는다(결정 62). | [`icons.md`](icons.md) |
| `web/infind.js` | **화면 안 찾기**(이슈 #20007 판 2)다. `window._inf` 하나(`prime`·`find`·`row`·`name`·`lazy`·`land`·`hide`·`onRecount`·`state`) — 맨 위 층(열린 시트·대화창, 없으면 본문)의 글을 블록 단위로 이어 붙여 색인하고(셸 머리·서브탭·하단 탭·서랍·FAB·창 층은 뺀다, 닫힌 `<details>` 안은 넣는다), 고른 자리로 데려가 칠하고(Custom Highlight `wd-find`·`wd-find-cur`) 화면 아래 찾은 자리 칩을 세운다. 셸 번들(`SHELL_JS_PARTS`)에서 `ui.SEARCHWIN_JS` 바로 앞 조각 `ui.INFIND_JS` 다. 계약은 `specs/2026-12-06-screen-find-pan2-plan.md` 「`window._inf` 계약」. | 시안 판단 `specs/2026-12-06-screen-find-mockups/decisions.md` |
| `fileview.py` | **`/f/<자리>/<경로>` 파일 보기**(이슈 #1409 T7)다. 자리 이름 → 경로는 `config.SEARCH_PLACES` 한 곳(`@edge/…` 는 edge 저장소 자리 아래). 상대 경로의 `..`·`.`·빈 조각, 자리 뿌리 아래의 심볼릭 링크(자리 안을 가리켜도), 뿌리 밖으로 풀리는 실제 경로는 403이고, 마지막 조각은 `O_NOFOLLOW` 로 연다. 정규 파일만 연다. 글 파일(UTF-8, NUL 없음, 2MB 이하)은 `/code` 와 같은 줄 번호 뷰어, 그 밖은 내려받기(영상·비트맵·PDF 는 inline, SVG 는 내려받기)다. | 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.7·9.3 |
| `searchrecent.py` | **통합검색 사람별 기록**(이슈 #1409 T6)이다. tracker 표 셋(`search_open`·`search_query`·`search_click`)을 `POST /search/open` 한 곳이 한 거래로 쓰고(`record_open`), `sweep(now)` 이 보존 기간(연 것 사람마다 500건·90일, 찾은 말 50건, 클릭 180일)을 넘는 행을 지운다. 사람 열은 NULL 이고 옛 `code_recent`·`code_query_recent` 를 씨앗으로 합친다. `mru`(최근성 반감기 30일 + frecency `exp(-age/14일)`)와 `picked` 는 흘려보내기가 질의 시작 때 한 번 읽는다. 고른 항목 문턱(`PICKED_MIN` = 서로 다른 창 3, 14일, 앞머리 2자, 마지막에 연 항목)은 창이 열릴 때 읽는 사본(`picks_snapshot`)에 `promoted` 를 적용한다. | UX 판단 `specs/2026-10-30-search-everywhere-consult/ux/threshold-1409/decisions.md` |
| `search.py` | **통합검색**(이슈 #68 → 승격 #346 → 지나간 일 #619 → 본문 색인 #1382 → 창 하나 #1409)이다. 관제소 갈래(이슈, 프로젝트, 결정 로그, 리포트, 플러그인 파일 갈래)와 대화 1층은 본문 색인을 `textindex` 로 읽는다. 여기에 코드 갈래(파일, 타입, 심볼, 화면, 본문)와 대화 2층(세션 제공자 검색)을 얹어 옛 탭 8종(`TABS`)으로 `/search/hits` 조각을 낸다. 새 창의 탭은 아홉 종류(`WINDOW_TABS`: 전체, 이슈, 파일, 코드 이름, 본문, 기록, 문서, 대화, 동작 — 문서는 이슈 #2203, 이슈는 #20646)이고 옛 이름 주소는 `old_tab_location` 으로 302 한다. `/search` 페이지(`render_page`)는 창과 같은 부품이 설 자리와 스크립트 없이 읽히는 옛 조각을 같이 낸다. 색인을 짓거나 갱신을 부르지 않는다. | `search.py` 절 |
| `searchq.py` | 통합검색 **접두 문법 파서**(이슈 #346)다. `parse(raw)` → `Query(text, kinds, exact, path, line, raw)`. 한 곳에서만 파싱하는 이유는 화면(탭 알약)과 조각(갈래 실행)이 같은 결과를 봐야 하기 때문이다. `KIND_TABS`(탭 슬러그 → 색인 종류 글자)가 SOT 이고 `search.NAME_KINDS` 는 그 파생이다. | 없음 |
| `symbols.py` | **심볼 색인**(이슈 #346)이다. `ctags` 없이 rg 정규식으로 선언 꼴을 뽑아 `.symbols` 를 만든다. 짓는 자리는 둘이다. 스냅샷 트랜잭션 안(`codecache.snapshot` 의 `os.rename` 직전이라 반쯤 만든 색인이 보일 창이 없다)과, 색인기가 develop 의 `git archive` 임시 트리에서 `SEARCH_DIR/symbols/<sha>.symbols` 로 짓는 자리다(임시 파일에 지은 뒤 `os.replace`). | `symbols.py` 절 |
| `talk.py` | **지난 대화 발화의 파생 캐시**(이슈 #619)다. `~/.claude/projects/**/*.jsonl` 전사에서 발화만 뽑아 `~/.watchdog/talk/<슬러그>/[<부모 sid>/[workflows/<wf>/]]<세션id>.txt` 로 둔다. 부모 자리는 언제나 둘째 칸이고 그 밑에 칸이 더 붙을 수 있다(`parse_cache_rel`). 다른 구동기의 기록(`driver` 계약의 `row_names`·`rows`)은 슬러그 `api` 아래에 같은 꼴로 둔다(이슈 #20637). 실측으로 3.7GB, 2,487파일이 53.4MB, 2,480파일, 50,319 발화가 되었고 첫 회차는 19.6초였다. 증분 갱신 상태는 `tracker.db` 가 아니라 캐시 옆 `.scan.db` 에 산다. 캐시를 짓는 쪽은 `talk-index.timer`(10분) 하나이고, 본문 색인기는 캐시 파일의 늘어난 꼬리를 `talk.parse_line` 으로 읽어 들이기만 한다. 검색 경로는 캐시도 색인도 갱신하지 않는다. 다른 PC 의 거울 기록도 담고 같은 세션은 한 번만 담는다(이슈 #20676). | `talk.py` 절 |

#### 배치, 머지, 백업

| 파일 | 책임 | 상세 |
|---|---|---|
| `batch.py` | **배치 골격**(이슈 #68, 스케줄 분리 이슈 #146)이다. 유닛 하나(`batch.timer` 10분)가 `batch_job`+`batch_schedule`(잡 1행 : 스케줄 N행)을 읽어 due 잡의 세션을 띄운다. 잡마다 모델과 effort 가 있다(이슈 #477 3항, `batch_job.model`/`effort`, 빈 값이면 지금까지와 같은 계정 기본). 세션을 안 띄우는 `action="command"` 잡엔 이 값이 안 뜬다. 등록 저장소의 선언 작업(`[[jobs]]`·`[[on.merge]]`·`[[on.push]]`)도 `repo.<저장소>.<작업>` 행으로 같은 골격에서 돌고, push 감지는 저장소마다 한다(이슈 #1155). 머지 큐 줄 판 「머지 뒤」 단계는 `merge_hook_last`(저장소 머지 뒤 작업마다 마지막 실행 — `tracker.batch_last_runs` 한 번, #2413 판 3)를 읽는다. 「내가 할 일」 매주 하는 일의 초안(이슈 #20152 판 3)은 여기서 읽고 막는다 — 고를 작업 목록 `draft_jobs`(켜진 저장소 선언의 주기 session 작업, 켜진 저장소가 없으면 None), 초안 상태가 읽는 이력 `draft_runs`, 화면 주소 `job_homes`, 그리고 이슈가 쥔 작업의 발사 전 문 `_week_gate`(`mineweek.gate`, 「지금 실행」은 문을 안 보고 이번 차례로 친다)와 띄울 때 맨 앞 첫머리 한 줄·성사 뒤 발사 표식(`draft_due`·`draft_at`). **팀원 요청 이어 가기와 기한 알림**(이슈 #20494 판 2): `resume_on_ask(conn, 요청 번호)` 가 공이 물은 사람(나)에게 돌아온 요청을 기다리던 이슈(`ask_wait`)마다 `[팀원 요청 #N]` 로그 줄을 적고 산 세션이 있으면 감싼 글을 넣고(`_inject_live`) 없으면 발사분으로 다음 회차를 띄운다(`_launch_round` — 결정 재개와 같은 발사 조각). 닫힘·보류·보관·다시 챙길 날·발사분 없음은 로그와 알림만 하고, 넣기·발사 실패는 기다림 줄을 되살린다. 배치 tick 한 단계 `ask_deadlines` 가 `askcopy.deadline_tick` 으로 기한 알림을 낸다(실패는 stderr 만). `pace_tick` — 처리량 단계 자동 판정, 발사 길들 앞(이슈 #20511). 답 초안의 줄 선 행은 배치가 집지 않는다(이슈 #20494 판 3 최종 리뷰 C1) — 배치는 Type=oneshot 이라 띄운 세션이 함께 죽는다. 콘솔 상주 스레드 `askdraft` 몫이다(`askdraft.py` 절). | `batch.py` 절 |
| `autorepair.py` | **배치 세션과 자동 수리 이슈의 지금**(이슈 #20277)이다. 등록부의 산 세션(`read_live`·`job_sessions`)과 꼬리표 `auto:repair` 이슈(`lines`)를 읽어 줄로 만들고 상태와 막힘을 `judge` 가 정한다. 배치 화면·설정 머지 큐 카드(`batch.live_strips`), 머지 큐 화면 「main 점검」(`merge_queue.main_checks_html`), 5분 tick 의 막힘 알림(`tick.check_repairs`)이 같은 줄을 쓴다. 읽기만 하고 DB 에 쓰지 않는다. | `autorepair.py` 절 |
| `merge_queue.py` | **머지 큐**(이슈 #107 6항, 자동 처리 #113)다. 워크트리 세션이 `bin/merge-request` 로 등록한다(green=검증 증적 필수). 워커는 그 행 저장소의 것을 깨우고(`spawn_worker(repo)`), 대기 줄의 「앞 차례·진행 중」은 같은 저장소 행만 센다(이슈 #1538). 그 저장소에 브랜치가 없으면(`merge_predict.branch_state` 「없다」) 행·로그·알림 없이 400 이고 브랜치가 있는 다른 등록 저장소 키를 안내한다. 못 쟀으면 지금처럼 등록한다(이슈 #1709). 재시도도 같은 잣대로 「없다」면 거절하고, 사유가 「브랜치가 없다」인 실패는 같은 브랜치가 다른 저장소에서 더 늦게 머지됐으면 해소로 본다(이슈 #1760). 줄 곁 값(`merge.lane` 답·다음 push·머지 뒤 훅·장비 이름)은 `_lane_extras` 가 30초 화면 길에서만 재고 `_LAST_LANEX` 에 남기며 4초 조각 길은 그 값을 다시 쓴다(#2413 판 3). | `merge_queue.py` 절 |
| `merge_rows.py` | **머지 큐 행·줄 자료**(이슈 #2413 판 1)다. 순수 함수 모듈이라 HTML 이 없고 DB 를 열지 않는다. `merge_queue.queue_facts` 가 모은 값 사전(`facts`)으로 손댈 것·도는 중·차례(`live_items`), 오늘 끝남(`done_items`, 해소한 머지는 `resolver_map`), 줄(`lane_rows`)의 낱말·꼬리·오른쪽 시각을 고른다. 머리에서 `merge_queue` 를 import 하고, `merge_queue` 는 함수 안에서만 이 모듈을 부른다(순환 피하기). 판 3 에서 단계 빠르기(`stage_pace`·`pace_text` — 5% 넘게·10초 이상만)와 배치 게이트 짧은 글(`batch_word`)도 고른다. 해소 맵 `resolver_map` 은 머지 행을 (저장소·브랜치·base)·브랜치로 묶어 이분 탐색으로 찾고, `/merge` 한 장에 한 번 세어 `done_items(resolved=)` 두 번에 넘긴다(이슈 #20060). | 「`merge_rows.py`·`merge_rows_view.py`」 절 · [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_rows_view.py` | **머지 큐 행·줄·절 그리기**(이슈 #2413 판 1·2)다. `merge_rows` 의 item·lane 사전과 부르는 쪽이 준 몸통 HTML 을 행(머리 단추 `.mq-row` — 안에 링크·단추 0 — 와 시트·판 몸통 `<template class="mq-sheet">`, 상태 서명 `data-mpsig`)·줄 절·목록 절·접힌 줄·갱신 끊김 줄로 그린다. 스타일은 `web/mq.css`(뿌리 `.mq`), 판·시트는 `web/mq.js`. `merge_queue` 를 import 하지 않는다. | 「`merge_rows.py`·`merge_rows_view.py`」 절 |
| `merge_halts.py` | **오늘 머지 큐 정지 집계**(이슈 #20102)다. 오늘 끝난 failed 행 가운데 워커가 줄을 세운 것(게이트 빨강 가운데 줄을 세운 것과 따라 받기 충돌 — `merge_worker._halt_and_repair` 규칙)을 세고, 같은 저장소의 다음 머지까지 구간을 합쳐 분을, 게이트 로그의 진 시험·발행 검사 적중·실패 레인으로 원인 상위 셋을, 시간 초과는 「부하」로 따로 센다(`today_halts` → `halt_line`). 판 3(이슈 #20179)부터 `today_halts` 가 합 위에 줄마다 `by`(정지한 줄만 — 수·분·원인 상위 셋·부하, 횟수·부하의 줄 합은 합과 같고 분은 줄마다 반올림)와 줄마다 오늘 머지 수 `merged` 를 더 내고, `halt_line(summary, halted=, labels=)` 이 「오늘 정지(지난 것) — <줄> n번 · m분(원인 … · 부하 k), 지금은 풀림|지금도 정지 · 다른 N줄은 0번」으로 줄마다 가른다. 끝난 실패 행의 판정·원인은 `memo`(`merge_queue._HALT_MEMO`)에 요청 번호로 기억해 4초 조각이 게이트 로그를 다시 읽지 않는다(끝난 시각·요약이 같을 때만, 로그 없는 행은 안 기억, 오늘 실패 밖 번호는 버림 — 시험마다 루트 conftest 가 비운다). `merge_queue.queue_facts` 가 한 번 세어(`halts_today`·`today`) 줄 표 「오늘 머지」·「오늘 정지」 칸과 `_halts_html` 의 오늘 끝남 머리 아래 한 줄이 같이 쓰고, 계산이 터져도 화면은 선다. 상세는 [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_lane.py` | **머지 큐 줄 판 단계**(이슈 #2413 판 3)다. 줄(저장소)을 눌러 연 판·시트의 단계 목록 — 장비 · 머지 게이트(도구·장비·시한·단계 보통·최근 20번 막대와 배치 게이트 겹침) · 배치 게이트 — push 전 시험(레인·겹침 메모·최근 8회·다음 시각) · push/머지 뒤 — 과 실패 시트의 장비·「다시 돌리기 전에」를 그린다(`steps_html`·`machine_html`·`before_html`). 장비 이름(`hosts_of` — 이름은 `config.dash_machine_names()`), 겹침 셈(`overlaps`), 상태 줄 캐시 부하의 신선도 판정(`load_line` — 그릴 때 `at` 60초 · 같은 rid)도 여기다. `merge_queue`·`merge_rows` 를 import 하지 않고(순환), 그쪽 글(보통·빠르기)은 인자로 받는다. 4초 조각 길에서 부르지 않는다. | [`console-screens.md`](console-screens.md) 「줄 판 단계·실패 시트·줄 칸(판 3)」 |
| `web/mq.css` | **머지 큐 스타일**(이슈 #2413 판 1·2)이다. 모든 규칙이 뿌리 `.mq` 아래이고(14px/1.5, 크기 16(시트·판 제목 `.mq-sh-t` 만)·14·12, 굵기 400·600, 여백 4의 배수), 색은 `web/shell.css` `:root` 토큰 이름만(hex 0)이다. 컨테이너 860 이상은 줄 표 칸·40/48px 행, 그 아래는 꼬리 두·세 줄 꼴. 판(`.mq-panel`, `.mq-side` 면 목록 옆 360px)·시트 머리·둘째 걸음 상자, 그리고 시트·판 안 셸 부품(카드·알약·단추)의 크기·여백 덮기를 싣는다. `merge_queue.render_page` 가 그 화면에만 인라인으로 싣는다(`ui.MQ_CSS`). | 「`merge_rows.py`·`merge_rows_view.py`」 절 |
| `web/mq.js` | **머지 큐 판·시트·둘째 걸음·되돌리기**(이슈 #2413 판 2)다. 행을 누르면 그 행의 template 을 복제해 폰(`(max-width:1179px) and (pointer:coarse)`)은 셸 상세 시트(`esqSheet`), 그 밖은 오른쪽 판(`aside#mq-panel` — `.mq` 900px 이상이면 목록 옆)에 싣는다. 판은 늘 고른다(판단 21), 사람이 고른 것은 주소 조각 `#mq<id>`·`#lane-<키>`(`replaceState`), j/k·Enter 를 따라간다. 확인 둘째 걸음(`form.mq-cf[data-mqcf]`)을 열고 닫고(Esc 는 상자만), 내리기(`form[data-mqundo]`)는 `esqSwipe.defer` 의 10초 되돌리기(urlencoded fetch·떠날 때 beacon)다. `mp:swapped` 때 판·시트를 다시 싣되 둘째 걸음이 열려 있으면 그대로, 유예 행·겹친 id·빈 절을 숨긴다. 30초 갱신 타이머(`.mq[data-mqreload]`)는 바쁘면 미룬다. 순수 함수(`key`·`pick`·`busy`)는 `window.esqMq`. `ui.MQ_JS`. | [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」 |
| `merge_worker.py` | 머지 큐 **워커**(이슈 #113)다. 등록 API 가 `systemd-run` 으로 자기 transient 유닛에 즉시 띄우고(`spawn_worker`, #705 전엔 setsid 였다), `merge-worker.timer`(5분)가 놓친 것을 회수한다. 줄과 락은 저장소마다다(이슈 #1538). 워커는 한 저장소만 밀고(`--drain --repo <저장소>`), 저장소마다 `flock`(`merge-worker.<저장소>.lock`)으로 하나만 돈다. 한 저장소 안은 FIFO 이고 저장소끼리는 서로 기다리지 않는다. 머지 한 건은 `work` 의 `merge_local` 일로 돌고, 죽은 워커가 남긴 일은 다음 워커가 락을 잡자마자 base 를 재서 정리한다(`settle_uncertain`, 이슈 #1155). | `merge_worker.py` 절 |
| `deploymark.py` | **배포 표 읽기·판정**(이슈 #2298)이다. `bin/deploy-console` 이 배포 사본에 남긴 `DEPLOYED_FROM`(`{"sha", "at", "dirty"}`)을 `read()` 가 읽고(자리는 `config.DEPLOY_DIR` 를 `~` 펴 정규화 — 배포 스크립트의 `DST` 와 같은 식, 없거나 깨지면 None), `deployed_split(저장소, 표 sha, 머지 sha들)` 이 머지 커밋이 표 sha 의 조상인지로 「배포됨·배포 전」을 가른다. 저장소에 없는 sha 는 `git cat-file --batch-check` 로 먼저 걸러 어느 쪽에도 안 넣고(rev-list 가 통째로 죽지 않게), 같은 (저장소, 표 sha, sha 묶음)은 기억한 답을 낸다(30초 자동 갱신 — 못 잰 것은 기억하지 않는다). 끝남 뒤 단계(이슈 #2415)를 위해 공개 도우미 넷 — `ref_sha`(ref 의 sha, 못 읽으면 "")·`pending`(배포 미완 표식)·`bad_copy`(되돌린 배포의 안 뜬 사본 `<배포 자리>.bad`)·`reflog`(ref 의 reflog 항목, 시각은 로컬 naive) — 을 더 낸다. 기억은 열쇠 `_MEMO_MAX` 개, 차면 가장 오래 안 쓴 열쇠부터 내보낸다(통째로 비우지 않는다). 그리기는 `merge_queue`(머지 카드 알약·관제소 줄 내보내기 칸·줄 펼침의 배포 행, 배포하는 저장소만)다. | [`deploy.md`](deploy.md) 「적용 확인」 |
| `codestage.py` | **끝남 뒤 단계 순수 셈**(이슈 #2415)이다. 저장소 선언의 `deploy`·`push` 성질에서 단계 표(머지 게이트 · 배치 게이트 · push · 배포 · 배포 확인 가운데)를 만들고(`steps_of`), 머지 요청 하나를 판정하고(`judge` → `Item`), 이슈 한 행(`issue_stage` — R14 저장소별 가장 늦은 요청, R23 열린 이슈의 「머지 요청 전」/「도는 중」)과 저장소 한 행(`repo_stage`, R15)으로 접고, 절 머리 수(`tally`)와 시각 글(`when`·`when_long`·`weekend_note`)을 낸다. 상태 여섯 `ok·run·wait·me·fail·none` 과 차례 `fail > me > run > wait > none > ok` 가 이 모듈 하나에 있다. 못 쟀으면 「단계 모름」이지 「쓸 수 있음」이 아니다. DB·git·파일을 열지 않는다. | [`console-screens.md`](console-screens.md) 「`/` 지금」 오늘 끝남·머지·내보내기 |
| `updateinfo.py` | **이 관제소 버전·최신 버전·업데이트 기록 읽기와 새 버전 확인**(이슈 #20310, 설계서 `specs/2026-12-11-20253-pan4-update.md` 3·4절)이다. 갈래(작성자 `author`·공개 설치 `public`·모름 `unknown`, 팀 연결은 겹치는 축)를 배포 자리 하나에서 가르고, 지금·최신 버전(`status`), (A)의 「배포 전 n건」(`author_pending` — `/merge` 알약과 같은 `merge_queue.deploy_probe`), 업데이트 기록(`history_author`·`history_public`)을 낸다. 망에 닿는 곳은 공개 설치의 `check_now`(공개 클론 `git fetch --tags`, 팀 갈래는 먼저 팀 서버에 `teamtake.ask`) 하나이고 결과는 `<상태 폴더>/update/check.json` 에 둔다. 팀 갈래(`branch()["channel"] == "team"`)의 최신은 팀 버전이고, 어느 장면인지는 순수 함수 `team_case` 하나가 정해 화면·띠·상태 표시줄이 함께 쓴다(`takeable` 은 「지금 업데이트」를 세울지). 저절로 확인은 핵심 tick 일 `update_check`(`tick_check`) 이다. 그리기는 화면 몫이다. | 이 행, 아래 「업데이트 읽기(`updateinfo.py`)」 |
| `updaterun.py` | **「지금 업데이트」의 실행 기록·실행 전 검사·실행기 몸통**(이슈 #20311, 설계서 `specs/2026-12-11-20253-pan4-update.md` 5절)이다. hard op `update-now`(`ops._core`)가 `precheck`(도는 업데이트·배포 락·버전 모름·systemd 사용자 유닛 없음·공개 클론 고정·자리 모름이면 까닭 한 문장 — 콘솔은 409)로 거른 뒤 `start` 로 실행 기록 `<상태 폴더>/update/run-<시각>.json`(곁에 전체 출력 `.log`, 원자 쓰기, 최근 10번)을 만들고 실행기 `bin/update-run` 을 `systemd-run --user` 유닛으로 콘솔 cgroup 밖에 띄운다. 네 단계(받기 · 설치 · 다시 켜기 · 확인)는 `run_steps` 이고 rc 를 기록에 적은 뒤에만 판정한다(`judge`). 팀 갈래(기록의 `channel`)는 받기가 `git pull` 이 아니라 `_team_receive` 다 — 새로 묻고(`check_now(wait=True)`) 견주고 `teamtake.take` 로 클론을 팀 버전으로 옮긴 뒤 `WD_UPDATE_TAKEN=<번호>` 를 실어 `bin/install --update` 를 부르며, 낮추지 않고(`n < cur` 이면 실패), 같은 번호는 앞 기록이 실패였을 때(`retry`)만 이어 가고, 커밋 다름은 기록에 `cause: mismatch` 를 남긴다. `precheck` 도 같은 장면표(`team_case`)로 막는다. 실패 까닭은 로그의 마지막 표준 오류 줄(`! ` 머리), 「그대로다」·「중간에 멈췄다」는 `still_after_fail`. 콘솔 `GET /update/run`(`RUN_PATH`, `reply`)이 마지막 기록·도는 중·자동 배포 중(`?log=1` 이면 끝 40줄)을 낸다. 그리기는 `update_page` 몫이다. | [`console-screens.md`](console-screens.md) 「`/update` 업데이트」 절 「지금 업데이트」 |
| `bin/update-run` | **「지금 업데이트」 실행기**(이슈 #20311)다. 콘솔이 `updaterun.start` 로 제 유닛(`watchdog-update-<시각>`)에 띄우는 얇은 main 이고, 배포 락(`merge-deploy.lock`)을 EX 로 쥐고 `updaterun.run_steps` 를 돈다 — (A) 머지 저장소 메인 체크아웃의 `bin/deploy-console`, (B) 공개 클론 `git pull --ff-only` 뒤 `bin/install --update`, 팀 갈래는 클론을 팀 버전으로 옮긴 뒤 `bin/install --update`. 자리는 (A) 머지 저장소, (B) 공개 클론의 것이다(배포 사본 `bin/` 이 아니다). | 위 `updaterun.py` 행 |
| `autoupdate.py` | **새 버전 저절로 깔기**(이슈 #20877)다. 5분 점검의 맨 끝 일 `auto_update`(`tick`)가 설정 `update.auto_install`·`auto_at`·`auto_hours` 대로 공개 설치의 정한 시간대에 한 번 `updaterun.start(by="auto")` 를 부른다. 도는 일(`hold.busy`)이나 글 쓰는 중(`typingmark`), 실행 전 검사의 까닭이 있으면 넘기고, 실패한 버전은 다시 깔지 않는다. 끝난 것은 조용시간 밖에서 알림 `update_done`(결과)·`update_fail`(이상)로 한 번 알리고, `/update` 머리 아래 한 줄(`line`)의 글도 여기서 정한다. 상태는 `<상태 폴더>/update/auto.json` 하나이며 실행 기록에서 되짚을 수 있다. | `specs/2026-12-31-auto-update-20877-design.md`, `tests/test_autoupdate.py` |
| `typingmark.py` | **글 쓰는 중 신호의 서버 몫**(이슈 #20877)이다. 마지막 신호의 때 하나만 `<상태 폴더>/update/typing.json` 에 들고 10분(`FRESH_S`) 안이면 쓰는 중이다. 글, 이슈 번호, 사람 이름은 받지도 적지도 않는다. | `tests/test_typingmark.py` |
| `web/typing.js` | **글 쓰는 중 신호의 화면 몫**(이슈 #20877)이다. 글 칸에 글자가 들어오면 `GET /fresh?typing=1` 을 20초에 한 번까지 보낸다. 셸 번들과 번들을 안 싣는 문서 셋(`desk`·`stageshell`·`share_page`)에 서고, 통화와 음성 녹음은 도는 동안 `window.wdTyping()` 을 부른다. | `tests/test_typing_js.py` |
| `codestage_facts.py` | **끝남 뒤 단계 재료 모으기**(이슈 #2415)다. 저장소마다 `RepoFacts`(`gather`) — git 조상 판정은 `deploymark.deployed_split` 기억, 배포 저장소는 배포 표·락·미완 표식·안 뜬 사본·이슈 로그 `[배포]` 줄(`tracker.log_lines_like`), push 저장소는 로컬 `origin/<base>` 조상과 reflog push 시각, push 전 게이트는 플러그인 조각 자리 `merge.lane`(답이 없으면 그 칸이 빠진다). 머지 큐 줄 판도 같은 자리를 읽는다(`gate.last` — #2413 판 3). 이슈(`for_issues`)·흐름 행(`for_rows` — `row["code"]`·`row["code_meta"]`)·저장소 행(`repo_rows`)·「전에 끝남 · 아직 못 씀」(`earlier`)마다 `tracker.merge_reqs` 를 한 번 읽어 묶어 잰다(저장소 행 밖은 요청이 있는 저장소만, push 시각 셈은 저장소·origin sha·착지 sha 묶음·창 날짜마다 한 번 기억). 읽기만 한다 — `git fetch`·쓰기 없음. | 이 행, [`console-screens.md`](console-screens.md) 「`/issues` 작업 목록」·「이슈 상세의 코드 줄」 |
| `codestage_view.py` | **끝남 뒤 단계 그림 조각**(이슈 #2415)이다. 상태 아이콘(`state_icon` — 여섯 아이콘을 글자 그대로 부른다), 낱말·꼬리(`word_html`·`tail_html`), 폰 띠(`band_html`), 단계 목록(`pipe_html`), 다음 걸음 링크 줄(`fix_lines`, 실행 단추 없음), 이슈 시트 몸통(`issue_info`), 저장소 시트 몸통(`repo_info`), 이슈 상세의 코드 줄(`now_line`)과 진단의 「코드」 줄(`diag_rows`). 지금 오늘 끝남·전에 끝남·머지·내보내기, 이슈 화면 최근 끝남(`flow_view`), 이슈 상세 머리 줄(`next_view`)이 부른다. CSS 이름은 모두 `cd-`(`shell.css` 끝남 뒤 단계 절). | 이 행 |
| `merge_predict.py` | **등록 전 대기열 충돌 예측**(이슈 #1539)이다. 등록 API 가 같은 저장소의 앞선 열린 요청을 워커가 집는 순서(running 먼저, 그다음 id 순)로 `git merge-tree --write-tree` 로 쌓고 그 위에 내 브랜치를 얹어 충돌 파일·상대 요청을 낸다. 예측이 실패하거나 15초를 넘기면 등록을 막지 않는다. | `merge_queue.py` 절 「등록 전 충돌 예측」 |
| `gatefail.py` | **진 시험 이름 읽기와 다시 돌기**(이슈 #20121)다. `parse` 가 게이트 로그에서 진 (레인, 이름)과 「다 읽었나」를, `rerun` 이 그 시험만 다시 돌아 짐·통과·없음을 낸다. `measure` 는 같은 명령에서 잰 것만 받고, `sort_red` 가 그것으로 진 시험을 이 요청 탓·기준 탓·흔들림·못 잼으로 가른다(이슈 #20837). 머지 워커가 이것으로 정해 빨간 채로 머지하기도 하니, 덜 읽거나 두 가지로 읽히는 것은 다 못 읽은 것이다. 파일 이름(import 에서 진 파일)은 `WATCHDOG_RERUN_COLLECT=1` 을 걸어 모이나로만 재게 한다. 그 표지가 있으면 모이기만 한 파일과 건너뛴 시험은 통과가 아니라 `안 돎`(`IDLE`)이고, 머지 커밋에서는 못 잰 것, 기준에서는 안 진 것이다. main 전체 시험은 그것을 흔들림으로 넘기지 않고 빨강으로 둔다. 손으로 부른 `--rerun` 은 그 표지가 없어 파일 안의 시험을 모두 돈다(이슈 #20728). 진 시험만 다시 도는 명령이 없는 저장소에서는 `failed` 가 로그에서 진 (레인, 이름)을 읽어 두 판을 견준다(이슈 #20837). 레인이 통째로 진 것과 gradle 태스크도 한 건이고, 하나도 못 읽으면 `UNREAD` 다. | 이 행 |
| `redfollow.py` | **여러 번 진 머지 요청의 뒤**(이슈 #20837)다. `after_limit` 이 상한에 닿은 요청을 진단 세션·결정 카드·알림 가운데 어디로 보낼지 정해 이슈 사건으로 적고(설정 `gate.red_end`), `stages` 는 어느 단계까지 갔는지 읽고, `section` 은 진단 세션의 지시문 앞에 앞 실패 목록을 붙인다. `sweep` 은 5분마다 결정 카드를 올리고 답을 처리하고, 풀린 카드를 거두고, `경합:` 요청과 판정 없이 탈이 난 요청을 한 번 다시 줄에 세우고, 아무도 안 맡은 실패에 수리를 띄운다(조건과 순서의 정본은 [`merge-and-deploy.md`](merge-and-deploy.md) 1.2 「진 게이트의 뒤」). 사건은 큐 번호로 찾는다. 이슈를 팀으로 올리면 이슈 번호가 바뀌기 때문이다. | 이 행 |
| `flakyfix.py` | **흔들리는 시험의 이슈를 세션에 맡기고 수리 세션에 알린다**(이슈 #20837). `hand_over(conn, since)` 는 서로 다른 이슈의 요청을 흔든 시험의 열린 이슈에 하루 두 개까지 `판밖발사`·`wait:slot` 을 달아 `batch.resume_on_slot` 이 띄우게 한다(설정 `flaky.launch`, 머지 워커 `--tick` 의 한 단계). `known(conn, repo, names, but=)` 이 진 시험 가운데 열린 이슈(`merge_flaky_issue`)가 맡은 것을 `[(시험, 번호)]` 로 낸다. 머지 워커가 수리 지시문에 싣는다. 이슈를 올리는 것은 `merge_worker._raise_flaky_issue` 다. 맡기는 것은 이슈마다 한 번이다. `owner_of` 는 팀으로 올린 이슈를 팀 번호로 따라가고, `fixed_at` 은 앞 이슈의 고침이 들어간 때를 내어 그 뒤의 흔들림만 세게 한다. `tracker`·`defaults` 만 import 하고 `teampromote` 는 함수 안에서 부른다 | 모듈 docstring |
| `maincheck.py`·`bin/main-check` | **main 전체 시험**(이슈 #20121)이다. main 의 끝 커밋을 임시 워크트리에 펴고 선언의 `gate.all` 로 한 번 잰다. 초록이면 그 커밋을 `bin/publish --push --ref <sha>` 로 발행하고, 빨강이면 첫 부모 줄을 이분 탐색해 탓한 머지를 찾고(`blame`) 수리 이슈를 연다. 같은 커밋은 다시 재지 않는다. 앞서 초록으로 잰 커밋의 발행이 남았으면 새 커밋보다 그 발행을 먼저 한 번 더 한다(`owed`). 진 시험이 10건까지이고 하나씩 다시 돌려 모두 통과하면 초록이다(`SHAKY_MAX`, 결정 20723.2). 그보다 많은 흔들림과 시한 초과는 「못 쟀다」라 기록을 안 바꾸고 세 번 잇달아면 종료코드 2 로 사람을 부른다. 기록은 `~/.watchdog/main-check.json`, 로그는 `~/.watchdog/main-check/<sha 12자리>.log` 30개다. 종료코드와 기록의 칸은 머리말에 있다. 선언에 `gate.all`·`gate.rerun` 이 없는 저장소에서는 2 로 끝난다. | `maincheck.py` 머리말 |
| `mainfix.py` | **수리 이슈 하나**(이슈 #20121)다. main 빨강(`tests`)과 되돌린 배포(`deploy`)마다 칸이 하나이고, 앞 수리 이슈가 열려 있거나 그 머지가 아직 안 들어왔으면 새로 만들지 않는다(`open_fix`). 같은 시험으로 세 번째면 만들기만 하고 띄우지 않고 사람을 부른다. 「인계」로 닫힌 수리 이슈는 열린 후속까지 따라가 본다. 고장이 풀리면 `settle` 이 칸을 비운다. 배포 수리는 횟수도 비우고 시험 수리의 횟수는 7일 남는다(빨강과 초록을 오가는 시험). 만들거나 띄우다 죽으면 다음 부름이 이어 하고, 배포 수리는 `main-check` 가 차례마다 `resume` 으로 챙긴다(손으로 친 배포가 그 커밋을 담고 지났으면 칸을 비운다). 사람이 보류로 둔 수리 이슈는 띄우지 않는다. 두 프로세스가 한 기록에 쓰므로 `update` 로만 고친다. DB 는 읽기 전용으로만 열고 쓰는 일은 관제소 명령이 한다. | `mainfix.py` 머리말 |
| `deployhold.py` | **머지는 먼저, 배포는 전체 시험 초록 뒤**(이슈 #20816, 결정 20816.3·20816.5)다. 빨강이어도 진 시험이 모두 다른 머지 탓이면 푼다(`red_by`). 설정 `gate.full_when` 이 `after` 면 위험 경로를 고친 관제소 머지도 짧은 점검만 받고, 마지막 초록과 떠 있는 배포본 가운데 새것부터 main 끝까지에 위험 경로가 있는 동안 배포를 멈춘다. 끝이 막혔어도 잰 커밋과 그 뒤의 평범한 머지까지는 그 커밋을 꺼낸 클론에서 배포한다(`reach`·`take`). 막는 까닭은 저장하지 않고 계산하며, `setting` 의 `deploy.held` 한 칸에는 멈춘 머지 번호·처음 멈춘 때·전체 시험을 청한 기록만 둔다. 읽는 쪽은 `merge_worker`(패스 끝·5분 점검), `maincheck`(판정 뒤 워커 깨우기), `pcs`(세션의 전체 시험 판정), `merge_queue`(`/merge` 의 멈춤 줄), `merge_settings` 다. | [`merge-and-deploy.md`](merge-and-deploy.md) 1.3 |
| `gatelog.py` | **게이트 로그 보존**이다. `~/.watchdog/merge-gate/<id>.log` 에 남기고(판정 불변, 최신 500장), 뷰어는 `/merge/<id>/log` 다. 도는 동안은 받은 줄을 덧붙인다(`open_live`, 이슈 #1328). 집이 작업자인 저장소의 것은 거울(`mirror/<PC>/merge-gate/`)로 와서 `path` 가 가장 새것을 고른다(이슈 #20676). | `gatelog.py` 절 |
| `gate_stages.py` | **게이트 출력 단계 가르기**(이슈 #1328 D2)다. 게이트 명령으로 갈래를 고르고(`profile_of` — claude·edge), 줄을 받아 단계 사건을 쌓고(`StageParser`), 끝난 로그를 다시 재고(`parse_text`), 받은 시각과 최종 위치를 합치고(`merge`), 첫 실패 줄을 뽑는다(`first_fail_line`). 순수 함수만이다. | 「`gate_stages.py`·`merge_progress.py`」 |
| `merge_progress.py` | **머지 진행 모델**(이슈 #1328)이다. 이슈 머지 띠(`issue_bands`)·게이트 로그 보기(`gate_view`·`read_chunk`)가 읽는 자료를 낸다. 재료는 워커가 남기는 `merge_progress`·`merge_stage` 표다. 그림은 그리지 않는다. | 「`gate_stages.py`·`merge_progress.py`」 |
| `statusline_merge.py` | **상태 줄 머지 칸 수집기**(이슈 #1862)다. 도는 머지 요청의 진행률 재료와 게이트 장비 부하(1분 loadavg ÷ 코어 · 게이트 몫 CPU)를 캐시 JSON(`$XDG_RUNTIME_DIR/claude-statusline-merge.json`) 하나에 쓰고, DB 에는 쓰지 않는다. 관제소 화면도 `read_cache` 로 읽는다 — 머지 큐 줄 판의 「장비」 부하(#2413 판 3, 신선도는 그리는 쪽이 `PREV_MAX_SEC` 로 가른다). 원격 게이트 장비 이름은 `remote_host_names`. | 모듈 머리말 |
| `repos.py` | **저장소 등록부**(팀 콘솔 P1, 이슈 #1153)다. 표 `repo`·`executor_repo` 를 읽고 쓰는 곳이 이 파일 하나다. 등록·해제·기본 저장소, 실행기별 폴더 묶기(`bind`), 선언 읽기와 검증(`read_manifest`·`validate_manifest`), 폴더 신뢰(`trusted`), 탐침(`probe`), 머지 명세 조립(`spec_of`), 발사 자리 고르기(`launch_cwd` — 못 풀면 `NoLaunchRepo` 로 거절, 이슈 #1155)를 한다. 선언 작업을 읽을 검증된 사본(`manifest`)과 이슈가 속한 저장소 고르기(`repo_key_for`)도 여기다(이슈 #1155). `repo_key_for` 는 이슈 태그 `repo:<키>` 를 프로젝트 기본보다 먼저 보고, 둘 다 없으면 빈 키(「안 정함」)를 낸다 — site 기본으로 떨어지지 않는다(이슈 #1709, #20179). 세션이 새로 등록하는 이슈에 그 태그를 정해 주는 것은 `resolve_new_repo` 다(이슈 #2005) — 부모나 묶인 이슈의 태그를 잇고, 못 정하면 `--repo` 를 묻는다. 이슈 없는 발사는 부른 쪽이 `repo=` 로 밝힌 저장소나 「저장소 없음」(`repo:none`)의 중립 작업 폴더에서 뜨고 사이트 기본 저장소로 가지 않는다(이슈 #20179). 등록이 0 이면 머지 저장소 행도 0 이다. | `repos.py` 절 |
| `repo_state.py` | **저장소 판정**(이슈 #20028)이다. 등록된 저장소마다 세션·머지·push·배포·코드 가운데 무엇이 되고, 안 되면 왜이고 무엇을 하면 되는지를 낸다. `collect` 가 DB 와 파일에서 재료를 한 번에 모으고 `judge` 가 그 재료만으로 정한다. git 을 부르지 않고 DB 에 쓰지 않는다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `repo_add.py` | **저장소 더하기·폴더 묶기·다시 켜기·끄기의 서버 몫**(이슈 #20028 판 3)이다. 등록된 폴더 옆의 git 폴더를 찾고(`find`·`look`), 더하면 사람 없이 돌 일을 `repo_state` 의 판정으로 미리 보이고(`preview`), 사람이 확인한 그대로 한 트랜잭션으로 쓴다(`commit`). 끄기는 `off_facts`·`turn_off`. 그리지 않고, 표는 `repos` 의 함수로만 쓴다. | 「`repo_add.py`」 |
| `rules.py` | **규칙 화면 재기**(이슈 #20293)다. 저장소 키 → 공통 몫·저장소 몫(겹과 문제 여섯 종류). 파일 읽기와 git 한 줄 조회만 하고, 바뀌지 않은 파일은 (실경로, mtime_ns, 크기) 기억으로 다시 안 읽으며 커밋 시각은 (뿌리, HEAD, 상대 경로)로 기억한다. `cached` 가 캐시(TTL 600초, SWR)를 거친다. 시험 env `WATCHDOG_RULES_HOME`·`WATCHDOG_RULES_DEPLOY`. 아무것도 쓰지 않는다. | [`console-screens.md`](console-screens.md) 「규칙 `/rules`」·`specs/2026-12-11-rules-view-20293-design.md` |
| `rules_page.py` | **`/rules` 화면과 `/rules/list` 조각**(이슈 #20293)이다. `rules.measure` 결과를 HTML 로 옮기기만 한다. 행은 `rowpanel`, 스타일 `web/rules.css`, 스크립트 `web/rules.js`. 판 2 부터 맡기기 폼·「맡김」 알약·숨은 입구 줄(`entry-*`)도 그린다(알맹이는 `rules_fix.py`, 10초 유예·보낸 뒤 카드는 `rules.js`). | [`console-screens.md`](console-screens.md) 「규칙 `/rules`」 |
| `rules_fix.py` | **규칙 화면 맡기기의 알맹이**(이슈 #20293 판 2)다. 맡기기 이슈의 표지·제목·본문(`plan`), 미리 채우는 글(`prefill`·`audit_prefill`), 맡길 곳(`owner_for`·`add_owner`)을 정하고, 표지로 「맡김」을 읽고(`marks`·`marks_safe`), `POST /rules/fix` 를 받아(`handle_post` — 칸 → 범위 → `rules.cached` → `plan` → `issues.create_core` → 설정 `rules.fix_launch` 가 「띄운다」면 `launch_new`, 점검은 조사 모드) 이슈를 만든다. 주인은 폼이 아니라 재기 결과 줄의 `owner` 에서만 읽고, 저장소 키·`~/git/` 글자를 적지 않는다(새 핵심 파일 그물 `tests/test_layer_boundary.py`). 규칙 파일을 쓰지 않는다. 거절은 `Refuse`(400 칸·404 재기에서 못 찾음·409 맡길 곳 없음). | [`console-screens.md`](console-screens.md) 「규칙 `/rules`」 「맡기기(판 2)」 |
| `repos_page.py` | **`/repos` 저장소 화면**(이슈 #20028)이다. `repo_state` 의 판정을 행과 판으로 옮기기만 한다. 본문(`content`)은 화면, 점검 답(`handle_check`, `POST /repos/check`), 쓰기를 마친 답(`repos_steps`)이 같이 쓴다. 스타일은 `web/repos.css`, 스크립트는 `web/repos.js`. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `update_page.py` | **`/update` 업데이트 화면**(이슈 #20310, 「지금 업데이트」 단추·확인 창·진행·실패 꼴은 #20311)이다. `updateinfo` 의 값을 머리 상태 한 줄·버전 표·업데이트 기록으로 옮기고, 화면 몫만 더 읽는다(팀 서버 줄 `teamver.state`, 세션 플러그인 줄 `installed_plugins.json`, 배포 락, 「지금 업데이트」 실행 기록 `updaterun`, (A)의 공개 발행 축 나눔). 망에 닿는 곳은 화면을 열 때의 `cached_or_check(600)` 하나이고 「업데이트 확인」(`handle_check`, `POST /update/check`)은 (B)에서만 `check_now` 를 부른다. 스타일은 `web/update.css`, 스크립트는 `web/update.js`. 팀 갈래의 장면별 머리·버전 표 줄·확인 창 글·「업데이트 기준」은 `update_team.py` 가 짓고, 어느 장면인지는 `updateinfo.team_case` 하나만 고른다. 다시 켜기에서 90초 넘게 답이 없으면 `update.js` 가 함께 실린 `stuck` 꼴로 바꿔 그린다. | [`console-screens.md`](console-screens.md) 「`/update` 업데이트」 절 |
| `update_team.py` | **`/update` 화면의 팀 갈래 몫**(이슈 #20574)이다. 장면 이름(`updateinfo.team_case`)을 글로 옮긴다 — 머리 한 줄과 둘째·셋째 줄(`head`), 버전 표의 「이 관제소」·「팀 버전」 두 줄(`rows`), 확인 창의 「하는 일」(`confirm_how`), 설치 전 발행 기록을 뺄 까닭(`hidden_note`)과 기록 필터의 빈 글 꼬리(`known_until`), 실패 뒤 다시 시도할 수 없을 때의 줄(`stay_line`), 공개 설치 둘에 서는 「업데이트 기준」 묶음(`basis_html`). 장면을 새로 가르지 않고 망·git·DB 에 닿지 않는다 — 재료는 모두 `update_page.collect` 의 값이다. 문구와 판단의 정본은 시안 `decisions.md` 다. | [`console-screens.md`](console-screens.md) 「`/update` 업데이트」 절 「팀 갈래의 장면」, `tests/test_update_team.py` |
| `repos_steps.py` | **저장소 더하기·폴더 고르기·끄고 켜기·프로젝트 기본의 걸음 화면과 길**(이슈 #20028 판 3·4)이다. 폴더 찾기, 확인, 끄기 확인, 프로젝트 기본 고르기를 그리고 `POST /repos/find`·`preview`·`add`·`bind`·`enable`·`off`·`disable`·`project`·`default` 의 몸통(`handle`)이다. 무엇이 되는지는 `repo_add` 의 답을 옮긴다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `repo_pick.py` | **저장소 고르기 공용 부품**(이슈 #20028 판 2)이다. 이슈 하나가 어느 저장소 폴더로 풀리는지(`resolve`·`state`)를 `repo_state` 의 판정에 맞춰 풀고, 라디오 목록(`options`), 띄우기 줄(`launch_line`), 그 줄과 목록을 묶은 접이(`fold`), 못 띄우는 까닭(`blocked`), 이슈의 고르기 폼(`form`)으로 옮긴다. 이슈 상세·기술지원 시작·인박스·맡길 거리·저장소 화면이 같이 쓰고 그 화면들을 import 하지 않는다. 저장은 `repos.pick`(`POST /issues/<N>/repo`). 스타일은 `web/repopick.css`, 스크립트는 `web/repopick.js`(누르면 저장하고 `[data-rk-part]` 자리를 다시 그린 뒤 되돌리기 10초). **「안 정함」 이슈를 띄우는 판**(이슈 #20179 판 5 작업 4)은 `launch_pick`(재료 — 미리 고르기는 `ui.shown_scope()`, 제안은 줄 표지만)·`launch_radios`(칸 `repo`)다. `next_view.launch_ctx` 가 `ctx["pick"]` 에 담고, 머리 줄 아래 칸(`_where`)은 라디오를 `form="nxl-<N>"` 로 머리 줄 띄우기 폼에 달고 접이(`issues.launch_fold(pick=)`)는 폼 안에 둔다. 미리 고른 것이 없으면 단추가 「저장소를 고르면 띄운다」로 잠기고(`data-pick-lock`) 라디오를 고르면 `repopick.js` 가 푼다. 같은 화면에서 보는 저장소가 바뀌면(`wd:scope`, 이슈 #20179 판 6 작업 3) `repopick.js` 가 `launch_pick` 과 같은 규칙으로 미리 고름·잠금·줄 글을 다시 맞추고, 사람이 이미 고른 판(`data-lp-mine`)은 건드리지 않는다. 서버는 `issues._pick_on_launch` 가 발사 앞에서 `repos.pick(where="띄우기에서 골랐다")` 로 꼬리표를 붙이고(이미 정해진 이슈는 무시, 거절이면 안 띄움) `handle_session_launch`·`handle_session_json` 이 부른다. **「저장소 없음」 줄·머지 잠금·어긋남 줄**(이슈 #20179 판 5 작업 6)은 `options` 의 `no_repo`(기본 켬 — 프로젝트 기본의 `repos_steps` 와 기술지원 시작은 `no_repo=False`)·`neutral()`(중립 작업 폴더의 판정)·`state` 의 `merge`(`repos.merge_queued_repo` — 머지 요청이 선 줄이면 `locks` 가 모든 줄을 잠그고 `merge_note` 가 「머지 요청이 X 줄에 있다 — 끝나거나 빼고 바꾼다」를 말한다)·`mismatch`(`mismatch_note` — 「제목은 X — 꼬리표가 정본이다」와 「맞다」 폼)다. 「맞다」는 `handle_post` 의 `confirm=1` 갈래(`_confirm`)가 `[저장소 확인] X 맞다` 로그 줄을 남긴다(값은 서버가 지금 꼬리표에서 읽는다). `options` 의 `chips`(줄 이름 옆 「제안」 표지)·`form`(라디오를 딸린 폼에 잇기)은 고르는 판과 띄우기 판이 쓴다. | [`console-screens.md`](console-screens.md) 「어느 저장소 폴더에서 뜨나」 |
| `repo_suggest.py` | **「안 정함」 이슈의 저장소 제안과 꼬리표·제목 어긋남 규칙의 정본**(이슈 #20179 판 5)이다. `named(title, labels)`(제목에 든 등록 저장소 이름, 긴 이름 먼저 지운다)·`table(keys)`·`suggest(tags, title, table)`(꼬리표 일치가 먼저, 그다음 제목 낱말 — 화면이 짚기만 하고 고르지 않는다)·`mismatch(tag_key, title, labels)`(꼬리표 저장소와 제목이 어긋나 보이는 이슈의 제목 쪽 저장소, r1 판단 37). 표는 사이트 설정 `[repo_suggest.<키>] tags·words` 이고 기본값은 빈 표다(#1050 — 사람 낱말은 사이트 설정에 둔다). 「맞다」로 닫은 것은 이슈 로그 줄 `[저장소 확인] X 맞다`(`CONFIRM_PREFIX`·`confirm_text`)이고 `confirmed_ids`·`has_confirm` 이 읽어 어긋남 셈에서 뺀다. 목록은 `facts(conn, ids)` 로 이슈 덩이당 질의 한 번 + 「맞다」 로그 한 번에 `{tag, sug, mis}` 를 읽는다(꼬리표가 없으면 제안, 있으면 어긋남만 본다 — `flow_view._repo_view`·`repo_ctx` 가 부른다). | — |
| `repo_panel.py` | **「안 정함」 정리 칸의 고르는 판 조각**(이슈 #20179 판 5 작업 3)이다. `render(conn, iid, token)`·`render_fragment(token, iid)` 가 이슈 하나의 판(제목·제안과 까닭·라디오·「이슈 열기」·「방금 정한 것」 자리·「고르면 다음 이슈로」 끄개)을 지어 `GET /issues/<N>/repopanel` 이 낸다. 라디오는 `repo_pick.options`(잠금·팀 꼬리·「저장소 없음」 줄 그대로)이고 제안(`repo_suggest.suggest`)은 줄에 「제안」 표지만 달고 `data-rp-sug` 로 스크립트가 그 줄에 포커스를 준다(고르지 않는다). 꼬리표가 있는 이슈(어긋남 절의 행)는 `data-rp-kind="mis"` 이고 지금 저장소 줄을 다시 고르면 「맞다」(`confirm=1`)다. 저장은 판이 아니라 `POST /issues/<N>/repo`(`where` 칸 `sort`·`mis` 를 `repo_pick.WHERE_PANEL` 의 로그 글로 바꾼다)가 하고, 「고르면 다음 이슈로」는 사람 설정 `repo.pick_advance`(`defaults.SPECS`, 끄개가 `/settings/save` 부분 POST 로 같은 값을 바꾼다)다. 스크립트 `web/repopanel.js` 는 이슈 목록 세 보기가 `flow_view.panel_scripts()` 로 싣고(저장·답 읽기는 `web/repopick.js` 의 `wdParts.post`·`outcome`, 고르기·되돌리기는 내 쓰기 표 `wdFresh.mine`/`adopt` 를 받아 제 쓰기가 「새 변경」 띠로 안 돌아온다 — 판 6 작업 4), 행 누름·Enter 가 판을 열고(데스크톱은 행 아래 `.rp-pop`, 폰은 `esqSheet`) 숫자 키·Enter·`Ctrl z`(알림이 떠 있는 동안만)·Tab 가두기를 창 캡처에서 먼저 받는다. 작업 목록 30초 갱신(`flow.js` `busy`)은 판이 목록 안에 있는 동안 갈지 않는다. | — |
| `scope.py` | **보는 저장소 낱말과 기기 쿠키**(이슈 #20179 판 4)다. 사람이 보는 낱말(등록 키·`none`·`undecided`·`all`)과 범위 키(등록 키·`repos.NO_REPO`·「안 정함」 빈 글·전체 None)를 잇고(`word_of`·`parse`), 쿠키 `wd_repo_<콘솔 포트>`(`cookie_header` — 400일, 「전체」는 `Max-Age=0`)와 요청 들머리의 판정(`entry` → 기억한 값, 주소 `?repo=` 의 잠시 보기·`PEEK_ALL`)을 든다. `console.Handler._bind_scope` 가 `ui.set_scope` 로 심고 `ui.scope()`·`ui.peek()`·`ui.shown_scope()`(잠시 보기가 이긴다)로 읽힌다 — 숫자는 `scope()`, 본문은 `shown_scope()`. `POST /scope`(폼 `repo`·`token`, 204 + `Set-Cookie`, 토큰이 틀리면 403, 모르는 낱말 400, 사외 길 409 — 중계가 쿠키를 떼므로 받아도 안 남는다, 감사 줄은 거절에만)가 쓴다. **사외 길(이슈 #20179 판 6)은 주소 `repo=` 가 탭의 기억이다** — `entry` 가 그 질의(없으면 같은 출처 Referer, `relay_tab`·`referer_word`)를 기억 값으로 읽고 잠시 보기는 세우지 않는다. 「전체」는 `repo=all` 이다. `repo=` 를 다른 뜻으로 읽는 경로(`OTHER_REPO` + 플러그인이 `add_other_repo` 로 더한 것, `other_repo`)와 POST 동작 경로(`action_repo`)는 탭 범위를 `wdscope=` 로 싣는다(`_tab_key`). 되돌려 보내기 주소에 탭 범위를 잇는 것은 `carry_url`, 한 저장소 일을 가리키는 알림 주소에 `repo=<낱말>` 을 잇는 것은 `list_url` 이다. 등록 키가 낱말 `all`·`undecided` 와 같으면 고를 수 없다. 범위 이름은 `name(key)` 하나(전체·저장소 없음·안 정함·폴더 모름·등록 `label`)이고 표시줄·고르개·이름 칸이 함께 쓴다. `names(reply)` 는 `/menu-counts` 답에 나온 범위 키의 이름 표(`nm`)다. | 「보는 저장소」 절 |
| `scope_picker.py` | **보는 저장소 고르개의 판**(이슈 #20179 판 4)이다. `GET /scope/picker` 가 줄(전체·등록 저장소·저장소 없음·안 정함)마다 열린 이슈 수·손댈 것 배지·줄 정지·문제 n·「팀」을 단 조각을 낸다(`render`). 「다른 저장소 n」의 식 `other_count`(이슈·결정 두 칸 `n - by[s]` 합)도 여기 있다. 메뉴 셈 손잡이 `MENU` 는 콘솔이 꽂는다. | 「보는 저장소」 절 |
| `web/scope.js` | **보는 저장소 스크립트**(이슈 #20179 판 4)다. `window.wdScope`(`open`·`change`·`isOpen`·`follow` — 다른 칸을 따라가기, POST 없이 이름 갈기와 다시 받기·`mirror` — 셸 문서 맞추기, 판 6 작업 3)가 고르개 판(데스크톱 겹판·폰 셸 시트)·`POST /scope`·바꾼 뒤 다시 받기·실패면 되돌리기를 맡고, `a[data-scope-to]` 누름과 잠시 보기(링크 잇기·`Esc`·판에서 고름이 끝냄)도 한다. 바꾸면 `wd:scope`(`{word, name, by}`)를 쏜다. 사외 길(`<html data-relay-scope>`, 판 6 작업 2)에서는 POST 없이 주소를 갈고(`relaySet`) 같은 출처 링크·GET 폼·GET `fetch`·`__off` 이동에 탭 범위를 잇는다(`carryAll`·`relayKey` — SKIP 경로는 `wdscope=`). 순수 판정은 `pure` 에 모았다. 드로어 바로 뒤에 서는 자산(`ui.SCOPE_JS`)이고, 사외 길 문서는 머리에서 먼저 싣는다(`ui.base_head`). | 「보는 저장소」 절 |
| `web/repos.js` | 저장소 화면 스크립트(이슈 #20028)다. 점검(한 곳, 모두)을 보내 그 행과 열린 판만 바꾸고, `#repo-<키>` 로 판을 열고, 판의 「명령 복사」를 클립보드에 담는다. `ui.ROWPANEL_JS` 뒤에 `ui.REPOS_JS` 로 실린다. | [`console-screens.md`](console-screens.md) 「`/repos` 저장소」 절 |
| `myreq.py` | **내 글 공용 조각**(이슈 #20161)이다. 글 다듬기(`clean`), 결정 답이 사람이 친 글인가(`typed_answer`), 인계 사슬 끝(`chain_path`), 모든 이슈의 보내기 전 글(`unsent`). 읽기만 한다. 「내 요청」 화면(`/requests`)은 이슈 #20558 로 걷었다. | [`console-screens.md`](console-screens.md) 「내 요청」 칩 |
| `widefind.py` | **이슈 목록 거르기 칸의 내 글 맞춤과 끝 층 재료**(이슈 #20525)다. 칸 글의 낱말마다 내 글(보낸 글·결정에 친 답)이 간 이슈를 읽고(`load_said` → `Said`, 행 아래 한 줄은 `Said.line_for`), 본문 색인 네 갈래(이슈 본문·기록·리포트·세션 대화)에서 맞은 이슈를 모은다(`body_hits` → `Body`). 읽기만 한다 — 트래커에 쓰지 않고 색인을 짓거나 고치지 않는다. 그리기는 `flow_view.said_html`·`body_section` 몫이다. **「내 요청」 칩**(이슈 #20525 판 2)의 재료도 이 파일이다 — `load_asked(conn)` 이 {이슈 번호: 그 이슈로 간 내 글의 가장 늦은 때}를 읽고(글 → 간 이슈 부분 `_reach` 를 `load_said` 와 같이 써 모집단이 갈리지 않는다, 친 결정 답 판정은 `(결정 id, 답 글)` 열쇠의 모듈 메모 `_TYPED`), 만든 순 보낸 순과 켜진 칩의 이슈 집합이 된다. | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」(`/issues` 작업 목록) |
| `nearfind.py` | **이슈 목록 필터 칸의 제목 층 재료**(이슈 #20645)다. 목록에 행이 없는 끝난 이슈와, 조사·띄어쓰기가 달라 글자 그대로는 안 맞는 이슈를 급 차례로 찾는다(`find` → `Near`). `look` 이 본문 층(`widefind.body_hits`)과 낱말 일부만 맞는 층까지 한 번에 읽어 서로 안 겹치게 한다. 검색 창의 「이슈」 탭과 「화면 안」 목록 이슈도 `find` 를 쓴다(`searchstream._issue`·`_here`, 이슈 #20646). 목록 행을 거르는 규칙(`tracker.filter_match`)은 안 바꾼다. 읽기만, 화면 글은 `flow_view.near_section`·`part_section` |
| `web/unsent.css` | **보내기 전 묶음의 모양**(이슈 #20525 판 2)이다. 이슈 화면 세 보기의 「내 요청」 칩 묶음(`div[data-unsent-box]`)이 싣는다(`ui.UNSENT_CSS`) — `.rq-pres`·`.rq-pre`·`.rq-predet` 와 안에서 쓰는 `.rq-*` 규칙이 `web/myreq.css` 에서 옮겨 왔고, `.rq` 조상이 세우던 변수(`--rq-row`·`--rq-ctl`·`--rq-sel`)는 `[data-unsent-box]` 가 같은 값으로 세운다. 묶음은 목록 조각으로 나중에 오므로 세 쪽이 칩과 상관없이 늘 싣는다. 색은 셸 토큰만이다. | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」 |
| `web/talksched.js`·`web/issuefind.js`·`web/flow.js`·`web/madelist.js` | **「내 요청」 칩 켜고 끄기와 묶음**(이슈 #20525 판 2 작업 3)이다. `issuefind.js` 가 `wd:fmenu` 의 `asked` 를 받아 주소·링크·고르기 값을 고치고 세 보기의 서버 조각을 받아 갈아 끼운다(받는 동안 뿌리 `aria-busy`, 못 받으면 되돌리고 알림, 마지막 누름이 이긴다). `flow.js` `fq()` 와 `madelist.js` 는 30초 갱신·다음 덩이 받기에 `asked=1` 을 싣고, `talksched.js` 의 묶음 줄 펴기(`bindReq` 를 `[data-unsent-box]` 에도 건다)는 갈린 새 묶음에 다시 붙는다. | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」 |
| `tests/live/asked_seed.py` | **「내 요청」 칩 하네스의 씨앗**(이슈 #20525 판 2 작업 4)이다. 사본 트래커를 새로 짓는다 — 내 글이 간 이슈 일곱(인계로 닫힌 이슈와 끝 이슈, 끝난 이슈, 글로 만든 이슈, 번호와 보낸 때 차례가 어긋나는 짝)과 안 간 이슈 다섯, 보내기 전 글 둘(임시저장·예약). 환경변수 `WATCHDOG_TRACKER_DB`·`WATCHDOG_SEARCH_DIR` 를 **관제소 모듈을 import 하기 전에** 확인하고 없거나 `~/.watchdog` 안이면 rc 2 로 거절한다. 번호와 기대는 `$T/ids.json` 으로 낸다. 검색 색인은 짓지 않는다. | `tests/live/README.md` |
| `tests/live/issue-asked.mjs` | **「내 요청」 칩 라이브 하네스**(이슈 #20525 판 2 작업 4)다. 세 보기 × 폭 1280·390(터치)에서 칩 켜기 전후 행 번호, 만든 순 보낸 때 순, 묶음 자리와 펴기, 새로 고침·보기 바꾼 뒤 유지, 끄면 처음 목록, 가로 넘침 0 을 재고 칩을 켠 화면을 캡처한다. 라이브 8097 은 거절한다. 돌리는 법은 하네스 머리말이다. | [`console-screens.md`](console-screens.md) 「도구줄과 거르기 칸」 |
| `bin/repo` | **저장소 등록부 CLI**(이슈 #1153)다. `add`·`list`·`show`·`check`·`enable`·`disable`·`set-default`·`redirect` → `POST /api/repos/<동작>`(`console._post_api_repos` → `repos.handle_api`, 헤더 토큰, 응답 JSON). DB 를 열지 않는다. `disable` 은 행을 지우지 않는다. 종료 코드는 0 성공, 1 실패(`check` 는 선언이 정상이 아니어도 1), 2 인자 오류다. `bind <체크아웃 경로>` 는 `origin` 주소를 `owner/name` 으로 줄여 등록된 저장소를 찾고 그 뿌리를 `local` 실행기에 묶는다(옛 `bin/executor repo`, 이슈 #2294). | `repos.py` 절 |
| `work.py` | **일 표와 내장 실행기**(팀 콘솔 P1, 이슈 #1153)다. `run(kind, payload)` 가 같은 프로세스에서 처리기를 직접 부르며 그 과정을 `work` 표에 적는다. 일 종류는 닫힌 목록(`KINDS`)이고 목록 밖이나 처리기 없는 종류는 `refused` 다. started 임대는 종류마다 길이를 받고(`lease_sec`), 결과를 모르게 된 일은 `uncertain` 으로 내려 재거나 사람이 푼다(`expire`·`orphan`·`open_rows`·`settle`, 이슈 #1155). | `work.py` 절 |
| `repo_jobs.py` | **저장소 선언 작업 해석과 `command` 처리기**(팀 콘솔 P2, 이슈 #1155)다. 선언의 `[[jobs]]`·`[[on.merge]]`·`[[on.push]]` 를 `Task` 로 풀고(`tasks_of`·`find`, 요일은 `parse_dow`), `work` 의 `command` 일을 처리한다(`run_command`). 배치 표를 모른다. 행 만들기와 발사는 `batch.py` 가 한다. | `repo_jobs.py` 절 |
| `claudedirs.py` | **계정 문맥**(이슈 #1163)이다. 세션을 읽고 다루는 코드(등록부, 세션 기록, jobs, `claude agents`·`stop`)가 어느 Claude 계정 디렉터리(`CLAUDE_CONFIG_DIR`)를 볼지 이 스레드에 매단다(`account`). 루트 함수는 시험용 env, 계정 문맥, `~/.claude` 순으로 고르고, 문맥 안의 발사 argv 에는 `CLAUDE_CONFIG_DIR=<디렉터리>` 한 낱말이 붙는다(`env_prefix`). `project_slug(경로)` 는 저장소 경로를 Claude 프로젝트 디렉터리 이름으로 바꾼다(규칙 화면이 프로젝트 메모리 폴더를 찾는다, 이슈 #20293). 문맥을 열지 않으면 동작이 그대로다(이 문맥을 열던 무인 계정 풀은 이슈 #2294 에서 걷었다). 다른 관제소 모듈을 import 하지 않는다. | 없음 |
| `oauthusage.py` | **Claude OAuth 사용량 읽기와 읽기용 사슬 갱신**(이슈 #1163)이다. 개인 `claude_usage.py` 의 몸통을 핵심으로 옮겼고, 개인 층이 이것을 import 한다(반대 방향은 없다). 사용량(`read_usage`)과 계정 uuid(`profile_uuid`)를 읽고, 갱신해도 되는 사슬만 같은 파일에 되쓴다(`ensure_token`, 파일 옆 잠금). Claude Code 가 쥔 사슬은 `read_only=True` 로 읽기만 한다. | 없음 |
| `worktree_archive.py` | 머지된 **워크트리 백업**(이슈 #113)이다. `safe_to_remove` 가 네 조건을 다 통과해야 제거를 허락한다. 경로 존재, HEAD=등록 브랜치, 그 워크트리로 도는 dev 슬롯 없음(`bin/dev-ls`, 확인 안 되면 거절), 미머지 커밋 없음이다. 하나라도 실패하면 백업만 하고 워크트리는 남긴다. 다른 세션이 갈아탔거나 커밋이 안 올라간 경우를 안전 쪽으로 접는 것이다. | `worktree_archive.py` 절 |
| `worktree_procs.py`·`bin/worktree-procs` | **지운 워크트리에 남은 프로세스 거두기**(이슈 #1635)다. cwd 가 `… (deleted)` 로 끝나고 경로에 워크트리 마디가 든 같은 사용자 프로세스 중 **주인 없는 고아**(부모가 init·사용자 systemd)만 SIGTERM → 3초 → SIGKILL 로 거둔다. 세션(`KEEP_COMMS` — `claude` 와 API 구동기의 `bwrap`·`opencode`), 주인이 있는 것(터미널 셸 등), 명령줄이 살아 있는 바깥 디렉터리를 가리키는 것(`watchdog serve` 의 8120 서버)은 사유와 함께 남긴다. 단 프로그램 자체가 그 지운 워크트리에서 온 것(진입 스크립트가 워크트리 안이거나 `python -c`, `runs_worktree_code`)은 바깥 디렉터리가 있어도 거둔다 — 사본 콘솔의 잡 임시 폴더·증거판 캐시는 제 상태 자리라 쓸모의 증거가 아니다(이슈 #20264, 50일 묵은 사본이 미리보기 8100 을 쥐었다). 그 워크트리에 Claude 세션이 아직 있으면 남긴다. 머지 큐가 워크트리를 지운 직후(`_reap_worktree_procs`, 이슈 로그 `[워크트리 프로세스]`)와 매 tick(`sweep_stray_procs`, 손으로 지운 워크트리까지)에 돈다. CLI 기본은 목록, `--reap` 이 거둔다. 시험은 conftest 가 `WATCHDOG_PROC_ROOT` 를 없는 경로로 돌려 진짜 /proc 를 안 본다. | 없음 |
| `state_backup.py`·`bin/backup-state` | **상태 저장소 야간 백업**(이슈 #531)이다. 담는 것은 `tracker.db`(sqlite backup API, WAL 포함 일관 스냅샷), 본문 트리 여섯(`files`, `reports`, `meetings`, `memos`, `quick`, `project-files`)이다. 목적지는 원본과 다른 물리 디스크 `/srv/watchdog-backup/<날짜>` 다(`/dev/sda2`, 원본은 `/dev/nvme0n1p1`). 보존은 `KEEP_DAYS`=14 이고 하루치는 144MiB 다(`du -sb` 151,029,871B, 2026-09-13 실측). 캐시는 담지 않는다. 12GB 중 운영 데이터는 그 144MiB 뿐이고 나머지는 재생성된다. `backup-state.timer`(매일 04:00)가 돌린다. 자리는 site.toml `[backup] dir`(`BACKUP_DIR`)이고, 비면 백업이 꺼진다. 그때 `backup()` 은 거절하고 `bin/backup-state` 는 「백업 꺼짐」 한 줄과 0 으로 끝난다(이슈 #1051). | `state_backup.py` 절 |
| `copystate.py` | **사본 상태 파일**(이슈 #20676)이다. `~/.watchdog/console-copy/state.json` 에 회차의 시작·걸음·끝과 마지막으로 다 된 때, 비밀값을 놓은 도장을 적는다. 보내는 쪽이 쓰고 설정·PC 화면과 `selfcheck` 가 `status()` 로 읽는다. 40분(첫 사본 6시간) 늦음 문턱도 여기 있다. | [`deploy.md`](deploy.md) 「사본 PC」, [`monitoring.md`](monitoring.md) |
| `wipsnap.py` | **떠 두기**(이슈 #20676)다. 워크트리의 커밋 안 한 변경을 `refs/wip/<PC>/<워크트리 id>` 에 커밋으로 뜬다. 세션의 인덱스·HEAD·파일은 건드리지 않는다. 관제소 PC 는 사본 배치가, 작업자 PC 는 `feeder.py` 가 90초마다 부른다(그 PC 의 저장소에 ref 가 선다). | [`deploy.md`](deploy.md) 「사본 PC」 |
| `consolecopy.py`·`bin/console-copy` | **사본 보내기**(이슈 #20676)다. 설정 「사본을 둘 PC」의 PC 에 DB·상태 트리·저장소·증거·대화 기록을 보내고 비밀값은 명령으로 놓는다. 배치 잡 「사본 보내기(10분마다)」가 자식 유닛으로 띄운다. | [`deploy.md`](deploy.md) 「사본 PC」 |
| `consolecopy_restore.py` | **사본 되살리기**(이슈 #20676)다. 표준 라이브러리와 git 만 쓰는 한 파일이고 사본 PC 에도 함께 놓인다. 워크트리 하나나 콘솔이 읽을 자료 전체를 세운다. | [`deploy.md`](deploy.md) 「사본 PC」 |
| `retention.py`·`retention_page.py` | **보관 정책 대장**(이슈 #2325)이다. 지우거나 옮기는 자리를 핵심 내장(실행기 상수를 그 자리에서 읽는다)·플러그인 등록(`reg.retention`)·사이트 설정 `[retention.places.<키>]` 셋에서 모으고, 배치 잡 `retention-measure`(매일 05:10, 자식 유닛)가 자리마다 `du` 크기·가장 오래된 것의 나이와 대장 밖 큰 자리를 재 `~/.watchdog/retention/measure.jsonl` 에 하루 한 줄 남긴다. 상한 초과·정리 잡 꺼짐/실패/오래 안 돎·대장 밖 큰 자리를 전이 때만 알리고(상태는 `retention-state.json` 따로), 측정이 멎은 것은 자체 점검 `retention_measure` 가 잡는다. 이름으로 맞는 형제 폴더 여럿은 코드 전용 칸 `members`(핵심·플러그인만, `CLEAN_API` 2)로 한 자리로 잰다. 화면은 `/retention` 「보관 현황」(읽기만). 아무것도 지우지 않는다. | [`monitoring.md`](monitoring.md) 「보관 정책 대장」·[`console-screens.md`](console-screens.md) 「보관 현황 `/retention`」 |
| `retention_clean.py` | **보관 현황에서 비우기**(이슈 #20485)의 몸통이다. 재기(`retention-plan`, soft)는 목록 파일을 쓰고 재기 자식 유닛을 띄우고, 지우기(`retention-clean`, hard)는 기록 파일에 번호와 시작 줄을 잡은 뒤 지우기 자식 유닛을 띄운다. 지우는 것은 자리 실행기(`clean["apply"]`)가 항목마다 기준을 다시 재 하고, 이 모듈은 목록·기록 파일과 유닛만 다룬다. | 아래 「`retention_clean.py`」 절 |
| `retention_clean_page.py`·`web/retention_clean.js` | **보관 현황 비우기의 화면**(이슈 #20485)이다. 목록 `/retention/clean/<키>/<목록 id>`(재는 중·목록·10분 지남·멈춤·꺼짐, 이미 쓴 목록은 그 기록으로 302)과 기록 `/retention/cleaned/<번호>`(지우는 중 → 결과, 중간에 멈춤·돌아옴), 확인 화면의 몸통 `confirm_page` 를 그린다. `retention_clean` 의 파일을 읽기만 한다. | 아래 「`retention_clean_page.py`」 절 |
| `timers.py` | **이 기계의 systemd 타이머 몸통**(이슈 #20223 판 2)이다. 허용 목록은 핵심 여섯(`CORE_TIMERS`: 엔진 넷은 보기만, 이슈 알림·상태 백업은 켜고 끄기)과 플러그인이 `reg.timer(유닛, 한글 이름, kind=user\|system, owner=)` 로 코드에 등록한 것(`plugin_registry.TIMERS`, 헤드리스 종류 `"timers"`)이다 — 화면 글은 명령이 되지 않는다. 상태는 `systemctl show` 를 한 번에 여러 유닛 물어 읽고(블록은 빈 줄, 같은 키 여러 줄은 목록) 다음·지난 시각은 `list-timers --all --output=json` 한 번이며, `judge` 가 missing·unknown·off·running·fail·on 과 마지막 결과(ok·fail·none)를 가른다(`LoadState=not-found` 는 없음, 반쪽 값은 못 읽음). 캐시 `~/.watchdog/timers-cache.json`(`refresh`)과 끈 기록 `~/.watchdog/timers-off.json`(`act` 의 끄기가 먼저 쓰고 켜기가 지움, 엔진은 무시)은 원자적으로 쓰고 경로는 부를 때 정한다. `act` 는 user 갈래만 켜기·끄기·지금 돌리기(`start --no-block`)를 한다. 캐시는 화면 몫 칸(일정 글·Persistent·단조 여부)과 읽기 실패(`fail`, 마지막 값은 그대로 둔다)도 들고, `newly_failed` 가 앞 캐시와 견줘 켜짐·도는 중에서 실패로 바뀐 사용자·시스템 타이머를 낸다(배치 tick 실패 알림). 끄기 확인 글의 「무엇이 멈추나」는 핵심 `CORE_NOTES`, 플러그인 `reg.timer(note=…)` 다. 화면은 `batch.timer_cells`·`handle_timer`(→ `console-screens.md` 「타워 타이머」). | 설계서 `specs/2026-12-10-periodic-jobs-20223-design.md` 2.3, 계획 `specs/2026-12-14-periodic-jobs-20223-pan2-plan.md` |
| `dbguard.py` | **운영 DB 지킴이**(이슈 #1837)다. `tracker.connect` 가 트래커 DB 를 열 때 `guard` 를 걸어, 그 프로세스의 파이썬 코드가 `tracker.db`·`-wal`·`-shm` 을 sqlite 밖에서 열면 `LiveDbOpen` 으로 거절한다. 열었다 닫기만 해도 그 프로세스의 SQLite 잠금이 풀려 2026-11-16 처럼 DB 가 깨진다. 사본은 `state_backup` 처럼 sqlite backup() 으로 뜬다. 자체 점검 `tracker_db`(자식 프로세스에서 잰다)와 콘솔의 바로 알림(`alarm`)도 여기 있다. 점검은 fd 의 경로 글자가 같아도 그 프로세스가 보는 본 DB 가 우리 파일일 때만 센다 — 가상 PC 와 컨테이너의 관제소는 같은 경로로 제 DB 를 쥔다(이슈 #20740). 원인, DB 전환 비교, 다시 검토할 조건 셋은 `specs/2026-12-17-tracker-db-1837.md`. | [`monitoring.md`](monitoring.md) 「점검 표」 |
| `navlog.py` | **이동 기록 읽기**(이슈 #20060·#20671)다. 화면이 스스로 알린 이동 시간(`ops.log` 의 `GET /fresh … move=`)을 읽어 세는 순수 함수다. 새로 연 이동만 고르는 `served` 와 날로 거르는 `load` 를 자체 점검(`selfcheck.speed_round`)이, 나머지까지 재는 도구 `tests/live/nav_report.py` 가 쓴다. 줄 꼴의 정본은 `changes.move_mark` 다 | [`monitoring.md`](monitoring.md) 「느려짐 점검」 |
| `selfcheck.py` | **핵심 자체 점검**(이슈 #1051, 결정 1049.8)이다. 트래커 DB(`tracker_db`, 이슈 #1837 — 위 `dbguard.py`)와 상태 저장소 백업 신선도(`backup_state` — 서비스 실패, 타이머 미가동, 스냅샷 없음이나 48시간 넘게 낡음)와 TLS 인증서 만료(`tls_cert`, 30일 문턱), 보관 측정 신선도(`retention_measure`, 마지막 측정 48시간 문턱, 이슈 #2325)를 핵심 tick 의 첫 자리에서 잰다에 더해 등록한 PC 의 세 알림 `pc_up:<이름>`(늘 켜 둔 PC 가 닿는가)·`pc_setup:<이름>`(닿는 PC 의 관제소 키·PC 쪽 프로그램이 갖춰졌나)·`pc_busy:<이름>`(과부하가 아닌가, 이슈 #20228)을 `pcs.json` 에서 읽어 함께 잰다. 알림 제목은 점검 이름이 아니라 결과의 `say`(「PC <이름> 닿지 않음」·「…손볼 것」·「…과부하」와 그 복구 말)다. 닿지 않게 된 PC 의 `pc_setup` 결과는 목록에서 빠지지만 상태 파일의 옛 실패 칸은 남는다(다시 닿아 풀렸으면 복구 알림이 나간다). PC 알림은 같은 관찰이 두 번 이어져야 전이를 내므로 그 셈을 상태 파일 최상위 `_streak` 키에 둔다(점검별 `{status, since}` 칸과 별개). 판정 함수와 `systemctl --user show` 수집기는 home 플러그인에서 글자 그대로 옮겼다. `[backup] dir` 가 비면 백업 점검이, `config.TLS_CERT` 파일이 없으면 TLS 점검이 꺼진다. 전이 때만 핵심 알림 경로로 home 인프라 알림과 같은 모양(단추 없음)으로 알리고, 상태와 결과는 home 과 따로 `config.SELFCHECK_STATE_PATH`·`SELFCHECK_SNAPSHOT_PATH` 에 둔다. 화면의 점검 줄은 home 현황 제공자가 이 결과를 자기 점검 뒤에 잇는다. 규칙 화면의 고칠 것도 알린다(`rules_round`, 이슈 #20293 판 2) — 공통 몫과 저장소마다 `rules:<키>` 칸, info 등급, 재기 오류는 관찰 없음, `ALERT_TTL_S`(1800초) 안의 「전체」 캐시를 받아 쓰고 넘으면 tick 이 직접 잰다. 점검 줄(`checks`)에는 싣지 않는다. 화면이 느려졌는지도 하루 한 번 본다(`speed_round`, 이슈 #20671 — 설정 `speed.alert_s`). | [`monitoring.md`](monitoring.md) 「규칙 점검」·「느려짐 점검」 |
| `bin/merge-request` | 머지 대기 등록 CLI(이슈 #107 6항)다. `bin/merge-request <이슈> <브랜치> --green "<증적>"`. 충돌 예측 갈래는 `--check`(예측만)·`--wait`(상대 머지 뒤 재개)·`--anyway`(강행) 중 하나다(이슈 #1539). `--repo` 가 없으면 cwd 가 아니라 브랜치가 있는 등록 저장소로 고른다. 둘 이상에 있거나 어디에도 없으면 거절하고, 잴 수 없는 곳이 끼면 cwd 판별로 보낸다(이슈 #1709). 그 cwd 가 git 저장소 밖이면 사이트 기본 저장소로 보내지 않고 「저장소 폴더가 아니다」로 거절한다(이슈 #20179). 관제소 저장소 등록이면(`console_prefix` — 등록 경로의 git 공통 디렉터리가 이 CLI 트리의 것과 같을 때) 보내기 전에 **발행 빠른 검사**를 돈다(이슈 #20102): `<base>...<브랜치>` 의 바꾼 파일(지운 파일 제외)을 브랜치 끝 글로 `git cat-file --batch` 한 번에 읽어 `pubgate.quick_groups` 로 개인 리터럴(이 머신 신원 포함)·고객사 이름을 재고, 걸리면 POST 없이 `파일:줄 · 규칙` 과 고치는 길을 찍고 종료코드 1 이다(일치 글자는 안 찍는다, 덮는 플래그 없음). 다른 저장소와 git 으로 못 잰 때(브랜치 없음 등)는 검사 없이 보낸다. 발행 레인이 같은 글자로 진 큐 2325·2329 가 계기다. | `merge_queue.py` 절 |
| `bin/merge-status` | **머지 큐 조회 CLI**(이슈 #362)이고 `merge-request` 의 읽기 짝이다. 목록 사용법은 표 아래 코드 블록에 있다. `show <요청>`(JSON 한 건), `log <요청>`(게이트 로그 평문)도 있다. 서버는 `GET /api/merge[/<id>]`(헤더 토큰, JSON, `merge_queue.handle_api_*`)다. 해소(지나간 실패), 정지, 자동 모드 판정은 `/merge` 화면과 같은 함수(`superseded_fn`)다. 기본 목록은 화면과 같은 묶음이다(활성 전부 + 종결 최근 15, 잘린 수 `hidden`). | 없음 |
| `bin/ci-wait` | **CI 실행 대기 CLI**(이슈 #362)다. `bin/ci-wait [<실행번호>] [-R 소유자/저장소] [--commit SHA] [--workflow develop-ci.yml] [--timeout 540] [--interval 20] [--no-log]`. Bash 도구로는 `timeout: 600000` 과 함께 부른다(기본 2분이면 540초 전에 죽는다).<br>종료코드가 계약이다. 0 성공, 1 성공 아닌 결론(실패 job 과 step 마다 로그 꼬리 15줄, `##[error]` 줄 보존), 2 쓰임새나 gh 오류(404 는 재시도 없이 즉시), 3 시간 초과다. 3 은 실패가 아니고, 마지막 줄의 재호출 명령(절대경로)으로 같은 실행을 잇는다. 기본 540초는 Bash 도구 10분 상한 아래에서 스스로 끊으려는 값이고, 백그라운드면 `--timeout 0`(무제한)을 준다.<br>`--commit` 의 짧은 SHA 는 cwd 저장소에서 40자로 푼다(gh 는 40자만 맞춘다). 자기 실행이 없는 커밋(배치 push 의 head 가 아닌 머지)은 그 커밋을 품은 가장 이른 실행을 따라가고(로컬 `git merge-base --is-ancestor`), 품은 실행도 없으면 push 전이나 생성 전으로 보고 시간 안에서 기다린다. `-R` 기본은 `inswave/EdgeSquare` 다. cwd origin 을 안 따르는데, claude-home 에 서면 404 였기 때문이다. `gh run watch` 가 아니라 `gh run view --json` 을 재는 이유는 파일 머리말에 있다. | 없음 |

`bin/merge-status` 의 목록 사용법:

```
bin/merge-status [--state S|open] [--issue N] [--repo K] [--all] [--json]
```

#### PC 에 붙기

연결된 PC 에 바로 붙는 기능(이슈 #20898)이다. 리눅스는 관제소 안 터미널 창, 윈도우는 원격 데스크톱 링크다. 공장값은 끔이다. 설계서는
`specs/2027-01-01-pc-attach-20898-design.md` 이고, 코드와 다르면 코드가 맞다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `termdoor.py` | 콘솔 쪽 길이다. 브라우저와 채널을 맺고 잠근 글을 풀어 셸 지킴이에 넘기며, 지킴이를 띄우고 닫고 산 셸을 센다(8개까지, 코드 상수). 연 기록을 닫는다. 채널은 메모리에만 있어 콘솔이 다시 뜨면 브라우저가 새 채널로 같은 셸에 붙는다. | [`console-screens.md`](console-screens.md) 「터미널 `/term` 과 설정 「PC 에 붙기」 카드」 |
| `termhold.py` | **셸 지킴이**다. 프로세스 하나가 pty 하나와 최근 화면 글 256KB 를 메모리에 쥐고 유닉스 소켓으로 읽기, 쓰기, 크기, 닫기를 받는다. 콘솔 밖의 임시 systemd 유닛으로 돌고 관제소 모듈을 import 하지 않는다. 친 글과 화면 글은 디스크에도 표준 에러에도 적지 않는다. | [`deploy.md`](deploy.md) 「터미널 셸은 배포에 안 끊긴다」 |
| `termcrypt.py` | 브라우저와 관제소가 서로 푸는 암호다(P-256, HKDF, AES-256-GCM). `ctypes` 로 libcrypto 를 부른다. 선 위의 꼴의 정본이 이 파일 머리이고 브라우저 쪽 짝은 `web/termwire.js` 다. | 없음(머리말이 정본) |
| `termkeys.py` | 터미널을 허락한 기기다. 기기 열쇠는 DB 곁의 `term-devices.json`(0600)에 둔다(DB 는 백업과 사본으로 퍼진다). 받기 5분, 청함 셋, 여섯 자리는 코드 상수다. | `console-screens.md` 같은 절 |
| `termhosts.py` | 손으로 더한 PC 의 표 `pc_link` 와 검증, 등록 PC 와 합친 목록, ssh 인자, 원격 데스크톱 주소, 연 기록 `term_log` 다. | 없음 |
| `term_view.py`, `web/term.js`, `web/term.css` | 터미널 화면 `GET /term?pc=<이름>` 이다. `ui.page` 를 안 쓴다(셸 스크립트의 단축키가 PC 로 갈 글쇠를 먼저 먹는다). `web/vendor/xterm.js` 를 싣는다. | `console-screens.md` 같은 절 |
| `termset_view.py`, `web/termset.js`, `web/termset.css` | 설정 「PC 에 붙기」 카드와 `POST /settings/term/<일>` 이다. 켜기와 도메인을 도로 여는 것은 직접 주소에서만 받는다. | `console-screens.md` 같은 절 |
| `termopen.py`, `web/termopen.js`, `web/termopen.css` | 현황 「PC」 탭과 검색 창에서 터미널과 원격 데스크톱을 여는 자리의 재료다. | `console-screens.md` 같은 절 |
| `bin/term` | `watchdog term allow`·`list`·`off` 다. 도는 콘솔의 `/api/term/*` 에 부탁한다. 기능을 켜고 끄는 명령은 없다. | 없음 |

#### 관제소 PC 와 DB 문

| 파일 | 책임 | 상세 |
|---|---|---|
| `owner.py` | **이 PC 가 관제소 PC 인가**(이슈 #20676)다. `~/.watchdog/owner.json` 의 `here`·`gen`·`owner` 를 읽고(`state`) 원자적으로 바꿔 끼운다(`write`). 관제소 PC 에서만 도는 프로그램은 처음에 `require` 를 부른다 | 「DB 문과 다리」 절 |
| `dbdoor.py` | **DB 문과 여는 쪽**(이슈 #20676)이다. `side(path)` 가 파일이냐 문이냐를 정하고, `Conn` 이 `sqlite3.Connection` 과 같은 꼴로 소켓에 SQL 을 보내며, `serve` 가 파일 곁에서 그것을 실행한다(`python3 dbdoor.py serve`) | 「DB 문과 다리」 절, [`deploy.md`](deploy.md) |
| `pclink.py` | **다리**(이슈 #20676)다. 상대 PC 하나에 ssh 하나를 이어 두고 문 소켓을 놓으며 작은 읽기 사본을 보낸다. 문과 loopback 다리의 임시 유닛을 띄우고 걷는 `ensure`·`restart`, 그리고 `status`·`report` 도 여기다. 작업자 PC 로 가는 부탁, 작업 허가, 콘솔 소켓, 작업자에 놓는 코드도 이 다리가 나른다. 창구의 ssh(다리의 ssh 와 따로 띄운다)와 작업자 브랜치를 받는 `gather.Follow` 도 이 프로세스가 돌본다. 상대 쪽 짝은 `pcagent.py` 의 `link` `--feed` 로 띄운 다리(loopback 은 `[pc] loopback_mirror`)는 거울도 받아 `mirror.Sink` 에 넘기고 상태 파일의 `mirror` 칸에 적는다. | 「DB 문과 다리」 절, [`deploy.md`](deploy.md) |
| `errand.py` | **부탁**(이슈 #20676)이다. 관제소가 다른 PC 에 시키는 일을 `call(pc, 이름, 값)` 과 `ask_what` 으로 보내고, 작업자에서는 `serve` 가 `TABLE` 에 적은 이름만 돌린다. 번호마다 장부를 남겨 많아야 한 번 돌고, 했는지 모르면 `Unsure` 다. 했는지 모르는 채 남은 일(띄우기, 이어 띄우기, 끄기, 글 넣기, 코드 우편)은 `settle` 이 그 PC 에 물어 끝낸다 | [`deploy.md`](deploy.md) 「DB 문과 다리」, 파일 머리 설명 |
| `pccode.py` | **작업자 PC 에 놓는 코드**(이슈 #20676)다. 배포가 `prepare` 로 배포 사본과 `bin/` 의 묶음을 짓고 다리가 보낸다. `watch` 는 작업자마다 그 코드가 놓였나를 본다. 콘솔이 듣는 자리는 콘솔이 뜰 때 `tell_console` 로 적고 다리가 그것을 먼저 본다(이슈 #20912). 비밀값은 묶음에 안 들어간다. 바깥 플러그인은 표식 `FAR_JOBS` 가 있는 것만 담는다. 배포 잠금과 작업자가 읽는 `deploy_running()`(DB 행 `deploy_state`, 맥박이 90초 넘게 묵으면 안 도는 것)도 여기다 | [`deploy.md`](deploy.md), 파일 머리 설명 |
| `claude-plugin/hooks/env-mask.py`·`env-mask.sh` | **환경변수 출력 가리기 훅**(이슈 #20765)이다. Bash 의 `PreToolUse`·`PostToolUse` 에서 돈다. 셸 문(`env-mask.sh`)은 입력에 환경을 찍는 명령의 낱말도, 이 환경의 비밀값도 없으면 파이썬을 띄우지 않는다. 환경을 찍는 명령이면 출력과 3만 자를 넘어 따로 저장된 파일(그 세션의 `tool-results/` 바로 아래만)을 가리고, 권한을 묻지 않는 모드의 명령에는 `trap` 을 붙여 실패한 출력도 가린다. 어떤 고장에도 0 으로 끝난다. 배치는 `hooks.json` 과 `tests/test_claude_plugin.py` 의 `SETTINGS_LAYOUT` 이 함께 고정한다 | [`console-paths.md`](console-paths.md) 「비밀값 넘기기」 |
| `claude-plugin/lib/secretshape.py` | **비밀값의 공용 꼴**(이슈 #20765)이다. 규칙 다섯(`RULES`), 비밀 이름 판정(`is_secret_name`), 환경 출력 가리기(`mask_env`), 환경을 찍는 명령 판정(`is_env_dump` 는 넉넉히, `runs_env_dump` 는 명령을 고치니 좁게)을 든다. 관제소의 `teampromote._secret_rules` 와 위 훅이 함께 쓴다. 관제소가 없는 PC 에도 깔리니 표준 라이브러리만 쓴다 | 없음(머리말이 정본) |
| `claude-plugin/lib/permit.py`·`claude-plugin/hooks/work-permit.py` | **작업 허가**(이슈 #20676)다. 작업자의 짝이 `run/work-permit` 을 새로 적고, 9분 묵으면 배경 세션이 다음 도구 앞에서 선다. 앞 문은 `session-stop-gate.sh` 이고 살아 있으면 파이썬을 안 띄운다 | [`deploy.md`](deploy.md) 「작업 허가가 묵었을 때」, 파일 머리 설명 |
| `mirror.py` | **거울**(이슈 #20676)이다. 작업자 PC 가 올려 보낸 세션 파일을 `~/.watchdog/mirror/<PC>/` 에 적는 `Sink` 와, 그것을 읽는 함수(`live`·`lost`·`find`·`transcript`·`walk_roots`·`pc_of`·`read_json`·`rounds`)다. 저장소의 집에서 도는 배치 게이트의 회차(`batch-gate` 갈래)도 여기로 온다. 표준 라이브러리와 `wdhome` 만 싣는다 | 「거울」 절 |
| `console_move.py`·`bin/console-move` | **관제소를 다른 PC 로 옮기는 명령**(이슈 #20676 판 8)이다. 걸음마다 장부 `move/state.json` 을 먼저 적고, 지면 거꾸로 걷는다. 재 보기(`--check`), 되돌리기(`--undo`·`--back`), 옛 PC 받기(`--join`)가 여기 있다 | [`deploy.md`](deploy.md) 「관제소를 다른 PC 로 옮긴다」 |
| `seat.py` | **자리에 앉고 내리기**(이슈 #20676 판 8)다. 옮기는 명령이 PC 마다 동사로 부른다. 관제소를 받는 쪽과 넘기는 쪽의 동사가 갈리고, 지우지 않고 `was-*` 로 옮긴다 | 파일 머리 설명 |
| `hubturn.py` | **DB 의 관점 뒤집기**(이슈 #20676 판 8)다. 빈 글(관제소 PC)과 PC 이름을 한 트랜잭션에서 맞바꾸고, 번호 건너뛰기(`skip`)와 산 세션 되묶기(`adopt`)도 든다. PC 이름이 드는 칸의 표는 `tracker.PC_CELLS` 다 | 파일 머리 설명 |
| `hold.py` | **관제소 멈춤**(이슈 #20676 판 8)이다. `run/hold.json` 이 있으면 배치, 5분 점검, 머지, 배포, 발사, 대기 일, 줄 펌프가 새로 시작하지 않는다. 도는 것은 `busy` 가 댄다 | [`deploy.md`](deploy.md) 「관제소를 다른 PC 로 옮긴다」 |
| `ownerask.py` | **되살아난 옛 관제소가 물러나기**(이슈 #20676 판 8)다. 뜰 때 작업자에 주인 번호를 묻고, 더 큰 번호의 같은 관제소가 있으면 안 뜬다 | 파일 머리 설명 |
| `front.py` | **앞문**(이슈 #20676 판 8)이다. 직접 주소를 가진 PC 가 `systemd-socket-proxyd` 로 다리의 소켓에 넘긴다. 유닛의 글도 이 파일에 있고 놓고 걷는 것은 `place`·`drop` 뿐이다 | [`deploy.md`](deploy.md) 「관제소를 다른 PC 로 옮긴다」 |
| `fromcopy.py` | **사본으로 관제소 켜기**(이슈 #20676 판 8, `bin/console-move --from-copy`)다. 검사, 코드와 저장소와 자료 놓기, 멈춘 채 앉기, 산 세션 되묶기, 끊긴 머지 견주기, 풀기의 차례이고 장부는 `move/copy.json` 이다 | [`deploy.md`](deploy.md) 「관제소를 다른 PC 로 옮긴다」 |
| `copywatch.py` | **사라진 관제소 알림**(이슈 #20676 판 8)이다. 사본 PC 의 타이머가 5분마다 돌며 사본과 관제소의 문을 보고 웹 푸시를 보낸다. 관제소의 모듈과 DB 를 안 쓴다(`console-copy --watch`) | [`deploy.md`](deploy.md) 「관제소를 다른 PC 로 옮긴다」 |
| `confline.py` | **설정 「PC」 카드의 「구성」 줄**(이슈 #20676 판 8)이다. 주인 파일, PC 행, `move/` 의 기록에서 지금 구성과 칠 명령을 끌어내고 멈춤 표지도 그린다 | [`console-screens.md`](console-screens.md) 「「구성」 줄」 |
| `movebench.py` | **빨라지나 재기**(이슈 #20676 판 8)다. 같은 DB 사본의 같은 화면을 두 PC 에서 지어 견준다. `console-move --check` 가 부른다 | 파일 머리 설명 |
| `pcown.py` | **작업자로 적기**(이슈 #20676 판 7)다. 사람이 관제소 PC 에서 `ssh <PC> 'python3 - <번호> <관제소>' < pcown.py` 로 한 번 쳐서 그 PC 의 `owner.json` 을 놓는다. 그 PC 에 관제소의 코드가 없을 때 돌아 표준 라이브러리만 쓴다. 다른 관제소의 작업자나 제 관제소를 돌리던 PC 면 안 바꾸고 누구의 것인지 말한다. 명령은 갖출 것의 `owner` 항목(`pcs.own_cmd`)이 준다 | 이 문서 |
| `quarantine.py` | **격리**(이슈 #20676 판 7)다. 옮긴 세션의 목록 `run/moved-<PC>.json` 을 적고(`add`), 돌아온 PC 의 다리가 그 세션들을 멈춘 것을 본 뒤에 지운다(`clear`). 파일이 있는 동안 그 PC 는 문도 콘솔도 작업 허가도 못 받는다. DB 를 안 연다 | 모듈 docstring |
| `homefiles.py` | **`~/.watchdog` 의 이름마다 쓰는 쪽**(이슈 #20676)의 표다. 쪽은 `console`·`pc`·`pc>mirror`·`home>mirror`·`console>copy`·`secret` 이고, 플러그인만 쓰는 이름은 그 폴더의 `homefiles.toml` 이 든다. 안 적은 새 이름은 `tests/test_homefiles.py` 가 진다 | 파일 머리 설명 |
| `farjobs.py` | **작업자 PC 에서 도는 배치 몸통**(이슈 #20676 판 6)의 등록부와 실행기다. 카탈로그의 `where` 가 `each` 나 `res:<자원>` 인 잡을 `batch._send_far` 가 부탁 `job_run` 으로 띄우고, 다음 회차의 `batch.settle_far` 가 `job_result` 로 물어 이력을 채운다. 잡을 더하는 법과 개인 플러그인이 옛 관제소에서도 실리게 등록하는 법은 파일 머리에 있다. |
| `farside.py` | **창구**(이슈 #20676)다. 관제소가 `ask`·`stream`·`git_env` 로 작업자의 것을 읽고, 작업자의 `serve` 는 `VERBS` 에 적은 동사만 답한다. 못 읽은 것은 `Away`·`Gone`·`Failed` 셋이다. 동사를 더하면 `pclink.ERRAND_CODE` 도 고친다 | [`deploy.md`](deploy.md) 「창구와 모음」, 파일 머리 설명 |
| `farpipe.py` | **창구로 잇는 관**(이슈 #20676)이다. `git` 이 ssh 대신 부르는 작은 프로그램이고 창구의 말을 주고받는 바닥(`dial`·`read_head`)도 여기 있다. 받기 하나마다 새로 뜨므로 표준 라이브러리 몇 개만 싣는다 | 파일 머리 설명 |
| `gather.py` | **모음**(이슈 #20676)이다. 다른 PC 의 브랜치를 창구 위의 git 으로 `refs/pc/<PC>/` 에 받고(`pull`), 조건이 맞는 것만 `refs/heads` 로 옮긴다. 이 PC 의 것을 보내기(`push`), 원천에서 받아 집으로 넘기기(`hand`), 지금 값 묻기(`tip`), 띄우기 직전의 기준 브랜치(`lead`·`follow_base`), 옮긴 이슈의 브랜치(`seat`·`hand_over`), 저장소의 집(`home`·`is_home`), 다리의 따라가기(`Follow`)도 여기 있다. `refs/heads` 를 옮기는 것은 이 파일뿐이고 늘 옛 값을 댄다. | 모듈 docstring |
| `pcmove.py` | **옮기기**(이슈 #20676)다. 끊긴 작업자의 이슈를 다른 PC 로 옮긴다. `carry` 는 관제소가 가진 것(받아 둔 브랜치, 떠 둔 것, 거울의 증거와 임시 자리)을 새 PC 에 보내고, `lay` 는 새 PC 에서 커밋 안 한 변경까지 편 워크트리를 짓는다(부탁 `wt_make`, 관제소 PC 면 바로 부른다). 곁에서 다 짓고 이름만 바꾸므로 도중에 죽어도 다시 부르면 되고, 있는 것은 덮지 않는다. | 모듈 docstring |
| `movedrow.py` | 다른 PC 로 **옮겨 간 회차**(이슈 #20676)를 세션 행에서 가르는 잣대다. 옮긴 이슈를 잇는 새 회차는 `heir`, 아직 안 떴나는 `waits` 가 답하고, 옮겨 간 세션의 쓰기를 콘솔이 거절하는 글은 `refusal` 이 짓는다. 다른 PC 가 없으면 SQL 이 없다. |
| `feeder.py` | **작업자의 세션 파일을 올려 보내는 프로그램**(이슈 #20676)이다. `pcagent link` 의 자식으로 돌며 산 세션 목록, 기록, 잡, 사실, 도는 이슈의 증거를 원본은 읽기만 하고 보낸다. 커밋 안 한 변경은 옆 스레드가 `wipsnap` 으로 뜬다 | 「거울」 절 |
| `bin/pc-link` | 다리 CLI(`status`·`ensure`·`restart`·`report`)다. 콘솔을 거치지 않는다 | [`deploy.md`](deploy.md) 「DB 문과 다리」 |
| `slimdb.py` | **작은 읽기 사본**(이슈 #20676)이다. 상태 줄, 워크트리 삭제 막이(`config._read_registry`), subagent 모델 훅이 파일로 바로 읽는 아홉 표의 읽는 칸과 행만 담은 SQLite 를 짓는다 | 「DB 문과 다리」 절 |

#### 테스트와 배포 유닛

| 파일 | 책임 | 상세 |
|---|---|---|
| `tests/live/*.mjs` | **브라우저가 있어야 재는 것**(이슈 #138)이다. pytest 는 이 저장소의 JS 를 문자열로만 잰다. 사본 DB 로 콘솔을 하나 더 띄우고 Playwright 로 데스크톱과 폰(진짜 터치)에서 드래그를 돌린다. 달력 하네스 넷은 판 G 부터 google 플러그인 옆 `plugins/google/live/` 에 있다. | `tests/live/*.mjs` 절 |
| `systemd/*.in` | 핵심 유닛 템플릿 열셋이다(timer, oneshot, console 상주). 플러그인 몫은 `<플러그인>/systemd/*.in` 에 있다(google 넷, meetings 다섯, 개인 home·mangru 각 셋). `@WD_DIR@`·`@DEPLOY_DIR@`·`@TLS_CERT@`·`@TLS_KEY@`·`@CONSOLE_BIND@` 자리를 `units.py` 가 채운다(이슈 #1053). | `units.py`·`bin/units` 행 |
| `units.py`·`bin/units` | **유닛 템플릿 렌더**(이슈 #1053)다. 템플릿은 소유자 디렉터리의 `systemd/<유닛 이름>.in` 이고 켠 플러그인 몫만 고른다(`config.enabled_plugin_dirs`, 등록부 `register` 를 돌리지 않는다). 자리표시자 다섯을 사이트 설정 값으로 채우고 홈 아래 경로는 `%h/<상대>` 로 적으며, 모르는 `@대문자@` 는 거절한다. 동사는 셋이다 — `render [--out DIR]`, `check`(설치본 대조, 읽기만), `install [--yes]`(사람이 친다, 결정 1049.7 — 쓰고 `daemon-reload` 한 번, timer 켜고 띄우기, 재시작 없음). `bin/deploy-console` 의 유닛 드리프트 검사와 `NeedDaemonReload` 대상이 이 렌더 결과다. | [`deploy.md`](deploy.md) 「systemd 유닛」 |
| `timerless.py` | **systemd 없는 자리의 주기 일**(이슈 #20097, 결정 20097.1)이다. 콘솔이 뜰 때 `claude_run.systemd_user_ok()` 가 거짓이면(`--no-systemd` 자리) 스레드 `timerless` 가 `units.render()` 의 `.timer`(핵심과 켠 플러그인)와 짝 `.service` 를 읽어 그 일정대로 `ExecStart` 를 떼어 돌린다(`start_new_session`, 출력은 `~/.watchdog/timerless.log`). 일정·명령의 정본은 유닛 템플릿 하나다. 앞 회차가 돌면 건너뛰고, 기동이 `OnBootSec` 의 기준이며, 놓친 회차 따라잡기(`Persistent=`)와 `TimeoutStartSec`·`RuntimeMaxSec` 상한은 대신하지 않는다. 읽지 못하는 꼴은 그 잡만 건너뛰고 로그에 까닭을 남긴다. 있는 자리에서는 아무것도 안 띄운다. 판별이 `$XDG_RUNTIME_DIR` 하나에 달려 XDG 를 뗀 사본 콘솔도 「없는 자리」로 보이므로, 트래커 DB 를 기본 자리 밖으로 돌린 프로세스는 띄우지 않고 기계 전체 잠금(`~/.watchdog/timerless.lock`)을 쥔 콘솔 하나만 돌린다. 끄기는 `WATCHDOG_TIMERLESS=0`, 무엇을 언제 돌릴지는 `python3 timerless.py plan`. 같은 자리의 이슈 분류 자식(`issue_triage._spawn`)은 같은 판별로 `merge_queue._spawn_detached` 를 쓰고 「이미 도는 중」을 잠금 파일(`~/.watchdog/issue-triage.lock`)로 잰다. | `units.py`·`bin/units` 행 |
| `pubgate.py` | **공개 게이트와 발행 경계**(4단계 판 A·B)다. 상수 `PROJECT_PLUGINS`(제 프로젝트 레포로 따로 발행하는 플러그인)·`PUBLISH_EXCLUDE`(발행 트리에서 빼는 자리)·`RULES`(리터럴 규칙 정본 — 리터럴 그물이 싣는다)와 `archive_pathspec`, 레인 (1) 목록 `lane1_runs`(`bin/claude-test`·CI·`bin/publish` 가 함께 쓴다)를 둔다. `local_groups` 는 `bin/publish` 와 머지 게이트 `bin/claude-test` 의 `pubgate` 레인(#1953)이 같이 쓴다. 게이트 셋은 비밀(`secret-scrub` 패턴과 값), 리터럴(일반 규칙과 이 머신의 신원 — 단어 경계), 고객사 이름(site.toml `[publish] customer_names_file`, 결정 1083.9)이다. `--ci` 는 비밀 패턴과 일반 규칙만, `--local [--plugin <이름>]` 은 셋 다, `--pytest` 는 레인 (1) 을 돈다. 고객사 이름과 일반 규칙은 파일의 상대경로에도 대고(「규칙 · 경로:0」), 목록 파일이 없으면 요약이 「고객사 건너뜀(목록 없음)」, 있되 비었거나 주석뿐이면 「고객사 건너뜀(목록 비어 있음)」이다(대조 0 을 「고객사 0」으로 세지 않는다 — #1961). 출력은 「규칙 · 파일:줄」뿐이고 일치한 글자는 찍지 않는다. `text_rules`(이슈 #20312)는 같은 세 게이트 규칙을 글 한 토막에 댈 목록으로 돌려준다 — `bin/publish` 가 업데이트 기록 `release-notes.json` 에 실을 이슈 제목을 거른다(고객사 목록이 없으면 둘째 값이 `Skipped` 라 제목을 싣지 않는다). `quick_groups`(이슈 #20102)는 `bin/merge-request` 의 등록 전 빠른 검사다 — 주어진 (상대경로, 글) 목록만 리터럴·고객사 이름으로 재고(비밀은 밖), 게이트 걷기가 안 밟는 자리(`in_publish_tree` — 제외 자리·프로젝트 플러그인·산출물·`SKIP_NAMES`)는 빼서 게이트의 부분이 되게 한다. 고객사 정규식은 파일마다 글자로 든 이름만 이어 다시 짓는다(전체 이름 정규식은 글자당 1µs 남짓 — 큰 파일 하나에 0.6초). 트리 걷기 `scan` 과 같은 파일 하나 재기(`_scan_one`)를 쓴다. | `pubgate.py` 머리말 |
| `gateroom.py` | **머지 게이트에 자리 내기**(이슈 #20816)다. 머지 워커가 이 머신의 게이트를 기다리는 동안(`held`) 10초마다 로그인 칸을 훑어, Claude 세션이 띄운 실행 묶음이 반 코어 넘게 쓰면 `wdtest.slice`(가중치 5)로 옮긴다. Claude 자신과 사람이 터미널에서 띄운 것은 그대로다. 되돌리지 않는다 — 가중치는 다툴 때만 먹는다. 끄는 자리는 설정 `gate.room` 이다. |
| `fullslots.py` | **맨 `pytest` 전체 시험 거절**(이슈 #20701)이다. 루트 conftest 의 wrapper `pytest_cmdline_main` 이 xdist 보다 먼저 불러, 인자가 `<루트>/tests` 를 담는 판(파일·nodeid 지정, `--co`·`-k`·`-m`·`--lf` 는 밖)을 rc=4 로 거절하고 `bin/pc-run claude-test` 를 말한다. `WATCHDOG_FULL_TEST_WAIT=1` 이면 `heavy.lock` 을 혼자 쥘 때까지 기다린다. 이미 그 잠금 아래인 실행(`WATCHDOG_PCRUN_INSIDE`·`WATCHDOG_LINE_TURN`)은 지난다. xdist 워커 상한 6(`maxprocesses`, `WATCHDOG_FULL_TEST_WORKERS`)도 건다. nice 는 걸지 않는다(머리말 — 브라우저 시험 시간 초과). Claude 세션이 부른 시험은 `step_aside` 가 `wdtest.slice`(가중치 5)로 옮겨 머지 게이트 뒤에 세운다(이슈 #20816). 면제는 게이트(`bin/claude-test` 가 `WATCHDOG_GATE_RUN=1`)·xdist 워커·pytest 안의 pytest(`WATCHDOG_TEST_OUTER`) | `fullslots.py` 머리말 |
| `release.py` | **발행 번호와 호환 번호**(이슈 #2294 판 A spec 3.7)다. `bin/publish` 가 공개 레포 발행 트리 뿌리에 `release.json`(`number` 발행 순번, `compat`, `source` 원본 SHA, `published` 한국 날짜)을 쓰고, 이 모듈의 `number(tree=config.WD_DIR)` 가 그 번호를 읽는다(없음·깨짐·정수 아님은 0 — 원본 트리는 0). `COMPAT` 은 서버 API 계약이 하위 호환이 아니게 바뀔 때만 사람이 올리고 `compat()` 이 그 값이다. 배포 사본에는 `deploy-console`·`bin/install` 이 최상위 고정 파일로 옮긴다. | [`deploy.md`](deploy.md) 「발행(`bin/publish`)」 |
| `qr.py` | **QR 그리기**(이슈 #20594 판 2)다. `matrix(text)` 는 byte mode·오류 정정 M·판 1~10 의 칸 표(여백 없음, 넘치면 `ValueError`), `svg(text)` 는 여백 4칸을 두른 SVG 한 장(첫 자식이 `viewBox` 전체를 덮는 흰 `<rect>` — 어두운 화면과 저장한 파일에서도 흰 바탕, 검은 칸 `<path>` 하나, `viewBox` 만 — 크기는 css)이다. 마스크는 규격 벌점 규칙 넷으로 고른다. 글에 한 번만 쓰는 코드가 들므로 로그·출력에 남기지 않는다. 프로젝트 모듈을 import 하지 않는다. 그물 `tests/test_qr.py` 는 시험 안의 독립 읽개·GF(256) 로 되읽고, `tests/fixtures/app_qr.json`(여백 없는 칸 표 셋)은 앱 저장소가 복사해 zxing 으로 읽는다. | 모듈 머리 글 |
| `secret-scrub/` | **claude-home 커밋 마스커**(pre-commit·pre-push 훅, 세션 기록 작업 트리 정착)다. 콘솔은 싣지 않고 배포 사본에도 없다 — 관제소 발행 트리가 관제소 디렉터리 하나로 닫히게 옮겼다(결정 1083.6). 저장소의 옛 자리 `tools/secret-scrub` 는 디렉터리 심링크이고 트리 밖 호출자(`.githooks/`, `scripts/sync-pull.sh`, `tools/gmail/harness-scrub`)가 그 경로로 부른다. 테스트는 레인 (1) 이 `secret-scrub/tests` 로 모은다. | [`secret-scrub/CLAUDE.md`](../secret-scrub/CLAUDE.md) |

### 팀 선택 플러그인 (`plugins/`)

저장소 안에 있지만 설치마다 켜고 끄는 플러그인이다. 경로는 `tools/watchdog/` 기준이다.

#### call

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/call/plugin.py` | **실시간 음성 통화 플러그인 등록**(이슈 #20871)이다. 제공자 `call` 을 맡고 방, 엔진 손잡이, 앞 담당에 기록(`calllog`), 넘기기(`callhand`), 이슈 살피기를 이어 준다. 아이디어 통화는 끝나면 제공자 `idea_call` 로 옮기고, 꺼졌다 켜지면 남은 것을 옮긴다(이슈 #20896). 결정, 물음, 권한 카드에는 답하지 않는다 | 「[통화](#통화)」 절 |
| `plugins/call/call_room.py` | **통화 방**이다. 통화 하나의 차례를 쥐는 상태 기계다. 들어오는 일은 모두 방 스레드 하나가 차례로 다루고 느린 일은 갈래 스레드가 한다 | 「[통화](#통화)」 절 |
| `plugins/call/call_link.py` | **콘솔 쪽 엔진 손잡이**다. 엔진을 띄우고 유닉스 소켓으로 틀을 주고받는다. 보내기는 줄에 세워 부르는 쪽을 세우지 않는다 | 「[통화](#통화)」 절 |
| `plugins/call/call_engine.py` | **통화 엔진**이다. 콘솔이 통화를 걸 때 `~/.watchdog/call-venv` 의 파이썬으로 따로 띄운다. 받아쓰기, 말 끝 가르기, 대답을 소리로 만들기를 한다. 받은 소리와 글은 어디에도 쓰지 않는다 | 「[통화](#통화)」 절 |
| `plugins/call/call_trace.py` | 통화마다 소리의 크기, 말로 친 시간, 빠진 조각, 글이 안 나온 말을 숫자로 `~/.watchdog/call-trace.jsonl` 에 남긴다(최근 50통화). 말을 놓친 자리를 여기서 가린다 | 「[통화](#통화)」 절 |
| `plugins/call/call_wire.py` | 엔진과 콘솔의 소켓 틀, 화면이 올리는 소리 조각의 꼴이다. 표준 라이브러리만 쓴다 | 「[통화](#통화)」 절 |
| `plugins/call/call_turn.py` | 말 차례 판정(말 시작, 말 끝, 되울림, 취소 말)이다. 시계와 소리를 모르는 순수 코드다 | 「[통화](#통화)」 절 |
| `plugins/call/call_brain.py` | **통화 담당**이다. 통화 동안 떠 있는 `claude -p` 하나이고 아르고의 지시문을 쥔다. 도구는 `call_look` 의 읽기 넷만 붙이고, 찾은 횟수와 시간을 센다. 바꾸는 일은 「넘김」 표시로만 시작한다 | 「[통화](#통화)」 절 |
| `plugins/call/call_idea.py` | **아이디어 통화의 말**이다(이슈 #20896). 생각을 끌어내는 쪽의 지시문, 첫마디, 말하지 않기 판정, 상태 한 장. 지시문을 고치면 진짜 모델로 다시 잰다 | 「[통화](#통화)」 절 |
| `plugins/call/call_idearoom.py` | **아이디어 통화의 방**(이슈 #20896)이다. `call_room.Room` 에서 맡기기를 걷고 말하지 않기, 끝낸 뒤 10초, 찾은 것 전하기(`Hunt`)를 둔다. 사람이 물어서 찾은 답은 사람이 들을 때까지 남는다 | 「[통화](#통화)」 절 |
| `plugins/call/call_find.py` | **아이디어 통화의 찾기**(이슈 #20896)다. 통화마다 `Finder` 하나가 한 번에 하나씩, 관제소 검색 색인과 아직 정리 안 한 녹음에서 제목을 찾고 저장소를 골랐으면 읽기 도구만 가진 `claude -p` 가 코드를 읽어 두 문장으로 답한다. 읽기만 하고 모델에 가고 오는 글은 거른다. 고치면 `test_call_find.py` | 「[통화](#통화)」 절 |
| `plugins/call/call_look.py` | **통화 담당의 읽기 도구 넷**이다. 통화 폴더를 인자로 받는 stdio MCP 서버이고 `issues`, `issue`, `find`, `queue` 만 낸다. 아무것도 쓰지 않는다 색인 검색 `hits` 는 아이디어 통화의 찾기(`call_find`)도 쓴다. | 「[통화](#통화)」 절 |
| `plugins/call/call_world.py` | **관제소 전체의 묶음**이다. 콘솔이 통화를 걸 때부터 1분마다 이슈 목록의 묶음과 산 세션의 표를 모아 통화 폴더에 둔다. 통화가 끝나면 폴더를 지운다 | 「[통화](#통화)」 절 |
| `plugins/call/call_brief.py` | 통화 담당에게 물을 때마다 주는 상태 한 장(6,000자까지)과 세션 턴이 끝났는지의 판정이다. 읽기만 하고 경로, 커밋 번호, 도구 이름은 말로 바꾸거나 뺀다 | 「[통화](#통화)」 절 |
| `plugins/call/call_mean.py` | **알아들은 뜻**이다. 통화 담당이 적은 `[뜻]` 줄을 읽고, 다시 들은 글이 왔을 때 그 뜻이 아직 맞는지 판정자(sonnet)에게 묻는다 | 「[통화](#통화)」 절 |
| `plugins/call/call_again.py` | **맡기는 말 다시 듣기**다. 엔진이 쥐고 있던 소리를 큰 받아쓰기 모델로 정확히 옮긴다. 통화의 첫마디를 들려준 뒤 유닛 `watchdog-call-again` 으로 따로 뜨고, 죽어도 통화는 이어진다 | 「[통화](#통화)」 절 |
| `plugins/call/call_hold.py` | **맡기기의 상태 기계**다. 내 말 한 차례가 세션에 가기까지의 상태와 세기를 정한다. 스레드도 시계도 모르는 순수 코드다 | 「[통화](#통화)」 절 |
| `plugins/call/call_parts.py` | 통화 방이 쥐는 자료 꼴(오간 말 한 줄, 대답, 내려가는 줄, 갈래 스레드)이다. 판단은 없다 | 「[통화](#통화)」 절 |
| `plugins/call/bin/call-install` | 엔진을 깐다. 사람이 부른다([`deploy.md`](deploy.md) 「통화 엔진」) | 「[통화](#통화)」 절 |
| `plugins/call/bin/call-probe` | 깔린 엔진만 따로 띄워 말 끝 판정과 첫 소리까지의 시간을 잰다. 도는 통화와 유닛, 소켓 이름이 다르다 | 「[통화](#통화)」 절 |
| `plugins/call/bin/call-room-probe` | 진짜 엔진과 진짜 통화 담당으로 통화 하나를 처음부터 끝까지 잰다. 화면과 망의 몫은 안 든다 | 「[통화](#통화)」 절 |

#### edgesquare

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/edgesquare/plugin.py` | **edgesquare 플러그인 등록**(이슈 #929)이다. 배치 잡 일곱을 `reg.batch` 로 넣고(판 D, 이슈 #998), 매뉴얼 서빙을 문서 제공자로 꽂고, 상시 슬롯의 tick 하나와 조각 둘을 건다. 옛 `/db` 화면과 `POST /db/q`, DB 메뉴 항목은 이슈 #20190 이 걷었다 — DB 는 DB 화면(`dbbench` 플러그인)이 받고, 이 디렉터리의 `bin/db`·`bin/db-move` 는 그 화면을 HTTP 로 친다. 테스트(`plugins/edgesquare/tests/`)도 이 디렉터리 안에 산다. | 없음 |
| `plugins/edgesquare/esqconf.py` | **edgesquare 플러그인 설정**(이슈 #1051)이다. 체크아웃 `CHECKOUT`(env `WATCHDOG_EDGE_REPO` → `[plugins.edgesquare] checkout` → `~/git/EdgeSquare`)과 대장 자리 `DEVHOME`(`devhome`)을 짓는다. `dbconn` 의 대장 경로, `latest_slot` 의 상태 파일, `ci_check` 의 배치 게이트 스크립트, `esq_jobs` 의 payload 자리표시자(`@EDGE_CHECKOUT@`)가 이 값을 쓴다. 머지 행의 저장소 자리는 이 값이 아니라 등록 표의 묶인 경로다. 팀 서버 주소 둘은 `plugin.py` 의 `TEAM_LITERALS` 다(결정 1049.4). | 없음 |
| `plugins/edgesquare/esq_links.py` | **팀 서버 링크**(이슈 #1051)다. 143 야간 봇 문단(조각 `batch.place` `at=server` — EdgeSquare 판의 「공용 · 팀 서버가 돌린다」 갈래, 이슈 #20223)과 드로어 바로가기 하나(팀 포털 PORTAL `j`, id `build` — `reg.link`)의 주소를 든다. 옛 핵심 `batch.NIGHTLY_BOT_BASE` 와 `ui.EXT_LINKS` 의 두 줄이고, 바로가기 둘(빌드 실행 서비스·사이트 대장)은 이슈 #20008 이 포털 첫 화면 하나로 모았다. | 없음 |
| `plugins/edgesquare/esq_jobs.py` | **edgesquare 배치 잡 일곱**(판 D, 이슈 #998)이다. 핵심 `batch.CATALOG` 에 있던 카탈로그 줄과 payload 셋을 글자 그대로 옮겼다. 배치 push, CI 검사와 수리, 배치 게이트 빨강 검사와 수리, Studio 라이선스, DDL 드리프트다. `JOBS = [(키, 항목, 함수)]` 꼴이고, 콘솔은 `load_all` 이, 배치 timer 는 `batch.run_due` 의 지연 등록이 핵심 표에 넣는다. 끄면 이 잡들이 카탈로그에서 함께 사라진다. | 없음 |
| `plugins/edgesquare/esq_docs.py` | **EdgeSquare 매뉴얼 서빙**(판 D, 이슈 #998, 결정 947.19)이다. `bin/docs-build` 정적 산출을 `/docs/<브랜드>/` 로 내주는 문서 제공자다(`reg.provider("docs", esq_docs)`). 경로 안전, 확장자 허용목록, 트리 SHA 로 재는 낡음 판정을 이 모듈이 갖는다. 산출 자리 `DOCS_ROOT` 와 `DOCS_REPO` 도 여기 상수이고 환경변수 이름은 그대로다. `/docs` 목록 조립과 관제소 문서 묶음은 핵심 `docs_page.py` 에 남았다. 끄면 `/docs` 에는 관제소 카드만 서고 브랜드 경로는 404 다. 선택 메서드 `search_sections(since)`(이슈 #2203)가 본문 색인에 실을 매뉴얼 절을 낸다. 브랜드마다 `stamp.json` 을 모은 서명이 `since` 와 같으면 절 색인을 열지 않고, 다르면 브랜드마다 `search-index.json` 을 읽어 제목과 본문이 같은 절을 한 행으로 묶는다(대표 브랜드는 `BRAND_ORDER` edgesquare → webtop → team). stamp 나 절 색인을 못 읽은 브랜드가 있으면 `partial` 을 세워 색인기가 그 회차에 지우지 않게 한다. | 「본문 색인」 절 |
| `plugins/edgesquare/deliveries.py` | `deliveries` 제공자다(이슈 #20796). 사이트 대장의 납품 기록 파일 머리 칸을 EdgeSquare 체크아웃의 `origin/develop` 에서 `git grep` 한 번으로 읽고, 커밋이 그대로면 기억한 것을 준다. 작업 트리는 읽지 않는다 | 없음 |
| `plugins/edgesquare/latest_slot.py` | **최신 develop 상시 슬롯**(판 D, 이슈 #998)이다. EdgeSquare 조정 루프가 쓰는 상태 파일을 읽어 두 자리에 낸다. 현황 점검 탭(`/infra/check`) 「슬롯 · 서버」 판의 행(`ui.kv_row`)은 조각 `infra.row` 이고(서빙 커밋과 팁의 앞 10자가 같으면 커밋을 한 번만 적는다, 이슈 #20163), 빨강으로 굳었을 때의 알림(#421, 재알림 사다리)은 감시기 tick 이다. 홈 오른쪽 열 요약 카드(조각 `home.tile`)는 오늘 화면과 함께 걷었다(#2348 판 4). 판정 함수(배지, 낡음, 링크, 커밋 표기)를 두 자리가 함께 쓴다. 옛 `collectors`, `config`, `watch`, `console`, `today` 에 흩어져 있던 것을 글자 그대로 모았고, 환경변수 이름(`WATCHDOG_LATEST_SLOT_STATUS`)도 그대로다. 끄면 카드와 알림이 함께 사라진다. | [`monitoring.md`](monitoring.md) |
| `plugins/edgesquare/push_metrics_view.py` | **push 절차 주간 집계 한 장**(EdgeSquare 이슈 #1845 판 1)이다. 배치 화면 EdgeSquare 판 끝(조각 `batch.place` `at=end`, 이슈 #20223 — 거르는 동안 숨는다)에 주별 배치 벽시계 p50·p90, lg 유실, 재사용 시도·적중, 큐 게이트 시간, 같은 변경 단위 시험 수(같은 트리와, 그 회차 게이트 SHA 를 내보낸 동기화 커밋을 받은 CI·야간)를 그린다. 집계는 EdgeSquare `tools/push-metrics/push_metrics.py` 가 `~/.watchdog/push-metrics/latest.json` 으로 내고, 이 모듈은 그 파일만 읽는다. 감시기 tick 이 그 파일이 3시간보다 낡으면 develop 의 집계 스크립트를 꺼내 별개 유닛 `watchdog-push-metrics`(`systemd-run --user --collect`, oneshot tick 의 cgroup 정리를 피한다)로 한 번 띄운다(한 시간 안에는, 또 앞 유닛이 도는 동안에는 다시 띄우지 않는다). 출력과 유닛 기동 실패 사유는 `~/.watchdog/push-metrics/refresh.log`. | 없음 |
| `plugins/edgesquare/ddl_drift.py` | **고객 번들 DDL 사본 드리프트 알림**(이슈 #360)이다. 배치 `ddl-drift`(평일 09:50, `command`)가 EdgeSquare `develop` 의 `tools/ddl-drift/check.py` 를 `git show` 로 꺼내 `--rev develop` 으로 돌리고, 뒤처진 `config/<고객사>/` DDL 사본을 사이트별 「테이블 N, 컬럼 M」으로 알린다. dedup 이 누락 수의 지문이라 드리프트 모양이 바뀐 날만 운다. 수정은 하지 않는다(그 사이트 담당자 몫). 야간 레인에 두지 않은 이유는 `plugins/edgesquare/esq_jobs.py` 의 카탈로그 주석에 있다. 빨강이면 143 봇이 남의 번들을 고치러 가기 때문이다. | 없음 |
| `plugins/edgesquare/studio_license.py` | **Studio 데모 라이선스 만료 감시**(이슈 #363)다. dev-env 세트의 키를 Confluence 발급현황 페이지와 대조해 몇 월 키인지 알아내고, D-30, 만료, 「세트가 페이지 최신보다 뒤처짐」을 알린다. 레벨 판정이라 박제가 없어도 본다. 교체는 하지 않는다. | `studio_license.py` 절(사람 기억에 걸린 트리거) |
| `plugins/edgesquare/dbconn.py` | **DB 연결 출처 표**(이슈 #367·#552, 역할은 이슈 #20190 이 바꿨다)다. 옛 `/db` 화면이 읽던 연결 목록이고 지금은 `bin/db-move` 의 출처 표다. dev 슬롯은 registry.json 과 `dev-env.sh` 를 그때그때 읽어 발견하고, 팀 서버는 코드의 표(`TEAM` — 143 여섯과 142 공유 Oracle, 검토 슬롯 스키마는 `slot_conns`)다. 비밀번호는 `Conn` 에 담지 않고 `secret()`·`team_secret()` 이 접속 직전에 출처에서 읽는다. | `plugins/edgesquare/dbconn.py` 절 |
| `plugins/edgesquare/esq_dbclient.py` | **작업대 HTTP 클라이언트 공용 부품**(이슈 #20190)이다. 토큰·주소 읽기, 토큰 POST, 오류 판정(`error_of`), 질의 시한 셈(`wait_s`), 동아시아 폭 표 그리기(`render_table`)를 `bin/db` 와 `bin/db-move` 가 함께 쓴다. 부르기 전에 `wdcore.require()` 가 끝나 있어야 한다. | `bin/db`·`bin/db-move`·`esq_dbclient.py` 절 |
| `plugins/edgesquare/bin/db`·`bin/db-move` | **세션용 DB 도구 둘**(이슈 #367 → #20190)이다. `bin/db` 는 작업대의 읽기 길로 연결·스키마·테이블·컬럼·질의를 셸에서 내고, `bin/db-move` 는 `dbconn` 출처를 작업대 연결로 옮긴다(미리보기가 기본). 둘 다 작업대를 import 하지 않고 HTTP 로 친다. | `bin/db`·`bin/db-move`·`esq_dbclient.py` 절 |
| `plugins/edgesquare/bin/push-take` | **배치 게이트 빨강을 이 세션이 맡는 명령**(이슈 #20676)이다. 저장소의 집이 작업자일 때 push 세션이 부른다. 맡은 표식은 관제소의 `push-gate` 에만 있어 `POST /push-gate/take`(`ci_check.take_push_repair`)로 청한다. 둘이 함께 물으면 하나만 맡고, 관제소의 답을 못 들으면 「모른다」(75)라 세션이 고치지 않는다. | 모듈 머리말 |
| `plugins/edgesquare/req_compare.py`·`plugins/edgesquare/bin/req-compare` | **바뀐 부분 비교본**(이슈 #1556)이다. `req-compare <EdgeSquare 워크트리> --base <커밋> --out <묶음 폴더>/compare` 가 기준 커밋 이후 수정 가이드만 `bin/docs-compare` 에 넘기고, 그 old·new 빌드를 `compare.mjs` 와 같은 블록 규칙으로 대조해 바뀐 블록과 바뀐 이미지만 담은 정적 페이지를 가이드마다 만든다. 새 가이드는 빌드 결과를 「새 가이드」로 싣는다. 페이지엔 스크립트와 바깥 참조가 없고(묶음 `/a/` 의 CSP 에서 그대로 열린다), 7MB·190개를 넘으면 큰 이미지부터 빼고 index 에 한 줄을 남긴다. 메인 체크아웃은 거절한다(`docs-compare` 가 원본을 잠시 바꾼다). | 모듈 머리말 |

#### apirun

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/apirun/plugin.py`·`DRIVER`·`OFF_BY_DEFAULT` | **API 모델 구동기 등록**(이슈 #20637)이다. `reg.driver` 로 구동기 `api` 를 넣고, 장부의 표(`reg.schema`), 주소 `/infra/api`·`/fragment/api-models`, `/infra/claude` 의 대신 메뉴, 조각 자리 `accounts.section`·`usage.real`·`usage.told` 를 등록한다(이슈 #20686). 설정 `api.*` 일곱과 조각 자리 `settings.card` 도 등록한다(이슈 #20731). 기본은 꺼짐이다. | 「`plugins/apirun/`」 절 |
| `plugins/apirun/ar_driver.py`·`ar_super.py` | **구동기와 감독**이다. 구동기는 상태를 들지 않고 세션 파일을 읽거나 감독의 제어 소켓에 시킨다. 감독은 세션마다 하나 서는 상자 밖 프로세스다(중계, 상자, 기록 옮기기, 권한 묻기, 쉼 끄기). 턴 끝의 물음을 보고 맥락의 크기를 잰다(이슈 #20643). 살아 있는 세션은 설정 `api.slots` 를 넘지 않는다. 세는 일은 `ar_state.taken` 이 하고(뜨는 중과 잇는 중을 넣고, 이어받은 세션이 있는 옛 세션은 뺀다), 자리는 `create` 와 `waking` 이 같은 잠금 안에서 세고 잡는다(이슈 #20731). | 같은 절, 「턴이 끝날 때와 맥락의 크기」 |
| `plugins/apirun/ar_box.py`·`ar_inside.py` | **상자**다. bwrap 으로 세션이 보는 세계를 만들고 저장소를 클론하고 브랜치를 가져온다. 클론에는 기준 브랜치 로컬 이름과 `HANDOFF.md` exclude 를 세운다. `ar_inside.py` 는 상자 안의 첫 프로세스이고 시스템 콜 거름을 걸고 OpenCode 를 띄운다. | 같은 절 |
| `plugins/apirun/ar_relay.py`·`ar_routes.py` | **중계**다. 상자가 바깥으로 나가는 유일한 길이고, 받은 요청을 읽어 낸 값으로 새로 짓는다. 추론 서버를 부를 때마다 장부(`ar_ledger`)에 한 줄을 적는다. `ar_routes.TABLE` 이 상자에서 부를 수 있는 콘솔 끝점과 칸의 허용 목록이다. | 같은 절 |
| `plugins/apirun/ar_short.py` | **상자 없는 짧은 호출**(이슈 #20643)이다. 이슈 분류와 요약이 구동기의 `short` 로 부른다. 추론 서버에 닿는 함수는 중계의 것을 쓴다. | 「짧은 호출」 |
| `plugins/apirun/ar_rules.py`·`oc_plugin/index.js` | **세션에 싣는 규칙과 막이**(이슈 #20643)다. 앞의 것은 상자 밖에서 글을 짓고, 뒤의 것은 상자 안의 OpenCode 플러그인으로 그 글을 모델 요청마다 싣고 셸 명령 앞에 막이를 부른다. | 「세션에 싣는 글과 막이」 |
| `plugins/apirun/ar_conf.py`·`ar_state.py`·`ar_record.py`·`ar_oc.py` | 곳(추론 서버) 설정과 상태 자리, 세션 파일, OpenCode 메시지를 관제소의 기록 줄로 옮기기, OpenCode 서버 API 부르기다. | 같은 절 |
| `plugins/apirun/bin/apirun-opencode`·`probe.py` | **OpenCode 받기와 실물 점검**이다. 점검이 초록일 때만 쓰는 판을 바꾼다. | 같은 절 |
| `plugins/apirun/ar_follow.py` | **OpenCode 새 판 따라가기**(이슈 #20731)다. 밤의 배치 「OpenCode 새 판 받기」가 새 판을 받아 올리고, 점검에서 지면 이슈를 연다. | 「OpenCode 새 판 따라가기」 |
| `plugins/apirun/ar_ledger.py` | **API 모델 금액 장부**(이슈 #20686)다. 표 `llm_call` 에 추론 서버를 부를 때마다 한 줄을 적고 기간과 세션으로 읽어 합친다. 모르는 금액은 0이 아니라 NULL 이다. | 「금액 장부와 화면」 |
| `plugins/apirun/ar_limit.py` | **키에 남은 한도**(이슈 #20686)다. `openrouter.ai` 에만 `GET <base_url>/key` 를 묻고 마지막 값을 캐시에 둔다. 키의 이름표와 누계는 버린다. | 같은 절 |
| `plugins/apirun/ar_set.py` | **설정 `api.*`**(이슈 #20731)다. 칸 여덟의 정의, 어느 프로세스에서나 같은 값을 읽는 `value`, 모델을 안 고른 세션이 뜰 모델을 정하는 `choose`, 지금 쓸 하위 일꾼 모델을 답하는 `helper` 가 있다. | 「설정 `api.*`」 |
| `plugins/apirun/ar_day.py` | **하루 금액**(이슈 #20731)이다. 오늘 쓴 돈이 설정 `api.daily_usd` 에 닿았는지 답하고, 날과 금액마다 알림을 한 번 낸다. | 「설정 `api.*`」 |
| `plugins/apirun/ar_alive.py`·`ar_rest.py` | **서버의 지금 상태**(이슈 #20731)다. 앞의 것은 `GET <base_url>/models` 로 답하는지 보고 1분 동안 캐시에 둔다. 뒤의 것은 곳의 쉼이다. 한 부름이 세 번 내리 지면 그 곳을 10분 쉬게 하고 알림을 한 번 낸다. 상태 파일(`rest.json`)을 감독들과 짧은 부름, 콘솔이 함께 읽는다. | 같은 절 |
| `plugins/apirun/ar_halt.py` | **멈춘 세션을 사람에게 넘기기**(이슈 #20731)다. 헛도는 턴을 끊은 뒤 이슈에 결정 카드를 올리고, 대화를 못 줄이는 세션이면 새 세션으로 넘기라고 알린다. 카드에 옮기는 호출은 한 줄로 줄이고, 비밀값 꼴이 있으면 뺀다. | 「턴이 끝날 때와 맥락의 크기」 |
| `plugins/apirun/ar_side.py` | **상자 안의 세션이 시킨 일꾼**(이슈 #20731)이다. 중계가 받은 `side-run` 부탁의 꼴을 보고, 부른 세션이 커밋한 자리에서 API 일꾼을 돌리고, 새 커밋을 꾸러미로 돌려준다 | 아래 「상자 안에서 부르는 `side-run`」 |
| `plugins/apirun/ar_proof.py` | **독립 확인의 결과를 상자에 놓는다**(이슈 #20731). 상자가 `GET /issues/<n>/proof-ask` 로 물으면 중계가 부른다. 끝난 회차의 답과 캡처를 `/run/wd/proof/<이슈>-<회차>/` 에 두고(세 회차까지, 캡처 40장·24MB) 상자는 읽기만 한다. 이름은 관제소가 정한다. 상자 쪽 명령은 `diff-report/proof_box.py` 다 | — |
| `plugins/apirun/ar_page.py` | **API 모델 화면**(이슈 #20686)이다. 계정 화면의 「API 모델」 카드, 자세히 `/infra/api`, `/usage` 의 실제 금액 한 줄, 설정 카드의 서버 줄을 그린다. | 「금액 장부와 화면」, [`console-screens.md`](console-screens.md) 「`/infra/api` API 모델」 |

#### webpush

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/webpush/plugin.py` | **웹 푸시 플러그인 등록**(이슈 #2406)이다. 화면 `/webpush`, 공개키·구독·해지·시험·거둔 표지 길, 관측 `GET /webpush/event`, 발송처 `webpush` 와 거두기 함수, 전 화면 스크립트 `webpush.js`, 드로어 바로가기 「웹 푸시」를 건다. 콘솔 밖 프로세스가 `load_headless` 로 발송처를 얻으므로 화면 모듈(`ui`)은 함수 안에서만 싣는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wpapi.py` | 설정(`[plugins.webpush]`, env `WATCHDOG_WEBPUSH_<키>` 가 이긴다 — 부를 때 읽는다)과 팀 웹 푸시 서버 호출이다. 토큰은 부를 때마다 파일에서 읽고 머리 `X-ESQ-Api-Token` 으로만 싣는다. 모든 호출에 `edgeAppId`·`webAppId` 를 싣고 리다이렉트는 따르지 않는다. 결과는 `{status, code, data}`(status 0 = 못 불렀다 — `NO_CONFIG`·`COPY_DB`·`NO_TOKEN`·`UNREACHABLE`). 사본 DB 로 뜬 프로세스는 루프백이 아닌 서버를 부르지 않는다(`is_copy`, 이슈 #20140). | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wppage.py` | `/webpush` 화면과 브라우저가 부르는 길이다. 기기 키는 `<접두>-<브라우저 난수>` 로 서버가 짓고, 응답은 `{ok, code, …}` 만 싣는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/wpsend.py` | 발송처 `webpush`(note → 서버 `send` 몸통, 길이·제어 문자·주소·단추·평문 3993바이트 예산), 거두기 대기열(`~/.watchdog/webpush-close.json`, `flock`, 쓸기 끝의 상태 카드 `flush` 나 다음 발송의 `closeTags`), 원장 거둔 표지 조회, 관측 로그(`~/.watchdog/webpush-events.log`)다. 상태 파일은 사본 DB 면 그 DB 옆에 둔다(`_state_path`). 폰 알림 갈래(`cls`)대로 보낸다 — 어떤 알림도 맨 위 카드에 묶이거나 접히지 않고 제 낱장이다(이슈 #20415): 결정은 이슈마다 한 장 `wd.dec.<이슈>`(`RING_GAP_MIN` 15분에 한 번만 울리고 그 안엔 주소 쿼리 `wds=0` 으로 조용히 바꿔 낀다, 열린 결정이 다 닫히면 거둔다), 권한 요청·할 일은 `n<id>`, 내 글에 온 답은 `wd.talk.<이슈>`, 크게는 `i<id>`, 확인할 것·소식은 소리 없는 `i<id>`(`wds=0`)다. 맨 위 카드(`wd.status`, 글은 `wpcard`)는 할 일 요약만 싣고 울리지 않으며 눌러 가는 곳은 안 본 할 일 하나면 그 자리·둘 이상이면 `/decisions`·그 밖은 `/notifications` 다. 카드는 tick 의 `flush` 가 글이 바뀌었거나 60분(`CARD_REFRESH_MIN`)이 지났을 때 다시 쓴다. 발송처는 원장 실패 사유 칸을 못 쓰므로 실패는 stderr 에 `HTTP <상태> <코드>` 로 남긴다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `plugins/webpush/web/webpush.js` | 전 화면 스크립트다. `/webpush` 카드의 구독·해지·시험 알림, 구독한 기기의 구독 다시 올리기, 앱 열 때 거둔 알림 닫기를 맡는다. | [`plugins/webpush/README.md`](../plugins/webpush/README.md) |

#### dbbench

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/dbbench/plugin.py` | **DB 화면 플러그인 등록**(이슈 #20183)이다. 관제소 안의 Database 창(연결·메타데이터·데이터 보기)이고 기본은 꺼짐이다. **등록은 부작용이 없다** — 파일·폴더·프로세스·네트워크는 첫 API 요청 때만 손댄다. 모듈 이름은 모두 `dbb_` 로 시작한다(이름 겹침 그물). `register` 는 `dbb_api.ROUTES` 의 토큰 POST 16개를 `resp="json"` 으로 올리고(`query`·`read`·`update-row` 셋만 상한 1MiB), 화면 GET 둘(`/dbbench` 셸·`/dbbench/dbbench.js`)과 메뉴 한 줄(「이슈」 묶음의 관전 뒤 「DB」, 아이콘 `database`, 공장 단축 글자 `e` — EdgeSquare `/db` 를 걷으며 비운 글자를 이었다, 이슈 #20190)을 올린다. 보는 저장소(#20179)를 따라가는 화면으로 `reg.scope_follow` 에 이름을 올린다(판 3) — 첫 저장소는 `dbb_page.first_repo`(주소 `?repo=` → 보는 저장소 쿠키 → 빈 글이면 화면 스크립트가 이 기기 localStorage, 사외 길은 탭이 기억한 값이나 「전체」)이고, 고르개를 바꾸면 `web/dbbench.js` 가 `wd:scope` 를 듣고 연결 목록을 다시 읽는다(localStorage 에는 작업대 고르개로 고른 값만 적는다). 연결·비밀번호는 `~/.watchdog/dbbench/`(env `WATCHDOG_DBBENCH_DIR`)에만 산다. 이 디렉터리 코드는 커밋 가림 훅이 지울 꼴을 쓰지 않는다(그물 `tests/test_dbbench_scrub.py`). | 없음 |
| `plugins/dbbench/dbb_sql.py` | **문장 판정과 JDBC URL**(이슈 #20183 설계 5.3)이다. `classify(sql, engine)` 가 다리를 부르기 전에 문장을 `read`·`session`·`tx-end`(commit·rollback)·`ddl-autocommit`·`write` 로 가르고, 애매하면 `write` 다(거짓 「깨끗함」이 더 위험하다). 문자열·인용 식별자·주석(MySQL 계열 `#`·실행되는 `/*! */`)·PostgreSQL 달러 인용을 건너뛰며 낱말과 최상위 `;` 를 모으고, 블록(`BEGIN`·`DECLARE`·`CREATE PROCEDURE` 류)이 아닌데 첫 `;` 뒤에 글이 있으면 「한 번에 한 문장만」으로 거절한다. 주석·공백만 남은 글도 거절한다. `jdbc_url` 은 URL 을 짓는 유일한 자리(「추가 옵션」은 URL 이 아니라 Properties 로), `url_has_credentials` 는 URL 속 비밀 칸(`사람:값@`·Oracle `thin:사람/값@`·`?`/`;` 뒤 비밀 키)을 잡는다. MSSQL `[식별자]`·Oracle `q'[ ]'` 까지 훑고, 줄 주석 안의 맨 `\r` 은 줄 끝이 엔진마다 달리 읽혀 거절하고, MSSQL 만 `;` 없이 이어 붙는 T-SQL 문장 머리 낱말을 read 와 session 에서 막고(다른 엔진은 설계 5.3 목록만), `SET GLOBAL`·`SET 비밀 바꾸기` 는 session 이 아니다. 비 Oracle `CREATE` 블록의 `begin` 은 몸통을 여는 자리(앞 낱말 허용 목록 + 뒤 문장 머리)일 때만 블록으로 세고, 그 밖이면 이름인지 가를 수 없어 따옴표를 청하며 거절한다. 판 2 뒤처리 — `Verdict` 에 `block`(BEGIN·DECLARE 익명 블록·CREATE 루틴, 몸통 안 COMMIT 을 판정이 못 봐 반영 대기로 둔다)과 `ask_engine`(tx-end 이고 MSSQL 이거나 `UNLOCK`) 칸이 있고, MSSQL `CREATE [OR ALTER] PROC|PROCEDURE|FUNCTION|TRIGGER` 는 몸통이 배치 끝까지라 한 문장 검사를 건너뛰고, MySQL 계열 CASE 문장(문장 자리 — 루틴 머리 바로 뒤 포함 — 에서 연 CASE) 안의 `END IF·LOOP·WHILE·REPEAT·FOR` 은 CASE 를 닫지 않고 그 밖의 맨 `END` 와 식 CASE 안의 `;` 는 거절하며(예약어가 아닌 PostgreSQL·DB2 는 판 1 그대로), `SET`·`ALTER SESSION` 뒤 `TRANSACTION`·`CHARACTERISTICS`·`…_READ_ONLY` 는 `write` 다. 갈림길 1(결정 20183.12) — `_SIDE_EFFECT_FUNCS`(권고 잠금·세션 끊기·`dblink`·`OPENQUERY`·`GET_LOCK` 등)가 낱말로 있거나 이 함수·`NEXTVAL`·`SETVAL` 을 인용 이름으로 부르면(`"nextval"(…)`) 모든 엔진에서 read·session 이 아니다. 갈림길 2 — DB2 `MODE DB2SQL BEGIN ATOMIC`, MySQL 계열 `RETURNS <형> UNSIGNED|SIGNED|ZEROFILL BEGIN`, PostgreSQL 머리 `SET 설정 = 값|TO 값|FROM CURRENT` 뒤 `BEGIN ATOMIC` 을 몸통 머리로 받는다. 순수 함수라 JVM·디스크를 쓰지 않는다. | 없음 |
| `plugins/dbbench/dbb_store.py` | **연결 파일과 비밀번호 파일**(이슈 #20183 설계 3절)이다. `<자리>/connections.json`(비밀 없는 연결 행)과 `<자리>/db-secret.json`(`{연결 id: 값}` 한 장)을 0600 으로, 자리(env `WATCHDOG_DBBENCH_DIR`)를 0700 으로 둔다(열려 있으면 좁힌다). `save_conn` 은 이름 1~100자·엔진·호스트(`/`·`@`·`;`·`?`·`#` 금지)·포트 1~65535·URL 직접이면 엔진 접두와 `url_has_credentials` 거짓·옵션의 비밀 키(`CRED_KEYS` 또는 `password` 로 끝나는 키) 거절·`repo` 가 등록 키 안인지를 검사하고, MySQL·MariaDB 는 `allowMultiQueries`(옵션·URL, 대소문자 무시)를 거절한다(문장 판정의 「한 문장」 검사가 글자 훑기라 드라이버가 두 번째 그물이 된다). `ssh` 칸(이슈 #20190)은 `사람@호스트` 또는 `사람@호스트:포트` 꼴만 받고(`_SSH_RE`, 포트는 1~65535) URL 직접 입력과는 함께 못 쓴다(`StoreError`) — 터널 연결의 접속 옵션은 「추가 옵션」으로 고친다. 칸이 없던 옛 행은 `list_conns`·`public_row` 가 빈 값으로 채워 직접 연결이 된다(`_pick`). 비밀 값은 `secret_of`·`bridge_conn` 으로만 나가고 `list_conns`·`public_row` 는 `has_secret` 표지만 싣는다. 쓰기는 모듈 잠금 아래 임시 파일(0600)→`os.replace`, 깨진 JSON 은 덮어쓰지 않고 `StoreError` 로 멈춘다. 파일 이름 `db-secret.json` 은 `fileview.is_secret` 의 `*-secret*` 꼴이라 코드 화면에서 가려진다. | 없음 |
| `plugins/dbbench/dbb_drivers.py` | **JDBC 드라이버 찾기·받기**(이슈 #20183 설계 7절)다. jar 일곱(엔진 여섯, Oracle 은 `ojdbc8`+`orai18n`)의 판과 sha256 을 `JARS` 에 못 박고, `install_jars` 가 `<자리>/jdbc/lib/` 를 갖춘다. 찾는 차례는 자기 lib → 에지 작업대 `lib`(env `WATCHDOG_JDBC_DIR`) → Gradle 캐시 → `~/.m2` → JetBrains `jdbc-drivers` → Maven Central 이고, **어느 자리든 sha256 이 맞을 때만** 쓴다(복사·받기 모두 `.part` → 해시 → `os.replace`, 틀리면 아무것도 안 남는다). 결과는 jar 마다 「있음」·「복사(출처)」·「받음」·「없음」(`--offline`)·「실패: 사유」(한 jar 가 실패해도 뒤 jar 를 이어 하고 성공한 것의 기록은 쓴다)이고 `lib/SOURCES.json` 에 `{파일: 출처}` 를 쓴다. `engine_status` 는 파일 있음만 본다(해시는 화면 요청마다 안 재고 설치 명령이 잰다). `verify_jars` 가 lib 의 jar 를 못 박힌 해시와 대조해 없거나 다른 파일 이름을 돌려준다(다리 띄울 때 부르는 몫). `find_java` 는 env `WATCHDOG_JAVA` → 사이트 설정 `[plugins.dbbench] java` → `~/.jdks` 의 17 이상 중 가장 높은 판. `bridge_problem(env, site_java, engines)` 는 다리를 띄우기 직전에 불러 JDK → `classes/DbBridge.class` → `classes/VERSION` 이 `dbb_bridge.BRIDGE_VERSION` 인지 → jar 해시(`verify_jars` 한 번) 차례로 보고, 막히면 설치 명령 안내를 담은 글을 돌려준다(None = 띄워도 된다). lib 에 있는 못 박힌 jar 는 엔진을 가리지 않고 classpath 에 실리므로 해시가 다르면 늘 막고, 빠진 jar 는 `engines`(기본 전부)의 것만 막는다. `classpath` 는 `classes` 가 첫 칸이고 lib 의 **못 박힌** jar 만 이름순으로 잇는다(떨어진 다른 jar 는 해시 기준이 없어 싣지 않는다). 설치 명령 `plugins/dbbench/bin/dbbench-deps`(`--offline`·`--check`)는 jar 를 갖춘 뒤 다리를 `javac --release 17` 로 `classes.new` 에 컴파일하고 `--version` 이 맞을 때만 도장을 찍어 `classes` 와 바꿔 끼운다(다르면 옛 것을 둔다, javac 가 없으면 「JRE 다」로 멈춘다). `--check` 는 엔진별 준비 줄·JDK 줄·다리 줄과 종료 코드(다 되면 0)를 낸다. 다른 플러그인을 import 하지 않는다. | 없음 |
| `plugins/dbbench/dbb_bridge.py` | **Java 다리와 말하는 쪽**(이슈 #20183 설계 4.3~4.5)이다. 판 도장 `BRIDGE_VERSION` 은 `jdbc/DbBridge.java` 의 `VERSION` 과 같아야 한다. `Bridge(spawn)` 는 콘솔 하나에 다리 프로세스 하나를 쥔다. 첫 `call` 이 띄우고 `ping` 이 `ready_ms`(20초) 안에 와야 준비됨이며, 죽으면 다음 `call` 이 다시 띄운다. 띄우기 직전에 `problem(engines)`(기본 `dbb_drivers.bridge_problem(site_java, engines=(요청 엔진,))`)이 글을 돌려주면 띄우지 않고 `BridgeUnavailable`(409)이다. `classpath` 는 띄우는 순간 있는 jar 만 실으므로 띄울 때의 엔진 집합(`engines_ready`, 기본 `engine_status` 의 ready)을 기억해, 그 뒤 깐 엔진의 요청이 오면 다리를 EOF 로 내리고(다리가 롤백한다) 다시 띄운다. id 받기와 줄 쓰기는 한 잠금 아래라 같은 연결의 줄 차례가 id 차례다. 요청마다 `deadline = wall_ms() + exec_ms` 를 싣고 `exec_ms + grace_ms`(15초) 를 기다린다 — 넘으면 `cancel{req_id}` 를 보내고(기다리지 않는다) `BridgeTimeout`(504), 늦게 온 답은 `late()`(최근 50개)에 든다. `cancel(req_id)` 은 5초 기다리고 다리가 없으면 띄우지 않고 `none` 이다. `running` 은 다리가 그 id 를 찾았다는 뜻이지 끊었다는 뜻이 아니다(메타데이터 동작과 연결 여는 중에는 기한이 끝낸다). 읽는 스레드는 `readline(line_cap + 1)` 로 읽어 상한(32MiB + 1MiB)을 넘는 줄·JSON 이 아닌 줄·EOF 를 다리 고장으로 쳐 걸린 요청을 모두 `BridgeDead`(502)로 깨운다(EOF 글에는 stderr 끝 줄 하나). stderr 스레드는 늘 비우고 끝 20줄만 쥔다(`stderr_tail`). 쉼 점검 스레드가 `min(60, idle_sec / 4)` 초마다 `idle_check` 를 불러 진행 중 0 이고 마지막 요청 뒤 `idle_sec`(15분)이 지나면 stdin 을 닫는다. 줄은 `_write_all` 이 다 쓸 때까지 되풀이해 쓰고(raw 파이프의 짧은 쓰기), `stop()` 은 stdin 을 닫고 `STOP_WAIT_SEC`(15초 = 다리 EOF 마무리 5초 + 연결 정리 5초 + 여유) 기다린 뒤 kill 한다. 판 2 고리 셋(`dbb_tx` 와 잇는다): `hold()` 가 참(반영 대기·모름인 연결이 있다)이면 쉼으로 내리지 않고, 새 엔진을 싣자고 다시 띄우는 것도 `hold()` 거나 다른 요청이 돌면 `RESPAWN_HELD_MSG` 로 409 다(죽은 다리 다시 띄우기는 막지 않는다). 이 새 엔진 갈래는 `hold()` 를 **`_life` 를 쥔 채** 부르므로 `hold()` 는 잠금 없이 답하거나 `bridge.call` 동안 쥐는 잠금을 잡지 않아야 한다(서로 막힘). `on_late(resp)` 는 늦은 답이 늦은 표에 든 뒤, `on_dead()` 는 준비된 다리가 뜻밖에 끝났을 때 프로세스마다 한 번 읽는 스레드가 걸린 요청을 깨우기 **전에** 부른다(깨어난 쓰기가 제 수를 줄이기 전에 `dbb_tx` 가 보게) — 다음 요청·줄 쓰기가 먼저 죽음을 알아도(`_lost`) EOF 에 한 번 부르고, `stop()`·`idle_check()`·띄우기 실패는 부르지 않는다. 둘은 잠금 없이 불리지만 `on_dead` 가 끝나야 걸린 요청이 깨므로, `on_dead` 도 `bridge.call` 동안 쥐는 잠금에 막히면 안 된다. `on_down()`(이슈 #20190)은 SSH 터널을 다리 수명에 묶는 네 번째 고리다 — 다리 프로세스가 내려간 뒤 잠금 없이 불리고, 부르는 때는 쉼 점검이 stdin 을 닫았을 때(`idle_check`)·`stop()` 이 쥔 프로세스를 내렸을 때(쥔 것이 없었으면 안 부른다)·쥔 다리가 뜻밖에 끝났을 때(`on_dead` 로 걸린 요청을 깨운 뒤)다. 새 엔진을 싣자고 다시 띄우는 `_ensure` 갈래는 고리 없는 `_halt()` 를 쓰고 띄우기 실패도 부르지 않는다 — 다시 띄우는 그 요청이 방금 보장한 터널로 붙어야 하기 때문이다. 부르는 순간 다음 요청이 이미 새 프로세스를 자리에 앉혔으면(`_went_down`) 부르지 않아 늦게 온 옛 다리의 고리가 새 다리의 터널을 내리지 못한다. `pid()` 는 통합 시험의 신호용이다. `spawn_jvm(java, classpath)` 는 `-Xmx512m -XX:+UseSerialGC -Dfile.encoding=UTF-8 -cp … DbBridge` 로 띄운다(비밀은 argv 가 아니라 stdin 줄로만 간다). 시험 대역은 `tests/dbb_fake.py` 의 `FakeProc` 다. | 없음 |
| `plugins/dbbench/dbb_tunnel.py` | **SSH 터널 묶음**(이슈 #20190)이다. 연결 행의 `ssh` 칸이 찬 연결이 DB 에 닿는 길이고, 열쇠 `(ssh 대상, 원격 호스트, 원격 포트)` 하나에 `ssh -N -L 127.0.0.1:<지역 포트>:<호스트>:<포트> <대상>` 하나다(`Tunnels.ensure`). `ssh` 는 키 인증만 쓴다 — `BatchMode=yes`·`ConnectTimeout=5`·`ExitOnForwardFailure=yes`·`ServerAliveInterval=15`·`ServerAliveCountMax=3`(오래 사는 터널이 저쪽이 재부팅된 것을 알아채게 한다), 그리고 `ControlPath=none`(누가 ssh 설정에 다중화를 켜도 이 프로세스가 포워딩을 직접 쥐게 한다). 대상에 `:포트` 가 붙으면 `-p` 로 간다. 비밀번호는 이 모듈에 오지 않는다. 터널이 섰는지는 `/proc/net/tcp` 의 LISTEN 행으로 보고(`listening`) 포트에 접속해 보지 않는다 — 접속하면 그 연결이 터널을 타고 DB 에 닿아 서버 로그에 끊긴 접속이 남는다. 5초(`OPEN_WAIT`) 안에 안 서거나 ssh 가 먼저 끝나면 `TunnelError`(글에 ssh stderr 끝 300자)이고 그 글이 502 응답의 `error` 다. 같은 열쇠의 살아 있는 터널은 LISTEN 이 확인되면 그대로 쓴다(죽었으면 내리고 다시 연다). 지역 포트는 콘솔 수명 동안 열쇠에 고정이다 — `close_all` 은 ssh 만 내리고 기억한 포트(`_ports`)는 남기므로 터널이 죽었다 다시 떠도 같은 포트이고 다리(`dbb_bridge`)가 쥔 연결 지문이 바뀌지 않는다. 그 포트를 남이 차지했을 때만 새 포트를 잡고, 그때만 지문이 바뀌어 다리가 새로 연다. 터널 수명은 다리 수명이다 — 언제 `close_all` 하는지는 `dbb_api`(`get_bridge` 의 `on_down`, `reset_bridge`)가 정하고 이 모듈은 모른다. 묶음 잠금은 열기가 끝날 때까지(최대 5초) 쥐므로 다른 터널의 보장은 그동안 기다린다. 시험은 `tests/test_dbb_tunnel.py` 다(`Popen`·포트·시계를 주입 — 루트 conftest 가 시험마다 `subprocess.Popen` 을 갈아 끼우므로 만들 때 묶지 않고 부를 때 기본값을 쓴다). | 없음 |
| `plugins/dbbench/dbb_tx.py` | **트랜잭션 상태 기계**(이슈 #20183 설계 5.1·5.2, 판 2)다. 연결마다 반영 대기(`pending`, 다리가 마지막으로 알린 값)·모름(`unknown_id`, 시간 초과로 결과를 모르는 쓰기)·자동 롤백 시계·한 번 보일 알림·변경 목록(최근 `CHANGES_MAX` 200개, 셈은 `changes_total`)을 쥔다. 「잡힘」= 반영 대기이거나 모름이고, 애매하면 반영 대기로 둔다. 사용자 요청은 모두 `Tx.call(conn_id, op, write=…, exec_ms=…, change=…)` 을 지나 다리로 간다 — 들어올 때와 끝날 때 시계를 다시 건다(읽기도 활동, 내부 요청 `tx_state`·자동 롤백·`rollback_quiet` 의 답은 활동이 아니다). 답은 그 연결이 반영한 마지막 id 보다 새것일 때만 `tx_pending` 을 반영하고(늦게 온 옛 답이 새 상태를 덮지 않게), 모름은 그 id 이상의 답이 푼다. 쓰기가 시간 초과면 모름으로 두고 `SYNC_MS`(2시간) `tx_state` 로 다시 맞추며 예외에 `unknown` 을 단다. 늦은 답(`on_late`)은 결과를 `not-run`·`failed`·`committed`·`rolled-back`·`nothing`·`done` 으로 갈라 알림 한 줄(`LATE_TEXT`)을 남기고, 실행 안 됨·실패면 그 변경을 뺀다. 오류의 `rolled_back`(40xxx·savepoint 를 못 써 전체 롤백)은 「엔진이 전체를 롤백했다」. 다리 죽음(`on_dead`)은 잡힌 연결과 쓰기가 돌던 연결에 「다리가 멈춰 …」(모름이었거나 잡혀 있지 않았거나 커밋·쓰기가 돌던 중이면 「확실하지 않다」 꼬리)를 달고 반영 대기·모름·변경 목록을 비운다(알림과 `last_end_cause` 는 남는다). `tick()` 은 잡혔고 도는 요청이 없고 기한(기본 300초, env `WATCHDOG_DBBENCH_IDLE_MS` 1000 이상)이 지난 연결에 내부 rollback 을 보낸다. `end(conn_id, op)` 는 사용자 commit·rollback(`TX_MS` 30초, 부를 때 읽는다)이고 반영할 것이 없었으면 `reason`(`auto-rollback`·`lost`·`nothing`)을 단다 — 알림 줄이 아니라 `last_end_cause` 를 읽는다. 잡힌 연결은 `<자리>/pending.json`(0600, `{연결 id: 켜진 시각}`)에 적고, 첫 `Tx` 가 그 파일을 읽어 연결마다 「관제소가 다시 떠서 …」 알림을 한 번 두고 `{}` 로 쓴다(없으면 만들지 않고 깨졌으면 덮는다). **잠금은 `RLock` 하나이고 다리 호출은 늘 잠금 밖** — 다리가 `_life` 를 쥔 채 `hold()` 를 부르므로 `held()` 는 잠금 없이 잡힌 집합(통째로 바꿔 끼우는 frozenset)을 읽는다. `query_notice` 는 쿼리 뒤 한 줄(tx-end·엔진 물음·DDL·autocommit 되끄기, 규칙 4·5)을 짓는 순수 함수다(실패한 tx-end 에는 「…커밋됨/롤백됨」을 내지 않는다). | 없음 |
| `plugins/dbbench/dbb_api.py` | **토큰 POST API 16개**(이슈 #20183 설계 3.3·5·6·8·9.1)다 — `engines`·`conns`·`conn-save`·`conn-delete`·`test`·`schemas`·`tables`·`columns`·`data`·`query`·`read`(이슈 #20190, 상한 1MiB)·`cancel`, 판 2 의 `update-row`(상한 1MiB)·`commit`·`rollback`·`tx`(경로 `/dbbench/api/<이름>`). 라우트 함수는 `fn(path, form, token)` 꼴이고 응답은 늘 `ok` 를 싣는 JSON 을 `application/x-dbbench+json` 으로 낸다 — 이 형식은 사외 길 응답 주소 바꾸기의 대상이 아니고(`config.outside_text_type` 거짓), 화면은 요청 본문을 `application/x-dbbench-form` 으로 보내 사외 길 본문 되돌리기도 비킨다(SQL·값이 바이트 그대로 간다, 그물 `test_relay_sql_and_values_pass_unchanged`). 코드는 400 입력·DB 오류 · 404 연결 없음 · 409 드라이버 없음(`engine_status` 가 준비 안 됐으면 다리를 부르지 않는다)·다리 설치 문제 · 502 다리 고장 · 504 시간 초과(`timeout`)·기한 지남(`expired`)이고, 다리 오류 글은 그 연결 비밀번호를 `***` 로 가린다. `get_bridge` 는 잠금 아래 다리 하나를 만들기만 하고(설치 점검은 `Bridge` 가 띄우기 직전에 요청 엔진으로 한다 — 엔진 하나가 빠졌다고 다른 엔진을 막지 않는다), 사이트 설정 `[plugins.dbbench] java` 를 넘긴다. 화면이 지은 `cid` 를 진행 중 다리 id 에 걸어 `cancel` 이 겨눈다 — `cancel` 의 `running` 은 찾았다는 뜻이지 끊었다는 뜻이 아니다. 판 2 — 연결에 닿는 사용자 요청(메타·데이터 보기·쿼리·셀 고치기·커밋·롤백)은 모두 `get_tx()`(콘솔 하나에 `dbb_tx.Tx` 하나, 늦게 만든다)의 `Tx.call` 을 지나고(읽기도 활동), `query` 는 판정이 `read` 가 아니면 쓰기로 보내며(`kind`·`tx_end`·`block`·`ask_engine` 을 다리에 싣는다) 결과와 오류 모두에 `query_notice` 한 줄(`notice`)을, 성공에 그 연결의 `tx` 를 싣는다. 오류 본문에는 `rolled_back`·`undone`·`count`·`warnings`·`committed_before`·`maybe_committed`·맨 위 `tx_pending` 을 옮기고, 결과를 모르는 쓰기(시간 초과 504·다리 죽음 502)에는 `unknown` 을 단다. `update-row` 는 다리 전에 `pk`·`set` 꼴(JSON 열 → 글·null)·한 칸만·PK 열 아님·PK 있음·값 utf-8 `CLOB_EDIT_MAX`(64KiB) 이하를 재고 기한 `dbb_tx.TX_MS` 로 보내며, 변경 목록 줄의 옛 값·새 값은 200자에서 자른다. `commit`·`rollback` 은 `Tx.end` 이고 `reason` 은 성공에만, `tx` 는 `{conns: {id: 상태}}` 다(`tx` 를 싣는 응답은 그 연결의 알림을 꺼낸다). 반영 대기·모름인 연결의 다리에 닿는 칸(엔진·호스트·포트·DB·사용자·옵션·URL, 비지 않은 비밀번호·지우기 — 저장 때와 같은 다듬기로 견준다)을 고치거나 그 연결을 지우면 `confirm_rollback=1` 없이는 409·`need_confirm` 이고, 확인이 오면 조용히 롤백한 뒤 저장·(닫기 → 지우기 → `Tx` 에서 잊기)하며 롤백이 안 되면 502 로 멈춘다. `get_bridge` 는 `GRACE_MS` 를 만들 때 읽고 고리 셋(`hold`·`on_late`·`on_dead`)을 지금 쥔 다리일 때만 지금 `Tx` 에 잇는다(내린 옛 다리의 늦은 답이 새 상태에 닿지 않게), `reset_bridge` 는 다리와 `Tx` 를 함께 버린다(새 다리의 요청 id 는 1 부터라 옛 `Tx` 가 새 답을 옛 답으로 버린다). `test` 는 저장된 연결이든 저장 전 상자든 늘 임시 연결 칸(`t`+8자)에서 열고 끝에 닫는다(열린 칸을 다시 쓰면 서버가 죽은 뒤에도 성공으로 보인다). 임시 칸 열고 닫기는 `_temp_call` 하나이고 `test` 와 `read` 가 함께 쓴다. `read`(이슈 #20190)는 세션용 읽기 길이다 — `bin/db` 가 치고 `op` 는 `query`·`schemas`·`tables`·`columns` 중 하나, 늘 임시 칸(`r`+8자)이라 화면이 쥔 반영 대기·자동 롤백 시계를 건드리지 않는다. `query` 는 `dbb_sql.classify` 판정이 `read` 가 아니면 다리에 닿기 전에 400 이고(쓰기·세션 설정·tx-end·DDL 을 받지 않는다), `max_rows`(1~10,000, 기본 500)와 `timeout_s`(1~600초, 기본 30, 모든 `op` 의 기한)를 받으며, 응답의 `elapsed_ms` 는 라우트에 들어온 때부터 재서 터널 여는 시간도 든다. 알려진 한계: 읽기 판정은 한 겹이다 — 부작용이 있는 함수가 판정 목록에 없으면(예: `pg_reload_conf`) 읽기로 지나가고, 트랜잭션 안에서 일어난 쓰기는 읽은 뒤 닫기 전에 롤백으로 되돌린다. `ssh` 칸이 찬 연결은 `_bridge_call` 이 다리로 보내기 직전 `get_tunnels().ensure(…)` 로 터널을 보장하고 `127.0.0.1:<지역 포트>` 로 바꿔 붙인다(연결에 닿는 모든 요청이 이 한 곳을 지난다). 터널이 안 열리면 다리를 부르지 않고 502 이고 글은 비밀번호를 가린다. 터널 묶음은 첫 터널 연결 때 만들고(`get_tunnels`), `get_bridge` 의 `on_down` 이 다리가 지금 쥔 다리이고 떠 있지 않을 때만 `close_all` 한다(다음 요청이 새 다리를 먼저 띄웠으면 건드리지 않는다). 다리 잠금 밖에서 부르고 `_LOCK` 을 쥔 채 `close_all` 하지 않는다 — 터널 묶음 잠금은 열기를 5초까지 기다린다. `reset_bridge` 도 다리를 내린 뒤 터널을 모두 내린다. 알려진 한계: 쉼 점검의 다리 내림이 터널 보장과 다리가 그 요청을 세는 사이에 끼면 그 한 요청이 실패할 수 있다 — 다음 요청이 터널을 다시 연다. 비슷하게, 옛 다리 읽기 스레드의 늦은 내림 신호가 다음 요청이 죽은 다리를 버린 뒤 새 프로세스를 자리에 앉히기 전에 닿으면 방금 보장한 터널을 닫을 수 있다 — 그 한 요청이 실패하고 다음 요청이 다시 연다. `conn-delete` 는 다리가 떠 있으면 그 칸을 먼저 닫는다. `engines` 의 다리 표지는 JDK·컴파일본·판 도장만 보고 jar 해시는 재지 않는다. 이슈 DB·팀 모듈을 import 하지 않는다(그물 `tests/test_dbb_nosync.py`). | 없음 |
| `plugins/dbbench/dbb_page.py` | **화면 셸**(이슈 #20183 판 1 Task 8)이다. `GET /dbbench` 는 연결 자료가 없는 셸 — 머리(보는 저장소 고르개 자리·아이콘만 단추 「이 화면 단축키」), 사외 길이면 안내 한 줄(「이 화면 내용은 팀 서버를 지난다」, 풀이는 `settings_page.RELAY_RISK` 를 함수 안에서 읽는다), 반영 대기 띠 자리 `#dbb-band`(셸에서는 숨은 빈 자리, 화면 스크립트가 채운다), 공용 거르기 칸(`ui.filter_box`, `data-dbb-filter`), 연결 목록·작업 자리 — 를 내고, 루트 `#dbb` 에 폼 토큰(`data-token`)·`data-own-ptr`(셸 시트의 전체 새로 고침을 비킨다)·`data-relay` 를 싣는다. 디스크(`WATCHDOG_DBBENCH_DIR`)와 프로세스는 건드리지 않는다 — 읽는 파일은 import 때 읽은 화면 스크립트·CSS 뿐이다. `GET /dbbench/dbbench.js` 는 `web/dbbench.js` 바이트를 `text/javascript; charset=utf-8`·`no-cache`·`nosniff` 로 내고, 셸은 그 주소에 내용 sha256 앞 10자를 `?v=` 로 붙인다. | 없음 |
| `plugins/dbbench/web/dbbench.js`·`dbbench.css` | **화면 스크립트와 화면 CSS**(이슈 #20183 판 1 Task 8)다. 자료는 토큰 POST API 로만 읽고(`WD_BASE` 접두, 본문 형식 `application/x-dbbench-form`), 서버 글은 `textContent` 로만 넣는다(DOM 은 `el()` 하나로 짓고, 셸 시트에 넘길 글만 `esc()` 로 짓는다 — HTML 싱크 0, 그물 `test_dbb_page.py`). 연결 목록은 보는 저장소(「전체」·등록 저장소·「공용만」, 마지막 값 localStorage `wd.dbbench.repo`)대로 묶음(저장소 / 공용 / 「등록 안 된 저장소: <키>」)을 짓고 행마다 상태 넷(붙음·확인 중·실패·드라이버 없음 — 색+아이콘+글)을 단다. 연결 상자(엔진 고르개·기본 포트·SSH 터널(선택) 칸·URL 직접 입력·비밀번호 「있음」 표지와 지우기·추가 옵션·저장소)의 「연결 확인」은 저장 전 칸으로 `test` 를 부르고 결과(제품·버전·드라이버·ms 또는 원문·SQLSTATE·한 줄 풀이)를 단추 줄 바로 위에 보인다. `engines` 의 `bridge.ready` 는 「설치됨」으로 말하지 않는다(준비 안 됐을 때만 안내 한 줄, 엔진마다 준비는 엔진 칸, 뒤 요청의 409 는 그 글 그대로). 폰은 층 셋을 `history.pushState` 로 쌓고, 연결 행 길게 누르기(500ms·8px·진동 10ms)가 셸 시트(`esqSheet.open`)를, 맨 위 당기기(80px, 왼쪽 20px 안 시작 무시)가 다시 읽기를 한다. 띠 자리는 폰에서 하단 탭 바로 위다(`--dbb-nav-h`). 화면 키는 `n`(연결 추가)만 window capture 에서 받아 `preventDefault` 한다(`f` 는 공용 거르기 칸 몫, `g` 대기 중·글 칸·뜬 창에서는 비킨다). 판 2 반영 대기 띠 — 서버 `tx` 를 `TX` 에 쥐고 잡힌 연결마다 한 줄(데스크톱 머리 아래: 연결 — 반영 안 된 변경 N건·「변경 보기」(표·PK·「전」에서 「후」로·SQL)·남은 시간·롤백·커밋, 폰 하단 탭 위: 한 줄 단추 → 셸 시트)을 그린다. `tx` 를 싣는 응답은 서버가 그 연결 알림을 이미 꺼냈으므로 받을 때마다 `applyTx` 로 반영하고(알림 글은 알림 줄에, 그 연결의 열린 표 탭은 다시 읽기), 오류 본문에는 `tx` 가 없어 `loadTx(id)` 로 다시 읽는다. 보낸 차례(`txMark`)를 연결마다 기억해 늦게 온 옛 답이 새 상태를 덮지 않는다. 잡힌 연결이 있을 때만 3초마다 묻고 남은 시간은 1초마다 줄이며 60초 이하면 빨강(`priority_high`·「곧 자동 롤백」)이다. 커밋·롤백 앞 확인 창은 없고(판단 18) 채운 단추는 띠의 「커밋」뿐이다(판단 17, 데스크톱 띠와 폰 시트가 `txBtns` 하나로 짓는다). SSH 칸은 `사람@호스트` 를 받고 URL 직접 입력을 켜면 막히고 보내지도 않으며(호스트·포트는 SSH 서버에서 본 주소다), 연결 목록·트리의 위치 글에 `· SSH <대상>` 이 붙는다(`where`·`hostOf`). 트리 연결 상태에 「반영 대기」·「확인 중」이 붙고, 지금 저장소 목록 밖의 잡힌 연결은 수만 한 줄로 보인다. 연결 고치기·지우기의 409·`need_confirm` 은 확인 창(「롤백하고 저장」·「롤백하고 지우기」) 뒤 `confirm_rollback=1` 로 다시 보낸다. 화면 키 `c` 는 띠의 「커밋」에 초점만 둔다. 폰에서 띠가 서 있으면 셸의 떠 있는 ＋ 를 띠 위로 올린다. 판 2 셀 고치기(판단 19~23·30·43) — 표 데이터 탭만 고친다(쿼리 결과는 「표를 열어 고친다」). `editBlock` 이 PK 없는 표·PK 열(툴팁)·이진·64KB 넘게 잘린 CLOB 을 까닭 글로 막고, PK 없는 표는 격자를 보인 채 머리에 까닭과 「쿼리 탭에 UPDATE 틀 넣기」를 둔다. 데스크톱은 두 번 누르기·`Enter`·`F2` 로 칸 안 글 칸 + 아래 팝(열·타입·NULL 안 됨·지금 값, 「NULL 로」, 취소 Esc·적용 Enter — 줄바꿈 든 값은 글 상자에 Shift+Enter), 폰은 칸 한 번 누르기로 셸 시트(열 머리 누르기는 열 정보 시트)다. NULL 됨은 `columns` 를 조용히 읽어 쥔다. 값이 같으면 보내지 않고 utf-8 이 `CLOB_EDIT_MAX`(65536, 서버와 같다 — 그물 `test_clob_edit_max_matches_server`)를 넘으면 막는다. `update-row` 성공 답의 `tx` 는 늘 반영하고 오류 뒤에는 `loadTx`; 실패는 글 칸을 연 채 팝·시트 안에 원문·SQLSTATE·「앞서 고친 N건」(보내기 전 `changes_total`)을 보이고, `undone: all` 이면 알림 줄 + 표 다시 읽기, 504·모름이면 칸을 닫고 표지는 띠가 푼다. 칸 표지는 서버 `tx.changes`(표·PK·열)에서 그린다 — `.dbb-chg`(경고 바탕 + 왼쪽 3px, 낭독 「반영 대기」)·`.dbb-unk`(`hourglass_top` + 보낸 값, 서버가 200자에서 자른 값은 「…」). 쿼리 쓰기는 잡혔으면 「N행 바뀜 — 아직 반영 전이다」, 쿼리 뒤 `notice` 는 결과·오류 위 한 줄이고, DDL 을 바로 커밋하는 엔진(`DDL_AUTO`)은 편집기 아래 안내가 반영 대기 연결에서 DDL 첫 낱말을 쓰면 `priority_high` 경고로 바뀐다. | 없음 |
| `plugins/dbbench/jdbc/DbBridge.java` | **Java 다리**(이슈 #20183 설계 4절)다. 콘솔 하나에 오래 사는 JVM 하나로, stdin 요청 한 줄(JSON)마다 stdout 응답 한 줄을 쓴다. 연결 id 마다 칸 하나(Connection·단일 스레드 큐)라 같은 연결은 들어온 차례, 다른 연결은 서로 막지 않는다. `ping`·`cancel` 은 큐를 거치지 않고(`cancel` 은 도는 문장이면 `Statement.cancel`, 줄 섰으면 꺼낼 때 expired), 큐에 서는 동작은 `close`·`test`·`schemas`·`tables`·`columns`·`select`·`query`·`update_row`·`commit`·`rollback`·`tx_state` 다(판 도장 `2`). 쓰기를 거를지는 파이썬 판정 몫이고, 다리는 칸마다 반영 대기(`Slot.pending`)를 쥐어 모든 응답의 `tx_pending` 에 싣는다 — 쿼리는 `kind` 로(tx-end·ddl-autocommit 거짓, session 그대로, read 는 결과 집합 없이 갱신 수가 나올 때만 참, 그 밖·블록 참), 결과에 실행 전 값 `was_pending`. `commit`·`rollback`·`tx_state` 는 연결을 열지 않고, 칸이 없으면 칸을 만들지 않고 바로 답한다. `committed`·`rolled_back` 은 `was_pending` 이고, commit 이 던지면 롤백(그것도 던지면 버리기) 뒤 `rolled_back` 오류(연결 없이 반영 대기인 commit 도), rollback 이 던지면 버리고 연결을 비운다. 쿼리 뒤 엔진 물음(규칙 4·5): tx-end 이고 `ask_engine`(MSSQL·`UNLOCK`)이면 `txOpen`(Oracle `LOCAL_TRANSACTION_ID`·MariaDB `@@in_transaction`·MSSQL `@@TRANCOUNT`·MySQL 은 `SELECT 1` 뒤 connector-j 공개 메서드 사슬을 `getMethod` 로, PG·DB2 는 모름 — 문장 시한 5초)으로 `tx_open` 을 싣고 반영 대기를 정한다(모름이면 MSSQL 참·`UNLOCK` 실행 전 값). `read` 밖 쿼리마다 autocommit 이 켜졌으면(`getAutoCommit`·MySQL 계열 `@@autocommit`·MSSQL `@@OPTIONS & 2`) 다시 끄고 `autocommit_reset`(앞선 반영 대기가 커밋됐으면 `committed_before`)을 싣는다 — MySQL 계열에서 이 확인이 08xxx 밖으로 던지면(취소의 KILL QUERY 등) 문장은 된 것이라 성공으로 답하고 반영 대기·경고 `AUTOCOMMIT_PROBE_FAILED` 를 싣는다 — MSSQL 은 엔진이 열린 트랜잭션이 없다고 할 때만 반영 대기를 끈다. PG `session` 은 반영 대기가 아니면 실행 뒤 커밋한다(PG 의 `SET` 은 읽기 뒤 rollback 에 지워진다). 엔진 오류 뒤는 `afterError`(규칙 8)가 정리한다: 40xxx·`SQLTransactionRollbackException`(Oracle 은 40xxx 만 — 그 형을 문장만 되돌리는 ORA-08177 에도 쓴다)은 rollback·`rolled_back`, 08xxx 는 연결 비움·`rolled_back` = 실행 전 반영 대기, PG 의 그 밖 오류는 rollback(같은 꼴), ddl-autocommit 실패는 엔진에 물어 `committed_before`(커밋됨)·`maybe_committed`(모름, 반영 대기 그대로), Oracle ORA-00060(61000)과 MySQL 계열 잠금 대기 시한 1205(connector-j 는 40001 로 낸다 — 엔진은 `innodb_rollback_on_timeout` 기본 OFF 에서 문장만 되돌린다)는 그대로다(MSSQL 의 1205 는 교착 희생자라 40xxx 길). `update_row` 는 `getPrimaryKeys` 와 맞는 PK 로 한 칸만 `?` 바인딩 UPDATE 하고(`bind` 가 글을 열 타입으로 — 날짜·시각은 ISO, 이진 열은 거절) `cellUpdate` 가 savepoint 로 감싼다(규칙 6): 1행이 아니거나 오류면 그 칸만 되돌려 오류 `undone:"savepoint"`, savepoint 를 못 쓰면 전체 롤백 `undone:"all"`·`rolled_back`, 40xxx·08xxx 는 그대로 던진다. `select` 는 `pk` 와 열마다 `vkind`(`bytes`·`clob`·`date`)를 싣고 CLOB 머리를 `DATA_CLOB_HEAD`(65536자)까지 담는다(쿼리는 4096자). 연결은 늘 autocommit 을 끄고 열고, 반영 대기가 없으면 읽은 뒤 rollback 해 스냅샷·잠금을 놓는다. 접속 지문(SHA-256)이 바뀌었거나 옛 연결이 닫혔으면 옛 연결을 rollback 뒤 닫는다 — 그때 반영 대기였으면 조용히 새로 열지 않고 `rolled_back` 오류로 거절한다(다음 요청이 새로 연다). 기한이 지난 요청은 실행하지 않고, 문장 시한은 남은 시간으로, 네트워크 시한은 남은 시간 + 5초로 건다(시한·abort 는 칸 큐가 아니라 따로 둔 보조 스레드 풀로 — 칸 큐는 그 문장이 쥐고 있다). 식별자는 `getIdentifierQuoteString` 으로 감싸고, 행 바이트가 32MiB − 64KiB 를 넘으면 `truncated_reason:"bytes"` 로 멈춘다. stdin EOF(줄 선 요청에 `EOF_DRAIN_MS` 5초까지 답한 뒤)와 JVM 종료 훅 두 길이 같은 `shutdownAll`(한 번만)로 연결마다 rollback(실패하면 abort) 뒤 닫는다 — 연결마다 정리를 보조 풀에서 함께 돌리고 `SHUTDOWN_MS`(5초)까지만 기다린다. stderr 에는 `[dbbench]` 수명 줄과 op 이름·예외 클래스 이름만 쓴다. JSON 은 파일 안 작은 읽기·쓰기 클래스다. `--version`·`--selftest`(DB 없이 JSON 왕복과 요청 줄 판독, Proxy 가짜 연결로 `cellUpdate`·`bind`·엔진 물음·autocommit 되끄기·오류 뒤 정리·연결 잃음). 컴파일은 `bin/dbbench-deps` 만 한다. | 없음 |
| `plugins/dbbench/jdbc/DbItSetup.java` | **엔진 통합 시험 준비 문장 실행기**(이슈 #20183 Task 10)다. stdin 한 줄 `{conn, sql:[…]}` 을 autocommit 켠 연결로 차례로 실행하고 `{"ok": …}` 한 줄을 찍는다. `DbBridge` 의 JSON·연결 열기를 함께 쓴다. 콘솔은 부르지 않는다. | 없음 |
| `plugins/dbbench/bin/dbbench-testdb` | **엔진 통합 시험용 컨테이너 여섯**(이슈 #20183 설계 10.2)이다. 사람이나 controller 세션이 돌린다 — 관제소 시험 레인과 구현 subagent 는 부르지 않는다. `up [엔진…]`(기본 여섯)은 이름 `dbbench-it-<엔진>`, 다이제스트로 고정한 이미지(`SPECS`), 바인드 `127.0.0.1:25311~25316` 으로 띄우고, 이미 있는 이름은 덮지 않고 건너뛴다(파일의 그 칸을 그대로 둔다). 비밀번호는 `up` 마다 새로 짓고(MSSQL 복잡도) argv 가 아니라 0600 임시 `--env-file` 로 넘긴 뒤 지운다. 준비 판정은 엔진마다 로그 글 또는 컨테이너 안 명령(MariaDB `healthcheck.sh`, PostgreSQL 은 초기화 중 소켓만 여는 임시 서버를 비키려고 `pg_isready -h 127.0.0.1`, MySQL 은 `port: 3306` 이 든 「ready for connections」 줄)이고 최대 15분 기다린다(멈춘 컨테이너는 로그 끝을 비밀번호를 가려 보인다). 접속정보는 `--out`(기본 `$XDG_RUNTIME_DIR/dbbench-it/conns.json`, 폴더 0700·파일 0600)에 `{엔진: {engine, host, port, database, user, secret, schema}}` 꼴로 쓴다. `down` 은 이 여섯 이름만 `docker rm -f` 하고 파일에서 그 칸을 뺀다, `json` 은 파일 자리를 찍는다, `seed-demo` 는 postgresql 에 화면 캡처용 `dbb_demo` 5행을 `DbItSetup` 으로 만든다. | 없음 |
| `plugins/dbbench/bin/dbbench-integ`·`tests/integ_engines.py` | **엔진 통합 시험**(이슈 #20183 설계 10.2, 판 1 몫)이다. `dbbench-integ <접속정보.json> [pytest 인자…]` 가 임시 `WATCHDOG_DBBENCH_DIR` 에 `dbbench-deps` 로 드라이버·다리를 갖추고 `WATCHDOG_DBBENCH_TEST_DBS`·`WATCHDOG_DBBENCH_IDLE_MS=3000` 으로 관제소 디렉터리에서 `integ_engines.py` 를 pytest 로 돈 뒤(루트 conftest 가 함께 실린다) 임시 자리를 지운다. 파일 이름이 `test_` 로 시작하지 않아 관제소 레인이 모으지 않는다(그물 `test_dbb_plugin.py::test_integ_file_is_not_collected_by_the_lane`) — 임시 자리 없이 직접 돌리면 모두 건너뛴다(라이브 자리에 쓰지 않게). `test_scenario1` 은 파일에 키가 있는 엔진만 연결 확인 → `DbItSetup` 으로 `dbb_it_s1` 만들기 → 스키마·표·열(PK·nullable·기본값)·데이터·읽기 쿼리 → 연결 칸 닫고 표 지우기, `test_closed_port_is_a_connection_error_not_no_suitable_driver` 는 여섯 엔진 모두 컨테이너 없이 닫힌 포트에 400 이고 「No suitable driver」 가 아님을 잰다. 판 2 는 설계 10.2 표의 규칙 1~9·시나리오 2~6 을 함수 29개로 더해 판 1 셋과 합쳐 32 × 6 = 192칸이다 — 엔진별 차이는 `DIALECT` 표 하나(글 열·LOB·잠자기 `sleep_n`·끊을 수 있는 `loop`·`one`·끝 문장·MSSQL `READPAST`·32MiB `big`), 같은 좌표의 연결 기록 둘은 `_two`(끝에 `confirm_rollback=1` 로 지운다), 표는 `dbb_it_` 로 시작해 끝에 지운다. 엔진 성질로 못 도는 칸은 까닭을 단 건너뜀이고(계획 「10.2 표 ↔ integ 시험」의 기대 수), 다리를 내리거나 죽이는 시험은 `finally` 에서 `reset_bridge()` 한다. 반영 대기를 쥔 단계 사이는 3초 안이다(오래 기다리면 `_keep_busy` 가 읽기로 깨운다). 맨 끝 「추가 실측」 9개(Oracle DATE 타입·ORA-00060·ORA-08177, MySQL 계열 TINYINT(1)·잠금 대기 1205·`tx_open`, MSSQL 루틴 머리 뒤 둘째 문장, DB2 날짜 바인딩)는 띠가 엔진이 쥔 것과 같은지를 단언하고 잰 값을 「엔진 실측」 경고 줄로 남긴다. | 없음 |

#### gitbench

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/gitbench/gbfar.py` | **작업자 PC 의 저장소**(이슈 #20676 판 5)를 읽고 쓴다. 키는 `r:edge@w1` 꼴이고, 읽기 동작 하나가 그 PC 의 창구(`farside` 의 동사 `bench`)에 물음 하나다. 그 PC 는 값을 스스로 다시 보고(`answer`) 같은 읽기(`gbpage.read`)를 돌린다. 저장소 목록은 PC 를 기다리지 않는다(`rows`). 못 읽은 까닭은 닿지 않는다·거절했다·바쁘다·그 PC 에 없다·읽다가 졌다로 갈린다. 쓰기 하나는 부탁(`errand` 의 `bench`) 하나이고 그 PC 의 `do` 가 `gbpage.write` 를 돌린다. 답을 잃으면 `asked.json` 에 「됐는지 모른다」로 남고 `look` 이 가린다. 즐겨찾기와 지운 기록은 관제소의 파일이다. | [`plugins/gitbench/README.md`](../plugins/gitbench/README.md) |
| `plugins/gitbench/gbstore.py` | **작업대의 로컬 저장**(이슈 #20182 판 3)이다. 브랜치 즐겨찾기(`favorites.json`, `{저장소 키: [전체 ref]}`)와 지운 브랜치 기록(`deleted.json`, `{저장소 키: [{name, sha, at}]}`, 최근이 앞·저장소마다 50개), 다른 PC 에 시켰고 됐는지 모르는 쓰기(`asked.json`, 저장소마다 하나)를 `wdhome.path("gitbench")`(0700 폴더·0600 파일·임시 파일 → `os.replace`, 프로세스 안 잠금 하나)에 둔다. 경로는 `store_dir()` 하나에서만 나와 시험이 그것을 `tmp_path` 로 바꾼다. 깨진 파일은 읽기도 쓰기도 거절하고 덮어쓰지 않는다. tracker DB 를 열지 않고 팀 서버로도 안 간다(`test_gbsync.py`). | [`plugins/gitbench/README.md`](../plugins/gitbench/README.md) |

#### google

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/google/mail_drafts.py` | **회신 초안 체류 알림**(이슈 #363)이다. 임시보관함에서 문턱을 최근 넘은(24시간~7일) 회신 초안만 이름을 불러 하루 1건 알린다. 더 오랜 것은 재고로 건수만 세고 월요일에 한 번 부른다. 체류시간은 Date 헤더가 아니라 INTERNALDATE 로 잰다(초안엔 Date 가 없다). 발송은 하지 않는다. | `plugins/google/mail_drafts.py` 절(사람 기억에 걸린 트리거) |
| `plugins/google/draft_prune.py` | **임시보관함 오래된 초안 정리**(이슈 #2138)다. 매주 월요일 저장한 지 30일 넘은 초안을 `gmail.py prune-drafts --yes` 로 휴지통에 옮기고, 옮긴 건수가 0 이 아니면 한 줄 알린다. 나이는 INTERNALDATE 이고 이동은 UID 로만(전후 대조) 한다. 체류 알림(월 08:20)보다 먼저 돌아 월요일 재고 셈에 치울 초안이 섞이지 않는다. 영구 삭제는 하지 않는다. | `plugins/google/mail_drafts.py` 절(사람 기억에 걸린 트리거) |
| `plugins/google/calendar_page.py` | `/plan` 의 달력 보기 셋(`render_view`, `reg.view` 로 등록 — 이슈 #148, 합침은 #2348 판 3)이다. **날짜의 정본**이다. 간트는 순서와 기간, 달력은 날짜로 갈라 둔 자리다. | `plugins/google/calendar_page.py` 절 |
| `plugins/google/calsync.py` | **달력 미러**(이슈 #148 후속)다. 전용 구글 캘린더 ↔ 로컬 `cal_event`. | `plugins/google/calsync.py` 절 |
| `plugins/google/premeet.py` | **「지난번 이야기」의 자료**(이슈 #20789)다. 일정의 고객을 `customer.py` 로 정하고, 지난 회의·하기로 한 것·열린 이슈·최근 메일을 모은다. 받아 두는 것은 메일뿐이고 나머지는 열 때마다 새로 읽는다. 표 `premeet` 는 일정마다 한 줄이고 90일 지난 줄은 지운다. 고객 이름과 메일 제목이 들어 팀 서버로 보내지 않는다. 설정 정의(`premeet.*`)도 여기 있다. | [`console-screens.md`](console-screens.md) 「`/assist/meet` 지난번 이야기」 |
| `plugins/google/premeet_page.py`·`web/premeet.{js,css}` | 「지난번 이야기」 한 장, 기록과 고객 이름 화면, 고치는 HTTP 자리다(이슈 #20789). 화면의 몸은 서버가 그리고 `premeet.js` 는 판 열기와 접고 펴기, 거르기, 탭 바꾸기, 보내기, 몸(`#pm`)과 메일 카드 갈아 끼우기를 한다. 스크립트가 직접 짓는 글은 못 고치고 못 받은 까닭, 고객 빼기의 「한 번 더 누르면 뺀다」, 달리 부르는 이름의 단추다. | 같은 절 |
| `plugins/google/cal_soon.py` | **일정 임박 알림**(google 의 tick `calendar`)이다. 5분 일은 판정하지 않고 창에 든 일정을 콘솔에 넘겨 장이 있으면 그 알림을, 없으면 지금까지의 「곧 시작」을 낸다. 일정 하나에 알림은 하나다(같은 dedup). | 같은 절의 「알림」 |
| `plugins/google/briefing.py` | **일일 브리핑**(이슈 #559, #602)이다. 평일 «개시»와 «마감»이 있다(시각은 배치 화면이 정본). `collect`(집계, 코드) → 세션이 쓰는 `note.json`(판단) → `publish`(렌더와 발행, 코드)의 3단이다. 경로 상수는 `briefing_paths.py` 가 SOT 이고, 배치 등록은 `gjobs.py` 의 `day-open`/`day-close`, 라우트는 `gscreens.py` 의 `/briefing/<날짜>/<슬롯>` 이다. | `plugins/google/briefing.py` 절 |
| `plugins/google/gapi/`, `plugins/google/google_gapi.py` | **구글 도구 자리**(판 F, 이슈 #1021)다. 관제소가 subprocess 로 부르는 `gcal.py`, `gmail.py`, `gchat.py` 와 순수 로직(`gcal_core`), `html2text` 가 여기 산다. 옛 자리(`tools/gmail/*.py`, `tools/lib/html2text.py`)는 심링크다. 비밀값과 토큰은 `gpaths.py` 가 정하는 `~/.watchdog/google`(없으면 옛 `tools/gmail` 폴백)에 있고, 구글 라이브러리는 `~/.watchdog/google/venv`(`plugins/google/bin/setup-venv`)에 있다. `google_gapi.py` 는 판 G 에서 호출자 다섯(`assist`, `calsync`, `chat`, `mail_drafts`, `weekly_report`)과 함께 플러그인 안으로 옮겼고, 그들에게 `GAPI_DIR`(모듈 상대, `<제 위치>/gapi`)와 `GOOGLE_PY` 를 준다. | 없음 |
| `plugins/google/plugin.py` | **google 플러그인 등록**(판 G, 이슈 #1022)이다. 비서와 메일 초안, 채팅, 달력과 동기화, 브리핑, 주간 현황이 이 디렉터리에 산다(옛 오늘 화면 `today.py` 는 #2348 판 4 로 걷었다). 표 자리(`reg.schema`)로 채팅 표 둘과 `cal_event` 를 내고, 이슈를 지울 때 그 행을 함께 지우는 훅을 건다.<br>그 밖에 화면과 조각, 폼 POST, 이슈 상세 채팅 카드, 발사 프롬프트 조각 `issue_chat`, 전 화면 스크립트 `web/caldrag.js`, 일정 임박 tick, 달력 설정 둘, `/plan` 의 보기 셋(`reg.view` 월·주·일, #2348 판 3), 배치 잡 다섯(`gjobs.py` — 다섯째는 임시보관함 오래된 초안 정리 `draft_prune.py`, 이슈 #2138), 메뉴 칸 하나(비서)를 등록한다. 달력은 메뉴 칸도 `/calendar` 화면도 없다 — 일정 `/plan` 의 월·주·일 보기이고 옛 `/calendar` 는 코어 흡수 표(`console.ABSORBED`)가 `view`·`off`·`src` 를 옮겨 302 한다(#2348 판 3, 일정 상세 `/calendar/event/<id>` 와 폼 POST 는 그대로). 채팅 방 화면은 메뉴 칸 없이 비서 아래 `/assist/chat` 이다(#2348 판 2 — 옛 `/chat` 은 코어 흡수 표가 302 로 보낸다). 화면 어댑터는 `gscreens.py`, 임박 tick 은 `cal_soon.py` 다. 「지난번 이야기」(`premeet.py`·`premeet_page.py`, 이슈 #20789)의 표, 설정 칸, `/assist/meet` 라우트와 화면도 여기서 등록한다(옛 로드맵 일정 줄 `roadmap_cal.py` 는 #2348 판 3 로 걷혔다).<br>끄면 콘솔은 그대로 뜨고 루트는 첫 화면(고르지 않았으면 이슈)으로 간다. 그 화면과 메뉴, 잡, tick, 설정 칸, 채팅 카드가 함께 사라지고 표와 데이터는 남는다. 주간 현황(`weekly_report.py`)은 등록이 아니라 유닛 `weekly-report.service` 가 부르는 스크립트다. | `plugins/google/calsync.py` 절(끈 설치의 `cal_event`) |

#### meetings

| 파일 | 책임 | 상세 |
|---|---|---|
| `plugins/meetings/`(`meetings.py`·`share.py`·`web/meetings.{css,js}`·`spk/*`·`bin/{spk,stt}-*`) | 회의록과 화자 식별 트랙이다. 목록과 한 건 화면의 꼴과 손맛은 이 플러그인의 `web/` 에 있다. | **[`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) SOT** |
| `plugins/meetings/picks.py`·`pickroute.py` | 회의록의 할 일 고르기다(이슈 #20788). `picks` 가 `picks.json` 의 읽고 쓰기, 갈래, 짝짓기, 고르기 적용, 판 JSON 을 맡고, `pickroute` 가 그 JSON 라우트, 정리 완료 알림, 알림 거두기 판정, 목록 상태를 맡는다. 기록의 꼴과 짝짓기 규칙의 정본은 `MEETINGS.md` 「할 일 고르기」다. | [`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) 「할 일 고르기」 |
| `plugins/meetings/picks_page.py`·`web/picks.{js,css}` | 회의록 한 건 화면의 고르는 자리다(이슈 #20788). 폰은 지금 줄과 아래 단추 넷, 데스크톱은 오른쪽 칸이다. | 같은 절의 「화면」 |
| `plugins/meetings/reply.py`·`bin/meeting-done`·`bin/meeting-reply` | 회신 초안 세션과 결과 받기, 말없이 끝난 세션을 거두는 5분 일, 그리고 정리 세션과 회신 세션의 끝 명령이다(이슈 #20788). | 같은 절의 「알림」·「회신 초안」 |
| `plugins/meetings/join.py`·`joinfile.py` | 나뉜 녹음을 회의록 하나로 합치기다(이슈 #20811). `join` 이 합치기, 더하기, 되돌리기, 지우기, 이어진 녹음 알아보기, 하나로 받기의 기다림을 맡고, `joinfile` 은 정본 `join.json` 을 읽기만 한다(콘솔과 `spk-venv` 가 함께 싣는다). 바꾸는 일은 `join.locked()` 안에서 한다. | [`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) 「나뉜 녹음 합치기」 |
| `plugins/meetings/join_page.py`·`join_pick.py`·`web/{join.js,joinnav.js,join.css}` | 합치기의 화면이다. 확인 화면, 회의록 머리와 목록의 줄, 카드의 「하나로 받기」, 목록에서 고르기를 그린다. 판정은 `join` 이 한다. | [`console-screens.md`](console-screens.md) 「나뉜 녹음 합치기」 |
| `plugins/meetings/joinroute.py` | 합치기의 라우트, 이어진 녹음 폰 알림, 5분 일이다. 5분 일은 끝낼 묶음을 콘솔에 넘기기만 해서 합치기와 정리 발사가 한 프로세스에 모인다. | 「나뉜 녹음 합치기」 |
| `plugins/meetings/audiofind.py` | 글의 메타에서 소리 파일을 찾고 길이를 잰다(`spk/identify.py` 에서 갈랐다). 표준 라이브러리만 써서 콘솔과 `spk-venv` 가 함께 싣는다. | 머리말 |
| `plugins/meetings/photos.py` | 찍은 사진 묶음의 저장소다(이슈 #20792). `photos/`(다 받은 묶음)와 `photo-in/`(받는 중)을 읽고 쓰는 자리는 여기 하나다. 설정은 읽지 않는다. | [`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) 「찍은 사진」 |
| `plugins/meetings/photofit.py` | 사진이 어느 회의록의 것인지 녹음의 시작과 끝으로 재고, 붙이고 떼고 지운다. 「둘이 맞는다」 알림과 5분 일이다. | 「찍은 사진」 |
| `plugins/meetings/photoread.py`·`bin/photo-done` | 사진을 글로 옮기는 가둔 세션, 끝 받기, 진 것 거두기, 회의록 정리에 건네는 `photos.md`. | 「찍은 사진」, [`console-paths.md`](console-paths.md) 「찍은 사진」 |
| `plugins/meetings/photodoor.py` | 사진의 문 두 제공자 `app_photo`·`photo_note` 다. 저장은 `photos`, 짝짓기는 `photofit`, 옮기기는 `photoread` 에 넘긴다. | 머리말 |
| `plugins/meetings/photo_page.py` | 회의록의 사진 카드와 머리의 물음, 사진 메모, 목록의 줄, 그 단추의 동작이다. | [`console-screens.md`](console-screens.md) 「찍은 사진」 |
| `plugins/meetings/web/photos.js`·`photos.css` | 사진과 글 견주기, 글 고치기, 옮기기, 복사, 이슈로의 손맛과 사진 카드의 꼴이다. 사진이 있는 화면에만 싣는다. | 「찍은 사진」 |
| `plugins/meetings/web/photoadd.js`·`photoadd.css` | 「사진 붙이기」와 옮긴 뒤의 줄이다. 사진이 하나도 없는 회의록에도 실리고 `photos.js` 가 도우미를 빌려 쓴다. | 「찍은 사진」 |
| `plugins/meetings/meetsheet.py` | 지난 회의의 요점과 할 일을 `meeting_sheet` 제공자로 내준다(이슈 #20789). 읽기만 하고 원문(`raw.txt`)은 열지 않는다. 「지난번 이야기」가 읽는다. | 머리말 |
| `plugins/google/draftbox.py` | `mail_draft` 제공자다(이슈 #20788). 글 하나를 받는 사람 없이 Gmail 임시보관함에 넣고 보내지 않는다. 같은 제목의 옛 초안은 치우지 않는다. | 없음 |
| `plugins/google/custprov.py` | `customer_mail`·`customer_event` 제공자다(이슈 #20796). 메일 받기는 `premeet` 의 것을 함께 쓰고 고객은 가리지 않는다. 다가오는 일정은 받아 둔 `premeet` 표와 비서의 일정 캐시만 본다 | 없음 |
| `plugins/meetings/memos.py` | 음성 메모 트랙(`/memos`)이다. 10분 이하 녹음의 경량 자매 트랙이고 화자 식별과 공유가 없다. 인입 분기는 `plugins/meetings/spk/audio_ingest.py`, spec 은 `specs/2026-08-14-voice-memo-track-design.md` 다. | 없음 |
| `plugins/meetings/apprec.py` | 폰 앱이 보낸 녹음의 저장소다(이슈 #20594). 녹음마다 `<상태 뿌리>/app-rec/<id>/` 폴더 하나이고 콘솔과 venv 수거기가 `flock` 을 걸어 함께 쓰므로 표준 라이브러리만 쓴다. 큰 파일의 해시와 `fsync` 는 잠금 밖에서 한다. 지운 녹음은 시각과 크기만 든 표시(`deleted`)로 90일 남고 `load`·`all_recs()` 에는 안 나온다(`all_recs(deleted=True)` 만 준다). 음성메모(`quick`)는 하루 300개를 따로 세고, 끝난 것과 지운 표시를 안 지운다 — 없어지면 폰이 다시 보낸 것이 되살아난다. 그 소리를 회의록·메모로 다시 보내면 `turn` 이 한 잠금 안에서 종류를 바꿔 처음부터 옮기게 하고 아이디어 폴더를 지운다(이슈 #20742, `name` 은 inbox 파일 이름이라 안 바꾼다). 계약과 저장 꼴은 `plans/2026-12-22-mobile-app-20594-p3-console.md`. | 없음 |
| `plugins/meetings/thoughts.py` | 폰의 음성메모가 글이 된 뒤의 저장소다(이슈 #20744). `<상태 뿌리>/quick/<id>/` 에 `meta.json`·`text.txt`·`audio<확장자>` 를 두고, `meta.json` 을 마지막에 쓰고 마지막에 지운다. 정리 세션을 띄우지 않고 저절로 지우는 것도 없다. 고치는 일은 모두 `apprec` 의 잠금 안에서 한다. 지울 때는 지운 표시를 폴더보다 먼저 적고, 글이 되기 전의 것은 소리부터 지운다. 글이 되기 전의 소리는 `meta.json` 없이 `audio<확장자>` 만 있어 목록에 안 선다 — 백업에서 `quick/` 만 되살렸으면 그 파일을 직접 꺼낸다. 설계는 `specs/2026-12-26-quick-rec-20744-design.md` 3절. | 없음 |
| `plugins/meetings/ideacall.py` | 제공자 `idea_call`(이슈 #20896). 끝난 아이디어 통화를 아이디어 항목으로 남기고, 다시 들은 글로 바꾸고, 정리 세션을 띄운다. 이어 갈 글(`seed`, 푸는 것은 `ideafrom`)과 아직 정리 안 한 녹음에서 찾기(`search`)도 준다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/ideafrom.py` | 이어 가는 통화가 무엇에 이어지나를 푼다(#20896) — 걸 때 실을 글(`seed`)과 끝난 뒤 함께 정리할 것(`widen`). 녹음과 주제에서 지금 서 있는 주제까지 따라가고, 이슈가 된 것은 읽기만 하고, 정리하는 중이면 기다리게 한다. 고치면 `test_ideafrom.py` | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/ideacall_page.py` | 끝난 아이디어 통화의 쪽 `/thoughts/call/<id>`(#20896) — 다시 듣는 중, 정리하는 중, 정리됨, 못 함, 안 함의 다섯 상태와 오간 말, 「이어 온 글」 줄, 「이 아이디어로 통화하기」. 글의 정본은 시안 4.3절 | [`console-screens.md`](console-screens.md) 「통화」 |
| `plugins/meetings/ideacall_live.py` | 아이디어 통화를 거는 쪽 `/thoughts/call`(#20896) — 걸기 전부터 끝낸 뒤 10초까지 한 문서다. 안 바뀌는 글(읽을 계정, 처음 한 번 안내, 이름, `?from=` 으로 온 이어 가는 글)과 뼈대, 찾은 것의 빈 칸만 그리고, 끝난 쪽의 스크립트를 `template` 에 실어 둔다. 글의 정본은 시안 4.1·4.3·5절 | [`console-screens.md`](console-screens.md) 「통화」 |
| `plugins/meetings/web/ideacall.js`·`ideacall_live.css` | 그 쪽의 상태를 그린다(#20896). 통화는 `web/call.js` 의 `wdCall` 이 쥐고 여기는 읽기만 한다. `?go=1` 과 `?from=` 은 열자마자 떼고, 끝나면 기록 칸을 안 늘리고 주소를 `/thoughts/call/<id>` 로 바꾼 뒤 조각을 받아 몸통을 간다. 찾은 것(좁으면 통화 줄 위 한 줄, 넓으면 오른쪽 칸)과 이어 가는 글 줄도 여기서 그린다. 고치면 `tests/live/ideacall.mjs` | [`console-screens.md`](console-screens.md) 「통화」 |
| `bin/thoughts`(`watchdog thoughts`) | 세션이 아이디어를 읽는 명령이다(이슈 #20744). 오래된 것부터 녹음 시각, 길이, id, 글을 찍고(`--since`·`--until` 은 이 PC 시간대의 날짜, `--json`), 글이 아직이거나 못 옮긴 것은 글 자리에 상태를 적는다. 읽을 때는 폴더를 바로 읽고 아무것도 안 쓴다. `--delete <이슈>.<순번>` 은 사람이 그 결정에서 승인한 녹음을 지우라고 콘솔에 청한다(`POST /thoughts/drop`, 이슈 #20838). 승인이 없으면 1 이고 아무것도 안 지운다. 읽는 옵션과 함께 쓰면 2. 회의록 플러그인이 꺼져 있으면 1, 날짜 꼴이 틀리면 2. 시험은 `tests/test_thoughts_cli.py`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/went.py` | 정리한 글의 주제가 어디로 갔나의 하나뿐인 자리다(이슈 #20856). `<quick>/went.json` 에 「이슈」, 「묶어 정리함」, 「일 아님」 줄을 파일 잠금 안에서 적고, 못 읽으면 `Broken` 을 올려 아무것도 고쳐 쓰지 않는다. 메모 전체를 담은 이슈는 `key` `*` 줄이다. `View` 가 화면과 이슈 상세가 묻는 것(이 주제는, 이 녹음은, 이 이슈는 어디서 왔나, 누가 묶는 중인가)에 답하고, `settle` 은 기다리던 「묶어 정리함」을 새 메모가 다 된 뒤 적는다(tick `idea_settle` 과 화면). 글은 로그와 예외 글에 싣지 않는다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/memounits.py` | 정리한 글(`notes.md`)을 고를 수 있는 단위(`## <주제>` 절 하나, 할 일 한 줄, 절 없는 글은 전체)로 가른다(이슈 #20856). 단위에 안 담기는 글은 `rest` 가 주어 메모 상세가 잃지 않게 한다. 이름이 `units` 가 아닌 까닭은 뿌리의 `units.py` 와 겹쳐서다. 표준 라이브러리와 `meetings`·`memos` 만 쓴다. | 없음 |
| `plugins/meetings/ideaseed.py` | 새 이슈 창이 정리한 글이나 받아쓴 글로 채우는 제공자 `issue_seed` 다(이슈 #20856). `ref` 는 주제 uid 들, 녹음 rid 가 든 것, `r-<mid>`, `p-<pid>`(찍은 사진의 글), `b-<묶음>-<건>`(살펴보던 건, `ideamake.fill`) 다섯이다. `fill`(지금 자료에서 다시 만든 글, 못 채우면 까닭과 이미 간 번호), `made`(이슈가 생긴 바로 뒤에 이음을 적는다. 녹음은 이때 다 써진 메모가 된다), `origin`(이슈 상세의 「온 곳」). 핵심은 import 하지 않고 `plugin_registry.provider_method` 로 부른다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/thoughts_work.py` | 「정리한 것」과 「이슈가 된 것」의 목록, 주제 한 행, 메모의 지금 줄과 「다시 하기」·「받아쓴 그대로 열기」 단추, 「정리하는 것」 묶음의 HTML 이다(이슈 #20856). 메모 상세(`detail`)도 같은 행을 쓴다. 어디로 갔나는 `went` 가 말하고 여기는 그리기만 한다. `web/thoughts.js` 와의 계약(`.th-it` 의 `data-rid`·`data-kind`·`data-pick`)은 모듈 머리에 있다. 남긴 아이디어의 「통화하기」(`talk_lines`, `talk_button`)도 여기다(이슈 #20896). | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/thoughtdrop.py` | 사람이 카드에서 승인한 녹음만 지운다(이슈 #20838). `POST /thoughts/drop` 이 결정 번호로 `launchmode.thoughts_card` 의 승인을 찾아 카드에 적힌 id 만 지우고 승인을 쓴다. 도중에 깨지면 승인을 남긴다. 제공자 `thoughts`(`Door.cards`)는 핵심이 카드에 적을 녹음한 때와 받는 중인지만 내주고 글은 안 낸다. 시험은 `plugins/meetings/tests/test_thoughts_drop.py`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/ideabatch.py` | 아이디어에서 고른 것 하나인 묶음의 기록 `<quick>/batches/<id>.json` 을 읽고 쓰는 하나뿐인 자리다(이슈 #20897). `start` 가 묶음을 적고 글이 없는 녹음이 있으면 글 쓰는 세션을 하나 띄운다. 써진 글을 건에 옮기고(`refresh`), 모르겠으면 짝짓지 않고 받아쓴 글로 세운다. 고치기(`edit`)·받아쓴 그대로(`raw`)·다시 쓰기(`rewrite`)·5분 일의 옮기기와 14일 뒤 지우기(`expire`)도 여기다. 잠금은 폴더, 묶음, `tidy`·`went` 차례로만 잡는다. 글은 로그와 예외 글에 싣지 않는다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/ideamake.py` | 묶음을 한 번에 이슈로 만들고, 사람이 결과를 본 뒤 그 녹음을 지운다(이슈 #20897). `go` 가 뒤 스레드에서 건마다 `newissue.file` 로 만들고 `manylaunch` 로 띄운다. 이슈의 출처 칸이 묶음과 건 번호를 들어 어디서 죽어도 둘이 되지 않는다. `seen`·`keep`·`wipe_now`·`due`(타이머와 5분 일 `idea_batches`)가 지우기이고 잣대는 `thoughtclean` 하나다. 설정을 못 읽으면 지우는 초를 세지 않는다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/make_page.py` | 살펴보고 만들기 `/thoughts/make/<묶음>` 의 서버 몫이다(이슈 #20897). 몸통, 아래 줄의 말(`words`), 지우기까지의 줄(`strip`), 세션 자리(`/thoughts/make/room`)와 `do` 아홉 가지의 POST 를 낸다. POST 는 모두 사람 손만 받고, 만들기는 화면에 떠 있던 글의 요약값이 지금 기록과 같을 때만 한다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/thoughts_make.py` | 「아이디어」 목록이 묶음에서 읽는 것이다(이슈 #20897). 녹음과 주제가 어느 묶음에 들었나, 행의 지금 줄(「이슈 글 쓰는 중」 등), 고르면 몇 건이 되나, 행의 단추, 지우기까지의 줄이 설 자리를 낸다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/sessend.py` | 한 번 도는 정리 세션(`claude -p`)을 멈춘다(이슈 #20897). `claude stop` 은 백그라운드 세션만 알아 프로세스에 신호를 보내고, 그 세션인지는 지시문에 적힌 원문 파일의 자리로 가린다. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/web/make.js` | 살펴보고 만들기의 손맛이다(이슈 #20897). 몸통을 건 번호로 짝지어 갈고, 고치기와 저절로 저장(못 담은 글은 `wdKeep` `idea-make:<묶음>:<건>`), 저장소 판, 만들기, 결과를 본 것 알리기, 지우기까지의 초(`wdMake.soon`)를 맡는다. 색과 꼴은 `web/make.css`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/web/pickmake.js` | 목록에서 몇 건이 되나 세기(`wdPick.count`, 서버의 `ideabatch.start` 와 같아야 한다), 세션 자리 묻기, 지우기까지의 줄을 목록에 세우기를 맡는다(이슈 #20897). 색과 꼴은 `web/pickmake.css`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/thoughtclean.py` | 이슈가 된 녹음 가운데 지울 것을 고르는 잣대다(이슈 #20897). `pile` 이 지울 녹음(`ids`)과, 이슈가 있는데 남긴 수를 까닭마다(갈 곳이 안 정해진 주제 `left`, 도는 정리 `busy`, 이슈가 그 녹음의 것인지 모름 `unsure`) 준다. 이음 줄의 `rids` 는 시각을 못 맞추면 메모의 녹음 전부라 근거로 안 치고 `sure` 만 친다. 묶은 메모의 녹음은 재료 주제에서 확실했던 것만 확실하다. 메모를 지울 때는 `bury` 가 남은 것을 재어 `went.bury` 로 적는다 — 지운 뒤에는 그것으로만 안다. 모르겠으면 남긴다 — 지운 소리는 되살릴 수 없다. `POST /thoughts/clean` 이 지우기 바로 앞에서 다시 부른다. 시험은 `plugins/meetings/tests/test_thoughtclean.py`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/thoughts_page.py` | 「아이디어」 화면 `/thoughts` 의 서버 몫이다(이슈 #20744). 글이 된 것(`thoughts`)과 아직 글이 아닌 것(`apprec`)을 녹음한 시각의 새것부터 날짜로 묶고, 보기 넷(정리한 것과 이슈가 된 것의 목록은 `thoughts_work`)과 필터, 50건씩 나눠 싣기, 소리(`/thoughts/<id>/audio`), 다시 옮기기와 지우기 폼, 「정리」·「일 아님」·「되돌리기」의 답, 고른 것 줄의 두 칸(`thoughts_make.pick_html`), 행과 펼친 자리의 「이슈 글 쓰기」·「살펴보고 만들기」, 「이슈가 된 것」의 「녹음 n건 지우기」 줄과 `/thoughts/clean`(이슈 #20897), 고른 것 줄, `?make=`(묶음이 있으면 살펴보는 화면으로 302) 를 낸다. 스크립트 없이도 읽히고, `frag=1` 은 껍데기 없는 같은 몸통이다. 메뉴에서 「회의록」 바로 뒤에 서고, 내 메뉴에 회의록을 고른 사람에게는 첫 단에도 저절로 선다(`ui.THOUGHTS_AFTER`). | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/web/thoughts.js` | 「아이디어」의 손맛이다(이슈 #20744). 고르기(마우스, Shift 로 사이까지, 하루 모두, 폰의 고르는 상태)와 「정리」, 만들기(`POST /thoughts/make`)와 메모 상세의 「이슈로」, 몇 건으로 만드나, 지우기까지의 줄(`web/pickmake.js`), 저절로 다시 받기, 본 때, 길게 눌러 고르기(이슈 #20897), 이슈가 된 녹음 한꺼번에 지우기, 키, `#<id>` 착지를 맡는다. 고른 것은 `wdKeep` 이름 `thoughts` 로 이 기기에 남는다. 다시 받을 때 행을 갈지 않고 바뀐 칸만 간다. 행 메뉴, 필터 칸, 행 옮기기 키는 셸 것을 쓴다. 하네스는 `tests/live/thoughts.mjs`. | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/web/thoughts.css` | 「아이디어」에만 인라인으로 싣는 꼴이다(이슈 #20744). 색은 셸 토큰만 쓴다. 펼침 머리(`summary`)가 행을 덮어 어디를 눌러도 펴지고, 체크 칸과 단추, 링크는 그 위로 올린다. 폰의 고르는 꼴은 뿌리의 `.pick` 이 켠다. | 없음 |
| `plugins/meetings/tidy.py` | 「아이디어」의 「정리」와 이슈 글이다(이슈 #20744·#20856). 고른 녹음과 정리한 주제를 메모 하나(`source` 가 `quick`, 이슈 글은 메타의 `one`)로 모으고 정리 세션을 하나 띄운다. `reader()` 가 글을 읽을 계정이나 모델을 재고, `start` 는 화면이 보인 것과 다르면 띄우지 않는다. 같은 누름(`once`)은 메모 하나이고, 못 띄우면 만든 것을 되돌린다. 발사 시한을 넘긴 것만은 떴을 수 있어 남긴다. `memo_state` 는 세션 이름이 없거나 생사를 모르면 발사한 때(기록이 없으면 메타를 쓴 때)부터 6시간 뒤에 실패로 본다. 받아쓴 그대로의 글(`raw_doc`·`raw_memo`·`close_raw`), 진 묶음이 물러설지(`taken_away`), 말없이 진 것 알리기(`sweep`, tick `idea_sweep`), 설정 넷(`thoughts.issue_text`·`thoughts.issue_open`·`thoughts.clean_after`·`thoughts.issue_many`)도 여기다. 지시문은 `memos.PROMPT_MANY`(정리), `memos.PROMPT_ONE`(이슈 글 하나), `memos.PROMPT_EACH`(이슈 글 여러 건, 이슈 #20897). 통화 항목이 든 재료에는 찾은 것의 제목을 붙이고, 이어 간 통화면 `widen`(`ideafrom`, 묶음은 `ideabatch`)이 이어 온 것을 더한다(이슈 #20896). | [`console-screens.md`](console-screens.md) 「`/thoughts` 아이디어」 |
| `plugins/meetings/recdoor.py` | 앱 문 녹음 끝(`new`·`part`·`state`·`kind`·`drop`)의 meetings 쪽이다(제공자 `app_rec`). 저장은 `apprec` 가 하고, 여기서는 물을 때 재는 `tool`(venv 파이썬·faster-whisper, `.installing` 없음)·`stopped`(「녹음 받기」 끔)·`gone`, Syncthing 으로 먼저 온 회의록·메모 찾기(`find_doc`), 다 받은 순간 수거기 깨우기(`wake`), 수거기가 올린 글로 회의록·메모 만들기(`handle_text` — `POST /meetings/rec/<id>/text`, 종류는 그 순간의 것)를 맡는다. 음성메모의 글은 `POST /thoughts/<id>/text` 로만 받는다 — 앞 판 콘솔은 그 종류를 회의록으로 만들어 세션을 띄우므로, 수거기가 그 콘솔이 모르는 주소로 올리고 기다린다. `new` 가 `meeting`·`memo` 로 온 요청의 id 가 음성메모면 `apprec.turn` 으로 바꾸고, 그 뒤에 온 음성메모 주소의 글은 404 다. **사본 콘솔은 운영 수거기를 깨우지 않는다** — 뿌리와 벌 이름(`units.instance_problem`), 설치한 유닛 파일을 잰다. 회의록 목록의 「폰에서 받은 녹음」 카드(`card`, 「다시」·「지우기」)와 회의록↔메모 바꾸기(`convert` — 정리 중이면 거절, `rec_at`·`rec_size`·`rec_name` 을 함께 옮긴다)도 여기다. 정리 중인지는 발사 기록(`run`)과 프로세스로 가르고, 생사를 모르면 메타가 6시간 그대로일 때 끝난 것으로 본다. 「지우기」는 수거기가 `spk-audio-inbox` 에 이은 소리와 전사도 지운다. 계약은 `plans/2026-12-22-mobile-app-20594-p3-console.md`. | 없음 |
| `plugins/meetings/bin/spk-setup`·`plugins/meetings/spk/requirements.txt` | 녹음을 글로 바꾸는 도구(상태 뿌리의 `spk-venv` 와 모델)를 까는 명령이다(이슈 #20594). 표준 라이브러리만 쓰고 sudo 를 부르지 않는다. 「깔렸나」와 「수거기 깨우기」는 콘솔의 `recdoor.tool_ok`·`recdoor.wake` 를 그대로 부르고, 까는 동안 `.installing` 을 둔다. 모델 캐시 환경값(`HF_HOME` 등)은 수거기를 부르는 systemd 사용자 관리자의 것을 따른다. 직접 쓰는 꾸러미와 결과를 가르는 간접 꾸러미의 판은 `requirements.txt` 가 못 박는다. | [`../plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) |

### 개인 플러그인 (`watchdog-personal/`)

`tools/watchdog/` 바깥 `tools/watchdog-personal/` 에 사는 개인 설치용 묶음이다. 경로는 `tools/` 기준이다.

#### home

이 표의 경로는 `watchdog-personal` 아래 `home` 디렉터리 기준이다.

| 파일 | 책임 | 상세 |
|---|---|---|
| `home/plugin.py` | **home 개인 플러그인**(이슈 #947)이다. 인프라 감시 tick(`watch.infra_tick`, 점검 셋 — WG, EdgeSquare 슬롯, 디스크), 현황 제공자(`reg.provider("infra", infra_view)`)와 머신, 슬롯 카드 조각(`reg.fragment("infra.body", infra_view.body)`), 동작 하나(`home_ops.CATALOG` 의 slot-down, `reg.op`)를 등록한다. 이슈 #1051 부터 터미널 제공자(`terminal`, 주소는 `homeconf.TTYD_BASE`)도 건다. 워크스페이스 ttyd 타일(조각 `infra.hub`)은 이슈 #20163 에서 걷었다 — 그 일은 현황 성능 탭이 하고, 핵심의 `infra.hub` 자리는 남았지만 이 플러그인은 걸지 않는다. 백업과 TLS 점검은 핵심 `selfcheck` 로 갔고, 현황 제공자가 그 결과를 자기 점검 셋 뒤에 이어 붙여 `/` 와 현황 점검 탭(`/infra/check`)의 점검 줄이 옮기기 전과 같다. 점검 탭의 화면 틀, 점검 판, 「슬롯 · 서버」 판은 핵심이다. 끄면 핵심 tick 은 핵심 점검 둘만 돌고(백업·TLS 알림은 온다) 점검 탭은 디스크, 「슬롯 · 서버」 판(`infra.row` 행과 relay 행), 「모든 화면」만 낸다. slot-down 도 「미등록」이 된다. 일정 임박 tick 은 판 G 에서 google 플러그인(`plugins/google/cal_soon.py`)으로 옮겼다. 테스트 격리는 `tests/isolate.py`(상태, 스냅숏, 공유기 비밀번호 경로)다. | [`monitoring.md`](monitoring.md) |
| `home/watch.py` | 인프라 감시다. 점검 수집(`gather`) → 전이 판정(`state.transition`) → 전이 때만 발행하고 현황 스냅숏을 기록한다(`run_once`). 발행은 `notify.emit_detail` 이고 note 는 `recovery.note` 가 짓는다(단추 없음). 일정 임박 알림(`check_calendar`)은 판 G 에서 google 플러그인의 `cal_soon.py` 로 옮겼다. | [`monitoring.md`](monitoring.md) |
| `home/checks.py` | 순수 점검 함수다. 수집 데이터 → `CheckResult`. I/O 가 없다. | 아래 「공유 데이터 형태」 |
| `home/collectors.py` | I/O 격리 층이다. http, ssh, subprocess, iptime 과 순수 파서를 둔다. | 없음 |
| `home/recovery.py` | 인프라 전이 알림의 제목, 우선순위, 태그다(`note`·`prio_tags`). 알림에 단추는 없다(`actions` 가 빈 목록). | 없음 |
| `home/infra_view.py` | 현황 점검 탭(`/infra/check`)의 home 몫이다. 스냅숏 제공자 `snapshot()`(`~/.watchdog/snapshot.json`)과 머신, 슬롯 카드 조각 `body(snap, host)` 가 있다. | 없음 |
| `home/homeconf.py` | home 상수다. 머신 목록, 슬롯 ssh, 공유기 주소와 계정과 비밀번호 파일, 상태와 스냅숏 경로, 디스크, WG, 백업, TLS 문턱, 노트북 ssh 가 있다. | 없음 |
| `home/home_ops.py` | home 동작 하나(`CATALOG`: slot-down)다. 조회, 검증, 티어는 핵심 `ops` 가 한다. slot-down 은 `back="/infra/check"`(확인 화면의 출발 화면인 현황 점검 탭 — `/infra` 는 성능 탭이 가져갔다, 이슈 #20163)다. | 없음 |

#### claude_accounts

| 파일 | 책임 | 상세 |
|---|---|---|
| `watchdog-personal/claude_accounts/plugin.py` | **Claude 계정 개인 플러그인**(이슈 #1001 판 C, 결정 947.15)이다. `reg.get("/infra/claude", …)`, `reg.get("/fragment/claude-usage", …)`, 현황 그룹 배치 뒤 메뉴 한 줄(단축키 `q`), hard 동작 `claude-switch` 를 등록한다. `claude-switch` 는 `back` 이 `/infra/claude` 이고, 실행 뒤 `after_switch` 가 캐시와 창 안 메모를 버린다. 끄면 넷이 함께 사라진다. 테스트 격리는 `tests/isolate.py`(계정 풀, 자격증명, 전환 로그 경로)다. | 없음 |
| `watchdog-personal/claude_accounts/claude_usage.py`·`claude_usage_page.py`·`bin/claude-account` | **Claude 계정 사용량**(이슈 #279, `/infra/claude`)이다. 계정 4개의 5시간, 7일, 모델별 한도를 브라우저 로그아웃이나 로그인 없이 한 화면에 보인다. 출처는 Claude Code `/usage` 의 OAuth `api/oauth/usage` 와 `profile` 이다. 한도 화면 맨 위 처리량 한 줄은 핵심 `pace.limit_line()` 이 그리고, 플러그인은 `try` 로 부른다 — 옛 핵심이면 줄이 없다(관제소 이슈 #20511 판단 23). 줄이 있을 때만 핵심 `pace.LIMIT_ACTS` 를 「이 화면」 칸으로 싣는다 — 옛 핵심이면 칸이 없다(판단 42, 이슈 #20511 판 2 D13). 등록은 계정당 `bin/claude-account add <이름>`(=`CLAUDE_CONFIG_DIR=~/.watchdog/claude-accounts/<이름> claude auth login`) 한 번이다. access token(8h)은 만료되면 refresh 로 갱신해 같은 파일에 되쓴다(600, 원자). | `watchdog-personal/claude_accounts/` 절 |

#### mangru

| 파일 | 책임 | 상세 |
|---|---|---|
| `watchdog-personal/mangru/plugin.py` | **mangru 개인 플러그인**(이슈 #961 판 B)이다. `reg.get("/ai/usage", …)`, `reg.prefix("/ai/s/", …)`, `reg.provider("sessions", ai_sessions.PROVIDER)` 셋을 등록한다. 이 중 `/ai/usage` 는 본체 `/usage`(`usage_page.py`)가 이어받았다 — 플러그인 경로가 `console.ABSORBED` 보다 먼저 받으니 이 등록을 지워야 옛 주소가 새 화면으로 접힌다(판 3 작업 4). 페이지 함수는 `ai_routes.py` 에 있다(상세, `?after=N` 턴 조각, `events` SSE 프록시). SSE 는 이터레이터 객체 `EventStream` 이 업스트림을 쥐고 `close()` 에서 바로 닫으며, 엔진 쪽 절단(IncompleteRead, 연결 리셋)은 조용한 끝으로 접는다. 화면 렌더와 세션 색인 조회는 `ai_sessions.py` 다. 테스트 격리는 `tests/isolate.py` 가 갖고 루트 conftest 의 `_plugin_isolation` 이 부른다. | 엔진 운영은 [`mangru.md`](mangru.md) |

### 공유 데이터 형태

전 모듈이 같은 모양으로 주고받는 값이다.

- `CheckResult = {"name", "ok", "severity"("urgent"|"high"|"info"), "detail"}`.
- `state.json = {"<점검>": {"status"("ok"|"fail"), "since"(epoch int)}}`.

## DB 문과 다리 — `owner.py`·`dbdoor.py`·`pclink.py`·`slimdb.py`

켜고 끄는 법은 [`deploy.md`](deploy.md) 「DB 문과 다리」다. 여기는 고칠 때 모르면 틀리는 것만 적는다.

**주인 파일.** 파일이 없으면 이 PC 가 주인이다(번호 0). 파일이 있는데 못 읽으면 주인이 **아니다** — 「모른다」를 「주인이다」로 읽으면 작업자 PC 가 제 DB 에 조용히 쓴다. 가리키는 곳이 없는 링크도 못 읽은 것이다. `here` 를 따로 적는 것은 호스트 이름을 견주지 않으려는 것이다. `write` 는 지금보다 작은 번호를 거절한다(옛 관제소의 말). `pcagent.py` 는 한 파일로 복사되어 `owner.py` 를 싣지 못하므로 같은 판정을 따로 갖고 있다. 함께 고친다(시험이 맞춘다).

**파일 곁의 프로그램(`beside`).** DB 파일을 직접 다루는 프로그램(콘솔과 자식, 색인, 백업, 깨짐 점검, 설치와 이관, 사본, 다리)은 진입점에서 `dbdoor.beside("이름")` 을 부른다. 환경변수로 하지 않는 까닭: 콘솔이 띄운 세션과 워커가 물려받아 문을 안 지나게 된다. 관제소 PC 가 아닌 곳에서 곁의 프로그램이 DB 를 열면 `NotOwner` 다. `sqlite3.connect` 를 직접 부르는 자리를 새로 만들면 `tests/test_db_openers.py` 가 갈래를 묻는다.

**행은 진짜 `sqlite3.Row` 다.** `row_factory = sqlite3.Row` 를 쓰는 코드가 많아 흉내 낸 행을 만들지 않고, 메모리 DB 의 빈 질의로 만든 커서에 받은 값을 얹는다. 결과는 한 번에 다 받는다.

**끊긴 뒤 무엇을 다시 하나.** 되풀이해도 안전한 것만 한다.

| 끊긴 때 | 하는 일 |
|---|---|
| 트랜잭션 밖의 읽기, PRAGMA, 트랜잭션을 여는 첫 문장(`BEGIN`, 자동 커밋이 아닌 연결의 DML) | 다시 이어 되풀이한다. 답을 잃은 첫 문장은 문이 되돌렸다 |
| 말이 다 나가지 못한 문장 | 다시 이어 보낸다 |
| 트랜잭션 가운데 | 「database is locked」 오류를 내고, `rollback()`·`close()` 전까지 모든 문장을 같은 오류로 거절한다. 앞 문장을 잃은 채 뒤 문장만 커밋되지 않게 |
| 커밋 | 아래 `door_commit` 으로 됐는지 가른다 |
| 그 밖(트랜잭션 밖의 DDL, 스크립트, 자동 커밋 쓰기) | 됐는지 모른다고 말한다 |
| TEMP 표나 `ATTACH` 를 쓰던 연결 | 다시 잇지 않는다(그 연결에만 있던 것이 사라졌다) |
| `last_insert_rowid()`·`changes()` 를 묻는 문장이 새 연결에 닿을 때 | 오류로 말한다 |

**`door_commit`.** 커밋에는 여는 쪽이 번호를 붙이고, 문은 그 트랜잭션에서 바뀐 것이 있을 때만 **같은 트랜잭션 안에서** `door_commit(id, at)` 에 적는다. 답을 잃으면 다시 이어, 문이 앞 연결을 끝낸 뒤 그 번호를 묻는다. 하루 지난 행은 문이 한 시간마다 지운다. 표가 없으면 커밋은 되고, 답을 잃었을 때만 「모른다」가 된다.

**기다림의 상한.** 여는 쪽은 60초까지 두드리고(`DIAL_SEC`), 20초 동안 아무것도 안 오면 끊긴 것으로 본다(`QUIET_SEC`). 문장이 오래 돌면 문이 5초마다 「아직 한다」를 보낸다. 트랜잭션을 연 지 30초가 지나고 다음 말이 없으면 문이 되돌린다.

**문 너머에서 못 하는 것.** `set_progress_handler`·`create_function`·`backup`·`serialize` 같은 것은 `NotSupportedError` 다. 시간 상한은 `dbdoor.limit(conn, 초)` 로 건다(파일 연결에서도 같은 일을 한다).

**소켓 이름은 이을 때마다 새것이다.** ssh 가 끊겨도 받는 쪽에 소켓 파일이 남아 같은 이름으로는 다시 못 묶는다. 다리가 `db.<이음>.sock` 을 새로 짓고 짝이 `db.sock` 링크를 바꿔 끼우며 죽은 파일을 치운다. ssh 다중화는 끈다 — 짝이 끝날 때 제 `sshd` 를 끝내는데, 나눠 쓰던 남의 세션이 함께 끊긴다.

**거절과 끊김은 다르다.** 번호가 작거나 주인 파일이 안 맞는다는 거절은 다시 두드려도 안 풀려 60초마다만 두드리고, 끊김은 1초부터 30초까지 늘리며 잇는다.

**유닛은 파일이 없다.** `systemd-run --user` 로 띄우는 임시 유닛이라 `bin/units` 의 대조에 안 든다. 코드는 배포 사본에서 돈다(워크트리에서 띄우면 그 워크트리가 지워질 때 함께 죽는다). 띄운 적이 있나는 `run/units.json` 이 말하고, 표지가 없고 설정이 꺼져 있으면 `systemctl` 을 부르지 않는다. `bin/uninstall` 도 같은 표지를 보고 멈춘다.

**작은 읽기 사본.** 다리가 10초마다 지어 내용이 바뀌었을 때만 보낸다. 짝은 작업자에서 `~/.watchdog/tracker.db` 에, loopback 에서는 원본을 두고 `run/slim.db` 에 0400 으로 놓는다. 그 자리에 작은 사본의 표지(`application_id`)가 없는 파일이나 내용이 남은 `-wal`·`-journal` 이 있으면 덮어쓰지 않는다(그 PC 가 쓰던 진짜 DB 일 수 있다). 설정 표는 허용 목록(`SETTINGS`)으로만 담는다 — 빼는 목록이면 비밀값을 새로 만든 사람이 여기를 고쳐야 안 샌다. 이슈의 제목과 본문은 담지 않는다. 내용이 같으면 바이트도 같아야 바뀌었을 때만 보낼 수 있어 `repo`·`setting` 의 시각 칸은 담지 않는다. 읽는 쪽이 새 칸이나 새 표를 읽게 되면 `_SCHEMA`·`_pick` 에 함께 더한다(안 더하면 작업자에서만 실패한다).

## 거울 — `mirror.py`·`feeder.py`

켜고 끄는 법은 [`deploy.md`](deploy.md) 「DB 문과 다리」, 읽고 조작하는 코드가 지나는 목은 [`sessions.md`](sessions.md) 「다른 PC 의 세션」이다.
여기는 고칠 때 모르면 틀리는 것만 적는다.

**자리.** `~/.watchdog/mirror/<PC>/`(0700) 아래에 `live.json`, `facts/`, `projects/`, `jobs/`, `statusline/`, `tasks/`, `session-ctl/`,
`code-inbox/where/`, `proof/`, `scratch/`, `wip.json` 이 선다. 적는 쪽은 다리 프로세스의 `Sink` 하나이고 읽는 쪽은 딴 프로세스들이라, 작은 파일은
바꿔 끼우고 기록은 inode 를 안 바꾸고 덧붙인다. 작업자는 제 폴더 밖에 못 쓴다(자리의 칸마다 검사하고 심링크를 안 따라간다).

**「모른다」.** `live.json` 의 수정 시각이 10초(`LOST_SEC`) 넘게 묵었거나 앞날이면 그 PC 는 모른다. 관제소의 시각으로만 재고 작업자의 시계는 안 본다.
못 적는 동안(꽉 찬 디스크)에는 이 시각을 올리지 않아 모르는 PC 가 된다. 「없다」는 `ENOENT` 뿐이다. `mirror/` 를 못 훑으면 `Unreadable` 이고,
`live.json` 이 아직 없는 PC 폴더도 모르는 PC 다. `Sink.stopped` 는 산 목록을 못 받거나 못 적는 까닭이고 다리는 이것이 빈 때만 산 목록을 받은 것으로 친다. `Sink.why` 는 여기에 버린 값의 까닭까지 더한 것이다. `find`·`transcript`·`walk_roots` 는 못 읽어도 빈 값이라 「모른다」는 `live`·`lost` 로 가른다.

**같은 것이 여러 PC 에 있으면** 산 행이 있는 PC, 큰 파일, 이름 순이다. 작업자의 수정 시각은 안 본다.

**자기 loopback 거울은 늦을 수 있다.** 산 세션의 사본이 이 PC 의 기록보다 짧은 채 5초(`transcript.SHORT_S`) 넘게 안 자라면 안 그린다. 읽은 것으로 무엇을 정하는 자리는 처음부터 `transcript.path_sure` 를 쓴다.

**사실은 빠른 답일 뿐이다.** `sessfacts.compute` 를 작업자가 먼저 돌려 보낸다. 코드의 지문(`VERSION`)이 다르거나 거울의 기록과 어긋나면 콘솔이 스스로 뽑는다.

**`feeder.py` 가 지키는 것.**

- 말은 한 번에 하나만 짓고 산 목록이 늘 다음 차례에 선다. 답을 못 받은 바이트는 512KB(`WINDOW`)까지이고 산 목록과 사실은 이 한도를 안 따진다.
- 거울은 원본의 앞부분이다. 조각마다 파일 번호와 바로 앞 바이트를 다시 보고, 어긋나면 처음부터 다시 보낸다. 작업 출력만 끝의 몫이다.
- 등록부나 프로세스를 못 읽은 차례에는 산 목록을 안 보낸다. 빈 목록을 보내면 「다 끝났다」가 된다.
- 끝난 세션은 이을 때와 그 뒤 2초마다 바뀐 잡을 거울과 견주어, 다르면 마지막 모습을 올린다.
- 증거와 임시 자리는 산 세션 이름의 `#<이슈>` 로 고른다. 비밀값 이름(`wipsnap` 의 목록)과 심링크는 안 보내고, 파일 20MB·이슈 500MB 를 넘는 것은 뺀다. 뺀 이름은 `scratch/i<번호>/.mirror-skipped.json` 에 적는다.
- loopback 은 지난 기록, 증거, 떠 두기를 하지 않는다. 관제소 PC 에 원본이 있고 사본 배치가 이미 뜬다.
- **새 갈래는 있는 말(`put`·`drop`)과 새 자리 이름으로 보낸다.** 짝(`pcagent.LINK_FEEDS`)은 모르는 말을 한 feeder 를 끝내고, 작업자에 이미 깔린 짝은 다시 복사할 때까지 옛것이다. 말의 머리에는 목록이나 사전을 실을 수 없다.
- 거울 때문에 다리를 다시 띄우는 것은 `pclink.FEED_CODE` 의 파일이 바뀐 배포뿐이다. feeder 와 사실이 바로 싣는 모듈이 모두 거기 든다. 그 모듈들이 다시 싣는 것의 새 코드는 다시 이을 때 반영된다.

## 작업자 PC 의 고르기·갖출 것·빼기 — `pcpick.py`·`pcready.py`·`pcleave.py`·`repolay.py`

약속의 정본은 각 파일의 머리 설명입니다. 고칠 때 걸리는 것만 적습니다.

- **모르는 것은 갖춘 것도 끝난 것도 아니다.** 갖출 것의 `unknown` 과 묵은 답(26시간)은 `ok` 가 아니고, 빼기는 닿지 않는 PC 에서 아무것도 안 거둡니다.
- **다른 PC 가 없으면 싣지도 않는다.** `pcpick` 은 SQL 도 파일도 안 늘리고 `sessguard.has_far()` 가 거짓인 관제소에서는 답이 전과 같아야 합니다.
- **빼기의 상태는 `pc.leaving` 하나다.** 무엇을 했나를 따로 안 적고 걸음마다 지금 모습을 새로 봅니다. 거두기 앞(`_cut`)까지만 취소됩니다.
- **`force` 는 작업 허가를 안 지운다.** 그 파일이 끊긴 PC 의 옛 세션을 세워 둡니다.
- **도는 놓기는 `.lock` 이 말한다.** 상태 파일만 보면 끝을 못 적고 죽은 것이 도는 것으로 읽힙니다.
- **시험이 운영의 `run/` 에 쓰지 않게** 새 상태 파일을 적는 자리는 `wdhome.own_in_test` 를 지납니다.

## `ui.py`

`ui.py` 는 모든 화면이 함께 쓰는 껍데기다. 메뉴 표, 시각 표기, 이슈 번호 링크, 드래그와 줌 엔진, 폭과 포인터에
따른 셸 CSS, 키보드 층이 여기 있다. 쪽 머리(제목·부제·단추)의 규칙은 [`console-screens.md`](console-screens.md) 「머리 줄」에 있다. 화면을 새로 만들거나 화면 공통 동작을 고치기 전에 읽는다. 셸 CSS/JS 를
자산으로 내보내는 방식은 다음 절 「전송량을 줄이는 응답 gzip 과 셸 자산」에 있다.

### 새 화면을 메뉴에 올리기

화면을 새로 만들면 `SUBNAV`(2단 탭)의 한 줄이 그 화면의 입구다. 머지 큐 화면은 2026-08 부터 있었는데 여기 항목이 없어 URL 로만 닿았다(이슈 #130 2항). 하단 탭 `NAV` 는 다섯 칸이 상한이라 새 화면은 그룹 안 서브탭으로 넣는다(`tests/test_nav.py` 의 `test_nav_is_five_tabs` 가 다섯 경로를 못 박는다). 이 절이 등재 절차의 정본이고, 다른 문서의 같은 주제 절은 여기를 가리킨다.

핵심 화면은 아래 다섯 단계로 올린다. 플러그인 화면은 1단계와 3단계 대신 플러그인 등록 함수에서 `reg.menu(그룹, 경로, 라벨, 아이콘, after=, hotkey=)` 한 번으로 메뉴 항목과 글자를 함께 낸다(`plugin_registry.Reg.menu`, 이슈 #929). 나머지 단계는 같다. 라벨이 폰 하단 탭 칸(폭 390 에서 54px, 360 에서 49px — 한글 네 자와 띄어쓰기 하나가 끝이다)보다 길면 `tab="<짧은 이름>"` 을 더한다(이슈 #20191). 짧은 이름은 접힌 메뉴의 하단 탭 칸에만 서고(`ui.tab_label`, 칸 글 `span.ntl` 의 `title` 은 메뉴 이름) 드로어·서브탭·화면 제목은 라벨 그대로다. 짧은 이름이 없는 긴 라벨은 칸에서 두 줄까지 접히고 그 뒤가 말줄임으로 잘린다(`web/team.css`, 이슈 #20485 판단 57 — 레일 `span.dlb`·시트 `span.sgl` 도 같다).

1. `ui.SUBNAV` 의 그룹 튜플에 `(경로, 라벨, 아이콘)` 3-튜플 한 줄을 넣는다. 그룹 안 순서에는 인접 계약이 있으니 `SUBNAV` 주석을 먼저 읽는다. 아이콘은 MSR subset 폰트에 든 ligature 이름이어야 하고, 없으면 [`icons.md`](icons.md) 대로 `bin/regen-msr-subset` 을 돌린다.
2. 그 화면의 `ui.page(active=…)` 를 자기 경로로 맞춘다. 안 맞추면 머지 큐를 보고 있는데 '이슈' 칩이 켜지는 식으로, 지금 어디 있는지가 화면과 어긋난다.
3. `ui.HOTKEY_DEFAULTS` 에 그 화면의 `g` 코드 글자를 넣는다. 영문 소문자(g 제외), 숫자, 쉼표, 마침표, 쌍반점 중 한 글자이고, 다른 화면이나 드로어 바로가기(`EXT_HOTKEY_DEFAULTS`)와 겹치면 안 된다.
4. `tests/test_menu_golden.py` 의 골든 값 `SUBNAV` 와 `HOTKEY_DEFAULTS` 에 같은 항목을 더한다. 그 파일 머리말대로, 일부러 메뉴를 바꾸면 골든도 같이 고친다.
5. 그 화면에서 이슈 상세로 가는 링크가 `?back=<경로>` 를 싣는다면 `issues.BACKS` 에 경로를 넣는다. 빠지면 서버가 back 값을 조용히 버리고 저장 뒤 `/issues` 로 떨어뜨린다. 접힌 경로(`console.ABSORBED`)는 넣지 않는다.

메뉴에 칸이 없는 주소(조각, 값 JSON, 폼)를 `Handler._do_get`·`_do_post` 의 손 갈래로 더하면 `console.CORE_HAND_ADDRS`(한 주소)나 `console.CORE_SUBTREES`(그 아래 전부)에도 적는다. 라우트 표가 손 갈래보다 먼저 맞아서, 빠뜨리면 플러그인이 그 주소를 가로챌 수 있다. `tests/test_core_addrs.py` 가 빠진 줄을 짚는다(이슈 #20454).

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
- 버튼 묶음 `.qbtns` 와 칩 줄 `.chips.scrollx` 의 폰 규칙도 여기 있다.

### 최근 화면 칩과 키보드 층

최근 화면 칩 `RECENT_JS`(E3-6)는 서버 렌더가 0줄이다. `localStorage` 방문 스택에서 현재 화면을 뺀 2개를 `.top` 끝에
세우고, 저장소가 없으면 아무것도 그리지 않는다. 칩 앞에는 「최근」 글(`.rlbl`)이 붙는다. 폰(1179px 이하 터치)
머리에서는 묶음째 감추고, 같은 스택을 폰 시트 맨 위 「최근」 줄(`web/sheet.js` `recentHtml`)이나 내 메뉴 시트의 「최근·대화」 탭이 싣는다(이슈 #2308·#20677).

키보드 층 `KEYS_JS` 와 `HOTKEY_DEFAULTS`(이슈 #349)는 전 화면 공통 한 블록이다. 커서는 행 링크의 진짜 포커스다.
화면을 메뉴에 올릴 때 글자를 넣는 단계와 그것을 재는 테스트는 위 「새 화면을 메뉴에 올리기」에 있다.

### 도메인 주소 캐시, 앱 이름, 「이 주소는 예비 길이다」 한 줄

이슈 #20149 판 2 의 몫이다. 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「`/settings` 설정」에 있다.

- `set_domain(url)` 은 도메인 주소 캐시 `_DOMAIN` 을 갈아 끼운다(「도메인으로 열기」가 꺼져 있으면 빈 값, 끝 `/` 없음). `page()` 가 DB 를 열지
  않게 `_MINE` 처럼 프로세스 캐시로 둔다. 값이 바뀌면 `_rebuild_manifest` 가 manifest 를 다시 짓고 도메인 접두 자산 캐시(`_PREFIX_ASSETS`)를
  비운다. `set_mine` 도 같은 함수를 부른다. 부르는 자리는 콘솔이 뜰 때, `/relay/on`·`/relay/off`, 중계 스레드가 스스로 끌 때
  (`relay_client.ON_TURN_OFF`) 셋이고 모두 `console._domain_sync` 를 지난다. 미리 짓기 프로세스는 짓기 ctx 의 `shell.domain`·`shell.domain_up`
  으로 따라온다.
- 앱 이름은 `manifest()` 가 정한다. 도메인으로 깐 앱(`outside=True`)은 늘 `BRAND`(「관제소」)이고, 직접 주소로 깐 앱은 `_DOMAIN` 이 있으면
  `DIRECT_NAME`(「관제소 (직접)」), 없으면 「관제소」다. `id`·`start_url`·`scope` 는 켬끔과 상관없다 — 바뀌면 설치본이 하나 더 생긴다.
- `domain_up()` 은 도메인 주소가 지금 열리나(켜져 있고 콘솔이 건 `set_domain_up_source` 함수가 중계 `up` 이라고 답한다)다.
- `domain_note(target, cls)` 는 한 줄의 (머리 스크립트, 머리 스타일, 줄)을 낸다. 도메인으로 온 요청이거나, 이 요청에 `set_domain_note(False)`
  가 걸렸거나(POST 가 그린 화면), `domain_up()` 이 거짓이면 빈 글 셋이라 그 화면은 전과 글자 하나까지 같다. `page()` 는 `chrome` 이고 칸이
  아닐 때만 서브탭 뒤에 싣고, `desk.render_shell` 은 `#desk-bars` 자리에 싣는다. 자산은 `web/domainnote.js`·`web/domainnote.css`
  (`DOMAINNOTE_JS_URL`·`DOMAINNOTE_CSS_URL`)이고 그 줄이 서는 문서에만 싣는다. 줄에 닫기 단추와 그 기억(`localStorage`)은 없다(이슈 #20219). 시험은 `tests/test_one_address.py`.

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
> 본문 쪽 숫자는 잰 날의 DB 로 움직인다. 기준선으로 쓰지 마라. 같은 `/db`(지금은 걷은 옛 화면)를 2026-09-13 하루에 세 번 다르게 쟀다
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

- 직접 `publish.publish()` 를 부르지 마라. 그물 `tests/test_notify_net.py` 가 소스 전역을 스캔한다. 면제는 발송처 자신뿐이다.
- `emit()` 은 예외를 흘리지 않고, 원장 쓰기가 실패해도 발송은 시도한다.
- 막힘과 실패를 갈라야 하는 호출부는 `emit_detail()` 을 써라. 둘을 뭉치면 재시도 루프가 헛돌고, 사람이 끈 알림이 유닛
  장애로 둔갑한다.

### 폰에 가는 알림 — 갈래에서 받는 방식으로(이슈 #1231·#1236·#20415, 개인 모드)

알림마다 사람의 관심사 갈래 하나(`ask` 답 필요·`alert` 이상·`result` 결과·`log` 기록)가 정해지고, 갈래마다 받는 방식이 하나다. 같은 알림도 무게에 따라 울림이 갈려야 사람이 폰 알림 전체를 버리지 않는다. 동작 전문은 [`monitoring.md`](monitoring.md) 「관심사 갈래와 받는 방식」, 여기는 코드 이름과 순서만 적는다. `gate_of`(조용시간·최소 중요도)는 갈래를 모른다(`tests/test_notify.py::test_gate_of_is_blind_to_the_notice_class` 가 경계를 지킨다).

- 코드 상수: `LANES`·`LANE_HEAD`·`INTEREST`(종류 → 갈래, 표에 없으면 `alert`)·`LANE_KEYS`(설정 `notify.lane.<갈래>`)·`LANE_CHOICES`(갈래별 고를 수 있는 방식)·`LANE_DEFAULT`(공장값: 답 필요·이상 `sound`, 결과 `quiet`, 기록 `inbox`).
- `lane_of(kind, prio=, reply=, url=)` — 순수 함수. 뜻이 둘인 `batch`(중요도 4 이상이 이상)·`other`(내 글에 온 답이 답 필요, 주소를 준 것이 결과)를 가른다. `row_lane(row, conn=None)` 은 원장 행 → 갈래이고 `refs` 의 `lane`(호출부 덮기)이 먼저다. `LANE_SQL` 은 같은 판정의 SQL 식이다.
- 받는 방식은 여섯 가지다 — `banner`·`sound`(소리, 폰 울림)·`quiet`(조용히, 알림판에 서고 소리 없음)·`digest`(낮 묶음)·`inbox`(알림함만)·`off`(끔). `deliver_of(kind, pref, lane=None)` 가 정한다. 차례는 ① 종류에 명시한 덮어쓰기 `notify.deliver`(값 `종류=방식,…`)가 이긴다 ② 음소거(`notify.mute_kinds`)는 `off` ③ 계정 한도 종류(`ACCT_KINDS`)는 갈래 밖이라 `acct_switch`·`limit_wake` 만 `phone_notice` 가 `send` 가 아니면 `digest`, 나머지는 빈 값(중요도대로) ④ 그 밖은 갈래의 방식(저장값, 없으면 공장값) ⑤ 묶음 알림 자신(`DIGEST_SELF`)은 알림함만·낮 묶음이 못 된다(소리면 소리, 그 밖은 조용히). `load_pref` 가 `"lanes"` 를 싣는다.
- `emit_detail(..., lane=None)` — 호출부가 갈래를 덮을 수 있다(머지 보류 `blocked` 를 이상으로, 한도 세션을 못 끈 `batch` 를 이상으로 등). 덮은 갈래는 원장 `refs` 에 `{"lane": …}` 로 남고(dict 가 아닌 `refs` 면 stderr 한 줄만 남기고 안 적는다), note 에 `lane`·`mode` 가 늘 실린다. 막힘 순서는 suppress·mute·**lane**·`gate_of` → dedup → `notice` → `burst` → `backoff` 다. `inbox` 는 사유 `lane` 으로 조용시간 판정(`gate_of`) **앞**에서 막는다 — 밤에 난 기록 행이 `quiet` 를 받으면 아침 밤사이 묶음이 폰으로 끌어오기 때문이다. `digest` 는 사유 `notice` 로 원장에만 남고 낮 묶음이 센다.
- 종류 덮어쓰기의 `banner`·`sound` 만 보내는 note 의 중요도를 4·3 으로 바꾼다(배너는 최소 4 라 prio 5 는 그대로). 갈래에서 온 소리는 중요도를 안 바꾼다. 원장 행의 중요도는 호출부가 준 값 그대로고, 조용시간 관통(prio 5)·최소 중요도·몰림 비교도 그 값으로 잰다. 받는 방식은 「어떻게 울리나」지 「얼마나 급한가」가 아니다.
- 요구·통지 분류(`NOTICE_KINDS` 화이트리스트, `is_notice`)는 폰 받는 방식이 아니라 알림함 배지(`unread_count`)·몰림 비교·폰 알림 갈래 `info` 판정이 읽는다. 목록 밖의 새 종류는 요구고, 일이 끝났을 때 한 번 가는 `work_done`(이슈 #20134)은 통지가 아니라 요구라 배지에 선다.

낮 묶음은 받는 방식이 `digest` 인 행을 센다. 설정 `notify.digest_at`(기본 `12:00,18:00`, 빈 값이면 묶음 끔)의 칸마다 무음(prio 2) 알림 `notice_digest` 한 건이 나간다. 세는 대상은 폰 보류 행(`gate='notice'`)과, 조용시간에 선 행 가운데 받는 방식이 낮 묶음인 것(`gate='quiet'` 이고 `digest_where` — 갈래와 무관한 종류는 `deliver_of` 로 가려 `kind IN`, 나머지는 `LANE_SQL IN (방식이 낮 묶음인 갈래)`, 묶음 알림 자신은 제외)이다. 알림함만(`gate='lane'`)은 재료가 아니고, 한 행은 한 묶음에만 든다. 낮 묶음이 도는 동안(`digest_on` 참 — 낮 묶음 갈래·종류가 있고 칸이 있을 때)은 조용시간에 선 낮 묶음 행이 다음 낮 묶음에 들어가고 아침 「밤사이」는 나머지만 센다. 안 돌면 밤 행은 전부 「밤사이」가 센다. 그동안 `notify.digest_since` 는 tick 마다 지금으로 따라가서 되살린 첫 칸이 쉬던 동안의 행을 다시 세지 않는다. 제목은 "통지 N건"(전부 통지 종류일 때)이나 "알림 N건"이고 본문에 종류별 건수가 붙는다. 요약 알림의 갈래는 묶은 행들의 가장 앞 갈래(`LANES` 차례)이고, 할 일만 남은 날 첫 칸의 요약(`/todos`)은 `result` 라 공장 설정에서 조용하다.

몰림 억제도 있다. 같은 이슈의 요구 알림이 **실제로 보낸** 요구 알림 뒤 10분(`BURST_MIN`) 안에 또 오면 보내지 않고 사유 `burst` 로 원장에 남긴다. 앞의 것의 중요도가 이번 것 **이상**일 때만이다. 발사 알림(3) 뒤의 막힘·결정(4)은 묶이지 않고 배너로 간다. 방금 닿은 알림으로 사람이 그 이슈를 이미 보러 오므로 「알렸다」로 센다. 이슈가 없는 알림은 세션이 보내는 링크 종류(`other`, `report_done`, `report_ask`)일 때만 같은 url 을 키로 삼고, 그 밖에는 키가 없어 몰림에 걸리지 않는다. 세션 리포트는 이슈 칸이 비어도 제목 머리의 `#N` 을 이슈로 읽으므로(`notify.issue_from_title`, `bin/notify` 와 `/api/notify` 가 쓴다) 결정 배너 뒤 몇 분 안의 리포트 링크는 그 결정에 묶인다. 반대로 완료 리포트(`report_done`)는 완료 리포트만 접는다 — 리포트 링크 몇 초 뒤의 같은 이슈 「봐 달라」(`report_ask`)를 삼키면 할 일이 폰에 안 온다. `watch_fail`, prio 5 이상, 통지 종류도 몰림에 걸리지 않는다. 장애는 건마다 다른 점검이고, 긴급과 통지는 서로를 삼키면 안 되기 때문이다. 발사 차단 알림은 `issues.py` 의 세 자리(재발사, 프리플라이트, 발사 자리 차단)가 이슈마다 하루 한 건이다. 그 한 건은 폰에 닿은 것만 센다(`dedup_sent_only`). 새벽 조용시간에 막힌 시도가 그날 아침 배너를 먹지 않는다. 결정 기한 차단(`batch.py`)은 그대로 결정 회차마다 나간다. 전사 실패 알림은 첫 실패에서만 나간다.

재알림 간격도 있다(이슈 #1321). 발사 차단(`BACKOFF_KINDS`)은 같은 날 같은 제목으로 **폰에 닿은** 횟수가 늘수록 다음 것을 늦춘다. 첫 번째는 바로, 두 번째는 앞의 것이 닿은 지 60분 뒤, 세 번째는 240분 뒤, 그다음은 그날 끝까지 안 보낸다(`BACKOFF_MIN`). 막힌 행은 사유 `backoff` 로 원장에 남고, 몰림과 같은 이유로 「알렸다」로 센다. 순서는 몰림 뒤다. 긴급(prio 5)은 걸지 않는다. 결정은 넣지 않는다 — 「알렸다」로 돌아오면 호출부가 결정 기한 시계를 폰 알림 없이 시작한다. 알림함은 같은 날 같은 종류·같은 제목의 행을 한 줄로 접고 횟수 배지(`×N`)를 단다(`notify.recent(fold=True)`). 미확인 수도 접은 줄로 세고(`unread_count(fold=True)`), 접힌 줄을 누르면 그 묶음이 모두 읽힌다. push 재개가 연속 세 번(`batch.PUSH_FAIL_OFF`) 발사에 실패하면 그 이슈의 `wait:push` 를 떼고 `[push 재개 끔]` 로그와 발사 차단 알림 한 번을 남긴다. 그 알림은 몰림을 타지 않는다(`emit_detail(burst=False)`) — 바로 앞의 같은 이슈 차단 알림에 먹히면 예약이 꺼진 것을 모른다.

폰 웹 푸시는 울림을 note 의 `mode` 가 먼저 정한다 — `quiet` 는 주소에 `wds=0`·긴급도 normal 의 조용한 낱장, `sound`·`banner` 는 갈래와 상관없이 긴급도 high 로 울린다(`wpsend.send_note`). 그 위에 판 1 의 폰 알림 갈래(이슈 #20072, `notify.phone_class` — 순수 함수, `todo`·`reply`·`loud`·`check`·`info`)가 표지와 제목 머리만 정한다: 할 일(`TODO_KINDS`)은 제목 머리「할 일 · 」과 표지 `n<id>`, 내 글에 온 답(사람이 그 이슈 세션에 글을 보낸 뒤 `REPLY_MIN` 15분 안의 `other`)은 표지 `wd.talk.<이슈>`, 크게(사람이 배너·소리로 명시한 종류)는 제 낱장이다. 어느 알림이든 제 낱장으로 가고 맨 위 카드에 접히지 않는다(이슈 #20415 — 결정은 이슈마다 한 장, 15분에 한 번만 울린다). note 에 `mode` 가 없는 옛 경로만 `cls` 로 울림을 가른다(확인할 것·소식은 소리 없는 낱장). 모든 알림 note 는 눌러 갈 주소(`notify.note_url` — 부른 쪽 주소 → `/issues/<이슈>` → 종류 기본 자리 → `/notifications#n<id>` → `/notifications`)를 갖는다. 갈래 없이 보낸 세션 알림(`bin/notify`)은 종류 `other` 라 주소를 줬으면 결과, 안 줬으면 기록 갈래다(사람이 그 이슈 세션에 글을 보낸 뒤 15분 안의 한 줄은 답 필요). 사람에게 고르거나 해 보라고 청하는 줄만 `--kind ask` 로 할 일이 된다. 폰 쪽 동작은 [`plugins/webpush/README.md`](../plugins/webpush/README.md).

받는 방식과 묶음 시각은 `/notifications` 의 「알림 설정」에서 바꾼다. 폼 맨 위의 「갈래별 받는 방식」(갈래마다 select 하나 — `lane_ask`·`lane_alert`·`lane_result`·`lane_log`, 선택지는 `notify.LANE_CHOICES`, 나쁜 값은 버린다)이 기본이고, 아래 종류별 표(종류, 기본, 받는 방식)는 갈래를 덮는 예외다. 표는 갈래 넷과 끝의 「계정 한도(갈래 밖)」로 묶이고(뜻이 둘인 `blocked`·`team`·`batch`·`other` 는 이름 뒤에 「호출부가 갈래를 바꿈」), 덮어쓴 방식이 갈래 방식과 다르면 이름 칸에 「갈래와 다름」이 붙는다. 저장하면 「기본」이 아닌 줄만 `notify.deliver` 에 적고 `notify.mute_kinds` 는 비운다. 옛 음소거 종류는 표에서 「끔」으로 미리 골라져 있어 처음 저장해도 풀리지 않는다. `notify.phone_notice` 는 화면에서 고치지 않고 `handle_pref` 도 받지 않는다 — 계정 종류(`acct_switch`·`limit_wake`)의 저장값으로만 읽힌다.

해소된 폰 알림은 거둔다(이슈 #2354, `retract.py`). `_send_row` 가 원장 행 번호로 만든 표지 `n<id>` 를 note 의 `seq` 에 싣고, 웹 푸시 발송처가 그 값을 푸시 `tag` 로 보낸다. tick 은 `check_agents` 바로 뒤에 `retract.sweep` 을 돌린다. 요구 다섯 종류(`decision`, `watch_fail`, `perm_ask`, `blocked`, `merge_fail`) 가운데 해소된 알림을 발송처의 거두기 함수로 치우고 `notification.cleared_at` 에 그 시각을 적는다. 거두기 함수는 발송처 표와 같은 규칙의 `register_clearers`·`clearer` 표에 있고, 플러그인은 자기 발송처 이름으로 `reg.sink_clear` 를 부른다. 웹 푸시는 거둘 표지를 대기열에 두고 다음에 나가는 알림이나 카드의 `closeTags` 로 싣는다(`wpsend.clear`). 거두기가 실패한 행은 다음 tick 이 다시 본다. 해소 판정은 `retract.resolved` 하나가 원장 행의 칸으로 한다. 판정 표에 안 맞는 모양(이슈 없는 push 실패, 실행기 꺼짐, 머지 확인 불가, 근거 없이 나간 옛 행 등)은 거두지 않는다. 잘못 거두면 사람이 할 일이 폰에서 사라지기 때문이다. 세션 막힘은 상태 맵이 그 세션을 막혔다고 하면 거두지 않고, 맵이 비면 이슈가 닫혔을 때만 거둔다. 머지 실패는 이슈 상태로 거두지 않는다(등록 때 이슈가 닫힌다). 거둔 행은 dedup(`_seen`)에 세지 않는다. 한 번 실패한 거두기 함수는 그 회차에서 더 안 부르고, 회차당 50행까지만 거둔다. 표지 없이 나간 옛 행은 가리킬 수 없어서, 첫 tick 이 그때의 최대 id 를 설정 `notify.clear_from_id` 에 적고 그 뒤 행만 본다. 보는 창은 7일이다.

판정 없음으로 남았던 네 모양은 이슈 #2355 가 판정을 더했다(spec `specs/2026-12-04-ntfy-retract-four-design.md`). 원장에 근거가 없는 것은 발송 때 싣는다 — `emit`·`emit_detail` 의 `refs`(dict)가 원장 칸 `notification.refs` 에 JSON 글로 적힌다(게이트에 막힌 행도). 묶음 결정 알림(`hold_review.ask`·`disposition._run_sample`, url `/decisions`)은 `{"decisions": [...]}` 를 싣고 그 결정이 모두 열려 있지 않으면 거둔다. 머지 워커 알림(`merge_worker._notify`)은 `{"merge_request": id}` 를 싣는다 — 라벨 `push 실패` 는 그 머지 sha 가 `origin/<base>` 의 조상이면, `배포 실패` 는 배포하는 저장소이고 배포 표(`deploymark`)가 그 sha 를 「배포됨」으로 가르면 거둔다. 권한 요청의 첫 알림과 다시 알림(`perm_ask:`·`perm_ask_again:`)은 요청이 닫혔거나 마감이 지났거나 맥박이 5분 넘게 끊겼을 때 거둔다(`permask.is_gone` — 화면의 60초보다 길어 배포로 콘솔이 쉬는 동안 산 요청의 알림을 안 내린다). 마감 알림 가운데 이슈 카드의 것(원장에 이슈가 실린다)은 늦은 답이나 이슈 닫힘으로, 그 밖의 터미널 넘김은 `perm_ask.session_id` 앞 8자가 새 상태 맵에서 빠졌으면 거둔다 — 맵 파일 mtime(성공 조회마다 다시 쓴다)이 알림 뒤이고 지금에서 2 tick 안일 때만 새 맵이고, 비었거나 낡은 맵이면 그 세션의 이슈가 `done` 일 때만 거둔다. 관제소가 모르는 세션은 판정 없음이다. 판정 재료를 플러그인만 아는 알림은 플러그인이 판정을 등록한다 — `reg.notify_resolver(dedup 접두, fn(row, now))` 가 `register_resolvers`·`resolver_for`(가장 긴 접두) 표에 들고, `retract.resolved` 가 거두기 종류 행에서 그것을 먼저 부른다(True 만 해소, 예외는 판정 없음). tick 은 화면 밖 종류 `resolvers` 로 싣는다. 개인 플러그인 `claude_accounts` 가 `claude-relogin:`·`claude-deadline:` 두 접두를 건다(마감은 두 칸 이상 뒤로 옮겨졌을 때만 해소). 콘솔 적재는 접두 겹침을 발송처를 넣기 전에 검사한다(`check_resolvers`). 깨진 근거·git 실패·시한 초과는 판정 없음이다.

## `livewatch.py`·`livewatch_view.py`

이슈 하나의 단계를 폰 잠금 화면 알림 한 장(`wd.watch`)에 세운다. 설계는 `specs/2026-12-31-live-watch-20791-design.md`, 글과 화면 판단은 같은 이름의 `-mockups/decisions.md` 다.

- **저장**: 표 `live_watch` 의 `on` 행은 관제소에 하나뿐이다(부분 유일 색인). 상태는 `on`·`done`·`over`·`off` 다. `live_drawn` 은 폰마다 그렸다는 말이다. 둘 다 이 PC 에만 둔다. 켜는 길은 `/issues/<번호>/watch` 와 앱의 `more` 둘이고, `on`·`undo` 는 사람 손(`tracker.by_hand_now`)만 받는다. 끄기는 누구나 된다.
- **상태**: `facts` 가 목록 행(`flow.one`)과 머지 요청에서 재료를 모으고 순수 함수 `face` 가 글을 짓는다. 끝(남은 판 없이 착지, 머지할 것 없이 닫힘, 인계, 접음)을 먼저 보고, 그 다음은 답 필요, 머지가 짐, 멈춤, 머지, 시험 차례, 쉬는 중 순이다. 「멈춤」은 사람이 손대야 이어지는 것이고(밀어 둔 결정, 사람이 세운 세션, 보류 포함), 「쉬는 중」은 관제소가 스스로 잇는 것만이다. 「확인」은 단계가 「구현」인데 독립 확인 회차의 파일이 마지막 착지보다 늦을 때다. 다른 PC 의 증거 자리는 안 보인다. 팀으로 올려 번호가 바뀐 이슈는 옛 번호의 재료까지 본다.
- **보내기**: 스레드가 20초마다 본다. `on` 이 없으면 아무 일도 안 한다. 낌새(`menucount.issue_mark`)가 같으면 2분에 한 번만 다시 센다. 상태가 바뀌면 바로, 사건만 바뀌면 15분에 한 번, 그대로여도 30분마다 보낸다. 끝만 한 번 울린다(설정 `watch.end_ring`). 같은 이슈의 `work_done`·`report_done`·`chain_done` 과는 먼저 간 쪽만 울린다. 끝이 울렸으면 10분 안의 그 알림에서 소리를 빼고, `work_done` 이나 `chain_done` 이 10분 안에 소리를 내며 갔으면(`notification.rang`) 끝을 소리 없이 바꾼다. 조용히 간 알림은 세지 않고, 완료 리포트(`report_done`)도 머지가 남은 채 올 수 있어 세지 않는다. 켠 뒤 발송처에서 `app` 을 빼면 글도 멎고 화면의 줄이 그렇게 말하며, 그동안 일이 끝나면 서 있던 장을 거둔다. 켠 시간(`watch.hours`)이 지나면 `over` 다. 위 간격은 앱의 끊김 판정(60분)과 맞물려 코드 상수다.
- **거두기**: 화면과 폰의 요청은 거둘 차례만 적고 스레드를 깨운다. 못 받은 폰에는 `apppush.flush` 가 마지막 글에서 한 시간까지 다시 보낸다. 앱이 60분 뒤 스스로 「소식이 끊겼다」로 바꾸기 때문이다. 남은 폰은 설정 `app.watch_left` 에 적어, 새로 뜬 `tick.py` 도 그 폰에만 보낸다. 새로 지켜보는 동안에는 앞 장의 거두기를 안 보낸다(새 글이 덮는다).
- **꺼진 폰**: 도는 글, 끝, 거두기를 관제소마다 표지 하나(`wd-watch-<이름표>`)로 보내 밀린 글은 늘 마지막 하나다. Firebase 로는 `collapse_key`, 웹 푸시로는 머리 `Topic` 이다. 도는 글은 1시간, 끝과 거두기는 24시간 맡긴다. 표지를 종류마다 나누지 않는 까닭은 Firebase 가 한 폰에 표지를 넷까지만 맡고, 나누면 앞 글과 거두기가 함께 밀려 차례가 섞이기 때문이다. 이 표지로 보내는 거두기에는 다른 알림의 표지를 싣지 않는다.
- **화면**: `GET /issues/<번호>/watch` 는 읽기만 한다. 켜짐 줄이 「세우는 중」에서 스스로 바뀌고 폰에서 그만둔 것을 알아채려고 화면이 묻는다. 줄의 글은 `page_line` 이 폰마다의 형편 가운데 가장 나은 것을 고른다. 그렸다는 말을 한 번도 안 한 폰은 옛 앱으로 보고, 서버가 글을 받았으면 선 것으로 친다. 「안 섰다」는 그 말을 한 적이 있는 폰에만 쓴다.
- **시험**: `tests/test_livewatch*.py`, 브라우저로 밟는 `tests/live/live-watch.mjs`(사본 콘솔 `tests/live/live_watch_copy.py`), 에뮬레이터의 진짜 앱으로 밟는 `tests/live/live_watch_app_steps.py`. 실제 갤럭시와 Firebase 를 거친 배달은 이 시험이 안 본다.

## `glance.py`

폰 알림창의 소리 없는 알림 한 장에 설 값을 관제소마다 제 몫만 모아 보낸다. 관제소끼리는 서로 모르므로 모아 그리는 것은 폰이다. 설계는 `specs/2027-01-01-glance-note-20886-design.md`, 글과 화면 판단은 같은 이름의 `-mockups/decisions.md` 다.

- **값**: `facts` 가 `{at, run, pcs, dec, dec_at}` 를 만든다. `at` 은 모으기 시작한 때다. `run` 은 `menucount.run_count` 로, 이슈 목록 「처리 중」 머리의 수와 같은 가르기다. `pcs` 는 `statusbar.glance_load` 로, 관제소 PC 가 맨 앞이고 그 뒤는 폰의 부하 띠에 서는 다른 PC 다. 여유일 때도 메모리를 말하려고 `phone_load` 를 안 쓴다. 정도(`lv`·`mlv`·`dlv`)는 `statusbar.judge` 의 답 그대로고 디스크는 위험(95% 부터)일 때만 싣는다.
- **모르는 것**: 못 센 처리 중 수는 칸을 빼고 0 으로 적지 않는다. 콘솔이 막 떠 아직 안 잰 PC 는 보내는 글에서 빠지고 「못 읽음」으로 적지 않는다. 값을 못 읽은 PC 는 `{n, off}` 다.
- **켠 폰**: 끝점 `/api/app/glance`(`phone_act`)가 표 `glance_phone` 에 적는다. `pc` 는 그 폰이 PC 부하를 보이고 있다는 말이다. `shown` 은 그런 폰 가운데 지금 보낼 수 있는 폰이 있는지를 답하고, 과부하 알림과 설정 화면의 설명이 이것을 읽는다.
- **보내기**: 스레드가 20초마다 본다. 지문(처리 중 수, PC 마다의 이름, 부하와 메모리의 정도, 디스크가 위험한지, 못 읽는지)이 바뀌었으면 그 폰에 보낸 지 5분 뒤에, 안 바뀌었어도 30분마다 보낸다. 부하와 메모리의 숫자만 바뀐 것과 결정 수는 지문에 안 든다. 결정 수는 지금의 알림 길이 따로 보내고, 이 글에도 함께 싣는다. 처리 중 수는 낌새(`menucount.issue_mark`)가 바뀌었을 때만, 5분에 한 번까지 다시 센다. 세기 전에 새 세션 목록을 청하고 180초 안에 안 오면 있는 목록으로 센다. 못 받은 폰은 5분 뒤 다시 본다. 발송처에서 `app` 을 빼면 안 보낸다.
- **보내는 길**: `apppush.glance` 가 고른 폰에만 `op: glance` 를 보통 급하기, 맡아 두는 시간 2,100초, 표지(`collapse_key`) 없음으로 보낸다. 표지는 한 폰에 넷까지라 지켜보기에 남겨 둔다. 글이 `apppush.PLAIN_MAX` 를 넘으면 여유인 PC 부터 뒤에서 뺀다. 거두기는 없고 폰이 스스로 거둔다.
- **상수**: 간격과 맡아 두는 시간은 앱의 늦음(35분)과 소식 없음(60분) 판정과 맞물린 안전 막이라 설정으로 빼지 않았다.
- **시험**: `tests/test_glance.py`. 표를 더하거나 고치면 `tests/test_teampush.py` 를 직접 돌린다.

## `notifications.py`

`notifications.py` 는 알림함 화면 `/notifications` 다. 비서 그룹의 서브탭이다. 알림함 동작을 고칠 때 읽는다.

- 막힌 알림도 사유 꼬리 낱말(회색)과 함께 보여 준다. 왜 폰이 안 울렸는지가 화면에 있어야 설정을 고칠 수 있다. 못 보낸 알림만
  빨간 「못 보냄」이고, 보낸 알림엔 표지가 없다(이슈 #2308 판 3 — 옛 색 알약은 걷었다).
- 라우트는 반드시 302 를 낸다. 안 내면 상태만 바뀌고 화면은 백지다(2026-08-21 리뷰 C1).
- 한 화면에 50건을 내고 「더 보기」는 `?n=` 이다. 이 값은 상한이지 오프셋이 아니다. 그래서 새 알림이 끼어도 행이 겹치거나
  빠지지 않는다.
- 「모두 읽음」은 목록 위 머리에 있고, 미확인이 0이면 없다. 거른 것만 바꾸고 누른 뒤 「되돌리기」 줄이 선다(이슈 #20680).
- 처음 열면 「모두」(모든 갈래 한 목록)다. 칩은 「모두」·답 필요·이상·결과·기록(`?lane=`)과 「종류 더」 체크 목록(모든 종류,
  갈래 칩과 AND)이고, 수가 없고 폭과 무관하게 감싼다. 행 머리 아이콘은 관심사 갈래 넷(`LANE_ICON`, 갈래는 `notify.LANE_SQL`)이고
  머리 카드는 「답 필요·이상 N건」이다(이슈 #20415 판 2). 제목 머리 이모지는 화면에서만 뗀다(이슈 #2308 판 3 — 옛 33칩·0건 숨김·
  폰 가로 스크롤·접힌 통지 묶음은 걷었다). 상세는 [`console-screens.md`](console-screens.md) 「알림함 갈래·거르기·꼬리 낱말」.

## 알림을 눌렀을 때 (`web/sw.js`·`web/noteover.js`·`web/noteback.js`)

알림을 눌러 승인이나 결정에 답한 뒤 보던 화면으로 한 번에 돌아오게 한다(이슈 #20043). 설치 앱 창의 `navigate-new`(#776)와 같은 뜻이다 —
보던 화면이 말없이 사라지지 않는다.

| 보던 창 | 하는 일 | 돌아오기 |
|---|---|---|
| 셸 스크립트가 있는 관제소 화면 | 워커가 `wd-over` 로 주소를 건네고, 화면이 `<dialog>` 안 iframe 으로 덮은 뒤 `true` 로 답한다 | 「닫고 보던 화면으로」·Esc·뒤로 가기·판 안 대화 면의 [‹]. 밑의 쪽은 떠나지 않아 스크롤과 쓰던 글이 그대로다 |
| 스크립트가 없는 화면(사진, 리포트 원문, 제품 문서)과 스스로 새로 고치는 현황 화면 | 답이 없어(1.5초) 워커가 그 창을 옮기고 도착한 쪽에 `wd-moved` 를 보낸다 | 「← 보던 화면으로」. 방문 기록(Navigation API)에 앞 자리가 실제로 있을 때만 선다 |
| 관제소 창이 없거나 다른 출처(직접 주소로 깐 앱과 도메인 주소로 깐 앱)뿐 | 새 창을 연다 | 없다. 브라우저가 다른 출처의 창을 워커에 안 보인다. 보던 앱은 그대로 남아 있어 앱 전환으로 돌아간다 |

- 창이 여럿이면 마지막으로 보던 창이다. `clients.matchAll` 의 차례는 본 차례가 아니라서(Chrome 155 실측) 화면이 앞에 올 때마다 `wd-seen` 을
  보내고 워커가 창 id 를 캐시 `wd-seen` 에 적는다. 포커스가 있는 창이 먼저다.
- 따로 창(주소 질의 `chrome=0` 인 최상위 창, 이슈 #20297)은 후보에서 뺀다. 따로 창을 마지막으로 봤어도 셸이나 지금 화면이 덮고, 후보가
  따로 창뿐이면 새 창이다. iframe(`frameType` 이 `nested`)은 전부터 뺐다. 하네스는 `tests/live/desk.mjs` 단계 56 ⑥이다.
- 적힌 창은 답할 스크립트가 있으니 앞으로 온 뒤 8초까지 기다린다(얼어 있던 폰 화면). 아무것도 못 열면 알림을 소리 없이 되돌린다.
- 돌아갈 주소를 주소 칸이나 저장소에 싣지 않는다. 승인 키가 든 주소는 iframe `src` 와 방문 기록에만 있다.
- 승인 화면의 CSP 는 `noteback.js` 한 벌만 해시로 열고 `frame-ancestors 'self'` 다. 그림·음성·영상 첨부의 `sandbox` 에는 `allow-same-origin` 이
  있다 — 빼면 그 창이 워커와 방문 기록에 안 잡혀 돌아올 길이 없다(스크립트는 여전히 막힌다).
- 판 안에서 답이 받아지면 판이 저절로 걷힌다(이슈 #20325). 결정은 그 카드를 다 답했을 때(`web/deccard.js` `allDone` → `closeOver`), 승인은
  답을 받은 성공 화면일 때(`permask.py` 가 `main` 에 `data-answered` 를 단다 — CSP 로 스크립트를 못 싣는 화면이라 판 쪽이 읽는다)다. 판 안에
  「결정 n건 답함」·「승인했다」를 1.5초 보인 뒤 닫기 단추와 같은 `close` 로 걷고, 밑 화면에 같은 말을 토스트로 4초 남긴다. 못 보냄·이미 답함이면
  표지가 없어 판이 남고 그 화면이 까닭을 말한다. 결정이 더 남았으면 카드가 다음 결정으로 넘어가고 판은 남는다. 머지 알림은 `/merge` 목록이라
  답 하나로 끝나는 꼴이 아니어서, 리포트·이슈처럼 읽기만 하는 화면과 함께 닫지 않는다.
- 하네스는 `tests/live/notify-return.mjs`(돌아오기)와 `tests/live/notify-autoclose.mjs`(답하면 걷히기)다. 안드로이드 앱의 뒤로 손짓과 얼었던 창 깨우기는 헤드리스로 못 잰다.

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

설정 「권한 요청」(`launch.perm_answer`, 이슈 #20151)이 `auto` 면 묻지 않는다. 요청 행을 처음부터 `allow`(`answered_ua='auto'`)로 넣고 알림
종류 `perm_auto`(무음, 제목이 명령, 누르면 그 세션)만 응답 뒤에 낸다. 열린 적이 없어 배지, 결정 화면, 다시 알림에 안 선다. 훅은 고치지 않았다 — 만들기 응답의 `wait`
가 참이라 3초 뒤 첫 물음에서 승인을 읽는다. 질문 카드, 계획 승인(`ExitPlanMode`), 권한 모드 `plan` 으로 띄운 세션은 자동이어도 사람이 답한다. 공장값은 `ask` 이고, 설정을 못
읽어도 묻는다.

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
  `Cache-Control: no-store`, `Referrer-Policy: same-origin`(같은 출처에만 Referer 가 간다 — 도메인 길의 문지기가 그 Referer 로 접두를 대조한다)와 스크립트를 막는 CSP 가 붙는다. 답한 뒤에는 명령 전문을 내지 않는다.
- 훅은 서버 상태가 정확히 `allow` 일 때만 allow 를 낸다. 포그라운드 세션(env `CLAUDE_JOB_DIR` 없음), 관제소를 못 찾음, 토큰 없음,
  요청 실패, 예외는 모두 출력 없이 0 이라 터미널 창이 뜬다. 토큰과 주소는 `bin/notify` 와 같은 `config.cli_token` 이다.
- 훅의 마감은 서버가 준 `ttl_sec`(상대값)을 먼저 쓰고, 없을 때만 `expires_at` 을 읽는다.
- 세션 이름은 `$CLAUDE_JOB_DIR/state.json` 의 `name`, 없으면 `respawnFlags` 의 `--name` 다음 값, 없으면 `session_id` 앞 8자다.

같은 훅 묶음의 예방 훅 `heredoc-dollar-guard.py`(`PreToolUse`, matcher `Bash`)는 heredoc 연산자 뒤에 `$$(` 가 있는 명령을 실행 전에
막고 Write 도구로 쓰라는 사유를 돌려준다. 내장 안전 검사가 그 꼴에 사람 승인을 묻기 때문이다.

`claude-plugin/lib/fullgate.py`(이슈 #20708)는 같은 이슈가 24시간 안에 다시 부르는 전체 시험 호출을 까닭(`WATCHDOG_FULL_WHY='…'`)이 없으면 막거나 알리며(설정 `test.session_full`), 훅 등록은 세션 시작 때만 읽히고 스크립트는 부를 때마다 새로 읽혀 이미 도는 세션에도 닿도록 `hooks.json` 이 아니라 `hooks/worktree-archive-guard.py` 의 `main` 첫머리에 걸었다.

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

웹 푸시 발송처는 note 주소와 같은 `view` 단추를 빼는 대신 몸통 탭이 같은 주소를 연다(`plugins/webpush/wpsend.py`). 그래서 이 알림은
몸통을 눌러도, 「열기」 단추를 눌러도 화면이 열린다.

## `codeopen.py`

`codeopen.py` 는 `/o/<슬러그>` 를 code-server 열기 URL 로 302 하는 모듈이다. 열기 경로나 워크트리 이름 해석을 고칠 때
읽는다.

- 경로는 입력에서 오지 않는다. 슬러그는 `git worktree list` 허용목록(`config.CODE_OPEN_REPOS`)의 키로만 쓰이고,
  `Location` 에 실리는 절대경로는 그 값이다.
- 이름조각은 `bin/wt` 규약대로 접두가 유일할 때만 푼다. 모호하면 열지 않고 후보를 보여 준다.
- 없어진 워크트리는 목록에서 뺀다. `git worktree list` 는 지워진 것도 `prunable` 로 계속 내는데, 그대로 302 를 내면
  '열렸다'는 착시만 준다. `bin/wt` 가 같은 결함으로 지적받은 자리다.

## `rowacts.py`·`web/rowacts.js`

`rowacts.py` 는 목록 행의 ⋯ 메뉴를 한 곳에서 정하고, `web/rowacts.js` 가 그것을 연다. 줄을 더하려면 `LINES` 에 한 줄, `keys` 에 보이는 조건 하나,
스크립트의 `RF`(폼으로 내는 줄)나 `run`(그 밖)에 하는 일을 더한다. 화면 계약은 `console-screens.md` 「목록 행의 ⋯ 메뉴」에 있다.

### 고칠 때의 함정

- `web/rowacts.js` 는 `flow.js` 와 `mineweek.js` 뒤에, `delegate.js` 앞에 싣는다. 앞의 둘이 먼저 받은 폼은 `defaultPrevented` 로 알아보고 비키며,
  `delegate.js` 는 여기의 `defer` 를 빌린다.
- ⋯ 의 듣개는 문서 잡기 단계다. 밀기나 끌기 뒤의 누름을 먹으려면 창 잡기 단계에 붙인다(`web/swipe.js` `eatClick`). 문서에 나중에 붙이면 메뉴가 먼저
  듣는다.
- 지어 낸 폼은 내자마자 떼어 낸다. 남겨 두면 행에서 폼을 찾는 키 `t` 가 그것을 집는다.
- 만든 순은 행이 링크라 ⋯ 가 그 형제다(`.mv-line`). 행을 찾을 때는 `esqRowActs.rowOf` 를 쓴다.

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
- 화면은 `snapshot` 이 아니라 `glance` 로 연다(이슈 #20668). 푼 판이 있으면 그것을, 없으면 `git ls-tree` 의 파일 목록만 든
  얇은 판(`Snap.light`)을 낸다. 얇은 판의 `root` 에는 파일이 없으므로 본문은 `codeview.read_blob` 의 `git show` 갈래가 준다.
  푸는 일은 `build_soon`, 옛 판을 지우는 일은 `evict_soon` 이 뒤쪽 스레드에서 한 번에 하나씩 한다. 진 까닭은 `build_error` 가 든다.
- 푼 판이 꼭 있어야 답하는 것은 검색(`grep`)과 코드 추적뿐이다. 새 화면을 만들 때 경로나 본문만 읽는다면 `glance` 를 쓴다.
- rg 인자는 `-e <q> -- .` 다. `-I` 는 쓰지 마라. rg 의 `-I` 는 파일명을 숨긴다.

## `codeview.py`

`codeview.py` 는 코드 탐색 화면 `/code` 다. 화면 동작 전문은 `docs/console-screens.md` 에 있고, 여기는 구현 함정 둘이다.

- pygments 는 지연 import 하고, 없으면 없다고 실토한다. lexer 에 `stripnl=False` 를 주지 않으면 lexer 가 빈 줄을 먹어
  길이 가드가 평문 폴백으로 떨어진다. 그때 앵커는 지켜지고 하이라이트만 빠진다.
- code-server 편집 링크는 `codeopen.branch_map` 의 실체가 1개일 때만 단다.
- 새 커밋의 파일을 처음 열면 본문과 파일 나무를 바로 그리고, 푼 판이 있어야 하는 둘은 자리만 먼저 세운다(이슈 #20668).
  아웃라인은 빈자리(`data-late`), 화면 미리보기는 단추만 잠근 카드(`data-late-btn`)다. 카드를 온전히 그리는 까닭은 채울 때 본문이
  밀리지 않게 하려는 것이다. `web/codelate.js` 가 `…/blob/<경로>?frag=late`(`render_late`)를 1초마다 물어 채운다. 채운 화면이 푼 판의 화면과 같은지는
  `tests/test_codeview.py::test_first_open_page_equals_the_unpacked_page_once_filled` 가 본다.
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
  fetch 한 줄이 `fetchstate.fetch` 를 지나므로 `/merge` 화면 받기, push 단추, 열 때 받기, 「가져오기」가 한 수열로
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
- 집이 다른 PC 인 저장소(이슈 #20676)의 원격 보기는 그 PC 에 산다. 진행 작업과 상태 파일은 관제소가 들고, 걸음 하나가 부탁 `remote_view` 하나다
  (몸통은 `remoteview.do`). 화면은 마지막 답(`there`)만 읽어 부탁을 안 보낸다. 부탁의 시한을 넘긴 걸음은 그 PC 의 장부에 끝났나 묻고, 물을 수 없으면
  작업이 `unknown` 이다. 관제소에서는 그 폴더를 못 열어 링크 대신 PC 와 경로를 적는다.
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
- 작업자에서 돈 게이트의 로그는 거울로 온다. 행의 `gate_log`(PC 이름과 끝 글의 지문)로 다 왔는지, 아직 안 왔는지, 지워졌는지를 가른다(이슈 #20676).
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
- `[gate]` 의 선택 칸 `all` 은 앞 시험이 져도 끝까지 도는 전체 시험 명령이고 `rerun` 은 진 시험만 다시 도는 명령이다(이슈 #20121). 선택 칸 `bundle`(참·거짓)은 줄에서 기다리던 머지를 한 게이트로 묶게 하며 `gate.quick` 과 함께 못 쓴다. 선택 절 `[gate.quick]` 은 머지마다 전체 시험 대신 짧은 점검을 돌게 한다. 칸 다섯이 모두 필수다: `cmd`, `marks`, `timeout`(초), `full_paths`(이 경로를 바꾼 요청은 전체 시험을 먼저 받는다, git glob), `full_grep`(시험 폴더를 뺀 `*.py` 에서 더하거나 지운 줄이 이 확장 정규식에 걸린 요청도 그렇다). `all` 과 `rerun` 이 있어야 하고 `skip_check`, `ledger` 와 함께 못 쓴다(`remote` 와는 함께 쓴다 — 이슈 #20228 판 3). 선택 절 `[pcrun.kinds.<종류>]` 는 무거운 일을 PC 로 보낼 때 종류마다 `cmd`(저장소 상대 명령)·`mem_mb`(256~65536)·`needs`·`sync`·`env`(`sync:<이름>`·`site:<이름>`)를 적는다. `here_cmd` 는 커밋을 정해 부른 실행이 이 머신에서 돌 때 `cmd` 대신 쓰는 명령이다(`repos._pcrun`, 명세 `spec["pcrun"]["kinds"]`). `needs` 에는 `python>=M.N`, 실행 파일 이름, **최상위 모듈 이름**만 적는다 — 점 있는 이름(`xml.etree`)은 선언 검사는 통과하지만 PC 쪽 `needs_missing` 이 모듈로 찾지 않아 늘 없다고 나온다. `sync` 이름의 경로는 사이트 설정 `[pcrun.sync]`, `env` 의 `site:<이름>` 은 `[pcrun.env]` 가 든다(`site.example.toml`, [`deploy.md`](deploy.md) 「PC 등록」). 이 절이 있는 저장소의 빨강은 큐를 세우지 않는다. 동작은 `merge_worker._gate_quick` 에 있다.
- 해제는 `enabled = 0` 이다. 행을 지우지 않는다. 머지 기록과 이슈 로그가 키를 가리킨다.
- 머신마다 다른 값만 덮는다. 개인 모드의 덮기 자리는 site.toml `[repos.<키>]` 이고 `gate.remote` 의 `config`, `off`, `sem` 셋만 받는다. 선언 속 명령은 덮지 못한다.
- 머지 저장소 행은 등록 행에서만 온다. 등록이 0 이면 행도 0 이고, 머지 요청(`merge_repo` 가 None)과 세션 발사(`NoLaunchRepo`)가 둘 다 등록을 안내하며 거절한다. 행을 내던 플러그인 `merge_repos.py` 는 P2(이슈 #1155)가 퇴역시켰다.
- 선언 `[[jobs]].when` 의 요일·시각이 꼴 밖이면 그 작업만 빠지지 않고 선언 오류로 저장소를 막는다(R6). 요일 꼴은 `repo_jobs.parse_dow` 가, 시각 꼴은 `repo_jobs.AT_RE` 가 정한다.
- `manifest(conn, key)` 는 저장된 선언 사본을 지금 규칙으로 다시 검증한 사전이다. 탐침하지 않는다. 부르는 쪽이 먼저 `probe` 하거나 `config.merge_repo(key, fresh=True)` 를 지난다. 꺼짐·경로 없음·선언 오류면 None 이고, 저장소 작업은 이 None 을 보고 그 저장소 행을 쏘지 않는다.
- 이슈가 속한 저장소는 `repo_key_for` 하나가 고른다. 순서는 이슈에 연결된 프로젝트를 연결 순서로 읽어 `default_repo` 가 빈 값이 아닌 첫 것, 화면 보내기로 온 관제소 요청(출처와 프로젝트 `tracker.SCREEN_SEND_PROJECT` 가 다 맞는 이슈)이면 관제소가 든 저장소 `config.SELF_REPO[0]`(이슈 #20110, 빈 값이면 건너뛴다)다. 그 밖은 빈 키, 곧 「안 정함」이다(`unpicked_key` 의 출처 `undecided`) — site `merge.default_repo` 와 `config.MERGE_REPO_DEFAULT` 로 떨어지지 않는다(이슈 #20179 판 2). 발사 자리(`launch_cwd`)와 `wait:push` 를 깨울 push(`batch.resume_on_push`)가 같이 쓴다. 둘이 갈리면 세션은 A 저장소에서 뜨는데 A 의 push 로는 안 깬다. 「안 정함」 이슈의 `wait:push` 는 어느 push 에도 안 깬다(저장소가 정해질 때까지 조용히 기다린다).
- 「안 정함」 이슈는 발사 자리(`dispatch.launch_place`)가 `UndecidedRepo` 로 막고 부르는 쪽(`kind`)이 가른다. 사람 없는 발사(`auto`)는 결정 카드 「세션을 띄울 저장소」(`repos.ASK_TITLE`)를 하나 올리고(열린 카드가 있으면 그것) 폰 알림 한 통을 보낸다. 답하면 `repos.apply_repo_answer` 가 `repo:` 꼬리표를 달고 그대로 뜬다. 사람이 누른 띄우기는 카드 없이 「저장소를 먼저 고른다」(`repos.PICK_FIRST`)로 거절한다. 1회성 도우미(`oneshot`, 재해석·판 짜기)는 이슈 글만 읽으니 중립 작업 폴더에서 뜬다. 저장소를 고르지 않은 답(「현 상태 유지」와 글 답)은 「안 정함」으로 두고 `repos.keep_stop` 이 「사람이 띄울 판」 표식과 `[발사 멈춤]` 기록을 남겨 멈춘다(이슈 #20596). 승인 대기열, 정리자, push·머지 재개는 이 표식을 보고 안 띄운다. 표식이 떨어진 채 닿는 무인 발사(다른 결정의 답, 예약)도 발사 자리가 새 카드 없이 같은 멈춤으로 돌려보낸다. 저장소를 고르면(`repos.pick`) 표식이 풀리고, 태그 편집이나 프로젝트 연결로 정해졌으면 다음 배치 tick 이 푼다(`repos.free_stops`). 사람이 저장소를 골라 띄워도 풀린다. 일부러 멈춘 것이라 내 차례로 세지 않는다(`chain_state.manual_mine`). 저장소 다시 고르기(`repos.pick`)는 머지 요청이 줄에 서 있으면(`MERGE_QUEUED`)와 팀 이슈가 팀 저장소 밖으로 가면(`TEAM_ONLY`) 409 로 거절한다.
- `launch_cwd` 에는 폴백 자리가 없다(이슈 #1155). 키가 등록돼 있고 켜져 있고 이 실행기에 경로가 묶여 있어야 하고, 실행기가 `local` 이면 묶인 경로가 지금 있는 디렉터리이고 Claude 의 폴더 신뢰(`trusted`)가 있어야 한다(저장소 하나를 재는 몸통은 `launch_path`). 아니면 `NoLaunchRepo` 로 거절한다. 없는 자리에서 띄우면 세션이 홈으로 떨어지거나 신뢰 프롬프트에 선다.
- `trusted` 는 DB 를 열지 않는다. DB 없이 도는 `bin/repo bind` 와 `bin/install` 도 부른다.
- 「저장소 없음」은 예약 키 `NO_REPO`(`none`, 태그 `repo:none`, 화면 이름 `NO_REPO_NAME`)다(이슈 #20179). 대소문자만 달라도 저장소 키로 등록하지 못하고, 이슈 꼬리표 `repo:None` 도 `none` 으로 읽는다(`tag_repo`, `teamsync._repo_keys`, 서버 `tag_repos`; `add`, `repo_add._key_refusal`). 이 표지가 붙은 이슈와 저장소를 안 밝힌 이슈 없는 발사는 중립 작업 폴더 `config.NEUTRAL_DIR`(site `[repos] neutral_dir`, 기본 `~/.watchdog/no-repo`, 빈 값이거나 상대경로면 기본값에 stderr 한 줄)에서 뜬다. 등록 표를 보지 않는다. 그 폴더는 이 PC 에만 있어서 원격 실행기면 거절하고, 이 PC 에서는 없으면 만든 뒤 폴더 신뢰를 잰다(`_neutral_path`). 신뢰가 없으면 중립 폴더에서 뜨는 세션만 `NoLaunchRepo` 로 서고 저장소에서 뜨는 세션은 그대로다. 신뢰를 고르는 법은 [`deploy.md`](deploy.md) 「중립 작업 폴더」에 있다.
- 범위 키(이슈 #20179 판 3)는 메뉴 숫자를 범위별로 나누고(판 3) 목록 보기를 거를 때(판 4, 아래) 쓴다. `scope_of(conn, iid)` 는 이슈가 없으면 `NO_ISSUE`(`-`, 이름 `NO_ISSUE_NAME` 「이슈 없음」), 있으면 `repo_key_for` 그대로이고, `scopes_of` 는 겹침을 빼고 이슈마다 한 번 부른 dict 다. `-` 는 키 규칙(`KEY_RE`)에 안 맞아 등록 키와 안 겹치고 판정(`repo_key_for`)은 이 값을 내지 않는다. 새 판정 길이 아니다 — 읽는 쪽은 아래 「메뉴 숫자」 절. 이슈 없는 세션·권한 요청은 세션이 도는 작업 폴더의 저장소다(이슈 #20179 판 4, 판단 55) — `dir_scope(conn, cwd)`(빈 `cwd` 만 `NO_ISSUE`, 중립 작업 폴더 안은 `NO_REPO`, 등록 `local_path` 가운데 가장 긴 일치는 그 키, 어디에도 안 들면 `NO_REPO`)이고 폴더 견주기는 `longest_match` 하나를 `repo_pick.repo_at` 과 같이 쓴다. 등록 표를 한 번 읽어 쥔 함수는 `dir_scope_fn`(`flow.collect` 의 `free_scope`, `permask.waiting` 의 `scope`)이다.
- 목록 보기가 보는 저장소로 거르는 재료는 `scope_ids(conn, 키)`(이슈 #20179 판 4 작업 4) — 그 범위에 드는 `issue_task` 번호 집합(「전체」 None 은 None)을 `repo_key_for` 와 같은 갈래(꼬리표 → 프로젝트 기본 첫 연결 → 화면 보내기의 관제소 저장소 → 「안 정함」)로 질의 몇 번에 짓는다(시험이 `scopes_of` 와 견준다). `tracker.ids_sql` 이 그 집합을 `list_issues`·`made_rows`·`made_count` 에 `ids=` 로 건다. 작업 목록은 사슬을 한 저장소 안에서만 접어(`collapse_chains(scope_of=)`) 저장소를 골라도 열린 후속이 빠지지 않는다. 사슬 보기는 줄 머리(`chain_cli.head_item`)로 거른다. 서버가 그리는 조각 주소는 `ui.with_peek` 로 잠시 보기 `repo=` 를 잇고, `web/flow.js` `fq()`·`web/merge_band.js` 는 지금 주소의 `repo=` 를 글 그대로 싣는다.
- 이슈 없는 발사는 사이트 기본 저장소로 가지 않는다(이슈 #20179). `launch_cwd`·`launch_cwd_open`·`dispatch.launch_place`·`launch_place_open` 에 이슈를 안 넘기면 `repo=` 로 밝힌 저장소에서, 안 밝히면 중립 작업 폴더에서 뜬다. 이슈와 `repo` 를 함께 주면 `ValueError` 다. 배치 세션 잡은 카탈로그 항목의 `"repo"` 를 `batch.session_repo` 로 넘기고, 적지 않은 항목은 중립 폴더다. `repo=` 없이 중립 폴더로 보내는 자리(`/claude-run`, 병합 제안과 담당 제안, 회의록과 메모 정리)는 `tests/test_no_default_launch.py` 의 허용 목록에 파일과 함수 이름으로 적혀 있다. 목록 밖에서 이슈도 `repo=` 도 없이 부르는 새 자리가 생기면 그 시험이 빨갛다. 이슈의 저장소는 `repo_key_for` 만 고르고 사이트 기본으로 떨어지지 않는다.
- 직접 왔든 도메인으로 왔든 같은 동작을 받는다(이슈 #20149). 공유 표와 손님으로 온 `POST` 는 `/show/` 밖이면 라우트에 닿기 전에 글 없는 404 다(`console.Handler._guest_refused`).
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

`dbconn.py` 는 옛 `/db` 화면이 읽던 DB 연결 좌표 표다. 이슈 #20190 이 `/db` 화면과 질의 길(`dbq`·`jdbcq`·`db_page`)을 걷고
DB 를 작업대(`dbbench` 플러그인)로 옮겼으므로, 지금 이 표를 읽는 것은 `bin/db-move` 하나다. 작업대는 연결과 비밀번호를
`~/.watchdog/dbbench/` 에 따로 쥐므로, 옮긴 뒤의 질의는 이 모듈을 거치지 않는다.

연결은 둘로 나온다. dev 슬롯은 registry.json 과 `dev-env.sh` 를 그때그때 읽어 발견하고(`discover`), 팀 서버는 코드의 표
`TEAM` 이다 — 143 팀공용서버 여섯과 142 공유 Oracle, 그리고 `t143-webtop` 바로 뒤에 끼는 검토 슬롯 스키마(`slot_conns`)다.
`Conn.via` 가 `ssh:<대상>` 이면 그 대상이 작업대의 SSH 터널 칸이 되고, `direct`(142)면 칸이 빈다. 143 연결의 `host` 는
터널 원격 쪽에서 본 주소(`127.0.0.1`)라서 작업대 SSH 칸의 「호스트·포트는 SSH 서버에서 본 주소」 계약과 그대로 맞는다.
비밀번호는 `Conn` 에 담지 않는다. dev 슬롯은 `secret()`(`DEV_DB_PASS`), 팀 서버는 `team_secret()` 이 접속 직전에 출처에서 읽는다.

owner 필터가 fail-closed 다. registry 는 머신 간 공유돼 남의 슬롯도 보이므로, 슬롯 `owner` 가 이 머신(`ESQ_SELF_HOST`)과
안 맞으면 통째로 뺀다. 2026-09-06 실측에서 로컬 DB 7벌이 정확히 owner=esq-tower 슬롯과 일치했다.

이 모듈은 `esq_dbclient.py` 와 함께 `plugins/edgesquare/` 에 평면으로 놓인다. 배포는 최상위 `*.py` 와 `plugins/` 를
옮긴다(플러그인의 `tests/` 와 `__pycache__` 는 싣지 않는다). 그래서 플러그인 모듈은 `plugins/<이름>/` 바로 아래에 두고 그보다
깊은 디렉터리에 숨기지 않는다.

## `bin/db`·`bin/db-move`·`esq_dbclient.py`

두 CLI 의 자리는 `plugins/edgesquare/bin/` 이다(판 D, 이슈 #998, 결정 947.7). 관제소 최상위 `bin/` 에는 핵심 CLI 만 남는다.
이 절의 `bin/db` 는 플러그인 안 자리를 줄여 적은 이름이고 셸에서는 `<관제소>/plugins/edgesquare/bin/db` 로 부른다.
옛 `bin/db-deps`(pymysql·JDBC 질의기 설치기)는 질의 길과 함께 걷었다. 드라이버와 Java 다리는 작업대의
`plugins/dbbench/bin/dbbench-deps` 가 깐다. 옛 설치 자리 `~/.watchdog/pylibs/`·`~/.watchdog/jdbc` 는 이제 아무도 읽지 않는다.

### 작업대를 HTTP 로 치는 이유

두 도구는 `plugins/dbbench` 를 import 하지 않고 작업대의 토큰 POST 를 친다(`POST /dbbench/api/conns`·`read`·`conn-save`·`test`).
플러그인끼리는 import 하지 않는다는 층 규칙(`tests/test_layer_boundary.py`) 때문이고, 직접 import 하면 두 경로가 갈려 화면에서 되는
게 CLI 에서 안 되는 날이 온다. 토큰은 환경변수 `WATCHDOG_TOKEN` 이거나 `~/.watchdog/token`, 주소는 `WATCHDOG_OPS` 다.
`bin/console post` 는 200 본문을 4096바이트만 읽고 상태만 내므로 질의 결과를 받는 용도가 아니다. 그래서 전용 도구다.

공용 부품은 `esq_dbclient.py` 다. `bin/db` 는 확장자 없는 진입점이라 다른 파일이 import 할 수 없어서 표 그리기(`render_table`)도
여기 둔다. 이 모듈은 `config`·`wdhome` 을 머리에서 import 하므로 `wdcore.require()` 가 먼저 돌아야 한다(바깥 플러그인 경로에서는
`wdcore` 가 관제소 핵심을 찾는다, 이슈 #1101).

판정에서 조심할 것 둘이 있다. 하나는 404 가 두 갈래라는 것이다. JSON 이 아닌 404 는 라우트가 없다는 뜻이라 「작업대가 꺼져 있다 —
site.toml plugins 에 dbbench 를 켜라」(`PLUGIN_OFF`)로 말하고, `ok:false` JSON 의 404 는 서버가 한 말(없는 연결 등)을 그대로 낸다. 둘을 섞으면
세션이 엉뚱한 처방을 받는다. 다른 하나는 시한 셈이다. 질의 시한(`timeout_s`, 기본 30초)만 기다리면 서버가 다리를 띄우고 터널을 여는
동안 클라이언트가 먼저 끊는다. 그래서 `wait_s` 가 서버 최악 시간을 더한다 — 다리 여유 15초(`GRACE_MS`)·준비 20초(`READY_MS`)·터널 5초(`OPEN_WAIT`)·
여유 10초이고 30초 질의면 80초를 기다린다. 서버 쪽 값을 바꾸면 이 상수도 맞춘다(플러그인끼리 import 하지 않아 글자로 둔 값이다).

### `bin/db`

| 동사 | 하는 일 |
|---|---|
| `bin/db conns` | 연결 목록(이름·엔진·위치·DB·id, SSH 연결은 위치 칸에 `· SSH <대상>`) |
| `bin/db schemas <conn>` | 스키마 목록(지금 쓰는 것에 `*`) |
| `bin/db tables <conn> [패턴] [--schema S]` | 테이블 목록(이름에 패턴이 든 것만, 대소문자 무시) |
| `bin/db cols <conn> <table> [--schema S]` | 컬럼 목록 |
| `bin/db q <conn> "SELECT …"` | 질의(SQL 이 `-` 면 stdin) — `--json`(다리 결과 그대로) · `--limit N`(기본 500, 상한 10,000) |

`<conn>` 은 연결의 id, 이름, 이름 머리말(첫 ` · ` 앞 글) 중 하나이고 대소문자를 가리지 않는다. 여럿이 걸리면 후보를 보이고 끝낸다.
`bin/db-move` 가 이름 머리말을 `dbconn` 키로 짓기 때문에 `bin/db q t143-postgres …` 처럼 옛 키로 그대로 부를 수 있다.

기본 출력은 사람이 읽는 표이고 칸을 500자(`CELL_MAX`)에서 자른다. CLOB(`$clob`)과 이진(`$bytes`) 꼴은 풀어 보인다. `--json` 은 다리가 준 결과 그대로라
CLOB 은 4096자, 이진은 64바이트 머리까지다(전문은 작업대 화면의 셀 보기). 쓰기는 길이 없다 — `read` 라우트가 읽기 판정이 아닌 문장을 400 으로
돌려준다(판정의 한계는 「#### dbbench」 표의 `dbb_api.py` 행). 오류는 HTTP 상태가 400 이상이거나 JSON `ok` 가 거짓이면 stderr 에 쓰고 종료코드 1 이다.
`--json` 은 성공했을 때의 출력 꼴만 바꾸므로 실패는 `--json` 을 줘도 stderr 와 종료코드 1 이다.

### `bin/db-move`

옛 `/db` 의 연결(`dbconn` 의 dev 슬롯과 팀 서버 표)을 작업대 연결로 옮기는 일회성 도구다(이슈 #20190).

- 미리보기가 기본이다. 인자 없이 부르면 키·이름·엔진·호스트:포트·DB·사용자·SSH·비밀번호(「있음」·「없음」)·처리를 표로만 찍고 아무것도 쓰지 않는다. `--apply` 가 있어야 등록하고, `--only 키,키` 는 고른 키만 다룬다(모르는 키면 거부).
- 이름은 `<dbconn 키> · <라벨>` 이다. 작업대에 이미 있는 연결의 이름 머리말(첫 ` · ` 앞)이 같으면(대소문자 무시) 덮지 않고 「이미 있다 — 건너뜀」이라 다시 돌려도 겹치지 않는다. 지원하지 않는 벤더나 호스트가 빈 연결도 건너뛴다.
- 등록은 `conn-save` 이고 비밀번호는 출처에서 읽어 그 요청에만 싣는다. 값은 화면·출력 어디에도 찍지 않는다. 등록한 연결마다 이어서 `test` 로 연결 시험을 돈다.
- 시험 실패는 종료코드에 치지 않는다 — 종료코드 1 은 저장 실패뿐이다. SQL Server 는 작업대 기본 URL 이 `encrypt=true;trustServerCertificate=true` 이고 142 Oracle 은 서비스 꼴이라, 안 열리면 앞의 것은 「추가 옵션」을, 뒤의 것은 URL 을 고친다.
- `dbconn` 출처가 SSH 터널(`via=ssh:…`)이면 SSH 칸으로, `edge` 저장소가 등록돼 있으면 저장소 칸도 채운다.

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

## `driver.py`

`driver.py` 는 세션을 띄우고 읽는 일을 누가 하는지 가르는 모듈이다(이슈 #20632, 설계서
`specs/2026-12-22-inhouse-llm-20627-design.md` 5.2). 둘째 구동기를 만들거나, 세션을 띄우고 읽는 코드를 고치기 전에 이 절을
읽는다. 계약의 정본은 모듈 머리말이고 여기는 그것을 읽는 길이다.

구동기 이름은 `claude` 와 `api` 둘뿐이다(`driver.NAMES`). `claude` 는 `ClaudeDriver` 가 원래 있던 몸통을
(`dispatch._launch_now` 따위) 이름으로 불러 감싼 것이고, `api` 는 플러그인이 `reg.driver(obj)` 로 넣는다
([`plugins.md`](plugins.md) 「구동기 플러그인」). 발사 원장과 세션 행의 빈 값은 Claude 다. 모든 구동기의 세션 id 는 소문자
UUID 이고 여덟 글자 id 는 `sid[:8]` 이다. API 쪽 id 는 관제소가 짓는다(`driver.new_sid`).

### 계약

구동기 객체는 `NAME`, `FEATURES`(그 구동기에만 있는 기능 이름의 frozenset)와 아래 메서드(`driver.METHODS`)를 갖는다.
이름이나 메서드가 틀리면 `driver.check` 가 그 플러그인을 거절한다. 인자의 꼴은 모듈 머리말에 있다.

| 메서드 | 하는 일 | 지킬 것 |
|---|---|---|
| `start` | 세션을 띄워 `Started(label, rc, out, id8)` 를 준다 | 실패는 던지지 않고 `rc != 0` 과 `out` 으로 말한다. Claude 만 몸통의 예외를 그대로 올린다. `once=True` 는 `id8` 이 빈 글이고, 그 밖에 `rc` 0 이면 `id8` 을 반드시 준다 |
| `send` | 산 세션의 `sock` 에 글을 넣는다 | 못 넣으면 `DriverError` |
| `resume` | 끝난 세션을 이어 띄워 `Resumed(ok, out, id8, stray)` 를 준다 | |
| `stop` | 세션 하나를 끝내고 (멈췄나, 글)을 준다 | |
| `interrupt` | 도는 턴만 끊고 세션은 살려 둔다. (멈췄나, 글)을 준다. 대화 화면의 멈춤 단추(`sessionctl.stop`)가 부른다 | 참이면 돌아온 뒤 도는 턴이 없다(원래 없었어도 참). 기다리던 권한 요청은 닫는다. Claude 의 참은 멈춤 표식을 걸었다는 뜻이고 턴은 다음 도구 앞에서 선다. 멈춤 단추가 끊었으면 `session_ctl` 행이 `done` 이고 그 턴의 끝 줄이 「턴 멈춤」이다 |
| `live` | 산 세션 행. `ended=True` 면 끝난 세션도 싣는다(`ClaudeDriver.live` 는 싣지 않는다. 끝난 Claude 세션 목록은 `dispatch.agents_all` 이 낸다) | 이 머신의 파일만 읽고 네트워크에 나가지 않는다. 못 읽으면 던진다. 빈 목록이 아니다 |
| `session_row` | 그 세션 하나의 `live(ended=True)` 행이나 `None` | 그 세션의 기록만 읽는다 |
| `rows`·`row_names` | 기록 파일 경로, 기록이 남은 세션의 sid 모음 | 줄의 꼴은 Claude 의 기록과 같다 |
| `answer` | 사람이 답한 권한 요청을 전한다. 참이면 전했고 거짓이면 기다리는 쪽이 스스로 읽어 간다 | 못 전하면 `DriverError`. 기다리는 쪽이 답을 받은 뒤에는 던지지 않는다. 던지면 쓰인 승인이 `expired` 로 적힌다 |
| `models` | `Models(names, efforts, default, by_model, refused, why, short)` | `default` 는 `names` 가운데 하나이거나 빈 글이고, 빈 글이면 모델을 안 고른 세션을 `why` 로 거절한다. `refused` 는 제 모델이지만 지금 세션을 안 받는 것 `{모델: 까닭}` 이고 기본 모델도 들 수 있다. 꺼진 서버의 것은 `names` 에 없고, 쉬는 서버처럼 기다리면 풀리는 것은 `names` 에도 있다. `short` 는 `default` 가 빈 글일 때 짧은 부름이 쓸 모델이다(이슈 #20731). `by_model` 은 모델마다 받는 effort 다. None 이거나 적지 않은 모델은 `efforts` 전부를, 빈 튜플은 아무것도 안 받는다 |
| `owns` | sid, id8, sock 가운데 하나가 제 것인가 | 끝난 세션도 제 것이면 참 |
| `short` | 세션 없이 글을 한 번 주고 `Short(body, error, stop, cost_usd, ms)` 를 받는다. 이슈 분류와 요약이 부른다(이슈 #20643) | 던지지 않고 `timeout` 안에 스스로 끝낸다. `stop` 은 키나 잔액처럼 다음 것을 불러도 똑같이 질 까닭이고, 분류는 그것을 보면 회차를 멈춘다. 금액을 모르면 None 이다. Claude 에는 없다(`driver.NOT_CLAUDE`). Claude 의 짧은 부름은 모듈마다 제 명령을 갖고, 부르기 전에 `driver.short_route` 로 가른다 |
| `work` | 일꾼 하나에 일을 맡기고 끝날 때까지 기다려 `Worked(rc, report, branches, note, sid)` 를 받는다. 부르는 길은 `driver.work` 이고 `siderun` 과 답 초안(`askdraft`)이 부른다(이슈 #20731) | 없어도 되는 메서드다(`driver.MAY`). 던지지 않고 `sec` 안에 스스로 끝내며 도는 일꾼을 남기지 않는다. 자리가 없으면 기다리지 않고 `rc` 3 이다. Claude 에는 없다 |

`answer` 는 사람이 답할 때만 불린다. 자동 승인(설정 `launch.perm_answer` 가 `auto`)이면 `permask.open_request` 가 행을 처음부터
`allow` 로 넣고 `answer` 를 부르지 않는다. 그래서 구동기는 요청을 연 직후 그 행의 상태를 읽고, `pending` 이 아니면 그 상태를
답으로 삼는다(`allow` 만 승인).

걸리는 시간도 계약이다. `live`, `session_row`, `owns`, `rows`, `row_names`, `models` 는 이 머신의 파일만 읽고 곧바로
돌아온다(화면이 그릴 때마다 부른다). `send`, `stop`, `interrupt`, `answer` 는 30초보다 짧은 제 시간 제한을 갖고, 넘긴 일은
나중에라도 하지 않는다.

핵심은 이 약속을 `driver._Timed` 로 지킨다(이슈 #20637). `others` 와 `get` 이 플러그인의 구동기를 이것으로 감싸 내준다.

- 읽기는 2초, 나머지는 30초를 기다리고 `DriverError` 를 낸다. `start`, `resume`, `short`, `work` 는 감싸지 않는다.
- 시한을 넘긴 부름은 끊을 수 없어 제 스레드에서 계속 돈다. 그것이 끝날 때까지 그 구동기의 같은 갈래(읽기끼리, 나머지 넷끼리)는
  기다리지 않고 바로 진다. 그래서 막힌 구동기가 화면 하나를 행마다 2초씩 세우거나 스레드를 쌓지 않는다. 두 갈래는 서로 막지 않는다.
  `owns` 와 `live` 는 Claude 세션의 끄기와 글 넣기도 거치는 길이라, 막힌 `send` 하나로 지면 Claude 세션까지 멈춘다.
- 시한을 재려고 부를 때마다 새 스레드를 쓴다. 구동기는 sqlite 연결이나 스레드 지역 값을 부름 사이에 들고 있지 않는다. 시한 안에서
  구동기가 `driver` 에 다시 묻는 것은 같은 스레드에서 돈다.
- 구동기 플러그인이 없으면 감싼 것도 스레드도 없다.

### 행의 약속 셋

산 행은 `sessguard.registry_rows` 의 칸에 `state` 를 더한 꼴이다. 부르는 쪽이 셋에 기댄다.

1. `kind` 는 `bg` 다.
2. `sock` 은 글을 받을 수 있는 동안 있는 파일의 절대경로다.
3. `pid`·`proc_start` 는 그 세션 하나를 맡은 프로세스의 것이다. `forcerelay.terminate` 가 그 pid 에 신호를 보내므로
   `driver.live_rows` 가 0 이하와 관제소 자신의 pid 를 거절한다.

`state` 는 산 세션이 `working`·`blocked` 이고, 턴을 마치고 쉬는 산 세션을 `done` 으로 적지 않는다. 자동 정리
(`claude_run.finished`)가 그 글자로 쓸어 가기 때문이다. 끝난 행은 `pid` 가 0 이고 `state` 는 `done`(턴을 마치고 끝남),
`stopped`(사람이나 세션이 일부러 세움), `working`(`stop` 밖에서 일하다 사라짐, 곧 끊김) 가운데 하나다. `status` 는 `busy`,
`idle`, `waiting` 이고 권한 답을 기다리면 `waiting_for` 가 `permission` 으로 시작한다. `status_at` 과 `started_at` 은 epoch
밀리초다.

### 「못 물어봤다」는 「없다」가 아니다

- 산 세션: 구동기의 `live` 가 던지면 `driver.live_rows` 가 `DriverError` 를 내고, `sessguard.registry_rows` 는
  `RegistryError`, `dispatch.agents` 는 `RuntimeError` 가 된다. 구동기 싣기 자체가 던져도 같다.
- 세션 주인: `owns` 가 던지면 `driver.owner` 가 `DriverError` 다. Claude 로 접으면 남의 세션에 Claude 의 몸통이 닿는다.
- 고르기: 고른 구동기가 실려 있지 않으면 `pick`·`get` 이 `Refused` 다. 저절로 Claude 로 넘기지 않는다.
- 세션을 멈추고 띄우는 길: 멈추기 **앞에서** `driver.refusal` 로 묻는다. 뒤에서 거절하면 세션만 잃는다. 자동 발사는
  `issues._auto_launch` 가 `launch-blocked` 를 돌려주고 알림은 관제소 전체에 하루 한 통이다. 사람이 누른 「멈추고 다시 띄우기」는
  `issues._before_stop`, 대화의 폴더 바꾸기는 `plainchat.place` 가 묻는다. 「새 세션으로 넘어가기」는 `forcerelay.handle_post` 가
  표식을 세우기 전에 물어 409 로 거절하고, 넘기기 일(`forcerelay._run`)이 끄기 앞에서 한 번 더 물어 끄기 실패처럼 되돌린다(세션과
  쓴 글이 남는다). 한도로 선 배치 세션 끄기(`batch.stop_limit_stopped`)도 거절이면 끄지 않고 그 회차를 접는다. 머지
  수리(`merge_worker.launch_repair`·`sweep_held_repairs`)는 `[머지 수리 보류]` 로 남기고 구동기가 돌아온 tick 이 띄운다. 머지 큐
  화면은 그 보류를 막은 세션이 아니라 보류 줄의 구동기 사유로 말한다(`merge_worker.held_driver_why`).
- 띄우기 전에 무엇을 집거나 표식을 떼는 길: 자리 대기(`batch.resume_on_slot`)와 승인 대기열(`batch.fill_launch_queue`)도
  `driver.refusal` 을 먼저 묻고, 거절이면 표식과 자리를 그대로 둔다. 알림은 위와 같은 한 통이다.
- 켰는데 플러그인 하나가 못 실린 경우: 그 구동기의 세션은 목록에 안 실린다(여기서 던지면 Claude 의 발사와 끄기까지
  막힌다). 대신 특정 API 세션을 「끝났다」로 읽게 되는 자리가 실패 기록을 보고 「모른다」로 다룬다. 산 세션 가드
  (`sessguard._broken_driver_hold`)는 세션 행(`issue_session.driver`)의 구동기를 보고, 정지 확인과 인계 잠금 풀기는 발사 원장의
  구동기를 본다. 플러그인을 빼거나 끈 관제소는 실패 기록이 없어 이 자리들은 막지 않는다.
- 권한 답: 발사 원장에 `api` 로 적힌 세션이면 `permask._owner_or_why` 가 `driver.get` 을 부른다. 구동기가 실려 있지 않으면
  실패 기록과 상관없이 거절하므로, 플러그인을 빼거나 끈 관제소에서도 그 답은 적지 않는다.
- 못 전한 권한 답: 행은 `pending` 으로 돌아가고 `late_why` 에 표지 `permask.UNSENT` 가 선다. 그대로 닫히면 사람은 답한 줄 알고 있으므로
  마감 알림을 한 번 낸다. 전하는 사이 마감이 왔으면 `permask._deliver` 가, 구동기가 죽거나 빠져 `expire` 를 부를 쪽이 없으면 tick 의
  `permask.sweep_unsent` 가 낸다. 세션이 스스로 닫은 요청(`close_terminal`)은 알리지 않는다.
- 세션에 그 기능이 있나(`driver.can`): 주인이 없거나 주인을 못 물으면 발사 원장을 본다. 원장이 `api` 면 플러그인이 빠지거나 깨졌어도
  Claude 의 기능과 글을 내지 않는다. 원장도 못 읽으면 주인이 없는 세션은 Claude 로 본다.
- 대화 찾기의 색인(`talk.refresh`): 다른 구동기의 기록 목록을 못 물으면 그 회차에서 뺄 뿐 담아 둔 캐시는 지우지 않는다.

### 바꿔 띄운 모델과 Claude 에만 있는 기능

발사 전에 `driver.fit` 이 모델과 effort 를 그 구동기에 맞춘다. `api` 는 목록에 없는 모델을 그 구동기의 기본 모델로 바꾼다. Claude 는
다른 구동기의 모델만 바꾼다(아무 구동기의 것도 아닌 값은 그대로 둔다). 그때 모델은 설정 `launch.model` 이 Claude 의 것이면 그것, 아니면
Claude 의 기본 모델이다. effort 는 그 모델이 안 받으면 그 아래에서 받는 가장 높은 단계로 낮추고, 아래에 없으면 `None`(지정 없음)이다
(`driver.step_down`, 차례는 `claude_run.EFFORT_LEVELS`). `dispatch.run_claude` 의 결과
(`Launched`)가 실제로 쓴 값과 한 줄 설명을 함께 준다. 세션의 모델과 effort 를 적는 자리는 `dispatch.replaced` 로 그 값을 받아
실제로 띄운 것을 적는다.

구동기를 둘 다 켜면 모델이 구동기를 정하므로, 발사 앞에서 묻는 자리(폴더 신뢰, 계정 여유, PC, 구동기의 거절)는 실제로 띄울 모델로 묻는다
(`driver.choosing`, 이슈 #20731).

| 띄우는 길 | 묻고 띄우는 모델 |
|---|---|
| 발사 폼, 인박스의 발사 | 폼의 모델(`issues.form_model`). 멈추고 다시 띄우기의 거절도 이 모델로 멈추기 전에 낸다 |
| 모델을 안 준 `issue-launch`, 새 이슈의 띄우기 | 이슈가 다음에 뜰 모델(`issues.next_model`). 구동기가 하나면 설정 값 그대로다 |
| 배치 잡 | 그 잡의 모델. 거절될 잡은 저장소와 모델마다 골라 두고 기다린다(`batch._held_session_jobs`) |
| 새로 시작하는 대화 | 대화에 고른 모델, 「대화 모델」, 설정 차례(`plainchat._model`). 앞 회차가 없는 대화의 자동 발사도 같다 |
| 멈춘 대화에 보낸 글 | 깨어날 세션의 구동기(`plainchat._woken_model`). 그 뒤에 바꾼 설정은 안 본다 |
| 맡겨 둔 회차, 조정 하위 이슈 | 맡길 때의 옵션(`batch._parked_model`), 원장의 모델 |

화면의 저장소 판정도 같다. 이슈의 화면(`issues.repo_facts`, 인박스, 맡길 거리)은 그 이슈가 뜰 구동기로 폴더 신뢰를 묻고(`repo_state.judge_all(asks_trust=…)`),
새 이슈 판과 대화 판(`repo_pick.light_judged`)은 설정의 모델로 묻는다. 신뢰만 없는 저장소가 다른 구동기의 모델로는 뜨면 판정의 `other` 가 그 이름이고, 목록과
폼은 까닭 옆에 「API 모델을 고르면 뜬다」를 적고 잠그지 않는다(`repo_pick.pickable`).

### 모델 한 목록(이슈 #20644)

모델과 effort 를 고르는 칸은 모두 `driver.catalog(쓰임)` 이 낸 줄(`Row(name, label, driver, efforts)`)로 선다. 쓰임은 셋이다.

| 쓰임 | 든 것 | 쓰는 칸 |
|---|---|---|
| `session` | 켠 구동기의 모델 전부(claude 가 앞) | 발사 기본값, 새 대화, 새 이슈·이슈 「다음 발사」·배치 잡·인박스, 대화 ⋮, 판 짜기·재해석·회의록·메모 |
| `short` | Claude 의 `claude_run.SHORT_MODELS`(haiku 포함). 플러그인을 싣지 않는다 | 「여기서 묻기」, 답 초안(API 의 일꾼을 켰으면 그 모델도 잇는다, `defaults.DRAFT_KEYS`), 이슈 요약, 이슈 분류 |
| `subagent` | `short` 와 같다 | 「subagent 모델」 카드 |

설정 칸은 `Spec.pick`(`<쓰임>.model`·`<쓰임>.effort`)으로 이 목록에 잇는다. 화면, 저장 게이트, 읽기(`defaults.resolve`)가 같은 목록을
지난다. 켜지 않았거나 꺼진 플러그인의 모델이 저장돼 있으면 읽는 값은 공장값이고 저장 글은 그대로 남는다. 화면 스크립트는
`driver.pick_data` 표(`web/modelpick.js`)로 못 고르는 단계를 흐리고 안내 줄을 세운다.

구동기를 둘 다 켜면 모델 select 는 `driver.option_groups` 가 구동기마다 묶고(`ui.option_tags` 가 `<optgroup>` 으로 그린다), Claude 밖
구동기로 도는 행과 세션은 `ui.driver_mark` 의 「API」를 단다. 목록은 이미 읽은 행의 `driver` 칸을 쓴다(`flow.models_of`, `sessionlist.Round.drv`,
`driver.live_rows` 가 행에 싣는 `driver`) — 행마다 구동기에 묻지 않는다.

모델이나 구동기를 더할 때 손댈 곳은 다음과 같다.
- 새 구동기: 그 구동기의 `models()` 하나. 모델마다 받는 effort 가 다르면 `by_model` 을 채운다.
- 새 Claude 모델: `claude_run.MODELS`·`SHORT_MODELS`, 짧은 부름 상한 배수 `claude_run.COST`, 단가 `usageprice.PRICES`, 훅의 목록
  (`claude-plugin/hooks/subagent-model.py`), 「읽는 소리」(`usage_page.py`). 이 밖에 이름 둘 이상을 늘어놓으면
  `tests/test_driver_literals.py` 가 진다.

`swap_model`(뜬 세션의 모델 바꾸기), `rename`(세션 이름 고치기), `attach`(터미널에서 붙기)는 그 세션의 구동기를 따라 가린다
(`driver.can`·`driver.shows`). 계정과 한도처럼 관제소 전체에서 가리는 것은 설정 「구동기」를 따른다(`driver.uses_claude`).
자동 발사의 계정 여유 브레이크(`launchgate`)는 그 발사가 Claude 로 갈 때만 건다(`driver.launches_claude`). 답 초안(`askdraft`)은
Claude 로 갈 때만 이 브레이크를 묻는다. 이 판정은 설정 「구동기」를 따르므로, API 로만 정한 관제소는 플러그인이 꺼져 있어도 폴더 신뢰와 계정
여유를 묻지 않고 구동기의 거절을 낸다(자동 발사는 `launch-blocked`).

**API 자리의 줄**(이슈 #20731). 살아 있는 API 세션이 상한(설정 `api.slots`)이면 새 세션은 안 뜬다. 세는 것도 막는 것도 구동기다: 선택 메서드
`full(spare, ahead)` 가 까닭을 내고, `start`·`resume` 이 띄우는 순간 다시 센다. 핵심은 `launchgate.slot_block` 이 묻고(`acct_block` 의 맨 앞), 막힌 자동 발사를
계정 여유와 같은 줄에 세운다. 표식은 `wait:api`(`tracker.LINE_TAGS`)이고 사건 `acct_wait` 과 재개 `batch.resume_on_acct` 는 하나다. 재개는 이슈마다 제 까닭만 보므로 계정이 차도 API
이슈는 뜨고 그 반대도 같다. 계정 여유와 달리 사람이 시킨 길(`answer`·`hand`)도 줄에 서고, 이미 줄에 있으면 자리는 두고 값만 갈아 끼운다. 자리가 있다고 듣고
띄우다 져도(`driver.is_full`) 실패가 아니라 줄에 선다. 승인 대기열과 바로 띄우기는 제 줄에서 그대로 기다리고, 배치 잡은 슬롯을 두고 다음 tick 에 다시 본다(`batch._no_slot`).
사람이 누른 띄우기(이슈 상세, 다시 띄우기, 새 이슈 판, 규칙 화면, 맡기기, `issue-launch`)도 줄에 선다(`issues._launch_or_wait`, `_wait_slot`). 고른 모델, effort, 권한
모드, 방향, PC, 고친 발사문을 사건의 `press` 에 적고, 자리가 나면 `issues.launch_queued` 가 자동 발사 길이 아니라 사람의 띄우기 길(`_launch_once`)로 그대로 띄운다. 안 고친
발사문은 뜰 때 다시 그린다. 기다리는 동안 화면과 「지금 띄우기」의 옵션도 그 값이다(`issues.queued_press`). 다시 누르면 고른 것만 바뀌고 제자리를 지키며, 기계의 길이나 결정 답은 `press` 를 못 바꾼다(아래 셋째). 「멈추고 다시 띄우기」는 멈추기 앞에서 물어
(`_wait_before_stop`) 세션을 두고 줄에 서고, 멈추는 것은 뜰 때다. 줄이 안 집을 이슈(닫힌 이슈, 요건, 일반 대화, 내 담당이 아닌 팀 이슈, 팀 이슈를 저절로 안 띄우는 관제소)는
까닭으로 거절한다(`_no_line`). 줄에서 빼는 것은 계정 여유와 같이 예약 취소다(`resvact.cancel`).
구동기가 거절할 발사 가운데 기다리면 풀리는 것(`Models.waits` — 쉬는 서버, 다 쓴 하루 금액)도 자동 발사면 같은 줄에 선다(`driver.paused`, 표식은 같은 `wait:api`,
로그가 정확한 까닭을 적는다). 풀리면 스스로 뜬다. 사람의 누름과 코드 코멘트는 까닭으로 거절한다. 꺼진 서버나 빠진 플러그인은 줄에 안 서고 알린다. 그 거절을 구동기가 이미
알렸으면(`Models.told`) `issues.driver_alert` 는 보내지 않는다.

줄에 선 뒤에 바뀐 것은 이렇게 다룬다.
- 누름은 누른 순간의 구동기와 모델(`driver.fit` 이 낸 이름)로만 뜬다. 그 구동기를 사람이 끄면 까닭을 알리고 줄에서 뺀다. 실리지 않은 것은 끈 것이 아니라 기다린다.
- 누름이나 코드 코멘트 뒤에 선 보류, 보관, 「사람이 띄울 판」은 이긴다(`issues.queued_gone`). 줄에서 빼고 `[API 자리 재개 안 함]` 한 줄을 남긴다. 누를 때 이미 있던 것은 보고
  누른 것이라 막지 않는다(사건의 `stood`).
- 줄에 선 누름은 자동 길이 앞지르지 않는다(`launchgate.LINED`). 결정에 답하면 재개는 `queued` 이고, 줄이 띄운 세션이 답을 읽는다. 발사문을 고쳐 세웠으면 그 뒤에 답이 왔다는
  한 줄을 발사문 끝에 붙인다(`issues._late_answers`).
- 누름이 뜨지 못하면 바로 누른 띄우기의 실패처럼 `[띄우기 실패]` 로 머리 줄에 서고 알림이 한 통 간다(`issues.press_failed`). 자리에서 또 지거나 쉬는 것은 실패가 아니다.
- 고친 발사문은 줄을 떠나면 비운다(`tracker.press_forget`).

차례: 줄 밖의 자동 발사와 배치 잡은 먼저 줄 선 것 가운데 지금 뜰 수 있는 것의 자리를 남긴다(`batch.line_ahead`). 거절되거나 막혔거나 30분 안에 띄워 봤다 막힌 것(사건의
`balk`)은 안 센다. 사람의 누름과 답은 빈자리를 바로 잡는다. 머지 수리(`merge_worker.launch_repair`)는 줄을 모른다. 자리가 없으면 줄에 서지 않고 「발사 실패」 알림으로 끝나고, 자리가
있으면 줄에 선 것보다 먼저 잡는다. 수리가 API 로 뜨는 관제소의 알려진 한계다.

세션이 부르는 `issue-close` 와 `issue-wait-decision` 의 안내(끄는 법, 다시 여는 법)도 부른 세션의 구동기를 따른다. CLI 는 DB 와
플러그인을 못 보는 상자 안에서 돌 수 있어 콘솔이 정한다. 부른 세션이 Claude 가 아니면 응답에 `driver: <이름>` 줄이 하나 붙고
(`driver.reply_line`), CLI 는 그 줄을 떼어 읽는다(`config.cli_driver`). 줄이 없으면 Claude 의 안내다. 세션 목록을 못 읽은 사유에 적는
목록 이름은 `driver.agents_word` 가 낸다.

쉬는 세션이 서는 묶음은 구동기와 상관없이 같다. 이슈에 붙은 세션은 「일하는 중」에 「쉬는 중」으로, 이슈 없는 세션은 「끝난 세션」에
선다. 다른 구동기의 행은 쉬어도 `state` 가 `working` 이라 `sessionlist.collect` 가 `status` 의 `idle` 로 가른다.

`dispatch.replaced` 는 `Launched` 의 `used`(실제로 띄운 `(model, effort)`)를 본다. 바꿨다는 설명 글이 비어도 그 값을 적는다. 설명 글은
사람이나 이슈가 고른 값을 바꿨을 때만 선다(`driver.chosen`). 설정 기본 `launch.model`·`launch.effort` 와 같은 값은 아무도 안 고른 것으로
보고 말없이 바꾼다. 그 이슈의 판에 같은 값을 정해 둔 것은 고른 것이다. 그래서 발사 폼에 미리 골라진 기본값을 사람이 그대로 둔 경우에는
바꿨다는 줄이 서지 않고, 쓴 모델은 발사 원장에 남는다.

API 세션의 상자가 시킨 발사는 그 구동기로만 뜬다. 중계가 POST 마다 머리말 `driver.REQUIRE_HEADER` 를 달고, 콘솔이 `driver.require` 로
그 요청 안의 발사를 묶는다. 중계가 구동기를 묻고 콘솔이 띄우기 전에 사람이 설정을 바꿔도 `pick`·`for_resume` 이 거절하므로, 상자 안의
글이 상자 밖 세션의 지시문이 되지 않는다. 조정 이슈, 조정 하위 이슈, 조수 이슈는 Claude 로만 띄운다(`driver.issue_refusal`). 상자 안의
세션은 다른 이슈와 다른 세션에 닿지 못해 그 일을 못 한다.

### `driver:api` 표식

요청 안의 막이는 그 요청이 끝나면 사라진다. 그래서 상자가 POST 로 쓴 이슈에는 태그 `driver:api` 가 붙는다(`driver.pin`). 그 일로 함께
생기거나 풀리는 이슈(인계를 받은 이슈, 닫아서 선행이 풀린 이슈, 이어지는 다음 판)에도 붙는다. 상자가 제 이슈를 닫아 풀린 남의 이슈에도
붙는 것은 일부러 둔 것이다. 지시문에 상자의 글이 실릴 수 있어 안전한 쪽을 골랐고, 까닭은 로그에 선다.

표식은 머리 토큰(`X-Watchdog-Token`)이 맞고 구동기 이름이 아는 것인 요청만 단다(`driver.pins`). 표식을 다는 일은 라우트가 토큰을 재는
것보다 앞이라, 머리말만 보고 달면 토큰 없는 누구나 이슈의 자동 발사를 세울 수 있다. 봉한 옛 번호로 온 글이면 넘어간 새 번호에 단다.

팀 이슈여도 표식은 이 관제소에만 있다. 태그는 팀이 함께 쓰는 칸이지만 서버로 보내는 자리와 받는 자리가 이 표식만 떼고
(`tracker.split_driver_tag`), 개인 이슈를 팀으로 올리면 새 번호로 옮긴다. 서버로 가면 Claude 만 쓰는 동료의 관제소에서 그 이슈가 저절로
안 뜬다.

설정 「쓸 구동기」를 Claude 로 바꾼 뒤에는 표식이 붙은 이슈의 회차가 저절로 뜨지 않는다. 사람이 상자의 물음에 답해도, 상자가 제 이슈를
닫아 선행이 풀려도 마찬가지다. 사람의 답은 답이지 띄우기가 아니기 때문이다. 이때 이슈 로그에 `[구동기 거절]` 한 줄이 서고 알림이 한 통
간다. 사람이 읽어 보고 직접 띄우면 뜨고, 그때 표식이 떨어진다. Claude 세션을 이슈에 붙이거나 태그를 지워도 떨어진다. 설정이 다시 API 를
가리키면 막힌 길이 저절로 띄운다.

Claude Code 의 자리와 명령을 새로 쓰는 코드는 `tests/test_driver_literals.py` 의 글자 그물에 걸린다. 구동기 계약 가운데 부르는 쪽이
기대는 약속은 `tests/driver_contract.py` 의 `Contract` 가 시험으로 든다. 새 구동기의 시험은 이것을 물려받아 돌린다(가짜는
`tests/test_driver.py`, `apirun` 은 `plugins/apirun/tests/test_ar_contract.py`).

## `siderun.py`

도는 세션이나 사람이 `bin/side-run <impl|review> <작업 폴더> <지시문 파일 | ->` 으로 경계가 분명한 일 하나를 일꾼에게 맡긴다(이슈 #20731,
설계서 5.5). 표준 출력은 JSON 한 줄, 보고는 `<상태 뿌리>/side-run/` 의 0600 파일이고 14일 둔다. 종료 코드는 모듈 머리말에 있다.

- **고르는 차례**는 `--driver`, `--model`, 설정 `driver.role.impl`·`driver.role.review`, 관제소의 기본 구동기다. 역할 설정은 「쓸 구동기」가
  「둘 다」일 때만 본다. 꺼졌거나 실리지 않은 구동기를 골랐으면 거절한다(3).
- **Claude 로 한 번 더**는 실린 API 구동기가 3 이나 1 을 냈고, 둘 다 켰고, `--driver` 를 안 줬을 때다. `Worked` 는 진 까닭이 서버인지 일인지
  말하지 않으므로 1 은 모두 다시 한다. 진 일꾼이 남긴 브랜치는 `note` 에 적는다.
- **Claude 일꾼**의 모델과 effort 는 설정 「subagent」(구현은 `default`, 검토는 `review`)를 따르고 채우지 않음이면 sonnet 이다. 권한은 부른
  세션을 띄운 값이다. 그래서 묻는 세션이 안 묻는 일꾼을 띄우지 못한다. 검토 일꾼은 쓰기 도구가 없다(셸은 남는다). 지시문은 표준 입력으로 가고,
  부른 세션의 신분을 가리키는 환경은 뺀다(`child_env`). 세션 기록을 남기지 않아 대화 목록에 안 선다.
- 시한이 지나거나 부른 쪽이 끊으면 일꾼의 프로세스 그룹을 끝낸다. 마친 뒤에도 남은 자식을 끝낸다.
- 일꾼 안과 관제소 PC 가 아닌 곳에서는 거절한다(3). API 세션의 상자 안에서는 중계에 부탁하고 2초마다 결과를 묻는다(`_box`). 맡는 쪽은
  아래 「상자 안에서 부르는 `side-run`」이다.
- 발사문의 「API 모델 일꾼」 절은 둘 다 켜고 API 구동기가 실린 관제소에서 Claude 로 뜨는 이슈 세션에만 붙는다(`issues._side_run_line`).
- 시험은 `siderun.POPEN` 에 대역을 넣는다. 비워 두면 던진다. `subprocess.Popen` 과 견주는 막이는 안 듣는다. 루트 conftest 의 유닛 막이가 그
  이름을 갈아 끼운다.

## `plugins/apirun/`

OpenAI 꼴의 추론 서버에 붙는 OpenCode 를 bubblewrap 상자에 넣어 세션 하나로 돌리는 구동기다(이슈 #20637, 설계서
`specs/2026-12-22-inhouse-llm-20627-design.md`). 켜는 법은 [`plugins.md`](plugins.md) 「`apirun` 켜기」에 있다. 모듈마다의 지킬 것은
각 파일의 머리말이 정본이다.

### 상자가 닿는 것과 못 닿는 것

상자 안의 모델은 믿지 않는다. 경계는 bwrap 이고, 관제소는 상자가 쓴 것을 따라가지 않는다. 상자에서 보이는 것은 다음과 같다.

- `/usr`, 인증서와 시간대 몇 파일, 상자용으로 만든 `passwd`·`group`·`hosts`
- `$HOME` 자리의 그 세션의 빈 집(쓰기)
- 원래 저장소 경로에 선 따로 뜬 클론(쓰기). 저장소가 아닌 폴더에서 띄웠으면 `/work` 의 빈 폴더다
- 관제소 코드의 맨 위 항목 가운데 점으로 시작하지 않는 것(읽기 전용). 띄울 때마다 뜬 사본이라 도는 중의 배포가 닿지 않고, 배포가
  바꾼 것은 다음에 띄울 때 보인다. 약 60MB 이고 상자가 내려가면 지운다
- OpenCode 실행 파일(읽기 전용)

사용자의 홈, 토큰과 키, 다른 저장소, systemd 는 보이지 않는다. 망은 루프백(`lo`)뿐이고, 바깥으로 가는 길은 중계의 유닉스 소켓
하나다. 네트워크 이름공간이 가르지 않는 길은 시스템 콜 거름(seccomp)이 막는다. 소켓은 UNIX, INET, INET6, NETLINK 네 갈래만 열리고,
io_uring 과 다른 호출 규약(x32, 32비트), 커널 열쇠 호출은 거절한다. 거름을 못 걸면 까닭을 말하고 띄우지 않는다.

이 거름은 상자 안의 모든 프로세스에 걸린다. bwrap 에 `--seccomp` 로 주어 상자의 1번 프로세스까지 덮고, 클론을 읽어 브랜치를 가져오는
작은 상자에도 같은 것을 건다. `/proc/keys` 와 `/proc/key-users` 는 `/dev/null` 로 덮어 호스트 열쇠의 목록이 보이지 않는다. 거름은
x86_64 와 aarch64 것만 있어, 다른 CPU 에서는 띄우기 전에 까닭을 말하고 거절한다. aarch64 는 실물로 돌려 본 적이 없다.

상자가 막지 않는 것도 있다.

- `/proc/cmdline`·`/proc/modules`·`mountinfo` 같은 호스트 정보는 읽을 수 있다.
- 읽기 전용으로 함께 보는 파일(`/usr` 아래)의 `flock` 으로 두 상자가 짜고 한 비트씩 신호를 주고받을 수 있다. 바깥에는 닿지 않는다.
- 디스크 크기에는 상한이 없다.
- 상자 안의 프로세스끼리는 서로 갈리지 않는다. 모델은 제 OpenCode 서버의 비밀번호를 읽어 권한 요청에 스스로 답할 수 있다. 권한
  묻기는 막이가 아니라 확인이다.

메모리와 프로세스 수는 사용자 systemd 가 있을 때만 세션마다의 scope 유닛이 막는다(`MemoryMax` 8G, `TasksMax` 2048). 없으면 감독이
`setsid` 로 떨어져 나올 뿐이고 상한이 없다.

### 중계가 받는 것

모델 요청은 `POST /v1/chat/completions` 하나이고 받는 모델은 둘뿐이다. 세션의 모델과, 상자를 띄울 때의 하위 일꾼 모델(설정 `api.helper_model`)이다.
다른 이름은 403 이다. 키는 중계만 붙이며 상자에는 없다. 부르는 모델의 서버로 가서 그 서버의 키를 붙이고, effort 와 장부의 모델도 그 모델의 것이다.

**하위 일꾼의 모델**(`ar_super.helper_for`). 상자를 띄울 때(이어 띄울 때도) `ar_set.helper` 로 고른다. OpenCode 설정의 `agents` 에서 OpenCode 에 든
`general`·`explore` 와 리뷰어가 그 모델을 받는다. 저장소가 제 정의에 모델을 적은 일꾼은 그 모델을 부르므로 403 이다. 고른 모델이 없거나, 꺼졌거나,
쉬거나, 하루 금액에 막혔거나, 맥락이 작으면 세션은 뜨고 일꾼도 세션의 모델로 돌며, 까닭 한 줄이 띄운 답과 대화 기록에 선다. 세션의 모델과 같은
것을 고르면 안 고른 것과 같아 `api.helper_effort` 도 듣지 않는다(중계는 이름으로 두 부름을 가른다). effort 는 `api.helper_effort`, 비면 세션의
것이고 그 모델이 받는다고 적은 단계로 낮춘다. 안 적은 서버에는 싣지 않는다. 관제소가 이슈의 일로 부른 일꾼(`driver.for_issue`, 답 초안)에는 이
설정을 쓰지 않는다. 팀원의 글이 고른 초안 모델의 서버 밖으로 나가지 않게 하위 일꾼도 그 모델로 돌고, 다른 이름은 중계가 403 으로 막는다.

쉼과 하루 금액은 서버마다 본다. 일꾼의 서버가 막히거나 잇달아 지면 그 일꾼의 부름만 지고 세션의 턴은 잇는다.

콘솔은 `ar_routes.TABLE` 에 있는 끝점만, 그 세션에 붙은 이슈에 한해 받는다. 이슈 나누기와 합치기, spawn, 머지 등록,
팀으로 올리기, 결정 밀어 두기, 「상태: 기다림」으로 때를 정해 나중에 띄우기는 거절한다.

새 이슈는 등록만 받는다(이슈 #20643). `issue-new` 는 제목, 본문, 크기, 태그, 요건, 요청자, 받는 사람만 보내고 `--now` 를 비롯한 나머지
옵션은 거절한다. `issue-dispose` 의 「등록만」도 받는다. `issue-followup` 이 새 번호를 따는 때(`--outside`, `--replace`, 합격선이 없는 이슈의 후속)도
등록만 하고 띄우지 않았다고 답한다. 같은 이슈의 다음 회차로 잇는 것은 API 세션으로 뜬다. 콘솔은 만드는 자리에서 「사람이 띄울 판」과 구동기 표식을 함께 달고, 콜론이 붙은
태그는 그 세션의 `repo:<키>` 만 받고, 동작을 바꾸는 태그(조정, 조수 등)는 거절한다. 같은 제목이 이미 있으면 번호를 말하지 않고 아무것도
안 만든다. 팀 이슈가 아닌 세션에서 팀 서버로 올라갈 새 이슈는 만들지 않는다. 하루 상한은 위임 처분의 것을 함께 쓰고 저녁 알림 「세션이 정한 것」에
실린다. 만든 이슈는 사람이 띄운다. 상자의 중계는 콘솔의 주소 대신 `added=<번호>` 를 돌려준다.

`/side-run` 은 콘솔로 넘기지 않고 중계가 답한다(아래 「상자 안에서 부르는 `side-run`」).

세션을 띄울 수 있는 끝점은 그 발사가 API 로 갈 때만 넘긴다. 토큰과 세션 신원은 중계가 붙이므로 상자 환경에는 없다.

상자 안의 `issue-*` 명령은 중계를 부르지만 링크는 사람이 여는 주소로 찍는다. 상자는 환경변수 `WATCHDOG_LINK` 로 콘솔의 공개 주소를
받고, `config.cli_link` 와 `config.OPS_SVC_BASE` 가 이것을 읽는다. 「닿지 못했다」 오류에는 실제로 부른 주소(중계)를 적는다.

### 브랜치와 머지

상자 클론에는 기준 브랜치를 로컬 이름으로도 세운다(`origin/<기준>` 과 같은 커밋). 기준 브랜치는 원본의 `refs/remotes/origin/HEAD` 가 가리키는 것,
없으면 `main`·`master`·`develop` 가운데 원본에 하나뿐인 것이다. 세션이 그 브랜치에서 떴거나(`main`/`main/x` 처럼 이름이 겹쳐 git 이 둘을 함께 못 세울 때도)
손대지 않는다. 클론의 `.git/info/exclude` 에는 `/HANDOFF.md` 를 둔다 — 첫 상자에도 세우고, 저장소가 `HANDOFF.md` 를 추적하면 git 이 이 줄을
건지 않으므로 전과 같다. 가린 인계문이 건네받은 글 그대로도 아니고 원래 저장소에도 없으면 잃을 것으로 보고 상자를 남긴다. 기준 브랜치 로컬 이름은 상자가 새로 만든 브랜치가 아니고, 같은 이름의 `origin/<기준>` 과 같고 원래 저장소에 있는 커밋이면(`origin/*` 는 상자가 옮길 수 있다) 가져오지도 잃을 것으로 보지도 않는다.
그 브랜치에 커밋하면 새 작업이므로 `api/<id8>/<기준>` 으로 가져온다.

클론의 브랜치는 턴이 끝날 때마다 원래 저장소의 `api/<id8>/<브랜치>` 로 가져온다. 상자가 가져오게 한 자리는 상자가 못 보는
`box/<sid>/fetched.json` 에 적는다. 원래 저장소의 브랜치가 그 자리에 그대로 있을 때만 고쳐 쓰므로, 사람이 그 브랜치에 한 커밋은 가져오는 사이에 한 것까지 덮지 않는다.
사람이 지운 브랜치는 상자에 새 커밋이 생겼을 때만 다시 만든다.

가져오지 못한 브랜치는 대화 기록에 이름과 까닭을 한 줄 적는다. 까닭이 그대로면 턴이 더 돌아도 다시 적지 않는다. 그동안 상자의 새 커밋은
상자에만 있다. 까닭마다 푸는 법은 다음과 같다.

- 사람이 고친 브랜치: 원래 저장소에서 그 브랜치의 이름을 바꾸거나(`git branch -m`) 지우면 다음 턴이 끝날 때 가져온다.
- 원래 저장소에 체크아웃된 브랜치: 다른 브랜치로 옮겨 가면 다음 턴이 끝날 때 가져온다.
- 그 밖: git 이 낸 말을 그대로 적는다.

상자에서는 머지를 등록하지 못한다. 머지 게이트가 그 브랜치의 코드를 상자 밖에서 돌리기 때문이다. 결과를 읽어 본 사람이 머지 등록과
push 를 상자 밖에서 한다. `api/<16진 8자>/` 브랜치의 커밋은 이슈 화면의 커밋 목록에 세우지 않고, 보통 브랜치에 머지하면 나온다.

클론은 원래 저장소에서 닿는 객체만 받는다(지운 비밀값이 따라가지 않는다). 이 저장소에서 재 보니 디스크를 약 640MB 쓰고, 부하에 따라
21초에서 31초가 걸리며, git 의 메모리 꼭대기가 파일 캐시까지 약 1.8GB 다. 이 일은 콘솔의 cgroup 밖 scope 에서 돈다. 작은 저장소는
1초쯤이다.

### 세션에 싣는 글과 막이

Claude Code 의 훅과 플러그인이 하던 몫이다(이슈 #20643). 글은 Claude 의 훅과 같은 함수로 상자 밖에서 짓고(`ar_rules`), 감독이 상자가 읽기만
하는 자리 `/run/wd` 에 적는다. 상자 안의 플러그인(`oc_plugin/index.js`)은 그것을 모델 요청마다 시스템 글 끝에 싣는다.

| 받는 쪽 | 싣는 글 |
|---|---|
| 주 세션 | 팀 규칙, 낱말표(`claude-plugin/rules/api-session.md`), 붙은 이슈 |
| 하위 일꾼 | 팀 규칙의 짧은 판, 낱말표 |

낱말표는 규칙과 스킬에 적힌 Claude Code 의 도구 이름이 여기서 무엇인지, 상자에서 못 하는 일(머지 등록, 바깥 망, 브라우저 등)과 대신 할 일이
무엇인지 적은 글이다. 규칙과 스킬의 글은 고치지 않고 그대로 준다. 이슈는 세션이 뜬 뒤에 붙으므로 턴이 끝날 때마다 다시 짓는다. 글이
그대로면 다시 쓰지 않는다. 바뀌면 모델 서버의 앞부분 캐시가 깨진다.

스킬은 `claude-plugin/skills` 폴더를, 리뷰어 일꾼은 `claude-plugin/agents/code-reviewer.md` 를 OpenCode 설정이 가리킨다
(`ar_box.opencode_config`). 받는 사람 점검자는 없고, 독립 확인자는 관제소가 상자 밖에서 띄운다(`proofask.py`). 청하지 않았거나 사람이 안 띄웠으면 리포트에 「독립 확인 없음」이 뜬다.

`shell` 도구 앞에서는 Claude 의 막이 스크립트(`claude-plugin/hooks/worktree-archive-guard.py`)를 같은 JSON 으로 부른다. 막으라고 하면 그 까닭이
도구의 오류로 모델에게 간다. 이 플러그인은 경계가 아니라 도움이다. 상자 안의 모델은 이것을 피해 갈 수 있으므로, 막이가 깨지거나 늦으면 그냥
지나간다.

### 턴이 끝날 때와 맥락의 크기

이슈에 붙은 세션이 결정 카드 없이 대화 글로만 묻고 턴을 끝내면, 감독이 그 턴을 되돌려 카드로 올리게 한다(`ar_super.send_back`). 판정과 글은
Claude 의 멈춤 훅과 같은 함수(`claude-plugin/lib/asktext.py`)다. 사람 글 하나에 한 번이고, 한 번만 도는 발사와 「대화」, 끊기거나 실패한 턴은
되돌리지 않는다. 정하기 전에는 행을 쉬는 것으로 적지 않고 기록에도 턴의 끝을 쓰지 않아, 화면은 그동안 「작업 중」이고 대화에는 한 턴으로 선다.
DB 를 못 읽거나 글을 못 넣으면 턴은 그대로 끝난다. 닫힌 이슈의 세션에는 물음을 새 이슈의 본문에 남기라고 한다. 상자의 세션은 새 이슈에 붙지
못해 거기에 카드를 올릴 수 없다.

맥락의 크기는 감독이 마지막으로 끝난 답의 토큰으로 잰다(`measure`). `/run/wd/ctx.json` 에 적고 상자 안의 `ctx` 가 그것을 읽는다. 선은 설정
「컨텍스트 상한」의 %를 그 곳의 `context` 에 곱한 값이다. 도는 턴에서 선을 넘으면 세션에 한 번 말한다. 다음 세션이 API 로 뜰 수 있고 열린
이슈가 있으면 `handoff-relay` 로 넘기라고 하고, 아니면 하던 단계를 마무리하라고 한다. 이어받은 세션이 첫 답부터 선을 넘어 있으면 앞 세션이
남긴 것만으로 넘은 것이라 다음 세션도 똑같다. 그때는 넘기라고 하지 않고 마무리하고 사람에게 알리라고 한다(`born_over`). 한 번이라도 선 밑에
있었으면 넘기라고 한다. `context` 를 안 적은 곳에서는 선이 없어 말하지 않는다.

감독이 모델에게 하는 두 말은 사람 글로 서지 않는다. 대화에는 짧은 한 줄(`transcript.DRIVER_NOTE`)로만 보인다.

모델에게 말해 풀리지 않는 두 가지는 사람에게 넘긴다(`ar_halt`, 이슈 #20731). 기준이 되는 수는 `ar_super` 의 상수다.

- **헛도는 턴**: 한 턴에서 같은 도구를 같은 인자로 다섯 번(`SAME_CALLS`) 잇달아 부르면 턴을 끊는다. 결과가 달라도 같은 호출이고, 사이에 다른
  호출이 있으면 새로 센다. 세션이 붙은 열린 이슈에 결정 카드와 `wait:decision` 표식을 올리므로 답은 그 세션으로 돌아간다. 답을 안 한 앞의
  같은 카드는 내린다. 이슈가 없거나 닫혔거나 「대화」이거나 팀원 요청이면 알림만 간다. 사람이 권한 요청을 보고 있으면 끊지 않고 답을
  기다린다. 하위 일꾼의 턴은 보지 않는다.
- **못 줄이는 대화**: 자동 요약이 두 번(`SHRINK_FAILS`) 잇달아 지면 새 세션으로 넘기라고 기록에 적고 알린다. 세션마다 한 번이다. 요약은 글을
  읽기 앞에 지므로 그 뒤의 글은 모델에 닿지 않는다. 그래서 `handoff-relay` 를 시키지 않고 사람에게 말한다.

### 이어달리기

상자 안에는 세션을 띄울 길이 없다. 그래서 `handoff-relay` 는 상자 안에서 저장한 인계문, 커밋하지 않은 것, 브랜치 이름을 재고 관제소를
한 번 부르며(`relay.relay_box`), 관제소가 허가, 띄우기, 기록, 늦춘 정지를 그 한 요청에 한다(`issues._relay_heir`). 옛 세션의 id 는 상자가
아니라 중계가 채운다.

구동기의 `start(heir=…)` 는 옛 감독에게 브랜치를 가져오게 하고, 원래 저장소에 선 커밋이 상자가 말한 것과 같을 때만 띄운다. 새 상자는 그
커밋의 그 브랜치에서 `HANDOFF.md` 를 갖고 시작한다. 모델, effort, 권한, 폴더는 옛 세션의 것이다. 어디서든 거절되면 아무것도 안 뜨고 옛
세션은 그대로 산다.

건너가는 것은 커밋한 것과 인계문, 그리고 앞 상자의 증거 폴더다. 이어받은 세션이 새로 커밋하면 `api/<새 id8>/<브랜치>` 가 서고, 앞 세션의 커밋까지 거기 다 들어 있다.
새로 커밋한 것이 없으면 서지 않고, 결과는 `api/<옛 id8>/<브랜치>` 에 그대로 있다.

증거 폴더(`~/.cache/session-proof/<이슈>-<브랜치>`)는 이 이어달리기의 주 이슈와 넘긴 브랜치의 것 하나만 새 상자의 집에 베낀다(`ar_box._bring_proof`, 이슈 #20852).
이슈 번호는 상자가 아니라 관제소가 지은 발사 번호에서 읽는다. 다른 이슈나 다른 브랜치의 것은 안 옮기므로, 브랜치를 만들기 앞에 기준 브랜치에서
찍은 것(`<이슈>-main`)은 건너가지 않는다. 앞 상자가 쓴 파일이라 링크를 따라가지 않고 보통 파일만 옮기며, 상자 밖의 증거 자리에는 아무것도 쓰지 않는다.
200MB 와 2000개까지이고 `before` 를 먼저 옮긴다. 못 옮긴 것이 있어도 세션은 뜨고, 이어받은 세션의 첫 글 끝에 그렇다고 적는다.

띄우는 데 100초(`HEIR_SEC`), 중계가 관제소의 답을 기다리는 데 120초까지 든다. OpenCode 의 `shell` 은 120초가 지나면 명령을 끊지 않고 뒤로
보낸다(2.6.7 실측). 세션에 싣는 글이 `timeout` 을 180000(밀리초)으로 주라고 하는 까닭이다. 상자가 쓴 발사문 속의 `{wd_…}` 는 채우지 않고 글자 그대로 넘긴다(`prompt_pieces.protect`).

답을 못 들은 상자는 다시 부른다. 관제소는 먼저 구동기의 산 행에서 `heir_of` 가 이 옛 세션인 것을 찾는다. 있으면 띄우지 않고 앞의 부름이
적다 만 기록(원장, 승계, 잠금, 늦춘 정지)만 마저 한 뒤 그 세션을 알려 준다. 그사이 옛 세션이 더 커밋했어도 셋째를 띄우지 않고, 그 커밋이
`api/<옛 id8>/<브랜치>` 에 있다고 말한다. 이어받은 세션이 이미 죽었으면 새로 띄운다.

저장한 인계문(`refs/handoff/<브랜치>`)은 넘기든 안 넘기든 브랜치와 함께 원래 저장소의 `refs/handoff/api/<id8>/<브랜치>` 로 가져온다. 못
가져온 것이 있으면 상자를 치우지 않고 까닭을 대화 기록에 적는다. 이 자리의 판은 제목으로 이슈를 정하지 않는다. 제목의 `[#N]` 은 상자가
지었기 때문이다. `<id8>` 세션이 트래커에서 붙은 이슈의 것이다(`tracker.box_bgs`, 커밋 제목으로 붙은 행은 뺀다). 그 판은 회차의 원장
(`workledger.handoff_versions(boxed=…)`), 대화 면 이음매의 「HANDOFF 보기」, `/issues/<N>/handoff`(워크트리 파일 아래에 ref 마다 끝 판)에
선다. 상자가 지은 글이라 화면은 md 로 그리지 않고 글자 그대로, 앞 64KB(`BOX_HANDOFF_MAX`)만 보이고 그렇다고 말한다. 한 화면에는 새것
다섯까지고 나머지는 수로 말한다. 원장은 세션마다 ref 10개, ref 마다 20판까지만 거슬러 오른다. UTF-8 파일이 아닌 판은 싣지 않는다.

상자의 세션이 받는 글은 띄운 글만 사람 글(`origin` 이 `human`)이고, 그 뒤 글은 관제소가 넣은 것이라 「관제소가 보낸 글」로
선다(`ar_record.CONSOLE`). 터미널이 없어서다. 새 세션의 클론에는 판이 없어 `handoff-relay check` 는 「판정 불가」이고, 새 세션은 인계문을 전부 대조한다.

### 짧은 호출

이슈 분류와 요약은 세션 없이 글을 한 번 주고 답 하나를 받는다(`ar_short`, 이슈 #20643). 도구가 없으므로 상자와 OpenCode 를 거치지 않고, 부른
프로세스에서 추론 서버로 바로 간다. 본문의 허용 칸, 키 붙이기, 다른 주소로 넘기는 응답 거절은 중계와 같은 함수다(`ar_relay` 의 `model_body`·
`dial`·`post`·`unfit`). 스트리밍은 쓰지 않는다. 한 번만 부르고 되풀이하지 않는다.

`timeout` 은 이름 찾기부터 장부 적기까지의 전체 시한이다. 조금씩 흘리는 서버도 시한에 끊는다. 답은 1MB 까지 받는다.

| 끝난 모양 | 부르는 쪽이 받는 것 |
|---|---|
| 곳이나 키를 못 쓴다, 연결이 안 된다, 다른 주소로 넘긴다, HTTP 401·402·404·429 | `error` 와 `stop`. 여러 건을 도는 회차는 멈춘다 |
| 403(글의 내용 때문에 그 한 건만 거절하는 서버가 있다)과 그 밖의 HTTP 오류, 시한 초과, 도중에 끊김, 빈 답이나 모르는 꼴, 길이 상한에서 잘린 답 | `error` 만. 다음 건은 부른다 |

까닭에는 서버가 준 글을 160자까지 옮기고, 키는 지운다. 401 의 글은 받은 키를 반쯤 가려 되읊는 서버가 있어 옮기지 않는다.

### 금액 장부와 화면

중계와 짧은 호출은 추론 서버로 떠난 호출마다 표 `llm_call` 에 한 줄을 적는다(`ar_ledger`, 설계서 `specs/2026-12-24-api-cost-20686-design.md`). 실패하거나
끊긴 호출도 한 줄이다. 중계가 거절한 요청과 서버에 연결하지 못한 것은 적지 않는다. 대화 글은 적지 않는다. 금액은 부른 때에 정한다.

1. 서버가 응답의 `usage.cost` 로 준 청구액(`src` = `bill`). `usage.is_byok` 가 참이면 `cost` 에 `upstream_inference_cost` 를 더한 값이다
2. 없으면, 끝까지 받은 호출에 한해 토큰에 그 서버의 `price`(100만 토큰당 달러)를 곱한 값(`rate`). `cached` 단가가 없으면 `in` 단가로 센다
3. 둘 다 안 되면 `usd` 는 NULL 이고 `why` 가 까닭이다(`cut`·`fail`·`nousage`·`norate`)

못 적은 줄(DB 잠김)은 쥐고 있다가 다음 호출과 세션이 끝날 때 다시 적는다. 끝날 때는 남은 줄을 감독의 로그에 먼저 적고 2초(`BOOK_SEC`)만 다시 해 본다. 중계가 도는 감독 프로세스도
`load_headless` 로 `schema` 를 실어 콘솔이 표를 만들기 전에도 적는다. 이슈를 지워도 줄은 남는다. 이슈는 읽을 때 `/usage` 와 같은 규칙으로
세션에서 찾는다. 짧은 호출은 세션이 없어 `sid` 가 `short:triage`·`short:summary` 이고, 화면은 이것을 이슈에서 찾지 않고 「짧은 호출」로 모은다. 어느
이슈를 분류하거나 요약했는지는 장부에 없다.

남은 한도(`ar_limit`)는 호스트가 `openrouter.ai` 이고 `https` 인 서버에 키가 있을 때만 묻는다. 3분 안에 물어본 값은 다시 받지 않고, 「다시 읽기」는
그 안이어도 받는다. 못 받으면 마지막 값에 까닭을 붙인다. 캐시 이름에 주소와 키의 해시가 들어 키를 바꾸면 옛 값이 따라오지 않는다. 경고 문턱
80%와 3분은 코드 상수다.

화면(`ar_page`)은 그릴 때 네트워크를 타지 않고 마지막 한도를 쓴다. 새 값은 조각 `/fragment/api-models` 가 받는다. 키, 키의 이름표, 키의 누계는
화면과 조각과 캐시 어디에도 없다.

### 설정 `api.*`

칸은 `ar_set.SPECS` 가 정하고 `reg.setting` 으로 넣는다(이슈 #20731). 플러그인을 끄면 칸도 카드도 없고 저장한 값은 남는다. 읽는 길은 `ar_set.value(키)` 하나다.

| 프로세스 | 칸이 들어오는 때 |
|---|---|
| 콘솔, 짓기 프로세스 | `load_all` |
| 배치, 머지 워커, 발사하는 CLI | `driver` 가 처음 구동기를 물을 때. `load_drivers` 가 종류 `settings` 를 구동기보다 먼저 싣는다 |
| 감독과 그 안의 중계 | `ar_set` 이 처음 읽을 때 `load_headless(("settings",), only={"apirun"})` |

값은 부를 때마다 DB 에서 읽는다. 바꾼 값은 다음 세션부터 듣고, 쉬는 감독은 `api.idle_min` 을 1분마다 다시 읽는다. 못 읽으면(잠긴 DB) 표준에러에 한 줄
남기고 그 프로세스가 마지막에 읽은 값, 읽은 적이 없으면 공장값이다. 그때 모델을 안 고른 세션은 안 뜬다. 어느 서버를 골랐는지 모르기 때문이다. 이름을 댄 모델은 뜬다.

`api.place` 와 `api.model` 은 모델을 안 고른 세션과 짧은 호출이 갈 곳이다. 둘 다 비면 쓸 수 있는 첫 서버의 첫 모델이고, 모델만 고르면 그것을 가진 첫 서버다.
고른 서버나 모델이 없어졌거나 꺼졌으면 다른 것으로 넘기지 않고 까닭을 말하며 거절한다. 모델을 고른 세션은 그대로 뜬다. 꺼진 서버와
쉬는 서버의 모델도 「둘 다」에서 Claude 로 넘어가지 않고 그 까닭으로 거절된다(`Models.refused`). 이슈나 배치에 골라 둔 것이면 칸에 「지금 못 쓰는 모델」로 선다. 두 칸의 보기는
사이트 설정에서 나온다(`defaults.MADE_PICK`). 목록에서 빠진 저장값도 지우지 않는다.

현지 0시부터 쓴 돈이 `api.daily_usd` 에 닿으면(`ar_day`) 새 세션, 이어 띄우기, 짧은 호출, 도는 세션에 보내는 글과 다음 턴을 까닭과 함께 거절한다. 도는
턴은 끝까지 간다. 단가를 0으로 적은 서버는 막지 않고, 값이 0이면 그런 서버만 부른다. 금액을 모르는 호출은 세지 않는다. 알림은 같은 금액에 하루 한 번이고(금액을 올린 날 다시 닿으면 또 알린다), 어느
프로세스가 낼지는 상태 뿌리의 `day.json` 잠금이 정한다.

`context` 를 64,000 보다 작게 적은 서버(`ar_conf.SESSION_MIN`)는 짧은 호출만 맡는다. 모델 목록에 안 서고, 그 모델로 띄우거나 이으면 거절한다.

### 세션이 내려가고 지워지는 때

턴 없이 설정 `api.idle_min`(공장값 10분)이 지나면 감독까지 내려가고 행은 `done` 이 된다. 한 번만 도는 발사(`once`)는 턴이 끝나면 바로 내려간다. 글을 보내면 같은
저장 폴더로 다시 띄운다.

내려간 세션에도 사람 답이 간다(이슈 #20643). 이슈의 결정이나 팀원 요청에 답하면 관제소가 그 이슈의 가장 새 회차를 보고, 쉬어 내려간
세션이면 앞 대화 그대로 다시 띄우며 답을 넣는다(`batch._rested_session`, `_wake_rested`). `merge-request --wait` 로 기다리던 세션도
기다린 머지가 착지하면 같은 길로 깨운다. 그 밖의 자동 깨우기, 곧 제 머지의 착지와 날짜 예약(`_wake_same_issue`)은 이 세션을 깨우지 않고
새 회차를 띄운다. 며칠 전에 쉰 대화를 저절로 되살리지 않으려는 것이다.

다음은 쉬어 내려간 세션으로 보지 않는다.

- 사람이나 관제소가 세운 세션(`stopped`), 일하다 끊긴 세션(`working`), 정지가 큐에 선 세션
- 한 번만 도는 발사, 상자를 치운 세션(행의 `resumable` 이 거짓이다)
- 뒤에 새 회차가 붙었거나, 이 이슈 뒤에 다른 이슈로 옮겨 간 세션
- 담당이 남인 팀 이슈의 세션. 잇는 것은 담당 PC 의 몫이다

끝은 셋이다.

| 끝 | 하는 일 |
|---|---|
| 들어갔다 | 이슈 로그에 한 줄. 새 세션은 띄우지 않는다 |
| 못 띄웠다 | 까닭을 로그에 남긴다. 표식(`wait:decision`)과 발사분이 있으면 새 세션을 띄우고, 새 세션도 안 뜨는 자리면 「답을 못 전함」 알림을 낸다 |
| 들어갔는지 모른다 | 「들어갔는지 모름」 알림을 낸다. 다시 보내지 않고 새 세션도 띄우지 않는다. 머지 깨우기 글이 그랬으면 그 세션이 끝난 뒤 새 세션을 띄운다 |

띄우는 데 몇 초가 걸려 콘솔은 이 일을 뒤 스레드로 넘기고 바로 답한다(`_resume_aside`, 상태 `waking`). 같은 이슈의 답은 하나씩 차례로 간다.
넘기기 전에 표 `setting` 에 `resume.aside.<임의의 글>` 한 줄을 남기고 끝나면 지운다. 도중에 콘솔이 내려가면 다음에 뜬 콘솔의 대기 일
고리(15초)가 그 줄을 지우고 이슈 로그 한 줄과 「답이 갔는지 모름」 알림 한 통을 낸다(`batch.aside_sweep`). 글이 이미 들어갔을 수 있어 다시
보내지 않는다. 배치와 머지 워커는 스레드로 넘기지 않고 그 자리에서 끝낸다.

모델이 셸 도구의 `background` 로 돌렸거나 시한을 넘겨 뒤로 간 명령이 있으면 끝날 때까지 기다리고, 그 결과로 열린 턴까지 마친 뒤에
내려간다. 기다리는 것은 마지막 턴이 끝난 뒤 2시간까지다. 10분마다 보므로 실제로는 10분쯤 더 갈 수 있다. `cmd &` 나 `nohup` 으로 떼어
놓은 명령은 OpenCode 의 목록에 없어 기다리지 않는다.

상자가 내려가면 안에서 돌던 명령도 모두 끝난다. 쉬어서 내려갈 때도 사람이 끌 때도, 무엇을 끝냈는지 대화 기록에 한 줄 적는다. 상자나
감독이 스스로 죽었으면 무엇이 돌았는지 알 길이 없어 적지 못한다.

끝난 상자는 새 세션의 감독이 뜰 때와 배치 잡 「끝난 API 상자 치우기」(`api-box-sweep`, 매일 05:10, 관제소 PC, 켠 채 심는다)가 돌 때 치운다(`ar_super.sweep`,
이슈 #20846). 먼저 끝난 지 설정 `api.box_days`(공장값 1일)가 지난 것을 치우고, 남은 끝난 상자를 모두 더한 크기가 `api.box_gb`(공장값 20GB, 1GB 는
10^9 바이트)를 넘으면 날이 덜 됐어도 오래전에 끝난 것부터 치운다. 끝난 지 6시간(`MIN_SEC`, 코드 상수)이 안 된 것과 산 것은 상한을 넘어도 둔다.
치우기는 한 번에 하나다(`apirun/sweep.lock`) — 겹치면 뒤의 것은 아무것도 안 하고 돌아온다. 살아 있거나 이어 띄우는 중인 상자와 감독 자리가
잡힌 상자는 합계에도 안 센다. 보관 현황의 자리는 「API 세션 상자」(`api-boxes`)다. 치우면 잃을 것이 있는 상자는 둔다. 다음 가운데 하나라도 있거나, 원래
저장소가 없어졌거나 다 살피지 못했으면 그렇다.

- 커밋하지 않은 것, 치워 둔 것(stash), 하다 만 머지나 다시 얹기
- 가져오지 못한 브랜치, 브랜치 없이 한 커밋, 원래 저장소에 없는 꼬리표나 메모(notes)
- 등록된 딸린 작업 폴더(`git worktree`). 깨끗하고 그 브랜치를 다 가져왔어도 등록이 남아 있는 한 둔다
- 작업 폴더 안의 다른 git 저장소(`.gitignore` 에 든 폴더 안의 것과 하위 모듈도)
- 저장소 없이 뜬 세션이면 작업 폴더의 파일

`.gitignore` 에 든 파일, 상자의 집에 둔 것, 모델이 고쳐 쓰거나 되감아 버린 커밋은 세지 않는다. 둔 까닭은 세션 파일의 `kept` 와 살펴본 감독의 로그에 있고 화면에는 나오지
않는다. 로그에는 자리도 적는다. 치우기가 돌 때마다 다시 살펴, 잃을 것이 없어졌으면 치운다. 치운 세션은 이어 띄울 수 없고 대화 기록은
남는다. 클론하다 죽어 모델이 한 일이 없는 것은 기다리지 않고 치운다.

### 답 초안을 API 의 일꾼이 쓸 때

팀원 요청의 답 초안(`askdraft.py`)은 `driver.work` 의 `review` 일꾼 하나로 돈다.

- 누가 쓰는지는 설정 「답 초안 세션 모델」이 정한다(`_way`). 「둘 다」에서 아무도 안 골랐으면 설정 칸에 보이는 공장값(sonnet)이고, 「새 세션의 기본 구동기」가 API 여도 그렇다. API 만 켰으면 늘 API 다.
- **져도 Claude 로 넘기지 않는다.** 팀원의 글은 사람이 고른 구동기에만 간다. 고른 모델이 목록에서 빠졌거나 플러그인이 내려가도 공장값(sonnet)으로 읽지 않고 까닭을 말한다(`model_of`).
- 자리가 없거나, 서버가 쉬거나, 하루 금액을 다 썼으면 `queued` 로 줄을 서고 카드가 까닭을 단다(`_wait`). 누른 것은 설정이 「누를 때만」이어도 줄에 남는다. 띄우는 순간이나 도는 도중에 그렇게 되면 줄로 되돌린다. 돈을 쓰다 진 것은 세 번까지다(`BACK_MAX`).
- 답은 일꾼의 마지막 글이고 JSON 이다. `parse_text` 가 읽고 답을 고르는 규칙은 Claude 의 것과 같다(`_judge`). 꼴이 틀리면 새 일꾼에게 한 번 더 시키고, 또 틀리면 error 다.
- 일하는 자리(분리 워크트리)의 클론이 상자에 선다. 첨부는 `work` 의 `files` 로 주고, 사본이 `/run/wd/files` 에 읽기만 되게 선다(`ar_box.put_files`).
- 금액은 그 요청의 이슈로 센다. `caller` 가 세션이 아니라 `driver.for_issue(번호)` 다. 한 번의 금액 상한은 없고 하루 금액이 막는다. 카드에는 금액이 안 선다.
- 계정 여유, 세션을 받는 PC, 폴더 신뢰는 보지 않는다. 일꾼은 관제소 PC 의 상자에서 돈다.

### `side-run` 의 일꾼

`ApiDriver.work`(이슈 #20731)는 세션과 같은 감독, 상자, 중계로 한 턴을 돌리고, 끝날 때까지 부른 스레드를 붙들었다가 `driver.Worked` 를 준다. 세션과 다른 점은 다음과 같다.

| 무엇 | 일꾼에서는 |
|---|---|
| 답 | 대화 기록의 마지막 턴, 마지막 답의 글이다. 실패했거나 끊겼거나 헛돌았거나 글이 없으면 `rc` 1 이고 까닭이 `note` 에 있다. 서버의 사정(키, 잔액, 몰림, 죽음)으로 졌으면 `note` 가 `driver.SERVER_HEAD` 로 시작한다 |
| 부른 프로세스가 죽으면 | 감독이 그것을 지켜보다 턴이 도는 중이어도 끝낸다. 3초 안에 안 끝나는 상자는 죽인다 |
| 관제소 부르기 | 중계가 모두 거절한다 |
| 사람에게 묻기 | 없다. 권한 요청은 감독이 승인하고, 헛돌아 끊어도 카드와 알림을 내지 않는다 |
| 상자 | 끝나면 바로 치운다. 잃을 것이 있으면 두고 까닭과 자리를 `note` 로 말한다. 리뷰 일꾼의 것은 브랜치도 가져오지 않고 버린다 |
| 화면 | 세션 목록에 없고, 이어 띄우거나 글을 보낼 수 없다. 자리는 하나 쥐므로 자리가 없다는 까닭에 「세션이 시킨 일꾼 n개」로 센다 |
| 금액 | 장부의 `sid` 는 일꾼의 것이고, 화면은 세션 파일의 `work.caller` 를 따라 부른 세션의 이슈에 붙인다(`ar_state.payer`) |

일꾼의 대화 기록은 `<sid>.work.jsonl` 이다. 이름이 달라 대화 검색에 들지 않는다.

### 상자 안에서 부르는 `side-run`

API 세션이 상자 안에서 `side-run` 을 부르면 중계가 `POST /side-run` 과 `GET /side-run/<id>` 에 스스로 답한다(`ar_side`, 이슈 #20731). 콘솔로는 가지 않는다.
일꾼을 돌리는 것은 부른 세션의 감독이다. 그래서 세션이 멈추거나 쉬어 내려가거나 죽으면 일꾼도 끝난다.

| 무엇 | 어떻게 |
|---|---|
| 구동기와 모델 | 늘 API 다. `driver.role.*` 이 Claude 면 `note` 로 말한다. 모델은 세션이 쓰는 것만 받는다. 안 대면 `api.helper_model` 이고, 그것을 지금 못 쓰면 `note` 로 말하고 기본 모델이다(상자 밖 `side-run` 도 같다, `ApiDriver.worker_model`) |
| 저장소와 시작 자리 | 부른 세션의 저장소뿐이고 상자가 못 고른다. 감독이 클론의 브랜치와 커밋을 읽고(`ar_box.standing`) 원래 저장소로 가져온 뒤, 거기 선 것과 같을 때만 그 커밋에서 띄운다. 브랜치 없이 서 있으면 거절한다 |
| 돌아오는 것 | 새 커밋을 `git bundle` 로 싸 `/run/wd/side/<id>.bundle` 에 둔다(`ar_box.bundle`). 상자는 읽기만 하고 `git fetch` 로 `refs/remotes/side/` 에 받는다. 로컬 브랜치로 받으면 원래 저장소에 한 벌 더 선다. 세션마다 네 개까지 두고, 검토는 꾸러미가 없다 |
| 다시 하기 | `note` 가 `driver.SERVER_HEAD` 로 시작할 때만 API 로 한 번 더 한다. 쉬는 서버라 둘째가 거절되면 첫 결과(1)를 주고 까닭을 덧붙인다 |
| 겹쳐 부르기 | 한 세션에 하나다. 도는 중이면 409 다 |
| 부른 명령이 끊기면 | 결과를 120초 동안 안 물으면(`ar_super.SIDE_LOST_SEC`) 일꾼을 멈춘다 |
| 쉼 끄기 | 일꾼이 도는 동안은 내려가지 않는다. 뒤로 보낸 명령의 두 시간 상한은 일꾼이 끝난 때부터 다시 센다 |

결과는 감독의 메모리에만 있어, 세션을 이어 띄운 뒤에 옛 번호를 물으면 404 다.

### 권한 묻기와 보낸 글

권한은 사람이 앞에 앉은 대화만 묻는다. 한 번만 도는 발사, 권한 생략, `bypassPermissions` 는 묻지 않고, `acceptEdits` 는 셸만 묻는다.

세션에 글을 넣었는데 감독이 제때 답하지 않으면 관제소는 「못 넣었다」가 아니라 「들어갔는지 모른다」고 말한다. 상자가 멎었어도 이미
보낸 글은 나중에 읽힐 수 있어서, 저절로 다시 보내지 않는다. 사람은 그 세션의 대화를 보고 글이 없으면 그 대화에 직접 적어 보낸다.
늦게 읽힌 글은 대화에 읽음으로 선다. 모델 부름이 3번 잇달아 지면 대화 기록에 까닭을 한 줄 적는다.

감독이 턴이 끝난 뒤에 적는 줄(못 가져온 브랜치, 끝낸 명령)은 답이 아니라 `transcript.DRIVER_NOTE` 줄이다. 화면에는 그 줄만 서고 앞 턴의
끝과 마지막 답은 그대로라, 새 답 알림이 가지 않는다.

### OpenCode 점검

`probe.py [--opencode <실행 파일>]` 은 구동기가 실제로 쓰는 길(구동기, 감독, 상자, 중계)을 그대로 타고 모델만 가짜 서버로 바꿔
설계서 표의 동작 14가지와, 표에는 없지만 감독이 기대는 동작 여덟을 점검한다. 여덟은 이름이 「표 밖: 」으로 시작하고 `probe.BEYOND` 에 있다. 뒤로 보낸 명령이 도는
동안 `GET /api/experimental/job?status=running` 에 서고 끝나면 빠지는지, 넘긴 브랜치와 인계문이 새 상자에 서는지 같은 것이다. 이어달리기에서
관제소가 하는 몫은 여기 콘솔이 없어 재지 않는다. 그것은 아래 하네스가 잰다. 줄마다 통과나 실패를 내고 하나라도 지면 종료 코드가 1 이다. 상태는 스크래치 `WATCHDOG_HOME` 에만
둔다. 가짜 모델로 못 재는 것 셋은 출력에 「재지 않음」으로 함께 말한다.

- 새 판 확인을 시도하는지(상자에 망이 없어 보이지 않는다. 설정에 `update: disable` 이 적혔는지만 본다)
- 끊긴 동안의 사건을 놓치는지(관제소는 사건에 기대지 않고 도는 중인지를 묻는다)
- 「턴 끝 훅이 없다」(없는 것은 못 잰다. 관제소가 대신 쓰는 길을 잰다)

설치부터 닫기까지는 `tests/live/apirun-e2e.sh` 가 잰다. Claude Code 가 없는 컨테이너에 관제소를 깔고 진짜 OpenCode 와 가짜 모델로 이슈 하나를 발사,
되돌리기, 결정 카드, 답, 이어달리기, 리포트, 닫기까지 돌린다. 걸음은 `../tests/live/README.md` 의 같은 이름 절에 있다.

### OpenCode 새 판 따라가기

플러그인을 켠 관제소에 배치 「OpenCode 새 판 받기」가 매일 04:20 으로 심긴다(배치 화면에서 손으로도 부른다). 쓰는 판이 없으면 아무것도 안 한다 —
처음 받기는 사람이 한다. 배치 갈래(`run`)는 `apirun-opencode check` 로 가장 새 판만 묻고, 새 판이 있으면 `ar_follow.py follow <판>` 을 제 유닛
(`watchdog-api-follow`, 로그 `opencode/follow.log`)으로 띄운다. 배치 tick 은 3분에 끊기는데 받기와 점검은 그보다 길 수 있어서다. 그래서 새 판이 있는 밤에는
이력이 두 줄이다(시작, 결과).

- `install` 의 종료 코드 3 은 점검에서 졌다는 뜻이다. 한 번 더 해 보고 또 3 이면 쓰던 판도 점검한다(`apirun-opencode probe`, 아무것도 안 바꾼다).
  쓰던 판은 통과하면 이슈를 연다(태그 `opencode-새판`, 담당 「직접」이라 저절로 안 뜬다). 쓰던 판도 지면 이 PC 의 사정이라 이력만 빨갛다. 다른 코드
  (등록부, 받기, 다른 받기가 도는 중)는 이력만 빨갛다. 밤의 점검은 시한을 240초로 준다(손으로 부르면 45초). 한 번의 `install` 은 900초를 넘기면 SIGTERM 으로 끊는다.
- 같은 판은 다시 열지 않는다(닫았거나 지웠어도). 앞 이슈가 열려 있는데 더 새 판도 지면 그 이슈에 한 줄을 더하고, 뒤의 판이 통과하면 그것도 한 줄로 남긴다.
  닫는 것은 사람이다. 다음 밤에도 진 판은 다시 점검하므로 `plugins/apirun/` 을 고쳐 배포하면 저절로 올라간다.
- 설정 `api.follow_days`(공장값 7일)보다 오래 옛 판이거나 새 판을 묻지 못하면 그 벌어짐에 한 번 알린다(누르면 배치 화면). 벌어진 때는 `opencode/follow.json` 이 든다.
- 판을 올린 뒤 묵은 판을 지운다. 쓰는 판, 바로 앞 판, 도는 프로세스가 있는 판은 남긴다. 세션은 서버를 띄울 때마다 `current` 를 다시 풀어 쉬는 세션 몫은 남기지 않는다.

## 세션 판정과 알림 카드(`limitcase.py`·`limitcard.py`, 이슈 #20290)

판정과 카드의 규칙·상태 파일·로그인 끊김 갈래는 [`sessions.md`](sessions.md) 「판정 하나와 알림 카드」, 행마다 판정 값은 매트릭스 `specs/2026-12-12-20290-limit-realign.md`다.

- **판정을 다른 데서 다시 짓지 마라**: 구획·꼬리·지금 줄·알림 카드는 `limitcase.case` 의 결과(`owner`·`why`·`tail`·`head`·`now_text` 등)를 읽기만 한다.
- **`limitwake.run(card=…)`**: `card` 가 주어지면 깨운 결과(`woken`·`failed_sids`·`cap`·`marked_live`·`acct`)를 `notify("limit_wake")` 대신 `limitcard.after_wake` 로 넘긴다.
- **`tick._stops`**: 대화 기록 갈래가 `limit` 인 막힌 세션은 「세션 막힘」 알림에서 뺀다 — 카드가 대신 알린다.

## 한도로 선 세션 깨우기(`limitwake.py`, 이슈 #20275)

계정 사용량 한도에 걸려 선 세션을, 활성 계정에 여유가 생기면 깨운다. 계정을 바꾸는 쪽은 개인 플러그인(`acct_room.tick`의 자동 전환)이고,
이 모듈은 바뀐 뒤(또는 사람이 바꾼 뒤, 한도가 풀린 뒤)의 깨우기만 맡는다. 두 쪽은 스냅숏(`acctroom`) 하나로 만난다. 설계와 근거는
`specs/2026-12-11-acct-autoswitch-design.md` §5.6, 운영 쪽(설정·끄는 법)은 [`sessions.md`](sessions.md) 「계정 한도 대응」이다.

- **tick 자리**: `batch.py` 의 tick 에서 `resume_on_acct` 바로 앞이다(그물 `tests/test_limitwake.py::test_batch_tick_calls_limitwake_before_acct_resume`). 이어 띄우기는 `dispatch.resume_claude` 를 넘기는 자리라 `tests/test_team_launch_scan.py` 의 `RESUME_SITES` 에 `batch.limit_wake` 가 산다.
- **누구를**: 마지막 assistant 줄이 한도 글인 세션. 사람 터미널 세션(`kind=interactive`)과 일하는 중(`busy`)인 세션은 뺀다. 소켓 없는 산 세션은 깨울 길이 없어 뺀다(이어 띄우면 둘이 된다). 이슈 세션은 이슈가 없거나 닫혔거나(`done`) 자동 발사 문(`launchgate.block(by="own")`)이 막는 이슈(사람 보류·보관·「사람이 띄울 판」 표식·기한 넘긴 결정·판 기다림 보류)면 뺀다 — `check_wake`·`resume_claude` 는 그것을 안 보므로 수집에서 거르고, 건너뛴 줄은 매 tick 쌓이니 이슈 로그에 안 남긴다. 배치 세션이 이슈에도 붙어 있으면 배치 몫이라 잡 표지를 이슈 쪽으로 돌아 피해 가지 못한다. 이슈에 더 새 묶음 세션(`sessguard.BOUND_ORIGINS`)이 붙었으면 옛 세션은 뺀다 — 새 회차가 넘겨받은 일을 옛 세션이 되풀이하면 안 된다. 이 거르기(이슈 상태·넘겨받음)는 기록 꼬리(512KB) 읽기보다 먼저다 — 닫힌 이슈의 세션이 대부분이라 뒤에 두면 tick 이 열 배 무거워진다(최종 리뷰 실측 14초). `claude agents --all` 은 등록부가 못 답하는 세션(꺼진 세션·sid 를 모르는 행)이 있을 때만 부른다(tick 당 한 번).
- **수집이 던지면**: 레지스트리를 못 읽으면 `collect_live` 가 던지고 `batch` tick 블록이 접는다(`[batch] limit-wake 실패`). 사람 터미널 세션을 못 가린 채 깨우지 않는다. `claude agents` 를 못 읽으면 산 세션만 깨우고 꺼진 세션은 이번엔 건너뛴다(실패로 안 센다).
- **되풀이 막이**: 같은 한도 줄(uuid)은 한 번, 세션당 하루 3번(실패 포함), 한도 글 7일 넘으면 건너뜀. 깨운 기록은 `config.LIMIT_WAKE_PATH`(`~/.watchdog/limit-wake.json`)에 8일 보관한다. 하루 상한을 넘으면 이슈 로그에 한 줄만 남기고 사람에게 넘긴다.
- **한 tick 의 몫**: 산 세션 글은 모두, 이어 띄우기는 5건까지(한 건이 20초까지 걸려 배치 tick 안에 끝내려고). cwd 를 모르는 꺼진 세션은 몫에 세지 않는다.
- **알림·기록**: 깨운 것이 있을 때만 알림 한 통(`limit_wake`, 목록 라벨 「한도 깨우기」), 이슈에 붙은 세션은 그 이슈 로그에 `[한도 깨우기] …` 한 줄. 자동 전환 알림(`acct_switch`, 「계정 전환」, 통지)과 전환 실패·하루 상한 알림(`acct_switch_fail`, 「계정 전환 실패」, 요구)은 플러그인이 낸다.
- **설정**: `launch.limit_wake`(`any`·`after_switch`·`off`)와 `launch.limit_wake_batch`(`1`·`0`). 기준 %는 자동 전환 기준(`claude.autoswitch`)이 서 있으면 그것, 아니면 `launch.acct_floor` 다. 5시간 사용을 모르면(5시간 칸이 없는 옛 꼴 스냅숏) 주간만 보고, 5시간 한도로 선 세션은 깨우지 않는다(`session_unknown` — 깨워도 다시 선다).

## 사슬 상태(`chain_state.py`·`chain_cli.py`·`chain_words.py`)

이슈 #1947 에서 들였다. 「이 열린 이슈를 지금 누가 이어 가나, 아무도 안 잇는다면 사람이 무엇을 해야 하나」를 한 곳에서 답한다. 설계는 `specs/2026-11-19-chain-state-design.md` 다.

판정의 정본은 `chain_state.kind_of` 하나다. 작업 목록·만든 순, 할 일 화면, 이슈 상세 머리 줄과 계보 카드, 세션 목록, `watchdog chain`, 서버 API(`GET /api/issues/<N>/chain`, `GET /api/chains`), 아침 점검 항목 l 이 모두 이 함수의 답을 그대로 쓴다. 한 이슈를 두고 화면과 CLI 와 알림이 서로 다른 말을 하면 실패로 본다. 화면 낱말도 `kind_of` 가 이슈마다 낸다(`word`·`short`, 목록 한 줄은 `row_text`). 끊김 조건 B1·B2·B3·B4 는 `broken_reason` 에 모여 있지만 바깥에서는 `broken_reason` 을 직접 부르지 않고 `kind_of` 의 `broken` 칸만 읽는다. `kind_of` 가 분기 순서를 지키기 때문이다.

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

깨우는 것은 배치 「판 깨우기」(`batch.wake_waiting_pans`) 하나다. 배치 tick(10분)의 `batch.wake_tick` 이 때(날짜·시각)가 지난 예약을 깨우고, 잡의 스케줄 실행(공장값 매일 08:00)도 같은 함수를 부른다. 잡을 끄면 둘 다 안 돈다. 시각 없는 옛 예약은 `resvtime.LEGACY_AT`(08:00)로 읽고, 새 예약의 기본 시각은 설정 `resv.default_time` 이다. 「계정 여유가 돌아오면」 예약(`wake.room`)은 `batch.resume_on_acct` 가 같은 tick 에 깨우되, 잡을 끄면 이것도 안 뜨고(표식 그대로) 떴으면 그 잡에 `batch_run` 한 줄을 남긴다(엔진이 맡긴 재개는 잡과 무관). 장부 이슈를 다 본 뒤 이슈 행의 예약을 본다. 할 판이 섞인 장부 위에 안 쓴 예약이 있으면 기다림 판은 그 예약이 끝날 때까지 안 깨운다(`reserve.row_leads`).

| 결과 | 장부 없는 예약은 |
|---|---|
| 떴다, 산 세션에 글로 전했다 | 비운다 |
| 발사 문에 막혔다(보관, 열린 결정, 미완 선행), 세션을 확인하지 못했다, 예외가 났다 | 그대로 두어 다음 08:00 이 다시 본다 |
| 프리플라이트에 막혔다, 회차가 너무 많다 | `resv_woke` 에 까닭을 적고 되풀이하지 않는다. 지난 예약으로 서서 사람이 띄운다 |
| 사람이 보류했다 | 안 깨운다. 보류를 풀면 되살아난다 |

장부 예약도 언제 다시 보는지는 같다. 깨운 사실은 칸이 아니라 이슈 로그 `[판 깨움] 판 k 날짜` 가 안다.

## 다시 챙길 날(`recheck.py`·`recheckact.py`)

이슈 #20147 에서 들였다. 남의 회신을 기다리며 손을 놓을 때 이슈에 날짜와 기다리는 것을 적어 두면 그날까지 보관함에 있다가 그날
「내 차례」에 선다. 화면 쪽 이야기는 [`console-screens.md`](console-screens.md) 「다시 챙길 날 창」과 작업 목록 「행과 묶음」에 있다.

새 상태를 만들지 않았다. 날짜는 보관 칸 `archived_until` 을 그대로 쓰고, 이슈 행에 칸 둘을 더했다. `wait_since` 는 기다린 첫날
(`YYYY-MM-DD`), `wait_note` 는 기다리는 것(60자, 한 줄)이다. `wait_since` 가 차 있으면 다시 챙길 날이고 비어 있으면 그냥 보관이다.
`wait_since` 가 차 있으면 `archived_until` 도 차 있다. 세 칸은 팀 서버와 주고받지 않는다(`teamschema.SHARED_ISSUE_FIELDS` 밖).

| 하는 일 | 자리 |
|---|---|
| 세 칸 쓰기 | `tracker.recheck_set`(넣기·고치기, 처음 걸거나 날짜를 바꿀 때만 로그 한 줄), `recheck_clear`(지우기), `recheck_restore`(되돌리기·닫기 취소·합치기 풀기 전용, 지난 날도 받는다) |
| 돌아온 것 찾기 | `tracker.recheck_due_ids`(목록·카드), `tracker.recheck_to_notify`(아침 알림, 마지막으로 보낸 날 뒤) |
| 닫을 때 비우기 | 모든 닫기가 지나는 `tracker.update(state="done")` 이 예약 칸과 같은 자리에서 세 칸을 비운다. 그냥 보관의 날짜는 지금처럼 남는다 |
| 돌아온 보관 지우기 | `tracker._clear_returned_archive` 는 `wait_since` 가 빈 행만 지운다. 다시 챙길 날은 제목 한 줄 고쳤다고 사라지면 안 된다 |
| 합치기와 팀으로 올리기 | 합치기 원본 표(`issue_merge_src`)가 세 칸을 박제했다가 되돌리기에서 되살린다. 팀으로 올리면 `teampromote._send_create` 가 세 칸을 새 번호 행으로 옮기고 옛 번호는 봉하는 닫기가 비운다 |

자동 발사는 날짜가 걸린 동안 날짜가 지나도 잡혀 있다(`recheck.held`). 문(`launchgate._why` 의 `arch`)과, 문을 안 거치고 보관 날짜를
견주던 여섯 자리(`batch.resume_on_decision`, `coord.check_stalled`·`launch_gate`, `disposition._check_origin`·`_check_approve`, 닫기
API 의 다음 판)가 모두 `recheck` 의 판정(`held`, 날짜가 지났는지 볼 필요가 없는 자리는 `on`)을 읽는다. 결정 재개는 답을 기록만 하고 `[결정 재개 안 함] 다시 챙길 날이 걸려 있다 — 사람이
띄운다` 를 남긴다. 사람이 누르는 띄우기만 날짜를 둔 채 뜬다. 그물은 `tests/test_recheck_gate.py` 다.

날짜를 지우면 자동 길이 그 이슈를 다시 집을 수 있다. 그래서 `recheckact.clear` 는 미룬 사이 때가 지난 예약, 이미 온 사건 예약,
답 안 한 결정이 없는 `wait:decision`, 승인 대기열 후보(담당 `claude` 이고 열림) 가운데 하나라도 맞으면 「사람이 띄울 판」 표식
(`hold:no-launch`)을 먼저 달고 같은 커밋에서 날짜를 지운다. 그 이슈는 내 차례에 선다(이슈 #20579). 되돌리기는 그 표식을 지우기가 달았을 때만 뗀다.

아침 알림은 `remind.py` 의 한 절(`remind._recheck`)이다. 설정 칸 `remind.recheck_last` 에 마지막으로 보낸 날을 적는다. 보냈거나
사람이 고른 게이트(조용시간·음소거 등)에 막혔으면 오늘로 옮기고, 게이트를 지났는데 못 보냈으면 그대로 두어 다음 실행이 다시 담는다.
알림 종류 `recheck` 는 `notify.TODO_KINDS` 와 `retract.RETRACT_KINDS` 에 들고, 원장의 `refs` 에 담은 이슈와 그때의 날짜
(`{"recheck": {"<번호>": "<날짜>"}}`)를 싣는다. 거두기(`retract._recheck`)는 그 이슈가 모두 닫혔거나 날짜가 지워졌거나 다른 날짜로
바뀌었을 때만 참이다. 글만 고친 것은 챙긴 것이 아니다. 웹 푸시 맨 위 카드(`plugins/webpush/wpcard.py`)는 결정처럼 알림 행이 아니라
이슈에서 센다(`_recheck_groups`). 그날 것은 08:30 부터 서고, 갈래는 맨 끝, 같은 갈래 안은 목록과 같은 차례다. 그물은
`tests/test_recheck_notice.py`, `tests/test_retract.py`, `plugins/webpush/tests/test_webpush_card.py` 다.

## `tracker.py`

`tracker.py` 는 개인 이슈 저장소(SQLite)다. 이슈 계보, 세션 이벤트, 발사 원장, owner 축의 저장 계약을 확인할 때 이 절을 읽는다.

### 스키마 점검은 프로세스에서 DB 파일마다 한 번

`connect` 는 스키마를 깔고 옮기는 일(`_prepare`)을 열 때마다 하지 않는다(이슈 #20668). 이 프로세스가 같은 파일(장치와 inode)을 이미 점검했고 코드의 스키마 지문과 `PRAGMA schema_version` 이 그대로면 건너뛴다(`_ensure_prepared`). 다른 프로세스가 표나 칸을 바꾸거나 플러그인 표가 늦게 실리면 값이 달라져 저절로 다시 점검한다. 그래서 `_migrate` 에 행을 보고 옮기는 일을 더하면 그 일은 켤 때 한 번 돈다. 도는 동안 새로 생기는 행까지 고쳐야 하는 일은 여기 두지 않는다.

화면마다 DB 를 여는 횟수와 SQL 문장 수의 상한은 `tests/test_db_opens.py` 의 `CAPS` 가 든다. 넘으면 수를 올리기 전에 같은 것을 되풀이해 읽는 자리를 먼저 찾는다.

### 이슈가 아닌 행

`issue` 표에는 이슈가 아닌 행이 둘 있다(`tracker.HIDDEN_KINDS`) — 인박스 조각 `idea` 와 일반 대화 `chat`(이슈 #20544)이다. 뷰 `issue_task` 가 둘을 가리고, 원표를 바로 읽어 `kind` 를 견주는 자리는 `HIDDEN_KINDS` 를 본다. 발사와 세션 붙이기는 조각만 거절한다. 일반 대화에는 세션이 붙기 때문이다.

가린 대화가 끊기지 않게 둘째 뷰 `issue_live`(조각만 뺀다)를 둔다. 세션에서 번호를 찾는 `issues_of_session`, 알림 대상, 사용량 귀속, 머지·push·계정 여유 대기자, 결정 화면의 제목이 이것을 읽는다. 새 목록은 `issue_task` 를 읽고, `issue_live` 를 읽는 함수는 `tests/test_inbox_leak.py::test_live_view_readers_are_listed` 에 까닭과 함께 올린다. 예약 깨우기(`batch._wake_rows`)와 자리 대기(`slot_waiters`)는 이슈만 본다.

뷰 정의를 바꾸려면 `_migrate` 의 글만 고친다. 저장된 정의가 그 글과 다르면 접속이 쓰기 잠금 안에서 지우고 다시 만들고, 같으면 읽기 한 번으로 지나간다.

일반 대화는 허브이자 창이다(`is_hub`·`is_window`). 대화 세션이 연 이슈는 처음 쪽 이슈가 비고 바란 것은 사람이다. 부모 칸에 대화를 적어도 사슬은 그 이슈에서 시작한다(`chain_root_id`).

세션이 읽는 자리 넷도 대화를 알아본다. `/api/session/<id8>/issues` 가 행마다 `kind` 를 싣고, `bin/issue-attach` 가 대화 행 끝에 ` [대화]` 를 단다. 세션 시작 훅은 그 표식으로 「이슈가 아니라 대화」 주입문(리포트·닫기 없음, 물음은 대화에서, 되돌리기 어려운 실행의 승인만 결정 카드)을 내고, 멈춤 훅 `ask-card.py` 는 대화를 되돌리지 않는다. 머지 큐 등록 응답은 대화 번호면 리포트·닫기 줄 없이 「머지 결과는 이 대화에 선다」를 말한다(`_track_kind` 의 `chat` 갈래). `kind` 나 표식이 없는 옛 콘솔이면 훅은 지금과 같다. 정리자는 턴이 끝나 `blocked` 로 남은 대화 세션(`tracker.chat_bg_ids`, 열린 권한 요청 없음)을 `done` 과 같은 15분 유예 뒤에 멈춘다(`batch.chat_waiting_ids`).

### 이슈 계보

계보(이슈 #30)는 `issue.parent_id` 사슬이다. 사슬의 시작점은 따로 저장하지 않고 사슬을 걸어 올라가 계산한다. root_id 를 이중으로 저장하지 않기 위해서다. 부모를 지우면 자식의 parent_id 는 NULL 이 된다.

목록 접기는 `collapse_chains` 가 한다. 화면에 서는 행은 미완 이슈 자체이고(미완마다 한 행, 닫힌 이슈만 접힌다 — 이슈 #20653. 닫혔는데 일이 안 끝난 처음 이슈는 `detached` 가 떼어 내 제 행이다 — #20657), 정렬 키는 root 다. 사슬 전체가 done 이면 표시 행도 root 가 된다(2026-08-17 스펙 A).

고정 이슈의 차례는 `issue.pin_rank` 칸이다(이슈 #20011). `set_pinned` 가 고정할 때 끝에 붙이고 해제할 때 지우며, 끌기 저장은 `pin_order`(같은 행에 든 고정 구성원을 찾아(`row_index`) 그들이 가진 자리 값을 새 차례로 되나눔, 목록 밖 고정·rank·updated 불변)다. `collapse_chains` 는 고정 구성원 최솟값을 `_pin_rank` 로 달고, 그리는 쪽은 `pin_key`(NULL 인 옛 고정이 앞)로 정렬한다. `_ORDER`·`_QUEUE_ORDER` 에는 넣지 않는다 — 상세는 [`console-screens.md`](console-screens.md) 「목록과 PIN」.

### 세션 이벤트

세션 이벤트(스펙 C)는 append-only 인 `session_event` 테이블에 쌓인다. 다루는 함수는 `add_event`, `events`, `notify_sessions`, `chain_has_notify` 이고, 세션별 알림 여부는 `issue_session.notify` 컬럼이 든다. 어디서 기록하고 어느 화면에 보이는지는 [`docs/sessions.md`](sessions.md) 와 [`docs/console-screens.md`](console-screens.md) 에 있다.

### 발사 원장 `bg_launch`

`bg_launch` 표(2026-08-24)는 관제소가 띄운 bg 세션 id 를 적는 원장이고, 15분 자동 정리 범위의 정본이다. 이 표에 쓰는 자는 `dispatch.run_claude` 하나뿐이다. 발사 경로마다 기록을 심으면, 빠뜨린 경로의 세션이 조용히 안 닫힌다.

### owner 축

owner 축(이슈 #200)의 값 도메인은 `''`, `me`, `claude` 셋이다.

- 사람 화면은 `owner='claude'` 를 제외한다(옛 `triage`·`backlog_count` 는 오늘 화면과 함께 걷었다).
- 위임 큐는 `claude_queue`(open)와 `claude_active_count`(doing, hold)가 대신 센다.
- `owner_hint` 는 확정과 별개인 분류 제안 칸이다. 이 칸에 쓰는 경로는 `set_owner_hint` 하나뿐이다. 확정값(`owner`)은 사람이 상세 화면이나 빠른등록에서 누른다.

## 이어 생긴 이슈와 일(`workspan.py`)

`issue.from_id` 는 세션이 곁에서 만든 이슈를 그 세션이 하던 이슈(처음 쪽)에 잇는 이 PC 칸이다. 팀 서버와 주고받지 않고(`SHARED_ISSUE_FIELDS` 밖), 지우거나 팀으로 올리거나 팀을 떠날 때 함께 정리된다. 새로 만들 때는 `tracker._resolve_from` 이 채우고, 이 규칙이 없던 때의 옛 행은 `workspan.py backfill` 이 같은 규칙으로 한 번 채운다.

`python3 workspan.py backfill` 은 채울 수와 앞 20쌍만 찍고 쓰지 않는다. `--apply` 를 주면 한 트랜잭션으로 쓰고 쓴 수를 찍는다. 이미 칸이 찬 행은 건드리지 않아 다시 돌려도 0 건이다. 대상은 출처가 `dispose` 이거나 `cli`·`issue-new` 이고 `src_session` 앞 8자가 `issue_session.bg_id` 앞 8자와 맞는 행이다. 세션 집합은 모든 origin 으로 모으고, 여럿이면 `launch` 만 다시 봐 하나일 때만 잇는다. 부모 칸이 있는 행, 처음 쪽이 허브·조각(`idea`)·없는 이슈인 행, 처음 쪽이 더 늦게 생긴 행은 뺀다. 처음 쪽이 팀으로 올려 봉한 옛 번호(대응표 `migrate_map` 의 `seal`)면 새 번호로 바꿔 잇고(`tracker.forward_sealed`, 새로 만들 때 규칙도 같다), 앞섬 비교는 바꾸기 전 옛 행의 `created` 로 한다. `--apply` 가 찍는 쓴 수는 실제로 바뀐 행 수다.

되돌리기는 한 줄이다. 명령도 끝에 이 줄을 안내로 찍는다.

```sql
UPDATE issue SET from_id=NULL WHERE from_id IS NOT NULL
```

### 일 판정과 알림(판 B)

일(work)은 처음 이슈 하나와 거기서 이어진 이슈 전부다. 처음 이슈는 부모 칸과 `from_id` 를 따라 올라간 꼭대기(`_climb`)이고, 허브에서 멈춘다. 허브는 일의 구성원이 되지 않는다. 섞인 순환이면 그 순환 안 가장 작은 번호가 처음 이슈다(어느 구성원에서 올라가도 같은 처음 이슈가 나와야 한다).

- **막는 것과 남겨 둔 것.** 처음 이슈, 부모 칸 구성원, 세션을 한 번이라도 띄운 이어 생긴 이슈와 그 부모 칸 자식이 막는 것이다. 안 띄운 이어 생긴 이슈와 그 아래 전부는 남겨 둔 것이라 일의 끝을 막지 않는다.
- **끝과 다시 열림.** 일 끝은 막는 것이 모두 닫혔을 때 그 가운데 가장 늦은 닫힘이고, 닫힌 때는 닫힌 뒤 띄운 세션이 있으면 그 시각으로 늦춘다(`closed_at`). 저장하지 않고 부를 때마다 계산한다. 다시 열림은 `from` 막는 것이 닫힌 뒤에 새로 막기 시작한 경우만이다 — 부모 칸 후속은 닫으며 넘긴 것이라 다시 열림이 아니다.
- **두 갈래 계산.** `work_of` 는 이슈 하나의 일을 걷고, `index` 는 모든 이슈의 요약을 질의 두 번으로 낸다. 둘은 같은 순수 함수(`_climb`·`_kids`·`_walk`)를 부른다. 요약은 평범한 dict 다 — 목록 행이 화면 캐시(JSON)를 오가며 NamedTuple 이 list 가 되는 사고가 있었다(이슈 #20209). 이슈가 하나뿐인 일은 요약에 넣지 않는다.
- **`chain_state.build(work=True)`** 가 키 `work` 를 더한다(이슈 상세와 `GET /api/issues/<N>/chain` 만 — `bin/chain` 이 부른다). 기존 키 `members`·`open`·`root`·`done` 은 뜻이 그대로라 `bin/chain`·사슬 보기·자동 발사가 안 바뀐다. 일 계산이 터지면 `work` 가 실패 표지 `{"error": …}` 가 되고 사슬 줄은 그대로 나온다.
- **`work_done` 알림.** 사람이 청한 일(`is_target` — 처음 이슈가 화면·메일·동기화로 만들어졌거나 허브 창의 세션이 만든 것, 구성원 둘 이상)의 마지막 막는 것이 닫히면 한 번 보낸다. 닫기 처리기는 닫은 이슈가 막는 것일 때만 보내고, 감시 tick 이 5분마다 부르는 `sweep` 이 처리기 밖의 닫기 길(동기화·화면 상태 바꾸기 등)을 잡는다. `sweep` 은 끝이 창(30분)보다 오랜 일을 건너뛴다. 같은 일을 두 번 알리지 않는 열쇠는 다시 열림 세대다(`work_done:{처음 이슈}:{다시 열린 때, 없으면 일 시작}`) — 닫힌 뒤 붙는 머지 빨강 수리 세션이 끝을 옮겨도 두 번 울리지 않게 하려고 끝 시각으로 걸지 않는다.
- **사슬 완주와 결과 리포트 알림.** 「일이 끝나면 따로 알린다」 약속(사슬 완주 제목 고침·`pending_line`)은 `is_target` 인 일에만 붙는다. 대상이 아닌 일에 약속을 달면 알림이 끝내 안 온다. 결과 리포트(`report_done`) 알림의 「일 아직」 줄은 처음 이슈의 리포트에만 붙는다.
- **알림 종류.** `work_done` 은 `notify.KINDS` 에만 있는 **요구**이고 `NOTICE_KINDS` 에는 없다. 통지로 넣으면 기본 설정(`phone_notice=hold`)에서 폰에 안 가고 알림 배지에도 안 남는데, 이 알림은 폰을 울리고 배지에도 서야 한다(승인 20134.7 답 3). 그래서 알림 화면 이름표(`notifications.KIND_LABEL` 「일 끝남」)·리포트 묶음·중요도 표와 `next_action.NOTIFICATION_KIND` 에는 넣었다.

### 화면 글(판 C)

닫힌 처음 이슈를 끝난 일로 읽게 하지 않는 규칙(시안 판단 44)을 화면 쪽이 모두 같은 글로 따르도록, 낱말과 문장은 이 모듈의 함수 하나가 짓고 화면은 부르기만 한다.

- `pill_word(work, 이슈 번호)` 는 닫혔는데 일이 안 끝난 처음 이슈면 「닫힘 · 일 아직」, 아니면 None 이다(부르는 쪽이 지금 낱말을 쓴다). `pending_word(conn, 이슈 번호)` 는 한 건만 보는 읽기 전용 자리(검색 창·번호 이동)용으로 처음 이슈가 아니면 일을 계산하지 않고 위로 올라가기만 하며, 일 층이 터져도 None 이다. `pending_ids(works)` 는 일 색인에서 같은 판정의 번호 묶음을 낸다(목록 칩, 이슈 #20270).
- `head_work` 가 상세 머리 둘째 줄(열린 이슈만)의 일 상태를, `span_lines` 가 계보 카드·시트 맨 위 세 줄을 짓는다. `list_frag`·`list_title` 이 목록 꼬리 글 조각과 칸 `title`, `filter_head`·`filter_line` 이 거르기 칸 아래 한 줄, `preview_meta` 가 검색 미리보기 메타 줄이다. 번호 이어 붙이는 글 `blockers_more` 는 `bin/chain` 이 tracker 를 싣지 않으려고 `chain_words` 에 있다.
- 거르기 칸의 처음 번호 맞춤은 `tracker.filter_match(first=)`·`_filter_sql(conn)` 이 `members_of_first` 로 그 일의 구성원을 찾는다. 서버 SQL 과 `web/filterbox.js`·`web/issuefind.js` 의 화면 거르기가 같은 규칙이어야 한다 — 바꾸면 세 곳을 함께 본다.
- 화면 쪽 읽는 자리는 `issues`(상세 머리·계보 카드·시트 재료 `_work_span`), `flow`·`flow_view`(목록 조각·「일 아직」 행·거르기 줄·시트), `made_view`(만든 순 행), `search`·`searchpreview`·`jump`·`namesrc`(검색 창·번호 이동·이름 색인), `diagnose`(진단 띠), `chain_cli`(`bin/chain` 일 줄), `requirement`·`req_card`·`projects`(요건 카드·프로젝트 이슈 카드)다. 화면별 설명은 `docs/console-screens.md` 「일」 절이다.
- **새로 닫힘 낱말을 그리는 화면을 만들면** 시안 판단 50 의 대조를 다시 돈다 — `grep -rn 'STATE_LABEL\|_pill_for\|"끝남"\|chain_done\|state_word' --include=*.py .` 로 걸리는 자리가 닫힌 처음 이슈를 「완료」·「끝남」으로 말하는지 본다. 첫 대조의 결과는 `docs/console-screens.md` 「대조」 절에 있다.


## `issues.py`

`issues.py` 는 `/issues` 목록과 상세 화면을 그리고 폼을 처리한다. 발사 전 검사, 발사 뒤 상태 전이, 순서 끌기 저장, 판 밖 발사를 손볼 때 이 절을 읽는다.

### 상류 지침, 결정 승계, 프리플라이트 (이슈 #107)

이슈 #107 이 네 가지를 더했다.

1. 발사 프롬프트의 상류 지침 절(`_upstream_block`). 부모 사슬에서 아직 답이 없는 `[결정 필요]` 와 `처리방향` 만 싣는다. 길이 상한은 `PROMPT_UPSTREAM_MAX` 다.
2. close API 의 결정 승계 게이트. 미응답 결정이 있으면 열린 후속 이슈로 이월하고, 이월할 곳이 없으면 409 를 낸다. 탈출구는 `drop_decisions` 다.
3. `[결정 필요]` 로그가 생기면 폰 알림을 보낸다.
4. 발사 전 프리플라이트 인터스티셜(`_preflight_page`). 도달성 검사가 실패하거나 이정표·합격선이 둘 다 없으면 이 화면이 끼어든다. `pf_force=1` 로 통과한다. 이정표를 만드는 once 세션은 설정 `once.plan_model`(공장값 fable)과 `once.plan_effort` 로 뜨고, 이정표는 이슈 본문의 마커 구획에 적는다.

### 순서 끌기 저장 (`/issues/reorder`)

일정 화면의 순서 끌기(`web/reorder.js`)만 이 주소를 쓴다. 받는 것은 `ids`(rank 순서)뿐이고, 걷은 상태별 목록이 보내던
`to`·`sid`·`confirm`·`pin` 은 아무것도 쓰지 않고 400 이다(이슈 #20619). 상태·고정 바꾸기는 목록 행의 ⋯ 와 상세가 한다.

### 끝난 세션과 산 세션 거절 (이슈 #106, #841)

이슈 #106 이후 끝난 세션엔 종료 버튼을 그리지 않는다. 판정은 뱃지와 같은 자리에서 한다. agents 목록에 없거나 `done` 이면 끝난 것으로 보고, 조회가 실패했거나 모르는 상태면 버튼을 유지한다.

옛 프리플라이트의 「이미 도는 세션」 경고 절은 이슈 #841 에서 산 세션 거절 화면(`_guard_page`)이 됐다. 판정은 `sessguard.check_start` 가 CLI 레지스트리와 `/proc` 을 보고 하며, 조회가 실패하면 거절한다. 화면의 단추는 「그 세션에 말 걸기」이고, 산 세션이 모두 쉬는 중일 때만 「멈추고 다시 띄우기」가 더해진다. `pf_force` 는 프리플라이트만 건너뛰고 이 거절은 지나가지 못한다. 화면은 [`console-screens.md`](console-screens.md), 가드는 [`coordinator.md`](coordinator.md) 5절에 있다.

옛 `live_sessions_of` 와 `_launch_agents()` 는 큐 발사와 판 밖 발사의 동시 상한을 셀 때만 남았다. 산 세션은 상태가 working·blocked 이고 `pid` 가 있는 행이다(`_agent_live`) — `claude agents` 가 막힌 채 끝난 세션을 `pid` 없이 `blocked` 로 주기 때문이다(이슈 #20150). 이슈 목록의 세션 표식도 같은 판정이다. `_launch_agents()` 는 콘솔의 8초 캐시를 쓰지 않고 새로 묻되, 실패하면 None 을 돌려준다. 실패를 다루는 쪽은 상한마다 다르다. 승인 대기열의 상한은 fail-closed 라서 세션 수를 모르면 띄우지 않는다(이슈 #914). 판 밖 발사의 상한(`spawn_cap`)만 fail-open 이다.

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

- 맡길 거리의 「바로 맡길 수 있음」 묶음. 담당이 `claude` 인 위임 큐 행이 맨 앞에 선다.
- 상세 화면의 제안 카드. `owner_hint` 만 있고 `owner` 가 정해지지 않았을 때만 나오며, 확정 버튼이 두 개 있다(제안이 「안 함」이면 「안 하고 닫기」 하나다).
- 새 이슈 창의 「클로드에게 맡기고 담기」


### 바로 띄우기 `issue-new --now` (이슈 #768·#20432)

`POST /issues/<id>/spawn`(`handle_spawn_api`)은 이슈를 등록하자마자 띄우는 길이다. 세션이 판 밖에서 찾은 일과, 조수가 사람에게 부탁받은 작은 일이 이 길로 뜬다. 둘은 표식과 발사 값, 기록 머리가 갈리고(아래 「누가 바랐나로 갈린다」) 게이트는 같다. `bin/issue-new --now` 가 등록 직후 이 주소를 부른다. 게이트는 아래 차례로 선다.

1. 대상 검사. 이슈가 open 이고 크기가 S 이며, 세션이 없고, 담당(owner)이 없고, 등록 세션이 호출 세션과 같아야 한다. 하나라도 어긋나면 409 이고 아무것도 바꾸지 않는다. 호출 세션이 비어 있으면(사람 터미널) `issue-new` CLI 가 등록한 이슈만 통과한다. 다른 경로로 만든 이슈까지 열어 두면, 등록 세션과 호출 세션이 우연히 둘 다 빈 값이라 같아지는 것만으로 통과하기 때문이다.
2. 재귀 금지. 호출 세션이 붙은 이슈 가운데 `판밖발사` 나 `요청발사` 표식이 달린 것이 있으면 등록만 한다.
3. 동시 상한(`launch.spawn_cap`). 바로 띄운 세션(두 표식 모두) 가운데 살아 있는 것을 센다. 사람이 바란 일도 함께 센다. 누가 바랐나가 아니라 기계에 동시에 도는 세션 수를 막는 상한이기 때문이다. 조회 실패는 fail-open 이다. 상한을 넘으면 제 표식과 `wait:slot` 을 달아 자리를 기다린다.
4. 발사(`_spawn_fire`). 부모 세션 값을 물려받지 않고 설정 값(`_spawn_opts` 와 회차 성격)으로 `_auto_launch` 를 부른다. `auto_next=False`(박제값일 뿐 — 이 세션이 넘기면 다음 세션은 뜬다, 이슈 #1481), `skip_perms_override=True` 이고 owner 는 건드리지 않는다.

#### 누가 바랐나로 갈린다 (이슈 #20432)

기준은 이슈의 `asker` 다(`tracker.asker_of`, 이슈 #20259). 판정은 `issues._is_asked(row)` 한 곳이 한다. 표식이 이미 있으면 표식이 답이라, 자리를 기다리는 동안 목록 갈래를 옮겨도 발사 값은 안 바뀐다.

| | 사람이 바란 일 | 세션이 찾은 일 |
|---|---|---|
| 예 | 조수에게 부탁한 일, 사람 글 번호(`--src-mid`)가 붙은 이슈, 사람 터미널, 어느 이슈에도 안 붙은 세션이 연 이슈(`asker_of` 5번 규칙) | 일하던 이슈에서 세션이 찾아 연 이슈 |
| 표식(태그) | `요청발사`(`tracker.ASKED_TAG`) | `판밖발사`(`tracker.SPAWN_TAG`) |
| 모델·effort·컨텍스트 상한 | `launch.model`·`launch.effort`·`launch.ctx_max` | `launch.spawn_model`·`launch.spawn_effort`·`launch.spawn_ctx_max` |
| 방향(이슈에 적힌 것이 없을 때 먼저 보는 칸) | `launch.auto_mode` | `launch.spawn_mode` |
| 회차 성격 | `ROUND_ASKED` | `ROUND_SPAWN` |
| 기록 머리 | 떴으면 `[요청으로 띄움]`, 못 떴으면 `[요청 발사 실패]`, 기다리거나 거절이면 `[요청 발사]` | `[판 밖 발사]`, 못 떴으면 `[판 밖 발사 실패]` |

두 길 모두 판에 정한 모델·effort(이슈 #1400)가 있으면 그것이 이긴다. 뜬 이슈에는 `[발사 옵션]` 한 줄이 실제로 쓴 모델·effort 와 그 값이 어느 설정에서 왔는지를 적고 컨텍스트 상한을 덧붙인다. 막이를 읽는 자리(동시 상한, 되풀이 금지, 자리 대기 재개, 요건 후보, 이슈 정리자 후보)는 `tracker.SPAWN_TAGS` 로 두 표식을 함께 읽는다. 새 자리를 만들 때 `SPAWN_TAG` 하나만 보면 사람이 바란 일이 막이에서 샌다.

결과는 두 이슈의 로그와 알림으로 남는다. 등록한 세션이 일하던 이슈는 `_spawn_origin` 이 찾아 세션이 찾은 일이면 「발견처」, 사람이 바란 일이면 「부탁받은 곳」으로 적는다. 알림은 `spawn` 종류(요구)이며 dedup 키는 `spawn-<N>` 이다. 대기로 들어간 것은 알리지 않는다. 막혀서(`launch-blocked`) 못 뜬 것은 `_auto_launch` 가 그 자리에서 이미 `launch_blocked` 알림을 한 번 보냈으므로, `spawn` 실패 알림을 겹쳐 보내지 않는다.

표식 상속은 이렇게 갈린다.

- 자식은 바로 띄운 표식(`판밖발사`·`요청발사`)도 자리 대기 표식(`wait:slot`)도 물려받지 않는다(`_strip_wait`, `handle_followup`).
- 예외는 `handle_handoff_api` 가 기계가 띄울 자식에게만 부모와 같은 표식을 물려주는 경우다(최종 리뷰 FR-M3). 기계가 띄우는 자식은 두 부류다. 대기 표식(`bin/issue-followup --wait-merge`/`--wait-push`)을 물고 batch tick 을 기다리는 자식, 그리고 그 호출 안에서 곧바로 발사되는 자식이다(`--no-launch` 가 아니면 모두). 둘 다 사람 손 없이 뜬다. 대기도 즉시 발사도 없이 등록만 되는 자식은 물려받지 않는다.
- `tracker.merge_register` 는 병합 이슈를 사람이 새로 판단할 대상으로 보고 이 표식들을 합집합에서 뺀다.
- `_mark_doing` 은 발사 경로를 가리지 않고 `wait:slot` 을 뗀다. 이 이슈가 다른 길(이슈 상세 수동 발사, 승인 대기열, 예약, 코드 코멘트 발사)로 먼저 뜨면 `handle_spawn_api` 나 `resume_on_slot` 을 거치지 않으므로, 여기서 떼지 않으면 낡은 대기 표식이 지워지지 않은 채 남는다.

`SPAWN_TAG` 정의는 `tracker` 가 갖고(`tracker.merge_register` 도 그 이름을 읽는다), `issues.SPAWN_TAG` 는 재노출이다(`ASKED_TAG`·`SPAWN_TAGS` 도 같다). 프롬프트 꼬리 `followup_block(spawned=)` 는 do 세 갈래에는 판 밖 발사 규칙을 싣고, `--now` 로 뜬 세션에는 다시 `--now` 를 쓰지 말라는 금지 줄을 싣는다.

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

int 칸의 `coerce` 는 그 키의 `choices(key)` 로 값을 잰다. 예전엔 int 칸 전부를 컨텍스트 목록 전용 `parse_ctx` 로 걸렀다. 그러면 다른 선택지를 쓰는 칸(바로 띄우기 동시 상한 `launch.spawn_cap`, 1~4)은 저장값이 무엇이든 공장값 2 로 조용히 접혔다. `launch.ctx_max` 는 선택지가 곧 `CTX_CHOICES` 라서 바꾼 뒤에도 결과가 같다.

### 값의 차례와 쓰는 길 (이슈 #20575)

칸의 값은 `resolve`·`resolve_spec` 이 잠금, 내 값, 팀 기본값, 공장값 차례로 정한다. 같은 설정 행(`team.srv.cs.<키>`·`team.own.<키>`·`team.srv.cs_api`·`team.srv.cs_head`)과 화면 쪽 규칙은 [`console-screens.md`](console-screens.md) 「팀 값」에 있다. 이 모듈에서 지킬 것은 셋이다.

- 칸을 읽는 코드는 `get`·`load`·`raw` 를, 쓰는 코드는 `put`(잠겼으면 `Locked`)·`follow_team` 을 거친다. `setting_get`·`setting_set` 으로 직접 다루면 그물(`tests/test_defaults_writers.py`)이 진다. `put` 이 내 값 표지를 함께 쓰므로, 표지 없이 쓴 행은 공장값과 같을 때 팀 기본값에 밀린다.
- 별도 프로세스라 이 모듈을 못 부르는 `claude-plugin/hooks/subagent-model.py` 가 같은 차례를 제 SQL 로 한 번 더 가진다. 차례를 바꾸면 두 곳을 함께 고치고 `tests/test_subagent_model_hook.py` 를 돌린다.
- 팀 사본의 값은 문자열만 받고 켬·끔은 `0`·`1` 만, 비밀값은 받지 않는다(`team_accepts`). 엉뚱한 글이 「끔」으로 잠기지 않게 하려는 것이다.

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
- 팀이 잠근 칸의 값을 바꿔 보내면 그 칸만 거절한다. 화면 폼은 나머지를 저장하고 `bad`·`v_<칸>` 으로 돌려보내 칸 밑에 「저장하지 않았다」를 세운다. 표식 없는 부분 POST 는 나머지를 저장하고 409 로 답하며, 바로 남기기(`_live`)는 아무것도 안 쓰고 409 다. 보낸 값이 지금 값과 같으면 거절도 쓰기도 없다(이슈 #20575).
- 알림 게이트(notify.*)는 /notifications 폼이 정본이라, 이 화면엔 그리로 가는 링크 카드만 둔다.
- 「화면 마킹」 카드(그룹 `mark`, 이슈 #20442)는 팀에 든 콘솔에만 서고 콘솔마다 보이는 칸이 다르다. 안 보이는 칸은 폼에 안 실려 저장이 그 값을 안 바꾼다. 갈래와 시험의 함정은 아래 「팀원의 화면 마킹이 담당자에게 가는 길」 절 「설정 카드」에 있다.

플러그인이 낸 칸(`reg.setting`, 판 G)은 핵심 칸 뒤에 붙는다. 그래서 google 을 켠 설치에서 「달력·동기화」 카드는 「이슈 정리」 뒤에 선다.
「달력 기본 뷰」는 판 3(#2348)에서 걷혔다 — 첫 보기는 `plan.view` 가 기억한다(일정 화면 나눔 단추, 옛 `cal.view` 는 읽기만).

화면 꼴(세 칸, 절 이동 칩, 바닥 저장 줄)은 [`console-screens.md`](console-screens.md) 「`/settings` 설정 — 바뀐 것을 보고 저장한다(이슈 #2310)」에 있다.

## `hotkeys.py`

`hotkeys.py` 는 `g` 코드 화면 이동 글자의 공장값, 검증, 저장, 읽기를 맡는다. 단축키 저장이나 검증을 손볼 때 읽는다.

이 키들은 `defaults.SPECS` 밖에 산다. 23칸을 서로 교차 검증해야 하고, 부분 POST 로 검증을 우회하는 길을 막아야 하기 때문이다. 저장은 `setting` 표의 `hk.map`(JSON)과 `hk.enabled` 에 한다. 읽기는 `ui` 프로세스 캐시에서 하고, `warm()` 이 콘솔 기동 때와 `/keys/save` 직후에 캐시를 갈아 끼운다. 저장은 엄격하게, 적재는 관대하게 한다. 화면 상세는 [`docs/console-screens.md`](console-screens.md) 의 `/keys` 절에 있다.

**고정 글자.** `ui.HOTKEY_FIXED`(지금 `r` = 보는 저장소, 이슈 #20179 판 4)는 사람이 못 바꾸는 `g` 글자다. `validate` 가 이 글자를 칸에 넣으면 오류로 막고, 적재가 저장된 값에서 만나면 미배정(`""`)으로 접고, 플러그인 화면과 바로가기가 `g` 글자를 등록할 때도 `ui` 가 이 글자를 거절한다(두 검사). `/keys` 에는 읽기만 하는 줄이 서고(`keys_page`), `?` 겹침 표에는 `keytable.py` 한 줄이 선다. 새 고정 글자를 더하면 이 셋을 함께 본다.

## `keytable.py`

`keytable.py` 는 관제소 단축키 설명의 정본이다(이슈 #2345 판단 18). 키 설명을 고치거나 새 키를 더할 때 여기만 고친다.

- 줄(`Key`)마다 글이 둘이다. `d` 는 짧은 하는 일로 `?` 겹침과 `/keys` 가 함께 쓰고, `more` 는 `/keys` 에만 서는 긴 설명이다.
  `more` 는 옛 `keys_page.FIXED` 47줄의 글을 고치지 않고 옮긴 것이고, 한 줄에 옛 줄 여럿이 모이면 「 · 」로 잇는다.
  옛 줄이 하나도 빠지지 않았는지는 `tests/test_keytable.py` 의 `OLD_FIXED` 가 잰다.
- `ROWS` 는 열 묶음(`GROUPS`) — 다섯 무리 뒤에 데스크톱 탭 창의 「칸과 묶음 — …」 다섯(이슈 #20156, 열다섯 줄 — 칸 수 키 Alt+Shift+1~3 은 이슈 #20485, `when` 은 `_DESK`, 「새」 시작 날은 `DESK_SINCE`)이 붙는다. `FOLDS` 는 「코드 화면에서만」·「검색 창 안에서만」 두 접이다.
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
- 「Shift 두 번」은 다른 글쇠와 함께 마우스 누름(`pointerdown`)도 본다. Shift 를 누른 채 누른 것은 수정키로 쓴 것이라 세지 않는다(이슈 #20744).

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

**뿌리 갈기 `F.regrow(sel, forced)`**(이슈 #20200 판 1)는 같은 주소를 받아 뿌리 하나만 갈아 끼운다 — 화면 hook 이 없고 `[data-fresh-root]` 가 있으면 fresh.js 가 reload 대신 부르고(결정 목록), 머지 큐는 제 hook(`web/mq.js`)에서 `.mq-col` 로 부른다. 고칠 때 지킬 것 셋: ① 실패 경고 `.fresh-stale` 은 뿌리 **안의 맨 앞 자식**이다(뿌리 앞 형제면 머지 큐 `.mq-grid` 두 칸 격자에서 칸 하나를 먹는다), 하나만 서고 다음 성공이 뿌리째 걷는다. ② 사람이 누른 받기(`forced` — 「새 변경 있음」 줄·「다시 받기」)는 바쁨을 넘어 간다. 머지 큐는 보내는 중(`pendN`)만 기다려 보내기가 끝난 뒤 받는다. ③ `forced` 받기가 200 아닌 답이나 뿌리 없는 문서를 받으면 다시 싣는다(로그인 화면으로 간 302 등), 받기 자체가 끊기면 forced 여도 경고다. 화면 규칙은 [`console-screens.md`](console-screens.md) 「신선도 규칙」의 「뿌리 갈기」, 시험은 `tests/test_fresh_js.py`·`tests/test_mq_js.py`, 라이브 합격은 `tests/live/back-nav.mjs --strict` 다.

## 한 창 여러 칸 (`desk.py`·`web/desk.js`·`web/slot.js`·`web/deskboot.js`)

데스크톱 창의 셸과 칸을 이루는 파일들이다(이슈 #20088). 켜지는 조건과 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「데스크톱 한 창 여러 칸」에 있다. 이 절은 파일을 고칠 때 읽는다.

| 파일 | 싣는 문서 | 맡는 것 |
|---|---|---|
| `desk.py` | 없음(서버) | 셸·부트를 낼지의 판정과 셸 문서 |
| `web/deskboot.js` | 주소에 `desk=1` 이 없는 데스크톱 요청의 지금 화면 | 설정과 상관없이 실린다. 고운 포인터에 폭 768 이상이면 쿠키 없이 `desk=1` 주소로 갈아타기 |
| `web/deskset.js` | 설정 화면 「데스크톱 창」 카드(인라인) | 고른 값을 바로 남기고 그 창을 바꾸기, 「지금 이 창」 줄 |
| `web/desk.js` | 셸 | 칸 줄과 탭의 알약, 묶음 상자·번호 칩·넘침, 누름과 열기 규칙, 칸 이동과 뒤로 더미, 묶음과 지금 칸, 붙이기·떼기·칸 수·빈 칸 고르기, 탭 메뉴와 옮김 알림, 셸 키(묶음 키), 뒤 칸 가림, 긴 대기, 쉬게 하기, 안내 줄, 빠른 액션을 앞 칸으로 넘기기. 설정 「한 화면씩」의 칸 하나 꼴(`SOLO`)도 이 파일의 갈래다 |
| `web/statusbar.js`·`web/statusbar.css` | 셸 | 맨 아래 상태 표시줄(「상태 표시줄」 절) |
| `web/slot.js` | 칸 | 셸에 자기를 알리기, 폼에 `wdslot=1` 잇기, 보이는 동안만 다시 싣기. 칸 하나 꼴이면 창 폭 표지 셋을 달고 메뉴 단추의 누름을 셸의 서랍으로 넘기기 |
| `web/layerkeys.js` | 칸 하나 꼴 셸(`ui.RAILKEYS_JS_URL`)과 모든 화면(셸 번들) | 빠른 액션과 서랍의 Esc, 서랍 안 Tab 가두기 |
| `web/desk.css` | 셸과 칸 | 셸 배치와 칸 문서(`body.slot`)의 꼴 |

- **`web/desk.js` 는 두 부분이다.** 앞은 DOM 없는 판정(`wdDesk.pure`)이고 `tests/test_desk_js.py` 가 node 로 잰다. 뒤는 DOM 연결이고 `tests/live/desk.mjs` 가 사본 콘솔과 실제 Chrome 으로 잰다. 두 부분이 한 함수 안에 있어서 같은 이름의 함수를 두면 뒤엣것이 앞엣것을 덮는다.
- **열쇠 규칙이 두 곳에 있다.** `desk.screen_key`(서버)와 `keyOf`(셸)는 같은 주소에 같은 열쇠를 내야 한다. 다른 것은 서버가 None 을 내는 주소뿐이다. 셸은 그런 주소도 칸 안에서 다루므로 첫 경로 마디를 열쇠로 쓴다.
- **뒤 대화 칸의 신호는 `D.turns(지도)` 로 들어오고 `turnWhy` 가 가른다**(이슈 #20156 판 2). `web/statusbar.js` 가 답에서 `turns` 가 객체일 때만 부른다. 셸은 대화 칸(`/issues/<번호>/talk` — 조수 대화 `/secretary/<번호>` 칸은 빼고, `talkNo`)이 안 보이게 되는 순간(`arrange`) 마지막 지도의 그 이슈 값을 `t.mark` 에 적는다. 지도에 없는 이슈는 끝난 것(`END`)으로 적는다. 뒤에 있는 동안 지도가 올 때마다 `turnStep(표지, 지금 값)` 를 부른다 — 표지가 없으면(셸 문서가 새로 읽혀 `arrange` 가 「떠나는 순간」을 못 봤거나 뒤에서 연 칸, 지도를 아직 못 받은 채 떠난 칸) 그 지도 값을 표지로 적기만 하고 알약은 안 세운다. 표지가 있으면 `turnWhy(표지, 지금 값)` 다. 차례는 새 회차(`sid` 바뀜), 끝남, 멈춤, 새 줄이고, 이미 끝났거나 멈춘 채면 그 낱말은 다시 안 쓴다. 까닭이 서면 `t.news` 와 `t.why` 를 세우고 탭 `title`·`aria-label` 끝에 「 — 뒤에 있는 동안 …」 을 붙인다. 알약은 `stateOf` 의 「새 변경」 그대로다. 대화 칸이 보이게 되면 `mark`·`why`·`news` 를 지워 「다시 받기」 줄 `.pb` 가 서지 않는다. 새 요청은 없다. 시험은 `tests/test_desk_js.py::test_turn_why_table`·`test_turn_step_takes_a_baseline_when_nothing_is_marked` 와 하네스 단계 55(새로 읽은 뒤 기준값 포함)다.
- **칸 하나 꼴의 갈래는 `SOLO` 하나로만 가른다**(이슈 #20445 판 2). 누름·기록·뜨기는 `desk.js` 끝의 「칸 하나 꼴」 절에 `solo` 로 시작하는 함수로 모여 있고, 앞쪽 공용 함수는 그 절을 부르거나 일찍 돌아선다. 순수 판정은 `soloStep`·`soloAct`·`soloRest`·`soloDepth` 이고 `tests/test_desk_solo_js.py` 가 잰다. 「탭으로」를 고칠 때는 `tests/live/desk.mjs`, 칸 하나 꼴을 고칠 때는 `tests/live/solo.mjs` 를 돌린다. 공용 함수를 고치면 둘 다 돌린다. 화면의 동작은 [`console-screens.md`](console-screens.md) 「한 화면씩의 셸」에 있다.
- **`slot.js` 가 없는 문서도 칸에 선다.** 안내서 html 은 문서 CSP 가 바깥 스크립트를 막는다. 셸이 iframe 의 `load` 때 같은 손잡이를 단다.
- **앞 칸을 바꾸는 길은 `show` 하나, 사람이 누른 이동이 지나는 길은 `wdDesk.open` 하나다.** 그 칸 안에 머무는 것이 정해진 이동(뒤로, GET 폼, 제출 뒤 착지, 지금 칸이 아닌 칸이 스스로 옮기는 것)은 `go` 로 바로 간다. 안내 줄을 걷는 것, 뒤 칸을 가리는 것, 위층 주소를 맞추는 것이 모두 `show` 에 달려 있다. 앞 칸을 바꾸는 새 길을 내면 이 일들이 빠진다. 칸을 닫을 때만 `close` 가 `show` 의 뒷부분(`stand`)을 바로 부른다.
- **묶음은 탭 차례 위의 `G` 다(이슈 #20156, 설계 `specs/2026-12-09-desk-groups-20156-design.md` 3절).** 탭 차례 `tabs` 는 그대로 하나이고, `G = [{id, ids, away, cur}]` 가 그것을 탭 차례대로 나눈다. `ids` 가 하나면 낱탭, 2~3이면 묶음이고, `cur` 는 그 묶음의 마지막 지금 칸, `away` 는 칸 수를 내려 물러난 낱탭(빈 칸 목록 맨 위)이다. 불변식은 「`G` 의 `ids` 를 이으면 `tabs` 의 id 차례」다 — `G` 를 바꾸는 판정(`gMove`·`gDetach`·`gAttach`·`gShrink`·`gDrop`)은 `G` 차례만 바꾸고, 부르는 쪽이 `gCommit` 으로 `tabs` 를 그 차례로 다시 세운 뒤 `arrange` 를 부른다. 묶음 번호는 저장하지 않고 `gNum` 이 늘 2~3칸 묶음만 센다. 새 낱탭 묶음 id 는 `'g'+탭 id`(겹치면 `-n`, `gSoloIn`)이고 붙이기는 받는 묶음 id 를 유지한다.
- **판정 함수는 `g` 로 시작한다.** `gTidy`(기록 바로잡기)·`gAt`·`gNum`·`gStep`(Ctrl+PageDown)·`gNth`(Alt+n)·`gShown`(좁을 때 보이는 칸)·`gCands`(빈 칸 목록 차례)·`gOpenAt`(새 탭 자리)·`gMove`(한 자리 옮기기, 결과 다섯 갈래)·`gDetach`·`gAttach`·`gShrink`·`gDrop`·`gFromOld`(판 1 기록 읽기), 그리고 바뀐 `decide`(열기, 같은 번호 먼저)·`pickRest`(본 때 먼저)가 `wdDesk.pure` 에 있고 `tests/test_desk_js.py` 가 표 시험으로 잰다. 판 2 의 `settle`·`bring`·`drop`·`tidy` 는 걷었다.
- **배치 `L` 은 지금 묶음에서 끌어낸 값이다.** `arrange` 가 `G` 와 창 폭에서 `L={want, vis, away}` 를 짓는다(`want` 는 빈 칸까지 센 칸 수, `vis` 는 `gShown`). 그래서 `isv`·`seat`·`front()`·`plates`·`cover`·`feed`·`dialogOn` 처럼 `L.vis` 를 보는 자리는 고치지 않고 「지금 묶음의 보이는 칸」을 본다. `arrange` 는 보임이 달라진 칸에만 가림을 알리고 쉬던 칸을 깨우며, 「보이던 칸 − 이제 보이는 칸」에 같은 본 때(`saw`)를 적는다. 「보이는가」는 `isv`, 「지금 묶음이 2칸 이상인가」는 `many`, 「창에 2~3칸 묶음이 하나라도 있나」(레일 접힘·탭 줄 화살표)는 `anyMulti` 로 묻는다. 보이는지를 `frontId` 로 가르면 옆 칸이 뒤 칸 취급을 받아 갱신이 멈춘다.
- **빈 칸은 `pickAt` 하나로만 산다.** `pickAt = {g, at, left, prev}` 이고 `tabs`·`G` 에 들지 않는다. 서 있는 동안 `frontId` 는 자리 표지 `'~pick'` 이고 `L.vis` 가 그 자리를 들어 폭 셈과 테두리에 든다. 그림용 목록 `GV` 만 그 자리를 넣은 `G` 다(탭 줄·Alt+n·메뉴가 본다). `tabById(frontId)` 가 null 인 동안 지금 칸에 기대는 동작은 아무것도 안 한다. 고르면 `pickCommit` 이 `gAttach` 한 걸음을 하고, 스크립트 손잡이 `wdDesk.count(n)` 도 같은 함수로 목록 첫 항목을 붙인다(지금 칸은 그대로). `save` 는 `front` 에 `pickAt.prev` 를 적는다. `wdDesk.layout()` 은 지금 묶음 몫 `{want, vis, away, front}` 에 `groups`·`pick` 을 더해 내고, `vis`·`groups[].ids` 에서 `'~pick'` 을 뺀다(사외 길 하네스 `tests/live/relay-desk.mjs` 가 이 약속에 기댄다).
- **기억은 판 번호 2 다.** `save` 가 `{v:2, front, groups:[{ids, away, cur}], tabs}` 를 적고(본 때·묶음 id·빈 칸은 안 적는다), `load` 는 판 1 기록도 받아 `gFromOld` 로 지금 칸이 든 묶음 하나로 읽는다. 판 번호만 올리면 배포 뒤 셸이 스스로 새로 읽을 때 모든 창의 칸이 사라진다.
- **셸 키는 두 자리에서 받는다.** 셸 문서는 `shellKeys` 의 keydown(capture), 칸 문서는 `hook` 이 그 창에 다는 keydown(capture)이고 둘 다 `groupKey` 하나로 간다. `hook` 은 `D.bar.hook(w)` 를 먼저 부른다 — 상태 표시줄의 capture 손잡이가 열린 판의 Esc 를 먼저 받아야 해서 셸 손잡이를 그 앞에 달지 않는다. 덮개 판정은 `blocked()`(확인 창·탭 메뉴 `menuEl`·상태 표시줄 판·보이는 칸의 `dialogOn`) 하나다. 묶음 키는 `_hk` 로 거르지 않는다(단축키를 끈 사람에게도 먹는다 — 설계 10절 답 (가)). 키 쓴 날은 `used(<낱말>)` 이 지금 칸 문서의 `_keyActs.used` 를 부르고, 없으면 건너뛴다. 탭 줄 키는 포커스가 `#desk-strip [role=tab]` 에 있을 때만 쓴다.
- **`hook` 이 칸 문서의 `<html>` 에 `data-wd-pane` 을 단다.** `?` 의 「칸과 묶음」 열다섯 줄은 `when` 이 이 속성(`keytable._DESK = "html[data-wd-pane]"`)이라 셸이 받은 칸에만 선다. 셸 없이 연 칸 주소·폰·한 화면씩으로 연 창에는 없다. 속성 이름에 `data-desk` 를 쓰지 않는다 — 폰 바이트 시험(`tests/test_desk.py::test_phone_and_relay_bytes_unchanged`)의 표지다.
- **탭 메뉴는 셸 문서의 덮개 `#desk-menu` 하나다(`openMenu`·`menuItems`).** 칸 문서 안에서는 열지 않는다. 열린 동안 `menuEl` 이 차 있어 `blocked()` 와 `shellKeys` 가 셸 키를 안 쓴다. 옮김 알림은 `note`(`.dnote`, `pointer-events:none`)이고 같은 글을 셸의 `role="status"` 에 읽힌다.
- **iframe 은 옮겨 붙이지 않는다.** 옮겨 붙이면 화면이 다시 실린다. 자리는 `left`·`width` 만 바꾸고(`seat`), 지금 칸 테두리(`.pc`)와 칸 사이 선(`.pd`)은 누름을 막지 않는 덮개다. 칸에 딸린 줄(`.pb`)과 판(`.pf`)은 `plates` 가 보이는 칸마다 짓는다.
- **사람이 옮긴 포커스와 화면이 잡은 포커스를 가른다.** 누름은 `pointerdown` 으로 안다. Tab 은 누른 지 300ms 안이고 그 Tab 이 지금 칸이나 셸 안에서 포커스를 옮기지 않았을 때만 사람의 것이다(`tabAt`). 나머지는 `giveBack` 이 돌려놓는다. 다른 문서가 포커스를 가져가면 Chrome 이 앞 문서의 포커스 원소를 풀기 때문에 칸마다 마지막 원소(`spot`)를 들고 있다. 칸 안의 iframe 을 누른 것은 칸 문서에 사건이 안 와서 포커스로 짐작한다. 마지막으로 만진 것이 자판이면 그 화면이 스스로 잡은 것으로 본다.
- **레일 접기 손잡이는 `window._navfold` 로도 열려 있다.** 접힌 레일의 「도구 모두」(`web/team_menu.js`)가 이것을 부른다. 없으면 그 스크립트가 `wd.navfold` 를 직접 지워 나란히의 접힘과 어긋난다.
- **셸이 떠나는 길은 둘이다.** 관제소가 새로 올라왔을 때의 새로 읽기와 이 기기에서 끄기이고, 둘 다 `sweep` 이 기다릴 것을 잰다. 떠나기 전에 지킬 것이 늘면 `pending` 이나 `writing` 에 더한다.
- **`D.under(window)` 는 칸 문서가 제 바로 아래 단계의 앱 경로를 묻는 길이다.** 지금 묻는 곳은 이슈 둘레(`web/around.js` 의 `trail.under`)다. 그 쪽은
  새로 실리면(F5, 이슈에 갔다 옴) 자기가 쌓은 칸의 깊이를 0 으로 알지만 탭 창의 셸은 앞 가운데를 기억한다. 셸 답이 앞 가운데와 같으면 `history.back()` 으로
  가고, 아니면 지금 칸을 고쳐 적으며 연다. 「한 화면씩」은 칸 창의 기록이 진짜라 빈 글을 답한다.

## 단계 지도 (`stages.py`)

- **경로만 본다.** 질의·조각은 안 본다 — `/issues?view=made` 는 `/issues` 다. 결정 조각(`#dec`·`#d<번호>`)의 부모는 판 1 의 `web/stageback.js` 가 정한다(작업 2).
- **차례(첫 맞는 줄)**: 칸 밖(`relayproto.isolated_prefix` 가 잡는 넷과 `/offsite/`)은 단계 0 → `/`·메뉴 경로는 단계 1 → `/issues/<n>`·`/issues/<n>/talk` 는 2 → 그 밖의 `/issues/<n>/…` 는 3(리포트 `report`·첨부 `file`·나머지 `issue-doc`) → 고정 표(`/merge/<n>/gate`·`/secretary/<n>`·`/assist/chat`·`/ai/s/<id>`·`/docs/…`·`/code/…`·`/projects/<n>`·`/search`·`/river`·`/skyline`) → 메뉴 경로의 가장 긴 접두(2, `menu-child`) → 나머지는 2·부모 `/issues`·`other`. 빈 판정이 없다.
- **이름**: `parent_label` 이 뒤로 단추 이름이다(부모가 이슈면 `#<n> 정보`, 아니면 메뉴 이름). `name` 은 이 화면의 짧은 이름이고 비면 `ui.page()` 가 화면 제목을 쓴다.
- **칸 밖 문서는 속성을 안 싣는다.** 뒤로 단추는 `chrome and not slot` 인 단계 2 이상 문서에만 서고, 폰 판정(`@media (max-width:1179px) and (pointer:coarse)`) 밖에서는 CSS 가 숨긴다. 단추 행은 `ui.PHONE_TOP["*"]` 에 있다.
- **누름은 `web/stageback.js` 의 `go` 하나다.** 실릴 때 정한 들어온 곳(`S.ref` — 같은 출처 앞 화면)이 있으면 `history.back()` 이고, 바로 들어왔으면 링크로 `location.replace` 다 — 알림으로 설치 앱에 바로 들어온 창에서 `history.back()` 은 앱을 닫는다. 대화 면 「‹」(`a.tk-back[data-stage-back]`)도 같은 `go` 를 부르고 꼴(아이콘만)은 그대로다. 이름 표(sessionStorage `wd.stage.names`) 열쇠와 `data-parent` 는 접두 없는 주소, 링크 `href` 만 접두를 단다.

- **폰 단계 껍데기(판 2) 노하우.** 화면 쪽 규칙은 [`console-screens.md`](console-screens.md) 「폰 단계 껍데기」, 여기는 고칠 때 밟는 자리다.
  - 칸 기록(`web/stage.js` `mk`)의 이력 몫은 `marks`({g 무리, q 차례})다 — 칸 창의 `navigation.currentEntry.index` 로 센다. 걷은 칸·쉬는 칸의
    몫은 `bury` 가 `lost` 로 옮기고, `sync` 가 순수 `rewind` 로 go 수를 센다. 그 go 가 되감은 산 칸은 `want` 로 다시 싣고(`repass`), 같은
    문서 칸의 되감기는 `cutSettles` 가 끝낸다. 판 2 초안의 `extra`·「빚」은 이 꼴로 바뀌었다. 다시 싣기가 다른 문서로 가면 떠나는 문서에
    `__wdStageLeaving` 을 달아 그 문서의 늦은 load(`loadedFrame`)가 막대·시계·스크롤 자리·첫 그림 재기를 덮지 않는다(새 문서 몫).
  - 첫 그림을 기다리는 재는 줄(`e.meter`)은 누름부터 `T.lost` 안에만 쓴다(`P.meterLive`) — 끝내 첫 그림을 안 알리는 문서 뒤에 선 다른 문서가
    옛 누름 시각으로 줄을 내지 않게. 위층 go 맞추기(`P.trail`)의 바란 번호 `want` 는 위층이 거기 닿을 때 비운다.
  - 누름(`tapped`)이 이력 칸을 채우는 것은 맨 칸에 겹침(시트·검색 창)이 없을 때만이다 — 겹침 칸 위에 껍데기 칸이 놓이면 OS 뒤로가 겹침보다
    그 칸을 먼저 걷는다(작업 9 라이브 장면 `sheet`: 행 길게 누름의 시트가 선 뒤 click 이 온다).
    칸 문서가 `pointerup`·`keydown` 안에서 스스로 칸을 쌓을 때는 그 직전에도 `tapped` 를 불러 껍데기의 칸을 밑에 놓는다(`pressIn`·`navigate`,
    이슈 #20806) — click 을 기다리면 화면의 칸 위에 놓여, 주소로 바로 연 「이슈 둘레」에서 뒤로 한 번이 앞 가운데 대신 이슈로 갔다.
  - 가장자리 끌기는 `pointerdown` 캡처에서 `wdStageEdge` 를 단다 — `web/swipe.js` 의 행·면 밀기가 그 손짓을 받지 않는다. 그래서 깊이 2 이상에서
    x 20~32 의 왼쪽 행 밀기도 무시된다(정한 맞바꿈 — 라이브 장면 `band` 가 띠 안 두 점 x20·x32 로 잰다). 떼기를 못 들은 끌기(`drag` 가 남음)는 새 첫 손가락 pointerdown 이
    버리고(`P.staleDrag` — 둘째 손가락은 안 건드린다. 둘째 손가락은 `dragDown` 이 따로 받아 잡던 끌기를 실행 없이 버린다 — 두 손가락은 글자 크기 몫, 이슈 #20394 판 2), 끌던 칸의 `drop`·`pass`·`rest`·`fail` 도 `unDrag` 로 비운다. 칸 상한은 잡은 끌기
    (`drag.on`) 동안만 멈춘다 — 안 그러면 남은 끌기 하나가 끌기를 영구히 죽이고 iframe 이 끝없이 는다.
  - 칸 문서의 같은 문서 traverse 는 맨 칸 자신의 것(시트 닫기)이면 칸 몫이고, 덮인 칸의 것이면(`P.coveredBack` — 껍데기 go 중·앞으로는 아님)
    OS 뒤로 한 번이다. 시트를 'act' 로 닫은 「이슈 열기」가 시트 기록 칸을 덮인 칸에 남기기 때문이다(라이브 장면 `sheetgo`).
  - `/issues` 칸 문서의 면 줄은 다른 단계 1 화면처럼 서브탭 칩이다(`_stage_head_attrs` 기본값). #20145 두 탭을 짓던 `flow_view.stage_head` 는
    이슈 #20243 판 3 이 탭과 함께 걷었다. `ui.page(head=)` 의 None 자리는 기본값이다.
  - 칸 가림은 `S.cloak` 이 칸 문서의 `document.hidden`·`visibilityState` 를 덮는다. 보이는 칸은 지금 탭 맨 칸 하나(`veil`), 변경 받기는
    따로(`roles`·`feedAct`) — 다른 탭 맨 칸은 가린 채 `F.check('tab')` 를 받는다.
  - 재는 줄 `stage-open`·`stage-back`·`stage-tab` 은 껍데기가 칸 창의 `wdFresh.pure` 로 짓는다(`wdPane.tell`). 쉬던 칸·가렸다 드러난 칸은 첫
    그림까지 잰다(rAF 하나가 아니다).
  - 메뉴 고침의 `fetch` 는 `stagemenu=1` 을 실어 `Sec-Fetch-Dest: empty` 로도 껍데기를 받는다(`stageshell.wants_shell`). 지금 탭이 빠지고 집 탭
    더미가 없으면 `arrive` 가 `fadeTo` 로 집 첫 칸을 짓는다(빈 화면이 안 되게).
  - 라이브 합격은 `tests/live/stage.mjs`(사본 콘솔)와 `tests/live/relay_stage_steps.py`(사외 길)다.

## 미리 짓기 (`prebuild.py`·`prebuild_worker.py`)

자주 여는 화면을 짓기 프로세스가 미리 지어 두고, 콘솔은 지어 둔 본문을 바로 낸다(이슈 #20060 판 3, 설계
`specs/2026-12-08-fast-nav-20060-design.md` 2.4, 계획 `specs/2026-12-08-fast-nav-20060-pan3-plan.md`). 대상은 맨 `/issues`, `/merge`, 이슈 상세다(`console.target_kind`).
`/` 뼈대와 지금 조각 다섯은 「지금」을 이슈로 합치며 빠졌다(#20145 판 2). 그리기는 `console.render_target` 한 자리라 짓기 프로세스와
콘솔 직접 그리기가 같은 바이트를 낸다(`tests/test_render_target.py`·`tests/test_prebuild_worker.py`).

- **왜 따로 프로세스인가** — 콘솔은 파이썬 프로세스 하나라 같은 안에서 지으면 화면 요청과 GIL 을 다툰다(같은 화면 넷을 겹치면 하나의 4~5배).
  짓기 프로세스는 같은 코드를 싣고 파이프로만 받는다. 메모리 상한 290MB, GIL 을 뺀 파이썬이면 448MB(`prebuild.rss_limit`, 넘으면 콘솔이 새로 띄운다 — 첫 번은 바로, 잇달아 넘으면 1·2·4…초
  쉬고 다섯 번 잇달으면 끈다). 캐시 자리·DB 자리는 환경(`WATCHDOG_CACHE_DIR`·`WATCHDOG_TRACKER_DB`)으로 콘솔의 지금 값을 넘긴다.
- **열쇠와 낼지 가르기** — 열쇠는 `(앱 경로, 도메인 접두 | None, 꼴, 범위)` 이고(꼴은 보통 화면 `True`, 패널 `False`, 한 창 여러 칸의 칸 `"slot"`, 범위는 기기가 기억한 보는 저장소 — 전체 None, 이슈 #20179 판 4) 질의 붙은 주소와 GET 아닌 요청은 짓지도 내지도 않는다. 범위 칸 때문에 든 본문과 다시 짓기는 기기들이 기억한 서로 다른 범위 수만큼 곱해진다(24건 한도는 그대로다).
  `prebuild.decide` 가 셋으로 가른다.
  - `build` — 지어 둔 것이 없거나, **번호 묶음이 다르고 아래 「먼저 내기」에 들지 않는다**. 콘솔의 번호 묶음(`prebuild.State`)은 (감시기 `changes.dv_key()`, 캐시 무효화 회차
    `cache.epoch()`, 토큰·셸 값 지문, 화면 신선도 번호 `changes.stamp()`, 상세·`/merge` 는 세션 목록 무효화 세대, 상세는 그 이슈의 것의 지문 `_pb_own`)다. 신선도 번호는 DB 를
    안 쓰고 오르는 번호(권한 요청 만료의 `perms`)를 잡는다 — 지어 둔 본문의 `data-fresh-seq` 가 뒤지면 긴 대기가 곧바로 돌아와 새로고침이
    같은 옛 본문을 받는 고리가 된다. 세션 목록 세대는 `invalidate_agents`(띄우기·깨우기·끄기 뒤)를 잡는다 — 상세 라우트는
    `_agents_shown` 이 비운 캐시를 곧바로 다시 채운 뒤 열쇠를 보므로, 「비었다」만으로는 못 잡는다. 요청 안의 `dv_key` 는 들머리 `changes.begin()` 이 sync 로 잰 값이라 앞선 POST 의 커밋이 이미
    들어 있다 — 답하기·상태 바꾸기 뒤 첫 GET 은 옛 본문을 받지 않는다(#20003). 무효화 회차는 DB 를 안 쓰고 캐시만 지우는 쓰기(세션 끄기
    뒤 `drop_list_cache`)를 잡는다. 감시기가 없거나 그 회차를 못 쟀으면 DB 번호가 None 이라 늘 직접 그린다. 세션 목록을 들고 지었는데
    지금 비었으면(`invalidate_agents` — 띄우기·끄기 직후) 이것도 `build` 다. 지은 지 10분 넘은 것도 짓는다(쉬다 돌아온 첫 화면).
  - `serve_rebuild` — DB 는 같은데 세션 목록 캐시 시각(`_agents_cache` 의 `at`, 10초 갱신)이 다르거나, 60초가 지났거나, 읽은 캐시의 신선 기한이
    지났거나, 지을 때 이미 낡은 캐시가 있었다. 지어 둔 것을 내고 뒤에서 다시 짓는다 — 지금 라우트도 낡은 캐시 값을 먼저 내고 갱신을 건다.
  - `serve` — 모두 맞다.
- **먼저 내기**(이슈 #20669, 설계 `specs/2026-12-23-console-speed-20663-design.md` 5절) — DB 에 오는 쓰기의 72%가 화면과 상관없는 심박이라, 번호만
  보고 버리면 낮에는 지어 둔 것이 열에 두 번도 못 나갔다. 그래서 다른 것이 DB 번호와 신선도 번호뿐이고 지은 지 `prebuild.first_s`(공장값 60초)가
  안 됐으면 `serve_rebuild` 로 낸다. 쪽 이동에만 그렇다 — 화면이 스스로 다시 받는 fetch(머지 화면의 30초 갱신)에 옛 판을 내면 늘 한 박자 늦는다.
  옛 상태가 서지 않게 막는 것은 넷이다.
  - **누름 세대** — `do_POST` 가 브라우저의 쓰기(`console._human_press`) 앞뒤로 `press_begin`·`press_end` 를 부르고 둘 다 세대를 올린다. 판은 짓기
    직전의 세대를 들고, 지금 세대와 같을 때만 먼저 나간다. 시각으로 견주면 처리하는 사이에 짓기 시작해 저장 전의 DB 를 읽은 판이 새것으로 보인다.
    화면이 스스로 보내는 기록과 답을 몇 분 흘리는 「여기서 묻기」(`_MARK_POST_RE`)는 세지 않는다. 누름을 처리하는 동안은 아무 판도 먼저 못 나가니
    다시 짓는 간격도 1초로 내린다. 이슈 목록의 「봤음」 단추는 사람이 누르고 행이 바뀌니 센다.
  - **그 이슈의 것** — 상세는 바뀜을 받으면 쪽을 통째로 다시 싣는 화면이라, 이슈 행·결정·로그·리포트·첨부·커밋·머지 요청(단계까지)·세션이 바뀌었으면 짓는다.
    관계 칸이 말하는 이웃(선행·후행·부모·자식·요건)의 상태와 이름, 열린 권한 요청도 든다(`_PB_OWN_SQL`) — 이웃이 닫힌 변경 사건은 이 상세를 안
    깨워, 옛 판이 서면 다시 열 때까지 남는다. 상세에 보이는 것을 새 표에서 읽게 하면 여기에도 더한다.
  - **같은 신선도 번호에 한 번** — 번호가 뒤진 판을 두 번 내면 스스로 다시 받는 화면이 같은 옛 판을 받는 고리가 된다(`Manager._claim`).
  - **못 고치는 화면은 뺀다** — 기술지원 창(`State.first` 거짓).
  먼저 낸 옛 화면을 고치는 것은 화면의 `fresh.js` 다 — 그 문서의 번호(`data-fresh-seq`)로 `/fresh?since=` 를 물어 바뀐 것을 받는다. 껍데기 둘(한 창 여러
  칸 `web/desk.js`, 폰 단계 `web/stage.js`)은 칸의 그 물음을 막고 대신 듣는데, 듣기 시작한 뒤의 변경만 안다. 그래서 칸 문서의 번호가 껍데기가 들은 첫
  번호(`floor`·`ffloor`)보다 뒤지면 `missed` 가 그 번호로 한 번 물어 그 칸에만 나눈다. 빼면 껍데기 안의 옛 목록이 30초 갱신까지 남는다.
- **오래 안 연 목록**(이슈 #20853) — 아래 「다시 짓기」는 사람이 10분 안에 연 때만 돌아, 쉬다 돌아온 첫 목록과 배포 뒤 첫 목록은 가운데 1.76초를 기다렸다. 그래서
  최근 사흘 안에 쪽 이동으로 연 이슈 목록 열쇠 셋(`KEEP_MAX`)은 안 여는 동안에도 `prebuild.keep_s`(공장값 10분)의 절반마다 짓고(`Manager._keep_tick`), 지은 지
  그 시간 안이면 번호가 달라도 먼저 낸다. 위의 막는 것 넷은 그대로다. 그 사이 사람이 눌렀거나 캐시를 지워 못 나가는 판이 되면 30초 안에 다시 짓는다. 열쇠는 캐시 `prebuild-kept` 에
  남아 콘솔이 다시 떠도 잇는다. 상세와 머지 화면은 하지 않는다. 짓기 프로세스가 다시 뜨면 가장 최근 목록을 한 번 지어 데운다(뜬 뒤 첫 짓기는 두세 배 걸린다).
- **한 번 짓는 동안 한 번만 읽기**(`onelook.py`, 이슈 #20853) — 미리 짓기 대상 화면(`render_target`)과 목록이 스스로 다시 받는 조각(`/issues/flow` — 먼저 낸 옛 목록을 고치는 길이고 콘솔이 직접 그린다)은 `onelook.look()` 안에서 그린다. 여러 모듈이 같은 것을 읽는 자리(머지 요청 표 전부, `git worktree list`,
  워크트리의 진짜 자리)는 `onelook.once(열쇠, 읽기)` 로 묻는다. 쓰는 요청은 열지 않는다. 짓기가 느려지면 계산의 속은 `specs/2026-12-30-list-wait-20853-tools/samp.py` 로 나눈다.
- **낡은 캐시(`stale`·`fresh`)** — 짓기 프로세스는 캐시 갱신을 걸 수 없다(세대 표가 프로세스마다 따로라 콘솔의 `drop_list_cache` 뒤에 옛
  행을 되살린다, #20004 퇴행). 그래서 답에 「갱신을 못 건 이름」(`stale`)과 「읽은 이름마다 신선 기한까지 남은 초」(`fresh`)를 싣고,
  **사람에게 낼 때** 콘솔이 지금 라우트처럼 갱신을 건다(`cache.kick` — 이 프로세스가 마지막으로 쓴 그 이름의 수집 함수를 다시 건다).
  수집 함수를 모르면(기동 뒤 그 화면을 콘솔이 한 번도 안 그렸다) 요청 밖 스레드에서 그 화면을 콘솔이 한 번 그려 데운다(열쇠마다 60초에
  한 번). 갱신이 끝나면(`cache.refreshing`) 다시 짓는다. 캐시 파일이 아예 없으면 짓기 프로세스는 모으지 않고 `miss` 로 답하고 콘솔이 직접
  그린다(그 그리기가 모으고 저장한다). 직접 그린 본문은 저장소에 두지 않는다 — 읽은 캐시의 신선 기한을 모른다.
- **겹침과 차례** — 같은 열쇠·같은 DB 번호를 겹쳐 부르면 한 번만 짓는다(`Flights`). 짓기 프로세스 차례(`Gate`)는 요청이 낸 짓기가 뒤의
  다시 짓기보다 먼저다. 요청은 차례를 1초까지, 답을 10초까지 기다리고 넘으면 직접 그린다. 10초를 넘긴 짓기 프로세스는 거두고 다시 띄운다.
  요청이 뒤의 다시 짓기에 같은 번호로 붙으면 차례 한도(1초)만 기다린다. `ok: false`(miss 아님)로 실패한 열쇠는 60초 동안 짓지 않고 직접 그린다.
- **다시 짓기** — `changes.on_change` → 묶음(먼저 내기 시간의 3분의 1이라 공장값이면 20초, 먼저 내기를 껐거나 사람이 막 눌렀으면 1초) → 사람이 최근 10분 안에 대상 화면을 **쪽 이동으로 연** 때만. 열어 둔 탭의 조각
  다시 받기는 「연 때」가 아니다(종일 열린 탭이 종일 짓게 하지 않게). 대상은 그 사이(10분) 요청된 열쇠(토큰 머리 요청 제외)뿐이다 — 계획의
  CPU 예산. `prebuild.DETAIL_CAP` 을 0 보다 크게 하면 상세에 최근 본 다섯(나이 무관, 콘솔 메모리 기록) + 열린 결정·도는 세션
  이슈(`console._pb_extra`, 가벼운 연결)를 그 합까지 덧붙인다(기본 0 — 끔). 다시 짓기는 캐시 갱신을 걸지 않는다. 짓기 프로세스가 아직 안
  떴으면 관리 스레드는 다시 띄울 때까지 잔다.
- **지문** — 짓기 프로세스 첫 틀의 지문(`prebuild_worker.fingerprint()` — 셸 JS·CSS 와 칸 자산 `slot.js`·`desk.css` 의 해시, 팀 판)이 콘솔 것과 다르면 끈다(배포 도중 다른
  판이 떴다). 끈 뒤로는 다시 띄우지 않고 모든 요청을 직접 그린다 — 콘솔을 다시 띄우면 다시 켜진다.
- **낼 때 부수 효과는 라우트 그대로** — `_agents_warm`·`_merge_agents`(갱신 걸기)·`_record_view`(상세, 200 일 때)·`_log` 와 `_send`
  (판 2 머리 규칙·주소 바꿔 쓰기·압축)는 본문이 어디서 왔든 같다. 도메인 접두면 `ui.shell_css_url()`·`ui.manifest_url()` 을 한 번 불러 본문이
  가리키는 `/assets/<해시>` 를 이 콘솔에 등록한다.
- **짓기 프로세스가 막는 것** — `sqlite3.connect` 를 감싸 파일 DB 연결에 `PRAGMA query_only=ON`(쓰기는 예외 → 직접 그리기), `cache.save`·
  `invalidate` 등은 할 일 없음, `cache._refresh_async` 는 이름만 적는다. 표준출력은 틀 전용(fd 1 을 떼고 그 자리에 stderr), 표준입력도
  떼어 자식 프로세스가 틀을 먹지 않게 한다. 머리말에 까닭이 있다.
- **안 바뀐 큰 JSON 은 한 번만 푼다**(이슈 #20673) — `cache.read_json`(`cache.load`·`cache.cached`·`repos.trusts` 가 거친다)이 64KB(`KEEP_MIN`) 넘는
  파일의 푼 값을 프로세스마다 16개(`KEEP_MAX`)까지 쥔다. 열쇠는 파일의 시각(ns)·크기·inode 다. 다음 화면도 같은 객체를 받으니 받은 값을 고치지
  않는다 — 고칠 것이면 베낀다. 시험에서는 `tests/frozenjson.py` 가 못 고치는 값으로 바꿔 주고, 고치려 한 시험을 지게 한다.
- **끄기** — 사이트 값 `[console] prebuild = false` 또는 환경변수 `WATCHDOG_PREBUILD=0`(`config.prebuild_on`). `console.main` 만
  켠다(`_prebuild_start`) — 시험·도구·`LiveConsole` 은 `_PREBUILD` 가 None 이라 지금처럼 직접 그리고, 루트 conftest 가 `main()` 을 부르는
  시험에서도 막는다.
- **재기** — `Manager.stats()`(판정별 수, 짓기 수·누적 초, 짓기 프로세스 CPU·RSS·띄운 수·시간 초과·죽음, 저장소 건수·바이트, 먼저 낸 수 `first`). 관리 스레드가
  10분마다 한가할 때 저널에 `[prebuild] 재기 {...}` 한 줄을 남긴다. 새 주소는 만들지 않았다.
- **시험** — `tests/test_prebuild.py`(판정 표, 상한, 겹침, 시간 초과·죽음·RSS·지문, 다시 짓기, 라우트 머리 규칙·DB 커밋 뒤 옛 본문 안 냄,
  진짜 짓기 프로세스 하나), `tests/test_prebuild_worker.py`(같은 바이트·막기·틀).

## 기술지원 창 (`fieldwin.py`·`web/field.js`)

`/field` 의 창 목록 부품이다(이슈 #20243 판 3, 정본 `specs/2026-12-11-windows-20243-mockups/decisions.md` 판단 31~40·50~53). 화면에서 보이는
동작과 시안에서 벗어난 것은 [`console-screens.md`](console-screens.md) 「`/field` 기술지원」의 「기술지원 창 목록」, 낱말은 `GLOSSARY.md` 「기술지원 창」 절.

- **창 묶기** — `windows` 가 태그 「기술지원」 이슈를 부모 사슬로 묶는다(`_root_of` — 기술지원 이슈로만 올라가고 고리에서 멈춘다). 지금 세대는
  안 닫힌 가장 새 세대, 다 닫혔으면 가장 새 세대다. 창 날짜·사이트는 뿌리 제목(`fieldstart._TITLE_RE`)에서 읽는다. 닫힘은 상태(`done`)로 가르고
  날짜만 `done_at` 에서 읽는다 — 다 닫혔는데 `done_at` 이 비면 날짜 없는 「닫힘」이고 지난 창·미리 고르기가 아니다.
- **흐름 행** — 열린 세대마다 하나다(`tracker.collapse_chains`). 다 닫힌 창은 시작점 행 하나라 번호가
  지금 세대와 다를 수 있다. 열린 세대의 행 가운데 가장 급한 것(끊김, 답 기다림, 작업 중 차례)의 말을 쓰고, 같으면 늦은 세대다. 행이 `pending` 이면 낱말이 「상태 모름」이고 `/field` 는 저절로 다시
  받지 않는다.
- **읽기** — `collect`(목록 — 이슈·마지막 사람 글·`[현장]`·`[현장 마무리]` 로그, SQL 셋)와 `read_windows`(메뉴 수 — 이슈만, SQL 하나) 둘이고
  `issue` 표가 아니라 `issue_task` 뷰를 읽는다(`tests/test_inbox_leak.py` 그물). 마무리 판정의 `WRAP_START` 는 `bin/field-wrapup` 의 `START` 와 같은
  글이다(실행 파일이라 import 하지 않는다 — 그물 `tests/test_fieldwin.py`). `fieldstart` 와는 서로 부르는 사이라 속성은 부를 때만 읽는다.
- **그리기** — `render`·`row_html`·`_menu`. 행마다 `data-fw-row`(뿌리)·`data-fw-now`(지금 세대)·`data-fw-close`(안 닫힌 세대의 `번호:상태` — 닫기가
  `was` 로 싣는다)·`data-fw-stale`·`data-fw-wrapped`. 동작 판의 「고정」 폼은 `back=field`(`PIN_BACK` = `flow.FIELD_BACK`, flow 는 순환이라 import
  하지 않는다), 「완료」는 스크립트 단추(`data-fw-done`)다. 채운 단추는 두지 않는다(판단 39).
- **움직임**(`web/field.js` 뒤 몫) — 순수 몫 `esqFieldWin.pure`(`plan`·`grace`·`closer`·`form`)는 node 시험이 잰다(`tests/test_field_js.py`).
  `closer` 하나가 10초 유예 묶음이고 거절 손(`back`)에 세대별 답을 넘겨 받아진 세대를 `data-fw-close` 에서 뺀다. 닫기 요청은 `fmt=json` 이라
  302 이동이 없고 `end` 를 싣지 않는다. 폰 길게 누르기 판정 값(500ms·8px·10ms)과 폰 판정 매체 질의는 셸과 같다.
- **폭**(`web/field.css`) — 데스크톱의 열 접기·두 줄 꼴·시작 폼 접기는 컨테이너 질의(`.fw` → `fw`, `.fd-wrap` → `fdw`)다. 컨테이너는 셸의 폰 판정
  밖에만 둔다 — 폰 동작 판은 `position:fixed` 시트라 칸이 그 기준이 되면 안 된다. 문턱(940·720, 폼 600·880)의 근거는 열 폭 합(이름 있는 열 744,
  접으면 536) + 사이트 열 약 200 이다.
- **시험** — `tests/test_fieldwin.py`(묶기·낱말·차례·`collect`·동작 판), `tests/test_fieldstart.py`(쪽 꼴), `tests/test_field_js.py`(유예·되돌리기),
  라이브 `tests/live/field-list.mjs`.

## 보는 저장소 (`scope.py`·`scope_picker.py`·`web/scope.js`)

기기가 기억한 「보는 저장소」(쿠키)와 주소 `?repo=` 의 「잠시 보기」를 다루는 부품이다(이슈 #20179 판 4, 설계 `specs/2026-12-09-repo-switch-20170-design.md` 5.3~5.6, 판단 정본
`specs/2026-12-09-repo-switch-mockups/r2/decisions.md`). 화면의 계약(쿠키·`POST /scope`·고르개·띠·따라가는 화면·따라가지 않는 화면 줄)은 [`console-screens.md`](console-screens.md)
「보는 저장소와 잠시 보기」에 있다. 이 절은 파일을 고칠 때 읽는다.

| 파일 | 맡는 것 |
|---|---|
| `scope.py` | 낱말 ↔ 범위 키(`word_of`·`parse`), 쿠키 글(`cookie_header`)과 읽기(`cookie_word`), 요청 들머리 판정 `entry`(→ 기억한 값, 잠시 보기 — 사외 길은 `relay_tab` 이 주소·Referer 에서 탭 범위를 읽는다), 범위 이름 `name`·`names`, 다른 뜻의 `repo=` 경로(`OTHER_REPO`·`add_other_repo`·`other_repo`·`action_repo`·`_tab_key`), 주소 잇기(`carry_url` — 사외 길 되돌려 보내기, `list_url` — 알림 주소). `config` 만 싣고 `repos`·`tracker` 는 함수 안에서 불러 `ui` 가 무겁게 안 끌린다. 핵심 층(`tests/test_layer_boundary.py` `CORE_MODULES`) |
| `ui.py` | 요청 안 값 `set_scope`·`clear_scope`·`scope()`·`peek()`·`shown_scope()`, 요청 질의 `set_request_query`·`request_query`, 띠·표지·레일 줄(`peek_band`·`peek_tag`·`peek_rail`·`peek_doc_attrs`), 따라가는 셋 `SCOPE_FOLLOW`, 범위 밖 이슈 머리 `foreign_head`, 레일 고르개 `scope_trigger`, 폰 이름표 `scope_chip`, 「이 화면」 칸 `SCOPE_ACT`, 고정 키 `HOTKEY_FIXED`. `page()` 가 띠를 머리 아래에 싣는다(따라가지 않는 화면 줄은 #20485 4-1 로 걷었다) |
| `scope_picker.py` | `GET /scope/picker` 조각과 「다른 저장소 n」 식 |
| `web/scope.js` | 판·바꿈·다시 받기·잠시 보기·사외 길 잇기의 손(위 표) |
| `web/pane.js`·`web/desk.js`·`web/stagescope.js`·`web/stage.js` | 한 창 여러 칸 따라가기 — 퍼뜨리기는 `pane.js` 한 벌, 셸마다 칸 창 목록·칸 수·창 없는 칸 몫을 건다(데스크톱 `relayUrl`, 폰 `restUrl` → `restUrls`) |
| `repos.py` | `scope_of`·`dir_scope`(이슈 없는 줄의 폴더 범위)·`scope_ids`(목록을 거를 번호 집합)·`open_counts`(고르개 줄의 열린 이슈 수) |
| `flow_view.py`·`decisions.py`·`merge_queue.py`·`made_view.py`·`chain_view.py` | 따라가는 화면의 거르기 |
| `menucount.py`·`web/menucnt.js`·`statusbar.py` | 범위별 수와 첫 칸(아래 「메뉴 숫자」·「상태 표시줄」 절) |

- **요청 안 범위는 스레드 지역이다.** `console._bind_scope` 가 `do_GET`·`do_POST` 들머리에서 심고 두 `finally` 에서 `ui.clear_scope()` 로 지운다. `render_target` 은 열쇠의 범위를 심고(질의가 붙은 직접 그리기만 그 요청의 잠시 보기도) `console._TARGET_LOCALS` 가 그린 뒤 `ui._REQ`
  의 `scope`·`peek`·`query` 를 요청 값으로 되돌린다 — 미리 짓는 본문에는 잠시 보기가 안 샌다. 화면을 그리는 새 길이 `ui._REQ` 칸을 더 쓰면 이 목록에도 올린다.
- **「전체」 잠시 보기는 `None` 이 아니다.** `None` 은 잠시 보기 없음이라 `scope.PEEK_ALL`(`"*"`)을 쓴다. `ui.peek()` 를 읽는 쪽은 `== scope.PEEK_ALL` 을 처리하거나 `ui.shown_scope()`(→ `None`)만 쓴다.
- **한 식을 세 곳이 따로 든다.** 「다른 저장소 n」은 서버(`scope_picker.other_count`), 스크립트(`menucnt.js` `pure.other`), 표시줄 첫 칸(`statusbar._scope_val` — 표시줄 값에서 스스로 센다)에 있고, 줄·정지 글은 레일 고르개 툴팁·칩·표시줄에 따로 든다. 식을 바꾸면 셋을 같이 고친다.
- **`/menu-counts` 의 `s`·`nm` 은 라우트가 얹는다**(`console.py` — `{**MENU.reply(), "s": ui.scope()}` + `scope.names`). `Counter.reply` 는 요청을 몰라서 범위 값을 모른다.
- **링크 잇기는 스크립트 몫이다.** 행을 그리는 곳이 여럿(작업 목록·만든 순·사슬·결정·머지 큐·조각)이라 서버가 `repo=` 를 일일이 달지 않는다. `scope.js` 의 `carry`(잠시 보기)·`carryAll`(사외 길)·`sweep`·`MutationObserver` 가 한다.
  서버가 범위를 싣는 곳은 조각 주소(`ui.with_peek`), 사외 길 되돌려 보내기 `Location`(`console.Handler._relay_location` → `scope.carry_url`), 머지 갈래 알림 주소(`scope.list_url`)다.
- **`repo=` 를 다른 뜻으로 읽는 경로 목록은 두 벌이다** — 서버 `scope.OTHER_REPO` 와 `web/scope.js` `SKIP`(시험 `tests/test_scope_relay.py` 가 맞춘다). 플러그인 경로는 목록에 적지 않고 `reg.scope_skip` 이 서버 목록에 더하며, 사외 길 문서의 `data-relay-skip` 이 브라우저에 알린다(핵심은 플러그인 이름을 적지 않는다).
- **`a[data-scope-to]` 의 이름 칸은 `data-scope-label` 이다**(`ui.scope_to_attrs`). `data-scope-name` 은 「범위를 바꾸면 글을 갈 자리」 표지라(`rename`) 거기 달면 링크 글이 범위 이름으로 덮인다.
- **시험.** `tests/test_scope.py`(낱말·쿠키·들머리·`POST /scope`), `tests/test_scope_picker.py`(판 조각·`other_count`), `tests/test_scope_js.py`(순수 판정은 node, 판과 바꿈은 브라우저), `tests/test_scope_peek.py`·
  `tests/test_scope_peek_js.py`(띠·표지·`Esc`·링크 잇기), `tests/test_scope_views.py`(만든 순·사슬 거르기), `tests/test_decisions_scope.py`·`tests/test_merge_scope.py`(결정·머지 큐), `tests/test_flow_view.py`
  (작업 목록 거르기·이름 칸·빈 상태), `tests/test_menucount.py`·`tests/test_menucnt_js.py`·`tests/test_statusbar.py`(범위별 수·첫 칸), `tests/test_scope_relay.py`·`tests/test_scope_relay_js.py`(사외 길 서버·브라우저),
  `tests/test_pane_js.py`·`tests/test_stagescope_js.py`·`tests/test_launch_repo_pick_js.py`(칸 따라가기·띄우기 판), `tests/test_repo_carry_notify.py`(알림 주소). 라이브는 `tests/live/repo-carry.sh`(장면 A 알림·B 사외 길·C 여러 칸·D 띄우기 판).

## 메뉴 숫자 (`menucount.py`·`web/menucnt.js`)

메뉴의 이슈·결정·머지 큐 칸에 「내가 볼 건수」를 세우는 부품이다(이슈 #20115, 설계 정본
`specs/2026-12-08-menu-badge-20115-mockups/decisions.md`). 숫자의 뜻과 서는 자리는 [`console-screens.md`](console-screens.md) 「메뉴 숫자」에 있다.
셈, 늦음의 상한, 세션 목록을 다루는 법은 `menucount.py` 머리말이 정본이다.

- **서버는 세어 두고 브라우저가 받아 간다.** 스레드 `menu-count` 가 결정과 머지 큐는 5초마다, 이슈는 계기(변경 번호·산 세션
  상태·질문 카드·머지 큐 수)가 달라졌을 때와 60초마다 센다. 이슈 셈은 짓기 프로세스에 맡긴다. 묻는 창이 없으면 계기도 읽지 않는다.
- **답** — `{"at": 서버 시각, "n": {"/issues": 5, "/merge": null}, "by": {"/issues": {"claude": 4, "-": 1}, "/merge": null}, "b": {"/issues": 1},
  "bby": {"/issues": {"claude": 1}}, "halt": ["claude"], "s": "claude", "nm": {"claude": "claude-home"}}`. 열쇠가 없으면
  아직 못 센 것(그린 것을 둔다), `null` 은 60초 이어 실패(「?」), 0 은 아무것도 없다. 감사 줄을 남기지 않는다. `s`(기기가 기억한 범위 키 — 잠시 보기가 아니다, 전체면 `null`)와
  `nm` 은 `Counter` 가 아니라 라우트가 얹는다(위 「보는 저장소」 절).
  이슈 칸이 있으면 같은 셈에서 나온 `/field`(기술지원 창 — 답 기다림·끊김 창 수, `fieldwin.hot`)도 `n`·`b`·`by` 에 함께 실린다(이슈 #20243
  판 3, `bby` 에는 안 실린다). 조수·기술지원 행은 이슈 수에 안 든다.
- **범위별 수**(이슈 #20179 판 3) — 셈 셋이 `Tally.by`(범위 키 → 수, 0 인 범위는 없다)를 채우고 합은 늘 `n` 이다(`tests/test_menucount.py`
  `_by_sums`). 범위 키는 `repos.scope_of` — 이슈가 있으면 `repo_key_for` 그대로(키·`none`·「안 정함」 `""`), 없으면 그 세션의 작업 폴더가 정한다(`repos.dir_scope`, 폴더를 못 읽은 빈 `cwd` 만 `repos.NO_ISSUE` `-` — 저장소
  키 규칙에 안 맞아 등록 키와 안 겹친다). 이슈 셈은 `flow.collect` 가 그린 이슈마다 한 번 판정한 `repo_of` 로 `flow.rows` 가 행마다 단 `repo`(이슈 없는 세션 행은 등록부의 `cwd` 를 `free_scope` 에 넣은 값)를
  읽고, 센 행은 `flow_view.me_order`(`issuegroup` 의 내 차례 가운데 갈래가 이슈인 줄)다. 결정 셈은 결정·질문 카드의 이슈와 권한 요청 세션의 이슈,
  머지 셈은 정지 줄 키(`merge_queue.halt_lanes`)와 요청 행의 줄(`merge_queue._repo_of`)이다. 범위를 못 단 행(`repo` 가 None — `repo_of` 없이 지은
  행)을 만나면 던진다. 짓기 프로세스 답(`menu-issues`)도 `by` 를 싣는다. 판정을 새로 만들지 않는다 — `tests/test_no_default_judge.py`.
- **판 4 가 더한 셈**(이슈 #20179 판 4 작업 3). `Tally` 가 `bad_by`(이슈 셈의 문제 행 범위별 수 → `bby`)·`halted`(선 머지 줄 키 — `merge_queue.halt_lanes` 차례 → `halt`)·`pby`
  (결정 셈의 권한 요청 범위별 수 — 표시줄 결정 칸이 `by[s] - pby[s]` 로 권한 요청을 뺀다)를 든다. 모두 끝자리 기본값이라 위치 인자 호출은 그대로다. 셈 행은 범위마다 앞 `ROWS` 개의 합집합으로
  자르고(`_top`) 「전체」의 앞 `ROWS` 개는 늘 그 안에 든다. 짓기 프로세스 답도 `bad_by` 를 싣는다(`prebuild_worker._menu_issues`).
- **스크립트가 범위를 그리는 법**(`web/menucnt.js`). `parse` 가 `by`·`s`·`bby`·`halt`·`nm` 을 꼴을 검사해 읽는다(틀린 키만 뺀다). 배지는 `s` 가 있으면 `by[경로][s]`, 없으면 `n`, 문제 표지는
  `bby[경로][s]` 또는 `b` 다. `merge` 가 옛 값에 새 답을 합칠 때 `s` 는 늘 새 답의 것이다 — 전체로 바꾼 창이 옛 범위를 그리면 안 된다. 레일 고르개 툴팁·접힌 배지·폰 칩·시트 줄 글도 여기서
  그린다(`pure.other`, `nm` 으로 이름).
- **`load`**(이슈 #20679) — 같은 답에 실리는 타워 부하다. 숫자 배지가 아니라 폰 ＋ 단추 몫이라 `parse` 는 그대로 옮기고 `merge` 는 새 답의 것만 쓴다. `paint()` 끝에서 `wdFabLoad.paint()` 를 부른다(짓는 법은 아래 「상태 표시줄」 절).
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
[`console-screens.md`](console-screens.md) 「데스크톱 상태 표시줄」에 있다. 이 절은 파일을 고칠 때 읽는다. 같은 수집기와 같은 문턱을 읽는
현황 성능 탭(이슈 #20163)의 파일도 여기 둔다. 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「`/infra` 현황」에 있다.

| 파일 | 맡는 것 |
|---|---|
| `boxstat.py` | 이 기계의 값을 재어 들고 있기. 성능 탭 몫으로 기다림, swap 장치, 디스크 입출력, 프로세스별 표, 가린 명령줄 |
| `statusbar.py` | 값을 모아 칸과 판을 HTML 조각으로 짓기, 문턱, 막 켜진 경고의 10분 바탕 |
| `perf_view.py` | 성능 탭의 값 JSON(`/infra/perf/data`, `?pc=` 로 고른 PC)과 뼈대(`/infra`), 두 탭의 탭 줄, 폰 「이 화면」의 PC 칸 |
| `gpustat.py` | GPU 값의 원문을 카드 줄과 프로세스 줄로 바꾸기, 언제 묻고 쉬는지(`Track`) |
| `pcperf.py` | 다른 PC 가 보낸 `/proc`·`/sys` 글을 이 머신과 같은 수집기로 셈하기(`SnapFS`·`RemoteSampler`) |
| `web/perf.js`·`web/perf.css` | 성능 탭 그리기(5초 받기, 멈춤, 키, 폰 시트)와 꼴. `perf_view.render_page` 가 인라인으로 싣는다 |
| `web/infra.css` | 현황 탭 줄과 점검 탭 꼴(`ui.INFRA_CSS`). 성능 탭과 점검 탭이 함께 싣는다 |
| `desk.bar_html` | 값 없는 뼈대. 첫 답 전에는 칸마다 ○ 다 |
| `web/statusbar.js` | 묻기, 달라진 조각만 갈기, 여닫기, 시계, 칸 문서 표지 `data-sb` |
| `web/desk.css` 의 마지막 규칙 | 표지가 선 칸 문서에서 옮긴 경고 감추기 |

- **답** — `{"at": 서버 시각, "line": {칸: html}, "asks": [이슈 번호] | null, "turns": {…} | null, "pane": {"key", "html"} | null}`(`turns` 는 아래 항목). 빈 글은 말할 것이 없는 칸이다. 셸은 보이는 동안 5초마다 묻고,
  변경을 들으면 1초에 한 번까지 바로 묻는다. 감사 줄을 남기지 않는다. 직접 열었든 도메인으로 열었든 같은 답이고
  공유 표와 손님만 글 없는 404 다. 링크가 접두를 품으므로 그린 글은 접두마다 따로 든다(`Board.reply`).
- **값 하나의 실패는 그 칸과 그 상자만 ○ 「못 읽음」이다.** 못 읽은 것을 0 이나 정상으로 그리지 않는다. 같은 까닭은 저널에 한 번만 적는다. 5초마다
  묻는 자리라 `plugin_registry.fragment_results` 처럼 부를 때마다 적는 길을 쓰면 저널이 같은 줄로 찬다.
- **문턱을 바꾸는 자리는 `statusbar.LIMITS` 하나다.** 디스크만 개인 home 플러그인의 `disk` 점검에 같은 값이 하나 더 있다. 핵심은 개인 묶음을 import 하지 않아
  한쪽만 바꾸면 표시줄과 알림이 갈린다.
- **범위마다 줄이 따로다**(이슈 #20179 판 4 작업 3). `Board.reply(pane, scope=ui.scope())` 가 값을 하나 짓고 `_narrow(vals, scope)` 로 걸러 줄·판 둘 다 그 값으로 그린다. 그린 줄은 `(접두, 범위)`
  마다 든다. 결정 칸은 `n = by[s] - pby[s]`, 내 차례는 `by[s]`, 권한은 `permask.waiting` 행의 `scope`, 머지는 줄 키로 거른 `Lanes` 다. 숫자는 기억한 값(`ui.scope()`)만 따르고 `?repo=` 를 따르지 않는다.
- **첫 칸 `scope`**(`CELLS` 맨 앞, `desk.BAR["me"]` 맨 앞·`_BAR_FRONT` 라 탭 단추 앞에 선다)는 이름(`scope.name`)에 저장소를 고른 동안 「· 다른 n」(못 셈 「?」)과 다른 범위의 「<이름> 문제 n」·「<이름> 줄 정지」를 붙인다.
  `data-scope-open` 이 달려 누르면 고르개 판이고 스크립트가 없으면 `/repos` 다. 잠시 보기 중의 「· 이 화면만 X」는 서버가 아니라 `web/statusbar.js` `peekMark` 가 앞 칸 문서의 `<html data-peek>` 로 잇는다
  (`bar.repeek`, `web/desk.js` 그리기 끝). 머지 칸은 선 줄이 있으면 `report_problem` 아이콘에 「전체」에서 「머지 · <줄> 줄 정지」·범위를 고르면 「머지 정지」이고, 범위 밖 줄의 정지는 첫 칸이 말한다.
- **「결정」과 「내 차례」는 메뉴 숫자의 값 그대로다**(`menucount.Counter.view`). 판의 행은 이슈 화면의 차례이고, 화면의 접이에 든 행은 접이 차례로 뒤에 선다
  (`menucount._fold`). 여기서 따로 세면 메뉴와 표시줄이 다른 수를 말한다.
- **`asks` 는 답할 결정이나 질문 카드가 있는 이슈 번호다.** 줄에는 안 그리고 셸이 탭의 「답할 것」에 쓴다(`wdDesk.asks`, 이슈 #20088). 「결정」 칸과 같은 셈(`menucount.decision_count`)이 센 것 모두의 번호(`Tally.iids`)라
  판에 서는 앞 다섯 행보다 많을 수 있다. 빈 목록은 답할 것이 없다는 뜻이고, `null` 은 결정을 못 읽었다는 뜻이라 셸이 마지막 표시를 둔다.
- **`turns` 는 뒤에 있는 대화 칸의 신호다**(이슈 #20156 판 2). 꼴은 `{"<이슈 번호>": {"sid": 앞 8자, "state": "run"|"wait"|"halt"|"end", "n": 정수}}` 이고 산 세션이 붙은 이슈만 싣는다. 빠진 이슈는 셸이 `end` 로 읽는다. 통째로 못 지으면 `null` 이고 셸은 앞 지도를 둔다(`asks` 와 같다). 짓는 곳은 `statusbar._turns` 이고, 받는 세션은 이슈의 세션 가운데 등록부에 산 가장 새 것이고, 인계 잠금이 열려 있으면 `talkview._recv` 가 고른 세션과 종류 `relay`(`run`)다(`_head_of`). `agents` 손잡이는 콘솔이 한 줄로 꽂는다(`statusbar` 는 콘솔을 import 하지 않는다).
  - **`state` 는 대화 화면 머리와 같은 판정에서 온다**(`transcript.now_line` 의 종류를 `turn_state` 가 옮긴다). 권한 요청, 질문 카드, 답 기다림, 승인 기다림, 계정 한도는 `halt` 다. 등록부 상태로 가르면 권한 요청과 카드가 일하는 중으로 읽혀 뒤 탭에서 묻힌다. 모르는 종류는 `wait` 로 둔다. 있는 세션을 없다고(`end`) 하지 않으려는 것이다.
  - **`n` 은 대화 줄 수의 어림이다.** 받는 세션 기록에서 늘어난 뒤쪽 바이트만 읽고(`_count_of`) 사람 글, 세션 글, 도구 묶음을 한 줄씩 센다(`talk_lines`). 대화 화면을 짓는 길(`talkflow.build`)은 이슈 하나에 1.1~1.4초라 쓰지 않았다. 셸은 값 자체가 아니라 차이만 쓴다.
  - **한 이슈의 실패는 그 이슈만 접는다.** 못 지은 이슈는 앞 짓기의 값을 그대로 싣는다. 값이 아예 없으면 빼는데, 빼면 셸이 끝난 것으로 읽기 때문에 앞 값이 있으면 반드시 실어야 한다. 까닭은 저널에 `turns.<이슈>` 로 한 번만 적는다.
  - **깨진 등록부 파일은 「모른다」다.** `sessguard.registry_rows(broken=…)` 가 쓰는 중이거나 막 사라진 파일을 건너뛰었으면 그 짓기에서 빠진 이슈는 앞 값을 싣고 기억(`last`·`count`)도 둔다(`sessionchat._after_claim` 과 같은 갈래, 이슈 #1159). 빼면 셸이 `end` 로 읽고, 다음 짓기가 같은 값을 내면 `turnWhy` 가 빈 글이라 거짓 「세션이 끝났다」가 돌아올 때까지 남는다. 깨진 파일이 없는데 행이 빠졌으면 정말 끝난 것이라 뺀다.
  - **비용**은 개발 중 라이브 DB 의 읽기 전용 사본(산 세션이 붙은 이슈 17개)으로 쟀다. 처음 짓기가 0.67초(기록을 한 번 통째로 읽는다), 그 뒤는 0.10~0.16초다.
- **표지 `data-sb`** — `web/statusbar.js` 가 답을 받는 동안 모든 칸 문서의 `<html>` 에 달고, 잇달아 두 번 못 받거나, 창 폭이 768 이 안 되거나, 옮긴 경고가 설 칸(알림·세션·연결)이 줄에서 잘리면 뗀다(`fit`). 옮긴 경고를 감추는 조건은
  이 표지 하나다. 창 꼴이나 폭으로 감추면 표시줄이 죽은 창에서 경고가 어디에도 안 보인다.
- **계정 자리** — 플러그인이 `statusbar.accounts` 조각으로 `[{"name", "me", "p5", "p7", "at"}]` 를 낸다. 등록한 플러그인이 없으면 칸도 상자도 없다. 표시줄을 새로 지을 때마다
  잠금 안에서 부르므로 있는 값을 바로 내야 하고, 새로 받는 간격은 플러그인이 지킨다(계약은 `plugin_registry.FRAGMENT_SLOTS`).
- **팀 갈래 설치의 「버전」 칸은 `updateinfo.team_case` 로 고른 장면을 말한다**(이슈 #20574, `statusbar._ver_scene`·`_c_ver_team`). 받을 수 있으면 「r95 · 팀 버전 r97」(주황), 아직 못 받으면 「팀 버전 r97 아직 못 받음」(회색), 받을 수 없으면(`missing`·`mismatch`) 「팀 버전 받을 수 없음」(빨강), 앞서면 「r100 · 팀 버전 r95」(회색), 그 밖은 번호만이다. 연결 칸은 이 설치에서 `behind` 를 말하지 않고(버전 칸이 맡는다), `token` 의 링크는 `/team` 이 아니라 `/update` 다. 저장값만 읽고 망에 닿지 않는다.
- **연결 칸은 세 쪽을 따로 읽는다** — 팀 판, 팀 맞추기, 도메인으로 열기. 한쪽의 예외는 그 줄만 「못 읽음」이고 나머지 경고는 그대로 선다(`_readable`). 화면 머리의 팀 띠를 감춘 때라
  한쪽의 실패가 칸을 통째로 ○ 로 만들면 팀 경고를 말하는 곳이 없다.
- **폰 ＋ 단추의 부하**(이슈 #20679·#20848)는 새 되풀이 요청 없이 `/menu-counts` 의 `load` 로 간다. `statusbar.phone_load(sampler, now)` 가 `box()`·`box_name()` 만 불러
  `{"box", "cores", "l": [1·5·15분], "lv", "o": [[열쇠, 이름, 값, 정도]]}` 를 짓고(부하를 못 얻으면 `cores`·`l`·`lv` 대신 `"fail": [낱말, 까닭]`) 라우트가 얹는다. 링크 표로 온 요청에는 열쇠가 없다.
  일을 받는 다른 PC 가 있으면 `pcs` 에 `far_boxes(now, parted=True)` 의 것이 `{"n", "l", "c", "lv", "o"}` 나 `{"n", "why"}` 로 하나씩 서고, 참일 때만 `s`(띠에 선다)·`run`(무거운 시험만 받는 PC)·`out`(빼 둔 PC)이 1 로 붙는다. 띠에 서는지는 `_standing`, 시험만 받는 PC 인지는 `_run_pc` 가 가른다.
  데스크톱 칸과 판은 `parted` 없이 불러 빼 둔 PC 를 안 받는다. `far_boxes` 는 이어진 PC 가 없어도 `pcs.json` 을 읽는다. 폰은 다시 판정하지 않는다. `GET /issues/load?users=1` 은 `perf_view.load_users` 의 `use`(지금 쓰는 코어, 모르면 null)와 `top`(이슈·이슈 없는 세션·공유 데몬·번호 모르는 게이트 가운데 많은 순 둘, 0.3코어 밑 뺌)을
  더한다(`issueload` 가 아니라 `perf_view` 인 것은 순환 import 때문이다). 설정 `fab.load`(일곱 값, `ui.FAB_LOADS`)·`fab.breath`·`fab.users`·`fab.pcs`(`ui.FAB_PCS`)는 `phoneslot.warm` → `ui.set_fab` 캐시 → `ui.fab_shell()` 이고 짓기 ctx 의 `shell.fab` 이 실어 나른다. 띠의 두 요소는 `ui.loadstrip_html()` 이 지어 단계 껍데기(`stageshell`)와 끈 폰 문서(`ui.fab_html` 끝)가 같은 글자를 싣는다.
- **시험** — `tests/test_boxstat.py`(가짜 `/proc`), `tests/test_statusbar.py`(문턱, 칸과 판, 실패, 라우트), `tests/test_statusbar_js.py`(순수 판정은 node),
  `tests/live/statusbar.mjs`(여닫기, 갱신, 폭과 테마, 옮긴 경고, 키 `s` — 사본 콘솔과 실제 Chrome). 다른 PC 의 값은 `tests/test_pcperf.py`(같은 글을 두 수집기에 먹여 값 견주기, 5초 칸 채움, 가림)와 `tests/test_pcs_sampler.py`(두 회차)가 잰다. 성능 탭은 `tests/test_perf_view.py`(JSON 꼴, 상태 셋, PC 줄 상태 넷,
  질의 접기, 표, 가린 명령줄, 탭 줄, 라우트), `tests/test_perf_js.py`(그리기의 순수 부분은 node), `tests/live/perf.mjs`(세 폭과 두 테마 캡처, 짜임, 키만으로,
  막 뜬 때와 수집기 멈춤, 폰 시트, 점검 탭 두 열 — 사본 콘솔과 실제 Chrome)다.

## 업데이트 읽기(`updateinfo.py`)

이 관제소가 어느 버전인지, 최신이 무엇인지, 어떤 이슈가 들어와 있는지를 읽는다(이슈 #20310). 정본은 설계서 `specs/2026-12-11-20253-pan4-update.md` 3·4·6절이고, 화면(`/update`·상태 표시줄 「버전」 칸)은 이 모듈의 값을 그리기만 한다.

- **갈래는 배포 자리(`deploymark.deploy_dir()`) 하나로 가른다.** `release.json` 이 있으면 공개 설치, 없고 `DEPLOYED_FROM` 이 있으면 작성자 관제소, 둘 다 없으면 버전 모름이다. 팀 연결은 사이트 설정 `[team] url` 로 따로 잰다(`branch()` 의 `team`).
- **(A)의 「배포 전」은 `/merge` 알약과 같은 함수로 센다.** `author_pending` 이 `merge_queue.deploy_probe`(최근 `DEPLOY_PROBE` 30건 창)를 그대로 불러, 두 화면이 같은 수를 말한다. 창 30건이 모두 배포 전이고 그 밖에도 머지가 있으면 `over` 가 참이다(「30건 넘음」). 저장소 키는 `config.SELF_REPO` 에서 온다.
- **망에 닿는 곳은 `check_now` 하나다.** 공개 설치에서만 `install.json` `src` 클론에 `git fetch --tags --quiet origin`(20초)을 치고, 가장 큰 `r<n>` 과 그 태그의 `release-notes.json` 을 `update/check.json`(`latest`·`notes`·`at`·`error`·`ok_at`)에 원자 쓰기로 둔다. 실패하면 `error` 와 `at` 만 고치고 마지막으로 안 최신은 그대로 둔다. 둘이 동시에 확인하면 뒤쪽은 기다리지 않고 저장값을 낸다(`update/check.lock`). 작성자 관제소의 확인은 로컬 다시 읽기라 아무것도 쓰지 않는다.
- **저절로 확인은 핵심 tick 일 `update_check` 다.** `tick_check` 는 공개 설치이고 `update.auto_check` 가 켜져 있고 `check.json` 의 `at` 이 `update.check_every` 분(10~1440 으로 다시 묶는다)보다 오래됐을 때만 fetch 한다. 끄면 망에 닿지 않는다. 던지지 않고 실패는 stderr 한 줄이다. 화면을 열 때는 `cached_or_check` 가 10분 안의 저장값을 쓴다.
- **저절로 깔기는 핵심 tick 의 맨 끝 일 `auto_update` 다**(이슈 #20877, `autoupdate.py`). 켜 둔 관제소는 `update.auto_check` 를 꺼도 시간대 안에서는 확인한다.
- **기록.** 작성자 관제소는 tracker `merge_request`(관제소 저장소, merged)를 배포 표로 갈라 이슈 하나 한 줄로 묶는다(머지가 여럿이면 `more`, 섞이면 `partial`). 「배포 전」 묶음이 먼저이고 그 뒤로 머지 날짜마다 묶으며, 묶음 머리에 그날 발행 클론의 가장 큰 발행 번호를 붙인다. 공개 설치는 발행마다 묶는다. 기록은 설치된 트리의 `release-notes.json` 과 확인이 받은 최신 태그의 기록을 합친 것이다. 기록이 없는 옛 발행은 `notes` 가 거짓이고 발행 날짜, 원본 sha, 공개 저장소 주소만 준다(판단 28 꼴). 팀 번호대(`team.ranges` 의 issue 칸) 이슈 줄에는 `team` 이 참이다.
- **팀 갈래의 확인은 팀 서버에 먼저 묻는다**(이슈 #20574, `_check_team`·`team_look`). 순서는 묻기 → 서버가 답하면 새 값, 안 닿거나(`down`) 토큰이 폐기되면(`token`) 앞에서 안 번호·커밋·`own`·`known_at` 을 지키고 실패만 적는다(`none` 은 번호를 비운다) → 클론이 있고 `token` 이 아니면 fetch 와 견주기(팀 버전이 더 높을 때만 `take` 를 채운다) → 한 번에 쓴다. `check.json` 은 `channel`(`team`|`public`)과 `team` 칸(`commit`·`own`·`known_at`·`server`·`server_error`·`take`·`take_error`·`public_commit`)을 더 들고, 저장된 `channel` 이 지금 갈래와 다르면(합류·떠난 뒤) `read_check` 가 빈 꼴을 낸다 — 옛 최신을 믿지 않는다. `wait=True` 는 확인 잠금을 60초까지 기다린다. `note_installed` 는 팀 갈래에서 아무것도 고치지 않는다.
- **팀 갈래의 기록은 `max(지금 번호, 팀 버전)` 까지만 안다**(`history_public`). 공개 저장소에 더 새 발행이 있어도 싣지 않고, 이 관제소가 팀 버전보다 앞서 있으면 묶음에 `ahead` 칸이 선다.
- **화면을 거드는 로컬 읽기 둘.** `commit_at(클론, ref)`(커밋 시각 — `/update` main 줄)과 `full_sha(클론, ref)`(짧은 sha·태그 → 전체 sha — (A) 공개 발행 축을 `deploymark.deployed_split` 으로 가를 때)이다. 둘 다 망에 닿지 않는다(이슈 #20310 작업 나).

## 팀 버전 받기(`teamtake.py`, `bin/install --update`)

팀에 든 공개 설치(설치 기록의 갈래 `team`, 이슈 #20574)는 공개 저장소의 최신이 아니라 팀 서버가 알려 준 팀 버전까지만 받는다. 코드는 여전히 공개 저장소의 태그로 오므로 받기 전에 그 태그의 커밋이 서버가 알려 준 커밋과 같은지 본다. 설계서는 `specs/2026-12-20-team-install-20569-design.md` 6.3절이다.

- **길은 둘이고 같은 모듈을 쓴다.** 화면의 「지금 업데이트」(실행기 `updaterun._team_receive`)와 손 명령 `bin/install --update`(`update_prepare` → `teamtake.py update`)다. 실행기는 클론을 옮긴 뒤 설치에 `WD_UPDATE_TAKEN=<번호>` 로 알리고, `bin/install` 은 클론의 `release.json` 번호가 그 값과 같으면 서버에 다시 묻지 않는다(다르면 멈춘다). 손 명령은 스스로 묻고 옮긴 뒤 `WD_INSTALL_RESTARTED=1 WD_UPDATE_TAKEN=<번호>` 로 새 파일을 `exec` 한다. 두 번째에 또 옮기면 멈춘다.
- **옮긴 뒤에는 이 파일(`teamtake.py`·`updaterun.py`·`bin/install`)이 다른 버전이 된다.** 함수 안 `import` 가 새 버전을 싣고 bash 는 파일을 조금씩 읽어 가므로, 옮기기 전에 쓸 모듈(`merge_worker`·`teamtake`·`installjoin`)을 싣고 `bin/install` 은 함수 하나 안에서 부르기부터 `exec` 까지 끝낸다(`join_prepare` 와 같은 꼴).
- **낮추지 않는다.** 깔린 번호가 팀 버전보다 높으면 깔린 번호를 지킨다. 팀 버전을 모르면(서버가 안 닿는데 저장된 값도 없다, 발행본이 아니다) 손 명령은 깔린 버전 그대로 이어 간다 — 멈춘 관제소를 되살리는 길이기 때문이다. 연결 토큰 폐기와 더 높은 팀 버전을 못 받는 경우(`down`·`missing`·`mismatch`)는 실패다.
- **서버가 안 닿아도 마지막으로 안 팀 버전이 더 높으면 받는다.** 앞서 안 번호와 커밋(`known_at`)을 쓰고 공개 저장소와의 견주기가 지킨다.
- **git 클론이 아니면 옮기지 않는다.** 클론에 고친 추적 파일이 있으면 `installjoin._refuse_dirty` 가 거절한다.
- **`installjoin` 의 도우미(`_git`·`_commit`·`_refuse_dirty`·`_go_back`·`Fail`·`hide`)를 다시 쓴다.** 새로 만들지 않는다.
- **시험.** `tests/test_teamtake.py`(진짜 git 저장소를 `tmp_path` 에 만들고 서버는 `teamapi.call` 대역 — `probe` 다섯 결과, 다른 번호의 태그만 바뀐 경우, 되돌림), `tests/test_updateinfo.py`(장면표 전 줄), `tests/test_updaterun.py`·`tests/test_install.py`(실행기 받기 갈래와 `--update` 의 팀 길), `tests/test_update_page.py`·`tests/test_update_team.py`(장면마다 머리·단추·띠).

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

## `issuegraph.py`

설계는 `specs/2026-12-29-issue-around-20806-design.md` 2절이다. 새 표는 없다.

- 이음은 이어 생김(부모 칸, 없으면 `from_id`), 큰 창에서 나옴, 요건, 선행(`issue_dep`), 언급(`#번호`) 다섯이다. 이어 생김은 `workspan._climb` 과 같은 규칙이라
  부모 칸이 있으면 그 행이 없어도 `from_id` 로 건너가지 않는다. 팀으로 올려 봉한 옛 번호는 점이 아니고 새 번호로 돌린다(`migrate_map` 의 `kind='seal'`).
- **두 길이 같은 이음을 본다.** `load` 는 전부 읽어 `Graph` 를 만들고, `worth` 는 이슈 상세를 그릴 때마다 불려서 색인이 있는 칸만 묻고 본문은 읽지 않는다.
  이음 규칙을 고치면 둘 다 고친다. `tests/test_issuegraph.py` 가 견준다.
- **언급 캐시.** 그림은 화면이 옮길 때마다 다시 읽는데 모든 이슈의 본문을 읽고 `#번호` 를 뽑는 일이 가장 비싸다. 그래서 프로세스 안에 이슈마다
  `(updated, 적은 번호들)` 을 들고 `updated` 가 바뀐 이슈의 본문만 다시 읽는다. DB 파일이 바뀌면 버린다. 운영은 GIL 없는 파이썬이라 한번 내건 dict 는
  고치지 않고 통째로 갈아 끼우고, 본문은 들지 않는다.
- 읽기는 `issue_live` 로 한다(조각이 빠진다). 새 읽기 함수를 더하면 `tests/test_inbox_leak.py` 의 목록에 올린다.
- 「최근 2주」의 규칙은 `specs/2026-12-30-issue-river-20806-design.md` 2절이다. 무엇을 세나는 `counted` 한 곳이 말하고 `river`, `span`, 그 화면의 찾기가 이것을 쓴다. `span` 은 날(`datetime.date`)을 주고받고 글로 바꾸는 것은 `river_page` 다. `river` 의 상한 `RIVER_MAX`(1,000)는 `nodes` 에만 걸리고 날마다의 수는 모두 센 값이다.
- 이 화면의 「큰 창」은 둘로 갈린다. 조수·임시 조수와 대화는 세지 않지만 기술지원과 조정 이슈는 센다. 양쪽(`side`)은 처음 만나는 큰 창이 조수인가로 가르며, 큰 창의 판정 `tracker.is_hub` 와 조수의 판정 `secretary_ledger.is_any` 를 섞지 않는다.

## `around_page.py`

`console.py` 의 `/issues/` 갈래가 `page_reply`·`json_reply` 를 부른다. 주소와 답은 [`console-screens.md`](console-screens.md) 「이슈 둘레」에 있다.

- 읽어 둔 그림은 3초(`KEEP_S`) 동안 함께 쓴다. 화면이 옮길 때와 미리 받을 때 잇달아 묻기 때문이다. `graph` 와 `open_db` 는 `river_page`, `map_page` 도 쓴다. 함께 온 요청은 락 앞에서 기다려 한 번의 읽기를
  나눠 갖고, 실패도 함께 받는다(`Unread`). 실패는 글로만 적는다 — 예외 객체를 남기면 역추적이 읽던 프레임을 붙든다.
- 쪽에 싣는 첫 둘레는 `<` 를 모두 `\u003c` 로 바꾼다. 제목이 `</script>` 를 닫지 못하게 하는 것이다.
- 「이슈 찾기」, 「전체 보기」, 「모두 펼치기」 단추는 서버가 세우고(`ACTS`), 데스크톱은 화면 스크립트가 그림 위 줄로 옮기고 폰은 ＋ 메뉴가 대신 누른다.
- 트래커는 읽기 전용 연결로만 연다. 시험은 `forget()` 으로 읽어 둔 것을 버린다(`tests/test_around_page.py`).

## `web/graphkit.js`

API 의 정본은 파일 머리말이다. 손님은 「이슈 둘레」, 「최근 2주」, 「전체 지도」다. 그래서 한 화면에만 맞는 것은 넣지 않는다.
점과 선(`lines`·`dots`)은 「전체 지도」가 쓴다. 시안의 바탕 가운데 `labels`·`inLabels`·`regions`·`keys` 와 전체 제목 찾기는 아직 안 옮겼다.

- **카드와 찾기 칸이 떠 있으면 기록이 얽힌다.** 칸을 쌓거나 `history.back()` 하기 전에 `GK.leave(fn)` 으로 감싸고, 쌓을 때는 `GK.state.push` 를 쓴다.
- **화면이 카드 밑에 제 것(벌린 하루, 편 목록)을 띄우면 `GK.layer` 로 같은 더미에 얹는다.** 폰의 뒤로와 Esc 의 차례, 닫힌 뒤의 주소를 바탕이 맡는다.
  주소대로 다시 여는 화면은 카드와 층에 `stay` 를 함께 켠다. 안 켜면 「이슈 열기」를 누르는 것이 카드와 층을 닫아, 돌아왔을 때 고른 것이 없다.
- 주소대로 열어 둔 층은 첫 누름 뒤에 기록 칸을 쌓는다. 누름 없이 쌓은 칸은 브라우저의 뒤로가 모두 건너뛴다. Playwright 의 `goBack` 은 건너뛰지 않아
  이것을 못 본다. 창을 띄운 Chromium 에서 도구 줄의 뒤로를 눌러야 보인다.
- **`onRest` 와 `over` 는 `GK.Stage` 가 돌아오기 전에도 온다.** 받는 쪽이 `S` 나 제 자료를 그냥 읽으면 스크립트가 멎고 그림이 빈 채로 남는다.
- 폰 껍데기에 덮인 무대는 0×0 이다. 그때의 `fly`·`fit` 은 버려지고 `jump` 는 기억했다가 크기가 생기면 옮긴다.
- 왼쪽 가장자리에서 시작한 누름(`ev.wdStageEdge`)은 껍데기의 뒤로라 받지 않는다. 두 손가락이 관제소 글자 크기를 바꾸지 않는 것은 `web/view.js` 의
  `OWN` 이 `.gk-stage` 를 빼 두어서다.
- 폰에서 ＋ 단추가 카드를 덮으면 카드의 오른쪽 안쪽을 비운다(`clearPlus`).
- 상자(`el`) 없는 층은 닫힐 때 초점을 안 옮긴다. 가진 적이 없는데 옮기면 손대지 않은 그림에 고리가 선다.
- 날아갈 데가 반 px 안이면 비행을 안 세우고 바로 놓는다.
- 화면을 채우는 높이의 바닥은 160px 다(`around.js`·`river.js`·`map.js` 의 채우기). 전에는 200px 였다.
- 카드를 밀어 내리는 동안에는 `touchmove` 를 막는다. 안 막으면 쪽이 함께 구른다.
- 시험은 `tests/test_graphkit_js.py` 다.

## `web/around_layout.js`

DOM 을 모른다. 그래서 `tests/test_around_layout_js.py` 가 node 로 잰다. 자리는 글자 크기 1배일 때의 px 이고, 화면 폭과 누르는 줄 높이를 배율로 나눠 넘긴 뒤
나온 자리에 배율을 곱해 그린다. 차례는 `read`(답) → `layout` → `aim`(처음 카메라) → `survey`(이름과 누르는 자리, 화면 밖 수) → 그리기다.
접기가 나무를 고쳐 적으므로 다시 배치할 때마다 `read` 부터 새로 한다. 글 폭은 부르는 쪽이 재는 함수를 넘긴다(`AroundLayout.text`).

## `web/around.js`

화면의 동작은 [`console-screens.md`](console-screens.md) 「이슈 둘레」에 있다. 고칠 때 걸리는 것만 적는다.

- **기록은 `trail` 한 곳만 만진다.** 규칙 일곱이 그 머리 주석에 있다. 못 받은 이슈의 칸은 우리 칸이 맨 위일 때만 걷고, ＋ 메뉴나 시트의 칸이 위에 있으면
  적어 두었다가 걷는다. 지금 칸에 카메라와 펼침을 적는 것은 읽는 중이 아니고 그 칸이 그려진 이슈의 것일 때뿐이다(`onRest`·`press`·`toggle`).
- **폰 껍데기에서는 새로 고치면 이 쪽이 쌓은 칸이 사라진다.** 뒤로는 이슈 화면으로 가고, 그래서 뒤로 단추의 이름은 깊이가 0 이면 부모를 말한다.
- 그림의 링크 목록은 `<nav>` 가 아니라 `<div role="navigation">` 이다. `web/shell.css` 의 `nav` 규칙이 데스크톱에서 감춰 Tab 이 닿지 않는다.
- `document.title` 은 앞에 콘솔 이름이 붙어 「관제소 · #번호 둘레」다. `^#` 로 건 정규식은 맞지 않는다.
- 무대 높이가 몇 px 만 바뀌어도 다시 세운다. 사람이 옮겨 놓은 카메라는 지키고, 처음 자리에 있었으면 새 배치의 처음 자리로 간다(`standAgain`).
- 쪽이 `body` 바로 밑에 세우는 뿌리는 `max-width:none` 이어야 한다. 셸 CSS 가 그 자리의 div 를 1200px 로 자른다(`web/around.css`).
- 시험은 `tests/test_around_js.py` 와 라이브 `tests/live/around.mjs`(그림)·`tests/live/around-back.mjs`(뒤로와 기록)다.

## `river_page.py`

`console.py` 의 `/river`·`/river/data` 갈래가 `page_reply`·`json_reply` 를 부른다. 주소와 답은 [`console-screens.md`](console-screens.md) 「최근 2주」에 있다.

- 읽어 둔 그림은 `around_page.graph` 로 「이슈 둘레」와 나눠 쓴다. 보는 저장소의 번호 집합(`repos.scope_ids`)과 설정 `river.big_min` 은 요청마다 읽는다.
- 「지금」은 답 하나에 한 번만 읽는다. 자정을 걸친 답이 두 날을 섞지 않게 하는 것이다. 시험은 `clock` 을 바꾼다.
- 뒤 두 주가 지금의 두 주면 `next` 는 날짜가 아니라 `"now"` 다. 지금의 두 주는 날이 가면 첫날이 달라지기 때문이다.
- 쪽에 싣는 첫 답은 `<` 를 모두 `\u003c` 로 바꾼다. 화면에 넘기는 주소(`data-cfg`)에는 잠시 보기 `repo=` 가 실릴 수 있어 화면은 인자를 `URL` 로 더한다.
- 시험은 `tests/test_river_page.py` 다.

## `web/river_layout.js`

DOM 을 모른다. 그래서 `tests/test_river_layout_js.py` 가 node 로 잰다. 쓰는 법은 파일 머리말이 정본이다. 차례는 `model`(답 하나에 한 번, 화면 크기와 상관없다) → `text`(글 폭 재는 함수를 넘긴다) → `layout` → `names`·`axis` 다. 자리는 글자 크기 1배일 때의 px 다.

- 부모가 돌고 도는 무리에는 처음 이슈가 없어 갈래가 서지 않는다. `cutLoops` 가 고리마다 가장 먼저 난 이슈를 처음으로 삼아 끊는다. 이것이 없으면 그런 무리 하나에 그림 전체가 안 그려진다.
- 상한에 걸린 답(`cut > 0`)에서는 부모가 빠진 이슈도 그림 밖에서 온 것으로 보여 점선이 선다. 부모가 난 때를 몰라 두 주 앞의 것과 가를 수 없다.
- 제목을 줄일 때는 글자(code point) 단위로 자른다. UTF-16 칸으로 자르면 이모지가 반으로 갈린다.
- 눕힌 그림의 날 이름은 가장 좁은 온 날에 맞춰 모두 같은 꼴로 줄인다. 오늘의 칸은 짧아 글을 오른쪽으로 비키고, 그래도 닿으면 앞의 글이 물러선다.

## `web/river.js`

화면의 동작은 [`console-screens.md`](console-screens.md) 「최근 2주」에 있다. 고칠 때 걸리는 것만 적는다.

- **자리는 둘이다.** 셈의 자리는 글자 크기 1배의 px 이고 무대의 세계는 거기에 `GK.uz()` 를 곱한 것이다. 주소의 `c` 는 셈의 자리다. 그림은 바탕(`draw`: 물, 줄, 점, 이름)과 얇은 판(`over`: 고른 이슈의 길, 날 이름, 마우스를 올린 점)에 나눠 선다.
- **무대를 세우기 전에 높이를 채운다**(`fillDown`). 뒤에 키우면 새로 고치거나 이슈에 갔다 올 때마다 주소에서 온 자리가 아래로 밀린다.
- **크기가 바뀌면 무대가 먼저 카메라를 제 울타리로 당긴다.** 그래서 다시 세울 때는 지금 카메라가 아니라 마지막으로 본 자리(`remember`)에서 옮긴다.
- **폰 껍데기에 덮인 면은 0×0 이다.** 그때 온 볼 자리는 `wanted` 에 두었다가 크기가 서면 쓴다.
- **카드와 층에 `stay` 를 함께 켠다.** 안 켜면 「이슈 열기」로 떠날 때 고른 이슈와 벌린 날이 주소에서 지워진다.
- **주소를 먼저 고치고 층을 연다**(`show` 의 `writeShown`). 층이 기록 칸을 쌓은 뒤에 고치면 밑의 칸에 옛 주소가 남는다. 두 주를 옮기는 것은 늘 지금 칸을 고쳐 적는다.
- **나중에 한 일이 이긴다.** `turn`·`pick` 은 받는 중인 것을 그만두고(`stopLoading`), 늦게 온 답은 버린다. 같은 것을 함께 물으면 한 번만 받는다(`windows.load`).
- **새 답은 손이 떨어지고 움직임이 멎은 뒤에 간다**(`swapIn`). 보는 사이에 팀 번호를 받아 번호가 바뀐 이슈는 난 때로 새 번호를 찾는다(`successor`).
- **키는 창 잡기 단계에서 받는다.** `web/keys.js` 가 `/` 를 먼저 먹기 때문이다.
- 글 폭을 재는 캔버스는 문서에 붙인다. 떼어 둔 캔버스는 문서의 언어를 몰라 그리는 것과 다른 글꼴로 잰다.
- 시험은 `tests/test_river_js.py` 와 라이브 `tests/live/river.mjs`(그림)·`tests/live/river-back.mjs`(옮기기와 뒤로)다.

## `issuemap.py`

DB 를 모르고 `issuegraph.Graph` 만 받는다. 배치는 `settle`(어제의 `body` 로 오늘의 `body`)과 `words` 를, 쪽은 `seat`(지금 이슈마다 번호, 자리, 곳)과 `corner` 를 부른다. 규칙은 설계서 2, 3절이다.

- **같은 그림과 같은 어제면 답이 같아야 한다.** 늘 번호 차례로 돌고 난수는 번호를 씨앗으로 쓴다. set 을 그대로 돌면 배치마다 자리가 달라진다.
- **나누기는 멎을 때까지 되풀이한다**(`_partition`, 상한 `_REST_ROUNDS`). 덜 멎은 채 적으면 다음 날 바뀐 것이 없어도 점이 다른 곳으로 옮긴다.
- `VERSION` 을 올리면 어제를 버리고 처음부터 셈한다. 곳 번호가 새로 서서 옛 AI 이름도 떨어진다.
- 이름이 서는 곳의 크기는 `body["least"]` 에 적고 `seat` 은 그것만 본다. 설정을 바꾼 날에도 세는 것과 그린 것이 어긋나지 않는다.
- 상태는 저장하지 않는다. `seat` 이 지금 상태를 본다. 다시 연 이슈가 이름 없는 덩이나 흩은 자리에 있으면 안 든 이슈의 칸으로 옮기고, 이름 있는 곳의 점은 그대로 둔다.
- 시험은 `tests/test_issuemap.py` 다.

## `issuemap_shape.py`

그림도 저장 꼴도 모르고 점과 원의 좌표만 다룬다. 힘의 숫자들은 이론에서 나온 값이 아니라 시안에서 옮긴 것이다.

- **하루 상한은 `_IN_STEP`(곳 안)과 `_OUT_STEP`(곳째)이다.** 정수 반올림 몫 1 을 뺀 값이라 둘을 더해도 100 을 안 넘는다(길이라 지름을 따라 바뀌지 않는다. 지름의 60분의 1 안인 것은 6,000 이상일 때고, 실자료는 7,000쯤이다. 지도가 작던 때에는 하루 한두 점이 그 60분의 1 을 3% 넘었다). 이 둘을 키우면 「점이 크게 튀지 않는다」가 깨진다.
- 새로 든 이슈가 없는 곳은 모양을 다시 잡지 않고 겹친 데만 푼다(`next_shape`). 같은 곳을 날마다 오므리면 점이 흘러간다.

## `issuemap_job.py`

- `map_day` 는 하루 한 행이고 자리(`body`)와 이름(`names`)이 칸을 따로 쓴다. `write_day` 는 쓰기 잠금을 쥔 뒤 마지막 행의 이름을 다시 읽는다. 셈하는 사이에 이름 짓기가 쓴 것을 덮지 않으려는 것이다. `write_names` 는 좌표를 건드리지 않는다.
- 14일(`KEEP_DAYS`) 지난 행과 그날보다 뒤인 행을 지운다. 시계가 한 번 앞선 행이 남으면 지도가 거기서 멈춘다.
- 셈은 거래 밖에서 한다. 처음 셈이 지금 규모에서 11초, 이슈 10,000건이면 CPU 64초라 콘솔의 쓰기를 세우면 안 된다. 배치 유닛의 상한이 3분이라 바쁜 머신의 큰 콘솔은 처음 한 번이 끊길 수 있다.
- 이력의 한 줄은 점의 수, 옮긴 거리의 가운데값, 95%, 최대, 곳이 바뀐 점, 이름이 필요한 곳이다(`_line`).
- `run_layout` 은 읽기 연결로 읽는다. `map_day` 가 아직 없는 DB 사본에서 손으로 잴 때는 `tracker.connect()` 를 먼저 한 번 부른다.
- 시험은 `tests/test_issuemap_job.py` 다.

## `issuemap_names.py`

- 부모(`run_batch`)는 `issuemap_job.needing` 의 수만 보고 자식을 유닛 `watchdog-map-names` 로 떼어 띄운다. 자식은 부름 동안 DB 연결을 들지 않는다. 자식의 말은 `~/.watchdog/map-names.log` 에, 결과 한 줄은 배치 이력에 남는다. 시한(`RUNTIME_MAX_SEC`)에 죽은 자식은 「짓기 시작했다」 줄만 남긴다.
- **제목이 모델로 나간다.** `_sendable` 이 분류(`issue_triage`)가 빼는 것을 똑같이 뺀다. 읽기를 더하면 `tests/test_inbox_leak.py` 의 목록에 올린다.
- 이름을 하나라도 적은 날은 다시 부르지 않는다. 못 지은 날은 흔적이 없어 사람이 누르면 다시 부른다.
- 작업자 PC 에 일을 보내는 길은 `errand.py` 의 `names` 다. 작업자의 코드가 낡으면 그 까닭을 이력에 적고 낱말 이름으로 둔다.
- 무엇이 나가는지 손으로 볼 때는 `name_places(run=…)` 에 `_run` 을 감싼 것을 넘긴다. 시험은 루트 conftest 가 진짜 부름과 유닛을 막는다(`tests/test_issuemap_names.py`).

## `map_page.py`

`console.py` 의 `/map`·`/map/data` 갈래가 `page_reply`·`json_reply` 를 부른다. 주소와 답은 [`console-screens.md`](console-screens.md) 「전체 지도」에 있다.

- 읽어 둔 그림은 `around_page.graph` 로 「이슈 둘레」, 「최근 2주」와 나눠 쓴다. 보는 저장소와 `map_day` 의 마지막 행은 요청마다 읽는다. 저장 꼴의 판이 다른 행은 없는 것으로 낸다.
- `TITLE_AT`(14)은 `web/map_layout.js` 가 첫 그림에서 제목을 세우는 이웃 수와 같아야 한다. 한쪽만 바꾸면 이름 설 점의 제목이 비거나 쪽이 무거워진다.
- 쪽에 싣는 첫 답은 `<` 를 모두 `\u003c` 로 바꾼다. 화면에 넘기는 `data` 주소에는 잠시 보기 `repo=` 가 실릴 수 있어 화면은 인자를 `URL` 로 더한다.
- 「지금 셈하기」는 배치의 「지금 실행」 주소에 `back=/map` 을 보낸다. `batch.safe_back` 이 접두 없는 그 글만 받는다.
- 시험은 `tests/test_map_page.py` 다.

## `web/map_layout.js`

DOM 을 모른다. 그래서 `tests/test_map_layout_js.py` 가 node 로 잰다. 쓰는 법과 단위는 파일 머리말이 정본이다.

- 없는 번호를 넣으면 오류가 나는 함수가 있다(`radius`, `tone`, `toIssue`, `toPlace`, `stays`). 주소에서 온 값은 `model.get`, `model.placeOf` 로 먼저 묻는다.
- 되감기의 수는 `dayEnd` 한 규칙이다. 「그날 있었나」는 `there` 하나만 쓴다. 따로 셈하면 점, 띠, 이름의 수가 갈린다.
- 이름 놓기에 `draw` 의 v 를 넣지 않는다. 화면보다 넓은 바탕의 자리라 이름이 어긋난다.

## `web/map.js`

화면의 동작은 [`console-screens.md`](console-screens.md) 「전체 지도」에 있다. 고칠 때 걸리는 것만 적는다.

- **판은 둘이다.** 바탕(`draw`: 선과 점)은 고른 것과 상관없이 늘 같고, 막과 도드라진 점, 이름, 되감은 그림은 얇은 판(`over`)이 그린다. 이름은 그림이 멎었을 때 놓고 움직이는 동안은 제 점에 붙어 간다.
- **`over` 의 참은 「한 장 더」다.** 실제로 움직이는 것이 있을 때만 낸다. 늘 내면 가만히 둔 폰이 계속 일한다.
- **화면이 스스로 옮기는 것은 `send` 로 띄운다.** `flying` 표가 남으면 키로 옮긴 것도 화면이 옮긴 것으로 읽혀, 카드를 닫을 때 고르기 전 자리로 튀고 움직이는 동안 이름을 다시 놓지 않는다.
- **층의 차례는 곳, 되감기, 고르기와 카드다**(`inside`, `rewound`, `choosing`). 카드가 서기 전에도 뒤로가 고른 것을 물리게 층을 먼저 세운다.
- **되감기의 끝난 점은 그림보다 넓게 구운 판(`film`)이다.** 끌 때는 옮겨 붙이고 둘레를 다 썼을 때만 다시 굽는다. 프레임마다 다 그리면 끄는 손이 멈칫한다.
- **이름의 자리는 놓은 차례에 달렸다.** 하나씩 선 이름을 한꺼번에 다시 놓으면 몇 개가 딴 자리에 서거나 빠진다. 그래서 되감기를 켤 때와 쪽을 떠날 때의 이름을 `kept` 에 들어 두고, 같은 답을 같은 크기와 카메라로 다시 볼 때 거기서부터 놓는다. 폰 껍데기는 쪽을 버리지 않고 덮기만 해 `pagehide` 가 오지 않으니 `visibilitychange` 도 듣는다. 버려지는 쪽은 `sessionStorage` 의 `wd:map-names:<경로>` 에 제목 없이 적는다.
- **누름의 차례는 `under` 에 있다.** 곳에 다가갔거나 고른 것이 있으면 그려진 글자가 점보다 먼저다. 눈에 보이는 것을 누른 것으로 친다.
- CSS 의 뿌리 클래스는 `imap` 이다. `mp` 는 머지 화면의 패널이 쓴다. id 와 `data-pact` 는 `mp-` 다.
- 키는 창 잡기 단계에서 받는다. `web/keys.js` 가 `/` 를 먼저 먹기 때문이다.
- 시험은 `tests/test_map_js.py` 와 라이브 `tests/live/map.mjs`·`tests/live/map-back.mjs` 다.

## `web/issuewin.js` 가 지나온 칸

이슈 창 안에서 이슈와 둘레 그림 사이, 그림의 가운데 사이를 옮기면 iframe 에 기록 칸이 쌓인다. 목록 문서를 새로 고치면 iframe 이 새것이라 그 칸들은 눌러도
아무 일 없는 자리가 된다. 그래서 창은 지나온 칸의 주소와 `history.state` 를 닫을 때 초점이 돌아갈 행의 번호와 함께 `sessionStorage` `wd.iw.at` 에 적고,
새로 선 판이 그것을 다시 쌓는다(`tread`·`retrace`). 첫 칸부터 새 기록을 시작한다. 지우는 때는 창을 닫을 때와 사람이 창을 새로 열 때이고, 새로 고쳐 되살릴
때는 지우지 않는다. 남겨 두면 메뉴로 창을 떠난 뒤의 F5 가 옛 칸 수만큼 목록 밖으로 물러설 수 있다.

## `issue_file.py`

`issue_file.py` 는 이슈 첨부 파일을 다룬다. 첨부를 내주는 방식을 바꾸려 할 때 이 절을 읽는다.

첨부는 내려받기 전용이다(octet-stream, nosniff, attachment). 임의 업로드를 콘솔 오리진에서 렌더하면, 리포트 CSP 가 막아 둔 표면이 다시 열리기 때문이다. 발사 프롬프트엔 curl 로 내려받는 절이 주입된다. 이 규칙의 유일한 예외인 썸네일 주소는 「`sessionchat.py`」 절에 있다.

## `heic.py`

`heic.py` 는 HEIC 사진을 `ffmpeg` 로 JPEG 로 바꾼다(이슈 #20889). HEIC 가 거절되거나 잘리거나 누워서 붙을 때 이 절을 읽는다.

- 부르는 자리는 `sessionchat.heif_to_jpeg` 하나다. `heif-convert` 를 먼저 해 보고, 없거나 못 바꾸면 이리로 온다. Ubuntu 는 `heif-convert` 를 깔아도 HEVC 디코더 꾸러미(`libheif-plugin-libde265`)가 따로라, 도구가 있는 것만으로는 바뀐다고 볼 수 없다.
- `ffmpeg -i in.heic o.jpg` 로 줄이지 않는다. 폰 원본은 512×512 타일을 격자로 붙인 그림인데 ffmpeg 8.0 은 타일 하나만 내고 rc 0 으로 끝난다. 그래서 상자를 직접 읽어 타일을 HEVC 줄기 하나로 잇고 `tile`·`crop`·`transpose` 로 맞춘다. 나온 크기가 상자에 적힌 크기와 다르면 버린다.
- 돌리기(`irot`)·뒤집기(`imir`)·자르기(`clap`)는 상자에 적힌 차례대로 한다. 색 프로파일은 옮기고, 찍은 곳이 들어 있을 수 있는 EXIF 는 옮기지 않는다.
- 고치면 `tests/test_heic.py` 를 돌리고, 시험 파일은 `tests/live/make-heic.py --grid 3x2 --turn 1` 로 만든다. 정답과 견주려면 디코더 꾸러미를 `apt-get download` 로 받아 임시 자리에 풀고 `LIBHEIF_PLUGIN_PATH` 로 가리킨다(설치하지 않는다).

## `imgcap.py`

`imgcap.py` 는 세션이 읽을 첨부 그림의 줄인 사본을 만든다(이슈 #20568 판 3). 세션에 그림을 건네는 새 길을 내거나 상한을 바꿀 때 이 절을 읽는다.

- 토큰은 `(가로÷28 올림)×(세로÷28 올림)` 이다. 상한(설정 `image.cap`) 안에서 비율을 지키는 가장 큰 크기를 `target` 이 고른다. 이미 작은 그림과 GIF·HEIC·못 읽는 그림은 사본이 없다.
- 부르는 자리는 넷이다. 대화 글(`sessionchat.images_block` — 대화·조수 창, 화면 보내기, 마킹, 새 대화의 첫 글), 첨부 카드를 산 세션에 넘기기(`sessionchat.files_block`), 결정 답(`decisions.answer_files_suffix`), 발사문의 첨부 절(`issue_file_view.prompt_block`). 앞의 셋은 경로를 `swap` 으로 바꾸고, 발사문은 `/issues/<id>/file/<fid>/small` 주소를 싣는다. 이 주소는 줄인 사본을 내고, 없으면 원본을 낸다.
- 사본은 세션에 건넬 때 만든다. 저장할 때가 아니라서 CLI 첨부, 팀 서버에서 받은 첨부, 전부터 있던 첨부도 같은 길을 탄다. 한 번 만든 사본은 크기가 지금 상한의 것이면 다시 쓴다.
- 자리는 `~/.watchdog/files/<이슈>/small/<첨부>`(`issue_file.small_path`)다. 첨부 폴더 밖으로 옮기지 않는다. 세션이 묻지 않고 읽는 허용 줄이 `files/**` 하나라, 밖에 두면 권한 모드가 `default`·`acceptEdits` 인 세션이 권한 창에서 멈춘다. 경로 끝이 첨부 번호여야 번호를 경로에서 읽는 자리(`plainchat._FID_RE`, `talkmedia.sent_fid`)가 그대로 읽는다. 백업(`state_backup`)은 `small` 폴더를 뺀다.
- 글 하나에 실은 그림을 새로 줄이는 시간은 다 합쳐 5초(`SWAP_BUDGET_S`)까지다. 못 마친 그림은 원본으로 간다. 마킹 보내기는 화면을 찍는 20초 뒤에 이 시간을 더 쓰고, 중계는 30초 안에 답이 시작돼야 한다.
- 프로젝트 첨부(`project_file.prompt_block`)는 줄이지 않고 원본 주소를 싣는다.
- `ffmpeg` 에는 앞 바이트로 가린 형식을 못박아 준다(`-f png_pipe` 꼴). 올린 파일이 다른 해석기를 고르지 못하게 하려는 것이다. EXIF 로 누운 사진은 픽셀을 돌려 세운다.
- 실패는 올리지 않는다. 사본을 못 만들면 원본 경로가 나가고 글은 종전과 바이트가 같다.

## `sessionchat.py`

`sessionchat.py` 는 이슈 세션 대화의 보내기·조각·지금 줄을 맡는다. 대화 면에서 발사 세션에 글과 이미지를 보내고 답을 본다. 보내기 순서, 답 조각의 stamp, 지금 줄·붙박이를 고칠 때 이 절을 읽는다.

대화 화면은 이슈의 대화 면(`/issues/<id>/talk`, `talkview.py`, 이슈 #2245)이다. 옛 패널(`render_panel`)은 정보 면 작성칸의 「세션에 보내기」 탭과 흐름 상세 패널에 서던 것인데 이슈 #2245 가 걷었다 — 붙박이 마크업은 대화 면 바닥 칸(`talkview.render_page`)으로 옮겼고, 정보 면 작성칸은 「댓글·결정 기록 · 후속 등록」 둘(기록이 기본)이며 기록 머리 아래 접이 「기록 쓰기」(`issues._composer`, 이슈 #20621)에 들고, 세션이 있으면 글 칸 아래에 「세션에 말하려면 대화 열기」 한 줄(`talkview.talk_go`)이 선다. 두 면 머리의 면 전환 `nav.faces`(`talkview.faces_nav`)가 산 표시 `data-live`(`talkview.face_live` — `live_sid` 한 판단)를 지고, 마킹(`web/mark.js`)과 띄우기 도착(`web/launch.js`)이 그것을 읽는다. 정보 면은 대화 탭 상태 한 칸(`talkview.tab_state`)을 30초마다 `GET /issues/<id>/talk/state` 로 바꾸고(`web/facetab.js`), 옛 `#sessionchat` 해시로 오면 대화 면으로 넘긴다. 옛 조각 `GET /issues/<id>/sessionchat` 은 화면 소비자가 없지만 남는다(계획 「고른 것」 1).

**화면 마킹 → 이 이슈 세션**(`send_mark`, 이슈 #1181). 마크 꼴 검사는 `inbox.parse_mark` 를 그대로 쓰고, 산 세션(`live_sid`)이 없으면 찍지 않는다. 찍을 주소는 `own_url(config.OPS_SVC_BASE, 경로)` 로 짓고 origin 이 다르면 거절한다. 캡처는 `capture_mark` 가 `diff-report/capture shot` 을 20초 상한(`CAPTURE_TIMEOUT_S`) 서브프로세스로 부른다. 선택자가 5초 안에 안 보이면 뷰포트로 대신 찍고(종료 코드 3), 실패하면 글만 보낸다. 갈래는 응답의 `shot`(`spot`·`screen`·`fallback`·`fail`)이고 글 끝 「캡처: …」 줄이 같은 말을 한다. https 콘솔은 제 인증서의 SPKI 핀(`spki_pin` — 표준 라이브러리로 DER 을 걸어 SubjectPublicKeyInfo 를 꺼낸다)을 `--trust-spki` 로 넘긴다. 운영 인증서는 번들 Chromium 이 mkcert 루트를 믿어 핀 없이도 찍히지만, 임시 PKI 사본 콘솔이나 루트를 안 믿는 머신에서도 제 키 하나만은 받게 하려는 것이다. 남의 인증서 오류는 그대로 실패다. 캡처 서브프로세스는 `run_group` 이 새 프로세스 묶음으로 띄우고 시간이 넘으면 `os.killpg` 로 묶음째 죽인다(python 밑 node·chromium 이 남지 않게). 찍은 뒤에는 `agents_again`(콘솔은 캐시를 건너뛰는 `_agents_fresh_or_none`)으로 세션이 아직 사는지 다시 보고, resume 자리는 `_no_resume` 이라 마킹은 멈춘 세션을 이어 띄우지 않는다. 흐름 화면 패널 안 자리는 `web/mark.js` 가 주소에 `#sel=issue-<번호>` 를, 선택자 앞에 그 패널 뿌리를 붙여 보낸다(`docs/console-screens.md` 「이 이슈 세션에 보내기」). 캡처 함수와 서브프로세스는 늦게 찾아(`capture=None`·`run=None`) 시험이 모듈 속성을 갈아 끼운다(`tests/test_sessionchat_mark.py`).

이슈 #769 에서 시작했고 #807 에서 전달 길을 소켓으로 바꿨다. spec 은 `specs/2026-09-30-issue-session-socket-chat-design.md`, 계획은 `plans/2026-09-30-issue-session-socket-chat.md` 다. 옛 우편함 판은 `specs/2026-09-25-issue-session-chat-design.md` 에 있다.

### 보내기 순서

보내기(`send`)는 부수효과가 없는 검사를 모두 끝낸 뒤에만 쓴다. 순서는 이렇다.

1. 입력 검사와 이미지 판별, HEIC 변환(`prepare_files`). 이미지가 아닌 것은 파일로 받는다(이슈 #2022) — 0 바이트와 상한
   초과만 거절하고, 저장 이름은 원래 이름의 basename(제어 문자 제거, 비면 `chat-<시각>-<순번>.bin`)이다.
2. 들고 있기(이슈 #20705). 라우트가 `hold` 초를 주고 지금 보내는 글이면, 3~4단계의 검사와 대상 판정과 가드를 마친 뒤 첨부를 저장하고 행 `hold`(`due`)를 세워 `state="hold"`·`due_ms` 로 답한다. 6단계부터는 넘기는 때(`chathold` → `chatsched.deliver`)가 한다. 거절할 것은 기다리지 않고 바로 거절한다. 멈춤을 건 턴이 아직 돌면(`stop_stands`) 그 글은 「끝난 뒤」(`after`)로 간다 — 넣으면 멈춤이 풀려 앞 일이 되살아난다. 들고 있지 않는 글이 바로 나가기 전에는 이 이슈의 들고 있는 글을 먼저 넘긴다(`ahead`).
3. 받아 두기(이슈 #2112 설계 5.8). 이 세션의 깨우기 일(`sessionwake.running`)이 돌면 — 깨우는 중이거나 깨운 첫 글이 아직 안 읽혔으면 — 가드(`resume=False`)를 지나 첨부를 저장하고 행을 `held`(mode `socket`)로 써 일의 줄에 세운다(`sessionwake.hold`). 응답은 200 `state="held"` 다. 일이 막 내려가 `hold` 가 False 면 같은 행을 아래 보통 길로 보내고, 거절되면 그 행을 거절 글로 `failed` 로 바꾼다(계획 P9).
4. 인계 중(이슈 #2245 설계 6.7). 이 이슈에 열린 인계 잠금이 있고 받는 세션이 그 새 세대가 아닌데(`_relay_target`) `peersock.lookup(sid)` 가 None(옛 세대가 멈췄다)이면 5단계로 가지 않는다 — 깨우지 않고(`claude_run.unarchive`·`agents --all` 을 타지 않는다) 새 세대를 `lookup` 과 소켓 파일로만 찾는다. 소켓이 있으면 가드(`resume=False`)를 지나 그 소켓으로 보내고 행과 `[대화]` 로그를 새 sid 로 쓰며, 응답에 `retarget`(`{"sid", "note": "인계 중 — N회차로 보낸다"}`)을 싣는다. 새 세대 sid 를 못 풀었거나 소켓이 없으면 옛 sid 행을 `failed` + 「다음 회차가 아직 안 떴다」로 쓰고(첨부는 둔다) 502 다. 가드의 409 「인계 중」은 사람에게 가지 않는다. 옛 세대가 살아 있으면 아래 5단계 그대로 그 소켓이다. 받아 둔 행(`held`)은 바꾸지 않는다.
5. 대상 판정. `peersock.lookup(sid)` 가 행을 주고 소켓 파일이 있으면 `socket` 이다. 행이 없으면 `resume` 이고, 작업 폴더는 전체 세션 목록에서 풀어 #746 의 폴더 검사를 그대로 거친다. 행은 있는데 소켓 파일이 없으면 502 「세션 소켓에 못 붙었다」이고, 죽은 세션으로 접지 않는다. 레지스트리를 못 읽으면 502, 어느 목록에도 없으면 409 다. 다른 길(`codesend`·`coord`)이 이 세션의 깨우기 자리를 잡았거나 방금(60초 안) 깨웠으면 409(`WAKING_BUSY`, 「이미 이어 띄우는 중이다 — 잠시 뒤 다시 보내라」)이고, 이때는 아무것도 쓰지 않는다.
6. 표지 id 를 만들고(`new_mid()`, `c` 뒤에 무작위 8자) 이미지와 파일을 이슈 첨부로 저장한다(이미지 먼저). 다시 보내기(`fids=`)는 저장을 건너뛰고 옛 첨부를 쓴다 — 새 행의 `fids` 는 옛 행 그대로, 본문은 지금 있는 첨부만(`body_of`). `resend_of` 는 새 행에 싣는다.
7. 본문을 조립한다(`chat_body` — 이미지 목록 뒤에 「첨부 파일 N개 — 형식을 확인하고 읽어라」 목록, `files_block`).
8. `socket` 이면 `peersock.post` 뒤 행 `sent`(200 `state="sent"`). 실패하면 행을 `failed` + 까닭(「세션 소켓에 못 붙었다: …」)으로 쓰고 첨부는 다시 보내기를 위해 둔다(502, `mid`·`state="failed"`).
9. `resume` 이면 행을 `waking` 으로 먼저 쓰고 깨우기 일(`sessionwake.start`)을 띄운 뒤 곧바로 200 `state="waking"` 으로 답한다. 일은 `dispatch.resume_claude(sid, 본문, cwd)`(인자 그대로, 플래그 없음)를 부르고, 레지스트리에 그 sid 가 서거나 기록 파일이 자란 뒤에만 행을 `sent` 로 쓴다(#2030 — `_resume_now` 는 등록을 기다리지 않는다). 이어 띄우기 실패면 `failed`(「이어 띄우기 실패 — …」)이고, 떴는지 모르면(시한, 다른 PC 의 답이 끊김) 같은 기다림 뒤 상한까지 안 보일 때만 `failed`(「들어갔는지 모른다: …」), 이미 돌고 있으면(`dispatch.Awake`) 등록부에 보인 뒤 소켓에 넣는다. 잡 `state.json` 이 깨우기 뒤에 끝난 꼴(`sessionwake.ended_since`)인데 레지스트리에 없으면 `failed`(「이어 띄운 세션이 뜨지 못하고 멈췄다」)다. 깨우기가 끝나면 `on_woke`(콘솔 agents 캐시 비우기)를 부르고, 깨운 첫 글이 읽힐 때까지 받아 둔 글을 기다렸다가 `held → sent` 전이가 1행인 것만 차례로 소켓에 넘긴다(취소와의 경합은 그 한 문장이 가른다). 깨우는 중에 사람이 멈추면(`sessionwake.halt`) 첫 글이 읽힌 순간 표식을 걸고 줄에 선 글은 「끝난 뒤」로 돌린다. 첫 글이 읽히기 전에 세션이 레지스트리에서 사라지면 남은 줄은 `failed`(「이어 띄운 세션이 사라졌다」)다. 기록 성장으로만 확인돼 등록부엔 안 보인 세션은 잡 `state.json` 이 깨우기 뒤 끝난 꼴이면 사라진 것이다. 깨우기 자리는 일이 끝날 때 놓는다(받았으면 60초 유예 — 다만 「이어 띄운 세션이 사라졌다」로 끝났으면 끄기 뒤라도 유예 없이 놓는다). 상한 30분(`WAKE_CAP_S`·`FORWARD_CAP_S`)은 스레드 누수 막이라 닿으면 행을 그대로 두고, 렌더(`transcript.ladders`)가 「일 없는 waking·held」를 전달 안 됨으로 가른다.
10. 이슈 로그에 `[대화]` 한 줄을 남긴다(꼬리 `socket`·`resume`·`held`). 성공한 사람 보내기(`sent`·`waking`·`held`)는 **넣기 전에 본** 멈춤 표식만 지우고(`sessionctl.seen` → `release(only=)`, 풀림 1) 지웠으면 응답에 `unstopped`, 못 지웠거나 모르면 `stop_note` 한 줄. 넣는 사이에 누른 멈춤과 빼라는 글은 표식을 지우지 않는다.

보내기 열쇠 `once`: 같은 열쇠로 또 오면 처음 행의 지금 상태를 답하고, 못 간 글이면 새로 보내고, 들어갔는지 모르는 글이면 502 다. `again=1` 은 그 글이 어떻게 됐는지 묻기만 한다(행을 안 만들고, 모르는 열쇠면 409). `resend` 도 `again=1` 을 받는다.

마킹(`send_mark`)은 `wake_async=False` 로 판 1 약속을 그대로 쓴다 — 이어 띄우기는 동기이고(`_no_resume` 이라 늘 거절), 소켓·깨우기 실패면 저장한 첨부를 거두고 행을 쓰지 않는다.

### 기술지원·조수 이슈의 기록·첨부 넘기기

`forward(conn, iid, text=, files=)`(이슈 #2022)는 태그 `기술지원` 이나 `조수`(이슈 #20111)가 붙은 이슈의 기록 글이나 첨부 카드 파일을 산 세션에 새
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
- 종료된 세션(등록부에 산 행이 없다)은 끝 턴도 접는다. 다만 아직 안 읽힌 내 글(보냄·받음·전달 안 됨·옮김·임시 조수에게 줌, 취소한 글은 빼고)이 있으면 끝 턴을 편다.
- 표에 있는 내 글은 표지 id 로 기록의 행과 맞물리고, 글마다 상태 한 줄과 그림 하나와 점 셋이 선다(`sentact.look`, 「`chathold.py`·`sentact.py`」 절). 그림이 없는 글(카드 답, 임시 조수가 떴는지 모르는 글)만 사다리(보냄 → 받음 → 읽음 → 답함)를 단다. 단계 값은 그 글을 세션 큐가 받은 뒤(기록의 `enqueue` 시각, 밀리초) 지난 초이고, 그래서 받음 숫자는 늘 0 이라 싣지 않는다. 받음 행이 없는 글(깨우기 글, 기록 꼬리 밖)만 글 행 `created`(초 단위) 뒤로 센다. 숫자를 단 단계의 툴팁과 첫 답 뜻 글이 어느 쪽인지 「받은 뒤」/「보낸 뒤」로 밝힌다. `created` 를 기준으로 삼으면 초 단위로 잘려 최대 1초 부풀고, 보낸 순간이 초 경계를 넘으면 숫자가 비었다. 아직 안 읽힌 글은 마지막 턴 뒤에 보낸 차례로 둔다. 세션이 읽기 전에 멈췄으면 「전달 안 됨」과 까닭에 다시 보내기다. 이미 다시 보낸 옛 글은 「아래에 다시 보냈다」이고 끝 턴 뒤가 아니라 제 사본 바로 앞에 서며, 종료된 세션의 끝 턴을 펴 두지 않는다. 실패한 글도 꼬리보다 오래되면 「옛 글」로 접힌다. 사람이 취소한 글은 흐름에 안 그린다(`transcript.cancelled` — 옮긴 글과 끄기가 거둔 글은 그린다). 빼라는 글은 말풍선이 아니라 흐린 한 줄이다.
- 기록 꼬리보다 오래된 글(옛 「옛 우편」 자리)은 하나씩 그리지 않고 「옛 글 M건」으로 `.sc-older` 줄에 센다.
- 끊긴 턴은 끝 행(`turn_duration`) 없이 세션이 사라진 턴, 터미널 Esc 행(`[Request interrupted by user` 로 시작하는 글 행)이 닫은 턴, 끝 행 없이 다른 프롬프트가 다음 턴을 연 턴(두 턴을 연 행이 둘 다 `promptId` 를 달고 값이 다르다 — `!` 명령처럼 같은 `promptId` 로 갈린 턴은 아니다)이다. Esc 행은 기록 줄이 아니라 그 턴의 끝이다. 관제소가 끈 턴(`session_ctl` kill 행의 턴, 끊겼거나 끝이 없다)의 끝 줄은 「세션 끔 · 도구 N회」, 훅 멈춤 행(`hook_stopped_continuation`)이 「[관제소 멈춤 」으로 시작하는 턴과 멈춤 단추가 다른 구동기의 `interrupt` 로 끊은 턴(그 턴의 stop 행이 `done`, 이슈 #20637)은 「턴 멈춤 · <시간> · 도구 N회」, 그 턴 끝에도 멈춤 요청이 서 있었는데(`asked` 행, 또는 턴 끝 시각 뒤에 풀린 `cleared` 행 — `failed`·`cancelled` 와 턴 중에 풀린 `cleared` 는 아니다) 훅 멈춤 없이 끝난 턴은 「턴 끝 · … · 멈춤을 누른 뒤 도구 없이 끝났다」다. 끊긴 턴의 끝 줄은 「턴이 끊겼다 · 도구 N회」, 결과 없는 도구는 「끊김」, 그 턴에서 읽힌 내 글 사다리는 「읽음 · 턴이 끊겼다」다(`done` 이면 「턴을 멈췄다」).
- 도구는 한 줄이다(이름·명령 요지 `transcript.tool_gist`·걸린 초). 입력 전문과 결과 앞 20줄(`OUT_MAX`)은 늘 싣고 CSS 가 펼 때만 보인다.
- 패널에서 안 보낸 글은 「터미널에서 친 글」, 「다른 세션이 보낸 글 · <이름>」(`peer_name`)이다. 관제소가 넣은 글은 `posted.read` 가 머리로 알아본다(이슈 #20899, `console-screens.md` 「세션에 넣은 글은 누구 글인가」). 발사 프롬프트와 서브에이전트 보고는 접힌 한 줄, 백그라운드 작업 끝 알림이 연 턴은 흐린 여는 줄 하나다.
- 기록 파일이 없으면 「아직 기록이 없다」 상자다. 등록부나 세션 목록을 못 물어봤으면 「세션 상태를 못 물어봤다」 상자를 기록 위에 둔다.

줄마다 열쇠 `data-k`(내 글 `m:<표지>`, 도구 `t:<id>`, 접힌 턴 `u:<턴 열쇠>`, 턴 끝 `e:<턴 열쇠>`, 글은 행 uuid)와 내용 지문 `data-h` 를 단다. 한 조각 안에서 열쇠가 겹치면 뒤 것에 `~2` 부터 붙인다. 조각 꼴은 머리 칸 `.sc-headx`, 기록 `.sc-log`, 지금 줄 자리 `.sc-mid` 셋이다. 뿌리 요소는 `data-stamp`(`fragment_stamp`), `data-block`(지금 줄 종류), `data-live`, `data-asked`, `data-wait`, `data-sent`(마지막으로 보낸 뒤 지난 초), `data-sessions`(이슈 세션 sid → 상태 글)를 갖는다. GET 은 아무것도 쓰지 않는다. 요청의 `stamp` 가 지금 값과 같으면 본문 없이 304 를 낸다.

### stamp 가 담는 값

stamp 는 `<상태>|<해시>` 꼴이다(`sessionchat.fragment_stamp`). 앞부분은 그 세션의 등록부 `status` 이고, 산 행이 없으면 `-`, 등록부를 못 읽었으면 `?` 다. 그래서 기다리는 요청이 앞부분만 보고 busy→idle 을 안다. 뒷부분은 조각이 기대는 값 전부를 sha1 앞 16자로 줄인 것이다. 기록 파일의 `(mtime_ns, 크기)`, 이 이슈 세션들의 등록부 `status`·`status_at`, 이 세션 글 행의 개수·마지막 `updated`·마지막 id, 글끼리의 관계(`links_stamp` — `fate`·`fate_row`·자식 이슈·받는 이슈 제목; 올리기 전 번호까지 `tracker.talk_ids` 로 잰다), 요청(`perm_ask` — 새 다섯 건과 아직 `pending` 인 것 전부)의 id·지금 본 상태(마감이 지났거나 훅의 맥박이 끊긴 권한 요청은 쓰기가 없어도 `expired`)·답한 시각·답한 곳(`answered_ua` — 늦은 답의 잡기가 마감과 같은 초여도 옮긴다)·방금 답했나(`sessionchat.perm_stamp`), 끝나지 않은 서브에이전트 기록의 `(mtime_ns, 크기)`, agents 행의 `state`, 이 세션 `session_ctl` 행의 마지막 id·`MAX(updated)`·상태별 개수(같은 초 전이도 옮긴다), 멈춤 표식 `mtime_ns`·멈춤 문 유무(`sessionctl.stamp`), 깨우기 일 판 번호(`sessionwake.version`, 콘솔 메모리)가 든다. 파일과 status 만 보면 resume 갈래로 보낸 글이 세션이 파일을 쓸 때까지 안 보이고, 권한 요청이나 state 변화도 놓친다. 모두 SELECT 와 `stat` 으로 얻으므로 「GET 은 아무것도 쓰지 않는다」는 그대로다. 클라이언트에게는 불투명한 문자열이라 그대로 돌려보내기만 하면 된다.

대화 면 흐름 조각(`talk/flow`)은 세션 하나가 아니라 이슈 한 벌을 재는 다른 도장을 쓴다 — 「`talkflow.py`·`talkview.py`」 절 「대화 면 도장」.

개인 모드의 조각 `data-stamp` 와 기다리는 요청의 재기는 같은 함수 `issue_stamp`(기록 자리와 이 이슈의 세션 sid 를 풀어 `fragment_stamp` 를 부른다)를 같은 재료로 부른다. 둘이 갈라지면 기다림이 바뀐 것 없이 깨거나 바뀐 것을 놓친다.

기다리는 요청은 `GET /issues/<id>/sessionchat?sid=&stamp=&wait=1` 이다(`sessionchat.wait_fragment`). 0.2초(`WAIT_EVERY_S`)마다 등록부를 읽고 agents 캐시를 들여다본 뒤 앞 단(`sessionchat.glance`)으로 stamp 의 재료만 견준다(이슈 #20676). 재료가 달라졌거나 5초(`WAIT_FULL_S`)가 지났으면 stamp 를 끝까지 재고, stamp 가 달라지면 곧바로 그 재료로 조각을 그려 200 을 낸다. DB 는 요청의 연결에 묻는 `PRAGMA data_version` 하나로 보고, 나머지는 stamp 가 부르는 그 함수로 읽는다. **stamp 에 DB 밖의 재료를 더하면 `glance` 에도 더한다** — 빠지면 화면이 5초까지 묵는다(시험은 `tests/test_wait_wake.py`, 재료마다 하나). 20초(`WAIT_BUDGET_S`) 안에 안 바뀌면 304 다. 끊긴 클라이언트도 이 안에 놓인다. 기다리는 동안은 잠만 자고 잠금을 쥐지 않으며 아무것도 쓰지 않는다. 동시에 기다리는 요청은 `WAIT_MAX`(8)개까지이고(`console._WAIT_SLOTS`), 자리를 못 잡으면 stamp 와 상관없이 곧바로 200 과 `data-wait="0"` 을 내 패널을 5초 폴링으로 내린다 — 304 로는 그 말을 못 싣는다. 이 갈래는 `claude agents` 를 묻지 않는다. agents 캐시는 60초 지평(`PANEL_AGENTS_AGE`)으로 읽어, 한 번 받은 행은 갱신이 늦거나 실패해도 그동안 쓴다 — 8초 지평으로 읽으면 캐시가 비는 순간 state 가 빠져 「글로 물음」이 세션이 아직 기다리는데도 사라졌다. 새로 받는 것은 지평이 끝나서가 아니라 갱신으로 한다. 읽은 행이 없으면(깨우기 끝의 `invalidate_agents` 가 비운 캐시) 곧바로 — 조회가 계속 실패해도 `_AGENTS_ERR_TTL`(2초)에 한 번 넘게 묻지 않는다 — 8초(`_AGENTS_TTL`)보다 낡았으면 8초에 한 번, 앞부분이 busy 에서 idle 로 바뀌면 곧바로 요청 밖 데몬 스레드 하나(`console._agents_refresh_bg`)가 다시 묻는다. 스레드는 한 번에 하나이고, 도는 중에 busy→idle 이 들어오면 끝난 뒤 한 번 더 묻는다. 갱신은 캐시를 비우지 않는다(`invalidate_agents` 를 안 부른다) — 묻는 동안에도 읽는 쪽은 옛 행을 보고, 답이 오면 새 행이 덮는다. 그 답의 `state` 가 다음 stamp 를 바꿔 「글로 물음」이 그려진다.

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
| `ask` | `idle` + 목록 state `blocked` + 마지막 글에 물음이 있다(`stuck`, 못 읽었으면 있는 것으로 친다) | 나를 기다림 | 「세션이 글로 물었다 — 아래 칸에 답을 쓴다」 |
| `still` | `ask` 와 같은데 마지막 글에 물음이 없다(이슈 #20698) | 막힘 | 「묻는 것 없이 멈췄다 — 글을 보내면 이어 간다」 |
| `merge`·`push` | `ask` 와 같은데 이슈가 기계를 기다린다(`machinewait.peek`, 이슈 #20142) — 붙들린 글, 계정 한도, 늦은 질문 카드가 있으면 아니다 | 머지 기다림 · push 기다림 | 「#20132 머지가 들어오면 관제소가 이 세션을 깨운다 — 이 대화에서 내가 할 일은 없다」 |
| `peer` | `ask` 와 같은데 마지막 글이 옆 세션을 짚어 기다리고 그 세션이 살아 있다(`stuck.peer_wait`, 이슈 #20698) | 세션 기다림 | 「#20682 세션이 답하면 이 세션이 이어 간다 — 이 대화에서 내가 할 일은 없다」 |
| `held` | 마지막 「Held peer message」 뒤에 「Released」 가 없다 | 나를 기다림 | 「승인 대기 — accept 없이 뜬 옛 세션이다. …」 |
| `limit` | `transcript.limit_hit` | 계정 한도 | 「계정 한도로 섰다 — 한도가 풀리면 이어 띄운다」 |
| `busy` · `stop` | `busy` + 멈춤 표식(`sessionctl.marker`) | 멈추는 중 | 「<도구> 가 끝나면 선다 — 세션은 산다」(도는 도구가 없으면 「다음 도구를 부르기 전에 선다 — 세션은 산다」) [멈춤 취소]·[세션 끄기] |
| `busy` · `kill` | 끄기 요청 뒤 산 행이 아직 있다(`sessionctl.killing` — 마지막 kill 행이 `asked` 이고 그 pid 가 지금 행 pid) | 끄는 중 | 「세션을 끄는 중 — 2초쯤 걸린다」, 단추 없음 |
| `busy` | `busy` | 작업 중 | 도는 도구 이름과 명령 요지(없으면 「생각하는 중 — 다음 도구나 답을 쓴다」), 도구 초 · 턴 초, [멈춤] |
| `idle` · `stopped` | `idle` + 멈춤 표식 | 쉬는 중 | 「HH:MM:SS 멈춤으로 섰다 — 보내면 이어 간다」 |
| `idle` | `idle` | 쉬는 중 | 「HH:MM:SS 턴 끝 — 보내면 5초 뒤 읽는다」(초는 「보내기 취소 시간」(`talk.hold_s`)이고 끄면 「보내면 바로 읽는다」. 시각은 마지막 턴의 끝 행 — `turn_duration` 이나 터미널 Esc 행 — 이고, 마지막 턴에 끝 행이 아직 없으면 시각 없이 「보내면 바로 읽는다」), 보낸 글이 아직 안 읽혔으면 「보낸 글을 세션에 넘기는 중 — …」 |
| `shell` | `shell` | 작업 중 | 「백그라운드 작업(셸 명령·subagent)을 기다리는 중 — 끝나면 세션이 이어 간다」. 턴은 끝난 상태라 「모두 멈춤」은 안 선다(`turn_runs`) |

지금 줄의 [답하기]·[터미널]과 닫힌 권한 요청 보기의 [터미널]은 웹 터미널 단추라 걷었다(#2395) — ttyd-term 은 11-14 부터 꺼져 있고 다시 켜지 않는다. 초는 서버가 시작 시각만 `data-t0`(epoch ms, `data-tk="up"`)로 싣고 화면이 센다. 마감도 같다(`data-tk="due"`). 일하는 세션의 초와 글은 화면이 「작업 중 판정」으로 다시 쓴다.

판 2 갈래(`now_line` 의 `sub`)는 설계 5.2 표 차례다 — 깨우는 중은 판 1 차례(카드·기다림·글로 물음·승인 대기·한도) 앞이고, 멈추는 중(busy + 표식)이 끄는 중 위다. 끄는 중은 busy 가 아니어도(쉬는 세션을 끄는 중) 선다. 작업 중 갈래는 이름과 글만 바뀌고 아이콘·색은 작업 중 그대로다. 단추는 `data-act`(`stop`·`unstop`·`kill`)다. `.sc-mid` 안에 끄기 확인 칸 자료 `.sc-killdata`(숨김, `sessionchat.kill_data`)가 지문 안에 실린다 — `data-unread` 는 기록 큐에 남은 글(`transcript.unread_queue`, `{mid, who, text}` — 백그라운드 작업 끝 알림은 사람 글이 아니라 뺀다)과 관제소가 들고 있는 `held` 글(앞 40자), `data-tool` 은 도는 도구 이름, `data-gate` 는 멈춤 문(`cap`)이 있나다.

- 질문 카드는 머리 「나를 기다림 · 질문 카드 · <첫 물음 header>」(header 도 물음 글도 비면 「 · 」 없이 「질문 카드」)이고 물음이 여럿이면 물음 줄(탭)이다. 값은 원래 이름이고, 보이는 이름은 `rec_of` 가 「(Recommended)」·신호등 머리를 떼고 「추천」·「주의」·「비추천」 꼬리표로 바꾼다. 카드의 답을 받는 행은 조작 라우트와 같은 `permask.card_of`(F8)로 찾고 그 행이 있으면 마감을 단다. 꼴은 넷이다(`sessionchat.card_mode`).
  - `hook`(답을 받는 대기 행): [답 보내기](`btn pri`, `data-act="answer"`).
  - `late`(행이 마감으로 `expired`, 사유가 `TERMINAL_REASON` 아님): 머리 「마감 지남」, 알림 줄 `CARD_NOTE_LATE`, [답을 새 글로 보내기](같은 `data-act="answer"` — 서버가 새 글로 가른다). 늦은 답이 행을 잡았으면(`answered_ua='panel-msg'`) 단추 없이 「HH:MM:SS 에 답을 새 글로 보냈다」.
  - `nohook`(행 없음): 알림 줄 `CARD_NOTE_NOHOOK`, 붉은 테두리 [끄고 답 보내기](`btn risk`, `data-act="answer-kill"`).
  - `team`: 판 1 보기 그대로 — 보기 잠김(`disabled`), 알림 줄 `CARD_NOTE_TERM`, [답하기](터미널).
  팀 아닌 꼴은 보기를 잠그지 않고, 여러 개 고름 끝에 「하나도 안 고름」(`__none`), 물음마다 「다른 답」(`__other` + `input.other`)을 둔다. 단추는 닫혀(`disabled`) 그리고 답 줄은 「보기를 고르면 「답 보내기」가 열린다」다 — 패널 JS 가 고른 것을 보고 연다. 같은 카드인지는 `data-tid="c:<도구 id>"`, 보기 묶음은 `name="cq-<도구 id>-<물음 차례>"`·`data-q` 다.
- 마감 뒤 카드는 붙박이에 남는다(결정 19, `sessionchat._late_card`). 마지막 턴의 마지막 도구 항목이 마감 deny(`is_error`) 결과로 닫힌 카드이고 그 행이 `late` 꼴이며 늦은 답이 아직 잡지 않았으면, 지금 줄이 카드도 종료됨·새 세션·깨우는 중·끄는 중도 아닐 때 `late` 꼴로 지금 줄 자리를 차지한다. 새 턴이 열리거나 세션이 꺼지거나 답을 보내면 내린다 — 시간만으로는 안 내린다. Esc 로 끊긴 카드는 `card_of` 가 `allow` 행일 때만 카드로 내므로(R8) 늦은 카드가 되지 않는다.
- 권한 요청 보기는 설명(`tool_input.description`)과 명령 전문(`perm_ask.command`, 비면 `tool_input`)이고, 서브에이전트의 요청이면 그렇다고 한 줄 적는다. 마감 대신 기다린 시간을 센다. 단추는 [승인 화면](`permask.perm_path`) 하나이고 승인·거절 단추는 없다. 닫혔는데 등록부가 아직 기다리면 승인 화면이 더 받지 않는다고 말하고 단추를 내린다(옛 [터미널]은 #2395 에서 걷었다).
- 대화 면의 넓은 창에서는 지금 줄 바로 아래(`.tk-bgslot`)에 도는 백그라운드 작업 줄이 선다(이슈 #20124). 서버는 그 줄을 그리지 않고 뿌리의 신호 `data-sig` 에 목록만 싣는다. 그리기는 화면 몫이다(「`bgtasks.py`·`web/talkbg.js`」 절). `.sc-mid` 의 지문 밖이라 하위 작업의 도구가 바뀌어도 카드 노드가 안 갈린다.
- 조각의 `.sc-subx`(`render_sub`, 열쇠 `sub`)에 터미널 statusline 값 한 줄(`.sc-sl` — 모델·effort · 컨텍스트 · 5시간 · 7일 % · +/- 줄)이 선다(이슈 #2301). 재료는 `~/.claude/statusline-command.sh` 가 렌더마다 덮어쓰는 입력 JSON(`${XDG_RUNTIME_DIR:-/tmp}/claude-statusline-input-<sid>.json`, 시험은 `WATCHDOG_STATUSLINE_DIR`)이고 `sessionchat.statusline_of` 가 읽는다. 같은 머신 세션만 파일이 있다. 값이 안 서면 그 까닭 한 줄(`statusline_line`, `.sc-sl.off`, 이슈 #20252)이 대신 선다 — 끝난 세션은 「세션이 끝났다 — 마지막 값 MM-DD HH:MM」(파일 시각)과 지난 값을 흐리게(`.sl-o` — 폰 머리의 「컨텍스트 N%」는 안 읽는다), 파일이 없으면 「남은 값이 없다」, 산 세션인데 이 머신에 파일이 없으면(다른 머신 세션·첫 값 전) 그렇다고 말한다. 대화 면과 이슈 상세의 세션 패널(`render_fragment`) 둘 다 같다. 파일은 있는데 보일 값이 없으면 지금처럼 줄을 걷는다. 쓰는 도중 읽어 깨진 JSON 은 그 세션의 지난 값으로 버티고, 파일 안 `session_id` 가 다르면(env 로 물러난 남의 세션) 안 쓴다. 두 도장(`fragment_stamp`·`talkview.flow_stamp`)이 **보이는 값 튜플**(`statusline_key` = `_sl_view`)을 싣는다 — 이 파일은 기록보다 늦게 덮어써져, 빼면 턴 끝 직후 마지막 값이 쉬는 세션에서 다음 활동까지 안 그려진다(#2301 리뷰). 파일 mtime·내용을 그대로 싣지 않는 것은 `cost.total_duration_ms` 가 벽시계로 늘어 3초마다 다시 그리게 되기 때문이다. 한도 툴팁은 풀리는 시각만 싣는다(남은 시간은 그린 뒤 굳어 낡는다). 이 줄도 `.sc-mid` 의 지문 밖이라 패널 JS 가 `.sc-subslot` 으로 따로 옮기고, 못 불러옴(「상태 모름」) 동안은 걷었다가 다시 닿으면 되돌린다. 폰 대화 면은 이 줄을 감추고 머리 부제의 「컨텍스트 N%」에 맡기는데(`web/talk.css` 폰 블록), 폰 단계 이동의 칸 문서(`wdstage=1`)는 그 머리째 감추므로 `web/stage.css` 가 같은 폰 판정 안에서 이 줄을 다시 세운다 — 빼면 모델·컨텍스트·한도가 화면 어디에도 없다(이슈 #20352, 그물 `tests/test_stage_slot.py`).
- 머리 칸 `.sc-headx`(`render_head`)에는 「전체 기록」과 다른 세션 줄이 선다. 같은 이슈의 다른 세션 가운데 등록부 `waiting` 만 센다. 하나면 「다른 세션 「<이름>」 — <무엇>」, 둘 이상이면 「다른 세션 N개가 나를 기다린다」이고 [그 세션 보기](`data-sid`)는 마감이 이른 쪽이다. <무엇>은 그 세션의 대기 `perm_ask` 행으로만 채운다 — 다른 세션 기록은 읽지 않는다.

판 1 은 보기만이었다. 지금 줄의 [멈춤]·[멈춤 취소]·[세션 끄기]와 질문 카드 답은 판 2 가 달았다. 권한 요청에는 승인 화면에서 답한다. 패널은 붙박이 자리로 알림 줄 `.sc-noteslot`(결정 59)·끄기 확인 칸 `.sc-confirmslot`(결정 21)을 지금 줄 자리 앞에, 접힌 작성칸 단추 `.sc-unfold`(결정 17)를 폼 앞에 비워 두고 패널 JS 가 채운다.

### 작업 중 판정

일하는 세션이 정말 나아가는지를 초가 아니라 신호로 말한다(이슈 #20026). 문턱·글·모양의 정본은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 4절이다.

서버는 사실만 싣고 판정은 화면이 한다. 60초 문턱은 새 조각이 없어도 시간만 흘러 넘어가므로 서버가 판정하면 늦는다. 조각 뿌리에 속성 둘을 단다(`sessionchat.sig_attrs`).

- `data-now` — 그린 때의 서버 시각. 화면이 자기 시계와의 차이를 걷는 데 쓴다(`skew`).
- `data-sig` — `transcript.signal` 이 낸 것. 본 세션의 마지막 행 시각 `row`, 턴 시작 `turn`과 끝 `ended`, 열린 도구 전부 `tools`(끝난 턴의 결과 없는 도구는 뺀다), 안 끝난 하위 작업 `subs`(가장 최근에 쓴 것의 시각과 도구)다. 여기에 `bgtasks.running` 이 낸 도는 작업 목록 `bg` 와 최근 끝 20건 `ends` 를 더한다(이슈 #20124). 세션이 꺼졌거나 프로세스가 선 때를 모르면 두 열쇠가 없고, 화면은 이를 빈 목록이 아니라 「모른다」로 읽어 이름 없는 글을 쓴다. 깨우는 중과 다음 회차 뜨는 중에는 `bg` 가 빈 목록이다. 명령 전문과 출력은 싣지 않는다.

뿌리에 다는 까닭은 `.sc-mid` 의 지문에 들면 새 줄마다 지금 줄 노드가 갈리기 때문이다. `row` 는 큐에 글이 들어온 행을 세지 않는다. 세면 멈춘 세션에 글을 보낼 때마다 살아 보인다.

| 때 | 낱말 | 점 |
|---|---|---|
| 마지막 신호가 60초 안 | 작업 중 | 점과 테, 2초마다 번진다 |
| 60초가 넘었고 도구가 상한 안에서 돈다(Bash 10분, 나머지 2분, 백그라운드 명령은 기다리는 쪽의 턴 끝부터 30분) | 작업 중 | 초록 찬 점, 서버가 답할 때만 한 번(19초에 한 번까지) |
| 60초가 넘었고 기다릴 것이 없거나 상한을 넘었다 | 조용함 | 본문색 빈 고리 |
| 응답이 25초 없다 | 그대로 | 초와 움직임이 선다 |
| 응답이 30초 없거나 받기가 실패했다 | 상태 모름 | 흐린 빈 고리 |

- 하위 작업만 남았으면 그 기록의 쓰기 시각이 신호다. 도구가 여럿이면 가장 오래 도는 것을 센다.
- 자기 명령을 기다리며 턴을 닫은 하위 작업은 기록이 안 늘어 60초 신호로는 조용해 보인다. 그때는 그 하위 작업의 턴 끝(`bg` 항목의 `wait`)부터 1,800초까지 「작업 중」으로 본다(이슈 #20124). 본 세션이 백그라운드 명령을 기다릴 때와 같은 상한이다. 멎은 하위 작업이 함께 있어도 기다리는 쪽의 상한까지 「작업 중」이라, 멎은 것을 최대 30분 늦게 안다.
- 기다리는 작업의 이름을 알면(`WDTalkBg.sum` 이 준 `bgs`) 지금 줄은 「아래 작업이 끝나기를 기다리는 중」과 「기다린 지 N분」이고 이름은 작업 줄이 말한다. 폰 부제의 시간은 작업이 하나일 때 그 작업이 돈 시간이고, 여럿이면 시간 대신 개수다. 이름을 모르면 이름 없는 글 그대로다.
- 움직이는 자리는 늘 하나다. 넓은 창은 지금 줄, 폰은 흐름 끝(도는 도구 줄이나 끝줄 `.tk-tail`)이고, 폰에서 위로 올려 읽는 동안은 머리 점이다.
- 움직임은 Web Animations 이고 시작 시각을 모듈 변수에 두어 줄이 갈려도 박자가 이어진다. 끝나는 때(마지막 신호에서 60초)를 되풀이 수로 미리 정해 두므로 스크립트가 멈춰도 스스로 선다. 안 바뀐 응답(304)으로는 그 수를 고치지 않는다 — 고칠 때마다 스타일을 다시 계산한다.
- 테는 크기를 키우지 않고 크기가 다른 둘을 투명도로 잇는다. 키우면 `IntersectionObserver` 가 있는 화면에서 스타일 다시 계산이 10초에 210번쯤 생긴다.
- 화면 읽기는 숨은 칸 `.sc-live` 하나가 첫 낱말이 바뀔 때만 읽는다. 지금 줄은 알림 영역이 아니다.
- `prefers-reduced-motion` 이면 움직임이 없고 점 모양과 낱말만 남는다.
- 턴이 끝나고 하위 작업만 도는 세션의 글 칸 안내도 같은 글이다(「보내면 5초 뒤 읽는다」, 초는 `data-sig` 의 `hold`). 최근 7일 기록 426개에서 그런 때 들어온 글 61건의 첫 답까지가 중앙 2.7초, 최대 18.8초였다(2026-12-07).

대화 목록은 같은 점을 움직임 없이 쓴다(`sessionlist.mark`, 옛 「지금」도 그랬다). 값이 늦게 오는 목록이라 「나아가는 것을 봤다」는 말하지 않고, 조용함은 세션 목록의 판정(`QUIET_MIN` 15분)을 읽는다. 대화 목록이 낡은 값(흐린 빈 고리)이면 5초 뒤 스스로 다시 받는다(`web/talklist.js` `later`, 세 번까지). 시험은 `tests/test_busy_js.py`(판정)와 `tests/test_sessionchat_js.py`(연결·점), 라이브는 `tests/live/busy-motion.mjs` 다.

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

판 2 손잡이(설계 5.10)는 모두 `data-act` 단추이고 패널 JS 의 `op(이름, 자료)` 하나가 `POST /issues/<id>/sessionchat/<조작>`(폼 토큰·`sid` + 자료, urlencoded, `Accept: application/json`)을 부른다. 한 번에 조작 하나이고 누른 단추는 답이 올 때까지 닫는다. 조작이 도는 동안 세션을 바꿨으면 돌아온 결과(알림 줄·작성칸에 남길 글)는 버린다 — 옛 세션의 답 글이 새 세션 작성칸에 앉지 않는다. [멈춤]은 `stop`(응답 `nogate` 면 곧바로 끄기 확인 칸, 첫 줄이 결정 42 까닭), [멈춤 취소]는 `stop/cancel`, [세션 끄기]는 확인 칸을 거쳐 `kill`, 카드 [답 보내기]는 `card`(`picks` JSON — 물음마다 `labels` 는 고른 차례, 「다른 답」 `other`, 「하나도 안 고름」 `none`), [끄고 답 보내기]는 확인 칸을 거쳐 `kill-answer`(2xx 가 아닌 응답에 `keep` 이 있으면 — 안 꺼짐 409 든 끈 뒤 보내기 거절이든 — 그 글을 작성칸에 남기고 서버 글을 오류 줄에. 쓰던 글이 있으면 지우지 않고 그 뒤에 빈 줄 하나 두고 덧붙인다), [다시 보내기]·[취소](그림이 없는 말풍선)는 `resend`·`withdraw`(`mid`)다. 내 말풍선의 그림과 점 셋은 `web/sentact.js` 가 `mine/*` 로 부른다. 응답은 셋으로 가른다. 안 닿음(fetch 예외 또는 5xx)은 지금 줄을 그대로 두고 알림 줄 「<손잡이> 요청이 관제소에 닿지 못했다 — 세션은 하던 대로 일한다. 「<손잡이>」을(를) 다시 누른다」다(조사는 이름 끝 받침을 따른다). 늦음(200 + `late`)은 그 사건을 알림 줄에 적는다 — 멈춤 취소 늦음(서버가 준 로컬 시각), 먼저 답한 카드(누가·언제·여기서 고른 답 — 고른 것은 지우지 않는다), 이미 꺼짐·이미 다시 보냄·이미 전달 안 됨(거둘 것이 없다)이다. 취소가 늦으면(`delivered`) 알림 줄 대신 그 글 뜻 줄 머리에 「취소하지 못했다 — 이미 세션에 넘어갔다(<at>). 」를 그 글 사다리가 「답함」이 될 때까지 다시 그릴 때마다 붙인다. 오류(4xx `{"error"}`)는 서버 글 그대로다. 그 밖과 늦음은 곧바로 다시 받는다. 응답에 `mid` 가 있으면(새 글이 기록에 섰다) 5xx 라도 닿은 것이다 — 서버 글을 싣고 다시 받는다. 보내기 응답이 `unstopped` 이고 직전 지금 줄이 「멈추는 중」이면 「멈춤을 풀고 이 글을 지금 턴에 넣었다 — …」다. 알림 줄(`.sc-noteslot .dnote`)은 띄운 뒤 첫 조각이 기준 상태를 잡고 그 뒤 조각의 `data-stamp` 앞부분(상태)이 바뀌면 걷힌다 — 띄운 직후 조각은 그 사건(먼저 답함·이미 섬)을 이미 담고 와서, 바로 비교하면 알림 줄이 곧바로 사라진다.

끄기 확인 칸(`.sc-confirmslot .confirm`, 결정 21)은 지금 줄 조각의 `.sc-killdata` 로 잃는 것을 줄마다 적는다(도는 도구, 안 읽은 글 N건과 앞 40자 — 다른 세션 글은 보낸 쪽 이름을 앞에). 그 목록은 조각이 읽은 기록 꼬리에서 센 것이라 「(지금 보이는 것 기준)」을 붙인다 — 끄기는 기록 전체를 본다. 조각이 바뀌면 열린 확인 칸 글도 새 자료로 고친다. 카드는 보기 바뀜마다 답 줄(「고른 답: …」, 물음이 여럿이면 「물음 N개 중 M개 답함 — 남은 물음 [이름]」)과 단추 열림을 고친다 — 물음마다 하나 이상(여러 개 고름은 「하나도 안 고름」도), 「다른 답」은 글이 있어야 답이다. 「하나도 안 고름」은 다른 보기와 서로 푼다. 고른 차례는 JS 상태(`pickOrder[tid][qi]`)라 카드 노드가 갈려도 남고, 갈린 노드에는 carry 가 고른 보기·「다른 답」 글을 옮기고(옛 노드 안에 초점이 있었으면 새 노드의 같은 칸 — 「다른 답」은 `data-q`, 보기는 이름·값 짝 — 으로 초점과 고른 범위도 옮긴다 — 서버가 「다른 답」 칸을 숨긴 채 그려 카드 맞추기가 칸을 편 뒤에 한다, 숨은 칸엔 초점이 안 간다, #2112 합격 측정 D1) 그 뒤 「다른 답」 칸·물음 표시·단추를 다시 맞춘다. 카드 안이 넘치면 답 줄에 「카드 안에서 아래로 내리면 보기가 더 있다」(`.cue`)가 선다. 카드·권한 요청(`data-block` 또는 붙박이의 `.cq`)이나 확인 칸이 서면 작성칸(`.sc-form`)을 숨기고 `.sc-unfold` 를 「카드와 따로 글 쓰기」/「글 쓰기」로 보인다(결정 17). 펴면 접을 까닭이 걷힐 때까지 편 채다. 까닭이 서는 순간 쓰던 글·고른 파일이 있거나 글 칸에 초점이 있으면 접지 않는다. 작성칸 안내는 깨우는 중이면 「지금 보내면 관제소가 들고 있다가 앞 글 다음에 넘긴다」(결정 25), 카드면 「카드와 따로 가는 글」이다.

### 승인 창과 이미지 권한

세션이 승인 창에 붙들리지 않고 글을 받는 길은 둘이다. 관제소가 띄운 세션은 wrapper 의 bg 갈래가 붙이는 `--settings` 의 `"crossSessionInbound":"accept"` 이고(같은 JSON 이 `permissions.deny` 로 AskUserQuestion 도 뺀다 — 이슈 #20340, 묻는 길은 결정 카드), 사람이 띄운 세션과 그 이어달리기는 전역 설정 `~/.claude/settings.json` 의 `"crossSessionInbound": "accept"`(2026-11-27)다. 둘 다 그 설정 뒤에 뜬 세션부터 적용된다. 그 전에 뜬 세션이나 설정이 빠진 세션(되돌림·다른 머신)에 보낸 글은 붙들려 조각이 `held` 로 보인다.

결정 답·같은 이슈 깨우기 글(`batch._post_live`)은 넣은 뒤 받는 세션 기록에 새로 붙은 줄을 최대 2초 본다(`transcript.watch_delivery`, 이슈 #2132). 받은 글은 곧바로 `queue-operation`(`enqueue`) 행으로 남고, 붙든 글은 `Held peer message … preview: «<앞머리>»` 행이 먼저 서며 승인(`Released …`) 뒤에야 enqueue 가 붙는다. 미리보기 앞머리를 글자·숫자만 남겨 보낸 글과 맞추고(시각을 맞추지 않는다), 걸렸으면 이슈 로그에 「보냈지만 그 세션의 승인 창에 걸렸다」를 적고 결정 재개 알림 한 통을 보낸다. 결정 답이면 상태가 `held` 이고, 깨우기 글이면 `blocked` 다. 기록 파일이 없거나 2초 안에 어느 줄도 안 서면 종전처럼 전달로 적는다. 이슈 대화 패널 글은 보지 않는다.

이미지를 확인 창 없이 읽는 길은 `settings.json` 의 `Read(//home/<사용자>/.watchdog/files/**)` 한 줄이 맡는다. 썸네일 `/issues/<id>/file/<fid>/img` 는 「내려받기 전용」 규칙의 유일한 예외다(`issue_file` 머리말).

### 저장 표와 옛 경로

보낸 글의 정본은 `issue_session_chat` 표다. 이름이 `issue_chat` 이 아닌 것은 구글 채팅 전달(#596)이 그 이름을 먼저 쓰기 때문이다. 이 패널은 우편함(`codeinbox`)과 엔진(`ai_sessions.fetch_session`)을 더는 쓰지 않는다. `/code` 의 코드 코멘트 바구니(`codesend`)만 우편함을 계속 쓴다.

## `chathold.py`·`sentact.py`

보낸 글의 취소·멈춤·다시 쓰기·다른 대화로(이슈 #20705)다. 서버 설계는 `specs/2026-12-24-unsend-20705-design.md`, 화면 글과 상태 표는 `specs/2026-12-24-unsend-20705-mockups/decisions.md`, 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「보낸 글」 절이다. 여기는 고칠 때의 조심만 적는다.

### 들고 있기

- 들고 있는 것은 사람이 누른 보내기뿐이다(`console.sessionchat_send` 가 `hold` 를 준다). 예약, 임시저장, 끝난 뒤 보내기, 멈추고 보내기, 카드 답, 결정 답, 「화면 보내기」 머리의 글, 마킹, 이슈 기록 넘기기, 새 대화의 첫 글, 빼라는 글, 다시 보내기, 받아쓴 음성, 모델을 바꾼 뒤의 「이어서 한다」는 바로 간다. 계정 한도, 인계 중 새 세대로 바꿔 보내기, 새 세션으로 넘기는 중(받아 둔다)도 지금 그대로다.
- 넘기는 길은 셋이고 모두 `flush` 를 지난다 — 콘솔 타이머(`tick`), 콘솔이 다시 떴을 때의 대기 일 `chat_hold`(`run_hold`, 15초 고리), 바로 나가는 글 앞의 `flush`·`clear`. 한 번만 가는 것은 행을 잡는 한 문장(`state='hold'` 조건)이다. 취소도 같은 조건으로 겨뤄 하나만 이긴다.
- 차례는 `lock(iid)` 가 지킨다. 넘기기, 끄기, 다시 보내기, `forcerelay._move_old` 가 이것을 쥔다. 타이머와 대기 일은 기다리지 않고 1초 뒤 다시 보며, 넘기기는 이슈마다 데몬 스레드 하나(`_off`)라 느린 소켓이 다른 대화의 때를 늦추지 않는다.
- 잡은 뒤 넣기 전에 콘솔이 죽으면 다시 보내지 않는다(두 번 가는 것보다 낫다). 실패를 못 적으면 메모리(`_owed`)에 두고 1초마다 마저 적는다.
- 때가 되면 사람이 고른 그 세션에 넘긴다. 그사이 꺼졌으면 깨우고, 1시간이 지났으면 `failed` 다. 벽시계가 뒤로 가도 고른 초보다 오래 들고 있지 않는다(`_until`).
- `reason='after'` 는 옮긴 글이다 — 때가 됐을 때 받는 쪽이 일하는 중이면 끼워 넣지 않고 「끝난 뒤」로 간다. `reason='now'` 는 멈춤이 선 때에 「지금 끼워 넣기」를 고른 글이라 풀고 넣는다.
- 콘솔 안 타이머는 시험에서 루트 conftest 가 막는다(`_spawn`, `_pinned`).

### 멈춘 뒤의 글

- 「끝난 뒤」 글의 일 `chat_after` 는 사람이 골랐든 관제소가 돌렸든(멈춤 때문, 멈추고 보내기, 옮긴 글) 턴만 기다린다(`turn_runs` — 백그라운드 명령만 도는 `shell` 에서도 넘긴다, 이슈 #20713). 뒤에서 도는 하위 작업은 등록부가 `busy` 라 기다린다.
- 멈춘 뒤의 글은 `chathold.watch` 가 15초 고리와 함께 1초마다 본다(`WATCH_SEC` 상한). 콘솔이 다시 뜨면 15초 고리만 남는다.
- 같은 세션의 `after` 글은 건 차례로 간다(`_after_older`). 턴이 막 끝나 앞 글이 고리를 기다리는 동안 새로 건 `after`·`stop` 글도 그 뒤에 선다.
- 표식은 직접 쓰지 않고 `sessionctl.stop` 만 부른다(다른 구동기의 세션에는 표식이 없고 그 자리에서 턴을 끊는다). 깨우는 중인 글은 `sessionwake.halt` 다.

### 말풍선의 조작

- `look` 은 DB·파일·시계를 안 읽는 순수 판정이다. 남은 초는 빈 칸(`.sa-n`)으로 내고 화면이 `data-due` 에서 센다 — 숫자를 실으면 지문과 창 모드 도장이 초마다 갈린다.
- 점 셋 끝줄의 「모두 멈춤」·「멈춤 취소」는 말풍선이 아니라 조각 뿌리 `data-sa-tail` 에 한 번 싣고 화면이 메뉴를 열 때 붙인다. 뿌리 세션이 아닌 말풍선만 제 끝줄을 들고 메뉴에 `data-notail` 을 단다.
- 조작 셋은 화면이 본 상태가 아니라 누른 때의 상태로 가른다(`let_go`). 관제소가 든 글(`hold`·`held`·`after`, 띄우기 전 `temp`)이면 취소, 세션에 간 글이 이 글만의 일(`solo`)이면 멈춤, 다른 일도 있으면 취소·옮기기는 빼라는 글(`via='drop'`, 5초 없이 들고 있는 글을 앞지른다), 다시 쓰기는 두고 새 글이 대신한다(`swap`). 모르면 「다른 일도 있다」로 친다.
- 글이 읽힌 자리는 기록 꼬리를 `REACH`(512KB → 4MB → 32MB)까지 넓혀 찾는다. 못 닿으면 못 읽었다고 말한다.
- 답을 못 받은 누름은 `ask=1`(`asked`)로 묻기만 한다 — 새로 취소하거나 멈추지 않는다(처음 요청이 안 닿았으면 그 턴이 몇 시간 뒤까지 돌 수 있다). 화면은 누르기 전에 `talk:owed:<이슈>` 에 적고(`api.owe`) 돌아온 글을 저장한 뒤 지운다.
- 옮기기는 받는 쪽 행(첨부 베끼기 포함)을 먼저 세우고 여기를 놓았을 때만 `fate='move'` 를 적는다. 받는 쪽은 `keep(pin=True)` 로 못박아 두어 여기를 놓기 전에 안 넘어간다. 옮기는 동안의 취소는 그 글의 `_moving` 잠금만 기다린다(`lock` 과 함께 잡을 때는 `_moving` 이 먼저다). 이미 옮긴 글을 또 옮기면 앞 대화가 안 넘긴 글을 거둔다.
- `fate`(`stop`·`drop`·`swap`·`move`)와 `fate_row`(대신한 글이나 옮겨 간 글). 새 글이 안 가게 되면(`failed`·`withdrawn`) 앞 글을 되돌린다(`unswap`·`lost`, 상태를 바꾸는 `tracker` 함수가 부른다). 행을 지우는 쪽은 직접 `unswap` 한다. 들어갔는지 모르면 이음을 둔다.
- 팀으로 올린 이슈는 올리기 전 번호에도 글이 있다 — `tracker.talk_ids` 로 읽는다.
- 한 줄 미리보기(대화 목록·검색 따위)는 함께 간 「… 대신 이 글을 따른다」 줄을 뗀다(`sentact.split_swap`, `screensend.bare`). 말풍선에는 남는다.
- 화면(`web/sentact.js`): 누른 자리는 600ms 동안 안 눌리고, 그림을 누르고 있는 동안은 대화를 안 그린다. 고르는 창은 글 칸을 잠그고(`composeLock('move')`), 대화가 바뀌면 `wdBack.leave` 로 닫는다. 내 글의 그림 첨부는 답이 올 때까지 64px 이다(`.sa-line:not(.ok)`).

## `talkflow.py`·`talkview.py`

이슈 하나에 두 면이 있다(이슈 #2245). 정보 면은 지금 상세(`/issues/<id>`)이고, 대화 면(`/issues/<id>/talk`)은 머리 줄 + 흐름 + 바닥 칸이다. 설계는 `specs/2026-12-02-issue-talk-face-design.md` 다.

| 주소 | 하는 일 | 쓰나 |
|---|---|---|
| `GET /issues/<id>/talk[?session=<sid8>]` | 페이지(`talkview.render_page`) — 머리 줄·빈 흐름 틀·바닥 칸(옛 패널 붙박이를 옮김)·시트 자리. `commits.discover` 를 한 번 불러 메모(`commits.remember`)를 채우고, 응답 뒤 열람을 적는다 | 커밋 메모·열람 기록만 |
| `GET /issues/<id>/talk/flow?sid=&from=&before=&session=&stamp=&wait=1` | 흐름 조각(`render_flow`). 세션 대화 조각과 같은 stamp·304·wait 계약이고 같은 자리(`_WAIT_SLOTS`, 8개)를 나눠 쓴다 | 아니 |
| `GET /issues/<id>/talk/state` | 정보 면 대화 탭 상태 한 칸(`tab_state`) — 30초마다, 기다리지 않는다 | 아니 |
| `GET /issues/<id>/talk/tool?sid=&tid=` | 도구 호출 하나의 결과 전문(`render_tool` → `talkhl.result_all`) — 「전부 펼침」의 [다 보기]. 이 이슈 실의 sid 가 아니거나 `tid` 꼴(`^[A-Za-z0-9_-]{1,80}$`)이 어긋나거나 없는 호출이면 404. 기다리지 않고 메모하지 않는다 | 아니 |
| `GET /issues/<id>/talk/img?sid=&tid=&n=` | 도구 호출 `tid` 의 결과에 든 `n` 번째(0부터) 그림 한 장(`img_for` → `talkmedia.image_blocks`). 경계는 `talk/tool` 과 같고 `n` 은 ASCII 숫자 1~4자리만 받는다. 형식은 푼 바이트의 `raster_type` 이다. 기다리지 않고 메모하지 않는다 | 아니 |
| `GET /issues/<id>/talk/task?sid=&id=&v=` | 백그라운드 작업 하나의 상세 JSON(`render_task` → `bgtasks.detail`, 이슈 #20124). 경계는 `talk/tool` 과 같고, 세션이 꺼졌거나 그 프로세스가 띄운 작업이 아니면 404. `v` 가 지금 판 표시와 같으면 본문 없이 304. 기다리지 않는다 | 아니 |

주소 파서(`console.parse_issue_path`)는 `talk` 를 허용목록에, `talk/flow`·`talk/state`·`talk/tool`·`talk/img`·`talk/task` 를 `session/kill` 같은 4조각 예외로 받는다. 동작 표에 칸이 없어 POST 는 404 다. 보내기는 그대로 `POST /issues/<id>/sessionchat` 다. 기다리는 요청의 세 갈래(바로 그림·자리 없음·기다림)는 `console._wait_reply` 하나가 세션 대화 조각과 함께 맡는다.

조립 차례(`talkflow.build`)는 실(`threads`, 회차는 `created` 오름차순 1부터) → 창(`window`, 기본은 마지막 실의 시작) → 이력 사건(`timeline.events`, 커밋은 메모) → 같은 사실 합치기(`pair`) → 실마다 이음매와 세션 줄(받는 세션만 `session_view(full=True)`) → 겹침 줄 → 시각·종류 순위·파일 순서로 정렬 → 연속 도구 묶음이다. 같은 사실 합치기 표 `PAIRS` 는 대화 로그↔내 말풍선, 결정 답 로그↔결정 답, 머지 대기 로그↔머지 요청, 잔여 본문 로그↔인계 이음매, 현장 전달 로그↔내 말풍선 다섯 짝이다. 짝을 못 찾으면 두 줄 다 그리고, 합치기는 대화 면 그리기 안에서만 한다(정보 면 타임라인은 그대로).

「N회차 끝남」은 그 세션의 기록에서 그린 마지막 줄보다 앞에 서지 않는다(이슈 #20637). `timeline.round_ends` 의 때는 초까지라 같은 초에 쓴 답과 턴 끝 줄보다 앞섰고, 세션 제공자의 집계가 늦으면 몇 분씩 앞설 수 있다. 밀린 줄은 때도 그 마지막 줄의 것이다.

기본 받는 세션(`default_sid`)은 열린 인계 잠금의 `new_bg` 실 → 등록부에 산 행이 있는 가장 새 실(등록부를 못 읽으면 agents pid) → 흐름에 대화가 실리는 가장 새 실 → 가장 새 실 차례다. 실이 없으면 잠금 `none`, 고른 실이 보관 지났으면 `expired` 이고 바닥 칸이 글 칸을 막고 보내기 자리에 정보 면 띄우기 링크를 둔다(판단 26).

칠한 카드 칸은 `talkhl.memo` 가 내용 지문(sha1)으로 콘솔 메모리에 둔다(LRU 4096칸·값 글자 수 합 32MB). 흐름 조각은 stamp 가 바뀔 때마다(세션이 일하면 몇 초마다) 통째로 다시 그려지는데, 판 2 계획 실측 ①에서 메모 없이 칠하면 그리기마다 #1896 은 +21ms, #2238 은 앞 회차를 부른 뒤 +100ms 였고 메모가 맞으면 열쇠 셈 ~1ms 다. pygments 공백 토큰(`<span class="w">`)은 벗긴다 — 칠한 칸 바이트가 원문 대비 ×2.4 에서 ×2.0 으로 준다. `talkhl` 은 `codeview`·`pygments` 를 함수 안에서 부른다(`sessionchat` 을 싣는 CLI 가 `codeview` 적재를 물지 않게).

### 대화 면 도장(`talkview.flow_stamp`)

꼴은 세션 대화 stamp 와 같은 `<받는 세션 등록부 status>|<sha1 16>` 이다. 다만 세션 하나가 아니라 이슈 한 벌이다 — 계획 실측 ①에서 세션마다 `fragment_stamp` 와 `path_for` 를 부르면 #438(세션 84) 한 번이 87.3ms(0.2초 간격의 44%)였고 그 88% 가 없는 기록의 glob 이었다.

- 기다리는 요청은 앞 단(`console._talk_look`)이 달라졌을 때와 5초마다만 이 도장을 잰다(위 「stamp 가 담는 값」의 `glance`).
- 기록 자리는 요청 하나가 쥐는 `memo["paths"]` 에 한 번 푼다. 없는 기록은 세션 행 `created` 가 `RESOLVE_FRESH_S`(600초) 안인 실만 회차마다 다시 찾는다(막 뜬 세션은 30초쯤 뒤 기록이 생긴다). `stat` 이 실패하면 없는 것으로 돌린다.
- 세션마다 하던 SELECT 다섯은 이슈 단위로 묶었다 — `issue_session_chat` 의 `issue_id=?` 집계와 상태별 `(COUNT, SUM(id))`, `session_ctl` 의 `sid IN (…)` 집계와 상태별, `perm_ask` 한 번(`sessionchat._perm_rows`). 산 실마다 안 끝난 서브에이전트 기록(`transcript.subagent_stamp`), 자기 작업을 기다리는 서브에이전트 기록(`bgtasks.wait_stamp` — meta 가 `finished` 라 앞의 것에 안 든다), 멈춤 표식(`sessionctl.stamp`)을 더하고, 이 이슈 실 sid 들의 등록부 `status`·`status_at`, 있는 기록의 `(mtime_ns, 크기)`, 받는 세션의 agents `state`, 깨우기 일 판 번호, 요청 인자 넷(`sid`·`from`·`before`·`session`)과 받는 세션·잠금이 든다.
- 이력 묶음은 `PRAGMA data_version`(그 연결 밖의 커밋이면 바뀐다)이 그대로면 `memo["hist"]` 를 다시 쓴다. 바뀌면 이 이슈의 `issue_log`·`issue_commit`·`issue_file`·`issue_report` 의 `COUNT(*)`·`MAX(id)`(리포트는 판정 글 길이까지), `issue_decision` 의 상태별 요약(답하면 행 수가 그대로라서), `merge_request` 의 `COUNT(*)`·`MAX(updated)`, 이 이슈 바뀜 일지, 열린 잠금 `(id, new_bg)`, `issue.updated`, 후속 이슈 수(`parent_id`), 세션 행 지문을 다시 읽는다. 세션 행·열린 잠금·실(`threads`)도 같은 문턱으로 다시 쓴다.
- 바뀜 일지는 `search_journal` 에서 이 이슈 로그 id 의 `('log', rid)` 와 이 이슈 행(`'issue'`·`'issue+logs'`)의 `MAX(seq)` 다. 전역 `MAX(seq)` 면 어느 이슈의 로그 한 줄이 열린 대화 면 모두를 깨운다(시험 `test_other_issue_log_does_not_wake_a_talk_face`).
- 커밋 메모는 도장에 넣지 않는다 — git 스캔으로만 찾는 커밋은 다른 무엇이 바뀌어 다시 그릴 때나 페이지를 다시 열 때 선다(설계 6.6).

어림은 #438 한 번 ≈ 1.2ms(SELECT·`stat`) + 0.26ms(바뀐 회차만, 계획 실측 ①-d)로 간격의 1% 안쪽이다. 정보 면에는 기다리는 요청을 걸지 않는다 — 탭 상태는 30초 `talk/state` 하나다.

## `newround.py`

이어 띄울 수 없는 대화는 셋이다. 작업 폴더(워크트리)가 머지 뒤 지워졌거나, 대화 기록 파일이 없거나(보관 기간이 지나 지워진 것이 대부분이다), 닫힌 이슈가 세션을 띄운 적이 없다.

- 예전에는 글 칸을 잠그고 「세션 띄우기」 링크로 이슈 정보의 머리 줄(`#launch`)에 보냈다. 닫힌 이슈의 그 줄에는 단추가 없어 눌러도 아무 일이 없었다.
  지금은 글 칸이 열려 있고(`data-round` 한 줄이 까닭을 말한다) 보내면 새 회차가 뜬다. 닫힌 이슈는 사람이 누른 띄우기의 규칙대로 진행이 된다.
- 새 회차도 못 띄우면(산 세션이 따로 있다, 조정 이슈, 끝난 조수 대화, 팀원 요청, 뜰 PC 가 닿지 않는다 등) 잠금 `shut` 과 다음에 누를 것(`SHUT_*`)이 선다.
- 띄운 적 없는 열린 이슈는 예전 링크 그대로다 — 그 자리에는 단추가 있다. 등록부를 못 읽으면 산 세션을 모르니 판정하지 않는다.
- 서버도 스스로 판정한다. 화면을 연 뒤에 폴더가 지워졌으면 이어 띄우기 앞에서 새 회차로 돌린다. 마킹과 빼라는 글은 아니다.
- 새 회차는 「보내기」만 띄운다. 예약·임시저장·음성은 사람이 화면 앞에 없을 때 나가므로 닫힌 이슈를 저절로 다시 여는 셈이 된다. 그래서 새 회차가 받을 대화와
  닫힌 이슈의 꺼진 대화에는 조각이 `data-nowhen` 을 달아 「보내는 때」와 녹음을 접는다. 남은 임시저장의 「지금 보내기」는 까닭과 「고치기」로 꺼내 보내라는 말로 거절된다.
  새 회차로 가는 글은 「보내기 취소 시간」(`talk.hold_s`)도 안 거친다 — 뜨는 동안 받아 둔 말풍선에서 되돌린다.
- 겹침은 셋이 막는다. 앞 글이 띄우는 중이면 뒤 글은 받아 두고(`park`), 이슈 화면의 띄우기가 먼저 잡았으면 그 세션이 받고(`issues.launching`), 띄우는 일은 사람이 누른
  띄우기와 같은 선점(`issues._launch_once`)을 지난다.
- 실패 줄과 「다시 띄우기」는 받아 둔 글이 남아 있을 때만 선다(`forcerelay.stage_of`). 회차가 떠서 글을 받은 뒤 콘솔이 다시 뜨면 실패 줄만 남던 것을 막는다.
- 다른 PC 에서 돈 회차는 기록이 없으면 여기서와 같다. 폴더는 여기서 못 보니, 이어 띄우기가 폴더에 못 들어가 진 뒤에 새 회차로 넘긴다(`far_folder_gone`).
- 발사문 끝에 「이번 회차가 뜬 까닭」 절(`note`)이 붙는다. 이게 없으면 새 회차가 이미 끝난 본문을 처음부터 다시 한다.
- 세션 번호가 빈 회차(머지 수리는 번호를 모른 채 적힌다)는 기록 파일 이름으로 푼다(`transcript.sid_of_bg`, `sessionchat.issue_sids`). 흐름만 그렇게 풀고
  보내기는 못 풀어, 멀쩡한 대화가 「보낼 세션이 없다」로 잠겼다.

## `forcerelay.py`

새 세션으로 넘어가기(이슈 #20300, 설계 `specs/2026-12-11-20253-pan3-relay-and-find.md` 3절, 시안 `specs/2026-12-11-20253-pan3-mockups/`)의
서버 몫이다. 화면 이름은 「새 세션으로 넘어가기」 하나이고, 「강제 이어달리기」는 이슈 기록과 이음매에만 쓴다(`GLOSSARY.md`).
화면 계약은 `docs/console-screens.md` 「새 세션으로 넘어가기」 절이다.

### 저장 자리

스키마를 바꾸지 않고 있는 표 둘에 얹는다.

- **넘기는 중 표식 + 단계 행** — `session_ctl` 의 이슈 단위 행 하나(`kind='relay'`, `sid=''`). `state` 는 `asked`(표식 세움·인계문 짓기) →
  `stopping` → `killing` → `launching` → `done` | `failed` 이고 `detail` JSON 에 옛·새 세션, 회차 번호, 일하는 중이었나, 조수인가, 첫 글 행,
  옮긴 글, 인계문과 길이, 실패 갈래(`fail` = `begin`·`stop`·`launch`)와 까닭, 돌려줄 글(`keep`), 누른 사람을 둔다. 표식은 마지막 relay 행이
  앞 넷 가운데 하나이고 `updated` 가 300초(`tracker.RELAY_STALE_SEC`) 안일 때다(`tracker.relay_active`). 세우기(`relay_begin`)와 바꾸기
  (`relay_set`)는 `BEGIN IMMEDIATE` 한 트랜잭션이라 두 기기가 거의 같이 눌러도 하나만 받아들이고, 끝난 행은 다시 활성으로 못 돌린다.
  기존 `session_ctl` 읽는 곳은 `sid` 나 `kind` stop·kill 로 골라 이 행에 닿지 않는다.
- **받아 둔 글** — `issue_session_chat` 행 `state='held'`, `sid=''`, `via='relay'`, `reason` 은 넘길 갈래 `first`(확인 칸 때 글 칸의 글)·
  `gap`(넘기는 동안 보낸 글)·`queue`(옛 세션 큐의 안 읽은 글)·`after`(옛 세션 앞 끝난 뒤 보내기). 깨우기 일의 `held` 는 늘 `sid` 가 차 있고
  `via` 가 비어 갈린다. 넘긴 뒤 행은 `sid` 가 새 세션이고 `via='relay'` 가 남는다(뜻 줄 「n회차에 넘김」).
- **일 기록** — `work.KINDS` 의 `force_relay`(PRIORITY 0). 스레드가 `work.run` 으로 돌려 장부 행이 남을 뿐이고 가드의 정본은 위 행이다.

### 표식이 막는 입구

표식이 선 동안 옛 세션을 깨우거나 다른 세션이 뜨지 않게 막는다.

- 시작·깨우기 — `sessguard.check_start` 가 `RELAY_MARK_WHY`(「새 세션으로 넘기는 중 — 끝나면 다시 한다」)로 거절한다. 수동·자동 발사,
  이어 깨우기, 조수 시작 모두 이 가드를 지난다. 넘기는 일 자신만 `relay_ok=True` 로 지난다(조수 시작은 `guard=` 를 갈아 끼운다).
- 대화 보내기 — `sessionchat.send` 는 보내지 않고 `forcerelay.park_send` 로 `gap` 행을 받아 둔다. 마킹 보내기(`wake_async=False`)는 받아 둘
  약속이 없어 409 로 거절만 한다.
- 예약 발송 — `chatsched` 가 `{"wait": True}` 로 답해 실패로 세지 않고 다시 본다(새 세대로 간다). 사람이 누른 「지금 보내기」는 그 행이 저절로
  가지 않으니 409 `code: relay` 「새 세션이 뜬 뒤 다시 눌러라」다.

### 넘기기 차례

`handle_post` 가 1단계를 하고 곧바로 202 로 답한 뒤 스레드가 `run` 을 돈다.

1. 거절 차례(`refusal`, 모두 409 + `code`) — 조정 이슈(`coord`, coord-handover 로 넘긴다) → 산 세션 없음(`none`) → 관제소가 띄우지 않은 세션
   (`human`, `tracker.owned_bg_ids` 밖) → 인계 잠금(`lease`) → 깨우는 중(`waking`) → 이미 넘기는 중(`busy_relay`). 확인 칸이 본 상태와 지금이
   「일하는 중」 여부로 갈렸으면 `moved`(지금 상태를 실어 보낸다). 글·첨부는 보내기와 같은 400 검사.
2. 표식을 세우고 글 칸의 글·첨부를 받아 둔 `first` 행으로 남긴다. 여기서 끄기 전에 멈추면(첨부 저장 실패·스레드 못 띄움) `failed`/`begin` 으로
   내리고 쓴 글을 `keep` 에 싣는다 — 아무것도 끄지 않았다.
3. 인계문 짓기(조수 이슈가 아닐 때) — 아래 「인계문」. 다른 PC 의 세션이면(이슈 #20676) git 과 HANDOFF.md 를 이 PC 에서 찾지 않고 못 본 까닭을 적는다.
4. 옛 세션 앞 글 옮기기 — 끝난 뒤 보내기와 옛 큐의 안 읽은 글을 받아 둔다(`queue`·`after`).
5. 끄기 — 이슈의 산 세션을 모두 끈다. 세션마다 `sessguard.stop_confirm`(15초) → 안 멈추면 `killing` 으로 바꾸고 프로세스 끝내기
   (`terminate`: SIGTERM, 5초 뒤 SIGKILL, 등록부 행의 `proc_start` 와 지금 `/proc` 시작 시각이 다르면 pid 를 재사용한 남의 프로세스라 손대지 않는다)
   → `claude stop` 한 번 더(작업 기록 지우기). 그다음 가드를 `relay_ok=True` 로 다시 잰다.
6. 띄우기(`launching`) — 보통 이슈는 인계문을 `[잔여 본문]` 으로 남긴 뒤 `issues._launch_core`(옵션은 `manual_launch_opts`, 발사문
   「## 이번 회차」가 그 인계문이다). 조수 이슈는 원장 길(`secretary.start` 또는 열쇠 없는 옛 조수는 같은 걸음을 이 이슈에 바로) — 그 발사문이
   인계문으로 단계 행에 남는다. `launching` 은 `[잔여 본문]` 을 남긴 **뒤** 세운다.
7. 등록 기다리기 — 새 bg 가 등록부에 서고 수신 소켓 파일이 생기기를 60초까지. 행이 끝내 없으면 띄우기 실패 「60초 안에 새 세션이 등록되지 않았다」.
8. `force` 인계 잠금(`sessguard.open_lease`) → 받아 둔 글 넘기기(`deliver` — `first` 가 맨 앞, 나머지 id 순, `after` 는 새 세션의 끝난 뒤
   보내기로) → `done` → 한 번 더 넘기기(바꾼 직후 들어온 글) → 감사 줄
   `[강제 이어달리기] 옛 <sid8> → 새 <sid8> · 인계문 N자`(일하는 중이었으면 「· 일하는 중에 끊음」, 소켓이 아직이면 남은 수).

실패는 둘이다(기록 줄 `[강제 이어달리기 실패] <단계> — <까닭>`).

- **끄기 실패**(`fail=stop`) — 첫 글을 `keep` 으로 적어 표식을 먼저 내리고, 받아 둔 첫 행을 거두고, 옮긴 글을 원래 세션 앞으로 돌리고, 틈 글은
  아직 산 옛 세션 소켓으로 넘긴다. 잠금은 열지 않았고 옛 세션은 그대로다. 화면은 쓴 글을 글 칸에 돌려놓는다.
- **띄우기 실패**(`fail=launch`) — 옛 세션은 이미 껐다. 인계문은 `[잔여 본문]` 에 남았고 받아 둔 글은 다음에 뜨는 세션이 받는다.

예상 밖 예외도 `_lower` 가 `finally` 에서 표식을 실패로 내린다 — 표식이 300초 동안 서서 이슈의 모든 시작·깨우기를 막지 않게.

### 받아 둔 글이 가는 길

넘기기 일이 새 세션 소켓을 못 보고 끝났거나 띄우기에 실패하면 받아 둔 글이 남는다. 넘기는 길은 셋이고 모두 `deliver` 로 간다.
`deliver` 가 행마다 먼저 집고(`tracker.unpark_chat` 한 문장) 보내므로 겹쳐도 한 행은 한 번만 간다.

- 발사 길 — `issues._launch_core`·`_auto_launch` 가 새 bg 를 기록한 뒤 `adopt` 가 그 세션이 서기를 60초까지 기다려 넘긴다.
- 5분 점검 — `tick.deliver_parked` → `deliver_orphans`. 넘기는 중인 이슈는 건드리지 않는다. 깨우기·이어 띄우기는 없다.
- 콘솔 재기동 복구 — `console._relay_recover` → `recover` 가 요청과 대기 일 고리보다 먼저 돈다. 끝나지 않은 relay 행(그 스레드는 이제 없다)을
  「콘솔이 다시 떴다」로 내린다 — 끄기 앞 단계인데 옛 세션이 살았으면 끄기 실패와 같은 되돌리기, 옛 세션이 다 꺼졌으면 띄우기 실패(인계문을
  남긴다). 그다음 `deliver_orphans`.

### 인계문

`gather` 가 기록을 모으고 `build_brief` 가 칸 차례 머리 → 이번 회차 지시(2000자) → HANDOFF.md 경로 → 작업 폴더(`git status --porcelain` 앞
20줄) → 열린 결정(10건) → 이슈 기록 마지막 10줄 → 옛 회차 마지막 사람·세션 글(12개, 글마다 600자) → 더 읽기로 엮는다. 합계 상한은 8000자
(`issues.CONTINUE_BODY_MAX`)이고 넘치면 마지막 글(오래된 것부터) → 이슈 기록 줄 → 열린 결정 → 작업 폴더 줄 → 이번 회차 지시 꼬리 차례로 줄이며
뺀 수를 칸마다 한 줄 적는다. 머리·HANDOFF·더 읽기는 자르지 않는다. 글 칸의 글은 인계문에 넣지 않고 머리에 「사람의 첫 글이 곧 온다」
한 줄만 둔다 — 같은 글이 두 번 가지 않게. 관제소 위치 글자는 `{wd_bin}` 자리표시자, 사람·세션 글과 기록은 `prompt_pieces.protect` 로 감싼다.
API 구동기의 세션(이슈 #20643)이면 작업 폴더 칸에 원래 저장소의 상태를 적지 않는다. 커밋한 것은 `api/<옛 id8>/…` 브랜치에, 커밋하지 않은
것은 옛 상자에만 있다고 적고, 확인 칸도 같은 말을 한다. 새 세션의 클론에서 그 브랜치에 닿는 명령(`origin/api/…`)도 적는다(`box_work`). HANDOFF
칸에는 이슈 번호로 찾은 워크트리의 파일을 쓰지 않는다. 남의 것이다. 그 세션이 저장해 가져온 가장 새 인계문을 앞 4000자(`BOX_HAND_MAX`)까지 글로
싣고(`_box_hand`), 없으면 없다고 적는다. 새 상자는 그 ref 를 못 봐 이름만으로는 읽을 수 없다. 「더 읽기」 칸의 명령이 `<관제소>/bin/session-tail <sid> [--n 40] [--before K]` 다 — 큰 전사도 끝에서부터 넓혀 읽는다.

안전 상수(인계문 8000자, 정지 확인 15초, SIGKILL 유예 5초, 등록 기다림 60초, 표식 낡음 300초)는 설정 항목이 아니라 코드 상수다.

## `bgtasks.py`·`web/talkbg.js`

대화 화면이 도는 백그라운드 작업을 이름으로 말하고 목록과 상세를 여는 데 쓰는 두 파일이다(이슈 #20124). `bgtasks.py` 는 세션 기록에서 작업의 시작과 끝을 읽고, `web/talkbg.js` 는 그 목록으로 글과 판을 그린다. 작업이 목록에 안 뜨거나 끝났는데 남을 때, Claude Code 가 기록 꼴을 바꿨을 때 이 절을 읽는다. 화면에서 보이는 모양은 [`console-screens.md`](console-screens.md) 「백그라운드 작업」 항목이 맡는다.

| 함수 | 하는 일 |
|---|---|
| `running(path, started_at)` | 도는 작업 `items`, 최근 끝 20건 `ends`, 산 하위 에이전트 `subs`(`transcript.signal` 에 그대로 넣는 꼴). 기록 경로나 프로세스가 선 때를 모르면 None 이고, 빈 목록과 뜻이 다르다 |
| `find(path, started_at, tid)` | 작업 하나. 명령 전문, 출력 자리, 끝을 더 준다. `ends` 의 20건 상한에 안 걸린다 |
| `detail(task)` | 상세 응답 하나(`talk/task` 의 JSON)와 판 표시 `v` |
| `wait_stamp(path)` | 자기 작업을 기다리는 하위 에이전트 기록의 시각과 크기. 대화 면 도장에 든다 |
| `name_of(cmd)`, `out_to(cmd)` | 설명 없는 명령의 이름과, 명령이 출력을 돌린 파일의 이름 |

### 시작과 끝을 읽는 자리

본 기록 `<세션>.jsonl` 과 하위 기록 `<세션>/subagents/agent-*.jsonl` 을 읽기만 한다. `assistant` 행, `user` 행, `queue-operation`(`enqueue`) 행만 보고, 글자 찾기는 JSON 으로 풀 줄을 고르는 데만 쓴다. 대화에 인용된 알림 글을 끝으로 읽지 않기 위해서다.

| 종류 | 시작 | 끝 |
|---|---|---|
| 명령(`shell`) | 결과 행의 `toolUseResult.backgroundTaskId`. 시간 초과나 글 전달로 뒤로 넘어간 Bash 도 같은 칸을 남기므로 호출의 `run_in_background` 로 가르지 않는다 | `<status>` 가 있는 `<task-notification>`, 또는 `TaskStop` 결과 |
| 지켜보기(`monitor`) | `Monitor` 결과의 `taskId`. 할 일 도구도 `taskId` 를 남겨 도구 이름으로 가른다 | 명령과 같다. 시한이 차서 끝난 것은 아래 함정을 본다 |
| 하위 작업(`agent`) | `agent-*.meta.json`. 시작 시각은 부른 `Agent` 호출이고, 못 찾으면 제 기록의 첫 행이다 | 끝 알림, `TaskStop`, 앞에서 부른 것은 부모 기록의 `Agent` 결과 |
| 그 밖의 작업(`other`) | Bash 가 아닌 도구의 결과에 `backgroundTaskId` 가 있을 때 | 명령과 같다 |

- 하위 작업이 띄운 명령의 끝 알림도 본 기록에 온다. 하위 작업이 스스로 멈춘 명령은 그 하위 기록의 `TaskStop` 결과로만 남는다. 그래서 끝은 모든 파일에서 모아 작업 번호로 짝짓는다.
- 시작과 끝 사이가 p99 4.4MB 라 꼬리만 읽으면 시작을 놓친다. 처음 한 번 통째로 훑고 그 뒤는 늘어난 바이트만 읽는다. 파일이 줄었거나 바뀌었으면 처음부터 읽고, 개행 없는 마지막 줄은 다음에 읽는다. 최근 3일 세션 522개의 첫 훑기는 p50 13ms, p99 194ms, 최대 373ms 였고, 디스크에서 가장 큰 기록(391MB)은 1.3초였다(2026-12-09).
- 기억하는 파일은 256개까지다. 넘으면 오래 안 본 세션부터 통째로 버리고, 지금 보는 세션은 버리지 않는다.
- 강제로 죽은 프로세스의 작업은 끝이 안 남는다. 등록부 `started_at` 보다 먼저 시작한 작업은 시작도 끝도 버린다. 앞 프로세스가 띄운 하위 작업을 지금 프로세스가 이어 띄운 것도 이 때문에 목록에 없다.

### 기록의 함정

고칠 때는 `tests/test_bgtasks.py` 에 같은 꼴의 시험이 있는지 먼저 본다. 건수는 실제 기록에서 센 것이다(2026-12-08 ~ 12-09).

- 기다린다는 알림은 끝이 아니다. 자기 명령을 기다리며 턴을 닫은 하위 작업은 meta 가 `finished: true` 이고 알림도 `<status>completed` 다. 요약 글의 「is waiting on its own background work」로만 갈린다. 요약은 마지막 따옴표 뒤만 본다. 따옴표 안은 사람이나 세션이 쓴 설명이다.
- 알림을 호출 번호로 짝지으면 끝을 놓친다. 기다린다는 알림과 그 뒤에 오는 둘째 알림에는 `<tool-use-id>` 가 없다. `<task-id>` 로 짝짓는다.
- 지켜보기의 `<status>` 없는 알림은 대개 새 줄이 왔다는 것이지만, 시한이 찬 지켜보기도 `<status>` 없이 끝난다. `<event>` 글이 「[Monitor expired after」로 시작하면 끝(`stopped`)이다. 640개 가운데 101개가 이렇게 끝났다. `<event>` 와 `<result>` 안의 태그는 남의 글이라 읽지 않는다.
- 자기 작업을 기다리는 하위 작업을 아무도 안 깨우는 때가 있다. 명령이 끝나면 1초 안에 깨어났지만(76건 모두), 마지막 작업이 시한이 찬 지켜보기면 깨어나지 않았다(7건 모두, 네 시간 넘게 선 것도 있다). 마지막으로 끝난 것이 지켜보기이거나 중단된 작업이면 그 하위 작업도 끝난 것으로 친다. 겹겹이 기다리면 속부터 판정한다. 틀려서 깨어나면 기록에 행이 늘어 다시 실린다.
- Esc 로 끊긴 하위 작업은 끝 알림이 없고 `finished` 도 없다. 제 기록의 마지막 말이 「[Request interrupted by user」로 시작하는 것으로 안다. 그런 8건 가운데 `stoppedByUser` 가 선 것은 하나였다.
- 멈춘 하위 작업에는 `finished` 가 생기지 않는다. `TaskStop` 결과, 끝 알림, `stoppedByUser` 로 안다. `transcript.subagents` 는 `finished` 만 보므로 멈춘 것을 계속 싣는다. 세션 목록이 같은 판정(`subagent_stamp`)을 쓰므로 거기를 고치지 않고 여기서 따로 판정한다.
- 이어 띄운 하위 작업은 앞 회의 끝 알림을 그대로 갖고 있다. 끝보다 늦은 말이 기록에 있으면 앞 회의 끝을 쓰지 않는다. 다시 끝난 뒤 새 알림이 오기 전에는 잠깐 앞 회의 끝을 줄 수 있어, 화면은 끝이 바뀌면 상세를 다시 받는다.
- 갈라 띄운(fork) 하위 작업의 기록은 부모의 행을 베껴 시작하고, 자기를 띄운 호출의 결과까지 들어 있다. 명령은 부모의 것으로 두고 `Agent` 결과는 부모 기록에서만 읽는다.
- 지켜보기의 시작 행에는 출력 자리가 없다. 임시 폴더에서 세션 번호로 찾는다. 기록 폴더 이름으로 지으면 워크트리로 옮긴 세션에서 어긋난다(7일 416개 가운데 225개). 그 파일은 첫 줄을 쓸 때 생긴다 — 세션의 임시 폴더가 있는데 파일이 없으면 「아직 출력이 없다」이고, 폴더도 없으면 「이 컴퓨터에 없다」다.

### 상세와 출력 파일

`GET /issues/<id>/talk/task` 의 몸통은 `talkview.render_task` 다. 세션 경계는 `talk/tool` 과 같은 `_tool_thread` 이고, 거기에 더해 세션이 살아 있고 그 프로세스가 띄운 작업일 때만 연다. 파일 경로는 요청에서 받지 않는다. 기록에 적힌 자리를 풀었을 때 Claude 임시 폴더의 그 세션 `tasks/<번호>.output` 이어야 하고, 뿌리부터 한 칸씩 링크를 따라가지 않으며 열어 보통 파일인지 확인한다. 명령이 출력을 돌린 파일은 이름만 주고 열지 않는다. 명령 글에서 뽑은 경로를 열면 화면이 아무 파일이나 읽는 길이 된다.

- 출력은 끝 200줄과 16KB 가운데 작은 쪽이다. 색 코드와 제어 글자를 걷고, CR 로 덮어쓴 진행 줄은 마지막 조각만 남긴다.
- 하위 작업은 출력 대신 지금 하는 일, 마지막에 한 말, 최근 도구 다섯, 맡긴 글을 준다. 기록 꼬리 64KB 에 말도 도구도 없으면 1MB 를 다시 읽는다. 그림을 읽은 결과 한 행이 64KB 를 넘기도 한다.
- 판 표시 `v` 에는 파일의 시각과 크기 말고도 하위 작업의 기다림과 하는 일, 끝 상태가 든다. 하위 작업이 띄운 명령이 끝나도 하위 기록은 그대로라 파일만 보면 낡은 글이 304 로 남는다.
- 열린 상세는 2초마다 물으므로 `ops.log` 에도 2초마다 한 줄이 남는다.

### 화면 쪽

`web/talkbg.js`(`window.WDTalkBg`)의 앞쪽은 DOM 을 모르는 함수다. 차례(`order`), 세기(`tops`, `sum`), 글(`meta`, `doing`, `endOf`), 줄의 속(`tailHtml`, `lineHtml`)을 짓는다. 뒤쪽은 줄을 누르면 열리는 판이다. 줄 단추를 세우고 걷는 것은 `web/sessionchat.js` 의 `bgSync` 다. 싣는 차례는 `web/busy.js`, `web/talkbg.js`, `web/sessionchat.js` 다.

- 목록은 흐름 조각의 신호(`data-sig` 의 `bg` 와 `ends`)로만 그리고 따로 묻지 않는다. 수와 대표 이름도 화면이 그 목록에서 센다. 폰 줄, 넓은 창 줄, 폰 부제, 모델 시트가 같은 수를 말해야 해서 `sum` 하나를 쓴다.
- 초와 출력처럼 글만 바뀌는 자리는 그 글만 고친다. 줄이나 판을 통째로 갈면 누르고 있던 단추가 사라져 누름이 먹지 않고 초점도 잃는다.
- 판의 그릇은 손가락 화면에서 셸 시트(`esqSheet`)이고 그 밖에서는 뿌리의 `.tk-bgp` 다. 셸 시트의 목록에서 상세로 가면 `esqSheet.step` 이 기록 칸을 하나 더 쌓아 뒤로 가기가 목록으로 돌아온다.

시험은 `tests/test_bgtasks.py`(기록과 출력), `tests/test_talk_routes.py`(주소와 경계), `tests/test_talkbg_js.py`(글과 판), `tests/test_busy_js.py`(판정), `tests/test_sheet_talk.py`(시트 걸음)다.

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
- 쓰던 글과 고른 곳은 이 기기에 `wd-ss-draft` 로 14일 남는다(`web/keep.js`, 이슈 #20683). 그림은 남기지 않는다. 한 창 여러 칸의 칸은 `sessionStorage` 에 남고
  이름에 칸 번호가 붙는다(`wd-ss-draft:<칸>`) — 칸 번호가 창마다 t1 부터라 기기에 두면 다른 창의 칸에 글이 선다. 셸이 칸을 닫을 때 지운다(`web/desk.js` `forget`).
- 칸의 글은 기기에도 여벌을 하나 둔다(`wdKeep` 이름 `ss-left:<셸 창의 표>:<칸>`, 14일). 셸 창을 닫거나 PC 를 다시 켜도 남기려는 것이고, 보내거나 비우거나 칸을 닫으면 함께 지운다.
  셸은 제 표(`sessionStorage` `wd-ss-uid`)와 같은 이름의 잠금(`navigator.locks`)을 사는 동안 쥔다(`web/desk.js` `alive`). 빈 화면 보내기 창을 열면 잠금이 없는 표의 여벌 가운데
  가장 새 것을 받아 「이어 쓰는 중」 줄과 함께 세우고 제 것으로 옮긴다(`web/screensend.js` `take`, 셸 밖의 화면도 같다). 새로 읽는 셸은 잠깐 잠금이 없어, 떠난 지 5초가 안 된 창의 글은
  5초를 채워 다시 묻고 받는다. 보내는 중이거나 답을 모르는 글의 여벌에는 표(`sent`)가 붙고, 받은 창의 줄이 「보내졌는지 모른다」를 함께 말한다. 그림은 여벌에도 없고, 창을 열 때 그 화면을 새로 찍는다. 잠금이 없는 브라우저에서는 여벌을 두지 않는다.
- 묻는 것이 둘이다. `hold()` 는 창이 열렸거나 찍는 중·보내는 중이라 지금 문서를 걷으면 안 된다는 뜻이고, `web/fresh.js`·`web/slot.js`·`web/mq.js` 의 타이머와
  `web/desk.js` 의 `writing`(덮기, 뒤로, 쉬게 하기)이 묻는다. 화면을 스스로 다시 읽는 새 타이머도 이것을 묻는다. `kept()` 는 칸을 닫으면 잃는 글이 있다는 뜻이고
  `web/desk.js` 의 `losing`(닫기 확인, 「쓰는 중」)만 묻는다. 남은 글을 `hold()` 에 넣으면 현황 칸이 말없이 멈춘다.
- 칸이 뒤에 있는 동안 답이 와도 초점을 옮기지 않는다(`focus`). 가려진 iframe 안의 `focus()` 도 앞 칸의 키 입력을 가져간다.
- 폰의 기록 칸 수는 열린 층 수(창, 보낼 곳 목록, 크게 보기)와 늘 같다. 뒤로 가기 한 번이 맨 위 층 하나를 닫는다.
- 폰 머리에는 화면 보내기 단추가 그려지지 않는다(이슈 #20111 판 4, 시안 결정 45·58). 누른 단추가 그려지지 않았으면 찍는 동안 도는 표시는
  떠 있는 메뉴를 여는 단추(`label.fabmain`)에 서고, 창을 닫은 뒤 초점도 그리로 간다(`seen`). 마킹 띠의 「화면 보내기」도 같다. 마우스 창은
  그대로 머리 단추다.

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
  보냈는데 아직 안 올라간 요청이고, 출처가 「팀원 요청」(`tracker.ASK_SRC`)인 이슈는 만든 사람이 나여도 뺀다(이슈 #20494 — 답이 돌아온 요청을 정리자나 판 깨우기가 집지 않게). 뒤의 것을 보낸 콘솔이 저절로 집으면 「클로드」가 함께 올라간다. 이슈 정리자(`steward`)와 분류
  제안(`issue_triage`)이 그렇고, 판 깨우기(`batch.wake_waiting_pans`)는 열려 있는 것 가운데 이 콘솔에서 예약을 건 것만 깨운다. 본문에 붙여 넣은 장부의
  날짜로 뜨지 않게 하려는 것이다. 진행인 것은 다른 사람이 일하다 넘긴 것이라 깨운다. 사람 손 없이 이슈를 골라 모델이나 세션에 넘기는 일을 새로 만들면 같은 조건을 건다.
- 담당자의 화면에서 받은 요청은 `flow.received` 하나가 정한다(판단 48·49). `tracker.received_clause` 에 걸린 열린 이슈 가운데 담당자가 아직 손대지
  않은 것이다. 띄우거나 닫거나 보류·보관·예약하거나 선행을 걸면 나간다. 보낸 사람이 본문에 붙여 온 장부는 예약도 닫을 차례도 아니다. 이슈
  목록의 작업 목록는 「내 차례」에 「받은 요청 · <보낸 사람>」으로 세우고(목록 상한 밖이거나 사슬 뒤에 숨은 것도 제 행으로), 알림 화면은 그
  묶음을 접지 않는다. 만든 순과 이슈 상세 머리는 이 잣대를 안 쓰고 장부 글을 그대로 읽어(`reserve.of`) 붙여 온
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

## 팀원의 화면 마킹이 담당자에게 가는 길(`markreq.py`·`markbatch.py`·`teammarks.py`·`web/mark_keeper.js`, 이슈 #20442)

팀원이 화면에 찍은 마크가 관제소 담당자의 「받은 요청」이 되는 길이다. 화면 쪽 규칙은 [`console-screens.md`](console-screens.md) 「화면 마킹」의 「팀원의 마크는 담당자에게 간다」에 있다. 이 길의 파일 넷과 그 곁(`issues._mark_card`·설정 카드)을 고치기 전에 읽는다.

### 본문 꼴 `markreq.py`

- 보내는 쪽(`body`)과 받는 카드(`parse`)가 한 모듈이라 꼴이 한 곳에 있다. `parse` 는 읽은 마크로 `body` 를 다시 지어 받은 글과 한 글자라도 다르면 None 이다. 사람이 고친 본문이나 메모로 꾸민 가짜 마크를 카드가 마크로 믿지 않는 기계 보증이 이 도로 짓기 대조다. 메모의 `> ` 접두어는 보조다.
- 자리가 하나인 마크의 본문은 이슈 #20568 앞과 바이트까지 같다. 자리가 둘 이상이면 메모 뒤에 `inbox.mark_body(places=, screens=)` 의 꼴(화면마다 `화면 N:`, 그 밑에 `자리 N:`)이 오고, 읽은 마크 dict 에만 `places`·`screens` 가 든다. 제목의 「N곳 · 」은 자리 수다. 옛 담당자 콘솔은 여러 자리 본문을 마크로 못 읽어(`parse` 가 None) 쓰인 그대로 보이고 그림은 첨부로 붙는다.
- `body` 는 마크 0개, 한 줄 칸의 줄바꿈, 빈칸이 든 `path`·`pic`·`login`, 그림 줄이 모호한 마크에서 ValueError 를 낸다. 보내는 쪽(`markbatch`)이 입력을 정리하거나 잡아야 한다. 팀 포털 마크는 그림 줄 대신 `찍은 사람`·`팀 포털 마크: #<번호>` 줄을 싣는다.
- 출처는 둘이다. 팀원이 보낸 것은 `tracker.MARK_SEND_SRC`, 담당자 콘솔이 포털에서 지은 것은 `tracker.PORTAL_MARK_HEAD` 로 시작하는 글이다. 받은 요청의 조건은 `tracker.received_clause`, 저절로 못 띄우는 갈래(`by_hand_clause`)에도 둘 다 든다 — 세션은 사람이 「띄우기」를 누를 때만 뜬다.

### 보낼 마크 묶음 `markbatch.py`

- **상태는 파일 하나**(DB 곁 `markbatch/state.json`)이고 메모리에 사본이 없다. 조작마다 잠금 안에서 읽고 고쳐 쓰므로 콘솔이 내려가도 다시 뜬 콘솔이 같은 묶음을 본다. 그림은 그 곁 `<열쇠>.jpg`(자리가 둘 이상인 마크는 자리마다 `<열쇠>-<자리 번호>.jpg`)이고 상태가 가리키지 않는 것은 조작 끝에 지운다. 사본 DB 로 뜬 콘솔은 DB 곁 폴더를 쓰므로 산 콘솔의 묶음을 가져다 보내지 않는다. 못 읽는 상태 파일은 그림과 함께 `broken-<때>` 로 치우고 닫을 때까지 서는 알림을 세운다.
- **보내기는 잠금 밖이다.** 팀 서버가 1분 넘게 안 답할 수 있어서다. 때가 된 마크를 먼저 `jobs` 로 옮겨 적어 제목·본문·그림 이름을 굳힌 뒤 `newissue._to_keeper`(출처 `MARK_SEND_SRC`)를 부른다. 도중에 죽으면 굳힌 글로 다시 부르고 `newissue._sent_before(since=…)` 가 같은 이슈를 찾아 이슈가 둘이 되지 않는다. 다섯 번 실패하거나 담당자가 없으면 인박스에 담는다. 어느 길이든 마크는 이슈, 인박스, 이 폴더 중 한 곳에 있다.
- 상수는 유예 10초(`GRACE_S`)와 한 묶음 마크 20개(`MAX_MARKS`)·그림 20장(`issue_file.MAX_UPLOAD_FILES`), 그림 하나 8MB 다. 넘기면 담지 않고 409 로 까닭을 말한다. 더 담을 수 있는 그림 수는 `status()` 의 `room` 이다. 「저절로 보내기까지」는 설정 `mark.quiet`(분)이다. 유예 중에 새 마크를 담으면 유예를 풀고 다시 센다. `hold`·`release` 는 둘 다 저절로 갈 때를 지금부터 새로 센다.
- 라우트는 `GET /mark/batch`, `GET /mark/pic/<열쇠>`, `POST /mark/add`, `POST /mark/op`(`send`·`undo`·`drop`·`undrop`·`dropall`·`hold`·`release`·`hush`)이고 스레드는 `mark-batch` 다(`console.py`). 담당자가 따로 있는지는 `markbatch.goes_to`, 화면에 알리는 것은 `inbox.mark_status` 의 `to`·`batch` 다.

- **담기의 폼은 `/inbox/mark` 와 같다**(이슈 #20568). `id`(쓰는 마크의 id)·`payload`·그림 칸 `pic<n>` 을 받고 `markonce.run` 으로 감싼다. 묶음의 열쇠는 `id` 가 아니라 `id` 와 payload 의 지문이다. 쓰는 마크는 받은 자리만 빼고 남은 자리를 같은 id 로 또 보내므로, id 를 그대로 쓰면 앞 마크를 덮거나 `recent` 에 걸려 말없이 사라진다. 옛 폼(`key`·`pic`)도 받는다(배포 때 떠 있던 탭).
- 자리가 둘 이상인 마크는 첫 자리를 비추는 옛 칸에 `places`·`screens` 를 더해 적는다. 옛 코드로 되돌리면 첫 자리의 마크로 읽혀 멈추지 않지만 그림은 안 간다.

### 팀 포털 가져오기 `teammarks.py` 의 더한 것

- `auto_tick`(스레드 `team-marks`, 1분 고리)이 두 가지를 한다. 먼저 닫힌 이슈의 마크에 「처리함」을 적고(`settle_closed`, 가져오기를 꺼도 어느 콘솔에서나 돈다), 그다음 설정 `mark.portal` 분이 지났고 포털 주소가 있고 담당자 콘솔(`_is_keeper`)일 때만 `pull` 한다. 설정 값은 `"10"`·`"30"`·`"60"`·`"0"`(끔)이고 읽는 쪽이 `int` 로 바꾼다.
- `pull` 은 손 단추와 같은 함수이고 `_pull_lock` 하나로 겹치지 않는다(60초 기다려도 못 얻으면 사유 `busy`). 담당자가 아닌 콘솔에서는 모든 마크가 인박스 조각이다. 담당자 콘솔에서는 남의 마크가 찍은 사람(대소문자 무시)마다 받은 요청 이슈가 된다. 만들기 전에 이미 실린 마크를 빼므로(`_carried`) 커서를 올리기 전에 죽어도 같은 마크가 두 이슈가 되지 않는다.
- 닫힘 지켜보기는 `setting` 표 `team_marks.watch`(`{"<이슈>": [마크…]}`)다. 이슈를 세우면 `link_issue` 가 더하고, 만든 뒤 더하기 전에 죽은 틈은 `adopt_orphans` 가 다음 바퀴에 메운다. `settle_closed` 는 닫힌 이슈만 보고, 마크마다 읽기 토큰으로 포털 상태를 읽어 아직 열려 있는 것에만 되적기 쓰기 토큰으로 상태 `done` 을 적고(팀원이 적은 처리함·버림과 처리 메모는 덮지 않는다) 지켜보기에서 뺀다. 못 적으면 목록에 남겨 다음 바퀴에 다시 하고 이슈 로그는 이슈마다 한 번만 남긴다.
- 결과는 `team_marks.auto`(마지막으로 된 시각, 안 된 시각, 까닭 키)이고 `auto_state` 가 설정 화면에 준다. 되던 것이 안 되기 시작할 때만 알림 한 번(`/settings#sec-g-mark` 로 간다). 까닭 글은 `REASONS` 한 표다.

### 받은 카드와 안 하고 닫기

- `issues._mark_card` 가 「<보낸 사람> 님이 찍은 곳 N」(포털은 「님이 팀 포털에서」, 내가 보낸 것은 「내가」)을 그린다. N 은 자리 수이고, 자리가 둘 이상인 마크는 번호와 메모 하나 밑에 화면마다 이름 한 줄과 그 화면의 자리들이 선다(`_mark_spots`). 그림은 첨부를 이름으로 찾는다 — `_sent_file` 의 「첫 그림」 짐작을 쓰지 않아 마크 둘이 같은 그림을 집지 않는다. 마크 글은 모두 이스케이프한다. 화면 보내기 이슈는 `_sent_card` 그대로다.
- 「안 하고 닫기」는 `next_view.close_slot` 이 머리 줄 단추 칸 끝에 다는 접이(`details.rq-close`)이고 폰의 「이 화면」 칸에도 같은 이름이 있다. `issues.handle_state` 가 `end=절단`·`why`(한 줄, 300자)·`stay=1` 로 받아 닫고 이슈에 머문다. 까닭이 있으면 로그는 `[절단] <까닭>`, 없으면 `[절단] 화면에서 닫음` 이다. 올라가기를 기다리던 보낸 요청(화면 보내기·화면 마킹 보내기)을 사람이 닫으면 `teampromote._ready` 가 서버에 새 이슈를 아직 안 만든 줄(`new_id IS NULL`)만 지워 올리지 않는다.

### 설정 카드 `settings_page.py`

- 카드 「화면 마킹」은 저장 폼 안에 서되 팀에 든 콘솔에만 선다(`_mark_state` 가 None 이면 카드째 없고 절 이동 칩도 없다). 칸은 `defaults` 그룹 `mark` 의 `mark.to`·`mark.quiet`·`mark.portal` 이다. 담당자가 나이면 `mark.portal` 만, 아니면 앞 둘이다. 「내 인박스에 담는다」면 `mark.quiet` 줄은 `hidden` 으로 그리고 `web/settings.js` 가 고르는 즉시 맞춘다.
- 안 그린 칸은 폼에 안 실리고 `handle_save` 는 안 온 칸을 건너뛰므로 그 칸의 저장값은 그대로다. 수 칸 `mark.quiet` 은 폭이 있어 숫자 칸으로 서고 시험(`tests/test_settings_number.py`)은 팀에 든 콘솔로 렌더해야 이 칸을 찾는다.
- 저절로 가져오기가 안 되면 `mark.portal` 줄 밑에 시각·까닭(`teammarks.REASONS`)·「마크는 팀 포털에 남아 있고, 고치면 밀린 것까지 온다」가 `role="alert"` 로 선다. `mark.portal` 이 「끔」이면 서지 않는다.
- 시험은 `tests/test_markreq.py`·`test_markreq_recv.py`·`test_markbatch.py`·`test_mark_keeper_places.py`·`test_teammarks.py`·`test_teammarks_link.py`·`test_mark_keeper_js.py`·`test_settings_page.py` 에 있다.

## `talkmine.py`·`talkdrawer.py`

대화 면에서 내가 보낸 글을 다시 찾는 길(이슈 #20071)의 서버 두 모듈과 화면 두 모듈이다. 화면에서 보이는 동작은 [`console-screens.md`](console-screens.md) 「내 글 찾기」·「＋ 서랍 순서 바꾸기」가 정본이고, 여기는 고칠 때의 조심만 적는다.

- **「내 글」의 정의는 거둔 행(취소한 글)과 빼라는 글을 뺀 전부다.** `talkmine._LIVE`(`tracker.CHAT_MINE AND state<>'withdrawn'`)는 수(`count`)와 판 표시(`version`)가 쓰는 조건이고, 항목(`items`)은 짝 맞추기에 거둔 행까지 읽어야 해서 같은 뜻을 파이썬에서 거른다(거둔 행과 `via='drop'`, 받아 둔 빼라는 글) — 정의를 바꾸면 두 곳을 같이 고친다. 터미널 글·발사 지시문은 `issue_session_chat` 에 없어 안 든다. 항목의 `key`(흐름 줄의 `data-k`)는 흐름이 그 글을 그리는 규칙(`talkflow.drawable`, 이력 줄 `talkview._hist_key`)을 그대로 따라 정한다 — 흐름 규칙을 바꾸면 `_keys` 도 같이 본다. 말풍선 그릴 줄이 없으면 이력 줄 열쇠로, 로그도 없으면 `m:<mid>` 그대로 둔다. `_keys` 는 세션(`?session=`)을 모른다 — 그 면은 같은 sid 실 글을 말풍선으로 그리기도 하니 JS(`lineOf`)가 열쇠로 못 찾으면 `m:<mid>` 로 한 번 더 찾는다.
- **판 표시는 `"수:MAX(id):MAX(updated)"`**(거둔 행 제외, 없으면 `"0::"`)이다. 글이 더해지거나 거둬지거나 상태가 바뀌면 달라진다. `GET talk/mine` 은 `talk/state` 처럼 패널 지평의 세션 목록 캐시를 먼저 쓰고(`peek_agents(PANEL_AGENTS_AGE)`) 기다리지 않는다.
- **`web/talkmine.js` 는 줄을 건드리지 않는다.** `.sc-log` 줄의 class·`data-k`·지문을 바꾸면 흐름의 줄 대조(`foldSync`)가 깨진다. 가리킴은 뿌리 안 `<style id="tk-minept">` 하나만 고쳐 칠한다. 새 주소는 뿌리 `data-flow` 끝 `/flow` 를 `/mine` 으로 바꿔 지어(도메인 길 접두가 그대로 붙는다) 글자로 콘솔 주소를 짓지 않는다. 쓰는 사건은 `tk:state` 와 `tk:frag`(`web/sessionchat.js` `paint()` 가 조각을 그릴 때마다 뿌리에 쏜다)이고, 앞 회차 받기는 `scApi.from`·`unfold`·`earlier` 를 쓴다. 상태는 메모리에만 두고 화면을 떠나면 끝난다.
- **서랍 칸은 늘 다 그린다.** 내 글이 0 이면 `_drawer_tiles` 가 「내 글 목록」·「마지막 내 글」에 `hidden` 을 단다 — 빼지 않는다. JS(`web/talkmine.js` `tiles()`)는 있는 칸을 숨기고 보일 수 있을 뿐 없는 칸을 세우지 못하니, 빼면 첫 글을 보낸 페이지(새로 읽지 않는다)에 두 칸이 안 선다. 순서 바꾸기(`web/talkdrawer.js`)는 숨은 칸을 차례에 넣지 않고(`visible()`), 저장할 때 숨은 아는 칸은 저장값의 바로 앞 이웃 뒤에 둔다(`toSaved` 의 셋째 인자 — 기본 차례 표 `data-dflt`).
- **차례 읽기는 관대하고 쓰기는 엄격하다.** 읽기가 모르는 열쇠를 남기는 까닭은 걷힌 칸·꺼진 플러그인 칸이 되살아날 때 제자리를 찾게 하려는 것이다. 서랍 그릇의 `data-order` 가 저장값 원본(모르는 열쇠 포함)을 싣고 JS 가 저장할 때 그 열쇠를 지킨다. `EDIT` 는 저장값에 넣지 않는다(그리는 쪽이 늘 끝에 붙인다). 저장 라우트는 이슈와 무관한 `POST /talk/drawer`(`console._post_talk_drawer`)이고 폼 `token`·`order` 를 받는다(`ui.base()` 접두가 붙은 `data-save`).
- **칸 열쇠 표는 서버에만 있다.** `talkview._drawer_tiles` 가 열쇠 → 칸 HTML 을 만들고 `web/talkdrawer.js` 는 `data-d` 만 읽는다. 새 칸은 `talkdrawer.TILES` 에 열쇠를 더하고 `_drawer_tiles` 에 그 칸을 그리면 기본 차례의 끝에 붙고, 저장값에 없어도 서 있다. 아이콘 이름은 `ui.icon("…")` 리터럴로 써야 `bin/regen-msr-subset` 의 걷기(`icon_scan`)가 본다(변수로 넘기면 폰트에서 빠진다 — `format_size` 가 그렇게 빠질 뻔했다).
- **칸 덧글 `.tk-dn` 은 칸마다 주인이 다르다.** 「받는 세션」의 「n회차」는 `web/sessionchat.js` 가, 「화면 켜 두기」의 상태는 `web/talkwake.js` 가 쓴다 — 고를 때 `[data-d=…]` 로 좁힌다(안 좁히면 조각을 받을 때마다 남의 덧글을 덮는다). 눌러도 서랍을 닫지 않을 칸에는 `data-dkeep` 을 단다.
- **시험.** `tests/test_talk_mine.py`·`tests/test_talk_drawer.py`(서버), `tests/test_talkmine_js.py`·`tests/test_talkdrawer_js.py`(node, `tests/test_sessionchat_js.py` 의 `_node`).

## `chatstt_view.py`·`web/talkrec.js`

음성 메시지의 화면 몫이다(이슈 #20347). 말풍선의 뜻 글, 녹음 줄의 동작, 두 쪽의 약속을 고치기 전에 읽는다. 화면에서 보이는 모양은
[`console-screens.md`](console-screens.md) 「음성 메시지 — 화면」, 행의 길과 주소는 「음성 메시지 — 받아쓰기 길」이 맡는다.

- **서버와 브라우저는 속성으로 약속한다.** 뿌리 `data-voice`, 조각 뿌리 `data-vfull`(보내기 전 글이 상한), 말풍선의 `data-vm`·`data-st`·
  `data-then`·`data-once`·`data-at`·`data-eta`, 단추의 `data-vact`. 한쪽 이름을 바꾸면 다른 쪽이 조용히 안 먹는다.
- **`data-once` 는 소리나 글이 있을 때만 싣는다.** 기기는 이 값이 흐름에 보이면 제 녹음을 지운다. 행만 서고 소리를 못 쓴 채 콘솔이 내려간
  행에 실으면 다시 올릴 녹음이 사라진다.
- **늦어짐 글은 브라우저가 갈아 끼운다.** 서버는 `data-at`·`data-eta` 만 싣는다 — 30초 조각 갱신으로는 지난 시간이 제때 안 선다.
- **마이크를 누르고 있기**(이슈 #20870)는 `open` 으로 녹음 줄 없이 녹음하고, 손을 떼는 꼴에 따라 손잡이의 `send`·`toss`·`show` 를 부른다. 판정은 순수 함수
  `letUp`·`drift` 다. 누르는 동안 작성 줄을 숨기면 누른 단추가 사라져 브라우저가 손짓을 끊으므로 `.tk-vhold` 로 덮는다. 덮는 줄의 자리는 작성 줄의
  아래 끝에서 잰다 — 누르는 중에 다른 기기의 쓰던 글이 들어와 글 칸이 자라도 어긋나지 않는다.
- **화면 켜 두기**는 `web/talkwake.js` 의 `tkWake.hold` 로만 잡는다. 녹음이 끝나면 놓아 사람이 고른 값으로 돌아간다.
- 녹음한 webm 은 길이가 유한하지 않을 수 있어 `web/talkmedia.js` 가 `data-len` 으로 진행 막대를 채운다.

음성 대화(이슈 #20349)의 약속도 같은 자리다. 고리(`web/talkvoice.js`)와 서버가 속성으로만 잇는다.

- **뿌리 `data-vread`·`data-vrate`·`data-vlisten`** 은 보는 사람의 설정 셋(`talk.voice_read`·`talk.voice_rate`·`talk.voice_listen`, `talkview.read_voice`)이다.
- **조각 뿌리 `data-said`** 는 받는 세션에서 마지막으로 끝난 턴의 마지막 세션 글(`.ln.say`)의 `data-k` 다. 열쇠는 줄을 그린 코드(`sessionchat.LogCtx.said`)가
  딴 것을 그대로 쓴다 — 따로 짓지 않는다(같은 uuid 의 둘째 글은 `~2` 가 붙는다). 도는 턴의 글은 싣지 않고, 그 줄이 조각에 없으면 빈 글이다.
  **`data-said-at`** 은 그 턴이 끝난 때(ms)다. 글 없이 끊긴 턴도 때는 싣는다.
- **조각 뿌리 `data-decsay`** 는 열린 결정의 `{"n","q","r"}`(수, 가장 최근 물음, 권장 보기 머리)이고 없으면 빈 글이다(`talkview.decsay_attr`).
- **넷 다 `voice_on` 일 때만 싣는다.** 조수 창(사람 몫 줄만)은 턴 끝 줄이 없어 도장이 `said` 를 따로 잰다(`talkview.flow_stamp`).
- **그릇 둘** `div.tk-vintro`(처음 한 번 규칙, `[data-vl=close|go]`)와 `div.tk-vloop`(모드 줄, 안은 JS 가 짓고 `web/talk.css` 가 꾸민다).

## 통화

이슈에 거는 실시간 음성 통화(이슈 #20871)의 약속이다. 설계는 `specs/2026-12-31-voice-call-20871-design.md` 이고, 알아들은 뜻과 다시 듣기는
`specs/2026-12-31-voice-call-20871-understood-design.md`, 아르고와 찾아보기는 `specs/2027-01-01-voice-call-20871-argo-design.md` 가 이긴다. 화면의 글과 꼴은 `specs/2026-12-31-voice-call-20871-mockups/` 의 `decisions.md` 와 `understood/decisions.md`, 화면 동작은 [`console-screens.md`](console-screens.md) 「통화」, 깔기는 [`deploy.md`](deploy.md) 「통화 엔진」이다.

- **길은 넷이다.** 화면과 콘솔은 `calldoor` 의 주소 다섯, 콘솔과 엔진은 `call_wire` 의 틀, 콘솔과 통화 담당은 `claude -p` 의 stream-json, 통화 담당과 읽기 도구(`call_look`)는 stdio MCP 다.
- **소리는 쓰지 않는다.** 오간 말의 글만 `calllog` 가 이 PC 에 둔다. 소리와 글은 로그와 예외 글에도 싣지 않는다. 예외는 하나다 — 말을 놓친 까닭을 찾으려고 사람이 결정 카드로 허락한
  통화 하나는 `call_trace.py` 가 `~/.watchdog/call-keep` 에 남기고, 다 보면 지운다. 허락 없이 `--keep-next` 를 부르지 않는다.
- **귀는 둘이다**(`call_engine.Hearing`). 말하는 동안은 이어 받아쓰는 모델(Nemotron)이 글을 보이고, 0.3초 멎으면 그 말 전체를 두 번째 모델(SenseVoice)로 다시 듣는다.
  쓸 글은 `call_turn.better` 가 고른다. 15초 넘는 말은 다시 안 듣는다. 두 번째 모델과 거르개가 안 깔린 관제소는 앞의 귀 하나로 듣는다.
- **글 없이 쉰 말도 이어서 받아쓴다.** 글이 비어 있는 채 0.3초를 쉬면 `Turn` 은 물은 적이 없어 `resume` 을 내지 않는다. 그때 다시 여는 것은 `_window` 몫이다. 이것이 없던 동안
  첫마디가 빈 글이면 그 말의 나머지가 통째로 빠졌다(지하철의 43초).
- **소음 거르개(GTCRN)는 「사람 소리인가」에만 쓴다.** 거른 소리를 받아쓰면 심한 소음에서 더 놓친다. 안 거른 소리로도 잡힌 말은 그 판정으로만 끝을 가른다(`SURE`).
- **「지금 보내기」는 `cut` 이다.** 방이 누르기 전 조각까지 받은 뒤 엔진에 보내고, 답은 `end` 아니면 `none` 이다. 말로 못 친 소리였으면 최근 10초를 받아쓴다. 소음이 멎지 않으면 말 끝을
  못 가르므로(5dB 소음에서 스물에 여섯) 이것이 유일한 길이다. 엔진이나 이 규칙을 고치면 `~/.cache/i20871/hear2/eng.py` 로 전후를 잰다.
- **사람 말은 적는 순간부터 「정하는 중」(`hand='undecided'`)이다.** 맡길 말인지는 몇 초 뒤에야 정해지고 그 사이에 다른 글이 나갈 수 있다. 푸는 곳은
  방의 `_settle` 하나다. 아직 정해질 수 있는 자리(대답을 기다리는 말, 대답 뒤에 선 말, 짓는 답, 끊긴 답, 뜻만 다시 묻는 말)에서 빠진 말을 풀어 다음 글의 머리에 싣는다.
  되짚은 통화의 말은 그 말풍선이 갈 때까지 쥐고 있다가 함께 푼다.
  새 자리를 만들면 `_settle` 의 목록에도 더한다. 고치면 `test_call_carry.py` 를 돌린다.
- **안 맡긴다고 한 말은 어디에도 안 간다.** 사람을 기다리는 말(`held`)은 통화가 끝나면 거둔 것이 되고, `way` 가 `drop`·`keep`·`swap`·`over`·`cancel` 인 줄은 다음 글의 머리에도 안 실린다(`calllog`).
- **기다리는 맡기기는 언제나 하나다**(`call_hold.Desk`). 맡기기 전에 또 시키면 앞말을 이어받아 한 글로 가고, 세는 것은 뜻을 보이고 소리로 다 들려준 뒤에만 시작한다. 뜻이 없거나
  방금 한 말을 놓쳤으면 저절로 안 보낸다. 상태와 규칙의 정본은 시안 `understood/decisions.md` 이고 고치면 `test_call_hold.py` 의 무작위 시험을 돌린다.
- **통화 담당은 아르고 하나로 말한다.** 뒤의 세션이 한 일도 제가 한 일로 말하되, 「했어요」는 기록에서 끝난 것, 「하고 있어요」는 지금 도는 것에만 쓴다. 사람에게 들리거나 보이는 글에는 「세션」, 「전할게요」, 「-대요」를 쓰지 않는다. 모델이 읽는 상태 한 장도 「세션」 대신 「네 작업」으로 적는다.
- **통화 담당의 도구는 읽기 넷뿐이다**(`call_look` 의 `issues`·`issue`·`find`·`queue`). 셸, 파일, 저장소는 못 읽는다. 잘못 알아들어도 할 수 있는 것은 말하기, 찾아보기, 뜻 적기, 넘김 표시뿐이라 바깥이 안 바뀐다. 뜻(`[뜻]` 줄)은 화면에만 서고 소리로 안 나간다. 판정자(`call_mean.Judge`)에는 도구가 없다.
- **도구는 쓰기를 못 한다.** DB 는 `tracker.connect_ro` 로만 연다. 이슈 목록은 도구가 모으지 않는다. `flow.collect` 는 읽기 연결을 줘도 `sessionlist` 가 따로 쓰기 연결을 열고 공유 캐시를 고친다. 그래서 콘솔이 `call_world` 로 1분마다 관제소 전체와 산 세션의 표를 모아 통화 폴더에 두고, 상태 한 장과 도구가 그것을 읽는다. 걸자마자 묻는 첫마디는 이 묶음을 기다리지 않는다.
- **못 읽은 것과 없는 것은 다르다.** 묶음이 없거나 180초보다 낡았다, 색인이 깨졌다, 도구가 3초를 넘겼다면 「지금은 안 보인다」다. 비밀값 꼴이 든 줄은 통째로 빼고 답은 5,000자에서 자른다.
- **찾기의 상한은 상수다.** 끊는 것은 한 물음에 다섯 번(`LOOK_MAX`), 찾기 시작해서 12초(`LOOK_S`)다. 지시문은 세 번까지라고 하지만 드물게 넷째를 부른다. 셋에서 끊으면 답을 쥐고도 「금방은 안 찾아지네요」로 끝난다(여러 번 찾는 물음 30개에 6개, 다섯이면 0개). 세는 것은 `call_brain` 이 `tool_use` 로 한다. 넘으면 차례를 답한 것(`answer`)으로 닫는다. 놓친 말(`noans`)로 닫으면 기다리던 부탁까지 멈춘다.
- **찾는 중에 끊긴 대답은 첫 소리 앞에 끊긴 대답과 같다**(`call_room._stop`). 「볼게요」는 답이 아니니 꼬리를 기다리지 않고 앞 물음을 다음 말과 함께 묻는다. 그 차례는 「볼게요」 뒤의 소리가 나가야(`Ans.out > Ans.mark`) 답한 것이 된다. 고치면 `test_call_looking.py` 와 `call.mjs --only lookcut` 을 돌린다.
- **찾는 중은 `wait` 줄에 얹지 않고 `look` 줄을 따로 쓴다.** `wait` 를 덮으면 맡긴 일의 상태와 기다리는 말 세기가 틀어진다. 미리 지은 대답의 찾기는 그 대답을 내보낼 때부터 보인다.
- **세션에 가는 지시는 화면에 보인 뜻이다.** 들린 말 전부는 그 뒤에 참고로 붙고(`sessionchat.CALL_HEARD`), 둘이 다른 일을 가리키면 세션이 결정 카드로 되묻는다. 사람이 고쳐 적었으면
  그 글이 지시다. 뜻을 못 적은 채 「시작」을 누르면 들린 말이 그대로 지시가 된다. 통화에서 온 글에는 통화 표지 뒤에 마지막 답을 귀로 들어 알 말로 적으라는 한 문장(`sessionchat` 의 `CALL_TELL`)이 붙는다.
- **다시 듣는 것은 맡기는 말뿐이다.** 엔진이 말마다 60초까지 소리를 쥐고 있다가 맡길 말이면 `call_again` 에 넘기고 아니면 버린다. 다시 들은 글이 다르면 뜻이 달라졌는지 판정자에게 묻고,
  달라졌으면 고친 뜻을 보이고 말한 뒤 새로 센다. 맡긴 뒤 60초 안이면 앞 글을 대신한다. 모델이나 라이브러리가 없으면 빠른 글로 간다(통화는 그대로 된다).
- **결정의 답은 화면에서만 받는다**(그물 `tests/test_call_plugin.py`).
- **1.0배보다 빠른 소리는 1.0배로 만들어 높낮이를 두고 빨리한다**(`call_engine.Mouth.sound`, ffmpeg `atempo`). 엔진에 1.25배나 1.5배로 바로 만들게 하면 말을 자르거나 빠뜨렸다(48문장의 글자 틀림 14%와 38%, 빈 소리 3과 11. 지금은 4.4%와 7.6%, 빈 소리 0). 빠르기를 고치면 `~/.cache/i20871/pan2/words/rate.py` 로 되읽어 견준다.
- **앱이 쥔 통화는 알릴 말 셋을 미리 받는다**(`/call/words`, 글은 `plugins/call/plugin.py` 의 `WORDS`: 끊김, 다시 이어짐, 카드. 음소거는 음만 난다). 화면이 꺼지거나 망이 끊기면 그때는 만들 수 없어서다. 그 사람의 통화 목소리(`call.voice`)와 빠르기(`talk.voice_rate`)로 만들고 그 짝을 열쇠로 콘솔이 메모리에 쥔다. 셋을 다 만든 때만 쥔다. 못 받으면 음만 난다.
- **`web/callapp.js` 는 관제소 앱과 말하는 다리다**(`window.WDCallApp`). 통화가 무엇인지는 모르고 글을 주고받기만 한다. 앱이 `window.wdCallApp` 을 심은 맨 위 문서에서만 일하고, 앱이 30초 안에 답하지 않으면 안 쥔 통화로 건다. 약속 표는 [`console-screens.md`](console-screens.md) 「통화」의 「앱과 쪽의 약속」이다.
- **관제소에 통화는 하나다.** 통화를 쥔 문서는 맨 위 문서이고, 다른 화면은 그 상태를 읽어 띠와 표시줄 칸을 그린다.

## `talkfind.py`

대화 면 「이 대화에서 찾기」(이슈 #20301)의 서버 쪽이다. 화면 쪽 동작은 [`console-screens.md`](console-screens.md) 대화 면 절, 계약은 설계 `specs/2026-12-11-20253-pan3-relay-and-find.md` 4.1 이다.

- **대상은 흐름이 그리는 것과 같다.** 전사는 `talkflow.threads` 가운데 `talkflow.drawable` 인 실(같은 sid 는 처음 실 한 번), 내 글은 첫 같은 sid 실이 그려지는 글 행(끄기가 거둔 글 포함, 사람이 취소한 글은 뺀다 — `sessionchat.cancelled`), 이력은 `timeline.events` 와 첨부 줄에서 `talkflow.build` 가 빼는 것(짝으로 빠지는 로그, 답으로 빠진 물음, 임시 조수 자식, 대화로 보낸 첨부·증거 첨부)을 같은 규칙으로 뺀 것이다. 전사 행 거르기는 `blocks` 하나가 `transcript.turns` 를 따라 한다 — 하위 세션·출처 없는 `isMeta` 줄·Esc 끊김·`<synthetic>` 답·thinking 은 빼고, 글 블록의 `<system-reminder>` 와 스킬 본문은 `talk.texts` 처럼 뗀다. **흐름의 그리기 규칙을 바꾸면 `blocks`·`_history` 도 같이 본다** — 그물은 `tests/test_talkfind.py` 의 열쇠 시험(찾은 열쇠가 `render_flow` 의 `data-k` 안에 있다)이다.
- **줄 열쇠.** 세션 글은 전사 `uuid`(한 행의 둘째 글 블록부터 `~2`…), 도구는 `t:<tool_use id>`(호출 입력과 결과가 한 줄이라 둘 다 맞아도 한 곳 — `tool_part` 가 `both`), 내 글 `m:<mid>`(열쇠·이름표는 `talkmine._keys`), 결정 카드 글 `m:dec-<id>`, 이력 `talkview._hist_key`, 첨부 `a:<id>`. 같은 글은 한 번만 맞는다 — 전사의 내 글 표지 든 사람 줄은 찾지 않고(흐름이 말풍선 하나로 접는다), 말풍선이 그려진 글의 `[대화]` 로그는 빠지며, 말풍선이 안 서는 글은 그 로그가 대신 맞는다. 흐름은 한 그리기 안 겹친 열쇠에 `~n` 을 다는데 회차 사이 uuid 겹침은 맞출 수 없다(실측 #2294 uuid 18,000개 겹침 0).
- **빠르기.** 줄마다 JSON 을 풀지 않는다 — 파일을 통째로 읽어 ASCII 만 내린 바이트(`bytes.lower`)에서 가장 긴 거름 조각으로 자리를 찾고 그 줄에 나머지 조각이 다 들 때만 푼다(`_candidates`). 거름 조각(`_token`)은 낱말을 JSON 꼴로 이스케이프하고 ASCII 밖 대소문자 글자(É 등)에서 끊은 가장 긴 조각이다 — 전사는 한글을 이스케이프하지 않는다(실측 #2294 `\uXXXX` 1,177건은 모두 글 안의 역슬래시). 회차 8MB 상한(`talkflow.READ_CAP`)과 무관하게 파일 전체를 본다. 새 회차부터 훑고 5초(`BUDGET_S`)를 넘기면 그때까지 찾은 것과 `partial` 을 낸다. 실측(12-11, 디스크 캐시 위, #2294 전사 44개 89.4MB): 0.2~0.8초(실 풀기 0.4초 포함).
- **수.** `text_hits`·`tool_hits` 는 고른 범위와 상관없이 늘 센다(화면 칩의 수). `total` 은 고른 범위 전체, 돌려주는 목록만 200곳(`CAP`)에서 자른다(`capped`). 못 연 전사는 건너뛰고 `unread_rounds` 에 회차를 적는다.
- **시험.** `tests/test_talkfind.py`.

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

같은 팀 계정으로 PC 를 둘 이상 붙이면 `mine_clause` 는 두 PC 에 같은 답을 낸다. 그래서 승인 대기열(`tracker.launch_queue`)·자리 재개(`batch.slot_waiters`)·계정 여유 재개(`batch.acct_waiters`)는 `tracker.team_auto_here`(→ `teamsync.auto_here`)로 PC 마다 한 번 더 가른다(이슈 #20524). 이슈 저장소가 이 PC 에 안 묶인 팀 이슈는 거절 줄 없이 건너뛰고, 설정 「팀 이슈 자동 발사」(`launch.team_auto`, 공장값 켬)를 끈 PC 는 팀 이슈를 아예 고르지 않는다 — 둘 다 묶인 PC 의 이중 발사는 이 설정으로 막는다. 결정 답 재개·사람이 누른 띄우기는 가르지 않는다.

배치가 제 판단으로 팀 이슈를 고르는 자리도 같은 설정으로 가른다(이슈 #20690, `tracker.auto_clause` → `teamsync.auto_clause`). 분류 제안(`issue_triage.candidates`)·이슈 정리(`steward._candidate_rows`)·보류 재고(`hold_review.candidates`)·위임 처분 요약과 표본 대조(`disposition.release`·`_held_unreported`·`_population`·`_target_ok`)·묵은 이슈 정리(`stalesweep.candidates`)다. 설정을 끈 PC 는 팀 번호대를 통째로 뺀다. 저장소가 묶였는지는 보지 않는다 — 분류에는 저장소가 필요 없고, 보면 어느 PC 에도 안 묶인 이슈를 아무도 분류하지 않는다. 판 깨우기(`batch._wake_here`)는 끈 PC 에서도 그 PC 가 띄운 회차나 건 예약이 있는 이슈는 깨운다. 사람 답 옮기기와 결정 확정·알림은 가르지 않는다 — PC 가 하나뿐인 사람이 이 설정을 끄면 답이 묻힌다. 새 배치가 팀 이슈를 고르면 `mine_clause` 가 아니라 `auto_clause` 를 쓴다.

분류기는 로그인 끊김·계정 한도·연결 실패로 지면 첫 건에서 멈추고(`issue_triage.stop_reason`), 이슈 기록이 아니라 배치 이력에 「분류 멈춤」 한 줄을 남긴다. 이슈마다 갈리는 실패(시한 초과, 못 읽은 출력)만 `[분류 실패]` 로 그 이슈에 남는다. API 로 분류하는 관제소에서는 구동기가 `stop` 으로 말한 까닭과 구동기를 못 고른 까닭이 같은 자리에 선다(이슈 #20643). Claude 로 넘기지 않는다.

담당이 빈 팀 이슈는 자동으로 깨우지 않는다(「자동 일은 내 담당만」, #2294 판 C 3.9). 대신 조용히 빠지지도 않는다(이슈 #20113) — 머지와 push 깨우기가 `batch.UNASSIGNED_HOLD_WHY` 보류 줄을 그 이슈 로그에 남긴다. 머지는 머지한 PC 만 남기고, push 는 깨울 push 였을 때만 하루 한 번 남긴다. 담당은 만들 때 물려받는다. 부모가 있으면 `teamsync.inherit`, 부모 없이 `issue-new` 를 부른 세션이면 그 세션이 묶인(없으면 붙은) 팀 이슈의 담당(`issues._bound_assignee`), `issue-dispose 등록만` 은 발견처의 담당이다.

### 자동 이어발사

세션이 넘기면 서버가 다음 세션을 자동 발사한다 — 같은 이슈 다음 회차(합격선 안 이어달리기), 새 번호 후속(인계 후속), 판을 닫은 뒤 미리 등록된 다음 판, 세 길 모두다. 부모 발사분의 `auto_next` 는 보지 않는다(이슈 #1481 — 그 칸과 설정 `launch.auto_next` 는 걷었고 `issue_session.auto_next` 컬럼은 박제만 남는다). ctx_max 와 model 을 승계하고, 사슬 12단에서 멈추는 백스톱이 있다. 발사 폼 옵션(컨텍스트 상한 기본 70% 에 10% 단위, 폰 알림 notify)은 issue_session 에 박제된다. 예산과 인계 지침은 프롬프트 꼬리에 붙는다(`issues.followup_block`).

안 띄우는 경우는 보류·보관 이슈, `wait:merge`·`wait:push` 대기 판(그 이벤트가 띄운다), 폭주 백스톱, 프리플라이트 실패, 호출자 말고 다른 산 세션(`sessguard`), 조정 이슈·조각 갈래, 그리고 세션이 `issue-followup --no-launch` 로 넘긴 판이다. 마지막은 그 이슈에 `hold:no-launch`(`tracker.NO_LAUNCH_TAG`) 표식이 남아 어느 자동 길(닫기 뒤 다음 판·이어달리기·인계 후속·push·머지 재개·승인 대기열)도 띄우지 않는다. 사람 손이 방아쇠인 길(이슈 상세 띄우기, 결정 답 재개, 코드 코멘트 발사, 세션 목록 다시 띄우기, 맡길 거리 「맡기기」)은 지나가고, 뜨면 표식이 떨어진다(`_mark_doing`). 자식은 표식을 물려받지 않는다.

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
- 진입은 탭이 아니라 검색 단추다 — 데스크톱은 모든 화면 머리의 검색 단추, 폰은 하단 줄 「검색」(없으면 떠 있는 메뉴 「어디서나」의 「검색」)이다(폰 머리에서는 이슈 #20111 판 4 가 걷었다).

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
| `tracker` | 3초 | 이슈(제목 칸에 제목, 태그, 요청자), 결정 로그(`issue_log` 전수, 조각 `kind='idea'` 와 일반 대화 `kind='chat'` 의 로그는 뺀다), 프로젝트 |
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

- 검색은 문서 기여자 `searchstream._doc`(먼저 보내는 때 100ms, `INDEX_MS`)가 한다. 묶음마다 따로 `textindex.search(kinds=(묶음 하나,), limit=LIMIT)` 를 불러 한 묶음이 다른 묶음의 후보를 밀어내지 않게 한다. 전체 탭에는 앞 `DOC_ALL_MAX`(5)행만 내고, 창이 이름 기여자의 문서 제목 행과 합쳐 다시 5줄로 자른다(`web/search.js` `DOC_ALL`).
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
- `body_k` 는 본문 후보 수다(안 주면 `BODY_K` 150, 이슈 탭만 2000).
- `deadline` 은 `time.monotonic()` 기준 절대 시각이고 `cancel` 은 `threading.Event` 꼴이다. 끊긴 질의는 그때까지 받은 행을 등급에 반영해 내고 `cut` 을 세운다.

### 흘려보내기(`searchstream`)

- 기여자는 `Contributor(name, soft_ms, fn)` 이고 `fn(ctx)` 는 `(행 목록, asof, error)` 를 낸다(문서·목록처럼 `note` 를 넷째로 내기도 한다). 기여자마다 자기 스레드에서 `contextvars.copy_context()` 로 취소 표식을 물려받는다.
- 행은 기여자마다 `LIMIT`(50)에서 자른다(`issue` 는 제목·본문 두 무리가 저마다 50). 조각 한 줄을 짓는 `_line` 한 곳에서 자르므로, 끝나기 전에 내는 `ctx.partial` 도 넘지 않는다.
- `soft_ms` 는 멈추는 때가 아니라 먼저 보내는 때다. 기여자를 세우는 것은 요청 취소, 연결 끊김, `STOP_SEC`(120초) 셋이고, 표식을 못 보는 기여자(세션 제공자 검색, 번호 조회, 파일 목록)는 상한 뒤 `GRACE_MS` 에 부르는 쪽이 `ctx.partial` 로 조각을 대신 낸다. 화면 계약은 [`console-screens.md`](console-screens.md) 「끝까지 찾기」다.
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

화면의 자리 표지는 `job_place(job, card_ids)` 가 그릴 때 계산한다(이슈 #20223 판 1, 설계 2.2) — 선언 행은 그 저장소 카드가 가진 행이면 그 저장소·아니면 옛 행, 카탈로그 행은 항목 `owner` → 플러그인 항목이면 저장소 밖 → 핵심이면 관제소, `CATALOG` 에 없는 키는 옛 행이다. `repo` 칸(세션 cwd)은 보지 않는다. 플러그인은 제 항목에 `owner` 를 싣는다(edgesquare 는 `esqconf.REPO_KEY`). 규칙은 `console-screens.md` 「배치 `/batch`」의 「자리 판」이 정본이다.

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

화면은 실행기가 남긴 글자로 「성공」과 「시작함」·「건너뜀」을 가른다(이슈 #20223 이 「안 띄움」을 「건너뜀」(`SKIP_LABEL`)으로 바꿨다). 그래서 저장소 작업의 두 글자(`REPO_SPAWNED`, `REPO_DELAYED`)는 쓰는 쪽(`_launch_repo`, `run_repo_job`)과 읽는 쪽(`_run_word`)이 같은 상수를 쓴다.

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
- 주기 작업의 스케줄은 행을 만들 때 선언 `when` 으로 한 번 심는다. 오늘 몫 소진은 `ensure_catalog_jobs` 와 같은 `is_due`/`slot_of` 판정이다. 그 뒤 스케줄은 화면 소유라 선언 `when` 이 바뀌어도 덮지 않는다. 트리거는 선언 소유라, 작업이 절을 옮기면 동기화가 행의 트리거를 바로잡는다. 이름도 선언 소유라 선언에서 바꾸면 행의 이름이 따라 바뀐다(이슈 #20121).
- `run_due` 는 카탈로그 잡과 함께 저장소 주기 행을 쏜다. 저장소가 켜진 등록이 아니거나 선언을 못 쓰면(`repos.manifest` 가 None) 그 저장소 행은 그 tick 에 쏘지 않는다(`_repo_rows_firable`). 쏘면 거절과 슬롯 되돌림이 자정까지 10분마다 되풀이되는데, 사람이 손대기 전엔 성공할 수 없는 거절이다. 선언 오류는 등록 화면의 막힘이 이미 드러낸다(R6).
- 발사(`_launch_repo`)는 동작마다 갈린다. `command` 는 tick 안에서 돌리지 않고 `systemd-run --user --collect` 분리 유닛(`batch.py --repo-job`, `RuntimeMaxSec` 은 제한 시간 + 120초)으로 띄운다. 꼴은 `merge_queue.spawn_worker` 와 같다. `session` 은 카탈로그 session 과 같은 길이되 cwd 가 그 저장소 경로다. `plugin` 은 그 플러그인이 등록한 카탈로그 항목으로 `_launch` 를 다시 부르고, 항목이 없거나 다른 플러그인 것이면 거절한다.
- 분리 유닛의 진입점 `run_repo_job` 은 작업이 `lock = true` 면 그 작업 저장소의 개인 락(`merge_worker.acquire_lock(repo_key)`, 그 저장소 머지 워커와 같은 flock)을 한 번 잡아 본다. 락은 저장소마다라(이슈 #1538) 다른 저장소의 머지는 이 작업을 미루지 않는다. 못 잡으면 돌지 않고 미룬다. 주기 작업은 선점한 슬롯을 앞 값으로 되돌리고, push 뒤 작업은 대기를 지금 시각으로 되살린다. 결과는 `batch_run` 한 줄이고 실패면 폰으로 알린다. 머지 뒤 작업(`detach = true`, 이슈 #2380)은 저장소 머지 락이 아니라 작업 실행 락(`repo-job.<행 id>.lock`)을 도는 내내 쥐고, 못 잡으면 대기를 되살려 미룬다. 실패는 「배치 실패」 대신 「머지 훅 실패」 한 건과 묶인 이슈(`--issues`)마다 로그 한 줄이다(「`merge_worker.py`」의 「머지 뒤 작업 `on.merge`」).
- push 감지는 tick 의 `scan_pushes` 가 저장소마다 한다. `config.MERGE_REPOS` 의 저장소마다 `origin/<base>` 끝을 재서 앞 끝(표 `repo_push`)과 다르면, 먼저 그 저장소의 켜진 push 뒤 작업에 대기(`hook_due = now + after`, `hook_tip`)를 세우고 그다음 `resume_on_push` 로 그 저장소의 `wait:push` 이슈를 깨운다. 같은 지연 안의 push 여럿은 마지막 끝으로 한 번 돈다. `after` 는 선언 값 → `plugin` 동작이면 카탈로그 항목의 값 → 0 이다. 기한이 지난 대기는 다음 tick 의 `run_due` 가 띄운다(`_push_hooks_due`·`_fire_push_hook`).
- 머지 뒤 작업은 tick 이 아니라 머지 워커가 부른다(`run_merge_hooks`, 「`merge_worker.py`」의 「머지 뒤 작업 `on.merge`」). tick 은 락 밖 머지 훅(`detach = true`)의 남은 대기만 줍는다(`_merge_hooks_due`·`_fire_merge_hook`).

### push 재개와 결정 다섯 (이슈 #107, #404)

`resume_on_push` 는 저장소의 `origin/<base>` 끝이 바뀐 것을 감지해, 그 저장소에 속한(`repos.repo_key_for`) `wait:push` 태그가 달린 열린 이슈를 자동 발사하고 태그를 뗀다. 저장소마다 부르는 쪽은 `scan_pushes` 다(이슈 #1155, 앞 끝은 표 `repo_push` 의 저장소 키별 행). 한 번에 상한 3 이고, 첫 가동은 기준선만 잡는다.

끝이 바뀌었다고 모두 깨우지는 않는다. 이슈가 확인하려는 머지(자기 요청, 없으면 확정 선행, 없으면 가장 가까운 조상, `_push_targets`)가 그 push 에 실렸을 때만 깨운다. 요청이 아직 줄에 있거나 실패해 다시 등록을 기다리면 깨우지 않고 태그를 남긴다(이슈 #20546). 줄에 선 요청이 있으면 앞서 머지된 옛 요청은 보지 않고, 취소된 요청과 다른 길로 이미 든 실패는 없는 것으로 친다. 요청이 하나도 없는 대기(CI 결과만 보는 류)는 어느 push 에나 깬다. 깨우지 않은 까닭은 `[push 재개 대기]` 줄로 요청마다 한 번 남는다.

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

범위의 정본은 발사 원장 `bg_launch` 표이고, 기록 지점은 `dispatch.run_claude` 한 곳이다. 발사 경로가 넷(배치, 이슈, 콘솔 `/claude-run`, 머지 리페어)이고 앞으로 더 생길 수 있다(옛 ntfy `subexec` 길은 이슈 #20219 가 걷었다). 경로마다 기록을 심으면 빠뜨린 경로의 세션이 영구히 안 닫히는데, 그 증상이 '조용히 쌓인다' 라서 눈에 띄지 않는다. 2차 리뷰가 실제로 그 셋을 잡았다(당시 경로는 다섯이었다). 첫 판은 배치와 이슈 두 표만 읽어서 나머지 셋이 회귀했다.

- 원장 도입 전 이력을 위해 `batch_run.detail` 과 `issue_session.bg_id` 도 함께 읽는다. 7일이 지나면 이 보조 읽기는 의미가 없어진다.
- 두 발사 경로를 다 걷는 것이 계약이다. 배치만 걷으면 이슈에서 발사하고 끝난 세션이 영영 안 닫힌다.
- 발사 요약 문구의 형식 SOT 는 `tracker.LAUNCH_DETAIL_FMT` 이고, `_launch` 와 파서가 그 상수를 공유한다. 둘이 갈리면 증상이 '아무것도 안 정리된다' 라서 눈에 띄지 않으므로, 테스트가 왕복을 잰다.
- 7일 창은 id8 재사용 때문이다. 표는 이력을 영구 보관하므로, 창이 없으면 반년 전 배치 세션과 같은 id 로 뜬 남의 세션이 대상이 된다. 이력 조회가 실패하면 fail-closed 다.

화면의 "끝난 세션 N개 정리" 버튼은 종전대로 전역이다. 사람이 그 순간 의도해서 누르는 것이기 때문이다. 판정은 화면과 같은 화이트리스트(`claude_run.finished`)를 쓰고, `console._finished` 는 이제 그 함수에 위임한다.

agents 조회가 실패하면 아무것도 멈추지 않고 박제도 갱신하지 않는다. 종료에 실패한 것은 박제에 남아 다음 tick 이 다시 시도한다. 정리한 것은 `session_event(cleanup)` 에 `자동 N개` 로 남아, 사람이 누른 정리와 구분된다. 직접 띄운 세션은 세션마다 이름과 까닭이 한 줄로 남는다.

닫힌 이슈의 막힌 기록(이슈 #20158)은 따로 고른다(`sweep_closed_targets`). `blocked`·pid 없음이고 `issue_session` 에 걸린 이슈가 모두 `done` 인 행(`tracker.closed_bg_ids`)이면 유예도 7일 창도 없이 stop 한다. 사람이 fleet 화면에서 열면 처음 띄운 cwd(메인 체크아웃)에서 되살아나 닫힌 이슈의 일을 이어 하기 때문이다. attach 가드와 살려 둠(창 없이)은 지킨다. `failed` 는 stop 뒤에도 `failed` 로 남아 고르지 않고, `claude rm` 은 워크트리를 지워 쓰지 않는다 — 규칙은 [`sessions.md`](sessions.md) 「닫힌 이슈의 막힌 기록은 바로 멈춘다」. 이미 열린(pid 가 선) 세션은 끄지 않고 `sessionlist.verdict` 가 무엇보다 먼저 `("ended", "closed")`(「끝남 · 이슈 닫힘」)로 세며, 관전(`livediff.sessions_by_worktree` 의 `closed`)과 이슈 목록 세션 알약(`issues._live_by_issue`)도 닫힌 이슈의 세션을 세지 않는다.

### 머지 재개 `resume_on_merge` (이슈 #262)

`resume_on_merge` 는 push 재개의 자매 축이다. 머지 워커가 성공 갈래에서 부른다. 이벤트에 주어(머지된 이슈)가 있으므로 tip 박제 없이 그 이슈의 자식(`parent_id`)만 대상으로 삼는다.

- 머지된 이슈 자신은 제외한다. 등록한 세션이 아직 살아 있는 시점이라, 재발사 가드를 거는 것도 fail-open 으로 두는 것도 둘 다 나쁘다.
- `hold` 자식은 깨우지 않고 `[머지 재개 보류]` 로그를 남긴다. 사람이 세운 판이기 때문이다.
- 태그는 발사를 확인한 뒤에 떼고, 실패하면 태그를 유지한다. push 재개와 같은 대칭이지만 발사 실패의 자동 재시도는 없다. 산 세션에 못 전한 깨우기만 다시 민다(아래).
- 대기자에 산 세션이 있으면 띄우지 않고 그 세션에 깨우기 글을 넣는다(이슈 #2371, `_wake_waiter_live`). `merge-request --wait` 를 건 bg 세션은 턴을 끝내도 살아 있어, 띄우려 하면 「산 세션 하나」 가드가 늘 `launch-blocked` 를 냈다(12-04 #2348 실측 50분). 받을 소켓은 결정 재개와 같은 `_decision_live_session` 이 고르고, 넣는 길은 착지 깨우기와 같은 `_post_to_live` 다. 넣었으면 태그를 떼고 `MergeResume.delivered` 로 센다(머지 워커는 발사 0건이어도 이것이 있으면 `[머지 재개]` 머리를 쓴다). 못 넣었거나 승인 창에 걸렸으면 태그를 두고 `[머지 재개 실패]` 와 알림 한 통(주소는 기다리는 이슈)을 남긴다. 정지가 큐에 선 세션 하나뿐이면 그 세션을 caller 로 빼고 인계 잠금으로 띄운다.
- 받을 세션은 `claude_sid` 로 찾고, 비었거나 레지스트리에 없으면 `bg_id` 로 찾는다(이슈 #20031). 머지 수리 행은 `claude_sid` 가 늘 비어, sid 로만 찾던 때는 수리 세션이 살아 있어도 「그 세션의 소켓을 못 찾았다」로 끝났다(12-07 #20024 실측). 착지 깨우기는 넘긴 세션(수리 포함)을 뺀 산 세션 가운데서만 고른다.
- 산 세션에 못 전한 깨우기는 사건 `merge_wake_missed` 로 남고 머지 워커 tick(5분)의 `retry_missed_wakes` 가 다시 민다(이슈 #20031). 산 세션이 있으면 다시 전하고, 그 세션이 사라졌으면 새 세션을 띄운다. 아직 못 전하면 로그도 알림도 더 남기지 않는다. 승인 창에 걸린 글은 세션이 살아 있는 동안 다시 넣지 않는다. 그 뒤 새 대기·새 세션·새 머지 요청이 생겼으면 누군가 이은 것이라 손대지 않는다. 발사는 한 번만 시도한다. 착지 때 상한을 넘은 대기자(`over`)도 이 길로 다음 tick 부터 한 번에 `PUSH_RESUME_MAX` 건씩 깨운다(이슈 #20867).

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

배치 push 세션은 게이트(`bin/batch-gate`)의 요구 레인이 빨가면 `notify --kind alert` 한 통만 내고 끝난다. 그 뒤를 이 둘이 이어받는다. 이 둘이 없던 때는 빨강이 고쳐질 때까지 매 배치가 같은 실패로 막히고 커밋만 쌓였다(2026-10-08 12:00 배치: `SenderLoopReleaseTest` 한 건에 45커밋).

계약은 CI 둘과 같다. 검사 `command` 가 이슈를 열고, 수리 `session` 은 파일만 읽는 게이트 뒤에 서며, 표식은 발사가 성사된 뒤에 찍는다. 정본은 `plugins/edgesquare/ci_check.py` 의 「배치 게이트 빨강 수리」 절이다.

되돌리면 안 되는 것이 넷 있다.

1. 단위는 run 이 아니라 실패 항목(빨간 요구 레인과 실패 이름 한 줄)이다. 게이트 빨강은 고쳐질 때까지 매 배치 같은 모양으로 되풀이된다. run 으로 세면 배치마다 이슈와 수리 세션이 하나씩 새로 생긴다. 게이트는 이번 회차에 수리 세션이 안 붙은 항목이 하나라도 있을 때만 연다. 이슈는 서명(항목 묶음의 해시)마다 하나지만, 항목이 겹치는 서명은 같은 이슈를 쓴다. 같은 실패가 새 run 으로 다시 빨가면 그 이슈에 `[재발]` 로그만 단다.
2. 새 회차는 고쳤다고 닫힌 이슈의 실패가 다시 났을 때만 열린다. 검사 잡이 그때만 `<서명>/episode` 에 회차 시작을 적고 이슈를 다시 연다. 게이트는 그보다 앞선 표식을 지난 회차로 읽는다. 두 방향 다 실측으로 막혔다. 표식을 영구로 두면 초록을 끼고 네 번 빨갰던 `:webapp-manager:customizingKit` 이 첫 회차 뒤로 버려진다. 게이트 초록만으로 회차를 끊으면 빨강과 초록을 오가는 간헐 실패(이 트랙의 주 대상)에서 열린 이슈 위로 세션이 네 번 뜬다(독립 리뷰 1차, 2차). 겹친 run 으로 뜬 세션은 `state.json` 의 `new_items` 만 맡는다. `covered_items` 는 앞 세션 몫이다. 실패 이름은 `@DisplayName`(공백 포함)까지 잡는다. 테스트 이름이 없는 빨강은 `ERROR:` 줄, 그다음 실패 task 순으로 이름을 대신한다. 그렇게 하지 않으면 서로 다른 실패가 한 서명으로 뭉쳐 둘째부터 묻힌다.
3. 판정은 `last.json` 의 status 가 아니라 요구 레인 행으로 한다. 그 status 는 참고 레인(`node-tools`) 빨강도 fail 로 적는데, 참고 레인은 push 를 막지 않는다(#681). 요구 레인 목록은 `bin/batch-gate` 의 `REQUIRED_LANES=(…)` 줄을 읽는다. 두 벌째 목록을 두지 않는다. 그 줄을 못 읽는 날만 기본값을 쓰고, 이슈 본문에 출처를 남긴다.
4. 수리 payload(`_PUSH_REPAIR_PAYLOAD`)의 첫 단계는 간헐 실패인지 늘 나는 실패인지 가르는 것이다. CI 판의 "로컬 게이트는 통과한 커밋이다" 라는 전제가 여기서는 거꾸로라, 그 줄을 옮겨 오면 안 된다. 고침은 워크트리, `bin/esq-test`, `merge-request` 순서이고 push 는 다음 배치 몫이다.

시각은 운영 배치 push 슬롯(07:30, 12:00, 18:00)에 40분과 50분을 더한 자리다. 게이트 벽시계(원격 2~3분, 로컬 폴백 13~26분)를 넘기기 위해서다. 파일은 `~/.watchdog/push-gate/state.json`(마지막 빨강)과 `~/.watchdog/push-gate/<서명>/{sig.json,issue.txt,runs.log,repair.launched}` 다.

### 자리 재개 `resume_on_slot` (이슈 #768)

`resume_on_slot` 은 tick 이 push 재개 다음에 부른다. 빈 자리(`launch.spawn_cap` 에서 바로 띄운 세션 가운데 살아 있는 수를 뺀 값)만큼 `slot_waiters` 를 `claim_issue_tag` 로 선점하고 `issues._spawn_fire` 로 띄운다. `slot_waiters` 는 바로 띄운 표식(`판밖발사`·`요청발사`)과 `wait:slot` 을 함께 달고, open 이고, S 크기이고, owner 가 없고, 세션이 없고, 보관되지 않은 이슈를 id 순으로 고른다.

- 사람의 owner 판정이나 크기 변경이 자동 발사의 거부권이다. 병합(태그 합집합), 분할, 수동 태그 편집이 이 표식들을 S 가 아니거나 담당이 있는 이슈에 남겨도 이 조건이 걸러 낸다.
- 발사가 실패해도 `wait:slot` 을 되달지 않는다. 그러면 10분마다 같은 실패 알림이 쌓인다. 대신 로그와 알림 한 통으로 사람에게 넘긴다.

### 승인 대기열 채우기와 정리 회차 만료 (이슈 #914)

`fill_launch_queue` 와 `steward_expire` 는 tick 이 `resume_on_slot` 다음, 정리(`sweep_finished`) 앞에서 차례로 부른다. 동시 상한은 처리량 단계를 탄 값(`pace.cap`)이다 — tick 이 그 앞에서 `pace_tick` 으로 자동 단계를 한 번 정한다. 조수가 부탁받은 일은 사람 손 상한이라 기준값 밑으로 내려가지 않고, 단계가 기준값보다 높으면 그 값을 받는다(이슈 #20511 판 2).

`fill_launch_queue` 는 옛 「판정된 이슈 자동 발사」(`issue-launch`, 하루 한 번 2건)를 걷고 그 자리를 채운다. 하루 건수 대신 동시 상한(`launch.queue_cap`, 기본 3, 0 은 끔)만 두고 tick 마다 빈 자리를 채운다.

- 🟢 인 승인 대기열(`tracker.launch_queue`)을 `_QUEUE_ORDER` 순서(우선순위, 기한, 오래된 것)로 `issues.launch_ready_now` 에 맡긴다. 이슈 정리자의 `launch` 도 같은 함수를 쓴다.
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

배치 화면(`/batch`) EdgeSquare 판의 「공용 · 팀 서버가 돌린다」 갈래 한 줄이 143 리포트(edgesquare 플러그인 `esq_links.NIGHTLY_BOT_BASE` 의 `/nightly/`, `/docs-stale/` — 조각 `batch.place`, 이슈 #20223)를 가리킨다. 관제소에는 이 리포트를 내주는 자리가 없다. 타워가 읽기만 하던 옛 `/nightly/<날짜>`, `/docs-stale/<날짜>` 라우트와 두 경로 모듈(`nightly.py`, `docs_stale.py`)은 #961(결정 947.6)에서 걷었고, 그 주소는 이제 일반 404 다. 알림함의 옛 행이 읽는 알림 종류 `nightly`, `docs_stale` 과 그 라벨은 남겼다.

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
2. 배치가 띄운 세션이 note JSON 을 `note --slot <…>` 의 표준 입력으로 보내 같은 디렉터리의 `note.json` 이 된다. 그 절차는 이 파일 밖에 있고 `gjobs.py` 의 payload 가 지시한다.
3. `briefing.py publish --slot <open|close>` 가 같은 디렉터리에 `report.html` 을 쓰고 폰 알림을 보낸다.

배치 세션은 세 단을 `bin/briefing` 으로 콘솔에 시킨다(이슈 #20676). 세션은 DB 와 산출물 파일을 직접 안 연다. 그물은 `tests/test_batch_prompts_net.py` 다.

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
- 이슈 분모는 표가 아니라 뷰 `issue_task`(조각과 일반 대화를 뺀 것)다. 콘솔 화면이 전부 이 뷰를 읽으므로 그것과 맞춘다.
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

배치 `day-open` 과 `day-close` 는 둘 다 평일에 돌고(켜진 채 심기지만 켜짐과 시각은 배치 화면이 정본이다 — 끄면 돌지 않는다, 이슈 #20226), `action="session"` 이다. "오늘 하면 좋은 일"은 판단이라 코드가 쓸 수 없고, 순수 집계는 이미 `collect` 가 코드로 끝냈기 때문이다.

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

## `autorepair.py`

기계가 제 할 일을 하다 띄운 세션(`batch-<잡 키>`)과 스스로 연 빨강 이슈(꼬리표 `auto:repair`)의 지금을 줄 하나로 읽는다(이슈 #20277). 설계 정본은 `specs/2026-12-11-20253-pan1-judgements.md` 2절, 작업 나눔은 `specs/2026-12-17-20277-batch-repair-place-plan.md` 다. 화면은 [`console-screens.md`](console-screens.md) 「배치 세션과 자동 수리 이슈 행」·「산 세션 띠와 자동 수리 이슈 줄」·「main 점검」, 알림은 [`sessions.md`](sessions.md) 「배치 세션과 자동 수리 막힘 알림」이다.

- 산 세션은 등록부(`sessguard.registry_rows`)에서 읽는다. 콘솔 안의 캐시를 안 써서 tick 에서도 같은 답이 난다. `judge` 는 읽어 둔 재료만 보는 순수 함수이고 나머지는 읽기만 한다. 플러그인을 import 하지 않는다(`tests/test_layer_boundary.py`). `batch`·`merge_queue` 가 이 모듈을 import 하므로 `batch` 는 함수 안에서만 싣는다.
- `lines` 는 열린(`state != done`) 자동 수리 이슈마다 줄 하나를 만든 순으로 낸다. 줄은 `judge` 가 위에서부터 먼저 맞는 상태로 정한다.

| 상태 | 조건 | 낱말 | 막힘 |
|---|---|---|---|
| `perm` | 수리 세션이 권한 요청에 걸렸다 | 막힘 · 권한 요청 | 예 |
| `run` | 수리 세션이 일한다 | 수리 중 · N분 | |
| `ask` | 열린 결정이 있거나 세션이 물었다 | 답 기다림 | |
| `merge` | 그 이슈의 머지 요청이 큐에 살아 있다 | 머지 기다림 · 큐 n | |
| `landed` | 마지막 머지 요청이 머지됐고 그 뒤로 재발하지 않았다 | 고침 들어감 · 다음 점검 기다림 | |
| `idle` | 수리 세션이 `STUCK_IDLE_MIN` 안으로 쉰다 | 수리 세션 쉬는 중 · N분 | |
| `idle_over` | 그보다 오래 쉰다 | 막힘 · 수리 세션이 N분째 멈춤 | 예 |
| `hold` | 사람이 보류로 두었다 | 보류 | |
| `wait` | 아직 안 떴고 켜진 수리 잡이 띄울 차례이거나 이슈가 선 지 `LAUNCH_GRACE_MIN` 안이다 | 수리 기다림 | |
| `unread` | 등록부를 못 읽었다(`read_live` 가 None) | 수리 세션을 못 물어봄 | |
| `over` | 수리 세션이 떴다가 끝났고 위 어느 것도 아니다 | 막힘 · 수리 세션이 끝났는데 안 고쳐짐 | 예 |
| `none` | 안 떴고 띄울 것도 없다 | 막힘 · 수리 세션이 안 뜸 | 예 |

- 수리 세션은 그 이슈에 붙은 산 세션, 그 잡의 산 세션(`batch-<수리 잡>`), 수리 잡이 따르는 잡(`follows`)의 일하는 세션 순으로 찾는다. 「떴다」는 이번 회차가 시작된 뒤(이슈를 만든 때, 닫혔다 재발했으면 다시 연 때)에 이슈에 붙은 세션이나 그 수리 잡의 발사 줄(`tracker.launch_bg_id`)이 있다는 뜻이다. 머지를 올리고 「기다린다」고 적은 세션은 큐가 들고 있는 동안 글로 물은 것으로 치지 않는다(이슈 #20142).
- **수리 잡은 꼬리표로 잇는다.** 카탈로그 항목의 `repair_tag` 가 이슈 꼬리표와 맞고 저장소가 같거나 없는 잡이다. 맞는 잡이 없으면 줄은 그 저장소의 「main 점검」에 서고, 저장소를 모르는 빨강은 관제소(`config.SELF_REPO`) 몫이다. 어디에도 안 보이는 빨강이 없게 하는 그물이라 맞는 잡을 못 찾는다고 줄을 버리면 안 된다.
- **고침으로 세는 머지와 새 수리 세션이 뜰 차례는 다른 때다.** 마지막 재발 로그(`[재발]`·`[재발 — 닫힌 뒤]`, `_AGAIN_HEADS`)보다 먼저 머지된 요청은 그 빨강을 못 고친 것이라 뺀다. 반면 수리 세션이 새로 뜰 차례의 시작은 `[재발 — 닫힌 뒤]`(`_REOPEN_HEAD`)뿐이다. 열린 채 재발한 이슈에는 새 세션이 안 뜨는데 거기서 시작을 자르면 안 올 세션을 「수리 기다림」으로 기다린다. 그래서 두 때(`last`·`since`)를 하나로 합치지 않는다. 머리를 `[재발` 로만 찾으면 `[재발사 차단]` 이 섞여 `_AGAIN_HEADS` 로 못 박았다.
- **따르는 잡의 세션은 빨강이 선 때 이미 떠 있던 것만 센다**(`_lead_sess`). 그 뒤 정해진 시각에 뜬 세션은 제 일을 하는 것이라, 치면 막힌 줄이 잠깐씩 풀렸다 다시 막혀 알림이 되풀이된다. 뜬 시각을 모르면 친다.
- 60분(`STUCK_IDLE_MIN`)과 15분(`LAUNCH_GRACE_MIN`)은 설정이 아니라 코드 상수다. 안전 막이라 설정 항목으로 빼지 않는다(결정 20275.1, 본체 `CLAUDE.md` 「개발 컨벤션」).
- 알림이 누르면 열리는 주소가 둘이다. 맞는 잡이 있는 줄은 그 잡 줄(`place_href`), 없으면 「main 점검」(`main_href`)이다. `mainfix._tell` 이 보내는 주소와 `main_href` 는 같은 글자여야 한다 — `tick._mainfix_told` 가 이 주소로 원장을 찾아 같은 막힘을 두 번 알리지 않는다(`tests/test_autorepair.py` 가 잰다).
- 이슈 행의 `row["auto"]`(세션이 연 이슈, 이슈 #20259)와 `row["job"]`(배치 세션·자동 수리 이슈, `flow.tab_key` 의 `"job"`)은 다른 축이다. 코드 이름은 `repair`·`job` 으로 갈라 뒀다.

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

- `--wait` 는 다른 이슈의 마지막 상대를 선행으로 걸고(`add_dep(allow_done=True)` — 상대 이슈는 등록 직후 닫혀 대개 `done` 이다) `wait:merge` 를 단다. 그 요청이 머지되면 머지 재개(`batch.resume_on_merge`)가 이 이슈 세션을 다시 띄우고, 그 세션은 로그 창의 `[머지 충돌 예측 — 대기]` 줄을 읽고 base 를 머지해 한 번만 푼다. 머지 재개는 머지된 이슈 자신을 깨우지 않으므로 상대가 같은 이슈면 `--wait` 는 409 다. 닫힌 이슈도 깨우지 않으므로 이 이슈가 이미 `done` 이면(충돌 수리 세션의 흔한 자리) 선행을 건 뒤 조건부로 다시 연다. 대상 말고 미완 확정 선행이 남았거나(머지 재개가 보류한다), 예측이 도는 사이 상대가 착지했으면(깨울 머지 이벤트가 이미 지나갔다) 대기를 걸지 않고 409 다. `--wait` 가 **새로 만든** 선행에는 표지 사건 `conflict_wait_dep`(선행·기다린 요청·행의 created)을 남기고, 깨울 때(`batch._release_merge_wait`) 그 선행을 지운다(이슈 #20271). 다음 `--wait` 는 기다린 요청이 끝난 표지 선행을 먼저 치우고, 선행을 건 뒤 대기를 못 걸었으면 방금 건 선행도 지운다(`issues.release_wait_deps`). 표지가 없거나 created 가 다른 선행은 사람이 건 것이라 그대로 둔다. 표지 전에는 대기가 풀려도 선행이 남아, 여러 판짜리 상대(아직 doing)를 기다렸던 이슈의 다음 `--wait` 가 「미완 선행」으로 거절됐다(12-11 #20134). 그때 쌓인 옛 선행에는 표지가 없어 치우지 않는다.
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

대기 커밋이 0건이거나 진행 중인 push 세션이 있으면 버튼을 그리지 않는다. 대기 수 확인에 실패하면 버튼을 남긴다. 진행 중이면 서버도 막는다. 막는 자리는 머지 큐가 아니라 push 잡의 발사 게이트 `batch.push_session_idle` 이다(이슈 #2059). 그래서 머지 큐 「지금 push」, 배치 화면 「지금 실행」, 예약 회차가 한 판정으로 접힌다. 게이트가 접으면 `handle_push` 는 `?raced=1`, 배치 화면은 `?gated=<잡>` 배너로 돌려보낸다. 보낼 PC 가 못 받았거나 앞 띄우기가 떴는지 아직 모르면 둘 다 그 까닭을 적은 화면을 낸다(`batch.unsent_why`, 머지 큐는 503). 다른 PC 를 쓰는 관제소는 세션을 띄우기 앞에 「띄우는 중」 줄을 이력에 적고(`batch._open_launch`), 게이트와 집 옮기기(`repohome._write`)가 그 줄을 본다. 도중에 죽어 남은 줄은 5분 점검의 `batch.settle_launching` 이 끝낸다(이슈 #20676). 판정 `batch.running_push_session` 은 그 잡의 최근 이력에서 가장 최근 발사 줄을 찾는다. 접힌 행이나 실패 행은 건너뛴다. 그 세션이 목록에 있고 끝나지 않았으면 진행 중이고, 조회에 실패하면 띄운다(fail-open). 다만 그 세션의 마지막 assistant 줄이 계정 한도 글이고 그 뒤에 사람 글이 없으면 진행 중이 아니다(`batch.push_session_state` 의 `limit`, 이슈 #20307). 한도 깨우기가 push 잡을 일부러 건너뛰므로(잡 표지 `limit_wake: False`) 그대로 두면 회차가 영영 접힌다 — 12-10~11 에 회차 다섯이 그렇게 접혔다. 게이트는 그 세션을 `claude stop` 으로 끄고(출력으로 판정) 새로 띄우며, 끈 일을 발사 줄 아래 한 줄(게이트의 셋째 값)과 `push_resume` 알림으로 남긴다. 못 끄면 접고 `batch` 알림을 낸다. 깨우기가 아니어서 깨우지 않는다는 결정(20195.1·20195.5)은 그대로다. 같은 꼴이 게이트 수리 잡(`edge-push-repair`, 역시 `limit_wake: False`)에도 있었다 — 실패 서명 표식이 다음 초록까지 「이미 맡았다」로 덮어, 수리 세션이 한도로 서면 그 실패를 아무도 안 고쳤다. `ci_check.release_stuck_repair` 가 그 세션을 같은 함수(`batch.stop_limit_stopped`)로 끄고 그 실패의 표식에서 **수리 잡 줄만** 걷어 `repair.launched.limit-stopped` 에 덧붙인다. 수리 게이트와 push 세션의 직접 수리 표식(`mark_push_repair_launched`)이 부른다. push 세션이 찍은 직접 수리 줄(note `edge-push 세션 직접 수리`)은 남긴다 — 남의 줄까지 걷으면 그쪽이 고치는 실패에 수리 세션이 둘 뜬다. 거꾸로 한도로 선 push 세션을 끄면 edgesquare 의 게이트 래퍼(`esq_jobs._push_session_idle`)가 그 세션의 직접 수리 줄만 걷는다(`ci_check.release_direct_marks`). 끈 뒤 목록에 `stopped`·`failed` 로 남은 세션은 「없음」이고, 목록이 `working` 이면 기록 끝과 상관없이 진행 중이다. 낡은 탭이나 CLI, 배치 화면이 두 번째 20분 게이트를 띄우던 구멍을 막은 것이다. 화면 길(콘솔 `/merge`)은 세션 목록을 묻지 않고 콘솔 캐시를 읽는다 — 라우트가 `console._merge_agents`(60초 안 캐시를 쓰고, 낡거나 비었으면 요청 밖 갱신만 건다 — 비어도 기다리지 않고 fail-open)를 `render_page(agents=)` 로 넘기고 `_page_parts → _push_ctx → running_push_session` 이 잇는다. 운영 콘솔이 `__main__` 이라 머지 큐가 콘솔 캐시를 직접 못 읽어서다. 발사 게이트는 그대로 그 자리에서 묻는다(이슈 #20060).

대기 커밋 수는 화면에서 `push_pending_cached`(60초 SWR, `cache.cached`)로 읽는다. GET 마다 `git fetch` 를 치지 않고, 확인 페이지만 날것으로 잰다.

이력 접두 `[수동·머지큐]` 는 `tracker._LAUNCH_DETAIL_RE` 가 읽어야 자동 정리 화이트리스트에 든다.

### 화면에 보이는 범위

화면은 활성 요청(대기, 승인, 진행, 미해소 실패) 전부와 종결된 것 중 최근 `CLOSED_SHOWN`(15)건만 그린다. `?all=1` 이면 전부 그리고, 잘린 건수는 화면이 말한다(이슈 #240 E3-15).

## `linewords.py`·`linestate.py`·`line_view.py`

머지 큐 화면 맨 위 「무거운 시험 줄」(이슈 #2669)의 글, 자료, 그리기다. 화면이 보이는 것과 동작은 [`console-screens.md`](console-screens.md) 「`/merge` 머지 큐」의
「무거운 시험 줄」, 결정 정본은 `specs/2026-12-25-heavy-line-2669-mockups/decisions.md` 다.

- **자료**(`linestate`). `read(conn, now, board)` 가 줄의 모습을 dict 로 낸다. 차례, 갈 수 있는 PC, 묶음, 못 떠남은 다시 세지 않고 `heavyline`, `pcs.line_rows`,
  `mergebundle.riders`, `linepump` 에 묻는다. 화면이 4초마다 부르므로 이슈 제목과 요청은 번호를 모아 한 번에 읽는다. `safe` 는 못 읽으면 None, `for_view` 는 못 읽으면
  `{"unread": True}` 를 낸다(다른 화면이 모르는 채 말하지 않게). `mine` 은 표시할 이슈, `ended` 는 끝난 시험의 판정을 낸다. PC 표본 스레드가 없는 프로세스(미리 짓기)는 `pcs.json` 의 표본을 읽는다.
- **글**(`linewords`). 순수 모듈이다. DB 와 시계를 열지 않는다. `head`(블록 머리), `why`(까닭 코드와 행·폰·펼친 자리의 글), `state`(도는 행), `pc_state`(PC 줄),
  `issue_words`(이슈 행 꼬리), `gate_cell`·`gate_reason`(저장소별 머지 표의 배치 게이트 칸). 같은 사실을 화면마다 다른 말로 쓰지 않게 글은 여기서만 짓는다.
- **그리기**(`line_view`). `block_html(line, only, mine, asked, ended, now)` 하나다. 행은 `div.mq-item` 안의 `button.mq-row` 와 펼친 자리이자 폰 시트인 `template.mq-sheet` 이고,
  단추 안에는 링크가 없다. 손(`web/line.js`)이 없어도 블록은 읽힌다. 자리는 `merge_band.line_slot`(`data-mpk="line"`)이 감싼다.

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
- **줄의 오늘 값**(이슈 #20179 판 3). `merge_rows._today_part` 가 `facts["today"]`(`merge_queue._lane_today` — 등록 표 저장소마다
  `merged`·`halts`·`minutes`)로 칸 `today_merged`·`today_halts` 와 폰 꼬리 토막(상태 토막 바로 뒤)을 고른다. 그 줄 값이 없으면(셈 실패) 칸은
  「—」이고 꼬리는 안 붙는다 — 손으로 만든 `facts` 의 시험도 옛 꼬리 그대로다. 칸 차례와 머리 글은 `merge_rows_view.CELL_HEAD`
  하나, 오른쪽 머리는 `_HEAD_RIGHT`(「차례」·「오늘 머지」).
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
   - 저장소 선언에 `[gate.skip_check]` 가 있으면 생략 갈래에서도 그 짧은 점검만은 큐가 직접 돈다(`run_skip_check`, 이슈 #2285). 관제소가 켜기 전(이슈 #20121)까지 썼고 지금 관제소는 아래 `[gate.quick]` 이다. 큐 2015 가 게이트 생략으로 머지되면서, 등록 초록 문구(pytest 뿐)가 재지 않은 pubgate 고객사 적중을 main 에 넣었기 때문이다. base 가 브랜치의 조상이라, 점검 사이 base 가 그대로면 머지 결과 트리는 곧 브랜치 끝 트리다(auto-sync 가 끼면 3-way 가 되지만 끼어든 커밋은 이미 main 에 있던 것이라 이 브랜치의 적중을 숨기지 못한다). 그래서 브랜치 끝 sha 를 임시 워크트리(`_skip-<브랜치>`)에 파서 잰다. 초록이면 그 sha 만 `--no-ff` 로 머지하고 `[머지 완료]` 줄 끝에 `생략 점검 초록(…)` 을 남긴다. 빨강이면 게이트 빨강과 같다(다시 돌기, 상황에 따른 큐 정지, 수리 세션. 실패 사유에 적중 `파일:줄`). 인프라 실패와 점검 뒤 브랜치 이동은 `보류(k/3)` 다. 다른 레인은 다시 돌지 않는다. 선언이 없는 저장소는 종전대로 점검 없이 머지한다. **선언 칸과 그 칸을 읽는 코드는 따로 머지한다** — 선언은 `origin/<base>` 에서 읽고 메인 체크아웃의 auto-sync 가 배포 전에 push 할 수 있어, 한 커밋에 넣으면 옛 코드가 새 칸을 「schema 밖 키」로 거절해 그 저장소 큐가 잠긴다. 코드를 먼저 배포한 뒤 칸을 넣는다. 칸을 넣는 머지 행 자신은 점검을 받지 않는다 — 큐가 그 행을 처리할 때 `origin/<base>` 에는 칸이 아직 없다. 첫 점검은 칸이 push 된 뒤의 생략 행이다(큐 2022 는 옛 갈래로 머지됐다).
   - 저장소 선언에 `[gate.quick]` 이 있으면(관제소, 이슈 #20121) 이 생략이 없다. 브랜치가 base 를 담았어도 요청마다 짧은 점검을 3 의 방식으로 잰다(`_gate_quick`). `full_first_reason` 에 걸린 요청은 설정 `gate.full_when` 이 `after`(공장값)면 짧은 점검만 받고 머지한 뒤 배포가 전체 시험의 결과를 기다리고(`deployhold`), `before` 면 전체 시험을 먼저 받는다. 빨강이면 진 시험만 머지 커밋과 base 에서 다시 돌아 가른다(`_sort_red`, 이슈 #20837). 이 요청 탓이 있으면 그 요청만 실패로 내리고, 흔들림과 base 탓뿐이면 머지하고, 못 가렸으면 한 번만 다시 줄을 세운다. 큐는 세우지 않는다. 판정 차례는 [`merge-and-deploy.md`](merge-and-deploy.md) 에 있다. 전체 시험은 `bin/main-check` 가 3시간마다 base 에 한 번 돈다. 사람이 읽을 흐름과 끄는 법은 [`deploy.md`](deploy.md) 「머지와 전체 시험」이다.
3. 담고 있지 않으면 게이트를 돈다(`run_gate`, 이슈 #1137). 관제소의 전체 시험(`bin/claude-test`)은 짧은 점검을 먼저 돌고, 지면 나머지 레인을 돌지 않는다. 점검에 드는 시험과 이유는 `bin/claude-test` 의 `PRECHECK` 한 자리다. base 끝에서 detached 임시 워크트리를 파고 거기서 `git merge --no-ff <브랜치 끝> -m <큐 머지 메시지>` 로 최종 머지 커밋 M 을 미리 만든 뒤 M 을 게이트한다. 브랜치 ref 는 건드리지 않는다. 그래서 브랜치 쪽에 「Merge branch 'develop' into <브랜치>」 커밋이 생기지 않는다(옛 판은 브랜치 쪽에서 base 를 합치고 최종 머지를 또 `--no-ff` 로 해 게이트 머지 1건마다 커밋이 둘이었다. EdgeSquare 30일 64건).
4. 초록이면 메인 체크아웃의 base 가 게이트를 시작할 때의 끝 그대로일 때만 `git merge --ff-only M` 으로 올린다. base 에 들어가는 트리가 게이트한 트리 자체다. 그사이 base 가 움직였으면 `_base_move_plan` 이 가른다.
   - 끼어든 커밋이 전부 auto-sync 면 곧장 브랜치를 `--no-ff` 3-way 로 머지한다. claude-home 은 세션마다 auto-sync 가 끼어(30일에 게이트 중 base 이동 58회, 그중 auto-sync 만 25회) 그것까지 다시 게이트하면 영영 못 올라간다.
   - 그 밖이면 `보류(k/3)` 로 approved 로 되돌려 다음 처리에서 새 끝으로 다시 게이트한다. 세 번째에도 움직였으면 굶주림을 끊으려 3-way 로 머지하고, `_tree_check` 가 결정 카드를 세운다(사용자 결정 2026-10-16).
   - fast-forward 는 `GIT_REFLOG_ACTION=merge <브랜치>` 로 친다. EdgeSquare post-merge 훅이 그 값에서 회수할 워크트리 슬롯의 브랜치를 읽기 때문이다(안 맞추면 M 의 sha 가 브랜치 자리에 들어간다). 다른 PC 의 브랜치는 `<PC>:<브랜치>` 로 간다 — 관제소의 같은 이름 워크트리를 회수하지 않게.
   - 3-way(생략 갈래의 `--no-ff` 포함)는 산 폴더에서 `git merge --no-ff` 를 부르지 않는다(`_merge_outside`, 이슈 #20748). `git merge-tree` 로 산 폴더 밖에서 머지 커밋을 만들고, 다 만들어졌을 때만 `--ff-only` 로 올린다. 그 명령은 미커밋 변경과 겹쳐 거절될 때 폴더 전체를 HEAD 로 되돌렸다가 stash 를 되붙인다. 그 사이 다른 세션이 `~/.claude` 에 쓴 줄이 사라졌고, 되붙이기가 지면 미커밋 변경이 통째로 빠졌다. 지금은 겹침이든 충돌이든 산 파일을 안 만지고 거절된다. 만드는 사이 auto-sync 가 커밋했으면 새 끝 위에 다시 만든다. 문구 훅(`prepare-commit-msg`·`commit-msg`)은 전처럼 돌고 `pre-merge-commit` 은 이 갈래에서 돌지 않는다.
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
- 게이트 red(`gate_red`)는 `[gate.quick]` 이 없는 저장소면 먼저 한 번 다시 줄을 세운다(`_red_again`, 설정 `gate.red_again`, 이슈 #20837). 또 지면 그 요청만 내리고, 기준 브랜치가 의심될 때(`_base_suspect`, 설정 `gate.red_halt`)만 그 저장소의 큐를 세운다. 의심되는 때와 초록 기록(`merge.green.<저장소>`)은 [`merge-and-deploy.md`](merge-and-deploy.md) 1.2 「진 게이트의 뒤」가 정본이다. 정지는 저장소마다다. #170 전에는 큐 전체를 세웠는데, 저장소가 늘어난 뒤로 전역 정지는 claude-home 의 red 가 EdgeSquare 머지를 얼리는 결합이 된다. `[gate.quick]` 저장소(관제소, 이슈 #20121)의 red 는 큐를 세우지 않는다. 진 시험을 머지 커밋과 base 에서 다시 돌아 이 요청 탓인지 이미 가렸기 때문이다.
- 예상하지 못한 예외는 그 항목만 `failed` 로 내리고 계속한다. 예전에는 drain 이 통째로 죽어 영구 봉쇄였다.

정지는 verdict 를 내는 `process` 가 건다. 그래서 `drain` 을 거치지 않는 수동 경로 `POST /merge/<id>/run` 도 같이 지켜진다. 정지는 `setting.merge.halted`(기본 저장소)와 `setting.merge.halted.<repo>`(그 외)에 남고, 사람이 `/merge` 에서 그 저장소의 '정지 해제' 를 누를 때까지 간다(`merge_worker.halt_key`). 해제 경로는 종전 `POST /merge/resume` 에 `?repo=` 만 더했다. 사람이 풀 때까지 남기는 것은 timer 와 등록, 승인이 5분 안에 큐를 다시 깨우기 때문이다.

충돌과 게이트 red 는 둘 다 `launch_repair` 로 수리 세션을 띄운다. 수리 세션은 develop 을 만지지 않고, 워크트리에서 고쳐 재등록한다.

게이트가 진 테스트를 한 번 더 돌려 넘기면(claude-test, 진 것이 1~3건일 때) 출력에 `[<게이트>] <레인> flaky · <테스트> · 처음 사유: <한 줄>` 줄이 남는다(처음 사유는 처음 판 실패 절의 첫 `E` 묶음이고 200자로 자른다 — 이슈 #1973, 머지 워커는 이 꼬리를 떼고 테스트 이름만 센다). 초록 게이트마다 `_process` 가 그 줄을 `merge_flaky` 표에 적고(`_record_flaky` — 같은 요청의 재게이트는 한 번으로 센다, 기록 실패는 머지를 세우지 않는다), 한 테스트가 30일 안에 3번이거나 서로 다른 이슈의 요청 2개를 흔들면 이슈를 하나 올린다(`FLAKY_ISSUE_AT`·`FLAKY_ACROSS_AT`·`merge_flaky_issue`, 이슈 #1322·#20837). 그 이슈가 열려 있는 동안에는 더 올리지 않고, 닫은 뒤에는 고침이 들어간 뒤의 흔들림만 세어 문턱에 다시 닿으면 새 이슈를 연다(표는 가장 새 이슈를 든다). 수리 지시문은 진 시험 가운데 다른 열린 이슈가 맡은 것을 알려 거기서 파지 않게 한다(`merge_worker._known_flaky` → `flakyfix.known`).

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

머지 요청이 한 건도 없는 선행(조사·점검처럼 코드 없이 닫히는 이슈)은 머지 사건이 오지 않으므로 그 닫힘이 깨운다(이슈 #1763). 닫기 꼬리 `issues._emit_unblocked` 가 해제 알림 전에 `_wake_unblocked` 를 불러, 이번 닫힘으로 확정 선행이 전부 풀린 `wait:merge` 대기자를 같은 `merge_waiters` 잣대로 골라 띄우고 `[선행 해제 발사] #<선행> 완료 — launched …` 한 줄을 남긴다(막힌 대기자는 `[선행 해제 발사 안 함]`, 태그 유지). 선행에 머지 요청이 있으면 열렸든 실패했든 닫힘으로는 띄우지 않는다. 표식 없는 이슈는 알림만 받는다. `bin/issue-new` 는 `--dep` 만 받고 `wait:merge` 가 없으면 stderr 로 그 사실을 한 줄 알린다.

선행이 다른 이슈로 인계되면 그 선행은 받은 이슈로 옮겨진다(이슈 #20539, `handdep.move`). 코드가 받은 이슈 이름으로 들어와 옛 선행을 기다리면 아무 착지도 대기자를 못 찾기 때문이다(#2548 이 인계된 #2547 을 기다린 채 #2549 의 머지를 놓쳤다). 인계된 순간에는 띄우지 않고, 받은 이슈가 착지하거나 닫힐 때 위 규칙대로 뜬다.

- 옮기는 때는 `issue-close --end 인계`(닫은 뒤 `--to` 만 기록할 때도)와 후속 등록 폼의 원 이슈 닫기이고, 응답에 `dep-moved:` 줄이 선다. 화면에서 닫은 인계, 팀으로 올린 이슈, 열린 머지 요청이 취소로 끝난 인계는 배치 tick(10분)의 `sweep` 이 옮긴다. `sweep` 은 앞 이슈가 남의 담당 팀 이슈면 건드리지 않는다 — 그 머지 큐는 그 PC 에만 있다.
- 인계가 이어지면 마지막 받은 이슈까지 걷는다. 순환이 되는 선행과 대기자 자신이 받은 일은 옮기지 않는다.
- 앞 이슈에 열린 머지 요청이 있거나, 선행을 건 뒤 착지했거나, 닫은 뒤 실패해 다시 올릴 요청이 있으면 옮기지 않는다 — 그 착지가 깨우는 몫이라, 옮기면 잔여까지 기다려 늦어진다.
- 이미 시작한 이슈(진행인데 `wait:merge` 가 없다)와 `merge-request --wait` 가 잠깐 건 선행은 두고, 팀 이슈의 선행은 팀 이슈로만 옮긴다.
- 받은 이슈가 인계 전에 올려 둔 머지 요청이 착지해도 뜬다 — 그 요청에 넘긴 일이 들었는지 관제소는 모른다.
- 받은 이슈가 이미 착지했거나 끝나 있으면 옮기되 저절로 뜨지 않는다고 로그와 닫기 응답에 적는다.
- 조정 하위 이슈가 제 조정 이슈로 넘긴 인계(재해석의 닫기)도 옮기지 않는다(이슈 #20842). 조정 이슈는 하위 이슈가 다 닫혀야 닫혀, 형제의 선행을 그리로 옮기면 서로 기다린다. 이슈 조정자가 새 하위 이슈를 만들고 `issue-close <옛 번호> --end 인계 --to <새 번호>` 를 적으면 그때 새 번호로 옮긴다.
- 받은 이슈가 없는 인계(`--to 사람`)와 절단은 그대로다(`[선행 해제 발사 안 함]`, 사람이 띄울 차례).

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

패스당 한 번만 치는 이유는 `deploy-console` 이 `console.service` 를 재시작해 보고 있는 화면이 끊기기 때문이다. claude-home 은 2026-09-20 하루에만 커밋이 46건이었고, 받아들인 비용은 "머지마다 한 번"까지다.

배포를 배포 락 안에서 치는 이유는 덜 자명하다. `deploy-console` 은 배포 자리의 `*.py` 를 파일 단위 `cp` 로 덮으므로, `merge_worker.py` 는 새것인데 `tracker.py` 는 옛것인 창이 열린다. 그 창에 timer 나 등록 발사가 새 워커를 띄우면 두 버전이 섞인 채 돈다. 락이 하나였을 때는 그 락을 쥔 채 배포해서 새 워커가 `acquire_lock()` 에서 나갔다. 락이 저장소마다가 된 뒤로(이슈 #1538) 저장소 락은 그 창을 못 닫는다. claude 배포 도중에 edge 워커가 뜰 수 있다. 그래서 장치가 셋이다.

- 배포는 `~/.watchdog/merge-deploy.lock` 을 `LOCK_EX` 로 쥔 채 친다. 최대 `DEPLOY_LOCK_WAIT_SEC`(60초) 기다리고, 못 잡으면 배포 실패 갈래로 알리고 배포하지 않는다.
- 워커 진입점(`main` 의 `--drain`·`--tick`)은 DB 를 열기 전에 그 락을 `LOCK_SH | LOCK_NB` 로 잡아 보고 곧바로 놓는다. 못 잡으면 배포 중이라 아무것도 안 하고 나간다. drain 내내 쥐지 않는 이유는 쥐면 claude 배포가 한 시간짜리 edge drain 을 기다리기 때문이다. 진입점은 지연 import 하는 모듈(`batch`·`coord`·`issues`·`repos`·`merge_queue`)을 미리 싣는다.
- 이미 도는 다른 저장소 워커는 함수 안의 지연 import 로 새 판 파일을 실을 수 있다. 배포는 끝나면 세대 표식(`~/.watchdog/merge-deploy.stamp`)을 올리고(rc 와 무관하게, 헬스체크 실패는 `cp` 뒤다), `drain` 은 다음 행을 집기 전마다 표식과 배포 락을 본다. 바뀌었으면 패스를 접고(`out["redeployed"]`) 락을 놓은 뒤 그 저장소 워커를 새로 띄운다.

배포 호출을 `main()` 으로 올리면 안 된다. 사람이 손으로 친 `bin/deploy-console` 도 같은 락을 `LOCK_EX` 로 잡고 세대 표식을 올린다(이슈 #20167). 워커가 부른 실행은 스크립트가 「락을 쥔 프로세스가 내 조상이다」(조상마다 `/proc/<pid>/fdinfo`)로 알아보고 잡지 않는다. 그래서 `run_deploy` 가 배포 명령을 워커의 자손으로 부르는 꼴을 바꾸면(분리 유닛·원격 실행) 워커가 부른 배포가 제 락을 기다리다 시한(600초)에 걸린다.

옛 단일 락(`~/.watchdog/merge-worker.lock`)은 바깥과의 계약이라 지우면 안 된다. 이 파일을 EX 로 잡는 쪽이 저장소 밖에 있다. 143 옛 팀 콘솔의 `watchdog-personal/team-143/edge-follow/edge-follow` 가 `flock -n` 으로 잡았는데 판 E 정리(이슈 #2294, 2026-12-13)에서 걷었고, EdgeSquare `bin/nightly-full` 의 `take_merge_lock` 은 무거운 레인 동안 EX 로 쥔다. 그래서 `acquire_lock(repo)` 는 저장소 락(EX)보다 먼저 옛 락을 `LOCK_SH | LOCK_NB` 로 잡고, 돌려준 락(`RepoLock`)이 닫힐 때까지 두 fd 를 함께 쥔다.

- 저장소가 다른 새 워커끼리는 SH 를 함께 쥐어 서로 막지 않는다.
- 새 워커가 하나라도 돌면 바깥 쪽과 옛 코드 워커의 EX 는 못 잡고 비켜선다. 한 체크아웃에 쓰는 쪽이 둘이 되지 않는다.
- 바깥 쪽이 EX 를 쥐면 새 워커는 저장소를 가리지 않고 비켜선다(None). nightly-full 이 쥔 동안은 claude 줄까지 선다. 알려진 잔여이고, 고칠 자리는 이 저장소가 아니라 EdgeSquare 쪽이다(nightly-full 이 `merge-worker.edge.lock` 을 잡는다).
- 저장소 락을 못 잡으면 SH 도 곧 놓는다. 남기면 그 프로세스가 사는 동안 바깥 EX 가 막힌다.

이 변경을 싣는 배포는 옛 락을 EX 로 쥔 옛 코드 워커가 치므로, 그 워커가 끝날 때까지 새 워커는 비켜선다.

배포 실패는 큐를 세우지 않는다. 머지는 이미 끝난 사실이다. 또 `deploy-console` 의 유닛 드리프트 게이트(`bin/units check`)는 새 유닛 템플릿이 든 머지마다 정상적으로 실패하는 물건이라, 그것을 정지 사유로 쓰면 큐가 자기 기능을 추가할 때마다 선다. 대신 알림 1건과 머지된 모든 이슈의 로그 한 줄(`[배포]`/`[배포 실패]`/`[배포 되돌림]`)로 남긴다. 알림 종류는 `blocked` 다. `merge` 는 2026-09-13 부터 통지라 배지 밖으로 빠지기 때문이다.

관제소 배포가 종료코드 5 로 끝나면 되돌린 것이다(이슈 #20121). 로그는 `[배포 되돌림]`, 알림 제목은 「배포 되돌림」이고, push 와 머지 뒤 작업 다음에 `_fix_after_deploy` 가 수리 이슈를 하나 연다(`mainfix.open_fix("deploy", …)`). 배포가 지나면 같은 자리가 그 칸을 비운다(`settle`). 5 의 뜻은 `bin/deploy-console` 의 것이라 다른 저장소의 5 는 여느 배포 실패다. 이 저장소의 배포 시한은 기본(300초)보다 길어, 패스가 다음 행을 집을 때 여유 300초 위에 그 시한을 더 남긴다(`pass_end_reserve`).

수동 경로 `POST /merge/<id>/run` 에는 배포가 달리지 않는다. 그 경로는 콘솔 HTTP 스레드라서, 배포가 콘솔을 죽이면 그 응답이 영영 오지 않는다.

### 워커를 `systemd-run` 으로 띄우는 이유

같은 이유로 `spawn_worker` 의 발사 방식이 바뀌었다(이슈 #705, 독립 리뷰 C1). 옛 판은 `setsid` + `Popen` 이었는데, `setsid` 는 세션만 옮기고 cgroup 은 떼지 못한다. 그 자식은 `console.service` 의 cgroup 에 남고, 그 유닛은 `KillMode=control-group` 이다(라이브 실측 2026-09-21).

그래서 배포가 콘솔을 재시작하는 순간 워커가 자기 배포에 죽는다. 그러면 `deploy-console` 의 헬스체크 네 단(도달, 본문 마커, 아이콘 폰트, 셸 자산)도, 워커의 이슈 로그와 `blocked` 알림도 통째로 돌지 않는다. 하필 `cp` 와 재시작 뒤에서 죽으므로, 침묵하는 실패가 "라이브가 낡음"에서 "라이브가 깨짐"으로 옮겨 간다.

지금은 `systemd-run --user --collect` 로 자기 유닛에 띄운다. 선례는 `issue_triage._spawn` 이고, 처음 이 방식을 쓴 옛 `nightly.kick` 은 #742 에서 걷었다.

- 유닛 이름은 짓지 않는다. systemd 가 `run-p<PID>-i<ID>` 를 붙이므로(실측) 연속 등록이 "이미 있는 유닛"으로 깨지지 않는다. 같은 저장소의 동시 실행은 `flock` 이 이미 막는다.
- argv 는 `merge_worker.py --drain --repo <저장소>` 다(이슈 #1538). 부르는 쪽(등록·승인·재시도·깨우기·정지 해제·확인 불가 풀기·`--tick`)이 그 행의 저장소를 넘긴다. 저장소를 모르면(`spawn_worker()`) 일이 있는 저장소마다 하나씩 띄운다.
- 환경은 접두 셋(`WATCHDOG_`, `OPS_SVC_`, `JIRA_`)만 골라 넘긴다. `systemd-run` 은 호출자 환경을 물려주지 않으므로, 옮기지 않으면 워커가 조용히 다른 tracker DB 를 본다.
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
- 오래 걸리는 작업은 선언에 `detach = true` 를 적는다(이슈 #2380 — 공개 레포 발행 `bin/publish --push` 는 그때 24~30분이라, 락 안에서 돌면 패스마다 그 저장소 머지 줄이 25분 막혔다. 그 발행은 이슈 #20121 에서 3시간마다 도는 주기 작업으로 옮겼다 — [`deploy.md`](deploy.md) 「머지와 전체 시험」). `on.merge` 의 `command` 에만 쓰고 `lock = true` 와 함께 쓰지 않는다(선언 오류). 흐름은 셋이다.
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
- 본문 트리 일곱: `photos`(찍은 사진과 그 글, 이슈 #20792), `files`(43개 44M), `reports`(424개 91M), `meetings`(167개 7.4M), `memos`(6개), `quick`(음성메모의 글과 소리, 이슈 #20744), `project-files`(1개)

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

지울 스냅샷은 이름부터 `.deleting-<이름>` 으로 바꾸고 지운다(이슈 #20872). 그대로 지우다 끊기면 `meta.json` 이 먼저 사라진 반쪽이 남는데, 폴더 시각이 방금이라 가장 새 스냅샷으로 세이고 보존 기간만큼 더 산다. 2026-12-31 에 그렇게 5.1GB 가 남았다. `meta.json` 이 없는 자리의 나이는 폴더 시각과 이름의 날짜 가운데 이른 쪽으로 본다.

지우기는 회차가 시작한 지 45분(`PRUNE_STOP_SEC`)이면 멈춘다. 남은 것은 다음 회차가 잇고 종료코드는 0 이다. 유닛 시한은 60분이다. 그래서 시한에 죽은 회차는 스냅샷을 못 뜬 회차다.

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

### 바쁜 밤

백업 디스크(hp타워)는 회전 디스크라, 다른 일이 함께 읽으면 평소 1분인 뜨기가 열 배로 는다. 2026-12-25 와 12-31 회차가 옛 시한 10분에 죽었고, 12-25 는 온전한 스냅샷이 없다(이슈 #20872). 입출력 순위를 올리는 것은 답이 아니다. 보통 순위의 읽기 셋을 함께 돌려 재면 `idle` 이든 보통 순위든 DB 사본에서 똑같이 멎었다. 그래서 시한을 넉넉히 두고, 같은 디스크를 10분 넘게 읽는 크기 재기(`retention-measure`)를 05:10 으로 뗐다. 새벽에 백업 자리를 읽는 일을 더하면 04:00~05:00 을 피한다.

실패한 회차가 스냅샷은 남겼는지는 `run_word()` 가 가른다. 배치 화면의 타이머 꼬리와 관제소 점검 알림이 그 말을 싣는다.

어느 밤에 디스크가 바빴는지는 `sar -d -p -f /var/log/sysstat/sa<날짜>`, 뜨는 데 걸린 시간은 스냅샷 `meta.json` 의 파일 시각에서 `backed_up_at` 을 뺀 값으로 본다.

### 복원

복원 레시피 `RESTORE.md` 는 스냅샷마다 `backup()` 이 `meta.json` 을 쓴 직후 같은 디렉터리에 쓴다(`state_backup._restore_md`). 명령은 그 스냅샷의 `meta["sources"]` 에서 뽑으므로, 고른 스냅샷 안의 `RESTORE.md` 가 그 회차의 정본이다. 아래는 그 레시피가 내는 순서다.

1. 스냅샷을 고른다. 자리는 `/srv/watchdog-backup/<날짜>` 이고, 같은 날 두 번 돈 회차는 `<날짜>-2` 형제다. 최신은 이름이 아니라 `meta.json` 의 `backed_up_at` 으로 가른다(`state_backup.latest()` 와 같은 기준).
2. 관제소를 멈춘다. `systemctl --user stop console.service` 와 `systemctl --user stop batch.timer` 두 줄이다. 도는 채로 덮으면 상주 콘솔이 옛 연결을 쥔 채 새 파일에 쓴다.
3. 지금 DB 를 옆으로 치운다. `~/.watchdog/tracker.db` 를 `tracker.db.before-restore` 로 옮기고 `tracker.db-wal` 과 `tracker.db-shm` 을 지운다.
4. 스냅샷의 DB 를 원래 자리로 복사한다. 레시피에는 `cp <스냅샷>/tracker.db <원본 경로>` 한 줄이 있다. 사본은 `journal_mode=DELETE` 로 닫힌 한 파일이라 `-wal` 과 `-shm` 을 같이 옮길 필요가 없고, 관제소가 열면 다시 WAL 로 돌아간다.
5. 본문 트리를 합친다. 트리마다 `cp -rn <스냅샷>/<트리>/. <원본>/` 한 줄이고 뒤 주석에 파일 수와 바이트가 붙는다. `-n` 이라 사본에 없는 최신 파일은 남는다. 통째로 되돌리려면 대상 디렉터리를 먼저 치운다.
6. 2단계에서 멈춘 유닛 셋을 `systemctl --user start` 로 다시 띄운다.

적용 확인: 6단계로 유닛을 띄우기 전에 잰다. 띄운 뒤에는 새 쓰기가 들어와 행 수가 달라질 수 있다. 복원한 `tracker.db` 에서 `PRAGMA integrity_check` 가 `ok` 이고, `VERIFY_TABLES` 다섯 표(`issue`, `issue_log`, `issue_report`, `merge_request`, `project_rev`)의 행 수가 그 스냅샷 `meta.json` 의 `sources` 아래 `tracker.db` 항목 `rows` 와 같다. 백업할 때 사본을 잰 것과 같은 검사다.

되돌리기: 관제소를 다시 멈추고 `tracker.db.before-restore` 를 `tracker.db` 로 되돌린 뒤 띄운다. 본문 트리는 `-n` 합치기라 있던 파일을 덮지 않았으므로 되돌릴 것은 사본에서 새로 들어온 파일뿐이다.

### 이 백업이 막지 못하는 것

여전히 같은 호스트다. 타워 자체가 사라지는 시나리오는 다른 호스트로 옮기는 단계가 따로 있어야 막는다.

실패는 관제소 점검 `backup_state`([`monitoring.md`](monitoring.md) 「점검 세트」)와 배치 화면의 타이머 타일이 알린다.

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

CLI 는 큐의 백업보다 하나를 더 담는다. git 이 무시하는 파일 가운데 다시 못 만드는 것(`HANDOFF.md`, `.superpowers/` 장부 등)이 `ignored/` 에 든다. 고르는 잣대는 가드와 같은 `claude-plugin/lib/wtloss.py` 다. 합이 200MB(`IGNORED_MAX_BYTES`)를 넘으면 담지 않고 거절한다. 브랜치 없는(detached) 워크트리는 `detached-<sha 앞 10자>` 이름으로 담는다. HEAD 커밋이 어느 브랜치에도 없으면 거절하고 브랜치부터 달게 한다 — 백업은 커밋을 담지 않는다(이슈 #20613).

적용 확인: `~/.watchdog/worktree-archive/<날짜>-<브랜치>/` 에 백업과 `RESTORE.md` 가 생긴다.

되돌리기: 그 디렉터리의 `RESTORE.md` 레시피로 복원한다. 백업은 `PRUNE_DAYS`(5일)가 지나면 `prune()` 이 지우므로, 복원은 그 안에 한다.

### 삭제 지점 가드

삭제 지점은 `hooks/worktree-archive-guard.py`(PreToolUse Bash)가 지킨다. 지우면 잃는 것이 있는 `git worktree remove` 를 차단하고, 대상 경로를 해석하지 못하면(`$(…)`, 변수, `xargs`, `bash -c`) 통과시키지 않고 차단한다(fail-closed).

`ask` 가 아니라 `deny` 인 것은 bypass permissions 모드가 `ask` 를 무시하고 통과시키기 때문이다(2026-08-21 실측). 사고가 난 모드가 바로 그 모드다. 탈출구는 `ESQ_NO_ARCHIVE_GUARD=1` 이다.

가드 대상은 저장소 목록이다(`CLAUDE_WT_REPOS`, 기본은 `config.MERGE_REPOS`). `config.CODE_OPEN_REPOS` 와 같은 모양이다. 큐가 claude-home 도 백업하게 된 이상, 그쪽 삭제 지점을 열어 두면 백업은 뜨는데 우회는 그대로 남는다(#170).

잃는 것이 있는지는 `claude-plugin/lib/wtloss.py` 가 git 으로 잰다(이슈 #20613). 아래가 모두 없으면 백업이 없어도, 브랜치가 없어도 조용히 통과한다. 세션이 쓰임이 끝난 워크트리를 사람에게 묻지 않고 치우는 길이다.

| 잃는 것 | 재는 법과 예외 |
|---|---|
| 커밋 안 한 변경, 새 파일 | `git status`. 새 심볼릭 링크는 세지 않는다(내용은 밖에 산다) |
| 무시되는 파일 | 다시 만드는 것(`REGEN_DIRS`·`REGEN_FILES`·`REGEN_SUFFIXES`, 원본이 옆에 있는 `.gz`·`.br`), 메인 체크아웃에 똑같이 있는 것, 스냅숏(`refs/handoff/<브랜치>`)과 같은 `HANDOFF.md` 는 뺀다. 목록에 없는 이름은 잃을 것으로 본다 |
| HEAD 커밋 | 브랜치 워크트리는 브랜치가 남으니 세지 않는다. detached 면 브랜치·원격 브랜치·태그에서 닿는지 본다. 같은 명령에 `branch -D` 가 있으면 base 나 원격 브랜치에 있어야 한다 |
| 진행 중인 작업 | 병합·리베이스·체리픽 등의 표지 파일 |

하나라도 못 재면(git 실패, 10초 넘김) 막는다. 막을 때는 잃는 것의 이름과 세션이 스스로 풀 길(커밋, 백업, 브랜치 달기)을 적는다.

잃을 것이 있으면 그것을 담은 지금 시점의 백업이 있을 때만 통과한다. 이름과 sha 가 맞아도 백업 뒤에 고친 파일은 다시 막는다. sha 가 다른 백업은 같은 이름으로 다시 판 워크트리의 것일 수 있어 세지 않는다.

다른 세션이 쓰는 워크트리인지는 보지 않는다. git 잠금이 걸린 워크트리는 git 이 `--force` 두 번을 요구해 거절한다(실측).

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

claude-run 의 타깃 쪽 launcher 다. 타워 `~/bin/` 에 설치되고 ssh 로 불린다. 여덟째 인자인 perms 슬롯은 `skip`, `plan`, `shut`, `-` 넷 중 하나다. 무인 세션의 권한 모드를 고치거나, 무인 세션이 권한 요청에 막혔을 때 이 절을 읽는다.

### perms 슬롯의 계약

perms 슬롯이 `skip`, `plan`, `shut`, `-` 밖의 값이면 exit 2 다. 오타가 조용히 auto 로 떨어져 무인 세션이 분류기에 막히는 것을 끊는다(이슈 #267). 셋은 상호 배타라서 슬롯 하나를 나눠 쓴다. 가두는 `shut` 은 아래 「남의 글을 읽는 한 번짜리」에 있다. 동시 지정은 `claude_run.build_argv` 가 끊는다.

무인 발사 3경로(배치, 머지 수리, `/claude-run`)는 `skip_perms=True` 를 명시한다. 사람이 고르는 이슈 카드만 체크박스다. 체크박스의 초기 상태는 `/settings` 의 `launch.skip_perms`(공장값 해제)이고, 켜지는 것은 제출할 때 명시적으로 체크한 경우뿐이다. 자동 이어발사는 부모 세션 값만 승계하고 설정을 보지 않는다.

이렇게 정한 이유는 auto 모드가 `git status`, `bin/esq-test`, `git commit` 까지 막았기 때문이다(2026-09-02 실측 21건, 전부 플래그 없는 세션).

판 밖 발사(`handle_spawn_api`)와 그 tick 재개(`resume_on_slot`, 이슈 #768)도 같은 무인 skip-perms 발사이고, 네 경로와 달리 이슈 발사 갈래(`_auto_launch`)를 탄다. 발사 자리는 모든 경로가 같다 — 등록 저장소의 묶인 경로(`repos.launch_cwd`)이고, 못 풀면 띄우지 않고 거절한다(이슈 #1155). 옛 설정 `launch.cwd` 와 폴백 상수는 걷었다.

한 번짜리(`once`, `claude -p`)는 perms 슬롯 대신 열한 번째 자리 b64allow 로 허용 규칙을 받을 수 있다(이슈 #20743). `run_claude(allow=[…])` 가 준 규칙을 wrapper 가 `--settings` 의 `permissions.allow` 로 싣고, 사람의 설정과 합쳐진다. 쓰는 곳은 녹음 정리(회의록과 메모), 회의록 회신, 독립 확인자, 이슈의 재해석과 판 짜기다. bg 나 이어 띄우기와 함께 주면 exit 2 이고, 옛 wrapper 사본은 이 자리를 보지 않아 규칙 없이 뜬다.

남의 글을 읽는 한 번짜리는 가둔다(이슈 #20792, `run_claude(allow=[…], shut=["<폴더>"])`). 허용 규칙은 더하기뿐이라 사람의 auto 모드와 허용 규칙, MCP 가 합쳐지기 때문이다. `shut` 은 폴더의 목록이고 base64 로 열네 번째 자리에 간다. perms 자리에는 `shut` 을 적는다. 그 자리를 모르는 옛 wrapper 사본(`~/bin`)은 모르는 perms 라 exit 2 로 끝나니 열린 채 뜨지 않는다. 쓰는 곳은 사진 옮기기(`plugins/meetings/photoread.py`), 회의록 정리와 메모 정리, 회신 초안, 이슈 재해석과 판 짜기다(이슈 #20882). 다른 PC 로는 어느 PC 에서나 뜻이 같은 폴더(`prompt_pieces.far_dirs`)만 간다. 다른 구동기로는 거절이라, Claude 가 아닌 구동기로도 뜨는 자리는 `dispatch.shut_for` 로 준다. 그때는 가두지 못하고 뜬다.

가둔 세션이 할 수 있는 것은 이렇다(2.1.358 실측). 발사문과 규칙을 쓸 때 본다.

- 준 폴더와 cwd 는 규칙이 없어도 읽힌다. 토큰이 있는 상태 뿌리(`~/.watchdog`)나 저장소를 주지 않는다. 쓰기는 `Edit` 규칙이 연다.
- 그 밖의 파일은 `Read` 규칙이 있어도 Read 도구로는 안 열리고, 같은 규칙으로 Bash 의 `cat` 은 된다. 그래서 발사문은 정리 규칙과 용어표를 `cat` 으로 읽게 한다.
- `cat`, `ls`, `grep`, `sort`, `wc`, `sleep` 과 `until [ -f … ]` 는 규칙 없이 된다. `python3`, `curl`, `cp`, 변수가 든 반복, 허용한 명령 뒤에 `; echo $?` 를 붙인 것은 막힌다.
- 플러그인이 끼운 알림 줄(`notify_cmd`)은 못 쓴다. 발사문은 `prompt_pieces.plain_notify`(관제소의 `bin/notify`)를 적는다.
- 없는 폴더는 말없이 버려진다. 세션 하나의 임시 폴더(`/tmp/watchdog-i…`)는 wrapper 가 만들고 거기서 뜬다.
- 10분을 넘긴 명령은 뒤로 넘어가고, 끝나면 세션이 이어 간다(25분짜리로 쟀다).

**독립 확인자는 가두지 않는다**(`proofask.py`, 결정 20882.1). 확인자의 일이 항목에 적힌 아무 명령이나 돌리고 화면을 밟는 스크립트를 짜는 것이라, 일할 만큼 열면 규칙이 막는 것이 없다. `capture run` 하나만 열어도 그 뒤에 아무 명령이나 온다. 대신 발사문 전부를 사람이 읽고 누를 때만 뜬다. 가두려면 규칙이 아니라 운영체제 수준의 격리가 필요하다.

다른 PC 로 갈 수 있는 한 번짜리는 규칙을 자리표시로 적는다(이슈 #20771). `Bash({wd_bin}/issue-close 12 …)` 처럼 적으면 세션을 띄우는 PC 가 `prompt_pieces.fill_rules` 로 제 경로를 채우고, `~` 를 편 꼴과 심볼릭 링크를 지난 꼴도 더한다. 다른 PC 로 보낼 수 있는 것은 `{wd_bin}/` 의 명령, `{wd_home}/` 과 `/tmp/` 의 파일뿐이다(`prompt_pieces.far_rules`). 보내는 쪽(`run_claude`)과 받는 쪽(`errand`)이 모두 이것으로 거른다. 명령의 규칙은 `prompt_pieces.rule` 이 발사문의 명령 줄에서 세션이 채우는 자리만 `*` 로 바꿔 짓는다. 그래서 발사문과 규칙이 어긋나지 않는다.

`tests/test_unattended_perms.py` 가 `run_claude` 호출부마다 `once=True` 또는 `skip_perms`/`perm_mode` 명시를 소스 스캔으로 강제한다.

### 대가와 운영 함정

bypass 세션에서는 전역 `permissions.ask`(Artifact 발행, `git reset --hard`)가 통과된다. 그 컨펌은 이 4경로에 기계 강제가 없으므로 프롬프트 규율(공리 2)만 남는다.

머지 수리 세션은 워크트리가 없으면 발사하지 않고 알림을 보낸다. 홈 폴백은 폐지했다.

저장소의 이 스크립트를 고치면 `cp` 로 `~/bin/` 에 다시 깔아야 한다. `bin/deploy-console` 이 드리프트를 잡아 멈춘다.

## `tests/live/*.mjs`

pytest 가 줍지 않는 손 게이트다. 브라우저가 있어야 잴 수 있는 드래그와 폭을 Playwright 로 잰다. 2026-09-24 실측으로 `tests/live/*.mjs` 17개와 `.py` 게이트 3개가 있고, 이 문서가 이름을 든 것은 그중 아홉이다. 돌리는 법은 전부 `tests/live/README.md` 에 있다. 달력 하네스 넷(`calendar-drag`, `calendar-grid`, `calendar-issue`, `calendar-width`)은 판 G 부터 `plugins/google/live/` 에 있고 돌리는 법은 같은 README 에 있다.

이 절이 다루는 다섯은 다음과 같다.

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

## `usageprice.py`·`usagerole.py`·`usagescan.py`·`usagecalc.py`

토큰 사용량 모으기와 셈(이슈 #20436 판 2, 설계서 `specs/2026-12-15-usage-screen-20436-design.md`)이다. 판 3 의 화면은 `usagecalc.report()` 만 부른다.

- 칸이 한 시간인 까닭은 계정 주간 한도의 창이 하루 중간에 열려서다. 날짜 칸이면 창의 몫을 못 낸다. 맥락 칸(`BANDS`)의 첫 경계를 10만 이하로 잡은 것도 같은 식이다 — haiku 5.5 는 프롬프트(입력 + 캐시 쓰기 + 캐시 읽기)가 10만 토큰을 넘으면 단가가 다섯 배라 칸만으로 단가가 정해진다.
- 요청 하나를 두 번 세지 않는 장치가 둘이다. 한 파일 안에서는 `requestId`(없으면 `message.id`)로 접고 마지막 줄의 값이 이긴다. 파일 사이에 겹친 요청(실측 50건)은 `seen`(요청 열쇠 → 먼저 읽은 파일)이 막는다. 먼저 읽는 순서가 `(mtime, 경로)` 오래된 순이라 같은 DB 는 늘 같은 임자를 낸다.
- 한 회차는 `RUN_MAX_SEC` 안에 끝나야 하고 Pool 갈래는 그 마감까지만 결과를 기다린다. 일꾼이 SIGKILL 로 죽으면 결과가 영영 안 오니, 마감을 넘기면 `partial=1` 로 멈추고 Pool 을 거둔다(넣은 파일은 그대로, 나머지는 다음 회차가 읽는다). 유닛에도 `RuntimeMaxSec`(+120초)을 건다.
- 이어 읽기는 한 파일 안에서 같은 요청의 줄이 늘 이어져 있다는 실측(뒤로 돌아온 것 0건, 되풀이된 usage 값도 같음)에 기댄다. 두 번에 걸친 요청은 `file.tail` 에 마지막 요청의 열쇠·칸·토큰을 남겨 두었다가 새 값으로 바꿔 넣는다.
- 디스크에서 사라진 파일의 행은 지우지 않는다. 대화 기록은 한 달쯤 뒤 지워지고 그보다 앞은 이 DB 에만 남는다. 그래서 `usage.db` 는 상태 백업(`state_backup`)에 들고, WAL 이라 파일만 복사하면 모자란다 — 백업은 SQLite 백업 API 로 담는다. 파일이 없으면 백업을 건너뛴다.
- 이 PC 에 대화 기록이 없는 옛 회차(10월 앞)는 `old` 표(세션 합계와 금액)가 받는다. `bin/usage-backfill [--dry-run]` 이 개인 묶음의 mangru 색인(`ai_sessions.sessions_by_id`, ccusage 덮어쓰기는 `kick=False`)에서 한 번 채운다. 이슈 DB·색인은 읽기만 하고 스캔 잠금을 쥐고 `old` 만 쓴다(남이 쥐었으면 한 줄 찍고 0). 같은 sid 는 덮어써 다시 돌려도 같다. 토큰이 하나도 없는 행은 건너뛰고, 토큰이 있는데 금액이 0 이거나 단가 모르는 모델이 든 금액은 None 이다(0달러로 두지 않는다). 하위 합 칸이 없는 행은 `sub_usd` 가 None 이다. `usagecalc.cells` 는 대화 기록을 센 세션의 `old` 행을 합에서 뺀다. 본체는 mangru 를 import 하지 않아 이 스크립트가 유일한 자리다.
- `at_least` 는 모르는 몫이 합에 든 표시다. 단가를 모르는 모델, 금액을 모르는 옛 행(하위 합 칸이 없던 행은 토큰이 0이어도), 못 센 회차(`missing`)가 있으면 서고, 아는 몫이 없으면 금액은 None 이다. 화면은 「이상」으로 적는다.
- 이슈에 이으려면 세션마다 주 이슈 하나가 필요하다. `sessionlist.primary_issue` 가 정하고, 한 이슈에만 걸리고 커밋으로 붙은 행이 없는 세션은 묻지 않고 그 이슈로 둔다(1,924세션을 1초 → 0.1초로 줄이는 지름길이고 같은 답인지 시험이 본다).
- 손으로 돌리기: `python3 usagescan.py scan [--json]`(잠금 아래 한 번 모은다), `python3 usagecalc.py [--since D] [--until D] [--issue N]… [--json]`(`--until` 날짜는 안 든다). 시험이나 따로 돌릴 때는 `WATCHDOG_USAGE_DB` 로 DB 자리를 돌려라.
- 알려진 한계: 응답이 흐르는 도중에 포크한 하위 에이전트는 부분 usage 를 복사해 간다. 그 복사본 파일이 먼저 읽히면 그 요청의 출력이 짧게 센다(실측 41.9만 요청 가운데 1건).

## `outpulse.py`

이슈 목록의 진행 중 줄이 5초마다 묻는 값의 바닥이다(이슈 #20699, 설계서 `specs/2026-12-24-row-tokens-20699-design.md`).

- 기록마다 inode 와 읽은 자리를 들고 붙은 줄만 센다. 안 바뀐 기록은 열지 않고 stat 만 한다. 크기가 읽은 자리보다 줄었거나 inode 가 바뀌면 그 기록만 처음부터 다시 센다. 줄바꿈이 아직 없는 끝 조각은 다음 부름이 읽는다.
- 출력은 `message.id` 로 묶어 커진 만큼만 더한다. 한 메시지가 블록마다 한 줄로 적히고 줄마다 같은 usage 가 되풀이되기 때문이다. 막대의 칸은 읽은 때가 아니라 줄의 시각으로 고른다.
- 하위 작업의 출력은 끝난 것도 총량에 든다. 끝난 순간 빼면 숫자가 줄어든다. `subs` 에는 안 끝난 것만 든다.
- 턴과 도구를 여닫는 규칙은 `transcript.turns`·`open_tools`·`signal` 과 같아야 한다. 그쪽을 고치면 `_Log` 도 고치고 `test_open_tools_match_transcript` 의 표에 그 장면을 더한다.
- 셈은 프로세스 안에만 있다. 48시간 동안 아무도 안 물은 기록의 셈은 새 기록을 담을 때 버린다.

- `attach` 가 목록과 판의 진행 중 행에 `row["tk"]`(`entry`)를 달고, `reply` 가 `GET /issues/pulse` 의 답을 낸다. 답의 줄에는 `pulse_view.said` 의 글이 `say` 로 더 실린다. 화면 스크립트가 문장을 따로 짓지 않게 하려는 것이다. 답은 캐시된 세션 목록만 읽는다. 목록을 짓거나 갱신을 걸지 않는다. 화면 쪽 설명은 `docs/console-screens.md` 「`/issues/pulse` 진행 중 줄의 출력」이다.

## `pulse_view.py`

이슈 목록 진행 중 줄의 출력 칸을 그린다(이슈 #20699). 값은 `outpulse.entry` 가 낸 dict 이고 `now` 는 epoch 초다.

- 글은 `said` 에만 적는다. 처음 그린 목록과 5초 답이 같은 글을 쓰려면 짓는 곳이 하나여야 한다. `outpulse` 가 이 모듈을 부르므로 이쪽에서 `outpulse` 를 import 하면 서로 부르게 된다.
- `sub`(데스크톱)와 `subm`(폰)은 html 이고 나머지는 이스케이프하지 않은 글이다. 형편(명령 n분째, 출력 없음, 게이트 단계)은 올림 글 앞에도 적는다. 칸이 `role="img"` 라 안의 글이 읽히지 않기 때문이다.
- 모르는 값은 None 이고 0 으로 적지 않는다. 토큰을 모르는 줄은 진행 시간만 서고, 지난 회차의 토큰을 모르면 이슈 글에는 시간만 선다. 못 읽은 지난 회차가 있으면 이슈 합에 「이상」을 붙인다.
- 수의 반올림은 정수 셈이다. 화면 스크립트가 같은 표를 따라야 하는데 파이썬과 자바스크립트의 소수 반올림은 딱 절반인 값에서 갈린다.
- 막대 높이는 1분 출력의 제곱근이다. 줄은 7,000토큰, 머리의 합은 20,000토큰에서 꽉 차고 출력이 있던 분은 적어도 12% 다.
- 게이트 단계 이름은 `span.wtk-g` 로 싼다. 「plugin-edgesquare」처럼 긴 이름이 오면 이름만 줄고 끝의 %와 늦은 시간은 남는다.

## `usagewin.py`

토큰 사용량 화면(`/usage`, 판 3)이 읽는 셈이다. 시안 `specs/2026-12-15-usage-screen-20436-mockups/v2/src/calc.py` 를 옮겼고 식과 판단은 같은 폴더 `decisions.md` 가 정한다.

- **캐시 열쇠에 마지막으로 센 때(`meta.scanned_at`)가 든다** — 새로 센 뒤에는 옛 `Win` 이 안 나온다. 이슈 DB(상태·회차 이름)는 세는 쪽이 바꾸지 않아 60초 칸으로만 갱신한다(`_minute`). 12개를 넘으면 오래된 것부터 버린다. `Win` 은 만든 뒤 바뀌지 않아 읽는 쪽이 값을 고치지 않는다.
- **분이 바뀐 뒤 첫 열기가 느리지 않게 `Win` 밑에 두 겹을 더 둔다**(이슈 #20543). 요약 화면은 기간 일곱 벌(이번, 앞, 계정마다의 한도 창)을 세는데, `Win` 캐시가 분마다 비어 같은 이슈 세션 표를 열네 번 읽느라 1초가 걸렸다. ① 기간이 달라도 같은 것(세션 행, 주 이슈 판정, 이슈 이름, 센 세션, 대화 기록 목록)은 `usagecalc.Shared` 한 벌을 그 분의 기간들이 나눠 쓴다(`_SHARED`). ② 칸은 사용량 DB 에서만 나오므로 그 파일의 지문(본 파일과 WAL 의 크기·고친 때, `_stamp`)이 바뀔 때까지 쥔다(`_CELLS`). `scanned_at` 은 셈이 끝나야 바뀌어 도는 중에 묵은 칸을 내므로 열쇠로 쓰지 않는다.
- **이슈 거르개(`iid`)** 는 이슈 장부의 세션 sid 만 SQL 로 읽고(`usagecalc.cells(sids=)`) 그중 주 이슈가 그 이슈인 세션만 남긴다 — 두 이슈에 걸린 세션이 두 번 세이지 않고, 합이 전체 기간 목록의 그 이슈 줄과 같다. 처음부터의 합은 `window(now, None)` 의 시작 `EVER`.
- **계정 몫(`Book.accounts`)**: 스냅숏은 `acctroom.rows` 가 낡음 없음 판정을 하므로 낡았는지는 파일의 `ts` 를 따로 읽어 `{"stale": 분}` 으로 가른다. 시간 칸은 전환 기록(`acctroom.switches`)에서 더 오래(30분 넘게) 쥔 계정에 주고, 마지막 전환 뒤는 지금 시각 칸 끝까지 쥔 것으로 본다. 기록이 없으면 스냅숏의 「활성 계정, 바꾼 때」 하나로 시작하고 그 앞 칸은 누구 몫인지 모른다(`blind`). 스냅숏 뒤 풀린 창(`passed`)과 퍼센트·풀리는 때를 모르는 계정은 줄은 서고 값은 모름이다. 한도 어림은 창이 열린 지 6시간·5% 이상·100% 밑일 때만이다.
- **모으는 도중에도 읽는다** — 읽기 전용 연결이고 `usage.db` 가 WAL 이라 쓰기 트랜잭션과 부딪히지 않는다. 도는 중 표시(`scan_state()["running"]`)는 잠금 파일을 읽기로 열어 공유 잠금을 시도하고 파일을 만들지 않는다.
- 기준값(`LOSSY` 10%, `SIMILAR` 3%, `WORTH` 2%, `MANY` 10회차, `QUIET_HOURS` 3)은 설정이 아니라 코드 상수다.

## `usage_page.py`

토큰 사용량 화면 `/usage`(이슈 #20436 판 3)다. 화면의 뜻·주소 값·모르는 값의 글·들어오는 길은 [`console-screens.md`](console-screens.md) 「`/usage` 토큰 사용량」이 정본이고 여기는 코드 쪽 노하우만 둔다.

- 시안 코드(`specs/2026-12-15-usage-screen-20436-mockups/v2/src/render.py`)를 그대로 옮기면 깨지는 곳이 있어 다시 짰다 — 이슈가 하나도 없는 기간(`uses[0]`·`sh[0]`), 날짜 꼴이 아닌 `pick`(`fromisoformat` 예외), 앞 기간이 단가 모르는 모델뿐일 때의 「비슷하다」, 계정의 `pct`·`reset` 이 None 이거나 이미 풀린 창.
- 금액 글은 `money(uc.Sum)` 한 곳에서 지어 단가 모름·이상·모름이 빠지지 않는다. 아는 몫만 필요한 비율과 막대 길이는 `known()`.
- 계정 주간 한도는 같은 `body` 를 두 번 짓는다 — 넓은 카드(`section`, 제 `h2`)와 폰 접이(`details.us-fold`). 폭에 따라 CSS 가 한쪽을 숨기니 두 쪽 모두 제목 차례가 맞아야 한다: 접이엔 카드 제목이 없어 숨은 `h2`(`us-vh`)를 먼저 둔다(하네스 a11y 390 이 찾았다).
- 이슈 줄만 `<li id="i<번호>">` 를 지닌다. 상세의 뒤로가 `#i<번호>` 로 돌아오는 자리이고, 줄이 아닌 링크(계정 카드·머리 문장·「줄일 곳」 칩)에서 간 상세는 맨 위로 돌아온다.
- CSS 는 `.us` 뿌리 아래 `us-` 이름만 쓴다. 셸의 `row`·`btn`·`chip`·`card` 와 부딪히는 이름을 새로 지어 쓰지 않는다. 단추는 `btn sm`·`btn sm ghost` 만(큰 `btn` 은 개수 그물에 걸린다). 상세의 되돌아가기(`.us-back.us-row`)는 줄 꼴을 빌리므로 폭을 글 폭으로 잡아 `.us` 보다 넓어지지 않게 한다.
- 시험은 `tests/test_usage_page.py`(가짜 DB, 루트 conftest 와 함께), 라이브는 `tests/live/usage-page-20436.mjs`(`usage_page_copy.py` 사본 콘솔).

## `usageshare.py`

토큰 사용량 팀 칸(이슈 #20436 판 4, 설계서 `specs/2026-12-15-usage-screen-20436-design.md` 6절)의 콘솔 쪽이다. 서버 쪽은 `server/usage_srv.py` 이고 화면은 `usage_page.py` 의 「팀」 탭이다. 화면의 뜻은 [`console-screens.md`](console-screens.md) 「`/usage` 토큰 사용량」의 팀 탭 절이 정본이고 여기는 코드 쪽 노하우만 둔다.

- **보내는 몫은 접기(`fold`)가 정한다.** 칸(`usagecalc` 의 시간 칸)을 날짜·모델·주/하위·저장소·이슈·계정 구별값으로 접는다. 저장소는 팀 레포 키만 남기고 나머지는 빈 글(개인 저장소) 하나로 묶으며, 이슈 번호는 팀 번호대(`teamrange`)일 때만 싣는다. 모델 이름이 서버 꼴(`MODEL_RE`)에 안 맞으면 `unknown` 한 칸에 합친다. 단가를 모르는 칸이 섞이면 그 행의 금액은 0 이 아니라 None(서버 `usd` NULL)이다. 못 센 회차는 날짜·저장소·이슈마다 `lost` 수로만 간다.
- **계정 구별값(`acct_hash`)은 계정 이름의 해시(16자)다.** 같은 계정이 여러 칸·여러 날에 걸쳐 쓰인 것을 맞추는 데만 쓰고, 이름을 감추는 장치로 쓰지 않는다 — 이름을 아는 사람은 해시를 계산해 맞춰 볼 수 있다. 계정 이름 자체와 메일은 올리지 않는다.
- **금지 칸 이름 막이.** `FORBIDDEN` 이 든 이름(`title`·`prompt`·`path`·`sid`·`mail`·`login` 등)이 행에 생기면 `_guard` 가 보내기 전에 던진다. 서버가 막는 것에 더해 콘솔이 만들지 않는다는 쪽을 한 번 더 지키는 막이이고, 시험(`tests/test_usageshare.py`)이 `ROW_KEYS`·`MAX_ROWS`·`MODEL_RE`·`SLACK_DAYS` 가 서버와 같은지 맞대 본다 — 콘솔은 서버 모듈을 import 하지 않아(`tests/test_server_boundary.py`) 상수가 복사다.
- **보내기는 배치 한 줄만 한다.** `batch.RUNNERS["usage_share"]` → `run_batch`. 그 날짜만의 거절(행 상한 초과·400)이면 그날만 빼고 남은 날짜를 이어 보낸다. 닿지 않음·토큰·끝점 없음·판 실패(`STOP_CODES` — 0·401·404·426)는 남은 날짜도 같으니 거기서 멈추고 남은 날 수를 적는다 — 요청마다 15초(`teamapi.TIMEOUT`)를 기다리면 배치 한 번이 날짜 수만큼 선다. 다음 보내기가 31일을 통째 다시 보내므로 멈춘 몫은 그때 채워진다. 못 보낸 날은 한 줄에 까닭과 함께 적는다. 닫힘 까닭(`closed_reason`)은 `[team] url` 이 비었거나 사본 콘솔(`teamapi.is_copy`)일 때다. 시각은 `batch.timer` 의 10분 격자와 매시 :50 사용량 모으기가 끝난 뒤를 따져 09:00·13:00·19:00 이다.
- **받기는 60초(`CACHE_S`) 캐시**이고 성공한 답만 담는다. 기다림은 `FETCH_TIMEOUT`(5초)라 서버가 느려도 화면이 오래 서지 않는다. 세대 머리는 싣지 않는다 — 사용량은 이슈 동기화와 따로다. 보내기·지우기 뒤에는 캐시를 비운다.
- **`summarize` 가 서버 본문을 `Team` 으로 접는다.** 저장소·팀 이슈(`TOP_ISSUES` 10줄)·모델(`usageprice.family`) 순위는 금액 큰 순이고, 사람은 이름순이다(등수를 두지 않는다). 사람이 이번 기간에 올린 행이 없으면 `now` 가 None 이라 「안 보냄」이지 0달러가 아니다. 서버가 준 첫 날·끝 날로 기간을 다 덮었는지 재고(`_covered`, 끝 날이 until − `SLACK_DAYS` 이후면 끝을 덮었다 — 아침 첫 보내기 전엔 어제가 끝이다), 못 덮었으면 그 사람 금액이 「이상」이고 `covered` 가 보낸 날 수다. 그런 사람이 있으면(합계만이면 서버의 `partial`) 팀 합계도 「이상」이다. 그 칸이 없는 옛 서버의 답은 덮었는지 모르는 채로 두고 「이상」을 지어내지 않는다.
- 시험은 `tests/test_usageshare.py`·`tests/test_usageshare_server.py`, 라이브는 `tests/live/usage-team-20436.mjs`(`usage_team_copy.py` 사본 콘솔과 하위 프로세스 팀 서버).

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

## `retention_clean.py`

보관 현황의 「지울 것 보기」·「다시 재기」·지우기(이슈 #20485 6-2)가 쓰는 파일과 자식 유닛이다. 화면(`retention_clean_page`)은
이 모듈의 파일을 읽기만 하고, 쓰는 것은 콘솔의 `ops` 두 동작과 두 자식뿐이다. 명령 경로는
[`console-paths.md`](console-paths.md) 「명령 경로」의 soft·hard 줄에 있다.

- **목록 파일** `<보관 기록 디렉터리>/clean/<목록 id>.json`. id 는 `<자리 키>-<YYYYMMDD-HHMMSS>-<16진 4자>`(`LIST_ID_RE`)이고 칸은
  `id`·`key`·`label`·`path`·`status`·`started_at`·`ready_at`·`progress`·`plan`·`next_at`·`job_name`·`err`·`record_no`·`clean_verb`·`clean_to`·
  `clean_hand` 다.
  `status` 는 `planning`→`ready`→`used`, 또는 `failed`. 화면 상태는 `list_view` 가 읽을 때 센다 — `ready_at` 에서 10분이 지나면
  `expired`, `planning` 인 채 재기 상한(5분)+1분이 지나면 `failed` 다. 그래서 GET 은 `systemctl` 을 부르지 않는다. 같은 폴더 임시
  파일 + `os.replace` 로 바꿔 쓰고, 하루 지난 목록 파일은 새 재기 자식이 지운다(그 폴더 밖은 안 건드린다).
- **지우기와 옮기기**(이슈 #20588). 자리의 `clean_verb`·`clean_to` 를 목록 파일과 기록 시작 줄에 옮겨 적고, 화면은 그 줄만 읽는다 — 자리가
  바뀌거나 사라져도 옛 기록의 말이 그대로다. 두 칸이 없는 옛 줄은 「지우기」다. 글은 `wording(줄)` 이 낸 함수를 거친다: 코드에는 지우는
  글을 적고 옮기는 줄이면 「지우다」의 활용꼴만 「옮기다」로 바뀐다(밖에서 온 글과 HDD 사본을 「지운다」는 글은 넣지 않는다). 되찾을 수 있는
  날은 `move_of` 가 시작 날짜 + `days`·`min_days` 로 세고, `clean_to` 가 깨졌으면 None 이라 화면이 그 글만 뺀다. 옮긴 폴더의 경로는
  실행기가 `on_item(key, "removed", "<묶음>/data", bytes)` 의 셋째 값으로 넘긴다.
- **손 자리**(이슈 #20846, `clean_hand`). 정리 잡이 켜졌는지(`job_on`)도 다음 때도 보지 않는다(`next_at` None, `job_name` 빈 글). 빈
  `skip` 은 `selected` 가 「모두 뺌」으로 읽고 모두 고른 것은 `SKIP_NONE`(`none`)으로만 온다. `needs` 가 안 채워진 고르기는 `_skip_why` 가
  막는다(`precheck_apply` 와 `_start` 둘 다 지난다). `clean_hand` 와 항목의 `parts` 는 시작 줄에 옮겨 적는다. 화면의 규칙은
  [`console-screens.md`](console-screens.md) 「사람이 고를 때만 지우는 자리」.
- **100줄 자르기는 한 곳.** 실행기는 지울 것을 큰 순으로 다 내고, `run_plan` 이 `CLEAN_LIST_MAX` 줄로 잘라 나머지를 `over` 에 더한다.
- **기록 파일** `<보관 기록 디렉터리>/clean.jsonl`, 덧붙이기만 하고 5MB 를 넘으면 `.1` 한 벌로 민다(그보다 옛 기록은 사라진다 —
  화면은 404 「오래돼 밀려났다」). 지우기 한 번이 시작 줄(`items`·`skipped`·`before`·`mount`·`apply_unit` 등)·항목 줄들·끝 줄
  (`busy`·`blocked`·`after`·`sec`·`counts`)이다. 번호는 `op_apply` 가 `clean.jsonl.lock` 을 쥔 채 두 벌의 마지막 번호 + 1 로 잡고, 같은
  잠금 안에서 목록을 `used` 로 바꾼다 — 두 탭이 같은 목록으로 눌러도 기록은 하나이고 뒤 것은 그 기록으로 간다. 화면은 끝 줄의
  `counts` 하나에서 센다. 끝 줄이 없으면 `unit_alive` 로 `running`·`cut` 을 가르고(시작이 하루 넘게 지난 것은 묻지 않고 `cut` —
  보관 현황 GET 이 옛 기록마다 `systemctl` 을 부르지 않게), `cut` 의 항목 줄 없는 몫은 「결과 모름」이다. 유닛을 못 띄우면(`SPAWN` 이
  던져도) 재기는 목록 `failed`·`err`, 지우기는 끝 줄 `blocked` 「지우기 유닛을 못 띄웠다」다.
  실행기가 던지면 끝 줄을 쓰지 않는다 — 몇 개를 지운 뒤일 수 있어 「아무것도 안 지움」 띠로 보이면 안 된다.
- **자식 유닛** 재기 `watchdog-retention-plan-<키>`, 지우기 `watchdog-retention-clean-<번호>`(`config.unit_name` 접미). `retention.run_batch`
  처방대로 `systemd-run --user --collect`·`Nice=10`·`IOSchedulingClass=idle` 이고 출력은 `clean.log` 에 붙는다. 자식에게는
  `FORWARD_ENV` 의 이름만 물려준다 — 사본 콘솔의 보관 기록 디렉터리·임시 폴더 뿌리·잠금 경로가 운영 값으로 새지 않게. 같은 자리의
  재기 유닛이 돌고 있으면 새로 띄우지 않고 그 자리의 가장 최근 `planning` 목록으로 보낸다.
- **실행 전 검사**(`precheck_apply`)는 목록(없음·이미 씀·10분 지남·재는 중·멈춤) → 자리(대장 없음·비우기 없음·정리 잡 꺼짐) →
  잠금(잡았다 바로 놓아 본다) → 기록 파일 쓰기 → 뺀 줄 번호 차례다. 글의 앞머리는 확인 화면 띠가 그대로 보이므로 바꾸면 화면 시험도 고친다.
- **안전 상수**(`CLEAN_LIST_TTL_SEC`·`CLEAN_LIST_MAX`·`PLAN_BUDGET_SEC`·`PLAN_GRACE_SEC`·`CLEAN_POLL_SEC`·`LOG_MAX_BYTES`·
  `LIST_KEEP_SEC`)는 코드 상수다. 설정 항목으로 빼지 않는다.
- **시험**은 진짜 유닛을 띄우지 않는다. 루트 conftest 의 `_isolate_retention` 이 `SPAWN` 과 `unit_alive` 를 대역으로 덮고,
  `_systemd_run` 은 pytest 안이면 `wdhome.LiveStateInTest` 를 던진다.

## `retention_clean_page.py`

보관 현황 비우기(이슈 #20485 6-2)의 목록·확인·기록 화면이다. `retention_clean` 이 쓴 목록·기록 파일을 읽어 그리고, 재기·지우기는
폼이 `POST /op`(`retention-plan`·`retention-clean`)로 보낸다. 주소 둘은 `console.CORE_SUBTREES` 의 `/retention/` 이 덮는다.

- **목록 화면**은 지울 것을 접지 않고 모두 줄(`tr.rc-row`, `data-i` 줄 번호·`data-bytes`)로 세우고 줄마다 켠 칸을 둔다. 요약 띠(개수·크기,
  디스크 전후 예상, 「기다리면」, 목록 때와 「다시 재기」)가 표 위에 서고, 「지우기 확인으로」는 마지막 줄 뒤의 GET 폼(`/confirm`) 하나다 —
  화면의 유일한 채운 단추이고(`tests/test_button_ratchet.py`), 위험 단추는 이 화면에 없다. 10분이 지나면 그 단추가 `btn sm ghost`
  잠금으로 바뀐다. 정리 잡이 꺼졌으면 단추도 「다시 재기」도 없다.
- **확인 화면**(`confirm_page`)은 요약 넷(자리·디스크 전후·뺀 것·목록 때)과 「되돌릴 수 없다」(`report_problem`, 이 화면의 그 아이콘은
  이것 하나), 「목록으로」 뒤 위험 단추 하나다. 열 때도 실행 전 검사를 불러, 걸리면 띠(`history`·`block`)와 잠긴 위험 단추다. 지우기
  POST 가 검사에 걸리거나 잠금 안 다시 재기에서 돌아오면 `console.handle_op` 가 같은 화면을 409 로 다시 그린다 — 이미 쓴 목록이면 띠가
  그 기록으로 잇는다.
- **기록 화면**은 지우는 중이면 2초마다 다시 읽고(`ui.page(refresh=CLEAN_POLL_SEC)`), 끝나면 머리·디스크 전후(지운 뒤 잰 값)·셈 줄
  「본 목록 N개 = 지움 a + …」(0 인 항은 뺀다)·표(남김·못 지움·결과 모름이 맨 위)다. 중간에 멈춤·돌아옴(`busy`·`blocked`)은 맨 위 띠와
  「다시 재기」다. 유닛을 못 띄운 기록은 끝 줄 `blocked` 라 「결과 모름」이 아니라 「아무것도 지우지 않았다」로 선다.
- **옮기는 자리**(이슈 #20588)의 확인 화면은 「되돌릴 수 없다」 대신 `.rc-keep` 알림(되찾을 수 있는 날, 그 뒤 삭제, 워크트리)과 「옮길 곳」
  (받는 디스크의 전후 — 이 자리와 같은 마운트로 읽히면 뺀다), 채운 강조색 단추다. 기록 화면은 옮긴 것이 1개 이상이면 표 위에 되찾기 알림이
  서고(지키는 날·두는 날이 지나면 글이 바뀐다), 결과 칸 둘째 줄(`.rc-dest`)이 옮긴 곳이다. 지우는 자리의 글이 안 바뀌었는지는
  `tests/fixtures/retention_clean_delete_copy.txt` 와 견준다.
- **폰**에서는 본문 「다시 재기」를 감추고 떠 있는 메뉴 「이 화면」 칸(`ACTS`)이 누른다. 「지우기 확인으로」와 위험 단추는 흐름 안에 둔다
  (목록을 다 보기 전에 누르지 않게 — 결정 20485.14). 표는 900px 이하에서 카드로 접힌다.
- **스크립트**(`web/retention_clean.js`)는 칸을 바꾸면 요약·제목·단추의 수와 디스크 뒤 글, 숨은 `skip` 을 고친다. 크기·사용률·디스크 글의
  꼴은 `retention.fmt_bytes`·`disk_after`·`disk_text` 를 그대로 옮겼으니 그쪽을 바꾸면 같이 바꾼다. 스크립트가 없으면 칸이 모두 켠 채로 간다.
  손 자리(`[data-rc-hand]`)는 거꾸로라 스크립트가 없으면 아무것도 안 골라진 채 단추가 잠긴다.

## `settle.py`·`settleflip.py`·`settled_page.py`

묻지 않고 정하기(이슈 #20794)의 세 모듈이다. 세션은 되돌릴 수 있는 물음에 종류만 달고, 정할지 물을지는 서버가 고른다. 사람은 저녁에
모아 보고 틀린 것만 뒤집는다. 설계 정본은 `specs/2026-12-29-settle-20794-design.md` 다.

- **`settle.py`** 는 종류(`KINDS`: `fork`·`outside`·`launch`·`screen`·`method`), 정하는 판정(`why_ask` — 아무것도 쓰지 않고 물어야 할 까닭
  한 줄이나 빈 글을 준다), 기록(`record`·`note_answer`·`mark_seen`), 두 비율(`rates_all`, 최근 30일), 브레이크(`brake`)를 든다. 끈 종류,
  승인·비밀값 카드, 권하는 보기가 없는 물음, 제목의 합격선·원칙·규칙·예외, 승인을 받는 꼴의 물음(제목의 「승인」, 승인하거나 고칠 곳을
  적는 보기), 다른 종류로 올린 판 밖 등록 물음, 남에게 나가거나 되돌리기 어려운 일(`_OUT_ACTS`), 위험 낱말·위험 태그, 부른 세션이 그 이슈에 묶여 돌고 있지
  않은 때, 하루 상한(`DAY_CAP`·`ISSUE_CAP`, 안전 막이라 코드 상수)에 걸리면 묻는다. `outside`·`launch` 는 권하는 보기의 머리를
  `OPTION_FORMS` 의 정해 둔 꼴로만 읽고 위임 처분(`dispose.on`)이 꺼져 있으면 묻는다. `outside` 의 「등록만」·「기록만」은 남기기만 해 언제든 되돌리므로 위험 낱말·위험 태그가 있어도 정한다(`why_ask`). 승인 카드의 갈림길 접기(`foldable`·`approvals`)도
  여기다. 표 `settled`(결정 번호, 묶음 속 물음 순번, 이슈, 종류, 권한 보기, 정했나 물었나, 고른 보기, 본 시각, 뒤집은 결정, 만든 이슈)는
  이 PC 에만 있고 팀 서버로 안 간다.
- **`settleflip.py`** 는 뒤집기의 몸이다. 원래 결정은 두고 「[뒤집음] 제목」 결정을 새로 만들어 사람 답으로 닫은 뒤, 산 세션, 다음 회차,
  후속 이슈(원래 이슈가 닫힘), 이미 생긴 이슈 가운데 받을 곳에 전한다. 이슈마다의 `lock` 과 만든 이슈마다의 파일 잠금 `hold` 를 이
  차례로만 쥔다. 다시 열기(「다시 묻게 하기」)는 `reopened` 가 뒤집은 것으로 적는다. 전하는 중에 콘솔이 내려가 `going` 으로 남은 줄은 콘솔이 뜰 때
  `recover` 가 `failed` 로 돌려 「다시 보내기」가 선다(콘솔 프로세스만, 도는 뒤집기는 결정마다의 잠금을 보고 건너뛴다). 생긴 이슈는
  `made_issue` 나 위임 처분의 처리 줄로 찾고, 팀으로 올라간 이슈면 옛 주소로도 찾는다(`_addrs`).
- **`settled_page.py`** 는 저녁 한 장의 목록과 판이다. 하루치는 전날 저녁 알림 뒤부터 그날 저녁 알림까지고(`window`), 묶음은 「시킨 말과
  다르게 한 것」, 「묻지 않고 정한 것」, 「판 밖 발견」, 「작은 갈림길」, 「답이 없어 제안대로 된 것」, 「어떻게 했는지 안 적힌 말」 여섯이다. 그리기는 아무것도 쓰지 않고, 본 것은 화면이
  `POST /decisions/seen` 으로 알린다. 뒤집기는 `POST /decisions/<id>/flip`, 정하기는 `POST /issues/<id>/settle`(`issues.handle_settle`)이다.
- 설정은 `/settings` 의 `settle.*`(종류마다 켬·끔, `settle.brake_pct`)이고 저녁 알림 시각은 배치 화면의 `dispose-digest` 가 정본이다.

## `said.py`

사람이 보낸 말마다 세션이 어떻게 받았는지를 남기는 길의 바닥이다(이슈 #20836). 설계 정본은 `specs/2026-12-30-said-20836-design.md` 다.

- **목록(`asks`)** 은 세션이 적지 않고 기록에서 뽑는다. 세션에 닿은 글, 글로 적은 결정 답, 다른 대화에서 옮긴 기록(`issue_log.src_mid`),
  종류 `said` 를 뒤집은 결정 넷이다. 턴이 끝날 때마다 도므로 이슈 번호의 색인으로만 읽는다. 질의를 고치면
  `tests/test_said.py::test_queries_use_indexes` 가 큰 표를 훑는지 본다.
- **세는 때**는 `setting` 의 `said.since` 부터다. `tracker._migrate` 가 처음 한 번 찍는다. 대화였던 이슈는 이슈로 바꾼 때부터 센다.
- **빼는 것**은 닿지 못한 글, 거둔 글(읽힌 뒤에 빼라고 하거나 바꾸거나 옮긴 것도), 다시 보낸 글의 옛 행, 보기만 고른 답, 동료의 답, 팀원
  요청에 내가 쓴 답(동료에게 한 말이다), 발사 기록 줄, 이 이슈가 직접 받은 말의 번호를 단 기록, 다시 뒤집어 물러난 뒤집기다.
- **처리 표 `said_mark`** 는 이 PC 에만 있다. 원문은 베끼지 않고 대화 번호로 가리킨다. 이슈나 결정의 번호가 바뀌면 `move`(팀으로 올리기,
  `teampromote.settle_moved` 가 부른다)와 `renumber`(서버가 번호를 매김, `teampush.renumber_decision`)가 `dec-<번호>` 까지 고친다. 글과 옮긴
  기록은 옛 번호에 남으므로 `asks` 가 `tracker.talk_ids` 로 함께 읽는다.
- **`settled.flip_did` 의 두 뜻**: 종류 `said` 의 줄에서 `mode='settled'` 면 사람이 뒤집은 결정이고, `mode='asked'` 면 세션이 고쳐 남겨 그 줄을
  이은 새 결정이다. `flip_did` 를 사람의 뒤집기로 읽는 코드는 `settle.replaced` 로 뒤의 것을 가른다. 물러난 줄은 뒤집거나 다시 열 수 없다.
- **뒤집은 결과(`result`)** 는 받은 세션이 뒤집은 결정(`dec-<번호>`)에 남긴 처리를 읽어 정한다. 원래 처리 줄은 고치지 않는다. 뒤집은 결정과 후속
  이슈의 본문, 산 세션에 넣는 글은 처음 시킨 말의 대화 번호를 든다(`first_word`·`origin`).
- **막는 자리**는 셋이다. 턴 끝(`unsaid`, 훅이 `GET /api/session/<id8>/said` 로 묻는다), 닫기(`close_gate`), 조수가 맡긴 말의 저절로 남기기
  (`entrusted`)다. 어느 세션이 어느 말을 맡나는 `_charge` 하나가 정한다. 규칙은 [`sessions.md`](sessions.md) 「사람 말의 처리」에 있다.
- **안 적힌 말**(`late`)은 처리가 없는 채 받은 세션이 끝났거나 12시간이 지난 말이다. 화면의 맨 아래 묶음과 저녁 알림이 부른다. 이슈를 다 뒤지지
  않게 `_unmarked` 가 시각 색인 셋(`idx_session_chat_created`·`idx_decision_typed`·`idx_log_src_mid`)으로 처리 줄이 없는 이슈만 고른 뒤 `bare` 를 부른다.
  동료가 맡은 이슈의 말은 처리를 남길 곳이 없어 뺀다. 등록부를 못 읽으면 세션이 끝났다고 하지 않는다.
- 설정은 `/settings` 의 `said.gate` 다. 끄면 `asks` 가 빈 목록을 준다. 꺼져 있던 것이 켜지면 `gate_write` 가 `said.since` 를 그때로 다시 찍는다. 이
  칸의 값을 바꿀 수 있는 쓰기(`defaults.put`·`follow_team`, 팀 값 사본을 고치고 지우는 `teamset`·`teamsync._set_many`)는 `defaults.said_since`
  로 감싼다.

## `scopeout.py`

`issue-ask` 의 합격선 결정(제목에 「합격선」)과 `issue-scope --out` 을 올릴 때, 「밖」 구절의 낱말을 열린 이슈의 제목과 맞춘다(이슈 #20836, 설계 9절). 낱말 둘 이상이 맞고 짧은 쪽의 절반
이상이면 세 건까지 「#n 이 이미 하는 일인가」로 422 거절한다. 세션은 번호를 글에 적거나 `--not-same <번호>` 로 지난다. 카드에 이미 적힌 번호, 자기 자신(팀으로 올리기 전후), 닫힌 이슈,
조수 이슈, 일반 대화는 안 본다. 낱말을 뽑는 규칙은 2주치 카드로 잰 것이라 바꾸면 다시 잰다.

## `talkdraft.py`

대화 글 칸에 쓰던 글과 첨부를 기기 사이에 잇는다(이슈 #20783). 화면에서 보이는 규칙은 [`console-screens.md`](console-screens.md) 「쓰던 글을
기기 사이에 잇기」, 설계는 `specs/2026-12-29-draft-sync-20783-design.md` 다.

- **저장 자리**는 DB 곁의 `talk-draft/<이슈>/` 다(`~/.watchdog/talk-draft`, 폴더 700, 파일 600). `state.json` 이 글과 판 번호, `f/d…` 가 첨부,
  `f/d….s` 가 줄인 사본(긴 변 1024px)이다. DB, 이슈 기록, 백업에 안 들어가고 관제소를 옮길 때도 안 나른다(`homefiles` 의 `console` 쪽).
  잃어도 기기에 있는 것이 다시 올라온다. 팀으로 올려 번호가 바뀌면 `follow` 가 옮긴다.
- **길**은 `GET`·`POST /issues/<id>/talk/draft`, `POST …/draft/file`, `GET …/draft/file/<d…>`, `POST …/draft/move`(닫힌 임시 조수의 글을
  조수로)다. 쓰기는 화면이 본 판(`rev`)이 지금 판과 다르면 409 와 지금 상태를 돌려준다. 못 올린 첨부의 소식(`up`)만 다르면 판을 안 견준다.
- **보내기**는 `sending` 하나를 지난다. 행이 섰을 때만 비우고, 나간 열쇠 줄(`spent`)에는 글 대신 지문을 적는다. 누른 뒤에 친 글과 누를 때 못 본
  다른 화면의 글은 남긴다.
- **보관 기한**: 손 안 댄 초안 14일, 보낸 첨부 1일, 초안에 안 든 첨부 1시간, 「올리는 중」 외의 못 올린 소식 1일, 빈 상태 파일 90일. 쓰기 길
  끝에서 10분에 한 번 훑는다(`tidy`).
- **크기 한도**: 글 20만 자, 첨부 20개, 첨부 하나는 `talk.sync_mb` MB(공장값 30, 0 이면 안 받는다), 초안 자리 전체 2GB(넘으면 `full`), 쓰기
  요청 4MB(`console.TALK_DRAFT_MAX_POST_BYTES`). 나간 열쇠 줄은 100개, 소식 줄은 8개까지 든다. 모두 코드 상수이고 설정은 `talk.sync` 와
  `talk.sync_mb` 둘이다.
- **기다리기**: 바뀔 때까지 잠드는 요청은 20초, 자리 16개다. `rev_of` 는 메모리의 수 하나를 본다. 상태를 지금 못 읽으면 `SAME` 을 돌려줘
  「새것 없음」이 되고, 그때 쓰기와 읽기는 500 이다.
- 시험은 `tests/test_talkdraft.py`, 길은 `tests/test_talk_routes.py`·`tests/test_sessionchat_routes.py`.

## `web/draftsync.js`

`talkview` 페이지가 `sessionchat.js` 앞에 인라인으로 싣고, 대화 면 뿌리의 `data-sync` 가 1 일 때만 `sessionchat.js` 의 `syncBind` 가
`WDDraft.bind` 를 부른다(이슈 #20783).

- **순수 규칙**(`pure`: `merge`, `files`, `caret`, `joinAlt` 등)은 DOM 을 모르고 `tests/test_draftsync_js.py` 가 잰다. 서버의 `_shed` 는 화면의
  `prune` 과, `_join` 은 `sessionchat.js` 의 `draftJoin` 과 같게 둔다.
- **올리는 때**: 손이 0.7초 멎거나 고친 지 2초, 가려지거나 떠날 때(`keepalive`, 64KB 아래만). 바뀐 것이 없으면 안 보낸다. 실패하면 5, 10, 20,
  30초를 두고 다시 한다.
- **저장소**: `talk:draft:<이슈>` 에 맞춘 판 `r`, 맞춘 꼴 `g`, 열쇠 `k`, 친 때 `e`, 아직 관제소에 없는 진 글 `a` 를 함께 적는다(`S.mark`).
  `talk:dev` 는 이 기기의 번호다.
- 라이브 하네스는 `tests/live/draft-sync.mjs`.

## `phoneanswer.py`

폰의 결정 알림에 선 단추를 누르면 앱을 열지 않고 답이 가는 길이다(이슈 #20790). 폰이 누른 답은 바로 저장하지 않고 `decisions.BULK_GRACE_SECONDS`
(10초) 동안 `app_answer` 에 들고 있다가, 그 사이 되돌리지 않으면 결정에 저장한다.

- **단추를 달 결정**은 `why_not` 하나가 가른다. 알림을 지을 때(`apppush.compose` → `ask`)와 폰의 답을 받을 때 같은 것을 부른다. 열려 있고 숫자
  기본값이 있는 결정 가운데 승인·비밀값·묶음·팀으로 올리기 카드, 팀원 요청, 남의 팀 이슈, 위험 낱말·태그, 보기가 둘에서 넷이 아니거나 머리글이 겹치는
  것, 제목이 물음 가운데서 잘린 것은 뺀다. 애매하면 달지 않는다. 까닭 글에는 결정의 제목이나 보기를 싣지 않는다.
- **지문**(`mark`)은 제목과 보기 원문의 해시다. 다시 열리며 바뀐 결정에 옛 알림의 번호가 들어가지 않는다.
- **행의 상태**는 `hold` → `give`(넘기는 중) → `done` 이고, 되돌리거나 그 폰을 끊으면(`drop`) `undone`, 못 넣으면 `lost` 다. 결정 하나에 `hold`·`give` 는 한 행이다(유일 색인).
  `hold` 를 `give` 로 잡는 한 문장이 되돌리기와 겨루고, 결정에 쓰는 문장(`only_open`)이 다른 화면의 답과 겨룬다. 같은 보기로 이미 답해졌으면 누가
  답했든 `done` 이고, 다른 답이 있거나 닫혔거나 한 시간 넘게 묵었으면 `lost` 로 닫고 폰에 알린다.
- **넘기기**(`flush`)를 부르는 것은 둘이다. 콘솔 안 타이머(`arm`, 콘솔이 다시 뜨면 `boot` 가 남은 것을 다시 건다)와 대기 일 `app_answer`(`run_job`,
  15초 고리)다. `give` 로 남은 행은 넘기다 멈춘 것이라 다시 넘기되, 저장한 흔적(기록 줄의 출처 `폰 알림 답 <결정 번호>`)이 있으면 표시만 한다.
- **기본값 확정**(`batch`)은 `waiting` 이 참인 결정을 건너뛴다. 재는 것과 확정을 쓰는 것이 한 쓰기 트랜잭션이라 그 사이에 폰의 답이 끼지 못한다.
- **번호가 바뀌면** `move` 가 든 행을 새 번호로 옮긴다. 팀 서버 번호를 받을 때(`teampush.renumber_decision`)와 이슈가 팀으로 올라갈 때
  (`teampromote._move_launch`)다. 두 번호에 든 누름이 다 살아 있으면 먼저 누른 쪽이 새 번호를 갖고 뒤의 것은 옛 번호에 남는다 — 옛 번호는
  `live_row` 가 대응표로 잇고, 넘길 때 `done` 이나 `lost` 로 갈린다. 결정 번호를 적는 칸을 더하면 여기도 고친다.
- **시계의 단추**(이슈 #20793)는 시계 앱 없이 폰 알림에 함께 달린다. 설정 `app.answer_watch` 가 켜져 있으면 `ask` 에 `w: 1` 이 실리고, 앱은 그때만
  시계에만 보이는 단추(안드로이드 `WearableExtender`)를 보기마다 단다. 누름은 폰의 앱이 받아 같은 끝으로 보내므로 관제소는 폰의 답과 가리지 않는다.
  시계 쪽 누름은 폰의 잠금을 보지 않는다. 폰에서 누르는 단추는 그대로 잠금을 본다.
  시계에서 누른 뒤의 「답을 보냈다」와 되돌려 다시 선 결정 알림은 진동하는 갈래 `<관제소>.wrist` 에 선다 — 폰의 것(`<관제소>.sent`)처럼 조용하면 시계에서는 아무도 못 본다(갤럭시 워치6 실물). 그리고 누른 결정 알림의 자리(`wd.dec.<이슈>`)에서 고쳐 선다 — 딴 표지로 세우면 시계는 누른 화면을 닫고 새것을 작은 종으로만 띄워 되돌리기가 안 보인다.
- **세션이 하지 말 것.** 폰의 답은 사람 답으로 읽힌다(`launch_answer.by_person` 이 그 출처로 가른다). `app_answer` 에 행을 손으로 넣거나 `hold` 를
  세션에서 불러 답을 만들지 않는다. 제목·보기·답 글은 stderr 에 싣지 않는다 — 예외는 종류만 남긴다.
