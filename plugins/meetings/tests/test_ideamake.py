"""묶음을 한 번에 이슈로 만들고 녹음을 지우기(`ideamake`, 이슈 #20897 판 2). 되살릴 수 없는 것이 둘이다 — 둘로 생긴 이슈와 지운 소리. 진짜
세션은 안 띄우고, 이슈는 시험 DB 에 진짜로 만든다."""
import importlib.util
import json
import os
import threading
from unittest import mock

import pytest

import ideabatch
import ideamake
import ideaseed
import manylaunch
import memos
import memounits
import newissue
import thoughtclean
import thoughts
import tidy
import tracker
import went
from test_ideabatch import A, B, C, TA, TB, TC, items, live, one_text, pile, ran, start, topic, view, write  # noqa: F401 — live·ran 은 픽스처다
from test_tidy import setting, thought

T = 1_800_000_000


@pytest.fixture(autouse=True)
def timers(monkeypatch):
    """걸린 타이머의 초. 돌지는 않는다."""
    out = []

    class Timer:
        def __init__(self, sec, fn):
            out.append(sec)

        def start(self):
            pass
    monkeypatch.setattr(ideamake, "_later", Timer)
    yield out
    tracker.clear_src()


@pytest.fixture
def told(monkeypatch):
    """띄우라고 한 것 — (번호들, 처음 건수). 모두 떴다고 한다."""
    out = []

    def go(conn, iids, first, tell, **_claims):
        out.append((iids, first))
        for iid in iids:
            tell(iid, "live", "")
    monkeypatch.setattr(manylaunch, "start", go)
    return out


def sql(q, *args):
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute(q, args)]
    finally:
        conn.close()


def count():
    return sql("SELECT COUNT(*) FROM issue")[0][0]


def three(ran, live):
    """녹음 셋의 글이 다 써진 묶음."""
    rids = [thought("가", A), thought("나", B), thought("다", C)]
    bid = start(rids)
    write(ran[-1], ("첫째", TA), ("둘째", TB), ("셋째", TC), live=live)
    ideabatch.refresh(bid)
    return rids, bid


def nos(bid):
    return [it["no"] for it in items(bid)]


def made(bid, which=None, launch=False):
    ideamake.work(bid, which or nos(bid), launch)
    return [it["issue"] for it in items(bid)]


def rounds(bid):
    return ideabatch.load(bid)["rounds"]


def here(*rids):
    return [os.path.isdir(os.path.join(thoughts.QUICK_DIR, r)) for r in rids]


def down(bid, now=T):
    return ideamake.countdown(ideabatch.load(bid), now)


def once(monkeypatch, where, name, bad, at=1):
    """`name` 의 `at` 번째 부름에서만 `bad` 를 올린다."""
    real, n = getattr(where, name), []

    def fn(*a, **k):
        n.append(1)
        if len(n) == at:
            raise bad
        return real(*a, **k)
    monkeypatch.setattr(where, name, fn)


class Dead(BaseException):
    """콘솔이 죽었다 — 아무것도 못 잡는다."""


# ── 만들기 ──────────────────────────────────────────────────────────────────


def test_makes_them_all_as_a_person_and_says_where_they_came_from(ran, live, told):
    rids, bid = three(ran, live)
    ids = made(bid, launch=True)
    assert sql("SELECT id, title, body, source, src_kind, asker FROM issue ORDER BY id") == [
        (n, t, f"{t}의 글", f"idea:{bid}#{k}", "web", "me") for k, (n, t) in enumerate(zip(ids, ("첫째", "둘째", "셋째")), 1)]
    assert told == [(ids, 3)] and [it["ses"] for it in items(bid)] == ["live"] * 3
    r, = rounds(bid)
    assert r["end"] and not r["cut"] and (r["made"], r["rids"], r["due"]) == ([1, 2, 3], rids, 0)
    assert [view().solo(rid)["id"] for rid in rids] == ids and sorted(pile().ids) == sorted(rids)
    assert tracker.src_kind_now() != "web" and not ideamake.running(bid)
    with pytest.raises(tidy.NoTidy):
        start([rids[0]])                # 받아쓴 글로든 쓴 글로든 그 녹음 하나는 이미 이슈다


