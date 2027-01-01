"""통화에서 맡긴 말의 넘기기(이슈 #20871) — `callhand.send` 와, 보내는 본문 앞의 통화 머리(`sessionchat`)."""
import json
import sqlite3

import pytest

import calllog
import callhand
import chatsched
import dispatch
import forcerelay
import newround
import peersock
import sessionchat
import sessionchat_data as sd
import sessionwake
import tracker

MARK = sessionchat.CALL_MARK
HEAD = f"{MARK}\n{sessionchat.CALL_TELL}"     # 통화에서 온 글의 머리. 사람이 친 글에는 `MARK` 만 붙는다
TEXT = "시험 다시 돌려 줘"
READBACK = "시험을 다시 돌릴게요"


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
    said = f"{HEAD}\n사람: 어디까지 됐어\n통화 담당: 지금 시험 중이에요\n통화 담당: {READBACK}\n\n{TEXT}"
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
    assert "어디까지 됐어" not in w.posts[-1] and f"{HEAD}\n\n하나 더" in w.posts[-1]


def test_a_joined_request_is_not_repeated_in_the_head(conn, monkeypatch):
    """쉬었다 이어 한 말은 줄이 둘이고 맡기는 글은 하나다. 보낼 때도 다시 지을 때도 한 번만 실린다."""
    w = World(conn, monkeypatch)
    ids = w.talk(("me", "어디까지 됐어"), ("me", "운영에", "hold"), ("me", "배포해 줘", "hold"), ("call", "할게요"))
    mid = callhand.send(w.iid, "운영에 배포해 줘")["mid"]
    for i in ids[1:3]:
        calllog.set_line(conn, i, hand="sent", mid=mid)
    for body in (w.posts[-1], sessionchat.body_of(conn, w.iid, w.row())):
        assert f"{HEAD}\n사람: 어디까지 됐어\n통화 담당: 할게요\n\n운영에 배포해 줘" in body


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
    assert "취소한 말" not in w.posts[-1] and w.row()["via"] == "" and sessionchat.CALL_TELL not in w.posts[-1]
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


# ── 뜻이 지시로, 들린 말이 참고로 ────────────────────────────────────────────
MEAN = "운영 DB 를 백업한다\n그다음 배포한다"
FAST, EXACT = "운영 디비 100% 하고", "운영 DB 백업하고 배포해 줘"
HEARD = f"{sessionchat.CALL_HEARD}\n사람: "


def _asked(w):
    """앞서 오간 말 둘, 한 차례가 된 줄 둘(뜻과 다시 들은 글은 마지막 줄에), 되짚은 말 → 그 차례의 줄 번호들."""
    ids = w.talk(("me", "어디까지 됐어"), ("call", "시험 중이에요"), ("me", FAST, "hold"), ("me", "배포해 줘", "hold"), ("call", READBACK))
    calllog.set_line(w.conn, ids[3], mean=[{"t": t, "k": ""} for t in MEAN.split("\n")], exact=EXACT)
    return ids[2:4]


ASKED = f"{HEAD}\n사람: 어디까지 됐어\n통화 담당: 시험 중이에요\n통화 담당: {READBACK}\n\n{MEAN}\n\n{HEARD}{EXACT}"


def _is_asked(body, want=ASKED):
    assert want in body and body.count("운영 DB 를 백업한다") == 1 and body.count(EXACT) == 1 and FAST not in body, body
    return True


def _screen(w, text, **kw):
    """화면의 보내기."""
    d = w.deps()
    return sessionchat.send(w.conn, w.iid, {"sid": [sd.SID], "text": [text]}, [], agents=d.agents, agents_err="", agents_all=d.agents_all,
                            resume=d.resume, lookup=d.lookup, post=d.post, sock_exists=d.sock_exists, **kw)


def _own(w):
    return calllog.bound(w.conn, [r[0] for r in w.conn.execute("SELECT id FROM issue_call_line")])


