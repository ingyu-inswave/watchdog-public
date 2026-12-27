"""이슈 #20676 판 7 task 11 — 계정의 여유를 세션이 뜨는 PC 의 것으로 잰다."""
import json
import time

import pytest

import acctroom
import batch
import config
import launchgate
import limitcase
import limitwake
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, local, new, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, here, signed  # noqa: F401 — 픽스처
from test_pcpick import _HERE, loads, mine, ready, two  # noqa: F401 — 픽스처


def acct(name, pct, *, active=False, **kw):
    return {"name": name, "weekly_pct": pct, "session_pct": 1, "active": active, **kw}


def room(hub=10, far=95, *, now=None, at=None, **kw):
    """관제소 PC 는 `a`(쓴 % `hub`), w1 은 `b`(쓴 % `far`)."""
    now = int(now or time.time())
    acctroom.publish([acct("a", hub, active=True), acct("b", far)], now=now, switch_pct=0, next_name="", switched_at=0,
                     pcs={"w1": {"name": "b", "at": at or now, "switched_at": 0, "next": "", **kw}})


# ── 스냅숏 ─────────────────────────────────────────────────────────────────

def test_다른_PC_가_없으면_스냅숏이_글자까지_같다():
    rows = [acct("a", 10, active=True)]
    acctroom.publish(rows, now=1000, switch_pct=95, next_name="", switched_at=3)
    was = open(config.ACCT_ROOM_PATH, "rb").read()
    acctroom.publish(rows, now=1000, switch_pct=95, next_name="", switched_at=3, pcs={})
    assert open(config.ACCT_ROOM_PATH, "rb").read() == was and b"pcs" not in was
    assert acctroom.pcs(now=1000) == []


def test_작업자의_눈으로_읽는다():
    room(hub=10, far=95, now=1000, switched_at=700)
    assert acctroom.read(now=1000)[:2] == (10, "a") and acctroom.read(now=1000, pc="w1")[:2] == (95, "b")
    got = acctroom.active(now=1000, pc="w1")
    assert (got["name"], got["weekly"], got["switched_at"]) == ("b", 95, 700)
    assert [r["name"] for r in acctroom.rows(now=1000, pc="w1")["rows"] if r["active"]] == ["b"]
    assert acctroom.pcs(now=1000) == ["w1"]


@pytest.mark.parametrize("kw", [{"at": 1}, {"name": "남의 것"}, {"name": ""}])
def test_모르는_작업자의_계정은_모른다(kw):
    room(now=10_000, **kw)
    assert acctroom.read(now=10_000, pc="w1") is None and acctroom.active(now=10_000, pc="w1") is None and acctroom.pcs(now=10_000) == []
    assert acctroom.read(now=10_000, pc="w9") is None


# ── 발사 ───────────────────────────────────────────────────────────────────

def test_계정이_찬_PC_로_가는_이슈만_막힌다(conn, two, local):  # noqa: F811
    room(hub=10, far=95)
    stay, go = new(conn), new(conn)
    tracker.add_session(conn, stay, "t", claude_sid=A, bg_id=A[:8], pc="w1")        # 앞 회차가 돈 PC 를 기다린다
    assert sessguard.launch_pc(conn, stay) == "w1"
    assert launchgate.acct_block(conn, "event", iid=stay) == "계정 여유가 없다(w1 의 b 주간 95%, 기준 90%)"
    assert launchgate.is_acct(launchgate.acct_block(conn, "event", iid=stay))
    assert launchgate.acct_block(conn, "event", iid=go) is None
    rows = [tracker.get(conn, i) for i in (stay, go)]
    assert [r["id"] for r in launchgate.split(conn, "event", rows)] == [go] and not launchgate.all_full(conn, "event")


def test_관제소_PC_의_계정이_차도_작업자로_가는_것은_뜬다(conn, two, local):  # noqa: F811
    room(hub=95, far=10)
    iid = new(conn)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    assert launchgate.acct_block(conn, "event", iid=iid) is None and launchgate.acct_block(conn, "event")


