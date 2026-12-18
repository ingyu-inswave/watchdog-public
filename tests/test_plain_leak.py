"""일반 대화 행(`issue.kind='chat'`, 이슈 #20544)이 이슈 화면과 팀 서버로 새지 않는지.

가리는 길목은 뷰 `issue_task` 하나이고(`tracker._migrate`), 뷰를 안 지나는 자리(원표의 `kind` 를 견주는 곳, 검색 색인, 팀 판정)는
`tracker.HIDDEN_KINDS` 를 본다. 조각(`kind='idea'`)의 같은 시험은 `tests/test_inbox_leak.py` 이고 조회 표는 두 파일이 함께 쓴다
(`helpers.hidden_row_reads`)."""
import datetime as dt
import pathlib
import sqlite3
import subprocess
import sys

import pytest

import chain_state
import defaults
import flow
import handdep
import recheck_view
import recheckact
import resv_view
import resvact
import search
import team_fixture
import teamrange
import teamsync
import tracker
import workspan
from helpers import hidden_row_leaks, sync_index

ROOT = pathlib.Path(__file__).resolve().parent.parent
OLD_VIEW = "CREATE VIEW IF NOT EXISTS issue_task AS SELECT * FROM issue WHERE kind <> 'idea'"      # 이슈 #20544 앞 빌드의 문장 그대로


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _chat(conn, title="일반 대화", **kw):
    iid = tracker.create(conn, title, kind="chat", **kw)
    assert iid, "크기 없이 일반 대화를 못 만든다"
    return iid


def _view_sql(conn):
    return conn.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='issue_task'").fetchone()[0]


# ── 가리기 ──────────────────────────────────────────────────────────────────

def test_chat_hidden_everywhere(conn):
    assert hidden_row_leaks(conn, "chat") == ([], [])


def test_chat_unsent_texts_stay_out_of_the_unsent_box(conn):
    """「내 요청」과 이슈 화면 세 보기의 「보내기 전」 묶음(`myreq.unsent`)은 모든 이슈의 임시저장·예약 글을 `LEFT JOIN issue` 로 읽는다 —
    대화(kind='chat')의 예약 글이 제목과 함께 뜨면 이슈가 아닌 행이 이슈 화면에 새는 것이다(이슈 #20544·#20525 판 2). 보통 이슈의 글은 그대로 선다."""
    import myreq
    plain = tracker.create(conn, "보통 이슈", size="S")
    chat = _chat(conn)
    for n, iid in enumerate((plain, chat)):
        conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, fids, created, state, due)"
                     " VALUES(?,?,?,?,?,?,?,?,?)", (iid, "s", f"m{n}", "text", "예약 글", "", "2026-12-19T09:00:00", "sched", "2026-12-19T10:00:00"))
    conn.commit()
    assert [r["issue_id"] for r in myreq.unsent(conn)] == [plain]


def test_chat_not_counted(conn):
    tracker.create(conn, "보통", size="S")
    _chat(conn)
    assert tracker.undated_open_count(conn) == 1


def test_chat_hidden_from_search(conn):
    """제목·본문과 로그 모두 — 로그는 원표를 읽는 색인 조회라 뷰가 못 가린다(`indexer._tracker_docs`)."""
    chat = _chat(conn, "델타포스나인 제목", body="델타포스나인 본문")
    tracker.add_log(conn, chat, "델타포스나인 로그")
    plain = tracker.create(conn, "보통", size="S")
    tracker.add_log(conn, plain, "에코포스텐 로그")
    sync_index(["tracker"])
    assert [k for k, hits in search.search_all("델타포스나인").items() if hits] == []
    assert search.search_all("에코포스텐")["결정 로그"]


def test_single_read_still_sees_chat(conn):
    row = tracker.get(conn, _chat(conn))
    assert row["kind"] == "chat" and not row["size"]
    assert tracker.is_chat(row) and not tracker.is_chat(None)
    assert not tracker.is_chat(tracker.get(conn, tracker.create(conn, "보통", size="S")))


