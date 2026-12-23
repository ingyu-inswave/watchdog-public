"""포털 「모바일 앱」 `/app` 과 받는 링크 화면 `/app/l/<열쇠>`(이슈 #20594 판 5) — 상태마다 서는 것과 안 서는 것, 한 번만 보이는 열쇠, CSRF,
이스케이프, 끈 사람, 링크 화면이 아무것도 새지 않는 것.

글은 시안 `specs/2026-12-23-mobile-app-p5-20594-mockups/decisions.md` 3절 그대로다. 시각은 서버가 적은 값에서 읽는다(절대 날짜를 박지 않는다).
서버는 루프백 빈 포트이고, 앱 폴더는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 옆이다."""
import hashlib
import html as htmllib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse

import pytest

import qr
import sitecfg

from server import app, app_portal, appfile, applink_srv, db, install_portal, people_srv, portal, webauth

OPS = "https://team.example/watchdog"
EVIL = '<b>"\'&'                              # 이름과 바뀐 것에 든 위험한 글자
ANDROID = "Mozilla/5.0 (Linux; Android 16; SM-S931N) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 Version/19.0 Mobile Safari/604.1"
MORE = "처음 까는 폰이거나 설치가 막힐 때"
OFF_SAID = "링크를 껐다. 그 주소로는 더 못 받는다."
OFF_BAD = "끌 수 있는 내 링크가 아니다. 이미 껐거나 기한이 지났다."
TEN = "살아 있는 링크가 10개라 더 만들 수 없다. 안 쓰는 것을 하나 끈다."


