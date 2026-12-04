"""막는 쓰기(이슈 #2294 판 C 작업 9, spec 3.3) — 서버 API 에 지우기·되돌리기가 없으므로 팀 이슈의 서버에 간 기록은
지우기·고치기를 파이썬에서 먼저 거절한다(`tracker.TeamRecordLocked`). 트리거(작업 2)는 두 번째 그물로 그대로 남는다.

임시 행(아직 서버에 안 간 번호)의 지우기는 되고 그 보낼 칸 줄도 사라진다. 개인 이슈는 지금과 같다. 화면 핸들러는
거절을 400 과 그 글로 내고, 상세 화면은 거절될 단추를 그리지 않는다."""
import sqlite3

import pytest

import decisions
import helpers
import inbox
import issue_file
import issue_report
import issue_report_view
import issues
import sessionchat
import team_fixture
import teamrange
import teamschema
import tracker

TEAM = 150
NOW = "2026-12-05T00:00:00"


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀")
    yield c
    c.close()


def _seed(conn, table, rid, **cols):
    """서버에서 받은 것처럼 한 행(`applying` 안 — 보낼 칸 0줄)."""
    row = {"id": rid} | cols
    with teamschema.applying(conn, "seed"):
        conn.execute(f"INSERT INTO {table}({', '.join(row)}) VALUES({', '.join('?' for _ in row)})",
                     tuple(row.values()))
    return rid


def _raw(conn, sql, *args):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur.lastrowid


