"""기계가 깨울 세션(이슈 #20142) — 판정(`machinewait.of`)과 그것을 읽는 자리들."""
import datetime as dt
import json

import pytest

import batch
import machinewait
import merge_queue
import retract
import sessionchat
import sessionlist as sl
import talklist
import tick
import tracker
import transcript

W = machinewait.Wait("merge", (20132,))


@pytest.fixture
def conn():
    machinewait._MEMO.clear()
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, title, tags="", state="doing"):
    iid = tracker.create(conn, title, size="S", tags=tags)
    tracker.update(conn, iid, state=state)
    return iid


def _req(conn, iid, branch, state, at=None):
    at = at or dt.datetime.now().isoformat(timespec="seconds")
    cur = conn.execute("INSERT INTO merge_request (issue_id, repo, branch, base, state, created, updated) VALUES (?,?,?,?,?,?,?)",
                       (iid, "watchdog", branch, "main", state, at, at))
    conn.commit()
    return cur.lastrowid


def _state(conn, rid, state):
    conn.execute("UPDATE merge_request SET state=? WHERE id=?", (state, rid))
    conn.commit()


def _of(conn, iid):
    return machinewait.of(conn, dict(tracker.get(conn, iid)))


@pytest.fixture
def waiting(conn):
    """#20133 꼴 — `merge-request --wait` 로 이미 닫힌 상대 이슈의 열린 요청을 기다린다. (이슈, 상대, 요청)."""
    rival = _issue(conn, "상대")
    rid = _req(conn, rival, "rival", "approved")
    me = _issue(conn, "기다리는 이슈")
    assert tracker.add_dep(conn, me, rival) is None
    tracker.update(conn, rival, state="done")
    tracker.add_event(conn, "conflict_merge_wait", issue_id=me, detail=str(rid))
    assert tracker.add_issue_tag(conn, me, "wait:merge")
    return me, rival, rid


def test_waits_for_the_rival_merge(conn, waiting):
    me, rival, rid = waiting
    assert _of(conn, me) == ("merge", (rival,)) and machinewait.text(_of(conn, me)) == f"#{rival} 머지 기다림"
    _state(conn, rid, "running")
    assert _of(conn, me) == ("merge", (rival,))


def test_canceled_merge_is_mine(conn, waiting):
    me, _rival, rid = waiting
    _state(conn, rid, "canceled")
    assert _of(conn, me) is None


@pytest.mark.parametrize("rep,want", [({"key": "repairing"}, True), ({"key": "repair_wait"}, True), ({"key": "repair_wait", "stuck": "lane"}, False),
                                      ({"key": "failed"}, False), ({"key": "repair_idle"}, False)])
def test_failed_merge_follows_the_queue_verdict(conn, waiting, monkeypatch, rep, want):
    me, _rival, rid = waiting
    _state(conn, rid, "failed")
    monkeypatch.setattr(merge_queue, "repair_map", lambda c, rows: {rid: rep})
    assert (_of(conn, me) is not None) is want


def test_failed_merge_without_repair_is_mine(conn, waiting):
    me, _rival, rid = waiting
    _state(conn, rid, "failed")
    assert _of(conn, me) is None


def test_reregistered_merge_comes(conn, waiting):
    me, rival, rid = waiting
    _state(conn, rid, "failed")
    _req(conn, rival, "rival", "approved")
    assert _of(conn, me) == ("merge", (rival,))


def test_landed_merge_waits_only_while_waking(conn, waiting):
    """방금 들어온 머지는 관제소가 깨우는 중이다. 유예가 지나도 안 깨면 사람 몫이다."""
    me, rival, rid = waiting
    _state(conn, rid, "merged")
    assert _of(conn, me) is not None
    old = (dt.datetime.now() - dt.timedelta(hours=2)).isoformat(timespec="seconds")
    conn.execute("UPDATE merge_request SET updated=?", (old,))
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN done_at<>'' THEN ? ELSE done_at END", (old, old))
    conn.commit()
    assert _of(conn, me) is None


def test_human_grounds_win(conn, waiting):
    me, _rival, _rid = waiting
    row = dict(tracker.get(conn, me))
    for tags in ("wait:merge,wait:decision", "wait:merge,hold:no-launch", "hold:no-launch", "wait:decision", "wait:slot", ""):
        assert machinewait.of(conn, {**row, "tags": tags}) is None, tags
    assert machinewait.of(conn, {**row, "state": "hold"}) is None
    assert machinewait.of(conn, {**row, "state": "done"}) is None
    assert machinewait.of(conn, {**row, "tags": "wait:push"}) == ("push", ())


def test_open_decision_wins(conn, waiting, monkeypatch):
    me, _rival, _rid = waiting
    monkeypatch.setattr(tracker, "unanswered_decisions", lambda c, i: [{"seq": 1}])
    assert _of(conn, me) is None


def test_own_request_awaiting_approval_is_mine(conn, waiting):
    me, _rival, _rid = waiting
    _req(conn, me, "mine", "waiting")
    assert _of(conn, me) is None


