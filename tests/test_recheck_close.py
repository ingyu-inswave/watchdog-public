"""다시 챙길 날(이슈 #20147) — 닫기·닫기 취소·합치기·팀으로 올리기.

모든 닫기는 `tracker.update(state="done")` 을 지나고, 그 닫는 전이가 세 칸(`archived_until`·`wait_since`·`wait_note`)을 함께
비운다. 닫힌 이슈에 날짜가 남으면 「최근 끝남」에서 숨는다. 그냥 보관(`wait_since` 가 빈 행)의 날짜는 지금처럼 남긴다.
닫기 취소와 합치기 풀기는 셋을 되살리고, 팀으로 올리기는 셋을 새 번호로 옮긴다(서버로는 안 간다).
"""
import datetime
import json

import pytest

import auth
import issues
import migrate
import team_fixture
import teamapply
import teamschema
import tracker
from helpers import new_issue

PAST, SINCE, NOTE = "2026-12-01", "2026-10-20", "제품 담당 확인"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    auth.clear()
    monkeypatch.setattr(issues, "_emit_unblocked", lambda rows, iid: None)
    yield
    auth.clear()
    tracker.clear_src()


def _force(conn, iid, until=PAST, since=SINCE, note=NOTE):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()


def _three(conn, iid):
    r = tracker.get(conn, iid)
    return (r["archived_until"], r["wait_since"], r["wait_note"])


def _js(iid, **kw):
    code, body, loc = issues.handle_state(iid, {k: [v] for k, v in {"fmt": "json", **kw}.items() if v != ""})
    assert loc == ""
    return code, json.loads(body)


def _close_state_form(conn, iid):
    assert _js(iid, state="done", end="완료", was="open")[0] == 200


def _close_api(conn, iid):
    code, out = issues.handle_close_api(iid, "끝", no_report="시험", end="완료")
    assert code == 200, out


def _close_merge(conn, iid):
    other = new_issue(conn, "함께 합칠 이슈")
    new_id, err = tracker.merge_register(conn, [iid, other], "합친 이슈", "")
    assert err is None and new_id


def _close_seal(conn, iid):
    target = new_issue(conn, "올린 자리")
    migrate.seal_one(conn, iid, target, f"/issues/{target}")


TEAM = 150


def _team(conn):
    """합류한 콘솔의 팀 이슈 하나 — 서버에서 받은 꼴."""
    team_fixture.joined(conn)
    return team_fixture.team_issue(conn, TEAM, title="팀 이슈", assignee="alice", size="S", state="open")


def _pull(conn, iid, **kw):
    """팀 서버에서 받은 이슈 행을 넣는다(`teamapply.apply_issue_row`) — 동료가 닫거나 다시 연 것."""
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[], seen=None)
    with teamschema.applying(conn, "t"):
        teamapply.apply_issue_row(conn, dict(tracker.get(conn, iid), **kw), ctx=ctx)


def _close_team_pull(conn, iid):
    _pull(conn, iid, state="done", end_kind="완료")


@pytest.mark.parametrize("close", [_close_state_form, _close_api, _close_merge, _close_seal, _close_team_pull],
                         ids=["state_form", "close_api", "merge", "seal", "team_pull"])
def test_every_close_path_clears_the_three(conn, close):
    iid = _team(conn) if close is _close_team_pull else new_issue(conn, "기다리는 이슈")
    _force(conn, iid)
    close(conn, iid)
    assert tracker.get(conn, iid)["state"] == "done"
    assert _three(conn, iid) == (None, "", "")


def test_team_pull_reopen_brings_nothing_back_and_plain_archive_survives(conn):
    """받은 닫기 뒤 받은 다시 열기는 아무것도 되살리지 않는다. 그냥 보관 날짜는 받은 닫기에도 남고, 닫힌 채 다시 받은 행도 손대지 않는다."""
    iid = _team(conn)
    _force(conn, iid)
    _close_team_pull(conn, iid)
    _pull(conn, iid, state="open", end_kind="")
    assert tracker.get(conn, iid)["state"] == "open" and _three(conn, iid) == (None, "", "")

    _force(conn, iid, since="", note="")                            # 그냥 보관
    _close_team_pull(conn, iid)
    assert _three(conn, iid) == (PAST, "", "")
    _force(conn, iid)                                               # 이미 닫힌 행 — 다시 받아도 전이가 아니다
    _pull(conn, iid, state="done", title="제목만 바뀜")
    assert _three(conn, iid) == (PAST, SINCE, NOTE)


def test_plain_archive_close_keeps_its_date(conn):
    iid = new_issue(conn, "그냥 보관")
    future = (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=5)).isoformat()
    assert tracker.archive(conn, iid, future)
    tracker.update(conn, iid, state="done")
    assert _three(conn, iid) == (future, "", "")


