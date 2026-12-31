"""폰 단계 이동(이슈 #20200 판 2 작업 3) — 칸 문서(`wdstage=1`)의 서버 몫.

칸 문서는 크롬 켬의 한 꼴이다: 하단 탭·단계 뒤로 단추·도메인 한 줄은 그리지 않고, FAB·토글·드로어·시트·당기기는 남긴다. 머리
글 셋(제목·부제·면 줄)은 `<body>` 속성으로 껍데기에 건넨다. 들머리(GET·POST)가 두 표지(`wdstage`·`stage`)를 판정 뒤 질의에서 떼어
라우트는 그 표지를 못 본다. 표지 없는 요청은 지금 바이트 그대로다.
"""
import html as htmlmod
import json
import os
import re
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import desk  # noqa: E402
import stages  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, fake_ops, media_block  # noqa: E402

TOKEN = "stage-token"
FORM_CT = "application/x-www-form-urlencoded"


@pytest.fixture(autouse=True)
def _reset():
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_stage_slot(False)
    ui.set_desk_boot(False)
    yield
    ui.set_chrome(True)
    ui.set_slot(False)
    ui.set_stage_slot(False)
    ui.set_desk_boot(False)
    ui.set_request_path(None)


def _body_tag(html):
    return re.search(r"<body[^>]*>", html).group(0)


def _attr(html, name):
    m = re.search(name + r'="([^"]*)"', _body_tag(html))
    return None if m is None else htmlmod.unescape(m.group(1))


def _issue(title="단계 칸 이슈"):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, title, body="본문", state="doing", prio="high", size="M")
        assert iid
        return iid
    finally:
        conn.close()


# ── 칸 문서 꼴 ────────────────────────────────────────────────────────────────

def test_stage_slot_page_parts():
    iid = _issue()
    with LiveConsole() as c:
        s0, full = c.get(f"/issues/{iid}/talk")
        s, html = c.get(f"/issues/{iid}/talk?wdstage=1")
    assert s0 == 200 and s == 200
    assert 'class="stage"' in _body_tag(html) and 'class="stage"' not in _body_tag(full)
    head = html[:html.index("<body")]
    assert ui.STAGESLOT_JS_URL in head and head.index(ui.STAGESLOT_JS_URL) < head.index(ui.FEEL_JS_URL)
    assert head.index(ui.STAGESLOT_JS_URL) == min(head.index(m.group(1)) for m in re.finditer(r'<script src="([^"]+)"', head))
    assert ui.STAGE_CSS_URL in head and head.index(ui.shell_css_url()) < head.index(ui.STAGE_CSS_URL)
    assert 'class="stg-back"' in full and 'class="stg-back"' not in html    # 대조군 — 크롬 켬 화면엔 있다
    # 하단 탭은 DOM 에 남고(시트 스크립트가 거기서 메뉴를 읽는다) stage.css 가 감춘다
    assert "<nav>" in html and "body.stage>nav:not(.faces){display:none}" in ui.STAGE_CSS
    for mark in (ui.SLOT_JS_URL, ui.DESK_CSS_URL, ui.DESKBOOT_URL, 'class="slot"'):
        assert mark not in html, mark
    for mark in ('class="fabmain"', 'class="sheet"', 'id="mtog"', 'id="fabtog"', '<aside class="drawer">', 'class="ptr"',
                 ui.SHEET_JS_URL, ui.NAVFOLD_BOOT_URL):
        assert mark in html, mark                                   # 자리 맞추기는 판 3 — 칸 문서에 남는다
    for mark in ('class="top"', 'id="sessionchat"'):
        assert mark in html, mark                                   # 머리·대화 면 머리는 DOM 에 두고 stage.css 가 감춘다
    assert ui.STAGESLOT_JS_URL not in full and ui.STAGE_CSS_URL not in full


def test_a_customer_says_the_name_of_the_screen_below_it():
    """주소로 바로 열면 껍데기가 아래 칸의 이름을 모른다 — 이 화면만 스스로 말한다(이슈 #20796)."""
    of = lambda path: "<body" + ui._stage_head_attrs("가온물산", None, path, stages.of(path, desk.menu_rows()), (None, "고객 기록", None)) + ">"  # noqa: E731
    assert json.loads(_attr(of("/customers/3"), "data-stage-parent")) == ["/projects", "고객과 프로젝트"]
    assert "data-stage-parent" not in of("/projects")


