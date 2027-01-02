"""아이디어 통화의 방(이슈 #20896 작업 6) — `test_call_room` 의 가짜 시계, 엔진, 통화 담당으로 재되, 상태 한 장은 적는 순간에 짓는다."""
import json
import os
import queue
import random
import sys
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_idea  # noqa: E402
import call_idearoom  # noqa: E402
import calllog  # noqa: E402
import test_call_room as base  # noqa: E402

LONG_SAID = "하루에 결정 카드를 다섯 개만 보여 주고 나머지는 저녁에 한꺼번에 보면 좋겠어. 아침에는 머리가 안 돌아가거든."
SAID = "하루에 다섯 개만 보면 좋겠어"
ASKED = "이거 어떻게 생각해"


class Call(base.Call):
    """`base.Call` 의 손을 그대로 쓰고 방만 바꾼다. `f.asks` 의 물음은 `[사람의 말]` 을 뗀 글이다."""

    def __init__(self, ready=True, run=False, again=False, keep=None, trace=None, least=50, app=False, **settings):
        self.f, self.lanes, self.ends, self.alive = base.Fake(), base.Lanes(), [], True
        self.u, self.log, self.kept = 0, [], []
        self.keep = keep or (lambda why: self.kept.append(why) or "rid1")
        self.r = call_idearoom.IdeaRoom("", "폰", engine=base.Engine(self.f), brain=base.Brain(self.f), store=base.Store(self.f), keep=lambda why: self.keep(why), least=least,
                                        clock=self.f.clock, settings={"call.idle": "5", "idea.wait": "2.5", "idea.long": "wait", "idea.end": "tidy", "call.name": "아르고", **settings},
                                        on_end=self.ends.append, lanes=self.lanes, trace=trace, run=run, again=base.Again(self.f, "again-close") if again else None, **({"app": True} if app else {}))
        self.r._step = self.strict if not run else self.r._step
        emit = self.r._emit
        self.r._emit = lambda t, **cells: (self.log.append({"t": t, **cells}), emit(t, **cells))
        if run:
            return
        self.r._post("link", self.r.cid, 1)
        self.r.pump()
        if ready:
            self.ev("ready")
            self.answer("네, 듣고 있어요.")
            self.pass_(4.5)                       # 두 문장의 소리 2초와 다 들었다고 치는 2초
            assert self.r.s == "listen"
            self.f.did.clear()

    def strict(self, ev):
        """방의 `_step` 은 예외를 적고 넘어간다. 시험에서는 진다."""
        r = self.r
        if ev is not None:
            getattr(r, "_on_" + ev[0])(*ev[1:])
        r._settle()
        r._tick(self.f.t)

    def answer(self, text, n=-1, err=""):
        """통화 담당의 답 전부가 온다."""
        self.f.asks[n][2](0, text, err, None)
        self.r.pump()

    def q(self, n=-1):
        return self.f.asks[n][0].removeprefix("[사람의 말]\n")

    def sheet(self, n=-1, fresh=False):
        """그 물음이 프로세스에 적힌다 → 상태 한 장."""
        return self.f.asks[n][3](fresh)

    def states(self):
        return [i["s"] for i in self.log if i["t"] == "state"]

    def says(self, since=0):
        return [(i["kind"], i["text"]) for i in self.log[since:] if i["t"] == "say" and i["text"]]

    def mine(self):
        return [r for r in self.f.rows.values() if r["who"] == "me"]


# ── 1. 묻는 때 ──
def test_only_a_question_is_asked_before_the_words_end():
    c = Call()
    n = len(c.f.asks)
    c.ev("part", text=SAID)
    c.ev("early", text=SAID)
    assert len(c.f.asks) == n
    c.ev("end", text=SAID)
    assert c.q() == SAID and len(c.f.asks) == n + 1
    c.answer("[듣기]")
    c.ev("part", text=ASKED)
    c.ev("early", text=ASKED)
    assert c.q() == ASKED
    c.answer("다섯 개가 나아요.")
    c.ev("end", text=ASKED)
    assert len(c.f.asks) == n + 2 and c.says()[-1] == ("answer", "다섯 개가 나아요.")


def test_the_pause_is_always_nine_tenths():
    c = Call(**{"call.pause": "1.6"}, ready=False)
    assert c.did("open")[0]["pause"] == 0.9


