"""키 표 하나(이슈 #2345, 판단 18) — `?` 겹침·`/keys` 고정 키·툴팁 끝 키가 모두 이 표를 읽는다.

정본은 `specs/2026-12-04-keyboard-layer-mockups/decisions.md`. 전에는 키 설명이 세 곳(`web/keys.js` `helpRows`,
`keys_page.FIXED`, `_keyActs.keys`)에 따로 적혀 한 곳만 고치면 어긋났다(#1179 「키 목록 세 곳 동기」).

- 줄마다 글이 둘이다. `d` 는 짧은 하는 일(시안 `proto.html` `KEYS` 의 `d` 그대로 — 판단 17)이고 `?` 겹침과 `/keys` 가
  함께 쓴다. `more` 는 `/keys` 만 쓰는 긴 설명이다 — 옛 `keys_page.FIXED` 47줄의 글을 고치지 않고 옮겼다(대응표 「고정 키
  표 47줄 → 같은 내용」). 한 줄에 옛 줄 여럿이 모이면 「 · 」로 잇고, 줄 키와 다른 키의 글은 앞에 그 키를 적는다.
- `since`·`chg` 는 「새」·「바뀜」 표시(판단 44)다. `/keys` 에만, `since` 부터 30일 그린다(`fresh`). 겹침 JSON 에는 싣지
  않는다(판단 17 — 겹침은 지금 동작만).
- `when` 은 「이 화면에서 되는 키」 판정이다. 옛 `helpRows` 의 DOM 질의를 그대로 옮겼다(구현자 몫). `""` 늘 · `"rows"` 행
  모집단이 하나 이상 · `"dfold"` 메뉴 손잡이가 보이고 코드 화면이 아님 · `"bar"` 데스크톱 셸의 상태 표시줄이 있음 · 그 밖은
  CSS 선택자(`querySelector` 가 하나라도 찾으면 됨).
- `ACTS` 는 툴팁 끝 키(판단 45)다 — 「그 화면 어디서나 그 키를 누르면 그 단추를 누른 것과 똑같은 일」이 나는 단추만.

자료만 든다 — `ui` 를 import 하면 `ui → keytable → ui` 순환이다(`ui` 가 import 때 `as_json()` 을 키 자산 앞에 붙인다).
"""
import datetime as _dt
import html as _html
import json as _json
from collections import namedtuple

Key = namedtuple("Key", "keys alt grp d more when where since chg")

GROUPS = ("어디서나", "목록과 상세 칸", "찾기와 글 칸", "결정", "화면 꼴")

# 새·바뀜 줄의 시작 날. 머지 등록 날로 고친다(계획 Task 9 Step 5).
SINCE = "2026-12-04"

# 글쇠가 아닌 이름 — 상자 없이 흐린 글로 그린다(`–` 사이, `글자` 아무 글자, `클릭` 마우스).
SPECIAL = ("–", "글자", "클릭")

_FILTER = "[data-wd-filter], #codef, [data-wd-find]"
_CODE = ".code > .l"
_SPACE = ".rows .row details:not(.rowmenu), .tilegrid details"


def _r(grp, keys, d, more="", *, alt=(), when="", where="", new=False, chg=""):
    """`new` 는 True(`SINCE` 부터)나 그 줄만의 시작 날."""
    return Key(tuple(keys), tuple(alt), grp, d, more, when, where,
               new if isinstance(new, str) else SINCE if (new or chg) else "", chg)


