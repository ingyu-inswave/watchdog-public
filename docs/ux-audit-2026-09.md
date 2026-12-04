# 관제소 UI/UX 감사 표 — 2026-09 (이슈 #240 E2)

- 스윕 범위: `ui.SUBNAV` 19 화면 + 홈 `/` = **20 화면 × 폰 390×844 · 데스크톱 1280×900 = 캡처 40/40**(라이브 8097, 변경 전 코드 기준선, 2026-09-02 14:18 KST). 이 스윕은 **변경 전 기준선**이다 — 그 뒤 main 이 `/infra/claude` 를 SUBNAV 에 더해 지금은 20 화면(홈 포함 21)이고, 그 화면은 이 표에 없다. 축 5개(내비·폼 마찰·폰 오탭·정보 위계·에이전트 CLI) × 20 화면 × 1회 — 투입으로 절단, 2회차는 판 밖.
- 스윕 발견 **15건**(축별: 내비 0 · 폼 마찰 2 · 폰 오탭 4 · 정보 위계 8 · 에이전트 CLI 1). 가장 큰 것은 **입력 글자 13.33px 전 화면**(`ui.py:402` `font:16px/1.4 inherit` 가 무효 선언이라 브라우저가 버린다 — iOS 포커스 확대 방지 규칙이 실제로는 한 번도 먹은 적이 없다).
- 표 32행 = 기록 15건 + 계획서가 따로 든 #172 1건 + 스윕 15건 + α 잔여 1건(S16, E3-24). **구현 대상 24행**(E3-1~9 기존 9 + E3-10~23 신규 14 + E3-24) · 다른 항목이 닫음 3행(C 2·D 1) · 이미 완결 5행.
- 폰 오탭 실측(44px 미만·본문 영역·폰): 버튼·접이 161개 — `.btn` 40px 69개 · `.pill` 버튼 31px 26개 · `summary` 22~29px 47개 · 맨 `button` 19개(제외 16·모두 읽음·저장·새 세션) · 서브탭·필터 `.chip` 30px(표본 122개) — 전부 `ui.py` 전역 규칙 한 곳(E3-12)이 닫는다. 16px 미만 입력 18개(8 화면, 체크박스 2 포함), 가로 넘침 1 화면(/merge 135px).
- 증적: `evidence/2026-09-02-ux-sweep/` — `sweep.mjs`(재현 스크립트, `SWEEP_BASE` 로 대상 지정) · `<screen>-{phone,desk}.png` 40장 · `metrics.json`(화면×기기별 타깃 상자·글자 크기·인접 위험 버튼·첫 화면 제목·폼·POST 동작 — 아래 수치의 출처).

## 재는 법(스윕 계약)

`metrics.json` 은 기기별로 ① 보이는 상호작용 요소(`a[href],button,input,select,textarea,summary,[role=button]`)의 상자와 44px 미만 여부 ② `input/select/textarea` 계산 글자 크기와 16px 미만 여부 ③ 파괴적 라벨(삭제·제거·내리기·취소·종료·초기화…) 요소와 8px 미만 간격의 이웃 ④ 문서 높이·가로 넘침과 넘치는 요소 ⑤ 첫 화면(스크롤 0)에 보이는 제목·카드 수 ⑥ 폼 수·보이는 입력 수·POST 동작 목록 ⑦ 활성 탭·서브탭·복귀 링크·드로어/하단 탭 노출·FAB `pointer-events` 를 기록한다. 데스크톱 레일 `a.ditem` 34px 는 `(pointer:fine)` 한정 설계라 셀 밖(`ui.py` 밀도 압축 주석). ③ 은 정규식이라 거짓 양성이 있다 — `/notifications` 31건은 「세션 종료」 필터 칩·목록 행 인접이고, `/infra` 2건은 초기 스크롤에서 고정 하단 탭이 「종료」 알약을 덮은 것(README 의 하네스 함정) — 표에는 사람이 가려낸 것만 올렸다.

## 감사 표

상태: `이번 판 구현`(E3-n) · `다른 항목이 닫음`(A/B/C/D) · `이미 완결`(닫은 이슈). 난이도 S/M/L, 영향 폰/PC/둘 다. 행 번호 R=기록분, S=스윕분.

