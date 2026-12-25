"""세션 대화 조작 몸통(이슈 #2112 판 2, `sessionacts`) — 카드 답 꼴·마감 뒤 새 글·끄고 답 보내기·다시 보내기·거두기.

지키는 것: 답 꼴은 서버가 짓고 늘 dict 다 · 열린 카드 행이 있으면 한 문장 답, 마감 지난 행이면 새 글(NOTE 포함) · 먼저 답한 쪽을
알린다 · 끄고 답 보내기는 세션이 안 꺼지면 글을 돌려준다 · 다시 보내기는 한 번만 · 거두기는 이미 넘어간 글을 못 거둔다 ·
카드 행 찾기는 한 규칙(`permask.card_of`) · 끄기의 안 읽은 글은 꼬리가 아니라 기록 전체의 큐로 센다.
"""
import datetime
import json

import pytest

import helpers
import permask
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionctl
import tracker
import transcript
import transcript_data as td
from transcript_data import T

QS = [{"question": "A와 B 중?", "header": "A/B", "multiSelect": False,
       "options": [{"label": "A (Recommended)"}, {"label": "B"}]},
      {"question": "무엇을 넣나?", "header": "범위", "multiSelect": True,
       "options": [{"label": "가"}, {"label": "나"}, {"label": "다"}]}]
ASK = {"questions": QS}
PICKS = {"0": {"labels": ["B"]}, "1": {"labels": ["가"]}}


def test_card_answers_follow_the_cli_shape():
    got = sessionacts.card_answers(QS, {"0": {"labels": ["A (Recommended)"]}, "1": {"labels": ["다", "가"], "other": "라"}})
    assert got == {"A와 B 중?": "A (Recommended)", "무엇을 넣나?": "다, 가, 라"}
    assert sessionacts.card_answers(QS, {"0": {"other": "둘 다 아님"}, "1": {"none": True}}) == {
        "A와 B 중?": "둘 다 아님", "무엇을 넣나?": ""}


@pytest.mark.parametrize("picks", [{"0": {"labels": ["A (Recommended)"]}}, {"0": {"labels": ["C"]}, "1": {"none": True}},
                                   {"0": {"other": " "}, "1": {"none": True}}])
def test_card_answers_refuse_incomplete_or_unknown(picks):
    with pytest.raises(ValueError):
        sessionacts.card_answers(QS, picks)


@pytest.mark.parametrize("picks", [["B"], {"0": "B", "1": {"none": True}}, {"0": {"labels": "B"}, "1": {"none": True}},
                                   {"0": {"labels": ["A (Recommended)", "B"]}, "1": {"none": True}},
                                   {"0": {"labels": ["B"], "other": "또"}, "1": {"none": True}},
                                   {"0": {"labels": ["B"]}, "1": {"labels": ["가"], "none": True}},
                                   {"0": {"labels": ["B"]}, "1": {"labels": ["가", "가"]}},
                                   {"0": {"labels": ["B"]}, "1": {"other": 3}}])
def test_card_answers_refuse_shapes_the_cli_cannot_make(picks):
    """P7 — 서버가 꼴을 짓는다: 하나 고름에 둘·라벨과 다른 답 함께·「하나도 안 고름」과 고름 함께·겹친 라벨·dict 아닌 것은 거절."""
    with pytest.raises(ValueError):
        sessionacts.card_answers(QS, picks)


def test_card_text_lists_every_question():
    t = sessionacts.card_text(QS, {"A와 B 중?": "B", "무엇을 넣나?": ""})
    assert t.startswith("질문 카드 「A/B」에 대한 사용자 답:") and "- A와 B 중? → B" in t and "- 무엇을 넣나? → (하나도 안 고름)" in t


# ── act ────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (False, "mute"))     # 폰에 안 갔다 — 이슈 카드는 그래도 기다린다


def _card_row(conn):
    return permask.open_request(conn, {"session_id": sd.SID, "session_name": "s", "tool_name": "AskUserQuestion",
                                       "tool_input": ASK, "can_answer": True})[0]


def _expire(conn, rid):
    conn.execute("UPDATE perm_ask SET state='expired', answered_at=? WHERE id=?",
                 (permask._stamp(datetime.datetime.now()), rid))
    conn.commit()


OPEN = [td.user("일을 해라", ts=T(1)), td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))]
DENIED = OPEN + [td.tool_result("q1", "The user has not answered…", ts=T(5), error=True), td.answer("답을 기다린다", ts=T(6)),
                 td.turn_end(ts=T(6))]


class _Env:
    def __init__(self, tmp_path, *, sock=True):
        self.posts, self.resumes, self.stops, self.gone = [], [], [], []
        self.sock = tmp_path / "s.sock"
        if sock:
            self.sock.write_text("")
        self.cwd = tmp_path

    def lookup(self, sid):
        return {"sock": str(self.sock), "pid": 4242} if self.sock.exists() else None

    def post(self, sock, body, **kw):
        self.posts.append((sock, body))

    def resume(self, sid, prompt, cwd):
        self.resumes.append((sid, prompt, cwd))
        return True, "woke"

    def stop_session(self, bg):
        self.stops.append(bg)
        return True, "stopped"

    def agents_all(self):
        return [{"sid": sd.SID, "cwd": str(self.cwd)}], ""


