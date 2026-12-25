"""같은 글을 두 번 받지 않기(이슈 #20705) — 화면이 보내기의 답을 못 받으면 같은 열쇠(`once`)로 그 글이 어떻게 됐는지 묻는다(`again=1`).

지키는 것: 물음은 아무것도 안 만들고 안 바꾼다(모르는 열쇠면 409 `unknown`) · 사람이 다시 누른 것은 처음 글이 갔으면 그 글의 답이고, 아무
데도 안 갔으면 새로 간다 · 들어갔는지 모르면 200 이 아니다 · 취소한 글이면 `withdrawn` 을 답해 화면이 글을 돌려준다 · 열쇠가 없는 글은
지금 그대로다 · 취소와 다시 쓰기의 물음(`ask=1`)은 이미 거둔 글일 때만 글을 준다."""
import threading
import time

import pytest

import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker
import transcript
from test_chathold import Env, _row
from test_sentact_acts import _act, _drops, _shared, _solo, _undo, env, iid, _kst  # noqa: F401
from test_tempsec_send import ONCE as TEMP_ONCE, _Env, _all_sec, _op, _sec, _wait_send

ONCE, KEY2 = "0123456789abcdef0123", "f" * 20


def _send(env, conn, iid, text="한 번만", *, once=ONCE, **kw):
    """`Env.send` 에 열쇠를 더한 것 — 안에서 부르는 길이 아니라 폼 칸이다."""
    form = {"sid": [kw.pop("sid", sd.SID)], "text": [text], "once": [once], **{k: [kw.pop(k)] for k in ("when", "swap") if k in kw}}
    kw = {"hold": 0.0, "now": sd.NOW, **kw}
    return sessionchat.send(conn, iid, form, kw.pop("files", []), agents=sd.live(), agents_err="", agents_all=env.agents_all, resume=env.resume,
                            lookup=env.lookup, post=env.post, sock_exists=lambda p: True, guard=env.guard, spawn=env.spawned.append,
                            registry=lambda: env.deps().registry, **kw)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0]


def _same(env, conn, iid, first, state, **kw):
    """같은 열쇠로 다시 — 처음 행의 답이고 행 수, 소켓, 깨우기가 그대로다."""
    was = (_count(conn), len(env.posts), len(env.spawned), len(env.resumes))
    code, again = _send(env, conn, iid, **kw)
    assert (code, again["mid"], again["state"], again["again"]) == (200, first["mid"], state, True), again
    assert (_count(conn), len(env.posts), len(env.spawned), len(env.resumes)) == was
    return again


def test_repeat_while_it_is_held_and_after_it_went(conn, env, iid):
    code, first = _send(env, conn, iid, hold=5.0)
    assert (code, first["state"]) == (200, "hold") and _row(conn, first["chat_id"])["once"] == ONCE
    again = _same(env, conn, iid, first, "hold", hold=5.0)
    assert (again["due"], again["due_ms"]) == (first["due"], first["due_ms"])
    env.tick()
    assert len(env.posts) == 1
    assert "due_ms" not in _same(env, conn, iid, first, "sent", hold=5.0)


def test_repeat_of_one_that_went_at_once(conn, env, iid):
    _same(env, conn, iid, _send(env, conn, iid)[1], "sent")


def test_repeat_of_after_and_of_waking(conn, tmp_path, iid):
    busy = Env(tmp_path, up={sd.SID: "busy"})
    _same(busy, conn, iid, _send(busy, conn, iid, when="after")[1], "after", when="after")
    asleep = Env(tmp_path, up={})
    first = _send(asleep, conn, iid, once=KEY2)[1]
    try:
        assert first["state"] == "waking"
        _same(asleep, conn, iid, first, "waking", once=KEY2)
    finally:
        sessionchat._release_wake(sd.SID, False)


