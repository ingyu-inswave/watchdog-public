"""자리(이슈 #20731) — 살아 있는 API 세션이 `api.slots` 를 넘지 않는다. 뜨는 중과 잇는 중도 세고, 이어받는 세션은 옛 세션의 자리를 쓴다."""
import json
import os
import subprocess
import sys
import threading
import time
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.dirname(HERE), WD]

import ar_box  # noqa: E402
import ar_day  # noqa: E402
import ar_driver  # noqa: E402
import ar_helpers  # noqa: E402
import ar_ledger  # noqa: E402
import ar_rest  # noqa: E402
import ar_set  # noqa: E402
import ar_state  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402
from ar_helpers import until  # noqa: E402


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_set, "_LAST", {})
    monkeypatch.setattr(ar_day, "_SEEN", ("", 0.0))
    got = ar_helpers.api_driver(monkeypatch, tmp_path)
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


def slots(conn, n):
    defaults.put(conn, "api.slots", str(n))
    conn.commit()


def start(d, **kw):
    return d.start("안녕", "i1x1", **{"cwd": "/tmp", "skip_perms": True, "model": "lab/small", **kw})


def up(d, **kw):
    got = start(d, **kw)
    assert got.rc == 0, got.out
    until(lambda: (d.session_row(got.id8) or {}).get("status") == "idle")
    return got.id8, ar_state.sid_of(got.id8)


ME = lambda: [os.getpid(), ar_state.proc_start(os.getpid())]  # noqa: E731
GONE = [2 ** 22 - 1, "1"]


def put(**cells):
    """세션 파일 하나. 안 적으면 끝난 세션이다."""
    sid = str(uuid.uuid4())
    assert ar_state.create({"sid": sid, "name": "가", "cwd": "/", "model": "lab/small", "phase": "up", "pid": 0, "proc_start": "", "end": "done",
                            "status": "idle", "status_at": 1, "started_at": 2, "asks": {}, "oc": "", "notes": [], "branches": [], "fetch_why": "",
                            "kept": "", "note": "", "heir_of": [], **cells})
    return sid


def live(**cells):
    """산 감독 자리에 잠자는 프로세스를 둔 세션. `reap` 이 죽인다."""
    p = subprocess.Popen(["sleep", "60"])
    return put(pid=p.pid, proc_start=ar_state.proc_start(p.pid), **cells)


# ── 셈 ──────────────────────────────────────────────────

def test_live_booting_and_waking_sessions_hold_a_slot(api):
    held = {live(), put(phase="boot", by=ME()), put(waking=[*ME(), "a"])}
    put(), put(phase="boot", by=GONE), put(waking=[*GONE, "a"]), put(waking=[]), put(pid=GONE[0], proc_start="1")      # 끝났거나 만들다 죽은 것
    assert ar_state.taken() == held


def test_broken_files_hold_nothing(api):
    ok = live()
    for text in ("", "[1]", "null", '{"phase": "up"}', '{"phase": "boot", "by": 3}', '{"phase": "up", "pid": "x", "waking": {"a": 1}}'):
        with open(ar_state.path(put(), ".json"), "w", encoding="utf-8") as f:
            f.write(text)
    assert ar_state.taken() == {ok}
    [os.unlink(ar_state.path(s, ".json")) for s in ar_state.sids() if s != ok]


def test_full_says_why_and_spares_what_will_be_replaced(api, conn):
    slots(conn, 1)
    assert api.full() == ""
    sid = live()
    assert api.full().startswith(driver.FULL_HEAD) and driver.is_full(api.full())
    assert api.full(spare=[sid]) == api.full(spare=[sid[:8]]) == ""
    slots(conn, 2)
    assert api.full() == ""


def test_the_ones_ahead_in_the_line_hold_the_free_slots(api, conn):
    slots(conn, 2)
    sid = live()
    assert api.full(ahead=0) == "" and api.full((), 1) == f"{driver.FULL_HEAD}(살아 있는 세션 1개, 먼저 줄 선 것 1개, 동시 세션 수 2개)"
    assert api.full([sid], 1) == ""                         # 제 자리를 물려받는다. 남의 것을 안 뺏는다
    assert api.full([str(uuid.uuid4())], 1)                 # 끝난 앞 회차는 쥔 자리가 없다


