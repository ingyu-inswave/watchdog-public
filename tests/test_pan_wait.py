"""이슈 #1779 판 2 D3 — 판을 날짜까지 기다리게 하고(`issue-followup --wait-until … --cond … --pan …`), 그날
배치 명령 잡 「판 깨우기」가 같은 이슈를 다시 띄운다.

남은 판이 모두 기다림이면 사건 `resv_on` 을 남기고 부른 세션의 정지를 예약한다. 이슈 상태는 쓰지 않는다 — 보류는 사람만
세운다(이슈 #20018). 닫힌 이슈만 진행으로 다시 연다. 깨우기는 날짜가 지난 판도 깨우고(타이머를 놓친 날·배포) 같은 (이슈,
판, 날짜)는 한 번만 깨운다. 사람이 세운 보류·결정 때문에 선 보류는 깨우지 않고, 판 2 앞의 기계가 세운 기다림 보류
(`pan_wait_block`)는 풀고 깨운다. 발사는 `batch._wake_same_issue` 를 지난다 — 여기서는
대역이다."""
import datetime
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch
import hold_review
import issues
import pan_ledger
import reserve
import tracker
from config import OPS_SVC_BASE

BG = "aaaa1111"
COND = "현장에서 한 주 돈 뒤"


def _ledger(s1="상태: 진행", s2=""):
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
            f"### 판 1/2 — 앞 판\n크기: M\n{s1}\n\n"
            f"### 판 2/2 — 뒤 판\n크기: M\n{s2}\n<!-- 이정표:끝 -->\n")


def _in(days):
    return (datetime.date.today() + datetime.timedelta(days=days)).isoformat()


def _issue(conn, body, bound=True, state="open"):
    iid = tracker.create(conn, "트랙", size="L", body=body)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if bound:
        tracker.add_session(conn, iid, "t", bg_id=BG)
    return iid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _events(conn, iid):
    return [(r["kind"], r["bg_id"], r["detail"]) for r in conn.execute(
        "SELECT kind, bg_id, detail FROM session_event WHERE issue_id=? AND kind IN (?,?,?,?,?) ORDER BY id",
        (iid, pan_ledger.RESV_ON_EV, pan_ledger.WAIT_BLOCK_EV, pan_ledger.WAIT_UNBLOCK_EV, "decision_block", "decision_unblock"))]


def _stops(conn, iid):
    return [json.loads(r["payload"])["bg_id"] for r in conn.execute(
        "SELECT payload FROM work WHERE kind='stop' AND issue_id=?", (iid,))]


def _pans(conn, iid):
    return {p.k: p for p in pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])}


@pytest.fixture
def no_launch(monkeypatch):
    """`_handoff_wait_until` 는 띄우지 않는다 — 띄우면 시험이 깬다."""
    def _boom(*a, **k):
        raise AssertionError("기다림은 발사하지 않는다")
    monkeypatch.setattr(issues, "_auto_launch", _boom)


@pytest.fixture
def wakes(monkeypatch):
    seen = []

    def _wake(conn, iid, head, *, why, by, live_text="", unknown_head=""):
        seen.append({"iid": iid, "head": head, "why": why, "live": live_text, "by": by,
                     "state": tracker.get(conn, iid)["state"]})
        return "launched", "launched · zzzz9999"
    monkeypatch.setattr(batch, "_wake_same_issue", _wake)
    return seen


# ── 기다림 걸기 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["open", "doing"])
def test_wait_until_writes_status_and_marks_event_without_holding(conn, no_launch, state):
    """판 2 를 하는 중에 판 1 은 끝났고 판 2 가 기다림이면 남은 판이 모두 기다림 — 사건을 남기고 정지를 예약한다. 이슈 상태는
    그대로다(보류는 사람만 세운다)."""
    iid = _issue(conn, _ledger("상태: 안 함 1.1", "상태: 진행"), state=state)
    day = _in(10)
    code, text = issues.handle_handoff_api(iid, "판 2 기다림", "인계문 본문", bg=BG,
                                           wait_until=day, cond=COND, pan="2")
    assert code == 200, text
    lines = text.splitlines()
    assert lines[0] == f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"
    assert lines[1] == f"예약 — 판 2 를 {day} 에 다시 띄운다. 이 세션은 곧 정지한다"
    assert any(ln.startswith("stop-work: #") and ln.endswith(f" {BG}") for ln in lines), text
    p = _pans(conn, iid)[2]
    assert (p.state, p.date, p.cond) == ("기다림", day, COND)
    assert tracker.get(conn, iid)["state"] == state and "보류" not in text
    assert _events(conn, iid) == [(pan_ledger.RESV_ON_EV, BG, f"2:{day}")]
    assert reserve.of(conn, tracker.get(conn, iid)).at == day
    assert tracker.launch_queue(conn) == []
    logs = _logs(conn, iid)
    assert any(t.startswith(f"{pan_ledger.LOG_TAG} 판 2: 진행 → 기다림 {day} — {COND}") for t in logs), logs
    assert logs.count("[잔여] 판 2 기다림") == 1
    assert logs.count(f"{issues.CONTINUE_BODY_TAG} 인계문 본문") == 1
    assert _stops(conn, iid) == [BG]
    assert conn.execute("SELECT COUNT(*) FROM issue_task WHERE parent_id=?", (iid,)).fetchone()[0] == 0


