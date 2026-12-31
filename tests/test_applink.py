"""모바일 앱에 폰 잇기(이슈 #20594 판 1 Task 3) — `applink` 의 코드·토큰·푸시 길·스위치·치운 알림."""
import datetime as dt
import hashlib
import re
import threading

import pytest

import applink
import fcm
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


def test_marker_must_equal_the_db_console_id(conn, monkeypatch):
    import os
    monkeypatch.setattr(applink.teamapi, "LIVE_DB", tracker.DB_PATH)                # 이 DB 가 상태 뿌리 자신의 DB 다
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


def test_copy_console_does_not_overwrite_the_live_consoles_marker(conn, monkeypatch):
    """상태 뿌리를 산 콘솔과 함께 쓰는 사본 콘솔(다른 DB 파일)이 `set_push` 로 산 콘솔의 표지를 제 이름표로 덮으면 산 콘솔이 `relink` 로 멎는다."""
    import os
    live = "0123456789abcdef"
    monkeypatch.setattr(applink.teamapi, "LIVE_DB", os.path.join(os.path.dirname(tracker.DB_PATH), "live-tracker.db"))
    open(applink.teamapi.LIVE_DB, "w").close()                                         # 산 콘솔의 DB 파일이 이 상태 뿌리에 실제로 있다
    os.makedirs(os.path.dirname(applink.marker_path()), exist_ok=True)
    with open(applink.marker_path(), "w", encoding="utf-8") as f:
        f.write(live + "\n")
    out = _phone(conn)
    assert out["console_id"] != live
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert open(applink.marker_path(), encoding="utf-8").read().strip() == live        # 산 콘솔의 표지는 그대로
    assert conn.execute("SELECT permit FROM app_phone").fetchone()["permit"] == "wdn_a"  # 사본의 DB 는 제 일을 한다
    assert not applink.marker_ok(conn)                                                 # 사본은 표지가 제 것이 아니라 알림을 안 보낸다


def test_stale_marker_in_an_isolated_root_is_replaced(conn, monkeypatch):
    """운영 DB 파일이 없는 상태 뿌리(격리된 곳)에는 지킬 산 콘솔이 없다 — 묵은 다른 이름표는 새 표지로 바뀐다."""
    import os
    monkeypatch.setattr(applink.teamapi, "LIVE_DB", os.path.join(os.path.dirname(tracker.DB_PATH), "no-live-tracker.db"))
    assert not os.path.exists(applink.teamapi.LIVE_DB)
    os.makedirs(os.path.dirname(applink.marker_path()), exist_ok=True)
    with open(applink.marker_path(), "w", encoding="utf-8") as f:
        f.write("fedcba9876543210\n")
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert open(applink.marker_path(), encoding="utf-8").read().strip() == out["console_id"]
    assert applink.marker_ok(conn)


def test_copy_console_may_write_the_marker_when_there_is_none_or_it_is_its_own(conn, monkeypatch):
    import os
    monkeypatch.setattr(applink.teamapi, "LIVE_DB", os.path.join(os.path.dirname(tracker.DB_PATH), "live-tracker.db"))
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.set_push(conn, pid, "https://t.example", "wdn_a")                           # 표지가 없다 — 처음 쓴다
    assert applink.marker_ok(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_b")                           # 제 이름표가 이미 적혀 있다 — 같은 글을 다시 쓴다
    assert applink.marker_ok(conn)


def test_set_push_on_a_switched_off_phone_leaves_the_marker_alone(conn):
    import os
    out = _phone(conn)
    pid = applink.who(conn, out["token"])["id"]
    applink.off(conn, pid)
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    assert not os.path.exists(applink.marker_path())


def _push_errs(conn):
    return {r["label"]: r["push_err"] for r in conn.execute("SELECT label, push_err FROM app_phone")}


def _routed(conn, label, server="", permit="", addr=""):
    pid = applink.who(conn, _phone(conn, label)["token"])["id"]
    applink.set_push(conn, pid, server, permit, addr)
    return pid


def test_a_new_marker_holds_every_other_phone_until_it_registers_again(conn):
    """DB 를 복사한 콘솔에서 폰 하나를 이으면 표지가 새로 쓰인다 — 복사된 다른 산 폰이 그 표지로 곧바로 울리지 않게 `held` 로 붙든다."""
    import os
    a = _routed(conn, "a", "https://t.example", "wdn_a", "addr-a")
    b = _routed(conn, "b", addr="addr-b")
    dead = _routed(conn, "dead", addr="addr-d")
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (dead,))
    bare = _phone(conn, "bare")                                                 # 길이 없는 폰
    off = _routed(conn, "off", addr="addr-o")
    applink.off(conn, off)
    conn.commit()
    os.remove(applink.marker_path())                                            # DB 만 옮겨 와 표지가 없다
    new = _routed(conn, "new", addr="addr-n")
    assert applink.marker_ok(conn)
    assert _push_errs(conn) == {"a": "held", "b": "held", "dead": "gone", "bare": "", "off": "", "new": ""}
    assert {r["id"] for r in applink.push_targets(conn)} >= {a, b, new}         # 붙든 폰도 보낼 대상이다(`apppush._routes` 가 거른다)
    applink.set_push(conn, a, "https://t.example", "wdn_a", "addr-a")           # 폰이 앱을 열어 다시 알리면 풀린다
    assert _push_errs(conn)["a"] == "" and _push_errs(conn)["b"] == "held"
    assert bare


