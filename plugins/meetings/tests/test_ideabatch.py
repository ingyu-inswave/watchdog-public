"""아이디어에서 고른 묶음의 기록(`ideabatch`, 이슈 #20897 판 2). 자리는 `isolate` 의 임시 폴더고 진짜 세션은 띄우지 않는다. 여기서 정한 짝이
소리를 지우는 근거가 되므로 안 짝짓는 쪽의 시험이 더 많다."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

import ideabatch
import memos
import memounits
import sessend
import thoughtclean
import thoughts
import thoughts_work as tw
import tidy
import tracker
import went
from test_thoughts_work import issue
from test_tidy import marks, memo_dirs, setting, thought

A, B, C = "261226_143200", "261226_150000", "261226_160000"
TA, TB, TC = "12-26 14:32", "12-26 15:00", "12-26 16:00"


@pytest.fixture
def live(monkeypatch):
    """도는 세션의 이름들."""
    out = set()
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: out)
    return out


@pytest.fixture
def ran(monkeypatch, live):
    """띄운 메모의 mid 목록. 10분 전에 떠서 도는 것으로 적고, 멈추라고 하면 멈춘다."""
    out = []

    def launch(mid):
        out.append(mid)
        live.add(mid)
        memos._write_meta(mid, {**memos.load_meta(mid), "run": {"label": mid, "at": int(time.time()) - 600, "rc": 0}})
        return mid, 0, ""

    def stop(path, label):
        mid = path.split("/")[-2]
        if mid not in live:
            return None
        live.discard(mid)
        return True
    monkeypatch.setattr(memos, "launch", launch)
    monkeypatch.setattr(sessend, "stop", stop)
    return out


def start(picks, many="each", **kw):
    return ideabatch.start(picks, many, tidy.reader()["key"], **kw)


def write(mid, *topics, live=None, todos=()):
    """세션이 글을 다 썼다. `topics` 는 (제목, 시각 글)."""
    text = "# 묶음\n" + "".join(f"\n## {t}\n" + (f"녹음: {at}\n" if at else "") + f"{t}의 글\n" for t, at in topics)
    text += ("\n## 액션 아이템\n" + "".join(f"- [ ] {t}\n" for t in todos)) if todos else ""
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(text)
    memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료", "subject": "묶음"})
    if live is not None:
        live.discard(mid)


def view():
    went.settle()
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


def items(bid):
    return ideabatch.load(bid)["items"]


def col(bid, *keys):
    return [tuple(it[k] for k in keys) if len(keys) > 1 else it[keys[0]] for it in items(bid)]


def pile():
    return thoughtclean.pile(tw.book(), tw.States())


def made(rows):
    n = issue()
    went.add([{**r, "act": "issue", "issue": n} for r in rows])
    return n


def one_text(rid, ran, live, title="따로 쓴 글"):
    """그 녹음 하나의 이슈 글이 다 써져 있다 — (mid, uid)."""
    mid = tidy.start([rid], tidy.reader()["key"], f"one-{rid}", one=True)
    write(mid, (title, ""), live=live)
    ran.remove(mid)
    return mid, memounits.uid(mid, title)


# ── 짝짓기 ──────────────────────────────────────────────────────────────────


def units(*topics, todos=0):
    at = [tuple(tuple(int(n) for n in (t[:2], t[3:5], t[6:8], t[9:11])) for t in times) for _k, *times in topics]
    return [memounits.Unit(k, "topic", k, "글", a, -1) for (k, *_t), a in zip(topics, at)] + [
        memounits.Unit(f"todo:{n}", "todo", "", "", (), n) for n in range(todos)]


@pytest.mark.parametrize("topics, want", [
    ((("가", TA), ("나", TB), ("다", TC)), {"a": "가", "b": "나", "c": "다"}),           # 수가 같다
    ((("가",), ("나",), ("다",)), {"a": "가", "b": "나", "c": "다"}),                     # 시각이 없으면 차례
    ((("가", TB), ("나", TA), ("다", TC)), {"b": "가", "a": "나", "c": "다"}),           # 수는 같은데 시각이 뒤바뀌었다
    ((("가", TA), ("다", TC)), {"a": "가", "c": "다"}),                                     # 하나 모자란다
    ((("가", TA), ("나", TB), ("다", TC), ("라", TC)), {"a": "가", "b": "나"}),          # 하나 많다 — c 가 둘로 갈렸다
    ((("가", TA), ("나와 다", TB, TC)), {"a": "가"}),                                        # 둘을 합쳤다
    ((("가", TA), ("나와 다", TB, TC), ("라", TC)), {"a": "가"}),                           # 합치고 나눠 수만 같다
    ((("가", TA), ("나", TB), ("다", TC), ("라",)), {}),                                     # 누구 것인지 모르는 절이 남았다
    ((("가", TA), ("나", TB), ("다", "12-27 09:00")), {}),                                   # 없는 시각을 적었다
    ((), {}),
])
def test_pairs(topics, want):
    ids = {"a": thought("가", A), "b": thought("나", B), "c": thought("다", C)}
    assert ideabatch.pair(list(ids.values()), units(*topics, todos=2)) == {ids[k]: v for k, v in want.items()}


def test_two_recordings_of_one_minute():
    a, b, c = thought("가", A), thought("나", A[:-2] + "40"), thought("다", C)
    assert ideabatch.pair([a, b, c], units(("가", TA), ("나", TA), ("다", TC))) == {a: "가", b: "나", c: "다"}
    assert ideabatch.pair([a, b, c], units(("가", TA), ("다", TC))) == {c: "다"}


def test_a_deleted_recording_still_holds_its_minute(tmp_path):
    """쓰는 사이 지운 녹음과 같은 분의 것을 남은 녹음의 글로 읽으면, 남의 글로 만든 이슈를 근거로 소리를 지운다."""
    a, b, c = thought("가", A), thought("나", A[:-2] + "40"), thought("다", C)
    ats = {r: thoughts.load_meta(r)["at"] for r in (a, b, c)}
    thoughts.delete(b, str(tmp_path))
    assert ideabatch.pair([a, b, c], units(("가", TA), ("다", TC)), ats) == {c: "다"}


# ── 묶음 만들기 ─────────────────────────────────────────────────────────────


def test_each_starts_one_session_and_the_same_press_gives_the_same_batch(ran):
    rids = [thought("셋째", C), thought("첫째", A), thought("둘째", B)]
    bid = start(rids, repo="kit")
    assert start(rids) == start(rids[::-1]) == bid and len(ran) == 1
    b = ideabatch.load(bid)
    assert ideabatch.ID_RE.fullmatch(bid) and (b["many"], b["picks"], b["n"], b["gone"], b["mid"], b["tries"]) == ("each", rids, 3, 0, ran[0], 1)
    assert col(bid, "no", "rids", "state", "raw", "body", "repo") == [
        (1, [rids[0]], "write", True, "셋째", "kit"), (2, [rids[1]], "write", True, "첫째", "kit"), (3, [rids[2]], "write", True, "둘째", "kit")]
    meta = memos.load_meta(ran[0])
    assert meta["each"] == [rids[1], rids[2], rids[0]] and meta["batch"] == bid and "one" not in meta and meta["title"] == "이슈 글 3건"
    assert memos.read_text(ran[0], "raw.txt") == ("## 1. 2026-12-26 14:32 (21초)\n\n첫째\n\n## 2. 2026-12-26 15:00 (21초)\n\n둘째\n\n"
                                                  "## 3. 2026-12-26 16:00 (21초)\n\n셋째\n")
    assert start(rids, "one") != bid


def test_two_presses_at_once_make_one(ran):
    rids, got = [thought("가", A), thought("나", B)], []
    both = [threading.Thread(target=lambda: got.append(start(rids))) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(20)
    assert len(got) == 2 and got[0] == got[1] and len(ran) == 1


def topic(ran, live, title="정리한 주제", at="261224_080000"):
    """주제로 나눈 정리에서 나온 주제 — (녹음, uid)."""
    rid = thought(title, at)
    mid = tidy.start([rid], tidy.reader()["key"], f"many-{title}")
    write(mid, (title, ""), ("남는 것", ""), live=live)
    ran.remove(mid)
    return rid, memounits.uid(mid, title)


def test_topics_are_ready_and_only_recordings_are_written(ran, live):
    _rid, u = topic(ran, live)
    a, b = thought("가", A), thought("나", B)
    bid = start([a, u, b])
    assert memos.load_meta(ran[0])["each"] == [a, b] and len(ran) == 1
    assert col(bid, "rids", "tops", "uids", "state", "title") == [
        ([a], [], [], "write", "가"), ([], [u], [u], "ready", "정리한 주제"), ([b], [], [], "write", "나")]
    only = start([u])
    assert len(ran) == 1 and ideabatch.load(only)["tries"] == 0 and items(only)[0]["body"] == "정리한 주제의 글"


def test_what_is_already_an_issue_or_has_no_text_is_left_out(ran):
    a, b, c, empty = thought("가", A), thought("나", B), thought("다", C), thought(" \n", "261226_170000")
    made([{"rid": a}])
    bid = start([a, b, c])
    assert (ideabatch.load(bid)["n"], ideabatch.load(bid)["gone"]) == (2, 1) and col(bid, "no") == [1, 2]
    assert ideabatch.load(start([b, c, empty, "f" * 32]))["gone"] == 2
    with pytest.raises(tidy.NoTidy) as e:
        start([a, empty])
    assert e.value.word == "none"


def test_one_recording_gets_the_single_prompt(ran):
    bid = start([thought("가", A)])
    meta = memos.load_meta(ran[0])
    assert meta["one"] is True and "each" not in meta and meta["batch"] == bid


@pytest.mark.parametrize("who", ["acct:other", None])
def test_nothing_is_left_when_the_session_does_not_start(monkeypatch, who):
    monkeypatch.setattr(memos, "launch", lambda mid: ("", 1, "안 뜬다"))
    rid = thought("가", A)
    with pytest.raises(tidy.NoTidy) as e:
        ideabatch.start([rid], "each", who or tidy.reader()["key"])
    assert e.value.word == ("who" if who else "launch")
    assert [n for n in os.listdir(ideabatch._dir()) if n != "start.lock"] == [] == memo_dirs() == marks(rid)


def test_51_is_too_many():
    with pytest.raises(tidy.NoTidy) as e:
        start([f"{n:032x}" for n in range(51)])
    assert e.value.word == "many"


def test_raw_setting_starts_no_session(ran):
    setting("thoughts.issue_text", "raw")
    a, b = thought("첫 말이다. 둘째 말", A), thought("나", B)
    bid = start([a, b])
    assert ran == [] and col(bid, "state", "raw", "title") == [("ready", True, "첫 말이다."), ("ready", True, "나")]
    assert col(start([a, b], "one"), "rids", "raw", "state") == [([a, b], True, "ready")]


def test_a_text_already_written_for_one_recording_is_used(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    _mid, u = one_text(a, ran, live)
    bid = start([a, b, c])
    assert memos.load_meta(ran[0])["each"] == [b, c]
    assert col(bid, "state", "raw", "uids")[0] == ("ready", False, [u])
    went.add([went.row(*went.find(u), "off")])              # 이미 보낸 글은 다시 쓰지 않는다
    assert col(start([a, b]), "state") == ["write", "write"]


def test_a_paired_section_of_an_earlier_batch_is_used_with_its_edits(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    old = start([a, b])
    write(ran[0], ("첫", TA), ("둘", TB), live=live)
    ideabatch.refresh(old)
    assert ideabatch.edit(old, 1, body="고친 글")
    bid = start([a, c])
    assert col(bid, "title", "body", "state")[0] == ("첫", "고친 글", "ready") and memos.load_meta(ran[1])["recs"] == [c]


def test_a_recording_and_its_own_text_picked_together_are_one(ran, live):
    a = thought("가", A)
    _mid, u = one_text(a, ran, live)
    for picks in ([a, u], [u, a]):
        bid = start(picks)
        assert col(bid, "rids", "uids") == [([a], [u])] and ran == []
        ideabatch._drop(bid)


def test_bundle_of_ready_texts_needs_no_session(ran, live):
    _rid, t = topic(ran, live)
    a = thought("가", A)
    _mid, u = one_text(a, ran, live)
    bid = start([a, t], "one")
    it, = items(bid)
    assert ran == [] and it["state"] == "ready" and not it["raw"] and it["key"] == "" and it["rids"] == [a] and it["tops"] == [t]
    assert set(it["uids"]) == {u, t} and "## 따로 쓴 글" in it["body"] and "## 정리한 주제" in it["body"]


def test_bundle_writes_one_text(ran, live):
    _rid, t = topic(ran, live)
    a = thought("가", A)
    bid = start([a, t], "one")
    meta = memos.load_meta(ran[0])
    assert (meta["one"], meta["recs"], meta["units"]) == (True, [a], [t])
    write(ran[0], ("하나로", TA), live=live)
    it, = ideabatch.refresh(bid)["items"]
    assert (it["title"], it["mid"], it["key"], it["tops"], it["state"], it["raw"]) == ("하나로", ran[0], "하나로", [t], "ready", False)


# ── 글이 온다 ───────────────────────────────────────────────────────────────


def test_written_texts_land_on_their_items(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([b, a])
    assert col(bid, "state") == ["write", "write"] == [it["state"] for it in ideabatch.refresh(bid)["items"]]
    write(ran[0], ("첫", TA), ("둘", TB), live=live)
    ideabatch.refresh(bid)
    assert col(bid, "title", "body", "key", "raw", "state") == [("둘", "둘의 글", "둘", False, "ready"), ("첫", "첫의 글", "첫", False, "ready")]
    assert ideabatch.load(bid)["mid"] == ""
    before = os.stat(ideabatch._path(bid)).st_ino
    assert ideabatch.edit(bid, 1, title="고친 제목")
    edited = os.stat(ideabatch._path(bid)).st_ino
    ideabatch.refresh(bid)                                  # 짝은 한 번만 정한다. 바뀐 것이 없으면 안 쓴다
    assert before != edited == os.stat(ideabatch._path(bid)).st_ino and items(bid)[0]["title"] == "고친 제목"


def test_what_cannot_be_paired_stays_as_spoken(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    bid = start([a, b, c])
    write(ran[0], ("첫", TA), ("둘과 셋", f"{TB}, {TC}"), live=live)
    ideabatch.refresh(bid)
    assert col(bid, "title", "raw", "state") == [("첫", False, "ready"), ("나", True, "ready"), ("다", True, "ready")]
    _m, _meta, spare = went.find(memounits.uid(ran[0], "둘과 셋"))
    assert view().of(ran[0], spare)["act"] == "off" and "2건" in ideabatch.load(bid)["said"]


def test_a_section_put_aside_by_the_pairing_does_not_settle_older_topics(ran, live):
    """녹음의 옛 메모에 갈 곳 없는 주제가 남은 채 지웠다. 그 뒤 녹음마다 쓴 글을 기계가 치운 것을 「다시 정리해 다 보냈다」로 읽으면 안 된다."""
    a, b = thought("가", A), thought("나", B)
    old = tidy.start([a], tidy.reader()["key"], "old")
    write(old, ("보낸 것", ""), ("남은 것", ""), live=live)
    unit = went.of_memo(old)[0]
    went.add([went.row(old, memos.load_meta(old), unit, "issue", issue=issue())])
    memos.handle_delete(old)
    past = time.time() - 3600
    went_file = os.path.join(thoughts.QUICK_DIR, "went.json")
    data = json.load(open(went_file, encoding="utf-8"))
    data["gone"][old]["at"] = int(past)
    json.dump(data, open(went_file, "w", encoding="utf-8"))
    assert pile().left == 1
    bid = start([a, b])
    write(ran[-1], ("쪼갠 하나", TA), ("쪼갠 둘", TA), ("나", TB), live=live)
    ideabatch.refresh(bid)
    assert col(bid, "raw") == [True, False]
    got = pile()
    assert got.ids == [] and got.left == 1


@pytest.mark.parametrize("how", ["fail", "delete"])
def test_a_lost_session_leaves_the_spoken_text(ran, live, how):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    if how == "fail":
        with open(os.path.join(memos.MEMOS_DIR, ran[0], "notes.md"), "w", encoding="utf-8") as f:
            f.write(f"# 쓰다\n\n## 첫\n녹음: {TA}\n쓰다 만")
        live.clear()
    else:
        memos.handle_delete(ran[0])
    b_ = ideabatch.refresh(bid)
    assert [(it["state"], it["raw"], it["title"]) for it in b_["items"]] == [("ready", True, "가"), ("ready", True, "나")]
    assert b_["said"] == (ideabatch.FAILED if how == "fail" else ideabatch.DELETED) and memo_dirs() == [] == marks(a)
    made([{"rid": a}])
    assert pile().ids == [a]


def test_an_empty_answer_is_not_a_text(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    write(ran[0], todos=["할 일"], live=live)
    assert ideabatch.refresh(bid)["said"] == ideabatch.EMPTY and col(bid, "raw") == [True, True] and memo_dirs() == []


def test_an_issue_made_elsewhere_fills_the_number(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    n = made([{"rid": a}])
    ideabatch.refresh(bid)
    assert col(bid, "issue", "state") == [(n, "ready"), (0, "write")]
    write(ran[0], ("첫", TA), ("둘", TB), live=live)
    ideabatch.refresh(bid)
    first, second = went.of_memo(ran[0])
    assert view().of(ran[0], first)["act"] == "off" and view().of(ran[0], second) is None       # 이미 이슈인 녹음의 글은 할 거리가 아니다
    m = made([went.row(ran[0], memos.load_meta(ran[0]), second, "issue", issue=0)])
    ideabatch.refresh(bid)
    assert col(bid, "issue") == [n, m] and pile().ids == [b, a]


def test_the_console_died_while_launching(ran, live, monkeypatch):
    a, b = thought("가", A), thought("나", B)
    real = ideabatch._landed
    monkeypatch.setattr(ideabatch, "_landed", lambda *a: None)
    bid = start([a, b])
    monkeypatch.setattr(ideabatch, "_landed", real)
    assert ideabatch.load(bid)["mid"] == "" and start([a, b]) == bid and len(ran) == 1
    assert ideabatch.refresh(bid)["mid"] == ran[0]
    lost = start([a, thought("다", C)])
    with ideabatch.changing(lost) as x:
        x["mid"], x["tries"] = "", 9
    with ideabatch._launching():
        assert ideabatch.refresh(lost)["items"][0]["state"] == "write"          # 아직 띄우는 중일 수 있다
    assert ideabatch.refresh(lost)["said"] == ideabatch.NOT_UP


def test_refresh_does_not_wait_for_another_launch(ran, live, monkeypatch):
    bid = start([thought("가", A), thought("나", B)])
    gate, inside = threading.Event(), threading.Event()
    good = memos.launch
    monkeypatch.setattr(memos, "launch", lambda mid: inside.set() or gate.wait(20) and good(mid))
    other = threading.Thread(target=start, args=([thought("다", C)],))
    other.start()
    assert inside.wait(10)
    at = time.monotonic()
    write(ran[0], ("첫", TA), ("둘", TB), live=live)
    got = ideabatch.refresh(bid)
    took = time.monotonic() - at
    gate.set()
    other.join(20)
    assert got["items"][0]["title"] == "첫" and took < 5


# ── 받아쓴 그대로 ───────────────────────────────────────────────────────────


def test_raw_stops_the_session_and_leaves_no_memo(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    ideabatch.raw(bid)
    assert col(bid, "state", "raw") == [("ready", True)] * 2 and live == set() and memo_dirs() == [] and marks(a) == marks(b) == []
    made([{"rid": a}])
    got = pile()
    assert got.ids == [a] and (got.busy, got.left, got.unsure) == (0, 0, 0)
    assert start([a, b]) == bid


def test_raw_uses_what_was_just_finished(ran, live, monkeypatch):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    stop = sessend.stop
    monkeypatch.setattr(sessend, "stop", lambda p, n: write(ran[0], ("첫", TA), ("둘", TB)) or stop(p, n))
    ideabatch.raw(bid)
    assert col(bid, "title", "raw") == [("첫", False), ("둘", False)] and memo_dirs() == ran


def test_a_session_that_will_not_stop_is_dropped_when_it_ends(ran, live, monkeypatch):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    monkeypatch.setattr(sessend, "stop", lambda p, n: False)
    ideabatch.raw(bid)
    assert col(bid, "state", "raw") == [("ready", True)] * 2 and ideabatch.load(bid)["late"] == ran and memo_dirs() == ran
    made([{"rid": a}, {"rid": b}])
    assert pile().busy == 2                                  # 도는 동안은 소리를 안 지운다
    write(ran[0], ("첫", TA), ("둘", TB), live=live)
    assert ideabatch.expire(time.time()) == 0
    assert memo_dirs() == [] and ideabatch.load(bid)["late"] == [] and col(bid, "raw") == [True, True]
    got = pile()
    assert got.ids == [b, a] and got.kept == 0


def test_raw_while_it_is_still_launching(ran, live, monkeypatch):
    a, b = thought("가", A), thought("나", B)
    good, bids = memos.launch, []

    def launch(mid):
        bids.append(memos.load_meta(mid)["batch"])
        monkeypatch.setattr(sessend, "stop", lambda p, n: None)
        ideabatch.raw(bids[0])
        monkeypatch.setattr(sessend, "stop", stop)
        return good(mid) if os.path.isdir(os.path.join(memos.MEMOS_DIR, mid)) else (mid, 0, "")
    stop = sessend.stop
    monkeypatch.setattr(memos, "launch", launch)
    bid = start([a, b])
    assert bids == [bid] and col(bid, "state") == ["ready", "ready"]
    ideabatch.expire(time.time())
    live.clear()
    ideabatch.expire(time.time())
    assert memo_dirs() == [] and ideabatch.load(bid)["late"] == []


# ── 글 다시 쓰기 ────────────────────────────────────────────────────────────


def _written(ran, live, *rids):
    bid = start(list(rids))
    write(ran[-1], *((f"글 {n}", t) for n, t in zip(range(1, 4), (TA, TB, TC)[:len(rids)])), live=live)
    ideabatch.refresh(bid)
    return bid


def rewrite(bid):
    ideabatch.rewrite(bid, tidy.reader()["key"])


def test_rewrite_only_what_is_not_made_or_out(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    bid = _written(ran, live, a, b, c)
    first = went.of_memo(ran[0])[0]
    n = made([went.row(ran[0], memos.load_meta(ran[0]), first, "issue", issue=0)])
    ideabatch.refresh(bid)
    ideabatch.edit(bid, 2, title="고친 제목")
    rewrite(bid)
    assert memos.load_meta(ran[1])["each"] == [b, c] and col(bid, "state") == ["ready", "write", "write"]
    assert items(bid)[1]["title"] == "고친 제목" and not ideabatch.edit(bid, 2, title="또") and ideabatch.edit(bid, 2, repo="kit")
    with pytest.raises(tidy.NoTidy) as e:
        rewrite(bid)
    assert e.value.word == "busy"
    write(ran[1], ("새 둘", TB), ("새 셋", TC), live=live)
    ideabatch.refresh(bid)
    assert col(bid, "title", "issue", "repo", "edited") == [("글 1", n, "", False), ("새 둘", 0, "kit", False), ("새 셋", 0, "", False)]
    v = view()
    assert [(v.of(ran[0], u) or {}).get("act") for u in went.of_memo(ran[0])] == ["issue", "into", "into"]       # 앞 글은 할 거리가 아니다


@pytest.mark.parametrize("how", ["raw", "fail", "launch"])
def test_a_rewrite_that_does_not_come_keeps_the_text(ran, live, monkeypatch, how):
    a, b = thought("가", A), thought("나", B)
    bid = _written(ran, live, a, b)
    ideabatch.edit(bid, 1, body="고친 글")
    if how == "launch":
        monkeypatch.setattr(memos, "launch", lambda mid: ("", 1, "안 뜬다"))
        with pytest.raises(tidy.NoTidy):
            rewrite(bid)
    else:
        rewrite(bid)
        live.discard(ran[1]) if how == "fail" else None
        ideabatch.raw(bid) if how == "raw" else ideabatch.refresh(bid)
    assert col(bid, "title", "body", "state", "raw") == [("글 1", "고친 글", "ready", False), ("글 2", "글 2의 글", "ready", False)]
    assert memo_dirs() == ran[:1] and all(view().of(ran[0], u) is None for u in went.of_memo(ran[0]))


def test_an_unpaired_rewrite_keeps_the_old_text_open(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = _written(ran, live, a, b)
    rewrite(bid)
    write(ran[1], ("새 하나", TA), live=live)
    ideabatch.refresh(bid)
    assert col(bid, "title", "raw", "mid") == [("새 하나", False, ran[1]), ("글 2", False, ran[0])]
    v, (one, two) = view(), went.of_memo(ran[0])
    assert v.of(ran[0], one)["act"] == "into" and v.of(ran[0], two) is None


def test_rewrite_of_a_bundle_gives_the_topic_again(ran, live):
    _rid, t = topic(ran, live)
    a = thought("가", A)
    bid = start([a, t], "one")
    write(ran[0], ("하나로", TA), live=live)
    ideabatch.refresh(bid)
    rewrite(bid)
    meta = memos.load_meta(ran[1])
    assert meta["units"] == [t] and meta["recs"] == [a] and "정리한 주제의 글" in memos.read_text(ran[1], "raw.txt")
    write(ran[1], ("다시 하나로", TA), live=live)
    ideabatch.refresh(bid)
    v, src = view(), went.find(t)
    assert items(bid)[0]["title"] == "다시 하나로" and items(bid)[0]["mid"] == ran[1]
    assert v.of(src[0], src[2])["into"] == ran[0] and v.of(ran[0], went.of_memo(ran[0])[0])["into"] == ran[1]


# ── 고치기와 훑기 ───────────────────────────────────────────────────────────


def test_edit(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    bid = _written(ran, live, a, b, c)
    assert ideabatch.edit(bid, 1, repo="one") and ideabatch.edit(bid, 2, repo="two", fill=True)
    assert col(bid, "repo") == ["one", "two", "two"]
    assert not ideabatch.edit(bid, 1, title=" \n") and not ideabatch.edit(bid, 9, title="x") and not ideabatch.edit("없다", 1, title="x")
    assert ideabatch.edit(bid, 1, title=" 새\n제목 ", body="") and col(bid, "title", "body", "edited")[0] == ("새 제목", "", True)
    assert ideabatch.edit(bid, 2, title="글 2") and not items(bid)[1]["edited"]
    assert ideabatch.edit(bid, 3, out=True) and items(bid)[2]["out"]
    with ideabatch._flock(ideabatch._path(bid, ".run")):
        assert ideabatch.running(bid) and not ideabatch.edit(bid, 1, title="만드는 중")
    assert not ideabatch.running(bid)
    with ideabatch.changing(bid) as x:
        x["items"][0]["issue"] = 7
    assert not ideabatch.edit(bid, 1, repo="x")


def test_of_and_open_rids(ran, live):
    a, b, c = thought("가", A), thought("나", B), thought("다", C)
    bid = start([a, b, c])
    assert ideabatch.of([a, "x"]) == {a: {"bid": bid, "n": 3, "state": "write"}}
    write(ran[0], ("첫", TA), ("둘", TB), ("셋", TC), live=live)
    ideabatch.refresh(bid)
    ideabatch.edit(bid, 1, out=True)
    with ideabatch.changing(bid) as x:
        x["items"][1]["issue"] = 7
    u = memounits.uid(ran[0], "셋")
    assert ideabatch.of([a, b, c, u]) == dict.fromkeys((c, u), {"bid": bid, "n": 1, "state": "ready"})
    assert ideabatch.open_rids() == {c} and ideabatch.open_rids(but=bid) == set()
    with open(ideabatch._path("20270101-000000-abcdef"), "w") as f:
        f.write("{")
    assert ideabatch.of([c]) and ideabatch.load("20270101-000000-abcdef") is None
    with pytest.raises(ideabatch.Broken):
        ideabatch.open_rids()


def test_expire(ran, live):
    bid = _written(ran, live, thought("가", A), thought("나", B))
    late = time.time() + 15 * 86400
    assert ideabatch.expire(late) == 0                      # 안 끝난 묶음은 안 지운다
    for no in (1, 2):
        ideabatch.edit(bid, no, out=True)
    assert ideabatch.expire(time.time() + 13 * 86400) == 0 and ideabatch.expire(late) == 1
    assert os.listdir(ideabatch._dir()) == ["start.lock"] and ideabatch.refresh(bid) is None and ideabatch.raw(bid) is None


def test_a_text_lands_even_when_nobody_looks(ran, live):
    bid = start([thought("가", A), thought("나", B)])
    live.clear()
    ideabatch.expire(time.time())
    assert ideabatch.load(bid)["mid"] == ran[0]             # 진 것은 알린 뒤에 거둔다
    write(ran[0], ("첫", TA), ("둘", TB))
    ideabatch.expire(time.time())
    assert col(bid, "title") == ["첫", "둘"]


def test_source():
    assert ideabatch.source("20270101-000000-abcdef", 3) == "idea:20270101-000000-abcdef#3"


# ── 진짜 프로세스 ───────────────────────────────────────────────────────────


def _session(mid, stubborn=False):
    code = "import signal,sys,time\n" + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if stubborn else "") + "print(1, flush=True)\ntime.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code, "--name", "s", "-p", f"Read {memos.MEMOS_DIR}/{mid}/raw.txt — x"], stdout=subprocess.PIPE)
    p.stdout.readline()
    return p


@pytest.mark.parametrize("stubborn", [False, True])
def test_void_ends_the_process_of_that_memo_only(monkeypatch, stubborn):
    monkeypatch.setattr(sessend, "TERM_S", 1)
    monkeypatch.setattr(memos, "launch", lambda mid: ("s", 0, ""))
    who = tidy.reader()["key"]
    a, b = (tidy.start([thought(t, at)], who, t, one=True) for t, at in (("가", A), ("나", B)))
    for mid in (a, b):                                      # 같은 초에 떠 이름이 같다
        memos._write_meta(mid, {**memos.load_meta(mid), "run": {"label": "s", "at": int(time.time()), "rc": 0}})
    mine, other = _session(a, stubborn), _session(b)
    try:
        assert tidy.void(a) == "gone" and mine.wait(5) is not None and other.poll() is None
        assert memo_dirs() == [b]
    finally:
        for p in (mine, other):
            p.kill()
            p.wait()
            p.stdout.close()


def test_void_leaves_what_it_cannot_judge(live):
    rid = thought("가", A)
    mid = memos.create_memo("글", "이슈 글", "quick", extra={"thoughts": [rid], "recs": [rid], "one": True, "told": 0})
    for run in (None, {"label": "", "at": int(time.time()), "rc": None}, {"label": "s", "at": int(time.time()), "rc": 0}):
        memos._write_meta(mid, {**memos.load_meta(mid), **({"run": run} if run else {})})
        assert tidy.void(mid) == "busy" and memo_dirs() == [mid]        # 막 떴으면 아직 안 보일 수 있다
    write(mid, ("글", ""))
    assert tidy.void(mid) == "done" and tidy.void(mid, late=True) == "gone" and tidy.void(mid) == "gone"


def test_void_removes_a_folder_whose_meta_was_cut_short(live):
    rid = thought("가", A)
    mid = memos.create_memo("글", "이슈 글", "quick", extra={"thoughts": [rid]})
    thoughts.add_memo(rid, mid, "a1")
    path = os.path.join(memos.MEMOS_DIR, mid, "meta.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"sta')
    os.utime(path, (1, 1))
    assert tidy.void(mid) == "gone" and memo_dirs() == [] == marks(rid)


class _Driver:
    NAME = "api"

    def __init__(self, *names):
        self.names = names

    def live(self, ended=False):
        return [{"bg": f"id{n}", "name": n} for n in self.names]


def test_a_session_of_another_driver_is_alive_and_can_be_stopped(monkeypatch):
    stopped = []
    monkeypatch.setattr(sessend.driver, "others", lambda: (_Driver("mine", "other"),))
    monkeypatch.setattr(sessend.dispatch, "stop_session", lambda bg: stopped.append(bg) or (True, ""))
    assert {"mine", "other"} <= tidy.meetings._live_run_labels()
    assert sessend.stop("/nowhere/raw.txt", "mine") is True and stopped == ["idmine"]
    assert sessend.stop("/nowhere/raw.txt", "") is None and sessend.stop("/nowhere/raw.txt", "gone") is None
    monkeypatch.setattr(sessend.dispatch, "stop_session", lambda bg: (False, "안 닿는다"))
    assert sessend.stop("/nowhere/raw.txt", "mine") is False


# ── 묶음의 글 (이슈 #20897 판 2) ──────────────────────────────────────────


def _press(ids, **kw):
    return tidy.start(ids, tidy.reader()["key"], "o", **kw)


def test_a_failed_text_of_a_batch_points_at_the_batch(ran, live, monkeypatch):
    told = []
    monkeypatch.setattr(tidy.notify, "emit_detail", lambda kind, title, **kw: told.append((kind, title, kw)) or (True, ""))
    mid = _press([thought("생각"), thought("또", "261226_150000")], each=True, batch="20270101-000000-abcdef")
    assert tidy.memo_state(mid)["each"] is True and tidy.memo_state(mid)["batch"] == "20270101-000000-abcdef"
    live.clear()
    memos._write_meta(mid, {**memos.load_meta(mid), "run": {"label": mid, "at": 1, "rc": 0}})
    assert tidy.sweep(0) == 1 and tidy.sweep(0) == 0
    (_kind, title, kw), = told
    assert title == "이슈 글을 못 썼다" and kw["url"].endswith("/thoughts/make/20270101-000000-abcdef")


def test_each_takes_recordings_only(ran, live):
    _src, u = topic(ran, live)
    with pytest.raises(ValueError):
        _press([thought("생각"), u], each=True)
    assert len(ran) == 0