ROWS = (
    _r("어디서나", ("g", "글자"), "화면 이동 — g 를 누르면 글자 표가 뜬다",
       "g 다음 글자로 화면을 옮긴다. 0.4초 머뭇거리면 글자 표가 뜨고, 레일 칸 옆 흐린 「g i」 글자는 늘 보인다"),
    _r("어디서나", ("/",), "검색 창 — 코드 첫 화면처럼 검색 칸이 있는 화면은 그 칸",
       "검색 입력으로, 없으면 검색 화면으로"),
    _r("어디서나", ("Shift", "Shift"), "검색 창(두 번 빠르게)", "입력칸 안에서도 된다. 단축키를 꺼도 된다"),
    # 옛 줄의 「# 로 시작하면 이슈만, > 는 이 화면만, ? 는 도움말」은 #1409(검색 창) 뒤로 없는 동작이라 옮기지 않는다(계획 어긋남 9).
    _r("어디서나", ("Ctrl", "K"), "검색 창의 「동작」 — 이 화면 단추를 이름으로 찾아 누르기",
       "포커스한 행의 동작도 찾는다. 입력칸 안에서도 된다(맥은 Cmd+K). 단축키를 꺼도 된다"),
    _r("어디서나", (";",), "누를 수 있는 곳마다 글자 표지 — 그 글자를 치면 누른다", new=True),
    _r("어디서나", ("?",), "이 화면 단축키 — 지금 화면에서 되는 키",
       "이 화면에서 먹는 키만 겹쳐 보기 — 여기(전체 목록)는 그 안의 링크"),
    _r("어디서나", ("n",), "새 이슈", "새 이슈 — 제목 입력으로, 없으면 이슈 화면으로"),
    _r("어디서나", ("[", "]"), "하위 탭 이전·다음",
       "하위 탭 이전·다음(코드 화면에서는 위의 diff 넓히기가 먼저)", when=".top + .chips .chip"),
    _r("어디서나", ("b",), "메뉴 접기·펴기",
       "메뉴 접기·펴기(1180px 이상 — 왼쪽 손잡이와 같고 접힘은 기억된다). 코드 화면에서는 위의 줄 blame 띠가 먼저. "
       "단축키를 켰을 때만", when="dfold"),
    _r("어디서나", ("z",), "집중 보기 켜고 끄기",
       "집중 보기 켜기·끄기 — 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문을 넓힌다(1180px 이상. 기억하지 않는다 — 다른 "
       "화면으로 가거나 새로 열면 풀린다). Esc 로도 푼다. 단축키를 켰을 때만"),
    _r("어디서나", ("p",), "화면 보내기",
       "지금 보이는 화면을 찍어 요청과 함께 기술지원 세션, 지금 보는 이슈의 세션, 새 이슈로 보낸다. 관전의 변경 화면에서는 「이전 변경」 키다. 단축키를 켰을 때만",
       when=".topsend:not([data-nokey])"),
    _r("어디서나", ("m",), "화면 마킹 켜고 끄기",
       "화면 마킹 켜기·끄기 — 결과 리포트·문서 창에서도 된다. Esc 로도 끈다. 단축키를 켰을 때만", when=".topmark"),
    _r("어디서나", ("Esc",), "닫기 · 글 칸에서 나와 들어오기 전 자리로",
       "입력 벗어나기 · 열린 메뉴 닫기 · 대기 중인 g 취소", chg="지금은 화면 맨 위로 빠진다"),
    _r("목록과 상세 칸", ("j", "k"), "다음·이전 행 — 상세 칸이 열려 있으면 따라온다",
       "다음·이전 행으로 포커스(목록이 있는 모든 화면) · 위·아래 화살표는 j / k 와 같다 — 다음·이전 항목(포커스가 본문이나 항목 안일 "
       "때. 화면 밖 행으로 점프하지 않는다. 작업 흐름처럼 고른 행이 있으면 그 행 다음부터). 단축키를 켰을 때만",
       alt=("↑", "↓"), when="rows"),
    _r("목록과 상세 칸", ("Home", "End"), "첫 행 · 끝 행", when="rows", new=True),
    _r("목록과 상세 칸", ("Enter",), "행 열기",
       "스스로 포커스를 받는 항목(타일)은 Enter 로 열기, 항목 안 접이는 Space 로 열고 닫기", when="rows"),
    _r("목록과 상세 칸", ("←", "→"), "목록과 상세 칸 오가기 · 본문에서는 보기 전환",
       "타일 격자에서 옆 칸, 위 하위 탭 줄에 포커스가 있으면 옆 탭 · 보기 전환 — 포커스가 본문이면 보기 칩(차례별·상태별, "
       "간트·진단, 최근 활동 기간 등) 앞·뒤 화면으로 바로 간다. 끝에서 감지 않는다. 간트·DB 결과·diff 처럼 가로로 굴리는 "
       "상자 안에서는 가로 스크롤이 먼저, 2단 화면의 목록·상세 안에서는 위의 목록과 상세 오가기가 먼저. 단축키를 켰을 때만",
       when=".tilegrid, [data-tabs], body:has([data-pane=list]) [data-pane=detail]:not([hidden])"),
    _r("목록과 상세 칸", (".",), "행의 상세 칸 열기",
       "그 행의 행 메뉴 열기(상태 전환·다음으로·고정) · 행 메뉴 안 위·아래 화살표: 행 메뉴 안에서 항목 사이 이동(끝에서 돈다) — "
       "Home/End 는 처음·끝, Esc 는 닫고 ⋯ 로, Tab 은 닫고 다음으로(보관 기간 칸은 예외). 단축키를 꺼도 된다",
       when="details.rowmenu"),
    _r("목록과 상세 칸", ("Space",), "행 안 접이 열고 닫기",
       "접기(삼각형 표시) 열고 닫기 — 커밋·코드 화면의 접힌 파일, 결과 리포트는 Space. 단축키를 꺼도 된다",
       when=_SPACE, where="접이가 있는 행"),
    _r("목록과 상세 칸", ("x",), "빠른 완료", "그 행 완료·되돌리기(이슈 목록의 완료 버튼)",
       when="form.quickdone", where="완료 단추가 있는 목록"),
    _r("목록과 상세 칸", ("Alt", "↑", "↓"), "행 순서 한 칸(Shift 를 더하면 구획 끝)",
       "포커스한 행을 구획 안에서 한 칸 위·아래로(이슈 목록·계획) — Shift 를 더하면 구획 맨 위·맨 아래. 행 메뉴의 옮기기 "
       "버튼도 같다. 이 키는 단축키를 켰을 때만 되고, 옮기기 버튼은 단축키를 꺼도 된다",
       when="[data-reorder] .row[data-rid]", where="순서를 바꾸는 목록"),
    _r("찾기와 글 칸", ("f",), "이 화면의 거르기 칸으로", when=_FILTER, chg="지금은 코드 화면에만"),
    _r("찾기와 글 칸", ("↓",), "(거르기 칸에서) 걸린 첫 행으로 · 첫 행 열기", alt=("Enter",), when=_FILTER, new=True),
    _r("찾기와 글 칸", ("r",), "이 화면의 글 칸으로(댓글·결정 칸, 대화 면 입력칸)", when="[data-wd-compose]", new=True),
    _r("찾기와 글 칸", ("e",), "편집 펴기", when="input.edittog", where="이슈 상세"),
    _r("찾기와 글 칸", ("Ctrl", "Enter"), "글 칸에서 보내기·기록", "글상자 안에서 그 폼 제출", when="textarea"),
    _r("결정", ("1", "–", "9"), "그 번호로 답 — 10초 뒤 보낸다(Esc 되돌리기 · Enter 지금 보내기)",
       "결정 행의 그 번호 선택지로 답(결정 대기함 · 이슈 상세의 결정 카드)", when="button[name=opt]",
       chg="지금은 바로 보낸다"),
    _r("결정", ("d",), "제안대로 답", "결정 행의 제안대로 답 — 기본값이 없고 권장만 있는 결정은 10초 뒤 보낸다",
       when="form.def", where="제안이 있는 결정"),
    _r("결정", ("u",), "자동 확정 되돌리기", "자동 확정된 결정 되돌림(되돌릴 수 있음 구역)",
       when="form.rev", where="되돌릴 수 있는 결정"),
    _r("화면 꼴", ("s",), "상태 표시줄 펼침 — 다시 누르면 닫는다",
       "데스크톱 앱 창 맨 아래 줄의 판을 연다. 마지막에 본 탭이 열리고, 왼쪽·오른쪽 화살표로 탭을 옮기고 Esc 로도 닫는다. 폰과 브라우저 "
       "탭에는 그 줄이 없다. 단축키를 켰을 때만", when="bar", where="데스크톱 앱 창", new="2026-12-09"),
    _r("화면 꼴", ("o",), "대화 면 도구 보기 바꾸기",
       "대화 면의 도구 보기를 묶음, 줄마다, 전부 펼침 순으로 바꾼다. 기기마다 기억한다. 단축키를 켰을 때만",
       when=".sc.talk", where="대화 면"),
)

