"""한 창 여러 칸(이슈 #20088) 판 1 작업 1 — 칸 모드(`wdslot=1`)와 셸 문서 내기(서버 몫).

셸 문서는 켬 표지 · `Sec-Fetch-Dest: document` · `Sec-CH-UA-Mobile: ?0` · 끔 질의 없음이 모두 설 때만 나간다. 켬 표지는 두 길 모두
주소의 `desk=1` 하나다(이슈 #20219 — 옛 쿠키 `wd_desk` 는 읽지 않는다). 폰·힌트 없는 요청은 어느 길이든 지금 바이트
그대로여야 한다(공유 묶음을 고치지 않는다).
"""
import hashlib
import os
import pathlib
import re
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import desk  # noqa: E402
import statusbar  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, fake_ops, relay_request  # noqa: E402
from test_base_path import _plain_console, _settled as _settled_get  # noqa: E402

MENU = ["/", "/issues", "/decisions", "/merge", "/code", "/infra", "/infra/claude"]
DOC = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-CH-UA-Mobile": "?0"}
ON = dict(DOC)          # 켬 표지는 쿠키가 아니라 주소의 `desk=1` 이다 — 셸을 기대하는 곳이 질의를 싣는다
TOKEN = "desk-token"
FORM_CT = "application/x-www-form-urlencoded"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(desk, "PLAIN", False)      # 셸을 재는 파일 — 루트 conftest 가 켠 「셸 없음」 값을 푼다
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_desk_boot(False)
    ui.set_desk_window("tabs")
    yield
    ui.set_desk_window("tabs")
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_desk_boot(False)


# ── 순수 판정 ─────────────────────────────────────────────────────────────────

def test_screen_key():
    assert desk.screen_key("/issues/20060", MENU) == "issue"
    assert desk.screen_key("/issues/20060/talk", MENU) == "issue"
    assert desk.screen_key("/issues/20060/around", MENU) == "issue"      # 이슈 둘레(#20806) — 새로 읽어도 그림이 남는다
    assert desk.screen_key("/issues/20060/around.json", MENU) is None
    assert desk.screen_key("/issues/20060/att/x", MENU) is None     # 첨부·리포트 같은 하위 주소는 셸에 싸지 않는다
    assert desk.screen_key("/issues/20060/report/3", MENU) is None
    assert desk.screen_key("/issues/20060/talk/x", MENU) is None
    assert desk.screen_key("/issues", MENU) == "/issues"
    assert desk.screen_key("/", MENU) == "/issues"          # 들머리 302 의 갈 곳(#20145 판 2) — 옛 `/` 칸이 이슈 칸과 갈리지 않게
    assert desk.screen_key("/infra/claude/x", MENU) == "/infra/claude"
    assert desk.screen_key("/infra", MENU) == "/infra"
    assert desk.screen_key("/ai/s/abc", MENU) is None
    assert desk.screen_key("/reports/5", MENU) is None
    for p in ("/river", "/map", "/skyline"):                     # 메뉴 칸이 없는 이슈 탭(#20906) — 자료와 하위 주소는 아니다
        assert desk.screen_key(p, MENU) == p
        assert desk.screen_key(p + ".json", MENU) is None and desk.screen_key(p + "/x", MENU) is None
    assert desk.screen_key("/issuesx", MENU) is None          # 접두는 경로 마디로만 — `/issues` 가 `/issuesx` 를 먹지 않는다


def test_every_issue_tab_boots_the_shell():
    """이슈 화면의 탭은 어느 것이든 주소로 열면 셸로 갈아타고, 그 셸 주소를 새로 읽어도 셸이다 — 탭을 더하고 `_ISSUE_TABS` 를 빠뜨리면 진다(#20906)."""
    import flow_view as fv
    html = fv.tabs_html({}, fv.CHAINS_TAB)
    paths = {urllib.parse.urlsplit(h.replace("&amp;", "&")).path for h in re.findall(r'href="([^"]+)"', html)}
    assert {"/issues", *desk._ISSUE_TABS} <= paths
    for p in paths:
        for q in ({}, {"repo": ["watchdog"], "from": ["2026-12-20"]}):
            assert desk.boot_wanted("GET", p, q, DOC), p
            assert desk.wants_shell("GET", p, {**q, "desk": ["1"]}, DOC), p
        assert not desk.boot_wanted("GET", p, {"desk": ["0"]}, DOC), p


def test_screen_key_ignores_tab():
    """열쇠는 경로만 보고 질의는 보지 않는다 — 옛 기술지원 탭 주소(`/issues?t=field`, #20243 판 3 부터 `/field` 로 302)가 칸에 남아도 이슈 칸 하나다."""
    for target in ("/issues", "/issues?t=field", "/issues?t=field&q=%EB%A8%B8%EC%A7%80"):
        assert desk.screen_key(urllib.parse.urlsplit(target).path, MENU) == "/issues"
    assert desk._gate("GET", "/issues", {"t": ["field"]}, ON)        # 질의 `t` 는 셸 끔 질의가 아니다


def test_hint_reader():
    assert desk.desktop_hint({"Sec-CH-UA-Mobile": "?0"}) is True
    assert desk.desktop_hint({"Sec-CH-UA-Mobile": "?1"}) is False
    assert desk.desktop_hint({}) is False


def test_menu_rows_follow_drawer_population():
    rows = desk.menu_rows()
    paths = [p for p, _l, _i in rows]
    assert len(paths) == len(set(paths))
    for gpath, glabel, gic in ui.NAV:
        for p, _l, _i in ui.drawer_items(gpath, glabel, gic) or [(gpath, glabel, gic)]:
            assert p in paths, p
    assert all(isinstance(lb, str) and lb and isinstance(ic, str) for _p, lb, ic in rows)