def test_the_second_fails_and_pressing_again_makes_only_that(ran, live, told, monkeypatch, capsys):
    rids, bid = three(ran, live)
    once(monkeypatch, newissue, "file", ValueError("나의 글"), at=2)
    a, no, c = made(bid, launch=True)
    assert no == 0 and count() == 2 and items(bid)[1]["why"] == "만들다 멈췄다(ValueError)" and told == [([a, c], 3)]
    assert "나의 글" not in capsys.readouterr().err and rounds(bid)[0]["rids"] == [rids[0], rids[2]]
    assert made(bid, [2], launch=True) == [a, items(bid)[1]["issue"], c] and count() == 3
    assert told[1] == ([items(bid)[1]["issue"]], 3) and items(bid)[1]["why"] == "" and rounds(bid)[1]["rids"] == [rids[1]]
    made(bid, launch=True)
    assert count() == 3 and len(told) == 2


def test_an_issue_that_was_made_before_the_error_is_found(ran, live, monkeypatch):
    _rids, bid = three(ran, live)
    real = newissue.file

    def late(*a, **k):
        real(*a, **{**k, "after": None})
        raise OSError
    monkeypatch.setattr(newissue, "file", late)
    ids = made(bid)
    assert all(ids) and count() == 3 and all(it["loose"] and it["why"] == "" for it in items(bid))
    ideamake.due(T)
    assert not any(it["loose"] for it in items(bid)) and len(pile().ids) == 3


def test_the_link_could_not_be_written(ran, live, monkeypatch):
    rids, bid = three(ran, live)
    once(monkeypatch, went, "add", went.Broken("x"))
    ids = made(bid)
    assert all(ids) and [it["loose"] for it in items(bid)] == [True, False, False] and rids[0] not in pile().ids
    assert made(bid, [1]) == ids and count() == 3
    assert not items(bid)[0]["loose"] and rids[0] in pile().ids and view().solo(rids[0])["id"] == ids[0]


def test_a_recording_waits_for_its_link(ran, live, monkeypatch):
    """이음이 없을 때 재면 이슈가 안 된 녹음이라 남긴 것으로 굳는다."""
    rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        m.setattr(went, "add", lambda rows: (_ for _ in ()).throw(went.Broken("x")))
        made(bid)
        ideamake.seen(bid, T)
        assert ideamake.due(T + 10) == 0 and down(bid, T + 11)["state"] == "count"
    assert ideamake.due(T + 300) == 3 and here(*rids) == [False] * 3


@pytest.mark.parametrize("where", ["record", "link"])
def test_the_console_died_right_after_making(ran, live, monkeypatch, where):
    """번호를 적기 앞에서 죽었다 — 이음까지 적었든 못 적었든 다시 누르면 앞의 이슈다."""
    rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        if where == "record":
            once(m, ideabatch, "_write", Dead(), at=2)          # 첫 번째는 회차를 적는 것이다
        else:
            once(m, went, "add", Dead())
        with pytest.raises(Dead):
            made(bid)
    assert count() == 1 and not items(bid)[0]["issue"] and not ideamake.running(bid) and rounds(bid)[0]["end"] == 0
    first = sql("SELECT id FROM issue")[0][0]
    ids = made(bid)
    assert ids[0] == first and count() == 3 and sorted(pile().ids) == sorted(rids)
    assert [(r["cut"], r["made"]) for r in rounds(bid)] == [(True, [1]), (False, [2, 3])]
    assert len(json.load(open(went._path()))["rows"]) == 3


def test_a_cut_round_is_finished_without_pressing_again(ran, live, monkeypatch):
    """끊긴 뒤 다시 누르지 않고 그 녹음만 새로 골라도 둘이 안 된다."""
    rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        once(m, ideabatch, "_write", Dead(), at=2)
        with pytest.raises(Dead):
            made(bid)
    ideamake.sweep(T)
    assert items(bid)[0]["issue"] and rounds(bid)[0]["cut"] and down(bid) == {"state": "new", "n": 1, "left": 0, "stay": 0}
    with pytest.raises(tidy.NoTidy):
        start([rids[0]])
    assert count() == 1


