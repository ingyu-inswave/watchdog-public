"""바로 녹음한 생각의 저장소(`thoughts`, 이슈 #20744). 자리는 `isolate.py` 가 tmp 로 돌린다."""
import errno
import hashlib
import json
import os
import struct
import time

import pytest

import apprec
import thoughts
import tracker

INBOX = "inbox"


def ogg_page(granule, payload=b"x" * 10):
    return b"OggS" + struct.pack("<BBqIIIB", 0, 0, granule, 1, 0, 0, 1) + bytes([len(payload)]) + payload


OGG = ogg_page(0) + ogg_page(48000 * 21)


def received(data=OGG, at="261226_101010", now=None):
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "q.ogg", "title": "",
                      "kind": "quick", "src": "quick", "at": at}, "폰 1", now=now)["id"]
    return apprec.part(rid, 0, data)


def made(data=OGG, text="생각", at="261226_101010", now=None):
    rec = received(data, at, now)
    assert apprec.finish(rec["id"], lambda r: thoughts.make(r, text))["doc"] == "quick/" + rec["id"]
    return rec["id"]


def path(rid, *parts):
    return os.path.join(thoughts.QUICK_DIR, rid, *parts)


def read(p):
    with open(p, "rb") as f:
        return f.read()


def inbox(tmp_path):
    return str(tmp_path / INBOX)


def test_make_writes_the_shared_shape():
    now = time.time()
    rid = made(now=now)
    meta = thoughts.load_meta(rid)
    assert {k: v for k, v in meta.items() if k != "made"} == {
        "id": rid, "at": int(time.mktime((2026, 12, 26, 10, 10, 10, 0, 0, -1))), "secs": 21, "arrived": int(now),
        "phone": "폰 1", "ext": ".ogg", "memos": []}
    assert type(meta["made"]) is int and abs(meta["made"] - now) < 60
    assert sorted(os.listdir(path(rid))) == ["audio.ogg", "meta.json", "text.txt"]
    assert thoughts.audio_file(rid) == path(rid, "audio.ogg") and read(path(rid, "audio.ogg")) == OGG
    assert apprec.audio_path(apprec.load(rid)) is not None              # 받은 자리의 소리는 수거기가 지운다


def test_unknown_and_odd_ids():
    for rid in ("e" * 32, "../x", "", None, "a" * 33, "a" * 32 + "\n"):
        assert thoughts.load_meta(rid) is None and thoughts.read_text(rid) is None and thoughts.audio_file(rid) is None
        assert thoughts.delete(rid, "/nowhere") is False and thoughts.add_memo(rid, "m", "a") is False
        thoughts.drop_memo(rid, "m")
    assert thoughts.all_items() == [] and not os.path.exists(thoughts.QUICK_DIR)


@pytest.mark.parametrize("dies", ["os.link", "text", "meta.json"])
def test_make_resumes_after_a_crash(monkeypatch, dies):
    """`meta.json` 이 없으면 다 만든 것이 아니다 — 같은 폴더 위에서 다시 만들어도 글과 소리가 온전하다."""
    rec = received()
    os.makedirs(path(rec["id"]))
    for name in ("audio.ogg", "audio.ogg.tmp", "text.txt.tmp"):         # 베끼다 만 것
        with open(path(rec["id"], name), "w") as f:
            f.write("반쪽")
    real = os.replace

    class Killed(BaseException):
        pass

    def replace(src, dst):
        real(src, dst)
        if (dies, os.path.basename(dst)) in (("os.link", "audio.ogg"), ("text", "text.txt")):
            raise Killed
        if dies == "meta.json" and os.path.basename(dst) == "meta.json":
            os.remove(dst)
            raise Killed
    monkeypatch.setattr(thoughts.os, "replace", replace)
    with pytest.raises(Killed):
        apprec.finish(rec["id"], lambda r: thoughts.make(r, "앞 글"))
    monkeypatch.setattr(thoughts.os, "replace", real)
    assert thoughts.load_meta(rec["id"]) is None and thoughts.all_items() == []
    assert apprec.load(rec["id"])["state"] == "queued"
    apprec.finish(rec["id"], lambda r: thoughts.make(r, "글"))
    assert thoughts.read_text(rec["id"]) == "글" and read(thoughts.audio_file(rec["id"])) == OGG
    assert sorted(os.listdir(path(rec["id"]))) == ["audio.ogg", "meta.json", "text.txt"]


