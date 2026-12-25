"""보낸 글을 몇 초 들고 있다가 넘기기(이슈 #20705) — `chathold` 와 보내기·예약·끝난 뒤 보내기·끄기·넘기기의 겨룸.

지키는 것: 한 번만 간다(타이머, 대기 일, 취소, 다시 뜬 콘솔이 겹쳐도) · 먼저 보낸 글이 먼저 간다 · 못 넘기면 `failed` 와 알림 한 통 ·
0초면 지금과 같다 · 방금 끈 세션을 깨우지 않는다."""
import json
import sqlite3
import threading
import time

import pytest

import batch
import chathold
import chatsched
import defaults
import forcerelay
import notify
import peersock
import plainchat
import secretary
import secretary_ledger
import sessguard
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker
import transcript_data as td
import work

DUE = sd.NOW + 5


@pytest.fixture(autouse=True)
def _kst(monkeypatch):
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    with sd.pinned_tz("Asia/Seoul"):
        yield


@pytest.fixture
def alerts(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((kind, title, kw)))
    return got


class Env:
    """가짜 등록부·소켓·이어 띄우기. `up` 은 등록부에 산 세션 → 상태 낱말이다."""

    def __init__(self, tmp_path, **up):
        self.tmp, self.up = tmp_path, ({sd.SID: "idle"} if not up else up["up"])
        self.posts, self.resumes, self.spawned, self.fail, self.guard = [], [], [], 0, None

    def lookup(self, sid):
        return {"sock": f"/s/{sid[:4]}", "status": self.up[sid], "pid": 1} if sid in self.up else None

    def post(self, sock, body, **kw):
        if self.fail:
            self.fail -= 1
            raise peersock.PeerError("연결 실패")
        self.posts.append((sock, body))

    def resume(self, sid, prompt, cwd):
        self.resumes.append((sid, prompt, cwd))
        return True, "woke"

    def agents_all(self):
        return [{"id": s[:8], "sid": s, "pid": "", "cwd": str(self.tmp)} for s in (sd.SID, sd.SID2)], ""

    def deps(self):
        return chatsched.Deps(sd.live(), "", self.agents_all, [sd.reg(sid=s, status=v) for s, v in self.up.items()], self.resume,
                              self.lookup, self.post, lambda p: True, self.guard, None, self.spawned.append)

    def send(self, conn, iid, text="들고 있을 글", *, hold=5.0, now=sd.NOW, sid=sd.SID, **kw):
        form = {"sid": [sid], "text": [text], **{k: [kw.pop(k)] for k in ("when", "due", "swap") if k in kw}}
        return sessionchat.send(conn, iid, form, [], agents=sd.live(), agents_err="", agents_all=self.agents_all,
                                resume=self.resume, lookup=self.lookup, post=self.post, sock_exists=lambda p: True, now=now,
                                guard=self.guard, spawn=self.spawned.append, registry=lambda: self.deps().registry, hold=hold, **kw)

    def tick(self, now=DUE, **kw):
        return chathold.tick(deps=self.deps(), now=now, **kw)

    def said(self):
        """세션에 간 글의 마지막 줄 — 보낸 차례."""
        return [b.strip().split("\n")[-1] for _s, b in self.posts]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def iid(conn, tmp_path, monkeypatch):
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작"), td.answer("했다")])
    monkeypatch.setattr(sessguard, "registry_rows", lambda **kw: [])
    return sd.issue_with_session(conn)


