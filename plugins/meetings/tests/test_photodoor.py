"""사진의 문(`photodoor.py`, 이슈 #20792) — 폰 앱의 네 끝과 브라우저의 올리기·「넣기」·「회의」 줄. 세션은 늘 대역이고, 회의는 지어낸
것이며 시각은 어제에서 센다."""
import hashlib
import os
import shutil
import struct
import sys
import time

import pytest

import apprec
import tracker
import defaults
import meetings
import photodoor
import photofit
import photoread
import photos
import recdoor

T = int(time.time()) // 3600 * 3600 - 86400
P, P2 = "a" * 32, "b" * 32
Door, Note = photodoor.Door, photodoor.Note


def stamp(at):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at))


def jpeg():
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 30, 40, 1) + b"\x01\x11\x00"
    return b"\xff\xd8\xff\xfe\x00\x02" + sof + b"\xff\xd9"


def seed(at, name="회의", minutes=60):
    words = f"00:00\n첫 말\n{minutes // 60}:{minutes % 60:02d}:00\n끝 말\n"
    clock = time.strftime("%y%m%d_%H%M%S", time.localtime(at))
    return meetings.create_meeting(words, name, "audio", orig_name=f"{name}_{clock}.m4a")


def record(at):
    """폰이 보냈고 아직 글이 아닌 녹음."""
    data = str(at).encode()
    rec = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "회의.m4a", "title": "회의",
                      "kind": "meeting", "src": "voice", "at": time.strftime("%y%m%d_%H%M%S", time.localtime(at))}, "phone-1")
    apprec.part(rec["id"], 0, data)
    apprec.update(rec["id"], secs=3600.0)


def body(pid=P, count=2, at=T + 1800, want="meeting", to="", datas=None):
    datas = datas or [jpeg()] * count
    return {"id": pid, "at": stamp(at), "want": want, "to": to,
            "shots": [{"n": n, "at": stamp(at), "size": len(d)} for n, d in enumerate(datas, 1)]}


def call(end, data, **query):
    return Door.call(end, data, query, 1)


def part(n, data, pid=P, off=0):
    return call("part", data, id=pid, n=str(n), off=str(off))


def send(pid=P, **kw):
    assert call("new", body(pid, **kw)) == (200, {"state": "receiving", "got": {"1": 0, "2": 0}})
    assert part(1, jpeg(), pid) == (200, {"got": len(jpeg()), "state": "receiving"})
    assert part(2, jpeg(), pid) == (200, {"got": len(jpeg()), "state": "ready"})
    return call("state", {"id": pid})[1]


def upload(pid=P, count=2, at=T + 1800):
    for n in range(1, count + 1):
        Note.put(pid, n, jpeg(), stamp(at))


def refused(code, word, fn, *args):
    with pytest.raises(photos.Refused) as e:
        fn(*args)
    assert (e.value.code, e.value.word) == (code, word)


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    calls = []

    def run(prompt, seq, **kw):
        assert not photos._held
        calls.append(prompt)
        return f"run-{len(calls)}", 0, ""
    monkeypatch.setattr(meetings.dispatch, "run_claude", run)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {f"run-{n}" for n in range(1, 9)})
    monkeypatch.setattr(meetings, "launch", lambda mid: None)
    monkeypatch.setattr(recdoor, "wake", lambda: None)
    monkeypatch.setattr(photoread, "can", lambda: True)
    return calls


# ── 폰 앱 ──────────────────────────────────────────────────────────────


def test_two_photos_join_the_meeting(launched):
    mid = seed(T, "주간 회의")
    got = send()
    assert got["state"] == "ready" and got["got"] == {"1": len(jpeg()), "2": len(jpeg())}
    assert got["place"] == {"act": "join", "title": "주간 회의", "start": stamp(T), "url": f"/meetings/{mid}"}
    assert photos.load(P)["to"] == mid and len(launched) == 1


@pytest.mark.parametrize("seeds, want, act", [((), "meeting", "wait"), ((T, T + 120), "meeting", "ask"), ((T,), "memo", "memo")])
def test_where_it_lands(seeds, want, act):
    for i, at in enumerate(seeds):
        seed(at, f"회의{i}", minutes=30)
    got = send(want=want)
    assert got["place"]["act"] == act and got["place"]["url"] == f"/photos/{P}"


def test_the_same_requests_again_answer_the_same(launched):
    seed(T)
    send()
    assert call("new", body()) == (200, {"state": "ready", "got": {"1": len(jpeg()), "2": len(jpeg())}})
    code, obj = part(2, jpeg())
    assert (code, obj["error"], obj["got"]) == (409, "offset", len(jpeg()))
    assert len(launched) == 1


