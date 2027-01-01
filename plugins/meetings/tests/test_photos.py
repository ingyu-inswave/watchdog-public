"""사진 묶음 저장소(`photos.py`) — 받기, 세우기, 고치기, 지우기, 치우기. 자리는 `isolate.py` 가 tmp 로 돌린다."""
import errno
import json
import os
import shutil
import struct
import subprocess
import threading
import time
from collections import namedtuple

import pytest

import imgcap
import photos
import sessionchat
import state_backup
import tracker

PID = "a" * 32
OTHER = "b" * 32
DAY = 86400


def jpeg(w=40, h=30, pad=0):
    """`imgcap.info` 가 크기를 읽는 가장 작은 JPEG. `pad` 바이트를 뒤에 붙여 크기를 맞춘다."""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xfe\x00\x02" + sof + b"\xff\xd9" + b"\0" * pad


def stamp(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def body(*sizes, want="meeting", at=None, **extra):
    at = stamp(time.time() - 60) if at is None else at
    return dict({"at": at, "want": want, "shots": [{"n": i + 1, "at": at, "size": s} for i, s in enumerate(sizes)]},
                **extra)


def send(pid, *datas, **kw):
    photos.new(pid, body(*[len(d) for d in datas], **kw), phone=1)
    for n, data in enumerate(datas, 1):
        photos.part(pid, n, 0, data)
    return photos.load(pid)


def refused(code, word, fn, *args, **kw):
    with pytest.raises(photos.Refused) as got:
        fn(*args, **kw)
    assert (got.value.code, got.value.word) == (code, word), got.value.message
    return got.value


def folders(top):
    return [n for n in os.listdir(top) if os.path.isdir(os.path.join(top, n))] if os.path.isdir(top) else []


def age(path, days):
    """폴더와 그 안 파일이 `days` 일 전에 마지막으로 움직인 것으로 돌린다."""
    then = time.time() - days * DAY
    if os.path.isdir(path):
        for name in os.listdir(path):
            os.utime(os.path.join(path, name), (then, then))
    os.utime(path, (then, then))


def test_places_follow_the_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(photos, "ROOT", None)
    monkeypatch.setattr(photos, "IN_ROOT", None)
    monkeypatch.setenv("WATCHDOG_PHOTOS_DIR", str(tmp_path / "p"))
    monkeypatch.setenv("WATCHDOG_PHOTO_IN_DIR", str(tmp_path / "pin"))
    assert (photos.root(), photos.in_root()) == (str(tmp_path / "p"), str(tmp_path / "pin"))


def test_parts_become_a_set_only_when_all_arrived():
    one, two = jpeg(pad=100), jpeg(pad=200)
    rec = photos.new(PID, body(len(one), len(two)), phone=1)
    assert (rec["state"], rec["from"], rec["phone"], rec["until"], rec["why"], rec["told"], rec["run"]) == (
        "receiving", "app", 1, 0, "", 0, {})
    assert photos.part(PID, 1, 0, one[:50]) == 50
    assert photos.part(PID, 1, 50, one[50:]) == len(one)
    assert photos.part(PID, 2, 0, two[:10]) == 10
    assert photos.load(PID) is None and photos.all_sets() == [] and folders(photos.root()) == []
    assert photos.got(PID) == {"state": "receiving", "got": {"1": len(one), "2": 10}}
    assert photos.part(PID, 2, 10, two[10:]) == len(two)
    rec = photos.load(PID)
    assert rec["state"] == "ready" and [s["read"] for s in rec["shots"]] == ["wait", "wait"]
    assert folders(photos.in_root()) == []
    assert photos.got(PID) == {"state": "ready", "got": {"1": len(one), "2": len(two)}}
    with open(photos.shot_path(PID, 2), "rb") as f:
        assert f.read() == two
    assert [r["id"] for r in photos.all_sets()] == [PID]


def test_same_id_twice_is_one_set():
    one, two = jpeg(pad=100), jpeg(pad=200)
    want = body(len(one), len(two))
    photos.new(PID, want)
    photos.part(PID, 1, 0, one[:40])
    assert photos.new(PID, want)["state"] == "receiving"
    assert photos.got(PID)["got"] == {"1": 40, "2": 0}
    photos.part(PID, 1, 40, one[40:])
    photos.part(PID, 2, 0, two)
    assert photos.new(PID, want)["state"] == "ready"
    assert [r["id"] for r in photos.all_sets()] == [PID] and folders(photos.in_root()) == []


def test_wrong_declared_size_restarts_only_that_shot():
    one, two = jpeg(pad=100), jpeg(pad=200)
    photos.new(PID, body(len(one), len(two) + 5))
    photos.part(PID, 1, 0, one)
    photos.part(PID, 2, 0, two[:40])
    photos.new(PID, body(len(one), len(two)))
    assert photos.got(PID)["got"] == {"1": len(one), "2": 0}
    photos.part(PID, 2, 0, two)
    assert photos.load(PID)["state"] == "ready"


def test_wrong_offset_says_where_to_resume():
    one = jpeg(pad=100)
    photos.new(PID, body(len(one), len(one)))
    photos.part(PID, 1, 0, one[:40])
    assert refused(409, "offset", photos.part, PID, 1, 10, one[10:]).extra["got"] == 40
    photos.part(PID, 1, 40, one[40:])
    assert refused(409, "offset", photos.part, PID, 1, 0, one).extra["got"] == len(one)
    photos.part(PID, 2, 0, one)
    assert refused(409, "offset", photos.part, PID, 2, 0, one).extra["got"] == len(one)      # 답이 끊긴 마지막 조각


def test_dropped_set_does_not_come_back():
    one = jpeg(pad=100)
    photos.new(PID, body(len(one)))
    photos.part(PID, 1, 0, one[:40])
    photos.drop(PID)
    for fn, args, kw in ((photos.part, (PID, 1, 40, one[40:]), {}), (photos.new, (PID, body(len(one))), {}),
                         (photos.put, (PID, 1, one), {}), (photos.commit, (PID,), {"want": "memo", "src": "file"})):
        refused(410, "gone", fn, *args, **kw)
    assert photos.got(PID) == {"state": "gone", "got": {}}
    assert folders(photos.in_root()) == [] and folders(photos.root()) == []


def test_drop_removes_a_ready_set():
    send(PID, jpeg(pad=10))
    photos.drop(PID)
    assert photos.load(PID) is None and photos.all_sets() == [] and folders(photos.root()) == []
    photos.drop(PID)                                                    # 두 번 눌러도 된다
    assert photos.got(PID)["state"] == "gone"


def test_broken_shot_is_named_and_nothing_stands():
    good, bad = jpeg(pad=10), b"this is not a picture at all"
    photos.new(PID, body(len(good), len(bad)))
    photos.part(PID, 1, 0, good)
    err = refused(415, "shot", photos.part, PID, 2, 0, bad)
    assert "사진 2" in err.message
    assert photos.load(PID) is None and folders(photos.root()) == []
    assert photos.got(PID)["got"] == {"1": len(good), "2": 0}           # 다시 보낼 수 있다


def test_limits(monkeypatch):
    refused(413, "many", photos.new, PID, body(*[100] * 21))
    refused(413, "big", photos.new, PID, body(10 * 1024 * 1024 + 1))
    refused(413, "many", photos.put, PID, 21, jpeg())
    refused(413, "big", photos.put, PID, 1, jpeg(pad=10 * 1024 * 1024))
    refused(413, "big", photos.part, PID, 1, 0, b"\0" * (4 * 1024 * 1024 + 1))
    for i in range(10):
        photos.new(f"{i:032x}", body(*[100] * 20))                      # 하루 200장
    refused(429, "day", photos.new, PID, body(100))
    refused(429, "day", photos.put, PID, 1, jpeg())
    photos.drop(f"{0:032x}")
    refused(429, "day", photos.new, PID, body(100))                     # 지워도 그날 몫은 안 돌아온다
    photos.new(f"{1:032x}", body(*[100] * 20))                          # 받던 것을 다시 부르는 것은 새 장수가 아니다


def test_no_room_is_507(monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(10 ** 12, 10 ** 12, 1024))
    assert refused(507, "disk", photos.new, PID, body(100)).message == "PC 의 디스크가 가득 찼다."
    refused(507, "disk", photos.put, PID, 1, jpeg())


@pytest.mark.parametrize("body_", [None, {}, {"want": "x", "shots": [{"n": 1, "size": 1}]}, {"want": "memo", "shots": []},
                                   {"want": "memo", "shots": [{"n": 1, "size": 0}]},
                                   {"want": "memo", "shots": [{"n": 1, "size": 5}, {"n": 1, "size": 5}]},
                                   {"want": "memo", "shots": [{"n": True, "size": 5}]},
                                   {"want": "memo", "to": "../x", "shots": [{"n": 1, "size": 5}]}])
def test_bad_input_is_400(body_):
    refused(400, "input", photos.new, PID, body_)
    refused(400, "input", photos.new, "../etc", body(5))


@pytest.mark.parametrize("given", ["", "tomorrow", "nonsense", "2027-13-45T99:00:00"])
def test_future_or_missing_time_is_the_time_it_came(given):
    now = time.time()
    at = stamp(now + DAY) if given == "tomorrow" else given
    rec = photos.new(PID, body(10, at=at), now=now)
    assert rec["at"] == rec["shots"][0]["at"] == stamp(now)


def test_past_time_is_kept():
    at = stamp(time.time() - 3 * DAY)
    assert photos.new(PID, body(10, at=at))["at"] == at


def test_heic_without_the_tool_says_why(monkeypatch):
    heic = b"\0\0\0\x18ftypheic" + b"\0" * 40
    monkeypatch.setattr(sessionchat, "heif_to_jpeg", lambda data: None)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    err = refused(415, "heic", photos.put, PID, 1, heic)
    assert "heif-convert" in err.message and "사진 1" in err.message
    assert photos.load(PID) is None and photos.got(PID)["state"] == "none"


def test_heic_is_converted_on_the_way_in(monkeypatch):
    heic, out = b"\0\0\0\x18ftypheic" + b"\0" * 40, jpeg(pad=5)
    monkeypatch.setattr(sessionchat, "heif_to_jpeg", lambda data: out)
    photos.put(PID, 1, heic)
    photos.new(OTHER, body(len(heic)))
    photos.part(OTHER, 1, 0, heic)
    photos.commit(PID, want="memo", src="file")
    for pid in (PID, OTHER):
        with open(photos.shot_path(pid, 1), "rb") as f:
            assert f.read() == out
    assert refused(409, "offset", photos.part, OTHER, 1, 0, heic).extra["got"] == len(heic)   # 보낸 쪽이 아는 크기


def test_long_edge_over_3000_is_shrunk(monkeypatch):
    small = jpeg(3000, 2000)

    def shrink(src, dst, edge, timeout=0):
        assert edge == 3000 and imgcap.info(src)[1] == 4000
        with open(dst, "wb") as f:
            f.write(small)
        return True

    monkeypatch.setattr(imgcap, "shrink", shrink)
    photos.put(PID, 1, jpeg(4000, 3000))
    photos.commit(PID, want="memo", src="file")
    with open(photos.shot_path(PID, 1), "rb") as f:
        assert f.read() == small


def test_put_any_order_overwrites_and_commit_stands():
    one, two, new_two = jpeg(pad=1), jpeg(pad=2), jpeg(pad=3)
    photos.put(PID, 2, two)
    assert "사진 1" in refused(409, "missing", photos.commit, PID, want="meeting", src="file").message
    photos.put(PID, 1, one, at=stamp(time.time() - 500))
    photos.put(PID, 2, new_two)
    assert photos.load(PID) is None and folders(photos.root()) == []
    rec = photos.commit(PID, want="meeting", to="20260101-101010-x", src="share")
    assert (rec["state"], rec["want"], rec["to"], rec["from"], rec["until"]) == (
        "ready", "meeting", "20260101-101010-x", "share", 0)
    assert rec["at"] == rec["shots"][0]["at"] < rec["shots"][1]["at"]
    assert [s["n"] for s in rec["shots"]] == [1, 2]
    with open(photos.shot_path(PID, 2), "rb") as f:
        assert f.read() == new_two
    assert photos.commit(PID, want="memo", src="file") == rec == photos.load(PID)
    refused(409, "late", photos.put, PID, 3, one)
    assert folders(photos.in_root()) == []


def test_commit_checks_its_words():
    photos.put(PID, 1, jpeg())
    refused(400, "input", photos.commit, PID, want="x", src="file")
    refused(400, "input", photos.commit, PID, want="memo", src="mail")
    refused(400, "input", photos.commit, PID, want="memo", src="file", to="nope")
    refused(404, "photo", photos.commit, OTHER, want="memo", src="file")


def test_a_set_that_could_not_move_is_moved_on_the_next_call(monkeypatch):
    """다 받은 뒤 옮기기 전에 죽었다 — 폰이 다시 `new` 를 부르면 선다."""
    one = jpeg(pad=10)
    real = os.rename

    def broken(src, dst):
        if str(dst).startswith(photos.root()):
            raise OSError(errno.EIO, "x")
        return real(src, dst)

    photos.new(PID, body(len(one)))
    monkeypatch.setattr(os, "rename", broken)
    with pytest.raises(OSError):
        photos.part(PID, 1, 0, one)
    assert photos.load(PID) is None
    monkeypatch.setattr(os, "rename", real)
    assert photos.new(PID, body(len(one)))["state"] == "ready"
    assert photos.load(PID) is not None and folders(photos.in_root()) == []


def test_moving_across_filesystems_copies_then_renames(monkeypatch):
    real = os.rename

    def cross(src, dst):
        if str(src).startswith(photos.in_root()) and str(dst).startswith(photos.root()):
            raise OSError(errno.EXDEV, "x")
        return real(src, dst)

    monkeypatch.setattr(os, "rename", cross)
    rec = send(PID, jpeg(pad=10))
    assert rec["state"] == "ready" and folders(photos.in_root()) == []
    assert os.listdir(photos.root()) == [PID]


def test_folder_without_json_is_not_a_set_and_goes_after_a_day():
    for top in (photos.root(), photos.in_root()):
        os.makedirs(os.path.join(top, PID))
    assert photos.load(PID) is None and photos.all_sets() == []
    photos.prune(time.time())
    assert folders(photos.root()) == folders(photos.in_root()) == [PID]
    for top in (photos.root(), photos.in_root()):
        age(os.path.join(top, PID), 2)
    photos.prune(time.time())
    assert folders(photos.root()) == folders(photos.in_root()) == []


def test_broken_json_of_a_stood_set_is_kept():
    send(PID, jpeg())
    with open(os.path.join(photos.root(), PID, "photo.json"), "w") as f:
        f.write("{")
    assert photos.load(PID) is None and photos.all_sets() == []
    age(os.path.join(photos.root(), PID), 400)
    photos.prune(time.time())
    assert folders(photos.root()) == [PID]


def test_prune_keeps_what_moved_within_seven_days():
    one = jpeg(pad=100)
    for pid, days in ((PID, 8), (OTHER, 6)):
        photos.new(pid, body(len(one), len(one)))
        photos.part(pid, 1, 0, one)
        age(os.path.join(photos.in_root(), pid), days)
    photos.prune(time.time())
    assert folders(photos.in_root()) == [OTHER]
    assert photos.got(PID)["state"] == "none"


def test_prune_forgets_a_drop_mark_after_14_days():
    photos.drop(PID)
    photos.prune(time.time() + 13 * DAY)
    refused(410, "gone", photos.new, PID, body(5))
    photos.prune(time.time() + 15 * DAY)
    assert photos.new(PID, body(5))["state"] == "receiving"


def test_update_writes_unless_told_not_to():
    send(PID, jpeg())

    def touch(rec):
        rec["told"] = 1

    assert photos.update(PID, touch)["told"] == 1 and photos.load(PID)["told"] == 1

    def refuse(rec):
        rec["told"] = 9
        return False

    photos.update(PID, refuse)
    assert photos.load(PID)["told"] == 1
    assert photos.update(OTHER, touch) is None


def test_lock_reenters_in_one_thread_and_shuts_out_others():
    seen = []

    def other():
        with photos.locked():
            seen.append("other")

    with photos.locked():
        with photos.locked():
            t = threading.Thread(target=other)
            t.start()
            t.join(0.3)
            assert t.is_alive() and seen == []
        t.join(0.1)
        assert seen == []                                               # 안쪽만 나온 것으로는 안 풀린다
    t.join(5)
    assert seen == ["other"]


def test_lock_holds_across_processes(tmp_path):
    import fcntl
    with photos.locked():
        fd = os.open(os.path.join(photos.in_root(), ".lock"), os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)


def test_save_text_marks_it_done_and_edited():
    send(PID, jpeg(), jpeg())
    assert photos.text(PID, 1) == ""
    rec = photos.save_text(PID, 1, "첫 줄\r\n둘째 줄")
    assert photos.text(PID, 1) == "첫 줄\n둘째 줄"
    assert (rec["shots"][0]["read"], rec["shots"][1]["read"]) == ("done", "wait")
    assert rec["shots"][0]["edited"][:4] == stamp(time.time())[:4] and photos.load(PID) == rec
    assert photos.save_text(PID, 3, "x") is None and photos.save_text(OTHER, 1, "x") is None
    assert photos.shot_path(PID, 3) is None and photos.shot_path(OTHER, 1) is None and photos.text("..", 1) == ""


def test_save_text_refuses_to_cover_a_text_that_changed_meanwhile():
    """`was` 는 고치기 시작한 글의 지문이다 — 그새 화면에 보일 글이 달라졌으면 안 적는다."""
    send(PID, jpeg(), jpeg())
    start = photos.sum_of("")
    photos.save_text(PID, 1, "남의 글", was=start)
    with pytest.raises(photos.Refused) as e:
        photos.save_text(PID, 1, "내 글", was=start)
    assert (e.value.code, e.value.word, photos.text(PID, 1)) == (409, "changed", "남의 글")
    assert photos.save_text(PID, 1, "내 글", was=photos.sum_of("남의 글")) and photos.text(PID, 1) == "내 글"
    # 답을 못 받고 다시 보낸 것은 잃을 것이 없다
    assert photos.save_text(PID, 1, "내 글", was=start)
    # 지문 없이 온 것(스크립트 없는 폼)은 그대로 받는다
    assert photos.save_text(PID, 1, "덮는 글") and photos.text(PID, 1) == "덮는 글"
    # 글이 되기 전의 사진은 화면에 빈 글로 보인다 — 세션이 쓰다 만 파일이 있어도 같다
    photos.save_text(PID, 2, "쓰는 중인 글")
    photos.update(PID, lambda r: r["shots"][1].update(read="run"))
    assert photos.save_text(PID, 2, "손으로 적은 글", was=start) and photos.text(PID, 2) == "손으로 적은 글"


def test_marks_counts_only_the_two_marks():
    words = "[[못 읽음]] [[?입고]] [[?검수]] (?) [못 읽음] [[?]] [[못읽음]] [[못 읽음]]"
    assert photos.marks(words) == (2, 2)
    assert photos.marks("") == (0, 0)


def test_title_strips_marks():
    send(PID, jpeg(), jpeg())
    rec = photos.load(PID)
    assert photos.title(rec) == f"{rec['at'][11:16]} 에 찍은 사진 2장"
    photos.save_text(PID, 2, "뒤 장")
    assert photos.title(rec) == "뒤 장"
    photos.save_text(PID, 1, "\n  [[못 읽음]]\n[[?입고]] 화면 [[못 읽음]]\n셋째")
    assert photos.title(rec) == "입고 화면"
    photos.save_text(PID, 1, "가" * 60)
    assert photos.title(rec) == "가" * 40


def test_photo_json_is_the_spec_shape():
    send(PID, jpeg())
    with open(os.path.join(photos.root(), PID, "photo.json"), encoding="utf-8") as f:
        rec = json.load(f)
    assert {"v", "id", "at", "from", "phone", "state", "shots", "want", "until", "to", "from_to", "no", "sum", "why",
            "told", "run"} <= rec.keys()
    assert set(rec["shots"][0]) == {"n", "at", "size", "read", "edited"}


# ── 지운 것은 되살아나지 않는다 ──────────────────────────────────────────────


def mark_gone(pid):
    """`drop` 이 표시만 쓰고 죽은 자리."""
    os.makedirs(photos.in_root(), exist_ok=True)
    with open(os.path.join(photos.in_root(), pid + ".gone"), "w", encoding="utf-8") as f:
        json.dump({"came": stamp(time.time()), "shots": 1}, f)


def test_a_drop_that_died_after_the_mark_is_not_revived(monkeypatch):
    send(PID, jpeg())
    real = os.rename

    def stuck(src, dst):
        if str(dst).startswith(photos.root()):
            raise OSError(errno.EIO, "x")
        return real(src, dst)

    photos.new(OTHER, body(len(jpeg())))
    monkeypatch.setattr(os, "rename", stuck)
    with pytest.raises(OSError):
        photos.part(OTHER, 1, 0, jpeg())                                # 다 받고 못 옮긴 채로 남는다
    monkeypatch.setattr(os, "rename", real)
    mark_gone(PID)
    mark_gone(OTHER)
    assert photos.load(PID) is None and photos.all_sets() == [] and photos.shot_path(PID, 1) is None
    photos.prune(time.time())
    assert folders(photos.root()) == [] and folders(photos.in_root()) == []
    assert photos.load(OTHER) is None


def test_a_drop_that_could_not_delete_is_finished_by_prune(monkeypatch):
    send(PID, jpeg())
    with monkeypatch.context() as m:
        m.setattr(shutil, "rmtree", lambda *a, **k: None)
        photos.drop(PID)
    assert photos.load(PID) is None and photos.all_sets() == []
    with monkeypatch.context() as m:
        m.setattr(shutil, "rmtree", lambda *a, **k: None)
        photos.prune(time.time() + 15 * DAY)
    refused(410, "gone", photos.new, PID, body(5))                      # 폴더가 남으면 표시도 남는다
    photos.prune(time.time() + 15 * DAY)
    assert os.listdir(photos.root()) == [] and folders(photos.in_root()) == []
    assert photos.got(PID)["state"] == "none"


def test_drop_removes_the_set_it_moved_aside():
    send(PID, jpeg())
    aside = os.path.join(photos.root(), f".broken-{PID}-1")
    other = os.path.join(photos.root(), f".broken-{OTHER}-1")
    os.makedirs(aside)
    os.makedirs(other)
    photos.drop(PID)
    assert os.listdir(photos.root()) == [os.path.basename(other)]


# ── 한 번 못 읽은 것은 없는 것이 아니다 ──────────────────────────────────────


def fail_read(monkeypatch, pid, err):
    """`pid` 의 `photo.json` 을 여는 것만 `err` 로 진다."""
    real = open

    def flaky(path, *a, **k):
        if str(path).endswith(os.path.join(pid, "photo.json")):
            raise OSError(err, "x")
        return real(path, *a, **k)

    monkeypatch.setattr(photos, "open", flaky, raising=False)


@pytest.mark.parametrize("err", [errno.EMFILE, errno.EIO])
def test_one_failed_read_keeps_the_bytes_and_the_list(monkeypatch, err):
    one = jpeg(pad=100)
    want = body(len(one), len(one))
    photos.new(PID, want)
    photos.part(PID, 1, 0, one[:40])
    with monkeypatch.context() as m:
        fail_read(m, PID, err)
        with pytest.raises(OSError):
            photos.new(PID, want)
    assert photos.got(PID)["got"] == {"1": 40, "2": 0}
    photos.put(OTHER, 1, one)
    with monkeypatch.context() as m:
        fail_read(m, OTHER, err)
        with pytest.raises(OSError):
            photos.put(OTHER, 2, one)
    photos.put(OTHER, 2, one)
    assert [s["n"] for s in photos.commit(OTHER, want="memo", src="file")["shots"]] == [1, 2]


def test_one_unreadable_set_does_not_hide_or_delete_the_others(monkeypatch):
    send(PID, jpeg())
    send(OTHER, jpeg())
    fail_read(monkeypatch, PID, errno.EIO)
    assert [r["id"] for r in photos.all_sets()] == [OTHER]
    photos.new("c" * 32, body(5))                                       # 하루 장수를 세다 넘어진 것 없이 받는다
    age(os.path.join(photos.root(), PID), 30)
    photos.prune(time.time())
    assert PID in folders(photos.root())


def test_a_stat_that_fails_is_not_a_missing_photo_json(monkeypatch):
    send(PID, jpeg())
    photos.new(OTHER, body(5))
    stood, taking = os.path.join(photos.root(), PID), os.path.join(photos.in_root(), OTHER)
    age(stood, 3)
    age(taking, 3)
    real = os.stat

    def flaky(path, *a, **k):
        if str(path).endswith("photo.json"):
            raise OSError(errno.EIO, "x")
        return real(path, *a, **k)

    with monkeypatch.context() as m:
        fail_read(m, PID, errno.EIO)
        fail_read(m, OTHER, errno.EIO)
        m.setattr(os, "stat", flaky)
        photos.prune(time.time())
    assert os.path.isdir(stood) and os.path.isdir(taking)


# ── JPEG 와 HEIC 만 ─────────────────────────────────────────────────────────


HEIC = b"\0\0\0\x18ftypheic" + b"\0" * 40
PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 40, 30) + b"\x08\x02\0\0\0" + b"\0" * 4
WEBP = b"RIFF\x20\0\0\0WEBPVP8 " + b"\0" * 10 + struct.pack("<HH", 40, 30) + b"\0" * 8


