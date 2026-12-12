"""새 세션으로 넘어가기(이슈 #20300) — 보내기·예약·발사 길이 넘기는 중 표식과 받아 둔 글을 안다(작업 4).

설계 7절의 틈 시험: 넘기는 중에 보낸 글은 옛 세션을 깨우지 않고 받아 두고, 자동 발사는 둘째 세션을 띄우지 않으며, 예약 발송은
실패로 세지 않고 기다린다. 받아 둔 글은 넘기는 길이 여럿이어도(넘기기 일·발사 길·5분 점검·재기동 복구) 한 번만 간다."""
import pytest

import chatsched
import forcerelay
import issues
import sessguard
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
REAL_SPAWN_DELIVER = forcerelay._spawn_deliver      # 루트 conftest 가 시험마다 덮기 전의 원본(수집 때 잡는다)
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")
    return iid


def _mark(conn, iid, state="asked", **d):
    rid = tracker.relay_begin(conn, iid, {"old_bg": "aaaaaaaa", "old_sid": SID_A,
                                          "olds": [["aaaaaaaa", SID_A]], **d})
    if state != "asked":
        tracker.relay_set(conn, rid, state)
    return rid


def _chat(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


class Rec:
    def __init__(self):
        self.posts, self.resumes, self.spawned = [], [], []

    def post(self, sock, body, **kw):
        self.posts.append((sock, body))

    def resume(self, sid, prompt, cwd):
        self.resumes.append(sid)
        return True, "woke"


def _send(conn, iid, rec, *, lookup, text="틈 글", when="now", **kw):
    fields = {"sid": [SID_A], "text": [text], "when": [when]}
    return sessionchat.send(conn, iid, fields, [], agents={}, agents_err="",
                            agents_all=lambda: ([{"id": "aaaaaaaa", "sid": SID_A, "pid": "", "cwd": "/tmp"}], ""),
                            resume=rec.resume, lookup=lookup, post=rec.post, sock_exists=lambda p: True,
                            now=sd.NOW, spawn=rec.spawned.append, **kw)


# ── 보내기 ────────────────────────────────────────────────────────────────

def test_gap_message_does_not_wake_old_session(conn, monkeypatch):
    """설계 7절 — 옛 세션이 꺼진 틈에 보낸 글은 깨우지 않고 받아 둔다."""
    iid = _issue(conn)
    _mark(conn, iid, "launching")
    monkeypatch.setattr(sessionchat, "_resolve", lambda *a: pytest.fail("깨우러 갔다"))
    monkeypatch.setattr(sessionwake, "start", lambda *a, **kw: pytest.fail("깨우기 일을 띄웠다"))
    rec = Rec()
    code, obj = _send(conn, iid, rec, lookup=lambda sid: None)
    assert code == 200 and (obj["ok"], obj["state"], obj["parked"]) == (True, "held", 1)
    assert rec.posts == [] and rec.resumes == [] and rec.spawned == []
    (row,) = tracker.parked_chats(conn, iid)
    assert (row["id"], row["mid"], row["reason"], row["text"]) == (obj["chat_id"], obj["mid"], "gap", "틈 글")


@pytest.mark.parametrize("when", ["now", "after", "stop"])
def test_gap_message_while_old_still_alive_is_parked(conn, when):
    iid = _issue(conn)
    _mark(conn, iid, "stopping")
    rec = Rec()
    live = {"pid": 1, "sock": "/s/a", "status": "busy", "cwd": "/tmp", "name": "t"}
    code, obj = _send(conn, iid, rec, lookup=lambda sid: live, when=when,
                      stop=lambda *a, **kw: pytest.fail("멈춤을 걸었다"))
    assert code == 200 and obj["state"] == "held" and obj["parked"] == 1
    assert rec.posts == [] and len(tracker.parked_chats(conn, iid)) == 1


def test_mark_send_without_wake_async_is_refused_not_parked(conn):
    """마킹(`wake_async=False`)은 받아 두기가 없는 약속이다 — 거절만 하고 행이 없다."""
    iid = _issue(conn)
    _mark(conn, iid)
    rec = Rec()
    code, obj = _send(conn, iid, rec, lookup=lambda sid: None, wake_async=False)
    assert (code, obj["error"]) == (409, forcerelay.MARK_WAIT)
    assert tracker.parked_chats(conn, iid) == [] and rec.posts == []


def test_send_after_mark_is_lowered_goes_normally(conn):
    iid = _issue(conn)
    rid = _mark(conn, iid)
    tracker.relay_set(conn, rid, "done")
    rec = Rec()
    live = {"pid": 1, "sock": "/s/a", "status": "idle", "cwd": "/tmp", "name": "t"}
    code, obj = _send(conn, iid, rec, lookup=lambda sid: live)
    assert code == 200 and obj["state"] == "sent" and len(rec.posts) == 1


def test_park_send_hands_over_when_relay_ended_meanwhile(conn, tmp_path, monkeypatch):
    """받아 두는 사이에 넘기기가 끝났으면(끝난 뒤 훑기를 지났을 수 있다) 지금 산 세션에 넘긴다."""
    iid = _issue(conn)
    sock = tmp_path / "s.sock"
    sock.write_text("")
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda *a, **kw: [{**sd.reg(sid=SID_A, bg="aaaaaaaa"), "sock": str(sock), "cwd": ""}])
    posts = []
    monkeypatch.setattr(forcerelay.dispatch, "post_chat", lambda s, b: posts.append(s))
    code, obj = forcerelay.park_send(conn, iid, sessionchat.new_mid(), "늦은 글", [], [], None, sd.NOW)
    assert code == 200 and posts == [str(sock)]
    assert _chat(conn, obj["chat_id"])["state"] == "sent" and _chat(conn, obj["chat_id"])["sid"] == SID_A


