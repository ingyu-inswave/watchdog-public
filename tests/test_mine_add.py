"""「내가 할 일」 한 줄 담기 쓰기 길(이슈 #20152 판 2 작업 3) — `POST /issues/mine-add`(`mineadd.handle_add`).

시계는 `tracker.today_str` 를 2026-12-09(수)로 둔다. 이름은 모두 지어낸 것이다."""
import json
import sqlite3

import pytest

import mine
import mineadd
import tracker
from helpers import LiveConsole, new_issue


@pytest.fixture(autouse=True)
def _wed(monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-09")


def _post(**kw):
    form = {"token": ["tok"], "fmt": ["json"]}
    form.update({k: [str(v)] for k, v in kw.items()})
    code, body, loc = mineadd.handle_add(form)
    assert loc == ""
    return code, json.loads(body)


def _issues(conn):
    return conn.execute("SELECT COUNT(*) AS n FROM issue").fetchone()["n"]


def _projects(conn):
    return {r["name"]: dict(r) for r in conn.execute("SELECT * FROM project")}


def _proj_of(conn, iid):
    return [r["project_id"] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))]


def _logs(conn, iid):
    return [dict(r) for r in conn.execute("SELECT id, at, text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _mk_project(conn, key, name):
    return tracker.project_create(conn, key, name)


def test_add_plain(conn):
    code, got = _post(text="견적서 보내기")
    assert code == 200 and got["ok"] is True
    row = tracker.get(conn, got["iid"])
    assert row["owner"] == "me" and row["size"] == "S" and row["kind"] == "normal"
    assert row["src_detail"] == "할 일 한 줄" and (row["tags"] or "") == ""
    assert got["sec"] == "todo" and got["said"] == "「할 일」에 담았다"
    assert got["undo"] == {"undo": "1", "iid": got["iid"], "pid": "", "lid": got["undo"]["lid"]}
    assert got["undo"]["lid"] == max([0] + [lg["id"] for lg in _logs(conn, got["iid"])])
    assert got["reread"] is False


def test_add_due_time_project_tag(conn):
    p = _mk_project(conn, "gana", "가나은행")
    code, got = _post(text="#가나은행/창구 ~금 18:00 교육 자료 보내기")
    assert code == 200 and got["ok"] is True
    row = tracker.get(conn, got["iid"])
    assert row["title"] == "교육 자료 보내기 · 18:00까지"
    assert row["due"] == "2026-12-11"
    assert _proj_of(conn, got["iid"]) == [p]
    assert row["tags"] == "창구"
    assert got["sec"] == "now" and got["said"] == "「지금 할 것」에 담았다"


def test_add_new_project(conn):
    code, got = _post(text="#새곳 전화")
    assert code == 200
    ps = _projects(conn)
    assert "새곳" in ps
    assert tracker.PROJECT_KEY_RE.fullmatch(ps["새곳"]["key"]) and ps["새곳"]["key"].startswith("p-")
    assert got["said"].endswith(". 프로젝트 「새곳」도 만들었다")
    assert got["undo"]["pid"] == ps["새곳"]["id"]
    assert _proj_of(conn, got["iid"]) == [ps["새곳"]["id"]]
    code, got = _post(text="#acme 견적 회신")    # 제목이 앞과 같으면 10초 가드에 걸린다
    assert code == 200 and _projects(conn)["acme"]["key"] == "acme"


def test_new_project_key_skips_used(conn):
    _mk_project(conn, "acme", "다른 이름")
    code, got = _post(text="#acme 회신")
    assert code == 200
    key = _projects(conn)["acme"]["key"]
    assert key != "acme" and key.startswith("p-")


def test_new_project_found_after_concurrent_create(conn):
    p = _mk_project(conn, "gana", "가나은행")
    before = len(_projects(conn))
    code, got = _post(text="#가나 은행 전화", seen="1", title="전화", proj="가나 은행", proj_new="1")
    assert code == 200 and got["ok"] is True
    assert len(_projects(conn)) == before
    assert got["undo"]["pid"] == ""
    assert _proj_of(conn, got["iid"]) == [p]


def test_pick_refused_without_seen(conn):
    _mk_project(conn, "sanae", "사내")
    _mk_project(conn, "saa", "사아증권")
    code, got = _post(text="#사 전화")
    assert code == 400 and got["ok"] is False
    assert got["said"] == "「#사」에 맞는 프로젝트가 여럿이다. 고르면 담을 수 있다"
    assert _issues(conn) == 0


def test_empty_title_refused(conn):
    code, got = _post(text="~금")
    assert code == 400 and got["said"] == "제목이 아직 없다"
    code, got = _post(text="전화", seen="1", title="")
    assert code == 400 and got["said"] == "제목이 아직 없다"
    assert _issues(conn) == 0


def test_seen_wins_over_reread(conn):
    p = _mk_project(conn, "gana", "가나은행")
    _mk_project(conn, "gana2", "가나 은행 본점")
    code, got = _post(text="#가나 전화", seen="1", title="전화", proj="가나은행")
    assert code == 200 and got["reread"] is True
    assert _proj_of(conn, got["iid"]) == [p]


def test_seen_date_wins_past_midnight(conn, monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-10")
    code, got = _post(text="~오늘 전화", seen="1", title="전화", due="2026-12-09")
    assert code == 200 and got["reread"] is True
    assert tracker.get(conn, got["iid"])["due"] == "2026-12-09"


@pytest.mark.parametrize("kw", [{"due": "2026-13-01"}, {"due": "12/11"}, {"tag": "repo:x"}, {"proj": "12"},
                                {"title": "가" * 201}, {"gal": "later"}])
def test_seen_values_checked(conn, kw):
    form = {"text": "전화", "seen": "1", "title": "전화"}
    form.update(kw)
    code, got = _post(**form)
    assert code == 400 and got["ok"] is False
    assert _issues(conn) == 0


def test_gallery_tags_and_wait_line(conn):
    code, got = _post(text="결재 받을지", gal="decide")
    assert code == 200
    assert tracker.get(conn, got["iid"])["tags"] == mine.TAG_DECIDE
    assert not [lg for lg in _logs(conn, got["iid"]) if lg["text"].startswith("[담음]")]
    code, got = _post(text="회신 받기", gal="wait")
    assert code == 200 and got["sec"] == "wait"
    assert tracker.get(conn, got["iid"])["tags"] == mine.TAG_WAIT
    logs = _logs(conn, got["iid"])
    line = [lg for lg in logs if lg["text"] == mineadd.WAIT_LINE]
    assert len(line) == 1 and got["undo"]["lid"] == logs[-1]["id"] == line[0]["id"]
    assert mine.wait_from(logs) == line[0]["at"][:10]


def test_duplicate_title_returns_same(conn):
    code, a = _post(text="견적서 보내기")
    code2, b = _post(text="견적서 보내기")
    assert code2 == 200 and b["dup"] is True and b["iid"] == a["iid"] and b["undo"] is None
    assert b["said"] == "방금 담은 것과 같다 — 다시 담지 않았다"
    assert _issues(conn) == 1


def test_create_fail_removes_made_project(conn, monkeypatch):
    monkeypatch.setattr(tracker, "create", lambda *a, **k: None)
    code, got = _post(text="#새곳 전화")
    assert code == 500 and got == {"ok": False, "said": "담지 못했다. 친 글은 그대로 있다"}
    assert "새곳" not in _projects(conn)


def test_create_raise_removes_made_project(conn, monkeypatch):
    """만들기가 어떤 예외로 터져도 이 담기가 막 만든 프로젝트는 지운다(리뷰 Minor 4)."""
    def boom(*a, **k):
        raise RuntimeError("터짐")
    monkeypatch.setattr(tracker, "create", boom)
    code, got = _post(text="#새곳 전화")
    assert code == 500 and got == {"ok": False, "said": "담지 못했다. 친 글은 그대로 있다"}
    assert "새곳" not in _projects(conn) and _issues(conn) == 0


def test_after_create_failure_still_answers_the_issue(conn, monkeypatch):
    """이슈가 커밋된 뒤의 일(기다림 줄)이 터져도 「담지 못했다」가 아니라 그 이슈로 답한다 — 다시 담아 두 벌이 생기지 않게(리뷰 Minor 3).
    되돌리기는 내놓지 않는다(무엇이 남았는지 확실하지 않다)."""
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "add_log", boom)
        code, got = _post(text="#새곳 회신 받기", gal="wait")
    assert code == 200 and got["ok"] is True and got["undo"] is None
    assert tracker.get(conn, got["iid"])["title"] == "회신 받기"
    assert got["said"].startswith("「기다리는 것」에 담았다") and "새곳" in got["said"]
    code, again = _post(text="#새곳 회신 받기", gal="wait")
    assert again["iid"] == got["iid"] and _issues(conn) == 1


def test_answer_names_the_project(conn):
    """답의 `proj` 는 담은 프로젝트 이름 — 화면이 새로 생긴 이름을 쪽 안 목록에 더한다(리뷰 Minor 5)."""
    _mk_project(conn, "gana", "가나은행")
    assert _post(text="#새곳 전화")[1]["proj"] == "새곳"
    assert _post(text="#가나은행 회신")[1]["proj"] == "가나은행"
    assert _post(text="그냥 일")[1]["proj"] == ""


def test_team_project_no_gallery_no_undo(conn, monkeypatch):
    _mk_project(conn, "gana", "가나은행")
    monkeypatch.setattr(mineadd, "_is_team", lambda conn, pids: True)
    code, got = _post(text="#가나은행 회신 받기", gal="wait")
    assert code == 200 and got["undo"] is None
    assert "mine:" not in (tracker.get(conn, got["iid"])["tags"] or "")
    assert not [lg for lg in _logs(conn, got["iid"]) if lg["text"] == mineadd.WAIT_LINE]
    assert "팀 이슈라 되돌리기가 없다" in got["said"]


def _undo(u):
    return _post(**u)


def test_undo_deletes_issue_and_made_project(conn):
    code, got = _post(text="#새곳 전화")
    code, u = _undo(got["undo"])
    assert code == 200 and u == {"ok": True, "said": "되돌렸다 — 이슈와 프로젝트 「새곳」를 지웠다"}
    assert tracker.get(conn, got["iid"]) is None
    assert _proj_of(conn, got["iid"]) == []
    assert "새곳" not in _projects(conn)


def test_undo_plain(conn):
    code, got = _post(text="견적서 보내기")
    code, u = _undo(got["undo"])
    assert code == 200 and u["said"] == "되돌렸다 — 이슈를 지웠다"
    assert tracker.get(conn, got["iid"]) is None


def test_undo_keeps_shared_project(conn):
    code, got = _post(text="#새곳 전화")
    pid = got["undo"]["pid"]
    other = new_issue(conn, "다른 일", projects=[pid])
    assert _proj_of(conn, other) == [pid]
    code, u = _undo(got["undo"])
    assert code == 200 and u["said"] == "되돌렸다 — 이슈를 지웠다"
    assert tracker.get(conn, got["iid"]) is None
    assert "새곳" in _projects(conn)


def test_undo_refuses_log(conn):
    code, got = _post(text="견적서 보내기")
    tracker.add_log(conn, got["iid"], "메모 한 줄")
    code, u = _undo(got["undo"])
    assert code == 409 and u["said"] == "그새 기록이 붙어 지우지 않았다. 정보에서 닫는다"
    assert tracker.get(conn, got["iid"]) is not None


def test_undo_refuses_session(conn):
    code, got = _post(text="견적서 보내기")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created) VALUES(?, ?, ?)",
                 (got["iid"], "t1", "2026-12-09T10:00:00"))
    conn.commit()
    code, u = _undo(got["undo"])
    assert code == 409 and u["said"] == "그새 세션이 붙어 지우지 않았다. 정보에서 닫는다"
    assert tracker.get(conn, got["iid"]) is not None


