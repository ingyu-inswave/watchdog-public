"""깨우기 일(이슈 #2112 설계 5.8) — 이어 띄우기 → 등록 확인 뒤 sent · 실패 행 · 받아 둔 글 넘기기."""
import json
import subprocess

import pytest

import dispatch
import peersock
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker
import transcript_data as td
from transcript_data import T


class Clock:
    t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _job(conn, iid, state="waking"):
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "resume", "글", [], state=state)
    return {"iid": iid, "sid": sd.SID, "chat_id": cid, "mid": "c1a2b3c4d", "body": "본문", "cwd": "/tmp", "path": "",
            "on_done": lambda: None}


def _run(conn, job, *, regs, job_state=lambda id8: None, sizes=(0,), resume=lambda *a: (True, "woke")):
    c, it_r, it_s = Clock(), iter(regs), iter(sizes)
    sessionwake.run(job, resume=resume, registry=lambda: next(it_r, regs[-1]), size_of=lambda p: next(it_s, sizes[-1]),
                    job_state=job_state, read_rows=lambda p: [], lookup=lambda s: None, post=None,
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    return tracker.session_chats(conn, job["iid"], sd.SID)[0]


def test_wake_marks_sent_only_after_the_registry_shows_the_session(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    row = _run(conn, _job(conn, iid), regs=[[], [], [sd.reg(status="busy")]])
    assert row["state"] == "sent" and row["updated"] and not sessionwake.running(sd.SID)


def test_wake_marks_sent_when_the_transcript_grows(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    row = _run(conn, _job(conn, iid), regs=[[]], sizes=(10, 10, 12))
    assert row["state"] == "sent"
    assert sessionchat.waking(sd.SID)                                      # 성공은 자리를 유예로 잡아 둔다


def test_wake_marks_failed_when_the_job_stops_unregistered(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    row = _run(conn, _job(conn, iid), regs=[[]], job_state=lambda id8: {"state": "stopped", "updatedAt": 9e12})
    assert (row["state"], row["reason"]) == ("failed", "이어 띄운 세션이 뜨지 못하고 멈췄다")
    assert not sessionchat.waking(sd.SID)                                  # 실패는 자리를 곧바로 놓는다


def _jobs_over(clock, steps):
    """시각마다의 잡 파일 — `steps` 는 [(초, state, tempo)]. `updatedAt` 은 늘 깨우기 뒤다."""
    def job_state(id8):
        _, state, tempo = [s for s in steps if s[0] <= clock.t][-1]
        return {"state": state, "tempo": tempo, "updatedAt": 9e12}
    return job_state


def _wake_over(conn, steps, *, reg_at=None, sizes=(0,)):
    """잡 파일이 `steps` 대로 바뀌고 세션은 `reg_at` 초에 등록부에 선다 → (행, 걸린 초)."""
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job, c, it_s = _job(conn, iid), Clock(), iter(sizes)
    sessionwake.run(job, resume=lambda *a: (True, "woke"), size_of=lambda p: next(it_s, sizes[-1]), job_state=_jobs_over(c, steps),
                    registry=lambda: [sd.reg(status="busy")] if reg_at is not None and c.t >= reg_at else [],
                    read_rows=lambda p: [], lookup=lambda s: None, post=None, connect=tracker.connect, sleep=c.sleep, clock=c)
    return tracker.session_chats(conn, iid, sd.SID)[0], c.t


def test_a_done_left_from_before_the_wake_is_not_a_stop(conn):
    """이슈 #20887 — 이어 띄우는 명령은 옛 `done` 을 둔 채 `updatedAt` 과 `tempo` 만 먼저 고친다. 등록부에 서기 전의 그 꼴은 멈춤이 아니다."""
    row, _ = _wake_over(conn, [(0, "done", "active")], reg_at=3)
    assert (row["state"], row["reason"]) == ("sent", "")


@pytest.mark.parametrize("steps", [
    [(0, "done", "active"), (1, "failed", "idle")],                                                     # 설정이 깨져 뜨자마자 죽었다
    [(0, "starting", "active"), (1, "crashed", "idle"), (11, "resuming", "active"), (12, "failed", "idle")],   # 다시 띄워도 죽었다
    [(0, "done", "active"), (1, "stopped", "idle")],                                                    # 뜨는 사이 껐다
])
def test_a_session_that_never_comes_up_fails_as_soon_as_the_job_ends(conn, steps):
    """꼴은 실측이다(이슈 #20887) — 상한(30분)이 아니라 잡이 끝난 것을 본 때 실패로 적는다."""
    row, took = _wake_over(conn, steps)
    assert (row["state"], row["reason"]) == ("failed", sessionwake.WHY_NOT_UP)
    assert steps[-1][0] <= took <= steps[-1][0] + 1


def test_a_crash_that_comes_back_is_not_a_stop(conn):
    row, _ = _wake_over(conn, [(0, "done", "active"), (1, "crashed", "idle"), (11, "resuming", "active")], reg_at=12)
    assert row["state"] == "sent"


def test_an_old_stopped_job_state_is_not_an_event_and_the_cap_leaves_the_row(conn, monkeypatch):
    """깨우기 전에 멈춘 잡(updatedAt 이 깨우기 앞)은 사건이 아니다 — 시간 상한에 닿으면 행을 그대로 두고 끝난다."""
    monkeypatch.setattr(sessionwake, "WAKE_CAP_S", 3)
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    seen = []
    row = _run(conn, _job(conn, iid), regs=[[]],
               job_state=lambda id8: seen.append(id8) or {"state": "stopped", "updatedAt": 1.0})
    assert row["state"] == "waking" and seen and seen[0] == sd.SID[:8]
    assert not sessionchat.waking(sd.SID) and not sessionwake.running(sd.SID)


def test_registry_read_failure_is_no_event(conn, monkeypatch):
    """레지스트리를 못 읽은 회차는 「없다」가 아니다 — 잡이 멈췄어도 실패로 쓰지 않는다."""
    import sessguard
    monkeypatch.setattr(sessionwake, "WAKE_CAP_S", 2)
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    c = Clock()

    def registry():
        raise sessguard.RegistryError("x")
    sessionwake.run(job, resume=lambda *a: (True, "woke"), registry=registry, size_of=lambda p: 0,
                    job_state=lambda id8: {"state": "stopped", "updatedAt": 9e12}, read_rows=lambda p: [],
                    lookup=lambda s: None, post=None, connect=tracker.connect, sleep=c.sleep, clock=c)
    assert tracker.session_chats(conn, iid, sd.SID)[0]["state"] == "waking"


def test_resume_failure_keeps_the_row_with_the_reason(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    row = _run(conn, _job(conn, iid), regs=[[]], resume=lambda *a: (False, "rc=1"))
    assert (row["state"], row["reason"]) == ("failed", "이어 띄우기 실패 — rc=1")


UNSURE = subprocess.TimeoutExpired(["claude", "비밀 글"], 20)


def _unsure(*a):
    raise UNSURE


def test_unsure_resume_waits_for_the_registry_like_a_success(conn):
    """떴는지 모르는 것은 실패가 아니다 — 「전달 안 됨」이라 하면 사람이 같은 글을 두 번 보낸다(이슈 #20676)."""
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    row = _run(conn, _job(conn, iid), regs=[[], [], [sd.reg(status="busy")]], resume=_unsure)
    assert row["state"] == "sent" and sessionchat.waking(sd.SID)


def test_unsure_resume_that_never_shows_says_unknown(conn, monkeypatch):
    """먼저 간 글은 모르는 것이고, 줄에 서서 아직 안 넣은 글은 안 들어간 것이다."""
    monkeypatch.setattr(sessionwake, "WAKE_CAP_S", 3)
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가")
    _run(conn, job, regs=[[]], resume=_unsure)
    rows = {r["id"]: r for r in tracker.session_chats(conn, iid, sd.SID)}
    row, held = rows[job["chat_id"]], rows[a]
    assert row["state"] == "failed" and row["reason"].startswith(sessionchat.UNSURE_FAIL) and "비밀" not in row["reason"]
    assert (held["state"], held["reason"]) == ("failed", sessionwake.WHY_BEFORE)
    assert not sessionchat.waking(sd.SID)


def _awake(conn, *, regs, post, marker=None, halt=False, monkeypatch, done=None):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    job["on_done"] = done or job["on_done"]
    sessionwake.start(job, spawn=lambda fn: None)
    if halt:
        tracker.set_session_chat_fate(conn, job["chat_id"], "stop")
        assert sessionwake.halt(sd.SID, job["chat_id"])
    monkeypatch.setattr(sessionctl, "marker", lambda sid: marker)
    c, it = Clock(), iter(regs)
    sessionwake.run(job, resume=lambda *a: dispatch.Awake((False, "이미 돈다")), registry=lambda: next(it, regs[-1]), size_of=lambda p, n=[0]: n.append(0) or len(n),
                    job_state=lambda id8: None, read_rows=lambda p: [], lookup=lambda s: {"sock": "/s.sock"}, post=post,
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    assert not sessionwake.running(sd.SID)
    return tracker.session_chats(conn, iid, sd.SID)[0]


def test_a_session_that_already_runs_gets_the_text_through_its_socket(conn, monkeypatch):
    """기록이 자라는 것은 그 세션의 제 일이라 표가 아니다 — 등록부에 보인 뒤에 넣는다."""
    posted, seen = [], []
    row = _awake(conn, regs=[[], [], [sd.reg(status="busy")]], post=lambda *a: posted.append(a), monkeypatch=monkeypatch,
                 done=lambda: seen.append(len(posted)))
    assert posted == [("/s.sock", "본문")] and row["state"] == "sent" and seen == [1]


def test_text_for_a_running_session_is_never_lost(conn, monkeypatch):
    def refuse(*a):
        raise peersock.PeerError("닫혔다")
    row = _awake(conn, regs=[[sd.reg()]], post=refuse, monkeypatch=monkeypatch)
    assert row["state"] == "failed" and row["reason"].startswith(sessionchat.SOCKET_FAIL)


def test_text_for_a_running_session_with_a_stop_waits_for_the_turn(conn, monkeypatch):
    row = _awake(conn, regs=[[sd.reg(status="busy")]], post=None, marker={"id": 3}, monkeypatch=monkeypatch)
    assert row["state"] == "after"


def test_a_running_session_that_never_shows_fails_as_not_delivered(conn, monkeypatch):
    monkeypatch.setattr(sessionwake, "WAKE_CAP_S", 3)
    row = _awake(conn, regs=[[]], post=None, monkeypatch=monkeypatch)
    assert (row["state"], row["reason"]) == ("failed", "이어 띄우기 실패 — 이미 돈다")


def test_a_stopped_text_does_not_go_into_someone_elses_turn(conn, monkeypatch):
    row = _awake(conn, regs=[[sd.reg(status="busy")]], post=None, halt=True, monkeypatch=monkeypatch)
    assert (row["state"], row["fate"]) == ("withdrawn", "") and not sessionwake.halting(sd.SID)


def test_resume_exception_is_a_failure_too(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)

    def boom(*a):
        raise RuntimeError("터짐")
    row = _run(conn, _job(conn, iid), regs=[[]], resume=boom)
    assert (row["state"], row["reason"]) == ("failed", "이어 띄우기 실패 — 터짐")
    assert not sessionchat.waking(sd.SID)


def test_resume_gets_the_job_args_as_they_are_and_on_done_runs_once(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job, calls, done = _job(conn, iid), [], []
    job["on_done"] = lambda: done.append(1)
    _run(conn, job, regs=[[sd.reg()]], resume=lambda *a: calls.append(a) or (True, "woke"))
    assert calls == [(sd.SID, "본문", "/tmp")] and done == [1]


M1 = "[관제소 이슈 #7 대화 c1a2b3c4d · 사용자가 보냄 · 2026-09-30 11:30]\n글"


def test_held_goes_after_the_first_read_and_withdraw_wins_the_race(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)                           # 메모리에만 올린다(스레드 없음)
    assert sessionwake.running(sd.SID)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    b = tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "socket", "나", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가") and sessionwake.hold(sd.SID, b, "본문 나")
    assert tracker.set_session_chat_state(conn, a, "withdrawn", only_from="held") == 1      # 거두기가 먼저 쳤다
    reads = iter([[]])                                                      # 둘째 회차부터 첫 글을 읽은 행
    posted, c = [], Clock()
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [sd.reg()], size_of=lambda p: 0,
                    job_state=lambda id8: None, read_rows=lambda p: next(reads, [td.peer_turn(M1, "p1", 1, T(2))]),
                    lookup=lambda s: {"sock": "/s.sock"}, post=lambda sock, body: posted.append((sock, body)),
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    assert posted == [("/s.sock", "본문 나")]
    st = {r["id"]: r["state"] for r in tracker.session_chats(conn, iid, sd.SID)}
    assert st == {job["chat_id"]: "sent", a: "withdrawn", b: "sent"}
    assert not sessionwake.running(sd.SID) and not sessionwake.hold(sd.SID, a, "늦음")


def test_held_rows_go_in_the_order_they_were_sent(conn):
    """최종 리뷰 I2 — 받아 둔 글 둘은 보낸 차례(행 id 오름차순)로 넘긴다(설계 5.8 「held 행을 차례로」). 줄에 선 차례가 뒤바뀌어
    있어도 id 차례다 — 세션이 둘째·셋째 글을 거꾸로 읽으면 안 된다."""
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    b = tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "socket", "나", [], state="held")
    c3 = tracker.add_session_chat(conn, iid, sd.SID, "c00000003", "socket", "다", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가") and sessionwake.hold(sd.SID, c3, "본문 다")
    assert sessionwake.hold(sd.SID, b, "본문 나")
    posted, c = [], Clock()
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [sd.reg()], size_of=lambda p: 0,
                    job_state=lambda id8: None, read_rows=lambda p: [td.peer_turn(M1, "p1", 1, T(2))],
                    lookup=lambda s: {"sock": "/s.sock"}, post=lambda sock, body: posted.append(body),
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    assert posted == ["본문 가", "본문 나", "본문 다"]


def test_held_rows_fail_when_the_session_seen_only_by_transcript_growth_stops(conn):
    """최종 리뷰 T6 분류 — 기록이 자라 `sent` 가 됐는데 등록부엔 끝내 안 보이고 잡이 멈췄으면(`job_state` stopped, 깨우기 뒤)
    넘기기 단계도 사라짐으로 끝난다. 등록부만 보면 `seen` 이 안 서 30분(`FORWARD_CAP_S`) 동안 held·깨우기 자리가 잡혀 있었다."""
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가")
    c, sizes = Clock(), iter([0, 10])
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [], size_of=lambda p: next(sizes, 10),
                    job_state=lambda id8: {"state": "stopped", "updatedAt": 9e12}, read_rows=lambda p: [],
                    lookup=lambda s: None, post=lambda *x: (_ for _ in ()).throw(AssertionError("보내면 안 된다")),
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    st = {r["id"]: (r["state"], r["reason"]) for r in tracker.session_chats(conn, iid, sd.SID)}
    assert st[job["chat_id"]][0] == "sent" and st[a] == ("failed", "이어 띄운 세션이 사라졌다")
    assert c.t < 60 and not sessionwake.running(sd.SID)


def test_held_rows_fail_when_the_woken_session_disappears(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가")
    c, regs = Clock(), iter([[sd.reg()], [sd.reg()]])
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: next(regs, []), size_of=lambda p: 0,
                    job_state=lambda id8: None, read_rows=lambda p: [], lookup=lambda s: None,
                    post=lambda *x: (_ for _ in ()).throw(AssertionError("보내면 안 된다")),
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    row = next(r for r in tracker.session_chats(conn, iid, sd.SID) if r["id"] == a)
    assert (row["state"], row["reason"]) == ("failed", "이어 띄운 세션이 사라졌다")


def test_held_socket_failure_marks_that_row_failed(conn):
    import peersock
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가")

    def post(sock, body):
        raise peersock.PeerError("refused")
    c = Clock()
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [sd.reg()], size_of=lambda p: 0,
                    job_state=lambda id8: None, read_rows=lambda p: [td.peer_turn(M1, "p1", 1, T(2))],
                    lookup=lambda s: {"sock": "/s.sock"}, post=post, connect=tracker.connect, sleep=c.sleep, clock=c)
    row = next(r for r in tracker.session_chats(conn, iid, sd.SID) if r["id"] == a)
    assert (row["state"], row["reason"]) == ("failed", "세션 소켓에 못 붙었다: refused")


def test_wake_failure_fails_the_held_rows_with_the_same_reason(conn):
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가")
    _run(conn, job, regs=[[]], resume=lambda *x: (False, "rc=1"))
    row = next(r for r in tracker.session_chats(conn, iid, sd.SID) if r["id"] == a)
    assert (row["state"], row["reason"]) == ("failed", "이어 띄우기 실패 — rc=1")


def test_start_runs_the_job_through_spawn_and_version_moves(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    job, fns, seen = _job(conn, iid), [], []
    monkeypatch.setattr(sessionwake, "run", lambda j, **kw: seen.append((j, sorted(kw))))
    v0 = sessionwake.version()
    sessionwake.start(job, spawn=fns.append)
    assert sessionwake.version() == v0 + 1 and sessionwake.running(sd.SID) and seen == []
    fns[0]()
    assert seen == [(job, ["connect", "job_state", "lookup", "post", "read_rows", "registry", "resume", "size_of"])]


def test_connect_failure_still_drops_the_job_and_releases_the_slot(conn):
    """일의 DB 연결이 던져도(바쁜 DB) 일은 메모리에서 내리고 깨우기 자리를 놓는다 — 안 그러면 그 세션은 콘솔 재시작까지
    모든 보내기가 held, 다른 길은 WAKING_BUSY 다. 이어 띄우기는 부르지 않는다."""
    import sqlite3

    import pytest
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    resumed = []

    def connect():
        raise sqlite3.OperationalError("database is locked")
    with pytest.raises(sqlite3.OperationalError):
        sessionwake.run(job, resume=lambda *a: resumed.append(a) or (True, "woke"), registry=lambda: [],
                        size_of=lambda p: 0, job_state=lambda id8: None, read_rows=lambda p: [], lookup=lambda s: None,
                        post=None, connect=connect, sleep=Clock().sleep, clock=Clock())
    assert not sessionwake.running(sd.SID) and not sessionchat.waking(sd.SID) and resumed == []
    assert sessionwake.hold(sd.SID, job["chat_id"], "늦음") is False


def test_job_state_reads_the_job_folder(tmp_path, monkeypatch):
    """잡 state.json → {state, updatedAt(epoch 초)} — 문서 밖 계약이라 못 읽으면 None(사건 없음)."""
    import claude_run
    monkeypatch.setattr(claude_run, "jobs_dir", lambda: str(tmp_path))
    assert sessionwake.job_state("abcd1234") is None
    (tmp_path / "abcd1234").mkdir()
    f = tmp_path / "abcd1234" / "state.json"
    f.write_text(json.dumps({"state": "stopped", "updatedAt": "2026-09-30T08:30:04.000Z"}))
    assert sessionwake.job_state("abcd1234") == {"state": "stopped", "tempo": "", "updatedAt": 1790757004.0}
    for bad in ("{", "[]", json.dumps({"state": "done", "updatedAt": "어제"})):
        f.write_text(bad)
        assert sessionwake.job_state("abcd1234") is None


def test_conftest_spawn_records_without_running(conn, _isolate_sessionwake, monkeypatch):
    """F3 — 시험 사이에 진짜 데몬 스레드가 남지 않는다: 기본 spawn 은 conftest 가 기록만 하는 가짜로 바꿨다."""
    monkeypatch.setattr(sessionwake, "run", lambda j, **kw: (_ for _ in ()).throw(AssertionError("돌면 안 된다")))
    iid = sd.issue_with_session(conn)
    sessionwake.start(_job(conn, iid))
    assert len(_isolate_sessionwake) == 1 and sessionwake.running(sd.SID)


def test_queued_scheduled_row_that_fails_sends_one_alert_and_a_plain_row_none(conn, monkeypatch):
    """#20289 리뷰 뒤 — 깨우는 중인 세션의 줄에 섰던 예약 글(`via='sched'`)이 일 끝에 실패하면 실패 알림 한 통이다.
    사람이 지금 보낸 글(`via=''`)은 화면이 알리므로 알림이 없다."""
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, kw.get("issue_id"))))
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    job = _job(conn, iid)
    sessionwake.start(job, spawn=lambda fn: None)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held", via="sched")
    b = tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "socket", "나", [], state="held")
    assert sessionwake.hold(sd.SID, a, "본문 가") and sessionwake.hold(sd.SID, b, "본문 나")
    c, sizes = Clock(), iter([0, 10])
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [], size_of=lambda p: next(sizes, 10),
                    job_state=lambda id8: {"state": "stopped", "updatedAt": 9e12}, read_rows=lambda p: [],
                    lookup=lambda s: None, post=lambda *x: (_ for _ in ()).throw(AssertionError("보내면 안 된다")),
                    connect=tracker.connect, sleep=c.sleep, clock=c)
    st = {r["id"]: r["state"] for r in tracker.session_chats(conn, iid, sd.SID)}
    assert st[a] == "failed" and st[b] == "failed"
    assert sent == [("sched_fail", iid)]


@pytest.mark.parametrize("ahead, asks", [(False, 1), (True, 2)])
def test_forward_looks_the_session_up_again_only_after_an_upload(conn, monkeypatch, ahead, asks):
    """이 PC 의 세션은 등록부를 한 번만 읽는다(이슈 #20676). 첨부를 올리느라 시간을 썼으면 그 뒤의 소켓으로 보낸다."""
    iid = sd.issue_with_session(conn)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")
    monkeypatch.setattr(sessionwake.issue_file, "place_ahead", lambda sock, body: ahead)
    seen, posted = [], []

    def lookup(sid):
        seen.append(sid)
        return {"sock": f"/s{len(seen)}.sock"}
    sessionwake._forward(conn, sd.SID, [(a, "본문")], lookup, lambda sock, body: posted.append(sock))
    assert len(seen) == asks and posted == [f"/s{asks}.sock"]


def test_forward_writes_why_when_the_registry_cannot_be_read(conn):
    iid = sd.issue_with_session(conn)
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "가", [], state="held")

    def lookup(sid):
        raise OSError("못 읽는다")
    sessionwake._forward(conn, sd.SID, [(a, "본문")], lookup, lambda *x: pytest.fail("보냈다"), None)
    got = next(r for r in tracker.session_chats(conn, iid, sd.SID) if r["id"] == a)
    assert got["state"] == "failed" and "못 읽는다" in got["reason"]