def test_broken_second_photo_says_which():
    bad = b"not a picture"
    assert call("new", body(datas=[jpeg(), bad]))[0] == 200
    assert part(1, jpeg())[0] == 200
    code, obj = part(2, bad)
    assert (code, obj["error"], obj["n"]) == (415, "shot", 2)


def test_app_picked_meeting_that_is_gone_is_refused():
    code, obj = call("new", body(to="20260101-000000-abcd"))
    assert (code, obj["error"]) == (404, "meeting") and photos.got(P)["state"] == "none"


def test_dropped_set_and_bad_values():
    send()
    assert call("drop", {"id": P}) == (200, {}) and call("drop", {"id": P}) == (200, {})
    assert call("state", {"id": P}) == (200, {"state": "gone", "got": {}, "place": None})
    assert call("new", body())[1]["error"] == "gone"
    assert call("new", {"id": 5})[0] == 400
    assert call("part", b"x", id=P2, n="one", off="0")[0] == 400
    assert call("nope", {})[0] == 404


def test_cannot_write_is_off(monkeypatch, tmp_path):
    assert Door.can()
    flat = tmp_path / "file"
    flat.write_text("x")
    monkeypatch.setattr(photos, "ROOT", str(flat / "photos"))
    assert not Door.can()
    assert call("state", {"id": P})[1]["error"] == "off"


@pytest.mark.parametrize("step", ["settle", "received"])
def test_a_failing_hook_does_not_change_the_answer(monkeypatch, capsys, step):
    def boom(pid):
        raise RuntimeError("비밀 제목")
    monkeypatch.setattr(photofit if step == "settle" else photoread, step, boom)
    send()
    upload(P2)
    assert Note.commit(P2, "memo", "file")["ok"] is True
    assert "비밀 제목" not in capsys.readouterr().err


def _boom(*a):
    raise RuntimeError("비밀 제목")


@pytest.mark.parametrize("to, line", [("meet:wait", "회의록이 되면 저절로 붙는다"), ("memo", "메모로 남겼다")])
def test_commit_succeeds_when_the_answer_cannot_be_built(monkeypatch, capsys, to, line):
    monkeypatch.setattr(photodoor, "_place", _boom)
    upload()
    assert Note.commit(P, to, "file") == {"ok": True, "go": f"/photos/{P}", "line": line}
    assert photos.load(P) is not None and "비밀 제목" not in capsys.readouterr().err


def test_state_leaves_place_out_when_it_cannot_be_measured(monkeypatch, capsys):
    monkeypatch.setattr(photodoor, "_place", _boom)
    got = send()
    assert got == {"state": "ready", "got": {"1": len(jpeg()), "2": len(jpeg())}}
    assert "비밀 제목" not in capsys.readouterr().err


def test_last_part_and_commit_succeed_when_the_set_cannot_be_read_back(monkeypatch):
    call("new", body())
    part(1, jpeg())
    monkeypatch.setattr(photodoor, "_arrived", lambda pid: None)
    monkeypatch.setattr(photos, "load", _boom_load(photos.load))
    assert part(2, jpeg())[0] == 200
    upload(P2)
    assert Note.commit(P2, "memo", "file") == {"ok": True, "go": f"/photos/{P2}", "line": "메모로 남겼다"}


def _boom_load(real):
    """선 묶음을 `photodoor` 가 다시 읽을 때만 진다 — 저장소 안의 `load` 는 그대로다."""
    def load(pid):
        if sys._getframe(1).f_code.co_filename == photodoor.__file__ and os.path.isdir(os.path.join(photos.root(), pid)):
            raise OSError("x")
        return real(pid)
    return load


# ── 앱의 되돌리기(`drop`) ─────────────────────────────────────────────────


def drop(pid=P, phone=1):
    return Door.call("drop", {"id": pid}, {}, phone)


def late(got, message):
    assert got == (409, {"error": "late", "message": message})
    assert photos.got(P)["state"] != "gone"


def test_drop_takes_back_a_received_set_that_is_still_waiting():
    send()
    assert drop() == (200, {}) and photos.got(P)["state"] == "gone"


def test_drop_takes_back_a_set_still_arriving():
    call("new", body())
    part(1, jpeg())
    late(drop(phone=2), "이 폰이 보낸 사진이 아니라 관제소에서만 지울 수 있다")
    assert drop() == (200, {}) and photos.got(P)["state"] == "gone"


def test_drop_refuses_a_set_shown_in_a_meeting():
    seed(T)
    send()
    late(drop(), "이미 회의록에 붙어 관제소에서만 지울 수 있다")