def test_undo_refuses_followup(conn):
    """담은 뒤 조각 꼴 후속(kind='idea')이 붙어도 붙은 것이다 — 지우지 않는다."""
    code, got = _post(text="견적서 보내기")
    tracker.set_src("web", "t")
    try:
        child = tracker.create(conn, "견적 조각", kind="idea", parent_id=got["iid"])
    finally:
        tracker.clear_src()
    assert child
    code, u = _undo(got["undo"])
    assert code == 409 and u["said"] == "그새 기록이 붙어 지우지 않았다. 정보에서 닫는다"
    assert tracker.get(conn, got["iid"]) is not None


def test_undo_refuses_old(conn):
    code, got = _post(text="견적서 보내기")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (mineadd._ago(121), got["iid"]))
    conn.commit()
    code, u = _undo(got["undo"])
    assert code == 409 and u["said"] == "담은 지 오래돼 되돌리지 않는다. 정보에서 닫는다"
    assert tracker.get(conn, got["iid"]) is not None


def test_undo_refuses_not_oneline(conn):
    a = new_issue(conn, "폼에서 만든 일", owner="me")
    code, u = _undo({"undo": "1", "iid": a, "pid": "", "lid": 0})
    assert code == 409 and u["said"] == "담은 지 오래돼 되돌리지 않는다. 정보에서 닫는다"
    assert tracker.get(conn, a) is not None


