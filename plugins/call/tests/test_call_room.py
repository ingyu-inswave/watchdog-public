"""통화 방(이슈 #20871, 설계 4.3~4.9) — 가짜 시계, 가짜 엔진과 앞 담당으로 상태 기계의 줄마다 잰다. 스레드는 마지막 시험 하나만 쓴다."""
import json
import os
import queue
import sqlite3
import struct
import sys
import threading

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_room  # noqa: E402


def ogg(secs):
    return b"OggS\0\0" + struct.pack("<q", int(secs * 48000) + 312)


class Lanes:
    """맡긴 일을 그 자리에서 돈다. `held` 에 든 갈래의 일은 쥐고 있는다."""

    def __init__(self):
        self.names, self.held, self.jobs, self.shut = [], set(), [], False

    def do(self, name, fn):
        if name not in self.names:
            self.names.append(name)
        if self.shut:                   # 닫힌 갈래에 맡긴 일은 진짜에서도 안 돈다
            return
        self.jobs.append(fn) if name in self.held else fn()

    def stop(self, last):
        self.shut = True
        for _ in self.names:
            last()


class Fake:
    """부른 것을 `did` 에 적는 대역 하나로 엔진·앞 담당·기록·살피기를 겸한다."""

    def __init__(self):
        self.did, self.asks, self.rows, self.polls = [], [], {}, []
        self.on, self.secs, self.auto, self.t = None, 1.0, True, 1000.0
        self.reply = {"state": "sent", "mid": "m1", "why": ""}

    def clock(self):
        return self.t

    # 엔진
    def audio(self, data):
        self.did.append(("audio", data))

    def say(self, id, i, text):
        self.did.append(("say", text))
        self.last = {"t": "sound", "id": id, "i": i}
        if self.auto:
            self.on({"t": "sound", "id": id, "i": i}, ogg(self.secs))

    def hush(self):
        self.did.append(("hush",))

    # 앞 담당
    def ask(self, sheet, q, on_s, on_d):
        self.asks.append((q, on_s, on_d, sheet))
        return len(self.asks)

    def drop(self, n):
        self.did.append(("drop", n))

    # 기록
    def add(self, who, text, hand=""):
        self.rows[len(self.rows) + 1] = {"who": who, "text": text, "hand": hand}
        return len(self.rows)

    def set(self, no, **cells):
        self.rows[no].update(cells)

    def hand(self, text):
        self.did.append(("hand", text))
        return self.reply

    # 살피기
    def sheet(self, lines, name="", missed=0):
        self.told = (name, missed)
        return json.dumps(lines, ensure_ascii=False)

    def cut(self, since):
        self.did.append(("cut", since))

    def poll(self):
        return self.polls.pop(0) if self.polls else {}

    def shut(self):
        self.did.append(("shut",))


class Engine:
    def __init__(self, f):
        self.f = f
        self.audio, self.say, self.hush, self.cut = f.audio, f.say, f.hush, f.cut

    def open(self, opts, on):
        self.f.did.append(("open", opts))
        self.f.on = on

    def close(self):
        self.f.did.append(("close",))


class Brain:
    def __init__(self, f):
        self.f, self.ask, self.drop = f, f.ask, f.drop

    def close(self):
        self.f.did.append(("brain-close",))


class Store:
    def __init__(self, f):
        self.f, self.add, self.set, self.shut = f, f.add, f.set, f.shut

    def open(self):
        self.f.did.append(("call-open",))

    def close(self, why):
        self.f.did.append(("call-close", why))


class Call:
    """방 하나와 그것을 모는 손."""

    def __init__(self, ready=True, run=False, trace=None, **settings):
        self.f, self.lanes, self.ends, self.alive = Fake(), Lanes(), [], True
        s = {"call.idle": "5", "talk.hold_s": "5", "call.pause": "0.9", "call.voice": "F1", **settings}
        self.r = call_room.Room(7, "", "폰", engine=Engine(self.f), brain=Brain(self.f), store=Store(self.f), hand=self.f.hand, watch=self.f,
                                clock=self.f.clock, settings=s, on_end=self.ends.append, lanes=self.lanes, trace=trace, run=run)
        self.r._post("link", self.r.cid, 1)
        self.r.pump()
        if ready:
            self.ev("ready")
            self.talk("듣고 있어요.")
            self.pass_(5)
            assert self.r.s == "listen"
            self.f.did.clear()

    def ev(self, t, **cells):
        self.f.on({"t": t, **cells}, b"")
        self.r.pump()

    def talk(self, *said, hand=False, err="", n=-1, done=True):
        """앞 담당이 답한다."""
        for s in said:
            self.f.asks[n][1](0, 0, s)
        if done:
            self.f.asks[n][2](0, hand, err)
        self.r.pump()

    def hear(self, text, early=True):
        self.ev("voice", on=True)
        self.ev("part", text=text)
        if early:
            self.ev("early", text=text)
        self.ev("voice", on=False)
        self.ev("end", text=text)

    def pass_(self, secs, step=0.5):
        end = self.f.t + secs
        while self.f.t < end - 1e-9:
            self.f.t = min(end, self.f.t + step)
            if self.alive:                       # 산 화면은 조용해도 음소거 값을 되풀이해 보낸다
                self.r._post("act", "unmute", {}, queue.SimpleQueue())
            self.r.pump()

    def act(self, name, **fields):
        box = queue.SimpleQueue()
        self.r._post("act", name, fields, box)
        self.r.pump()
        return box.get_nowait()

    def out(self, *kinds, cid=None):
        return [i for i in self.r._bufs[cid or self.r.cid].items if i["t"] in kinds]

    def said(self):
        return [i["text"] for i in self.out("say") if i["text"]]

    def did(self, kind):
        return [d[1] if len(d) > 1 else d[0] for d in self.f.did if d[0] == kind]

    def why(self):
        return [i["why"] for i in self.out("end")]


