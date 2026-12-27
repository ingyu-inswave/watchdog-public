"""다시 챙길 날 넣기·지우기·되돌리기(이슈 #20147 작업 5, `recheckact`).

거절은 아무것도 안 쓴다. 날짜는 오늘에서 센다(절대 날짜 금지). 가는 구획은 세션 목록을 모은 콘솔로 잰다."""
import datetime
import sqlite3

import pytest

import auth
import recheckact
import sessionlist
import team_fixture
import tracker

NOTE = "제품 담당 확인"


def _day(delta):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=delta)).isoformat()


def _now():
    return datetime.datetime.combine(datetime.date.fromisoformat(tracker.today_str()), datetime.time(11, 40))


@pytest.fixture(autouse=True)
def snap(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), None))
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    auth.clear()
    tracker.set_src("web", "POST /issues/1/recheck", "")
    yield
    auth.clear()
    tracker.clear_src()


def _issue(conn, *, state="open", tags="", owner="", title="고객사 나 — 새 버전 전달"):
    iid = tracker.create(conn, title, size="S", tags=tags, owner=owner)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _force(conn, iid, until, since="", note=""):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()


def _three(conn, iid):
    r = tracker.get(conn, iid)
    return (r["archived_until"] or "", r["wait_since"], r["wait_note"])


def _texts(conn, iid):
    """오래된 것부터."""
    return [x["text"] for x in reversed(tracker.logs(conn, iid))]


def _tags(conn, iid):
    return set(filter(None, (tracker.get(conn, iid)["tags"] or "").split(",")))


def _put(conn, iid, *, was=None, **kw):
    row = tracker.get(conn, iid)
    return recheckact.put(conn, iid, was=recheckact.was_of(row) if was is None else was, now=_now(), **kw)


def _clear(conn, iid):
    return recheckact.clear(conn, iid, was=recheckact.was_of(tracker.get(conn, iid)), now=_now())


def _wd(at):
    return f"{at[5:]}({'월화수목금토일'[datetime.date.fromisoformat(at).weekday()]})"


def test_put_new_then_note_only_then_nothing(conn):
    iid = _issue(conn)
    code, said, extra = _put(conn, iid, at=_day(7), note=NOTE)
    assert (code, said) == (200, f"{_wd(_day(7))}에 다시 챙긴다 · 보관함에 있다")
    assert extra == {"head": f"#{iid} 고객사 나 — 새 버전 전달",
                     "undo": {"act": "undo", "until": "", "since": "", "note": "", "cur": f"{_day(7)}|{_day(0)}"}}
    assert _three(conn, iid) == (_day(7), _day(0), NOTE)
    assert _texts(conn, iid)[-1] == f"다시 챙길 날 {_day(7)}" and not any(NOTE in t for t in _texts(conn, iid))
    n = len(_texts(conn, iid))
    code, said, extra = _put(conn, iid, at="keep", note="다른 글")
    assert (code, said) == (200, "적은 것을 바꿨다") and extra["undo"]["note"] == NOTE and _three(conn, iid)[2] == "다른 글"
    assert len(_texts(conn, iid)) == n                     # 글만 고치면 기록이 안 남는다(규칙 카)
    assert _put(conn, iid, at="keep", note="다른 글")[:2] == (400, "바꾼 것이 없다")
    assert _put(conn, iid, at=_day(7), note="다른 글")[:2] == (400, "바꾼 것이 없다")


def test_put_refuses_today_and_stale_was(conn):
    iid = _issue(conn)
    before = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    assert _put(conn, iid, at=_day(0))[:2] == (400, "내일부터 고를 수 있다")
    assert _put(conn, iid, at="pick", day=_day(-1))[:2] == (400, "내일부터 고를 수 있다")
    assert _put(conn, iid, at="keep")[:2] == (400, "내일부터 고를 수 있다")       # 걸린 날짜가 없다
    assert _put(conn, iid, at=_day(3), was=f"{_day(5)}|")[0] == 409
    assert _put(conn, iid, at=_day(3), since=_day(1))[0] == 400                 # 첫날이 앞날
    assert tuple(conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()) == tuple(before)


def test_past_recheck_keeps_its_day_for_note_or_since(conn):
    """지난 다시 챙길 날은 그대로 두고 글·첫날만 고칠 수 있다. 날짜를 옮기면 내일부터다."""
    iid = _issue(conn)
    _force(conn, iid, _day(-8), _day(-50), NOTE)
    assert _put(conn, iid, at="keep", note=NOTE, since=_day(-40))[:2] == (200, "적은 것을 바꿨다")
    assert _three(conn, iid) == (_day(-8), _day(-40), NOTE)
    assert _put(conn, iid, at="pick", day=_day(0))[:2] == (400, "내일부터 고를 수 있다")
    code, said, extra = _put(conn, iid, at=_day(14), note=NOTE)
    assert code == 200 and extra["undo"] == {"act": "undo", "until": _day(-8), "since": _day(-40), "note": NOTE, "cur": f"{_day(14)}|{_day(-40)}"}
    assert _three(conn, iid) == (_day(14), _day(-40), NOTE)                    # 다시 잡아도 첫날은 그대로(판단 6)


