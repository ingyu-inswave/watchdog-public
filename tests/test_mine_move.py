"""「내가 할 일」 옮기기·되돌리기 쓰기 길(이슈 #20152 판 1 작업 3) — `POST /issues/<id>/move`(`mineact.handle_move`).

답은 늘 JSON 이다(fetch 전용). 든 때의 판(`was`)은 `mine.was_of` 지문이다(R10). 이름은 모두 지어낸 것이다."""
import json
import sqlite3

import issues
import mine
import tracker
from helpers import LiveConsole, new_issue
from team_fixture import joined, team_issue


def _post(iid, **kw):
    form = {"token": ["tok"], "fmt": ["json"]}
    form.update({k: [str(v)] for k, v in kw.items()})
    code, body, loc = issues.handle_move(iid, form)
    assert loc == ""                       # fetch 전용 — 302 가 없다
    return code, json.loads(body)


def _was(conn, iid):
    return mine.was_of(tracker.get(conn, iid))


def _logs(conn, iid):
    return [dict(r) for r in conn.execute("SELECT id, at, text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _tags(conn, iid):
    return set(filter(None, (tracker.get(conn, iid)["tags"] or "").split(",")))


def test_move_to_decide_writes_tag_and_log(conn):
    a = new_issue(conn, "가나은행 견적 회신", owner="me", tags="repo:x")
    code, got = _post(a, to="decide", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    assert got["stays"] == "decide" and got["said"] == "「정할 것」으로 옮겼다"
    assert _tags(conn, a) == {"repo:x", mine.TAG_DECIDE}
    logs = _logs(conn, a)
    assert logs[-1]["text"] == "[옮김] 할 일 → 정할 것"
    assert got["updated"] == _was(conn, a)          # 새 지문 — 다음 옮기기의 `was`
    assert got["undo"] == {"undo": "1", "gal": "todo", "pin": "0", "pin_rank": "", "lid": logs[-1]["id"],
                           "was": got["updated"]}


def test_move_to_now_pins(conn):
    b, c = new_issue(conn, "다른 고정 하나", owner="me"), new_issue(conn, "다른 고정 둘", owner="me")
    tracker.set_pinned(conn, b, 1)
    tracker.set_pinned(conn, c, 1)
    a = new_issue(conn, "견적서 다시 보기", owner="me", tags="repo:x")
    code, got = _post(a, to="now", was=_was(conn, a))
    assert code == 200 and got["ok"] is True and got["stays"] == "now"
    row = tracker.get(conn, a)
    assert row["pinned"] == 1 and row["pin_rank"] == 3       # 고정 최댓값 + 1
    assert _tags(conn, a) == {"repo:x"}
    assert _logs(conn, a)[-1]["text"] == "[옮김] 고정"
    assert got["undo"]["pin"] == "0" and got["undo"]["gal"] == "todo"


def test_move_wait_unpins_and_starts(conn):
    a = new_issue(conn, "회신 기다림", owner="me")
    tracker.set_pinned(conn, a, 1)
    code, got = _post(a, to="wait", was=_was(conn, a))
    assert code == 200 and got["ok"] is True and got["stays"] == "wait"
    row = tracker.get(conn, a)
    assert row["pinned"] == 0 and row["pin_rank"] is None
    assert _tags(conn, a) == {mine.TAG_WAIT}
    assert _logs(conn, a)[-1]["text"] == "[옮김] 할 일 → 기다리는 것 · 고정 풂 · 기다림 시작"
    assert got["undo"]["pin"] == "1" and got["undo"]["pin_rank"] == "1"
    assert mine.wait_from(_logs(conn, a)) == tracker.today_str()


def test_move_unpins_hidden_chain_member(conn):
    """고정은 행 단위로 보인다 — 접힌 구성원만 고정이어도 기다림에 놓으면 그 행의 고정이 풀린다(#20011 과 같은 자)."""
    first = new_issue(conn, "사슬 처음", owner="me")        # 일이 안 끝난 처음 이슈는 제 행이라(이슈 #20657) 접힌 것은 가운데 이슈다
    root = new_issue(conn, "사슬 시작", owner="me", parent_id=first)
    a = new_issue(conn, "사슬 다음", owner="me", parent_id=root)
    for i in (first, root):
        tracker.update(conn, i, state="done")
    tracker.set_pinned(conn, root, 1)
    code, got = _post(a, to="wait", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    assert tracker.get(conn, root)["pinned"] == 0
    assert "고정 풂" in _logs(conn, a)[-1]["text"]


def test_move_refuses_stale(conn):
    a = new_issue(conn, "그새 바뀔 것", owner="me", tags="repo:x")
    before_logs = _logs(conn, a)
    code, got = _post(a, to="decide", was="0000000000000000")
    assert code == 409 and got == {"ok": False, "stale": True, "said": "그새 바뀌었다. 새 목록을 받았다"}
    assert _tags(conn, a) == {"repo:x"} and _logs(conn, a) == before_logs
    # 다른 기기가 고정만 바꿨어도(updated 는 안 오른다) 그새 바뀐 것이다(R10)
    was = _was(conn, a)
    tracker.set_pinned(conn, a, 1)
    code, got = _post(a, to="wait", was=was)
    assert code == 409 and got["stale"] is True
    assert tracker.get(conn, a)["pinned"] == 1 and _tags(conn, a) == {"repo:x"}


def test_move_undo_restores(conn):
    a = new_issue(conn, "되돌릴 것", owner="me", tags="repo:x")
    b = new_issue(conn, "뒤 고정", owner="me")
    tracker.set_pinned(conn, a, 1)        # pin_rank 1
    tracker.set_pinned(conn, b, 1)        # pin_rank 2
    code, got = _post(a, to="wait", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    lid = got["undo"]["lid"]
    code, back = _post(a, **got["undo"])
    assert code == 200 and back["ok"] is True and back["updated"] == _was(conn, a)
    row = tracker.get(conn, a)
    assert _tags(conn, a) == {"repo:x"}
    assert row["pinned"] == 1 and row["pin_rank"] == 1        # 고정 최댓값 + 1(3)이 아니라 앞 차례
    logs = _logs(conn, a)
    assert [lg["text"] for lg in logs[-2:]] == ["[옮김] 할 일 → 기다리는 것 · 고정 풂 · 기다림 시작",
                                               f"[되돌림] #{lid} 할 일 → 기다리는 것 · 고정 풂 · 기다림 시작"]
    assert mine.wait_from(logs) is None                       # 되돌린 시작 줄은 안 센다
    # 두 번 되돌리기는 그새 바뀐 것이다 — 아무것도 안 쓴다
    code, again = _post(a, **got["undo"])
    assert code == 409 and again["stale"] is True and len(_logs(conn, a)) == len(logs)


def test_move_undo_unpins_what_now_pinned(conn):
    a = new_issue(conn, "고정했다 되돌림", owner="me")
    code, got = _post(a, to="now", was=_was(conn, a))
    assert tracker.get(conn, a)["pinned"] == 1
    code, back = _post(a, **got["undo"])
    assert code == 200 and back["ok"] is True
    row = tracker.get(conn, a)
    assert row["pinned"] == 0 and row["pin_rank"] is None
    assert _logs(conn, a)[-1]["text"] == f"[되돌림] #{got['undo']['lid']} 고정"


def test_move_undo_refuses_bad_values(conn):
    a = new_issue(conn, "엉뚱한 되돌리기", owner="me")
    other = new_issue(conn, "다른 이슈", owner="me")
    code, got = _post(other, to="decide", was=_was(conn, other))
    lid = got["undo"]["lid"]
    was = _was(conn, a)
    assert _post(a, undo="1", gal="todo", pin="0", pin_rank="", lid=lid, was=was)[0] == 409       # 남의 줄
    assert _post(a, undo="1", gal="엉뚱", pin="0", pin_rank="", lid=lid, was=was)[0] == 400
    assert _post(a, undo="1", gal="todo", pin="2", pin_rank="", lid=lid, was=was)[0] == 400
    assert _post(a, undo="1", gal="todo", pin="1", pin_rank="x", lid=lid, was=was)[0] == 400
    assert _post(a, undo="1", gal="todo", pin="0", pin_rank="", lid="x", was=was)[0] == 400
    assert _logs(conn, a) == [] and _tags(conn, a) == set()


def test_move_team_refuses_gallery(conn):
    joined(conn)
    t = team_issue(conn, 150, owner="me", tags="repo:x")
    code, got = _post(t, to="decide", was=_was(conn, t))
    assert code == 200 and got == {"ok": False, "said": mine.TEAM_OFF}
    assert _tags(conn, t) == {"repo:x"}
    code, got = _post(t, to="now", was=_was(conn, t))
    assert code == 200 and got["ok"] is True and tracker.get(conn, t)["pinned"] == 1
    assert _tags(conn, t) == {"repo:x"}


def _outbox(conn, iid):
    return [dict(r) for r in conn.execute("SELECT entity, row_id FROM sync_outbox WHERE issue_id=? ORDER BY id", (iid,))]


def test_move_team_pin_leaves_no_shared_trace(conn):
    """팀 이슈의 고정·고정 풂·되돌리기는 각자 칸(`pinned`)만 바꾼다 — 기록 줄을 쓰면 `team_log_ins` 트리거가 팀 서버로 보내
    남의 화면에 지울 수 없게 남는다(결정 26: 내 정리는 남에게 새지 않는다). 되돌리기는 옮김 줄 없이 `was`·`pin` 으로 한다."""
    joined(conn)
    t = team_issue(conn, 151, owner="me", tags="repo:x")
    n0 = len(_logs(conn, t))
    code, got = _post(t, to="now", was=_was(conn, t))
    assert code == 200 and got["ok"] is True and tracker.get(conn, t)["pinned"] == 1
    assert got["undo"]["lid"] == ""
    code, back = _post(t, **got["undo"])
    assert code == 200 and back["ok"] is True and tracker.get(conn, t)["pinned"] == 0
    tracker.set_pinned(conn, t, 1)
    code, got = _post(t, to="todo", was=_was(conn, t))           # 제 갈래 칸에 놓기 — 고정만 푼다
    assert code == 200 and got["ok"] is True and tracker.get(conn, t)["pinned"] == 0
    code, back = _post(t, **got["undo"])
    assert code == 200 and back["ok"] is True and tracker.get(conn, t)["pinned"] == 1
    assert len(_logs(conn, t)) == n0
    assert [o for o in _outbox(conn, t) if o["entity"] == "log"] == []
    assert _outbox(conn, t) == []                                 # 고정은 함께 쓰는 칸이 아니다 — 아무것도 안 간다


def test_move_team_undo_still_checks_was(conn):
    joined(conn)
    t = team_issue(conn, 152, owner="me")
    code, got = _post(t, to="now", was=_was(conn, t))
    assert _post(t, **got["undo"])[0] == 200
    code, again = _post(t, **got["undo"])                         # 두 번 되돌리기 — 그새 바뀜
    assert code == 409 and again["stale"] is True and tracker.get(conn, t)["pinned"] == 0


def test_move_local_undo_still_needs_line(conn):
    a = new_issue(conn, "줄 없는 되돌리기", owner="me")
    assert _post(a, undo="1", gal="todo", pin="0", pin_rank="", lid="", was=_was(conn, a))[0] == 400


def test_move_keeps_session_list_cache(conn, monkeypatch):
    """옮기기·되돌리기는 세션 목록이 읽는 것(`wait:*` 태그·상태·예약)을 안 바꾼다 — 캐시를 비우면 다음 목록이 「세션 상태를
    모으는 중」으로 떨어져 판이 밀린다(최종 리뷰 2)."""
    import sessionlist
    dropped = []
    monkeypatch.setattr(sessionlist, "drop_list_cache", lambda *a, **k: dropped.append(1))
    a = new_issue(conn, "캐시 그대로", owner="me")
    code, got = _post(a, to="decide", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    assert _post(a, **got["undo"])[0] == 200
    assert dropped == []


def test_move_here_noop(conn):
    a = new_issue(conn, "할 일 그대로", owner="me")
    was = _was(conn, a)
    code, got = _post(a, to="todo", was=was)
    assert code == 200 and got == {"ok": False, "said": "여기 있다"}
    assert _logs(conn, a) == [] and _was(conn, a) == was


def test_move_closed_409(conn):
    a = new_issue(conn, "끝난 일", owner="me", state="done")
    code, got = _post(a, to="decide", was=_was(conn, a))
    assert code == 409 and got["ok"] is False and got["said"] == mine.CLOSED_OFF
    assert _tags(conn, a) == set()


def test_move_bad_to_400(conn):
    a = new_issue(conn, "칸 이름 틀림", owner="me")
    code, got = _post(a, to="later", was=_was(conn, a))
    assert code == 400 and got["ok"] is False
    code, got = _post(99999, to="now", was="x")
    assert code == 404 and got["ok"] is False


def test_move_db_error_500(conn, monkeypatch):
    a = new_issue(conn, "쓰다 실패", owner="me", tags="repo:x")
    was = _was(conn, a)

    def boom(*a, **kw):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(tracker, "add_log", boom)
    code, got = _post(a, to="decide", was=was)
    assert code == 500 and got == {"ok": False, "said": "옮기지 못했다. 아무것도 바뀌지 않았다"}
    assert _tags(conn, a) == {"repo:x"} and _was(conn, a) == was      # 태그 쓰기도 한 트랜잭션으로 되돌아갔다


def test_move_needs_token(monkeypatch):
    import console
    assert console.ISSUE_FORM_ACTIONS["move"] == "handle_move"
    assert console.parse_issue_path("/issues/7/move") == (7, "move")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    a = new_issue(conn, "길로 옮기기", owner="me")
    was = _was(conn, a)
    conn.close()
    with LiveConsole() as c:
        code, _loc, _body = c.post(f"/issues/{a}/move", {"to": "decide", "was": was, "fmt": "json"}, token="bad")
        assert code == 403
        code, _loc, body = c.post(f"/issues/{a}/move", {"to": "decide", "was": was, "fmt": "json"}, token="tok")
        assert code == 200 and json.loads(body)["ok"] is True
    conn = tracker.connect()
    assert mine.TAG_DECIDE in _tags(conn, a)
    conn.close()