def test_task_kinds_unchanged():
    assert tracker.TASK_KINDS == ("urgent", "dated", "unblock", "normal")
    assert tracker.HIDDEN_KINDS == ("idea", "chat") and tracker.CHAT_KIND in tracker.KINDS
    assert defaults.choices("issue.kind") == tracker.TASK_KINDS


def test_chat_size_can_be_cleared(conn):
    """크기를 비울 수 있는 것도 조각과 같다 — 「이슈로 바꾸기」를 되돌릴 때 빈 값으로 돌아간다."""
    iid = _chat(conn, size="M")
    assert tracker.update(conn, iid, size="") and not tracker.get(conn, iid)["size"]


# ── 저장된 옛 창 바꾸기 ─────────────────────────────────────────────────────

def _with_old_view(path):
    """옛 빌드가 만든 꼴의 DB — 창이 옛 정의이고 일반 대화 행이 하나 있다. 그 번호를 준다."""
    c = tracker.connect(path)
    iid = _chat(c)
    c.execute("DROP VIEW issue_task")
    c.execute(OLD_VIEW)
    assert c.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone()      # 옛 창은 흘린다
    c.close()
    return iid


def test_old_view_is_replaced(tmp_path):
    p = str(tmp_path / "old.db")
    iid = _with_old_view(p)
    c = tracker.connect(p)
    assert c.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone() is None
    assert tracker.get(c, iid)
    c.execute(OLD_VIEW)                    # 되돌린 옛 빌드의 접속 — 있는 창을 그대로 둔다
    assert c.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone() is None
    c.close()


def test_old_view_replaced_by_two_processes(tmp_path):
    """한 DB 를 여러 프로세스가 함께 열어도 모두 성공하고 창은 새 정의다."""
    p = str(tmp_path / "old.db")
    iid = _with_old_view(p)
    code = ("import sys; sys.stdin.readline(); import tracker\n"
            "c = tracker.connect(sys.argv[1]); print(c.execute('SELECT COUNT(*) FROM issue_task').fetchone()[0])")
    ps = [subprocess.Popen([sys.executable, "-c", code, p], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True) for _ in range(4)]
    for x in ps:
        x.stdin.write("\n")
        x.stdin.flush()
    for x in ps:
        out, err = x.communicate(timeout=60)
        assert (x.returncode, out.strip()) == (0, "0"), err
    c = tracker.connect(p)
    assert c.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone() is None
    c.close()


def test_replaced_while_another_connection_is_open(tmp_path):
    """이미 열려 있던 접속도 다음 질의부터 새 창을 본다 — 오래 도는 프로세스를 다시 띄우지 않아도 된다."""
    p = str(tmp_path / "old.db")
    iid = _with_old_view(p)
    early = sqlite3.connect(p)
    assert early.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone()
    tracker.connect(p).close()
    assert early.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone() is None
    early.close()


def test_current_view_takes_no_write_lock(tmp_path, monkeypatch):
    """창이 이미 새 정의면 접속은 읽기뿐이다 — 남이 쓰기 잠금을 쥐고 있어도 열리고 스키마 판이 안 움직인다."""
    p = str(tmp_path / "cur.db")
    first = tracker.connect(p)
    ver = first.execute("PRAGMA schema_version").fetchone()[0]
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.2)
    first.execute("BEGIN IMMEDIATE")
    try:
        second = tracker.connect(p)
        assert second.execute("PRAGMA schema_version").fetchone()[0] == ver
        second.close()
    finally:
        first.rollback()
        first.close()


# ── 팀 서버 ─────────────────────────────────────────────────────────────────

def test_chat_never_goes_to_team(conn, monkeypatch):
    team_fixture.joined(conn)
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                 " VALUES('edge', 'edge', 'org/edge', 'main', 1, 1, 't', 't')")
    conn.commit()
    api = team_fixture.FakeApi(monkeypatch)
    iid = _chat(conn, tags="repo:edge")
    assert api.calls == [] and not teamrange.is_team_id(conn, "issue", iid)
    assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    assert teamsync.judge(conn, "repo:edge", [], None, kind="normal") is True          # 같은 값의 보통 이슈는 팀이다
    assert teamsync.judge(conn, "repo:edge", [], None, kind="chat") is False
    assert teamsync.judge_issue(conn, iid) is False


