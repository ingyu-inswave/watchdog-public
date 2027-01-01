"""이슈가 된 녹음 가운데 지울 것(`thoughtclean`, 이슈 #20897 설계 4.6). 자리는 `isolate` 의 임시 폴더다. 여기서 한 번 잘못 고르면
이슈가 안 된 소리가 지워진다 — 그래서 남기는 쪽의 시험이 더 많다."""
import json
import os
import shutil
import sqlite3
import subprocess
import time

import pytest

import memos
import memounits
import thoughtclean
import thoughts
import thoughts_page as tp
import thoughts_work as tw
import tidy
import tracker
import went
from test_thoughts_page import call, called, live, pending  # noqa: F401 — live 는 픽스처다
from test_thoughts_work import broken, issue
from test_tidy import thought
from test_went import _memo

MID, NEW, LATER = "20261230-091500-ab", "20261230-100000-cd", "20991230-110000-ef"          # LATER 는 지운 뒤에 만든 메모다
MORE = "20261230-110000-ef"
A, B = "261226_143200", "261226_150000"
TA, TB = "12-26 14:32", "12-26 15:00"


@pytest.fixture(autouse=True)
def _running(monkeypatch):
    """`running` 에 든 이름의 세션만 돈다."""
    labels = set()
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: labels)
    return labels


def memo(rids, *topics, mid=MID, todos=(), raw=None, **meta):
    """`topics` 는 (제목, 녹음 시각)이고 시각이 빈 글이면 「녹음:」 줄이 없다. 녹음에도 이 메모를 적는다."""
    notes = "# 제목\n" + "".join(f"\n## {t}\n" + (f"녹음: {at}\n" if at else "") + "글\n" for t, at in topics)
    notes += ("\n## 액션 아이템\n" + "".join(f"- [ ] {t}\n" for t in todos)) if todos else ""
    _memo(mid, notes, thoughts=rids, **{"recs": rids, "units": [], **meta})
    if raw is not None:
        with open(os.path.join(memos.MEMOS_DIR, mid, "raw.txt"), "w", encoding="utf-8") as f:
            f.write(raw)
    for rid in rids:
        thoughts.add_memo(rid, mid, "a1")


def bundle(*srcs, rids, mid=NEW, topics=(("묶은 것", ""),), **meta):
    """주제들(`uid`)을 묶어 다 쓴 메모."""
    went.wait(mid, [went.row(*went.find(u), "into", into=mid) for u in srcs])
    memo(rids, *topics, mid=mid, **{"recs": [], "units": list(srcs), **meta})
    went.settle()


def ran(mid=NEW):
    """10분 전에 띄운 세션 — `_running` 에 없으면 진 것이다."""
    return {"label": mid, "at": int(time.time()) - 600}


def uid(title, mid=MID):
    return memounits.uid(mid, title)


def go(title, act="issue", mid=MID, **more):
    """주제를 보낸다. 이슈면 새로 만들어 번호를 준다."""
    if act == "issue":
        more = {"issue": issue(), **more}
    went.add([went.row(*went.find(uid(title, mid)), act, **more)])
    return more.get("issue")


def book_file(change):
    """이음 기록을 손으로 고친다."""
    path = os.path.join(thoughts.QUICK_DIR, "went.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    change(data)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def old_rows():
    """`sure` 를 적기 전의 줄로 되돌린다."""
    book_file(lambda data: [r.pop("sure", None) for r in data["rows"]])


def unmark():
    """지우는 표시를 적기 전에 지운 메모로 되돌린다."""
    book_file(lambda data: data.pop("gone", None))


def unissue(n):
    conn = tracker.connect()
    try:
        tracker.delete(conn, n)
    finally:
        conn.close()


def pile(issues=None):
    return thoughtclean.pile(tw.book(), tw.States(), issues)


def told(ids=(), left=0, busy=0, unsure=0):
    return thoughtclean.Pile(list(ids), left, busy, unsure)


# ── 지울 것 ─────────────────────────────────────────────────────────────────


def test_바로_이슈가_된_녹음은_지울_것이다():
    r, _other = thought("생각"), thought("이슈가 안 된 것", B)
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    got = pile()
    assert got == told([r]) and got.kept == 0


def test_이슈가_된_통화는_집지도_세지도_않는다():
    r, c = thought("생각"), called()
    went.add([{"rid": x, "act": "issue", "issue": issue()} for x in (r, c)])
    assert pile() == told([r])


def test_새것부터_준다():
    a, b = thought("하나", A), thought("둘", B)
    went.add([{"rid": r, "act": "issue", "issue": issue()} for r in (a, b)])
    assert pile().ids == [b, a]


def test_주제_둘_가운데_하나만_이슈면_남긴다():
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    go("첫째")
    got = pile()
    assert got == told(left=1) and got.kept == 1
    go("둘째", "off")
    assert pile() == told([r])


def test_시각이_맞는_녹음만_지울_것이다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB))
    go("첫째")
    assert pile() == told([a])