Q = "지금 어디까지 했어?"


# ── 미리 묻기 ──
def test_early_asks_and_voices_the_first_sentence_but_waits_for_end():
    c = Call()
    c.ev("voice", on=True)
    c.ev("part", text=Q)
    c.ev("early", text=Q)
    assert c.f.asks[-1][0] == Q
    c.talk("넷까지 쟀어요.", "둘이 남았어요.")
    assert c.did("say") == ["넷까지 쟀어요."] and c.said() == ["듣고 있어요."]
    c.ev("voice", on=False)
    c.ev("end", text=Q)
    assert len(c.f.asks) == 2                                    # 다시 묻지 않는다
    say = [i for i in c.out("say") if i["kind"] == "answer"]
    assert [(i["i"], i["text"], i["last"]) for i in say] == [(0, "넷까지 쟀어요.", False), (1, "둘이 남았어요.", True)] and say[0]["snd"]
    assert [i["done"] for i in c.out("hear")] == [True] and c.r.s == "speak"


def test_resume_throws_the_early_answer_away():
    c = Call()
    c.ev("part", text=Q)
    c.ev("early", text=Q)
    c.ev("resume")
    assert c.did("drop") == [2] and c.did("hush")
    c.talk("늦은 답이에요.")
    assert "늦은 답이에요." not in c.did("say")
    c.ev("end", text=Q + " 응?")
    assert c.f.asks[-1][0] == Q + " 응?" and c.r.s == "think"


def test_end_with_other_words_asks_again():
    c = Call()
    c.ev("part", text="머지")
    c.ev("early", text="머지")
    c.talk("앞말의 답이에요.")
    c.ev("end", text="머지 큐 봐 줘")
    c.talk("큐는 비었어요.")
    assert [a[0] for a in c.f.asks[1:]] == ["머지", "머지 큐 봐 줘"] and c.said()[1:] == ["큐는 비었어요."]


# ── 끼어들기 ──
def test_barge_hushes_and_writes_how_far_it_was_heard():
    c = Call()
    c.f.secs = 4.0
    c.hear(Q)
    c.talk("하나둘셋넷다섯여섯일곱")
    line = c.out("say")[-1]["line"]
    c.f.t += 2.0
    c.ev("voice", on=True)
    assert not c.out("hush")                                     # 소리만으로는 안 끊는다
    c.ev("part", text="잠깐 다른 거")
    assert c.out("hush")[0]["line"] == line and c.did("hush") and c.r.s == "listen"
    row = next(r for r in c.f.rows.values() if r["text"].startswith("하나둘"))
    assert row["heard"] == round(11 * 0.5)
    c.ev("end", text="잠깐 다른 거")
    assert '"heard": 6' in c.f.asks[-1][3]                       # 앞 담당도 거기까지만 안다


def test_noise_and_echo_only_unduck():
    c = Call()
    c.hear(Q)
    c.talk("모델 여섯 가운데 넷을 쟀어요.", done=False)
    c.ev("voice", on=True)
    c.ev("part", text="여섯 가운데")
    c.ev("voice", on=False)
    c.ev("end", text="여섯 가운데 넷을")
    assert c.out("unduck") and not c.out("hush") and c.r.s == "speak" and len(c.f.asks) == 2 and len(c.out("hear")) == 1


def test_echo_right_after_the_answer_is_not_a_question_but_later_it_is():
    c = Call()
    c.hear(Q)
    c.talk("모델 여섯을 쟀어요.")
    c.pass_(4)
    assert c.r.s == "listen"
    c.r.last_ans = (c.f.t, "모델 여섯을 쟀어요.")
    c.hear("모델 여섯을")
    assert len(c.f.asks) == 2
    c.pass_(3)
    c.hear("모델 여섯을")
    assert len(c.f.asks) == 3


def test_tap_mode_stops_only_on_stop():
    c = Call(**{"call.barge": "tap"})
    c.f.secs = 3.0
    c.hear(Q)
    c.talk("넷까지 쟀어요.")
    c.hear("머지 큐는?")
    assert not c.out("hush") and len(c.f.asks) == 2              # 듣던 대답을 마저 듣고 묻는다
    c.act("stop")
    assert c.out("hush") and c.f.asks[-1][0] == "머지 큐는?"


