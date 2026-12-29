"""바로 보내기 켜기·끄기·키 갈기·시험 알림(이슈 #20775 판 1 Task 3) — `appdirect`.

키는 진짜 `openssl` 로 `tmp_path`(conftest 가 `config.APP_PUSH_KEY` 를 뗀다)에 만들고, 구글 푸시 서버·Firebase·팀 서버는 가짜가 받는다."""
import base64
import json
import os
import threading
import urllib.error

import pytest

import appdirect
import applink
import apppush
import config
import tracker
import wppush


class _Ok:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b""


class _Google:
    """구글 푸시 서버 — 받은 요청(`Request`)을 모으고, `status` 가 있으면 그 코드로 거절한다."""

    def __init__(self):
        self.got, self.status, self.before = [], None, None

    def __call__(self, req, timeout=None):
        if self.before:
            self.before()
        self.got.append(req)
        if self.status:
            raise urllib.error.HTTPError(req.full_url, self.status, "x", {}, None)
        return _Ok()

    @property
    def addrs(self):
        return [r.full_url.rsplit("/", 1)[1] for r in self.got]


class _Own:
    """Firebase 키 파일이 없는 PC."""

    def ready(self):
        return False

    def send(self, *a, **kw):
        raise AssertionError("Firebase 키가 없다")


@pytest.fixture
def google(monkeypatch):
    g = _Google()
    monkeypatch.setattr(applink, "WP_SENDER", wppush.Sender(config.APP_PUSH_KEY, urlopen=g))
    monkeypatch.setattr(applink, "SENDER", _Own())
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", tracker.DB_PATH)      # 운영 콘솔
    applink._CODES.clear()
    yield g
    applink._CODES.clear()


@pytest.fixture
def team(monkeypatch):
    """팀 서버 — `(서버, 본문)` 을 모은다. `word` 가 답이다(빈 글이 성공)."""
    class T(list):
        word = ""
    t = T()

    def post(server, body, timeout):
        t.append((server, body))
        return t.word
    monkeypatch.setattr(apppush, "_post", post)
    return t


SERVER = "https://team.example/watchdog"


def _phone(conn, permit="", addr=""):
    out = applink.link(conn, applink.new_code(), "폰")
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, SERVER if permit else "", permit, addr)
    return pid, out["key"]


def _row(conn, pid):
    return dict(conn.execute("SELECT * FROM app_phone WHERE id=?", (pid,)).fetchone())


def _setting(conn, key):
    return tracker.setting_get(conn, key)


def _doc(req, key):
    return json.loads(apppush.unseal(key, json.loads(req.data)["s"]))


def _k(req):
    return req.get_header("Authorization").split("k=")[1]


def _on(conn):
    appdirect.turn_on(conn, wait=True)
    return applink.WP_SENDER.public()


def _copy(monkeypatch, tmp_path):
    monkeypatch.setattr(apppush.teamapi, "LIVE_DB", str(tmp_path / "root" / "tracker.db"))


# ── 켜기 ─────────────────────────────────────────────────────

def test_turn_on_makes_key_and_signals_by_the_current_route(conn, google, team):
    pid, key = _phone(conn, permit="wdn_a")
    appdirect.turn_on(conn, wait=True)
    assert _setting(conn, applink.DIRECT_KEY) == "1" and os.path.exists(config.APP_PUSH_KEY)
    assert os.stat(config.APP_PUSH_KEY).st_mode & 0o777 == 0o600
    (server, body), = team
    assert server == SERVER and body["high"] is True
    assert json.loads(apppush.unseal(key, body["s"])) == {"v": 1, "op": "way"} and google.got == []


def test_turn_on_keeps_an_existing_key_and_does_nothing_when_on(conn, google, team):
    public = wppush.make_key(config.APP_PUSH_KEY)
    _phone(conn, permit="wdn_a")
    appdirect.turn_on(conn, wait=True)
    assert applink.WP_SENDER.public() == public and len(team) == 1
    appdirect.turn_on(conn, wait=True)
    assert applink.WP_SENDER.public() == public and len(team) == 1


def test_turn_on_refused_in_copy(conn, google, team, monkeypatch, tmp_path):
    _phone(conn, permit="wdn_a")
    _copy(monkeypatch, tmp_path)
    with pytest.raises(appdirect.Refused) as e:
        appdirect.turn_on(conn, wait=True)
    assert e.value.args[0] == "사본 관제소에서는 켤 수 없다"
    assert not os.path.exists(config.APP_PUSH_KEY) and _setting(conn, applink.DIRECT_KEY) == ""
    assert team == [] and google.got == []