def test_하나로_쓴_이슈_글은_시각과_상관없이_모두다():
    a, b = thought("하나", A), thought("둘", A)
    memo([a, b], ("이슈 글", TA), one=True)
    go("이슈 글")
    assert sorted(pile().ids) == sorted([a, b]) and pile().kept == 0


def test_절이_없는_메모는_전체가_하나라_모두다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b])
    with open(os.path.join(memos.MEMOS_DIR, MID, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 제목\n\n글\n")
    go("*")
    assert pile() == told([b, a])


def test_메모째_담은_이슈는_주제를_안_가린다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", ""), ("둘째", ""))
    went.add([went.whole_row(MID, memos.load_meta(MID), issue())])
    assert pile() == told([b, a])
    old_rows()
    assert pile() == told([b, a])
    memos.handle_delete(MID)
    assert pile() == told([b, a])
    unmark()                            # 메모째 담은 것은 표시가 없어도 남은 주제가 없다
    assert pile() == told([b, a])


def test_메모를_지워도_적어_둔_것으로_안다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", f"{TA}, {TB}"))
    go("첫째")
    memos.handle_delete(MID)
    assert pile() == told([b, a])
    old_rows()
    assert pile() == told(unsure=2)


def test_녹음이_하나뿐인_옛_줄은_메모를_지워도_안다():
    r = thought("생각")
    memo([r], ("첫째", ""))
    go("첫째")
    old_rows()
    memos.handle_delete(MID)
    assert pile() == told([r])
    unmark()                            # 그때 주제가 더 있었는지 모른다
    assert pile() == told(unsure=1)


def test_옛_줄은_메모로_다시_잰다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", ""))
    go("첫째"), go("둘째")
    old_rows()
    assert pile() == told([a], unsure=1)


def test_이슈로_좁혀_센다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB))
    n = go("첫째")
    go("둘째")
    assert pile({n}) == told([a]) and pile(set()) == told() and pile() == told([b, a])


# ── 남길 것 ─────────────────────────────────────────────────────────────────


def test_시각을_못_맞춘_줄은_근거가_아니다():
    memo([thought("하나", A), thought("둘", B)], ("첫째", ""))
    go("첫째")
    assert pile() == told(unsure=2)


def test_같은_분의_둘은_못_가른다():
    memo([thought("하나", A), thought("둘", A)], ("첫째", TA))
    go("첫째")
    assert pile() == told(unsure=2)


def test_같은_분의_하나를_지워도_남은_것이_그것이라_하지_않는다():
    """지운 녹음의 것일 수 있다. 정리에 준 글이 그 분에 둘이었다고 말한다."""
    a, b, c = thought("하나", A), thought("둘", A), thought("셋", B)
    raw = tidy._raw(tidy.material([a, b, c], [])[0], [])
    memo([a, b, c], ("첫째", TA), ("둘째", TB), raw=raw)
    thoughts.delete(a, "")
    go("첫째"), go("둘째")
    assert pile() == told([c], unsure=1)        # c 는 지운 것이 있어도 제 분에 혼자다
    old_rows()
    assert pile() == told([c], unsure=1)
    os.remove(os.path.join(memos.MEMOS_DIR, MID, "raw.txt"))
    assert pile() == told(unsure=2)             # 준 글이 없으면 지운 것의 시각을 모른다


def test_시각이_없는_주제가_남으면_그_메모의_녹음을_모두_남긴다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("모르는 것", ""))
    go("첫째")
    assert pile() == told(left=1)


def test_못_맞춘_분이_섞인_주제가_남아도_남긴다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", f"{TB}, 12-26 15:01"))
    go("첫째")
    assert pile() == told(left=1)


def test_주제가_없는_메모는_할_일이_남았나_본다():
    r = thought("생각")
    memo([r], todos=("하나", "둘"))
    go("todo:하나")
    assert pile() == told(left=1)
    go("todo:둘")
    assert pile() == told([r])