def test_wait_until_unbound_caller_is_told_to_stop_itself(conn, no_launch):
    iid = _issue(conn, _ledger("상태: 진행", "상태: 끝남 abc1234"), bound=False)
    day = _in(3)
    code, text = issues.handle_handoff_api(iid, "판 1 기다림", "", bg="bbbb2222",
                                           wait_until=day, cond=COND)
    assert code == 200, text
    # 정지를 예약하지 않은 응답은 정지를 말하지 않는다(판 3 Task 16-1) — 머리 줄과 뒤 줄이 어긋나지 않게.
    assert text.splitlines()[1] == f"예약 — 판 1 를 {day} 에 다시 띄운다."
    assert "곧 정지한다" not in text and "stop-work:" not in text
    assert "부른 세션을 몰라 정지를 예약하지 않았다 — 스스로 멈춰라" in text
    assert _stops(conn, iid) == []
    assert tracker.get(conn, iid)["state"] == "open"


def test_wait_until_stop_failed_does_not_say_stopping(conn, no_launch, monkeypatch):
    """묶인 세션이라도 정지 예약이 실패하면(`stop-failed:`) 머리 줄은 정지를 말하지 않는다(판 3 Task 16-1)."""
    import dispatch

    def _fail(*a, **k):
        raise LookupError("세션 없음")
    monkeypatch.setattr(dispatch, "schedule_stop", _fail)
    iid = _issue(conn, _ledger("상태: 진행", "상태: 끝남 abc1234"))
    day = _in(3)
    code, text = issues.handle_handoff_api(iid, "판 1 기다림", "", bg=BG, wait_until=day, cond=COND)
    assert code == 200, text
    assert text.splitlines()[1] == f"예약 — 판 1 를 {day} 에 다시 띄운다."
    assert "곧 정지한다" not in text
    assert f"stop-failed: {BG} 세션 없음 — 스스로 멈춰라" in text


def test_wait_until_with_actionable_pan_left_goes_on(conn, no_launch):
    iid = _issue(conn, _ledger("상태: 진행", ""))
    day = _in(5)
    code, text = issues.handle_handoff_api(iid, "판 1 기다림", "", bg=BG, wait_until=day, cond=COND)
    assert code == 200, text
    lines = text.splitlines()
    assert lines[0] == f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"
    assert lines[1] == "판 1 기다림 — 이어서 판 2 를 하라"
    assert _pans(conn, iid)[1].state == "기다림"
    assert tracker.get(conn, iid)["state"] == "open"
    assert _events(conn, iid) == []
    assert _stops(conn, iid) == []


@pytest.mark.parametrize("s2,said", [("상태: 끝남 abc1234", "예약 — 판 1 를"), ("", "이어서 판 2 를 하라")])
def test_wait_until_reopens_a_closed_issue_as_doing(conn, no_launch, s2, said):
    """닫힌 채 두면 깨우기(`state<>'done'`)가 영영 안 본다(#1863). 열림이면 담당이 클로드일 때 승인 대기열이 집으므로 진행이다 —
    할 판이 남았을 때도 연다."""
    iid = _issue(conn, _ledger("상태: 진행", s2))
    conn.execute("UPDATE issue SET owner='claude' WHERE id=?", (iid,))
    tracker.update(conn, iid, state="done", end_kind="완료")
    code, text = issues.handle_handoff_api(iid, "다시 잰다", "", bg=BG, wait_until=_in(5), cond=COND, pan="1")
    assert code == 200 and said in text and "다시 열었다" in text, text
    row = tracker.get(conn, iid)
    assert (row["state"], row["done_at"], row["end_kind"]) == ("doing", None, "")
    assert [t for t in _logs(conn, iid) if t.startswith("[다시 열기] ")] == [
        "[다시 열기] 닫힌 이슈에 다음 회차를 이어붙였다 — 다시 잰다"]
    assert tracker.launch_queue(conn) == []


