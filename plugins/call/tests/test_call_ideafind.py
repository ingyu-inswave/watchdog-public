"""아이디어 통화의 찾기와 이어 가기(이슈 #20896 판 2 작업 3) — 답 끝의 찾기 줄을 떼어 맡기고, 닿은 것을 사람의 말과 생각을 안 끊고 전한다. 방은 `test_call_idearoom` 의 가짜 시계로 돈다."""
import hashlib
import os
import random
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_idea  # noqa: E402
import call_idearoom  # noqa: E402
import test_call_idearoom as base  # noqa: E402

NAMES = ["EdgeSquare", "관제소", "관제소 앱"]
ROW = {"kind": "이슈", "title": "#12 막힌 이슈 한 장", "href": "/issues/12", "text": "닫힘 · 까닭과 누를 것을 모아 보인다"}
ASK = "비슷한 거 이미 있지 않나"
SEED = {"ref": "u1", "kind": "rec", "line": "오늘 13:10 녹음", "text": "결정 카드를 하루에 다섯 개만 본다. " * 20}


class Finder:
    """`call_find.Finder` 대역. 닿는 때를 시험이 정한다."""
    names = NAMES

    def __init__(self, limit=20):
        self.jobs, self.closed, self.limit = [], 0, limit

    def ask(self, words, repo, asked, on_find):
        if len(self.jobs) >= self.limit:
            return None
        self.jobs.append((words, repo, asked, on_find))
        return len(self.jobs)

    def close(self):
        self.closed += 1

    @staticmethod
    def warm():
        pass

    @staticmethod
    def clean(words):
        if "가릴 것" in words:
            raise ValueError
        return words


class Call(base.Call):
    def __init__(self, finder=True, seed=None, **kw):
        self.finder = Finder() if finder is True else finder
        room = call_idearoom.IdeaRoom
        call_idearoom.IdeaRoom = lambda *a, **k: room(*a, finder=self.finder, seed=seed, **k)
        try:
            super().__init__(**kw)
        finally:
            call_idearoom.IdeaRoom = room

    def land(self, n=-1, s="done", rows=(ROW,), text="", miss="", repo=None):
        n = n if n > 0 else len(self.finder.jobs)
        words, named, asked, on = self.finder.jobs[n - 1]
        on({"id": n, "s": s, "q": words, "repo": named if repo is None else repo, "asked": asked, "rows": [dict(r) for r in rows], "text": text, "miss": miss})
        self.r.pump()

    def finds(self, at=0):
        return [{k: v for k, v in i.items() if k != "t"} for i in self.log[at:] if i["t"] == "find"]

    def owed(self):
        return [h.q for h in self.r.finds.values() if h.owe]

    def asked(self, words="막힌 이슈", text=ASK, land=False):
        """사람이 묻고 「찾아볼게요」를 듣는다."""
        self.hear(text)
        self.answer(f"찾아볼게요.\n[찾기] {words}")
        assert self.says()[-1] == ("answer", "찾아볼게요.")           # 물은 말이라 바로 말한다
        while self.r.ans is not None:
            self.pass_(0.1)
        if land:
            self.land()


