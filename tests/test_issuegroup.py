"""이슈 목록의 묶음 판정(이슈 #20762, 설계 2절과 시안 decisions.md 3·7절) — 어디에 서나, 첫 칸, 사실 한 토막, 차례.

행은 손으로 짓지 않고 `flow.rows` 가 재료에서 지은 것을 쓴다 — 묶음이 읽는 `grp` 가 실제 행에 실리는지까지 함께 잰다."""
import datetime as dt

import pytest

import flow
import issuegroup as ig
import merge_queue
import reserve
from test_flow import NOW, _ago_iso, _done_round, _fact, _issue, _req, _rows, _sess, _stopped_round, _turn_done
from test_flow_limit import _lim, _ls
from test_flow_turn import _t, _turn


@pytest.fixture(autouse=True)
def _no_git(monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)


def _i(iid=1, state="doing", *, turn=None, **kw):
    """이슈 하나 — 만든 지 사흘이고, 갈래를 주면 `chain_state.kind_of` 의 답처럼 싣는다."""
    more = {k: kw.pop(k) for k in ("prio", "due", "created", "updated", "pinned", "pin_rank", "archived_until", "_rc", "_recv") if k in kw}
    row = _issue(iid, state, **kw)
    if turn is not None:
        row["_turn"] = turn
    return dict({"created": _ago_iso(days=3), "updated": _ago_iso(days=2)}, **row, **more)


def _one(issues, sess=(), merges=(), dcounts=None, *, ran=0, **kw):
    kw.setdefault("sessions", {i["id"]: (ran, "") for i in issues})
    (r,) = [r for r in _rows(issues, sess, merges, dcounts, **kw) if r["iid"] == 1]
    return r


def _say(r):
    """(묶음, 첫 칸, 사실, 색)."""
    g = ig.group_of(r)
    return g, ig.when(r, g, NOW).text, *ig.fact(r, g)


def _resv(day, hm="08:00", *, left=None, **kw):
    t = _turn("resv", f"예약 {day}", **kw)
    return dict(t, resv=reserve.Resv(day, "조건", 6, 7, 1, False, "", hm), left=left or {"failed": None, "wait": []})


def _past(day, hm):
    return dict(_turn("past", "지난 예약"), resv=reserve.Resv(day, "조건", 6, 7, 1, True, "", hm))


ASKED = {1: {"ask": _ago_iso(days=3, hours=2), "put": ""}}
PUT = {1: {"ask": "", "put": "2026-10-02T09:00:00"}}


# ── 내 차례 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind,text", [("ask", "물음에 답"), ("card", "물음에 답"), ("perm", "권한 요청"), ("held", "글 승인")])
def test_a_session_that_waits_for_me_is_my_turn(kind, text):
    r = _one([_i()], [_sess(1, "wait", kind, wait_min=125)], ran=1)
    assert _say(r) == ("me", "2시간째", text, "warn")


def test_an_open_decision_counts_from_the_oldest_one_not_put_off():
    r = _one([_i()], dcounts={1: 3}, pending={1: 2}, dec_times={1: {"ask": _ago_iso(days=3, hours=2), "put": _ago_iso(days=9)}}, ran=1)
    assert _say(r) == ("me", "3일째", "답할 결정 2건", "warn") and ig.kind_of(r) == "dec"


def test_a_merge_failure_nobody_repairs_is_my_turn():
    r = _one([_i()], merges=[_req(7, 1, "failed", updated=_ago_iso(minutes=22))], ran=1)
    assert _say(r) == ("me", "22분째", "머지 실패", "bad") and ig.kind_of(r) == "mq"


def test_a_put_off_decision_does_not_hide_a_merge_failure():
    """행 동작은 「답하기」라 `other` 가 결정이지만 까닭은 머지다 — 결정 화면의 「답할 것」에는 없는 행이다."""
    r = _one([_i()], merges=[_req(7, 1, "failed", updated=_ago_iso(minutes=22))], dcounts={1: 1}, pending={}, dec_times=PUT, ran=1)
    assert _say(r)[:3] == ("me", "22분째", "머지 실패") and ig.kind_of(r) == "mq"