def test_주제가_있으면_할_일은_안_본다():
    r = thought("생각")
    memo([r], ("첫째", ""), todos=("하나",))
    go("첫째")
    assert pile() == told([r])


def test_할_일만_이슈가_된_녹음은_남긴다():
    r = thought("생각")
    memo([r], ("첫째", ""), todos=("하나",))
    go("todo:하나")
    assert pile() == told(left=1)


def test_다른_메모에_남은_주제가_있으면_남긴다():
    r = thought("생각")
    memo([r], ("첫째", ""))
    memo([r], ("다른 글", ""), mid=NEW)
    go("첫째")
    assert pile() == told(left=1)


def test_글을_못_읽는_다_된_메모가_있으면_남긴다():
    r = thought("생각")
    memo([r], ("첫째", ""))
    memo([r], ("다른 글", ""), mid=NEW)
    go("첫째")
    os.remove(os.path.join(memos.MEMOS_DIR, NEW, "notes.md"))
    assert pile() == told(left=1)


def test_이슈를_지우면_지울_것이_아니다():
    r = thought("생각")
    memo([r], ("첫째", ""))
    n = go("첫째")
    conn = tracker.connect()
    try:
        tracker.delete(conn, n)
    finally:
        conn.close()
    got = pile()
    assert got == told() and got.kept == 0


def test_두_이슈_가운데_하나를_지우면_그_주제가_남는다():
    r = thought("생각")
    memo([r], ("첫째", ""), ("둘째", ""))
    n = go("첫째")
    go("둘째")
    assert pile() == told([r])
    conn = tracker.connect()
    try:
        tracker.delete(conn, n)
    finally:
        conn.close()
    assert pile() == told(left=1)


# ── 도는 정리 ───────────────────────────────────────────────────────────────


def test_도는_정리에_든_녹음은_뺀다(_running):
    r = thought("생각")
    memo([r], ("첫째", ""))
    go("첫째")
    memo([r], mid=NEW, status="처리중", run=ran())
    _running.add(NEW)
    assert pile() == told(busy=1)
    _running.clear()                    # 졌다
    assert pile() == told([r])


def test_도는_묶음에_걸린_주제의_녹음은_뺀다(_running):
    """새 메모가 녹음에 적히기 전에도 안다."""
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB), ("셋째", TA))
    go("첫째"), go("둘째")
    _memo(NEW, "", status="처리중", thoughts=[a], recs=[], units=[uid("셋째")], run=ran())
    went.wait(NEW, [went.row(*went.find(uid("셋째")), "into", into=NEW)])
    _running.add(NEW)
    assert pile() == told([b], busy=1)
    _running.clear()
    assert pile() == told([b], left=1)


def test_메타를_고쳐_쓰는_중인_메모는_도는_것으로_본다():
    r = thought("생각")
    memo([r], ("첫째", ""))
    memo([r], ("다른 글", ""), mid=NEW)
    go("첫째")
    with open(os.path.join(memos.MEMOS_DIR, NEW, "meta.json"), "w") as f:
        f.write('{"title": ')
    assert pile() == told(busy=1)
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, NEW))         # 표시 없이 없어졌다
    assert pile() == told(unsure=1)


# ── 묶은 메모 ───────────────────────────────────────────────────────────────


def test_묶은_글이_이슈가_되면_재료의_녹음도_지울_것이다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB))
    bundle(uid("첫째"), uid("둘째"), rids=[a, b], one=True)
    assert pile() == told()
    go("묶은 것", mid=NEW)
    assert pile() == told([b, a])


@pytest.mark.parametrize("topics", [(("묶은 것", ""),), (("묶은 것", f"{TA}, {TB}"),)])
@pytest.mark.parametrize("whole", [False, True])
def test_못_가른_주제를_묶어도_확실해지지_않는다(topics, whole):
    """시각 없는 주제를 묶으면 새 메모에는 앞 메모의 녹음이 모두 적힌다 — 그 가운데 글에 안 들어간 것이 있을 수 있다."""
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", ""))
    bundle(uid("첫째"), rids=[a, b], topics=topics, one=True)
    if whole:
        went.add([went.whole_row(NEW, memos.load_meta(NEW), issue())])
    else:
        go("묶은 것", mid=NEW)
    assert pile() == told(unsure=2)
    old_rows()
    assert pile() == told(unsure=2)
    memos.handle_delete(NEW)
    assert pile() == told(unsure=2)


