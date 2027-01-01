"""아이디어 통화의 지시문과 상태 한 장(이슈 #20896 설계 4.3). 말의 질은 진짜 모델로 따로 재고, 여기서는 진짜 claude 를 안 띄운다."""
import os
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_idea  # noqa: E402
from call_idea import SILENT, Talk, greeting, silent, system  # noqa: E402

LEVELS = ("less", "normal", "more")


def me(text):
    return {"who": "me", "text": text, "cut": None}


def it(text, cut=None):
    return {"who": "call", "text": text, "cut": cut}


def body(sheet):
    """머리(때를 적은 줄까지)를 뺀 오간 말."""
    return [ln for ln in sheet.split("\n") if ln.startswith(("사람: ", "너: ", "너(", "("))]


def test_levels_differ():
    assert len({system("아르고", t) for t in LEVELS}) == 3
    assert system("아르고", "모르는 값") == system("아르고") == system("아르고", "normal")     # 설정이 낡은 값을 들고 있어도 통화는 된다


@pytest.mark.parametrize("name", ["아르고", "준"])
def test_name(name):
    for t in LEVELS:
        assert f"You are {name}," in system(name, t) and "{" not in system(name, t)
    assert name in greeting(name)[0]


def test_no_name():
    for name in ("", "  ", None):
        s = system(name)
        assert "아르고" not in s and "None" not in s and "You are ," not in s and "{" not in s
        assert "  " not in greeting(name)[0]


def test_odd_name_is_plain_text():
    assert "You are {준} 둘," in system("{준}\n둘")       # 설정에서 온 글이 지시문의 줄이나 자리표시자가 되지 않는다


@pytest.mark.parametrize("name", ["아르고", ""])
def test_words_people_never_hear(name):
    for text in (*(system(name, t) for t in LEVELS), *greeting(name), call_idea.TAIL):
        assert "세션" not in text and "상대" not in text and "[찾기]" not in text
    assert all(SILENT in system(name, t) for t in LEVELS) and SILENT in call_idea.TAIL


def test_greeting():
    ask, spare = greeting("아르고")
    assert spare == "네, 듣고 있어요." and spare in ask and ask.startswith("(") and ask.endswith(")")


def test_sheet_first_is_whole():
    s = Talk("아르고", clock=lambda: 0).sheet([me("카드가  많아\n아침마다"), it("몇 장이에요?")])
    assert s.startswith("[상태 한 장]") and "너의 이름: 아르고" in s and "앞부분은 줄였다" not in s
    assert body(s) == ["사람: 카드가 많아 아침마다", "너: 몇 장이에요?"]
    assert "너의 이름" not in Talk().sheet([me("어")])


def test_sheet_empty():
    t = Talk()
    assert t.sheet([]).startswith("[상태 한 장]") and body(t.sheet([])) == ["(없음)"]
    assert body(t.sheet([me(" "), me("응")])) == ["사람: 응"]       # 빈 줄은 안 적는다


def test_sheet_then_only_new():
    t, lines = Talk(), [me("하나"), it("둘")]
    t.sheet(lines)
    lines += [me("셋"), it("넷")]
    s = t.sheet(lines)
    assert s.startswith("[새로 오간 말]") and body(s) == ["사람: 셋", "너: 넷"]
    assert body(t.sheet(lines)) == ["(없음)"]


def test_sheet_fresh_is_whole_again():
    t, lines = Talk(), [me("하나"), it("둘")]
    t.sheet(lines)
    lines.append(me("셋"))
    s = t.sheet(lines, fresh=True)
    assert s.startswith("[상태 한 장]") and len(body(s)) == 3
    lines.append(it("넷"))
    assert body(t.sheet(lines)) == ["너: 넷"]


def test_sheet_limit_drops_the_front():
    lines = [me(f"{i:03d}" + "가" * 97) for i in range(200)]
    s = Talk().sheet(lines)
    got = body(s)[1:] if body(s)[0].startswith("(앞부분은 줄였다") else None
    assert got and got[-1].startswith("사람: 199") and sum(map(len, got)) <= 12000 < sum(map(len, got)) + 110
    assert got == [f"사람: {ln['text']}" for ln in lines[-len(got):]]         # 줄 가운데서 안 자르고 차례도 그대로다


