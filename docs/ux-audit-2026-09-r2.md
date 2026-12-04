# 관제소 UI/UX 감사 표 2회차 — 2026-09-18 (이슈 #695)

> **구현됨 13건(A~L `97e23888f` · M `ef8387b2e`) · 변경 후 스윕 완료(2026-09-18, 3차)** — 그물 5(B·C·D·E·F)는 원복 뮤테이션 5/5 빨강, M 의 base 검증은 뮤테이션 1/1 빨강, `bin/claude-test` 5588 초록. 전후 대조·합성·눈 확인은 아래 「변경 후 스윕」 절. 1회차 `ux-audit-2026-09.md` 계약 그대로.

- 스윕 범위: 현재 `ui.SUBNAV` 22 + 홈 `/` + 드로어 전용 `/dev`·`/search` = 24 화면 + 대표 상세 2(`/issues/695`·`/issues/240`) = **27 화면 × 폰 390×844 · 데스크톱 1280×900 = 캡처 54/54**(라이브 8097 배포 사본, 2026-09-18 19:37 KST, main `56ae0e641` 시점 — 배포 사본엔 커밋 표식이 없어 main 과 같다는 보장은 없다).
- 재는 법: `evidence/2026-09-18-ux-sweep-r2/sweep.mjs`(1회차 sweep.mjs 에서 화면 목록만 갱신, `SWEEP_OUT=before|after`) · `before/metrics.json`.
- 축: 1회차 5축 + **눈으로 보는 결함**(잘림·원문 노출·정렬·일관성). 54장 전부 사람이 봤다.
- **변경 후 스윕은 워크트리 콘솔을 여분 포트에 띄워 머지 큐 등록 *전에* 뜬다** — 8097 은 배포 사본이고 큐 등록 뒤 워크트리는 워커가 지운다. 절차(tests/live/README.md): `cp ~/.watchdog/tracker.db ~/.claude/jobs/<job>/tmp/r2.db; OPS_SVC_PORT=8199 WATCHDOG_TRACKER_DB=<사본> python3 console.py &` → `SWEEP_BASE=http://<관제소 주소>:8199 SWEEP_OUT=after node evidence/2026-09-18-ux-sweep-r2/sweep.mjs`(콘솔은 wg0 주소에 바인드한다 — 127.0.0.1 로는 안 닿는다, 실측). 머지 워커엔 deploy 호출이 없다 — 머지 뒤 `bin/deploy-console` 은 별도 행위다(리포트에 "반영됨"이라 쓰지 마라). **이 문장은 2026-09-21 이전 사실이다** — 이슈 #705 로 claude-home 머지는 `drain` 끝에 배포까지 간다(`docs/components.md` 의 `merge_worker.py` 절). 워크트리 콘솔을 여분 포트에 띄우는 절차 자체는 그대로 유효하다(배포가 8097 만 바꾼다).

## 감사 표

난이도 S/M, 영향 폰/PC/둘 다. 상태는 구현 뒤 갱신.

