"""사람에게 남은 할 일(이슈 #1478) — 리포트 「당신이 할 일」을 데이터로 담고, `/todos` 화면·낮 묶음 줄·알림 카드로 낸다."""
import html as _html
import json
import urllib.parse

import pytest

import console
import issue_report
import issues
import tick
import todos
import tracker
from helpers import LiveConsole


def _report(nexts=None, verdict="판정 한 문장"):
    meta = ""
    if verdict:
        meta += '<meta name="dr-verdict" content="%s">' % _html.escape(verdict, quote=True)
    if nexts is not None:
        meta += '<meta name="dr-next" content="%s">' % _html.escape(
            json.dumps([list(p) for p in nexts], ensure_ascii=False), quote=True)
    return ('<!doctype html><html><head><meta name="generator" content="diff-report">'
            + meta + '</head><body>본문</body></html>').encode("utf-8")


def _issue(conn, title="이슈", scope=None):
    body = issues.apply_scope("", scope) if scope else ""
    return tracker.create(conn, title, body=body, size="M")


# ── 메타 읽기 ────────────────────────────────────────────────────────────

def test_extract_next_reads_pairs_and_unescapes():
    data = _report([["초안", '"메일" 보내기 & <확인>'], ["", "143 반영"]])
    assert issue_report.extract_next(data) == [("초안", '"메일" 보내기 & <확인>'), ("", "143 반영")]


@pytest.mark.parametrize("data", [
    b"", None, b"# plain text",
    _report(None),
    b'<meta name="dr-next" content="not json">',
    b'<meta name="dr-next" content="{&quot;a&quot;: 1}">',
    b'<meta name="dr-next" content="[1, [2], [&quot;a&quot;]]">',
])
def test_extract_next_never_raises_on_absence_or_garbage(data):
    assert issue_report.extract_next(data) == []


def test_extract_next_drops_empty_values():
    assert issue_report.extract_next(_report([["빈 것", "  "], ["남는 것", "한다"]])) == [("남는 것", "한다")]


# ── 저장 ─────────────────────────────────────────────────────────────────

def test_save_inserts_todos_for_new_report(conn):
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "리포트", _report([["초안", "보내기"], ["반영", "143 에 올리기"]]))
    rows = tracker.open_todos(conn)
    assert [(r["issue_id"], r["report_id"], r["label"], r["text"]) for r in rows] == [
        (iid, rid, "초안", "보내기"), (iid, rid, "반영", "143 에 올리기")]
    assert rows[0]["report_verdict"] == "판정 한 문장" and rows[0]["issue_title"] == "이슈"


def test_old_style_report_inserts_none(conn):
    """이 판 이전 리포트에는 meta 가 없다 — 아무것도 안 넣는다(소급 파싱 안 함)."""
    iid = _issue(conn)
    issue_report.save(conn, iid, "옛 리포트", _report(None))
    issue_report.save(conn, iid, "손글씨", b"<html>hi</html>")
    assert tracker.open_todos(conn) == [] and tracker.open_todo_count(conn) == 0


def test_todos_survive_issue_close_delete_and_report_delete(conn):
    iid = _issue(conn)
    rid = issue_report.save(conn, iid, "리포트", _report([["", "남는 일"]]))
    tracker.update(conn, iid, state="done")
    assert [r["issue_state"] for r in tracker.open_todos(conn)] == ["done"]
    issue_report.delete(conn, iid, rid)
    assert [r["report_title"] for r in tracker.open_todos(conn)] == [None]
    tracker.delete(conn, iid)
    rows = tracker.open_todos(conn)
    assert [(r["text"], r["issue_title"]) for r in rows] == [("남는 일", None)]


def _nothing_left(conn, iid):
    return tracker.reports_for(conn, iid) == [] and tracker.open_todo_count(conn) == 0 \
        and conn.execute("SELECT COUNT(*) FROM human_todo").fetchone()[0] == 0


def test_bundle_rollback_drops_report_and_todos(conn, monkeypatch):
    """묶음 쓰기가 깨져 업로드가 되돌려지면 리포트도 할 일도 안 남는다 — 다시 올리면 같은 줄이 두 번 남는다."""
    iid = _issue(conn)

    def boom(*a, **kw):
        raise OSError("disk")
    monkeypatch.setattr(issue_report, "_write_bundle", boom)
    with pytest.raises(OSError):
        issue_report.save_with_bundle(conn, iid, "리포트", _report([["", "한 번"]]), {"a.txt": b"x"})
    assert _nothing_left(conn, iid)


