"""이슈 #1481 — 세션이 넘기면 다음 세션은 사람 손 없이 뜬다.

계약(이슈 본문 「확인할 것」):
- 넘기는 세 길(같은 이슈 다음 회차·새 번호 후속·닫은 뒤 미리 등록된 다음 판)은 계보 마지막 발사분이
  `auto_next=0` 이어도 다음 세션을 띄운다.
- `--no-launch`(launch="0")로 넘긴 것은 표식 `hold:no-launch` 를 남기고, 어느 자동 길도 그 이슈를 안 띄운다.
  사람이 손으로 띄우면 표식이 떨어진다.
- 발사문 꼬리에 「발사는 사람 몫」이 나오지 않는다.

DB 격리는 conftest 의 autouse fixture 가 한다.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import issues  # noqa: E402
import now_view  # noqa: E402
import now_model  # noqa: E402
import tracker  # noqa: E402
from helpers import capture_notes, notices_to_phone  # noqa: E402

TAG = tracker.NO_LAUNCH_TAG


def _tags(conn, iid):
    return [t for t in (tracker.get(conn, iid)["tags"] or "").split(",") if t]


def _attach_report(c, iid):
    """닫기 게이트 통과용 리포트 메타 행(test_issue_split 관례)."""
    c.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
              (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    c.commit()


def _fake_run(calls):
    def run(prompt, seq, *a, **kw):
        calls.append(prompt)
        return (f"lbl-{seq}", 0, "backgrounded · 0a1b2c34 · x")
    return run


def _fid(text):
    return int(text.splitlines()[0].split("#")[1].split(" ")[0])


# ── 세 길: 발사분 auto_next=0 이어도 뜬다 ─────────────────────────────────

def test_new_number_followup_launches_when_last_launch_auto_next_off(monkeypatch):
    conn = tracker.connect()
    a = tracker.create(conn, "원 이슈", size="M")
    tracker.add_session(conn, a, "t", bg_id="aaaa1111", auto_next=0)
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    code, text = issues.handle_handoff_api(a, "잔여", "본문")
    assert code == 200 and text.startswith("followup #")
    kid = _fid(text)
    assert "launched · 0a1b2c34" in text
    assert tracker.sessions_for(conn, kid), "후속에 발사 행이 남아야 한다"
    assert len(calls) == 1


def test_close_launches_next_pan_when_last_launch_auto_next_off(monkeypatch):
    conn = tracker.connect()
    a = tracker.create(conn, "판 1", size="M")
    b = tracker.create(conn, "판 2", size="M", parent_id=a)
    tracker.add_session(conn, a, "t", bg_id="aaaa1111", auto_next=0)
    _attach_report(conn, a)
    capture_notes(monkeypatch)
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    code, out = issues.handle_close_api(a, "판 1 끝", end="완료")
    assert code == 200
    assert f"next: #{b}" in out and "launched · 0a1b2c34" in out
    assert tracker.sessions_for(conn, b)


# ── --no-launch 표식 ──────────────────────────────────────────────────────

def test_no_launch_followup_is_tagged_and_not_launched_by_parent_close(monkeypatch):
    """#670→#671 구멍(2026-09-18): `--no-launch` 로 등록한 후속을 바로 뒤 부모 닫기가 띄웠다."""
    conn = tracker.connect()
    a = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, a, "t", bg_id="aaaa1111", auto_next=1)
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    code, text = issues.handle_handoff_api(a, "결정 뒤에", "본문", launch="0")
    assert code == 200
    kid = _fid(text)
    assert TAG in _tags(conn, kid)
    assert "미발사" in text and calls == []

    _attach_report(conn, a)
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내(`next_round`)는 기록 갈래다(#20415 판 2)
    code, out = issues.handle_close_api(a, "부모 끝", end="인계")
    assert code == 200
    assert f"next: #{kid}" in out
    assert "next-manual:" in out and "launched" not in out
    assert calls == [] and not tracker.sessions_for(conn, kid)
    assert TAG in _tags(conn, kid), "닫기가 표식을 지우면 안 된다"
    assert sent, "다음 판 안내 알림은 그대로 간다"


def test_manual_launch_drops_the_marker(monkeypatch):
    """사람이 이슈 상세에서 띄우면 표식이 떨어진다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "손으로 띄울 판", tags=f"proj,{TAG}", size="M")
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    issues.handle_session_launch(iid, {"token": ["t"], "model": ["sonnet"]})
    assert len(calls) == 1
    assert _tags(conn, iid) == ["proj"]


def test_auto_launch_refuses_marker_unless_by_hand(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "띄우지 말 판", tags=TAG, size="M")
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    out = issues._auto_launch(conn, iid, {})
    assert out.startswith("launch-held:") and calls == []
    assert TAG in _tags(conn, iid)
    out = issues._auto_launch(conn, iid, {}, by="hand")
    assert out.startswith("launched") and len(calls) == 1
    assert TAG not in _tags(conn, iid)


def test_same_issue_continue_no_launch_tags_the_issue(monkeypatch):
    """이어붙이기 `--no-launch` 는 그 이슈에 표식을 단다 — 결정 답 재개만 띄운다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "합격선 판",
                         body=issues.apply_scope("", "이번 판은 A 를 닫는다\n- B 는 밖"), size="M")
    tracker.add_session(conn, iid, "t", bg_id="aaaa1111", auto_next=1)
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("발사하면 안 된다")))
    code, text = issues.handle_handoff_api(iid, "결정 대기", "", launch="0")
    assert code == 200 and text.startswith(f"continue #{iid}")
    assert TAG in _tags(conn, iid)


