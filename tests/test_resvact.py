"""이슈 #20018 판 4 — 예약 걸기와 취소(`resvact.book`·`cancel`).

거절은 모두 아무것도 안 쓴다 — DB 를 통째로 견준다. 장부 예약과 장부 없는 예약은 나란히 잰다. 날짜는 오늘에서 센다(절대 날짜 금지)."""
import datetime
import sqlite3

import pytest

import auth
import chain_state
import config
import disposition
import launchgate
import migrate
import pan_ledger
import reserve
import resvact
import resvtime
import team_fixture
import tracker

COND = "전환 뒤 이레 지켜보기"
DONE = "끝남 abc1234"


def _day(delta):
    """`clock` 이 세운 제품의 오늘에서 센다 — 도는 중에 자정이 지나도 둘이 안 어긋난다(#20138)."""
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=delta)).isoformat()


def _md(delta):
    return _day(delta)[5:]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """오늘 07:30 의 사람 화면 요청 — `clock("08:00")` 으로 시각을 옮긴다."""
    today = datetime.date.today().isoformat()
    now = [f"{today}T07:30:00"]
    monkeypatch.setattr(tracker, "_now", lambda: now[0])
    monkeypatch.setattr(tracker, "today_str", lambda: today)
    auth.clear()
    tracker.set_src("web", "POST /issues/1/resv", "")
    yield lambda hm: now.__setitem__(0, f"{today}T{hm}:00")
    auth.clear()
    tracker.clear_src()


def _pans(*states):
    n = len(states)
    return (f"머리 글\n{pan_ledger.BEGIN}\n## 판 장부\n\n"
            + "".join(f"### 판 {k}/{n} — 판{k}\n크기: M\n" + (f"상태: {s}\n" if s else "") + "\n" for k, s in enumerate(states, 1))
            + f"{pan_ledger.END}\n")


def _wait(delta, cond=COND):
    return f"기다림 {_day(delta)} — {cond}"


def _issue(conn, *, state="doing", body="", tags="", **kw):
    iid = tracker.create(conn, "이슈", size="S", body=body, tags=tags, **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


PLACES = ("ledger", "row")


def _booked(conn, place, delta=6, cond=COND, **kw):
    """그 자리에 예약이 선 이슈."""
    if place == "ledger":
        return _issue(conn, body=_pans(DONE, _wait(delta, cond)), **kw)
    iid = _issue(conn, **kw)
    assert tracker.resv_set(conn, iid, _day(delta), cond)
    return iid


def _of(conn, iid):
    return reserve.of(conn, tracker.get(conn, iid), _day(0))


def _tags(conn, iid):
    return set(filter(None, (tracker.get(conn, iid)["tags"] or "").split(",")))


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _events(conn, iid):
    return [(r[0], r[1]) for r in conn.execute("SELECT bg_id, detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id",
                                               (iid, pan_ledger.RESV_ON_EV))]


def _kind(conn, iid):
    return chain_state.kind_of(conn, tracker.get(conn, iid), live=set())


def _refused(conn, act):
    """`act()` 가 거절이고 DB 가 그대로이며 잠금을 놓았다 → (코드, 까닭)."""
    before = list(conn.iterdump())
    code, why = act()
    assert code in (400, 404, 409) and not conn.in_transaction and list(conn.iterdump()) == before
    return code, why


def _book(conn, iid, delta, cond="", was=""):
    return resvact.book(conn, iid, _day(delta), cond, was=was)


# ── 걸기 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("body,pan", [("", 0), (_pans(DONE, "진행"), 2), (_pans(DONE, ""), 2), (_pans(DONE, "", ""), 0), (_pans(DONE), 0)],
                         ids=["no-ledger", "doing-pan", "one-left", "two-left", "finished"])
@pytest.mark.parametrize("state", ["open", "doing"])
def test_book_puts_it_where_it_makes_a_reservation(conn, body, pan, state):
    iid = _issue(conn, body=body, state=state, owner="claude")
    assert _book(conn, iid, 6, COND) == (200, f"예약했다 — {_md(6)} 08:00 에 띄운다")
    r = _of(conn, iid)
    assert (r.at, r.cond, r.pan, r.past) == (_day(6), COND, pan, False)
    row = tracker.get(conn, iid)
    assert row["state"] == state and bool(row["resv_at"]) == (pan == 0)
    assert _events(conn, iid) == [("", f"{pan}:{_day(6)}T08:00")]  # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)
    assert _logs(conn, iid)[0] == f"[예약] {_md(6)} 에 띄운다 — {COND}"
    assert any(t.startswith(f"{pan_ledger.LOG_TAG} 판 2: ") for t in _logs(conn, iid)) == bool(pan)
    assert _kind(conn, iid)["word"] == f"예약 {_md(6)}" and tracker.launch_queue(conn) == []
    other = tracker.connect()                                  # 커밋됐다
    assert reserve.of(other, tracker.get(other, iid), _day(0)) == r
    other.close()


@pytest.mark.parametrize("place,kept", [("ledger", reserve.COND_BLANK), ("row", "")])
def test_a_blank_condition(conn, place, kept):
    """장부의 조건 글은 비울 수 없어 정해진 글을 적는다 — 로그는 그 글을 사람이 적은 조건처럼 말하지 않는다."""
    iid = _issue(conn, body=_pans(DONE, "") if place == "ledger" else "")
    assert _book(conn, iid, 6, " \n ")[0] == 200
    assert _of(conn, iid).cond == kept and _logs(conn, iid)[0] == f"[예약] {_md(6)} 에 띄운다"
    assert resvact.clean_cond(_of(conn, iid).cond) == ""       # 창은 빈 칸으로 되돌려 보인다


