"""이슈 #20676 판 4 — 정산의 두 자리. 이름이 같은 부탁이 함께 모르게 되면 세션을 엇갈려 붙이지 않고, 「모른다」의 알림은 DB 가 잠겨도 뒤에 간다."""
import json
import sqlite3

import pytest

import dispatch
import peersock
import prompt_pieces
import sessionchat
import tracker
import work
from test_far_acts import RESUME, SOCK, wd  # noqa: F401 — 픽스처
from test_far_launch import (Asked, ago, bound, conn, cut, local, logs, new, old, road, rows, settle, there,  # noqa: F401 — 픽스처
                             told)
from test_mirror_read import A, B, Pc, bound_agent, far_row, here, signed  # noqa: F401 — 픽스처

NAME = "같은 대화"


def two(conn, road, prompts=("첫 대화 {wd_bin}/talk-to-issue 1 끝", "첫 대화 {wd_bin}/talk-to-issue 2 끝")):
    """이름이 같은 두 띄우기가 둘 다 모르게 됐고 그 PC 도 모른다 → `[(이슈, 행, 값)]`."""
    there()
    out = []
    for prompt in prompts:
        iid = old(conn, new(conn))
        r = cut(conn, road, iid)
        p = {**json.loads(r["payload"]), "display": NAME, "prompt": prompt}
        conn.execute("UPDATE work SET payload=? WHERE id=?", (json.dumps(p, ensure_ascii=False), r["id"]))
        conn.commit()
        road.book[p["ask"]] = ("started", {})
        out.append((iid, r["id"], p))
    return out


def seen():
    """두 세션이 보인다. 둘째 부탁의 것(B)이 더 늦게 섰다."""
    there(far_row(A, name=NAME, started_at=1000), far_row(B, name=NAME, started_at=2000))


def said(sid, prompt):
    """그 세션의 기록 — 첫 사람 글은 작업자가 제 자리로 채운 발사문이다."""
    text = prompt_pieces.fill_machine(prompt, {"wd_bin": "/w/bin"})
    meta = {"type": "user", "isMeta": True, "message": {"role": "user", "content": "곁 글"}}
    first = {"type": "user", "message": {"role": "user", "content": text}}
    Pc("w1").record(sid, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in (meta, first)))


def got(conn, iid):
    return [b for b, _pc, origin in bound(conn, iid) if origin == "launch" and b in (A[:8], B[:8])]


def test_못_가리면_어느_쪽에도_안_붙이고_모른다로_알린다(conn, road, told):
    (i1, r1, _), (i2, r2, _) = two(conn, road)
    seen()
    ago(conn, r1, 601)
    settle(conn)
    assert got(conn, i1) == got(conn, i2) == []
    assert [r["state"] for r in rows(conn)] == ["failed", "uncertain"] and len(told) == 1
    ago(conn, r2, 601)                                  # 앞의 것이 「모른다」로 끝난 뒤에도 남은 것이 홀로 가져가지 않는다
    settle(conn)
    assert got(conn, i1) == got(conn, i2) == [] and [r["state"] for r in rows(conn)] == ["failed", "failed"]
    assert len(told) == 2 and all("w1" in body and "못 가린다" in body for _title, body in told)


def test_첫_글이_가르면_제_세션에_붙는다(conn, road, told):
    (i1, _, p1), (i2, _, p2) = two(conn, road)
    seen()
    said(A, p1["prompt"])
    said(B, p2["prompt"])
    settle(conn)
    assert got(conn, i1) == [A[:8]] and got(conn, i2) == [B[:8]] and told == []


def test_첫_글까지_같으면_못_가린다(conn, road, told):
    (i1, r1, p1), (i2, r2, p2) = two(conn, road, prompts=("같은 첫 글", "같은 첫 글"))
    seen()
    said(A, p1["prompt"])
    said(B, p2["prompt"])
    ago(conn, r1, 601)
    ago(conn, r2, 601)
    settle(conn)
    assert got(conn, i1) == got(conn, i2) == [] and len(told) == 2


def test_이_이슈에_벌써_묶인_세션은_그_부탁의_것이다(conn, road, told):
    (i1, _, _), (i2, _, _) = two(conn, road)
    seen()
    tracker.attach_session(conn, i1, A[:8], {"sid": A, "name": NAME, "started": ""}, pc="w1")
    settle(conn)
    assert got(conn, i1) == [A[:8]] and got(conn, i2) == [B[:8]] and told == []


