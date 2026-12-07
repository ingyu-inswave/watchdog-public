"""결정에 답하면 그 폰 알림을 바로 거둔다(이슈 #2411) — tick 쓸기(5분)를 기다리지 않는다.

진짜 ntfy 로는 안 보낸다 — 거두기 함수는 기록기를 `notify._CLEARERS` 에 꽂는다(루트 conftest 가 테스트마다 비운다).
스레드는 시험 안에서 끝까지 기다린다 — 시험이 끝난 뒤 돌면 monkeypatch 가 풀린 라이브 DB 에 닿는다."""
import threading
import time

import pytest

import notify
import retract
import tracker
from helpers import new_issue

BASE = "https://wd.test:8097"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def clears(monkeypatch):
    """켠 발송처 `ntfy` 에 기록기 거두기 함수를 꽂고, 띄운 거두기 스레드를 모아 시험 끝에 기다린다."""
    rec = {"calls": [], "ok": True, "threads": []}
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": lambda seq: rec["calls"].append(seq) or rec["ok"]})
    real = retract.clear_decisions_soon

    def spy():
        t = real()
        if t is not None:
            rec["threads"].append(t)
        return t
    monkeypatch.setattr(retract, "clear_decisions_soon", spy)
    yield rec
    for t in rec["threads"]:
        t.join(10)


def _join(rec):
    for t in rec["threads"]:
        t.join(10)
        assert not t.is_alive()


def _sent_decision_note(conn, did, iid):
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,url,issue_id,sent) VALUES(?,?,?,?,?,1)",
        (tracker._now(), "decision", f"🧭 결정 필요: #{iid} x", f"{BASE}/decisions?d={did}", iid))
    conn.commit()
    return cur.lastrowid


def _cleared(conn, nid):
    return conn.execute("SELECT cleared_at FROM notification WHERE id=?", (nid,)).fetchone()["cleared_at"]


def _ready(conn):
    """시작점을 0 으로 — 배포 뒤 첫 쓸기를 이미 지난 원장."""
    tracker.setting_set(conn, retract.FROM_KEY, "0")


def test_answer_on_decision_page_clears_its_notification_right_away(conn, clears):
    import decisions as dmod
    _ready(conn)
    iid = new_issue(conn, "결정 이슈")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    nid = _sent_decision_note(conn, did, iid)
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["2"]})
    assert code in (200, 302)
    _join(clears)
    assert clears["calls"] == [f"n{nid}"]
    assert _cleared(conn, nid) is not None


def test_accept_all_proposals_clears_each_notification(conn, clears):
    import decisions as dmod
    _ready(conn)
    iid = new_issue(conn, "제안 둘")
    d1 = tracker.add_decision(conn, iid, title="하나", body="b", options=["가", "나"], default_opt=1)
    d2 = tracker.add_decision(conn, iid, title="둘", body="b", options=["가", "나"], default_opt=2)
    n1, n2 = _sent_decision_note(conn, d1, iid), _sent_decision_note(conn, d2, iid)
    _c, obj, _loc = dmod.handle_accept_proposals(iid, {"d": [f"{d1}:1", f"{d2}:2"]})
    assert sorted(obj["ok"]) == sorted([d1, d2])
    _join(clears)
    assert sorted(clears["calls"]) == sorted([f"n{n1}", f"n{n2}"])


def test_confirm_default_clears_its_notification(conn, clears):
    """기본값 확정 길(배치 자동 확정·CLI 일괄 기본값)도 같은 자리에서 거둔다."""
    import decisions as dmod
    _ready(conn)
    iid = new_issue(conn, "기본값")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"], default_opt=1)
    nid = _sent_decision_note(conn, did, iid)
    assert dmod.confirm_default(conn, tracker.get_decision(conn, did), by="user")
    _join(clears)
    assert clears["calls"] == [f"n{nid}"]


