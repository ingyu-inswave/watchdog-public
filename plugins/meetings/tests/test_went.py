"""「어디로 갔나」의 기록(이슈 #20856 설계 4.1). 자리는 `isolate` 의 임시 폴더다."""
import json
import os
import threading
import time

import pytest

import memos
import memounits
import migrate
import thoughts
import tracker
import went

MID = "20261230-091500-ab"
NEW = "20261230-100000-cd"
RA, RB, GONE = "a" * 32, "b" * 32, "c" * 32            # 녹음 번호는 32자리 16진수다
NOTES = """# 폰

## 제목이 잘린다
녹음: 12-30 09:05
두 줄까지

## 알림이 겹친다
글

## 액션 아이템
- [ ] 차이를 적는다
- [ ] 다시 재기
"""


def _memo(mid=MID, notes=NOTES, **meta):
    d = os.path.join(memos.MEMOS_DIR, mid)
    os.makedirs(d, exist_ok=True)
    meta = {"title": "아이디어 1건", "subject": "폰 불편", "source": "quick", "status": "완료", **meta}
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    with open(os.path.join(d, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes)
    return meta


def _rec(rid, at):
    os.makedirs(os.path.join(thoughts.QUICK_DIR, rid))
    with open(os.path.join(thoughts.QUICK_DIR, rid, "meta.json"), "w", encoding="utf-8") as f:
        json.dump({"id": rid, "at": int(time.mktime(at + (0, 0, -1))), "secs": 1, "arrived": 0, "made": 0,
                   "phone": "p", "ext": ".ogg", "memos": []}, f)


def _row(act, n=0, mid=MID, **more):
    meta = memos.load_meta(mid)
    return went.row(mid, meta, went.of_memo(mid)[n], act, **more)


def _issue(conn, title="제목이 잘린다", **more):
    return tracker.create(conn, title, size="S", **more)


def _view():
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _file():
    return os.path.join(thoughts.QUICK_DIR, "went.json")


def _saved():
    with open(_file(), encoding="utf-8") as f:
        return json.load(f)


def test_완료된_메모만_단위가_있고_글이_바뀌면_다시_읽는다():
    _memo(status="처리중")
    assert went.of_memo(MID) == [] and went.of_memo("없는것") == []
    _memo()
    first = went.of_memo(MID)
    assert [u.key for u in first] == ["제목이 잘린다", "알림이 겹친다", "todo:차이를 적는다", "todo:다시 재기"]
    _memo(notes="# 폰\n\n두고 왔다\n")
    assert [(u.key, u.title) for u in went.of_memo(MID)] == [("*", "폰 불편")]


def test_uid_로_찾는다():
    _memo()
    u = memounits.uid(MID, "알림이 겹친다")
    mid, meta, unit = went.find(u)
    assert (mid, meta["subject"], unit.key) == (MID, "폰 불편", "알림이 겹친다")
    assert went.find(memounits.uid(MID, "없는 절")) is None and went.find("u-x") is None
    _memo(status="처리중")
    assert went.find(u) is None


def test_녹음을_시각으로_맞춘다():
    _rec(RA, (2026, 12, 30, 9, 5, 40))
    _rec(RB, (2026, 12, 30, 9, 6, 0))
    meta = _memo(thoughts=[RA, RB, GONE])
    cut, plain = went.of_memo(MID)[:2]
    assert went.rids(meta, cut) == [RA]
    assert went.rids(meta, plain) == [RA, RB, GONE]       # 시각이 없으면 전부


def test_시각이_없는_단위는_녹음을_읽지_않고_전부다(monkeypatch):
    meta = _memo(thoughts=[RA, RB])
    monkeypatch.setattr(thoughts, "load_meta", lambda rid: pytest.fail("녹음을 읽었다"))
    assert went.rids(meta, went.of_memo(MID)[1]) == [RA, RB]


def test_이슈로_간_것을_적고_다시_읽는다(conn):
    _rec(RA, (2026, 12, 30, 9, 5, 0))
    _memo(thoughts=[RA])
    iid = _issue(conn)
    r = _row("issue", issue=iid)
    assert {k: r[k] for k in r if k not in ("at", "read")} == {"mid": MID, "key": "제목이 잘린다", "title": "제목이 잘린다", "memo": "폰 불편",
                                                "rids": [RA], "sure": [RA], "act": "issue", "issue": iid}
    went.add([r])
    assert _saved() == {"v": 1, "rows": [r], "wait": {}}
    view = _view()
    cut, plain = went.of_memo(MID)[:2]
    brief = {"id": iid, "title": "제목이 잘린다", "state": "open"}
    assert view.of(MID, cut) == {"act": "issue", "issue": brief, "into": "", "at": r["at"]}
    assert view.of(MID, plain) is None
    assert view.issues_of(RA) == [brief] and view.issues_of("rid-x") == []
    assert view.issues_of_memo(MID) == [brief] and view.issues_of_memo(NEW) == []
    assert view.from_issue(iid) == [r] and view.from_issue(iid + 1) == []
    assert view.made() == [(brief, [r])]


def test_일_아님과_묶음은_갈아_끼운다(conn):
    _memo()
    iid = _issue(conn)
    went.add([_row("off"), {"rid": RA, "act": "off"}])
    view = _view()
    unit = went.of_memo(MID)[0]
    assert view.of(MID, unit)["act"] == "off" and view.of(MID, unit)["issue"] is None
    assert view.off(RA) and not view.off(RB)
    _memo(NEW)
    went.add([_row("into", into=NEW)])
    assert _view().of(MID, unit)["into"] == NEW
    went.add([_row("issue", issue=iid)])
    went.add([_row("issue", issue=iid + 100)])
    assert [r["act"] for r in _saved()["rows"] if r.get("key") == unit.key] == ["issue", "issue"]
    went.add([{"rid": RA, "act": "off"}])
    assert len([r for r in _saved()["rows"] if "rid" in r]) == 1


def test_되돌리기는_이슈_줄을_안_지운다(conn):
    _memo()
    went.add([_row("issue", 0, issue=_issue(conn)), _row("off", 1), _row("into", 2, into=NEW), {"rid": RA, "act": "off"},
              {"rid": RB, "act": "off"}])
    keys = [u.key for u in went.of_memo(MID)]
    went.undo([memounits.uid(MID, k) for k in keys], [RA])
    left = _saved()["rows"]
    assert [(r.get("key"), r.get("rid"), r["act"]) for r in left] == [("제목이 잘린다", None, "issue"), (None, RB, "off")]


@pytest.mark.parametrize("bad", [b"{not json", b"\xff\xfe", b"[]", b'{"v": 2, "rows": []}',
                                 b'{"v": 1, "rows": [{"act": "issue", "mid": "a", "key": "b", "at": 1}]}',
                                 b'{"v": 1, "rows": [], "wait": {"a": [1]}}',
                                 b'{"v": 1, "rows": [{"act": "off", "at": 1}]}',
                                 b'{"v": 1, "rows": [{"act": "off", "mid": "a", "at": 1}]}',
                                 b'{"v": 1, "rows": [], "wait": {"a": [{"act": "off", "rid": "r", "at": 1, "had": "1"}]}}'])
def test_못_읽는_파일은_덮어쓰지_않는다(bad, conn):
    _memo()
    r = _row("off")
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(_file(), "wb") as f:
        f.write(bad)
    for call in (lambda: went.add([r]), lambda: went.undo([memounits.uid(MID, r["key"])]), lambda: went.wait(NEW, [r]),
                 lambda: went.unwait(NEW), went.settle, lambda: went.view(conn)):
        with pytest.raises(went.Broken):
            call()
    with open(_file(), "rb") as f:
        assert f.read() == bad


def test_확실한_녹음을_따로_적는다(conn):
    """`rids` 는 못 맞추면 메모의 녹음 전부라 지울 근거가 못 된다(이슈 #20897)."""
    _rec(RA, (2026, 12, 30, 9, 5, 0))
    _rec(RB, (2026, 12, 30, 9, 6, 0))
    meta = _memo(thoughts=[RA, RB])
    cut, plain = went.of_memo(MID)[:2]
    assert (went.sure(MID, meta, cut), went.sure(MID, meta, plain)) == ([RA], [])
    r = _row("off", 1)
    assert (r["rids"], r["sure"]) == ([RA, RB], [])
    assert went.whole_row(MID, meta, 1)["sure"] == [RA, RB]
    n = _issue(conn)
    went.add([_row("issue", 0, issue=n), {"rid": RB, "act": "issue", "issue": n}, r])
    view = _view()
    assert [x.get("key") for x in view.rows_of(RA)] == ["제목이 잘린다"] and [x.get("rid") for x in view.rows_of(RB)] == [RB]
    assert view.rows_of(GONE) == []


@pytest.mark.parametrize("sure", ["글", [1], None, {}])
def test_확실한_녹음이_글자_목록이_아니면_못_읽는_기록이다(sure, conn):
    _memo()
    went.add([_row("off")])
    data = _saved()
    data["rows"][0]["sure"] = sure
    with open(_file(), "w", encoding="utf-8") as f:
        json.dump(data, f)
    with pytest.raises(went.Broken):
        went.view(conn)


def test_확실한_녹음을_안_적은_옛_줄도_읽힌다(conn):
    _memo()
    went.add([_row("off")])
    data = _saved()
    del data["rows"][0]["sure"]
    with open(_file(), "w", encoding="utf-8") as f:
        json.dump(data, f)
    assert went.view(conn).of(MID, went.of_memo(MID)[0])["act"] == "off"


@pytest.mark.parametrize("gone", ["글", [], {MID: []}, {MID: {"at": 1}}, {MID: {"at": 1, "done": True, "rids": [1], "left": [], "back": [], "full": [], "into": {}}}])
def test_지운_메모의_표시가_꼴이_다르면_못_읽는_기록이다(gone, conn):
    _memo()
    went.add([_row("off")])
    data = {**_saved(), "gone": gone}
    with open(_file(), "w", encoding="utf-8") as f:
        json.dump(data, f)
    with pytest.raises(went.Broken):
        went.view(conn)


def test_지운_메모의_표시는_다른_쓰기에_안_없어진다(conn):
    mark = {"at": 1, "done": True, "rids": [RA], "left": [RA], "back": [], "full": [], "into": {NEW: [RA]}}
    went.bury(MID, mark)
    went.add([{"rid": RB, "act": "off"}])
    assert _saved()["gone"] == {MID: mark} and _view().mark(MID) == mark and _view().mark(NEW) is None


def test_동시에_적어도_둘_다_남는다():
    _memo()
    rows = [{"rid": f"rid-{n}", "act": "off"} for n in range(8)]
    gate = threading.Barrier(8)

    def put(r):
        gate.wait()
        went.add([r])

    threads = [threading.Thread(target=put, args=(r,)) for r in rows]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r["rid"] for r in _saved()["rows"]) == [f"rid-{n}" for n in range(8)]


