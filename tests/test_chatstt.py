"""음성 메시지 받아쓰기와 보내기(이슈 #20346 — 계획 Task 4). 제공자·소켓·이어 띄우기는 가짜이고 whisper 는 돌지 않는다."""
import datetime
import json
import os
import sqlite3
import threading
import time

import pytest

import chatsched
import chatstt
import migrate
import notifications
import notify
import peersock
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionwake
import talkflow
import teampromote
import tracker
import voicefile
import work
from test_chatsched import _Env, _form, _ready

WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200
ONCE = "0123456789abcdef"
SAID = "회의 자료를 오후까지 정리해 줘"


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


class Stt:
    """가짜 제공자 — `gate` 를 주면 그 사건이 설 때까지 받아쓰기 안에서 기다린다."""

    def __init__(self, text=SAID, *, exc=None, gate=None, up=True):
        self.text, self.exc, self.gate, self.up = text, exc, gate, up
        self.inside, self.calls = threading.Event(), []

    def available(self):
        return self.up

    def transcribe(self, path, timeout):
        self.calls.append((path, timeout))
        self.inside.set()
        if self.gate is not None:
            assert self.gate.wait(20)
        if self.exc is not None:
            raise self.exc
        return self.text


@pytest.fixture
def env(conn, tmp_path, monkeypatch):
    e = _Env(tmp_path)
    e.iid, e.notes = _ready(conn, tmp_path, monkeypatch), []
    monkeypatch.setattr(chatstt, "_EARLY", {})
    monkeypatch.setattr(chatstt, "_BURIED", {})
    return e


def _up(conn, env, stt=None, *, once=ONCE, then="send", dur="10", sid="", audio=WEBM):
    return chatstt.upload(conn, env.iid, _form(dur=dur, then=then, sid=sid, once=once), audio, agents=sd.live(), agents_err="",
                          provider=stt or Stt(), now=sd.NOW)


def _row(conn, cid):
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone()
    return dict(r) if r else None


