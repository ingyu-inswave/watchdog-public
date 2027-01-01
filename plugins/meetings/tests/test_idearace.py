"""묶음이 다른 창, 다른 묶음, 다시 정리, 죽음과 겹칠 때(이슈 #20897 판 2) — 이슈가 둘이 되지 않고, 이슈에 안 담긴 소리가 지워지지 않고, 그러면서도 지울 것은
지워지나. 걸음 하나씩은 `test_ideamake` 가 본다. 겹침은 진짜 스레드로 세우고 잠금은 모두 진짜다."""
import fcntl
import json
import os
import re
import threading
import time

import pytest

import dispatch
import ideabatch
import ideamake
import ideaseed
import issues
import make_page as mp
import memos
import memounits
import newissue
import plugin_registry
import preflight
import sessguard
import thoughtclean
import thoughts
import thoughts_page
import tidy
import tracker
import went
import work
from test_ideabatch import A, B, C, TA, TB, TC, items, live, one_text, pile, ran, start, write  # noqa: F401 — live·ran 은 픽스처다
from test_ideamake import Dead, T, count, here, made, once, rounds, sql, three, timers  # noqa: F401 — timers 는 픽스처다
from test_tidy import setting, thought

D = "261226_170000"


@pytest.fixture(autouse=True)
def door(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "issue_seed", ideaseed.Door)


def window(ref, text):
    """새 이슈 창의 「만들기」."""
    tracker.set_src("web", "새 이슈 창")
    return newissue.handle_post({"fmt": ["json"], "text": [text], "seed": [ref], "launch": ["0"]}, [])[:2]


def shown(bid, now=T):
    """결과를 보고 셈이 끝났다."""
    ideamake.seen(bid, now)
    return ideamake.due(now + 10)


def old(bid):
    """글의 요약값을 적기 전의 묶음 기록으로 되돌린다."""
    with ideabatch.changing(bid) as b:
        for it in b["items"]:
            it.pop("read", None)


def aside(fn, *a):
    """딴 스레드에서 돌린다 — (스레드, 답이나 예외가 담기는 목록)."""
    out = []

    def run():
        try:
            out.append(fn(*a))
        except BaseException as e:  # noqa: BLE001 — 부른 쪽이 본다
            out.append(e)
    t = threading.Thread(target=run)
    t.start()
    return t, out


# ── 이슈가 담은 것만 센다 ───────────────────────────────────────────────────


def two_topics(ran, live):
    """녹음 둘을 정리한 메모 — (녹음들, 메모)."""
    rids = [thought("지붕 고치기", A), thought("우물 파기", B)]
    mid = tidy.start(rids, tidy.reader()["key"], "x")
    write(mid, ("집 손보기", TA), ("우물", TB), live=live)
    return rids, mid


def again(mid, *topics, live):
    """그 자리에서 다시 정리했다."""
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}"
    write(mid, *topics, live=live)


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_topic_written_again_after_the_pick_keeps_its_recordings(ran, live, when):
    """같은 제목의 절이 그새 다른 녹음의 말까지 담았다. 이슈에는 고를 때의 글만 있다."""
    (r1, r2), mid = two_topics(ran, live)
    bid = start([memounits.uid(mid, "집 손보기")])
    both = ("집 손보기", f"{TA}, {TB}")
    if when == "before":
        again(mid, both, live=live)
        made(bid)
    else:                               # 이슈가 된 바로 그때 다시 정리가 시작됐다 — 그 자리에서 고쳐 쓴다
        made(bid)
        write(mid, both)
    assert count() == 1 and rounds(bid)[0]["rids"] == ([] if when == "before" else [r1])
    shown(bid)
    assert here(r1, r2) == [True, True] and pile().ids == []
    assert thoughtclean.wipe([r1, r2])[0] == [] and here(r1, r2) == [True, True]        # 「이슈가 된 것」의 지우기도 같다


def test_a_topic_that_stayed_the_same_still_goes(ran, live):
    """다시 정리했어도 글이 같으면 그 글이 이슈에 있다."""
    (r1, r2), mid = two_topics(ran, live)
    bid = start([memounits.uid(mid, "집 손보기")])
    again(mid, ("집 손보기", TA), ("우물", TB), live=live)
    made(bid)
    assert rounds(bid)[0]["rids"] == [r1] and shown(bid) == 1 and here(r1, r2) == [False, True]


def test_a_changed_topic_in_a_bundle_keeps_only_its_own(ran, live):
    """녹음과 주제를 하나로 묶었다. 바뀐 주제의 녹음만 남는다."""
    setting("thoughts.issue_text", "raw")
    (r1, r2), mid = two_topics(ran, live)
    r3 = thought("울타리", C)
    bid = start([r3, memounits.uid(mid, "집 손보기")], "one")
    again(mid, ("집 손보기", f"{TA}, {TB}"), live=live)
    made(bid)
    assert shown(bid) == 1 and here(r1, r2, r3) == [True, True, False]