def test_server_refuses_chat_kind():
    from server import api
    assert "chat" not in api._domains()["kind"]
    assert set(tracker.TASK_KINDS) | {"idea"} == set(api._domains()["kind"])


# ── 원표의 kind 를 견주는 자리 ──────────────────────────────────────────────

def test_chat_not_a_parent(conn):
    """일반 대화 세션이 친 `issue-new` — 조수 창과 같이 처음 쪽이 비고, 바란 것은 사람이고, 사람이 청한 일로 센다."""
    chat = _chat(conn)
    tracker.add_session(conn, chat, "t", bg_id="abcd1234-xxxx")
    iid = tracker.create(conn, "대화에서 연 이슈", size="S", src=("cli", "issue-new", "abcd1234"))
    row = tracker.get(conn, iid)
    assert (row["from_id"], row["asker"]) == (None, "me")
    assert tracker.is_hub(tracker.get(conn, chat)) and tracker.is_window(tracker.get(conn, chat))
    assert workspan.work_of(conn, iid)["requested"] is True
    given = tracker.create(conn, "처음 쪽을 밝힌 이슈", size="S", from_id=chat)
    assert tracker.get(conn, given)["from_id"] is None


def test_backfill_skips_chat(conn):
    chat = _chat(conn)
    tracker.add_session(conn, chat, "t", bg_id="abcd1234-xxxx")
    iid = tracker.create(conn, "옛 행", size="S", src=("cli", "issue-new", "abcd1234"))
    conn.execute("UPDATE issue SET from_id=NULL WHERE id=?", (iid,))
    conn.execute("UPDATE issue SET created='2020-01-01T00:00:00' WHERE id=?", (chat,))
    conn.execute("UPDATE issue_session SET created='2020-01-01T00:00:00' WHERE issue_id=?", (chat,))
    conn.commit()
    assert workspan.backfill_plan(conn) == []
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (chat,))
    assert workspan.backfill_plan(conn) == [(iid, chat)]          # 막는 것이 종류뿐인지


def test_chat_parent_stays_out_of_chains(conn):
    """일반 대화를 부모로 적은 이슈 — 사슬은 그 이슈에서 시작하고 목록 행이 대화로 바뀌지 않는다."""
    chat = _chat(conn)
    kid = tracker.create(conn, "대화의 후속", size="S", parent_id=chat)
    assert [m["id"] for m in chain_state.members(conn, kid)] == [kid]
    assert tracker.chain_root_id(conn, kid) == kid == tracker.chain_index(conn)[kid][0]
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn), keep={chat})
    assert [r["id"] for r in rows] == [kid] and rows[0]["_open_n"] == 1


def test_hidden_members_skip_chat(conn, monkeypatch):
    chat = _chat(conn, state="doing")
    plain = tracker.create(conn, "보통", size="S", state="doing")
    monkeypatch.setattr(flow, "_members", lambda i: [{"id": chat, "state": "doing"}, {"id": plain, "state": "doing"}])
    got = flow._hidden_members(conn, [{"id": 0}], [], tracker.today_str(), None, doing=True)
    assert list(got) == [plain]


def test_chat_takes_no_handoff(conn):
    a, b = tracker.create(conn, "넘긴", size="S"), tracker.create(conn, "받은", size="S")
    assert handdep._takes(conn, a, b) and not handdep._takes(conn, a, _chat(conn))


def test_chat_has_no_reservation_or_recheck(conn):
    chat = _chat(conn)
    assert recheck_view.render("t", chat, "", frag=True)[0] == 404
    assert resv_view.render("t", chat, "", "", frag=True)[0] == 404
    now = dt.datetime.now()
    assert resvact.cancel(conn, chat, was="")[0] == 404
    assert recheckact.clear(conn, chat, was="", now=now)[0] == 404
