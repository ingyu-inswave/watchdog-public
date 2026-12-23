"""포털 `/install` 화면과 `/token` 안내(이슈 #20572 Task 2) — 상태 열다섯의 서는 것·안 서는 것, 채운 단추 수, 이스케이프, 복사되는 글이
`bash -n` 을 지나는지, 팀원에게 열림, CSRF, 이름 오류 둘, 409 둘, 평문 코드가 다음 GET 에 없음, `/install/state` 의 두 조각과 401.

시각은 서버가 실제로 적은 값에서 시계를 당겨 잰다(절대 날짜를 픽스처에 박지 않는다). DB 는 루트 conftest 가 시험마다 돌린 임시
`tracker.DB_PATH` 이고, 서버는 루프백 빈 포트에 뜬다."""
import datetime as dt
import html as htmllib
import http.client
import json
import re
import shlex
import shutil
import subprocess
import threading
import urllib.parse
from html.parser import HTMLParser

import pytest

import release
import sitecfg

from server import app, conntoken, db, install_srv, people_srv, portal, webauth

STAMP = "%Y-%m-%dT%H:%M:%S"
OPS = "https://team.example/watchdog"
REPO = "https://github.com/acme/watchdog-public.git"
EVIL = '<b>"\''                               # 이름에 든 위험한 글자
MSG_EMPTY = "이름이 비었다. 명령을 쓸 PC 의 이름을 적는다."
MSG_LONG = "이름은 40자까지다."


class Client:
    def __init__(self, port, cookie="", csrf=""):
        self.port, self.cookie, self.csrf = port, cookie, csrf

    def req(self, method, path, form=None, *, csrf=True):
        h = {"Cookie": self.cookie} if self.cookie else {}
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
            return r.status, r, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path):
        return self.req("GET", path)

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

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


@pytest.fixture
def run(monkeypatch, tmp_path):
    """서버가 발행본(r95)으로 돌고, 공개 주소와 공개 저장소 주소가 적혀 있다."""
    monkeypatch.setattr(release, "number", lambda *a, **k: 95)
    monkeypatch.setenv("WATCHDOG_OPS", OPS)
    site = tmp_path / "server-site.toml"
    site.write_text(f'[server]\npublic_repo = "{REPO}"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    r = Running()
    yield r
    r.close()


# ── 상태를 세우는 손 ──────────────────────────────────────────────────

def _ago(minutes=0, hours=0):
    return (dt.datetime.now() - dt.timedelta(minutes=minutes, hours=hours)).strftime(STAMP)


def _make(run, uid=None, label="타워"):
    return install_srv.create(run.conn, uid or run.alice, label)


def _redeem(run, code):
    return install_srv.redeem(run.conn, code)


def _token_of(run, uid=None):
    return run.conn.execute("SELECT token_id FROM install_code WHERE user_id=? ORDER BY rowid DESC LIMIT 1",
                            (uid or run.alice,)).fetchone()[0]


def _ten(run, uid=None, n=10):
    uid = uid or run.alice
    have = run.conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (uid,)).fetchone()[0]
    for i in range(have, n):
        conntoken.issue(run.conn, uid, f"PC{i}")


def _set(run, sql, *args):
    with db.tx(run.conn):
        run.conn.execute(sql, args)


def setup_state(run, st, label="타워"):
    """`st` 가 서는 DB 로 만들고 코드가 있으면 평문 코드를 돌려준다. `norelease` 는 DB 가 아니라 서버 설정이라 부르는 쪽이 맡는다."""
    if st in ("first", "norelease"):
        return None
    if st == "full":
        _ten(run)
        return None
    code = _make(run, label=label)
    if st in ("live", "livefull"):
        if st == "livefull":
            _ten(run)
        return code
    if st == "expired":
        _set(run, "UPDATE install_code SET created=?", _ago(minutes=31))
        return code
    _redeem(run, code)
    if st == "installing":
        return code
    if st == "pending":
        _set(run, "UPDATE install_code SET used_at=?", _ago(minutes=15))
        return code
    install_srv.mark_joined(run.conn, _token_of(run))
    if st == "joinedleft":                  # 앞에서 멈춘 설치가 같은 이름표의 안 이어진 토큰을 남겼다
        _set(run, "UPDATE install_code SET created=?, used_at=?", _ago(minutes=50), _ago(minutes=45))
        conn_id = _token_of(run)
        _set(run, "UPDATE install_code SET joined_at='' WHERE token_id=?", conn_id)
        again = _make(run, label=label)
        _redeem(run, again)
        install_srv.mark_joined(run.conn, _token_of(run))
    return code