def test_make_keeps_what_is_already_there():
    """다 만들고 `done` 을 못 적은 채 죽었다 — 다시 불러도 앞의 것을 덮지 않는다. 받은 자리의 소리가 없어도 된다."""
    rec = received()
    thoughts.make(rec, "글")
    thoughts.add_memo(rec["id"], "m1", "계정")
    os.remove(apprec.audio_path(rec))
    assert thoughts.make(rec, "다른 글") == "quick/" + rec["id"]
    assert thoughts.read_text(rec["id"]) == "글" and len(thoughts.load_meta(rec["id"])["memos"]) == 1


def test_make_copies_when_it_cannot_link(monkeypatch):
    def no_link(*_a, **_k):
        raise OSError(errno.EXDEV, "x")
    monkeypatch.setattr(thoughts.os, "link", no_link)
    rid = made()
    assert read(thoughts.audio_file(rid)) == OGG
    assert not os.path.samefile(thoughts.audio_file(rid), apprec.audio_path(apprec.load(rid)))


def test_make_without_the_sound_raises():
    rec = received()
    os.remove(apprec.audio_path(rec))
    with pytest.raises(OSError):
        thoughts.make(rec, "글")
    assert thoughts.load_meta(rec["id"]) is None


def test_prune_keeps_quick():
    now = time.time()
    done, gone = made(), made(b"other", now=now)
    thoughts.delete(gone, "/nowhere")
    half = apprec.new({"sha256": "a" * 64, "size": 9, "name": "q.ogg", "title": "", "kind": "quick", "src": "quick", "at": ""},
                      "폰", now=now)["id"]
    assert apprec.prune(now=now + 400 * 86400) == 1 and apprec.load(half) is None
    assert apprec.load(done)["state"] == "done" and thoughts.read_text(done) == "생각" and thoughts.audio_file(done)
    assert [r["id"] for r in apprec.all_recs(deleted=True) if r["state"] == "deleted"] == [gone]


def test_ogg_secs(tmp_path):
    def secs(data):
        p = tmp_path / "x.ogg"
        p.write_bytes(data)
        return thoughts.ogg_secs(str(p))
    assert secs(OGG) == 21
    assert secs(OGG + ogg_page(-1)) == 21                               # 끝난 묶음이 없는 쪽은 자리를 말하지 않는다
    assert secs(ogg_page(0) + ogg_page(48000 * 5, b"z" * 200) * 2000) == 5
    assert secs(OGG + b"OggS\x00") == 21                                # 끊긴 꼬리
    for data in (b"", b"\x00\x00\x00\x18ftypM4A " + b"0" * 100, b"OggS", b"x" + OGG):
        assert secs(data) is None
    assert thoughts.ogg_secs(str(tmp_path / "none.ogg")) is None


def test_at_secs_falls_back_to_the_arrival():
    assert thoughts.at_secs({"at": "261226_101010", "created": 5.9}) == int(time.mktime((2026, 12, 26, 10, 10, 10, 0, 0, -1)))
    for at in ("", "999999_999999", "261301_101010"):
        assert thoughts.at_secs({"at": at, "created": 5.9}) == 5


def test_all_items_newest_first_and_cached(monkeypatch):
    old = made(b"1", "앞", "261224_090000")
    new = made(b"2", "뒤", "261226_090000")
    mid = made(b"3", "가운데", "261225_090000")
    items = thoughts.all_items()
    assert [(i["id"], i["text"]) for i in items] == [(new, "뒤"), (mid, "가운데"), (old, "앞")]
    items[0]["memos"].append("부른 쪽이 고친 것")
    opened = []
    real = open
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: opened.append(str(p)) or real(p, *a, **k))
    assert thoughts.all_items()[0]["memos"] == [] and [p for p in opened if thoughts.QUICK_DIR in p] == []
    with real(path(mid, "text.txt"), "w", encoding="utf-8") as f:
        f.write("고친 글")
    os.utime(path(mid, "text.txt"), (1, 1))
    assert [i["text"] for i in thoughts.all_items()] == ["뒤", "고친 글", "앞"]
    assert {p for p in opened if thoughts.QUICK_DIR in p} == {path(mid, "meta.json"), path(mid, "text.txt")}
    thoughts.add_memo(old, "m1", "계정")
    assert thoughts.all_items()[2]["memos"][0]["mid"] == "m1"
    thoughts.delete(new, "/nowhere")
    assert [i["id"] for i in thoughts.all_items()] == [mid, old]