def test_a_round_that_is_still_going_is_not_cut(ran, live, monkeypatch):
    _rids, bid = three(ran, live)
    got = []
    real = newissue.file

    def spy(*a, **k):
        ideamake.sweep(T)
        ideamake.seen(bid, T)
        got.append((ideamake.running(bid), ideamake.go(bid, [1, 2, 3], False), rounds(bid)[0]["end"]))
        return real(*a, **k)
    monkeypatch.setattr(newissue, "file", spy)
    made(bid)
    assert got == [(True, False, 0)] * 3 and len(rounds(bid)) == 1 and count() == 3


def test_two_presses_run_one_thread(ran, live, told, monkeypatch):
    _rids, bid = three(ran, live)
    gate, real, who = threading.Event(), newissue.file, []

    def slow(*a, **k):
        gate.wait(10)
        who.append((tracker.by_hand_now(), tracker.in_manual()))
        return real(*a, **k)
    monkeypatch.setattr(newissue, "file", slow)
    tracker.set_src("web", "살펴보기")
    got = []
    both = [threading.Thread(target=lambda: got.append(ideamake.go(bid, [1, 2, 3], True))) for _ in range(2)]
    got.append(ideamake.go(bid, [1, 2, 3], True))
    for t in both:
        t.start()
    for t in both:
        t.join(10)
    assert got == [True, False, False] and not ideabatch.edit(bid, 1, title="고침")
    gate.set()
    for t in threading.enumerate():
        if t.name.startswith("idea-make"):
            t.join(20)
    assert count() == 3 and who == [(True, True)] * 3 and len(told) == 1 and not ideamake.running(bid)
    assert ideamake.go("20270101-000000-abcdef", [1], False) is False


def test_what_is_out_or_not_written_yet_is_not_made(ran, live):
    _rids, bid = three(ran, live)
    ideabatch.edit(bid, 2, out=True)
    with ideabatch.changing(bid) as b:
        b["items"][2]["state"] = "write"
    assert made(bid)[1:] == [0, 0] and count() == 1


def test_no_repo_makes_the_issue_and_an_unknown_one_does_not(ran, live):
    _rids, bid = three(ran, live)
    ideabatch.edit(bid, 2, repo="nope")
    a, no, c = made(bid, launch=False)
    assert a and c and not no and items(bid)[1]["why"] and count() == 2


def test_what_became_an_issue_elsewhere_is_not_made_again_nor_deleted(ran, live):
    rids, bid = three(ran, live)
    conn = tracker.connect()
    other = tracker.create(conn, "새 이슈 창", size="S")
    conn.close()
    went.add([went.row(*went.find(items(bid)[0]["uids"][0]), "issue", issue=other)])
    went.add([went.row(*went.find(items(bid)[1]["uids"][0]), "off")])
    ids = made(bid)
    assert ids[:2] == [other, 0] and count() == 2 and items(bid)[1]["why"] == ideaseed.ASIDE
    assert rounds(bid)[0]["rids"] == [rids[2]]


def test_nothing_is_made_when_the_record_cannot_be_read(ran, live):
    _rids, bid = three(ran, live)
    with open(went._path(), "w") as f:
        f.write("{")
    assert made(bid) == [0, 0, 0] and count() == 0 and items(bid)[0]["why"] == ideaseed.BROKEN


def test_a_crash_while_launching_launches_on_the_next_press(ran, live, told, monkeypatch):
    _rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        m.setattr(manylaunch, "start", lambda *a: 1 / 0)
        ids = made(bid, launch=True)
    assert all(ids) and rounds(bid)[0]["end"] and not told
    made(bid, launch=True)
    assert told == [(ids, 3)] and count() == 3 and rounds(bid)[1]["rids"] == []


