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
import call_brain  # noqa: E402
import call_mean  # noqa: E402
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
    """부른 것을 `did` 에 적는 대역 하나로 엔진·앞 담당·기록·살피기·다시 듣기·판정자를 겸한다."""

    def __init__(self):
        self.did, self.asks, self.rows, self.polls = [], [], {}, []
        self.on, self.secs, self.auto, self.t = None, 1.0, True, 1000.0
        self.reply = {"state": "sent", "mid": "m1", "why": ""}
        self.wait = {"k": "work", "what": "파일을 읽는 중", "still": False}      # 맡긴 일을 기다리는 지금
        self.ears, self.judges, self.sound, self.gives = [], [], b"pcm", []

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
    def ask(self, sheet, q, on_s, on_d, on_l=None):
        self.asks.append((q, on_s, on_d, sheet, on_l))
        return len(self.asks)

    def drop(self, n):
        self.did.append(("drop", n))

    # 기록
    def add(self, who, text, hand=""):
        self.rows[len(self.rows) + 1] = {"who": who, "text": text, "hand": hand}
        return len(self.rows)

    def set(self, no, **cells):
        self.rows[no].update(cells)

    def hand(self, text, lines, swap):
        self.did.append(("hand", text))
        self.gives.append((text, lines, swap))
        return self.reply

    # 다시 듣기
    def fetch(self, us):
        self.did.append(("fetch", tuple(us)))
        if self.sound is not None:
            self.on({"t": "pcm", "u": list(us)}, self.sound)

    def forget(self, us):
        self.did.append(("forget", tuple(us)))

    def hear(self, key, pcm, hint, on_text):
        self.did.append(("again", hint))
        self.ears.append((key, on_text))

    def warm(self):
        self.did.append(("warm",))

    def compare(self, rows, exact, on_done, fast="", before=()):
        self.judges.append((rows, exact, on_done))
        self.asked = (fast, list(before))

    # 살피기
    def sheet(self, lines, name="", missed=0, pending=(), wait=""):
        self.noted = wait
        self.told, self.pending = (name, missed), pending
        return json.dumps(lines, ensure_ascii=False)

    def cut(self, since):
        self.did.append(("cut", since))

    def poll(self, mids=()):
        self.open = list(mids)
        return {**({"wait": self.wait} if mids else {}), **(self.polls.pop(0) if self.polls else {})}

    def shut(self):
        self.did.append(("shut",))


class Engine:
    def __init__(self, f):
        self.f = f
        self.audio, self.say, self.hush, self.cut, self.fetch, self.forget = f.audio, f.say, f.hush, f.cut, f.fetch, f.forget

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


class Again:
    """다시 듣기와 판정자의 손잡이."""

    def __init__(self, f, name):
        self.f, self.name, self.warm, self.hear, self.compare = f, name, f.warm, f.hear, f.compare

    def close(self):
        self.f.did.append((self.name,))


class Store:
    def __init__(self, f):
        self.f, self.add, self.set, self.shut = f, f.add, f.set, f.shut

    def open(self):
        self.f.did.append(("call-open",))

    def close(self, why):
        self.f.did.append(("call-close", why))


