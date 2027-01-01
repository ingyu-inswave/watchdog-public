"""맡기고 기다리는 동안(이슈 #20871) — 세션의 기록에서 맡긴 글이 어디쯤인가를 가르고, 통화가 그것을 보이고 말한다."""
import datetime
import json
import os
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_brief  # noqa: E402
import call_mean  # noqa: E402
import call_room  # noqa: E402
import call_wait  # noqa: E402
import tracker  # noqa: E402
from test_call_room import Call, held  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
NOW = datetime.datetime.now().replace(microsecond=0).timestamp()
A, B = "caaaaaaaa", "cbbbbbbbb"


def iso(at):
    return datetime.datetime.fromtimestamp(NOW + at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def local(at):
    return datetime.datetime.fromtimestamp(NOW + at).strftime("%Y-%m-%dT%H:%M:%S")


class Log:
    """세션 기록 한 벌. 때는 지금에서 몇 초인가다."""

    def __init__(self, path):
        self.path, self.rows, self.n = path, [], 0

    def _add(self, at, **cells):
        self.n += 1
        self.rows.append({"uuid": f"u{self.n}", "timestamp": iso(at), **cells})
        self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows))

    def ask(self, at, mid="", turn=None):
        turn = turn or f"p{self.n}"
        text = f"[관제소 이슈 #1 대화 {mid} · 사용자가 보냄 · 때]\n\n해 줘" if mid else "해 줘"
        self._add(at, type="user", promptId=turn, turnPromptId=turn, message={"role": "user", "content": text})

    def say(self, at, text, stop="end_turn"):
        self._add(at, type="assistant", message={"role": "assistant", "stop_reason": stop, "content": [{"type": "text", "text": text}]})

    def tool(self, at, name="Read", id="t1"):
        self._add(at, type="assistant", message={"role": "assistant", "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": id, "name": name, "input": {}}]})

    def got(self, at, id="t1"):
        self._add(at, type="user", toolUseResult={}, message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": id, "content": "끝"}]})

    def limit(self, at):
        self.say(at, "You've hit your session limit · resets 11pm (Asia/Seoul)", stop="stop_sequence")
        self.rows[-1]["isApiErrorMessage"] = True
        self.end(at)

    def stop(self, at):
        self._add(at, type="user", message={"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]})

    def end(self, at):
        self._add(at, type="system", subtype="turn_duration", durationMs=1)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    (tmp_path / "projects" / "p").mkdir(parents=True)
    conn = tracker.connect(str(tmp_path / "t.db"))
    iid = new_issue(conn, "통화")
    tracker.add_session(conn, iid, "t", claude_sid=SID, bg_id=SID[:8])

    class World:
        log, seen = Log(tmp_path / "projects" / "p" / f"{SID}.jsonl"), None

        def send(self, mid, at, state="sent"):
            conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,fids,created,state,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                         (iid, SID, mid, "socket", "글", "", local(at), state, local(at)))
            conn.commit()

        def look(self, *mids, status="busy", live=True, **reg):
            rows = [{"sid": SID, "bg": SID[:8], "status": status, **reg}] if live else []
            return call_wait.look(conn, iid, list(mids), None if live is None else rows, now=NOW)

        def permit(self, rid=None, answer=""):
            if rid is None:
                return conn.execute("INSERT INTO perm_ask(key_hash,session_id,tool_name,tool_input,state,created_at,expires_at,seen_at) VALUES('k',?,?,?,?,?,?,?)",
                                    (SID, "Bash", "{}", "pending", local(-5), local(600), local(0))).lastrowid
            conn.execute("UPDATE perm_ask SET state=?, answered_at=? WHERE id=?", (answer, local(0), rid))

        def done(self):
            self.seen, text = call_brief.session_done(conn, iid, self.seen)
            return text
    yield World()
    conn.close()


def test_a_job_is_over_only_when_the_turn_that_read_it_ends(world):
    """통화 13 그대로 — 앞일의 턴이 끝났을 때 뒤에 맡긴 말은 아직 읽히지도 않았다."""
    world.log.ask(-60, A)
    world.send(A, -60)
    world.send(B, -20)
    world.log.tool(-30)
    assert world.look(A, B) == ([], [], {"k": "work", "what": "파일을 읽는 중", "still": False})
    assert world.look(B)[2]["k"] == "queue"
    world.log.got(-20)
    world.log.say(-10, "아르고스에서 땄다")
    world.log.end(-9)
    world.log.ask(-8, B)
    fin, _cut, wait = world.look(A, B)
    assert fin == [A] and wait["k"] == "work" and wait["what"] == "생각하는 중"
    world.log.end(-1)
    assert world.look(B) == ([B], [], None) and world.look() == ([], [], None)


def test_a_turn_a_hook_sent_back_keeps_its_first_answer(world):
    """훅이 되돌린 턴에서 세션은 한마디를 더 쓴다. 사람이 물은 것의 답은 그 앞의 글이다."""
    world.log.ask(-60)
    world.log.end(-59)
    assert world.done() is None
    world.log.ask(-50, A)
    world.log.say(-45, "찾아보겠습니다", stop="tool_use")
    world.log.say(-40, "아르고스에서 땄다")
    world.log.ask(-39, turn="p2")
    world.log.rows[-1]["turnPromptId"] = world.log.rows[2]["turnPromptId"]
    world.log.say(-30, "전문은 다음 턴에 읽겠다")
    world.log.end(-29)
    text = world.done()
    assert "아르고스에서 땄다" in text and text.index("아르고스") < text.index("전문은") and "찾아보겠" not in text


def test_two_turns_between_two_looks_are_both_told(world):
    world.log.ask(-60)
    world.log.end(-59)
    world.done()
    for at, text in ((-50, "첫 답"), (-40, "둘째 답")):
        world.log.ask(at)
        world.log.say(at + 1, text)
        world.log.end(at + 2)
    assert world.done() == "첫 답 둘째 답"


def test_a_long_turn_that_scrolled_out_still_counts(world):
    """글을 받은 줄이 읽는 창 밖으로 밀려났다 — 열린 꼬리 턴이면 일하는 중이고, 보낸 뒤에 시작한 턴이 끝났으면 마친 것이다."""
    world.send(A, -60)
    world.log.tool(-30)
    assert world.look(A)[2]["k"] == "work"
    world.log.end(-5)
    assert world.look(A) == ([A], [], None)


@pytest.mark.parametrize("how, k", [
    ({"status": "waiting", "waiting_for": "permission"}, "ask"), ({"live": False}, "ended"), ({"live": None}, "unk"), ({"status": "idle"}, "unk"),
    ({"status": "shell"}, "queue")])
def test_what_is_not_working_is_never_called_working(world, how, k):
    world.log.ask(-90)
    world.log.end(-80)
    world.send(A, -60)
    assert world.look(A, **how)[2]["k"] == k


def test_a_sleeping_session_gets_a_moment_to_wake(world):
    world.log.ask(-90)
    world.log.end(-80)
    world.send(A, -3)
    assert world.look(A, status="idle")[2]["k"] == world.look(A, live=False)[2]["k"] == "wake"
    world.send(B, -60, state="waking")
    assert world.look(B, live=False)[2]["k"] == "wake"
    world.send("ccccccccc", -60, state="failed")
    assert world.look("ccccccccc")[2]["k"] == "fail"


def test_an_old_limit_is_not_the_answer_to_what_i_just_handed(world):
    """한도로 멈춘 세션에 다시 맡긴 바로 뒤에는 기록의 마지막 말이 아직 옛 한도 글이다."""
    world.log.ask(-90)
    world.log.limit(-80)
    world.send(A, -2)
    assert world.look(A, status="idle")[2]["k"] == "wake"
    world.send(B, -60)
    assert world.look(B, status="idle")[2]["k"] == "limit"


def test_a_job_that_hit_the_limit_is_stopped_not_done(world):
    """맡긴 글을 읽은 턴이 한도 글로 끝났다. 마친 것으로 세면 빨강이 안 서고, 한도 안내를 답이라고 들려준다."""
    world.log.ask(-90)
    world.log.end(-89)
    world.done()
    world.log.ask(-3, A)
    world.send(A, -4)
    world.log.limit(-1)
    fin, cut, wait = world.look(A, status="idle")
    assert fin == cut == [] and wait["k"] == "limit" and world.done() is None


def test_a_permission_asked_by_a_sub_agent_is_my_turn(world):
    """하위 작업이 권한을 묻는 동안 등록부는 `busy` 다. 사람이 누르기 전에는 답이 안 온다."""
    world.log.ask(-60, A)
    world.send(A, -60)
    world.log.tool(-50, "Agent")
    assert world.look(A)[2]["k"] == "work"
    rid = world.permit()
    assert world.look(A)[2]["k"] == "ask"
    world.permit(rid, "allow")
    assert world.look(A)[2]["k"] == world.look(A, status="waiting", waiting_for="permission")[2]["k"] == "work"


def test_a_turn_cut_by_hand_is_stopped_not_answered(world):
    """멈춤을 누르면 턴이 끊긴 채 끝난다. 하다 만 말을 답으로 들려주지도, 일을 마쳤다고 하지도 않는다."""
    world.log.ask(-60)
    world.log.end(-59)
    world.done()
    world.log.ask(-50, A)
    world.send(A, -50)
    world.log.say(-40, "먼저 설정 파일을 찾아보겠습니다", stop="tool_use")
    world.log.stop(-30)
    assert world.look(A) == ([], [A], None) and world.done() is None


def test_one_long_tool_stands_still(world):
    world.send(A, -90)
    world.log.ask(-90, A)
    world.log.tool(-70, "Bash")
    assert world.look(A)[2] == {"k": "work", "what": "명령을 돌리는 중", "still": True}


def test_words_follow_the_table():
    w = call_wait.words
    assert w("work", "파일을 읽는 중", 1, 15) == ("아직 확인 중이에요.", "지금은 파일을 읽는 중이에요.")
    assert w("work", "코드를 고치는 중", 2, 40) == ("계속 확인 중이에요.", "지금은 코드를 고치는 중이에요.", "그사이 말씀하셔도 들려요.")
    assert w("work", "명령을 돌리는 중", 3, 190, "명령을 돌리는 중") == ("3분째 확인 중이에요.", "아직 명령을 돌리는 중이에요.")
    assert w("work", "하위 작업 도는 중", 3, 50) == ("계속 확인 중이에요.", "지금은 하위 작업이 도는 중이에요.")
    assert w("queue", "", 1, 15)[0] == "아직 시작하는 중이에요." and w("", "") == () == w("done") == w("halt")
    assert w("queue", "", 1, 15)[1] == "하던 일을 먼저 끝내는 중이에요." and w("queue", "", 2, 40)[1] == "하던 일이 끝나면 시작해요." and w("wake", "", 1, 15)[1] == "준비하는 중이에요."
    assert all(w(k) and not any("분" in x for x in w(k)) for k in (*call_wait.DEAD, "ask", "unk"))


# ── 방 ──
def waits(c):
    return [(i["k"], i["what"], i["jobs"]) for i in c.log if i["t"] == "wait"]


def told(c):
    return [i["text"] for i in c.log if i["t"] == "say" and i["kind"] == "wait" and i["text"]]


def handed(**s):
    c = held(**{"call.hold_say": "often", **s})
    while c.p is not None:
        c.pass_(0.5)
    assert c.r.n_hand == 1
    return c


def test_the_screen_is_told_from_the_hand_over_to_the_answer():
    c = handed()
    c.pass_(3)
    assert waits(c)[-1] == ("work", "파일을 읽는 중", 1) and c.log[-1]["t"] != "count"
    n = len(waits(c))
    c.pass_(5)
    assert len(waits(c)) == n                                   # 그대로면 또 안 보낸다
    c.f.wait = {"k": "work", "what": "명령을 돌리는 중", "still": False}
    c.pass_(3)
    assert waits(c)[-1] == ("work", "명령을 돌리는 중", 1)
    c.f.polls = [{"done": "초록", "over": ["m1"], "wait": None}]
    c.pass_(2)
    assert waits(c)[-1][0] == "done"
    c.pass_(3)
    c.talk("통과했어요.")
    assert waits(c)[-1][0] == ""


def test_the_time_a_late_screen_gets_is_the_time_now():
    c = handed()
    c.pass_(20)
    item = c.out("wait")[-1]
    seqs = [i["n"] for i in c.r._bufs[c.r.cid].items]
    assert seqs == sorted(set(seqs))                            # 화면은 이 번호로 어디까지 받았나를 안다. 칸의 이름이 덮으면 뒤의 줄을 버린다
    assert len(c.out("wait")) == 1 and 18000 < c.r._fresh(item)["gone_ms"] < 26000 and "_since" not in c.r._fresh(item)


def test_it_speaks_at_fifteen_and_forty_and_then_each_minute():
    c, at = handed(), []
    t0 = c.r._since()
    for _ in range(440):
        n = len(told(c))
        c.pass_(0.5)
        if len(told(c)) > n:
            at.append(round(c.f.t - t0))
    assert [round(x, -1) for x in at] == [20, 40, 100, 160, 220] or at[0] in range(14, 18) and at[1] in range(39, 43), at
    assert all(b - a >= 20 for a, b in zip(at, at[1:])) and len(at) == 5
    assert told(c)[:2] == ["아직 확인 중이에요.", "지금은 파일을 읽는 중이에요."] and "분째 확인 중이에요." in " ".join(told(c))
    assert not any("확인 중" in r["text"] for r in c.f.rows.values()) and not any("확인 중" in ln.text for ln in c.r.talk)      # 지나가는 말이라 안 남긴다


def test_answering_my_question_counts_as_telling_me():
    c = handed()
    c.pass_(9)
    c.hear("언제쯤 답변 줄 거야?")
    assert "확인 중(파일을 읽는 중)" in c.f.noted and "언제 끝날지는 모른다" in c.f.noted
    c.talk("시간은 아직 몰라요.")
    c.pass_(15)
    assert told(c) == []
    c.pass_(20)
    assert told(c)[0] == "계속 확인 중이에요."


def test_it_never_speaks_over_a_person_or_while_the_screen_is_hidden():
    c = handed()
    c.ev("voice", on=True)
    c.pass_(30)
    assert told(c) == []
    c.ev("voice", on=False)
    c.pass_(4)
    assert told(c)
    c = handed()
    c.act("mute", paused=True)
    c.alive = False
    c.pass_(25)
    assert told(c) == []


def test_speaking_over_the_waiting_line_stops_it_and_it_does_not_come_back():
    c = handed()
    while not told(c):
        c.pass_(0.5)
    line = next(i["line"] for i in c.log if i["t"] == "say" and i["kind"] == "wait")
    c.ev("voice", on=True)
    c.ev("part", text="잠깐만 이것도")
    assert [i["line"] for i in c.out("hush")] == [line] and not [k for k, _t in c.r.news if k == "wait"]


@pytest.mark.parametrize("k, word", [("ended", "멈췄어요"), ("limit", "계정 한도"), ("fail", "시작을 못 했어요"), ("ask", "답하실 차례")])
def test_a_dead_end_is_said_once_and_the_tone_word_is_gone(k, word):
    c = handed(**{"call.hold_say": "off"})
    c.f.wait = {"k": k, "what": "", "still": False}
    c.pass_(60)
    assert waits(c)[-1][0] == k and sum(word in x for x in told(c)) == 1


def test_a_dead_job_does_not_hold_the_call_and_leaves_with_the_next_one():
    c = handed()
    c.f.wait = {"k": "ended", "what": "", "still": False}
    c.pass_(20)
    c.f.reply = {"state": "sent", "mid": "m2", "why": ""}
    c.hear("그럼 로그를 봐 줘")
    c.talk("네, 할게요.", hand=True)
    while c.p is not None:
        c.pass_(0.5)
    c.f.wait = {"k": "work", "what": "", "still": False}
    c.pass_(5)
    assert c.r.n_hand == 1 and c.f.open == ["m2"] and waits(c)[-1][2] == 1
    c.f.wait = {"k": "ended", "what": "", "still": False}
    c.pass_(400, 1)
    assert c.why() == ["idle"]


def test_unreadable_state_becomes_unknown_after_ten_seconds_and_recovers():
    c = handed(**{"call.hold_say": "off"})
    c.pass_(3)
    c.f.wait = {"k": "unk", "what": "", "still": False}
    c.pass_(8)
    assert waits(c)[-1][0] == "work" and not told(c)
    c.pass_(8)
    assert waits(c)[-1][0] == "unk" and told(c) == ["지금은 일이 어디까지 됐는지 안 보여요.", "다시 알아보는 중이에요."]
    c.f.wait = {"k": "work", "what": "", "still": False}
    c.pass_(3)
    assert waits(c)[-1][0] == "work"
    c.lanes.held.add("watch")                                   # 살피는 갈래가 멎어도 모르는 것이다
    c.pass_(14)
    assert waits(c)[-1][0] == "unk"


def test_a_job_not_yet_read_stays_when_an_earlier_turn_ends():
    c = handed()
    c.f.polls = [{"done": "앞일의 답", "over": []}]
    c.pass_(2)
    assert c.r.n_hand == 1 and not any(t.done for t in c.r.turns)


def test_an_answer_not_yet_spoken_is_not_covered_by_a_later_one():
    c = handed()
    c.ev("voice", on=True)
    c.f.polls = [{"done": "아르고스에서 땄다", "over": ["m1"], "wait": None}, {"done": "다음 턴에 읽겠다", "over": []}]
    c.pass_(6)
    c.ev("voice", on=False)
    c.pass_(3)
    q = c.f.asks[-1][0]
    assert "아르고스에서 땄다\n다음 턴에 읽겠다" in q and "시험 한 번 더 돌려 줘" in q
    c.hear("잠깐")                                               # 소리 내기 전에 끊겼다 — 답은 안 사라진다
    c.talk("네.")
    c.pass_(8)
    assert c.f.asks[-1][0] == q


def test_a_turn_that_left_no_answer_is_said_so():
    c = handed()
    c.f.polls = [{"over": ["m1"], "wait": None}]
    c.pass_(12)
    assert c.said()[-2:] == list(call_room.NO_ANSWER)


def test_stopping_the_job_myself_clears_it_quietly():
    c = handed()
    c.f.polls = [{"halted": ["m1"]}]
    c.pass_(2)
    assert waits(c)[-1][0] == "halt"
    c.pass_(6)
    assert waits(c)[-1][0] == "" and told(c) == []


def test_an_answer_asked_before_the_hand_over_says_nothing_about_it():
    """맡기기 전에 시작한 살피기가 늦게 끝나면 앞일의 「멈췄다」를 들고 온다. 방금 맡긴 일의 얘기로 읽지 않는다."""
    c = handed()
    c.pass_(2)
    k = waits(c)[-1][0]
    c.r._on_poll({"mids": [], "wait": {"k": "limit", "what": "", "still": False}})
    c.r._look(c.f.clock())
    assert waits(c)[-1][0] == k != "limit"


def test_a_card_says_that_the_work_waits_for_a_tap():
    c = handed()
    c.f.wait = {"k": "ask", "what": "", "still": False}
    c.f.polls = [{"cards": ["시안 고르기"]}]
    c.pass_(20)
    assert c.said()[-3:] == ["화면에 결정 카드를 올렸어요.", "시안 고르기", call_wait.TAP] and told(c) == []


# ── 말로 끊기 ──
def bye(c, *said, **kw):
    for s in said:
        c.f.asks[-1][1](0, 0, s)
    c.f.asks[-1][2](0, kw.get("hand", False), "", call_mean.Mean([{"t": t, "k": ""} for t in kw.get("mean", ())], False, True))
    c.r.pump()


def test_asked_to_hang_up_it_says_goodbye_and_ends():
    c = Call()
    c.hear("마음에 든다 이제 통화 종료")
    bye(c, "네, 끊을게요.")
    c.pass_(1)
    assert not c.r.ended
    c.pass_(6)
    assert c.why() == ["bye"]


def test_talking_again_keeps_the_call():
    c = Call()
    c.hear("통화 종료")
    bye(c, "네, 끊을게요.")
    c.pass_(1.5)
    c.hear("아 잠깐만 하나 더")
    c.talk("네, 말씀하세요.")
    c.pass_(20)
    assert not c.r.ended


def test_speaking_during_the_goodbye_keeps_the_call_when_a_tap_stops_answers():
    """「눌러야 멎는다」에서는 인사가 끝까지 나온 뒤에 새 말에 답한다. 그 답 뒤에 끊지 않는다."""
    c = Call(**{"call.barge": "tap"})
    c.f.secs = 3.0
    c.hear("통화 종료")
    bye(c, "네, 끊을게요.")
    c.pass_(1)
    c.hear("아 잠깐만 하나 더")
    assert c.r.ans is not None and c.r.waiting          # 인사가 들리는 중이라 새 말이 그 뒤에 선다
    c.pass_(5)
    assert c.r.waiting is None and c.f.asks[-1][0] == "아 잠깐만 하나 더"
    c.talk("네, 말씀하세요.")
    c.pass_(20)
    assert not c.r.ended


@pytest.mark.parametrize("late", [True, False])
def test_a_request_whose_meaning_is_missing_holds_the_goodbye(late):
    """부탁과 함께 끊자고 했는데 담당이 뜻 줄을 빠뜨렸다. 뜻을 다시 묻는 동안 안 끊고, 끝내 못 적으면 통화를 잇는다."""
    c = Call()
    c.hear("시험 돌려 놓고 끊어")
    bye(c, "네, 할게요.", hand=True)
    c.pass_(2.5)
    assert not c.r.ended
    if late:
        c.pass_(20)
        assert not c.r.ended and not c.f.gives
    else:
        c.talk(mean=["시험을 돌린다"])
        c.pass_(20)
        assert c.why() == ["bye"] and [g[0] for g in c.f.gives] == ["시험을 돌린다"]


def test_an_older_request_left_waiting_does_not_block_hanging_up():
    c = Call()
    c.hear("시험 돌려 줘")
    c.talk("네, 할게요.", hand=True, mean=[])
    c.pass_(12)
    assert c.p.s == "held"
    c.hear("됐어 통화 종료")
    bye(c, "네, 끊을게요.")
    c.pass_(8)
    assert c.why() == ["bye"]


def test_a_request_with_the_goodbye_still_goes_out():
    c = Call()
    c.hear("시험 돌려 놓고 끊어")
    bye(c, "네, 할게요.", hand=True, mean=["시험을 돌린다"])
    c.pass_(20)
    assert c.why() == ["bye"] and [g[0] for g in c.f.gives] == ["시험을 돌린다"]


def test_a_silent_hang_up_line_still_gets_words():
    c = Call()
    c.hear("통화 종료")
    bye(c)
    assert c.said()[-1] == call_room.GOODBYE and c.now()["s"] == "answer"


def test_the_hang_up_line_is_read_only_at_the_end_of_a_line():
    assert call_mean.parse("네, 끊을게요.\n[끊음]").bye and call_mean.parse("[뜻] 시험을 돌린다 [끊음]").bye
    assert call_mean.parse("[뜻] 시험을 돌린다 [끊음]").rows == [{"t": "시험을 돌린다", "k": ""}]
    assert not call_mean.parse("[끊음] 표시를 적는다").bye and not call_mean.parse("끊을게요").bye
