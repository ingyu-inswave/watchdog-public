"""다시 챙길 날 창(이슈 #20147 작업 5, `recheck_view`) — 창의 글이 그 조건에서만 나오는지, 고른 것과 잠김, 조각과 화면 한 장, 보내기 답.

쓰기 규칙은 `test_recheckact.py`, 창의 움직임은 `test_recheck_js.py` 가 잰다. 글은 decisions.md 4.2 그대로다."""
import datetime
import html
import json
import re

import pytest

import auth
import issues
import recheck_view
import sessionlist
import tracker
import ui

NOTE = "제품 담당 확인"
WHY = "그날 「내 차례」에 선다. 세션은 뜨지 않는다. 그때까지는 보관함에 있어, 회신이 먼저 오면 보관함이나 검색에서 연다."


def _day(delta):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=delta)).isoformat()


def _wd(at):
    return f"{at[5:]}({'월화수목금토일'[datetime.date.fromisoformat(at).weekday()]})"


def _now():
    return datetime.datetime.combine(datetime.date.fromisoformat(tracker.today_str()), datetime.time(11, 40))


@pytest.fixture(autouse=True)
def snap(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), None))
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    monkeypatch.setattr(issues, "_registry_once", lambda: ([], ""))
    auth.clear()
    tracker.set_src("web", "t", "")
    yield
    auth.clear()
    tracker.clear_src()


def _issue(conn, title="고객사 나 — 새 버전 전달", **kw):
    return tracker.create(conn, title, size="S", **kw)


def _force(conn, iid, until, since="", note=""):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()


def _win(conn, iid, **kw):
    return recheck_view.window(conn, tracker.get(conn, iid), token="T", now=_now(), **kw)


def _opts(h):
    """[(값, 골랐나, 이름, 오른쪽 글)]."""
    return [(v, bool(on), n, html.unescape(d)) for v, on, n, d in re.findall(
        r'name="at" value="([^"]+)"( checked)?><span><span class="n">([^<]+)</span> <span class="d"[^>]*>([^<]*)</span>', h)]


def _lab(h):
    m = re.search(r'<button type="submit" class="btn sm" data-rc-go( disabled)?>.*?<span data-rc-lab>([^<]*)</span>', h, re.S)
    return html.unescape(m.group(2)), not m.group(1)


def _forms(h):
    return {m.group(1): m.group(0) for m in re.finditer(r'<form class="rsv-f"[^>]*data-rc-do="(\w+)".*?</form>', h, re.S)}


def _hidden(form):
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form))


def test_no_date_window(conn):
    other = _issue(conn, "다른 이슈")
    _force(conn, other, _day(14), _day(-3), "x")
    iid = _issue(conn)
    h = _win(conn, iid)
    assert '<div class="rsv-in" data-rs="%d">' % iid in h and '<p class="rsv-k">다시 챙길 날</p>' in h
    assert f'<span class="num">#{iid}</span> 고객사 나 — 새 버전 전달' in h and ">닫기</a>" in h and "data-rs-x" in h
    assert _opts(h) == [(_day(1), False, "내일", _wd(_day(1))), (_day(7), True, "한 주 뒤", _wd(_day(7))),
                        (_day(14), False, "두 주 뒤", f"그날 챙길 것 1건 · {_wd(_day(14))}"), (_day(28), False, "4주 뒤", _wd(_day(28))),
                        ("pick", False, "날짜 고르기", "")]
    assert f'name="day" aria-label="다시 챙길 날" value="{_day(1)}" min="{_day(1)}"' in h
    assert "기다리는 것(비워도 된다)" in h and 'maxlength="60"' in h
    assert "목록 행에 보인다. 「제품 담당 확인」, 「2주 동안 연락 없으면 끝」처럼 짧게." in h
    assert "기다린 날은 오늘부터 센다" in h and "첫날 고치기" in h and f'name="since" value="{_day(0)}" max="{_day(0)}"' in h
    assert WHY in h and "경고" not in h
    assert _lab(h) == (f"{_wd(_day(7))}에 다시 챙긴다", True)
    forms = _forms(h)
    assert list(forms) == ["set"] and "날짜 지우기" not in h                      # 걸린 날짜가 없으면 지우는 줄이 없다
    assert _hidden(forms["set"]) == {"token": "T", "act": "set", "was": "|", "back": ""}
    assert f'action="/issues/{iid}/recheck"' in forms["set"] and 'data-was-at=""' in forms["set"] and "data-on" not in forms["set"]
    assert json.loads(html.unescape(re.search(r'data-busy="([^"]*)"', forms["set"]).group(1))) == {_day(14): 1}