| 통증 | 출처 | 축 | 개선안 | 난이도 | 영향 | 상태 |
|---|---|---|---|---|---|---|
| [R1] 이슈 화면 태그가 많아 스크롤해야 본문이 보인다 | #189 10항 | 정보 위계 | `issues.py` 태그 칩을 `<details class="fold-inline">` 로 접기 — 상위 6개 + 「N개 더」. 태그 필터 링크 유지 | S | 둘 다 | 구현됨(c755696e0) E3-1 |
| [R2] 달력 버튼 모양·정렬 사용성 | #189 8항 · 스윕(/calendar 폰: `.seg` 상자 104px 인데 월44+주42+일44=130px 라 **「일」 이 16px 만 보인다**(`calendar-phone.png`) · ±⟲ 35×40 · 「배율 초기화」↔「▶」 간격 5px) | 폰 오탭 | `calendar_page._head_card` 를 세 묶음(뷰 세그먼트 / 이동·오늘 / 줌·소스) `role=group` 으로 재배치, 폰에선 줌·소스 묶음 둘째 줄. `.seg{overflow:hidden}` 은 세 버튼이 다 들어가는 폭을 보장하거나 `flex:1` 로. 44px 하한은 E3-12 전역 규칙 뒤에 겹침 확인 | M | 둘 다 | 구현됨(c755696e0) E3-2 |
| [R3] 달력 블록 제목이 길어도 전부 표시 | #189 8항 · console-screens.md:708 | 정보 위계 | `.ev .t` 말줄임(`nowrap;overflow:hidden;text-overflow:ellipsis`) + `title` 전문, 트레이 칩 규칙과 통일. 폰 월 뷰 문서 높이 A/B(D4 높이 축 재사용) | S | 둘 다 | 구현됨(c755696e0) E3-3 |
| [R4] 데스크톱 레일 메뉴 레벨 구분 안 됨 | #189 2항 · 스윕(1280: 레일 20/20 화면 노출, `a.ditem.sub` 들여쓰기 13px·13.5px 뿐(`ui.py:331`) — 그룹 머리와 굵기·구분선 차이 없음, `issues-desk.png`) | 내비 | `ui.py` DRAWER 그룹 헤더(NAV 5) 굵게·상단 구분선, 하위 12px 들여쓰기+얇은 글자, 1180px+ 한정 | S | PC | 구현됨(f924d57c0) E3-4 |
| [R5] 결과 리포트에 복귀 링크·대상 이슈 표시 없음 | #189 1항 | 내비 | `issue_report.py` 열람 응답 앞에 얇은 바 `#N 제목 · 회차 제목 → 관제소 이슈로`(CSP 안 인라인 스타일, 본문 불변) | S | 둘 다 | 구현됨(f924d57c0) E3-5 |
| [R6] 기본값이 여기저기 흩어져 있다 — 설정 화면으로 모으고 싶다 | #189 3항 · 스윕(/settings 폼 3칸뿐, `settings-phone.png`) | 폼 마찰 | `defaults.py` 레지스트리 + `/settings` 4그룹(C1~C7) | — | 둘 다 | 다른 항목이 닫음(C) |
| [R7] 메뉴가 하단에만 있어 불편(폰) | #130 6항 · 스윕(폰 20/20 화면: 하단 탭 5칸 + 머리 「메뉴」 38×38 드로어, 최근 화면 되돌아갈 길 없음) | 내비 | `ui.page` 머리 돋보기 옆 **최근 화면 2개** 칩 — `localStorage` 경로 스택(try/catch), 서버 코드 0줄 | S | 폰 | 구현됨(f924d57c0) E3-6 |
| [R8] 자주 쓰는 기능 우선 배치 | #142 4항 | 내비 | `console.render_hub_tiles`(`console.py:431`) 홈 타일 순서를 SUBNAV 순회로 생성해 두 목록이 갈리지 않게 | S | 둘 다 | 구현됨(f924d57c0) E3-7 |
| [R9] 완료 처리를 상세 밖에서 | #142 3항 · 스윕(/issues: 데스크톱 행에 ✓ 「이 이슈를 완료로 표시한다」 **36×40** 10개가 이미 있고, 폰은 ⋯ `summary` 40×40 메뉴 안(2탭) — #142 기본값 적용 그대로) | 폼 마찰 | 계획대로 E3-8 이되 **범위 축소**: 새 폼이 아니라 기존 ✓ 을 44px 로 키우고 드래그 손잡이·행 링크와 44px 간격 보장, 폰 ⋯ 메뉴 첫 항목을 완료로. `_carry_decisions` 409 → confirm 되묻기 유지 | S | 둘 다 | 구현됨(c755696e0) E3-8 |
| [R10] 배치 조작이 불편(요일 프리셋·카드 접기·저장 배너) | #146 3항 · 스윕(/batch: 요일 프리셋·「스케줄 편집」 접이·켜짐 알약 확인, `batch-phone.png`) | 폼 마찰 | — | — | 둘 다 | 이미 완결(#146) |
| [R11] 배치 끄기·지금실행 인접 오탭 | #146 3항 · 스윕(/batch 폰: 「끄기」 70×41 y=109, 「지금 실행」·「잡 삭제」는 접힌 편집 안 y=631 — 다른 컨테이너, 인접 0건) | 폰 오탭 | — | — | 폰 | 이미 완결(#146) |
| [R12] 제목 링크 원칙(제목은 글자, 링크는 아이콘·짧은 토큰)을 리포트·첨부 카드에도 | console-screens.md:176 | 폰 오탭 | `issue_report.render_card`·`issue_file.render_card`·A 의 `project_file.render_card` 에서 제목 텍스트를 `<a>` 밖으로 | S | 폰 | 구현됨(f924d57c0) E3-9 |
| [R13] 검색이 깊이 묻혀 있다(머리로 승격) | 계획서 §E 13 · 스윕(폰·PC 20/20 화면 머리 `a.topsearch` 38×38, `ui.py:281`) | 내비 | — (38px 는 메뉴 버튼과 같은 겹침 방지 하한 `ui.py:274`) | — | 둘 다 | 이미 완결(#142 메뉴 재배치 판) |
| [R14] 하단 탭 칸이 늘어 글자가 잘렸다 | 계획서 §E 14 · `ui.py` NAV 주석(2026-08-11 재편) · 스윕(폰 `nav a` 78×52 5칸, 20/20) | 내비 | — | — | 폰 | 이미 완결(2026-08-11 재편) |
| [R15] 닫힌 FAB 의 투명 상자가 밑의 마커를 먹는다 | console-screens.md:688 · #149 · 스윕(`.fab` `pointer-events:none` 20/20 화면, `.fabmain` 52×52 만 `auto`) | 폰 오탭 | — | — | 폰 | 이미 완결(#149) |
| [R16] 폰 달력 트레이가 화면을 키운다(484px) | #172 · 스윕(/calendar?view=month 폰: 트레이 y=1096 h=199, 문서 1371px, 가로 넘침 0 — #172 자체는 닫혔고 남은 건 높이) | 정보 위계 | 트레이 그리드 아래 접이 + 마감 해제(D1~D4) | — | 폰 | 다른 항목이 닫음(D) |
| [S1] **입력 글자가 전 화면에서 13.33px** — `ui.py:402` `font:16px/1.4 inherit` 는 shorthand 에 `inherit` 를 섞은 무효 선언이라 통째로 버려진다(브라우저 `cssRules` 실측: 그 규칙에 `font-size` 없음, `input[name=key]` 계산값 13.3333px). iOS 가 포커스마다 화면을 확대한다. 8 화면 16개(이 규칙 대상): `/` title · /issues title,q · /projects key,name · /ai q · /assist title,date,time_start,time_end,location,text · /claude-run prompt · /settings cal_view · /sessions arg(S2 와 겹침) | 스윕 · merge-queue-auto-design.md:266 | 폰 오탭 | `ui.py:402` 를 `font-size:16px;line-height:1.4;font-family:inherit` 로 풀어 쓰기 + `tests/test_ui*.py` 에 「`font:` shorthand 에 `inherit` 금지」 문자열 그물 | S | 폰 | 구현됨(f924d57c0) E3-10 |
| [S2] /sessions 세션명 입력이 `type` 없이 렌더돼(`console.py:855` `<input name="arg">`) 185×21·13.3px — `ui.py:397` 주석이 경고한 함정 그대로 | 스윕 | 폰 오탭 | `type="text"` 추가 + 렌더 그물(`<input ` 에 `type=` 없는 것 0건, hidden 제외) | S | 폰 | 구현됨(f924d57c0) E3-11 |
| [S3] **터치 타깃 44px 하한이 없다(전 화면)** — 폰 본문 버튼·접이 161개: `.btn` `min-height:40px`(`ui.py:230`) 69개(달력 ◀▶±⟲·/assist 삭제 36×40·메일→이슈 + 36×40·/relay 시작/정지 46×40…) · `.pill` 버튼 `padding:6px 11px`→31px(`ui.py:158`) 26개(/meetings 「확인」 63×31 ×22·/infra 「종료」 63×31 ×3) · `summary` 22~29px 47개(/batch 「스케줄 편집」 344×27 ×22·/issues 태그 접이 30px) · 맨 `button` 19개 · 서브탭·필터 `.chip` 30px(`ui.py:428`, 표본 122개) | 스윕 | 폰 오탭 | `ui.py` 에 `@media (pointer:coarse){.btn,button.pill,a.pill,.chip,details>summary{min-height:44px} .btn{min-width:44px}}` 한 블록 — 데스크톱 밀도는 그대로. E3-2·E3-8 의 44px 단언이 이 규칙 위에서 성립 | S | 폰 | 구현됨(f924d57c0) E3-12 |
| [S4] /calendar 주 뷰(설정 기본) 폰 첫 화면에 **시간 그리드가 09시 한 줄**만 — 종일 줄 37 블록 중 완료 35 가 `.alllane` 344px 를 채워 그리드가 y=706 에서 시작(`calendar-phone.png`, `metrics.json` calendar.phone) | 스윕 · #189 8항 보조 | 정보 위계 | `cal_grid` 종일 줄에서 완료 블록을 칸마다 「✓ N」 칩 하나로 접기(탭하면 펼침) — 소스 알약 「완료」 를 끄는 것과 별개로 기본을 접힘으로. 폰 문서 높이 A/B | M | 둘 다 | 구현됨(c755696e0) E3-13 |
| [S5] /issues 폰 첫 화면에 이슈 행 **3개** — 머리 59 + 서브탭 66 + 빠른등록 카드 137 + 상태 칩 66 + 태그 접이·검색 ~55 → 목록 카드가 y=443 에서 시작, 구획 머리(이슈 15·고정 0·진행 2) 뒤 첫 행 y=541(`issues-phone.png`) | 스윕 | 정보 위계 | 폰(≤700px)에서 빠른등록 카드를 `details.fold-inline` 로 접기(홈은 그대로) + `.chips` 를 한 줄 가로 스크롤(`flex-wrap:nowrap;overflow-x:auto`) — 첫 행 y 실측 A/B | M | 폰 | 구현됨(c755696e0) E3-14 |
| [S6] /merge 가 이력을 **전부** 그린다 — 카드 167장(EdgeSquare 131·claude-home 34), 대기·진행 0건인데 폰 32,975px·PC 22,795px. `tracker.merge_reqs(conn)`(`merge_queue.py:627`) 무제한 | 스윕 | 정보 위계 | 활성(대기·승인·진행·실패) 전부 + 종결(머지됨·해소됨) 최근 15건, `?all=1` 「전부 보기(N건)」. 잘린 건수를 화면이 말한다 | M | 둘 다 | 구현됨(cc763aa44) E3-15 |
| [S7] /merge 폰 가로 넘침 135px — `p.meta` 긴 토큰(`webapp-manager/src/main/java/…`, `PackageStructureTest(8)·…`) 3장, `.meta`(`ui.py:106`)·`.card` 에 `overflow-wrap` 없음. /work 도 1차 스윕에서 48px(데이터 의존, 2차 0) | 스윕 · #169/#172 보조 | 정보 위계 | `.card{overflow-wrap:anywhere}`(또는 `.meta`) + `sweep.mjs` 의 `overX` 를 라이브 게이트로 재사용 | S | 폰 | 구현됨(f924d57c0) E3-16 |
| [S8] /notifications 「모두 읽음」 이 87×25 이고 **200건 아래 y=20,533** 에 있다(미확인 461건) — `notifications.py:117` | 스윕 | 정보 위계 | 버튼을 필터 칩 위 머리로 올리고 44px, 「미확인 N건」 옆에 | S | 둘 다 | 구현됨(cc763aa44) E3-17 |
| [S9] /notifications 200건을 한 번에(폰 20,666px), 필터 칩 21개가 139px(`notifications-phone.png`) — `notify.recent(limit=200)`(`notifications.py:81`) | 스윕 | 정보 위계 | 50건 + 「더 보기(다음 50)」(`?n=`), 칩은 건수 0 인 종류를 숨김 | M | 둘 다 | 구현됨(cc763aa44) E3-18 |
| [S10] /plan 「제외」 버튼 30×22 ×16(`plan.py:769 _sched_btn`, `POST /issues/<id>/sched`) — 행 링크와 같은 줄, confirm 없음 | 스윕 | 폰 오탭 | 44px(E3-12 전역 뒤 `.rowact button` 잔여 확인) + 행 링크와 8px 이상 간격 | S | 폰 | 구현됨(cc763aa44) E3-19 |
| [S11] /ai 기간 필터 「1일·7일·30일」 링크가 18×14 이고 **페이지 끝 y=4,528**(문서 4,613px) | 스윕 | 정보 위계 | 검색줄 옆 `.chip` 으로 올리기(44px 은 E3-12) | S | 둘 다 | 구현됨(cc763aa44) E3-20 |
| [S12] /projects 목록이 브리프 본문을 전문 노출 — 행 높이 246·281px(관제소 허브·개발도구), 폰 첫 화면 2.5건(`projects-phone.png`) | 스윕 | 정보 위계 | `-webkit-line-clamp:3` + `title` 전문(`projects.py:73 render_projects_page`) | S | 둘 다 | 구현됨(cc763aa44) E3-21 |
| [S13] 홈·/issues 빠른등록 버튼 3개가 109×60 — 「다듬어 담기」「클로드에게」 가 단어 중간에서 줄바꿈(3줄 높이, `home-phone.png`) | 스윕 | 폼 마찰 | `issues.quick_form`(`issues.py:137`) 폰에서 「담기」 전폭 + 나머지 둘 한 줄(`word-break:keep-all`) | S | 폰 | 구현됨(c755696e0) E3-22 |
| [S14] 사람 화면 전용 동작 **21종** — SUBNAV 화면 POST 26 패턴 중 CLI 가 있는 것은 5(`bin/issue set --state/--due/--promised`·`issue-new`·`subexec-claude-run`·`merge-request`). 없는 것: `/issues/<id>/pin`·`next`·`sched`·`reorder`, `/merge/auto`·`<id>/dismiss`·`resume`, `/batch/new`·`<id>/toggle`·`schedules`·`run`·`delete`, `/notifications/read`·`pref`, `/sessions/stop`·`cleanup`, `/settings/save`, `/assist/event`·`event/delete`·`mail-to-issue`, `/memo`·`/memos/upload`, `/meetings/upload`·`<id>/reviewed`, `/projects/new`, `/op` | 스윕 · #189 6항 보조 | 에이전트 CLI | 범용 `bin/console post <path> k=v …`(토큰은 `bin/issue.read_token` 재사용, `X-Watchdog-Token`) + 자주 쓰는 셋(`pin`·`sched`·`batch run`)만 `bin/issue`·`bin/batch` 서브커맨드. 라우트별 CLI 를 N개 만들지 않는다 | M | 둘 다 | 구현됨(cc763aa44) E3-23 |
| [S15] /settings 폰: 체크박스 13×13 ×2, 「저장」 60×25, 라벨이 도움말 문장 속에 흘러들어 어느 스위치인지 읽기 어렵다(`settings-phone.png`) | 스윕 | 폼 마찰 | C3 `settings_page` 재작성의 합격 조건에 「스위치 행 44px·라벨 블록·저장 `.btn`」 포함 | — | 폰 | 다른 항목이 닫음(C3) |
| [S16] `.row-detail a` 인라인 링크가 폰에서 39×14 — /sessions 「대화」·「이어하기」, /issues 펼침 「↳ 부모」 크럼, 리포트 내려받기 등 상세줄 링크 전부(`ui.py:231` 은 inline padding 4px 뿐이라 22px). E3-12 의 44px 블록은 버튼·칩·접이만 잡았다 | E3α 잔여 | 폰 오탭 | `(pointer:coarse)` 블록에 `.row-detail a{display:inline-block;padding:6px 3px;margin:-4px -3px}` — 탭 영역 26px, 줄 높이 +4px. 44px 까지 안 키우는 이유: 그만큼 겹치면 바로 윗줄(제목 링크) 아랫단을 이 링크가 가로챈다 | S | 폰 | 구현됨(c755696e0) E3-24 |

## 스윕 매트릭스(축 5 × 화면 20 × 1회 — 절단 증적)

`—` 는 그 축에서 새 발견 없음(기록분·이미 완결분과 일치). 수치는 폰 기준, `metrics.json` 에서.

| 화면 | 내비 | 폼 마찰 | 폰 오탭 | 정보 위계 | 에이전트 CLI |
|---|---|---|---|---|---|
| `/` | 홈 탭·드로어·검색 — | 빠른등록 1입력+3버튼 → S13 | title 13.3px → S1 | 첫 화면: 빠른등록·알림 461·최신 슬롯·관제 4건, 2,270px — | pin/next/state 폼 → S14 |
| `/issues` | 서브탭 2줄(66px) | ⋯ 메뉴 15개·✓(PC) → R9 | title·q 13.3px → S1, summary 40×40 | 첫 행 y=541, 3행 → S5 | reorder·sched → S14 |
| `/calendar` | — | 폰은 완료 토글 숨김(`calendar_page.py:401` 결정) | ◀▶±⟲ 35~43×40, 「일」 잘림 → R2/S3 | 종일 줄 344px → S4; 월 뷰 트레이 → R16 | 날짜 저장은 `issue set --due` 있음 — |
| `/plan` | — | — | 「제외」 30×22 ×16 → S10 | KPI 3타일 + 간트, 1,250px — | sched → S14 |
| `/merge` | — | 「승인 대기로 바꾸기」 1탭 — | 「내리기」 344×41 — | 167장 32,975px → S6; 넘침 135px → S7 | auto/dismiss/resume → S14 |
| `/work` | — | 폼 0 — | — | 18 워크트리 4,414px, 읽기 전용 — | — |
| `/roadmap` | — | — | ±⟲ 35×40 → S3 | 2,324px — | 드래그만(날짜) — |
| `/projects` | — | 만들기 2입력 — | key·name 13.3px → S1 | 브리프 전문 → S12 | projects/new → S14 |
| `/meetings` | — | STT 업로드 접이 — | 「확인」 63×31 ×22 → S3 | 2,900px — | upload/reviewed → S14 |
| `/docs` | — | — | — | 1화면 — | — |
| `/ai` | — | 검색 1입력 — | q 13.3px → S1 | 기간 필터가 끝 → S11 | — |
| `/memos` | — | 접이 등록 폼 — | — | 1화면 — | memos/upload → S14 |
| `/assist` | — | 일정 6입력·메모 1 — | 7입력 13.3px → S1; 삭제 36×40(confirm 있음)·+ 36×40 → S3 | 일정 5·메일 20, 2,708px — | event/delete/mail-to-issue/memo → S14 |
| `/notifications` | 필터 칩 21개 139px | — | 모두 읽음 87×25 → S8 | 200건 20,666px → S9 | read/pref → S14 |
| `/infra` | — | — | 「종료」 63×31 ×3(→ `/confirm` 경유) → S3 | 1,219px — | 슬롯 종료는 `/confirm?name=slot-down` GET — |
| `/relay` | — | — | 시작/정지 46×40 → S3 | 1화면 — | /op → S14 |
| `/sessions` | — | 새 세션 1입력 | arg 185×21 → S2; 이어하기 61×14·대화 39×14 | 타임라인 20 + 더보기(100건), 2,408px — | stop/cleanup → S14 |
| `/claude-run` | — | 프롬프트 1 textarea | prompt 13.3px → S1 | 1화면 — | `subexec-claude-run` 있음 — |
| `/batch` | — | 스케줄 편집 접이 — | summary 27px ×22 → S3 | 11잡 2,111px — | toggle/schedules/run/delete/new → S14 |
| `/settings` | — | 3칸 → R6/S15 | 체크박스 13×13·저장 60×25 → S15 | 1화면 — | settings/save → S14 |

보조 출처 재검: #169(주 뷰 가로 넘침) — 폰 390 주 뷰 `overX` 0 · #167(레일) — 1280 에서 20/20 화면 `aside.drawer` 노출, 하단 탭 숨김 · #165(재시도 인접) — /merge 실패 행은 「실패(해소됨)」 + 「내리기」 전폭 344×41 뿐, 재시도 버튼 노출 0건 · merge-queue-auto-design.md:266(input 16px) — S1 로 재현(경고가 코드에 있었으나 규칙이 무효였다).
