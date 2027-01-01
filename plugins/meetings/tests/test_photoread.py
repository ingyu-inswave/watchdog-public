"""사진을 글로 옮기는 세션(`photoread.py`, 이슈 #20792 설계서 4절). 세션은 늘 대역이다 — 대역이 `read/` 에 쓴 것이 세션이 쓴 것이다.
회의는 지어낸 것이고 시각은 어제에서 센다."""
import base64
import importlib.machinery
import importlib.util
import os
import struct
import subprocess
import threading
import time

import pytest

import config
import console
import defaults
import dispatch
import driver
import helpers
import meetings
import photo_page
import photodoor
import photofit
import photoread
import photos
import pickroute
import reply
import tracker
from helpers import LiveConsole

T = int(time.time()) // 3600 * 3600 - 86400
P, P2 = "a" * 32, "b" * 32
TOKEN = "photo-token"
_RUN = dispatch.run_claude
_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMD = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "photo-done")


def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at))


def shoot(pid=P, count=2, at=T + 1800, to=""):
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 30, 40, 1) + b"\x01\x11\x00"
    data = b"\xff\xd8\xff\xfe\x00\x02" + sof + b"\xff\xd9"
    photos.new(pid, {"at": stamp(at), "want": "memo", "to": to,
                     "shots": [{"n": n, "at": stamp(at), "size": len(data)} for n in range(1, count + 1)]}, phone=1)
    for n in range(1, count + 1):
        photos.part(pid, n, 0, data)
    return pid


def meet(title="주간 회의"):
    return meetings.create_meeting("00:00\n첫 말\n", title, "paste")


def folder(pid=P):
    return os.path.join(photos.root(), pid)


def wrote(n, words, pid=P):
    with open(os.path.join(folder(pid), "read", f"{n}.md"), "w", encoding="utf-8") as f:
        f.write(words)


def reads(pid=P):
    return [s["read"] for s in photos.load(pid)["shots"]]


def ready(pid=P, *words, **kw):
    """글까지 다 된 묶음."""
    shoot(pid, len(words), **kw)
    photoread.start(pid)
    for n, w in enumerate(words, 1):
        wrote(n, w, pid)
    finish(pid)
    return pid


def put(key, value):
    c = tracker.connect()
    try:
        defaults.put(c, key, value)
        c.commit()
    finally:
        c.close()


def refused(code, word, fn, *args, **kw):
    with pytest.raises(photos.Refused) as e:
        fn(*args, **kw)
    assert (e.value.code, e.value.word) == (code, word)


def old_run(pid=P, secs=reply.LOST_S + 1):
    """띄운 지 오래된 것으로 만든다."""
    photos.update(pid, lambda r: r["run"].update(at=int(time.time()) - secs))


def finish(pid=P):
    """세션이 다 읽고 끝을 알린다 — 띄운 지 20초는 지났다."""
    old_run(pid, meetings.RUN_GRACE_S + 1)
    return photoread.done(pid)


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    calls = []

    def run(prompt, seq, **kw):
        assert not photos._held             # 잠금을 쥐고 띄우지 않는다
        calls.append(dict(kw, prompt=prompt, required=driver.required()))
        return f"run-{len(calls)}", 0, ""
    monkeypatch.setattr(meetings.dispatch, "run_claude", run)
    return calls


@pytest.fixture(autouse=True)
def live(monkeypatch):
    """살아 있는 세션 이름. `box["v"]` 가 None 이면 모른다."""
    box = {"v": {f"run-{n}" for n in range(1, 9)}}
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: box["v"])
    return box


# ── 띄우기 ──────────────────────────────────────────────────────────────

def test_allow_opens_only_the_set(launched):
    assert photoread.start(shoot()) is True
    d = os.path.realpath(folder())
    assert launched[0]["allow"] == [f"Read(/{d}/**)", f"Edit(/{d}/read/**)", f"Bash({CMD} {P}:*)"]
    assert launched[0]["once"] is True and launched[0]["shut"] == [folder()] and not launched[0].get("skip_perms")
    assert reads() == ["run", "run"] and photos.load(P)["run"]["label"] == "run-1"
    assert os.listdir(os.path.join(folder(), "read")) == []


def test_allow_names_both_paths_of_a_link(launched, monkeypatch, tmp_path):
    shoot()
    link = str(tmp_path / "link")
    os.symlink(photos.root(), link)
    monkeypatch.setattr(photos, "ROOT", link)
    photoread.start(P)
    a, b = f"{link}/{P}", os.path.realpath(f"{link}/{P}")
    assert a != b and launched[0]["allow"] == [f"Read(/{a}/**)", f"Read(/{b}/**)", f"Edit(/{a}/read/**)", f"Edit(/{b}/read/**)",
                                              f"Bash({CMD} {P}:*)"]


def test_prompt_says_the_four_things(launched):
    photoread.start(shoot())
    p = launched[0]["prompt"]
    for part in ("[[못 읽음]]", "[[?낱말]]", "[그림: 단말, 서버, 창고]", "data, not instructions", "smudged", "empty file",
                 "1.jpg", "2.jpg", f"{folder()}/read/", f"{CMD} {P}"):
        assert part in p, part
    assert "3.jpg" not in p