def test_a_merge_waiting_for_approval_is_my_turn():
    r = _one([_i()], merges=[_req(7, 1, "waiting", updated=_ago_iso(minutes=5))], ran=1)
    assert _say(r) == ("me", "5분째", "승인 대기", "warn") and ig.kind_of(r) == "mq"


@pytest.mark.parametrize("turn,when,text,tone", [
    (_turn("broken", "띄울 차례", "회차가 끊김", code="B3", at=_ago_iso(days=2)), "2일째", "다시 띄울 차례", "warn"),
    (_turn("broken", "띄울 차례", "회차가 끊김", code="B3", at=_ago_iso(days=9)), "9일째", "다시 띄울 차례", "warn"),     # 사슬이 끊김이라 한 것은 안 접는다
    (_turn("broken", "띄울 차례", "자동 발사가 막힘", code="B1", at=_ago_iso(hours=3)), "3시간째", "자동 발사가 막힘", "bad"),
    (_turn("broken", "닫을지 정할 차례", "머지됨 10-10", code="B2", at=_ago_iso(days=4)), "4일째", "닫을지 정할 차례", "warn"),
    (_turn("broken", "띄울 차례", "기다리던 머지가 안 옴 · #9 머지 실패", code="B4", at=_ago_iso(days=1)), "1일째", "기다리던 머지가 안 옴", "warn"),
    (_past("2026-10-13", "09:00"), "1일째", "예약 시각이 지났다", "warn"),
    (_turn("close", "닫을 차례", "3판 모두 끝남"), "2일째", "닫을 차례", "warn")])
@pytest.mark.parametrize("state", ["doing", "hold"])
def test_every_turn_that_is_mine_says_why_and_since_when(turn, when, text, tone, state):
    r = _one([_i(state=state, turn=turn)], ran=2)
    assert _say(r) == ("me", when, text, tone) and ig.kind_of(r) == "issue"


def test_a_round_that_ended_is_my_turn_with_or_without_followups():
    """#2669 — 열린 이슈의 회차가 끝났으면 끝남 탭이 아니라 내 차례다."""
    r = _one([_i(turn=_turn("idle", "띄울 차례", "8회차 끝남", ran=8))], [_done_round(1, job_at=_ago_iso(days=2, hours=4))], ran=8)
    assert r["bucket"] == "done" and r["layer"] == "round"                  # bucket 의 뜻은 그대로다
    assert _say(r) == ("me", "2일째", "다시 띄울 차례", "warn")


def test_an_ended_round_waiting_for_another_issue_is_reserved():
    """앞 이슈가 안 끝나면 발사 문이 안 띄운다 — 「다시 띄울 차례」라고 하면 거짓이다."""
    r = _one([_i()], [_done_round(1)], blockers={1: [9]}, ran=1)
    assert _say(r) == ("resv", "때 모름", "#9 가 닫히면", "")


def test_a_received_request_and_a_due_recheck_are_my_turn():
    assert _say(_one([_i(state="open", _recv="kim")])) == ("me", "3일째", "받은 요청", "warn")
    rc = {"at": "2026-10-12", "since": "2026-09-30", "note": "답 확인", "late": 2, "days": 14}
    for sess in ([], [_sess(1, "work", "working")]):
        r = _one([_i(_rc=rc)], sess, ran=1)
        assert r["rc_only"] and _say(r) == ("me", "14일째", "챙길 차례", "warn") and ig.kind_of(r) == "issue"


def test_a_human_limit_is_my_turn():
    r = _one([_i()], [_ls(1, _lim("human", "login", wake_at=None))], ran=1)
    assert _say(r) == ("me", "40분째", "계정에 다시 로그인", "bad")


# ── 처리 중 ──────────────────────────────────────────────────────────────────

def test_a_running_session_stands_with_the_time_since_it_was_launched():
    r = _one([_i()], [_sess(1, "work", "working", start=_ago_iso(minutes=3))], ran=1)
    assert _say(r) == ("run", "3분째", "", "")
    r["stage"] = {"name": "구현"}
    assert ig.fact(r, "run").text == ig.step_of(r) == "구현"