def test_open_decision_and_other_kinds_are_not_cleared(conn, clears):
    """답한 직후 쓸기는 결정 종류만 보고, 같은 판정(`resolved`)이라 아직 열린 결정은 안 거둔다."""
    import decisions as dmod
    _ready(conn)
    iid = new_issue(conn, "둘")
    answered = tracker.add_decision(conn, iid, title="답할 것", body="b", options=["가", "나"])
    still = tracker.add_decision(conn, iid, title="남는 것", body="b", options=["가", "나"])
    n_ans, n_open = _sent_decision_note(conn, answered, iid), _sent_decision_note(conn, still, iid)
    tracker.add_log(conn, iid, "x")
    conn.execute("INSERT INTO notification(at,kind,title,dedup,sent) VALUES(?,?,?,?,1)",
                 (tracker._now(), "watch_fail", "🔴 ntfy", "watch:ntfy"))
    conn.commit()
    dmod.handle_answer(answered, {"opt": ["1"]})
    _join(clears)
    assert clears["calls"] == [f"n{n_ans}"]
    assert _cleared(conn, n_open) is None


def test_answer_is_not_held_by_a_slow_or_dead_sink(conn, clears, monkeypatch):
    """거두기는 답 요청 밖 스레드다 — 발송처가 느려도 답은 바로 저장되고 돌아온다. 실패하면 행은 남아 tick 이 다시 본다."""
    import decisions as dmod
    _ready(conn)
    gate = threading.Event()

    def slow(seq):
        gate.wait(5)
        return False
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": slow})
    iid = new_issue(conn, "느린 발송처")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    nid = _sent_decision_note(conn, did, iid)
    t0 = time.monotonic()
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["1"]})
    assert code in (200, 302) and time.monotonic() - t0 < 2
    assert tracker.get_decision(conn, did)["state"] == "answered"
    gate.set()
    _join(clears)
    assert _cleared(conn, nid) is None


def test_sweep_flushes_once_after_all_clears(conn, clears, monkeypatch):
    """모아 보내는 거두기(`fn.flush`, 이슈 #2428)는 표지를 다 넘긴 뒤 한 번 부른다. 거둘 행이 없어도 부르고, 실패가 쓸기를 안 깬다."""
    _ready(conn)
    seen = []

    def fn(seq):
        seen.append(seq)
        return True
    fn.flush = lambda: seen.append("flush")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": fn})
    iid = new_issue(conn, "둘")
    dids = [tracker.add_decision(conn, iid, title=t, body="b", options=["가", "나"]) for t in ("a", "b")]
    nids = [_sent_decision_note(conn, d, iid) for d in dids]
    conn.execute("UPDATE issue_decision SET state='answered'")
    conn.commit()
    retract.sweep(conn, agents_state={})
    assert seen == [f"n{n}" for n in nids] + ["flush"]
    retract.sweep(conn, agents_state={})
    assert seen[-2:] == ["flush", "flush"]

    def boom():
        raise OSError("x")
    fn.flush = boom
    assert retract.sweep(conn, agents_state={}) == []


def test_no_thread_without_a_clearer():
    """켠 발송처에 거두기 함수가 없으면(시험 기본, discord) 스레드를 안 띄운다."""
    assert retract.clear_decisions_soon() is None


def test_sweep_kinds_narrows_candidates(conn, clears):
    _ready(conn)
    conn.execute("INSERT INTO notification(at,kind,title,dedup,sent) VALUES(?,?,?,?,1)",
                 (tracker._now(), "watch_fail", "🔴 ntfy", "watch:ntfy"))
    conn.execute("INSERT INTO notification(at,kind,title,dedup,sent) VALUES(?,?,?,?,1)",
                 (tracker._now(), "watch_ok", "✅ ntfy", "watch:ntfy"))
    conn.commit()
    assert retract.sweep(conn, agents_state={}, kinds=("decision",)) == []
    assert clears["calls"] == []
    assert retract.sweep(conn, agents_state={}, kinds=("nope",)) == []