def _row(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


@pytest.fixture
def console(env, monkeypatch):
    """콘솔이 건 부수효과와 시계 — `flush` 를 `deps`·`now` 없이 부르는 길(끝난 뒤 보내기 일, 기록 넘기기, 넘기기 되돌리기)용."""
    monkeypatch.setattr(chathold, "DEPS", env.deps)
    monkeypatch.setattr(chathold.time, "time", lambda: DUE)


def _jobs(conn, kind="chat_hold"):
    return [dict(r, payload=json.loads(r["payload"])) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


def _held(env, conn, iid, text="들고 있을 글", **kw):
    code, obj = env.send(conn, iid, text, **kw)
    assert (code, obj["state"]) == (200, "hold"), obj
    return obj["chat_id"]


# ── 들고 있다가 넘기기 ─────────────────────────────────────────────────────────

def test_hold_row_then_sent(conn, env, iid):
    code, obj = env.send(conn, iid)
    assert (code, obj) == (200, {"ok": True, "state": "hold", "due": "2026-09-25T20:30:10.000", "due_ms": int(DUE * 1000),
                                 "mid": obj["mid"], "chat_id": obj["chat_id"]})
    r = _row(conn, obj["chat_id"])
    assert (r["state"], r["sid"], r["due"], r["via"], r["reason"]) == ("hold", sd.SID, obj["due"], "", "")
    (job,) = _jobs(conn)
    assert (job["not_before"], job["payload"]) == (obj["due"], {"iid": iid, "chat_id": r["id"]})
    assert env.tick(now=DUE - 0.01) == 0 and env.posts == []           # 때가 안 됐다
    assert env.tick() == 1 and env.said() == ["들고 있을 글"]
    r = _row(conn, r["id"])
    assert (r["state"], r["mode"], r["sid"]) == ("sent", "socket", sd.SID)
    assert env.tick() == 0 and len(env.posts) == 1


def test_due_keeps_milliseconds(conn, env, iid):
    """초로 자르면 5초가 4초가 된다."""
    _code, obj = env.send(conn, iid, now=sd.NOW + 0.7)
    assert obj["due_ms"] == int(round((DUE + 0.7) * 1000)) == chathold.due_ms(_row(conn, obj["chat_id"]))
    assert env.tick(now=DUE + 0.6) == 0 and env.tick(now=DUE + 0.7) == 1


def test_files_go_with_the_held_message(conn, env, iid):
    code, obj = sessionchat.send(conn, iid, {"sid": [sd.SID], "text": ["그림"]}, [{"name": "img", "filename": "a.png", "data": sd.PNG}],
                                 agents=sd.live(), agents_err="", agents_all=env.agents_all, resume=env.resume, lookup=env.lookup,
                                 post=env.post, sock_exists=lambda p: True, now=sd.NOW, hold=5.0)
    (f,) = tracker.files_for(conn, iid)
    assert (code, _row(conn, obj["chat_id"])["fids"]) == (200, str(f["id"]))
    env.tick()
    assert "a.png" in env.posts[0][1]


def test_cancel_and_tick_race(conn, env, iid):
    """취소와 넘기기가 두 연결에서 함께 — 이긴 쪽은 하나이고, 취소가 이겼으면 글은 안 갔다."""
    for _ in range(8):
        cid, before = _held(env, conn, iid), len(env.posts)
        gate, won = threading.Barrier(2), []

        def cancel():
            c = tracker.connect()
            try:
                gate.wait()
                won.append(tracker.set_session_chat_state(c, cid, "withdrawn", only_from="hold"))
            finally:
                c.close()
        th = threading.Thread(target=cancel)
        th.start()
        gate.wait()
        env.tick()
        th.join()
        assert (won, len(env.posts) - before, _row(conn, cid)["state"]) in (([1], 0, "withdrawn"), ([0], 1, "sent"))


def test_cancel_between_read_and_claim_posts_nothing(conn, env, iid, alerts):
    """넘기는 쪽이 행을 읽은 뒤 취소가 먼저 쳤다 — 가드 자리에서 끼어든다."""
    cid = _held(env, conn, iid)

    def guard(c, bg, resume):
        tracker.set_session_chat_state(conn, cid, "withdrawn", only_from="hold")
        return ""
    env.guard = guard
    env.tick()
    assert env.posts == [] and _row(conn, cid)["state"] == "withdrawn" and alerts == []


def test_restart_delivers_once(conn, env, iid, monkeypatch):
    cid = _held(env, conn, iid)
    p = _jobs(conn)[0]["payload"]
    assert chathold.run_hold(p, deps=env.deps(), now=DUE)[1:] == ("done", {"state": "sent"})      # 타이머 없이 일만으로
    assert env.tick() == 0 and chathold.run_hold(p, deps=env.deps(), now=DUE)[1] == "done"
    assert len(env.posts) == 1 and _row(conn, cid)["state"] == "sent"
    # 타이머와 일이 함께 돈다
    _held(env, conn, iid, "둘째")
    p = _jobs(conn)[-1]["payload"]
    ths = [threading.Thread(target=f) for f in (env.tick, lambda: chathold.run_hold(p, deps=env.deps(), now=DUE))]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert env.said() == ["들고 있을 글", "둘째"]


def test_restart_loop_picks_up_a_stale_lease(conn, env, iid, console):
    """집은 채 콘솔이 내려간 일도 대기 일 고리가 다시 넣어 넘긴다."""
    _held(env, conn, iid)
    conn.execute("UPDATE work SET state='leased', lease_until='2000-01-01T00:00:00'")
    conn.commit()
    assert len(work.run_queued(conn, now="2026-09-25T20:30:11")) == 1
    assert len(env.posts) == 1 and _jobs(conn)[0]["state"] == "done"


def test_boot_arms_the_timer(conn, env, iid, _no_chat_hold_thread, monkeypatch):
    assert chathold.boot(conn) == 0 and _no_chat_hold_thread == []
    _held(env, conn, iid)
    monkeypatch.setattr(chathold, "_on", False)                         # 콘솔이 다시 떴다
    monkeypatch.setattr(chathold, "_alarm", None)
    assert chathold.boot(conn) == 1 and chathold._alarm == DUE and len(_no_chat_hold_thread) == 2


def test_crash_after_claim_is_not_sent_again(conn, env, iid):
    """잡은 뒤 소켓에 넣기 전에 죽었다 — 예약 발송과 같다: `sent` 로 남고 다시 보내지 않는다."""
    cid = _held(env, conn, iid)

    class Died(BaseException):
        pass

    def die(sock, body, **kw):
        raise Died
    d = env.deps()._replace(post=die)
    with pytest.raises(Died):
        chathold.tick(deps=d, now=DUE)
    assert _row(conn, cid)["state"] == "sent"
    assert env.tick() == 0 and chathold.run_hold({"iid": iid, "chat_id": cid}, deps=env.deps(), now=DUE)[1] == "done" and env.posts == []


def test_wakes_the_chosen_session(conn, env, iid):
    """그사이 꺼졌으면 사람이 고른 그 세션을 깨운다 — 이 이슈의 산 다른 세션으로 돌리지 않는다."""
    tracker.add_session(conn, iid, "둘째", claude_sid=sd.SID2, bg_id="66666666")
    cid = _held(env, conn, iid)
    env.up = {sd.SID2: "idle"}
    env.tick()
    r = _row(conn, cid)
    assert (r["state"], r["mode"], r["sid"]) == ("waking", "resume", sd.SID) and env.posts == []
    assert sessionwake._jobs[sd.SID]["job"]["chat_id"] == cid and len(env.spawned) == 1


def test_no_sched_mark(conn, env, iid):
    cid = _held(env, conn, iid)
    env.tick()
    assert _row(conn, cid)["via"] == ""
    log = conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]
    assert log.endswith("socket)") and "예약" not in log


def test_handover_releases_the_stop(conn, env, iid):
    """끝난 턴에 남은 멈춤 — 들고 있는 동안은 두고, 넘길 때 푼다."""
    sessionctl.put_marker(sd.SID, tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p0"), "p0", 0)
    _held(env, conn, iid)
    assert sessionctl.marker(sd.SID)
    env.tick()
    assert sessionctl.marker(sd.SID) is None and len(env.posts) == 1


def test_a_stop_that_could_not_be_released_is_written_in_the_issue(conn, env, iid, monkeypatch):
    """저절로 넘긴 글이라 응답을 볼 화면이 없다(다른 PC 의 세션, 이슈 #20676). 글은 갔다."""
    def stuck(*a):
        raise sessionctl.Stuck(sessionctl.CANCEL_UNSURE)
    monkeypatch.setattr(sessionctl, "release", stuck)
    _held(env, conn, iid)
    env.tick()
    assert len(env.posts) == 1
    assert any(sessionctl.CANCEL_UNSURE in r["text"] for r in tracker.logs(conn, iid))


def test_zero_is_today(conn, env, iid):
    code, obj = env.send(conn, iid, hold=0)
    assert (code, obj) == (200, {"ok": True, "state": "sent", "mode": "socket", "mid": obj["mid"], "chat_id": obj["chat_id"]})
    r = _row(conn, obj["chat_id"])
    assert (r["state"], r["due"], r["via"], r["reason"]) == ("sent", "", "", "") and _jobs(conn) == [] and chathold._alarm is None


def test_refusals_do_not_wait(conn, env, iid):
    env.guard = lambda c, bg, resume: "다른 세션이 산다"
    assert env.send(conn, iid) == (409, {"error": "다른 세션이 산다"})
    assert env.send(conn, iid, text="")[0] == 400 and env.send(conn, iid, sid=sd.SID2)[0] == 400
    assert tracker.hold_chats(conn) == []


@pytest.mark.parametrize("when", ["after", "stop", "kept"])
def test_other_times_do_not_hold(conn, env, iid, when):
    env.up = {sd.SID: "busy"}
    code, obj = env.send(conn, iid, when=when, stop=lambda *a: (200, {"ok": True}))
    assert (code, obj["state"]) == (200, "kept" if when == "kept" else "after")


def test_inner_sends_do_not_hold(conn, env, iid, monkeypatch):
    """안에서 부르는 길(다시 보내기, 카드 답)은 `hold` 를 안 준다 — 주는 곳은 라우트 하나다."""
    kw = dict(agents=sd.live(), agents_err="", agents_all=env.agents_all, registry=[sd.reg()], resume=env.resume, lookup=env.lookup,
              post=env.post, now=sd.NOW)
    seen = []
    real = sessionchat.send
    monkeypatch.setattr(sessionchat, "send", lambda *a, **k: seen.append(k) or real(*a, **{**k, "sock_exists": lambda p: True}))
    old = tracker.add_session_chat(conn, iid, sd.SID, "c0000dead", "socket", "못 간 글", [], state="failed", reason="연결 실패")
    code, obj = sessionacts.act(conn, iid, "resend", {"sid": [sd.SID], "mid": ["c0000dead"]}, **kw)
    assert (code, obj["state"], _row(conn, obj["chat_id"])["resend_of"]) == (200, "sent", old)
    monkeypatch.setattr(sessionacts.permask, "card_of", lambda *a, **k: ({"input": {"questions": [
        {"question": "무엇을?", "options": [{"label": "가"}, {"label": "나"}]}]}}, None))
    code, obj = sessionacts.act(conn, iid, "kill-answer", {"sid": [sd.SID], "picks": [json.dumps({"0": {"labels": ["가"]}})]},
                                stop_session=lambda bg: (True, "stopped"), wait_gone=lambda sid, **k: True, **kw)
    assert code == 200 and obj["state"] == "sent", obj
    assert len(seen) == 2 and all("hold" not in k for k in seen)


def test_route_passes_the_setting(conn, monkeypatch):
    import console
    got = []
    monkeypatch.setattr(sessionchat, "send", lambda *a, **kw: got.append(kw["hold"]) or (200, {}))
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    console.sessionchat_send(1, {}, [])
    tracker.setting_set(conn, "talk.hold_s", "0")
    console.sessionchat_send(1, {}, [])
    assert got == [5.0, 0.0]
    assert [v for v, _l in defaults.spec("talk.hold_s").options] == ["0", "3", "5", "10"]


# ── 차례 ──────────────────────────────────────────────────────────────────────

def test_two_holds_in_order(conn, env, iid):
    """둘째의 때가 먼저 와도(10초를 3초로 바꿨다) 먼저 보낸 글이 먼저 간다."""
    a = _held(env, conn, iid, "첫째", hold=10)
    b = _held(env, conn, iid, "둘째", hold=3)
    assert chathold.due_ms(_row(conn, a)) > chathold.due_ms(_row(conn, b))
    assert env.tick(now=sd.NOW + 3) == 2 and env.said() == ["첫째", "둘째"]


def test_later_hold_waits_for_its_time(conn, env, iid):
    _held(env, conn, iid, "첫째", hold=3)
    _held(env, conn, iid, "둘째", hold=10)
    assert env.tick(now=sd.NOW + 3) == 1 and env.said() == ["첫째"]
    assert chathold._alarm == sd.NOW + 3                              # 이미 걸린 이른 때는 그대로다
    chathold._alarm = None
    env.tick(now=sd.NOW + 4)
    assert chathold._alarm == sd.NOW + 10


def test_direct_send_flushes_hold_first(conn, env, iid):
    _held(env, conn, iid, "먼저")
    assert env.send(conn, iid, "바로 가는 글", hold=0)[1]["state"] == "sent" and env.said() == ["먼저", "바로 가는 글"]


def test_direct_send_waits_for_a_handover_in_flight(conn, env, iid):
    """앞 글을 소켓에 넣는 사이에 온 글은 그 글이 들어간 뒤에 간다."""
    _held(env, conn, iid, "먼저")
    inside, go = threading.Event(), threading.Event()

    def slow(sock, body, **kw):
        inside.set()
        go.wait(10)
        env.posts.append((sock, body))
    d = env.deps()._replace(post=slow)
    a = threading.Thread(target=lambda: chathold.tick(deps=d, now=DUE))

    def direct():
        c = tracker.connect()
        try:
            env.send(c, iid, "나중", hold=0)
        finally:
            c.close()
    b = threading.Thread(target=direct)
    a.start()
    assert inside.wait(10)
    b.start()
    b.join(0.3)
    assert b.is_alive() and env.posts == []
    go.set()
    a.join()
    b.join()
    assert env.said() == ["먼저", "나중"]


def test_sched_flushes_hold_first(conn, env, iid):
    code, obj = chatsched.keep(conn, iid, {"when": ["sched"], "text": ["예약 글"], "due": ["2026-09-25T20:36"]}, [], agents=sd.live(),
                               agents_err="", now=sd.NOW)
    assert code == 200
    p = _jobs(conn, "chat_sched")[0]["payload"]
    _held(env, conn, iid, "방금 보낸 글", now=sd.NOW + 358)
    _val, state, _res = chatsched.run_sched(p, deps=env.deps(), limit=lambda *a: False, now=sd.NOW + 360)
    assert state == "done" and env.said() == ["방금 보낸 글", "예약 글"]


def test_send_now_from_a_kept_bubble_flushes_first(conn, env, iid):
    cid = chatsched.keep(conn, iid, {"when": ["kept"], "text": ["둔 글"]}, [], agents=sd.live(), agents_err="", now=sd.NOW)[1]["chat_id"]
    _held(env, conn, iid, "방금 보낸 글")
    code, obj = chatsched.fire_now(conn, iid, tracker.session_chat_row(conn, iid, cid), env.deps(), now=sd.NOW + 1, limit=lambda *a: False)
    assert (code, obj["state"]) == (200, "sent") and env.said() == ["방금 보낸 글", "둔 글"]


def test_after_to_idle_flushes_first(conn, env, iid):
    _held(env, conn, iid, "먼저")
    assert env.send(conn, iid, "끝난 뒤", when="after")[1]["state"] == "sent" and env.said() == ["먼저", "끝난 뒤"]


def test_after_to_busy_leaves_the_hold(conn, env, iid):
    """일하는 세션의 「끝난 뒤」는 지금 나가지 않는다 — 앞 글의 취소할 시간을 뺏지 않는다."""
    env.up = {sd.SID: "busy"}
    cid = _held(env, conn, iid, "먼저")
    assert env.send(conn, iid, "끝난 뒤", when="after")[1]["state"] == "after"
    assert _row(conn, cid)["state"] == "hold" and env.posts == []


def test_stop_flushes_before_the_stop(conn, env, iid):
    """멈추고 보내기 — 앞 글을 나중에 넘기면 그 넘김이 방금 건 멈춤을 푼다."""
    env.up, order = {sd.SID: "busy"}, []
    _held(env, conn, iid, "먼저")
    env.send(conn, iid, "멈추고", when="stop", stop=lambda *a: order.append(env.said()) or (200, {"ok": True}))
    assert order == [["먼저"]]


def test_after_job_lets_an_earlier_hold_go_first(conn, env, iid, console, tmp_path):
    """먼저 보낸 글(hold) 뒤에 「끝난 뒤」를 보냈는데 턴이 먼저 끝났다 — 앞 글이 가고 뒷글은 그 턴이 끝난 뒤다."""
    env.up = {sd.SID: "busy"}
    _held(env, conn, iid, "먼저")
    after = env.send(conn, iid, "끝난 뒤", when="after")[1]["chat_id"]
    env.up = {sd.SID: "idle"}
    sock = tmp_path / "s.sock"
    sock.write_text("")
    p = _jobs(conn, "chat_after")[0]["payload"]
    kw = dict(registry=lambda broken=None: [{**sd.reg(), "sock": str(sock)}], post=env.post)
    assert sessionchat.run_after(p, **kw)[1] == "held" and env.said() == ["먼저"] and _row(conn, after)["state"] == "after"
    assert sessionchat.run_after(p, **kw)[1] == "done" and env.said() == ["먼저", "끝난 뒤"]


def test_forwarded_log_lets_an_earlier_hold_go_first(conn, env, iid, console, monkeypatch):
    monkeypatch.setattr(sessionchat, "forwards", lambda row: True)
    _held(env, conn, iid, "먼저")
    assert sessionchat.forward(conn, iid, text="기록 글", lookup=env.lookup, post=env.post, sock_exists=lambda p: True)[0] == "sent"
    assert env.said() == ["먼저", "기록 글"]


# ── 못 넘길 때 ────────────────────────────────────────────────────────────────

def test_failed_hold_alerts_once_with_its_own_title(conn, env, iid, alerts):
    cid = _held(env, conn, iid)
    env.fail = 1
    env.tick()
    env.tick()
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["reason"].startswith("세션 소켓에 못 붙었다")
    ((kind, title, kw),) = alerts
    assert (kind, title) == ("sched_fail", f"글을 못 보냈다 — #{iid}") and "예약" not in kw["gist"]


def test_refused_at_handover_fails_once(conn, env, iid, alerts):
    cid = _held(env, conn, iid)
    env.guard = lambda c, bg, resume: "다른 세션이 산다"
    env.tick()
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"], len(alerts)) == ("failed", "다른 세션이 산다", 1)


def test_wake_failure_and_wake_line_failure_alert(conn, env, iid, alerts):
    """깨우기 일의 끝에서 실패한 글과, 그 줄에 섰다 실패한 글 — 둘 다 알림 한 통씩이고 제목은 예약이 아니다."""
    env.up = {}
    a, b = _held(env, conn, iid, "깨우는 글"), _held(env, conn, iid, "줄에 선 글")
    env.tick()
    assert [_row(conn, c)["state"] for c in (a, b)] == ["waking", "held"]
    job = sessionwake._jobs[sd.SID]["job"]
    sizes = iter([0, 10])
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: [], size_of=lambda p: next(sizes, 10),
                    job_state=lambda i: {"state": "stopped", "updatedAt": 9e12}, read_rows=lambda p: [], lookup=lambda s: None,
                    post=env.post, connect=tracker.connect, sleep=lambda s: None, clock=lambda: 0.0)
    assert _row(conn, b)["state"] == "failed" and [t for _k, t, _kw in alerts] == [f"글을 못 보냈다 — #{iid}"]
    alerts.clear()
    c = _held(env, conn, iid, "또 깨우는 글")
    env.tick()
    sessionwake.run(sessionwake._jobs[sd.SID]["job"], resume=lambda *x: (False, "boom"), registry=lambda: [], size_of=lambda p: 0,
                    job_state=lambda i: None, read_rows=lambda p: [], lookup=lambda s: None, post=env.post, connect=tracker.connect)
    assert _row(conn, c)["state"] == "failed" and [t for _k, t, _kw in alerts] == [f"글을 못 보냈다 — #{iid}"]


def test_busy_wake_slot_is_seen_again_in_a_second(conn, env, iid, alerts):
    env.up = {}
    a, b = _held(env, conn, iid, "첫째"), _held(env, conn, iid, "둘째")
    assert sessionchat._claim_wake(sd.SID)
    chathold._alarm = None
    assert env.tick() == 0 and chathold._alarm == DUE + 1 and alerts == []
    assert chathold.run_hold({"iid": iid, "chat_id": b}, deps=env.deps(), now=DUE)[1:] == ("held", {"retry_sec": 1})
    sessionchat._release_wake(sd.SID, False)
    assert env.tick(now=DUE + 1) == 2 and [_row(conn, c)["state"] for c in (a, b)] == ["waking", "held"]


def test_one_hour_late_fails(conn, env, iid, alerts):
    cid = _held(env, conn, iid)
    env.tick(now=DUE + chathold.LATE_MAX_SEC + 1)
    assert _row(conn, cid)["reason"] == chathold.LATE and len(alerts) == 1 and env.posts == []


def test_an_old_held_message_is_not_sent_hours_later(conn, env, iid, alerts):
    """되돌렸다가 나중에 다시 올려도 몇 시간 묵은 글은 안 나간다. 한 시간 안이면 간다."""
    old = _held(env, conn, iid, "묵은 글")
    env.tick(now=DUE + 2 * 3600)
    assert _row(conn, old)["state"] == "failed" and "1시간" in _row(conn, old)["reason"] and env.posts == [] and len(alerts) == 1
    near = _held(env, conn, iid, "조금 늦은 글")
    env.tick(now=DUE + 3500)
    assert _row(conn, near)["state"] == "sent" and env.said() == ["조금 늦은 글"]


def test_one_delivery_blowing_up_does_not_stop_the_others(conn, env, iid, alerts, monkeypatch):
    other = sd.issue_with_session(conn, claude_sid=sd.SID2, bg="66666666")
    env.up[sd.SID2] = "idle"
    a, b = _held(env, conn, iid, "터지는 글"), _held(env, conn, other, "멀쩡한 글", sid=sd.SID2)
    real = chatsched.deliver
    monkeypatch.setattr(chatsched, "deliver", lambda c, i, *x, **kw: 1 / 0 if i == iid else real(c, i, *x, **kw))
    env.tick()
    assert _row(conn, a)["state"] == "failed" and _row(conn, b)["state"] == "sent" and len(alerts) == 1


def test_relay_started_parks(conn, env, iid, alerts):
    cid = _held(env, conn, iid)
    rid = tracker.relay_begin(conn, iid, {"old_bg": sd.BG, "old_sid": sd.SID, "olds": [[sd.BG, sd.SID]]})
    assert env.tick() == 1
    (p,) = tracker.parked_chats(conn, iid)
    assert (p["id"], p["reason"]) == (cid, "gap") and env.posts == [] and env.resumes == [] and alerts == []
    # 받아 둔 뒤 도는 일은 할 일이 없다 — 옛 세션으로 새지 않는다
    assert chathold.run_hold(_jobs(conn)[0]["payload"], deps=env.deps(), now=DUE)[1] == "done"
    assert env.posts == [] and tracker.parked_chats(conn, iid)[0]["id"] == cid
    tracker.relay_set(conn, rid, "done")


def test_open_lease_goes_to_the_new_generation(conn, env, iid, monkeypatch):
    """인계 잠금이 열린 채 옛 세대가 꺼졌다 — 지금 보내기와 같이 새 세대로 간다. 아직 안 떴으면 기다린다."""
    tracker.add_session(conn, iid, "새 세대", claude_sid=sd.SID2, bg_id="66666666")
    cid = _held(env, conn, iid)
    monkeypatch.setattr(tracker, "leases_open", lambda c, i: [{"new_bg": "66666666"}])
    env.up = {}
    assert env.tick() == 0 and _row(conn, cid)["state"] == "hold"
    env.up = {sd.SID2: "idle"}
    assert env.tick() == 1 and (_row(conn, cid)["state"], _row(conn, cid)["sid"]) == ("sent", sd.SID2) and env.resumes == []


def test_limit_turns_sched(conn, env, iid, monkeypatch):
    cid = _held(env, conn, iid)
    monkeypatch.setattr(chatsched, "limit_held", lambda c, sid, now: True)
    env.tick()
    r = _row(conn, cid)
    assert (r["state"], r["reason"], r["due"]) == ("sched", "limit", "2026-09-25T20:30:10") and env.posts == []
    (job,) = _jobs(conn, "chat_sched")
    assert job["payload"] == {"iid": iid, "chat_id": cid, "due": r["due"], "try": 1} and job["not_before"] == "2026-09-25T20:40:10"
    assert chatsched.run_sched(job["payload"], deps=env.deps(), limit=lambda *a: False, now=DUE + 600)[1] == "done" and len(env.posts) == 1


@pytest.mark.parametrize("status,want", [("busy", "after"), ("idle", "sent")])
def test_reason_after_waits_only_for_a_busy_target(conn, env, iid, status, want):
    """다른 대화로 옮긴 글(`reason='after'`) — 그쪽이 일하는 중이면 끼워 넣지 않고 끝난 뒤로 넘긴다."""
    obj = chathold.keep(conn, iid, sd.SID, "옮긴 글", [], sec=5, now=sd.NOW, reason="after")
    env.up = {sd.SID: status}
    env.tick()
    r = _row(conn, obj["chat_id"])
    assert (r["state"], r["reason"], len(env.posts), len(_jobs(conn, "chat_after"))) == (want, "", int(want == "sent"), int(want == "after"))


# ── 타이머 ────────────────────────────────────────────────────────────────────

def test_timer_sleeps_when_nothing_is_held(conn, env, iid, _no_chat_hold_thread):
    assert chathold._nap(sd.NOW) is None                              # 깨울 때까지 잔다
    env.tick()
    assert chathold._alarm is None and _no_chat_hold_thread == []
    _held(env, conn, iid)
    assert chathold._nap(sd.NOW) == 5 and chathold._nap(DUE + 9) == 0 and _no_chat_hold_thread == [chathold._loop]
    _held(env, conn, iid)
    assert len(_no_chat_hold_thread) == 1                             # 스레드는 하나다


def test_timer_survives_a_failed_round(monkeypatch):
    rounds = []

    class Done(BaseException):
        pass

    def tick(**_kw):
        rounds.append(1)
        if len(rounds) > 1:
            raise Done
        raise RuntimeError("DB 를 못 열었다")
    monkeypatch.setattr(chathold, "tick", tick)
    monkeypatch.setattr(chathold, "OOPS_SEC", 0)
    chathold.arm(time.time())
    with pytest.raises(Done):
        chathold._loop()
    tracker.clear_src()
    assert len(rounds) == 2 and chathold._on is False                 # 스레드가 죽으면 다음 `arm` 이 새로 띄운다


def test_watch_hands_an_after_row_each_second(conn, env, iid, tmp_path, monkeypatch):
    env.up = {sd.SID: "busy"}
    cid = env.send(conn, iid, "고쳐 쓴 글", when="after")[1]["chat_id"]
    sock, status = tmp_path / "s.sock", ["busy"]
    sock.write_text("")
    monkeypatch.setattr(sessguard, "registry_rows", lambda **kw: [{**sd.reg(status=status[0]), "sock": str(sock)}])
    monkeypatch.setattr(sessionchat.dispatch, "post_chat", env.post)
    chathold.watch(cid)
    chathold._alarm = None
    assert env.tick() == 0 and chathold._alarm == DUE + 1
    status[0] = "idle"
    assert env.tick(now=DUE + 1) == 1 and env.said() == ["고쳐 쓴 글"] and chathold._watching == {}


# ── 들고 있는 동안 세션이 바뀐다 ───────────────────────────────────────────────

def _kill(conn, env, iid, stop=lambda bg: (True, "stopped")):
    return sessionacts.act(conn, iid, "kill", {"sid": [sd.SID]}, agents=sd.live(), agents_err="", agents_all=env.agents_all,
                           registry=[sd.reg(status="busy")], resume=env.resume, lookup=env.lookup, post=env.post, now=sd.NOW,
                           stop_session=stop)


def test_kill_withdraws_the_hold(conn, env, iid):
    cid = _held(env, conn, iid)
    assert _kill(conn, env, iid)[0] == 200
    assert _row(conn, cid)["state"] == "withdrawn"
    ctl = tracker.session_ctls(conn, sd.SID)[-1]
    assert json.loads(ctl["detail"])["unread"] == [_row(conn, cid)["mid"]]
    env.up = {}
    assert env.tick() == 0 and env.resumes == [] and env.spawned == []


def test_timer_steps_aside_while_the_session_is_being_killed(conn, env, iid):
    """끄는 사이에 때가 됐다 — 넘기기는 비켜서 1초 뒤 다시 보고(다른 대화를 세우지 않는다), 끄기가 끝나면 넘길 글이 없다."""
    cid, got = _held(env, conn, iid), []

    def stop(bg):
        chathold._alarm = None
        th = threading.Thread(target=lambda: got.append(env.tick()))
        th.start()
        th.join(10)
        got.append((_row(conn, cid)["state"], chathold._alarm))
        env.up = {}
        return True, "stopped"
    assert _kill(conn, env, iid, stop)[0] == 200
    assert got == [0, ("hold", DUE + 1)]
    env.tick(now=DUE + 1)
    assert _row(conn, cid)["state"] == "withdrawn" and env.posts == [] and env.spawned == []


def test_kill_that_lost_the_race_is_no_error(conn, env, iid):
    """끄기가 목록을 읽은 뒤 넘어간 글 — 거두기는 0행이고 끄기는 그대로 된다."""
    cid = _held(env, conn, iid)
    held = tracker.hold_chats(conn, iid, sd.SID)
    env.tick()
    code, _obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(), rows=[], held=held, stop_session=lambda bg: (True, ""))
    assert code == 200 and _row(conn, cid)["state"] == "sent"


