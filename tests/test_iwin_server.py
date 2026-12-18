"""이슈 창·따로 창의 칸 안 이슈 문서 — 서버 표지 `wdiw=1`(이슈 #20445 판 1 작업 2).

표지는 입구에서 읽고 떼어 라우트는 못 본다. 표지 문서는 크롬을 끈 `<body class="nochrome iwin">` 이고 레일·숨은 단축키 틀·다시 붙이기가
없다. 미리 짓기 열쇠의 꼴은 `"iwin"`, 302 착지는 `wdiw=1` 을 잇고 `chrome=0` 은 잇지 않는다(`web/popout.js` `isPop`·`web/keys.js`
`panelFrame` 이 착지를 따로 창·알림 판으로 잘못 읽는다). 미리 받기(fetch, `Sec-Fetch-Dest: empty`)는 열람을 적지 않는다.
"""
import re
import urllib.parse

import pytest

import console
import desk
import next_action as na
import tracker
import ui
from helpers import LiveConsole
from test_prebuild import _fetch as _pb_fetch, live  # noqa: F401 — 미리 짓기 저장소·짓기를 진짜로 세우는 fixture(작업 5)

TOKEN = "pane-token"
DOC = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-CH-UA-Mobile": "?0"}
FRAME = {"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Mode": "navigate"}
FETCH = {"Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors"}


@pytest.fixture(autouse=True)
def _reset():
    ui.set_chrome(True)
    ui.set_iwin(False)
    yield
    ui.set_chrome(True)
    ui.set_iwin(False)
    ui.set_request_path(None)


@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


@pytest.fixture
def iid():
    c = tracker.connect()
    try:
        return tracker.create(c, "칸 안 이슈", body="본문", state="doing", prio="high", size="M")
    finally:
        c.close()


def _body_tag(html):
    return re.search(r"<body[^>]*>", html).group(0)


def _seen(n):
    c = tracker.connect()
    try:
        return tracker.seen_get(c, n, na.reader(c))
    finally:
        c.close()


def _query(loc):
    return urllib.parse.urlsplit(loc).query.split("&")


def _assert_iwin_doc(html):
    assert 'class="nochrome iwin"' in _body_tag(html)
    assert 'id="slot-hk"' not in html                    # 숨은 단축키 틀 — 목록 문서의 키가 판 밖에서 받는다
    assert "data-dock" not in html                       # 다시 붙이기 — 판·창은 본 창이 아니다
    assert 'class="drawer' not in html and 'id="mtog"' not in html   # 레일·서랍 없음
    # 머리 줄은 판·창의 것이라 감춘다 — DOM 은 남긴다: `.topmark[data-token]` 이 마킹·화면 보내기·보기 설정의 토큰 자리다
    assert 'class="topmark' in html.split('class="top"', 1)[1].split("</div>", 1)[0]
    assert "body.iwin > .top{display:none}" in ui.CSS


# ── 1·7. 표지 문서의 꼴과 「화면째」 대조 ────────────────────────────────────────────────────────

def test_marked_detail_is_chromeless_iwin_doc(lc, iid):
    st, _loc, html = lc.get_raw(f"/issues/{iid}?wdiw=1", FRAME)
    assert st == 200
    _assert_iwin_doc(html)


def test_unmarked_detail_has_no_iwin(lc, iid):
    st, _loc, html = lc.get_raw(f"/issues/{iid}", FRAME)
    assert st == 200 and "iwin" not in _body_tag(html) and "wdiw" not in html


# ── 2. 셸이 서지 않는다 ─────────────────────────────────────────────────────────────────────────

def test_query_off_reads_iwin_mark():
    assert desk._query_off({"wdiw": ["1"]})
    assert not desk._query_off({"wdiw": ["0"]})


def test_marked_document_navigation_gets_no_shell(lc, iid, monkeypatch):
    import stageshell
    monkeypatch.setattr(ui, "desk_window", lambda: "tabs")
    monkeypatch.setattr(desk, "PLAIN", False)       # 셸 판정이 서는 상태에서 표지가 막는지 잰다
    q = {"wdiw": ["1"], desk.OFF_PARAM: ["1"]}
    assert not desk.wants_shell("GET", f"/issues/{iid}", q, DOC)
    assert not desk.boot_wanted("GET", f"/issues/{iid}", {"wdiw": ["1"]}, DOC)
    assert not stageshell.wants_shell("GET", f"/issues/{iid}", {"wdiw": ["1"], stageshell.PARAM: ["1"]}, DOC)
    assert not stageshell.boot_wanted("GET", f"/issues/{iid}", {"wdiw": ["1"]}, DOC, True)
    for path in (f"/issues/{iid}?wdiw=1&desk=1", f"/issues/{iid}?wdiw=1&stage=1", f"/issues/{iid}?wdiw=1"):
        st, _loc, html = lc.get_raw(path, DOC)
        assert st == 200, path
        tag = _body_tag(html)
        assert "desk-shell" not in tag and "stage-shell" not in tag, path
        assert 'class="nochrome iwin"' in tag, path