@pytest.mark.parametrize("data", [PNG, WEBP, PNG + b"\0" * (10 * 1024 * 1024)], ids=["png", "webp", "big-png"])
def test_only_jpeg_and_heic_are_taken(data):
    assert refused(415, "shot", photos.put, PID, 2, data).message == "사진 2은 JPEG 가 아니다"
    if len(data) > 1000:
        return
    photos.new(OTHER, body(len(jpeg()), len(data)))
    photos.part(OTHER, 1, 0, jpeg())
    assert refused(415, "shot", photos.part, OTHER, 2, 0, data).message == "사진 2은 JPEG 가 아니다"
    assert photos.load(OTHER) is None and photos.got(OTHER)["got"]["2"] == 0


def test_converted_heic_over_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(sessionchat, "heif_to_jpeg", lambda data: jpeg(pad=10 * 1024 * 1024))
    refused(413, "big", photos.put, PID, 1, HEIC)
    photos.new(OTHER, body(len(HEIC)))
    refused(413, "big", photos.part, OTHER, 1, 0, HEIC)
    assert photos.got(OTHER)["got"] == {"1": 0} and photos.load(OTHER) is None


# ── 바꾸는 동안 남은 서지 않는다 ────────────────────────────────────────────


def meanwhile(monkeypatch, other):
    """HEIC 를 바꾸는 첫 번에 `other` 를 딴 스레드에서 돌리고 끝나기를 기다린다 — 잠금을 쥐고 바꾸면 안 끝난다."""
    seen = {}

    def run():
        try:
            seen["got"] = other()
        except Exception as e:  # noqa: BLE001 — 시험이 본다
            seen["err"] = e

    def convert(data):
        if "thread" not in seen:
            seen["thread"] = threading.Thread(target=run, daemon=True)
            seen["thread"].start()
            seen["thread"].join(5)
            seen["blocked"] = seen["thread"].is_alive()
        return jpeg(pad=5)

    monkeypatch.setattr(sessionchat, "heif_to_jpeg", convert)
    return seen