def test_drop_refuses_a_set_with_edited_words():
    send()
    photos.save_text(P, 1, "고친 글")
    late(drop(), "글을 고친 것이 있어 관제소에서만 지울 수 있다")


@pytest.mark.parametrize("phone", [2, 0])
def test_drop_refuses_another_phones_set(phone):
    send()
    late(drop(phone=phone), "이 폰이 보낸 사진이 아니라 관제소에서만 지울 수 있다")


@pytest.mark.parametrize("verb", ["stay", "move"])
def test_drop_refuses_a_set_someone_put_away_in_the_console(verb):
    if verb == "move":
        seed(T)
    send()
    photofit.stay(P) if verb == "stay" else photofit.move(P, "")
    late(drop(), "관제소에서 메모로 둔 사진이라 관제소에서만 지울 수 있다")


@pytest.mark.parametrize("where", ["root", "in_root"])
def test_drop_refuses_a_set_it_cannot_read(where):
    if where == "root":
        send()
    else:
        call("new", body())
    path = os.path.join(getattr(photos, where)(), P, "photo.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{")
    assert drop(phone=2) == drop() == (409, {"error": "late", "message": "누가 보냈는지 알 수 없어 지우지 않는다"})
    assert os.path.exists(path) and not photos._gone(P)


@pytest.mark.skipif(not os.geteuid(), reason="root 는 못 읽는 파일이 없다")
def test_drop_waits_when_the_meeting_cannot_be_read():
    mid = seed(T)
    send()
    path = meetings._meta_path(mid)
    os.chmod(path, 0)
    assert drop() == (503, {"error": "busy", "message": "회의록을 지금 못 읽는다 — 잠시 뒤 다시"})
    assert photos.load(P)
    os.chmod(path, 0o600)
    late(drop(), "이미 회의록에 붙어 관제소에서만 지울 수 있다")
    with open(path, "w", encoding="utf-8") as f:        # 깨진 것은 기다려도 안 풀린다
        f.write("{")
    late(drop(), "붙은 회의록의 기록이 깨져 관제소에서만 지울 수 있다")
    shutil.rmtree(os.path.join(meetings.MEETINGS_DIR, mid))      # 정말 없어진 회의록은 막지 않는다
    assert drop() == (200, {}) and photos.got(P)["state"] == "gone"


def test_drop_refuses_a_browser_set():
    upload()
    Note.commit(P, "memo", "file")
    late(drop(), "이 폰이 보낸 사진이 아니라 관제소에서만 지울 수 있다")


# ── 브라우저 ────────────────────────────────────────────────────────────


def test_commit_wait_joins_and_twice_is_one_set_and_one_session(launched):
    mid = seed(T)
    upload()
    first = Note.commit(P, "meet:wait", "share")
    assert first == {"ok": True, "go": f"/meetings/{mid}", "line": "회의록에 붙었다"}
    upload()                                    # 답을 못 들은 브라우저가 처음부터 다시 보낸다
    assert Note.commit(P, "meet:wait", "share") == first
    assert [r["id"] for r in photos.all_sets()] == [P] and len(launched) == 1


def test_a_new_shot_on_a_stood_set_is_refused():
    upload()
    Note.commit(P, "memo", "file")
    refused(409, "late", Note.put, P, 3, jpeg(), "")


def test_commit_named_meeting_is_not_judged_by_time():
    mid = seed(T - 30 * 86400)
    upload()
    assert Note.commit(P, f"meet:{mid}", "file") == {"ok": True, "go": f"/meetings/{mid}", "line": "회의록에 붙었다"}
    assert photofit.home(photos.load(P)) == mid


def test_commit_to_a_missing_meeting_keeps_the_photos():
    upload()
    refused(404, "meeting", Note.commit, P, "meet:20260101-000000-abcd", "share")
    assert photos.got(P)["state"] == "receiving" and len(photos.got(P)["got"]) == 2
    assert Note.commit(P, "memo", "share") == {"ok": True, "go": f"/photos/{P}", "line": "메모로 남겼다"}


@pytest.mark.parametrize("seeds, line", [((), "회의록이 되면 저절로 붙는다"), ((T, T + 120), "맞는 회의록이 둘이다"),
                                         ((T + 1700,), "이 회의의 사진인가")])
def test_commit_lines(seeds, line):
    for i, at in enumerate(seeds):
        seed(at, f"회의{i}", minutes=30)
    upload()
    assert Note.commit(P, "meet:wait", "share") == {"ok": True, "go": f"/photos/{P}", "line": line}