@pytest.mark.parametrize("place", PLACES)
def test_a_condition_becomes_one_line(conn, place):
    iid = _issue(conn, body=_pans(DONE, "") if place == "ledger" else "")
    assert _book(conn, iid, 6, " 첫 줄 \r\n\r\n 둘째\t줄\x00 셋째 끝 ")[0] == 200
    assert _of(conn, iid).cond == "첫 줄 둘째 줄 셋째 끝"


@pytest.mark.parametrize("place", PLACES)
def test_change(conn, place):
    iid = _booked(conn, place)
    assert _book(conn, iid, 9, COND, was=_day(6)) == (200, f"예약을 바꿨다 — {_md(9)} 08:00 에 띄운다")
    assert (_of(conn, iid).at, _of(conn, iid).cond) == (_day(9), COND) and _logs(conn, iid)[0] == f"[예약] {_md(6)} → {_md(9)}"
    assert _book(conn, iid, 9, "다른 것", was=_day(9))[0] == 200        # 조건만
    assert _of(conn, iid).cond == "다른 것" and _logs(conn, iid)[0] == f"[예약] {_md(9)} 에 띄운다 — 다른 것"
    assert _book(conn, iid, 3, "또 다른 것", was=_day(9))[0] == 200     # 둘 다
    assert _logs(conn, iid)[0] == f"[예약] {_md(9)} → {_md(3)} — 또 다른 것"
    assert len(_events(conn, iid)) == 3


def test_change_moves_a_row_reservation_into_the_ledger(conn):
    """행에 적은 뒤 할 판이 하나로 줄었다 — 바꾸면 장부로 가고 행은 빈다."""
    iid = _booked(conn, "row", body=_pans(DONE, ""))
    assert _book(conn, iid, 9, was=_day(6))[0] == 200
    assert (_of(conn, iid).at, _of(conn, iid).pan) == (_day(9), 2) and tracker.get(conn, iid)["resv_at"] == ""


def test_a_past_reservation_is_booked_again(conn):
    for iid in (_booked(conn, "ledger", -3), _booked(conn, "row", -3)):
        if tracker.get(conn, iid)["resv_at"]:
            assert tracker.resv_woke(conn, iid, _day(-3), "backstop")
        else:
            tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(-3)} — backstop")
        assert _of(conn, iid).past
        assert _book(conn, iid, 4, COND, was=_day(-3))[0] == 200
        assert (_of(conn, iid).at, _of(conn, iid).past) == (_day(4), False) and tracker.get(conn, iid)["resv_woke"] == ""


def test_another_waiting_pan_that_comes_first_is_said(conn):
    iid = _issue(conn, body=_pans(_wait(3), _wait(6)))
    code, said = _book(conn, iid, 9, was=_day(3))
    assert code == 200 and said.endswith(f"판 2({_md(6)})이 먼저 뜬다") and _of(conn, iid).at == _day(6)


def test_booking_takes_off_what_would_stop_that_day(conn):
    """「사람이 띄울 판」과 「등록만」 표식을 뗀다 — 남으면 그날 문이 막는다(#2118 꼴)."""
    iid = _issue(conn, state="open", tags=f"관제소,{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG},wait:push")
    assert _book(conn, iid, 6)[0] == 200
    assert _tags(conn, iid) == {"관제소", "wait:push"} and disposition.REVERT_LINE in _logs(conn, iid)
    assert launchgate.block(conn, tracker.get(conn, iid), by="date") is None


def test_booking_drops_a_wait_that_will_never_come(conn):
    """기다리던 머지가 사라진 이슈(B4) — 낡은 태그를 남기면 그날 뜬 뒤 다시 끊긴 이슈로 선다. 올 수 있는 머지의 대기는 둔다."""
    gone, alive = _issue(conn, tags="wait:merge"), _issue(conn, tags="wait:merge")
    pre = [_issue(conn), _issue(conn)]
    for iid, dep in zip((gone, alive), pre):
        tracker.add_dep(conn, iid, dep)
    tracker.update(conn, pre[0], state="done")
    old = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET updated=?, done_at=CASE WHEN done_at IS NULL THEN NULL ELSE ? END", (old, old))
    conn.commit()
    assert _kind(conn, gone)["broken"]["code"] == "B4"
    assert _book(conn, gone, 6)[0] == _book(conn, alive, 6)[0] == 200
    assert _tags(conn, gone) == set() and _tags(conn, alive) == {"wait:merge"}


@pytest.mark.parametrize("place", ["ledger", "same", "row"])
def test_a_reservation_after_a_launch_failure_reads_as_a_reservation(conn, place):
    """막혔던 이슈에 건 예약 — 사건이 없으면 화면이 계속 「띄울 차례」라고 한다. 같은 날짜를 그대로 다시 걸어도 그렇다(`same`)."""
    iid = _booked(conn, "ledger") if place == "same" else _issue(conn, body=_pans(DONE, "") if place == "ledger" else "")
    tracker.add_log(conn, iid, "[프리플라이트 차단] launch-blocked: 자원이 없다")
    assert _kind(conn, iid)["broken"]["code"] == "B1"
    assert _book(conn, iid, 6, COND, was=_day(6) if place == "same" else "")[0] == 200
    assert (_kind(conn, iid)["kind"], _kind(conn, iid)["word"]) == ("resv", f"예약 {_md(6)}")


def test_a_live_session_does_not_stop_booking(conn):
    iid = _issue(conn)
    tracker.add_session(conn, iid, "t", bg_id="ab12cd34")
    assert _book(conn, iid, 6)[0] == 200


# ── 걸기 거절 — 아무것도 안 쓴다 ──────────────────────────────────────

@pytest.mark.parametrize("at", ["", None, "12/09", "20261209", "2026-02-30", "내일"])
def test_not_a_day(conn, at):
    iid = _issue(conn)
    code, why = _refused(conn, lambda: resvact.book(conn, iid, at, COND, was=""))
    assert code == 400 and "날짜 꼴이 아니다" in why