def test_talking_on_before_the_answer_joins_both():
    c = Call()
    c.hear("머지 큐")
    c.hear("몇 건이야?")
    assert c.f.asks[-1][0] == "머지 큐 몇 건이야?" and not c.out("hush")


# ── 맡기기 ──
def held(**settings):
    c = Call(**settings)
    c.hear("시험 한 번 더 돌려 줘")
    c.talk("네, 전할게요.", hand=True)
    return c


def hands(c):
    return [i["s"] for i in c.out("hand")]


def mine(c):
    return [(r["text"], r.get("hand", ""), r.get("mid", "")) for r in c.f.rows.values() if r["who"] == "me"]


def test_hand_goes_hold_seconds_after_the_last_heard():
    c = held()
    first = c.out("hand")[0]
    assert first["s"] == "hold" and first["due_ms"] == 6000      # 소리 1초 + 5초
    line = c.out("say")[-1]["line"]
    c.f.t += 1.0
    assert c.act("heard", line=line, i=0) == {"ok": True, "why": ""}
    c.pass_(4.9, 0.1)
    assert not c.did("hand")
    c.pass_(0.2, 0.1)
    assert c.did("hand") == ["시험 한 번 더 돌려 줘"] and hands(c) == ["hold", "hold", "sent"]
    assert c.out("count")[-1]["n_hand"] == 1 and c.f.rows[2]["hand"] == "sent" and c.f.rows[2]["mid"] == "m1"


def test_without_heard_the_hand_counts_from_sound_length_plus_two():
    c = held(**{"talk.hold_s": "3"})
    c.pass_(1 + 2 + 3 - 0.2, 0.1)
    assert not c.did("hand")
    c.pass_(0.5, 0.1)
    assert c.did("hand")


@pytest.mark.parametrize("how", ["말", "단추"])
def test_cancel_withdraws_without_asking_the_brain(how):
    c = held()
    c.pass_(4)
    n = len(c.f.asks)
    if how == "말":
        c.hear("아니야 취소해")
    else:
        assert c.act("drop", line=c.out("hand")[0]["line"])["ok"]
    c.pass_(20)
    assert hands(c)[-1] == "dropped" and not c.did("hand") and len(c.f.asks) == n and c.said()[-1] == "네, 취소했어요."
    assert c.f.rows[2]["hand"] == "dropped"
    assert not c.act("drop", line=c.out("hand")[0]["line"])["ok"]


def test_cancel_while_the_repeat_is_still_speaking():
    c = held()
    c.hear("취소해 줘")
    c.pass_(15)
    assert not c.did("hand") and c.said()[-1] == "네, 취소했어요."


def test_barge_into_the_repeat_still_hands_over_once_the_mark_arrives():
    c = Call()
    c.hear("시험 돌려 줘")
    c.talk("네, 전할게요.", done=False)
    c.hear("그리고 머지 큐는 어때?")
    n = len(c.f.asks)
    c.talk(hand=True)                                            # 끊긴 답의 표시가 이제 온다
    assert hands(c) == ["hold"] and len(c.f.asks) == n + 1       # 그 뒤에야 새 물음을 묻는다
    c.talk("비었어요.")
    c.pass_(9)
    assert c.did("hand") == ["시험 돌려 줘"]


def joined():
    """쉬었다 이어 한 말 둘이 한 물음이 되어 맡기기를 기다린다."""
    c = Call()
    c.hear("운영에 배포해")
    c.hear("줘 지금 바로")
    c.talk("네, 전할게요.", hand=True)
    c.pass_(4)
    return c


@pytest.mark.parametrize("how", ["말", "단추", "앞 토막"])
def test_cancel_takes_back_every_part_of_a_joined_request(how):
    c = joined()
    assert [h for _t, h, _m in mine(c)] == ["hold", "hold"] and len({i["line"] for i in c.out("hand")}) == 1     # 취소 단추는 하나다
    last = c.out("hand")[0]["line"]
    if how == "말":
        c.hear("취소해")
    else:
        assert c.act("drop", line=last - (how == "앞 토막"))["ok"]
    c.pass_(20)
    assert not c.did("hand") and [h for _t, h, _m in mine(c)][:2] == ["dropped"] * 2       # 남은 토막이 다음 글에 묻어가지 않는다


def test_a_joined_request_goes_out_once_and_marks_every_part():
    c = joined()
    c.pass_(10)
    assert c.did("hand") == ["운영에 배포해 줘 지금 바로"]
    assert mine(c) == [("운영에 배포해", "sent", "m1"), ("줘 지금 바로", "sent", "m1")]
    assert [i["mid"] for i in c.out("hand") if i["s"] == "sent"] == ["m1", "m1"] and c.r.n_hand == 1


def second(q="운영에 배포해 줘"):
    """앞의 맡기기가 취소 시간을 세는 중에 한 말이 하나 더 있다."""
    c = held(**{"talk.hold_s": "10"})
    c.pass_(3.5)
    c.hear(q)
    return c


