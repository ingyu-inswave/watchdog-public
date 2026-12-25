"""음성 메시지(이슈 #20346)와 보낸 글의 취소·멈춤·옮기기(이슈 #20705)가 만나는 자리.

지키는 것: 받아쓴 음성은 5초를 더 갖지 않되 먼저 보낸 글보다 먼저 가지 않는다 · 멈춘 턴이 도는 동안 앞 일을 되살리지 않는다 · 간 뒤에는
보통 글이다(취소·멈춤·다시 쓰기·옮기기) · 받아쓰는 중인 행은 보낸 글도 임시저장도 아니다 · 못 가면 알림 한 통이다."""
import inspect
import threading

import pytest

import chathold
import chatsched
import chatstt
import console
import notify
import sentact
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import talkflow
import talkview
import tracker
import transcript_data as td
import voicefile
import work
from test_chathold import _row
from test_sentact_acts import _act, _after_job, _cap, _drops, _idle_after, _opens, _record, _shared, _solo, _stopped, _undo
from test_sentact_move import Two, _kst, _moved, _rows, iid, to  # noqa: F401 — 픽스처
from transcript_data import T

SAID = "회의 자료를 오후까지 정리해 줘"
MARKED = f"{sessionchat.VOICE_MARK}\n{SAID}"


@pytest.fixture
def env(tmp_path):
    e = Two(tmp_path, up={sd.SID: "idle", sd.SID2: "idle"})
    e.notes = []
    return e


@pytest.fixture
def alerts(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((kind, title)))
    return got


def _voice(conn, iid, mid="c0000e001", text=SAID, state="stt", **kw):  # noqa: F811
    """받아쓴 글이 선 음성 행 하나 → 행 번호."""
    return tracker.add_session_chat(conn, iid, sd.SID, mid, "socket", text, [], state=state, voice_dur=10, stt_then="send", **kw)


def _finish(env, conn, cid, *, attempt=1, notify=None, now=sd.NOW):
    return chatstt.finish(conn, cid, connect=tracker.connect, deps=env.deps(), attempt=attempt, now=now, limit=lambda *a: False,
                          notify=notify or (lambda iid, row, why: env.notes.append((row["id"], why))))


def _stt_jobs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='chat_stt' ORDER BY id")]


# ── 차례 ──────────────────────────────────────────────────────────────────────

def test_voice_goes_right_away_after_an_earlier_hold(conn, env, iid):  # noqa: F811
    first = env.send(conn, iid, "먼저 보낸 글")[1]["chat_id"]
    cid = _voice(conn, iid)
    later = env.send(conn, iid, "뒤에 보낸 글")[1]["chat_id"]
    assert _finish(env, conn, cid) == "보냈다"                              # 5초를 더 기다리지 않는다
    assert env.said() == ["먼저 보낸 글", SAID]
    assert [_row(conn, x)["state"] for x in (first, cid, later)] == ["sent", "sent", "hold"]    # 뒷글의 취소할 시간은 그대로다
    assert MARKED in env.posts[1][1] and env.tick() == 1 and env.said()[-1] == "뒤에 보낸 글"


def test_voice_waits_while_the_earlier_hold_cannot_go(conn, env, iid):  # noqa: F811
    first = env.send(conn, iid, "먼저 보낸 글")[1]
    chathold._pinned[first["mid"]] = chathold.PIN                          # 다른 대화로 옮기는 중이라 아직 못 넘긴다
    cid = _voice(conn, iid)
    assert _finish(env, conn, cid) == chatsched.HOLD_AHEAD
    assert env.posts == [] and _row(conn, cid)["state"] == "stt" and env.notes == []
    (job,) = _stt_jobs(conn)
    assert job["not_before"] == chatsched._iso(sd.NOW + chathold.AGAIN_SEC)
    chathold._pinned.clear()
    _finish(env, conn, cid)
    assert env.said() == ["먼저 보낸 글", SAID]


