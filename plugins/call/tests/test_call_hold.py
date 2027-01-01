"""맡기기의 상태 기계(이슈 #20871) — 시안 `understood/decisions.md` 의 「처리 규칙」과 「뜻이 달라졌는지 가리는 규칙」을 방에 이어 줄마다 잰다.
가짜 시계와 가짜 엔진·앞 담당·다시 듣기·판정자를 쓴다. 끝의 하나는 사건을 되는대로 섞어 지켜야 할 것만 본다."""
import json
import os
import queue
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import call_again  # noqa: E402
import call_brain  # noqa: E402
import call_brief  # noqa: E402
import call_hold  # noqa: E402
import call_room  # noqa: E402
from test_call_room import Call, ogg  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

A, B = "백업부터 뜨고 배포해 줘", "시험도 돌려 줘"
MA, MB = "백업한 뒤 배포한다", "시험을 돌린다"
WRONG, RIGHT = "100%로 배포한다", {"t": MA, "was": "100%로 배포한다", "k": ""}


def handed(again=True, q="100부터 뜨고 배포해 줘", mean=(WRONG,), wait=3.5, **kw):
    """맡기는 말 하나를 되짚고 센다."""
    c = Call(again=again, **kw)
    c.hear(q)
    c.talk("네, 할게요.", hand=True, mean=list(mean))
    c.pass_(wait)
    return c


def sent(c):
    return [t for t, _l, _s in c.f.gives]


def finish(c, secs=30):
    c.pass_(secs)
    return sent(c)


def sound(c):
    """마지막으로 맡긴 문장의 소리가 온다."""
    c.f.on(c.f.last, ogg(1))
    c.r.pump()


def replay(c, cid=None):
    """다시 붙은 화면이 받는 줄들."""
    lines = c.r.down(cid or c.r.cid, 0, tick=0)
    out = []
    for raw in lines:
        item = json.loads(raw)
        if item["t"] == "tick" and out:
            return out
        out.append(item)


# ── 뜻이 서는 때와 세는 때 ──
def test_the_meaning_stands_with_the_first_sound_and_counts_after_the_last():
    """판단 8, 9 — 뜻은 첫 대답 소리와 함께 서고, 되짚는 말을 다 들려준 뒤에만 센다."""
    c = Call()
    c.f.auto = False
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    assert c.now()["s"] == "catch" and not c.now()["mean"]
    sound(c)
    assert c.now()["s"] == "hold" and c.now()["mean"] == [{"t": MA, "k": ""}] and c.now()["heard"] == A and c.now()["due_ms"] is None
    c.act("mute", paused=True)
    c.alive = False
    c.pass_(20)
    assert c.now()["due_ms"] is None and not sent(c)          # 화면이 가려져 소리가 서 있으면 안 센다
    c.alive = True
    c.pass_(4)
    assert c.now()["due_ms"] == 5000
    assert finish(c, 6) == [MA] and c.now()["s"] == "sent"


def test_the_first_request_tells_how_to_correct_it():
    """판단 24 — 통화의 첫 맡기기에만 붙는다."""
    c = handed(hint=True)
    assert c.said()[-2:] == ["네, 할게요.", call_room.HINT] and [i["last"] for i in c.out("say")][-2:] == [False, True]
    c.pass_(10)
    c.hear(B)
    c.talk("네, 할게요.", hand=True)
    c.pass_(9)
    assert c.said().count(call_room.HINT) == 1


def test_no_hint_while_muted_or_for_an_answer():
    c = Call(hint=True)
    c.hear(A)
    c.talk("넷 남았어요.")
    c.pass_(5)
    c.hear(A)
    c.act("mute")
    c.talk("네, 할게요.", hand=True)
    assert call_room.HINT not in c.said()


@pytest.mark.parametrize("mean, s", [([(MA, "card")], "ask"), ([(MA, "card"), (MB, "")], "hold")])
def test_all_dangerous_lines_make_it_ask(mean, s):
    """처리 규칙 1 — 모든 줄이 되돌리기 어려운 일이면 `ask` 다. 섞이면 `hold` 이고 줄의 표지는 화면이 그린다."""
    c = handed(mean=mean, again=False)
    assert c.now()["s"] == s and c.f.rows[2]["way"] == s and c.f.rows[2]["hand"] == "hold"
    assert finish(c) == ["\n".join(t for t, _k in mean)]


def test_an_answer_to_a_decision_is_never_handed_over():
    """처리 규칙 1, 12 — 말로 한 결정 답은 넘김 표시가 있어도 안 간다."""
    c = handed(mean=[("둘째 안으로 정하려 한다", "pick")])
    assert c.now()["s"] == "card" and c.now()["mean"][0]["k"] == "pick" and not finish(c) and c.f.rows[2]["hand"] == ""


# ── 처리 규칙 2: 기다리는 중에 온 새 말 ──
def test_a_new_request_takes_over_the_waiting_one():
    """처리 규칙 2 — 앞말은 `swap` 이고 합친 뜻만 간다. 들린 말은 두 차례의 줄이 다 실린다."""
    c = handed(q=A, mean=[MA])
    c.hear(B)
    assert c.f.pending == (MA,) and c.turns(2)[-1] == "talkover"
    c.talk("네, 둘 다 할게요.", hand=True, mean=[MA, MB])
    assert c.bubbles() == ["swap", "hold"] and c.now(2)["of"] == c.now()["line"]
    assert finish(c) == [f"{MA}\n{MB}"] and c.f.gives[0][1] == [2, 4]
    assert (c.f.rows[2]["hand"], c.f.rows[2]["way"]) == ("dropped", "swap") and c.f.rows[4]["way"] == "sent"


@pytest.mark.parametrize("pick", [False, True])
def test_an_answer_keeps_it_alive_and_counts_anew(pick):
    """처리 규칙 2 — 통화가 답했거나 말로 결정에 답했으면 대답을 다 들려준 뒤 새로 센다."""
    c = handed(again=False)
    c.pass_(1)
    c.hear("몇 개 남았어?")
    c.f.secs = 6.0
    c.talk("넷 남았어요.", mean=[("하나로 정하려 한다", "pick")] if pick else None)
    assert c.now(2)["s"] == "talkover" and c.now(2)["sub"] == "reply" and c.bubbles()[1] == ("card" if pick else "answer")
    c.pass_(7)
    assert not sent(c) and c.now(2)["s"] == "talkover"
    c.pass_(1.5)
    assert c.now(2)["s"] == "hold" and c.now(2)["due_ms"] == 5000 and call_hold.SAID[0] not in c.said()       # 이미 다 들은 뜻이라 다시 말하지 않는다
    assert finish(c, 6) == [WRONG]


@pytest.mark.parametrize("how, s, sub", [("모름", "unclear", ""), ("오류", "noans", ""), ("뜻 없음", "unclear", "mean")])
def test_a_missed_word_holds_the_waiting_request_back(how, s, sub):
    """처리 규칙 2 — 고치려던 말을 놓쳤을 수 있다. 눌러야 간다."""
    c = handed(again=False)
    c.hear("아니 그게 아니라")
    c.talk("네.", lost=how == "모름", err="timeout" if how == "오류" else "", hand=how == "뜻 없음", mean=[])
    if sub:
        assert c.now(2)["s"] == "talkover" and c.turns(4)[-1] == "catch"
        c.talk(mean=[])                                          # 뜻만 다시 물었는데 또 없다
    assert c.bubbles() == ["held", s] and c.now(2)["sub"] == "missed" and c.now(4)["sub"] == sub
    assert not finish(c, 60)
    assert c.act("give", line=2)["ok"] and sent(c) == [WRONG] and c.now(2)["s"] == "sent"


def test_a_held_request_stays_held_after_an_answer_and_joins_the_next_request():
    """처리 규칙 2 의 끝 — `held` 는 사람이 누르거나 다시 말할 때까지다. 물음 하나로는 안 풀린다."""
    c = handed(again=False)
    c.hear("음 그")
    c.talk("네?", lost=True, mean=[])
    c.pass_(4)
    c.hear("몇 개 남았어?")
    c.talk("넷이요.")
    assert not finish(c) and c.now(2)["s"] == "held"
    c.hear(B)
    c.talk("네.", hand=True, mean=[WRONG, MB])
    assert finish(c) == [f"{WRONG}\n{MB}"]