def test_a_refused_wait_leaves_a_closed_issue_closed(conn, no_launch):
    iid = _issue(conn, _ledger("상태: 진행", ""))
    tracker.update(conn, iid, state="done", end_kind="완료")
    before = _logs(conn, iid)
    for until, cond, pan in ((_in(-1), COND, "1"), (_in(3), "", "1"), (_in(3), COND, "9")):
        assert issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=until, cond=cond, pan=pan)[0] in (400, 409)
    assert tracker.get(conn, iid)["state"] == "done" and _logs(conn, iid) == before


def test_booking_over_a_human_hold_keeps_it_a_human_hold(conn, no_launch, wakes):
    """사람 보류 위에 세션이 예약을 걸어도 그 보류는 사람 것이다 — 옛 사건(`pan_wait_block`)을 쓰면 그날 저절로 풀린다."""
    today = _in(0)
    iid = _issue(conn, _ledger("상태: 끝남 abc1234", "상태: 진행"), state="hold")
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=today, cond=COND, pan="2")
    assert code == 200 and "사람이 보류했다 — 풀어야 그날 뜬다" in text.splitlines(), text
    assert tracker.get(conn, iid)["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, iid)
    _ok, line = batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert wakes == [] and line.endswith("사람 보류라 안 깨움 1") and tracker.get(conn, iid)["state"] == "hold"


def test_booking_over_an_old_machine_hold_is_still_released_that_day(conn, no_launch, wakes):
    """판 2 앞의 기계가 세운 기다림 보류 — 날짜만 바꿔 다시 걸어도 우리 것이고 그날 풀려 뜬다."""
    today = _in(0)
    iid = _waiting(conn, _in(4))
    code, text = issues.handle_handoff_api(iid, "앞당김", "", bg=BG, wait_until=today, cond=COND, pan="2")
    assert code == 200 and "사람이 보류했다" not in text, text
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert [w["iid"] for w in wakes] == [iid] and tracker.get(conn, iid)["state"] == "doing"


def test_wait_until_default_date_is_28_days(conn, no_launch):
    iid = _issue(conn, _ledger("상태: 진행", "상태: 끝남 abc1234"))
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until="1", cond=COND, pan="1")
    assert code == 200, text
    want = (datetime.date.today() + datetime.timedelta(days=hold_review.REVIEW_DAYS)).isoformat()
    assert _pans(conn, iid)[1].date == want
    assert f"판 1 를 {want} 에" in text


@pytest.mark.parametrize("until,cond,pan", [
    ("2020-01-01", COND, "1"),          # 지난 날짜
    ("12/09", COND, "1"),               # 꼴 아님
    ("2026-02-30", COND, "1"),          # 없는 날
    ("", COND, "1"),                    # --wait-until 없이 --cond
    ("1", "", "1"),                     # 조건 없음
    ("1", "  ", "1"),                   # 빈 조건
    ("1", "둘\n줄", "1"),               # 한 줄이 아니다
    ("1", COND, "x"),                   # 판 번호 꼴 아님
])
def test_wait_until_past_date_or_empty_cond_refused(conn, no_launch, until, cond, pan):
    body = _ledger("상태: 진행", "")
    iid = _issue(conn, body)
    before = _logs(conn, iid)
    code, text = issues.handle_handoff_api(iid, "기다림", "본문", bg=BG, wait_until=until, cond=cond, pan=pan)
    assert code == 400, text
    assert tracker.get(conn, iid)["body"] == body
    assert tracker.get(conn, iid)["state"] == "open"
    assert _logs(conn, iid) == before and _events(conn, iid) == []


def test_wait_until_without_ledger_refused(conn, no_launch):
    plain = _issue(conn, "판 장부 없는 본문")
    scoped = _issue(conn, issues.apply_scope("", "합격선\n- 밖: 다른 일"))
    for iid in (plain, scoped):
        before = _logs(conn, iid)
        code, text = issues.handle_handoff_api(iid, "기다림", "본문", bg=BG, wait_until=_in(3), cond=COND, pan="1")
        assert code == 409, text
        assert _logs(conn, iid) == before
        assert conn.execute("SELECT COUNT(*) FROM issue_task WHERE parent_id=?", (iid,)).fetchone()[0] == 0


def test_wait_until_without_pan_needs_a_doing_pan(conn, no_launch):
    iid = _issue(conn, _ledger("", ""))
    before = _logs(conn, iid)
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=_in(3), cond=COND)
    assert code == 409 and "--pan 으로 기다릴 판을 정하라" in text, text
    assert _logs(conn, iid) == before
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=_in(3), cond=COND, pan="9")
    assert code == 409, text
    assert _logs(conn, iid) == before