def test_cancel_takes_the_newer_request_and_the_earlier_one_still_goes_once():
    c = second()
    c.talk("네, 전할게요.", done=False)
    c.hear("취소해")
    c.f.asks[2][2](0, True, "")                                  # 넘김 표시가 취소 뒤에 온다
    c.r.pump()
    c.pass_(40)
    assert c.did("hand") == ["시험 한 번 더 돌려 줘"] and c.said()[-1] == "네, 취소했어요."
    assert mine(c)[1][:2] == ("운영에 배포해 줘", "dropped")


def test_cancel_before_any_sound_takes_the_newer_request():
    c = second()
    c.hear("취소해")
    c.pass_(40)
    assert c.did("hand") == ["시험 한 번 더 돌려 줘"] and mine(c)[1][1] == "dropped"


def test_cancel_over_a_plain_answer_still_takes_the_waiting_request():
    c = second("지금 몇 개 남았어?")
    c.talk("넷 남았어요.", done=False)
    c.hear("취소해")
    c.f.asks[2][2](0, False, "")                                 # 맡길 말이 아니었다 — 거둘 것은 앞의 맡기기다
    c.r.pump()
    c.pass_(40)
    assert not c.did("hand") and [h for _t, h, _m in mine(c)][:2] == ["dropped", ""]


@pytest.mark.parametrize("how", ["시한", "끊기", "오류"])
def test_cancel_with_no_mark_sends_nothing(how):
    c = second()
    c.talk("네, 전할게요.", done=False)
    c.hear("취소해")
    if how == "끊기":
        c.act("end")
    elif how == "오류":
        c.f.asks[2][2](0, False, "timeout")
    c.pass_(40)
    assert not c.did("hand") and [h for _t, h, _m in mine(c)][:2] == ["dropped"] * 2


def tapped():
    """「눌러야 멎는다」에서 맡길 말 하나를 되짚는 중이다. 소리가 길어 그동안 말이 더 온다."""
    c = Call(**{"call.barge": "tap"})
    c.f.secs = 6.0
    c.hear("시험 돌려 줘")
    c.talk("네, 전할게요.", hand=True)
    c.pass_(1)
    return c


def test_in_tap_mode_cancel_takes_the_words_waiting_behind_the_answer():
    c = tapped()
    c.hear("운영에 배포해 줘")
    c.hear("아니 개발에도 해 줘")
    c.pass_(1)
    n = len(c.f.asks)
    c.hear("취소해")
    c.pass_(9)
    assert c.said()[-1] == "네, 취소했어요." and not c.did("hand")       # 앞 맡기기의 취소 시간이 끝나기 전에 들린다
    c.pass_(20)
    assert c.did("hand") == ["시험 돌려 줘"] and len(c.f.asks) == n
    assert [h for _t, h, _m in mine(c)] == ["sent", "dropped", "dropped", ""]


def test_in_tap_mode_cancel_with_nothing_waiting_takes_the_earlier_request():
    c = tapped()
    c.hear("취소해")
    c.pass_(30)
    assert not c.did("hand") and c.said()[-1] == "네, 취소했어요." and [h for _t, h, _m in mine(c)] == ["dropped", ""]


def test_in_tap_mode_the_drop_button_leaves_the_waiting_words():
    c = tapped()
    c.hear("운영에 배포해 줘")
    assert c.act("drop", line=c.out("hand")[0]["line"])["ok"]
    c.pass_(20)
    assert c.f.asks[-1][0] == "운영에 배포해 줘" and [h for _t, h, _m in mine(c)] == ["dropped", "undecided"]


def test_in_tap_mode_two_cancels_take_both_newest_first():
    c = tapped()
    c.hear("운영에 배포해 줘")
    c.hear("취소해")
    assert [h for _t, h, _m in mine(c)] == ["hold", "dropped", ""]
    c.hear("취소해 줘")
    c.pass_(30)
    assert not c.did("hand") and [h for _t, h, _m in mine(c)] == ["dropped", "dropped", "", ""]


def test_a_drop_button_does_not_lose_the_question_being_answered():
    c = second()
    assert c.act("drop", line=c.out("hand")[0]["line"])["ok"]
    c.talk("네, 전할게요.", hand=True)
    c.pass_(20)
    assert c.did("hand") == ["운영에 배포해 줘"] and "네, 취소했어요." not in c.said()     # 새 요청의 되짚는 말 뒤에 하면 그것을 거둔 줄 안다


def test_hand_waits_while_the_person_is_speaking():
    c = held()
    c.pass_(3.5)
    c.ev("voice", on=True)
    c.pass_(8)
    assert not c.did("hand")
    c.ev("part", text="취소")
    c.ev("end", text="취소")
    c.pass_(20)
    assert not c.did("hand")


def test_hold_still_goes_out_after_hanging_up():
    c = held()
    c.act("end")
    assert c.why() == ["user"] and not c.r.over and c.ends == [c.r]
    c.pass_(5.5)
    assert c.did("hand") and c.r.over and c.did("shut") and c.f.rows[2]["hand"] == "sent"