def test_the_meaning_is_the_order_and_the_heard_words_follow(conn, monkeypatch):
    w = World(conn, monkeypatch)
    ids = _asked(w)
    got = callhand.send(w.iid, MEAN, lines=ids)
    assert got["state"] == "sent" and _is_asked(w.posts[-1]) and w.row()["text"] == MEAN
    assert _own(w) == dict.fromkeys(ids, got["mid"])
    assert _is_asked(sessionchat.body_of(conn, w.iid, w.row()))
    callhand.send(w.iid, "하나 더")
    assert EXACT not in w.posts[-1] and FAST not in w.posts[-1]


@pytest.mark.parametrize("exact", ["", "시험을 다시 돌려 줘"])
def test_words_handed_as_heard_are_not_written_twice(conn, monkeypatch, exact):
    w = World(conn, monkeypatch)
    ids = w.talk(("me", TEXT, "held"))
    calllog.set_line(conn, ids[0], exact=exact)
    callhand.send(w.iid, exact or TEXT, lines=ids)
    assert f"{HEAD}\n\n{exact or TEXT}" in w.posts[-1] and sessionchat.CALL_HEARD not in w.posts[-1] and w.posts[-1].count(exact or TEXT) == 1


def test_a_line_with_the_same_words_as_the_order_stays_talk(conn, monkeypatch):
    """글 자체인지는 줄 번호로 가린다. 앞에서 같은 말을 했어도 그 줄은 오간 말이다."""
    w = World(conn, monkeypatch)
    ids = w.talk(("me", TEXT), ("call", "무엇을요"), ("me", TEXT, "hold"))
    callhand.send(w.iid, TEXT, lines=ids[2:])
    assert f"{HEAD}\n사람: {TEXT}\n통화 담당: 무엇을요\n\n{TEXT}" in w.posts[-1] and w.posts[-1].count(TEXT) == 2


def test_a_typed_correction_is_the_order(conn, monkeypatch):
    w = World(conn, monkeypatch)
    ids = _asked(w)
    callhand.send(w.iid, "백업만 한다", lines=ids)
    assert f"\n\n백업만 한다\n\n{HEARD}{EXACT}" in w.posts[-1]


def test_a_woken_session_gets_the_same_body(conn, monkeypatch):
    w = World(conn, monkeypatch, status=None)
    assert callhand.send(w.iid, MEAN, lines=_asked(w))["state"] == "waking" and _is_asked(w.jobs[0]["body"])


def test_a_busy_wake_line_gets_the_same_body(conn, monkeypatch):
    w, held = World(conn, monkeypatch), []
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body, **kw: held.append(body) or True)
    assert callhand.send(w.iid, MEAN, lines=_asked(w))["state"] == "held" and _is_asked(held[0])


def test_a_stopped_turn_gets_the_same_body_after_it_ends(conn, monkeypatch):
    w = World(conn, monkeypatch, status="busy")
    monkeypatch.setattr(sessionchat, "stop_stands", lambda *a, **k: True)
    monkeypatch.setattr(sessionchat, "stop_look", lambda *a, **k: (True, None))
    got = callhand.send(w.iid, MEAN, lines=_asked(w))
    body = conn.execute("SELECT payload FROM work WHERE kind=?", (sessionchat.AFTER_KIND,)).fetchone()[0]
    assert got["state"] == "after" and _is_asked(sessionchat.body_of(conn, w.iid, w.row()))
    assert sessionchat.CALL_HEARD in json.loads(body)["body"]


