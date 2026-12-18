"""이슈 #1779 판 2 D2-3 — 합격선·판 장부 이슈의 `issue-followup --wait-merge` 는 같은 이슈에서 자기 머지를 기다린다.

새 번호를 따지 않고 `[잔여]`·`[잔여 본문]` 을 로그로 남기고, 이슈 자신에 `wait:merge` 를 달고 사건
`self_merge_wait` 를 남기고, 부른 세션의 정지를 예약한다. `merge-request --wait` 가 다는 같은 태그(다른 이슈의
머지를 기다린다)와는 사건으로 가른다."""
import batch
import issues
import pan_ledger
import tracker
from config import OPS_SVC_BASE
from test_issue1609 import _report

BG = "aaaa1111"
SCOPE_BODY = issues.apply_scope("", "판 머지 셋\n- 밖: 다른 일은 밖")
LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 2

### 판 1/2 — 앞 판
크기: M
상태: 진행

### 판 2/2 — 뒤 판
크기: M
<!-- 이정표:끝 -->
"""


def _issue(conn, body, bound=True):
    iid = tracker.create(conn, "트랙", size="L", body=body)
    if bound:
        tracker.add_session(conn, iid, "t", bg_id=BG)
    return iid


def _mr(conn, iid, state="waiting", branch="i1-pan"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    assert rid
    if state != "waiting":
        assert tracker.merge_req_mark(conn, rid, state, "abc1234 머지 완료" if state == "merged" else "")
    return rid


def _stub_launch(monkeypatch):
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda conn, iid, last, **k: seen.append({"iid": iid, **k}) or "launched · zzzz")
    return seen


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _children(conn, iid):
    return conn.execute("SELECT COUNT(*) FROM issue_task WHERE parent_id=?", (iid,)).fetchone()[0]


def _self_events(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT kind, bg_id, detail FROM session_event WHERE issue_id=? AND kind IN (?,?) ORDER BY id",
        (iid, issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV))]


def _stops(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT payload, not_before FROM work WHERE kind='stop' AND issue_id=?", (iid,))]


def test_wait_merge_on_scope_issue_stays_on_same_issue(conn, monkeypatch):
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "인계문 본문", wait_merge="1", bg=BG)
    assert code == 200, text
    lines = text.splitlines()
    assert lines[0] == f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"
    assert lines[1] == (f"wait:merge — 머지(큐 {rid})가 착지하면 이 이슈 다음 회차를 띄운다. "
                        "이 세션은 곧 정지한다")
    assert any(ln.startswith("stop-work: #") and ln.endswith(f" {BG}") for ln in lines), text
    assert seen == []
    assert _children(conn, iid) == 0
    assert "wait:merge" in _tags(conn, iid)
    assert _self_events(conn, iid) == [{"kind": "self_merge_wait", "bg_id": BG, "detail": str(rid)}]
    logs = _logs(conn, iid)
    assert logs.count("[잔여] 다음 회차") == 1
    assert logs.count(f"{issues.CONTINUE_BODY_TAG} 인계문 본문") == 1
    stops = _stops(conn, iid)
    assert len(stops) == 1 and BG in stops[0]["payload"], stops
    assert issues.self_merge_waiting(conn, iid) is True


def test_wait_merge_on_ledger_issue_without_scope_also_stays(conn, monkeypatch):
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, LEDGER)
    rid = _mr(conn, iid, state="failed")       # 실패해 수리를 기다리는 요청도 착지 전이다
    code, text = issues.handle_handoff_api(iid, "판 2", "", wait_merge="1", bg=BG)
    assert code == 200, text
    assert text.startswith(f"continue #{iid} — ")
    assert f"머지(큐 {rid})" in text
    assert seen == [] and _children(conn, iid) == 0
    assert "wait:merge" in _tags(conn, iid)
    assert issues.self_merge_waiting(conn, iid) is True


def test_ledger_issue_plain_followup_continues_on_same_issue(conn, monkeypatch):
    """장부만 있는 이슈의 후속도 이제 같은 이슈다(대기 표식 없이 부르면 바로 다음 회차)."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, LEDGER)
    code, text = issues.handle_handoff_api(iid, "판 2", "인계", bg=BG)
    assert code == 200 and text.startswith(f"continue #{iid} — "), text
    assert _children(conn, iid) == 0
    assert [s["caller"] for s in seen] == [BG]


