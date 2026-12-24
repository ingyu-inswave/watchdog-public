"""기계가 깨울 세션(이슈 #20142) — 판정(`machinewait.of`)과 그것을 읽는 자리들."""
import datetime as dt
import json
import types

import pytest

import batch
import machinewait
import merge_queue
import notify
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
    ({"block": "held"}, ("wait", "held")), ({"live": None}, ("unknown", "registry")),
    # 다른 세션 기다림과 묻지 않고 멈춤(이슈 #20698) — `want` 는 물음 문장, "" 묻지 않았다, None 모른다(지금대로)
    ({"machine": machinewait.Wait("peer", (20682,)), "want": ""}, ("work", "peer")),
    ({"machine": None, "want": "보낼까요?"}, ("wait", "ask")), ({"machine": None, "want": ""}, ("wait", "blocked")),
    ({"machine": None, "want": "", "block": "idle"}, ("wait", "blocked")),
    ({"machine": None, "want": "", "sub_wait": True}, ("work", "sub")),
    ({"machine": None, "want": "", "sub_wait": True, "sub_min": 40}, ("work", "quiet")),
    ({"machine": None, "want": "보낼까요?", "sub_wait": True}, ("wait", "ask")),
    ({"machine": None, "want": "", "block": "card"}, ("wait", "card")), ({"machine": None, "want": "", "block": "held"}, ("wait", "held")),
    ({"machine": None, "want": "", "open_decisions": ((1, "2026-12-09T09:00:00"),)}, ("wait", "decision"))])
def test_session_verdict(kw, want):
    assert sl.verdict(_sig(**kw)) == want


def test_session_status_says_what_it_waits_for():
    s = _sig()
    assert sl.status_line(sl.verdict(s), s, {}) == "#20132 머지 기다림 14분째"


def test_session_status_names_the_session_it_waits_for():
    s = _sig(machine=machinewait.Wait("peer", (20682,)), want="", machine_wait="")
    assert sl.status_line(sl.verdict(s), s, {}) == "#20682 세션 기다림 14분째"


NOW = dt.datetime(2026, 12, 24, 12, 43)
ASKED = "세션 두 개를 다 끌까요?"
PEER = "blocked: #20682 세션의 답을 기다립니다."


def _write(tmp_path, monkeypatch, text, peer=False):
    """턴을 끝낸 글 하나짜리 기록과 잡 상태 — `peer` 면 그 앞에 옆 세션과 주고받은 글이 있다."""
    rows = [{"type": "user", "timestamp": "2026-12-24T03:30:00.000Z", "message": {"content": "시작"}}]
    if peer:
        rows.append({"type": "user", "timestamp": "2026-12-24T03:40:00.000Z", "message": {
            "content": '<cross-session-message from="uds:/x/b.sock" from-name="#20682 뒤로">아직이다</cross-session-message>'}})
    rows.append({"type": "assistant", "timestamp": "2026-12-24T03:42:00.000Z", "message": {"content": [{"type": "text", "text": text}]}})
    f = tmp_path / "t.jsonl"
    f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    monkeypatch.setattr(transcript, "path_for", lambda _sid: str(f))
    monkeypatch.setattr(sl, "job_state", lambda _bg: {"state": "blocked", "tempo": "blocked", "detail": "멈춤"})
    monkeypatch.setattr(sl, "timeline_last", lambda _bg: ("", ""))


ME = {"bg": "aaaaaaaa", "sid": "s1", "status": "idle", "kind": "bg", "name": "#20679", "sock": "/x/a.sock"}
OTHER = {"bg": "bbbbbbbb", "sid": "s2", "status": "busy", "kind": "bg", "name": "#20682 뒤로", "sock": "/x/b.sock"}


def _collect(conn, registry):
    rnd = sl.Round(None, 0, 0, "aaaaaaaa", "s1", "", "", "")
    return sl.collect(conn, rnd, registry=registry, now=NOW, issue=None, issue_live=False, latest=False)