def test_words_come_from_the_real_launcher(ran, live):
    """저장소를 안 고른 건은 이슈만 생기고 담당도 비어 대기열에 안 선다."""
    _rids, bid = three(ran, live)
    made(bid, launch=True)
    assert [it["ses"] for it in items(bid)] == ["norepo"] * 3 and sql("SELECT DISTINCT owner FROM issue") == [("",)]


# ── 이음 ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("stubborn", [False, True])
def test_spoken_text_made_while_the_session_still_writes(ran, live, monkeypatch, stubborn):
    import sessend
    rids = [thought("가", A), thought("나", B)]
    bid = start(rids)
    if stubborn:
        monkeypatch.setattr(sessend, "stop", lambda path, label: False if label in live else None)
    ideabatch.raw(bid)
    assert all(made(bid)) and count() == 2
    ideamake.seen(bid, T)
    if stubborn:
        assert ideabatch.load(bid)["late"] and ideamake.due(T + 10) == 0 and all(here(*rids))
        write(ran[0], ("뒤늦은 글", TA), ("하나 더", TB), live=live)
    assert ideamake.due(T + 20) == 2 and here(*rids) == [False, False]
    assert not os.path.isdir(os.path.join(memos.MEMOS_DIR, ran[0])) and count() == 2


def test_rewriting_the_rest_leaves_what_is_made(ran, live):
    rids, bid = three(ran, live)
    a, *_ = made(bid, [1])
    ideabatch.rewrite(bid, tidy.reader()["key"])
    write(ran[-1], ("새 둘째", TB), ("새 셋째", TC), live=live)
    ideabatch.refresh(bid)
    assert [it["title"] for it in items(bid)] == ["첫째", "새 둘째", "새 셋째"]
    assert made(bid)[0] == a and count() == 3 and sorted(pile().ids) == sorted(rids)


@pytest.mark.parametrize("spoken", [False, True])
def test_two_with_their_own_texts_bundled_into_one(ran, live, spoken):
    """앞서 따로 쓴 글의 주제도 그 이슈로 간 것이 되어야 녹음이 지워진다."""
    a, b = thought("가", A), thought("나", B)
    one_text(a, ran, live)
    before = start([b, thought("다", C)])
    write(ran[-1], ("둘째", TB), ("셋째", TC), live=live)
    ideabatch.refresh(before)
    bid = start([a, b], "one")
    if spoken:
        with ideabatch.changing(bid) as rec:
            ideabatch._stand_raw(rec["items"][0])
    iid, = made(bid)
    assert sorted(pile().ids) == sorted([a, b]) and view().solo(a) is None
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 2        # 앞 묶음의 기록은 아직 안 맞춰졌다
    assert [it["issue"] for it in items(before)] == [iid, 0]


def test_a_bundle_of_a_topic_and_a_recording(ran, live):
    r, u = topic(ran, live)
    a = thought("가", A)
    bid = start([a, u], "one")
    write(ran[-1], ("묶은 글", ""), live=live)
    ideabatch.refresh(bid)
    iid, = made(bid)
    row, = view().from_issue(iid)
    assert row["title"] == "묶은 글" and sorted(row["sure"]) == sorted([a, r]) and row["solo"] is False
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 1 and here(a, r) == [False, True]        # 주제의 녹음에는 다른 주제가 남았다
    assert rounds(bid)[0]["stay"] == [r] and down(bid) == {"state": "done", "n": 1, "left": 0, "stay": 1}


def test_a_topic_alone_keeps_its_own_row(ran, live):
    r, u = topic(ran, live)
    other, _u = one_text(r, ran, live)
    bid = start([u])
    iid, = made(bid)
    assert [(x["mid"], x["sure"]) for x in view().from_issue(iid)] == [(memounits.split_uid(u)[0], [r])]
    assert view().of(other, went.of_memo(other)[0]) is None         # 녹음을 통째로 담은 것이 아니다
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 0 and here(r) == [True]