def test_kill_confirm_lists_the_hold(conn, env, iid):
    cid = _held(env, conn, iid)
    kd = sessionchat.kill_data([], tracker.hold_chats(conn, iid, sd.SID), {"tool": None}, True)
    assert kd["unread"] == [{"mid": _row(conn, cid)["mid"], "who": "", "text": "들고 있을 글"}]


def test_secretary_swap_yields_to_a_hold(conn, env, iid):
    assert not secretary._human_first(conn, sd.SID)
    cid = _held(env, conn, iid)
    conn.execute("UPDATE issue_session_chat SET updated='2020-01-01T00:00:00'")
    conn.commit()
    assert secretary._human_first(conn, sd.SID) and secretary._texts(conn, iid, sd.BG)[0] == 1
    tracker.add_log(conn, iid, f"{secretary_ledger.LOG_HEAD} 갱신 — 열린 일 0개")
    assert "안 읽은 사람 말이 있다(1건)" in secretary.ledger_stale(conn, iid, sd.BG)
    tracker.set_session_chat_state(conn, cid, "withdrawn", only_from="hold")
    assert secretary._texts(conn, iid, sd.BG)[0] == 0


def test_chat_with_a_hold_is_not_archived(conn):
    iid, _new = plainchat.create(conn, "물음", repo="none", nonce="")
    row = {"turn": "", "issue_id": iid, "hold_at": ""}
    assert plainchat.archive_refusal(conn, row) == ""
    chathold.keep(conn, iid, sd.SID, "글", [], sec=5, now=sd.NOW)
    assert "보내려고 기다리는 글" in plainchat.archive_refusal(conn, row)