def test_녹음이_하나만_남은_묶음도_재료를_따라간다():
    """앞 메모의 다른 녹음을 지운 뒤 묶으면 새 메모에는 하나만 적힌다 — 묶은 주제는 지운 녹음의 것일 수 있다."""
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", ""), ("둘째", ""))
    thoughts.delete(a, "")
    bundle(uid("첫째"), rids=[b], one=True)
    go("묶은 것", mid=NEW)
    go("둘째", "off")
    assert pile() == told(unsure=1)
    old_rows()
    memos.handle_delete(NEW)
    assert pile() == told(unsure=1)


def test_녹음에_안_적힌_묶음도_따라간다():
    """주제의 시각이 일부만 맞으면 묶은 메모에는 맞은 녹음만 적힌다. 못 맞춘 분의 녹음은 그 메모를 따라가야 안다."""
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TB), ("섞인 것", f"{TA}, 12-26 15:01"))
    go("첫째")
    bundle(uid("섞인 것"), rids=[a])
    assert pile() == told(left=1)
    go("묶은 것", "off", mid=NEW)
    assert pile() == told([b])


def test_묶은_메모를_다시_쓰다_지면_그_생각은_남은_것이다():
    """앞 메모의 주제는 「묶어 정리함」이라 거기서는 안 보인다."""
    r = thought("생각")
    memo([r], ("첫째", ""), ("둘째", ""))
    go("첫째")
    bundle(uid("둘째"), rids=[r])
    assert pile() == told(left=1)
    _memo(NEW, "", status="처리중", thoughts=[r], recs=[], units=[uid("둘째")], run=ran())
    assert tw.States().get(NEW)["state"] == "fail"
    assert pile() == told(left=1)
    went.add([went.whole_row(NEW, memos.load_meta(NEW), issue())])
    assert pile() == told([r])


def rerun_fails(monkeypatch, mid=MID):
    """그 자리에서 다시 정리하다 진다 — 앞의 글은 남는다."""
    def launch(m):
        memos._write_meta(m, {**memos.load_meta(m), "run": ran(m)})
    monkeypatch.setattr(memos, "launch", launch)
    assert memos.handle_rerun(mid)[0] == 302
    assert tw.States().get(mid)["state"] == "fail" and went.of_memo(mid) == []


def test_다시_정리하다_진_메모에_남은_주제가_있으면_남긴다(monkeypatch):
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TA))
    went.add([{"rid": r, "act": "issue", "issue": issue()} for r in (a, b)])
    assert pile() == told([b], left=1)
    rerun_fails(monkeypatch)
    assert pile() == told([b], left=1)          # b 는 그 글의 어느 주제에도 안 나온다
    went.add([went.whole_row(MID, memos.load_meta(MID), issue())])
    assert pile() == told([b, a])


@pytest.mark.parametrize("text", ["", "# 제목\n", "# 제목\n\n## 액션 아이템\n"])
def test_글을_못_쓰고_진_첫_정리는_막지_않는다(text):
    r = thought("생각")
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    _memo(MID, text, status="처리중", thoughts=[r], recs=[r], units=[], run=ran(MID))
    thoughts.add_memo(r, MID, "a1")
    assert tw.States().get(MID)["state"] == "fail" and pile() == told([r])


# ── 지운 메모 ───────────────────────────────────────────────────────────────


def test_주제가_남은_메모를_지워도_남긴다():
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    n = go("첫째")
    before = tw.book()
    assert memos.handle_delete(MID)[0] == 302 and memos.load_meta(MID) is None
    assert pile() == told(left=1)
    old_rows()
    assert pile() == told(left=1)
    after = tw.book()                           # 표시는 주제도 이슈도 「일 아님」도 아니다
    assert after._rows == [{k: v for k, v in x.items() if k != "sure"} for x in before._rows]
    assert not after.off(r) and [i["id"] for i, _rows in after.made()] == [n]


def test_지운_메모에서_다_정해진_녹음만_지울_것이다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB), ("셋째", TA))
    go("첫째"), go("셋째", "off")
    went.add([{"rid": b, "act": "issue", "issue": issue()}])
    memos.handle_delete(MID)
    assert pile() == told([a], left=1)