def test_wait_merge_unbound_caller_is_told_to_stop_itself(conn, monkeypatch):
    _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY, bound=False)
    rid = _mr(conn, iid)
    code, text = issues.handle_handoff_api(iid, "다음", "", wait_merge="1", bg="bbbb2222")
    assert code == 200, text
    # 정지를 예약하지 않은 응답은 정지를 말하지 않는다(판 3 Task 16-1).
    assert text.splitlines()[1] == f"wait:merge — 머지(큐 {rid})가 착지하면 이 이슈 다음 회차를 띄운다."
    assert "곧 정지한다" not in text and "stop-work:" not in text
    assert "부른 세션을 몰라 정지를 예약하지 않았다 — 스스로 멈춰라" in text
    assert _stops(conn, iid) == []
    assert issues.self_merge_waiting(conn, iid) is True


def test_wait_merge_stop_failed_does_not_say_stopping(conn, monkeypatch):
    """묶인 세션이라도 정지 예약이 실패하면(`stop-failed:`) 머리 줄은 정지를 말하지 않는다(판 3 Task 16-1)."""
    import dispatch

    def _fail(*a, **k):
        raise LookupError("세션 없음")
    _stub_launch(monkeypatch)
    monkeypatch.setattr(dispatch, "schedule_stop", _fail)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    code, text = issues.handle_handoff_api(iid, "다음", "", wait_merge="1", bg=BG)
    assert code == 200, text
    assert text.splitlines()[1] == f"wait:merge — 머지(큐 {rid})가 착지하면 이 이슈 다음 회차를 띄운다."
    assert "곧 정지한다" not in text
    assert f"stop-failed: {BG} 세션 없음 — 스스로 멈춰라" in text


def test_wait_merge_without_request_refused(conn, monkeypatch):
    seen = _stub_launch(monkeypatch)
    plain = _issue(conn, SCOPE_BODY)
    canceled = _issue(conn, LEDGER)
    _mr(conn, canceled, state="merged", branch="i1-old")
    _mr(conn, canceled, state="canceled", branch="i1-new")    # 가장 최근 요청이 취소됐다
    for iid in (plain, canceled):
        before = _logs(conn, iid)
        code, text = issues.handle_handoff_api(iid, "다음", "본문", wait_merge="1", bg=BG)
        assert code == 409, text
        assert text.startswith("머지 요청이 없다 — 먼저 ") and "/merge-request " in text, text
        assert "wait:merge" not in _tags(conn, iid)
        assert _logs(conn, iid) == before
        assert _self_events(conn, iid) == [] and _stops(conn, iid) == []
        assert _children(conn, iid) == 0
    assert seen == []


def _backdate_sessions(conn, iid, when="2026-01-01T00:00:00"):
    """이 이슈 세션 행의 시작 시각을 앞으로 당긴다 — 회차가 먼저 시작하고 그 뒤에 요청을 올린 꼴."""
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (when, iid))
    conn.commit()


def _backdate_request(conn, rid, when="2025-12-31T00:00:00"):
    """요청의 등록 시각을 이번 회차 시작 앞으로 당긴다 — 앞 회차가 올려 착지한 요청."""
    conn.execute("UPDATE merge_request SET created=? WHERE id=?", (when, rid))
    conn.commit()


