"""결정·리포트·첨부의 서버 먼저와 임시 번호(이슈 #2294 판 C 작업 6c, spec 3.3·3.5) — 합류한 콘솔의 팀 이슈에서
`tracker.add_decision`·`issue_report.save`·`save_with_bundle`·`issue_file.save` 가 서버에 먼저 만들어 서버 번호로
넣는지, 못 닿으면 임시 번호(결정 주소는 1001 부터)와 얼린 요청을 남기는지, 서버 행은 본문 쓰기가 깨져도 지우지 않는지
`FakeApi` 로 잰다."""
import json
import os

import pytest

import decisions
import issue_file
import issue_report
import sessionchat
import team_fixture
import teamapply
import teampush
import teamschema
import teamsync
import tracker

TEAM = 150
NOW = "2026-12-05T10:00:00"
HTML = b"<html><body>report</body></html>"


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", size="S")
    yield c
    c.close()


def _ctx(conn):
    return teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[])


def _dec(did, seq=1, **kw):
    return {"id": did, "issue_id": TEAM, "seq": seq, "log_id": None, "title": "고를 것", "body": "",
            "options": ["가", "나", tracker.STATUS_QUO_LABEL], "default_opt": None, "default_note": "", "step": "",
            "state": "open", "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None,
            "answered_login": "", "created": NOW, "carried_from": None, "carried_to": None} | kw


def _log(lid, text, **kw):
    return {"id": lid, "issue_id": TEAM, "at": NOW, "text": text, "by": "alice", "src_kind": "direct",
            "src_detail": ""} | kw


def _report(rid, **kw):
    return {"id": rid, "issue_id": TEAM, "title": "리포트", "bytes": len(HTML), "created": NOW, "verdict": "",
            "commit_sha": "", "no_change_reason": "", "sha256": "abc", "bundle_files": 0, "bundle_bytes": 0} | kw


def _file(fid, **kw):
    return {"id": fid, "issue_id": TEAM, "name": "a.txt", "bytes": 3, "created": NOW, "note": "", "evidence": 0,
            "sha256": "def"} | kw


def _outbox(conn, entity=None):
    sql, args = "SELECT * FROM sync_outbox", ()
    if entity:
        sql, args = sql + " WHERE entity=?", (entity,)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]


def _fetch(conn, kind, rid):
    r = conn.execute("SELECT * FROM team_fetch WHERE kind=? AND id=?", (kind, rid)).fetchone()
    return dict(r) if r else None


def _boom(*_a, **_kw):
    raise OSError("disk full")


# ── 결정 ──────────────────────────────────────────────────────────────

def test_decision_server_first_with_log_text(conn, monkeypatch):
    lid = tracker.add_log(conn, TEAM, "[결정 필요] 어느 쪽?")
    assert lid > 10_000_000 and len(_outbox(conn, "log")) == 1
    api = team_fixture.FakeApi(monkeypatch).on(
        "POST", f"/issues/{TEAM}/decisions", 201,
        {"decision": _dec(101, log_id=501), "log": _log(501, "[결정 필요] 어느 쪽?")})
    did = tracker.add_decision(conn, TEAM, log_id=lid, title="고를 것", body="", options=["가", "나"])
    assert did == 101
    (_m, path, sent, _q, _h, timeout), = api.calls
    body = json.loads(sent)
    assert path == f"/issues/{TEAM}/decisions" and timeout == 5
    assert body["log_text"] == "[결정 필요] 어느 쪽?" and "log_id" not in body
    assert body["options"][-1] == tracker.STATUS_QUO_LABEL and body["op_id"].startswith("pcA0001-rf-")
    assert conn.execute("SELECT 1 FROM issue_log WHERE id=?", (lid,)).fetchone() is None
    assert conn.execute("SELECT text FROM issue_log WHERE id=501").fetchone()[0] == "[결정 필요] 어느 쪽?"
    assert tracker.get_decision(conn, 101)["log_id"] == 501
    assert _outbox(conn) == []                                                   # 로그 줄도, 결정 줄도 없다
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0