def test_file_write_failure_leaves_no_report_and_no_todos(conn, monkeypatch, tmp_path):
    iid = _issue(conn)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(issue_report, "_dir", lambda i: str(blocker / str(i)))
    with pytest.raises(OSError):
        issue_report.save(conn, iid, "리포트", _report([["", "한 번"]]))
    assert _nothing_left(conn, iid)


def test_todo_insert_failure_leaves_no_report(conn, monkeypatch):
    """할 일 넣기가 깨지면 리포트 행도 되돌린다(한 트랜잭션) — 500 뒤 세션이 다시 올려 리포트가 두 장이 되지 않게."""
    import sqlite3
    iid = _issue(conn)

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "_insert_todos", boom)
    with pytest.raises(sqlite3.OperationalError):
        issue_report.save(conn, iid, "리포트", _report([["", "한 번"]]))
    assert _nothing_left(conn, iid)
    monkeypatch.undo()
    rid = issue_report.save(conn, iid, "다시", _report([["", "한 번"]]))
    assert [r["id"] for r in tracker.reports_for(conn, iid)] == [rid] and tracker.open_todo_count(conn) == 1


def test_repeated_open_line_is_not_duplicated(conn):
    """다시 올린 리포트·다음 회차 리포트가 같은 줄을 되풀이해도 열린 할 일은 하나다(같은 이슈 안에서만)."""
    iid = _issue(conn)
    other = _issue(conn, "다른 이슈")
    issue_report.save(conn, iid, "1", _report([["초안", "보내기"], ["", "143 반영"]]))
    issue_report.save(conn, iid, "2", _report([["초안", "보내기"], ["", "143 반영"], ["", "새 줄"]]))
    issue_report.save(conn, other, "3", _report([["초안", "보내기"]]))
    rows = tracker.open_todos(conn)
    assert [(r["issue_id"], r["text"]) for r in rows] == [
        (iid, "보내기"), (iid, "143 반영"), (iid, "새 줄"), (other, "보내기")]


def test_done_line_reappearing_becomes_new_open_todo(conn):
    """끝낸 줄이 뒤 리포트에 또 나오면 새 할 일이다 — 뒤 리포트가 아직 할 일이라고 말한다."""
    iid = _issue(conn)
    issue_report.save(conn, iid, "1", _report([["", "143 반영"]]))
    tracker.todo_done(conn, tracker.open_todos(conn)[0]["id"])
    rid2 = issue_report.save(conn, iid, "2", _report([["", "143 반영"]]))
    assert [(r["report_id"], r["text"]) for r in tracker.open_todos(conn)] == [(rid2, "143 반영")]
    assert len(tracker.done_todos(conn)) == 1


def test_todo_on_idea_issue_keeps_its_title(conn):
    """조각(kind='idea') 이슈의 할 일도 이슈 제목으로 그린다 — 뷰로 붙이면 「지워진 이슈」로 보였다."""
    iid = tracker.create(conn, "조각 이슈", kind="idea")
    tracker.add_todos(conn, iid, 1, [("", "할 일")])
    assert tracker.open_todos(conn)[0]["issue_title"] == "조각 이슈"
    page = todos.render_page("tok")
    assert "조각 이슈" in page and "지워진 이슈" not in page


def test_todo_done_is_idempotent_and_count_older_than(conn):
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("a", "하나"), ("b", "둘"), ("c", "")])
    ids = [r["id"] for r in tracker.open_todos(conn)]
    assert len(ids) == 2
    conn.execute("UPDATE human_todo SET created='2026-01-01T00:00:00' WHERE id=?", (ids[0],))
    conn.commit()
    assert tracker.open_todo_count(conn) == 2
    assert tracker.open_todo_count(conn, older_than="2026-06-01T00:00:00") == 1
    assert tracker.todo_done(conn, ids[0], user_id=None) is True
    first = tracker.done_todos(conn)[0]["done_at"]
    assert tracker.todo_done(conn, ids[0]) is False
    assert tracker.done_todos(conn)[0]["done_at"] == first
    assert [r["id"] for r in tracker.open_todos(conn)] == [ids[1]]


# ── 화면 ─────────────────────────────────────────────────────────────────

