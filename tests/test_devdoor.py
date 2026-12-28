"""직접 주소의 문(이슈 #20757) — `devdoor` 의 기기 표, 코드, 쿠키, 표, 통과 쿠키, 판정.

실패 글에 쿠키·코드·표의 값이 찍히지 않게, 값을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다."""
import hashlib
import hmac
import http.client
import re
import sqlite3
import threading
import time

import pytest

import auth
import config
import devdoor
import tlsserve
import tracker

NOW = 1_800_000_000.0
TOKEN = "시험용-공유-토큰"
PORT = config.CONSOLE_PORT


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("WATCHDOG_DOOR", raising=False)
    monkeypatch.setattr(auth, "_token_source", lambda: TOKEN)
    devdoor.reset_for_tests()
    yield
    devdoor.reset_for_tests()


def _hdr(value, name=None):
    return {"Cookie": f"{name or f'wd_dev_{PORT}'}={value}"}


def _register(conn, label="PC", now=NOW):
    return devdoor.register(conn, devdoor.new_code(now), label, now=now)


def _device(conn, label="PC", now=NOW):
    value = _register(conn, label, now)
    return value, devdoor.who(conn, _hdr(value), now=now)


# ── 코드와 등록 ──────────────────────────────────────────────────────────────

def test_code_shape():
    ok = bool(re.fullmatch(r"[ABCDEFGHJKMNPQRSTUVWXYZ2-9]{8}", devdoor.new_code(NOW)))
    assert ok


def test_code_once_and_expiry(conn):
    code = devdoor.new_code(NOW)
    value = devdoor.register(conn, code, "PC", now=NOW + 299)
    ok = isinstance(value, str) and value.startswith("wdd_")
    assert ok
    assert devdoor.register(conn, code, "PC", now=NOW + 299) is None          # 한 번만
    old = devdoor.new_code(NOW)
    assert devdoor.register(conn, old, "PC", now=NOW + 301) is None           # 5분 뒤
    assert devdoor.register(conn, "AAAAAAAA", "PC", now=NOW) is None
    for bad in (None, 3, "", "가나다라마바사아", "\udcff" * 8):
        assert devdoor.register(conn, bad, "PC", now=NOW) is None
    assert len(devdoor.devices(conn)) == 1


def test_code_accepts_hyphen_and_lower_case(conn):
    code = devdoor.new_code(NOW)
    typed = f" {code[:4].lower()}-{code[4:].lower()} "                       # 화면은 K7MW-3QXA 꼴로 보인다
    assert devdoor.register(conn, typed, "PC", now=NOW) is not None


def test_code_survives_failed_insert(conn):
    code = devdoor.new_code(NOW)
    broken = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.Error):
        devdoor.register(broken, code, "PC", now=NOW)
    broken.close()
    assert devdoor.register(conn, code, "PC", now=NOW) is not None


