"""새 이슈 창의 채울 글·이음 적기·온 곳(이슈 #20856 설계 4.2·4.3). 자리는 `isolate` 의 임시 폴더다."""
import importlib.util
import os
import re
import shutil
import time
from unittest import mock

import pytest

import ideaseed
import memos
import memounits
import thoughts
import tidy
import tracker
import went

from test_tidy import fail, press, ran, rewrite, thought, topics  # noqa: F401 — 픽스처를 다시 쓴다
from test_went import MID, NEW, NOTES, RA, RB, _issue, _memo, _rec, _row, conn  # noqa: F401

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


# ── 받아쓴 그대로 ───────────────────────────────────────────────────────────


RAW_LINE = "받아쓴 글 그대로다. 잘못 들은 말이 있을 수 있다"


def _memo_dirs():
    return sorted(os.listdir(memos.MEMOS_DIR)) if os.path.isdir(memos.MEMOS_DIR) else []


def _finish(mid, title="쓴 글"):
    """도는 세션이 글을 다 쓴 것."""
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n## {title}\n본문\n")
    memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료", "subject": title})


def _filed_refusal(got, iid, gone):
    assert got["issue"] == iid and f"#{iid}" in got["why"] and got["gone"] == gone and "text" not in got


def test_raw_of_one_recording():
    rid = thought("첫 말이다. 둘째 말")
    assert ideaseed.Door.fill(rid) == {"text": "첫 말이다.\n첫 말이다. 둘째 말", "line": RAW_LINE, "n": 1}


def test_raw_never_carries_times_or_memo_title(ran):
    src, uids = topics(thought("원래 말", "261224_080000"))
    rec = thought("새 말", "261226_143200")
    mid = press([uids[0], rec])
    fail(mid)                                                       # 진 묶음의 주제는 다시 고를 수 있다
    for ref in (f"r-{mid}", f"{uids[0]},{rec}"):
        text = ideaseed.Door.fill(ref)["text"]
        assert "새 말" in text and "두 줄까지" in text
        assert not re.search(r"\d\d-\d\d|\d\d:\d\d|녹음:", text)
        assert all(w not in text for w in ("폰 불편", "아이디어 1건", "묶어 정리"))


def test_raw_of_many_has_no_each():
    late, early = thought("늦은 말", "261226_150000"), thought("이른 말", "261224_080000")
    _memo()
    got = ideaseed.Door.fill(",".join([late, _u("제목이 잘린다"), early]))
    assert (got["n"], got["line"]) == (1, RAW_LINE)
    # 차례는 `raw_doc` 의 것 — 녹음이 오래된 것부터, 주제는 절이라 뒤에 선다
    assert got["text"] == "이른 말 외 2건\n이른 말\n\n늦은 말\n\n## 제목이 잘린다\n두 줄까지"


def test_raw_counts_toward_the_limit():
    rid = thought("말")
    _memo(notes="# 많다\n\n" + "".join(f"## {n}\n글\n\n" for n in range(50)))
    refs = [_u(str(n)) for n in range(50)]
    assert ideaseed.Door.fill(",".join(refs[:49] + [rid]))["n"] == 1
    assert ideaseed.Door.fill(",".join(refs + [rid])) == {"why": ideaseed.MANY, "issue": None}


def test_deleted_recording_is_gone():
    rid, keep = thought("지울 말"), thought("남을 말", "261226_150000")
    assert thoughts.delete(rid, str(thoughts.QUICK_DIR) + "-inbox")
    got = ideaseed.Door.fill(f"{keep},{rid}")
    assert got["issue"] is None and got["gone"] == [rid] and "1건" in got["why"] and "text" not in got
    assert ideaseed.Door.fill(keep)["n"] == 1


def test_the_same_recordings_filed_raw_twice_are_409(conn):
    a, b = thought("첫 말"), thought("둘째 말", "261226_150000")
    iid = _issue(conn)
    ideaseed.Door.made(f"{a},{b}", iid)
    _filed_refusal(ideaseed.Door.fill(f"{a},{b}"), iid, [a, b])
    _filed_refusal(ideaseed.Door.fill(f"{b},{a}"), iid, [b, a])         # 차례는 상관없다


