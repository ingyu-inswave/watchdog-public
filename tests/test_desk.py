"""한 창 여러 칸(이슈 #20088) 판 1 작업 1 — 칸 모드(`wdslot=1`)와 셸 문서 내기(서버 몫).

셸 문서는 쿠키 `wd_desk=1` · `Sec-Fetch-Dest: document` · `Sec-CH-UA-Mobile: ?0` · 사외 길 아님 · 끔 질의 없음 · 화면 열쇠가
모두 설 때만 나간다. 폰·사외 길·힌트 없는 요청은 지금 바이트 그대로여야 한다(공유 묶음을 고치지 않는다).
"""
import hashlib
import os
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
ON = {**DOC, "Cookie": "wd_desk=1"}
TOKEN = "desk-token"
FORM_CT = "application/x-www-form-urlencoded"


@pytest.fixture(autouse=True)
def _reset():
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_desk_boot(False)
    yield
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_desk_boot(False)


# ── 순수 판정 ─────────────────────────────────────────────────────────────────

def test_screen_key():
    assert desk.screen_key("/issues/20060", MENU) == "issue"
    assert desk.screen_key("/issues/20060/talk", MENU) == "issue"
    assert desk.screen_key("/issues/20060/att/x", MENU) is None     # 첨부·리포트 같은 하위 주소는 셸에 싸지 않는다
    assert desk.screen_key("/issues/20060/report/3", MENU) is None
    assert desk.screen_key("/issues/20060/talk/x", MENU) is None
    assert desk.screen_key("/issues", MENU) == "/issues"
    assert desk.screen_key("/", MENU) == "/"
    assert desk.screen_key("/infra/claude/x", MENU) == "/infra/claude"
    assert desk.screen_key("/infra", MENU) == "/infra"
    assert desk.screen_key("/ai/s/abc", MENU) is None
    assert desk.screen_key("/reports/5", MENU) is None
    assert desk.screen_key("/issuesx", MENU) is None          # 접두는 경로 마디로만 — `/issues` 가 `/issuesx` 를 먹지 않는다


def test_cookie_and_hint_readers():
    assert desk.cookie({"Cookie": "a=1; wd_desk=1; b=2"}, "wd_desk") == "1"
    assert desk.cookie({"Cookie": "xwd_desk=1"}, "wd_desk") is None
    assert desk.cookie({}, "wd_desk") is None
    assert desk.device({"Cookie": "wd_desk=0"}) == "0"
    assert desk.device({"Cookie": "wd_desk=yes"}) is None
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
    q = {}
    assert desk.wants_shell("GET", "/issues", q, ON, False) is True
    assert desk.wants_shell("GET", "/issues", q, {**ON, "Cookie": "wd_desk=0"}, False) is False
    assert desk.wants_shell("GET", "/issues", q, {k: v for k, v in ON.items() if k != "Cookie"}, False) is False
    assert desk.wants_shell("GET", "/issues", q, {**ON, "Sec-Fetch-Dest": "iframe"}, False) is False
    assert desk.wants_shell("GET", "/issues", q, {**ON, "Sec-CH-UA-Mobile": "?1"}, False) is False
    assert desk.wants_shell("GET", "/issues", q, {k: v for k, v in ON.items() if k != "Sec-CH-UA-Mobile"}, False) is False
    assert desk.wants_shell("GET", "/issues", {"chrome": ["0"]}, ON, False) is False
    assert desk.wants_shell("GET", "/issues", {"wdslot": ["1"]}, ON, False) is False
    assert desk.wants_shell("GET", "/issues", {"slot": ["1"]}, ON, False) is True       # `slot` 은 칸 표시가 아니다(JVM 슬롯 매개변수)
    assert desk.wants_shell("GET", "/issues/20060/att/x", q, ON, False) is False
    assert desk.wants_shell("GET", "/issues", {"desk": ["0"]}, ON, False) is False
    assert desk.wants_shell("POST", "/issues", q, ON, False) is False
    assert desk.wants_shell("GET", "/issues", q, ON, True) is False
    assert desk.wants_shell("GET", "/ai/s/abc", q, ON, False) is False      # 열쇠 None
    assert desk.wants_shell("GET", "/issues", {"view": ["list"]}, ON, False) is True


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
        _s, full = c.get("/infra")
        s, html = c.get("/infra?wdslot=1")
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
        s, h, html = c.request("GET", "/issues/20060", ON)
        s2, _h2, plain = c.request("GET", "/issues", {**ON, "Cookie": "wd_desk=0"})
    assert s == 200
    assert 'id="desk-strip"' in html and 'role="tablist"' in html and 'id="desk-slots"' in html
    assert 'data-desk-target="/issues/20060"' in html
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