# ── 찾기 줄 ──
@pytest.mark.parametrize("text, said, find", [
    ("찾아볼게요.\n[찾기] 막힌 이슈", "찾아볼게요.", ("막힌 이슈", "")),
    ("찾아볼게요. [찾기 관제소] 막힌 이슈", "찾아볼게요.", ("막힌 이슈", "관제소")),
    ("[찾기 관제소 앱] 위젯\n[듣기]", "[듣기]", ("위젯", "관제소 앱")),
    ("[듣기]\n[찾기] 위젯", "[듣기]", ("위젯", "")),
    ("[듣기] [찾기] 「막힌 이슈」", "[듣기]", ("막힌 이슈", "")),
    ("[찾기] 막힌 이슈 [듣기]", "[듣기]", ("막힌 이슈", "")),
    ("세 장이면 돼요.\n[찾기] 하나\n[찾기] 둘", "세 장이면 돼요.", ("하나", "")),
    ("세 장이면 돼요.\n[찾기]", "세 장이면 돼요.", None),
    ("[찾기] [듣기]", "[듣기]", None),
    ("[찾기 막힌 이슈]", "", ("막힌 이슈", "")),
    ("[찾기 관제소 막힌 이슈]", "", ("막힌 이슈", "관제소")),
    ("[찾기 관제소] [막힌 이슈]", "", ("막힌 이슈", "관제소")),
    ("[찾기: 관제소] \"막힌 이슈\"", "", ("막힌 이슈", "관제소")),
    ("(찾기) 막힌 이슈", "", ("막힌 이슈", "")),
    ("[찾기 막힌 이슈", "", ("막힌 이슈", "")),
    ("찾기: 막힌 이슈", "", ("막힌 이슈", "")),
    ("[찾기]\n막힌 이슈", "", ("막힌 이슈", "")),
    ("[찾기]\n그건 몰라요.", "그건 몰라요.", None),
    ("[찾기] 결정 카드, 급한 정도", "", ("결정 카드 / 급한 정도", "")),
    ("[찾기 관제소] 바뀐 시험 / 「시험 배포」/전체 시험", "", ("바뀐 시험 / 시험 배포 / 전체 시험", "관제소")),
    ("[찾기] 하나 / 둘 / 셋 / 넷 / 다섯 / 하나", "", ("하나 / 둘 / 셋 / 넷", "")),
    ("[찾기] 막힌 이슈를 찾아볼게요.", "", ("막힌 이슈", "")),
    ("[찾기] 막힌 이슈. 그런데 아침엔 안 봐도 돼요.", "그런데 아침엔 안 봐도 돼요.", ("막힌 이슈", "")),
    ("[찾기 모르는 곳] 막힌 이슈", "", ("막힌 이슈", "모르는 곳")),
    ("찾기만 하면 돼요.", "찾기만 하면 돼요.", None),
    ("", "", None),
])
def test_the_line_is_taken_off(text, said, find):
    rest, got = call_idea.take_find(text, NAMES)
    assert (rest.strip(), got) == (said, find)


@pytest.mark.parametrize("finder", [True, None])
@pytest.mark.parametrize("text", ["세 장이면 돼요.\n[찾기] 막힌 이슈", "세 장이면 돼요. [찾기 관제소] 막힌 이슈", "[찾기] 막힌 이슈\n세 장이면 돼요.", "세 장이면 돼요.\n**[찾기]** 막힌 이슈\n[찾기] 둘", "세 장이면 돼요.\n[찾기] 「」"])
def test_the_line_is_never_spoken_nor_kept(text, finder):
    c = Call(finder)
    c.hear(base.SAID)
    c.answer(text)
    c.pass_(6, step=0.1)
    assert c.says()[-1] == ("answer", "세 장이면 돼요.")
    assert not [1 for r in c.f.rows.values() if "찾기" in r["text"] or "막힌" in r["text"]] and "찾기" not in str(c.did("say"))
    assert len(c.finds()) == (1 if finder and "「」" not in text else 0)


def test_a_lone_line_is_silence_not_an_apology():
    c = Call()
    at = len(c.log)
    c.hear(base.SAID)
    c.answer("[찾기] 결정 카드")
    c.pass_(12)
    assert c.says(at) == [] and c.finder.jobs[0][:3] == ("결정 카드", "", False) and c.r.s == "quiet"
    c.hear(base.SAID)
    c.answer("[찾기]")
    c.pass_(6)
    assert c.says(at) == [] and len(c.finder.jobs) == 1


def test_a_lone_line_to_a_question_says_it_is_looking():
    c = Call()
    c.hear(ASK + "?")
    c.answer("[찾기] 막힌 이슈")
    assert c.says()[-1] == ("note", "찾아볼게요.") and c.finder.jobs[0][2] is True


def test_the_ask_button_with_a_lone_line_is_not_asked_twice():
    c = Call()
    c.hear(ASK)
    c.answer("[듣기]")
    n = len(c.f.asks)
    c.act("ask", seq=0)
    c.answer("[찾기] 막힌 이슈")
    assert c.says()[-1] == ("note", "찾아볼게요.") and len(c.f.asks) == n + 1


def test_an_answer_made_early_looks_only_when_it_is_used():
    c = Call()
    c.ev("part", text=ASK + "?")
    c.ev("early", text=ASK + "?")
    c.answer("찾아볼게요.\n[찾기] 막힌 이슈")
    assert c.finder.jobs == []
    c.ev("end", text=ASK + "?")
    assert len(c.finder.jobs) == 1 and c.says()[-1] == ("answer", "찾아볼게요.")