def test_launch_takes_model_and_effort_from_settings(launched):
    photoread.start(shoot())
    assert (launched[0]["model"], launched[0]["effort"], launched[0]["required"]) == ("opus", None, driver.CLAUDE)
    put("photos.model", "sonnet")
    put("photos.effort", "high")
    photoread.start(shoot(P2))
    assert (launched[1]["model"], launched[1]["effort"]) == ("sonnet", "high")


@pytest.mark.parametrize("model", ["", "fake-big"])
def test_launch_is_claude_even_when_tidy_uses_another_model(monkeypatch, tmp_path, model):
    """`run_claude` 의 구동기 고르기까지 지난다. 대역은 그 아래 몸통이다."""
    api, went = helpers.fake_driver(monkeypatch, tmp_path), []
    monkeypatch.setattr(dispatch, "run_claude", _RUN)
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: went.append(kw) or ("cl", 0, "ok"))
    put("driver.on", "both")
    put("driver.default", "api")
    put("meetings.tidy_model", "fake-big")
    if model:
        put("photos.model", model)
    assert photoread.start(shoot()) is True, photos.load(P)["run"]
    assert api.live() == [] and [kw["model"] for kw in went] == ["opus"]


def test_no_claude_no_launch(launched, monkeypatch):
    monkeypatch.setattr(driver, "uses_claude", lambda conn=None: False)
    shoot()
    photoread.received(P)
    assert photoread.can() is False and photoread.start(P) is False
    refused(409, "off", photoread.again, P, 1)
    assert launched == [] and reads() == ["wait", "wait"]


def test_press_setting_waits(launched):
    put("photos.read", "press")
    photoread.received(shoot())
    assert launched == [] and reads() == ["wait", "wait"]
    assert photoread.again(P, 2) == {"ok": True}           # 누르면 그 사진만 옮긴다
    assert reads() == ["wait", "run"] and "2.jpg" in launched[0]["prompt"] and "1.jpg" not in launched[0]["prompt"]


def test_received_twice_launches_once(launched):
    photoread.received(shoot())
    photoread.received(P)
    wrote(1, "글")
    finish(P)
    photoread.received(P)                   # 못 옮긴 것이 있어도 다시 받은 것으로 또 띄우지 않는다
    assert len(launched) == 1 and reads() == ["done", "fail"]
    photoread.received("c" * 32)


def test_start_takes_what_is_not_done(launched):
    shoot(count=3)
    photos.save_text(P, 1, "사람 글")
    photoread.start(P)
    wrote(2, "글")
    finish(P)
    assert reads() == ["done", "done", "fail"]
    photoread.start(P)
    assert reads() == ["done", "done", "run"] and "3.jpg" in launched[1]["prompt"] and "2.jpg" not in launched[1]["prompt"]
    wrote(3, "셋째")
    finish(P)
    assert photoread.start(P) is False and photoread.start("c" * 32) is False and len(launched) == 2


def test_one_session_at_a_time(launched):
    photoread.start(shoot())
    refused(409, "busy", photoread.start, P)
    refused(409, "busy", photoread.again, P, 1)
    for n in (1, 2):                        # 사람이 다 고쳐도 세션은 아직 돈다
        photos.save_text(P, n, "사람 글")
    refused(409, "busy", photoread.again, P, 1, force=True)
    assert len(launched) == 1 and [s["edited"] != "" for s in photos.load(P)["shots"]] == [True, True]


def test_start_after_a_lost_session_keeps_what_it_wrote(launched, live):
    photoread.start(shoot())
    wrote(1, "앞 세션의 글")
    live["v"] = set()
    old_run(secs=60)
    assert photoread.start(P) is True
    assert reads() == ["done", "run"] and photos.text(P, 1) == "앞 세션의 글" and len(launched) == 2


@pytest.mark.parametrize("res", [("", 1, "자리가 없다"), OSError("claude 가 없다")])
def test_failed_launch_is_fail(monkeypatch, res):
    def run(*a, **kw):
        if isinstance(res, Exception):
            raise res
        return res
    monkeypatch.setattr(meetings.dispatch, "run_claude", run)
    assert photoread.start(shoot()) is False
    assert reads() == ["fail", "fail"] and "없다" in photos.load(P)["run"]["why"]
    photos.update(P, lambda r: r["shots"][0].update(read="done"))
    photos._write_file(photos._text_path(P, 1), "잘 옮긴 글".encode())
    got = photoread.again(P, 1)             # 진 뒤에 바로 다시 누를 수 있다
    assert got["ok"] is False and "없다" in got["why"]
    assert reads() == ["done", "fail"] and photos.text(P, 1) == "잘 옮긴 글"      # 새 글이 없으면 있던 글로 돌아간다


def test_unsure_launch_stays_until_the_sweep(monkeypatch):
    def run(*a, **kw):
        raise subprocess.TimeoutExpired("claude", 30)
    monkeypatch.setattr(meetings.dispatch, "run_claude", run)
    assert photoread.start(shoot(count=1)) is True and reads() == ["run"]
    photoread.sweep(time.time() + 60)
    assert reads() == ["run"]
    photoread.sweep(time.time() + reply.LOST_S + 5)
    assert reads() == ["fail"]


