"""계정 여유 브레이크(이슈 #20259 설계 4.3) — 맡기기·다시 띄우기. 진짜 `_auto_launch` 를 태우고 `run_claude` 만 대역이다."""
import json

import pytest

import acctroom
import batch
import dispatch
import issues
import launchgate
import sessguard
import tracker

HELD = "launch-held: 계정 여유가 없다(a1 주간 95%, 기준 90%) (여유가 돌아오면 관제소가 띄운다)"


@pytest.fixture
def fired(monkeypatch):
    seen = []

    def _run(prompt, seq, *a, issue_id=None, **k):
        seen.append(issue_id)
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", _run)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return seen


def _room(pct):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}])


def _issue(conn, state="open", tags=""):
    iid = tracker.create(conn, "트랙", size="M", tags=tags)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _events(conn, iid):
    return [json.loads(r["detail"]) for r in conn.execute(
        "SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id", (iid, issues.ACCT_WAIT_EV))]


def test_parks_once_and_keeps_the_original_call(conn, fired):
    _room(95)
    iid = _issue(conn, state="doing")
    last = {"model": "sonnet", "effort": "low", "skip_perms": 1, "origin": "launch", "junk": object()}
    assert issues._auto_launch(conn, iid, last, why="합격선 안 이어달리기", by="own") == HELD
    assert issues._auto_launch(conn, iid, last, why="합격선 안 이어달리기", by="own") == HELD   # 5분 tick 이 되풀이해도
    assert fired == [] and tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"].split(",")
    assert [t for t in _logs(conn, iid) if t.startswith(issues.ACCT_WAIT_HEAD)] == [
        f"{issues.ACCT_WAIT_HEAD} 계정 여유가 없다(a1 주간 95%, 기준 90%) — 여유가 돌아오면 관제소가 다시 띄운다"]
    (ev,) = _events(conn, iid)
    assert ev == {"by": "own", "why": "합격선 안 이어달리기",
                  "last": {"model": "sonnet", "effort": "low", "skip_perms": 1, "origin": "launch"},
                  "auto_next": True, "use_preset": True, "skip_perms_override": None, "wake": None,
                  "caller": "", "lease_kind": "", "kind": ""}     # 회차 성격(이슈 #20336) — 이 호출은 성격 없음


def test_park_keeps_the_caller_and_lease_kind(conn, fired):
    """이어달리기(`_continue_round` → caller·lease_kind="continue")를 맡기면 그 둘도 사건에 남는다 — 재개가 같은 가드로 부른다."""
    _room(95)
    iid = _issue(conn, state="doing")
    assert issues._auto_launch(conn, iid, {}, why="합격선 안 이어달리기", by="own",
                               caller="cafe0001", lease_kind="continue") == HELD
    (ev,) = _events(conn, iid)
    assert (ev["caller"], ev["lease_kind"]) == ("cafe0001", "continue")


def _parked_trace(conn, iid):
    tags = (tracker.get(conn, iid)["tags"] or "").split(",")
    return (tracker.WAIT_ACCT_TAG in tags, [t for t in _logs(conn, iid) if t.startswith(issues.ACCT_WAIT_HEAD)],
            _events(conn, iid))


def test_park_with_unserializable_detail_writes_nothing(conn):
    """detail 이 JSON 에 안 실리면 쓰기 앞에서 False — 표식·로그·사건 어느 것도 없다(예외도 안 올린다)."""
    iid = _issue(conn, state="doing")
    assert issues._park_acct(conn, iid, "계정 여유가 없다", {"wake": object()}) is None
    assert _parked_trace(conn, iid) == (False, [], [])


def test_park_db_error_on_event_rolls_back_the_mark(conn, monkeypatch):
    """사건 쓰기가 DB 오류면 표식·로그도 함께 되돌린다 — 사건 없는 표식은 다시 띄울 수 없어 조용히 선다."""
    import sqlite3
    iid = _issue(conn, state="doing")
    real = tracker.add_event

    def _boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_event", _boom)
    assert issues._park_acct(conn, iid, "계정 여유가 없다", {"by": "own"}) is None
    assert _parked_trace(conn, iid) == (False, [], [])
    monkeypatch.setattr(tracker, "add_event", real)     # undo() 는 시험 격리까지 되돌린다 — 이 하나만
    assert issues._park_acct(conn, iid, "계정 여유가 없다", {"by": "own"}) is True   # 되돌린 뒤 다음 tick 은 맡긴다
    assert _parked_trace(conn, iid)[0] and len(_parked_trace(conn, iid)[2]) == 1