def _jobs(conn, kind="chat_stt"):
    return [dict(r, payload=json.loads(r["payload"]))
            for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


def _logs(conn, iid):
    return [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _run(env, payload, stt=None, *, now=sd.NOW, limit=None, spawn=lambda fn: fn(), **over):
    return chatstt.run(payload, deps=env.deps(**over), provider=stt or Stt(), spawn=spawn, now=now,
                       limit=limit or (lambda c, s, n: False), notify=lambda iid, row, why: env.notes.append((iid, row["id"], why)))


def _voice(conn, env, stt=None, **kw):
    """올린 음성 하나 → (행 번호, 일 페이로드)."""
    code, obj = _up(conn, env, stt, **kw)
    assert code == 200, obj
    return obj["chat_id"], _jobs(conn)[-1]["payload"]


def _act(conn, env, op, cid, **kw):
    return chatstt.act(conn, env.iid, f"voice/{op}", _form(id=str(cid)), **{"now": sd.NOW, "provider": Stt(), **kw})


def _thread(fn):
    t = threading.Thread(target=fn, daemon=True)
    _thread.last = t
    t.start()


# ── 올리기 ───────────────────────────────────────────────────────────────────

def test_upload_stands_a_row_a_sound_and_one_job(conn, env):
    code, obj = _up(conn, env, sid=sd.SID, dur="9.6")
    assert (code, obj["state"], obj["eta"]) == (200, "stt", 45)          # 15 + 10초 × 3.0
    r = _row(conn, obj["chat_id"])
    assert (r["state"], r["text"], r["voice_dur"], r["stt_then"], r["sid"], r["once"], r["mode"], r["via"], r["mid"]) == (
        "stt", "", 10, "send", sd.SID, ONCE, "socket", "", obj["mid"])
    assert open(voicefile.find(env.iid, r["id"]), "rb").read() == WEBM
    (job,) = _jobs(conn)
    assert job["payload"] == {"iid": env.iid, "chat_id": r["id"], "try": 1}
    assert job["not_before"] == chatsched._iso(sd.NOW) and job["priority"] == 0
    assert _logs(conn, env.iid) == []


def test_eta_uses_the_median_of_measured_ratios(conn, env):
    for n, ratio in enumerate((1.0, 2.0, 9.0)):
        cid = tracker.add_session_chat(conn, env.iid, "", f"c00e000{n}", "socket", "", [], state="stt", voice_dur=10, stt_then="send")
        tracker.stt_done(conn, cid, "글", ratio)
    assert chatstt.eta(conn, 10) == 35


@pytest.mark.parametrize("kw,frag", [
    ({"dur": "0.4"}, "녹음 길이"), ({"dur": "126"}, "녹음 길이"), ({"dur": "nan"}, "녹음 길이"), ({"dur": ""}, "녹음 길이"),
    ({"then": "now"}, "보내기나 고치기"), ({"once": ""}, "꼴이 아니다"), ({"audio": b""}, "녹음이 비었"),
    ({"audio": b"RIFF1234"}, "webm 이 아니다"), ({"sid": sd.SID2}, "이 이슈의 세션이 아니다")])
def test_upload_refuses_bad_input_without_a_row(conn, env, kw, frag):
    code, obj = _up(conn, env, **kw)
    assert code == 400 and frag in obj["error"]
    assert tracker.stt_rows(conn) == [] and _jobs(conn) == []


def test_upload_refuses_by_state_of_the_issue_and_the_tool(conn, env, monkeypatch):
    assert chatstt.upload(conn, 99999, _form(), WEBM, agents={}, agents_err="", provider=Stt())[0] == 404
    assert _up(conn, env, Stt(up=False)) == (503, {"error": chatstt.NO_STT})
    monkeypatch.setitem(chatstt.plugin_registry.PROVIDERS, "stt", None)
    assert chatstt.ready() is False
    monkeypatch.setitem(chatstt.plugin_registry.PROVIDERS, "stt", Stt())
    assert chatstt.ready() is True
    monkeypatch.setattr(chatsched, "CAP", 1)
    assert _up(conn, env)[0] == 200
    assert _up(conn, env, once="f" * 16) == (400, {"error": chatsched.CAP_FULL})
    monkeypatch.setattr(chatsched, "CAP", 50)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (env.iid,)); conn.commit()
    assert _up(conn, env, once="e" * 16) == (409, {"error": chatsched.CLOSED})
    assert _up(conn, env, once="e" * 16, then="edit")[0] == 200           # 임시저장은 닫힌 이슈에도 둔다


def test_same_recording_twice_is_one_row(conn, env):
    cid, _p = _voice(conn, env)
    code, obj = _up(conn, env)
    assert (code, obj["chat_id"], obj["again"], obj["state"]) == (200, cid, True, "stt")
    assert len(tracker.stt_rows(conn)) == 1 and len(_jobs(conn)) == 1


def test_same_recording_racing_past_the_first_look_is_one_row(conn, env, monkeypatch):
    cid, _p = _voice(conn, env)
    real, seen = chatstt._once_row, []
    monkeypatch.setattr(chatstt, "_once_row", lambda *a: real(*a) if seen else seen.append(1))      # 첫 확인 때는 아직 없었다
    code, obj = _up(conn, env)
    assert (code, obj["chat_id"], obj["again"]) == (200, cid, True)


def test_reupload_fills_the_sound_lost_between_row_and_save(conn, env):
    """행을 세운 뒤 소리를 쓰기 전에 콘솔이 내려갔다 — 기기가 다시 올리면 그 행이 소리를 받고 끝까지 간다."""
    cid = tracker.add_session_chat(conn, env.iid, "", "c00lost01", "socket", "", [], state="stt", once=ONCE, voice_dur=10,
                                   stt_then="send")
    assert chatstt.recover(conn, now=sd.NOW) == 1
    _run(env, _jobs(conn)[-1]["payload"])
    r = _row(conn, cid)
    assert (r["state"], r["reason"]) == ("failed", chatstt.NO_SOUND) and len(env.notes) == 1
    code, obj = _up(conn, env)
    assert (code, obj["chat_id"], obj["state"]) == (200, cid, "stt") and voicefile.find(env.iid, cid)
    _run(env, _jobs(conn)[-1]["payload"])
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_unsaved_sound_leaves_no_row_and_unqueued_job_leaves_a_failed_one(conn, env, monkeypatch):
    def no(*a, **k):
        raise OSError("디스크가 찼다")
    with monkeypatch.context() as m:
        m.setattr(voicefile, "save", no)
        code, obj = _up(conn, env)
    assert code == 500 and "디스크가 찼다" in obj["error"] and tracker.stt_rows(conn) == []

    def refuse(*a, **k):
        raise work.Refused("모르는 일")
    with monkeypatch.context() as m:
        m.setattr(work, "enqueue", refuse)
        code, obj = _up(conn, env)
    assert (code, obj["state"]) == (500, "failed") and _row(conn, obj["chat_id"])["state"] == "failed"
    assert _act(conn, env, "again", obj["chat_id"])[0] == 200             # 소리는 있으니 다시 받아쓴다


# ── 받아쓰고 보내기 ──────────────────────────────────────────────────────────

def test_transcribed_message_goes_once_with_the_mark_only_in_the_body(conn, env):
    cid, p = _voice(conn, env)
    stt = Stt(f"  {SAID}\n")
    assert _run(env, p, stt)[1] == "done"
    assert stt.calls == [(voicefile.find(env.iid, cid), 600)]
    r = _row(conn, cid)
    assert (r["state"], r["mode"], r["sid"], r["text"], r["via"]) == ("sent", "socket", sd.SID, SAID, "") and r["stt_ratio"] >= 0
    ((_sock, body),) = env.posts
    assert f"{sessionchat.VOICE_MARK}\n{SAID}" in body and body.count(sessionchat.VOICE_MARK) == 1 and r["mid"] in body
    (log,) = _logs(conn, env.iid)
    assert log.endswith(f"({r['mid']}, 음성 메시지)") and "음성 메시지 받아쓰기" not in log
    _run(env, p, stt)                                                    # 같은 일이 또 돌아도 할 일이 없다
    assert len(env.posts) == 1 and len(stt.calls) == 1 and env.notes == []


def test_human_voice_message_lifts_a_stop(conn, env, monkeypatch):
    seen = []
    monkeypatch.setattr(sessionchat.sessionctl, "release", lambda c, sid, *a, **kw: seen.append(sid))
    _cid, p = _voice(conn, env)
    _run(env, p)
    assert seen == [sd.SID]


def test_edit_becomes_a_draft_and_take_removes_the_sound(conn, env):
    cid, p = _voice(conn, env, then="edit")
    _run(env, p)
    r = _row(conn, cid)
    assert (r["state"], r["text"]) == ("kept", SAID) and env.posts == [] and voicefile.find(env.iid, cid)
    code, obj = sessionacts.act(conn, env.iid, "keep/take", _form(id=str(cid)), agents=sd.live(), agents_err="",
                                agents_all=None, registry=[], resume=None)
    assert (code, obj["text"]) == (200, SAID) and voicefile.find(env.iid, cid) is None


def test_edited_draft_goes_without_the_mark(conn, env):
    cid, p = _voice(conn, env, then="edit")
    _run(env, p)
    chatsched.fire_now(conn, env.iid, _row(conn, cid), env.deps(), now=sd.NOW, limit=lambda c, s, n: False)
    assert _row(conn, cid)["state"] == "sent" and sessionchat.VOICE_MARK not in env.posts[0][1]


@pytest.mark.parametrize("stt,why", [
    (Stt("  \n"), chatstt.SILENT), (Stt(exc=TimeoutError()), chatstt.TIMED_OUT),
    (Stt(exc=RuntimeError("모델이 없다\n자세한 줄")), "받아쓰기에 실패했다 — 모델이 없다"), (Stt(up=False), chatstt.NO_STT)])
def test_failed_transcription_keeps_the_sound_alerts_once_and_is_not_a_sent_message(conn, env, stt, why):
    cid, p = _voice(conn, env, sid=sd.SID)
    _run(env, p, stt)
    r = _row(conn, cid)
    assert (r["state"], r["text"], r["reason"]) == ("failed", "", why)
    assert env.notes == [(env.iid, cid, why)] and env.posts == [] and voicefile.find(env.iid, cid)
    assert tracker.session_chats(conn, env.iid, sd.SID) == [] == tracker.talk_chats(conn, env.iid)
    got = talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])
    assert [c["id"] for c in got["stt"]] == [cid] and got["pre"] == []     # 실이 있는 `sid` 여도 여기 한 번만 선다