def test_drop_after_hanging_up():
    c = held()
    c.act("end")
    assert c.act("drop", line=c.out("hand")[0]["line"])["ok"]
    c.pass_(9)
    assert not c.did("hand") and c.r.over


def test_failed_hand_is_told():
    c = held()
    c.f.reply = {"state": "failed", "mid": "", "why": "세션이 없어요."}
    c.pass_(12)
    assert hands(c)[-1] == "failed" and c.r.n_hand == 0 and c.said()[-2:] == ["세션에 바로 못 전했어요.", "세션이 없어요."]


@pytest.mark.parametrize("times", [1, 9])
def test_a_locked_record_does_not_hold_the_room(times):
    c, real, left = held(), None, [times]
    real = c.r.store.set

    def locked(no, **cells):
        if cells.get("hand") == "sent" and left[0]:
            left[0] -= 1
            raise sqlite3.OperationalError("database is locked")
        real(no, **cells)
    c.r.store.set = locked
    c.pass_(12)
    assert len(c.did("hand")) == 1 and hands(c)[-1] == "sent" and c.r.sending == 0 and c.r.n_hand == 1
    assert mine(c)[0][1] == ("sent" if times == 1 else "hold")   # 한 번 더 적어 본다
    c.act("end")
    c.pass_(1)
    assert c.r.over


def test_a_scheduled_hand_does_not_keep_the_call_open():
    c = held()
    c.f.reply = {"state": "sched", "mid": "m1", "why": "한도"}
    c.pass_(12)
    assert hands(c)[-1] == "sent" and c.r.n_hand == 0 and not c.out("count")
    c.pass_(330)
    assert c.why() == ["idle"]


# ── 결과와 카드 ──
def test_result_waits_two_quiet_seconds_then_two_sentences():
    c = held()
    c.pass_(9)
    c.ev("voice", on=True)
    c.f.polls = [{"done": "시험이 초록입니다. 자세한 것은 …"}]
    c.pass_(4)
    assert c.r.n_hand == 0 and c.out("count")[-1]["n_hand"] == 0
    n = len(c.f.asks)
    c.ev("voice", on=False)
    c.pass_(1.9, 0.1)
    assert len(c.f.asks) == n
    c.pass_(0.3, 0.1)
    assert c.f.asks[-1][0] == call_room.RESULT
    c.talk("시험이 다 통과했어요.", "이제 머지하면 돼요.")
    assert [i["kind"] for i in c.out("say")][-2:] == ["result"] * 2


def test_result_as_text_is_not_spoken_and_an_empty_summary_is_silent():
    c = Call(**{"call.result": "text"})
    c.f.polls = [{"done": "끝"}]
    c.pass_(6)
    assert len(c.f.asks) == 1
    c = Call()
    c.f.polls = [{"done": "끝"}]
    c.pass_(6)
    c.talk(err="timeout")
    assert c.said() == ["듣고 있어요."] and c.r.s == "listen"


def test_cards_say_count_and_first_title_only():
    c = Call()
    c.f.polls = [{"cards": ["시안 고르기", "이름 정하기"]}]
    c.pass_(5)
    assert c.said()[1:] == ["화면에 결정 카드 두 개를 올렸어요.", "첫 번째는 시안 고르기"]
    assert c.out("say")[-1]["kind"] == "card" and len(c.f.asks) == 1


def test_typed_text_reaches_the_brain_as_talk():
    c = Call()
    c.f.polls = [{"typed": ["여기 봐 줘"]}]
    c.pass_(2)
    c.hear(Q)
    assert "여기 봐 줘" in c.f.asks[-1][3]


# ── 첫마디 ──
def test_greeting_is_built_while_dialing():
    c = Call(ready=False)
    assert c.f.asks[0][0] == call_room.GREETING and c.r.s == "dial"
    c.talk("듣고 있어요. 지금은 시험을 돌리고 있어요.")
    assert c.did("say") and not c.out("say")
    c.ev("ready")
    assert [i["k"] for i in c.out("tone")] == ["link"] and c.said() == ["듣고 있어요. 지금은 시험을 돌리고 있어요."]


def test_late_greeting_is_not_spoken_after_the_fallback():
    c = Call(ready=False)
    c.ev("ready")
    assert c.r.s == "listen"
    c.pass_(5)
    assert c.said() == ["듣고 있어요."] and c.did("drop") == [1]
    c.talk("듣고 있어요. 지금은 쉬는 중이에요.")
    c.pass_(5)
    assert c.said() == ["듣고 있어요."] and c.did("say") == ["듣고 있어요."]


# ── 끝나기 ──
def test_idle_warns_thirty_seconds_ahead_then_ends():
    c = Call(**{"call.idle": "2"})
    c.pass_(80)
    assert c.said() == ["듣고 있어요."]
    c.pass_(15)
    assert c.said()[-1] == call_room.IDLE[0] and not c.r.ended
    c.pass_(31)
    assert c.why() == ["idle"]