def test_park_off_returns_the_line_and_leaves_no_trace(conn, fired):
    _room(95)
    iid = _issue(conn)
    before = _logs(conn, iid)
    assert issues._auto_launch(conn, iid, None, auto_next=False, by="queue", acct_park=False) == HELD
    assert _logs(conn, iid) == before and _events(conn, iid) == []
    assert tracker.WAIT_ACCT_TAG not in (tracker.get(conn, iid)["tags"] or "").split(",")


@pytest.mark.parametrize("by", ["answer", "hand", "daily"])
def test_person_paths_pass_the_brake(conn, fired, by):
    _room(100)
    iid = _issue(conn)
    assert issues._auto_launch(conn, iid, {}, by=by).startswith("launched") and fired == [iid]


def test_room_below_floor_launches(conn, fired):
    _room(50)
    iid = _issue(conn)
    assert issues._auto_launch(conn, iid, {}, by="event").startswith("launched")


def test_queue_launch_gives_back_the_claim_and_waits(conn, fired, monkeypatch):
    """승인 발사(`launch_ready_now`)는 선점을 되돌리고 「대기 — <까닭>」 — 표식도 로그도 없다."""
    _room(95)
    tracker.set_src("web", "판정 칸")              # 담당 클로드는 web 출처만 확정한다(`tracker.OWNER_GATE_OPEN`)
    try:
        iid = tracker.create(conn, "승인됨", size="S", owner="claude")
    finally:
        tracker.clear_src()
    monkeypatch.setattr(tracker, "launch_queue", lambda *a, **k: [{"id": iid}])
    line = issues.launch_ready_now(conn, iid, "시험", live=0)
    assert line == "대기 — 계정 여유가 없다(a1 주간 95%, 기준 90%)"
    assert tracker.get(conn, iid)["state"] == "open" and _events(conn, iid) == []


def test_queue_tick_does_not_even_look_while_blocked(conn, monkeypatch):
    _room(95)
    asked = []
    monkeypatch.setattr(tracker, "launch_queue", lambda *a, **k: asked.append(1) or [])
    assert batch.fill_launch_queue() == (0, "") and asked == []
    _room(50)
    batch.fill_launch_queue()
    assert asked == [1]


def test_slot_tick_does_not_count_sessions_while_blocked(conn, monkeypatch):
    _room(95)
    monkeypatch.setattr(batch, "slot_waiters", lambda *a, **k: [{"id": 1}])
    monkeypatch.setattr(issues, "_spawn_cap", lambda c: (_ for _ in ()).throw(AssertionError("세지 마라")))
    assert batch.resume_on_slot() == (0, "")