def test_converting_does_not_stop_other_sets(monkeypatch):
    seen = meanwhile(monkeypatch, lambda: photos.new(OTHER, body(5))["state"])
    photos.new(PID, body(len(HEIC)))
    assert photos.part(PID, 1, 0, HEIC) == len(HEIC)
    assert seen["blocked"] is False and seen["got"] == "receiving"
    assert photos.load(PID)["state"] == "ready"


def test_drop_while_converting_throws_the_photo_away(monkeypatch):
    seen = meanwhile(monkeypatch, lambda: photos.drop(PID))
    photos.new(PID, body(len(HEIC)))
    refused(410, "gone", photos.part, PID, 1, 0, HEIC)
    assert seen["blocked"] is False
    assert photos.load(PID) is None and folders(photos.root()) == [] and folders(photos.in_root()) == []


def test_the_same_last_part_twice_is_one_set(monkeypatch):
    seen = meanwhile(monkeypatch, lambda: photos.part(PID, 1, 0, HEIC))
    photos.new(PID, body(len(HEIC)))
    assert photos.part(PID, 1, 0, HEIC) == len(HEIC)
    assert seen["blocked"] is False and seen["err"].word == "offset" and seen["err"].extra["got"] == len(HEIC)
    assert [r["id"] for r in photos.all_sets()] == [PID] and os.listdir(photos.root()) == [PID]
    assert folders(photos.in_root()) == []