def test_repeat_of_one_in_the_wake_line(conn, env, iid, monkeypatch):
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body: True)
    _same(env, conn, iid, _send(env, conn, iid)[1], "held")


def test_repeat_of_one_parked_for_the_next_session(conn, env, iid, monkeypatch):
    monkeypatch.setattr(tracker, "relay_active", lambda c, i: True)
    first = _send(env, conn, iid)[1]
    assert first["parked"] == 1
    _same(env, conn, iid, first, "held")


def test_repeat_of_one_put_off_by_the_limit(conn, env, iid):
    kw = {"hold_on_limit": True, "limit": lambda *a: True}
    first = _send(env, conn, iid, **kw)[1]
    assert first["state"] == "sched"
    _same(env, conn, iid, first, "sched", **kw)


def test_repeat_of_a_failed_one_says_why(conn, env, iid):
    env.fail = 1
    code, first = _send(env, conn, iid)
    assert (code, first["state"]) == (502, "failed")
    code, again = _ask(env, conn, iid)
    assert (code, again["mid"], again["state"]) == (200, first["mid"], "failed") and "연결 실패" in again["error"] and not again.get("unsure")


def test_repeat_of_one_that_may_have_gone_in_is_unsure(conn, env, iid, monkeypatch):
    first = _send(env, conn, iid)[1]
    tracker.set_session_chat_state(conn, first["chat_id"], "failed", reason=f"{sessionchat.UNSURE_FAIL} — 답이 없다")
    code, again = _ask(env, conn, iid)
    assert (code, again["mid"], again["state"], again["unsure"]) == (200, first["mid"], "failed", True)


@pytest.mark.parametrize("sock", [True, False])
def test_repeat_of_one_sent_to_the_next_session(conn, env, iid, monkeypatch, sock):
    """인계 중 새 세대로 바꿔 보낸 글 — 행이 새 세대 `sid` 로 섰으니 답에 그 `sid` 를 싣는다."""
    monkeypatch.setattr(sessionchat, "_relay_target", lambda *a, **kw: (sd.SID2, {"bg_id": sd.SID2[:8]}))
    monkeypatch.setattr(sessionchat, "_round_n", lambda *a: 2)
    env.up = {sd.SID2: "idle"} if sock else {}
    first = _send(env, conn, iid)[1]
    code, again = _ask(env, conn, iid)
    assert (code, again["mid"], again["state"]) == (200, first["mid"], "sent" if sock else "failed")
    assert again["sid"] == (sd.SID2 if sock else sd.SID)


def test_repeat_after_the_cancel_gives_withdrawn(conn, env, iid):
    """취소한 뒤에 늦게 온 같은 열쇠가 새 글을 만들면 취소한 글이 간다."""
    first = _send(env, conn, iid, hold=5.0)[1]
    assert _undo(env, conn, iid, first["mid"])["did"] == "cancel"
    _same(env, conn, iid, first, "withdrawn", hold=5.0)
    env.tick()
    assert env.posts == []


def test_repeat_of_one_moved_elsewhere_says_so(conn, env, iid):
    """옮긴 글도 여기서는 거둔 행이다 — 가르지 않으면 화면이 글을 돌려줘 두 번 간다."""
    first = _send(env, conn, iid, hold=5.0)[1]
    assert "moved" not in _same(env, conn, iid, first, "hold", hold=5.0)
    tracker.set_session_chat_state(conn, first["chat_id"], "withdrawn")
    tracker.set_session_chat_fate(conn, first["chat_id"], "move", 1)
    assert _same(env, conn, iid, first, "withdrawn", hold=5.0)["moved"] is True


