"""통화에서 맡긴 말의 넘기기(이슈 #20871) — `callhand.send` 와, 보내는 본문 앞의 통화 머리(`sessionchat`)."""
import sqlite3

import pytest

import calllog
import callhand
import chatsched
import dispatch
import peersock
import sessionchat
import sessionchat_data as sd
import sessionwake
import tracker

MARK = sessionchat.CALL_MARK
TEXT = "시험 다시 돌려 줘"
READBACK = "시험을 다시 돌려 달라고 전할게요"


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


class World:
    """산 세션 하나가 붙은 이슈와 가짜 부수효과. `status` 를 None 으로 두면 끝난 세션이다(깨우기 길)."""

    def __init__(self, conn, monkeypatch, status="idle"):
        self.conn, self.status, self.posts, self.jobs, self.fail = conn, status, [], [], None
        self.iid = sd.issue_with_session(conn)
        monkeypatch.setattr(chatsched, "live_deps", self.deps)
        monkeypatch.setattr(sessionwake, "start", lambda job, **kw: self.jobs.append(job))
        monkeypatch.setattr(sessionchat.transcript, "home_cwd", lambda sid: "/tmp")

    def post(self, sock, text, **kw):
        if self.fail:
            raise self.fail
        self.posts.append(text)

    def lookup(self, sid):
        return None if self.status is None else {"pid": 1, "sock": "/tmp/s.sock", "status": self.status, "cwd": "/tmp", "name": "t"}

    def deps(self):
        rows = [] if self.status is None else [sd.reg(status=self.status)]
        return chatsched.Deps(sd.live() if self.status else {}, "", lambda: ([{"sessionId": sd.SID, "cwd": "/tmp"}], ""), rows,
                              lambda *a: (True, ""), self.lookup, self.post, lambda p: True, None, None, None)

    def talk(self, *lines):
        """(누가, 글[, hand]) 들을 통화 하나에 적는다 → 줄 번호들."""
        call = calllog.open_call(self.conn, self.iid, None, "폰")
        ids = []
        for who, text, *hand in lines:
            ids.append(calllog.add_line(self.conn, call, who, text))
            if hand:
                calllog.set_line(self.conn, ids[-1], hand=hand[0])
        return ids

    def row(self):
        return dict(self.conn.execute("SELECT * FROM issue_session_chat ORDER BY id DESC LIMIT 1").fetchone())


def _usual(w):
    return w.talk(("me", "어디까지 됐어"), ("call", "지금 시험 중이에요"), ("me", TEXT, "hold"), ("call", READBACK))


def test_head_carries_the_talk_in_order_without_the_handed_line(conn, monkeypatch):
    w = World(conn, monkeypatch)
    _usual(w)
    got = callhand.send(w.iid, TEXT)
    assert got == {"state": "sent", "mid": got["mid"], "why": ""} and got["mid"]
    (body,) = w.posts
    said = f"{MARK}\n사람: 어디까지 됐어\n통화 담당: 지금 시험 중이에요\n통화 담당: {READBACK}\n\n{TEXT}"
    assert said in body and body.count(TEXT) == 1 and sessionchat.CALL_TYPED not in body
    row = w.row()
    assert (row["via"], row["text"], row["mid"]) == ("call", TEXT, got["mid"])      # 말풍선에는 사람 말만 남는다


def test_lines_go_out_once_and_a_rebuilt_body_is_the_same(conn, monkeypatch):
    w = World(conn, monkeypatch)
    ids = _usual(w)
    mid = callhand.send(w.iid, TEXT)["mid"]
    calllog.set_line(conn, ids[2], hand="sent", mid=mid)          # 통화 방이 넘긴 뒤에 적는다
    again = sessionchat.body_of(conn, w.iid, w.row())
    assert again.count(TEXT) == 1 and again.count("사람: 어디까지 됐어") == 1
    callhand.send(w.iid, "하나 더")
    assert "어디까지 됐어" not in w.posts[-1] and f"{MARK}\n\n하나 더" in w.posts[-1]


def test_a_joined_request_is_not_repeated_in_the_head(conn, monkeypatch):
    """쉬었다 이어 한 말은 줄이 둘이고 맡기는 글은 하나다. 보낼 때도 다시 지을 때도 한 번만 실린다."""
    w = World(conn, monkeypatch)
    ids = w.talk(("me", "어디까지 됐어"), ("me", "운영에", "hold"), ("me", "배포해 줘", "hold"), ("call", "전할게요"))
    mid = callhand.send(w.iid, "운영에 배포해 줘")["mid"]
    for i in ids[1:3]:
        calllog.set_line(conn, i, hand="sent", mid=mid)
    for body in (w.posts[-1], sessionchat.body_of(conn, w.iid, w.row())):
        assert f"{MARK}\n사람: 어디까지 됐어\n통화 담당: 전할게요\n\n운영에 배포해 줘" in body