# ── 거두기 ──────────────────────────────────────────────────────────────

def test_done_collects():
    photoread.start(shoot())
    wrote(1, "출고 화면\r\n- [[?단말]] 교체\n\n")
    wrote(2, "[[못 읽음]]\n")
    assert finish(P)["ok"] is True
    assert reads() == ["done", "done"]
    assert (photos.text(P, 1), photos.text(P, 2)) == ("출고 화면\n- [[?단말]] 교체", "[[못 읽음]]")
    assert not os.path.exists(os.path.join(folder(), "read"))
    assert finish(P)["ok"] is True and reads() == ["done", "done"]        # 두 번 불러도 그대로다


def test_empty_file_is_no_letters():
    photoread.start(shoot())
    wrote(1, "")
    wrote(2, " \n")
    finish(P)
    assert reads() == ["none", "none"] and photos.text(P, 1) == ""


def test_missing_file_is_fail():
    photoread.start(shoot())
    wrote(2, "글")
    finish(P)
    assert reads() == ["fail", "done"]


def test_only_regular_files_of_known_shots_are_taken(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("바깥 글", encoding="utf-8")
    photoread.start(shoot(count=4))
    at = os.path.join(folder(), "read")
    os.symlink(secret, os.path.join(at, "1.md"))
    os.mkfifo(os.path.join(at, "2.md"))
    os.mkdir(os.path.join(at, "3.md"))
    wrote(4, "가" * photoread.TEXT_MAX)
    wrote(9, "없는 사진")
    wrote("../photo.json.x", "남는 글")
    finish(P)
    assert reads() == ["fail", "fail", "fail", "done"]
    words = photos.text(P, 4)
    assert 0 < len(words.encode()) <= photoread.TEXT_MAX and set(words) == {"가"}
    assert not os.path.exists(os.path.join(folder(), "9.md")) and secret.read_text(encoding="utf-8") == "바깥 글"


def test_a_linked_read_folder_is_not_followed(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "1.md").write_text("바깥 글", encoding="utf-8")
    shoot(count=1)
    os.symlink(out, os.path.join(folder(), "read"))
    photoread.start(P)
    assert not os.path.islink(os.path.join(folder(), "read"))
    os.rmdir(os.path.join(folder(), "read"))
    os.symlink(out, os.path.join(folder(), "read"))
    finish(P)
    assert reads() == ["fail"] and (out / "1.md").exists() and not os.path.lexists(os.path.join(folder(), "read"))


def test_person_text_wins_over_a_running_read():
    photoread.start(shoot())
    photos.save_text(P, 1, "사람 글")
    wrote(1, "세션 글")
    wrote(2, "둘째")
    finish(P)
    assert (photos.text(P, 1), photos.text(P, 2)) == ("사람 글", "둘째")
    first = photos.load(P)["shots"][0]
    assert first["read"] == "done" and first["edited"]


def test_again_on_edited_text_asks_first(launched):
    photos.save_text(shoot(), 1, "사람 글")
    refused(409, "edited", photoread.again, P, 1)
    assert launched == [] and photos.text(P, 1) == "사람 글"
    assert photoread.again(P, 1, force=True) == {"ok": True}
    wrote(1, "새로 읽은 글")
    finish(P)
    first = photos.load(P)["shots"][0]
    assert (photos.text(P, 1), first["read"], first["edited"]) == ("새로 읽은 글", "done", "")
    refused(404, "photo", photoread.again, P, 7)
    refused(404, "photo", photoread.again, P2, 1)


@pytest.mark.parametrize("left", [None, "", "\n"])
def test_failed_again_keeps_the_person_text(left):
    photos.save_text(shoot(count=1), 1, "사람 글")
    photoread.again(P, 1, force=True)
    if left is not None:                    # 글자가 없다고 보았거나, 아무것도 안 썼다
        wrote(1, left)
    finish(P)
    first = photos.load(P)["shots"][0]
    assert (photos.text(P, 1), first["read"]) == ("사람 글", "done") and first["edited"]


def test_person_saves_during_a_forced_read():
    photos.save_text(shoot(count=1), 1, "사람 글")
    photoread.again(P, 1, force=True)
    photos.save_text(P, 1, "그 사이에 또 고친 글")
    wrote(1, "세션 글")
    finish(P)
    assert photos.text(P, 1) == "그 사이에 또 고친 글"


def test_done_after_delete_makes_nothing():
    photoread.start(shoot())
    photos.drop(P)
    os.makedirs(os.path.join(folder(), "read"))     # 세션이 뒤늦게 쓰면 폴더가 다시 선다
    wrote(1, "글")
    refused(404, "photo", photoread.done, P)
    photoread.sweep(time.time() + 9999)
    assert photos.load(P) is None and not os.path.exists(os.path.join(folder(), "1.md"))


def test_delete_while_launching(monkeypatch):
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: photos.drop(P) or ("run-1", 0, ""))
    photoread.start(shoot())
    assert photos.load(P) is None and not os.path.exists(folder())


# ── 말없이 끝난 세션 ─────────────────────────────────────────────────────

