"""나뉜 녹음을 회의록 하나로 — 합친 기록 `join.json`, 글 잇기, 합치기·되돌리기·다시 합치기·지우기(이슈 #20811).

회의와 사람은 모두 지어낸 것이다. 소리 폴더는 `tests/isolate.py` 가 빈 자리로 돌린다."""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import pytest  # noqa: E402

import audiofind  # noqa: E402
import customer  # noqa: E402
import console  # noqa: E402,F401 — 켜진 플러그인을 싣는다
import join  # noqa: E402
import joinfile  # noqa: E402
import meetings  # noqa: E402
import meetsheet  # noqa: E402
import picks  # noqa: E402
import reply  # noqa: E402
import tracker  # noqa: E402

launched = []


def seed(title, at, minutes, n=0):
    """녹음 시작 시각(`HHMMSS`)이 파일 이름에 든 회의록 하나 — 글의 마지막 시각 줄이 녹음 길이다. `n` 은 올린 차례다."""
    return meetings.create_meeting(
        f"00:00\n{title} 첫 말\n{minutes:02d}:00\n{title} 끝 말\n", title, "audio", orig_name=f"{title}_261229_{at}.m4a",
        base=f"20261229-15{n:02d}00", created=f"2026-12-29 15:{n:02d}")


def path(mid, *name):
    return os.path.join(meetings.MEETINGS_DIR, mid, *name)


def snapshot(mids):
    out = {}
    for mid in mids:
        for name in sorted(n for n in os.listdir(path(mid)) if not n.startswith(".")):      # `.picks.lock` 은 잠금 파일이다
            with open(path(mid, name), "rb") as f:
                out[mid, name] = f.read()
    return out


def finish_tidy(mid):
    meta = meetings.load_meta(mid)
    meta.update(status="완료", reviewed={"at": "2026-12-29 18:00"})
    meetings._write_meta(mid, meta)
    with open(path(mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 요약\n")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    launched.clear()
    monkeypatch.setattr(meetings, "launch", launched.append)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())


@pytest.fixture
def two():
    return [seed("팀회의1", "130900", 47, 0), seed("팀회의2", "140300", 35, 1)]


@pytest.fixture
def third():
    return seed("팀회의0", "120000", 10, 2)


@pytest.fixture
def other_two():
    return [seed("팀회의3", "160000", 20, 3), seed("팀회의4", "163000", 15, 4)]


@pytest.fixture
def cache(monkeypatch, tmp_path):
    d = tmp_path / "spk-cache-join"
    d.mkdir()
    monkeypatch.setattr(join, "CACHE_DIR", str(d))
    return d


def shown():
    return {m["id"] for m in meetings.shown_meetings()}


def refused(code, fn, *args, **kw):
    with pytest.raises(join.Refused) as e:
        fn(*args, **kw)
    assert e.value.code == code and e.value.why
    return e.value.why


# ── 글 잇기 ─────────────────────────────────────────────────────────────

def test_times_of_later_parts_move_by_the_length_before_them():
    out = join.shift_raw(["00:00\n가\n14:20\n나\n", "00:05\n다\n"], [0, 865])
    assert out == "00:00\n가\n14:20\n나\n14:30\n다\n"


def test_past_an_hour_the_line_keeps_a_readable_clock():
    assert join.shift_raw(["00:00\n가\n", "00:10\n나\n"], [0, 3600]).splitlines()[2] == "1:00:10"


def test_a_text_without_times_is_anchored_where_it_starts():
    # 앞 글의 마지막 말에 붙어 읽히지 않게 시작 줄을 하나 넣는다
    assert join.shift_raw(["00:00\n가\n", "나\n"], [0, 60]) == "00:00\n가\n01:00\n나\n"
    assert join.shift_raw(["가\n", "00:00\n나\n"], [0, 60]) == "00:00\n가\n01:00\n나\n"


def test_words_before_the_first_time_of_a_later_part_stay_in_that_part():
    assert join.shift_raw(["00:00\n가\n", "머리 말\n00:05\n나\n"], [0, 60]) == "00:00\n가\n01:00\n머리 말\n01:05\n나\n"


def test_texts_with_no_times_at_all_are_just_joined():
    assert join.shift_raw(["가\n", "나\n"], [0, 0]) == "가\n\n나\n"


# ── 이름, 시작, 길이 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name, root", [
    ("팀회의1", "팀회의"), ("팀회의2", "팀회의"), ("패치1", "패치"), ("패치2_버그문의", "패치버그문의"),
    ("음성 261229_130100", ""), ("음성 261229_130100.m4a", ""), ("통화 이서연_261229_130100", "이서연"),
    ("통화 녹음 이서연_20261229-130100", "이서연"), ("디자인 검토 (2) ✅.m4a", "디자인검토"), ("", "")])