def test_all_items_skips_broken_and_foreign():
    rid = made()
    os.makedirs(path("b" * 32))
    os.makedirs(path("이름"))
    os.makedirs(path("c" * 32))
    with open(path("c" * 32, "meta.json"), "w") as f:
        f.write("{")
    assert [i["id"] for i in thoughts.all_items()] == [rid]


def test_memos_are_a_list():
    rid = made()
    assert thoughts.add_memo(rid, "20261226-101010", "이름", now=7.9) is True
    assert thoughts.add_memo(rid, "20261226-111111", "이름") is True
    assert thoughts.add_memo(rid, "20261226-101010", "다른 이름") is True         # 같은 메모는 한 번만 선다
    memos = thoughts.load_meta(rid)["memos"]
    assert memos[0] == {"mid": "20261226-101010", "at": 7, "who": "이름"} and len(memos) == 2
    thoughts.drop_memo(rid, "20261226-101010")
    thoughts.drop_memo(rid, "없는 것")
    assert [m["mid"] for m in thoughts.load_meta(rid)["memos"]] == ["20261226-111111"]


def test_delete_without_a_record_removes_the_folder(tmp_path):
    """백업에서 되살린 것은 받은 기록이 없다."""
    rid = made()
    apprec._remove(rid)
    assert thoughts.delete(rid, inbox(tmp_path)) is True and not os.path.exists(path(rid))
    assert thoughts.delete(rid, inbox(tmp_path)) is False


@pytest.mark.parametrize("state", ["done", "text"])
@pytest.mark.parametrize("after", [0, 1, 2])
def test_delete_killed_midway_can_be_pressed_again(monkeypatch, tmp_path, state, after):
    """지우다 죽어도 목록에 남아 다시 지울 수 있고, 그 사이에 폰이 다시 보내도 새로 받지 않는다. `text` 는 폴더를 다 만들고
    `done` 을 못 적은 것이다."""
    rec = received()
    thoughts.make(rec, "글")
    rid = rec["id"]
    apprec.update(rid, state=state, doc="quick/" + rid if state == "done" else "")
    real, left = os.remove, [after]

    class Killed(BaseException):
        pass

    def remove(p):
        if thoughts.QUICK_DIR in str(p):
            if not left[0]:
                raise Killed
            left[0] -= 1
        real(p)
    monkeypatch.setattr(os, "remove", remove)
    with pytest.raises(Killed):
        thoughts.delete(rid, inbox(tmp_path))
    monkeypatch.setattr(os, "remove", real)
    assert [i["id"] for i in thoughts.all_items()] == [rid]
    again = {"sha256": hashlib.sha256(OGG).hexdigest(), "size": len(OGG), "name": "q.ogg", "title": "", "kind": "quick",
             "src": "quick", "at": ""}
    assert apprec.new(again, "폰")["state"] == "deleted"
    assert thoughts.delete(rid, inbox(tmp_path)) is True
    assert thoughts.all_items() == [] and not os.path.exists(path(rid)) and apprec.new(again, "폰")["state"] == "deleted"


def test_delete_leaves_a_meeting_recording_alone(tmp_path):
    data = b"meeting"
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "a.m4a", "title": "",
                      "kind": "meeting", "src": "share", "at": ""}, "폰")["id"]
    assert thoughts.delete(rid, inbox(tmp_path)) is False and apprec.load(rid)["state"] == "receiving"


# ── 글이 되기 전의 소리(백업에 들게 둔다) ───────────────────────────────────


@pytest.mark.parametrize("state", ["queued", "text", "failed"])
def test_hold_puts_the_sound_in_the_folder_without_listing_it(state):
    rec = received()
    rec = apprec.update(rec["id"], state=state)
    assert thoughts.hold(rec) is True
    assert os.listdir(path(rec["id"])) == ["audio.ogg"] and read(path(rec["id"], "audio.ogg")) == OGG
    assert os.path.samefile(path(rec["id"], "audio.ogg"), apprec.audio_path(rec))
    assert thoughts.all_items() == [] and thoughts.load_meta(rec["id"]) is None and thoughts.audio_file(rec["id"]) is None


def test_hold_twice_is_the_same(monkeypatch):
    rec = received()
    assert thoughts.hold(rec) is True
    before = os.stat(path(rec["id"], "audio.ogg"))
    monkeypatch.setattr(thoughts.os, "link", lambda *_a: pytest.fail("이미 있는데 다시 걸었다"))
    assert thoughts.hold(rec) is True
    assert os.listdir(path(rec["id"])) == ["audio.ogg"] and os.stat(path(rec["id"], "audio.ogg")).st_ino == before.st_ino