def test_a_running_session_with_an_open_decision_stays_running():
    """결정은 세션이 일하면서도 열려 있다 — 세션 목록은 그 행을 「결정」으로 부르지만 결정이 없었다면의 판정(`under`)이 일하는 중이다."""
    work = dict(_sess(1, "wait", "decision", wait_min=9, start=_ago_iso(hours=2)), under=["work", "working"])
    r = _one([_i()], [work], dcounts={1: 1}, pending={1: 1}, dec_times=ASKED, ran=1)
    assert _say(r) == ("run", "2시간째", "답할 결정 1건", "warn")
    quiet = dict(work, under=["work", "quiet"])                              # 턴이 끝나 조용한 세션은 그 답을 기다린다
    assert _say(_one([_i()], [quiet], dcounts={1: 1}, pending={1: 1}, dec_times=ASKED, ran=1))[0] == "me"


def test_a_merge_gate_and_a_repair_are_running():
    r = _one([_i()], merges=[_req(7, 1, "running", updated=_ago_iso(minutes=8))], ran=1)
    assert _say(r) == ("run", "8분째", "머지 검사 중", "")
    fix = dict(_sess(1, "work", "working", start=_ago_iso(minutes=4)), origin="repair", label=merge_queue._repair_label(7)[0] + "x")
    r = _one([_i()], [fix], [_req(7, 1, "failed")], ran=2)
    assert r["bucket"] == "me" and _say(r) == ("run", "4분째", "머지 실패를 고치는 중", "")


def test_a_list_still_being_collected_says_so():
    r = _one([_i()], sess_pending=True, ran=1)
    assert _say(r) == ("run", "확인 중", "", "")
    r = _one([_i()], [dict(_sess(1, "work", "working"), pc="w1", lost=True, pc_note="n", pc_short="s")], ran=1)
    assert _say(r) == ("run", "모름", "PC w1 이 안 닿는다", "warn")


# ── 예약의 「언제」 표(decisions.md 7절) ─────────────────────────────────────

@pytest.mark.parametrize("day,hm,when,parts", [
    ("2026-10-14", "19:30", "19:30", ("", "19:30")), ("2026-10-14", "08:00", "08:00", ("", "08:00")),
    ("2026-10-15", "09:30", "내일 09:30", ("내일", "09:30")), ("2026-10-15", "08:00", "내일 08:00", ("내일", "08:00")),
    ("2026-10-30", "19:00", "10-30 19:00", ("10-30", "19:00")),
    ("2026-10-30", "08:00", "10-30", ("10-30", ""))])                         # 시각을 안 적은 예약은 날짜만
def test_a_reservation_says_its_time(day, hm, when, parts):
    r = _one([_i(turn=_resv(day, hm))], ran=1)
    assert _say(r) == ("resv", when, "", "") and tuple(ig.when(r, "resv", NOW)[1:3]) == parts


@pytest.mark.parametrize("left,text,tone", [
    ({"failed": None, "wait": [("issue", 20717, 0)]}, "#20717 이 닫히면 바로", ""),
    ({"failed": None, "wait": [("issue", 9, 0), ("issue", 8, 0)]}, "#9 외 1건이 닫히면 바로", ""),
    ({"failed": None, "wait": [("issue", 9, 3)]}, "#9 판 3 이 착지하면 바로", ""),
    ({"failed": None, "wait": [("merge", 9, 0)]}, "큐 9 가 머지되면 바로", ""),
    ({"failed": ("merge", 9, 0), "wait": []}, "큐 9 머지 실패", "warn")])
def test_a_reservation_with_a_condition_says_both(left, text, tone):
    assert _say(_one([_i(turn=_resv("2026-10-14", "19:00", left=left))], ran=1)) == ("resv", "19:00", text, tone)