# ── 누가 바란 찾기인가 ──
@pytest.mark.parametrize("text, answer, asked", [
    (ASK, "모르겠어요.\n[찾기] 가", True), ("그거 한번 찾아봐", "네.\n[찾기] 가", True), (base.SAID, "한번 찾아볼게요.\n[찾기] 가", True),
    (base.SAID, "세 장이면 돼요.\n[찾기] 가", False), ("이거 어떻게 생각해", "다섯 장이요.\n[찾기] 가", False), (ASK, "[듣기]\n[찾기] 가", False)])
def test_who_wanted_it(text, answer, asked):
    c = Call()
    c.hear(text)
    c.answer(answer)
    assert c.finder.jobs[0][2] is asked and bool(c.owed()) is asked


# ── 화면 ──
def test_what_the_screen_gets():
    c = Call()
    c.hear(ASK)
    c.answer("찾아볼게요.\n[찾기 관제소] 막힌 이슈")
    assert c.finds() == [{"id": 1, "s": "look", "q": "막힌 이슈"}]
    c.land(s="titles")
    c.land(text="관제소에 있어요.")
    row = ROW
    assert c.finds()[1:] == [{"id": 1, "s": "titles", "q": "막힌 이슈", "rows": [row], "text": "", "miss": ""},
                             {"id": 1, "s": "done", "q": "막힌 이슈", "rows": [row], "text": "관제소에 있어요.", "miss": ""}]
    kept = [i for i in c.r._bufs[c.r.cid].items if i["t"] == "find"]
    assert [i["s"] for i in kept] == ["done"]                   # 다시 붙은 화면은 찾기마다 마지막 것 하나를 받는다


def test_a_find_pushed_out_of_a_long_call_comes_back_on_attach():
    c = Call()
    c.asked(land=True)
    items = c.r._bufs[c.r.cid].items
    items.clear()
    c.r._post("link", c.r.cid, 1)
    c.r.pump()
    assert [(i["t"], i["s"]) for i in items if i["t"] == "find"] == [("find", "done")]


def test_the_next_device_gets_what_was_found():
    c = Call()
    c.asked(land=True)
    c.r._post("take", "노트북", type("Box", (), {"put": lambda self, x: None})())
    c.r.pump()
    assert [i["q"] for i in c.r._bufs[c.r.cid].items if i["t"] == "find"] == ["막힌 이슈"]


# ── 상태 한 장 ──
def test_a_find_rides_once_with_the_next_question_and_again_in_a_fresh_one():
    c = Call()
    c.hear(base.SAID)
    c.answer("세 장이면 돼요.\n[찾기] 막힌 이슈")
    c.pass_(6)
    c.land()
    c.hear("그리고 저녁에 보자")
    s = c.sheet()
    assert "막힌 이슈 한 장" in s and "#12" not in s and "까닭과 누를 것을" in s and "사람이 물어서" not in s
    c.answer("[듣기]")
    c.hear("아침 말고")
    assert "찾은 것" not in c.sheet()
    c.answer("[듣기]")
    c.hear("그렇지")
    assert "막힌 이슈 한 장" in c.sheet(fresh=True)


def test_a_question_dropped_before_it_was_written_does_not_swallow_the_find():
    c = Call()
    c.asked(land=True)
    c.hear("그거 말고")                     # 적히기 전에 버려진다
    c.hear("아까 그거")
    assert "막힌 이슈 한 장" in c.sheet()


@pytest.mark.parametrize("got, want, never", [
    (dict(rows=()), "비슷한 제목은 없다", "못"),
    (dict(rows=(), miss="색인"), "못 찾아봤다. 있는지 없는지 모른다", "없다."),
    (dict(rows=(), miss="밀림"), "못 찾아봤다. 있는지 없는지 모른다", "없다."),
    (dict(rows=(), miss="실패"), "못 찾아봤다. 있는지 없는지 모른다", "없다."),
    (dict(rows=(), miss="시간초과", repo="관제소"), "코드는 못 읽었다", "못 찾아봤다"),
    (dict(miss="녹음"), "녹음은 못 봤다", "못 찾아봤다"),
    (dict(miss="색인"), "나머지 기록은 못 찾아봤다", "비슷한 제목은 없다"),
    (dict(text="두 군데에 있어요.", repo="관제소"), "관제소의 코드를 읽은 것: 두 군데에 있어요.", "못")])
def test_absent_and_unseen_read_differently(got, want, never):
    c = Call()
    c.asked()
    c.land(**got)
    c.hear("그래서")
    found = c.sheet().partition("[찾은 것]")[2].replace(call_idea.OWED, "")
    assert want in found and never not in found.replace("코드는 못 읽었다", "" if never == "못" else "코드는 못 읽었다")