def test_a_word_after_the_warning_keeps_the_call_and_so_does_a_handed_job():
    c = Call(**{"call.idle": "2"})
    c.pass_(90)
    c.hear(Q)
    c.talk("네, 전할게요.", hand=True)
    c.pass_(600)
    assert not c.r.ended and c.r.n_hand == 1


def test_a_result_during_the_warning_is_told_to_the_end():
    c = Call(**{"call.idle": "2"})
    while c.r.warned is None:
        c.pass_(1)
    c.pass_(24)
    c.f.secs, c.f.polls = 6.0, [{"done": "다 됐다"}]
    c.pass_(4)
    c.talk("다 고쳤대요.", "시험도 모두 통과했어요.")
    c.pass_(20)
    assert not c.r.ended and c.out("say")[-1]["kind"] == "result"
    c.pass_(140)
    assert c.why() == ["idle"]


def test_words_that_never_end_do_not_hold_the_call():
    c = Call(**{"call.idle": "2"})
    c.ev("voice", on=True)
    c.ev("part", text="어디까지")
    c.ev("voice", on=False)                                      # 엔진의 듣기가 틀어져 `end` 가 안 온다
    c.pass_(2)
    assert c.r.cur is None and [(i["text"], i["done"]) for i in c.out("hear")] == [("어디까지", True)]
    c.pass_(160)
    assert c.why() == ["idle"]


def test_a_phone_that_vanished_frees_the_call_but_a_muted_one_stays():
    c = held()
    c.pass_(12)
    c.pass_(300)
    assert c.r.n_hand == 1 and not c.r.ended                     # 음소거한 화면은 소리 없이도 살아 있다
    c.alive = False
    c.pass_(140)
    assert not c.r.ended and c.r.linked == 1
    c.pass_(12)
    assert c.why() == ["net"]


def test_an_outage_of_25_seconds_is_survived():
    c = held()
    c.pass_(12)
    c.alive = False
    c.r._post("link", c.r.cid, -1)
    c.pass_(25)
    c.r._post("link", c.r.cid, 1)
    c.pass_(100)
    assert not c.r.ended


def test_a_closed_screen_ends_the_call_within_40_seconds():
    # 닫힌 탭은 긴 응답에 두 번 써 봐야 알고(첫 쓰기는 조용히 성공한다), 끊긴 30초는 그때부터 센다 — 두 틱까지 더해도 40초 안이어야 한다
    assert 2 * call_room.TICK + call_room.NET < 40


def test_an_hour_a_closed_issue_and_silence_on_the_line_end_it():
    c = held()
    c.pass_(3600, 5)
    assert c.why() == ["long"]
    c = Call()
    c.f.polls = [{"closed": True}]
    c.pass_(2)
    assert c.why() == ["closed"] and c.did("call-close") == ["closed"] and c.did("close") and c.did("brain-close")
    c = Call()
    c.alive = False
    c.r._post("link", c.r.cid, -1)
    c.pass_(20)
    c.r.up(c.r.cid, 1, b"a")                                     # 올라오기만 해도 산 것이다
    c.pass_(29)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


# ── 엔진 ──
def test_engine_loss_restarts_once_then_ends():
    c = Call()
    c.f.auto = False
    c.hear(Q)
    c.talk("넷까지 쟀어요.")
    c.f.auto = True
    c.ev("gone", why="꺼졌다")
    assert c.did("open") and c.r.s == "dial" and not c.r.ended
    c.ev("ready")
    assert c.said()[-1] == "넷까지 쟀어요."                       # 못 받은 소리는 새 엔진이 만든다
    c.ev("gone", why="통화 엔진이 꺼졌어요")
    assert [(i["why"], i["text"]) for i in c.out("end")] == [("engine", "통화 엔진이 꺼졌어요")]


def test_first_launch_failure_keeps_the_greeting():
    c = Call(ready=False)
    c.f.auto = False
    c.talk("듣고 있어요.")
    c.ev("gone", why="못 띄웠다")
    c.pass_(20)
    c.ev("ready")
    c.pass_(3)
    assert not c.out("say")                                      # 모델을 올린 시간은 소리를 기다린 시간이 아니다
    c.f.on(c.f.last, ogg(1))
    c.r.pump()
    assert c.said() == ["듣고 있어요."] and c.out("say")[0]["snd"]


def test_an_engine_that_never_gets_ready_ends_the_call():
    c = Call(ready=False)
    c.pass_(46)
    assert c.why() == ["engine"]


def test_a_sound_that_never_comes_still_shows_the_text_and_slow_is_marked():
    c = Call()
    c.f.auto = False
    c.hear(Q)
    c.pass_(5)
    assert [i["k"] for i in c.out("tone")][-1] == "slow"
    c.talk("넷까지 쟀어요.")
    c.pass_(16)
    assert c.out("say")[-1]["text"] == "넷까지 쟀어요." and c.out("say")[-1]["snd"] == ""


