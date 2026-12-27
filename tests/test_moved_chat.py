"""쉬다가 다른 PC 로 옮겨 간 대화에 사람이 글을 보내면 옮겨 온 PC 에 새 회차가 하나 뜨고 그 글이 간다(이슈 #20676 판 7, Ruling 26)."""
import json
import threading

import pytest

import batch
import farwait
import pcmove
import sessionchat
import tracker
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import worker_known  # noqa: F401 — 픽스처(autouse)
from test_pcmove_fixed import die, scene  # noqa: F401 — 픽스처
from test_pcmove_go import lab, leaving  # noqa: F401 — 픽스처
from test_pcmove_mark import cut, lost  # noqa: F401 — 픽스처


@pytest.fixture
def now(monkeypatch):
    """떼어 놓는 띄우기를 그 자리에서 한다."""
    monkeypatch.setattr(sessionchat, "_raise_now", lambda iid: pcmove._start_round(tracker.connect(), iid))


def idle_chat(lab, conn, iid):  # noqa: F811
    """w1 에서 쉬던 대화가 w2 로 옮겨 갔다."""
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, iid))
    conn.commit()
    cut("w1", far_row(A, status="idle"))
    lab.go()
    assert lab.launched == [] and tracker.sessions_for(conn, iid)[0]["moved_to"] == "w2"


def press(conn, iid, text="이것 봐라", **more):  # noqa: F811
    return sessionchat.send(conn, iid, {"sid": [A], "text": [text], "when": ["now"], **{k: [v] for k, v in more.items()}}, [], agents={}, agents_err="",
                            agents_all=lambda: [], resume=lambda *a, **k: pytest.fail("옛 세션을 깨운다"))


def jobs(conn, iid):  # noqa: F811
    return [json.loads(r[0]) for r in conn.execute("SELECT payload FROM work WHERE kind='chat_after' AND issue_id=? ORDER BY id", (iid,))]


def texts(conn, iid):  # noqa: F811
    return [(r["text"], r["state"], r["sid"]) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id", (iid,))]


def test_글을_보내면_새_PC_에_하나만_뜨고_그_글이_간다(lab, conn, lost, now, monkeypatch):  # noqa: F811
    idle_chat(lab, conn, lost)
    code, said = press(conn, lost, once="ab" * 8)
    assert code == 200 and said["state"] == "after"
    assert press(conn, lost, once="ab" * 8)[1]["mid"] == said["mid"], "같은 누름이다"
    assert press(conn, lost, "하나 더")[0] == 200
    sent, post = [], lambda sock, body, *a, **k: sent.append(body)
    for _ in range(2):
        for p in jobs(conn, lost):
            assert sessionchat.run_after(p, post=post)[1] in ("held", "done")
    assert lab.launched == [(lost, "w2")] and texts(conn, lost)[0][:2] == ("이것 봐라", "after") and not sent
    bg = f"{lost:08x}"
    sid = bg + A[8:]
    alive("w2", far_row(sid))
    for _ in range(3):
        for p in jobs(conn, lost):
            sessionchat.run_after(p, post=post)
            sessionchat._AFTER_LAST.clear()
    assert [b.count("이것 봐라") for b in sent].count(1) == 1 and len(sent) == 2 and lab.launched == [(lost, "w2")]
    assert [t[1:] for t in texts(conn, lost)] == [("sent", sid)] * 2


def test_둘이_함께_맡겨도_하나만_뜬다(lab, conn, lost, now):  # noqa: F811
    idle_chat(lab, conn, lost)
    press(conn, lost)
    press(conn, lost, "하나 더")
    gate = threading.Barrier(2)

    def go(mid):
        c = tracker.connect()
        gate.wait()
        sessionchat.raise_moved(c, lost, mid)
        c.close()
    ts = [threading.Thread(target=go, args=(p["mid"],)) for p in jobs(conn, lost)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert lab.launched == [(lost, "w2")]


def test_못_띄우면_글이_까닭과_함께_남고_되풀이하지_않는다(lab, conn, lost, now, monkeypatch):  # noqa: F811
    idle_chat(lab, conn, lost)
    tried = []
    monkeypatch.setattr(batch, "_launch_parked", lambda *a, **k: tried.append(1) or "launch-failed: 로그인이 풀렸다")
    assert press(conn, lost)[0] == 200
    (p,) = jobs(conn, lost)
    assert [sessionchat.run_after(p, post=None)[1] for _ in range(3)] == ["held", "done", "done"] and tried == [1]
    r = conn.execute("SELECT state, reason, text FROM issue_session_chat WHERE issue_id=?", (lost,)).fetchone()
    assert tuple(r) == ("failed", sessionchat.RAISE_FAILED, "이것 봐라")
    assert press(conn, lost)[0] == 200
    sessionchat.run_after(jobs(conn, lost)[-1], post=None)
    assert tried == [1, 1], "사람이 다시 보내면 한 번 더 띄운다"


def test_자리가_없으면_맡긴_채_기다린다(lab, conn, lost, now):  # noqa: F811
    idle_chat(lab, conn, lost)
    lab.full = {"w2"}
    press(conn, lost)
    (p,) = jobs(conn, lost)
    assert [sessionchat.run_after(p, post=None)[1] for _ in range(2)] == ["held", "held"] and lab.launched == []
    lab.full = set()
    batch.resume_on_pc_first()
    assert lab.launched == [(lost, "w2")]


def test_이슈는_제_회차를_기다리고_글로_띄우지_않는다(lab, conn, lost, now):  # noqa: F811
    conn.execute("UPDATE issue SET tags='wait:decision' WHERE id=?", (lost,))
    conn.commit()
    pcmove.mark(conn, lost, "w1", "w2", tracker._now())
    assert press(conn, lost)[1]["error"] == sessionchat.RELAY_NOT_UP
    assert sessionchat.raise_moved(conn, lost, "c1") == "" and farwait.read(conn, lost) is None and lab.launched == []


def test_진짜_띄우기의_발사문은_글이_따로_온다고_말한다(scene, conn, lost, two, now, monkeypatch):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, lost))
    conn.commit()
    leaving(conn, "")
    die(monkeypatch, "w1", far_row(A, status="idle"))
    pcmove.mark(conn, lost, "w1", "w2", tracker._now())
    asked, say = [], two["w2"].say
    two["w2"].say = lambda name, args: (asked.append(args) if name == "launch" else None, say(name, args))[1]
    press(conn, lost)
    (p,) = jobs(conn, lost)
    sessionchat.run_after(p, post=None)
    sessionchat.run_after(p, post=None)
    assert [x for x in scene.ran if x[1] == "launch"] == [("w2", "launch")]
    assert "사람이 새로 보낸 글은 이 턴이 끝나면 따로 온다" in json.dumps(asked, ensure_ascii=False)
    logs = [x["text"] for x in tracker.logs(conn, lost)]
    assert any(batch.PC_MOVED_WHY in t and "맡겨 둔 회차를 띄웠다" in t for t in logs) and not any(batch.PC_RESUME_WHY in t for t in logs)