def test_wants_shell_gate():
    q = {"desk": ["1"]}
    assert desk.wants_shell("GET", "/issues", q, ON) is True
    assert desk.wants_shell("GET", "/issues", {}, ON) is False              # 켬 표지(`desk=1`)가 없으면 셸이 아니다
    assert desk.wants_shell("GET", "/issues", {"desk": ["0"]}, ON) is False
    assert desk.wants_shell("GET", "/issues", q, {**ON, "Sec-Fetch-Dest": "iframe"}) is False
    assert desk.wants_shell("GET", "/issues", q, {**ON, "Sec-CH-UA-Mobile": "?1"}) is False
    assert desk.wants_shell("GET", "/issues", q, {k: v for k, v in ON.items() if k != "Sec-CH-UA-Mobile"}) is False
    assert desk.wants_shell("GET", "/issues", {**q, "chrome": ["0"]}, ON) is False
    assert desk.wants_shell("GET", "/issues", {**q, "wdslot": ["1"]}, ON) is False
    assert desk.wants_shell("GET", "/issues", {**q, "slot": ["1"]}, ON) is True      # `slot` 은 칸 표시가 아니다(JVM 슬롯 매개변수)
    assert desk.wants_shell("POST", "/issues", q, ON) is False
    assert desk.wants_shell("GET", "/issues", {**q, "view": ["list"]}, ON) is True


def test_old_cookie_is_ignored():
    """옛 쿠키 `wd_desk` 는 읽지 않는다(설계 3.1, 그물 1) — 켬·끔 어느 값이어도 쿠키 없을 때와 같다."""
    for cookie in ("wd_desk=1", "wd_desk=0"):
        h = {**DOC, "Cookie": cookie}
        assert desk.wants_shell("GET", "/issues", {}, h) is desk.wants_shell("GET", "/issues", {}, DOC) is False
        assert desk.wants_shell("GET", "/issues", {"desk": ["1"]}, h) is True
        assert desk.boot_wanted("GET", "/issues", {}, h) is desk.boot_wanted("GET", "/issues", {}, DOC) is True


def test_single_window_also_has_a_shell():
    """설정이 「한 화면씩」이어도 셸도 부트도 「탭으로」와 같은 조건으로 선다(이슈 #20445 판 2) — 설정은 셸의 꼴만 가른다."""
    for v in ("tabs", "single"):
        ui.set_desk_window(v)
        assert desk.wants_shell("GET", "/issues", {"desk": ["1"]}, ON) is True, v
        assert desk.boot_wanted("GET", "/issues", {}, ON) is True, v
        assert desk.wants_shell("GET", "/issues", {}, ON) is False, v
        assert desk.boot_wanted("GET", "/issues", {"desk": ["1"]}, ON) is False, v


def test_plain_flag_turns_the_shell_off():
    """`desk.PLAIN`(시험·사본 콘솔만 세운다)이면 설정이 무엇이든 셸도 부트도 없다 — 주소에 남은 `desk=1` 도 지금 화면으로 열린다."""
    for v in ("tabs", "single"):
        ui.set_desk_window(v)
        desk.PLAIN = True
        assert desk.wants_shell("GET", "/issues", {"desk": ["1"]}, ON) is False
        assert desk.boot_wanted("GET", "/issues", {}, ON) is False
        desk.PLAIN = False


def test_solo_shell_shape():
    """칸 하나 셸(`solo=True`) — 몸에 `data-desk-solo`, 탭 줄은 감춘 채 서고 조수 단추는 없다. 상태 표시줄(뼈대·스크립트·CSS)은 탭 셸과 같게 선다(이슈 #20485 4-4). 조수 창은 그대로다."""
    solo = desk.render_shell("/issues", stamp=("b", 1), solo=True)
    tabs = desk.render_shell("/issues", stamp=("b", 1))
    assert "data-desk-solo" in solo and "data-desk-solo" not in tabs
    assert '<footer class="sb"' in solo and '<footer class="sb"' in tabs
    assert ui.STATUSBAR_JS_URL in solo and ui.STATUSBAR_CSS_URL in solo
    assert ui.STATUSBAR_JS_URL in tabs and ui.STATUSBAR_CSS_URL in tabs
    assert 'id="desk-sec"' not in solo and 'id="desk-sec"' in tabs
    assert re.search(r'<div role="tablist" id="desk-strip"[^>]* hidden>', solo)
    assert 'id="desk-strip"' in tabs and not re.search(r'id="desk-strip"[^>]* hidden>', tabs)
    for keep in ('id="secwin"', ui.SECRETARY_JS_URL, ui.SECWIN_JS_URL, ui.POPOUT_JS_URL, 'id="desk-slots"', 'data-desk-target="/issues"'):
        assert keep in solo, keep


def test_render_shell_default_follows_the_setting():
    """`solo` 를 안 주면 설정을 따른다 — 「한 화면씩」이면 칸 하나 셸, 「탭으로」면 지금 셸. 명시한 값이 앞선다."""
    ui.set_desk_window("single")
    assert "data-desk-solo" in desk.render_shell("/issues", stamp=("b", 1))
    assert "data-desk-solo" not in desk.render_shell("/issues", stamp=("b", 1), solo=False)
    ui.set_desk_window("tabs")
    assert "data-desk-solo" not in desk.render_shell("/issues", stamp=("b", 1))
    assert "data-desk-solo" in desk.render_shell("/issues", stamp=("b", 1), solo=True)


def test_warm_window():
    """DB → `ui` 캐시. 행이 없으면 공장값(탭으로)이고, 모르는 값은 탭으로 읽는다."""
    c = tracker.connect()
    try:
        assert desk.warm_window(c) is True and ui.desk_window() == "tabs"
        tracker.setting_set(c, "desk.window", "single")
        assert desk.warm_window(c) is True and ui.desk_window() == "single"
    finally:
        c.close()
    ui.set_desk_window("tabs")
    assert desk.warm_window() is True and ui.desk_window() == "single"      # 제 연결로도 읽는다(콘솔 기동)
    ui.set_desk_window("bogus")
    assert ui.desk_window() == "tabs"