def test_a_bundle_written_from_the_new_text_counts_it(ran, live):
    """고른 뒤 바뀌었어도 세션이 바뀐 글을 읽고 썼으면 이슈에 그것이 있다."""
    setting("thoughts.issue_text", "raw")
    (r1, r2), mid = two_topics(ran, live)
    r3 = thought("울타리", C)
    bid = start([r3, memounits.uid(mid, "집 손보기")], "one")
    again(mid, ("집 손보기", f"{TA}, {TB}"), live=live)
    ideabatch.rewrite(bid, tidy.reader()["key"])
    write(ran[-1], ("모두", ""), live=live)
    ideabatch.refresh(bid)
    made(bid)
    assert shown(bid) == 3 and here(r1, r2, r3) == [False] * 3


def test_a_record_from_before_the_marks_does_not_delete(ran, live):
    (r1, r2), mid = two_topics(ran, live)
    bid = start([memounits.uid(mid, "집 손보기"), memounits.uid(mid, "우물")])
    old(bid)
    made(bid)
    assert count() == 2 and shown(bid) == 0 and here(r1, r2) == [True, True]


def test_a_written_batch_from_before_the_marks_does_not_delete(ran, live):
    rids, bid = three(ran, live)
    old(bid)
    made(bid)
    assert count() == 3 and shown(bid) == 0 and here(*rids) == [True] * 3


def test_an_old_link_counts_until_its_memo_is_written_again(ran, live):
    """요약값이 없는 앞 판의 이음 줄 — 메모의 글이 그 뒤로 그대로면 전처럼 지울 수 있다."""
    (r1, r2), mid = two_topics(ran, live)
    notes = os.path.join(memos.MEMOS_DIR, mid, "notes.md")
    os.utime(notes, (time.time() - 60,) * 2)
    iid = issue_of("집 손보기")
    rows = [went.row(*went.find(memounits.uid(mid, "집 손보기")), "issue", issue=iid)]
    for r in rows:
        r.pop("read")
    went.add(rows)
    assert pile().ids == [r1]
    os.utime(notes, (time.time() + 60,) * 2)
    assert pile().ids == []


def issue_of(title):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="S")
    finally:
        conn.close()


