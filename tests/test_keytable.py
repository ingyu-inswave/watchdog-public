"""키 표 하나(이슈 #2345 Task 1, 판단 18) — `keytable` 이 `/keys` 고정 키와 키 자산(겹침·툴팁)의 정본이다."""
import ast
import datetime as dt
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import keys_page  # noqa: E402
import keytable   # noqa: E402
import ui         # noqa: E402

# 고치기 전 `keys_page.FIXED` 47줄(2026-12-04, 1285301) — (키 칸의 글쇠 이름, 글). 결손은 기대 목록과 대조한다.
# 계획은 키 칸 HTML 을 그대로 대조하라 했으나 키 표의 키 칸은 시안 꼴(글쇠 상자를 잇대고 「또는」)이라 옛 「 / 」·「+」 꼴과
# 글자가 같을 수 없다 — 글쇠 이름과 글로 잰다(계획 「결정 이력」 Task 1).
OLD_FIXED = (
    (('g',), '화면 이동 — 1.5초 안에 다음 글자. 그동안 레일 항목 옆에 글자 배지'),
    (('j', 'k'), '다음·이전 행으로 포커스(목록이 있는 모든 화면)'),
    (('Enter',), '행 열기'),
    (('x',), '그 행 완료·되돌리기(이슈 목록의 완료 버튼)'),
    (('.',), '그 행의 ⋯ 를 연다'),
    (('n',), '새 이슈 — 지금 화면 옆에 창을 연다'),
    (('/',), '검색 입력으로, 없으면 검색 화면으로'),
    (('t',), '코드 화면의 트리 필터로(레일이 보이는 폭에서만)'),
    (('f',), '코드 화면의 「파일 안 찾기」 칸으로 — 칸 안에서 ↓/↑ 는 걸린 줄 사이 이동, Esc 는 필터를 풀고 그 줄에 커서를 남긴다'),
    (('c',), '코드 화면에서 고른 줄(없으면 커서 줄)을 코멘트 바구니에 담기 — 바구니에서 메모를 달아 세션에 보낸다'),
    (('↓', '↑'), '코드 화면에서 커서 줄이 있으면 한 줄씩 이동(끝에서 멈춤, 줄 blame이 연 diff 안의 행도 걷는다) — PgDn/PgUp 은 한 화면씩, Shift 를 더하면 범위 선택'),
    (('←', '→'), '코드 화면에서 캐럿을 한 글자(Ctrl 은 한 낱말) 옮김 — Home/End 는 줄 처음·끝, Shift 를 더하면 범위 선택, Esc 는 선택을 접음'),
    (('Ctrl', 'C'), '코드 화면에서 선택이 없으면 커서 줄을 복사'),
    (('e',), '코드 화면에서 커서 줄로 code-server 열기(그 브랜치의 워크트리가 하나일 때)'),
    (('b',), '코드 화면에서 줄 blame 띠 켜기·끄기(띠를 누르면 그 줄 둘레 diff가 제자리에 — 위·아래로 더 넓힌다)'),
    (('Enter',), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄의 diff 열기·접기(그 줄 띠를 누른 것과 같다 — diff 안의 행에서는 그 diff 접기)'),
    (('[', ']'), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff를 위·아래로 더 넓힘(누른 줄은 화면 제자리)'),
    (('Esc',), '코드 화면에서 줄 blame이 켜져 있으면 커서 줄에 열린 diff 닫기(선택이 있으면 선택 접기가 먼저, 커서는 그 줄로)'),
    (('o',), '코드 화면에서 커서 줄의 커밋 전체를 새 탭에(줄 blame이 켜져 있으면 찾기 띠 오른쪽 끝의 커밋 정보, 꺼져 있으면 커서 줄 오른쪽에 흐리게 뜬 커밋)'),
    (('.', ','), '코드 화면에서 줄 blame이 켜져 있으면 다음·이전 커밋 경계 줄로(띠에 날짜·작성자가 적힌 줄)'),
    (('w', 'Shift', 'W'), '코드 화면에서 선택 확장·축소(낱말→따옴표→괄호→줄→블록→파일; Alt+Shift+→/← 도 같다) — Ctrl+W 는 브라우저가 탭 닫기로 쓴다'),
    (('d',), '코드 화면에서 커서 낱말의 정의로 — 하나면 바로 가고, 여럿이면 커서 아래 목록(↓↑ 고르기 · Enter 열기 · Esc 닫기)'),
    (('r',), '코드 화면에서 커서 낱말의 사용처 목록(스냅샷 전체 글자 일치 100줄까지, 넘치면 끝에 검색 화면 링크)'),
    (('i',), '코드 화면에서 커서 낱말의 구현 — Java 타입이면 그 타입을 잇는 타입, 메서드면 그 타입들의 같은 이름 메서드'),
    (('u',), '코드 화면에서 커서 낱말의 상위 — Java 타입이면 부모 타입, 메서드면 부모 타입들의 같은 이름 메서드'),
    (('Ctrl',), '코드 화면에서 누른 낱말로 커서를 옮기고 정의로(맥은 Cmd+클릭) — 낱말 위 우클릭은 네 동작 메뉴, Shift+우클릭은 브라우저 메뉴'),
    (('e',), '편집 펴기(이슈 상세)'),
    (('Ctrl', 'K'), '명령 팔레트 — 화면·이슈·이 화면 버튼(포커스한 행의 동작 포함)을 이름으로 찾아 실행. # 로 시작하면 이슈만, > 는 이 화면만, ? 는 도움말. 입력칸 안에서도 된다(맥은 Cmd+K). 단축키를 켰을 때만 된다'),
    (('Alt', '↑', '↓'), '포커스한 행을 구획 안에서 한 칸 위·아래로(이슈 목록·계획) — Shift 를 더하면 구획 맨 위·맨 아래. 행 메뉴의 옮기기 버튼도 같다. 이 키는 단축키를 켰을 때만 되고, 옮기기 버튼은 단축키를 꺼도 된다'),
    (('↑', '↓'), '행 메뉴 안에서 항목 사이 이동(끝에서 돈다) — Home/End 는 처음·끝, Esc 는 닫고 ⋯ 로, Tab 은 닫고 다음으로(보관 기간 칸은 예외). 단축키를 꺼도 된다'),
    (('Space',), '코드 검색 결과 행에서 그 줄 둘레 문맥 펼치기·접기(Enter 는 지금처럼 파일 열기). 단축키를 꺼도 된다'),
    (('Space', 'Enter'), '접기(▶) 열고 닫기 — 커밋·코드 화면의 접힌 파일, 결과 리포트는 Space. 단축키를 꺼도 된다'),
    (('↑', '↓'), 'j / k 와 같다 — 다음·이전 항목(포커스가 본문이나 항목 안일 때. 화면 밖 행으로 점프하지 않는다. 작업 흐름처럼 고른 행이 있으면 그 행 다음부터). 단축키를 켰을 때만'),
    (('←', '→'), '타일 격자에서 옆 칸, 위 하위 탭 줄에 포커스가 있으면 옆 탭'),
    (('←', '→'), '보기 전환 — 포커스가 본문이면 이슈 탭(작업·내가 할 일·끝남·만든 순·스카이라인)이나 보기 칩(간트·진단, 최근 활동 기간 등) 앞·뒤 화면으로 바로 간다. 끝에서 감지 않는다. 간트·DB 결과·diff 처럼 가로로 굴리는 상자 안에서는 가로 스크롤이 먼저, 2단 화면의 목록·상세 안에서는 위의 목록과 상세 오가기가 먼저. 단축키를 켰을 때만'),
    (('b',), '메뉴 접기·펴기(1180px 이상 — 왼쪽 손잡이와 같고 접힘은 기억된다). 코드 화면에서는 위의 줄 blame 띠가 먼저. 단축키를 켰을 때만'),
    (('z',), '집중 보기 켜기·끄기 — 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문을 넓힌다(1180px 이상. 기억하지 않는다 — 다른 화면으로 가거나 새로 열면 풀린다). Esc 로도 푼다. 단축키를 켰을 때만'),
    (('o',), '대화 면의 도구 보기를 묶음 → 줄마다 → 전부 펼침 순으로 바꾼다. 기기마다 기억한다. 단축키를 켰을 때만'),
    (('Enter', 'Space'), '스스로 포커스를 받는 항목(타일)은 Enter 로 열기, 항목 안 접이는 Space 로 열고 닫기'),
    (('[', ']'), '하위 탭 이전·다음(코드 화면에서는 위의 diff 넓히기가 먼저)'),
    (('?',), '이 화면에서 먹는 키만 겹쳐 보기 — 여기(전체 목록)는 그 안의 링크'),
    (('m',), '화면 마킹 켜기·끄기 — 결과 리포트·문서 창에서도 된다. Esc 로도 끈다. 단축키를 켰을 때만'),
    (('Esc',), '입력 벗어나기 · 열린 메뉴 닫기 · 대기 중인 g 취소'),
    (('Ctrl', 'Enter'), '글상자 안에서 그 폼 제출'),
    (('1', '9'), '결정 행의 그 번호 선택지로 답(결정 대기함 · 이슈 상세의 결정 카드)'),
    (('d',), '결정 행의 기본값으로 확정'),
    (('u',), '자동 확정된 결정 되돌림(되돌릴 수 있음 구역)'),
)

# 옛 글이 그대로 옮겨지지 않은 줄 — 옛 글의 머리 → 새 줄에 있어야 할 글.
_REWORDED = {
    # 이슈 #20619 — 행의 ✓ 단추가 걷히고 `x` 는 행 ⋯ 메뉴의 「완료로」와 같은 일을 한다.
    "그 행 완료·되돌리기": "그 행을 완료로 닫는다(행 ⋯ 메뉴의 「완료로」와 같다)",
    # 어긋남 9·#1409 — 명령 팔레트 창은 걷혔고 「# 로 시작하면 이슈만, > 는 이 화면만」은 없는 동작이다.
    "명령 팔레트 — ": "검색 창의 「동작」",
    # 시안 d 「편집 펴기」 + 자리 「이슈 상세」 — 같은 말을 `more` 로 되풀이하지 않는다.
    "편집 펴기(이슈 상세)": "편집 펴기",
    # 판단 2~6·30 — 레일 글자는 늘 보이고 g 뒤 머뭇거리면 글자 표가 뜬다(옛 「1.5초·그동안 배지」는 낡았다).
    "화면 이동 — 1.5초 안에": "0.4초 머뭇거리면 글자 표",
    # 12항 1(글 속 화살표·삼각형 글리프 금지 — 글쇠 상자 안만 된다) — 글 속 기호를 말로 바꿨다. 뜻은 같다.
    "코드 화면의 「파일 안 찾기」 칸으로": "칸 안에서 아래·위 화살표는 걸린 줄 사이 이동",
    "코드 화면에서 선택 확장·축소": "(낱말, 따옴표, 괄호, 줄, 블록, 파일 차례; Alt+Shift+오른쪽·왼쪽 화살표도 같다)",
    "코드 화면에서 커서 낱말의 정의로": "목록(아래·위 화살표로 고르기 · Enter 열기 · Esc 닫기)",
    "접기(▶) 열고 닫기": "접기(삼각형 표시) 열고 닫기 — 커밋·코드 화면의 접힌 파일",
    "대화 면의 도구 보기를": "묶음, 줄마다, 전부 펼침 순으로 바꾼다",
    # #20056 — 기본값이 없고 권장만 있는 결정에도 「제안대로 답」이 서서 d 가 걸린다.
    "결정 행의 기본값으로 확정": "결정 행의 제안대로 답",
    # #20741 — 대화 화면의 z 는 본문과 아래 한 줄만 남긴다. 다른 화면에서 하는 일은 그대로다.
    "집중 보기 켜기·끄기 — 메뉴를 접고": "그 밖의 화면에서는 메뉴를 접고 머리 줄·하위 탭을 숨기고 본문을 넓힌다",
    # #20568 — m 은 자리 고르기만 켜고 끈다. 마크는 쓰는 동안 남고 Esc 로 끄지 않는다(Esc 는 층마다 하나).
    "화면 마킹 켜기·끄기 — 결과 리포트": "화면 마킹의 자리 고르기 켜기·끄기 — 끄면 쓰는 마크는 남는다",
    # #20445 판 1 — 이슈 창이 열린 동안은 j·k 가 이슈를 넘기고 위·아래는 목록 행만 옮긴다. 앞 문장은 같고 뒤를 보탰다.
    "j / k 와 같다 — 다음·이전 항목(": "이슈 창이 열려 있으면 j·k 는 다음·이전 이슈이고 위·아래는 목록 행만 옮긴다",
    # #20794 — 「되돌릴 수 있음」 보기가 「세션이 정한 것」 으로 넓어졌다.
    "자동 확정된 결정 되돌림": "자동 확정된 결정 되돌림(「세션이 정한 것」 보기)",
}


def _names(key_html):
    return (set(re.findall(r"<kbd>(.*?)</kbd>", key_html))
            | set(re.findall(r'<span class="or">(.*?)</span>', key_html)))


def test_old_fixed_is_the_47_lines():
    assert len(OLD_FIXED) == 47


def test_every_old_fixed_key_survives():
    now = keys_page.FIXED
    have = set().union(*(_names(k) for k, _d in now))
    for keys, _d in OLD_FIXED:
        assert set(keys) <= have, keys
    text = [d for _k, d in now]
    for _keys, d in OLD_FIXED:
        swap = next((v for p, v in _REWORDED.items() if d.startswith(p)), None)
        if swap:
            assert any(swap in t for t in text), d
            continue
        assert any(d in t for t in text), d


def test_new_and_changed_rows():
    # 같은 키가 화면마다 있다(`Esc`·`o`) — 키 층 줄 가운데 먼저 나온 줄(「어디서나」)을 본다. 화면 스크립트 줄(`by`, #20292)은 빼고 센다
    by = {r.keys: r for r in reversed(keytable.ROWS) if not r.by or "web/keys.js" in r.by}
    for k in ((";",), ("Home", "End"), ("r",)):
        assert by[k].since == keytable.SINCE and not by[k].chg
    assert by[("↓",)].alt == ("Enter",)
    assert by[("Esc",)].chg == "지금은 화면 맨 위로 빠진다"
    assert by[("1", "–", "9")].chg == "지금은 바로 보낸다" and "10초 뒤 보낸다" in by[("1", "–", "9")].d
    assert by[("r",)].when == "[data-wd-compose], [data-pane=list], [data-ev]"    # 목록 행에서는 동작 판(#20145), 「세션이 정한 것」 줄에서는 고칠 것(#20794)
    assert by[("f",)].when == by[("↓",)].when == "[data-wd-filter], #codef, [data-wd-find]"
    assert by[("1", "–", "9")].when == "button[name=opt], #sessionchat section.dc:not([hidden])"   # 대화 면 결정 카드(#20292 가3)
    assert {r.grp for r in keytable.ROWS} <= set(keytable.GROUPS)
    # 새·바뀜이 아닌 줄은 since 가 없다 — 30일 「새」 표시가 옛 키에 붙지 않게
    assert {r.keys for r in keytable.all_rows() if r.since} == {
        *(("Ctrl", "Shift", x) for x in "KCV"),          # 터미널 창(이슈 #20898)
        ("←", "→", "↑", "↓"), ("j", "k"), ("Backspace",), ("0",), ("[", "]"), ("/",),   # 이슈 둘레(이슈 #20806)
        (";",), ("Home", "End"), ("↑",), ("↓",), ("r",), ("Esc",), ("f",), ("1", "–", "9"), ("s",), ("e",),      # e 는 사진 견주기(이슈 #20792)
        ("p",), ("v",), ("c", "m"), ("←", "→"), ("Enter",), ("a",), ("i",), ("l",),
        ("o",), ("1", "–", "4"), ("1", "–", "5"), ("g", "9"), ("g", "r"), ("Ctrl", "Z"), ("h", "l"), ("클릭",), ("-",), ("=",),
        ("←",), ("Esc", "←"), ("PageUp", "PageDown", "Home", "End"), ("w",), ("Space",), ("Tab", "Enter"), ("Ctrl", "Shift", "Enter"), ("y",), ("↑", "↓"), ("Alt", "G"), ("Alt", "Shift", "C"), ("Alt", "M"), ("Alt", "Enter"), ("Alt", "X"), ("Alt", "U"), ("Shift", "N"), ("Shift", "C"), ("Alt", "-"), ("Alt", "="), ("Shift", "↑", "↓"), ("Alt", "V"), ("Alt", "Shift", "V"), ("Alt", "0"), ("Tab",)} | set(_DESK_KEYS) | _PAN_20292  # Alt G — 검색 창 거르기(#20278), y·↑ ↓ — 따로 열기, 첫 행과 보기 칩·탭 줄 오가기(#20485), Tab Enter — 배치 폰 절 머리(#20223), Space — 스카이라인 다시 보기(#20328 판 3), ←·PageUp… — 대화 면 목록으로·흐름 굴리기(#20252 판 4), -·= — 글자 크기(#20317 판 2),  1–9·Ctrl Z — 안 정함 칸 고르는 판(#20179 판 5), a — 결정 카드 펴기·접기(#20220), i — 이슈 면 바꾸기(#20197), l — 계보 카드로(#20134), o·1–4 — PC 탭(#20228), g 9 — 조수 창(#20243), g r — 보는 저장소 고르개(#20179), h l·클릭 — 내가 할 일 옮기기(#20152), Ctrl Shift Enter — 팀원 마킹 담고 더 찍기(#20442), Shift N — 새 대화(#20544), Shift C — 아이디어 통화(#20896), Alt -·Alt = — 대화 줄 간격(#20662), Shift ↑ ↓ — 「아이디어」 이어 고르기(#20744), Alt V — 음성 메시지(#20347), Alt Shift V — 음성 대화(#20349), Alt Enter — 통화의 지금 보내기(#20871), Alt 0 — 조수 고르기(#20799), Tab — 막힌 이슈 줄의 단추(#20795)
    assert (by[("g", "9")].when, by[("g", "9")].since) == ('[data-sec=""]', "2026-12-11")
    assert (by[("s",)].when, by[("s",)].since, by[("s",)].chg) == ("bar", "2026-12-09", "")
    # 대화 면 키(이슈 #20252 판 4) — 목록 행 → 는 대화로 바뀌었다, t 는 고정, ← 는 목록으로
    assert (by[("←", "→")].since, by[("←", "→")].chg) == ("2026-12-12", "목록 행 → 는 동작 판을 열었다")
    assert (by[("t",)].when, by[("t",)].since) == (
        "[data-pane=list] form[data-pl=pin], #sessionchat .tk-menu [data-act=pin], " + keytable._TALK_PIN + ", #pc .pc-row", "2026-12-12")
    assert "Ctrl+T 는 쓰지 않는다" in by[("t",)].more
    assert (by[("←",)].when, by[("←",)].since) == (".sc.talk a.tk-back", "2026-12-12")
    # 툴팁 끝 키 — 동작 판 「고정」 줄과 대화 면 ⋮ 「이슈 고정」(dev-standards 1절)
    assert {("[data-pane=detail] form[data-pl=pin] button", "t", ""), ("#sessionchat .tk-menu [data-act=pin]", "t", "")} <= set(keytable.ACTS)


def test_font_size_rows():
    """전역 글자 크기 키(이슈 #20317 판 2 작업 5, 판단 15) — 「어디서나」 두 줄, 키 층이 받는다(`by` 비움), 늘 선다(`when` 비움),
    `=` 는 `+` 와 같다. 그림 덮개가 열린 동안은 덮개가 같은 글자를 먹으니 그 줄이 가림을 적는다."""
    rows = {r.keys: r for r in keytable.ROWS if r.grp == "어디서나"}
    dn, up = rows[("-",)], rows[("=",)]
    assert (dn.d, dn.by, dn.when, dn.alt) == ("글자 작게 — 관제소 모든 화면", (), "", ())
    assert (up.d, up.by, up.when, up.alt) == ("글자 크게 — 관제소 모든 화면", (), "", ("+",))
    assert dn.since == up.since == "2026-12-12"
    assert "단축키를 켰을 때만" in dn.more and "단축키를 켰을 때만" in up.more
    media = next(r for r in keytable.ROWS if r.by == ("web/talkmedia.js",))
    assert set(media.hides) == {"+", "-", "="}
    j = json.loads(keytable.as_json())
    got = [(r["k"], r["or"], r["g"], r["w"]) for r in j["rows"] if r["k"] in (["-"], ["="])]
    assert got == [(["-"], [], "어디서나", ""), (["="], ["+"], "어디서나", "")]


# 키 표 대조 시험이 찾아 더한 줄(이슈 #20292 가1·가2·가4·가5) — 저장소 고르개 숫자, 검색 창 바로 열기 넷, Git·DB 작업대, 관전 변경,
# 워크트리 고르기, 그림 덮개 배율, 코드 화면 찾은 줄, 검색 창 안 Alt+P·Alt+T·Ctrl+↑↓, 대화 면 Ctrl+S 임시저장(#20289)
_PAN_20292 = {
    ("0", "–", "9"), ("Ctrl", "N"), ("Ctrl", "Shift", "N"), ("Ctrl", "Alt", "Shift", "N"), ("Ctrl", "Shift", "A"),
    ("t",), (".",), ("c",), ("[", "]"), ("m",), ("u",), ("n",), ("q",), ("x",), ("j", "k"), ("n", "p"), ("1", "–", "9"),
    ("+", "-", "0"), ("n", "Shift", "N"), ("Alt", "P"), ("Alt", "T"), ("Ctrl", "↑", "↓"), ("Ctrl", "S")}


# 칸과 묶음 열세 새 줄의 글쇠 묶음(이슈 #20156 설계 7절, 판 1 계획 작업 9) — `s` 는 옮긴 줄이라 따로 잰다
_DESK_KEYS = (
    ("Alt", "1", "–", "8"), ("Ctrl", "PageDown"),
    ("Ctrl", "1", "–", "3"), ("F6",),
    ("←", "→", "Home", "End"), ("Enter",),
    ("Shift", "←", "→"), ("Ctrl", "Shift", "PageUp", "PageDown"), ("Shift", "F10"), ("1", "–", "3"), ("Alt", "Shift", "1", "–", "3"), ("Delete",),
    ("Ctrl", "Enter"), ("Alt", "←"))


def test_desk_rows():
    """`?` 의 칸과 묶음(#20156 판단 79·118, 설계 7절) — 다섯 묶음에 2·2·2·6·3 줄, `s` 는 「화면 꼴」에서 「그 밖」으로 옮겼다.
    칸 수 키 Alt+Shift+1~3(이슈 #20485)만 시작 날이 다르다. 열넷은 셸이 받은 칸 문서(`html[data-wd-pane]`)에서만 서고, 거르기로 찾으면 「데스크톱 탭 창」이 붙는다."""
    heads = [g for g in keytable.GROUPS if g.startswith("칸과 묶음 — ")]
    assert heads == ["칸과 묶음 — 묶음 오가기", "칸과 묶음 — 칸 고르기", "칸과 묶음 — 탭 줄", "칸과 묶음 — 묶음 짜기",
                     "칸과 묶음 — 그 밖"]
    assert list(keytable.GROUPS[-5:]) == heads
    rows = [[r for r in keytable.ROWS if r.grp == g] for g in heads]
    assert [len(x) for x in rows] == [2, 2, 2, 6, 3] and sum(map(len, rows)) == 15
    flat = [r for x in rows for r in x]
    assert tuple(r.keys for r in flat if r.keys != ("s",)) == _DESK_KEYS and flat[-1].keys == ("s",)
    for r in flat[:-1]:
        since = "2026-12-17" if r.keys == ("Alt", "Shift", "1", "–", "3") else keytable.DESK_SINCE
        assert (r.when, r.where, r.since, r.chg) == ("html[data-wd-pane]", "데스크톱 탭 창", since, ""), r.keys
    dt.date.fromisoformat(keytable.DESK_SINCE)                     # `fresh()` 가 읽는다 — 날짜가 아니면 `/keys` 가 터진다
    layer = [r for r in keytable.ROWS if not r.by or "web/keys.js" in r.by]     # Git 작업대의 `s`(즐겨찾기, #20292)는 그 화면 줄이다
    assert not [r for r in layer if r.grp == "화면 꼴" and r.keys == ("s",)]
    assert [r.keys for r in layer].count(("s",)) == 1              # 옮겼다 — 둘이면 셸에서 `?` 에 두 번 선다
    by = {r.keys: r for r in flat}
    assert by[("Alt", "1", "–", "8")].alt == ("Alt", "9") and by[("Ctrl", "PageDown")].alt == ("Ctrl", "PageUp")
    assert by[("F6",)].alt == ("Shift", "F6") and by[("Shift", "F10")].alt == ("메뉴 키",)
    assert by[("Ctrl", "Enter")].d == "(링크·고른 행에서) 지금 묶음을 두고 뒤에 낱탭으로 열기 — 가운데 클릭도 같다"
    j = keytable.as_json()
    assert "data-desk" not in j and "wdslot" not in j               # 폰 바이트 시험의 표지(`tests/test_desk.py`)


def test_face_switch_row():
    """이슈 정보 면 ↔ 대화 면 `i`(이슈 #20197) — 면 전환(`nav.faces`)이 있는 화면에서만 서고, 툴팁 끝 키는 지금 면이 아닌 탭에만 단다.
    `i` 는 코드 화면의 「구현」 줄(접이)과 따로다 — 큰 표의 `i` 는 이 줄과 아이디어의 「이슈로」(이슈 #20856) 둘이고
    두 화면은 겹치지 않는다."""
    idea, r = [r for r in keytable.ROWS if r.keys == ("i",)]
    assert (idea.when, idea.where) == (keytable._THOUGHTS, "아이디어")
    assert (r.grp, r.when, r.where, r.since, r.chg) == ("화면 꼴", "nav.faces", "이슈 화면", "2026-12-10", "")
    assert ("nav.faces a:not([aria-current])", "i", "") in keytable.ACTS
    assert any(c.keys == ("i",) and c.when == keytable._CODE for c in keytable._CODE_ROWS)


def test_perf_rows_live_on_perf_tab_only():
    """현황 성능 탭 키 다섯(이슈 #20163)과 PC 줄(#20559) — 그 화면(`[data-perf]`)에서만 되고, 같은 글쇠의 옛 줄(p 화면 보내기·Enter 행 열기·← → 칸
    오가기)은 그대로 남는다. 마킹·보내기 줄은 그 글자를 제 것으로 쓰는 화면에서 빠진다(`data-nokey`)."""
    perf = [r for r in keytable.ROWS if r.where == "현황 › 성능"]
    assert [r.keys for r in perf] == [("p",), ("v",), ("c", "m"), ("←", "→"), ("Enter",), ("j", "k")]
    assert {r.when for r in perf} == {"[data-perf]"} and {r.grp for r in perf} == {"화면 꼴"}
    assert {r.since for r in perf} == {"2026-12-09", "2026-12-19"}      # 뒤는 등록 PC 줄(#20559)
    for k in (("p",), ("Enter",), ("←", "→")):              # 칸과 묶음(#20156)의 셸 줄과 다른 화면 줄(Git 작업대 p, #20292)·대화 면 오가기 Enter(#20301)는 따로 센다
        assert len([r for r in keytable.ROWS if r.keys == k and r.when != keytable._DESK
                    and r.where in ("", "현황 › 성능")]) == 2, k
    by = {r.keys: r for r in keytable.ROWS if r.where != "현황 › 성능" and (not r.by or "web/keys.js" in r.by)}
    assert by[("m",)].when == ".topmark:not([data-nokey])" and by[("p",)].when == ".topsend:not([data-nokey])"
    assert (".topmark:not([data-nokey])", "m", "") in keytable.ACTS


def test_pc_rows_live_on_pc_tab_only():
    """현황 PC 탭 키 둘(이슈 #20228 판 2, K6) — 그 화면(`[data-pcs]`)에서만 서고, 대화 면의 `o`(도구 보기)는 그대로 남는다."""
    *pc, t = [r for r in keytable.ROWS if r.where == "현황 › PC"]
    assert (t.keys, t.when, t.by) == (("t",), "[data-pcs] [data-t]", ("web/termopen.js",))          # PC 에 붙기가 켜져 있을 때만(이슈 #20898)
    assert [r.keys for r in pc] == [("o",), ("1", "–", "4")]
    assert {r.when for r in pc} == {"[data-pcs]"} and {r.grp for r in pc} == {"화면 꼴"} and {r.since for r in pc} == {"2026-12-11"}
    assert {".sc.talk", "[data-pcs]"} <= {r.when for r in keytable.ROWS if r.keys == ("o",)}


def test_term_window_rows():
    """터미널 창에서 관제소가 받는 글쇠는 셋뿐이다(이슈 #20898 판단 9)."""
    rows = [r for r in keytable.ROWS if r.by == ("web/term.js",)]
    assert [r.keys for r in rows] == [("Ctrl", "Shift", x) for x in "KCV"] and {r.when for r in rows} == {"#term[data-cfg]"}


def test_settings_pc_rows_live_on_the_settings_card_only():
    """설정 「PC」 카드의 키 — `o`(판 안 빼 두기 메뉴)와 `Esc`(판 닫기)는 그 카드(`#sec-pc`)가 있는 화면에서만, `c`(명령 복사)는 거기 명령이 섰을 때만 선다."""
    rows = [r for r in keytable.ROWS if r.where == "설정 › PC"]
    assert {r.keys: (r.when, r.since) for r in rows} == {("o",): ("#sec-pc", "2026-12-11"), ("Esc",): ("#sec-pc", "2026-12-11"),
                                                         ("c",): ("#sec-pc .pc-copy", "2026-12-26")}
    assert {r.grp for r in rows} == {"화면 꼴"}


def test_fresh_window():
    r = next(x for x in keytable.ROWS if x.keys == (";",))
    s = dt.date.fromisoformat(keytable.SINCE)
    assert keytable.fresh(r, s) == "새" and keytable.fresh(r, s + dt.timedelta(29)) == "새"
    assert keytable.fresh(r, s + dt.timedelta(30)) == "" and keytable.fresh(r, s - dt.timedelta(1)) == ""
    esc = next(x for x in keytable.ROWS if x.keys == ("Esc",))
    assert keytable.fresh(esc, s) == "바뀜"
    j = next(x for x in keytable.ROWS if x.keys == ("j", "k"))
    assert keytable.fresh(j, s) == ""


def test_json_is_overlay_only():
    raw = keytable.as_json()
    j = json.loads(raw)
    assert "more" not in raw and "since" not in raw
    assert j["groups"] == list(keytable.GROUPS)
    assert [f["t"] for f in j["folds"]] == ["코드 화면에서만", "검색 창 안에서만"]
    assert ["button.sq[name=opt]", "", "숫자 키 없음"] in j["acts"]
    assert set(j["rows"][0]) == {"k", "or", "g", "d", "w", "at"}
    # `more` 글이 겹침에 새지 않는다(판단 17 — 200자 줄로 다시 밀리지 않게)
    assert "레일 항목 옆에 글자 배지" not in raw


def test_hides_ride_the_overlay_json():
    """가림(이슈 #20292, 결정 20292.1) — `hides` 는 겹침 JSON 의 `h` 로 가림이 있는 줄에만 싣고, `by` 는 싣지 않는다.
    `p`·`m` 을 가리는 화면 줄은 늘 「어디서나」 글자만 가린다."""
    j = json.loads(keytable.as_json())
    rows = j["rows"] + [r for f in j["folds"] for r in f["rows"]]
    assert all(set(r) <= {"k", "or", "g", "d", "w", "at", "h"} for r in rows)
    gb = [r for r in rows if r.get("at") == "Git 작업대" and r.get("h")]
    assert sorted(x for r in gb for x in r["h"]) == ["[", "]", "m", "p", "s"]
    assert {r["w"] for r in gb} == {"#gb-root", "#gb-root .gb-panes.gb-diffmode"}     # [·] 는 차이 보기에서만 가린다(리뷰 I1)
    assert [r["h"] for r in rows if r.get("at") == "DB" and r.get("h")] == [["n"], ["[", "]"]]
    assert sum(1 for r in keytable.all_rows() if r.hides) == sum(1 for r in rows if "h" in r)


def test_acts_cover_ruling_45():
    sels = [a[0] for a in keytable.ACTS]
    for s in ("a.ditem[data-hk]", ".dfold", ".topsearch:not([data-nokey])", ".topmark", ".topsend", '[data-ra-k="done"]',
              "details.rowmenu>summary", "form.def button[type=submit]", "form.rev button[type=submit]",
              "button[name=opt]:not(.sq)", "[data-tabs] a.chip", "[data-wd-help]"):
        assert any(s in x for x in sels), s
    # 안 단다 — 거르기 칸·새 이슈 선택자(판단 45)
    assert not any("data-wd-filter" in x or "#new" in x for x in sels)
    # z 의 단추는 대화 면의 집중 보기 들어가기 하나다(#20741)
    assert [a[0] for a in keytable.ACTS if a[1] == "z"] == [".tk-fon"]


def test_key_html():
    assert keytable.key_html(("Ctrl", "K")) == "<kbd>Ctrl</kbd><kbd>K</kbd>"
    assert keytable.key_html(("1", "–", "9")) == '<kbd>1</kbd><span class="or">–</span><kbd>9</kbd>'
    assert keytable.key_html(("j", "k"), ("↑", "↓")) == \
        '<kbd>j</kbd><kbd>k</kbd><span class="or">또는</span><kbd>↑</kbd><kbd>↓</kbd>'
    assert keytable.key_html(("<",)) == "<kbd>&lt;</kbd>"


def test_fixed_is_the_table():
    assert keys_page.FIXED == keytable.fixed_rows()
    assert len(keys_page.FIXED) == len(keytable.all_rows())


def test_keytable_is_data_only():        # ui 를 import 하면 ui → keytable → ui 순환
    tree = ast.parse(pathlib.Path(keytable.__file__).read_text(encoding="utf-8"))
    names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"ui", "hotkeys", "keys_page", "tracker"}


def test_keys_asset_carries_the_table():
    body = ui.shell_asset(ui.KEYS_JS_URL[len("/assets/"):])[0].decode()
    assert body.startswith("window._WDKEYS=" + keytable.as_json() + ";")
    assert body.index("window._WDKEYS=") < body.index("window._hk")


def test_shift_n_is_the_global_new_talk_key():
    """`Shift+N`(이슈 #20544 판단 3) — 「어디서나」 줄이고 키 층(`web/keys.js`)이 받는다. 코드 화면의 걸린 줄 이전·다음 줄이 `n` 을 가리면 이 줄도 함께 가려진다
    (겹침 도움말이 가림 글자의 Shift 짝을 같이 뺀다)."""
    import os
    row = next(r for r in keytable.all_rows() if r.keys == ("Shift", "N"))
    assert row.grp == "어디서나" and row.d == "새 대화" and not row.by and not row.hides and row.since
    code = next(r for r in keytable.all_rows() if r.keys == ("n", "Shift", "N"))
    assert "n" in code.hides and "Shift+N 은 이전" in code.more
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "keys.js"), encoding="utf-8").read()
    assert "if(c==='n'&&e.shiftKey){e.preventDefault();newTalk();return;}" in js         # 맨 `n`(새 이슈)보다 앞이다
    assert "w.wdPlain.fresh()" in js and "u=WDB+'/talk#new'" in js and "go(u)" in js
    # 틀 속에서 눌렀을 때(수리 2): 탭 셸은 셸을 다시 읽지 않고 wdDesk 로, 그 밖의 틀은 맨 위 문서를 옮긴다(올라가는 겹 수를 3 으로 자르지 않는다)
    body = js.split("function newTalk(){")[1].split("/* /code 레일의 트리 필터로")[0]
    assert "deskTalk(w.wdDesk,u)" in js and "D.reveal(t.id)" in js and "if(w===w.top)break;" in body and "i<3" not in body
    assert "ks.length===2&&ks[0]==='Shift'&&!!hid[String(ks[1]).toLowerCase()]" in js      # 동작은 test_keys_layer_js.test_hidden_letter_takes_only_its_shift_pair


def test_row_keys_unique_and_stable():
    got = keytable.row_keys()
    ks = [k for k, _r, _f in got]
    assert len(set(ks)) == len(ks) == len(keytable.ROWS) + sum(len(r) for _t, r in keytable.FOLDS)
    assert [r for _k, r, _f in got] == list(keytable.all_rows())
    assert "Esc@화면 마킹 띠" in ks and "Esc@화면 마킹 띠~2" in ks
    assert keytable.row_keys() == got


def test_toolbar_menus_carry_no_dot_key():
    """도구줄의 짜임 단추와 ⋯ 에는 `.` 이 붙지 않는다(이슈 #20619) — `.` 은 목록 커서가 있는 행의 메뉴만 연다(`web/keys.js` menu).
    키 표는 앞 줄이 먼저 맞으니 도구줄 줄(키가 빈 줄)이 행 메뉴 줄보다 앞이어야 한다. 행 메뉴의 `.` 는 그대로다."""
    sels = [a[0] for a in keytable.ACTS]
    bar = sels.index(".wf-bar>details.rowmenu>summary")
    row = sels.index("details.rowmenu>summary")
    assert bar < row and keytable.ACTS[bar][1] == "" and keytable.ACTS[row][1] == "."