def test_only_one_transcription_runs_and_the_next_waits(conn, env):
    cid1, p1 = _voice(conn, env)
    cid2, p2 = _voice(conn, env, once="b" * 16)
    gate = threading.Event()
    stt = Stt(gate=gate)
    _run(env, p1, stt, spawn=_thread)
    assert stt.inside.wait(20)
    _val, state, res = _run(env, p2, stt)
    assert (state, res["retry_sec"]) == ("held", 10) and len(stt.calls) == 1
    gate.set(); _thread.last.join(20)
    assert _row(conn, cid1)["state"] == "sent"
    _run(env, p2, stt)
    assert _row(conn, cid2)["state"] == "sent" and len(env.posts) == 2


def test_a_ready_text_is_sent_while_another_one_is_being_transcribed(conn, env):
    cid, p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    assert chatstt._BUSY.acquire(blocking=False)
    try:
        _run(env, p)
    finally:
        chatstt._BUSY.release()
    assert _row(conn, cid)["state"] == "sent"


def test_two_workers_finishing_the_same_row_send_once(conn, env, monkeypatch):
    cid, p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    gate, real = threading.Barrier(2, timeout=20), chatsched.pick_sid

    def pick(*a, **k):                         # 둘 다 행을 읽은 뒤에 나란히 보내러 간다
        got = real(*a, **k)
        gate.wait()
        return got
    monkeypatch.setattr(chatsched, "pick_sid", pick)
    ts = [threading.Thread(target=_run, args=(env, p)) for _ in range(2)]
    [t.start() for t in ts]; [t.join(30) for t in ts]
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1 and env.notes == []


# ── 지우기·되돌리기 ──────────────────────────────────────────────────────────

def _mid_listen(conn, env, exc=None):
    """받아쓰는 한가운데 — (행 번호, 끝내는 함수)."""
    cid, p = _voice(conn, env)
    gate = threading.Event()
    stt = Stt(gate=gate, exc=exc)
    _run(env, p, stt, spawn=_thread)
    assert stt.inside.wait(20)
    t = _thread.last

    def end():
        gate.set(); t.join(20)
        assert not t.is_alive()
    return cid, end


def test_dropped_while_transcribing_never_goes_and_is_purged(conn, env):
    cid, end = _mid_listen(conn, env)
    code, obj = _act(conn, env, "drop", cid)
    assert (code, obj) == (200, {"ok": True, "state": "stt", "drop": True, "chat_id": cid})
    stamp = _row(conn, cid)["updated"]
    time.sleep(1.1)                            # 도장은 초 단위다 — 받아쓴 글이 다음 초에 서도 지우는 일이 자기 행을 알아본다
    end()
    r = _row(conn, cid)
    assert (r["state"], r["reason"], r["text"], r["updated"]) == ("stt", "drop", SAID, stamp) and env.posts == []
    job = _jobs(conn)[-1]
    assert job["payload"]["drop"] == stamp and job["not_before"] == chatsched._iso(chatsched._epoch(stamp) + 12)
    _run(env, job["payload"])
    assert _row(conn, cid) is None and voicefile.find(env.iid, cid) is None and env.notes == []


def test_undo_after_the_text_stood_sends_it(conn, env):
    cid, end = _mid_listen(conn, env)
    _act(conn, env, "drop", cid)
    old = _jobs(conn)[-1]["payload"]
    end()
    assert _act(conn, env, "undo", cid)[0] == 200 and env.posts == []
    _run(env, _jobs(conn)[-1]["payload"])
    _run(env, old)                             # 옛 지우는 일은 되돌린 행을 안 건드린다
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_undo_while_transcribing_sends_once(conn, env):
    cid, end = _mid_listen(conn, env)
    _act(conn, env, "drop", cid)
    assert _act(conn, env, "undo", cid)[0] == 200
    job = _jobs(conn)[-1]["payload"]
    assert _run(env, job)[1] == "held"         # 스레드가 아직 돈다
    end()
    _run(env, job)
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_undo_after_a_failure_hidden_by_the_drop_transcribes_again(conn, env):
    cid, end = _mid_listen(conn, env, exc=RuntimeError("x"))
    _act(conn, env, "drop", cid)
    end()
    assert (_row(conn, cid)["state"], _row(conn, cid)["text"]) == ("stt", "") and env.notes == []
    _act(conn, env, "undo", cid)
    _run(env, _jobs(conn)[-1]["payload"])
    assert _row(conn, cid)["state"] == "sent"