def test_still_looking_is_said_so():
    c = Call()
    c.asked()
    c.hear("찾았어")
    assert "아직 찾는 중" in c.sheet()


def test_the_resent_finds_are_bounded():
    talk, row = call_idea.Talk(), dict(ROW, title="가" * 90, text="나" * 160)
    finds = [{"id": n, "s": "done", "q": f"말{n}", "repo": "", "asked": False, "owe": False, "rows": [row] * 6, "text": "다" * 400, "miss": ""} for n in range(20)]
    s = talk.sheet([], fresh=True, finds=finds)
    assert len(s) < call_idea.FOUND_MAX + 400 and "「말19」" in s and "「말0」" not in s


# ── 전하기 ──
def test_an_asked_find_is_told_once_when_all_is_quiet():
    c = Call()
    c.asked()
    n, at = len(c.f.asks), len(c.log)
    c.land(s="titles")
    c.pass_(3)
    assert len(c.f.asks) == n                               # 제목만 닿았다
    c.land(text="있어요.")
    c.pass_(0.5, step=0.1)
    assert len(c.f.asks) == n + 1 and "막힌 이슈" in c.f.asks[-1][0] and "막힌 이슈 한 장" in c.sheet()
    c.answer("막힌 이슈 화면이 있어요.")
    c.pass_(20)
    assert c.says(at) == [("answer", "막힌 이슈 화면이 있어요.")] and c.owed() == [] and len(c.f.asks) == n + 1


def test_a_find_of_its_own_never_makes_it_speak():
    c = Call()
    c.hear(base.SAID)
    c.answer("[듣기]\n[찾기] 막힌 이슈")
    n, at = len(c.f.asks), len(c.log)
    c.land()
    c.pass_(60)
    assert len(c.f.asks) == n and c.says(at) == []


def test_it_rides_with_the_answer_to_what_they_are_saying():
    c = Call()
    c.asked()
    c.ev("part", text="그리고 나는")
    c.land()
    c.pass_(0.5, step=0.1)
    n = len(c.f.asks)
    c.ev("end", text="그리고 나는 아침에만 보고 싶어")
    assert len(c.f.asks) == n + 1 and call_idea.OWED in c.sheet()
    c.answer("막힌 이슈 화면이 이미 있어요.")
    c.pass_(20)
    assert c.owed() == [] and len(c.f.asks) == n + 1


def test_a_find_in_a_dropped_answer_is_still_owed():
    c = Call()
    c.asked(land=True)
    c.hear("나는 아침에만 보면 좋겠어")
    c.sheet()
    c.answer("이미 있어요.")
    at = len(c.log)
    c.pass_(0.5, step=0.1)
    c.hear("저녁에는 안 보고")                  # 소리 나기 전에 이어 말했다
    assert c.says(at) == [] and c.owed() == ["막힌 이슈"]
    s = c.sheet()
    assert "앞에 적은 찾은 것" in s and call_idea.OWED in s and "누를 것을" not in s
    c.answer("[듣기]")                          # 덜 끝난 말이라 안 말했다. 아직 빚이다
    c.pass_(7, step=0.1)
    n = len(c.f.asks)
    c.pass_(1.5, step=0.1)
    assert len(c.f.asks) == n + 1 and c.r.ans.stage == "find"


def test_an_answer_cut_in_its_first_words_leaves_it_owed():
    c = Call()
    c.asked(land=True)
    c.pass_(1.2, step=0.1)
    c.sheet()
    c.answer("막힌 이슈 화면이 이미 있어요. 까닭도 보여요.")
    c.pass_(0.2, step=0.1)
    c.ev("part", text="아니 잠깐만")
    assert c.owed() == ["막힌 이슈"]
    c.ev("end", text="아니 잠깐만")
    c.answer("[듣기]")
    c.pass_(8.5, step=0.1)
    c.sheet()
    c.answer("막힌 이슈 화면이 이미 있어요. 까닭도 보여요.")
    c.pass_(1.3, step=0.1)                        # 첫 문장은 들었다
    c.ev("part", text="아 그거")
    assert c.owed() == []


def test_a_thought_pause_is_not_broken():
    """덜 끝난 말 뒤의 침묵은 생각하는 중이다."""
    c = Call()
    c.asked()
    c.hear("근데 그 스무 개 중에서")
    c.answer("[듣기]")
    n = len(c.f.asks)
    c.land()
    c.pass_(6.5, step=0.1)
    assert len(c.f.asks) == n
    c.ev("voice", on=True)
    c.pass_(3, step=0.1)
    assert len(c.f.asks) == n                     # 소리가 나기 시작했으면 때가 지났어도 기다린다
    c.ev("part", text="그중에서")
    c.ev("voice", on=False)
    c.pass_(0.5, step=0.1)
    assert len(c.f.asks) == n