ALL = ("first", "full", "norelease", "live", "livefull", "installing", "pending", "joined", "joinedleft", "expired")


def stand(run, monkeypatch, st, label="타워"):
    """`st` 가 서도록 DB 와 서버 설정을 맞춘다."""
    if st == "norelease":
        monkeypatch.setattr(release, "number", lambda *a, **k: 0)
    return setup_state(run, st, label)


# ── HTML 읽기 ─────────────────────────────────────────────────────────

VOID = {"input", "br", "wbr", "hr", "img", "meta", "link"}


class Primaries(HTMLParser):
    """채운 단추(`class` 에 primary) 수 — 데스크톱 줄은 `.ph`(자기·조상)를 빼고, 폰 줄은 `.dk`(자기·조상)와 `.noph` 를 뺀다."""

    def __init__(self):
        super().__init__()
        self.stack, self.desk, self.phone = [], 0, 0

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if tag in ("button", "a") and "primary" in cls:
            ph = "ph" in cls or any("ph" in c for c in self.stack)
            dk = "dk" in cls or any("dk" in c for c in self.stack)
            self.desk += not ph
            self.phone += not (dk or "noph" in cls)
        if tag not in VOID:
            self.stack.append(cls)

    def handle_endtag(self, tag):
        if tag not in VOID and self.stack:
            self.stack.pop()


def primaries(text):
    p = Primaries()
    p.feed(text.split("<main", 1)[1])
    return p.desk, p.phone


def commands(text):
    """`.cmd` 상자들이 복사되는 글 — 상자마다 `<code>` 의 글을 줄바꿈으로 이은 것(common.js 의 textOf 와 같다)."""
    out = []
    for box in re.findall(r'<div class="cmd[^"]*" id="[^"]*"[^>]*>(.*?)</div>', text, re.S):
        codes = re.findall(r"<code>(.*?)</code>", box, re.S)
        raw = "\n".join(codes) if codes else box
        out.append(htmllib.unescape(re.sub(r"<[^>]+>", "", raw)))
    return out


def bash_ok(src):
    assert shutil.which("bash")
    r = subprocess.run(["bash", "-n"], input=src, text=True, capture_output=True)
    assert r.returncode == 0, (src, r.stderr)


def inner(text):
    """`<main>` 안쪽 — 머리의 `<style>` 이 든 클래스 이름(`fielderr`·`card err`)과 섞이지 않게."""
    return text.split("<main", 1)[1]


def head_of(text):
    m = re.search(r'<div[^>]*data-head data-h="([^"]*)"', text)
    return htmllib.unescape(m.group(1)) if m else None


# ── 메뉴와 열림 ───────────────────────────────────────────────────────

def test_install_is_an_open_screen_before_app_and_token():
    names = [p for p, _n, _d in portal.SCREENS]
    assert names.index("/install") == names.index("/token") - 2 and "/install" in portal.OPEN_SCREENS


def test_member_and_admin_see_the_menu_in_order_and_the_current_one_is_marked(run):
    for who in (run.alice, run.bob):
        code, _r, text = run.login(who).get("/install")
        assert code == 200
        nav = re.search(r"<nav>(.*?)</nav>", text, re.S).group(1)
        hrefs = re.findall(r'<a href="([^"]+)"', nav)
        assert hrefs[-5:] == ["/asks", "/install", "/app", "/token", "/share"] or hrefs[-4:-1] == ["/install", "/app", "/token"]
        assert hrefs.index("/install") == hrefs.index("/token") - 2
        assert nav.count("aria-current") == 1
        assert '<a href="/install" class=on aria-current="page">관제소 설치</a>' in nav


def test_member_can_open_and_make_a_command(run):
    run.login(run.alice)                                   # 관리자가 있어 bob 은 팀원이다
    bob = run.login(run.bob)
    assert bob.get("/install")[0] == 200
    code, _r, text = bob.post("/install/new", {"label": "노트북"})
    assert code == 200 and "wdi_" in text


# ── 상태마다 서는 것 ──────────────────────────────────────────────────