| # | 통증(실측) | 화면 | 축 | 개선안(코드 위치) | 난이도 | 영향 | 상태 |
|---|---|---|---|---|---|---|---|
| A | 결정 선택지 버튼 글이 말줄임 없이 잘린다 — 「2) 안 한다 — 다음 실제 배포에서 자연히 드러」(폰·PC 둘 다, `decisions-phone.png`·`decisions-desk.png`). 자유 입력 「선택지 밖 답」이 91px(`decisions.py:417`) | /decisions · 이슈 상세 결정 카드 | 폼 마찰 | 잘림의 원인은 CSS 가 아니라 `decisions.py` 의 `label[:24]` 슬라이스 — `_opt_label` 80자+말줄임으로, 버튼은 `.dopts .btn` 접기. 입력 91px 의 원인은 `.btns input[type=text]`(0,2,1)가 `.dfree input`(0,1,1 — 이미 있었다)을 이긴 것 — `.dfree input[type=text]` 로 같은 특이도에서 뒤에 선언 | S | 둘 다 | 구현됨 `97e23888f` |
| B | 알림 시각이 `09-18T19:20` 원문 ISO 슬라이스(`notifications.py:145` `r["at"][5:16]`) — #64 「원문 ISO 를 화면에 내지 않는다」 위반 | /notifications | 정보 위계 | `ui.ts(r["at"])` 로(`test_ui_time.py` 옆에 그물) | S | 둘 다 | 구현됨 `97e23888f` |
| C | 메일 시각이 헤더 원문 `Fri, 18 Sep 2026 09:28:49 +0900`(`assist.py:626` `m["date"]`) — 길고 시간대 섞임 | /assist | 정보 위계 | `email.utils.parsedate_to_datetime` → 로컬 → `ui.ts` (파싱 실패 시 원문 유지) | S | 둘 다 | 구현됨 `97e23888f` |
| D | 이슈 본문 번호 목록이 전부 `1.` — 빈 줄로 나뉜 항목을 `md_html`(`ai_sessions.py:585`)이 별개 `<ol>` 로 연다(실측: `"1. a\n\n2. b"` → `<ol><li>a</li></ol><ol><li>b</li></ol>`; CRLF 무관). 브라우저 폼으로 쓴 본문 다수가 영향권 | 이슈 상세(`issues_240-*.png`) | 정보 위계 | 빈 줄이 목록을 **안 닫게**(같은 종류 항목이 이어지면 한 목록, 문단이 오면 그때 닫음) + 1 아닌 번호는 `start=` — 재현 3건(`1. a\n\n2. b` · 문단 끼움 · ul→ol) 테스트 | S | 둘 다 | 구현됨 `97e23888f` |
| E | 프로젝트 목록 브리프 한 줄에 `**…**`·`` ` `` 마크다운 원문(`projects.py:114 _first_line`) | /projects | 정보 위계 | `projects._plain` — 굵게·코드·링크·선두 글머리 넷만 걷음(`_one_project_block` 의 발사 프롬프트 한 줄도 같이 평문이 된다) | S | 둘 다 | 구현됨 `97e23888f` |
| F | `a.btn` 글자에 밑줄 — 달력 「오늘·업무·개인·이슈·완료」·로드맵 ◀▶±⟲(`.btn{` `ui.py:338` 에 `text-decoration:none` 없음; `a.row`·`a.pill` 은 있다) | /calendar · /roadmap | 일관성 | `.btn{text-decoration:none}` + `test_css_hygiene.py` 그물 | S | 둘 다 | 구현됨 `97e23888f` |
| G | 폰 카드 머리 제목이 우측 버튼·배지에 밀려 잘림 — 이슈 상세 「#695 관제소 UI/…」(열림·다음으로·고정 3개), /decisions 「#694 master pus…」(132px), /merge 「EdgeSquare 지금 pu…」 | 이슈 상세 · /decisions · /merge | 정보 위계 | 폰(≤700px) `.card-head{flex-wrap:wrap}` + 제목 `flex:1 1 auto;min-width:55%` — 알약 하나짜리 머리는 한 줄 그대로, 셋 넘는 것만 둘째 줄. `flex:1 1 100%` 는 홈·최근·세션 카드까지 전부 두 줄로 만들어 안 씀 | S | 폰 | 구현됨 `97e23888f` |
| H | 간트 이름 칸 — 폰 101px(`a.nm` 40개 전부 말줄임), PC 210px(`plan.py:243`)인데 우측 여백 큼 | /plan | 정보 위계 | ≥1180px 300px · ≥1280px 340px(`plan.py`). 폰 「제외」 열 축소는 **안 함** — `.rowact` 64px = 44px 버튼 + 8px 간격(1회차 E3-19)이라 줄이면 그 결정을 되돌린다 | M | 둘 다 | 구현됨 `97e23888f` (PC 만) |
| I | 터치 타깃 잔여 — `a.row` 36~37px(/chat 35행·홈·/infra), 체크박스 13×13(/settings 5·/keys·상세 1) | /chat · /settings · /keys | 폰 오탭 | coarse 에 `a.row,.row:has(>a.row-main){min-height:44px}`(맨 `.row` 는 간트·`.rowform` 도 `.row` 라 제외 · `a.row-main` 에 44 를 주면 `.row` 위아래 8px 과 합쳐 60px) · `form input[type=checkbox]{width:20px;height:20px}`(공통 규칙 (0,1,2) 와 같은 특이도로 뒤에 선언) · **after 스윕 보정**: 행은 44 인데 앵커 `a.row-main` 은 37~39px 로 남아(행 여백 8px 을 못 덮음) 앵커에 `margin:-8px 0;padding:8px 0` + stretch 를 주어 행 전체를 덮게 함(폰 실측 변경 화면 55~96 · 회의록 60~123, 행 높이 불변) | S | 폰 | 구현됨 `97e23888f` · 앵커 보정은 3차 스윕 커밋 |
| J | 숫자 입력 「500」에 라벨·placeholder 없음(`db_page.py:217`) | /db | 폼 마찰 | `aria-label="행 상한"` + 앞에 짧은 라벨 | S | 둘 다 | 구현됨 `97e23888f` |
| K | 빈 카드 머리 띠 — /live 목록 카드 첫 줄(`livediff.py:1382`), /inbox 조각 카드 상단 선(`inbox.py:58`) | /live · /inbox | 일관성 | `.card>.rows:first-child` 첫 행 border-top 제거 + margin-top -8px(`:has(>.row:first-child)` — 첫 자식이 `.sect` 인 코드 찾기는 제 padding 유지) · 인박스는 맨 `.row` 를 `.rows` 관용구로 감쌈 | S | 둘 다 | 구현됨 `97e23888f` |
| L | 폰에 데스크톱 힌트 「＋－, Ctrl+휠로 확대」(`roadmap.py:321`) | /roadmap | 정보 위계 | `(pointer:coarse)` 에서 숨김 | S | 폰 | 구현됨 `97e23888f` |
| M | /code 는 브랜치 40행 벽 → 검색창 하나로 떨어져 IDE 형 진입이 안 됨(사용자 추가 요건 2026-09-18 19:52) | /code | 정보 위계 | 부품(변경 파일·트리·블롭·검색·/live 미커밋)은 다 있는데 잇는 진입점이 없음. 새 화면 `…/changes[?base=]`(`codeview.render_changes`) — 갈림점 대비 변경 파일을 디렉터리별로, 상태 알약·`+N −M`·파일/diff/이력 링크, 삭제는 diff 만, 워크트리가 하나 잡은 브랜치면 미커밋 카드(행은 /live 로), base 는 `_single_ref` 뒤에만 git · 세 화면 머리 카드에 「변경·트리·검색」 칩(`_nav_chips`) · 트리 행에 변경 알약·디렉터리 「변경 N」 배지(`_changed_set` 30초 캐시) · 랜딩은 워크트리 브랜치 먼저(「이 판·미커밋」 셈) + 5개 뒤는 접이, 브랜치 행과 ref 폼은 변경 화면으로 | M | 둘 다 | 구현됨 `ef8387b2e` · 행 본체 링크 `d6b3f3eb1` |

표에만 기록(데이터 의존·판 밖): /chat 「DM: users/1030…」 원문 ID(데이터), /inbox 「Fragment A」(시험 데이터), `metrics` 의 font<16 잔여 7건은 전부 체크박스(iOS 확대 무관), `/issues` 폰 body-small 133 은 행 안 제목 링크(1회차 E3-24 결정 — 행 단위로만 키운다).

## 스윕 매트릭스(눈 검토 결과, 27 화면)

발견 없음: /code /db(J 외) /recent /meetings /docs /batch /infra/claude /keys /dev /search /issues(목록) /infra 홈.

## 변경 후 스윕 (2026-09-18, 워크트리 콘솔 8199 · DB 사본)

세 번 돌렸다. 1차는 M 의 변경 화면에서 폰 44px 타깃이 0건이라는 것을 잡았고(행 안 「파일·diff·이력」 14px 링크뿐, small 291), 2차는 행 본체를 `a.row-main` 으로 바꾼 뒤에도 앵커가 39px 로 남는 것을 잡았다(행은 44 인데 앵커가 행 여백을 못 덮음). 3차가 최종이다 — `after/metrics.json` 과 `compare/` 는 3차 것이다. 스윕 화면은 29(기존 27 + M 의 `…/changes`·`…/tree/tools/watchdog`) × 2기기 = 58장.

증적 보관: `compare/` 21장(항목별로 변화가 보이는 기기만, JPEG 0.5 배 — 리포트 도구 상한 30장·6MB 안) + `after/` 는 새 화면 4장과 `metrics.json` 만. after 전체 58장(15MB)은 저장소에 안 넣었다(before 가 이미 14MB).

### 전후 대조 — `metrics_diff.py`

small = 44px 미만 타깃 수, smallFont = 16px 미만 글자, adjacent = 위험 버튼 인접, overX = 가로 넘침. before 는 배포 사본(8097, 2026-09-18 19:37) · after 는 워크트리 8199. **DB 가 다르다** — after 의 DB 사본은 약 1시간 뒤 것이라 이슈 상세(#695·#240)는 로그가 늘어 본문이 길어졌고 그 안의 인라인 링크(14px, 1회차 E3-24 로 안 키움)가 small 을 올렸다. 그 둘을 빼면 small 은 줄었다.

| 화면 | 기기 | small | smallFont | adjacent | overX | docHeight |
|---|---|---|---|---|---|---|
| / | desk | 59 → 60 ▲ | 0 → 0 | 2 → 2 | 0 → 0 | 1857 → 1857 |
| / | phone | 30 → 28 ▼ | 0 → 0 | 0 → 0 | 0 → 0 | 2984 → 3026 ▲ |
| /assist | desk | 78 → 78 | 1 → 1 | 2 → 2 | 0 → 0 | 2115 → 2115 |
| /assist | phone | 25 → 25 | 1 → 1 | 0 → 0 | 0 → 0 | 2658 → 2646 ▼ |
| /batch | desk | 83 → 83 | 0 → 0 | 2 → 2 | 0 → 0 | 2668 → 2668 |
| /batch | phone | 2 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 3615 → 3615 |
| /calendar | desk | 97 → 97 | 0 → 0 | 9 → 9 | 0 → 0 | 1163 → 1163 |
| /calendar | phone | 31 → 31 | 0 → 0 | 7 → 6 ▼ | 0 → 0 | 1250 → 1279 ▲ |
| /chat | desk | 68 → 68 | 0 → 0 | 2 → 2 | 0 → 0 | 947 → 947 |
| /chat | phone | 38 → 3 ▼ | 0 → 0 | 0 → 0 | 0 → 0 | 1567 → 1856 ▲ |
| /code | desk | 39 → 41 ▲ | 0 → 0 | 4 → 2 ▼ | 0 → 0 | 3254 → 1882 ▼ |
| /code | phone | 2 → 2 | 0 → 0 | 2 → 0 ▼ | 0 → 0 | 4067 → 2355 ▼ |
| /code/claude/main/tree/tools/watchdog | desk | — → 143 | — → 0 | — → 2 | — → 0 | — → 3825 |
| /code/claude/main/tree/tools/watchdog | phone | — → 6 | — → 0 | — → 0 | — → 0 | — → 4530 |
| /code/claude/worktree-i695-ux-r2/changes | desk | — → 360 | — → 0 | — → 2 | — → 0 | — → 7897 |
| /code/claude/worktree-i695-ux-r2/changes | phone | — → 161 | — → 0 | — → 0 | — → 0 | — → 9718 |
| /db | desk | 41 → 42 ▲ | 0 → 0 | 2 → 2 | 0 → 0 | 900 → 900 |
| /db | phone | 2 → 3 ▲ | 0 → 0 | 0 → 0 | 0 → 0 | 844 → 844 |
| /decisions | desk | 93 → 93 | 0 → 0 | 2 → 2 | 0 → 0 | 2668 → 2911 ▲ |
| /decisions | phone | 10 → 10 | 0 → 0 | 0 → 0 | 0 → 0 | 4547 → 5254 ▲ |
| /dev | desk | 46 → 46 | 0 → 0 | 2 → 2 | 0 → 0 | 909 → 909 |
| /dev | phone | 2 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 844 → 844 |
| /docs | desk | 30 → 30 | 0 → 0 | 2 → 2 | 0 → 0 | 900 → 900 |
| /docs | phone | 2 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 844 → 844 |
| /inbox | desk | 34 → 34 | 0 → 0 | 2 → 2 | 0 → 0 | 900 → 900 |
| /inbox | phone | 3 → 3 | 0 → 0 | 0 → 0 | 0 → 0 | 844 → 844 |
| /infra | desk | 63 → 63 | 0 → 0 | 2 → 2 | 0 → 0 | 1424 → 1426 ▲ |
| /infra | phone | 7 → 3 ▼ | 0 → 0 | 0 → 0 | 0 → 0 | 1582 → 1634 ▲ |
| /infra/claude | desk | 41 → 41 | 0 → 0 | 3 → 3 | 0 → 0 | 900 → 900 |
| /infra/claude | phone | 3 → 3 | 0 → 0 | 1 → 1 | 0 → 0 | 1704 → 1704 |
| /issues | desk | 207 → 207 | 0 → 0 | 5 → 5 | 0 → 0 | 4712 → 4712 |
| /issues | phone | 135 → 135 | 0 → 0 | 3 → 3 | 0 → 0 | 6582 → 6585 ▲ |
| /issues/240 | desk | 117 → 132 ▲ | 1 → 1 | 2 → 2 | 0 → 0 | 4521 → 4527 ▲ |
| /issues/240 | phone | 66 → 81 ▲ | 1 → 1 | 0 → 0 | 0 → 0 | 6175 → 6246 ▲ |
| /issues/695 | desk | 53 → 95 ▲ | 1 → 1 | 2 → 2 | 0 → 0 | 1830 → 3173 ▲ |
| /issues/695 | phone | 3 → 38 ▲ | 1 → 1 | 0 → 0 | 0 → 0 | 2030 → 3796 ▲ |
| /keys | desk | 36 → 36 | 1 → 1 | 2 → 2 | 0 → 0 | 2993 → 2993 |
| /keys | phone | 3 → 3 | 1 → 1 | 0 → 0 | 0 → 0 | 3021 → 3026 ▲ |
| /live | desk | 66 → 64 ▼ | 0 → 0 | 2 → 2 | 0 → 0 | 1526 → 1490 ▼ |
| /live | phone | 29 → 27 ▼ | 0 → 0 | 0 → 0 | 0 → 0 | 1793 → 1737 ▼ |
| /meetings | desk | 66 → 66 | 0 → 0 | 2 → 2 | 0 → 0 | 3332 → 3332 |
| /meetings | phone | 3 → 2 ▼ | 0 → 0 | 0 → 0 | 0 → 0 | 3914 → 3914 |
| /merge | desk | 79 → 79 | 0 → 0 | 2 → 2 | 0 → 0 | 2794 → 2794 |
| /merge | phone | 38 → 38 | 0 → 0 | 0 → 0 | 0 → 0 | 3821 → 4193 ▲ |
| /notifications | desk | 59 → 59 | 0 → 0 | 12 → 12 | 0 → 0 | 3441 → 3424 ▼ |
| /notifications | phone | 3 → 3 | 0 → 0 | 8 → 8 | 0 → 0 | 5533 → 5357 ▼ |
| /plan | desk | 166 → 166 | 0 → 0 | 3 → 3 | 0 → 0 | 2870 → 2870 |
| /plan | phone | 63 → 63 | 0 → 0 | 1 → 1 | 0 → 0 | 3287 → 3287 |
| /projects | desk | 40 → 40 | 0 → 0 | 2 → 2 | 0 → 0 | 1359 → 1359 |
| /projects | phone | 2 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 1466 → 1466 |
| /recent | desk | 93 → 93 | 0 → 0 | 2 → 2 | 0 → 0 | 2999 → 2999 |
| /recent | phone | 53 → 53 | 0 → 0 | 0 → 0 | 0 → 0 | 3844 → 3844 |
| /roadmap | desk | 60 → 60 | 0 → 0 | 3 → 3 | 0 → 0 | 2180 → 2180 |
| /roadmap | phone | 17 → 17 | 0 → 0 | 1 → 1 | 0 → 0 | 2206 → 2240 ▲ |
| /search | desk | 36 → 36 | 0 → 0 | 2 → 2 | 0 → 0 | 900 → 900 |
| /search | phone | 2 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 1016 → 1016 |
| /settings | desk | 55 → 55 | 5 → 5 | 2 → 2 | 0 → 0 | 2092 → 2092 |
| /settings | phone | 23 → 23 | 5 → 5 | 0 → 0 | 0 → 0 | 2168 → 2175 ▲ |

합계(양쪽에 있는 화면만): small 2502 → 2568 · smallFont 18 → 18 · adjacent 102 → 97 · overX 0 → 0

- **I 가 잡힌 자리**: `/chat` 폰 38→3(35행 36px 전부 해소), 홈 폰 30→28(`a.row` 37px 3건), `/infra` 폰 7→3, `/meetings` 폰 3→2(앵커 보정). `/settings`·`/keys` 폰의 체크박스는 13→20px 로 커졌지만 44 미만이라 small 셈은 그대로다(의도한 값 — 표 I 행).
- **M 새 화면**: `…/changes` 폰 small 161 은 전부 행의 곁 링크(diff·이력 14px, 행당 2개)와 base 라벨이다 — 행 본체(`a.row-main`)는 55~96px 로 잰다(Playwright 실측). 트리 폰 6.
- **/code 랜딩**: 높이 3254→1882(PC)·4067→2355(폰), 위험 인접 4→2·2→0 — 브랜치 벽이 접혔다.
- **docHeight 가 는 곳**: `/decisions`(A — 선택지 글이 잘리지 않고 다 나옴, 2668→2911·4547→5254), `/merge` 폰(G — 카드 제목이 한 줄 더 차지, 3821→4193), `/roadmap` 폰(F/L). 늘어난 것이 맞다.
- **smallFont 18→18, overX 0→0**: 변화 없음(이번 판 대상 아님).

### 눈 확인 (합성본 `compare/`)

- A/G `decisions-phone`: 「2) 안 한다 — 다음 실제 배포에서 자연히 드러난다」 전문 표시, 카드 제목 `#694 master push 첫 배포에서 tomcat 재기동 4스텝…` 이 버튼 위 한 줄 전체.
- B `notifications-desk`: `09-18T19:20` → 「36분 전 · 09-18 19:20」.
- H `plan-desk`: 간트 이름 칸이 넓어져 제목이 덜 잘린다.
- K `live-desk`: 목록 카드 첫 줄 빈 띠 제거.
- M `code-*`·`code_claude_worktree-i695-ux-r2_changes-*`·`code_claude_main_tree_tools_watchdog-*`: 워크트리 우선 랜딩·접이, 변경 목록(알약·+/−·행 본체 링크·곁 diff/이력), 트리 표식(`evidence/ 변경 56`·파일 「수정」 알약), 머리 카드 칩.
- C·D·E·F·J·L 은 단위 그물 + metrics 로만 확인했다(합성본은 있다).

### 미확인·남긴 것

- M 의 곁 링크(diff·이력)는 `.meta` 안 14px 이다 — `.row-detail a` 의 6px 안쪽 여백 처방을 안 받는다. 1회차 E3-24 와 같은 결로 두었고, 3차 스윕 뒤엔 화면 코드를 더 안 건드렸다(캡처와 코드가 같아야 한다).
- `/settings`·`/keys` 체크박스 20px 은 44 미만이다 — 행 전체를 라벨로 감싸는 것은 1회차 결정 밖.
- 8199 콘솔의 preview 보조 서버는 포트 충돌로 안 떴다(8097 이 잡고 있음) — `/code/…/preview/` 만 영향, 스윕 대상 아님.
