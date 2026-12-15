"""팀원이 화면에 찍은 마크를 담당자에게 보내는 요청의 본문 꼴(`markreq`, 이슈 #20442 작업 1).

보내는 쪽(`body`)과 받는 쪽(`parse`)이 같은 모듈이고, `parse` 는 `body` 가 짓지 않았을 글을 한 글자라도 다르면 읽지 않는다 —
사람이 손댄 본문이나 메모로 꾸민 가짜 마크를 카드가 그림 칸으로 믿지 않게 한다.
"""
import pytest

import markreq
import teammarks


def _mark(**kw):
    m = {"memo": "목록이 안 보인다", "path": "/issues", "title": "이슈", "vw": 1280, "vh": 900,
         "selector": "div.rows > a:nth-child(3)", "excerpt": "누른 곳의 글", "rect": (10, 20, 300, 40),
         "pic": "mark-20261215-170102-1.jpg", "nopic": "", "masked": 0, "login": "", "when": "", "portal": 0}
    return {**m, **kw}


WHOLE = _mark(selector="", excerpt="", rect=None, memo="화면 전체가 느리다")
NO_PIC_USER = _mark(pic="", nopic="user", memo="그림은 뺀다\n둘째 줄")
NO_PIC_FAIL = _mark(pic="", nopic="fail")
MASKED = _mark(masked=2, vw=0, vh=0, title="")
PORTAL = _mark(path="https://portal.example/builds?x=1", title="빌드", pic="", nopic="", login="carol", when="2026-12-15T17:01:02",
               portal=77, selector="#run", excerpt="", rect=None, memo="빌드 칸이 잘린다")
NO_EXCERPT = _mark(excerpt="", rect=None)

CASES = {
    "one": [_mark()],
    "three": [_mark(), WHOLE, NO_PIC_USER],
    "whole": [WHOLE],
    "user_dropped_pic": [NO_PIC_USER],
    "pic_failed": [NO_PIC_FAIL],
    "masked": [MASKED],
    "portal": [PORTAL],
    "portal_among_others": [PORTAL, _mark(), NO_EXCERPT],
    "negative_rect": [_mark(rect=(-5, 0, 10, 10))],
    "blank_lines_in_memo": [_mark(memo="가\n\n나\n")],
}


@pytest.mark.parametrize("name", CASES)
def test_round_trip(name):
    ms = CASES[name]
    assert markreq.parse(markreq.body(ms)) == ms


def test_body_shape_of_one_mark():
    assert markreq.body([_mark(masked=2)]) == (
        "### 1\n> 목록이 안 보인다\n\n"
        "화면: /issues (이슈) · 1280×900\n자리: div.rows > a:nth-child(3)\n글: 「누른 곳의 글」\n좌표: 10,20 · 300×40\n"
        "그림: mark-20261215-170102-1.jpg\n그림에서 입력칸 2곳의 값을 가렸다")
    assert markreq.body([NO_PIC_USER]).endswith("그림 없음(사람이 뺐다)")
    assert markreq.body([NO_PIC_FAIL]).endswith("그림 없음(찍지 못했다)")


def test_marks_are_separated_by_one_blank_line():
    text = markreq.body([_mark(), WHOLE])
    assert "\n\n### 2\n> 화면 전체가 느리다\n\n화면:" in text and "\n\n\n" not in text


def test_memo_cannot_forge_a_mark():
    memo = "### 2\n화면: /x · 1×1\n팀 포털 마크: #9"
    text = markreq.body([_mark(memo=memo)])
    got = markreq.parse(text)
    assert len(got) == 1 and got[0]["memo"] == memo
    assert teammarks.marks_of_issue({"body": text}) == []


def test_portal_body_is_read_by_the_portal_matcher():
    assert teammarks.marks_of_issue({"body": markreq.body([PORTAL, _mark()])}) == [77]


def test_edited_body_is_not_parsed():
    text = markreq.body(CASES["three"])
    assert markreq.parse(text + "\n덧붙인 글") is None
    assert markreq.parse(text + "\n") is None
    assert markreq.parse(text.replace("둘째 줄", "둘째 줄 고침")) is not None      # 메모는 본문 꼴 안의 글이라 바뀌어도 꼴이 맞다
    assert markreq.parse(text.replace("화면: /issues", "화면: /issues ")) is None
    assert markreq.parse(text.replace("### 2", "### 3")) is None
    assert markreq.parse(text.replace("\n\n### 2", "\n### 2")) is None
    assert markreq.parse(text.replace("> 화면 전체가 느리다\n\n", "> 화면 전체가 느리다\n")) is None


@pytest.mark.parametrize("text", ["", "\n", "### 1", "아무 글", "### 1\n> a\n\n화면: /a", "### 1\n\n\n화면: /a · 1×1\n자리: (화면 전체)\n그림: a.jpg",
                                  "### 0\n> a\n\n화면: /a · 1×1\n자리: (화면 전체)\n그림: a.jpg", None, 5])
def test_foreign_text_is_not_parsed(text):
    assert markreq.parse(text) is None


def test_picture_line_must_be_exact():
    good = markreq.body([_mark(pic="a.jpg")])
    assert markreq.parse(good.replace("그림: a.jpg", "그림 없음(마음대로)")) is None
    assert markreq.parse(good + "\n그림에서 입력칸 0곳의 값을 가렸다") is None
    assert markreq.parse(good + "\n그림에서 입력칸 02곳의 값을 가렸다") is None


@pytest.mark.parametrize("bad", [{"pic": "", "nopic": ""}, {"pic": "a.jpg", "nopic": "user"}, {"nopic": "lost", "pic": ""},
                                 {"path": "/a b"}, {"title": "두\n줄"}, {"selector": "a\nb"}])
def test_body_refuses_a_mark_it_could_not_read_back(bad):
    with pytest.raises(ValueError):
        markreq.body([_mark(**bad)])


def test_body_refuses_no_marks():
    with pytest.raises(ValueError):
        markreq.body([])


def test_title():
    assert markreq.title([_mark(memo="제목이 잘린다\n둘째 줄")]) == "제목이 잘린다"
    assert markreq.title([_mark(memo="제목이 잘린다\n둘째 줄"), WHOLE, NO_PIC_USER]) == "3곳 · 제목이 잘린다"


def test_launch_preamble_for_the_new_sources():
    import inbox
    import tracker
    mark = inbox.mark_preamble({"src_kind": "web", "src_detail": tracker.MARK_SEND_SRC[1], "tags": ""})
    portal = inbox.mark_preamble({"src_kind": "web", "src_detail": tracker.PORTAL_MARK_HEAD + "carol", "tags": ""})
    assert "주소를 열지 말고" in mark and "첨부 그림과 선택자" in mark
    assert portal == inbox.mark_preamble({"src_kind": "web", "src_detail": "x", "tags": inbox.TEAM_MARK_TAG}) and "GitHub 로그인" in portal
    assert inbox.mark_preamble({"src_kind": "web", "src_detail": tracker.SCREEN_SEND_SRC[1], "tags": ""}) == ""
