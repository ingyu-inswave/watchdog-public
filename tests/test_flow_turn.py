"""예약·지난 예약·닫을 차례·끊김이 작업 흐름 행에 서는 자리(이슈 #20018, 설계 3절 · 판 1 작업 4).

`_row_for_issue` 는 순수하게 표시 이슈 dict 에 실린 갈래(`_turn`, `chain_state.kind_of` 결과)만 읽는다. 갈래를 싣는 것은
`flow.collect`·`flow.one` 이고, 산 세션은 이미 모은 세션 목록 행에서 읽는다(등록부를 다시 부르지 않는다)."""
import datetime as dt

import pytest

import flow
import flow_view as fv
import pan_ledger
import reserve
import sessguard
import sessionlist
import tracker
from test_flow import (NOW, _by, _closed, _done_round, _fact, _issue, _one, _req, _rows, _sess, _stopped_round,
                       _turn_done, _with_fups)


def _turn(kind, word, short="", *, code="", at="2026-10-10T09:00:00", day="2026-10-20", **kw):
    """`chain_state.kind_of` 결과의 모양 — 흐름이 읽는 열쇠만."""
    resv = reserve.Resv(day, "조건", 6, 7, 1, kind == "past", short) if kind in ("resv", "past") else None
    return {"kind": kind, "word": word, "short": short, "why": "", "miss": "", "resv": resv,
            "broken": {"code": code, "at": at, "why": "", "miss": ""} if code else None, **kw}


RESV = _turn("resv", "예약 10-20", "뜨면 먼저: 조건")
PAST = _turn("past", "지난 예약 10-10", "그날 안 떴다", day="2026-10-10")
CLOSE = _turn("close", "닫을 차례", "3판 모두 끝남")
B1 = _turn("broken", "띄울 차례", "자동 발사가 막힘", code="B1")
B2 = _turn("broken", "닫을지 정할 차례", "머지됨 10-10", code="B2")
WAIT = _turn("wait", "예약 · #9 머지되면", wait={"tag": "wait:merge", "ids": [9]})


def _t(iid, turn, state="doing", **kw):
    return dict(_issue(iid, state, **kw), _turn=turn, updated="2026-10-01T09:00:00")


# ── 구획과 글 ───────────────────────────────────────────────────────────────

def test_reserved_bucket_stands_between_running_and_done():
    assert [b for b, _n, _m in flow.BUCKETS] == ["me", "run", "lim", "resv", "done", "wait"]
    assert ("resv", "예약", "정한 때에 관제소가 띄웁니다") in flow.BUCKETS


@pytest.mark.parametrize("state", ["doing", "hold", "open"])
@pytest.mark.parametrize("sess", [[], [_done_round(1)], [_sess(1, "ended", "done")]])
def test_reserved_issue_reads_the_same_whatever_its_state(state, sess):
    """#2294 — 보류든 진행이든, 회차가 방금 끝났든 「예약」이다. 「띄울 차례」·「멈춤」·「보류」로 서지 않는다."""
    r = _one([_t(1, RESV, state)], sess, [_req(5, 1, "merged")])
    assert (r["bucket"], r["status"], r["now"], r["stall"]) == ("resv", "예약 10-20 · 뜨면 먼저: 조건", "resv", "")
    assert r["next_bg"] is None and r["verdict"] == ""          # 「다음 회차 띄우기」는 예약 이슈에 안 선다


def test_event_reservation_stands_in_the_reserved_bucket():
    r = _one([_t(1, WAIT, "doing", tags="wait:merge")])
    assert (r["bucket"], r["status"], r["now"]) == ("resv", "예약 · #9 머지되면", "resv")


@pytest.mark.parametrize("turn,text", [
    (PAST, "지난 예약 10-10 · 그날 안 떴다"), (CLOSE, "닫을 차례 · 3판 모두 끝남"),
    (B1, "띄울 차례 · 자동 발사가 막힘"), (B2, "닫을지 정할 차례 · 머지됨 10-10")])