def test_page_empty_state():
    """할 일이 없으면 리포트 할 일 묶음은 머리 「0」만 서고, 갈래 띠의 0건 덩어리에 든다(이슈 #2145 판단 15)."""
    page = todos.render_page("tok")
    assert 'id="td-todo"' in page and 'class="td-row"' not in page
    assert "0건 리포트 할 일" in page


def test_page_card_has_three_lines_links_and_escapes(conn):
    iid = _issue(conn, "<b>제목</b>", scope="- **본문 <i>A</i>** 를 고친다\n- 화면은 밖")
    rid = issue_report.save(conn, iid, "리포트", _report([["초안", "<script>x</script> 보내기"]],
                                                       verdict="판정 <em>끝</em>"))
    page = todos.render_page("tok")
    assert "<script>x</script>" not in page and "&lt;script&gt;x&lt;/script&gt; 보내기" in page
    assert "<i>A</i>" not in page and "본문 &lt;i&gt;A&lt;/i&gt; 를 고친다" in page
    assert "판정 &lt;em&gt;끝&lt;/em&gt;" in page
    assert "<b>초안</b> &lt;script&gt;" in page and ">주소 없음</span>" in page and 'class="td-np"' not in page
    assert f'/issues/{iid}/report/{rid}"' in page and f'/issues/{iid}?back=/todos"' in page
    assert 'action="/todos/done"' in page and "했다" in page
    more = page[page.index('class="rp-info"'):]                   # 판의 덧줄(이슈 #2308 — 옛 펼침)
    more = more[:more.index("</dl>")]
    assert [m for m in ("합격선", "판정", "이슈") if f"<dt>{m}</dt>" in more] == ["합격선", "판정", "이슈"]


def test_page_scope_falls_back_to_title_and_verdict_to_report_title(conn):
    iid = _issue(conn, "제목만 있는 이슈")
    issue_report.save(conn, iid, "리포트 제목", _report([["", "할 일"]], verdict=""))
    page = todos.render_page("tok")
    assert "제목만 있는 이슈" in page and "리포트 제목" in page


def test_page_shows_age_and_done_section(conn):
    iid = _issue(conn)
    issue_report.save(conn, iid, "리포트", _report([["", "오래된 일"], ["", "끝낸 일"]]))
    rows = tracker.open_todos(conn)
    conn.execute("UPDATE human_todo SET created='2020-01-01T00:00:00' WHERE id=?", (rows[0]["id"],))
    conn.commit()
    tracker.todo_done(conn, rows[1]["id"])
    page = todos.render_page("tok")
    assert "일째" in page
    assert "끝낸 할 일" in page and "<details" in page
    open_part = page[:page.index('id="td-done"')]
    assert "오래된 일" in open_part and "끝낸 일" not in open_part


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def test_done_post_hides_item_and_bad_token_is_403(live):
    c = tracker.connect()
    try:
        iid = _issue(c)
        issue_report.save(c, iid, "리포트", _report([["", "누를 일"]]))
        tid = tracker.open_todos(c)[0]["id"]
    finally:
        c.close()
    code, _loc, _b = live.post("/todos/done", {"id": str(tid)}, token="nope")
    assert code == 403
    status, page = live.get("/todos")
    assert status == 200 and "누를 일" in page
    code, loc, _b = live.post("/todos/done", {"id": str(tid)}, token="tok")
    assert code == 302 and loc.endswith("/todos")
    status, page = live.get("/todos")
    done_at = page.index('id="td-done"')
    assert "누를 일" not in page[:done_at] and "누를 일" in page[done_at:]


# ── 알림 카드 ────────────────────────────────────────────────────────────

def test_card_lines_from_scope_and_latest_report(conn):
    iid = _issue(conn, scope="합격선: 할 일을 데이터로 담는다\n- 소급은 밖")
    issue_report.save(conn, iid, "옛", _report([["", "옛 할 일"]], verdict="옛 판정"))
    issue_report.save(conn, iid, "새", _report([["초안", "보내기"], ["", "판정"]], verdict="새 판정"))
    assert todos.card_lines(conn, iid) == ("합격선: 할 일을 데이터로 담는다\n판정: 새 판정\n"
                                           "할 일: 초안: 보내기 외 1건")


