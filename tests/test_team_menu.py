"""팀 모드 메뉴(이슈 #1346 설계 5.3, 구현 #1350) — 첫 단계 표와 그 파생, 「도구 모두」 안의 전수와 순서, 아이디 줄,
팀 표식, 폰 시트 팀 갈래의 계약, 결정·머지 큐 칸의 내 몫 개수.

`config.is_team()` 은 부를 때 읽으므로(`tests/test_console_mode.py`) 모드를 바꿔 가며 잰다. 개인 모드가 그대로인지는
`test_personal_menu_golden.py` 가 잰다. 개수 갈래는 시험 DB 에 행을 심어 잰다 — 팀 DB 와 개인 트래커 사본에는 몫 칸을
채운 행이 없다(스펙 5.3).
"""
import os
import re
import sqlite3
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import auth  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import hotkeys  # noqa: E402
import keys_page  # noqa: E402
import menu_counts  # noqa: E402
import merge_queue  # noqa: E402
import palette  # noqa: E402
import people  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

TIER = ("/", "/issues", "/decisions", "/merge")


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    yield


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    yield


def _screens():
    return [p for p, _l, _g in hotkeys.screens()]


def _drawer_children(html):
    """`aside.drawer` 의 직계 자식 여는 태그들(머리 `.dhead` 안은 뺀다)."""
    body = html.split('<aside class="drawer">', 1)[1].rsplit("</aside>", 1)[0]
    body = body.split("</label></div>", 1)[1]          # 머리(.dhead) 끝
    return body


# ── 첫 단계 표와 파생 ─────────────────────────────────────────────────────────

def test_first_tier_table_is_one_table_per_mode(team):
    assert ui.FIRST_TIER == {"team": TIER, "personal": ()}
    assert ui.first_tier() == TIER


def test_personal_first_tier_is_empty(personal):
    assert ui.first_tier() == ()


def test_population_tables_are_untouched(team):
    """NAV 다섯 묶음은 그대로다(모집단) — 팀 모드에서도 hotkeys.screens()·팔레트·screen_tiles 가 같은 화면을 돈다."""
    assert [p for p, _l, _i in ui.NAV] == ["/", "/issues", "/docs", "/inbox", "/infra"]
    first, loose, groups = ui.fold_layout()
    folded = [p for p, _l, _i in first] + [p for p, _l, _i in loose] + [p for *_x, items in groups for p, _l, _i in items]
    assert sorted(folded) == sorted(_screens())
    assert len(folded) == len(set(folded))


def test_fold_order_rule(team):
    """결정 3·7 — 첫 단계 넷을 빼고, 첫 단계 줄과 이름이 같은 묶음(「지금」)은 머리를 빼서 남은 칸이 맨 앞."""
    first, loose, groups = ui.fold_layout()
    assert [p for p, _l, _i in first] == list(TIER)
    assert [lb for _p, lb, _i in first] == ["지금", "이슈", "결정", "머지 큐"]
    assert "/delegate" in [p for p, _l, _i in loose]
    assert [g[1] for g in groups] == ["작업", "기록", "인박스", "시스템"]
    assert all(p not in TIER for *_x, items in groups for p, _l, _i in items)


def test_bottom_tabs_are_four_plus_menu(team):
    html = ui.nav("/issues")
    hrefs = re.findall(r'<a href="([^"]+)"', html)
    assert hrefs == list(TIER)
    assert '<label class="nmenu" for="mtog">' in html and ">메뉴</label>" in html
    assert '<a href="/issues" class="on">' in html


def test_bottom_tab_lit_states(team):
    """결정 5·21 — 첫 단계 화면은 그 칸, 접힌 화면은 「메뉴」, 메뉴 밖 주소는 아무것도 안 켜진다."""
    assert 'class="nmenu on"' in ui.nav("/plan")
    assert 'class="nmenu on"' in ui.nav("/search")
    assert 'class="on"' not in ui.nav("/plan")
    out = ui.nav("/nope")
    assert ' on"' not in out and 'class="on"' not in out
    assert 'class="nmenu on"' not in ui.nav("/decisions")


