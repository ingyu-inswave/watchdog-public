"""새 이슈 창의 채울 글·이음 적기·온 곳(이슈 #20856 설계 4.2·4.3). 자리는 `isolate` 의 임시 폴더다."""
import importlib.util
import os
import shutil
import time
from unittest import mock

import pytest

import ideaseed
import memos
import memounits
import thoughts
import tracker
import went

from test_went import MID, NEW, NOTES, RA, RB, _issue, _memo, _rec, _row, conn  # noqa: F401 — 픽스처를 다시 쓴다

OLD = "20261229-080000-ef"
OTHER = """# 둘

## 다른 주제
다른 글
"""


def _u(key, mid=MID):
    return memounits.uid(mid, key)


def _ref(*keys):
    return ",".join(_u(k) for k in keys)


def test_하나를_채운다():
    _memo()
    got = ideaseed.Door.fill(_ref("제목이 잘린다"))
    assert got == {"text": "제목이 잘린다\n두 줄까지", "line": "정리한 것에서 왔다", "n": 1}
    assert "녹음:" not in got["text"] and "폰 불편" not in got["text"]
    assert ideaseed.Door.fill(_ref("todo:다시 재기"))["text"] == "다시 재기"
    _memo(notes="# 폰\n\n두고 왔다\n")
    assert ideaseed.Door.fill(_ref("*"))["text"] == "폰 불편\n두고 왔다"


def test_여럿은_절을_잇는다():
    _memo()
    _memo(OLD, OTHER, subject="예전 것")
    ref = ",".join([_u("다른 주제", OLD), _u("todo:차이를 적는다"), _u("알림이 겹친다")])
    got = ideaseed.Door.fill(ref)
    assert got["line"] == "정리한 것 3건을 이슈 하나로" and got["n"] == 3
    # 새 메모가 앞이고, 메모 안에서는 글의 차례다. 할 일은 끝에 모인다
    assert got["text"] == "알림이 겹친다 외 2건\n## 알림이 겹친다\n글\n\n## 다른 주제\n다른 글\n\n- 차이를 적는다"
    only = ideaseed.Door.fill(_ref("todo:다시 재기", "todo:차이를 적는다"))
    assert only["text"] == "차이를 적는다 외 1건\n- 차이를 적는다\n- 다시 재기"


def test_한_메모를_다_고르면_메모_제목(conn):
    _memo()
    ref = _ref("알림이 겹친다", "제목이 잘린다")
    assert ideaseed.Door.fill(ref)["text"].split("\n")[0] == "폰 불편"
    # 할 일을 함께 골라도 주제를 다 골랐으면 메모 제목
    assert ideaseed.Door.fill(ref + "," + _u("todo:다시 재기"))["text"].split("\n")[0] == "폰 불편"
    # 남은 주제 — 이미 어디로 간 것은 빼고 센다
    _memo(notes=NOTES.replace("## 액션", "## 셋째\n셋\n\n## 액션"))
    assert ideaseed.Door.fill(ref)["text"].split("\n")[0] == "제목이 잘린다 외 1건"
    went.add([_row("off", 2)])
    assert ideaseed.Door.fill(ref)["text"].split("\n")[0] == "폰 불편"


def test_이미_간_것은_번호를_말한다(conn):
    _memo()
    iid = _issue(conn)
    went.add([_row("issue", 0, issue=iid)])
    got = ideaseed.Door.fill(_ref("알림이 겹친다", "제목이 잘린다"))
    assert got["issue"] == iid and f"#{iid}" in got["why"] and "text" not in got
    assert got["gone"] == [_u("제목이 잘린다")]              # 화면이 그것만 고른 것에서 뺀다
    went.add([_row("issue", 1, issue=_issue(conn))])
    assert ideaseed.Door.fill(_ref("알림이 겹친다", "todo:다시 재기", "제목이 잘린다", "제목이 잘린다"))["gone"] == [_u("알림이 겹친다"), _u("제목이 잘린다")]


@pytest.mark.parametrize("act", ["off", "into"])
def test_일_아님과_묶은_것은_되돌려야_채운다(act):
    _memo()
    _memo(NEW)                  # 묶은 메모가 있어야 묶은 것이다
    went.add([_row(act, 0, **({"into": NEW} if act == "into" else {}))])
    got = ideaseed.Door.fill(_ref("제목이 잘린다"))
    assert got["issue"] is None and got["why"]
    went.undo([_u("제목이 잘린다")])
    assert ideaseed.Door.fill(_ref("제목이 잘린다"))["n"] == 1


