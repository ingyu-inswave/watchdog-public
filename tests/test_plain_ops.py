"""대화 하나에 하는 동작 길 `POST /talk/<번호>/<동작>`(이슈 #20544 판 1 Task 9) — 이름·보관·고정·읽음.

이슈로 바꾸기와 되돌리기(`promote`·`unpromote`)는 tests/test_plain_promote.py 가 잰다. 화면 쪽 판단은 tests/test_plainops_js.py 다."""
import datetime as dt
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import dispatch
import issue_file
import issues
import permask
import plainchat
import plaindiff
import plainlist
import plainoutside
import sessguard
import sessionwake
import teampromote
import test_plainlist as T
import tracker
from helpers import LiveConsole

OPS = ("rename", "archive", "unarchive", "pin", "unpin", "seen", "delete")


@pytest.fixture
def agents(monkeypatch):
    """발사 직전 세션 목록의 대역 — `agents[…]` 에 산 세션을 넣는다. 부른 수는 `agents.calls`."""
    class A(dict):
        calls = 0
    a = A()

    def fake():
        a.calls += 1
        return dict(a)
    monkeypatch.setattr(issues, "_launch_agents", fake)
    return a


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def web(monkeypatch, agents):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        yield c


def _post(web, iid, op, token="tok", **fields):
    req = urllib.request.Request(f"{web.base}/talk/{iid}/{op}", method="POST",
                                 data=urllib.parse.urlencode({"token": token, **fields}).encode())
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _ago(**kw):
    return dt.datetime.now().replace(microsecond=0) - dt.timedelta(**kw)


@pytest.mark.parametrize("op", OPS)
def test_token_and_number_are_checked(conn, web, op):
    iid, _sid = T._chat(conn, rows=())
    plain = tracker.create(conn, "보통 이슈", size="S")
    before = plainchat.get(conn, iid)
    code, obj = _post(web, iid, op, token="bad", title="새 이름")
    assert (code, obj["ok"]) == (403, False)
    assert plainchat.get(conn, iid) == before
    for n in (plain, 99999):
        code, obj = _post(web, n, op, title="새 이름")
        assert (code, obj["ok"], obj["error"]) == (404, False, "없는 대화다")
    assert tracker.get(conn, plain)["title"] == "보통 이슈"


def test_rename(conn, web):
    iid, _sid = T._chat(conn, rows=())
    assert _post(web, iid, "rename", title="  새 이름 ") == (200, {"ok": True, "id": iid, "title": "새 이름"})
    assert plainchat.get(conn, iid)["title"] == "새 이름"
    assert _post(web, iid, "rename", title="  ") == (400, {"ok": False, "error": "이름이 비었다"})
    plainchat.promote(conn, iid, "이슈 제목")
    code, obj = _post(web, iid, "rename", title="또")
    assert code == 409 and obj["error"] == "이슈가 된 대화는 이슈 화면에서 이름을 고친다"
    assert plainchat.get(conn, iid)["title"] == "이슈 제목"


def test_pin_and_unpin(conn, web):
    iid, _sid = T._chat(conn, rows=())
    for _twice in range(2):
        assert _post(web, iid, "pin") == (200, {"ok": True, "id": iid})
        assert plainchat.get(conn, iid)["pinned_at"]
    for _twice in range(2):
        assert _post(web, iid, "unpin")[0] == 200
        assert plainchat.get(conn, iid)["pinned_at"] == ""


def test_archive_and_back(conn, web):
    iid, _sid = T._chat(conn, at=_ago(hours=1))
    for _twice in range(2):
        assert _post(web, iid, "archive") == (200, {"ok": True, "id": iid, "undo_sec": plainchat.UNDO_SEC})
        assert plainchat.get(conn, iid)["archived_at"]
    for _twice in range(2):
        assert _post(web, iid, "unarchive")[0] == 200
        assert plainchat.get(conn, iid)["archived_at"] == ""