def test_a_reservation_the_gate_will_refuse_says_what_it_needs():
    """때가 와도 자동 발사 문이 거절하는 셋 — 앞 이슈가 안 끝났다, 밀어 둔 결정이 있다, 팀 이슈의 담당이 비었다."""
    dated = _resv("2026-10-15", "09:00")
    for extra, text in (({"deps": [7]}, "#7 이 닫혀야 뜬다"), ({"deps": [7, 8, 9]}, "#7 외 2건이 닫혀야 뜬다"),
                        ({"put_n": 2}, "답 2건 미룸"), ({"unassigned": True}, "담당이 비어 안 뜸")):
        r = _one([_i(turn=dated)], ran=1)
        r["grp"].update(extra)
        assert ig.group_of(r) == "resv" and ig.when(r, "resv", NOW).text == "내일 09:00" and ig.fact(r, "resv").text == text, extra
    r = _one([_i(tags="wait:push", turn=_turn("wait", "예약", wait={"tag": "wait:push", "ids": []}, unassigned=True))], [_done_round(1)], ran=1)
    assert _say(r) == ("resv", "때 모름", "담당이 비어 안 뜸", "warn")


def test_a_session_whose_registry_could_not_be_read_does_not_say_how_long():
    r = _one([_i()], [_sess(1, "work", "working")], ran=1)
    r["grp"]["group"] = "unknown"
    assert ig.group_of(r) == "run" and ig.when(r, "run", NOW).text == "모름"


@pytest.mark.parametrize("tag,ids,text", [
    ("wait:merge", [9], "#9 가 머지되면"), ("wait:merge", [9, 10], "#9 외 1건이 머지되면"), ("wait:merge", [], "머지되면"),
    ("wait:push", [], "다음 push 뒤"), ("wait:slot", [], "자리가 나면"), ("wait:acct", [], "계정 여유가 돌아오면"),
    ("wait:pc", [], "다른 PC 가 이어지면")])
def test_an_event_reservation_does_not_know_when(tag, ids, text):
    r = _one([_i(tags=tag, turn=_turn("wait", "예약", wait={"tag": tag, "ids": ids}))], [_done_round(1)], ran=1)
    assert _say(r) == ("resv", "때 모름", text, "")


def test_own_merge_and_a_date_together():
    turn = dict(_resv("2026-10-15", "09:00"), kind="wait", wait={"tag": "wait:merge", "ids": []})
    assert _say(_one([_i(tags="wait:merge", turn=turn)], ran=1)) == ("resv", "내일 09:00", "머지되면 바로", "")


def test_a_merge_in_line_is_soon_and_says_its_place():
    merges = [_req(5, 8, "approved", branch="x"), _req(7, 1, "approved"), dict(_req(6, 9, "approved", branch="y"), repo="other")]
    assert _say(_one([_i()], merges=merges, ran=1)) == ("resv", "곧", "머지 차례 2번째", "")
    done = _one([_i(state="done", done_at=_ago_iso(hours=1))], merges=merges, ran=1)       # 올리고 닫은 이슈도 줄에 서 있는 동안은 예약이다
    assert _say(done)[:3] == ("resv", "곧", "머지 차례 2번째")


def test_an_account_limit_says_when_it_clears():
    at = (NOW + dt.timedelta(hours=9)).timestamp()
    assert _say(_one([_i()], [_ls(1, _lim(wake_at=at))], ran=1)) == ("resv", "내일 00:00", "계정 한도가 풀리면", "")
    assert _say(_one([_i()], [_ls(1, _lim(soon=True))], ran=1))[1] == "곧"
    assert _say(_one([_i()], [_ls(1, _lim())], ran=1))[1] == "때 모름"
    assert _say(_one([_i()], [_ls(1, _lim(why="login"))], ran=1))[2] == "계정이 바뀌면"


def test_a_quiet_session_whose_rest_is_a_reservation_is_reserved():
    turn = dict(_resv("2026-10-15", "09:00"), kind="run")
    assert _say(_one([_i(turn=turn)], [_turn_done(1)], ran=1))[:2] == ("resv", "내일 09:00")
    assert _say(_one([_i(turn=turn)], [_sess(1, "work", "working")], ran=1))[0] == "run"


# ── 미룬 결정 — 돌거나 예약이 있으면 그 묶음, 둘 다 없으면 미뤄 둔 것 ────────

def _put(issue, sess=(), merges=(), **kw):
    return _one([issue], sess, merges, {1: 1}, pending={}, dec_times=PUT, ran=1, **kw)