def test_지운_이슈면_다시_고를_수_있다(conn):
    _rec(RA, (2026, 12, 30, 9, 5, 0))
    _memo(thoughts=[RA])
    iid = _issue(conn)
    went.add([_row("issue", issue=iid)])
    tracker.delete(conn, iid)
    view = _view()
    assert view.of(MID, went.of_memo(MID)[0]) is None
    assert view.made() == [] and view.from_issue(iid) == [] and view.issues_of(RA) == []


def test_팀으로_올린_번호는_새_번호로_보인다(conn):
    _memo()
    old = _issue(conn, "옛 제목")
    went.add([_row("issue", issue=old)])
    new = _issue(conn, "새 제목")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2026-01-01T00:00:00')", (old, new))
    conn.commit()
    view = _view()
    assert view.of(MID, went.of_memo(MID)[0])["issue"] == {"id": new, "title": "새 제목", "state": "open"}
    assert [r["issue"] for r in view.from_issue(old)] == [new] == [r["issue"] for r in view.from_issue(new)]
    assert _saved()["rows"][0]["issue"] == old                              # 파일은 고치지 않는다


def test_옛_할일_이슈도_보인다(conn):
    _memo()
    one = _issue(conn, "차이를 적는다", source=f"memo:{MID}#0")
    both = _issue(conn, "묶음", source=f"memo:{MID}#1,7")                       # 7 은 재정리로 없어진 번호
    gone = _issue(conn, "지운 메모의 것", source=f"memo:{NEW}#0")
    view = _view()
    first, second = went.of_memo(MID)[2:4]
    assert view.of(MID, first)["issue"]["id"] == one and view.of(MID, first)["act"] == "issue"
    assert view.of(MID, second)["issue"]["id"] == both and view.of(MID, second)["at"] > 0
    assert view.of(MID, went.of_memo(MID)[0]) is None
    assert {i["id"] for i in view.issues_of_memo(MID)} == {one, both}
    assert [i["id"] for i in view.issues_of_memo(NEW)] == [gone]
    assert [r["key"] for r in view.from_issue(both)] == ["todo:다시 재기", ""]
    assert {i["id"] for i, _rows in view.made()} == {one, both, gone}