def test_copy_with_its_own_key_env_may_turn_on(conn, google, team, monkeypatch, tmp_path):
    _copy(monkeypatch, tmp_path)
    monkeypatch.setenv("WATCHDOG_APP_PUSH_KEY", config.APP_PUSH_KEY)
    assert appdirect.is_copy() is False
    appdirect.turn_on(conn, wait=True)
    assert _setting(conn, applink.DIRECT_KEY) == "1"


@pytest.mark.parametrize("act", [appdirect.turn_off, appdirect.new_key, lambda c, **kw: appdirect.set_fallback(c, True, **kw)])
def test_copy_never_touches_the_shared_key(conn, google, team, monkeypatch, tmp_path, act):
    """사본에서 세운 콘솔은 운영과 키 파일을 함께 쓸 수 있다 — 지우거나 갈면 운영 폰이 끊긴다."""
    public = _on(conn)
    _copy(monkeypatch, tmp_path)
    with pytest.raises(appdirect.Refused):
        act(conn, wait=True)
    assert applink.WP_SENDER.public() == public and _setting(conn, applink.DIRECT_KEY) == "1"


# ── 끄기 ─────────────────────────────────────────────────────

def test_turn_off_wipes_wp_addresses_and_drops_the_key(conn, google, team):
    old = _on(conn)
    tracker.setting_set(conn, applink.FALLBACK_KEY, "1")
    a, key = _phone(conn, addr="wp:a")
    b, _ = _phone(conn, addr="wp:b")
    c, _ = _phone(conn, permit="wdn_c", addr="firebase-c")
    conn.execute("UPDATE app_phone SET addr=?, push_err='gone' WHERE id=?", (wppush.dead_mark("wp:b"), b))
    conn.commit()
    appdirect.turn_off(conn, wait=True)
    assert _setting(conn, applink.DIRECT_KEY) == "" and _setting(conn, applink.FALLBACK_KEY) == ""
    assert [_row(conn, p)["addr"] for p in (a, b, c)] == ["", "", "firebase-c"] and _row(conn, b)["push_err"] == ""
    assert not os.path.exists(config.APP_PUSH_KEY)
    assert google.addrs == ["a"] and _k(google.got[0]) == old and _doc(google.got[0], key) == {"v": 1, "op": "way"}


def test_turn_off_drops_the_key_even_when_the_signal_fails(conn, google, team):
    _on(conn)
    pid, _ = _phone(conn, addr="wp:a")
    google.status = 500
    appdirect.turn_off(conn, wait=True)
    assert not os.path.exists(config.APP_PUSH_KEY) and _row(conn, pid)["addr"] == ""


def test_turn_off_keeps_a_held_phone_held(conn, google, team):
    _on(conn)
    pid, _ = _phone(conn, addr="wp:a")
    conn.execute("UPDATE app_phone SET push_err='held' WHERE id=?", (pid,))
    conn.commit()
    appdirect.turn_off(conn, wait=True)
    assert _row(conn, pid)["push_err"] == "held"


def test_off_while_phone_reports(conn, google, team):
    """끈 직후(신호가 나가는 사이) 온 `wp:` 주소는 안 남는다."""
    _on(conn)
    pid, _ = _phone(conn, addr="wp:a")

    def late():
        other = tracker.connect()
        try:
            applink.set_push(other, pid, "", "", "wp:late", renew=True)
        finally:
            other.close()
    google.before = late
    appdirect.turn_off(conn, wait=True)
    assert google.got and _row(conn, pid)["addr"] == ""


# ── 키 새로 만들기 ───────────────────────────────────────────

def test_new_key_old_addr_not_alive(conn, google, team):
    old = _on(conn)
    pid, _ = _phone(conn, addr="wp:a")
    appdirect.new_key(conn, wait=True)
    assert applink.WP_SENDER.public() not in ("", old)
    assert (_row(conn, pid)["addr"], _row(conn, pid)["push_err"]) == (wppush.dead_mark("wp:a"), "gone")
    # 옛 주소를 다시 알려도 산 주소가 되지 않는다
    assert applink.set_push(conn, pid, "", "", "wp:a", renew=True) is True
    assert _row(conn, pid)["addr"] == wppush.dead_mark("wp:a")