def test_self_merge_wake_does_not_rearm_wait_merge(conn, fired):
    """계정 까닭이면 `wait:merge` 를 되달지 않는다 — 표식이 둘이면 다음 착지가 한 번 더 띄운다."""
    _room(95)
    iid = _issue(conn, state="doing", tags="wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail="0")
    outcome, text = batch._resume_self(conn, iid, "abc1234def", "br", 0, "main")
    tags = tracker.get(conn, iid)["tags"].split(",")
    assert outcome == batch.SELF_RESUME_HELD and "계정 여유가 없다" in text
    assert "wait:merge" not in tags and tracker.WAIT_ACCT_TAG in tags
    assert _events(conn, iid)[0]["by"] == "own"
    kinds = [r["kind"] for r in conn.execute(
        "SELECT kind FROM session_event WHERE issue_id=? AND kind IN (?,?) ORDER BY id",
        (iid, issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV))]
    assert kinds == [issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV]        # 자기 대기를 되쓰지 않았다 — 가장 최근은 깨움이다
    summary = f"{batch.SELF_RESUME_TAG} 머지 abc1234def 착지 · {batch.SELF_RESUME_HELD} — "
    (line,) = [t for t in _logs(conn, iid) if t.startswith(summary)]
    assert text == line and line.endswith("계정 여유가 없다(a1 주간 95%, 기준 90%), 계정 여유 대기로 맡겼다")


def test_missed_wake_retry_skips_parked_issues(conn, monkeypatch):
    iid = _issue(conn, tags=f"wait:merge,{tracker.WAIT_ACCT_TAG}")
    batch._note_missed_wake(conn, iid, "failed", 1, "abc1234", "br", 0)
    monkeypatch.setattr(batch, "merge_waiters", lambda c, src, rid=0, **k: ([{"id": iid}], []))
    monkeypatch.setattr(batch, "_launch_waiter", lambda *a, **k: pytest.fail("맡긴 이슈를 다시 밀었다"))
    assert batch.retry_missed_wakes(conn)["waiting"] == 1


def test_date_wake_parks_with_its_pan(conn, fired):
    _room(95)
    today = tracker.today_str()
    iid = _issue(conn, state="doing")
    assert tracker.resv_set(conn, iid, today, "조건")
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    (ev,) = _events(conn, iid)
    assert ev["by"] == "date" and ev["wake"] == {"k": 0, "date": today}


def test_merge_waiter_parked_says_it_was_handed_over(conn, fired):
    """맡긴 머지 대기자의 보류 줄은 「깨우지 않는다」가 아니라 맡겼다고 말한다(preflight F7)."""
    _room(95)
    merged = _issue(conn)
    iid = _issue(conn, tags="wait:merge")
    ok, line = batch._launch_waiter(conn, iid, merged, "abc1234def", f"#{merged} br")
    assert not ok and fired == []
    (held,) = [t for t in _logs(conn, iid) if t.startswith("[머지 재개 보류]")]
    assert held.endswith("계정 여유가 없다(a1 주간 95%, 기준 90%) — 계정 여유 대기로 맡겼다(태그 유지)")


# ── 다시 띄우기 `batch.resume_on_acct`(작업 6) ─────────────────────────

def _park(conn, by="own", **kw):
    iid = _issue(conn, state="doing", **kw)
    assert issues._auto_launch(conn, iid, {"model": "sonnet"}, why="시험", by=by).startswith("launch-held")
    return iid


def test_nothing_parked_is_a_quiet_tick(conn, monkeypatch):
    monkeypatch.setattr(launchgate, "acct_block", lambda *a, **k: pytest.fail("헛조회"))
    assert batch.resume_on_acct() == (0, "")


def test_still_blocked_does_nothing(conn, fired):
    _room(95)
    iid = _park(conn)
    assert batch.resume_on_acct() == (0, "") and fired == []
    assert tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"].split(",")


def test_room_back_launches_oldest_three_with_the_original_path(conn, fired):
    _room(95)
    ids = [_park(conn) for _ in range(4)]
    _room(40)
    n, _summary = batch.resume_on_acct()
    assert n == 3 and fired == ids[:3]
    assert tracker.WAIT_ACCT_TAG in tracker.get(conn, ids[3])["tags"].split(",")
    assert any(t.startswith(batch.ACCT_RESUME_HEAD) for t in _logs(conn, ids[0]))


class _Cut(BaseException):
    """시한을 넘긴 배치 프로세스를 systemd 가 끊은 것."""


@pytest.mark.parametrize("rose", [False, True])
def test_a_tick_cut_while_launching_is_picked_up_later(conn, fired, monkeypatch, rose):
    """표식을 떼고 띄우는 사이 끊기면 그 표식을 되달 사람이 없었다. 먼저 묵기를 기다리고, 그새 떴으면 표식만 거둔다."""
    _room(95)
    first, second = _park(conn), _park(conn)
    _room(40)

    def cut(*_a, **_k):
        raise _Cut
    with monkeypatch.context() as m:
        m.setattr(batch, "_launch_parked", cut)
        with pytest.raises(_Cut):
            batch.resume_on_acct()
    tags = lambda iid: tracker.get(conn, iid)["tags"].split(",")        # noqa: E731
    assert tracker.WAIT_ACCT_TAG not in tags(first) and [r["id"] for r, *_ in batch.acct_waiters(conn)] == [second]
    monkeypatch.setattr(batch, "ACCT_CLAIM_SEC", -5)
    if rose:
        tracker.add_session(conn, first, "t", bg_id="cafe0001", claude_sid="sid-x", origin="launch")
    with monkeypatch.context() as m:                                    # 여유가 없는 차례는 그대로 둔다
        _room(95)
        assert batch.resume_on_acct()[0] == 0 and [r["id"] for r, *_ in batch.acct_waiters(conn)] == [first, second]
        _room(40)
    assert batch.resume_on_acct()[0] == (1 if rose else 2) and fired == ([second] if rose else [first, second])
    assert tracker.WAIT_ACCT_TAG not in tags(first) + tags(second) and batch.acct_waiters(conn) == []


def test_resume_claims_push_and_merge_marks(conn, fired):
    _room(95)
    iid = _park(conn, tags="wait:push,wait:merge")
    _room(40)
    batch.resume_on_acct()
    assert not {"wait:push", "wait:merge", tracker.WAIT_ACCT_TAG} & set(tracker.get(conn, iid)["tags"].split(","))


def test_closed_or_hand_launched_issue_only_loses_the_mark(conn, fired):
    _room(95)
    a, b = _park(conn), _park(conn)
    tracker.update(conn, a, state="done")                          # 완료 전이가 표식을 뗀다 — 대상에서 빠진다
    tracker.add_session(conn, b, "t", bg_id="cafe0001", claude_sid="sid-x", origin="launch")
    _room(40)
    assert batch.resume_on_acct()[0] == 0 and fired == []
    assert tracker.WAIT_ACCT_TAG not in tracker.get(conn, a)["tags"].split(",")   # 닫힌 이슈 — 표식이 없다
    assert tracker.WAIT_ACCT_TAG not in tracker.get(conn, b)["tags"].split(",")
    assert a not in [w[0]["id"] for w in batch.acct_waiters(conn)]


def test_blocked_again_on_resume_keeps_its_place(conn, fired, monkeypatch):
    """재개가 계정 까닭으로 다시 막히면 표식만 되단다 — 새 로그·사건이 없어 처음 맡긴 사건으로 줄 맨 앞을 지킨다."""
    _room(95)
    a, b = _park(conn), _park(conn)
    first = [w[2] for w in batch.acct_waiters(conn)]
    _room(40)
    # 재개 문의는 `launchgate.room_state` 가 스냅숏(40%)으로 답한다(이슈 #20485 3-2) — 대역은 발사 둘의 답이다: a 발사 · b 발사
    answers = iter(["계정 여유가 없다(a1 주간 95%, 기준 90%)", None])
    monkeypatch.setattr(launchgate, "acct_block", lambda *x, **k: next(answers))
    assert batch.resume_on_acct()[0] == 1 and fired == [b]
    assert tracker.WAIT_ACCT_TAG in tracker.get(conn, a)["tags"].split(",")
    assert len([t for t in _logs(conn, a) if t.startswith(issues.ACCT_WAIT_HEAD)]) == 1 and len(_events(conn, a)) == 1
    assert [w[2] for w in batch.acct_waiters(conn)] == first[:1]


def test_date_resume_writes_the_wake_line(conn, fired):
    _room(95)
    today = tracker.today_str()
    iid = _issue(conn, state="doing")
    assert tracker.resv_set(conn, iid, today, "조건")
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    _room(40)
    assert batch.resume_on_acct()[0] == 1
    assert f"{batch.ROW_WAKE_TAG} {today[5:]} — launched" in _logs(conn, iid)


def test_date_resume_clears_the_reservation_so_the_next_wake_skips_it(conn, fired):
    """다음 날 08:00 판 깨우기가 같은 예약을 또 깨우지 않는다 — 예약 칸이 비었다."""
    _room(95)
    today = tracker.today_str()
    iid = _issue(conn, state="doing")
    assert tracker.resv_set(conn, iid, today, "조건")
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    _room(40)
    batch.resume_on_acct()
    assert tracker.get(conn, iid)["resv_at"] == ""
    fired.clear()
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert fired == []


def test_resume_failure_is_a_b1_break(conn, fired, monkeypatch):
    """진짜 실패(`launch-failed`)면 실패 줄 하나 — 사슬 판정이 B1(발사 실패 뒤 재발사 없음)로 세운다(preflight F3)."""
    import chain_state
    _room(95)
    iid = _park(conn)
    _room(40)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launch-failed: rc=1 ssh 끊김")
    assert batch.resume_on_acct() == (0, f"#{iid} launch-failed: rc=1 ssh 끊김")
    (line,) = [t for t in _logs(conn, iid) if t.startswith(batch.ACCT_RESUME_FAIL_HEAD)]
    assert line.endswith("— 표식은 되달지 않는다")
    assert tracker.WAIT_ACCT_TAG not in tracker.get(conn, iid)["tags"].split(",")
    k = chain_state.kind_of(conn, tracker.get(conn, iid), live=set())
    assert k["kind"] == "broken" and k["broken"]["code"] == "B1"


def test_resume_fail_head_is_counted_as_a_launch_miss():
    import next_view
    import pan_check
    assert batch.ACCT_RESUME_FAIL_HEAD in pan_check.LAUNCH_MISS_HEADS
    assert batch.ACCT_RESUME_FAIL_HEAD in next_view.AUTO_MISS_HEADS
    slot = batch._resume_head({"tags": tracker.WAIT_API_TAG}, batch.ACCT_RESUME_FAIL_HEAD)
    assert slot == "[API 자리 재개 실패]" and slot in pan_check.LAUNCH_MISS_HEADS and slot in next_view.AUTO_MISS_HEADS


def test_pan_date_resume_marks_the_pan_woken(conn, fired):
    """장부 판 깨우기면 `[판 깨움] 판 k 날짜 — launched` — `pan_ledger.pan_woken` 이 보고 다음 08:00 이 건너뛴다."""
    import pan_ledger
    _room(95)
    today = tracker.today_str()
    body = ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n\n### 판 1/1 — 판1\n크기: M\n"
            f"상태: 기다림 {today} — 조건\n\n<!-- 이정표:끝 -->\n")
    iid = tracker.create(conn, "트랙", size="M", body=body)
    tracker.update(conn, iid, state="doing")
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert _events(conn, iid)[0]["wake"] == {"k": 1, "date": today} and not pan_ledger.pan_woken(conn, iid, 1, today)
    _room(40)
    assert batch.resume_on_acct()[0] == 1
    assert f"{batch.WAKE_TAG} 판 1 {today} — launched" in _logs(conn, iid) and pan_ledger.pan_woken(conn, iid, 1, today)


