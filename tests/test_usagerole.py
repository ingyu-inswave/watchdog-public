"""usagerole — 발사 기록에서 역할 이름을 가르는 규칙(이슈 #20436 판 2). 발사문은 실제 꼴을 줄였다."""
import pytest

import usagerole

GP = "general-purpose"


@pytest.mark.parametrize("is_sub,agent_type,prompt,want", [
    (False, "", "", "주 세션"),
    (False, GP, "You are the implementer for Task 1", "주 세션"),
    (True, "watchdog:code-reviewer", "Review the whole branch", "머지 리뷰"),
    (True, "code-reviewer", "x", "머지 리뷰"),
    (True, "watchdog:independent-checker", "x", "독립 확인"),
    (True, "watchdog:recipient-checker", "x", "독립 확인"),
    (True, "ui-ux-expert", "x", "화면 설계"),
    (True, "Explore", "x", "조사"),
    (True, "qa-expert", "x", "그 밖 일꾼"),
    (True, "", "x", "그 밖 일꾼"),
    (True, GP, "You are the implementer for Task 12", "구현"),
    (True, GP, "You are fixing the findings of the pre-merge whole-branch review", "구현"),
    (True, GP, "You are re-reviewing the fix wave after a final pre-merge review", "작업 리뷰"),
    (True, GP, "Scoped re-review of one fix round.", "작업 리뷰"),
    (True, GP, "Research task: benchmark the parsers", "조사"),
    (True, GP, "Check the document at /x/specs/a.md", "그 밖 일꾼"),
    (True, GP, "", "그 밖 일꾼"),
    (True, GP, None, "그 밖 일꾼"),
])
def test_role_표(is_sub, agent_type, prompt, want):
    assert usagerole.role(is_sub, agent_type, prompt) == want


def test_역할_상수():
    assert usagerole.MAIN == "주 세션" and usagerole.UNKNOWN == "모름"
    assert usagerole.ROLE_V == 1
    assert usagerole.ROLES == ("주 세션", "구현", "작업 리뷰", "화면 설계", "머지 리뷰",
                               "독립 확인", "조사", "그 밖 일꾼", "모름")


def test_내는_이름은_모두_ROLES_안에():
    got = {usagerole.role(s, a, p) for s, a, p in [
        (False, "", ""), (True, GP, "implement x"), (True, GP, "review x"), (True, "Explore", ""),
        (True, "ui-ux-expert", ""), (True, "zzz", ""), (True, GP, "")]}
    assert got <= set(usagerole.ROLES)