def test_이슈마다_묶고_닫힌_것은_아래에_새것부터(conn):
    _memo()
    a, b, c = _issue(conn, "가"), _issue(conn, "나"), _issue(conn, "다")
    went.add([_row("issue", 0, issue=a, at=10), _row("issue", 1, issue=b, at=30), _row("issue", 2, issue=c, at=20),
              _row("issue", 3, issue=a, at=25)])
    tracker.update(conn, b, state="done")
    made = _view().made()
    assert [(i["id"], i["state"], len(rows)) for i, rows in made] == [(a, "open", 2), (c, "open", 1), (b, "done", 1)]


def test_기다리던_것은_메모가_다_써지면_옮긴다(conn):
    _memo()
    _memo(NEW, notes="", status="처리중")
    rows = [_row("into", n, into=NEW) for n in range(3)]
    went.wait(NEW, rows)
    assert went.settle() == 0 and _saved()["rows"] == [] and _view().of(MID, went.of_memo(MID)[0]) is None
    went.add([_row("off", 2)])                                             # 그새 간 것
    _memo(NEW)
    assert went.settle() == 2
    assert [(r["key"], r["act"], r.get("into")) for r in _saved()["rows"]] == [
        ("todo:차이를 적는다", "off", None), ("제목이 잘린다", "into", NEW), ("알림이 겹친다", "into", NEW)]
    assert _saved()["wait"] == {} and went.settle() == 0
    went.undo([memounits.uid(MID, "제목이 잘린다")])
    assert went.settle() == 0 and [r["key"] for r in _saved()["rows"]] == ["todo:차이를 적는다", "알림이 겹친다"]