def _act(env, conn, iid, op, fields, *, registry=None, wait_gone=None, tail=transcript.tail_rows, **kw):
    fields = {k: [v if isinstance(v, str) else json.dumps(v)] for k, v in {"sid": sd.SID, **fields}.items()}
    return sessionacts.act(conn, iid, op, fields, agents=sd.live(), agents_err="", agents_all=env.agents_all,
                           registry=[sd.reg(status="busy")] if registry is None else registry, resume=env.resume,
                           lookup=env.lookup, post=env.post, stop_session=env.stop_session,
                           wait_gone=wait_gone or (lambda sid, **k: env.gone.append(sid) or True), tail=tail,
                           **{"now": sd.NOW, **kw})


def test_card_answer_goes_to_the_open_row(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    assert _act(env, conn, iid, "card", {"picks": PICKS}) == (200, {"ok": True, "state": "answered"})
    row = permask.get(conn, rid)
    assert row["state"] == "allow" and json.loads(row["answers"]) == {"A와 B 중?": "B", "무엇을 넣나?": "가"}
    assert env.posts == [] and env.resumes == []


def test_card_after_the_deadline_goes_as_a_message(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _expire(conn, _card_row(conn))
    sd.rows_file(tmp_path, monkeypatch, DENIED)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS})
    assert code == 200 and obj["as"] == "message" and obj["state"] == "sent"
    (sock, body), = env.posts
    assert sessionchat.NOTE in body and "질문 카드 「A/B」에 대한 사용자 답:" in body and "- 무엇을 넣나? → 가" in body
    assert [c["mid"] for c in tracker.session_chats(conn, iid, sd.SID)] == [obj["mid"]]


def test_card_answered_elsewhere_is_late(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    assert permask.answer_card(conn, rid, {"A와 B 중?": "A (Recommended)", "무엇을 넣나?": ""}) == (True, "")
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS})
    assert code == 200 and obj == {"late": "answered", "by": "panel", "at": permask.get(conn, rid)["answered_at"][11:19]}
    assert json.loads(permask.get(conn, rid)["answers"])["A와 B 중?"] == "A (Recommended)"      # 늦은 답은 덮지 않는다
    permask.close_terminal(conn, rid2 := _card_row(conn))
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS})
    assert obj["late"] == "answered" and obj["by"] == "terminal" and rid2 > rid


def test_card_without_a_hook_row_asks_for_kill_answer(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS})
    assert code == 409 and obj["nohook"] is True and "끄고 답 보내기" in obj["error"]
    code, obj = _act(env, conn, iid, "card", {"picks": {"0": {"labels": ["C"]}}})
    assert code == 409 and obj.get("nohook")                                    # 훅 없음이 꼴 검사보다 먼저 — 손잡이를 바꾸라
    _card_row(conn)
    assert _act(env, conn, iid, "card", {"picks": {"0": {"labels": ["C"]}}})[0] == 400
    assert _act(env, conn, iid, "card", {"picks": "꼴 아님"})[0] == 400


def test_card_of_does_not_take_an_older_row_with_the_same_questions(conn, tmp_path, monkeypatch):
    """F8 — 같은 물음을 다시 물은 새 카드에, 그 카드보다 먼저 만든 옛 행(마감 지남)을 붙이지 않는다(훅이 막 행을 만들기 전 틈)."""
    iid = sd.issue_with_session(conn)
    old = _card_row(conn)
    _expire(conn, old)
    conn.execute("UPDATE perm_ask SET created_at=? WHERE id=?",
                 (permask._stamp(datetime.datetime.now() - datetime.timedelta(hours=1)), old))
    conn.commit()
    now_ts = transcript._utc_iso(datetime.datetime.now().timestamp() - 60)
    rows = [td.user("일", ts=now_ts), td.tool_use("AskUserQuestion", "q2", ASK, ts=now_ts)]
    tool, row = permask.card_of(conn, sd.SID, rows)
    assert tool["id"] == "q2" and row is None
    new = _card_row(conn)
    assert permask.card_of(conn, sd.SID, rows)[1]["id"] == new
    assert permask.card_of(conn, sd.SID, rows + [td.tool_use("Bash", "b1", {"command": "ls"}, ts=now_ts)]) is None
    env = _Env(tmp_path)
    sd.rows_file(tmp_path, monkeypatch, [td.user("일", ts=T(1))])
    assert _act(env, conn, iid, "card", {"picks": PICKS})[0] == 409                  # 기록에 카드가 없다
    sd.rows_file(tmp_path, monkeypatch, [td.user("일", ts=T(1)), td.tool_use("AskUserQuestion", "q3", {"x": 1}, ts=T(2))])
    assert _act(env, conn, iid, "card", {"picks": PICKS})[1].get("nohook") is True           # 물음 없는 입력은 행과 맞추지 않는다
    assert _act(env, conn, iid, "kill-answer", {"picks": PICKS})[0] == 400 and env.stops == []   # 꼴이 틀리면 끄지 않는다


def test_kill_answer_keeps_the_text_when_the_session_stays(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "kill-answer", {"picks": PICKS}, wait_gone=lambda sid, **k: False)
    assert code == 409 and obj["error"] == "못 보냈다 — 세션이 아직 꺼지지 않았다"
    assert obj["keep"] == sessionacts.card_text(QS, {"A와 B 중?": "B", "무엇을 넣나?": "가"})
    assert env.stops == [sd.BG] and env.posts == [] and env.resumes == []
    assert tracker.session_chats(conn, iid, sd.SID) == []


