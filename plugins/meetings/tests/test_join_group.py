"""이어진 녹음을 알아보는 판정과 「하나로 받기」(이슈 #20811 설계 4.6·4.8). 콘솔의 글 받기, 5분 일, 사람의 단추가 같은 묶음을 함께
건드리는 경합이 여기 모인다. 회의와 사람은 모두 지어낸 것이다."""
import hashlib
import json
import os
import sys
import threading
import time

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import pytest  # noqa: E402

import apprec  # noqa: E402
import audiofind  # noqa: E402
import console  # noqa: E402,F401 — 켜진 플러그인을 싣는다
import defaults  # noqa: E402
import join  # noqa: E402
import meetings  # noqa: E402
import memos  # noqa: E402
import pickroute  # noqa: E402
import recdoor  # noqa: E402
import reply  # noqa: E402
import tracker  # noqa: E402

NAMES = {"팀회의1": "130900", "팀회의2": "140300", "팀회의3": "144000"}      # 47분, 35분짜리 — 사이 7분, 2분
MINUTES = {"팀회의1": 47, "팀회의2": 35, "팀회의3": 13}


# ── 판정 ────────────────────────────────────────────────────────────────

def seed(name, minutes=10):
    """이름에 녹음 시각이 든 회의록 — 글의 마지막 시각 줄이 녹음 길이다."""
    return meetings.create_meeting(f"00:00\n첫 말\n{minutes // 60}:{minutes % 60:02d}:00\n끝 말\n", name, "audio", orig_name=name + ".m4a")


def offered(**kw):
    return [[r["name"] for r in line] for line in join.offers(**kw)]


def clocked(name, at):
    return name if name.endswith(at) else f"{name}_{at}"


@pytest.mark.parametrize("a,b,yes", [("팀회의1", "팀회의2", 1), ("패치1", "패치2_버그문의", 1), ("팀회의", "디자인검토", 0),
                                     ("음성 261229_130100", "음성 261229_131600", 0), ("통화 이서연_261229_130100", "통화 이서연_261229_131600", 1),
                                     ("가1", "가2", 0)])
def test_names_decide_with_the_clock(a, b, yes):
    seed(clocked(a, "261229_130100")), seed(clocked(b, "261229_131600"))
    assert len(join.offers()) == yes


def row(key, at, length, name="팀회의", kind="voice"):
    return {"key": key, "mid": key, "rid": "", "name": name, "kind": kind, "at": at, "length": length}


def test_thirty_minutes_between_end_and_start():
    def got(gap):
        return len(join.linked([row("b", 1000 + 600 + gap, 60), row("a", 1000, 600)], 1800, set()))
    assert [got(0), got(1799), got(1800), got(1801), got(-1)] == [1, 1, 1, 0, 0]
    assert join.linked([row("a", 1000, 0), row("b", 1100, 60)], 1800, set()) == []      # 앞의 길이를 모르면 사이도 모른다


def test_calls_and_voices_never_link():
    assert join.linked([row("a", 0, 60, kind="call"), row("b", 100, 60)], 1800, set()) == []
    seed("통화 이서연_261229_130100"), seed("이서연_261229_131600")
    assert join.offers() == []


def test_three_in_a_row_are_one_offer():
    for name, at in NAMES.items():
        seed(f"{name}_261229_{at}", MINUTES[name])
    assert offered() == [["팀회의1", "팀회의2", "팀회의3"]]


def test_a_line_takes_nothing_that_overlaps_a_member():
    rows = [row("a", 0, 600), row("b", 660, 600), row("c", 700, 600)]
    assert [[r["key"] for r in line] for line in join.linked(rows, 1800, set())] == [["a", "b"]]
    late = [*rows, row("d", 1400, 60)]                  # 뒤의 것은 그대로 그 줄에 붙는다
    assert [[r["key"] for r in line] for line in join.linked(late, 1800, set())] == [["a", "b"], ["c", "d"]]


def test_a_line_takes_nothing_kept_apart_from_a_member():
    rows = [row("a", 0, 600), row("b", 660, 30), row("c", 700, 600)]
    assert len(join.linked(rows, 1800, set())[0]) == 3
    assert [[r["key"] for r in line] for line in join.linked(rows, 1800, {frozenset("bc")})] == [["a", "b"]]


def test_a_recording_in_between_does_not_break_the_line():
    line = join.linked([row("a", 0, 60), row("x", 70, 10, name="점심"), row("b", 100, 60)], 1800, set())
    assert [[r["key"] for r in one] for one in line] == [["a", "b"]]