def test_sound_without_words_stops_the_count_and_starts_it_anew():
    """처리 규칙 2 — 소리가 끊긴 때부터 5초를 새로 센다."""
    c = handed(again=False)
    c.pass_(3)
    c.ev("voice", on=True)
    assert c.now()["s"] == "talkover" and c.now()["due_ms"] is None
    c.pass_(6)
    c.ev("voice", on=False)
    assert c.now()["s"] == "hold" and c.now()["due_ms"] == 5000
    c.pass_(4.5)
    assert not sent(c)
    assert finish(c, 1) == [WRONG]


@pytest.mark.parametrize("flicker", [False, True])
def test_noise_does_not_hold_it_forever(flicker):
    """처리 규칙 2 — 글 없는 소리는 15초까지만 미룬다. 켜졌다 꺼졌다 해도 같다."""
    c = handed(again=False)
    for _ in range(12):
        c.ev("voice", on=True)
        c.pass_(2)
        if flicker:
            c.ev("voice", on=False)
            c.pass_(0.5)
    assert sent(c) == [WRONG]


def test_words_without_an_end_have_no_limit():
    """처리 규칙 2 — 글이 나오는 동안에는 상한이 없다."""
    c = handed(again=False)
    c.ev("voice", on=True)
    for i in range(40):
        c.ev("part", text="그런데 " * (i + 1))
        c.pass_(1)
    assert not sent(c) and c.now(2)["s"] == "talkover"


def test_the_talk_shows_at_once_with_the_words_before_it():
    """약속 4 덧붙임 2 — 이어 말하기 시작하면 바로 한 말풍선으로 선다."""
    c = Call()
    c.hear("운영에")
    c.ev("voice", on=True)
    c.ev("part", text="배포")
    assert c.now()["s"] == "hear" and c.now()["lines"] == [2, 3] and c.now()["heard"] == "운영에 배포"
    c.ev("part", text="배포해 줘")
    assert [i["s"] for i in c.log if i["t"] == "turn"].count("hear") == 2       # 자라는 글은 `hear` 줄이 나른다


def test_a_cut_restatement_is_told_again_before_counting():
    """머리의 규칙 2 — 다 못 들은 뜻은 저절로 안 간다. 물음에 답한 뒤 다시 말하고 센다."""
    c = Call()
    c.f.secs = 4.0
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    c.hear("몇 개 남았어?")
    c.f.secs = 1.0
    c.talk("넷이요.")
    c.pass_(4)
    assert c.said()[-3:] == [call_hold.SAID[0], f"{MA}.", call_hold.SAID[1]] and c.now(2)["s"] == "hold" and not sent(c)
    assert finish(c) == [MA]


def test_the_stop_button_counts_at_once():
    c = Call()
    c.f.secs = 9.0
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    c.act("stop")
    assert c.now()["s"] == "hold" and c.now()["due_ms"] == 5000


# ── 처리 규칙 3: 「알아듣는 중」 의 끝 ──
def test_a_missing_meaning_is_asked_once_more():
    """처리 규칙 3 — 뜻만 한 번 더 묻고, 오면 맡긴다."""
    c = Call()
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[])
    assert c.now()["s"] == "catch" and c.f.asks[-1][0].endswith(A) and c.f.asks[-1][0] != A
    c.talk("이 말은 안 읽는다.", mean=[MA])
    assert c.now()["s"] == "hold" and "이 말은 안 읽는다." not in c.said()
    assert finish(c) == [MA]


@pytest.mark.parametrize("how", ["시한", "또 없음", "모름"])
def test_without_a_meaning_it_waits_for_the_person_and_says_so(how):
    """처리 규칙 3, 15 · 판단 20 — 3초까지 없으면 `held` 이고 소리로 알린다. 저절로 가는 길이 없다. 400자를 넘은 뜻도 이리로 온다(뜻 줄이 빈다)."""
    c = Call()
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[])
    if how == "시한":
        c.pass_(2.5)
        assert c.now()["s"] == "catch"
        c.pass_(1)
    else:
        c.talk(mean=[], lost=how == "모름")
    assert c.now()["s"] == "held" and c.now()["sub"] == "mean" and c.f.rows[2]["hand"] == "held"
    c.pass_(3)
    assert c.said()[-2:] == list(call_room.NO_MEAN)
    n = len(c.f.asks)
    c.f.asks[-1][2](0, False, "", call_room.call_mean.Mean([{"t": MA, "k": ""}], False))      # 다른 상태가 된 뒤에 온 뜻은 버린다
    c.r.pump()
    assert not finish(c, 60) and len(c.f.asks) == n
    c.act("give", line=2)
    assert sent(c) == [A] and c.now()["s"] == "sent" and c.now()["sub"] == "raw"


def test_words_during_the_second_ask_do_not_start_a_notice():
    """뜻만 묻는 동안 또 말하면 그 물음은 끊긴다. 말하는 사람 위에 말하지 않는다."""
    c = Call()
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[])
    c.hear("백업하고 배포하라고")
    assert c.now(2)["s"] == "held" and call_room.NO_MEAN[0] not in c.said()
    c.talk("네.", hand=True, mean=[MA])
    assert finish(c) == [MA] and c.bubbles() == ["swap", "sent"]


def test_no_answer_in_ten_seconds_is_no_answer():
    """처리 규칙 3 — 말 끝에서 10초. 뒤늦은 대답은 안 읽는다."""
    c = Call()
    c.hear(A)
    c.pass_(9.5)
    assert c.now()["s"] == "catch"
    c.pass_(1)
    assert c.now()["s"] == "noans" and c.said()[-1] == call_room.SORRY
    c.talk("늦은 대답.", hand=True)
    assert not finish(c) and "늦은 대답." not in c.said()


def test_a_held_request_whose_meaning_appears_is_told_and_counted():
    """처리 규칙 3 — `held` 인 동안 정확한 글로 뜻이 서면 소리로 되짚고 센다."""
    c = Call(again=True)
    c.hear("헥업 뜨 배포")
    c.talk("네, 할게요.", hand=True, mean=[])
    c.talk(mean=[])
    c.pass_(4)
    c.exact(A)
    assert c.now()["s"] == "held" and c.now()["heard"] == A and c.f.asks[-1][0].endswith(A)
    c.talk(mean=[MA])
    c.pass_(3)
    assert c.now()["s"] == "hold" and c.said()[-3:] == [call_hold.FIXED[0], f"{MA}.", call_hold.FIXED[1]]
    c.pass_(4)
    assert not sent(c)
    assert finish(c) == [MA]


@pytest.mark.parametrize("mark", [True, False])
def test_a_cut_answer_without_a_mark_goes_on_into_the_next_words(mark):
    """처리 규칙 3 의 끝 — 1.5초 안에 표시가 오면 `talkover`, 안 오면 `swap` 이고 그 줄은 뒷말과 함께 간다."""
    c = Call(again=True)
    c.hear(A)
    c.talk("네, ", "할게요.", done=False)
    c.hear(B)
    if mark:
        c.talk(hand=True, mean=[MA])
        assert c.turns(2)[-1] == "talkover"
    else:
        c.pass_(2)
        assert c.turns(2)[-1] == "swap"
    c.talk("네.", hand=True, mean=[MA, MB])
    assert c.bubbles() == ["swap", "hold"] and c.did("fetch")[-1] == (1, 2)
    assert finish(c) == [f"{MA}\n{MB}"] and c.f.gives[0][1] == [2, 4]


# ── 처리 규칙 4~7: 고치기 ──
def test_editing_stops_the_count_and_closing_starts_it_anew():
    """판단 13 — 고치는 동안 안 세고, 닫으면 5초를 새로 센다. 되짚던 소리도 멈춘다."""
    c = Call()
    c.f.secs = 4.0
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    assert c.act("edit", line=2)["ok"] and c.now()["s"] == "fixing" and c.r.ans is None and c.f.rows[2]["hand"] == "hold"
    c.pass_(100)
    c.act("edit", line=2)
    c.pass_(100)
    assert c.now()["s"] == "fixing" and not sent(c)
    c.act("shut", line=2)
    assert c.now()["s"] == "hold" and c.now()["due_ms"] == 5000
    assert finish(c, 6) == [MA]