def test_kill_answer_wakes_with_the_answer_once_the_session_is_gone(conn, tmp_path, monkeypatch, _isolate_sessionwake):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path, sock=False)                  # 꺼진 뒤 — 소켓이 없어 깨우기 길
    seen = {}
    code, obj = _act(env, conn, iid, "kill-answer", {"picks": PICKS},
                     wait_gone=lambda sid, **k: seen.update(sid=sid, **k) or True)
    assert code == 200 and obj["state"] == "waking" and env.stops == [sd.BG]
    import sessguard
    assert seen == {"sid": sd.SID, "registry": sessguard.registry_rows}                       # F7 — 부를 수 있는 등록부
    assert tracker.session_chats(conn, iid, sd.SID)[0]["state"] == "waking" and len(_isolate_sessionwake) == 1
    gone = _act(env, conn, iid, "kill-answer", {"picks": PICKS}, registry=[])               # 이미 꺼짐 — 곧바로 보낸다
    assert gone[0] == 200 and env.stops == [sd.BG]


def test_a_confirmed_kill_ends_the_resume_grace(conn, tmp_path, monkeypatch, _isolate_sessionwake):
    """합격 측정 D5 — 깨우기 성공 뒤 유예(`RESUME_GRACE_S`, 새 pid 가 캐시에 보일 때까지 두 번째 --resume 막이) 안에 끄고 보내면
    409 「이미 이어 띄우는 중이다」였다. 끄기가 성공하면 그 세션은 끝났다 — 유예를 거두어 다음 글이 깨운다. 도는 깨우기(자리
    무한대)는 거두지 않는다 — 일이 끝날 때 놓는다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    assert sessionchat._claim_wake(sd.SID)
    sessionchat._release_wake(sd.SID, True)                 # 방금 깨웠다 — 유예 60초
    assert sessionchat.waking(sd.SID)
    assert _act(env, conn, iid, "kill", {})[0] == 200 and env.stops == [sd.BG]
    assert not sessionchat.waking(sd.SID)
    env.sock.unlink()                                       # 꺼졌다 — 다음 글은 깨우기 길
    code, obj = sessionchat.send(conn, iid, {"sid": [sd.SID], "text": ["이어 가"]}, [], agents=sd.live(), agents_err="",
                                 agents_all=env.agents_all, resume=env.resume, lookup=env.lookup, post=env.post)
    assert (code, obj["state"]) == (200, "waking")
    monkeypatch.setitem(sessionchat._waking, sd.SID, float("inf"))      # 다른 길이 이어 띄우는 중 — 끄기가 자리를 빼앗지 않는다
    env.sock.write_text("")
    assert _act(env, conn, iid, "kill", {})[0] == 200 and sessionchat.waking(sd.SID)


def test_a_kill_during_forwarding_does_not_rearm_the_grace(conn, tmp_path, monkeypatch, _isolate_sessionwake):
    """재리뷰 N1 — 깨우기 일이 넘기기 단계(첫 글이 읽히기 전)일 때 끄면 `end_grace` 는 도는 자리(무한대)를 두고, 일은 세션이 사라져
    (`WHY_GONE`) 끝난다. 그때 「받았다」로 60초 유예를 다시 세우면 끄고 곧바로 보낸 글이 D5 처럼 409 다. 사라짐으로 끝난 일은 유예 없이
    자리를 놓는다 — 다음 글이 곧바로 깨운다."""
    import sessionwake
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    assert sessionchat._claim_wake(sd.SID)
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "resume", "깨운 글", [], state="waking")
    job = {"iid": iid, "sid": sd.SID, "chat_id": cid, "mid": "c1a2b3c4d", "body": "본문", "cwd": "/tmp", "path": "",
           "on_done": None}
    sessionwake.start(job, spawn=lambda fn: None)                     # 넘기기 일이 메모리에 있다(스레드 없음)
    assert _act(env, conn, iid, "kill", {})[0] == 200 and env.stops == [sd.BG]
    assert sessionchat.waking(sd.SID)                                 # 도는 자리는 끄기가 빼앗지 않는다
    regs, t = iter([[sd.reg()]]), [0.0]                               # 깨어 등록부에 섰다가 — 끄기로 사라진다
    sessionwake.run(job, resume=lambda *x: (True, "woke"), registry=lambda: next(regs, []), size_of=lambda p: 0,
                    job_state=lambda id8: None, read_rows=lambda p: [], lookup=lambda s: None, post=env.post,
                    connect=tracker.connect, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
    assert not sessionwake.running(sd.SID) and not sessionchat.waking(sd.SID)
    env.sock.unlink()
    code, obj = sessionchat.send(conn, iid, {"sid": [sd.SID], "text": ["이어 가"]}, [], agents=sd.live(), agents_err="",
                                 agents_all=env.agents_all, resume=env.resume, lookup=env.lookup, post=env.post)
    assert (code, obj["state"]) == (200, "waking")


@pytest.mark.parametrize("limit", [None, 900])
def test_kill_counts_only_this_process_unread_across_resumes(conn, tmp_path, monkeypatch, limit):
    """합격 측정 D4 — 끄기 + 이어 띄우기를 두 번 거친 기록에서 끄기 행 `unread` 는 지금 프로세스가 못 읽은 글 하나다(1→2→3 으로
    늘지 않고 읽은 글을 세지 않는다). 프로세스 끝 행(`cost-state`)도 큐 행처럼 기록 전체에서 읽고, 꼬리에 든 같은 행을 다시 붙이지
    않는다(붙이면 큐 뒤에서 다시 비워 0건이 된다). 확인 칸(`kill_data`, 조각 꼬리)도 같은 셈이다."""
    import test_sessionctl
    iid = sd.issue_with_session(conn)
    rows = test_sessionctl._cycles() + [td.answer("가" * 300, ts=T(20))]
    sd.rows_file(tmp_path, monkeypatch, rows)
    env = _Env(tmp_path)
    tail = transcript.tail_rows if limit is None else (lambda p: transcript.tail_rows(p, limit=limit))
    assert _act(env, conn, iid, "kill", {}, tail=tail)[0] == 200
    kill, = [r for r in tracker.session_ctls(conn, sd.SID) if r["kind"] == "kill"]
    assert json.loads(kill["detail"])["unread"] == ["c00000006"]
    kd = sessionchat.kill_data(rows, [], {"tool": None}, True)
    assert [u["mid"] for u in kd["unread"]] == ["c00000006"]


def test_kill_counts_unread_from_the_whole_queue_not_the_tail(conn, tmp_path, monkeypatch):
    """Task 5 넘김 — 꼬리 512KB 만 주면 꼬리 앞 enqueue 를 꼬리 안 dequeue 가 엉뚱하게 뺀다. 끄기는 기록 전체의 큐를 센다."""
    iid = sd.issue_with_session(conn)
    mk = "[관제소 이슈 #7 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]\n{text}"
    rows = [td.queue_op("enqueue", mk.format(mid="c0000000a", text="첫"), ts=T(1)),
            td.queue_op("enqueue", mk.format(mid="c0000000b", text="둘"), ts=T(2)),
            td.answer("가" * 4000, ts=T(3)), td.queue_op("dequeue", ts=T(4))]
    sd.rows_file(tmp_path, monkeypatch, rows)
    env = _Env(tmp_path)
    short = lambda p: transcript.tail_rows(p, limit=600)                          # noqa: E731 — 꼬리에 dequeue 만 든다
    assert transcript.unread_queue(short(transcript.path_for(sd.SID))) == []
    code, obj = _act(env, conn, iid, "kill", {}, tail=short)
    assert code == 200 and env.stops == [sd.BG]
    kill, = [r for r in tracker.session_ctls(conn, sd.SID) if r["kind"] == "kill"]
    assert json.loads(kill["detail"])["unread"] == ["c0000000b"]


def test_stop_and_cancel_go_through_sessionctl(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    import os
    os.makedirs(f"{sessionctl.root()}/{sd.SID}", exist_ok=True)
    open(f"{sessionctl.root()}/{sd.SID}/cap", "w").write("1")
    code, obj = _act(env, conn, iid, "stop", {})
    assert code == 200 and obj["ok"] is True and sessionctl.marker(sd.SID)["id"] == obj["id"]
    assert _act(env, conn, iid, "stop/cancel", {}) == (200, {"ok": True}) and sessionctl.marker(sd.SID) is None
    assert _act(env, conn, iid, "stop", {}, registry=[sd.reg(status="idle")])[1]["late"] == "idle"


def test_registry_unread_makes_no_judgement(conn, tmp_path, monkeypatch):
    """F7 — 등록부를 못 읽었으면(None) 멈춤·끄기는 판정하지 않는다(502), 끄기 함수는 부르지 않는다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    fields = {k: [v] for k, v in {"sid": sd.SID}.items()}
    for op in ("stop", "kill"):
        code, obj = sessionacts.act(conn, iid, op, fields, agents=sd.live(), agents_err="", agents_all=env.agents_all,
                                    registry=None, resume=env.resume, lookup=env.lookup, post=env.post,
                                    stop_session=env.stop_session, now=sd.NOW)
        assert code == 502 and obj == {"error": sessionctl.REG_FAIL}
    assert env.stops == []