def test_statusbar_shows_the_s_key_only_while_hotkeys_are_on(monkeypatch):
    """단축키를 끈 콘솔은 `s` 가 안 먹는다 — 안 먹는 키를 그리지 않는다."""
    def bar(on):
        monkeypatch.setattr(ui, "hotkeys_on", lambda: on)
        return desk.bar_html()
    assert bar(True).count('<kbd class="sb-kbd">s</kbd>') == 4 and "키 s" in bar(True)
    assert "<kbd" not in bar(False) and "키 s" not in bar(False) and "sb-keyhint" not in bar(False)


def test_shell_target_keeps_query():
    with LiveConsole() as c:
        _s, _h, html = c.request("GET", "/issues?view=list", ON)
    assert 'data-desk-target="/issues?view=list"' in html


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
        # 폰(힌트 `?1`)은 켬 쿠키를 실어도 지금 화면 그대로다
        for path in ("/", "/issues", "/settings"):
            plain = _settled_get(lambda: lc.request("GET", path, cookie))
            phone = _settled_get(lambda: lc.request("GET", path, {**cookie, **ON, "Sec-CH-UA-Mobile": "?1"}))
            assert plain[0] == 200 and phone == plain, path
            assert not [m for m in marks if m in plain[1]], path       # 힌트 없는 요청에는 칸 장치가 한 글자도 없다
        # 사외 길은 켬 쿠키·데스크톱 힌트를 실어도 쿠키 없는 사외 요청과 바이트가 같다
        for path in ("/issues", "/settings"):
            bare = _settled_get(lambda: relay_request(relay_srv, "GET", path, cookie))
            on = _settled_get(lambda: relay_request(relay_srv, "GET", path, {**cookie, **ON}))
            assert bare[0] == 200 and on == bare, path
            assert not [m for m in marks if m in on[1]], path


def test_first_entry_boot_only_for_desktop_hint(relay_srv):
    with LiveConsole() as c:
        _s, _h, first = c.request("GET", "/issues", DOC)
        _s, _h, mobile = c.request("GET", "/issues", {**DOC, "Sec-CH-UA-Mobile": "?1"})
        _s, _h, nohint = c.request("GET", "/issues", {k: v for k, v in DOC.items() if k != "Sec-CH-UA-Mobile"})
        _s, _h, off = c.request("GET", "/issues", {**DOC, "Cookie": "wd_desk=0"})
        _s, _h, frame = c.request("GET", "/issues", {**DOC, "Sec-Fetch-Dest": "iframe"})
        _s, _h, slot = c.request("GET", "/issues?wdslot=1", DOC)
    _s, _h, relay = relay_request(relay_srv, "GET", "/issues", DOC)
    assert ui.DESKBOOT_URL in first
    head = first[:first.index("<body")]
    assert head.index(ui.DESKBOOT_URL) < head.index(ui.SHELL_CSS_URL)   # 첫 그리기 전에 갈아탄다
    for html in (mobile, nohint, off, frame, slot):
        assert ui.DESKBOOT_URL not in html
    assert ui.DESKBOOT_URL.encode() not in relay


