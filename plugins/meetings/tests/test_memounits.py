"""정리한 글의 단위 읽기(이슈 #20856 설계 4.1)."""
import memounits

NOTES = """# 폰 화면에서 불편한 점

## 이슈 목록의 제목이 잘린다
녹음: 12-29 18:52, 12-30 09:05

두 줄까지 보이면 좋겠다.

### 덧붙임
- 폰만

## **알림이** 겹친다
녹음: 12-29 19:10
글

## 알림이 겹친다
둘째 글

## 액션 아이템
- [ ] (이인규) 첫 장에 차이를 적는다
- [x] 다시 재기
"""


def test_주제와_할일을_가른다():
    got = memounits.read(NOTES, "메모")
    assert [(u.key, u.kind) for u in got] == [
        ("이슈 목록의 제목이 잘린다", "topic"), ("알림이 겹친다", "topic"), ("알림이 겹친다 (2)", "topic"),
        ("todo:첫 장에 차이를 적는다", "todo"), ("todo:다시 재기", "todo")]
    assert got[0].times == ((12, 29, 18, 52), (12, 30, 9, 5))
    assert "녹음:" not in got[0].body and "### 덧붙임" in got[0].body
    assert got[0].body.startswith("두 줄까지") and got[2].body == "둘째 글"
    assert got[2].title == "알림이 겹친다" and got[0].idx == -1
    assert got[3].body == "담당: 이인규" and got[3].idx == 0
    assert got[4].body == "" and got[4].idx == 1


def test_절이_없으면_전체가_하나다():
    (u,) = memounits.read("# 우산\n\n두고 왔다", "우산 이야기")
    assert (u.key, u.kind, u.title, u.body) == ("*", "all", "우산 이야기", "두고 왔다")


def test_절이_없어도_할일_밖의_글은_남는다():
    got = memounits.read("# 우산\n\n녹음: 12-30 09:05\n두고 왔다\n\n## 액션 아이템\n- [ ] 찾는다\n", "우산")
    assert [(u.key, u.body) for u in got] == [("*", "두고 왔다"), ("todo:찾는다", "")]
    assert got[0].times == ((12, 30, 9, 5),)
    assert [u.key for u in memounits.read("# 우산\n\n## 액션 아이템\n- [ ] 찾는다\n", "우산")] == ["todo:찾는다"]
    assert memounits.read("", "우산") == []


def test_코드_블록과_빈_제목은_절이_아니다():
    got = memounits.read("## 가\n```\n## 나\n```\n## \n글", "메모")
    assert [u.key for u in got] == ["가"] and "## 나" in got[0].body and got[0].body.endswith("글")


def test_한_줄_코드는_블록을_열지_않는다():
    got = memounits.read("## 가\n```한 줄```\n## 나\n```py\n## 다\n```\n녹음: 12-30 09:05", "메모")
    assert [u.key for u in got] == ["가", "나"] and got[0].body == "```한 줄```"
    assert got[1].times == ((12, 30, 9, 5),)


def test_시각이_없는_녹음_줄은_글이다():
    (u,) = memounits.read("## 가\n녹음: 단추가 안 눌린다", "메모")
    assert u.body == "녹음: 단추가 안 눌린다" and u.times == ()


def test_uid_왕복():
    u = memounits.uid("20261230-091500-ab", "가")
    assert memounits.split_uid(u) == ("20261230-091500-ab", u.rsplit("-", 1)[1])
    assert memounits.split_uid("u-../../x-0123456789") is None
    assert memounits.split_uid(u[:-1]) is None and memounits.split_uid("") is None and memounits.split_uid(None) is None