def test_a_matching_marker_changes_nothing_for_the_other_phones(conn):
    a = _routed(conn, "a", addr="addr-a")
    conn.execute("UPDATE app_phone SET push_err='limit' WHERE id=?", (a,))
    conn.commit()
    assert applink.marker_ok(conn)
    _routed(conn, "b", addr="addr-b")
    assert _push_errs(conn) == {"a": "limit", "b": ""}


def test_the_first_ever_link_has_no_other_phones_to_hold(conn):
    _routed(conn, "a", addr="addr-a")
    assert _push_errs(conn) == {"a": ""}
    _routed(conn, "b", addr="addr-b")                                           # 표지는 이미 있다
    assert _push_errs(conn) == {"a": "", "b": ""}


def test_a_refused_marker_write_holds_nobody(conn, monkeypatch):
    """산 콘솔의 표지를 덮지 않은 사본 콘솔은 표지를 안 썼으니 다른 폰을 붙들 까닭이 없다."""
    import os
    monkeypatch.setattr(applink.teamapi, "LIVE_DB", os.path.join(os.path.dirname(tracker.DB_PATH), "live-tracker.db"))
    open(applink.teamapi.LIVE_DB, "w").close()
    os.makedirs(os.path.dirname(applink.marker_path()), exist_ok=True)
    with open(applink.marker_path(), "w", encoding="utf-8") as f:
        f.write("0123456789abcdef\n")
    a = _routed(conn, "a", addr="addr-a")
    conn.execute("UPDATE app_phone SET push_err='' WHERE id=?", (a,))
    conn.commit()
    _routed(conn, "b", addr="addr-b")
    assert _push_errs(conn) == {"a": "", "b": ""} and not applink.marker_ok(conn)


def test_marker_write_failure_cannot_make_other_phones_reachable(conn, monkeypatch):
    """DB 를 먼저 고치고 표지를 나중에 쓴다 — 표지를 못 쓰면 예외가 오르고, 붙든 폰은 그대로 붙들려 있다(표지가 안 맞아 어느 길도 안 나간다)."""
    import os
    _routed(conn, "a", addr="addr-a")
    os.remove(applink.marker_path())
    pid = applink.who(conn, _phone(conn, "b")["token"])["id"]

    def full(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(applink.os, "replace", full)
    with pytest.raises(OSError):
        applink.set_push(conn, pid, "https://t.example", "wdn_b")
    assert not applink.marker_ok(conn) and _push_errs(conn)["a"] == "held"


def test_db_failure_leaves_the_marker_unwritten(conn, monkeypatch):
    """행 고침이 못 끝나면 표지도 안 쓴다 — 다른 폰이 붙들리지 않은 채 표지만 맞아 울리는 일이 없다."""
    import os
    _routed(conn, "a", addr="addr-a")
    os.remove(applink.marker_path())
    pid = applink.who(conn, _phone(conn, "b")["token"])["id"]

    def boom(c):
        raise RuntimeError("db")

    monkeypatch.setattr(applink, "_write_switch", boom)
    with pytest.raises(RuntimeError):
        applink.set_push(conn, pid, "https://t.example", "wdn_b")
    assert not os.path.exists(applink.marker_path()) and _push_errs(conn)["a"] == ""


def test_push_results_never_overwrite_a_held_phone(conn):
    """붙든 폰(`held`)의 행은 늦게 온 결과(성공이든 실패든)가 덮지 않는다 — 폰이 앱을 열어야 풀린다."""
    pid = _routed(conn, "a", "https://t.example", "wdn_a", "addr-a")
    conn.execute("UPDATE app_phone SET push_err='held' WHERE id=?", (pid,))
    conn.commit()
    for word in ("", "net", "limit", "gone", "relink"):
        applink.push_results(conn, [(pid, "wdn_a", "addr-a", word)])
        assert _push_errs(conn)["a"] == "held"
    assert len(applink.push_targets(conn)) == 1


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
    good = ["n5", "i5", "wd.dec.7", "wd.talk.7", "wd.chat.7", "wd.acct", "wd.watch"]
    bad = ["x5", "n", "n5x", "wd.dec.", "wd.foo.7", "wd.acct.1", "wd.watch.1", "N5", "n5\n", "", "../n5"]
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


# ── 직접 잇기 문과 폰의 길 둘(이슈 #20594 판 2 Task 2) ─────────────────────────────────────────

class _Sender:
    """`fcm.Sender` 대역 — 키가 있나만 묻는다."""

    def __init__(self, ready):
        self._ready = ready

    def ready(self):
        return self._ready


def _route(conn, pid):
    r = conn.execute("SELECT server, permit, addr, push_err FROM app_phone WHERE id=?", (pid,)).fetchone()
    return r["server"], r["permit"], r["addr"], r["push_err"]


def _one_phone(conn):
    return applink.who(conn, _phone(conn)["token"])["id"]


def test_set_push_writes_all_three_and_blank_clears(conn):
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="fcm-A_b:1")                                     # 주소만
    assert _route(conn, pid) == ("", "", "fcm-A_b:1", "")
    assert [x["id"] for x in applink.push_targets(conn)] == [pid]                       # 주소만 있어도 보낼 폰이다
    assert tracker.setting_get(conn, "app.push") == "1"
    applink.set_push(conn, pid, "https://t.example", "wdn_a")                           # 서버·허가증만 — 빠진 주소는 지운다
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "", "")
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-x")                  # 셋 다
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "fcm-x", "")
    applink.set_push(conn, pid)                                                         # 모두 지우기
    assert _route(conn, pid) == ("", "", "", "")
    assert applink.push_targets(conn) == [] and tracker.setting_get(conn, "app.push") == ""