def test_new_key_keeps_the_team_route_with_fallback(conn, google, team):
    """물러서기를 켠 관제소는 폰이 새 주소를 알릴 때까지 팀 서버 길로 계속 보낸다."""
    _on(conn)
    appdirect.set_fallback(conn, True, wait=True)
    pid, _ = _phone(conn, permit="wdn_a", addr="wp:a")
    appdirect.new_key(conn, wait=True)
    row = _row(conn, pid)
    assert (row["addr"], row["push_err"], row["permit"]) == (wppush.dead_mark("wp:a"), "", "wdn_a")
    assert applink.phones(conn)[0]["way"] == "server"


def test_signal_uses_old_key(conn, google, team):
    old = _on(conn)
    pid, key = _phone(conn, addr="wp:a")
    appdirect.new_key(conn, wait=True)
    (req,), = [google.got]
    assert _k(req) == old and _doc(req, key) == {"v": 1, "op": "way"}
    assert _row(conn, pid)["push_err"] == "gone"                        # 신호의 결과는 안 적는다


def test_signal_result_is_not_recorded(conn, google, team):
    _on(conn)
    pid, _ = _phone(conn, permit="wdn_a")
    conn.execute("UPDATE app_phone SET push_err='' WHERE id=?", (pid,))
    conn.commit()
    tracker.setting_set(conn, applink.DIRECT_KEY, "")
    team.word = "push"
    appdirect.turn_on(conn, wait=True)
    assert len(team) == 1 and _row(conn, pid)["push_err"] == ""


def test_new_key_refused_when_off(conn, google, team):
    with pytest.raises(appdirect.Refused):
        appdirect.new_key(conn, wait=True)
    assert not os.path.exists(config.APP_PUSH_KEY)


def test_new_key_write_failure_rolls_back(conn, google, team, monkeypatch):
    old = _on(conn)
    pid, _ = _phone(conn, addr="wp:a")

    def boom(path):
        raise OSError("disk")
    monkeypatch.setattr(wppush, "make_key", boom)
    with pytest.raises(appdirect.Refused):
        appdirect.new_key(conn, wait=True)
    assert applink.WP_SENDER.public() == old and _row(conn, pid)["addr"] == "wp:a" and google.got == []
    assert not conn.in_transaction


def test_turn_on_with_a_lost_key_marks_old_addresses(conn, google, team):
    old = _on(conn)
    pid, _ = _phone(conn, addr="wp:a")
    os.unlink(config.APP_PUSH_KEY)
    appdirect.turn_on(conn, wait=True)
    assert applink.WP_SENDER.public() not in ("", old) and _row(conn, pid)["addr"] == wppush.dead_mark("wp:a")


def test_turn_on_does_not_replace_a_key_it_could_not_read_this_time(conn, google, team, monkeypatch):
    """키를 한순간 못 읽은 것으로 산 키를 버리면 모든 폰의 주소가 죽는다."""
    old = _on(conn)
    pid, _ = _phone(conn, addr="wp:a")
    with monkeypatch.context() as m:
        m.setattr(applink.WP_SENDER, "fault", lambda: "push")
        with pytest.raises(appdirect.Refused):
            appdirect.turn_on(conn, wait=True)
    assert applink.WP_SENDER.public() == old and _row(conn, pid)["addr"] == "wp:a"


# ── 팀 서버로 물러서기 ───────────────────────────────────────

def test_fallback_off_drops_permits_of_moved_phones_only(conn, google, team):
    _on(conn)
    appdirect.set_fallback(conn, True, wait=True)
    assert _setting(conn, applink.FALLBACK_KEY) == "1"
    moved, _ = _phone(conn, permit="wdn_m", addr="wp:m")
    stay, _ = _phone(conn, permit="wdn_s")
    assert _row(conn, moved)["permit"] == "wdn_m"
    appdirect.set_fallback(conn, False, wait=True)
    assert _setting(conn, applink.FALLBACK_KEY) == ""
    assert (_row(conn, moved)["server"], _row(conn, moved)["permit"]) == ("", "")
    assert _row(conn, stay)["permit"] == "wdn_s"


def test_fallback_on_signals(conn, google, team):
    _on(conn)
    _, key = _phone(conn, addr="wp:a")
    appdirect.set_fallback(conn, True, wait=True)
    assert [_doc(r, key)["op"] for r in google.got] == ["way"]