def test_the_root_of_a_name_drops_marks_clocks_and_numbers(name, root):
    assert join.name_root(name) == root


def test_the_start_is_the_recording_then_the_file_name_then_the_upload():
    mid = seed("팀회의1", "130900", 1)
    meta = meetings.load_meta(mid)
    clock = lambda text: time.mktime(time.strptime(text, "%y%m%d_%H%M%S"))
    assert join.start_of(mid, meta) == (clock("261229_130900"), True)
    assert join.start_of(mid, {**meta, "rec_at": "261228_090000"}) == (clock("261228_090000"), True)
    assert join.start_of(mid, {**meta, "orig_name": ""}) == (clock("261229_150000"), False)


def test_the_length_is_the_longest_of_sound_talk_and_text(monkeypatch):
    mid = seed("팀회의1", "130900", 10)
    meta = meetings.load_meta(mid)
    assert join.length_of(mid, meta) == 600
    with open(path(mid, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({"status": "ok", "clusters": [{"cid": 0, "turns": [[0, 5], [600.5, 630.2]]}]}, f)
    assert join.length_of(mid, meta) == 631
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a: "/소리.m4a")
    monkeypatch.setattr(audiofind, "seconds", lambda p: 700.4)
    assert join.length_of(mid, meta) == 701
    monkeypatch.setattr(audiofind, "seconds", lambda p: pytest.fail("재지 않아야 한다"))
    assert join.length_of(mid, meta, probe=False) == 631


def test_a_length_nobody_knows_is_zero():
    mid = meetings.create_meeting("붙여 넣은 글\n", "팀회의", "paste")
    assert join.length_of(mid, meetings.load_meta(mid)) == 0


def test_the_plan_lays_the_parts_in_recording_order(two, third):
    got = join.plan([two[1], two[0], third])
    assert [(p["mid"], p["offset"], p["length"]) for p in got] == [(third, 0, 600), (two[0], 600, 2820), (two[1], 3420, 2100)]
    assert [p["gap"] for p in got] == [None, 3540, 420] and [p["far"] for p in got] == [False, False, False]
    assert got[0]["title"] == "팀회의0" and got[0]["file"] == "팀회의0_261229_120000.m4a" and got[0]["known"] is True
    assert got[0]["no"] == meetings.load_meta(third)["no"]
    assert got[0]["at"] == int(time.mktime(time.strptime("261229_120000", "%y%m%d_%H%M%S")))


def test_the_plan_warns_about_far_and_unknown_gaps(two):
    late = seed("팀회의9", "180000", 5, 5)
    assert [p["far"] for p in join.plan([*two, late])] == [False, False, True]
    blind = meetings.create_meeting("붙여 넣은 글\n", "팀회의", "paste", base="20261229-190000")
    assert [p["gap"] for p in join.plan([two[0], blind])] == [None, None]


def test_the_order_given_by_hand_wins(two):
    assert [p["mid"] for p in join.plan(two, order=[two[1], two[0]])] == [two[1], two[0]]
    mid = join.make(two, order=[two[1], two[0]])
    assert [p["mid"] for p in join.load(mid)["parts"]] == [two[1], two[0]]
    assert meetings.read_text(mid, "raw.txt").startswith("00:00\n팀회의2 첫 말\n")


# ── 합치기의 약속 ────────────────────────────────────────────────────────

def test_joining_makes_one_meeting_and_touches_no_part(two):
    before = snapshot(two)                                  # 나뉜 폴더의 파일 이름과 바이트
    mid = join.make([two[1], two[0]])                       # 고른 차례와 상관없이 녹음한 차례다
    assert [p["mid"] for p in join.load(mid)["parts"]] == two
    assert mid[:15] == two[0][:15] and meetings.load_meta(mid)["source"] == "join"
    assert meetings.load_meta(mid)["created"] == meetings.load_meta(two[0])["created"]
    assert snapshot(two) == before and launched == [mid]


def test_the_joined_one_carries_its_record_text_and_bare_name(two):
    mid = join.make(two)
    meta, rec = meetings.load_meta(mid), join.load(mid)
    assert meetings.ID_RE.match(mid) and mid.endswith("-join") and meta["title"] == "팀회의"
    assert (meta["orig_name"], meta["source_key"], meta["status"]) == ("", "", "처리중")
    assert not [k for k in meta if k.startswith("rec_")] and meta["no"] == 3
    assert rec["v"] == 1 and rec["undone"] is False and rec["into"] == "" and isinstance(rec["at"], int)
    assert [(p["offset"], p["length"]) for p in rec["parts"]] == [(0, 2820), (2820, 2100)]
    assert all(isinstance(p["at"], int) for p in rec["parts"])
    assert meetings.read_text(mid, "raw.txt").endswith("47:00\n팀회의2 첫 말\n1:22:00\n팀회의2 끝 말\n")
    assert meetings.source_word(meta) == "합친 녹음"


def test_names_with_different_roots_keep_the_first_title():
    a, b = seed("디자인검토", "130000", 5, 0), seed("예산회의", "131000", 5, 1)
    assert meetings.load_meta(join.make([b, a]))["title"] == "디자인검토"


def test_joining_without_a_tidy_launches_nothing(two):
    join.make(two, launch=False)
    assert launched == []


def test_a_tidy_that_cannot_start_still_leaves_the_joined_one(two, monkeypatch):
    def boom(_mid):
        raise RuntimeError("발사 실패")
    monkeypatch.setattr(meetings, "launch", boom)
    assert meetings.load_meta(join.make(two))["source"] == "join"


def test_the_list_shows_the_joined_one_only(two):
    mid = join.make(two)
    assert [m["id"] for m in meetings.shown_meetings()] == [mid]
    assert len(meetings.list_meetings()) == 3               # 번호와 중복 막기는 나뉜 것을 계속 본다
    assert join.hidden() == set(two) and join.parent(two[0]) == mid and join.parent(mid) == ""


def test_the_list_screen_and_search_leave_the_parts_out(two):
    import plugin_registry
    mid = join.make(two)
    page = meetings.render_list_page("t")
    assert mid in page and two[0] not in page and two[1] not in page
    assert plugin_registry.SEARCH_SOURCES["회의록"][1] is meetings.shown_meetings


def test_joining_twice_gives_the_same_meeting(two):
    assert join.make(two) == join.make(two) and len(meetings.list_meetings()) == 3


def test_adding_keeps_the_address_and_drops_the_stale_sound(two, third, cache):
    mid = join.make(two)
    finish_tidy(mid)
    (cache / f"{mid}.wav").touch()
    before = meetings.load_meta(mid)
    assert join.make([mid, third]) == mid                   # third 는 두 녹음의 앞이다
    assert [p["mid"] for p in join.load(mid)["parts"]] == [third, *two]
    meta = meetings.load_meta(mid)
    assert not (cache / f"{mid}.wav").exists() and not meta.get("reviewed")
    assert (meta["no"], meta["status"]) == (before["no"], "처리중") and launched == [mid, mid]
    assert meetings.read_text(mid, "raw.txt").startswith("00:00\n팀회의0 첫 말\n10:00\n팀회의0 끝 말\n10:00\n팀회의1 첫 말\n")
    assert shown() == {mid}


def test_adding_keeps_the_lengths_already_written(two, third, monkeypatch):
    """소리가 지워진 뒤에 더해도 이미 든 녹음의 자리는 안 움직인다."""
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a: "/소리.m4a")
    monkeypatch.setattr(audiofind, "seconds", lambda p: 3000.0)
    mid = join.make(two)
    finish_tidy(mid)
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a: None)
    join.make([mid, third])
    assert [p["length"] for p in join.load(mid)["parts"]] == [600, 3000, 3000]