# ── 2. 소리 내는 때 ──
@pytest.mark.parametrize("gap", [1.5, 2.4])
def test_going_on_within_the_wait_never_makes_a_sound(gap):
    c = Call()
    at = len(c.log)
    c.hear("근데 그 카드 중에서")                            # 말은 1.5초 앞에 끝났다(이어질 꼴이 아니라 0.9초)
    c.answer("어떤 카드요? 급한 것부터예요.")
    c.pass_(gap - 0.9, step=0.1)
    c.hear("급한 것만 보면 좋겠어")
    assert c.says(at) == [] and c.q() == "근데 그 카드 중에서 급한 것만 보면 좋겠어"
    assert c.did("say") == ["어떤 카드요?"]                    # 버릴지 모르는 대답은 첫 문장의 소리만 미리 만든다


def test_going_on_after_a_silent_turn_makes_no_sound_either():
    c = Call()
    at = len(c.log)
    c.hear("그 스무 개 중에서 내가 봐야 되는 거는")
    c.answer("[듣기]")
    c.pass_(4)
    c.hear("서너 개뿐이야")
    assert c.says(at) == [] and c.q() == "서너 개뿐이야"


def test_it_speaks_right_after_the_wait():
    c = Call()
    c.hear(SAID)
    c.answer("다섯 개면 순서가 중요해요.")
    at = len(c.log)
    c.pass_(1.5, step=0.1)
    assert c.says(at) == [] and c.r.s == "think"
    c.pass_(0.2, step=0.1)
    assert c.says(at) == [("answer", "다섯 개면 순서가 중요해요.")] and c.r.s == "speak"


def test_lateness_of_the_engine_counts_as_waiting():
    c = Call()
    c.ev("part", text=SAID)
    c.ev("end", text=SAID, u=1, late=2.0)
    c.answer("다섯 개면 돼요.")
    assert c.says()[-1] == ("answer", "다섯 개면 돼요.")


def test_a_question_is_answered_as_soon_as_ready():
    c = Call()
    c.hear(ASKED)
    assert c.r.s == "think"
    c.answer("저는 다섯 개요. 스무 개면 지쳐요.")
    assert c.says()[-2:] == [("answer", "저는 다섯 개요."), ("answer", "스무 개면 지쳐요.")]


def test_noise_delays_a_held_answer_but_does_not_lose_it():
    c = Call()
    c.hear(SAID)
    c.answer("다섯 개면 돼요.")
    at = len(c.log)
    c.pass_(1, step=0.1)
    c.ev("voice", on=True)
    c.pass_(1, step=0.1)
    c.ev("voice", on=False)
    c.pass_(1.5, step=0.1)
    assert c.says(at) == []
    c.pass_(0.2, step=0.1)
    assert c.says(at) == [("answer", "다섯 개면 돼요.")] and len(c.f.asks) == 2


@pytest.mark.parametrize("flicker", [True, False])
def test_endless_noise_cannot_hold_an_answer_forever(flicker):
    c = Call()
    c.hear(SAID)
    c.answer("다섯 개면 돼요.")
    at = len(c.log)
    for i in range(16):
        c.ev("voice", on=not flicker or i % 2 == 0)
        c.pass_(0.5)
        if i == 12:
            assert c.says(at) == []
    assert c.says(at) == [("answer", "다섯 개면 돼요.")]


def test_tap_mode_keeps_what_was_said_over_an_answer():
    c = Call(**{"call.barge": "tap"})
    c.f.secs = 5.0
    c.hear(ASKED)
    c.answer("다섯 개요.")
    c.hear("아니 세 개")
    assert c.r.s == "speak" and len(c.f.asks) == 2
    c.pass_(8)
    assert c.q() == "아니 세 개"


# ── 3. 말하지 않기 ──
def test_silence_makes_no_sound_no_line_and_ends_the_turn():
    c = Call()
    at, rows = len(c.log), len(c.f.rows)
    c.hear("음 그러니까 이게")
    c.answer(" [듣기].")
    assert c.says(at) == [] and c.did("say") == [] and len(c.f.rows) == rows + 1
    assert c.mine()[-1]["way"] == "quiet" and c.mine()[-1]["hand"] == "" and c.r.s == "quiet"
    c.hear("카드가 너무 많아")
    assert c.q() == "카드가 너무 많아"                           # 새 차례다
    c.answer("[듣기] 더 말해 보세요.")
    assert c.says(at) == [] and calllog.QUIET == "quiet"


def test_marks_glued_to_an_answer_are_not_read_out():
    c = Call()
    c.hear(ASKED)
    c.answer("네, 부르면 말할게요.\n[듣기]")
    assert c.says()[-2:] == [("answer", "네,"), ("answer", "부르면 말할게요.")] and "듣기" not in "".join(c.did("say"))


def test_an_answered_turn_is_closed_too():
    c = Call()
    c.hear(ASKED)
    c.answer("다섯 개요.")
    assert c.mine()[-1]["way"] == "answer"