def test_표시가_없는_지운_메모는_확실하지_않다():
    """주제가 더 있었는지 모른다. 다른 이슈가 확실해도 그렇다."""
    r = thought("생각")
    memo([r], ("첫째", TA))
    go("첫째")
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    memos.handle_delete(MID)
    assert pile() == told([r])
    unmark()
    assert pile() == told(unsure=1)


@pytest.mark.parametrize("bad", [PermissionError(13, "x"), went.Broken("x"), sqlite3.OperationalError("x"), KeyError("x")])
def test_표시를_못_적어도_메모는_지워진다(monkeypatch, bad):
    r = thought("생각")
    memo([r], ("첫째", TA))
    go("첫째")

    def boom(*a):
        raise bad
    monkeypatch.setattr(went, "bury", boom)
    assert memos.handle_delete(MID)[0] == 302 and memos.load_meta(MID) is None
    assert pile() == told(unsure=1)


def test_이음이_없던_메모를_지워도_남은_주제를_안다():
    r = thought("생각")
    memo([r], ("첫째", TA))
    memo([r], ("다른 글", TA), mid=NEW)
    go("첫째")
    memos.handle_delete(NEW)
    assert pile() == told(left=1)


def test_글을_못_읽는_메모를_지워도_남긴다():
    r = thought("생각")
    memo([r], ("첫째", TA))
    go("첫째")
    os.remove(os.path.join(memos.MEMOS_DIR, MID, "notes.md"))
    memos.handle_delete(MID)
    assert pile() == told(left=1)


def test_지운_뒤_이슈를_지우면_그_주제가_남는다():
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    n = go("첫째")
    go("둘째")
    memos.handle_delete(MID)
    assert pile() == told([r])
    unissue(n)
    assert pile() == told(left=1)


def test_지우고_다시_정리해_다_보내면_지울_것이다():
    """새 메모는 그 녹음의 글을 통째로 다시 정리했다 — 앞 메모에 남았던 것도 거기 있다."""
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    go("첫째")
    memos.handle_delete(MID)
    memo([r], ("새 첫째", TA), ("새 둘째", TA), mid=LATER)
    go("새 첫째", mid=LATER)
    assert pile() == told(left=1)
    n = go("새 둘째", mid=LATER)
    assert pile() == told([r])
    memos.handle_delete(LATER)
    assert pile() == told([r])
    unissue(n)
    assert pile() == told(left=1)


def test_다시_정리한_글에_안_나온_녹음은_앞의_남은_것이_산다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TB))
    go("첫째")
    went.add([{"rid": b, "act": "issue", "issue": issue()}])
    memos.handle_delete(MID)
    memo([a, b], ("새것", TA), mid=LATER)
    go("새것", mid=LATER)
    assert pile() == told([a], left=1)


def test_지우기_전에_만든_다른_메모는_남은_것을_덮지_않는다():
    r = thought("생각")
    memo([r], ("첫째", TA))
    memo([r], ("다른 글", TA), mid=NEW)
    go("다른 글", mid=NEW)
    memos.handle_delete(MID)
    assert pile() == told(left=1)


def split(r):
    """주제 하나는 이슈, 하나는 새 메모로 묶었다."""
    memo([r], ("첫째", TA), ("둘째", TA))
    go("첫째")
    bundle(uid("둘째"), rids=[r])


def test_앞_메모를_지워도_묶은_메모가_말한다():
    r = thought("생각")
    split(r)
    memos.handle_delete(MID)
    assert pile() == told(left=1)
    go("묶은 것", mid=NEW)
    assert pile() == told([r])
    memos.handle_delete(NEW)
    assert pile() == told([r])


def test_앞_메모를_지운_뒤_남은_묶음을_지우면_남긴다():
    r = thought("생각")
    split(r)
    memos.handle_delete(MID)
    memos.handle_delete(NEW)
    assert pile() == told(left=1)


def test_묶은_메모를_지우면_앞_메모의_주제가_다시_남는다():
    r = thought("생각")
    split(r)
    go("묶은 것", "off", mid=NEW)
    assert pile() == told([r])
    memos.handle_delete(NEW)
    assert pile() == told(left=1)
    go("둘째", "off")
    assert pile() == told([r])


def test_다_안_보낸_묶음을_지우면_앞_메모의_주제로_돌아간다():
    r = thought("생각")
    split(r)
    memos.handle_delete(NEW)
    assert pile() == told(left=1)
    go("둘째", "off")
    assert pile() == told([r])


