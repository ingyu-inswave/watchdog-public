"""#20134 판 C Task 14 — 판단 50 대조에서 2.2 절 표 밖으로 찾은 자리가 닫힌 처음 이슈를 「끝남」·「완료」로 말하지 않는다.

찾은 자리: 만든 순 목록의 상태 칸(`made_view.state_of`), 요건 카드의 달린 이슈 알약과 요건 평문(`requirement.card_data`·`digest`),
프로젝트 상세의 이슈 카드(`projects._issues_card`). 경우 둘 — 닫혔는데 일이 안 끝난 처음 이슈(「닫힘 · 일 아직」)와 일이 끝난 처음 이슈·
혼자 닫힌 이슈(지금 낱말 그대로)."""
import datetime
import re

import pytest

import made_view as mv
import projects
import req_card
import requirement
import tracker
import workspan

PENDING = workspan.PILL_CLOSED_PENDING
TODAY = datetime.date.today().isoformat()


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title, *, age=300, came_from=None):
    iid = tracker.create(conn, title, size="S")
    conn.execute("UPDATE issue SET created=?, updated=?, from_id=? WHERE id=?", (_ts(age), _ts(age), came_from, iid))
    conn.commit()
    return iid


def _launch(conn, iid, age):
    tracker.add_session(conn, iid, "t", bg_id=f"s{iid:07d}-{age}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_ts(age), iid))
    conn.commit()


def _close(conn, iid, age):
    stamp = _ts(age)
    conn.execute("UPDATE issue SET state='done', done_at=?, updated=? WHERE id=?", (stamp, stamp, iid))
    conn.commit()


@pytest.fixture
def works(conn):
    """pend — 처음 이슈 닫힘 + 막는 것 열림(일 아직). ended — 둘 다 닫힘(일 끝남). lone — 혼자 닫힌 이슈."""
    c = {}
    c["pend"] = _issue(conn, "감사표밖 일아직 처음", age=200)
    c["pend_b"] = _issue(conn, "감사표밖 일아직 이어", age=190, came_from=c["pend"])
    _launch(conn, c["pend"], 199)
    _launch(conn, c["pend_b"], 180)
    _close(conn, c["pend"], 150)
    c["ended"] = _issue(conn, "감사표밖 일끝남 처음", age=120)
    c["ended_b"] = _issue(conn, "감사표밖 일끝남 이어", age=110, came_from=c["ended"])
    _launch(conn, c["ended"], 119)
    _launch(conn, c["ended_b"], 100)
    _close(conn, c["ended"], 90)
    _close(conn, c["ended_b"], 20)
    c["lone"] = _issue(conn, "감사표밖 혼자", age=60)
    _close(conn, c["lone"], 30)
    return c


# ── 만든 순 목록 ─────────────────────────────────────────────────────────────

def _made_row(conn, iid):
    got = mv.fetch(mv.params({"q": ["감사표밖"]}), today=TODAY)
    return next(r for r in got["rows"] if r["id"] == iid)


def test_made_row_of_closed_first_with_pending_work_says_pending_not_done(conn, works):
    r = _made_row(conn, works["pend"])
    assert mv.state_of(r) == (PENDING, "schedule", "mv-mut")
    html = mv.row_html(r, TODAY)
    assert f">{PENDING}</span>" in html and ">끝남</span>" not in html


def test_made_row_keeps_done_word_for_ended_work_member_and_lone_issue(conn, works):
    for key in ("ended", "ended_b", "lone"):
        assert mv.state_of(_made_row(conn, works[key]))[0] == "끝남", key


def test_made_row_pending_word_survives_the_processed_order_tail(conn, works):
    r = _made_row(conn, works["pend"])
    assert PENDING in mv.tail(r, TODAY)


# ── 요건 카드·평문 ───────────────────────────────────────────────────────────

@pytest.fixture
def req(conn, works):
    rid = tracker.create(conn, "감사표밖 요건", size="S")
    requirement.promote(conn, rid, requester="고객", recipient="나")
    for k in ("pend", "ended", "lone"):
        requirement.attach(conn, works[k], rid)
    return rid


def test_requirement_card_pill_and_digest_do_not_call_pending_first_done(conn, works, req):
    data = requirement.card_data(conn, req)
    words = {k["id"]: k["word"] for k in data["issues"]}
    assert words[works["pend"]] == PENDING
    assert words[works["ended"]] == "완료" and words[works["lone"]] == "완료"
    pill = req_card._pill(next(k for k in data["issues"] if k["id"] == works["pend"]))
    assert PENDING in pill and "ok" not in re.search(r'class="([^"]*)"', pill).group(1)
    text = requirement.digest(conn, req)
    assert f"#{works['pend']} 감사표밖 일아직 처음 [{PENDING}]" in text
    assert f"#{works['ended']} 감사표밖 일끝남 처음 [완료]" in text


def test_requirement_open_count_still_follows_the_saved_state(conn, works, req):
    """낱말만 바꾼다 — 저장된 상태(`status`)와 열린 수 셈은 그대로다."""
    data = requirement.card_data(conn, req)
    assert next(k for k in data["issues"] if k["id"] == works["pend"])["status"] == "done"
    assert data["open_count"] == 0


# ── 프로젝트 상세 ────────────────────────────────────────────────────────────

def test_project_detail_issue_card_pill_of_pending_first(conn, works):
    pid = tracker.project_create(conn, "audpj", "감사 프로젝트")
    for k in ("pend", "ended", "lone"):
        tracker.set_issue_projects(conn, works[k], [pid])
    conn.close()
    html = projects.render_project_detail("tok", "audpj")
    row = lambda iid: re.search(rf'#{iid} [^<]*<span class="pill[^"]*">([^<]*)</span>', html).group(1)  # noqa: E731
    assert row(works["pend"]) == PENDING
    assert row(works["ended"]) == "완료" and row(works["lone"]) == "완료"


# ── 목록을 짓는 쪽은 일 색인을 한 번만 읽는다(행마다 `pending_word` 를 부르지 않는다) ───────────────────────────────

@pytest.fixture
def counted(monkeypatch):
    calls = {"index": 0}
    real = workspan.index

    def index(conn):
        calls["index"] += 1
        return real(conn)

    def no_per_row(*a, **k):
        raise AssertionError("목록 짓는 길이 행마다 pending_word 를 불렀다")

    monkeypatch.setattr(workspan, "index", index)
    monkeypatch.setattr(workspan, "pending_word", no_per_row)
    return calls


def test_requirement_lists_read_the_work_index_once(conn, works, req, counted):
    data = requirement.card_data(conn, req)
    assert counted["index"] == 1
    assert next(k for k in data["issues"] if k["id"] == works["pend"])["word"] == PENDING
    text = requirement.digest(conn, req)
    assert counted["index"] == 2 and f"[{PENDING}]" in text


def test_requirement_lists_skip_the_index_without_closed_issues(conn, counted):
    rid = tracker.create(conn, "감사표밖 열린 요건", size="S")
    requirement.promote(conn, rid, requester="고객", recipient="나")
    kid = tracker.create(conn, "감사표밖 열린 것", size="S")
    requirement.attach(conn, kid, rid)
    requirement.card_data(conn, rid)
    requirement.digest(conn, rid)
    assert counted["index"] == 0


def test_project_detail_reads_the_work_index_once(conn, works, counted):
    pid = tracker.project_create(conn, "audpj2", "감사 프로젝트2")
    for k in ("pend", "ended", "lone"):
        tracker.set_issue_projects(conn, works[k], [pid])
    conn.close()
    html = projects.render_project_detail("tok", "audpj2")
    assert counted["index"] == 1 and PENDING in html


# ── 만든 순 오른쪽 판(peek) ─────────────────────────────────────────────────────────────────────────────────────────

def test_peek_panel_of_closed_first_with_pending_work_says_pending(conn, works):
    conn.close()
    status, html = mv.render_peek(works["pend"], today=TODAY)
    head = html.split('class="pk-b"')[0]
    assert status == 200 and PENDING in head and "끝남" not in head


def test_peek_panel_keeps_done_word_for_ended_work_and_lone_issue(conn, works):
    conn.close()
    for key in ("ended", "ended_b", "lone"):
        status, html = mv.render_peek(works[key], today=TODAY)
        head = html.split('class="pk-b"')[0]
        assert status == 200 and PENDING not in head and "끝남" in head, key


# ── 일 층이 터지면 화면은 살고 stderr 에 한 줄 남는다(머지 전 리뷰 Minor) ──────────────────────────────────────────

def _boom(*a, **k):
    raise RuntimeError("일 층 깨짐")


def test_pending_word_logs_and_falls_back(conn, works, monkeypatch, capsys):
    assert workspan.pending_word(conn, works["pend"]) == PENDING
    monkeypatch.setattr(workspan, "_walk", _boom)
    assert workspan.pending_word(conn, works["pend"]) is None
    err = capsys.readouterr().err
    assert f"[workspan] pending_word #{works['pend']}" in err and "일 층 깨짐" in err


def test_list_views_log_once_and_still_draw_without_the_work(conn, works, monkeypatch, capsys):
    """만든 순·상태별·이름 색인·검색 미리보기 — 일 색인이 터져도 그리고, 어디서 터졌는지 한 줄씩 남는다."""
    import issues
    import namesrc
    import searchpreview
    monkeypatch.setattr(workspan, "index", _boom)
    monkeypatch.setattr(workspan, "work_of", _boom)
    assert "data-pane=\"made\"" in mv.render_rows({"q": ["감사표밖"]})[1]
    assert issues.render_issues_page("T", q="감사표밖")
    assert {it.key for it in namesrc.issue_items(conn)} >= {f"i:{works['pend']}"}
    assert searchpreview._issue_meta(conn, tracker.get(conn, works["pend"])) == "완료"
    err = capsys.readouterr().err
    for where in ("made_view.fetch", "issues.render_issues_page", "namesrc.issue_items", f"searchpreview #{works['pend']}"):
        assert f"[workspan] {where}" in err, where