def test_subnav_rule(team):
    """결정 6 — 첫 단계 화면에는 서브탭이 없고, 접힌 화면은 첫 단계를 뺀 형제가 둘 이상일 때만."""
    for p in TIER:
        assert ui.subnav(p) == "", p
    # 형제 수로 갈린다 — 플러그인을 끈 설치에서 「지금」 묶음의 남은 칸은 맡길 거리 하나라 서브탭이 없다
    now_rest = [p for p, _l, _i in ui.SUBNAV["/"] if p not in TIER]
    assert (ui.subnav("/delegate") == "") == (len(now_rest) < 2)
    docs_rest = [p for p, _l, _i in ui.SUBNAV["/docs"] if p not in TIER]
    assert (ui.subnav("/docs") == "") == (len(docs_rest) < 2)
    assert ui.subnav("/search") == ""
    plan = ui.subnav("/plan")
    chips = re.findall(r'href="([^"]+)"', plan)
    assert "/plan" in chips and "/issues" not in chips and "/decisions" not in chips and "/merge" not in chips
    assert len(chips) >= 2
    inbox = re.findall(r'href="([^"]+)"', ui.subnav("/notifications"))
    # 개인 전용 화면(`ui.PERSONAL_ONLY`, 「내 할 일」 이슈 #1478)은 팀 서브탭에 안 선다
    assert inbox == [p for p, _l, _i in ui.SUBNAV["/inbox"] if p not in ui.PERSONAL_ONLY]
    assert "/todos" not in inbox


def test_app_shortcuts_are_three(team):
    sc = ui.manifest("", True)["shortcuts"]
    assert [s["url"] for s in sc] == ["/issues", "/decisions", "/merge"]
    assert [s["name"] for s in sc] == ["이슈", "결정", "머지 큐"]
    assert ui.manifest("/wd", True)["shortcuts"][0]["url"] == "/wd/issues"


def test_personal_app_shortcuts_unchanged(personal):
    assert [s["url"] for s in ui.manifest("", False)["shortcuts"]] == ["/issues", "/docs", "/inbox", "/infra"]


# ── 레일·드로어 ───────────────────────────────────────────────────────────────

def test_drawer_head_is_first_tier_then_tools(team):
    html = ui.drawer("/issues")
    kids = _drawer_children(html)
    heads = re.findall(r'<a class="ditem( on)?" href="([^"]+)"', kids)
    assert [h for _on, h in heads] == list(TIER)      # 머리는 첫 단계 넷뿐(.sub·.tfold 없음)
    i_tools = kids.index('class="dtools"')
    assert all(kids.index(f'href="{p}"') < i_tools for p in TIER)
    assert '<button class="dtools" type="button" aria-expanded="false">' in kids
    assert 'expand_more' in kids and "도구 모두</button>" in kids
    assert '<div class="dtoolsh">도구 모두</div>' in kids     # 1180px 미만 드로어의 머리 글(결정 46)


def test_drawer_tools_holds_every_screen_search_and_links(team, monkeypatch):
    """드로어 전 화면 수록(test_menu 의 계약) — 팀 모드에서도 첫 단계 밖 화면은 모두 「도구 모두」 안(.tfold)에 있다."""
    monkeypatch.setattr(ui, "EXT_LINKS", [("code", "code-server", "/o")])
    html = ui.drawer("/")
    kids = _drawer_children(html)
    tl = re.findall(r'<a class="ditem sub tfold(?: on)?" href="([^"]+)"', kids)
    assert sorted(tl) == sorted([p for p in _screens() if p not in TIER] + ["/search", "/o"])
    assert '<div class="dsect tfold">바로가기</div>' in kids
    # 순서(결정 3): 맡길 거리가 머리 없이 맨 앞, 「지금」 머리 없음, 그 뒤 작업·기록·인박스·시스템·검색·바로가기
    assert tl[0] == "/delegate"
    heads = re.findall(r'<div class="dsect tfold"(?: data-g="[^"]*")?>([^<]+)</div>', kids)
    assert heads == ["작업", "기록", "인박스", "시스템", "바로가기"]
    assert kids.index('href="/search"') > kids.index('href="/keys"')
    assert kids.index('href="/search"') < kids.index("바로가기")
    # 직계 자식(관문 2회차 답 7) — 「도구 모두」 안을 요소 하나로 감싸지 않는다
    assert "<div class=\"tools" not in kids and "<details" not in kids


def test_drawer_rows_keep_hotkey_attrs(team):
    """g 키가 `a.ditem[data-hk]` 를 찾는다 — 접힌 줄도 DOM 에 남고 글자를 갖는다(결정 22)."""
    html = ui.drawer("/")
    for p in _screens():
        ch = ui.hotkeys().get(p, "")
        if ch:
            assert re.search(rf'href="{re.escape(p)}"[^>]*data-hk="{re.escape(ch)}"', html), p


def test_quick_cells_marked_for_sheet(team):
    html = ui.drawer("/")
    quick = re.findall(r'href="([^"]+)"[^>]*data-quick="1"', html)
    assert quick == [p for p, _l, _i in ui.fold_layout()[1]] + ["/search"]
    assert quick[0] == "/delegate"