def test_a_past_day_and_today_after_the_wake(conn, clock):
    iid = _issue(conn)
    assert _refused(conn, lambda: _book(conn, iid, -1)) == (400, f"{_md(-1)} 은 지난 날짜다. 아무것도 바꾸지 않았다")
    clock("08:00")
    # 시각을 늦추면 오늘도 고른다(이슈 #20485 3-2) — 지난 시각만 거절한다
    assert _refused(conn, lambda: _book(conn, iid, 0)) == (400, f"{resvtime.text(_day(0))} 은 지났다 — 시각을 늦춘다. 아무것도 바꾸지 않았다")
    clock("07:59")                                              # 5분이 안 남았다(이슈 #20485 3-2)
    assert _refused(conn, lambda: _book(conn, iid, 0))[1].startswith(f"{resvtime.text(_day(0))} 은 5분이 안 남았다")
    clock("07:55")
    assert _book(conn, iid, 0)[0] == 200 and _of(conn, iid).at == _day(0)


@pytest.mark.parametrize("place", PLACES)
def test_only_the_condition_of_todays_held_reservation(conn, clock, place):
    """08:00 에 문에 막힌 오늘 예약은 다음 08:00 이 다시 본다 — 날짜를 둔 채 조건만 고칠 수 있다. 오늘을 새로 고르는 것은 여전히 안 된다."""
    iid, later = _booked(conn, place, 0), _booked(conn, place, 6)
    clock("09:00")
    assert _book(conn, iid, 0, "다른 것", was=_day(0)) == (200, "예약을 바꿨다 — 다음 차례(10분 안)에 띄운다")  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)
    assert (_of(conn, iid).at, _of(conn, iid).cond, _of(conn, iid).past) == (_day(0), "다른 것", False)
    assert _logs(conn, iid)[0] == "[예약] 다음 차례(10분 안) 에 띄운다 — 다른 것"
    said = (400, f"{resvtime.text(_day(0))} 은 지났다 — 시각을 늦춘다. 아무것도 바꾸지 않았다")     # 이슈 #20485 3-2
    assert _refused(conn, lambda: _book(conn, later, 0, COND, was=_day(6))) == said
    assert _refused(conn, lambda: _book(conn, later, 0, COND, was=_day(0)))[0] == 409      # 화면이 오늘이었다고 우겨도 지금 예약과 견준다
    if place == "ledger":                                        # 깨웠는데 못 뜬 오늘은 이미 쓴 날짜다
        tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} — backstop")
    else:
        assert tracker.resv_woke(conn, iid, f"{_day(0)}T08:00", "backstop")     # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)
    assert _refused(conn, lambda: _book(conn, iid, 0, "또 다른 것", was=_day(0))) == said


@pytest.mark.parametrize("place", PLACES)
def test_a_past_day_is_not_kept(conn, place):
    iid = _booked(conn, place, -1)
    assert _refused(conn, lambda: _book(conn, iid, -1, "다른 것", was=_day(-1)))[1].startswith(f"{_md(-1)} 은 지난 날짜다")


@pytest.mark.parametrize("scene,why", [
    ("done", "닫힌 이슈다"), ("hold", "사람이 보류했다"), ("coord", "조정 이슈는"), ("frag", "의 하위 이슈는"), ("migrate", "옮기는 중이다")])
def test_issues_that_cannot_be_booked(conn, scene, why):
    tags = {"coord": tracker.COORD_TAG, "migrate": tracker.MIGRATE_HOLD_TAG}.get(scene, "")
    parent = _issue(conn, tags=tracker.COORD_TAG) if scene == "frag" else None
    iid = _issue(conn, state=scene if scene in ("done", "hold") else "doing", tags=tags, parent_id=parent)
    code, said = _refused(conn, lambda: _book(conn, iid, 6))
    assert code == 409 and why in said and said.endswith("아무것도 바꾸지 않았다")
    assert why in resvact.blocked(conn, tracker.get(conn, iid))


def test_an_old_machine_hold_can_be_booked(conn):
    iid = _booked(conn, "ledger", state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    assert _book(conn, iid, 9, was=_day(6))[0] == 200


def test_missing_issue_and_inbox_note(conn):
    note = tracker.create(conn, "조각", kind="idea")
    for iid in (987654, note):
        assert _refused(conn, lambda: _book(conn, iid, 6))[0] == 404
        assert _refused(conn, lambda: resvact.cancel(conn, iid, was=""))[0] == 404


@pytest.mark.parametrize("place", PLACES)
def test_a_reservation_changed_elsewhere_is_left_alone(conn, place):
    iid = _booked(conn, place)
    for was in ("", _day(3)):
        for act in (lambda: _book(conn, iid, 9, was=was), lambda: resvact.cancel(conn, iid, was=was)):
            code, why = _refused(conn, act)
            assert (code, why) == (409, f"그새 바뀌었다 — 지금은 「예약 {_md(6)}」다. 아무것도 바꾸지 않았다")
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    assert _refused(conn, lambda: _book(conn, iid, 9, was=_day(6)))[1].startswith("그새 바뀌었다 — 지금은 예약이 없다")


@pytest.mark.parametrize("act", ["book", "cancel"])
@pytest.mark.parametrize("place", PLACES)
def test_a_second_tab_cannot_slip_in_between_the_check_and_the_write(conn, monkeypatch, place, act):
    """견준 뒤 쓰기 전에 다른 탭이 바꾸려 한다 — 쓰기 잠금이 막아 그 탭이 기다린다."""
    iid = _booked(conn, place)
    other = tracker.connect()
    other.execute("PRAGMA busy_timeout=0")
    real, tried = reserve.of, []

    def slow(c, row, today=None):
        got = real(c, row, today)
        if c is conn and not tried:
            tried.append(1)
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                tracker.resv_set(other, iid, _day(20), "끼어든 것")
        return got
    monkeypatch.setattr(reserve, "of", slow)
    code, _said = _book(conn, iid, 9, was=_day(6)) if act == "book" else resvact.cancel(conn, iid, was=_day(6))
    other.close()
    assert code == 200 and tried and (real(conn, tracker.get(conn, iid), _day(0)) or [""])[0] == (_day(9) if act == "book" else "")


@pytest.mark.parametrize("act", ["book", "cancel"])
@pytest.mark.parametrize("place", PLACES)
def test_a_write_that_dies_halfway_leaves_nothing(conn, monkeypatch, place, act):
    iid = _booked(conn, place, tags="wait:push" if act == "cancel" else tracker.NO_LAUNCH_TAG)
    before, real = list(conn.iterdump()), tracker.add_log

    def broken(c, i, text, **k):
        if text.startswith("[예약"):
            raise sqlite3.OperationalError("disk I/O error")
        return real(c, i, text, **k)
    monkeypatch.setattr(tracker, "add_log", broken)
    with pytest.raises(sqlite3.OperationalError):
        _book(conn, iid, 9, was=_day(6)) if act == "book" else resvact.cancel(conn, iid, was=_day(6))
    assert not conn.in_transaction and list(conn.iterdump()) == before


def test_a_day_this_pan_was_already_woken_for(conn):
    """오늘 08:00 앞에 사람이 배치를 손으로 돌린 뒤 — 깨운 (판, 날짜)는 다시 안 깨우니 받으면 영영 안 뜬다."""
    iid = _booked(conn, "ledger", 0)
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} — blocked")
    for cond in (COND, "다른 조건"):
        code, why = _refused(conn, lambda: _book(conn, iid, 0, cond, was=_day(0)))
        assert code == 400 and why.startswith(pan_ledger.woken_refusal(2, _day(0)))


