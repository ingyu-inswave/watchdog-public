"""보낸 글의 취소·멈춤·다시 쓰기(이슈 #20705) — `sentact.act` 와 `swap` 칸, 멈춘 뒤 다음 글의 길.

지키는 것: 세션에 간 글을 「취소했다」고 답하지 않는다 · 겨루면 하나만 이기고 진 쪽은 멈춤이나 빼기가 된다 · 글과 첨부가 사라지거나 두
번 가지 않는다 · 멈춘 턴이 안 끝났으면 다음 글이 앞 일을 되살리지 않는다 · 두 번 눌러도 한 번이다."""
import os
import sqlite3

import pytest

import chathold
import chatsched
import driver
import issue_file
import peersock
import sentact
import sessguard
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker
import transcript
import transcript_data as td
from test_chathold import DUE, Env, _row
from transcript_data import T

MK = "[관제소 이슈 #7 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]\n\n{text}"
A = "다음은 뭐하지?"


@pytest.fixture(autouse=True)
def _kst(monkeypatch):
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    with sd.pinned_tz("Asia/Seoul"):
        yield


class SockEnv(Env):
    """소켓 파일이 진짜 있는 자리 — 패널 조작의 보내기는 파일이 있는지 스스로 본다."""

    def lookup(self, sid):
        got, sock = super().lookup(sid), self.tmp / "live.sock"
        sock.write_text("")
        return got and {**got, "sock": str(sock)}


@pytest.fixture
def env(tmp_path):
    return SockEnv(tmp_path, up={sd.SID: "busy"})


@pytest.fixture
def iid(conn, tmp_path, monkeypatch):
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("시작", "p0", ts=T(0)), td.turn_end(ts=T(1))])
    monkeypatch.setattr(sessguard, "registry_rows", lambda **kw: [])
    return sd.issue_with_session(conn)


def _cap():
    os.makedirs(f"{sessionctl.root()}/{sd.SID}", exist_ok=True)
    with open(f"{sessionctl.root()}/{sd.SID}/cap", "w") as f:
        f.write("1")


def _record(tmp_path, monkeypatch, *rows):
    """`p0` 턴이 끝난 뒤의 기록."""
    return sd.rows_file(tmp_path, monkeypatch, [td.turn_user("시작", "p0", ts=T(0)), td.turn_end(ts=T(1)), *rows])


def _opens(mid, text=A, pid="p1", at=2):
    return td.peer_turn(MK.format(mid=mid, text=text), pid, ts=T(at))


def _sent(conn, iid, text=A, mid="c0000000a", **kw):
    """세션에 넘어간 글 한 행 → 행."""
    return _row(conn, tracker.add_session_chat(conn, iid, sd.SID, mid, "socket", text, kw.pop("fids", []), **kw))


def _act(env, conn, iid, op, mid="", registry=0, **form):
    fields = {k: [v] for k, v in {**({"mid": mid} if mid else {}), **form}.items()}
    if "/" not in op or op == "stop/cancel":
        fields["sid"] = [sd.SID]
    return sessionacts.act(conn, iid, op, fields, agents=sd.live(), agents_err="", agents_all=env.agents_all,
                           registry=env.deps().registry if registry == 0 else registry, resume=env.resume, lookup=env.lookup,
                           post=env.post, now=sd.NOW)


def _undo(env, conn, iid, mid, **form):
    code, obj = _act(env, conn, iid, "mine/undo", mid, **form)
    assert code == 200, obj
    return obj


def _drops(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE via='drop' ORDER BY id")]


def _solo(conn, iid, tmp_path, monkeypatch, *more, **kw):
    _cap()
    a = _sent(conn, iid, **kw)
    _record(tmp_path, monkeypatch, _opens(a["mid"]), *more)
    return a


def _past_the_message():
    """글이 선 때보다 뒤인 긴 답들 — 읽은 창이 글보다 뒤에서 시작해, 그 글을 못 찾아도 「아직 안 읽었다」로 믿지 못한다. 글의 `created` 는
    진짜 시계로 찍히므로 답의 시각도 거기서 센다(날짜를 박으면 그날이 지나며 진다)."""
    import datetime
    at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)
    return [td.answer("가" * 900, ts=at.strftime("%Y-%m-%dT%H:%M:%S.000Z")) for _ in range(9)]


def _shared(conn, iid, tmp_path, monkeypatch):
    """세션이 읽었는데 안 읽힌 다른 글이 뒤에 있다 — 이 글만의 일이 아니다."""
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _sent(conn, iid, "다른 글", "c0000000b")
    return a


# ── 취소 ──────────────────────────────────────────────────────────────────────

def test_cancel_before_handover_never_posts(conn, env, iid):
    mid = env.send(conn, iid, A)[1]["mid"]
    got = _undo(env, conn, iid, mid)
    assert got == {"ok": True, "did": "cancel", "late": "", "text": A, "files": [], "swap": ""}
    assert env.tick() == 0 and env.posts == []
    assert _undo(env, conn, iid, mid)["did"] == "cancel"                 # 두 기기가 눌러도 같다 — 글을 다시 돌려준다
    assert _undo(env, conn, iid, mid)["text"] == A and _drops(conn) == [] and sessionctl.marker(sd.SID) is None


@pytest.mark.parametrize("state", ["after", "held"])
def test_waiting_messages_are_cancelled(conn, env, iid, state):
    a = _sent(conn, iid, state=state)
    assert _undo(env, conn, iid, a["mid"])["did"] == "cancel" and _row(conn, a["id"])["state"] == "withdrawn"


def test_parked_message_is_cancelled_but_one_from_the_old_queue_is_not(conn, env, iid):
    gap = tracker.park_chat(conn, iid, "c0000000c", "틈 글", [], kind="gap")
    old = tracker.park_chat(conn, iid, "c0000000d", "옛 세션 큐의 글", [], kind="queue")
    assert _undo(env, conn, iid, "c0000000c")["did"] == "cancel" and _row(conn, gap)["state"] == "withdrawn"
    code, obj = _act(env, conn, iid, "mine/undo", "c0000000d")           # 옛 세션이 살아 있으면 아직 읽을 수 있다
    assert code == 409 and "error" in obj and _row(conn, old)["state"] == "held"
    env.up = {}
    assert _undo(env, conn, iid, "c0000000d")["did"] == "cancel"


def test_unknown_card_answer_drop_and_drafts_are_404(conn, env, iid):
    card = _sent(conn, iid, "질문 카드 「가」에 대한 사용자 답:\n- 나 → 다", "c0000000c")
    drop = _sent(conn, iid, "빼라", "c0000000d", via="drop")
    kept = _sent(conn, iid, "임시", "c0000000e", state="kept")
    other = sd.issue_with_session(conn, claude_sid=sd.SID2, bg="bbbb1111")
    a = _sent(conn, iid)
    for op in ("mine/undo", "mine/take"):
        for i, mid in ((iid, card["mid"]), (iid, drop["mid"]), (iid, kept["mid"]), (iid, "c99999999"), (iid, ""), (other, a["mid"])):
            assert _act(env, conn, i, op, mid) == (404, {"error": sentact.NO_ROW})
    assert env.posts == [] and _row(conn, kept["id"])["state"] == "kept"


def test_temp_message_is_refused_unchanged(conn, env, iid):
    a = _sent(conn, iid, state="temp")
    for op in ("mine/undo", "mine/take"):
        code, obj = _act(env, conn, iid, op, a["mid"])
        assert code == 409 and "임시 조수" in obj["error"] and _row(conn, a["id"])["state"] == "temp"


# ── 늦은 취소 ─────────────────────────────────────────────────────────────────

def _lose(monkeypatch, conn, env):
    """취소의 한 문장 바로 앞에서 타이머가 글을 넘긴다."""
    real, once = tracker.set_session_chat_state, []

    def race(c, cid, state, **kw):
        if state == "withdrawn" and not once:
            once.append(1)
            assert chathold.flush(conn, _row(conn, cid)["issue_id"], deps=env.deps(), now=DUE) == 1
        return real(c, cid, state, **kw)
    monkeypatch.setattr(tracker, "set_session_chat_state", race)


def test_late_cancel_becomes_stop(conn, env, iid, tmp_path, monkeypatch):
    _cap()
    cid = env.send(conn, iid, A)[1]["chat_id"]
    mid = _row(conn, cid)["mid"]
    _record(tmp_path, monkeypatch, _opens(mid))
    _lose(monkeypatch, conn, env)
    got = _undo(env, conn, iid, mid)
    assert (got["did"], got["late"]) == ("stop", "read") and len(env.posts) == 1
    assert (_row(conn, cid)["state"], _row(conn, cid)["fate"]) == ("sent", "stop") and sessionctl.marker(sd.SID)


def test_late_cancel_with_other_work_becomes_drop(conn, env, iid, monkeypatch):
    _cap()
    cid = env.send(conn, iid, A)[1]["chat_id"]
    _lose(monkeypatch, conn, env)
    got = _undo(env, conn, iid, _row(conn, cid)["mid"])                  # 넘어갔는데 아직 안 읽었다
    assert (got["did"], got["late"]) == ("drop", "read") and _row(conn, cid)["fate"] == "drop"
    assert len(env.posts) == 2 and env.said()[1] == f"「{A}」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다."
    assert sessionctl.marker(sd.SID) is None