def test_old_purge_job_leaves_a_row_dropped_again(conn, env):
    cid, _p = _voice(conn, env)
    _act(conn, env, "drop", cid)
    old = _jobs(conn)[-1]["payload"]
    _act(conn, env, "undo", cid)
    _act(conn, env, "drop", cid)
    conn.execute("UPDATE issue_session_chat SET updated='2026-12-24T10:00:05' WHERE id=?", (cid,)); conn.commit()
    _run(env, old)
    assert _row(conn, cid)["reason"] == "drop" and voicefile.find(env.iid, cid)


def test_drop_pressed_between_the_last_look_and_the_claim_wins(conn, env, monkeypatch):
    """마지막으로 행을 읽은 뒤 세션을 고르는 사이에 지웠다 — 보내는 한 문장이 지움 대기를 보고 진다."""
    cid, p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    real = chatsched.pick_sid

    def pick(*a, **k):
        other = tracker.connect()
        try:
            assert tracker.stt_drop(other, env.iid, cid) == 1
        finally:
            other.close()
        return real(*a, **k)
    monkeypatch.setattr(chatsched, "pick_sid", pick)
    _run(env, p)
    assert env.posts == [] and _row(conn, cid)["reason"] == "drop" and env.notes == []


def test_delete_mid_transcription_ends_quietly(conn, env):
    cid, end = _mid_listen(conn, env)
    assert _act(conn, env, "delete", cid) == (200, {"ok": True, "deleted": cid})
    end()
    assert _row(conn, cid) is None and voicefile.find(env.iid, cid) is None and env.posts == [] == env.notes


def test_ops_that_lost_the_race_say_so(conn, env):
    cid, p = _voice(conn, env)
    _run(env, p)
    for op in ("drop", "undo", "delete"):
        assert _act(conn, env, op, cid) == (409, {"error": chatsched.LATE_ROW, "late": "sent"})
    assert _act(conn, env, "again", cid) == (409, {"error": chatsched.LATE_ROW, "late": "sent"})
    assert _act(conn, env, "drop", 99999) == (409, {"error": chatsched.NO_ROW, "gone": True})
    assert chatstt.act(conn, env.iid, "voice/drop", _form(id="x"))[0] == 400
    plain = tracker.add_session_chat(conn, env.iid, "", "c00plain1", "socket", "글", [], state="kept")
    assert _act(conn, env, "delete", plain)[1]["gone"] and _row(conn, plain)      # 음성이 아닌 글은 안 건드린다


def _drop_once(conn, env, once=ONCE, **kw):
    return chatstt.act(conn, env.iid, "voice/drop", _form(once=once), **{"now": sd.NOW, "provider": Stt(), **kw})


def test_drop_by_the_key_works_when_the_device_never_learned_the_row_number(conn, env):
    """이슈 #20347 — 몸통이 다 올라간 뒤 지우고 답을 받기 전에 화면을 닫으면 기기는 행 번호를 모른다. 열쇠로 지운다."""
    cid, job = _voice(conn, env)
    code, obj = _drop_once(conn, env)
    assert (code, obj["drop"], obj["chat_id"]) == (200, True, cid)
    assert _row(conn, cid)["reason"] == tracker.STT_DROP
    _run(env, job)
    assert env.posts == [] and _row(conn, cid)["state"] == "stt"


def test_drop_by_the_key_that_arrives_before_the_upload_stops_it_once(conn, env):
    """지우기가 올리기를 앞질렀다 — 뒤에 선 녹음은 행도 소리도 남기지 않는다. 되돌려 다시 올리면(같은 열쇠) 이번에는 선다."""
    code, obj = _drop_once(conn, env)
    assert (code, obj) == (200, {"ok": True, "drop": True})
    code, obj = _up(conn, env)
    assert (code, obj["gone"]) == (409, True)
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat WHERE once=?", (ONCE,)).fetchone()[0] == 0
    assert _jobs(conn) == []
    assert _up(conn, env)[0] == 200


def test_drop_by_the_key_between_the_row_and_the_sound_leaves_nothing_to_send(conn, env, monkeypatch):
    """행이 선 뒤 소리를 쓰는 사이에 지우기가 왔다 — 행이 있으니 보통 지움 대기다."""
    real = voicefile.save

    def save(iid, cid, audio):
        assert _drop_once(conn, env)[0] == 200
        return real(iid, cid, audio)
    monkeypatch.setattr(voicefile, "save", save)
    cid, job = _voice(conn, env)
    _run(env, job)
    assert env.posts == [] and _row(conn, cid)["reason"] == tracker.STT_DROP


def test_drop_by_the_key_is_forgotten_after_a_while_and_refuses_bad_keys(conn, env):
    _drop_once(conn, env)
    _drop_once(conn, env, once="f" * 16, now=sd.NOW + chatstt.EARLY_SEC + 1)
    assert list(chatstt._EARLY) == ["f" * 16]
    assert _drop_once(conn, env, once="../x")[0] == 400
    # 열쇠는 지우기만 받는다
    assert chatstt.act(conn, env.iid, "voice/again", _form(once=ONCE), now=sd.NOW, provider=Stt())[0] == 400