def test_fallback_refused_when_off(conn, google, team):
    with pytest.raises(appdirect.Refused):
        appdirect.set_fallback(conn, True, wait=True)
    assert _setting(conn, applink.FALLBACK_KEY) == ""


def test_signal_does_not_make_the_caller_wait(conn, google, team, monkeypatch):
    release, ran = threading.Event(), threading.Event()

    def slow(plan, doc, high):
        ran.set()
        release.wait(10)
        raise RuntimeError("wdn_a")                                      # 새 나가지 않는다
    _phone(conn, permit="wdn_a")
    monkeypatch.setattr(apppush, "send", slow)
    appdirect.turn_on(conn)
    assert ran.wait(5) and _setting(conn, applink.DIRECT_KEY) == "1"
    release.set()


# ── 시험 알림 ────────────────────────────────────────────────

def test_test_sends_to_that_phone_and_records_it(conn, google, team):
    _on(conn)
    a, key = _phone(conn, addr="wp:a")
    _phone(conn, addr="wp:b")
    out = appdirect.test(conn, a)
    assert out.pop("since") <= tracker._now() and out == {"ok": True, "way": "wp", "why": "", "got": ""} and google.addrs == ["a"]
    doc = _doc(google.got[0], key)
    assert (doc["title"], doc["body"], doc["url"], doc["ring"], doc["test"]) == ("시험 알림", "이 폰으로 알림이 온다", "/settings#sec-app", True, True)
    assert doc["tag"].startswith("t") and doc["tag"][1:].isdigit()
    assert google.got[0].get_header("Urgency") == "high"
    assert applink.phones(conn)[0]["sent_at"] and applink.phones(conn)[1]["sent_at"] == ""
    assert conn.execute("SELECT COUNT(*) FROM app_tag").fetchone()[0] == 0
    applink.marks(conn, a, [{"k": "got", "at": "2026-12-28T10:00:00"}])
    conn.commit()
    assert appdirect.got(conn, a) == "2026-12-28T10:00:00" and appdirect.test(conn, a)["got"] == "2026-12-28T10:00:00"


def test_test_failure_says_why(conn, google, team):
    _on(conn)
    a, _ = _phone(conn, addr="wp:a")
    google.status = 401
    out = appdirect.test(conn, a)
    assert out["ok"] is False and out["way"] == "wp"
    assert out["why"] == "구글이 이 관제소의 알림 키를 거절했다. 키를 새로 만들고 폰에서 앱을 연다. 팀 서버로 돌리지 않았다"
    assert _row(conn, a)["push_err"] == "key"


def test_test_unreached_is_shown_as_net(conn, google, team):
    _on(conn)
    a, _ = _phone(conn, addr="wp:a")

    def down():
        raise urllib.error.URLError("down")
    google.before = down
    out = appdirect.test(conn, a)
    assert out["why"].startswith("알림을 보낼 구글 푸시 서버에 닿지 못했다") and _row(conn, a)["push_err"] == "net"


def test_test_without_a_route_gives_the_card_reason(conn, google, team):
    pid, _ = _phone(conn)
    import app_view
    p, = applink.phones(conn)
    out = appdirect.test(conn, pid)
    out.pop("since")
    assert out == {"ok": False, "way": "", "why": app_view.push_text(p)[1], "got": ""} and out["why"]
    assert google.got == [] and team == []


def test_test_in_a_copy_sends_nothing(conn, google, team, monkeypatch, tmp_path):
    _on(conn)
    a, _ = _phone(conn, addr="wp:a")
    _copy(monkeypatch, tmp_path)
    out = appdirect.test(conn, a)
    assert out["ok"] is False and out["why"] == appdirect.COPY_WHY and google.got == []


def test_test_unknown_phone(conn, google, team):
    with pytest.raises(KeyError):
        appdirect.test(conn, 999)
    with pytest.raises(KeyError):
        appdirect.got(conn, 999)


def test_no_secret_in_output(conn, google, team, capfd):
    _on(conn)
    a, key = _phone(conn, addr="wp:SECRETADDR")
    google.status = 500
    appdirect.test(conn, a)
    appdirect.new_key(conn, wait=True)
    out = capfd.readouterr()
    public = applink.WP_SENDER.public()
    for s in ("SECRETADDR", key, public, "PRIVATE KEY"):
        assert s not in out.out + out.err