def _relay_deps(env):
    return forcerelay.Deps(registry=lambda: [{**sd.reg(), "sock": "/s/1111"}], post=env.post, lookup=env.lookup, tail=lambda p: [],
                           path_for=lambda sid: "", sock_exists=lambda p: True)


def _moved(conn, env, iid):
    """넘기기를 시작해 들고 있던 글을 옮긴 상태 → (relay 행 번호, detail)."""
    d = {"old_bg": sd.BG, "old_sid": sd.SID, "olds": [[sd.BG, sd.SID]]}
    rid = tracker.relay_begin(conn, iid, d)
    d["moved"] = forcerelay._move_old(conn, iid, sd.SID, _relay_deps(env))
    tracker.relay_set(conn, rid, "asked", moved=d["moved"])
    return rid, d


def test_relay_moves_the_hold_and_its_job_does_nothing(conn, env, iid):
    """넘기기가 옛 세션을 끄기 전에 옮긴다 — 때가 와도 타이머와 남은 대기 일이 옛 세션을 깨우지 않고, 새 세션이 받는다."""
    cid = _held(env, conn, iid)
    rid, d = _moved(conn, env, iid)
    assert d["moved"] == [[cid, "hold", sd.SID]] and tracker.parked_chats(conn, iid)[0]["reason"] == "gap"
    env.up = {}
    assert env.tick() == 0 and chathold.run_hold(_jobs(conn)[0]["payload"], deps=env.deps(), now=DUE)[1:] == ("done", {"state": "held"})
    assert env.posts == [] and env.spawned == []
    tracker.relay_set(conn, rid, "done")
    assert forcerelay.deliver(conn, iid, sid=sd.SID2, sock="/s/new", post=env.post, n_new=2) == 1
    assert env.posts[0][0] == "/s/new" and _row(conn, cid)["sid"] == sd.SID2