def test_another_set_of_recordings_or_a_deleted_issue_is_allowed(conn):
    a, b, c = thought("첫 말"), thought("둘째 말", "261226_150000"), thought("셋째 말", "261226_160000")
    iid = _issue(conn)
    ideaseed.Door.made(f"{a},{b}", iid)
    for ref in (a, b, f"{a},{c}", f"{a},{b},{c}"):
        assert ideaseed.Door.fill(ref)["n"] == 1
    tracker.delete(conn, iid)
    assert ideaseed.Door.fill(f"{a},{b}")["n"] == 1


def test_recordings_of_a_tidied_issue_text_are_409_raw_once_it_is_filed(ran, conn):
    rid = thought("생각")
    mid = press([rid], one=True)
    _finish(mid)
    assert ideaseed.Door.fill(rid)["n"] == 1                          # 글만 있고 이슈는 아직 없다
    iid = _issue(conn)
    ideaseed.Door.made(_u("쓴 글", mid), iid)
    _filed_refusal(ideaseed.Door.fill(rid), iid, [rid])


def test_recordings_of_a_bundle_memo_are_not_blocked(ran, conn):
    a, b = thought("첫 말"), thought("둘째 말", "261226_150000")
    mid = press([a, b])                                               # `one` 이 아니다
    _finish(mid)
    ideaseed.Door.made(_u("쓴 글", mid), _issue(conn))
    assert ideaseed.Door.fill(f"{a},{b}")["n"] == 1


def test_a_topic_picked_with_filed_recordings_is_allowed_but_the_same_mixed_pick_is_not(conn):
    _memo()
    a = thought("첫 말")
    iid = _issue(conn)
    ideaseed.Door.made(a, iid)
    ref = f"{_u('제목이 잘린다')},{a}"
    assert ideaseed.Door.fill(ref)["n"] == 1                          # 주제가 섞이면 다른 고르기다
    second = _issue(conn)
    ideaseed.Door.made(ref, second)
    _filed_refusal(ideaseed.Door.fill(ref), second, [_u("제목이 잘린다")])


@pytest.mark.parametrize("state", ["running", "failed"])
def test_raw_of_a_memo_whose_recordings_were_filed_plain_is_409(ran, conn, state):
    rid = thought("생각")
    mid = press([rid], one=True)
    if state == "failed":
        fail(mid)
    assert _r(mid)["n"] == 1
    iid = _issue(conn)
    ideaseed.Door.made(rid, iid)
    _filed_refusal(_r(mid), iid, [f"r-{mid}"])
    tracker.delete(conn, iid)
    assert _r(mid)["n"] == 1


def test_raw_of_a_memo_is_allowed_when_another_set_was_filed_plain(ran, conn):
    a, b = thought("첫 말"), thought("둘째 말", "261226_150000")
    mid = press([a], one=True)
    ideaseed.Door.made(f"{a},{b}", _issue(conn))
    assert _r(mid)["n"] == 1


def test_a_finished_memo_is_not_blocked_by_its_own_issue_while_a_topic_is_free(conn):
    rid = thought("생각")
    _memo(thoughts=[rid], recs=[rid], one=True)
    thoughts.add_memo(rid, MID, "")
    went.add([_row("issue", 0, issue=_issue(conn))])                  # 둘 가운데 하나가 남았다
    assert _r()["n"] == 1


def test_made_files_topics_even_when_the_recording_memo_cannot_be_made(conn, monkeypatch):
    _memo()
    rid = thought("새 말")
    iid = _issue(conn)

    def boom(*a, **k):
        raise OSError("비밀 글")
    with monkeypatch.context() as m:
        m.setattr(thoughts, "add_memo", boom)
        with pytest.raises(OSError):
            ideaseed.Door.made(f"{_u('제목이 잘린다')},{rid}", iid)
    assert _memo_dirs() == [MID]
    assert [r["key"] for r in went.view(conn).from_issue(iid)] == ["제목이 잘린다"]


# ── `r-<mid>` 의 제 주제 ────────────────────────────────────────────────────


def _own():
    """녹음 하나를 쓴 다 된 메모(주제 둘과 할 일)."""
    return _memo(thoughts=[thought("생각")])