# 접이 둘 — 코드 화면에서만, 검색 창 안에서만(판단 17). 줄 수는 그리는 쪽이 센다.
_CODE_ROWS = (
    _r("", ("t",), "트리 거르기", "코드 화면의 트리 필터로(레일이 보이는 폭에서만)", when=".coderail .treefind"),
    _r("", ("f",), "파일 안 찾기",
       "코드 화면의 「파일 안 찾기」 칸으로 — 칸 안에서 아래·위 화살표는 걸린 줄 사이 이동, Esc 는 필터를 풀고 그 줄에 커서를 남긴다",
       when="#codef"),
    _r("", ("c",), "코멘트 바구니에 담기",
       "코드 화면에서 고른 줄(없으면 커서 줄)을 코멘트 바구니에 담기 — 바구니에서 메모를 달아 세션에 보낸다", when=_CODE),
    _r("", ("↓", "↑"), "커서 줄 한 줄씩",
       "코드 화면에서 커서 줄이 있으면 한 줄씩 이동(끝에서 멈춤, 줄 blame이 연 diff 안의 행도 걷는다) — PgDn/PgUp 은 한 "
       "화면씩, Shift 를 더하면 범위 선택", when=_CODE),
    _r("", ("←", "→"), "캐럿 옮기기",
       "코드 화면에서 캐럿을 한 글자(Ctrl 은 한 낱말) 옮김 — Home/End 는 줄 처음·끝, Shift 를 더하면 범위 선택, Esc 는 "
       "선택을 접음", when=_CODE),
    _r("", ("Ctrl", "C"), "커서 줄 복사", "코드 화면에서 선택이 없으면 커서 줄을 복사", when=_CODE),
    _r("", ("e",), "code-server 열기",
       "코드 화면에서 커서 줄로 code-server 열기(그 브랜치의 워크트리가 하나일 때)", when=_CODE),
    _r("", ("b",), "줄 blame 띠",
       "코드 화면에서 줄 blame 띠 켜기·끄기(띠를 누르면 그 줄 둘레 diff가 제자리에 — 위·아래로 더 넓힌다)", when=_CODE),
    _r("", ("Enter",), "blame diff 열기·접기",
       "코드 화면에서 줄 blame이 켜져 있으면 커서 줄의 diff 열기·접기(그 줄 띠를 누른 것과 같다 — diff 안의 행에서는 그 "
       "diff 접기)", when=_CODE),
    _r("", ("[", "]"), "diff 넓히기",
       "코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff를 위·아래로 더 넓힘(누른 줄은 화면 제자리)", when=_CODE),
    _r("", ("Esc",), "blame diff 닫기",
       "코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff 닫기(선택이 있으면 선택 접기가 먼저, 커서는 그 줄로)",
       when=_CODE),
    _r("", ("o",), "커밋 새 탭",
       "코드 화면에서 커서 줄의 커밋 전체를 새 탭에(줄 blame이 켜져 있으면 찾기 띠 오른쪽 끝의 커밋 정보, 꺼져 있으면 커서 "
       "줄 오른쪽에 흐리게 뜬 커밋)", when=_CODE),
    _r("", (".", ","), "다음·이전 커밋 경계",
       "코드 화면에서 줄 blame이 켜져 있으면 다음·이전 커밋 경계 줄로(띠에 날짜·작성자가 적힌 줄)", when=_CODE),
    _r("", ("w", "Shift", "W"), "선택 넓히기·좁히기",
       "코드 화면에서 선택 확장·축소(낱말, 따옴표, 괄호, 줄, 블록, 파일 차례; Alt+Shift+오른쪽·왼쪽 화살표도 같다) — Ctrl+W 는 브라우저가 탭 "
       "닫기로 쓴다", when=_CODE),
    # 코드 추적(이슈 #749) — g 를 누른 뒤 1.5초 동안은 전역 화면 이동이 먼저다.
    _r("", ("d",), "정의로",
       "코드 화면에서 커서 낱말의 정의로 — 하나면 바로 가고, 여럿이면 커서 아래 목록(아래·위 화살표로 고르기 · Enter 열기 · Esc 닫기)",
       when=_CODE),
    _r("", ("r",), "사용처",
       "코드 화면에서 커서 낱말의 사용처 목록(스냅샷 전체 글자 일치 100줄까지, 넘치면 끝에 검색 화면 링크)", when=_CODE),
    _r("", ("i",), "구현",
       "코드 화면에서 커서 낱말의 구현 — Java 타입이면 그 타입을 잇는 타입, 메서드면 그 타입들의 같은 이름 메서드",
       when=_CODE),
    _r("", ("u",), "상위",
       "코드 화면에서 커서 낱말의 상위 — Java 타입이면 부모 타입, 메서드면 부모 타입들의 같은 이름 메서드", when=_CODE),
    _r("", ("Ctrl", "클릭"), "누른 낱말의 정의로",
       "코드 화면에서 누른 낱말로 커서를 옮기고 정의로(맥은 Cmd+클릭) — 낱말 위 우클릭은 네 동작 메뉴, Shift+우클릭은 "
       "브라우저 메뉴", when=_CODE),
    _r("", ("Space",), "검색 결과 줄 둘레 문맥",
       "코드 검색 결과 행에서 그 줄 둘레 문맥 펼치기·접기(Enter 는 지금처럼 파일 열기). 단축키를 꺼도 된다", when=_SPACE),
)
_FIND_ROWS = (
    _r("", ("Ctrl", "N"), "타입"),
    _r("", ("Ctrl", "Shift", "N"), "파일"),
    _r("", ("Ctrl", "Alt", "Shift", "N"), "코드 이름"),
    _r("", ("Ctrl", "Shift", "A"), "동작"),
    _r("", ("Alt", "C", "W", "X"), "대소문자·낱말·정규식"),
    _r("", ("Alt", "K"), "경로"),
    _r("", ("Alt", "N"), "사본까지"),
    _r("", ("Alt", "↑", "↓"), "찾은 말 기록"),
    _r("", ("Shift", "Shift"), "사본까지 켜고 끄기"),
)
FOLDS = (("코드 화면에서만", _CODE_ROWS), ("검색 창 안에서만", _FIND_ROWS))