def test_a_put_off_decision_folds_only_when_nothing_else_moves():
    ask = _turn("ask", "결정 기다림")
    assert _say(_put(_i(turn=ask))) == ("later", "10-02", "답 1건 미룸", "")
    assert _say(_put(_i(turn=ask), [_done_round(1)]))[0] == "later"            # 회차가 끝난 것보다 사람이 미룬 것이 앞이다
    cut = dict(_sess(1, "wait", "decision", wait_min=9), live=False, under=["wait", "relaunch"])
    assert _say(_put(_i(turn=ask), [cut]))[0] == "later"
    booked = dict(_resv("2026-10-15", "09:00"), kind="ask")                    # 결정이 열려 있으면 갈래는 ask 지만 예약은 그대로 있다
    assert _say(_put(_i(turn=booked)))[:2] == ("resv", "내일 09:00")
    r = _put(_i(turn=ask), merges=[_req(7, 1, "approved")])
    assert r["bucket"] == "me" and r["lead"] == "wait" and _say(r)[:3] == ("resv", "곧", "머지 차례 1번째")
    assert _say(_put(_i(turn=ask), merges=[_req(7, 1, "running")]))[0] == "run"
    live = dict(_sess(1, "wait", "decision", wait_min=9), under=["work", "quiet"])
    assert _say(_put(_i(turn=ask), [live]))[0] == "run"
    asks = dict(_sess(1, "wait", "decision", wait_min=9), under=["wait", "ask"])
    assert _say(_put(_i(turn=ask), [asks]))[:3] == ("me", "9분째", "물음에 답")


# ── 미뤄 둔 것 · 시작 전 ─────────────────────────────────────────────────────

def test_held_stopped_and_old_rounds_fold():
    held = _turn("held", "보류")
    assert _say(_one([_i(state="hold", turn=held)], ran=1)) == ("later", "10-12", "보류", "")
    assert _say(_one([_i(state="hold", turn=held)]))[0] == "later"              # 띄운 적 없어도 사람이 세운 것이다
    assert _say(_one([_i()], [_stopped_round(1)], ran=1)) == ("later", "10-09", "세워 둠", "")
    assert _say(_one([_i()], [_done_round(1, job_at=_ago_iso(days=8))], ran=1)) == ("later", "10-06", "7일 넘게 멈춤", "")
    cut = _sess(1, "wait", "relaunch", wait_min=8 * 1440)
    assert _say(_one([_i()], [cut], ran=1)) == ("later", "10-06", "7일 넘게 멈춤", "")
    assert _say(_one([_i()], [dict(cut, wait_min=2 * 1440)], ran=1))[:3] == ("me", "2일째", "다시 띄울 차례")


@pytest.mark.parametrize("more,text", [({}, ""), ({"prio": "high", "due": "2026-10-20"}, "급함"), ({"due": "2026-10-20"}, "마감 10-20")])
def test_an_issue_never_launched_has_not_started(more, text):
    assert _say(_one([_i(state="open", **more)])) == ("fresh", "3일째", text, "")


def test_blocked_registered_only_and_new_issues_have_not_started():
    assert _say(_one([_i(state="open")], blockers={1: [2669]}))[2] == "#2669 뒤에"
    only = _turn("held", "사람이 띄울 판", mine=False)                          # 「등록만」 — 사람이 띄운다고 적었지만 내 차례로 부르지 않는 것
    assert _say(_one([_i(state="open", turn=only, tags="hold:no-launch")]))[:3] == ("fresh", "3일째", "")
    assert _say(_one([_i(state="open", created=_ago_iso(hours=5))]))[1] == "5시간째"
    assert _say(_one([_i(state="open", created=_ago_iso(seconds=20))]))[1] == "방금"


def test_an_issue_that_ran_and_stopped_for_no_reason_is_not_folded():
    assert _say(_one([_i()], ran=3))[0] == "fresh"
    assert _say(_one([_i()], [_done_round(1)], ran=3, blockers={1: [9]}))[:3] == ("resv", "때 모름", "#9 가 닫히면")


