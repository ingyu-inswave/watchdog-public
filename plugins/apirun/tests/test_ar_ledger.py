"""API 모델 장부(이슈 #20686, 설계서 4절) — 금액을 정하는 차례, 잠긴 DB 에 쥐고 다시 적기, 묶어 읽기."""
import os
import sqlite3
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)                 # 핵심

import ar_ledger  # noqa: E402
import tracker  # noqa: E402

R = {"in": 2.0, "cached": 0.5, "out": 10.0}
T = {"in": 1000, "cached": 400, "out": 200}


@pytest.mark.parametrize("use, rates, end, want", [
    ({**T, "cost": 0.0123}, R, "", (0.0123, "bill", "")),
    ({**T, "cost": 0}, R, "", (0.0, "bill", "")),
    ({**T, "cost": 0.0123}, R, "cut", (0.0123, "bill", "")),      # 청구액을 받은 뒤에 끊겼다
    ({**T, "cost": True}, {}, "", (None, "", "norate")),
    ({**T, "cost": -1}, {}, "", (None, "", "norate")),
    ({**T, "cost": float("nan")}, {}, "", (None, "", "norate")),
    ({**T, "cost": float("inf")}, {}, "", (None, "", "norate")),
    ({**T, "cost": 10 ** 400}, {}, "", (None, "", "norate")),
    ({**T, "cost": "0.1"}, {}, "", (None, "", "norate")),
    # 제 키로 부른 것(BYOK) — `cost` 는 OpenRouter 몫뿐이라 제공자의 몫을 더해야 청구액이다
    ({**T, "cost": 0.001, "byok": True, "upstream": 0.02}, R, "", (0.021, "bill", "")),
    ({**T, "cost": 0, "byok": True, "upstream": 0}, R, "", (0.0, "bill", "")),
    ({**T, "cost": 0.001, "byok": False, "upstream": 0.02}, R, "", (0.001, "bill", "")),     # 이미 든 값이다
    ({**T, "cost": 0.001, "byok": True, "upstream": None}, R, "", (0.0034, "rate", "")),
    ({**T, "cost": 0.001, "byok": True, "upstream": -1}, {}, "", (None, "", "norate")),
    ({**T, "cost": 0.001, "byok": True, "upstream": True}, {}, "cut", (None, "", "cut")),
    ({**T, "cost": None, "byok": True, "upstream": 0.02}, {}, "", (None, "", "norate")),
    ({**T, "cost": 1e308, "byok": True, "upstream": 1e308}, {}, "", (None, "", "norate")),
    (T, R, "", (0.0034, "rate", "")),                              # (600*2 + 400*0.5 + 200*10) / 1e6
    (T, {"in": 2.0, "out": 10.0}, "", (0.004, "rate", "")),        # cached 단가가 없으면 in
    ({"in": 1000, "cached": None, "out": 200}, R, "", (0.004, "rate", "")),
    ({"in": 100, "cached": 400, "out": 0}, R, "", (0.00005, "rate", "")),  # 캐시가 입력보다 크다고 하면 입력까지만
    (T, {"in": 0.0, "out": 0.0}, "", (0.0, "rate", "")),
    (T, {"in": 2.0}, "", (None, "", "norate")),
    ({"in": 1000, "cached": None, "out": None}, R, "", (None, "", "nousage")),
    ({}, R, "", (None, "", "nousage")),
    (T, R, "cut", (None, "", "cut")), ({}, R, "fail", (None, "", "fail")),
])
def test_price(use, rates, end, want):
    usd, src, why = ar_ledger.price(use, rates, end)
    assert (src, why) == want[1:]
    assert usd is None if want[0] is None else usd == pytest.approx(want[0], abs=1e-12)


def row(**over):
    base = {"at": "2026-12-24T00:00:00Z", "sid": "s1", "place": "lab", "model": "fast", "sec": 1.0, "code": 200,
            "tok_in": 10, "tok_cached": 4, "tok_out": 3, "usd": 0.01, "src": "bill", "why": "", "gen": ""}
    return {**base, **over}


@pytest.fixture
def db():
    conn = tracker.connect()
    conn.executescript(ar_ledger.SQL)
    conn.commit()
    yield conn
    conn.close()