# ── 재개가 맡길 때의 호출 그대로 부른다(최종 리뷰 I1) ─────────────────

def test_resume_passes_the_caller_and_lease_kind_back(conn, fired, monkeypatch):
    _room(95)
    iid = _issue(conn, state="doing")
    issues._auto_launch(conn, iid, {}, why="합격선 안 이어달리기", by="own", caller="cafe0001", lease_kind="continue")
    _room(40)
    seen = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: seen.append(k) or "launched · 0a1b2c3d (x)")
    assert batch.resume_on_acct()[0] == 1
    assert (seen[0]["caller"], seen[0]["lease_kind"]) == ("cafe0001", "continue")


def _live(monkeypatch, conn, iid, bg="beef0001", status="busy"):
    """맡기기 **전에** 붙은 산 세션 하나 — 레지스트리에 살아 있고 이슈에 묶였고 일하는 중이다(가드가 멈추지 않고 막는다)."""
    tracker.add_session(conn, iid, "t", bg_id=bg, claude_sid=f"sid-{bg}", origin="launch")
    conn.execute("UPDATE issue_session SET created='2000-01-01T00:00:00' WHERE bg_id=?", (bg,))
    conn.commit()
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{"bg": bg, "sid": f"sid-{bg}", "status": status}])


def test_live_session_on_resume_reattaches_the_mark_in_place(conn, fired, monkeypatch):
    """산 세션이 재발사 가드를 막으면(`launch-blocked`) 표식을 되달아 제자리를 지킨다 — 사람이 다시 띄울 일이 아니다(설계 반목표 1).
    보류 줄은 이슈마다 하루 한 줄이고 B1 로 세우지 않는다."""
    import chain_state
    _room(95)
    iid = _park(conn)
    first = [w[2] for w in batch.acct_waiters(conn)]
    _live(monkeypatch, conn, iid)
    _room(40)
    for _ in range(2):
        n, summary = batch.resume_on_acct()
        assert n == 0 and fired == [] and summary.startswith(f"#{iid} launch-blocked")
    assert tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"].split(",")
    assert [w[2] for w in batch.acct_waiters(conn)] == first and len(_events(conn, iid)) == 1
    held = [t for t in _logs(conn, iid) if t.startswith(batch.ACCT_RESUME_HELD_HEAD)]
    assert len(held) == 1 and "이 이슈에 산 세션이 있다" in held[0] and "launch-blocked" not in held[0]
    assert not any(t.startswith(batch.ACCT_RESUME_FAIL_HEAD) for t in _logs(conn, iid))
    assert chain_state.kind_of(conn, tracker.get(conn, iid), live=set())["kind"] == "wait"     # B1 이 아니다


