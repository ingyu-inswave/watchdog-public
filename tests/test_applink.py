"""모바일 앱에 폰 잇기(이슈 #20594 판 1 Task 3) — `applink` 의 코드·토큰·푸시 길·스위치·치운 알림."""
import datetime as dt
import hashlib
import re
import threading

import pytest

import applink
import retract
import tracker


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: ["webpush"])
    yield
    applink._CODES.clear()


def _phone(conn, label="폰", now=1000.0):
    code = applink.new_code(now)
    return applink.link(conn, code, label, now)


def _row(conn, token):
    return applink.who(conn, token)


# ── 코드 ─────────────────────────────────────────────────────────────────────────────────────

def test_code_shape():
    code = applink.new_code(100.0)
    assert re.fullmatch(r"[A-Z2-9]{8}", code)
    assert not set(code) & set("0O1IL")


def test_code_once_and_expires(conn):
    code = applink.new_code(100.0)
    assert applink.link(conn, code, "폰", 101.0) is not None
    assert applink.link(conn, code, "폰", 102.0) is None                    # 한 번 쓰면 사라진다
    old = applink.new_code(200.0)
    assert applink.link(conn, old, "폰", 261.0) is None                     # 61초 뒤
    fresh = applink.new_code(300.0)
    assert applink.link(conn, fresh, "폰", 359.0) is not None               # 59초 안은 된다


def test_code_limit_20_drops_oldest(conn):
    first = applink.new_code(100.0)
    for i in range(19):
        applink.new_code(100.0 + i * 0.01)
    assert first in applink._CODES                                           # 스무 개째까지는 산다
    applink.new_code(101.0)                                                  # 21번째
    assert len(applink._CODES) == 20
    assert applink.link(conn, first, "폰", 101.0) is None


def test_expired_codes_do_not_hold_slots(conn):
    for i in range(20):
        applink.new_code(100.0)
    kept = applink.new_code(200.0)                                           # 앞 스무 개는 지났다
    assert applink._CODES.keys() == {kept}


def test_wrong_code_is_none(conn):
    applink.new_code(100.0)
    assert applink.link(conn, "AAAAAAAA", "폰", 101.0) is None
    assert applink.link(conn, "", "폰", 101.0) is None
    assert applink.link(conn, None, "폰", 101.0) is None


def test_code_input_is_forgiving_about_case_and_space(conn):
    code = applink.new_code(100.0)
    assert applink.link(conn, f" {code.lower()} ", "폰", 101.0) is not None


# ── link ─────────────────────────────────────────────────────────────────────────────────────

def test_link_returns_contract(conn):
    out = _phone(conn, "내 폰")
    assert set(out) == {"v", "token", "key", "console_id", "name", "webpush"}
    assert out["v"] == 1
    assert out["token"].startswith("wdp_")
    assert len(out["key"]) == 43
    assert re.fullmatch(r"[0-9a-f]{16}", out["console_id"])
    assert out["console_id"] == applink.console_id(conn)
    assert isinstance(out["name"], str) and out["name"]
    assert out["webpush"] is True
    r = conn.execute("SELECT * FROM app_phone").fetchone()
    assert r["label"] == "내 폰" and r["seal_key"] == out["key"]
    assert r["hash"] == hashlib.sha256(out["token"].encode()).hexdigest()


def test_link_does_not_store_token_plain(conn):
    out = _phone(conn)
    for r in conn.execute("SELECT * FROM app_phone"):
        assert out["token"] not in [str(v) for v in tuple(r)]


def test_link_webpush_false_when_sink_off(conn, monkeypatch):
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: ["ntfy"])
    assert _phone(conn)["webpush"] is False


def test_link_label_cleaned(conn):
    out = _phone(conn, "  A\nB\x00" + "가" * 100)
    got = conn.execute("SELECT label FROM app_phone").fetchone()["label"]
    assert "\n" not in got and "\x00" not in got and len(got) <= applink.LABEL_MAX
    assert got.startswith("AB가")
    assert out["token"]
    out2 = _phone(conn, "   ")
    assert out2["token"]
    assert conn.execute("SELECT label FROM app_phone ORDER BY id DESC").fetchone()["label"] == applink.LABEL_DEFAULT