def test_group_heads_in_fold_are_text_only(team):
    """접힘 안 묶음 머리는 글자만 — 아이콘 없음(시안 토큰 계획, 결정 51 의 시트도 같다)."""
    kids = _drawer_children(ui.drawer("/"))
    for m in re.finditer(r'<div class="dsect tfold"[^>]*>(.*?)</div>', kids):
        assert "msr" not in m.group(1)


# ── 팀 표식 · 자산 ─────────────────────────────────────────────────────────────

def test_team_marker_only_in_team_html(team):
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert html.startswith('<!doctype html><html lang="ko" class="team">')
    assert ui.TEAM_CSS_URL in html and ui.TEAM_BOOT_URL in html and ui.TEAM_MENU_JS_URL in html
    assert html.index(ui.TEAM_BOOT_URL) < html.index(ui.SHELL_CSS_URL) < html.index(ui.TEAM_CSS_URL)


def test_no_team_marker_in_personal_html(personal):
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert html.startswith('<!doctype html><html lang="ko"><meta')
    for u in (ui.TEAM_CSS_URL, ui.TEAM_BOOT_URL, ui.TEAM_MENU_JS_URL):
        assert u not in html
    assert "도구 모두" not in html and "dme" not in html


def _selectors(css):                       # 괄호 밖 쉼표로만 가른다 — :is(a,b) 는 한 선택자다
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{", css):
        s = m.group(1).strip()
        if s.startswith("@"):
            continue
        depth, cur = 0, ""
        for ch in s:
            depth += (ch == "(") - (ch == ")")
            if ch == "," and depth == 0:
                out.append(cur.strip()); cur = ""
            else:
                cur += ch
        out.append(cur.strip())
    return out


def test_team_assets_rules_all_under_team_marker():
    """팀 CSS 의 모든 선택자는 `html.team` 으로 시작한다(스펙 5.2 측정 2 의 정신 — 이 파일이 어디 실려도 개인 화면에 안 닿는다)."""
    sels = _selectors(ui.TEAM_CSS)  # 설계 #1647 8절 「일부러 고치는 시험」
    heads = (":is(html.team,html.mine)", "html.mine")  # 설계 #1647 8절 「일부러 고치는 시험」
    assert sels and all(x.startswith(heads) for x in sels), [x for x in sels if not x.startswith(heads)]  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "if(!H.classList.contains('team')&&!H.classList.contains('mine'))return;" in ui.TEAM_MENU_JS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "contains('mine')" in ui.TEAM_BOOT_JS and "wd.navtools" in ui.TEAM_BOOT_JS  # 설계 #1647 8절 「일부러 고치는 시험」


def test_nochrome_team_page_has_no_menu(team):
    html = ui.page("이슈", "<p>b</p>", active="/issues", chrome=False)
    assert '<html lang="ko" class="team">' in html
    assert "<aside" not in html and ui.TEAM_CSS_URL not in html


# ── 아이디 줄(결정 8) ─────────────────────────────────────────────────────────

MENU = {"login": "ada", "role": "admin", "csrf": "C5RF", "at": "15:14",
        "counts": {"/decisions": {"n": 1}, "/merge": {"n": 0, "fail": 0, "wait": 0, "team": 0}}}


def test_me_row_with_logout_form(team, monkeypatch):
    monkeypatch.setattr(ui, "_MENU_SOURCE", lambda: MENU)
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    me = re.search(r'<div class="dme">.*?</div>', html).group(0)
    assert "<b>ada</b> · 관리자" in me
    assert 'action="/logout"' in me and 'name="token" value="C5RF"' in me and ">로그아웃</button>" in me
    assert html.index('class="dme"') > html.index('class="dtools"')      # 맨 아래


def test_me_row_only_for_cookie_login(team, monkeypatch):
    monkeypatch.setattr(ui, "_MENU_SOURCE", lambda: None)
    assert "dme" not in ui.page("이슈", "<p>b</p>", active="/issues")
    for via in ("executor", "session", "service", "none", "shared"):
        monkeypatch.setattr(auth, "current", lambda via=via: auth.Principal(7, "member", via))
        assert menu_counts.menu() is None, via


def test_me_row_member_label(team, monkeypatch):
    monkeypatch.setattr(ui, "_MENU_SOURCE", lambda: {**MENU, "login": "bo", "role": "member"})
    assert "<b>bo</b> · 멤버" in ui.drawer("/", ui._team_menu())


def test_menu_source_failure_draws_nothing(team, monkeypatch):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(ui, "_MENU_SOURCE", boom)
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert "dme" not in html and "mcnt" not in html


# ── 개수 그리기(결정 31~38·43·48) ─────────────────────────────────────────────

def _menu(dec, mer):
    return {"login": "ada", "role": "admin", "csrf": "c", "at": "15:14", "counts": {"/decisions": dec, "/merge": mer}}


def test_count_zero_draws_nothing(team):
    m = _menu({"n": 0}, {"n": 0, "fail": 0, "wait": 0, "team": 0})
    for html in (ui.drawer("/", m), ui.nav("/", m)):
        assert "mcnt" not in html and "내 몫" not in html


def test_count_number_and_99_plus(team):
    m = _menu({"n": 3}, {"n": 120, "fail": 100, "wait": 20, "team": None})
    for html in (ui.drawer("/", m), ui.nav("/", m)):
        assert '<span class="srlive"> — 내 몫 3건</span>' in html
        assert 'title="내 몫 결정 3건 · 15:14 기준">3</span>' in html
        assert '<span class="srlive"> — 내 몫 120건</span>' in html
        assert 'title="내 몫 머지 120건(실패 100 · 승인 대기 20) · 15:14 기준">99+</span>' in html
        assert 'aria-hidden="true"' in html and "aria-live" not in html


def test_admin_merge_title_has_team_queue(team):
    m = _menu({"n": 0}, {"n": 3, "fail": 1, "wait": 0, "team": 2})
    assert "내 몫 머지 3건(실패 1 · 승인 대기 0 · 팀 큐 승인 2) · 15:14 기준" in ui.drawer("/", m)


def test_count_failure_is_dash_per_cell(team):
    m = _menu({"n": None}, {"n": 2, "fail": 2, "wait": 0, "team": None})
    html = ui.drawer("/", m)
    dec = re.search(r'href="/decisions".*?</a>', html).group(0)
    mer = re.search(r'href="/merge".*?</a>', html).group(0)
    assert '<span class="srlive"> — 내 몫을 못 셌다</span>' in dec
    assert 'title="내 몫 결정을 못 셌다 · 15:14 기준 — 결정 화면에서 직접 본다">—</span>' in dec
    assert ">2</span>" in mer and "못 셌다" not in mer
    m2 = _menu({"n": 1}, {"n": None})
    assert 'title="내 몫 머지를 못 셌다 · 15:14 기준 — 머지 큐 화면에서 직접 본다">—</span>' in ui.nav("/", m2)


def test_counts_only_on_decisions_and_merge(team):
    """결정 32·49 — 「지금」 칸·이슈 칸에는 달지 않는다(원천이 실어 보내도)."""
    m = {**_menu({"n": 1}, {"n": 1, "fail": 1, "wait": 0, "team": None}),
         "counts": {"/": {"n": 5}, "/issues": {"n": 5}, "/decisions": {"n": 1}, "/merge": {"n": 1}}}
    for html in (ui.drawer("/", m), ui.nav("/", m)):
        assert html.count("mcnt") == 2
        assert "mcnt" not in re.search(r'href="/"[^>]*>.*?</a>', html).group(0)
        assert "mcnt" not in re.search(r'href="/issues"[^>]*>.*?</a>', html).group(0)


def test_personal_never_counts(personal, monkeypatch):
    called = []
    monkeypatch.setattr(ui, "_MENU_SOURCE", lambda: called.append(1) or MENU)
    html = ui.page("이슈", "<p>b</p>", active="/issues")
    assert not called
    assert "mcnt" not in html and "srlive\"> — 내 몫" not in html and "기준" not in html
    assert menu_counts.menu() is None


# ── 팔레트 · /keys · /infra 화면 카드(결정 7) ──────────────────────────────────

def test_palette_team_order_and_first(team):
    c = tracker.connect()
    try:
        scr = palette.items(c)["screens"]
    finally:
        c.close()
    assert sorted(s["path"] for s in scr) == sorted(_screens())
    assert [s["path"] for s in scr[:4]] == list(TIER)
    assert all(s.get("first") for s in scr[:4]) and not any(s.get("first") for s in scr[4:])
    n_loose = len(ui.fold_layout()[1])
    assert scr[4]["path"] == "/delegate" and scr[4]["group"] == ""
    assert all(s["group"] == "" for s in scr[:4 + n_loose]) and all(s["group"] for s in scr[4 + n_loose:])


def test_palette_js_team_empty_input():
    """팀 모드 빈 입력의 화면 묶음은 첫 단계 넷 + 새 이슈다(결정 7). 팔레트 창은 #1409 에서 검색 창의 「동작」이 됐다 —
    같은 규칙이 창(`web/searchwin.js` `screenRows`)에 있다. 첫 단계 표시(`first`)는 서버가 0층 화면 목록에 싣는다."""
    import os
    with open(os.path.join(os.path.dirname(ui.__file__), "web", "searchwin.js"), encoding="utf-8") as f:
        js = f.read()
    assert "var cl = document.documentElement.classList, team = cl.contains('team') || cl.contains('mine'), out = [];" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "if (empty && team && !s.first) return;" in js
    assert "key: 'a:#new', title: '새 이슈'" in js


def test_keys_team_top_four_then_details(team):
    html = keys_page.render_page("T", errors=(), values=hotkeys.factory(), enabled=True)
    assert html.count('<details class="kfold">') == 1
    top, fold = html.split('<details class="kfold">', 1)
    slot_names = {hotkeys.form_name(p) for p, _l, _g in hotkeys.slots()}
    names = [n for n in re.findall(r'name="(hk[^"]*)"', top) if n in slot_names]
    assert names == [hotkeys.form_name(p) for p in TIER]
    assert 'class="sect"' not in top.split("화면 이동 — ")[1]      # 넷은 머리 없이(카드 이름은 #2345 판단 19)
    inner = re.findall(r'name="(hk[^"]*)"', fold)
    assert sorted(names + inner) == sorted(hotkeys.form_name(p) for p, _l, _g in hotkeys.slots())
    assert inner[0] == hotkeys.form_name("/delegate")                    # 맡길 거리 머리 없이 맨 앞
    assert "<summary>도구 모두</summary>" in fold
    for p in TIER + ("/delegate", "/plan"):
        assert f'id="{hotkeys.form_name(p)}"' in html


def test_keys_details_open_on_error_inside(team):
    vals = hotkeys.factory()
    errs = [("/plan", "미배정")]
    html = keys_page.render_page("T", errors=errs, values=vals, enabled=True)
    assert '<details class="kfold" open>' in html
    html2 = keys_page.render_page("T", errors=[("/issues", "미배정")], values=vals, enabled=True)
    assert '<details class="kfold">' in html2


def test_screen_tiles_team(team):
    out = console.screen_tiles()
    rows = re.findall(r'<div class="chips">(.*?)</div>', out)
    assert re.findall(r'href="([^"]+)"', rows[0]) == list(TIER)
    assert re.findall(r'href="([^"]+)"', rows[1]) == [p for p, _l, _i in ui.fold_layout()[1]]
    assert out.index("</div><div class=\"meta\">") > out.index("/delegate")
    allp = re.findall(r'class="chip" href="([^"]+)"', out)
    assert sorted(allp) == sorted(_screens())
    assert "지금</div>" not in out          # 「지금」 묶음 머리 없음


# ── 폰 시트 팀 갈래의 계약(test_phone_sheet 꼴) ───────────────────────────────

def test_sheet_team_branch_contract():
    js = ui.SHEET_JS
    assert "var MINE = document.documentElement.classList.contains('mine');" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    assert "var TEAM = document.documentElement.classList.contains('team') || MINE;" in js  # 설계 #1647 8절 「일부러 고치는 시험」
    # 시트를 여는 세 길 — 「메뉴」 칸, 띠 위로 쓸기(sdStart open), 칸 길게 누르기
    assert "if (t.closest('body > nav .nmenu') && openMenu())" in js
    assert "var html = TEAM ? menuHtml() : (g ? groupHtml(g) : allHtml());" in js
    assert "if (TEAM) { openMenu(); return; }" in js
    assert "e.target.closest(TEAM ? 'body > nav a[href],body > nav .nmenu' : 'body > nav a[href]')" in js
    # 켜진 첫 단계 칸 다시 누르기는 가로채지 않는다 — 팀 갈래가 openHere 보다 먼저 돌아간다
    i_team = js.index("if (TEAM) {\n      /* 팀: 켜진 첫 단계 칸을 다시 누르면")
    assert i_team < js.index("if (openHere()) { e.preventDefault(); haptic(8); }")
    # 빠른 이동 거르기 — 고정 칸(data-quick, 첫 단계 제외)과 최근 칩(seen)
    assert "if (FIRST[href]) return;" in js and "if (el.hasAttribute('data-quick')) LOOSE.push(rec);" in js
    assert "if (TEAM) for (var fp in FIRST) seen[fp] = 1;" in js
    # 팀 시트 「빠른 이동」 머리에는 아이콘이 없다(결정 51), 묶음 머리도 글자만
    assert "'<div class=\"ssect\">빠른 이동</div>'" in js
    assert "'<div class=\"ssect\">' + esc(g.label) + '</div>'" in js


def test_sheet_personal_branches_unchanged():
    """개인 갈래의 손맛 값과 문장은 그대로다(결정 12 — 손맛 값 문턱 6px · 길게 누르기 430ms · 닫기 26~64px)."""
    js = ui.SHEET_JS
    assert "}, 430) };" in js
    assert "Math.max(26, Math.min(64, room * 0.45))" in js
    assert "if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;" in js
    assert "if (openHere()) { e.preventDefault(); haptic(8); }" in js


def test_drawer_renders_what_the_team_sheet_reads(team):
    html = ui.drawer("/plan") + ui.nav("/plan")
    for gpath in ("/issues", "/docs", "/inbox", "/infra"):
        assert f'<div class="dsect tfold" data-g="{gpath}">' in html
    assert 'data-quick="1"' in html and '<label class="nmenu on" for="mtog">' in html


# ── 내 몫 개수 갈래 표(스펙 5.3) ──────────────────────────────────────────────

@pytest.fixture
def db(team):
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _user(c, login, role="member"):
    return people.add(c, login, role=role)


def _issue(c, title="일", owner=None):
    iid = tracker.create(c, title, size="S")
    if owner is not None:
        c.execute("UPDATE issue SET owner_user=? WHERE id=?", (owner, iid))
        c.commit()
    return iid


def _decision(c, iid, state="open"):
    did = tracker.add_decision(c, iid, title="A 냐 B 냐", body="", options=("A", "B"))
    if state != "open":
        c.execute("UPDATE issue_decision SET state=? WHERE id=?", (state, did))
        c.commit()
    return did


def test_decision_count_branches(db):
    me, other = _user(db, "me"), _user(db, "other")
    i_owner = _issue(db, "내가 담당", owner=me)
    _decision(db, i_owner)                                        # 담당자가 나 → 센다
    i_sess = _issue(db, "내가 시킨 세션")
    tracker.add_session(db, i_sess, "t", user=me)
    _decision(db, i_sess)                                         # 마지막 세션을 시킨 사람이 나 → 센다
    i_free = _issue(db, "아무도 아님")
    _decision(db, i_free)                                         # 담당자도 세션도 없음 → 모두에게 센다
    i_other = _issue(db, "남의 이슈", owner=other)
    _decision(db, i_other)                                        # 남의 이슈 → 안 센다
    i_closed = _issue(db, "닫힌 결정", owner=me)
    _decision(db, i_closed, state="answered")                     # 닫힌 결정 → 안 센다
    i_arch = _issue(db, "보관", owner=me)
    db.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (i_arch,))
    db.commit()
    _decision(db, i_arch)                                         # 보관 이슈의 열린 결정 → 센다
    i_last_other = _issue(db, "세션은 남이 마지막")
    tracker.add_session(db, i_last_other, "t1", user=me)
    tracker.add_session(db, i_last_other, "t2", user=other)
    _decision(db, i_last_other)                                   # 마지막 세션이 남 → 안 센다
    assert menu_counts.decision_count(db, me) == 4
    assert menu_counts.decision_count(db, other) == 3             # 남의 이슈 · 아무도 아님 · 마지막 세션
    # 세션 물음은 세지 않는다 — 결정 표(issue_decision) 밖이다
    assert "issue_session_ask" not in menu_counts.decision_count.__code__.co_consts


