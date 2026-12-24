"""개인 모드 「내 메뉴」의 브라우저 자산 계약(이슈 #1647 설계 6.1·6.4) — 팀 자산 셋(`team.css`·`team_boot.js`·
`team_menu.js`)과 검색 창이 「팀 또는 mine」 표식을 타는 글자, 폰 메뉴 시트(`sheet.js`)의 mine 갈래와 그 갈래가 읽는
드로어 DOM.

JS 는 문자열로만 잰다(`test_phone_sheet.py` 꼴). 손짓·배치는 `tests/live/phone-sheet.mjs` 의 `[M*]` 가 잰다. 분기점과의 줄
대조(`team.css` 를 되돌리면 지운 줄 0)는 git 이 필요해 여기 넣지 않는다 — 계획 「측정 여섯」 7.4 가 잰다.
"""
import os
import re
import sys
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui  # noqa: E402
from test_my_menu import TEN, _drawn, mine  # noqa: E402,F401 — mine 은 픽스처다
from test_fold_menu import _selectors  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _web(name):
    with open(os.path.join(WD, "web", name), encoding="utf-8") as f:
        return f.read()


# ── 팀 자산 셋 넓히기(Task 5) ─────────────────────────────────────────────────

def test_team_css_widen_is_one_form_only():
    """`:is(` 로 시작하는 선택자는 모두 정확히 `:is(html.team,html.mine)` 로 시작한다 — 다른 `:is` 꼴이 끼면 특정도
    동일성 논증(두 인자가 같아 0,1,1, 설계 6.1)이 깨진다."""
    sels = _selectors(ui.TEAM_CSS)
    widened = [s for s in sels if s.startswith(":is(")]
    assert widened, "넓힌 선택자가 없다 — 이 그물이 비었다"
    assert all(s.startswith(":is(html.team,html.mine)") for s in widened), \
        [s for s in widened if not s.startswith(":is(html.team,html.mine)")]
    assert not [s for s in sels if s.startswith("html.team")], "넓히지 않은 팀 선택자가 남았다"


def test_team_css_mine_rules_only_add():
    """개인 전용 규칙(`html.mine …`)은 넓힌 규칙과 따로 선다 — 팀 화면에는 `html.mine` 이 없어 닿지 않는다."""
    for s in _selectors(ui.TEAM_CSS):
        if s.startswith("html.mine"):
            assert "html.team" not in s, s


def test_team_boot_and_menu_js_take_team_or_mine():
    boot = ui.TEAM_BOOT_JS
    assert "if(h.classList.contains('team')||h.classList.contains('mine'))" in boot
    assert "add('tjs')" in boot and "wd.navtools" in boot
    assert "if(!H.classList.contains('team')&&!H.classList.contains('mine'))return;" in ui.TEAM_MENU_JS


def test_searchwin_empty_input_takes_team_or_mine():
    js = _web("searchwin.js")
    assert "var cl = document.documentElement.classList, team = cl.contains('team') || cl.contains('mine'), out = [];" in js
    assert "if (empty && team && !s.first) return;" in js


def test_searchwin_team_identity_checks_stay():
    """`isTeam()`(25행)은 팀 정체성 갈래다 — 넓히지 않는다(설계 6.1)."""
    js = _web("searchwin.js")
    assert "function isTeam(){ return document.documentElement.classList.contains('team'); }" in js
    assert "contains('mine')" not in js.split("function isTeam()", 1)[1].split("}", 1)[0]


# ── 폰 메뉴 시트의 mine 갈래(Task 6) ──────────────────────────────────────────

# `tests/live/team_menu_mapping.py`(지킬 시험)가 `sheet.js` 에서 이 글자로 팀 갈래를 잰다 — mine 갈래가 지우면 안 된다.
MAPPING_SENTENCES = (
    "if (t.closest('body > nav .nmenu') && openMenu())",
    "var html = TEAM ? menuHtml()",
    "if (TEAM) { openMenu(href || ''); return; }",       # 길게 누른 칸 주소를 싣는다(이슈 #20485 판단 28)
    "var g = TEAM ? null : curGroup();",
    "if (TEAM) for (var fp in FIRST) seen[fp] = 1;",
    "if (FIRST[href]) return;",
    "'<div class=\"ssect\">빠른 이동</div>'",
    "headHtml('menu', '메뉴', null)",
)


def test_sheet_keeps_the_team_mapping_sentences():
    js = ui.SHEET_JS
    missing = [s for s in MAPPING_SENTENCES if s not in js]
    assert not missing, missing
    cut = js.split("function menuHtml(from)", 1)[1].split("function openMenu", 1)[0]
    assert "data-peek" not in cut and "data-all" not in cut
    assert "a.ditem:has(>.mcnt)[data-hk]::after{margin-left:0;" in ui.CSS       # 숫자의 꼴은 공통 자산에 산다(이슈 #20115)