def test_지운_메모를_기다리던_것은_버리고_그만둘_수_있다():
    _memo()
    r = _row("into", into=NEW)
    went.wait(NEW, [r])
    went.wait("20261230-110000", [r])
    went.unwait("20261230-110000")
    assert list(_saved()["wait"]) == [NEW]
    assert went.settle() == 0 and _saved() == {"v": 1, "rows": [], "wait": {}}


def test_정리가_진_메모는_계속_기다린다():
    _memo()
    _memo(NEW, status="실패")
    went.wait(NEW, [_row("into", into=NEW)])
    assert went.settle() == 0 and list(_saved()["wait"]) == [NEW]


def test_지운_이슈의_줄이_남은_주제도_묶음이_적힌다(conn):
    _memo()
    iid = _issue(conn)
    went.add([_row("issue", issue=iid)])
    tracker.delete(conn, iid)
    _memo(NEW)
    went.wait(NEW, [_row("into", into=NEW)])
    assert went.settle() == 1
    assert [r["act"] for r in _saved()["rows"]] == ["issue", "into"] and "had" not in _saved()["rows"][1]
    assert _view().of(MID, went.of_memo(MID)[0])["into"] == NEW


@pytest.mark.parametrize("act", ["issue", "off"])
def test_기다리는_동안_어디로_간_주제는_버린다(act, conn):
    _memo()
    went.add([_row("issue", issue=_issue(conn))])                           # 전부터 있던 이슈 줄
    _memo(NEW, status="처리중")
    went.wait(NEW, [_row("into", into=NEW)])
    went.add([_row(act, **({"issue": _issue(conn, "새 것")} if act == "issue" else {}))])
    _memo(NEW)
    assert went.settle() == 0 and _saved()["wait"] == {}
    assert [r["act"] for r in _saved()["rows"]] == ["issue", act]