@pytest.mark.parametrize("cols, word", [({"turn": "work"}, "일하는 중인"),
                                        ({"hold_at": "2026-12-18T09:00:00"}, "보내려고 기다리는 글")])
def test_archive_is_refused_while_busy_or_holding(conn, web, cols, word):
    iid, _sid = T._chat(conn, at=_ago(hours=1), rows=(), **{"turn_at": T._loc(_ago(minutes=1)), **cols})
    code, obj = _post(web, iid, "archive")
    assert code == 409 and not obj["ok"] and word in obj["error"]
    assert plainchat.get(conn, iid)["archived_at"] == ""


def test_archive_reads_the_record_before_it_judges(conn, web):
    """담아 둔 턴은 늦을 수 있다 — 방금 답을 마친 대화는 보관되고, 방금 다시 일하기 시작한 대화는 안 된다."""
    at = _ago(hours=1)
    done, _ = T._chat(conn, at=at, turn="work", turn_at=T._loc(at))
    assert _post(web, done, "archive")[0] == 200
    now = _ago(seconds=5)
    busy, sid = T._chat(conn, at=at, rows=T._turn("일", at))
    plainlist.refresh(conn, agents={})
    assert plainchat.get(conn, busy)["turn"] == "done"
    T._write(sid, [*T._turn("일", at), *T._turn("둘", now, say="", end=False)], now)
    code, obj = _post(web, busy, "archive")
    assert code == 409 and "일하는 중인" in obj["error"]


def test_archive_asks_for_sessions_only_when_needed(conn, web, agents):
    """보관한 대화를 또 보관하거나 없는 번호면 세션 목록을 묻지 않는다(묻는 데 0.3~0.5초)."""
    iid, _sid = T._chat(conn, at=_ago(hours=1), archived_at="2026-12-18T09:00:00")
    assert _post(web, iid, "archive")[0] == 200
    assert _post(web, 99999, "archive")[0] == 404
    assert agents.calls == 0


def test_seen_clears_the_new_answer_mark_until_the_next_answer(conn, web):
    at = _ago(minutes=10)
    iid, sid = T._chat(conn, at=at)

    def state():
        page = plainlist.build(conn, scope=None, agents={})
        return next(r.state for _n, rows in page.groups for r in rows if r.id == iid)
    assert state() == "new"
    assert _post(web, iid, "seen") == (200, {"ok": True, "id": iid})
    assert state() == ""
    # 읽은 뒤의 새 답은 다시 선다
    later = dt.datetime.now().replace(microsecond=0) + dt.timedelta(seconds=2)
    T._write(sid, [*T._turn("일", at), *T._turn("둘", later, say="새 답")], later)
    assert state() == "new"


# ── 보관을 막는 권한 요청, 지우기(이슈 #20618) ───────────────────────────────

GONE_TABLES = ("issue", "plain_chat", "issue_session_chat", "issue_log", "issue_file", "notification")


def _count(conn, iid):
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {'id' if t == 'issue' else 'issue_id'}=?", (iid,)).fetchone()[0] for t in GONE_TABLES}


def _full(conn, **kw):
    """보관했고 글·로그·알림·첨부가 딸린 대화 → (번호, sid, 첨부 자리)."""
    iid, sid = T._chat(conn, at=_ago(hours=1), **kw)
    tracker.add_session_chat(conn, iid, sid, "m1", "socket", "보낸 글", [])
    tracker.add_log(conn, iid, "기록 한 줄")
    conn.execute("INSERT INTO notification(at, kind, title, issue_id) VALUES ('2026-12-22T09:00:00', 'reply', '답', ?)", (iid,))
    issue_file.save(conn, iid, "a.txt", b"x")
    conn.execute("UPDATE plain_chat SET archived_at='2026-12-22T09:00:00' WHERE issue_id=?", (iid,))
    conn.commit()
    return iid, sid, issue_file._dir(iid)