def test_failed_wake_is_mine(conn, waiting):
    me, _rival, _rid = waiting
    tracker.add_log(conn, me, "[머지 재개 실패] #1 머지 뒤 — launch-blocked: 자리 없음")
    assert _of(conn, me) is None


def test_own_merge(conn):
    me = _issue(conn, "자기 머지")
    rid = _req(conn, me, "mine", "approved")
    tracker.add_event(conn, "self_merge_wait", issue_id=me, detail=str(rid))
    assert tracker.add_issue_tag(conn, me, "wait:merge")
    assert _of(conn, me) == ("merge", ()) and machinewait.text(_of(conn, me)) == "머지 기다림"
    _state(conn, rid, "failed")
    assert _of(conn, me) is None


def _old(conn, rid):
    conn.execute("UPDATE merge_request SET updated='2026-01-01T00:00:00' WHERE id=?", (rid,))
    conn.commit()


def test_landed_long_ago_is_mine_even_if_the_rival_is_open(conn, waiting):
    me, rival, rid = waiting
    tracker.update(conn, rival, state="doing")
    _state(conn, rid, "merged")
    assert _of(conn, me) is not None
    _old(conn, rid)
    assert _of(conn, me) is None


def test_canceled_then_registered_again(conn, waiting):
    me, rival, rid = waiting
    _state(conn, rid, "canceled")
    _req(conn, rival, "rival2", "approved")
    assert _of(conn, me) == ("merge", (rival,))


def test_another_open_dependency_blocks_the_wake(conn, waiting):
    """깨우는 쪽은 미완 선행이 남으면 보류한다 — 기다리던 머지가 들어와도 안 깬다."""
    me, rival, rid = waiting
    other = _issue(conn, "열린 선행")
    assert tracker.add_dep(conn, me, other) is None
    assert _of(conn, me) is None
    assert [r["id"] for r in batch.merge_waiters(conn, rival, rid)[0]] == []
    tracker.update(conn, other, state="done")
    assert [r["id"] for r in batch.merge_waiters(conn, rival, rid)[0]] == [me] and _of(conn, me) == ("merge", (rival,))


def test_several_dependencies(conn):
    a, b, me = _issue(conn, "A"), _issue(conn, "B"), _issue(conn, "후행")
    for d in (a, b):
        assert tracker.add_dep(conn, me, d) is None
    assert tracker.add_issue_tag(conn, me, "wait:merge")
    ra, rb = _req(conn, a, "a", "approved"), _req(conn, b, "b", "failed")
    assert _of(conn, me) is None                       # A 가 들어와도 열린 B 가 막는다
    _state(conn, rb, "approved")
    assert _of(conn, me) == ("merge", (a, b))
    tracker.update(conn, a, state="done")
    _state(conn, ra, "merged")
    _old(conn, ra)
    assert _of(conn, me) == ("merge", (b,))            # 끝난 번호는 안 센다
    _state(conn, rb, "canceled")
    assert _of(conn, me) is None


def test_open_dependency_that_landed_a_pan_still_comes(conn):
    dep, me = _issue(conn, "여러 판"), _issue(conn, "후행")
    assert tracker.add_dep(conn, me, dep) is None
    assert tracker.add_issue_tag(conn, me, "wait:merge")
    _old(conn, _req(conn, dep, "p1", "merged"))
    assert _of(conn, me) == ("merge", (dep,))


def test_requirement_is_not_woken(conn, waiting):
    me, _rival, _rid = waiting
    assert machinewait.of(conn, {**dict(tracker.get(conn, me)), "is_req": 1}) is None


def test_waiting_again_after_a_failed_wake(conn, waiting):
    me, rival, rid = waiting
    tracker.add_log(conn, me, "[머지 재개 실패] #1 머지 뒤 — launch-blocked: 자리 없음")
    conn.execute("UPDATE issue_log SET at='2026-01-01T00:00:00' WHERE issue_id=?", (me,))
    conn.commit()
    assert _of(conn, me) == ("merge", (rival,))


def test_waits_for_a_dependency_not_registered_yet(conn):
    dep, me = _issue(conn, "선행"), _issue(conn, "후행")
    assert tracker.add_dep(conn, me, dep) is None
    assert tracker.add_issue_tag(conn, me, "wait:merge")
    assert _of(conn, me) == ("merge", (dep,))
    rid = _req(conn, dep, "d", "canceled")
    assert _of(conn, me) is None
    _state(conn, rid, "running")
    assert _of(conn, me) == ("merge", (dep,))


def test_peek_remembers_but_follows_the_issue(conn, waiting):
    me, rival, rid = waiting
    assert machinewait.peek(conn, me) == ("merge", (rival,))
    _state(conn, rid, "canceled")
    assert machinewait.peek(conn, me) == ("merge", (rival,))      # 5초 안
    tracker.claim_issue_tag(conn, me, "wait:merge")
    assert machinewait.peek(conn, me) is None                     # 꼬리표가 떨어지면 바로