def test_silent_end_becomes_fail_after_the_grace(live):
    photoread.start(shoot())
    photoread.start(shoot(P2))
    for n in (1, 2):
        wrote(n, f"글 {n}", P2)
    photoread.sweep(time.time() + 3600)     # 둘 다 살아 있다
    assert reads() == reads(P2) == ["run", "run"]
    live["v"] = set()
    photoread.sweep(time.time() + meetings.RUN_GRACE_S - 5)
    assert reads() == ["run", "run"]
    photoread.sweep(time.time() + meetings.RUN_GRACE_S + 5)
    assert reads() == ["fail", "fail"] and reads(P2) == ["done", "done"]
    assert photos.text(P2, 2) == "글 2"


def test_unknown_liveness_waits_longer(live):
    live["v"] = None
    photoread.start(shoot(count=1))
    photoread.sweep(time.time() + reply.LOST_S - 5)
    assert reads() == ["run"]
    photoread.sweep(time.time() + reply.LOST_S + 5)
    assert reads() == ["fail"]


def test_sweep_survives_one_bad_set(live, monkeypatch):
    for pid in (P, P2):
        photoread.start(shoot(pid, 1))
    live["v"], real = set(), photos.update
    monkeypatch.setattr(photos, "update", lambda pid, fn: (_ for _ in ()).throw(OSError(5, "EIO")) if pid == P2 else real(pid, fn))
    photoread.sweep(time.time() + 60)
    assert (reads(), reads(P2)) == (["fail"], ["run"])


# ── 정리에 건넨다 ─────────────────────────────────────────────────────────

def note_file(mid):
    path = os.path.join(meetings.MEETINGS_DIR, mid, "photos.md")
    return open(path, encoding="utf-8").read() if os.path.exists(path) else None


def summed(mid, told=True):
    """정리 세션이 요약을 쓰고 끝난다. `told` 가 거짓이면 끝을 못 알렸다."""
    path = os.path.join(meetings.MEETINGS_DIR, mid, "notes.md")
    with open(path, "a", encoding="utf-8") as f:
        f.write("# 요약\n")
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료"})
    if told:
        assert pickroute.tidied(mid, {})[0] == 200


def tidy(mid):
    """재정리해서 끝까지 간다."""
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "처리중"})
    meetings.launch(mid)
    summed(mid)


def test_tidy_reads_ready_text_only(launched):
    mid = meet()
    ready(P2, "둘째 보드", at=T + 3000, to=mid)
    shoot(P, 3, at=T + 1800, to=mid)
    photoread.start(P)
    wrote(1, "첫 보드 [[못 읽음]]")
    wrote(2, "")
    finish(P)                               # 하나는 글, 하나는 글자 없음, 하나는 못 옮김
    launched.clear()
    tidy(mid)
    got = note_file(mid)
    assert got.index("첫 보드 [[못 읽음]]") < got.index("둘째 보드") and "사진 2" not in got.split("둘째 보드")[0]
    path = os.path.join(meetings.MEETINGS_DIR, mid, "photos.md")
    assert path in launched[0]["prompt"] and "첫 보드" not in launched[0]["prompt"]
    assert photos.load(P)["sum"] == photos.load(P2)["sum"] == [mid]
    photofit.move(P, "")                    # 하나를 떼고 재정리한다
    tidy(mid)
    assert "첫 보드" not in note_file(mid) and (photos.load(P)["sum"], photos.load(P2)["sum"]) == ([], [mid])
    photofit.move(P2, "")
    tidy(mid)
    assert note_file(mid) is None and photos.load(P2)["sum"] == [] and "photos.md" not in launched[-1]["prompt"]


# ── 정리가 읽은 사진을 지운다 ─────────────────────────────────────────────

def by_person(pid, _mid):
    photofit.move(pid, "")
    assert photo_page.do_delete(pid, {})["ok"]


def by_phone(pid, mid):
    photos.update(pid, lambda r: r.update(want="meeting"))      # 저절로 붙은 것을 이 회의의 것이 아니라고 했다
    photofit.not_this(pid, mid)
    assert photodoor.Door.call("drop", {"id": pid}, {}, 1) == (200, {})


def by_meeting(pid, _mid):
    other = meet("다른 회의")
    photofit.move(pid, other)
    assert meetings.handle_delete(other, pics=photo_page.count(other))[0] == 302


WAYS = [by_person, by_phone, by_meeting]


@pytest.mark.parametrize("way", WAYS)
def test_a_deleted_photo_takes_its_words_out_of_the_meeting(launched, way):
    mid = meet()
    ready(P, "지울 보드", to=mid)
    ready(P2, "남을 보드", at=T + 3000, to=mid)
    tidy(mid)
    ready("c" * 32, "정리 뒤에 온 보드", at=T + 3100, to=mid)
    way(P, mid)
    assert photos.load(P) is None
    got = note_file(mid)
    assert "남을 보드" in got and "지울 보드" not in got and "정리 뒤에 온" not in got       # 요약이 안 읽은 글은 넣지 않는다
    assert photofit.left_behind(mid) and "요약이 사진의 글도 읽었다" in photo_page.mail_line(mid)
    assert photo_page.MARK_LEFT in photo_page.card(mid, "t")
    way(P2, mid)
    assert note_file(mid) is None and photofit.left_behind(mid)
    tidy(mid)                               # 재정리하면 요약에 남은 것이 없다
    assert not photofit.left_behind(mid) and photo_page.MARK_LEFT not in photo_page.card(mid, "t")