@pytest.mark.parametrize("alive", [True, False])
def test_two_minutes_without_a_touch_waits_for_the_person(alive):
    """처리 규칙 7 — 저절로 맡기지 않는다. 폰이 끊겨도 같다."""
    c = handed(again=False)
    c.act("edit", line=2)
    c.alive = alive
    c.pass_(121)
    if alive:
        assert c.now()["s"] == "held" and c.now()["sub"] == "idle"
        c.act("edit", line=2)
        c.act("shut", line=2)
        assert c.now()["s"] == "held"                            # 이미 멈춰 둔 말은 판을 여닫아도 그대로다
    c.alive = False
    assert not finish(c, 300) and c.r.over and c.f.rows[2]["way"] == "over" and c.f.rows[2]["hand"] == "dropped"


def test_talking_while_editing_moves_the_edit_to_the_new_turn():
    """처리 규칙 4 — 치던 글이 있으면 화면이 새 줄로 `edit` 를 보내고 새 차례가 `fixing` 이 된다. 거기서 닫으면 새 뜻이 간다."""
    c = handed(again=False)
    c.act("edit", line=2)
    c.hear(B)
    assert c.turns(2)[-1] == "fixing"
    c.talk("네.", hand=True, mean=[WRONG, MB])
    c.act("edit", line=4)
    assert c.bubbles() == ["swap", "fixing"] and not finish(c)
    c.act("shut", line=4)
    assert finish(c, 6) == [f"{WRONG}\n{MB}"]


@pytest.mark.parametrize("how", ["답", "모름"])
def test_words_that_are_not_a_request_leave_the_edit_open(how):
    c = handed(again=False)
    c.act("edit", line=2)
    c.hear("몇 개야?")
    c.talk("넷.", lost=how == "모름", mean=[])
    assert not finish(c) and c.turns(2)[-1] == "fixing"


@pytest.mark.parametrize("s", ["hold", "fixing", "held", "talkover"])
def test_a_written_meaning_goes_at_once(s):
    """처리 규칙 5, 6 — 맡기기로 정해진 말은 갈래를 다시 안 가르고 같은 말풍선이 바뀐다. 줄바꿈이 뜻을 가른다."""
    c = handed()
    if s == "fixing":
        c.act("edit", line=2)
    elif s == "held":
        c.hear("음")
        c.talk("네?", lost=True, mean=[])
    elif s == "talkover":
        c.ev("voice", on=True)
        c.ev("part", text="그")
    assert c.turns(2)[-1] == s
    n = len(c.f.asks)
    assert c.act("write", line=2, text=f" {MA}\n\n{MB} ")["ok"]
    assert sent(c) == [f"{MA}\n{MB}"] and c.now(2)["s"] == "sent" and c.now(2)["typed"] and len(c.f.asks) == n
    assert c.f.rows[2]["typed"] is True and [r["t"] for r in c.f.rows[2]["mean"]] == [MA, MB]
    c.exact(A)                                                   # 글로 고친 말에는 다시 듣기가 안 닿는다
    assert not c.f.judges and finish(c) == [f"{MA}\n{MB}"]


def test_writing_over_a_sent_request_replaces_it():
    """처리 규칙 6 · 판단 14 — 간 뒤면 새 말풍선이 서고 앞 말풍선은 `swapsent` 다."""
    c = handed(wait=12)
    assert c.act("edit", line=2)["ok"] and c.now()["s"] == "sent"
    assert c.act("write", line=2, text=MA)["ok"]
    assert c.f.gives[-1] == (MA, [4], "m1") and c.bubbles() == ["swapsent", "sent"] and c.now(2)["of"] == c.r.turns[-1].line.no and c.r.n_hand == 1
    assert c.f.rows[4]["typed"] is True and "typed" not in c.f.rows[2]
    assert not c.act("write", line=2, text=MA)["ok"]


def test_a_failed_request_is_sent_again_or_rewritten():
    c = handed(again=False)
    c.f.reply = {"state": "failed", "mid": "m1", "why": "닿지 않는다"}
    c.pass_(6)
    assert c.now()["s"] == "fail" and c.now()["why"] == "닿지 않는다"
    c.act("give", line=2)
    assert c.now()["s"] == "fail"
    c.f.reply = {"state": "sent", "mid": "m2", "why": ""}
    c.act("write", line=2, text=MA)
    assert sent(c) == [WRONG, WRONG, MA] and [s for _t, _l, s in c.f.gives] == [""] * 3 and c.now()["s"] == "sent" and c.now()["mid"] == "m2"


@pytest.mark.parametrize("kind", ["answer", "unclear", "noans", "card"])
def test_rewriting_other_words_is_like_saying_them(kind):
    """처리 규칙 5 — 방금 한 말처럼 처음부터 알아듣는다."""
    c = Call(again=True)
    c.hear("백 뜨 배")
    c.talk("네?", lost=kind == "unclear", err="timeout" if kind == "noans" else "", mean=[("하나로", "pick")] if kind == "card" else [])
    assert c.now()["s"] == kind
    assert c.act("write", line=2, text=A)["ok"]
    assert c.f.asks[-1][0] == A and c.now()["s"] == "catch" and c.now()["typed"] and c.bubbles()[0] == kind
    c.talk("네.", hand=True, mean=[MA])
    assert finish(c) == [MA] and not c.f.ears                    # 글로 친 말은 다시 들을 소리가 없다


def test_a_written_question_stops_the_count_of_the_waiting_request():
    c = handed(again=False)
    c.hear("음")
    c.talk("넷.")
    c.act("write", line=4, text="몇 개야?")
    assert c.turns(2)[-1] == "talkover"
    c.talk("다섯.")
    assert finish(c) == [WRONG]


# ── 뜻이 달라졌는지 가리는 규칙 ──
def test_only_requests_are_heard_again_and_only_after_the_first_sound():
    """설계 4.2 — 통화가 답한 말은 다시 듣지 않는다. 힌트는 이슈 제목, 담당 이름, 관제소 낱말이다."""
    c = Call(again=True, **{"call.name": "아르고"})
    c.hear("몇 개야?")
    c.talk("넷.")
    c.pass_(5)
    c.f.auto = False
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    assert not c.did("fetch") and (1,) in c.did("forget")
    sound(c)
    assert c.did("fetch") == [(2,)] and c.did("again") == [f"통화 화면. 아르고. {call_again.WORDS}"]


def test_the_same_words_are_not_judged():
    """공백과 문장부호만 다르면 안 묻는다. 이름이 「다시 들은 말」 로만 바뀐다."""
    c = handed(q=A)
    c.exact("백업부터, 뜨고 배포해줘.")
    assert not c.f.judges and c.now()["exact"] and c.now()["heard"] == "백업부터, 뜨고 배포해줘." and c.now()["mean"] == [{"t": WRONG, "k": ""}]
    assert finish(c, 6) == [WRONG] and c.f.rows[2]["exact"] == "백업부터, 뜨고 배포해줘."


@pytest.mark.parametrize("kind", ["same", "none"])
def test_the_same_meaning_moves_nothing(kind):
    """「같음」 이면 글자도 안 바꾸고 말도 안 하고 세던 것도 그대로다. 못 읽은 답도 그렇다."""
    c, notes = handed(), []
    c.pass_(2)
    c.r.trace.note = lambda k, **nums: notes.append((k, nums)) if k in ("exact", "judged") else None
    c.exact(A)
    assert c.f.judges[0][:2] == ([{"t": WRONG, "k": ""}], A)
    assert c.f.asked[0] == c.r.talk[1].text and c.f.asked[1] == [f"너: {c.r.talk[0].text}"]       # 뜻을 적을 때 읽은 글과 그 앞의 말만. 되짚은 말은 뒤의 것이라 안 든다
    n, due = len(c.said()), c.p.due
    c.judged(kind, {"t": WRONG, "k": ""})
    assert notes == [("exact", {"line": 2, "chars": len(A), "at": "hold"}), ("judged", {"line": 2, "said": kind, "at": "hold"})]      # 글은 안 적는다
    assert len(c.said()) == n and c.p.due == due and c.now()["mean"] == [{"t": WRONG, "k": ""}]
    assert finish(c, 4) == [WRONG]


