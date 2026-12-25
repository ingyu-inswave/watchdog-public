"""이슈 #20676 판 4 — 「보냄」으로 먼저 잡고 넣는 글(끝난 뒤 보내기, 예약, 받아 둔 글)이 콘솔이 죽어 그대로 남았을 때의 정산."""
import json

import pytest

import dispatch
import sessionchat
import tracker
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import ago, conn, new, road, rows, settle, there  # noqa: F401 — 픽스처
from test_mirror_read import A, far_row

MID = "c0000000a"


@pytest.fixture
def dead(conn, road, monkeypatch):  # noqa: F811
    """끝난 뒤 보내기가 `w1` 에 넣는 동안 콘솔이 죽었다 → `(이슈, 글 행 번호, 부탁 번호)`. 글은 「보냄」이고 일은 끝을 모른다."""
    iid = new(conn, A, "w1")
    there(far_row(A))
    cid = tracker.add_session_chat(conn, iid, A, MID, "socket", "끝나면 이것도", [], state="after")
    p = {"iid": iid, "sid": A, "chat_id": cid, "mid": MID, "body": sessionchat.chat_body(iid, MID, "끝나면 이것도", []), "give_up": work._now(999)}
    road.say = lambda name, args: None

    def die(*a, **k):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(sessionchat, "post_why", die)
        with pytest.raises(KeyboardInterrupt):
            sessionchat.run_after(p)
    r = rows(conn, "chat")[-1]
    assert r["state"] == "uncertain" and state(conn, cid) == ("sent", "")
    return iid, cid, dispatch.ask_of(r["id"], json.loads(r["payload"]))


def state(c, cid):
    r = c.execute("SELECT state, reason FROM issue_session_chat WHERE id=?", (cid,)).fetchone()
    return r["state"], r["reason"]


@pytest.mark.parametrize("answer, word", [(("none", {}), ""), (("failed", {"code": "error", "error": "소켓이 없다"}), " — 소켓이 없다")])
def test_안_들어간_글은_전달_안_됨이_된다(conn, road, dead, answer, word):  # noqa: F811
    _iid, cid, ask = dead
    road.book[ask] = answer
    settle(conn)
    assert state(conn, cid) == ("failed", f"w1 에 물어보니 이 글은 안 들어갔다{word}")
    settle(conn)
    assert road.names() == ["chat"]


def test_들어간_글과_끝내_모르는_글은_그대로다(conn, road, dead):  # noqa: F811
    _iid, cid, ask = dead
    road.book[ask] = ("started", {})
    settle(conn)
    assert state(conn, cid) == ("sent", "")
    road.book[ask] = ("done", {})
    settle(conn)
    assert state(conn, cid) == ("sent", "") and rows(conn, "chat")[-1]["state"] == "done"


def test_같은_글을_새_세션에_다시_넣었으면_안_고친다(conn, road, dead):  # noqa: F811
    """새 세션으로 넘어가며 줄에 있던 글을 같은 번호로 다시 넣은 것이다."""
    iid, cid, _ask = dead
    road.say = lambda name, args: ("done", {})
    dispatch.post_chat("w1!/tmp/far.sock", sessionchat.chat_body(iid, MID, "끝나면 이것도", []))
    assert [r["state"] for r in rows(conn, "chat")] == ["uncertain", "done"]
    settle(conn)
    assert state(conn, cid) == ("sent", "") and [r["state"] for r in rows(conn, "chat")] == ["failed", "done"]


def test_새_세션_쪽을_끝내_몰라도_안_고친다(conn, road, dead):  # noqa: F811
    """둘째 일이 「했는지 모른다」로 접혔으면 거기로 들어갔을 수 있다."""
    iid, cid, _ask = dead
    road.say = lambda name, args: ("done", {})
    dispatch.post_chat("w1!/tmp/far.sock", sessionchat.chat_body(iid, MID, "끝나면 이것도", []))
    conn.execute("UPDATE work SET state='failed', result=? WHERE id=?", (json.dumps({"error": "모른다", "unknown": True}), rows(conn, "chat")[-1]["id"]))
    conn.commit()
    settle(conn)
    assert state(conn, cid) == ("sent", "")