def test_기다리게_하면_앞의_일_아님과_묶음_줄을_뺀다():
    _memo()
    went.add([_row("off", 0), _row("into", 1, into=NEW), _row("off", 2)])
    r = _row("into", 0, into=NEW)
    del r["at"]
    went.wait(NEW, [r, _row("into", 1, into=NEW)])
    assert [x["key"] for x in _saved()["rows"]] == ["todo:차이를 적는다"]
    assert [(x["had"], x["at"] > 0) for x in _saved()["wait"][NEW]] == [(0, True), (0, True)]
    _memo(NEW)
    assert went.settle() == 2


def test_기록이_없으면_아무것도_안_만든다(conn):
    view = went.view(conn)
    assert view.made() == [] and not view.off(RA) and went.settle() == 0
    went.unwait(NEW)
    assert not os.path.exists(_file())


# ── 다시 정리해 생긴 메모를 지운다 ──────────────────────────────────────

LAST = "20261230-120000"


def _redone(old=MID, new=NEW):
    """`old` 의 첫 단위는 일 아님, 그 뒤 둘은 `new` 로 묶어 정리했다."""
    _memo(old)
    if old == MID:
        went.add([_row("off", 0)])
    _memo(new, status="처리중")
    went.wait(new, [_row("into", n, mid=old, into=new) for n in (1, 2)])
    _memo(new)
    went.settle()


def _acts(mid=MID):
    view = _view()
    return [(view.of(mid, u) or {}).get("act") for u in went.of_memo(mid)]


def _into_saved():
    return [(r["mid"], r["into"]) for r in _saved()["rows"] if r["act"] == "into"]


def test_새_메모를_지우면_묶었던_주제가_돌아온다():
    _redone()
    assert _acts() == ["off", "into", "into", None]
    assert memos.handle_delete(NEW)[0] == 302
    assert _acts() == ["off", None, None, None] and _into_saved() == []


def test_새_메모에서_일_아님만_한_것은_지우면_돌아온다():
    _redone()
    went.add([_row("off", 0, mid=NEW)])
    memos.handle_delete(NEW)
    assert _acts() == ["off", None, None, None] and _into_saved() == []


def test_새_메모가_이슈가_됐으면_지워도_그대로고_이슈가_지워지면_돌아온다(conn):
    _redone()
    iid = _issue(conn)
    went.add([_row("issue", 0, mid=NEW, issue=iid)])
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None] and _into_saved() == [(MID, NEW)] * 2
    tracker.delete(conn, iid)
    assert _acts() == ["off", None, None, None]


def test_이슈가_먼저_지워진_새_메모는_지우면_줄도_빠진다(conn):
    _redone()
    iid = _issue(conn)
    went.add([_row("issue", 0, mid=NEW, issue=iid)])
    tracker.delete(conn, iid)
    memos.handle_delete(NEW)
    assert _acts() == ["off", None, None, None] and _into_saved() == []