def test_set_push_clears_error_for_addr_route_too(conn):
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="fcm-old")
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (pid,))
    assert applink.push_targets(conn) == []
    applink.set_push(conn, pid, addr="fcm-new")
    assert [x["id"] for x in applink.push_targets(conn)] == [pid] and _route(conn, pid)[3] == ""


def test_off_clears_addr(conn):
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-secret-addr")
    assert applink.off(conn, pid)
    assert _route(conn, pid)[:3] == ("https://t.example", "", "")                         # 주소·허가증은 비고 서버 주소는 비밀이 아니다
    assert tracker.setting_get(conn, "app.push") == ""


def test_phones_way_and_no_addr_in_view(conn, monkeypatch):
    a, b, c = (_one_phone(conn) for _ in range(3))
    applink.set_push(conn, a, addr="fcm-secret-addr-a")
    applink.set_push(conn, b, "https://t.example", "wdn_b")
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    got = applink.phones(conn)
    assert [p["way"] for p in got] == ["own", "server", ""]
    assert "fcm-secret-addr-a" not in repr(got) and "addr" not in got[0]
    monkeypatch.setattr(applink, "SENDER", _Sender(False))                              # 키가 없으면 주소만 있는 폰은 「직접」이 아니다
    assert [p["way"] for p in applink.phones(conn)] == ["", "server", ""]
    applink.set_push(conn, c, "https://t.example", "wdn_c", "fcm-c")                    # 둘 다 있고 키가 있으면 직접이 앞선다
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    assert applink.phones(conn)[2]["way"] == "own"


def test_own_push_is_the_sender_ready(monkeypatch):
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    assert applink.own_push() is True
    monkeypatch.setattr(applink, "SENDER", _Sender(False))
    assert applink.own_push() is False


def test_late_result_of_old_route_is_dropped(conn):
    """보내는 사이 길이 바뀌면 옛 길에서 온 결과는 새 길의 폰 행에 적지 않는다 — 허가증도 주소도 짝으로 본다."""
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-1")
    old = (pid, "wdn_a", "fcm-1", "gone")
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-2")                  # 주소만 바뀜
    applink.push_results(conn, [old])
    conn.commit()
    assert _route(conn, pid)[3] == "" and [x["id"] for x in applink.push_targets(conn)] == [pid]
    applink.set_push(conn, pid, addr="fcm-2")                                           # 허가증이 빠짐
    applink.push_results(conn, [(pid, "wdn_a", "fcm-2", "net")])
    conn.commit()
    assert _route(conn, pid)[3] == ""
    applink.push_results(conn, [(pid, "", "fcm-2", "gone")])                            # 지금 길의 결과는 적힌다
    conn.commit()
    assert _route(conn, pid)[3] == "gone" and applink.push_targets(conn) == []
    assert tracker.setting_get(conn, "app.push") == ""