@pytest.fixture
def stops(monkeypatch):
    class Calls(list):
        terminal = ()
    calls = Calls()
    monkeypatch.setattr(sessguard, "terminal_bg", lambda bg, registry=None: bg in calls.terminal)
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: calls.append(bg) or (True, "stopped"))
    return calls


def test_archive_is_refused_while_a_permission_is_open(conn, web):
    iid, sid = T._chat(conn, at=_ago(hours=1))
    permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": "rm x"}, "session_id": sid, "watch": True})
    code, obj = _post(web, iid, "archive")
    assert code == 409 and "답한 뒤에" in obj["error"] and plainchat.get(conn, iid)["archived_at"] == ""


def test_delete_removes_the_talk_and_only_that_talk(conn, web, stops):
    iid, sid, at = _full(conn)
    other, _s, at2 = _full(conn)
    before = _count(conn, other)
    assert os.path.isdir(at) and min(_count(conn, iid).values()) == 1
    assert _post(web, iid, "delete") == (200, {"ok": True, "id": iid})
    assert set(_count(conn, iid).values()) == {0} and not os.path.exists(at)
    assert _count(conn, other) == before and os.path.isdir(at2)
    assert tracker.sessions_for(conn, iid), "세션 연결은 남는다 — 지우면 밖에서 연 세션으로 목록에 다시 선다"
    assert not plainoutside.can(conn, sid)
    assert _post(web, iid, "delete")[0] == 404 and stops == []


def _live(conn, iid, sid, agents, **more):
    bg = tracker.sessions_for(conn, iid)[0]["bg_id"] or sid[:8]
    agents[bg] = {"id": bg, "sid": sid, "pid": 4242, "state": "done", **more}
    return bg


def test_delete_stops_its_own_live_session_first(conn, web, agents, stops):
    iid, sid, _at = _full(conn)
    bg = _live(conn, iid, sid, agents)
    agents["ffffffff"] = {"id": "ffffffff", "sid": "ffffffff-0000-4000-8000-000000000000", "pid": 1, "state": "done"}
    assert _post(web, iid, "delete")[0] == 200 and stops == [bg]


def test_delete_leaves_sessions_that_are_not_only_its_own(conn, web, agents, stops):
    shared, sid, _at = _full(conn)
    _live(conn, shared, sid, agents)
    issue = tracker.create(conn, "보통 이슈", size="S")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, bg_id, created) VALUES (?, '', ?, ?, '2026-12-22T09:00:00')", (issue, sid, sid[:8]))
    out, sid2, _at = _full(conn)
    _live(conn, out, sid2, agents)
    conn.execute("UPDATE plain_chat SET nonce=? WHERE issue_id=?", ("out:" + sid2, out))
    conn.commit()
    assert [_post(web, i, "delete")[0] for i in (shared, out)] == [200, 200] and stops == []


def test_delete_stops_an_outside_session_only_after_the_console_resumed_it(conn, web, agents, stops):
    got = []
    for terminal in (False, True):
        iid, sid, _at = _full(conn)
        bg = _live(conn, iid, sid, agents)
        stops.terminal = (bg,) if terminal else ()
        conn.execute("UPDATE plain_chat SET nonce=? WHERE issue_id=?", ("out:" + sid, iid))
        conn.execute("UPDATE issue_session_chat SET mode='resume' WHERE issue_id=?", (iid,))
        conn.commit()
        assert _post(web, iid, "delete")[0] == 200
        got.append((bg, terminal))
    assert stops == [got[0][0]]                                     # 터미널에 켜져 있으면 두고 지운다


def test_nothing_is_put_away_while_a_message_is_on_its_way(conn, web, stops, monkeypatch):
    """받아 둔 글이 있거나 보낸 글로 세션을 깨우는 중이면 보관도 지우기도 안 한다 — 뒤늦게 뜬 세션이 대화 없이 혼자 일한다. 일이 끝난 묵은
    `waking` 행은 막지 않는다."""
    waking = set()
    monkeypatch.setattr(sessionwake, "running", lambda sid: sid in waking)
    for state, wakes, ok in (("held", 0, False), ("after", 0, False), ("sched", 0, False), ("waking", 1, False), ("waking", 0, True)):
        iid, sid, _at = _full(conn)
        conn.execute("UPDATE issue_session_chat SET state=? WHERE issue_id=?", (state, iid))
        conn.commit()
        waking.update([sid] if wakes else [])
        assert (_post(web, iid, "delete")[0] == 200) is ok, state
        if not ok:
            plainchat.unarchive(conn, iid)
            assert _post(web, iid, "archive")[0] == 409, state
    assert stops == []