@pytest.mark.parametrize("wait", [0.5, 3.5], ids=["되짚는 중", "세는 중"])
def test_a_changed_meaning_is_shown_told_and_counted_anew(wait):
    """판단 16 — 하던 말을 멈추고, 고친 뜻을 말하고, 다 들려준 뒤 새로 센다."""
    c = handed(wait=wait)
    c.exact(A)
    c.judged("diff", RIGHT, {"t": MB, "was": "", "k": ""})
    assert c.now()["mean"][0] == RIGHT and c.now()["sub"] == "fixed" and c.now()["due_ms"] is None
    assert c.said()[-4:] == [call_hold.FIXED[0], f"{MA}.", f"{MB}.", call_hold.FIXED[1]] and c.out("say")[-1]["kind"] == "fix"
    c.pass_(3)
    assert c.now()["due_ms"] is None
    c.pass_(3.5)
    assert c.now()["due_ms"] == 5000 and c.now()["sub"] == "fixed" and not sent(c)
    assert finish(c, 6) == [f"{MA}\n{MB}"] and c.f.rows[2]["mean"][0] == RIGHT


def test_a_dropped_line_is_told():
    c = handed(mean=[WRONG, MB])
    c.exact(A)
    c.judged("diff", {"t": WRONG, "k": ""}, {"t": "", "was": MB, "k": ""})
    assert f"{MB}. 이건 뺄게요." in c.said() and finish(c) == [WRONG]


def test_an_unclear_exact_text_holds_it_back():
    """「모름」 이면 `held` 로 두고 다시 말해 달라고 한다."""
    c = handed()
    c.exact("음 뭐지")
    c.judged("lost")
    assert c.now()["s"] == "held" and c.now()["sub"] == "lost" and c.said()[-2:] == list(call_room.NO_MEAN) and not finish(c)


@pytest.mark.parametrize("late", ["글", "판정"])
def test_the_count_waits_three_more_seconds_for_the_exact_text(late):
    """판단 18 — 다 셌는데 안 왔으면 「다시 듣고 맡긴다」 로 3초까지 기다리고 화면의 뜻으로 간다."""
    c = handed()
    if late == "판정":
        c.exact(A)
    c.pass_(5.1)
    assert c.now()["due_ms"] == -1 and not sent(c)
    c.pass_(2)
    assert not sent(c)
    c.pass_(1.5)
    assert sent(c) == [WRONG] and (c.f.rows[2].get("exact") or "") == (A if late == "판정" else "")


def test_the_exact_text_during_the_extra_wait_counts_anew():
    c = handed()
    c.pass_(5)
    c.exact(A)
    c.judged("diff", RIGHT)
    assert not sent(c) and c.now()["s"] == "hold"
    c.pass_(3.5)
    assert finish(c) == [MA]


def test_a_change_during_talkover_is_told_before_counting():
    """사람이 말하는 중이면 화면만 바뀌고, 다시 세기 전에 말한다."""
    c = handed()
    c.exact(A)
    c.ev("voice", on=True)
    c.ev("part", text="몇 개")
    n = len(c.said())
    c.judged("diff", RIGHT)
    assert c.now(2)["s"] == "talkover" and c.now(2)["mean"] == [RIGHT] and len(c.said()) == n
    c.ev("voice", on=False)
    c.ev("end", text="몇 개야?", u=2)
    c.talk("넷.")
    c.pass_(4)
    assert c.said()[-3:] == [call_hold.FIXED[0], f"{MA}.", call_hold.FIXED[1]] and not sent(c)
    assert finish(c) == [MA]


@pytest.mark.parametrize("lost", [False, True])
def test_a_change_during_editing_is_silent(lost):
    """판이 열려 있으면 소리는 안 낸다. 닫으면 그 뜻으로 세고, 「모름」 이었으면 멈춰 둔다."""
    c = handed()
    c.act("edit", line=2)
    c.exact(A)
    n = len(c.said())
    c.judged("lost") if lost else c.judged("diff", RIGHT)
    assert c.now()["s"] == "fixing" and len(c.said()) == n
    c.act("shut", line=2)
    if lost:
        assert c.now()["s"] == "held" and c.now()["sub"] == "lost" and not finish(c)
    else:
        assert c.now()["due_ms"] == 5000 and finish(c, 6) == [MA]


def test_a_change_after_it_was_taken_back_or_taken_over_does_nothing():
    """거둔 말, 이어진 말에는 적용하지 않는다."""
    c = handed()
    c.exact(A)
    c.act("drop", line=2)
    c.judged("diff", RIGHT)
    assert c.now()["s"] == "drop" and not finish(c)
    c = handed()
    c.hear(B)
    c.talk("네.", hand=True, mean=[WRONG, MB])
    c.exact(A, n=0)
    assert c.now(2)["s"] == "swap" and not c.f.judges and c.did("fetch")[-1] == (1, 2)        # 이어받은 말은 두 차례의 소리로 다시 듣는다
    c.exact(f"{A} {B}")
    c.judged("diff", RIGHT, {"t": MB, "k": ""})
    assert finish(c) == [f"{MA}\n{MB}"]


# ── 맡긴 뒤에 달라진 뜻 ──
def after_sending(late=1.0, **kw):
    c = handed(**kw)
    c.pass_(8)
    assert sent(c) == [WRONG]
    c.pass_(late)
    c.exact(A)
    return c


@pytest.mark.parametrize("keep", [False, True])
def test_a_change_after_sending_stands_as_a_new_turn(keep):
    """판단 19 — 새 말풍선이 서고, 말한 뒤 세고, 앞 글을 대신한다. 거두면 앞말이 그대로다."""
    c = after_sending()
    c.judged("diff", RIGHT)
    assert c.bubbles() == ["sent", "redo"] and c.now()["of"] == 2 and c.now()["exact"] and not c.now(2)["exact"]
    c.pass_(0.5)
    assert c.said()[-3:] == [call_hold.REDONE[0], f"{MA}.", call_hold.REDONE[1]] and c.f.rows[4]["way"] == "redo" and c.f.rows[4]["hand"] == "hold"
    c.pass_(5)
    if keep:
        c.act("drop", line=c.now()["line"])
        assert c.bubbles() == ["sent", "keep"] and c.said()[-1] == call_room.KEPT[0] and finish(c) == [WRONG]
    else:
        assert finish(c) == [WRONG, MA] and c.f.gives[1] == (MA, [4], "m1") and c.bubbles() == ["swapsent", "sent"] and c.r.n_hand == 1


@pytest.mark.parametrize("why", ["60초", "세션이 끝냄", "모름", "통화 끝"])
def test_no_redo_when_it_is_too_late(why):
    c = after_sending(late=61 if why == "60초" else 1)
    if why == "세션이 끝냄":
        c.r.mute_result = True
        c.f.polls = [{"done": "다 했다"}]
        c.pass_(3)
    elif why == "통화 끝":
        c.act("end")
    c.judged("lost" if why == "모름" else "diff", RIGHT)
    assert finish(c) == [WRONG] and c.now(2)["s"] == "sent" and c.f.rows[2]["exact"] == A       # 기록에는 적는다


def test_a_message_stopped_on_the_screen_is_not_asked_for_again():
    """사람이 「멈춤」으로 세운 글을 고친 뜻이 되살리지 않는다. 이미 세던 고침도 거둔다."""
    c = after_sending()
    c.f.polls = [{"halted": ["m1"]}]
    c.pass_(3)
    c.judged("diff", RIGHT)
    assert finish(c) == [WRONG] and c.bubbles() == ["sent"]
    c = after_sending()
    c.judged("diff", RIGHT)
    c.pass_(0.5)
    assert c.bubbles() == ["sent", "redo"]
    c.f.polls = [{"halted": ["m1"]}]
    c.pass_(2)
    assert c.bubbles() == ["sent", "drop"] and finish(c) == [WRONG]