def test_two_links_give_different_tokens_and_keys(conn):
    a, b = _phone(conn), _phone(conn)
    assert a["token"] != b["token"] and a["key"] != b["key"]


# ── console_id ───────────────────────────────────────────────────────────────────────────────

def test_console_id_stable(conn):
    a = applink.console_id(conn)
    assert re.fullmatch(r"[0-9a-f]{16}", a)
    assert applink.console_id(conn) == a
    assert tracker.setting_get(conn, "app.console_id") == a


def test_console_id_concurrent_connections_agree():
    got, errs = [], []
    gate = threading.Barrier(6)

    def run():
        c = tracker.connect()
        try:
            gate.wait()
            got.append(applink.console_id(c))
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            c.close()

    ts = [threading.Thread(target=run) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and len(got) == 6 and len(set(got)) == 1


# ── who · off ────────────────────────────────────────────────────────────────────────────────

def test_who_finds_live_phone(conn):
    out = _phone(conn)
    r = applink.who(conn, out["token"])
    assert r is not None and r["label"] == "폰"
    assert applink.who(conn, out["token"] + "x") is None


def test_who_off(conn):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    assert applink.off(conn, pid) is True
    assert applink.who(conn, out["token"]) is None                           # 끊은 폰
    assert applink.off(conn, pid) is False                                   # 두 번째는 할 게 없다


def test_who_wrong_prefix_does_not_touch_db():
    class Boom:
        def execute(self, *a, **k):
            raise AssertionError("DB 를 만졌다")
    for raw in ("", None, "wdt_abc", "shared-token", "Bearer wdp_x"):
        assert applink.who(Boom(), raw) is None


def test_who_writes_last_at_once_per_minute(conn):
    out = _phone(conn)
    applink.who(conn, out["token"])
    first = conn.execute("SELECT last_at FROM app_phone").fetchone()["last_at"]
    assert first
    conn.execute("UPDATE app_phone SET last_at='2001-01-01T00:00:00'")
    applink.who(conn, out["token"])
    assert conn.execute("SELECT last_at FROM app_phone").fetchone()["last_at"] != "2001-01-01T00:00:00"
    mark = (dt.datetime.now() - dt.timedelta(seconds=10)).isoformat(timespec="seconds")
    conn.execute("UPDATE app_phone SET last_at=?", (mark,))
    applink.who(conn, out["token"])
    assert conn.execute("SELECT last_at FROM app_phone").fetchone()["last_at"] == mark


def test_off_clears_permit_and_key(conn):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example/x", "wdn_abc")
    assert applink.off(conn, pid)
    r = conn.execute("SELECT * FROM app_phone WHERE id=?", (pid,)).fetchone()
    assert r["permit"] == "" and r["seal_key"] == "" and r["off_at"]


# ── 푸시 길 ──────────────────────────────────────────────────────────────────────────────────

def test_switch_follows_targets(conn):
    assert applink.sync_switch(conn) is None
    assert tracker.setting_get(conn, "app.push") == ""
    a, b = _phone(conn), _phone(conn)
    ida, idb = (applink.who(conn, x["token"])["id"] for x in (a, b))
    applink.set_push(conn, ida, "https://t.example", "wdn_a")
    assert tracker.setting_get(conn, "app.push") == "1"
    applink.set_push(conn, idb, "https://t.example", "wdn_b")
    applink.off(conn, ida)
    assert tracker.setting_get(conn, "app.push") == "1"                      # 한 대가 남았다
    applink.off(conn, idb)
    assert tracker.setting_get(conn, "app.push") == ""                       # 마지막 폰을 끊었다


def test_first_phone_sets_the_clear_start(conn):
    """첫 폰이 서면 거두기 시작점이 선다 — 이은 직후 온 알림도 PC 에서 답하면 거둬진다. 있던 시작점은 안 건드린다."""
    conn.execute("INSERT INTO notification(at,kind,title,sent) VALUES('2026-12-21T10:00:00','decision','옛 알림',1)")
    old = conn.execute("SELECT MAX(id) FROM notification").fetchone()[0]
    applink.sync_switch(conn)
    assert tracker.setting_get(conn, retract.FROM_KEY, "") == ""              # 폰이 없으면 안 적는다
    pid = applink.who(conn, _phone(conn)["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert tracker.setting_get(conn, retract.FROM_KEY, "") == str(old)
    conn.execute("INSERT INTO notification(at,kind,title,sent) VALUES('2026-12-21T10:01:00','decision','새 알림',1)")
    applink.set_push(conn, pid, "https://t.example", "wdn_b")
    assert tracker.setting_get(conn, retract.FROM_KEY, "") == str(old)


def test_switch_off_when_only_target_is_dead(conn):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    conn.execute("UPDATE app_phone SET push_err='gone'")
    applink.sync_switch(conn)
    assert tracker.setting_get(conn, "app.push") == ""


# ── 콘솔 표지 파일(`app-console-id`) — 이 DB 가 이 PC 의 관제소 것임을 DB 밖에서 보증한다 ─────────

def test_set_push_writes_the_marker_outside_the_db(conn):
    """푸시 길을 적으면 이 관제소의 이름표를 DB 밖 파일에 적는다(600) — DB 만 옮겨 오면 이 파일이 없다."""
    import os
    import stat
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    assert not os.path.exists(applink.marker_path()) and not applink.marker_ok(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    path = applink.marker_path()
    assert open(path, encoding="utf-8").read().strip() == applink.console_id(conn) == out["console_id"]
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert applink.marker_ok(conn)
    assert [f for f in os.listdir(os.path.dirname(path)) if f.startswith(os.path.basename(path)) and f != os.path.basename(path)] == []   # 임시 파일을 안 남긴다


def test_marker_must_equal_the_db_console_id(conn):
    import os
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    os.remove(applink.marker_path())
    assert not applink.marker_ok(conn)                                          # 파일이 없다
    with open(applink.marker_path(), "w", encoding="utf-8") as f:
        f.write("0123456789abcdef\n")
    assert not applink.marker_ok(conn)                                          # 다른 관제소의 것
    applink.set_push(conn, pid, "https://t.example", "wdn_b")                   # 다시 이으면 이 관제소 것으로 다시 쓴다
    assert applink.marker_ok(conn)


def test_set_push_on_a_switched_off_phone_leaves_the_marker_alone(conn):
    import os
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.off(conn, pid)
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert not os.path.exists(applink.marker_path())


def test_marker_write_failure_leaves_the_db_untouched(conn, monkeypatch):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]

    def full(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(applink.os, "replace", full)
    with pytest.raises(OSError):
        applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert conn.execute("SELECT permit FROM app_phone").fetchone()["permit"] == ""     # 표지 없이 허가증만 앞서 나가지 않는다


def test_set_push_clears_error_and_revives(conn):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    conn.execute("UPDATE app_phone SET push_err='gone'")
    assert applink.push_targets(conn) == []
    applink.set_push(conn, pid, "https://t.example", "wdn_new")
    r = conn.execute("SELECT * FROM app_phone").fetchone()
    assert r["push_err"] == "" and r["permit"] == "wdn_new" and r["push_at"]
    assert [x["id"] for x in applink.push_targets(conn)] == [pid]
    assert tracker.setting_get(conn, "app.push") == "1"


def test_set_push_ignores_off_phone(conn):
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.off(conn, pid)
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert conn.execute("SELECT permit FROM app_phone").fetchone()["permit"] == ""
    assert tracker.setting_get(conn, "app.push") == ""


def test_push_targets_filters(conn):
    a, b, c, d = (_phone(conn, f"p{i}") for i in range(4))
    ids = [applink.who(conn, x["token"])["id"] for x in (a, b, c, d)]
    applink.set_push(conn, ids[0], "https://t.example", "wdn_a")
    applink.set_push(conn, ids[1], "https://t.example", "wdn_b")
    applink.set_push(conn, ids[2], "https://t.example", "wdn_c")             # c 는 끊는다
    applink.off(conn, ids[2])
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (ids[1],))
    conn.execute("UPDATE app_phone SET push_err='net' WHERE id=?", (ids[0],))  # 잠깐 안 닿음은 그대로 대상
    assert [x["id"] for x in applink.push_targets(conn)] == [ids[0]]         # d 는 허가증이 없다


def test_phones_view_has_no_secrets(conn):
    a, b, c = _phone(conn, "a"), _phone(conn, "b"), _phone(conn, "c")
    ida, idb, idc = (applink.who(conn, x["token"])["id"] for x in (a, b, c))
    applink.set_push(conn, ida, "https://t.example", "wdn_secret_a")
    applink.set_push(conn, idb, "https://t.example", "wdn_secret_b")
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (idb,))
    applink.off(conn, idc)
    got = applink.phones(conn)
    assert [p["label"] for p in got] == ["a", "b"]                           # 끊은 폰은 안 낸다
    assert [p["push"] for p in got] == ["on", "dead"]
    assert got[1]["push_err"] == "gone"
    assert {"id", "label", "created", "last_at", "push", "push_at"} <= set(got[0])
    flat = repr(got)
    for secret in (a["token"], a["key"], b["key"], "wdn_secret_a", "wdn_secret_b"):
        assert secret not in flat
    assert "hash" not in got[0] and "seal_key" not in got[0] and "permit" not in got[0]


def test_phones_push_none_without_permit(conn):
    _phone(conn)
    assert applink.phones(conn)[0]["push"] == "none"


# ── 치운 알림 ────────────────────────────────────────────────────────────────────────────────

def _at(minutes=0):
    return (dt.datetime.now() + dt.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def test_seen_keeps_latest_per_tag(conn):
    t1, t2 = _at(-10), _at(-5)
    assert applink.seen(conn, [{"tag": "n5", "how": "click", "at": t2}, {"tag": "n5", "how": "close", "at": t1}]) == 2
    r = conn.execute("SELECT * FROM app_seen WHERE tag='n5'").fetchone()
    assert (r["how"], r["at"]) == ("click", t2)
    applink.seen(conn, [{"tag": "n5", "how": "close", "at": _at(-1)}])
    r = conn.execute("SELECT * FROM app_seen WHERE tag='n5'").fetchone()
    assert r["how"] == "close"
    applink.seen(conn, [{"tag": "n5", "how": "click", "at": _at(-20)}])    # 더 이른 값은 못 이긴다
    assert conn.execute("SELECT how FROM app_seen WHERE tag='n5'").fetchone()["how"] == "close"


def test_seen_validates(conn):
    good = ["n5", "i5", "wd.dec.7", "wd.talk.7", "wd.chat.7", "wd.acct"]
    bad = ["x5", "n", "n5x", "wd.dec.", "wd.foo.7", "wd.acct.1", "N5", "n5\n", "", "../n5"]
    items = [{"tag": t, "how": "click", "at": _at(-1)} for t in good + bad]
    items += [{"tag": "n9", "how": "swipe", "at": _at(-1)}, {"tag": "n9", "how": "click", "at": "어제"},
              {"tag": "n9", "how": "click"}, "n9", {"tag": 5, "how": "click", "at": _at(-1)}]
    assert applink.seen(conn, items) == len(good)
    assert sorted(r["tag"] for r in conn.execute("SELECT tag FROM app_seen")) == sorted(good)


def test_seen_clamps_future_and_normalizes_time(conn):
    applink.seen(conn, [{"tag": "n1", "how": "click", "at": _at(60)}])
    at = dt.datetime.fromisoformat(conn.execute("SELECT at FROM app_seen").fetchone()["at"])
    assert at <= dt.datetime.now() + dt.timedelta(seconds=2)                 # 5분 넘게 앞은 지금으로
    applink.seen(conn, [{"tag": "n2", "how": "click", "at": _at(3)}])        # 5분 안은 그대로
    at = dt.datetime.fromisoformat(conn.execute("SELECT at FROM app_seen WHERE tag='n2'").fetchone()["at"])
    assert at > dt.datetime.now() + dt.timedelta(minutes=2)
    utc = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)           # 옵셋 있는 값은 지역 시각으로
    applink.seen(conn, [{"tag": "n3", "how": "close", "at": utc.isoformat(timespec="seconds").replace("+00:00", "Z")}])
    at = dt.datetime.fromisoformat(conn.execute("SELECT at FROM app_seen WHERE tag='n3'").fetchone()["at"])
    assert at.tzinfo is None and abs((dt.datetime.now() - at).total_seconds() - 3600) < 5


def test_seen_prunes_old_rows(conn):
    old = (dt.datetime.now() - dt.timedelta(days=applink.SEEN_KEEP_DAYS + 1)).isoformat(timespec="seconds")
    conn.execute("INSERT INTO app_seen(tag,how,at) VALUES('n1','click',?)", (old,))
    conn.commit()
    applink.seen(conn, [{"tag": "n2", "how": "click", "at": _at(-1)}])
    assert [r["tag"] for r in conn.execute("SELECT tag FROM app_seen")] == ["n2"]


# ── 리뷰 1회차 ───────────────────────────────────────────────────────────────────────────────

class _Hooked:
    """연결 대리 — 문장 `n` 번째를 돌린 직후 `fire()` 를 한 번 부른다(다른 연결의 끼어들기를 그 자리에 심는다)."""

    def __init__(self, real, n, fire):
        self._real, self._n, self._fire, self._seen = real, n, fire, 0

    def execute(self, *a, **k):
        cur = self._real.execute(*a, **k)
        self._seen += 1
        if self._seen == self._n:
            self._fire()
        return cur

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.mark.parametrize("pos", [1, 2, 3, 4])
def test_switch_survives_interleaved_connection(conn, pos):
    """off(A) 와 set_push(B) 가 두 연결에서 어떤 문장 사이에 끼어도 끝나면 `app.push` 가 보낼 폰 유무와 같다."""
    a, b = _phone(conn, "a"), _phone(conn, "b")
    ida, idb = (applink.who(conn, x["token"])["id"] for x in (a, b))
    applink.set_push(conn, ida, "https://t.example", "wdn_a")
    fired = []

    def run_b():
        other = tracker.connect()          # 연결은 그 스레드 것이다
        try:
            applink.set_push(other, idb, "https://t.example", "wdn_b")
        finally:
            other.close()

    th = threading.Thread(target=run_b)

    def fire():
        fired.append(1)
        th.start()
        th.join(0.3)          # 한 트랜잭션이면 여기서 막혀 있고, 나뉘어 있으면 이미 끝났다

    applink.off(_Hooked(conn, pos, fire), ida)
    if fired:
        th.join(20)
    else:                      # 이 위치엔 문장이 없었다 — 끼어들기 없이 직렬로
        run_b()
    c = tracker.connect()
    try:
        want = "1" if applink.push_targets(c) else ""
        assert [x["id"] for x in applink.push_targets(c)] == [idb]
        assert tracker.setting_get(c, "app.push") == want == "1"
    finally:
        c.close()


def test_switch_and_row_commit_together(conn, monkeypatch):
    """스위치를 쓰다 실패하면 폰 행 고침도 남지 않는다 — 잠긴 DB 가 행만 고치고 스위치를 못 쓴 채 끝나지 않게."""
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")

    class Boom(_Hooked):
        def execute(self, sql, *a, **k):
            if "app.push" in sql:
                raise tracker.sqlite3.OperationalError("database is locked")
            return super().execute(sql, *a, **k)

    wrapped = Boom(conn, 0, lambda: None)
    with pytest.raises(tracker.sqlite3.OperationalError):
        applink.off(wrapped, pid)
    conn.rollback()
    c = tracker.connect()
    try:
        assert c.execute("SELECT off_at FROM app_phone").fetchone()["off_at"] == ""
        assert tracker.setting_get(c, "app.push") == "1"
    finally:
        c.close()


def test_switch_predicate_is_shared():
    """보낼 폰의 조건은 한 상수 — `push_targets` 와 스위치가 갈라지지 않게."""
    assert applink.TARGET_WHERE in applink._SWITCH_SQL
    import inspect
    assert "TARGET_WHERE" in inspect.getsource(applink.push_targets)


def test_label_with_lone_surrogate_does_not_burn_code(conn):
    code = applink.new_code(100.0)
    out = applink.link(conn, code, "a\ud800b\x00c", 101.0)
    assert out is not None
    assert conn.execute("SELECT label FROM app_phone").fetchone()["label"] == "abc"


def test_surrogate_inputs_do_not_raise(conn):
    out = _phone(conn)
    assert applink.who(conn, "wdp_\ud800") is None
    items = [{"tag": "n5\ud800", "how": "click", "at": _at(-1)}, {"tag": "n6", "how": "click", "at": "2020\ud800"},
             {"tag": "n7", "how": "cl\ud800ick", "at": _at(-1)}, {"tag": "n8", "how": "click", "at": _at(-1)}]
    assert applink.seen(conn, items) == 1
    assert out["token"]


def test_seen_tag_is_ascii_only(conn):
    assert applink.seen(conn, [{"tag": "n\u0665", "how": "click", "at": _at(-1)}]) == 0


def test_seen_overflowing_time_is_skipped_not_fatal(conn):
    items = [{"tag": "n1", "how": "click", "at": "0001-01-01T00:00:00+23:00"},
             {"tag": "n2", "how": "click", "at": "9999-12-31T23:59:59-23:00"},
             {"tag": "n3", "how": "click", "at": _at(-1)}]
    n = applink.seen(conn, items)
    tags = sorted(r["tag"] for r in conn.execute("SELECT tag FROM app_seen"))
    assert "n3" in tags and n >= 1
    assert "n1" not in tags


def test_link_db_failure_keeps_code_usable(conn, monkeypatch):
    code = applink.new_code(100.0)
    exp = applink._CODES[code]

    class Boom(_Hooked):
        def execute(self, sql, *a, **k):
            if "INSERT INTO app_phone" in sql:
                raise tracker.sqlite3.OperationalError("database is locked")
            return super().execute(sql, *a, **k)

    with pytest.raises(tracker.sqlite3.OperationalError):
        applink.link(Boom(conn, 0, lambda: None), code, "폰", 101.0)
    assert applink._CODES.get(code) == exp                      # 원래 만료 그대로 돌려놨다
    assert applink.link(conn, code, "폰", 102.0) is not None
    assert applink.link(conn, code, "폰", 103.0) is None


def test_link_console_id_before_phone_insert(conn):
    seen_sql = []

    class Spy(_Hooked):
        def execute(self, sql, *a, **k):
            seen_sql.append(sql)
            return super().execute(sql, *a, **k)

    code = applink.new_code(100.0)
    applink.link(Spy(conn, 0, lambda: None), code, "폰", 101.0)
    ins = next(i for i, s in enumerate(seen_sql) if "INSERT INTO app_phone" in s)
    assert any("app.console_id" in s for s in seen_sql[:ins])


def test_two_threads_one_code_exactly_one_wins():
    code = applink.new_code()
    gate, out = threading.Barrier(2), []

    def run():
        c = tracker.connect()
        try:
            gate.wait()
            out.append(applink.link(c, code, "폰") is not None)
        finally:
            c.close()

    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == [False, True]


@pytest.mark.parametrize("act", ["off", "set_push"])
def test_switch_failure_rolls_back_by_itself(conn, act):
    """스위치 쓰기가 지면 부르는 쪽이 되돌리지 않아도 행 고침이 남지 않고, 연결은 트랜잭션 밖으로 나온다."""
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")

    class Boom(_Hooked):
        def execute(self, sql, *a, **k):
            if "app.push" in sql:
                raise tracker.sqlite3.OperationalError("database is locked")
            return super().execute(sql, *a, **k)

    wrapped = Boom(conn, 0, lambda: None)
    with pytest.raises(tracker.sqlite3.OperationalError):
        applink.off(wrapped, pid) if act == "off" else applink.set_push(wrapped, pid, "https://t.example", "wdn_b")
    assert conn.in_transaction is False
    r = conn.execute("SELECT off_at, permit FROM app_phone").fetchone()
    assert (r["off_at"], r["permit"]) == ("", "wdn_a")


@pytest.mark.parametrize("where", ["host", "sinks"])
def test_link_answer_parts_fail_before_commit(conn, monkeypatch, where):
    """답에 실을 PC 이름·발송처를 못 읽으면 폰 행이 남지 않고 코드도 산다 — 토큰을 못 받은 폰이 이어진 채 남지 않게."""
    def boom(*a, **k):
        raise OSError("x")

    code = applink.new_code(100.0)
    with monkeypatch.context() as m:
        m.setattr(applink.socket, "gethostname", boom) if where == "host" else m.setattr(applink.notify, "enabled_sinks", boom)
        with pytest.raises(OSError):
            applink.link(conn, code, "폰", 101.0)
    assert conn.execute("SELECT COUNT(*) FROM app_phone").fetchone()[0] == 0
    assert applink.link(conn, code, "폰", 102.0) is not None
