"""찍은 사진이 어느 회의록의 것인가(`photofit.py`, 이슈 #20792 설계서 3.2·3.3 절). 회의록과 묶음을 실제로 세워 잰다. 회의는 모두 지어낸
것이고 시각은 어제에서 센다."""
import hashlib
import json
import os
import shutil
import struct
import threading
import time

import pytest

import apprec
import defaults
import join
import joinfile
import meetings
import memos
import photo_page
import photofit
import photos
import recdoor
import reply
import tracker

T = int(time.time()) // 3600 * 3600 - 86400         # 첫 녹음을 켠 때
P, P2, P3 = "a" * 32, "b" * 32, "c" * 32
H = lambda at, mins, **k: {"mid": "m", "rid": "", "kind": "voice", "gid": "", "at": at, "end": at + mins * 60, "length": mins * 60, **k}  # noqa: E731


# ── 판정 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("shot, want", [
    (-601, ""), (-600, "ask"), (0, "ask"), (599, "ask"), (600, "sure"), (3000, "sure"),
    (3600 + 1800, "sure"), (3600 + 1801, "")])
def test_judge_edges(shot, want):
    sure, ask = photofit.judge(T + shot, [H(T, 60)], 1800)
    assert ("sure" if sure else "ask" if ask else "") == want


def test_judge_never_puts_one_in_both():
    for shot in range(-700, 3000, 50):
        sure, ask = photofit.judge(T + shot, [H(T, 1)], 900)
        assert not (sure and ask)


def test_back_to_back_meetings_ask():      # 앞 회의가 끝나고 4분 뒤, 다음 녹음을 켜고 2분 만에
    sure, ask = photofit.judge(T + 3600 + 240, [H(T, 60, mid="a"), H(T + 3600 + 120, 40, mid="b")], 1800)
    assert [h["mid"] for h in sure] == ["a"] and [h["mid"] for h in ask] == ["b"]


# ── 회의록과 묶음을 세운다 ──────────────────────────────────────────────────

def clock(at):
    return time.strftime("%y%m%d_%H%M%S", time.localtime(at))


def words(minutes):
    return f"00:00\n첫 말\n{minutes // 60}:{minutes % 60:02d}:00\n끝 말\n"


def seed(at, minutes=60, name="회의", source="audio"):
    return meetings.create_meeting(words(minutes), name, source, orig_name=f"{name}_{clock(at)}.m4a")


def upload(at, minutes=60, name="회의"):
    code, _html, loc = meetings.handle_upload({"text": [words(minutes)], "orig_name": [f"{name}_{clock(at)}.m4a"], "source": ["audio"]})
    assert code == 302
    return loc.rpartition("/")[2]


def record(at, minutes=60, kind="meeting", src="voice"):
    """폰이 보낸 녹음 — 아직 글이 아니다. `minutes` 가 0 이면 길이를 못 잰 것이다."""
    data = f"{at}{kind}".encode()
    rec = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": f"회의 {at}.m4a", "title": f"회의 {at}",
                      "kind": kind, "src": src, "at": clock(at)}, "phone-1")
    apprec.part(rec["id"], 0, data)
    if minutes:
        apprec.update(rec["id"], secs=minutes * 60.0)
    return rec["id"]


def text(rid, minutes=60):
    assert recdoor.handle_text(rid, {"text": [words(minutes)]})[0] == 302
    return apprec.load(rid)["doc"].partition("/")[2]


def tidied(mid, mod=meetings):
    """정리가 끝났다 — 도는 중이면 종류를 바꾸거나 합친 것끼리 합칠 수 없다."""
    mod._write_meta(mid, {**mod.load_meta(mid), "status": "완료"})
    return mid


def shoot(at, pid=P, want="meeting", to=""):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 30, 40, 1) + b"\x01\x11\x00"
    data = b"\xff\xd8\xff\xfe\x00\x02" + sof + b"\xff\xd9"
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at))
    photos.new(pid, {"at": when, "want": want, "to": to, "shots": [{"n": 1, "at": when, "size": len(data)}]}, phone=1)
    photos.part(pid, 1, 0, data)
    return pid


def home(pid=P):
    return photofit.home(photos.load(pid))


def ids(recs):
    return [r["id"] for r in recs]


def put(key, value):
    c = tracker.connect()
    try:
        defaults.put(c, key, value)
        c.commit()
    finally:
        c.close()