def _parked(w, monkeypatch, ids, how, **kw):
    """세션을 넘기는 중이거나 새 회차가 받는 글 → 새 세션이 받은 본문."""
    if how == "relay":
        monkeypatch.setattr(tracker, "relay_active", lambda *a, **k: {"id": 1})
    else:
        monkeypatch.setattr(newround, "of_send", lambda *a, **k: newround.Need(**dict.fromkeys(newround.Need._fields)) if a[2] == "" else None)
        monkeypatch.setattr(chatsched, "pick_sid", lambda *a, **k: ("", ""))
        monkeypatch.setattr(newround, "begin", lambda *a, **k: None)
        monkeypatch.setattr(newround.issues, "launching", lambda iid: False)
        monkeypatch.setattr(newround.sessguard, "check_start", lambda *a, **k: type("V", (), {"ok": True, "reason": ""}))
    got = callhand.send(w.iid, MEAN, lines=ids, **kw)
    row = w.row()
    assert (got["state"], row["via"], row["sid"], row["mid"]) == ("held", "relay", "", got["mid"]) and w.posts == [], got
    return got


@pytest.mark.parametrize("how", ["relay", "round"])
def test_a_parked_request_arrives_whole(conn, monkeypatch, how):
    w = World(conn, monkeypatch)
    _parked(w, monkeypatch, _asked(w), how)
    assert forcerelay.deliver(conn, w.iid, sid=sd.SID, sock="/tmp/s.sock", post=w.post, n_new=2) == 1
    assert _is_asked(w.posts[-1])


def _sched(w, monkeypatch, ids, **kw):
    monkeypatch.setattr(chatsched, "limit_held", lambda *a, **k: True)
    got = callhand.send(w.iid, MEAN, lines=ids, **kw)
    assert got["state"] == "sched" and w.row()["mid"] == got["mid"]
    monkeypatch.setattr(chatsched, "limit_held", lambda *a, **k: False)
    return got


def test_a_request_put_off_by_the_limit_arrives_whole(conn, monkeypatch):
    w = World(conn, monkeypatch)
    _sched(w, monkeypatch, _asked(w))
    code, obj = chatsched.deliver(conn, w.iid, w.row(), sd.SID, w.deps(), now=sd.NOW, mark=False, human=True, alert=False)
    assert code == 200 and _is_asked(w.posts[-1]), obj


def _failed(w, ids):
    w.fail = peersock.PeerError("끊김")
    got = callhand.send(w.iid, MEAN, lines=ids)
    w.fail = None
    assert got["state"] == "failed" and got["mid"] == w.row()["mid"]
    for i in ids:
        calllog.set_line(w.conn, i, hand="failed", way="fail", mid=got["mid"])
    return w.row()


@pytest.mark.parametrize("parked", [False, True])
def test_a_failed_request_resent_from_the_screen_is_whole(conn, monkeypatch, parked):
    """다시 보낸 행은 출처가 비고 제 줄도 없다. 받아 뒀다가 나가면 옛 글의 번호를 행으로만 안다."""
    w = World(conn, monkeypatch)
    old = _failed(w, _asked(w))
    if parked:
        monkeypatch.setattr(tracker, "relay_active", lambda *a, **k: {"id": 1})
    assert _screen(w, old["text"], fids=old["fids"], resend_of=old["id"])[0] == 200
    if parked:
        forcerelay.deliver(conn, w.iid, sid=sd.SID, sock="/tmp/s.sock", post=w.post, n_new=2)
    assert _is_asked(w.posts[-1])


def test_a_failed_request_handed_again_with_another_meaning(conn, monkeypatch):
    """못 간 글의 다시 보내기가 된다. 못 간 뜻은 싣지 않고, 그 글과 함께 못 간 오간 말은 싣는다."""
    w = World(conn, monkeypatch)
    ids = _asked(w)
    old = _failed(w, ids)
    got = callhand.send(w.iid, "백업만 한다", lines=ids)
    body, row = w.posts[-1], w.row()
    assert (got["state"], row["resend_of"], row["text"]) == ("sent", old["id"], "백업만 한다")
    assert _is_asked(sessionchat.body_of(conn, w.iid, {**row, "text": MEAN})) and MEAN.split("\n")[0] not in body
    assert "사람: 어디까지 됐어" in body and body.count(EXACT) == 1 and "대신 이 글을 따른다" not in body