def test_words_while_it_is_being_told_come_first():
    c = Call()
    c.asked(land=True)
    c.pass_(1.2, step=0.1)
    assert c.r.ans.stage == "find"
    at = len(c.log)
    c.ev("voice", on=True)
    c.answer("이미 있어요.")
    c.pass_(1, step=0.1)
    assert c.says(at) == []                       # 소리가 나기 시작했다. 말인지 본다
    c.ev("part", text="그리고")
    assert c.r.ans is None and c.owed() == ["막힌 이슈"]


def test_stop_while_it_is_being_told_is_the_end_of_it():
    """「멈춤」을 눌렀는데 1초 뒤에 같은 것을 또 말하면 안 멈추는 통화다. 말로 끼어든 것은 다르다 — 아직 답을 바란다."""
    c = Call()
    c.asked(land=True)
    c.pass_(1.2, step=0.1)
    c.answer("막힌 이슈 화면이 이미 있어요. 까닭도 보여요.")
    c.pass_(0.2, step=0.1)
    n, at = len(c.f.asks), len(c.log)
    assert c.r.ans.out and c.owed() == ["막힌 이슈"]
    c.r._act("stop", {}, c.f.t)
    c.r.pump()
    c.pass_(30, step=0.5)
    assert c.owed() == [] and len(c.f.asks) == n and c.says(at) == []


def test_stop_while_the_telling_is_still_being_made_is_the_end_of_it():
    c = Call()
    c.asked(land=True)
    c.pass_(1.2, step=0.1)
    n = len(c.f.asks)
    assert c.r.ans.stage == "find" and not c.r.ans.out
    c.r._act("stop", {}, c.f.t)
    c.pass_(30, step=0.5)
    assert c.owed() == [] and len(c.f.asks) == n


def test_stop_on_the_promise_still_gets_the_answer():
    """「찾아볼게요」를 멈춘 것은 답을 안 듣겠다는 것이 아니다."""
    c = Call()
    c.hear(ASK)
    c.answer("찾아볼게요.\n[찾기] 막힌 이슈")
    assert c.r.ans.out
    c.r._act("stop", {}, c.f.t)
    c.r.pump()
    c.land()
    c.pass_(1.5, step=0.1)
    assert c.owed() == ["막힌 이슈"] and c.r.ans.stage == "find"


def test_a_spoken_interruption_keeps_it_owed():
    c = Call()
    c.asked(land=True)
    c.pass_(1.2, step=0.1)
    c.answer("막힌 이슈 화면이 이미 있어요. 까닭도 보여요.")
    c.pass_(0.2, step=0.1)
    c.ev("part", text="아니 잠깐만")
    c.ev("end", text="아니 잠깐만")
    c.answer("[듣기]")
    c.pass_(9, step=0.1)
    assert c.owed() == ["막힌 이슈"] and c.r.ans.stage == "find"


def test_steady_noise_does_not_hold_it_back_forever():
    """글 없는 소리가 안 멎는다(길, 차 안). 말이 나오기 시작했으면 소리가 얼마나 길든 기다린다."""
    c = Call()
    c.asked()
    c.ev("voice", on=True)
    c.land()
    n = len(c.f.asks)
    c.pass_(call_idearoom.NOISE - 1, step=0.1)
    assert len(c.f.asks) == n
    c.pass_(2, step=0.1)
    assert len(c.f.asks) == n + 1 and c.r.ans.stage == "find"
    c.answer("이미 있어요.")
    c.pass_(call_idearoom.NOISE + 1, step=0.1)
    assert c.says()[-1] == ("answer", "이미 있어요.")
    c = Call()
    c.asked()
    c.ev("voice", on=True)
    c.ev("part", text="그리고 나는")
    c.land()
    n = len(c.f.asks)
    c.pass_(8, step=0.1)
    assert len(c.f.asks) == n


@pytest.mark.parametrize("reply", [dict(text="[듣기]"), dict(text="", err="model")])
def test_a_telling_that_never_speaks_gives_up(reply):
    c = Call()
    c.asked(land=True)
    n, at = len(c.f.asks), len(c.log)
    for _ in range(6):
        c.pass_(6)
        if c.r.ans is not None and not c.r.ans.done:
            c.answer(**reply)
    assert len(c.f.asks) == n + call_idearoom.RETELL and c.says(at) == [("note", call_idearoom.SHOWN)] and c.owed() == []