@pytest.mark.parametrize("how", ["drop", "delete", "take", "keepdel"])
def test_deleted_recording_uploaded_again_by_a_device_that_lost_the_answer_is_refused(conn, env, how):
    """답을 잃은 폰은 녹음을 쥐고 있다. 그 사이 다른 화면이 지우거나 글로 가져갔으면 다시 올린 것이 새 행으로 서서 세션에 가지 않는다(이슈 #20347).
    지운 그 기기가 되돌린 것이면 선다."""
    cid, job = _voice(conn, env, then="edit" if how in ("take", "keepdel") else "send")
    if how == "drop":
        assert _act(conn, env, "drop", cid)[0] == 200
        assert _up(conn, env)[1]["again"] is True                       # 행이 아직 있으면 그 행으로 답한다
        _run(env, _jobs(conn)[-1]["payload"])
    elif how == "delete":
        assert _act(conn, env, "delete", cid)[0] == 200
    else:
        _run(env, job)
        d = env.deps()
        assert chatsched.act(conn, env.iid, "keep/take" if how == "take" else "keep/delete", _form(id=str(cid)), agents=d.agents, agents_err=None,
                             agents_all=d.agents, registry=d.registry, resume=None, now=sd.NOW)[0] == 200
    assert _row(conn, cid) is None
    for _n in range(2):
        code, obj = _up(conn, env)
        assert code == 409 and obj["deleted"] is True and "gone" not in obj
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat WHERE once=?", (ONCE,)).fetchone()[0] == 0 and env.posts == []
    code, _obj = chatstt.upload(conn, env.iid, _form(dur="10", then="send", sid="", once=ONCE, undone="1"), WEBM, agents=env.deps().agents,
                                agents_err=None, provider=Stt(), now=sd.NOW)
    assert code == 200


def test_a_delete_that_lost_the_race_does_not_bury_the_recording(conn, env):
    cid, _p = _voice(conn, env)
    assert chatstt.bury(_row(conn, cid), lambda: 0) == 0 and chatstt._BURIED == {}
    chatstt.bury(_row(conn, cid), lambda: 1, sd.NOW)
    assert not chatstt._buried(ONCE, "", sd.NOW + chatstt.BURIED_SEC + 1)


def test_drop_that_cannot_queue_the_purge_rolls_back(conn, env, monkeypatch):
    cid, _p = _voice(conn, env)

    def refuse(*a, **k):
        raise work.Refused("x")
    monkeypatch.setattr(chatstt, "enqueue_drop", refuse)
    assert _act(conn, env, "drop", cid)[0] == 500
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"]) == ("stt", "")


# ── 고치기(이슈 #20347) ──────────────────────────────────────────────────────

def test_edit_while_listening_turns_the_send_into_a_draft(conn, env):
    cid, end = _mid_listen(conn, env)
    stamp = _row(conn, cid)["updated"]
    before = sessionchat.links_stamp(conn, env.iid)
    assert _act(conn, env, "edit", cid) == (200, {"ok": True, "state": "stt", "then": "edit", "chat_id": cid})
    assert _row(conn, cid)["updated"] == stamp and sessionchat.links_stamp(conn, env.iid) != before     # 늦어짐을 재는 때는 그대로
    assert _act(conn, env, "edit", cid)[0] == 200                      # 두 번 눌러도 그대로
    end()
    assert (_row(conn, cid)["state"], _row(conn, cid)["text"]) == ("kept", SAID) and env.posts == []
    assert _act(conn, env, "edit", cid) == (200, {"ok": True, "state": "kept", "chat_id": cid})


def test_edit_with_the_text_ready_is_a_draft_at_once_and_goes_without_the_mark(conn, env):
    cid, p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    assert _act(conn, env, "edit", cid) == (200, {"ok": True, "state": "kept", "chat_id": cid})
    _run(env, p)                                                       # 먼저 넣은 일은 할 일이 없다
    assert env.posts == [] and _row(conn, cid)["stt_then"] == "edit"
    chatsched.fire_now(conn, env.iid, _row(conn, cid), env.deps(), now=sd.NOW, limit=lambda c, s, n: False)
    assert sessionchat.VOICE_MARK not in env.posts[0][1]


def test_edit_that_lost_to_the_send_is_late(conn, env):
    """보내기가 먼저 잡아 간 행이다 — 「고치기」는 늦은 조작이고 할 일도 안 바뀐다."""
    cid, p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    _run(env, p)
    code, obj = _act(conn, env, "edit", cid)
    assert (code, obj["late"]) == (409, "sent") and _row(conn, cid)["stt_then"] == "send" and len(env.posts) == 1


@pytest.mark.parametrize("how", ["drop", "failed"])
def test_edit_on_a_dropped_or_failed_message_is_late(conn, env, how):
    cid, p = _voice(conn, env)
    if how == "drop":
        _act(conn, env, "drop", cid)
    else:
        _run(env, p, Stt(exc=RuntimeError("x")))
    code, obj = _act(conn, env, "edit", cid)
    assert code == 409 and obj["late"] in ("stt", "failed") and _row(conn, cid)["stt_then"] == "send"


# ── 다시 ─────────────────────────────────────────────────────────────────────

def test_again_transcribes_the_same_row_or_says_the_sound_is_gone(conn, env):
    cid, p = _voice(conn, env)
    _run(env, p, Stt(exc=RuntimeError("x")))
    assert _act(conn, env, "again", cid, provider=Stt(up=False)) == (503, {"error": chatstt.NO_STT})
    code, obj = _act(conn, env, "again", cid)
    assert (code, obj) == (200, {"ok": True, "state": "stt", "chat_id": cid, "eta": 45})
    assert _act(conn, env, "again", cid)[1]["late"] == "stt"              # 두 기기가 눌러도 한 번
    _run(env, _jobs(conn)[-1]["payload"], Stt(exc=RuntimeError("x")))
    voicefile.remove(env.iid, cid)
    code, obj = _act(conn, env, "again", cid)
    assert (code, obj["code"]) == (409, "nosound")
    assert _act(conn, env, "delete", cid)[0] == 200


