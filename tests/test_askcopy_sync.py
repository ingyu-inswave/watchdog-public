"""팀원 요청 사본 표 `team_ask` — 받기·다시 받기·요청 알아보기(이슈 #20494 판 2 Task 1, M-4 관제소 쪽).

요청인지는 이슈 출처 글(`tracker.ASK_SRC`)이 아니라 사본 표의 행으로 안다. 출처 글만 흉내 낸 보통 팀 이슈는 요청이 아니다."""
import datetime
import json
import sqlite3

import pytest

import askcopy
import flow
import issues
import stalesweep
import team_fixture
import teamapply
import teampull
import teamschema
import teamsync
import tracker

LATER = "2030-01-01T00:00:00"
ASK, OTHER, PLAIN = 5001, 5002, 5003


def ask_change(iid, op="create", *, frm="alice", to="bob", state="waiting", items=None, **kw):
    """서버 일지 줄 하나 — `server.journal.ask_row` 가 싣는 꼴."""
    data = {"issue_id": iid, "from": frm, "to": to, "state": state, "due_at": "2026-12-20T17:00:00", "back_count": 0,
            "items": items if items is not None else [{"seq": 1, "kind": "fact"}], "visible": "all", "viewers": [],
            "sent_at": "2026-12-18T09:00:00", "turned_at": "2026-12-18T09:00:00", "files": [], **kw}
    return {"entity": "ask", "op": op, "id": iid, "issue_id": iid, "fields": [], "data": data, "by": frm}


def ctx(conn, seen=None):
    return teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[], seen=seen)


def put(conn, change, seen=None):
    with teamschema.applying(conn, "test"):
        return teamapply.apply(conn, change, ctx(conn, seen))


@pytest.fixture
def joined():
    c = tracker.connect()
    team_fixture.joined(c)                          # 나 = alice
    yield c
    c.close()


@pytest.fixture
def conn():
    c = tracker.connect()                           # 합류하지 않은 DB
    yield c
    c.close()


def _issue(c, iid, **cols):
    return team_fixture.team_issue(c, iid, size="S", assignee="alice", created_login="bob", **cols)


def test_ask_change_fills_the_copy(joined):
    put(joined, ask_change(5001, "create", frm="alice", to="bob", items=[{"seq": 1, "kind": "fact", "round": 1}]))
    r = askcopy.row(joined, 5001)
    assert (r["from_login"], r["to_login"], r["state"], r["items"][0]["kind"]) == ("alice", "bob", "waiting", "fact")
    assert r["due_at"] == "2026-12-20T17:00:00" and r["viewers"] == [] and r["files"] == []


def test_update_overwrites_and_returns_the_row_before(joined):
    def direct(change):
        with teamschema.applying(joined, "test"):
            return teamapply.apply_ask(joined, change, change["data"], ctx(joined))
    assert direct(ask_change(5001, "create")) is None
    before = direct(ask_change(5001, "update", state="answered", back_count=1))
    assert before["state"] == "waiting" and before["back_count"] == 0
    r = askcopy.row(joined, 5001)
    assert (r["state"], r["back_count"]) == ("answered", 1)
    assert joined.execute("SELECT COUNT(*) FROM team_ask").fetchone()[0] == 1


def test_src_text_alone_is_not_an_ask(joined):          # 출처 글만 흉내 낸 보통 팀 이슈
    iid = tracker.create(joined, "흉내", size="S", src=(*tracker.ASK_SRC, ""))
    assert tracker.is_ask(joined, iid) is False
    assert tracker.asked_by_me(joined, iid) is False
    assert iid in [r["id"] for r in stalesweep.candidates(joined, now=LATER)]


def test_ask_row_makes_it_an_ask_whatever_the_src(joined):
    iid = _issue(joined, ASK, src_kind="web", src_detail="")
    other = _issue(joined, PLAIN, src_kind="web", src_detail="")
    put(joined, ask_change(ASK, "create"))
    assert tracker.is_ask(joined, iid) is True and tracker.is_ask(joined, other) is False
    got = {r["id"] for r in joined.execute(
        f"SELECT id FROM issue_task WHERE {tracker.by_hand_clause(joined, 'issue_task.id')}")}
    assert iid in got and other not in got
    sql = [r["id"] for r in joined.execute(f"SELECT id FROM issue_task t WHERE {tracker.ask_clause(joined, 't')}")]
    assert sql == [iid]