# 툴팁 끝 키(판단 45) — (선택자, 키, 덧글). 키 안 `{hk}` 는 요소의 data-hk, `{value}` 는 value 로 채운다.
# 덧글은 키 대신 툴팁 끝에 붙는 글. 안 단다: 「상세」 단추(Enter 는 행 키), 거르기 칸(칸 안 f 가 대신), z(단추 없음).
# 새 이슈(n)는 화면이 data-kbd="n" 을 달면 선다(#2344 판의 단추) — 여기 선택자를 두지 않는다.
ACTS = (
    ("a.ditem[data-hk]", "g {hk}", ""),
    ("body:not(:has(.code > .l)) .dfold", "b", ""),          # 코드 화면 b 는 줄 blame 띠
    (".topsearch:has(kbd)", "/", ""),                          # 찾기 칸 화면은 / 표식이 없다(ui.py 「topsearch」)
    ("[data-wd-help]", "?", ""),
    (".topmark", "m", ""),
    (".topsend:not([aria-pressed]):not([data-nokey])", "p", ""),   # `p` 를 제 것으로 쓰는 화면에는 없다(ui.page `sendkey`)
    (".topsend[aria-pressed]", "m", ""),                       # 화면 마킹 중 — 누르면 끈다
    ("form.quickdone button", "x", ""),
    ("details.rowmenu>summary", ".", ""),
    ('.pane.view label[for^="edittog"]', "e", ""),
    ('.id-head label[for^="edittog"]', "e", ""),              # 상세 머리 작은 「편집」(#1080) — 같은 토글이다
    ("form.def button[type=submit]", "d", ""),
    ("form.rev button[type=submit]", "u", ""),
    ("button[name=opt]:not(.sq)", "{value}", ""),
    ("button.sq[name=opt]", "", "숫자 키 없음"),
    ("[data-tabs] a.chip", "← →", ""),
    ("form:has([data-wd-compose]) button[type=submit]", "Ctrl Enter", ""),
    ("dialog.keyhelp .hkclose", "Esc", ""),
)