def test_repeat_while_the_first_is_still_being_sent_waits_for_it(conn, env, iid):
    """답이 늦은 것이면 처음 요청이 아직 돈다 — 소켓에 넣고 행을 쓰기 전이라 표만 보면 새 글로 보인다. 끝나길 기다려 그 답을 준다."""
    inside, go, got = threading.Event(), threading.Event(), []
    plain = env.post

    def slow(sock, body, **kw):
        plain(sock, body, **kw)
        inside.set()
        assert go.wait(10)
    env.post = slow

    def run():
        c = tracker.connect()
        try:
            got.append(_send(env, c, iid))
        finally:
            c.close()
    a = threading.Thread(target=run)
    a.start()
    assert inside.wait(10)
    b = threading.Thread(target=run)
    b.start()
    b.join(0.3)
    assert b.is_alive() and len(env.posts) == 1
    go.set()
    a.join(10), b.join(10)
    assert len(env.posts) == 1 and len({o["mid"] for _c, o in got}) == 1 and _count(conn) == 1
    assert sessionchat._ONCE_NOW == {}


def test_repeat_keeps_the_files_and_the_replaced_message(conn, env, iid):
    old = _send(env, conn, iid, "앞 글", once=KEY2)[1]
    first = _send(env, conn, iid, "고친 글", swap=old["mid"], hold=5.0)[1]
    before = dict(_row(conn, old["chat_id"]))
    _same(env, conn, iid, first, "hold", text="고친 글", swap=old["mid"], hold=5.0)
    assert _row(conn, old["chat_id"]) == before and before["fate_row"] == first["chat_id"]


def test_other_key_and_no_key_are_new_messages(conn, env, iid):
    """열쇠가 비면 지금 그대로다 — 옛 행은 모두 빈 열쇠다."""
    mids = {_send(env, conn, iid, once=k)[1]["mid"] for k in (ONCE, KEY2, "", "")}
    assert len(mids) == 4 and len(env.posts) == 4


def test_refused_message_leaves_the_key_free(conn, env, iid):
    env.guard = lambda c, who, resume: "다른 세션이 있다"
    assert _send(env, conn, iid)[0] == 409
    env.guard = None
    assert _send(env, conn, iid)[1]["state"] == "sent"


def test_bad_key_is_refused_before_anything(conn, env, iid):
    assert _send(env, conn, iid, once="글")[0] == 400 and _count(conn) == 0


def test_same_key_of_another_issue_is_its_own(conn, env, iid):
    other = sd.issue_with_session(conn)
    assert _send(env, conn, iid)[1]["mid"] != _send(env, conn, other)[1]["mid"]


@pytest.mark.parametrize("status", ["busy", "idle"])
def test_asking_again_for_a_cancelled_temp_message_gives_withdrawn(conn, _no_temp_give_thread, status):
    """맡기는 칸은 취소한 뒤 같은 열쇠로 다시 맡길 수 있다(`test_tempsec_send`). 대화의 되묻기(`again=1`)는 새로 맡기는 것이 아니다."""
    sec, e = _sec(conn), _Env(status)
    first = _wait_send(conn, sec, env=e, agents_all=_all_sec)[1]
    assert _op(conn, sec, first["mid"], env=e)[1]["did"] == "cancel"
    n = _count(conn)
    form = {"text": ["타워 디스크 봐 줘"], "when": ["temp"], "once": [TEMP_ONCE], "again": ["1"]}
    code, again = sessionchat.send(conn, sec, form, [], agents=sd.live(), agents_err="", agents_all=_all_sec, resume=None, now=time.time(),
                                   lookup=e.lookup, post=e.post, sock_exists=lambda p: True, hold=5.0)
    assert (code, again["state"], again["mid"]) == (200, "withdrawn", first["mid"]) and _count(conn) == n


# ── 묻기만 하는 요청(`again=1`·`ask=1`)은 아무것도 안 만들고 안 바꾼다(리뷰 2회차) ────────────────────────────────────