def test_새_이슈는_계정에_여유가_있는_PC_를_먼저_고르고_모르면_막지_않는다(conn, two, local):  # noqa: F811
    iid = new(conn)
    room(hub=95, far=95)
    assert sessguard.launch_spot(conn, iid) == ("w2", "계정에 여유가 있다", "")     # w2 는 모른다
    acctroom.publish([acct("a", 95, active=True)], pcs={pc: {"name": "a", "at": int(time.time())} for pc in ("w1", "w2")})
    assert sessguard.launch_spot(conn, iid) == ("w1", "덜 바쁘다", "")              # 모두 찼다 — 저절로 가는 발사는 계정의 문이 세운다
    assert "w1 의 a" in launchgate.acct_block(conn, "event", iid=iid)


def test_대기열은_찬_PC_로_갈_앞줄이_있어도_뒤의_것을_띄운다(conn, two, local, monkeypatch):  # noqa: F811
    room(hub=10, far=95)
    stay, go = new(conn), new(conn)
    tracker.add_session(conn, stay, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    asked = []

    def queue(c, limit=None, pinned=None, **kw):
        asked.append(limit)
        return [tracker.get(c, i) for i in (stay, go)][:limit]
    monkeypatch.setattr(tracker, "launch_queue", queue)
    monkeypatch.setattr(batch.pace, "cap", lambda *a, **k: 1)
    monkeypatch.setattr(batch.pace, "tick_cap", lambda *a, **k: 1)
    monkeypatch.setattr(batch.issues, "_launch_agents", lambda *a, **k: {})
    monkeypatch.setattr(batch.issues, "_live_claude_active_count", lambda *a, **k: 0)
    fired = []
    monkeypatch.setattr(batch.issues, "launch_ready_now", lambda c, i, *a, **k: fired.append(i) or "launched: x")
    batch.fill_launch_queue()
    assert fired == [go] and asked == [None]


def test_플러그인이_없으면_아무것도_안_막는다(conn, two, local):  # noqa: F811
    iid = new(conn)
    assert launchgate.acct_block(conn, "event", iid=iid) is None and not launchgate.all_full(conn, "event")
    assert sessguard.launch_spot(conn, iid) == ("w1", "덜 바쁘다", "")


def test_다른_PC_가_없으면_뜰_PC_를_묻느라_SQL_을_안_쓴다(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    seen = []
    conn.set_trace_callback(seen.append)
    assert launchgate.acct_pc(conn, 1) == "" and not launchgate.many(conn) and seen == []


# ── 깨우기와 판정 ──────────────────────────────────────────────────────────

def wake(conn, tmp_path, cands):  # noqa: F811
    said, logs = {}, []
    got = limitwake.run(conn, now=time.time(), collect=lambda c: cands, post_live=lambda live, text: said.__setitem__(live["sid"], text) or False,
                        resume=None, check_wake=None, log_issue=lambda c, i, line: logs.append(line), notify=lambda *a: None, state_path=str(tmp_path / "woken.json"))
    return got[0], said, logs


def cand(sid, pc="", why="limit", at=""):
    return {"sid": sid, "bg": sid[:8], "kind": "issue", "issue_id": 1, "job_key": "", "live": {"sid": sid}, "cwd": "", "hit": {"uuid": sid, "why": why, "at": at},
            **({"pc": pc} if pc else {})}


def test_여유가_있는_PC_의_세션만_깨우고_글은_그_PC_의_계정을_댄다(conn, tmp_path):  # noqa: F811
    room(hub=95, far=10)
    n, said, logs = wake(conn, tmp_path, [cand(A), cand(B, "w1")])
    assert n == 1 and list(said) == [B] and "로그인은 b(주간 10%)이다" in said[B] and logs[0].endswith("w1 로그인 b")
    room(hub=10, far=95)
    n, said, _logs = wake(conn, tmp_path, [cand(A), cand(B, "w1")])
    assert n == 1 and list(said) == [A] and "로그인은 a(주간 10%)이다" in said[A]


def test_계정을_모르는_PC_의_세션은_안_깨운다(conn, tmp_path):  # noqa: F811
    room(hub=10, far=10)
    assert wake(conn, tmp_path, [cand(B, "w2")])[0] == 0


def test_로그인_끊김은_그_PC_가_바꾼_때로_본다(conn, tmp_path):  # noqa: F811
    room(far=10, switched_at=int(time.time()) - 60)
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600))
    n, said, _logs = wake(conn, tmp_path, [cand(A, why="login", at=old), cand(B, "w1", why="login", at=old)])
    assert n == 1 and list(said) == [B]


