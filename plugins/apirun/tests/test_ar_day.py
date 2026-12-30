"""하루 금액(`ar_day`, 이슈 #20731) — 오늘 쓴 돈이 `api.daily_usd` 에 닿으면 새로 부르지 않고, 도는 턴은 끝까지 가고, 알림은 하루 한 번이다.
중계의 갈래는 `test_ar_relay.py`, 짧은 부름의 갈래는 `test_ar_short.py` 에 있다."""
import datetime
import os
import re
import sqlite3
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.dirname(HERE), WD]

import ar_conf  # noqa: E402
import ar_day  # noqa: E402
import ar_helpers  # noqa: E402
import ar_ledger  # noqa: E402
import ar_page  # noqa: E402
import ar_rest  # noqa: E402
import ar_set  # noqa: E402
import ar_state  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402
from ar_helpers import until  # noqa: E402

SITE = ar_helpers.SITE + """[plugins.apirun.places.home]
base_url = "http://127.0.0.1:9/v1"
models = ["own"]
price = { in = 0, out = 0 }
"""


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_set, "_LAST", {})
    monkeypatch.setattr(ar_day, "_SEEN", ("", 0.0))
    got = ar_helpers.api_driver(monkeypatch, tmp_path)
    (tmp_path / "day.toml").write_text(SITE, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "day.toml"))
    ar_helpers.api_specs()
    yield got
    ar_helpers.reap()


@pytest.fixture
def conn(api):
    c = tracker.connect()
    c.executescript(ar_ledger.SQL)
    defaults.put(c, "driver.on", "api")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def told(monkeypatch):
    got = []
    monkeypatch.setattr(ar_rest, "tell", lambda title, body, gist, **kw: got.append(body) or True)
    return got