@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_my_turn_kinds_stand_in_my_turn_and_stall(turn, text, state):
    r = _one([_t(1, turn, state)])
    assert (r["bucket"], r["status"], r["now"], r["stall"]) == ("me", text, "stall", "none")
    assert r["turn"]["kind"] == turn["kind"] and r["hot"] is True


def test_close_row_offers_no_launch():
    r = _one([_t(1, CLOSE, "hold")])
    assert r["action"]["kind"] == "open" and r["next_bg"] is None and r["stall"] == "none"


def test_landed_row_opens_the_issue_instead_of_launching():
    assert _one([_t(1, B2)], [_sess(1, "wait", "relaunch", wait_min=60)])["action"]["kind"] == "open"


def test_stall_late_marks_rows_the_old_rule_did_not_stop():
    """대기·보류 이슈의 끊김은 새로 선 멈춤이라 안 본 리포트 뒤다. 끊긴 회차와 세션 없는 진행은 종전대로 멈춤이 먼저다."""
    assert _one([_t(1, B1, "open")])["stall_late"] is True
    assert _one([_t(1, B1, "doing", tags="wait:merge")])["stall_late"] is True
    assert _one([_t(1, B1, "doing")])["stall_late"] is False
    assert _one([_t(1, B1, "open")], [_sess(1, "wait", "relaunch")])["stall_late"] is False


def test_reserved_row_offers_no_launch():
    assert _one([_t(1, RESV, "hold")])["action"]["kind"] == "open"


def test_cut_round_takes_the_new_words_but_keeps_its_relaunch():
    """끊긴 회차는 옛 판정도 내 차례다 — 글만 새 갈래가 이기고, 한 번에 다시 띄우는 동작은 남는다. 하루 넘은 것도 접지 않는다."""
    cut = _turn("broken", "띄울 차례", "회차가 끊김", code="B3")
    r = _one([_t(1, cut)], [_sess(1, "wait", "relaunch", wait_min=3000)])
    assert (r["status"], r["action"]["kind"], r["stall"]) == ("띄울 차례 · 회차가 끊김", "relaunch", "cut")
    assert r["old_relaunch"] is False


def test_past_reservation_keeps_the_next_round_launch():
    r = _one([_t(1, PAST)], [_done_round(1)])
    assert (r["bucket"], r["stall"], r["next_bg"]) == ("me", "next", "d0ne0000")


def test_another_members_round_is_not_this_issues_round():
    """사슬의 다른 구성원 회차로 이 이슈를 띄우면 서버가 거절한다 — 이 이슈의 회차일 때만 한 번에 띄운다."""
    members = [{"id": 1, "state": "open", "done_at": None}, {"id": 2, "state": "done", "done_at": "2026-10-01T00:00:00"}]
    r = _one([_t(1, B1, "open", members=members)], [_stopped_round(2)])
    assert (r["stall"], r["action"]["kind"]) == ("none", "launch")


# ── 앞선 것은 그대로 앞선다 ───────────────────────────────────────────────────

@pytest.mark.parametrize("turn", [RESV, PAST, CLOSE, B1, WAIT])
def test_existing_turns_come_first(turn):
    assert _one([_t(1, turn)], dcounts={1: 1})["action"]["kind"] == "answer"
    assert _one([_t(1, turn)], [_turn_done(1)])["bucket"] == "run"
    for st, bucket, act in (("running", "run", "log"), ("approved", "run", "log"), ("waiting", "me", "approve"),
                            ("failed", "me", "retry")):
        r = _one([_t(1, turn)], merges=[_req(7, 1, st)])
        assert (r["bucket"], r["action"]["kind"], r["turn"]) == (bucket, act, None)
    asked = _one([_t(1, turn)], [_stopped_round(1, last_state="blocked")])
    assert asked["action"]["kind"] == "reply" and asked["turn"] is None


def test_closed_chain_stays_recently_done():
    r = _one([_closed(1)])
    assert (r["bucket"], r["layer"], r["turn"]) == ("done", "closed", None)


def test_no_turn_changes_nothing():
    r = _one([_issue(1, "doing")])
    assert (r["now"], r["bucket"], r["turn"]) == ("stall", "wait", None)