def _r(mid=MID):
    return ideaseed.Door.fill(f"r-{mid}")


def test_raw_of_a_finished_memo_still_free_is_allowed(conn):
    _own()
    assert _r()["n"] == 1
    went.add([_row("issue", 0, issue=_issue(conn))])                  # 하나가 남았다
    assert _r()["n"] == 1


def test_raw_of_a_finished_memo_with_every_topic_put_aside_is_refused():
    _own()
    went.add([_row("off", 0), _row("off", 1)])                        # 할 일은 남아 있어도 된다
    assert _r() == {"why": ideaseed.ASIDE, "issue": None}
    went.undo([_u("제목이 잘린다")])
    assert _r()["n"] == 1


def test_raw_of_a_finished_memo_with_no_topic_free_and_one_filed_is_409(conn):
    _own()
    iid = _issue(conn)
    went.add([_row("off", 0), _row("issue", 1, issue=iid)])
    got = _r()
    _filed_refusal(got, iid, [f"r-{MID}"])
    assert got["why"] == f"이미 이슈 #{iid} 로 만든 것이 있다"


def test_raw_of_a_finished_memo_bundled_further_is_refused(ran):
    src, uids = topics(thought("생각"))
    later = press([uids[0], thought("또", "261226_150000")], "p")
    assert _r(src) == {"why": ideaseed.BUNDLING, "issue": None}       # 하나는 비어 있어도 묶는 중이면 기다린다
    fail(later)
    assert _r(src)["n"] == 1
    later = press([uids[0], uids[1]], "q")
    _finish(later)
    assert _r(src) == {"why": ideaseed.ASIDE, "issue": None}          # 다 묶여 갔다


# ── `r-<mid>` 의 앞 메모 ────────────────────────────────────────────────────


@pytest.mark.parametrize("with_rec", [True, False])
def test_raw_waits_for_a_source_being_rewritten(ran, with_rec):
    src, uids = topics()
    mid = press([uids[0], thought("생각") if with_rec else uids[1]])
    fail(mid)
    rewrite(src, status="처리중")
    assert _r(mid) == {"why": "고른 글이 든 메모를 다시 쓰는 중이거나 쓰다 멈췄다 — 그 메모가 다 된 뒤에 연다", "issue": None}
    went.settle()
    assert memos.load_meta(mid)["status"] == "처리중"
    memos.handle_delete(src)
    if with_rec:                                                      # 지운 것은 빼고 연다
        got = _r(mid)
        assert "생각" in got["text"] and "두 줄까지" not in got["text"]
    else:
        assert _r(mid)["gone"] == [f"r-{mid}"]


def test_part_of_the_material_filed_elsewhere_is_said_so(ran, conn):
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    fail(mid)
    iid = _issue(conn)
    ideaseed.Door.made(uids[0], iid)
    got = _r(mid)
    _filed_refusal(got, iid, [f"r-{mid}"])
    assert got["why"] == f"재료 가운데 이미 이슈 #{iid} 로 만든 것이 있다"


@pytest.mark.parametrize("raw", [False, True])
def test_topics_being_bundled_are_not_free_until_the_bundle_fails(ran, raw):
    src, uids = topics()
    rec = thought("생각")
    mid = press([uids[0], rec])
    ref = f"{uids[0]},{rec}" if raw else uids[0]
    assert ideaseed.Door.fill(ref) == {"why": "묶어 정리하는 중인 것이 있다 — 끝난 뒤 고른다", "issue": None}
    assert ideaseed.Door.fill(uids[1])["n"] == 1                     # 묶지 않은 주제
    assert ideaseed.Door.fill(f"r-{mid}")["n"] == 1                  # 그 묶음을 받아쓴 그대로
    fail(mid)
    assert "text" in ideaseed.Door.fill(ref)


def test_done_bundle_is_aside_for_its_sources_but_not_for_its_own_raw(ran):
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    _finish(mid)
    assert ideaseed.Door.fill(uids[0]) == {"why": ideaseed.ASIDE, "issue": None}
    assert ideaseed.Door.fill(f"r-{mid}")["n"] == 1                  # 그새 완료면 막지 않는다
    went.undo([uids[0]])
    assert ideaseed.Door.fill(uids[0])["n"] == 1