def test_convert_plain_archive_keeps_its_date(conn):
    iid = _issue(conn)
    assert tracker.archive(conn, iid, _day(6))
    code, said, extra = _put(conn, iid, at="keep", note=NOTE)
    assert code == 200 and said == f"{_wd(_day(6))}에 다시 챙긴다 · 보관함에 있다"
    assert _three(conn, iid) == (_day(6), _day(0), NOTE) and _texts(conn, iid)[-1] == f"다시 챙길 날 {_day(6)}"
    assert extra["undo"] == {"act": "undo", "until": _day(6), "since": "", "note": "", "cur": f"{_day(6)}|{_day(0)}"}
    assert recheckact.undo(conn, iid, extra["undo"], now=_now()) == (200, "되돌렸다")
    assert _three(conn, iid) == (_day(6), "", "")                              # 그냥 보관으로 돌아간다


def test_returned_plain_archive_cannot_keep(conn):
    iid = _issue(conn)
    _force(conn, iid, _day(-2))
    assert _put(conn, iid, at="keep")[:2] == (400, "내일부터 고를 수 있다")


def test_clear_goes_back_to_its_section(conn):
    """앞날 예약이 산 이슈 — 「예약」으로 가고 표식은 안 단다. 아무것도 없는 이슈는 「대기」로 간다."""
    resv, plain = _issue(conn), _issue(conn)
    tracker.resv_set(conn, resv, _day(5), "")
    for iid in (resv, plain):
        _force(conn, iid, _day(-1), _day(-10), NOTE)
    code, said, extra = _clear(conn, resv)
    assert (code, said) == (200, "날짜를 지웠다 · 「예약」에 있다") and tracker.NO_LAUNCH_TAG not in _tags(conn, resv)
    assert extra["undo"] == {"act": "undo", "until": _day(-1), "since": _day(-10), "note": NOTE, "cur": "|"}
    assert _three(conn, resv) == ("", "", "") and _texts(conn, resv)[-1] == "다시 챙길 날 지움"
    assert _clear(conn, plain)[:2] == (200, "날짜를 지웠다 · 「대기」에 있다")
    assert recheckact.clear_note(conn, tracker.get(conn, plain), _now()) == "기다리는 것과 첫날도 지운다. 「대기」로 간다"


def _past_resv(conn):
    iid = _issue(conn)
    conn.execute("UPDATE issue SET resv_at=? WHERE id=?", (_day(-2), iid))
    conn.commit()
    return iid


def _event_came(conn):
    iid, pre = _issue(conn, tags="wait:merge"), _issue(conn)
    tracker.add_dep(conn, iid, pre)
    tracker.update(conn, pre, state="done")
    old = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN done_at IS NULL THEN NULL ELSE ? END", (old, old))
    conn.commit()
    return iid


def _decision_answered(conn):
    return _issue(conn, tags=tracker.WAIT_DECISION_TAG)


def _owner_claude(conn):
    return _issue(conn, owner="claude")


@pytest.mark.parametrize("make", [_past_resv, _event_came, _decision_answered, _owner_claude],
                         ids=["past_resv", "event_came", "decision_answered", "owner_claude"])
def test_clear_marks_manual_first(conn, make, monkeypatch):
    iid = make(conn)
    _force(conn, iid, _day(-1), _day(-10), NOTE)
    assert recheckact.needs_manual(conn, dict(tracker.get(conn, iid), archived_until=None, wait_since=""), _now())
    assert recheckact.clear_note(conn, tracker.get(conn, iid), _now()) == "기다리는 것과 첫날도 지운다. 「내 차례」로 가고 직접 띄울 때까지 안 뜬다"
    before = (_three(conn, iid), _tags(conn, iid))

    def boom(*a, **k):                                     # 날짜 지우기가 실패하면 먼저 단 표식도 남지 않는다(한 트랜잭션)
        raise sqlite3.OperationalError("시험")
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "recheck_clear", boom)
        with pytest.raises(sqlite3.OperationalError):
            _clear(conn, iid)
        assert (_three(conn, iid), _tags(conn, iid)) == before
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), None))
    order = []
    real_tag, real_clear = tracker.add_issue_tag, tracker.recheck_clear
    monkeypatch.setattr(tracker, "add_issue_tag", lambda *a, **k: order.append("tag") or real_tag(*a, **k))
    monkeypatch.setattr(tracker, "recheck_clear", lambda *a, **k: order.append("clear") or real_clear(*a, **k))
    code, said, extra = _clear(conn, iid)
    assert (code, said) == (200, "날짜를 지웠다 · 「내 차례」에 있다") and order == ["tag", "clear"]
    assert tracker.NO_LAUNCH_TAG in _tags(conn, iid) and extra["undo"]["tag"] == "1"