def _ask(env, conn, iid, **kw):
    """화면의 되묻기 — 열쇠만 싣는다. 글과 파일은 없다."""
    was = (_count(conn), len(env.posts), len(env.spawned), len(env.resumes))
    form = {"sid": [sd.SID], "once": [kw.pop("once", ONCE)], "again": ["1"], **{k: [v] for k, v in kw.items()}}
    got = sessionchat.send(conn, iid, form, [], agents=sd.live(), agents_err="", agents_all=env.agents_all, resume=env.resume,
                           lookup=env.lookup, post=env.post, sock_exists=lambda p: True, guard=env.guard, spawn=env.spawned.append,
                           registry=lambda: env.deps().registry, hold=0.0, now=sd.NOW)
    assert (_count(conn), len(env.posts), len(env.spawned), len(env.resumes)) == was
    return got


@pytest.mark.parametrize("form", [{}, {"text": "한 번만"}, {"text": "한 번만", "when": "kept"}, {"text": "한 번만", "when": "sched"},
                                  {"text": "한 번만", "when": "temp"}, {"text": "한 번만", "once": ""}])
def test_question_about_an_unknown_key_creates_nothing(conn, env, iid, form):
    """관제소가 소켓에 넣고 행을 쓰기 전에 죽었거나, 거절해 행이 없다 — 물음이 글을 보내면 두 번 가거나 취소한 글이 간다."""
    code, got = _ask(env, conn, iid, **form)
    assert code == (400 if form.get("once") == "" else 409), got
    assert got["error"] and not got.get("mid") and (code == 400 or got["unknown"] is True)
    assert _send(env, conn, iid)[1]["state"] == "sent"             # 그 뒤 사람이 누른 다시 보내기는 간다


def test_question_tells_the_state_without_a_text(conn, env, iid):
    env.fail = 1
    failed = _send(env, conn, iid, once=KEY2)[1]
    code, got = _ask(env, conn, iid, once=KEY2)
    assert (code, got["state"], got["mid"]) == (200, "failed", failed["mid"]) and "연결 실패" in got["error"]
    assert _row(conn, got["chat_id"])["once"] == KEY2      # 물음은 열쇠도 안 비운다
    first = _send(env, conn, iid, hold=5.0)[1]
    code, got = _ask(env, conn, iid)
    assert (code, got["state"], got["mid"]) == (200, "hold", first["mid"])


def test_real_press_after_a_failure_sends_anew(conn, env, iid):
    """못 간 글은 아무 데도 안 갔다 — 사람이 다시 누르면 새로 간다. 갔다고 답하면 화면이 글을 지운다."""
    env.fail = 1
    first = _send(env, conn, iid)[1]
    code, again = _send(env, conn, iid)
    assert (code, again["state"]) == (200, "sent") and again["mid"] != first["mid"] and "again" not in again
    assert len(env.posts) == 1 and _count(conn) == 2
    _same(env, conn, iid, again, "sent")                           # 세 번째는 이미 간 글의 답이다


def test_real_press_after_an_unsure_failure_says_so(conn, env, iid):
    first = _send(env, conn, iid)[1]
    tracker.set_session_chat_state(conn, first["chat_id"], "failed", reason=f"{sessionchat.UNSURE_FAIL} — 답이 없다")
    n, posts = _count(conn), len(env.posts)
    code, again = _send(env, conn, iid)
    assert (code, again["state"], again["mid"], again["unsure"]) == (502, "failed", first["mid"], True) and "답이 없다" in again["error"]
    assert (_count(conn), len(env.posts)) == (n, posts)


def test_real_press_after_it_was_resent_elsewhere_says_it_went(conn, env, iid):
    """못 간 글을 대화에서 이미 다시 보냈다 — 또 보내면 두 번 간다."""
    env.fail = 1
    _send(env, conn, iid)
    old = conn.execute("SELECT id FROM issue_session_chat").fetchone()[0]
    new = tracker.add_session_chat(conn, iid, sd.SID, "c0000000f", "socket", "한 번만", [], resend_of=old)
    n, posts = _count(conn), len(env.posts)
    code, again = _send(env, conn, iid)
    assert (code, again["state"], again["mid"], again["chat_id"]) == (200, "sent", "c0000000f", new)
    assert (_count(conn), len(env.posts)) == (n, posts)