def test_head_attrs_from_head_kwarg():
    iid = _issue("머리 글 <이슈> & 제목")
    with LiveConsole() as c:
        _s, info = c.get(f"/issues/{iid}?wdstage=1")
        _s, talk = c.get(f"/issues/{iid}/talk?wdstage=1")
    for html in (info, talk):
        assert _attr(html, "data-stage-title") == "머리 글 <이슈> & 제목"
        assert _attr(html, "data-stage-sub") == f"#{iid}"
    assert json.loads(_attr(info, "data-faces")) == [["정보", f"/issues/{iid}", 1], ["대화", f"/issues/{iid}/talk", 0]]
    assert json.loads(_attr(talk, "data-faces")) == [["정보", f"/issues/{iid}", 0], ["대화", f"/issues/{iid}/talk", 1]]
    # 판 1 속성 뒤에 선다
    tag = _body_tag(info)
    assert tag.index("data-stage-name=") < tag.index("data-stage-title=") < tag.index("data-stage-sub=") < tag.index("data-faces=")


def test_head_defaults_to_title_and_subtitle_text():
    """`head` 를 안 준 칸 문서 — 제목은 화면 제목, 부제는 부제 글자(마디 꾸밈을 벗긴 것)."""
    ui.set_request_path("/merge/40/gate")
    ui.set_stage_slot(True)
    html = ui.page("게이트 <로그>", "본문", subtitle="claude-home · main & x")
    assert _attr(html, "data-stage-title") == "게이트 <로그>"
    assert _attr(html, "data-stage-sub") == "claude-home · main & x"
    assert json.loads(_attr(html, "data-faces")) == []
    assert 'data-stage-sub="claude-home · main &amp; x"' in _body_tag(html)


def test_faces_are_subnav_only_at_level_one():
    with LiveConsole() as c:
        _s, plain = c.get("/inbox")
        _s, inbox = c.get("/inbox?wdstage=1")
        _s, gate = c.get("/merge/40/gate?wdstage=1")
    sub = re.search(r'<div class="chips" data-subnav="[^"]*">(.*?)</div>', plain, re.S)
    assert sub, "대조군 — /inbox 에 서브탭 줄이 있다"
    chips = re.findall(r'<a class="chip( on)?" href="([^"]+)"[^>]*>([^<]+)</a>', sub.group(1))
    faces = json.loads(_attr(inbox, "data-faces"))
    assert len(faces) == len(chips) >= 2
    assert [f[0] for f in faces] == [htmlmod.unescape(t) for _on, _h, t in chips]
    assert [f[2] for f in faces] == [1 if on else 0 for on, _h, _t in chips]
    assert [ui.addr(f[1]) for f in faces] == [htmlmod.unescape(h) for _on, h, _t in chips]
    assert json.loads(_attr(gate, "data-faces")) == []              # 단계 2 의 서브탭은 뿌리의 형제라 면이 아니다



def test_issues_faces_carry_the_work_and_mine_tabs():
    """`/issues` 칸 문서의 면 줄(최종 리뷰 Important 3) — 껍데기가 칸의 `.top` 을 감춰 제목 줄 탭(#20145 판 3 → #20152 판 1 → #20619 탭 다섯 → #20806 탭 일곱,
    기술지원은 `/field`)이 안 보이므로 탭이 면 줄 맨 앞에 선다. 작업 탭 주소는 `t=work` 를 달아(껍데기 면 누름은 칸의 `a[data-wtab]` click 을 안 거쳐
    기억이 안 바뀐다) 탭 맞춤이 기억(mine)으로 되돌려 보내지 않게 한다. 나머지는 서브탭 칩 가운데 `/issues` 아닌 것. 칸 문서가 아니면 면 줄이 없다."""
    with LiveConsole() as c:
        _s, plain = c.get("/issues")
        _s, work = c.get("/issues?wdstage=1")
        _s, mine = c.get("/issues?t=mine&wdstage=1")
    rest = [[n, p, 0] for n, p, _on in ui.subnav_items("/issues") if p != "/issues"]
    tabs = [["작업", "/issues?t=work"], ["내가 할 일", "/issues?t=mine"], ["끝남", "/issues?t=done"]]   # 끝남 = 셋째 탭(#20361)
    # 넷째부터 일곱째(이슈 #20619 — 만든 순이 탭 줄로 올랐다, #20328 판 2 스카이라인, #20806 최근 2주와 전체 지도)
    later = [["만든 순", "/issues?view=made", 0], ["스카이라인", "/skyline", 0], ["최근 2주", "/river", 0], ["전체 지도", "/map", 0]]
    assert json.loads(_attr(work, "data-faces")) == [t + [int(n == 0)] for n, t in enumerate(tabs)] + later + rest
    assert json.loads(_attr(mine, "data-faces")) == [t + [int(n == 1)] for n, t in enumerate(tabs)] + later + rest
    assert all("t=field" not in f[1] for f in json.loads(_attr(work, "data-faces")))
    assert _attr(work, "data-stage-title") == "이슈"
    assert _attr(plain, "data-faces") is None and 'data-wtab="work"' in plain


