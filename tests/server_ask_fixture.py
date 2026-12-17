"""팀원 요청(이슈 #20494) 서버 시험 도우미 — `server_api_fixture.Running` 위에 셋째 사람 carol, 사람마다 요청 토큰,
요청 행을 DB 에 바로 넣는 `make_ask` 를 더한다. 판 1 의 문 시험(Task 1)과 끝점 시험(Task 2~4)이 같이 쓴다.

시험 모듈은 이렇게 싣는다 — pytest 가 이 모듈의 도구(fixture)를 이름으로 찾는다::

    from server_ask_fixture import run, pair_ask, all_ask, picked_ask, make_ask    # noqa: F401

요청 행은 서버 끝점(Task 3 의 보내기)이 만들 꼴을 시험이 손으로 흉내 낸다 — 이슈 하나(`owner='me'`, 출처 `ASK_SRC`)·물음
결정 하나·로그 하나·`ask` 행을 한 트랜잭션에 넣고 일지에도 같은 순서로 싣는다."""
import json

import pytest

import tracker

from server import conntoken, db, journal, people_srv
from server_api_fixture import Running, op       # noqa: F401 — 시험이 같이 쓴다


class AskRunning(Running):
    """alice·bob·carol(각자 연결 토큰 하나 — `tokens`)과 사람마다 요청 토큰 하나(`ask_tokens`). `ask_token` 은 alice 의 것이다."""

    def __init__(self):
        super().__init__()
        uid = people_srv.add(self.conn, "carol", name="Carol")["id"]
        self.tokens["carol"] = conntoken.issue(self.conn, uid, "carol-pc")[1]
        self.ask_tokens = {}
        for login in ("alice", "bob", "carol"):
            row = self.conn.execute("SELECT id FROM user WHERE github_login=?", (login,)).fetchone()
            self.ask_tokens[login] = conntoken.issue(self.conn, row["id"], f"{login}-ask", scope=conntoken.ASK)[1]
        self.ask_token = self.ask_tokens["alice"]

    def user_id(self, login):
        return self.conn.execute("SELECT id FROM user WHERE github_login=? COLLATE NOCASE", (login,)).fetchone()["id"]


def make_ask(run, *, frm="alice", to="bob", visible="all", viewers=(), state="waiting", title="DB 확인 요청", files=0):
    """요청 하나를 서버 DB 에 바로 넣는다 → 이슈 번호. 이슈에는 로그 하나, 열린 물음 결정 하나, 보고서·첨부·할 일 한 줄씩이
    달린다(번호로 떠보는 길을 시험이 다 쥐도록). `files` 개의 `ask_file` 줄도 넣는다."""
    conn = run.conn
    with db.tx(conn):
        iid = tracker.create(conn, title, size="S", owner="me", tags="repo:edge", body="본문",
                             src=(tracker.ASK_SRC[0], tracker.ASK_SRC[1], ""))
        conn.execute("UPDATE issue SET created_login=?, assignee=? WHERE id=?", (frm, to, iid))
        lid = tracker.add_log(conn, iid, "[결정 필요] 물음", src=("web", "팀원 요청", ""))
        did = tracker.add_decision(conn, iid, log_id=lid, title="물음 1", body="DB 에 이 표가 있나?", options=())
        rid = conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?, 'r', ?)",
                           (iid, tracker._now())).lastrowid
        fid = conn.execute("INSERT INTO issue_file(issue_id, name, created) VALUES (?, 'f.txt', ?)",
                           (iid, tracker._now())).lastrowid
        tid = conn.execute("INSERT INTO human_todo(issue_id, report_id, text, created) VALUES (?, ?, 't', ?)",
                           (iid, rid, tracker._now())).lastrowid
        now = tracker._now()
        conn.execute("INSERT INTO ask(issue_id, from_login, to_login, state, items, visible, viewers, sent_at, turned_at)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (iid, frm, to, state, json.dumps([{"seq": 1, "kind": "fact"}]), visible,
                      json.dumps(list(viewers)), now, now))
        for n in range(files):
            conn.execute("INSERT INTO ask_file(owner_id, issue_id, name, sha256, bytes, days, expires)"
                         " VALUES (?, ?, ?, 'x', 10, 7, 0)", (run.user_id(frm), iid, f"f{n}.txt"))
        j = journal.Journal(conn, user_id=run.user_id(frm), login=frm, via="web")
        j.add("issue", "create", iid, issue_id=iid, data=lambda: journal.issue_row(conn, iid))
        j.add("log", "append", lid, issue_id=iid, data=lambda: journal.log_row(conn, lid, by=frm))
        j.add("decision", "create", did, issue_id=iid, data=lambda: journal.decision_row(conn, did))
        j.add("ask", "create", iid, issue_id=iid, data=lambda: journal.ask_row(conn, iid))
    run.rows = getattr(run, "rows", {})
    run.rows[iid] = {"log": lid, "decision": did, "report": rid, "file": fid, "todo": tid}
    return iid


@pytest.fixture
def run():
    r = AskRunning()
    yield r
    r.close()


@pytest.fixture
def pair_ask(run):
    """alice → bob, 둘만 본다 — carol 은 못 본다."""
    return make_ask(run, visible="pair")


@pytest.fixture
def all_ask(run):
    """alice → bob, 전체가 본다."""
    return make_ask(run, visible="all")


@pytest.fixture
def picked_ask(run):
    """alice → bob, carol 을 골랐다(대소문자가 달라도 같은 사람)."""
    return make_ask(run, visible="picked", viewers=["Carol"])
