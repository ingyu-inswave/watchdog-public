"""폰 앱이 보낸 녹음의 저장소(`apprec`, 이슈 #20594). 자리는 `isolate.py` 가 tmp 로 돌린다."""
import collections
import errno
import hashlib
import json
import os
import threading
import time

import pytest

import apprec
import meetings

DATA = b"0123456789"


def body(data=DATA, **over):
    out = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "회의.m4a",
           "title": "", "kind": "meeting", "src": "share", "at": ""}
    out.update(over)
    return out


def refused(code, word, fn, *args, **kwargs):
    with pytest.raises(apprec.Refused) as e:
        fn(*args, **kwargs)
    assert (e.value.code, e.value.word) == (code, word)
    assert e.value.message and "\n" not in e.value.message
    return e.value


def read(path):
    with open(path, "rb") as f:
        return f.read()


def folder(rid):
    return os.path.join(apprec.root(), rid)


def folders():
    return sorted(n for n in os.listdir(apprec.root()) if not n.startswith("."))


def send_all(data=DATA, **over):
    rec = apprec.new(body(data, **over), "폰")
    return apprec.part(rec["id"], 0, data)


def test_root_default_and_override(monkeypatch):
    import wdhome
    monkeypatch.setattr(apprec, "ROOT", None)
    assert apprec.root() == wdhome.path("app-rec")
    monkeypatch.setattr(apprec, "ROOT", "/nowhere/x")
    assert apprec.root() == "/nowhere/x"


def test_new_then_parts_becomes_queued():
    rec = apprec.new(body(), "폰")
    assert rec["id"] == hashlib.sha256(DATA).hexdigest()[:32]
    assert (rec["state"], rec["got"], rec["phone"], rec["ext"], rec["tries"], rec["why"], rec["doc"]) \
        == ("receiving", 0, "폰", ".m4a", 0, "", "")
    assert apprec.audio_path(rec) is None
    rec = apprec.part(rec["id"], 0, DATA[:4])
    assert (rec["state"], rec["got"]) == ("receiving", 4)
    rec = apprec.part(rec["id"], 4, DATA[4:])
    assert (rec["state"], rec["got"]) == ("queued", 10)
    assert apprec.load(rec["id"]) == rec
    assert apprec.audio_path(rec) == os.path.join(folder(rec["id"]), "audio.m4a")
    assert read(apprec.audio_path(rec)) == DATA
    assert not os.path.exists(os.path.join(folder(rec["id"]), "audio.part"))


def test_received_answer_comes_after_names_are_on_disk(monkeypatch):
    """폰은 이 답을 듣고 제 파일을 지운다. 소리만 내려가고 이름이나 「다 받았다」가 안 내려간 채 전원이 나가면, 다시 묻는 이가 없어
    받는 중으로 남았다가 14일 뒤 지워진다."""
    real, seen = os.fsync, []

    def fsync(fd):
        real(fd)
        path = os.readlink(f"/proc/self/fd/{fd}")
        if os.path.isdir(path):
            rec = os.path.join(folder(rid), "rec.json")
            seen.append((path, sorted(os.listdir(folder(rid))), json.loads(read(rec))["state"]))

    rid = apprec.new(body(), "폰")["id"]
    monkeypatch.setattr(apprec.os, "fsync", fsync)
    apprec.part(rid, 0, DATA[:4])
    assert seen == []                           # 끝나지 않은 조각마다 치르지 않는다
    assert apprec.part(rid, 4, DATA[4:])["state"] == "queued"
    whole = ["audio.m4a", "rec.json"], "queued"
    assert seen == [(os.path.realpath(folder(rid)), *whole), (os.path.realpath(apprec.root()), *whole)]


def test_wrong_offset_reports_got():
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    for off in (0, 6, -1):
        assert refused(409, "offset", apprec.part, rid, off, DATA[4:]).extra == {"got": 4}
    assert read(os.path.join(folder(rid), "audio.part")) == DATA[:4]


def test_repeat_last_part_after_done_is_same_rec():
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    apprec.part(rid, 4, DATA[4:])
    assert refused(409, "offset", apprec.part, rid, 4, DATA[4:]).extra == {"got": 10}
    again = apprec.new(body(name="다른.m4a", kind="memo", title="딴 것"), "폰")
    assert (again["id"], again["state"], again["name"], again["kind"], again["title"]) \
        == (rid, "queued", "회의.m4a", "meeting", "")
    assert folders() == [rid]


def test_sum_mismatch_restarts():
    rid = apprec.new(body(), "폰")["id"]
    refused(422, "sum", apprec.part, rid, 0, b"x" * 10)
    rec = apprec.load(rid)
    assert (rec["state"], rec["got"]) == ("receiving", 0)
    assert apprec.audio_path(rec) is None
    assert apprec.part(rid, 0, DATA)["state"] == "queued"


def test_part_never_exceeds_size():
    rid = apprec.new(body(), "폰")["id"]
    refused(400, "input", apprec.part, rid, 0, DATA + b"!")
    refused(400, "input", apprec.part, rid, 0, b"")
    apprec.part(rid, 0, DATA[:4])
    refused(400, "input", apprec.part, rid, 4, DATA[4:] + b"!")
    assert apprec.load(rid)["got"] == 4