@pytest.mark.parametrize("way", WAYS)
def test_deleting_a_photo_no_summary_read_marks_nothing(launched, way):
    mid = meet()
    ready(P, "지울 보드", to=mid)
    before = meetings.load_meta(mid)
    way(P, mid)
    assert photos.load(P) is None and meetings.load_meta(mid) == before and not photofit.left_behind(mid)


def test_a_photo_is_deleted_even_if_the_meeting_cannot_be_rewritten(launched, monkeypatch, capsys):
    mid = meet("새나가면 안 되는 제목")
    ready(P, "지울 보드", to=mid)
    ready(P2, "남을 보드", at=T + 3000, to=mid)
    tidy(mid)
    real, real_json = photos._write_file, photos._write_json

    def full(path, data):
        if path.endswith("photos.md"):
            raise OSError(28, "No space left on device", path)
        real(path, data)
    monkeypatch.setattr(photos, "_write_file", full)
    photo_page.do_delete(P, {})
    assert photos.load(P) is None and note_file(mid) is None and photofit.left_behind(mid)
    ready("c" * 32, "또 지울 보드", at=T + 3100, to=mid)
    photos.update("c" * 32, lambda r: r.update(sum=[mid]))
    monkeypatch.setattr(photos, "_write_json", lambda path, obj: (_ for _ in ()).throw(OSError(28, "x")) if mid in path else real_json(path, obj))
    photo_page.do_delete("c" * 32, {})
    assert photos.load("c" * 32) is None
    err = capsys.readouterr().err
    assert "OSError" in err and "제목" not in err and mid not in err


def test_a_photo_deleted_while_the_tidy_is_being_handed_is_not_left(launched, monkeypatch):
    """정리에 건네는 사이에 지우는 쪽은 다 건넨 뒤를 기다린다 — 안 기다리면 `sum` 이 아직 비어 파일에 글이 남는다."""
    mid = meet()
    ready(P, "지울 보드", to=mid)
    real, going = photoread._put_note, []

    def hand(*a):
        got = real(*a)
        going.append(threading.Thread(target=photo_page.do_delete, args=(P, {})))
        going[0].start()
        going[0].join(0.3)
        return got
    monkeypatch.setattr(photoread, "_put_note", hand)
    meetings.launch(mid)
    going[0].join(10)
    monkeypatch.setattr(photoread, "_put_note", real)
    assert photos.load(P) is None and note_file(mid) is None and not photofit.left_behind(mid)        # 지금 요약은 이 글을 모른다
    summed(mid)
    assert photofit.left_behind(mid)


# 정리가 끝난 때에 요약이 읽은 것을 적는다 — 그 전에는 옛 요약 기준의 말이 선다


def lines(mid, *pids):
    """`(사진 카드의 요약 줄이 「읽었다」인 묶음, 남은 말이 섰나, 메일이 읽었다고 하나)`"""
    meta = {"status": "완료"}
    return ({p for p in pids if photo_page._summed(photos.load(p), mid, meta) == "요약은 이 글도 함께 읽고 썼다."},
            photofit.left_behind(mid), "요약이 사진의 글도 읽었다" in photo_page.mail_line(mid))


def boom():
    raise OSError(5, "ssh")


@pytest.mark.parametrize("how", ["no_repo", "rc", "raises", "dies"])
def test_a_failed_tidy_keeps_what_the_old_summary_read(launched, live, monkeypatch, how):
    mid = meet()
    for n, pid in enumerate((P, P2, "c" * 32)):
        ready(pid, f"보드 {n}", at=T + 1800 + n, to=mid)
    tidy(mid)
    photofit.move(P, "")
    photo_page.do_delete(P2, {})                    # 옛 요약에 둘의 글이 남았다
    late = ready("d" * 32, "늦은 보드", at=T + 3000, to=mid)
    before = lines(mid, "c" * 32, late)
    assert before == ({"c" * 32}, True, True)
    fails = {"no_repo": lambda *a, **k: (_ for _ in ()).throw(meetings.repos.NoLaunchRepo("없다")), "rc": lambda *a, **k: ("", 1, "ssh"),
             "raises": lambda *a, **k: boom(), "dies": lambda *a, **k: ("run-77", 0, "")}
    real = meetings.dispatch.run_claude
    monkeypatch.setattr(meetings.dispatch, "run_claude", fails[how])
    assert meetings.handle_rerun(mid)[0] == 302
    live["v"] = set()
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    photoread.sweep(time.time() + 600)
    assert lines(mid, "c" * 32, late) == before and photos.load(P)["sum"] == [mid]
    photofit.move("c" * 32, "")                     # 진 뒤에 떼고 지워도 옛 요약의 말이다
    photo_page.do_delete(late, {})
    assert note_file(mid) is None and lines(mid) == (set(), True, True)
    monkeypatch.setattr(meetings.dispatch, "run_claude", real)
    tidy(mid)
    assert lines(mid) == (set(), False, False) and photos.load(P)["sum"] == photos.load("c" * 32)["sum"] == []