@pytest.mark.parametrize("extra", [{"wait_merge": "1"}, {"wait_push": "1"}, {"outside": "밖"},
                                   {"replace": "갈아탐"}, {"launch": "0"}])
def test_wait_until_with_other_handoff_axis_refused(conn, no_launch, extra):
    iid = _issue(conn, _ledger("상태: 진행", ""))
    before = _logs(conn, iid)
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=_in(3), cond=COND, **extra)
    assert code == 400, text
    assert _logs(conn, iid) == before


# ── 날짜 깨우기 ───────────────────────────────────────────────────────

def _waiting(conn, day, *, ours=True, state="hold"):
    iid = _issue(conn, _ledger("상태: 끝남 abc1234", f"상태: 기다림 {day} — {COND}"), state=state)
    if ours:
        tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid, bg_id=BG, detail=f"2:{day}")
    return iid


def test_wake_launches_on_due_date(conn, wakes):
    iid = _waiting(conn, "2026-12-09")
    before = _waiting(conn, "2026-12-10")          # 아직 날이 아니다
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok is True
    assert line == "판 깨움 1건 · 전달 0 · 막힘 0 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0"
    assert [(w["iid"], w["why"], w["state"]) for w in wakes] == [(iid, "판 깨우기", "doing")]
    head = wakes[0]["head"]
    assert head.startswith(f"판 2 의 기다림 날짜(2026-12-09)가 됐다. 조건 「{COND}」을 재라. "
                           f"찼으면 `{{wd_bin}}/issue-pan {iid} 2 진행` 으로 판을 잇고, 아직이면 "
                           f"`{{wd_bin}}/issue-followup {iid} \"<제목>\" --wait-until <새 날짜> --cond \"<조건>\" "
                           "--pan 2` 로 다시 기다리고, 사람만 아는 조건이면 결정을 올려라.")
    assert "refs/handoff/" not in head            # 머지 요청이 없으면 되살리기 줄도 없다
    assert wakes[0]["by"] == "date"
    assert tracker.get(conn, iid)["state"] == "doing"       # 열림으로 풀면 안 떴을 때 새 일감처럼 선다
    assert _events(conn, iid)[-1][0] == pan_ledger.WAIT_UNBLOCK_EV
    assert pan_ledger.wait_hold_is_ours(conn, iid) is False
    assert "[판 깨움] 판 2 2026-12-09 — launched" in _logs(conn, iid)
    assert tracker.get(conn, before)["state"] == "hold" and not any(
        t.startswith(batch.WAKE_TAG) for t in _logs(conn, before))


def test_wake_head_carries_restore_line_of_last_merge_request(conn, wakes):
    iid = _waiting(conn, "2026-12-09")
    assert tracker.merge_req_create(conn, iid, "i1-old", "초록", base="develop")
    assert tracker.merge_req_create(conn, iid, "i1-new", "초록", base="main")
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    head = wakes[0]["head"]
    assert head.endswith("\n" + batch._restore_line("i1-new", "main"))
    # 날짜 깨우기와 달리 착지 깨우기는 판을 안 닫은 착지에만 같은 줄을 싣는다(이슈 #2006)
    assert batch._self_resume_head(0, "abc", "i1-new", "main").endswith("\n" + batch._restore_line("i1-new", "main"))
    assert "handoff-relay restore" not in batch._self_resume_head(2, "abc", "i1-new", "main")


def test_wake_live_text_has_no_restore_line(conn, wakes):
    """산 세션에 전하는 글은 판 깨움 문장으로 시작하고 되살리기 줄이 없다(최종 리뷰 I2) — 그 세션은 제 워크트리에서
    잇는다. 발사 회차의 머리는 되살리기 줄을 그대로 싣는다."""
    iid = _waiting(conn, "2026-12-09")
    assert tracker.merge_req_create(conn, iid, "i1-new", "초록", base="main")
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    w = wakes[0]
    assert w["head"].endswith("\n" + batch._restore_line("i1-new", "main"))
    first = w["head"].split("\n")[0]
    assert first.startswith("판 2 의 기다림 날짜(2026-12-09)가 됐다.")
    assert w["live"].startswith(first + "\n")
    assert "handoff-relay restore" not in w["live"] and "refs/handoff/" not in w["live"]
    assert "지금 자리에서 이어라" in w["live"]


