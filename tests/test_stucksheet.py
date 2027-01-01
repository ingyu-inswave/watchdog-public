"""막힌 이슈 한 장의 판정(이슈 #20795, 설계 `specs/2026-12-30-stuck-20795-design.md` 3절) — 무엇이 「내가 풀 것」이고 무엇이
「저절로 풀릴 것」인가, 까닭 문장, 단추. 이슈와 예약, 선행, 머지 요청은 시험 DB 의 진짜 행이고 세션 목록만 대역이다."""
import datetime as dt
import itertools
import json
import random
import re

import pytest

import batch
import flow
import issues
import merge_queue
import merge_worker
import next_view as nv
import pan_ledger
import preflight
import resvtime
import sessguard
import sessionlist as sl
import stucksheet
import tracker
import team_fixture
from helpers import new_issue
from test_reserve import _body, _issue as _ledger, _wait, _woke

TODAY = dt.date.today()
NOW = dt.datetime.combine(TODAY, dt.time(7, 30))


def _day(n):
    return (TODAY + dt.timedelta(days=n)).isoformat()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """산 세션이 없고, 세션 목록은 빈 채로 다 모였고, 저장소는 세션을 띄울 수 있다. 주소를 두드리면 진다."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    monkeypatch.setattr(preflight.socket, "create_connection", lambda *a, **k: pytest.fail("네트워크를 두드렸다"))
    monkeypatch.setattr(preflight.subprocess, "run", lambda *a, **k: pytest.fail("ssh 를 불렀다"))
    nv._UNREACH.clear()
    _sessions(monkeypatch)


def _sessions(monkeypatch, *rows, note=""):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([dict(r) for r in rows], [], 0), note))


def _live(conn, monkeypatch, iid, group="work", kind="working", status="busy"):
    """이 이슈에 붙은 산 세션 — 목록 행과 등록부 행이 함께 선다."""
    bg, sid = "b0000001", "b0000001-1111-4222-8333-444444444444"
    tracker.add_session(conn, iid, "t", bg_id=bg, claude_sid=sid)
    _sessions(monkeypatch, {"iid": iid, "bg": bg, "sid": sid, "group": group, "kind": kind, "live": True, "title": "t", "wait_min": 3})
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows, **k: [{"bg": bg, "sid": sid, "status": status, "pc": ""}] if i == iid else [])


def _book(conn, iid, n, hm="09:30"):
    assert tracker.resv_set(conn, iid, resvtime.stamp(_day(n), hm), "")
    return iid


def _fail(conn, iid, at="01:26:20"):
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (f"{_day(0)}T{at}", rid))
    conn.commit()
    return rid


def _dep(conn, iid, *deps):
    for d in deps:
        assert tracker.add_dep(conn, iid, d) is None


def _late(conn, *iids, days=3, busy=()):
    return stucksheet.late(conn, [tracker.get(conn, i) for i in iids], today=_day(0), days=days, busy=set(busy))


def _pair(conn, gap=14):
    """오늘 09:30 예약인 이슈와, 그보다 `gap` 일 늦게 도는 앞 이슈."""
    a, b = _book(conn, new_issue(conn, "뒤 이슈"), 0), _book(conn, new_issue(conn, "앞 이슈"), gap, "08:00")
    _dep(conn, a, b)
    return a, b


def _sheet(conn):
    return stucksheet.sheet(conn, now=NOW)


# ── 못 뜨는 예약 ─────────────────────────────────────────────────────────────

def test_late_reservation_is_mine(conn):
    a, b = _pair(conn)
    assert _late(conn, a, b) == {a: (b, _day(14), b)}
    s = _sheet(conn)
    (x,) = s.me
    assert (x.iid, x.title, x.short, x.behind, x.ctx) == (a, "뒤 이슈", "예약해도 안 뜬다", (), None)
    assert (x.act.kind, x.act.label, x.act.hint, x.act.dep) == ("undep", "앞 이슈 빼기", "누르면 예약대로 09:30 에 뜬다", b)
    assert x.why == (f"오늘 09:30 예약이지만 그때 안 뜬다. 앞 이슈 {stucksheet._refs([b], '가')} 닫혀야 하는데, "
                     f"그 이슈는 {_day(14)[5:]} 에야 돈다.")
    assert s.auto == ()
    tracker.add_session(conn, b, "t", bg_id="b0000009")
    assert _sheet(conn).me[0].why.endswith("에야 다시 돈다.")
    assert tracker.remove_dep(conn, a, b) is not False and _sheet(conn).me == ()         # 단추가 하는 일을 하면 줄이 없어진다
    assert stucksheet.launchgate.block(conn, tracker.get(conn, a), by="date") is None          # 그리고 정말 예약대로 뜬다


def test_an_issue_without_a_reservation_counts_from_today(conn):
    a, b = new_issue(conn, "예약 없음"), _book(conn, new_issue(conn, "앞"), 14)
    _dep(conn, a, b)
    (x,) = _sheet(conn).me
    assert x.why.startswith("앞 이슈 #") and "예약이지만" not in x.why
    assert x.short == "앞 이슈가 늦어 안 뜬다" and x.act.hint == "누르면 띄울 차례가 된다"


@pytest.mark.parametrize("gap,hit", [(3, False), (4, True)])
def test_late_border(conn, gap, hit):
    a, b = _pair(conn, gap)
    assert bool(_late(conn, a, b)) == hit
    assert _late(conn, a, b, days=0) == {}
    assert bool(_sheet(conn).me) == hit
    tracker.setting_set(conn, "stuck.late_days", "0")
    assert _sheet(conn).me == ()


def test_a_missed_reservation_counts_from_today(conn):
    """지난 예약의 날짜부터 세면 내일 풀릴 것까지 막혔다고 한다."""
    a, b = _book(conn, new_issue(conn, "지난 예약"), -5), _book(conn, new_issue(conn, "앞"), 1)
    _dep(conn, a, b)
    assert _late(conn, a, b) == {}
    _book(conn, b, 9)
    assert _late(conn, a, b) == {a: (b, _day(9), b)}
    assert "예약이었지만 안 떴다" in _sheet(conn).me[0].why


def test_chain_folds_behind_the_first(conn):
    a, b = _pair(conn)
    c, d = new_issue(conn, "셋째"), new_issue(conn, "넷째")
    _dep(conn, c, a)
    _dep(conn, d, c)
    assert _late(conn, a, b, c, d) == {a: (b, _day(14), b)}
    (x,) = _sheet(conn).me
    assert (x.iid, x.behind, x.short) == (a, (c, d), "예약해도 안 뜬다, 뒤로 2건")


def test_a_shortcut_to_the_late_issue_does_not_make_a_second_line(conn):
    """뒤의 이슈가 늦은 앞 이슈에도 바로 걸려 있어도, 이미 선 줄의 뒤에 있으면 새 줄을 만들지 않는다."""
    a, b = _pair(conn)
    c = new_issue(conn, "둘 다 기다림")
    _dep(conn, c, a, b)
    assert [(x.iid, x.behind) for x in _sheet(conn).me] == [(a, (c,))]


def test_an_issue_behind_my_stuck_one_makes_no_line(conn):
    a, b = _pair(conn)
    f = new_issue(conn, "머지에서 진 이슈")
    _fail(conn, f)
    _dep(conn, a, f)
    assert [(x.iid, x.short, x.behind) for x in _sheet(conn).me] == [(f, "머지에서 졌다", (a,))]


def test_blocker_running_or_in_merge_is_not_late(conn, monkeypatch):
    a, b = _pair(conn)
    assert _late(conn, a, b, busy=[b]) == {} == _late(conn, a, b, busy=[a])
    rid = tracker.merge_req_create(conn, b, "i-b", "초록")
    tracker.merge_req_mark(conn, rid, "approved")
    assert _sheet(conn).me == ()
    tracker.merge_req_mark(conn, rid, "merged")
    assert [x.iid for x in _sheet(conn).me] == [a]
    _live(conn, monkeypatch, b)
    assert _sheet(conn).me == ()


def test_a_running_blocker_hides_what_is_ahead_of_it(conn):
    """앞 이슈가 이미 돌고 있으면 그 앞의 늦은 이슈는 아무것도 막지 않는다."""
    m, b = _pair(conn)
    a = _book(conn, new_issue(conn, "맨 뒤"), 0)
    _dep(conn, a, m)
    assert _late(conn, a) == {} and _late(conn, a, m) == {m: (b, _day(14), b)}
    assert _late(conn, a, m, busy=[m]) == {}


def test_dep_cycle_and_closed_blocker_end(conn):
    a, b = _pair(conn)
    c = new_issue(conn, "고리")
    _dep(conn, b, c)
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (?,?,0,'')", (c, a))         # a → b → c → a
    conn.commit()
    assert _late(conn, a, b, c) == {}
    assert stucksheet.behind(conn, a) == tuple(sorted((b, c)))
    assert _sheet(conn).me == ()
    conn.execute("DELETE FROM issue_dep WHERE issue_id IN (?,?)", (b, c))
    conn.commit()
    assert _late(conn, a, b) and stucksheet.behind(conn, b) == (a,)
    tracker.update(conn, b, state="done")
    assert _late(conn, a, b) == {} and stucksheet.behind(conn, b) == ()


def test_a_proposed_blocker_is_not_counted(conn):
    a, b = _pair(conn)
    conn.execute("UPDATE issue_dep SET proposed=1")
    conn.commit()
    assert _late(conn, a, b) == {} and stucksheet.behind(conn, b) == ()


def test_undep_that_would_not_launch_offers_no_promise(conn):
    a, b = _pair(conn)
    c = new_issue(conn, "또 다른 앞 이슈")
    _dep(conn, a, c)
    (x,) = _sheet(conn).me
    assert (x.act.kind, x.act.label, x.act.hint, x.act.href) == ("link", "이슈 열기", "", x.href)
    assert x.why.endswith(f"앞 이슈를 빼도 {stucksheet._refs([c], '가')} 남아 안 뜬다.")
    assert tracker.remove_dep(conn, a, c) is not False
    tracker.update(conn, a, tags=tracker.NO_LAUNCH_TAG)
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.act.hint == "" and x.why.endswith("앞 이슈를 빼도 안 뜬다. 사람이 띄울 판이다.")


def test_a_booking_already_woken_once_is_not_promised(conn):
    """장부 예약의 깨운 기록은 로그에만 있다. 한 번 깨운 예약은 다시 안 깨우니 앞 이슈를 빼도 내가 띄워야 한다."""
    a, b = _ledger(conn, _wait(-1)), _book(conn, new_issue(conn, "앞"), 14)
    _dep(conn, a, b)
    assert _sheet(conn).me[0].act.hint == "누르면 10분 안에 뜬다"                     # 아직 안 깨웠다
    _woke(conn, a, 1, -1, "backstop")
    (x,) = _sheet(conn).me
    assert (x.act.kind, x.act.hint) == ("undep", "누르면 띄울 차례가 된다")


def test_a_booking_due_this_morning_launches_within_ten_minutes(conn):
    a, b = _book(conn, new_issue(conn, "때가 지남"), 0, "07:00"), _book(conn, new_issue(conn, "앞"), 14)
    _dep(conn, a, b)
    (x,) = _sheet(conn).me
    assert x.act.hint == "누르면 10분 안에 뜬다" and x.why.startswith("오늘 07:00 예약이었지만 안 떴다.")
    conn.execute("UPDATE issue SET resv_woke='backstop' WHERE id=?", (a,))
    conn.commit()
    assert _sheet(conn).me[0].act.hint == "누르면 띄울 차례가 된다"


@pytest.mark.parametrize("who,mine", [("bob", False), ("alice", True), ("", True)])
def test_a_colleagues_issue_never_becomes_mine(conn, who, mine):
    team_fixture.joined(conn)
    b = _book(conn, new_issue(conn, "앞"), 14)
    team_fixture.team_issue(conn, 150, title="팀 일", size="S", tags="repo:edge", assignee=who, resv_at=f"{_day(0)}T09:30")
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (150,?,0,'')", (b,))
    conn.commit()
    assert [x.iid for x in _sheet(conn).me] == ([150] if mine else [])
    assert stucksheet.behind(conn, b) == (150,)                                          # 뒤에서 기다리는 수에는 든다


def _colleagues(conn, *iids):
    """동료(bob) 담당의 열린 팀 이슈들."""
    for i in iids:
        team_fixture.team_issue(conn, i, title=f"동료 일 {i}", size="S", tags="repo:edge", assignee="bob")


def _link(conn, *chain):
    """앞엣것이 뒤엣것을 기다린다 — 팀 이슈의 선행은 서버가 정해 `add_dep` 을 안 거친다."""
    for i, d in zip(chain, chain[1:]):
        conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (?,?,0,'')", (i, d))
    conn.commit()


@pytest.mark.parametrize("between", [(150,), (150, 151)])
def test_my_issue_behind_a_colleagues_issue_stands(conn, monkeypatch, between):
    """동료의 이슈는 줄이 안 되지만 사슬은 잇는다. 뺄 앞 이슈는 내 이슈 바로 앞의 동료 이슈다."""
    team_fixture.joined(conn)
    a, b, z = _book(conn, new_issue(conn, "내 이슈"), 0, "07:00"), _book(conn, new_issue(conn, "늦은 앞"), 14), new_issue(conn, "내 뒤 이슈")
    _colleagues(conn, *between)
    _link(conn, z, a, *between, b)
    assert _late(conn, a, z) == {a: (150, _day(14), b)}
    s = _sheet(conn)
    (x,) = s.me
    assert s.auto == () and (x.iid, x.behind, x.act.kind, x.act.dep) == (a, (z,), "undep", 150)
    assert x.why == (f"오늘 07:00 예약이었지만 안 떴다. 앞 이슈 #150 이 닫혀야 하는데, 그 앞의 {stucksheet._refs([b], '는')} "
                     f"{_day(14)[5:]} 에야 돈다.")
    assert x.act.hint == "누르면 10분 안에 뜬다" and _wakes(conn, monkeypatch) == []
    tracker.add_session(conn, b, "t", bg_id="b0000009")
    assert _sheet(conn).me[0].why.endswith("에야 다시 돈다.")
    assert tracker.remove_dep(conn, a, 150) is not False and _wakes(conn, monkeypatch) == [a]       # 단추가 하는 일을 하면 정말 뜬다


def test_only_a_waiting_colleague_carries_the_chain(conn):
    team_fixture.joined(conn)
    a, m, b = _book(conn, new_issue(conn, "내 이슈"), 0), _book(conn, new_issue(conn, "사이의 내 이슈"), 0), _book(conn, new_issue(conn, "늦은 앞"), 14)
    _colleagues(conn, 150, 151)
    _link(conn, a, 150, m, 151, b)
    assert _late(conn, a, m) == {m: (151, _day(14), b)}                   # 사이의 내 이슈를 풀면 뒤는 함께 풀린다
    assert [(x.iid, x.behind) for x in _sheet(conn).me] == [(m, tuple(sorted((a, 150))))]
    assert _late(conn, a, m, busy=[151]) == {}                            # 동료의 이슈가 이미 돌면 그 앞은 안 막는다
    _link(conn, 151, 150)                                                 # 150 → m → 151 → 150 고리
    assert _late(conn, a, m)[m] == (151, _day(14), b)


def test_a_straight_blocker_is_named_before_the_way_round(conn):
    """늦은 이슈에 바로도 걸리고 동료를 거쳐서도 걸렸으면 바로 걸린 쪽을 말하고, 하나를 빼도 안 뜬다고 한다."""
    team_fixture.joined(conn)
    a = _book(conn, new_issue(conn, "내 이슈"), 0)
    _colleagues(conn, 150, 151)
    conn.execute("UPDATE issue SET resv_at=? WHERE id=150", (_day(14),))
    _link(conn, a, 151, 150)
    assert _late(conn, a) == {a: (151, _day(14), 150)}
    _link(conn, a, 150)
    assert _late(conn, a) == {a: (150, _day(14), 150)}
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.why.endswith("앞 이슈를 빼도 #151 이 남아 안 뜬다.")


def _row_of(conn, gap):
    return _book(conn, new_issue(conn, f"{gap}일 뒤"), gap)


@pytest.mark.parametrize("ask", [False, True])
def test_the_row_stands_on_the_issue_that_cannot_launch(conn, ask):
    """오늘 a ← 30일 뒤 m ← 14일 뒤 b. m 은 제때 뜨고, 오늘 못 뜨는 것은 a 다 — m 이 동료의 이슈여도 같다."""
    team_fixture.joined(conn)
    a, b = _row_of(conn, 0), _row_of(conn, 14)
    if ask:
        m = 150
        _colleagues(conn, m)
        conn.execute("UPDATE issue SET resv_at=? WHERE id=?", (_day(30), m))
    else:
        m = _row_of(conn, 30)
    _link(conn, a, m, b)
    assert _late(conn, *([a, b] if ask else [a, m, b])) == {a: (m, _day(30), m)}
    (x,) = _sheet(conn).me
    assert (x.iid, x.act.kind, x.act.dep, x.act.hint) == (a, "undep", m, "누르면 예약대로 09:30 에 뜬다")
    assert x.why == (f"오늘 09:30 예약이지만 그때 안 뜬다. 앞 이슈 {stucksheet._refs([m], '가')} 닫혀야 하는데, "
                     f"그 이슈는 {_day(30)[5:]} {'예약이다' if ask else '에야 돈다'}.")


def test_a_late_issue_between_carries_the_one_behind(conn):
    a, m, b = _row_of(conn, 0), _row_of(conn, 5), _row_of(conn, 14)
    _link(conn, a, m, b)
    assert _late(conn, a, m, b) == {m: (b, _day(14), b)}
    assert [(x.iid, x.act.dep, x.behind) for x in _sheet(conn).me] == [(m, b, (a,))]


def test_an_issue_between_that_is_nearly_in_time_passes_the_date_on(conn):
    """사이의 이슈는 이틀 늦을 뿐이라 줄이 없고, 뒤의 이슈가 끝 이슈의 날짜로 선다."""
    a, m, b = _row_of(conn, 0), _row_of(conn, 12), _row_of(conn, 14)
    _link(conn, a, m, b)
    assert _late(conn, a, m, b) == {a: (m, _day(14), b)}
    (x,) = _sheet(conn).me
    assert f"그 앞의 {stucksheet._refs([b], '는')} {_day(14)[5:]} 에야 돈다." in x.why


def test_a_reason_the_other_row_does_not_carry_keeps_its_own_row(conn):
    """앞에 줄이 있어도 그 줄을 풀어 안 풀리는 까닭이면 제 줄이 선다."""
    a, m, b, e = _row_of(conn, 0), _row_of(conn, 30), _row_of(conn, 5), _row_of(conn, 14)
    _link(conn, a, m, b, e)
    assert _late(conn, a, m, b, e) == {b: (e, _day(14), e), a: (m, _day(30), m)}
    assert {x.iid for x in _sheet(conn).me} == {a, b}


def test_an_issue_i_hold_passes_only_its_own_date(conn):
    """줄이 될 수 없는 내 이슈가 스스로 늦었으면 그 앞의 까닭은 넘기지 않는다. 제 예약은 그대로 센다."""
    a, m, b = _row_of(conn, 0), _row_of(conn, 5), _row_of(conn, 14)
    _link(conn, a, m, b)
    assert _late(conn, a) == {a: (m, _day(5), m)}


def test_the_same_day_is_said_of_the_nearer_issue(conn):
    a, m, b = _row_of(conn, 0), _row_of(conn, 14), _row_of(conn, 14)
    _link(conn, a, m, b)
    assert _late(conn, a, m, b) == {a: (m, _day(14), m)}


def test_a_booking_inside_a_ring_never_comes(conn):
    a, x, y = _row_of(conn, 0), _row_of(conn, 14), _row_of(conn, 14)
    _link(conn, a, x, y, x)
    assert _late(conn, a, x, y) == {}


def test_a_ring_of_mine_stands_once(conn):
    x, y, e = _row_of(conn, 0), _row_of(conn, 0), _row_of(conn, 14)
    _link(conn, y, x, y)
    _link(conn, x, e)
    assert _late(conn, x, y, e) == {x: (e, _day(14), e)}


def test_a_row_that_is_not_my_turn_never_becomes_mine(conn, monkeypatch):
    _pair(conn)
    monkeypatch.setattr(flow, "_turn_is_mine", lambda *a: False)
    assert _sheet(conn).me == ()


def test_a_blocker_whose_session_works_is_not_late(conn, monkeypatch):
    """앞 이슈의 줄이 머지 실패라 내 차례에 서도 그 세션이 고치는 중이면 도는 이슈다."""
    a, b = _pair(conn)
    _fail(conn, b)
    assert [x.iid for x in _sheet(conn).me] == [a]
    _live(conn, monkeypatch, b)
    assert _sheet(conn).me == ()
    _live(conn, monkeypatch, b, kind="quiet")                                             # 턴을 끝내고 조용하면 도는 것이 아니다
    assert [x.iid for x in _sheet(conn).me] == [a]


def test_a_quiet_session_shown_on_another_row_still_runs(conn, monkeypatch):
    """제 행이 없는 이슈(보관)의 세션은 사슬의 행이 진다. 그 행이 도는 중이면 그 세션의 이슈도 도는 것이다."""
    a, b = _pair(conn)
    top = new_issue(conn, "사슬의 행")
    conn.execute("UPDATE issue SET parent_id=?, archived_until='2999-01-01' WHERE id=?", (top, b))
    conn.commit()
    assert [x.iid for x in _sheet(conn).me] == [a]
    _live(conn, monkeypatch, b, kind="quiet")
    parts, busy, _stale = stucksheet._rows(conn, NOW)
    assert [(r["iid"], r["session"]["iid"]) for r in parts["run"]] == [(top, b)] and b in busy
    assert _sheet(conn).me == ()


# ── 뜬다고 해도 되나 ─────────────────────────────────────────────────────────

GONE = "~/no-such-i20795/deep/file.txt"


def _bodied(conn, body, *, dep=False):
    """본문에 자원이 적힌, 오늘 09:30 예약 이슈 — 머지에서 졌거나(`dep` 이 거짓) 늦은 앞 이슈에 걸렸다."""
    a = _book(conn, new_issue(conn, "자원", body=body), 0)
    if dep:
        _dep(conn, a, _book(conn, new_issue(conn, "앞"), 14))
    else:
        _fail(conn, a)
    return a


def test_a_missing_file_takes_the_promise_away(conn):
    _bodied(conn, f"읽을 것 `{GONE}`")
    s = _sheet(conn)
    said = "예약이 있지만 안 뜬다. 본문에 적힌 파일 자리 「…/deep/file.txt」가 이 PC 에 없다."
    assert s.auto == () and s.me[0].why.endswith(said)


def test_a_missing_file_takes_undep_away(conn):
    _bodied(conn, f"읽을 것 `{GONE}`", dep=True)
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.why.endswith("앞 이슈를 빼도 안 뜬다. 본문에 적힌 파일 자리 「…/deep/file.txt」가 이 PC 에 없다.")


@pytest.mark.parametrize("body", ["있는 자리 `~/`", "같은 PC 의 http://localhost:8082/x 는 막지 않는다"])
def test_what_does_not_block_keeps_the_promise(conn, body):
    _bodied(conn, body)
    assert _sheet(conn).auto[0].why.endswith("오늘 09:30 에 세션이 떠서 이어 고친다.")


def test_an_address_nobody_measured_promises_nothing(conn):
    a = _bodied(conn, "서버 http://192.0.2.7:8080/x")
    b = _bodied(conn, "서버 http://192.0.2.7:8080/x", dep=True)
    s = _sheet(conn)
    y, x = s.me
    assert s.auto == () and (x.iid, x.why, x.act.label) == (a, "01:26 머지에서 졌고, 고치는 세션도 없다. 오늘 09:30 예약이 있다.", "머지에서 보기")
    assert (y.iid, y.act.kind, y.act.hint) == (b, "undep", "누르면 예약을 막던 앞 이슈가 빠진다")
    row = tracker.get(conn, a)
    nv.unreach_put(a, row["body"], [{"label": "192.0.2.7:8080", "ok": True, "detail": "도달"}])         # 화면이 방금 쟀다
    assert _sheet(conn).auto[0].why.endswith("세션이 떠서 이어 고친다.")
    nv.unreach_put(a, row["body"], [{"label": "192.0.2.7:8080", "ok": False, "detail": "거절"}])
    s = _sheet(conn)
    assert s.auto == () and "본문에 적힌 192.0.2.7:8080 에 닿지 않는다" in s.me[-1].why


@pytest.mark.parametrize("dep", [False, True])
def test_the_round_backstop_takes_the_promise_away(conn, dep):
    a = _bodied(conn, "", dep=dep)
    for n in range(issues.MAX_AUTO_CHAIN - 1):
        tracker.add_session(conn, a, "t", bg_id=f"c{n:07d}")
    s = _sheet(conn)
    assert "뜬다" in s.me[0].act.hint if dep else s.auto
    tracker.add_session(conn, a, "t", bg_id="cffffff0")
    s = _sheet(conn)
    assert s.auto == () and s.me[0].act.kind == "link"
    assert s.me[0].why.endswith(f"마지막 머지 뒤로 회차가 {issues.MAX_AUTO_CHAIN}번 돌아 관제소가 더 띄우지 않는다.")


# ── 계정 여유를 기다리는 예약 ────────────────────────────────────────────────

def _parked(conn, monkeypatch, *, wake=None, by="date", dep=True, **cols):
    """오늘 07:00 예약이 계정 여유에 막혀 맡겨진 이슈와 그 앞 이슈."""
    a = _book(conn, new_issue(conn, "맡긴 예약", **cols), 0, "07:00")
    assert issues._park_acct(conn, a, "계정 여유가 없다", {"by": by, "wake": wake or {"k": 0, "date": f"{_day(0)}T07:00"}})
    b = _book(conn, new_issue(conn, "앞"), 14)
    if dep:
        _dep(conn, a, b)
    return a, b


@pytest.mark.parametrize("wake", [None, {"k": 0, "date": "", "cond": "", "room": True}])
def test_a_parked_booking_promises_no_time(conn, monkeypatch, wake):
    """여유가 돌아오면 뜨기도 하지만 그때가 언제인지도, 정말 뜰지도 여기서는 못 보인다."""
    a, b = _parked(conn, monkeypatch, wake=wake)
    (x,) = _sheet(conn).me
    assert (x.act.kind, x.act.hint) == ("undep", "누르면 띄울 차례가 된다")
    assert tracker.remove_dep(conn, a, b) is not False
    assert _wakes(conn, monkeypatch) == []                               # 판 깨우기는 맡긴 이슈를 건너뛴다
    got = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **k: got.append(iid) or "launched · zzzz9999")
    monkeypatch.setattr(batch.launchgate, "room_state", lambda *x, **k: batch.launchgate.Room("room", 40, "a1", 90, None))
    assert batch.resume_on_acct()[0] == 1 and got == [a]


def test_a_room_booking_without_a_date_needs_the_wake_job(conn, monkeypatch):
    a, _b = _parked(conn, monkeypatch, wake={"k": 0, "date": "", "cond": "", "room": True})
    conn.execute("UPDATE issue SET resv_at='' WHERE id=?", (a,))
    conn.commit()
    assert _sheet(conn).me[0].act.hint == "누르면 띄울 차례가 된다"
    tracker.update(conn, a, body=f"읽을 것 `{GONE}`")
    assert _sheet(conn).me[0].act.hint == "누르면 띄울 차례가 된다"
    tracker.update(conn, a, body="")
    monkeypatch.setattr(batch, "catalog_off", lambda *x: True)
    assert _sheet(conn).me[0].act.kind == "link"


def test_a_parked_booking_nobody_here_resumes_is_not_promised(conn, monkeypatch):
    """맡긴 기록이 없는 팀 이슈는 다른 PC 가 맡긴 것이라 이 관제소가 다시 안 띄운다."""
    team_fixture.joined(conn)
    _team(conn, ran=True)
    tracker.update(conn, T, tags=f"repo:edge,{tracker.WAIT_ACCT_TAG}")
    b = _book(conn, new_issue(conn, "앞"), 14)
    _link(conn, T, b)
    monkeypatch.setattr(tracker, "team_auto_here", lambda *x: True)
    (x,) = _sheet(conn).me
    assert (x.act.kind, x.act.hint) == ("undep", "누르면 띄울 차례가 된다")
    assert tracker.remove_dep(conn, T, b) is not False
    monkeypatch.setattr(batch.launchgate, "room_state", lambda *x, **k: batch.launchgate.Room("room", 40, "a1", 90, None))
    assert _wakes(conn, monkeypatch) == [] and batch.resume_on_acct()[0] == 0


def test_a_parked_booking_that_something_else_stops(conn, monkeypatch):
    a, _b = _parked(conn, monkeypatch, body=f"읽을 것 `{GONE}`")
    assert _sheet(conn).me[0].act.hint == "누르면 띄울 차례가 된다"
    tracker.update(conn, a, body="", tags=f"{tracker.WAIT_ACCT_TAG},{tracker.NO_LAUNCH_TAG}")
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.why.endswith("앞 이슈를 빼도 안 뜬다. 사람이 띄울 판이다.")


def _backstopped(conn, iid):
    for n in range(issues.MAX_AUTO_CHAIN):
        tracker.add_session(conn, iid, "t", bg_id=f"c{n:07d}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (f"{_day(-2)}T10:00:00", iid))
    conn.commit()


def test_the_round_backstop_stops_only_a_room_booking(conn, monkeypatch):
    """때를 맡긴 회차는 판 깨우기를 안 거쳐 그 백스톱을 안 본다. 백스톱을 까닭으로 대지 않되 뜬다고도 하지 않는다."""
    a, _b = _parked(conn, monkeypatch, dep=False)
    _fail(conn, a)
    _backstopped(conn, a)
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith("오늘 07:00 예약이 있다. 계정 여유를 기다린다.")
    tracker.add_event(conn, issues.ACCT_WAIT_EV, issue_id=a, detail=json.dumps({"by": "date", "wake": {"room": True}}))
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith(
        f"예약이 있지만 안 뜬다. 마지막 머지 뒤로 회차가 {issues.MAX_AUTO_CHAIN}번 돌아 관제소가 더 띄우지 않는다.")


def test_what_only_the_wake_job_looks_at_is_not_the_reason_of_a_parked_issue(conn, monkeypatch):
    """여유가 돌아올 때의 길은 판 깨우기가 켜졌는지도, 깨우기가 그 예약을 고르는지도 안 본다. 그것을 안 뜨는 까닭으로 대면 거짓이다."""
    team_fixture.joined(conn)
    tracker.setting_set(conn, "launch.team_auto", "0")
    monkeypatch.setattr(batch, "catalog_off", lambda *x: True)
    _fail(conn, _team(conn))
    assert issues._park_acct(conn, T, "계정 여유가 없다", {"by": "date", "wake": {"k": 0, "date": f"{_day(0)}T07:00"}})
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith("오늘 07:00 예약이 있다. 계정 여유를 기다린다.")


def test_a_failed_merge_parked_for_the_account_stays_mine(conn, monkeypatch):
    a, b = _parked(conn, monkeypatch, dep=False)
    rid = _fail(conn, a)
    s = _sheet(conn)
    (x,) = s.me
    assert s.auto == () and s.until == "" and x.act.href == f"/merge#mq{rid}"
    assert x.why == "01:26 머지에서 졌고, 고치는 세션도 없다. 오늘 07:00 예약이 있다. 계정 여유를 기다린다."
    c = new_issue(conn, "곧 끝날 앞 이슈")
    _dep(conn, a, c)
    assert _sheet(conn).me[0].why.endswith(f"오늘 07:00 예약이 있다. 앞 이슈 {stucksheet._refs([c], '가')} 먼저 닫혀야 한다. 계정 여유를 기다린다.")


def test_a_parked_issue_that_will_not_relaunch_stays_mine(conn, monkeypatch):
    """「안 뜬다」를 「막는 것이 없다」로 읽으면 이 줄이 저절로 풀릴 것에 선다."""
    a, _b = _parked(conn, monkeypatch, dep=False, body=f"읽을 것 `{GONE}`")
    _fail(conn, a)
    s = _sheet(conn)
    assert s.auto == () and [x.iid for x in s.me] == [a]
    assert s.me[0].why.endswith("예약이 있지만 안 뜬다. 본문에 적힌 파일 자리 「…/deep/file.txt」가 이 PC 에 없다.")


def test_a_team_issue_another_pc_parked_stays_mine(conn):
    team_fixture.joined(conn)
    _fail(conn, _team(conn, ran=True))
    tracker.update(conn, T, tags=f"repo:edge,{tracker.WAIT_ACCT_TAG}")
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith("오늘 07:00 예약이 있다. 계정 여유를 기다린다.")


def test_a_parked_booking_with_a_newer_round_promises_nothing(conn, monkeypatch):
    """맡긴 뒤 세션 행이 붙으면 여유가 돌아와도 건너뛴다(`batch.resume_on_acct`)."""
    a, b = _parked(conn, monkeypatch)
    tracker.add_session(conn, a, "t", bg_id="b0000005")
    assert _sheet(conn).me[0].act.hint == "누르면 띄울 차례가 된다"
    assert tracker.remove_dep(conn, a, b) is not False
    monkeypatch.setattr(batch.launchgate, "room_state", lambda *x, **k: batch.launchgate.Room("room", 40, "a1", 90, None))
    assert _wakes(conn, monkeypatch) == [] and batch.resume_on_acct()[0] == 0


@pytest.mark.parametrize("tag", [t for t in issues.WAIT_TAGS if t not in tracker.LINE_TAGS])
def test_a_booking_the_wake_pass_fires_is_promised_whatever_mark_it_carries(conn, tag):
    """`wait:merge` 따위를 달아도 그날 예약은 뜬다(아래 격자가 진짜 깨우기로 잰다). 안 뜨는 것은 계정 여유에 맡긴 것뿐이다."""
    a = _bodied(conn, "")
    tracker.update(conn, a, tags=tag)
    s = _sheet(conn)
    assert s.me == () and [x.iid for x in s.auto] == [a]
    assert s.auto[0].why == "머지에서 졌다. 오늘 09:30 에 세션이 떠서 이어 고친다."


def test_the_diagnosis_promise_is_not_copied(conn, monkeypatch):
    """진단이 자동 발사를 약속하는 갈래가 「내 차례」에 섞여 들어와도 그 문장은 옮기지 않는다."""
    assert stucksheet._plain("다음 push 뒤에 돈다. 2회차가 뜬다. 지금 할 일은 없다. 저절로 안 뜬다.") == "저절로 안 뜬다."
    a = new_issue(conn, "회차 끝")
    tracker.add_session(conn, a, "t", bg_id="b0000001")
    _sessions(monkeypatch, {"iid": a, "bg": "b0000001", "group": "ended", "kind": "next", "live": False, "title": "t", "ended": "done", "job": "done",
                            "ended_at": f"{_day(0)}T06:00:00", "wait_min": 90})
    real = stucksheet.diagnose.of
    monkeypatch.setattr(stucksheet.diagnose, "of", lambda *a, **k: real(*a, **k)._replace(
        kind="idle", first="아직 띄운 세션이 없다", second="승인 대기열에 있다. 자리가 나면 관제소가 띄운다"))
    (x,) = _sheet(conn).me
    assert x.why == "아직 띄운 세션이 없다. 승인 대기열에 있다."


# ── 뜬다고 못 보이면 내가 풀 것이다 ──────────────────────────────────────────

def _promises(x):
    """이 줄이 저절로 뜬다고 하나 — 「안 뜬다」와 「누르면 n회차가 뜬다」(내가 띄우는 단추)는 아니다."""
    said = [x.why, x.short] + ([] if x.act is None or x.act.kind == "launch" else [x.act.hint])
    return bool(re.search(r"(?<!안 )(?:뜬다|띄운다|깨운다)|떠서|(?<!에야 )(?<!에야 다시 )돈다", " / ".join(said)))


def test_a_folded_issue_stands_nowhere_else(conn):
    """i(머지 실패, 오늘 예약) → j(오늘 예약) → f(14일 뒤). i 는 j 의 줄이 세고, 저절로 풀릴 것에 또 서지 않는다."""
    i, j, f = _row_of(conn, 0), _row_of(conn, 0), _row_of(conn, 14)
    _link(conn, i, j, f)
    _fail(conn, i)
    s = _sheet(conn)
    assert [(x.iid, x.behind) for x in s.me] == [(j, (i,))]
    assert s.auto == () and s.until == ""


def test_an_issue_with_its_own_row_is_not_counted_behind_another(conn):
    """제 까닭으로 선 줄은 앞줄의 「뒤에서 함께 기다린다」가 또 세지 않는다. 예약이 저절로 고치지 않으니 숨기지도 않는다."""
    i, j, f, w = new_issue(conn, "머지에서 짐"), _row_of(conn, 0), _row_of(conn, 14), new_issue(conn, "뒤")
    _link(conn, w, i, j, f)
    _fail(conn, i)
    assert [(x.iid, x.short, x.behind) for x in _sheet(conn).me] == [(j, "예약해도 안 뜬다, 뒤로 1건", (w,)), (i, "머지에서 졌다", (w,))]


def test_a_late_issue_behind_my_unsure_row_makes_no_line(conn):
    """앞 이슈가 뜨는지 몰라 내가 풀 것에 남은 줄이면, 그것을 기다리느라 못 뜨는 이슈는 그 줄의 뒤에 센다."""
    a, u = _row_of(conn, 0), _book(conn, new_issue(conn, "재 보지 않은 주소", body="서버 http://192.0.2.7:8080/x"), 30)
    _link(conn, a, u)
    _fail(conn, u)
    s = _sheet(conn)
    assert s.auto == () and [(x.iid, x.behind) for x in s.me] == [(u, (a,))]


def test_an_auto_row_counts_the_ones_behind_it(conn):
    i, j = _row_of(conn, 2), _row_of(conn, 0)
    _link(conn, i, j)
    for x in (i, j):
        _fail(conn, x)
    s = _sheet(conn)
    assert s.me == () and [(x.iid, x.behind) for x in s.auto] == [(j, (i,))] and s.until == f"{_day(0)}T09:30"


@pytest.mark.parametrize("ring", [False, True])
def test_folding_never_loses_everyone(conn, ring):
    """서로 물린 이슈들도 하나는 줄로 선다."""
    a, b = _bodied(conn, "서버 http://192.0.2.7:8080/x"), _bodied(conn, "서버 http://192.0.2.7:8080/x")
    _link(conn, a, b, *([a] if ring else []))
    s = _sheet(conn)
    assert s.auto == () and [(x.iid, x.behind) for x in s.me] == [((a, (b,)) if ring else (b, (a,)))]


def test_a_missed_booking_still_to_be_woken_is_auto(conn, monkeypatch):
    a = _book(conn, new_issue(conn, "놓친 예약"), -1)
    s = _sheet(conn)
    assert s.me == () and [(x.iid, x.why) for x in s.auto] == [(a, "예약 시각이 지났다. 10분 안에 세션이 떠서 이어 한다.")]
    assert s.until == "" and _wakes(conn, monkeypatch) == [a]                 # 지난 때를 「까지」로 내지 않는다


def test_a_missed_booking_that_cannot_be_shown_to_launch_is_mine(conn):
    _book(conn, new_issue(conn, "놓친 예약", body="서버 http://192.0.2.7:8080/x"), -1)
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why == f"예약 시각이 지났다. {_day(-1)[5:]} 09:30 예약이었지만 안 떴다."


def test_until_is_silent_when_a_row_waits_for_another_issue(conn):
    """앞 이슈가 닫혀야 뜨는 줄이 있으면 언제까지 다 풀린다고 못 한다."""
    a, b = _row_of(conn, 1), _row_of(conn, 0)
    for i in (a, b):
        _fail(conn, i)
    assert _sheet(conn).until == f"{_day(1)}T09:30"
    _dep(conn, b, new_issue(conn, "앞"))
    s = _sheet(conn)
    assert len(s.auto) == 2 and s.until == ""


@pytest.mark.parametrize("body", [f"읽을 것 `{GONE}`", "서버 http://192.0.2.7:8080/x"])
def test_a_front_issue_that_will_not_run_is_said_by_its_booking(conn, body):
    """앞 이슈가 그날 도는지 못 보이면 그날 돈다고 하지 않고 예약이 그날이라고만 한다."""
    a, b = _pair(conn)
    tracker.update(conn, b, body=body)
    (x,) = _sheet(conn).me
    assert x.why.endswith(f"닫혀야 하는데, 그 이슈는 {_day(14)[5:]} 예약이다.")


# ── 머지 실패 ────────────────────────────────────────────────────────────────

def test_failed_merge_with_booking_goes_to_auto(conn):
    a = _book(conn, new_issue(conn, "머지에서 짐"), 0)
    _fail(conn, a)
    s = _sheet(conn)
    (x,) = s.auto
    assert s.me == () and s.until == f"{_day(0)}T09:30"
    assert (x.iid, x.short, x.why) == (a, "머지에서 졌다", "머지에서 졌다. 오늘 09:30 에 세션이 떠서 이어 고친다.")
    assert (x.act.kind, x.act.label, x.act.hint) == ("launch", "지금 띄우기", "누르면 1회차가 뜬다")
    assert "/session" in nv._launch_btn(x.ctx, "T", x.act.label, picks=False)            # 화면이 이 재료로 폼을 그린다


def test_auto_with_an_open_blocker_names_it(conn):
    a, b = _book(conn, new_issue(conn, "머지에서 짐", body="서버 http://192.0.2.7:8080/x"), 0), new_issue(conn, "곧 끝날 앞 이슈")
    _fail(conn, a)
    _dep(conn, a, b)
    ref = stucksheet._refs([b], "가")
    assert _sheet(conn).me[0].why.endswith(f"고치는 세션도 없다. 오늘 09:30 예약이 있다. 앞 이슈 {ref} 먼저 닫혀야 한다.")
    tracker.update(conn, a, body="")
    assert _sheet(conn).auto[0].why == f"머지에서 졌다. 오늘 09:30 뒤에 앞 이슈 {ref} 닫히면 세션이 떠서 이어 고친다."
    _book(conn, a, 0, "07:00")
    assert _sheet(conn).auto[0].why == f"머지에서 졌다. 앞 이슈 {ref} 닫히면 세션이 떠서 이어 고친다."


def test_a_blocked_launch_with_a_booking_goes_to_auto(conn):
    a = _book(conn, new_issue(conn, "막혔지만 예약"), 1)
    tracker.add_log(conn, a, "[발사 실패] launch-blocked: 까닭 — 사람 차례")
    (x,) = _sheet(conn).auto
    assert (x.short, x.why) == ("자동 발사가 막혔다", "자동 발사가 막혔다. 내일 09:30 에 세션이 떠서 이어 한다.")
    tracker.update(conn, a, tags=tracker.NO_LAUNCH_TAG)
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith("까닭. 예약이 있지만 안 뜬다. 사람이 띄울 판이다.")


# ── 깨우기와 견주기 ──────────────────────────────────────────────────────────

T, NOT_HERE, NOT_AUTO = 150, "이 관제소에서 건 예약이 아니다", "팀 이슈 자동 발사를 꺼 두었다"


def _team(conn, src="plain", place="row", *, here=False, ran=False, state="open"):
    """오늘 07:00 예약이 있는 내 담당 팀 이슈 — `src` 는 온 길, `place` 는 예약이 적힌 자리, `here` 는 이 관제소에서 건 예약인가."""
    kind, detail = tracker._SENT_SRCS[0] if src == "sent" else ("", "")
    team_fixture.team_issue(conn, T, title="팀 일", size="S", tags="repo:edge", assignee="alice", state=state,
                            created_login="alice" if src == "plain" else "bob", src_kind=kind, src_detail=detail,
                            body=_body(f"기다림 {resvtime.ledger_when(_day(0), '07:00')} — 조건") if place == "ledger" else "",
                            resv_at=f"{_day(0)}T07:00" if place == "row" else "")
    if src == "ask":
        conn.execute("INSERT INTO team_ask(issue_id, from_login, to_login, state) VALUES (?,'bob','alice','waiting')", (T,))
    if here:
        tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=T, detail="1:x")
    if ran:
        tracker.add_session(conn, T, "t", bg_id="b0000003")
    conn.commit()
    assert stucksheet.reserve.stamp(stucksheet.reserve.of(conn, tracker.get(conn, T), _day(0))) == f"{_day(0)}T07:00"
    return T


def _wakes(conn, monkeypatch):
    """진짜 깨우기를 한 번 돌려 띄운 이슈 — 발사만 대역이다."""
    got = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **k: got.append(iid) or "launched · zzzz9999")
    batch._wake_pass(conn, NOW.isoformat())
    return got


SCENES = [(src, place, here, ran, auto, state) for src in ("plain", "sent", "ask") for place in ("row", "ledger") for here in (False, True)
          for ran in (False, True) for auto in ("1", "0") for state in ("open", "doing")]


@pytest.mark.parametrize("src,place,here,ran,auto,state", SCENES)
def test_the_sentence_agrees_with_the_wake(conn, monkeypatch, src, place, here, ran, auto, state):
    """뜬다고 한 예약은 깨우기가 띄우고, 안 뜬다고 한 예약은 안 띄운다 — 앞 이슈가 없을 때와 뺀 뒤 모두."""
    team_fixture.joined(conn)
    tracker.setting_set(conn, "launch.team_auto", auto)
    _team(conn, src, place, here=here, ran=ran, state=state)
    b = _book(conn, new_issue(conn, "앞"), 14)
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (?,?,0,'')", (T, b))
    conn.commit()
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and "안 뜬다" in x.why or x.act.hint == "누르면 10분 안에 뜬다"
    undep = x.act.kind == "undep"
    assert tracker.remove_dep(conn, T, b) is not False
    _fail(conn, T)
    s = _sheet(conn)
    said = [i.iid for i in s.auto]
    if said:
        assert s.me == () and s.auto[0].why == "머지에서 졌다. 10분 안에 세션이 떠서 이어 고친다."
    else:
        assert "안 뜬다" in s.me[0].why
    assert (undep, said) == ((True, [T]) if _wakes(conn, monkeypatch) == [T] else (False, []))


def test_the_wake_scenes_go_both_ways(conn, monkeypatch):
    """견주기가 헛돌지 않는다 — 같은 요청이 장부만 있으면 안 뜨고, 여기서 건 사건이 있으면 뜬다."""
    team_fixture.joined(conn)
    _team(conn, "ask", "ledger")
    assert _wakes(conn, monkeypatch) == []
    tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=T, detail="1:x")
    assert _wakes(conn, monkeypatch) == [T]


@pytest.mark.parametrize("place,here,fires", [("row", True, True), ("row", False, True), ("ledger", True, True), ("ledger", False, False)])
def test_a_received_request_fires_when_the_wake_sees_its_booking(conn, monkeypatch, place, here, fires):
    team_fixture.joined(conn)
    _team(conn, "ask", place, here=here)
    s = _sheet(conn)
    if fires:
        assert s.me == () and s.auto[0].why == "받은 요청. 10분 안에 세션이 떠서 이어 한다."
    else:
        assert s.auto == () and s.me[0].why == f"받은 요청. 예약이 있지만 안 뜬다. {NOT_HERE}."
    assert _wakes(conn, monkeypatch) == ([T] if fires else [])


def test_undep_on_a_senders_ledger_promises_nothing(conn):
    team_fixture.joined(conn)
    _team(conn, "sent", "ledger")
    b = _book(conn, new_issue(conn, "앞"), 14)
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (?,?,0,'')", (T, b))
    conn.commit()
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.why.endswith(f"앞 이슈를 빼도 안 뜬다. {NOT_HERE}.")


def test_a_pc_that_leaves_team_issues_alone_speaks_for_itself(conn):
    """팀 이슈 자동 발사를 끈 PC — 같은 계정의 다른 PC 는 띄울 수 있으니 「안 뜬다」를 이 PC 로 좁힌다."""
    team_fixture.joined(conn)
    tracker.setting_set(conn, "launch.team_auto", "0")
    _fail(conn, _team(conn))
    s = _sheet(conn)
    assert s.auto == () and s.me[0].why.endswith(f"예약이 있지만 이 PC 에서는 안 뜬다. {NOT_AUTO}.")
    tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=T, detail="0:x")
    assert [x.iid for x in _sheet(conn).auto] == [T]


def test_a_booking_that_cannot_fire_is_not_auto(conn):
    a = _book(conn, new_issue(conn, "표식"), 0)
    rid = _fail(conn, a)
    tracker.update(conn, a, tags=tracker.NO_LAUNCH_TAG)
    s = _sheet(conn)
    assert s.auto == () and s.me[0].act.href == f"/merge#mq{rid}"
    assert s.me[0].why.endswith("예약이 있지만 안 뜬다. 사람이 띄울 판이다.")


def test_failed_merge_without_booking_is_mine(conn):
    a = new_issue(conn, "머지에서 짐")
    rid = _fail(conn, a)
    (x,) = _sheet(conn).me
    assert x.why == "01:26 머지에서 졌고, 고치는 세션도 없다." and x.short == "머지에서 졌다"
    assert x.act == ("link", "머지에서 보기", f"큐 {rid} 에서 다시 돌리거나 거둔다", f"/merge#mq{rid}", 0)
    tracker.update(conn, a, state="done")
    (x,) = _sheet(conn).me
    assert x.why == "이슈는 닫혔지만 마지막 고침이 main 에 안 들어갔다. 01:26 머지에서 졌고, 고치는 세션도 없다."


def test_failed_merge_being_fixed_is_not_listed(conn, monkeypatch):
    a = new_issue(conn, "고치는 중")
    _fail(conn, a)
    assert len(_sheet(conn).me) == 1
    _live(conn, monkeypatch, a)
    s = _sheet(conn)
    assert s.me == () == s.auto


# ── 그 밖의 내 차례 ──────────────────────────────────────────────────────────

def test_blocked_launch_says_why_and_offers_launch(conn):
    a = new_issue(conn, "점검에서 막힘", tags=tracker.NO_LAUNCH_TAG)
    path = "~/.local/share/watchdog-pc/node/node_modules/playwright"
    lid = tracker.add_log(conn, a, f"[발사 실패] launch-blocked: 프리플라이트 실패 — {path}: 경로 없음 (자원 복구 후 발사는 관제소에서) — 사람 차례")
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (f"{_day(-1)}T14:40:36", lid))
    conn.commit()
    (x,) = _sheet(conn).me
    assert x.short == "자동 발사가 막혔다"
    assert x.why == "어제 14:40 에 띄우려다 시작 전 점검에서 막혔다. 본문에 적힌 파일 자리 「…/node_modules/playwright」가 이 PC 에 없다."
    assert (x.act.kind, x.act.label, x.act.hint) == ("launch", "띄우기", "누르면 1회차가 뜬다")
    assert x.ctx["pf_seen"] == "unreach"                    # 이 줄이 말한 경고라 서버가 되묻지 않는다


@pytest.mark.parametrize("raw,said", [
    ("[발사 실패] launch-blocked: 이 실행기에 edge 저장소가 없다 — watchdog repo bind <경로> (까닭을 고친 뒤 발사는 관제소에서) — 사람 차례",
     "이 실행기에 edge 저장소가 없다 — watchdog repo bind <경로>"),
    ("[띄우기 실패] 띄우지 못했다(rc=2) — refused: 담당이 아니다(담당 없음)", "담당이 아니다(담당 없음)"),
    ("[프리플라이트 차단] ~/a: 경로 없음", "본문에 적힌 파일 자리 「~/a」가 이 PC 에 없다"),
])
def test_machine_words_are_dropped_from_the_reason(raw, said):
    assert stucksheet._clean(raw) == said


def test_ended_round_offers_the_next_one(conn, monkeypatch):
    a = new_issue(conn, "회차 끝")
    tracker.add_session(conn, a, "t", bg_id="b0000001")
    tracker.update(conn, a, state="doing")
    _sessions(monkeypatch, {"iid": a, "bg": "b0000001", "group": "ended", "kind": "next", "live": False, "title": "t", "ended": "done", "job": "done",
                            "ended_at": f"{_day(0)}T06:00:00", "wait_min": 90})
    (x,) = _sheet(conn).me
    assert (x.act.kind, x.act.label, x.act.hint) == ("launch", "다시 띄우기", "누르면 2회차가 뜬다")
    assert "띄울 차례" not in x.why and x.why.endswith(".") and " · " not in x.why


def test_unpicked_repo_or_shut_pc_links_to_the_issue(conn, monkeypatch):
    a = new_issue(conn, "못 누름", tags=tracker.NO_LAUNCH_TAG)
    tracker.add_log(conn, a, "[발사 실패] launch-blocked: 까닭 — 사람 차례")
    assert _sheet(conn).me[0].act.kind == "launch"
    with monkeypatch.context() as m:
        m.setattr(nv, "_pc_shut", lambda ctx: "w1 이 안 닿는다")
        (x,) = _sheet(conn).me
        assert (x.act.label, x.act.kind, x.ctx) == ("이슈 열기", "link", None) and x.why.endswith("w1 이 안 닿는다.")
    monkeypatch.setattr(nv.repo_pick, "launch_pick", lambda *a, **k: {"pre": ""})
    (x,) = _sheet(conn).me
    assert x.act.kind == "link" and x.why.endswith("저장소를 아직 안 골랐다.")


@pytest.mark.parametrize("kind,word", [("ask", "답을 보내야"), ("held", "승인"), ("limit", "한도"), ("blocked", "막혀")])
def test_a_live_session_that_waits_for_me_stays_even_with_a_booking(conn, monkeypatch, kind, word):
    """산 세션이 있어 진단은 「도는 중」이지만 내가 움직여야 풀린다. 예약이 와도 새 세션이 대신 답하지 못한다."""
    a = _book(conn, new_issue(conn, "나를 기다림"), 1)
    _live(conn, monkeypatch, a, "wait", kind, status="waiting")
    s = _sheet(conn)
    assert s.auto == () and [x.iid for x in s.me] == [a]
    assert word in s.me[0].why and s.me[0].act.kind == "link"


def test_a_merge_waiting_for_approval_is_mine(conn):
    a = _book(conn, new_issue(conn, "승인 대기"), 1)
    rid = tracker.merge_req_create(conn, a, "i-a", "초록")
    conn.execute("UPDATE merge_request SET state='waiting' WHERE id=?", (rid,))
    conn.commit()
    (x,) = _sheet(conn).me
    assert x.act.href == f"/merge#mq{rid}" and "승인" in x.act.hint


def test_a_halted_queue_is_a_line_without_a_number(conn):
    tracker.setting_set(conn, merge_worker.halt_key("edge"), f"{_day(0)}T06:16:00 · 큐 1 게이트 red")
    (x,) = _sheet(conn).me
    assert (x.iid, x.short, x.act.label, x.act.href) == (None, "머지 큐가 멈췄다", "머지에서 보기", "/merge")
    assert "06:16 에 멈췄다. 큐 1 게이트 red." in x.why


def test_a_lost_pc_is_one_line(conn):
    row = dict(stucksheet.issuegroup._made("pc:lg", "PC lg 가 안 닿는다", since="", fact="이슈 3건을 옮길지 고른다", kind="issue"), pc="lg", rows=[])
    x = stucksheet._made_item(row, NOW)
    assert (x.iid, x.href, x.act.href, x.why) == (None, "/issues?pc=lg", "/issues?pc=lg", "이슈 3건을 옮길지 고른다.")


def test_decisions_are_one_count_not_items(conn):
    assert (_sheet(conn).asks, _sheet(conn).asks_since) == (0, "")
    for n, at in ((1, "03:00:00"), (2, "02:00:00")):
        a = new_issue(conn, f"결정 {n}")
        line = f"{tracker.DECISION_PREFIX} 이렇게 갈까 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, a, tracker.add_log(conn, a, line), line)
        conn.execute("UPDATE issue_decision SET created=? WHERE issue_id=?", (f"{_day(0)}T{at}", a))
    conn.commit()
    s = _sheet(conn)
    assert s.me == () == s.auto
    assert (s.asks, s.asks_since) == (2, f"{_day(0)}T02:00:00") and s.asks == stucksheet.menucount.decision_count(conn).n


@pytest.mark.parametrize("how", ["raises", "empty", "diagnose"])
def test_broken_diagnosis_has_no_button(conn, monkeypatch, how):
    a = _book(conn, new_issue(conn, "못 읽음"), 0)
    _fail(conn, a)
    if how == "diagnose":
        monkeypatch.setattr(stucksheet.diagnose, "of", lambda *x, **k: 1 / 0)
    else:
        monkeypatch.setattr(nv, "_prep", (lambda *x, **k: 1 / 0) if how == "raises" else (lambda *x, **k: (None, "")))
    s = _sheet(conn)
    assert s.auto == ()
    assert s.me[0][3:] == ("까닭을 못 읽었다", "까닭을 못 읽었다.", (), ("link", "이슈 열기", "", f"/issues/{a}", 0), None)


def test_no_session_list_raises_unread(conn, monkeypatch):
    _sessions(monkeypatch, note=sl.PENDING)
    with pytest.raises(stucksheet.Unread):
        _sheet(conn)


def test_the_sheet_carries_the_list_age_note(conn, monkeypatch):
    """낡은 목록으로 판정했으면 그 말을 화면까지 들고 간다. 알림이 읽는 꼴은 그대로다."""
    chip = sl.stale_note(300, "")
    _sessions(monkeypatch, note=chip)
    s = _sheet(conn)
    assert s.stale == chip and set(stucksheet.as_json(s)) == {"me", "asks", "auto"}
    _sessions(monkeypatch)
    assert _sheet(conn).stale == ""


def test_late_ones_come_first_the_longest_queue_on_top(conn):
    f = new_issue(conn, "머지에서 짐")
    _fail(conn, f)
    a, _b = _pair(conn)
    c, _d = _pair(conn)
    _dep(conn, new_issue(conn, "뒤"), c)
    assert [x.iid for x in _sheet(conn).me] == [c, a, f]


def test_as_json_has_no_drawing_material(conn):
    a, _b = _pair(conn)
    _fail(conn, _book(conn, new_issue(conn, "저절로"), 0))
    got = stucksheet.as_json(_sheet(conn))
    assert json.loads(json.dumps(got)) == {"me": [{"iid": a, "short": "예약해도 안 뜬다"}], "asks": 0, "auto": 1}


def test_reading_writes_nothing(conn):
    _pair(conn)
    _fail(conn, new_issue(conn, "내 차례"))
    _fail(conn, _book(conn, new_issue(conn, "저절로"), 0))
    _sheet(conn)
    before = conn.total_changes, list(conn.iterdump())
    s = _sheet(conn)
    assert len(s.me) == 2 and len(s.auto) == 1
    assert (conn.total_changes, list(conn.iterdump())) == before


def test_a_local_address_that_failed_does_not_block(conn):
    """자동 발사는 로컬 주소만 안 닿으면 경고만 남기고 띄운다. 파일 자리까지 없으면 그 까닭을 말한다."""
    a = _bodied(conn, "http://localhost:8082/x")
    row, local = tracker.get(conn, a), {"label": "localhost:8082", "ok": False, "detail": "거절", "local": True}
    nv.unreach_put(a, row["body"], [local])
    assert len(_sheet(conn).auto) == 1
    nv.unreach_put(a, row["body"], [local, {"label": GONE, "ok": False, "detail": "경로 없음"}])
    assert "「…/deep/file.txt」" in _sheet(conn).me[0].why


# ── 기다리던 머지는 들어갔는데 선 이슈 ──────────────────────────────────────

def _awaited(conn, i, front, *, state="merged", at="06:00:00"):
    """`i` 가 앞 이슈의 머지 요청을 `merge-request --wait` 로 기다린다 → 그 요청 번호. `state` 로 끝낸다("" 면 열려 있다)."""
    rid = tracker.merge_req_create(conn, front, f"i{front}-{i}", "초록")
    _dep(conn, i, front)
    issues.note_wait_dep(conn, i, front, rid)
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=i, detail=str(rid))
    tracker.add_issue_tag(conn, i, batch.WAIT_MERGE_TAG)
    _end(conn, rid, state, at)
    return rid


def _end(conn, rid, state, at="06:00:00"):
    if state:
        conn.execute("UPDATE merge_request SET state=?, updated=? WHERE id=?", (state, f"{_day(0)}T{at}", rid))
    conn.commit()


def _spent(conn):
    """끝난 기다림으로 선 줄의 번호 — 머지된 앞 이슈도 「닫을지 정할 차례」로 제 줄이 선다."""
    return [x.iid for x in _sheet(conn).me if x.short.startswith("기다리던 머지는 들어갔는데")]


def test_a_landed_wait_whose_front_is_still_open_is_mine(conn):
    a, f = new_issue(conn, "겹친 파일을 풀어 다시 올린다"), _book(conn, new_issue(conn, "여러 판짜리"), 1)
    _awaited(conn, a, f)
    s = _sheet(conn)
    (x,) = s.me
    assert (x.iid, x.short, s.auto) == (a, "기다리던 머지는 들어갔는데 안 뜬다", ())
    assert x.why == f"기다리던 #{f} 의 머지는 06:00 에 들어갔는데, 그 이슈가 아직 열려 있어 막혀 있다."
    assert (x.act.kind, x.act.dep, x.act.hint) == ("undep", f, "누르면 띄울 차례가 된다")
    tracker.remove_dep(conn, a, f)
    assert stucksheet.launchgate.block(conn, tracker.get(conn, a), by="event") is None


@pytest.mark.parametrize("state,said", [("merged", "기다리던 머지는 들어갔다"), ("failed", "기다리던 머지가 안 옴")])
def test_the_row_after_the_front_is_removed_does_not_unsay_the_landing(conn, state, said):
    a, f = new_issue(conn, "대기"), new_issue(conn, "앞")
    _awaited(conn, a, f, state=state)
    tracker.remove_dep(conn, a, f)
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (f"{_day(-1)}T06:00:00", a))
    (x,) = [x for x in _sheet(conn).me if x.iid == a]
    assert x.why.startswith(said + ".") and x.act.kind == "launch"


@pytest.mark.parametrize("n", [-1, 0])
def test_a_booking_that_the_landed_front_blocks_launches_once_it_is_removed(conn, monkeypatch, n):
    """착지 때 앞날 예약이 있어 안 깼고, 그 예약은 남은 앞 이슈에 막힌다."""
    a, f = _book(conn, new_issue(conn, "예약"), n), _book(conn, new_issue(conn, "앞"), 2)
    _awaited(conn, a, f)
    (x,) = _sheet(conn).me
    assert x.why.startswith(f"{_day(-1)[5:]} 09:30 예약이었지만 안 떴다. " if n else "오늘 09:30 예약이 있다. ")
    assert x.act.hint == ("누르면 10분 안에 뜬다" if n else "누르면 예약대로 09:30 에 뜬다")
    tracker.remove_dep(conn, a, f)
    assert (a in _wakes(conn, monkeypatch)) == bool(n)


def test_the_waiter_over_the_landing_cap_is_mine(conn, monkeypatch):
    """진짜 착지 깨우기 — 한 번에 셋까지만 띄운다. 넷째는 다음 차례에 이어 깨우지만(이슈 #20867) 그때까지 서 있으면 말한다."""
    f = _book(conn, new_issue(conn, "앞"), 1)
    rid = tracker.merge_req_create(conn, f, "i-front", "초록")
    ids = [new_issue(conn, f"대기 {n}") for n in range(batch.PUSH_RESUME_MAX + 1)]
    for i in ids:
        _dep(conn, i, f)
        issues.note_wait_dep(conn, i, f, rid)
        tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=i, detail=str(rid))
        tracker.add_issue_tag(conn, i, batch.WAIT_MERGE_TAG)
    _end(conn, rid, "merged")
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz9999")
    n, said = batch.resume_on_merge(f, "a" * 40, branch="i-front", conn=conn, rid=rid)
    assert n == batch.PUSH_RESUME_MAX and f"#{ids[-1]} 는 태그 유지" in said
    assert _spent(conn) == [ids[-1]]