def test_undo_gone(conn):
    code, got = _post(text="견적서 보내기")
    _undo(got["undo"])
    code, u = _undo(got["undo"])
    assert code == 404 and u["said"] == "이미 없다"


def test_undo_bad_values(conn):
    code, u = _undo({"undo": "1", "iid": "x", "pid": "", "lid": 0})
    assert code == 400


def test_no_js_redirects(conn):
    code, body, loc = mineadd.handle_add({"token": ["tok"], "text": ["견적서 보내기"]})
    iid = conn.execute("SELECT MAX(id) AS n FROM issue").fetchone()["n"]
    assert (code, body, loc) == (200, "", f"/issues?t=mine&added={iid}")
    code, body, loc = mineadd.handle_add({"token": ["tok"], "text": ["~금"]})
    assert code == 400 and loc == "" and "담지 못했다" in body and "제목이 아직 없다" in body


def test_project_names_order(conn):
    a = _mk_project(conn, "pa", "다라카드")
    b = _mk_project(conn, "pb", "가나은행")
    c = _mk_project(conn, "pc", "나다생명")
    d = _mk_project(conn, "pd", "닫힌곳")
    conn.execute("UPDATE project SET state='done' WHERE id=?", (d,))
    conn.commit()
    new_issue(conn, "직접 일", owner="me", projects=[b])
    new_issue(conn, "남의 일", owner="", projects=[c])
    recent = mineadd.project_names(conn, "recent")
    assert recent[0] == "가나은행" and set(recent) == {"다라카드", "가나은행", "나다생명"}
    assert mineadd.project_names(conn, "name") == ["가나은행", "나다생명", "다라카드"]
    assert mineadd.project_names(conn) == recent          # 공장값 recent
    assert a and c