# ── 앞서 맡긴 말을 대신한다 ──────────────────────────────────────────────────
NEW, SAID = "배포하지 않는다", "아니 배포는 하지 마"
SWAP = "「운영 DB 를 백업한다 그다음 배포한다」 대신 이 글을 따른다."


def _again(w):
    """앞 글이 선 뒤에 한 말 → 그 줄 번호들. 거둔 말 하나와 사람을 기다리는 말 하나가 끼어 있다."""
    ids = w.talk(("me", "그리고 서버도 지워", "dropped"), ("me", "로그도 비워", "held"), ("me", SAID, "hold"), ("call", "네"))
    calllog.set_line(w.conn, ids[0], way="swap")
    calllog.set_line(w.conn, ids[2], mean=[{"t": NEW, "k": ""}])
    return ids[2:3]


def _is_swapped(body, head=""):
    assert f"{HEAD}\n{head}통화 담당: 네\n\n{SWAP}\n\n{NEW}\n\n{HEARD}{SAID}" in body, body
    assert EXACT not in body and FAST not in body and "서버도" not in body and "로그도" not in body
    return True


def _hand_and_mark(w, ids, **kw):
    got = callhand.send(w.iid, MEAN, lines=ids, **kw)
    for i in ids:
        calllog.set_line(w.conn, i, hand="sent", way="sent", mid=got["mid"])
    return got


def test_a_replacement_names_the_old_order_and_leaves_its_words_out(conn, monkeypatch):
    w = World(conn, monkeypatch)
    old = _hand_and_mark(w, _asked(w))
    got = callhand.send(w.iid, NEW, lines=_again(w), swap=old["mid"])
    assert got["state"] == "sent" and _is_swapped(w.posts[-1])
    first = conn.execute("SELECT * FROM issue_session_chat WHERE mid=?", (old["mid"],)).fetchone()
    assert (first["fate"], first["fate_row"], w.row()["text"]) == ("swap", w.row()["id"], f"{SWAP}\n\n{NEW}")
    assert _screen(w, "글로 친 말")[0] == 200
    assert SAID not in w.posts[-1] and "서버도" not in w.posts[-1] and "로그도" not in w.posts[-1]


def test_the_same_words_handed_again_replace_what_they_became(conn, monkeypatch):
    w = World(conn, monkeypatch)
    ids = _asked(w)
    _hand_and_mark(w, ids)
    callhand.send(w.iid, NEW, lines=ids)
    assert f"{HEAD}\n\n{SWAP}\n\n{NEW}\n\n{HEARD}{EXACT}" in w.posts[-1]


@pytest.mark.parametrize("how", ["sched", "relay"])
def test_an_order_that_has_not_gone_yet_is_taken_back(conn, monkeypatch, how):
    """미뤄 뒀거나 받아 둔 앞 글을 두면 둘 다 간다. 세션이 모르는 글이라 대신 줄도 없다."""
    w = World(conn, monkeypatch)
    ids = _asked(w)
    with monkeypatch.context() as m:
        old = _sched(w, m, ids) if how == "sched" else _parked(w, m, ids, "relay")
    got = callhand.send(w.iid, NEW, lines=_again(w), swap=old["mid"])
    left = [r[0] for r in conn.execute("SELECT mid FROM issue_session_chat WHERE state<>'withdrawn'")]
    assert got["state"] == "sent" and left == [got["mid"]]
    body = w.posts[-1]
    assert "대신 이 글을 따른다" not in body and EXACT not in body and FAST not in body and "서버도" not in body
    assert f"\n\n{NEW}\n\n{HEARD}{SAID}" in body and "사람: 어디까지 됐어" in body