@pytest.mark.parametrize("how", ["stop_failed", "console_restarted"])
@pytest.mark.parametrize("reason", ["", "after"])
def test_relay_failure_brings_the_hold_back(conn, env, iid, how, reason):
    """끄기에 실패했거나 콘솔이 다시 떴다 — 글은 `sent` 가 아니라 다시 `hold` 이고, 새 대기 일과 타이머가 넘긴다."""
    cid = chathold.keep(conn, iid, sd.SID, "들고 있을 글", [], sec=5, now=sd.NOW, reason=reason)["chat_id"]
    due = _row(conn, cid)["due"]
    rid, d = _moved(conn, env, iid)
    chathold._alarm = None
    if how == "stop_failed":
        forcerelay._fail_stop(conn, iid, rid, d, "끄지 못했다", _relay_deps(env))
    else:
        forcerelay.recover(conn, deps=_relay_deps(env))
    r = _row(conn, cid)
    assert (r["state"], r["sid"], r["due"], r["via"], r["reason"]) == ("hold", sd.SID, due, "", reason) and env.posts == []
    assert len(_jobs(conn)) == 2 and chathold._alarm == DUE
    assert env.tick() == 1 and env.said() == ["들고 있을 글"] and _row(conn, cid)["via"] == ""


def test_relay_failure_sends_the_hold_before_the_gap_message(conn, env, iid, console):
    _held(env, conn, iid, "먼저")
    rid, d = _moved(conn, env, iid)
    tracker.park_chat(conn, iid, "c0000beef", "틈 글", [], kind="gap")
    forcerelay._fail_stop(conn, iid, rid, d, "끄지 못했다", _relay_deps(env))
    assert env.said() == ["먼저", "틈 글"]


def test_sent_while_relaying_keeps_order(conn, env, iid):
    """넘기는 중에 온 글은 받아 둔다 — 앞서 들고 있던 글도 함께 받아 둬 번호 차례로 간다."""
    a = _held(env, conn, iid, "먼저")
    tracker.relay_begin(conn, iid, {"old_bg": sd.BG, "old_sid": sd.SID, "olds": [[sd.BG, sd.SID]]})
    b = env.send(conn, iid, "틈 글")[1]["chat_id"]
    assert [p["id"] for p in tracker.parked_chats(conn, iid)] == [a, b]


# ── 잡은 뒤의 예외(리뷰 1회차 I1) ─────────────────────────────────────────────

def _locked(*a, **kw):
    raise sqlite3.OperationalError("database is locked")


def _talk_log_fails(monkeypatch):
    real = tracker.add_log
    monkeypatch.setattr(tracker, "add_log", lambda c, i, text, **kw: _locked() if text.startswith("[대화]") else real(c, i, text, **kw))


def test_log_failure_does_not_stop_the_wake(conn, env, iid, alerts, monkeypatch):
    """기록 줄을 못 남겨도 세션은 깨운다 — 안 그러면 행이 `waking` 으로 남고 아무도 안 깨운다."""
    env.up, cid = {}, _held(env, conn, iid)
    _talk_log_fails(monkeypatch)
    env.tick()
    assert _row(conn, cid)["state"] == "waking" and len(env.spawned) == 1 and alerts == []
    env.tick(now=DUE + 1)
    assert len(env.spawned) == 1


def test_log_failure_after_the_post_is_not_a_failure(conn, env, iid, alerts, monkeypatch):
    """글은 들어갔다 — 실패로 적으면 사람이 다시 보내 두 번 간다."""
    a, b = _held(env, conn, iid, "첫째"), _held(env, conn, iid, "둘째")
    _talk_log_fails(monkeypatch)
    assert env.tick() == 2 and env.said() == ["첫째", "둘째"] and alerts == []
    assert [_row(conn, c)["state"] for c in (a, b)] == ["sent", "sent"]


@pytest.mark.parametrize("err", [RuntimeError("뜻밖"), sqlite3.OperationalError("database is locked")])
def test_unexpected_post_error_fails_and_alerts_once(conn, env, iid, alerts, err):
    cid = _held(env, conn, iid)

    def boom(sock, body, **kw):
        raise err
    chathold.tick(deps=env.deps()._replace(post=boom), now=DUE)
    env.tick(now=DUE + 1)
    r = _row(conn, cid)
    assert r["state"] == "failed" and str(err) in r["reason"] and env.posts == []
    assert [t for _k, t, _kw in alerts] == [f"글이 들어갔는지 모름 — #{iid}"]


def test_sched_post_error_keeps_its_own_title(conn, env, iid, alerts):
    chatsched.keep(conn, iid, {"when": ["sched"], "text": ["예약 글"], "due": ["2026-09-25T20:36"]}, [], agents=sd.live(), agents_err="",
                   now=sd.NOW)
    (job,) = _jobs(conn, "chat_sched")

    def boom(sock, body, **kw):
        raise RuntimeError("뜻밖")
    chatsched.run_sched(job["payload"], deps=env.deps()._replace(post=boom), limit=lambda *a: False, now=sd.NOW + 360)
    assert _row(conn, job["payload"]["chat_id"])["state"] == "failed" and len(_jobs(conn, "chat_sched")) == 1
    assert [t for _k, t, _kw in alerts] == [f"예약한 글이 들어갔는지 모름 — #{iid}"]