def test_a_joined_meeting_is_measured_by_its_last_recording():
    mids = [seed(f"{n}_261229_{NAMES[n]}", MINUTES[n]) for n in NAMES]
    joined = join.make(mids[:2], launch=False)
    rows = {r["mid"]: r for r in join.heads()}
    assert set(rows) == {joined, mids[2]}               # 합쳐진 나뉜 것은 없다
    assert (rows[joined]["key"], rows[joined]["length"]) == ("261229_130900", 82 * 60)
    assert [[r["mid"] for r in line] for line in join.offers()] == [[joined, mids[2]]]


def test_kept_apart_pairs_stay_apart_after_they_become_text(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    keys = [r["key"] for r in join.offers()[0]]
    assert keys == ["261229_130900", "261229_140300"]
    join.keep_apart(keys)
    assert join.offers() == []
    app.text(a), app.text(b)
    assert [r["key"] for r in join.heads()] == keys[::-1] and join.offers() == []
    join.keep_apart(keys, off=True)
    assert len(join.offers()) == 1


def test_keeping_three_apart_does_not_link_around_the_middle():
    for name, at in (("팀회의1", "130000"), ("팀회의2", "131100"), ("팀회의3", "131500")):
        seed(f"{name}_261229_{at}", 3 if name == "팀회의2" else 10)
    join.keep_apart([r["key"] for r in join.offers()[0]])
    assert join.offers() == []


def test_a_broken_apart_file_is_read_as_empty():
    os.makedirs(meetings.MEETINGS_DIR)
    with open(os.path.join(meetings.MEETINGS_DIR, join.APART_NAME), "w") as f:
        f.write('{"pairs": 3}')
    assert join.kept() == set()
    join.keep_apart(["261229_130900", "261229_140300"])
    join._sweep()
    assert len(join.kept()) == 1


def test_off_offers_nothing():
    seed("팀회의1_261229_130900", 47), seed("팀회의2_261229_140300", 35)
    assert len(join.offers()) == 1
    put("meetings.join_gap", "off")
    assert join.offers() == []
    put("meetings.join_gap", "10")
    assert len(join.offers()) == 1


def put(key, value):
    c = tracker.connect()
    try:
        defaults.put(c, key, value)
        c.commit()
    finally:
        c.close()


def test_the_list_offers_only_recent_uploads():
    seed("팀회의1_261229_130900", 47), seed("팀회의2_261229_140300", 35)
    for i, m in enumerate(meetings.list_meetings()):
        os.rename(path(m["id"]), path(f"20200101-00000{i}"))
    assert join.offers(days=7) == [] and len(join.offers()) == 1


def test_a_late_text_makes_the_length_known_again():
    mid = seed("팀회의1_261229_130900", 10)
    assert join.heads()[0]["length"] == 600
    with open(path(mid, "raw.txt"), "a", encoding="utf-8") as f:
        f.write("20:00\n더\n")
    assert join.heads()[0]["length"] == 1200


def test_undoing_stops_the_offer_and_redoing_lifts_it():
    mids = [seed("팀회의1_261229_130900", 47), seed("팀회의2_261229_140300", 35)]
    joined = join.make(mids, launch=False)
    join.undo(joined)
    assert join.offers() == [] and len(join.kept()) == 1
    join.redo(joined)
    assert join.kept() == set()


# ── 하나로 받기 ─────────────────────────────────────────────────────────

def path(mid, *name):
    return os.path.join(meetings.MEETINGS_DIR, mid, *name)


class App:
    """폰 앱이 보낸 녹음과 수거기가 올린 글."""

    def __init__(self):
        self.launched = []

    def send(self, name, kind="meeting", state="queued"):
        data = name.encode()
        rec = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": f"{name}.m4a", "title": name,
                          "kind": kind, "src": "voice", "at": f"261229_{NAMES[name]}"}, "phone-1")
        if state != "receiving":
            apprec.part(rec["id"], 0, data)
            apprec.update(rec["id"], secs=MINUTES[name] * 60.0)
        return rec["id"]

    def text(self, rid):
        n = MINUTES[apprec.load(rid)["title"]]
        assert recdoor.handle_text(rid, {"text": [f"00:00\n첫 말\n{n:02d}:00\n끝 말\n"]})[0] == 302
        return apprec.load(rid)["doc"].partition("/")[2]

    def fail(self, rid, why="repeat"):
        """수거기가 다른 프로세스에서 적는다 — 콘솔은 모른다."""
        assert apprec.update_if(rid, ("queued", "text"), state="failed", why=why)

    def tick(self, now=None):
        for gid in join.due(time.time() if now is None else now):
            join.settle(gid)
        for mid in join.owing():
            join.pay(mid)

    def age(self, *rids, by=apprec.WAIT_S + 60):
        for rid in rids:
            rec = apprec.load(rid)
            apprec._save(rec, rec["updated"] - by)