def test_held_sound_becomes_the_one_sound_of_the_text():
    rec = received()
    thoughts.hold(rec)
    assert apprec.finish(rec["id"], lambda r: thoughts.make(r, "생각"))["state"] == "done"
    assert apprec.drop_audio(rec["id"])
    assert sorted(os.listdir(path(rec["id"]))) == ["audio.ogg", "meta.json", "text.txt"]
    assert os.listdir(os.path.join(apprec.root(), rec["id"])) == ["rec.json"]
    assert thoughts.hold(rec) is False and [i["id"] for i in thoughts.all_items()] == [rec["id"]]


def test_delete_before_the_text_removes_both_places(tmp_path):
    rec = received()
    thoughts.hold(rec)
    assert thoughts.delete(rec["id"], inbox(tmp_path)) is True
    assert not os.path.exists(path(rec["id"]))
    assert os.listdir(os.path.join(apprec.root(), rec["id"])) == ["rec.json"]
    assert thoughts.hold(rec) is False and not os.path.exists(path(rec["id"]))     # 늦게 온 옛 녹음으로 되살리지 않는다


@pytest.mark.parametrize("at", ["표시를 적기 전", "소리를 지우기 전"])
def test_delete_killed_before_the_text_never_hides_a_held_sound(monkeypatch, tmp_path, at):
    """글이 되기 전에 지우다 콘솔이 죽어도, 둔 소리가 남았으면 녹음도 목록에 남아 다시 지울 수 있다."""
    rec = received()
    thoughts.hold(rec)

    def die(*_a):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(*((apprec, "_wipe") if at == "표시를 적기 전" else (thoughts, "_remove")), die)
        with pytest.raises(KeyboardInterrupt):
            thoughts.delete(rec["id"], inbox(tmp_path))
    assert not os.path.exists(path(rec["id"])) or apprec.load(rec["id"]) is not None
    assert thoughts.delete(rec["id"], inbox(tmp_path)) is True
    assert not os.path.exists(path(rec["id"])) and apprec.load(rec["id"]) is None


def test_hold_leaves_a_recording_still_coming_and_other_kinds_alone():
    coming = apprec.new({"sha256": hashlib.sha256(OGG).hexdigest(), "size": len(OGG), "name": "q.ogg", "title": "",
                         "kind": "quick", "src": "quick", "at": "261226_101010"}, "폰 1")
    apprec.part(coming["id"], 0, OGG[:10])
    data = b"meeting"
    mine = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "a.m4a", "title": "",
                       "kind": "meeting", "src": "share", "at": ""}, "폰 1")
    mine = apprec.part(mine["id"], 0, data)
    assert thoughts.hold(apprec.load(coming["id"])) is False and thoughts.hold(mine) is False
    assert not os.path.exists(thoughts.QUICK_DIR)


def test_hold_that_cannot_write_answers_false_without_throwing(capsys):
    rec = received()
    with open(thoughts.QUICK_DIR, "w") as f:        # 폴더 자리에 파일 — 만들 수 없다
        f.write("x")
    assert thoughts.hold(rec) is False
    assert "q.ogg" not in capsys.readouterr().err


def test_the_nightly_backup_has_the_sound_that_is_not_text_yet(monkeypatch, tmp_path):
    import state_backup
    rec = received()
    thoughts.hold(rec)
    monkeypatch.setattr(state_backup, "BACKUP_DIR", str(tmp_path / "backup"))
    tracker.connect().close()                                          # 스냅샷은 트래커 DB 가 있어야 선다
    out = state_backup.backup(targets=[t for t in state_backup.sources() if t[1] in ("tracker.db", "quick")])
    assert read(os.path.join(out, "quick", rec["id"], "audio.ogg")) == OGG


def test_backup_and_retention_know_the_folder():
    import retention
    import state_backup
    assert ("tree", "quick", thoughts.QUICK_DIR, ()) in state_backup.sources()
    [place] = [p for p in retention.plugin_places() if p["path"] == thoughts.QUICK_DIR]
    assert (place["disposal"], place["runner"], place["clean"], place["max_age_days"]) == ("알림만", "", None, None)
    assert place["clean_why"]["short"]


def test_meta_is_valid_json_on_disk():
    rid = made(text="줄1\n줄2")
    with open(path(rid, "meta.json"), encoding="utf-8") as f:
        assert json.load(f) == thoughts.load_meta(rid)
