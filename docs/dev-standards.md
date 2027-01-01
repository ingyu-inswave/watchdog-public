# 관제소 개발 표준

관제소 화면과 코드를 고치는 세션이 지켜야 할 규칙을 한 자리에 모은 목차다. 규칙마다 정본 자리와, 그 규칙을 기계로 막는 시험을 함께 적는다. 정본이 다른 문서에 있는 규칙은 여기서 한 줄로 가리키기만 하고 내용을 옮겨 적지 않는다. 같은 규칙이 두 벌이 되면 한쪽만 고쳐져 어긋나기 때문이다. 다른 문서에 정본이 없던 규칙(키보드, 폰과 데스크톱, 시험 돌리는 법)만 이 문서가 정본이다.

규칙을 새로 정하면 정본 자리 한 곳에 적고 여기에 한 줄을 더한다. 막을 수 있는 규칙은 글보다 시험으로 막는다. 「그물」 칸이 「없음」인 규칙이 사람 지적으로 두 번 돌아오면 시험을 만들 차례다.

## 1. 키보드 — 키보드만으로 관제소를 다 쓴다

이 절이 정본이다. 키 하나하나의 정본은 키 표 `keytable.py` 다. `?` 겹침, `/keys` 화면, 툴팁 끝 글쇠가 모두 이 표를 읽는다.