class Call:
    """방 하나와 그것을 모는 손."""

    def __init__(self, ready=True, run=False, trace=None, again=False, hint=False, app=False, link=True, **settings):
        self.f, self.lanes, self.ends, self.alive = Fake(), Lanes(), [], True
        self.u, self.log = 0, []
        s = {"call.hold_say": "off", "call.idle": "5", "talk.hold_s": "5", "call.pause": "0.9", "call.voice": "F1", **settings}
        self.r = call_room.Room(7, "", "폰", engine=Engine(self.f), brain=Brain(self.f), store=Store(self.f), hand=self.f.hand, watch=self.f,
                                clock=self.f.clock, settings=s, on_end=self.ends.append, lanes=self.lanes, trace=trace, run=run, title="통화 화면",
                                again=Again(self.f, "again-close") if again else None, judge=Again(self.f, "judge-close") if again else None, **({"app": True} if app else {}))
        self.r.hinted = not hint                 # 첫 맡기기의 안내 한 문장은 그것을 재는 시험만 켠다
        emit = self.r._emit
        self.r._emit = lambda t, **cells: (self.log.append({"t": t, **cells}), emit(t, **cells))
        if link:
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

    def talk(self, *said, hand=False, err="", n=-1, done=True, mean=None, lost=False):
        """앞 담당이 답한다. `mean` 은 뜻 줄의 글이나 `(글, 표지)` 다. 넘기는 답에 안 주면 들린 글이 곧 뜻이다."""
        for s in said:
            self.f.asks[n][1](0, 0, s)
        if done:
            rows = mean if mean is not None else [self.f.asks[n][0]] if hand else []
            self.f.asks[n][2](0, hand, err, call_mean.Mean([dict(zip("tk", (r, "") if isinstance(r, str) else r)) for r in rows], lost))
        self.r.pump()

    def look(self, name="issues", n=-1):
        """앞 담당이 도구를 부른다."""
        self.f.asks[n][4](0, name)
        self.r.pump()

    def exact(self, text, n=-1):
        """정확한 글이 온다."""
        key, on = self.f.ears[n]
        on(key, text)
        self.r.pump()

    def judged(self, kind, *rows, n=-1):
        self.f.judges[n][2](kind, list(rows))
        self.r.pump()

    @property
    def p(self):
        return self.r.desk.pend

    def turns(self, line=None):
        """내려보낸 말풍선의 상태들(되풀이는 하나로). `line` 을 안 주면 마지막 말풍선이다."""
        rows = [i for i in self.log if i["t"] == "turn"]
        line = line or rows[-1]["line"]
        out = []
        for i in rows:
            if i["line"] == line and (not out or out[-1] != i["s"]):
                out.append(i["s"])
        return out

    def now(self, line=None):
        """그 말풍선의 지금."""
        return [i for i in self.log if i["t"] == "turn" and (line is None or i["line"] == line)][-1]

    def bubbles(self):
        """화면에 선 말풍선들의 상태, 차례대로 — 화면처럼 `lines` 의 앞 줄은 걷는다."""
        got = {}
        for i in self.log:
            if i["t"] == "turn":
                for ln in i["lines"]:
                    got.pop(ln, None)
                got[i["line"]] = i
        return [got[k]["s"] for k in sorted(got)]

    def hear(self, text, early=True, alt=""):
        self.u += 1
        self.ev("voice", on=True)
        self.ev("part", text=text)
        if early:
            self.ev("early", text=text, u=self.u, alt=alt)
        self.ev("voice", on=False)
        self.ev("end", text=text, u=self.u, alt=alt)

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
    c.talk("네, 할게요.", hand=True)
    return c


def no(c, s="hold"):
    """그 상태였던 첫 말풍선의 번호."""
    return next(i["line"] for i in c.log if i["t"] == "turn" and i["s"] == s)


def mine(c):
    return [(r["text"], r.get("hand", ""), r.get("mid", "")) for r in c.f.rows.values() if r["who"] == "me"]


def test_hand_goes_hold_seconds_after_the_last_heard():
    c = held()
    assert c.now()["s"] == "hold" and c.now()["due_ms"] is None      # 되짚는 중이다. 아직 안 센다
    line = c.out("say")[-1]["line"]
    c.f.t += 1.0
    assert c.act("heard", line=line, i=0) == {"ok": True, "why": ""}
    assert c.now()["due_ms"] == 5000
    c.pass_(4.9, 0.1)
    assert not c.did("hand")
    c.pass_(0.2, 0.1)
    assert c.did("hand") == ["시험 한 번 더 돌려 줘"] and c.turns() == ["hear", "catch", "hold", "sent"] and c.now()["mid"] == "m1"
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
        assert c.act("drop", line=no(c))["ok"]
    c.pass_(20)
    assert c.turns(no(c))[-1] == "drop" and not c.did("hand") and len(c.f.asks) == n and c.said()[-1] == "네, 취소했어요."
    assert c.f.rows[2]["hand"] == "dropped"
    assert not c.act("drop", line=no(c))["ok"]