def refused(code, fn, *args):
    with pytest.raises(photos.Refused) as e:
        fn(*args)
    assert e.value.code == code


def break_record(mid):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, joinfile.NAME), "w") as f:
        f.write("{")


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    """`[(회의록, 띄운 순간에 묶음 P 가 보인 자리)]` — 정리보다 먼저 붙었나를 잰다."""
    got = []

    def launch(mid):
        got.append((mid, home() if photos.load(P) else None))
        meetings._record_run(mid, (f"run-{len(got)}", 0, ""))
    monkeypatch.setattr(meetings, "launch", launch)
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    monkeypatch.setattr(recdoor, "wake", lambda: None)
    return got


@pytest.fixture
def two():
    """이어진 두 회의록 — 앞은 60분, 5분 쉬고 뒤가 60분."""
    return [seed(T, name="앞회의"), seed(T + 3900, name="뒤회의")]


# ── 붙이기 ──────────────────────────────────────────────────────────────

def test_one_sure_meeting_joins():
    mid = seed(T)
    now = time.time()
    rec = photofit.settle(shoot(T + 1800), now)
    assert (rec["act"], rec["to"], rec["until"]) == ("join", mid, int(now + 2 * 86400))
    assert ids(photofit.on(mid)) == [P] and "act" not in photos.load(P)
    assert photofit.settle(P)["act"] == "" and photofit.settle(P2) is None


def test_a_photo_in_the_first_ten_minutes_asks():
    mid = seed(T)
    assert photofit.settle(shoot(T + 300))["act"] == "ask" and home() == ""
    assert ids(photofit.asking(mid)) == [P] and photofit.on(mid) == []


def test_auto_off_asks():
    mid = seed(T)
    put("photos.auto", "ask")
    assert photofit.settle(shoot(T + 1800))["act"] == "ask"
    assert ids(photofit.asking(mid)) == [P]


def test_near_follows_the_setting():
    seed(T)
    shoot(T + 3600 + 40 * 60)
    assert photofit.settle(P)["act"] == "none"
    put("photos.near", "60")
    assert photofit.settle(P)["act"] == "join"


def test_call_recording_is_not_a_meeting():
    seed(T, name="통화 이서연")
    record(T, src="call")
    assert photofit.settle(shoot(T + 1800))["act"] == "none"


def test_unknown_start_is_not_a_candidate():
    meetings.create_meeting(words(60), "붙여넣은 글", "paste")
    assert photofit.settle(shoot(time.time() - 60))["act"] == "none"