def test_unsent_text_without_a_session_is_shown_resent_without_listening_or_deleted(conn, env, monkeypatch):
    cid, p = _voice(conn, env, sid=sd.SID)
    with monkeypatch.context() as m:
        m.setattr(chatsched, "pick_sid", lambda *a, **k: ("", chatsched.GONE_SESSION))
        _run(env, p)
    r = _row(conn, cid)
    assert (r["state"], r["text"], r["sid"]) == ("failed", SAID, "") and env.notes == [(env.iid, cid, chatsched.GONE_SESSION)]
    assert [c["id"] for c in talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])["stt"]] == [cid]
    voicefile.remove(env.iid, cid)             # 글이 있으니 소리가 없어도 된다
    assert _act(conn, env, "again", cid) == (200, {"ok": True, "state": "stt", "chat_id": cid})
    stt = Stt()
    _run(env, _jobs(conn)[-1]["payload"], stt)
    assert stt.calls == [] and _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_unsent_text_can_be_deleted(conn, env, monkeypatch):
    cid, p = _voice(conn, env)
    monkeypatch.setattr(chatsched, "pick_sid", lambda *a, **k: ("", chatsched.NO_SESSION))
    _run(env, p)
    assert _act(conn, env, "delete", cid)[0] == 200 and _row(conn, cid) is None and voicefile.find(env.iid, cid) is None


def test_row_handed_to_a_session_is_an_ordinary_failed_message(conn, env):
    """들어갔는지 모르는 글 — 기계는 다시 안 보내고, 같은 행을 다시 세우거나 지우지도 않는다. 사람의 「다시 보내기」만 길이다."""
    def unsure(sock, text, **kw):
        env.posts.append((sock, text))
        raise peersock.Unsure("답이 안 왔다")
    cid, p = _voice(conn, env)
    _run(env, p, post=unsure)
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["sid"] == sd.SID and r["reason"].startswith(sessionchat.UNSURE_FAIL)
    assert len(_jobs(conn)) == 1 and len(env.notes) == 1 and len(env.posts) == 1
    assert _act(conn, env, "again", cid) == (409, {"error": chatstt.USE_RESEND, "code": "resend"})
    assert _act(conn, env, "delete", cid)[1]["late"] == "failed" and _row(conn, cid)
    assert [c["id"] for c in tracker.session_chats(conn, env.iid, sd.SID)] == [cid]
    assert talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])["stt"] == []


def test_resend_carries_the_voice_fields_the_mark_and_the_sound(conn, env):
    cid, p = _voice(conn, env)
    env.fail = 2
    _run(env, p)
    _run(env, _jobs(conn)[-1]["payload"])
    old = _row(conn, cid)
    assert old["state"] == "failed"
    code, obj = sessionacts.act(conn, env.iid, "resend", _form(sid=sd.SID, mid=old["mid"]), agents=sd.live(), agents_err="",
                                agents_all=lambda: ([], ""), registry=[sd.reg()], resume=env.resume, lookup=env.lookup,
                                post=env.post, now=sd.NOW)
    assert code == 200, obj
    new = _row(conn, obj["chat_id"])
    assert (new["voice_dur"], new["stt_then"], new["resend_of"], new["text"]) == (10, "send", cid, SAID)
    assert f"{sessionchat.VOICE_MARK}\n{SAID}" in env.posts[-1][1]
    assert chatstt.sound(conn, env.iid, new["id"]) == voicefile.find(env.iid, cid) is not None


# ── 기다림·한도·실패 ─────────────────────────────────────────────────────────

def test_first_socket_failure_retries_once_then_fails_with_one_alert(conn, env):
    cid, p = _voice(conn, env)
    env.fail = 2
    _run(env, p)
    r, job = _row(conn, cid), _jobs(conn)[-1]
    assert (r["state"], r["text"], r["sid"]) == ("stt", SAID, "") and env.notes == []
    assert job["payload"]["try"] == 2 and job["not_before"] == chatsched._iso(sd.NOW + 60)
    _run(env, job["payload"])
    assert _row(conn, cid)["state"] == "failed" and len(env.notes) == 1 and len(_jobs(conn)) == 2


def test_guard_refusal_twice_fails_on_the_chosen_session(conn, env):
    cid, p = _voice(conn, env)
    for n in (1, 2):
        _run(env, {**p, "try": n}, guard=lambda c, who, resume: "다른 세션이 산다")
    r = _row(conn, cid)
    assert (r["state"], r["sid"], r["reason"]) == ("failed", sd.SID, "다른 세션이 산다") and len(env.notes) == 1


def test_relay_waits_without_counting_then_gives_up_after_six_hours(conn, env, monkeypatch):
    cid, p = _voice(conn, env)
    monkeypatch.setattr(tracker, "relay_active", lambda c, i: True)
    _run(env, p)
    job = _jobs(conn)[-1]
    assert _row(conn, cid)["state"] == "stt" and job["payload"]["try"] == 1 and env.notes == []
    assert job["not_before"] == chatsched._iso(sd.NOW + 60)
    conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (chatsched._iso(sd.NOW - 6 * 3600 - 1), cid)); conn.commit()
    _run(env, job["payload"])
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["reason"].startswith(chatstt.WAIT_OVER) and len(env.notes) == 1


def test_limit_turns_it_into_a_held_schedule_that_still_carries_the_mark(conn, env):
    cid, p = _voice(conn, env)
    _run(env, p, limit=lambda c, s, n: True)
    r, (job,) = _row(conn, cid), _jobs(conn, "chat_sched")
    assert (r["state"], r["reason"], r["due"]) == ("sched", "limit", job["payload"]["due"])
    assert job["not_before"] == chatsched._iso(sd.NOW + 600)
    chatsched.run_sched(job["payload"], deps=env.deps(), limit=lambda c, s, n: False, now=sd.NOW + 601,
                        notify_fail=lambda *a: None)
    assert _row(conn, cid)["state"] == "sent" and sessionchat.VOICE_MARK in env.posts[0][1]