def test_undo_then_redo(two):
    mid = join.make(two)
    join.undo(mid)
    assert {m["id"] for m in meetings.shown_meetings()} == set(two) and join.load(mid)["undone"]
    assert join.parent(two[0]) == ""
    join.redo(mid)
    assert [m["id"] for m in meetings.shown_meetings()] == [mid]


def test_undo_drops_the_joined_sound(two, cache):
    mid = join.make(two)
    (cache / f"{mid}.wav").touch()
    join.undo(mid)
    assert not (cache / f"{mid}.wav").exists()


def test_redo_counts_as_joining_again(two, monkeypatch):
    mid = join.make(two)
    join.undo(mid)
    later = time.time() + 1000
    monkeypatch.setattr(join.time, "time", lambda: later)
    join.redo(mid)
    assert join.load(mid)["at"] == int(later)


def test_undo_tidies_a_part_that_was_never_tidied(two):
    mid = join.make(two)
    launched.clear()
    join.undo(mid)
    assert launched == [m for m in two if meetings.read_text(m, "notes.md") is None]
    assert launched == two


def test_undo_leaves_tidied_and_running_parts_alone(two, monkeypatch):
    finish_tidy(two[0])
    meta = meetings.load_meta(two[1])
    meta["run"] = {"label": "정리-1", "rc": 0, "at": 0}
    meetings._write_meta(two[1], meta)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"정리-1"})
    mid = join.make(two)
    launched.clear()
    join.undo(mid)
    assert launched == []