def test_resend_and_withdraw_races(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    old = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "다시 갈 글", [], state="failed",
                                   reason="세션 소켓에 못 붙었다")
    code, obj = _act(env, conn, iid, "resend", {"mid": "c00000001"})
    assert code == 200 and obj["state"] == "sent"
    new, = [c for c in tracker.session_chats(conn, iid, sd.SID) if c["resend_of"] is not None]
    assert new["resend_of"] == old and new["text"] == "다시 갈 글" and "다시 갈 글" in env.posts[0][1]
    assert _act(env, conn, iid, "resend", {"mid": "c00000001"}) == (200, {"late": "resent", "mid": new["mid"]})
    assert len(env.posts) == 1
    assert _act(env, conn, iid, "resend", {"mid": new["mid"]})[0] == 409                    # 전달 안 됨인 글만
    held = tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "socket", "받아 둔 글", [], state="held")
    tracker.set_session_chat_state(conn, held, "sent", only_from="held")                    # 넘기기 일이 먼저 넘겼다
    at = tracker.session_chats(conn, iid, sd.SID)[-1]["updated"][11:19]
    assert _act(env, conn, iid, "withdraw", {"mid": "c00000002"}) == (200, {"late": "delivered", "at": at})
    tracker.add_session_chat(conn, iid, sd.SID, "c00000003", "socket", "거둘 글", [], state="held")
    assert _act(env, conn, iid, "withdraw", {"mid": "c00000003"}) == (200, {"ok": True, "state": "withdrawn"})
    assert tracker.session_chats(conn, iid, sd.SID)[-1]["state"] == "withdrawn"
    assert _act(env, conn, iid, "withdraw", {"mid": "c00000003"}) == (200, {"ok": True, "state": "withdrawn"})
    assert _act(env, conn, iid, "withdraw", {"mid": "c0000000f"})[0] == 409