@pytest.mark.parametrize("hold", [0.0, 5.0])
def test_give_slip_pressed_again_after_the_round_came_up(conn, _no_temp_give_thread, monkeypatch, hold):
    """맡기는 칸 — 회차 사이라 못 갔고 글은 칸에 남았다. 새 회차가 뜬 뒤 같은 열쇠로 다시 누르면 정말 간다."""
    sec, e = _sec(conn), _Env("idle")

    def press():
        form = {"text": ["타워 디스크 봐 줘"], "when": ["temp"], "once": [TEMP_ONCE]}
        return sessionchat.send(conn, sec, form, [], agents=sd.live(), agents_err="", agents_all=_all_sec, resume=None, now=time.time(),
                                lookup=e.lookup, post=e.post, sock_exists=lambda p: True, hold=hold)
    if hold:                                                       # 5초를 들고 있다 넘기는 때 못 갔고, 첫 답은 잃었다
        first = press()[1]
        tracker.set_session_chat_state(conn, first["chat_id"], "failed", reason=sessionchat.RELAY_NOT_UP)
    else:
        plain, e.post = e.post, lambda *a, **kw: (_ for _ in ()).throw(sessionchat.peersock.PeerError("연결 실패"))
        code, first = press()
        assert (code, first["state"]) == (502, "failed")
        e.post = plain
    code, again = press()
    assert code == 200 and again["mid"] != first["mid"] and again["state"] == ("hold" if hold else "sent"), again
    assert len(e.posts) == (0 if hold else 1)
    row = _row(conn, again["chat_id"])
    assert row["once"] == TEMP_ONCE
    assert press()[1]["mid"] == again["mid"]


# ── 옛 열쇠를 다시 눌렀는데 그 글이 다른 길로 이미 나갔다(리뷰 3회차) ──────────────────────────────────────────────

def _nothing_new(env, conn, iid, **kw):
    """같은 열쇠의 누름 — 행과 소켓과 깨우기가 그대로고 열쇠도 그대로다."""
    was = (_count(conn), len(env.posts), len(env.spawned), len(env.resumes))
    code, got = _send(env, conn, iid, **kw)
    assert (_count(conn), len(env.posts), len(env.spawned), len(env.resumes)) == was, got
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat WHERE once=?", (kw.get("once", ONCE),)).fetchone()[0] == 1
    return code, got


def test_real_press_after_the_failed_one_was_moved_does_not_send_here(conn, env, iid):
    """(a) 못 간 글을 다른 대화로 옮겼다 — 옛 열쇠로 여기에도 보내면 두 번 간다."""
    old = _failed(env, conn, iid)
    other = sd.issue_with_session(conn)
    assert _act(env, conn, iid, "mine/move", old["mid"], to=str(other))[0] == 200
    row = dict(conn.execute("SELECT state, fate, fate_row FROM issue_session_chat WHERE mid=?", (old["mid"],)).fetchone())
    assert (row["state"], row["fate"]) == ("failed", "move")
    code, got = _nothing_new(env, conn, iid)
    assert (code, got["state"], got["mid"], got["moved"]) == (200, "withdrawn", old["mid"], True) and "error" not in got
    tracker.set_session_chat_state(conn, row["fate_row"], "failed", reason="x")      # 옮겨 간 곳에서도 못 갔다
    code, got = _nothing_new(env, conn, iid)
    assert (code, got["moved"]) == (409, True) and "옮긴" in got["error"] and not got.get("mid")