# 상태 → (서야 하는 글, 안 서야 하는 글, 데스크톱 채운 단추, 폰 채운 단추, 묻는가)
CASES = {
    "first": (["깔 PC 에 있어야 하는 것", "설치 명령 만들기", "주소 보내기", "명령은 만든 때부터", "팀 버전 <span class=\"num\">r95</span>"],
              ["붙일 명령", "기다리는 중", "상한에 닿음", "관리자 차례", "data-head"], 1, 1, False),
    "full": (["상한에 닿음", "내 연결 토큰에서 폐기하기", "연결 토큰이 <span class=\"num\">10</span>개라 새 명령을 만들 수 없다"],
             ["설치 명령 만들기", "깔 PC 에 있어야 하는 것", "붙일 명령"], 1, 1, False),
    "norelease": (["관리자 차례", "지금은 설치 명령을 만들 수 없다", "글 복사"], ["설치 명령 만들기", "붙일 명령"], 1, 1, False),
    "live": (["기다리는 중", "분 남음", "아직 「<span class=\"pc\">타워</span>」에서 돌리지 않았다", "명령을 잃었거나 다른 PC 에 깔 때", "앞 명령을 버리고 새로 만들기"],
             ["붙일 명령", "상한에 닿음", 'pill idle">설치 중'], 0, 0, True),
    "livefull": (["기다리는 중", "상한에 닿음", "그 명령은 아직 쓸 수 있다"], ["앞 명령을 버리고 새로 만들기", "설치 명령 만들기"], 1, 1, True),
    "installing": (["설치 중", "에 돌기 시작했다", "다른 PC 에 깔기", "설치 명령 만들기"], ['pill bad">확인할 것', 'pill ok">이어짐'], 0, 0, True),
    "pending": (["확인할 것", "아직 팀에 이어지지 않았다", "명령을 잃었으면 이 줄을 대신 친다. 시간 제한이 없다.", "새 명령 만들기",
                 "<details open>"], ['pill idle">설치 중'], 1, 1, True),
    "joined": (["이어짐", "에 팀에 이어졌다", "이 PC 의 관제소 열기", "watchdog url", "다른 PC 에 깔기"], ["남겼다", 'pill bad">확인할 것'], 1, 0, False),
    "joinedleft": (["이어짐", "앞에서 멈춘 설치가 쓰지 않은 토큰을 하나 남겼다", "아직 안 씀"], ["확인할 것"], 1, 0, False),
    "expired": (["시간 지남", "쓰지 않은 명령이라 바뀐 것은 없다", "새 명령 만들기", "팀에 이어진 내 PC 는 아직 없다"], ["붙일 명령"], 1, 1, True),
}


@pytest.mark.parametrize("st", ALL)
def test_each_state_stands_what_it_should(run, monkeypatch, st):
    stand(run, monkeypatch, st)
    code, r, text = run.login(run.bob if st == "norelease" else run.alice).get("/install")      # 관리자 차례는 팀원 쪽 글이 대표다
    assert code == 200 and r.getheader("Cache-Control") == "no-store"
    want, wont, desk, phone, polls = CASES[st]
    for w in want:
        assert w in text, (st, w)
    for w in wont:
        assert w not in inner(text), (st, w)
    assert f'data-s="{st}"' in text and ('data-poll="/install/state"' in text) == polls
    assert primaries(text) == (desk, phone), st
    assert "설치가 멈췄거나 팀 연결이 끊겼을 때" in text and "웹훅 만드는 법" in text      # 도움말은 모든 상태에 선다
    assert "<main class=wide>" not in text and 'class="inst"' in text and "<main>" in text


def test_norelease_server_number_zero_member_gets_a_message_and_admin_a_todo(run, monkeypatch):
    monkeypatch.setattr(release, "number", lambda *a, **k: 0)
    _c, _r, text = run.login(run.bob).get("/install")
    assert "서버를 발행본으로 올려 주세요. " + OPS + "/install" in text and "관리자(alice)에게 이 글을 보낸다." in text
    assert "지금 서버에는 번호가 없다" in text and primaries(text) == (1, 1)
    _c, _r, text = run.login(run.alice).get("/install")
    assert "팀 서버를 발행본으로 올리면 열린다. 절차는 관제소 문서의 배포에 있다." in text
    assert "글 복사" not in text and "관리자(alice)에게" not in text and primaries(text) == (0, 0)