def z(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def midnight(now=None):
    """이 머신의 오늘 0시(epoch 초)."""
    return datetime.datetime.combine(datetime.date.fromtimestamp(now or time.time()), datetime.time()).timestamp()


def spend(conn, usd, at=None):
    with conn:
        conn.execute(ar_ledger._INSERT, {"at": z(at or time.time()), "sid": "aaaaaaaa-0000", "place": "lab", "model": "small", "sec": 1.0, "code": 200,
                                         "tok_in": 1, "tok_cached": 0, "tok_out": 1, "usd": usd, "src": "bill" if usd else "", "why": "", "gen": ""})


def start(d, **kw):
    return d.start("안녕", "i1x1", **{"cwd": "/tmp", "skip_perms": True, "model": "lab/small", **kw})


def at_day(monkeypatch, epoch):
    monkeypatch.setattr(ar_rest, "clock", lambda: epoch)


# ── 셈 ──────────────────────────────────────────────────

def test_the_sum_starts_at_local_midnight_and_skips_unknown_amounts(conn, monkeypatch):
    noon = midnight() + 12 * 3600
    at_day(monkeypatch, noon)
    spend(conn, 5.0, midnight() - 1)
    spend(conn, 0.25, midnight())
    spend(conn, 0.5, noon)
    spend(conn, None, noon)
    assert ar_day.read()[1] == (1, 0.75)
    plan = " ".join(r[-1] for r in conn.execute("EXPLAIN QUERY PLAN " + ar_ledger.SPENT, ("2026",)))
    assert "llm_call_at" in plan                            # 부름마다 묻는다. 표를 다 훑지 않는다


def test_a_console_without_the_table_has_spent_nothing(conn):
    conn.execute("DROP TABLE llm_call")
    conn.commit()
    assert ar_day.read()[1] == (1, 0.0)


def test_an_unreadable_db_keeps_the_last_sum_of_the_day(conn, monkeypatch):
    spend(conn, 3.0)
    assert ar_day.read()[1] == (1, 3.0)
    monkeypatch.setattr(tracker, "connect_ro", lambda **kw: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert ar_day.read() == (None, (1, 3.0))
    at_day(monkeypatch, time.time() + 86400)
    assert ar_day.read() == (None, (1, 0.0))                # 어제의 합은 오늘 것이 아니다


# ── 막는 것 ──────────────────────────────────────────────

def test_a_spent_day_shuts_every_place_that_costs_money(api, conn, told, monkeypatch):
    spend(conn, 0.99)
    assert api.models().refused == {}
    spend(conn, 0.01)
    m = api.models()
    assert m.names == ("lab/small", "lab/big", "home/own") and set(m.refused) == {"lab/small", "lab/big"} and m.default == "lab/small"
    for asked in ("lab/big", "-"):                          # 단가 0 인 서버로도 안 넘긴다
        assert "하루 금액 1달러에 닿았다" in driver.refusal(conn, model=asked)
    assert driver.refusal(conn, model="home/own") == "" and told == []      # 묻기만 한 것은 안 알린다
    got = start(api)
    assert got.rc == 1 and "하루 금액 1달러에 닿았다" in got.out and ar_state.sids() == []
    assert start(api, model="home/own").rc == 0
    start(api)
    assert len(told) == 1 and "$1.00" in told[0]
    at_day(monkeypatch, midnight() + 86400 + 1)             # 자정이 지났다
    assert driver.refusal(conn, model="lab/big") == "" and start(api).rc == 0 and len(told) == 1


def test_zero_takes_only_free_places_and_alerts_nobody(api, conn, told):
    defaults.put(conn, "api.daily_usd", "0")
    assert set(api.models().refused) == {"lab/small", "lab/big"}
    got = start(api)
    assert got.rc == 1 and "하루 금액이 0달러라" in got.out and start(api, model="home/own").rc == 0 and told == []


def test_an_ended_session_is_not_resumed_on_a_spent_day(api, conn, told):
    got = start(api)
    sid = ar_state.sid_of(got.id8)
    assert api.stop(got.id8)[0]
    spend(conn, 2)
    again = api.resume(sid, "이어서", "/tmp")
    assert not again.ok and "하루 금액 1달러에 닿았다" in again.out and api.live() == [] and len(told) == 1
    defaults.put(conn, "api.daily_usd", "5")                # 올리면 바로 열린다
    assert api.resume(sid, "이어서", "/tmp").ok


def test_the_next_message_to_a_running_session_is_refused(api, conn):
    got = start(api)
    sid = ar_state.sid_of(got.id8)
    until(lambda: api.session_row(got.id8)["status"] == "idle")
    spend(conn, 2)
    with pytest.raises(driver.DriverError, match="하루 금액 1달러에 닿았다") as e:
        api.send(ar_state.sock_path(sid), "하나 더")
    assert not isinstance(e.value, driver.Unsure)
    assert api.session_row(got.id8)["status"] == "idle"     # 세션은 그대로 산다


# ── 알림 ─────────────────────────────────────────────────

def test_two_processes_that_cross_together_alert_once(conn, tmp_path):
    """둘 다 넘은 것을 본 뒤에 함께 적으러 간다. 알림 원장에는 한 줄이다."""
    spend(conn, 2)
    code = f"""import sys, time, os
sys.path[:0] = {[WD, os.path.dirname(HERE)]!r}
import ar_day, ar_rest
tell = ar_rest.tell
ar_rest.tell = lambda *a, **kw: (print("TOLD"), tell(*a, **kw))[1]
seen = ar_day.read
def read(*a):
    got = seen(*a)
    open(sys.argv[1], "w").close()
    while len([n for n in os.listdir({str(tmp_path)!r}) if n.startswith("seen")]) < 2:
        time.sleep(0.01)
    return got
ar_day.read = read
ar_day.look()"""
    ps = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / f"seen{i}")], stdout=subprocess.PIPE, text=True) for i in range(2)]
    outs = [p.communicate(timeout=60)[0] for p in ps]
    assert sorted(o.count("TOLD") for o in outs) == [0, 1]