# ── 답을 못 만들었을 때 ──
def test_a_failed_answer_apologizes_once_while_thinking_and_always_when_asked():
    c = Call()
    at = len(c.log)
    for _ in range(2):
        c.hear(SAID)
        c.answer("", err="model")
        c.pass_(6)
    assert c.says(at) == [("note", call_idearoom.SORRY)] and c.r.s == "quiet"
    c.hear(ASKED)
    c.answer("반쯤 지은", err="timeout")
    assert c.says(at)[-1] == ("note", call_idearoom.SORRY) and len(c.says(at)) == 2
    assert call_idearoom.SORRY not in json.dumps(list(c.f.rows.values()), ensure_ascii=False)       # 남긴 아이디어에 안 든다


def test_an_answer_that_never_comes_ends():
    c = Call()
    c.hear(ASKED)
    c.pass_(11)
    assert c.says()[-1] == ("note", call_idearoom.SORRY)
    c.answer("늦은 답이에요.")
    assert c.says()[-1] == ("note", call_idearoom.SORRY)


# ── 4. 상태 `quiet` ──
def test_quiet_comes_four_seconds_after_the_greeting_and_leaves_with_words():
    c = Call(ready=False)
    c.ev("ready")
    c.answer("네, 듣고 있어요.")
    c.pass_(4.1, step=0.1)                                    # 여기서 첫마디를 다 들은 것이 된다
    c.pass_(3.8, step=0.1)
    assert c.r.s == "listen"
    c.pass_(0.3, step=0.1)
    assert c.states() == ["listen", "speak", "listen", "quiet"]
    c.ev("voice", on=True)
    assert c.r.s == "quiet"
    c.ev("part", text="그")
    assert c.r.s == "listen"


def test_a_sound_just_begun_is_given_time_to_become_words():
    c = Call()
    c.hear("근데 그게")
    c.ev("voice", on=True)
    c.answer("[듣기]")
    assert c.r.s == "listen"
    c.pass_(1.6)
    assert c.r.s == "quiet"


def test_choosing_whether_to_speak_still_looks_like_listening():
    c = Call()
    c.hear(SAID)
    assert c.r.s == "listen"
    c.answer("다섯 개요.")
    assert c.r.s == "think"


# ── 5. 의견 묻기 ──
def test_ask_while_quiet_asks_about_everything_so_far():
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    assert c.act("ask", seq=0)["ok"] and c.q() == call_idea.ASK and c.r.s == "think"
    assert f"사람: {SAID}" in c.sheet()
    c.answer("다섯 개가 나아요.")
    assert c.says()[-1] == ("answer", "다섯 개가 나아요.")


def test_ask_while_talking_waits_for_the_parts_then_cuts():
    c = Call()
    c.ev("voice", on=True)
    c.ev("part", text="그래서 카드를")
    c.r._post("up", c.r.cid, 1, b"a")
    c.act("ask", seq=2)
    assert c.did("cut") == [] and c.r.s == "think"
    c.r._post("up", c.r.cid, 2, b"b")
    c.r.pump()
    assert len(c.did("cut")) == 1 and c.did("audio") == [b"a", b"b"]
    n = len(c.f.asks)
    c.ev("voice", on=False)
    c.ev("end", text="그래서 카드를 줄이면", u=1)
    assert len(c.f.asks) == n + 1 and c.q() == call_idea.ASK and "사람: 그래서 카드를 줄이면" in c.sheet()
    c.answer("세 장이면 돼요.")
    assert c.says()[-1] == ("answer", "세 장이면 돼요.")


@pytest.mark.parametrize("how", ["none", "never"])
def test_ask_whose_words_are_lost_asks_with_what_there_is(how):
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    c.ev("voice", on=True)
    c.act("ask", seq=0)
    if how == "none":
        c.ev("none", quiet=False)
    else:
        c.pass_(5)
    assert c.q() == call_idea.ASK and "못 들었" not in str(c.says())


def test_ask_does_not_take_silence_for_an_answer():
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    at, n = len(c.log), len(c.f.asks)
    c.act("ask")
    c.answer("[듣기]")
    assert len(c.f.asks) == n + 2 and c.q() == call_idea.ASK and c.says(at) == []
    c.answer("[듣기]")
    assert c.says(at) == [("note", call_idearoom.MORE)] and len(c.f.asks) == n + 2


def test_ask_hurries_an_answer_being_held_and_leaves_a_spoken_one_alone():
    c = Call()
    c.hear(SAID)
    n = len(c.f.asks)
    c.act("ask")
    assert c.r.s == "think" and len(c.f.asks) == n
    c.answer("다섯 개요. 더는 지쳐요.")
    assert c.says()[-1] == ("answer", "더는 지쳐요.")
    c.act("ask")
    assert len(c.f.asks) == n
    c.pass_(6)
    c.hear(SAID)
    c.answer("세 개요.")
    c.act("ask")
    assert c.says()[-1] == ("answer", "세 개요.")