def test_waiters_hold_no_launch_rows():
    conn = tracker.connect()
    p = tracker.create(conn, "푸시 대기", tags=f"{batch.WAIT_PUSH_TAG},{TAG}", size="M")
    q = tracker.create(conn, "그냥 푸시 대기", tags=batch.WAIT_PUSH_TAG, size="M")
    ready, held = batch.push_waiters(conn)
    assert [r["id"] for r in ready] == [q]
    assert [r["id"] for r in held] == [p] and held[0]["hold_why"] == "사람이 띄울 판이다"

    parent = tracker.create(conn, "부모", size="M")
    m = tracker.create(conn, "머지 대기", parent_id=parent,
                       tags=f"{batch.WAIT_MERGE_TAG},{TAG}", size="M")
    n = tracker.create(conn, "그냥 머지 대기", parent_id=parent, tags=batch.WAIT_MERGE_TAG, size="M")
    ready, held = batch.merge_waiters(conn, parent)
    assert [r["id"] for r in ready] == [n]
    assert [r["id"] for r in held] == [m]


def test_triage_chip_puts_no_launch_on_human():
    conn = tracker.connect()
    iid = tracker.create(conn, "사람 차례", tags=TAG, size="M", owner="claude")
    row = conn.execute("SELECT * FROM issue_task WHERE id=?", (iid,)).fetchone()
    assert tracker.triage_chip(row, [], []) == ("mine", "사람이 띄울 판")


def test_strip_wait_drops_the_marker_for_children():
    assert issues._strip_wait(f"a,{TAG},b") == "a,b"


# ── 발사문 꼬리 ───────────────────────────────────────────────────────────

def test_followup_tail_never_says_human_launches():
    scope = "이번 판은 A 를 닫는다\n- B 는 밖"
    for auto in (0, 1):
        for sc in ("", scope):
            tail = issues.followup_block(7, 30, auto, scope=sc)
            assert "사람 몫" not in tail, (auto, sc)
            assert "자동으로 뜬다" in tail, (auto, sc)


# ── 「끝나면 →」 사슬 꼬리(이슈 흐름·머지 띠, 옛 「지금」 화면) ──────────────────