def real_jpeg(tmp_path, w, h):
    out = tmp_path / f"{w}x{h}.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}", "-frames:v", "1", "-y", str(out)], check=True)
    return out.read_bytes()


def stood(data):
    photos.put(PID, 1, data)
    photos.commit(PID, want="memo", src="file")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 없음")
def test_small_copy_is_made_once_and_leaves_with_the_set(tmp_path):
    stood(real_jpeg(tmp_path, 1200, 900))
    small = photos.small_path(PID, 1)
    assert small == os.path.join(photos.root(), PID, "small", "1.jpg")
    assert imgcap.info(small)[1:3] == (640, 480) and imgcap.info(photos.shot_path(PID, 1))[1:3] == (1200, 900)
    made = os.stat(small).st_mtime_ns
    assert photos.small_path(PID, 1) == small and os.stat(small).st_mtime_ns == made
    assert sorted(os.listdir(photos.root())) == [PID]           # 짓던 자리가 안 남는다
    assert photos.small_path(PID, 2) is None
    photos.drop(PID)
    assert photos.small_path(PID, 1) is None and folders(photos.root()) == []


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 없음")
def test_small_copy_of_a_set_dropped_meanwhile_is_not_left(tmp_path, monkeypatch):
    stood(real_jpeg(tmp_path, 1200, 900))
    real = imgcap.shrink

    def shrink(*a):
        done = real(*a)
        photos.drop(PID)
        return done
    monkeypatch.setattr(imgcap, "shrink", shrink)
    assert photos.small_path(PID, 1) is None and folders(photos.root()) == []


def test_no_small_copy_gives_the_original(monkeypatch):
    stood(jpeg(pad=10))
    assert photos.small_path(PID, 1) == photos.shot_path(PID, 1)        # 이미 작다
    monkeypatch.setattr(imgcap, "shrink", lambda *a: False)             # ffmpeg 가 없거나 졌다
    assert photos.small_path(PID, 1) == photos.shot_path(PID, 1)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 없음")
def test_backup_leaves_the_small_copies(tmp_path, monkeypatch):
    stood(real_jpeg(tmp_path, 1200, 900))
    photos.small_path(PID, 1)
    monkeypatch.setattr(state_backup, "BACKUP_DIR", str(tmp_path / "backup"))
    tracker.connect().close()
    out = state_backup.backup(targets=[("db", "tracker.db", tracker.DB_PATH, state_backup.VERIFY_TABLES),
                                       ("tree", "photos", photos.root(), ())])
    assert sorted(os.listdir(os.path.join(out, "photos", PID))) == ["1.jpg", "photo.json"]