def test_deskboot_writes_cookie_only_when_window_fits():
    js = ui.DESKBOOT_JS
    assert "display-mode: standalone" in js and "pointer:fine" in js and "innerWidth>=768" in js
    assert "wd_desk=1; path=/; max-age=315360000; SameSite=Strict; Secure" in js
    assert "location.reload()" in js
    assert "wd_desk=0" not in js                                       # 「아님」을 쿠키로 굳히지 않는다


def test_slot_js_parts():
    js = ui.SLOT_JS
    assert "wdDesk" in js and "adopt(window)" in js
    assert "data-slot-refresh" in js and "document.hidden" in js and "location.reload()" in js
    assert "'wdslot','1'" in js and "submit" in js
    assert "'slot'" not in js                                      # JVM 슬롯 매개변수 `slot` 을 건드리지 않는다


def test_confirm_slot_param_untouched_by_desk(monkeypatch):
    """home 의 `slot-down` 확인 화면은 `slot`(JVM 슬롯 번호)을 매개변수로 싣는다 — 켬 쿠키·데스크톱 힌트가 있어도 셸·칸 모드가
    끼지 않고 바이트가 같다(`/confirm` 은 화면 열쇠가 없다)."""
    fake_ops(monkeypatch)
    path = "/confirm?name=slot-down&slot=3"
    with LiveConsole() as c:
        s1, _h1, plain = c.request("GET", path)
        s2, _h2, desk_on = c.request("GET", path, ON)
        s3, _h3, slot_one = c.request("GET", "/confirm?name=slot-down&slot=1", ON)
    assert s1 == s2 == s3 == 200 and 'name="slot" value="3"' in plain
    assert _norm(plain) == _norm(desk_on)
    for html in (plain, desk_on, slot_one):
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
        s, _h, off = c.request("GET", "/issues?desk=0", ON)
    assert s == 200
    assert 'id="desk-strip"' not in off and ui.DESKBOOT_URL not in off
    assert ui.FLOW_JS in off
    assert _norm(off) == _norm(plain)


def test_prebuild_bypassed_for_slot_and_first_entry(monkeypatch):
    """미리 지은 판엔 칸 모드도 첫 진입 부트도 없다 — 그 둘을 실을 요청은 저장소를 거치지 않고 직접 그린다."""
    class Store:
        calls = 0

        def get(self, *a, **kw):
            Store.calls += 1
            return 200, "<!doctype html><p>PREBUILT</p>"
    monkeypatch.setattr(console, "_PREBUILD", Store())
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/issues")
        _s, _h, slot = c.request("GET", "/issues?wdslot=1")
        _s, _h, boot = c.request("GET", "/issues", DOC)
    assert "PREBUILT" in plain and Store.calls == 1                 # 대조군 — 맨 주소는 저장소에서
    assert "PREBUILT" not in slot and 'class="slot"' in _body_tag(slot)
    assert "PREBUILT" not in boot and ui.DESKBOOT_URL in boot


# ── 이 기기 켬끔(판단 31) · `?` 한 줄(판단 37) ───────────────────────────────

ROW = "이 기기에서 한 창 여러 칸"


def _row_box(html):
    return re.search(r'<input type="checkbox" id="set-desk"[^>]*>', html).group(0)


def test_settings_desk_row_only_desktop(relay_srv):
    """설정의 켬끔 한 줄은 데스크톱 힌트(`?0`)가 있고 사외 길이 아닐 때만 — 칸(iframe) 안에서도 선다. 그 밖은 지금 바이트 그대로다."""
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/settings")
        _s, _h, phone = c.request("GET", "/settings", {**ON, "Sec-CH-UA-Mobile": "?1"})
        _s, _h, first = c.request("GET", "/settings?desk=0", DOC)
        _s, _h, slot = c.request("GET", "/settings?wdslot=1", {**ON, "Sec-Fetch-Dest": "iframe"})
        _s, _h, off = c.request("GET", "/settings", {**DOC, "Cookie": "wd_desk=0"})
    _s, _h, relay0 = relay_request(relay_srv, "GET", "/settings")
    s, _h, relay = relay_request(relay_srv, "GET", "/settings", {**ON, "Cookie": "wd_desk=0"})
    for html in (first, slot, off):
        assert html.count(ROW) == 1
        box = _row_box(html)
        assert "data-fresh-ignore" in box                          # 누른 것만으로 설정 칸이 「쓰는 중」이 되지 않는다
        assert "name=" not in box                                  # 저장 폼에 실리는 서버 설정이 아니다
        form = html[html.index('action="/settings/save"'):]
        assert 'id="set-desk"' not in form[:form.index("</form>")]
    assert " checked" in _row_box(first) and " checked" in _row_box(slot)      # 기본 켬(쿠키 없음) · 켬
    assert " checked" not in _row_box(off)
    for html in (plain, phone):
        assert ROW not in html and "set-desk" not in html
    assert _norm(phone) == _norm(plain)
    assert s == 200 and ROW.encode() not in relay and _norm(relay) == _norm(relay0)