def test_first_collection_shows_the_reservation_but_no_my_turn():
    """세션을 아직 못 모았으면 예약은 날짜로 말하고, 산 세션을 모르는 나머지는 「받는 중」이다."""
    got = _rows([_t(1, RESV), _issue(2, "doing")], sess_pending=True)
    assert (_by(got, 1)["bucket"], _by(got, 1)["pending"]) == ("resv", False)
    assert _by(got, 2)["status"] == flow.SESS_PENDING_TEXT


def test_team_mode_leaves_others_turns_out_of_my_turn():
    issue = dict(_t(1, B1, "open"), owner_user=7)
    r = _one([issue], viewer=3)
    assert (r["bucket"], r["now"]) == ("wait", "") and r["status"] == "띄울 차례 · 자동 발사가 막힘"
    assert _one([issue], viewer=7)["bucket"] == "me"


def test_paused_reservation_says_so_on_a_held_issue():
    held = _turn("held", "보류", "10-20 예약 멈춤")
    r = _one([_t(1, held, "hold")])
    assert (r["bucket"], r["status"]) == ("wait", "보류 · 10-20 예약 멈춤")


# ── 차례 ────────────────────────────────────────────────────────────────────

def test_reserved_rows_go_by_date_and_events_last():
    later = _turn("resv", "예약 10-30", "뜨면 먼저: x", day="2026-10-30")
    got = _rows([_t(1, WAIT), _t(2, later), _t(4, RESV), _t(3, RESV)])
    assert [r["iid"] for r in got] == [3, 4, 2, 1]


def test_my_turn_answers_first_then_recently_stopped():
    old = _turn("broken", "닫을지 정할 차례", "머지됨 09-25", code="B2", at="2026-09-25T09:00:00")
    new = _turn("broken", "띄울 차례", "자동 발사가 막힘", code="B1", at="2026-10-14T09:00:00")
    got = _rows([_t(1, old), _t(2, new), _issue(3)], dcounts={3: 1})
    assert [r["iid"] for r in got] == [3, 2, 1]
    assert _by(got, 1)["turn"]["at"] == "2026-09-25T09:00:00"


# ── 닫힌 부모의 후속 낱말 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["hold", "doing", "open"])
def test_followup_word_reads_the_reservation_from_the_row(state):
    got = _with_fups([_closed(1), _t(2, RESV, state)], [(2, "부모 연결")], {2: _fact(2, state, sess_n=3)})
    f = _by(got, 1)["fups"][0]
    assert (f["word"], f["tone"], f["give"]) == ("예약 10-20", "acc", "check")
    assert _by(got, 1)["verdict"] == "check"


@pytest.mark.parametrize("turn,word,give", [(B1, "띄울 차례", "launch"), (PAST, "지난 예약 10-10", "launch"),
                                            (CLOSE, "닫을 차례", "check"), (B2, "닫을지 정할 차례", "check")])
def test_followup_word_names_my_turn(turn, word, give):
    got = _with_fups([_closed(1), _t(2, turn, "hold")], [(2, "부모 연결")], {2: _fact(2, "hold", sess_n=1)})
    f = _by(got, 1)["fups"][0]
    assert (f["word"], f["tone"], f["give"]) == (word, "warn", give)


# ── 재료 — 갈래를 싣는 자리 ────────────────────────────────────────────────────

def _day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def _ledger(status):
    return (f"{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: 1\n\n### 판 1/1 — 재기\n크기: S\n{status}\n"
            f"{pan_ledger.END}\n")


@pytest.fixture
def board(monkeypatch):
    """세션 목록 값을 손으로 준다 — 등록부를 다시 읽으면 빨갛다."""
    box = {"rows": [], "notes": [], "stale": ""}
    monkeypatch.setattr(sessionlist, "_assembled",
                        lambda more, now, wait=True: ((box["rows"], box["notes"], 0), box["stale"]))

    def boom(*a, **k):
        raise AssertionError("등록부를 다시 읽었다")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    return box


def _build(conn, **kw):
    got = flow.collect(conn, branches=False, **kw)
    return flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})