def test_raw_of_a_memo_whose_sources_went_elsewhere_is_refused(ran, conn):
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    fail(mid)
    later = press([uids[0], thought("또", "261226_150000")], "p")
    assert ideaseed.Door.fill(f"r-{mid}")["why"] == ideaseed.BUNDLING
    _finish(later)
    assert ideaseed.Door.fill(f"r-{mid}")["why"] == ideaseed.ASIDE
    went.undo([uids[0]])
    assert ideaseed.Door.fill(f"r-{mid}")["n"] == 1
    iid = _issue(conn)
    ideaseed.Door.made(uids[0], iid)
    _filed_refusal(ideaseed.Door.fill(f"r-{mid}"), iid, [f"r-{mid}"])


def test_raw_of_a_redone_memo_reads_sources_bundled_into_the_memo_before(ran, conn):
    src, uids = topics()
    old = press([uids[0], thought("생각")])
    _finish(old)
    went.add([went.row(old, memos.load_meta(old), went.of_memo(old)[0], "off")])
    new = memos.handle_rerun(old)[2].rsplit("/", 1)[1]
    assert new != old
    assert "생각" in ideaseed.Door.fill(f"r-{new}")["text"]


def test_raw_of_a_missing_or_emptied_memo_is_gone(ran):
    rid = thought("생각")
    mid = press([rid], one=True)
    assert thoughts.delete(rid, str(thoughts.QUICK_DIR) + "-inbox")
    for ref in (f"r-{mid}", "r-20260101-000000-zz", "r-../x", "r-"):
        got = ideaseed.Door.fill(ref)
        assert got["issue"] is None and got["gone"] == [ref] and "text" not in got


def test_running_memo_filed_raw_then_finished_is_already_filed(ran, conn):
    mid = press([thought("생각")], one=True)
    iid = _issue(conn)
    ideaseed.Door.made(f"r-{mid}", iid)
    assert memos.load_meta(mid)["status"] == "처리중" and memos.read_text(mid, "notes.md") is None   # 도는 것은 안 닫는다
    _finish(mid)
    got = ideaseed.Door.fill(_u("쓴 글", mid))
    assert got["issue"] == iid and got["gone"] == [_u("쓴 글", mid)]
    assert [i["id"] for i, _rows in went.view(conn).made()] == [iid]
    _filed_refusal(ideaseed.Door.fill(f"r-{mid}"), iid, [f"r-{mid}"])


def test_running_memo_twice_is_409(ran, conn):
    mid = press([thought("생각")], one=True)
    assert ideaseed.Door.fill(f"r-{mid}")["n"] == 1
    iid = _issue(conn)
    ideaseed.Door.made(f"r-{mid}", iid)
    _filed_refusal(ideaseed.Door.fill(f"r-{mid}"), iid, [f"r-{mid}"])


def test_done_memo_with_every_topic_filed_is_409_and_with_one_left_is_not(conn):
    _memo()
    went.add([_row("issue", 0, issue=_issue(conn))])
    _memo(thoughts=[thought("생각")])
    assert ideaseed.Door.fill(f"r-{MID}")["n"] == 1
    iid = _issue(conn)
    went.add([_row("issue", 1, issue=iid)])
    got = ideaseed.Door.fill(f"r-{MID}")
    assert got["issue"] is not None and got["gone"] == [f"r-{MID}"]


def test_failed_memo_filed_raw_is_closed(ran, conn):
    mid = press([thought("담은 생각")], one=True)
    fail(mid)
    iid = _issue(conn)
    ideaseed.Door.made(f"r-{mid}", iid)
    assert memos.load_meta(mid)["status"] == "완료" and "담은 생각" in memos.read_text(mid, "notes.md")
    assert ideaseed.Door.fill(_u("담은 생각", mid))["issue"] == iid