def test_ask_before_anything_was_said_does_nothing():
    c = Call()
    n = len(c.f.asks)
    assert c.act("ask")["ok"] and len(c.f.asks) == n and c.r.s in ("listen", "quiet")


# ── 6. 「음,」 ──
@pytest.mark.parametrize("text, hums", [(SAID, 0), (ASKED, 1)])
def test_hum_only_when_an_answer_was_asked_for(text, hums):
    c = Call()
    c.f.on({"t": "hum"}, base.ogg(0.3))
    c.hear(text)
    c.pass_(5)
    assert len([i for i in c.log if i["t"] == "hum"]) == hums == len([i for i in c.log if i["t"] == "tone" and i["k"] == "slow"])
    c2 = Call()
    c2.f.on({"t": "hum"}, base.ogg(0.3))
    c2.hear(SAID)
    c2.answer("[듣기]")
    c2.act("ask")
    c2.pass_(2)
    assert len([i for i in c2.log if i["t"] == "hum"]) == 1


# ── 7. 오래 조용할 때 ──
def test_nudge_speaks_once_for_each_silence():
    c = Call(**{"idea.long": "nudge"})
    c.hear(SAID)
    c.answer("[듣기]")
    n = len(c.f.asks)
    c.pass_(19)
    assert len(c.f.asks) == n
    c.pass_(1.5)
    assert c.q() == call_idea.NUDGE and c.r.s == "quiet"
    c.answer("나머지는 언제 봐요?")
    c.pass_(60)
    assert c.says()[-1] == ("answer", "나머지는 언제 봐요?") and len(c.f.asks) == n + 1
    c.hear("저녁에")
    c.answer("[듣기]")
    c.pass_(21)
    assert len(c.f.asks) == n + 3


def test_waiting_call_never_speaks_first_and_warns_before_it_ends():
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    n, at = len(c.f.asks), len(c.log)
    c.pass_(271)
    assert len(c.f.asks) == n and c.says(at) == [("note", "말이 없어서 곧 통화를 끝낼게요.")]
    (idle,) = c.out("idle")
    assert 28000 <= c.r._fresh(idle)["left_ms"] <= 30000
    c.ev("part", text="아")
    assert [i.get("left_ms") for i in c.out("idle")] == [0] and c.r.ended == ""
    c.ev("end", text="아 맞다")
    c.answer("[듣기]")
    c.pass_(302)
    assert c.r.ended == "idle" and c.out("end")[0]["why"] == "idle" and c.kept == ["idle"]


# ── 8·9·10. 상태 한 장 ──
def test_the_question_itself_is_not_in_the_sheet_and_comes_with_the_next_one():
    c = Call()
    c.hear(SAID)
    assert SAID not in c.sheet(fresh=True)
    c.answer("다섯 개요.")
    c.pass_(6)
    c.hear("그럼 저녁에는")
    got = c.sheet()
    assert got.startswith("[새로 오간 말]") and f"사람: {SAID}\n너: 다섯 개요." in got and "저녁" not in got


def test_lines_of_a_dropped_question_ride_with_the_next_one():
    c = Call()
    c.hear("처음 말이에요")
    c.sheet(fresh=True)
    c.answer("[듣기]")
    c.hear("둘째 말이에요")                                     # 이 물음은 안 적힌 채 버려진다
    c.hear("셋째 말이에요")
    assert c.q() == "둘째 말이에요 셋째 말이에요"
    assert "사람: 처음 말이에요" in c.sheet()
    c.answer("[듣기]")
    c.hear("넷째 말이에요")
    got = c.sheet()
    assert "사람: 둘째 말이에요\n사람: 셋째 말이에요" in got and "처음" not in got


def test_a_cut_answer_says_how_far_it_was_heard():
    c = Call()
    c.f.secs = 4.0
    c.hear(ASKED)
    c.sheet(fresh=True)
    c.answer("하나둘셋넷다섯여섯일곱")
    c.pass_(2)
    c.hear("아니 그게 아니라 다른 얘기야")
    assert "너(「하나둘셋넷다" in c.sheet()


def test_an_unheard_answer_is_dropped_at_the_brain():
    c = Call()
    c.hear(SAID)
    c.answer("다섯 개요.")
    c.hear("아니 세 개")
    assert c.did("drop") == [len(c.f.asks) - 1]                # `Brain.drop` 이 다 지은 답이면 안 들렸다고 적는다