def test_taking_back_a_replacement_keeps_what_it_replaced(conn, monkeypatch):
    """대신하던 글이 아직 안 갔다. 그 글을 또 바꾸면 세션이 아는 첫 글을 대신한다."""
    w = World(conn, monkeypatch)
    first = _hand_and_mark(w, _asked(w))
    with monkeypatch.context() as m:
        m.setattr(tracker, "relay_active", lambda *a, **k: {"id": 1})
        m.setattr(chatsched, "pick_sid", lambda *a, **k: (sd.SID, ""))
        mid = callhand.send(w.iid, "중간 뜻", lines=w.talk(("me", "중간 말", "hold")), swap=first["mid"])["mid"]
    callhand.send(w.iid, NEW, lines=_again(w), swap=mid)
    assert _is_swapped(w.posts[-1]) and "중간" not in w.posts[-1]


@pytest.mark.parametrize("how", ["sched", "relay", "resend"])
def test_a_replacement_is_the_same_on_the_side_roads(conn, monkeypatch, how):
    w = World(conn, monkeypatch)
    old = _hand_and_mark(w, _asked(w))
    ids = _again(w)
    with monkeypatch.context() as m:
        if how == "sched":
            m.setattr(chatsched, "limit_held", lambda *a, **k: True)
        elif how == "relay":
            m.setattr(tracker, "relay_active", lambda *a, **k: {"id": 1})
        else:
            w.fail = peersock.PeerError("끊김")
        w.posts.clear()
        got = callhand.send(w.iid, NEW, lines=ids, swap=old["mid"])
        w.fail = None
    row = w.row()
    assert got["state"] == {"sched": "sched", "relay": "held", "resend": "failed"}[how] and w.posts == []
    if how == "sched":
        chatsched.deliver(conn, w.iid, row, sd.SID, w.deps(), now=sd.NOW, mark=False, human=True, alert=False)
    elif how == "relay":
        forcerelay.deliver(conn, w.iid, sid=sd.SID, sock="/tmp/s.sock", post=w.post, n_new=2)
    else:
        callhand.send(w.iid, NEW, lines=ids)
    assert len(w.posts) == 1 and _is_swapped(w.posts[0])


# ── 거절과 잠긴 기록 ─────────────────────────────────────────────────────────

def test_a_refused_request_gives_everything_back(conn, monkeypatch):
    """행을 못 남기고 거절됐다. 줄은 어느 글도 아니고, 못 간 옛 글이던 줄은 그 글로 돌아간다."""
    w = World(conn, monkeypatch)
    ids = _asked(w)
    real = sessionchat.send
    monkeypatch.setattr(sessionchat, "send", lambda *a, **k: (409, {"error": "못 띄운다"}))
    assert callhand.send(w.iid, MEAN, lines=ids) == {"state": "failed", "mid": "", "why": "못 띄운다"}
    assert [r[0] for r in conn.execute("SELECT DISTINCT mid FROM issue_call_line")] == [""]
    monkeypatch.setattr(sessionchat, "send", real)
    old = _failed(w, ids)
    monkeypatch.setattr(sessionchat, "send", lambda *a, **k: 1 / 0)
    assert callhand.send(w.iid, MEAN, lines=ids)["state"] == "failed" and _own(w) == dict.fromkeys(ids, old["mid"])
    monkeypatch.setattr(sessionchat, "send", real)
    assert callhand.send(w.iid, MEAN, lines=ids)["state"] == "sent" and _is_asked(w.posts[-1])


def test_a_locked_record_does_not_stop_the_request(conn, monkeypatch):
    w = World(conn, monkeypatch)
    ids = _asked(w)

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(calllog, "bind", locked)
    assert callhand.send(w.iid, MEAN, lines=ids)["state"] == "sent"
    assert MARK in w.posts[-1] and MEAN in w.posts[-1] and FAST not in w.posts[-1]


def test_the_head_tells_what_to_do_when_the_two_differ():
    assert "짐작하지 말고 결정 카드로 되묻는다" in sessionchat.CALL_HEARD and "되돌리기 어려운 일은 이 글만으로 하지 말고" in MARK