def _req(c, iid, branch, state, executor):
    rid = tracker.merge_req_create(c, iid, branch, "green")
    assert rid, branch
    c.execute("UPDATE merge_request SET state=?, executor=? WHERE id=?", (state, executor, rid))
    c.commit()
    return rid


@pytest.fixture
def merge_world(db, monkeypatch):
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    me, other = _user(db, "me"), _user(db, "other")
    admin = _user(db, "boss", role="admin")
    mine, _t = people.executor_new(db, me, "pc")
    theirs, _t = people.executor_new(db, other, "pc")
    iid = _issue(db)
    w = {"db": db, "me": me, "other": other, "admin": admin, "mine": mine, "theirs": theirs, "iid": iid}
    w["fail_mine"] = _req(db, iid, "f/mine", "failed", mine)              # 센다
    w["wait_mine"] = _req(db, iid, "w/mine", "waiting", mine)             # 센다
    old = _req(db, iid, "f/superseded", "failed", mine)                   # 뒤 요청이 있는 실패 → 안 센다
    db.execute("UPDATE merge_request SET state='canceled' WHERE id=?", (old,))
    db.commit()
    w["superseded"] = _req(db, iid, "f/superseded", "failed", mine)
    db.execute("UPDATE merge_request SET state='failed' WHERE id=?", (old,))
    db.commit()
    w["superseded_old"] = old
    w["in_base"] = _req(db, iid, "f/inbase", "failed", mine)              # 메모가 참 → 안 센다
    w["stale"] = _req(db, iid, "f/stale", "failed", mine)                 # 메모가 낡음 → 센다
    _req(db, iid, "f/theirs", "failed", theirs)                           # 남의 실행기 → 안 센다
    _req(db, iid, "f/empty", "failed", "")                                # 실행기 칸 빔 → 안 센다
    _req(db, iid, "f/norow", "failed", "ghost-exec")                      # 실행기 행 없음 → 안 센다
    db.execute("INSERT INTO executor(id, user_id, name, created) VALUES('ownerless', 0, 'x', '2026-01-01')")
    db.commit()
    _req(db, iid, "f/ownerless", "failed", "ownerless")                   # 주인 빈 실행기 → 안 센다
    gone = _issue(db, "지워질 이슈")
    _req(db, gone, "f/gone", "failed", mine)                              # 이슈 행 없음 → 안 센다
    db.execute("DELETE FROM issue WHERE id=?", (gone,))
    db.commit()
    import time
    rows = {r["id"]: dict(r) for r in db.execute("SELECT * FROM merge_request")}
    key = lambda rid: (merge_queue._repo_of(rows[rid]), rows[rid]["branch"], rows[rid]["base"], rid)  # noqa: E731
    merge_queue._IN_BASE_MEMO[key(w["in_base"])] = (time.monotonic(), True)
    merge_queue._IN_BASE_MEMO[key(w["stale"])] = (time.monotonic() - merge_queue.IN_BASE_TTL_S - 1, True)
    return w