# ── 끝남 ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ago,when", [({"hours": 2}, "13:00"), ({"hours": 20}, "어제 19:00"), ({"days": 3}, "10-11 15:00")])
def test_a_closed_issue_is_done(ago, when):
    r = _one([_i(state="done", done_at=_ago_iso(**ago))], ran=1)
    assert _say(r) == ("done", when, "", "")
    r["unseen"] = [1]
    assert ig.fact(r, "done").text == "안 본 리포트"


def test_a_closed_issue_that_runs_or_asks_stands_where_it_moves():
    closed = _i(state="done", done_at=_ago_iso(hours=1))
    assert _say(_one([closed], [_sess(1, "work", "working")], ran=1))[0] == "run"
    assert _say(_one([closed], dcounts={1: 1}, pending={1: 1}, dec_times=ASKED, ran=1))[0] == "me"
    assert _say(_one([closed], dcounts={1: 1}, pending={}, dec_times=PUT, ran=1))[0] == "later"
    assert _say(_one([closed], blockers={1: [9]}, ran=1))[0] == "done"


def test_a_closed_issue_whose_work_is_left_is_done_and_in_the_tail():
    """「일 아직」 행의 `bucket` 은 막는 이슈의 묶음으로 덮인다 — 그것을 읽으면 닫힌 이슈가 예약이나 내 차례에 선다."""
    issues = [_i(state="done", done_at=_ago_iso(days=2)), _i(2, turn=_resv("2026-10-15", "09:00"))]
    work = {"first": 1, "first_state": "done", "first_closed": _ago_iso(days=2), "end": "", "start": _ago_iso(days=3), "blocking": [2], "size": 2,
            "left": []}
    got = _rows(issues, sessions={1: (1, ""), 2: (1, "")}, works={1: work})
    out = ig.split(got, NOW)
    (r,) = [r for r in got if r["iid"] == 1]
    assert r["work_wait"] and r["bucket"] == "resv"
    assert [[x["iid"] for x in out[k]] for k in ("resv", "done", "tail")] == [[2], [1], [1]]
    assert ig.fact(r, "tail").text == "#2 가 남았다"


# ── 이슈 없는 세션, 남의 몫 ──────────────────────────────────────────────────

def test_free_sessions():
    rows_ = _rows([], [_sess(None, "wait", "ask", bg="a" * 8, wait_min=5), _sess(None, "work", "working", bg="b" * 8, start=""),
                       _sess(None, "ended", "rest", bg="c" * 8)])
    by = {r["bg8"][:1]: r for r in rows_}
    assert _say(by["a"]) == ("me", "5분째", "물음에 답", "warn") and _say(by["b"])[:2] == ("run", "모름")
    assert ig.group_of(by["c"]) == "done" and not ig.stands(by["c"], "work")
    began = _rows([], [dict(_sess(None, "work", "working", start=""), began=_ago_iso(minutes=7))])[0]
    assert _say(began)[1] == "7분째"


def test_someone_elses_turn_is_not_mine():
    """보는 사람을 주는 호출(개인 관제소에는 없다)에서 남이 답할 것은 내 손을 안 거치고 넘어간다 — 때 모르는 예약이다."""
    for sess, merges, dc in (([], [], {1: 1}), ([_done_round(1)], [], {}), ([], [_req(7, 1, "failed")], {})):
        r = _one([_i()], sess, merges, dc, viewer=2, sess_users={1: (5, 3)}, ran=1)
        assert _say(r) == ("resv", "때 모름", "남이 할 차례", ""), (sess, merges, dc)
    fresh = _one([dict(_i(state="open"), owner_user=3)], viewer=2)
    assert _say(fresh)[0] == "fresh"


# ── 닿지 않는 PC ─────────────────────────────────────────────────────────────

def _lost(r, kind, at="", pc="w1", heard=2400):
    r["lostpc"] = {"pc": pc, "iid": r["iid"], "f": {"heard": heard}, "plan": {"kind": kind, "at": at}, "slot": True}
    return r