def _kill(conn, pid, permit="", addr="fcm-1", word="gone"):
    applink.push_results(conn, [(pid, permit, addr, word, True)])
    conn.commit()


def test_dead_addr_offered_again_is_told_and_not_revived(conn):
    """주소뿐인 폰 — 새 주소를 받을 줄 아는 앱(`renew`)이 죽은 그 주소를 다시 알리면 참을 내고 죽은 채로 둔다. 다른 주소는 산다."""
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="fcm-1")
    _kill(conn, pid)
    assert _route(conn, pid)[2:] == (fcm.dead_mark("fcm-1"), "gone")                   # 글자 그대로는 안 남는다
    for _ in range(2):
        assert applink.set_push(conn, pid, addr="fcm-1", renew=True) is True
        assert _route(conn, pid)[2:] == (fcm.dead_mark("fcm-1"), "gone")
        assert applink.push_targets(conn) == [] and tracker.setting_get(conn, "app.push") == ""
        assert applink.phones(conn)[0]["push"] == "dead"
    assert applink.set_push(conn, pid, addr="fcm-2", renew=True) is False
    assert _route(conn, pid)[2:] == ("fcm-2", "") and tracker.setting_get(conn, "app.push") == "1"


def test_dead_row_of_the_former_version_is_told_at_the_first_open(conn):
    """앞 판은 `push_err='gone'` 만 적고 주소는 글자 그대로 두었다 — 그 행도 한 번 열면 죽었다고 답하고 표지로 바꾼다. 산 행과 다른 주소는 그대로 받는다."""
    pid, other = _one_phone(conn), _one_phone(conn)
    for p in (pid, other):
        applink.set_push(conn, p, addr="fcm-1")
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (pid,))
    conn.commit()
    assert applink.set_push(conn, other, addr="fcm-1", renew=True) is False            # 산 주소다
    for _ in range(2):
        assert applink.set_push(conn, pid, addr="fcm-1", renew=True) is True
        assert _route(conn, pid)[2:] == (fcm.dead_mark("fcm-1"), "gone")
    conn.execute("UPDATE app_phone SET addr='fcm-1', push_err='gone' WHERE id=?", (pid,))
    conn.commit()
    assert applink.set_push(conn, pid, addr="fcm-2", renew=True) is False              # 앱이 이미 새 주소를 받았다
    assert _route(conn, pid)[2:] == ("fcm-2", "")
    conn.execute("UPDATE app_phone SET push_err='net' WHERE id=?", (pid,))
    conn.commit()
    assert applink.set_push(conn, pid, addr="fcm-2", renew=True) is False              # 다른 까닭은 죽은 것이 아니다


def test_dead_addr_from_an_app_that_cannot_renew_is_taken_as_before(conn):
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="fcm-1")
    _kill(conn, pid)
    assert applink.set_push(conn, pid, addr="fcm-1") is False
    assert _route(conn, pid)[2:] == ("fcm-1", "") and [x["id"] for x in applink.push_targets(conn)] == [pid]


def test_dead_addr_keeps_the_permit_road(conn, monkeypatch):
    """허가증이 있는 폰은 주소만 죽는다 — 같은 부름이 가져온 새 허가증은 적고, 알림은 그 길로 간다."""
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-1")
    _kill(conn, pid, "wdn_a", word="")
    assert _route(conn, pid)[2:] == (fcm.dead_mark("fcm-1"), "")
    got = applink.phones(conn)[0]
    assert (got["push"], got["way"], got["has_addr"]) == ("on", "server", False)
    assert applink.set_push(conn, pid, "https://t.example", "wdn_b", "fcm-1", renew=True) is True
    assert _route(conn, pid) == ("https://t.example", "wdn_b", fcm.dead_mark("fcm-1"), "")
    assert [x["id"] for x in applink.push_targets(conn)] == [pid]
    applink.set_push(conn, pid, "https://t.example", "wdn_b")                          # 주소를 안 실었으면 물을 것이 없다
    assert applink.set_push(conn, pid, "https://t.example", "wdn_b", "fcm-1", renew=True) is False


def test_late_death_of_an_old_addr_is_dropped(conn):
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="fcm-2")
    _kill(conn, pid)
    assert _route(conn, pid)[2:] == ("fcm-2", "")


def test_old_db_gets_addr_column(conn):
    """판 1 스키마의 DB(`addr` 칸이 없다)를 열면 칸이 생기고 행은 그대로다."""
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a")
    conn.execute("ALTER TABLE app_phone DROP COLUMN addr")
    conn.commit()
    assert "addr" not in {r["name"] for r in conn.execute("PRAGMA table_info(app_phone)")}
    c2 = tracker.connect()
    try:
        row = c2.execute("SELECT permit, addr FROM app_phone WHERE id=?", (pid,)).fetchone()
        assert (row["permit"], row["addr"]) == ("wdn_a", "")
        assert [x["id"] for x in applink.push_targets(c2)] == [pid]
    finally:
        c2.close()