def test_merge_count_branches(merge_world):
    w = merge_world
    n, fails, waits, team = menu_counts.merge_count(w["db"], w["me"], admin=False)
    # 내 실패 · 뒤 요청 있는 실패의 「뒤」(f/superseded 새 행) · 낡은 메모 실패 = 3, 승인 대기 1
    assert (fails, waits, team) == (3, 1, None)
    assert n == 4
    assert menu_counts.merge_count(w["db"], w["other"], admin=False)[:3] == (1, 1, 0)


def test_merge_count_memo_none_counts(merge_world):
    """메모가 없거나 낡아 in_base 가 None 이면 그 실패는 남아 세어진다(결정 39·40) — git 을 부르지 않는다."""
    w = merge_world
    row = dict(w["db"].execute("SELECT * FROM merge_request WHERE id=?", (w["stale"],)).fetchone())
    assert menu_counts.memo_in_base(row) is None
    row2 = dict(w["db"].execute("SELECT * FROM merge_request WHERE id=?", (w["in_base"],)).fetchone())
    assert menu_counts.memo_in_base(row2) is True


def test_team_queue_waiting_counts_for_admin_only(merge_world):
    w = merge_world
    db = w["db"]
    tracker.sub_insert(db, repo="edge", base="develop", requested_by=w["me"], executor=w["mine"],
                       trigger="manual", head_sha="a", src_origin_sha="b", commits=1, requests=[],
                       bundle="", state="waiting")
    tracker.sub_insert(db, repo="edge", base="develop", requested_by=w["me"], executor=w["mine"],
                       trigger="manual", head_sha="a", src_origin_sha="b", commits=1, requests=[],
                       bundle="", state="landed")
    assert menu_counts.merge_count(db, w["admin"], admin=True) == (1, 0, 0, 1)
    assert menu_counts.merge_count(db, w["me"], admin=False)[3] is None


