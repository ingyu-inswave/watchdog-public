"""이슈 #20676 판 4 — 부르는 자리. 보내기, 예약, 들고 있다 보내기, 받아쓰기, 끝난 뒤 보내기, 한도 깨우기, 조정자 부르기, 넘어가기가 닿는 PC 로는
부탁으로 가고, 길이 닫힌 동안은 기다리고, 기다림의 끝에는 PC 이름과 까닭이 선다. 다리는 `test_far_acts.Road` 다."""
import json
import time

import pytest

import chathold
import chatsched
import chatstt
import dispatch
import errand
import peersock
import pclink
import sessguard
import sessionchat
import sessionctl
import sessionwake
import tracker
import transcript
import work
from test_far_acts import RESUME, SOCK, road, still, wd  # noqa: F401 — 픽스처
from test_mirror_read import A, B, Pc, bound_agent, far_row, here, issue, local_record  # noqa: F401 — 픽스처

NOW = time.time()
AWAY = ("refused", {"code": "away", "reason": "코드를 맞추는 중이다"})


def far(conn, *alive, sid=A, age=0):
    iid = issue(conn, sid, pc="w1")
    pc = Pc("w1").live(*alive, age=age)
    pc.record(sid, json.dumps({"type": "user", "cwd": "/w/x"}) + "\n")
    pc.put(f"jobs/{sid[:8]}/state.json", json.dumps({"state": "done", "sessionId": sid, "cwd": "/only/on/w1"}))
    return iid


def deps(**over):
    kw = dict(agents={A[:8]: bound_agent(A, pc="w1", pid="w1:4242")}, agents_err="", agents_all=lambda: pytest.fail("이 PC 의 목록을 물었다"),
              registry=sessguard.registry_rows(), resume=RESUME, lookup=peersock.lookup, post=dispatch.post_chat, sock_exists=peersock.there,
              guard=None, on_woke=None, spawn=lambda fn: None)
    return chatsched.Deps(**{**kw, **over})


def chat(conn, iid, state, sid=A, **cols):
    cid = tracker.add_session_chat(conn, iid, sid, f"c{len(tracker.session_chats(conn, iid, sid)):08d}", "socket", "글", [], state=state)
    for k, v in cols.items():
        conn.execute(f"UPDATE issue_session_chat SET {k}=? WHERE id=?", (v, cid))
    conn.commit()
    return cid