def test_real_press_after_the_resend_may_have_gone_in_is_unsure(conn, env, iid):
    """(b) 대화의 「다시 보내기」가 들어갔는지 모르게 졌다 — 옛 열쇠가 새로 보내면 두 번 갈 수 있다."""
    old = _failed(env, conn, iid)
    plain = env.post

    def silent(sock, body, **kw):
        raise sessionchat.peersock.Unsure("답이 없다")
    env.post = silent
    new = _act(env, conn, iid, "resend", old["mid"])[1]
    env.post = plain
    assert (new["state"], new["unsure"]) == ("failed", True)
    code, got = _nothing_new(env, conn, iid)
    assert (code, got["state"], got["mid"], got["unsure"]) == (502, "failed", new["mid"], True)


def test_real_press_after_the_resend_also_failed_sends_once(conn, env, iid):
    """반대쪽 — 처음 글도 다시 보낸 글도 안 간 것을 안다. 누르면 정말 한 번 간다."""
    old = _failed(env, conn, iid)
    env.fail = 1
    assert _act(env, conn, iid, "resend", old["mid"])[1]["state"] == "failed"
    code, got = _send(env, conn, iid)
    assert (code, got["state"]) == (200, "sent") and len(env.posts) == 1
    _same(env, conn, iid, got, "sent")


def test_real_press_after_the_failed_resend_was_moved_does_not_send_here(conn, env, iid):
    """다시 보낸 글이 못 가 그것을 다른 대화로 옮겼다 — 처음 행에는 자취가 없다."""
    old = _failed(env, conn, iid)
    env.fail = 1
    new = _act(env, conn, iid, "resend", old["mid"])[1]
    other = sd.issue_with_session(conn)
    assert _act(env, conn, iid, "mine/move", new["mid"], to=str(other))[0] == 200
    code, got = _nothing_new(env, conn, iid)
    assert (code, got["moved"], got["mid"]) == (200, True, new["mid"])


def test_real_press_while_the_resend_is_on_its_way_waits_for_it(conn, env, iid):
    """(c) 다시 보내기가 소켓에 넣고 행을 쓰기 전이다 — 표만 보면 다시 보낸 적이 없다. 끝나길 기다려 그 글의 답을 준다."""
    old = _failed(env, conn, iid)
    inside, go, resent, pressed = threading.Event(), threading.Event(), [], []
    plain = env.post

    def slow(sock, body, **kw):
        plain(sock, body, **kw)
        if not inside.is_set():
            inside.set()
            assert go.wait(10)
    env.post = slow

    def run(into, call):
        c = tracker.connect()
        try:
            into.append(call(c))
        finally:
            c.close()
    a = threading.Thread(target=run, args=(resent, lambda c: _act(env, c, iid, "resend", old["mid"])))
    a.start()
    assert inside.wait(10)
    b = threading.Thread(target=run, args=(pressed, lambda c: _send(env, c, iid)))
    b.start()
    b.join(0.3)
    waited = b.is_alive()
    go.set()
    a.join(10), b.join(10)
    assert not a.is_alive() and not b.is_alive()
    assert waited and len(env.posts) == 1 and _count(conn) == 2
    assert pressed[0][0] == 200 and pressed[0][1]["mid"] == resent[0][1]["mid"]


def test_give_slip_pressed_again_after_the_cancelled_one_was_moved(conn, _no_temp_give_thread):
    """맡기는 칸 — 거둔 행이라도 옮긴 글이면 새로 맡기지 않는다."""
    sec, e = _sec(conn), _Env("busy")

    def press():
        form = {"text": ["타워 디스크 봐 줘"], "when": ["temp"], "once": [TEMP_ONCE]}
        return sessionchat.send(conn, sec, form, [], agents=sd.live(), agents_err="", agents_all=_all_sec, resume=None, now=time.time(),
                                lookup=e.lookup, post=e.post, sock_exists=lambda p: True, hold=5.0)
    first = press()[1]
    other = sd.issue_with_session(conn)
    dest = tracker.add_session_chat(conn, other, sd.SID, "c0000000e", "socket", "타워 디스크 봐 줘", [], state="hold")
    tracker.set_session_chat_state(conn, first["chat_id"], "withdrawn")
    tracker.set_session_chat_fate(conn, first["chat_id"], "move", dest)
    n = _count(conn)
    code, got = press()
    assert (code, got["mid"], got["state"], got["moved"]) == (200, first["mid"], "withdrawn", True) and _count(conn) == n
    tracker.set_session_chat_state(conn, dest, "withdrawn")
    code, got = press()
    assert (code, got["moved"]) == (409, True) and got["error"] and _count(conn) == n and e.posts == []