def test_지운_메모와_다시_쓴_글은_까닭을_말한다():
    _memo()
    ref = _ref("제목이 잘린다")
    _memo(notes="# 폰\n\n## 다시 쓴 제목\n글\n")
    got = ideaseed.Door.fill(ref)
    assert got["issue"] is None and got["why"] and got["gone"] == ref.split(",")
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, MID))
    assert ideaseed.Door.fill(ref)["issue"] is None and ideaseed.Door.fill(ref)["why"]


def test_여럿_가운데_없는_것만_말한다():
    _memo()
    keep, lost = _u("제목이 잘린다"), _u("다시 쓰기 전의 제목")
    got = ideaseed.Door.fill(f"{keep},{lost}")
    assert got["issue"] is None and got["gone"] == [lost] and "1건" in got["why"] and "이슈" not in got["why"]


@pytest.mark.parametrize("ref", ["", "u-x", ",", "u-" + MID + "-0123456789,", ",".join(["a"] * 51)])
def test_못_읽는_ref_는_까닭이다(ref):
    _memo()
    got = ideaseed.Door.fill(ref)
    assert got["issue"] is None and got["why"]


def test_51건은_까닭이다():
    _memo(notes="# 많다\n\n" + "".join(f"## {n}\n글\n\n" for n in range(51)))
    refs = [_u(str(n)) for n in range(51)]
    assert ideaseed.Door.fill(",".join(refs[:50]))["n"] == 50
    assert ideaseed.Door.fill(",".join(refs))["why"]


def test_깨진_기록은_까닭이고_온_곳은_올린다():
    _memo()
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w") as f:
        f.write("{")
    got = ideaseed.Door.fill(_ref("제목이 잘린다"))
    assert got["issue"] is None and got["why"]
    with pytest.raises(went.Broken):
        ideaseed.Door.origin(1)


def test_만든_뒤_녹음까지_적는다(conn):
    _rec(RA, (2026, 12, 30, 9, 5, 0))
    _rec(RB, (2026, 12, 30, 9, 6, 0))
    _memo(thoughts=[RA, RB])
    iid = _issue(conn)
    ref = _ref("제목이 잘린다", "todo:다시 재기")
    ideaseed.Door.made(ref, iid)
    view = went.view(conn)
    assert [(r["key"], r["rids"]) for r in view.from_issue(iid)] == [("제목이 잘린다", [RA]), ("todo:다시 재기", [RA, RB])]
    assert ideaseed.Door.fill(ref)["issue"] == iid


def test_만든_뒤_못_찾은_주제는_올린다(conn):
    _memo()
    iid = _issue(conn)
    with pytest.raises(Exception) as e:
        ideaseed.Door.made(_ref("제목이 잘린다", "없는 절"), iid)
    assert "없는 절" not in str(e.value) and "제목이" not in str(e.value)
    assert [r["key"] for r in went.view(conn).from_issue(iid)] == ["제목이 잘린다"]   # 찾은 것은 적는다


def test_온_곳(conn):
    at = (2026, 12, 30, 9, 5, 0)
    _rec(RA, at)
    _memo(thoughts=[RA])
    iid = _issue(conn)
    assert ideaseed.Door.origin(iid) == []
    ideaseed.Door.made(_ref("제목이 잘린다", "알림이 겹친다"), iid)
    stamp = time.strftime("%m-%d %H:%M", time.localtime(time.mktime(at + (0, 0, -1))))
    assert ideaseed.Door.origin(iid) == [{"label": "폰 불편", "href": f"/memos/{MID}"},
                                         {"label": f"녹음 {stamp}", "href": f"/thoughts?at={RA}#{RA}"}]
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, MID))
    shutil.rmtree(os.path.join(thoughts.QUICK_DIR, RA))
    assert ideaseed.Door.origin(iid) == [{"label": "폰 불편", "href": ""}, {"label": "지운 녹음", "href": ""}]


def test_절_없는_메모_둘은_제목을_머리로_선다():
    _memo(notes="# 폰\n\n두고 왔다\n")
    _memo(OLD, "# 둘\n\n다시 잰다\n", subject="예전 것")
    got = ideaseed.Door.fill(",".join([_u("*", OLD), _u("*")]))
    assert got["text"] == "폰 불편 외 1건\n## 폰 불편\n두고 왔다\n\n## 예전 것\n다시 잰다"


def test_등록한_주기_작업이_기다리던_것을_맞춘다(conn):
    spec = importlib.util.spec_from_file_location("meetings_plugin", os.path.join(os.path.dirname(ideaseed.__file__), "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    fn = next(c.args[1] for c in reg.tick.call_args_list if c.args[0] == "idea_settle")
    _memo()
    went.wait(NEW, [_row("into", into=NEW)])
    _memo(NEW, OTHER)
    fn(int(time.time()))                    # tick 러너는 `fn(now)` 로 부른다
    hit = went.view(conn).of(MID, went.of_memo(MID)[0])
    assert (hit["act"], hit["into"]) == ("into", NEW)