def test_what_never_reached_the_screen_is_not_said_to_be_there():
    """횟수를 다 썼거나 가려서 못 찾은 것은 화면에 안 선다."""
    def give_up(c):
        c.pass_(1.5, step=0.1)
        at = len(c.log)
        for _ in range(6):
            c.pass_(6)
            if c.r.ans is not None and not c.r.ans.done:
                c.answer("[듣기]")
        assert c.owed() == []
        return c.says(at)
    c = Call()
    c.asked("가릴 것")
    assert give_up(c) == [("note", call_idearoom.UNSEEN)] and c.finds() == []
    c = Call(Finder(limit=1))
    c.asked()
    c.asked("결정 카드", "결정 카드 얘기한 적 있나")
    c.land(1)
    assert give_up(c) == [("note", call_idearoom.HALF)]


def test_a_promise_that_cannot_be_kept_is_told():
    """스무 번을 다 썼다. 찾아보겠다고 했으니 못 찾는다고 말한다."""
    c = Call(Finder(limit=0))
    c.asked()
    c.pass_(1.5, step=0.1)
    assert c.r.ans.stage == "find" and "못 찾아봤다" in c.sheet() and c.finds() == []


def test_words_that_could_not_be_scrubbed_go_nowhere():
    c = Call()
    c.asked("가릴 것")
    c.pass_(1.5, step=0.1)
    assert c.finder.jobs == [] and c.finds() == [] and "못 찾아봤다" in c.sheet() and "가릴 것" not in c.sheet() + c.f.asks[-1][0]


# ── 같은 것을 두 번 ──
def test_the_same_thing_is_not_searched_twice():
    c = Call()
    c.hear(base.SAID)
    c.answer("세 장이면 돼요.\n[찾기] 막힌 이슈")
    c.pass_(6)
    c.asked("이슈 막힌")                           # 혼자 찾던 것을 이제 사람이 묻는다
    assert len(c.finder.jobs) == 1 and c.owed() == ["막힌 이슈"]
    c.land()
    c.pass_(1.5, step=0.1)
    c.answer("있어요.")
    c.pass_(6)
    assert c.owed() == []
    c.asked()                                       # 또 물었다. 가진 것으로 답한다
    c.pass_(1.5, step=0.1)
    assert len(c.finder.jobs) == 1 and c.r.ans.stage == "find"
    c.answer("아까 그 화면이에요.\n[찾기] 막힌 이슈")
    c.pass_(30)
    assert c.owed() == [] and len(c.finder.jobs) == 1


def test_one_shared_phrase_is_the_same_search_and_the_first_is_shown():
    c = Call()
    c.asked("막힌 이슈 / 답 대기 / 카드", land=True)
    assert c.finds()[-1]["q"] == "막힌 이슈" and c.finder.jobs[0][0] == "막힌 이슈 / 답 대기 / 카드"
    while c.r.ans is None or not c.r.ans.done:
        c.pass_(0.1)
        if c.r.ans is not None:
            c.answer("있어요.")
    c.pass_(6)
    c.asked("대기 답 / 멈춤")
    assert len(c.finder.jobs) == 1
    c.asked("카드 / 화면 색")                       # 한 낱말만 같은 것은 딴것이다
    assert len(c.finder.jobs) == 2


def test_no_issue_number_reaches_the_partner():
    c = Call()
    c.asked()
    c.land(rows=(dict(ROW, title="#3 통화 화면", text="이슈 3 · #20706 을 고친 뒤. 이슈 7건을 봤다"),), text="이슈 20706 이 그것이에요.", repo="관제소")
    c.hear("그래서")
    s = c.sheet()
    assert "통화 화면" in s and "20706" not in s and "#3" not in s and "이슈 3 " not in s and "이슈 7건" in s


def test_a_failed_search_may_be_tried_again():
    c = Call()
    c.asked()
    c.land(rows=(), miss="색인")
    c.pass_(1.5)
    c.answer("지금은 못 찾아봤어요.")
    c.pass_(6)
    c.asked()
    assert len(c.finder.jobs) == 2


def test_its_own_search_never_pushes_out_an_asked_one():
    c = Call()
    c.asked()
    c.hear(base.SAID)
    c.answer("세 장이면 돼요.\n[찾기] 결정 카드")
    assert len(c.finder.jobs) == 1