def test_a_recording_whose_memo_was_written_again_is_still_linked(ran, live):
    rids, bid = three(ran, live)
    write(ran[0], ("딴 이름", TA), ("둘째", TB), ("셋째", TC))
    ids = made(bid)
    assert all(ids) and view().solo(rids[0])["id"] == ids[0]
    assert view().of(ran[0], went.of_memo(ran[0])[0])["issue"]["id"] == ids[0]      # 그 녹음만의 글이다


# ── 지우기 ──────────────────────────────────────────────────────────────────


def test_counts_from_when_a_person_sees_it(ran, live, timers):
    rids, bid = three(ran, live)
    assert down(bid) is None
    ids = made(bid)
    assert ideamake.due(T + 10 ** 6) == 0 and down(bid) == {"state": "new", "n": 3, "left": 0, "stay": 0} and timers == []
    assert ideamake.seen(bid, T)["rounds"][0]["due"] == T + 10 and timers == [10.2]
    ideamake.seen(bid, T + 5)
    assert rounds(bid)[0]["due"] == T + 10 and len(timers) == 1 and down(bid, T + 3) == {"state": "count", "n": 3, "left": 7, "stay": 0}
    assert ideamake.due(T + 9) == 0 and all(here(*rids))
    assert ideamake.due(T + 10) == 3 and here(*rids) == [False] * 3
    assert down(bid) == {"state": "done", "n": 3, "left": 0, "stay": 0} and not ideamake.keep(bid)
    assert all(tracker.get(tracker.connect(), n) for n in ids) and os.path.isdir(os.path.join(memos.MEMOS_DIR, ran[0]))
    assert ideamake.due(T + 20) == 0