def test_collect_reads_the_question(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "정리했다.\n\n" + ASKED)
    s = _collect(conn, [ME])
    assert s.want == ASKED and s.machine is None and sl.verdict(s) == ("wait", "ask")


def test_collect_reads_that_nothing_was_asked(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "머지까지 끝냈다.")
    s = _collect(conn, [ME])
    assert s.want == "" and sl.verdict(s) == ("wait", "blocked")


def test_collect_sees_the_session_it_waits_for_only_while_it_lives(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, PEER, peer=True)
    s = _collect(conn, [ME, OTHER])
    assert s.machine == ("peer", (20682,)) and sl.verdict(s) == ("work", "peer")
    assert sl.verdict(_collect(conn, [ME])) == ("wait", "blocked")               # 상대가 꺼졌다


def test_collect_carries_the_issue_the_last_line_points_at(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "blocked: 관제소 결정 답 대기 — https://x/issues/2621")
    assert _collect(conn, [ME]).ref == 2621


def test_collect_does_not_open_the_transcript_of_a_working_session(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, ASKED)
    monkeypatch.setattr(sl, "job_state", lambda _bg: {"state": "working", "tempo": "active"})
    monkeypatch.setattr(sl.stuck, "of_path", lambda _p: pytest.fail("열었다"))
    assert _collect(conn, [ME]).want is None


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
    # 묻지 않고 멈췄다와 다른 세션 기다림(이슈 #20698)
    assert transcript.now_line([SAY], reg=IDLE, ask_state="blocked", want="보낼까요?")["kind"] == "ask"
    got = transcript.now_line([SAY], reg=IDLE, ask_state="blocked", want="")
    assert got["kind"] == "still" and "묻는 것 없이 멈췄다" in sessionchat._now_html(got)
    peer = transcript.now_line([SAY], reg=IDLE, ask_state="blocked", want="", machine=machinewait.Wait("peer", (20682,)))
    assert peer["kind"] == "peer" and "#20682 세션이 답하면" in sessionchat._now_html(peer)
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
                          emit_fn=lambda **kw: sent.append(kw) or True, stop_fn=lambda ids: {b: tick.Stop("machine") for b in machine & set(ids)})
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
                      lambda ids: [{"bg_id": b, "issue_id": 7, "title": "작업"} for b in ids], emit_fn=lambda **kw: sent.append(kw) or True, stop_fn=boom)
    assert len(sent) == 1


def _stop(conn, monkeypatch, iid=7, **kw):
    """판정 재료 하나를 `_stops` 에 넣는다."""
    s = _sig(**{"machine": None, **kw})
    c = types.SimpleNamespace(sig=s, v=sl.verdict(s), rnd=sl.Round(iid, 1, 1, "a1b2c3d4", "s1", "", "", ""))
    monkeypatch.setattr(sl, "context_for", lambda _c, _bg: (c, []))
    return tick._stops(["a1b2c3d4"])["a1b2c3d4"]


@pytest.mark.parametrize("kw,state,gist", [
    ({"want": "보낼까요?"}, "blocked", "보낼까요?"), ({"want": ""}, "still", "머지 대기"), ({"want": None}, "blocked", tick.UNREAD_GIST),
    ({"block": None, "want": None}, "blocked", tick.UNREAD_GIST), ({"live": None, "want": None}, "blocked", tick.UNREAD_GIST),
    ({"machine": machinewait.Wait("peer", (20682,)), "want": ""}, "machine", ""), ({"block": "limit"}, "machine", ""),
    ({"block": "card"}, "blocked", "질문 카드에 답을 기다린다"), ({"block": "perm"}, "blocked", "권한 요청에서 멈췄다"),
    ({"want": "", "sub_wait": True}, "machine", ""), ({"want": "", "sub_wait": True, "sub_min": 40}, "still", "머지 대기"),
    ({"want": "보낼까요?", "sub_wait": True}, "blocked", "보낼까요?")])