def test_two_asked_finds_are_told_together():
    c = Call()
    c.asked()
    c.asked("결정 카드")
    c.land(1)
    c.land(2)
    c.pass_(1.5, step=0.1)
    assert "「막힌 이슈」, 「결정 카드」" in c.f.asks[-1][0]
    c.answer("둘 다 있어요.")
    c.pass_(10)
    assert c.owed() == []


# ── 선 10초와 끝 ──
def test_nothing_happens_while_parked_and_it_is_kept_after():
    c = Call()
    c.asked()
    c.act("end")
    n, at = len(c.f.asks), len(c.finds())
    c.land()
    c.pass_(5)
    assert len(c.f.asks) == n and len(c.finds()) == at
    c.act("back")
    assert c.finds()[at:][0]["s"] == "done"
    c.pass_(2, step=0.1)
    assert len(c.f.asks) == n + 1 and c.r.ans.stage == "find"


def test_the_end_closes_the_finder_and_drops_what_lands():
    c = Call()
    c.asked(land=True)
    c.hear(base.SAID)
    c.answer("[듣기]\n[찾기] 결정 카드")
    c.act("end", why="hidden")
    at = len(c.log)
    c.land()
    c.pass_(5)
    assert c.finder.closed == 1 and c.finds(at) == [] and c.r.found() == [{"title": ROW["title"], "href": ROW["href"]}]


def test_the_trace_has_numbers_and_no_words():
    class Trace(call_idearoom.call_room.NoTrace):
        rows = []

        def note(self, kind, **nums):
            self.rows.append((kind, nums))
    c = Call(trace=Trace())
    c.asked()
    c.pass_(2)
    c.land(miss="녹음")
    got = [n for k, n in Trace.rows if k == "find"]
    assert got == [{"secs": got[0]["secs"], "asked": True, "rows": 1, "code": False, "text": False, "miss": "녹음"}] and got[0]["secs"] >= 2


# ── 안 찾는 통화는 판 1 그대로다 ──
def test_without_finding_every_word_to_the_model_is_as_before():
    """판 1 의 지시문을 일부러 고칠 때만 이 값을 바꾼다."""
    words = [call_idea.system(n, t) for n in ("아르고", "") for t in ("less", "normal", "more")] + [call_idea.tail(), *call_idea.greeting("아르고"), *call_idea.greeting("")]
    assert hashlib.sha256("\0".join(words).encode()).hexdigest() == "28b7936b6a82970fc893d1138277e602f18dfb9ec806e0b98571c644c5b2dc6d"
    assert call_idea.system("아르고", "more", "off", NAMES) == call_idea.system("아르고", "more", "모르는 값") == call_idea.system("아르고", "more")
    sheets = []
    for finder in (Finder(), None):
        c = Call(finder)
        c.r.sheet.clock = lambda: 1_800_000_000.0
        c.r.sheet.began = 1_800_000_000.0
        c.hear(base.SAID)
        sheets.append((c.sheet(), c.f.asks[-1][0]))
        assert sheets[-1][0].split("\n")[0] == "[상태 한 장]" and "찾은 것" not in sheets[-1][0] and "이어 가는" not in sheets[-1][0]
    assert sheets[0] == sheets[1]


@pytest.mark.parametrize("find, repos, code", [("code", NAMES, True), ("code", [], False), ("issues", NAMES, False)])
def test_what_it_may_look_into(find, repos, code):
    s = call_idea.system("아르고", "normal", find, repos)
    assert "[찾기] 막힌 이슈" in s and "cannot look anything up" not in s and not [x for x in ("<facts>", "<code>", "<repo>", "<names>", "<one>") if x in s]
    assert ("「관제소 앱」" in s and "[찾기 EdgeSquare]" in s) is code and "[찾기]" in call_idea.tail(find) and "[듣기]" in call_idea.tail(find)