def test_redo_is_refused_when_a_part_went_elsewhere(two, third):
    mid = join.make(two)
    join.undo(mid)
    join.make([two[0], third])
    with pytest.raises(join.Refused) as e:
        join.redo(mid)
    assert e.value.code == 409


def test_redo_is_refused_when_a_part_is_gone(two):
    mid = join.make(two)
    join.undo(mid)
    meetings.handle_delete(two[1])
    refused(409, join.redo, mid)


def test_joining_two_joined_ones_keeps_the_second_address(two, other_two):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    assert join.make([a, b]) == a and join.parent(b) == a and join.parent(other_two[0]) == a
    assert join.load(b)["into"] == a and meetings.load_meta(b) is not None
    assert [p["mid"] for p in join.load(a)["parts"]] == [*two, *other_two] and shown() == {a}
    finish_tidy(a)
    join.undo(a)
    assert {m["id"] for m in meetings.shown_meetings()} == {*two, b}
    assert join.load(b)["into"] == "" and join.parent(other_two[0]) == b


def test_redo_takes_the_second_joined_one_back(two, other_two):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    join.make([a, b])
    join.undo(a)
    join.redo(a)
    assert shown() == {a} and join.parent(b) == a and join.parent(other_two[1]) == a


def test_the_parent_follows_a_chain_of_joins(two, other_two, third):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    join.make([a, b])
    finish_tidy(a)
    early = join.make([third, seed("팀회의5", "110000", 5, 6)])
    finish_tidy(early)
    assert join.make([a, early]) == early                   # 앞의 것은 녹음이 먼저인 쪽이다
    assert join.parent(a) == join.parent(b) == join.parent(other_two[0]) == early and shown() == {early}


def test_an_absorbed_joined_one_is_not_undone_or_deleted_by_itself(two, other_two):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    join.make([a, b])
    refused(409, join.undo, b)
    refused(409, join.remove, b)
    assert meetings.handle_delete(b)[0] == 409 and meetings.load_meta(b) is not None


def test_removing_the_joined_one_removes_its_parts(two):
    join.remove(join.make(two))
    assert meetings.list_meetings() == []


def test_removing_the_joined_one_removes_the_absorbed_one_too(two, other_two):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    join.make([a, b])
    join.remove(a)
    assert meetings.list_meetings() == []


def test_removing_an_undone_one_leaves_the_parts(two):
    mid = join.make(two)
    join.undo(mid)
    join.remove(mid)
    assert {m["id"] for m in meetings.list_meetings()} == set(two)


def test_removing_waits_for_a_reply_being_written(two, monkeypatch):
    mid = join.make(two)
    monkeypatch.setattr(reply, "running", lambda m: m == two[1])
    refused(409, join.remove, mid)
    assert meetings.handle_delete(mid)[0] == 409 and len(meetings.list_meetings()) == 3


def test_the_delete_button_removes_a_joined_one_and_guards_a_part(two):
    mid = join.make(two)
    code, html, _ = meetings.handle_delete(two[0])
    assert code == 409 and "되돌" in html and meetings.load_meta(two[0]) is not None
    assert meetings.handle_delete(mid) == (302, "", "/meetings") and meetings.list_meetings() == []