def test_delete_keeps_everything_when_the_session_cannot_be_stopped(conn, web, agents, monkeypatch):
    iid, sid, at = _full(conn)
    _live(conn, iid, sid, agents)
    monkeypatch.setattr(sessguard, "terminal_bg", lambda bg: False)
    before = _count(conn, iid)
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (False, "안 꺼짐"))
    code, obj = _post(web, iid, "delete")
    assert code == 409 and "안 꺼짐" in obj["error"] and _count(conn, iid) == before and os.path.isdir(at)
    def late(_bg):
        raise subprocess.TimeoutExpired("claude", 15)
    monkeypatch.setattr(dispatch, "stop_session", late)
    code, obj = _post(web, iid, "delete")
    assert code == 409 and "끄지 못해" in obj["error"] and _count(conn, iid) == before
    monkeypatch.setattr(issues, "_launch_agents", lambda: None)
    code, obj = _post(web, iid, "delete")
    assert code == 409 and "읽지 못해" in obj["error"] and _count(conn, iid) == before


def test_delete_stops_when_a_message_came_in_meanwhile(conn, web, agents, monkeypatch):
    """세션을 끄는 사이 사람이 글을 보내면 보관이 풀린다 — 그 대화는 지우지 않는다."""
    iid, sid, at = _full(conn)
    _live(conn, iid, sid, agents)

    def stop(_bg):
        c = tracker.connect()
        plainchat.unarchive(c, iid)
        c.close()
        return True, ""
    monkeypatch.setattr(sessguard, "terminal_bg", lambda bg: False)
    monkeypatch.setattr(dispatch, "stop_session", stop)
    code, obj = _post(web, iid, "delete")
    assert code == 409 and "보관한 대화만" in obj["error"] and min(_count(conn, iid).values()) == 1 and os.path.isdir(at)


def test_delete_is_refused_unless_archived_quiet_and_still_a_talk(conn, web, stops):
    def why(sql, *a):
        iid, _sid, _at = _full(conn, rows=())
        conn.execute(sql, (*a, iid))
        conn.commit()
        code, obj = _post(web, iid, "delete")
        assert code == 409 and plainchat.get(conn, iid) and plaindiff.delete_panel(conn, iid)[0] == 409
        return obj["error"]
    assert "보관한 대화만" in why("UPDATE plain_chat SET archived_at='' WHERE issue_id=?")
    assert "일하는 중인" in why("UPDATE plain_chat SET turn='work', turn_at=? WHERE issue_id=?", T._loc(_ago(minutes=1)))
    assert "이슈 화면에서" in why("UPDATE issue SET kind='normal' WHERE id=?")
    for state in ("approved", "waiting", "running"):
        assert "머지 큐" in why("INSERT INTO merge_request(repo, branch, base, state, created, updated, issue_id) VALUES ('watchdog', 'b', 'main', ?,"
                              " '2026-12-22T09:00:00', '2026-12-22T09:00:00', ?)", state)
    assert stops == []


def test_delete_panel_says_it_cannot_be_undone(conn):
    iid, _sid, _at = _full(conn)
    conn.execute("UPDATE issue SET title='<b>이름' WHERE id=?", (iid,))
    conn.commit()
    code, html = plaindiff.handle_panel(f"/talk/{iid}/delete", {})
    assert code == 200 and "되돌릴 수 없다" in html and "&lt;b&gt;이름" in html and 'class="po-df"' in html and "세션은 꺼진다" in html