# ── 자동 발사·예약 ────────────────────────────────────────────────────────

def test_auto_launch_in_gap_is_refused(conn, _isolate_dispatch_run_claude):
    """설계 7절 — 틈에 자동 발사(결정 답 재개 등)는 둘째 세션을 띄우지 않는다."""
    iid = tracker.create(conn, "판", size="S")
    _mark(conn, iid, "launching")
    ok, why = sessguard.clear_for_launch(conn, iid)
    assert (ok, why) == (False, sessguard.RELAY_MARK_WHY)
    out = issues._auto_launch(conn, iid, {}, by="answer")
    assert out.startswith("launch-blocked") and sessguard.RELAY_MARK_WHY in out
    assert _isolate_dispatch_run_claude == []


def test_scheduled_send_waits_during_mark(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    code, obj = chatsched.keep(conn, iid, {"when": ["sched"], "text": ["예약 글"], "due": ["2026-09-25T21:30"]}, [],
                               agents=sd.live(), agents_err="", now=sd.NOW)
    assert code == 200, obj
    row = tracker.session_chat_row(conn, iid, obj["chat_id"])
    tracker.relay_begin(conn, iid, {"old_bg": sd.BG, "old_sid": sd.SID})
    posts = []
    d = chatsched.Deps(agents=sd.live(), agents_err="", agents_all=lambda: ([], ""), registry=[sd.reg()],
                       resume=lambda *a: pytest.fail("깨웠다"), lookup=lambda sid: {"sock": "/s", "status": "idle"},
                       post=lambda s, b: posts.append(s), sock_exists=lambda p: True, guard=None, on_woke=None,
                       spawn=lambda fn: pytest.fail("깨우기 일"))
    code, obj = chatsched.deliver(conn, iid, row, sd.SID, d, now=sd.NOW + 3605, via=chatsched.VIA)
    assert (code, obj) == (409, {"error": forcerelay.MARK_WAIT, "wait": True})
    assert posts == [] and tracker.session_chat_row(conn, iid, row["id"])["state"] == "sched"


# ── 발사 길이 받아 둔 글을 맡는다 ────────────────────────────────────────

def test_relaunch_picks_up_parked(conn, _no_force_relay_deliver):
    iid = _issue(conn)
    tracker.park_chat(conn, iid, sessionchat.new_mid(), "첫 글", [], kind="first")
    tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    row = tracker.get(conn, iid)
    res = issues._launch_core(conn, iid, row, issues.manual_launch_opts(conn, iid, row), "p")
    assert res.kind == "ok" and _no_force_relay_deliver == [(iid, res.bg)]
    _mark(conn, iid, "launching")                  # 넘기기 일이 띄운 것이면 그 일이 직접 넘긴다
    res2 = issues._launch_core(conn, iid, row, issues.manual_launch_opts(conn, iid, row), "p")
    assert res2.kind == "ok" and _no_force_relay_deliver == [(iid, res.bg)]


def test_auto_launch_adopts_parked(conn, _no_force_relay_deliver):
    iid = tracker.create(conn, "판", size="S")
    tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    out = issues._auto_launch(conn, iid, {}, by="answer")
    assert out.startswith("launched") and _no_force_relay_deliver == [(iid, "deadbeef")]


def test_launch_without_parked_spawns_nothing(conn, _no_force_relay_deliver):
    iid = _issue(conn)
    row = tracker.get(conn, iid)
    assert issues._launch_core(conn, iid, row, issues.manual_launch_opts(conn, iid, row), "p").kind == "ok"
    assert _no_force_relay_deliver == []


class Up:
    """등록부·소켓·보내기 대역 — `forcerelay.Deps` 로 낸다."""

    def __init__(self):
        self.rows, self.socks, self.posts, self.t = [], set(), [], 0.0

    def add(self, sid, sock):
        self.rows.append({"sid": sid, "bg": sid[:8], "pid": 9, "proc_start": "1", "status": "idle", "sock": sock,
                          "cwd": ""})
        self.socks.add(sock)

    def deps(self, **over):
        kw = dict(registry=lambda: [dict(r) for r in self.rows], post=lambda s, b: self.posts.append((s, b)),
                  sock_exists=lambda p: p in self.socks, sleep=self._sleep, clock=lambda: self.t,
                  lookup=lambda sid: next(({"sock": r["sock"]} for r in self.rows if r["sid"] == sid), None))
        kw.update(over)
        return forcerelay.Deps(**kw)

    def _sleep(self, s):
        self.t += s


def test_deliver_when_up_waits_for_the_socket(conn):
    iid = _issue(conn)
    tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
    c1 = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    c0 = tracker.park_chat(conn, iid, sessionchat.new_mid(), "첫 글", [], kind="first")
    up = Up()
    up.add(SID_B, "/s/b")
    assert forcerelay.deliver_when_up(conn, iid, "bbbbbbbb", deps=up.deps()) == 2
    assert ["첫 글" in b for _s, b in up.posts] == [True, False]          # 첫 글이 맨 앞
    assert [(_chat(conn, c)["state"], _chat(conn, c)["sid"]) for c in (c0, c1)] == [("sent", SID_B)] * 2


def test_deliver_when_up_never_up_leaves_parked(conn):
    iid = _issue(conn)
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    up = Up()
    assert forcerelay.deliver_when_up(conn, iid, "bbbbbbbb", deps=up.deps()) == 0
    assert up.t >= forcerelay.REGISTER_WAIT_S and _chat(conn, c)["state"] == "held"


# ── 한 행은 한 번만 ──────────────────────────────────────────────────────

def test_successive_hand_overs_send_once(conn):
    iid = _issue(conn)
    tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
    for t in ("하나", "둘"):
        tracker.park_chat(conn, iid, sessionchat.new_mid(), t, [], kind="gap")
    up = Up()
    up.add(SID_B, "/s/b")
    assert forcerelay.deliver(conn, iid, sid=SID_B, sock="/s/b", post=up.deps().post, n_new=2) == 2
    assert forcerelay.deliver_when_up(conn, iid, "bbbbbbbb", deps=up.deps()) == 0
    assert forcerelay.deliver_orphans(conn, deps=up.deps()) == 0
    assert len(up.posts) == 2


def test_overlapping_hand_overs_send_once(conn):
    """한 넘기기가 보내는 사이에 다른 길(다른 연결)이 같은 행들을 넘기려 해도 행마다 한 번만 간다 — 먼저 집고 보낸다."""
    iid = _issue(conn)
    tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
    for t in ("하나", "둘", "셋"):
        tracker.park_chat(conn, iid, sessionchat.new_mid(), t, [], kind="gap")
    posts, inner = [], []
    other = tracker.connect()

    def post(sock, body):
        posts.append(body)
        if not inner:                     # 첫 보내기 도중 — 다른 길이 끼어든다(한 번만)
            inner.append(None)
            inner[0] = forcerelay.deliver(other, iid, sid=SID_B, sock=sock, post=post, n_new=2)
    try:
        n = forcerelay.deliver(conn, iid, sid=SID_B, sock="/s/b", post=post, n_new=2)
    finally:
        other.close()
    assert len(posts) == 3 and len(set(posts)) == 3 and (n, inner[0]) == (1, 2)


def test_post_failure_after_claim_marks_failed(conn):
    iid = _issue(conn)
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")

    def boom(sock, body):
        raise OSError("끊김")
    assert forcerelay.deliver(conn, iid, sid=SID_B, sock="/s/b", post=boom, n_new=2) == 0
    r = _chat(conn, c)
    assert (r["state"], r["sid"]) == ("failed", SID_B) and r["reason"].startswith(sessionchat.SOCKET_FAIL)


# ── 5분 점검·재기동 복구 ─────────────────────────────────────────────────

def test_recover_fails_active_and_delivers(conn):
    """옛 세션은 이미 꺼졌고 새 세션이 산 채 콘솔이 다시 떴다 — 행은 띄우기 실패, 받아 둔 글은 산 세션으로."""
    iid = _issue(conn)
    tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
    rid = _mark(conn, iid, "stopping", brief="인계문 글", brief_len=5)
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    up = Up()
    up.add(SID_B, "/s/b")
    assert forcerelay.recover(conn, deps=up.deps()) == 2
    r = tracker.relay_by_id(conn, rid)
    assert r["state"] == "failed" and r["d"]["why"] == "콘솔이 다시 떴다" and r["d"]["fail"] == "launch"
    assert (_chat(conn, c)["state"], _chat(conn, c)["sid"]) == ("sent", SID_B)
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert f"{forcerelay.FAIL_TAG} 띄우기 — 콘솔이 다시 떴다" in logs
    assert issues._current_handoff(iid)["body"] == "인계문 글"     # 끄기 뒤에 멈췄다 — 다음 세션이 인계문을 받는다


@pytest.mark.parametrize("state,fail", [("asked", "begin"), ("stopping", "stop"), ("killing", "stop")])
def test_recover_before_stop_with_old_alive_restores(conn, state, fail):
    """끄기 앞이나 끄는 중에 콘솔이 다시 떴는데 옛 세션이 살았다 — 끄기 실패와 같이 첫 글은 keep, 틈 글은 옛 세션으로."""
    iid = _issue(conn)
    first = tracker.park_chat(conn, iid, sessionchat.new_mid(), "첫 글", [], kind="first")
    gap = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    rid = _mark(conn, iid, state, first=first)
    up = Up()
    up.add(SID_A, "/s/a")
    forcerelay.recover(conn, deps=up.deps())
    r = tracker.relay_by_id(conn, rid)
    assert (r["state"], r["d"]["fail"], r["d"]["why"]) == ("failed", fail, "콘솔이 다시 떴다")
    assert r["d"]["keep"] == {"text": "첫 글", "files": []}
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat WHERE id=?", (first,)).fetchone()[0] == 0
    assert (_chat(conn, gap)["state"], _chat(conn, gap)["sid"]) == ("sent", SID_A)


def test_recover_launching_keeps_parked_for_the_next_session(conn):
    iid = _issue(conn)
    rid = _mark(conn, iid, "launching")
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    assert forcerelay.recover(conn, deps=Up().deps()) == 1
    assert tracker.relay_by_id(conn, rid)["d"]["fail"] == "launch" and _chat(conn, c)["state"] == "held"


def test_deliver_orphans_skips_active_relay(conn):
    iid = _issue(conn)
    tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
    _mark(conn, iid, "launching")
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    other = _issue(conn)
    c2 = tracker.park_chat(conn, other, sessionchat.new_mid(), "남의 틈 글", [], kind="gap")
    up = Up()
    up.add(SID_B, "/s/b")
    up.add(SID_A, "/s/a")
    assert forcerelay.deliver_orphans(conn, deps=up.deps()) == 1
    assert _chat(conn, c)["state"] == "held" and _chat(conn, c2)["state"] == "sent"


# ── 고정 ──────────────────────────────────────────────────────────────────

def test_kill_does_not_withdraw_parked(conn):
    """끄기(`sessionctl.kill`)는 그 sid 의 글만 거둔다 — 받아 둔 행(sid '')은 닿지 않는다."""
    iid = _issue(conn)
    c = tracker.park_chat(conn, iid, sessionchat.new_mid(), "틈 글", [], kind="gap")
    code, _obj = sessionctl.kill(conn, iid, SID_A, "aaaaaaaa", reg_row={"pid": 1}, rows=[],
                                 held=tracker.session_chats(conn, iid, SID_A), stop_session=lambda bg: (True, ""))
    assert code == 200 and _chat(conn, c)["state"] == "held"


# ── 실패 갈래의 keep(작업 3 이월) ────────────────────────────────────────

def _stop_fail_env():
    up = Up()
    up.add(SID_A, "/s/a")
    return up


def test_fail_stop_keeps_file_only_first_message(conn):
    """파일만 보낸 첫 글도 keep 에 첨부 번호가 실려 작성 줄로 돌아온다 — 첨부 행은 지우지 않는다."""
    iid = _issue(conn)
    fid = tracker.add_file(conn, iid, "a.txt", 3)
    first = tracker.park_chat(conn, iid, sessionchat.new_mid(), "", [fid], kind="first")
    rid = _mark(conn, iid, "stopping", first=first)
    forcerelay._fail_stop(conn, iid, rid, tracker.relay_by_id(conn, rid)["d"], "안 꺼졌다", _stop_fail_env().deps())
    keep = tracker.relay_by_id(conn, rid)["d"]["keep"]
    assert keep["text"] == "" and [f["id"] for f in keep["files"]] == [fid]


def test_fail_begin_keeps_saved_files_when_park_row_failed(conn):
    """첨부는 저장했는데 받아 둔 행을 못 썼다(파일만 보낸 글) — keep 이 저장한 첨부를 싣는다."""
    iid = _issue(conn)
    rid = _mark(conn, iid)
    fid = tracker.add_file(conn, iid, "a.txt", 3)
    forcerelay._fail_begin(conn, iid, rid, None, "넘기기 일을 못 띄웠다", text="", fids=[fid])
    keep = tracker.relay_by_id(conn, rid)["d"]["keep"]
    assert keep is not None and keep["text"] == "" and [(f["id"], f["name"]) for f in keep["files"]] == [(fid, "a.txt")]


def test_fail_stop_does_not_drop_first_when_keep_not_stored(conn, monkeypatch):
    iid = _issue(conn)
    first = tracker.park_chat(conn, iid, sessionchat.new_mid(), "첫 글", [], kind="first")
    rid = _mark(conn, iid, "stopping", first=first)
    d = tracker.relay_by_id(conn, rid)["d"]
    real = tracker.relay_set

    def no_write(c, r, state, **upd):
        if "keep" in upd:
            raise tracker.sqlite3.OperationalError("database is locked")
        return real(c, r, state, **upd)
    monkeypatch.setattr(tracker, "relay_set", no_write)
    forcerelay._fail_stop(conn, iid, rid, d, "안 꺼졌다", _stop_fail_env().deps())
    # 글이 사라지지 않았다 — 지우지 않은 첫 글은 틈 글과 함께 아직 산 옛 세션으로 갔다
    assert (_chat(conn, first)["state"], _chat(conn, first)["sid"]) == ("sent", SID_A)


def test_fail_begin_does_not_drop_first_when_keep_not_stored(conn, monkeypatch):
    iid = _issue(conn)
    first = tracker.park_chat(conn, iid, sessionchat.new_mid(), "첫 글", [], kind="first")
    rid = _mark(conn, iid)
    monkeypatch.setattr(tracker, "relay_set", lambda *a, **kw: 0)
    forcerelay._fail_begin(conn, iid, rid, first, "못 띄웠다", text="첫 글")
    assert _chat(conn, first)["state"] == "held"


# ── 리뷰 1회차 ────────────────────────────────────────────────────────────

def _resend(conn, iid, mid, rec):
    import sessionacts
    return sessionacts.act(conn, iid, "resend", {"sid": [SID_A], "mid": [mid]}, agents={}, agents_err="",
                           agents_all=lambda: ([], ""), registry=[], resume=rec.resume, lookup=lambda sid: None,
                           post=rec.post, path_for=lambda sid: "", tail=lambda path: [], now=sd.NOW)


def test_resend_during_mark_parks_once(conn):
    """넘기는 중의 「다시 보내기」 — 받아 둔 행이 옛 행을 `resend_of` 로 가리키고, 한 번 더 누르면 보통 길과 같이 `late: resent`
    (받아 둔 사본은 하나, 새 세션에 한 번만 간다)."""
    iid = _issue(conn)
    old = tracker.add_session_chat(conn, iid, SID_A, "c0000000f", "socket", "잃은 글", [], state="failed",
                                   reason="소켓 실패")
    _mark(conn, iid, "launching")
    rec = Rec()
    code, obj = _resend(conn, iid, "c0000000f", rec)
    assert code == 200 and obj["parked"] == 1 and rec.posts == [] and rec.resumes == []
    (row,) = tracker.parked_chats(conn, iid)
    assert (row["resend_of"], row["text"]) == (old, "잃은 글")
    assert tracker.session_chat_resent(conn, iid, old)
    assert _resend(conn, iid, "c0000000f", rec) == (200, {"late": "resent"})
    assert len(tracker.parked_chats(conn, iid)) == 1


def test_fire_now_during_mark_asks_to_press_again(conn, tmp_path, monkeypatch):
    """사람이 누른 「지금 보내기」(`via=""`)는 그 행이 저절로 가지 않으니 「다시 눌러라」 글이고 `wait` 가 없다."""
    import transcript_data as td
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작"), td.answer("했다")])   # 받는 세션 고르기가 「보관 지남」으로 잠그지 않게
    code, obj = chatsched.keep(conn, iid, {"when": ["kept"], "text": ["둔 글"]}, [], agents=sd.live(), agents_err="",
                               now=sd.NOW)
    assert code == 200, obj
    row = tracker.session_chat_row(conn, iid, obj["chat_id"])
    tracker.relay_begin(conn, iid, {"old_bg": sd.BG, "old_sid": sd.SID})
    d = chatsched.Deps(agents=sd.live(), agents_err="", agents_all=lambda: ([], ""), registry=[sd.reg()],
                       resume=lambda *a: pytest.fail("깨웠다"), lookup=lambda sid: {"sock": "/s", "status": "idle"},
                       post=lambda s, b: pytest.fail("보냈다"), sock_exists=lambda p: True, guard=None, on_woke=None,
                       spawn=lambda fn: pytest.fail("깨우기 일"))
    assert chatsched.fire_now(conn, iid, row, d, now=sd.NOW, limit=lambda *a: False) == (
        409, {"error": forcerelay.MARK_RETRY, "code": "relay"})
    assert tracker.session_chat_row(conn, iid, row["id"])["state"] == "kept"


def test_launch_logs_brief_before_launching(conn, monkeypatch):
    """인계문 `[잔여 본문]` 은 `launching` 앞에 남는다 — 그 사이에 죽으면 재기동 복구가 다시 남긴다. 남기기가 실패하면
    끄기 되돌리기가 아니라 띄우기 실패다."""
    iid = _issue(conn)
    rid = _mark(conn, iid, "killing")
    seen = []
    real = issues._log_continue_body
    monkeypatch.setattr(issues, "_log_continue_body",
                        lambda c, i, b: seen.append(tracker.relay_by_id(c, rid)["state"]) or real(c, i, b))

    def setst(state, **upd):
        tracker.relay_set(conn, rid, state, **upd)

    class Res:
        kind, bg, reason = "ok", "bbbbbbbb", ""
    deps = forcerelay.Deps(launch=lambda *a: Res())
    assert forcerelay._launch(conn, iid, tracker.get(conn, iid), {}, "인계문", deps, setst) == ("bbbbbbbb", "인계문")
    assert seen == ["killing"] and tracker.relay_by_id(conn, rid)["state"] == "launching"

    def boom(c, i, b):
        raise tracker.sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "_log_continue_body", boom)
    rid2 = _mark(conn, _issue(conn), "killing")
    with pytest.raises(forcerelay._Fail) as e:
        forcerelay._launch(conn, iid, tracker.get(conn, iid), {}, "인계문", deps,
                           lambda st, **u: tracker.relay_set(conn, rid2, st, **u))
    assert e.value.stage == "launch" and tracker.relay_by_id(conn, rid2)["state"] == "launching"


def test_adopt_thread_carries_the_requester(monkeypatch):
    """받아 둔 글 넘기기 스레드는 띄운 사람을 기록 줄 출처로 이어 싣는다 — 진짜 스레드는 띄우지 않는다(대역 Thread)."""
    got = []
    monkeypatch.setattr(forcerelay, "_deliver_thread", lambda iid, bg, db, user=None: got.append((iid, bg, user)))

    class T:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(forcerelay.threading, "Thread", T)
    with tracker.src_user_scope(42):
        REAL_SPAWN_DELIVER(7, "bbbbbbbb")
    assert got == [(7, "bbbbbbbb", 42)]