def test_cancel_while_the_repeat_is_still_speaking():
    c = held()
    c.hear("취소해 줘")
    c.pass_(15)
    assert not c.did("hand") and c.said()[-1] == "네, 취소했어요."


def test_barge_into_the_repeat_still_hands_over_once_the_mark_arrives():
    c = Call()
    c.hear("시험 돌려 줘")
    c.talk("네, 할게요.", done=False)
    c.hear("그리고 머지 큐는 어때?")
    n = len(c.f.asks)
    c.talk(hand=True)                                            # 끊긴 답의 표시가 이제 온다
    assert c.turns(no(c, "talkover"))[-1] == "talkover" and len(c.f.asks) == n + 1       # 그 뒤에야 새 물음을 묻는다
    c.talk("비었어요.")
    c.pass_(7)
    assert not c.did("hand") and c.said()[-3:] == ["아까 하신 말씀은 이거예요.", "시험 돌려 줘.", "이렇게 할게요."]      # 끊겨서 못 들은 뜻은 다시 말하고 센다
    c.pass_(9)
    assert c.did("hand") == ["시험 돌려 줘"]


def joined():
    """쉬었다 이어 한 말 둘이 한 물음이 되어 맡기기를 기다린다."""
    c = Call()
    c.hear("운영에 배포해")
    c.hear("줘 지금 바로")
    c.talk("네, 할게요.", hand=True)
    c.pass_(4)
    return c


@pytest.mark.parametrize("how", ["말", "단추", "앞 토막"])
def test_cancel_takes_back_every_part_of_a_joined_request(how):
    c = joined()
    assert [h for _t, h, _m in mine(c)] == ["hold", "hold"] and c.bubbles() == ["hold"]     # 말풍선도 취소 단추도 하나다
    last = no(c)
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
    assert c.now()["lines"] == [2, 3] and c.now()["mid"] == "m1" and c.r.n_hand == 1 and c.f.gives[0][1] == [2, 3]


def second(q="운영에 배포해 줘"):
    """앞의 맡기기가 취소 시간을 세는 중에 한 말이 하나 더 있다."""
    c = held(**{"talk.hold_s": "10"})
    c.pass_(3.5)
    c.hear(q)
    return c


def test_cancel_over_the_joined_restatement_takes_both():
    """합쳐 되짚는 말을 끊고 거뒀다. 넘김 표시가 늦게 와도 「취소했어요」 뒤에 가는 것이 없다."""
    c = second()
    c.talk("네, 할게요.", done=False)
    c.hear("취소해")
    c.f.asks[2][2](0, True, "")                                  # 넘김 표시가 취소 뒤에 온다
    c.r.pump()
    c.pass_(40)
    assert not c.did("hand") and c.said()[-1] == "네, 취소했어요."
    assert [m[:2] for m in mine(c)[:2]] == [("시험 한 번 더 돌려 줘", "dropped"), ("운영에 배포해 줘", "dropped")]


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
    c.talk("네, 할게요.", done=False)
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
    c.talk("네, 할게요.", hand=True)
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
    assert c.act("drop", line=no(c))["ok"]
    c.pass_(12)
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
    assert c.act("drop", line=no(c))["ok"]
    c.talk("네, 할게요.", hand=True)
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
    assert c.act("drop", line=no(c))["ok"]
    c.pass_(9)
    assert not c.did("hand") and c.r.over


@pytest.mark.parametrize("why, shown, told", [("계정이 잠겼다", "계정이 잠겼다", "계정이 잠겼다"), ("", "", call_room.RESEND), ("세션이 없어요.", call_room.REFUSED, call_room.RESEND)])
def test_failed_hand_is_told(why, shown, told):
    c = held()
    c.f.reply = {"state": "failed", "mid": "", "why": why}
    c.pass_(12)
    assert c.now()["s"] == "fail" and c.now()["why"] == shown and c.r.n_hand == 0 and c.said()[-2:] == ["아직 시작을 못 했어요.", told]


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
    assert len(c.did("hand")) == 1 and c.now()["s"] == "sent" and c.r.desk.going == 0 and c.r.n_hand == 1
    assert mine(c)[0][1] == ("sent" if times == 1 else "hold")   # 한 번 더 적어 본다
    c.act("end")
    c.pass_(1)
    assert c.r.over


