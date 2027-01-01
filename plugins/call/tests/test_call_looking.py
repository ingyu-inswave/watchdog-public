"""찾아보는 동안의 방(이슈 #20871, 설계 `2027-01-01-voice-call-20871-argo-design.md` 4.3 의 표)과, 모델을 안 거치는 말의 낱말(4.7)."""
import ast
import json
import os
import queue
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_engine  # noqa: E402
import call_room  # noqa: E402
from test_call_room import Call, Q, held, ogg  # noqa: E402

OPEN = ["잠깐만요,", "볼게요."]


def looking(name="issues", wait=2.5, **kw):
    """말없이 도구부터 불러 방이 「볼게요」를 말했고, `wait` 초가 지났다."""
    c = Call(**kw)
    c.log.clear()
    c.hear(Q)
    c.look(name)
    for i in range(2 if wait >= 2 else 0):      # 화면이 문장마다 다 틀었다고 알린다
        c.pass_(1)
        c.act("heard", line=last_say(c)["line"], i=i)
        wait -= 1
    c.pass_(wait)
    return c


def looks(c):
    return [i["what"] for i in c.log if i["t"] == "look"]


def steps(c):
    """자리와 찾는 것과 문장이 나간 차례."""
    return [i["s"] if i["t"] == "state" else i["text"] if i["t"] == "say" else f"[{i['what']}]" for i in c.log if i["t"] in ("state", "say", "look")]


def last_say(c):
    return [i for i in c.out("say") if i["text"]][-1]


# ── 찾는 것을 알린다 ──
def test_a_silent_lookup_says_so_first_and_the_line_goes_on_and_off():
    c = looking()
    c.talk("네 건 있어요.")
    c.pass_(4)
    assert steps(c) == ["think", *OPEN[:1], "[이슈 목록]", "speak", OPEN[1], "think", "네 건 있어요.", "[]", "speak", "listen"]
    on = next(i for i in c.log if i["t"] == "look")
    assert (on["tone"], on["gone_ms"]) == ("drop", 0) and c.now()["s"] == "answer"


def test_the_opener_is_made_ahead():
    assert call_room.OPENER == tuple(OPEN) and set(OPEN) <= set(call_engine.HEADS)


def test_its_own_opener_is_enough():
    c = Call()
    c.hear(Q)
    c.talk(*OPEN, done=False)
    c.look("queue")
    assert c.said()[1:] == OPEN and looks(c) == ["머지 줄"]


def test_think_comes_with_the_heard_news_not_later():
    """대기음은 `think` 부터 센다. 늦게 보내면 그만큼 조용하다."""
    c = looking(wait=0)
    line = last_say(c)["line"]
    c.act("heard", line=line, i=0)
    assert c.r.s == "speak"
    c.act("heard", line=line, i=1)
    assert c.r.s == "think" and looks(c) == ["이슈 목록"]


def test_a_second_tool_changes_what_but_not_since_when():
    c = looking()
    c.look("issues")
    c.look("find")
    c.pass_(1)
    assert looks(c) == ["이슈 목록", "지난 기록"] and c.said()[1:] == OPEN and c.r.s == "think"
    assert len(c.out("look")) == 1, "내려가는 줄은 마지막 것만 쥔다"
    assert c.r._fresh(c.out("look")[0])["gone_ms"] == 3500, "처음 찾기 시작한 때부터다"


def test_it_is_still_looking_until_the_next_sentence_has_a_sound():
    c = looking()
    c.f.auto = False
    c.talk("네 건 있어요.")
    c.pass_(1)
    assert c.r.s == "think" and looks(c) == ["이슈 목록"]
    c.f.on(c.f.last, ogg(1))
    c.r.pump()
    assert c.r.s == "speak" and looks(c) == ["이슈 목록", ""]


def test_nothing_is_said_to_be_looked_up_before_the_opener_sounds():
    """앞말의 소리를 만드는 동안 줄이 먼저 가면 대기음이 앞말보다 먼저 난다."""
    c = Call()
    c.f.auto = False
    c.hear(Q)
    c.look()
    c.pass_(1)
    assert looks(c) == [] and c.r.s == "think"
    c.f.on({**c.f.last, "i": 0}, ogg(1))
    c.r.pump()
    assert looks(c) == ["이슈 목록"] and c.r.s == "speak"


def test_a_hidden_screen_has_not_heard_the_opener():
    c = looking(wait=0)
    c.alive = False
    c.act("mute", paused=True)
    c.pass_(5)
    assert c.r.s == "speak"
    c.act("unmute")
    assert c.r.s == "speak"
    c.pass_(2.5)
    assert c.r.s == "think"