def test_wait_merge_after_landing_launches_now(conn, monkeypatch):
    """이번 회차가 올린 요청이 부르기 전에 벌써 착지했다(등록 → 빠른 착지 → `--wait-merge`) — 바로 다음 회차를 띄운다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    _backdate_sessions(conn, iid)                # 회차 시작이 요청 등록보다 앞이다
    _mr(conn, iid, state="merged")
    code, text = issues.handle_handoff_api(iid, "다음 회차", "인계문 본문", wait_merge="1", bg=BG)
    assert code == 200, text
    assert text.startswith(f"continue #{iid} — ")
    assert "머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" in text
    assert [s["caller"] for s in seen] == [BG]
    assert "wait:merge" not in _tags(conn, iid)
    assert _self_events(conn, iid) == [] and _stops(conn, iid) == []
    logs = _logs(conn, iid)
    assert logs.count("[잔여] 다음 회차") == 1          # 잔여 로그는 한 번씩만(Ruling B)
    assert logs.count(f"{issues.CONTINUE_BODY_TAG} 인계문 본문") == 1


def test_dep_wait_is_not_self_wait(conn):
    """`merge-request --wait` 꼴 — 태그 + 선행 `issue_dep`, 사건 없음. 다른 이슈의 머지를 기다리는 것이다."""
    other = tracker.create(conn, "선행", size="M")
    iid = tracker.create(conn, "후행", size="M", tags="wait:merge")
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(?,?,?,0)",
                 (iid, other, tracker._now()))
    conn.commit()
    assert issues.self_merge_waiting(conn, iid) is False


def test_self_merge_waiting_follows_latest_event_and_tag(conn):
    iid = tracker.create(conn, "자기 대기", size="M", tags="wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=BG, detail="1")
    assert issues.self_merge_waiting(conn, iid) is True
    tracker.add_event(conn, issues.SELF_WOKEN_EV, issue_id=iid, detail="1")
    assert issues.self_merge_waiting(conn, iid) is False
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=BG, detail="2")
    assert issues.self_merge_waiting(conn, iid) is True
    tracker.update(conn, iid, tags="")                 # 태그가 떨어지면 사건이 남아도 대기가 아니다
    assert issues.self_merge_waiting(conn, iid) is False


def test_merge_waiters_holds_self_waiting_child(conn):
    parent = tracker.create(conn, "부모", size="M")
    selfw = tracker.create(conn, "자기 대기 자식", size="M", tags="wait:merge", parent_id=parent)
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=selfw, bg_id=BG, detail="9")
    plain = tracker.create(conn, "보통 자식", size="M", tags="wait:merge", parent_id=parent)
    waiting, held = batch.merge_waiters(conn, parent)
    assert [r["id"] for r in waiting] == [plain]
    assert [(r["id"], r["hold_why"]) for r in held] == [(selfw, "자기 머지를 기다린다")]


def test_plain_issue_wait_merge_still_makes_child(conn, monkeypatch):
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, "그냥 본문")
    _mr(conn, iid)
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문", wait_merge="1", bg=BG)
    assert code == 200 and text.startswith("followup #"), text
    kid = int(text.split()[1].lstrip("#"))
    assert tracker.get(conn, kid)["parent_id"] == iid
    assert "wait:merge" in _tags(conn, kid)
    assert "wait:merge" not in _tags(conn, iid)
    assert _self_events(conn, iid) == [] and seen == []


def test_prompt_block_teaches_wait_merge():
    text = pan_ledger.prompt_block(LEDGER, 7)
    assert ('- 판 머지를 올렸으면 `{wd_bin}/issue-followup 7 "<다음 회차 제목>" --body-file <인계문> '
            '--wait-merge` 로 넘기고 멈춘다 — 같은 이슈에 이어지고 착지하면 관제소가 다음 회차를 띄운다.\n') in text
    assert ('- 모든 판이 끝남·안 함이면 결과 리포트를 쓰고 `{wd_bin}/issue-close 7 --end 완료 …` 로 닫는다.\n'
            ) in text
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_close_gate_line3_names_wait_merge(conn):
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    why = pan_ledger.close_gate(conn, iid, "/opt/wd/bin")
    assert (f'  3. 아직 남았으면 닫지 마라 — 판 머지를 올렸으면 /opt/wd/bin/issue-followup {iid} "<제목>" '
            '--wait-merge, 조건이 남았으면 --wait-until <날짜[THH:MM]> --cond "<조건>" --pan <판>(이슈·머지 요청이 끝나길 기다리면 --cond-issue <번호>[:<판>]·--cond-merge <요청번호> 도, 계정 여유가 돌아올 때까지면 --wait-room).') in why.splitlines()


def test_ledger_issue_decision_gate_does_not_send_to_followup(conn):
    """장부만 있는 이슈도 `issue-followup` 이 같은 이슈에 이어붙으니, 미응답 결정 거절문이 후속 등록을 권하면
    자식이 안 생겨 같은 거절이 되풀이된다 — 합격선 이슈와 같은 안내를 받는다."""
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    _report(conn, iid)
    tracker.add_decision(conn, iid, title="결정", body="본문", options=["가", "나"])
    code, text = issues.handle_close_api(iid, "끝", end="인계")
    assert code == 409, text
    assert "같은 이슈에 이어붙는다" in text and "issue-wait-decision" in text
    assert "후속 이슈를 등록하고 다시 닫아라" not in text


def _land_now(conn, rid):
    """요청을 착지시킨다 — 머지 워커가 다른 연결에서 하는 일."""
    c = tracker.connect()
    try:
        assert tracker.merge_req_mark(c, rid, "merged", "abc1234 머지 완료")
    finally:
        c.close()


def test_wait_merge_landing_between_read_and_write_launches_now(conn, monkeypatch):
    """처음 읽은 뒤 표식을 쓰기 전에 착지하면 깨울 사건이 지나간다 — 쓴 뒤 다시 재서 이 호출이 다음 회차를 띄운다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    real = tracker.merge_reqs_for
    calls = []

    def _read_then_land(c, i):
        rows = real(c, i)
        calls.append(1)
        if len(calls) == 1:
            _land_now(conn, rid)      # 첫 상태 읽기 직후 워커가 착지시킨다
        return rows
    monkeypatch.setattr(tracker, "merge_reqs_for", _read_then_land)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "인계문 본문", wait_merge="1", bg=BG)
    assert code == 200, text
    assert len(calls) == 2, "쓴 뒤 다시 재야 한다"
    assert text.startswith(f"continue #{iid} — ")
    assert "머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" in text
    assert [s["caller"] for s in seen] == [BG]
    assert "wait:merge" not in _tags(conn, iid)
    assert [e["kind"] for e in _self_events(conn, iid)] == ["self_merge_wait", "self_merge_woken"]
    assert issues.self_merge_waiting(conn, iid) is False
    assert _stops(conn, iid) == []
    logs = _logs(conn, iid)
    assert logs.count("[잔여] 다음 회차") == 1
    assert logs.count(f"{issues.CONTINUE_BODY_TAG} 인계문 본문") == 1