def test_card_lines_says_none_when_report_has_no_todos_and_skips_missing(conn):
    iid = _issue(conn)
    assert todos.card_lines(conn, iid) == ""
    issue_report.save(conn, iid, "리포트 제목", _report(None, verdict=""))
    # 판정이 비면 화면 카드처럼 리포트 제목을 쓴다
    assert todos.card_lines(conn, iid) == "판정: 리포트 제목\n할 일: 없음"
    assert todos.card_lines(conn, 99999) == ""


def test_card_lines_fail_open(conn, monkeypatch):
    iid = _issue(conn)

    def boom(*a, **kw):
        raise RuntimeError("db")
    monkeypatch.setattr(tracker, "reports_for", boom)
    assert todos.card_lines(conn, iid) == ""
    assert todos.with_card(conn, iid, "원래 본문") == "원래 본문"


def test_session_end_body_has_card_first(conn, tmp_path):
    iid = _issue(conn, scope="세션 종료 카드")
    issue_report.save(conn, iid, "리포트", _report([["", "143 반영"]], verdict="끝났다"))
    path = str(tmp_path / "agents.json")
    emitted = []
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: emitted.append(kw))
    tick.check_agents(lambda: [{"id": "zzz", "state": "running"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": iid, "title": "t"}] if ids else [],
                      emit_fn=lambda **kw: emitted.append(kw))
    end = [e for e in emitted if e["kind"] == "session_end"][0]
    assert end["body"] == "합격선: 세션 종료 카드\n판정: 끝났다\n할 일: 143 반영\naaa 이슈를 닫지 않고 끝났다"


def test_session_end_body_falls_back_when_card_fails(conn, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("db")
    monkeypatch.setattr(tracker, "connect", boom)
    assert tick._with_card(7, "aaa 이슈를 닫지 않고 끝났다") == "aaa 이슈를 닫지 않고 끝났다"


def test_report_done_api_body_has_card(live):
    c = tracker.connect()
    try:
        iid = _issue(c, scope="완료 카드")
        issue_report.save(c, iid, "리포트", _report([["", "초안 보내기"]], verdict="됐다"))
    finally:
        c.close()

    def post(form):
        body = urllib.parse.urlencode(form).encode("utf-8")
        status, _h, _t = live.request("POST", "/api/notify", {
            "Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": "tok"}, body)
        return status
    assert post({"title": f"#{iid} 완료", "kind": "done", "body": "링크"}) == 200
    assert post({"title": f"#{iid} 완료 2", "kind": "done"}) == 200
    assert post({"title": f"#{iid} 확인", "kind": "ask", "body": "그대로"}) == 200
    c = tracker.connect()
    try:
        bodies = [r["body"] for r in c.execute("SELECT body FROM notification ORDER BY id")]
    finally:
        c.close()
    card = "합격선: 완료 카드\n판정: 됐다\n할 일: 초안 보내기"
    assert bodies == [card + "\n링크", card, "그대로"]


# ── 낮 묶음 줄 ───────────────────────────────────────────────────────────

def _held(conn, n, at):
    for i in range(n):
        conn.execute("INSERT INTO notification(at,kind,title,gate) VALUES(?,?,?,?)",
                     (at, "merge", f"merge {i}", "notice"))
    conn.commit()


def test_digest_prepends_todo_line(conn):
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("", "하나"), ("", "둘")])
    conn.execute("UPDATE human_todo SET created='2026-10-19T09:00:00' WHERE text='하나'")
    conn.execute("UPDATE human_todo SET created='2026-10-21T09:00:00' WHERE text='둘'")
    conn.commit()
    _held(conn, 2, "2026-10-21T11:00:00")
    emits = []
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=lambda **kw: emits.append(kw))
    assert len(emits) == 1
    assert emits[0]["title"] == "통지 2건" and emits[0]["url"].endswith("/notifications")
    assert emits[0]["body"] == "리포트 할 일 2건(하루 넘은 1)\n머지 2"


def test_digest_emits_for_todos_alone(conn):
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("", "하나")])
    conn.execute("UPDATE human_todo SET created='2026-10-21T09:00:00'")
    conn.commit()
    emits = []
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=lambda **kw: emits.append(kw))
    assert [(e["title"], e["body"]) for e in emits] == [("리포트 할 일 1건", "리포트 할 일 1건")]
    assert emits[0]["url"].endswith("/todos") and emits[0]["kind"] == "notice_digest"
    # 같은 칸에 다시 들어와도 한 번뿐이다
    tick.check_notice_digest(conn, now="2026-10-21T12:05:00", emit_fn=lambda **kw: emits.append(kw))
    assert len(emits) == 1