def test_the_whole_call_stays_in_hand():
    c = Call()
    for i in range(70):
        c.hear(f"{i}번째로 말한다")
        c.answer("[듣기]")
    c.hear("끝으로 말한다")
    assert "사람: 0번째로 말한다" in c.sheet(fresh=True) and "69번째" in c.sheet(fresh=True)


# ── 11. 안 도는 것 ──
def test_nothing_of_an_issue_call_runs():
    c = Call()

    def boom(*_a, **_k):
        raise AssertionError("맡겼다")
    c.r.hand = boom
    c.r.watch = type("W", (), {"poll": boom, "sheet": boom, "shut": boom})()
    c.hear("이거 이슈로 만들어 줘")
    c.answer("네, 만들게요.\n[넘김]\n[끊음]")
    c.pass_(8)
    c.hear("취소해")
    assert c.q() == "취소해" and c.mine()[-1]["hand"] == ""
    c.answer("[듣기]")
    c.pass_(8)
    assert c.r.ended == "" and not {i["t"] for i in c.log} & {"turn", "wait", "count", "look"}
    assert {r["hand"] for r in c.f.rows.values()} == {""}
    for name in ("drop", "give", "edit", "shut", "write", "send"):
        assert c.act(name, line=1, text="가")["ok"] is False


# ── 12. 다시 듣기 ──
def test_every_finished_turn_is_heard_again():
    c = Call(again=True)
    c.hear("첫 말")
    c.answer("[듣기]")
    c.hear("둘째 말")
    c.answer("둘째의 답이에요.")
    c.hear("셋째 말")                                          # 앞 답이 안 나갔으니 한 차례다
    c.answer("[듣기]")
    assert c.did("fetch") == [(1,), (2, 3)] == c.did("forget")
    c.exact("첫 말입니다", n=0)
    c.exact(None, n=1)
    a, b, d = c.mine()
    assert (a["way"], a["exact"]) == ("quiet", "첫 말입니다") and "way" not in b and d["way"] == "quiet" and "exact" not in d and c.r.exacts == 1


def test_a_long_chain_is_handed_over_before_the_engine_forgets():
    """엔진은 말 여덟의 소리만 쥔다. 가운데의 토막에도 `way` 가 있어야 뒤의 글이 안 덮는다."""
    c = Call(again=True)
    for i in range(8):
        c.hear(f"{i}번 말")
        c.answer("쥔 답이에요.")
    assert c.did("fetch") == [(1, 2, 3, 4, 5, 6)] and c.q().startswith("0번 말 1번 말")
    c.answer("[듣기]")
    c.hear("끝 말")
    c.answer("[듣기]")
    assert c.did("fetch") == [(1, 2, 3, 4, 5, 6), (7, 8, 9)] and [bool(r.get("way")) for r in c.mine()] == [False] * 5 + [True, False, False, True]


def test_lines_without_sound_keep_their_fast_text():
    c = Call(again=True)
    c.ev("part", text="끝을 잃은 말")
    c.ev("gone")
    c.ev("ready")
    c.hear("이어 한 말")
    c.answer("[듣기]")
    assert c.did("fetch") == [] and c.mine()[-1]["way"] == "quiet"


def test_the_room_waits_for_the_ears_after_the_end():
    c = Call(again=True)
    c.hear(LONG_SAID)
    c.answer("다섯 개면 돼요.")
    c.act("end")
    c.pass_(11)
    assert c.r.ended == "user" and c.r.hearing and not c.r.done.is_set() and c.why() == ["user"] and len(c.ends) == 1
    c.pass_(60)
    assert c.r.hearing and not c.r.over
    c.exact("다시 들은 글")
    assert c.mine()[-1]["exact"] == "다시 들은 글" and c.r.done.is_set() and not c.r.hearing and c.r.over and c.lanes.shut


def test_ears_that_never_answer_are_waited_two_minutes():
    c = Call(again=True)
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.act("end", why="hidden")
    c.pass_(119)
    assert c.r.hearing
    c.pass_(3)
    assert c.r.done.is_set() and c.r.over
    c.exact("너무 늦은 글")
    assert "exact" not in c.mine()[-1]


# ── 13. 끝내기 ──
def test_end_parks_ten_seconds_then_ends():
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    at = len(c.log)
    assert c.act("end")["ok"]
    assert c.says(at) == [("bye", "통화를 끝냈어요. 정리할게요.")]
    (park,) = c.out("park")
    assert park["how"] == "tidy" and c.r._fresh(park)["left_ms"] == 10000 and c.r.now()["left"] == 10
    assert "통화를 끝냈어요" not in str(list(c.f.rows.values())) and not any(i["t"] == "state" for i in c.log[at:])
    c.act("end")                                            # 두 번 눌러도 10초는 그대로다
    c.pass_(9.5)
    assert c.r.ended == "" and c.r.now()["left"] == 1
    c.pass_(0.5)
    (end,) = c.out("end")
    assert (end["why"], end["idea"]) == ("user", "rid1") and c.kept == ["user"] and "left" not in c.r.now()