def test_act_passes_the_guard_to_send(conn, tmp_path, monkeypatch):
    """F6 — 보내는 갈래(카드 새 글·다시 보내기·끄고 답 보내기)는 산 세션 하나 가드를 지난다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "글", [], state="failed", reason="x")
    seen = []
    code, obj = _act(env, conn, iid, "resend", {"mid": "c00000001"}, guard=lambda c, bg, resume: seen.append(bg) or "막음")
    assert (code, obj, seen) == (409, {"error": "막음"}, [sd.BG]) and env.posts == []


def test_sid_check_is_sessionchats(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    assert _act(env, conn, iid, "stop", {"sid": "x"}) == (400, {"error": "세션 ID 꼴이 아니다"})
    assert _act(env, conn, iid, "stop", {"sid": sd.SID2}) == (400, {"error": "이 이슈의 세션이 아니다"})


TERM_ANSWERED = OPEN + [td.tool_result("q1", 'User has answered your questions: "A와 B 중?"="B"', ts=T(5)),
                        td.answer("B 로 간다", ts=T(6)), td.tool_use("Bash", "b1", ts=T(7))]
TERM_DONE = OPEN + [td.tool_result("q1", 'User has answered your questions: "A와 B 중?"="B"', ts=T(5)),
                    td.answer("B 로 했다", ts=T(6)), td.turn_end(ts=T(6))]
ESC = OPEN + [td.user("[Request interrupted by user for tool use]", ts=T(5))]


def test_kill_answer_does_not_kill_for_a_card_answered_in_the_terminal(conn, tmp_path, monkeypatch):
    """리뷰 I1 (a) — 훅 행 없는 카드를 터미널에서 이미 답하고 턴을 끝냈으면(또는 Esc) 아무도 기다리지 않는다: 끄지도 보내지도 않는다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    for rows in (TERM_DONE, ESC):
        sd.rows_file(tmp_path, monkeypatch, rows)
        assert _act(env, conn, iid, "kill-answer", {"picks": PICKS}) == (409, {"error": sessionacts.NO_CARD})
        assert _act(env, conn, iid, "card", {"picks": PICKS}) == (409, {"error": sessionacts.NO_CARD})
    assert env.stops == [] and env.posts == [] and env.resumes == []
    sd.rows_file(tmp_path, monkeypatch, TERM_ANSWERED)
    assert permask.card_of(conn, sd.SID, transcript.tail_rows(transcript.path_for(sd.SID))) is None    # 카드가 마지막 도구가 아니다


def test_closed_card_with_a_pending_row_is_not_answered(conn, tmp_path, monkeypatch):
    """리뷰 I1 (b) — 카드에 이미 결과가 있는데(터미널 답·Esc·훅이 닫기 전에 죽음) 행이 pending 이면 답을 싣지 않는다(읽을 훅이 없다)."""
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    env = _Env(tmp_path)
    for rows in (TERM_DONE, ESC):
        sd.rows_file(tmp_path, monkeypatch, rows)
        assert _act(env, conn, iid, "card", {"picks": PICKS}) == (409, {"error": sessionacts.NO_CARD})
    assert permask.get(conn, rid)["state"] == "pending" and permask.get(conn, rid)["answers"] == ""
    _expire(conn, rid)                                   # 마감 deny 뒤 닫힌 카드는 카드다 — 새 글로
    sd.rows_file(tmp_path, monkeypatch, DENIED)
    assert permask.card_of(conn, sd.SID, transcript.tail_rows(transcript.path_for(sd.SID)))[1]["id"] == rid


ESC_RESULT = OPEN + [td.tool_result("q1", "[Request interrupted by user for tool use]", ts=T(5)),
                     td.user("[Request interrupted by user for tool use]", ts=T(5))]


def test_esc_card_past_the_deadline_is_not_answered(conn, tmp_path, monkeypatch):
    """R8 (리뷰 I2) — Esc 로 끊긴 카드는 행이 `allow`(먼저 답함)일 때만 카드다. 훅은 Esc 뒤에도 살아 마감에 행을 `expired` 로
    닫는다 — 시계만으로 사람이 터미널에서 넘긴 카드가 되살아나 새 글을 보내면 안 된다. 그리기(`_late_card`)와 한 규칙(F8)."""
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    env = _Env(tmp_path)
    _expire(conn, rid)
    for rows in (ESC, ESC_RESULT):
        sd.rows_file(tmp_path, monkeypatch, rows)
        assert _act(env, conn, iid, "card", {"picks": PICKS}) == (409, {"error": sessionacts.NO_CARD})
        assert permask.card_of(conn, sd.SID, rows) is None
    assert env.posts == [] and env.resumes == [] and permask.get(conn, rid)["answers"] == ""
    conn.execute("UPDATE perm_ask SET state='allow', answers='{}' WHERE id=?", (rid,))      # 먼저 답한 카드는 늦음을 알린다
    assert permask.card_of(conn, sd.SID, ESC_RESULT)[1]["id"] == rid


def test_terminal_answer_at_the_deadline_is_not_a_late_card(conn, tmp_path, monkeypatch):
    """합격 측정 D2 — 마감 순간 터미널 답으로 행은 사유 없는 `expired` 인데 도구 결과는 답이다(마감 deny 는 `is_error`). 세션은
    그 답으로 이어 갔다 — 카드가 아니다(같은 답을 새 글로 또 보내지 않는다). 그리기와 같은 한 규칙(`card_of`, F8)."""
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    _expire(conn, rid)
    rows = OPEN + [td.tool_result("q1", 'Your questions have been answered: "A와 B 중?"="B".', ts=T(5)),
                   td.answer("B 로 간다", ts=T(6)), td.turn_end(ts=T(6))]
    sd.rows_file(tmp_path, monkeypatch, rows)
    env = _Env(tmp_path)
    assert permask.card_of(conn, sd.SID, rows) is None
    for op in ("card", "kill-answer"):
        assert _act(env, conn, iid, op, {"picks": PICKS}) == (409, {"error": sessionacts.NO_CARD})
    assert env.posts == [] and env.stops == [] and permask.get(conn, rid)["answers"] == ""
    assert permask.card_of(conn, sd.SID, DENIED)[1]["id"] == rid             # 마감 deny 로 닫힌 카드는 그대로 늦은 카드