def test_part_bigger_than_limit(monkeypatch):
    rid = apprec.new(body(), "폰")["id"]
    monkeypatch.setattr(apprec, "PART_MAX", 3)
    refused(413, "big", apprec.part, rid, 0, DATA[:4])


def test_limits(monkeypatch):
    assert (apprec.PART_MAX, apprec.SIZE_MAX, apprec.DAY_MAX, apprec.TRY_MAX, apprec.DISK_SPARE) \
        == (4 * 1024 * 1024, 500 * 1024 * 1024, 100, 5, 2 * 1024 ** 3)
    refused(413, "size", apprec.new, body(size=apprec.SIZE_MAX + 1), "폰")
    refused(400, "input", apprec.new, body(size=0), "폰")
    refused(415, "type", apprec.new, body(name="a.exe"), "폰")
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(apprec.shutil, "disk_usage", lambda p: usage(0, 0, 10 + apprec.DISK_SPARE - 1))
    refused(507, "disk", apprec.new, body(), "폰")
    monkeypatch.setattr(apprec.shutil, "disk_usage", lambda p: usage(0, 0, 10 + apprec.DISK_SPARE))
    now = time.mktime((2026, 12, 22, 12, 0, 0, 0, 0, -1))
    for i in range(100):
        apprec.new(body(b"%010d" % i), "폰", now=now)
    refused(429, "day", apprec.new, body(), "폰", now=now)
    assert apprec.new(body(b"%010d" % 7), "폰", now=now)["got"] == 0      # 있는 것은 안 센다
    assert apprec.new(body(), "폰", now=now + 86400)["state"] == "receiving"


@pytest.mark.parametrize("over", [
    {"sha256": "A" * 64}, {"sha256": "a" * 63}, {"sha256": 1}, {"size": "10"}, {"size": True},
    {"size": -1}, {"name": ""}, {"name": None}, {"kind": "x"}, {"src": "x"}, {"at": "261222"},
    {"at": None}, {"title": 3},
])
def test_new_rejects_bad_input(over):
    with pytest.raises(apprec.Refused) as e:
        apprec.new(body(**over), "폰")
    assert e.value.code in (400, 415)
    assert apprec.all_recs() == []


def test_new_rejects_non_dict():
    refused(400, "input", apprec.new, [], "폰")


def test_name_is_cleaned():
    assert apprec.new(body(name="../../a\x00b/회의.m4a"), "폰")["name"] == "회의.m4a"
    assert apprec.new(body(b"2", name="..\\..\\.숨김.M4A"), "폰")["name"] == "숨김.M4A"
    long = apprec.new(body(b"3", name="가" * 100 + ".m4a", title=" 첫 줄\n둘째\t" + "나" * 200), "폰")
    assert long["name"].endswith(".m4a") and long["name"].startswith("가")
    assert set(long["name"][:-4]) == {"가"}                    # 글자 중간을 안 자른다
    assert 197 <= len(long["name"].encode("utf-8")) <= 200
    assert long["title"].startswith("첫 줄 둘째 나") and len(long["title"]) == 120
    lone = apprec.new(body(b"4", name="a\ud800.wav", title="b\udfff"), "폰")
    assert (lone["name"], lone["title"], lone["ext"]) == ("a.wav", "b", ".wav")


@pytest.mark.parametrize("rid", ["../x", "..", "", "a" * 31, "A" * 32, None, "a" * 32 + "\n"])
def test_bad_id_never_touches_disk(rid):
    assert apprec.load(rid) is None
    assert apprec.update(rid, title="x") is None
    assert apprec.restart(rid) is None
    refused(404, "rec", apprec.part, rid, 0, b"x")
    refused(404, "rec", apprec.drop, rid)
    assert not os.path.exists(apprec.root())


def test_unknown_id():
    refused(404, "rec", apprec.part, "a" * 32, 0, b"x")
    refused(404, "rec", apprec.drop, "a" * 32)
    assert apprec.load("a" * 32) is None and apprec.update("a" * 32, title="x") is None
    assert apprec.all_recs() == []


def test_drop_only_while_receiving():
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    assert apprec.drop(rid) is None
    assert apprec.load(rid) is None and folders() == []
    rid = send_all()["id"]
    refused(409, "late", apprec.drop, rid)
    assert apprec.load(rid)["state"] == "queued"


