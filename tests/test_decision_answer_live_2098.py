"""이슈 #2098 — 사람이 결정에 답하면 표식과 상관없이 그 이슈의 산 세션에 답을 넣는다.

진단(2026-11-26): 표식(`wait:decision`) 없이 결정을 올리고 일을 이어 가는 세션은 사람 답을
받을 길이 없었다(10-26 이후 사람 직접 답 628건 중 252건이 「관제소가 아무것도 안 함」). 표식이
있어도 발사분과 산 세션이 함께 있으면 `launch-blocked` 로 끝나고 그 산 세션에 답을 넣지 않았다.

양 상태(공리 1): 산 세션이 없으면 종전 동작(무동작·발사)이 그대로이고, 세션 경로 답과 자동 확정은
넣지 않는다 — 넣은 쪽이 그 세션이다.
"""
import json
import os

import pytest

import batch
import coord
import decisions
import issues
import notify
import peersock
import tracker
from helpers import capture_notes

TAG = "wait:decision"
SID = "0f0f0f0f-1111-4222-8333-444444444444"
SOCK = "/run/test/peer.sock"


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch):
    capture_notes(monkeypatch)


@pytest.fixture()
def launches(monkeypatch):
    calls = []

    def _stub(c, iid, last, **kw):
        calls.append(iid)
        return "launched · stub1234 (결정 답 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _stub)
    return calls


@pytest.fixture()
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: got.append(kind) or True)
    return got


@pytest.fixture()
def posts(monkeypatch):
    got = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: got.append((sock, text)))
    return got


def _live(status="idle"):
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{SID[:4]}.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "sessionId": SID, "messagingSocketPath": SOCK,
                   "status": status}, f)


def _issue(conn, *, tags="", n=1, launch=True, state="open"):
    """이슈 + 발사분(산 세션 sid 가 찬 행) + 열린 결정 n 건."""
    iid = tracker.create(conn, "답 넣기 대상", state=state, tags=tags, size="M")
    if launch:
        tracker.add_session(conn, iid, "i1x1", claude_sid=SID, bg_id=SID[:8],
                            skip_perms=1, notify=1)
    else:
        tracker.attach_session(conn, iid, SID[:8], {"name": "터미널", "sid": SID},
                               origin="commit")
    dids = [tracker.add_decision(conn, iid, title=f"결정 {k}", body="본문", options=["가", "나"])
            for k in range(n)]
    return iid, dids


def _answer(conn, did, by="user"):
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by=by)


def _resume(conn, iid, by="user", source="answer"):
    return batch.resume_on_decision(conn, iid, by=by, source=source)


def _tags(conn, iid):
    return [t for t in (tracker.get(conn, iid)["tags"] or "").split(",") if t]


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 표식 없음 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status,label", [("idle", "쉬는 중"), ("busy", "일하는 중")])
def test_untagged_human_answer_reaches_the_live_session(conn, launches, sent, posts, status, label):
    """표식 없이 일을 이어 가는 세션(쉬는 중·일하는 중)에 사람 답이 들어간다. 발사·표식·알림은 없다."""
    iid, dids = _issue(conn)
    _live(status)
    _answer(conn, dids[0])
    st, line = _resume(conn, iid)
    want = (f"[결정 재개] 답을 산 세션 {SID[:8]}({label})에 전달했다 — 표식이 없어 새 세션은 "
            "띄우지 않는다")
    assert (st, line) == ("delivered", want)
    assert _logs(conn, iid) == [want]
    assert [s for s, _t in posts] == [SOCK]
    text = posts[0][1]
    assert text.startswith(f"[관제소] 이슈 #{iid} 의 결정에 사람이 답했다 — {iid}.1 결정 0 → 1) 가")
    assert "(남은 결정 0건)" in text
    assert launches == [] and sent == [] and _tags(conn, iid) == []


