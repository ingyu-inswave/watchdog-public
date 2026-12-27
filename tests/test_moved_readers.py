"""세션 행을 읽어 글을 보내는 자리는 다른 PC 로 옮겨 간 세션을 지나간다(이슈 #20676 판 7)."""
import types

import batch
import chathold
import movedrow
import pcmove
import sessguard
import sessionchat
import tracker
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, lost  # noqa: F401 — 픽스처


def heir(conn, iid, pc="w2"):
    """옮긴 뒤 새 회차가 `pc` 에 떴다."""
    tracker.add_session(conn, iid, "t2", claude_sid=B, bg_id=B[:8], pc=pc)
    alive(pc, far_row(B))


def test_옮겨_간_세션을_잇는_회차(conn, lost):  # noqa: F811
    rows = tracker.sessions_for(conn, lost)
    assert movedrow.stay(rows) is rows and movedrow.heir(rows)["bg_id"] == A[:8] and not movedrow.is_gone(A[:8])
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    conn.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,pc) VALUES(?,'t',?,'2026-12-02T09:00:00',?,'commit','w1')", (lost, A, A[:8]))
    conn.commit()
    rows = tracker.sessions_for(conn, lost)
    assert movedrow.stay(rows) == [] and movedrow.heir(rows) is None and movedrow.is_gone(A[:8]), "커밋으로 붙은 행도 같은 세션이다"
    heir(conn, lost)
    assert [r["bg_id"] for r in movedrow.stay(tracker.sessions_for(conn, lost))] == [B[:8]]
    assert movedrow.heir(tracker.sessions_for(conn, lost))["bg_id"] == B[:8]


def test_결정의_답은_옮긴_뒤_새_회차로_가고_끊기기만_했으면_기다린다(conn, lost):  # noqa: F811
    assert batch._answer_target(conn, lost) == (None, "w1")
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert batch._answer_target(conn, lost) == (None, ""), "죽은 PC 를 안 기다린다"
    heir(conn, lost)
    live, away = batch._answer_target(conn, lost)
    assert (live["bg"], away) == (B[:8], "")


def test_다_뺀_뒤_다시_더한_PC_에_이어_띄운_세션을_안_지나간다(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tracker, "pcs_left", lambda c: {"w1": "2026-12-20T00:00:00"})
    assert batch._answer_target(conn, lost) == (None, "w1"), "산 목록에 있다"
    cut("w1")
    assert batch._answer_target(conn, lost) == (None, "")


def test_옛_세션에_보낸_글은_새_회차가_받는다(conn, lost):  # noqa: F811
    to = lambda: sessionchat._relay_target(conn, lost, A, agents=None, registry=sessguard.registry_rows)  # noqa: E731
    assert to() is None and not sessionchat.moved_away(conn, lost, A)
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert to() == ("", {}) and sessionchat.moved_away(conn, lost, A)
    d = types.SimpleNamespace(agents=None, registry=sessguard.registry_rows(), lookup=None)
    assert chathold._target(conn, {"issue_id": lost, "sid": A}, d) == A, "새 회차가 뜰 때까지 들고 있는다"
    heir(conn, lost)
    assert to()[0] == B and chathold._target(conn, {"issue_id": lost, "sid": A}, d) == B


def test_턴이_끝나길_기다리던_글은_새_회차에_새로_건다(conn, lost, monkeypatch):  # noqa: F811
    cid = tracker.add_session_chat(conn, lost, A, "c12345678", "socket", "글", [], state="after")
    p = {"iid": lost, "sid": A, "chat_id": cid, "mid": "c12345678", "body": "글", "give_up": "9999", "turn": True}
    again = []
    monkeypatch.setattr(sessionchat, "enqueue_after", lambda c, row, **kw: again.append((row["sid"], kw)))
    assert sessionchat.run_after(p, post=None)[1] == "held", "끊기기만 했다"
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    assert sessionchat.run_after(p, post=None)[2]["reason"] == sessionchat.RELAY_NOT_UP and not again
    heir(conn, lost)
    assert sessionchat.run_after(p, post=None)[1] == "done"
    assert again == [(B, {"body": "글", "turn": True})]
    assert (lambda r: (r["state"], r["sid"]))(tracker.session_chat_row(conn, lost, cid)) == ("after", B)