def put(code=6, size=43_345_049 // 1000, note="바뀐 것 한 줄"):
    data = (appfile.MAGIC + bytes([code]) * 72) * (size // 76 + 1)
    data = data[:size]
    appfile.put(io.BytesIO(data), f"0.4.{code}", code, hashlib.sha256(data).hexdigest(), note)
    return data


class Client:
    def __init__(self, port, cookie="", csrf=""):
        self.port, self.cookie, self.csrf = port, cookie, csrf

    def req(self, method, path, form=None, *, csrf=True, ua=ANDROID):
        h = {"User-Agent": ua}
        if self.cookie:
            h["Cookie"] = self.cookie
        body = None
        if form is not None:
            f = dict(form)
            if csrf and self.csrf:
                f.setdefault("token", self.csrf)
            body = urllib.parse.urlencode(f).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, r.headers, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, form, **kw):
        return self.req("POST", path, form, **kw)


class Running:
    def __init__(self):
        self.conn = db.connect()
        db.init(self.conn)
        self.alice = people_srv.add(self.conn, "alice", name="Alice", admin=True)["id"]
        self.bob = people_srv.add(self.conn, "bob")["id"]
        self.srv = app.make_server("127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def login(self, uid):
        with db.tx(self.conn):
            cookie, csrf = webauth.login_start(self.conn, uid, ip="127.0.0.1", ua="t")
        return Client(self.port, f"{webauth.COOKIE}={cookie}", csrf)

    def anon(self):
        return Client(self.port)

    def links(self, uid=None):
        return applink_srv.live_links(self.conn, uid or self.alice)

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


@pytest.fixture
def run(monkeypatch):
    """공개 주소가 적힌 서버. 올린 앱은 없다."""
    monkeypatch.setenv("WATCHDOG_OPS", OPS)
    sitecfg.reset_for_tests()
    r = Running()
    yield r
    r.close()


def text_of(html):
    """화면의 글만 — 꼬리표를 걷고 공백을 한 칸으로."""
    body = re.sub(r"<(script|style)>.*?</\1>", "", html, flags=re.S)
    return " ".join(htmllib.unescape(re.sub(r"<[^>]*>", "", body)).split())


def opened(html):
    return bool(re.search(r'<details class="more" open><summary>' + MORE, html))


def fills(html, phone):
    """채운 단추의 글 — 폰이면 `ph` 만, 데스크톱이면 `dk`·`noph` 만 보이는 것을 셈한다(CSS 규칙과 같은 갈래)."""
    out = []
    for m in re.finditer(r'<(?:a|button)[^>]*class="?([^">]*\bprimary\b[^">]*)"?[^>]*>([^<]*)<', html):
        cls = m[1].split()
        in_ph = 'class="acts ph"' in html[html.rfind("<div", 0, m.start()):m.start()]
        if (("ph" in cls or in_ph) and not phone) or ("noph" in cls and phone):
            continue
        out.append(m[2])
    return out


def day(stamp):
    return f"{stamp[5:10]} {stamp[11:16]}"


# ── 받기 카드 ─────────────────────────────────────────────────────────

def test_normal_screen_for_a_member(run):
    data = put(6, size=1_600_000)
    code, h, html = run.login(run.bob).get("/app")
    t, info = text_of(html), appfile.current()
    assert code == 200 and h["Cache-Control"] == "no-store" and "<title>모바일 앱 · 팀</title>" in html
    for want in ("폰에서 관제소를 열고, 알림을 받고, 통화 녹음을 보내는 앱이다.", "버전 0.4.6",
                 f"{day(info['at'])} 에 올림 · 2MB · 안드로이드용", "바뀐 것: 바뀐 것 한 줄", "까는 차례",
                 "파일이 해로울 수 있다고 물으면 그대로 받는다. 스토어 밖에서 받는 앱에는 늘 묻는다.",
                 "다 받았다는 알림을 눌러 연다. 놓쳤으면 「내 파일」의 다운로드에 watchdog-0.4.6-6.apk 로 있다.",
                 "「업데이트」를 누른다. 처음이면 「설치」다. 이어 둔 관제소와 설정은 그대로 남는다.",
                 "처음 한 번만 묻는다. 「설정」을 눌러 이 브라우저를 허용하고 뒤로 간다.",
                 "다 깔면 다시 켠다. 다음 업데이트를 또 막으면 같은 차례로 한다.",
                 "앱을 열고 「GitHub 로 로그인」을 누른다. 내 관제소가 열린다. 이미 이어 둔 폰이면 할 일이 없다.",
                 "폰 카메라로 이 그림을 비춘다.", "폰 브라우저에서 이 화면이 열리면 로그인하고 「앱 받기」를 누른다.",
                 "이 기기에 앱 파일을 내려받는다.",
                 "팀 서버에 로그인하지 않는 사람에게 건넨다. 링크를 아는 사람은 7일 동안 앱을 받을 수 있다. 관제소와 포털은 열리지 않는다.",
                 "누구에게 — 안 적어도 된다", "받는 링크 만들기"):
        assert want in t, want
    assert "이 폰의 앱은" not in t and "메신저" not in t and 'class="links"' not in html
    assert opened(html)                                                     # 처음 온 사람이다
    assert re.findall(r'<a class="btn[^"]*" href="/app/get">([^<]*)</a>', html) == ["앱 받기", "파일로 받기"]
    assert qr.svg(f"{OPS}/app") in html
    assert (fills(html, True), fills(html, False)) == (["앱 받기"], [])
    assert len(data) == 1_600_000


def test_menu_sits_after_install_and_is_open_to_everyone(run):
    names = [p for p, _n, _d in portal.SCREENS]
    assert names.index("/app") == names.index("/install") + 1 and "/app" in portal.OPEN_SCREENS
    html = run.login(run.bob).get("/?admin=1")[2]
    assert "안드로이드 폰에 까는 관제소 앱 — 받기, 까는 차례, 받는 링크" in html
    assert re.search(r'>관제소 설치</a><a href="/app">모바일 앱</a>', html)


def test_no_note_no_line(run):
    put(note="")
    assert "바뀐 것" not in text_of(run.login(run.bob).get("/app")[2])


@pytest.mark.parametrize("v,line,closed", [
    ("0.4.0", True, True), ("0.4.6", False, True),                          # 지금 버전이면 견줄 말이 없다. 그래도 업데이트하러 온 사람이다
    ("", False, False), ("0.4.0<script>", False, False), ("abc", False, False), ("0.4.0%0A", False, False),
    ("9" * 60 + ".1", False, False)])
def test_version_in_the_address(run, v, line, closed):
    put(6)
    html = run.login(run.bob).get(f"/app?v={v}")[2]
    assert ("이 폰의 앱은 0.4.0 다." in text_of(html)) is line and opened(html) is not closed
    assert "<script>0" not in html and "9" * 60 not in html


def test_login_keeps_the_version(run):
    code, h, _ = run.anon().get("/app?v=0.4.0")
    assert (code, h["Location"]) == (302, "/login?next=%2Fapp%3Fv%3D0.4.0")


def test_note_is_escaped(run):
    put(note=EVIL)
    html = run.login(run.bob).get("/app")[2]
    assert "바뀐 것: &lt;b&gt;&quot;&#x27;&amp;" in html and "바뀐 것: <b>" not in html


# ── 앱이 없다 ─────────────────────────────────────────────────────────

def test_no_app_admin(run):
    html = run.login(run.alice).get("/app")[2]
    t = text_of(html)
    assert "관리자 차례아직 올린 앱이 없다" in t
    assert "앱 저장소가 있는 PC 에서 이 명령을 친다. 올리면 이 자리에 「앱 받기」가 선다." in t
    assert '<code>tools/release.sh &lt;앱 파일&gt; --note &quot;바뀐 것 한 줄&quot;</code>' in html
    assert fills(html, True) == fills(html, False) == ["복사"]
    assert "/app/get" not in html and "받는 링크" not in t and "까는 차례" not in t


def test_no_app_member(run):
    html = run.login(run.bob).get("/app")[2]
    t = text_of(html)
    assert "관리자(alice)가 올리면 이 자리에 「앱 받기」가 선다." in t and "release.sh" not in t and "<button" not in html.split("<main>")[1]


def test_no_app_and_no_admin_name(run, monkeypatch):
    monkeypatch.setattr(people_srv, "admin_logins", lambda conn: [])
    monkeypatch.setattr(people_srv, "can_admin", lambda conn, uid: False)
    assert "앱이 올라오면 이 자리에 「앱 받기」가 선다." in text_of(run.login(run.bob).get("/app")[2])


def test_no_app_keeps_the_list_without_the_form(run):
    applink_srv.create(run.conn, run.alice, "김 대리")
    html = run.login(run.alice).get("/app")[2]
    assert "김 대리" in html and "받는 링크 만들기" not in html and 'action="/app/link/off#link"' in html


# ── 링크 만들기 ───────────────────────────────────────────────────────

def test_new_link_is_shown_once(run):
    put(6)
    me = run.login(run.bob)
    code, h, html = me.post("/app/link", {"label": " 김  대리 "})
    (row,) = run.links(run.bob)
    key = re.search(r"wdl_[A-Za-z0-9_-]{32}", html)[0]
    assert code == 200 and h["Cache-Control"] == "no-store" and applink_srv.lookup(run.conn, key)["id"] == row["id"]
    t = text_of(html)
    assert "「김 대리」에게 건넬 링크" in t and f"{OPS}/app/l/{key}" in t
    assert f"이 화면에서만 보인다. 잃으면 새로 만든다 · {day(row['expires'])} 까지(7일)" in t
    assert html.count(key) == 1                                             # 주소 한 자리뿐 — 스크립트나 다른 칸에 안 든다
    assert html.index("건넬 링크") < html.index("버전 ") and not opened(html)
    assert (fills(html, True), fills(html, False)) == (["보내기"], ["복사"])
    assert 'history.replaceState(null, "", "/app")' in html
    for path in ("/app", "/app?off=1", "/", "/token"):
        again = me.get(path)[2]
        assert key not in again and "건넬 링크" not in again, path
    assert run.conn.execute("SELECT COUNT(*) FROM app_link WHERE hash=?", (key,)).fetchone()[0] == 0


def test_new_link_without_a_name(run):
    put(6)
    html = run.login(run.bob).post("/app/link", {"label": ""})[2]
    assert "<h2>건넬 링크</h2>" in html and "누구에게 줬는지 안 적음" in html and 'aria-label="안 적음 링크 끄기"' in html


def test_label_is_escaped_everywhere(run):
    put(6)
    html = run.login(run.bob).post("/app/link", {"label": EVIL})[2]
    safe = "&lt;b&gt;&quot;&#x27;&amp;"
    assert f"「{safe}」에게 건넬 링크" in html and f"<b>{safe}</b>" in html and f'aria-label="{safe} 링크 끄기"' in html
    assert EVIL not in html


def test_long_name_is_said_under_the_field(run):
    put(6)
    code, _, html = run.login(run.bob).post("/app/link", {"label": "가" * 41})
    assert code == 400 and run.links(run.bob) == []
    m = re.search(r'<span class="fielderr" id="([^"]+)">이름은 40자까지다\.</span>', html)
    assert m and f'aria-invalid="true" aria-describedby="{m[1]}"' in html and '<div class="card err">' not in html
    assert 'history.replaceState(null, "", "/app")' in html                 # 새로고침이 다시 보내지 않게


def test_ten_links(run):
    put(6)
    for i in range(10):
        applink_srv.create(run.conn, run.bob, f"사람 {i}")
    me = run.login(run.bob)
    html = me.get("/app")[2]
    assert TEN in text_of(html) and "받는 링크 만들기" not in html and html.count("링크 끄기") == 10
    code, _, html = me.post("/app/link", {"label": "x"})
    assert code == 409 and TEN in text_of(html) and "wdl_" not in html and len(run.links(run.bob)) == 10
    code, _, html = me.post("/app/link", {"label": "가" * 41})              # 둘 다 틀리면 칸이 없으니 열 개를 말한다
    assert code == 409 and TEN in text_of(html)
    assert run.login(run.alice).post("/app/link", {"label": "x"})[0] == 200         # 남의 열 개는 상관없다


def test_no_public_address(run, monkeypatch):
    put(6)
    monkeypatch.delenv("WATCHDOG_OPS")
    me = run.login(run.bob)
    html = me.get("/app")[2]
    t = text_of(html)
    assert "팀 서버에 공개 주소가 적혀 있지 않아 링크를 만들 수 없다. 관리자(alice)에게 알린다." in t
    assert "폰 브라우저로 이 화면을 연다." in t and "로그인하고 「앱 받기」를 누른다." in t and "<svg" not in html
    assert "받는 링크 만들기" not in html and "127.0.0.1" not in t
    assert me.post("/app/link", {"label": "x"})[0] == 409 and run.links(run.bob) == []


def test_address_too_long_for_a_picture_still_opens(run, monkeypatch):
    put(6)
    monkeypatch.setenv("WATCHDOG_OPS", "https://team.example/" + "a" * 220)
    code, _, html = run.login(run.bob).get("/app")
    assert code == 200 and "<svg" not in html and "폰 브라우저로 이 화면을 연다." in html


# ── 목록과 끄기 ───────────────────────────────────────────────────────

def test_list_lines(run):
    put(6)
    a, b, c = (applink_srv.create(run.conn, run.bob, n)[0] for n in ("하나", "둘", ""))
    applink_srv.create(run.conn, run.alice, "남의 것")
    applink_srv.used(run.conn, b)
    for _ in range(3):
        applink_srv.used(run.conn, c)
    html = run.login(run.bob).get("/app")[2]
    t, rows = text_of(html), {r["id"]: r for r in run.links(run.bob)}
    assert f"하나아직 안 받음 · {day(rows[a]['expires'])} 까지" in t
    assert f"둘{day(rows[b]['last_at'])} 에 받음 · {day(rows[b]['expires'])} 까지" in t
    assert f"누구에게 줬는지 안 적음{day(rows[c]['last_at'])} 에 받음 · 3번 · {day(rows[c]['expires'])} 까지" in t
    assert t.index("누구에게 줬는지") < t.index("둘") < t.index("하나") and "남의 것" not in t      # 새것부터, 내 것만
    assert not opened(html)


def test_off(run):
    put(6)
    lid, key = applink_srv.create(run.conn, run.bob, "하나")
    me = run.login(run.bob)
    code, h, _ = me.post("/app/link/off", {"id": str(lid)})
    assert (code, h["Location"]) == (303, "/app?off=1#link") and applink_srv.lookup(run.conn, key) is None
    html = me.get("/app?off=1")[2]
    assert f'<p role="status"><b>{OFF_SAID}</b></p>' in html and 'id="link"' in html and not opened(html)
    assert OFF_SAID not in me.get("/app")[2]


@pytest.mark.parametrize("bad", ["", "x", "-1", "٣", "9" * 30, "other", "dead"])
def test_off_of_what_is_not_mine(run, bad):
    put(6)
    other, _k = applink_srv.create(run.conn, run.alice, "남의 것")
    dead, _k = applink_srv.create(run.conn, run.bob, "")
    applink_srv.off(run.conn, run.bob, dead)
    code, _, html = run.login(run.bob).post("/app/link/off", {"id": {"other": str(other), "dead": str(dead)}.get(bad, bad)})
    assert code == 404 and OFF_BAD in html and html.index(OFF_BAD) < html.index("<h2>받는 링크</h2>") and len(run.links()) == 1
    assert html.count('id="link"') == 1 and html.index('id="link"') < html.index(OFF_BAD)      # `#link` 로 왔을 때 까닭부터 보인다


# ── 문지기 ────────────────────────────────────────────────────────────

def test_csrf_and_strangers(run):
    put(6)
    lid, _key = applink_srv.create(run.conn, run.bob, "하나")
    me = run.login(run.bob)
    for path, form in (("/app/link", {"label": "x"}), ("/app/link/off", {"id": str(lid)})):
        assert me.post(path, form, csrf=False)[0] == 403
        assert me.post(path, {**form, "token": "wrong"})[0] == 403
        assert run.anon().post(path, {**form, "token": me.csrf})[0] == 403
    assert len(run.links(run.bob)) == 1


def test_disabled_person(run):
    put(6)
    lid, key = applink_srv.create(run.conn, run.bob, "하나")
    me = run.login(run.bob)
    people_srv.set_disabled(run.conn, run.bob, True)
    assert me.get("/app")[0] == 302 and me.post("/app/link", {"label": "x"})[0] == 403
    assert me.post("/app/link/off", {"id": str(lid)})[0] == 403 and run.anon().get(f"/app/l/{key}")[0] == 404


# ── 아이폰 ────────────────────────────────────────────────────────────

def test_iphone(run):
    put(6)
    me = run.login(run.bob)
    html = me.get("/app", ua=IPHONE)[2]
    t = text_of(html)
    assert "아이폰용 앱은 없다" in t and "앱은 안드로이드 폰에만 깔린다. 아이폰에서는 브라우저로 내 관제소를 연다." in t
    assert '<a class="btn get primary" href="/">내 관제소 열기</a>' in html and "/app/get" not in html and "받는 링크 만들기" in html
    html = me.post("/app/link", {"label": ""}, ua=IPHONE)[2]
    assert fills(html, True) == ["보내기"]                                    # 막 만들었으면 채운 단추는 그 카드로 간다


# ── 받는 링크 화면 ────────────────────────────────────────────────────

def _bare(html):
    """머리에 팀 이름표뿐이고 링크·메뉴·로그인·폼이 없다."""
    head = re.search(r"<header>(.*?)</header>", html, re.S)[1]
    assert head == '<span class="brand">팀 관제소</span>', head
    assert "<form" not in html and "<nav" not in html and "/login" not in html and "<script" not in html


def test_link_page(run):
    put(6)
    lid, key = applink_srv.create(run.conn, run.bob, "비밀 이름")
    row = run.links(run.bob)[0]
    code, h, html = run.anon().get(f"/app/l/{key}")
    t = text_of(html)
    assert (code, h["Cache-Control"], h["Referrer-Policy"], h["X-Frame-Options"]) == (200, "no-store", "no-referrer", "DENY")
    assert h["Content-Type"].startswith("text/html")
    _bare(html)
    for want in ("관제소 앱 받기", "폰에서 관제소를 열고, 알림을 받고, 통화 녹음을 보내는 앱이다.", "버전 0.4.6", "안드로이드용", "바뀐 것: 바뀐 것 한 줄",
                 "폰 브라우저에서 이 화면이 열리면 「앱 받기」를 누른다.", "「앱 받기」를 눌러도 아무 일이 없다",
                 "메신저 안에서 열린 화면이면 메신저의 메뉴에서 「다른 브라우저로 열기」를 고른다.",
                 "앱을 열고 「PC 의 QR 찍기」를 누른다. QR 은 PC 에서 연 관제소의 설정, 「폰 앱」 카드에 있다. 이미 이어 둔 폰이면 할 일이 없다.",
                 f"이 링크는 {day(row['expires'])} 까지 열리고, 늘 지금 주는 버전을 받는다."):
        assert want in t, want
    assert opened(html) and qr.svg(f"{OPS}/app/l/{key}") in html
    assert re.findall(r'href="([^"]*)"', html) == [f"/app/l/{key}/get"] * 2 and " download" not in html
    seen = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    for leak in ("bob", "alice", "비밀 이름", "받는 링크", "GitHub", "로그인하고"):
        assert leak not in seen, leak
    # 로그인한 브라우저로 열어도 같은 화면이다 — 이 주소는 남과 함께 보는 자리다
    assert run.login(run.alice).get(f"/app/l/{key}")[2] == html


def test_link_page_without_an_app(run):
    _lid, key = applink_srv.create(run.conn, run.bob, "")
    for tail, want in (("", 200), ("/get", 404)):
        code, h, html = run.anon().get(f"/app/l/{key}{tail}")
        assert code == want and h["Referrer-Policy"] == "no-referrer"
        _bare(html)
        t = text_of(html)
        assert "준비 중지금은 받을 앱이 없다" in t
        assert "링크는 살아 있다. 앱이 올라오면 이 화면에서 받는다. 앱을 준 사람에게 알린다." in t and "/get" not in html


def test_link_page_on_an_iphone(run):
    put(6)
    _lid, key = applink_srv.create(run.conn, run.bob, "")
    html = run.anon().get(f"/app/l/{key}", ua=IPHONE)[2]
    _bare(html)
    assert "앱은 안드로이드 폰에만 깔린다. 안드로이드 폰에서 이 링크를 연다." in html and "<a " not in html


def test_link_page_without_a_public_address(run, monkeypatch):
    put(6)
    _lid, key = applink_srv.create(run.conn, run.bob, "")
    monkeypatch.delenv("WATCHDOG_OPS")
    html = run.anon().get(f"/app/l/{key}")[2]
    assert "<svg" not in html and "폰 브라우저로 이 화면을 연다." in html and "로그인" not in html


@pytest.mark.parametrize("path", ["/app/l/wdl_" + "x" * 32, "/app/l/wdl_" + "x" * 32 + "/get", "/app/l/<script>", "/app/l/"])
def test_dead_link_page(run, path):
    put(6)
    code, h, html = run.anon().get(urllib.parse.quote(path))
    assert (code, h["Cache-Control"], h["Referrer-Policy"]) == (404, "no-store", "no-referrer")
    _bare(html)
    t = text_of(html)
    assert "이 링크는 더 열리지 않는다" in t and "만든 지 7일이 지났거나, 준 사람이 껐다." in t
    assert "앱을 준 사람에게 새 링크를 부탁한다. 이미 깐 앱은 그대로 쓸 수 있다." in t and "wdl_" not in html and "<a " not in html


def test_get_without_an_app_goes_to_the_screen(run):
    code, h, _ = run.login(run.bob).get("/app/get")
    assert (code, h["Location"]) == (302, "/app")


# ── 스크립트 ──────────────────────────────────────────────────────────

def test_copy_becomes_the_filled_button_without_a_share_sheet():
    """폰에 공유 창이 없으면 「보내기」를 숨기고 「복사」가 채운 단추가 된다 — `noph` 가 남으면 폰에서 도로 흐려진다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    js = """
const cl = s => { const v = new Set(s.split(' ')); return {contains: c => v.has(c), add: c => v.add(c), remove: c => v.delete(c), all: () => [...v].sort()}; };
const copy = {classList: cl('primary noph')}, share = {style: {}, classList: cl('primary ph'), nextElementSibling: copy};
globalThis.matchMedia = () => ({matches: true});
globalThis.document = {querySelectorAll: q => q === '[data-share]' ? [share] : [], addEventListener(){}};
Object.defineProperty(globalThis, 'navigator', {value: NAV, configurable: true});
""" + install_portal.COMMON_JS + "\nconsole.log(JSON.stringify([share.style.display || '', copy.classList.all()]));"
    for nav, want in (("{}", ["none", ["primary"]]), ("{share(){}}", ["", ["noph", "primary"]])):
        p = subprocess.run([node, "-"], input=js.replace("NAV", nav), capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        assert json.loads(p.stdout) == want


def test_no_state_leaks_into_other_inst_screens():
    """`/app` 이 더한 CSS 가 `/install` 의 꼴을 안 바꾼다 — 두 화면이 함께 쓰는 이름(`tennote`)은 `data-s="app"` 안에서만 굵다."""
    css = portal._CSS
    assert '.inst[data-s="app"] .tennote{font-weight:600}' in css and "\n.inst .tennote{" not in css
    assert app_portal.SCREEN == "/app" and os.path.basename(app_portal.__file__) == "app_portal.py"