# ── 세션 목록 ──
def _sig(**kw):
    base = dict(live=True, open_decisions=(), block="ask", block_min=14, tempo="blocked", detail="머지 대기", relaunch=False, sub_wait=False,
                quiet_min=14, machine_wait="wait:merge", machine=W)
    return sl.Signals(**{**base, **kw})


@pytest.mark.parametrize("kw,want", [
    ({}, ("work", "merge")), ({"block": "idle"}, ("work", "merge")), ({"machine": machinewait.Wait("push", ())}, ("work", "push")),
    ({"machine": None}, ("wait", "ask")), ({"machine": None, "block": "idle"}, ("wait", "blocked")),
    ({"open_decisions": ((1, "2026-12-09T09:00:00"),)}, ("wait", "decision")),
    ({"block": "card"}, ("wait", "card")), ({"block": "perm"}, ("wait", "perm")), ({"block": "limit"}, ("wait", "limit")),
    ({"block": "held"}, ("wait", "held")), ({"live": None}, ("unknown", "registry"))])
def test_session_verdict(kw, want):
    assert sl.verdict(_sig(**kw)) == want


def test_session_status_says_what_it_waits_for():
    s = _sig()
    assert sl.status_line(sl.verdict(s), s, {}) == "#20132 머지 기다림 14분째"


def test_marks_do_not_look_busy():
    assert 'class="mk"' in sl.mark(["merge"]) and 'class="mk ink open"' in sl.mark(["merge", "quiet"]) and "mk ok" in sl.mark(["merge", "working"])


def test_talk_list_word():
    r = talklist.TalkRow(20133, "제목", "doing", "work", 1, "2026-12-09 09:18:00", "", "")
    assert '<span class="tl-k">머지 기다림</span>' in talklist._row_html(r, ["merge"])
    assert '<span class="tl-k">일하는 중</span>' in talklist._row_html(r, ["merge", "working"])
    assert '<span class="tl-k">조용함</span>' in talklist._row_html(r, ["quiet"])


# ── 대화 면 ──
SAY = {"type": "assistant", "timestamp": "2026-12-09T00:18:30.000Z", "message": {"content": [{"type": "text", "text": "blocked: #20132 머지 대기"}]}}
IDLE = {"status": "idle", "status_at": 1}


def test_now_line():
    got = transcript.now_line([SAY], reg=IDLE, ask_state="blocked", machine=W)
    assert got["kind"] == "merge"
    html = sessionchat._now_html(got)
    assert "머지 기다림" in html and "#20132 머지가 들어오면" in html and "나를 기다림" not in html
    assert "&quot;ref&quot;:&quot;#20132&quot;" in sessionchat.sig_attrs(got, [SAY], [], 0)
    assert transcript.now_line([SAY], reg=IDLE, ask_state="blocked")["kind"] == "ask"
    assert transcript.now_line([SAY], reg=IDLE, machine=W)["kind"] == "idle"
    assert transcript.now_line([SAY], reg=IDLE, ask_state="blocked", machine=W, killing=True)["sub"] == "kill"
    assert transcript.now_line([SAY], reg=IDLE, ask_state="blocked", machine=W, perm_open=True)["kind"] == "perm"
    for k, word in machinewait.WORD.items():
        assert sessionchat.NOW_KIND[k][2] == word


def test_stamp_moves_when_the_wait_becomes_mine(conn, waiting):
    me, _rival, rid = waiting
    a = sessionchat.state_stamp(conn, me, {"state": "blocked"})
    _state(conn, rid, "canceled")
    machinewait._MEMO.clear()
    assert a != sessionchat.state_stamp(conn, me, {"state": "blocked"})


# ── 폰 알림 ──
def test_phone_is_silent_until_it_is_mine(tmp_path):
    sp, sent, machine = tmp_path / "s.json", [], {"a1b2c3d4"}

    def go():
        tick.check_agents(lambda: [{"id": "a1b2c3d4", "state": "blocked"}], str(sp), lambda ids: [{"bg_id": b, "issue_id": 7, "title": "작업"} for b in ids],
                          emit_fn=lambda **kw: sent.append(kw) or True, machine_fn=lambda ids: machine & set(ids))
        return json.loads(sp.read_text())
    assert go() == {"a1b2c3d4": "machine"} and not sent
    assert retract._session_blocked(None, {"dedup": "blocked:a1b2c3d4"}, {"a1b2c3d4": "machine"}) is True      # 앞서 간 알림은 거둔다
    machine.clear()                                                                                            # 기다리던 머지가 실패했다
    assert go() == {"a1b2c3d4": "blocked"} and len(sent) == 1
    go()
    assert len(sent) == 1


def test_phone_rings_when_the_verdict_fails(tmp_path):
    sent = []

    def boom(_ids):
        raise RuntimeError("못 읽음")
    tick.check_agents(lambda: [{"id": "a1b2c3d4", "state": "blocked"}], str(tmp_path / "s.json"),
                      lambda ids: [{"bg_id": b, "issue_id": 7, "title": "작업"} for b in ids], emit_fn=lambda **kw: sent.append(kw) or True, machine_fn=boom)
    assert len(sent) == 1