@pytest.mark.parametrize("said, wish, how", [(SAID, "tidy", "short"), (SAID, "keep", "short"), (LONG_SAID, "keep", "keep")])
def test_park_says_what_happens_next(said, wish, how):
    c = Call(**{"idea.end": wish})
    c.hear(said)
    c.answer("[듣기]")
    c.act("end")
    assert c.out("park")[0]["how"] == how and "".join(t for k, t in c.says() if k == "bye").replace(" ", "") == call_idearoom.BYES[how].replace(" ", "")


def test_end_without_words_is_immediate():
    c = Call()
    c.act("end")
    assert c.why() == ["user"] and not c.out("park") and c.says()[-1][0] != "bye"


@pytest.mark.parametrize("why", ["hidden", "net"])
def test_the_screen_ends_at_once(why):
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    assert c.act("end", why=why)["ok"]
    assert c.why() == [why] and not c.out("park") and c.out("end")[0]["idea"] == "rid1" and c.out("end")[0]["text"]
    assert c.act("end", why="net")["ok"] and c.r.act(c.r.cid, "end", {"why": "net"})["ok"]        # 이미 끝난 통화도 그대로 둔다
    assert json.loads(list(c.r.down(c.r.cid, 0))[-1])["idea"] == "rid1"


def test_back_goes_on_where_it_was():
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.pass_(100)
    c.act("end")
    c.pass_(9)
    at = len(c.log)
    assert c.act("back")["ok"]
    assert [i["t"] for i in c.log[at:] if i["t"] in ("unpark", "state")] == ["unpark", "state"] and c.log[-1]["s"] == "listen"
    c.pass_(165)
    assert c.r.ended == "" and not c.out("idle")                 # 쉬던 9초는 조용한 시간이 아니다
    c.hear("이어서 말한다")
    assert c.q() == "이어서 말한다" and c.r.now().get("left") is None


def test_back_silences_the_bye():
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.f.secs = 5
    c.act("end")
    c.act("back")
    assert c.out("hush") and c.r.ans is None


def test_what_was_being_answered_is_asked_again_after_back():
    c = Call()
    c.hear(ASKED)
    c.act("end")
    n = len(c.f.asks)
    c.answer("늦은 답이에요.", n=n - 1)
    assert "늦은 답이에요." not in str(c.log)
    c.act("back")
    assert len(c.f.asks) == n + 1 and c.q() == ASKED
    c.answer("다섯 개요.")
    assert c.says()[-1] == ("answer", "다섯 개요.")


def test_words_still_coming_when_the_button_was_pressed_are_kept():
    c = Call()
    c.hear("카드가 많아")
    c.answer("[듣기]")
    c.ev("voice", on=True)
    c.ev("part", text="그래서 하루에")
    c.act("end")
    at = len(c.log)
    assert c.out("park")[0]["how"] == "short" and c.did("cut") == []
    n = len(c.f.asks)
    c.pass_(0.6, step=0.1)
    assert c.did("cut") == [1.0]
    c.ev("voice", on=False)
    c.ev("end", text="그래서 " + LONG_SAID, u=2)
    assert c.mine()[-1]["text"].startswith("그래서") and len(c.f.asks) == n and [i["how"] for i in c.out("park")] == ["tidy"]
    assert not [i for i in c.log[at:] if i["t"] == "hush"]           # 끝내는 말을 안 끊는다
    c.pass_(10)
    assert c.why() == ["user"] and c.mine()[-1]["way"] == "over"


def test_late_sound_and_exact_during_park():
    c = Call(again=True)
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.f.auto = False
    at = len(c.log)
    c.act("end")
    c.pass_(1.9, step=0.1)
    assert c.says(at) == []
    c.pass_(0.2, step=0.1)
    assert [k for k, _t in c.says(at)][:1] == ["bye"]              # 소리 없이 글만
    c.f.on(c.f.last, base.ogg(1))
    c.exact("다시 들은 글")
    assert c.mine()[-1]["exact"] == "다시 들은 글" and c.r.ended == ""


@pytest.mark.parametrize("dies", [1, 2])
def test_engine_dying_during_park_still_ends_by_the_person(dies):
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.act("end")
    for _ in range(dies):
        c.ev("gone")
    c.pass_(10)
    assert c.why() == ["user"]


def test_leave_during_park_ends_by_the_person_at_once():
    c = Call()
    c.hear(LONG_SAID)
    c.answer("[듣기]")
    c.act("end")
    c.r._post("leave", "moved", "다른 통화", queue.SimpleQueue())
    c.r.pump()
    assert c.why() == ["user"] and len(c.ends) == 1