def test_close_answer_carries_the_three_or_blanks(conn):
    a, b = new_issue(conn, "걸림"), new_issue(conn, "안 걸림")
    _force(conn, a)
    ua = _js(a, state="done", end="완료", was="open")[1]["undo"]
    ub = _js(b, state="done", end="완료", was="open")[1]["undo"]
    assert (ua["rc_until"], ua["rc_since"], ua["rc_note"]) == (PAST, SINCE, NOTE)
    assert (ub["rc_until"], ub["rc_since"], ub["rc_note"]) == ("", "", "")


def test_undo_close_restores_date_since_and_note(conn):
    iid = new_issue(conn, "기다리는 이슈")
    _force(conn, iid)
    undo = _js(iid, state="done", end="완료", was="open")[1]["undo"]
    assert undo["rc_until"] == PAST
    code, got = _js(iid, **undo)
    assert code == 200 and got["ok"] is True
    assert tracker.get(conn, iid)["state"] == "open"
    assert _three(conn, iid) == (PAST, SINCE, NOTE)
    texts = [x["text"] for x in tracker.logs(conn, iid)]
    assert texts[0] == issues.UNDO_LOG == "[닫기 취소] 화면에서 되돌림"
    assert "다시 챙길 날 되돌림" not in texts


@pytest.mark.parametrize("bad", ["내일", "20261201", "2026-02-30"])
def test_undo_refuses_a_bad_recheck_date(conn, bad):
    iid = new_issue(conn, "기다리는 이슈")
    _force(conn, iid)
    undo = _js(iid, state="done", end="완료", was="open")[1]["undo"]
    code, got = _js(iid, **{**undo, "rc_until": bad})
    assert code == 400 and got["ok"] is False
    assert tracker.get(conn, iid)["state"] == "done" and _three(conn, iid) == (None, "", "")


def test_merge_rollback_restores_recheck(conn):
    a, b = new_issue(conn, "원본 하나"), new_issue(conn, "원본 둘")
    _force(conn, a)
    new_id, err = tracker.merge_register(conn, [a, b], "합친 이슈", "")
    assert err is None
    assert _three(conn, a) == (None, "", "")
    srcs = {s["issue_id"]: s for s in tracker.merge_of(conn, new_id)["srcs"]}
    assert srcs[a]["recheck"] == (PAST, SINCE, NOTE) and srcs[b]["recheck"] == ("", "", "")
    restored, why = tracker.merge_rollback(conn, new_id)
    assert why is None and set(restored) == {a, b}
    assert _three(conn, a) == (PAST, SINCE, NOTE)
    assert _three(conn, b) == (None, "", "")
    assert not any(x["text"] == "다시 챙길 날 되돌림" for x in tracker.logs(conn, a))


def test_merge_rollback_keeps_a_plain_archive_as_before(conn):
    """그냥 보관은 닫혀도 날짜가 남는다 — 합치기 표에 박제하지 않고 지금처럼 그 칸이 그대로 산다."""
    a, b = new_issue(conn, "그냥 보관"), new_issue(conn, "원본 둘")
    _force(conn, a, since="", note="")
    new_id, _ = tracker.merge_register(conn, [a, b], "합친 이슈", "")
    assert {s["issue_id"]: s["recheck"] for s in tracker.merge_of(conn, new_id)["srcs"]}[a] == ("", "", "")
    tracker.merge_rollback(conn, new_id)
    assert _three(conn, a)[1:] == ("", "")


def test_reopen_does_not_bring_the_date_back(conn):
    iid = new_issue(conn, "기다리는 이슈")
    _force(conn, iid)
    tracker.update(conn, iid, state="done")
    tracker.update(conn, iid, state="open")
    assert _three(conn, iid) == (None, "", "")


# ── 팀으로 올리기 ─────────────────────────────────────────────────────

@pytest.fixture
def srv(tmp_path):
    from team_server import ServerProc
    s = ServerProc(tmp_path)
    yield s
    s.close()


def test_promote_moves_the_three_to_the_new_number(tmp_path, monkeypatch, srv):
    import teampromote
    from test_teampromote import _console, _piled
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        _force(conn, iid)
        new_id = teampromote.promote(conn, iid)
        assert _three(conn, new_id) == (PAST, SINCE, NOTE)
        assert _three(conn, iid) == (None, "", "")                      # 옛 번호는 봉하는 닫기가 비운다
        fields = ",".join(r["fields"] or "" for r in conn.execute("SELECT fields FROM sync_outbox"))
        assert "wait_since" not in fields and "wait_note" not in fields and "archived_until" not in fields
        db = srv.db()
        try:
            data = " ".join(r[0] for r in db.execute("SELECT data FROM team_change"))
        finally:
            db.close()
        assert NOTE not in data and "wait_since" not in data
    finally:
        conn.close()