def test_a_failed_wait_counts_the_request_that_landed_after_it(conn):
    a, f = new_issue(conn, "대기"), new_issue(conn, "앞")
    _awaited(conn, a, f, state="failed")
    assert _spent(conn) == []
    again = tracker.merge_req_create(conn, f, "i-again", "초록")
    assert _spent(conn) == []                                   # 다시 올린 것이 열려 있다 — 그 착지가 깨운다
    _end(conn, again, "merged")
    assert _spent(conn) == [a]


@pytest.mark.parametrize("case", ["open", "fresh", "hand", "other", "next"])
def test_a_wait_that_is_not_spent_makes_no_line(conn, case):
    a, f = new_issue(conn, "대기"), new_issue(conn, "앞")
    if case == "hand":                                             # 사람이 건 선행이다 — 머지가 들어가도 그 이슈가 닫히기를 기다린다
        _dep(conn, a, f)
        _end(conn, tracker.merge_req_create(conn, f, "i-x", "초록"), "merged")
    else:
        _awaited(conn, a, f, state="" if case == "open" else "merged", at="07:10:00" if case == "fresh" else "06:00:00")
    if case == "other":
        _dep(conn, a, new_issue(conn, "또 앞"))
    if case == "next":
        tracker.merge_req_create(conn, f, "i-next", "초록")
    assert _spent(conn) == []