def test_a_lost_pc_to_choose_for_stands_once_and_the_rest_wait():
    rows_ = _rows([_i(n) for n in (1, 2, 3, 4)], [_sess(n, "work", "working", bg=str(n) * 8) for n in (1, 2, 3, 4)])
    by = {r["iid"]: r for r in rows_}
    for n, kind, at in ((1, "ask", ""), (2, "ask", ""), (3, "soon", "15:40 에"), (4, "wait", "")):
        _lost(by[n], kind, at)
    out = ig.split(rows_, NOW)
    (pc,) = out["me"]
    assert (pc["title"], pc["pc"], [r["iid"] for r in pc["rows"]]) == ("PC w1 이 안 닿는다", "w1", [1, 2])
    assert _say(pc) == ("me", "40분째", "이슈 2건을 옮길지 고른다", "bad") and ig.kind_of(pc) == "issue"
    assert [r["iid"] for r in out["resv"]] == [3, 4] and out["run"] == []
    assert _say(by[3])[1:3] == ("15:40", "다른 PC 로 옮긴다") and _say(by[4])[1:3] == ("때 모름", "PC w1 이 이어지면")


def test_a_stopped_lane_is_a_merge_line_in_my_turn():
    out = ig.split([ig.halt_row("aa", "관제소", _ago_iso(minutes=12))], NOW)
    assert _say(out["me"][0]) == ("me", "12분째", "다시 돌려야 이어진다", "bad") and ig.kind_of(out["me"][0]) == "mq"


# ── 차례 ─────────────────────────────────────────────────────────────────────

def _ids(out, k):
    return [r["iid"] for r in out[k]]


def test_order_inside_each_group():
    issues = [_i(1, turn=_turn("close", "닫을 차례"), updated=_ago_iso(days=1)), _i(2), _i(3, turn=_turn("close", "닫을 차례"), updated=_ago_iso(hours=1), pinned=1, pin_rank=2),
              _i(4), _i(5),
              _i(10, turn=_resv("2026-10-15", "09:00"), pinned=1), _i(11, turn=_resv("2026-10-14", "19:00")), _i(12),
              _i(13, turn=_turn("wait", "예약", wait={"tag": "wait:push", "ids": []})), _i(14, turn=_resv("2026-10-15")),
              _i(20, "open", created=_ago_iso(days=9)), _i(21, "open", due="2026-11-01"), _i(22, "open", due="2026-10-20"), _i(23, "open", prio="high"),
              _i(24, "open", created=_ago_iso(days=30)), _i(25, "open", created=_ago_iso(days=2)), _i(26, "open", created=_ago_iso(days=1), pinned=1)]
    sess = [_sess(2, "wait", "ask", bg="2" * 8, wait_min=600), _sess(4, "work", "working", bg="4" * 8, start=_ago_iso(minutes=5)),
            _sess(5, "work", "working", bg="5" * 8, start=_ago_iso(hours=5))]
    out = ig.split(_rows(issues, sess, [_req(7, 12, "approved")], blockers={24: [9]}), NOW)
    assert _ids(out, "me") == [3, 1, 2]                          # 고정이 먼저, 그 뒤 오래 기다린 것
    assert _ids(out, "run") == [5, 4]                            # 먼저 시작한 것
    assert _ids(out, "resv") == [12, 11, 14, 10, 13]             # 곧, 시각 순(고정해도 자리가 안 바뀐다), 때 모름
    assert _ids(out, "fresh") == [26, 23, 22, 21, 20, 25, 24]    # 고정, 급함, 이른 마감, 오래된 것, 막힌 것은 끝


def test_a_pinned_closed_issue_says_when_it_closed_and_not_its_follow_up():
    r = _one([_i(state="done", done_at="2026-10-12T11:16:00", pinned=1)])
    r["done_at"] = "2026-10-13T08:42:00"          # 사슬에서 마지막으로 닫힌 때(하위 이슈)
    assert ig.when(r, "pins", NOW).text == "10-12 11:16" and ig.when(r, "tail", NOW).text == "10-12 11:16"
    assert ig.when(r, "done", NOW).text == "어제 08:42"


def test_done_is_the_close_order_and_pins_stand_twice():
    issues = [_i(n, "done", done_at=_ago_iso(hours=h), pinned=p) for n, h, p in ((1, 30, 1), (2, 1, 0), (3, 5, 0))]
    out = ig.split(_rows(issues), NOW)
    assert _ids(out, "done") == [2, 3, 1] and _ids(out, "pins") == [1] and out["tail"] == []