# ── 3. 대화 면 ──────────────────────────────────────────────────────────────────────────────────

def test_marked_talk_has_new_window_but_no_back_or_dock(lc, iid):
    st, _loc, html = lc.get_raw(f"/issues/{iid}/talk?wdiw=1", FRAME)
    assert st == 200
    assert 'class="nochrome iwin"' in _body_tag(html)
    assert 'a class="btn ghost tk-win"' in html
    assert 'class="tk-back tipdown"' not in html and 'class="btn ghost tk-dock"' not in html   # 글자 `tk-dock` 은 인라인 CSS 에도 있다


def test_chrome0_talk_keeps_old_shape(lc, iid):
    """대조군 — 표지 없는 `chrome=0` 대화 면(새 창 #2399·따로 창)은 지금처럼 새 창 단추가 없고 다시 붙이기가 있다."""
    st, _loc, html = lc.get_raw(f"/issues/{iid}/talk?chrome=0", FRAME)
    assert st == 200
    assert 'a class="btn ghost tk-win"' not in html and 'class="btn ghost tk-dock"' in html
    assert 'class="tk-back tipdown"' in html and "iwin" not in _body_tag(html)


# ── 4. 미리 짓기 열쇠 ───────────────────────────────────────────────────────────────────────────

def test_target_key_form_is_iwin():
    h = console.Handler.__new__(console.Handler)
    ui.set_iwin(True)
    ui.set_chrome(False)
    assert h._target_key("/issues/5")[2] == "iwin"
    ui.set_iwin(False)
    assert h._target_key("/issues/5")[2] is False        # 표지 없는 패널은 종전 꼴


def test_render_target_iwin_draws_marked_doc_and_restores(iid):
    key = (f"/issues/{iid}", None, "iwin", None)
    ui.set_iwin(False)
    ui.set_chrome(True)
    code, html = console.render_target(key, console.target_ctx(key))
    assert code == 200
    _assert_iwin_doc(html)
    assert ui.iwin_on() is False and ui.chrome_on() is True
    ui.set_iwin(True)
    ui.set_chrome(False)
    console.render_target(key, console.target_ctx(key))
    assert ui.iwin_on() is True and ui.chrome_on() is False


# ── 5. 302 잇기 ─────────────────────────────────────────────────────────────────────────────────

def test_marked_post_redirect_carries_wdiw_not_chrome0(lc, iid):
    st, loc, _b = lc.post(f"/issues/{iid}/state?wdiw=1", {"state": "hold"}, token=TOKEN)
    assert st == 302 and "wdiw=1" in _query(loc) and "chrome=0" not in loc
    c = tracker.connect()
    try:
        lid = tracker.add_log(c, iid, "원문")
    finally:
        c.close()
    st, loc, _b = lc.post(f"/issues/{iid}/log/{lid}/edit?wdiw=1", {"text": "고침"}, token=TOKEN)
    assert st == 302 and "wdiw=1" in _query(loc) and "chrome=0" not in loc
    assert loc.endswith(f"#log{lid}")                    # 조각은 뒤에 그대로


def test_marked_post_body_answer_is_marked_and_get_is_not(lc, iid):
    # 이동 없이 본문으로 답한 POST(띄우기 확인 200, 없는 경로 404)는 몸에 `iw-post` 를 단다 — web/issuewin.js `landed` 가 그 본문을 덮거나 바깥으로
    # 넘기지 않는다. GET 과 표지 없는 POST 에는 없다(POST 가 남긴 표시가 다음 요청에 묻지 않는다)
    st, _l, b = lc.post(f"/issues/{iid}/session?wdiw=1", {}, token=TOKEN)
    assert st == 200 and 'class="nochrome iwin iw-post"' in _body_tag(b)
    st, _l, b = lc.post(f"/issues/{iid}/nosuch?wdiw=1", {}, token=TOKEN)
    assert st == 404 and "iw-post" in _body_tag(b)
    assert b.count(ui.ISSUEWIN_JS_URL) == 1                    # 확인·거절 화면도 이슈 창 키(j·k·Esc·←)를 받는다
    assert "iw-post" not in _body_tag(lc.get_raw(f"/issues/{iid}?wdiw=1", FRAME)[2])
    st, _l, b = lc.post(f"/issues/{iid}/nosuch", {}, token=TOKEN)
    assert st == 404 and "iw-post" not in _body_tag(b) and ui.ISSUEWIN_JS_URL not in b