# ── 거절 ────────────────────────────────────────────────────────────────

def test_one_alone_is_refused(two):
    refused(409, join.make, [two[0]])
    refused(409, join.make, [two[0], two[0]])


def test_eleven_are_refused():
    mids = [seed(f"팀회의{i}", f"10{i:02d}00", 1, i) for i in range(11)]
    refused(409, join.make, mids)
    assert join.MAX_PARTS == 10 and join.make(mids[:10])


def test_more_than_six_hours_is_refused():
    a = seed("긴회의1", "080000", 200, 0)
    b = seed("긴회의2", "120000", 161, 1)
    refused(409, join.make, [a, b])
    assert len(meetings.list_meetings()) == 2


def test_a_meeting_without_a_text_is_refused(two):
    os.remove(path(two[1], "raw.txt"))
    refused(409, join.make, two)


def test_adding_to_a_joined_one_that_is_being_tidied_is_refused(two, third):
    mid = join.make(two)
    refused(409, join.make, [mid, third])
    assert [p["mid"] for p in join.load(mid)["parts"]] == two


def test_a_reply_being_written_refuses_the_join(two, third, monkeypatch):
    monkeypatch.setattr(reply, "running", lambda m: m == two[1])
    refused(409, join.make, two)
    monkeypatch.setattr(reply, "running", lambda m: False)
    mid = join.make(two)
    finish_tidy(mid)
    monkeypatch.setattr(reply, "running", lambda m: m == mid)
    refused(409, join.make, [mid, third])


def test_an_id_that_is_not_there_is_404(two):
    refused(404, join.make, [two[0], "20260101-000000"])
    refused(404, join.plan, [two[0], "../x"])
    refused(404, join.undo, two[0])
    refused(404, join.redo, "20260101-000000")
    refused(404, join.remove, two[0])


def test_an_undone_joined_one_cannot_be_joined(two, third):
    mid = join.make(two)
    join.undo(mid)
    refused(409, join.make, [mid, third])


# ── 깨진 기록과 반쪽 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "{", "[]", '{"v": 2}', '{"v": 1, "at": 1, "undone": false, "into": "", "parts": []}',
    '{"v": 1, "at": 1, "undone": false, "into": "", "parts": [{"mid": "../x", "at": 1, "offset": 0, "length": 1}]}',
    '{"v": 1, "at": "1", "undone": false, "into": "", "parts": [{"mid": "20260101-000000", "at": 1, "offset": 0, "length": 1}]}'])
def test_a_broken_record_is_told_apart_from_none(two, third, text):
    mid = join.make(two)
    with open(path(mid, "join.json"), "w", encoding="utf-8") as f:
        f.write(text)
    with pytest.raises(joinfile.Broken):
        joinfile.load(meetings.MEETINGS_DIR, mid)
    assert joinfile.index(meetings.MEETINGS_DIR) == ({}, [mid])
    assert join.load(mid) is None and shown() == {mid, third, *two}
    finish_tidy(mid)
    refused(409, join.make, [mid, third])


def test_the_index_leaves_undone_ones_out(two, other_two):
    a, b = join.make(two), join.make(other_two)
    join.undo(b)
    assert joinfile.index(meetings.MEETINGS_DIR) == ({two[0]: a, two[1]: a}, [])
    assert joinfile.load(meetings.MEETINGS_DIR, two[0]) is None
    assert join.hidden() == {*two, b}


def test_a_half_written_folder_is_swept_and_never_listed(two):
    left = os.path.join(meetings.MEETINGS_DIR, ".join-20261229-150000-join")
    os.makedirs(left)
    with open(os.path.join(left, "meta.json"), "w", encoding="utf-8") as f:
        f.write('{"title": "반쪽"}')
    assert len(meetings.list_meetings()) == 2
    join.make(two)
    assert not os.path.exists(left)


def test_a_write_that_dies_leaves_no_folder(two, monkeypatch):
    def full(*_a):
        raise OSError("디스크가 찼다")
    monkeypatch.setattr(join, "_write_record", full)
    with pytest.raises(OSError):
        join.make(two)
    assert not [n for n in os.listdir(meetings.MEETINGS_DIR) if n.startswith(".join-") or n.endswith("-join")]


# ── 정리 발사문 ──────────────────────────────────────────────────────────