def test_the_job_being_waited_for_is_left_alone():
    """맡긴 일의 상태와 세던 때는 찾는 동안에도 그대로다."""
    c = held()
    c.pass_(15)
    assert c.r.n_hand == 1 and c.r.w["k"] == "work"
    c.hear(Q)
    n, since = len([i for i in c.log if i["t"] == "wait"]), c.r._since()
    c.look()
    c.pass_(4)
    assert c.r.s == "think" and c.r.w["k"] == "work" and c.r._since() == since and len([i for i in c.log if i["t"] == "wait"]) == n


# ── 찾은 뒤 문장 없이 끝났다 ──
@pytest.mark.parametrize("kw, s, said", [
    ({"hand": True, "mean": ["시험을 돌린다"]}, "hold", "네, 이렇게 할게요. 시험을 돌린다."), ({"lost": True}, "unclear", call_room.UNCLEAR),
    ({"mean": [("하나로 정하려 한다", "pick")]}, "card", call_room.ON_CARD)], ids=["넘김만", "모름", "결정 답"])
def test_no_sentence_after_the_lookup_is_an_answer_without_words(kw, s, said):
    c = looking()
    c.talk(**kw)
    assert c.said()[1:] == [*OPEN, said] and c.now()["s"] == s and looks(c)[-1] == ""


@pytest.mark.parametrize("err", ["dead", "timeout", "model", ""])
def test_dying_in_a_lookup_says_it_got_stuck(err):
    c = looking()
    c.talk(err=err)
    assert c.said()[1:] == [*OPEN, *call_room.STUCK] and c.now()["s"] == "noans"


def test_dying_without_a_lookup_keeps_its_own_words():
    c = Call()
    c.hear(Q)
    c.talk(err="dead")
    assert c.said()[1:] == [call_room.SORRY]


@pytest.mark.parametrize("err, s", [("look", ["hold", "answer"]), ("dead", ["held", "noans"])])
def test_running_out_of_time_is_an_answer_and_the_waiting_request_keeps_counting(err, s):
    c = held()
    c.pass_(3.5)
    c.hear(Q)
    c.look()
    c.talk("더 볼게요.", done=False)
    c.look("find")
    c.talk(err=err)
    assert c.said()[-2:] == list(call_room.SLOW_LOOK if err == "look" else call_room.STUCK)
    c.pass_(7.5)
    assert c.bubbles() == s
    c.pass_(6)
    assert bool(c.did("hand")) == (err == "look")


def test_the_time_limit_is_said_even_after_a_sentence():
    """네 번째 도구는 세 번째 뒤의 문장이 나간 다음에도 온다."""
    c = looking()
    c.talk("하나 더 볼게요.", err="look")
    assert c.said()[-2:] == list(call_room.SLOW_LOOK) and c.now()["s"] == "answer"


# ── 찾는 중에 사람이 말한다 ──
BOTH = f"{Q} 머지 줄도 봐 줘"


@pytest.mark.parametrize("early", [False, True])
@pytest.mark.parametrize("barge", ["voice", "tap"])
def test_words_during_a_lookup_are_asked_together_with_the_first_question(barge, early):
    """「볼게요」만 들었지 답은 못 들었다. 첫 소리 앞에 이어 한 말과 같다 — 앞 물음을 버리면 「응」 한마디에 물은 것이 통째로 사라진다."""
    c = looking(**{"call.barge": barge})
    first, n = c.now()["line"], len(c.f.asks)
    c.hear("머지 줄도 봐 줘", early=early)
    assert looks(c) == ["이슈 목록", ""] and c.out("hush")[-1]["heard"] == len(" ".join(OPEN))
    assert len(c.f.asks) == n + 1 and c.f.asks[-1][0] == BOTH and c.r.tail is None
    c.look("find", n=-2)
    c.talk("늦은 답이에요.", n=-2)
    assert looks(c) == ["이슈 목록", ""] and "늦은 답이에요." not in c.said()
    c.talk("네 건이고, 머지 줄은 비었어요.")
    c.pass_(4)
    assert c.now()["lines"][0] == first and c.bubbles() == ["answer"]


def test_words_before_the_found_answer_sounds_keep_the_question():
    """찾은 답이 다 왔어도 그 소리가 안 나갔으면 아직 못 들은 답이다."""
    c = looking()
    c.f.auto = False
    c.talk("네 건 있어요.")
    c.f.auto = True
    c.hear("머지 줄도 봐 줘", early=False)
    assert c.f.asks[-1][0] == BOTH and "네 건 있어요." not in c.said()