@pytest.mark.parametrize("who", ["cli", "console"])
def test_a_session_is_sent_to_its_own_command(conn, who):
    iid = _booked(conn, "row")
    tracker.set_src("cli" if who == "cli" else "web", "x", "ab12cd34" if who == "cli" else "")
    if who == "console":
        auth.bind(None, caller=auth.CALLER_SESSION)
    for act in (lambda: _book(conn, iid, 9, was=_day(6)), lambda: resvact.cancel(conn, iid, was=_day(6))):
        code, why = _refused(conn, act)
        assert code == 409 and f'{config.CLI_BIN}/issue-followup {iid} "<제목>" --wait-until <날짜[THH:MM]> --cond "<조건>"' in why


# ── 취소 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("delta", [6, 0, -3])
def test_cancel_leaves_it_to_the_person(conn, place, delta):
    """「사람이 띄울 판」으로 서고, 승인 대기열도 그날의 깨우기도 안 띄운다."""
    iid = _booked(conn, place, delta, state="open", owner="claude")
    assert resvact.cancel(conn, iid, was=_day(delta)) == (200, "예약을 취소했다 — 내가 띄울 때까지 안 뜬다")
    row = tracker.get(conn, iid)
    assert _of(conn, iid) is None and (row["resv_at"], row["resv_cond"], row["resv_woke"]) == ("", "", "")
    assert [p.state for p in pan_ledger.parse_ledger(row["body"]) or []] == (["끝남", ""] if place == "ledger" else [])
    assert _logs(conn, iid)[0] == f"[예약 취소] {_md(delta)}" and _tags(conn, iid) == {tracker.NO_LAUNCH_TAG}
    assert _kind(conn, iid)["word"] == chain_state.MANUAL_WORD and tracker.launch_queue(conn) == []


@pytest.mark.parametrize("tag,word", [("wait:push", "다음 push 뒤"), ("wait:merge", "머지되면"), ("wait:slot", "자리가 나면")])
def test_cancel_an_event_reservation(conn, tag, word):
    iid = _issue(conn, tags=f"관제소,{tag}")
    assert resvact.cancel(conn, iid, was="")[0] == 200
    assert _tags(conn, iid) == {"관제소", tracker.NO_LAUNCH_TAG} and _logs(conn, iid)[0] == f"[예약 취소] {word}"


def test_cancel_takes_every_reservation_of_the_issue(conn):
    """장부에 가린 행의 날짜와 날짜에 가린 사건까지 — 남으면 사람이 띄운 뒤 되살아난다."""
    iid = _booked(conn, "ledger", tags="wait:push")
    assert tracker.resv_set(conn, iid, _day(2), "가린 것")
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    assert _of(conn, iid) is None and _tags(conn, iid) == {tracker.NO_LAUNCH_TAG}
    assert _logs(conn, iid)[0] == f"[예약 취소] {_md(6)} · 다음 push 뒤"


def test_the_mark_goes_on_before_the_reservation_comes_off(conn):
    iid = _booked(conn, "row")
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if q.startswith("UPDATE issue SET") else None)
    try:
        resvact.cancel(conn, iid, was=_day(6))
    finally:
        conn.set_trace_callback(None)
    assert tracker.NO_LAUNCH_TAG in seen[0] and any("resv_at=''" in q for q in seen[1:])


def test_nothing_to_cancel(conn):
    iid = _issue(conn)
    code, why = _refused(conn, lambda: resvact.cancel(conn, iid, was=""))
    assert code == 409 and why.startswith("취소할 예약이 없다")
    for state, word in (("done", "닫힌 이슈다"), ("hold", "사람이 보류했다")):
        iid = _booked(conn, "ledger", state=state)
        code, why = _refused(conn, lambda: resvact.cancel(conn, iid, was=_day(6)))
        assert code == 409 and why.startswith(word)


def test_canceled_can_be_booked_again(conn):
    for place in PLACES:
        iid = _booked(conn, place)
        assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
        assert _book(conn, iid, 9, COND)[0] == 200
        assert _kind(conn, iid)["word"] == f"예약 {_md(9)}" and _tags(conn, iid) == set()


# ── 팀 이슈 ───────────────────────────────────────────────────────────

def _team(conn, n, body, assignee="alice"):
    return team_fixture.team_issue(conn, n, body=body, assignee=assignee, size="S", state="doing")