def test_failed_and_told_memo_that_cannot_close_yet_is_left_for_the_sweep(ran, conn, monkeypatch):
    monkeypatch.setattr(tidy.notify, "emit_detail", lambda *a, **k: pytest.fail("담은 것은 알리지 않는다"))
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    fail(mid)
    memos._write_meta(mid, {**memos.load_meta(mid), "told": 1})
    rewrite(src, status="처리중")                                    # 앞 메모를 다시 쓰는 중
    ideaseed.Door.made(f"r-{mid}", _issue(conn))
    assert (memos.load_meta(mid)["status"], memos.load_meta(mid)["told"]) == ("처리중", 0)
    rewrite(src, status="완료")
    assert tidy.sweep(0) == 0 and memos.load_meta(mid)["status"] == "완료"


def test_recordings_filed_raw_make_a_done_memo_only_when_filed(conn):
    late, early = thought("늦은 말", "261226_150000"), thought("이른 말. 더", "261224_080000")
    ref = f"{late},{early}"
    assert ideaseed.Door.fill(ref)["n"] == 1 and _memo_dirs() == []
    iid = _issue(conn)
    ideaseed.Door.made(ref, iid)
    [mid] = _memo_dirs()
    meta = memos.load_meta(mid)
    assert (meta["status"], meta["source"], meta["one"], meta["told"], meta["units"]) == ("완료", "quick", True, 1, [])
    assert meta["recs"] == meta["thoughts"] == [early, late]
    assert meta["subject"] == "이른 말. 외 1건" and "이른" not in mid
    assert memos.read_text(mid, "notes.md") == (
        "# 이른 말. 외 1건\n\n## 이른 말. 외 1건\n녹음: 12-24 08:00, 12-26 15:00\n\n이른 말. 더\n\n늦은 말\n")
    assert all([m["mid"] for m in thoughts.load_meta(r)["memos"]] == [mid] for r in (early, late))
    view = went.view(conn)
    [row] = view.from_issue(iid)
    assert (row["mid"], row["rids"]) == (mid, [early, late])
    assert [i["id"] for i in view.issues_of(early)] == [iid]


def test_mixed_raw_files_topics_too(conn):
    _memo()
    rid = thought("새 말")
    iid = _issue(conn)
    ideaseed.Door.made(f"{_u('제목이 잘린다')},{rid}", iid)
    new = next(m for m in _memo_dirs() if m != MID)
    assert [(r["mid"], r["key"]) for r in went.view(conn).from_issue(iid)] == [(MID, "제목이 잘린다"), (new, "새 말")]
    assert memos.load_meta(new)["recs"] == [rid] and "두 줄까지" not in memos.read_text(new, "notes.md")
    assert ideaseed.Door.fill(_u("제목이 잘린다"))["issue"] == iid


def test_made_with_a_lost_recording_files_the_rest_and_raises(conn):
    _memo()
    iid = _issue(conn)
    with pytest.raises(LookupError) as e:
        ideaseed.Door.made(f"{_u('제목이 잘린다')},{'0' * 32}", iid)
    assert "0" * 32 not in str(e.value) and _memo_dirs() == [MID]
    assert [r["key"] for r in went.view(conn).from_issue(iid)] == ["제목이 잘린다"]


def test_made_that_cannot_write_leaves_no_memo(conn):
    rid = thought("생각")
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w") as f:
        f.write("{")
    with pytest.raises(went.Broken):
        ideaseed.Door.made(rid, 1)
    assert _memo_dirs() == [] and thoughts.load_meta(rid)["memos"] == []


def test_origin_of_raw_issue_links_memo_and_recording(conn):
    rid = thought("온 말", "261224_080000")
    iid = _issue(conn)
    ideaseed.Door.made(rid, iid)
    [mid] = _memo_dirs()
    assert ideaseed.Door.origin(iid) == [{"label": "온 말", "href": f"/memos/{mid}"},
                                         {"label": "녹음 12-24 08:00", "href": f"/thoughts?at={rid}#{rid}"}]


def test_settings_and_route_are_registered():
    spec = importlib.util.spec_from_file_location("meetings_plugin", os.path.join(os.path.dirname(ideaseed.__file__), "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    got = {c.args[0].key: c.kwargs["group"] for c in reg.setting.call_args_list}
    assert got["thoughts.issue_text"] == got["thoughts.issue_open"] == ("meetings", "회의록")
    assert any(c.args[0] == "/thoughts/issue" for c in reg.post.call_args_list)