def test_repair_issues_stand_only_among_the_done():
    import tracker
    rows_ = _rows([_i(1, "done", done_at=_ago_iso(hours=1), tags=tracker.REPAIR_TAG), _i(2, "open", tags=tracker.REPAIR_TAG), _i(3, "open")])
    assert {r["iid"]: ig.stands(r, flow.tab_key(r)) for r in rows_} == {1: True, 2: False, 3: True}


# ── 메뉴 수와 같은 묶음 ──────────────────────────────────────────────────────

def _code(k, word):
    w = {"k": k, "rid": 7, "label": "관제소", "fix": "deploy", "det": "복사 전에 멈춤"}
    return {"k": k, "word": word, "det": "복사 전에 멈춤", "items": [w], "worst": w, "none": False}


def _stage(iid, code):
    return {"tags": [], "pans": [], "reqs": [dict(_req(7, iid, "merged"), pan=0, detail="", issue_id=iid)], "docs": set(), "folder": None,
            "accept": False, "other": False, "code": code}


CASES = {
    "안 띄움": lambda: ([_i()], [], [], {}), "막힘": lambda: ([_i()], [], [], {"blockers": {1: [9]}}),
    "회차 끝": lambda: ([_i()], [_done_round(1)], [], {}), "오래된 회차 끝": lambda: ([_i()], [_done_round(1, job_at=_ago_iso(days=9))], [], {}),
    "세움": lambda: ([_i()], [_stopped_round(1)], [], {}), "도는 중": lambda: ([_i()], [_sess(1, "work", "working")], [], {}),
    "예약": lambda: ([_i(turn=_resv("2026-10-15"))], [], [], {}), "보류": lambda: ([_i(state="hold", turn=_turn("held", "보류"))], [], [], {}),
    "머지 차례": lambda: ([_i()], [], [_req(8, 1, "approved")], {}), "게이트": lambda: ([_i()], [], [_req(8, 1, "running")], {}),
    "머지 실패": lambda: ([_i()], [], [_req(8, 1, "failed")], {}), "닫힘": lambda: ([_i(state="done", done_at=_ago_iso(hours=1))], [], [], {}),
    "미룬 결정": lambda: ([_i()], [], [], {"dcounts": {1: 1}, "pending": {}}), "결정": lambda: ([_i()], [], [], {"dcounts": {1: 1}})}


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("ran", [0, 2])
@pytest.mark.parametrize("k,word", [("fail", "배포 실패"), ("run", "배포 중"), ("wait", "배포 전"), ("ok", "배포됨")])
def test_the_group_does_not_change_when_stage_and_report_material_is_added(name, ran, k, word):
    """메뉴 수(`menucount.issue_count`)는 단계와 리포트 재료 없이 행을 짓는다. 묶음은 배포 실패만 다르다(받아들인 맞바꿈)."""
    issues, sess, merges, kw = CASES[name]()
    thin = _one(issues, sess, merges, ran=ran, **kw)
    issues, sess, merges, kw = CASES[name]()
    full = _one(issues, sess, merges, ran=ran, stages={1: _stage(1, _code(k, word))}, followups={1: [(5, "부모 연결")]},
                ffacts={1: _fact(1, issues[0]["state"], sess_n=ran, rep_n=2), 5: _fact(5)}, team=set(), **kw)
    full["unseen"] = [1]
    a, b = ((ig.group_of(r), ig.kind_of(r)) for r in (thin, full))
    if full["grp"]["ship"]:
        assert k == "fail" and b == ("me", "issue") and ig.fact(full, "me") == ("배포 실패", "bad")
    else:
        assert a == b


def test_the_deploy_failure_case_is_really_reached():
    r = _one([_i()], ran=2, stages={1: _stage(1, _code("fail", "배포 실패"))}, merges=[_req(7, 1, "merged")])
    assert r["grp"]["ship"] and _say(r)[2:] == ("배포 실패", "bad") and ig.group_of(_one([_i()], ran=2, merges=[_req(7, 1, "merged")])) == "fresh"