def test_a_landed_wait_stands_on_its_own_and_carries_the_ones_behind(conn):
    """앞 이슈가 늦어 못 뜨는 까닭과 겹치면 끝난 기다림을 말한다. 뒤의 이슈는 이 줄이 센다."""
    w, a, f = _row_of(conn, 0), _row_of(conn, 0), _row_of(conn, 14)
    _awaited(conn, a, f)
    _dep(conn, w, a)
    assert [(x.iid, x.short, x.behind) for x in _sheet(conn).me] == [(a, "기다리던 머지는 들어갔는데 안 뜬다, 뒤로 1건", (w,))]


# ── 격자 — 뜬다고 한 것은 모두 뜬다 ─────────────────────────────────────────

ADDR = "서버 http://192.0.2.7:8080/x"
# 갈래마다 첫째가 밑바탕이다 — 머지에서 졌고 오늘 09:30 예약이 있고 막는 것이 없는 이슈
GRID = {
    "book": ("today", "due", "missed", "later", "woken", "stale", "none", "room",
             "pan-today", "pan-due", "pan-missed", "pan-later", "pan-woken", "pan-next", "pan-row"),
    "why": ("fail", "blocked", "ended", "plain"),
    "mark": ("", *issues.WAIT_TAGS, tracker.NO_LAUNCH_TAG),
    "team": ("", "alice", "bob", "nobody", "ask", "ask-here", "sent", "ran"),
    "body": ("", f"읽을 것 `{GONE}`", ADDR, f"{ADDR} 와 `{GONE}`", "http://localhost:8082/x"),
    "rounds": (0, 1, issues.MAX_AUTO_CHAIN),
    "ask": (False, True),
    "hold": ("", "mine", "pan", "recheck"),
    "ahead": ("", "open", "late", "chain", "booked", "bob", "done", "two"),
    "live": ("", "busy", "quiet", "ask"),
    "state": ("open", "doing"),
}
BASE = {k: v[0] for k, v in GRID.items()}
STAMP = {"today": (0, "09:30"), "due": (0, "07:00"), "missed": (-1, "09:30"), "later": (2, "18:00"), "woken": (-1, "09:30"), "stale": (0, "07:00")}


