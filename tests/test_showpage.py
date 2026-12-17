"""콘솔 「보여 주는 화면」 `/show` 와 공유 확인 주소 `showreg.share_url`(이슈 #20059 판 4 작업 6).

행은 표에 바로 넣는다(허용 자리·포트 검사는 `test_showreg.py` 몫). 사내는 `LiveConsole`, 사외는 `helpers.relay_request` 로 실제 콘솔
핸들러에 넣는다. 팀 서버가 받는 꼴인지는 서버의 검사 함수(`server.share`)로 잰다 — 콘솔 모듈은 그것을 싣지 않는다.
"""
import html as _html
import json
import os
import re
import subprocess
import urllib.parse

import pytest

import config
import console
import hotkeys
import relayproto
import showpage
import showreg
import teamapi
import tracker
import ui
import helpers  # noqa: E402
from helpers import RELAY_PREFIX, LiveConsole, relay_request
from server import share
from test_decpanel_js import PW, needs_browser

TOKEN = "show-page-token"
TEAM = "https://team.example/watchdog"
ORIGIN = "https://out.example"
FOLDER, FILE, PORT = "a" * 32, "b" * 32, "c" * 32
OWNER_HDRS = {relayproto.H_VIEWER: "fedcba9876543210" * 2}
GUEST_HDRS = {**OWNER_HDRS, relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_GUEST: "1"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)


def _add(key, kind, target, *, title="", issue=None, sub="", created=None, last_opened=""):
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO show(key, kind, target, title, issue, created, last_opened, sub) VALUES(?,?,?,?,?,?,?,?)",
                     (key, kind, target, title, issue, created or tracker._now(), last_opened, sub))
        conn.commit()
    finally:
        conn.close()
    showreg.forget(key)


def _three():
    _add(FOLDER, "folder", "/srv/repo/docs", title="매뉴얼", issue=7, last_opened=tracker._now())
    _add(FILE, "file", "/srv/repo/a/한 장.html")
    _add(PORT, "port", "http://127.0.0.1:8104", sub="cmp/index.html?x=1")


def _page():
    return showpage.render_page(TOKEN)


def _rows(html):
    """화면의 줄들 — 열쇠마다 그 줄의 HTML(끄기 폼까지)."""
    out = {}
    for part in html.split('<div class="row">')[1:]:
        part = part.partition("</form>")[0]
        out[re.search(r'name="key" value="([0-9a-f]{32})"', part).group(1)] = part
    return out


def _text(html):
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _open(row):
    """이름 링크 — `(주소, 속성 글)`."""
    m = re.search(r'<a class="shw-n" href="([^"]*)"([^>]*)>', row)
    return _html.unescape(m.group(1)), m.group(2)


# ── 화면 ────────────────────────────────────────────────────────────────────

def test_empty_list(team):
    html = _page()
    assert "<title>관제소 · 보여 주는 화면</title>" in html
    assert "세션이 watchdog show 로 보여 준 것이 여기 선다" in _text(html)
    assert "기본은 나만 본다. 남에게는 포털에서 허용한 것만 열린다" in _text(html)
    assert f'href="{TEAM}/share"' in html and "보여 주는 중" in html
    assert _rows(html) == {}


def test_folder_file_and_port_rows(team):
    _three()
    rows = _rows(_page())
    assert set(rows) == {FOLDER, FILE, PORT}
    folder, file_, port = _text(rows[FOLDER]), _text(rows[FILE]), _text(rows[PORT])
    assert "매뉴얼" in folder and "폴더" in folder and 'href="/issues/7"' in rows[FOLDER] and "연 적 없음" not in folder
    assert "한 장.html" in file_ and "파일" in file_ and "/issues/" not in rows[FILE] and "연 적 없음" in file_
    assert "127.0.0.1:8104" in port and "포트 8104" in port
    for key, row in rows.items():
        assert "등록" in _text(row) and row.count('action="/show"') == 1, key
        assert re.search(r'<a class="btn sm ghost" href="https://team\.example/watchdog/share\?key=' + key
                         + r'[^"]*" target="_blank" rel="noopener"', row), key