@pytest.mark.parametrize("to, src", [("meet:x", "share"), ("talk", "share"), ("memo", "app")])
def test_commit_bad_values(to, src):
    upload()
    refused(400, "input", Note.commit, P, to, src)


def test_missing_shot_is_refused():
    Note.put(P, 2, jpeg(), "")
    refused(409, "missing", Note.commit, P, "memo", "file")


# ── 「회의」 줄과 찾기 ──────────────────────────────────────────────────────


def day_of(at):
    """오늘이 아닌 때의 오른쪽 칸 — 날짜. 해가 다르면 해까지."""
    return at[5:10] if at[:4] == stamp(time.time())[:4] else at[:10]


def test_rows_without_a_recording():
    at = stamp(T + 1800)                                        # 어제 찍은 사진이라 시각만 적으면 오늘 회의로 읽힌다
    wait = {"to": "meet:wait", "ic": "hourglass_top", "sub": "아직 회의록이 없다. 되면 저절로 붙는다"}
    assert Note.rows(at) == [{**wait, "t": f"{at[11:16]} 무렵의 회의", "tm": day_of(at)}]
    now = stamp(time.time())
    assert Note.rows(now) == [{**wait, "t": f"{now[11:16]} 무렵의 회의", "tm": now[11:16]}]


def test_rows_with_a_recording_still_being_written():
    record(T)
    row = Note.rows(stamp(T + 1800))[0]
    assert (row["t"], row["tm"]) == (f"{stamp(T)[11:16]} 녹음의 회의", day_of(stamp(T)))
    assert row["sub"] == "글로 옮기는 중. 회의록이 되면 저절로 붙는다"


def nine():
    """어제 9시 — 회의를 여럿 세워도 자정을 넘지 않는다."""
    day = time.localtime(T)
    return int(time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 9, 0, 0, 0, 0, -1)))


def tos(rows):
    return [r["to"] for r in rows]


def test_rows_add_two_meetings_of_the_day_the_photo_was_taken_nearest_first():
    start = nine()
    mids = [seed(start + i * 7200, f"회의{i}", minutes=30) for i in range(3)]
    seed(start - 3 * 86400, "지난 회의")
    rows = Note.rows(stamp(start + 2 * 7200 - 1800))            # 어떤 회의와도 안 맞는 때. 지금은 다음 날이다
    assert tos(rows)[0] == "meet:wait" and sorted(tos(rows)[1:]) == sorted(f"meet:{m}" for m in mids[1:])
    no, day = meetings.load_meta(mids[2])["no"], stamp(start)
    row = next(r for r in rows if r["to"] == f"meet:{mids[2]}")
    assert row == {"to": f"meet:{mids[2]}", "ic": "mic", "t": row["t"], "sub": f"회의록 · M{no}",
                   "tm": day_of(day)}


def test_rows_put_the_meeting_it_would_join_first_and_drop_the_waiting_row():
    start = nine()
    mids = [seed(start + i * 7200, f"회의{i}", minutes=30) for i in range(2)]
    assert tos(Note.rows(stamp(start + 7200 + 900))) == [f"meet:{mids[1]}", f"meet:{mids[0]}"]


def test_rows_put_both_fitting_meetings_first_and_drop_the_waiting_row():
    start = nine()
    far = seed(start + 4 * 3600, "먼 회의", minutes=30)
    both = [seed(start, "앞", minutes=30), seed(start + 120, "뒤", minutes=30)]
    rows = Note.rows(stamp(start + 1800))
    assert sorted(tos(rows)) == sorted(f"meet:{m}" for m in both) and f"meet:{far}" not in tos(rows)


def test_rows_keep_the_waiting_row_when_one_meeting_is_only_asked_about():
    start = nine()
    mid = seed(start, minutes=30)
    assert tos(Note.rows(stamp(start + 60))) == ["meet:wait", f"meet:{mid}"]


def test_rows_put_the_sure_one_first_even_when_the_setting_is_to_ask():
    start = nine()
    mid = seed(start, minutes=30)
    conn = tracker.connect()
    defaults.put(conn, "photos.auto", "ask")
    conn.commit()
    conn.close()
    assert tos(Note.rows(stamp(start + 1200))) == [f"meet:{mid}"]


def test_rows_with_junk_time():
    assert tos(Note.rows("junk")) == ["meet:wait"]


def test_find_rows():
    mids = [seed(T - i * 86400, f"출고 회의{i}") for i in range(12)]
    seed(T, "입고")
    assert [r["to"] for r in Note.find("출고")] == [f"meet:{m}" for m in mids[:10]]
    assert Note.find("  ") == [] and Note.find("없는말") == []