def test_untagged_each_answer_is_pushed_even_with_decisions_left(conn, launches, posts):
    """남은 결정이 있어도 답 하나하나를 넣는다 — 남은 수는 실제 값이다."""
    iid, dids = _issue(conn, n=2)
    _live()
    _answer(conn, dids[0])
    assert _resume(conn, iid)[0] == "delivered"
    _answer(conn, dids[1])
    assert _resume(conn, iid)[0] == "delivered"
    assert len(posts) == 2
    assert "(남은 결정 1건)" in posts[0][1] and "(남은 결정 0건)" in posts[1][1]
    assert launches == []


def test_untagged_without_a_live_session_stays_silent(conn, launches, posts, sent):
    """양 상태 — 산 세션이 없으면 종전대로 무동작·무로그."""
    iid, dids = _issue(conn)
    _answer(conn, dids[0])
    assert _resume(conn, iid) == ("", "")
    assert posts == [] and launches == [] and sent == [] and _logs(conn, iid) == []


@pytest.mark.parametrize("by", ["user-via-session", "session-default", "session-decided",
                                "default-auto"])
def test_untagged_session_path_and_auto_answers_are_not_pushed(conn, launches, posts, by):
    """세션 경로 답과 자동 확정은 넣지 않는다 — 넣은 쪽이 그 세션이다."""
    iid, dids = _issue(conn)
    _live()
    _answer(conn, dids[0], by=by)
    src = "auto-confirm" if by == "default-auto" else "answer"
    assert _resume(conn, iid, by=by, source=src) == ("", "")
    assert posts == [] and _logs(conn, iid) == []


def test_untagged_hold_release_tick_does_not_push_again(conn, posts):
    """보류를 푸는 tick 은 옛 답을 다시 부른다 — 이미 넣은 답을 또 넣지 않는다."""
    iid, dids = _issue(conn)
    _live()
    _answer(conn, dids[0])
    assert _resume(conn, iid, source="hold-release") == ("", "")
    assert posts == []


def test_untagged_delivery_failure_is_logged_not_claimed(conn, posts, monkeypatch):
    iid, dids = _issue(conn)
    _live()

    def _post(sock, text, **kw):
        raise peersock.PeerError("연결 실패(/run/test/peer.sock): 거부")
    monkeypatch.setattr(peersock, "post", _post)
    _answer(conn, dids[0])
    st, line = _resume(conn, iid)
    assert st == "undelivered"
    assert line.startswith(f"[결정 재개] 답을 산 세션 {SID[:8]}에 넣지 못했다") and "거부" in line
    assert "전달했다" not in line


@pytest.mark.parametrize("kind", ["done", "coord"])
def test_untagged_done_or_coord_issue_is_left_alone(conn, posts, kind):
    iid, dids = _issue(conn, state="done" if kind == "done" else "open",
                       tags="조정" if kind == "coord" else "")
    if kind == "coord":
        assert coord.is_coord(tracker.get(conn, iid))
    _live()
    _answer(conn, dids[0])
    assert _resume(conn, iid) == ("", "")
    assert posts == []


# ── 표식 있음 ─────────────────────────────────────────────────────────────

def test_tagged_with_launch_row_and_live_session_delivers_instead_of_blocking(
        conn, launches, sent, posts):
    """지금의 `launch-blocked` 갈래 — 발사 대신 산 세션에 넣고 표식을 뗀다."""
    iid, dids = _issue(conn, tags=TAG)
    _live("idle")
    _answer(conn, dids[0])
    st, line = _resume(conn, iid)
    want = (f"[결정 재개] 답을 산 세션 {SID[:8]}(쉬는 중)에 전달했다 — 산 세션이 있어 새 세션은 "
            "띄우지 않는다")
    assert (st, line) == ("delivered", want)
    assert launches == [] and TAG not in _tags(conn, iid)
    assert len(posts) == 1 and "(남은 결정 0건)" in posts[0][1]
    assert sent == ["decision_resume"]