def row(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for memo in (sessionwake._jobs, sessionchat._waking, sessionchat._AFTER_LAST):
        memo.clear()
    yield
    sessionwake._jobs.clear()
    sessionchat._waking.clear()


# ── 예약 보내기 ────────────────────────────────────────────────────────────

def sched(conn, iid, reason="", due=NOW):
    cid = chat(conn, iid, "sched", due=chatsched._iso(due), reason=reason)
    return cid, {"iid": iid, "chat_id": cid, "due": chatsched._iso(due)}


def fire(p, notes, *, now=NOW, limited=False, **over):
    return chatsched.run_sched(p, deps=deps(**over), limit=lambda *a: limited, now=now, notify_fail=lambda i, r, why: notes.append(why))


def test_예약_글은_닿는_PC_로_부탁으로_간다(road, conn, still):  # noqa: F811
    iid, notes = far(conn, far_row(A)), []
    cid, p = sched(conn, iid)
    assert fire(p, notes)[1:] == ("done", {"state": "sent", "sid": A})
    assert road.names() == ["chat"] and road.did[0][1]["sock"] == "/tmp/far.sock" and row(conn, cid)["state"] == "sent" and not notes


def test_한도로_선_다른_PC_의_세션도_여유를_기다린다(road, conn, still):  # noqa: F811
    cid, p = sched(conn, far(conn, far_row(A)))
    assert fire(p, [], limited=True)[1] == "held" and row(conn, cid)["reason"] == chatsched.LIMIT and road.did == []


@pytest.mark.parametrize("shut", ["길", "거울"])
def test_길이_닫힌_동안의_예약은_기다렸다_간다(road, conn, still, shut):  # noqa: F811
    iid, notes = far(conn, far_row(A), age=0 if shut == "길" else 60), []
    cid, p = sched(conn, iid)
    if shut == "길":
        road.tell(up=False, why="코드를 맞추는 중이다")
    for _tick in range(3):
        _v, state, got = fire(p, notes)
        assert state == "held" and got["reason"].startswith("w1")
    assert row(conn, cid)["state"] == "sched" and not notes and road.did == []
    road.tell()
    Pc("w1").live(far_row(A))
    assert fire(p, notes)[1] == "done" and row(conn, cid)["state"] == "sent" and road.names() == ["chat"]


def test_보내는_순간에_닫힌_길도_기다린다(road, conn, still):  # noqa: F811
    cid, p = sched(conn, far(conn, far_row(A)))
    road.say = lambda *a: AWAY
    notes = []
    assert fire(p, notes)[1] == "held" and row(conn, cid)["state"] == "sched" and not notes


def test_기다림의_끝에_PC_이름과_까닭이_선다(road, conn, still):  # noqa: F811
    cid, p = sched(conn, far(conn, far_row(A)))
    road.tell(state=pclink.CUT)
    notes = []
    assert fire(p, notes, now=NOW + chatsched.LATE_MAX_SEC + 1)[1] == "done"
    assert row(conn, cid)["state"] == "failed" and "w1 에 지금 일을 시킬 수 없다" in notes[0] and "콘솔이 그동안" not in notes[0]


def test_한도로_미룬_글도_닫힌_길을_끝없이_기다리지_않는다(road, conn, still):  # noqa: F811
    """한도 기다림에는 상한이 없다 — 여유가 난 뒤에 길이 닫혀 있으면 보통 예약이 된다."""
    iid = far(conn, far_row(A))
    cid, p = sched(conn, iid, reason=chatsched.LIMIT, due=NOW - 9 * 3600)
    road.tell(up=False)
    notes = []
    assert fire(p, notes)[1] == "done" and not notes
    got = row(conn, cid)
    assert (got["state"], got["reason"], got["due"]) == ("sched", "", chatsched._iso(NOW))
    p2 = json.loads(conn.execute("SELECT payload FROM work WHERE kind=? ORDER BY id DESC LIMIT 1", (chatsched.KIND,)).fetchone()[0])
    assert fire(p2, notes)[1] == "held" and fire(p, notes)[1] == "done" and not notes
    fire(p2, notes, now=NOW + chatsched.LATE_MAX_SEC + 5)
    assert row(conn, cid)["state"] == "failed" and "w1" in notes[0]


def test_끝난_세션의_예약은_그_PC_의_폴더로_이어_띄운다(road, conn, still):  # noqa: F811
    iid = far(conn)
    cid, p = sched(conn, iid)
    go = []
    assert fire(p, [], spawn=go.append)[1] == "done" and row(conn, cid)["state"] == "waking"
    job = sessionwake._jobs[A]["job"]
    assert job["cwd"] == "/only/on/w1" and sessionchat._call_resume(RESUME, A, "글", job["cwd"])[0] is True
    assert road.did == [("resume", {"session_id": A, "prompt": "글", "cwd": "/only/on/w1"})]


def test_지금_보내기는_닫힌_길의_까닭을_바로_보인다(road, conn, still):  # noqa: F811
    iid = far(conn, far_row(A))
    cid, _p = sched(conn, iid)
    road.tell(up=False)
    code, obj = chatsched.fire_now(conn, iid, row(conn, cid), deps(), now=NOW, limit=lambda *a: False)
    assert code == 409 and obj["elsewhere"] == "w1" and "wait" not in obj and row(conn, cid)["state"] == "sched"


# ── 대화 보내기 ────────────────────────────────────────────────────────────

def send(conn, iid, **kw):
    d = deps()
    return sessionchat.send(conn, iid, {"sid": [A], "text": ["글"]}, [], agents=d.agents, agents_err="", agents_all=d.agents_all, resume=RESUME,
                            **{"spawn": lambda fn: None, **kw})


def test_대화_글은_닿는_PC_로_가고_폴더를_이_PC_에서_안_찾는다(road, conn, still):  # noqa: F811
    iid = far(conn, far_row(A))
    assert send(conn, iid)[1]["state"] == "sent" and road.names() == ["chat"]
    Pc("w1").live()
    code, obj = send(conn, iid)
    assert (code, obj["state"]) == (200, "waking") and sessionwake._jobs[A]["job"]["cwd"] == "/only/on/w1"


def test_다른_PC_의_폴더를_모르면_이어_띄우지_않는다(road, conn, still):  # noqa: F811
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(far_row(B)).record(A)
    code, obj = send(conn, iid)
    assert code == 409 and "작업 폴더를 모른다" in obj["error"] and road.did == []


def test_닿지_않는_PC_의_대화는_거절한다(road, conn, still):  # noqa: F811
    iid = far(conn, far_row(A))
    road.tell(state=pclink.CUT)
    code, obj = send(conn, iid)
    assert code == 409 and obj["elsewhere"] == "w1" and obj["error"].startswith("w1") and not tracker.session_chats(conn, iid, A)


# ── 들고 있다 보내기 ───────────────────────────────────────────────────────

def hold(conn, iid):
    return chat(conn, iid, "hold", due=chatsched._iso(NOW))


def flush(conn, iid, now=NOW):
    return chathold.flush(conn, iid, deps=deps, now=now)


def test_들고_있던_글도_부탁으로_가고_닫힌_동안_기다린다(road, conn, still, monkeypatch):  # noqa: F811
    notes = []
    monkeypatch.setattr(chathold, "_notify", lambda iid, r, why: notes.append(why))
    iid = far(conn, far_row(A))
    cid = hold(conn, iid)
    road.tell(up=False)
    assert flush(conn, iid) == 0 and row(conn, cid)["state"] == "hold" and not notes
    road.tell()
    assert flush(conn, iid) == 1 and row(conn, cid)["state"] == "sent" and road.names() == ["chat"]
    cid = hold(conn, iid)
    road.tell(up=False)
    assert flush(conn, iid, now=NOW + chathold.LATE_MAX_SEC + 5) == 1 and row(conn, cid)["state"] == "failed" and "w1" in notes[0]


def test_인계_중에_닫힌_길은_들고_있던_글을_실패시키지_않는다(road, conn, still):  # noqa: F811
    """받을 세션을 고르는 물음도 닿지 않는 PC 에서는 예외다."""
    iid = far(conn, far_row(A))
    tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8])
    sessguard.open_lease(conn, iid, "force", A[:8], B[:8])
    cid = hold(conn, iid)
    road.tell(up=False)
    assert flush(conn, iid) == 0 and row(conn, cid)["state"] == "hold"