@pytest.mark.parametrize("up,title", [({}, "글을 못 보냈다"), ({sd.SID: "idle"}, "글이 들어갔는지 모름")])
def test_claimed_but_not_handed_over_is_settled_when_the_db_unlocks(conn, env, iid, alerts, monkeypatch, up, title):
    """잡은 뒤에 졌는데 DB 가 잠겨 실패도 못 적었다 — 풀리면 타이머가 마저 적고 알림은 한 통이다."""
    env.up, env.fail, cid = up, 1, _held(env, conn, iid)
    monkeypatch.setattr(sessionwake, "start", lambda *a, **kw: _locked())
    real, on = tracker.set_session_chat_state, [True]
    monkeypatch.setattr(tracker, "set_session_chat_state", lambda c, i, st, **kw: _locked() if on[0] and st == "failed" else real(c, i, st, **kw))
    chathold._alarm = None
    env.tick()
    assert _row(conn, cid)["state"] in ("sent", "waking") and alerts == [] and chathold._alarm is not None
    on[0] = False
    env.tick(now=DUE + 1)
    env.tick(now=DUE + 2)
    assert _row(conn, cid)["state"] == "failed" and [t for _k, t, _kw in alerts] == [f"{title} — #{iid}"] and env.posts == []


def test_wake_that_cannot_start_alerts_once(conn, env, iid, alerts):
    """일 스레드를 못 띄운 것은 `deliver` 가 적고 알린다 — 뒤처리가 한 통 더 내지 않는다."""
    env.up, cid = {}, _held(env, conn, iid)

    def no(fn):
        raise RuntimeError("can't start new thread")
    chathold.tick(deps=env.deps()._replace(spawn=no), now=DUE)
    env.tick(now=DUE + 1)
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"]) == ("failed", sessionchat.WAKE_START_FAIL) and len(alerts) == 1
    assert not sessionchat.waking(sd.SID) and env.posts == [] and env.spawned == []


def test_locked_claim_is_tried_again_and_goes_once(conn, env, iid, alerts, monkeypatch):
    """잡기 전에 잠겼다 — 아직 들고 있는 글이라 실패가 아니고, 다음 바퀴에 한 번 간다."""
    cid, real, left = _held(env, conn, iid), tracker.claim_session_chat, [1]
    monkeypatch.setattr(tracker, "claim_session_chat", lambda *a, **kw: _locked() if left and left.pop() else real(*a, **kw))
    assert env.tick() == 0 and _row(conn, cid)["state"] == "hold"
    env.tick(now=DUE + 1)
    env.tick(now=DUE + 2)
    assert len(env.posts) == 1 and _row(conn, cid)["state"] == "sent" and alerts == []


# ── 차례(리뷰 1회차 I2·M2·M3) ────────────────────────────────────────────────

def _waking(monkeypatch, conn, iid):
    entry = {"job": {}, "held": [], "alert": set()}
    monkeypatch.setitem(sessionwake._jobs, sd.SID, entry)
    return entry


def test_after_does_not_overtake_a_hold_on_the_wake_line(conn, env, iid, monkeypatch):
    """깨우는 중인데 등록부는 벌써 일하는 중 — 뒤에 온 「끝난 뒤」가 깨우기 줄에 먼저 서면 안 된다."""
    env.up, entry = {sd.SID: "busy"}, _waking(monkeypatch, conn, iid)
    a = _held(env, conn, iid, "먼저")
    code, obj = env.send(conn, iid, "끝난 뒤", when="after", hold=0)
    assert (code, obj["state"]) == (200, "held") and [c for c, _b in entry["held"]] == [a, obj["chat_id"]]


def test_after_that_turns_into_a_direct_send_flushes_first(conn, env, iid):
    """처음엔 일하는 중이라 들고 있을 글이었는데, 다시 재니 턴이 끝나 지금 나간다."""
    a = _held(env, conn, iid, "먼저")
    env.up, seen, real = {sd.SID: "busy"}, [], env.lookup

    def lookup(sid):
        seen.append(sid)
        if len(seen) > 1:
            env.up = {sd.SID: "idle"}
        return real(sid)
    env.lookup = lookup
    assert env.send(conn, iid, "끝난 뒤", when="after", hold=0)[1]["state"] == "sent"
    assert env.said() == ["먼저", "끝난 뒤"] and _row(conn, a)["state"] == "sent"


def _after(env, conn, iid, tmp_path, *texts):
    """`after` 행들 → (행 번호들, 일 페이로드들, `run_after` 에 줄 것). 세션은 그 뒤 쉰다."""
    env.up = {sd.SID: "busy"}
    ids = [env.send(conn, iid, t, when="after", hold=0)[1]["chat_id"] for t in texts]
    env.up = {sd.SID: "idle"}
    sock = tmp_path / "s.sock"
    sock.write_text("")
    return ids, [j["payload"] for j in _jobs(conn, "chat_after")], dict(
        registry=lambda broken=None: [{**sd.reg(), "sock": str(sock)}], post=env.post)


def test_newer_after_waits_for_an_older_one(conn, env, iid, tmp_path):
    ids, (p1, p2), kw = _after(env, conn, iid, tmp_path, "첫째", "둘째")
    assert sessionchat.run_after(p2, **kw)[1] == "held" and env.posts == []
    assert sessionchat.run_after(p1, **kw)[1] == "done" and env.said() == ["첫째"]
    sessionchat._AFTER_LAST.clear()
    assert sessionchat.run_after(p2, **kw)[1] == "done" and env.said() == ["첫째", "둘째"]


def test_older_after_without_a_job_does_not_block(conn, env, iid, tmp_path):
    """넘길 일이 없는 앞 글은 영영 안 간다 — 뒷글까지 묶지 않는다."""
    _ids, (p1, p2), kw = _after(env, conn, iid, tmp_path, "첫째", "둘째")
    conn.execute("UPDATE work SET state='cancelled' WHERE kind='chat_after' AND json_extract(payload,'$.chat_id')=?", (p1["chat_id"],))
    conn.commit()
    assert sessionchat.run_after(p2, **kw)[1] == "done" and env.said() == ["둘째"]


def test_two_threads_do_not_put_two_afters_in_one_turn(conn, env, iid, tmp_path):
    """타이머 쪽과 15초 고리가 같은 세션의 글을 함께 넘긴다 — 앞 글을 넣는 사이에 뒷글이 지나가지 않는다."""
    _ids, (p1, p2), kw = _after(env, conn, iid, tmp_path, "첫째", "둘째")
    inside, go = threading.Event(), threading.Event()

    def slow(sock, body):
        inside.set()
        go.wait(10)
        env.post(sock, body)
    a = threading.Thread(target=lambda: sessionchat.run_after(p1, **{**kw, "post": slow}))
    a.start()
    assert inside.wait(10)
    got = sessionchat.run_after(p2, **kw)
    go.set()
    a.join()
    assert got[1] == "held" and env.said() == ["첫째"]
    assert sessionchat.run_after(p2, **kw)[1] == "held"               # 방금 넣은 글의 턴이다
    sessionchat._AFTER_LAST.clear()
    assert sessionchat.run_after(p2, **kw)[1] == "done" and env.said() == ["첫째", "둘째"]


def test_after_waits_while_an_earlier_hold_is_stuck(conn, env, iid, console, tmp_path, monkeypatch):
    """앞 글을 아직 못 넘겼으면(넘긴 수 0) 뒷글도 안 간다."""
    env.up = {sd.SID: "busy"}
    a = _held(env, conn, iid, "먼저")
    _ids, (p,), kw = _after(env, conn, iid, tmp_path, "끝난 뒤")
    real = chatsched.deliver
    monkeypatch.setattr(chatsched, "deliver", lambda *x, **k: (409, {"error": "아직", "wait": True}))
    assert sessionchat.run_after(p, **kw)[1] == "held" and env.posts == [] and _row(conn, a)["state"] == "hold"
    monkeypatch.setattr(chatsched, "deliver", real)
    assert sessionchat.run_after(p, **kw)[1] == "held" and env.said() == ["먼저"]
    assert sessionchat.run_after(p, **kw)[1] == "done" and env.said() == ["먼저", "끝난 뒤"]


# ── 한 대화가 다른 대화를 세우지 않는다(리뷰 1회차 I3) ────────────────────────

class _Busy:
    """다른 스레드가 그 이슈의 자리를 잡고 있는 동안."""

    def __init__(self, iid):
        self.iid, self.up, self.go = iid, threading.Event(), threading.Event()

    def __enter__(self):
        def hold():
            with chathold.lock(self.iid):
                self.up.set()
                self.go.wait(10)
        self.th = threading.Thread(target=hold)
        self.th.start()
        assert self.up.wait(10)

    def __exit__(self, *a):
        self.go.set()
        self.th.join()


def _two(conn, env, iid):
    other = sd.issue_with_session(conn, claude_sid=sd.SID2, bg="66666666")
    env.up[sd.SID2] = "idle"
    return other, _held(env, conn, iid, "막힌 글"), _held(env, conn, other, "다른 대화 글", sid=sd.SID2)