def test_또_묶어_정리한_새_메모는_지워도_그대로고_끝까지_지우면_돌아온다():
    _redone()
    _redone(NEW, LAST)
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None]
    memos.handle_delete(LAST)
    assert _acts() == ["off", None, None, None] and _into_saved() == []


def test_다음_정리가_도는_새_메모를_지워도_그대로다():
    _redone()
    _memo(LAST, status="처리중")
    went.wait(LAST, [_row("into", 0, mid=NEW, into=LAST)])
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None]


def test_새_메모를_지울_때_못_읽는_파일은_그대로_둔다():
    _redone()
    with open(_file(), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    assert memos.handle_delete(NEW)[0] == 302 and memos.load_meta(NEW) is None
    with open(_file(), encoding="utf-8") as f:
        assert f.read() == "{깨짐"


def test_묶은_것이_없는_메모를_지우면_기록이_그대로다():
    _memo()
    _memo(NEW)
    went.add([_row("off", 0)])
    before = _saved()
    memos.handle_delete(NEW)
    assert _saved() == before


def test_같은_글을_다시_정리한_메모가_또_있으면_하나를_지워도_안_돌아온다():
    """앞 메모를 두 번 재정리하면 둘째는 옮길 것이 없어 기록에 줄이 없다 — 그래도 그 생각은 거기 서 있다."""
    _redone()
    _memo(LAST, redo_of=MID)
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None]
    memos._write_meta(LAST, {**memos.load_meta(LAST), "status": "실패"})
    assert _acts() == ["off", None, None, None]
    memos._write_meta(LAST, {**memos.load_meta(LAST), "status": "완료"})
    memos.handle_delete(LAST)
    assert _acts() == ["off", None, None, None]


def test_일_아님만_남긴_메모를_또_재정리하고_지워도_안_돌아온다():
    _redone()
    went.add([_row("off", n, mid=NEW) for n in (0, 1, 2)])
    _memo(LAST, redo_of=NEW)
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None]
    memos.handle_delete(LAST)
    assert _acts() == ["off", None, None, None]


# ── 메모째 담은 이슈와 묶는 중 ──────────────────────────────────────────


def test_whole_issue_covers_every_topic_that_comes_later(conn):
    """글이 오기 전에 담은 이슈는 주제 제목을 모른다 — 나중에 온 주제가 모두 그 이슈다."""
    meta = _memo(notes="", status="처리중")
    iid = _issue(conn)
    r = went.whole_row(MID, meta, iid)
    assert (r["key"], r["title"], r["memo"], r["act"], r["issue"]) == (went.WHOLE, "", "폰 불편", "issue", iid)
    assert went.whole_row(MID, {**meta, "thoughts": [RA]}, iid)["rids"] == [RA]
    went.add([r])
    assert _view().whole(MID)["id"] == iid and _view().whole(NEW) is None
    _memo()
    view = _view()
    assert [view.of(MID, u)["issue"]["id"] for u in went.of_memo(MID)] == [iid] * 4
    went.undo([memounits.uid(MID, u.key) for u in went.of_memo(MID)])              # 되돌리기로는 안 풀린다
    assert _view().whole(MID)["id"] == iid
    tracker.delete(conn, iid)
    view = _view()
    assert [view.of(MID, u) for u in went.of_memo(MID)] == [None] * 4 and view.whole(MID) is None


def test_settle_moves_when_the_new_memo_was_filed_whole(conn):
    _memo()
    meta = _memo(NEW, notes="", status="처리중")
    went.wait(NEW, [_row("into", into=NEW)])
    went.add([went.whole_row(NEW, meta, _issue(conn))])
    assert went.settle() == 1 and _saved()["wait"] == {}
    assert _view().of(MID, went.of_memo(MID)[0])["into"] == NEW