# ── 받아쓰기 뒤 보내기 ─────────────────────────────────────────────────────

def test_받아쓴_글도_부탁으로_가고_닫힌_동안_기다린다(road, conn, still):  # noqa: F811
    iid, notes = far(conn, far_row(A)), []
    cid = chat(conn, iid, "stt", stt_then="send", voice_dur=3)

    def finish(attempt=1):
        return chatstt.finish(conn, cid, connect=tracker.connect, deps=deps(), attempt=attempt, now=NOW, limit=lambda *a: False,
                              notify=lambda i, r, why: notes.append(why))

    def last():
        return json.loads(conn.execute("SELECT payload FROM work WHERE kind=? ORDER BY id DESC LIMIT 1", (chatstt.KIND,)).fetchone()[0])
    road.tell(up=False)
    assert finish(2).startswith("w1") and row(conn, cid)["state"] == "stt" and last()["try"] == 2 and not notes      # 시도로 안 센다
    chatstt.run({"iid": iid, "chat_id": cid}, deps=deps(), notify=lambda i, r, why: notes.append(why), now=NOW + 7 * 3600)
    assert "w1" in notes[0] and row(conn, cid)["state"] == "failed"
    conn.execute("UPDATE issue_session_chat SET state='stt' WHERE id=?", (cid,))
    conn.commit()
    road.tell()
    assert finish() == "보냈다" and road.names() == ["chat"]


# ── 끝난 뒤 보내기 ─────────────────────────────────────────────────────────

def after(conn, iid, cid, give_up="9999"):
    return sessionchat.run_after({"iid": iid, "sid": A, "chat_id": cid, "mid": "m", "body": "글", "turn": 1, "give_up": give_up})


def test_끝난_뒤_보내기도_다른_PC_로_넘긴다(road, conn, still):  # noqa: F811
    iid = far(conn, far_row(A, status="busy"))
    cid = chat(conn, iid, "after")
    assert after(conn, iid, cid)[1] == "held" and road.did == []
    Pc("w1").live(far_row(A))
    assert after(conn, iid, cid)[1:] == ("done", {"sent": True}) and road.names() == ["chat"]


@pytest.mark.parametrize("shut", ["길", "거울", "보내는 순간", "소켓 전"])
def test_끝난_뒤_보내기는_닫힌_길을_꺼진_것으로_읽지_않는다(road, conn, still, shut):  # noqa: F811
    iid = far(conn, far_row(A, sock="" if shut == "소켓 전" else "/tmp/far.sock"), age=60 if shut == "거울" else 0)
    cid = chat(conn, iid, "after")
    if shut == "길":
        road.tell(up=False)
    road.say = lambda *a: AWAY
    _v, state, got = after(conn, iid, cid)
    assert state == "held" and "w1" in got["reason"] and row(conn, cid)["state"] == "after"
    assert after(conn, iid, cid, give_up="")[1] in ("done", "failed")
    got = row(conn, cid)
    assert got["state"] == "failed" and "w1" in got["reason"] and got["reason"] != sessionchat.AFTER_TIMEOUT


# ── 깨우기 일 ──────────────────────────────────────────────────────────────