def test_a_scheduled_hand_does_not_keep_the_call_open():
    c = held()
    c.f.reply = {"state": "sched", "mid": "m1", "why": "한도"}
    c.pass_(12)
    assert c.now()["s"] == "sent" and c.r.n_hand == 0 and not c.out("count")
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
    asked = c.f.asks[-1][0]
    assert "시험 한 번 더 돌려 줘" in asked and asked.endswith("\n결과: 시험이 초록입니다. 자세한 것은 …)") and asked.startswith("(")      # 통째로 괄호여야 콘솔의 지시로 읽힌다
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
    assert c.f.asks[0][0] == call_brain.greeting("")[0] and c.r.s == "dial"
    c.talk("듣고 있어요. 지금은 시험을 돌리고 있어요.")
    assert c.did("say") and not c.out("say")
    c.ev("ready")
    assert [i["k"] for i in c.out("tone")] == ["link"] and c.said() == ["듣고 있어요. 지금은 시험을 돌리고 있어요."]


def test_late_greeting_is_not_spoken_after_the_fallback():
    c = Call(ready=False)
    c.ev("ready")
    assert c.r.s == "listen"
    c.pass_(5)
    assert c.said() == ["네, 듣고 있어요."] and c.did("drop") == [1]
    c.talk("네, 듣고 있어요. 지금은 쉬는 중이에요.")
    c.pass_(5)
    assert c.said() == ["네, 듣고 있어요."] and c.did("say") == ["네, 듣고 있어요."]


def test_the_greeting_says_the_name_even_when_it_is_empty():
    c = Call(ready=False, **{"call.name": "준"})
    c.talk()
    c.ev("ready")
    assert "네, 준이에요." in c.f.asks[0][0] and c.said() == ["네, 준이에요."]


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
    c.talk("네, 할게요.", hand=True)
    c.pass_(600)
    assert not c.r.ended and c.r.n_hand == 1


def test_a_result_during_the_warning_is_told_to_the_end():
    c = Call(**{"call.idle": "2"})
    while c.r.warned is None:
        c.pass_(1)
    c.pass_(24)
    c.f.secs, c.f.polls = 6.0, [{"done": "다 됐다"}]
    c.pass_(4)
    c.talk("다 고쳤어요.", "시험도 모두 통과했어요.")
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


# ── 앱이 쥔 통화(이슈 #20871 판 2) — 망을 2분 기다리고, 멎은 동안은 말 없는 시간을 안 센다 ──
def cut_off(c):
    c.pass_(2)
    c.alive = False
    c.r._post("link", c.r.cid, -1)