@pytest.mark.parametrize("state", ["hold", "doing"])
def test_collect_and_one_agree_on_the_reservation(board, state):
    c = tracker.connect()
    iid = tracker.create(c, "트랙", size="M", body=_ledger(f"상태: 기다림 {_day(6)} — 이레 지켜보기"))
    tracker.update(c, iid, state=state)
    if state == "hold":
        tracker.add_event(c, pan_ledger.WAIT_BLOCK_EV, issue_id=iid, detail=f"1:{_day(6)}")
    want = ("resv", f"예약 {_day(6)[5:]} · 뜨면 먼저: 이레 지켜보기")
    row = _by(_build(c), iid)
    assert (row["bucket"], row["status"]) == want
    one = flow.one(c, iid)
    assert (one["bucket"], one["status"]) == want


def test_live_session_from_the_list_beats_the_reservation(board):
    c = tracker.connect()
    iid = tracker.create(c, "트랙", size="M", body=_ledger(f"상태: 기다림 {_day(-1)} — 재기"))
    tracker.add_session(c, iid, "t", bg_id="11110000aaaa")
    board["rows"] = [_sess(iid, "work", "working", bg="11110000aaaa", status="일하는 중")]
    assert _by(_build(c), iid)["bucket"] == "run"


@pytest.mark.parametrize("notes,stale", [
    ([(sessionlist.REGISTRY_FAIL, "x", "y")], ""), ([], sessionlist.PENDING),
    ([], sessionlist.pending_failed(3, "x"))])
def test_unknown_sessions_never_make_my_turn(board, notes, stale):
    c = tracker.connect()
    past = tracker.create(c, "지남", size="M", body=_ledger(f"상태: 기다림 {_day(-3)} — 재기"))
    close = tracker.create(c, "다 함", size="M", body=_ledger("상태: 끝남 abc1234"))
    board["notes"], board["stale"] = notes, stale
    got = _build(c)
    assert {_by(got, past)["bucket"], _by(got, close)["bucket"]} == {"wait"}
    assert _by(got, past)["turn"] is None and _by(got, close)["turn"] is None
    board["notes"], board["stale"] = [], ""
    got = _build(c)
    assert {_by(got, past)["bucket"], _by(got, close)["bucket"]} == {"me"}


def test_hidden_member_row_knows_its_sessions(board):
    """사슬의 표시 이슈 뒤에서 제 행으로 선 구성원도 세션 사실을 싣는다 — 빠지면 눌러도 밀어도 대화로 안 간다(이슈 #20027).
    안 끝난 이슈라 세션이 끝났어도 누르면 대화다(이슈 #20145). 끝난 행 재료 없이 모아도 같다."""
    c = tracker.connect()
    a = tracker.create(c, "앞", size="S")
    b = tracker.create(c, "뒤", size="M", parent_id=a, body=_ledger("상태: 끝남 abc1234"))
    tracker.add_session(c, b, "t", bg_id="11110000aaaa", claude_sid="11110000-aaaa-4aaa-8aaa-000000000000")
    tracker.update(c, a, state="doing")
    got = flow.collect(c, branches=False, done_facts=True)
    assert [i["id"] for i in got["issues"]] == [a] and list(got["member_issues"]) == [b]
    for done_facts in (True, False):
        row = _by(_build(c, done_facts=done_facts), b)
        assert row["bucket"] == "me" and row["sess_n"] == 1 and fv.had_session(row) and fv.taps_talk(row)
        assert fv.row_href(row) == row["talk_href"] == f"/issues/{b}/talk#s-11110000"


def test_reserved_doing_member_is_not_a_member_stall(board):
    """표시 이슈가 아닌 진행 구성원도 예약이면 멈춤 갈래(`now="stall"`)가 아니다."""
    c = tracker.connect()
    a = tracker.create(c, "앞", size="S")
    b = tracker.create(c, "뒤", size="M", parent_id=a, body=_ledger(f"상태: 기다림 {_day(6)} — 재기"))
    tracker.update(c, b, state="doing")
    got = _build(c, include_doing=True)
    assert [r["iid"] for r in got if r["now"] == "stall"] == []


# ── 그림 ────────────────────────────────────────────────────────────────────

def _keys(row):
    return [k for k, _h in fv.panel_lines(row, token="T", phone=True)]