def wake(conn, iid, **kw):
    cid = tracker.add_session_chat(conn, iid, A, "c1a2b3c4d", "resume", "글", [], state="waking")
    job = {"iid": iid, "sid": A, "chat_id": cid, "mid": "c1a2b3c4d", "body": "본문", "cwd": "/w", "path": "p", "resume": RESUME}
    sessionwake._jobs[A] = {"job": job, "held": [], "alert": set(), "halt": False, "read": False}
    t = iter(range(0, 10 ** 9, 60))
    kw = {"resume": RESUME, "registry": lambda: [], "size_of": lambda p: 0, "job_state": lambda b: None, "read_rows": lambda p: [],
          "lookup": peersock.lookup, "post": dispatch.post_chat, "connect": tracker.connect, "sleep": lambda s: None, "clock": lambda: next(t), **kw}
    return cid, lambda: sessionwake.run(job, **kw)


@pytest.mark.parametrize("mine", [True, False])
def test_떴는지_모르는_깨우기는_자란_기록이_제_글일_때만_간_것이다(road, conn, still, monkeypatch, mine):  # noqa: F811
    """다리가 다시 이어지며 앞 회차의 밀린 꼬리가 거울에 붙어도 기록은 자란다."""
    size = iter(range(10 ** 6))
    monkeypatch.setattr(transcript, "read_mids", lambda rows: {"c1a2b3c4d"} if mine else {"c00000000"})
    cid, go = wake(conn, far(conn), size_of=lambda p: next(size))
    road.say = lambda *a: None
    go()
    assert row(conn, cid)["state"] == ("sent" if mine else "failed")


def test_이미_도는_세션은_소켓이_선_뒤에_넣는다(road, conn, still):  # noqa: F811
    iid, seen = far(conn, far_row(A, sock="")), []

    def nap(_s):
        seen.append(1)
        if len(seen) == 3:
            Pc("w1").live(far_row(A))
    cid, go = wake(conn, iid, registry=sessguard.registry_rows, sleep=nap)
    road.say = lambda name, a: ("refused", {"code": "busy", "reason": "이미 돈다"}) if name == "resume" else ("done", {})
    go()
    assert road.names() == ["resume", "chat"] and row(conn, cid)["state"] == "sent" and len(seen) >= 3


@pytest.mark.parametrize("back", [True, False])
def test_줄에_선_글은_닫힌_길을_기다린다(road, conn, still, monkeypatch, back):  # noqa: F811
    iid, seen = far(conn, far_row(A)), []
    monkeypatch.setattr(transcript, "read_mids", lambda rows: {"c1a2b3c4d"})

    def nap(_s):
        seen.append(1)
        if back and len(seen) == 3:
            road.tell()
    cid, go = wake(conn, iid, registry=sessguard.registry_rows, sleep=nap, resume=lambda *a: (road.tell(up=False), (True, ""))[1])
    held = chat(conn, iid, "held")
    sessionwake._jobs[A]["held"].append((held, "둘째"))
    go()
    got = row(conn, held)
    assert row(conn, cid)["state"] == "sent" and not sessionwake.running(A)
    assert got["state"] == ("sent" if back else "failed") and (back or got["reason"].startswith("w1"))


# ── 그리기 ─────────────────────────────────────────────────────────────────

def test_닿는_PC_의_세션에는_멈춤과_끄기와_답이_선다(road, conn, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A, status="busy"))
    monkeypatch.setattr(sessionctl, "stoppable", lambda *a: True)
    tool = {"id": "t1", "input": {"questions": [{"question": "무엇", "options": [{"label": "가"}]}]}}

    def look():
        reg = sessguard.registry_rows()[0]
        acts = sessionchat.acts_of(conn, A, reg, job=False, path="", moved=None)
        html = sessionchat.render_mid(conn, {"kind": "card", "tool": tool, "pc": "w1"}, prow=None, now=NOW, keys=lambda k: k)
        return acts.can_stop, acts.can_kill, "w1 에서 답한다" not in html, sessionchat.issue_stamp(conn, iid, A, registry=[reg], agents={})
    a = look()
    road.tell(up=False)
    b = look()
    assert a[:3] == (True, True, True) and b[:3] == (False, False, False) and a[3] != b[3]


def test_다른_PC_가_없으면_까닭을_묻는_데_아무것도_안_읽는다(wd, conn, monkeypatch):  # noqa: F811
    sessionchat.shut_why(A)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: pytest.fail("등록부를 읽었다"))
    monkeypatch.setattr(pclink, "links", lambda: pytest.fail("다리를 봤다"))
    assert sessionchat.shut_why(A) == ""