@pytest.mark.parametrize("found", [True, False])
def test_stopping_the_opener_lets_the_waiting_request_go(found):
    """「볼게요」가 나는 동안 「멈춤」을 누른다. 그 물음만 그만두는 것이지, 앞서 「할게요」라고 들은 부탁을 세우는 것이 아니다."""
    c = held()
    c.pass_(3.5)
    c.hear(Q)
    c.look()
    assert c.r.s == "speak"
    c.act("stop")
    if found:
        c.talk("네 건 있어요.")
    assert "네 건 있어요." not in c.said() and looks(c)[-1:] == [""]
    c.pass_(8)
    assert c.bubbles() == ["sent", "answer"] and len(c.did("hand")) == 1


def test_taking_back_during_a_lookup_takes_the_newest_words():
    """「취소해」는 가장 새 말부터다 — 찾던 물음을 거두고, 앞서 맡긴 부탁은 그대로 간다."""
    c = held()
    c.pass_(3.5)
    c.hear(Q)
    c.look()
    c.pass_(2.5)
    c.hear("취소해")
    c.pass_(10)
    assert call_room.CANCELED[0] in c.said() and c.bubbles() == ["sent", "drop", "cancel"] and len(c.did("hand")) == 1


def test_a_cut_lookup_that_runs_out_of_time_says_nothing():
    c = looking()
    c.hear("머지 줄도 봐 줘", early=False)
    c.talk(err="look", n=-2)
    assert c.said()[1:] == OPEN and c.f.asks[-1][0] == BOTH and "swap" not in c.bubbles()


def test_tap_still_lets_the_opener_finish_then_takes_the_words():
    """「눌러야 멎는다」 — 나는 소리는 안 끊는다. 그사이 한 말은 찾는 것이 끝날 때가 아니라 그 소리가 끝날 때 받는다."""
    c = looking(wait=0.5, **{"call.barge": "tap"})
    n = len(c.f.asks)
    c.hear("머지 줄도 봐 줘", early=False)
    assert not c.out("hush") and c.r.waiting is not None
    c.pass_(1.0)
    assert not c.out("hush")
    c.pass_(3.0)
    assert c.out("hush") and c.r.waiting is None and len(c.f.asks) == n + 1 and c.f.asks[-1][0] == BOTH


def test_tap_cuts_a_lookup_with_the_first_word():
    """말이 끝나기를 기다리면 그사이 찾은 답이 사람 말 위로 나온다."""
    c = looking(**{"call.barge": "tap"})
    c.ev("voice", on=True)
    c.ev("part", text="머지 줄도")
    assert c.out("hush") and c.r.ans is None and c.r.s == "listen"


def test_tap_does_not_cut_the_answer_that_follows():
    c = looking(**{"call.barge": "tap"})
    c.talk("네 건 있어요.", done=False)
    c.hear("그리고", early=False)
    assert not c.out("hush") and c.r.waiting is not None


def test_a_sound_without_words_during_a_lookup_is_told():
    c = looking()
    c.ev("miss", secs=1.5, over=20)
    assert c.out("miss")
    c.talk("네 건 있어요.", done=False)
    c.ev("miss", secs=1.5, over=20)
    assert len(c.out("miss")) == 1, "대답하는 중의 소리는 되울림이나 맞장구다"


# ── 미리 지은 대답 ──
def test_an_early_answer_shows_its_lookup_only_once_it_is_the_answer():
    c = Call()
    c.ev("voice", on=True)
    c.ev("part", text=Q)
    c.ev("early", text=Q)
    c.look()
    assert c.did("say") == OPEN[:1] and looks(c) == [] and c.said() == ["듣고 있어요."], "첫 문장의 소리는 미리 만든다"
    c.pass_(1)
    c.ev("voice", on=False)
    c.ev("end", text=Q)
    assert c.said()[1:] == OPEN and looks(c) == ["이슈 목록"] and len(c.f.asks) == 2
    assert c.r._fresh(c.out("look")[0])["gone_ms"] == 0, "사람이 기다린 것은 내보낼 때부터다"
    c.pass_(2.5)
    assert c.r.s == "think"


def test_a_dropped_early_lookup_leaves_nothing():
    c = Call()
    c.ev("part", text=Q)
    c.ev("early", text=Q)
    c.ev("resume")
    c.look()
    c.talk(err="look")
    assert looks(c) == [] and c.said() == ["듣고 있어요."] and c.did("say") == []