def test_subnav_items_population():
    """`subnav` 이 그리는 칩과 같은 모집단 — 빈 자리 표지(`NOSUB`)·숨긴 화면·칩 없는 화면은 빈 목록."""
    assert ui.subnav("/sessions") == ui.NOSUB and ui.subnav_items("/sessions") == []
    for active in ("/inbox", "/merge", "/docs", "/issues", "/sessions", "/keys", "/", "/settings"):
        rows = ui.subnav_items(active)
        assert len(rows) == len(re.findall(r'<a class="chip', ui.subnav(active))), active
        assert all(isinstance(n, str) and p.startswith("/") and isinstance(on, bool) for n, p, on in rows)
        assert sum(on for _n, _p, on in rows) <= 1


def test_subnav_items_follow_folded_menu(monkeypatch):
    """접힌 메뉴(내 메뉴)면 `_team_subnav` 규칙 — 첫 단계 화면엔 없고, 접힌 화면은 첫 단계를 뺀 형제."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    ui.set_mine(("/docs", "/issues", "/decisions", "/infra", "/merge", "/batch"))
    assert ui.subnav_items("/issues") == [] and ui.subnav_items("/merge") == []
    plan = ui.subnav_items("/plan")
    assert [p for _n, p, _on in plan] == re.findall(r'href="([^"]+)"', ui.subnav("/plan"))
    assert ("/plan" in [p for _n, p, on in plan if on]) and not {"/issues", "/decisions", "/merge"} & {p for _n, p, _o in plan}


def test_stage_slot_carries_menu_ver():
    """메뉴 고침(판단 41, 작업 7) — 칸 문서만 `<body>` 에 `data-menu-ver="<ui.menu_ver()>"` 를 싣는다. 껍데기가 제 값과 다르면 하단 탭을
    갈아 끼운다. 끈 문서·데스크톱 칸·크롬 끔에는 없다."""
    ui.set_request_path("/issues")
    ui.set_stage_slot(True)
    on = ui.page("이슈", "본문", active="/issues")
    assert _attr(on, "data-menu-ver") == ui.menu_ver() and re.fullmatch(r"[0-9a-f]{8}", ui.menu_ver())
    ui.set_stage_slot(False)
    assert "data-menu-ver" not in ui.page("이슈", "본문", active="/issues")
    ui.set_slot(True)
    ui.set_stage_slot(True)
    assert "data-menu-ver" not in ui.page("이슈", "본문", active="/issues")
    ui.set_slot(False)
    ui.set_chrome(False)
    assert "data-menu-ver" not in ui.page("이슈", "본문", active="/issues")


def test_off_page_ignores_head():
    """끈 출력은 `head=` 를 줘도 같은 바이트 — 칸 문서가 아니면 머리 글을 싣지 않는다."""
    ui.set_request_path("/issues/12")
    head = ("제목", "#12", (("정보", "/issues/12", True), ("대화", "/issues/12/talk", False)))
    assert ui.page("이슈", "본문", active="/issues") == ui.page("이슈", "본문", active="/issues", head=head)
    ui.set_slot(True)
    assert ui.page("이슈", "본문", active="/issues") == ui.page("이슈", "본문", active="/issues", head=head)
    ui.set_slot(False)
    ui.set_chrome(False)
    ui.set_stage_slot(True)                                         # 크롬 끔이 이긴다
    assert ui.page("이슈", "본문", active="/issues") == ui.page("이슈", "본문", active="/issues", head=head)
    ui.set_request_path(None)
    ui.set_chrome(True)
    ui.set_stage_slot(False)
    assert ui.page("이슈", "본문") == ui.page("이슈", "본문", head=head)


def test_wdslot_beats_stage():
    """두 표지가 함께 오면 데스크톱 칸이 이긴다(칸 문서는 `chrome and not slot`)."""
    ui.set_request_path("/issues")
    ui.set_slot(True)
    ui.set_stage_slot(True)
    html = ui.page("이슈", "본문", active="/issues")
    assert 'class="slot"' in _body_tag(html) and ui.STAGESLOT_JS_URL not in html and "data-faces" not in html


# ── 들머리·302 ────────────────────────────────────────────────────────────────

def test_stage_redirect_and_post_keep_marker(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    iid = _issue()
    body = urllib.parse.urlencode({"token": TOKEN, "state": "hold", "back": "/issues"}).encode()
    with LiveConsole() as c:
        s, h, _b = c.request("POST", f"/issues/{iid}/state?wdstage=1", {"Content-Type": FORM_CT}, body)
        s0, h0, _b0 = c.request("POST", f"/issues/{iid}/state", {"Content-Type": FORM_CT}, body)
        sg, hg, _bg = c.request("GET", "/today?wdstage=1")
        sr, hr, _br = c.request("GET", "/?wdstage=1")
        ss, hs, _bs = c.request("GET", "/?stage=1")
    assert s in (302, 303), (s, h, _b[-600:])
    loc = urllib.parse.urlsplit(h["location"])
    assert loc.path == "/issues" and "wdstage=1" in loc.query.split("&"), h["location"]
    assert s0 in (302, 303) and "wdstage" not in h0["location"]
    assert sg == 302 and "wdstage=1" in urllib.parse.urlsplit(hg["location"]).query.split("&"), hg["location"]
    assert sr == 302 and urllib.parse.urlsplit(hr["location"]).query.split("&").count("wdstage=1") == 1, hr["location"]
    assert ss == 302 and "stage=1" in urllib.parse.urlsplit(hs["location"]).query.split("&"), hs["location"]


def test_slot_location_marks():
    """`_slot_location` — 칸 표지 둘을 저마다 잇고, 두 번 붙이지 않는다. 조각은 뒤에 그대로."""
    class H:
        _resp_code = 302
        _REDIRECTS = console.Handler._REDIRECTS
    h = H()
    f = console.Handler._slot_location
    ui.set_stage_slot(True)
    assert f(h, "/issues?x=1#d3") == "/issues?x=1&wdstage=1#d3"
    assert f(h, "/issues?wdstage=1") == "/issues?wdstage=1"
    assert f(h, "https://x/issues") == "https://x/issues"
    ui.set_slot(True)
    assert f(h, "/issues") == "/issues?wdslot=1&wdstage=1"
    ui.set_stage_slot(False)
    assert f(h, "/issues") == "/issues?wdslot=1"
    h._resp_code = 200
    assert f(h, "/issues") == "/issues"


def test_slot_location_adds_chrome_marks():
    """따로 창·알림 판·조수 창(`chrome=0`)의 POST 착지도 크롬 끔을 잇는다(이슈 #20297) — 조수 창이면 `secwin=1` 도. 두 번 붙이지 않는다."""
    class H:
        _resp_code = 302
        _REDIRECTS = console.Handler._REDIRECTS
    h = H()
    f = console.Handler._slot_location
    ui.set_chrome(False)
    try:
        assert f(h, "/inbox?x=1#a") == "/inbox?x=1&chrome=0#a"
        assert f(h, "/inbox?chrome=0") == "/inbox?chrome=0"
        ui.set_secwin(True)
        assert f(h, "/inbox") == "/inbox?chrome=0&secwin=1"
        h._resp_code = 200
        assert f(h, "/inbox") == "/inbox"
    finally:
        ui.set_secwin(False)
        ui.set_chrome(True)


def test_post_302_keeps_chrome(monkeypatch):
    """따로 창에서 보낸 폼(액션에 `chrome=0`, web/panel.js)의 302 착지에 `chrome=0` 이 선다(이슈 #20297) — 빠지면 따로 창 안에 레일이 선다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    iid = _issue()
    body = urllib.parse.urlencode({"token": TOKEN, "state": "hold", "back": "/issues"}).encode()
    with LiveConsole() as c:
        s, h, _b = c.request("POST", f"/issues/{iid}/state?chrome=0", {"Content-Type": FORM_CT}, body)
        s0, h0, _b0 = c.request("POST", f"/issues/{iid}/state", {"Content-Type": FORM_CT}, body)
    assert s in (302, 303), (s, h, _b[-600:])
    assert urllib.parse.urlsplit(h["location"]).query.split("&").count("chrome=0") == 1, h["location"]
    assert s0 in (302, 303) and "chrome" not in h0["location"]


def test_routes_never_see_stage_markers(monkeypatch):
    """`POST /op` 은 질의와 폼을 합친다 — 단계 표지 둘(`wdstage`·`stage`)은 들머리가 떼어 hard 동작 매개변수에 섞이지 않는다."""
    import dispatch
    fake_ops(monkeypatch)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    ran = []
    monkeypatch.setattr(dispatch, "run_op", lambda op: (ran.append(op["argv"]), ("ok", 0))[1])
    with LiveConsole() as c:
        body = urllib.parse.urlencode({"token": TOKEN, "name": "slot-down", "slot": "3", "confirm": "1"}).encode()
        s1, _h, _b = c.request("POST", "/op?wdstage=1&stage=1", {"Content-Type": FORM_CT}, body)
        _s, _h, plain = c.request("GET", "/confirm?name=slot-down&slot=3")
        _s, _h, inslot = c.request("GET", "/confirm?name=slot-down&slot=3&wdstage=1&stage=1")
    assert s1 == 200 and ran == [["true", "3"]]
    tail = inslot.split("<body", 1)[1].split("<script", 1)[0]
    assert 'name="wdstage"' not in inslot and 'name="stage"' not in inslot and "wdstage=1" not in tail and "stage=1" not in tail
    assert 'name="slot" value="3"' in plain and 'name="slot" value="3"' in inslot
    assert 'class="stage"' in _body_tag(inslot)


def test_prebuild_key_tells_stage(monkeypatch):
    keys = []

    class Store:
        def get(self, key, *a, **kw):
            keys.append(key)
            return 200, "<!doctype html><p>PREBUILT</p>"
    monkeypatch.setattr(console, "_PREBUILD", Store())
    with LiveConsole() as c:
        _s, _h, plain = c.request("GET", "/issues")
        _s, _h, stage = c.request("GET", "/issues?wdstage=1")
        _s, _h, both = c.request("GET", "/issues?wdstage=1&stage=1")
    assert all("PREBUILT" in x for x in (plain, stage, both))
    # 넷째 칸은 보는 저장소 범위(이슈 #20179 판 4 — 쿠키 없는 요청은 「전체」 None)
    assert keys == [("/issues", None, True, None), ("/issues", None, "stage", None), ("/issues", None, "stage", None)]


def test_render_target_stage_form():
    """열쇠의 `"stage"` 꼴이 칸 문서를 그리고, 그린 뒤 표지가 남지 않는다."""
    key = ("/issues", None, "stage", None)
    code, body = console.render_target(key, console.target_ctx(key))
    assert code == 200 and 'class="stage"' in _body_tag(body) and ui.STAGESLOT_JS_URL in body
    assert not ui.stage_slot_on()


# ── 공유 조각의 표지 거르기 ───────────────────────────────────────────────────

def test_capture_filters_drop_stage_markers():
    """마킹 주소(`mark.js`)·화면 굽기 물음(`bake.js`)은 셸 표지를 거른다 — 단계 표지 둘도."""
    mark = str(ui.MARK_JS)
    assert "/^(wdslot|desk|wdstage|stage)(=|$)/" in mark
    bake = str(ui.BAKE_JS)
    assert "k !== 'wdslot' && k !== 'desk' && k !== 'wdstage' && k !== 'stage'" in bake


def test_stage_talk_keeps_the_statusline_line_where_the_head_hides():
    """칸 문서에서 대화 면 머리(`.hd`, 부제의 「컨텍스트 N%」)를 감추는 폰 판정 블록은 바닥 statusline 값 줄을 다시 세운다(이슈 #20352).
    폰 대화 면(talk.css)은 그 값 줄을 머리 부제에 맡겨 감추니, 머리만 감추고 이 줄을 빼면 모델·컨텍스트·한도가 화면 어디에도 없다.
    다시 세우는 선택자는 talk.css 의 감추는 선택자를 `body.stage` 로 감싼 꼴이라 이긴다(더 구체적이다)."""
    hide_line = "#sessionchat.talk>.sc-dockwrap>.tk-subrow>.sc-subslot>*"
    talk_css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "talk.css"),
                    encoding="utf-8").read()
    assert hide_line in talk_css                      # 폰 대화 면은 여전히 값 줄을 감춘다 — 그래서 칸 문서가 다시 세워야 한다
    block = media_block(ui.STAGE_CSS, "@media (max-width:1179px) and (pointer:coarse){")
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    # 머리 감춤은 같은 블록의 감춤 묶음(`a,b,…{display:none}`) 안 한 선택자여도 된다 — 낱 규칙 꼴만 찾으면 묶음으로 합친 머지 풀이가
    # 동작 그대로 빨강이 된다(이슈 #20409)
    hidden = {sel.strip() for sels, decl in re.findall(r"([^{}]+)\{([^{}]*)\}", block)
              if decl.strip() == "display:none" for sel in sels.split(",")}
    assert "body.stage #sessionchat.talk>.hd" in hidden
    assert ("body.stage #sessionchat.talk>.sc-dockwrap>.tk-subrow>.sc-subslot>.sc-subx:not(:empty){display:block}"
            in block)