def test_live_session_hold_does_not_use_up_the_tick(conn, fired, monkeypatch):
    """산 세션에 막힌 것은 한 tick 의 몫(`ACCT_RESUME_MAX`)을 먹지 않는다 — 줄 맨 앞에 서 있어도 뒤의 것이 뜬다."""
    _room(95)
    ids = [_park(conn) for _ in range(4)]
    _live(monkeypatch, conn, ids[0])
    _room(40)
    assert batch.resume_on_acct()[0] == 3 and fired == ids[1:]


def test_once_the_session_ends_the_held_issue_launches(conn, fired, monkeypatch):
    _room(95)
    iid = _park(conn)
    _live(monkeypatch, conn, iid)
    _room(40)
    batch.resume_on_acct()
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    assert batch.resume_on_acct()[0] == 1 and fired == [iid]
    assert tracker.WAIT_ACCT_TAG not in tracker.get(conn, iid)["tags"].split(",")


def test_resume_held_head_is_not_a_launch_miss():
    import next_view
    import pan_check
    assert not batch.ACCT_RESUME_HELD_HEAD.startswith(pan_check.LAUNCH_MISS_HEADS)
    assert not batch.ACCT_RESUME_HELD_HEAD.startswith(next_view.AUTO_MISS_HEADS)