def test_cookie_written_the_same_everywhere():
    """쿠키를 쓰는 자리 셋(첫 진입 부트·셸·설정 한 줄)의 꼬리가 같다 — 경로나 속성이 다르면 같은 이름의 쿠키가 둘 선다."""
    import settings_page
    tail = f"; {desk.COOKIE_TAIL}'"
    assert desk.COOKIE_TAIL == "path=/; max-age=315360000; SameSite=Strict; Secure"
    for js in (ui.DESKBOOT_JS, ui.DESK_JS, settings_page.desk_card(True)):
        sets = [ln for ln in js.splitlines() if "document.cookie='wd_desk=" in ln]
        assert sets and all(tail in x for x in sets), js[:80]


def test_help_row_only_in_slot():
    """`?` 목록의 한 줄은 칸 문서에만 — 공유 키 표(`keytable`, 폰·사외 길·`/keys` 가 읽는다)에는 없다."""
    import keytable
    line = "가운데 클릭·Ctrl+클릭: 뒤에 새 칸"
    assert line in ui.SLOT_JS and "_WDKEYS" in ui.SLOT_JS
    assert "뒤에 새 칸" not in keytable.as_json() and "뒤에 새 칸" not in ui.KEYS_JS


def test_own_address_keeps_shell_outside_menu(relay_srv):
    """`desk=1` 은 셸이 위층에 적은 자기 주소 — 메뉴 밖 화면에서 새로 읽어도 셸이 돌아온다. 쿠키·힌트·사외 길 조건은 그대로 본다."""
    path = "/git/watchdog/abc"
    assert not desk.wants_shell("GET", path, {}, ON, False)
    assert desk.wants_shell("GET", path, {"desk": ["1"]}, ON, False)
    assert not desk.wants_shell("GET", path, {"desk": ["1"]}, ON, True)
    assert not desk.wants_shell("GET", path, {"desk": ["1"]}, DOC, False)
    assert not desk.wants_shell("GET", path, {"desk": ["1"]}, {**ON, "Sec-CH-UA-Mobile": "?1"}, False)
    assert not desk.wants_shell("GET", path, {"desk": ["1"], "wdslot": ["1"]}, ON, False)
    assert not desk.boot_wanted("GET", path, {"desk": ["1"]}, DOC, False)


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
        assert links[-1] == ui.DESK_CSS_URL and all("/assets/slot-" in x for x in links[:-1]) and len(links) >= 2
        assert "/assets/slot-" not in plain
        # 주소만으로 되짓는다 — 재시작 뒤 첫 요청이나 다른 프로세스가 지은 문서도 받는다
        name = links[0][len("/assets/"):]
        ui._ASSETS.pop(name, None)
        status, body = srv.get(links[0])
        assert status == 200 and "@media (min-width:964px){" in body and "@media (min-width:1180px){" not in body
    assert ui.shell_asset("slot-000000-shell.css") is None and ui.shell_asset(ui._SLOT_PFX + "../x.css") is None
    assert ui.shell_asset(ui._SLOT_PFX + name) is None         # 칸 판을 원본 삼아 또 짓지 않는다 — 주소로 메모리를 불리지 못한다