def test_team_issue_needs_a_pan_to_write_on(conn):
    team_fixture.joined(conn)
    one, none, many = _team(conn, 301, _pans(DONE, "")), _team(conn, 302, ""), _team(conn, 303, _pans("", ""))
    for iid in (none, many):
        assert _refused(conn, lambda: _book(conn, iid, 6)) == (409, f"{resvact.TEAM_NO_PAN}. 아무것도 바꾸지 않았다")
        assert resvact.blocked(conn, tracker.get(conn, iid)) == resvact.TEAM_NO_PAN
    assert _book(conn, one, 6)[0] == 200 and _of(conn, one).pan == 2
    assert _book(conn, one, 9, was=_day(6))[0] == 200 and _of(conn, one).at == _day(9)
    assert resvact.cancel(conn, one, was=_day(9))[0] == 200 and _tags(conn, one) == {tracker.NO_LAUNCH_TAG}


def test_team_issue_assignee(conn):
    """그날은 담당의 PC 가 띄운다 — 담당이 없으면 내가 담당이 되고, 남의 담당이면 안 건다."""
    team_fixture.joined(conn)
    free, theirs = _team(conn, 301, _pans(DONE, ""), ""), _team(conn, 302, _pans(DONE, ""), "bob")
    with tracker.manual_launch():                               # 사람이 누른 요청은 담당 문턱이 넘겨받기로 통과시킨다
        code, why = _refused(conn, lambda: _book(conn, theirs, 6))
        assert code == 409 and "담당 bob" in why
        assert _book(conn, free, 6)[0] == 200
    assert tracker.get(conn, free)["assignee"] == "alice" and _of(conn, free).at == _day(6)


def test_team_copy_of_a_console_that_left_is_read_only(conn):
    team_fixture.joined(conn)
    iid = _team(conn, 301, _pans(DONE, _wait(6)))
    tracker.setting_set(conn, "team.state", "left")
    for act in (lambda: _book(conn, iid, 9, was=_day(6)), lambda: resvact.cancel(conn, iid, was=_day(6))):
        code, why = _refused(conn, act)
        assert code == 409 and "읽기 전용" in why


@pytest.mark.parametrize("state,why", [("wait", resvact.TEAM_RISING), ("promoting", resvact.TEAM_RISING), ("held", resvact.TEAM_STUCK)])
@pytest.mark.parametrize("body", ["", _pans(DONE, "")], ids=["row", "ledger"])
def test_an_issue_on_its_way_to_the_team_waits_for_it(conn, state, why, body):
    """못 닿아 개인 번호로 만든 팀 이슈 — 사람 손 없이 올라가며 이 번호가 닫혀 예약이 조용히 사라진다. 취소는 된다."""
    iid, other = _issue(conn, body=body), _issue(conn)
    assert _book(conn, iid, 6)[0] == 200                         # 합류하지 않은 콘솔에는 그 표도 없다
    team_fixture.joined(conn)
    conn.execute("INSERT INTO team_pending(issue_id, at, op_id, body, state) VALUES(?, '', 'op', '{}', ?)", (iid, state))
    conn.commit()
    assert _refused(conn, lambda: _book(conn, iid, 9, was=_day(6))) == (409, f"{why}. 아무것도 바꾸지 않았다")
    assert resvact.blocked(conn, tracker.get(conn, iid), _of(conn, iid)) == why and _book(conn, other, 6)[0] == 200
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    tracker.setting_set(conn, "team.state", "left")              # 떠난 콘솔은 아무것도 올리지 않는다
    assert _book(conn, iid, 6)[0] == 200


# ── 합치기와 팀으로 올리기 ────────────────────────────────────────────

def _merged(conn, *ids):
    new, err = tracker.merge_register(conn, list(ids), "합친 이슈", "")
    assert err is None
    return new


def _cols(conn, iid):
    r = tracker.get(conn, iid)
    return r["resv_at"], r["resv_cond"], r["resv_woke"]


def test_merging_and_promoting_leave_no_reservation_behind(conn):
    """원본은 닫히며 칸이 비고, 새 이슈는 물려받지 않는다."""
    a, b, c = (_booked(conn, "row") for _ in range(3))
    new = _merged(conn, a, b)
    assert [tracker.get(conn, i)["resv_at"] for i in (a, b, new)] == ["", "", ""]
    migrate.seal_one(conn, c, 301, "/issues/301")
    assert tracker.get(conn, c)["state"] == "done" and tracker.get(conn, c)["resv_at"] == ""


def test_undoing_a_merge_brings_the_reservation_back(conn):
    """안 돌아오면 원본이 보통의 열린 이슈가 되어 승인 대기열이 그날 전에 집는다. 예약이 없던 원본에는 안 생긴다."""
    a, b = _booked(conn, "row", state="open", owner="claude"), _issue(conn, state="open")
    new = _merged(conn, a, b)
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if q.startswith(("UPDATE issue SET", "COMMIT")) else None)
    try:
        assert tracker.merge_rollback(conn, new) == ([a, b], None)
    finally:
        conn.set_trace_callback(None)
    assert _cols(conn, a) == (_day(6), COND, "") and _of(conn, a).at == _day(6) and _cols(conn, b) == ("", "", "")
    assert tracker.launch_queue(conn) == [] and _kind(conn, a)["word"] == f"예약 {_md(6)}"
    first = seen[:seen.index("COMMIT")]                          # 날짜 없이 열린 순간이 없다 — 날짜와 상태가 한 커밋이다
    assert any(f"resv_at='{_day(6)}'" in q for q in first) and any("state='open'" in q for q in first)
    assert any(f"{_md(6)} 예약도 되살림" in t for t in _logs(conn, a)) and not any("예약" in t for t in _logs(conn, b))


