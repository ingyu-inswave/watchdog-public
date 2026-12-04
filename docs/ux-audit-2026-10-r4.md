# 관제소 UI/UX 감사 표 4회차 — 2026-10-27 (이슈 #1318)

> 화면 97개를 다섯 레인으로 찍고 흐름 5개를 걸어 발견 100건(눈 검토 74 · 흐름 20 · 계통 6)을 모았다. 같은 결함을 여러 묶음이 적은 24건을 합치고 관제소 코드 밖 1건을 빼면 제안 75건이다(P1 5 · P2 22 · P3 48, 난이도 S 66 · M 9). 이번 판은 고치지 않는다 — 사용자 원문 「내가 언급한 것 이외에도 모두 실측해서 이상한 부분을 도출해줘. 개선방안과 함께」 대로 실측과 개선안까지가 이 판이고, 고치는 판은 사용자가 이 표를 읽고 정한다(아래 「다음 판」). 3회차(`ux-audit-2026-09-r3.md`, #760)가 등록하지 않고 표에만 남긴 판 밖 M 47건은 지금 캡처로 다시 봤다 — 그대로 34, 모양이 달라진 것 4, 풀린 것 2, 이번에 못 본 것 7. 증적 스크립트와 정본 JSON 은 `evidence/2026-10-27-ux-sweep-r4/` 에 있고, 캡처는 저장소 밖 증거 자리 `~/.cache/session-proof/1318-worktree-i1318-ux-r4/` 에 두었다.

## 요약 — 먼저 고칠 것

P1 다섯은 모두 난이도 S 다. 첫 화면 넷(/, /delegate, /issues, /merge)에서 매일 걸리거나 동작을 가린다.

- **SYS-A 「마킹 N」 고정 알약** — 마킹 묶음이 열려 있는 동안 전 화면의 본문 끝을 덮는다. 폰에서는 왼쪽 아래 32px 알약이 「다듬어 담기」 단추, 맡길 거리 꼬리 글, 이슈 접이 손잡이, 달력 「6건 더 보기」 를 가리고 그 자리를 누르면 마킹 묶음이 열린다. 데스크톱에서는 목록 마지막 행의 ⋯ 메뉴 위에 앉는다. 다섯 묶음이 각자 봤다. 본문 아래 여백과 44px 한 줄씩이면 가림은 풀리고, 알약을 상단 바 배지로 옮기는 것은 M 이다.
- **SYS-E 폰 글자 링크 터치 보정 누락** — 3회차가 `.meta a`·`.row-detail a` 에 준 보정이 「결정·머지·push 대기」(/), 맡길 거리 꼬리 링크, /live 와 커밋 화면의 행 이름, 배치 「지난 결과」 링크에는 없어 14~17px 표적이 남았다. 선택자 네 줄이다.
- **G2-1 이슈 목록 행의 표적이 제목 글자뿐** — 차례별 행은 15px, 상태별 행은 15~35px 만 상세로 간다. 행 전체를 링크로 넓히는 CSS 한 벌이다(흐름 F10-a 와 같은 발견).
- **G3-2 머지 큐 단추 30px** — 「승인 대기로」·「콘솔이 직접 push」·「지금 처리」 가 터치에서 30px 다. 화면 CSS 의 특이도가 44px 바닥을 덮어쓴다. 한 줄이다.
- **F6-a 멈춤 행 「이어 실행」 의 착지** — 첫 화면의 주 동작이 상세 맨 위에 내려놓고 발사 폼은 1,153px 아래라 아무 일도 안 일어난 것처럼 보인다. 앵커와 스크롤 한 줄이다.

P2 스물둘 가운데 M 은 둘이다. SYS-B 맨 URL 자동 링크(이슈 본문·결정·채팅·알림이 같은 도우미 하나를 기다린다)와 G6-9 설정 폼의 저장 단추(폰 3,031px 문서 끝 한 곳). 나머지 스무 건은 S 다 — 머리 부제 접힘(SYS-F), 데스크톱 32px 바닥 아래 조작부(SYS-D, 기준을 닫는 결정 하나가 먼저다), 결정 접이 줄 말줄임(G2-5), 폰 로그 줄의 메타가 절반(G2-6), 첨부 카드의 주 단추가 삭제(G2-9), 폰 달력 칸의 「✓ #1…」(G3-4), 승인된 머지 카드의 두 동작이 두 줄로 갈림(G3-3), 코드 검색 붙박이 띠 180px(G4-2), 넘치는 표에 신호 없음(G4-3), AI 세션 빈 화면(G6-2), 리포트 바의 30px 복귀 링크(F9-a) 같은 것들이다.

검토 묶음이 1213 목표 모습 판 3~5(되짚기·메뉴 재편·폰 제스처) 몫으로 돌린 제안은 없다 — 발사문이 그 셋을 「계획된 미구현」으로 알렸고, 표의 제안은 모두 지금 화면의 마감 결함이다.

## 판정

눈 검토는 여섯 묶음(G1~G6, 화면 17·18·20·15·14·13)이 나눠 맡았고 흐름 평가가 20건을 더했다. 여기에 전 화면 공통 CSS 와 공용 렌더러의 결함을 계통 결함 여섯(SYS-A~F)으로 묶었다. 계통 결함은 묶음 발견을 합친 것이라 그 발견들은 표에서 SYS 의 중복으로 적는다.

| 판정 | 건수 |
|---|---|
| 제안 | 75 |
| 중복으로 합침 | 24 |
| 다른 몫 | 1 |

| 계통 | 합친 발견 | 뿌리 |
|---|---|---|
| SYS-A 마킹 알약 | G1-1 G2-3 G3-1 G5-3 G6-8 | `web/shell.css:669` `.markpill` 고정 자리와 `body` 아래 여백 |
| SYS-B 맨 URL 자동 링크 | G1-6 G2-7 G3-7 (+잔존 F4-g) | `mdrender.py:19` 가 `[글](url)` 만 잡음, 공용 도우미 없음 |
| SYS-C 10.5px 글자 | G1-3 G2-2 G3-10 G6-14 | 일곱 자리의 글자 크기 규칙 |
| SYS-D 데스크톱 32px 바닥 | G1-4 G2-18 G5-5 | `web/shell.css:2234` `.btn.sm` 28px 과 min-height 없는 넷 |
| SYS-E 폰 글자 링크 보정 | G1-2 G5-1 G6-15 (+잔존 G1-17) | `web/shell.css:1631` 선택자 |
| SYS-F 폰 머리 부제 접힘 | G4-1 G5-8 G6-4 G2-11 | `web/shell.css:76` `.sub{flex:1}` |

계통 밖의 중복은 둘이다. F10-a(차례별 행 제목 링크 15px)는 G2-1 이 상태별 행까지 같은 뿌리로 묶어서 G2-1 로 합쳤고, G5-9(폰 diff 비교 폼 붙박이)는 G4-2(코드 검색 붙박이 띠)와 같은 `.codebar` sticky 규칙이라 G4-2 로 합쳤다. 다른 몫 하나(G6-1)는 저장 가이드 문서가 폰에서 가로로 181px 넘치는 것인데 원인이 EdgeSquare `docs-src/template/shell.html` 의 `table.fit` 이라 그쪽 저장소 몫이다.

판정은 `review/decisions.json`, 계통 결함은 `review/SYS-result.json`, 발견 원문은 `review/G1~G6-result.json`·`review/F-result.json` 이 정본이다. 아래 표는 `gen_tables.py` 가 그 파일들에서 만든다. 난이도·우선순위·확신 칸은 검토 묶음이 제안한 값이고 controller 가 올리거나 내린 행은 없다(계통 결함의 값은 합친 발견 가운데 가장 높은 것).

## 범위

3회차의 화면 목록 93개에서 사라진 경로를 빼고 10월에 새로 생긴 화면을 더해 97개를 골랐다(`screens.json`, 묶음별로 작업 66 · 시스템 9 · 인박스 8 · 기록 4 · 오류 4 · 지금 3 · 오늘 3). 새로 든 것은 첫 화면 「지금」(`/`, #1214), 「맡길 거리」(`/delegate`, #1228), 옛 홈이 옮겨 간 「오늘」(`/today`), 세션 화면, 첨부 화면, 이슈 목록의 상태별 보기다. 3회차 이후 화면 id 가 바뀐 것은 `screens-r3.json` 과 나란히 두어 잔존 대조 때 종류로 맞췄다(issue-717→issue-862, issue-747→issue-1313, home→today).

뺀 경로와 까닭은 이렇다. `/setup` 은 팀 모드 전용이라 404, `/pending` 은 `/issues` 로 302, `/merge/<id>` 는 화면이 없어 404, `/nightly/<날짜>` 와 `/docs-stale/<날짜>` 는 라우트가 없어 404(3회차 G6-3~5 가 본 저장 HTML 리포트는 이번 판에 안 실렸다), `/issues/<id>/decided` 는 POST 전용이다. 레인을 줄인 화면은 3회차와 같다. 오류 화면 둘(`err-404`, `err-issue-404`)은 중간 폭과 폰 가로를 뺐고, DB 스키마(`db-schema`)는 폰과 데스크톱만 찍었다.

레인은 다섯이다.

| 레인 | 창 | 입력 | 보는 것 |
|---|---|---|---|
| phone | 390×844 | 터치, 밝게 | 캡처 + 수치 |
| dark | 390×844 | 터치, 어둡게 | 캡처 + 수치 |
| mid | 1024×900 | 마우스 | 캡처 + 수치(768~1179px 은 폰 셸을 820px 가운데로 접는 구간) |
| desk | 1280×900 | 마우스 | 캡처 + 수치(레일 구간 1180px+) |
| land | 844×390 | 터치 | 수치만(폰 가로 — 넘침·잘림) |

스윕은 2026-10-27 18:18 에 사본 콘솔에서 돌았다. 작업 478 에 실패 0 이고, 뷰포트 타일 1,112장(phone 293 · dark 237 · mid 225 · desk 263 · land 94)과 접촉 인화 384장(화면 97 × phone·dark·desk·mid)을 냈다. 빈 DB 스윕은 이번 판에서 생략했다. 3회차 ⑧ 축이 빈 상태를 덮었고, 새 화면 둘의 빈 상태는 G1 묶음이 캡처로 봤다.

## 재는 법

3회차 계약을 그대로 잇는다. `sweep.mjs` 는 GET 만 하고 아무것도 누르지 않으며, 캡처는 전체 페이지 한 장이 아니라 스크롤 위치별 뷰포트 타일이다. 자동 검사(44px 미만 타깃, 16px 미만 글자, 위험 버튼 인접, 가로 넘침, 글자 대비, 아이콘 폰트 미적용, 원문 ISO 시각, 마크다운 원문, 말줄임 없는 잘림, 깨진 이미지와 실패한 하위 요청)는 가설로만 썼고, 표에는 사람이 캡처로 확인한 것만 올렸다. 스윕과 흐름은 모두 사본 콘솔에서 돌렸다(`console-copy.sh`, 읽기 8171 · safe 흐름 8172). 라이브 8097 과 `~/.watchdog/tracker.db` 는 읽지도 쓰지도 않았다.

수치 `small` 은 전 레인을 44px 기준으로 센다. 데스크톱 마우스 레인의 단추 하한은 32px(#1077)이라 desk·mid 의 `small` 은 부풀려 있고, 검토 묶음은 32~43px 데스크톱 단추를 결함으로 세지 않았다.

이번 판에 새로 든 것은 우선순위다. 이번 판은 고치지 않으므로 3회차의 「이번 판·판 밖」 판정이 없고, 발견은 전부 제안이다. 대신 검토 묶음이 제안마다 우선순위를 매겼다. P1 은 매일 쓰는 첫 화면(`/`, `/delegate`, `/issues`, `/issues/<id>`, `/decisions`, `/merge`, `/code`)에서 걸리거나 동작을 가리고 막는 것, P2 는 보이지만 견딜 만한 것, P3 은 다듬기와 드문 화면이다. 난이도는 3회차와 같다(S = 한 곳의 CSS·마크업·문구, M = 여러 파일이나 동작 변경, L = 새 기능·재구성).

3회차가 등록하지 않고 표에만 남긴 판 밖 M 47건은 검토 묶음이 지금 캡처로 다시 봤다(`residuals`). 상태는 still(그대로), fixed(풀렸다), changed(모양이 달라졌다), 미확인(어느 묶음도 보지 않았다) 넷이다.

## 흐름 평가

화면 하나씩 보는 스윕은 화면을 건너는 마찰을 못 본다. 그래서 흐름 5개(F6~F10)를 safe 사본 콘솔에 Playwright 로 걸었다(`flows/report.md`. 캡처 61장은 증거 자리 `before/flows/` 에 있다). 가드가 다른 origin 과 허용 규칙 밖의 POST 를 브라우저 안에서 끊었고(자가 시험 6건 모두 서버 도착 0), 파일 올리기 제출은 사본 프로세스의 첨부 디렉터리가 라이브를 가리켜서 폼 채우기까지만 했다.

| 흐름 | 기기 | 조작 | 요점 |
|---|---|---|---|
| F6 지금 → 결정 답하기 → 돌아오기 → 멈춤 행 | 폰 | 탭 3(+실패 1) | 답하기·선택지 모두 44px. 답한 뒤 토스트 없이 상세로 돌아오고 하단 탭은 숨어 있다. 멈춤 행 「이어 실행」은 상세 맨 위에 내려놓고 발사 폼은 1,153px 아래 |
| F7 맡길 거리 — 맡기기·묶어 맡기기 | 폰 · 1280 | 탭 6 · 클릭 6 | 묶기 확인 줄은 또렷하고 건수가 따라 바뀐다. 실패 화면 말은 정직하나 까닭이 「발사 실패」 넉 자뿐이고 다시 띄우기는 같은 화면을 되돌려준다 |
| F8 첨부 올리기 폼 → 설명 달기·고치기 → 폰에서 보기 | 1280 → 폰 | 클릭 9 · 탭 1 | 설명 저장은 그 행으로 돌아와 바뀐 것이 바로 보인다. 올리기 입구는 첨부 9건 아래(폰에서 2,718px) |
| F9 알림 → 리포트 → 이슈로 → 카드 「열기」 | 폰 | 탭 4 · 뒤로 1 | 알림 → 리포트는 같은 탭·45px 바(3회차 90px 에서 줄었다). 바의 복귀 링크는 30px 이고 이슈 맨 위에 내려놓는다. 카드 「열기」 → 새 탭 → 바 → 이슈가 두 탭 |
| F10 이슈 목록 두 보기 → 상세 → 진행으로 → 목록 | 폰 | 탭 8 | 상태 바꾸기는 4탭·스크롤 0 으로 좋아졌다. 차례별 행의 제목 링크는 15px. 하단 탭 「작업」 재탭은 목록이 아니라 그룹 시트. 바뀐 상태가 차례별 보기엔 안 보인다 |

흐름 발견 20건(P1 2 · P2 8 · P3 10, S 18 · M 2)은 아래 감사 표에 F 로 들어 있다. 3회차 흐름 발견 13건의 재확인 중 F1-a·F4-a·F4-g·F5-a·F5-b·F5-c 여섯은 이번 흐름이 지나지 않아 미확인이다.

## 3회차 판 밖 M 47건의 지금

검토 묶음이 자기 화면에 속한 잔존을 지금 캡처로 다시 봤다. 그대로인 것이 34, 모양이 달라진 것이 4, 풀린 것이 2, 이번 판이 못 본 것이 7 이다.

풀린 둘은 G1-14(오늘 할 일 행의 ✓·⋯ 가 셋째 줄로 떨어짐 — /today 에서 한 줄에 선다)와 G2-20(긴 사슬 이슈 상세가 42,601px — 「이전 기록 698건」 접이가 생겨 4,051px). 달라진 넷은 G1-15(홈 카드 들여쓰기는 /today 에서 풀렸고 인박스·알림은 그대로), G4-2(줄을 넘는 굵게는 풀렸고 인라인 코드는 그대로 샌다 — G4·G5 가 같은 사실을 둘로 적어 판정에서 합쳤다), F1-c(상세 옆칸 설정 시트에 상태 한 칸 저장이 생겨 4탭·스크롤 0), F2-a(상세에서 답하면 타임라인에 「결정 1건 답함」 줄이 선다 — 토스트는 여전히 없다). 못 본 일곱은 F1-a·F4-a·F5-a·F5-b·F5-c(이번 흐름이 그 길을 지나지 않았다)와 F3-a·F3-c(코드 읽기 흐름을 이번엔 걷지 않았고 눈 검토 묶음도 그 자리를 안 봤다)다. 3회차가 「이번 판」으로 구현한 F4-e·F4-f 둘도 흐름 F9 가 지나며 풀린 것을 확인했다(바 45px, 「열기」 44px).

그대로인 34 가운데 더 나빠진 것이 둘 있다. G4-18 의 /code 랜딩은 폰 문서가 3,320px 에서 5,028px 로(워크트리 행 29개가 접이 없이), G5-18 의 /live 는 워크트리 107개 중 0/0 행이 62개로 7,179px 다. G2-21 의 결정 전체 보기는 쪽 나누기 없이 257,404px(3회차의 2.4배)이다.

## 다음 판

이 판은 등록하지 않는다. 고칠 것 전부가 이 판의 산출물이라 티켓은 사용자가 표를 읽고 정한다(3회차 760.1 과 같은 결정 한 줄을 이슈 #1318 에 남긴다). 제안은 셋이다.

1. P1 다섯만 S 판 하나로 등록한다 — 전부 CSS·앵커 한 줄짜리라 한 세션 분량이다.
2. P1 다섯에 P2 의 S 스무 건을 더해 등록한다 — 3회차처럼 묶음별 구현 subagent 와 A/B 스윕이 필요한 크기다. SYS-D 는 기준(칩·세그먼트에 32px 을 줄지)을 먼저 정해야 한다.
3. 등록하지 않고 이 표에만 남긴다 — 기본값.

M 아홉(SYS-B·G6-9 와 P3 의 F7-c·F10-e·G3-8·G3-9·G5-2·G5-7·G6-11)은 어느 쪽이든 설계 결정이 섞여 있어 따로 판을 잡는다.

## 미확인·한계

- 접촉 인화는 phone t1~t4·dark t1~t3·desk t1~t2·mid t1 + land t1 만 싣는다. 그 아래는 묶음이 원본 타일을 열어 봤고, 타일 범위(폰 3,376px) 밖은 사본 콘솔 DOM 으로만 쟀다 — docs-page 의 `table.fit`(y≈21,829), 리포트 열람의 결정 흐름도 「열림」 글자(G2-13), live-file 의 md 플래그 문단, code-blob-wt 의 변경 표식(12×14, 다음 스윕에서 `#L<n>` 앵커로 찍을 것).
- 사본 콘솔의 AI 세션 하나는 턴이 0건이라 턴 UI 는 어느 레인에서도 못 봤다(G6-2 는 그 빈 화면 자체).
- 오류 화면 둘은 mid·land 를, DB 스키마는 dark·mid·land 를 찍지 않았다(3회차와 같은 레인 축소).
- 수치 `small` 은 전 레인 44px 기준이라 desk·mid 의 값은 부풀려 있다. 표에는 검토 묶음이 캡처로 확인한 것만 올렸고, 마우스 레인의 23~31px 조작부는 SYS-D 하나로 묶었다.
- 흐름 평가의 착지 스크롤·뒤로 가기 판정은 headless Chromium 기준이고, 라이브 8097 은 읽지도 쓰지도 않았다 — 감사는 전부 사본 콘솔(main c9e15ede2 = 이 워크트리 코드) 기준이다.
- 검토 묶음에는 Playwright 가 없어 추가 캡처를 못 찍었다. 캡처 밖은 DOM·코드로 판정했고 확신 칸에 medium 으로 적었다.

## 감사 표

### P1 — 매일 쓰는 첫 화면이거나 동작을 가림·막음 · 5건(S 5)

| # | 통증(실측) | 화면 | 축 | 개선안 · 코드 위치 | 난이도 | 확신 |
|---|---|---|---|---|---|---|
| SYS-A (=G1-1, G2-3, G3-1, G5-3, G6-8) | 「마킹 N」 고정 알약이 전 화면에서 본문 끝을 덮고(폰 왼쪽 아래 32px, 데스크톱 오른쪽 아래 행 메뉴 위), 1024 에서는 칼럼 밖에 홀로 선다 | now, today, delegate 외 51 | 폰 오탭 | ① coarse 에서 .markpill{min-height:44px}. ② body:has(.markpill){padding-bottom:calc(68px + 52px + safe)} 로 문서 끝을 알약 위로. ③ 자리를 FAB 와 한 묶음(오른쪽, FAB 위 또는 왼편)으로 옮기고 … · `shell.css:669-672, shell.css:1255, shell.css:56` | S | high |
| SYS-E (=G1-2, G5-1, G6-15) | 폰 글자 링크의 터치 보정(shell.css:1631)이 선택자 밖인 줄에서 14~17px 표적이 남는다 — 지금 「결정·머지·push 대기」, 맡길 거리 꼬리 링크, /live·커밋 파일 행 이름, 배치 「지난 결과」 링크 | now, delegate, live 외 5 | 폰 오탭 | 1631 선택자에 네 줄을 더해 같은 inline-block 패딩(≈27~29px, E3-24 절충)을 주고, 첫 화면 큐 링크 넷은 coarse 에서 padding:12px 3px(≥44). /live 처럼 링크가 하나뿐인 행은 2회차 I 의 a.row 관용구로 행 전체를 링크로(그… · `shell.css:1631, shell.css:2730` | S | high |
| G2-1 (=F10-a) | 이슈 목록 행에서 눌리는 곳이 제목 글자뿐이다 — 차례별 행은 높이 15px, 상태별 행은 15~35px | issues, issues-list, issues-done 외 4 | 폰 오탭 | `.wf-row{position:relative}` + `.wf-t>a::after{content:'';position:absolute;inset:0}` 로 행 전체를 상세 링크로 넓히고 `.wf-a{position:relative;z-index:1}` 로 단추를 위에 둔다(상태별 `… · `flow_view.py:247-249, shell.css:2606, issues.py` | S | high |
| G3-2 | 머지 큐 머리 카드의 「승인 대기로」·「콘솔이 직접 push」·「지금 처리」 단추가 터치 화면에서 30px 높이다 — 44px 바닥을 화면 CSS 가 덮어쓴다 | merge, merge-all | 폰 오탭 | shell.css:2697 을 `@media (pointer:fine)` 안으로 옮기거나 바로 아래에 `@media (pointer:coarse){.mq-status .btn.sm,.mq-wait .btn.sm{min-height:44px;padding:5px 11px}}` 한 줄을 … · `shell.css:2697, shell.css:1671, merge_queue.py:845` | S | high |
| F6-a | 멈춤 행 「이어 실행」이 상세 맨 위에 내려놓고 발사 폼은 1,153px 아래 | /, /issues/<id>#sessionchat | 흐름 | 패널 없을 때도 작성기에 id=sessionchat 앵커 + 탭 켠 뒤 scrollIntoView, 또는 cut·next 처럼 POST 한 번의 이어 실행 · `issues.py:3201-3207, now_view.py:133-134` | S | high |

### P2 — 보이지만 견딜 만함 · 22건(S 20 M 2)

| # | 통증(실측) | 화면 | 축 | 개선안 · 코드 위치 | 난이도 | 확신 |
|---|---|---|---|---|---|---|
| SYS-B (=G1-6, G2-7, G3-7) | 맨 URL 이 어디서도 링크가 아니다 — 이슈 본문(markdown)·결정 본문과 답·채팅 말풍선·알림 상세줄 | chat-space, issue-1316, issue-1313 외 7 | 폼 마찰 | ui.py 에 link_urls(escaped_html) 도우미 하나(https?://[^\s<")]+ → <a target=_blank rel=noopener>, 꼬리 )·. 제외)를 두고 mdrender.md_html(코드·기존 링크 밖)·decisions.py 두 자리·chat.… · `mdrender.py:19, ui.py, decisions.py:564` | M | high |
| SYS-D (=G1-4, G2-18, G5-5) | 데스크톱 32px 바닥(#1077) 아래 조작부가 화면마다 남아 있다 — .btn.sm 28px, 차례별 행 메뉴 ⋯ 28px, 「확정」 26px, 「기록 고치기」 22px, 코드 세그먼트·관전 띠·칩 23~27px | assist, memo-detail, confirm 외 18 | 폰 오탭 | 결정 하나가 먼저다 — 칩·세그먼트도 「버튼」으로 보고 32 를 줄지(그러면 2229 블록에 .btn.sm,.rowmenu>summary,.vform button,.logedit,.acts .seg a,.lvchip,.lvbadge,.chip{min-height:32px} 한 규칙 +… · `shell.css:2234, shell.css:2772, shell.css:2625` | S | medium |
| SYS-F (=G4-1, G5-8, G6-4, G2-11) | 폰 머리 띠의 부제(.sub)가 제목이 길면 2~4줄로 갈려 이름이 하이픈 중간에서 끊기고 띠 높이가 흔들린다 — 코드 파일·범위·단축키·이슈 목록 | code-blob-png, code-blob-wt, code-blob-csv 외 12 | 눈 결함 | coarse 에서 .top h1{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap} 로 제목이 양보하고 .sub{flex:0 1 auto;white-space:nowrap;overflow:hidden;text-… · `shell.css:73, ui.py:1288, keys_page.py:176` | S | high |
| G2-4 | 폰 상태 칩 줄이 가로 스크롤인데 켜진 칩을 화면 안으로 안 끌어온다 — 병합 모드가 켜졌는지 화면이 안 말한다 | issues-merge, issues-expand, issues-list 외 2 | 내비 | 렌더 뒤 한 줄: `document.querySelectorAll('.chips.scrollx .chip.on').forEach(c=>c.scrollIntoView({inline:'center',block:'nearest'}))` (또는 서버에서 켜진 칩을 「전체」 바로 뒤로 옮김).… · `issues.py:1113-1116, shell.css:914-917` | S | high |
| G2-5 | 타임라인 「결정 필요 N건」 접이 줄이 폰에서 물음 8자·답 8자로 잘리고, 데스크톱도 물음을 38% 폭에서 자른다 | issue-1313, issue-1315, issue-1313-edit 외 1 | 눈 결함 | ≤767px: summary 를 두 줄 격자(1행 번호+물음 2줄 clamp, 2행 답 들여쓰기 52px)로. ≥768px: 물음 칸을 `minmax(0,auto)` 상한 60% 로 넓히고 답 칸은 남는 폭. 둘 다 `-webkit-line-clamp:2` 로 한 줄 말줄임 대신 두 … · `shell.css:2483` | S | high |
| G2-6 | 폰 로그 한 줄에서 글은 12~14자, 메타(「· CLI 329618e7 17:03 ▶」)가 줄의 절반이다 | issue-1313, issue-862, issue-1316 외 2 | 정보 위계 | ≤767px: `.w` 를 둘째 줄로(`display:block;margin:2px 0 0`), `.tsum` 은 `-webkit-line-clamp:2`; 해시(CLI 329618e7)는 폰에서 생략하고 펼침에서 보인다. 단위 테스트: 폰 미디어 블록에 `.tli .w{display… · `shell.css:2464` | S | high |
| G2-9 | 첨부 카드의 유일한 단추가 빨간 「삭제」(44×44)이고 내려받기는 13px 글자 링크(67×29)다 | issue-1072 | 폰 오탭 | 내려받기를 `.btn.sm`(아이콘+글자) 주 단추로 올리고 삭제는 ghost 아이콘(`.btn.sm.ghost`)으로 내리거나 행 메뉴(⋯)에 넣는다. 단위 테스트: 첨부 행 html 에 `btn` 가 두 개이고 danger 가 ghost 다. · `issue_file.py:557, issue_file.py:579-584` | S | high |
| G2-19 | 차례별 폰 행 제목이 한 줄 말줄임이라 35행 중 대부분이 20자쯤에서 잘린다 — 상태별 행은 2~3줄로 다 보인다 | issues | 눈 결함 | ≤767px 에서 `.wf-t{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}`. 단위 테스트: 폰 미디어 블록에 `.wf-t` line-clamp. · `shell.css:2610` | S | high |
| G3-3 | 승인된 머지 카드의 두 동작이 두 줄 양 끝으로 갈린다 — 「지금 처리」는 대기 글줄 안 왼쪽, 「취소」는 따로 오른쪽 아래 — 사이에 빈 띠가 남는다 | merge, merge-all | 눈 결함 | approved 분기에서 「지금 처리」를 `.btns.end` 행으로 옮겨 `[취소(ghost)] [▶ 지금 처리]` 한 줄로 두고, `_wait_html` 은 글만 낸다(kick 이 True 면 단추 HTML 을 반환값 둘째로 돌려 btns 에 합친다). 폰은 둘 다 44px·간격 … · `merge_queue.py:764-775, merge_queue.py:613-616` | S | high |
| G3-4 | 폰 달력 칸의 일감 블록이 「✓ #1…」로 잘려 번호도 제목도 안 읽힌다 — 39px 칩에 ✓·공백·4자리 번호가 안 들어간다 | calendar, calendar-month | 눈 결함 | 같은 폰 규칙에 `.calgrid .ev .g{display:none}` 과 `.calgrid .ev .n{margin-left:0}` 을 더한다 — 완료 상태는 이미 왼쪽 색 띠와 취소선(ev-done)이 말한다. 「#1041」 9.6px ≈ 28px 로 들어간다. 더 줄여야 하면 … · `calendar_page.py:400-404, calendar_page.py:386` | S | high |
| G4-2 (=G5-9) | 폰 세로에서 코드 검색의 붙박이 띠(검색 칸 + 토글 넷 + 범위)가 화면 위 약 180px 를 늘 차지한다 | code-search-q, code-search-empty | 정보 위계 | coarse 에서 `.codebar.codefind{position:static}` 로 폼의 붙박이를 풀고 `.codefind .cb-main{position:sticky;top:0;z-index:5;background:var(--bg);padding:8px 0}` 로 검색 칸 줄만 … · `shell.css:1760` | S | high |
| G4-3 | 가로로 넘치는 표(csv 표·md 표)가 끝 열을 잘라 보이는데 더 있다는 표시가 없다 | code-blob-csv, code-blob-md | 눈 결함 | `.tablewrap,.md .mdt` 에 스크롤 그림자 한 벌을 준다: `background:linear-gradient(90deg,var(--surface) 30%,transparent),linear-gradient(90deg,transparent,var(--surface) 70%… · `codeview.py:2054, shell.css:1968, shell.css:1000` | S | high |
| G6-2 | AI 세션 상세가 턴 0건이면 머리 카드 아래가 그냥 비어 있다 — 머리는 「2턴」이라 하는데 왜 안 보이는지 말이 없다 | ai-session | 빈/오류 | `if not turns:` 갈래를 더해 ui.alert(「턴 기록이 없다」, f"세션 머리는 {message_count}턴인데 로그가 비었다 — mangru 가 아직 수집 전이거나 로그 파일이 빠졌다", 「테일 켜기로 새 턴을 기다리거나 새로고침」) 을 #turns 앞에 낸다. 머리… · `ai_sessions.py:992-1016` | S | high |
| G6-9 | 설정 폼의 「저장」 이 폰 3,031px 문서의 맨 끝 한 곳뿐이다 — 첫 화면의 스위치를 바꾸고 여섯 화면을 내려가야 저장된다 | settings | 폼 마찰 | 폰(1023px 이하)에서 저장 단추 카드를 `position:sticky;bottom:calc(하단 탭 높이+8px)` 로 띄워 어느 칸에서든 보이게 하고, 값이 바뀌면(input 이벤트) 단추 라벨을 「저장 — 바뀐 칸 N」 으로 바꾼다. 또는 카드마다 저장 폼으로 쪼갠다(설계 결… · `settings_page.py:142-143` | M | medium |
| F10-b | 상세에서 하단 탭 「작업」 재탭이 목록이 아니라 그룹 시트 | /issues/<id> | 흐름 | 뿌리 아닌 화면에서 켜진 탭은 뿌리로 이동, 뿌리에서만 시트; 또는 상세 머리에 ← 목록 · `sheet.js:566-569, ui.py:844-852` | S | high |
| F10-c | 진행으로 바꿔도 토스트 없고 차례별 보기에선 바뀐 것이 안 보임 | /issues/<id>, /issues | 흐름 | doing 이면 끝남으로 접지 않거나 행에 상태 알약, 저장 뒤 ?saved= 토스트 · `flow.py:286-296, issues.py:4327-4360` | S | high |
| F6-b | 결정에 답한 뒤 토스트 없이 해시 없는 상세로 복귀 | /issues/<id>#idec | 흐름 | ?answered=<did> 토스트(되돌리기 링크 포함) 또는 답한 줄 앵커로 302 · `decisions.py:112-152, console.py:4957` | S | medium |
| F7-a | 한 건 맡기기 실패가 12px 한 줄·80×14 링크·까닭 없음·HTTP 502 | /delegate | 흐름 | 44px 오류 줄에 alert 본문과 「다시」 단추, 발사 거절은 200/409 로 · `delegate.js:30-33, delegate_view.py:547-551` | S | high |
| F7-b | 묶기 실패 화면의 까닭이 「발사 실패」 넉 자, 다시 띄우기는 같은 화면 반복 | /delegate/bundle, /delegate/bundle/<bid>/launch | 흐름 | 발사 실패 상세(rc·호스트) 싣고, 같은 실패 반복 시 설정·세션 목록 점검으로 말 바꾸기 · `delegate_view.py:596-636` | S | high |
| F9-a | 리포트 바 복귀 링크 92×30 | /issues/<id>/report/<rid> | 버튼 크기 | 링크 min-height 44 또는 바 오른쪽 절반을 링크로 · `issue_report.py:513-519` | S | high |
| F9-b | 바 링크가 이슈 맨 위에 착지, 리포트 카드는 1,004px 아래 | /issues/<id>/report/<rid>, /issues/<id> | 흐름 | #report<rid> 앵커 + 행 강조 · `issue_report.py:566` | S | high |
| F9-c | 카드 「열기」 새 탭 → 바 링크가 이슈를 또 열어 탭 2개(F4-b 그대로) | /issues/<id>, /issues/<id>/report/<rid> | 흐름 | opener 있으면 「이 탭 닫기」, 또는 같은 탭 열기 · `issue_report.py:663-664` | S | high |

### P3 — 다듬기·드문 화면 · 48건(S 41 M 7)

| # | 통증(실측) | 화면 | 축 | 개선안 · 코드 위치 | 난이도 | 확신 |
|---|---|---|---|---|---|---|
| SYS-C (=G1-3, G2-2, G3-10, G6-14) | 10.5~10.9px 글자가 여섯 자리에 남아 있다 — 지금 타일 설명·일별 처리와 비용 차트 x축·채팅 방 종류 칩·이슈 없음 알약·간트와 로드맵 눈금·월 달력 날짜 | now, today, chat 외 7 | 눈 결함 | 일곱 자리를 11.5~12px 로 올린다(지금 타일은 2711 줄을 지워 기본 11px, .free 는 12px/16px, 눈금 셋은 .72rem). .dnum 은 폰에서 padding 으로 24px 표적. 그물: 스윕 tinyText(<11px) 0건. · `shell.css:2711, shell.css:1048, chat_ui.py:74` | S | high |
| G1-5 | 메일 행 보낸이가 From 헤더 원문 그대로다 — 따옴표·홑따옴표가 화면에 남는다 | assist | 눈 결함 | `email.utils.parseaddr(frm)` 로 (이름, 주소)를 나눠 이름의 둘러싼 따옴표를 벗기고 `이름 · 주소`(주소는 muted, 좁으면 ellipsis)로 낸다. 이름이 없으면 주소만. 그물: `"인스웨이브" <a@b>` → `인스웨이브 · a@b` 단위 테스트. · `assist.py:134, assist.py:597` | S | high |
| G1-7 | 대화 카드 제목이 방 이름 대신 원문 ID `spaces/004Kn8AAAAE` 다 — label 없는 주소로 들어오면 | chat-space | 눈 결함 | label 이 비면 목록 조각이 이미 가진 공간 목록(chat.py:437-442 가 그리는 캐시)에서 space ID 로 이름을 찾아 제목에 쓰고, 그래도 없으면 「이름 모름 · spaces/…」 로 낸다. 그물: `?space=` 만으로 열 때 제목 == 목록 이름 단위 테스트. · `chat.py:542, chat.py:366` | S | medium |
| G1-8 | 방 목록 행이 「DM: 이름 <주소>」 + 「DM」 칩으로 같은 말을 두 번 하고, 데스크톱 300px 칸에서는 그 때문에 이름까지 잘린다 | chat, chat-space | 눈 결함 | 행을 그릴 때 kind 가 DM 이면 앞의 `DM: ` 을 떼고, `<주소>` 는 `title` 속성으로 내려 이름만 굵게 낸다(이름이 `users/…` 원문이면 그대로 — 2회차 기록대로 데이터). 그물: 렌더 단위 테스트 — DM 행에 「DM:」 글자 0건, 칩 1건. · `chat.py:437-442` | S | medium |
| G1-9 | 대화 카드의 두 입력칸(범위 찾기·이슈 #)이 옆 44px 단추보다 낮아 줄이 어긋난다 | chat-space | 눈 결함 | chat_ui.py 의 coarse 블록(:102 근처)에 `.chat-search .chat-q,.chat-bar input[name=issue]{min-height:44px}` 를 더한다. 그물: 폰 스윕 smallList 에 chat-q·chat-bar input 0건. · `chat_ui.py:93, shell.css:1671` | S | high |
| G1-10 | 「맡길 거리」 머리 줄에 맨 숫자 「53」 이 단위 없이 아이콘 옆에 선다 | delegate | 눈 결함 | `subtitle=f"대기 {total}건"` 으로 바꾸고 web/delegate.js 의 data-total 갱신도 같은 문구를 쓰게 한다. 그물: 렌더 단위 테스트에 「대기 N건」 문자열. · `delegate_view.py:398` | S | high |
| G1-11 | 검색 도움말 줄이 폰에서 낱말 가운데를 끊는다 — 「"…" 정 / 확 · 파일:줄」 | search, search-q, search-q-file | 눈 결함 | 쌍마다 `<span class="nowrap">`(white-space:nowrap)로 감싸 줄바꿈이 「·」 사이에만 떨어지게 하거나 그 p 에 `word-break:keep-all` 을 준다. 그물: 렌더에 `정확` 이 한 span 안. · `search.py:874-875, shell.css:135` | S | high |
| G1-12 | 파일 탭의 긴 파일 이름이 임의 글자에서 꺾인다 — `…result_history.sq` / `l` | search-q-file, search-q | 눈 결함 | search.py 파일 행 이름에 `_`·`-`·`.` 뒤마다 `<wbr>` 를 넣어 `history.<wbr>sql` 처럼 경계에서 접히게 하거나, 이름을 한 줄 ellipsis 로 두고 전체 이름을 `title` 에 싣는다. 그물: 렌더 단위 테스트 — 이름의 `_` 뒤 `<wbr… · `shell.css:143, shell.css:460` | S | high |
| G1-13 | 없는 주소 화면의 다음 길이 「오늘로」 인데 `/` 로 간다 — `/` 는 이제 「지금」 이다 | err-404 | 빈/오류 | 문구·아이콘을 「◎ 지금으로」 로 바꾸거나 href 를 `/today` 로 맞춘다(첫 화면이 `/` 이므로 전자 권장). 그물: not_found_page 단위 테스트의 기대 문자열. · `ui.py:1522` | S | high |
| G1-14 | hard op 확인 카드가 무엇을 실행하는지 말하지 않는다 — 빈 카드에 「정말 실행: ntfy-restart」 단추만 | confirm | 빈/오류 | 카드 머리에 op 의 사람 말 설명(spec 에 label/desc 가 있으면 그것, 없으면 `name`) 한 줄과 대상(target) 을 왼쪽에 두고 단추는 「ntfy 재시작」 처럼 동작 이름으로. 그물: handle_confirm 렌더에 설명 줄 포함 단위 테스트. · `console.py:2376-2384` | S | medium |
| G2-8 | 메일에서 온 이슈 머리에 Message-ID 원문 「mail:<CAGH…(Message-ID 원문 70자)>」이 링크 글자로 3줄 나온다 | issue-1072 | 눈 결함 | source_url 이 `mail:` 로 시작하면 글자를 「메일 원본」(보낸이·날짜 있으면 「백운학 10-14 메일」)로 하고 Message-ID 는 `title` 속성에. 단위 테스트: `_source_html` 출력에 `<CAG` 가 글자로 없다. · `issues.py:233-234` | S | high |
| G2-10 | 회차 카드 「리포트가 말한 파일」이 절대 경로 원문이라 폰에서 파일 5개가 8줄이다 | issue-1313, issue-1313-edit, issue-1313-editlog | 눈 결함 | 행들의 공통 접두어(`~/git/<repo>/.worktrees/<wt>/`)를 떼고 저장소 상대 경로로, 폰(≤767)은 파일명만 보이고 전체는 title. 단위 테스트: 같은 워크트리 경로 3개 → 접두어 0회. · `verdict.py:257, verdict.py:75` | S | high |
| G2-12 | 리포트 열람의 세로로 긴 캡처(114×1600)가 46px 폭·640px 높이 띠로 그려져 한 화면을 먹고 읽을 수 없다 | issue-report-1204 | 눈 결함 | 썸네일은 같은 파일의 `.gal-th img`(aspect-ratio:4/3;object-fit:cover;object-position:top) 꼴로 잘라 보이고 전체는 팝오버에서(이미 있음). 세로 긴 그림엔 「전체 1600px — 눌러서」 꼬리표. 단위 테스트: `.pv-shot … · `diff_report.py:2162` | S | high |
| G2-13 | 결정 흐름도의 「열림」 11px 주황 글자가 흰 바탕에서 3.56:1 — AA(4.5) 미달 | issue-report-1204 | 다크 | 글자용 토큰을 따로(`--dg-open-ink:#c2410c`, 흰 바탕 ≈5:1) 두거나 범례 글자를 12px·600 으로. 단위 테스트: 범례 text 의 fill 이 선 색 변수가 아니다. · `decision_graph.py:332` | S | medium |
| G2-14 | 가로 폰(844×390)에서 이슈 상세 첫 화면에 본문이 0줄 — 머리·제목 카드·고정 입력 줄·탭 띠가 390px 를 다 쓴다 | issue-1313, issue-1316, issue-862 외 4 | 중간 폭 | `@media (max-height:500px)` 에서 `.sc-dock .sc-form{position:static}`(본문 끝 세션 카드 옆)으로 내리고 `.markpill` 은 숨긴다. 단위 테스트: max-height 미디어 블록 존재. · `shell.css:2384, shell.css` | S | high |
| G2-15 | 사슬 펼침에서 부모가 그 구획에 없는 자식이 직전 행 밑으로 26px 들여써져 남의 자식처럼 보인다 | issues-expand | 눈 결함 | 부모가 같은 구획에 안 그려졌으면 depth 를 0 으로 내리고 크럼만 남긴다(한 줄 조건). 단위 테스트: 부모 미표시 자식 행에 `d1` 없음. · `issues.py:845-852, shell.css:492` | S | medium |
| G2-16 | 편집 폼 끝의 「삭제」가 「읽기로」 바로 아래 8~10px 에 같은 폭으로 쌓인다 | issue-1313-edit, issue-1313-editlog | 폰 오탭 | 삭제 폼을 `.btns.start`(왼쪽 끝)로 보내고 위 묶음과 `margin-top:20px`, 글자 단추 대신 ghost danger. 로그 편집도 같은 배치. 단위 테스트: edit html 에서 삭제 폼이 `btns start`. · `issues.py:3550-3566` | S | high |
| G2-17 | 편집 모드(?edit=1)에서도 오른쪽 「설정」 카드의 연필 9개가 살아 있어 같은 필드를 두 곳에서 고친다 | issue-1313-edit | 정보 위계 | edit=1 이면 설정 카드를 읽기 전용(연필 숨김)으로 그리거나 카드 자체를 접는다. 단위 테스트: edit html 에 `kvform` 0건. · `issues.py` | S | medium |
| G3-5 | 진단 탭의 액션 단추 넷(병합·사슬로·서로 다른 일·에픽 사슬화)이 클래스 없는 맨 <button> 이라 브라우저 기본 모양이고, 다크에서는 밝은 회색 상자로 뜬다 | plan-scan | 눈 결함 | 두 곳에 `class="btn ghost sm"` 을 주고(병합은 `btn sm`), 라디오 묶음은 `label.chip` 관용구로 감싼다. 시험 1개: /plan?tab=scan 응답에 class 없는 `<button` 0건. · `plan.py:1109, plan.py:1183, shell.css:867` | S | high |
| G3-6 | 프로젝트 상세 「최근 활동」이 로그 전문을 600 굵기 제목 글꼴로 상한 없이 그린다 — 7항 로그 하나가 폰 530px 굵은 글 벽이다 | project-detail | 정보 위계 | 행을 「종류·첫 절(— 앞)」만 `.row-name`, 나머지는 `.row-detail`(400) 로 나누고 `.row-detail` 에 `display:-webkit-box;-webkit-line-clamp:3;overflow:hidden` 을 준다(전문은 이슈 링크가 연다). 또는… · `projects.py:627-631, shell.css:460` | S | high |
| G3-8 | 폰 달력 머리 카드가 꽉 찬 파란 단추 10개(◀ ▶ − + ⟲ 업무 개인 이슈 완료 + 월/주/일)로 195px 를 먹고, 켜짐 토글과 동작 단추가 같은 모양이다 | calendar, calendar-month, calendar-day | 눈 결함 | 소스 알약을 `chip` 관용구(켜짐 = 테두리+연한 accent 바탕, aria-pressed)로 바꾸고, − + ⟲ 는 `btn ghost` 로 내려 꽉 찬 파랑은 ◀ ▶(이동) 둘만 남긴다. 폰 (max-width:767px) 에서는 − + ⟲ 와 소스 알약을 한 줄(가로 스크롤… · `calendar_page.py:1033, calendar_page.py:1092, ui.py:496-498` | M | medium |
| G3-9 | 스키마 탭의 테이블 87개가 1280 에서도 230px 폭 두 칸 표 한 줄로 서서 문서가 2,347px 다 | db-schema | 정보 위계 | 표 대신 `<ul class="rows">` 행(이름 링크 + 행수)으로 그리고 1180px+ 에서 `column-count:3;column-gap:24px` 를 준다(polyfill 없이 CSS 한 줄). 또는 표 위에 이름 필터 input 하나(기존 `.searchbar` 관용구)… · `db_page.py, db_page.py:61` | M | medium |
| G4-4 | 검색 히트 줄이 줄마다 따로 가로 스크롤되어 오른쪽이 글자 중간에서 잘린다 | code-search-q | 눈 결함 | coarse 에서는 `.hit{white-space:pre-wrap;overflow-wrap:anywhere;overflow-x:visible}` 로 줄을 접는다(`.hit .ln` 의 sticky 는 그대로 두어도 무해). 마우스 레인은 `.hit{mask-image:linear-g… · `shell.css:1874, codeview.py:2065` | S | medium |
| G4-5 | 미커밋 카드 머리의 「관전 화면」 링크가 폰에서 82×22px 다 | code-changes | 폰 오탭 | web/shell.css:1631 의 선택자에 `.card-head>a:not([class])` 를 더해 같은 inline-block+6px 절충을 받게 하거나(29px), 카드 머리 단추 꼴(`class="btn sm"`, coarse 44px)로 바꾼다. 단위 테스트: 폰 레인 `… · `codeview.py:1584, shell.css:91, shell.css:1631` | S | high |
| G4-6 | 이미지 파일 화면이 픽셀 크기를 안 알려 준다 — 메타는 바이트뿐 | code-blob-png | 정보 위계 | image 갈래에서 PNG IHDR(16~24 바이트)·JPEG SOF·GIF 머리에서 폭×높이를 읽어 메타에 「 · 192×192」 를 더한다(stdlib 만으로 20줄). 못 읽는 형식은 생략. 단위 테스트: 192px PNG 픽스처로 메타 문자열 확인. · `codeview.py:2216, codeview.py:1810` | S | medium |
| G5-2 | 1180px+ 코드 화면에서 「코멘트 0」 바구니 알약과 「마킹 2」 알약이 오른쪽 아래에 겹쳐 서서 코드 줄 끝 80px 를 가린다 — 담긴 게 0건이어도 늘 뜬다 | code-blame, code-diff, code-diff-side 외 3 | 눈 결함 | ① 1180px 블록에서 바구니를 레일 하단(레일과 같은 문턱이라 자연스럽다)으로 옮기거나, 최소한 `.card .code,.card .diff{padding-right:96px}` 로 알약 자리를 비워 둔다. ② 담긴 곳 0·대기 0 이면 토글을 숨기고 첫 `c`(담기)나 줄 선택 … · `shell.css:2192, shell.css:1255, tray.js:126` | M | medium |
| G5-4 | 「지금 편집 중」 빈 상태 문장이 폰에서 마지막 한 글자 「다」만 둘째 줄에 홀로 떨어진다 | live-wt-view | 눈 결함 | `.empty{text-wrap:balance}` 한 줄(지원 브라우저에서 두 줄을 고르게 나눈다)을 더하고, 문장도 「미커밋 변경이 없다 — 커밋된 변경은 「이 판 전체」에」 처럼 한 어절 줄여 폰에서 한 줄로 두는 쪽이 확실하다. 그물: 렌더 문자열 길이 단언. · `livediff.py:1700, shell.css:900` | S | high |
| G5-6 | 미커밋 새 파일의 작업 트리 diff 머리에 선택지가 하나뿐인 「코드」 세그먼트 토글이 테두리 상자로 선다 | code-wtdiff | 눈 결함 | codeview.py:1813 조건을 `textual and len(view) > 1` 로 좁히고, 한 항목이면 아무것도 내지 않는다(G4-13 과 같은 처리). 그물: 새 파일 wtdiff 머리 렌더에 `class="seg"` 없음 단언. · `codeview.py:1773, codeview.py:1813` | S | high |
| G5-7 | 커밋 화면이 같은 파일 이름을 두 번 나열한다 — 「파일 N」 카드의 행 뒤에 같은 N개의 접힌 diff 머리가 다시 온다 | git-merge, git-commit, git-range | 정보 위계 | 목록 하나로 합친다 — 파일 행 자체를 접이의 summary 로 쓰고(상태 알약 · 이름 · ±수 · code-server 링크를 summary 안에, blob 링크는 이름 글자에) 펼치면 그 자리에서 diff 가 열리게 한다. 커밋 전체 diff 가 큰 경우의 lazy 로드는 지금 … · `gitlog.py:299-301, gitlog.py:334` | M | medium |
| G5-10 | 없는 워크트리 404 에 「자동 갱신 준비」 알약이 떠서 기다리면 생길 것처럼 읽힌다 | live-404 | 빈/오류 | gone 분기에서는 알약을 빼고 「워크트리 전체」 링크만(또는 「목록으로」 버튼 하나) 둔다. 그물: gone 렌더에 「자동 갱신」 없음 단언. · `livediff.py:2052-2056, livediff.py:1322` | S | medium |
| G6-3 | AI 세션 머리 카드 제목이 폰에서 말줄임되고 전문을 볼 곳이 없다 — 복귀 링크도 「…」 로 잘려 둘 다 반쪽이다 | ai-session | 눈 결함 | 회의록 상세(meetings.py:1297)와 같은 `card-title wrap`(web/shell.css:134) 관용구로 바꿔 두세 줄로 접히게 한다. 카드 제목이 전문을 보이면 복귀 링크의 말줄임은 그대로 둬도 된다 · `ai_sessions.py:1009, shell.css:129` | S | high |
| G6-5 | 배치 타일 제목이 1280 세 칸 격자에서 말줄임된다 — 27개 중 3개가 「…」 로 잘려 어느 잡인지 호버해야 안다 | batch | 눈 결함 | .bt-name 을 같은 타일의 .bt-last(web/shell.css:2295) 와 같은 두 줄 클램프(`display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;white-space:normal`)로 바꾼다. ti… · `shell.css:2282, batch.py:3576` | S | high |
| G6-6 | 꺼진 잡 13개가 「꺼짐」 옆에 「⚠ 자동 발사 안 함」 을 또 달고 있는데, 그 알약이 뜻하는 「카탈로그에 없다」 는 어디에도 안 적혀 있다 | batch | 정보 위계 | 문구를 「카탈로그 밖」 으로 바꾸고 ui.tip("카탈로그에 없는 잡 — 켜도 예정 시각에 안 띄운다") 을 단다. 꺼짐 타일에서는 알약을 .bt-last 줄의 회색 한 마디(「켜도 카탈로그 밖이라 안 뜬다」)로 내리면 켜진 쪽 경고만 눈에 띈다. 렌더 단언 하나 · `batch.py:3525-3528` | S | medium |
| G6-7 | 회의록 상세 머리의 「삭제」 가 「재정리」 와 6px 간격으로 붙어 있다 — confirm 한 겹이 있어 치명적이진 않다 | meeting-detail | 폰 오탭 | `@media (pointer:coarse){.card-acts .btn.danger{margin-left:6px}}` 한 줄로 터치에서만 파괴 단추 앞 간격을 12px 로 벌린다(단추 꼴 순서는 그대로). CSS 문자열 단언 · `meetings.py:1296-1306, shell.css:1676, meetings.py:1304` | S | high |
| G6-10 | 「이슈 정리자 우선순위 메모」 가 500자까지 받는 칸인데 한 줄짜리 input 이라 쓴 내용의 앞부분이 밀려 안 보인다 | settings | 폼 마찰 | settings_page._field 에 `s.max_len>80` 또는 Spec 플래그로 `<textarea rows=3>` 갈래를 하나 더하고(개행 금지는 서버 정규식이 그대로 거른다 — 저장 시 개행을 공백으로 접어 준다), 도움말 「한 줄」 은 「개행 없이」 로 바꾼다. 렌더 … · `defaults.py:249-252, settings_page.py:108-111` | S | medium |
| G6-11 | 브리핑 목록 행이 「날짜 · 개시/마감」 뿐이라 40행이 같은 모양이고, 머리는 「배치」 탭이 켜진 채 돌아갈 링크가 없다 | briefing-list | 정보 위계 | 행마다 저장 HTML 의 `p.s` 첫 문장을 읽어(또는 생성 시 옆에 .txt 로 남겨) row-detail 로 깔고, 카드 머리에 「배치 잡 「일일 브리핑 — 업무 개시·마감」 의 산출물 · ← 배치」 한 줄을 둔다. 저장본을 읽는 비용이 있어 생성기와 목록 둘을 손댄다 · `gscreens.py:360-375` | M | medium |
| G6-12 | Claude 계정 카드 머리에서 「esq-laptop 사용 중」 배지만 둘째 줄로 떨어진다 — 같은 뜻의 「이 머신 사용 중」 은 한 줄에 있다 | infra-claude | 눈 결함 | 「… 사용 중」 배지를 머리 줄에서 빼 이름 바로 아래 `.who` 줄(이메일 옆) 앞에 늘 두면 모든 카드가 같은 자리에 같은 정보를 보인다. 한 파일 한 곳 · `claude_usage_page.py:26-30` | S | medium |
| G6-13 | 「계정 등록」 안내 카드가 다섯 문단·명령 경로 여섯 개를 늘 펼친 채 폰 1.3 화면을 차지한다 | infra-claude | 정보 위계 | `<details class="fold-inline"><summary>계정 등록 방법 — 로그인 한 번·전환·다른 머신</summary>` 안에 넣고 첫 문장만 밖에 둔다. 명령은 공통 접두를 한 번만 쓰고 뒤에 `add <이름>`/`switch <이름>` 만 code 로 둔다. 한 … · `claude_usage_page.py:150-160` | S | high |
| F10-d | 상세 칩 줄이 가로 스크롤인데 끝이 그냥 잘림 | /issues/<id> | 텍스트 줄넘어감 | 오른쪽 페이드 마스크 또는 두 줄 · `issues.py, shell.css` | S | high |
| F10-e | 차례별 첫 로드 2.7초(상태별 1.3초) | /issues | 흐름 | 세션 상태 수집을 조각으로 늦추거나 캐시 · `미확인` | M | medium |
| F6-c | 복귀 착지에서 하단 탭이 navhide 로 숨어 「지금」을 바로 못 누름 | /issues/<id> | 흐름 | 새 문서 로드 직후 navhide 해제·lastY 재설정 · `sheet.js:370-375` | S | high |
| F6-d | 지금 카드 행 ⋯ 메뉴 손잡이 폭 40px | / | 버튼 크기 | summary 최소 폭 44 · `now_view.py:102-104` | S | high |
| F7-c | 묶기 시도마다 인박스 조각이 남고 맡길 거리에선 안 보임 | /delegate, /inbox | 흐름 | 확실한 실패면 조각 삭제 또는 같은 머리·번호 조각 재사용, 목록 끝 줄에 「만들다 만 묶음 N」 · `delegate_view.py:703-704` | M | high |
| F7-d | 실패 화면 단추 셋이 두 줄 두 층, 채움 단추는 다시 실패할 것 | /delegate/bundle | 버튼 배치 | 한 줄 [다시 띄우기][인박스에서 보기][맡길 거리로], 채움은 갈 곳에 · `delegate_view.py:497` | S | medium |
| F8-a | 「파일 올리기」 입구가 첨부 목록 맨 아래 | /issues/<id> | 버튼 배치 | 카드 머리 오른쪽에 올리기 단추 · `issue_file.py:587-589` | S | high |
| F8-b | 올리기 설명 칸 placeholder 가 264px 열에서 잘림 | /issues/<id> | 텍스트 줄넘어감 | 짧은 placeholder, 예시는 툴팁 · `issue_file.py:593` | S | high |
| F8-c | 첨부 「설명」 접이 손잡이 42×17(데스크톱)·42×44(폰), 저장 42×28 | /issues/<id> | 버튼 크기 | .btn sm ghost 꼴, 폰 최소 44×44 · `issue_file.py:538-539` | S | high |
| F9-d | 바의 이슈 제목 163px·리포트 제목 82px 말줄임 | /issues/<id>/report/<rid> | 텍스트 줄넘어감 | 좁은 폭에선 번호+리포트 제목만 · `issue_report.py:557-566` | S | high |

### 다른 몫·보류·기각 1건

| # | 통증(실측) | 화면 | 판정 |
|---|---|---|---|
| G6-1 | 저장 가이드 문서가 폰에서 가로로 181px 스크롤된다 — 「키·기본값·뜻·반영」 표가 .fit 이라 스크롤 상자 없이 553px 로 선다 | docs-page | 다른 몫 — EdgeSquare docs-src/template/shell.html 의 table.fit — 그쪽 저장소 이슈로 |

중복으로 합친 24건: F10-a → G2-1 · G5-9 → G4-2 · G1-1 → SYS-A · G2-3 → SYS-A · G3-1 → SYS-A · G5-3 → SYS-A · G6-8 → SYS-A · G1-6 → SYS-B · G2-7 → SYS-B · G3-7 → SYS-B · G1-3 → SYS-C · G2-2 → SYS-C · G3-10 → SYS-C · G6-14 → SYS-C · G1-4 → SYS-D · G2-18 → SYS-D · G5-5 → SYS-D · G1-2 → SYS-E · G5-1 → SYS-E · G6-15 → SYS-E · G4-1 → SYS-F · G5-8 → SYS-F · G6-4 → SYS-F · G2-11 → SYS-F

### 3회차 판 밖 M 47건의 지금 — still 34 · 미확인 7 · changed 4 · fixed 2

| 3회차 # | 통증(3회차 제목) | 화면 | 상태 | 근거 |
|---|---|---|---|---|
| G1-13 | 알림 행 굵은 제목이 같은 이슈 제목을 반복하고 구별 정보는 회색 셋째 줄에 묻힌다 | notifications, notifications-kind | still | G1: phone/notifications-kind-1.jpg~-4.jpg: 굵은 제목이 #1313 ×4, #1290 ×4, #1287 ×3, #1286 ×2, #1282 ×2, #1259 ×5 로 반복… |
| G1-14 | 데스크톱 홈 「오늘 할 일」 행에서 ✓·⋯ 가 셋째 줄 왼쪽(34px 들여)으로 떨어진다 | home | fixed | G1: desk/today-1.jpg 「오늘 할 일」 두 행: ✓(x=676)·⋯(x=722) 이 제목 오른쪽 끝 한 줄에 세로 가운데로 선다, 셋째 줄로 안 떨어진다(제목은 3줄). mid/today-… |
| G1-15 | 카드·`.rows` 관용구 이탈 3곳 — 홈 두 카드 행 12px 들여·짧은 구분선, 조각 상세 빈 머리 띠, 알림 목록은 카드 없이 바탕에 | home, inbox-idea, notifications 외 1 | changed | G1: ① 홈 두 카드 들여쓰기는 /today 에서 풀렸다 — phone/today-1.jpg 「나를 기다리는 것」 링크 x=23 = 카드 제목 x, desk/today-1.jpg x=281 정렬. ② … |
| G1-17 | 목록 행에서 링크가 글자뿐이라 폰 탭 영역이 높이 15~22px 다 | inbox, assist, memo-detail | still | G1: metrics phone smallList: inbox div.row>a 「test」 24×22 · 「관제소 화면 마킹 3건」 133×22(phone/inbox-1.jpg); assist div.… |
| G1-20 | 메모 정리본이 액션 아이템을 카드와 본문에 두 번 싣고 `[ ]` 원문을 그대로 낸다 | memo-detail | still | G1: phone/memo-detail-1.jpg·-2.jpg: 「액션 아이템 → 이슈 4건」 카드 아래 정리본 `## 액션 아이템` 절에 같은 4항목이 `• [ ] 설치를 위한 고객사 방문 준비하기` … |
| G1-22 | 대상 없음 화면 3종(이슈·열기·일정)이 모양이 제각각이고 다음 길이 없다 | err-issue-404, o-404, calendar-event-missing | still | G1: o-404 만 이 묶음 — phone/o-404-1.jpg·desk/o-404-1.jpg: 카드 「그런 워크트리가 없다: no-such-slug」 한 줄, 다음 길 링크 0, 하단 탭 무점등. (… / G2: err-issue-404 phone·dark·desk t1: 「없는 이슈다」 회색 가운… |
| G2-2 | 「완료」 필터 목록에 최근 완료 200건이 다 나오지 않는다. 정렬과 다른 기준으로 200건을 먼저 자르고 잘렸다는 표시도 없다 | issues-done, issues | still | G2: issues-done phone t1·desk t1 카드 알약 「200」, 잘림 고지·더 보기 없음. 완료순 교정 여부는 캡처로 판정 불가(tracker.py:2018 list_issues 시그니… |
| G2-3 | 태그 접이의 첫 6칸이 알파벳순이라 거의 안 쓰는 태그가 차지한다. 필터가 켜지면 칩 벽이 목록을 첫 화면 밖으로 민다 | issues-tag, issues-owner-none | still | G2: issues-tag phone t1~t3 전부 칩, 결과 카드 「이슈 3」은 t4 중간(y≈2,950). 늘 보이는 6칸 #143·#CI·#EdgeSquare·#고객사A·#고객사B·#고객사C 알파… |
| G2-11 | 병합 모드에서 22×22 체크박스만 눌린다. 행의 대부분인 제목 링크를 누르면 상세로 나가 고른 것이 사라진다 | issues-merge | still | G2: issues-merge phone t1~t4: 22×22 체크박스만 표적(metrics div.row>input ×14), 제목은 309px 링크, 선택 수 표시·제출 단추 타일 안에 없음. de… |
| G2-20 | 긴 사슬 이슈의 상세가 폰에서 42,601px이다. 회차 카드 9개가 늘 다 펼쳐져 있어 댓글 입력과 세션 카드가 맨 끝에 있다 | issue-717 | fixed | G2: issue-862(옛 717 종류): phone 문서 4,051px(전 42,601), 회차 카드 뒤 「이전 기록 698건」 접이(sheets/issue-862-phone.jpg t2, desk … |
| G2-21 | /decisions 전체·만료 보기가 페이지를 나누지 않고 전부 그린다 | decisions-all, decisions-expired | still | G3: 쪽 나누기 없음. metrics: decisions-all phone h=257,404(3회차 106,184 에서 2.4배)·desk 146,370, decisions-expired phone 1… |
| G3-4 | 달력은 업무·개인 알약이 켜져 있어도 구글 일정이 0건인데, 같은 주 로드맵 「외부 일정」에는 4건이 있다 — 화면은 이유를 말하지 않는다 | calendar, calendar-day, roadmap | still | G3: calendar phone t1~t2·desk t1~t2: 업무·개인 알약 켜짐인데 10.26~11.01 시간 그리드에 ◆ 일정 0건(DOM 도 `.ev` 54 = 완료 42 + 미지정 12). … |
| G3-16 | 브리프 읽기 칸(46vh 스크롤 상자)이 넘쳐도 단서가 없다 — 데스크톱은 글줄을 반쯤 자르고, 폰은 문단이 끝난 것처럼 보인다 | project-detail | still | G3: project-detail desk t1(y 690 부근) 「최근 결정 • 기존 554건의 출처는 소급 복원하지 않는다…」 글줄이 반 잘린 채 「전문 편집」 단추에 닿는다. phone t1 은 「… |
| G3-17 | 로드맵 레인 13장 중 11장이 「미완 0건 · 빈 트랙 · 다음 (없음)」인데 다른 레인과 같은 크기로 선다 | roadmap | still | G3: roadmap phone t1~t3·desk t1~t3: 레인 12장 가운데 일감 있는 것은 고객사 A 차세대(미완 1건) 하나, 11장은 「미완 0건 · → 다음 (없음)」 같은 크기(폰 장당… |
| G3-18 | 머지 큐 「전부 보기」가 528건을 한 장에 그린다 — 폰 117,994px 인데 상단에 전부 보기 상태 표시도 되돌림 링크도 없다 | merge-all | still | G3: merge-all phone t1·desk t1 첫 화면이 /merge 와 같고 「이력 전부」 표시·「최근만 보기」 없음. metrics phone h=183,213(3회차 117,994 에서 증… |
| G3-19 | 최근 처리 목록이 같은 이슈를 닫힘·머지·리포트마다 두 줄짜리 굵은 제목으로 되풀이한다 | recent, recent-7 | still | G3: recent/recent-7 phone t1~t4: #1313 이 머지·닫힘·머지·리포트 4행, #1309 3행, #1311 3행, #1277 3행, #1307 3행 — 같은 2줄 굵은 제목 반복… |
| G3-23 | 가로 844×390 첫 화면을 머리 카드가 먹는다 — 달력 그리드는 68px, 로드맵 레인은 0장만 보인다 | calendar, calendar-month, calendar-day 외 1 | still | G3: calendar-month land t1(sheets/calendar-month-mid.jpg 아래 칸): 머리 카드가 y 1020~1150, 그리드 머리 y≈1205, 하단 탭 y≈1290 — … |
| G4-2 | md 렌더가 원문의 줄바꿈을 강제 줄바꿈으로 옮겨 문단이 들쭉날쭉 끊기고, 줄을 넘는 **굵게** 가 기호째 드러난다 | code-blob-md | changed | 판정 — G4·G5 가 같은 사실을 둘로 적었다 — 줄을 넘는 굵게는 풀렸고(mdrender.py:150 문단 합침, md=0) 줄을 넘는 인라인 코드(`…`)는 그대로 샌다(mdrender.py:15 _MD_CODE_RE 가 \n 을 막음, live-file md=3) · 원문 줄 끝 강제 <br> … |
| G4-3 | md 렌더의 상대 링크가 [`docs/x.md`](docs/x.md) 원문 그대로 나와서 눌러도 옆 문서로 갈 수 없다 | code-blob-md | still | G4: phone/code-blob-md-2·3 과 desk/code-blob-md-1·2 의 표 「문서」 열이 「[ docs/components.md ](docs/components.md)」 꼴 그대로… |
| G4-14 | 같은 동작의 이름이 화면마다 다르고, 「원문」 은 한 화면에서 두 가지를 뜻한다 | code-blob-md, code-blob-mdsrc, code-blob-bin 외 1 | still | G4: 머리 「원문」(codeview.py:1800, raw) · md 렌더 끝 접이 「▶ 원문」(codeview.py:2259, mid/code-blob-md-3 y=3388) · 이진 카드 「raw … |
| G4-17 | 파일 화면에는 「변경·트리·검색」 으로 돌아가는 길이 없다 — 이 칩은 세 화면에만 있다 | code-blob-md, code-blob-mdsrc, code-blob-py 외 7 | still | G4: blob 화면 10개의 머리 카드(phone/code-blob-py-1 등)에 변경·트리·검색 칩이 없다. `_nav_chips` 호출은 codeview.py:1633(변경)·2817(트리)·35… / G5: 같은 blob_head 를 쓰는 code-log·code-blame·code-pick·… |
| G4-18 | /code 랜딩: 워크트리 행에 상한이 없어 EdgeSquare 카드 하나가 폰 2.5화면을 차지하고, 「408개」 는 목록에 보이는 수가 아니다 | code | still | G4: 더 길어졌다. phone/code-1~4: EdgeSquare 카드의 워크트리 행이 접이 없이 29개(사본 콘솔 /code HTML 의 접이 앞 행 34 − 자유 행 5) 펼쳐져 카드가 t1 y≈… |
| G4-20 | 화면 미리보기 카드의 설명 두 문단이 폰에서 코드보다 먼저 5줄을 차지한다 | code-blob-xml | still | G4: phone/code-blob-xml-1: 「화면 미리보기」 단추 아래 두 문단(「한 번 여는 데 16.4MB · 112요청이다…」, 「틀만 그린다 — … 빨간 토스트(…)는 고장이 아니라 그 결과… |
| G4-21 | 가로 폰(844×390)에서 코드 화면의 첫 화면에 본문이 거의 없다 — 머리 카드·찾기 칸·하단 탭이 390px 를 채운다 | code-search-q, code-changes, code-blob-xml 외 5 | still | G4: land 타일(code-search-q·code-changes·code-blob-py·code-blob-json·code-blob-xml 등 -land 시트 아래 칸): 머리 카드·찾기 칸·하단 … / G5: 같은 종류(코드 화면) 가로 844×390 — sheets/code-diff-mid.j… |
| G5-18 | /live 목록 43행 중 15행이 「이 판 0개 · 미커밋 0개」라, 볼 것 없는 워크트리가 폰 한 화면(약 800px)을 차지한다 | live | still | G5: 더 나빠졌다 — 워크트리 107개 중 0/0 행이 62개(사본 콘솔 /live DOM 집계, 「이 판 <b>0</b>개 · 미커밋 0개」). before/sweep/desk/live-3.jpg·l… |
| G5-19 | 파일 이력 화면의 큰 제목 「기록」이 하단 탭·드로어 그룹 「기록」(회의록·문서)과 같은 낱말이다 | code-log | still | G5: sheets/code-log-phone.jpg t1: h1·카드 제목·머리 손잡이 모두 「기록」, 같은 타일 하단 탭에도 「기록」. 사본 콘솔 DOM `<h1>기록</h1>` (codeview.p… |
| G6-3 | 저장 HTML 4종이 다크 모드에서도 흰 화면 그대로다 | briefing-open, nightly, docs-stale 외 1 | still | G6: sheets/briefing-open-dark.jpg t1-t3 와 docs-page-dark.jpg t1-t3 모두 흰 바탕·검은 글자 그대로(콘솔이 얹은 복귀 줄만 어둡다). plugins/g… |
| G6-4 | 저장 리포트에 원문 ISO 시각과 초 단위 소요가 그대로 나온다 | briefing-open, nightly, docs-stale | still | G6: sheets/briefing-open-desk.jpg t1·phone t1 「측정 2026-10-16T10:07:58」, 본문 「창 2026-10-15T19:00:57 ~ 2026-10-16T10… |
| G6-5 | 리포트 표의 짧은 열이 한 글자 폭으로 접혀 행 높이가 세 배가 된다 | docs-stale, briefing-open, nightly | still | G6: before/sweep/desk/briefing-open-3.jpg 「닫거나 접을 후보」 표의 「만든 날」 열이 1280 에서도 「2026-10-/15」 두 줄로 접힌다(열 16행 전부). 폰(p… |
| G6-7 | 회의록 본문이 원본 줄바꿈마다 끊겨 들쭉날쭉하고, 목록 이어줄이 떨어져 나간다 | meeting-detail | still | G6: desk/meeting-detail-4.jpg 의 정리본 첫 절(「고객사 A 고객 미팅 — 솔루션 진척 점검」 머리 목록)은 긴 항목이 칸 폭에서 자연스레 접혀 티가 안 나지만, mdrender… |
| G6-12 | 현황 화면의 첫 화면을 화면 바로가기 칩(레일 복제)이 차지해 상태 정보가 아래로 밀린다 | infra | still | G6: sheets/infra-phone.jpg t1: 「화면」 칩 카드(y≈82–560, 칩 22개)와 「워크스페이스」 가 첫 화면 전부, relay 경보·점검은 t2. desk t1 도 칩 카드가 맨… |
| G6-19 | AI 세션 상세가 사람 입력과 주입된 스킬 본문을 접지 않고 통째로 펼친다 | ai-session | still | G6: 사본 콘솔의 이 세션은 턴 0건(data-total=0)이라 캡처로는 못 본다(G6-2 참조). 코드 tools/watchdog-personal/mangru/ai_sessions.py:… |
| G6-30 | AI 사용량 라이브 카드의 네 행이 모두 「Claude Code」라 서로 구별되지 않는다 | ai-usage | still | G6: sheets/ai-usage-phone.jpg t2·desk t1 「라이브 5」 다섯 행 이름이 전부 「Claude Code 진행 중」, 구별 단서는 detail(EdgeSquare · 2턴 · … |
| F1-a | 토스트가 약 0.5~2.6초만 완전히 보이고 3.5초에 사라짐. 첫 화면에 새 이슈로 가는 다른 링크 없음 | 할 일 담기 → 진행(폰) | 미확인 | 미확인 — 이번 흐름이 지나지 않음(상태 미판정, still 은 자리값) |
| F1-c | 상세에 상태 폼 0개. 진행으로 바꾸려면 편집 → select → 764px 스크롤 → 폼 전체 저장 | 할 일 담기 → 진행(폰) | changed | F: 상세 옆칸 설정 시트(#iset)에 상태 한 칸 저장 — 칩→시트→접이→select→저장 4탭·스크롤 0 (F10-05~08, issues.py:3089) / G2: 상세에 「설정」 카드(details.kvr, form.kvform select name=state → /issues/<id>/set… |
| F1-f | 상태 저장 뒤 토스트·행 강조 없음 | 할 일 담기 → 진행(폰) | still | F: 저장 뒤 .toast 0, 머리 알약만 바뀜 (F10-08) / G2: issues.py:4295 handle_state 가 `return 200, "", back` 으로 토스트·강조 없이 되돌린다(POST 금지라 화면은 코드로만 확인). |
| F2-a | 답한 뒤 `?d=475` 로 가지만 열림 보기라 방금 답한 행이 없고 토스트도 없음 | 결정 답하기(폰) | changed | F: 상세에서 답하면 결정 카드가 빠지고 타임라인에 「결정 1건 답함」 줄. 토스트 없음·착지 미보장. /decisions 경로 미확인 (F6-04) |
| F2-b | 되돌림은 자동 확정분에만 있고 사람이 고른 답은 읽기 전용 | 결정 답하기(폰) | still | F: 답한 뒤 undo·revert 0건 (F6-04) |
| F3-a | claude-home 절까지 1006px, 저장소 앵커 없음 | 코드 읽기(1280) | 미확인 | 어느 묶음도 보지 않음 |
| F3-c | 이름은 blob 으로, diff 는 16×14 링크로 감 | 코드 읽기(1280) | 미확인 | 어느 묶음도 보지 않음 |
| F3-f | 펼친 5묶음이 history.jsonl·plans·tasks, 코드 묶음은 접힘 | 코드 읽기(1280) | still | G4: desk/code-search-q-1: 펼쳐진 다섯 묶음이 history.jsonl · notes/ux-agent.md · claude_accounts 테스트 둘 · console.py 순이고 d… |
| F4-a | 알림 URL `/decisions?d=461`(만료)이라 「대기 중인 결정 없음」만, 이슈 링크 없음 | 결과 리포트(폰) | 미확인 | 미확인 — 만료 결정 알림을 걷지 않음 |
| F4-b | 새 탭 리포트의 막대 링크가 그 탭에서 이슈를 다시 열어 탭 2개, back·읽던 자리 잃음 | 결과 리포트(폰) | still | F: 카드 「열기」 경로 탭 2개 둘 다 /issues/1313 (F9-07/08). 알림→리포트는 같은 탭 / G2: issue_report.py:567 바 링크 `/issues/<id>` 같은 탭·앵커 없음, 「열기」는 target=_blank(issue_report.py:665·681). shee… |
| F4-g | 알림 본문 URL 이 중간에서 잘리고 링크가 아님 | 결과 리포트(폰) | still | G1: phone/notifications-1.jpg #1267 행 상세줄 `https://esqdev.inswave.kr/watchdog/setup` 가 글자(사본 콘솔 DOM 에 `<a>` 없음); … |
| F5-a | 게이트 로그가 text/plain — 제목·링크 없음 | 머지 상황(1024) | 미확인 | 미확인 — F5 를 걷지 않음 |
| F5-b | 타일이 approved+running 만 셈. 실패 1·이틀 막힘 2 가 중립 어조 「2 차례 기다림」 | 머지 상황(1024) | 미확인 | 미확인 — F5 를 걷지 않음 |
| F5-c | 위쪽 약 390px 가 조작 카드 | 머지 상황(1024) | 미확인 | 미확인 — F5 를 걷지 않음 |