# ── 다시 보내기의 물음 ─────────────────────────────────────────────────────────────────────────────────────────────

def _failed(env, conn, iid):
    env.fail = 1
    return _send(env, conn, iid)[1]


def test_resend_question_sends_nothing(conn, env, iid):
    old = _failed(env, conn, iid)
    n, posts = _count(conn), len(env.posts)
    code, got = _act(env, conn, iid, "resend", old["mid"], again="1")
    assert (code, got["unknown"]) == (409, True) and (_count(conn), len(env.posts)) == (n, posts)
    code, got = _act(env, conn, iid, "resend", old["mid"])         # 사람이 누른 것은 간다
    assert (code, got["state"]) == (200, "sent") and _count(conn) == n + 1
    code, said = _act(env, conn, iid, "resend", old["mid"], again="1")
    assert (code, said["late"], said["mid"]) == (200, "resent", got["mid"]) and _count(conn) == n + 1


def test_resend_question_tells_that_it_failed_or_was_taken_back(conn, env, iid):
    old = _failed(env, conn, iid)
    env.fail = 1
    new = _act(env, conn, iid, "resend", old["mid"])[1]
    assert new["state"] == "failed" and new["mid"] != old["mid"]
    n = _count(conn)
    code, got = _act(env, conn, iid, "resend", old["mid"], again="1")
    assert (code, got["state"], got["mid"]) == (200, "failed", new["mid"]) and "연결 실패" in got["error"]
    cid = conn.execute("SELECT id FROM issue_session_chat WHERE mid=?", (new["mid"],)).fetchone()[0]
    tracker.set_session_chat_state(conn, cid, "withdrawn")
    assert _act(env, conn, iid, "resend", old["mid"], again="1")[1]["state"] == "withdrawn" and _count(conn) == n


# ── 취소와 다시 쓰기의 물음 ───────────────────────────────────────────────────────────────────────────────────────────

def _whole(conn):
    return ([dict(r) for r in conn.execute("SELECT * FROM issue_session_chat ORDER BY id")],
            [dict(r) for r in conn.execute("SELECT * FROM session_ctl ORDER BY id")])


@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
def test_question_gives_the_text_only_when_it_was_taken_back(conn, env, iid, op):
    first = _send(env, conn, iid, "돌려받을 글", hold=5.0)[1]
    was = _whole(conn)
    code, got = _act(env, conn, iid, op, first["mid"], ask="1", saw="undo")
    assert (code, got["did"], got["state"], got["text"]) == (200, "", "hold", "") and _whole(conn) == was      # 안 닿은 취소다 — 묻는 것이 취소하지 않는다
    assert _undo(env, conn, iid, first["mid"])["did"] == "cancel"
    was = _whole(conn)
    code, got = _act(env, conn, iid, op, first["mid"], ask="1")
    assert (code, got["did"], got["text"]) == (200, "cancel", "돌려받을 글") and _whole(conn) == was