def test_a_sentence_without_sound_is_not_waited_for():
    """화면은 빈 소리에 `heard` 를 안 보낸다. 방이 스스로 넘긴다."""
    c = Call()
    c.f.auto = False
    c.hear(Q)
    c.talk("넷까지 쟀어요.")
    c.f.on(c.f.last, b"")
    c.r.pump()
    assert c.out("say")[-1]["snd"] == "" and c.r.s == "listen"


def test_a_covered_phone_has_not_heard_the_answer():
    c = held()
    c.alive = False
    c.act("mute", paused=True)
    c.pass_(60)
    assert not c.did("hand") and c.r.s == "speak"
    c.act("unmute")
    c.pass_(2.5)
    assert c.r.s == "speak"                                      # 이제부터 다시 튼다
    c.pass_(6)
    assert c.did("hand")


# ── 옮기기와 내려가는 줄 ──
def test_take_moves_the_same_call_to_a_new_cid():
    c = held()
    old, box = c.r.cid, queue.SimpleQueue()
    c.r._post("take", "데스크톱", box)
    c.r.pump()
    new = box.get_nowait()["call"]
    assert new == c.r.cid != old and len(new) == 32 and c.r.now()["device"] == "데스크톱"
    assert [i["why"] for i in c.out("end", cid=old)] == ["moved"] and not c.why() and not c.ends
    # 화면의 제목이 「다른 기기로 옮겼다」다 — 그 밑 글이 같은 말을 되풀이하지 않고 통화가 어디로 갔는지 말한다
    assert c.out("end", cid=old)[0]["text"] == "통화는 그 기기에서 이어져요"
    assert [i["n"] for i in c.r._bufs[new].items] == list(range(1, len(c.r._bufs[new].items) + 1))
    says = c.out("say")
    assert not says[0]["snd"] and says[-1]["snd"] and c.out("state")[-1]["s"] == "speak"      # 들은 소리는 안 가고 듣던 것은 간다
    c.r.up(old, 1, b"old")
    c.r.up(new, 1, b"new")
    c.r._post("link", new, 1)
    c.pass_(9)
    assert c.did("audio") == [b"new"] and c.did("hand")


def test_take_tells_how_far_a_cut_answer_was_heard():
    c = Call()
    c.f.secs = 4.0
    c.hear(Q)
    c.talk("하나둘셋넷다섯여섯일곱")
    c.f.t += 2.0
    c.act("stop")
    box = queue.SimpleQueue()
    c.r._post("take", "데스크톱", box)
    c.r.pump()
    assert [i["heard"] for i in c.out("hush")] == [6]


def test_parts_go_in_order_drop_doubles_and_skip_a_gap_after_a_second():
    c = Call()
    for seq, data in ((1, b"1"), (3, b"3"), (1, b"x"), (2, b"2"), (3, b"y"), (5, b"5"), (5, b"z")):
        c.r.up(c.r.cid, seq, data)
    c.r.pump()
    assert c.did("audio") == [b"1", b"2", b"3"]
    c.pass_(0.8, 0.1)
    assert len(c.did("audio")) == 3
    c.pass_(0.4, 0.1)
    c.r.up(c.r.cid, 4, b"late")
    c.r.pump()
    assert c.did("audio") == [b"1", b"2", b"3", b"5"]


def test_heard_sound_is_not_sent_again():
    c = Call()
    c.hear(Q)
    c.talk("넷까지 쟀어요.", "둘 남았어요.")
    line = c.out("say")[-1]["line"]
    c.act("heard", line=line, i=0)
    assert [bool(i["snd"]) for i in c.out("say") if i["line"] == line] == [False, True]


def test_settings_reach_the_engine():
    c = Call(ready=False, **{"call.voice": "M2", "talk.voice_rate": "1.2"})
    assert c.did("open") == [{"pause": 0.9, "voice": "M2", "rate": 1.2}]


def test_non_korean_leak_is_not_read_and_unknown_act_is_refused():
    c = Call()
    c.hear(Q)
    c.talk("[thinking]", "넷이에요.")
    assert c.said()[-1] == "넷이에요." and not c.act("rm")["ok"] and c.act("mute")["ok"]


def test_errors_do_not_print_what_was_said(capsys):
    c = Call()
    c.r.brain.ask = lambda *_a: 1 / 0
    c.f.say = c.r.engine.say = lambda *_a: (_ for _ in ()).throw(ValueError("비밀 말"))
    c.hear("비밀 말")
    c.pass_(1)
    err = capsys.readouterr().err
    assert "ValueError" in err and "비밀" not in err