def test_kill_answer_with_a_hook_row_answers_without_killing(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    assert _act(env, conn, iid, "kill-answer", {"picks": PICKS}) == (200, {"ok": True, "state": "answered"})
    assert env.stops == [] and permask.get(conn, rid)["state"] == "allow"


def test_two_answers_after_the_deadline_send_once(conn, tmp_path, monkeypatch):
    """R6 — 마감 뒤 두 번 누름·두 패널: 행 잡기 한 문장이 가른다. 이긴 쪽만 새 글, 진 쪽은 늦음. 못 보냈으면 잡기를 놓는다."""
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    _expire(conn, rid)
    sd.rows_file(tmp_path, monkeypatch, DENIED)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS}, guard=lambda c, bg, resume: "막음")
    assert (code, obj) == (409, {"error": "막음", "as": "message"}) and env.posts == []
    assert permask.get(conn, rid)["answers"] == ""                                       # 행도 글도 없다 — 놓았다
    first = _act(env, conn, iid, "card", {"picks": PICKS})
    second = _act(env, conn, iid, "card", {"picks": {"0": {"labels": ["A (Recommended)"]}, "1": {"none": True}}})
    assert first[0] == 200 and first[1]["as"] == "message" and len(env.posts) == 1
    row = permask.get(conn, rid)
    assert row["state"] == "expired" and json.loads(row["answers"])["A와 B 중?"] == "B"
    assert second == (200, {"late": "answered", "by": "panel", "at": row["answered_at"][11:19]})
    assert len(tracker.session_chats(conn, iid, sd.SID)) == 1
    assert permask.api_state(conn, rid)[1]["state"] == "expired"                          # 훅은 expired 의 answers 를 결정으로 안 쓴다


def test_deadline_passed_before_the_hook_expired_the_row_still_sends(conn, tmp_path, monkeypatch):
    """마감은 지났는데 훅이 아직 `/expire` 를 안 쳐 행이 pending 이면(지금 본 상태 expired) 그것도 새 글로 — 늦음이 아니다."""
    iid = sd.issue_with_session(conn)
    rid = _card_row(conn)
    conn.execute("UPDATE perm_ask SET expires_at=? WHERE id=?",
                 (permask._stamp(datetime.datetime.now() - datetime.timedelta(seconds=5)), rid))
    conn.commit()
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "card", {"picks": PICKS}, now=datetime.datetime.now().timestamp())
    assert code == 200 and obj["as"] == "message" and len(env.posts) == 1
    assert permask.expire(conn, rid)[0] == "expired" and permask.get(conn, rid)["answers"] != ""


# ── 최종 리뷰 I1 — 끄고 답 보내기는 끈 뒤 보내기가 거절돼도 답 글을 잃지 않는다 ─────────────────────────────────────

ANSWER = sessionacts.card_text(QS, {"A와 B 중?": "B", "무엇을 넣나?": "가"})


def test_kill_answer_asks_the_wake_guard_before_killing(conn, tmp_path, monkeypatch):
    """끄기는 되돌릴 수 없다 — 이어 띄우기 가드(`resume=True`)가 거절할 길이면 끄지 않고 거절한다(카드는 그대로 남아 다시 고른다).
    가드는 대상 세션 자신을 「다른 산 세션」으로 세지 않는다(`sessguard.check_start` 의 caller)."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path)
    seen = []
    code, obj = _act(env, conn, iid, "kill-answer", {"picks": PICKS},
                     guard=lambda c, bg, resume: seen.append((bg, resume)) or ("산 세션이 이미 있다" if resume else ""))
    assert (code, obj) == (409, {"error": "산 세션이 이미 있다"})
    assert seen == [(sd.BG, True)] and env.stops == [] and env.posts == [] and env.resumes == []
    assert tracker.session_ctls(conn, sd.SID) == []


@pytest.mark.parametrize("case", ["guard", "waking", "lookup", "cwd"])
def test_kill_answer_returns_the_answer_when_the_send_after_the_kill_is_refused(conn, tmp_path, monkeypatch, case):
    """끈 뒤의 보내기가 `mid` 없이 거절되면(가드·깨우기 자리·`agents --all` 조회 실패·작업 폴더 없음) 응답에 `keep`(고른 답 글)을
    싣는다 — 세션은 이미 꺼져 카드가 내려가고, 고른 답을 다시 고를 자리가 없다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    env = _Env(tmp_path, sock=False)                  # 꺼진 뒤 — 깨우기 길
    calls = []
    guard = None
    if case == "guard":                               # 끄기 전에는 통과, 끈 뒤에 다른 세션이 떴다
        def guard(c, bg, resume):
            calls.append(resume)
            return "" if len(calls) == 1 else "산 세션이 떴다"
    elif case == "waking":
        assert sessionchat._claim_wake(sd.SID)        # 다른 길(`codesend`·`coord`)이 이어 띄우는 중
    elif case == "lookup":
        env.agents_all = lambda: (None, "ssh 끊김")
    else:
        env.agents_all = lambda: ([{"sid": sd.SID, "cwd": ""}], "")
    code, obj = _act(env, conn, iid, "kill-answer", {"picks": PICKS}, guard=guard)
    assert code != 200 and obj["keep"] == ANSWER and obj.get("error") and "mid" not in obj
    assert env.stops == [sd.BG] and env.resumes == [] and tracker.session_chats(conn, iid, sd.SID) == []