def test_a_failed_launch_gives_the_slot_back_even_if_its_box_cannot_be_erased(api, conn, monkeypatch):
    slots(conn, 1)
    erase = ar_box.discard
    monkeypatch.setattr(ar_driver, "_spawn", lambda *a, **k: (False, "상자가 뜨다 끝났다"))
    monkeypatch.setattr(ar_box, "discard", lambda sid: (_ for _ in ()).throw(OSError(39, "Directory not empty")))
    got = start(api)
    assert got.rc == 1 and "상자가 뜨다 끝났다" in got.out     # 지우기의 까닭이 진짜 까닭을 안 가린다
    left, = ar_state.sids()
    assert ar_state.taken() == set() and api.full() == "" and api.live(ended=True) == [] and ar_state.abandoned(ar_state.read(left))
    monkeypatch.setattr(ar_box, "discard", erase)
    import ar_super
    ar_super.sweep()                                        # 다음 감독이 치운다
    assert ar_state.sids() == [] and not ar_box.remains(left)


def test_an_heir_asks_for_a_slot_when_the_old_session_let_go(api, conn):
    slots(conn, 1)
    old, gone = live(), put()
    s = {**ar_state.read(gone), "phase": "boot", "by": ME()}
    with pytest.raises(ar_state.NoRoom):
        ar_state.create({**s, "sid": str(uuid.uuid4()), "heir_of": [gone, "b", "c"]}, 1)
    assert not ar_state.read(gone).get("given")             # 옛 세션에는 아무 일도 없다
    new = str(uuid.uuid4())
    assert ar_state.create({**s, "sid": new, "heir_of": [old, "b", "c"]}, 1) and ar_state.taken() == {new}


def test_the_core_reads_full_within_its_time_limit():
    assert "full" in driver.READS and "full" in driver.MAY


# ── 띄우기 ───────────────────────────────────────────────

def test_no_slot_refuses_and_leaves_nothing_and_an_ended_session_frees_it(api, conn):
    slots(conn, 1)
    id8, sid = up(api)
    got = start(api)
    assert got.rc != 0 and got.id8 == "" and driver.is_full(got.out) and ar_state.sids() == [sid]
    assert api.stop(id8)[0]
    assert api.full() == "" and start(api).rc == 0


def test_a_failed_boot_gives_the_slot_back(api, conn, monkeypatch):
    slots(conn, 1)
    ar_helpers.set_knobs(monkeypatch, boot_fail=True)
    got = start(api)
    assert got.rc != 0 and not driver.is_full(got.out)
    ar_helpers.set_knobs(monkeypatch)
    assert api.full() == "" and start(api).rc == 0