def test_한도_판정도_그_PC_의_계정이다(conn):  # noqa: F811
    room(hub=10, far=95)
    limitcase.clear_cache()
    row = {"limit_why": "limit", "limit_at": "", "limit_resets": "", "limit_window": "weekly", "sid": B, "iid": None}
    assert limitcase.of_row(conn, {**row, "pc": "w1"}, marked=False).now_text.startswith("b 이번 주 한도")
    assert "여유가 생겼다" in limitcase.of_row(conn, row, marked=False).now_text


# ── 관제소가 모르는 계정(고침 1회) ────────────────────────────────────────────

def _booked(conn, pc="w1"):  # noqa: F811
    """`pc` 에서 돌던 이슈에 「계정 여유가 돌아오면」을 걸었다."""
    iid = new(conn)
    tracker.update(conn, iid, state="doing")
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc=pc)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps({"by": "date", "wake": {"k": 0, "date": "", "room": 1, "cond": ""}}))
    return iid


@pytest.mark.parametrize("what", ["strange", "stale", "no-login", "full"])
def test_여유를_알_길이_없는_계정이면_예약을_더_안_기다린다(conn, two, local, monkeypatch, what):  # noqa: F811
    """그 PC 가 관제소의 묶음에 없는 계정으로 로그인했다 — 기다려도 여유가 읽힐 날이 없다. 잠깐 못 읽는 것과 로그인이 없는 것은 전처럼 기다린다."""
    iid, woke = _booked(conn), []
    monkeypatch.setattr(batch, "_room_wake", lambda c, row, wake: woke.append(row["id"]) or "launched")
    monkeypatch.setattr(batch, "_room_wake_run", lambda *a: None)
    room(**{"strange": {"name": "", "id": "ab12"}, "stale": {"name": "", "id": "ab12", "at": 1}, "no-login": {"name": "", "id": ""}, "full": {}}[what])
    assert batch.resume_on_acct()[0] == len(woke) == (what == "strange")
    logs = [r["text"] for r in tracker.logs_for(conn, iid)] if hasattr(tracker, "logs_for") else [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    assert any("w1 의 계정은 관제소가 쓴 양을 모르는 것" in t for t in logs) == (what == "strange")


def test_기다리는_이슈가_여럿이어도_PC_마다_한_번만_묻는다(conn, two, local, monkeypatch):  # noqa: F811
    room(hub=95, far=95)
    for _ in range(4):
        _booked(conn)
    asked, real = [], launchgate.room_state
    monkeypatch.setattr(launchgate, "room_state", lambda c, now=None, pc="": asked.append(pc) or real(c, now=now, pc=pc))
    assert batch.resume_on_acct()[0] == 0 and asked == ["w1"]


def test_대기열을_가를_때_PC_의_형편은_한_번만_읽는다(conn, two, local, monkeypatch):  # noqa: F811
    import pcpick
    room(hub=10, far=95)
    rows = [tracker.get(conn, new(conn)) for _ in range(5)]
    tracker.add_session(conn, rows[0]["id"], "t", claude_sid=A, bg_id=A[:8], pc="w1")
    alone = [sessguard.launch_pc(conn, r["id"]) for r in rows]
    made, real = [], pcpick.Facts
    monkeypatch.setattr(pcpick, "Facts", lambda *a, **k: made.append(1) or real(*a, **k))
    assert [r["id"] for r in launchgate.split(conn, "event", rows)] == [r["id"] for r in rows[1:]] and len(made) == 1
    assert list(launchgate.acct_pcs(conn, [r["id"] for r in rows]).values()) == alone