def test_name_opens_the_first_path_in_a_new_tab(team):
    _three()
    rows = _rows(_page())
    assert _open(rows[FOLDER])[0] == f"/show/{FOLDER}/"
    assert _open(rows[FILE])[0] == f"/show/{FILE}/%ED%95%9C%20%EC%9E%A5.html"
    assert _open(rows[PORT])[0] == f"/show/{PORT}/cmp/index.html?x=1"
    for row in rows.values():
        assert 'target="_blank"' in _open(row)[1] and 'rel="noopener"' in _open(row)[1]


def test_name_is_escaped_everywhere(team):
    evil = '<img src=x onerror=alert(1)>"\'</script>'
    _add(FOLDER, "folder", "/srv/x", title=evil)
    row = _rows(_page())[FOLDER]
    assert "<img" not in row and "</script" not in row and evil in _html.unescape(row)
    ask = re.search(r'onsubmit="([^"]*)"', row).group(1)               # 확인 글은 JS 글자이자 속성 값이다
    assert "'" not in ask and evil.replace('"', '\\"') in _html.unescape(ask)


def test_blank_or_invisible_title_still_has_a_name_to_press(team):
    _add(FOLDER, "folder", "/srv/x/시안", title="​ ‮")
    assert "시안" in _text(_rows(_page())[FOLDER])


def test_without_team_server_no_share_and_no_portal_link(monkeypatch):
    for value in ("", "ftp://team.example", "javascript:alert(1)", "team.example/watchdog", "https://"):
        monkeypatch.setattr(teamapi, "url", lambda v=value: v)
        assert showreg.share_url({"key": FOLDER, "kind": "folder", "target": "/srv/x", "title": ""}) == "", value
    _three()
    html = _page()
    assert set(_rows(html)) == {FOLDER, FILE, PORT}
    assert "팀에 보여 주기" not in html and "보여 주는 중" not in html and "/share" not in html