@pytest.mark.parametrize("op", ["mine/undo", "mine/take"])
def test_question_does_not_stop_a_running_turn(conn, env, iid, op, tmp_path, monkeypatch):
    """어제 못 닿은 취소를 오늘 묻는다 — 그 글이 연 턴이 아직 돈다. 사람이 누른 취소는 그 턴을 멈춘다."""
    a = _solo(conn, iid, tmp_path, monkeypatch)
    was = _whole(conn)
    code, got = _act(env, conn, iid, op, a["mid"], ask="1")
    assert (code, got["did"], got["state"], got["text"]) == (200, "", "sent", "") and _whole(conn) == was and env.posts == []
    assert sessionctl.press(sd.SID) is None
    assert _undo(env, conn, iid, a["mid"])["did"] == "stop"        # 진짜 누름은 그대로다
    was = _whole(conn)
    assert _act(env, conn, iid, op, a["mid"], ask="1", saw="undo")[1]["did"] == "stop" and _whole(conn) == was


def test_question_does_not_ask_to_drop(conn, env, iid, tmp_path, monkeypatch):
    a = _shared(conn, iid, tmp_path, monkeypatch)
    assert _act(env, conn, iid, "mine/undo", a["mid"], ask="1")[1]["did"] == "" and _drops(conn) == []
    assert _undo(env, conn, iid, a["mid"])["did"] == "drop"
    got = _act(env, conn, iid, "mine/undo", a["mid"], ask="1", saw="undo")[1]
    assert (got["did"], got["late"]) == ("drop", "read") and len(_drops(conn)) == 1


def test_question_with_how_all_stops_nothing(conn, env, iid, tmp_path, monkeypatch):
    a = _solo(conn, iid, tmp_path, monkeypatch)
    was = _whole(conn)
    assert _act(env, conn, iid, "mine/undo", a["mid"], ask="1", how="all")[1]["did"] == "" and _whole(conn) == was


def test_question_about_a_moved_message_leaves_it_there(conn, env, iid):
    """옮긴 글을 물었다 — 거둔 행이지만 글은 다른 대화에 있다. 돌려주면 두 번 간다."""
    first = _send(env, conn, iid, hold=5.0)[1]
    other = sd.issue_with_session(conn)
    dest = tracker.add_session_chat(conn, other, sd.SID, "c0000000d", "socket", "한 번만", [], state="hold")
    tracker.set_session_chat_state(conn, first["chat_id"], "withdrawn")
    tracker.set_session_chat_fate(conn, first["chat_id"], "move", dest)
    was = _whole(conn)
    code, got = _act(env, conn, iid, "mine/undo", first["mid"], ask="1")
    assert (code, got["did"], got["late"], got["text"], got["moved"]["st"]) == (200, "", "moved", "", "hold") and _whole(conn) == was


@pytest.mark.parametrize("resent", [True, False])
def test_give_slip_pressed_again_after_a_kill_took_the_message(conn, _no_temp_give_thread, resent):
    """세션을 끄며 거둔 글 — 대화에서 이미 다시 보냈으면 옛 열쇠가 또 보내지 않는다. 안 보냈으면 새로 보낸다."""
    sec, e = _sec(conn), _Env("idle")

    def press():
        form = {"text": ["타워 디스크 봐 줘"], "when": ["temp"], "once": [TEMP_ONCE]}
        return sessionchat.send(conn, sec, form, [], agents=sd.live(), agents_err="", agents_all=_all_sec, resume=None, now=time.time(),
                                lookup=e.lookup, post=e.post, sock_exists=lambda p: True, hold=0.0)
    first = press()[1]
    row = _row(conn, first["chat_id"])
    tracker.set_session_chat_state(conn, row["id"], "withdrawn", reason=transcript.WHY_KILLED)
    if resent:
        new = tracker.add_session_chat(conn, sec, row["sid"], "c0000000f", "socket", "타워 디스크 봐 줘", [], resend_of=row["id"])
    n = len(e.posts)
    code, again = press()
    assert code == 200, again
    if resent:
        assert (again["chat_id"], again["mid"], again["state"]) == (new, "c0000000f", "sent") and len(e.posts) == n
    else:
        assert again["mid"] != first["mid"] and again["state"] == "sent" and len(e.posts) == n + 1