def test_the_tidy_prompt_says_where_each_recording_starts(two, third):
    plain = meetings.prompt_text(path(two[0]), "팀회의1", two[0])
    mid = join.make(two)
    got = meetings.prompt_text(path(mid), "팀회의", mid)
    assert got.startswith(meetings.prompt_text(path(mid), "팀회의", two[0]).replace(two[0], mid))
    assert ("This transcript joins 2 recordings of ONE meeting, in order. Recording 2 starts at 47:00.\n"
            "Talk may be missing between recordings. Write one set of notes for the whole meeting — do not split\n"
            "the notes by recording, and do not mention the joining in the notes.\n") in got
    finish_tidy(mid)
    join.make([mid, third])
    assert "joins 3 recordings" in meetings.prompt_text(path(mid), "팀회의", mid)
    assert "Recording 2 starts at 10:00, recording 3 at 57:00." in meetings.prompt_text(path(mid), "팀회의", mid)
    assert meetings.prompt_text(path(two[0]), "팀회의1", two[0]) == plain and "joins" not in plain


# ── 끊김, 겹쳐 누름, 잠금 ─────────────────────────────────────────────────

@pytest.mark.parametrize("broken", ["raw.txt", "join.json"])
def test_an_add_cut_halfway_is_redone_by_pressing_again(two, third, cache, monkeypatch, broken):
    mid = join.make(two)
    finish_tidy(mid)
    (cache / f"{mid}.wav").touch()
    real = join._write

    def full(target, text):
        if os.path.basename(target) == broken:
            raise OSError("디스크가 찼다")
        real(target, text)
    with monkeypatch.context() as m:
        m.setattr(join, "_write", full)
        with pytest.raises(OSError):
            join.make([mid, third])
    assert [p["mid"] for p in join.load(mid)["parts"]] == two       # 확정 전이다
    assert not (cache / f"{mid}.wav").exists()
    assert join.make([mid, third]) == mid and launched == [mid, mid]
    assert [p["mid"] for p in join.load(mid)["parts"]] == [third, *two]
    assert "팀회의0 첫 말" in meetings.read_text(mid, "raw.txt") and "joining" not in meetings.load_meta(mid)


def test_joining_again_by_hand_claims_the_lost_tidy(two):
    """발사를 잃은 합친 회의록을 되돌리고 손으로 다시 합치면 그 누름이 띄운다 — 겹친 5분 일은 또 띄우지 않는다."""
    mid = join.make(two, launch=False)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "wait": int(time.time()) - join.LAUNCH_LOST_S - 1})
    join.undo(mid)
    launched.clear()
    assert join.make(two) == mid
    join.pay(mid)
    assert launched == [mid]


def test_adding_keeps_the_order_set_by_hand(two, third, other_two):
    mid = join.make(two, order=[two[1], two[0]])
    finish_tidy(mid)
    join.make([mid, third, other_two[0]])
    # 손으로 바꾼 둘은 그대로고, 새것은 저보다 늦게 시작한 첫 녹음 앞에 선다
    assert [p["mid"] for p in join.load(mid)["parts"]] == [third, two[1], two[0], other_two[0]]
    assert [r["mid"] for r in join.plan([mid, other_two[1]])] == [third, two[1], two[0], other_two[0], other_two[1]]


def test_lengths_are_measured_outside_the_lock(two, monkeypatch):
    held = []
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a: "/소리.m4a")
    monkeypatch.setattr(audiofind, "seconds", lambda p: held.append(join._depth) or 3000.0)
    join.make(two)
    assert held == [0, 0]


def test_a_set_that_changed_while_measuring_is_refused(two, third, monkeypatch):
    real = join._measure

    def meanwhile(mids):
        got = real(mids)
        monkeypatch.setattr(join, "_measure", real)
        join.make([two[1], third])
        return got
    monkeypatch.setattr(join, "_measure", meanwhile)
    refused(409, join.make, two)


@pytest.mark.parametrize("again", [False, True])
def test_no_draft_can_start_between_the_check_and_the_write(two, monkeypatch, again):
    mid = join.make(two) if again else ""
    if again:
        join.undo(mid)
    held = []
    real = join._write_record
    monkeypatch.setattr(join, "_write_record", lambda *a: held.append(set(picks._HELD)) or real(*a))
    mid = (join.redo(mid) or mid) if again else join.make(two)
    assert set(two) <= held[0]