def test_phone_sorts_the_blocked_sessions(conn, monkeypatch, kw, state, gist):
    assert _stop(conn, monkeypatch, **kw)[:2] == (state, gist)


def test_question_alert_opens_the_talk_and_decision_alert_names_the_decision(conn, monkeypatch):
    iid = _issue(conn, "묻는 이슈")
    assert _stop(conn, monkeypatch, iid, want="보낼까요?").path == f"/issues/{iid}/talk"
    did = tracker.add_decision(conn, iid, title="어느 길로 갈까", body="")
    assert _stop(conn, monkeypatch, iid, want="", open_decisions=((did, "x"),)) == ("blocked", "어느 길로 갈까", "")


def test_session_that_points_at_another_issues_decision(conn, monkeypatch):
    other = _issue(conn, "결정이 달린 이슈")
    assert _stop(conn, monkeypatch, want="", ref=other).state == "still"          # 이미 답한 결정이다
    tracker.add_decision(conn, other, title="문구를 정한다", body="")
    assert _stop(conn, monkeypatch, want="", ref=other) == ("blocked", "문구를 정한다", f"/issues/{other}")


def test_question_mark_beats_the_pointed_decision_but_a_request_does_not(conn, monkeypatch):
    other = _issue(conn, "결정이 달린 이슈")
    tracker.add_decision(conn, other, title="문구를 정한다", body="")
    assert _stop(conn, monkeypatch, want="하실 일: 메일 확인", ref=other).gist == "문구를 정한다"
    assert _stop(conn, monkeypatch, want="보낼까요?", ref=other).gist == "보낼까요?"


def test_question_beats_the_merge_wait(conn, waiting, tmp_path, monkeypatch):
    """머지를 기다리는 세션도 글로 물었으면 사람 차례다 — 부탁까지 그렇게 보면 「머지되면 …하시면 됩니다」가 사람을 부른다."""
    me, _rival, _rid = waiting
    for text, want in ((ASKED, None), ("머지되면 화면을 열어 주시면 됩니다.", W._replace(ids=(_rival,)))):
        _write(tmp_path, monkeypatch, text)
        rnd = sl.Round(me, 1, 1, "aaaaaaaa", "s1", "", "", "")
        s = sl.collect(conn, rnd, registry=[ME], now=NOW, issue=dict(tracker.get(conn, me)), issue_live=True, latest=True)
        assert s.machine == want
        assert sessionchat.rest_of(conn, me, "blocked", sl.stuck.of_path(str(tmp_path / "t.jsonl")), [ME])[0] == want


def test_dead_session_that_asked_is_still_a_question(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "정리했다.\n\n" + ASKED)
    assert _stop(conn, monkeypatch, live=False, block="", want=None)[:2] == ("blocked", ASKED)


def test_one_broken_verdict_does_not_spoil_the_others(conn, monkeypatch):
    def look(_c, bg):
        if bg == "bbbbbbbb":
            raise RuntimeError("못 읽음")
        s = _sig(machine=None, want="")
        return types.SimpleNamespace(sig=s, v=sl.verdict(s), rnd=sl.Round(7, 1, 1, bg, "s1", "", "", "")), []
    monkeypatch.setattr(sl, "context_for", look)
    got = tick._stops(["aaaaaaaa", "bbbbbbbb"])
    assert got["aaaaaaaa"].state == "still" and got["bbbbbbbb"] == ("blocked", tick.UNREAD_GIST, "")


def test_still_goes_quietly_and_a_later_question_still_rings(tmp_path):
    sp, sent, now = tmp_path / "s.json", [], {}

    def go(state, *stop):
        now["s"] = tick.Stop(state, *stop)
        tick.check_agents(lambda: [{"id": "a1b2c3d4", "state": "blocked"}], str(sp), lambda ids: [{"bg_id": b, "issue_id": 7, "title": "작업"} for b in ids],
                          emit_fn=lambda **kw: sent.append(kw) or True, stop_fn=lambda ids: {b: now["s"] for b in ids})
        return [(s["lane"] if "lane" in s else "ask", s["prio"], s["gist"], s["dedup"].split(":")[0]) for s in sent]
    quiet = ("result", 3, "묻지 않고 멈췄다 — 정리함", "still")
    assert go("still", "정리함") == [quiet] and sent[0]["url"].endswith("/issues/7/talk")
    assert go("still", "정리함") == [quiet]
    assert go("blocked", "보낼까요?", "/issues/7/talk") == [quiet, ("ask", 4, "보낼까요?", "blocked")]
    assert go("still", "정리함")[2:] == [quiet]                            # 답을 받고 묻지 않은 채 다시 멈췄다