# ── 모델 바꾸기(이슈 #20061) — 끊고 지금 / 쉬는 중·꺼진 세션 바꾸기 ─────────────────────────────

import claude_run  # noqa: E402
import dispatch  # noqa: E402
import talkacts  # noqa: E402

BUSY = [td.user("일을 해라", ts=T(1)), td.tool_use("Bash", "b1", {"command": "make"}, ts=T(3))]
FLAGS = ["--bg", "--model", "opus", "--effort", "high"]


def _jobs(flags=FLAGS):
    return sd.respawn_state(list(flags))


def _flags(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)["respawnFlags"]


def _model(env, conn, iid, how, *, status, model="sonnet", effort="high", **kw):
    reg = [] if status is None else [sd.reg(status=status)]
    return _act(env, conn, iid, "model", {"how": how, "model": model, "effort": effort, "was": "Opus 5.5 high"},
                registry=reg, **kw)


def _model_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[모델]")]


def test_cut_kills_edits_the_options_and_sends_the_continue_line(conn, tmp_path, monkeypatch, _isolate_sessionwake):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path, sock=False)                       # 끈 뒤 — 소켓이 없어 깨우기 길
    code, obj = _model(env, conn, iid, "cut", status="busy")
    assert code == 200 and obj["how"] == "cut" and obj["state"] == "waking" and env.stops == [sd.BG]
    assert obj["flags_prev"] == {"model": "opus", "effort": "high"} and obj["label"] == "Sonnet high"
    assert _flags(p) == ["--bg", "--model", "sonnet", "--effort", "high"]
    (chat,) = tracker.session_chats(conn, iid, sd.SID)
    assert chat["text"] == "모델을 Sonnet high로 바꾸느라 하던 일이 끊겼다. 이어서 한다."
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("sonnet", "high")
    assert _model_logs(conn, iid) == ["[모델] Opus 5.5 high → Sonnet high (지금 세션)"]


def test_swap_on_an_idle_session_kills_edits_and_leaves_it_off(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, "swap", status="idle")
    assert code == 200 and obj["how"] == "swap" and env.stops == [sd.BG]
    assert env.posts == [] and env.resumes == [] and tracker.session_chats(conn, iid, sd.SID) == []
    assert _flags(p) == ["--bg", "--model", "sonnet", "--effort", "high"]
    assert obj["prev"] == {"model": "", "effort": ""}


def test_swap_on_a_stopped_session_only_edits(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path, sock=False)
    code, obj = _model(env, conn, iid, "swap", status=None)
    assert code == 200 and obj["how"] == "swap" and env.stops == []
    assert _flags(p)[2] == "sonnet"