def test_numbers_only_for_people_who_can_press(merge_world, monkeypatch):
    """숫자는 누를 수 있는 사람에게만 선다 — 주인·남·관리자·실행기 행 없음 넷에 대해 `request_action_allowed` 가
    허락하는 사람과 개수가 서는 사람이 같다. 팀 큐 손 승인은 `TEAM_POST_PERMS["approve"]` 를 같은 표에 더한다."""
    w = merge_world
    db = w["db"]
    norow = db.execute("SELECT id FROM merge_request WHERE branch='f/norow'").fetchone()[0]
    theirs = db.execute("SELECT id FROM merge_request WHERE branch='f/theirs'").fetchone()[0]
    cases = {"주인": w["fail_mine"], "남": theirs, "실행기 행 없음": norow, "승인 대기": w["wait_mine"]}
    people_ = {"me": (w["me"], "member"), "other": (w["other"], "member"), "admin": (w["admin"], "admin")}
    tracker_counted = {}
    for who, (uid, role) in people_.items():
        rows = [dict(r) for r in db.execute("SELECT id, issue_id, repo, branch, base, state, executor FROM merge_request")]
        owners = {r["id"]: r["user_id"] for r in db.execute("SELECT id, user_id FROM executor")}
        have = {r[0] for r in db.execute("SELECT id FROM issue")}
        rows = [r for r in rows if r["issue_id"] in have]       # 이슈 행 없음은 아무의 몫도 아니다(결정 41)
        live = {r["id"] for r in merge_queue.open_failures(rows, in_base=menu_counts.memo_in_base)} | {
            r["id"] for r in rows if r["state"] == "waiting"}
        tracker_counted[who] = {rid for rid in live
                                for r in rows if r["id"] == rid and r["executor"] and owners.get(r["executor"]) == uid}
        p = auth.Principal(uid, role, "cookie")
        for name, rid in cases.items():
            action = "approve" if name == "승인 대기" else "retry"
            allowed = merge_queue.request_action_allowed(f"/merge/{rid}/{action}", p)
            counted = rid in tracker_counted[who]
            assert allowed == counted, (who, name, allowed, counted)
    # 셈 함수 자체도 같은 표에 선다(위 재구성과 menu_counts 가 같은 수를 낸다)
    for who, (uid, _role) in people_.items():
        _n, fails, waits, _t = menu_counts.merge_count(db, uid, admin=False)
        assert fails + waits == len(tracker_counted[who]), who
    # 팀 큐 손 승인 — 진입 권한 표와 개수가 같은 사람에게 선다
    perm = merge_queue.TEAM_POST_PERMS["approve"]
    for who, (uid, role) in people_.items():
        p = auth.Principal(uid, role, "cookie")
        assert people.can(p, perm) == (menu_counts.merge_count(db, uid, admin=people.can(p, perm))[3] is not None), who