def redone():
    """맡긴 뒤 고친 뜻(`redo`)이 서서 말하는 중이다."""
    c = after_sending()
    c.judged("diff", RIGHT)
    c.pass_(0.5)
    assert c.bubbles() == ["sent", "redo"]
    return c


@pytest.mark.parametrize("when", ["고친 뜻이 선 뒤", "판정이 오기 전", "다른 말이 기다려 못 선 채"])
def test_what_the_person_writes_over_a_sent_request_is_the_last_word(when):
    """맡긴 말을 손으로 고쳐 적으면 기계가 고친 뜻은 뒤따라가지 않는다."""
    c = redone() if when == "고친 뜻이 선 뒤" else after_sending()
    if when == "다른 말이 기다려 못 선 채":
        c.hear(B)
        c.judged("diff", RIGHT)
    c.f.reply = {"state": "sent", "mid": "m2", "why": ""}
    assert c.act("write", line=2, text="백업만 한다")["ok"]
    if when == "판정이 오기 전":
        c.judged("diff", RIGHT)
    assert finish(c) == [WRONG, "백업만 한다"] and c.f.gives[1][2] == "m1" and c.now(2)["s"] == "swapsent"
    assert when != "고친 뜻이 선 뒤" or c.bubbles() == ["swapsent", "swap", "sent"]


def test_a_new_request_joined_to_a_redo_is_kept_when_the_old_one_is_rewritten_or_stopped():
    """새 부탁을 품은 말은 통째로 거두지 않는다. 사람이 볼 때까지 안 맡긴 채로 둔다."""
    for how in ("write", "halt"):
        c = redone()
        c.hear(B)
        c.talk("네.", hand=True, mean=[MA, MB])
        c.f.reply = {"state": "sent", "mid": "m2", "why": ""}
        if how == "write":
            assert c.act("write", line=2, text="백업만 한다")["ok"]
        else:
            c.f.polls = [{"halted": ["m1"]}]
        c.pass_(40)
        assert sent(c) == [WRONG] + ["백업만 한다"] * (how == "write") and c.p.s == "held" and c.p.words() == [MA, MB]
        assert c.act("give", line=c.p.line.no)["ok"] and finish(c)[-1] == f"{MA}\n{MB}" and c.f.gives[-1][2] == ""


def test_a_message_stopped_while_the_joined_answer_is_made_does_not_come_back():
    c = redone()
    c.hear(B)
    n = len(c.f.asks)
    c.f.polls = [{"halted": ["m1"]}]
    c.pass_(2)
    assert len(c.f.asks) == n + 1 and c.f.pending == ()
    c.talk("네.", hand=True, mean=[MB])
    assert finish(c) == [WRONG, MB]


@pytest.mark.parametrize("stood", [True, False], ids=["고친 뜻이 선 뒤", "아직 안 섰다"])
def test_editing_a_sent_request_holds_back_its_redo(stood):
    """맡긴 말의 판을 천천히 고치는 동안 대신하는 글이 먼저 가면 고쳐 적은 글은 거절된다."""
    c = redone() if stood else after_sending()
    c.act("edit", line=2)
    if not stood:
        c.judged("diff", RIGHT)
    for _ in range(20):
        c.pass_(3)
        c.act("edit", line=2)
    assert sent(c) == [WRONG] and c.bubbles() == ["sent"] + ["fixing"] * stood
    c.act("shut", line=2)
    assert finish(c) == [WRONG, MA] and c.said()[-1] in (call_hold.REDONE[1], call_hold.SAID[1])       # 판에서는 앞말만 읽었다. 고친 뜻은 말하고 센다


@pytest.mark.parametrize("last, goes", [("아니 취소해", False), ("아니 그거 말고 시험만 돌려 줘", False), ("어 그래 고마워", True)])
@pytest.mark.parametrize("half", [True, False], ids=["말 끝 전", "대답 전"])
def test_taking_it_back_and_hanging_up_at_once(last, goes, half):
    """말 끝이나 대답을 기다리지 않고 끊었다. 거두거나 고치는 말이었으면 앞 부탁은 안 간다."""
    c = handed(again=False)
    if half:
        c.ev("voice", on=True)
        c.ev("part", text=last)
    else:
        c.hear(last)
    c.act("end")
    said = finish(c)
    assert said == ([WRONG] if goes else []) and c.f.rows[2]["way"] == ("sent" if goes else c.f.rows[2]["way"])
    assert goes or c.f.rows[2]["way"] in ("over", "drop")


def test_a_held_request_without_a_meaning_is_told_to_the_next_question():
    """뜻을 못 적은 채 기다리는 말도 들린 말로 알린다. 이어진 부탁에서 빠지지 않게."""
    c = Call()
    c.hear(A)
    c.talk("네.", hand=True, mean=[])
    c.pass_(1)
    c.talk(mean=[])
    c.pass_(3)
    assert c.p.s == "held" and not c.p.words()
    c.hear(B)
    assert c.f.pending == (A,)


def test_a_redo_waits_for_the_request_already_waiting():
    """`redo` 가 설 때 다른 말이 기다리면 그 말이 간 뒤에 선다."""
    c = after_sending()
    c.hear(B)
    c.talk("네.", hand=True, mean=[MB])
    c.judged("diff", RIGHT)
    assert c.now()["s"] == "hold" and c.p.words() == [MB]
    c.f.reply = {"state": "sent", "mid": "m2", "why": ""}
    c.exact(B)
    assert finish(c) == [WRONG, MB, MA] and c.f.gives[2][2] == "m1"


def test_a_request_said_over_a_redo_replaces_the_sent_one():
    """`redo` 를 이어받은 말도 앞서 간 글을 대신한다. 안 그러면 같은 일이 두 번 간다."""
    c = after_sending()
    c.judged("diff", RIGHT)
    c.hear(B)
    assert c.f.pending == (MA,)
    c.talk("네.", hand=True, mean=[MA, MB])
    assert c.now()["s"] == "redo" and c.now()["of"] == 2
    assert finish(c) == [WRONG, f"{MA}\n{MB}"] and c.f.gives[1][2] == "m1" and c.bubbles() == ["swapsent", "swap", "sent"]


def test_the_judgement_during_the_handing_waits_for_its_end():
    """넘기는 중에 온 판정은 넘긴 뒤에 본다. 그 순간 누른 「취소」 는 늦었다."""
    c = handed()
    c.exact(A)
    c.lanes.held.add("db")
    c.pass_(8)
    assert c.r.desk.going == 1 and not c.act("drop", line=2)["ok"] and not c.act("give", line=2)["ok"]
    c.judged("diff", RIGHT)
    assert c.now()["s"] == "hold"
    c.lanes.held.clear()
    for job in c.lanes.jobs:
        job()
    c.r.pump()
    assert c.bubbles() == ["sent", "redo"] and finish(c) == [WRONG, MA]


# ── 다시 듣기가 안 된다 ──
@pytest.mark.parametrize("how", ["유닛이 죽음", "빈 소리", "엔진이 다시 뜸", "소리 번호가 없음"])
def test_without_the_exact_text_the_fast_one_goes(how):
    c = Call(again=True)
    c.f.sound = b"" if how == "빈 소리" else None if how == "엔진이 다시 뜸" else b"pcm"
    c.u = -1 if how == "소리 번호가 없음" else 0
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    c.pass_(3.5)
    if how == "유닛이 죽음":
        c.exact(None)
    elif how == "엔진이 다시 뜸":
        c.ev("gone", why="")
        assert all(ln.u == 0 for t in c.r.turns for ln in t.lines)       # 새 엔진은 번호를 1부터 다시 센다
        c.ev("ready")
    c.pass_(5.2, 0.1)
    assert sent(c) == [MA] and -1 not in [i["due_ms"] for i in c.log if i["t"] == "turn"]       # 안 올 글을 기다리지 않는다