def test_busy_conversation_does_not_stall_the_others(conn, env, iid):
    _other, a, b = _two(conn, env, iid)
    chathold._alarm = None
    with _Busy(iid):
        assert env.tick() == 1 and env.said() == ["다른 대화 글"] and chathold._alarm == DUE + 1       # 돌지 않고 1초 뒤 본다
        assert chathold.run_hold({"iid": iid, "chat_id": a}, deps=env.deps(), now=DUE)[1:] == ("held", {"retry_sec": 1})
        assert (_row(conn, a)["state"], _row(conn, b)["state"]) == ("hold", "sent")
    assert env.tick(now=DUE + 1) == 1 and env.said() == ["다른 대화 글", "막힌 글"]


def test_sched_job_does_not_wait_for_a_busy_conversation(conn, env, iid):
    """예약 일도 같은 대기 일 고리다 — 자리가 잡혀 있으면 앞 글을 앞지르지도 기다리지도 않는다."""
    chatsched.keep(conn, iid, {"when": ["sched"], "text": ["예약 글"], "due": ["2026-09-25T20:36"]}, [], agents=sd.live(), agents_err="",
                   now=sd.NOW)
    p, kw = _jobs(conn, "chat_sched")[0]["payload"], dict(deps=env.deps(), limit=lambda *a: False, now=sd.NOW + 360)
    _held(env, conn, iid, "먼저", now=sd.NOW + 358)
    with _Busy(iid):
        assert chatsched.run_sched(p, **kw)[1:2] == ("held",) and env.posts == []
    assert chatsched.run_sched(p, **kw)[1] == "done" and env.said() == ["먼저", "예약 글"]


def test_timer_gives_each_issue_its_own_thread(conn, env, iid, monkeypatch):
    """타이머 스레드는 넘기지 않는다. 이슈마다 한 스레드이고, 도는 동안은 또 띄우지 않는다."""
    _other, a, b = _two(conn, env, iid)
    monkeypatch.setattr(chathold.time, "time", lambda: DUE)
    fns = []
    assert env.tick(spawn=fns.append) == 0 and len(fns) == 2 and env.posts == []
    chathold._alarm = None
    assert env.tick(now=DUE + 1, spawn=fns.append) == 0 and len(fns) == 2 and chathold._alarm is None
    late = _held(env, conn, iid, "그사이 온 글")
    chathold._alarm = None
    fns[1]()
    assert env.said() == ["다른 대화 글"] and chathold._alarm is None
    fns[0]()
    tracker.clear_src()
    assert env.said() == ["다른 대화 글", "막힌 글"] and chathold._alarm == DUE + 1 and _row(conn, late)["state"] == "hold"
    assert env.tick(spawn=fns.append) == 0 and len(fns) == 3


def test_timer_thread_that_cannot_start_is_seen_again(conn, env, iid):
    cid = _held(env, conn, iid)
    chathold._alarm = None

    def no(fn):
        raise RuntimeError("can't start new thread")
    assert env.tick(spawn=no) == 0 and chathold._alarm == DUE + 1 and _row(conn, cid)["state"] == "hold"
    assert env.tick(now=DUE + 1) == 1


def test_loop_hands_out_through_spawn(conn, env, iid, _no_chat_hold_thread, monkeypatch):
    """`_loop` 이 부르는 넘기기도 conftest 가 막는 자리를 지난다."""
    _held(env, conn, iid, now=time.time() - 10)
    got = _no_chat_hold_thread
    got.clear()

    class Done(BaseException):
        pass
    monkeypatch.setattr(chathold, "_nap", lambda now, n=[0, 1]: n.pop(0) if len(n) > 1 else (_ for _ in ()).throw(Done()))
    with pytest.raises(Done):
        chathold._loop()
    tracker.clear_src()
    assert len(got) == 1 and env.posts == []


def test_busy_wake_slot_does_not_ask_the_session_list(conn, env, iid):
    """깨우기 자리가 잡힌 1분 동안 1초마다 `agents --all` 을 묻지 않는다."""
    env.up, asked = {}, []
    cid = _held(env, conn, iid)
    assert sessionchat._claim_wake(sd.SID)
    d = env.deps()._replace(agents_all=lambda: asked.append(1) or env.agents_all())
    assert chathold.tick(deps=d, now=DUE) == 0 and asked == [] and _row(conn, cid)["state"] == "hold"
    sessionchat._release_wake(sd.SID, False)
    assert chathold.tick(deps=d, now=DUE + 1) == 1 and asked == [1]


def test_grace_after_a_wake_does_not_hold_back_a_live_session(conn, env, iid):
    """방금 깨운 세션(유예 1분)이 살아 있으면 소켓으로 바로 간다."""
    _held(env, conn, iid)
    sessionchat._claim_wake(sd.SID)
    sessionchat._release_wake(sd.SID, True)
    try:
        assert env.tick() == 1 and len(env.posts) == 1
    finally:
        sessionchat.end_grace(sd.SID)


# ── 결정 답(리뷰 1회차 I4) ────────────────────────────────────────────────────

@pytest.fixture
def live(env, monkeypatch):
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i, only=None: {"bg": sd.BG, "sid": sd.SID, "sock": "/s/live", "status": "idle"})
    monkeypatch.setattr(batch, "_post_live", lambda lv, text: env.posts.append((lv["sock"], text)) or False)


def _answer(conn, iid, how):
    if how == "push":
        return batch._push_answer_to_live(conn, iid, lambda line: line, tail="끝")[0]
    return batch._decision_resume_no_opts(conn, iid, "제목", lambda line: line)[0]


@pytest.mark.parametrize("how", ["push", "no-opts"])
def test_decision_answer_flushes_hold_first(conn, env, iid, console, live, alerts, how):
    _held(env, conn, iid, "먼저")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.WAIT_DECISION_TAG, iid))
    conn.commit()
    assert _answer(conn, iid, how) == "delivered"
    assert len(env.posts) == 2 and env.said()[0] == "먼저" and env.posts[1][0] == "/s/live"


def test_decision_answer_goes_even_if_the_flush_blows_up(conn, env, iid, console, live, monkeypatch):
    _held(env, conn, iid, "먼저")
    monkeypatch.setattr(chathold, "flush", _locked)
    assert _answer(conn, iid, "push") == "delivered" and len(env.posts) == 1


def test_decision_answer_outside_the_console_leaves_the_hold(conn, env, iid, live):
    """CLI·타이머 프로세스에서는 넘기지 않는다 — 깨우기 스레드가 그 프로세스와 함께 죽고, 넘기는 자리(`lock`)도 콘솔과 따로다."""
    cid = _held(env, conn, iid, "먼저")
    assert chathold.DEPS is None and _answer(conn, iid, "push") == "delivered"
    assert _row(conn, cid)["state"] == "hold" and len(env.posts) == 1


# ── Minor(리뷰 1회차) ─────────────────────────────────────────────────────────

def test_relay_move_waits_for_a_delivery_in_flight(conn, env, iid):
    """소켓에 넣는 도중인 글은 다 들어간 뒤에 옮길 글을 고른다(M1)."""
    _held(env, conn, iid)
    done = []

    def move():
        c = tracker.connect()
        try:
            done.append(forcerelay._move_old(c, iid, sd.SID, _relay_deps(env)))
        finally:
            c.close()
    th = threading.Thread(target=move)
    with _Busy(iid):
        th.start()
        th.join(0.3)
        assert th.is_alive() and done == []
    th.join()
    assert [m[1] for m in done[0]] == ["hold"]


def test_wall_clock_going_back_does_not_stretch_the_wait(conn, env, iid, monkeypatch):
    """5초를 기다리는 사이 벽시계가 한 시간 뒤로 갔다 — 그래도 5초 뒤에 간다(M4)."""
    t = [100.0]
    monkeypatch.setattr(chathold, "_mono", lambda: t[0], raising=False)
    a = _held(env, conn, iid, "첫째")
    chathold._alarm = None
    back = sd.NOW - 3600
    t[0] += 2
    assert env.tick(now=back + 2) == 0 and _row(conn, a)["state"] == "hold" and chathold._alarm == back + 5
    t[0] += 3
    assert env.tick(now=back + 5) == 1 and len(env.posts) == 1