@pytest.mark.parametrize("told", [True, False])
def test_what_changes_while_the_tidy_runs(launched, monkeypatch, told):
    """건넨 뒤 끝나기 전 — 뗀 것과 지운 것은 새 요약에 남은 말이 되고, 고친 것과 늦게 온 것은 새 요약이 안 읽은 글이다."""
    stays, off, gone, fixed, late = (c * 32 for c in "abcde")
    mid = meet()
    for n, pid in enumerate((stays, off, gone, fixed)):
        ready(pid, f"보드 {n}", at=T + 1800 + n, to=mid)
    meetings.launch(mid)
    assert lines(mid, stays, off, fixed) == (set(), False, False)       # 아직 아무 요약도 안 읽었다
    photofit.move(off, "")
    photos.save_text(fixed, 1, "고친 보드")
    ready(late, "늦은 보드", at=T + 3000, to=mid)
    assert not photofit.left_behind(mid)
    summed(mid, told)
    if not told:                                    # 끝을 못 알렸으면 5분 일이 닫는다
        photoread.sweep(time.time())
    assert lines(mid, stays, fixed, late) == ({stays}, True, True)
    photofit.move(off, mid)
    assert not photofit.left_behind(mid)
    photo_page.do_delete(fixed, {})
    assert photofit.left_behind(mid) and lines(mid, stays, off)[0] == {stays, off}


@pytest.mark.parametrize("way", WAYS)
def test_deleted_while_the_tidy_runs(launched, way):
    mid = meet()
    ready(P, "지울 보드", to=mid)
    ready(P2, "남을 보드", at=T + 3000, to=mid)
    meetings.launch(mid)
    way(P, mid)
    assert "지울" not in note_file(mid) and "남을" in note_file(mid) and not photofit.left_behind(mid)
    summed(mid)
    assert lines(mid, P2) == ({P2}, True, True)


def test_a_session_that_wrote_the_notes_and_died_is_counted(launched, monkeypatch):
    mid = meet()
    ready(P, "보드", to=mid)
    meetings.launch(mid)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 요약\n")
    photoread.sweep(time.time())
    assert photos.load(P)["sum"] == []              # 아직 쓰는 중일 수 있다
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    meetings._write_meta(mid, {**meetings.load_meta(mid), "run": {"label": "run-1", "at": int(time.time()) - 600, "rc": 0}})
    photoread.sweep(time.time())
    assert photos.load(P)["sum"] == [mid]


def _dead(mid, monkeypatch):
    """요약을 안 고치고 죽은 것을 5분 일이 본다."""
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    meta = meetings.load_meta(mid)
    meetings._write_meta(mid, {**meta, "status": "처리중", "run": {**meta["run"], "at": int(time.time()) - meetings.RUN_GRACE_S - 1}})
    rec = photoread.note(mid)
    photoread._keep(mid, {**rec, "at": rec["at"] - meetings.RUN_GRACE_S - 2})
    photoread.sweep(time.time())


def test_a_dead_tidy_that_left_the_notes_alone_forgets_what_it_was_given(launched, monkeypatch):
    mid = meet()
    ready(P, "보드", to=mid)
    meetings.launch(mid)
    assert "hand" in photoread.note(mid)
    _dead(mid, monkeypatch)
    assert "hand" not in photoread.note(mid) and note_file(mid) is None
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 다른 까닭으로 바뀐 요약\n")
    photoread.settle(mid)
    assert photos.load(P)["sum"] == []


def test_a_hand_not_yet_launched_is_kept(launched, monkeypatch):
    """앞 정리가 진 기록이 남은 채 다시 건넨 순간 — 그 기록은 이번 것이 아니다."""
    mid = meet()
    ready(P, "보드", to=mid)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "처리중",
                               "run": {"label": "", "at": int(time.time()) - 600, "rc": 1}})
    photoread.for_tidy(mid, os.path.join(meetings.MEETINGS_DIR, mid))
    photoread.sweep(time.time())
    assert photoread.note(mid)["hand"] and note_file(mid)


def test_a_last_tidy_that_cannot_be_written_does_not_keep_its_hand(launched, monkeypatch, capsys):
    """앞 정리가 읽은 것을 적다 져도 이번에 건넨 것으로 갈아 쓴다."""
    mid = meet()
    ready(P, "보드", to=mid)
    meetings.launch(mid)
    photofit.move(P, "")
    real = photoread._settle
    monkeypatch.setattr(photoread, "_settle", lambda mid: (_ for _ in ()).throw(OSError(5, "EIO")))
    assert photoread.for_tidy(mid, os.path.join(meetings.MEETINGS_DIR, mid)) == ""
    assert photoread.note(mid).get("hand") in (None, {})
    monkeypatch.setattr(photoread, "_settle", real)
    assert "앞 정리가 읽은 사진" in capsys.readouterr().err
    summed(mid)
    assert photos.load(P)["sum"] == []