@pytest.mark.parametrize("delta,woke", [(0, "backstop"), (-2, "blocked: 자원이 없다"), (-2, "")])
def test_undoing_a_merge_does_not_launch_a_day_that_is_gone(conn, delta, woke):
    """이미 깨웠거나 합쳐 둔 사이 지난 날짜는 지난 예약으로 선다 — 다음 08:00 이 사람 몰래 띄우지 않는다."""
    import batch
    a, b = _booked(conn, "row", delta, state="open", owner="claude"), _issue(conn)
    assert not woke or tracker.resv_woke(conn, a, _day(delta), woke)
    assert tracker.merge_rollback(conn, _merged(conn, a, b))[1] is None
    r = _of(conn, a)
    assert (r.at, r.cond, r.past) == (_day(delta), COND, True)
    assert tracker.get(conn, a)["resv_woke"] == woke if woke else r.why == "합치기를 풀 때 이미 지난 날짜였다"
    assert batch.wake_waiting_pans(now=f"{_day(1)}T08:00:00", conn=conn)[1].startswith("판 깨움 0건") and tracker.launch_queue(conn) == []


def test_undoing_a_merge_leaves_a_source_a_person_already_reopened(conn):
    """원본을 손으로 다시 열어 쓴 뒤 푼다 — 그 뒤에 잡거나 안 잡은 것을 옛 값이 덮지 않는다."""
    a, b = _booked(conn, "row"), _booked(conn, "row")
    new = _merged(conn, a, b)
    for i in (a, b):
        tracker.update(conn, i, state="doing")
    assert _book(conn, a, 9, "새로 잡은 것")[0] == 200
    assert tracker.merge_rollback(conn, new)[1] is None
    assert _cols(conn, a) == (f"{_day(9)}T08:00", "새로 잡은 것", "") and _cols(conn, b) == ("", "", "")  # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)


def test_undoing_a_merge_brings_the_dropped_tags_back(conn):
    """이슈 #20058 — 「사람이 띄울 판」이 안 돌아오면 푸는 순간 승인 대기열이 집는다. 닫을 때 안 떨어진 태그와 닫힌 뒤 붙은 태그는 그대로다."""
    a = _issue(conn, state="open", owner="claude", tags=f"가,{tracker.NO_LAUNCH_TAG},wait:push")
    b = _issue(conn, state="open", tags="나")
    assert tracker.launch_queue(conn) == []
    new = _merged(conn, a, b)
    assert tracker.get(conn, a)["tags"] == "가"
    tracker.update(conn, a, tags="가,다")
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if q.startswith(("UPDATE issue SET", "COMMIT")) else None)
    try:
        assert tracker.merge_rollback(conn, new) == ([a, b], None)
    finally:
        conn.set_trace_callback(None)
    assert tracker.get(conn, a)["tags"] == f"가,다,{tracker.NO_LAUNCH_TAG},wait:push" and tracker.get(conn, b)["tags"] == "나"
    assert tracker.launch_queue(conn) == []
    first = seen[:seen.index("COMMIT")]                          # 태그 없이 열린 순간이 없다 — 태그와 상태가 한 커밋이다
    assert any(tracker.NO_LAUNCH_TAG in q for q in first) and any("state='open'" in q for q in first)
    assert any(f"태그 {tracker.NO_LAUNCH_TAG}, wait:push 되살림" in t for t in _logs(conn, a))
    assert not any("되살림" in t for t in _logs(conn, b))


@pytest.mark.parametrize("woke", ["", "blocked: 자원이 없다"])
def test_undoing_a_merge_brings_tags_and_reservation_in_one_commit(conn, woke):
    """예약에 안 뜬 까닭이 있어도 나눠 쓰지 않는다 — 반만 되살아난 원본이 안 남는다."""
    a, b = _booked(conn, "row", state="open", owner="claude", tags=tracker.NO_LAUNCH_TAG), _issue(conn)
    assert not woke or tracker.resv_woke(conn, a, _day(6), woke)
    new = _merged(conn, a, b)
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if q.startswith(("UPDATE issue SET", "COMMIT")) else None)
    try:
        assert tracker.merge_rollback(conn, new)[1] is None
    finally:
        conn.set_trace_callback(None)
    assert _cols(conn, a) == (_day(6), COND, woke) and tracker.get(conn, a)["tags"] == tracker.NO_LAUNCH_TAG
    assert any("state='open'" in q for q in seen[:seen.index("COMMIT")])


def test_undoing_a_merge_does_not_touch_a_reopened_source(conn):
    """손으로 다시 연 원본은 태그도 상태도 그대로다 — 진행 중으로 연 것을 열림으로 되돌리면 태그 없는 이슈를 대기열이 집는다."""
    a = _issue(conn, state="open", owner="claude", tags=tracker.NO_LAUNCH_TAG)
    b = _issue(conn, state="open")
    new = _merged(conn, a, b)
    tracker.update(conn, a, state="doing")
    assert tracker.merge_rollback(conn, new) == ([b], None)
    row = tracker.get(conn, a)
    assert (row["state"], row["tags"]) == ("doing", "") and tracker.launch_queue(conn) == []
    assert any("이미 다시 열려 있어 그대로 뒀다" in t for t in _logs(conn, a))


def test_a_merge_recorded_before_the_new_columns_still_rolls_back(conn):
    a, b = _booked(conn, "row", tags=tracker.NO_LAUNCH_TAG), _issue(conn)
    new = _merged(conn, a, b)
    conn.executescript("CREATE TABLE old_src (merge_id INTEGER NOT NULL, issue_id INTEGER NOT NULL, prev_state TEXT NOT NULL,"
                       " PRIMARY KEY (merge_id, issue_id));"
                       "INSERT INTO old_src SELECT merge_id, issue_id, prev_state FROM issue_merge_src;"
                       "DROP TABLE issue_merge_src; ALTER TABLE old_src RENAME TO issue_merge_src;")
    other = tracker.connect()
    try:
        assert tracker.merge_rollback(other, new) == ([a, b], None)
        assert tracker.get(other, a)["state"] == "doing" and _cols(other, a) == ("", "", "")
    finally:
        other.close()