def test_wait_merge_recheck_loses_claim_to_landing_wake(conn, monkeypatch):
    """다시 잴 때 착지 깨우기가 이미 표식을 떼 갔으면 이 호출은 띄우지도 정지를 또 예약하지도 않는다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    real = tracker.add_issue_tag

    def _tag_then_wake(c, i, tag):
        ok = real(c, i, tag)
        if tag == "wait:merge":
            _land_now(conn, rid)
            other = tracker.connect()          # 착지 깨우기가 다른 연결에서 표식을 먼저 뗀다
            try:
                assert tracker.claim_issue_tag(other, i, "wait:merge")
            finally:
                other.close()
        return ok
    monkeypatch.setattr(tracker, "add_issue_tag", _tag_then_wake)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "인계문 본문", wait_merge="1", bg=BG)
    assert code == 200, text
    lines = text.splitlines()
    assert lines[0] == f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"
    # 떼기에 진 응답은 정지를 예약하지 않으니 「곧 정지한다」가 아니라 사실을 말한다(판 3 Task 16-1) — 넘긴 세션의
    # 정지는 착지 깨우기(`batch._wake_same_issue`)가 건다.
    assert lines[1] == (f"머지(큐 {rid})가 방금 착지해 착지 깨우기가 다음 회차를 맡았다 — 이 세션은 멈춰라"
                        "(정지 예약은 착지 깨우기 몫이라 이 응답은 걸지 않았다)")
    assert "곧 정지한다" not in text and "stop-work:" not in text
    assert seen == []
    assert _stops(conn, iid) == []
    assert [e["kind"] for e in _self_events(conn, iid)] == ["self_merge_wait"]
    logs = _logs(conn, iid)
    assert logs.count("[잔여] 다음 회차") == 1
    assert logs.count(f"{issues.CONTINUE_BODY_TAG} 인계문 본문") == 1


def _nothing_written(conn, iid, before):
    assert "wait:merge" not in _tags(conn, iid)
    assert _logs(conn, iid) == before
    assert _self_events(conn, iid) == [] and _stops(conn, iid) == []
    assert _children(conn, iid) == 0


def test_wait_merge_refuses_landing_from_earlier_round(conn, monkeypatch):
    """판 1 이 앞 회차에 착지했고 이번 회차(판 2)는 아직 요청을 안 올렸다 — 옛 착지를 이번 회차 것으로 세면 다음
    회차가 바로 뜨고 이 세션이 정지돼 판 2 일이 머지 전에 잘린다(최종 리뷰 I1). 409, 아무것도 안 남긴다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, LEDGER)
    rid = _mr(conn, iid, state="merged")
    _backdate_request(conn, rid)                 # 판 1 요청은 이번 회차 시작 앞에 올라왔다
    before = _logs(conn, iid)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "인계문 본문", wait_merge="1", bg=BG)
    assert code == 409, text
    assert text.startswith("이번 회차의 머지 요청이 없다 — 먼저 ") and f"/merge-request {iid} " in text, text
    assert f"큐 {rid}" in text and text.endswith("— 아무것도 남기지 않았다"), text
    assert seen == []
    _nothing_written(conn, iid, before)