def test_redo_finishes_an_undo_that_died_halfway(two, other_two, monkeypatch):
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a)
    finish_tidy(b)
    join.make([a, b])
    real = join._write_record

    def die_on_b(folder, rec):
        if folder.endswith(b):
            raise OSError("죽었다")
        real(folder, rec)
    with monkeypatch.context() as m:
        m.setattr(join, "_write_record", die_on_b)
        with pytest.raises(OSError):
            join.undo(a)
    assert join.load(b)["into"] == a and join.load(a)["undone"]
    join.redo(a)
    assert shown() == {a} and join.parent(b) == a


def test_the_lock_stops_a_second_thread(two):
    entered = threading.Event()

    def other():
        with join.locked():
            entered.set()
    with join.locked():
        t = threading.Thread(target=other)
        t.start()
        assert not entered.wait(0.3)
    assert entered.wait(5)
    t.join(5)


def test_the_lock_stops_a_second_process():
    probe = ("import fcntl, sys\n"
             "with open(sys.argv[1], 'a') as f:\n"
             "    try:\n"
             "        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
             "    except BlockingIOError:\n"
             "        sys.exit(3)\n")
    argv = [sys.executable, "-c", probe, os.path.join(meetings.MEETINGS_DIR, join.LOCK_NAME)]
    with join.locked():
        assert subprocess.run(argv, timeout=30).returncode == 3
    assert subprocess.run(argv, timeout=30).returncode == 0


def test_the_sweep_leaves_files_alone(two):
    keep = os.path.join(meetings.MEETINGS_DIR, ".join-no.json")
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    with open(keep, "w", encoding="utf-8") as f:
        f.write("[]")
    join.make(two)
    assert os.path.exists(keep)


def test_undo_waits_for_a_reply_being_written(two, monkeypatch):
    mid = join.make(two)
    monkeypatch.setattr(reply, "running", lambda m: m == mid)
    refused(409, join.undo, mid)
    assert join.load(mid)["undone"] is False


def test_an_add_that_died_before_the_last_write_is_tidied_by_pressing_again(two, third, monkeypatch):
    mid = join.make(two)
    finish_tidy(mid)
    real = meetings._write_meta

    def die_at_the_end(target, meta):
        if target == mid and "joining" not in meta:
            raise OSError("죽었다")
        real(target, meta)
    with monkeypatch.context() as m:
        m.setattr(meetings, "_write_meta", die_at_the_end)
        with pytest.raises(OSError):
            join.make([mid, third])
    launched.clear()
    assert join.make([mid, third]) == mid and launched == [mid] and "joining" not in meetings.load_meta(mid)
    assert join.make([mid, third]) == mid and launched == [mid]



def test_an_add_cut_before_the_record_is_not_taken_for_a_finished_one(two, third, monkeypatch):
    mid = join.make(two)
    finish_tidy(mid)
    real = join._write

    def full(target, text):
        if os.path.basename(target) == "join.json":
            raise OSError("디스크가 찼다")
        real(target, text)
    with monkeypatch.context() as m:
        m.setattr(join, "_write", full)
        with pytest.raises(OSError):
            join.make([mid, third])
    launched.clear()
    assert join.make([mid, two[0]]) == mid and launched == [] and "joining" in meetings.load_meta(mid)
    assert join.make([mid, third]) == mid and launched == [mid]


def test_an_add_that_died_before_marking_the_other_joined_one_marks_it_when_pressed_again(two, other_two, monkeypatch):
    mid, other = join.make(two), join.make(other_two)
    finish_tidy(mid)
    finish_tidy(other)
    real = join._write_record

    def die_on_the_other(folder, rec):
        if rec["into"]:
            raise OSError("죽었다")
        real(folder, rec)
    with monkeypatch.context() as m:
        m.setattr(join, "_write_record", die_on_the_other)
        with pytest.raises(OSError):
            join.make([mid, other])
    assert join.load(other)["into"] == ""
    launched.clear()
    assert join.make([mid, two[0]]) == mid and launched == [mid]
    assert join.load(other)["into"] == mid and "joining" not in meetings.load_meta(mid)


# ── 고객 연결 ───────────────────────────────────────────────────────────

