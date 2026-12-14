# 아이콘 폰트 — self-host MSR subset

> 관제소 화면 아이콘 폰트가 왜 subset 이고, 그 때문에 무엇을 지켜야 하는지 다룹니다. 화면에 아이콘을
> 새로 쓰거나 폰트를 다시 만드는 Claude 세션이 읽습니다. `tools/watchdog/CLAUDE.md` 에서 분리한
> SOT 이고, 이슈 #34(폰트에 없는 이름이 글자로 노출)의 처방과 그물이 여기 있습니다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| 화면에 아이콘 이름을 쓴다 | [없는 이름은 글자로 뜬다](#없는-이름은-글자로-뜬다), [보유 목록과 그물](#보유-목록과-그물) |
| 테스트가 아이콘 이름으로 빨개졌다 | [보유 목록과 그물](#보유-목록과-그물) |
| 폰트에 새 아이콘을 넣는다 | [새 아이콘 넣기](#새-아이콘-넣기) |

## 없는 이름은 글자로 뜬다

화면 아이콘은 Material Symbols Rounded ligature 다(`ui.icon("delete")` → `<span class="msr">delete</span>`).
콘솔이 `/assets/msr.woff2` 를 직접 서빙하는데, 이 폰트는 subset 이라 폰트에 없는 이름은 빈칸이 아니라
글자 그대로 뜬다. 2026-08-15 "계보" 카드 제목이 `account_tree 계보` 로 보인 사고(이슈 #34)가 그것이다.

`font-display:block` 은 로딩 전 노출만 막을 뿐, 없는 글리프는 못 막는다.

## 보유 목록과 그물

- 보유 목록은 `assets/msr-icons.txt` 다. 출력 폰트에서 뽑은 값이라 손으로 고치지 않는다.
- 그물은 `tests/test_icons.py` 다. ① 소스 정적 스캔과 ② 렌더 출력 스캔 두 겹으로 목록 밖 이름을
  잡는다.
- 추출 규칙은 `icon_scan.py` 한 벌뿐이다. 재생성 스크립트와 게이트가 같은 모듈을 부른다. 규칙이
  갈라지면 그물이 헛돈다.

## 새 아이콘 넣기

목록에 없는 아이콘이 필요하면 `bin/regen-msr-subset` 으로 폰트를 다시 만든다.

원본은 EdgeSquare 저장소의 `MaterialSymbolsRounded.full.woff2`(5.3MB)다. 자주 동기화되는 `~/.claude` 에
두지 않고 참조하며, 경로가 다르면 `MSR_FULL_WOFF2` 로 덮는다. 의존은 로컬에서 한 번
`sudo apt install python3-fonttools python3-brotli` 를 깔면 된다. 상주 서비스와 게이트는 fontTools 없이
돈다.

1. 화면 코드에 새 아이콘 이름을 쓴다.
2. 관제소 디렉터리에서 `bin/regen-msr-subset` 을 돌린다. 스크립트는 소스가 쓰는 이름을
   모아 subset 을 만들고(`assets/msr.woff2`), 만든 폰트를 다시 읽어 `assets/msr-icons.txt` 를 쓰고,
   `@font-face src ?v=` 를 폰트 바이트 해시로 갱신한다.
3. 바뀐 폰트, 목록, CSS 를 함께 커밋한다.

`?v=` 를 갱신하는 이유는 콘솔이 폰트를 `immutable` 30일로 캐시시키기 때문이다(`console.py`). URL 을 안
바꾸면 폰이 옛 폰트를 계속 쓴다. `@font-face` 는 처음에 `ui.py` 에 있었고, 공통 CSS 가 옮겨 간 #738
부터는 `web/shell.css` 에 있다. 같은 해시를 목록 머리(`# sha256:`)에도 박아 fontTools 가 없는
머신에서도 폰트, 목록, `?v=` 셋이 묶이게 한다.

적용 확인은 둘이다. `assets/msr-icons.txt` 에 새 이름이 있고, `python3 -m pytest tests/test_icons.py`
가 통과한다.

되돌리기는 커밋 전이라면 `git checkout -- assets/msr.woff2 assets/msr-icons.txt web/shell.css` 다.

## 뜻 사전

아이콘 하나에 뜻 하나, 뜻 하나에 아이콘 하나(#20253 판 1 판단 「뜻 사전」). 새 아이콘을 들일 때 여기 한 줄을 더한다 — 아래 앞 넷은 이슈 #20289 판 2 에
들였고(시안 `specs/2026-12-11-20253-pan2-mockups/decisions.md` 4절), `find_in_page` 줄은 이슈 #20301 이 글 이름 틀을 넓혔고, `forward` 는 #20300 이, `receipt_long` 은 #20311 이, `screenshot_monitor` 는 #20318 이, `fact_check` 는 #20293 판 2 가, `auto_awesome` 은 #20413 이 들였다.

| 아이콘 | 뜻 | 쓰는 자리 | 가르는 이웃 |
|---|---|---|---|
| `schedule_send` | 예약 발송(정한 시각에 보낸다) | 보내는 때 메뉴 프리셋, 예약 말풍선 뜻 줄, ＋ 서랍 「보내는 때」 칸, 보낸 뒤 「09:00 예약 발송」 표지, 시각 고르개의 「이 시각에 보내기」 | `event`(이슈 예약)·`schedule`(차례 기다림 — 끝난 뒤 보내기) |
| `draft` | 임시저장(보낼 때를 안 정하고 서버에 둔 글) | 보내는 때 메뉴 「임시저장」, 임시저장 말풍선 뜻 줄, 「내 요청」 줄 | `inventory_2`(이슈 보관)·`save`·`edit_note` |
| `calendar_month` | 날짜·시각 칸을 연다 | 보내는 때 메뉴 「시각 고르기」 | `today`(「오늘로」) |
| `token` | 계정 한도(사용량) | 메뉴 「계정 여유가 생기면」, 「계정 한도로 미룸」 말풍선, 「내 요청」 줄 | `data_usage`(`progress_activity` 와 닮아 버렸다) |
| `find_in_page` | `<곳>에서 찾기`(본문에서 찾기 · 이 대화에서 찾기 — 이슈 #20301 이 글 이름 틀을 넓혔다) | 문서 도구 줄, 대화 면 머리 단추·＋ 서랍 「대화에서 찾기」·⋮ 줄 | `search`(통합 검색 창 열기) |
| `forward` | 새 세션으로 넘어가기(지금 세션을 끄고 같은 이슈에 새 세션을 띄워 일을 넘긴다) | ⋮ 줄, 보내는 때 메뉴 맨 위 줄, 확인 칸 단추 | `skip_next`(다음 단계로)·`restart_alt`(다시 띄우기)·`play_circle`(⋮ 다시 띄우기)·`swap_horiz`(받는 세션 바꾸기)·`sync`(갱신) |
| `receipt_long` | 실행 로그 보기(「지금 업데이트」 한 번의 명령 출력 — 이슈 #20311, 시안 `specs/2026-12-11-20253-pan4-mockups/decisions.md` 아이콘 표) | 업데이트 화면 실패 머리 단추, 폰 「이 화면」 칸 | `article`(이슈 열기·리포트) |
| `screenshot_monitor` | 화면 보내기(지금 보는 관제소 화면을 찍어 세션에 보낸다 — 이슈 #20318 이 카메라에서 갈랐다) | 머리 단추, 떠 있는 메뉴 「어디서나」, 화면 보내기 창 갈래, 대화 면 ＋ 서랍 칸·⋮ 메뉴 | `photo_camera`(기기 카메라로 찍어 붙이기 — ＋ 서랍 「카메라」, 결정 카드 카메라 칸)·`ads_click`(화면 마킹) |
| `fact_check` | 맞는지 대조해 보라고 맡긴다(규칙 점검 맡기기 — 이슈 #20293 판 2, 시안 `specs/2026-12-11-rules-view-20293-mockups/decisions.md` 아이콘 표) | 규칙 화면 도구 줄 「점검 맡기기」, 폰 「이 화면」 칸, 점검 입구 줄 머리 | `manage_search`(코드 화면 「문자열 기록」)·`tools_wrench`(고치라고 맡기기) |
| `tools_wrench` | 고치라고 맡긴다(규칙 화면 고치기·추가 맡기기 — 이슈 #20293 판 2, 시안 `specs/2026-12-11-rules-view-20293-mockups/decisions.md` 아이콘 표) | 규칙 화면 맡기기 폼 단추, 문제 판 주 동작 칸 | `fact_check`(점검 맡기기) |
| `auto_awesome` | 세션이 연 이슈(사람이 아니라 다른 이슈의 세션이 열었다 — 이슈 #20413 결정 20413.3, 글자 「세션이 연」 대신) | 이슈 목록 행 제목 앞 표지(폰·데스크톱, 흐린 제목과 함께) | `smart_toy`·`call_split` 은 견줬다가 안 골랐다 |

## 대화 면 터미널 글꼴(D2Coding 부분 글꼴, 이슈 #2295)

`assets/d2coding.woff2`·`d2coding-bold.woff2` 는 D2Coding 1.3.3 TTF 에서 KS X 1001 한글 2,350자와 기호 범위만 뽑은 woff2 다. 힌팅은 남긴다(`--no-hinting` 을 쓰지 않는다 — 윈도 작은 글자가 번진다, 이슈 #2295 결정 3). 다시 만들 때는 관제소 디렉터리에서 아래를 굵기마다(`D2Coding`·`D2CodingBold`) 돌리고, 새 파일 md5 앞 10자로 `web/talk.css` `@font-face` 의 `?v=` 를 바꾼다(`tests/test_talk_theme.py` 가 대조한다).

```bash
python3 -c "import sys; print(''.join(chr(c) for c in range(0xAC00, 0xD7A4) if len(chr(c).encode('euc-kr')) == 2))" > /tmp/ksx1001.txt
python3 -m fontTools.subset <D2Coding TTF> --text-file=/tmp/ksx1001.txt \
  --unicodes='U+0020-007E,U+00A0-00FF,U+2010-2027,U+2030-203B,U+2190-21FF,U+2200-22FF,U+2300-23FF,U+2460-24FF,U+2500-25FF,U+2600-26FF,U+2713-2717,U+3000-303F,U+3131-318E,U+FF01-FF5E,U+FFE0-FFE6,U+FFFD' \
  --flavor=woff2 --layout-features='*' --desubroutinize --output-file=assets/d2coding.woff2
```