# ── 인증서 지문과 QR ─────────────────────────────────────────────────────────────────────────

def _openssl_fp(cert_path):
    """`openssl x509 -fingerprint -sha256` 의 첫 인증서 지문 → (base64url 43자, 확인 글자)."""
    import base64
    import subprocess
    out = subprocess.run(["openssl", "x509", "-in", cert_path, "-noout", "-fingerprint", "-sha256"],
                         check=True, capture_output=True, text=True).stdout.strip()
    raw = bytes.fromhex(out.split("=", 1)[1].replace(":", ""))
    hx = raw[:4].hex().upper()
    return base64.urlsafe_b64encode(raw).decode().rstrip("="), f"{hx[:4]} {hx[4:]}"


def _load(tls_pki, monkeypatch, cert=None):
    import tlsserve
    cert = cert or tls_pki["cert"]
    monkeypatch.setattr(applink.config, "TLS_CERT", cert)
    tlsserve.make_context(cert, tls_pki["key"])
    return cert


def test_cert_mark_is_none_before_any_load(monkeypatch, tmp_path):
    monkeypatch.setattr(applink.config, "TLS_CERT", str(tmp_path / "never-loaded.crt"))
    assert applink.cert_mark() is None


def test_cert_mark_is_the_loaded_one(tls_pki, monkeypatch, tmp_path):
    import shutil
    cert = str(tmp_path / "console.crt")
    shutil.copy(tls_pki["cert"], cert)
    want = _openssl_fp(tls_pki["cert"])
    assert len(want[0]) == 43 and "=" not in want[0] and re.fullmatch(r"[0-9A-F]{4} [0-9A-F]{4}", want[1])
    _load(tls_pki, monkeypatch, cert)
    assert applink.cert_mark() == want
    shutil.copy(tls_pki["ca"], cert)                                                    # 실은 뒤에 파일이 바뀌어도(껐다 켜기 전)
    assert _openssl_fp(cert) != want                                                    # 파일은 정말 다른 인증서다
    assert applink.cert_mark() == want                                                  # 값은 실은 순간의 것이다


def test_cert_mark_of_a_chain_is_the_first_certificate(tls_pki, monkeypatch, tmp_path):
    chain = tmp_path / "chain.crt"
    chain.write_bytes(open(tls_pki["cert"], "rb").read() + open(tls_pki["ca"], "rb").read())
    _load(tls_pki, monkeypatch, str(chain))
    assert applink.cert_mark() == _openssl_fp(tls_pki["cert"]) != _openssl_fp(tls_pki["ca"])


def test_join_info_whys(monkeypatch, tls_pki):
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", "https://127.0.0.1:8097")
    assert applink.join_info() == {"why": "loopback"}
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", "http://localhost:8097")
    assert applink.join_info() == {"why": "loopback"}
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", "http://console.example:8097")
    assert applink.join_info() == {"why": "http"}
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", "https://console.example:8097/")
    monkeypatch.setattr(applink.tlsserve, "_LEAF", {})
    assert applink.join_info() == {"why": "cert"}
    _load(tls_pki, monkeypatch)
    fp, shown = _openssl_fp(tls_pki["cert"])
    assert applink.join_info() == {"url": "https://console.example:8097", "mark": fp, "print": shown}      # 끝 / 는 뗀다


def test_join_info_long_boundary(monkeypatch, tls_pki):
    """QR 글은 주소 말고 77바이트가 더 든다 — 213바이트까지 그려지니 주소 136자는 되고 137자는 `long`."""
    import qr
    _load(tls_pki, monkeypatch)
    ok = "https://" + "a" * 125 + ".ex"                                       # 136자
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", ok)
    assert len(ok) == 136 and applink.join_info()["url"] == ok
    c = tracker.connect()
    try:
        code, obj = applink.qr_answer(c)                                       # 실제로 그려진다
    finally:
        c.close()
    assert code == 200 and obj["svg"].startswith("<svg")
    monkeypatch.setattr(applink.config, "OPS_SVC_BASE", ok + "a")
    assert applink.join_info() == {"why": "long"}
    assert not qr.fits(214) and qr.fits(213)
    monkeypatch.setattr(applink.tlsserve, "_LEAF", {})
    assert applink.join_info() == {"why": "long"}                              # 인증서보다 길이를 먼저 가른다