def test_swap_pressed_but_now_busy_changes_nothing(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    assert _model(env, conn, iid, "swap", status="busy") == (409, {"late": "busy"})
    assert env.stops == [] and _flags(p) == FLAGS and tracker.get(conn, iid)["launch_model"] == ""
    assert _model_logs(conn, iid) == []


def test_cut_pressed_but_now_idle_takes_the_idle_path(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, "cut", status="idle")
    assert code == 200 and obj["how"] == "swap" and tracker.session_chats(conn, iid, sd.SID) == []


def test_waiting_session_gets_no_change_now(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    assert _model(env, conn, iid, "cut", status="waiting") == (409, {"late": "waiting"})
    assert env.stops == [] and _flags(p) == FLAGS


def test_terminal_session_without_saved_options_fails_closed(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, "cut", status="busy")
    assert code == 409 and obj["terminal"] is True and obj["error"] == sessionacts.TERMINAL
    assert env.stops == [] and tracker.get(conn, iid)["launch_model"] == ""


def test_cut_asks_the_guard_before_killing(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    seen = []
    code, obj = _model(env, conn, iid, "cut", status="busy",
                       guard=lambda c, bg, resume: seen.append((bg, resume)) or ("산 세션이 이미 있다" if resume else ""))
    assert (code, obj) == (409, {"error": "산 세션이 이미 있다"})
    assert seen == [(sd.BG, True)] and env.stops == [] and _flags(p) == FLAGS


def test_cut_while_waking_is_refused(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    env = _Env(tmp_path)
    monkeypatch.setitem(sessionchat._waking, sd.SID, float("inf"))    # 첫 누름이 이어 띄우는 중(전역 자리를 남기지 않는다)
    assert _model(env, conn, iid, "cut", status="busy") == (409, {"error": dispatch.WAKING_BUSY})
    assert env.stops == [] and tracker.session_chats(conn, iid, sd.SID) == []


def test_session_not_gone_after_kill_changes_nothing_more(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, "swap", status="idle", wait_gone=lambda sid, **k: False)
    assert (code, obj) == (409, {"error": sessionacts.MODEL_NOT_GONE, "killed": True}) and _flags(p) == FLAGS


@pytest.mark.parametrize("how,status", [("swap", "idle"), ("cut", "busy")])
def test_flags_write_failure_after_the_kill_says_the_session_is_off(conn, tmp_path, monkeypatch, how, status):
    """끈 뒤 옵션 쓰기가 실패하면 「그대로」라 하지 않는다 — 세션은 꺼졌고(끊긴 일은 아무도 이어 띄우지 않는다) 바꾸기는 안 됐다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    monkeypatch.setattr(claude_run, "set_respawn_opts", lambda *a: False)
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, how, status=status)
    assert code == 502 and obj == {"error": sessionacts.FLAGS_FAIL_KILLED, "killed": True}
    assert sessionacts.FLAGS_FAIL_KILLED == "세션은 꺼졌고 모델은 못 바꿨다 — 다음에 보내는 글이 전 모델로 깨운다."
    assert "그대로" not in obj["error"] and env.stops == [sd.BG] and env.resumes == []
    assert tracker.get(conn, iid)["launch_model"] == "" and _model_logs(conn, iid) == []
    assert tracker.session_chats(conn, iid, sd.SID) == []


def test_flags_write_failure_on_a_stopped_session_keeps_the_model(conn, tmp_path, monkeypatch):
    """끄지 않은(이미 꺼진) 세션의 옵션 쓰기 실패만 「모델은 그대로다」다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    monkeypatch.setattr(claude_run, "set_respawn_opts", lambda *a: False)
    env = _Env(tmp_path, sock=False)
    code, obj = _model(env, conn, iid, "swap", status=None)
    assert code == 502 and obj == {"error": sessionacts.FLAGS_FAIL, "killed": False} and env.stops == []
    assert tracker.get(conn, iid)["launch_model"] == "" and _model_logs(conn, iid) == []


def test_model_refuses_bad_values_and_coordinator_issues(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    env = _Env(tmp_path)
    assert _model(env, conn, iid, "swap", status="idle", model="gpt")[0] == 400
    assert _model(env, conn, iid, "later", status="idle")[0] == 400
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.COORD_TAG, iid))
    conn.commit()
    assert _model(env, conn, iid, "swap", status="idle")[1] == {"error": talkacts.COORD_NO}
    assert env.stops == []


def test_model_while_killing_is_refused(conn, tmp_path, monkeypatch):
    """끄는 중(마지막 kill 행이 asked 이고 pid 가 지금 등록부와 같다)이면 끄기를 또 걸지 않는다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    tracker.add_session_ctl(conn, iid, sd.SID, "kill", "", json.dumps({"pid": 4242, "unread": []}))
    env = _Env(tmp_path)
    assert _model(env, conn, iid, "cut", status="busy") == (409, {"error": sessionacts.KILLING})
    assert env.stops == [] and _flags(p) == FLAGS


def test_cut_whose_send_is_refused_after_the_kill_says_it_changed(conn, tmp_path, monkeypatch):
    """끈 뒤 「이어서 한다」 보내기가 거절돼도(작업 폴더 조회 실패) 옵션과 이슈 값은 이미 바뀌었다 — `changed` 로 알린다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path, sock=False)
    env.agents_all = lambda: (None, "ssh 끊김")
    code, obj = _model(env, conn, iid, "cut", status="busy")
    assert code != 200 and obj["changed"] is True and obj["how"] == "cut" and obj.get("error") and "mid" not in obj
    assert env.stops == [sd.BG] and _flags(p)[2] == "sonnet" and tracker.get(conn, iid)["launch_model"] == "sonnet"


def test_card_answer_not_delivered_says_so(conn, tmp_path, monkeypatch):
    """구동기가 세션에 못 전한 답(이슈 #20632) — 다시 누르라고 말하고 새 글로 돌리지 않는다."""
    iid = sd.issue_with_session(conn)
    _card_row(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    monkeypatch.setattr(permask, "answer_card", lambda *a, **k: (False, "undelivered"))
    env = _Env(tmp_path)
    assert _act(env, conn, iid, "card", {"picks": PICKS}) == (502, {"error": "세션에 전하지 못했다. 다시 누른다"})
    assert env.posts == [] and env.resumes == []


def test_swap_refuses_another_drivers_model_before_killing(conn, tmp_path, monkeypatch):
    """가짜 구동기가 실려 있어도 Claude 세션은 그쪽 모델로 못 바꾼다 — 끄기 전에 거절한다(이슈 #20632)."""
    helpers.fake_driver(monkeypatch, tmp_path)
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    p = _jobs()
    env = _Env(tmp_path)
    assert _model(env, conn, iid, "swap", status="idle", model="fake-big", effort="low") == (400, {"error": talkacts.BAD_MODEL})
    assert env.stops == [] and _flags(p) == FLAGS and tracker.get(conn, iid)["launch_model"] == ""
    code, obj = talkacts.act(conn, iid, "model-undo", {k: [v] for k, v in {"model": "fake-big", "effort": "low", "sid": sd.SID,
                                                                          "fm": "fake-big", "fe": "low"}.items()}, registry=[])
    assert (code, obj["session"]) == (200, "failed") and _flags(p) == FLAGS
    assert tracker.get(conn, iid)["launch_model"] == "fake-big"        # 이슈의 다음 회차 값은 받는다


def test_model_change_answers_502_when_the_owner_is_unknown(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(sessionacts.driver, "fit", lambda name, m, e: ("sonnet", e))     # 다른 구동기의 모델로 읽히게

    def unknown(x):
        raise sessionacts.driver.DriverError("주인을 못 물었다")
    monkeypatch.setattr(sessionacts.driver, "owner", unknown)
    env = _Env(tmp_path)
    code, obj = _model(env, conn, iid, "swap", status="idle", model="opus")
    assert (code, obj) == (502, {"error": "주인을 못 물었다"}) and env.stops == []