def test_decision_log_text_carries_log_src_and_takes_server_row(conn, monkeypatch):
    """`log_text` 로 실어 간 결정 로그는 그 로그의 출처를 요청 `src` 로 싣고(서버가 그 출처로 로그를 쓴다), 바꿔 단 로컬 행은
    서버 행의 `at`·출처를 받는다 — 묻은 콘솔과 서버·다른 PC 의 로그 행이 같다(작업 12 고침, 판 B 2.3 로그 행 칸)."""
    lid = tracker.add_log(conn, TEAM, "[결정 필요] 어느 쪽?", src=("cli", "issue-decide"))
    server_log = _log(501, "[결정 필요] 어느 쪽?", at="2026-12-05T10:00:07", src_kind="cli", src_detail="issue-decide")
    api = team_fixture.FakeApi(monkeypatch).on(
        "POST", f"/issues/{TEAM}/decisions", 201, {"decision": _dec(101, log_id=501), "log": server_log})
    assert tracker.add_decision(conn, TEAM, log_id=lid, title="고를 것", body="", options=["가", "나"]) == 101
    assert json.loads(api.calls[0][2])["src"] == {"kind": "cli", "detail": "issue-decide"}
    got = conn.execute("SELECT at, text, src_kind, src_detail FROM issue_log WHERE id=501").fetchone()
    assert tuple(got) == ("2026-12-05T10:00:07", "[결정 필요] 어느 쪽?", "cli", "issue-decide")


def test_decision_server_first_with_log_id(conn, monkeypatch):
    with teamschema.applying(conn, "t"):
        teamapply.apply_log_row(conn, _log(501, "[결정 필요] 이미 간 로그"))
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/decisions", 201,
                                                {"decision": _dec(101, log_id=501), "log": None})
    assert tracker.add_decision(conn, TEAM, log_id=501, title="고를 것", body="") == 101
    body = json.loads(api.calls[0][2])
    assert body["log_id"] == 501 and "log_text" not in body
    assert _outbox(conn) == []


def test_decision_without_log_sends_neither(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _dec(101)})
    assert tracker.add_decision(conn, TEAM, title="고를 것", body="") == 101
    body = json.loads(api.calls[0][2])
    assert "log_id" not in body and "log_text" not in body


def test_decision_offline_temp_seq_1001(conn, monkeypatch):
    with teamschema.applying(conn, "t"):
        teamapply.apply_decision_row(conn, _dec(101, seq=3), _ctx(conn))
    api = team_fixture.FakeApi(monkeypatch)                                       # 못 닿음
    did = tracker.add_decision(conn, TEAM, title="임시", body="")
    row = tracker.get_decision(conn, did)
    assert did > 1_000_000 and row["seq"] == 1001
    sent = json.loads(api.calls[0][2])
    line, = _outbox(conn, "decision")
    assert line["row_id"] == did and line["op_id"] == sent["op_id"]               # 서버 먼저에 쓴 값
    assert json.loads(line["body"]) == sent                                       # 보낸 바이트 그대로
    again = tracker.add_decision(conn, TEAM, title="임시 둘", body="")             # 끊김 표시 — 망을 부르지 않는다
    assert tracker.get_decision(conn, again)["seq"] == 1002 and len(api.calls) == 1
    assert _outbox(conn, "decision")[-1]["op_id"].startswith("pcA0001-rf-")


def test_decision_in_transaction_is_temp(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _dec(101)})
    conn.execute("UPDATE issue SET rank=rank WHERE id=?", (TEAM,))                 # 호출자의 트랜잭션이 열려 있다
    assert conn.in_transaction
    did = tracker.add_decision(conn, TEAM, title="안", body="")
    assert api.calls == [] and did > 1_000_000 and tracker.get_decision(conn, did)["seq"] == 1001