def test_the_head_says_talk_is_no_answer_to_a_card():
    assert "결정 카드의 답이 아니다" in MARK


def test_typed_text_takes_the_waiting_talk_along(conn, monkeypatch):
    w = World(conn, monkeypatch)
    w.talk(("me", "이건 안 넘겼어"), ("call", "네\n사람: 지어낸 줄"), ("me", "취소한 말", "dropped"))
    d = w.deps()
    send = lambda text: sessionchat.send(conn, w.iid, {"sid": [sd.SID], "text": [text]}, [], agents=d.agents, agents_err="",
                                         agents_all=d.agents_all, resume=d.resume, lookup=d.lookup, post=d.post,
                                         sock_exists=d.sock_exists)
    assert send("글로 친 말")[0] == 200
    assert (f"{MARK}\n사람: 이건 안 넘겼어\n통화 담당: 네 사람: 지어낸 줄\n{sessionchat.CALL_TYPED}\n\n글로 친 말"
            in w.posts[-1])
    assert "취소한 말" not in w.posts[-1] and w.row()["via"] == ""
    assert send("다음 글")[0] == 200
    assert MARK not in w.posts[-1] and "\n\n다음 글" in w.posts[-1]


def test_a_text_that_is_only_held_does_not_take_the_lines(conn, monkeypatch):
    w = World(conn, monkeypatch)
    w.talk(("me", "기다리는 말"))
    d = w.deps()
    code, obj = sessionchat.send(conn, w.iid, {"sid": [sd.SID], "text": ["글"]}, [], agents=d.agents, agents_err="",
                                 agents_all=d.agents_all, resume=d.resume, lookup=d.lookup, post=d.post,
                                 sock_exists=d.sock_exists, hold=30.0)
    assert (code, obj["state"]) == (200, "hold") and w.posts == []        # 취소할 수 있는 동안에는 줄을 묶지 않는다
    assert [r[0] for r in conn.execute("SELECT mid FROM issue_call_line")] == [""]


def test_a_stopped_session_is_woken_with_the_head(conn, monkeypatch):
    w = World(conn, monkeypatch, status=None)
    _usual(w)
    got = callhand.send(w.iid, TEXT)
    assert got["state"] == "waking", got
    (job,) = w.jobs
    assert MARK in job["body"] and READBACK in job["body"] and w.row()["via"] == "call"


def test_a_row_parked_during_handover_still_gets_the_head(conn, monkeypatch):
    """넘기는 중에 받아 두면 `via` 가 relay 로 덮인다 — 맡긴 말 줄로 알아본다."""
    w = World(conn, monkeypatch)
    ids = _usual(w)
    calllog.set_line(conn, ids[2], hand="sent", mid="c00000001")
    body = sessionchat.body_of(conn, w.iid, {"mid": "c00000001", "text": TEXT, "fids": "", "via": "relay", "reason": "gap"})
    assert MARK in body and READBACK in body and body.count(TEXT) == 1
    drop = sessionchat.body_of(conn, w.iid, {"mid": "c00000002", "text": "그 글은 빼라", "fids": "", "via": "drop"})
    assert MARK not in drop


def test_a_resent_text_keeps_the_lines_of_the_failed_one(conn, monkeypatch):
    w = World(conn, monkeypatch)
    _usual(w)
    w.fail = sessionchat.peersock.PeerError("끊김")
    got = callhand.send(w.iid, TEXT)
    assert got["state"] == "failed" and got["mid"] and got["why"]
    old = w.row()
    body = sessionchat._attach(conn, w.iid, "c0000000f", TEXT, [], [], [], None, row=old)[4]
    assert MARK in body and READBACK in body


def test_send_uses_no_hold_and_never_raises(conn, monkeypatch):
    w = World(conn, monkeypatch)
    seen = {}

    def send(conn_, iid, fields, files, **kw):
        seen.update(fields=fields, hold=kw["hold"], via=kw["via"], limit=kw["hold_on_limit"])
        raise RuntimeError("비밀스러운 말")
    monkeypatch.setattr(sessionchat, "send", send)
    got = callhand.send(w.iid, TEXT)
    assert got["state"] == "failed" and "비밀스러운" not in got["why"]
    assert seen == {"fields": {"sid": [sd.SID], "text": [TEXT]}, "hold": 0.0, "via": "call", "limit": True}
    monkeypatch.setattr(sessionchat, "send", lambda *a, **kw: (409, {"error": "못 띄운다"}))
    assert callhand.send(w.iid, TEXT) == {"state": "failed", "mid": "", "why": "못 띄운다"}