@pytest.fixture
def app(monkeypatch):
    a = App()

    def launch(mid):
        a.launched.append(mid)
        meetings._record_run(mid, (f"run-{len(a.launched)}", 0, ""))
    a.launch = launch
    monkeypatch.setattr(meetings, "launch", launch)
    monkeypatch.setattr(memos, "launch", lambda mid: a.launched.append("memo"))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {f"run-{i}" for i in range(99)})
    monkeypatch.setattr(recdoor, "wake", lambda: None)
    return a


def shown():
    return {m["id"] for m in meetings.shown_meetings()}


def word(mid):
    return meetings._state(meetings.load_meta(mid), "", False)


def left(mid):
    return [(r["name"], r["state"]) for r in join.leftover(mid)]


def tidied(mid):
    with open(path(mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 요약\n")
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료"})


def test_grouped_recordings_become_one_meeting_with_one_tidy(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    parts = [app.text(a), app.text(b)]
    assert len(meetings.list_meetings()) == 3
    (joined,) = shown()
    assert [p["mid"] for p in join.load(joined)["parts"]] == parts and app.launched == [joined]
    assert "wait" not in meetings.load_meta(joined)
    assert join.settle(gid) == joined and join.due(time.time()) == [] and app.launched == [joined]
    assert left(joined) == [] and recdoor.item(apprec.load(a))["url"] == f"/meetings/{joined}"


def test_the_first_waits_without_a_tidy(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    assert app.launched == [] and join.waiting(mid) and left(mid) == []
    assert (word(mid)["key"], word(mid)["word"]) == ("wait", "나머지 녹음을 기다린다")
    code, html = meetings.render_detail_page(mid, "tok")
    assert code == 200 and "나머지 녹음을 기다린다" in html and "정리 중" not in html
    app.tick()
    assert app.launched == []


def test_both_texts_arriving_at_once_join_once(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    start = threading.Barrier(4)

    def run(fn, *args):
        start.wait()
        fn(*args)
    crowd = [threading.Thread(target=run, args=args) for args in ((app.text, a), (app.text, b), (join.settle, gid), (app.tick,))]
    [t.start() for t in crowd], [t.join(30) for t in crowd]
    (joined,) = shown()
    assert app.launched == [joined] and len(join.load(joined)["parts"]) == 2


def test_everyone_finishing_a_ready_group_at_once_launches_once(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    with monkeypatch.context() as m:
        m.setattr(recdoor, "_settle", lambda gid: None)         # 글만 되고 콘솔이 다시 떴다
        app.text(a), app.text(b)
    monkeypatch.setattr(meetings, "launch", lambda mid: (time.sleep(0.05), app.launch(mid)))
    start, got = threading.Barrier(6), []

    def run(force):
        start.wait()
        got.append(join.settle(gid, force=force))
    crowd = [threading.Thread(target=run, args=(i % 2 == 0,)) for i in range(6)]
    [t.start() for t in crowd], [t.join(30) for t in crowd]
    (joined,) = shown()
    assert got == [joined] * 6 and app.launched == [joined]


def test_one_failed_leaves_an_ordinary_meeting_that_says_so(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    app.fail(b)
    app.tick()
    app.tick()
    assert app.launched == [mid] and shown() == {mid} and word(mid)["key"] == "run"
    (gone,) = join.leftover(mid)
    assert gone == {"rid": b, "name": "팀회의2", "at": "261229_140300", "state": "failed", "why": "repeat", "mid": ""}


def test_retrying_the_failed_one_offers_to_add(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    app.fail(b)
    app.tick()
    recdoor.handle_again(b)
    assert left(mid) == [("팀회의2", "wait")]
    late = app.text(b)
    app.tick()
    assert app.launched == [mid, late] and shown() == {mid, late}           # 저절로 더하지 않는다
    assert [(r["state"], r["mid"]) for r in join.leftover(mid)] == [("late", late)]
    joined = join.make([mid, late])
    assert left(joined) == [] and app.launched == [mid, late, joined]


def test_a_late_one_kept_apart_is_not_offered_again(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    app.fail(b)
    app.tick()
    join.keep_apart(["261229_130900", "261229_140300"])
    assert left(mid) == []


def test_undoing_a_grouped_one_tidies_each_once_and_leaves_no_line(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    parts = [app.text(a), app.text(b)]
    (joined,) = shown()
    join.undo(joined)
    app.tick()
    assert app.launched == [joined, *parts] and [left(m) for m in parts] == [[], []] and join.offers() == []


def test_the_tick_does_not_launch_what_an_undo_is_launching(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    parts = [app.text(a), app.text(b)]
    (joined,) = shown()
    real = join._launch
    monkeypatch.setattr(join, "_launch", lambda mid: (app.tick(), real(mid)))
    join.undo(joined)
    assert app.launched == [joined, *parts]


def test_undoing_leaves_a_part_whose_tidy_is_on_its_way(app):
    mids = [seed("팀회의1_261229_130900", 47), seed("팀회의2_261229_140300", 35)]
    joined = join.make(mids, launch=False)
    meetings._write_meta(mids[0], {**meetings.load_meta(mids[0]), "wait": int(time.time())})      # 띄우러 갔고 아직 안 적혔다
    join.undo(joined)
    assert app.launched == [mids[1]]


def test_deleting_a_waiting_recording_ends_the_wait(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    recdoor.handle_delete(b)
    assert app.launched == [mid] and shown() == {mid} and left(mid) == []


def test_giving_up_a_half_sent_recording_ends_the_wait(app):
    a, b = app.send("팀회의1"), app.send("팀회의2", state="receiving")
    apprec.group([a, b])
    mid = app.text(a)
    assert app.launched == []
    assert recdoor.Door.call("drop", {"id": b}, {}, "phone-1") == (200, {})
    assert app.launched == [mid]


def test_turning_one_into_a_memo_takes_it_out(app):
    a, b, c = (app.send(n) for n in NAMES)
    apprec.group([a, b, c])
    recdoor.Door.call("kind", {"id": c, "kind": "memo"}, {}, "phone-1")
    assert not apprec.load(c).get("join")
    app.text(a), app.text(b)
    (joined,) = shown()
    assert app.launched == [joined] and left(joined) == []


@pytest.mark.parametrize("by_doc", [False, True])
def test_a_waiting_meeting_can_become_a_memo(app, by_doc):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    mid = app.text(a)
    code, item = recdoor.Door.call("kind", {"id": f"meetings/{mid}" if by_doc else a, "kind": "memo"}, {}, "phone-1")
    assert (code, item["kind"]) == (200, "memo") and [r["id"] for r in apprec.grouped(gid)] == [b]
    other = app.text(b)
    assert app.launched == ["memo", other] and shown() == {other}


def test_the_tick_does_not_tidy_a_meeting_that_is_becoming_a_memo(app, monkeypatch):
    """메모를 띄우고 앞의 회의록을 지우기까지 — 녹음은 이미 묶음에서 빠졌다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    monkeypatch.setattr(memos, "launch", lambda _mid: (app.tick(), app.launched.append("memo")))
    recdoor.convert(f"meetings/{mid}", "memo")
    assert app.launched == ["memo"] and meetings.load_meta(mid) is None


def test_a_meeting_being_tidied_by_now_is_not_turned_into_a_memo(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    mid, real = app.text(a), join.locked

    def locked():
        monkeypatch.setattr(join, "locked", real)
        join.settle(gid, force=True)            # 바꾸기가 메타를 읽은 뒤, 잠금을 얻기 전에 정리가 떴다
        return real()
    monkeypatch.setattr(join, "locked", locked)
    assert recdoor.Door.call("kind", {"id": a, "kind": "memo"}, {}, "phone-1")[0] == 409
    assert app.launched == [mid] and shown() == {mid}


def test_a_meeting_deleted_while_waiting_counts_as_gone(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    meetings.handle_delete(app.text(a))
    mid = app.text(b)
    assert app.launched == [mid] and shown() == {mid} and left(mid) == []


def test_six_hours_without_progress_ends_the_wait(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    apprec.update_if(b, ("queued",), state="text", tries=1)
    until = apprec.waiting_until([apprec.load(a), apprec.load(b)])
    assert until == max(apprec.load(r)["updated"] for r in (a, b)) + 6 * 3600
    assert join.due(until - 1) == [] and len(join.due(until)) == 1
    app.age(a, b)
    assert len(join.due(time.time())) == 1
    assert apprec.touch(b)                      # 전사가 나아가고 있다
    app.tick()
    assert app.launched == []
    app.age(b)
    app.tick()
    assert app.launched == [mid] and left(mid) == [("팀회의2", "wait")]
    late = app.text(b)
    assert app.launched == [mid, late] and left(mid) == [("팀회의2", "late")]


def test_nothing_here_yet_keeps_the_group(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    app.fail(a), app.fail(b)
    app.age(a, b)
    assert join.due(time.time()) == [] and join.settle(gid, force=True) == ""
    recdoor.handle_again(a), recdoor.handle_again(b)
    app.text(a), app.text(b)
    assert app.launched == list(shown()) and len(app.launched) == 1


def test_finishing_by_hand_uses_what_is_here(app):
    a, b, c = (app.send(n) for n in NAMES)
    gid = apprec.group([a, b, c])
    app.text(a), app.text(b)
    assert app.launched == []
    joined = join.settle(gid, force=True)
    assert app.launched == [joined] and shown() == {joined} and left(joined) == [("팀회의3", "wait")]
    late = app.text(c)
    assert app.launched == [joined, late] and left(joined) == [("팀회의3", "late")]


def test_a_text_that_lands_while_finishing_by_hand_is_still_tidied(app, monkeypatch):
    """「지금 있는 것만으로」가 묶음을 읽은 바로 뒤에 둘째 글이 됐다 — 그 회의록은 정리를 미룬 채 태어났고 묶음은 이미 끝났다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    first, real, second = app.text(a), apprec.close_group, []

    def close(rids):
        monkeypatch.setattr(apprec, "close_group", real)
        with monkeypatch.context() as m:
            m.setattr(recdoor, "_settle", lambda gid: None)     # 그 요청의 `settle` 은 잠금에서 기다린다
            second.append(app.text(b))
        real(rids)
    monkeypatch.setattr(apprec, "close_group", close)
    assert join.settle(gid, force=True) == first
    recdoor._settle(gid)
    app.tick()
    assert app.launched == [first, second[0]] and left(first) == [("팀회의2", "late")]


def test_grouping_after_the_first_became_text_still_joins(app):
    a = app.send("팀회의1")
    first = app.text(a)
    b = app.send("팀회의2")
    gid = join.receive([a, b])
    assert word(first)["key"] == "run" and not join.waiting(first)          # 정리하던 것은 그대로 둔다
    assert join.group_of(first)[0] == gid
    app.text(b)
    (joined,) = shown()
    assert app.launched == [first, joined]
    tidied(first)
    assert pickroute.tidied(first, {}) == (200, {"ok": True, "told": False})
    join.undo(joined)
    assert app.launched[:2] == [first, joined] and app.launched[2:] == [apprec.load(b)["doc"].partition("/")[2]]


def test_grouping_two_that_are_already_text_joins_at_once(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    mids = [app.text(a), app.text(b)]
    join.receive([a, b])
    (joined,) = shown()
    assert app.launched == [*mids, joined]


def test_a_third_goes_into_the_group_that_is_there(app):
    a, b, c = (app.send(n) for n in NAMES)
    gid = apprec.group([a, b])
    assert offered() == [["팀회의1", "팀회의2", "팀회의3"]]                 # 셋째는 저절로 안 들고 다시 권한다
    assert apprec.group([b, c]) == gid and len(apprec.grouped(gid)) == 3 and join.offers() == []
    for rid in (a, b, c):
        app.text(rid)
    (joined,) = shown()
    assert len(join.load(joined)["parts"]) == 3 and app.launched == [joined]


def test_a_third_grouped_after_the_join_waits_for_the_running_tidy(app):
    a, b, c = (app.send(n) for n in NAMES)
    apprec.group([a, b])
    app.text(a), app.text(b)
    (joined,) = shown()
    join.receive([b, c])
    third = app.text(c)
    app.tick()
    assert app.launched == [joined] and join.waiting(third)                 # 도는 정리가 옛 글로 쓴 요약을 덮는다
    tidied(joined)
    app.tick()
    app.tick()
    assert app.launched == [joined, joined] and shown() == {joined} and len(join.load(joined)["parts"]) == 3


def test_a_restart_between_text_and_join_is_picked_up_by_the_tick(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    with monkeypatch.context() as m:
        m.setattr(recdoor, "_settle", lambda gid: None)
        app.text(a), app.text(b)
    assert app.launched == [] and len(shown()) == 2
    app.tick()
    (joined,) = shown()
    assert app.launched == [joined]


@pytest.mark.parametrize("where", ["close_group", "_claim"])
def test_a_restart_after_the_join_still_tidies_it_once(app, monkeypatch, where):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])

    def die(*args):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(apprec if where == "close_group" else join, where, die)
        app.text(a)
        with pytest.raises(KeyboardInterrupt):
            app.text(b)
    (joined,) = shown()
    assert app.launched == []
    app.tick()
    app.tick()
    assert app.launched == [joined] and shown() == {joined}


def test_a_console_that_died_on_the_way_to_launch_is_made_up_later(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    with monkeypatch.context() as m:
        m.setattr(join, "_launch", lambda mid: None)
        app.text(a), app.text(b)
    (joined,) = shown()
    app.tick()
    assert app.launched == []                   # 막 띄우러 갔을 수 있다
    meetings._write_meta(joined, {**meetings.load_meta(joined), "wait": int(time.time()) - join.LAUNCH_LOST_S - 1})
    app.tick()
    app.tick()
    assert app.launched == [joined]


def test_a_text_saved_before_the_console_died_waits_like_the_others(app, monkeypatch):
    """글은 만들었는데 `done` 을 못 적고 죽었다 — 그 사이에 묶었으면 다시 올린 글이 정리를 띄우지 않는다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    real = apprec._save
    with monkeypatch.context() as m:
        m.setattr(apprec, "_save", lambda rec, now=None: (_ for _ in ()).throw(OSError(5, "x")) if rec["state"] == "done" else real(rec, now))
        assert recdoor.handle_text(a, {"text": ["00:00\n말\n47:00\n끝\n"]})[0] == 500
    apprec.group([a, b])
    mid = app.text(a)
    assert app.launched == [] and join.waiting(mid)
    app.text(b)
    assert app.launched == list(shown())


def test_receiving_separately_after_grouping_tidies_what_is_here(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    mid = app.text(a)
    join.release(gid)
    join.release(gid)
    assert app.launched == [mid] and apprec.grouped(gid) == [] and word(mid)["key"] == "run"
    other = app.text(b)
    app.tick()
    assert app.launched == [mid, other] and left(mid) == []


def test_release_and_finish_at_once_launch_each_text_once(app, monkeypatch):
    monkeypatch.setattr(meetings, "launch", lambda mid: (time.sleep(0.02), app.launch(mid)))
    for _ in range(8):
        a, b = app.send("팀회의1"), app.send("팀회의2")
        gid = apprec.group([a, b])
        app.text(a)
        start = threading.Barrier(4)

        def run(fn, *args):
            start.wait()
            fn(*args)
        crowd = [threading.Thread(target=run, args=args) for args in ((app.text, b), (join.release, gid), (app.tick,), (app.tick,))]
        [t.start() for t in crowd], [t.join(30) for t in crowd]
        app.tick()
        assert sorted(app.launched) == sorted(set(app.launched)) and shown() == set(app.launched)
        assert not any(meetings.load_meta(m).get("wait") for m in shown())
        for mid in shown():
            meetings.handle_delete(mid)
        for rid in (a, b):
            apprec._remove(rid)
        app.launched.clear()


def die(*_args):
    raise KeyboardInterrupt


def lost(mid):
    """띄우러 간 콘솔이 죽은 지 오래다."""
    assert type(meetings.load_meta(mid)["wait"]) is int
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": int(time.time()) - join.LAUNCH_LOST_S - 1})


@pytest.mark.parametrize("where", ["_claim", "_launch"])
def test_a_release_cut_short_is_made_up_by_the_tick(app, monkeypatch, where):
    """묶음 열쇠는 이미 없어 묶음으로는 이 회의록을 못 찾는다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    mid = app.text(a)
    with monkeypatch.context() as m:
        m.setattr(join, where, die)
        with pytest.raises(KeyboardInterrupt):
            join.release(gid)
    assert app.launched == [] and apprec.grouped(gid) == []
    if where == "_launch":
        app.tick()
        assert app.launched == []               # 막 띄우러 갔을 수 있다
        lost(mid)
    app.tick(time.time() + 7 * 3600)
    app.tick(time.time() + 7 * 3600)
    assert app.launched == [mid] and "wait" not in meetings.load_meta(mid)


def test_an_open_group_keeps_its_meeting_from_that_road(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid = app.text(a)
    assert join.owing() == []
    join.pay(mid)                               # 판정한 뒤에 묶였어도 콘솔이 잠금 안에서 다시 잰다
    lost_at = int(time.time()) - join.LAUNCH_LOST_S - 1
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": lost_at})
    assert join.owing() == []
    join.pay(mid)
    assert app.launched == [] and meetings.load_meta(mid)["wait"] == lost_at


def test_a_joined_one_waiting_for_a_third_is_not_paid_yet(app, monkeypatch):
    """합친 회의록의 정리를 못 띄운 채 셋째를 더 묶었다 — 셋째까지 오면 그때 한 번 띄운다."""
    a, b, c = (app.send(n) for n in NAMES)
    apprec.group([a, b])
    with monkeypatch.context() as m:
        m.setattr(join, "_launch", lambda mid: None)
        app.text(a), app.text(b)
    (joined,) = shown()
    lost(joined)
    assert join.owing() == [joined]
    apprec.group([b, c])
    assert join.owing() == []
    join.pay(joined)
    assert app.launched == []


@pytest.mark.parametrize("released", [False, True])
def test_a_text_not_yet_marked_done_is_left_to_its_own_request(app, monkeypatch, released):
    """회의록은 섰는데 녹음은 아직 `done` 이 아니다 — 묶음에서 이 회의록이 안 보여도 임자가 있다. 수거기가 다시 올리면 그때 정해진다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid, real = apprec.group([a, b]), apprec._save
    with monkeypatch.context() as m:
        m.setattr(apprec, "_save", lambda rec, now=None: (_ for _ in ()).throw(OSError(5, "x")) if rec["state"] == "done" else real(rec, now))
        assert recdoor.handle_text(a, {"text": ["00:00\n말\n47:00\n끝\n"]})[0] == 500
    (mid,) = shown()
    if released:
        join.release(gid)
    app.tick()
    join.pay(mid)
    assert app.launched == [] and meetings.load_meta(mid)["wait"] is True
    monkeypatch.setattr(meetings, "launch", lambda m: (app.tick(), app.launch(m)))      # 띄우러 간 사이에 5분 일이 돈다
    app.text(a)
    app.tick()
    assert app.launched == ([mid] if released else [])
    app.text(b)
    app.tick()
    assert len(app.launched) == len(shown()) and set(app.launched) == shown()


def test_what_is_hidden_is_not_paid(app, monkeypatch):
    """나뉜 회의록은 `wait` 를 단 채 합쳐지고, 되돌린 합친 회의록에도 남을 수 있다."""
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    parts = [app.text(a), app.text(b)]
    (joined,) = shown()
    assert all(meetings.load_meta(m)["wait"] is True for m in parts)
    assert join.owing() == []
    [join.pay(m) for m in parts]
    join.undo(joined)
    meetings._write_meta(joined, {**meetings.load_meta(joined), "wait": True})
    app.tick()
    join.pay(joined)
    assert app.launched == [joined, *parts]


def test_ticks_at_once_pay_once(app, monkeypatch):
    mid = seed("팀회의1_261229_130900", 47)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": True})
    monkeypatch.setattr(meetings, "launch", lambda m: (time.sleep(0.05), app.launch(m)))
    start = threading.Barrier(6)

    def run(fn, *args):
        start.wait()
        fn(*args)
    crowd = [threading.Thread(target=run, args=args) for args in [(join.pay, mid)] * 4 + [(meetings.handle_rerun, mid)] * 2]
    [t.start() for t in crowd], [t.join(30) for t in crowd]
    app.tick()
    assert set(app.launched) == {mid} and len(app.launched) <= 2       # 재정리는 사람이 누른 만큼이다


# ── 못 합칠 때 ───────────────────────────────────────────────────────────

def test_too_long_to_join_is_tidied_one_by_one(app, monkeypatch):
    monkeypatch.setattr(join, "MAX_SECS", 3600)
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mids = [app.text(a), app.text(b)]
    app.tick()
    assert app.launched == mids and shown() == set(mids)


def test_a_draft_being_written_is_waited_for(app, monkeypatch):
    a = app.send("팀회의1")
    first = app.text(a)
    b = app.send("팀회의2")
    gid = join.receive([a, b])
    writing = [first]
    monkeypatch.setattr(reply, "running", lambda mid: mid in writing)
    second = app.text(b)
    app.tick()
    assert app.launched == [first] and shown() == {first, second} and join.waiting(second)
    with pytest.raises(join.Refused) as e:
        join.settle(gid, force=True)
    assert e.value.soon
    writing.clear()
    app.tick()
    assert len(shown()) == 1 and app.launched == [first, *shown()]


def test_a_reason_that_never_clears_is_waited_for_six_hours_only(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    monkeypatch.setattr(join, "_carry", lambda *a: (_ for _ in ()).throw(OSError(13, "x")))
    mids = [app.text(a), app.text(b)]
    app.age(a, b, by=apprec.WAIT_S - 60)
    app.tick()
    assert app.launched == [] and all(map(join.waiting, mids))
    app.age(a, b, by=3 * 86400)
    with pytest.raises(join.Refused):           # 사람에게는 까닭을 말한다
        join.settle(gid, force=True)
    app.tick()
    app.tick()
    assert app.launched == mids and shown() == set(mids) and not any(map(join.waiting, mids))
    assert meetings.handle_rerun(mids[0])[0] == 302


def test_a_launch_on_its_way_is_not_doubled_by_hand(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    mid, codes = app.text(a), []
    real = join._launch
    monkeypatch.setattr(join, "_launch", lambda m: (codes.append(meetings.handle_rerun(m)[0]), real(m)))
    join.release(gid)
    assert codes == [409] and app.launched == [mid]
    assert meetings.handle_rerun(mid)[0] == 302 and app.launched == [mid, mid]
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": int(time.time())})
    lost(mid)
    assert meetings.handle_rerun(mid)[0] == 302 and len(app.launched) == 3


def test_an_unexpected_failure_is_retried_until_the_wait_is_over(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    gid = apprec.group([a, b])
    monkeypatch.setattr(join, "_create", lambda *a: (_ for _ in ()).throw(OSError(28, "x")))
    mids = [app.text(a), app.text(b)]
    with pytest.raises(OSError):
        join.settle(gid)
    assert app.launched == [] and len(join.due(time.time())) == 1
    app.age(a, b)
    app.tick()
    assert app.launched == mids


def test_a_meeting_waiting_for_others_is_not_joined_or_retidied_by_hand(app):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    mid, other = app.text(a), seed("팀회의9_261229_120000", 5)
    with pytest.raises(join.Refused) as e:
        join.make([mid, other])
    assert (e.value.code, e.value.soon) == (409, True) and "기다린다" in e.value.why
    assert meetings.handle_rerun(mid)[0] == 409 and app.launched == []


# ── 저장소 ──────────────────────────────────────────────────────────────

def test_a_group_takes_only_meetings_that_are_there(app):
    a, memo = app.send("팀회의1"), app.send("팀회의2", kind="memo")
    for rids, code in (([a, memo], 409), ([a, "f" * 32], 404), ([a, "../x"], 404), ([a], 400), ([a, a], 400), ([], 400)):
        with pytest.raises(apprec.Refused) as e:
            apprec.group(rids)
        assert e.value.code == code, rids
    assert not apprec.load(a).get("join")


def test_two_groups_met_by_one_press_become_one(app, monkeypatch):
    monkeypatch.setitem(NAMES, "팀회의4", "150000"), monkeypatch.setitem(MINUTES, "팀회의4", 5)
    a, b, c, d = (app.send(n) for n in NAMES)
    one, two = apprec.group([a, b]), apprec.group([c, d])
    assert apprec.group([b, c]) == one and one != two
    assert len(apprec.grouped(one)) == 4 and apprec.grouped(two) == []


def test_measuring_happens_outside_the_lock(app, monkeypatch):
    a, b = app.send("팀회의1"), app.send("팀회의2")
    apprec.group([a, b])
    seen = []
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a, **k: seen.append(join._depth))
    app.text(a), app.text(b)
    assert seen and set(seen) == {0}


def test_the_tidy_notice_counts_what_is_missing(app, monkeypatch):
    got = []
    monkeypatch.setattr(pickroute.notify, "emit_detail", lambda kind, title, **kw: got.append((title, kw.get("body", ""))) or (True, ""))
    a, b, c = (app.send(n) for n in NAMES)
    gid = apprec.group([a, b, c])
    app.text(a), app.text(b)
    app.fail(c)
    joined = join.settle(gid)
    tidied(joined)
    assert pickroute.tidied(joined, {})[0] == 200
    assert got[0][0].endswith(" · 녹음 2개 · 녹음 1개는 글로 못 옮겼다")


def test_the_apart_file_is_plain(app):
    join.keep_apart(["261229_140300", "261229_130900"])
    with open(os.path.join(meetings.MEETINGS_DIR, ".join-no.json"), encoding="utf-8") as f:
        assert json.load(f) == {"v": 1, "pairs": [["261229_130900", "261229_140300"]]}