def test_digest_unchanged_without_todos(conn):
    _held(conn, 1, "2026-10-21T11:00:00")
    emits = []
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=lambda **kw: emits.append(kw))
    assert emits[0]["body"] == "머지 1"


def test_todos_only_digest_fires_once_a_day_at_first_slot(conn):
    """할 일만 남았으면 그날 첫 칸(점심)에만 낸다. 쌓인 알림이 있는 뒤 칸 묶음에는 줄이 붙는다."""
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("", "하나")])
    conn.execute("UPDATE human_todo SET created='2026-10-21T09:00:00'")
    conn.commit()
    emits = []
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=lambda **kw: emits.append(kw))
    tick.check_notice_digest(conn, now="2026-10-21T18:00:00", emit_fn=lambda **kw: emits.append(kw))
    assert [e["title"] for e in emits] == ["리포트 할 일 1건"]
    assert tracker.setting_get(conn, "notify.digest_last") == "2026-10-21T18:00"
    assert tracker.setting_get(conn, "notify.digest_since") == "2026-10-21T18:00:00"
    tick.check_notice_digest(conn, now="2026-10-22T12:00:00", emit_fn=lambda **kw: emits.append(kw))
    _held(conn, 1, "2026-10-22T13:00:00")
    tick.check_notice_digest(conn, now="2026-10-22T18:00:00", emit_fn=lambda **kw: emits.append(kw))
    assert [(e["title"], e["body"]) for e in emits[1:]] == [
        ("리포트 할 일 1건", "리포트 할 일 1건(하루 넘은 1)"),
        ("통지 1건", "리포트 할 일 1건(하루 넘은 1)\n머지 1")]


def test_todos_only_digest_catch_up_past_first_slot_still_once(conn):
    """감시기가 늦게 떠 첫 칸을 건너뛰고 뒤 칸에서 따라잡아도 그날 한 번은 낸다."""
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("", "하나")])
    emits = []
    tick.check_notice_digest(conn, now="2026-10-21T19:10:00", emit_fn=lambda **kw: emits.append(kw))
    tick.check_notice_digest(conn, now="2026-10-21T19:15:00", emit_fn=lambda **kw: emits.append(kw))
    assert [e["title"] for e in emits] == ["리포트 할 일 1건"]


# ── 되살리기·여러 건·JSON 응답·돌아올 자리(이슈 #2145 Task 1) ──────────────

def _two_todos(conn):
    iid = _issue(conn)
    tracker.add_todos(conn, iid, 1, [("a", "하나"), ("b", "둘")])
    return [r["id"] for r in tracker.open_todos(conn)]


def test_todo_undone_restores(conn):
    ids = _two_todos(conn)
    assert tracker.todo_done(conn, ids[0], user_id=None) is True
    assert [r["id"] for r in tracker.open_todos(conn)] == [ids[1]]
    assert tracker.todo_undone(conn, ids[0]) is True
    assert [r["id"] for r in tracker.open_todos(conn)] == ids
    row = conn.execute("SELECT done_at, done_by FROM human_todo WHERE id=?", (ids[0],)).fetchone()
    assert row[0] is None and row[1] is None


def test_undone_idempotent_and_unknown(conn):
    ids = _two_todos(conn)
    assert tracker.todo_undone(conn, ids[0]) is False        # 안 끝낸 행
    assert tracker.todo_undone(conn, 987654) is False        # 없는 id
    code, body, loc = todos.handle_undone({"id": ["abc"]})   # 숫자가 아님
    assert (code, loc) == (200, "/todos")
    code, body, loc = todos.handle_undone({"id": ["987654"]})
    assert (code, loc) == (200, "/todos")
    assert [r["id"] for r in tracker.open_todos(conn)] == ids and tracker.done_todos(conn) == []


def test_handle_undone_restores_and_json(conn):
    ids = _two_todos(conn)
    tracker.todo_done(conn, ids[0])
    assert todos.handle_undone({"id": [str(ids[0])]}) == (200, "", "/todos")
    assert [r["id"] for r in tracker.open_todos(conn)] == ids
    tracker.todo_done(conn, ids[0])
    code, body, loc = todos.handle_undone({"id": [str(ids[0])], "fmt": ["json"]})
    assert (code, json.loads(body), loc) == (200, {"ok": True}, None)
    assert [r["id"] for r in tracker.open_todos(conn)] == ids