def test_일부만_보낸_묶음을_지우면_나머지는_남은_것이다():
    """새 메모에서 이슈가 하나 나왔으면 앞 메모의 주제는 「묶어 정리함」 그대로라 어디서도 안 보인다."""
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    go("첫째")
    bundle(uid("둘째"), rids=[r], topics=(("하나", TA), ("둘", TA)))
    go("하나", mid=NEW)
    memos.handle_delete(NEW)
    assert tw.book().of(MID, went.of_memo(MID)[1])["act"] == "into" and pile() == told(left=1)


def test_앞_메모를_표시_없이_지웠으면_묶은_메모에_남은_것이_산다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA))
    memo([b], ("둘째", TB), mid=MORE)
    bundle(uid("첫째"), uid("둘째", MORE), rids=[a, b], topics=(("묶은 것", ""),))
    went.add([{"rid": b, "act": "issue", "issue": issue()}])
    memos.handle_delete(MORE)
    unmark()
    memos.handle_delete(NEW)
    go("첫째", "off")
    assert pile() == told(left=1)


def test_바로_골라_함께_묶은_녹음에_남은_것은_되돌아가지_않는다():
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA))
    go("첫째")
    bundle(uid("둘째"), rids=[r], recs=[r])
    memos.handle_delete(NEW)
    go("둘째", "off")
    assert pile() == told(left=1)


def test_다시_정리한_새_메모를_지우면_앞_메모가_말한다(monkeypatch):
    r = thought("생각")
    memo([r], ("첫째", TA), ("둘째", TA), raw="글")
    go("첫째")
    monkeypatch.setattr(memos, "launch", lambda m: None)
    new = memos.handle_rerun(MID)[2].rsplit("/", 1)[1]
    memo([r], ("첫째 다시", TA), ("둘째 다시", TA), mid=new, redo_of=MID)
    assert pile() == told(left=1)
    memos.handle_delete(new)
    assert pile() == told(left=1)
    go("둘째", "off")
    assert pile() == told([r])


@pytest.mark.parametrize("end", ["글", "짐", "지움"])
def test_묶는_사이에_앞_메모를_지우면_묶음이_어떻게_끝났나로_안다(_running, end):
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TA), ("둘째", TA))
    go("첫째")
    went.add([{"rid": b, "act": "issue", "issue": issue()}])
    went.wait(NEW, [went.row(*went.find(uid("둘째")), "into", into=NEW)])
    _memo(NEW, "", status="처리중", thoughts=[a], recs=[], units=[uid("둘째")], run=ran())
    thoughts.add_memo(a, NEW, "a1")
    _running.add(NEW)
    memos.handle_delete(MID)
    assert pile() == told([b], busy=1)
    _running.clear()
    if end == "글":
        memo([a], ("묶은 것", TA), mid=NEW, recs=[], units=[uid("둘째")])
        assert pile() == told([b], left=1)
        go("묶은 것", "off", mid=NEW)
        assert pile() == told([b, a])
        return
    if end == "지움":
        memos.handle_delete(NEW)
    assert pile() == told([b], left=1)          # 그 주제는 그 메모에만 있었다


def test_못_맞춘_분의_녹음도_지운_메모를_따라간다():
    a, b = thought("하나", A), thought("둘", B)
    memo([a, b], ("첫째", TB), ("섞인 것", f"{TA}, 12-26 15:01"))
    go("첫째")
    bundle(uid("섞인 것"), rids=[a])
    memos.handle_delete(MID)
    assert pile() == told(left=1)
    memos.handle_delete(NEW)
    assert pile() == told(left=1)


def test_다시_정리하다_진_메모를_지워도_남긴다(monkeypatch):
    r = thought("생각")
    memo([r], ("첫째", TA))
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    rerun_fails(monkeypatch)
    memos.handle_delete(MID)
    assert pile() == told(left=1)


def test_글_없이_진_메모를_지우면_막지_않는다():
    r = thought("생각")
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    _memo(MID, "", status="처리중", thoughts=[r], recs=[r], units=[], run=ran(MID))
    thoughts.add_memo(r, MID, "a1")
    memos.handle_delete(MID)
    assert pile() == told([r])


# ── 지우는 문 ───────────────────────────────────────────────────────────────


@pytest.fixture
def hand(monkeypatch):
    monkeypatch.setattr(tracker, "by_hand_now", lambda: True)