def test_cert_mark_survives_a_repointed_symlink(tls_pki, monkeypatch, tmp_path):
    """인증서를 갈 때 `console.crt` 심링크를 새 파일로 돌려도 — 콘솔을 다시 띄우기 전에는 실은 인증서의 지문이다."""
    import os
    import shutil
    a, b = tmp_path / "a.crt", tmp_path / "b.crt"
    shutil.copy(tls_pki["cert"], a)
    shutil.copy(tls_pki["ca"], b)
    link = tmp_path / "console.crt"
    os.symlink(a, link)
    want = _openssl_fp(str(a))
    _load(tls_pki, monkeypatch, str(link))
    assert applink.cert_mark() == want
    link.unlink()
    os.symlink(b, link)                                                         # 갈아 끼움
    assert _openssl_fp(str(link)) != want
    assert applink.cert_mark() == want


def test_phones_push_needs_a_route_this_console_can_use(conn, monkeypatch):
    a, b, c = (_one_phone(conn) for _ in range(3))
    applink.set_push(conn, a, addr="fcm-a")                                    # 주소만
    applink.set_push(conn, b, "https://t.example", "wdn_b", "fcm-b")           # 허가증과 주소
    monkeypatch.setattr(applink, "SENDER", _Sender(False))
    assert [p["push"] for p in applink.phones(conn)] == ["none", "on", "none"]    # 키가 없으면 주소만 있는 폰은 길 없는 폰(c)과 같다
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    assert [p["push"] for p in applink.phones(conn)] == ["on", "on", "none"]
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (a,))
    assert applink.phones(conn)[0]["push"] == "dead"


def test_tests_never_resolve_the_live_firebase_key(monkeypatch):
    import os
    assert os.environ["WATCHDOG_FIREBASE_KEY"] == applink.config.FIREBASE_KEY
    assert not os.path.exists(applink.config.FIREBASE_KEY) and applink.own_push() is False


def test_marks_take_the_recording_words(conn):
    """녹음이 스스로 잰 넷(이슈 #20594 판 4) — 앞 셋은 카드의 줄이고 `late` 는 셈 밖의 한 줄이다. 모르는 낱말은 여전히 건너뛴다."""
    out = applink.link(conn, applink.new_code(), "폰")
    pid = applink.who(conn, out["token"])["id"]
    at = dt.datetime.now().isoformat(timespec="seconds")
    assert applink.marks(conn, pid, [{"k": k, "at": at} for k in ("rec", "night", "boot", "late", "charge")]) == 4
    assert sorted(applink.phones(conn)[0]["marks"]) == ["boot", "late", "night", "rec"]


# ── 바로 보내기 — 관제소 자기 키의 웹 푸시(이슈 #20775) ──────────────────────────────────────

class _WpKey:
    """`wppush.Sender` 대역 — 공개 키만 답한다. 빈 글이면 키를 못 읽는 관제소다."""

    def __init__(self, public="PUB"):
        self._public = public

    def ready(self):
        return bool(self._public)

    def public(self):
        return self._public


def _direct(conn, monkeypatch, on="1", back="", public="PUB"):
    tracker.setting_set(conn, applink.DIRECT_KEY, on)
    tracker.setting_set(conn, applink.FALLBACK_KEY, back)
    monkeypatch.setattr(applink, "WP_SENDER", _WpKey(public))


def test_vapid_only_when_on_and_key(conn, monkeypatch):
    monkeypatch.setattr(applink, "WP_SENDER", _WpKey())
    assert (applink.direct_on(conn), applink.fallback_on(conn), applink.vapid(conn)) == (False, False, "")
    _direct(conn, monkeypatch, on="", back="1")
    assert (applink.direct_on(conn), applink.fallback_on(conn), applink.vapid(conn)) == (False, False, "")      # 물러서기만 켜진 것은 꺼진 것이다
    _direct(conn, monkeypatch)
    assert (applink.direct_on(conn), applink.fallback_on(conn), applink.vapid(conn)) == (True, False, "PUB")
    _direct(conn, monkeypatch, back="1", public="")
    assert (applink.direct_on(conn), applink.fallback_on(conn), applink.vapid(conn)) == (True, True, "")        # 켜짐은 설정만 본다


def test_direct_settings_are_outside_the_form_specs():
    import defaults
    assert not {applink.DIRECT_KEY, applink.FALLBACK_KEY} & set(defaults.SPECS)


def test_tests_never_resolve_the_live_app_push_key():
    import os
    assert not os.path.exists(applink.config.APP_PUSH_KEY) and applink.WP_SENDER._path == applink.config.APP_PUSH_KEY
    assert applink.WP_SENDER.ready() is False