# ── 시각·「더 일찍」·「계정 여유가 돌아오면」(이슈 #20485 3-2) ─────────────────────

import json as _json      # noqa: E402

import acctroom          # noqa: E402


def _snap(pct):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}])


def _acct_ev(conn, iid):
    r = conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1",
                     (iid, tracker.ACCT_WAIT_EV)).fetchone()
    return _json.loads(r[0]) if r else None


@pytest.mark.parametrize("hm", ["18:30", "1830"])
def test_book_with_a_time(conn, hm):
    iid = _issue(conn)
    assert resvact.book(conn, iid, _day(1), COND, was="", hm=hm) == (200, f"예약했다 — {_md(1)} 18:30 에 띄운다")
    assert tracker.get(conn, iid)["resv_at"] == f"{_day(1)}T18:30"
    assert _logs(conn, iid)[0] == f"[예약] {_md(1)} 18:30 에 띄운다 — {COND}"


def test_book_short_time_and_default_time(conn):
    iid = _issue(conn)
    assert resvact.book(conn, iid, _day(1), "", was="", hm="830")[0] == 200
    assert tracker.get(conn, iid)["resv_at"] == f"{_day(1)}T08:30"
    tracker.setting_set(conn, "resv.default_time", "18:00")
    other = _issue(conn)
    assert resvact.book(conn, other, _day(1), "", was="")[0] == 200            # 시각 없이 — 설정 「예약 시각 기본값」
    assert tracker.get(conn, other)["resv_at"] == f"{_day(1)}T18:00"


def test_a_bad_time_is_refused_on_the_time_field(conn):
    iid = _issue(conn)
    code, said = _refused(conn, lambda: resvact.book(conn, iid, _day(1), "", was="", hm="25:00"))
    assert code == 400 and said.field == "time" and "시각 꼴이 아니다" in said


def test_the_earliest_time_is_five_minutes_with_a_minute_of_slack(conn, clock):
    iid = _issue(conn)                                            # 지금 07:30
    code, said = _refused(conn, lambda: resvact.book(conn, iid, _day(0), "", was="", hm="07:33"))
    assert code == 400 and said.field == "time" and "5분이 안 남았다" in said
    assert resvact.book(conn, iid, _day(0), "", was="", hm="07:34")[0] == 200     # 서버는 60초를 봐준다(창은 잠근다)
    other = _issue(conn)
    assert resvact.book(conn, other, _day(0), "", was="", hm="07:35")[0] == 200


def test_keeping_a_passed_time_and_editing_only_the_condition(conn, clock):
    iid = _issue(conn)
    assert resvact.book(conn, iid, _day(0), COND, was="", hm="07:40")[0] == 200
    clock("08:00")
    assert resvact.book(conn, iid, _day(0), "다른 것", was=f"{_day(0)}T07:40", hm="07:40") == (200, "예약을 바꿨다 — 다음 차례(10분 안)에 띄운다")
    assert tracker.get(conn, iid)["resv_cond"] == "다른 것"


def test_early_field_writes_the_mark_and_keeps_a_session_mark(conn):
    a, b = _issue(conn), _issue(conn)
    iid = _issue(conn)
    assert resvact.book(conn, iid, _day(2), COND, was="", early=f"#{a}, #{b}")[0] == 200
    assert tracker.get(conn, iid)["resv_cond"] == f"{COND} [깨울 대상: #{a} · #{b}]"
    was = f"{_day(2)}T08:00"
    assert resvact.book(conn, iid, _day(3), "새 조건", was=was)[0] == 200          # 칸을 안 보내면 표지 그대로
    assert tracker.get(conn, iid)["resv_cond"] == f"새 조건 [깨울 대상: #{a} · #{b}]"
    odd = _issue(conn)                                             # 세션이 단 문법 밖 표지도 그대로 둔다
    assert tracker.resv_set(conn, odd, f"{_day(2)}T08:00", f"{COND} [깨울 대상: push 뒤]")
    assert resvact.book(conn, odd, _day(2), COND, was=f"{_day(2)}T08:00", early="push 뒤")[0] == 200
    assert tracker.get(conn, odd)["resv_cond"] == f"{COND} [깨울 대상: push 뒤]"


def test_early_field_refusals_name_the_field(conn):
    iid = _issue(conn)
    code, said = _refused(conn, lambda: resvact.book(conn, iid, _day(2), "", was="", early="#5 판"))
    assert code == 400 and said.field == "early" and "조건 꼴이 아니다" in said
    code, said = _refused(conn, lambda: resvact.book(conn, iid, _day(2), "", was="", early="#999999"))
    assert code == 400 and said.field == "early" and "없다" in said


@pytest.mark.parametrize("pct,tail", [(97, "쓴 양이 90% 밑이 되면 10분 안에 뜬다"), (4, "지금 여유가 있어 다음 차례 07:40 에 뜬다")])
def test_book_room(conn, pct, tail):
    _snap(pct)
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(2)}T18:30", COND)
    assert resvact.book(conn, iid, "room", "먼저 잴 것", was=f"{_day(2)}T18:30") == (200, f"예약을 바꿨다 — 계정 여유가 돌아오면 띄운다. {tail}")
    row = tracker.get(conn, iid)
    assert row["resv_at"] == "" and tracker.WAIT_ACCT_TAG in row["tags"].split(",")
    assert _acct_ev(conn, iid)["wake"] == {"k": 0, "date": "", "room": 1, "cond": "먼저 잴 것"}
    assert reserve.room(conn, row).cond == "먼저 잴 것" and resvact.now_was(conn, row, None) == "room"
    assert _logs(conn, iid)[0] == f"[예약] {_md(2)} 18:30 → 계정 여유가 돌아오면 — 먼저 잴 것"
    assert _kind(conn, iid)["word"] == "예약 · 계정 여유가 돌아오면"