def _scenes(n):
    """밑바탕에서 두 갈래씩 바꾼 모든 짝과, 모든 갈래를 섞은 `n` 장면(씨앗 고정)."""
    out = [BASE, *({**BASE, a: x} for a in GRID for x in GRID[a][1:])]
    out += [{**BASE, a: x, b: y} for a, b in itertools.combinations(GRID, 2) for x in GRID[a][1:] for y in GRID[b][1:]]
    rnd = random.Random(20795)
    return out + [{k: rnd.choice(v if rnd.random() < .5 else v[:1]) for k, v in GRID.items()} for _ in range(n)]


def _scene(conn, no, c, live):
    """장면 하나를 짓는다 → 이슈 번호. 장면끼리는 걸리지 않아 한 DB 에 함께 선다."""
    kind, pan = c["book"].removeprefix("pan-"), c["book"].startswith("pan-")
    day, hm = STAMP.get(kind, (0, "09:30"))
    when = resvtime.ledger_when(_day(day), hm)
    body = c["body"]
    if pan:
        body += "\n" + _body(*{"next": (f"기다림 {_day(-1)} — 조건", f"기다림 {_day(2)} — 조건"), "row": ("", "", f"기다림 {_day(-1)} — 조건")}.get(
            kind, (f"기다림 {when} — 조건",)))
    tags = ",".join(t for t in ("repo:edge" if c["team"] else "", c["mark"]) if t)
    if c["team"]:
        got, sent = c["team"].startswith("ask"), tracker._SENT_SRCS[0] if c["team"] == "sent" else ("", "")
        i = team_fixture.team_issue(conn, 1000 + no, title=f"장면 {no}", size="S", tags=tags, body=body, src_kind=sent[0], src_detail=sent[1],
                                    assignee={"bob": "bob", "nobody": ""}.get(c["team"], "alice"), created_login="bob" if got or sent[0] else "alice")
        if got:
            conn.execute("INSERT INTO team_ask(issue_id, from_login, to_login, state) VALUES (?,'bob','alice','waiting')", (i,))
        if c["team"] == "ask-here":
            tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=i, detail="1:x")
    else:
        i = new_issue(conn, f"장면 {no}", body=body, tags=tags)
    if (not pan and kind not in ("none", "room")) or kind == "row":
        conn.execute("UPDATE issue SET resv_at=?, resv_woke=? WHERE id=?",
                     (resvtime.stamp(_day(day), hm), "backstop" if kind in ("woken", "stale") else "", i))
    if pan and kind in ("woken", "next"):
        _woke(conn, i, 1, -1, "launched") if kind == "next" else tracker.add_log(conn, i, f"{pan_ledger.WAKE_TAG} 판 1 {_day(-1)} 09:30 — backstop")
    for n in range(c["rounds"] or (c["team"] == "ran") or (c["why"] == "ended")):
        tracker.add_session(conn, i, "t", bg_id=f"{no:05d}{n:03d}")
    if c["live"]:
        bg, sid = f"{no:05d}aaa", f"{no:05d}aaa-1111-4222-8333-444444444444"
        tracker.add_session(conn, i, "t", bg_id=bg, claude_sid=sid)
        group, kind_, status = {"busy": ("work", "working", "busy"), "quiet": ("work", "quiet", "idle"), "ask": ("wait", "ask", "waiting")}[c["live"]]
        live[i] = ({"iid": i, "bg": bg, "sid": sid, "group": group, "kind": kind_, "live": True, "title": "t", "wait_min": 3},
                   {"bg": bg, "sid": sid, "status": status, "busy": status != "idle", "pc": ""})
    elif c["why"] == "ended":
        live[i] = ({"iid": i, "bg": f"{no:05d}{max(c['rounds'], 1) - 1:03d}", "group": "ended", "kind": "next", "live": False, "title": "t", "ended": "done",
                    "job": "done", "ended_at": f"{_day(0)}T06:00:00", "wait_min": 90}, None)
    if c["mark"] in tracker.LINE_TAGS or c["book"] == "room":
        for t in tracker.LINE_TAGS:
            tracker.claim_issue_tag(conn, i, t)
        wake = {"k": 0, "date": "", "cond": "", "room": True} if c["book"] == "room" else {"k": 0, "date": resvtime.stamp(_day(day), hm)}
        assert issues._park_acct(conn, i, "계정 여유가 없다", {"by": "date", "wake": wake})
        if c["mark"] == tracker.WAIT_API_TAG:
            tracker.line_mark(conn, i, tracker.WAIT_API_TAG)
    if c["why"] == "fail":
        _fail(conn, i)
    elif c["why"] == "blocked":
        tracker.add_log(conn, i, "[발사 실패] launch-blocked: 까닭 — 사람 차례")
    if c["ask"]:
        line = f"{tracker.DECISION_PREFIX} 이렇게 갈까 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, i, tracker.add_log(conn, i, line), line)
    if c["hold"] == "recheck":
        conn.execute("UPDATE issue SET archived_until=?, wait_since=? WHERE id=?", (_day(0), _day(-3), i))
    if c["hold"] in ("mine", "pan") or c["state"] != "open":
        conn.execute("UPDATE issue SET state=? WHERE id=?", ("hold" if c["hold"] in ("mine", "pan") else c["state"], i))
    if c["hold"] == "pan":
        tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=i)
    _ahead_of(conn, no, i, c["ahead"])
    conn.commit()
    return i