def test_wp_addr_dropped_when_off(conn, monkeypatch):
    monkeypatch.setattr(applink, "WP_SENDER", _WpKey())
    pid = _one_phone(conn)
    assert applink.set_push(conn, pid, "https://t.example", "wdn_a", "wp:a", True) is False
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "", "")
    applink.set_push(conn, pid, addr="wp:a")
    assert _route(conn, pid) == ("", "", "", "") and applink.push_targets(conn) == []


def test_wp_addr_clears_permit_same_tx(conn, monkeypatch):
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-a")

    class Boom(_Hooked):
        def execute(self, sql, *a, **k):
            if "app.push" in sql:
                raise tracker.sqlite3.OperationalError("database is locked")
            return super().execute(sql, *a, **k)

    with pytest.raises(tracker.sqlite3.OperationalError):
        applink.set_push(Boom(conn, 0, lambda: None), pid, "https://t.example", "wdn_a", "wp:a")
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "fcm-a", "")            # 주소와 허가증은 함께 바뀌거나 함께 남는다
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "wp:a")
    assert _route(conn, pid) == ("", "", "wp:a", "")
    assert tracker.setting_get(conn, "app.push") == "1"


def test_the_direct_setting_is_read_under_the_write_lock(conn, monkeypatch):
    """폰이 길을 알리는 동안 다른 연결이 바로 보내기를 끄고 주소를 비워도, 켜진 줄 알고 `wp:` 주소를 뒤늦게 적지 않는다."""
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid)                                                        # 표지가 선 보통 폰 — 붙들기가 락을 먼저 잡아 주지 않는다
    assert applink.marker_ok(conn)
    real, seen = applink.direct_on, []

    def spy(c):
        seen.append(c.in_transaction)
        other = tracker.sqlite3.connect(tracker.DB_PATH, timeout=0)
        try:
            with pytest.raises(tracker.sqlite3.OperationalError):
                other.execute("UPDATE setting SET value='' WHERE key='app.direct'")
        finally:
            other.close()
        return real(c)
    monkeypatch.setattr(applink, "direct_on", spy)
    applink.set_push(conn, pid, addr="wp:a")
    assert seen and all(seen) and _route(conn, pid)[2] == "wp:a"


def test_addr_made_with_an_old_key_is_not_stored(conn, monkeypatch):
    """폰이 주소를 받아 알리는 사이 키가 갈렸다 — 그 주소로는 못 보내니 적지 않는다. 옮긴 폰은 앞의 것이 남는다."""
    _direct(conn, monkeypatch)
    pid, now = _one_phone(conn), applink.vapid(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "wp:old", renew=True, key="K-old")
    assert _route(conn, pid)[:3] == ("https://t.example", "wdn_a", "")
    applink.set_push(conn, pid, addr="wp:a", renew=True, key=now)
    assert _route(conn, pid)[2] == "wp:a"
    applink.set_push(conn, pid, addr="wp:old", renew=True, key="K-old")
    assert _route(conn, pid)[2] == "wp:a"


@pytest.mark.parametrize("told", [("https://t.example", "wdn_a", ""), ("", "", "fcm-a"), ("https://t.example", "wdn_a", "fcm-a"), ("", "", "")])
def test_moved_phone_keeps_addr_and_refuses_permit(conn, monkeypatch, told):
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="wp:a")
    conn.execute("UPDATE app_phone SET push_err='held', server='https://t.example', permit='wdn_old' WHERE id=?", (pid,))
    conn.commit()
    assert applink.set_push(conn, pid, *told, renew=True) is False
    assert _route(conn, pid) == ("", "", "wp:a", "")                                   # 남아 있던 허가증도 지우고, 폰이 닿았으니 붙든 것은 풀린다
    _direct(conn, monkeypatch, public="")                                              # 키 파일이 사라져도 설정이 켜져 있으면 같다
    applink.set_push(conn, pid, *told)
    assert _route(conn, pid) == ("", "", "wp:a", "")


def test_moved_phone_with_a_dead_addr_is_told_and_stays_moved(conn, monkeypatch):
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="wp:a")
    _kill(conn, pid, addr="wp:a")
    dead = applink.wppush.dead_mark("wp:a")
    for renew in (True, False):                                                        # 새 주소를 받을 줄 모르는 앱에는 말하지 않는다
        assert applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-a", renew) is renew
        assert _route(conn, pid) == ("", "", dead, "gone") and applink.push_targets(conn) == []
    _direct(conn, monkeypatch, back="1")
    assert applink.set_push(conn, pid, "https://t.example", "wdn_a", "", True) is True
    assert _route(conn, pid) == ("https://t.example", "wdn_a", dead, "")               # 물러설 길이 있으면 산 폰이다