# ── 맡긴 이슈는 다른 재개가 밀지 않는다(최종 리뷰 M1·M2) ───────────────

@pytest.mark.parametrize("where", ["row", "ledger"])
def test_date_wake_skips_a_parked_issue(conn, fired, monkeypatch, where):
    """날짜 깨우기가 맡긴 이슈를 다시 밀면 아침마다 `[잔여 본문]` 을 새로 쓴다 — `resume_on_acct` 몫이다. 이슈 행 예약과 장부 판 둘 다."""
    _room(95)
    today = tracker.today_str()
    if where == "row":
        iid = _issue(conn, state="doing")
        assert tracker.resv_set(conn, iid, today, "조건")
    else:
        body = ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n\n### 판 1/1 — 판1\n크기: M\n"
                f"상태: 기다림 {today} — 조건\n\n<!-- 이정표:끝 -->\n")
        iid = tracker.create(conn, "트랙", size="M", body=body)
        tracker.update(conn, iid, state="doing")
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"].split(",")
    monkeypatch.setattr(batch, "_wake_same_issue", lambda *a, **k: pytest.fail("맡긴 이슈를 다시 깨웠다"))
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)


def test_push_does_not_touch_a_parked_issue(conn, fired, monkeypatch):
    """push 마다 `[push 재개 보류]` 가 쌓이지 않는다 — 맡긴 이슈는 `resume_on_acct` 가 띄우며 `wait:push` 도 뗀다."""
    _room(95)
    iid = _park(conn, tags="wait:push")
    before = _logs(conn, iid)
    monkeypatch.setattr(batch.repos, "repo_key_for", lambda conn, iid: "edge")
    tracker.repo_push_set(conn, "edge", "f" * 40)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: pytest.fail("맡긴 이슈를 push 가 밀었다"))
    batch.resume_on_push(tip="1" * 40, repo="edge")
    assert _logs(conn, iid) == before