| 규칙 | 그물 |
|---|---|
| 데스크톱 화면은 마우스 없이 키보드만으로 다룰 길이 늘 있다. 새 단추·판·탭을 더하면 키 길(포커스가 닿는 자리, `;` 표지, 필요하면 단축키)을 함께 만든다. 누를 것은 `<button>`·`<a href>` 로 쓰고, 끌어 옮기는 것은 화살표로도 옮기게 한다. 정말 마우스만 되는 자리는 시험의 `EXEMPT` 에 키로는 어디서 같은 일을 하는지 적는다(이슈 #20799) | `tests/test_key_reach.py`(글로 잡는 다섯 갈래, 짧은 점검)와 `tests/test_key_reach_browser.py`(화면마다 진짜 브라우저로 잰다, main 전체 시험) |
| 화면 전체에서 먹는 키(문서·창에 단 `keydown` 이 받는 글자·숫자·조합 키)는 키 표에 줄이 있어야 한다. 그 화면에서만 먹는 키는 줄의 `when` 에 그 화면을 가리는 선택자를, `where` 에 화면 이름을, `by` 에 받는 스크립트를 적는다. 표에만 남고 아무도 받지 않는 키도 빨강이다 | `tests/test_key_registry.py`(R1·R5) |
| 한 화면에서 같은 키를 두 처리기가 받지 않는다. 화면 키가 「어디서나」 키와 같은 글자면 가림이다 — 가림은 키 표 그 줄의 `hides` 에 적은 것만 허용한다(결정 20292.1). 설계 때 고른 화면 키는 글자를 바꾸지 않고, `?` 겹침과 툴팁이 진짜 동작을 말하게 한다 — `p`·`m` 을 가린 화면은 `ui.page(sendkey=False, markkey=False)` 를 준다 | `tests/test_key_registry.py`(R2·R3·R6) |
| 맨 글자를 받는 화면 처리기는 `g` 대기(`body.hk-g`) 중에는 비킨다. 안 비키면 `g` 다음 글자를 화면이 먹어 화면 이동이 깨진다 | `tests/test_key_registry.py`(R4) |
| 키 층(`web/keys.js`)의 `case` 글자와 키 표 줄은 서로 하나씩 맞는다 | `tests/test_key_registry.py`(R5) |
| 화면 이동 글자(`g`+글자)는 화면마다 하나, 겹치지 않는다. 새 화면이면 메뉴 골든도 고친다 | `tests/test_keys.py`, `tests/test_menu_golden.py` |
| 글자는 `kbdbase` 의 `ch(e)`(물리 자리 `e.code`)로 읽는다. `e.key` 를 바로 비교하면 한글 자판에서 안 먹는다 | `tests/test_key_registry.py`(R7) |
| 글 칸에 친 글자는 글자이고, 누른 단추는 제 일을 한다(이슈 #20680). 글쇠를 앞 칸이나 다른 문서로 넘기는 자리는 먼저 글 칸인지 보고, 단추가 못 한 일은 화면이 까닭을 말한다 | `tests/test_desk_js.py`(셸의 글 칸 판정과 차례) |
| 키로 누른 결과는 마우스로 누른 것과 똑같다(확인 창, 연타 막이 그대로). 단축키는 「그 화면 어디서나 그 키가 그 단추를 누른 것과 같은」 단추에만 달고, 그 단추 툴팁 끝 글쇠와 `aria-keyshortcuts` 를 함께 단다 | `tests/test_keytable.py`(ACTS 꼴만) |
| 단축키를 끄면 맨 글쇠는 모두 꺼지고 Esc 복귀, 거르기 칸 ↓·Enter, Ctrl+K, Shift 두 번과 Alt 조합(묶음 오가기, 조수 고르기 `Alt+0`)만 남는다. 폰에는 키 글자를 그리지 않는다 | `tests/test_keys_layer_js.py`(일부) |
| 겹친 층(시트·판·상자·메뉴)의 Esc 는 맨 위 층 하나만 닫는다. 열린 층은 `_kb0.takeEsc(e)`(`web/kbdbase.js`)로 받는다 — 앞 층이 받았으면 비키고, 받으면 막아 다음 층을 비키게 한다. 위에 뜨는 층일수록 먼저 받게 `window` capture 로 단다 | `tests/test_layer_esc.py`(L1) |
| 상자·판을 닫으면 포커스를 그것을 연 자리로 돌린다 — `_kb0.giveBack(층, 연 자리, 대신 갈 자리)`. 닫은 뒤 포커스가 `body` 로 떨어지면 안 된다 | `tests/test_layer_esc.py`(L2) |

키보드 층의 판단 이력(왜 `;`·`r`·Home/End 인가, 숫자 답 유예)은 `specs/2026-12-04-keyboard-layer-mockups/decisions.md` 에 있다. 행 누름·Enter 의 뜻은 아래 3절이 가리키는 자리를 따른다.

## 2. 폰과 데스크톱 — 한 판에서 둘 다 만든다

이 절이 정본이다.

| 규칙 | 그물 |
|---|---|
| 화면 작업은 폰과 데스크톱을 한 판에서 함께 만들고, 데스크톱 폭(1280px)과 폰 폭(390px) 두 캡처로 확인한다. 한쪽만 만들면 그 까닭을 합격선에 적는다 | 증거 도구 거절 7 — `.watchdog/repo.toml` `[proof] widths` 를 선언한 저장소에서 화면 항목은 두 폭(`widths`)을 적고 폭마다 그 폭으로 찍은 PNG 를 후 증거에 두거나(PNG 머리 폭으로 잰다) 한쪽만인 까닭(`one_width`)을 적어야 리포트가 선다. 독립 확인자도 두 폭으로 찍는다(`diff-report/PROOF.md`) |
| 둘 다 1차 사용처다. 기능 차이를 두지 않고 배치만 달리한다 | 사실의 정본은 `docs/ux-profile.md` 「1. 누가 어느 기기로 쓰나」 |
| 닿지 않는 PC 의 세션은 빼거나 끝난 것으로 세지 않고 「모름」으로 그린다 | `tests/test_mirror_screens.py` — 정본 `docs/console-screens.md` 「다른 PC 의 세션(이슈 #20676)」의 「모르는 PC 의 화면 규칙」 |
| 폰 판정은 `web/sheet.js` 의 media 질의 하나로만 한다 | 없음 — 정본 `docs/ux-profile.md` |
| 폰 위쪽은 보는 자리다. 누르는 것은 `ui.page(acts=…)` 로 넣는다 | `tests/test_page_acts.py`, `tests/test_phone_top.py` — 정본 `docs/console-screens.md` 「머리 줄 — 제목·화면 보내기·검색」 |
| 터치 대상은 44px 이상, 마우스 대상은 32px 이상이다 | 없음 — 정본 `docs/ux-profile.md` 「5. 기기 판정과 크기」 |
| 뒤로 한 번은 맨 위에 뜬 것 하나를 닫는다. 뜬 것이 없으면 방금 보던 화면으로 간다. 더 갈 곳이 없을 때만 관제소를 떠난다(이슈 #20682). 폰에서 뜨는 창을 새로 만들면 `wdBack.modal(창)` 을 함께 부른다 | `tests/test_modal_back.py`, `tests/test_stage_js.py`, `tests/test_desk_js.py` — 정본 `docs/console-screens.md` 「폰 단계 껍데기」의 뒤로 사다리와 「뒤로가기와 첫 바이트」 |
| 대화 위에 뜨는 안내를 새로 만들지 않는다. 누른 결과는 그 글의 상태 줄이나 사람이 연 창 안에 적는다(이슈 #20705) | `tests/live/sent-undo.mjs` (짧은 점검 밖) — 정본 `docs/console-screens.md` 「보낸 글」 |
| 손맛 값은 `web/feel.js` 의 `esqFeel.K` 한 곳에만 둔다 | 정본 `docs/ux-profile.md` 「손맛 상수」 |
| 사람이 쓰거나 고른 것은 보내거나 스스로 버릴 때까지 이 기기에 남는다. 나갈 때 묻지 않고, 돌아오면 이어 쓴다. 기기에 남기지 못한 때만 데스크톱이 나가기 전에 묻는다(이슈 #20683) | `tests/test_draft_ratchet.py`, `tests/test_keep_js.py`, `tests/test_decision_draft_js.py`, `tests/test_hold_js.py` — 화면 실측은 `tests/live/keep-draft.mjs` |

예외(결정 20485.14, 판단 42) — 보관 현황 비우기의 「지우기 확인으로」와 확인 화면의 위험 단추는 `acts` 에 넣지 않고 목록·확인 흐름 끝에 둔다. 떠 있는 판은 목록을 다 보기 전에 누를 수 있다. 그 화면의 「다시 재기」는 규칙대로 `acts` 다.

## 3. 단추와 행 동작

| 규칙 | 정본 | 그물 |
|---|---|---|
| 단추 꼴 규칙 다섯(카드당 채운 단추 하나, 카드 안 `btn sm`, 이동은 글 링크, 위험은 `sm danger`, 터치 44px) | `docs/console-screens.md` 「단추 꼴 규칙 다섯」 | `tests/test_button_ratchet.py` |
| 단추 꼴 세 갈래·아이콘만 기준·글 이름 틀·접는 차례 | `docs/icons.md` 「뜻 사전」(규칙 요지·아이콘 표·표식 `data-keep-label`·`data-more-n`) — 근거 시안 `specs/2026-12-11-20253-button-rules-mockups/decisions.md`. 위 다섯과 합치는 일은 아직 안 했다 | `tests/test_button_rules.py`(①②③⑤, 서버가 그리는 줄), 플러그인 소스 시험(JS 줄), `tests/live/button-rules.mjs`(실제 화면) |
| 행 누름: 데스크톱은 한 번 누르면 동작 판, 두 번 누르면 설정 「이슈 목록에서 열기」대로(이슈 창·따로 창·화면째) 대화나 정보. 폰은 한 번 누르면 들어가고 길게 누르면 시트(아이디어 `/thoughts` 만 길게 누르면 여럿 고르기다 — `docs/console-screens.md` 「폰 누름은 도착지」, 이슈 #20897) | `docs/console-screens.md` 「동작 판」(결정 20253.2) · 「이슈 창과 따로 창」(이슈 #20445) | 없음 |
| 행 끝 자리: 행 안에는 틀 있는 단추를 두지 않는다. 행 끝에 두는 자리는 하나이고 자주 하는 일의 글자 단추(「맡기기」)이거나 ⋯ 메뉴다. 메뉴의 줄은 `rowacts.py` 한 곳에서 정한다(이슈 #20619) | `docs/console-screens.md` 「목록 행의 ⋯ 메뉴」 | `tests/test_rowacts.py` |
| 접힌 것이 둘 넘게 서는 목록에는 「모두 펼치기」·「모두 접기」를 두고, 편 것은 새로 고치거나 다시 와도 펴 둔다(이슈 #20681). 행을 눌러 상세를 여는 목록(할 일, 세션, 배치)은 뺀다 | `docs/console-screens.md` 「모두 펼치기와 이 기기의 펼침 기억」 | `tests/test_foldall_js.py`(지금 단 화면만 잰다 — 새 목록에 빠진 것은 못 잡는다) |
| 결정 단추 이름: 「고르기」는 나가지 않고 「보내기」·「답」은 나간다 | `docs/ux-profile.md` | `tests/test_answers_20056.py` |

## 4. 아이콘·글자·용어

| 규칙 | 정본 | 그물 |
|---|---|---|
| 아이콘은 self-host subset 폰트에 든 이름만 쓴다. 새 이름은 `bin/regen-msr-subset` 으로 넣는다 | `docs/icons.md` | `tests/test_icons.py` |
| 글 없는 아이콘 단추에는 `aria-label` 을 단다 | `docs/icons.md` | `tests/test_icon_aria.py` |
| 외부 CDN·웹폰트를 쓰지 않는다 | `docs/ux-profile.md` | 없음 |
| 화면에 원문 ISO 시각을 내지 않는다(`ui.ts`) | `docs/console-screens.md` | 없음 |
| 사람이 읽는 새 이름은 쓰기 전에 용어집을 연다. `_Avoid_` 낱말은 쓰지 않는다 | `GLOSSARY.md` | `tests/test_role_names.py`(옛 역할 이름 둘만) |
| 화면 링크는 주소 접두(`ui.addr`)를 붙인다 | `docs/console-screens.md` | `tests/test_base_path.py` |
| 글자 크기·줄 높이 px 는 `calc(Npx * var(--uz, 1))` 로 써 보기 설정 글자 크기(키 `-`·`=` 포함)를 따르게 한다. 틀(레일·머리 줄·하단 탭·메뉴·작성 줄)은 `--uz:1` 과 제 글자 크기를 함께 적는다 | `docs/console-screens.md` 「글자 크기」 | `tests/test_uz_tokens.py`, `tests/test_view_keys.py` |

## 5. 설정·명령 경로·위치 글자

정본은 모두 본체 `CLAUDE.md` 다. 여기는 가리키기만 한다.

| 규칙 | 그물 |
|---|---|
| 사람마다 갈리는 동작은 설정 항목으로 둔다(`defaults.SPECS`·`reg.setting`). 안전 막이와 외부 계약은 코드 상수로 둔다 | 없음 |
| 실행은 웹 콘솔이 사용자 행동에만 한다. 예외 `batch` 는 세 조건을 지킨다 | 없음 |
| 새 CLI 는 POST 마다 `config.cli_src_headers()` 를 싣는다 | `tests/test_cli_src_headers.py` |
| 새 POST 길은 `secretgate` 의 길 표(`ROUTES`·`PLUGIN_ROUTES`)에 훑는지, 안 훑으면 까닭을 적는다 | `tests/test_secretgate.py` |
| `XMLHttpRequest` 로 글이나 파일을 보내는 화면은 422 에서 `wdSecret.answered`·`ask` 를 직접 부르고, 실패하면 친 글과 고른 파일을 칸에 남긴다 | 없음(`node tests/live/secret-gate.mjs` 는 지금 있는 자리만 잰다) |
| 검색 경로는 색인을 짓거나 갱신하지 않는다 | `tests/test_talk.py` |
| 비밀값은 대화·결정 답·파일로 받지 않고 `issue-secret` 으로 청해 `secret-run` 으로 명령에만 넘긴다. 값은 DB·기록·알림·주소에 싣지 않는다 | `tests/test_secretask.py`, `tests/test_secret_page.py`, `tests/test_secret_run.py`, `tests/live/secret-leak.mjs` |
| 발사문·문서에 관제소 위치 글자를 적지 않는다(자리표시자 `{wd_bin}`·`{wd_dir}`·`{wd_ctx}`) | `tests/test_prompt_paths.py`, `tests/test_personal_literals.py` |
| 상태 경로는 `~/.watchdog` 글자로 박지 않고 `wdhome` 에서 얻는다 | `tests/test_wdhome_literals.py` |

## 6. 시험과 경계

이 절의 첫 줄만 이 문서가 정본이고, 나머지 정본은 본체 `CLAUDE.md` 「테스트」다.

| 규칙 | 그물 |
|---|---|
| 시험은 루트 conftest 가 실리는 꼴로만 돌린다. `-c /dev/null` 처럼 conftest 를 빼면 시험이 라이브 `tracker.db` 에 쓴다 | 없음 |
| 시험 안에서 건 것을 되돌릴 때는 `with monkeypatch.context() as mp:` 를 쓴다. `monkeypatch.undo()` 는 conftest 가 운영 자리를 가려 둔 것까지 풀어, 부른 시험이 진다 | 루트 conftest, `tests/test_conftest_root.py` |
| 바꾼 곳의 시험과 `bin/claude-test --only precheck` 는 머지 큐에 올리기 전에 직접 돌린다 | 머지 큐 짧은 점검 |
| 핵심 시험은 플러그인을 켰든 껐든 같다. 플러그인 밖 파일은 그 플러그인을 가리키지 않는다 | `tests/test_layer_boundary.py` |
| 핵심이 답하는 주소는 플러그인이 가로채지 못한다. 손 갈래 주소를 더하면 `console.CORE_HAND_ADDRS` 나 `CORE_SUBTREES` 에 적는다 | `tests/test_core_addrs.py` |
| 팀 서버는 콘솔과 플러그인을 import 하지 않는다. 팀 모드는 되살리지 않는다 | `tests/test_server_boundary.py`, `tests/test_no_team_mode.py` |