def test_wake_registry_outage_is_retried_next_run(conn, monkeypatch):
    """레지스트리를 못 읽어(`unknown`) 못 깨운 날은 깨운 머리가 아니라 실패 줄이다 — 다음 실행이 다시 깨운다. 막힘·
    백스톱은 깨운 것으로 남는다(계획 그대로, 매일 점검이 줍는다).

    그 실패 줄은 날짜 깨우기 머리 한 줄이다(판 3 Task 16-4) — `_wake_same_issue` 가 착지 깨우기 머리
    (`[머지 재개] 같은 이슈 — …`)를 남기지 않고, 같은 사건에 두 줄을 남기지 않는다."""
    import sessguard
    broken = [True]

    def _rows(*a, **k):
        if broken[0]:
            raise sessguard.RegistryError("폴더를 못 읽음")
        return []
    monkeypatch.setattr(sessguard, "registry_rows", _rows)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    iid = _waiting(conn, "2026-12-09")
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok and line == "판 깨움 1건 · 전달 0 · 막힘 1 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0"
    logs = _logs(conn, iid)
    fail = [t for t in logs if "세션 확인 실패" in t or t.startswith(pan_ledger.WAKE_FAIL_TAG)]
    assert fail == ["[판 깨움 실패] 판 2 2026-12-09 — 세션 확인 실패, 띄우지 않음: 폴더를 못 읽음"], logs
    assert not any(t.startswith(batch.SELF_RESUME_TAG) for t in logs), logs
    assert not any(t.startswith(f"{batch.WAKE_TAG} 판 2 2026-12-09") for t in logs)
    assert not pan_ledger.pan_woken(conn, iid, 2, "2026-12-09")       # 실패 머리는 깨운 머리가 아니다 — 다음 날 다시
    broken[0] = False
    ok, line = batch.wake_waiting_pans(now="2026-12-10T08:00:00", conn=conn)
    assert line.startswith("판 깨움 1건")
    assert "[판 깨움] 판 2 2026-12-09 — launched" in _logs(conn, iid)
    assert pan_ledger.pan_woken(conn, iid, 2, "2026-12-09")