def test_asked_by_me_follows_from_login_not_created_login(joined):
    _issue(joined, ASK)                                   # created_login 은 bob 이다
    _issue(joined, OTHER)
    put(joined, ask_change(ASK, "create", frm="alice", to="bob"))
    put(joined, ask_change(OTHER, "create", frm="bob", to="alice"))
    assert tracker.asked_by_me(joined, ASK) is True       # 물은 사람이 나
    assert tracker.asked_by_me(joined, OTHER) is False


def test_unjoined_db_has_no_table_and_no_error(conn):
    iid = tracker.create(conn, "그냥", size="S")
    assert askcopy.has_table(conn) is False and askcopy.row(conn, iid) is None
    assert tracker.is_ask(conn, iid) is False and tracker.asked_by_me(conn, iid) is False
    assert tracker.ask_clause(conn, "t") == "0"
    assert isinstance(stalesweep.candidates(conn, now=LATER), list)
    assert conn.execute(f"SELECT COUNT(*) FROM issue_task WHERE {tracker.by_hand_clause(conn, 'issue_task.id')}").fetchone()[0] == 0
    teamschema.ensure_ask(conn)                           # 합류 안 한 DB 에는 표를 만들지 않는다
    assert askcopy.has_table(conn) is False


def test_ensure_ask_adds_tables_to_a_joined_console_without_them(joined):
    for t in ("team_ask", "ask_wait", "ask_notice"):
        joined.execute(f"DROP TABLE {t}")
    teamschema.ensure_ask(joined)
    names = {r[0] for r in joined.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"team_ask", "ask_wait", "ask_notice"} <= names


def test_ask_wait_is_unique_per_ask_and_issue(joined):
    joined.execute("INSERT INTO ask_wait(ask_id, issue_id, created) VALUES (5001, 7, 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        joined.execute("INSERT INTO ask_wait(ask_id, issue_id, created) VALUES (5001, 7, 'y')")


def test_resync_drops_asks_not_seen(joined):
    put(joined, ask_change(5001, "create"))
    put(joined, ask_change(5002, "create"))
    teampull._drop_unseen_asks(joined, {("team_ask", 5002)})
    assert askcopy.row(joined, 5001) is None and askcopy.row(joined, 5002) is not None
    seen = set()
    put(joined, ask_change(5003, "create"), seen)
    assert ("team_ask", 5003) in seen


def test_received_lists_a_waiting_ask_to_me_with_sender(joined):
    iid = _issue(joined, ASK)
    joined.execute("INSERT INTO sync_applying(tx) VALUES('t')")
    tracker.add_decision(joined, iid, log_id=None, title="물음", body="DB 에 이 표가 있나?", options=())
    joined.execute("DELETE FROM sync_applying WHERE tx='t'")
    joined.commit()
    put(joined, ask_change(ASK, "create", frm="carol", to="alice"))
    assert tracker.unanswered_decisions(joined, iid)       # 결정이 열려 있어도
    assert flow.received(joined) == {iid: "carol"}
    assert issues.recv_waiting(joined, iid) is False       # 일반 「안 하고 닫기」는 서지 않는다(서버가 409 use_ask)


def test_ask_to_someone_else_or_already_answered_is_not_received(joined):
    iid = _issue(joined, ASK)                              # 담당이 나여도
    put(joined, ask_change(ASK, "create", frm="carol", to="bob"))
    assert flow.received(joined) == {}
    put(joined, ask_change(ASK, "update", frm="carol", to="alice", state="answered"))
    assert flow.received(joined) == {}                     # 답이 온 요청은 더는 기다리지 않는다
    assert iid not in flow.received(joined)


def test_stale_sweep_still_leaves_asks_out(joined):
    for iid in (ASK, PLAIN):
        _issue(joined, iid)
        joined.execute("UPDATE issue SET updated=? WHERE id=?", ("2000-01-01T00:00:00", iid))
    joined.commit()
    put(joined, ask_change(ASK, "create"))
    assert [r["id"] for r in stalesweep.candidates(joined, now=LATER)] == [PLAIN]


def test_leave_purge_drops_ask_copy_and_ledgers(joined):
    put(joined, ask_change(5001, "create"))
    joined.execute("INSERT INTO ask_wait(ask_id, issue_id, created) VALUES (5001, 7, 'x')")
    joined.execute("INSERT INTO ask_notice(issue_id, kind, due_at, at) VALUES (5001, 'due', 'd', 'a')")
    joined.commit()
    assert teamsync.leave(joined, purge=True, drop_unsent=True)[0] == 0
    for t in ("team_ask", "ask_wait", "ask_notice"):
        assert joined.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0