# ── 아무 차례로나 ──
@pytest.mark.parametrize("seed", range(80))
def test_any_order_tells_what_was_asked_and_never_over_words(seed):
    """말, 답, 소음, 찾기의 도착, 끝내기를 아무렇게나 섞는다. 빚은 들려준 뒤에만 사라지고, 사람이 말한 바로 뒤에는 찾은 것을 꺼내지 않는다."""
    d = random.Random(seed)
    c = Call(**{"call.barge": d.choice(["voice", "tap"])})
    c.f.secs, words, answered, landed, spoke = 0.7, 0, {0}, set(), c.f.t

    def say():
        nonlocal words, spoke
        words += 1
        c.hear(f"말{words}" + d.choice(["", " 이미 있지 않나", "인데", " 어떻게 생각해"]))
        spoke = c.f.t

    def reply():
        left = [i for i in range(len(c.f.asks)) if i not in answered]
        if left:
            answered.add(left[-1])
            c.sheet(left[-1], fresh=d.random() < .1)
            c.answer(d.choice(["[듣기]", "답이에요.", "찾아볼게요.\n[찾기] 가%d" % d.randrange(6), "[듣기]\n[찾기] 나%d" % d.randrange(6), "[찾기] 다", ""]), n=left[-1], err=d.choice(["", "", "", "model"]))

    def land():
        left = [n for n in range(1, len(c.finder.jobs) + 1) if n not in landed]
        if left:
            landed.add(left[0])
            c.land(left[0], miss=d.choice(["", "", "색인"]), rows=d.choice([(ROW,), ()]))

    def noise():
        c.ev("voice", on=d.random() < .5)
    for _ in range(60):
        n = len(c.f.asks)
        d.choice([say] * 4 + [reply] * 6 + [land] * 3 + [noise, lambda: c.act("end"), lambda: c.act("back"), lambda: c.act("back"), lambda: c.act("stop")])()
        for _step in range(d.choice([0, 2, 5, 10, 30])):
            c.pass_(0.1)
            if len(c.f.asks) > n and c.f.asks[-1][0].startswith("(사람이 찾아봐"):
                assert c.f.t - spoke >= call_idearoom.AFTER - 0.01
            n = len(c.f.asks)
        if c.r.ended:
            break
    if not c.r.ended:
        c.act("back")
        c.ev("voice", on=False)
        while len(landed) < len(c.finder.jobs):
            land()
        for _ in range(40):
            c.pass_(3, step=0.5)
            if c.r.ans is not None and not c.r.ans.done:
                c.sheet()
                c.answer("이렇대요.")
        assert c.owed() == []
    assert not [1 for r in c.f.rows.values() if "찾기]" in r["text"]]


# ── 이어 가기 ──
def test_the_card_of_a_call_shows_only_what_the_person_said():
    """「상대:」가 카드에 그대로 나왔다. 정리된 통화의 글에는 줄머리가 없고, 녹음의 「나: 」는 사람이 한 말 그대로다."""
    seed = {"ref": "c1", "kind": "call", "line": "어제 21:32 통화", "text": "상대: 네, 듣고 있어요.\n나: 귀로만 듣는다.\n상대: 왜요?\n나: 운전하니까."}
    assert call_idearoom.seed_of(seed)["head"] == "귀로만 듣는다.\n운전하니까."
    assert call_idearoom.seed_of({**seed, "text": "정리한 글이다."})["head"] == "정리한 글이다."
    assert call_idearoom.seed_of({**seed, "kind": "rec", "text": "할 일\n나: 청소"})["head"] == "할 일\n나: 청소"


def test_a_call_that_goes_on_from_a_text():
    c = Call(seed=SEED, ready=False)
    ask, _s, _d, _sheet, _l = c.f.asks[0]
    assert "이어 가는 글" in ask and "물음" in ask
    s = c.sheet(0)
    assert s.index("오늘 13:10 녹음") < s.index("이 통화에서 오간 말") and SEED["text"].strip() in s
    c.ev("ready")
    c.answer("다섯 개를 누가 골라요?")
    assert c.says() == [("note", "다섯 개를 누가 골라요?")]
    assert c.r.now()["seed"] == {"ref": "u1", "kind": "rec", "line": "오늘 13:10 녹음", "head": SEED["text"][:200]}
    c.pass_(5)
    c.hear(base.SAID)
    assert "이어 가는 글" not in c.sheet()
    c.answer("[듣기]")
    c.hear(base.SAID)
    assert SEED["text"].strip() in c.sheet(fresh=True)


def test_a_late_first_question_gives_way_to_a_short_hello():
    c = Call(seed=SEED, ready=False)
    c.ev("ready")
    c.pass_(5)
    assert c.says() == [("note", "네, 이어서 들을게요.")]
    assert "seed" not in Call().r.now()


def test_whose_words_the_text_of_a_call_has():
    said = {**SEED, "kind": "call", "text": "나: 다섯 개만 본다\n상대: 나머지는요?"}
    assert "네가 지난 통화에서 한 말" in call_idea.Talk(seed=said).sheet([]) and "네가 지난 통화" not in call_idea.Talk(seed=SEED).sheet([])