def _html(row):
    return fv.row_html(row, token="T", now=NOW)


def test_reserved_row_draws_the_date_in_accent_and_does_not_slide():
    r = _one([_t(1, RESV, "hold")])
    h = _html(r)
    assert '<span class="nw-k st-mute">예약 10-20 · 뜨면 먼저: 조건</span>' in h      # 기다림 — 회색 시계(이슈 #20145 r2 6절)
    assert 'aria-label="기다림"' in h
    assert "data-swipe-go" not in h and "/sessions/launch" not in h
    assert _keys(r)[:1] == ["resv"] and "launch" not in _keys(r)          # 예약 창 둘이 세션 묶음 맨 앞이고 띄우기 줄은 없다


def test_list_draws_the_reserved_section_with_its_count():
    got = _rows([_t(1, RESV, "hold"), _t(2, CLOSE, "hold")])
    h = fv.render_list(got, token="T", now=NOW)
    assert '<section class="wf-b" id="wf-g-resv" aria-label="기다림">' in h and '기다림 <span class="pill acc">1</span>' in h     # 예약은 기다림 칸(이슈 #20619)
    assert fv.subtitle(got) == "내 차례 1 · 진행 중 0 · 기다림 1 · 최근 끝남 0 · 대기 0"
    close = h.split('id="wf-g-me"')[1].split("</section>")[0]
    assert '<span class="nw-k st-warn">닫을 차례</span>' in close and "3판 모두 끝남" not in close     # r2 7절 「닫을 차례」
    assert "/sessions/launch" not in close and fv.panel_primary(next(r for r in got if r["iid"] == 2))[0] == "info"      # 채운 단추는 띄우기가 아니다


@pytest.mark.parametrize("turn,want,talk", [
    (RESV, '>예약 10-20</span> · 뜨면 먼저: 조건<', 'st-mute">예약 10-20 · 뜨면 먼저: 조건<'),
    (WAIT, '>예약</span> · #9 머지되면<', 'st-mute">예약 · #9 머지되면<'),
    (B1, '>내 차례</span> · 띄울 차례 · 자동 발사가 막힘<', 'st-bad">자동 발사가 막힘 4일 6시간 전<')])
def test_pinned_rows_say_the_word_once(turn, want, talk):
    """대화 목록 고정 줄은 「단계 낱말 · 까닭」(이슈 #20145 r2 9절 — 단계 재료 없이 지은 행은 까닭만). 옛 「지금」 고정 행은
    판 2 로 걷었다."""
    r = _one([_t(1, turn)])
    assert talk in fv._talk_top_row(r, None, pin=True)


# ── 조용한 세션 뒤의 예약(이슈 #20537) ───────────────────────────────────────

def _live_turn(past=False):
    return dict(_turn("run", "도는 중"), waits_on="#9 판 3 착지 기다림",
                resv=reserve.Resv("2026-10-20", "조건", 2, 2, 1, past, "", hm="09:00"))


@pytest.mark.parametrize("kind,status,past,want", [
    ("quiet", "조용함 57분째", False, ("wait", "#9 판 3 착지 기다림 · 예약 10-20 09:00", ["조용함 57분"])),
    ("quiet", "조용함 57분째", True, ("quiet", "조용함 57분", [])),             # 지난 예약은 예약이라 하지 않는다
    ("working", "시험 돌리는 중", False, ("work", "시험 돌리는 중", [])),        # 일하는 세션은 하는 일이 먼저다
])
def test_quiet_session_says_what_the_issue_waits_for(kind, status, past, want):
    r = _one([_t(1, _live_turn(past))], [_sess(1, "work", kind, status=status)])
    assert r["bucket"] == "run" and (r["lead"], r["why"], r["note"]) == want


def test_reserved_row_puts_the_awaited_target_before_the_date():
    r = _one([_t(1, dict(_turn("resv", "예약 10-20", "#9 닫힘 기다림"), waits_on="#9 닫힘 기다림"))])
    assert (r["bucket"], r["lead"], r["why"]) == ("resv", "wait", "#9 닫힘 기다림 · 예약 10-20")
