"""직접 주소의 문(이슈 #20757) — 격리 문서(코드 미리보기·리포트 시안·`/show/`)와 화면 미리보기 포트(8100).

격리 문서는 출처가 없어 딸린 파일에 쿠키가 안 실린다. 그래서 문서로 열면 표 주소로 옮기고, 딸린 파일은 쿠키 없이 표 주소로 온다. 미리보기 문서는
`allow-same-origin` 이라 제 출처가 남으니 `/p/` 아래 모든 요청에 쿠키가 실린다. 실패 글에 토큰·쿠키·표의 값이 찍히지 않게 값을 견주는 단언은 참·거짓으로 만든다."""
import contextlib
import http.client
import re
import sqlite3

import pytest

import codeview
import config
import console
import desk
import devdoor
import preview
import share_page
import showreg
import stageshell
import tracker
import ui
from test_door_gate import FILE_TOKEN, door, stand  # noqa: F401 — 픽스처

from helpers import PREVIEW_DOC as DOC, PREVIEW_PNG_BYTES as PNG, new_issue

OPEN = {"Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"}
IMG = {"Sec-Fetch-Dest": "image", "Sec-Fetch-Mode": "no-cors"}


def _db(fn):
    with contextlib.closing(tracker.connect()) as conn:
        return fn(conn)


def _open_by_ticket(door, path, asset, cookie):
    """`path` 를 문서로 열면 302 → 200, 같은 앞부분의 `asset` 은 쿠키 없이 표 주소로 200. 표 주소의 (앞부분, 페이지 응답)을 준다."""
    r = door.get(path, OPEN, cookie=cookie)
    ok = r.code == 302 and r.loc.startswith("/~") and r.loc.endswith(path)
    assert ok, r.code
    page = door.get(r.loc)
    assert page.code == 200
    assert "sandbox" in page.headers["Content-Security-Policy"] and "allow-same-origin" not in page.headers["Content-Security-Policy"]
    base = r.loc.rsplit("/", 1)[0] + "/"
    got = door.get(base + asset, IMG)
    assert got.code == 200 and got.body
    assert door.get(path.rsplit("/", 1)[0] + "/" + asset, IMG).code == 401     # 표도 쿠키도 없으면 닫혔다
    return r.loc.split("/")[1], page


def test_code_preview_opens_by_ticket(door, preview_snap):
    codeview.get_snap("edge", preview_snap.sha)
    cookie = door.register()
    ticket, _page = _open_by_ticket(door, f"/code/edge/main/preview/{DOC}/index.html", "cm/css/base.css", cookie)
    assert door.get(f"/{ticket}/issues").code == 404


def test_report_mock_opens_by_ticket(door, monkeypatch):
    cookie = door.register()
    iid = _db(lambda c: new_issue(c, "문 시험"))
    files = {"index.html": (b'<img src="a.svg">', "text/html; charset=utf-8"),
             "a.svg": (b'<svg xmlns="http://www.w3.org/2000/svg"/>', "image/svg+xml")}
    monkeypatch.setattr(console.issue_report, "read_asset", lambda _c, _i, _n, rel: files.get(rel))
    ticket, _page = _open_by_ticket(door, f"/issues/{iid}/report/1/a/index.html", "a.svg", cookie)
    assert door.get(f"/{ticket}/issues").code == 404