def test_menu_cells_fail_independently(team, monkeypatch):
    c = tracker.connect()
    try:
        uid = _user(c, "solo")
    finally:
        c.close()
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(uid, "member", "cookie", csrf="x"))

    def bad(*_a, **_k):
        raise sqlite3.OperationalError("잠김")
    monkeypatch.setattr(menu_counts, "decision_count", bad)
    m = menu_counts.menu()
    assert m["counts"]["/decisions"] == {"n": None}
    assert m["counts"]["/merge"]["n"] == 0
    assert m["login"] == "solo" and m["role"] == "member" and re.fullmatch(r"\d\d:\d\d", m["at"])



def test_menu_cell_unexpected_error_stays_in_its_cell(team, monkeypatch):
    """sqlite 밖의 예외(예: 머지 큐 쪽 AttributeError)도 그 칸만 「—」 — 아이디 줄과 다른 칸은 남는다(결정 48)."""
    c = tracker.connect()
    try:
        uid = _user(c, "solo2")
    finally:
        c.close()
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(uid, "member", "cookie", csrf="x"))

    def bad(*_a, **_k):
        raise AttributeError("저장소 칸 없음")
    monkeypatch.setattr(menu_counts, "merge_count", bad)
    m = menu_counts.menu()
    assert m["counts"]["/merge"] == {"n": None}
    assert m["counts"]["/decisions"]["n"] == 0
    assert m["login"] == "solo2"