def test_one_code_two_requests_one_device(conn):
    for _ in range(20):
        code = devdoor.new_code(NOW)
        gate = threading.Barrier(2)
        got = []

        def go():
            own = tracker.connect()
            try:
                gate.wait()
                got.append(devdoor.register(own, code, "PC", now=NOW))
            finally:
                own.close()

        ts = [threading.Thread(target=go) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert [v is None for v in got].count(True) == 1 and len(got) == 2
    assert len(devdoor.devices(conn)) == 20


def test_register_open_and_label(conn):
    value = devdoor.register_open(conn, "  타\x00워\udcff Chrome " + "x" * 60)
    ok = value.startswith("wdd_")
    assert ok
    devdoor.register_open(conn, None)
    labels = [d["label"] for d in devdoor.devices(conn)]
    assert labels[0].startswith("타워 Chrome") and len(labels[0]) <= 40
    assert labels[1] == "기기"
    assert set(devdoor.devices(conn)[0]) == {"id", "label", "created", "last_at"}


def test_only_hash_in_db(conn):
    value, dev = _device(conn)
    for row in conn.execute("SELECT * FROM door_device"):
        leaked = any(value in str(cell) or value[4:] in str(cell) for cell in tuple(row))
        assert not leaked
        same = row["hash"] == hashlib.sha256(value.encode()).hexdigest()
        assert same


# ── who ──────────────────────────────────────────────────────────────────

def test_who_reads_device_among_other_cookies(conn):
    value = _register(conn, "폰")
    d = devdoor.who(conn, {"Cookie": f"a=1; wd_dev_{PORT}={value}; wd_scope=x"}, now=NOW)
    assert (d.label, d.kind, d.key) == ("폰", "device", f"dev:{d.id}")


def test_who_records_last_at_while_door_off(conn, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "")
    value = _register(conn)
    assert devdoor.devices(conn)[0]["last_at"] == ""                        # 등록은 쓴 것으로 치지 않는다
    assert devdoor.active() is False
    devdoor.who(conn, _hdr(value), now=NOW)
    first = devdoor.devices(conn)[0]["last_at"]
    assert first
    devdoor.who(conn, _hdr(value), now=NOW + 599)
    assert devdoor.devices(conn)[0]["last_at"] == first                     # 10분 안엔 다시 안 적는다
    devdoor.who(conn, _hdr(value), now=NOW + 600)
    assert devdoor.devices(conn)[0]["last_at"] > first


def test_who_keeps_device_when_write_fails(conn):
    value = _register(conn)
    lock = tracker.connect()
    lock.execute("BEGIN IMMEDIATE")
    own = auth.light_connect()
    began = time.monotonic()
    try:
        assert devdoor.who(own, _hdr(value), now=NOW) is not None
        assert time.monotonic() - began < 3                                 # 연결의 기다림(15초)을 물려받지 않는다
        assert own.execute("PRAGMA busy_timeout").fetchone()[0] > 1000      # 부른 쪽 연결의 값은 돌려놓는다
        assert not own.in_transaction
    finally:
        lock.rollback()
        lock.close()
        own.close()


def test_who_raises_when_read_fails():
    broken = sqlite3.connect(":memory:")
    value = "wdd_" + "a" * 43
    with pytest.raises(sqlite3.Error):
        devdoor.who(broken, _hdr(value), now=NOW)
    broken.close()


def _lines(first, second, real=None):
    """`Cookie` 머리 두 줄. `second` 가 None 이면 `first` 는 남의 쿠키, 둘째 줄이 산 쿠키다."""
    m = http.client.HTTPMessage()
    m.add_header("Cookie", first if second is None else f"wd_dev_{PORT}={first}")
    m.add_header("Cookie", f"wd_dev_{PORT}={real if second is None else second}")
    return m


@pytest.mark.parametrize("make", [
    lambda real: {},
    lambda real: {"Cookie": ""},
    lambda real: {"Cookie": f"wd_dev_{PORT}="},
    lambda real: {"Cookie": f'wd_dev_{PORT}="{real}"'},
    lambda real: {"Cookie": f"wd_dev_{PORT}='{real}'"},
    lambda real: {"Cookie": f"wd_dev_{PORT}=wdd_" + "a" * 5000},
    lambda real: {"Cookie": f"wd_dev_{PORT}={real}" + "a" * 5000},
    lambda real: {"Cookie": f"wd_dev_{PORT}={real[:-1]}\xff"},
    lambda real: {"Cookie": f"wd_dev_{PORT}=wds_1_\xff"},
    lambda real: {"Cookie": f"wd_dev_{PORT}=wds_" + "١" * 10 + "_" + "0" * 32},   # ASCII 밖 숫자
    lambda real: {"Cookie": f"wd_dev_{PORT}={real}; wd_dev_{PORT}={real}"},
    lambda real: {"Cookie": f"wd_dev_{PORT + 1}={real}"},
    lambda real: _lines(real, real),
    lambda real: _lines("a=1", None, real),
], ids=["none", "empty", "no-value", "dquote", "squote", "5000", "tail-5000", "ff", "pass-ff", "arabic-digits",
        "same-name-twice", "other-port", "two-lines", "two-lines-mixed"])
def test_bad_cookies_are_unregistered(conn, make):
    real = _register(conn)
    got = devdoor.who(conn, make(real), now=NOW)
    assert got is None


def test_off_kills_cookie_and_ticket(conn):
    value, dev = _device(conn)
    tk = devdoor.ticket(TOKEN, dev.key, "/show/abc/", now=NOW)
    assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/abc/", now=NOW) == dev
    assert devdoor.off(conn, dev.id) is True
    assert devdoor.off(conn, dev.id) is False and devdoor.off(conn, 9999) is False
    assert devdoor.who(conn, _hdr(value), now=NOW) is None
    assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/abc/", now=NOW) is None
    assert devdoor.devices(conn) == []


# ── 켜기 ──────────────────────────────────────────────────────────────────

def test_ready_needs_used_device(conn):
    none = devdoor.ready(conn)
    assert none
    value = _register(conn)
    unused = devdoor.ready(conn)
    assert unused and unused != none
    devdoor.who(conn, _hdr(value), now=NOW)
    assert devdoor.ready(conn) == ""


def test_ready_ignores_cut_device(conn):
    _, dev = _device(conn)
    devdoor.off(conn, dev.id)
    assert devdoor.ready(conn)


def test_set_on_refuses_until_ready(conn):
    with pytest.raises(ValueError) as e:
        devdoor.set_on(conn, True)
    assert str(e.value) == devdoor.ready(conn)
    assert tracker.setting_get(conn, devdoor.SETTING) == ""
    devdoor.set_on(conn, False)                                              # 끄는 것은 늘 된다
    _device(conn)
    devdoor.set_on(conn, True)
    assert tracker.setting_get(conn, devdoor.SETTING) == "1"


def test_a_cut_between_the_check_and_the_write_cannot_lock_everyone_out(conn, monkeypatch):
    """켜도 되는지 본 뒤 적기 전에 다른 창이 마지막 기기를 끊으려 한다 — 끊기가 기다린다. 기기 0대로 켜지지 않는다."""
    _, dev = _device(conn)
    real, cut = devdoor.ready, []

    def ready(c):
        why = real(c)
        other = sqlite3.connect(tracker.DB_PATH, timeout=0)
        try:
            cut.append(devdoor.off(other, dev.id))
        except sqlite3.OperationalError:
            cut.append("locked")
        finally:
            other.close()
        return why
    monkeypatch.setattr(devdoor, "ready", ready)
    devdoor.set_on(conn, True)
    assert cut == ["locked"] and len(devdoor.devices(conn)) == 1
    assert tracker.setting_get(conn, devdoor.SETTING) == "1"


def test_a_refused_turn_on_leaves_no_transaction(conn):
    with pytest.raises(ValueError):
        devdoor.set_on(conn, True)
    assert not conn.in_transaction


@pytest.mark.parametrize("bad", ["\u202e", "\x9b", "\u2028", "\u2029", "\u200b", "\x1b", "\n", "\ud800"])
def test_label_drops_characters_that_move_the_screen(conn, bad):
    devdoor.register_open(conn, f"타워{bad}31m Chrome")
    devdoor.register_open(conn, bad)
    assert [d["label"] for d in devdoor.devices(conn)] == ["타워31m Chrome", "기기"]


def test_can_stand(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    assert devdoor.can_stand() is False
    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    assert devdoor.can_stand() is True
    monkeypatch.delenv("WATCHDOG_DOOR")
    monkeypatch.setattr(config, "CONSOLE_BIND", "192.0.2.1")
    assert devdoor.can_stand() is True
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "https://host:8097")
    assert devdoor.can_stand() is True


def test_active_follows_setting_and_caches(conn, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(devdoor, "_clock", lambda: clock[0])
    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    assert devdoor.active() is False
    _device(conn)
    devdoor.set_on(conn, True)                                               # 캐시를 비운다
    assert devdoor.active() is True
    tracker.setting_set(conn, devdoor.SETTING, "0")                          # 다른 프로세스가 끈 꼴
    clock[0] += 1.9
    assert devdoor.active() is True
    clock[0] += 0.2
    assert devdoor.active() is False


def test_stale_read_does_not_overwrite_set_on(conn, monkeypatch):
    """켜기 전에 읽기 시작한 `active()` 가 켠 뒤에 끝나도 옛 「꺼짐」을 캐시에 되쓰지 않는다."""
    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    _device(conn)
    real = tracker.setting_get

    def slow(c, key, *a):
        got = real(c, key, *a)
        monkeypatch.setattr(tracker, "setting_get", real)
        devdoor.set_on(conn, True)          # 읽은 뒤, 캐시에 적기 전
        return got
    monkeypatch.setattr(tracker, "setting_get", slow)
    assert devdoor.active() is True

    def shut():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(auth, "light_connect", shut)
    assert devdoor.active() is True


def test_off_ignores_ids_outside_sqlite(conn):
    _device(conn)
    for bad in (10 ** 30, -10 ** 30, 2 ** 63, 0, -1):
        assert devdoor.off(conn, bad) is False
    assert len(devdoor.devices(conn)) == 1


def test_renewal_once_a_day_per_device(conn):
    value, dev = _device(conn)
    first = devdoor.renewal(_hdr(value), dev, now=NOW)
    ok = f"={value};" in first
    assert ok
    assert devdoor.renewal(_hdr(value), dev, now=NOW + 24 * 3600 - 1) == ""
    again = bool(devdoor.renewal(_hdr(value), dev, now=NOW + 24 * 3600))
    assert again
    stored = value in repr(devdoor._RENEWED)
    assert not stored
    passed = devdoor.session_pass(TOKEN, now=NOW)
    assert devdoor.renewal(_hdr(passed), devdoor.who(conn, _hdr(passed), now=NOW), now=NOW) == ""


def test_active_keeps_last_value_when_db_fails(conn, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(devdoor, "_clock", lambda: clock[0])
    monkeypatch.setenv("WATCHDOG_DOOR", "1")
    _device(conn)
    devdoor.set_on(conn, True)
    assert devdoor.active() is True

    def boom():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(devdoor.auth, "light_connect", boom)
    clock[0] += 10
    assert devdoor.active() is True
    devdoor.reset_for_tests()
    with pytest.raises(devdoor.DoorUnknown):
        devdoor.active()


def test_active_does_not_open_db_when_cannot_stand(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(devdoor.auth, "light_connect", lambda: pytest.fail("DB 를 열었다"))
    assert devdoor.active() is False


# ── 토큰에서 파생한 것 ──────────────────────────────────────────────────────

def test_page_token():
    want = hmac.new(TOKEN.encode(), b"wd-page-1", hashlib.sha256).hexdigest()
    assert devdoor.page_token(TOKEN) == want
    assert devdoor.page_token("") == ""


def test_ticket_window(conn):
    _, dev = _device(conn)
    base = 43200 * 40000 + 100                                              # 12시간 칸의 머리
    tk = devdoor.ticket(TOKEN, dev.key, "/show/abc/", now=base)
    ok = bool(re.fullmatch(r"[0-9a-f]{32}", tk))
    assert ok
    assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/abc/", now=base + 12 * 3600) == dev
    assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/abc/", now=base + 25 * 3600) is None
    assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/xyz/", now=base) is None
    assert devdoor.ticket_owner(conn, TOKEN + "x", tk, "/show/abc/", now=base) is None
    for bad in ("", None, "z" * 32, "a" * 31, "\xff" * 32):
        assert devdoor.ticket_owner(conn, TOKEN, bad, "/show/abc/", now=base) is None
    assert devdoor.ticket_owner(conn, "", tk, "/show/abc/", now=base) is None


def test_pass_ticket(conn):
    d = devdoor.who(conn, _hdr(devdoor.session_pass(TOKEN, now=NOW)), now=NOW)
    for key in (d.key, f"pass:{int(NOW) + 86400}"):
        tk = devdoor.ticket(TOKEN, key, "/show/abc/", now=NOW)
        assert devdoor.ticket_owner(conn, TOKEN, tk, "/show/abc/", now=NOW).kind == "pass"


def test_pass_expires():
    value = devdoor.session_pass(TOKEN, now=NOW)
    ok = bool(re.fullmatch(r"wds_%d_[0-9a-f]{32}" % (int(NOW) + 86400), value))
    assert ok
    unused = sqlite3.connect(":memory:")                                     # 통과 쿠키는 표를 안 읽는다
    d = devdoor.who(unused, _hdr(value), now=NOW + 86399)
    assert d.kind == "pass"
    assert devdoor.who(unused, _hdr(value), now=NOW + 86400) is None
    assert devdoor.who(unused, _hdr(devdoor.session_pass(TOKEN + "x", now=NOW)), now=NOW) is None
    later = f"wds_{int(NOW) + 10 ** 7}_{value.rsplit('_', 1)[1]}"            # 만료만 늘린 것
    assert devdoor.who(unused, _hdr(later), now=NOW) is None
    unused.close()


def test_pass_without_token(monkeypatch):
    value = devdoor.session_pass(TOKEN, now=NOW)
    assert devdoor.session_pass("", now=NOW) == ""
    monkeypatch.setattr(auth, "_token_source", lambda: "")
    monkeypatch.setattr(config, "TOKEN_PATH", "/nonexistent/token")
    assert devdoor.who(None, _hdr(value), now=NOW) is None


def test_pass_reads_token_file_without_console(monkeypatch, tmp_path):
    """8100 은 토큰 원천을 묶지 않는다 — 파일을 읽는다."""
    path = tmp_path / "token"
    path.write_text(TOKEN + "\n", encoding="utf-8")
    monkeypatch.setattr(auth, "_token_source", None)
    monkeypatch.setattr(config, "TOKEN_PATH", str(path))
    value = devdoor.session_pass(TOKEN, now=NOW)
    assert devdoor.who(None, _hdr(value), now=NOW).kind == "pass"


# ── 쿠키와 경로 ────────────────────────────────────────────────────────────

def test_cookie(monkeypatch):
    monkeypatch.setattr(tlsserve, "plain_bind", lambda host, cert: False)
    assert devdoor.cookie("V") == f"wd_dev_{PORT}=V; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=34560000"
    assert devdoor.cookie("V", clear=True) == f"wd_dev_{PORT}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0"
    monkeypatch.setattr(tlsserve, "plain_bind", lambda host, cert: True)
    assert devdoor.cookie("V") == f"wd_dev_{PORT}=V; Path=/; HttpOnly; SameSite=Lax; Max-Age=34560000"


@pytest.mark.parametrize("path", [
    "/device", "/device?next=%2Fissues", "/favicon.ico", "/relay/up", "/assets/console-icon.svg", "/assets/icon-192.png",
    "/assets/msr.woff2",
])
def test_public_path(path):
    assert devdoor.public_path(path) is True


@pytest.mark.parametrize("path", [
    "/assets/shell.1.css", "/assets/manifest.1.webmanifest", "/assets/../issues", "/assets/x.png/..", "//issues",
    "/device/../issues", "/%61ssets/a.png", "/issues", "", "/", "/assets/", "/assets/a.png/", "//device", "/device/",
    "/assets/a%2e.png", "/assets/a.png%2F..", "/assets/a.PNG", "/assets/a.png\n", "/issues?/device", "/issues#/device",
    "/relay/upx", "http://host/device",
])
def test_private_path(path):
    assert devdoor.public_path(path) is False


@pytest.mark.parametrize("path", [
    "/api/app/link", "/api/app/push", "/api/app/rec/part", "/api/app/files/beat", "/api/tool/v1/now",
    "/api/tool/v1/phone-deletes?x=1",
])
def test_own_token_path(path):
    assert devdoor.own_token_path(path) is True


@pytest.mark.parametrize("path", [
    "/api/app/code", "/api/app/qr", "/api/app/code?x=1", "/api/app/code/", "/api/app/", "/api/tooltoken/list",
    "/api/app/../issues", "/api/app/link/..", "/api/app//code", "/api/app/c%6Fde", "//api/app/link", "/api/tool/v2/now",
    "/api/tool/v1/", "/api/tool/v1/../../issues", "/issues",
])
def test_not_own_token_path(path):
    assert devdoor.own_token_path(path) is False


@pytest.mark.parametrize("ua,want", [
    ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36",
     "Chrome · Android"),
    ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36", "Chrome · Linux"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36 Edg/140",
     "Edge · Windows"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0", "Firefox · Linux"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1",
     "Safari · iPhone"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
     "Safari · macOS"),
    ("Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 SamsungBrowser/27.0 Chrome/125 Mobile Safari/537.36",
     "Samsung Internet · Android"),
    ("curl/8.5.0", "기기"),
    ("", "기기"),
    (None, "기기"),
])
def test_default_label(ua, want):
    assert devdoor.default_label(ua) == want