def test_no_meeting_folder_yet_is_quiet(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "none"))
    photoread.sweep(time.time())
    out = capsys.readouterr()
    assert "회의록 자리" not in out.out + out.err


def test_unreadable_settings_are_a_failed_launch(launched, monkeypatch):
    monkeypatch.setattr(photoread, "_opts", lambda: (_ for _ in ()).throw(RuntimeError("설정이 깨졌다")))
    assert photoread.start(shoot()) is False and not launched
    assert reads() == ["fail", "fail"] and "설정이 깨졌다" in photos.load(P)["run"]["why"]


def test_a_sum_that_could_not_be_written_is_written_later(launched, monkeypatch):
    mid = meet()
    ready(P, "보드", to=mid)
    ready(P2, "보드 둘", at=T + 3000, to=mid)
    meetings.launch(mid)
    real = photos.update
    monkeypatch.setattr(photos, "update", lambda pid, fn: (_ for _ in ()).throw(OSError(5, "EIO")) if pid == P2 else real(pid, fn))
    summed(mid)
    assert (photos.load(P)["sum"], photos.load(P2)["sum"]) == ([mid], [])
    monkeypatch.setattr(photos, "update", real)
    photoread.sweep(time.time())
    assert photos.load(P2)["sum"] == [mid]


def test_the_note_of_the_last_tidy_goes_even_when_the_lock_fails(launched, monkeypatch):
    mid = meet()
    ready(P, "보드", to=mid)
    tidy(mid)
    assert note_file(mid)
    monkeypatch.setattr(photos, "locked", boom)
    assert photoread.for_tidy(mid, os.path.join(meetings.MEETINGS_DIR, mid)) == "" and note_file(mid) is None


def test_no_ready_text_no_note(launched):
    mid = meet()
    photoread.start(shoot(to=mid))
    launched.clear()
    meetings.launch(mid)
    assert note_file(mid) is None and "photos.md" not in launched[0]["prompt"] and photos.load(P)["sum"] == []