def _ahead_of(conn, no, i, how):
    """앞 이슈 — 열림, 늦음, 늦은 것 뒤의 오늘 예약, 저절로 풀릴 머지 실패, 동료의 늦은 것, 닫힘, 둘."""
    if not how:
        return
    if how == "bob":
        b = team_fixture.team_issue(conn, 10000 + no, title="동료", size="S", tags="repo:edge", assignee="bob", resv_at=f"{_day(14)}T09:30")
        return _link(conn, i, b)
    b = new_issue(conn, f"앞 {no}")
    _link(conn, i, b)
    if how == "booked":
        _fail(conn, _book(conn, b, 0, "08:30"))
    elif how == "done":
        tracker.update(conn, b, state="done")
    elif how != "open":
        _book(conn, b, 0 if how == "chain" else 14)
        if how != "late":
            _link(conn, b if how == "chain" else i, _row_of(conn, 14) if how == "chain" else new_issue(conn, f"또 앞 {no}"))


@pytest.mark.parametrize("auto,wake,shard", [("1", True, n) for n in range(4)] + [("0", True, 4), ("1", False, 5)])
def test_every_promise_in_the_grid_comes_true(conn, monkeypatch, auto, wake, shard):
    """장면마다 셋을 본다. 뜬다고 했으면 말한 때에 진짜 깨우기가 띄운다(발사만 대역). 목록의 「내 차례」는 줄이나 `behind` 나 결정 수에 빠짐없이
    든다. 한 이슈가 두 번 서지 않는다."""
    team_fixture.joined(conn)
    tracker.setting_set(conn, "launch.team_auto", auto)
    if not wake:
        monkeypatch.setattr(batch, "catalog_off", lambda *a: True)
    pick, live = _scenes(400)[shard % 4::4], {}
    scenes = {_scene(conn, no, c, live): c for no, c in enumerate(pick)}
    _sessions(monkeypatch, *(a for a, _b in live.values()))
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows, **k: [live[i][1]] if i in live and live[i][1] else [])
    monkeypatch.setattr(batch, "_post_to_live", lambda *a: ("delivered", "b", ""))
    s = _sheet(conn)
    rows = {x.iid: x for x in (*s.me, *s.auto)}
    # 다. 한 번만 선다
    assert len(rows) == len(s.me) + len(s.auto) and not [(i, b) for i, x in rows.items() for b in x.behind if b in rows]
    # 나. 빠뜨리지 않는다 — 세션이 이미 고치는 것만 없다
    mine = {r["iid"]: r for r in stucksheet._rows(conn, NOW)[0]["me"]}
    asks = {i for i, r in mine.items() if stucksheet.issuegroup.kind_of(r) == "dec"}
    held = {i for i in mine if i in live and live[i][1] and i not in rows}
    assert all(scenes[i]["live"] != "ask" for i in held)
    assert mine.keys() - rows.keys() - {b for x in rows.values() for b in x.behind} - asks - held == set()
    assert s.asks >= len(asks)
    # 가. 말대로 한다 — 앞 이슈가 닫히면 뜬다는 줄은 그 앞 이슈를 닫고, 빼면 뜬다는 줄은 뺀다
    due = {}
    for i, x in rows.items():
        if x in s.me:
            assert not re.search(r"(?<!안 )(?:뜬다|띄운다|깨운다)|떠서|지금 할 일은", f"{x.why} {x.short}"), (scenes.get(i), x)
        hint = x.act.hint if x.act.kind == "undep" else ""
        if x in s.auto or "뜬다" in hint:
            at = stucksheet.reserve.stamp(stucksheet.reserve.of(conn, tracker.get(conn, i), _day(0)))
            soon = at <= f"{_day(0)}T07:30"
            said = x.why if x in s.auto else hint
            assert ("10분 안에" in said or " 뒤에" not in said and "닫히면" in said) if soon else (at[5:10] if at.endswith("08:00") else at[11:]) in said, x
            due[i] = f"{_day(0)}T07:40" if soon else at
        if "뜬다" in hint:
            assert tracker.remove_dep(conn, i, x.act.dep) is not False
        elif x in s.auto and "닫히면" in x.why:
            for d in re.findall(r"#(\d+)", x.why):
                conn.execute("UPDATE issue SET state='done' WHERE id=?", (d,))
    conn.commit()
    silent = {i for i, x in rows.items() if i not in due and "예약이 있지만" in x.why and " 안 뜬다" in x.why}
    got = {}
    for tick in (f"{_day(0)}T07:40", f"{_day(0)}T08:30", f"{_day(0)}T09:30", f"{_day(2)}T08:00", f"{_day(2)}T18:00"):
        def launch(c, iid, last, **k):          # 시작 전 점검은 이 안의 일이다 — 파일이 없거나 재 보지 않은 주소가 있으면 막힌 것으로 친다
            if any(x in tracker.get(c, iid)["body"] for x in (GONE, "192.0.2.7")):
                return "launch-blocked: 프리플라이트 실패"
            got.setdefault(iid, tick)
            return "launched · zzzz9999"
        monkeypatch.setattr(issues, "_auto_launch", launch)
        if wake:
            batch._wake_pass(conn, f"{tick}:00")
    wrong = {i: (at, got.get(i), scenes.get(i), rows[i]) for i, at in due.items() if got.get(i) != at}
    assert not wrong, list(wrong.items())[:3]
    assert not silent & got.keys(), [(scenes[i], rows[i]) for i in silent & got.keys()][:3]
    marked = {i for i in got if batch._acct_parked(tracker.get(conn, i))}
    assert got.keys() & rows.keys() - due.keys() <= marked                        # 계정 여유에 맡긴 것 말고는 뜰 것을 모른다고 하지도 않는다
    assert bool(due) == wake                                                      # 헛돌지 않는다