def test_wait_merge_round_start_falls_back_to_latest_session(conn, monkeypatch):
    """부른 세션이 이 이슈의 세션 행이 없으면 회차 시작은 이 이슈의 가장 최근 세션 행이다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, LEDGER)
    rid = _mr(conn, iid, state="merged")
    _backdate_request(conn, rid)
    before = _logs(conn, iid)
    code, text = issues.handle_handoff_api(iid, "다음", "", wait_merge="1", bg="bbbb2222")
    assert code == 409 and text.startswith("이번 회차의 머지 요청이 없다"), text
    assert seen == []
    _nothing_written(conn, iid, before)


def test_wait_merge_round_start_is_the_callers_row(conn, monkeypatch):
    """회차 시작은 부른 세션의 행이 먼저다 — 그 뒤에 붙은 다른 세션 행이 더 새것이어도 부른 세션 기준으로 잰다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, LEDGER)
    _backdate_sessions(conn, iid)                         # 부른 세션(BG)의 회차는 일찍 시작했다
    rid = _mr(conn, iid, state="merged")
    _backdate_request(conn, rid, "2026-06-01T00:00:00")   # 요청은 BG 회차 안에서 올렸다
    tracker.add_session(conn, iid, "t", bg_id="dddd4444")  # 더 새 세션 행(지금 시각)
    code, text = issues.handle_handoff_api(iid, "다음", "", wait_merge="1", bg=BG)
    assert code == 200 and "머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" in text, text
    assert [s["caller"] for s in seen] == [BG]


def test_wait_merge_recheck_counts_awaited_request_from_earlier_round(conn, monkeypatch):
    """기다리기로 한 요청은 앞 회차가 올렸어도 그 착지가 이 대기의 착지다 — 다시 재기가 착지를 보면 바로 띄운다."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    _backdate_request(conn, rid)
    real = tracker.merge_reqs_for
    calls = []

    def _read_then_land(c, i):
        rows = real(c, i)
        calls.append(1)
        if len(calls) == 1:
            _land_now(conn, rid)
        return rows
    monkeypatch.setattr(tracker, "merge_reqs_for", _read_then_land)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "", wait_merge="1", bg=BG)
    assert code == 200 and "머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" in text, text
    assert [s["caller"] for s in seen] == [BG]


def test_wait_merge_recheck_ignores_landing_from_earlier_round(conn, monkeypatch):
    """다시 잴 때도 같은 잣대다 — 기다리는 요청이 아니고 이번 회차 앞에 올라온 착지는 깨울 사건이 아니다(대기 유지)."""
    seen = _stub_launch(monkeypatch)
    iid = _issue(conn, SCOPE_BODY)
    rid = _mr(conn, iid)
    real = tracker.merge_reqs_for
    calls = []

    def _second_read_sees_old_landing(c, i):
        rows = real(c, i)
        calls.append(1)
        if len(calls) == 2:
            rows = rows + [dict(rows[-1], id=rid + 100, state="merged", created="2025-12-31T00:00:00")]
        return rows
    monkeypatch.setattr(tracker, "merge_reqs_for", _second_read_sees_old_landing)
    code, text = issues.handle_handoff_api(iid, "다음 회차", "", wait_merge="1", bg=BG)
    assert code == 200, text
    assert len(calls) == 2
    assert f"wait:merge — 머지(큐 {rid})가 착지하면" in text
    assert seen == []
    assert "wait:merge" in _tags(conn, iid)
    assert issues.self_merge_waiting(conn, iid) is True