def test_sheet_limit_one_long_line():
    s = Talk(limit=50).sheet([me("앞"), me("가" * 80 + "끝말")])
    assert body(s)[-1].startswith("사람: 가") and s.endswith("끝말") and "앞부분은 줄였다" in s and len(body(s)[-1]) == 50


def test_sheet_limit_one_long_answer():
    assert body(Talk(limit=50).sheet([it("가" * 80)]))[-1] == "너: " + "가" * 47


def test_sheet_cut_answers():
    t = Talk()
    s = t.sheet([it("하루에 다섯 장만 보여요. 나머지는요?", 11), it("안 들린 말이에요.", 0), it("다 들린 말.", 7), it("더 센 말.", 99)])
    assert body(s) == ["너(「하루에 다섯 장만 보」까지만 들렸다): 하루에 다섯 장만 보여요. 나머지는요?", "너(하나도 안 들렸다): 안 들린 말이에요.", "너: 다 들린 말.", "너: 더 센 말."]


def test_sheet_says_a_late_cut():
    """말하는 도중에 물어서 이미 실은 대답이 그 뒤에 끊겼다 — 어디까지 들렸는지를 다음 물음이 말한다."""
    t, lines = Talk(), [me("하나"), it("가나다라마")]
    t.sheet(lines)
    lines[1]["cut"] = 2
    lines.append(me("아니"))
    assert body(t.sheet(lines)) == ["너(「가나」까지만 들렸다): 가나다라마", "사람: 아니"]
    assert body(t.sheet(lines)) == ["(없음)"]


def test_sheet_tells_the_time():
    now = [1_800_000_000.0]
    t = Talk(clock=lambda: now[0])
    assert "통화 0분째" in t.sheet([me("어")])
    now[0] += 12 * 60 + 5
    assert "통화 12분째" in t.sheet([me("어"), me("음")])


@pytest.mark.parametrize("text,want", [
    ("[듣기]", True),
    ("  [듣기].\n", True),
    ("「[듣기]」", True),
    ("[듣기] 천천히 하세요.", True),
    ("[ 듣기 ]", True),
    ("(듣기)", True),
    ("듣기", True),
    ("듣기만 할게요.", False),
    ("네, 듣고 있어요.", False),
    ("카드가 몇 장이에요?", False),
    ("", False),            # 빈 답은 모델이 진 것이다. 말하지 않기로 덮으면 고장이 안 보인다
])
def test_silent(text, want):
    assert silent(text) is want


def test_a_nameless_console_is_told_it_has_no_name():
    bare, named = call_idea.system(""), call_idea.system("아르고")
    assert "이름은 따로 없어요" in bare and "이름은 따로 없어요" not in named
    assert "<self>" not in bare + named


@pytest.mark.parametrize("text, want", [
    ("어떻게 생각해", True), ("너는 어떻게 생각해 그걸로 충분할까", True), ("그래서 이거 어때", True), ("뭐가 나아", True), ("뭐부터 만들면 좋을까", True),
    ("비슷한 게 있을까", True), ("네가 한번 말해 봐", True), ("네 생각은", True), ("듣고 있어", True), ("아르고", True), ("준아", True),
    ("아르고야 나 카드 줄이고 싶어", True), ("이거 만들면 팀원들도 쓸까?", True), ("정리 한번 해 줘.", True),
    ("이걸 어떻게 할까", False), ("그게 뭐지", False), ("아 그게 뭐였더라?", False), ("하루에 다섯 개만 보면 좋겠어", False), ("어떻게 생각해 보면", False),
    ("아르고, 그게 좀 그런데", False), ("아르고가 말한 대로 하자", False), ("저는 어떻게 생각해 왔냐면", False), ("카드를 보다가", False), ("", False), ("…", False)])
def test_asks(text, want):
    assert call_idea.asks(text, "준" if text.startswith("준") else "아르고") is want


def test_긴_말이_묻는_낱말로_멎은_것은_물음표가_붙어도_물음이_아니다():
    """진짜 통화에서 한 번 났다 — 물음으로 읽으면 생각하는 중에 「음,」이 난다."""
    for text in ("아 그게 아침에 관제소 딱 열면 결정카드랑 이슈가 막 쌓여 있는데 나는 그중 뭘?", "그러니까 그걸 내가 언제?"):
        assert not call_idea.asks(text), text
    for text in ("누가?", "그게 왜?", "그러면 그건 누가 고르는 거야?", "그중에서 뭐가 제일 나아?"):
        assert call_idea.asks(text), text