def test_a_closed_page_is_gone_not_a_lost_line():
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    c.act("leaving")
    c.pass_(20)
    c.r._post("link", c.r.cid, 1)                            # 새로 고친 쪽이 돌아왔다
    c.r.pump()
    c.pass_(20)
    assert c.r.ended == ""
    c.act("leaving")
    c.alive = False
    c.pass_(31)
    assert c.why() == ["gone"]


def test_a_lost_line_is_net():
    c = Call()
    c.hear(SAID)
    c.answer("[듣기]")
    c.alive = False
    c.r._post("link", c.r.cid, -1)
    c.pass_(31)
    assert c.why() == ["net"]


# ── 14. `end` 줄 ──
def test_keep_failing_still_ends_the_screen(capsys):
    def boom(_why):
        raise ValueError(SAID)
    c = Call(keep=boom)
    c.hear(SAID)
    c.act("end", why="hidden")
    c.pass_(0.5)
    assert (c.out("end")[0]["idea"], c.out("end")[0]["kept"], c.r.idea) == ("", "held", "") and c.r.done.is_set() and SAID not in capsys.readouterr().err


def test_keep_runs_after_the_record_is_closed():
    c = Call()
    c.keep = lambda why: c.f.did.append(("keep", why)) or "r"
    c.hear(SAID)
    c.act("end", why="hidden")
    assert [d[0] for d in c.f.did if d[0] in ("call-close", "keep")] == ["call-close", "keep"] and c.mine()[-1]["way"] == "over"


@pytest.mark.parametrize("written, kept", [(True, "held"), (False, "lost")])
def test_a_stuck_database_cannot_hold_the_screen(written, kept):
    c = Call()
    if not written:                     # 말도 못 적은 채다. 남았다고 하지 않는다
        c.lanes.held.add("db")
    c.hear(SAID)
    c.lanes.held.add("db")
    c.act("end", why="hidden")
    c.pass_(7)
    assert c.why() == []
    c.pass_(2)
    assert c.why() == ["hidden"] and (c.out("end")[0]["idea"], c.out("end")[0]["kept"]) == ("", kept)
    for job in c.lanes.jobs:
        job()
    assert c.r.idea == "rid1" and c.why() == ["hidden"]             # 늦게 남겨도 `end` 는 한 번이다
    c.pass_(1)
    assert c.r.over


def test_end_while_thinking_throws_late_answers_away():
    c = Call()
    c.hear(ASKED)
    c.act("end", why="hidden")
    c.answer("늦은 답이에요.")
    c.ev("end", text="늦은 말")
    assert "늦은" not in str(c.log) + str(list(c.f.rows.values())) and len(c.ends) == 1