# ── 대화의 글 ──────────────────────────────────────────────────────────────

MID = "c1a2b3c4d"


def unsure_chat(conn, road, how="socket"):
    """보내다 끊겨 「들어갔는지 모름」으로 선 글 하나 → `(이슈, 부탁의 값)`."""
    there(far_row(A))
    iid = new(conn)
    road.say = lambda name, args: None
    body = sessionchat.chat_body(iid, MID, "글", [])
    if how == "socket":
        with pytest.raises(peersock.Unsure) as e:
            dispatch.post_chat(SOCK, body)
        why = sessionchat.unsure_why(e.value)
    else:
        assert sessionchat._call_resume(RESUME, A, body, "/w")[0] is None
        why = sessionchat.unsure_why("w1: 답이 없다")
    tracker.add_session_chat(conn, iid, A, MID, how, "글", [], state="failed", reason=why)
    return iid, json.loads(rows(conn, "chat" if how == "socket" else "resume")[-1]["payload"])


def chats(conn, iid):
    return [(r["state"], r["reason"]) for r in tracker.session_chats(conn, iid, A)]


@pytest.mark.parametrize("how", ["socket", "resume"])
@pytest.mark.parametrize("answer,want", [
    (("done", {}), ("sent", "")),
    (("none", {}), ("failed", "w1 에 물어보니 이 글은 안 들어갔다")),
    (("failed", {"code": "error", "error": "소켓이 없다"}), ("failed", "w1 에 물어보니 이 글은 안 들어갔다 — 소켓이 없다")),
    (("failed", {"ok": False, "out": "작업 폴더가 없다"}), ("failed", "w1 에 물어보니 이 글은 안 들어갔다 — 작업 폴더가 없다")),     # 작업자의 이어 띄우기
])
def test_들어갔는지_모르던_글은_정산이_고쳐_적는다(conn, road, told, how, answer, want):
    iid, p = unsure_chat(conn, road, how)
    if answer[0] != "none":
        road.book[p["ask"]] = answer
    n = len(road.did)
    settle(conn)
    settle(conn)
    assert chats(conn, iid) == [want] and len(road.did) == n and told == []            # 다시 보내지 않는다


def test_아직_모르면_글도_그대로고_사람이_다시_보낸_뒤에_정산해도_하나다(conn, road, told):
    iid, p = unsure_chat(conn, road)
    was = chats(conn, iid)
    road.book[p["ask"]] = ("started", {})
    settle(conn)
    assert chats(conn, iid) == was and was[0][1].startswith(sessionchat.UNSURE_FAIL)
    first = tracker.session_chats(conn, iid, A)[0]["id"]
    tracker.add_session_chat(conn, iid, A, "c5a2b3c4d", "socket", "글", [], resend_of=first)
    del road.book[p["ask"]]
    settle(conn)
    assert [s for s, _w in chats(conn, iid)] == ["failed", "sent"] and tracker.session_chat_resent(conn, iid, first)


# ── 알림이 DB 잠김에 지면 ──────────────────────────────────────────────────

def lost(conn, road):
    there()
    r = cut(conn, road, old(conn, new(conn)))
    road.book[json.loads(r["payload"])["ask"]] = ("started", {})
    ago(conn, r["id"], 601)


def locked(monkeypatch, target, name):
    """`target.name` 이 한 번 DB 잠김으로 진다."""
    real, left = getattr(target, name), [1]

    def once(*a, **k):
        if left:
            left.pop()
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)
    monkeypatch.setattr(target, name, once)


def test_알림을_적다_잠김에_지면_다음_점검이_알린다(conn, road, told, monkeypatch):
    lost(conn, road)
    locked(monkeypatch, tracker, "add_log")
    settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and told == []
    settle(conn)
    settle(conn)
    assert rows(conn)[-1]["state"] == "failed" and len(told) == 1


def test_알린_뒤_끝을_못_적으면_다시_와도_폰에는_한_번이다(conn, road, monkeypatch):
    import notify
    pushed = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: pushed.append(note["title"]) or True)
    monkeypatch.setattr(notify, "gate_of", lambda *a, **k: "")           # 조용시간에 돌아도 같다
    lost(conn, road)
    locked(monkeypatch, work, "settle")
    settle(conn)
    assert rows(conn)[-1]["state"] == "uncertain" and len(pushed) == 1
    settle(conn)
    assert rows(conn)[-1]["state"] == "failed" and len(pushed) == 1