def test_the_tick_deletes_after_a_restart(ran, live):
    spec = importlib.util.spec_from_file_location("meetings_plugin", os.path.join(os.path.dirname(ideaseed.__file__), "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = mock.MagicMock()
    plugin.register(reg)
    sweep = next(c.args[1] for c in reg.tick.call_args_list if c.args[0] == "idea_batches")
    rids, bid = three(ran, live)
    made(bid)
    ideamake.seen(bid, T)
    assert sweep(T + 300) >= 3 and here(*rids) == [False] * 3


def test_keep_and_then_delete_now(ran, live):
    rids, bid = three(ran, live)
    assert not ideamake.keep(bid)
    made(bid)
    ideamake.seen(bid, T)
    assert ideamake.keep(bid) and ideamake.keep(bid) and down(bid)["state"] == "kept"
    ideamake.seen(bid, T + 1)
    assert ideamake.due(T + 99) == 0 and all(here(*rids))
    assert ideamake.wipe_now(bid) == {"done": rids, "left": []} and here(*rids) == [False] * 3
    assert ideamake.wipe_now(bid) == {"done": [], "left": []}


def test_delete_now_waits_for_a_link_that_is_not_written(ran, live, monkeypatch):
    rids, bid = three(ran, live)
    with monkeypatch.context() as m:
        m.setattr(went, "add", lambda rows: (_ for _ in ()).throw(went.Broken("x")))
        made(bid)
        ideamake.seen(bid, T)
        ideamake.keep(bid)
        assert ideamake.wipe_now(bid) == {"done": [], "left": rids, "why": ideamake.WAITS} and all(here(*rids))
    assert down(bid)["state"] == "count" and ideamake.due() == 3


def test_what_was_taken_out_or_failed_stays_and_is_counted_when_made(ran, live, monkeypatch):
    rids, bid = three(ran, live)
    ideabatch.edit(bid, 2, out=True)
    with monkeypatch.context() as m:
        once(m, newissue, "file", ValueError(), at=2)
        made(bid)
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 1 and here(*rids) == [False, True, True]
    made(bid, [3])
    assert [r["rids"] for r in rounds(bid)] == [[rids[0]], [rids[2]]] and down(bid)["state"] == "new"
    ideamake.seen(bid, T + 50)
    assert [r["due"] for r in rounds(bid)] == [T + 10, T + 60]
    assert ideamake.due(T + 60) == 1 and here(*rids) == [False, True, False] and down(bid)["n"] == 2


def test_a_recording_also_picked_on_its_own_stays_until_that_is_made(ran, live):
    """주제는 이슈가 됐는데 같은 녹음을 따로 고른 건은 아직이다."""
    r, u = topic(ran, live)
    went.add([went.row(*next(went.find(memounits.uid(m, x.key)) for m in [memounits.split_uid(u)[0]] for x in went.of_memo(m)
                             if x.title == "남는 것"), "off")])
    bid = start([u, r, thought("가", A)])
    ideabatch.raw(bid)
    made(bid, [1])
    assert r in pile().ids
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 0 and rounds(bid)[0]["stay"] == [r] and here(r) == [True]
    made(bid, [2])
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10) == 1 and here(r) == [False]


@pytest.mark.parametrize("how", ["again", "deleted", "batch", "broken"])
def test_what_changed_while_counting(ran, live, how):
    rids, bid = three(ran, live)
    ids = made(bid)
    ideamake.seen(bid, T)
    if how == "again":
        tidy.start([rids[0]], tidy.reader()["key"], "again")
    elif how == "deleted":
        conn = tracker.connect()
        tracker.delete(conn, ids[0])
        conn.close()
    elif how == "batch":
        other = start([thought("라", "261226_170000"), thought("마", "261226_180000")], "one")
        with ideabatch.changing(other) as b:
            b["items"][0]["rids"][0] = rids[0]
    else:
        other = ideabatch._path(start([thought("라", "261226_170000")]))
        with open(other, "w") as f:
            f.write("{")
        assert ideamake.due(T + 10) == 0 and all(here(*rids)) and down(bid, T)["state"] == "count"
        assert ideamake.wipe_now(bid) == {"done": [], "left": rids, "why": ideamake.NOT_READ} and all(here(*rids))
        os.remove(other)
        assert ideamake.due(T + 11) == 3
        return
    assert ideamake.due(T + 10) == 2 and here(*rids) == [True, False, False]
    assert rounds(bid)[0]["stay"] == [rids[0]] and down(bid)["stay"] == 1


def test_settings(ran, live, monkeypatch, timers):
    rids, bid = three(ran, live)
    made(bid)
    with monkeypatch.context() as m:
        m.setattr(ideamake.defaults, "resolve_spec", lambda *a: (_ for _ in ()).throw(ideamake.sqlite3.OperationalError()))
        ideamake.seen(bid, T)
        assert down(bid)["state"] == "new"         # 못 읽은 것을 공장값으로 치지 않는다
    setting("thoughts.clean_after", "hand")
    ideamake.seen(bid, T)
    assert ideamake.due(T + 10 ** 6) == 0 and all(here(*rids)) and down(bid)["state"] == "kept" and timers == []
    _r, two = topic(ran, live)
    bid = start([two])
    made(bid)
    setting("thoughts.clean_after", "30")
    ideamake.seen(bid, T)
    assert rounds(bid)[0]["due"] == T + 30 and timers == [30.2]


# ── 새 이슈 창 ──────────────────────────────────────────────────────────────


def test_seed_of_one_item(ran, live):
    rids, bid = three(ran, live)
    ideabatch.edit(bid, 1, title="고친 제목", body="고친 글")
    ref = f"b-{bid}-1"
    assert ideaseed.Door.fill(ref) == {"text": "고친 제목\n고친 글", "line": ideamake.SEED_LINE, "n": 1}
    conn = tracker.connect()
    n = tracker.create(conn, "창에서", size="S")
    conn.close()
    ideaseed.Door.made(ref, n)
    assert items(bid)[0]["issue"] == n and view().solo(rids[0])["id"] == n
    assert ideaseed.Door.fill(ref)["issue"] == n and ideaseed.Door.fill(f"b-{bid}-9")["gone"] == [f"b-{bid}-9"]
    made(bid)
    assert count() == 3 and rounds(bid)[0]["rids"] == rids[1:]


def test_wipe_without_a_record_deletes_nothing():
    rid = thought("가")
    with open(went._path(), "w") as f:
        f.write("{")
    with pytest.raises(went.Broken):
        thoughtclean.wipe([rid])
    assert here(rid) == [True]