def test_a_second_judgement_ends_the_first():
    """판정자는 앞 물음의 답을 안 준다 — 앞말이 영영 기다리지 않게 방이 끝낸다."""
    c = after_sending()
    first = c.r.judging
    c.hear(B)
    c.talk("네.", hand=True, mean=[MB])
    c.exact("시험 좀 돌려 줘")
    assert first.ear == "done" and c.r.judging is c.p


# ── 두 귀의 글 ──
def test_both_ears_go_into_the_question_and_the_early_answer_is_reused_only_for_the_same_question():
    """설계 4.1 — 물음의 글은 `call_mean.question` 이 짓고, 미리 지은 답은 그 글이 같을 때만 쓴다."""
    c = Call()
    c.hear("100부터 뜨고", alt="백업부터 뜨고")
    assert "백업부터 뜨고" in c.f.asks[-1][0] and "100부터 뜨고" in c.f.asks[-1][0] and len(c.f.asks) == 2 and c.now()["heard"] == "100부터 뜨고"
    c.talk("네.")
    c.pass_(4)
    c.ev("voice", on=True)
    c.ev("early", text="시험", u=3, alt="")
    c.ev("voice", on=False)
    c.ev("end", text="시험", u=3, alt="실험")
    assert len(c.f.asks) == 4


# ── 앞말이 사람 손으로 사라졌다 ──
@pytest.mark.parametrize("how", ["drop", "give"])
@pytest.mark.parametrize("spoken", [False, True])
def test_a_request_taken_away_does_not_come_back_in_the_next_meaning(how, spoken):
    """기다리던 말을 함께 적으라고 물은 답에 거둔(또는 이미 간) 일이 섞여 있다. 버리고 새로 묻는다."""
    c = handed(again=False)
    c.hear(B)
    if spoken:
        c.talk("네.", done=False)
    n = len(c.f.asks)
    assert c.act(how, line=2)["ok"]
    if spoken:
        c.talk(hand=True, mean=[WRONG, MB])
        assert c.now(4)["s"] == "catch"                          # 소리는 났으니 뜻만 다시 묻는다
    assert len(c.f.asks) == n + 1 and c.f.pending == ()
    c.talk("네, 할게요.", hand=not spoken, mean=[MB])
    assert finish(c) == ([] if how == "drop" else [WRONG]) + [MB]


# ── 처리 규칙 9: 끝내기 ──
def test_ending_in_each_state():
    """세던 말과 되짚던 말은 가고, 고치던 말과 사람을 기다리던 말과 알아듣던 말은 안 간다."""
    def at(c, n):
        c.act("end")
        assert c.f.rows[2]["way"] in ("hold", "fixing", "over") and [d for d in c.f.did if d[0] == "call-close"]
        return finish(c, n), c.f.rows[2]["way"]
    assert at(handed(again=False), 6) == ([WRONG], "sent")                       # 센다
    assert at(handed(again=False, wait=0), 6) == ([WRONG], "sent")               # 되짚는다
    c = handed(again=False)
    c.ev("voice", on=True)
    c.ev("part", text="그")
    assert at(c, 6) == ([WRONG], "sent") and c.bubbles()[-1] == "over"           # 그사이 말한다
    c = handed(again=False)
    c.act("edit", line=2)
    assert at(c, 100) == ([], "fixing") and not c.r.over
    c.act("edit", line=2)
    assert finish(c, 100) == [] and not c.r.over and finish(c, 30) == [] and c.r.over and c.f.rows[2]["way"] == "over"
    c = Call()
    c.hear(A)
    c.talk("네.", hand=True, mean=[])
    assert at(c, 9) == ([], "over") and c.r.over                                 # 뜻만 다시 묻는다
    c = Call()
    c.hear(A)
    c.talk("네.", hand=True, mean=[])
    c.talk(mean=[])
    assert at(c, 9) == ([], "over")                                              # 사람을 기다린다
    c = Call()
    c.hear(A)
    assert at(c, 9) == ([], "over") and c.f.rows[2]["hand"] == "dropped"         # 알아듣는다


@pytest.mark.parametrize("act, out", [("shut", [WRONG]), ("give", [WRONG]), ("write", [MA]), ("drop", [])])
def test_the_buttons_work_after_the_end_while_the_room_lives(act, out):
    """약속 4 — 끝난 통화도 방이 사는 동안 누름을 받는다."""
    c = handed(again=False)
    c.act("end")
    assert c.act("edit", line=2)["ok"]
    c.pass_(20)
    assert not sent(c)
    assert c.act(act, line=2, text=MA)["ok"]
    assert finish(c, 6) == out and c.r.over
    assert not c.act("edit", line=2)["ok"]                       # 이미 간 말을 멈췄다고 그리지 않는다


def test_the_exact_text_after_the_end_is_waited_for_twenty_seconds():
    """처리 규칙 9 — 끝난 뒤에는 20초까지 기다리고, 달라졌으면 새로 세지 않고 고친 뜻으로 맡긴다."""
    c = handed()
    c.act("end")
    assert c.did("again-close") and not c.did("judge-close")
    c.pass_(20)
    assert not sent(c)
    c.exact(A)
    c.judged("diff", RIGHT)
    assert sent(c) == [MA] and c.r.over and c.did("judge-close") and c.f.rows[2]["mean"] == [RIGHT]
    c = handed()
    c.act("end")
    assert finish(c, 27) == [WRONG]
    c = handed()
    c.act("end")
    c.exact("음")
    c.judged("lost")
    assert not finish(c) and c.f.rows[2]["way"] == "over"        # 의심스러운 뜻은 안 간다


@pytest.mark.parametrize("leave", [False, True])
def test_the_sound_asked_for_is_taken_before_the_engine_is_let_go(leave):
    """엔진은 통화가 끝나면 소리를 버린다. 청한 소리가 아직이면 받고 닫되, 다음 통화가 곧 열리는 자리(옮기기)에서는 안 기다린다."""
    c = Call(again=True)
    c.f.sound = None
    c.hear(A)
    c.talk("네, 할게요.", hand=True, mean=[MA])
    if leave:
        c.r._post("leave", "moved", "", queue.SimpleQueue())
        c.r.pump()
        assert c.did("close") and c.ends and finish(c, 7) == [MA]
        return
    c.act("end")
    assert not c.did("close") and not c.ends and c.why() == ["user"]
    c.ev("pcm", u=[1])                                           # 빈 소리다
    assert c.did("close") and c.ends == [c.r] and finish(c, 7) == [MA]


# ── 통화를 붙드나 ──
def test_a_held_request_does_not_keep_the_call_open():
    """구현자 몫 — `held` 는 말이 없을 때 끝내는 셈에서 뺀다."""
    c = Call()
    c.hear(A)
    c.talk("네.", hand=True, mean=[])
    c.talk(mean=[])
    c.pass_(330)
    assert c.why() == ["idle"] and c.f.rows[2]["way"] == "over"


def test_another_device_gets_the_seconds_that_are_left():
    """약속 4 덧붙임 3 — 이어받거나 다시 붙은 화면에는 남은 초가 간다. 옛 상태는 안 늘어놓는다."""
    c = handed(again=False)
    c.pass_(2)
    assert [i["due_ms"] for i in replay(c) if i["t"] == "turn"] == [3000]
    box = queue.SimpleQueue()
    c.r._post("take", "PC", box)
    c.r.pump()
    new = box.get_nowait()["call"]
    c.r._post("link", new, 1)
    got = [i for i in replay(c, new) if i["t"] == "turn"]
    assert [(i["s"], i["due_ms"]) for i in got] == [("hold", 3000)] and "_due" not in got[0]
    c.act("edit", line=2)
    assert not finish(c)
    c.act("shut", line=2)
    assert finish(c, 6) == [WRONG]


def test_a_held_send_now_with_no_words_holds_it_back():
    """사람이 「지금 보내기」 로 말했다고 알려 준 말을 못 들었다. 판단 23 과 같다."""
    c = handed(again=False)
    c.act("send", seq=0)
    c.pass_(2)
    c.ev("none", quiet=False)
    assert c.now()["s"] == "held" and c.now()["sub"] == "missed" and not finish(c)