def stored(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM llm_call ORDER BY id")]


def hasty():
    conn = tracker.connect()
    conn.execute("PRAGMA busy_timeout=50")
    return conn


def test_add_writes_one_row(db):
    ledger = ar_ledger.Ledger()
    ledger.add(row(gen="gen-1", usd=None, src="", why="cut"))
    (got,) = stored(db)
    assert got.pop("id") == 1 and got == row(gen="gen-1", usd=None, src="", why="cut")
    assert ledger.left() == []


def test_locked_db_keeps_rows_and_next_add_writes_both(db):
    ledger = ar_ledger.Ledger(connect=hasty)
    other = sqlite3.connect(tracker.DB_PATH)
    other.execute("BEGIN IMMEDIATE")
    ledger.add(row())                                   # 던지지 않는다
    assert len(ledger.left()) == 1 and ledger.flush() == 1
    other.rollback()
    other.close()
    ledger.add(row(sid="s2"))
    assert [r["sid"] for r in stored(db)] == ["s1", "s2"] and ledger.left() == [] and ledger.flush() == 0


def test_hold_does_not_wait_for_the_writer(db):
    """다른 스레드가 잠긴 DB 를 기다리는 동안에도 줄을 맡기고 읽는다 — 끝낼 때 로그가 먼저다."""
    asked, free = threading.Event(), threading.Event()

    def slow():
        asked.set()
        assert free.wait(10)
        return tracker.connect()
    ledger = ar_ledger.Ledger(connect=slow)
    t = threading.Thread(target=ledger.add, args=(row(),))
    t.start()
    assert asked.wait(5)
    t0 = time.monotonic()
    ledger.hold(row(sid="s2"))
    assert [r["sid"] for r in ledger.left()] == ["s1", "s2"]
    assert ledger.last(0.2) == 2 and time.monotonic() - t0 < 2
    free.set()
    t.join(5)
    assert ledger.last(5) == 0
    assert [r["sid"] for r in stored(db)] == ["s1", "s2"]            # 둘이 함께 적어도 한 줄씩이다


def test_read_groups_and_keeps_unknown(db):
    ledger = ar_ledger.Ledger()
    ledger.add(row(usd=0.01))
    ledger.add(row(usd=0.02, src="rate"))
    ledger.add(row(usd=None, src="", why="cut", code=499, tok_in=None, tok_cached=None, tok_out=None))
    ledger.add(row(sid="s2", model="big", usd=None, src="", why="norate"))
    ledger.add(row(at="2026-12-25T00:00:00Z", usd=9.0))          # 끝은 안 든다
    big, fast = ar_ledger.read(db, "2026-12-24T00:00:00Z", "2026-12-25T00:00:00Z")
    assert (fast.place, fast.model, fast.sid) == ("lab", "fast", "s1")
    assert (fast.calls, fast.known, fast.cut, fast.fail, fast.nousage, fast.norate) == (3, 2, 1, 0, 0, 0)
    assert (fast.bill, fast.rate) == (1, 1) and fast.usd == pytest.approx(0.03)
    assert (fast.tok_in, fast.tok_cached, fast.tok_out) == (20, 8, 6)
    assert (big.model, big.usd, big.known, big.norate) == ("big", None, 0, 1)
    all_ = ar_ledger.total([big, fast])
    assert (all_.place, all_.model, all_.sid) == ("", "", "")
    assert (all_.calls, all_.known, all_.cut, all_.norate, all_.tok_in) == (4, 2, 1, 1, 30)
    assert all_.usd == pytest.approx(0.03)


def test_total_of_only_unknown_is_none(db):
    ar_ledger.Ledger().add(row(usd=None, src="", why="fail", tok_in=None, tok_cached=None, tok_out=None))
    got = ar_ledger.total(ar_ledger.read(db, "2026-12-24T00:00:00Z", "2026-12-25T00:00:00Z"))
    assert (got.calls, got.known, got.usd, got.fail, got.tok_in) == (1, 0, None, 1, 0)
    assert ar_ledger.total([]).usd is None and ar_ledger.total([]).calls == 0


def test_read_without_table_is_empty(tmp_path):
    conn = sqlite3.connect(tmp_path / "empty.db")
    assert ar_ledger.read(conn, "2026-12-24T00:00:00Z", "2026-12-25T00:00:00Z") == []
    conn.close()


def test_read_of_a_broken_ledger_is_not_empty(tmp_path):
    """깨진 장부를 「부른 것 없음」으로 읽으면 화면이 0원을 보인다."""
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("CREATE TABLE llm_call(at TEXT)")
    with pytest.raises(sqlite3.Error):
        ar_ledger.read(conn, "2026-12-24T00:00:00Z", "2026-12-25T00:00:00Z")
    conn.close()


def test_schema_passes_the_core_check(monkeypatch):
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [x for x in tracker.PLUGIN_SCHEMA if x[0] != "apirun"])   # 켜고 도는 레인에서는 이미 실려 있다
    tracker.check_plugin_schema([("apirun", ar_ledger.SQL, None)])