def test_two_writers_do_not_lose():
    rid = apprec.new(body(), "폰")["id"]

    def write(prefix):
        for i in range(50):
            apprec.update(rid, **{f"{prefix}{i}": i})

    threads = [threading.Thread(target=write, args=(p,)) for p in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rec = apprec.load(rid)
    assert all(rec.get(f"{p}{i}") == i for p in "ab" for i in range(50))


def test_corrupt_rec_is_skipped():
    good = send_all()["id"]
    bad = apprec.new(body(b"bad"), "폰")["id"]
    path = os.path.join(folder(bad), "rec.json")
    for junk in (b"{", b"[1]", b"\xff\xfe", json.dumps({"id": bad}).encode()):
        with open(path, "wb") as f:
            f.write(junk)
        assert apprec.load(bad) is None
        assert [r["id"] for r in apprec.all_recs()] == [good]
    os.remove(path)
    os.makedirs(folder("f" * 32))
    assert [r["id"] for r in apprec.all_recs()] == [good]
    assert apprec.next_item(apprec.all_recs(), set())["id"] == good
    assert apprec.prune(now=time.time() + 30 * 86400) == 0
    assert apprec.part(apprec.new(body(b"bad"), "폰")["id"], 0, b"bad")["state"] == "queued"


def test_all_recs_in_made_order():
    ids = [apprec.new(body(b"%d" % i), "폰", now=1000.0 - i)["id"] for i in range(3)]
    assert [r["id"] for r in apprec.all_recs()] == ids[::-1]


# ── 도중에 프로세스가 죽은 자리 ─────────────────────────────────────────────


def test_file_longer_than_record_is_cut():
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    with open(os.path.join(folder(rid), "audio.part"), "ab") as f:
        f.write(b"junkjunkjunk")
    assert apprec.part(rid, 4, DATA[4:])["state"] == "queued"
    assert read(apprec.audio_path(apprec.load(rid))) == DATA


def test_file_shorter_than_record_reports_real_length():
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    os.truncate(os.path.join(folder(rid), "audio.part"), 2)
    assert refused(409, "offset", apprec.part, rid, 4, DATA[4:]).extra == {"got": 2}
    assert apprec.load(rid)["got"] == 2
    assert apprec.part(rid, 2, DATA[2:])["state"] == "queued"


def _die_at(monkeypatch, name):
    """마지막 조각이 저장된 뒤 `name` 자리에서 죽은 꼴을 만든다."""
    class Killed(Exception):
        pass

    def die(*args, **kwargs):
        raise Killed()

    rid = apprec.new(body(), "폰")["id"]
    with monkeypatch.context() as m:
        if name == "before-rename":
            m.setattr(apprec, "_finish", die)
        else:
            real = apprec.os.replace

            def replace(src, dst):
                real(src, dst)
                if dst.endswith("audio.m4a"):
                    die()

            m.setattr(apprec.os, "replace", replace)
        with pytest.raises(Killed):
            apprec.part(rid, 0, DATA)
    rec = apprec.load(rid)
    assert (rec["state"], rec["got"]) == ("receiving", 10)
    return rid


@pytest.mark.parametrize("name", ["before-rename", "after-rename"])
def test_killed_before_queued_recovers_by_new(monkeypatch, name):
    rid = _die_at(monkeypatch, name)
    rec = apprec.new(body(), "폰")
    assert (rec["id"], rec["state"], rec["got"]) == (rid, "queued", 10)
    assert read(apprec.audio_path(rec)) == DATA


@pytest.mark.parametrize("name", ["before-rename", "after-rename"])
def test_killed_before_queued_recovers_by_part(monkeypatch, name):
    rid = _die_at(monkeypatch, name)
    assert refused(409, "offset", apprec.part, rid, 4, DATA[4:]).extra == {"got": 10}
    assert apprec.load(rid)["state"] == "queued"


def test_new_restarts_when_finished_file_is_bad(monkeypatch):
    rid = _die_at(monkeypatch, "before-rename")
    with open(os.path.join(folder(rid), "audio.part"), "r+b") as f:
        f.write(b"XX")
    rec = apprec.new(body(), "폰")
    assert (rec["state"], rec["got"]) == ("receiving", 0)


def test_hash_runs_without_the_lock(monkeypatch):
    rid = apprec.new(body(), "폰")["id"]
    real = apprec.hashlib.sha256

    def sha256(*args):
        t = threading.Thread(target=apprec.update, args=(rid,), kwargs={"title": "사이"})
        t.start()
        t.join(5)
        assert not t.is_alive(), "해시를 재는 동안 잠금을 쥐고 있다"
        return real(*args)

    monkeypatch.setattr(apprec.hashlib, "sha256", sha256)
    rec = apprec.part(rid, 0, DATA)
    assert (rec["state"], rec["title"]) == ("queued", "사이")


def _at_part_fsync(monkeypatch, then):
    """해시를 다 읽은 뒤, 다시 잠그기 전 — `audio.part` 를 `fsync` 하는 자리에 끼어든다."""
    real = apprec.os.fsync

    def fsync(fd):
        real(fd)
        if os.readlink(f"/proc/self/fd/{fd}").endswith("audio.part"):
            then()

    monkeypatch.setattr(apprec.os, "fsync", fsync)


def test_stale_hash_never_queues_unverified_bytes(monkeypatch):
    rid = apprec.new(body(), "폰")["id"]
    path = os.path.join(folder(rid), "audio.part")

    def rewrite():
        with open(path + ".other", "wb") as f:
            f.write(b"X" * len(DATA))
        os.replace(path + ".other", path)

    with monkeypatch.context() as m:
        _at_part_fsync(m, rewrite)
        rec = apprec.part(rid, 0, DATA)
    assert (rec["state"], rec["got"]) == ("receiving", 10)
    assert apprec.load(rid) == rec and apprec.audio_path(rec) is None
    assert read(path) == b"X" * 10
    rec = apprec.new(body(), "폰")                              # 다시 재면 틀린 것이 드러난다
    assert (rec["state"], rec["got"]) == ("receiving", 0)


def test_two_identical_last_parts_at_once(monkeypatch):
    rid = apprec.new(body(), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    both = threading.Barrier(2, timeout=5)                      # 둘 다 해시를 잰 뒤에야 지나간다
    _at_part_fsync(monkeypatch, both.wait)
    out = []

    def send():
        try:
            out.append(apprec.part(rid, 4, DATA[4:])["state"])
        except apprec.Refused as e:
            out.append((e.code, e.word, e.extra["got"]))

    threads = [threading.Thread(target=send) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(out, key=str) == [(409, "offset", 10), "queued"]
    assert read(apprec.audio_path(apprec.load(rid))) == DATA


# ── 읽지 못할 때 ────────────────────────────────────────────────────────────


def test_read_error_is_not_absence(monkeypatch):
    good = send_all(b"good")["id"]
    rid = send_all()["id"]
    bad = os.path.join(folder(rid), "rec.json")

    def broken(path, *args, **kwargs):
        if path == bad:
            raise OSError(errno.EIO, "읽기 실패")
        return open(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(apprec, "open", broken, raising=False)
        for call in (lambda: apprec.load(rid), lambda: apprec.new(body(), "폰"),
                     lambda: apprec.part(rid, 0, DATA), lambda: apprec.update(rid, title="x")):
            with pytest.raises(OSError):
                call()
        assert [r["id"] for r in apprec.all_recs()] == [good]
        assert apprec.prune(now=time.time() + 91 * 86400) == 0
    rec = apprec.new(body(), "폰")
    assert rec["state"] == "queued" and read(apprec.audio_path(rec)) == DATA


# ── 크기가 달라졌을 때 ──────────────────────────────────────────────────────


@pytest.mark.parametrize("wrong", [7, 25])
def test_new_with_other_size_starts_over(wrong):
    rid = apprec.new(body(size=wrong), "폰")["id"]
    apprec.part(rid, 0, DATA[:4])
    rec = apprec.new(body(name="다른.m4a"), "폰")
    assert (rec["state"], rec["size"], rec["got"], rec["name"]) == ("receiving", 10, 0, "회의.m4a")
    assert apprec.load(rid) == rec
    assert apprec.part(rid, 0, DATA)["state"] == "queued"


def test_new_with_other_size_after_bad_sum_recovers():
    rid = apprec.new(body(size=4), "폰")["id"]
    refused(422, "sum", apprec.part, rid, 0, DATA[:4])
    assert apprec.new(body(), "폰")["size"] == 10
    assert apprec.part(rid, 0, DATA)["state"] == "queued"


def test_new_with_other_size_keeps_finished_and_checks_limits(monkeypatch):
    rid = send_all()["id"]
    assert apprec.new(body(size=25), "폰")["size"] == 10
    other = apprec.new(body(b"other"), "폰")["id"]
    refused(413, "size", apprec.new, body(b"other", size=apprec.SIZE_MAX + 1), "폰")
    refused(400, "input", apprec.new, body(b"other", size=0), "폰")
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(apprec.shutil, "disk_usage", lambda p: usage(0, 0, apprec.DISK_SPARE))
    refused(507, "disk", apprec.new, body(b"other", size=25), "폰")
    assert apprec.load(other)["size"] == 5 and apprec.load(rid)["state"] == "queued"


# ── 다시 하기 ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("why", ["repeat", "empty"])
def test_new_restarts_failed(why):
    rid = send_all()["id"]
    apprec.update(rid, state="failed", why=why, tries=5)
    rec = apprec.new(body(), "폰")
    assert (rec["state"], rec["why"], rec["tries"], rec["got"]) == ("queued", "", 0, 10)
    apprec.update(rid, state="failed", why=why, tries=5)
    os.remove(apprec.audio_path(rec))
    rec = apprec.new(body(), "폰")
    assert (rec["state"], rec["why"], rec["tries"], rec["got"]) == ("receiving", "", 0, 0)
    assert apprec.part(rid, 0, DATA)["state"] == "queued"


def test_new_keeps_done_and_restart_resets_it():
    rid = send_all()["id"]
    os.remove(apprec.audio_path(apprec.load(rid)))
    apprec.update(rid, state="done", doc="meetings/x", tries=1)
    assert apprec.new(body(), "폰")["state"] == "done"
    rec = apprec.restart(rid)
    assert (rec["state"], rec["doc"], rec["tries"], rec["got"]) == ("receiving", "", 0, 0)
    assert apprec.load(rid) == rec


def test_restart_leaves_unfinished_alone():
    rid = apprec.new(body(), "폰")["id"]
    before = apprec.part(rid, 0, DATA[:4])
    assert apprec.restart(rid) == before
    apprec.part(rid, 4, DATA[4:])
    apprec.update(rid, state="text", tries=2)
    assert apprec.restart(rid)["tries"] == 2


# ── 순수 함수 ───────────────────────────────────────────────────────────────


def test_at_and_src():
    assert apprec.at_of("이삿짐 통화 녹음 김도현_20261222_101010.m4a") == "261222_101010"
    assert apprec.at_of("통화 123456_260528_100622.m4a") == "260528_100622"
    assert apprec.at_of("음성 261222_101010 (1).m4a") == "261222_101010"
    assert apprec.at_of("회의.m4a") == ""
    assert apprec.src_of("/x/call", "아무.m4a") == "call"
    assert apprec.src_of("/x/call/", "아무.m4a") == "call"
    assert apprec.src_of("/x/voice", "통화 김_261222_101010.m4a") == "call"
    assert apprec.src_of("/x/voice", "음성 261222_101010.m4a") == "voice"
    assert apprec.rec_key("call", "261222_101010") == "call:261222_101010"
    assert apprec.rec_key("voice", "261222_101010") == "voice:261222_101010"
    assert apprec.rec_key("share", "261222_101010") == ""
    assert apprec.rec_key("call", "") == ""


def test_at_regex_matches_collector():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "spk", "audio_ingest.py")
    with open(path, encoding="utf-8") as f:
        assert f'AUTO_TS = re.compile(r"{apprec.AUTO_TS.pattern}")' in f.read()


def test_inbox_name_always_carries_the_id():
    """이름과 시각이 같고 속이 다른 녹음(폰에서 그 자리에 자른 것)의 소리와 전사가 inbox 에서 서로 덮지 않는다."""
    name = "음성 261222_101010.m4a"
    cases = [("회의.m4a", "share", ""), ("회의.m4a", "share", ""), (name, "voice", "261222_101010"),
             (name, "voice", "261222_101010"), (name, "share", "261222_101010")]
    recs = [apprec.new(body(b"%d" % i, name=n, src=src, at=at), "폰") for i, (n, src, at) in enumerate(cases)]
    names = [apprec.inbox_name(r) for r in recs]
    assert names == [f"{r['name'][:-4]}_{r['id'][:8]}.m4a" for r in recs] and len(set(names)) == len(recs)


def test_shared_files_with_same_timestamped_name_stay_two():
    name = "음성 261222_101010.m4a"
    names = [apprec.inbox_name(apprec.new(body(d, name=name), "폰")) for d in (b"one", b"two")]
    assert names[0] != names[1]
    assert meetings.source_key(names[0], "") != meetings.source_key(names[1], "")


def test_next_item_is_shortest_first():
    def rec(rid, state="queued", tries=0, size=10, created=1.0):
        return {"id": rid, "state": state, "tries": tries, "size": size, "created": created}

    recs = [rec("tried", tries=1, size=1), rec("big", size=20), rec("late", created=2.0),
            rec("first", state="text"), rec("recv", state="receiving", size=1),
            rec("done", state="done", size=1), rec("fail", state="failed", size=1)]
    order, skip = [], set()
    while True:
        item = apprec.next_item(recs, skip)
        if item is None:
            break
        order.append(item["id"])
        skip.add(item["id"])
    assert order == ["first", "late", "big", "tried"]


def test_prune_keeps_unfinished_text():
    now = time.time()
    day = 86400
    ids = {}
    for state in ("receiving", "queued", "text", "failed", "done"):
        ids[state] = apprec.new(body(state.encode()), "폰", now=now)["id"]
        if state != "receiving":
            apprec.part(ids[state], 0, state.encode())
            apprec.update(ids[state], state=state)
    assert apprec.prune(now=now + 13 * day) == 0
    assert apprec.prune(now=now + 15 * day) == 1
    assert apprec.load(ids["receiving"]) is None
    assert apprec.prune(now=now + 89 * day) == 0
    assert apprec.prune(now=now + 91 * day) == 1
    assert apprec.load(ids["done"]) is None
    assert apprec.prune(now=now + 1000 * day) == 0
    assert folders() == sorted(ids[s] for s in ("queued", "text", "failed"))


def _discard(rid):
    apprec.discard(rid, os.path.join(apprec.root(), "..", "inbox"))


def test_discard_leaves_only_a_mark():
    """지운 표시엔 시각과 크기만 남는다 — 소리도 제목도 폰의 파일 이름도 안 남는다. 바깥에서는 없는 녹음이다."""
    rid = _whole(name="통화 홍길동_261222_101010.m4a", title="비밀 회의", src="call", at="261222_101010")
    _discard(rid)
    assert os.listdir(folder(rid)) == ["rec.json"]
    raw = read(os.path.join(folder(rid), "rec.json")).decode()
    assert "비밀" not in raw and "홍길동" not in raw
    [rec] = apprec.all_recs(deleted=True)
    assert (rec["state"], rec["at"], rec["size"]) == ("deleted", "261222_101010", len(DATA))
    assert apprec.load(rid) is None and apprec.all_recs() == []
    assert apprec.update(rid, state="queued") is None and apprec.restart(rid) is None
    for fn in (_discard, apprec.drop, lambda r: apprec.set_kind(r, "memo"), lambda r: apprec.part(r, 0, DATA)):
        refused(404, "rec", fn, rid)
    assert apprec.next_item(apprec.all_recs(deleted=True), set()) is None


def test_new_after_discard_starts_over():
    rid = _whole(title="앞 제목")
    _discard(rid)
    rec = apprec.new(body(title="새 제목", kind="memo"), "다른 폰")
    assert (rec["id"], rec["state"], rec["got"], rec["title"], rec["kind"], rec["phone"]) \
        == (rid, "receiving", 0, "새 제목", "memo", "다른 폰")
    assert apprec.part(rid, 0, DATA)["state"] == "queued" and apprec.all_recs(deleted=True) == apprec.all_recs()


def test_discard_does_not_give_the_day_back(monkeypatch):
    monkeypatch.setattr(apprec, "DAY_MAX", 2)
    now = time.time()
    rid, _other = (apprec.new(body(d), "폰", now=now)["id"] for d in (b"a", b"b"))
    _discard(rid)
    refused(429, "day", apprec.new, body(b"c"), "폰", now=now)
    assert apprec.new(body(b"a"), "폰", now=now)["id"] == rid             # 오늘 이미 센 녹음이다
    _discard(rid)
    tomorrow = now + 86400
    for d in (b"c", b"d"):
        apprec.new(body(d), "폰", now=tomorrow)
    refused(429, "day", apprec.new, body(b"a"), "폰", now=tomorrow)


def test_discard_mark_is_pruned_like_done():
    rid = _whole()
    _discard(rid)
    now = time.time()
    assert apprec.prune(now=now + 89 * 86400) == 0 and os.path.isdir(folder(rid))
    assert apprec.prune(now=now + 91 * 86400) == 1 and not os.path.isdir(folder(rid))


# ── 글로 옮기는 쪽이 쓰는 것 ─────────────────────────────────────────────────


def _whole(data=DATA, **over):
    rid = apprec.new(body(data, **over), "p")["id"]
    return apprec.part(rid, 0, data)["id"]


def test_update_if_keeps_a_state_someone_else_wrote():
    rid = _whole()
    assert apprec.update_if(rid, ("queued", "text"), state="text", tries=1)["tries"] == 1
    apprec.update(rid, state="done", doc="meetings/x")
    assert apprec.update_if(rid, ("text",), state="queued") is None
    assert apprec.load(rid)["state"] == "done"
    assert apprec.update_if("e" * 32, ("text",), state="queued") is None
    assert apprec.update_if("../x", ("text",), state="queued") is None


def test_finish_reads_the_kind_of_that_moment():
    rid = _whole()
    apprec.set_kind(rid, "memo")
    rec = apprec.finish(rid, lambda r: {"memo": "memos/m", "meeting": "meetings/m"}[r["kind"]])
    assert (rec["state"], rec["doc"], rec["kind"]) == ("done", "memos/m", "memo") and apprec.load(rid) == rec
    assert apprec.finish(rid, None) == rec                  # 이미 끝난 것은 만들지 않는다
    apprec.update(rid, state="failed", why="repeat")
    assert apprec.finish(rid, None)["state"] == "failed"
    assert apprec.finish("e" * 32, None) is None and apprec.finish("../x", None) is None


def test_finish_holds_back_a_kind_change():
    rid = _whole()
    out = []

    def late():
        try:
            apprec.set_kind(rid, "memo")
        except apprec.Refused as e:
            out.append(e.word)
    t = threading.Thread(target=late)

    def make(rec):
        t.start()
        t.join(0.2)
        assert t.is_alive()
        return "meetings/m"
    apprec.finish(rid, make)
    t.join()
    assert out == ["busy"] and apprec.load(rid)["kind"] == "meeting"


def test_finish_leaves_the_record_when_making_fails():
    rid = _whole()

    def boom(rec):
        raise OSError
    with pytest.raises(OSError):
        apprec.finish(rid, boom)
    assert apprec.load(rid)["state"] == "queued"


def test_drop_audio_only_when_it_is_over():
    rid = _whole()
    for state, why, gone in (("queued", "", False), ("text", "", False), ("failed", "repeat", False),
                             ("failed", "empty", True), ("done", "", True)):
        with open(os.path.join(folder(rid), "audio.m4a"), "wb") as f:
            f.write(DATA)
        apprec.update(rid, state=state, why=why)
        assert apprec.drop_audio(rid) is gone, state
        assert (apprec.audio_path(apprec.load(rid)) is None) is gone
    assert apprec.drop_audio(rid) is False and apprec.drop_audio("e" * 32) is False


def test_doc_at():
    assert apprec.doc_at({"orig_name": "견적_20261222_101010_문의 ✅.m4a"}) == "261222_101010"
    assert apprec.doc_at({"orig_name": "회의_261222_101010_20261222.m4a", "source": "audio"}) == "261222_101010"
    # 앱이 만든 글은 이름을 짐작하지 않고 적어 둔 시각만 본다
    name = "음성 261222_101010_20261222.m4a"
    assert apprec.doc_at({"orig_name": name, "source": "app", "rec_at": "261222_101010"}) == "261222_101010"
    for at in ({}, {"rec_at": ""}, {"rec_at": None}, {"rec_at": "x"}):
        assert apprec.doc_at({"orig_name": name, "source": "app", **at}) == ""
    for meta in ({}, {"orig_name": None}, {"orig_name": 1}, [], None):
        assert apprec.doc_at(meta) == ""


def test_doc_rows_reads_both_and_skips_broken(tmp_path):
    def put(kind, mid, text):
        d = tmp_path / kind / mid
        d.mkdir(parents=True)
        (d / "meta.json").write_text(text, encoding="utf-8")
    one = json.dumps({"orig_name": "통화_261222_101010.m4a"})
    put("a", "20261222-101500", one)
    put("a", "20261222-111500-2", one)
    put("a", "20261222-121500", "{깨짐")
    put("a", "이름", one)
    put("b", "20261222-131500", one)
    put("b", "20261222-141500", json.dumps({"orig_name": "음성 261222_090000.m4a"}))
    where = str(tmp_path / "a"), str(tmp_path / "b")
    rows = apprec.doc_rows(*where)
    assert {at: [r["doc"] for r in same] for at, same in rows.items()} == {
        "261222_101010": ["meetings/20261222-111500-2", "meetings/20261222-101500", "memos/20261222-131500"],
        "261222_090000": ["memos/20261222-141500"]}
    assert all((r["size"], r["app"]) == (None, False) for same in rows.values() for r in same)
    assert apprec.doc_rows(str(tmp_path / "없음"), str(tmp_path / "없음")) == {}
    assert apprec.MID_RE.pattern == meetings.ID_RE.pattern
    for n, size in enumerate((10, None, "30")):
        put("b", f"20261222-15150{n}", json.dumps(
            {"orig_name": "통화.m4a", "source": "app", "rec_at": "261222_080000", "rec_size": size}))
    assert [(r["size"], r["app"]) for r in apprec.doc_rows(*where)["261222_080000"]] == [(None, True), (None, True), (10, True)]


def test_pick_doc():
    def row(doc, size):
        return {"doc": doc, "size": size, "app": False}
    far = 5 * apprec.SIZE_SLACK
    rows = [row("옛", None), row("먼", far), row("맞는", 10)]
    assert apprec.pick_doc(rows, 300) == "맞는"               # 크기를 아는 것이 먼저다
    assert apprec.pick_doc(rows, 3 * far) == "옛"             # 크기를 모르는 옛 글은 시각만으로 같다
    assert apprec.pick_doc(rows[1:], 3 * far) == ""
    assert apprec.pick_doc(rows) == "옛" and apprec.pick_doc([], 1) == apprec.pick_doc([]) == ""


@pytest.mark.parametrize("size, slack", [(1000, 1024), (30_000, 1024), (52_000, 1040), (1_000_000, 20_000),
                                         (3_276_800, 64 * 1024), (300_000_000, 64 * 1024)])
def test_same_size_allows_a_rewritten_title(size, slack):
    """큰 쪽의 2%, 1KB 와 64KB 사이. 짧은 녹음 둘(30,000 과 32,000바이트)이 하나가 되지 않는다."""
    assert apprec.same_size(size, [5, size - slack]) and apprec.same_size(size - slack, [size])
    assert not apprec.same_size(size, [size - slack - 1]) and not apprec.same_size(size - slack - 1, [size])


def test_same_size_edges():
    assert not apprec.same_size(30_000, [32_000]) and apprec.same_size(30_000, [30_300])
    assert apprec.same_size(0, [apprec.SIZE_SLACK_MIN])
    assert not apprec.same_size(None, [1]) and not apprec.same_size(1, [])
    assert apprec.MID_RE.pattern == meetings.ID_RE.pattern


# ── 바로 녹음(`quick`, 이슈 #20744) ─────────────────────────────────────────


def _quick(**over):
    return dict({"kind": "quick", "src": "quick", "at": "261226_101010", "name": "q.ogg"}, **over)


def test_quick_kind_and_src_go_together():
    for kind, src in (("quick", "voice"), ("memo", "quick"), ("meeting", "quick"), ("quick", "share")):
        refused(400, "input", apprec.new, body(kind=kind, src=src), "폰")
    rec = apprec.new(body(**_quick()), "폰")
    assert (rec["state"], rec["kind"], rec["src"], rec["ext"]) == ("receiving", "quick", "quick", ".ogg")
    assert apprec.KINDS == ("meeting", "memo") and apprec.rec_key("quick", rec["at"]) == ""


def test_quick_and_meeting_days_are_counted_apart(monkeypatch):
    assert (apprec.DAY_MAX, apprec.QUICK_DAY_MAX) == (100, 300)
    monkeypatch.setattr(apprec, "DAY_MAX", 2)
    monkeypatch.setattr(apprec, "QUICK_DAY_MAX", 3)
    now = time.time()
    for d in (b"m1", b"m2"):
        apprec.new(body(d), "폰", now=now)
    quick = [apprec.new(body(d, **_quick()), "폰", now=now)["id"] for d in (b"q1", b"q2", b"q3")]
    assert "2개" in refused(429, "day", apprec.new, body(b"m3"), "폰", now=now).message
    assert "3개" in refused(429, "day", apprec.new, body(b"q4", **_quick()), "폰", now=now).message
    _discard(quick[0])                                      # 지운 것도 센다
    refused(429, "day", apprec.new, body(b"q4", **_quick()), "폰", now=now)
    assert apprec.new(body(b"m3"), "폰", now=now + 86400)["state"] == "receiving"


def test_full_quick_day_leaves_meetings_alone(monkeypatch):
    monkeypatch.setattr(apprec, "QUICK_DAY_MAX", 1)
    apprec.new(body(b"q1", **_quick()), "폰")
    refused(429, "day", apprec.new, body(b"q2", **_quick()), "폰")
    assert apprec.new(body(b"m1"), "폰")["state"] == "receiving"


def test_quick_mark_is_given_back_only_to_quick():
    rid = _whole(**_quick())
    _discard(rid)
    rec = apprec.new(body(**_quick()), "폰")
    assert (rec["id"], rec["state"]) == (rid, "deleted") and apprec.load(rid) is None
    assert apprec.new(body(), "폰")["state"] == "receiving"             # 같은 소리를 회의로 보내면 처음 보는 녹음이다


def test_finish_and_set_kind_keep_quick():
    rid = _whole(**_quick())
    for kind in ("memo", "meeting"):
        assert "종류" in refused(409, "busy", apprec.set_kind, rid, kind).message
    rec = apprec.finish(rid, lambda r: "quick/" + r["id"])
    assert (rec["state"], rec["kind"], rec["doc"]) == ("done", "quick", "quick/" + rid)


def test_forget_marks_before_it_drops():
    """`drop` 이 도중에 죽어도 지운 표시가 먼저 있어 폰이 다시 보낸 것이 새 녹음이 되지 않는다. 회의 녹음은 안 건드린다."""
    inbox = os.path.join(apprec.root(), "..", "inbox")
    rid, meeting = _whole(**_quick()), _whole(b"meeting")
    apprec.update(rid, state="done", doc="quick/" + rid)

    def held():
        assert apprec.load(rid) is not None, "둔 소리는 표시보다 먼저 지운다"

    def boom():
        raise OSError
    with pytest.raises(OSError):
        apprec.forget(rid, inbox, held, boom)
    assert apprec.new(body(**_quick()), "폰")["state"] == "deleted" and os.listdir(folder(rid)) == ["rec.json"]
    assert apprec.forget(rid, inbox, held, lambda: True) is True and apprec.forget(rid, inbox, held, lambda: False) is False
    assert apprec.forget(meeting, inbox, boom, lambda: False) is False and apprec.load(meeting)["state"] == "queued"
    assert apprec.forget("../x", inbox, boom, boom) is False


# ── 하나로 받을 묶음(이슈 #20811) ───────────────────────────────────────────


def test_an_old_record_has_no_group():
    rec = send_all()
    assert "join" not in rec and apprec.open_group(rec) == "" and apprec.grouped("") == []
    assert apprec.waiting_until([rec]) == rec["updated"] + 6 * 3600 and apprec.waiting_until([]) == apprec.WAIT_S


def test_a_group_is_closed_by_what_was_seen():
    a, b, c = (send_all(d)["id"] for d in (b"a", b"b", b"c"))
    gid = apprec.group([a, b])
    assert len(gid) == 16 and int(gid, 16) >= 0 and apprec.group([a, b]) == gid
    apprec.group([b, c])                            # 끝내는 사이에 셋째가 들어왔다
    apprec.close_group([a, b])
    assert [apprec.open_group(apprec.load(r)) for r in (a, b, c)] == ["", "", gid] and len(apprec.grouped(gid)) == 3
    assert [r["id"] for r in apprec.ungroup(gid)] == [c]
    assert len(apprec.grouped(gid)) == 2            # 끝난 것은 빠진 녹음을 아는 자리라 남는다
    again = apprec.group([a, c])
    assert again != gid and "joined" not in apprec.load(a)


def test_a_group_survives_a_retry_but_not_a_new_kind():
    a, b = send_all(b"a")["id"], send_all(b"b")["id"]
    gid = apprec.group([a, b])
    apprec.update(a, state="failed", why="repeat")
    assert apprec.restart(a)["join"] == gid
    assert "join" not in apprec.set_kind(b, "memo") and "join" not in apprec.set_kind(b, "meeting")
    assert [r["id"] for r in apprec.grouped(gid)] == [a]


def test_touch_moves_only_a_recording_being_transcribed():
    rid = send_all()["id"]
    before = apprec.load(rid)["updated"]
    assert apprec.touch(rid) is None and apprec.load(rid)["updated"] == before
    apprec.update(rid, state="text")
    apprec._save(apprec.load(rid), 1.0)
    assert apprec.touch(rid)["updated"] > 1.0


def test_the_marks_say_call_or_voice():
    assert apprec.doc_marks(send_all(src="call", at="261229_130900"))["src"] == "call"


# ── 바로 녹음을 다른 종류로(`turn`, 이슈 #20742) ───────────────────────────


def _meeting_fields(data=DATA):
    return apprec.checked(body(data, src="voice", name="q.ogg", at="261226_101010"))


def test_turn_saves_before_dropping():
    rid = _whole(**_quick())
    os.remove(apprec.audio_path(apprec.load(rid)))
    src = os.path.join(apprec.root(), ".idea.ogg")
    with open(src, "wb") as f:
        f.write(DATA)
    seen = []

    def drop():
        seen.append(apprec.load(rid)["kind"])

    rec = apprec.turn(rid, _meeting_fields(), lambda: src, drop)
    assert (rec["state"], rec["got"], rec["kind"], seen) == ("queued", len(DATA), "meeting", ["meeting"])
    assert read(apprec.audio_path(rec)) == DATA


def test_turn_leaves_other_records_alone_and_ignores_unknown():
    rid = _whole(kind="memo")
    before, calls = apprec.load(rid), []
    assert apprec.turn(rid, _meeting_fields(), lambda: calls.append("sound"), lambda: calls.append("drop")) == before
    assert apprec.load(rid) == before and calls == ["drop"]      # 앞서 바꾸다 남은 것만 치운다
    for unknown in ("f" * 32, "../x"):
        assert apprec.turn(unknown, _meeting_fields(), calls.append, lambda: calls.append("x")) is None
    assert calls == ["drop"]


def test_turn_keeps_the_idea_folder_while_a_fresh_recording_still_arrives():
    """백업에서 아이디어 폴더만 되살아난 자리에 회의록 요청이 두 번 와도, 소리가 다 오기 전에는 그 글을 지우지 않는다."""
    rid, calls = apprec.new(body(src="voice"), "p")["id"], []
    rec = apprec.turn(rid, _meeting_fields(), lambda: None, lambda: calls.append("drop"))
    assert rec["state"] == "receiving" and calls == []