def test_next_pans_follow_and_tail_words():
    conn = tracker.connect()
    a = tracker.create(conn, "앞 판", size="M")
    b = tracker.create(conn, "자식", size="M", parent_id=a)
    assert now_model.next_pans(conn, a)[0].get("follow") == "close"
    tracker.update(conn, b, tags=TAG)
    pan = now_model.next_pans(conn, a)[0]
    assert "follow" not in pan
    assert now_view._tail(pan) == "사람이 띄워야 함"
    tracker.update(conn, b, tags="wait:push")
    pan = now_model.next_pans(conn, a)[0]
    assert pan.get("follow") == "push" and now_view._tail(pan) == "push 뒤 자동 이어 실행"


# ── 머지 전 리뷰 반영 ─────────────────────────────────────────────────────

def test_plain_continue_after_no_launch_drops_own_marker(monkeypatch):
    """I1 — 같은 이슈에서 `--no-launch` 뒤 결정 답을 대화로 받고 보통으로 넘기면 다음 회차가 뜬다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "합격선 판",
                         body=issues.apply_scope("", "이번 판은 A 를 닫는다\n- B 는 밖"), size="M")
    tracker.add_session(conn, iid, "t", bg_id="aaaa1111", auto_next=0)
    calls = []      # 진짜 `_auto_launch` 를 지나게 한다 — 옛 표식 거절이 거기 있다
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(calls))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    issues.handle_handoff_api(iid, "결정 대기", "", launch="0")
    assert TAG in _tags(conn, iid) and calls == []
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200 and "launch-skipped" not in text
    assert TAG not in _tags(conn, iid)


def test_human_followup_form_does_not_pass_marker():
    """I2 — 사람이 상세의 「후속 등록」으로 만든 후속은 표식을 물려받지 않는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "표식 판", tags=f"proj,{TAG}", size="M")
    issues.handle_followup(iid, {"title": ["후속"], "body": ["본문"], "close_parent": ["0"]})
    kid = conn.execute("SELECT id FROM issue_task WHERE parent_id=?", (iid,)).fetchone()["id"]
    assert _tags(conn, kid) == ["proj"]


def test_merge_register_does_not_union_marker():
    conn = tracker.connect()
    a = tracker.create(conn, "가", tags=f"proj,{TAG}", size="S")
    b = tracker.create(conn, "나", tags="proj", size="S")
    new_id, why = tracker.merge_register(conn, [a, b], "합친 판", "본문")
    assert why is None
    assert _tags(conn, new_id) == ["proj"]


def test_done_transition_drops_marker():
    conn = tracker.connect()
    iid = tracker.create(conn, "닫을 판", tags=f"a,{TAG}", size="M")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == ["a"]


def test_next_pans_close_follow_only_for_open_child_without_session():
    """닫기가 실제로 띄우는 조건(open·세션 없음)일 때만 「닫히면 자동 이어 실행」."""
    conn = tracker.connect()
    a = tracker.create(conn, "앞 판", size="M")
    b = tracker.create(conn, "자식", size="M", parent_id=a)
    tracker.update(conn, b, state="hold")
    assert "follow" not in now_model.next_pans(conn, a)[0]
    tracker.update(conn, b, state="open")
    tracker.add_session(conn, b, "t", bg_id="bbbb2222")
    assert "follow" not in now_model.next_pans(conn, a)[0]


def test_session_list_relaunch_takes_the_manual_path(monkeypatch):
    """세션 목록 「다시 띄우기」는 사람 손이다 — 자동 길(`_auto_launch`)이 아니라 머리 줄 한 번 누름과 같은 길을 탄다
    (이슈 #1487 결정 20). 표식을 떼는 것은 그 길의 손 발사 기록(`_mark_doing`)이다 — `test_launch_quick_1487.py`."""
    import inspect
    import sessionlist
    src = inspect.getsource(sessionlist.handle_launch)
    assert "issues._quick_launch(" in src and "issues._auto_launch(" not in src
