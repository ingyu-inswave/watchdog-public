"""옮겨 간 세션에 보낸 글이 끝까지 가는 길과, 끊긴 PC 에 남은 push 세션(이슈 #20676 판 7)."""
import pytest

import batch
import chatsched
import config
import dispatch
import pcmove
import peersock
import sessguard
import sessionchat
import sessionwake
import tracker
from test_moved_readers import heir
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, lost  # noqa: F401 — 픽스처


@pytest.fixture
def posted(monkeypatch):
    """소켓에 넣은 글들 `(세션, 글)` — 새 회차 B 만 산 소켓이 있다."""
    got = []
    for memo in (sessionwake._jobs, sessionchat._waking, sessionchat._AFTER_LAST):
        memo.clear()

    def lookup(sid):
        if sid == A:
            pytest.fail("옮겨 간 세션이 사는지 물었다")
        return {"sid": sid, "bg": sid[:8], "sock": sid, "pid": 1, "status": "idle", "status_at": 0} if any(r["sid"] == sid for r in sessguard.registry_rows()) else None
    monkeypatch.setattr(peersock, "lookup", lookup)
    return got


def ways(posted):
    return dict(lookup=peersock.lookup, post=lambda sock, text, *a, **k: posted.append((sock, text)), sock_exists=lambda s: True, guard=None)


def send(conn, iid, posted, **kw):
    return sessionchat.send(conn, iid, {"sid": [A], "text": ["글"]}, [], agents={}, agents_err="", registry=sessguard.registry_rows,
                            agents_all=lambda: pytest.fail("깨우러 갔다"), resume=lambda *a, **k: pytest.fail("깨웠다"), spawn=lambda fn: None, **ways(posted), **kw)


def test_옛_세션에_보낸_글은_새_회차에_들어가고_바뀐_받는_세션을_말한다(conn, lost, posted):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    code, obj = send(conn, lost, posted)
    assert (code, obj["error"], obj["sid"]) == (502, sessionchat.RELAY_NOT_UP, A) and not posted, "새 회차가 아직 안 떴다"
    heir(conn, lost)
    code, obj = send(conn, lost, posted)
    assert (code, obj["state"]) == (200, "sent") and [s for s, _t in posted] == [B]
    assert obj["retarget"] == {"sid": B, "note": sessionchat.MOVED_NOTE.format(n=2)}
    assert [r["sid"] for r in tracker.session_chats(conn, lost, B)] == [B]


def test_옮겨_간_세션에서_빼라는_글은_새_회차로_안_간다(conn, lost, posted):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    heir(conn, lost)
    code, obj = send(conn, lost, posted, via="drop")
    assert (code, obj["error"]) == (409, sessionchat.DROP_GONE) and not posted


def test_예약한_글은_옮긴_뒤_기다렸다_새_회차에_간다(conn, lost, posted):  # noqa: F811
    due = chatsched._iso(0)
    cid = tracker.add_session_chat(conn, lost, A, "c12345678", "socket", "글", [], state="sched")
    conn.execute("UPDATE issue_session_chat SET due=? WHERE id=?", (due, cid))
    conn.commit()

    def give(sid):
        d = chatsched.Deps({}, "", lambda: pytest.fail("깨우러 갔다"), sessguard.registry_rows(), lambda *a, **k: pytest.fail("깨웠다"),
                           on_woke=None, spawn=lambda fn: None, **ways(posted))
        return chatsched.deliver(conn, lost, tracker.session_chat_row(conn, lost, cid), sid, d, now=0)
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    code, obj = give(A)
    assert (code, obj["wait"], obj["error"]) == (409, True, chatsched.MOVED_WAIT) and tracker.session_chat_row(conn, lost, cid)["state"] == "sched"
    heir(conn, lost)
    assert chatsched.pick_sid(conn, lost, A, agents=None, registry=sessguard.registry_rows()) == (B, "")
    assert give(B)[0] == 200 and [s for s, _t in posted] == [B]


@pytest.mark.parametrize("up", [False, True])
def test_기록은_옮겨_간_세션을_지나_새_회차에_넘긴다(conn, lost, posted, monkeypatch, up):  # noqa: F811
    monkeypatch.setattr(sessionchat, "forwards", lambda row: True)
    monkeypatch.setattr(sessionchat, "_forwardable", lambda *a: True)
    kw = ways(posted)
    kw.pop("guard")
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    if up:
        heir(conn, lost)
    assert sessionchat.forward(conn, lost, text="기록", registry=sessguard.registry_rows, **kw)[0] == ("sent" if up else "skip")
    assert [s for s, _t in posted] == [B] * up


@pytest.mark.parametrize("home,lost_,want", [("w1", True, "running"), ("w2", True, ""), ("w2", False, "running")])
def test_끊긴_PC_가_이제_집이_아니면_거기_남은_push_를_안_기다린다(conn, wd, monkeypatch, home, lost_, want):  # noqa: F811
    monkeypatch.setattr(tracker, "batch_runs", lambda c, **k: [{"detail": f"세션 {A[:8]} 발사"}])
    monkeypatch.setattr(config, "MERGE_REPOS", {"aa": {"home": home}})
    rows = lambda: [{"id": A[:8], "sid": A, "state": "working", "pid": "w1:1", "pc": "w1", "lost": lost_}]  # noqa: E731
    assert batch.push_session_state(1, rows)[1] == want