def test_voice_does_not_slip_in_while_another_hand_holds_the_talk(conn, env, iid):  # noqa: F811
    """끄기나 빼라는 글이 자리를 잡고 있으면 기다리지 않고 다시 본다 — 일 고리는 하나다."""
    cid, inside, leave = _voice(conn, iid), threading.Event(), threading.Event()

    def other():
        with chathold.lock(iid):
            inside.set()
            leave.wait(20)
    t = threading.Thread(target=other, daemon=True)
    t.start()
    assert inside.wait(20)
    try:
        assert _finish(env, conn, cid) == chatsched.HOLD_AHEAD
        assert env.posts == [] and _row(conn, cid)["state"] == "stt" and len(_stt_jobs(conn)) == 1
    finally:
        leave.set()
        t.join(20)
    assert _finish(env, conn, cid) == "보냈다" and env.said() == [SAID]


def test_the_talk_is_held_until_the_voice_is_in(conn, env, iid, monkeypatch):  # noqa: F811
    """넣는 도중에 누른 취소가 빼라는 글을 먼저 넣지 못한다."""
    cid, seen, real = _voice(conn, iid), [], env.post

    def post(sock, body, **kw):
        t = threading.Thread(target=lambda: seen.append(chathold.lock(iid).acquire(blocking=False)))
        t.start()
        t.join(20)
        real(sock, body, **kw)
    monkeypatch.setattr(env, "post", post)
    _finish(env, conn, cid)
    assert seen == [False] and chathold.lock(iid).acquire(blocking=False)


# ── 멈춤 ──────────────────────────────────────────────────────────────────────