def test_down_streams_replays_ticks_and_ends(monkeypatch):
    """진짜 방 스레드와 갈래로 — 붙고, 이어 받고, 새로 붙으면 앞 응답이 끝나고, 끝나면 `end` 뒤에 닫힌다."""
    f = Fake()
    r = call_room.Room(7, "", "폰", engine=Engine(f), brain=Brain(f), store=Store(f), hand=f.hand, watch=f, clock=f.clock, settings={})
    a = r.down(r.cid, 0, tick=0.05)
    assert json.loads(next(a)) == {"t": "tick"}                  # 붙자마자 — 조용한 통화도 이어진 것을 화면이 바로 안다
    assert json.loads(next(a)) == {"n": 1, "t": "state", "s": "dial"}
    assert json.loads(next(a)) == {"t": "tick"}
    b = r.down(r.cid, 0, tick=5)
    assert json.loads(next(b)) == {"t": "tick"}
    assert json.loads(next(b))["n"] == 1
    assert list(a) == []
    got = []
    t = threading.Thread(target=lambda: got.extend(json.loads(x) for x in b))
    t.start()
    assert r.act(r.cid, "end", {})["ok"]
    t.join(5)
    assert got[-1]["t"] == "end" and got[-1]["why"] == "user"
    assert r.take("데스크톱") is None and r.act("0" * 32, "stop", {})["ok"] is False


# ---------- 들었는지 보이기와 「지금 보내기」 ----------

def test_the_screen_sees_when_a_voice_is_heard():
    c = Call()
    for on in (True, False) * 3:
        c.ev("voice", on=on)
    got = [i for i in c.r._bufs[c.r.cid].items if i["t"] == "voice"]
    assert len(got) == 1 and got[0]["on"] is False      # 깜박임은 마지막 것만 남는다. 지난 줄을 밀어내지 않는다


@pytest.mark.parametrize("secs,over,shown", [(1.1, 26, True), (0.4, 34, False), (2.0, 7, False)])
def test_words_that_never_became_text_are_told_unless_noise(secs, over, shown):
    c = Call()
    c.ev("miss", secs=secs, over=over)
    assert bool(c.out("miss")) is shown and c.r.missed == int(shown)


def test_the_front_agent_knows_what_it_missed_and_its_name():
    c = Call(**{"call.name": " 보미 "})
    c.ev("miss", secs=2, over=30)
    c.ev("miss", secs=2, over=30)
    c.ev("end", text="내 말 들려?")
    assert c.f.told == ("보미", 2) and c.r.missed == 0


def test_send_waits_for_the_last_piece_then_cuts():
    c = Call()
    c.r.up(c.r.cid, 1, b"a")
    c.r.pump()
    assert c.act("send", seq=3)["ok"]
    assert not [d for d in c.f.did if d[0] == "cut"]
    c.r.up(c.r.cid, 3, b"c")
    c.r.up(c.r.cid, 2, b"b")
    c.r.pump()
    assert [d[0] for d in c.f.did][-4:] == ["audio", "audio", "audio", "cut"]
    c.ev("voice", on=False)
    c.ev("end", text="시험 어떻게 됐어?")
    assert c.r.s == "think" and c.f.asks[-1][0] == "시험 어떻게 됐어?"


def test_send_does_not_wait_forever_for_a_lost_piece():
    c = Call()
    c.act("send", seq=99)
    c.pass_(2)
    assert [d for d in c.f.did if d[0] == "cut"]


def test_send_without_words_is_answered_aloud_and_silence_only_on_screen():
    c = Call()
    c.act("send", seq=0)
    c.ev("none", quiet=True)
    assert c.out("nosay") and c.said() == ["듣고 있어요."]
    c.act("send", seq=0)
    c.ev("voice", on=False)
    c.ev("none", quiet=False)
    assert c.said()[1:] == [call_room.MISHEARD]


def test_send_that_crossed_the_end_of_the_speech_adds_nothing():
    """말을 마치고 곧바로 눌렀는데 말 끝이 먼저 왔다. 대답한 뒤에 「잘 못 들었어요」를 또 말하지 않는다."""
    c = Call()
    c.act("send", seq=0)
    assert c.r.cutting
    c.ev("end", text=Q)
    c.ev("none", quiet=False)
    c.talk("다 통과했어요.")
    assert c.said()[1:] == ["다 통과했어요."] and not c.r.missed
    c = Call()
    c.act("send", seq=99)                                   # 조각을 기다리는 동안 끝났다
    c.ev("end", text=Q)
    c.pass_(2)
    assert not [d for d in c.f.did if d[0] == "cut"]


def test_send_keeps_the_call_from_ending_for_silence():
    c = Call(**{"call.idle": "2"})
    c.pass_(95)
    assert c.said()[-1] == call_room.IDLE[0]
    c.act("send", seq=0)
    c.ev("none", quiet=False)
    c.pass_(40)
    assert not c.r.ended


def test_send_that_only_caught_our_own_voice_is_answered():
    c = Call()
    c.r.last_ans = (c.f.t, "시험이 모두 통과했어요")
    c.act("send", seq=0)
    c.ev("end", text="모두 통과했어요")
    assert c.said()[1:] == [call_room.MISHEARD] and c.r.s == "speak"


def test_send_is_refused_while_answering():
    c = Call()
    c.ev("end", text="어디까지 했어?")
    assert c.act("send", seq=0) == {"ok": False, "why": ""} and c.r.cut_at is None