def test_clear_keeps_an_existing_mark_on_undo(conn):
    iid = _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    _force(conn, iid, _day(3), _day(-1), NOTE)
    code, _said, extra = _clear(conn, iid)
    assert code == 200 and "tag" not in extra["undo"]
    assert recheckact.undo(conn, iid, extra["undo"], now=_now())[0] == 200
    assert tracker.NO_LAUNCH_TAG in _tags(conn, iid)


def test_undo_restores_three_and_lifts_the_mark(conn):
    iid = _owner_claude(conn)
    _force(conn, iid, _day(-8), _day(-50), NOTE)
    _code, _said, extra = _clear(conn, iid)
    assert tracker.NO_LAUNCH_TAG in _tags(conn, iid)
    assert recheckact.undo(conn, iid, extra["undo"], now=_now()) == (200, "되돌렸다")
    assert _three(conn, iid) == (_day(-8), _day(-50), NOTE) and tracker.NO_LAUNCH_TAG not in _tags(conn, iid)
    assert _texts(conn, iid)[-2:] == ["다시 챙길 날 지움", "다시 챙길 날 되돌림"]       # 기록은 안 지우고 한 줄을 더한다
    assert recheckact.undo(conn, iid, extra["undo"], now=_now())[0] == 409          # cur 가 어긋난다
    assert _three(conn, iid) == (_day(-8), _day(-50), NOTE)
    # 처음 넣기를 되돌리면 아무것도 없는 이슈로 돌아간다
    other = _issue(conn)
    _c, _s, ex = _put(conn, other, at=_day(7), note=NOTE)
    assert recheckact.undo(conn, other, ex["undo"], now=_now())[0] == 200 and _three(conn, other) == ("", "", "")
    assert recheckact.undo(conn, other, dict(ex["undo"], until="내일", cur="|"), now=_now())[0] == 400


def test_done_issue_is_refused(conn):
    iid = _issue(conn, state="done")
    assert _put(conn, iid, at=_day(7))[:2] == (409, "닫힌 이슈다")
    assert recheckact.clear(conn, iid, was="|", now=_now())[:2] == (409, "닫힌 이슈다")


def test_put_on_someone_elses_team_issue(conn):
    """담당이 남인 팀 이슈에도 넣는다(규칙 아) — 담당 칸은 안 바뀐다."""
    team_fixture.joined(conn)
    iid = team_fixture.team_issue(conn, 301, assignee="bob", size="S", state="open")
    assert _put(conn, iid, at=_day(7), note=NOTE)[0] == 200
    assert tracker.get(conn, iid)["assignee"] == "bob" and _three(conn, iid) == (_day(7), _day(0), NOTE)


def test_left_console_refuses_team_issue_plainly(conn):
    """팀을 떠난 콘솔의 팀 사본은 읽기 전용이다 — 넣기·지우기·되돌리기가 DB 오류(`ro_issue_log_insert`) 대신 읽기 전용 글로
    거절하고 아무것도 안 쓴다. 개인 이슈는 그대로 받는다."""
    import teamschema
    import teamsync
    team_fixture.joined(conn)
    iid = team_fixture.team_issue(conn, 301, assignee="alice", size="S", state="open")
    _force(conn, iid, _day(-3), _day(-20), NOTE)
    assert teamsync.leave(conn)[0] == 0
    logs = len(tracker.logs(conn, iid))
    assert _put(conn, iid, at=_day(7), note=NOTE)[:2] == (409, teamschema.READONLY_MSG)
    assert _clear(conn, iid)[:2] == (409, teamschema.READONLY_MSG)
    undo = {"act": "undo", "until": _day(9), "since": _day(-1), "note": "", "cur": recheckact.was_of(tracker.get(conn, iid))}
    assert recheckact.undo(conn, iid, undo, now=_now()) == (409, teamschema.READONLY_MSG)
    assert not conn.in_transaction
    assert _three(conn, iid) == (_day(-3), _day(-20), NOTE) and len(tracker.logs(conn, iid)) == logs
    assert recheckact.read_only(conn, iid) == teamschema.READONLY_MSG
    mine = _issue(conn)
    assert recheckact.read_only(conn, mine) == "" and _put(conn, mine, at=_day(7))[0] == 200