def key_html(keys, alt=()):
    """글쇠마다 `<kbd>`, 글쇠가 아닌 이름(SPECIAL)은 흐린 글, `alt` 앞에 「또는」."""
    def one(k):
        if k in SPECIAL:
            return f'<span class="or">{_html.escape(k)}</span>'
        return f"<kbd>{_html.escape(k)}</kbd>"
    out = "".join(one(k) for k in keys)
    if alt:
        out += '<span class="or">또는</span>' + "".join(one(k) for k in alt)
    return out


def fresh(row, today):
    """`/keys` 의 「새」·「바뀜」 표시(판단 44) — `since` 부터 30일만."""
    if not row.since:
        return ""
    days = (today - _dt.date.fromisoformat(row.since)).days
    if not 0 <= days < 30:
        return ""
    return "바뀜" if row.chg else "새"


def _row_json(r):
    return {"k": list(r.keys), "or": list(r.alt), "g": r.grp, "d": r.d, "w": r.when, "at": r.where}


def as_json():
    """겹침과 툴팁이 읽는 표 — 지금 동작만(`more`·`since`·`chg` 는 싣지 않는다, 판단 17·44)."""
    return _json.dumps({
        "groups": list(GROUPS),
        "rows": [_row_json(r) for r in ROWS],
        "folds": [{"t": t, "rows": [_row_json(r) for r in rows]} for t, rows in FOLDS],
        "acts": [list(a) for a in ACTS],
    }, separators=(",", ":"), ensure_ascii=False)


def all_rows():
    """`ROWS` 다음 `FOLDS` 차례로 줄 전부."""
    return ROWS + tuple(r for _t, rows in FOLDS for r in rows)


def fixed_rows():
    """`/keys` 고정 키 표의 (키 HTML, 글) — `keys_page.FIXED` 가 이것이다."""
    return tuple((key_html(r.keys, r.alt), r.d + (" — " + r.more if r.more else "")) for r in all_rows())