def test_tools_fold_needs_boot_so_no_script_leaves_rail_open():
    """「도구 모두」 접기는 부트가 html.tjs 를 붙인 뒤에만 — 스크립트가 없으면 단추를 숨기고 레일은 펼친 채다."""
    assert "add('tjs')" in ui.TEAM_BOOT_JS
    assert ":is(html.team,html.mine).tjs:not(.navtools) aside.drawer>.tfold:not(.on){display:none}" in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert ":is(html.team,html.mine):not(.tjs) .dtools{display:none}" in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」
    assert ":is(html.team,html.mine):not(.navtools) aside.drawer>.tfold" not in ui.TEAM_CSS  # 설계 #1647 8절 「일부러 고치는 시험」

def test_live_team_console_renders_counts_and_me_row(monkeypatch, tmp_path):
    """소켓까지 — 쿠키 로그인 관리자의 화면에 아이디 줄과 개수가 서고, 개수는 요청마다 다시 센다(결정 34)."""
    from test_pool_console import Who
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")

    def _no_proc(*a, **kw):
        raise OSError("team menu console: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    import sesstoken
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()
    from helpers import LiveConsole
    lc = LiveConsole()
    with lc:
        ada = Who(lc, "ada", "admin")
        st, _h, text = lc.request("GET", "/issues", ada.cookie)
        assert st == 200
        assert '<html lang="ko" class="team">' in text
        assert "<b>ada</b> · 관리자" in text and f'value="{ada.csrf}"' in text
        assert "mcnt" not in text                      # 아직 몫 0
        c = tracker.connect()
        try:
            iid = _issue(c, "답할 일")
            _decision(c, iid)
        finally:
            c.close()
        st, _h, text = lc.request("GET", "/issues", ada.cookie)
        assert '<span class="srlive"> — 내 몫 1건</span>' in text
        assert text.count('class="badge mcnt"') == 2       # 레일 + 하단 탭