# ── 그 밖의 대답과 기기 ──
def test_moving_to_another_device_carries_the_lookup():
    c = looking()
    box = queue.SimpleQueue()
    c.r._post("take", "데스크톱", box)
    c.r.pump()
    cid = box.get_nowait()["call"]
    got = [json.loads(x) for _, x in zip(range(9), c.r.down(cid, 0))]
    look = [i for i in got if i["t"] == "look"]
    assert [(i["what"], i["gone_ms"]) for i in look] == [("이슈 목록", 2500)] and [i["s"] for i in got if i["t"] == "state"] == ["think"]
    c.r._post("link", cid, 1)
    c.talk("네 건 있어요.")
    assert [i["what"] for i in c.out("look")] == [""]


def test_a_result_that_looked_up_is_closed_without_an_apology():
    """도구를 막아 두었지만 모델은 어길 수 있다. 하던 말은 마저 들려주고 끝낸다."""
    c = Call()
    c.f.polls = [{"done": "시험이 초록입니다"}]
    c.pass_(5)
    c.talk("시험이 다 통과했어요.", done=False)
    c.look()
    c.talk(err="look")
    assert c.said()[1:] == ["시험이 다 통과했어요."] and looks(c)[-1] == "" and c.r.ans is not None
    c.pass_(4)
    assert c.r.s == "listen"


def test_a_result_whose_sound_comes_late_is_not_shown_as_looking():
    """도구를 부른 뒤 말없이 끝났다. 늦게 온 마지막 소리에 「찾아보는 중」이 서면 안 된다."""
    c = Call()
    c.f.polls = [{"done": "시험이 초록입니다"}]
    c.pass_(5)
    c.f.auto = False
    c.talk("시험이 다 통과했어요.", done=False)
    c.look()
    c.talk()
    c.f.on(c.f.last, ogg(1))
    c.r.pump()
    assert c.said()[1:] == ["시험이 다 통과했어요."] and not any(looks(c))


def test_the_end_of_the_call_ends_the_lookup():
    c = looking()
    c.act("end")
    assert looks(c) == ["이슈 목록", ""] and c.why() == ["user"]


ENDINGS = {
    "다음 문장": lambda c: c.talk("네 건 있어요.", done=False), "문장과 끝": lambda c: c.talk("네 건 있어요."), "문장 없이 끝": lambda c: c.talk(hand=True, mean=["시험을 돌린다"]),
    "모름": lambda c: c.talk(lost=True), "빈 답": lambda c: c.talk(), "너무 오래": lambda c: c.talk(err="look"), "죽음": lambda c: c.talk(err="dead"),
    "소식 끊김": lambda c: c.talk(err="timeout"), "말로 끊기": lambda c: c.hear("머지 줄도 봐 줘"), "멈춤": lambda c: c.act("stop"), "취소": lambda c: c.hear("취소해"),
    "글로 고침": lambda c: c.act("write", line=c.now()["line"], text="시험을 돌린다"), "통화 끝": lambda c: c.act("end"), "이슈 닫힘": lambda c: (c.f.polls.append({"closed": True}), c.pass_(3)),
    "엔진이 멎음": lambda c: (c.ev("gone", why=""), c.ev("gone", why="")), "연결 끊김": lambda c: (setattr(c, "alive", False), c.r._post("link", c.r.cid, -1), c.pass_(40))}


@pytest.mark.parametrize("way", ENDINGS)
def test_every_way_a_lookup_ends_tells_the_screen(way):
    """화면은 끝났다는 줄이 올 때까지 찾는 것을 쥔다. 하나라도 빠지면 다음 물음에 옛 것이 서고 대기음이 난다."""
    c = looking()
    assert looks(c) == ["이슈 목록"]
    ENDINGS[way](c)
    c.pass_(1)
    assert looks(c) == ["이슈 목록", ""]


def test_a_made_up_tool_name_is_shown_in_plain_words():
    c = looking("shell_exec")
    assert looks(c) == ["기록"]


# ── 모델을 안 거치는 말 ──
def spoken(name):
    """그 파일이 내는 글자 — 설명 글은 뺀다."""
    with open(os.path.join(_PLUGIN, name + ".py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


@pytest.mark.parametrize("name", ["call_room", "call_hold", "call_wait", "plugin"])
def test_no_fixed_words_of_a_messenger(name):
    got = spoken(name)
    assert len(got) > 20
    bad = [t for t in got if t != "세션" and any(w in t for w in ("세션", "전할게요", "전했어요", "대요", "래요", "맡길게요", "전달 중"))]      # 낱말 하나뿐인 것은 못 보낸 까닭을 거르는 잣대다
    assert not bad
