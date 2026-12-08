"""이어 깨우기 가드(이슈 #841 spec 9.2 이어 깨우기 줄)."""
import json
import os

import pytest

import codeinbox
import console
import dispatch
import sessguard
import sessionchat
import sessionchat_data as sd
import tracker
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
SID_C = "cccccccc-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def two_sessions(conn, monkeypatch):
    """한 이슈에 세션 둘 — A 는 멈췄고(레지스트리 없음) B 는 산다."""
    alive = {12: "100"}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s1", SID_A, "aaaaaaaa")
    tracker.add_session(conn, iid, "s2", SID_B, "bbbbbbbb")
    write_session(sessguard.root(), SID_B, pid=12, status="idle")
    return iid


def _counts(conn):
    """세션 대화 글·첨부·이슈 로그 행 수 — 거절이 아무것도 안 썼는지 재는 눈금."""
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("issue_session_chat", "issue_file", "issue_log"))


def _wake_guard(c, bg, resume):
    return sessguard.check_wake(c, bg, resume=resume)


def _chat(conn, iid, sid=SID_A, *, resume, guard=_wake_guard, files=(), lookup=lambda s: None,
          post=None, agents_all=None):
    """sessionchat.send 한 번 — 기본은 sid 가 멈춘 세션이라 이어 깨우기 갈래다."""
    return sessionchat.send(
        conn, iid, {"sid": [sid], "text": ["안녕"]}, list(files), agents={}, agents_err="",
        agents_all=agents_all or (lambda: ([{"sid": sid, "cwd": "/tmp"}], "")),
        resume=resume, lookup=lookup, post=post, sock_exists=lambda p: True, guard=guard)


# ── sessguard.check_wake ─────────────────────────────────────────────────

def test_waking_one_while_another_lives_is_refused(conn, two_sessions):
    why = sessguard.check_wake(conn, "aaaaaaaa", resume=True)
    assert "bbbbbbbb(쉬는 중)" in why


def test_posting_to_a_live_session_passes_this_layer(conn, two_sessions):
    assert sessguard.check_wake(conn, "bbbbbbbb", resume=False) == ""


def test_skip_leaves_an_issue_to_the_upper_layer(conn, two_sessions):
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True, skip=(two_sessions,)) == ""


def test_sessionchat_resume_is_refused_before_anything_is_written(conn, two_sessions):
    calls = []

    def resume(sid, prompt, cwd):
        calls.append(sid)
        return True, "woke"
    code, obj = sessionchat.send(
        conn, two_sessions, {"sid": [SID_A], "text": ["안녕"]}, [],
        agents={}, agents_err="", agents_all=lambda: ([{"sid": SID_A, "cwd": "/tmp"}], ""),
        resume=resume, lookup=lambda sid: None,
        guard=lambda c, bg, resume: sessguard.check_wake(c, bg, resume=resume))
    assert code == 409 and "bbbbbbbb" in obj["error"] and calls == []
    assert tracker.session_chats(conn, two_sessions, SID_A) == []


def test_waking_is_allowed_once_the_other_session_is_gone(conn, two_sessions, monkeypatch):
    """양 상태 — 막던 B 의 프로세스가 사라지면 같은 호출이 통과한다."""
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True) != ""
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: None)
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True) == ""


def test_waking_the_new_generation_passes_during_an_open_lease(conn, two_sessions):
    """인계 잠금이 열린 동안 새 세대를 이어 깨우는 것만 통과한다(spec 9.3).

    B → A 인계: 옛 세대 B 는 아직 산다. `check_wake` 가 `wake=True` 로 부르지 않으면 새 세대 A 도
    「인계 중」으로 거절된다. 같은 잠금에서 셋째 세션 C 를 깨우는 것은 여전히 거절이다."""
    tracker.add_session(conn, two_sessions, "s3", SID_C, "cccccccc")
    tracker.lease_add(conn, two_sessions, "relay", "bbbbbbbb", "aaaaaaaa")
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True) == ""
    why = sessguard.check_wake(conn, "cccccccc", resume=True)
    assert "인계 중" in why


def _bind(conn, iid, sid, origin):
    if origin in ("launch", "repair"):
        tracker.add_session(conn, iid, "lbl", sid, sid[:8], origin=origin)
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid}, origin=origin)