# ── 아무 차례로나 ──
@pytest.mark.parametrize("seed", range(120))
def test_any_order_keeps_every_word_once(seed):
    """말, 소음, 답, 누름, 엔진의 죽음을 아무렇게나 섞는다. 사람의 말은 남긴 글에 차례대로 한 번씩 있고, 안 바란 대답은 조용할 때만 나고, 통화는 끝난다."""
    d = random.Random(seed)
    c = Call(again=seed % 2 == 0, **{"idea.long": d.choice(["wait", "nudge"]), "call.barge": d.choice(["voice", "tap"])})
    c.f.secs, words, answered, heard_at, loud = 0.7, [], set(), 0.0, False
    answered.add(0)
    seen, ask = set(), c.r.brain.ask

    def write(sheet, q, *on):
        """물음이 프로세스에 적힌다. 셋에 하나는 그 전에 버려지고, 가끔 프로세스가 새로 떴다. 적힌 것만으로 지금까지의 말을 모두 알아야 한다."""
        if d.random() < .7:
            fresh = d.random() < .1
            if fresh:
                seen.clear()
            seen.update((sheet(fresh) + " " + q).split())
            assert set(" ".join(words[:-1]).split()) <= seen
        return ask(sheet, q, *on)
    c.r.brain.ask = write

    def say(finish=True):
        nonlocal heard_at, loud
        words.append(f"말{len(words)}" + d.choice(["", " 어떻게 생각해", "인데"]))
        c.ev("voice", on=True)
        c.ev("part", text=words[-1])
        if d.random() < .7:
            c.ev("early", text=words[-1])
            if d.random() < .3:
                c.ev("resume")
        c.ev("voice", on=False)
        c.u += 1
        c.ev("end", text=words[-1], u=c.u)
        heard_at, loud = c.f.t, False

    def noise():
        nonlocal heard_at, loud
        loud = not loud
        c.ev("voice", on=loud)
        heard_at = c.f.t

    def reply():
        left = [i for i in range(len(c.f.asks)) if i not in answered]
        if left:
            i = left[-1] if d.random() < .9 else left[0]
            answered.add(i)
            c.answer(d.choice(["[듣기]", "답이에요. 더 있어요.", "답이에요.", ""]), n=i, err=d.choice(["", "", "", "model"]))

    def exact():
        if c.f.ears and d.random() < .7:
            key, on = c.f.ears.pop(0)
            piece = next((p for p in c.r.ears if p.line.no == key), None)
            on(key, " ".join(ln.text for ln in piece.lines) if piece and d.random() < .8 else None)
            c.r.pump()

    def die():
        nonlocal heard_at, loud
        if d.random() < .1:
            heard_at, loud = 0.0, False
            c.ev("gone")
            c.ev("ready")
            c.r.lost = 0
    moves = [say] * 6 + [reply] * 6 + [noise] * 2 + [exact, die, lambda: c.act("ask", seq=0), lambda: c.act("stop"), lambda: c.act("end"), lambda: c.act("back"), lambda: c.act("back")]
    for _ in range(60):
        at, was = len(c.log), heard_at
        d.choice(moves)()
        c.pass_(d.choice([0, .2, .5, 1, 2, 5]), step=0.1)
        a = c.r.ans
        new = [i for i in c.log[at:] if i["t"] == "say" and i["i"] == 0 and i["kind"] == "answer"]
        if new and a is not None and not a.soon and a.line is not None and a.line.no == new[-1]["line"]:
            assert c.f.t - min(was, heard_at) >= 0.99 or c.f.t - a.ripe >= call_idearoom.NOISE          # 2.5초에서 엔진이 이미 기다린 0.9초나 1.5초(이어질 꼴)를 뺀 것
        if c.r.ended:
            break
    c.act("end", why="hidden")
    c.pass_(125)
    assert c.r.ended and c.r.over and c.r.done.is_set() and len(c.out("end")) == 1 and len(c.ends) == 1
    rows = [{"way": "", "exact": "", "heard": None, **r} for r in c.f.rows.values()]
    assert " ".join(ln["text"] for ln in calllog.idea_lines(rows) if ln["who"] == "me").split() == " ".join(words).split()
    told = [{"who": ln.who, "text": ln.text, "heard": ln.heard, **{k: ln.kept[k] for k in ("way", "exact")}} for ln in c.r.talk]
    assert told == [{k: r[k] for k in told[0]} for r in rows]                # 방의 기억은 표와 같다. 표에 못 적은 것을 여기서 채운다(`plugin._Idea._told`)
    assert all(t.s != "catch" for t in c.r.turns)


# ── 스레드로 ──
def test_with_real_threads_it_ends_and_lets_go():
    c = Call(run=True)
    c.r.lanes = call_idearoom.call_room.Lanes()
    c.r._post("link", c.r.cid, 1)
    c.f.on({"t": "ready"}, b"")
    c.f.on({"t": "end", "text": SAID, "u": 1}, b"")
    until = time.monotonic() + 5
    while len(c.f.asks) < 2 and time.monotonic() < until:
        time.sleep(0.01)
    c.r.leave("moved", "다른 통화를 걸었어요")
    assert c.r.done.wait(5) and c.r.idea == "rid1" and c.why() == ["moved"]


# ── 앱이 쥔 통화(이슈 #20871 판 2) ──
@pytest.mark.parametrize("app", [True, False])
def test_the_idea_call_waits_for_the_net_as_long_as_the_issue_call(app):
    c = Call(app=app)
    c.pass_(2)
    c.alive = False
    c.r._post("link", c.r.cid, -1)
    limit = 120 if app else 30
    c.pass_(limit - 1)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


@pytest.mark.parametrize("app", [True, False])
def test_a_screen_that_said_it_is_leaving_gets_the_same_wait(app):
    c = Call(app=app)
    c.act("leaving")                    # 소리는 계속 올라온다. 떠난다는 말의 시계만 잰다
    limit = 120 if app else 30
    c.pass_(limit - 1)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["gone"]


def test_a_paused_idea_call_does_not_run_out_of_talk():
    c = Call(app=True)
    c.pass_(280)
    assert c.r.warned is not None and c.r.idling
    base.paused_for(c, 600)
    assert not c.r.ended and c.r.warned is None and not c.r.idling       # 알린 것도 거뒀다
    assert c.out("idle")[-1]["left_ms"] == 0 and "_until" not in c.out("idle")[-1]
    c.alive = True
    c.act("unmute", paused=False)
    c.pass_(260)
    assert not c.r.ended and c.r.warned is None
    c.pass_(45)
    assert c.why() == ["idle"]