def test_wall_clock_back_while_the_console_was_down(conn, env, iid, monkeypatch):
    """다시 뜬 콘솔은 언제부터 들었는지 모른다 — 그 행이 들고 있기로 한 만큼만 기다린다(M4)."""
    t = [100.0]
    monkeypatch.setattr(chathold, "_mono", lambda: t[0], raising=False)
    a = _held(env, conn, iid)
    conn.execute("UPDATE issue_session_chat SET created='2026-09-25T20:30:05' WHERE id=?", (a,))
    conn.commit()
    monkeypatch.setattr(chathold, "_until", {}, raising=False)
    back = sd.NOW - 3600
    assert env.tick(now=back) == 0
    t[0] += 6
    assert env.tick(now=back + 6) == 1


def test_loop_ticks_after_a_full_sleep_even_if_the_clock_went_back(monkeypatch):
    class Done(BaseException):
        pass

    def tick(**_kw):
        raise Done
    monkeypatch.setattr(chathold, "tick", tick)
    monkeypatch.setattr(chathold, "NAP_SEC", 0.01)
    naps, real = [], chathold._nap
    monkeypatch.setattr(chathold, "_nap", lambda now: naps.append(1) or (real(now) if len(naps) < 5 else (_ for _ in ()).throw(AssertionError("계속 잔다"))))
    chathold.arm(time.time() + 3600)
    with pytest.raises(Done):
        chathold._loop()
    tracker.clear_src()


def test_handover_log_keeps_the_sender(conn, env, iid, monkeypatch):
    """여럿이 쓰는 콘솔 — 타이머가 넘겨도, 다른 사람의 보내기가 먼저 넘겨도 기록의 사람은 보낸 사람이다(M5)."""
    def users():
        return [r[0] for r in conn.execute("SELECT src_user FROM issue_log WHERE issue_id=? AND text LIKE '[대화]%' ORDER BY id", (iid,))]
    with tracker.src_user_scope(7):
        _held(env, conn, iid, "하나")
    env.tick()
    assert users() == [7]
    with tracker.src_user_scope(7):
        _held(env, conn, iid, "둘")
    with tracker.src_user_scope(9):
        env.send(conn, iid, "셋", hold=0)
        assert tracker.src_user_now() == 9
    assert users() == [7, 7, 9] and tracker.src_user_now() is None


def test_resend_waits_only_for_its_own_issue(conn, env, iid):
    """한 이슈의 다시 보내기가 앞 글을 기다려도 다른 이슈의 다시 보내기는 간다(M6)."""
    other = sd.issue_with_session(conn, claude_sid=sd.SID2, bg="66666666")
    env.up[sd.SID2] = "idle"
    env.post = lambda sock, body, **kw: env.posts.append((sock, body))
    for i, sid in ((iid, sd.SID), (other, sd.SID2)):
        tracker.add_session_chat(conn, i, sid, f"c0000{i:03d}", "socket", f"못 간 글 {i}", [], state="failed", reason="연결 실패")

    def resend(i, sid):
        c = tracker.connect()
        try:
            got[i] = sessionacts.act(c, i, "resend", {"sid": [sid], "mid": [f"c0000{i:03d}"]}, agents=sd.live(), agents_err="",
                                     agents_all=env.agents_all, registry=[sd.reg(sid=sid)], resume=env.resume, lookup=env.lookup,
                                     post=env.post, now=sd.NOW)
        finally:
            c.close()
    got, ths = {}, {i: threading.Thread(target=resend, args=(i, s)) for i, s in ((iid, sd.SID), (other, sd.SID2))}
    with _Busy(iid):
        ths[iid].start()
        ths[iid].join(0.3)
        ths[other].start()
        ths[other].join(5)
        free = not ths[other].is_alive()
        assert ths[iid].is_alive()
    [t.join() for t in ths.values()]
    assert free and set(got) == {iid, other}


@pytest.mark.parametrize("where", ["_enqueue", "arm"])
def test_keep_that_fails_after_the_row_leaks_no_pin(conn, env, iid, monkeypatch, where):
    """못박은 글의 행을 쓴 뒤에 무엇이 터져도 못박음이 안 남고 행이 `hold` 로 묶이지 않는다 — 부른 쪽은 못 세운 것으로 치니 거둔다
    (이슈 #20705)."""
    real, boom = getattr(chathold, where), []

    def fail(*args):
        if not boom:
            boom.append(1)
            raise RuntimeError("터짐")
        return real(*args)
    monkeypatch.setattr(chathold, where, fail)
    with pytest.raises(RuntimeError):
        chathold.keep(conn, iid, sd.SID, "글", [], sec=5, now=sd.NOW, pin=True)
    (cid,) = [r["id"] for r in conn.execute("SELECT id FROM issue_session_chat WHERE issue_id=?", (iid,))]
    chathold.flush(conn, iid, deps=env.deps, now=sd.NOW + 10)
    assert _row(conn, cid)["state"] == "withdrawn" and chathold._pinned == {} and env.posts == []


@pytest.mark.parametrize("stopped", [True, False])
def test_kill_from_the_issue_page_withdraws_the_hold(conn, env, iid, monkeypatch, stopped):
    import issues
    cid = _held(env, conn, iid)
    bg = tracker.sessions_for(conn, iid)[0]["bg_id"]
    after = tracker.add_session_chat(conn, iid, sd.SID, "c0000000f", "socket", "끝난 뒤", [], state="after")
    monkeypatch.setattr(sessguard, "terminal_bg", lambda b: False)
    monkeypatch.setattr(issues.dispatch, "stop_session", lambda b: (stopped, "stopped"))
    code, _body, loc = issues.handle_session_kill(iid, {"bg_id": [bg], "token": ["t"]})
    assert code == 200 and (loc == f"/issues/{iid}") is stopped
    want = ("withdrawn", "withdrawn") if stopped else ("hold", "after")          # 못 껐으면 글은 그대로 나간다
    assert (_row(conn, cid)["state"], _row(conn, after)["state"]) == want
    if stopped:
        env.up = {}
        assert env.tick() == 0 and env.resumes == [] and env.spawned == []


@pytest.mark.parametrize("stopped", [True, False])
def test_kill_from_the_new_number_withdraws_the_old_number_hold(conn, env, iid, monkeypatch, stopped):
    """팀으로 올려 번호가 바뀐 뒤 새 번호에서 끈다 — 옛 번호에 남은 들고 있는 글이 방금 끈 세션을 깨우지 않는다(이슈 #20705)."""
    import issues
    import migrate
    import teampromote
    cid = _held(env, conn, iid)
    after = tracker.add_session_chat(conn, iid, sd.SID, "c0000000f", "socket", "끝난 뒤", [], state="after")
    other = tracker.create(conn, "남의 이슈", size="S")
    theirs = tracker.add_session_chat(conn, other, sd.SID, "c0000000e", "socket", "남의 글", [], state="after")
    bg = tracker.sessions_for(conn, iid)[0]["bg_id"]
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, iid, new)
    migrate.seal_one(conn, iid, new, f"/issues/{new}")
    held_by_others = []

    def stop(_bg):
        got = []
        t = threading.Thread(target=lambda: got.append(chathold.lock(iid).acquire(blocking=False)))
        t.start()
        t.join()
        held_by_others.append(got[0])                      # 옛 번호의 타이머는 끄는 동안 못 넘긴다
        return stopped, "stopped"

    monkeypatch.setattr(sessguard, "terminal_bg", lambda b: False)
    monkeypatch.setattr(issues.dispatch, "stop_session", stop)
    code, _body, loc = issues.handle_session_kill(new, {"bg_id": [bg], "token": ["t"]})
    assert code == 200 and (loc == f"/issues/{new}") is stopped and held_by_others == [False]
    want = ("withdrawn", "withdrawn") if stopped else ("hold", "after")
    assert (_row(conn, cid)["state"], _row(conn, after)["state"]) == want
    assert _row(conn, theirs)["state"] == "after"


def test_kill_from_the_panel_on_the_new_number_withdraws_and_locks(conn, env, iid, monkeypatch):
    import migrate
    import teampromote
    cid = _held(env, conn, iid)
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, iid, new)
    migrate.seal_one(conn, iid, new, f"/issues/{new}")
    held_by_others = []

    def stop(_bg):
        got = []
        t = threading.Thread(target=lambda: got.append(chathold.lock(iid).acquire(blocking=False)))
        t.start()
        t.join()
        held_by_others.append(got[0])
        return True, "stopped"

    monkeypatch.setattr(sessguard, "terminal_bg", lambda b: False)
    code, obj = sessionacts.act(conn, new, "kill", {"sid": [sd.SID]}, agents=sd.live(), agents_err="", agents_all=env.agents_all,
                                registry=env.deps().registry, resume=env.resume, lookup=env.lookup, post=env.post,
                                stop_session=stop, now=sd.NOW)
    assert code == 200 and obj.get("ok") and held_by_others == [False], obj
    assert _row(conn, cid)["state"] == "withdrawn"