@pytest.mark.parametrize("by", launchgate.ACCT_BYS)
def test_brake_uses_next_account_room(conn, by):
    """자동 전환이 켜져 있으면 바꿀 계정의 여유로 판정한다 — 활성 계정이 99% 여도 바꿀 계정이 20% 면 막지 않는다."""
    rows = [{"name": "a1", "weekly_pct": 99, "resets_at": None, "active": True},
            {"name": "a2", "weekly_pct": 20, "resets_at": None, "active": False}]
    acctroom.publish(rows, switch_pct=95, next_name="a2")
    assert launchgate.acct_block(conn, by) is None
    acctroom.publish(rows, switch_pct=95, next_name="")        # 바꿀 계정이 없으면 활성 계정으로 막는다
    assert launchgate.acct_block(conn, by).startswith(launchgate.ACCT_HEAD)


@pytest.mark.parametrize("by", launchgate.ACCT_BYS)
def test_brake_does_not_block_roomy_active_for_busier_next(conn, by):
    """바꿀 계정이 더 썼어도 활성 계정에 여유가 있으면 막지 않는다 — 활성 10%·바꿀 88%·전환 95·기준 85(최종 리뷰 I1)."""
    tracker.setting_set(conn, "launch.acct_floor", "85")
    rows = [{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True},
            {"name": "a2", "weekly_pct": 88, "resets_at": None, "active": False}]
    acctroom.publish(rows, switch_pct=95, next_name="a2")
    assert launchgate.acct_block(conn, by) is None


def test_a_cut_issue_is_not_forgotten_when_the_next_tick_takes_another(conn, fired, monkeypatch):
    """끊긴 뒤 5분이 안 지난 차례가 다른 대기 이슈를 띄워도 앞 이슈의 적힘이 남는다."""
    _room(95)
    first, second = _park(conn), _park(conn)
    _room(40)

    def cut(*_a, **_k):
        raise _Cut
    with monkeypatch.context() as m:
        m.setattr(batch, "_launch_parked", cut)
        with pytest.raises(_Cut):
            batch.resume_on_acct()
    batch.resume_on_acct()
    monkeypatch.setattr(batch, "ACCT_CLAIM_SEC", -5)
    batch.resume_on_acct()
    assert fired == [second, first] and tracker.setting_get(conn, batch.ACCT_CLAIM_KEY) in (None, "")


@pytest.mark.parametrize("state", ["started", "done", "failed"])
def test_a_cut_after_the_launch_row_is_not_launched_again(conn, fired, monkeypatch, state):
    """띄우기 일은 섰는데 회차 행을 적기 전에 끊긴 것. 실패한 일이면 다시 띄운다."""
    _room(95)
    iid = _park(conn)
    _room(40)

    def cut(conn_, iid_, *_a, **_k):
        conn_.execute("INSERT INTO work(executor_id,kind,state,issue_id,created,updated) VALUES('local','launch',?,?,?,?)",
                      (state, iid_, tracker._now(), tracker._now()))
        conn_.commit()
        raise _Cut
    with monkeypatch.context() as m:
        m.setattr(batch, "_launch_parked", cut)
        with pytest.raises(_Cut):
            batch.resume_on_acct()
    monkeypatch.setattr(batch, "ACCT_CLAIM_SEC", -5)
    batch.resume_on_acct()
    batch.resume_on_acct()
    assert fired == ([iid] if state == "failed" else [])
    assert batch.acct_waiters(conn) == []
    said = [t for t in _logs(conn, iid) if t.startswith(batch.ACCT_RESUME_FAIL_HEAD)]
    assert len(said) == (0 if state == "failed" else 1)