def clean(*rids):
    code, body, ctype = tp.post_clean("/thoughts/clean", {"pick": list(rids)})
    assert ctype == "application/json"
    return code, json.loads(body)


def test_post_clean_은_누를_때_다시_잰다(hand, _running):
    a, b, c = thought("하나", A), thought("둘", B), thought("셋")
    went.add([{"rid": r, "act": "issue", "issue": issue()} for r in (a, b, c)])
    shown = pile().ids
    memo([a], mid=NEW, status="처리중", run=ran())
    _running.add(NEW)
    thoughts.delete(b, "")
    assert set(shown) == {a, b, c}
    assert clean(a, b, c, c) == (200, {"done": [b, c], "left": [a]})
    assert thoughts.load_meta(a) and thoughts.load_meta(c) is None


def test_post_clean_은_이슈가_안_된_녹음을_안_지운다(hand):
    a, b, wait = thought("하나", A), thought("둘", B), pending("261226_120000", "failed", why="empty")
    went.add([{"rid": b, "act": "issue", "issue": issue()}])
    assert clean(a, wait) == (200, {"done": [], "left": [a, wait]})
    assert thoughts.load_meta(a) and thoughts.load_meta(b) and tp.apprec.load(wait)


def test_post_clean_은_메모와_이슈를_남긴다(hand):
    r = thought("생각")
    memo([r], ("첫째", ""))
    n = go("첫째")
    assert clean(r) == (200, {"done": [r], "left": []})
    assert memos.load_meta(MID) and [i["id"] for i in tw.book().issues_of_memo(MID)] == [n]
    assert pile() == told()


def test_post_clean_은_못_지운_것을_말한다(hand, monkeypatch):
    r = thought("생각")
    went.add([{"rid": r, "act": "issue", "issue": issue()}])

    def boom(rid, inbox):
        raise PermissionError(13, "비밀 경로")
    monkeypatch.setattr(thoughts, "delete", boom)
    assert clean(r) == (200, {"done": [], "left": [r]})


def test_post_clean_은_고른_것이_없으면_안_한다(hand):
    assert clean() == (409, {"message": "지울 녹음이 없다"})


def test_post_clean_은_기록을_못_읽으면_안_지운다(hand):
    r = thought("생각")
    broken()
    assert clean(r) == (409, {"message": "이슈로 간 기록을 읽지 못해 지우지 않았다"})
    assert thoughts.load_meta(r)


def test_post_clean_은_사람_손만(live):  # noqa: F811
    r = thought("생각")
    went.add([{"rid": r, "act": "issue", "issue": issue()}])
    code, _h, body = call(f"{live}/thoughts/clean", {"pick": r}, {"X-Watchdog-Caller": "session"})
    assert code == 403 and json.loads(body) == {"message": tp._BY_HAND} and thoughts.load_meta(r)
    code, _h, body = call(f"{live}/thoughts/clean", {"pick": r})
    assert (code, json.loads(body)) == (200, {"done": [r], "left": []}) and thoughts.load_meta(r) is None


# ── 답을 잃은 뒤의 줄 ───────────────────────────────────────────────────────


@pytest.mark.parametrize("lost, button, want", [(True, False, ""), (True, True, "말"), (False, False, "말")])
def test_답을_잃었다는_말은_단추가_없어지면_거둔다(lost, button, want):
    """지웠는데 답만 잃었으면 다시 받은 화면에 단추가 없다. 「다시 눌러도 된다」가 남으면 누를 것이 없고 서버의 줄을 가린다."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node 가 없다")
    with open(os.path.join(os.path.dirname(tp.__file__), "web", "thoughts.js"), encoding="utf-8") as f:
        js = f.read()
    paint = js[js.index("  function cleanPaint(){"):js.index("  function clean(b){")]
    code = f"""
var busy=false,cleanSay='말',cleanWarn=false,cleanLost={json.dumps(lost)},root={{dataset:{{view:'issue'}}}},line={{textContent:'서버의 줄',dataset:{{}}}};
var b={json.dumps(button)}?{{dataset:{{ids:'a'}},removeAttribute:function(){{}},setAttribute:function(){{}}}}:null;
function one(s){{return s==='[data-do=clean]'?b:line;}}
{paint}
cleanPaint();console.log(JSON.stringify([cleanSay,line.textContent]));"""
    out = subprocess.run([node, "-e", code], capture_output=True, text=True, check=True, timeout=30).stdout
    assert json.loads(out) == [want, want or "서버의 줄"]