def _stop_running(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    env.up[sd.SID] = "busy"
    return _stopped(env, conn, iid, tmp_path, monkeypatch)


def test_voice_waits_for_the_stopped_turn(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    _stop_running(conn, env, iid, tmp_path, monkeypatch)
    cid = _voice(conn, iid)
    assert _finish(env, conn, cid) == "멈춘 일이 끝나면 보낸다"
    row = _row(conn, cid)
    assert (row["state"], row["sid"], row["voice_dur"]) == ("after", sd.SID, 10) and env.posts == []
    assert sessionctl.marker(sd.SID) and cid in chathold._watching           # 앞 일은 되살아나지 않고, 1초마다 본다
    job = _after_job(conn, cid)
    assert job["turn"] is True and MARKED in job["body"]
    assert _idle_after(env, conn, job)
    assert env.said() == [SAID] and sessionctl.marker(sd.SID) is None and _row(conn, cid)["state"] == "sent"
    assert not _idle_after(env, conn, job) and len(env.posts) == 1


def test_a_stop_left_on_an_idle_session_is_lifted(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    _stop_running(conn, env, iid, tmp_path, monkeypatch)
    env.up[sd.SID] = "idle"
    assert _finish(env, conn, _voice(conn, iid)) == "보냈다"
    assert env.said() == [SAID] and sessionctl.marker(sd.SID) is None


def test_voice_dropped_while_it_was_about_to_wait_does_not_go(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    """받아쓰는 중의 지우기(`voice/drop`)가 먼저면 끝난 뒤로도 안 간다."""
    _stop_running(conn, env, iid, tmp_path, monkeypatch)
    cid = _voice(conn, iid)
    row = _row(conn, cid)
    assert tracker.stt_drop(conn, iid, cid) == 1
    code, obj = chatsched.deliver(conn, iid, row, sd.SID, env.deps(), now=sd.NOW, mark=False, human=True)
    assert (code, obj.get("late")) == (409, True)
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"]) == ("stt", tracker.STT_DROP)
    assert conn.execute("SELECT COUNT(*) FROM work WHERE kind='chat_after'").fetchone()[0] == 0


# ── 못 간 음성의 알림은 한 통 ─────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["gone", "socket", "late"])
def test_voice_that_waited_and_failed_alerts_once(conn, env, iid, tmp_path, monkeypatch, alerts, how):  # noqa: F811
    _stop_running(conn, env, iid, tmp_path, monkeypatch)
    cid = _voice(conn, iid)
    _finish(env, conn, cid)
    job = _after_job(conn, cid)
    if how == "gone":
        sessionchat.run_after(job, registry=lambda broken=None: [], post=env.post)
    elif how == "socket":
        env.fail = 1
        assert not _idle_after(env, conn, job)
    else:
        sock = tmp_path / "s"
        sock.write_text("")
        busy = lambda broken=None: [{**sd.reg(status="busy"), "sock": str(sock)}]            # noqa: E731
        sessionchat.run_after({**job, "give_up": "2000-01-01T00:00:00"}, registry=busy, post=env.post)
    assert _row(conn, cid)["state"] == "failed" and alerts == [("voice_fail", f"음성 메시지를 못 보냈다 — #{iid}")]
    sessionchat.run_after(job, registry=lambda broken=None: [], post=env.post)                # 같은 일이 또 돌아도 한 통이다
    assert len(alerts) == 1


def test_a_typed_message_that_waited_and_failed_stays_quiet(conn, env, iid, alerts):  # noqa: F811
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c0000000e", "socket", "글", [], state="after")
    sessionchat.enqueue_after(conn, _row(conn, cid))
    sessionchat.run_after(_after_job(conn, cid), registry=lambda broken=None: [], post=env.post)
    assert _row(conn, cid)["state"] == "failed" and alerts == []


def test_voice_in_the_wake_line_alerts_once(conn, env, iid, alerts):  # noqa: F811
    """깨우기 줄에서 진 음성은 음성 알림 하나뿐이다 — 들고 있던 글의 알림(`alert`)이 겹치지 않는다."""
    env.up = {}
    env.send(conn, iid, "깨우는 글", hold=0.0)
    assert sessionwake.running(sd.SID)
    cid = _voice(conn, iid)
    assert _finish(env, conn, cid) == "보냈다" and _row(conn, cid)["state"] == "held"
    tracker.set_session_chat_state(conn, cid, "failed", reason="세션이 사라졌다", only_from="held")
    sessionwake._sched_failed(conn, cid, sessionwake._jobs[sd.SID]["alert"])
    assert alerts == [("voice_fail", f"음성 메시지를 못 보냈다 — #{iid}")]


# ── 간 뒤에는 보통 글이다 ─────────────────────────────────────────────────────

def test_sent_voice_is_stopped_or_dropped_like_any_message(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    env.up[sd.SID] = "busy"
    a = _solo(conn, iid, tmp_path, monkeypatch, text=SAID, voice_dur=10, stt_then="send")
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["text"], got["files"]) == ("stop", SAID, []) and sessionctl.marker(sd.SID)


def test_sent_voice_among_other_work_is_dropped(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    env.up[sd.SID] = "busy"
    _cap()
    cid = _voice(conn, iid, state="sent")
    _record(tmp_path, monkeypatch, _opens("c0000e001", MARKED))
    tracker.add_session_chat(conn, iid, sd.SID, "c0000000b", "socket", "다른 글", [])
    assert _undo(env, conn, iid, "c0000e001")["did"] == "drop"
    (drop,) = _drops(conn)
    assert drop["text"] == f"「{SAID}」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다." and drop["voice_dur"] == 0
    assert _row(conn, cid)["fate"] == "drop"


def test_take_gives_the_words_and_the_rewrite_carries_no_voice_mark(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    env.up[sd.SID] = "busy"
    _cap()
    cid = _voice(conn, iid, state="sent")
    voicefile.save(iid, cid, b"\x1a\x45\xdf\xa3")
    _record(tmp_path, monkeypatch, _opens("c0000e001", MARKED))
    code, got = _act(env, conn, iid, "mine/take", "c0000e001")
    assert (code, got["did"], got["text"], got["files"], got["swap"]) == (200, "stop", SAID, [], "c0000e001")
    env.up[sd.SID] = "idle"
    obj = env.send(conn, iid, "내일 오전까지", hold=0.0, swap="c0000e001")[1]
    new = _row(conn, obj["chat_id"])
    assert new["text"] == f"「{SAID}」 대신 이 글을 따른다.\n\n내일 오전까지" and new["voice_dur"] == 0
    assert sessionchat.VOICE_MARK not in env.posts[-1][1]
    assert (_row(conn, cid)["fate"], _row(conn, cid)["fate_row"]) == ("swap", new["id"])


def test_cancelled_voice_does_not_come_back_when_the_phone_uploads_again(conn, env, iid):  # noqa: F811
    """기기는 답을 못 받으면 같은 녹음을 다시 올린다 — 취소한 음성이 새 글로 서면 안 된다."""
    cid = _voice(conn, iid, state="after", once="ab" * 8)
    got = _undo(env, conn, iid, "c0000e001")
    assert (got["did"], got["text"]) == ("cancel", SAID) and _row(conn, cid)["state"] == "withdrawn"
    form = {"dur": ["10"], "then": ["send"], "sid": [sd.SID], "once": ["ab" * 8]}
    stt = type("Stt", (), {"available": lambda self: True})()
    code, obj = chatstt.upload(conn, iid, form, b"\x1a\x45\xdf\xa3", agents=sd.live(), agents_err="", provider=stt, now=sd.NOW)
    assert (code, obj["chat_id"], obj["state"]) == (200, cid, "withdrawn") and tracker.stt_rows(conn) == [] and _stt_jobs(conn) == []


@pytest.mark.parametrize("state", ["sent", "after"])
def test_moving_a_voice_sends_its_words(conn, env, iid, to, tmp_path, monkeypatch, state):  # noqa: F811
    env.up[sd.SID] = "busy"
    _cap()
    cid = _voice(conn, iid, state=state)
    _record(tmp_path, monkeypatch, *([_opens("c0000e001", MARKED)] if state == "sent" else []))
    got = _moved(env, conn, iid, to, "c0000e001")
    (dest,) = _rows(conn, to)
    assert got["did"] == ("stop" if state == "sent" else "cancel")
    assert (dest["state"], dest["text"], dest["sid"], dest["voice_dur"]) == ("hold", SAID, sd.SID2, 0)
    assert (_row(conn, cid)["fate"], _row(conn, cid)["fate_row"]) == ("move", dest["id"])
    assert env.tick() == 1 and env.said() == [SAID]


def test_a_voice_still_being_transcribed_is_not_a_sent_message(conn, env, iid, to):  # noqa: F811
    """그 말풍선의 조작은 `voice/…` 다. 소켓에 못 붙어 막 되돌아온 글을 눌렀을 때만 여기로 온다 — 멈췄다거나 취소했다고 말하지 않는다."""
    cid, bad = _voice(conn, iid), _voice(conn, iid, "c0000e002", text="", state="failed", reason="들린 말이 없다")
    for op in ("mine/undo", "mine/take"):
        assert _act(env, conn, iid, op, "c0000e001") == (409, {"error": sentact.CHANGED})
        assert _act(env, conn, iid, op, "c0000e002") == (404, {"error": sentact.NO_ROW})
    assert _act(env, conn, iid, "mine/move", "c0000e001", to=str(to)) == (409, {"error": sentact.CHANGED})
    assert _act(env, conn, iid, "mine/move", "c0000e002", to=str(to)) == (404, {"error": sentact.NO_ROW})
    assert (_row(conn, cid)["state"], _row(conn, bad)["state"]) == ("stt", "failed") and _rows(conn, to) == [] and env.posts == []


def test_resending_a_voice_behind_a_stop_keeps_the_mark(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    _stop_running(conn, env, iid, tmp_path, monkeypatch)
    lost = _voice(conn, iid, state="failed", reason="세션이 꺼졌다")
    code, obj = _act(env, conn, iid, "resend", "c0000e001", sid=sd.SID)
    assert (code, obj["state"]) == (200, "after") and _row(conn, obj["chat_id"])["resend_of"] == lost
    assert MARKED in _after_job(conn, obj["chat_id"])["body"]


def test_resending_a_voice_when_the_stop_comes_late_keeps_the_mark(conn, env, iid, tmp_path, monkeypatch):  # noqa: F811
    """본문을 짓는 사이 멈춤이 섰다 — 끝난 뒤로 넘기며 본문을 다시 지어도 표지가 남는다."""
    env.up[sd.SID] = "busy"
    _solo(conn, iid, tmp_path, monkeypatch)
    _voice(conn, iid, state="failed", reason="세션이 꺼졌다")
    real, once = sessionchat._attach, []

    def attach(*args, **kw):
        if not once:
            once.append(_act(env, conn, iid, "stop"))
        return real(*args, **kw)
    monkeypatch.setattr(sessionchat, "_attach", attach)
    code, obj = _act(env, conn, iid, "resend", "c0000e001", sid=sd.SID)
    assert (code, obj["state"]) == (200, "after") and env.posts == [] and sessionctl.marker(sd.SID)
    assert MARKED in _after_job(conn, obj["chat_id"])["body"]


# ── 한 대화에 둘이 함께 ───────────────────────────────────────────────────────

def test_hold_and_stt_stand_in_their_own_places(conn, env, iid):  # noqa: F811
    v1 = _voice(conn, iid, text="")
    hold = env.send(conn, iid, "들고 있는 글")[1]
    v2 = _voice(conn, iid, "c0000e002")
    flow = talkflow.build(conn, iid)
    assert [c["id"] for c in flow["stt"]] == [v1, v2]
    assert flow["pre"] == [] == flow["parked"]
    drawn = repr(flow["items"])
    assert hold["mid"] in drawn and "c0000e001" not in drawn and "c0000e002" not in drawn
    assert tracker.talk_chats(conn, iid) == [] == tracker.pre_chats(conn, iid)
    assert tracker.pre_count(conn, iid) == 2                               # 상한은 음성만 센다 — 5초 든 글은 곧 간다


def test_flow_stamp_sees_every_step_of_a_voice(conn, env, iid, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:00:00")

    def stamp():
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None, memo={})
    seen = [stamp()]
    cid = _voice(conn, iid, text="")
    seen.append(stamp())
    env.send(conn, iid, "들고 있는 글")
    seen.append(stamp())
    tracker.stt_done(conn, cid, SAID, 1.0)
    assert _finish(env, conn, cid) == "보냈다"
    seen.append(stamp())
    assert len(set(seen)) == len(seen)


# ── 어디서 도나 ───────────────────────────────────────────────────────────────

def test_the_timer_starts_only_where_the_console_runs():
    """타이머는 콘솔의 `main` 만 건다. 콘솔은 관제소 PC 가 아니면 DB 를 열기 전에 끝난다(`owner.require`, 이슈 #20676)."""
    src = inspect.getsource(console)
    guard, body = src.index('owner.require("콘솔")'), inspect.getsource(console.main)
    assert guard < src.index("pclink.ensure()") < src.index("import tracker")
    assert src.count("_hold_start()") == 2 and src.count("chathold.boot(") == 1           # 정의와 `main` 의 부름
    assert body.index("chathold.DEPS = ") < body.index("_voice_recover()") < body.index("_relay_recover()") \
        < body.index("_hold_start()") < body.index("_local_queue()")


def test_both_kinds_survive_a_restart(conn):
    for kind in ("chat_hold", "chat_stt"):
        assert kind in work.KINDS and work.PRIORITY[kind] == 0 and kind in inspect.getsource(work._requeue_stale_stops)


def test_both_op_families_reach_their_own_hands():
    assert not set(chatstt.OPS) & set(sentact.OPS) and not set(chatstt.OPS) & set(chatsched.OPS)
    assert console.sessionchat_op("/issues/7/sessionchat/voice/drop") == (7, "voice/drop")
    assert console.sessionchat_op("/issues/7/sessionchat/mine/undo") == (7, "mine/undo")
    for path in ("voice", "mark", "mine/move"):
        assert console.sessionchat_op(f"/issues/7/sessionchat/{path}") is None