@pytest.mark.parametrize("origin, refused", [
    ("launch", True), ("inherit", True), ("attach", True), ("repair", True),
    ("commit", False)])
def test_only_a_bound_origin_counts_as_bound(conn, monkeypatch, origin, refused):
    """A 가 이슈에 묶인 출처가 launch·inherit·attach·repair 일 때만 그 이슈를 본다 — 커밋 메시지로
    우연히 붙은 `commit` 행은 묶음이 아니다(spec 9.1)."""
    monkeypatch.setattr(sessguard, "proc_start", {12: "100"}.get)
    iid = tracker.create(conn, "판", size="M")
    _bind(conn, iid, SID_B, "launch")
    write_session(sessguard.root(), SID_B, pid=12)
    _bind(conn, iid, SID_A, origin)
    assert bool(sessguard.check_wake(conn, "aaaaaaaa", resume=True)) is refused


def test_a_done_issue_is_not_checked(conn, two_sessions):
    """끝난 이슈에는 더 깨울 판이 없다 — 거기 산 세션이 있어도 이 가드가 막지 않는다."""
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True) != ""
    tracker.update(conn, two_sessions, state="done")
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True) == ""


def test_every_open_issue_of_the_session_is_checked(conn, monkeypatch):
    """A 는 두 이슈에 묶였다 — 주 이슈는 깨끗하고 붙은 이슈에 B 가 산다. 사유는 막은 이슈로 시작한다."""
    monkeypatch.setattr(sessguard, "proc_start", {12: "100"}.get)
    clean = tracker.create(conn, "깨끗한 판", size="M")
    tracker.add_session(conn, clean, "s1", SID_A, "aaaaaaaa")
    blocked = tracker.create(conn, "막힌 판", size="M")
    tracker.add_session(conn, blocked, "s2", SID_B, "bbbbbbbb")
    tracker.attach_session(conn, blocked, "aaaaaaaa", {"sid": SID_A}, origin="attach")
    write_session(sessguard.root(), SID_B, pid=12)
    assert [r["issue_id"] for r in tracker.issues_of_session(conn, "aaaaaaaa")] == [clean, blocked]
    why = sessguard.check_wake(conn, "aaaaaaaa", resume=True)
    assert why.startswith(f"#{blocked}: ") and "bbbbbbbb" in why
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=True, skip=(blocked,)) == ""


def test_an_unreadable_registry_refuses_a_wake_but_not_a_post(conn, two_sessions, monkeypatch, tmp_path):
    """못 물어봤으면 거절이다(fail-closed, spec 13) — 글 넣기는 새 세션을 만들지 않아 이 층에서 통과다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    assert "레지스트리" in sessguard.check_wake(conn, "aaaaaaaa", resume=True)
    assert sessguard.check_wake(conn, "aaaaaaaa", resume=False) == ""


# ── sessionchat.send 의 guard ────────────────────────────────────────────

def test_a_refused_chat_wake_saves_no_image_and_takes_no_wake_slot(conn, two_sessions):
    """가드는 부수효과 없는 검사 단계에 선다 — 첨부·행·로그를 쓰기 전이고 깨우기 자리를 잡기 전이다."""
    before = _counts(conn)
    img = {"name": "img", "filename": "a.png", "data": sd.PNG}
    code, obj = _chat(conn, two_sessions, resume=lambda *a: pytest.fail("resume 이 불렸다"),
                      files=[img])
    assert code == 409 and "bbbbbbbb" in obj["error"]
    assert _counts(conn) == before
    assert not sessionchat.waking(SID_A)


def test_chat_wake_goes_through_when_the_guard_passes(conn, two_sessions, monkeypatch, _isolate_sessionwake):
    """양 상태 — 가드가 통과면(막던 B 가 사라졌다) 같은 호출이 평소처럼 이어 깨운다. 이어 띄우기는 깨우기 일이 돈다
    (이슈 #2112 설계 5.8) — 일의 몸통을 이 스레드에서 부르면 같은 인자로 이어 띄운다."""
    import sessionwake
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: None)
    woke = []
    code, obj = _chat(conn, two_sessions,
                      resume=lambda sid, prompt, cwd: woke.append((sid, cwd)) or (True, "woke"))
    assert code == 200 and (obj["mode"], obj["state"]) == ("resume", "waking") and woke == []
    monkeypatch.setattr(sessionwake, "run", lambda job, **kw: kw["resume"](job["sid"], job["body"], job["cwd"]))
    _isolate_sessionwake[0]()
    assert woke == [(SID_A, "/tmp")]