def test_sheet_mine_reads_picks_and_edit_from_the_drawer():
    from test_phone_sheet import PATH_LITERAL
    js = ui.SHEET_JS
    assert "var MINE = document.documentElement.classList.contains('mine');" in js
    assert "hasAttribute('data-edit')" in js
    assert "if (MINE) PICKS.forEach(function(c){ seen[c.path] = 1; });" in js
    assert "if (MINE)" in js.split("function menuHtml(from)", 1)[1].split("function openMenu", 1)[0]
    assert PATH_LITERAL.findall(js) == []


def test_sheet_mine_copy():
    js = ui.SHEET_JS
    for s in ("내 메뉴 — 아홉째부터", "내 메뉴 — 다섯째~여덟째", "도구 모두", "최근·대화", "보기·고치기", "내 메뉴 고치기"):   # 판단 58, 탭 셋은 이슈 #20677
        assert s in js, s


def test_sheet_mine_rules_in_team_css_start_with_mine():
    """시트의 위쪽 칸·바닥·탭 줄 규칙은 개인 전용이라 `html.mine` 으로 시작한다(설계 6.1, 꼴은 이슈 #20677)."""
    mine_sels = [s for s in _selectors(ui.TEAM_CSS) if s.startswith("html.mine")]
    for cls in (".smstage", ".smfoot", ".smtab", ".smside"):
        assert any(cls in s for s in mine_sels), cls
    # 열자마자 스크롤 없이 보인다(판단 51) — 바닥은 줄지 않고 위쪽 칸만 줄며 그 안에서 구른다
    assert "html.mine .smfoot{flex:none;" in ui.TEAM_CSS and re.search(r"html\.mine \.smstage\{flex:0 1 \d+px;min-height:\d+px;overflow-y:auto", ui.TEAM_CSS)


class _Kids(HTMLParser):
    """`aside.drawer` 의 직계 자식 [(태그, 속성 dict, 글)] — 시트의 `readTeamMenu` 가 도는 그 단이다."""

    VOID = {"input", "br", "img", "meta", "link", "hr"}

    def __init__(self):
        super().__init__()
        self.depth, self.inside, self.kids = 0, False, []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "aside" and "drawer" in a.get("class", "").split():
            self.inside, self.depth = True, 0
            return
        if not self.inside:
            return
        if self.depth == 0:
            self.kids.append([tag, a, ""])
        if tag not in self.VOID:
            self.depth += 1

    def handle_endtag(self, tag):
        if not self.inside:
            return
        if self.depth == 0 and tag == "aside":
            self.inside = False
            return
        if tag not in self.VOID:
            self.depth -= 1

    def handle_data(self, data):
        if self.inside and self.depth >= 1 and self.kids:
            self.kids[-1][2] += data


def _kids(html):
    k = _Kids()
    k.feed(html)
    return k.kids


def _cls(a):
    return a.get("class", "").split()


def test_drawer_renders_what_the_mine_sheet_reads(mine, monkeypatch):
    """시트가 읽는 표식이 드로어에 실제로 실린다 — 고른 줄은 직계 `a.ditem`(`.sub` 아님) 고른 순서, 끝 줄은
    `data-edit` 하나, 하단 탭은 앞 넷 + 「메뉴」, 묶음 머리마다 `data-g`."""
    mine(TEN)
    kids = _kids(ui.drawer("/"))
    picks = [a["href"] for t, a, _x in kids if t == "a" and "ditem" in _cls(a) and "sub" not in _cls(a)]
    assert picks == _drawn(TEN)                    # 「이슈」 뒤 「기술지원」 자동 자리(`ui.FIELD_AFTER`, #20243 판단 5)
    edits = [a for _t, a, _x in kids if a.get("data-edit") == "1"]
    assert len(edits) == 1 and edits[0]["href"] == "/settings/menu" and "ditem" in _cls(edits[0])
    nav = ui.nav("/")
    assert re.findall(r'<a href="([^"]+)" class="(?!nsearch)', nav) == list(TEN[:4])
    assert nav.count('<label class="nmenu') == 1
    heads = [(a, x.strip()) for t, a, x in kids if t == "div" and "dsect" in _cls(a)]
    groups = [(a, x) for a, x in heads if x != "바로가기"]
    assert groups and all(a.get("data-g") and x.endswith(" 묶음") for a, x in groups), groups
    # 끝 줄은 마지막 화면 줄이다 — 바로가기 절이 없는 설치에서는 끝 줄 바로 앞 절이 마지막 묶음이라, 시트가 끝 줄을
    # 묶음 칸에서 걸러야 한다(readTeamMenu 의 MINE 갈래)
    i_edit = next(i for i, (_t, a, _x) in enumerate(kids) if a.get("data-edit") == "1")
    # 화면 줄(a.ditem)만 센다 — 그 뒤 레일 바닥 줄(`a.drfoot`, #2345 판단 20)은 시트가 안 읽는 화면 칸 밖이다.
    assert not [a for t, a, _x in kids[i_edit + 1:]
                if t == "a" and "ditem" in _cls(a) and a.get("href", "").startswith("/")]