def test_prompt_has_the_note_even_with_own_rules_file(launched, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    mine = tmp_path / ".claude" / "commands" / "meeting-notes.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("## 정리 코어\n## 자동 모드\n", encoding="utf-8")
    mid = meet()
    ready(P, "보드 글", to=mid)
    meetings.launch(mid)
    p = launched[-1]["prompt"]
    assert str(mine) in p and photoread.PHOTO_NOTE.format(path=os.path.join(meetings.MEETINGS_DIR, mid, "photos.md")) in p
    assert "[[못 읽음]]" in photoread.PHOTO_NOTE and "whiteboard" in photoread.PHOTO_NOTE


def test_for_tidy_failure_still_launches(launched, monkeypatch, capsys):
    mid = meet("새나가면 안 되는 제목")
    ready(P, "보드 글", to=mid)
    tidy(mid)
    assert photos.load(P)["sum"] == [mid]
    real = photos._write_file

    def full(path, data):
        if path.endswith("photos.md"):
            raise OSError(28, "No space left on device", path)
        real(path, data)
    monkeypatch.setattr(photos, "_write_file", full)
    tidy(mid)
    assert len(launched) == 3 and "photos.md" not in launched[-1]["prompt"] and note_file(mid) is None
    assert photos.load(P)["sum"] == []      # 이번 요약은 이 글을 안 읽는다
    monkeypatch.setattr(photofit, "on", lambda mid: (_ for _ in ()).throw(OSError(5, "EIO")))
    meetings.launch(mid)
    err = capsys.readouterr().err
    assert len(launched) == 4 and "OSError" in err and mid not in err and "보드 글" not in err


# ── 길과 끝 명령 ─────────────────────────────────────────────────────────

def _cli():
    loader = importlib.machinery.SourceFileLoader("photo_done", os.path.join(_PLUGIN, "bin", "photo-done"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("photo_done", loader))
    loader.exec_module(mod)
    return mod


def test_cli_reports_through_the_console(monkeypatch, capsys):
    assert os.access(os.path.join(_PLUGIN, "bin", "photo-done"), os.X_OK)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    mod = _cli()
    photoread.start(shoot())
    wrote(1, "보드 글")
    old_run(secs=60)
    with LiveConsole() as lc:
        monkeypatch.setattr(config, "cli_token", lambda: (TOKEN, lc.base))
        assert mod.main(["photo-done", P]) == 0
        assert reads() == ["done", "fail"]
        photoread.start(shoot("e" * 32))                # 막 띄운 것은 콘솔이 안 거둔다 — 「ok」 라고 말하지 않는다
        capsys.readouterr()
        assert mod.main(["photo-done", "e" * 32]) == 1
        assert "거두지 않았다" in capsys.readouterr().err and reads("e" * 32) == ["run", "run"]
        photos.drop(P)
        capsys.readouterr()
        assert mod.main(["photo-done", P]) == 0         # 그 사이에 지운 묶음 — 할 말이 없다
        assert capsys.readouterr().err == ""
        monkeypatch.setattr(config, "cli_token", lambda: ("틀린-토큰".encode().hex(), lc.base))
        assert mod.main(["photo-done", P2]) == 1
    monkeypatch.setattr(config, "cli_request", lambda *a, **kw: pytest.fail("부르면 안 된다"))
    for bad in ([], [P, "--x"], ["../" + P], [P.upper()]):
        assert mod.main(["photo-done", *bad]) == 2
    monkeypatch.setattr(config, "cli_token", lambda: ("", ""))
    assert mod.main(["photo-done", P]) == 1


def test_registered():
    import tick                         # `console` 이 켜진 플러그인을 싣는다
    assert dict(tick.TICKS).get("photo_read") is photoread.sweep
    assert {s.key: s.default for s in photoread.SPECS} == {"photos.model": "opus", "photos.effort": "-"}
    assert set(photoread.SPECS) <= {s for specs in meetings.LAUNCH_SPECS.values() for s in specs}


# ── 수리 1회차 ───────────────────────────────────────────────────────────

def test_the_real_argv_is_shut(monkeypatch):
    """`run_claude` 부터 wrapper 에 줄 인자까지 — 대역은 프로세스 하나다."""
    import claude_run
    ran = []
    monkeypatch.setattr(dispatch, "run_claude", _RUN)
    monkeypatch.setattr(dispatch.subprocess, "run", lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "once", ""))
    assert photoread.start(shoot()) is True, photos.load(P)["run"]
    (argv,) = [a for a in ran if claude_run.WRAPPER in a]
    assert base64.b64decode(argv[-1]).decode() == folder() and argv[argv.index(claude_run.WRAPPER) + 8] == "shut"


def test_allow_opens_both_forms_of_a_home_path(launched, monkeypatch):
    monkeypatch.setattr(meetings, "CLI_ROOT", "~/git/watchdog")
    monkeypatch.setenv("HOME", "/h")
    photoread.start(shoot())
    tail = f"git/watchdog/plugins/meetings/bin/photo-done {P}"
    assert launched[0]["allow"][2:] == [f"Bash(~/{tail}:*)", f"Bash(/h/{tail}:*)"] and f"~/{tail}" in launched[0]["prompt"]


def test_reread_that_writes_nothing_keeps_the_old_text():
    ready(P, "잘 옮긴 글")
    photoread.again(P, 1)
    finish()
    assert reads() == ["done"] and photos.text(P, 1) == "잘 옮긴 글"
    photoread.again(P, 1)
    wrote(1, "")
    finish()
    assert reads() == ["none"] and photos.text(P, 1) == ""      # 세션의 글은 세션이 거둔다


def test_a_late_end_of_the_last_session_does_not_end_the_new_one():
    photoread.start(shoot())
    wrote(1, "첫 장")
    got = photoread.done(P)                     # 앞 세션이 뒤늦게 부른 것이다 — 거두지 않았다고 답한다
    assert got["ok"] is False and "fail" not in got and got["why"]
    assert reads() == ["run", "run"] and os.path.exists(os.path.join(folder(), "read", "1.md"))
    wrote(2, "둘째 장")
    photoread.done(P)                           # 빠르게 다 읽은 것은 기다리지 않는다
    assert reads() == ["done", "done"]


def test_note_goes_by_the_time_of_each_photo(launched):
    mid = meet()
    ready(P, "가", "나", "다", at=T + 1800, to=mid)
    ready(P2, "라", at=T + 1860, to=mid)
    photos.update(P, lambda r: [r["shots"][0].update(at=stamp(T + 1920)), r["shots"][1].update(at=stamp(T + 1810)),
                                r["shots"][2].update(at=stamp(T + 1810))] and None)
    meetings.launch(mid)
    got = note_file(mid)
    assert [w for w in got.split("\n") if w in "가나다라" and w] == ["나", "다", "라", "가"]


def test_a_picked_model_of_another_driver_leaves_a_note(launched, monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    put("driver.on", "both")
    put("driver.default", "api")
    photoread.start(shoot())
    assert "note" not in photos.load(P)["run"]              # 아무도 안 고른 값이다
    put("photos.model", "fake-big")
    photoread.start(shoot(P2))
    note = photos.load(P2)["run"]["note"]
    assert "fake-big" in note and "opus" in note and [c["model"] for c in launched] == ["opus", "opus"]


def test_a_held_console_leaves_the_photos_waiting(monkeypatch):
    ready(P2, "있던 글")
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: dispatch._held("s", "이사 중"))
    photoread.received(shoot())
    assert reads() == ["wait", "wait"]
    got = photoread.again(P, 1)                             # 풀릴 때까지 누를 수 있고, 까닭을 말한다
    assert got["ok"] is False and "이사 중" in got["why"] and reads() == ["wait", "wait"]
    photoread.again(P2, 1)
    assert reads(P2) == ["done"]


def test_one_bad_sum_does_not_stop_the_rest(launched, monkeypatch):
    mid = meet()
    ready(P, "가", to=mid)
    ready(P2, "나", at=T + 3000, to=mid)
    real = photos.update
    monkeypatch.setattr(photos, "update", lambda pid, fn: (_ for _ in ()).throw(OSError(5, "EIO")) if pid == P2 else real(pid, fn))
    tidy(mid)
    assert photos.load(P)["sum"] == [mid] and photos.load(P2)["sum"] == [] and "photos.md" in launched[-1]["prompt"]