def test_norelease_public_url_not_written(run, monkeypatch):
    monkeypatch.delenv("WATCHDOG_OPS")
    _c, _r, text = run.login(run.bob).get("/install")
    assert 'data-s="norelease"' in text and "공개 주소가 적혀 있지 않아" in text and "설치 명령 만들기" not in text
    assert "wdi_" not in run.login(run.bob).post("/install/new", {"label": "타워"})[2]


def test_norelease_public_repo_not_written(run, monkeypatch, tmp_path):
    site = tmp_path / "bare.toml"
    site.write_text("", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    _c, _r, text = run.login(run.bob).get("/install")
    assert 'data-s="norelease"' in text and "공개 저장소 주소가 적혀 있지 않아" in text and "설치 명령 만들기" not in text
    assert run.login(run.bob).post("/install/new", {"label": "타워"})[0] == 409


# ── 만들기 ────────────────────────────────────────────────────────────

def test_make_shows_the_command_once_and_never_again(run):
    me = run.login(run.alice)
    code, r, text = me.post("/install/new", {"label": "  타워  "})
    assert code == 200 and r.getheader("Cache-Control") == "no-store"
    plain = re.search(r"wdi_[A-Za-z0-9_-]+", text).group(0)
    assert text.count(plain) == 1
    assert 'history.replaceState(null, "", "/install");' in text and 'data-s="shown"' in text and "autofocus" in text
    assert "「<span class=\"pc\">타워</span>」에 붙일 명령" in text and "분 안에 한 번" not in text
    assert "팀에 이어졌다 — alice, r95" in text and "두 줄이 명령 하나다" in text and primaries(text) == (1, 1)
    row = run.conn.execute("SELECT label, code_hash FROM install_code").fetchone()
    assert row["label"] == "타워" and row["code_hash"] == conntoken.token_hash(plain)
    for path in ("/install", "/install/state", "/install/state?at=cmd", "/token", "/"):
        assert plain not in me.get(path)[2], path


def test_copied_command_is_two_lines_the_first_ends_with_and_passes_bash_n(run):
    me = run.login(run.alice)
    text = me.post("/install/new", {"label": "타워"})[2]
    cmd = commands(text)[0]
    plain = re.search(r"wdi_[A-Za-z0-9_-]+", text).group(0)
    one, two = cmd.split("\n")
    assert one == f"[ -d ~/git/watchdog-team ] || git clone --branch r95 {REPO} ~/git/watchdog-team &&"
    assert two == f"~/git/watchdog-team/bin/install --join {OPS} --code {plain}" and not cmd.endswith("\n")
    bash_ok(cmd)
    assert shlex.split(two) == ["~/git/watchdog-team/bin/install", "--join", OPS, "--code", plain]
    assert "<wbr>" in text and 'class="nb"' in text


def test_a_hostile_public_url_is_quoted_for_the_shell_and_escaped_for_html(run, monkeypatch):
    evil = 'https://team.example/wd?a=1&b="2;$(touch x) `y`'
    monkeypatch.setenv("WATCHDOG_OPS", evil)
    me = run.login(run.alice)
    text = me.post("/install/new", {"label": "타워"})[2]
    plain = re.search(r"wdi_[A-Za-z0-9_-]+", text).group(0)
    cmd = commands(text)[0]
    bash_ok(cmd)
    assert shlex.split(cmd.split("\n")[1]) == ["~/git/watchdog-team/bin/install", "--join", evil, "--code", plain]
    assert 'b="2' not in text and "&amp;b=&quot;2" in text
    for c in commands(me.get("/install")[2]):
        bash_ok(c)


def test_help_again_line_passes_bash_n_and_pending_card_shares_it(run):
    setup_state(run, "pending")
    text = run.login(run.alice).get("/install")[2]
    lines = [c for c in commands(text) if c.startswith("~/git/watchdog-team/bin/install")]
    assert lines == [f"~/git/watchdog-team/bin/install --join {OPS}"]       # 확인할 것 카드에만 서고 도움말에는 같은 줄을 또 두지 않는다
    bash_ok(lines[0])
    live = setup_other_live(run)
    again = [c for c in commands(run.login(run.bob).get("/install")[2]) if c.startswith("~/git/watchdog-team/bin/install")]
    assert again == [f"~/git/watchdog-team/bin/install --join {OPS}"] and live                 # 다른 상태에서는 도움말 안에 있다
    bash_ok(again[0])


def setup_other_live(run):
    return _make(run, uid=run.bob, label="노트북")


@pytest.mark.parametrize("st", ["live", "livefull", "installing", "pending", "joined", "joinedleft", "expired"])
def test_every_dynamic_value_is_escaped(run, monkeypatch, st):
    """이름에 `<b>"'` 가 든 코드가 만든 모든 상태 — 날 글자는 어디에도 없고 이스케이프된 글이 이름 자리마다 서며, 칸에 채운 값도 그렇다."""
    stand(run, monkeypatch, st, label=EVIL)
    text = run.login(run.alice).get("/install")[2]
    esc = htmllib.escape(EVIL, quote=True)
    assert EVIL not in text and esc in text, st
    if st in ("live", "pending", "expired"):                         # 이름이 채워진 새로 만들기 칸이 서는 상태
        assert f'value="{esc}"' in text


def test_label_is_escaped_on_the_token_screen_too(run):
    me = run.login(run.alice)
    text = me.post("/token/new", {"label": EVIL})[2]
    assert EVIL not in text and htmllib.escape(EVIL, quote=True) in text
    assert htmllib.escape(EVIL, quote=True) in me.get("/token")[2]


# ── CSRF 와 이름 오류 ─────────────────────────────────────────────────

def test_post_needs_csrf(run):
    me = run.login(run.alice)
    assert me.post("/install/new", {"label": "타워"}, csrf=False)[0] == 403
    assert me.post("/install/new", {"label": "타워", "token": "틀림"}, csrf=False)[0] == 403
    assert run.anon().post("/install/new", {"label": "타워", "token": me.csrf}, csrf=False)[0] == 403
    assert run.conn.execute("SELECT COUNT(*) FROM install_code").fetchone()[0] == 0


def test_the_make_form_carries_the_csrf_value_and_posts_to_install_new(run):
    me = run.login(run.alice)
    text = me.get("/install")[2]
    assert f'<form class="make" method="post" action="/install/new"><input type="hidden" name="token" value="{me.csrf}">' in text
    assert 'maxlength="40" required pattern=".*\\S.*"' in text


@pytest.mark.parametrize("label,msg", [("", MSG_EMPTY), ("   ", MSG_EMPTY), ("가" * 41, MSG_LONG)])
def test_bad_name_is_400_with_the_error_under_the_field_and_the_fold_open(run, label, msg):
    me = run.login(run.alice)
    code, _r, text = me.post("/install/new", {"label": label})
    assert code == 400
    assert f'<span class="fielderr" id="e1">{msg}</span>' in text or re.search(rf'<span class="fielderr" id="e\d+">{re.escape(msg)}</span>', text)
    assert 'aria-invalid="true"' in text and 'class="card err"' not in inner(text) and "wdi_" not in text
    assert run.conn.execute("SELECT COUNT(*) FROM install_code").fetchone()[0] == 0


def test_bad_name_unfolds_the_fold_of_the_screen_the_get_would_pick(run):
    setup_state(run, "joined")
    me = run.login(run.alice)
    code, _r, text = me.post("/install/new", {"label": ""})
    assert code == 400 and 'data-s="joined"' in text
    assert re.search(r'<details open><summary>다른 PC 에 깔기</summary>.*fielderr', text, re.S)
    assert "<details><summary>다른 PC 에 깔기" not in text
    _c, _r, calm = me.get("/install")
    assert "<details><summary>다른 PC 에 깔기" in calm and "fielderr" not in inner(calm)


def test_bad_name_on_pending_unfolds_the_remake_fold(run):
    setup_state(run, "pending")
    _c, _r, text = run.login(run.alice).post("/install/new", {"label": ""})
    assert _c == 400 and re.search(r'<details class="remake" open>.*fielderr', text, re.S)
    assert text.count("history.replaceState") == 1


# ── 409 ───────────────────────────────────────────────────────────────

def test_ten_tokens_is_409_and_redraws_the_screen_without_an_error_card(run):
    me = run.login(run.alice)
    _ten(run)
    code, _r, text = me.post("/install/new", {"label": "타워"})
    assert code == 409 and 'data-s="full"' in text and "상한에 닿음" in text
    assert 'class="card err"' not in inner(text) and "fielderr" not in inner(text)
    assert run.conn.execute("SELECT COUNT(*) FROM install_code").fetchone()[0] == 0


def test_ten_tokens_with_a_live_command_keeps_the_old_command(run):
    me = run.login(run.alice)
    _make(run)
    _ten(run)
    code, _r, text = me.post("/install/new", {"label": "노트북"})
    assert code == 409 and 'data-s="livefull"' in text
    assert text.count("history.replaceState") == 1           # 새로고침이 다시 POST 해 그 사이 풀린 상한으로 앞 명령을 버리지 않게
    assert run.conn.execute("SELECT label FROM install_code").fetchall()[0]["label"] == "타워"


def test_unpublished_server_is_409_and_redraws_the_admin_turn(run, monkeypatch):
    me = run.login(run.alice)
    monkeypatch.setattr(release, "number", lambda *a, **k: 0)
    code, _r, text = me.post("/install/new", {"label": "타워"})
    assert code == 409 and 'data-s="norelease"' in text and 'class="card err"' not in inner(text)
    assert run.conn.execute("SELECT COUNT(*) FROM install_code").fetchone()[0] == 0


def test_a_command_made_after_tokens_filled_between_get_and_post_is_refused(run):
    me = run.login(run.alice)
    assert 'data-s="first"' in me.get("/install")[2]
    _ten(run)
    assert me.post("/install/new", {"label": "타워"})[0] == 409


# ── 상태 끝점 ─────────────────────────────────────────────────────────

def test_state_endpoint_without_login_is_401_json_not_a_redirect(run):
    code, r, text = run.anon().get("/install/state")
    assert code == 401 and r.getheader("Content-Type").startswith("application/json")
    assert json.loads(text)["error"] and r.getheader("Cache-Control") == "no-store"
    assert run.anon().get("/install/state?at=cmd")[0] == 401


@pytest.mark.parametrize("st", ALL)
def test_state_endpoint_pieces_match_what_the_page_drew(run, monkeypatch, st):
    stand(run, monkeypatch, st)
    me = run.login(run.alice)
    page = me.get("/install")[2]
    code, r, text = me.get("/install/state")
    assert code == 200 and r.getheader("Cache-Control") == "no-store"
    body = json.loads(text)
    assert set(body) == {"state", "html"} and body["state"] == st
    assert (head_of(page) or "") == body["html"] if st not in ("first", "full", "norelease") else body["html"] == ""
    cmd = json.loads(me.get("/install/state?at=cmd")[2])
    assert cmd["state"] == st and set(cmd) == {"state", "html"}


def test_state_head_line_texts(run):
    setup_state(run, "live")
    me = run.login(run.alice)
    head = json.loads(me.get("/install/state")[2])["html"]
    assert head.startswith('<p class="state"><span class="pill idle">기다리는 중</span>') and "에 만듦 · " in head and "분 남음(" in head
    wait = json.loads(me.get("/install/state?at=cmd")[2])["html"]
    assert "아직 돌리지 않았다" in wait and "돌리면 이 자리가 저절로 바뀐다" in wait


@pytest.mark.parametrize("st,word", [("installing", "설치 중"), ("pending", "확인할 것"), ("expired", "시간 지남")])
def test_state_cmd_piece_for_the_three_states_the_command_screen_changes(run, st, word):
    setup_state(run, st)
    got = json.loads(run.login(run.alice).get("/install/state?at=cmd")[2])
    assert got["state"] == st and word in got["html"]


def test_state_cmd_piece_is_empty_where_the_command_screen_stays_put(run):
    _ten(run)
    got = json.loads(run.login(run.alice).get("/install/state?at=cmd")[2])
    assert got == {"state": "full", "html": ""}


def test_other_people_are_not_in_my_state(run):
    setup_state(run, "pending")
    assert json.loads(run.login(run.bob).get("/install/state")[2]) == {"state": "first", "html": ""}


# ── 시각과 PC 번호 ────────────────────────────────────────────────────

def test_times_are_hour_minute_today_and_month_day_other_days(run):
    setup_state(run, "pending")
    _set(run, "UPDATE install_code SET used_at=?", dt.datetime.now().strftime(STAMP))    # 씨앗의 15분 전은 자정 직후엔 어제다
    me = run.login(run.alice)
    used_today = re.search(r'<span class="num">([^<]+)</span> 에 돌기 시작했다', me.get("/install")[2]).group(1)
    assert re.fullmatch(r"\d\d:\d\d", used_today)
    yesterday = dt.datetime.now() - dt.timedelta(hours=20)
    _set(run, "UPDATE install_code SET used_at=?", yesterday.strftime(STAMP))
    got = re.search(r'<span class="num">([^<]+)</span> 에 돌기 시작했다', me.get("/install")[2]).group(1)
    if yesterday.date() != dt.date.today():
        assert got == yesterday.strftime("%m-%d %H:%M")
    else:
        assert re.fullmatch(r"\d\d:\d\d", got)


def test_pc_numbers_come_from_last_version_and_unknown_is_the_bare_name(run):
    setup_state(run, "joined")
    me = run.login(run.alice)
    text = me.get("/install")[2]
    assert "팀에 이어진 내 PC: 타워 · 연결 토큰" in text and "타워(r" not in text
    _set(run, "UPDATE conn_token SET last_version='1.95'")
    text = me.get("/install")[2]
    assert "팀에 이어진 내 PC: 타워(r95) · 연결 토큰 <span class=\"num\">1</span>/<span class=\"num\">10</span>" in text
    assert "에 팀에 이어졌다 · 관제소 <span class=\"num\">r95</span>" in text


# ── 쪽 하나에 모은 규칙 ───────────────────────────────────────────────

def test_polling_rule_is_in_the_page(run):
    setup_state(run, "live")
    text = run.login(run.alice).get("/install")[2]
    script = "\n".join(re.findall(r"<script>(.*?)</script>", text, re.S))
    assert "5000" in script and "36e5" in script and "status===401" in script and "typing" in script and "?at=cmd" in script
    assert "MOCK" not in script and "onsubmit" not in text


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
@pytest.mark.parametrize("st", ["first", "live", "joined", "pending", "shown", "token", "tokennew"])
def test_embedded_javascript_parses(run, st, tmp_path):
    me = run.login(run.alice)
    if st == "shown":
        text = me.post("/install/new", {"label": "타워"})[2]
    elif st == "token":
        text = me.get("/token")[2]
    elif st == "tokennew":
        text = me.post("/token/new", {"label": "타워"})[2]
    else:
        setup_state(run, st)
        text = me.get("/install")[2]
    scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
    if st == "token":
        assert scripts == []
        return
    assert scripts
    for i, s in enumerate(scripts):
        p = tmp_path / f"s{i}.js"
        p.write_text(htmllib.unescape(s) if False else s, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


# ── CSS ───────────────────────────────────────────────────────────────

def _top_selectors(css):
    """바깥 규칙의 선택자들 — `@media` 안의 규칙도 풀어서."""
    out, depth, buf, i = [], 0, "", 0
    while i < len(css):
        c = css[i]
        if c == "{":
            head = buf.strip()
            if head.startswith("@"):
                buf = ""
            else:
                out.append(head)
                buf = ""
                depth_i = css.index("}", i)
                i = depth_i
        elif c == "}":
            buf = ""
        else:
            buf += c
        i += 1
    return out


def test_inst_css_does_not_leak_outside_inst_and_phone_is_a_media_query():
    css = portal._CSS
    mark = css.index("/* 관제소 설치")
    tail = re.sub(r"/\*.*?\*/", "", css[mark:], flags=re.S)
    for sel in _top_selectors(tail):
        for one in sel.split(","):
            one = one.strip()
            assert one.startswith((".inst", "html:has(.inst")), one
    assert "@media (max-width:1179px) and (pointer:coarse)" in css and "body.phone" not in css and ".mk" not in tail
    # 안드로이드 Chrome 은 당겨 새로고침을 body 의 값으로 정한다 — html 에만 걸면 명령이 사라진다(이슈 #20576 실측)
    assert 'html:has(.inst[data-s="shown"]),html:has(.inst[data-s="shown"]) body{overscroll-behavior-y:contain}' in css
    assert "header .brand,header nav a:not(.on){text-decoration:none}" in css


# ── /token 안내 ───────────────────────────────────────────────────────

def test_token_screen_issue_card_points_to_install_and_only_it_is_inst(run):
    me = run.login(run.bob)
    text = me.get("/token")[2]
    assert "새 PC 에 관제소를 까는 거면 여기서 발급하지 않는다." in text and '<a href="/install">관제소 설치</a>의 명령이 토큰까지 받아 둔다.' in text
    assert text.count('class="inst"') == 1 and 'name="scope"' in text and 'maxlength="40"' in text
    issue = text.split('class="inst"', 1)[1]
    assert issue.index("<h2>발급</h2>") < issue.index('action="/token/new"') and "기계 토큰" not in issue.split("</form>")[0]
    assert primaries(text) == (1, 1)
    head = text.split('class="inst"', 1)[0]
    assert "<h1>내 연결 토큰</h1>" in head and "살아 있는 연결 토큰이 없다" in head          # 목록은 .inst 밖이다


def test_fresh_connection_token_card_is_one_line_with_a_filled_copy_button(run):
    me = run.login(run.bob)
    code, r, text = me.post("/token/new", {"label": "노트북"})
    assert code == 200 and r.getheader("Cache-Control") == "no-store"
    plain = re.search(r"wdc_[A-Za-z0-9_-]+", text).group(0)
    one = commands(text)[0]
    assert one == f"(umask 077; printf '%s\\n' '{plain}' > ~/.watchdog/team-token) && watchdog team check"
    bash_ok(one)
    assert text.count('class="inst"') == 2 and "새 연결 토큰 — 지금 한 번만 보인다" in text and "토큰 복사" in text
    assert f'url = "{OPS}"' in text.replace("&quot;", '"') and "<code>[team]</code>" in text
    assert primaries(text) == (1, 1)                                     # 발급 직후에는 카드의 「복사」만 채운 단추다
    assert "「서버 …, 나 bob」가 나오면 바뀐 것이다." in text and "앞에 쓰던 토큰을 폐기한다." in text
    assert "만든 때가 이른 것" not in text
    assert '<a href="/install">관제소 설치</a>에서 명령을 받는다.' in text
    again = me.get("/token")[2]
    assert plain not in again and "새 연결 토큰" not in again


def test_oldest_of_two_same_label_tokens_sentence_only_when_there_are_two(run):
    me = run.login(run.alice)
    me.post("/token/new", {"label": "노트북"})
    text = me.post("/token/new", {"label": "노트북"})[2]
    assert "「노트북」 둘 가운데 만든 때가 이른 것을 폐기한다." in text and "앞에 쓰던 토큰을 폐기한다" not in text
    other = me.post("/token/new", {"label": "타워"})[2]
    assert "앞에 쓰던 토큰을 폐기한다." in other


def test_the_other_token_parts_keep_their_markup(run):
    people_srv.set_admin(run.conn, run.alice, True)
    me = run.login(run.alice)
    text = me.post("/token/new", {"label": "터미널", "scope": "ask"})[2]
    assert "새 요청 토큰" in text and text.count('class="inst"') == 1 and 'class="secret"' in text and "팀 서버 주소" not in text
    machine = me.post("/token/machine/new", {"name": "143-runner", "repo": "edge"})[2]
    assert "기계 토큰" in machine and machine.count('class="inst"') == 1
    conntoken.issue(run.conn, run.alice, "타워")
    listing = me.get("/token")[2]
    assert "도메인으로 열기 허용" in listing and 'class="row"' in listing and "요청 토큰</span>" in listing
    assert primaries(text) == (2, 2)                                      # 요청 토큰 발급 직후는 옛 카드 그대로 — 발급 단추와 기계 토큰 발급 단추가 채워져 있다


def test_token_new_error_keeps_the_error_card(run):
    code, _r, text = run.login(run.alice).post("/token/new", {"label": ""})
    assert code == 400 and 'class="card err"' in text and "이름표가 비었다" in text


def test_blocked_server_keeps_the_old_way_to_get_a_token_for_a_new_pc(run, monkeypatch):
    """`/install` 이 명령을 못 내는 서버에서 「여기서 발급하지 않는다」고 하면 새 PC 를 까는 팀원이 갈 곳이 없다."""
    me = run.login(run.bob)
    lead, throw = "새 PC 에 관제소를 까는 거면 여기서 발급하지 않는다", "새로 까는 거였으면 이 토큰을 폐기하고"
    assert lead in me.get("/token")[2] and throw in me.post("/token/new", {"label": "하나"})[2]
    monkeypatch.setattr(release, "number", lambda *a, **k: 0)
    assert lead not in me.get("/token")[2]
    text = me.post("/token/new", {"label": "둘"})[2]
    card = text.split("새 연결 토큰")[1].split("</section>")[0]
    assert "wdc_" in card and "~/.watchdog/team-token" in card and "[team]" in card and '<details class="sm" open>' in card
    assert throw not in text and "이미 팀에 이어진" not in text and lead not in text