def test_the_window_opened_before_the_rewrite(ran, live):
    """새 이슈 창을 연 뒤 그 주제를 다시 정리했다. 이슈에는 창의 글이 있다."""
    (r1, r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    text = newissue._seed_fill(u)["text"]
    again(mid, ("집 손보기", f"{TA}, {TB}"), live=live)
    assert window(u, text)[1]["ok"]
    assert pile().ids == []


def test_the_window_over_an_unchanged_topic_still_counts(ran, live):
    (r1, r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    assert window(u, newissue._seed_fill(u)["text"] + "\n고친 글")[1]["ok"]
    assert pile().ids == [r1]


# ── 이슈가 둘이 되지 않는다 ─────────────────────────────────────────────────


@pytest.mark.parametrize("many, fails", [("one", False), ("each", False), ("one", True)])
def test_the_window_and_the_batch_at_the_same_time(ran, live, monkeypatch, many, fails):
    """창이 이슈를 만드는 사이(팀 서버를 기다린다) 묶음이 같은 건을 만든다. `fails` 면 창이 만들고도 묶음에 번호를 못 적는다."""
    if fails:
        monkeypatch.setattr(ideamake, "made", lambda *a: (_ for _ in ()).throw(LookupError("x")))
    setting("thoughts.issue_text", "raw")
    rids = [thought("가 하나", A), thought("나 둘", B)]
    bid = start(rids, many)
    real, inside, go, first = issues.create_core, threading.Event(), threading.Event(), []

    def slow(*a, **k):
        if not first:
            first.append(1)
            inside.set()
            go.wait(10)
        return real(*a, **k)
    monkeypatch.setattr(issues, "create_core", slow)
    t1, got = aside(window, f"b-{bid}-1", "가 하나\n나 둘")
    inside.wait(10)
    t2, _ = aside(ideamake.work, bid, [1], False)
    time.sleep(0.5)
    go.set()
    t1.join(20)
    t2.join(20)
    assert got[0][1]["ok"] and count() == 1 and items(bid)[0]["issue"] == got[0][1]["issue"]
    assert rounds(bid)[0]["made"] == [] and shown(bid) == 0        # 창이 만든 것은 저절로 안 지운다


def test_a_failure_does_not_erase_the_number_the_window_wrote(ran, live, monkeypatch):
    setting("thoughts.issue_text", "raw")
    bid = start([thought("가 하나", A), thought("나 둘", B)], "one")

    def late(conn, b, it, launch):
        assert window(f"b-{bid}-1", "가 하나\n나 둘")[1]["ok"]
        raise OSError(28, "x")
    with monkeypatch.context() as m:
        m.setattr(ideamake, "_file", late)
        ideamake.work(bid, [1], False)
    assert (items(bid)[0]["issue"], items(bid)[0]["why"]) == (sql("SELECT id FROM issue")[0][0], "")
    made(bid)
    assert count() == 1


def test_the_window_dies_between_the_issue_and_the_link(ran, live, monkeypatch):
    _rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        m.setattr(ideaseed.Door, "made", staticmethod(lambda *a: (_ for _ in ()).throw(Dead())))
        with pytest.raises(Dead):
            window(f"b-{bid}-1", "첫째")
    n, = [i for i, in sql("SELECT id FROM issue")]
    assert window(f"b-{bid}-1", "첫째")[0] == 409 and count() == 1          # 창에서 다시 눌러도
    assert made(bid, [1])[0] == n and count() == 1                          # 묶음에서 눌러도 그 이슈다
    assert rounds(bid)[0]["made"] == [] and shown(bid) == 0


@pytest.mark.parametrize("how", ["batch", "link", "window"])
def test_the_same_recording_in_a_new_batch_right_after(ran, live, monkeypatch, how):
    """만든 직후 죽었거나(batch), 이음만 못 적었거나(link), 창에서 죽었다. 5분 일보다 먼저 그 녹음을 다른 것과 함께 새로 골랐다."""
    rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        if how == "window":
            m.setattr(ideaseed.Door, "made", staticmethod(lambda *a: (_ for _ in ()).throw(Dead())))
        else:
            m.setattr(went, "add", lambda rows: (_ for _ in ()).throw(Dead() if how == "batch" else OSError(28, "x")))
        if how == "link":
            made(bid, [1])
        else:
            with pytest.raises(Dead):
                window(f"b-{bid}-1", "첫째") if how == "window" else made(bid, [1])
    n, = [i for i, in sql("SELECT id FROM issue")]
    b2 = start([rids[0], thought("라", D)])
    ideabatch.raw(b2)
    assert made(b2)[0] == n and count() == 2 and rounds(b2)[0]["made"] == [2]


def test_the_same_topic_in_a_new_batch_right_after(ran, live, monkeypatch):
    (_r1, _r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    bid = start([u])
    with monkeypatch.context() as m:
        once(m, went, "add", Dead())
        with pytest.raises(Dead):
            made(bid)
    b2 = start([u, memounits.uid(mid, "우물")])
    assert made(b2)[0] == sql("SELECT MIN(id) FROM issue")[0][0] and count() == 2


def test_a_deleted_issue_can_be_made_again_elsewhere(ran, live):
    rids, bid = three(ran, live)
    n = made(bid, [1])[0]
    conn = tracker.connect()
    tracker.delete(conn, n)
    conn.close()
    b2 = start([rids[0], thought("라", D)])
    ideabatch.raw(b2)
    assert made(b2)[0] not in (0, n) and count() == 2


# ── 본 것만, 남긴 것은 두고 ─────────────────────────────────────────────────


def test_wipe_now_takes_only_the_rounds_someone_saw(ran, live):
    rids, bid = three(ran, live)
    made(bid, [1])
    ideamake.seen(bid, T)
    ideamake.keep(bid)
    made(bid, [2, 3])                   # 다른 창이 나머지를 만들었다. 아무도 결과를 안 봤다
    assert ideamake.wipe_now(bid) == {"done": [rids[0]], "left": []} and here(*rids) == [False, True, True]
    assert shown(bid) == 2 and here(*rids) == [False] * 3


def test_wipe_now_waits_only_for_the_rounds_someone_saw(ran, live, monkeypatch):
    """지금 못 지울 때도 안 본 회차의 때를 정하지 않는다."""
    rids, bid = three(ran, live)
    made(bid, [1])
    ideamake.seen(bid, T)
    ideamake.keep(bid)
    made(bid, [2])
    monkeypatch.setattr(ideamake, "_erase", lambda *a: None)
    assert ideamake.wipe_now(bid)["why"] == ideamake.WAITS
    assert [bool(r["due"]) for r in rounds(bid)] == [True, False]


def shared():
    """한 녹음이 두 묶음의 이슈에 들었다 — (녹음들, 묶음 둘)."""
    setting("thoughts.issue_text", "raw")
    r, s, t = thought("가", A), thought("나", B), thought("다", C)
    return (r, s, t), start([r, s], "one"), start([r, t])


def test_kept_in_one_batch_is_kept_from_the_other(ran, live):
    (r, s, t), one, each = shared()
    made(one)
    ideamake.seen(one, T)
    assert ideamake.keep(one)
    made(each)
    assert shown(each) == 1 and here(r, s, t) == [True, True, False]
    assert rounds(each)[0]["stay"] == [r]
    assert ideamake.wipe_now(one)["done"] == [r, s] and here(r, s) == [False, False]


@pytest.mark.parametrize("how", ["now", "later", "bulk"])
def test_a_person_may_still_delete_what_another_batch_keeps(ran, live, monkeypatch, how):
    (r, s, t), one, each = shared()
    made(one)
    ideamake.seen(one, T)
    ideamake.keep(one)
    made(each)
    ideamake.seen(each, T)
    if how == "bulk":
        assert thoughtclean.wipe([r])[0] == [r]
        return
    if how == "later":                  # 지금은 못 지운다고 했고, 때가 되어 5분 일이 지운다
        with monkeypatch.context() as m:
            m.setattr(ideamake, "_erase", lambda *a: None)
            assert ideamake.wipe_now(each)["why"] == ideamake.WAITS
        assert ideamake.due() == 2
    else:
        assert ideamake.wipe_now(each)["done"] == [r, t]
    assert here(r, s, t) == [False, True, False]


# ── 재고 지우는 사이 ────────────────────────────────────────────────────────


def put_back(rids, _mids):
    """뺐던 건을 도로 넣는다."""
    other = next(b for b in ideabatch._every() if b["picks"] == rids[:2])
    return ideabatch.edit(other["id"], 1, out=False)


GRABS = {"tidy": lambda rids, mids: tidy.start([rids[0]], tidy.reader()["key"], "again"),
         "batch": lambda rids, mids: start(rids[:2]),
         "rerun": lambda rids, mids: memos.handle_rerun(mids[0]),
         "back": put_back}


def counting(ran, live, how):
    """녹음 셋이 이슈가 되어 지울 때를 센다 — (녹음들, 묶음). 앞의 둘을 묶었다가 뺀 건이 다른 묶음에 있다. 묶음을 새로 고를 때(`batch`)는 셋을 하나로
    묶은 이슈다 — 저마다 이슈가 된 녹음은 다시 못 고른다."""
    setting("thoughts.issue_text", "raw")
    rids = [thought("가", A), thought("나", B), thought("다", C)]
    other = start(rids[:2], "one")
    ideabatch.edit(other, 1, out=True)
    setting("thoughts.issue_text", "write")
    bid = start(rids, "one" if how == "batch" else "each")
    write(ran[-1], *([("모두", "")] if how == "batch" else [("첫째", TA), ("둘째", TB), ("셋째", TC)]), live=live)
    ideabatch.refresh(bid)
    made(bid)
    ideamake.seen(bid, T)
    return rids, bid


@pytest.mark.parametrize("how", list(GRABS))
def test_grabbed_between_measuring_and_deleting(ran, live, monkeypatch, how):
    """재고 지우는 사이에 그 녹음을 다시 정리하거나 고른다. 지우기가 먼저면 잡는 쪽이 지운 뒤를 보고, 잡는 쪽이 먼저면 지우기가 그것을 본다."""
    rids, _bid = counting(ran, live, how)
    mids, real, got = list(ran), thoughtclean.pile, []

    def measured(*a, **k):
        out = real(*a, **k)
        if not got:
            got.append(aside(GRABS[how], rids, mids))
            got[0][0].join(0.5)
            assert got[0][0].is_alive()         # 지우기가 끝날 때까지 기다린다
        return out
    monkeypatch.setattr(thoughtclean, "pile", measured)
    assert ideamake.due(T + 10) == 3 and here(*rids) == [False] * 3
    got[0][0].join(20)
    assert not got[0][0].is_alive()
    if how == "tidy":
        assert isinstance(got[0][1][0], tidy.NoTidy) and got[0][1][0].word == "gone" and len(ran) == len(mids)


@pytest.mark.parametrize("how", list(GRABS))
def test_grabbed_first_and_the_deletion_sees_it(ran, live, monkeypatch, how):
    """잡는 쪽이 재료를 읽고 적는 사이에 지우기가 온다."""
    rids, _bid = counting(ran, live, how)
    mids = list(ran)
    where, name = {"tidy": (memos, "create_memo"), "rerun": (memos, "create_memo"), "batch": (ideabatch, "_write"), "back": (ideabatch, "_write")}[how]
    real, inside, go, first = getattr(where, name), threading.Event(), threading.Event(), []

    def slow(*a, **k):
        if not first:
            first.append(1)
            inside.set()
            go.wait(10)
        return real(*a, **k)
    monkeypatch.setattr(where, name, slow)
    t1, _ = aside(GRABS[how], rids, mids)
    assert inside.wait(10)
    t2, got = aside(ideamake.due, T + 10)
    t2.join(0.5)
    assert t2.is_alive()
    go.set()
    t1.join(20)
    t2.join(20)
    kept = {"tidy": [True, False, False], "batch": [True, True, False], "rerun": [True] * 3, "back": [True, True, False]}[how]
    assert here(*rids) == kept and got == [kept.count(False)]


def test_a_memo_the_recording_never_heard_of_is_written_again(ran, live, monkeypatch):
    """받아쓴 글의 메모를 만들다 죽어 녹음에 안 적혔다. 그 메모를 다시 정리하는 동안에는 녹음이 남는다."""
    setting("thoughts.issue_text", "raw")
    r = thought("가", A)
    bid = start([r])
    with monkeypatch.context() as m:
        m.setattr(thoughts, "add_memo", lambda *a: (_ for _ in ()).throw(Dead()))
        m.setattr(tidy, "drop_raw_memo", lambda *a: None)
        with pytest.raises(Dead):
            tidy.raw_memo(tidy.material([r], ())[0])
    made(bid)
    assert pile().ids == [r]
    memos.handle_rerun(memos.list_memos()[0]["id"])
    assert pile().busy == 1 and shown(bid) == 0 and here(r) == [True]


def test_an_issue_deleted_between_measuring_and_deleting(ran, live, monkeypatch):
    """잰 뒤에 이슈를 지웠다 — 그 말은 이제 소리에만 있다."""
    rids, bid = three(ran, live)
    ids = made(bid)
    ideamake.seen(bid, T)
    real = thoughtclean.pile

    def late(*a, **k):
        out = real(*a, **k)
        conn = tracker.connect()
        tracker.delete(conn, ids[0])
        conn.close()
        return out
    monkeypatch.setattr(thoughtclean, "pile", late)
    assert ideamake.due(T + 10) == 2 and here(*rids) == [True, False, False]


def test_keep_pressed_in_another_batch_while_deleting(ran, live, monkeypatch):
    """「남겨 두기」가 참을 준 뒤에는 어느 묶음도 저절로 안 지운다."""
    (r, _s, _t), one, each = shared()
    made(one)
    made(each)
    ideamake.seen(one, T + 1000)
    ideamake.seen(each, T)
    real, got = thoughtclean.pile, []

    def measured(*a, **k):
        out = real(*a, **k)
        got.append(aside(ideamake.keep, one))
        got[-1][0].join(0.5)
        assert got[-1][0].is_alive()
        return out
    monkeypatch.setattr(thoughtclean, "pile", measured)
    assert ideamake.due(T + 10) == 2
    got[0][0].join(20)
    assert here(r) == [False] and got[0][1] == [True] and rounds(one)[0]["kept"]


# ── 잠금의 차례 ─────────────────────────────────────────────────────────────


def test_the_locks_are_always_taken_in_the_same_order(ran, live, monkeypatch):
    """한 스레드가 쥔 채로 더 잡는 짝을 모두 모은다. 거꾸로인 짝이 없고, 재료 잠금을 쥔 채 묶음이나 폴더를 안 기다리면 교착이 없다."""
    rank = {"start.lock": 0, "batch": 1, "material.lock": 2, "went.lock": 3, ".lock": 3}
    mine, pairs, real = threading.local(), set(), fcntl.flock

    def name(f):
        path = os.readlink(f"/proc/self/fd/{f if isinstance(f, int) else f.fileno()}")
        base = os.path.basename(path)
        return "batch" if re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{6}\.lock", base) else base if base in rank else ""

    def flock(f, how):
        """닫힌 것은 놓은 것이다."""
        held = mine.__dict__.setdefault("held", [])
        held[:] = [(n, h) for n, h in held if not (h.closed if hasattr(h, "closed") else not os.path.exists(f"/proc/self/fd/{h}"))]
        if (n := name(f)) and how == fcntl.LOCK_EX:
            pairs.update((h, n) for h, _f in held)
            real(f, how)
            if not isinstance(f, int):          # `apprec._lock` 은 안에서 아무것도 더 안 잡는다
                held.append((n, f))
            return None
        return real(f, how)
    monkeypatch.setattr(fcntl, "flock", flock)
    rids, bid = three(ran, live)
    made(bid, [1, 2])
    ideamake.seen(bid, T)
    ideamake.keep(bid)
    ideabatch.edit(bid, 3, out=True)
    ideabatch.edit(bid, 3, out=False)
    ideabatch.rewrite(bid, tidy.reader()["key"])
    ideabatch.raw(bid)
    memos.handle_rerun(ran[0])
    write(ran[-1], ("모두", ""), live=live)
    made(bid)
    ideamake.wipe_now(bid)
    shown(bid)
    thoughtclean.wipe(rids)
    assert ("batch", "material.lock") in pairs and ("material.lock", "went.lock") in pairs and ("material.lock", ".lock") in pairs
    assert [p for p in pairs if rank[p[0]] >= rank[p[1]]] == []


# ── 낡은 창 ─────────────────────────────────────────────────────────────────


@pytest.fixture
def hand(monkeypatch):
    monkeypatch.setattr(tracker, "by_hand_now", lambda: True)
    monkeypatch.setattr(mp, "_seats", lambda: {"state": "ok", "free": 3, "until": ""})


def see(page):
    return re.search(r'data-see="(\w+)"', page)[1]


def press(bid, do, **more):
    code, body, _ = mp.post(f"/thoughts/make/{bid}", {"do": [do], "who": [tidy.reader()["key"]], **{k: [v] for k, v in more.items()}}, "t")
    return code, json.loads(body)


def test_rewrite_from_a_stale_window_asks_again(ran, live, hand):
    bid = start([thought("가", A), thought("나", B)])
    ideabatch.raw(bid)
    page = mp.get(f"/thoughts/make/{bid}", {"frag": ["1"]}, "t")[1]         # 창 B 는 이때 열렸다
    assert 'data-do="rewrite"' in page and "data-edited" not in page        # 그래서 고친 글이 바뀐다고 묻지 않는다
    assert ideabatch.edit(bid, 1, body="공들여 고친 글", was=ideabatch.mark(items(bid)[0]))      # 창 A
    for more in ({"see": see(page)}, {}):
        code, got = press(bid, "rewrite", **more)
        assert code == 409 and got["message"] == mp.CHANGED and "공들여 고친 글" in got["html"] and 'data-edited="1"' in got["html"]
    assert len(ran) == 1 and items(bid)[0]["body"] == "공들여 고친 글" and items(bid)[0]["state"] == "ready"
    assert press(bid, "rewrite", see=see(got["html"]))[0] == 200 and len(ran) == 2        # 읽고 다시 누르면 쓴다
    write(ran[-1], ("첫째", TA), ("둘째", TB), live=live)
    assert ideabatch.refresh(bid)["items"][0]["body"] == "첫째의 글"


def test_rewrite_compares_again_under_the_lock(ran, live, hand, monkeypatch):
    """견준 뒤 쓰기 시작하기 앞에 다른 창이 고쳤다."""
    bid = start([thought("가", A), thought("나", B)])
    ideabatch.raw(bid)
    now, real = see(mp.get(f"/thoughts/make/{bid}", {"frag": ["1"]}, "t")[1]), ideabatch.rewrite

    def late(*a, **k):
        ideabatch.edit(bid, 1, body="그새 고친 글")
        return real(*a, **k)
    monkeypatch.setattr(ideabatch, "rewrite", late)
    assert press(bid, "rewrite", see=now)[0] == 409 and items(bid)[0]["body"] == "그새 고친 글" and len(ran) == 1


def test_raw_from_a_stale_window_keeps_the_edited_text(ran, live, hand):
    """「받아쓴 그대로」는 사람이 고친 글을 없애지 않는다 — 다시 쓰던 건은 고친 글로 돌아간다."""
    bid = start([thought("가", A), thought("나", B)])
    ideabatch.raw(bid)
    ideabatch.edit(bid, 1, body="공들여 고친 글")
    assert press(bid, "raw")[0] == 200 and items(bid)[0]["body"] == "공들여 고친 글"
    ideabatch.rewrite(bid, tidy.reader()["key"])
    assert press(bid, "raw")[0] == 200 and (items(bid)[0]["body"], items(bid)[0]["edited"]) == ("공들여 고친 글", True)


# ── 띄우다 죽었다 ───────────────────────────────────────────────────────────


@pytest.fixture
def launches(monkeypatch):
    """세션 대역 — 뜬 이슈의 번호. `bad` 에 넣은 것을 차례로 올린다. 일 표의 줄은 진짜로 적힌다."""
    out, bad = [], []
    for where, name, fn in ((dispatch, "agents", lambda *a, **k: []), (sessguard, "registry_rows", lambda *a, **k: []),
                            (preflight, "check_body", lambda b: ([], "")), (newissue, "_repo_tags", lambda c, k, launches: f"repo:{k}")):
        monkeypatch.setattr(where, name, fn)

    def handler(p):
        out.append(p["iid"])
        if bad and bad[0][0] == "after":
            raise bad.pop(0)[1]
        return ("l", 0, f"backgrounded · {len(out):08x} · x"), "done", {"rc": 0}
    monkeypatch.setitem(work._HANDLERS, "launch", handler)

    def claude(prompt, seq, *a, issue_id=None, **k):
        if bad and bad[0][0] == "before":
            raise bad.pop(0)[1]
        return work.run("launch", {"iid": issue_id}, issue_id=issue_id)
    monkeypatch.setattr(dispatch, "run_claude", claude)
    out_bad = type("L", (), {"ran": out, "bad": bad})
    return out_bad


def died(bid, monkeypatch, nos=None):
    """만들고 띄우다 콘솔이 죽었다 — 되돌리기도 안 돈다."""
    with monkeypatch.context() as m:
        m.setattr(issues, "_unclaim_open", lambda *a: None)
        with pytest.raises(Dead):
            made(bid, nos, launch=True)
    issues._LAUNCHING.clear()
    ideamake.sweep(T)


@pytest.mark.parametrize("nos", [None, [1]])
def test_died_before_the_session_is_launched_again(ran, live, launches, hand, monkeypatch, nos):
    """선점한 뒤 세션을 띄우라고 하기 앞에서 죽었다. 일 표에 줄이 없으니 안 뜬 것이 확실하다."""
    _rids, bid = three(ran, live)
    if nos:
        ideabatch.edit(bid, 2, out=True)
        ideabatch.edit(bid, 3, out=True)
    ideabatch.edit(bid, 1, repo="edge", fill=True)
    launches.bad.append(("before", Dead()))
    died(bid, monkeypatch, nos)
    assert sql("SELECT state FROM issue ORDER BY id")[0] == ("doing",) and launches.ran == []
    page = mp.get(f"/thoughts/make/{bid}", {"frag": ["1"]}, "t")[1]
    go = re.search(r'data-do="go" data-nos="([\d,]+)" data-launch="1"', page)
    assert press(bid, "go", no=go[1], launch="1", see=see(page))[0] == 200
    for t in threading.enumerate():
        if t.name.startswith("idea-make"):
            t.join(20)
    assert items(bid)[0]["ses"] == "live" and len(launches.ran) == len(set(launches.ran)) == len(nos or "123")
    made(bid, nos, launch=True)
    assert len(launches.ran) == len(nos or "123")


def test_died_after_the_session_may_have_started(ran, live, launches, hand, monkeypatch):
    """띄우라고 한 뒤에 죽었다 — 떴는지 모르니 다시 안 띄우고 그렇다고 말한다."""
    _rids, bid = three(ran, live)
    ideabatch.edit(bid, 1, repo="edge", fill=True)
    launches.bad.append(("after", Dead()))
    died(bid, monkeypatch)
    first = list(launches.ran)
    made(bid, launch=True)
    assert launches.ran.count(first[0]) == 1 and items(bid)[0]["ses"] == "fail"
    assert "떴는지 알 수 없다" in mp.get(f"/thoughts/make/{bid}", {"frag": ["1"]}, "t")[1]


def test_a_dead_claim_someone_else_took_over(ran, live, launches, monkeypatch):
    """죽은 뒤에 사람이 이슈 화면에서 띄웠다."""
    _rids, bid = three(ran, live)
    ideabatch.edit(bid, 1, repo="edge", fill=True)
    launches.bad.append(("before", Dead()))
    died(bid, monkeypatch)
    n = items(bid)[0]["issue"]
    conn = tracker.connect()
    assert issues.launch_new(conn, n).launched
    conn.close()
    made(bid, launch=True)
    assert launches.ran.count(n) == 1 and items(bid)[0]["ses"] == "live"


# ── 기계가 둔 「일 아님」은 다 정해졌다는 말이 아니다 ──────────────────────


@pytest.fixture
def parted(ran, live):
    """한 녹음의 글이 두 절로 갈려 그 건은 받아쓴 글로 섰다 — (녹음들, 묶음, 메모)."""
    rids = [thought("지붕 고치고 굴뚝 쓸기", A), thought("우물 파기", B)]
    bid = start(rids)
    mid = ran[-1]
    write(mid, ("지붕", TA), ("굴뚝", TA), ("우물", TB), live=live)
    ideabatch.refresh(bid)
    assert [it["raw"] for it in items(bid)] == [True, False]
    return rids, bid, mid


def act(do, *picks):
    """목록 화면의 누름."""
    return json.loads(getattr(thoughts_page, f"post_{do}")("", {"pick": list(picks)})[1])["done"]


def take(mid, title):
    """절 하나를 되돌려 새 이슈 창으로 만들었다."""
    u = memounits.uid(mid, title)
    assert act("back", u) == [u]
    assert window(u, newissue._seed_fill(u)["text"])[1]["ok"]


def clean(*rids):
    return json.loads(thoughts_page.post_clean("", {"pick": list(rids)})[1])["done"]


@pytest.mark.parametrize("how", ["left", "out", "gone"])
def test_one_half_made_keeps_the_recording(parted, hand, how):
    """반쪽만 이슈가 됐다. 남은 반쪽은 이슈가 안 된 건에만 있다 — 사람이 그 건을 뺐거나 메모를 지웠어도 같다."""
    (r1, _r2), bid, mid = parted
    take(mid, "지붕")
    if how == "out":
        assert ideabatch.edit(bid, 1, out=True)
    if how == "gone":
        memos.handle_delete(mid)
    assert pile().ids == [] and clean(r1) == [] and here(r1) == [True]


def test_one_half_made_keeps_the_recording_from_another_batch(parted, ran, live, hand):
    """저절로 지우는 길도 같다. 뺀 건은 다른 묶음이 모른다."""
    (r1, _r2), bid, mid = parted
    u = memounits.uid(mid, "지붕")
    assert ideabatch.edit(bid, 1, out=True) and act("back", u) == [u]
    other = start([u])
    made(other)
    assert rounds(other)[0]["rids"] == [r1] and shown(other) == 0 and here(r1) == [True]


@pytest.mark.parametrize("gone", [False, True])
def test_the_parted_recording_made_whole_goes(parted, hand, gone):
    """반대쪽 — 받아쓴 글이 통째로 이슈가 되면 갈린 절은 더 볼 것이 없다. 메모를 지우면 짝지은 글은 남은 것으로 적힌다."""
    (r1, r2), bid, mid = parted
    if gone:
        memos.handle_delete(mid)
    made(bid)
    assert set(pile().ids) == ({r1} if gone else {r1, r2}) and shown(bid) == 2 - gone and here(r1, r2) == [False, gone]


@pytest.mark.parametrize("gone", [False, True])
def test_the_parted_recording_written_again_goes(parted, ran, live, hand, gone):
    """다시 쓴 글로 이슈가 됐다. 시각을 안 적은 글이라 차례로 짝지었다."""
    (r1, r2), bid, mid = parted
    ideabatch.rewrite(bid, tidy.reader()["key"])
    write(ran[-1], ("집", ""), ("물", ""), live=live)
    ideabatch.refresh(bid)
    made(bid)
    if gone:
        memos.handle_delete(ran[-1])
    assert set(clean(r1, r2)) == {r1, r2}


def test_the_parted_recording_tidied_elsewhere_goes(parted, ran, live, hand):
    """뺀 뒤 따로 정리해 거기서 나온 것이 다 이슈가 됐다."""
    (r1, _r2), bid, _mid = parted
    ideabatch.edit(bid, 1, out=True)
    one = tidy.start([r1], tidy.reader()["key"], "x")
    write(one, ("집", TA), ("굴뚝 일", TA), live=live)
    u, v = memounits.uid(one, "집"), memounits.uid(one, "굴뚝 일")
    assert window(u, newissue._seed_fill(u)["text"])[1]["ok"]
    assert clean(r1) == []
    assert act("off", v) == [v] and clean(r1) == [r1]


def test_a_person_setting_the_other_half_aside_counts(parted, hand):
    """사람이 직접 「일 아님」으로 둔 반쪽은 정해진 것이다. 이미 기계가 그렇게 둔 것을 골라도 사람의 말이 된다."""
    (r1, _r2), _bid, mid = parted
    take(mid, "지붕")
    assert clean(r1) == []
    v = memounits.uid(mid, "굴뚝")
    assert act("off", v) == [v] and clean(r1) == [r1]


def test_old_rows_of_a_batch_memo_keep_the_recording(parted, hand):
    """누가 두었는지 안 적힌 줄 — 묶음이 쓴 메모면 기계가 둔 것일 수 있어 남긴다."""
    (r1, _r2), _bid, mid = parted
    take(mid, "지붕")
    with went._changing() as data:
        for r in data["rows"]:
            r.pop("by", None)
    assert clean(r1) == []


# ── 콘솔이 다시 뜬 뒤의 새 이슈 창 ──────────────────────────────────────────


def restart():
    """콘솔이 다시 떴다 — 이 모듈이 기억하던 것이 없다."""
    for name, kept in vars(ideaseed).items():
        if not name.startswith("__") and type(kept) in (dict, set):
            kept.clear()


@pytest.mark.parametrize("more", ["", "\n고친 글"])
def test_the_window_opened_before_a_restart_and_a_rewrite(ran, live, hand, more):
    (r1, r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    text = newissue._seed_fill(u)["text"]
    restart()
    again(mid, ("집 손보기", f"{TA}, {TB}"), live=live)
    newissue._seed_fill(u)                  # 다시 뜬 뒤 다른 창도 그것을 열었다
    assert window(u, text + more)[1]["ok"]
    assert pile().ids == [] and clean(r1, r2) == []


@pytest.mark.parametrize("text", [None, "손수 다시 쓴 제목\n손수 다시 쓴 글"])
def test_the_window_opened_before_a_restart_alone_still_counts(ran, live, hand, text):
    """그 메모를 다시 정리한 적이 없으면 창의 글은 지금 글뿐이다 — 사람이 어떻게 고쳤든 센다."""
    (r1, _r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    text = text or newissue._seed_fill(u)["text"]
    restart()
    assert window(u, text)[1]["ok"] and clean(r1) == [r1]


def reword(mid, title, body):
    """그 절의 글만 바꾼다."""
    path = os.path.join(memos.MEMOS_DIR, mid, "notes.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(f"{title}의 글", body))


@pytest.mark.parametrize("edited", [False, True])
def test_the_window_over_the_rewritten_text_counts_what_it_holds(ran, live, hand, edited):
    """다시 정리한 뒤에 연 창이다. 이슈에 지금 글이 그대로 있으면 세고, 없으면 어느 글이 갔는지 몰라 남긴다."""
    (r1, _r2), mid = two_topics(ran, live)
    u = memounits.uid(mid, "집 손보기")
    again(mid, ("집 손보기", TA), ("우물", TB), live=live)
    reword(mid, "집 손보기", "새로 쓴 글")
    assert window(u, "집 손보기\n딴 글" if edited else newissue._seed_fill(u)["text"])[1]["ok"]
    assert clean(r1) == ([] if edited else [r1])


@pytest.mark.parametrize("edited", [False, True])
def test_a_memo_from_before_the_marks_counts_only_what_the_issue_holds(ran, live, hand, edited):
    """다시 정리한 적이 있는지 안 적힌 앞 판의 메모다."""
    (r1, _r2), mid = two_topics(ran, live)
    meta = memos.load_meta(mid)
    del meta["was"]
    memos._write_meta(mid, meta)
    u = memounits.uid(mid, "집 손보기")
    assert window(u, "집 손보기\n딴 글" if edited else newissue._seed_fill(u)["text"])[1]["ok"]
    assert clean(r1) == ([] if edited else [r1])


@pytest.mark.parametrize("stale", [True, False])
def test_the_window_over_an_item_written_again_meanwhile(ran, live, hand, stale):
    """살펴보던 건을 창에서 연 뒤 주제를 다시 정리하고 그 건의 글도 새로 썼다. 창의 글에는 새로 섞인 녹음의 말이 없다."""
    setting("thoughts.issue_text", "raw")
    (r1, r2), mid = two_topics(ran, live)
    r3 = thought("울타리", C)
    bid = start([r3, memounits.uid(mid, "집 손보기")], "one")
    ref = f"b-{bid}-1"
    text = newissue._seed_fill(ref)["text"]
    again(mid, ("집 손보기", f"{TA}, {TB}"), live=live)
    went.add([{**went.row(mid, memos.load_meta(mid), went.of_memo(mid)[0], "issue", issue=issue_of("딴 일")), "key": "딴 주제"}])
    ideabatch.rewrite(bid, tidy.reader()["key"])
    write(ran[-1], ("모두", ""), live=live)
    ideabatch.refresh(bid)
    assert window(ref, text if stale else newissue._seed_fill(ref)["text"])[1]["ok"]
    assert (r2 in clean(r1, r2, r3)) is not stale