def test_waiting_names_the_new_memo_and_clears_after_settle():
    _memo()
    _memo(NEW, status="처리중")
    first, second = went.of_memo(MID)[:2]
    assert _view().waiting(MID, first) == ""
    went.wait(NEW, [_row("into", into=NEW)])
    view = _view()
    assert (view.waiting(MID, first), view.waiting(MID, second), view.of(MID, first)) == (NEW, "", None)
    _memo(LAST, status="처리중")
    went.wait(LAST, [_row("into", into=LAST)])
    assert _view().waiting(MID, first) == LAST                                    # 뒤의 것
    _memo(LAST)
    went.settle()
    _memo(NEW)
    went.settle()
    assert _view().waiting(MID, first) == "" and _view().of(MID, first)["into"] == LAST


def test_deleting_a_bundle_frees_topics_of_both_memos():
    other = "20261230-093000-ef"
    _memo()
    _memo(other)
    _memo(NEW, status="처리중")
    went.wait(NEW, [_row("into", into=NEW), _row("into", mid=other, into=NEW)])
    _memo(NEW)
    assert went.settle() == 2 and _acts()[0] == _acts(other)[0] == "into"
    memos.handle_delete(NEW)
    assert _acts() == _acts(other) == [None] * 4 and _into_saved() == []


def test_bundle_redone_keeps_topics_away():
    """묶은 메모를 다시 정리한 것이 남아 있으면 그 생각은 거기 서 있다."""
    _redone()
    _memo(LAST, redo_of=NEW)
    memos.handle_delete(NEW)
    assert _acts() == ["off", "into", "into", None]
    memos.handle_delete(LAST)
    assert _acts() == ["off", None, None, None]


def test_bundle_is_not_a_redo():
    """묶음은 앞 메모의 일부만 읽는다 — 재정리로 치면 안 읽은 주제까지 「다른 데 서 있다」가 된다."""
    _redone()
    assert went._redone({MID}) == set()


# ── 녹음 하나만의 이슈 (이슈 #20897 판 2) ─────────────────────────────────


@pytest.mark.parametrize("meta, row, want", [
    ({}, {"rids": [RA]}, False),                                            # 정리한 주제 하나의 이슈다
    ({"one": True, "recs": [RA]}, {"rids": [RA]}, True),
    ({"one": True, "recs": [RA], "units": ["u-x"]}, {"rids": [RA]}, False),
    ({"one": True, "recs": [RA, RB]}, {"rids": [RA, RB]}, False),
    ({}, {"rids": [RA], "solo": True}, True),
    ({}, {"rids": [RA, RB], "solo": True}, False),
])
def test_solo_of_a_memo_row(conn, meta, row, want):
    _memo(thoughts=[RA], **meta)
    n = _issue(conn)
    went.add([{**_row("issue", issue=n), **row}])
    assert (_view().solo(RA) or {}).get("id") == (n if want else None) and _view().solo(GONE) is None


def test_solo_outlives_the_memo_only_when_it_is_written_down(conn):
    import shutil
    _memo(thoughts=[RA], one=True, recs=[RA])
    n = _issue(conn)
    went.add([_row("issue", issue=n)])
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, MID))
    assert _view().solo(RA) is None
    went.add([{"mid": MID, "key": "x", "rids": [RA], "sure": [RA], "solo": True, "act": "issue", "issue": n}])
    assert _view().solo(RA)["id"] == n


def test_solo_of_recording_rows(conn):
    n, m = _issue(conn), _issue(conn)
    went.add([{"rid": RA, "act": "issue", "issue": n}])
    assert _view().solo(RA)["id"] == n
    went.add([{"rid": r, "act": "issue", "issue": m} for r in (RB, GONE)])
    assert _view().solo(RB) is None                                         # 여럿을 묶은 이슈다
    tracker.delete(conn, n)
    assert _view().solo(RA) is None


def test_a_solo_of_another_shape_is_refused(conn):
    with pytest.raises(ValueError):
        went.add([{"rid": RA, "act": "issue", "issue": 1, "solo": 1}])