def test_future_plain_archive_keeps_its_date_selected(conn):
    iid = _issue(conn)
    assert tracker.archive(conn, iid, _day(6))
    h = _win(conn, iid)
    assert _opts(h)[0] == ("keep", True, "지금 날짜 그대로", _wd(_day(6)))
    assert [o[1] for o in _opts(h)[1:]] == [False] * 5
    assert _lab(h) == (f"{_wd(_day(6))}에 다시 챙긴다", True) and "날짜 지우기" not in h
    assert f'data-was-at="{_day(6)}"' in h and _hidden(_forms(h)["set"])["was"] == f"{_day(6)}|"


def test_returned_plain_archive_has_no_keep(conn):
    iid = _issue(conn)
    _force(conn, iid, _day(-2))
    assert "지금 날짜 그대로" not in _win(conn, iid)


def test_past_recheck_window(conn):
    iid = _issue(conn)
    _force(conn, iid, _day(-8), _day(-50), NOTE)
    h = _win(conn, iid)
    assert _opts(h)[0] == ("keep", False, "지금 날짜 그대로", f"{_wd(_day(-8))} · 8일 지남") and _opts(h)[2][1]   # 한 주 뒤
    assert f'value="{NOTE}"' in h and f"기다린 지 50일 · {_wd(_day(-50))}부터" in h
    assert _lab(h) == (f"{_wd(_day(7))}에 다시 챙긴다", True)
    clear = _forms(h)["clear"]
    assert "날짜 지우기" in clear and "기다리는 것과 첫날도 지운다. 「대기」로 간다" in clear and "event_busy" in clear
    assert _hidden(clear) == {"token": "T", "act": "clear", "was": f"{_day(-8)}|{_day(-50)}", "back": ""}
    assert f'data-was-note="{NOTE}"' in h and f'data-was-since="{_day(-50)}"' in h and 'data-on="1"' in h
    _force(conn, iid, _day(0), _day(-50), NOTE)
    assert _opts(_win(conn, iid))[0][3] == f"{_wd(_day(0))} · 오늘"


def test_future_recheck_is_locked_until_something_moves(conn):
    iid = _issue(conn)
    _force(conn, iid, _day(5), _day(-3), NOTE)
    h = _win(conn, iid)
    assert _opts(h)[0] == ("keep", True, "지금 날짜 그대로", _wd(_day(5)))
    assert _lab(h) == ("바꾼 것이 없다", False)


def test_manual_clear_line(conn):
    iid = _issue(conn, owner="claude")
    _force(conn, iid, _day(3), _day(-1))
    assert "기다리는 것과 첫날도 지운다. 「내 차례」로 가고 직접 띄울 때까지 안 뜬다" in _forms(_win(conn, iid))["clear"]


def test_warnings_only_when_they_apply(conn):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, _day(4), "")
    h = _win(conn, iid, live=True)
    assert "세션이 일하는 중이다. 목록에서는 그날까지 빠지고 세션은 그대로 돈다" in h and f"{_day(4)[5:]} 예약은 챙길 때까지 안 뜬다" in h
    assert h.count('class="warnrow"') == 2 and "warning" in h
    assert "warnrow" not in _win(conn, _issue(conn))


def test_closed_issue(conn):
    iid = _issue(conn)
    tracker.update(conn, iid, state="done")
    h = _win(conn, iid)
    assert '<p class="rsv-no">닫힌 이슈다</p>' in h and "<form" not in h