def test_verdict_names_the_recording_it_waits_for():
    rid = record(T)
    got = photofit.verdict(photos.load(shoot(T + 1800)))
    assert got == {"act": "wait", "mids": [], "rid": rid, "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(T)), "sure": True}


def test_a_recording_with_no_length_ended_when_it_came():
    apprec.update(record(T, minutes=0), created=T + 7200.0)
    shoot(T + 7200 + 1800), shoot(T + 7200 + 1801, P2)
    assert [photofit.settle(p)["act"] for p in (P, P2)] == ["wait", "none"]


# ── 회의록이 서는 길마다, 정리가 뜨기 앞에 붙는다 ────────────────────────────

def test_recording_not_yet_text_waits_then_joins(launched):
    rid = record(T)
    assert photofit.settle(shoot(T + 1800))["act"] == "wait" and home() == ""
    mid = text(rid)
    assert launched == [(mid, mid)]


def test_upload_joins_before_the_tidy(launched):
    photofit.settle(shoot(T + 1800))
    mid = upload(T)
    assert launched == [(mid, mid)]


def test_memo_to_meeting_joins_before_the_tidy(launched):
    rid = record(T, kind="memo")
    tidied(text(rid), memos)
    assert photofit.settle(shoot(T + 1800))["act"] == "none"
    doc = recdoor.convert(apprec.load(rid)["doc"], "meeting")
    mid = doc.partition("/")[2]
    assert launched == [(mid, mid)]


def test_two_matches_that_get_joined_attach_without_asking(two, launched):
    assert photofit.settle(shoot(T + 3900 + 900))["act"] == "ask"
    joined = join.make(two)
    assert launched == [(joined, joined)] and photofit.asking(joined) == []


def test_received_as_one_waits_for_the_joined_one(launched):
    a, b = record(T), record(T + 3900)
    apprec.group([a, b])
    part = text(a)
    got = photofit.settle(shoot(T + 1800))
    assert got["act"] == "wait" and photofit.verdict(photos.load(P))["mids"] == [part]
    text(b)
    (joined,) = [m["id"] for m in meetings.shown_meetings()]
    assert launched == [(joined, joined)]


def test_released_group_joins_before_the_tidy(launched):
    a, b = record(T), record(T + 9000)
    gid = apprec.group([a, b])
    mid = text(a)
    assert photofit.settle(shoot(T + 1800))["act"] == "wait"
    join.release(gid)
    assert launched == [(mid, mid)]


def test_a_tidy_paid_late_joins_first(launched):
    mid = seed(T)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": True})
    shoot(T + 1800)
    join.pay(mid)
    assert launched == [(mid, mid)]


def fail(rid, why="repeat"):
    assert apprec.update_if(rid, ("queued", "text"), state="failed", why=why)


def test_a_failed_recording_is_waited_for_not_skipped(launched):
    """앞 회의가 끝나고 5분 뒤 다음 회의를 켜고 15분에 찍었다. 다음 회의의 받아쓰기가 실패해도 앞 회의록 하나만 맞는 것이 아니다."""
    a, rid = seed(T), record(T + 3900)
    assert photofit.settle(shoot(T + 3900 + 900))["act"] == "wait"
    fail(rid)
    photofit.sweep(time.time())
    assert home() == "" and photofit.verdict(photos.load(P))["rid"] == rid
    recdoor.handle_again(rid)
    photofit.sweep(time.time())
    b = text(rid)
    assert home() == "" and ids(photofit.asking(a)) == ids(photofit.asking(b)) == [P]


def test_a_failed_recording_alone_waits_then_leaves_a_memo():
    fail(record(T))
    assert photofit.settle(shoot(T + 1800))["act"] == "wait"
    photofit.sweep(time.time() + 3 * 86400)
    assert (photos.load(P)["want"], photos.load(P)["why"]) == ("memo", "over")


def test_a_silent_recording_is_not_waited_for_but_blocks_the_guess():
    rid = record(T + 3900)
    fail(rid, "empty")
    assert photofit.settle(shoot(T + 3900 + 900))["act"] == "none"
    a = seed(T)
    got = photofit.settle(P)
    assert (got["act"], got["to"]) == ("ask", "") and photofit.verdict(got)["mids"] == [a]


def test_failed_calls_and_memos_do_not_block():
    fail(record(T + 3900, src="call")), fail(record(T + 3901, kind="memo"))
    a = seed(T)
    assert photofit.settle(shoot(T + 3900 + 900))["to"] == a


def test_a_failed_copy_of_a_meeting_does_not_block():
    """같은 녹음이 다른 길(Syncthing)로 이미 회의록이 됐다."""
    fail(record(T))
    a = seed(T)
    shoot(T + 1800), shoot(T + 1900, P2)
    assert photofit.settle(P)["to"] == a
    photofit.settle(P2)
    assert photofit.not_this(P2, a)["act"] == "none"


def test_lengths_are_read_before_the_lock(two, monkeypatch):
    held, real = [], join.heads
    monkeypatch.setattr(join, "heads", lambda *a: (held.append(join._depth), real(*a))[1])
    shoot(T + 1800), shoot(T + 1900, P2)
    for run in (photofit.arrived, lambda: photofit.settle(shoot(T + 3900 + 900, P3)), lambda: photofit.not_this(P3, two[0]),
                lambda: photofit.not_this(P, two[0])):
        held.clear()
        run()
        assert held[0] == 0
    photofit.stay(P)
    held.clear()
    photofit.arrived(), photofit.settle(P)
    assert held == []                                           # 기다리는 것이 없으면 읽지도 않는다


@pytest.mark.parametrize("broken", [(photos, "all_sets"), (join, "heads"), (photos, "update")])
def test_arrived_never_breaks_the_meeting(monkeypatch, capsys, broken, launched):
    shoot(T + 1800)

    def boom(*a, **k):
        raise RuntimeError("앞회의 제목")
    monkeypatch.setattr(*broken, boom)
    mid = upload(T)
    assert meetings.load_meta(mid) and [m for m, _home in launched] == [mid]
    assert text(record(T + 9000)) and join.make([mid, seed(T + 20000)])
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "앞회의" not in err


def test_one_bad_set_does_not_stop_the_rest(monkeypatch):
    shoot(T + 1800), shoot(T + 1900, P2)
    real = photos.update
    monkeypatch.setattr(photos, "update", lambda pid, fn: 1 / 0 if pid == P else real(pid, fn))
    mid = upload(T)
    assert (home(P), home(P2)) == ("", mid)


# ── 합치기와 되돌리기 ───────────────────────────────────────────────────────

def test_joined_shows_all_and_undo_puts_back(two):
    a, b = two
    shoot(T + 1800), shoot(T + 3900 + 3000, P2)
    photofit.arrived()
    assert (home(P), home(P2)) == (a, b)
    joined = join.make(two)
    assert ids(photofit.on(joined)) == [P, P2] and photofit.on(a) == []
    join.undo(joined)
    assert (ids(photofit.on(a)), ids(photofit.on(b)), photofit.on(joined)) == ([P], [P2], [])


@pytest.mark.parametrize("shot, part", [(1800, 0), (3600, 0), (3700, 0), (3900, 1), (3900 + 7000, 1), (-500, 0)])
def test_attached_to_joined_then_undone_goes_to_the_part_it_was_shot_in(two, shot, part):
    joined = join.make(two)
    photofit.move(shoot(T + shot), joined)
    assert home() == joined
    join.undo(joined)
    assert home() == two[part]
    join.redo(joined)
    assert home() == joined


def test_a_joined_one_taken_into_another_shows_at_the_top(two):
    late = [seed(T + 9000, name="셋째"), seed(T + 13000, name="넷째")]
    one, other = tidied(join.make(two)), tidied(join.make(late))
    photofit.move(shoot(T + 1800), one), photofit.move(shoot(T + 9900, P2), other)
    top = join.make([one, other])                           # 앞의 것이 남고 뒤의 것이 그리로 들어간다
    assert top == one and ids(photofit.on(top)) == [P, P2] and photofit.on(other) == []
    join.undo(top)
    assert (home(P), home(P2)) == (two[0], other)
    join.undo(other)
    again = join.make([two[0], late[0]])
    assert (home(P), home(P2)) == (again, again)            # 되돌린 뒤 나뉜 것이 다른 데 합쳐졌다


def test_damaged_join_record_falls_back_to_the_pointed_one(two):
    a, _b = two
    photofit.settle(shoot(T + 1800))
    joined = join.make(two)
    photofit.move(shoot(T + 1900, P2), joined)
    break_record(joined)
    assert (home(P), home(P2)) == (a, joined)


def test_a_vanished_meeting_leaves_a_memo(two):
    photofit.settle(shoot(T + 1800))
    shutil.rmtree(os.path.join(meetings.MEETINGS_DIR, two[0]))
    assert home() == "" and photos.load(P)
    photofit.sweep(time.time())
    assert home() == "" and photos.load(P)


# ── 지우기 ──────────────────────────────────────────────────────────────

def delete(mid, code=302):
    """지금 보이는 장수를 묻고 지운다."""
    assert meetings.handle_delete(mid, pics=photo_page.count(mid))[0] == code


def test_delete_meeting_deletes_its_photos(two):
    shoot(T + 1800), shoot(T + 3900 + 3000, P2), shoot(T + 86000, P3)
    photofit.arrived()
    delete(two[0])
    assert [photos.load(p) is None for p in (P, P2, P3)] == [True, False, False]


def test_delete_joined_deletes_everything_shown_on_it(two):
    late = [seed(T + 9000, name="셋째"), seed(T + 13000, name="넷째")]
    one, other = tidied(join.make(two)), tidied(join.make(late))
    photofit.move(shoot(T + 1800), two[0]), photofit.move(shoot(T + 1900, P2), one), photofit.move(shoot(T + 9900, P3), other)
    top = join.make([one, other])
    delete(top)
    assert meetings.list_meetings() == [] and photos.all_sets() == []


def test_moved_away_set_survives_the_delete(two):
    a, b = two
    photofit.settle(shoot(T + 1800)), photofit.settle(shoot(T + 1900, P2))
    photofit.move(P, b), photofit.move(P2, "")
    delete(a)
    assert home(P) == b and photos.load(P2)


def test_delete_undone_join_keeps_photos_on_the_part(two):
    a, b = two
    joined = join.make(two)
    photofit.move(shoot(T + 1800), joined), photofit.move(shoot(T + 3900 + 3000, P2), joined)
    join.undo(joined)
    delete(joined)
    assert (photos.load(P)["to"], photos.load(P2)["to"]) == (a, b)
    delete(a)
    assert photos.load(P) is None and home(P2) == b


def test_deleting_one_with_a_damaged_record_keeps_the_photos(two):
    joined = join.make(two)
    photofit.move(shoot(T + 1800), joined)
    join.undo(joined)
    break_record(joined)
    delete(joined)
    assert photos.load(P) and home() == ""


def test_deleting_a_part_after_undo_takes_only_what_shows_there(two):
    a, b = two
    joined = join.make(two)
    photofit.move(shoot(T + 1800), joined), photofit.move(shoot(T + 3900 + 3000, P2), joined)
    join.undo(joined)
    delete(a)
    assert photos.load(P) is None and home(P2) == b


def test_a_no_to_an_undone_join_stays_a_no_after_it_is_deleted(two):
    joined = join.make(two)
    put("photos.auto", "ask")
    photofit.settle(shoot(T + 1800))
    photofit.not_this(P, joined)
    join.undo(joined)
    delete(joined)
    put("photos.auto", "auto")
    photofit.arrived()
    assert home() == "" and photos.load(P)["no"] == two


@pytest.mark.parametrize("gone", [False, True])
def test_a_no_to_a_joined_one_is_a_no_to_every_part(two, gone):
    """뒤 회의 때 찍었지만 앞 회의가 끝난 지 30분이 안 됐다 — 되돌린 뒤 앞 회의록에 저절로 붙으면 아니라고 한 말을 어긴다."""
    joined = join.make(two)
    photofit.settle(shoot(T + 3900 + 900))
    assert photofit.not_this(P, joined)["to"] == ""
    join.undo(joined)
    if gone:
        delete(joined)
    photofit.arrived()
    assert home() == "" and photofit.settle(P)["act"] == "none"
    join.make([two[0], seed(T + 9000)])                         # 나뉜 것이 다른 데 합쳐져도 아니다
    assert photofit.settle(P)["act"] == "none"


def test_refused_delete_touches_nothing(two, monkeypatch):
    photofit.settle(shoot(T + 1800))
    joined = join.make(two)
    photofit.move(shoot(T + 1900, P2), joined)
    before = [json.dumps(r) for r in photos.all_sets()]
    delete(two[0], 409)                                         # 합쳐진 나뉜 것
    monkeypatch.setattr(reply, "running", lambda mid: True)
    delete(joined, 409)
    assert [json.dumps(r) for r in photos.all_sets()] == before
    monkeypatch.setattr(reply, "running", lambda mid: False)
    join.undo(joined)
    monkeypatch.setattr(reply, "running", lambda mid: True)
    delete(two[0], 409)
    delete(joined, 409)
    assert [json.dumps(r) for r in photos.all_sets()] == before


def test_a_delete_that_dies_keeps_the_photos(two, monkeypatch):
    photofit.settle(shoot(T + 1800))
    with monkeypatch.context() as m:
        m.setattr(meetings.shutil, "rmtree", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            meetings.handle_delete(two[0], pics=1)
    assert home() == two[0]


def test_meeting_to_memo_keeps_photos_as_memo():
    rid = record(T)
    mid = tidied(text(rid))
    assert photofit.settle(shoot(T + 1800))["to"] == mid
    assert recdoor.convert(f"meetings/{mid}", "memo").startswith("memos/")
    rec = photos.load(P)
    assert meetings.load_meta(mid) is None and (rec["to"], rec["want"], rec["why"], rec["from_to"]) == ("", "memo", "moved", mid)


def test_meeting_to_memo_keeps_photos_it_could_not_detach(monkeypatch):
    rid = record(T)
    mid = tidied(text(rid))
    photofit.settle(shoot(T + 1800))
    monkeypatch.setattr(photos, "update", lambda pid, fn: 1 / 0)
    recdoor.convert(f"meetings/{mid}", "memo")
    assert meetings.load_meta(mid) is None and photos.load(P) and home() == ""


# ── 사람이 정한다 ───────────────────────────────────────────────────────

def test_moved_set_is_never_attached_again(two):
    photofit.settle(shoot(T + 1800))
    rec = photofit.move(P, "")
    assert (rec["to"], rec["want"], rec["why"], rec["from_to"]) == ("", "memo", "moved", two[0])
    photofit.arrived(), photofit.sweep(time.time() + 9 * 86400)
    assert home() == "" and photos.load(P)["why"] == "moved"


def test_move_back_restores(two):
    a, b = two
    photofit.settle(shoot(T + 1800))
    assert photofit.move(P, b)["from_to"] == a and home() == b
    rec = photofit.move(P, photos.load(P)["from_to"])
    assert home() == a and rec["why"] == ""
    photofit.move(P, "")
    photofit.move(P, photos.load(P)["from_to"])
    assert home() == a


def test_detaching_twice_keeps_the_way_back(two):
    photofit.settle(shoot(T + 1800))
    photofit.move(P, ""), photofit.move(P, "")
    assert photos.load(P)["from_to"] == two[0]
    photofit.stay(shoot(T + 86000, P2))
    assert photofit.move(P2, "")["why"] == "chosen"


def test_moving_to_where_it_already_shows_changes_nothing(two):
    photofit.settle(shoot(T + 1800))
    joined = join.make(two)
    assert photofit.move(P, joined)["to"] == two[0]             # 되돌리면 저절로 제자리여야 한다


def test_move_refusals(two):
    shoot(T + 1800)
    refused(404, photofit.move, P, "20200101-000000-none")
    refused(404, photofit.move, P, "../x")
    refused(404, photofit.move, P2, two[0])
    refused(404, photofit.stay, P2), refused(404, photofit.not_this, P2, two[0]), refused(404, photofit.not_this, P, "../x")
    assert photos.load(P)["to"] == "" and photos.load(P)["no"] == []


def test_not_this_leaves_the_other(two):
    a, b = two
    shoot(T + 3900 + 900)                                       # 앞의 것이 끝나고 20분, 뒤의 것을 켜고 15분
    assert photofit.settle(P)["act"] == "ask" and ids(photofit.asking(a)) == ids(photofit.asking(b)) == [P]
    rec = photofit.not_this(P, a)
    assert (rec["act"], home(), rec["no"]) == ("join", b, [a])


def test_not_this_to_both_keeps_waiting(two):
    photofit.settle(shoot(T + 3900 + 300))                      # 뒤의 것은 막 켰다
    assert photofit.not_this(P, two[0])["act"] == "ask"
    rec = photofit.not_this(P, two[1])
    assert (rec["act"], rec["to"], rec["want"]) == ("none", "", "meeting")


def test_not_this_takes_back_what_attached_meanwhile(two):
    photofit.settle(shoot(T + 1800))
    assert home() == two[0]
    assert photofit.not_this(P, two[0])["to"] == "" and home() == ""


def test_a_no_follows_the_meeting_into_the_joined_one(two):
    photofit.settle(shoot(T + 3900 + 900))
    put("photos.auto", "ask")
    photofit.not_this(P, two[0])
    join.make(two)
    assert photofit.settle(P)["act"] == "none"


def test_people_settle_it_before_a_stale_press(two):
    photofit.move(shoot(T + 1800), two[1])
    photofit.stay(P), photofit.not_this(P, two[1])
    assert home() == two[1]


def test_stay_makes_it_a_memo(two):
    photofit.settle(shoot(T + 3900 + 900))
    rec = photofit.stay(P)
    assert (rec["want"], rec["why"], rec["to"]) == ("memo", "chosen", "")
    photofit.arrived()
    assert home() == "" and photofit.asking(two[0]) == []


# ── 기다림 ──────────────────────────────────────────────────────────────

def test_wait_ends_after_two_days():
    start = time.time()
    shoot(T + 1800)
    photofit.sweep(start)
    until = photos.load(P)["until"]
    assert until == int(start + 2 * 86400)
    photofit.sweep(until)
    assert photos.load(P)["want"] == "meeting"
    photofit.sweep(until + 1)
    assert (photos.load(P)["want"], photos.load(P)["why"], photos.load(P)["until"]) == ("memo", "over", until)
    upload(T)
    assert home() == ""


@pytest.mark.parametrize("value, seconds", [("6h", 6 * 3600), ("1d", 86400)])
def test_the_wait_follows_the_setting(value, seconds):
    put("photos.wait", value)
    now = time.time()
    assert photofit.settle(shoot(T + 1800), now)["until"] == int(now + seconds)


def test_a_question_outlives_the_wait(two):
    photofit.settle(shoot(T + 3900 + 900))
    photofit.sweep(time.time() + 9 * 86400)
    assert photos.load(P)["want"] == "meeting" and ids(photofit.asking(two[0])) == [P]


def test_late_recording_does_not_steal():
    late = seed(T + 3600)
    photofit.settle(shoot(T + 3600 + 900))
    assert home() == late
    upload(T)                                                   # 앞 회의의 녹음이 하루 늦게 왔다
    assert home() == late


def test_a_quiet_tick_writes_nothing():
    photofit.settle(shoot(T + 1800))
    path = os.path.join(photos.root(), P, "photo.json")
    before = os.stat(path).st_ino
    photofit.sweep(time.time())
    assert os.stat(path).st_ino == before


def test_sweep_attaches_and_prunes(monkeypatch):
    shoot(T + 1800)
    mid = seed(T)
    pruned = []
    monkeypatch.setattr(photos, "prune", pruned.append)
    photofit.sweep(123.0 + time.time())
    assert home() == mid and len(pruned) == 1
    monkeypatch.setattr(photos, "all_sets", lambda: 1 / 0)
    photofit.sweep(time.time())
    assert len(pruned) == 2


def test_attaching_waits_for_a_delete_in_progress(two):
    """지우는 중인 회의록에는 붙지 않는다 — 붙으면 지운 회의록을 가리킨 채 다시 못 붙는다."""
    shoot(T + 1800)
    with join.locked():
        t = threading.Thread(target=photofit.settle, args=(P,))
        t.start()
        t.join(0.3)
        assert t.is_alive()
        delete(two[0])
    t.join(10)
    assert photos.load(P)["to"] == "" and photos.load(P)["want"] == "meeting"


# ── 화면이 읽는 것 ─────────────────────────────────────────────────────────

def test_on_is_in_shot_order(two):
    for pid, at in ((P, 3000), (P2, 1200), (P3, 2000)):
        photofit.settle(shoot(T + at, pid))
    assert ids(photofit.on(two[0])) == [P2, P3, P] and photofit.on("") == []


def test_left_behind(two):
    a, b = two
    photofit.settle(shoot(T + 1800))
    photos.update(P, lambda r: r.update(sum=[a]))
    assert photofit.left_behind(a) is False
    photofit.move(P, b)
    assert photofit.left_behind(a) is True and photofit.left_behind(b) is False
    photofit.move(P, a)
    joined = join.make(two)
    assert photofit.left_behind(a) is photofit.left_behind(joined) is False        # 합쳐진 것은 재정리를 못 한다


def test_near_rows(two):
    a, b = two
    call = seed(T + 20000, 10, name="통화 이서연")
    paste = meetings.create_meeting(words(5), "붙여넣은 글", "paste")
    photofit.settle(shoot(T + 1800))
    rows = photofit.near_rows(photos.load(P))
    assert [(r["mid"], r["gap"], r["here"]) for r in rows] == [
        (a, 0, True), (b, 1800 - 3900, False), (call, 1800 - 20000, False), (paste, None, False)]
    first = rows[0]
    assert (first["start"], first["end"]) == tuple(time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(T + s)) for s in (0, 3600))
    assert first["no"] == meetings.load_meta(a)["no"] and "앞회의" in first["title"] and rows[-1]["start"] == rows[-1]["end"] == ""
    assert [r["mid"] for r in photofit.near_rows(photos.load(P), "뒤회의")] == [b]
    assert [r["mid"] for r in photofit.near_rows(photos.load(P), f"m{first['no']}")] == [a]
    assert photofit.near_rows(photos.load(P), "없는 말") == []
    photofit.settle(shoot(T + 3900 + 3600 + 240, P2))
    assert photofit.near_rows(photos.load(P2))[0]["gap"] == 240


def test_registered_with_settings_and_tick():
    import console  # noqa: F401 — 켜진 플러그인을 싣는다
    import tick
    assert dict(tick.TICKS).get("meeting_photos") is photofit.sweep
    assert {s.key: s.default for s in photofit.SETTINGS} == {
        "photos.auto": "auto", "photos.near": "30", "photos.wait": "2d", "photos.read": "now"}