def _outbox(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM sync_outbox ORDER BY id")]


# ── 갈래와 판정 ─────────────────────────────────────────────────────────

def test_locked_is_integrity_error():
    assert issubclass(tracker.TeamRecordLocked, sqlite3.IntegrityError)
    assert str(tracker.TeamRecordLocked()) == teamschema.GUARD_MSG


def test_team_locked_judgement(conn):
    mine = helpers.new_issue(conn, "개인")
    assert tracker.team_locked(conn, "issue", TEAM)
    assert tracker.team_locked(conn, "issue_log", TEAM, 200)
    assert not tracker.team_locked(conn, "issue_log", TEAM, teamrange.CEILINGS["issue_log"] + 5)   # 임시 행
    assert not tracker.team_locked(conn, "issue", mine)
    assert not tracker.team_locked(conn, "issue_log", mine, 200)
    lock = tracker.team_lock_check(conn, TEAM)
    assert lock() and lock("issue_report", 210) and not lock("issue_report", teamrange.CEILINGS["issue_report"] + 1)
    assert not tracker.team_lock_check(conn, mine)()


def test_not_joined_never_locked():
    c = tracker.connect()
    try:
        iid = helpers.new_issue(c, "합류 전")
        assert not tracker.team_locked(c, "issue", TEAM)
        assert not tracker.team_locked(c, "issue", iid)
        assert tracker.delete(c, iid) is True
    finally:
        c.close()


# ── 함수마다 거절 / 임시 행 허용 ─────────────────────────────────────────

def test_delete_refuses_team_server_row(conn):
    with pytest.raises(tracker.TeamRecordLocked):
        tracker.delete(conn, TEAM)
    assert not conn.in_transaction
    assert tracker.get(conn, TEAM) is not None


def test_delete_allows_temp_row(conn):
    """팀으로 못 올라가 개인 번호로 선 이슈(3.6 의 기다림)는 서버에 없다 — 지울 수 있다."""
    iid = helpers.new_issue(conn, "개인 번호 이슈")
    assert iid > teamrange.CEILINGS["issue"]
    assert tracker.delete(conn, iid) is True


def test_log_update_refuses_team_server_row(conn):
    _seed(conn, "issue_log", 200, issue_id=TEAM, at=NOW, text="서버 로그")
    with pytest.raises(tracker.TeamRecordLocked):
        tracker.log_update(conn, TEAM, 200, "고친 글")
    assert not conn.in_transaction
    assert conn.execute("SELECT text FROM issue_log WHERE id=200").fetchone()[0] == "서버 로그"


def test_log_update_allows_temp_row(conn):
    lid = tracker.add_log(conn, TEAM, "임시 로그")
    assert lid > teamrange.CEILINGS["issue_log"]
    assert tracker.log_update(conn, TEAM, lid, "고친 임시 로그") is True
    assert conn.execute("SELECT text FROM issue_log WHERE id=?", (lid,)).fetchone()[0] == "고친 임시 로그"


def test_log_delete_refuses_team_server_row(conn):
    _seed(conn, "issue_log", 200, issue_id=TEAM, at=NOW, text="서버 로그")
    with pytest.raises(tracker.TeamRecordLocked):
        tracker.log_delete(conn, TEAM, 200)
    assert conn.execute("SELECT COUNT(*) FROM issue_log WHERE id=200").fetchone()[0] == 1


def test_log_delete_allows_temp_row(conn):
    lid = tracker.add_log(conn, TEAM, "임시 로그")
    assert [r["entity"] for r in _outbox(conn)] == ["log"]
    assert tracker.log_delete(conn, TEAM, lid) is True
    assert _outbox(conn) == []


def _dec(conn, rid, **kw):
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM issue_decision WHERE issue_id=?", (TEAM,)).fetchone()[0]
    return _seed(conn, "issue_decision", rid, issue_id=TEAM, seq=seq, title="결정", created=NOW, **kw)


def test_reopen_decision_refuses_team_server_row(conn):
    did = _dec(conn, 220, state="answered", answer="네")
    with pytest.raises(tracker.TeamRecordLocked):
        tracker.reopen_decision(conn, did)
    assert not conn.in_transaction
    assert tracker.get_decision(conn, did)["state"] == "answered"


def test_reopen_decision_allows_temp_row(conn):
    did = _raw(conn, "INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?, 1001, '임시 결정', ?)",
               TEAM, NOW)
    assert did > teamrange.CEILINGS["issue_decision"]
    assert tracker.answer_decision(conn, did, answer="네", by="user")
    assert tracker.reopen_decision(conn, did) is True
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_issue_report_delete_refuses_team_server_row(conn):
    _seed(conn, "issue_report", 210, issue_id=TEAM, title="서버 리포트", created=NOW)
    with pytest.raises(tracker.TeamRecordLocked):
        issue_report.delete(conn, TEAM, 210)
    assert tracker.get_report(conn, TEAM, 210) is not None


def test_issue_report_delete_allows_temp_row(conn):
    rid = _raw(conn, "INSERT INTO issue_report(issue_id, title, created) VALUES(?, '임시 리포트', ?)", TEAM, NOW)
    assert rid > teamrange.CEILINGS["issue_report"]
    assert [r["entity"] for r in _outbox(conn)] == ["report"]
    assert issue_report.delete(conn, TEAM, rid) is True
    assert tracker.get_report(conn, TEAM, rid) is None
    assert _outbox(conn) == []


def test_issue_file_delete_refuses_team_server_row(conn):
    _seed(conn, "issue_file", 400, issue_id=TEAM, name="a.txt", created=NOW)
    with pytest.raises(tracker.TeamRecordLocked):
        issue_file.delete(conn, TEAM, 400)
    assert tracker.get_file(conn, TEAM, 400) is not None


def test_issue_file_delete_allows_temp_row(conn):
    fid = _raw(conn, "INSERT INTO issue_file(issue_id, name, created) VALUES(?, 'a.txt', ?)", TEAM, NOW)
    assert fid > teamrange.CEILINGS["issue_file"]
    assert [r["entity"] for r in _outbox(conn)] == ["file"]
    assert issue_file.delete(conn, TEAM, fid) is True
    assert tracker.get_file(conn, TEAM, fid) is None
    assert _outbox(conn) == []


def test_sessionchat_drop_swallows_locked(conn):
    """보상 지우기는 거절을 삼키고 다음 첨부로 간다 — 첫 거절이 뒤 첨부를 막지 않는다(spec 3.3 「흐름은 그대로」)."""
    _seed(conn, "issue_file", 400, issue_id=TEAM, name="a.txt", created=NOW)
    _seed(conn, "issue_file", 401, issue_id=TEAM, name="b.txt", created=NOW)
    sessionchat._drop(conn, TEAM, [400, 401])
    assert not conn.in_transaction
    assert tracker.get_file(conn, TEAM, 400) is not None and tracker.get_file(conn, TEAM, 401) is not None


# ── 합치기 되돌리기 ─────────────────────────────────────────────────────

def _team_repo(conn):
    _raw(conn, "INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
               " VALUES('edge', 'edge', 'org/edge', 'main', 1, 1, ?, ?)", NOW, NOW)


def _server_issue(iid, **kw):
    row = {"id": iid, "title": "합친 일", "body": "", "state": "open", "prio": "normal", "kind": "normal",
           "size": "S", "tags": "repo:edge", "due": None, "end_kind": "", "owner": "", "launch_model": "",
           "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "alice", "closed_login": "",
           "created": NOW, "updated": NOW, "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 7}
    row.update(kw)
    return row


def _merged_team(conn, monkeypatch):
    _team_repo(conn)
    team_fixture.team_issue(conn, 160, title="가", tags="repo:edge", size="S")
    team_fixture.team_issue(conn, 161, title="나", tags="repo:edge", size="S")
    team_fixture.FakeApi(monkeypatch).on("POST", "/issues", 201, {"issue": _server_issue(170)})
    new_id, err = tracker.merge_register(conn, [160, 161], "합친 일", "")
    assert err is None and new_id == 170
    return new_id


def test_merge_rollback_refused_for_team(conn, monkeypatch):
    new_id = _merged_team(conn, monkeypatch)
    before = {i: tracker.get(conn, i)["state"] for i in (160, 161)}
    assert before == {160: "done", 161: "done"}
    with pytest.raises(tracker.TeamRecordLocked):
        tracker.merge_rollback(conn, new_id)
    assert {i: tracker.get(conn, i)["state"] for i in (160, 161)} == before        # 원본은 복원되지 않았다
    assert tracker.get(conn, new_id) is not None and tracker.merge_of(conn, new_id) is not None
    code, body, loc = issues.handle_merge_rollback(new_id, {})
    assert code == 400 and teamschema.GUARD_MSG in body and loc == ""
    assert tracker.get(conn, new_id) is not None


# ── 화면 핸들러 400 ────────────────────────────────────────────────────

def test_screen_handlers_answer_400(conn):
    _seed(conn, "issue_log", 200, issue_id=TEAM, at=NOW, text="서버 로그")
    _seed(conn, "issue_report", 210, issue_id=TEAM, title="서버 리포트", created=NOW)
    _seed(conn, "issue_file", 400, issue_id=TEAM, name="a.txt", created=NOW)
    did = _dec(conn, 220, state="answered", answer="네")
    for code, body, loc in (issues.handle_delete(TEAM, {}),
                            issues.handle_log_edit(TEAM, 200, {"text": ["고친 글"]}),
                            issues.handle_log_delete(TEAM, 200, {}),
                            issues.handle_report_delete(TEAM, 210, {}),
                            issues.handle_file_delete(TEAM, 400, {})):
        assert code == 400 and teamschema.GUARD_MSG in body and loc == ""
    code, body, loc = decisions.handle_reopen(did, {})
    assert code == 400 and teamschema.GUARD_MSG in body and not loc
    assert tracker.get(conn, TEAM) is not None
    assert conn.execute("SELECT text FROM issue_log WHERE id=200").fetchone()[0] == "서버 로그"
    assert tracker.get_report(conn, TEAM, 210) is not None and tracker.get_file(conn, TEAM, 400) is not None
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert not any("결정 되돌림" in r["text"] for r in tracker.logs(conn, TEAM))


# ── 인박스 묶음 버리기 ──────────────────────────────────────────────────

def test_inbox_discard_bundle_of_ideas_still_works(conn):
    """조각은 팀이 아니다(개인 번호) — 합류한 콘솔에서도 묶음째 버려진다."""
    root = tracker.create(conn, "조각 묶음", kind="idea")
    child = tracker.create(conn, "묶인 조각", kind="idea", parent_id=root)
    assert root > teamrange.CEILINGS["issue"] and child > teamrange.CEILINGS["issue"]
    page = inbox.render_detail("tok", root)
    assert f'/inbox/{root}/delete"' in page
    code, _body, loc = inbox.handle_delete(root, {})
    assert (code, loc) == (302, "/inbox")
    assert tracker.get(conn, root) is None and tracker.get(conn, child) is None


def test_inbox_discard_refuses_team_member(conn, monkeypatch):
    """묶음 안에 팀 번호대 행이 끼어 있으면 하나도 지우지 않고 400 — 단추도 그리지 않는다."""
    root = tracker.create(conn, "조각 묶음", kind="idea")
    child = tracker.create(conn, "묶인 조각", kind="idea", parent_id=root)
    monkeypatch.setattr(inbox, "_subtree_ids", lambda c, iid: [int(iid), child, TEAM])
    assert f'/inbox/{root}/delete"' not in inbox.render_detail("tok", root)
    code, body, _loc = inbox.handle_delete(root, {})
    assert code == 400 and teamschema.GUARD_MSG in body
    assert tracker.get(conn, root) is not None and tracker.get(conn, child) is not None
    assert tracker.get(conn, TEAM) is not None


# ── 단추 숨김 ──────────────────────────────────────────────────────────

def test_buttons_hidden(conn, monkeypatch):
    import console
    _seed(conn, "issue_log", 200, issue_id=TEAM, at=NOW, text="서버 로그")
    temp = tracker.add_log(conn, TEAM, "임시 로그")
    merged = _merged_team(conn, monkeypatch)
    mine = helpers.new_issue(conn, "개인")
    mine_log = tracker.add_log(conn, mine, "개인 로그")
    monkeypatch.setattr(console, "_read_token", lambda: "TOK")
    with helpers.LiveConsole() as lc:
        code, body = lc.get(f"/issues/{TEAM}")
        assert code == 200
        assert f'/issues/{TEAM}/delete"' not in body
        assert "editlog=200#log200" not in body                      # 서버 로그 — 고치기 연필 없음
        assert f"editlog={temp}#log{temp}" in body                    # 임시 로그는 고칠 수 있다
        code, body = lc.get(f"/issues/{TEAM}?editlog=200")
        assert code == 200 and f"/issues/{TEAM}/log/200/delete" not in body and f"/log/200/edit" not in body
        code, body = lc.get(f"/issues/{merged}")
        assert code == 200 and f"/issues/{merged}/merge-rollback" not in body
        code, body = lc.get(f"/issues/{mine}")
        assert code == 200 and f'/issues/{mine}/delete"' in body and f"editlog={mine_log}#log{mine_log}" in body


def test_personal_issue_unchanged(conn):
    a = helpers.new_issue(conn, "개인 가")
    b = helpers.new_issue(conn, "개인 나")
    lid = tracker.add_log(conn, a, "개인 로그")
    assert tracker.log_update(conn, a, lid, "고친 개인 로그") is True
    assert tracker.log_delete(conn, a, lid) is True
    did = _raw(conn, "INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?, 1, '개인 결정', ?)", a, NOW)
    assert tracker.answer_decision(conn, did, answer="네", by="user")
    assert tracker.reopen_decision(conn, did) is True
    rid = _raw(conn, "INSERT INTO issue_report(issue_id, title, created) VALUES(?, '리포트', ?)", a, NOW)
    assert issue_report.delete(conn, a, rid) is True
    fid = _raw(conn, "INSERT INTO issue_file(issue_id, name, created) VALUES(?, 'a.txt', ?)", a, NOW)
    assert issue_file.delete(conn, a, fid) is True
    new_id, err = tracker.merge_register(conn, [a, b], "개인 합치기", "")
    assert err is None
    restored, err = tracker.merge_rollback(conn, new_id)
    assert err is None and sorted(restored) == sorted([a, b])
    code, _body, loc = issues.handle_delete(a, {})
    assert code == 200 and tracker.get(conn, a) is None
    assert _outbox(conn) == []


def test_report_file_reopen_buttons_hidden(conn, monkeypatch):
    """리포트·첨부 지우기와 결정 「다시 열기」·「되돌림」 — 서버 행은 단추가 없고, 임시 행은 그대로 있다(양성 대조)."""
    import console
    now = tracker._now()
    _seed(conn, "issue_report", 210, issue_id=TEAM, title="서버 리포트", created=NOW)
    temp_rep = _raw(conn, "INSERT INTO issue_report(issue_id, title, created) VALUES(?, '임시 리포트', ?)", TEAM, NOW)
    _seed(conn, "issue_file", 400, issue_id=TEAM, name="a.txt", created=NOW)
    temp_file = _raw(conn, "INSERT INTO issue_file(issue_id, name, created) VALUES(?, 'b.txt', ?)", TEAM, NOW)
    did = _dec(conn, 220, state="answered", answer="네", answered_by="default-auto", answered_at=now)
    temp_did = _raw(conn, "INSERT INTO issue_decision(issue_id, seq, title, created, state, answer, answered_by,"
                          " answered_at) VALUES(?, 1001, '임시 결정', ?, 'answered', '네', 'default-auto', ?)",
                    TEAM, NOW, now)
    assert temp_did > teamrange.CEILINGS["issue_decision"]
    monkeypatch.setattr(console, "_read_token", lambda: "TOK")
    with helpers.LiveConsole() as lc:
        code, body = lc.get(f"/issues/{TEAM}")
        assert code == 200
        assert f"/issues/{TEAM}/report/210/delete" not in body
        assert f"/issues/{TEAM}/report/{temp_rep}/delete" in body
        assert f"/issues/{TEAM}/file/400/delete" not in body
        assert f"/issues/{TEAM}/file/{temp_file}/delete" in body
        assert f"/decisions/{did}/reopen" not in body
        assert f"/decisions/{temp_did}/reopen" in body
        code, body = lc.get("/decisions?f=revert")
        assert code == 200
        assert f"/decisions/{did}/reopen" not in body and f"/decisions/{temp_did}/reopen" in body
    # 회차 카드·「회차 이전 기록」이 쓰는 리포트 카드도 같은 술어를 받는다
    lock = tracker.team_lock_check(conn, TEAM)
    html = issue_report_view.render_card("TOK", TEAM, tracker.reports_for(conn, TEAM), lock=lock)
    assert "/report/210/delete" not in html and f"/report/{temp_rep}/delete" in html
    assert "/report/210/delete" in issue_report_view.render_card("TOK", TEAM, tracker.reports_for(conn, TEAM))