def test_list_failure_says_so(monkeypatch):
    import sqlite3

    def boom(*_a, **_kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    html = _page()
    assert "목록을 읽지 못했다" in html and "database is locked" in html


def test_menu_entry_stands_next_to_sessions():
    """「도구 모두」에서 「세션」 바로 뒤 — 서브탭 칸이 없고 첫 단계로도 못 고른다(`/sessions` 와 같은 자리)."""
    items = [p for p, *_ in ui.drawer_items("/issues", "작업")]
    assert items[items.index("/sessions") + 1] == "/show"
    assert "/show" not in [p for p, *_ in ui.SUBNAV["/issues"]] and "/show" in ui.NO_FIRST_TIER
    assert ui.GROUP["/show"] == "/issues" and hotkeys.factory()["/show"] == "0"


# ── 라우트 ──────────────────────────────────────────────────────────────────

def test_get_and_off_inside(team):
    _three()
    with LiveConsole() as lc:
        code, html = lc.get("/show")
        assert code == 200 and set(_rows(html)) == {FOLDER, FILE, PORT}
        for tok in ("", "틀린 토큰"):                               # 폼 토큰이 없거나 틀리면 아무것도 안 끈다
            code, loc, _b = lc.post("/show", {"key": PORT}, token=tok)
            assert (code, loc) == (403, "")
        assert set(_rows(lc.get("/show")[1])) == {FOLDER, FILE, PORT}
        code, loc, _b = lc.post("/show", {"key": PORT}, token=TOKEN)
        assert (code, loc) == (303, "/show")
        assert set(_rows(lc.get("/show")[1])) == {FOLDER, FILE}
        assert lc.get(f"/show/{PORT}/")[0] == 404                        # 주소도 그 자리에서 닫힌다
        for key in (PORT, "", "nope"):                                   # 이미 꺼졌거나 꼴이 아닌 열쇠 — 목록으로 돌아간다
            assert lc.post("/show", {"key": key}, token=TOKEN)[:2] == (303, "/show")
        assert set(_rows(lc.get("/show")[1])) == {FOLDER, FILE}


def test_off_key_is_not_in_the_console_log(team, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    _three()
    with LiveConsole() as lc:
        lc.get("/show")
        lc.post("/show", {"key": PORT}, token=TOKEN)
    text = log.read_text(encoding="utf-8")
    assert "/show" in text and not any(k in text for k in (FOLDER, FILE, PORT))


def test_exact_route_does_not_take_the_key_paths(team):
    """정확 경로 `/show` 와 접두 `/show/` 는 서로의 몫을 받지 않는다."""
    _three()
    with LiveConsole() as lc:
        for path in ("/show/", f"/show/{FOLDER}", "/shows"):
            code, body = lc.get(path)
            assert code == 404 and FILE not in body, path
        assert lc.post("/show/", {"key": PORT}, token=TOKEN)[0] == 404
        assert set(_rows(lc.get("/show?x=1")[1])) == {FOLDER, FILE, PORT}


def test_outside_owner_gets_prefixed_addresses(team, relay_srv):
    _three()
    status, _h, body = relay_request(relay_srv, "GET", "/show", OWNER_HDRS, origin=ORIGIN)
    rows = _rows(body.decode("utf-8"))
    assert status == 200 and _open(rows[PORT])[0] == f"{RELAY_PREFIX}/show/{PORT}/cmp/index.html?x=1"
    assert f'href="{RELAY_PREFIX}/issues/7"' in rows[FOLDER] and f'action="{RELAY_PREFIX}/show"' in rows[FOLDER]
    assert f"{TEAM}/share?key={FOLDER}" in rows[FOLDER]                  # 포털 주소에는 콘솔의 접두가 붙지 않는다
    body = urllib.parse.urlencode({"token": TOKEN, "key": PORT}).encode()
    status, h, _b = relay_request(relay_srv, "POST", "/show", {**OWNER_HDRS, **FORM}, body, origin=ORIGIN)
    assert status == 303 and h["location"] == f"{RELAY_PREFIX}/show"


def test_guest_gets_the_same_empty_404_and_nothing_changes(team, relay_srv):
    """손님에게 `/show` 는 없는 주소와 구별되지 않는다 — 목록도, 끄기도(맞는 폼 토큰을 실어도) 닿지 않는다. 주인의 같은 요청은 답한다."""
    _three()
    body = urllib.parse.urlencode({"token": TOKEN, "key": PORT}).encode()
    none = {k: v for k, v in relay_request(relay_srv, "GET", "/no-such", GUEST_HDRS, origin=ORIGIN)[1].items() if k != "date"}
    for hdrs in (GUEST_HDRS, {relayproto.H_GUEST: "1"}):                 # 표가 있든 없든
        for method, path, sent in (("GET", "/show", b""), ("GET", "/show?x=1", b""), ("POST", "/show", body)):
            status, h, got = relay_request(relay_srv, method, path, {**hdrs, "X-Watchdog-Token": TOKEN, **(FORM if sent else {})},
                                           sent, origin=ORIGIN)
            assert (status, got) == (404, b""), (method, path)
            assert "location" not in h and h["content-type"].startswith("text/plain")
            if hdrs is GUEST_HDRS:
                assert {k: v for k, v in h.items() if k != "date"} == none, (method, path)
    status, _h, got = relay_request(relay_srv, "GET", "/show", OWNER_HDRS, origin=ORIGIN)
    assert status == 200 and set(_rows(got.decode("utf-8"))) == {FOLDER, FILE, PORT}


# ── 공유 확인 주소 ───────────────────────────────────────────────────────────

def _asked(url):
    """확인 주소의 세 값 — 포털이 질의를 읽는 꼴(`parse_qs`, 빈 값 남김)로 푼다."""
    head, _s, query = url.partition("?")
    assert head == TEAM + "/share"
    q = urllib.parse.parse_qs(query, keep_blank_values=True, strict_parsing=True)
    assert set(q) == {"key", "path", "name"} and all(len(v) == 1 for v in q.values())
    return q["key"][0], q["path"][0], q["name"][0]


def _row(kind, target, title="", sub=""):
    return {"key": PORT, "kind": kind, "target": target, "title": title, "sub": sub}


@pytest.mark.parametrize("row,path,name", [
    (_row("folder", "/srv/repo/docs"), "", "docs"),
    (_row("folder", "/srv/repo/docs", "매뉴얼 비교"), "", "매뉴얼 비교"),
    (_row("file", "/srv/한 장.html"), "%ED%95%9C%20%EC%9E%A5.html", "한 장.html"),
    (_row("port", "http://127.0.0.1:8104", sub="cmp/index.html?tok=1"), "cmp/index.html", "127.0.0.1:8104"),
    (_row("port", "http://127.0.0.1:8104", sub="?x=1"), "", "127.0.0.1:8104"),
    (_row("port", "http://127.0.0.1:8104", "가" * 90), "", "가" * 40),
    (_row("folder", "/srv/x", " 두\n줄\x07 이름 "), "", "두 줄 이름"),
    (_row("folder", "/srv/x", "가" * 39 + " 나다"), "", "가" * 39),
])
def test_share_url_values(team, row, path, name):
    assert _asked(showreg.share_url(row)) == (PORT, path, name)


@pytest.mark.parametrize("given", [
    "http://127.0.0.1:8104/가이드/첫 장.html?q=값", "http://127.0.0.1:8104/a/../../issues", "http://127.0.0.1:8104/..\\..\\issues",
    "http://127.0.0.1:8104/a%2Fb", "http://127.0.0.1:8104/a%5cb", "http://127.0.0.1:8104/%2e%2e/x", "http://127.0.0.1:8104//x//y",
    "http://127.0.0.1:8104/\x01\x7f", "http://127.0.0.1:8104/" + "긴" * 200, "http://127.0.0.1:8104/" + "a" * 301,
    "http://127.0.0.1:8104/100%", 'http://127.0.0.1:8104/"><b>', "http://127.0.0.1:8104/a;b=1/?x#조각", "http://127.0.0.1:8104",
])
def test_portal_accepts_every_port_share_url(team, given):
    """`register` 가 적는 첫 경로(`url_sub`)가 무엇이든 포털의 꼴 검사를 지난다 — 지날 수 없는 경로면 그 서버의 뿌리로 보낸다."""
    sub = showreg.url_sub(given)
    key, path, name = _asked(showreg.share_url(_row("port", "http://127.0.0.1:8104", sub=sub)))
    share.check_target(key, path)                                        # 틀리면 `share.Bad`
    assert path in (sub.partition("?")[0], "") and share.clean_name(name) == name
    _add(PORT, "port", "http://127.0.0.1:8104", sub=sub)
    href = _open(_rows(_page())[PORT])[0]                                # 이상한 경로 한 줄이 목록을 막지 않는다
    front = f"/show/{PORT}/"
    assert href in (front + sub, front) and relayproto.under_prefix(href, front)


@pytest.mark.parametrize("name", ["a.html", "한 장.html", "a?b#c%.html", "..html", '"<b>.html', "긴" * 80 + ".html", "a\\b.html"])
def test_file_share_url_is_accepted_or_absent(team, name):
    """파일은 그 이름으로만 열린다 — 포털이 못 받는 이름(300자 넘김, 역슬래시)이면 다른 경로로 바꾸지 않고 주소를 안 낸다."""
    url = showreg.share_url(_row("file", "/srv/" + name))
    if name.startswith("긴") or "\\" in name:
        assert url == ""
        return
    key, path, shown = _asked(url)
    share.check_target(key, path)
    assert urllib.parse.unquote(path) == name and share.clean_name(shown) == shown


@pytest.mark.parametrize("path", ["a/../../../issues", "..\\..\\issues", "%2e%2e/%2E%2e/issues", ".%2e/../issues?x=1", "a%5c..%5cb"])
def test_name_link_never_leaves_the_preview(team, path):
    """브라우저는 `..`·`%2e%2e`·`\\` 를 풀어 콘솔의 다른 화면으로 간다 — 그런 경로면 그 서버의 뿌리를 낸다(질의도 버린다)."""
    sub = showreg.url_sub("http://127.0.0.1:8104/" + path)
    _add(PORT, "port", "http://127.0.0.1:8104", sub=sub)
    assert _open(_rows(_page())[PORT])[0] == f"/show/{PORT}/"
    assert showreg.public_url(_row("port", "http://127.0.0.1:8104"), sub).endswith(f"/show/{PORT}/")


def test_share_limits_match_the_server():
    """콘솔은 서버 모듈을 싣지 않으므로 값을 따로 쥔다 — 어긋나면 여기서 선다."""
    assert showreg.SHARE_PATH_MAX == share.PATH_MAX and showreg.SHARE_NAME_MAX <= share.NAME_MAX


def test_remembered_path_is_used_only_when_no_path_is_given(team):
    row = _row("port", "http://127.0.0.1:8104", sub="a/b.html?x=1")
    base = config.console_url(config.OPS_SVC_BASE, f"/show/{PORT}/")
    assert showreg.public_url(row) == base + "a/b.html?x=1" and showreg.public_url(row, "c") == base + "c"
    assert showreg.public_url({k: v for k, v in row.items() if k != "sub"}) == base
    assert showreg.public_url(row, "") == base                           # 빈 글은 「뿌리」다 — 「안 줬다」가 아니다
    assert [_asked(showreg.share_url(row, *a))[1] for a in ((), ("",), ("c?x=1",))] == ["a/b.html", "", "c"]


# ── 폭 — 폰 390 과 데스크톱 1280 ─────────────────────────────────────────────

_LAYOUT_JS = r"""
import { chromium } from '__PW__';
const [url, shots] = process.argv.slice(2), out = {};
const b = await chromium.launch();
try {
  for (const [name, opt] of [['phone', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }],
                             ['desk', { viewport: { width: 1280, height: 800 } }]]) {
    const page = await (await b.newContext(opt)).newPage();
    await page.goto(url);
    out[name] = await page.evaluate(() => {
      const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.right), Math.round(r.height)]; };
      return { width: innerWidth, scroll: document.documentElement.scrollWidth,
               controls: [...document.querySelectorAll('.rows .shw-n, .rows .btn')].map(box) };
    });
    if (shots) await page.screenshot({ path: `${shots}/show-${name}.png` });
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_no_horizontal_overflow_and_touch_sized_controls(team, tmp_path):
    _three()
    _add("d" * 32, "folder", "/srv/x", title="끊을자리가없는이름" * 12 + "/" + "x" * 200, issue=20059)
    js = tmp_path / "layout.mjs"
    js.write_text(_LAYOUT_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as lc:
        r = subprocess.run(["node", str(js), lc.base + "/show", os.environ.get("SHOW_PAGE_SHOTS", "")],
                           capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)
    for name, want in (("phone", 390), ("desk", 1280)):
        got = out[name]
        assert got["width"] == want and got["scroll"] <= want, (name, got)
        assert len(got["controls"]) == 12                                # 줄 넷 × 이름·팀에 보여 주기·끄기
        assert all(0 <= left < right <= want for left, right, _h in got["controls"]), (name, got)
    assert all(h >= 44 for _l, _r, h in out["phone"]["controls"]), out["phone"]