def test_what_the_screen_showed_makes_it_late(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"], saw="undo")["late"] == "read"


# ── 멈춤과 빼기 ───────────────────────────────────────────────────────────────

def test_stop_solo(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["late"], got["swap"]) == ("stop", "", "")
    m = sessionctl.marker(sd.SID)
    assert m and _row(conn, a["id"])["fate"] == "stop" and env.posts == []
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"              # 두 번 눌러도 요청은 하나다
    assert sessionctl.marker(sd.SID) == m and len(tracker.session_ctls(conn, sd.SID)) == 1


def test_a_stop_that_may_stand_is_not_followed_by_a_drop(conn, env, iid, tmp_path, monkeypatch):
    """멈춤이 걸렸는지 모르면(다른 PC, 이슈 #20676) 그렇게 말한다 — 빼라는 글을 또 보내거나 새 번호로 또 멈추지 않는다."""
    a = _shared(conn, iid, tmp_path, monkeypatch)

    def press(sid):
        raise sessionctl.Stuck(sessionctl.STOP_UNSURE)
    monkeypatch.setattr(sessionctl, "press", press)
    monkeypatch.setattr(sessionctl, "stop", lambda *a, **k: pytest.fail("또 멈췄다"))
    assert _act(env, conn, iid, "mine/undo", a["mid"]) == (502, {"error": sessionctl.STOP_UNSURE})
    assert _drops(conn) == [] and _row(conn, a["id"])["fate"] == ""


def test_a_stopped_turn_answers_stop_again(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _undo(env, conn, iid, a["mid"])
    rid = sessionctl.marker(sd.SID)["id"]
    _record(tmp_path, monkeypatch, _opens(a["mid"]),
            {"type": "attachment", "timestamp": T(3), "attachment": {"type": "hook_stopped_continuation",
                                                                     "message": f"[관제소 멈춤 {rid}] x"}}, td.turn_end(ts=T(4)))
    env.up[sd.SID] = "idle"
    assert (lambda g: (g["did"], g["late"]))(_undo(env, conn, iid, a["mid"])) == ("stop", "")
    assert _act(env, conn, iid, "mine/take", a["mid"])[1]["swap"] == a["mid"]      # 답이 안 끝난 글이다


def test_drop_keeps_turn_running(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"
    drop, = _drops(conn)
    assert (drop["state"], drop["text"]) == ("sent", f"「{A}」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다.")
    assert (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("drop", drop["id"])
    assert sessionctl.marker(sd.SID) is None and tracker.session_ctls(conn, sd.SID) == []
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop" and len(env.posts) == 1       # 빼라는 글도 한 번만


def test_drop_overtakes_a_held_message(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.send(conn, iid, "뒤에 보낸 글")
    _undo(env, conn, iid, a["mid"])
    assert len(env.posts) == 1 and "잘못 보냈다" in env.said()[0]
    assert env.tick() == 1 and env.said()[1] == "뒤에 보낸 글"


def test_drop_that_cannot_be_posted_leaves_the_fate_empty(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    code, obj = _act(env, conn, iid, "mine/undo", a["mid"])
    assert code == 502 and obj["error"] and "did" not in obj and _row(conn, a["id"])["fate"] == ""
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"              # 다시 누르면 간다


def test_drop_names_the_file_and_cuts_at_sixty(conn, env, iid):
    fid = issue_file.save(conn, iid, "그림.png", sd.PNG)
    a = _sent(conn, iid, "", fids=[fid])
    assert sentact.drop_text(conn, iid, a).startswith("「그림.png」는 잘못 보냈다.")
    b = _sent(conn, iid, "가" * 59 + "\n나다라", "c0000000b")
    assert sentact.drop_text(conn, iid, b).startswith("「" + "가" * 59 + "」는")


def test_waiting_drop_goes_first_and_keeps_the_stop(conn, env, iid):
    """멈춤이 선 사이에 선 빼라는 글 — 먼저 건 글과 들고 있는 글을 앞지르고, 넣어도 멈춤을 풀지 않는다."""
    _cap()
    older = env.send(conn, iid, "먼저 건 글", when="after")[1]["chat_id"]
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=[], path="")[1]["ok"]
    code, obj = env.send(conn, iid, "빼라는 글", hold=0.0, via="drop")
    assert (code, obj["state"]) == (200, "after") and _row(conn, obj["chat_id"])["via"] == "drop"
    env.send(conn, iid, "들고 있는 글")
    env.up[sd.SID] = "idle"
    sock = env.tmp / "s"
    sock.write_text("")
    reg = lambda broken=None: [{**sd.reg(status="idle"), "sock": str(sock)}]            # noqa: E731
    job = _after_job(conn, obj["chat_id"])
    assert sessionchat.run_after(job, registry=reg, post=env.post)[2].get("sent") and env.said() == ["빼라는 글"]
    assert sessionctl.marker(sd.SID) and _row(conn, older)["state"] == "after"


def _after_job(conn, cid):
    import json
    return json.loads(conn.execute("SELECT payload FROM work WHERE kind='chat_after' AND json_extract(payload,'$.chat_id')=?",
                                   (cid,)).fetchone()[0])


def test_all_withdraws_waiting_drop(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    drop = _sent(conn, iid, "빼라", "c0000000d", state="after", via="drop")
    old = _sent(conn, iid, "예전 글", "c0000000e")
    tracker.set_session_chat_fate(conn, old["id"], "drop", drop["id"])
    got = _undo(env, conn, iid, a["mid"], how="all")
    assert got["did"] == "stop" and sessionctl.marker(sd.SID)
    assert _row(conn, drop["id"])["state"] == "withdrawn" and _row(conn, old["id"])["fate"] == "stop"
    assert _row(conn, a["id"])["fate"] == "stop" and env.posts == []


def test_all_from_an_answered_message_stops_the_running_turn(conn, env, iid, tmp_path, monkeypatch):
    _cap()
    a, b = _sent(conn, iid), _sent(conn, iid, "지금 도는 글", "c0000000b")
    _record(tmp_path, monkeypatch, _opens(a["mid"]), td.turn_end(ts=T(3)), _opens(b["mid"], pid="p2", at=4))
    assert _undo(env, conn, iid, a["mid"], how="all")["did"] == "stop"
    assert (_row(conn, a["id"])["fate"], _row(conn, b["id"])["fate"]) == ("", "stop")


def test_all_does_not_cancel_a_message_that_was_not_sent(conn, env, iid, tmp_path, monkeypatch):
    _solo(conn, iid, tmp_path, monkeypatch)
    cid = env.send(conn, iid, "아직 안 보낸 글")[1]["chat_id"]
    assert _undo(env, conn, iid, _row(conn, cid)["mid"], how="all")["did"] == "stop" and _row(conn, cid)["state"] == "hold"


def test_answered_is_late(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch, td.answer("했다", ts=T(3)), td.turn_end(ts=T(4)))
    env.up[sd.SID] = "idle"
    got = _undo(env, conn, iid, a["mid"])
    assert (got["did"], got["late"], got["text"]) == ("", "answered", A)
    assert _row(conn, a["id"])["fate"] == "" and env.posts == [] and sessionctl.marker(sd.SID) is None


def test_other_driver_uses_interrupt(conn, env, iid, tmp_path, monkeypatch):
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    cut = []

    class Other:
        def interrupt(self, bg):
            cut.append(bg)
            return True, ""
    monkeypatch.setattr(driver, "owner", lambda sid: Other())
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop" and cut == [sd.BG]
    assert sessionctl.marker(sd.SID) is None and _row(conn, a["id"])["fate"] == "stop"


def test_no_gate_reports_cannot_stop(conn, env, iid, tmp_path, monkeypatch):
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    assert _act(env, conn, iid, "mine/undo", a["mid"]) == (409, {"error": sentact.NO_STOP, "nogate": True})
    assert _row(conn, a["id"])["fate"] == "" and env.posts == []
    code, got = _act(env, conn, iid, "mine/take", a["mid"])              # 다시 쓰기는 글을 돌려주고 새 글이 대신한다
    assert (code, got["did"], got["text"], got["swap"]) == (200, "copy", A, a["mid"])


def test_a_waiting_session_gets_the_drop(conn, env, iid, tmp_path, monkeypatch):
    """질문 카드를 띄운 세션에는 멈춤이 안 선다(`sessionctl.stop`) — 멈췄다고 하지 않고 빼라고 보낸다."""
    a = _solo(conn, iid, tmp_path, monkeypatch)
    env.up[sd.SID] = "waiting"
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop" and _row(conn, a["id"])["fate"] == "drop"


def test_registry_unread_makes_no_judgement(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    assert _act(env, conn, iid, "mine/undo", a["mid"], registry=None)[0] == 502 and _row(conn, a["id"])["fate"] == ""


def test_a_long_turn_is_read_back_to_the_message(conn, env, iid, tmp_path, monkeypatch):
    _solo(conn, iid, tmp_path, monkeypatch, *[td.answer("가" * 9000, ts=T(3)) for _ in range(30)])
    conn.execute("UPDATE issue_session_chat SET created='2026-09-30T11:20:00'")
    conn.commit()
    path = transcript.path_for(sd.SID)
    assert transcript.read_mids(transcript.tail_rows(path)) == set()     # 보통 읽는 꼬리에는 없다
    assert _undo(env, conn, iid, "c0000000a")["did"] == "stop"


def test_a_message_beyond_the_bound_is_not_called_solo(conn, env, iid, tmp_path, monkeypatch):
    monkeypatch.setattr(sentact, "REACH", (4096,))
    a = _solo(conn, iid, tmp_path, monkeypatch, *_past_the_message())
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"


# ── 다시 쓰기와 대신 ──────────────────────────────────────────────────────────

def test_take_returns_files_and_swap(conn, env, iid, tmp_path, monkeypatch):
    fids = [issue_file.save(conn, iid, n, sd.PNG) for n in ("a.png", "b.png")]
    a = _solo(conn, iid, tmp_path, monkeypatch, fids=fids)
    code, got = _act(env, conn, iid, "mine/take", a["mid"])
    assert (code, got["did"], got["swap"]) == (200, "stop", a["mid"])
    assert got["files"] == [{"id": fids[0], "name": "a.png", "img": True}, {"id": fids[1], "name": "b.png", "img": True}]


def test_cancelled_files_can_be_sent_again(conn, env, iid):
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    form = {"sid": [sd.SID], "text": [A], "fids": [str(fid)]}
    kw = dict(agents=sd.live(), agents_err="", agents_all=env.agents_all, resume=env.resume, lookup=env.lookup, post=env.post,
              sock_exists=lambda p: True, now=sd.NOW, registry=lambda: env.deps().registry)
    mid = sessionchat.send(conn, iid, form, [], hold=5.0, **kw)[1]["mid"]
    got = _undo(env, conn, iid, mid)
    assert [f["id"] for f in got["files"]] == [fid] and os.path.exists(issue_file.path_for(iid, fid))
    form["fids"] = [",".join(str(f["id"]) for f in got["files"])]
    assert sessionchat.send(conn, iid, form, [], **kw)[1]["state"] == "sent" and "a.png" in env.posts[0][1]


def test_take_of_other_states(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    got = _act(env, conn, iid, "mine/take", a["mid"])[1]                  # 다른 일과 함께 — 세우지 않고 새 글이 대신한다
    assert (got["did"], got["swap"]) == ("copy", a["mid"]) and env.posts == [] and _row(conn, a["id"])["fate"] == ""
    lost = _sent(conn, iid, "못 간 글", "c0000000f", state="failed", reason="세션이 꺼졌다")
    got = _act(env, conn, iid, "mine/take", lost["mid"])[1]
    assert (got["did"], got["text"], got["swap"]) == ("copy", "못 간 글", "")
    _record(tmp_path, monkeypatch, _opens(a["mid"]), td.turn_end(ts=T(4)))
    assert _act(env, conn, iid, "mine/take", a["mid"])[1]["swap"] == ""   # 답한 글은 베끼기만
    assert _act(env, conn, iid, "mine/take", env.send(conn, iid, "든 글")[1]["mid"])[1]["did"] == "cancel"


def test_swap_line_exact(conn, env, iid):
    a = _sent(conn, iid, "가" * 70)
    obj = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]
    new = _row(conn, obj["chat_id"])
    assert new["text"] == "「" + "가" * 60 + "」 대신 이 글을 따른다.\n\n고친 글" and new["text"] in env.posts[0][1]
    assert (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("swap", new["id"])


@pytest.mark.parametrize("form,state", [({"when": "sched", "due": "2026-09-26T09:00"}, "sched"), ({"when": "kept"}, "kept"),
                                        ({"when": "after"}, "after"), ({}, "hold")])
def test_swap_survives_schedule(conn, env, iid, form, state):
    a = _sent(conn, iid)
    obj = env.send(conn, iid, "고친 글", swap=a["mid"], **form)[1]
    new = _row(conn, obj["chat_id"])
    assert (new["state"], new["text"]) == (state, f"「{A}」 대신 이 글을 따른다.\n\n고친 글")
    assert _row(conn, a["id"])["fate_row"] == new["id"]


def test_swap_is_ignored_when_the_session_does_not_know_the_old_message(conn, env, iid):
    gone = _sent(conn, iid, state="withdrawn")
    for mid in (gone["mid"], "c99999999"):
        obj = env.send(conn, iid, "고친 글", hold=0.0, swap=mid)[1]
        assert _row(conn, obj["chat_id"])["text"] == "고친 글"
    assert _row(conn, gone["id"])["fate"] == ""


def test_swap_limits_count_only_what_the_person_wrote(conn, env, iid):
    a = _sent(conn, iid)
    assert env.send(conn, iid, "가" * sessionchat.TEXT_MAX, hold=0.0, swap=a["mid"])[0] == 200
    code, obj = env.send(conn, iid, "가" * (sessionchat.TEXT_MAX + 1), hold=0.0, swap=a["mid"])
    assert code == 400 and "8,000자" in obj["error"]
    assert env.send(conn, iid, "", hold=0.0, swap=a["mid"])[0] == 400       # 대신 줄만으로는 글이 아니다


def test_cancelling_the_rewrite_gives_back_only_my_words_and_the_link(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _act(env, conn, iid, "mine/take", a["mid"])
    mid = env.send(conn, iid, "고친 글", swap=a["mid"])[1]["mid"]
    assert _row(conn, a["id"])["fate"] == "swap"
    for _ in range(2):
        got = _undo(env, conn, iid, mid)
        assert (got["did"], got["text"], got["swap"]) == ("cancel", "고친 글", a["mid"])
        assert (_row(conn, a["id"])["fate"], _row(conn, a["id"])["fate_row"]) == ("stop", None)     # 앞 글은 멈춘 글로 돌아온다


# ── 멈춘 뒤의 다음 글 ─────────────────────────────────────────────────────────

def _stopped(env, conn, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    return a


@pytest.mark.parametrize("hold", [0.0, 5.0])
def test_next_message_after_stop_waits_for_turn_end(conn, env, iid, tmp_path, monkeypatch, hold):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    obj = env.send(conn, iid, "고친 글", hold=hold, swap=a["mid"])[1]
    if hold:
        assert obj["state"] == "hold" and env.tick() == 1
    row = _row(conn, obj["chat_id"])
    assert row["state"] == "after" and env.posts == [] and sessionctl.marker(sd.SID)      # 앞 일은 되살아나지 않는다
    assert row["id"] in chathold._watching
    env.up[sd.SID] = "idle"
    sock = env.tmp / "s"
    sock.write_text("")
    reg = lambda broken=None: [{**sd.reg(status="idle"), "sock": str(sock)}]            # noqa: E731
    assert sessionchat.run_after(_after_job(conn, row["id"]), registry=reg, post=env.post)[2].get("sent")
    assert env.said() == ["고친 글"] and sessionctl.marker(sd.SID) is None


@pytest.mark.parametrize("hold", [0.0, 5.0])
def test_explicit_now_still_releases(conn, env, iid, tmp_path, monkeypatch, hold):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    env.send(conn, iid, "지금 끼운다", hold=hold, when="now")
    if hold:
        assert env.tick() == 1
    assert env.said() == ["지금 끼운다"] and sessionctl.marker(sd.SID) is None
    assert _row(conn, a["id"])["fate"] == ""                              # 멈춤이 풀렸다 — 끝에 「멈춤은 늦었다」로 서지 않게


def test_resend_card_answer_and_draft_wait_too(conn, env, iid, tmp_path, monkeypatch):
    _stopped(env, conn, iid, tmp_path, monkeypatch)
    lost = _sent(conn, iid, "못 간 글", "c0000000f", state="failed", reason="세션이 꺼졌다")
    assert _act(env, conn, iid, "resend", lost["mid"], sid=sd.SID)[1]["state"] == "after"
    kept = _sent(conn, iid, "임시", "c0000000e", state="kept")
    code, obj = chatsched.fire_now(conn, iid, kept, env.deps(), now=sd.NOW, limit=lambda *a: False)
    assert (code, obj["state"]) == (200, "after") and _row(conn, kept["id"])["state"] == "after"
    assert env.posts == [] and sessionctl.marker(sd.SID)


def test_stop_cancel_clears_the_fate_while_the_turn_runs(conn, env, iid, tmp_path, monkeypatch):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True}) and _row(conn, a["id"])["fate"] == ""
    _undo(env, conn, iid, a["mid"])
    _record(tmp_path, monkeypatch, _opens(a["mid"]), td.turn_end(ts=T(4)))
    _act(env, conn, iid, "stop/cancel")
    assert _row(conn, a["id"])["fate"] == "stop"                          # 이미 끝난 턴은 그대로 둔다


# ── 깨우는 중의 멈춤 ──────────────────────────────────────────────────────────

class _Wake:
    """깨우기 일 하나를 같은 스레드에서 — `step` 은 기록을 읽는 차례마다 부른다."""

    def __init__(self, env, conn, iid, cid):
        self.env, self.conn, self.t = env, conn, 0.0
        r = _row(conn, cid)
        self.job = {"iid": iid, "sid": sd.SID, "chat_id": cid, "mid": r["mid"], "body": "본문", "cwd": "/tmp",
                    "path": transcript.path_for(sd.SID), "on_done": None}
        assert sessionchat._claim_wake(sd.SID)
        sessionwake.start(self.job, spawn=lambda fn: None)

    def run(self, step=lambda n: None, *, registry=None, grows=False, job_state=lambda i: None):
        """`grows` 면 기록이 자란 것으로 뜬 것을 안다 — 등록부에는 없을 수 있다."""
        n, size = [0], iter(range(10 ** 6))

        def read(path):
            n[0] += 1
            step(n[0])
            return transcript.tail_rows(path)

        def sleep(s):
            self.t += s
        sessionwake.run(self.job, resume=lambda *a: (True, "woke"), registry=registry or (lambda: self.env.deps().registry),
                        size_of=lambda p: next(size) if grows else 0, job_state=job_state, read_rows=read, lookup=self.env.lookup, post=self.env.post,
                        connect=tracker.connect, sleep=sleep, clock=lambda: self.t)


@pytest.fixture
def wake(conn, env, iid):
    _cap()
    a = _row(conn, tracker.add_session_chat(conn, iid, sd.SID, "c0000000a", "resume", A, [], state="waking"))
    return a, _Wake(env, conn, iid, a["id"])


def test_wake_stop_fires_on_first_read(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    assert _row(conn, a["id"])["fate"] == "stop" and sessionctl.marker(sd.SID) is None     # 읽히기 전에 걸면 깨운 글이 푼다

    def step(n):
        if n == 3:
            assert sessionctl.marker(sd.SID) is None
            _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run(step)
    assert sessionctl.marker(sd.SID) and _row(conn, a["id"])["fate"] == "stop"


def test_wake_stop_fires_after_the_text_was_rewritten(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    assert _act(env, conn, iid, "mine/take", a["mid"])[1]["swap"] == a["mid"]
    cid = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]["chat_id"]
    assert (_row(conn, cid)["state"], _row(conn, a["id"])["fate"]) == ("held", "swap")
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run()
    assert sessionctl.marker(sd.SID) and _row(conn, cid)["state"] == "after" and env.posts == []


def test_wake_stop_can_be_undone(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True}) and _row(conn, a["id"])["fate"] == ""
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run()
    assert sessionctl.marker(sd.SID) is None


def test_held_behind_stopped_wake_becomes_after(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    cid = env.send(conn, iid, "다음 글", hold=0.0)[1]["chat_id"]
    held = env.send(conn, iid, "5초 든 글")[1]["chat_id"]
    assert env.tick() == 1 and [_row(conn, c)["state"] for c in (cid, held)] == ["held", "held"]
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run()
    assert [_row(conn, c)["state"] for c in (cid, held)] == ["after", "after"] and env.posts == []
    assert sessionctl.marker(sd.SID) and _after_job(conn, cid)["body"] and {cid, held} <= set(chathold._watching)


def test_wake_stop_that_cannot_stand_gives_the_picture_back(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    os.unlink(f"{sessionctl.root()}/{sd.SID}/cap")
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run()
    assert sessionctl.marker(sd.SID) is None and _row(conn, a["id"])["fate"] == ""      # 멈추는 중이라고 계속 말하지 않는다


def test_wake_stop_after_the_first_read_goes_straight_to_the_gate(conn, env, iid, wake, tmp_path, monkeypatch):
    """일이 첫 글을 본 뒤에 누른 멈춤 — 일에 맡기면 아무도 안 건다."""
    a, w = wake
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    tracker.set_session_chat_state(conn, a["id"], "sent")
    assert sessionwake._read(sessionwake._jobs[sd.SID]) is False
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop" and sessionctl.marker(sd.SID)


# ── 함께 고친 셋 ──────────────────────────────────────────────────────────────

def test_a_finishing_thread_keeps_its_successors_marker(conn, env, iid, monkeypatch):
    env.send(conn, iid)
    ran = []
    chathold._off(iid, 10 ** 9, [], env.deps(), tracker.connect, ran.append)
    monkeypatch.setattr(chathold, "_next", lambda *a: chathold._giving.add(iid))        # 놓은 틈에 다음 스레드가 섰다
    ran[0]()
    assert iid in chathold._giving


def test_after_row_without_a_job_fails_with_one_alert(conn, env, iid, monkeypatch):
    import notify
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append(title))
    monkeypatch.setattr(sessionchat, "enqueue_after", lambda *a, **kw: 1 / 0)
    cid = env.send(conn, iid)[1]["chat_id"]
    conn.execute("UPDATE issue_session_chat SET reason='after' WHERE id=?", (cid,))
    conn.commit()
    env.tick()
    env.tick()
    assert _row(conn, cid)["state"] == "failed" and len(got) == 1


def test_late_after_joins_the_wake_line(conn, env, iid):
    """끝난 뒤 보내기 — 재는 사이 턴이 끝나고 앞 글이 꺼진 세션을 깨웠다. 뒷글은 거절되지 않고 그 줄에 선다."""
    env.send(conn, iid, "앞 글")
    looks = []

    def lookup(sid):
        looks.append(1)
        return {"sock": "/s", "status": "busy", "pid": 1} if len(looks) == 1 else None
    env.lookup, env.up = lookup, {}
    code, obj = env.send(conn, iid, "뒷글", when="after")
    assert (code, obj["state"]) == (200, "held"), obj
    assert [r["state"] for r in tracker.session_chats(conn, iid, sd.SID)] == ["waking", "held"]


# ── 겹쳐 누름, 넘기는 중, 그 밖의 길 ──────────────────────────────────────────

def test_two_devices_pressing_at_once_send_one_drop(conn, env, iid, tmp_path, monkeypatch):
    import threading
    a = _shared(conn, iid, tmp_path, monkeypatch)
    got, gate = [], threading.Barrier(2)

    def press():
        db = tracker.connect()
        try:
            gate.wait()
            got.append(_act(env, db, iid, "mine/undo", a["mid"])[1].get("did"))
        finally:
            db.close()
    ts = [threading.Thread(target=press) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert got == ["drop", "drop"] and len(env.posts) == 1 and len(_drops(conn)) == 1


def test_a_turn_that_started_after_the_list_was_read_is_not_answered(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    code, got = _act(env, conn, iid, "mine/undo", a["mid"], registry=[sd.reg(status="idle")])
    assert (code, got["did"]) == (200, "stop")


def test_during_a_relay_nothing_is_stopped_but_the_words_come_back(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    monkeypatch.setattr(tracker, "relay_active", lambda *x, **kw: {"id": 1})
    assert _act(env, conn, iid, "mine/undo", a["mid"]) == (409, {"error": sentact.RELAYING})
    got = _act(env, conn, iid, "mine/take", a["mid"])[1]
    assert (got["did"], got["text"]) == ("copy", A) and sessionctl.marker(sd.SID) is None


def test_a_scheduled_message_never_releases_the_stop(conn, env, iid, tmp_path, monkeypatch):
    _stopped(env, conn, iid, tmp_path, monkeypatch)
    row = _sent(conn, iid, "예약 글", "c0000000e", state="sched", due="2026-09-25T20:30:05")
    assert chatsched.deliver(conn, iid, row, sd.SID, env.deps(), now=sd.NOW)[0] == 200 and sessionctl.marker(sd.SID)


def test_the_stop_button_also_withdraws_waiting_drops(conn, env, iid, tmp_path, monkeypatch):
    _solo(conn, iid, tmp_path, monkeypatch)
    drop = _sent(conn, iid, "빼라", "c0000000d", state="after", via="drop")
    assert _act(env, conn, iid, "stop")[1]["ok"] and _row(conn, drop["id"])["state"] == "withdrawn"


def test_withdrawing_or_deleting_the_rewrite_restores_the_old_message(conn, env, iid):
    a = _sent(conn, iid)
    for form, op, key in (({"when": "after"}, "withdraw", "mid"), ({"when": "kept"}, "keep/delete", "chat_id")):
        obj = env.send(conn, iid, "고친 글", swap=a["mid"], **form)[1]
        assert _row(conn, a["id"])["fate"] == "swap"
        extra = {"id": str(obj[key])} if key == "chat_id" else {"sid": sd.SID}
        assert _act(env, conn, iid, op, obj["mid"], **extra)[0] == 200 and _row(conn, a["id"])["fate"] == ""


def test_the_route_reaches_the_new_operations():
    import console
    assert console._SC_OP_RE.fullmatch("/issues/7/sessionchat/mine/undo").groups() == ("7", "mine/undo")


# ── 1차 고침 — 멈춘 일이 되살아나지 않는다 ─────────────────────────────────────

def _idle_after(env, conn, job):
    """턴이 끝난 뒤의 `run_after` 한 번 → 넘겼나."""
    env.up[sd.SID] = "idle"
    sock = env.tmp / "s"
    sock.write_text("")
    reg = lambda broken=None: [{**sd.reg(status="idle"), "sock": str(sock)}]            # noqa: E731
    return sessionchat.run_after(job, registry=reg, post=env.post)[2].get("sent")


@pytest.mark.parametrize("way", ["hold", "fire_now"])
def test_a_wake_job_that_ends_while_handing_over_does_not_revive_the_work(conn, env, iid, wake, tmp_path, monkeypatch, way):
    """줄에 세우려는 사이 깨우기 일이 멈춤을 걸고 내려갔다 — 보통 길로 가면서 그 멈춤을 풀면 앞 일이 되살아난다."""
    a, w = wake
    assert _act(env, conn, iid, "mine/take", a["mid"])[1]["did"] == "stop"
    row = (_row(conn, env.send(conn, iid, "고친 글", swap=a["mid"])[1]["chat_id"]) if way == "hold" else
           _sent(conn, iid, "고친 글", "c0000000e", state="kept"))
    real = sessionwake.hold

    def hold(*args, **kw):
        monkeypatch.setattr(sessionwake, "hold", real)
        _record(tmp_path, monkeypatch, _opens(a["mid"]))
        w.run()
        return real(*args, **kw)
    monkeypatch.setattr(sessionwake, "hold", hold)
    if way == "hold":
        assert env.tick() == 1
    else:
        assert chatsched.fire_now(conn, iid, row, env.deps(), now=sd.NOW, limit=lambda *x: False)[1]["state"] == "after"
    assert _row(conn, row["id"])["state"] == "after" and env.posts == [] and sessionctl.marker(sd.SID)
    assert row["id"] in chathold._watching
    assert _idle_after(env, conn, _after_job(conn, row["id"]))                         # 턴이 끝나면 멈춤을 풀고 간다
    assert env.said()[-1] == "고친 글" and sessionctl.marker(sd.SID) is None


def _press_while_posting(env, conn, iid, monkeypatch):
    """글을 소켓에 넣는 순간 사람이 멈춤을 누른다 → 누른 답을 담는 자리."""
    got, real = [], env.post

    def post(sock, body, **kw):
        real(sock, body, **kw)
        if not got:
            env.up[sd.SID] = "busy"
            got.append(_act(env, conn, iid, "stop"))
    monkeypatch.setattr(env, "post", post)
    return got


def _hand_over(env, conn, iid, way):
    if way == "send":
        return env.send(conn, iid, "넣는 글", hold=0.0)[1]["chat_id"]
    if way == "hold":
        cid = env.send(conn, iid, "넣는 글")[1]["chat_id"]
        assert env.tick() == 1
        return cid
    if way == "resend":
        lost = _sent(conn, iid, "넣는 글", "c0000000f", state="failed", reason="세션이 꺼졌다")
        return _act(env, conn, iid, "resend", lost["mid"], sid=sd.SID)[1]["chat_id"]
    if way == "fire_now":
        kept = _sent(conn, iid, "넣는 글", "c0000000e", state="kept")
        assert chatsched.fire_now(conn, iid, kept, env.deps(), now=sd.NOW, limit=lambda *x: False)[0] == 200
        return kept["id"]
    row = _sent(conn, iid, "넣는 글", "c0000000e", state="after")
    sessionchat.enqueue_after(conn, row)
    assert _idle_after(env, conn, _after_job(conn, row["id"]))
    return row["id"]


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("way", ["send", "hold", "resend", "fire_now", "after"])
def test_a_stop_pressed_while_a_message_goes_in_stands(conn, env, iid, tmp_path, monkeypatch, way, old):
    """확인과 풀기 사이에 누른 멈춤은 답한 대로 선다. `old` 는 끝난 턴의 표식이 남아 있던 세션이다 — 다시 눌러도 요청 번호가 같다."""
    _cap()
    env.up[sd.SID] = "idle"
    if old:
        sessionctl.put_marker(sd.SID, tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p0"), "p0", 0)
    got = _press_while_posting(env, conn, iid, monkeypatch)
    cid = _hand_over(env, conn, iid, way)
    assert got[0][1]["ok"] and _row(conn, cid)["state"] == "sent"
    assert sessionctl.marker(sd.SID)
    # 그 턴이 끝난 뒤의 글은 남은 표식에 막히지 않는다
    env.up[sd.SID] = "idle"
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    assert env.send(conn, iid, "뒤의 글", hold=0.0)[1]["unstopped"] and sessionctl.marker(sd.SID) is None
    assert env.said()[-1] == "뒤의 글"


def test_a_stop_set_between_the_look_and_the_post_makes_the_message_wait(conn, env, iid, tmp_path, monkeypatch):
    """첨부를 저장하고 앞 글을 넘기는 동안 선 멈춤 — 넣기 바로 앞에서 다시 본다."""
    _solo(conn, iid, tmp_path, monkeypatch)
    real = sessionchat._resolve

    def resolve(*args):
        assert _act(env, conn, iid, "stop")[1]["ok"]
        return real(*args)
    monkeypatch.setattr(sessionchat, "_resolve", resolve)
    assert env.send(conn, iid, "뒷글", hold=0.0)[1]["state"] == "after"
    assert env.posts == [] and sessionctl.marker(sd.SID)


def test_explicit_now_releases_a_stop_kept_by_the_wake_job(conn, env, iid, wake):
    a, _w = wake
    _undo(env, conn, iid, a["mid"])
    obj = env.send(conn, iid, "지금 끼운다", hold=0.0, when="now")[1]
    assert (obj["state"], obj["unstopped"]) == ("held", True) and not sessionwake.halting(sd.SID)
    assert _row(conn, a["id"])["fate"] == ""


def test_release_without_a_look_clears_any_stop(conn, env, iid):
    """끄기, 모델 바꾸기, 조수 갱신은 어떤 멈춤이든 걷는다. 본 것을 준 쪽은 그것만 걷는다."""
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p1")
    sessionctl.put_marker(sd.SID, rid, "p1", 0)
    seen = sessionctl.seen(sd.SID)
    sessionctl.press(sd.SID)
    assert sessionctl.release(conn, sd.SID, seen) is False and sessionctl.release(conn, sd.SID, None) is False
    assert sessionctl.marker(sd.SID)["id"] == rid
    assert sessionctl.release(conn, sd.SID) is True and sessionctl.marker(sd.SID) is None


def test_a_message_moved_to_the_new_generation_waits_behind_its_stop(conn, env, iid, tmp_path, monkeypatch):
    """인계 중 새 세대로 바꿔 보내는 글도 그 세션의 멈춤을 풀지 않는다."""
    tracker.add_session(conn, iid, "n1", claude_sid=sd.SID2, bg_id="dddd0000")
    monkeypatch.setattr(tracker, "leases_open", lambda *x: [{"new_bg": "dddd0000"}])
    env.up = {sd.SID2: "busy"}
    sessionctl.put_marker(sd.SID2, tracker.add_session_ctl(conn, iid, sd.SID2, "stop", "p1"), "p1", 0)
    code, obj = env.send(conn, iid, "새 세대로", hold=0.0)
    assert (code, obj["state"], obj["retarget"]["sid"]) == (200, "after", sd.SID2)
    assert env.posts == [] and sessionctl.marker(sd.SID2) and _row(conn, obj["chat_id"])["sid"] == sd.SID2
    env.up = {sd.SID2: "idle"}                                            # 끝난 턴의 남은 표식이면 풀고 간다
    assert env.send(conn, iid, "새 세대로", hold=0.0)[1]["unstopped"] and sessionctl.marker(sd.SID2) is None


# ── 1차 고침 — 깨우는 중의 멈춤이 자리를 못 찾을 때 ───────────────────────────

def test_wake_stop_waits_for_the_registry(conn, env, iid, wake, tmp_path, monkeypatch):
    """기록이 자란 것만으로 떴다고 본 세션은 등록부에 늦게 선다 — 그때까지 다시 건다."""
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    looks = []

    def registry():
        looks.append(1)
        return [] if len(looks) < 5 else env.deps().registry
    w.run(registry=registry, grows=True)
    assert sessionctl.marker(sd.SID) and _row(conn, a["id"])["fate"] == "stop"


def test_wake_stop_gives_up_when_the_session_never_shows(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run(registry=lambda: [], grows=True)
    assert sessionwake.STOP_TRY_S <= w.t < sessionwake.STOP_TRY_S + 5
    assert sessionctl.marker(sd.SID) is None and _row(conn, a["id"])["fate"] == "" and not sessionwake.running(sd.SID)


def test_wake_stop_ends_early_when_the_job_is_down(conn, env, iid, wake, tmp_path, monkeypatch):
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    _record(tmp_path, monkeypatch, _opens(a["mid"]))
    w.run(registry=lambda: [], grows=True, job_state=lambda i: {"state": "stopped", "updatedAt": 9e12})
    assert w.t < sessionwake.STOP_TRY_S and _row(conn, a["id"])["fate"] == "" and sessionctl.marker(sd.SID) is None


@pytest.mark.parametrize("answered", [True, False])
def test_wake_stop_on_a_turn_that_is_over(conn, env, iid, wake, tmp_path, monkeypatch, answered):
    """답이 먼저 끝났으면 「멈춤은 늦었다」로 남고, 끊긴 턴이면 멈췄다고 하지 않는다."""
    a, w = wake
    _undo(env, conn, iid, a["mid"])
    end = [td.answer("했다", ts=T(3)), td.turn_end(ts=T(4))] if answered else [td.turn_user("딴 글", "p2", ts=T(4))]
    _record(tmp_path, monkeypatch, _opens(a["mid"]), *end)
    w.run(registry=lambda: [], grows=True)
    assert w.t < sessionwake.STOP_TRY_S and sessionctl.marker(sd.SID) is None
    assert _row(conn, a["id"])["fate"] == ("stop" if answered else "")


# ── 1차 고침 — 「아래 글로 바꿨다」는 새 글이 살아 있을 때만 ───────────────────

def _link(conn, a):
    r = _row(conn, a["id"])
    return r["fate"], r["fate_row"]


def test_a_rewrite_that_failed_does_not_replace_and_its_resend_does(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"
    was = _link(conn, a)
    env.fail = 1
    code, obj = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])
    assert code == 502 and _link(conn, a) == was                          # 안 간 글이 앞의 「빼라고 보냈다」를 덮지 않는다
    bad = next(c for c in tracker.session_chats(conn, iid, sd.SID) if c["mid"] == obj["mid"])
    env.fail = 1
    assert _act(env, conn, iid, "resend", bad["mid"], sid=sd.SID)[0] == 502 and _link(conn, a) == was
    last = tracker.session_chats(conn, iid, sd.SID)[-1]
    monkeypatch.setattr(sessionacts.transcript, "ladders", lambda *x, **kw: {last["mid"]: {"st": "lost"}})
    got = _act(env, conn, iid, "resend", last["mid"], sid=sd.SID)[1]
    assert _link(conn, a) == ("swap", got["chat_id"])
    assert _row(conn, got["chat_id"])["text"].count("대신 이 글을 따른다.") == 1


@pytest.mark.parametrize("how", ["hold", "after", "killed", "waking", "cancelled"])
def test_a_rewrite_that_dies_later_gives_the_old_message_back(conn, env, iid, tmp_path, monkeypatch, how):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    cid = env.send(conn, iid, "고친 글", swap=a["mid"], hold=5.0 if how in ("hold", "cancelled") else 0.0)[1]["chat_id"]
    assert _link(conn, a) == ("swap", cid)
    if how == "hold":
        env.guard = lambda *x: "산 세션이 또 있다"
        env.tick()
    elif how == "after":
        sessionchat.run_after(_after_job(conn, cid), registry=lambda broken=None: [], post=env.post)
    elif how == "killed":
        import dispatch
        monkeypatch.setattr(dispatch, "stop_session", lambda bg: (True, ""))
        assert _act(env, conn, iid, "kill", sid=sd.SID)[0] == 200
    elif how == "waking":
        tracker.set_session_chat_state(conn, cid, "waking")
        tracker.set_session_chat_state(conn, cid, "failed", reason="못 띄웠다", only_from="waking")
    else:
        assert _undo(env, conn, iid, _row(conn, cid)["mid"])["did"] == "cancel"
    assert _row(conn, cid)["state"] in ("failed", "withdrawn") and _link(conn, a) == ("stop", None)


def test_a_delivered_rewrite_keeps_the_link(conn, env, iid, tmp_path, monkeypatch):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    cid = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]["chat_id"]
    assert _idle_after(env, conn, _after_job(conn, cid))
    assert _row(conn, cid)["state"] == "sent" and _link(conn, a) == ("swap", cid)


def test_a_drop_that_dies_later_is_not_called_sent(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    sessionctl.put_marker(sd.SID, 1, "p9", 0)
    drop = _sent(conn, iid, "「" + A + "」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다.", "c0000000d", state="after", via="drop")
    tracker.set_session_chat_fate(conn, a["id"], "drop", drop["id"])
    tracker.set_session_chat_state(conn, drop["id"], "failed", reason=sessionchat.AFTER_GONE, only_from="after")
    assert _link(conn, a) == ("", None)


# ── 1차 고침 — 작은 것 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
def test_a_message_that_became_scheduled_is_not_dropped_or_copied(conn, env, iid, monkeypatch, op):
    """누른 사이 계정 한도로 예약이 됐다 — 글을 돌려주면 예약도 나가 두 번 간다."""
    a = _row(conn, env.send(conn, iid, A)[1]["chat_id"])
    real, once = tracker.set_session_chat_state, []

    def race(c, cid, state, **kw):
        if state == "withdrawn" and not once:
            once.append(1)
            assert tracker.hold_to_sched(c, cid, due="2026-09-25T20:30:05", reason=chatsched.LIMIT) == 1
        return real(c, cid, state, **kw)
    monkeypatch.setattr(tracker, "set_session_chat_state", race)
    assert _act(env, conn, iid, op, a["mid"]) == (409, {"error": sentact.CHANGED})
    assert _row(conn, a["id"])["state"] == "sched" and _drops(conn) == [] and env.posts == []


def test_cancel_is_tried_again_after_the_wait(conn, env, iid, monkeypatch):
    """취소에 진 글이 자리를 기다리는 사이 다시 관제소가 든 글이 됐다(깨우기 줄) — 취소한다."""
    import contextlib
    a = _row(conn, env.send(conn, iid, A)[1]["chat_id"])
    real, once = tracker.set_session_chat_state, []

    def race(c, cid, state, **kw):
        if state == "withdrawn" and not once:
            once.append(1)
            tracker.hold_to_sched(c, cid, due="2026-09-25T20:30:05", reason=chatsched.LIMIT)
        return real(c, cid, state, **kw)
    lock = chathold.lock

    @contextlib.contextmanager
    def late(n):
        with lock(n):
            if once == [1]:
                once.append(2)
                real(conn, a["id"], "held")
            yield
    monkeypatch.setattr(tracker, "set_session_chat_state", race)
    monkeypatch.setattr(chathold, "lock", late)
    assert _undo(env, conn, iid, a["mid"])["did"] == "cancel" and _row(conn, a["id"])["state"] == "withdrawn"


def test_the_stop_button_withdraws_drops_of_an_idle_session_too(conn, env, iid, tmp_path, monkeypatch):
    _solo(conn, iid, tmp_path, monkeypatch, td.turn_end(ts=T(4)))
    env.up[sd.SID] = "idle"
    drop = _sent(conn, iid, "빼라", "c0000000d", state="after", via="drop")
    assert _act(env, conn, iid, "stop")[1]["late"] == "idle" and _row(conn, drop["id"])["state"] == "withdrawn"
    env.up[sd.SID] = "waiting"                                            # 답을 기다리는 세션은 안 섰다 — 빼라는 글은 그대로 간다
    drop = _sent(conn, iid, "빼라", "c0000000f", state="after", via="drop")
    assert _act(env, conn, iid, "stop")[1]["late"] == "waiting" and _row(conn, drop["id"])["state"] == "after"


def test_take_beyond_the_bound_does_not_offer_to_replace(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch, *_past_the_message())
    assert _act(env, conn, iid, "mine/take", a["mid"])[1]["swap"] == a["mid"]       # 닿으면 대신한다
    monkeypatch.setattr(sentact, "REACH", (4096,))
    got = _act(env, conn, iid, "mine/take", a["mid"])[1]
    assert (got["did"], got["text"], got["swap"]) == ("stop" if sessionctl.marker(sd.SID) else "copy", A, "")
    sessionctl.drop_marker(sd.SID)
    got = _act(env, conn, iid, "mine/take", a["mid"])[1]
    assert (got["did"], got["text"], got["swap"]) == ("copy", A, "")      # 답한 글일 수도 있다


@pytest.mark.parametrize("form", [{}, {"how": "all"}])
def test_a_turn_read_a_moment_ago_is_not_called_answered(conn, env, iid, tmp_path, monkeypatch, form):
    """등록부는 턴의 첫 줄보다 조금 늦다 — 막 읽은 글을 「답이 끝났다」고 하지 않는다."""
    import datetime
    a = _solo(conn, iid, tmp_path, monkeypatch)
    env.up[sd.SID] = "idle"
    assert _undo(env, conn, iid, a["mid"], **form)["late"] == "answered"             # 오래된 열린 턴은 지금처럼
    at = datetime.datetime.fromtimestamp(sd.NOW - 0.2, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    _record(tmp_path, monkeypatch, td.peer_turn(MK.format(mid=a["mid"], text=A), "p1", ts=at))
    assert _undo(env, conn, iid, a["mid"], **form)["did"] == "stop" and sessionctl.marker(sd.SID)


def test_stop_cancel_succeeds_even_if_the_trace_cannot_be_cleared(conn, env, iid, tmp_path, monkeypatch):
    _stopped(env, conn, iid, tmp_path, monkeypatch)
    monkeypatch.setattr(sentact, "clear_stop", lambda *x, **kw: 1 / 0)
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True}) and sessionctl.marker(sd.SID) is None


# ── 1차 고침 — 빼라는 글은 내 글이 아니다 ─────────────────────────────────────

def test_a_drop_is_not_my_message_outside_the_flow(conn, env, iid):
    import donefacts
    import share_page
    import talklist
    import talkmine
    import widefind
    a = _sent(conn, iid, "내가 쓴 글이다")
    conn.execute("UPDATE issue_session_chat SET created='2026-09-24T10:00:00'")
    conn.commit()
    drop = _sent(conn, iid, "「내가 쓴 글이다」는 잘못 보냈다.", "c0000000d", via="drop")
    for _ in range(2):
        assert talkmine.count(conn, iid) == 1 and talklist._latest(conn)[1][iid][1] == a["text"]
        assert share_page._issues(conn)[iid]["at"].startswith("2026-09-24")
        assert donefacts.facts(conn, [iid])[iid]["mine"] == a["text"]
        assert [m.text for m in widefind.load_said(conn, "내가").by_issue[iid]] == [a["text"]]
        tracker.repark_chat(conn, drop["id"], kind="queue", only_from="sent")       # 넘기는 중에 받아 둬도 같다


@pytest.mark.parametrize("state", ["after", "sent"])
@pytest.mark.parametrize("ok", [True, False])
def test_a_drop_keeps_its_mark_across_a_relay(conn, env, iid, state, ok):
    """새 세션으로 넘겨도 빼라는 글이다. 빼려던 글도 새 세션이 받을 수 있으니 함께 간다."""
    drop = _sent(conn, iid, "「가」는 잘못 보냈다.", "c0000000d", state=state, via="drop")
    assert tracker.repark_chat(conn, drop["id"], kind="after" if state == "after" else "queue", only_from=state) == 1
    assert sentact.find(conn, iid, drop["mid"]) is None and len(tracker.parked_chats(conn, iid)) == 1
    if ok:
        import forcerelay
        assert forcerelay.deliver(conn, iid, sid=sd.SID2, sock="/s/new", post=env.post, n_new=2) == 1
        want = ("sent", sd.SID2)
    else:                                                                 # 끄기에 실패해 옛 세션으로 되돌린다
        assert tracker.unpark_chat(conn, drop["id"], sid=sd.SID, state=state) == 1
        want = (state, sd.SID)
    r = _row(conn, drop["id"])
    assert (r["state"], r["sid"]) == want and (r["via"], r["reason"]) == ("drop", "")


# ── 2차 고침 — 턴은 끝났고 백그라운드 명령만 도는 세션(`shell`) ────────────────

def _after_in(env, conn, cid, status, post=None):
    """그 상태의 세션에 `run_after` 한 번 → 넘겼나."""
    env.up[sd.SID] = status
    sock = env.tmp / "s"
    sock.write_text("")
    reg = lambda broken=None: [{**sd.reg(status=status), "sock": str(sock)}]            # noqa: E731
    return bool(sessionchat.run_after(_after_job(conn, cid), registry=reg, post=post or env.post)[2].get("sent"))


@pytest.mark.parametrize("hold", [0.0, 5.0])
def test_a_background_command_does_not_hold_the_next_message(conn, env, iid, tmp_path, monkeypatch, hold):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    env.up[sd.SID] = "shell"
    obj = env.send(conn, iid, "고친 글", hold=hold, swap=a["mid"])[1]
    if hold:
        assert obj["state"] == "hold" and env.tick() == 1
    assert _row(conn, obj["chat_id"])["state"] == "sent" and env.said() == ["고친 글"] and sessionctl.marker(sd.SID) is None


@pytest.mark.parametrize("way", ["send", "hold", "fire_now", "line", "stop", "drop"])
def test_a_message_that_waited_for_the_stop_goes_when_only_a_command_runs(conn, env, iid, tmp_path, monkeypatch, way):
    if way == "stop":
        _solo(conn, iid, tmp_path, monkeypatch)
        cid = env.send(conn, iid, "뒷글", hold=0.0, when="stop")[1]["chat_id"]
    else:
        _stopped(env, conn, iid, tmp_path, monkeypatch)
        if way == "fire_now":
            cid = _sent(conn, iid, "뒷글", "c0000000e", state="kept")["id"]
            chatsched.fire_now(conn, iid, _row(conn, cid), env.deps(), now=sd.NOW, limit=lambda *x: False)
        elif way == "line":
            cid = _sent(conn, iid, "뒷글", "c0000000e", state="held")["id"]
            assert sessionchat.held_to_after(conn, cid, "뒷글")
        else:
            cid = env.send(conn, iid, "뒷글", hold=5.0 if way == "hold" else 0.0, **({"via": "drop"} if way == "drop" else {}))[1]["chat_id"]
            assert way != "hold" or env.tick() == 1
    assert _row(conn, cid)["state"] == "after" and sessionctl.marker(sd.SID)
    assert not _after_in(env, conn, cid, "busy") and env.posts == [] and sessionctl.marker(sd.SID)     # 턴이 정말 돌면 기다린다
    assert _after_in(env, conn, cid, "shell") and env.said() == ["뒷글"]
    assert (sessionctl.marker(sd.SID) is None) == (way != "drop")


def test_the_new_generation_with_only_a_command_running_takes_it(conn, env, iid, tmp_path, monkeypatch):
    tracker.add_session(conn, iid, "n1", claude_sid=sd.SID2, bg_id="dddd0000")
    monkeypatch.setattr(tracker, "leases_open", lambda *x: [{"new_bg": "dddd0000"}])
    env.up = {sd.SID2: "busy"}
    sessionctl.put_marker(sd.SID2, tracker.add_session_ctl(conn, iid, sd.SID2, "stop", "p1"), "p1", 0)
    first = env.send(conn, iid, "새 세대로", hold=0.0)[1]
    assert first["state"] == "after"
    env.up = {sd.SID2: "shell"}
    assert env.send(conn, iid, "새 세대로", hold=0.0)[1]["state"] == "sent"


def test_an_after_message_does_not_wait_for_the_background_command(conn, env, iid):
    """사람이 고른 「끝난 뒤 보내기」도 턴만 기다린다(이슈 #20713). 턴이 이미 끝났으면 뒤에서 명령이 돌아도 지금 간다."""
    cid = env.send(conn, iid, "끝나면", hold=0.0, when="after")[1]["chat_id"]
    assert not _after_in(env, conn, cid, "busy") and _row(conn, cid)["state"] == "after" and env.posts == []
    assert _after_in(env, conn, cid, "shell") and env.said() == ["끝나면"]
    for when in ("now", "after", "stop"):
        assert env.send(conn, iid, when, hold=0.0, when=when)[1]["state"] == "sent"
    assert env.said() == ["끝나면", "now", "after", "stop"]


@pytest.mark.parametrize("status", ["shell", "idle"])
@pytest.mark.parametrize("when", ["after", "stop"])
def test_an_after_message_stands_behind_the_one_still_waiting(conn, env, iid, status, when):
    """턴은 끝났는데 먼저 건 글이 아직 서 있다(고리는 15초에 한 번) — 뒤에 건 글이 앞지르지 않는다(이슈 #20713)."""
    first = env.send(conn, iid, "먼저", hold=0.0, when="after")[1]["chat_id"]
    env.up[sd.SID] = status
    obj = env.send(conn, iid, "나중", hold=0.0, when=when)[1]
    assert obj["state"] == "after" and "stop_note" not in obj and env.posts == []
    assert not _after_in(env, conn, obj["chat_id"], status) and _after_in(env, conn, first, status)
    sessionchat._AFTER_LAST.clear()                        # 앞 글의 턴이 돌고 끝났다
    assert _after_in(env, conn, obj["chat_id"], status) and env.said() == ["먼저", "나중"]


def test_messages_go_in_the_order_they_were_left_even_with_a_stop(conn, env, iid, tmp_path, monkeypatch):
    """먼저 건 「끝난 뒤 보내기」와 멈춘 뒤 고친 글이 함께 서 있으면 건 차례로 간다."""
    _solo(conn, iid, tmp_path, monkeypatch)
    first = env.send(conn, iid, "다 끝나면", hold=0.0, when="after")[1]["chat_id"]
    assert _act(env, conn, iid, "stop")[1]["ok"]
    b, c = (env.send(conn, iid, t, hold=0.0)[1]["chat_id"] for t in ("고친 글", "그다음 글"))
    for cid, behind in ((first, (b, c)), (b, (c,)), (c, ())):
        assert not any(_after_in(env, conn, x, "shell") for x in behind)
        assert _after_in(env, conn, cid, "shell")
        sessionchat._AFTER_LAST.clear()
    assert env.said() == ["다 끝나면", "고친 글", "그다음 글"]


@pytest.mark.parametrize("stopped", [True, False])
def test_a_relayed_message_waits_only_for_the_turn(conn, env, iid, tmp_path, monkeypatch, stopped):
    """새 세션으로 넘기며 일을 다시 건 글도 새 세션의 턴만 기다린다."""
    import forcerelay
    _solo(conn, iid, tmp_path, monkeypatch)
    if stopped:
        assert _act(env, conn, iid, "stop")[1]["ok"]
    cid = env.send(conn, iid, "뒷글", hold=0.0, **({} if stopped else {"when": "after"}))[1]["chat_id"]
    assert tracker.repark_chat(conn, cid, kind="after", only_from="after") == 1
    assert forcerelay.deliver(conn, iid, sid=sd.SID, sock="/s/new", post=env.post, n_new=2) == 1
    assert not _after_in(env, conn, cid, "busy") and _after_in(env, conn, cid, "shell")


# ── 2차 고침 — 잇고 거두기 ────────────────────────────────────────────────────

@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
@pytest.mark.parametrize("went", [False, True])
def test_cancelling_a_parked_message_withdraws_its_parked_drop(conn, env, iid, tmp_path, monkeypatch, op, went):
    """옛 세션이 꺼진 뒤 취소하면 그 글은 아무도 안 읽는다 — 「…는 잘못 보냈다」만 새 세션에 가면 안 된다."""
    a = _shared(conn, iid, tmp_path, monkeypatch)
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"
    drop = _drops(conn)[0]
    env.posts.clear()
    tracker.repark_chat(conn, a["id"], kind="queue", only_from="sent")
    if not went:
        tracker.repark_chat(conn, drop["id"], kind="queue", only_from="sent")
    env.up = {}
    assert _act(env, conn, iid, op, a["mid"], registry=[])[1]["did"] == "cancel"
    assert _row(conn, drop["id"])["state"] == ("sent" if went else "withdrawn")          # 이미 간 것은 간 것이다
    import forcerelay
    assert forcerelay.deliver(conn, iid, sid=sd.SID2, sock="/s/new", post=env.post, n_new=2) == 0 and env.posts == []


def _unsure(*x, **kw):
    raise peersock.Unsure("응답이 없다")


@pytest.mark.parametrize("way", ["send", "after"])
def test_a_rewrite_that_may_have_gone_keeps_the_link(conn, env, iid, tmp_path, monkeypatch, way):
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    if way == "send":
        env.up[sd.SID] = "idle"
        with monkeypatch.context() as m:
            m.setattr(env, "post", _unsure)
            code, obj = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])
        assert code == 502
        new = next(c for c in tracker.session_chats(conn, iid, sd.SID) if c["mid"] == obj["mid"])
    else:
        new = _row(conn, env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]["chat_id"])
        assert not _after_in(env, conn, new["id"], "idle", post=_unsure)
    new = _row(conn, new["id"])
    assert new["state"] == "failed" and new["reason"].startswith(sessionchat.UNSURE_FAIL) and _link(conn, a) == ("swap", new["id"])
    monkeypatch.setattr(sessionacts.transcript, "ladders", lambda *x, **kw: {new["mid"]: {"st": "lost"}})
    got = _act(env, conn, iid, "resend", new["mid"], sid=sd.SID)[1]
    assert _link(conn, a) == ("swap", got["chat_id"])                     # 다시 보내면 그 글로 이어진다


def _stop_while_saving(env, conn, iid, monkeypatch, press):
    """첨부를 저장하는 사이 사람이 멈춤을 누른다(한 번)."""
    real, done = sessionchat._attach, []

    def attach(*args, **kw):
        got = real(*args, **kw)
        if not done:
            done.append(press())
        return got
    monkeypatch.setattr(sessionchat, "_attach", attach)


def _send_file(env, conn, iid, **kw):
    return sessionchat.send(conn, iid, {"sid": [sd.SID], "text": ["뒷글"]}, [{"filename": "표.txt", "data": b"abc"}], agents=sd.live(),
                            agents_err="", agents_all=env.agents_all, resume=env.resume, lookup=env.lookup, post=env.post,
                            sock_exists=lambda p: True, now=sd.NOW, registry=lambda: env.deps().registry, **kw)


def test_a_stop_pressed_while_files_are_saved_makes_the_message_wait(conn, env, iid, tmp_path, monkeypatch):
    _solo(conn, iid, tmp_path, monkeypatch)
    _stop_while_saving(env, conn, iid, monkeypatch, lambda: _act(env, conn, iid, "stop"))
    obj = _send_file(env, conn, iid)[1]
    assert obj["state"] == "after" and env.posts == [] and sessionctl.marker(sd.SID)
    files = [f["id"] for f in tracker.files_for(conn, iid)]
    assert len(files) == 1 and sessionchat._fid_list(_row(conn, obj["chat_id"])["fids"]) == files         # 한 번만 저장한다
    assert _after_in(env, conn, obj["chat_id"], "idle") and "표.txt" in env.posts[0][1] and "뒷글" in env.posts[0][1]


def test_a_stop_pressed_while_files_are_saved_for_the_new_generation(conn, env, iid, monkeypatch):
    tracker.add_session(conn, iid, "n1", claude_sid=sd.SID2, bg_id="dddd0000")
    monkeypatch.setattr(tracker, "leases_open", lambda *x: [{"new_bg": "dddd0000"}])
    env.up = {sd.SID2: "busy"}
    _stop_while_saving(env, conn, iid, monkeypatch, lambda: sessionctl.put_marker(
        sd.SID2, tracker.add_session_ctl(conn, iid, sd.SID2, "stop", "p1"), "p1", 0))
    obj = _send_file(env, conn, iid)[1]
    assert (obj["state"], obj["retarget"]["sid"]) == ("after", sd.SID2) and env.posts == [] and sessionctl.marker(sd.SID2)
    assert len(tracker.files_for(conn, iid)) == 1


def test_undoing_a_link_leaves_a_newer_one(conn, env, iid, tmp_path, monkeypatch):
    """되돌리는 사이 다른 글로 다시 바꿨다 — 새 이음을 지우지 않는다."""
    a = _stopped(env, conn, iid, tmp_path, monkeypatch)
    b = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]["chat_id"]
    c = _sent(conn, iid, "또 고친 글", "c0000000e")
    real = sentact._stopped_here

    def here(*args):
        tracker.set_session_chat_fate(conn, a["id"], "swap", c["id"])
        return real(*args)
    monkeypatch.setattr(sentact, "_stopped_here", here)
    tracker.set_session_chat_state(conn, b, "failed", reason="세션이 꺼졌다")
    assert _link(conn, a) == ("swap", c["id"])


def test_a_drop_that_died_before_it_was_linked_is_not_called_sent(conn, env, iid, tmp_path, monkeypatch):
    a, real = _shared(conn, iid, tmp_path, monkeypatch), sentact.send_drop

    def drop(*args):
        code, obj = real(*args)
        tracker.set_session_chat_state(conn, obj["chat_id"], "withdrawn")
        return code, obj
    monkeypatch.setattr(sentact, "send_drop", drop)
    _undo(env, conn, iid, a["mid"])
    assert _link(conn, a) == ("", None)


def _twins(conn, iid, tmp_path, monkeypatch):
    """앞 60자가 같은 글 둘 — 고치는 것은 앞의 것이다."""
    a = _shared(conn, iid, tmp_path, monkeypatch)
    return a, _sent(conn, iid, A, "c0000000d")


def test_a_resent_rewrite_never_links_the_wrong_twin(conn, env, iid, tmp_path, monkeypatch):
    a, twin = _twins(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    bad = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]
    monkeypatch.setattr(sessionacts.transcript, "ladders", lambda *x, **kw: {bad["mid"]: {"st": "lost"}})
    assert _act(env, conn, iid, "resend", bad["mid"], sid=sd.SID)[0] == 200
    assert _link(conn, twin) == ("", None)


def test_cancelling_a_rewrite_gives_back_the_right_twin(conn, env, iid, tmp_path, monkeypatch):
    a, _twin = _twins(conn, iid, tmp_path, monkeypatch)
    mid = env.send(conn, iid, "고친 글", swap=a["mid"])[1]["mid"]
    got = _undo(env, conn, iid, mid)
    assert (got["did"], got["text"], got["swap"]) == ("cancel", "고친 글", a["mid"])


def test_a_failed_first_try_is_not_a_twin(conn, env, iid, tmp_path, monkeypatch):
    """못 간 글을 다시 보낸 뒤 그것을 고쳤다 — 세션이 아는 글은 하나다."""
    _sent(conn, iid, A, "c0000000f", state="failed", reason="세션이 꺼졌다")
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    bad = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]
    monkeypatch.setattr(sessionacts.transcript, "ladders", lambda *x, **kw: {bad["mid"]: {"st": "lost"}})
    got = _act(env, conn, iid, "resend", bad["mid"], sid=sd.SID)[1]
    assert _link(conn, a) == ("swap", got["chat_id"])


def test_a_message_that_went_is_a_success_even_if_the_link_cannot_be_written(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    env.fail = 1
    bad = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]
    monkeypatch.setattr(sessionacts.transcript, "ladders", lambda *x, **kw: {bad["mid"]: {"st": "lost"}})

    def locked(*x, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "set_session_chat_fate", locked)
    assert _act(env, conn, iid, "resend", bad["mid"], sid=sd.SID)[0] == 200
    assert env.send(conn, iid, "또 고친 글", hold=0.0, swap=a["mid"])[0] == 200 and len(env.posts) == 2


# ── 멈춤을 푼 때(이슈 #20705) ──────────────────────────────────────────────────

def _age(conn, cid, at="2020-01-01T00:00:00"):
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (at, at, cid))
    conn.commit()


def test_stop_cancel_clears_a_message_delivered_long_before_the_stop(conn, env, iid, tmp_path, monkeypatch):
    """관계를 적어도 전달 시각은 안 바뀐다 — 멈춤을 푼 것은 시각이 아니라 턴과 멈춤 요청으로 가른다."""
    a = _solo(conn, iid, tmp_path, monkeypatch)
    _age(conn, a["id"])
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True}) and _row(conn, a["id"])["fate"] == ""


def test_stop_cancel_leaves_a_message_an_earlier_stop_took(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    old = _sent(conn, iid, "먼저 멈춘 글", "c0000000e")                       # 끝내 안 읽혔다
    _age(conn, old["id"])
    tracker.set_session_chat_fate(conn, old["id"], "stop")
    ctl = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p0", "{}")
    tracker.set_session_ctl(conn, ctl, "done", only_from="asked")
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    assert _act(env, conn, iid, "stop/cancel")[0] == 200
    assert _row(conn, a["id"])["fate"] == "" and _row(conn, old["id"])["fate"] == "stop"


# ── 팀으로 올려 번호가 바뀐 대화(이슈 #20705) ────────────────────────────────────

def _promote(conn, old):
    import migrate
    import teampromote
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, old, new)
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    return new


def test_old_number_waiting_message_is_cancelled_from_the_new_number(conn, env, iid):
    a = _sent(conn, iid, state="after")
    new = _promote(conn, iid)
    code, obj = _act(env, conn, new, "mine/undo", a["mid"])
    assert (code, obj["did"], obj["text"]) == (200, "cancel", A), obj
    assert _row(conn, a["id"])["state"] == "withdrawn"


def test_old_number_message_is_stopped_from_the_new_number(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    new = _promote(conn, iid)
    code, obj = _act(env, conn, new, "mine/undo", a["mid"])
    assert (code, obj["did"]) == (200, "stop") and _row(conn, a["id"])["fate"] == "stop", obj


def test_new_number_message_counts_as_other_work_and_the_drop_lands(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    new = _promote(conn, iid)
    b = _sent(conn, new, "새 번호로 보낸 글", "c0000000b")                     # 안 읽힌 다른 글 — 멈추면 안 된다
    code, obj = _act(env, conn, new, "mine/undo", a["mid"])
    assert (code, obj["did"]) == (200, "drop"), obj
    (drop,) = _drops(conn)
    assert (drop["issue_id"], _row(conn, a["id"])["fate_row"]) == (iid, drop["id"]) and len(env.posts) == 1
    assert b["id"] != drop["id"] and sessionctl.marker(sd.SID) is None


def test_old_number_message_is_rewritten_and_replaced_from_the_new_number(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    new = _promote(conn, iid)
    code, got = _act(env, conn, new, "mine/take", a["mid"])
    assert (code, got["did"], got["swap"]) == (200, "copy", a["mid"]), got
    obj = env.send(conn, new, "고친 글", swap=got["swap"])[1]
    row = _row(conn, obj["chat_id"])
    assert row["text"] == f"「{A}」 대신 이 글을 따른다.\n\n고친 글" and _row(conn, a["id"])["fate"] == "swap"
    back = _undo(env, conn, new, obj["mid"])
    assert (back["text"], back["swap"]) == ("고친 글", a["mid"]) and _row(conn, a["id"])["fate"] == ""


def test_mid_of_an_unrelated_issue_is_not_reachable(conn, env, iid):
    a = _sent(conn, iid, state="after")
    _promote(conn, iid)
    other = tracker.create(conn, "남의 이슈", size="M")
    for op in ("mine/undo", "mine/take", "mine/move"):
        code, obj = _act(env, conn, other, op, a["mid"], to=str(other + 100))
        assert (code, obj["error"]) == (404, sentact.NO_ROW), (op, obj)
    assert _row(conn, a["id"])["state"] == "after"


def _flow_st(conn, iid, memo=None):
    import talkview
    return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents={},
                               memo={} if memo is None else memo, now=1.0)


def test_old_number_changes_redraw_the_new_number_flow(conn, env, iid):
    a = _sent(conn, iid, state="after")
    new = _promote(conn, iid)
    other = tracker.create(conn, "남의 이슈", size="S")
    b = tracker.add_session_chat(conn, other, sd.SID, "c0000000b", "socket", "남의 글", [], state="after")
    before = _flow_st(conn, new)
    tracker.set_session_chat_state(conn, b, "withdrawn")
    assert _flow_st(conn, new) == before                          # 남의 이슈 글은 안 건드린다
    tracker.set_session_chat_fate(conn, a["id"], "stop")            # 상태·갱신 시각은 그대로 — 관계 도장만 본다
    fated = _flow_st(conn, new)
    assert fated != before
    assert _act(env, conn, new, "mine/undo", a["mid"])[0] == 200
    assert _flow_st(conn, new) != fated


def test_flow_stamp_looks_up_the_numbers_once_per_request(conn, env, iid):
    _sent(conn, iid, state="after")
    seen, memo = [], {}
    first = _flow_st(conn, iid, memo)
    conn.set_trace_callback(seen.append)
    try:
        assert _flow_st(conn, iid, memo) == first
    finally:
        conn.set_trace_callback(None)
    assert not [s for s in seen if "migrate_map" in s]            # 같은 요청의 다음 회차는 번호를 다시 안 묻는다


# ── 마지막 고침 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
def test_cancel_of_a_rewritten_message_parked_for_the_next_session_gives_only_my_words(conn, env, iid, tmp_path, monkeypatch, op):
    """받아 둔 글은 `sid` 가 비어 앞 글을 다시 못 찾는다 — 그래도 콘솔이 붙인 「…대신 이 글을 따른다.」 줄은 글 칸에 안 온다."""
    a = _solo(conn, iid, tmp_path, monkeypatch)
    monkeypatch.setattr(tracker, "relay_active", lambda c, i: True)
    obj = env.send(conn, iid, "고친 글", hold=0.0, swap=a["mid"])[1]
    row = _row(conn, obj["chat_id"])
    assert (row["sid"], row["state"]) == ("", "held") and sentact.split_swap(row["text"])[0]
    got = _act(env, conn, iid, op, obj["mid"])[1]
    assert (got["did"], got["text"], got["swap"]) == ("cancel", "고친 글", a["mid"])


def test_cancel_keeps_a_line_the_person_wrote_in_that_shape(conn, env, iid):
    """반대쪽 — 가리키는 앞 글이 없으면 사람이 같은 꼴을 직접 쓴 것이다."""
    text = "「없는 글」 대신 이 글을 따른다.\n본문"
    mid = env.send(conn, iid, text)[1]["mid"]
    assert _undo(env, conn, iid, mid)["text"] == text


def test_clear_stop_reads_no_further_than_the_first_ended_turn(conn, env, iid, tmp_path, monkeypatch):
    """멈춘 글이 쌓여도 기록은 끝난 턴을 만날 때까지만 읽는다. 도는 턴의 글은 그대로 비운다."""
    mids = ["c0000000%d" % n for n in (1, 2, 3)]
    olds = [_sent(conn, iid, f"옛 글 {n}", mid) for n, mid in enumerate(mids)]
    for o in olds:
        _age(conn, o["id"])
        tracker.set_session_chat_fate(conn, o["id"], "stop")
    ended = [r for n, mid in enumerate(mids) for r in (_opens(mid, pid=f"q{n}", at=2), td.turn_end(ts=T(3)))]
    _cap()
    a = _sent(conn, iid)
    _record(tmp_path, monkeypatch, *ended, _opens(a["mid"], at=4))
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    seen, reach = [], sentact.reach
    monkeypatch.setattr(sentact, "reach", lambda path, row, **kw: seen.append(row["mid"]) or reach(path, row, **kw))
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True})
    assert _row(conn, a["id"])["fate"] == "" and [_row(conn, o["id"])["fate"] for o in olds] == ["stop"] * 3
    assert seen == [a["mid"], mids[-1]]


def test_clear_stop_goes_by_when_it_was_handed_over_not_by_row_number(conn, env, iid, tmp_path, monkeypatch):
    """임시저장과 「끝난 뒤」 글은 번호를 먼저 받고 나중에 간다 — 번호가 큰 글의 턴이 끝났다고 그쳐서는 안 된다."""
    _cap()
    a = _sent(conn, iid)                                       # 먼저 번호를 받고 나중에 넘어간 글
    b = _sent(conn, iid, "번호는 크지만 먼저 간 글", "c00000009")
    _age(conn, b["id"])
    tracker.set_session_chat_fate(conn, b["id"], "stop")
    _record(tmp_path, monkeypatch, _opens("c00000009", pid="q9", at=2), td.turn_end(ts=T(3)), _opens(a["mid"], at=4))
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"
    assert _act(env, conn, iid, "stop/cancel") == (200, {"ok": True})
    assert (_row(conn, a["id"])["fate"], _row(conn, b["id"])["fate"]) == ("", "stop")