def test_chrome0_post_redirect_keeps_chrome0(lc, iid):
    """대조군 — 표지 없는 `chrome=0` 문서의 POST 302 는 지금처럼 `chrome=0`."""
    st, loc, _b = lc.post(f"/issues/{iid}/state?chrome=0", {"state": "hold"}, token=TOKEN)
    assert st == 302 and "chrome=0" in _query(loc) and "wdiw" not in loc


def test_marked_get_redirect_carries_wdiw_not_chrome0(lc):
    st, loc, _b = lc.get_raw("/?wdiw=1", FRAME)
    assert st == 302 and _query(loc).count("wdiw=1") == 1 and "chrome=0" not in loc
    st, loc, _b = lc.get_raw("/?chrome=0", FRAME)
    assert st == 302 and "chrome=0" in _query(loc) and "wdiw" not in loc


# ── 6. 열람 ─────────────────────────────────────────────────────────────────────────────────────

def test_fetch_of_marked_doc_does_not_record_view(lc, iid):
    assert lc.get_raw(f"/issues/{iid}?wdiw=1", FETCH)[0] == 200
    assert _seen(iid) is None
    assert lc.get_raw(f"/issues/{iid}?wdiw=1", FRAME)[0] == 200
    assert _seen(iid) is not None


def test_headerless_get_of_marked_doc_records_view(lc, iid):
    """`Sec-Fetch-Dest` 머리가 없으면(https 가 아닌 원격 주소의 fetch) 사람으로 센다 — 브라우저 쪽 미리 받기를 `isSecureContext` 로 막는 근거."""
    assert lc.get_raw(f"/issues/{iid}?wdiw=1", {})[0] == 200
    assert _seen(iid) is not None


# ── 7. 자산 싣는 자리(작업 3) ───────────────────────────────────────────────────────────────────

def _set_open_in(v):
    c = tracker.connect()
    try:
        tracker.setting_set(c, "issues.open_in", v)
    finally:
        c.close()


def test_issuewin_tags_only_where_setting_or_marker_says(lc, iid):
    paths = ["/issues", f"/issues/{iid}", f"/issues/{iid}/talk"]
    _set_open_in("page")
    for p in paths:
        st, _loc, html = lc.get_raw(p, FRAME)
        assert st == 200 and ui.ISSUEWIN_JS_URL not in html, p        # 「화면째」 바이트 그대로
    _set_open_in("pane")
    for p in paths:
        st, _loc, html = lc.get_raw(p, FRAME)
        assert st == 200 and html.count(ui.ISSUEWIN_JS_URL) == 1 and html.count(ui.ISSUEWIN_CSS_URL) == 1, p
    _set_open_in("page")                                       # 표지 문서는 설정과 무관하게 싣는다
    for p in paths[1:]:
        st, _loc, html = lc.get_raw(p + "?wdiw=1", FRAME)
        assert st == 200 and html.count(ui.ISSUEWIN_JS_URL) == 1, p


# ── 8. 미리 받기 뒤 판(작업 5) ──────────────────────────────────────────────────────────────────

def test_prefetch_builds_store_then_frame_serves_it_and_records_view(live):
    """이슈 창의 미리 받기(fetch, dest `empty`)가 미리 짓기 저장소에 꼴 `iwin` 판을 짓고, 이어 온 판 iframe 탐색(dest `iframe`)이 같은
    열쇠로 그것을 받는다. 열람은 둘째(사람이 본 판)에만 적힌다 — 미리 받기가 지은 판을 내도 열람 적기는 요청 쪽에서 돈다."""
    lc, iid, mgr, _proc = live
    path = f"/issues/{iid}?wdiw=1"
    s0 = mgr.stats()
    a = _pb_fetch(lc, path, FETCH)
    s1 = mgr.stats()
    assert a[0] == 200 and b'class="nochrome iwin"' in a[2]
    assert s1.get("build_req", 0) == s0.get("build_req", 0) + 1               # 미리 받기가 지었다
    assert _seen(iid) is None                                                 # 열람은 안 적었다
    b = _pb_fetch(lc, path, FRAME)
    s2 = mgr.stats()
    assert b[0] == 200 and b[2] == a[2]
    assert s2.get("serve", 0) == s1.get("serve", 0) + 1                       # 지어 둔 판을 냈다
    assert s2.get("build_req", 0) == s1.get("build_req", 0)
    assert _seen(iid) is not None                                             # 판이 연 것은 열람으로 적었다