def test_wake_cond_is_protected_from_placeholder_fill(conn, wakes):
    import prompt_pieces
    iid = _issue(conn, _ledger("상태: 끝남 abc1234", "상태: 기다림 2026-12-09 — {wd_nope} 가 오면"), state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    filled = prompt_pieces.fill_machine(wakes[0]["head"], {"wd_bin": "/b", "wd_dir": "/d", "wd_ctx": "c"})
    assert "조건 「{wd_nope} 가 오면」" in filled and "`/b/issue-pan" in filled


def test_past_due_pan_is_woken_once(conn, wakes):
    """타이머를 놓친 날(배포·꺼짐)의 기다림도 다음 실행이 깨우고, 같은 (이슈, 판, 날짜)는 다시 깨우지 않는다."""
    iid = _waiting(conn, "2026-12-06")             # 사흘 전 날짜 — 그날들 실행이 없었다
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok and line.startswith("판 깨움 1건")
    assert [w["iid"] for w in wakes] == [iid]
    assert "[판 깨움] 판 2 2026-12-06 — launched" in _logs(conn, iid)
    # 다음 날 — 판은 여전히 기다림(세션이 아직 안 바꿨다)이고 보류도 풀렸지만 다시 깨우지 않는다
    tracker.update(conn, iid, state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    ok, line = batch.wake_waiting_pans(now="2026-12-10T08:00:00", conn=conn)
    assert ok and line == "판 깨움 0건 · 전달 0 · 막힘 0 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0"
    assert len(wakes) == 1
    assert sum(t.startswith(f"{batch.WAKE_TAG} 판 2 2026-12-06") for t in _logs(conn, iid)) == 1
    # 세션이 새 날짜로 다시 기다리면 그 날짜에 또 깨운다
    body = pan_ledger.set_status(tracker.get(conn, iid)["body"], 2, f"기다림 2026-12-20 — {COND}")
    tracker.update(conn, iid, body=body)
    batch.wake_waiting_pans(now="2026-12-20T08:00:00", conn=conn)
    assert len(wakes) == 2


def test_human_hold_is_not_woken(conn, wakes):
    iid = _waiting(conn, "2026-12-09", ours=False)
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok and line == "판 깨움 0건 · 전달 0 · 막힘 0 · 막혀서 미룸 0 · 사람 보류라 안 깨움 1"
    assert wakes == []
    assert tracker.get(conn, iid)["state"] == "hold"
    assert _events(conn, iid) == []
    assert not any(t.startswith(batch.WAKE_TAG) for t in _logs(conn, iid))


def test_decision_hold_is_not_woken(conn, wakes):
    iid = _waiting(conn, "2026-12-09")
    tracker.add_event(conn, "decision_block", issue_id=iid, detail="k")
    assert pan_ledger.wait_hold_is_ours(conn, iid) is False
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert wakes == []
    assert tracker.get(conn, iid)["state"] == "hold"
    # 결정이 풀린 뒤에도 가장 최근 사건은 결정 쪽이다 — 결정 풀림 길이 이슈를 연다
    tracker.add_event(conn, "decision_unblock", issue_id=iid)
    assert pan_ledger.wait_hold_is_ours(conn, iid) is False


def test_open_issue_with_due_pan_is_woken_without_event(conn, wakes):
    iid = _waiting(conn, "2026-12-09", ours=False, state="doing")
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert [w["iid"] for w in wakes] == [iid]
    assert tracker.get(conn, iid)["state"] == "doing"
    assert _events(conn, iid) == []


def test_done_issue_and_plain_issue_not_woken(conn, wakes):
    done = _waiting(conn, "2026-12-09", state="done")
    plain = _issue(conn, "기다림 2026-12-09 — 장부 밖 글")
    batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert wakes == []
    assert not any(t.startswith(batch.WAKE_TAG) for t in _logs(conn, done) + _logs(conn, plain))


def test_wake_counts_outcomes(conn, monkeypatch):
    outs = iter([("delivered", "[x]"), ("blocked", "launch-blocked: 자원"), ("backstop", "[이어가기 백스톱]"),
                 ("held", "12-20 까지 보관 중이다")])
    monkeypatch.setattr(batch, "_wake_same_issue",
                        lambda conn, iid, head, *, why, by, live_text="", unknown_head="": next(outs))
    a, b, c, d = (_waiting(conn, "2026-12-09") for _ in range(4))
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok and line == "판 깨움 3건 · 전달 1 · 막힘 2 · 막혀서 미룸 1 · 사람 보류라 안 깨움 0"
    assert "[판 깨움] 판 2 2026-12-09 — delivered" in _logs(conn, a)
    assert any(t.startswith("[판 깨움] 판 2 2026-12-09 — blocked") for t in _logs(conn, b))
    assert "[판 깨움] 판 2 2026-12-09 — backstop" in _logs(conn, c)
    assert not any(t.startswith(batch.WAKE_TAG) for t in _logs(conn, d))        # 막혀서 미룬 것은 깨운 것이 아니다


# ── 배치 카탈로그·발사문·닫기 거절문 ─────────────────────────────────────

def test_catalog_seeds_pan_wake_command_job(conn):
    item = batch.CATALOG["pan-wake"]
    assert item == {"name": "판 깨우기", "action": "command", "run": "pan_wake", "seed": [("*", "08:00")]}
    assert batch.RUNNERS["pan_wake"] is batch.wake_waiting_pans
    batch.ensure_catalog_jobs(conn, "2026-12-09T07:00:00")
    job = next(j for j in tracker.batch_jobs(conn) if j.get("catalog_key") == "pan-wake")
    assert job["name"] == "판 깨우기" and job["enabled"] == 1
    assert batch.CATALOG[job["catalog_key"]]["action"] == "command"
    assert [(s["dow"], s["at"]) for s in tracker.batch_schedules(conn, job["id"])] == [("*", "08:00")]


def test_pan_wake_runs_through_command_runner(monkeypatch):
    """명령 잡 길(`run_plugin_job`)이 인자 없이 부른다 — 기본 conn·오늘로 돈다."""
    seen = []
    monkeypatch.setitem(batch.RUNNERS, "pan_wake", lambda: seen.append(1) or (True, "판 깨움 0건"))
    (ok, detail), state, _res = batch.run_plugin_job({"job": "pan-wake"})
    assert ok and state == "done" and seen == [1]
    assert batch.wake_waiting_pans() == (True, "판 깨움 0건 · 전달 0 · 막힘 0 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0")


def test_prompt_block_teaches_wait_until():
    text = pan_ledger.prompt_block(_ledger(), 7)
    assert ('- 세션이 기다릴 수 없는 조건이 남았으면 `{wd_bin}/issue-followup 7 "<제목>" --wait-until <날짜> '
            '--cond "<조건>" --pan <판>` 으로 넘긴다 — 그날 관제소가 같은 이슈를 다시 띄운다. 날짜로 말할 수 없는 '
            '조건이면 다시 잴 날짜(기본 28일 뒤)를 단다.\n') in text
    assert pan_ledger.prompt_block("장부 없는 본문", 7) == ""


def test_close_gate_line3_names_wait_until_with_pan(conn):
    iid = tracker.create(conn, "트랙", size="L", body=_ledger())
    why = pan_ledger.close_gate(conn, iid, "/opt/wd/bin")
    assert (f'  3. 아직 남았으면 닫지 마라 — 판 머지를 올렸으면 /opt/wd/bin/issue-followup {iid} "<제목>" '
            '--wait-merge, 조건이 남았으면 --wait-until <날짜> --cond "<조건>" --pan <판>.') in why.splitlines()


# ── CLI·라우트 ────────────────────────────────────────────────────────

def _load_cli():
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-followup")
    loader = importlib.machinery.SourceFileLoader("issue_followup_cli_pan_wait", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_cli_split_wait_until():
    cli = _load_cli()
    rest, until, cond, pan = cli.split_wait_until(
        ["x", "12", "제목", "--wait-until", "2026-12-09", "--cond", "조건 글", "--pan", "2"])
    assert (rest, until, cond, pan) == (["x", "12", "제목"], "2026-12-09", "조건 글", "2")
    # 값 없이 쓰면 「1」(서버가 오늘 + 28일)
    rest, until, cond, pan = cli.split_wait_until(["x", "12", "--wait-until", "제목", "--cond", "c"])
    assert (rest, until, cond, pan) == (["x", "12", "제목"], "1", "c", "")
    rest, until, _c, _p = cli.split_wait_until(["x", "12", "제목", "--cond", "c", "--wait-until"])
    assert (rest, until) == (["x", "12", "제목"], "1")
    # 값 자리의 플래그는 옵션이 아니다(--body 의 값)
    rest, until, _c, _p = cli.split_wait_until(["x", "12", "제목", "--body", "--wait-until"])
    assert until == "" and rest == ["x", "12", "제목", "--body", "--wait-until"]
    for bad in (["x", "12", "제목", "--cond"], ["x", "12", "제목", "--cond", " "],
                ["x", "12", "제목", "--pan", "둘"], ["x", "12", "제목", "--pan"]):
        with pytest.raises(SystemExit):
            cli.split_wait_until(bad)


@pytest.mark.parametrize("argv", [
    ["x", "12", "제목", "--cond", "c"],                                   # --wait-until 없이 --cond
    ["x", "12", "제목", "--pan", "2"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--wait-merge"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--wait-push"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--no-launch"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--outside", "밖"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--replace", "갈아탐"],
])
def test_cli_wait_until_combinations_are_usage(argv):
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert str(e.value) == cli.USAGE


def test_cli_sends_wait_until_queries(monkeypatch):
    cli = _load_cli()
    sent = []

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return b"continue #12 - x"

    monkeypatch.setattr(cli, "cli_token", lambda: ("tok", "https://fake"))
    monkeypatch.setattr(cli, "cli_request", lambda name, path, **k: sent.append(path) or _R())
    cli.main(["x", "12", "판 기다림", "--wait-until", "--cond", "조건 글", "--pan", "2"])
    import urllib.parse
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(sent[0]).query)
    assert sent[0].startswith("/issues/12/handoff?")
    assert qs["wait_until"] == ["1"] and qs["cond"] == ["조건 글"] and qs["pan"] == ["2"]
    assert "wait_merge" not in qs


def test_route_passes_wait_until_to_the_handler(tmp_path, monkeypatch):
    """`POST /issues/<id>/handoff?wait_until=…&cond=…&pan=…` 가 핸들러로 간다 — 빠지면 기다림이 보통 이어가기로
    떨어져 그 자리에서 다음 회차가 뜬다."""
    import urllib.parse
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · xxxx")
    c0 = tracker.connect()
    iid = _issue(c0, _ledger("상태: 진행", "상태: 끝남 abc1234"), bound=False)
    c0.close()
    day = _in(4)
    q = urllib.parse.urlencode({"title": "기다림", "wait_until": day, "cond": COND, "pan": "1"})
    with LiveConsole() as c:
        req = urllib.request.Request(c.base + f"/issues/{iid}/handoff?{q}", data="본문".encode("utf-8"),
                                     method="POST", headers={"X-Watchdog-Token": "tok"})
        with urllib.request.urlopen(req, timeout=10) as r:
            code, text = r.status, r.read().decode("utf-8", "replace")
    assert code == 200 and text.splitlines()[1] == f"예약 — 판 1 를 {day} 에 다시 띄운다.", text
    assert "부른 세션을 몰라 정지를 예약하지 않았다 — 스스로 멈춰라" in text
    c1 = tracker.connect()
    try:
        assert tracker.get(c1, iid)["state"] == "open"
        assert _pans(c1, iid)[1].date == day
    finally:
        c1.close()


# ── 수리 1회차 — 깨운 날짜로 다시 기다리기·이슈마다 격리 ─────────────────────

def test_rewait_on_already_woken_date_refused(conn, wakes, no_launch):
    """깨운 (판, 날짜)로 다시 기다리면 영영 안 깨운다 — 400 이고 아무것도 남기지 않는다."""
    today = datetime.date.today().isoformat()
    iid = _waiting(conn, today)
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert len(wakes) == 1 and pan_ledger.pan_woken(conn, iid, 2, today)
    row = tracker.get(conn, iid)
    before = (row["state"], row["body"], _logs(conn, iid), _events(conn, iid))
    code, text = issues.handle_handoff_api(iid, "다시 기다림", "", bg=BG, wait_until=today, cond=COND, pan="2")
    assert code == 400 and "그 날짜는 이미 깨웠다" in text, text
    row = tracker.get(conn, iid)
    assert (row["state"], row["body"], _logs(conn, iid), _events(conn, iid)) == before
    # 더 늦은 날짜는 받는다
    code, text = issues.handle_handoff_api(iid, "다시 기다림", "", bg=BG, wait_until=_in(1), cond=COND, pan="2")
    assert code == 200, text


def test_wait_until_takes_off_an_old_no_launch_mark(conn, no_launch):
    """#2118 꼴(이슈 #20018) — 앞서 `--no-launch` 로 넘긴 표식이 남으면 그날 08:00 에 발사가 거절된다. 거절한 요청은 안 뗀다."""
    iid = _issue(conn, _ledger("상태: 끝남 abc1234", "상태: 진행"))
    tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    code, _text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=_in(-1), cond=COND, pan="2")
    assert code == 400 and tracker.NO_LAUNCH_TAG in tracker.get(conn, iid)["tags"]
    code, text = issues.handle_handoff_api(iid, "기다림", "", bg=BG, wait_until=_in(3), cond=COND, pan="2")
    assert code == 200, text
    assert tracker.NO_LAUNCH_TAG not in tracker.get(conn, iid)["tags"]


def test_first_wait_for_today_is_accepted_and_woken(conn, wakes, no_launch):
    today = datetime.date.today().isoformat()
    iid = _issue(conn, _ledger("상태: 끝남 abc1234", "상태: 진행"))
    code, text = issues.handle_handoff_api(iid, "오늘 기다림", "", bg=BG, wait_until=today, cond=COND, pan="2")
    assert code == 200, text
    assert tracker.get(conn, iid)["state"] == "open"
    batch.wake_waiting_pans(now=f"{today}T08:00:00", conn=conn)
    assert [w["iid"] for w in wakes] == [iid]
    assert f"{batch.WAKE_TAG} 판 2 {today} — launched" in _logs(conn, iid)


def test_wake_tag_has_one_definition():
    assert batch.WAKE_TAG == pan_ledger.WAKE_TAG == "[판 깨움]"
    assert not pan_ledger.WAKE_FAIL_TAG.startswith(pan_ledger.WAKE_TAG)


def test_one_failing_issue_does_not_stop_the_rest_and_is_retried(conn, monkeypatch):
    calls = []

    def _wake(conn, iid, head, *, why, by, live_text="", unknown_head=""):
        calls.append(iid)
        if iid == bad and len(calls) == 1:
            raise RuntimeError("소켓이 터졌다")
        return "launched", "launched · zzzz"
    monkeypatch.setattr(batch, "_wake_same_issue", _wake)
    bad = _waiting(conn, "2026-12-09")
    good = _waiting(conn, "2026-12-09")
    ok, line = batch.wake_waiting_pans(now="2026-12-09T08:00:00", conn=conn)
    assert ok and line == "판 깨움 2건 · 전달 0 · 막힘 1 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0"
    assert calls == [bad, good]
    assert "[판 깨움 실패] 판 2 2026-12-09 — error: RuntimeError: 소켓이 터졌다" in _logs(conn, bad)
    assert not pan_ledger.pan_woken(conn, bad, 2, "2026-12-09")
    assert "[판 깨움] 판 2 2026-12-09 — launched" in _logs(conn, good)
    # 다음 실행이 실패한 (판, 날짜)를 다시 깨운다 — 성공한 이슈는 건너뛴다
    ok, line = batch.wake_waiting_pans(now="2026-12-10T08:00:00", conn=conn)
    assert line.startswith("판 깨움 1건")
    assert calls == [bad, good, bad]
    assert "[판 깨움] 판 2 2026-12-09 — launched" in _logs(conn, bad)