def test_chat_socket_post_asks_the_guard_with_resume_false(conn, two_sessions, monkeypatch):
    """살아 있는 세션에 글을 넣는 길도 가드를 지나지만 깨우기가 아니다 — 같은 이슈에 산 세션이
    둘(A·B)이어도 이 층은 B 에 글 넣는 것을 막지 않는다."""
    monkeypatch.setattr(sessguard, "proc_start", {11: "100", 12: "100"}.get)
    write_session(sessguard.root(), SID_A, pid=11, status="idle")
    seen, posts = [], []

    def guard(c, bg, resume):
        seen.append((bg, resume))
        return sessguard.check_wake(c, bg, resume=resume)
    code, obj = _chat(conn, two_sessions, SID_B, resume=None, guard=guard,
                      lookup=lambda s: {"sock": "/s.sock"},
                      post=lambda sock, body: posts.append(sock),
                      agents_all=lambda: pytest.fail("살아 있는 세션인데 --all 을 물었다"))
    assert code == 200 and obj["mode"] == "socket"
    assert seen == [("bbbbbbbb", False)] and posts == ["/s.sock"]


@pytest.mark.parametrize("row_bg, want", [("abcd1234", "abcd1234"), ("", "aaaaaaaa")],
                         ids=["row-bg-first", "sid-prefix-fallback"])
def test_chat_guard_gets_the_row_bg_or_else_the_sid_prefix(conn, row_bg, want):
    """가드가 받는 bg 는 이슈 행의 bg_id 다(`issues_of_session` 이 그 값으로 이슈를 찾는다). 행의 bg_id
    가 비었을 때만 세션 uuid 앞 8자로 대신한다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s1", SID_A, row_bg)
    seen = []

    def guard(c, bg, resume):
        seen.append((bg, resume))
        return "막힘"
    code, obj = _chat(conn, iid, resume=None, guard=guard)
    assert (code, obj) == (409, {"error": "막힘"}) and seen == [(want, True)]


# ── 콘솔 배선 — 라우트가 guard 를 빠뜨려도 초록이 되지 않게 ───────────────────

def test_console_wake_guard_delegates_to_sessguard(conn, two_sessions):
    assert "bbbbbbbb(쉬는 중)" in console._wake_guard(conn, "aaaaaaaa", True)
    assert console._wake_guard(conn, "aaaaaaaa", False) == ""


def test_console_sessionchat_send_passes_the_wake_guard(two_sessions, monkeypatch, tmp_path):
    woke = []
    monkeypatch.setattr(dispatch, "resume_claude",
                        lambda sid, prompt, cwd: woke.append(sid) or (True, "woke"))
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: (
        [{"id": "aaaaaaaa", "sid": SID_A, "pid": "", "cwd": str(tmp_path)}], ""))
    code, obj = console.sessionchat_send(two_sessions, {"sid": [SID_A], "text": ["안녕"]}, [])
    assert code == 409 and "bbbbbbbb" in obj["error"] and woke == []


def test_console_code_inbox_send_passes_the_wake_guard(two_sessions, monkeypatch, tmp_path):
    woke = []
    monkeypatch.setattr(dispatch, "resume_claude",
                        lambda sid, prompt, cwd: woke.append(sid) or (True, "woke"))
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: (
        [{"id": "aaaaaaaa", "sid": SID_A, "cwd": str(tmp_path)}], ""))
    payload = json.dumps({
        "items": [{"repo": "edge", "ref": "feat", "sha": "a" * 40, "wt": True, "path": "a.py",
                   "start": 1, "end": 1, "snippet": "x", "note": "", "seen": ""}],
        "note": "", "target": {"mode": "resume", "sid": SID_A, "bg": "aaaaaaaa"}})
    code, obj = console.code_inbox_send(payload)
    assert code == 409 and "bbbbbbbb" in obj["error"] and woke == []
    assert not codeinbox.pending_any(SID_A)