def test_book_room_is_refused_while_usage_is_unknown_or_the_floor_is_off(conn):
    iid = _issue(conn)
    code, said = _refused(conn, lambda: resvact.book(conn, iid, "room", "", was=""))
    assert code == 409 and "계정 사용량을 못 읽어" in said
    _snap(100)
    tracker.setting_set(conn, "launch.acct_floor", "0")
    code, said = _refused(conn, lambda: resvact.book(conn, iid, "room", "", was=""))
    assert code == 409 and "기준이 꺼져" in said


def test_a_room_booking_can_edit_its_condition_while_usage_is_unknown(conn):
    _snap(97)
    iid = _issue(conn)
    assert resvact.book(conn, iid, "room", "처음", was="")[0] == 200
    import config as _config
    import os
    os.remove(_config.ACCT_ROOM_PATH)                              # 이제 못 읽는다
    assert resvact.book(conn, iid, "room", "고침", was="room")[0] == 200
    assert _acct_ev(conn, iid)["wake"]["cond"] == "고침"


def test_room_and_a_time_clear_each_other(conn):
    _snap(97)
    iid = _issue(conn)
    assert resvact.book(conn, iid, "room", "", was="")[0] == 200
    assert resvact.book(conn, iid, _day(1), "", was="room", hm="18:30")[0] == 200       # 계정 여유 위에 날짜
    row = tracker.get(conn, iid)
    assert tracker.WAIT_ACCT_TAG not in row["tags"].split(",") and row["resv_at"] == f"{_day(1)}T18:30"
    assert reserve.room(conn, row) is None
    assert resvact.book(conn, iid, "room", "", was=f"{_day(1)}T18:30")[0] == 200      # 날짜 위에 계정 여유
    assert tracker.get(conn, iid)["resv_at"] == ""


def test_room_over_a_ledger_keeps_the_wait_line_and_drops_the_early_mark(conn):
    _snap(97)
    a = _issue(conn)
    iid = _issue(conn, body=_pans(DONE, f"기다림 {_day(3)} 18:30 — 재기 [깨울 대상: #{a}]"))
    assert resvact.book(conn, iid, "room", "재기", was=f"{_day(3)}T18:30")[0] == 200
    pans = pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])
    assert (pans[1].state, pans[1].date, pans[1].hm, pans[1].cond) == ("기다림", _day(3), "18:30", "재기")
    assert _acct_ev(conn, iid)["wake"] == {"k": 2, "date": f"{_day(3)} 18:30", "room": 1, "cond": "재기"}


def test_was_is_the_stamp_or_room(conn):
    _snap(97)
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, f"{_day(2)}T18:30", COND)
    assert _refused(conn, lambda: resvact.book(conn, iid, _day(3), "", was=f"{_day(2)}T18:00"))[0] == 409   # 시각이 다르다
    assert _refused(conn, lambda: resvact.book(conn, iid, _day(3), "", was=_day(2)))[0] == 409              # 08:00 이 아니다
    old = _issue(conn)
    assert tracker.resv_set(conn, old, _day(2), COND)                                                         # 옛 창의 날짜만 was
    assert resvact.book(conn, old, _day(3), "", was=_day(2))[0] == 200
    room = _issue(conn)
    assert resvact.book(conn, room, "room", "", was="")[0] == 200
    code, said = _refused(conn, lambda: resvact.book(conn, room, _day(3), "", was=""))
    assert code == 409 and "계정 여유가 돌아오면" in said


def test_cancel_a_room_booking(conn):
    _snap(97)
    iid = _issue(conn)
    assert resvact.book(conn, iid, "room", "", was="")[0] == 200
    assert resvact.cancel(conn, iid, was="room")[0] == 200
    row = tracker.get(conn, iid)
    assert tracker.WAIT_ACCT_TAG not in row["tags"].split(",") and tracker.NO_LAUNCH_TAG in row["tags"].split(",")
    assert _logs(conn, iid)[0] == "[예약 취소] 계정 여유가 돌아오면"


def test_room_over_a_past_ledger_booking_with_an_early_mark_is_accepted(conn):
    """지난 때(또는 이미 깨운 때)의 장부 예약은 「더 일찍」 표지를 안 뗀다 — 떼려 하면 `pan_ledger.apply` 가 지난 날짜를 거절해 바꾸기가 막힌다."""
    _snap(97)
    a = _issue(conn)
    for woken in (False, True):
        iid = _issue(conn, body=_pans(DONE, f"기다림 {_day(-3)} — 재기 [깨울 대상: #{a}]"))
        if woken:
            tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(-3)} — backstop")
        assert _of(conn, iid).past
        code, said = resvact.book(conn, iid, "room", "재기", was=f"{_day(-3)}T08:00")
        assert code == 200, said
        assert reserve.room(conn, tracker.get(conn, iid)) is not None
        assert _acct_ev(conn, iid)["wake"]["k"] == 2


def test_cli_room_on_a_pan_carries_the_ledger_wait_as_the_key(conn):
    """`--wait-room --pan k` — 그 판에 기다림 줄이 있으면 그 때가 깨움 열쇠다(비면 깨운 줄이 두 칸 비어 그 날짜에 또 깬다)."""
    _snap(97)
    iid = _issue(conn, body=_pans(DONE, f"기다림 {_day(3)} 18:30 — 재기"))
    assert resvact.put_room(conn, iid, "재기", k=2)[0] == 200
    assert _acct_ev(conn, iid)["wake"] == {"k": 2, "date": f"{_day(3)} 18:30", "room": 1, "cond": "재기"}
    plain = _issue(conn, body=_pans(DONE, ""))                                   # 기다림 줄이 없는 판은 열쇠가 비어도 된다
    assert resvact.put_room(conn, plain, "", k=2)[0] == 200
    assert _acct_ev(conn, plain)["wake"]["date"] == ""