@pytest.fixture
def db():
    c = tracker.connect()
    yield c
    c.close()


def customer_of(db, mid):
    """「지난번 이야기」가 정하는 것과 같은 길이다."""
    note = next(m for m in meetsheet.titles() if m["id"] == mid)
    got = customer.book(db).of("meeting", mid, note["text"])
    return got.customer_id, got.why


def fixes(db):
    return {r[0]: tuple(r[1:]) for r in db.execute("SELECT key, customer_id, was, title FROM customer_fix")}


def test_meetings_taken_off_a_customer_stay_off_when_joined(two, third, db):
    team = customer.save(db, 0, "팀회의", [])
    for mid in two:
        customer.fix(db, "meeting", mid, 0, "팀회의", team)
    before = fixes(db)
    joined = join.make(two)
    assert customer_of(db, joined) == (0, "not")
    assert fixes(db) == {**before, joined: (0, team, "팀회의")}
    customer.unfix(db, "meeting", joined)                       # 합친 뒤에 사람이 되돌렸다
    assert customer_of(db, joined) == (team, "title")
    finish_tidy(joined)
    join.undo(joined)
    assert customer_of(db, two[0]) == (0, "not")


def test_a_hand_link_follows_a_join_and_an_add(two, third, db):
    gaon = customer.save(db, 0, "가온물산", [])
    joined = join.make(two)
    finish_tidy(joined)
    assert customer_of(db, joined) == (0, "none")
    customer.fix(db, "meeting", third, gaon)
    assert join.make([joined, third]) == joined
    assert customer_of(db, joined) == (gaon, "hand")


def test_a_fix_on_the_joined_one_or_a_quarrel_is_left_alone(two, third, other_two, db):
    gaon, saeron = customer.save(db, 0, "가온물산", []), customer.save(db, 0, "새론식품", [])
    customer.fix(db, "meeting", two[0], gaon)
    customer.fix(db, "meeting", two[1], saeron)
    joined = join.make(two)
    assert customer_of(db, joined) == (0, "none")               # 서로 다르면 아무것도 안 베낀다
    finish_tidy(joined)
    customer.fix(db, "meeting", joined, saeron)
    customer.fix(db, "meeting", third, gaon)
    join.make([joined, third])
    assert customer_of(db, joined) == (saeron, "hand")


def test_a_joined_one_that_goes_inside_speaks_for_its_parts(two, other_two, db):
    gaon, saeron = customer.save(db, 0, "가온물산", []), customer.save(db, 0, "새론식품", [])
    a, b = join.make(two), join.make(other_two)
    finish_tidy(a), finish_tidy(b)
    customer.fix(db, "meeting", other_two[0], gaon)
    customer.fix(db, "meeting", b, saeron)                      # 합친 뒤에 고친 것이 뒤의 뜻이다
    assert join.make([a, b]) == a
    assert customer_of(db, a) == (saeron, "hand")


def test_joining_goes_on_when_the_customer_table_is_locked(two, monkeypatch, capsys):
    monkeypatch.setattr(customer, "inherit", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")), raising=False)
    joined = join.make(two)
    assert shown() == {joined} and "database is locked" in capsys.readouterr().err


# ── 사본 콘솔 ───────────────────────────────────────────────────────────

def test_a_copy_that_moved_only_its_folders_leaves_the_live_sound(two, cache, monkeypatch, tmp_path):
    joined = join.make(two)
    (cache / f"{joined}.wav").write_bytes(b"x")
    monkeypatch.setattr(join, "CACHE_DIR", str(tmp_path / "live" / "spk-cache"))
    (tmp_path / "live" / "spk-cache").mkdir(parents=True)
    live = tmp_path / "live" / "spk-cache" / f"{two[0]}.wav"
    live.write_bytes(b"x")
    join.remove(joined)
    assert live.exists() and shown() == set()


def test_overlap_counts_every_pair_even_when_turns_cross():
    import random
    rnd = random.Random(20811)
    for _ in range(200):
        a, b = ([[s, s + rnd.uniform(0, 9)] for s in (rnd.uniform(0, 60) for _ in range(rnd.randrange(12)))] for _ in "ab")
        slow = sum(max(0.0, min(e1, e2) - max(s1, s2)) for s1, e1 in a for s2, e2 in b)
        assert joinfile.overlap(a, b) == pytest.approx(slow)