def test_words_whose_end_was_lost_do_not_block_the_waiting_request_forever():
    c = handed(again=False)
    c.ev("voice", on=True)
    c.ev("part", text="그리고")
    c.ev("voice", on=False)
    c.pass_(5)
    assert c.turns(4)[-1] == "catch"
    c.pass_(9)
    assert c.now(4)["s"] == "unclear" and c.now(2)["s"] == "held"


# ── 말 「취소」 ──
def test_the_cancel_words_stand_as_their_own_turn():
    """처리 규칙 14 — 앞 말풍선은 `drop`, 취소라는 말은 `cancel` 이다. 거둘 것이 없으면 보통 말이다."""
    c = handed(again=False)
    c.hear("취소해")
    assert c.bubbles() == ["drop", "cancel"] and c.f.rows[4]["way"] == "cancel" and c.f.rows[4]["hand"] == ""
    c.pass_(4)
    c.hear("취소해")
    assert c.f.asks[-1][0] == "취소해"


def test_cancel_after_joined_words_leaves_them_apart():
    c = Call()
    c.hear("운영에 배포해 줘")
    c.hear("취소해")
    assert c.bubbles() == ["drop", "cancel"]


# ── 되는대로 섞는다 ──
OVER = {"answer", "card", "unclear", "noans", "sent", "fail", "drop", "keep", "swap", "over", "cancel", "swapsent"}


class Storm:
    """사건을 되는대로 넣고 그때마다 지켜야 할 것을 본다. 통화 담당은 청받은 대로(아직 안 맡긴 뜻도 함께) 뜻을 적는다."""

    def __init__(self, seed):
        self.x = random.Random(seed)
        self.c = c = Call(again=self.x.random() < 0.8, hint=self.x.random() < 0.3, **({"call.barge": "tap"} if self.x.random() < 0.25 else {}))
        c.f.secs, self.n, self.asked, self.eared, self.judged = self.x.choice([0.4, 1.5, 3.0]), 0, 1, 0, 0
        self.gone, self.went, self.over, self.bad = set(), set(), set(), []         # 어긴 것. 방이 예외를 삼키니 적어 두고 밖에서 본다
        put, hand = c.r.desk.put, c.r.desk.room.hand_turn
        count, sent, finish, stop = c.r.desk._count, c.r.desk.sent, c.r._finish, c.r._stop
        self.heard, self.read = {}, set()

        def put_(t, s, sub=""):
            if s == "drop":
                self.gone |= set(t.words())
            if t.s in OVER - {"sent"} and t.s != s:
                self.bad.append(f"끝난 말이 되살아났다 {t.s} → {s}")
            put(t, s, sub)

        def sent_(t, mid, why, ok, now):
            self.went |= set(t.words()) if ok else set()
            sent(t, mid, why, ok, now)

        def finish_(a, now):
            if a.owner():
                self.heard[a.owner()] = json.dumps(a.owner().mean)
            finish(a, now)

        def stop_(a, now):
            stop(a, now)
            if a.owner() and a.done and a.out and a.line.heard >= len(a.text()):
                self.heard[a.owner()] = json.dumps(a.owner().mean)

        def count_(t, now):
            shown = [i for i in c.log if i["t"] == "turn" and i["line"] == t.line.no]
            if not c.r.desk.ended and not (shown and shown[-1]["mean"] == t.mean):
                self.bad.append("안 보인 뜻을 센다")
            # 글자를 고쳤으면 고친 뜻을, 아니면 되짚는 말을 끝까지 들었어야 한다. 「멈춤」을 누르거나 판을 닫은 것은 화면에서 읽은 것이다
            if not c.r.desk.ended and t not in self.read and self.heard.get(t) not in ([json.dumps(t.mean)] if t.fixed else [json.dumps(t.mean), "[]"]):
                self.bad.append("다 안 들려준 뜻을 센다")
            count(t, now)

        def hand_(t, text, lines, swap):
            if self.gone & set(text.split("\n")):
                self.bad.append("거둔 일이 갔다")
            if self.went & set(text.split("\n")) and not swap and not self.by_hand:
                self.bad.append("같은 일이 두 번 갔다")
            if t.of in self.over and not self.by_hand:
                self.bad.append("사람이 고쳐 적거나 멈춘 글을 기계가 덮었다")
            if t.of and self.by_hand:
                self.over.add(t.of)
            if not (t.mean or self.by_hand):
                self.bad.append("뜻이 없는데 저절로 갔다")
            hand(t, text, lines, swap)
        c.r._finish, c.r._stop = finish_, stop_
        c.r.desk.put, c.r.desk._count, c.r.desk.sent, c.r.hand_turn = put_, count_, sent_, hand_
        self.by_hand = False

    def word(self):
        self.n += 1
        return f"일 {self.n} 을 해 줘"

    def step_to(self, do):
        """그 일이 있을 때까지 뽑는 대신 바로 한다."""
        f, c = self.c.f, self.c
        if do == "exact":
            c.exact("늦게 온 정확한 글", n=self.eared)
            self.eared += 1
        elif self.judged < len(f.judges):
            self.judged = len(f.judges)
            c.judged("diff", *[{"t": r["t"] + " 고침", "was": r["t"], "k": r["k"]} for r in f.judges[-1][0]])

    def step(self):
        c, x, f = self.c, self.x, self.c.f
        line = x.choice([ln.no for t in c.r.turns for ln in t.lines] or [1])
        if c.p and x.random() < 0.5:
            line = c.p.line.no
        do = x.choice(["exact", "judge", "judge", "hear", "hear", "talk", "talk", "talk", "talk", "exact", "judge", "drop", "give", "edit", "shut", "write", "voice", "part", "pass", "pass", "pass",
                       "stop", "mute", "take", "none", "fail", "poll", "gone", "cancel", "slow", "snatch", "snatch", "late", "late", "end"])
        if do == "end" and x.random() < 0.9 or do == "gone" and x.random() < 0.7:
            return
        if do in ("hear", "voice", "part", "none", "gone", "cancel", "snatch") and c.r.ended:
            return
        if do == "hear":
            c.hear(self.word(), early=x.random() < 0.5)
        elif do == "snatch" and c.p:        # 뒷말의 대답을 짓는 동안 앞말을 거두거나 맡긴다
            c.hear(self.word())
            if x.random() < 0.4:
                c.talk("먼저 한마디.", done=False)
            self.by_hand = True
            c.act(x.choice(["drop", "give"]), line=line)
            self.by_hand = False
        elif do == "late" and c.p and c.p.ear == "wait" and self.eared < len(f.ears):      # 맡긴 뒤에야 정확한 글이 온다
            self.eared = len(f.ears) - 1
            c.pass_(14)
            self.step_to("exact")
            self.step_to("judge")
            c.pass_(1)
            if c.p and x.random() < 0.4:
                c.act("drop", line=c.p.line.no)
            elif c.p and c.p.of and x.random() < 0.6:       # 고친 뜻이 서 있는데 앞말을 손으로 고쳐 적는다
                self.by_hand, self.n = True, self.n + 1
                c.act("write", line=c.p.of.line.no, text=f"손으로 적은 뜻 {self.n}")
                self.by_hand = False
        elif do == "cancel":
            c.hear("취소해")
        elif do == "talk" and self.asked < len(f.asks):
            if x.random() < 0.8:        # 대개는 지금 물음에 답한다. 가끔 버린 물음의 답이 뒤늦게 온다
                self.asked = len(f.asks) - 1
            if x.random() < 0.3:
                c.talk("먼저 한마디.", n=self.asked, done=False)
                return
            q, *_s, look = f.asks[self.asked]
            only = q.startswith("(콘솔")
            if look and x.random() < 0.3:       # 찾아보고, 가끔은 그사이 시간이 가거나 사람이 말한다
                c.look(x.choice(["issues", "find"]), n=self.asked)
                if x.random() < 0.5:
                    return c.pass_(x.choice([0.5, 3, 8]))
            kind = x.choice(["hand", "hand", "hand", "answer", "lost", "err", "bare", "pick"])
            mean = [*json.loads(self.waits[self.asked]), f"뜻{self.asked} " + q.split("\n")[-1][:40]] if kind == "hand" else [("정한다", "pick")] if kind == "pick" else []
            c.talk(*(["네."] if x.random() < 0.9 else []), n=self.asked, hand=kind in ("hand", "bare", "pick") and not only, lost=kind == "lost",
                   err=x.choice(["timeout", "look"]) if kind == "err" else "", mean=mean)
            self.asked += 1
        elif do == "exact" and self.eared < len(f.ears):
            c.exact(x.choice([None, "정확한 글", "정확한 글", "정확한 글"]), n=self.eared)
            self.eared += 1
        elif do == "judge" and self.judged < len(f.judges):
            rows = f.judges[self.judged][0]
            c.judged(x.choice(["same", "diff", "diff", "lost", "none"]), *[{"t": r["t"] + " 고침", "was": r["t"], "k": r["k"]} for r in rows], n=self.judged)
            self.judged += 1
        elif do in ("drop", "give", "edit", "shut", "write"):
            if do == "shut" and c.p:
                self.read.add(c.p)
            self.by_hand, self.n = do in ("give", "write"), self.n + 1
            c.act(do, line=line, text=f"손으로 적은 뜻 {self.n}")
            self.by_hand = False
        elif do == "voice":
            c.ev("voice", on=x.random() < 0.5)
        elif do == "part":
            c.ev("part", text="끝을 잃을 말")
        elif do == "none":
            c.r.cutting = True
            c.ev("none", quiet=x.random() < 0.5)
        elif do == "pass":
            c.pass_(x.choice([0.5, 2, 6, 12, 40 if x.random() < 0.3 else 1]))
        elif do == "stop":
            self.read |= {c.r.ans.owner()} if c.r.ans else set()
            c.act("stop")
        elif do == "mute":
            c.act(x.choice(["mute", "unmute"]), paused=x.random() < 0.3)
        elif do == "take" and not c.r.ended:
            c.r._post("take", "PC", queue.SimpleQueue())
            c.r.pump()
            c.r._post("link", c.r.cid, 1)
            c.r.pump()
        elif do == "fail":
            f.reply = x.choice([{"state": "failed", "mid": "", "why": "못 감"}, {"state": "sent", "mid": f"m{self.n}", "why": ""}])
        elif do == "poll":
            went = [t for t in c.r.turns if t.mid]
            if went and x.random() < 0.4:
                self.over |= {t for t in went if t.mid == went[-1].mid}
                f.polls.append({"halted": [went[-1].mid]})
                c.pass_(2)
            else:
                f.polls.append({"done": "끝"} if x.random() < 0.3 else {"cards": ["카드"]})
        elif do == "gone":
            c.ev("gone", why="")
            if not c.r.ended:
                c.ev("ready")
        elif do == "slow":
            self.slow(not c.lanes.held)
        elif do == "end":
            c.act("end")

    def slow(self, on):
        """기록과 넘기기가 늦는다. 그동안 누른 것과 온 글이 넘기는 중인 말에 닿는다."""
        jobs, c = self.c.lanes.jobs, self.c
        c.lanes.held = {"db"} if on else set()
        while not on and jobs:
            jobs.pop(0)()
        c.r.pump()

    def check(self):
        r = self.c.r
        waits = [t for t in r.turns if t.s in ("hold", "talkover", "fixing", "held")]
        assert waits == ([r.desk.pend] if r.desk.pend else []), "기다리는 말이 둘이다"
        assert not self.bad, self.bad
        shown, a = [i["what"] for i in self.c.log if i["t"] == "look"], r.ans
        assert (shown or [""])[-1] == (a.look if a is not None and a.out else ""), "화면의 찾아보는 중이 내보내는 대답과 어긋났다"

    def run(self):
        c = self.c
        self.waits = {}
        sheet = c.f.sheet

        def sheet_(lines, name="", missed=0, pending=(), wait=""):
            self.waits[len(c.f.asks)] = json.dumps(list(pending), ensure_ascii=False)
            return sheet(lines, name, missed, pending, wait)
        c.f.sheet = sheet_
        for _ in range(60):
            self.step()
            self.check()
        self.slow(False)
        if not c.r.ended:
            c.ev("voice", on=False)
        for _ in range(12):             # 앞 담당은 늦어도 8초 안에 끝을 알린다. 맡긴 직후 고친 뜻이 막 섰으면 그것까지 간다
            while self.asked < len(c.f.asks):
                c.talk(n=self.asked, err="timeout")
                self.asked += 1
            c.pass_(20)
            self.check()
        assert not [t for t in c.r.turns if t.s in ("catch", "going")], "정하는 중으로 남았다"
        assert c.p is None or c.p.s in ("held", "fixing"), f"영영 기다린다: {c.p.s}"
        c.act("end")
        c.alive = False
        c.pass_(200)
        assert c.r.over and not c.r.backs
        assert {t.s for t in c.r.turns} <= OVER, [t.s for t in c.r.turns]
        assert not [row for row in c.f.rows.values() if row["hand"] in ("undecided", "hold", "held")]
        return c