def test_single_window_over_http(monkeypatch):
    """설정 화면에서 바로 남기면(부분 POST 204) 다음 문서부터 바뀐다 — 두 값 모두 셸과 부트가 서고, 「한 화면씩」의 셸은 칸 하나(`data-desk-solo`)다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        def shell():
            _s, _h, html = c.request("GET", "/keys?desk=1", ON)
            _s, _h, plain = c.request("GET", "/keys", ON)
            return 'id="desk-strip"' in html, ui.DESKBOOT_URL in plain, "data-desk-solo" in html
        assert shell() == (True, True, False)
        for v, want in (("single", (True, True, True)), ("tabs", (True, True, False))):
            body = urllib.parse.urlencode({"token": TOKEN, "_live": "1", "desk_window": v})
            s, _h, _b = c.request("POST", "/settings/save", {"Content-Type": FORM_CT}, body)
            assert s == 204 and shell() == want, v


def test_boot_never_on_shell_address():
    """질의에 `desk=1` 이 있는 문서에는 부트가 없다 — 셸이 섰거나 `_gate` 가 막았다(끝없는 갈아타기 그물)."""
    assert not desk.boot_wanted("GET", "/issues", {"desk": ["1"]}, DOC)
    assert not desk.boot_wanted("GET", "/issues", {"desk": ["1"], "chrome": ["0"]}, DOC)


def test_isolated_documents_are_not_wrapped():
    """출처를 끊은 문서(시안·미리보기)는 칸에 서지 못한다(셸이 읽지 못해 「이 칸을 열지 못했다」가 된다) — 메뉴 경로 아래여도 셸도 부트도 없다."""
    for p in ("/show/8d8ddcff/proto.html", "/show/8d8ddcff/", "/code/watchdog/main/preview/specs/x.html",
              "/screen/x/" + "a" * 40 + "/i.html", "/issues/5/report/7/a/p.html"):
        assert desk.wants_shell("GET", p, {}, ON) is False, p
        assert desk.wants_shell("GET", p, {"desk": ["1"]}, DOC) is False, p
        assert desk.boot_wanted("GET", p, {}, ON) is False, p
    for p in ("/show", "/code/watchdog/main/blob/specs/x.html"):
        assert desk.wants_shell("GET", p, {"desk": ["1"]}, ON) is True, p


# ── 칸 모드 화면 ─────────────────────────────────────────────────────────────

def _body_tag(html):
    return re.search(r"<body[^>]*>", html).group(0)


def test_slot_page_parts():
    with LiveConsole() as c:
        s, full = c.get("/issues")
        s2, html = c.get("/issues?wdslot=1")
    assert s == 200 and s2 == 200
    assert 'class="slot"' in _body_tag(html)
    for mark in ('id="mtog"', 'id="fabtog"', 'class="fabmain"', '<aside class="drawer">', 'class="topmenu"',
                 'class="sheet"', "<nav>", ui.SHEET_JS_URL, ui.NAVFOLD_BOOT_URL):
        assert mark in full, mark                                  # 대조군 — 크롬 켬 화면엔 다 있다
        assert mark not in html, mark
    assert 'data-subnav="/issues"' in html                         # 서브탭 칩은 화면 몫이라 남는다
    assert ui.FLOW_JS in full and ui.FLOW_JS in html               # 칸 질의가 라우트에 닿지 않아 맨 `/issues` 의 차례별 보기 그대로
    # 머지 진행 띠(본문 몫)도 그대로 — 띠 자리(`.mp-slot`)는 띠가 있는 화면에만 서지만 받는 스크립트는 맨 `/issues` 가 늘 싣는다
    assert ui.MERGE_BAND_JS in full and ui.MERGE_BAND_JS in html
    hk = re.search(r'<div id="slot-hk" hidden>(.*?)</div>', html, re.S)
    assert hk, "숨은 단축키 틀이 없다"
    drawer_part = full[full.index('<aside class="drawer">'):full.index("</aside>")]
    want = re.findall(r'<a class="ditem[^>]*data-hk="', drawer_part)
    got = re.findall(r'<a class="ditem[^>]*data-hk="', hk.group(1))
    assert want and len(got) == len(want)
    assert ui.SLOT_JS_URL in html
    head = html[:html.index("<body")]
    assert head.index(ui.SLOT_JS_URL) == min(head.index(m.group(1)) for m in re.finditer(r'<script src="([^"]+)"', head))
    assert ui.SLOT_JS_URL not in full


def test_slot_drops_meta_refresh():
    with LiveConsole() as c:
        _s, full = c.get("/infra/check")
        s, html = c.get("/infra/check?wdslot=1")
    assert s == 200
    assert 'http-equiv="refresh"' in full and '<meta name="wd-refresh"' in full   # 대조군
    assert 'http-equiv="refresh"' not in html
    assert '<meta name="wd-refresh"' not in html                   # 있으면 `fresh.js` 의 타이머까지 둘이 새로 고친다(#20110)
    assert 'data-slot-refresh="30"' in _body_tag(html)


def test_chrome_off_beats_slot():
    with LiveConsole() as c:
        _s, html = c.get("/issues?chrome=0&wdslot=1")
    assert 'class="nochrome"' in _body_tag(html) and ui.SLOT_JS_URL not in html


def test_slot_redirect_keeps_slot(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "칸 이슈", body="본문", state="doing", prio="high", size="M")
        assert iid
    finally:
        conn.close()
    body = urllib.parse.urlencode({"token": TOKEN, "state": "hold", "back": "/issues"}).encode()
    with LiveConsole() as c:
        s, h, _b = c.request("POST", f"/issues/{iid}/state?wdslot=1", {"Content-Type": FORM_CT}, body)
        s0, h0, _b0 = c.request("POST", f"/issues/{iid}/state", {"Content-Type": FORM_CT}, body)
        # GET 쪽 302(`_redirect`)도 — 바깥에서 연 `/` 첫 화면 302 와 같은 길
        sg, hg, _bg = c.request("GET", "/today?wdslot=1")
    assert s in (302, 303), (s, h, _b[-600:])
    loc = urllib.parse.urlsplit(h["location"])
    assert loc.path == "/issues" and "wdslot=1" in loc.query.split("&"), h["location"]
    assert s0 in (302, 303) and "wdslot=1" not in h0["location"]
    assert sg == 302, (sg, hg)                                     # `/today` 는 흡수 302(`console.ABSORBED`)
    assert "wdslot=1" in urllib.parse.urlsplit(hg["location"]).query.split("&"), hg["location"]


# ── 셸 문서 ──────────────────────────────────────────────────────────────────

def test_shell_served_on_document():
    with LiveConsole() as c:
        s, h, html = c.request("GET", "/issues/20060?desk=1", ON)
        s2, _h2, plain = c.request("GET", "/issues", ON)
    assert s == 200
    assert 'id="desk-strip"' in html and 'role="tablist"' in html and 'id="desk-slots"' in html
    assert 'data-desk-target="/issues/20060?desk=1"' in html
    assert "data-desk-menu=" in html and "data-fresh-seq=" in html and "data-fresh-boot=" in html
    assert "tl-row" not in html and 'class="top"' not in html            # 화면 몸통은 없다
    assert '<aside class="drawer">' in html and 'class="fabmain"' in html  # 레일·FAB 는 셸이 한 번
    assert ui.DESK_JS_URL in html and ui.DESK_CSS_URL in html and ui.NAVFOLD_BOOT_URL in html
    assert ui.SLOT_JS_URL not in html
    assert h["cache-control"] == "no-store"
    assert s2 == 200 and 'id="desk-strip"' not in plain


def test_shell_carries_the_empty_statusbar(monkeypatch):
    """상태 표시줄(#20109) — 셸 문서에만 서고 값은 없다. 탭의 칸 차례는 서버 답의 차례와 같다."""
    monkeypatch.setattr(statusbar, "box_name", lambda: "타<워>")
    out = desk.render_shell("/", stamp=("b", "3"))
    assert out.count('<footer class="sb"') == 1 and out.index('id="desk-slots"') < out.index('<footer class="sb"')
    assert out.index(ui.DESK_JS_URL) < out.index(ui.STATUSBAR_JS_URL) and ui.STATUSBAR_CSS_URL in out
    assert re.findall(r'role="tab" [^>]*popovertarget="([^"]+)"', out) == ["sb-p-me", "sb-p-ops", "sb-p-box"]
    assert re.findall(r'<div popover id="([^"]+)"', out) == ["sb-p-me", "sb-p-ops", "sb-p-box"]
    assert "<span>타&lt;워&gt;</span>" in out and "<워>" not in out
    assert " ".join(re.findall(r'data-cells="([^"]+)"', out)).split() == list(statusbar.CELLS)
    assert list(desk.BAR) == list(statusbar.BOXES)
    assert out.count("갱신 --:--") == sum(map(len, statusbar.BOXES.values())) and "sb-big" not in out


def test_bar_order_is_the_cells_order():
    """표시줄 묶음의 칸 차례가 서버 칸 표(`statusbar.CELLS`)의 차례와 같다 — 조수 칸(이슈 #20111)은 「내 몫」 끝이다."""
    assert [c for _name, cells in desk.BAR.values() for c in cells] == list(statusbar.CELLS)
    me = list(desk.BAR["me"][1])
    assert me[-1] == "sec" and me == [c for c in statusbar.CELLS][:len(me)]


def test_shell_has_secwin_column():
    """조수 창(이슈 #20243 작업 7) — 셸 격자 여섯째 열에 창 뼈대(`#secwin`, 감춤)가 상태 표시줄 앞에 서고, 창 스크립트는 조수 공용 스크립트 뒤."""
    out = desk.render_shell("/", stamp=("b", "3"))
    assert out.count('id="secwin"') == 1 and re.search(r'<aside id="secwin" class="secwin"[^>]* hidden', out)
    assert out.index('id="desk-slots"') < out.index('id="secwin"') < out.index('<footer class="sb"')
    assert ui.SECWIN_JS_URL in out and out.index(ui.SECRETARY_JS_URL) < out.index(ui.SECWIN_JS_URL)
    assert "#secwin{grid-column:6;grid-row:1 / 4}" in ui.DESK_CSS
    assert "var(--secw,0px)" in ui.DESK_CSS and "#desk-slots{grid-column:2 / 6" in ui.DESK_CSS


def test_shell_carries_the_sec_button(monkeypatch):
    """칸 줄 끝 조수 단추(이슈 #20111 판 3 → 이슈 #20243 판단 20·56) — 탭 줄 바로 뒤, 값 없는 `data-sec`, 종·이름(글쇠는 단추 안에 없다), 툴팁 「조수 창 —
    단축키 g 다음 9」, 칠할 자리는 감춘 채. 덮는 조수 칸의 「돌아가기」·임시 조수 펼침 자리는 없다. 공용 스크립트는 셸 문서에도 실리고(표시줄 스크립트
    뒤) 맡기는 칸이 읽을 토큰이 단추에 있다. 단축키를 끄면 글쇠를 안 그리고 툴팁은 「조수 창」이다."""
    import secretary_ledger
    monkeypatch.setattr(ui, "_page_token", lambda: "tok")
    out = desk.render_shell("/", stamp=("b", "3"))
    btn = re.search(r'<button type="button" id="desk-sec"[^>]*>.*?</button>', out).group(0)
    assert out.index('id="desk-strip"') < out.index('id="desk-sec"') < out.index('id="desk-slots"')
    assert ' data-sec ' in btn and 'data-token="tok"' in btn and 'aria-pressed="false"' in btn
    assert f'<span class="lbl">{secretary_ledger.NAME}</span>' in btn and "room_service" in btn
    assert "<kbd" not in btn and 'data-keep-label="clash"' in btn   # 단추 안에는 글쇠가 없다(#20278 어긋남 1) — 키는 툴팁과 `?` 목록이 싣는다
    assert f'title="{secretary_ledger.NAME} 창 — 단축키 g 다음 9"' in btn
    for cls in ("sd", "sn", "pill"):
        assert re.search(rf'class="{cls}"[^>]*hidden', btn), cls
    assert not re.search(r'class="(cr|bk2)"', btn) and "arrow_back" not in btn
    assert not re.search(r'class="(dot|cnt|sx)"', btn)          # 공용 스크립트의 칠할 자리 이름을 안 쓴다 — 셸이 칠한다
    assert out.index(ui.STATUSBAR_JS_URL) < out.index(ui.SECRETARY_JS_URL)
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    off = desk.sec_button()
    assert "<kbd" not in off and "단축키" not in off and f'title="{secretary_ledger.NAME} 창"' in off


def test_statusbar_shows_the_s_key_only_while_hotkeys_are_on(monkeypatch):
    """단축키를 끈 콘솔은 `s` 가 안 먹는다 — 안 먹는 키를 그리지 않는다."""
    def bar(on):
        monkeypatch.setattr(ui, "hotkeys_on", lambda: on)
        return desk.bar_html()
    assert bar(True).count('<kbd class="sb-kbd">s</kbd>') == 4 and "키 s" in bar(True)
    assert "<kbd" not in bar(False) and "키 s" not in bar(False) and "sb-keyhint" not in bar(False)


def test_shell_target_keeps_query():
    with LiveConsole() as c:
        _s, _h, html = c.request("GET", "/issues?view=list&desk=1", ON)
    assert 'data-desk-target="/issues?view=list&amp;desk=1"' in html


def test_shell_menu_json_matches_rows():
    import html as _html
    import json
    out = desk.render_shell("/", stamp=("b", "3"))
    raw = re.search(r'data-desk-menu="([^"]*)"', out).group(1)
    assert json.loads(_html.unescape(raw)) == [list(r) for r in desk.menu_rows()]
    assert 'data-fresh-seq="3"' in out and 'data-fresh-boot="b"' in out


# ── 폰·사외 길 바이트 ────────────────────────────────────────────────────────

def _norm(raw):
    raw = raw if isinstance(raw, bytes) else raw.encode()
    raw = re.sub(rb'data-mpnow="\d+"', b'data-mpnow="0"', raw)
    return hashlib.sha256(raw).hexdigest()


def test_phone_and_relay_bytes_unchanged(monkeypatch, relay_srv):
    """고정 지문이 아니라 같은 트리에서 견준다(#20102) — 빈 접두와 사외 접두가 같은지는 `test_empty_prefix_pages_byte_identical` 이 잰다."""
    marks = [m.encode() for m in ('id="desk-strip"', "/assets/statusbar", "sb-tab", ui.DESKBOOT_URL, ui.SLOT_JS_URL, "data-desk", "wdslot", "이 기기에서 한 창 여러 칸")]
    lc, _iid, cookie = _plain_console(monkeypatch)
    with lc:
        # 폰(힌트 `?1`)은 `desk=1` 을 실어도 지금 화면 그대로다(`/` 는 이슈로 302 한다, #20145 판 2)
        for path in ("/issues", "/settings"):
            plain = _settled_get(lambda: lc.request("GET", path, cookie))
            # 폰 단계 이동을 끈(`wd_stage=0`) 폰 — 켠 폰은 단계 부트 한 줄이 더 실린다(이슈 #20200 판 3, `tests/test_stage_shell.py` 가 잰다)
            phone = _settled_get(lambda: lc.request("GET", path, {**cookie, **ON, "Sec-CH-UA-Mobile": "?1",
                                                                  "Cookie": "; ".join(filter(None, [cookie.get("Cookie"), "wd_stage=0"]))}))
            assert plain[0] == 200 and phone == plain, path
            assert not [m for m in marks if m in plain[1]], path       # 힌트 없는 요청에는 칸 장치가 한 글자도 없다
        # 사외 길의 폰도 그대로다 — 셸 주소(`desk=1`)를 받아 열어도 그 질의 없는 화면과 바이트가 같다(이슈 #20148)
        # 맨 쪽도 같은 문서 이동 머리로 받는다 — 사외 길 크롬 문서에는 폰 단계 부트가 실린다(이슈 #20200 판 2), 견주는 것은 `desk=1` 하나다
        for path in ("/issues", "/settings"):
            bare = _settled_get(lambda: relay_request(relay_srv, "GET", path, {**cookie, **ON, "Sec-CH-UA-Mobile": "?1"}))
            on = _settled_get(lambda: relay_request(relay_srv, "GET", path + "?desk=1", {**cookie, **ON, "Sec-CH-UA-Mobile": "?1"}))
            assert bare[0] == 200 and on == bare, path
            assert not [m for m in marks if m in on[1]], path


def test_first_entry_boot_only_for_desktop_hint(relay_srv):
    with LiveConsole() as c:
        _s, _h, first = c.request("GET", "/issues", DOC)
        _s, _h, mobile = c.request("GET", "/issues", {**DOC, "Sec-CH-UA-Mobile": "?1"})
        _s, _h, nohint = c.request("GET", "/issues", {k: v for k, v in DOC.items() if k != "Sec-CH-UA-Mobile"})
        _s, _h, frame = c.request("GET", "/issues", {**DOC, "Sec-Fetch-Dest": "iframe"})
        _s, _h, slot = c.request("GET", "/issues?wdslot=1", DOC)
    _s, _h, relay = relay_request(relay_srv, "GET", "/issues", DOC)
    assert ui.DESKBOOT_URL in first
    head = first[:first.index("<body")]
    assert head.index(ui.DESKBOOT_URL) < head.index(ui.SHELL_CSS_URL)   # 첫 그리기 전에 갈아탄다
    for html in (mobile, nohint, frame, slot):
        assert ui.DESKBOOT_URL not in html
    # 직접 주소와 도메인은 같은 규칙이다 — 데스크톱 힌트 문서마다 싣는다(이슈 #20219)
    assert ui.DESKBOOT_URL.encode() in relay


def test_shell_by_address_on_both_paths(relay_srv):
    """셸은 직접 주소와 사외 길 모두 주소의 `desk=1` 이 표지다(이슈 #20219). 셸 문서는 `desk=1` 주소에서만 서고 부트는 싣지 않는다."""
    with LiveConsole() as c:
        s, h, direct = c.request("GET", "/issues?view=list&desk=1", DOC)
        _s, _h, plain = c.request("GET", "/issues", DOC)
        _s, _h, off = c.request("GET", "/issues?desk=0", DOC)
        _s, _h, slot = c.request("GET", "/issues?desk=1&wdslot=1", DOC)
        _s, _h, frame = c.request("GET", "/issues?desk=1", {**DOC, "Sec-Fetch-Dest": "iframe"})
    assert s == 200 and 'id="desk-strip"' in direct and h["cache-control"] == "no-store"
    assert ui.DESKBOOT_URL not in direct
    for html in (plain, off, slot, frame):
        assert 'id="desk-strip"' not in html
    for html in (off, slot, frame):
        assert ui.DESKBOOT_URL not in html
    assert ui.DESKBOOT_URL in plain


def test_relay_shell_by_address(relay_srv):
    """사외 길(이슈 #20148)은 중계가 쿠키를 떼어 주소의 `desk=1` 이 켬 표지다. 셸은 위층 주소에 그 표지를 늘 단다(`data-desk-keep`)."""
    s, h, shell = relay_request(relay_srv, "GET", "/issues?view=list&desk=1", DOC)
    _s, _h, plain = relay_request(relay_srv, "GET", "/issues", DOC)
    _s, _h, off = relay_request(relay_srv, "GET", "/issues?desk=0", DOC)
    _s, _h, slot = relay_request(relay_srv, "GET", "/issues?desk=1&wdslot=1", DOC)
    _s, _h, frame = relay_request(relay_srv, "GET", "/issues?desk=1", {**DOC, "Sec-Fetch-Dest": "iframe"})
    assert s == 200 and b'id="desk-strip"' in shell and b" data-desk-keep" in shell
    assert h["cache-control"] == "no-store"
    assert re.search(rb'<link rel="manifest" [^>]*crossorigin="use-credentials">', shell)      # 없으면 문지기가 로그인으로 돌려보낸다
    assert "use-credentials" not in desk.render_shell("/", stamp=("b", "3"))
    assert '<footer class="sb" aria-label="관제소 상태">'.encode() in shell     # 직접 연 창과 같은 줄이다(이슈 #20149)
    for html in (plain, off, slot, frame):
        assert b'id="desk-strip"' not in html
    for html in (off, slot, frame):
        assert ui.DESKBOOT_URL.encode() not in html
    assert "data-desk-keep" not in desk.render_shell("/", stamp=("b", "3"))      # 직접 주소는 로그인 풀림 감시·manifest 쿠키가 필요 없다


def test_relay_ticket_and_guest_never_get_the_shell(relay_srv):
    """표 주소(격리 문서·손님)는 `desk=1` 을 달아도 셸이 아니다 — 남의 화면에 주인의 메뉴와 표시줄이 서면 안 된다."""
    import relayproto
    tick = {relayproto.H_TICKET: "a" * 32, relayproto.H_VIEWER: "b" * 16}
    for extra in (tick, {**tick, relayproto.H_GUEST: "1"}, {relayproto.H_GUEST: "1"}):
        for path in ("/show/k1/?desk=1", "/issues?desk=1"):
            _s, _h, html = relay_request(relay_srv, "GET", path, {**DOC, **extra})
            assert b'id="desk-strip"' not in html and ui.DESKBOOT_URL.encode() not in html, (path, extra)


def test_deskboot_has_no_cookie():
    """부트는 쿠키를 읽지도 쓰지도 않는다 — 창 꼴만 보고 `desk=1` 로 갈아탄다(설계 3.2)."""
    js = ui.DESKBOOT_JS
    assert "cookie" not in js and "wd_desk" not in js
    assert "location.reload" not in js          # 새로 읽기 갈래 없음 — 끝없는 갈아타기 그물
    assert "standalone" not in js and "pointer:fine" in js and "innerWidth>=768" in js       # 브라우저 탭도 설정을 따른다(결정 20433.1)
    assert "location.replace" in js and "desk=1" in js


def test_shell_js_keeps_no_switch_of_its_own():
    """켬끔은 DB 값 하나다(이슈 #20433) — 셸이 쿠키로 제 켬끔을 두지 않고, 한 화면씩으로 떠날 때 칸 기록을 지우지 않는다."""
    js = (pathlib.Path(__file__).resolve().parents[1] / "web" / "desk.js").read_text(encoding="utf-8")
    for gone in ("wd_desk", "D.power", "display-mode: standalone", "removeItem(SKEY"):
        assert gone not in js, gone
    assert "D.single=function" in js


def test_slot_js_parts():
    js = ui.SLOT_JS
    assert "wdDesk" in js and "adopt(window)" in js
    assert "data-slot-refresh" in js and "document.hidden" in js and "location.reload()" in js
    assert "'wdslot','1'" in js and "submit" in js
    assert "'slot'" not in js                                      # JVM 슬롯 매개변수 `slot` 을 건드리지 않는다


def test_confirm_slot_param_untouched_by_desk(monkeypatch):
    """home 의 `slot-down` 확인 화면은 `slot`(JVM 슬롯 번호)을 매개변수로 싣는다 — 데스크톱 힌트가 있어도 셸·칸 모드가
    끼지 않고 바이트가 같다(`/confirm` 은 화면 열쇠가 없다)."""
    fake_ops(monkeypatch)
    path = "/confirm?name=slot-down&slot=3"
    with LiveConsole() as c:
        s1, _h1, plain = c.request("GET", path)
        s2, _h2, desk_hint = c.request("GET", path, ON)
        s3, _h3, slot_one = c.request("GET", "/confirm?name=slot-down&slot=1", ON)
    assert s1 == s2 == s3 == 200 and 'name="slot" value="3"' in plain
    assert _norm(plain) == _norm(desk_hint)
    for html in (plain, desk_hint, slot_one):
        assert 'id="desk-strip"' not in html and 'class="slot"' not in html and ui.SLOT_JS_URL not in html


def test_drop_query_key_keeps_other_segments_verbatim():
    u = urllib.parse.urlparse("/confirm?name=slot-down&slot=3&wdslot=1&wt=a%20b+c")
    assert console._drop_query_key(u, "wdslot").query == "name=slot-down&slot=3&wt=a%20b+c"
    assert console._drop_query_key(urllib.parse.urlparse("/issues?wdslot=1"), "wdslot").query == ""
    assert console._drop_query_key(urllib.parse.urlparse("/issues"), "wdslot").query == ""


def test_confirm_in_slot_keeps_jvm_slot_param(monkeypatch):
    """칸 안에서 연 확인 화면 — 칸 질의는 떼어지고 `slot`(JVM 슬롯 번호)은 그대로 실린다."""
    fake_ops(monkeypatch)
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/confirm?name=slot-down&slot=3")
        _s, _h, inslot = c.request("GET", "/confirm?name=slot-down&slot=3&wdslot=1")
    assert 'name="wdslot"' not in inslot and "wdslot=1" not in inslot.split("<body", 1)[1].split("<script", 1)[0]
    assert 'name="slot" value="3"' in plain and 'name="slot" value="3"' in inslot
    assert 'class="slot"' in _body_tag(inslot)


def test_op_never_sees_shell_query(monkeypatch):
    """`POST /op` 은 질의와 폼을 합친다 — 셸 질의(`wdslot`·`desk`)는 들머리가 떼어 hard 동작의 매개변수에 섞이지 않는다."""
    import dispatch
    fake_ops(monkeypatch)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    ran = []
    monkeypatch.setattr(dispatch, "run_op", lambda op: (ran.append(op["argv"]), ("ok", 0))[1])
    with LiveConsole() as c:
        body = urllib.parse.urlencode({"token": TOKEN, "name": "slot-down", "slot": "3", "confirm": "1"}).encode()
        s1, _h, _b = c.request("POST", "/op?wdslot=1&desk=0", {"Content-Type": FORM_CT}, body)
        body = urllib.parse.urlencode({"token": TOKEN, "name": "zombie-kill", "pid": "4242", "confirm": "1"}).encode()
        s2, _h, _b = c.request("POST", "/op?wdslot=1", {"Content-Type": FORM_CT}, body)
    assert s1 == 200 and s2 == 200, (s1, s2)
    assert ran == [["true", "3"], ["true", "4242"]]


def _settled(c, path, headers):
    """같은 본문이 두 번 잇따라 나올 때까지 받는다(`test_base_path._settled` 와 같은 까닭 — 비동기 캐시가 처음 한 번 찬다)."""
    import time
    prev = None
    for _ in range(60):
        _s, _h, body = c.request("GET", path, headers)
        if prev is not None and _norm(body) == _norm(prev):
            return body
        prev = body
        time.sleep(0.05)
    raise AssertionError(f"{path} 본문이 굳지 않는다")


def test_desk_off_query_keeps_plain_page():
    """셸이 앱 창이 아님을 알고 `?desk=0` 으로 갈아탄 데스크톱 브라우저 탭 — 셸 없이 지금 화면이고, 맨 `/issues`(쿠키·힌트
    없음)와 바이트가 같다(차례별 보기, 미리 짓기 대상 그대로)."""
    with LiveConsole() as c:
        plain = _settled(c, "/issues", {})                          # 세션 목록 캐시가 처음 한 번 「받는 중」 줄을 낸다
        s, _h, off = c.request("GET", "/issues?desk=0", {**ON, "Cookie": "wd_stage=0"})   # 폰 단계 부트(기본 켬, #20200 판 3)는 빼고 견준다
    assert s == 200
    assert 'id="desk-strip"' not in off and ui.DESKBOOT_URL not in off
    assert ui.FLOW_JS in off
    assert _norm(off) == _norm(plain)


def test_prebuild_key_tells_slot_and_boot_added(monkeypatch):
    """칸은 제 열쇠로 저장소를 본다 — 칸 질의가 떼여 주소는 맨 화면과 같다. 패널(`chrome=0`)은 질의가 남아 안 본다. 미리 지은 판엔 첫 진입
    부트가 없어 저장소 판에 끼운다(#20148)."""
    keys = []

    class Store:
        def get(self, key, *a, **kw):
            assert not ui.desk_boot_on()
            keys.append(key)
            return 200, f'<!doctype html><script src="{ui.NAVFOLD_BOOT_URL}"></script><p>PREBUILT</p>'
    monkeypatch.setattr(console, "_PREBUILD", Store())
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/issues")
        _s, _h, slot = c.request("GET", "/issues?wdslot=1")
        _s, _h, panel = c.request("GET", "/issues?chrome=0&wdslot=1")
        _s, _h, boot = c.request("GET", "/issues", DOC)
    assert all("PREBUILT" in x for x in (plain, slot, boot))
    assert keys == [("/issues", None, True, None), ("/issues", None, "slot", None), ("/issues", None, True, None)]
    assert "PREBUILT" not in panel and 'class="nochrome"' in _body_tag(panel)
    assert boot.count(ui.DESKBOOT_URL) == 1 and ui.DESKBOOT_URL not in plain


def test_added_boot_is_byte_identical():
    """끼운 부트와 켜고 그린 부트가 같은 바이트다 — `page` 가 부트 자리를 옮기면 여기서 걸린다."""
    plain = ui.page("제목", "본문")
    ui.set_desk_boot(True)
    drawn = ui.page("제목", "본문")
    assert ui.DESKBOOT_URL in drawn and ui.add_desk_boot(plain) == drawn


# ── 설정에 데스크톱 카드 없음(이슈 #20219) · `?` 한 줄(판단 37) ───────────────

def test_settings_desk_card_is_one_everywhere(relay_srv):
    """「데스크톱 창」 카드는 어느 길로 열어도 하나다(이슈 #20433) — 힌트·칸·사외 길을 가르지 않는다. 옛 기기별 켬끔 칸은 없다."""
    with LiveConsole() as c:
        s, _h, page = c.request("GET", "/settings", DOC)
        _s, _h, slot = c.request("GET", "/settings?wdslot=1", {**DOC, "Sec-Fetch-Dest": "iframe"})
    s2, _h, relay = relay_request(relay_srv, "GET", "/settings?wdslot=1", {**DOC, "Sec-Fetch-Dest": "iframe"})
    assert s == 200 and s2 == 200
    for html in (page, slot, relay.decode()):
        assert html.count('id="sec-desk"') == 1 and html.count('id="set-desk_window"') == 1
        assert 'id="set-desk"' not in html and "이 기기에서 한 창 여러 칸" not in html


def test_help_rows_live_in_keytable():
    """`?` 의 뒤에 열기 줄은 공유 키 표(`keytable`)의 「칸과 묶음 — 그 밖」이 든다(#20156 판단 79, 설계 7절) — 칸 문서(`slot.js`)가
    제 사본에 덧붙이던 한 줄은 걷었다. 칸 문서에서만 서는 것은 그 줄의 `when`(`html[data-wd-pane]`)이 맡는다."""
    import keytable
    assert "가운데 클릭" in keytable.as_json()
    assert "뒤에 새 칸" not in ui.SLOT_JS and "_WDKEYS" not in ui.SLOT_JS
    assert "data-wd-pane" in ui.DESK_JS


def test_own_address_keeps_shell_outside_menu(relay_srv):
    """`desk=1` 은 셸이 위층에 적은 자기 주소 — 메뉴 밖 화면에서 새로 읽어도 셸이 돌아온다. 데스크톱 힌트 조건은 그대로 본다."""
    path = "/git/watchdog/abc"
    assert not desk.wants_shell("GET", path, {}, ON)
    assert desk.wants_shell("GET", path, {"desk": ["1"]}, ON)
    assert not desk.wants_shell("GET", path, {"desk": ["1"]}, {**ON, "Sec-CH-UA-Mobile": "?1"})
    assert not desk.wants_shell("GET", path, {"desk": ["1"], "wdslot": ["1"]}, ON)
    assert not desk.boot_wanted("GET", path, {"desk": ["1"]}, DOC)


# ── 칸 문서의 폭 문턱 — 칸(iframe)의 미디어 질의는 레일을 뺀 폭을 본다 ─────────────────

def test_slot_width_is_the_narrowest_slot_of_that_window():
    assert [ui.slot_width(w) for w in (560, 767, 768, 900, 1100, 1179, 1180, 1280, 1400, 1600)] == [
        560, 712, 712, 844, 964, 964, 964, 1040, 1160, 1348]
    got = [ui.slot_width(w) for w in range(300, 2600)]
    assert got == sorted(got)                                  # 문턱 순서가 뒤집히지 않는다


def test_slot_rails_match_css():
    """레일 폭의 출처는 `shell.css` `--rail` 세 값과 `desk.css` 아이콘 줄 — 한쪽만 고치면 칸이 좁은 꼴로 선다."""
    css = str(ui.CSS)
    got = [(int(re.findall(r"@media \(min-width:(\d+)px\)", css[:m.start()])[-1]), int(m[1]))
           for m in re.finditer(r":root\{[^}]*--rail:(\d+)px", css)]
    assert sorted(got, reverse=True) == list(ui._SLOT_RAILS[:3])
    assert "@media (min-width:768px) and (max-width:1179px){\n  body.desk{--rail:56px}" in ui.DESK_CSS


def test_slot_css_moves_media_heads_only():
    src = ("@media (max-width:899.98px) and (pointer:fine){a{max-width:1180px}}"
           "@container (min-width:1180px){b{min-width:768px}}@media (max-width:1179px),(min-width: 1600px){c{}}")
    assert ui.slot_css(src) == (
        "@media (max-width:843.98px) and (pointer:fine){a{max-width:1180px}}"
        "@container (min-width:1180px){b{min-width:768px}}@media (max-width:963px),(min-width:1348px){c{}}")


def test_slot_page_loads_moved_css():
    with LiveConsole() as srv:
        _s, plain = srv.get("/issues")
        _s, slot = srv.get("/issues?wdslot=1")
        links = re.findall(r'<link rel="stylesheet" href="(/assets/[^"]+)"', slot)
        # 머리의 셸 자산 뒤에 칸 판(desk)이 선다. 화면 몸이 잇는 자산(새 이슈 판의 저장소 접이 `ui.REPOPICK_CSS_URL`, 이슈 #20179 판 2)은
        # 그 뒤에 오고 그것도 칸 판으로 옮겨진다
        desk = links.index(ui.DESK_CSS_URL)
        assert desk >= 1 and all("/assets/slot-" in x for x in links[:desk] + links[desk + 1:])
        assert "/assets/slot-" not in plain
        # 주소만으로 되짓는다 — 재시작 뒤 첫 요청이나 다른 프로세스가 지은 문서도 받는다
        name = links[0][len("/assets/"):]
        ui._ASSETS.pop(name, None)
        status, body = srv.get(links[0])
        assert status == 200 and "@media (min-width:964px){" in body and "@media (min-width:1180px){" not in body
    assert ui.shell_asset("slot-000000-shell.css") is None and ui.shell_asset(ui._SLOT_PFX + "../x.css") is None
    assert ui.shell_asset(ui._SLOT_PFX + name) is None         # 칸 판을 원본 삼아 또 짓지 않는다 — 주소로 메모리를 불리지 못한다


def test_solo_statusbar_rows_and_narrow_hide():
    """칸 하나 셸의 끝 줄(상태 표시줄, 이슈 #20485 4-4)은 폭 768 이상에서 탭 꼴과 같은 높이(`--desk-bar`)로 서고, 767 이하에서만 높이 0 과 감춤으로 되돌린다.
    빠른 액션은 768~1,179 에서 그 높이만큼 올라 줄에 안 가린다."""
    css = ui.DESK_CSS
    head = css[css.index("body.desk[data-desk-solo]{--desk-strip:0px}"):]
    assert "--desk-bar:0px" not in head[:head.index("@media")]            # 넓은 폭에서는 줄 높이를 0 으로 안 누른다
    narrow = head[head.index("@media (max-width:767px)"):]
    narrow = narrow[:narrow.index("\n}")]
    assert "--desk-bar:0px" in narrow and "footer.sb{display:none}" in narrow and "minmax(0,1fr) 0}" in narrow
    assert "body.desk[data-desk-solo] :is(.fab,.fabtog){bottom:calc(64px + var(--desk-bar) + var(--sab) + var(--wd-hold,0px))}" in css