def paused_for(c, secs):
    """화면은 10초마다 「멎어 있다」고만 보낸다."""
    c.alive = False
    for _ in range(int(secs // 10)):
        c.act("mute", paused=True)
        c.pass_(10)


def test_app_call_waits_two_minutes_for_the_net():
    assert call_room.APP_NET == 120.0 and call_room.NET == 30.0
    c = Call(app=True)
    cut_off(c)
    c.pass_(100)
    assert not c.r.ended
    c.pass_(19)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


@pytest.mark.parametrize("app", [True, False])
def test_a_call_no_page_ever_came_to_ends_in_thirty_seconds(app):
    """건 답이 망에서 사라졌다. 기다릴 쪽이 없는데 다음 통화에 「통화 중」이라고 답한다."""
    c = Call(app=app, ready=False, link=False)
    c.alive = False
    c.pass_(29)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


def test_an_app_call_taken_over_waits_for_the_new_page_thirty_seconds_and_then_two_minutes():
    def take():
        c, box = Call(app=True), queue.SimpleQueue()
        c.alive = False
        c.r._post("take", "폰", box, True)
        c.r.pump()
        return c
    c = take()
    c.pass_(31)
    assert c.why() == ["net"]
    c = take()
    c.r._post("link", c.r.cid, 1)
    c.r.pump()
    cut_off(c)
    c.pass_(119)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


def test_plain_call_still_ends_in_thirty_seconds():
    c = Call()
    cut_off(c)
    c.pass_(29)
    assert not c.r.ended
    c.pass_(2)
    assert c.why() == ["net"]


def test_a_paused_call_does_not_run_out_of_talk():
    c = Call(app=True)
    c.pass_(280)
    assert c.r.warned is not None               # 끝낸다고 알린 뒤에 멎었다
    paused_for(c, 600)
    assert not c.r.ended and c.r.warned is None
    c.alive = True
    c.act("unmute", paused=False)
    c.pass_(260)
    assert not c.r.ended and c.r.warned is None         # 풀린 뒤부터 5분을 센다
    c.pass_(45)
    assert c.why() == ["idle"]


def warned_then_paused(c):
    """곧 끝낸다고 알리기 시작한 그때 멎었다가 푼다 → 알린 말을 거두라고 보낸 것."""
    while c.r.warned is None:
        c.pass_(0.5)
    paused_for(c, 60)
    hushed = c.out("hush")
    c.alive = True
    c.act("unmute", paused=False)
    c.pass_(30)
    return hushed


@pytest.mark.parametrize("came", [True, False])
def test_a_pause_drops_the_warning_that_is_no_longer_true(came):
    c = Call(app=True)
    c.f.auto = came                 # False 면 알리는 말의 소리가 오기 전에 멎었다
    hushed = warned_then_paused(c)
    assert [h["line"] for h in hushed] == [s["line"] for s in c.out("say") if s["text"] == call_room.IDLE[0]]
    assert len(hushed) == came and c.r.ans is None and not c.r.news
    assert c.did("say").count(call_room.IDLE[0]) == 1 and not c.r.ended


def test_a_pause_drops_the_warning_that_waits_in_line():
    c = Call(app=True)
    c.r.news.append(("note", (call_room.MISHEARD,)))
    c.r.news.append(("note", call_room.IDLE))
    c.r.warned = c.f.t
    c.alive = False
    c.act("mute", paused=True)
    assert list(c.r.news) == [("note", (call_room.MISHEARD,))]          # 다른 말은 그대로 선다


def test_a_paused_plain_call_still_runs_out_of_talk():
    c = Call()
    paused_for(c, 320)
    assert c.why() == ["idle"]


def test_a_paused_plain_call_keeps_its_warning():
    c = Call()
    while c.r.warned is None:
        c.pass_(0.5)
    c.alive = False
    c.act("mute", paused=True)
    assert c.r.warned is not None and c.r.ans is not None and not c.out("hush")


def test_a_paused_app_call_still_ends_at_an_hour():
    c = Call(app=True)
    paused_for(c, call_room.LONG)
    c.act("mute", paused=True)
    c.pass_(10)
    assert c.why() == ["long"]


@pytest.mark.parametrize("first, then", [(True, False), (False, True)])
def test_taking_the_call_over_follows_the_new_holder(first, then):
    c = Call(app=first)
    box = queue.SimpleQueue()
    c.r._post("take", "데스크톱", box, then)
    c.r.pump()
    assert box.get_nowait()["call"] == c.r.cid
    assert (c.r.app, c.r.net) == (then, call_room.APP_NET if then else call_room.NET)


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


# ── 대답이 늦을 때의 「음,」 ──
def _hummed(**settings):
    c = Call(**settings)
    c.f.on({"t": "hum"}, ogg(0.5))
    c.r.pump()
    return c


def test_a_late_answer_is_preceded_by_one_hum():
    c = _hummed()
    c.hear(Q)
    c.pass_(1.5)
    assert not c.out("hum")
    c.pass_(0.5)
    assert len(c.out("hum")) == 1 and c.out("hum")[0]["snd"]
    c.pass_(2)
    assert len(c.out("hum")) == 1 and c.r.s == "think"           # 대답을 시작한 것이 아니다
    before = len(c.said())
    c.talk("시험은 통과했어요.")
    assert c.said()[before:] == ["시험은 통과했어요."]           # 오간 말의 글에는 안 든다


def test_a_quick_answer_has_no_hum():
    c = _hummed()
    c.hear(Q)
    c.pass_(1.0)
    c.talk("시험은 통과했어요.")
    c.pass_(5)
    assert not c.out("hum")


def test_no_hum_without_its_sound_or_when_the_person_wants_quiet():
    for c in (Call(), _hummed(**{"call.wait": "quiet"})):
        c.hear(Q)
        c.pass_(3)
        assert not c.out("hum")


def test_talking_on_after_the_hum_is_still_one_question():
    """「음,」만 난 대답은 아직 없던 대답이다. 이어 한 말이 앞말과 한 물음이 된다."""
    c = _hummed()
    c.hear(Q)
    c.pass_(2)
    assert c.out("hum")
    c.hear("그리고 문서도 봐 줘")
    assert Q in c.f.asks[-1][0] and "문서도" in c.f.asks[-1][0]


def test_the_echo_of_the_hum_is_not_a_person():
    c = _hummed()
    c.hear(Q)
    c.pass_(2)
    n = len(c.f.asks)
    c.hear("음")
    assert len(c.f.asks) == n and not c.r.unanswered
    c.talk("시험은 통과했어요.")
    assert c.said()[-1] == "시험은 통과했어요."


def test_a_moved_call_does_not_hum_again():
    c = _hummed()
    c.hear(Q)
    c.pass_(2)
    box = queue.Queue()
    c.r._post("take", "컴퓨터", box)
    c.r.pump()
    cid = box.get_nowait()["call"]
    assert not [i for i in c.r._bufs[cid].items if i["t"] == "hum"]


def test_a_speech_end_known_late_hums_at_once():
    """바쁜 PC 에서 엔진이 말 끝을 2초 밀려 알았으면 사람은 벌써 그만큼 기다렸다."""
    c = _hummed()
    c.ev("voice", on=True)
    c.ev("part", text=Q)
    c.ev("voice", on=False)
    c.ev("end", text=Q, u=1, late=2.0)
    c.pass_(0.1)
    assert len(c.out("hum")) == 1
    c.talk("시험은 통과했어요.")
    c.pass_(5)
    c.hear("그럼 머지는?")
    c.pass_(1)
    assert len(c.out("hum")) == 1                                # 다음 말은 제 것만 센다


def test_no_hum_over_a_person_who_goes_on_talking():
    """1.5초쯤 쉬고 말을 이었다. 첫 글이 오기 전이라 대답은 아직 살아 있지만 사람 말을 「음,」으로 덮지 않는다."""
    c = _hummed()
    c.hear(Q)
    c.pass_(1.3)
    c.ev("voice", on=True)
    c.pass_(1)
    assert not c.out("hum")
    c.ev("voice", on=False)                                      # 기침이었다
    c.pass_(0.1)
    assert len(c.out("hum")) == 1


def test_the_apology_after_a_hum_does_not_hum_again():
    c = _hummed()
    c.hear(Q)
    c.f.auto = False                                             # 사과 말의 소리도 늦다
    c.pass_(call_room.NOANS + 5)
    assert len(c.out("hum")) == 1


def test_the_second_ear_waits_for_the_greeting():
    """엔진과 함께 올리면 첫마디가 늦는다. 한 번만 올린다."""
    c, up = Call(ready=False, again=True), []
    c.r.again.warm = lambda: up.append(c.r.s)        # `did` 에는 뜻을 견주는 쪽의 `warm` 도 적힌다
    c.ev("ready")
    c.pass_(1)
    assert up == []
    c.talk("듣고 있어요.")
    assert up == [] and c.r.s == "speak"
    c.pass_(5)
    assert up == ["listen"]
    c.pass_(5)
    assert up == ["listen"]


def test_a_handover_before_any_rest_still_brings_the_second_ear():
    c, up = Call(ready=False, again=True), []
    c.r.again.warm = lambda: up.append(1)
    c.r.listen(type("T", (), {"all": lambda _s: [type("L", (), {"u": 1})()]})())
    c.r.listen(type("T", (), {"all": lambda _s: [type("L", (), {"u": 2})()]})())
    assert up == [1]