@pytest.mark.parametrize("how", ["socket", "resume"])
def test_다른_PC_의_모름_까닭은_한_번만_짧게_말하고_다시_보내라_하지_않는다(conn, road, told, how):
    there(far_row(A))
    iid = new(conn)
    road.say = lambda name, args: None
    body = sessionchat.chat_body(iid, MID, "글", [])
    if how == "socket":
        with pytest.raises(peersock.Unsure) as e:
            dispatch.post_chat(SOCK, body)
        why = sessionchat.unsure_why(e.value)
    else:
        ok, msg = sessionchat._call_resume(RESUME, A, body, "/w")
        assert ok is None
        why = sessionchat.unsure_why(msg)
    assert why.startswith(sessionchat.UNSURE_FAIL) and "w1" in why and "다시 닿으면 관제소가 확인해 이 줄을 고친다" in why
    assert "다시 보낸다" not in why and "됐는지 모른다" not in why and why.count("들어갔는지") == 1
    shown = sessionchat._ladder_html({"st": "lost", "why": why}, None, "", False, mid=MID)
    assert shown.count("들어갔는지") == 1 and "들어갔는지 모름" in shown


def test_이_PC_의_모름_까닭은_그대로다():
    why = sessionchat.unsure_why(peersock.Unsure("답이 없다"))
    assert why == f"{sessionchat.UNSURE_FAIL}: 답이 없다. {sessionchat.UNSURE_DO}"


def test_끝내_모르면_글_줄이_확인하겠다는_약속을_거둔다(conn, road, told):
    iid, p = unsure_chat(conn, road)
    road.book[p["ask"]] = ("started", {})
    ago(conn, rows(conn, "chat")[-1]["id"], 601)
    settle(conn)
    (state, why), = chats(conn, iid)
    assert state == "failed" and why.startswith(sessionchat.UNSURE_FAIL) and "w1 에 끝내 확인하지 못했다" in why
    assert "확인해 이 줄을 고친다" not in why


@pytest.mark.parametrize("path", ["live", "relay"])
def test_마킹의_모름_까닭은_고칠_줄을_약속하지_않는다(conn, road, told, monkeypatch, path):
    """마킹(`wake_async=False`)은 실패해도 대화 행이 없다 — 정산이 고칠 줄이 없다."""
    there(far_row(A), far_row(B))
    iid = new(conn)
    tracker.add_session(conn, iid, "회차", claude_sid=A, bg_id=A[:8], origin="launch", pc="w1")
    road.say = lambda name, args: None
    if path == "live":
        monkeypatch.setattr(sessionchat, "own_url", lambda base, at: "http://x" + at)
        agents = {A[:8]: bound_agent(A, pid="w1:4242", pc="w1")}
        code, obj = sessionchat.send_mark(
            conn, iid, json.dumps({"path": "/issues", "memo": "여기", "vw": 390, "vh": 800}), base="http://x", agents=agents,
            agents_err="", capture=lambda *a, **k: ("fail", "시험"), agents_again=lambda: (agents, ""), agents_all=lambda: ([], ""))
    else:
        code, obj = sessionchat._send_relay(
            conn, iid, A, (B, {"claude_sid": B, "bg_id": B[:8], "name": "새 세대"}), mid=MID, text="글", ok_imgs=[], ok_files=[],
            old=[], now=0.0, lookup=lambda s: {"pid": 4242, "sock": SOCK}, post=dispatch.post_chat, sock_exists=lambda p: True,
            guard=None, wake_async=False, resend_of=None)
    assert (code, obj.get("unsure")) == (502, True) and road.names() == ["chat"], obj
    assert obj["error"].startswith(sessionchat.UNSURE_FAIL) and "고친다" not in obj["error"] and "대화에 서면" in obj["error"]
    assert tracker.session_chats(conn, iid, A) == tracker.session_chats(conn, iid, B) == []


def test_넘긴_기록의_모름_까닭도_고칠_줄을_약속하지_않는다(conn, road, told, monkeypatch):
    there(far_row(A))
    iid = new(conn)
    tracker.add_session(conn, iid, "회차", claude_sid=A, bg_id=A[:8], origin="launch", pc="w1")
    monkeypatch.setattr(sessionchat, "forwards", lambda row: True)
    road.say = lambda name, args: None
    how, why = sessionchat.forward(conn, iid, text="글")
    assert how == "fail" and why.startswith(sessionchat.UNSURE_FAIL) and "고친다" not in why and "대화에 서면" in why, (how, why)