def _agents_round(conn, tmp_path, stop):
    """감시 회차 하나 — 막힌 세션 하나를 진짜 원장에 알리고 곧바로 거두기를 돈다 → 폰에 떠 있는 알림의 요지들."""
    tick.check_agents(lambda: [{"id": "a1b2c3d4", "state": "blocked" if stop else "working"}], str(tmp_path / "s.json"),
                      lambda ids: [{"bg_id": b, "issue_id": None, "title": "작업"} | {"issue_id": conn.execute("SELECT MIN(id) FROM issue").fetchone()[0]} for b in ids],
                      stop_fn=lambda ids: {b: stop for b in ids})
    retract.sweep(conn, agents_state=json.loads((tmp_path / "s.json").read_text()))
    return [r["body"] for r in conn.execute("SELECT body FROM notification WHERE sent=1 AND cleared_at IS NULL ORDER BY id")]


def test_answered_question_leaves_the_phone_and_the_next_one_rings(conn, tmp_path, monkeypatch):
    """답하고 5분 안에 다시 멈추면 감시 회차는 그 사이를 못 본다 — 폰에는 지금 묻는 것만 남아야 한다."""
    _issue(conn, "작업")
    monkeypatch.setattr(notify, "_dispatch", lambda note, *a, **k: True)
    monkeypatch.setattr(notify, "gate_of", lambda *a, **k: "")
    monkeypatch.setattr(retract, "_clearers", lambda: [("x", lambda seq: True)])
    tracker.setting_set(conn, retract.FROM_KEY, "0")
    q = lambda s: tick.Stop("blocked", s, "/issues/1/talk")   # noqa: E731
    assert _agents_round(conn, tmp_path, q("A 를 지울까요?")) == ["A 를 지울까요?"]
    assert _agents_round(conn, tmp_path, q("A 를 지울까요?")) == ["A 를 지울까요?"]
    assert _agents_round(conn, tmp_path, q("B 도 지울까요?")) == ["B 도 지울까요?"]
    assert _agents_round(conn, tmp_path, tick.Stop("still", "정리함")) == []      # 방금 온 알림이 있어 몰림으로 접는다
    assert _agents_round(conn, tmp_path, q("A 를 지울까요?")) == ["A 를 지울까요?"]
    assert _agents_round(conn, tmp_path, None) == []


def test_alerts_stay_until_the_thing_they_say_is_over(conn):
    def gone(dedup, state):
        return retract._session_blocked(conn, {"dedup": dedup, "id": 1}, {"a1b2c3d4": state})
    q, st = "blocked:a1b2c3d4:0f0f0f0f", "still:a1b2c3d4"
    assert [gone(q, s) for s in ("blocked", "still", "machine", "working")] == [False, True, True, True]
    assert [gone(st, s) for s in ("still", "blocked", "machine", "working")] == [False, True, True, True]


def test_stamp_moves_when_the_other_session_goes_away(conn, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, PEER, peer=True)
    monkeypatch.setattr(sessionchat.stuck.time, "time", lambda: NOW.timestamp())
    me = _issue(conn, "기다리는 이슈")
    st = [sessionchat.state_stamp(conn, me, {"state": "blocked"}, path=str(tmp_path / "t.jsonl"), registry=reg) for reg in ([ME, OTHER], [ME])]
    assert st[0][1] == (("peer", (20682,)), "") and st[1][1] == (None, "")