def test_handle_done_json(conn):
    ids = _two_todos(conn)
    code, body, loc = todos.handle_done({"id": [str(ids[0])], "fmt": ["json"]})
    assert (code, loc) == (200, None)
    assert json.loads(body) == {"ok": True}
    assert [r["id"] for r in tracker.open_todos(conn)] == [ids[1]]
    assert todos.handle_done({"id": [str(ids[1])]}) == (200, "", "/todos")      # fmt 없으면 옛 꼴


def test_handle_done_many_ids(conn):
    ids = _two_todos(conn)
    todos.handle_done({"id": [str(ids[0]), "x1", " ", str(ids[1])]})
    assert tracker.open_todos(conn) == [] and len(tracker.done_todos(conn)) == 2


def test_back_loc_todos():
    import flow
    assert flow.TODOS_BACK == "todos"
    assert flow.back_loc({"back": ["todos"]}) == "/todos"
    assert flow.back_loc({"back": ["todos"]}, toast=False) == "/todos"


def test_todos_paths_team_404(live, monkeypatch):
    import config
    assert "/todos/next" in todos.PATHS and "/todos/undone" in todos.PATHS
    assert todos.owns("/todos/next") and todos.owns("/todos/undone")
    c = tracker.connect()
    try:
        iid = _issue(c)
        issue_report.save(c, iid, "리포트", _report([["", "누를 일"]]))
        tid = tracker.open_todos(c)[0]["id"]
        tracker.todo_done(c, tid)
    finally:
        c.close()
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert live.post("/todos/undone", {"id": str(tid)}, token="tok")[0] == 404
    assert live.get_raw("/todos/next")[0] == 404
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    try:
        assert c.execute("SELECT done_at FROM human_todo").fetchone()[0] is not None
    finally:
        c.close()


def test_undone_post_restores_json_and_bad_token_is_403(live):
    c = tracker.connect()
    try:
        iid = _issue(c)
        issue_report.save(c, iid, "리포트", _report([["", "누를 일"]]))
        tid = tracker.open_todos(c)[0]["id"]
        tracker.todo_done(c, tid)
    finally:
        c.close()
    assert live.post("/todos/undone", {"id": str(tid)}, token="nope")[0] == 403
    assert "누를 일" not in live.get("/todos")[1].split('id="td-done"')[0]
    code, loc, _b = live.post("/todos/undone", {"id": str(tid)}, token="tok")
    assert code == 302 and loc.endswith("/todos")
    assert "누를 일" in live.get("/todos")[1]
    live.post("/todos/done", {"id": str(tid), "fmt": "json"}, token="tok")        # JSON 응답 길
    code, loc, body = live.post("/todos/undone", {"id": str(tid), "fmt": "json"}, token="tok")
    assert code == 200 and json.loads(body) == {"ok": True}
    assert "누를 일" in live.get("/todos")[1].split('id="td-done"')[0]


# ── 팀 모드 — 「내 할 일」은 개인 허브 기능 ───────────────────────────────

def test_team_mode_hides_todos_from_menus_and_keys(monkeypatch):
    import config
    import hotkeys
    import ui
    assert any(p == "/todos" for p, _l, _g in hotkeys.screens())
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert config.is_team()
    assert all(p != "/todos" for p, _l, _i in ui.drawer_items("/inbox", "인박스"))
    assert "/todos" not in hotkeys.factory()
    assert all(p != "/todos" for p, _l, _g in hotkeys.screens())
    assert 'href="/todos"' not in ui.subnav("/notifications")


def test_team_mode_closes_todos_routes(live, monkeypatch):
    import config
    c = tracker.connect()
    try:
        iid = _issue(c)
        issue_report.save(c, iid, "리포트", _report([["", "누를 일"]]))
        tid = tracker.open_todos(c)[0]["id"]
    finally:
        c.close()
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert live.get_raw("/todos")[0] == 404
    assert live.post("/todos/done", {"id": str(tid)}, token="tok")[0] == 404
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert tracker.connect().execute("SELECT done_at FROM human_todo").fetchone()[0] is None


def test_team_mode_save_inserts_no_todos(conn, monkeypatch):
    import config
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    iid = _issue(conn)
    issue_report.save(conn, iid, "리포트", _report([["", "할 일"]], verdict="판정"))
    assert tracker.open_todo_count(conn) == 0
    assert todos.card_lines(conn, iid) == "판정: 판정"