def test_fragment_and_page(conn):
    iid = _issue(conn)
    code, frag = recheck_view.render("T", iid, "/issues", frag=True)
    assert code == 200 and frag.startswith(f'<div class="rsv-in" data-rs="{iid}">') and 'href="/issues"' in frag
    code, page = recheck_view.render("T", iid, "", frag=False)
    assert code == 200 and '<div class="card rsv-pg">' in page and ui.RESV_JS in page and ui.RECHECK_JS in page
    assert page.index(ui.RESV_JS) < page.index(ui.RECHECK_JS)
    assert recheck_view.render("T", 99999, "", frag=True)[0] == 404
    assert recheck_view.href(iid) == f"/issues/{iid}/recheck" and recheck_view.href(iid, "/issues") == f"/issues/{iid}/recheck?back=/issues"


def _post(iid, **kw):
    return recheck_view.handle_post(iid, {k: [v] for k, v in kw.items()})


def test_handle_post_json_and_prg(conn):
    iid = _issue(conn)
    code, body, loc = _post(iid, act="set", at=_day(7), note=NOTE, was="|", fmt="json")
    got = json.loads(body)
    assert (code, loc, got["ok"], got["said"], got["head"]) == (200, "", True, f"{_wd(_day(7))}에 다시 챙긴다 · 보관함에 있다",
                                                                f"#{iid} 고객사 나 — 새 버전 전달")
    assert got["undo"]["act"] == "undo"
    code, body, _loc = _post(iid, act="set", at="keep", note=NOTE, was=f"{_day(7)}|{_day(0)}", fmt="json")
    assert code == 400 and json.loads(body) == {"ok": False, "said": "바꾼 것이 없다"}
    code, body, _loc = _post(iid, act="set", at=_day(3), was="|", fmt="json")
    assert code == 409 and not json.loads(body)["ok"]
    undo = got["undo"]
    code, body, _loc = _post(iid, fmt="json", **undo)
    assert code == 200 and json.loads(body)["said"] == "되돌렸다"
    assert tracker.get(conn, iid)["wait_since"] == ""
    assert _post(iid, act="set", at=_day(7), was="|", back="/issues") == (200, "", "/issues")
    assert _post(iid, act="clear", was=f"{_day(7)}|{_day(0)}") == (200, "", f"/issues/{iid}")
    code, page, loc = _post(iid, act="clear", was="|")
    assert code == 409 and loc == "" and "다시 챙길 날을 바꾸지 않았다" in page
    assert _post(iid, act="뭐", fmt="json")[0] == 400


def test_left_console_window_and_post_say_read_only(conn):
    """떠난 콘솔의 팀 이슈 — 창은 폼 대신 읽기 전용 한 줄을 내고, 보내기는 DB 오류 화면이 아니라 그 글로 거절한다."""
    import team_fixture
    import teamschema
    import teamsync
    team_fixture.joined(conn)
    iid = team_fixture.team_issue(conn, 301, assignee="alice", size="S", state="open")
    assert teamsync.leave(conn)[0] == 0
    h = _win(conn, iid)
    assert teamschema.READONLY_MSG in html.unescape(h)
    assert "<form" not in h
    code, body, loc = _post(iid, act="set", at=_day(7), note=NOTE, was="|", fmt="json")
    assert (code, loc) == (409, "") and json.loads(body) == {"ok": False, "said": teamschema.READONLY_MSG}
    code, page, loc = _post(iid, act="set", at=_day(7), was="|")
    assert code == 409 and loc == "" and "다시 챙길 날을 바꾸지 않았다" in page


def test_console_routes_the_window():
    """GET 화면·조각과 POST 동작 표가 모두 이 창으로 간다 — 경로 허용 목록에서 빠지면 조각이 404 다."""
    import console
    assert console.parse_issue_path("/issues/12/recheck") == (12, "recheck")
    assert console.ISSUE_FORM_ACTIONS["recheck"] == "handle_recheck" and callable(issues.handle_recheck)