def test_closed_while_transcribing_fails_with_the_text_kept(conn, env):
    cid, p = _voice(conn, env)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (env.iid,)); conn.commit()
    _run(env, p)
    r = _row(conn, cid)
    assert (r["state"], r["reason"], r["text"]) == ("failed", chatsched.CLOSED, SAID) and len(env.notes) == 1
    assert _act(conn, env, "again", cid) == (409, {"error": chatsched.CLOSED})


def test_stopped_session_is_woken_and_a_later_failure_alerts(conn, env):
    env.live = False
    cid, p = _voice(conn, env)
    _run(env, p)
    assert _row(conn, cid)["state"] == "waking" and len(env.spawned) == 1
    job = sessionwake._jobs[sd.SID]["job"]
    assert sessionchat.VOICE_MARK in job["body"]
    tracker.set_session_chat_state(conn, cid, "failed", reason="이어 띄우기 실패", only_from="waking")
    job["on_done"]()
    assert env.notes == [(env.iid, cid, "이어 띄우기 실패")]


def test_row_queued_behind_a_wake_job_alerts_when_it_fails(conn, env, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title, kw["url"].split("/issues/")[1])))
    env.live = False
    _cid, p = _voice(conn, env)
    _run(env, p)
    cid, p2 = _voice(conn, env, once="c" * 16)
    _run(env, p2)
    r = _row(conn, cid)
    assert (r["state"], r["via"]) == ("held", "")
    tracker.set_session_chat_state(conn, cid, "failed", reason="세션이 사라졌다", only_from="held")
    sessionwake._sched_failed(conn, cid)
    assert sent == [("voice_fail", f"음성 메시지를 못 보냈다 — #{env.iid}", f"{env.iid}/talk#m-{r['mid']}")]
    again = tracker.add_session_chat(conn, env.iid, sd.SID, "c00again1", "socket", SAID, [], state="failed", resend_of=cid)
    sessionwake._sched_failed(conn, again)     # 사람이 다시 보낸 글은 화면이 알린다
    assert len(sent) == 1


def test_alert_titles_tell_listening_from_sending(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((title, kw["body"])))
    chatstt._notify(7, {"text": "", "mid": "c1"}, chatstt.SILENT)
    chatstt._notify(7, {"text": "안녕", "mid": "c1"}, "이슈가 닫혔다")
    chatstt._notify(7, {"text": "안녕", "mid": "c1"}, sessionchat.UNSURE_FAIL + ": x")
    assert [t for t, _b in sent] == ["음성 메시지를 못 받아썼다 — #7", "음성 메시지를 못 보냈다 — #7", "음성 메시지가 들어갔는지 모름 — #7"]
    assert sent[0][1] == chatstt.SILENT and sent[1][1] == "이슈가 닫혔다 · 「안녕」"


def test_kind_is_registered_everywhere():
    assert "chat_stt" in work.KINDS and work.PRIORITY["chat_stt"] == 0 and work._HANDLERS["chat_stt"]
    assert "voice_fail" in notify.KINDS and notify.lane_of("voice_fail") == "alert" and not notify.is_notice("voice_fail")
    assert notifications.KIND_LABEL["voice_fail"] == "음성 메시지 실패"


# ── 콘솔이 내려갔다 다시 뜰 때 ───────────────────────────────────────────────

def test_recover_queues_only_rows_without_an_open_job(conn, env):
    cid, p = _voice(conn, env)
    assert chatstt.recover(conn, now=sd.NOW) == 0                          # 줄에 선 일이 그대로 있다
    conn.execute("UPDATE work SET state='done' WHERE kind='chat_stt'"); conn.commit()     # 스레드를 띄우고 닫힌 뒤 내려갔다
    assert chatstt.recover(conn, now=sd.NOW) == 1 and chatstt.recover(conn, now=sd.NOW) == 0
    stt = Stt()
    _run(env, _jobs(conn)[-1]["payload"], stt)
    assert len(stt.calls) == 1 and _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_recover_after_the_text_stood_only_sends(conn, env):
    cid, _p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, 1.0)
    conn.execute("DELETE FROM work"); conn.commit()
    assert chatstt.recover(conn, now=sd.NOW) == 1
    stt = Stt()
    _run(env, _jobs(conn)[-1]["payload"], stt)
    assert stt.calls == [] and _row(conn, cid)["state"] == "sent"


def test_recover_queues_the_purge_of_a_dropped_row(conn, env):
    cid, _p = _voice(conn, env)
    _act(conn, env, "drop", cid)
    assert chatstt.recover(conn, now=sd.NOW) == 0
    conn.execute("DELETE FROM work"); conn.commit()
    assert chatstt.recover(conn, now=sd.NOW) == 1
    (job,) = _jobs(conn)
    _run(env, job["payload"])
    assert _row(conn, cid) is None


def test_stale_leased_job_comes_back(conn, env):
    _voice(conn, env)
    conn.execute("UPDATE work SET state='started', lease_until='2026-09-25T00:00:00'"); conn.commit()
    work._requeue_stale_stops(conn, "2026-09-25T20:31:00")
    assert _jobs(conn)[0]["state"] == "queued"


def test_a_broken_db_after_listening_queues_the_row_again(conn, env, monkeypatch):
    cid, p = _voice(conn, env)

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(tracker, "stt_done", locked)
        _run(env, p)
    assert _row(conn, cid)["state"] == "stt" and len(_jobs(conn)) == 2 and not chatstt._BUSY.locked()
    with monkeypatch.context() as m:
        m.setattr(tracker, "get", locked)
        tracker.stt_done(conn, cid, SAID, 1.0)
        _val, state, res = _run(env, p)
    assert (state, res["retry_sec"]) == ("held", 60)
    _run(env, p)
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def _promote(conn, old, *, copy=True):
    """진짜 올리기 몸통으로 봉하고 세션을 새 번호에 붙인다 → 새 번호. `copy=False` 면 새 이슈의 사본이 아직 안 들어온 때다."""
    new = 1_000_000 + old
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    teampromote.rebind_after_promote(conn, old, new)
    if copy:
        _copy(conn, new)
    return new