def test_route_wired(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, _loc, _body = c.post(mineadd.PATH, {"text": "길로 담기", "fmt": "json"}, token="bad")
        assert code == 403
        code, _loc, body = c.post(mineadd.PATH, {"text": "길로 담기", "fmt": "json"}, token="tok")
        assert code == 200 and json.loads(body)["ok"] is True
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM issue WHERE title='길로 담기'").fetchone()["n"] == 1
    finally:
        conn.close()


# ------------------------------------------------------------------ 매주(판 3 작업 4)

def test_add_week_creates_repeat(conn):
    code, got = _post(text="~매주월목 주간 보고")
    assert code == 200 and got["ok"] is True
    row = tracker.get(conn, got["iid"])
    assert row["title"] == "주간 보고" and row["due"] == "2026-12-10"
    assert tracker.repeat_get(conn, got["iid"])["days"] == "월목"
    assert got["said"] == "「지금 할 것」에 담았다. 매주 월·목" and got["sec"] == "now"
    code, u = _undo(got["undo"])
    assert code == 200 and tracker.get(conn, got["iid"]) is None
    assert tracker.repeat_get(conn, got["iid"]) is None


def test_add_week_lead_places_section(conn):
    """매주 하는 일은 문턱이 `mine.week_lead` 다 — 이레 안 기한이어도 문턱 밖이면 「14일 안 기한」(판단 8)."""
    code, got = _post(text="~매주월 주간 보고")                     # 12/14(월) — 닷새 뒤
    assert tracker.get(conn, got["iid"])["due"] == "2026-12-14"
    assert got["sec"] == "soon" and got["said"] == "「14일 안 기한」에 담았다. 매주 월"
    code, plain = _post(text="~12/14 그냥 보고")
    assert plain["sec"] == "now"


def test_add_week_seen_value(conn):
    code, got = _post(text="~매주목 주간 보고", seen="1", title="주간 보고", due="2026-12-10", rec="목")
    assert code == 200 and got["reread"] is False
    assert tracker.repeat_get(conn, got["iid"])["days"] == "목"
    code, got = _post(text="~매주목 다른 보고", seen="1", title="다른 보고", due="2026-12-14", rec="월")
    assert code == 200 and got["reread"] is True                    # 본 값이 이긴다
    assert tracker.repeat_get(conn, got["iid"])["days"] == "월"


def test_add_week_team_skips_repeat(conn, monkeypatch):
    _mk_project(conn, "gana", "가나은행")
    monkeypatch.setattr(mineadd, "_is_team", lambda conn, pids: True)
    code, got = _post(text="#가나은행 ~매주목 주간 보고")
    assert code == 200 and got["undo"] is None
    assert tracker.repeat_get(conn, got["iid"]) is None
    assert tracker.get(conn, got["iid"])["due"] == "2026-12-10"
    assert got["said"] == ("「지금 할 것」에 담았다. 팀 이슈라 매주는 걸지 않았다"
                           ". 팀 이슈라 되돌리기가 없다 — 정보에서 닫는다")


def test_add_week_repeat_failure_still_answers(conn, monkeypatch):
    """반복 줄 쓰기는 이슈 커밋 뒤라 터져도 「담지 못했다」가 아니다 — 되돌리기만 안 내놓고 매주 말도 안 붙인다(F10)."""
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "repeat_put", boom)
    code, got = _post(text="~매주목 주간 보고")
    assert code == 200 and got["ok"] is True and got["undo"] is None
    assert got["said"] == "「지금 할 것」에 담았다"


@pytest.mark.parametrize("kw", [{"rec": "목월", "due": "2026-12-10"}, {"rec": "목", "due": ""}, {"rec": "x", "due": "2026-12-10"}])
def test_seen_rec_checked(conn, kw):
    form = {"text": "~매주목 보고", "seen": "1", "title": "보고"}
    form.update(kw)
    code, got = _post(**form)
    assert code == 400 and got["ok"] is False
    assert _issues(conn) == 0