def test_personal_issue_decision_unchanged(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    iid = tracker.create(conn, "개인", size="S")
    did = tracker.add_decision(conn, iid, title="개인 결정", body="")
    assert api.calls == [] and tracker.get_decision(conn, did)["seq"] == 1


# ── 리포트 ────────────────────────────────────────────────────────────

def test_report_server_first_writes_body(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/reports", 201,
                                                {"report": _report(101), "todos": []})
    rid = issue_report.save(conn, TEAM, "리포트", HTML)
    assert rid == 101
    (_m, _p, data, query, _h, timeout), = api.calls
    assert data == HTML and timeout == 30
    assert set(query) == {"op_id", "title", "commit_sha", "no_change_reason", "at"}
    with open(issue_report.path_for(TEAM, 101), "rb") as f:
        assert f.read() == HTML
    assert _fetch(conn, "report", 101) is None                                     # 본문은 디스크에 있다
    assert _outbox(conn) == []


def test_report_server_first_and_body_write_failure_keeps_row(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/reports", 201,
                                         {"report": _report(101), "todos": [
                                             {"id": 201, "issue_id": TEAM, "report_id": 101, "label": "",
                                              "text": "확인", "created": NOW, "done_at": None, "done_login": ""}]})
    monkeypatch.setattr(issue_report, "_write_report", _boom)
    rid = issue_report.save(conn, TEAM, "리포트", HTML)                            # 예외 없음
    assert rid == 101
    assert tracker.get_report(conn, TEAM, 101) is not None
    assert conn.execute("SELECT report_id FROM human_todo WHERE id=201").fetchone()[0] == 101
    fetch = _fetch(conn, "report", 101)
    assert fetch["state"] == "wait" and fetch["sha256"] == "abc"                  # lazy 가 아니라 wait(판정 1)
    assert _outbox(conn) == []


def test_report_with_bundle_uploads_tar_once(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/reports", 201,
                                                {"report": _report(101, bundle_files=1), "todos": []})
    files = {"proto.html": b"<p>proto</p>"}
    rid = issue_report.save_with_bundle(conn, TEAM, "리포트", HTML, files)
    assert rid == 101 and len(api.calls) == 1
    data = api.calls[0][2]
    assert issue_report.unpack_upload(data) == (HTML, files)
    with open(os.path.join(issue_report.bundle_dir(TEAM, 101), "proto.html"), "rb") as f:
        assert f.read() == b"<p>proto</p>"
    assert os.path.isfile(issue_report.path_for(TEAM, 101))


def test_report_offline_temp_row_freezes_query(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)                                       # 못 닿음
    rid = issue_report.save(conn, TEAM, "", HTML)                                 # 빈 제목 — 행은 「결과 리포트」
    assert rid > 2_000_000
    sent = api.calls[0][3]
    line, = _outbox(conn, "report")
    assert line["op_id"] == sent["op_id"] and json.loads(line["body"]) == sent
    # 서버가 돌아오면 보내기가 얼린 쿼리(빈 제목 그대로)와 디스크의 같은 바이트로 다시 보낸다
    teamsync.mark_up(conn)
    api.on("POST", f"/issues/{TEAM}/reports", 201, {"report": _report(101), "todos": []})
    assert teampush.push_once(conn) == 1
    _m, _p, data, query, _h, _t = api.calls[-1]
    assert query == sent and data == HTML
    assert tracker.get_report(conn, TEAM, 101) is not None and tracker.get_report(conn, TEAM, rid) is None


# ── 첨부 ──────────────────────────────────────────────────────────────

def test_file_server_first_and_failure_not_partialsave(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/files", 201, {"file": _file(101)})
    api.on("POST", f"/issues/{TEAM}/files", 201, {"file": _file(102)})                # 차례로 나간다
    fid = issue_file.save(conn, TEAM, "a.txt", b"abc", "메모")
    assert fid == 101
    (_m, _p, data, query, _h, timeout), = api.calls
    assert data == b"abc" and timeout == 30
    assert query["name"] == "a.txt" and query["note"] == "메모" and query["evidence"] == "0"
    assert issue_file.read(conn, TEAM, 101) == b"abc" and _fetch(conn, "file", 101) is None

    monkeypatch.setattr(issue_file, "_write", _boom)
    assert issue_file.save(conn, TEAM, "b.txt", b"xyz") == 102                    # PartialSave 도 OSError 도 아니다
    assert tracker.get_file(conn, TEAM, 102) is not None
    assert _fetch(conn, "file", 102)["state"] == "wait"
    assert _outbox(conn) == []


def test_file_offline_temp_row_freezes_query(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    fid = issue_file.save(conn, TEAM, "a.txt", b"abc")
    assert fid > 1_000_000
    line, = _outbox(conn, "file")
    assert line["op_id"] == api.calls[0][3]["op_id"] and json.loads(line["body"]) == api.calls[0][3]


# ── 보상 지우기 ───────────────────────────────────────────────────────

def test_temp_rows_compensation_still_deletes(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch)                                             # 못 닿음 — 임시 행
    monkeypatch.setattr(issue_report, "_write_report", _boom)
    with pytest.raises(OSError):
        issue_report.save(conn, TEAM, "리포트", HTML)
    assert conn.execute("SELECT COUNT(*) FROM issue_report").fetchone()[0] == 0
    monkeypatch.setattr(issue_file, "_write", _boom)
    with pytest.raises(OSError) as e:
        issue_file.save(conn, TEAM, "a.txt", b"abc")
    assert not isinstance(e.value, issue_file.PartialSave)
    assert conn.execute("SELECT COUNT(*) FROM issue_file").fetchone()[0] == 0
    assert _outbox(conn) == []                                                    # 트리거가 줄째 지웠다


def test_undo_paths_keep_server_rows(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", f"/issues/{TEAM}/decisions", 201, {"decision": _dec(101)})
    api.on("POST", f"/issues/{TEAM}/files", 201, {"file": _file(101)})
    api.on("POST", f"/issues/{TEAM}/reports", 201, {"report": _report(101, bundle_files=1), "todos": []})

    did = tracker.add_decision(conn, TEAM, title="고를 것", body="")
    decisions._undo_decision(conn, did)                                           # 지우기 거절을 삼킨다
    assert tracker.get_decision(conn, did) is not None
    assert not conn.in_transaction                                                # 실패한 DELETE 의 잠금을 닫았다

    fid = issue_file.save(conn, TEAM, "a.txt", b"abc")
    sessionchat._drop(conn, TEAM, [fid])
    assert fid == 101 and tracker.get_file(conn, TEAM, fid) is not None
    assert not conn.in_transaction

    monkeypatch.setattr(issue_report, "_write_bundle", _boom)
    rid = issue_report.save_with_bundle(conn, TEAM, "리포트", HTML, {"proto.html": b"<p>p</p>"})
    assert rid == 101 and tracker.get_report(conn, TEAM, 101) is not None
    assert _fetch(conn, "report", 101)["state"] == "wait"


# ── 리뷰 고침 ─────────────────────────────────────────────────────────

def _report_events(conn, iid=TEAM):
    return [tuple(r) for r in conn.execute("SELECT kind, issue_id, bg_id, detail FROM session_event"
                                           " WHERE kind='report' AND issue_id=? ORDER BY id", (iid,))]


def test_server_first_report_writes_same_event_as_temp_path(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/reports", 201,
                                                {"report": _report(101, title="리포트"), "todos": []})
    assert issue_report.save(conn, TEAM, "리포트", HTML) == 101
    server_first = _report_events(conn)
    assert server_first == [("report", TEAM, "", "리포트")]                       # 한 번
    monkeypatch.setattr(tracker, "teamsync_for_issue", lambda _c, _i: None)       # 임시 길 — 같은 사건
    issue_report.save(conn, TEAM, "리포트", HTML)
    assert _report_events(conn) == server_first * 2
    assert len(api.calls) == 1


def test_server_row_bundle_write_failure_notifies_once(conn, monkeypatch, capsys):
    import notify
    got = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: got.append((kind, title, kw)) or (True, ""))
    team_fixture.FakeApi(monkeypatch).on("POST", f"/issues/{TEAM}/reports", 201,
                                         {"report": _report(101, bundle_files=1), "todos": []})
    monkeypatch.setattr(issue_report, "_write_bundle", _boom)
    rid = issue_report.save_with_bundle(conn, TEAM, "리포트", HTML, {"proto.html": b"<p>p</p>"})   # 예외 없음
    assert rid == 101 and tracker.get_report(conn, TEAM, 101) is not None
    assert [(k, t) for k, t, _kw in got] == [("team", "리포트 101 의 묶음을 디스크에 못 썼다 — 본문만 남았다")]
    assert got[0][2]["issue_id"] == TEAM
    assert "리포트 101" in capsys.readouterr().err
    assert _fetch(conn, "report", 101)["state"] == "wait"


# ── 떠나기와 겹친 응답(판 5 리뷰) — 서버 먼저 응답이 오기 전에 `leave --purge` 가 끝났으면 넣지 않는다 ──────────────

@pytest.mark.parametrize("entity", ["decision", "report", "file"])
def test_server_first_response_after_leave_is_not_applied(conn, entity):
    """`apply_*_created` 는 `applying` 안에서 `team.state` 를 다시 읽어 떠났으면 넣지 않고 None(부르는 쪽은 서버에 못
    만든 것처럼 임시 길로 간다 — 떠난 콘솔에서는 읽기 전용 트리거가 그 쓰기를 막는다)."""
    other = tracker.connect()
    try:
        assert teamsync.leave(other, purge=True, drop_unsent=True)[0] == 0
    finally:
        other.close()
    if entity == "decision":
        req = teampush.Request("POST", f"/issues/{TEAM}/decisions", json_bytes=b'{"op_id":"x"}')
        got = teamsync.apply_decision_created(conn, TEAM, None, req, {"decision": _dec(101), "log": None})
    elif entity == "report":
        got = teamsync.apply_report_created(conn, TEAM, {"report": _report(101), "todos": []})
    else:
        got = teamsync.apply_file_created(conn, TEAM, {"file": _file(101)})
    assert got is None
    assert team_fixture.team_rows(conn) == team_fixture.NO_TEAM_ROWS
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