def _copy(conn, new):
    conn.execute("INSERT INTO issue(id, title, state, created, updated) VALUES(?, '팀 이슈', 'doing', '', '')", (new,))
    conn.commit()


def test_issue_promoted_while_listening_is_sent_on_the_new_number(conn, env):
    """받아쓰는 사이 이슈를 팀으로 올렸다 — 옛 번호는 닫혔고 세션은 새 번호에 붙어 있다. 소리는 옛 번호 폴더에 남아 있다."""
    cid, p = _voice(conn, env)
    new = _promote(conn, env.iid)
    _run(env, p)
    r = _row(conn, cid)
    assert (r["state"], r["issue_id"]) == ("sent", new) and len(env.posts) == 1 and f"#{new}" in env.posts[0][1]
    assert env.notes == [] and chatstt.sound(conn, new, cid) == chatstt.sound(conn, env.iid, cid) != None  # noqa: E711


def test_promoted_issue_waits_for_its_copy_to_arrive(conn, env):
    cid, p = _voice(conn, env)
    new = _promote(conn, env.iid, copy=False)
    _run(env, p)
    r, job = _row(conn, cid), _jobs(conn)[-1]
    assert (r["state"], r["issue_id"], r["text"]) == ("stt", env.iid, SAID) and env.posts == env.notes == []
    assert job["not_before"] == chatsched._iso(sd.NOW + 60) and job["payload"]["try"] == 1
    _copy(conn, new)
    _run(env, job["payload"])
    assert _row(conn, cid)["state"] == "sent" and len(env.posts) == 1


def test_failed_listening_on_a_promoted_issue_can_be_retried_from_either_number(conn, env):
    cid, p = _voice(conn, env)
    new = _promote(conn, env.iid)
    _run(env, p, Stt(exc=RuntimeError("탈")))
    r = _row(conn, cid)
    assert (r["state"], r["issue_id"]) == ("failed", new) and env.notes[0][0] == new
    code, _obj = chatstt.act(conn, env.iid, "voice/again", _form(id=str(cid)), provider=Stt(), now=sd.NOW)
    assert code == 200 and _row(conn, cid)["state"] == "stt"


def test_sweep_picks_up_a_row_that_lost_its_job(conn, env):
    """DB 가 이어서 잠겨 일을 못 넣은 행은 콘솔이 다시 뜨기를 기다리지 않는다. 올리는 중(막 선 행)과 스레드가 맡은 행은 안 건드린다."""
    cid, _p = _voice(conn, env)
    conn.execute("DELETE FROM work"); conn.commit()
    assert chatstt.sweep(conn) == 0
    conn.execute("UPDATE issue_session_chat SET updated=? WHERE id=?", (chatsched._iso(time.time() - 61), cid)); conn.commit()
    chatstt._NOW["cid"] = cid
    try:
        assert chatstt.sweep(conn) == 0
    finally:
        chatstt._NOW["cid"] = None
    assert chatstt.sweep(conn) == 1 and chatstt.sweep(conn) == 0


def test_console_queue_loop_sweeps(monkeypatch):
    import console
    seen, turns = [], []

    def wait(_s):
        turns.append(1)
        if len(turns) > 1:
            raise SystemExit
    monkeypatch.setattr(chatstt, "sweep", lambda conn: seen.append(1))
    with pytest.raises(SystemExit):
        console._local_queue_loop(wait=wait, interval=0)
    assert seen == [1]


def test_ratio_is_the_inverse_of_the_estimate(conn, env):
    """고정비 15초를 뺀 배율이다 — 10초 녹음이 45초 걸렸으면 3.0 이고, 그 배율의 2분 예상은 6분 남짓이다(뺀 적 없으면 9분 남짓)."""
    assert chatstt._ratio(45, 10) == 3.0 and chatstt._ratio(14.6, 10) == 0.1
    cid, _p = _voice(conn, env)
    tracker.stt_done(conn, cid, SAID, chatstt._ratio(45, 10))
    assert (chatstt.eta(conn, 10), chatstt.eta(conn, 120)) == (45, 375)


def test_sound_is_only_for_voice_rows_of_the_same_talk(conn, env):
    cid, _p = _voice(conn, env)
    other = tracker.create(conn, "남의 이슈", size="S")
    plain = tracker.add_session_chat(conn, env.iid, "", "c00plain1", "socket", "글", [])
    voicefile.save(env.iid, plain, WEBM)
    assert os.path.exists(chatstt.sound(conn, env.iid, cid))
    assert chatstt.sound(conn, other, cid) is None and chatstt.sound(conn, env.iid, plain) is None
    assert chatstt.sound(conn, env.iid, 99999) is None


def test_old_voice_row_does_not_search_every_folder_for_its_sound(conn, env, monkeypatch):
    """보존 상한을 한참 넘긴 행은 소리가 있을 수 없다 — 흐름을 그릴 때마다 모든 이슈 폴더를 훑지 않는다."""
    cid, _p = _voice(conn, env)
    old = datetime.datetime.now().astimezone() - datetime.timedelta(days=voicefile.HARD_DAYS + 3)
    conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (old.isoformat(timespec="seconds"), cid))
    monkeypatch.setattr(voicefile, "find", lambda *a: pytest.fail("찾았다"))
    assert chatstt.sound(conn, env.iid, cid) is None
    assert voicefile.may_have("때가 아니다") and voicefile.may_have(None)