def test_tagged_without_a_live_session_still_launches(conn, launches, posts):
    """양 상태 — 산 세션이 없으면 지금처럼 발사한다."""
    iid, dids = _issue(conn, tags=TAG)
    _answer(conn, dids[0])
    st, line = _resume(conn, iid)
    assert st == "launched" and launches == [iid] and posts == []
    assert line.startswith("[결정 재개] 마지막 결정에 사람이 답했다 — 세션 자동 발사")


def test_tagged_live_delivery_failure_falls_back_to_the_launch(conn, launches, monkeypatch):
    iid, dids = _issue(conn, tags=TAG)
    _live()

    def _post(sock, text, **kw):
        raise peersock.PeerError("거부")
    monkeypatch.setattr(peersock, "post", _post)
    _answer(conn, dids[0])
    st, _line = _resume(conn, iid)
    assert st == "launched" and launches == [iid]
    assert any("넣지 못했다" in t for t in _logs(conn, iid))


def test_tagged_each_answer_is_pushed_and_the_last_one_does_not_launch(conn, launches, posts):
    """남은 결정이 있어도 답마다 넣고(대기 줄은 그대로), 마지막 답도 넣고 발사는 안 한다."""
    iid, dids = _issue(conn, tags=TAG, n=2)
    _live()
    _answer(conn, dids[0])
    st, line = _resume(conn, iid)
    assert (st, line) == ("waiting", "[결정 재개 대기] 남은 결정 1건 — 모두 답하면 발사한다")
    assert TAG in _tags(conn, iid) and len(posts) == 1 and "(남은 결정 1건)" in posts[0][1]
    assert any(t.startswith(f"[결정 재개] 답을 산 세션 {SID[:8]}(쉬는 중)에 전달했다")
               for t in _logs(conn, iid))
    _answer(conn, dids[1])
    assert _resume(conn, iid)[0] == "delivered"
    assert len(posts) == 2 and launches == [] and TAG not in _tags(conn, iid)


def test_tagged_session_path_last_answer_is_not_pushed(conn, launches, posts):
    iid, dids = _issue(conn, tags=TAG)
    _live()
    _answer(conn, dids[0], by="session-decided")
    assert _resume(conn, iid, by="session-decided")[0] == "skipped"
    assert posts == [] and launches == []


# ── 짧은 물음(이슈 #20153) ────────────────────────────────────────────────

@pytest.mark.parametrize("who", ["alive", "next-generation", "ended"])
def test_short_question_answer_reaches_whoever_holds_the_issue(conn, launches, posts, who):
    """`issue-ask --short` 로 올린 물음의 글 답 — 산 세션에는 소켓으로, 세대가 바뀌었으면(옛 세션은 레지스트리에 없다) 새 세대에,
    끝났고 표식이 있으면 새 회차로 간다."""
    iid = tracker.create(conn, "현장 증상", size="M", tags=TAG if who == "ended" else "")
    old = "deadbeef-1111-4222-8333-444444444444"
    tracker.add_session(conn, iid, "i1x1", claude_sid=SID if who == "alive" else old, bg_id=(SID if who == "alive" else old)[:8])
    if who == "next-generation":
        tracker.attach_session(conn, iid, SID[:8], {"name": "2세대", "sid": SID}, origin="inherit")
    if who != "ended":
        _live()
    text, hints = decisions.compose_short(ask="어느 사이트인가요?")
    assert hints == []
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    row = tracker.decisions(conn, iid, state="open")[0]
    tracker.answer_decision(conn, row["id"], answer="가 은행 지점", answer_opt=None, by="user")
    st, _line = _resume(conn, iid)
    if who == "ended":
        assert (st, launches, posts) == ("launched", [iid], [])
    else:
        assert st == "delivered" and launches == [] and [s for s, _t in posts] == [SOCK]
        assert "어느 사이트인가요? → 가 은행 지점" in posts[0][1]