def test_unmoved_phone_keeps_permit_while_on(conn, monkeypatch):
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "fcm-a")
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "fcm-a", "")
    applink.set_push(conn, pid, "https://t.example", "wdn_b")
    assert _route(conn, pid) == ("https://t.example", "wdn_b", "", "")


def test_fallback_keeps_permit_with_wp(conn, monkeypatch):
    _direct(conn, monkeypatch, back="1")
    pid = _one_phone(conn)
    applink.set_push(conn, pid, "https://t.example", "wdn_a", "wp:a")
    assert _route(conn, pid) == ("https://t.example", "wdn_a", "wp:a", "")
    applink.set_push(conn, pid, "https://t.example", "wdn_b", "fcm-b")                 # `wp:` 없이 알려도 주소는 남고 허가증만 바뀐다
    assert _route(conn, pid) == ("https://t.example", "wdn_b", "wp:a", "")
    applink.set_push(conn, pid)
    assert _route(conn, pid) == ("", "", "wp:a", "")


def test_wp_dead_mark_and_renew(conn, monkeypatch):
    _direct(conn, monkeypatch)
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="wp:a")
    _kill(conn, pid, addr="wp:a")
    dead = applink.wppush.dead_mark("wp:a")
    assert dead.startswith("!wp:") and _route(conn, pid) == ("", "", dead, "gone")
    assert applink.set_push(conn, pid, addr="wp:a", renew=True) is True
    assert _route(conn, pid) == ("", "", dead, "gone")
    assert applink.set_push(conn, pid, addr="wp:b", renew=True) is False               # 새 주소는 살아난다
    assert _route(conn, pid) == ("", "", "wp:b", "")
    _kill(conn, pid, addr="wp:b")
    assert applink.set_push(conn, pid, addr="wp:b") is False                           # 옛 앱의 주소는 지금 규칙대로 그대로 받는다
    assert _route(conn, pid) == ("", "", "wp:b", "")


def test_phones_way_and_times(conn, monkeypatch):
    _direct(conn, monkeypatch)
    monkeypatch.setattr(applink, "SENDER", _Sender(True))
    a, b, c = (_one_phone(conn) for _ in range(3))
    applink.set_push(conn, a, addr="wp:secret-a")
    applink.set_push(conn, b, "https://t.example", "wdn_b")
    applink.set_push(conn, c, addr="fcm-c")
    applink.push_results(conn, [(a, "", "wp:secret-a", "")])
    conn.commit()
    applink.marks(conn, a, [{"k": "got", "at": "2026-12-20T10:00:00"}, {"k": "got", "at": "2026-12-21T10:00:00"}])
    got = applink.phones(conn)
    assert [(p["way"], p["push"], p["moved"]) for p in got] == [("wp", "on", True), ("server", "on", False), ("own", "on", False)]
    assert got[0]["sent_at"] and got[0]["got_at"] == "2026-12-21T10:00:00" and got[0]["marks"] == {}      # 두 때는 확인한 것의 셈에 안 든다
    assert got[1]["sent_at"] == got[1]["got_at"] == ""
    assert "secret-a" not in repr(got) and "PUB" not in repr(got)


def test_phones_of_a_moved_phone_without_a_key(conn, monkeypatch):
    _direct(conn, monkeypatch, public="")
    pid = _one_phone(conn)
    applink.set_push(conn, pid, addr="wp:a")
    see = lambda: tuple(applink.phones(conn)[0][k] for k in ("way", "push", "push_err", "has_addr", "moved"))      # noqa: E731
    assert see() == ("", "none", "no_key", True, True) and _route(conn, pid)[3] == ""      # 화면에만 채운다
    conn.execute("UPDATE app_phone SET push_err='key'")
    assert see() == ("", "none", "key", True, True)
    conn.execute("UPDATE app_phone SET push_err='', server='https://t.example', permit='wdn_a'")
    assert see() == ("", "none", "no_key", True, True)                                 # 남은 허가증은 물러서기를 켰을 때만 길이다
    _direct(conn, monkeypatch, back="1", public="")
    assert see() == ("server", "on", "", True, True)
    conn.execute("UPDATE app_phone SET addr=?", (applink.wppush.dead_mark("wp:a"),))
    assert see() == ("server", "on", "", False, True)
    _direct(conn, monkeypatch)
    assert see() == ("", "dead", "", False, True)


def test_got_mark_accepted_sent_refused(conn):
    pid = _one_phone(conn)
    at = dt.datetime.now().isoformat(timespec="seconds")
    assert applink.marks(conn, pid, [{"k": "got", "at": at}, {"k": "sent", "at": at}]) == 1
    p = applink.phones(conn)[0]
    assert (p["got_at"], p["sent_at"]) == (at, "")