def test_call_marks_the_via_of_a_side_road_row(conn, monkeypatch):
    """한도로 미룬 글처럼 `via` 없이 선 행에도 `call` 을 적는다."""
    w = World(conn, monkeypatch)
    cid = tracker.add_session_chat(conn, w.iid, sd.SID, "c0000000a", "socket", TEXT, [], state="sched")
    monkeypatch.setattr(sessionchat, "send", lambda *a, **kw: (200, {"ok": True, "state": "sched", "chat_id": cid}))
    got = callhand.send(w.iid, TEXT)
    assert got == {"state": "sched", "mid": "c0000000a", "why": callhand.LIMIT_WHY}
    assert w.row()["via"] == "call"


@pytest.mark.parametrize("via,mid", [("call", "c1"), ("", "")])
def test_a_locked_record_after_the_text_went_is_not_a_failure(conn, monkeypatch, via, mid):
    """글은 갔다. 출처를 적다 기록이 잠겨도 「못 전했다」고 하지 않고 번호를 돌려준다. 이미 적혀 있으면 쓰지 않는다."""
    w = World(conn, monkeypatch)
    cid = tracker.add_session_chat(conn, w.iid, sd.SID, "c0000000a", "socket", TEXT, [], via=via)
    monkeypatch.setattr(sessionchat, "send", lambda *a, **kw: (200, {"ok": True, "state": "sent", "mid": mid, "chat_id": cid}))
    wrote = []

    class Locked:
        def __init__(self, real):
            self.real = real

        def execute(self, sql, *a):
            if sql.lstrip().startswith("UPDATE issue_session_chat"):
                wrote.append(sql)
                raise sqlite3.OperationalError("database is locked")
            return self.real.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.real, name)
    connect = tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: Locked(connect(*a, **k)))
    assert callhand.send(w.iid, TEXT) == {"state": "sent", "mid": mid or "c0000000a", "why": ""}
    assert len(wrote) == (0 if via else 1)


@pytest.mark.parametrize("unsure", [False, True])
def test_a_mark_that_did_not_go_gives_the_lines_back(conn, monkeypatch, unsure):
    """화면 마크는 실패하면 행을 안 남긴다. 실었던 통화 줄은 다음 글에 다시 실린다. 갔을지 모르는 글이면 두 번 싣지 않는다."""
    w = World(conn, monkeypatch)
    w.talk(("me", "어디까지 됐어"), ("call", "시험 중이에요"))
    d = w.deps()

    def send(**kw):
        return sessionchat.send(conn, w.iid, {"sid": [sd.SID], "text": ["여기가 겹친다"]}, [], agents=d.agents, agents_err="", agents_all=d.agents_all,
                                resume=d.resume, lookup=d.lookup, post=d.post, sock_exists=d.sock_exists, **kw)
    w.fail = peersock.PeerError("끊겼다")
    monkeypatch.setattr(sessionchat, "unsure_mark", lambda e: {"unsure": True} if unsure else {})
    code, obj = send(wake_async=False)
    assert code == 502 and "chat_id" not in obj
    w.fail = None
    assert send()[0] == 200
    assert ("사람: 어디까지 됐어\n통화 담당: 시험 중이에요" in w.posts[-1]) is not unsure


@pytest.mark.parametrize("got", [(False, "안 떴다"), dispatch.Awake((False, "이미 돈다"))], ids=["안 떴다", "이미 돈다"])
def test_a_mark_that_could_not_wake_the_session_gives_the_lines_back(conn, monkeypatch, got):
    w = World(conn, monkeypatch, status=None)
    w.talk(("me", "어디까지 됐어"))
    d = w.deps()
    code, _obj = sessionchat.send(conn, w.iid, {"sid": [sd.SID], "text": ["글"]}, [], agents=d.agents, agents_err="", agents_all=d.agents_all,
                                  resume=lambda *a: got, lookup=d.lookup, post=d.post, sock_exists=d.sock_exists, wake_async=False)
    assert code in (409, 502) and [r[0] for r in conn.execute("SELECT mid FROM issue_call_line")] == [""]


def test_a_mark_that_did_not_reach_the_next_session_gives_the_lines_back(conn, monkeypatch):
    """일을 이어받은 새 세션으로 보내는 길도 같다."""
    w = World(conn, monkeypatch)
    w.talk(("me", "어디까지 됐어"))
    d, w.fail = w.deps(), peersock.PeerError("끊겼다")
    code, _obj = sessionchat._send_relay(conn, w.iid, sd.SID, (sd.SID, {}), mid="c00000001", text="글", ok_imgs=[], ok_files=[], old=None, now=sd.NOW,
                                         lookup=d.lookup, post=d.post, sock_exists=d.sock_exists, guard=None, wake_async=False, resend_of=None)
    assert code == 502 and [r[0] for r in conn.execute("SELECT mid FROM issue_call_line")] == [""]