def test_two_processes_never_share_the_last_slot(api, conn, tmp_path):
    """둘 다 빈자리를 본 뒤에 함께 적으러 간다. 다섯 번 다 하나만 뜬다."""
    slots(conn, 1)
    code = f"""import sys, os, time, uuid, json
sys.path[:0] = {[WD, os.path.dirname(HERE)]!r}
import ar_state
at, me = sys.argv[1:]
s = dict(sid=str(uuid.uuid4()), phase="boot", pid=0, proc_start="", by=[os.getpid(), ar_state.proc_start(os.getpid())], heir_of=[])
assert ar_state.taken() == set()
open(os.path.join(at, me), "w").close()
while len(os.listdir(at)) < 2:
    time.sleep(0.001)
try:
    ar_state.create(s, 1)
    print("IN", flush=True)
except ar_state.NoRoom as e:
    print("FULL", e, flush=True)
sys.stdin.read()"""
    for i in range(5):
        at = tmp_path / f"race{i}"
        at.mkdir()
        ps = [subprocess.Popen([sys.executable, "-c", code, str(at), str(n)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for n in range(2)]
        said = [p.stdout.readline().split()[0] for p in ps]
        for p in ps:
            p.communicate(timeout=60)
        assert sorted(said) == ["FULL", "IN"]
        assert ar_state.taken() == set()                # 띄우던 쪽이 죽으면 자리도 풀린다


# ── 잇기 ────────────────────────────────────────────────

def test_resume_needs_a_slot_too(api, conn, monkeypatch):
    slots(conn, 1)
    id8, sid = up(api)
    api.stop(id8)
    other = up(api)[0]
    got = api.resume(sid, "둘째", "/tmp")
    assert not got.ok and driver.is_full(got.out) and api.session_row(id8)["pid"] == 0
    api.stop(other)
    assert api.resume(sid, "둘째", "/tmp").ok
    assert ar_state.read(sid)["waking"] == [] and ar_state.taken() == {sid}


def test_a_failed_resume_gives_the_slot_back(api, conn, monkeypatch):
    slots(conn, 1)
    id8, sid = up(api)
    api.stop(id8)
    ar_helpers.set_knobs(monkeypatch, boot_fail=True)
    got = api.resume(sid, "둘째", "/tmp")
    assert not got.ok and not driver.is_full(got.out)
    assert ar_state.read(sid)["waking"] == [] and api.full() == ""


def test_a_resuming_session_holds_its_slot_before_its_supervisor_is_there(api, conn, monkeypatch):
    slots(conn, 1)
    id8, sid = up(api)
    api.stop(id8)
    seen = []
    monkeypatch.setattr(ar_driver, "_spawn", lambda *a, **kw: seen.append((ar_state.taken(), start(api).out)) or (True, ""))
    assert api.resume(sid, "둘째", "/tmp").ok
    assert seen[0][0] == {sid} and driver.is_full(seen[0][1])


def test_two_resumes_of_one_session_use_one_slot(api, conn):
    slots(conn, 1)
    id8, sid = up(api)
    api.stop(id8)
    got = []
    ts = [threading.Thread(target=lambda i=i: got.append(api.resume(sid, f"글 {i}", "/tmp"))) for i in range(3)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert [g.ok for g in got] == [True] * 3, got
    assert ar_state.taken() == {sid} and ar_state.read(sid)["waking"] == []


# ── 이어받는 세션 ─────────────────────────────────────────

def heir(d, old, monkeypatch):
    """브랜치를 가져오고 견주는 일은 `test_ar_heir.py` 가 잰다. 여기는 자리만 본다."""
    monkeypatch.setattr(ar_box, "not_brought", lambda *a: "")
    prepare = ar_box.prepare
    monkeypatch.setattr(ar_box, "prepare", lambda sid, cwd, heir=None: prepare(sid, cwd))
    return start(d, heir=(old, "feat", "c0ffee", "인계"))


def test_an_heir_takes_the_slot_of_its_predecessor(api, conn, monkeypatch):
    slots(conn, 1)
    id8, sid = up(api)
    got = heir(api, id8, monkeypatch)
    assert got.rc == 0, got.out
    new = ar_state.sid_of(got.id8)
    assert ar_state.taken() == {new} and driver.is_full(start(api).out)
    api.stop(id8)
    assert ar_state.taken() == {new} and api.full()


def test_a_replaced_session_that_comes_back_needs_its_own_slot(api, conn, monkeypatch):
    slots(conn, 1)
    id8, sid = up(api)
    new = heir(api, id8, monkeypatch).id8
    api.stop(id8)
    assert driver.is_full(api.resume(sid, "다시", "/tmp").out)
    slots(conn, 2)
    assert api.resume(sid, "다시", "/tmp").ok
    assert ar_state.taken() == {sid, ar_state.sid_of(new)}


# ── 이미 알린 까닭 ─────────────────────────────────────────

def test_the_driver_says_which_refusals_it_has_already_alerted(api, conn, monkeypatch):
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **kw: True)
    m = api.models()
    assert m.told == frozenset()
    ar_rest.start("lab", "502", now=ar_rest.clock())
    m = api.models()
    assert m.told and all(m.refused[x] for x in m.told) and "lab/small" in m.told
    with pytest.raises(driver.Refused) as e:
        driver.fit("api", "lab/small", None)
    assert driver.told(str(e.value))


def test_a_spent_day_is_told_only_after_the_alert(api, conn, monkeypatch):
    """금액을 낮춰서 막힌 날은 아직 아무도 안 알렸다. 핵심이 알려야 한다."""
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **kw: True)
    with conn:
        conn.execute(ar_ledger._INSERT, {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sid": "aaaaaaaa-0000", "place": "lab", "model": "small", "sec": 1.0, "code": 200, "tok_in": 1,
                                         "tok_cached": 0, "tok_out": 1, "usd": 3.0, "src": "bill", "why": "", "gen": ""})
    m = api.models()
    assert "lab/small" in m.refused and m.told == frozenset()
    ar_day.look()
    assert "lab/small" in api.models().told
    defaults.put(conn, "api.daily_usd", "0")
    conn.commit()
    assert "lab/small" in api.models().refused and api.models().told == frozenset()