def test_random_calls_keep_the_promises(capsys):
    """기다리는 말은 하나, 거둔 일은 안 간다, 안 보이거나 다 안 들려준 뜻은 안 센다, 통화가 끝나면 모든 차례가 끝난 상태다."""
    ways = {}
    for seed in range(int(os.environ.get("STORM", "400"))):
        try:
            c = Storm(seed).run()
        except AssertionError as e:
            raise AssertionError(f"씨앗 {seed}: {e}") from e
        for t in c.r.turns:
            ways[t.s] = ways.get(t.s, 0) + 1
    err = capsys.readouterr().err
    assert "에서" not in err and "실패" not in err, err[:600]          # 방이 삼킨 예외도 진 것이다
    assert set(ways) == OVER, OVER - set(ways)                      # 모든 끝을 밟았다


@pytest.mark.parametrize("kw, s, said", [({}, "noans", call_room.SORRY), ({"lost": True}, "unclear", call_room.UNCLEAR), ({"mean": [("하나로 정하려 한다", "pick")]}, "card", call_room.ON_CARD),
                                         ({"hand": True, "mean": [MA]}, "hold", f"네, 이렇게 할게요. {MA}.")], ids=["빈 답", "모름", "결정 답", "뜻만"])
def test_an_answer_without_a_word_still_says_something(kw, s, said):
    """약속 1 에 덧붙임 — 드물게 소리 낼 말 없이 끝난다. 뜻도 넘김도 없으면 대답을 못 한 것이다."""
    c = Call()
    c.hear(A)
    c.talk(**kw)
    assert c.now()["s"] == s and c.said()[-1] == said


def test_a_mark_without_a_word_or_a_meaning_is_told_once_the_meaning_comes():
    """되짚은 말이 없었으니 뜻이 온 뒤에 소리로 말하고 센다."""
    c = Call()
    c.hear(A)
    c.talk(hand=True, mean=[])
    c.pass_(1)
    c.talk(mean=[MA])
    c.pass_(5)
    assert c.said()[-4:] == [call_room.WAIT_A_BIT, call_hold.SAID[0], f"{MA}.", call_hold.SAID[1]] and not sent(c)
    assert finish(c) == [MA]


def test_the_sheet_marks_waiting_meanings_the_way_the_front_agent_looks_for_them(conn):
    """앞 담당은 이 글자를 보고 「합쳐 적으라」 를 한 번 더 단다. 다르면 앞 부탁이 빠진다."""
    iid = new_issue(conn, "가")
    got = call_brief.sheet(conn, iid, lines=[], agents=None, registry=[], pending=(MA, MB))
    assert f"{call_room.call_mean.PEND}{MA} / {MB}" in got and call_brain.PEND_TAIL in call_brain.Brain("haiku")._message(got, B, False)
    assert call_room.call_mean.PEND not in call_brief.sheet(conn, iid, lines=[], agents=None, registry=[])


def test_the_real_front_agent_understands_the_second_ask():
    """뜻만 다시 묻는 글이 앞 담당의 약속과 맞나."""
    b = call_brain.Brain("haiku", spawn=lambda *_a, **_k: None)
    assert call_brain.ONLY_TAIL in b._message("장", call_room.call_mean.ONLY.format(q="{글}"), False)


