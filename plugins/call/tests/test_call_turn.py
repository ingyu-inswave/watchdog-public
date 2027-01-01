"""말 차례 판정 — 시간은 시험이 준다(0.05초 걸음). 엔진과 모델은 안 부른다."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import call_turn  # noqa: E402

STEP = 0.05


class Ear:
    """`Turn` 에 걸음마다 먹이고 (때, 사건) 을 모은다."""

    def __init__(self, pause=0.9):
        self.turn, self.i, self.got = call_turn.Turn(pause), 0, []

    @property
    def now(self):
        return round(self.i * STEP, 3)

    def run(self, secs, voiced, text=""):
        for _ in range(round(secs / STEP)):
            self.i += 1
            self.got += [(self.now, e) for e in self.turn.feed(self.now, voiced, text)]
        return self

    def kinds(self):
        return [e[0] for _t, e in self.got]

    def at(self, kind):
        return next(t for t, e in self.got if e[0] == kind)


def test_voice_after_quarter_second():
    e = Ear().run(1.0, False).run(0.2, True)
    assert e.got == []
    e.run(0.1, True)
    assert [x for _t, x in e.got] == [("voice", True)]


def test_onset_counts_the_first_window_too():
    """창 하나는 0.032초다. 첫 창을 안 세면 0.25초짜리 「네」 를 놓친다."""
    t, got = call_turn.Turn(0.9), []
    for i in range(1, 9):
        got += t.feed(i * 0.032, True, "")
    assert got == [("voice", True)]


def test_short_noise_is_nothing():
    assert Ear().run(0.2, True).run(3, False).got == []


def test_short_noises_far_apart_do_not_add_up():
    e = Ear()
    for _ in range(6):
        e.run(0.15, True).run(0.3, False)
    assert e.got == []


def test_part_only_when_text_changes():
    e = Ear().run(0.5, True).run(0.3, True, "지금").run(0.3, True, "지금 어디").run(0.2, True, "지금 어디")
    assert [x for _t, x in e.got] == [("voice", True), ("part", "지금"), ("part", "지금 어디")]


def test_early_then_end():
    e = Ear().run(1.0, True, "어디까지 했어?").run(2.0, False, "어디까지 했어?")
    assert e.kinds() == ["voice", "part", "early", "voice", "end"]
    assert e.at("early") == pytest.approx(1.3, abs=0.06)
    assert e.at("end") == pytest.approx(1.9, abs=0.06)
    assert e.got[-2:] == [(e.at("end"), ("voice", False)), (e.at("end"), ("end", "어디까지 했어?"))]


def test_text_that_only_shows_at_the_pause_is_a_part_first():
    """끼어들기를 `part` 로 판정하므로, 조용해진 뒤에 처음 나온 글도 `early` 앞에 `part` 로 먼저 간다."""
    e = Ear().run(0.4, True).run(1.0, False, "네")
    assert e.kinds() == ["voice", "part", "early", "voice", "end"]


def test_unfinished_waits_longer():
    e = Ear().run(1.0, True, "그거는 됐는데").run(3.0, False, "그거는 됐는데")
    assert e.at("end") == pytest.approx(2.5, abs=0.06)
    e = Ear(1.6).run(1.0, True, "그거는 됐는데").run(3.0, False, "그거는 됐는데")
    assert e.at("end") == pytest.approx(2.6, abs=0.06)


def test_resume_continues_the_same_talk():
    e = Ear().run(1.0, True, "지금").run(0.5, False, "지금").run(0.5, True, "지금 어디야").run(1.2, False, "지금 어디야")
    assert e.kinds() == ["voice", "part", "early", "resume", "part", "early", "voice", "end"]
    assert e.got[-1][1] == ("end", "지금 어디야")


def test_a_click_after_early_is_not_resume():
    """미리 물은 답을 버리면 대답이 2초 늦는다. 숨소리 한 번으로 버리지 않는다."""
    e = Ear().run(1.0, True, "지금").run(0.4, False, "지금").run(0.05, True, "지금").run(1.0, False, "지금")
    assert e.kinds() == ["voice", "part", "early", "voice", "end"]
    assert e.at("end") == pytest.approx(1.9, abs=0.06)


def test_no_words_is_voice_off_without_end():
    e = Ear().run(0.6, True).run(2.0, False)
    assert [x for _t, x in e.got] == [("voice", True), ("voice", False)]


def test_next_talk_starts_clean():
    e = Ear().run(1.0, True, "하나").run(1.0, False, "하나")
    n = len(e.got)
    e.run(1.0, False).run(1.0, True, "하나").run(1.0, False, "하나")
    assert e.kinds()[n:] == ["voice", "part", "early", "voice", "end"]


@pytest.mark.parametrize("text", ["그거는 됐는데", "그거는 됐는데.", "그리고", "시험은 돌리고", "머지하고", "그게 안 돼서", "음", "그러니까 어",
                                  "지금 음...", "내일 확인해서", "그건 아니지만", "다 했으니까", "그거 끝나면"])
def test_unfinished(text):
    assert call_turn.unfinished(text)


@pytest.mark.parametrize("text", ["", "됐는지 확인해 줘", "어디까지 했어?", "다 했어", "하라고 해 줘.", "그렇게 전해 달라고.", "모델 여섯 가운데",
                                  "지금 뭐 하는데?", "사무실에서", "고마워", "결과 보고", "처음"])
def test_not_unfinished(text):
    assert not call_turn.unfinished(text)


@pytest.mark.parametrize("text,want", [("취소에 취소해", "취소해"), ("네네", "네"), ("아니 아니", "아니"), ("그거 취소해 그거 취소해", "그거 취소해"),
                                       ("멈춰", "멈춰"), ("", ""), ("좋아.", "좋아."), ("네", "네")])
def test_once(text, want):
    assert call_turn.once(text) == want


@pytest.mark.parametrize("text,want", [("넷을 다 gออออ 둘이  남았어요.", "넷을 다 g 둘이 남았어요."), (" 去所 ", ""), ("PR 20%, 됐어?", "PR 20%, 됐어?")])
def test_clean(text, want):
    assert call_turn.clean(text) == want


SAID = "네, 넷까지 끝냈어요. 결정 카드가 하나 기다려요."


@pytest.mark.parametrize("heard", ["네 넷까지 끝냈어요", "결정카드가 하나", "까지 끝났어요 결정 카드가", "네"])
def test_echo(heard):
    assert call_turn.is_echo(heard, SAID)


@pytest.mark.parametrize("heard", ["아니 그거 말고", "잠깐만", "", "...", "결정은 내일 하자", "아"])
def test_not_echo(heard):
    assert not call_turn.is_echo(heard, SAID)


def test_nothing_spoken_is_no_echo():
    assert not call_turn.is_echo("네", "")


@pytest.mark.parametrize("text", ["취소", "취소해", "취소.", "그거 취소해 줘", "방금 거 취소", "아니 취소해 주세요.", "아, 잠깐만 취소할게요",
                                  "방금 말한 거 취소해", "지금 거는 취소하자", "취소 취소",
                                  "취소액", "취소에 취소해", "취소애", "취소했"])     # 뒷줄은 「취소해」를 받아쓰기가 적은 꼴이다
def test_cancel(text):
    assert call_turn.is_cancel(text)


@pytest.mark.parametrize("text", ["취소 단추 고쳐 줘", "취소하지 마", "취소됐어?", "회의 취소해 달라고 메일 써 줘", "취소가 안 돼", "", "그거",
                                  "취소해도 돼?", "취소액 화면 고쳐 줘", "취소에 걸리는 시간 줄여 줘", "취소했어?"])
def test_not_cancel(text):
    assert not call_turn.is_cancel(text)


def test_cut_ends_what_is_being_said():
    t = call_turn.Turn(0.9)
    assert t.cut("") == []
    for k in range(1, 6):
        t.feed(k / 10, True, "")
    assert t.cut("지금 뭐 해") == [("part", "지금 뭐 해"), ("voice", False), ("end", "지금 뭐 해")] and not t.on
    for k in range(6, 11):
        t.feed(k / 10, True, "")
    assert t.cut("") == [("voice", False)]


@pytest.mark.parametrize("first,second,want", [
    ("벌어", "잘 들려?", "잘 들려?"), ("", "잘 들려?", "잘 들려?"), ("", "그 안.", ""), ("", ".", ""), ("네", "네.", "네."),
    ("시험을 한 번 더 돌려 줘", "시험을.", "시험을 한 번 더 돌려 줘"), ("이천십칠 년 삼 월", "20십칠 년 3 월", "이천십칠 년 삼 월"), ("아무 말", "", "아무 말"),
    ("화면이 꺼지면 통화가 어떻게 되는지", "화면 이 꺼 지면 통 화가 어떻게 되 는지?", "화면이 꺼지면 통화가 어떻게 되는지?"),
    ("벌어 뭐 하고 있어", "보미야 뭐하 고 있어", "보미야 뭐 하고 있어")])
def test_better_of_two_ears(first, second, want):
    assert call_turn.better(first, second) == want


@pytest.mark.parametrize("first, second, want", [
    ("조언을 듣고 모든 표지판을 지키고", "조언을 듣고고 모든 표지판을 지키고", "조언을 듣고 모든 표지판을 지키고"),
    ("자동시스템을 통해", "자동 시스템템을 통해", "자동시스템을 통해"),
    ("바뀌었으면 좋겠어", "귀어졌으면 좋겠겠어.", "귀어졌으면 좋겠어."),
    ("이름은 너무 길어", "일부는은 너무 길어", "일부는 너무 길어"),        # 조사가 둘 겹쳤다
    ("지지난주에 했다", "지지난주에 했다.", "지지난주에 했다."),               # 앞의 귀도 그렇게 들었으면 둔다
    ("좋다 다시 해", "좋다 다시 해.", "좋다 다시 해."),
    ("우리는 은행에 갔다", "우리는 은행에 갔다.", "우리는 은행에 갔다."),
    ("", "네네 그렇게 해", "네네 그렇게 해")])                                    # 견줄 글이 없으면 그대로 둔다
def test_second_ear_stutter_is_dropped(first, second, want):
    """둘째 귀는 한 음절을 두 번 적을 때가 있다. 사람이 읽은 열두 문장에서 열 번, 진짜 통화에서 「좋겠겠어」 「연장장」."""
    assert call_turn.better(first, second) == want


@pytest.mark.parametrize("first, second, want", [
    ("벌어 봐", "잘 들려?", "벌어 봐"),                       # 둘째를 골랐다
    ("그거 배포하고 알려 줘", "네.", "네."),                    # 둘째가 뒷말을 잃어 앞을 골랐다
    ("잘 들려", "잘들려?", ""), ("좋겠어", "좋겠겠어", ""),     # 글자가 같다
    ("", "잘 들려", ""), ("", "네.", ""), ("하나", "", ""),
])
def test_the_ear_that_was_not_chosen(first, second, want):
    assert call_turn.other(first, second) == want