def test_show_csp_allows_the_ticket_address(door, tmp_path):
    cookie = door.register()
    d = tmp_path / "shown"
    d.mkdir()
    (d / "index.html").write_text('<img src="a.svg">', encoding="utf-8")
    (d / "a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    key = _db(lambda c: showreg.register(c, str(d), issue=None, title="", session="", now=tracker._now()))[0]["key"]
    r = door.get(f"/show/{key}/", OPEN, cookie=cookie)
    page = door.get(r.loc)
    ok = f"default-src http://127.0.0.1:{door.port}{r.loc} " in page.headers["Content-Security-Policy"]
    assert ok and page.code == 200
    assert door.get(r.loc + "a.svg", IMG).code == 200
    assert door.get("/" + r.loc.split("/")[1] + "/issues").code == 404


# ── 화면 미리보기 포트(8100) ──────────────────────────────────────────────────

def _host_path(sha):
    return f"/p/edge/{sha}/websquare/__preview_host__.html?w2xPath=%2Fsetting%2FauditLog.xml"


@pytest.fixture
def pv():
    """포트 0 으로 띄운 미리보기 서버에 묻는 함수."""
    srv = preview.serve_in_thread(port=0, host="127.0.0.1")

    def get(path, headers=None, cookie=""):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
        try:
            c.request("GET", path, headers={**(headers or {}), **({"Cookie": cookie} if cookie else {})})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    try:
        yield get
    finally:
        srv.shutdown()
        srv.server_close()


def _paths(sha):
    return [_host_path(sha), f"/p/edge/{sha}/cm/css/base.css", f"/p/edge/{sha}/cm/images/bg_code01.png",
            f"/p/edge/{sha}/websquare/_websquare_/config_runtime.js", f"/p/edge/{sha}/no-such.html",
            f"/%70/edge/{sha}/cm/css/base.css", f"http://127.0.0.1/p/edge/{sha}/cm/css/base.css", f"//p/edge/{sha}/cm/css/base.css"]


def test_preview_needs_a_registered_device(door, preview_snap, pv):
    sha = preview_snap.sha
    cookie = door.register()
    for path in _paths(sha):
        code, headers, body = pv(path)
        ok = sha.encode() not in body and PNG not in body and b"body{" not in body
        assert ok and code == 401, path
        assert headers["Content-Type"].startswith("text/plain") and headers["Cache-Control"] == "no-store"
        assert headers["X-Watchdog-Door"] == "1" and "Set-Cookie" not in headers
    assert pv(_paths(sha)[2], cookie=cookie)[2] == PNG
    assert pv(_paths(sha)[0], cookie=cookie)[0] == 200
    assert pv(_paths(sha)[4], cookie=cookie)[0] == 404
    assert pv(_paths(sha)[1], cookie=devdoor.cookie(devdoor.session_pass(FILE_TOKEN)).split(";")[0])[0] == 200
    assert pv(_paths(sha)[1], {"X-Watchdog-Token": FILE_TOKEN})[0] == 200
    assert pv(_paths(sha)[1], {"X-Watchdog-Token": door.page_token})[0] == 401       # 화면용 토큰은 통과가 아니다
    name = f"wd_dev_{config.CONSOLE_PORT}"
    for value in ("", "x", "wdd_" + "a" * 43, "wds_9999999999_" + "0" * 32):
        assert pv(_paths(sha)[1], cookie=f"{name}={value}")[0] == 401
    for dev in _db(devdoor.devices):                                                # 끊으면 다음 요청부터 막힌다
        _db(lambda c: devdoor.off(c, dev["id"]))
    assert pv(_paths(sha)[1], cookie=cookie)[0] == 401


def test_preview_root_and_other_paths_stay_404(door, preview_snap, pv):
    for path in ("/", "/favicon.ico", "/x", "/x/p/edge"):
        code, headers, _body = pv(path)
        assert code == 404 and "X-Watchdog-Door" not in headers, path


def test_preview_token_header_without_a_bound_source(door, preview_snap, pv, monkeypatch):
    """미리보기만 도는 프로세스는 콘솔의 토큰 원천을 묶지 않는다 — 파일을 읽어 잰다."""
    import auth
    monkeypatch.setattr(auth, "_token_source", None)
    path = _paths(preview_snap.sha)[1]
    assert pv(path, {"X-Watchdog-Token": FILE_TOKEN})[0] == 200
    assert pv(path, {"X-Watchdog-Token": "wrong"})[0] == 401
    assert pv(path, cookie=devdoor.cookie(devdoor.session_pass(FILE_TOKEN)).split(";")[0])[0] == 200


def test_preview_503_when_it_cannot_ask(door, preview_snap, pv, monkeypatch):
    path = _paths(preview_snap.sha)[1]
    cookie = door.register()

    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as m:
        m.setattr(devdoor, "who", locked)
        assert pv(path, cookie=cookie)[0] == 503
    with monkeypatch.context() as m:
        def unknown():
            raise devdoor.DoorUnknown("x")
        m.setattr(devdoor, "active", unknown)
        code, headers, _body = pv(path, cookie=cookie)
        assert code == 503 and headers["Cache-Control"] == "no-store"
        assert pv(path, {"X-Watchdog-Token": FILE_TOKEN})[0] == 200        # 명령은 DB 가 잠겨도 지난다


@pytest.mark.parametrize("how", ["off", "cannot_stand"])
def test_preview_is_unchanged_without_a_door(stand, preview_snap, pv, monkeypatch, how):
    if how == "cannot_stand":
        _db(lambda c: tracker.setting_set(c, devdoor.SETTING, "1"))
        monkeypatch.delenv("WATCHDOG_DOOR")
        devdoor.reset_for_tests()
    for path in _paths(preview_snap.sha):
        with_junk = pv(path, {"X-Watchdog-Token": "junk"}, cookie="a=b")
        plain = pv(path)
        strip = lambda h: {k: v for k, v in h.items() if k != "Date"}           # noqa: E731
        assert (plain[0], strip(plain[1]), plain[2]) == (with_junk[0], strip(with_junk[1]), with_junk[2])
        assert plain[0] in (200, 404) and "X-Watchdog-Door" not in plain[1], path


# ── manifest 를 자격과 함께 가져온다 ───────────────────────────────────────────

CRED = 'crossorigin="use-credentials"'


def _manifest_tags(html):
    return re.findall(r'<link rel="manifest"[^>]*>', html)


def test_manifest_links_carry_credentials_only_where_the_door_can_stand(monkeypatch):
    """네 자리(화면, 한 창 셸, 폰 단계 껍데기, 공유 문서) 모두 — 문이 설 수 있으면 직접 주소에서도 쿠키를 실어 가져온다."""
    def links():
        docs = (ui.page("x", "<p>b</p>"), desk.render_shell("/issues", stamp=("b", 1), keep=False),
                stageshell.render_shell("/issues", stamp=("b", 1)), share_page.render_page("t"))
        return [_manifest_tags(d) for d in docs]

    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    on = links()
    assert all(len(t) == 1 and CRED in t[0] for t in on), on
    monkeypatch.delenv("WATCHDOG_DOOR")
    off = links()
    assert all(len(t) == 1 and CRED not in t[0] for t in off), off


def test_no_ticket_without_the_token_file(door, preview_snap):
    """토큰 파일을 잃으면 표를 못 만든다 — 없는 주소로 보내지 않는다."""
    cookie = door.register()
    path = f"/code/edge/main/preview/{DOC}/index.html"
    assert door.get(path, OPEN, cookie=cookie).code == 302
    door.token_path.unlink()
    r = door.get(path, OPEN, cookie=cookie)
    assert r.code == 503 and not r.loc


@pytest.mark.parametrize("known", [True, False])
def test_a_console_behind_its_door_is_still_a_console(door, monkeypatch, known):
    """문이 켜진 관제소를 `/show/` 에 등록하면 문을 끄는 순간 그 화면이 손님에게 샌다."""
    if not known:
        monkeypatch.setattr(devdoor, "active", lambda: (_ for _ in ()).throw(devdoor.DoorUnknown()))
    r = door.get(showreg.PROBE_PATH)
    assert r.code == (401 if known else 503) and showreg.CONSOLE_MARKER not in r.body
    assert showreg.probe_is_console(door.live.base) is True