def test_a_raised_amount_is_alerted_again_and_the_same_amount_is_not(api, conn, told, monkeypatch):
    """알림이 시키는 대로 금액을 올렸는데 같은 날 또 닿았다."""
    spend(conn, 1.0)
    ar_day.look()
    ar_day.look()
    assert len(told) == 1 and "하루 금액 1달러" in told[0]
    defaults.put(conn, "api.daily_usd", "5")
    conn.commit()
    assert api.models().refused == {}
    spend(conn, 4.0)
    assert api.models().told == frozenset()                 # 아직 안 알렸다 — 핵심이 알려도 된다
    ar_day.look()
    ar_day.look()
    assert len(told) == 2 and "하루 금액 5달러" in told[1] and api.models().told == {"lab/small", "lab/big"}
    defaults.put(conn, "api.daily_usd", "1")                # 되돌린 금액은 오늘 이미 알린 것이다
    conn.commit()
    ar_day.look()
    assert len(told) == 2 and api.models().told == {"lab/small", "lab/big"}
    at_day(monkeypatch, midnight() + 86400 + 60)
    spend(conn, 1.0, midnight() + 86400 + 1)
    ar_day.look()
    assert len(told) == 3


def test_a_second_amount_of_the_day_reaches_the_ledger(conn):
    """`notify` 의 되풀이 막이도 날과 금액으로 가른다."""
    for cap, more in ((1, 1.0), (5, 4.0)):
        defaults.put(conn, "api.daily_usd", str(cap))
        spend(conn, more)
        ar_day.look()
        ar_day.look()
    assert conn.execute("SELECT COUNT(*) FROM notification WHERE title LIKE '%API 금액%'").fetchone()[0] == 2


def test_an_alert_that_could_not_be_sent_is_tried_again(conn, monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    spend(conn, 1.0)
    ar_day.look()
    assert not ar_day.told(ar_day.read()[1])                # 핵심의 알림도 안 꺼진다
    monkeypatch.setattr(notify, "emit", lambda *a, **k: sent.append(a) or True)
    ar_day.look()
    ar_day.look()
    assert len(sent) == 1 and ar_day.told(ar_day.read()[1])


def test_only_what_clears_by_itself_waits(api, conn, told):
    """쉬는 서버와 다 쓴 금액은 때가 되면 풀린다. 금액을 0 으로 둔 것은 사람이 올려야 풀린다."""
    assert api.models().waits == frozenset() and driver.paused(conn, model="lab/small") == ""
    spend(conn, 1.0)
    assert api.models().waits == {"lab/small", "lab/big"}
    assert driver.paused(conn, model="lab/small").startswith(driver.PAUSE_HEAD) and driver.paused(conn, model="home/own") == ""
    defaults.put(conn, "api.daily_usd", "0")
    conn.commit()
    assert api.models().waits == frozenset() and driver.paused(conn, model="lab/small") == "" and driver.refusal(conn, model="lab/small")
    ar_rest.start("home", "연결이 끊겼다")
    assert api.models().waits == {"home/own"} and "쉰다" in driver.paused(conn, model="home/own")


# ── 화면 ─────────────────────────────────────────────────

def test_the_card_says_the_day_is_spent(api, conn):
    draw = lambda: {m[1]: m[0] for m in re.finditer(r'<div class="am-row[^>]*data-place="(\w+)".*?(?=<div class="am-row|$)',
                                                    ar_page.settings_card("api", "", ar_set.last()), re.S)}
    assert "하루 금액 다 씀" not in draw()["lab"]
    spend(conn, 2)
    assert "하루 금액 다 씀" in draw()["lab"] and "하루 금액 다 씀" not in draw()["home"]
    defaults.put(conn, "api.daily_usd", "0")
    ar_day.read()                                           # 카드는 저장한 값을 읽는다
    assert "하루 금액 0달러" in draw()["lab"] and "하루 금액 0달러" not in draw()["home"]
