"""쓰던 글과 첨부를 기기 사이에 잇기의 서버 몫(이슈 #20783) — `talkdraft` 의 판 번호, 열쇠, 비밀값, 지우기. 라우트는 `test_talk_routes.py`."""
import collections
import contextlib
import errno
import json
import os
import random
import re
import shutil
import stat
import threading
import time
import types

import pytest

import imgcap
import issue_file
import migrate
import secretgate
import secretary_ledger
import sessionchat
import sessionchat_data as sd
import talkdraft as td
import teampromote
import tracker

DN1, DN2, DN3 = "a" * 20, "b" * 20, "c" * 20
P, D = "1" * 20, "2" * 20                              # 폰 화면과 데스크톱 화면(`scr`)
OK = 200, {"ok": True, "mid": "c1"}
SECRET = "비밀번호: " + "hunter2-Zx9!"            # 커밋 가림이 견본을 바꾸지 않게 이어 붙인다
NAMED = "pass" + "word=hunter2-Zx9q"


@pytest.fixture
def iid(conn):
    return sd.issue_with_session(conn)


@pytest.fixture(autouse=True)
def rules():
    """기억도 비운다 — 이름 앞이 같은 시험(값만 다른 것)은 지워진 임시 폴더의 이름을 다시 받아, 자리로는 앞 시험의 상태와 안 갈린다."""
    secretgate.reset()
    td._mem.clear()
    td._answers.clear()
    td._runs.clear()
    yield
    secretgate.reset()


def put(iid, t="", rev=None, **kw):
    """지금 판에 맞춰 쓴다 → 답."""
    code, obj = td.write(iid, {"rev": td.rev_of(iid) if rev is None else rev, "t": t, "s": "", "f": [], "kind": "phone", "dev": "p1", **kw})
    assert code == 200, obj
    return obj


def up(iid, data=b"hello", name="a.txt"):
    code, obj = td.upload(iid, name, data)
    assert code == 200 and obj.get("ok"), obj
    return obj["f"]


def disk(iid):
    """그 이슈 자리의 모든 바이트와 이름."""
    out = []
    for d, _dirs, names in os.walk(td._dir(iid)):
        for n in names:
            with open(os.path.join(d, n), "rb") as f:
                out.append(n.encode() + b"\0" + f.read())
    return b"\n".join(out)


def form(iid, k=None, dn=DN1, **kw):
    return {n: [v] for n, v in {"text": "안녕", "draft": k or td.look(iid)["k"], "dn": dn, **kw}.items()}


def send(iid, fields, files=(), run=None):
    """`console._drafted` 와 같은 꼴 → (답, 몸통이 받은 것들)."""
    seen = []

    def body(fields, files):
        seen.append((fields, files))
        return (run or (lambda: (200, {"ok": True, "mid": "c1"})))()
    with td.sending(iid, fields, list(files)) as s:
        got = s.refused or s.done(*body(s.fields, s.files))
    return got, seen


# ── 판 번호와 쓰기 ────────────────────────────────────────────────────

def test_write_read_and_disk_modes(iid):
    assert td.rev_of(iid) == 0 and td.look(iid)["rev"] == 0
    before = int(time.time() * 1000)
    got = put(iid, "쓰던 글", ago=5000)
    assert got["rev"] >= before and td.KEY_RE.fullmatch(got["k"])
    now = td.look(iid)
    assert (now["t"], now["kind"], now["k"], now["held"], now["alt"]) == ("쓰던 글", "phone", got["k"], False, None)
    assert 5000 <= now["ago"] < 60_000
    assert {"spent", "files", "at"}.isdisjoint(now)
    d = td._dir(iid)
    assert stat.S_IMODE(os.stat(td.base()).st_mode) == stat.S_IMODE(os.stat(d).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(os.path.join(d, "state.json")).st_mode) == 0o600


def test_state_survives_a_restart(iid):
    got = put(iid, "쓰던 글\ud800")
    td._mem.clear()
    assert td.rev_of(iid) == got["rev"] and td.look(iid)["t"] == "쓰던 글\ud800"


def test_broken_state_file_is_forgotten_but_revision_moves_on(iid, capsys):
    rev = put(iid, "글")["rev"]
    with open(os.path.join(td._dir(iid), "state.json"), "w") as f:
        f.write("{")
    td._mem.clear()
    assert td.rev_of(iid) == 0 and "못 읽었다" in capsys.readouterr().err
    assert put(iid, "다시")["rev"] >= rev


def test_stale_revision_gets_409_with_the_current_state(iid):
    old = put(iid, "하나")["rev"]
    new = put(iid, "둘")["rev"]
    assert new > old
    code, obj = td.write(iid, {"rev": old, "t": "늦게 온 옛 글", "f": []})
    assert code == 409 and obj["now"]["t"] == "둘" and obj["now"]["rev"] == new
    assert td.look(iid)["t"] == "둘"


def test_same_content_does_not_move_the_revision(iid):
    rev = put(iid, "글")["rev"]
    assert put(iid, "글", rev=1)["rev"] == rev


def test_photo_from_the_other_device_does_not_make_it_the_later_typist(iid):
    put(iid, "글", ago=9000, kind="desk")
    f = up(iid)
    put(iid, "글", f=[f], ago=0, kind="phone")
    now = td.look(iid)
    assert now["kind"] == "desk" and now["ago"] >= 9000 and [x["id"] for x in now["f"]] == [f["id"]]


def test_up_only_skips_the_revision_check_and_wakes_once(iid, monkeypatch):
    put(iid, "글")
    news = [{"name": "a.png", "size": 9, "why": "up"}, {"name": "b.zip", "size": 99, "why": "big"}]
    first = put(iid, "글", rev=1, up=news)
    assert [x["why"] for x in td.look(iid)["up"]["p1"]["l"]] == ["up", "big"]
    assert put(iid, "글", rev=1, up=news)["rev"] == first["rev"]           # 같은 소식은 아무도 안 깨운다
    real = td._ms
    monkeypatch.setattr(td, "_ms", lambda: real() + 61_000)
    assert [x["why"] for x in td.look(iid)["up"]["p1"]["l"]] == ["big"]    # 올리는 중은 60초만 믿는다
    assert put(iid, "글", rev=1, up=news)["rev"] > first["rev"]
    put(iid, "글", rev=1, up=[])
    assert td.look(iid)["up"] == {}


def test_alt_is_kept_unless_sent_and_cleared_by_null(iid):
    put(iid, "이긴 글", alt={"t": "진 글", "kind": "desk", "ago": 3000})
    alt = td.look(iid)["alt"]
    assert (alt["t"], alt["kind"]) == ("진 글", "desk") and alt["ago"] >= 3000
    put(iid, "더 친 글")
    assert td.look(iid)["alt"]["t"] == "진 글"
    put(iid, "더 친 글", alt=None)
    assert td.look(iid)["alt"] is None


@pytest.mark.parametrize("d", [
    [], "x", {"t": 3}, {"t": "", "s": "../x"}, {"f": [{"id": "../../etc"}]}, {"f": [{"id": "d0"}]}, {"f": "x"}, {"dev": "a b"},
    {"f": [{"id": 1}] * 61}, {"t": "가" * (td.TEXT_MAX + 1)}, {"alt": 3}])
def test_bad_shapes_are_400(iid, d):
    assert td.write(iid, d)[0] == 400
    assert td.rev_of(iid) == 0


def test_missing_issue_stores_nothing(conn):
    assert td.write(999, {"rev": 0, "t": "글"})[0] == 404 and td.upload(999, "a", b"x")[0] == 404
    assert not os.path.exists(td._dir(999))


def test_off_stores_nothing_and_sends_as_before(conn, iid):
    k = put(iid, "글")["k"]
    tracker.setting_set(conn, "talk.sync", "0")
    assert td.write(iid, {"rev": 0, "t": "새 글"})[1]["held"] == "off" and td.upload(iid, "a", b"x")[1] == {"held": "off"}
    assert td.move(iid, 1, 0, "글")[1] == {"held": "off"}
    for dn in (DN1, DN2):
        got, seen = send(iid, form(iid, k, dn))
        assert got[0] == 200 and len(seen) == 1
    assert "새 글".encode() not in disk(iid) and json.dumps("새 글")[1:-1].encode() not in disk(iid)


def test_what_was_sent_while_off_does_not_come_back_when_turned_on(conn, iid):
    """끈 화면의 보내기는 열쇠를 안 싣는다. 그래도 끄기 전의 초안은 치운다 — 나간 글은 비우고, 나간 글에 없는 글은 진 글로 밀어 둔다."""
    a, b = up(iid), up(iid, b"two", "b.txt")
    k = put(iid, "안녕", f=[a, b])["k"]
    tracker.setting_set(conn, "talk.sync", "0")
    assert send(iid, {"text": ["안녕"]}, run=lambda: (400, {"error": "x"}))[0][0] == 400 and td.look(iid)["t"] == "안녕"      # 안 나갔으면 그대로다
    got, seen = send(iid, {"text": ["안녕, 더 쓴 글"], "fids": [a["id"]]})
    assert got[0] == 200 and seen[0][1][0]["data"] == b"hello"
    st = td.look(iid)
    assert (st["t"], st["f"], st["alt"]) == ("", [b], None) and st["k"] != k
    tracker.setting_set(conn, "talk.sync", "1")
    assert send(iid, form(iid, k, text="안녕, 더 쓴 글", scr=P, pn="1"))[0][0] == 409      # 끄기 전부터 떠 있던 화면의 늦은 누름
    put(iid, "다른 기기의 긴 글")
    tracker.setting_set(conn, "talk.sync", "0")
    assert send(iid, {"text": ["응"]})[0][0] == 200
    st = td.look(iid)
    assert (st["t"], st["alt"]["t"]) == ("", "다른 기기의 긴 글")
    rev = st["rev"]
    assert send(iid, {"text": ["또"]})[0][0] == 200 and td.rev_of(iid) == rev      # 치울 것이 없으면 안 적는다


def test_send_without_a_key_leaves_the_draft_alone_while_on(iid):
    put(iid, "쓰던 글")
    assert send(iid, {"text": ["다른 길로 온 글"]})[0][0] == 200 and td.look(iid)["t"] == "쓰던 글"


def test_wait_wakes_on_a_write_and_gives_up_in_time(iid):
    rev = put(iid, "글")["rev"]
    assert td.wait(iid, rev, budget=0.05) is None
    got = []
    t = threading.Thread(target=lambda: got.append(td.wait(iid, rev, budget=10)))
    t.start()
    put(iid, "글 더")
    t.join(5)
    assert got[0]["t"] == "글 더"
    assert td.wait(iid, rev)["t"] == "글 더"                 # 이미 달라졌으면 안 기다린다


def test_wait_without_a_slot_answers_at_once(iid, monkeypatch):
    monkeypatch.setattr(td, "_slots", threading.BoundedSemaphore(1))
    assert td._slots.acquire(blocking=False)
    t0 = time.monotonic()
    assert td.wait(iid, 0, budget=10) is None and time.monotonic() - t0 < 5
    td._slots.release()
    rev = put(iid, "글")["rev"]
    for _ in range(3):                                        # 끝난 기다림은 자리를 돌려준다
        assert td.wait(iid, rev, budget=0.01) is None
    assert td._slots.acquire(blocking=False)


# ── 첨부 ──────────────────────────────────────────────────────────────

def test_upload_and_read_back(iid):
    f = up(iid, sd.PNG, "image.png")
    assert td.FID_RE.fullmatch(f["id"]) and f["img"] and f["type"] == "image/png" and f["name"] == "image.png"
    assert td.rev_of(iid) == 0                                # 올리기만으로는 초안이 안 바뀐다
    assert td.file(iid, f["id"])[0] == sd.PNG and td.file(iid, f["id"], small=True)[0] == sd.PNG
    put(iid, "", f=[{"id": f["id"], "name": "거짓 이름", "size": 1}])
    assert td.look(iid)["f"] == [f]                           # 이름과 크기는 올릴 때 적은 것이다
    assert td.file(iid + 1, f["id"]) is None
    for bad in ("../state.json", "d" + "0" * 15, f["id"] + ".s", "", None):
        assert td.file(iid, bad) is None


def test_unknown_attachment_is_dropped_and_told(iid):
    got = put(iid, "글", f=[{"id": "d" + "0" * 16}, {"id": 7, "name": "이슈 첨부", "size": 3, "img": False, "type": "text/plain"}])
    assert got["gone"] == ["d" + "0" * 16]
    assert [x["id"] for x in td.look(iid)["f"]] == [7]


def test_size_and_room_limits(conn, iid, monkeypatch):
    tracker.setting_set(conn, "talk.sync_mb", "1")
    assert td.upload(iid, "a", b"x" * (1024 * 1024 + 1))[1] == {"held": "big"}
    tracker.setting_set(conn, "talk.sync_mb", "0")
    assert td.upload(iid, "a", b"x")[1] == {"held": "big"}
    tracker.setting_set(conn, "talk.sync_mb", "30")
    up(iid)
    monkeypatch.setattr(td, "FULL_BYTES", 10)
    assert td.upload(iid, "a", b"x" * 20)[1] == {"held": "full"}


# ── 비밀값 ────────────────────────────────────────────────────────────

def test_flagged_text_is_not_stored_and_erases_what_was_there(iid):
    f = up(iid)
    put(iid, "비밀번호: hun", f=[f])
    got = put(iid, SECRET, f=[f])
    assert got["held"] == "secret" and "ok" not in got
    now = td.look(iid)
    assert now["held"] is True and now["t"] == "" and now["f"] == [f] and now["rev"] == got["rev"]
    assert b"hun" not in disk(iid) and SECRET.encode() not in disk(iid) and json.dumps(SECRET).encode()[1:-1] not in disk(iid)
    assert put(iid, SECRET + " 더", f=[f])["rev"] == got["rev"]              # 걸린 채 더 쳐도 다른 기기를 안 깨운다
    assert put(iid, "값을 뺐다", f=[f])["ok"] and td.look(iid)["held"] is False


def test_flagged_losing_text_holds_too(iid):
    assert put(iid, "글", alt={"t": SECRET})["held"] == "secret"
    now = td.look(iid)
    assert now["alt"] is None and now["t"] == "" and now["held"]


def test_flagged_text_on_a_stale_revision_is_409_and_not_stored(iid):
    put(iid, "글")
    code, _obj = td.write(iid, {"rev": 1, "t": SECRET})
    assert code == 409 and b"hunter2" not in disk(iid)


def test_the_front_part_of_a_flagged_text_goes_even_on_a_stale_revision(iid):
    f = up(iid)
    put(iid, "비밀번호: hun", f=[f])
    code, obj = td.write(iid, {"rev": 1, "t": SECRET, "f": []})
    assert code == 409 and obj["now"]["t"] == "" and obj["now"]["held"] and obj["now"]["f"] == [f] and b"hun" not in disk(iid)


def test_flagged_file_and_names_never_reach_the_disk(iid):
    assert td.upload(iid, "a.txt", SECRET.encode())[1] == {"held": "secret"}
    assert td.upload(iid, NAMED + ".txt", b"x")[1] == {"held": "secret"}
    assert not os.path.exists(td._dir(iid))
    put(iid, "글", f=[{"id": 3, "name": NAMED, "size": 1}], up=[{"name": NAMED, "size": 1, "why": "secret"}])
    now = td.look(iid)
    assert now["f"][0]["name"] == now["up"]["p1"]["l"][0]["name"] == "파일" and b"hunter2" not in disk(iid)


def test_unreadable_rules_store_nothing(iid, monkeypatch):
    rev = put(iid, "앞 글")["rev"]
    was = disk(iid)
    monkeypatch.setattr(secretgate, "_rules", lambda: None)
    assert put(iid, "새 글") == {"held": "rules", "rev": rev, "k": td.look(iid)["k"]}
    assert put(iid, "앞 글", up=[{"name": "a", "size": 1, "why": "up"}])["held"] == "rules"
    assert td.upload(iid, "a", b"x")[1] == {"held": "rules"} and disk(iid) == was


def test_a_broken_scan_counts_as_unreadable(iid, monkeypatch, capsys):
    def boom(*_a):
        raise RuntimeError(SECRET)
    monkeypatch.setattr(secretgate, "scan_parts", boom)
    assert put(iid, "글")["held"] == "rules"
    assert "hunter2" not in capsys.readouterr().err


# ── 보내기 ────────────────────────────────────────────────────────────

def test_requests_without_a_key_pass_untouched(iid):
    fields = {"text": ["글"], "fids": ["3,4"], "once": ["c" * 20]}
    got, seen = send(iid, fields, [{"name": "img", "filename": "a", "data": b"x"}])
    assert got[0] == 200 and seen == [(fields, [{"name": "img", "filename": "a", "data": b"x"}])]
    assert not os.path.exists(td.base())


def test_send_unpacks_files_clears_and_refuses_the_second_device(iid):
    f = up(iid, b"data", "로그.txt")
    k = put(iid, "안녕", f=[f, {"id": 7, "name": "x"}], alt={"t": "진 글"})["k"]
    got, seen = send(iid, form(iid, fids=f"7,{f['id']}"), [{"name": "img", "filename": "새것", "data": b"n"}])
    assert got[0] == 200
    fields, files = seen[0]
    assert fields["fids"] == ["7"] and [(x["name"], x["filename"], x["data"]) for x in files] == [("img", "로그.txt", b"data"), ("img", "새것", b"n")]
    now = td.look(iid)
    assert (now["t"], now["f"], now["alt"]["t"]) == ("", [], "진 글") and now["k"] != k
    got, seen = send(iid, form(iid, k, DN2))
    assert got[0] == 409 and got[1]["spent"] is True and got[1]["error"] == "다른 기기에서 이미 보냈거나 지운 글이다" and not seen
    td._mem.clear()                                           # 관제소가 다시 떠도 안다
    assert send(iid, form(iid, k, DN2))[0][0] == 409


@pytest.mark.parametrize("answer", [(409, {"error": "못 보낸다"}), (400, {"error": "x"}), (409, {"closed": 1, "sec": 3, "error": "x"})])
def test_failed_send_leaves_the_draft(iid, answer):
    put(iid, "안녕")
    was = td.look(iid)
    got, _seen = send(iid, form(iid), run=lambda: answer)
    now = td.look(iid)
    assert got == answer and (now["t"], now["rev"], now["k"]) == (was["t"], was["rev"], was["k"])
    assert send(iid, form(iid, dn=DN2))[0][0] == 200


@pytest.mark.parametrize("answer", [(502, {"mid": "c1", "state": "failed", "error": "x"}), (202, {"ok": 1, "id": 3}),
                                    (200, {"ok": False, "id": 3, "fail_kind": "cap", "error": "x"})])
def test_a_row_that_stands_clears_even_if_delivery_failed(iid, answer):
    put(iid, "안녕")
    send(iid, form(iid), run=lambda: answer)
    assert td.look(iid)["t"] == ""


def test_a_raising_body_lets_go(iid):
    put(iid, "안녕")

    def boom():
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        send(iid, form(iid), run=boom)
    assert td._runs == {} and td.look(iid)["t"] == "안녕"
    assert send(iid, form(iid, dn=DN2))[0][0] == 200


def test_two_presses_at_once_send_once(iid):
    put(iid, "안녕")
    k, entered, go, out = td.look(iid)["k"], threading.Event(), threading.Event(), {}

    def slow():
        entered.set()
        assert go.wait(10)
        assert td.rev_of(iid)                                 # 몸통이 도는 동안 자물쇠를 쥐지 않는다
        return 200, {"ok": True, "mid": "c1"}
    a = threading.Thread(target=lambda: out.update(a=send(iid, form(iid, k), run=slow)))
    a.start()
    assert entered.wait(10)
    b = threading.Thread(target=lambda: out.update(b=send(iid, form(iid, k, DN2))))
    b.start()
    assert put(iid, "안녕", up=[])["ok"]                        # 쓰기도 안 막힌다
    go.set()
    a.join(10)
    b.join(10)
    assert out["a"][0][0] == 200 and out["b"][0][0] == 409 and out["b"][0][1]["spent"] and not out["b"][1]


def test_a_holder_that_never_ends_gets_a_bounded_answer(iid, monkeypatch):
    put(iid, "안녕")
    monkeypatch.setattr(td, "HOLD_WAIT_S", 0.05)
    k = td.look(iid)["k"]
    with td.sending(iid, form(iid, k), []):
        began = time.monotonic()
        got, seen = send(iid, form(iid, k, DN2))
        took = time.monotonic() - began
    assert 0.05 <= took < 5                                   # 상한이 지나면 곧바로 답한다
    assert got[0] == 409 and got[1]["busy"] and "spent" not in got[1] and not seen


def test_same_press_again_replays_instead_of_doubling(iid):
    f = up(iid)
    put(iid, "안녕", f=[f])
    fields = form(iid, fids=f["id"])                          # `once` 가 없는 길(예약, 넘어가기, 옮기기)
    first, _seen = send(iid, fields)
    again, seen = send(iid, fields)
    assert again == first and not seen
    td._answers.clear()                                       # 관제소가 다시 떠 답을 잊었다 — 그래도 두 번은 안 간다
    got, seen = send(iid, fields)
    assert got[0] == 409 and got[1]["spent"] and got[1]["same"] and not seen
    got, seen = send(iid, fields, files=[{"filename": "n", "data": b"n"}])
    assert got[1]["same"] and not seen                        # 새 파일을 실었어도 같은 누름이면 같은 폼이다


def test_same_press_with_once_reaches_the_body_even_without_files(conn, iid, monkeypatch):
    f = up(iid)
    put(iid, "안녕", f=[f])
    fields = form(iid, fids=f["id"], once="c" * 20)
    send(iid, fields)
    monkeypatch.setattr(td, "_once_state", lambda _iid, once: "sent" if once else "")
    got, seen = send(iid, fields)
    assert got[0] == 200 and seen[0][1][0]["data"] == b"hello"          # 하루 동안은 파일도 있다
    td._unlink(td._path(iid, f["id"]))
    got, seen = send(iid, fields)
    assert got[0] == 200 and seen[0][1] == [] and seen[0][0]["fids"] == [""]
    got, seen = send(iid, {**fields, "dn": [DN2]})            # 새로 읽은 화면이 앞 `once` 로 다시 눌렀다 — 둘째 기기가 아니다
    assert got[0] == 200 and len(seen) == 1
    monkeypatch.setattr(td, "_once_state", lambda _iid, once: "failed")
    got, seen = send(iid, fields)                             # 못 간 글은 새로 보낸다 — 파일 없이 보내면 첨부를 말없이 잃는다
    assert got == (409, {"error": td.GONE, "gone": [f["id"]]}) and not seen


def test_once_state_reads_the_row(conn, iid):
    once = "c" * 20
    assert td._once_state(iid, once) == ""
    tracker.add_session_chat(conn, iid, sd.SID, "c1", "socket", "글", [], state="sent")
    conn.execute("UPDATE issue_session_chat SET once=? WHERE mid='c1'", (once,))
    conn.commit()
    assert td._once_state(iid, once) == "sent"


def test_missing_attachment_refuses_and_lets_go(iid):
    put(iid, "안녕")
    fid = "d" + "0" * 16
    got, seen = send(iid, form(iid, fids=f"{fid},5"))
    assert got == (409, {"error": td.GONE, "gone": [fid]}) and not seen
    assert td._runs == {} and td.look(iid)["t"] == "안녕"


def test_malformed_keys_are_400_and_odd_numbers_go_to_the_body(iid):
    put(iid, "안녕")
    assert send(iid, form(iid, "../x"))[0][0] == 400 and send(iid, form(iid, dn="z"))[0][0] == 400
    _got, seen = send(iid, form(iid, fids="d../../x"))
    assert seen[0][0]["fids"] == ["d../../x"]                 # 보내기의 번호 검사가 400 으로 답한다


def test_a_new_draft_in_the_meantime_is_not_cleared(iid):
    put(iid, "안녕")
    k = td.look(iid)["k"]

    def body():
        with td._cv:
            td._save(iid, {**td._load(iid), "k": "f" * 20, "t": "새 초안"})
        return 200, {"ok": True, "mid": "c1"}
    send(iid, form(iid, k), run=body)
    assert td.look(iid)["t"] == "새 초안" and td.look(iid)["k"] == "f" * 20
    assert send(iid, form(iid, k, DN2))[0][0] == 409


def test_text_typed_while_sending_is_kept_but_a_late_copy_is_not(iid):
    f, more = up(iid), up(iid, b"more", "b.txt")
    put(iid, "안녕", f=[f])
    send(iid, form(iid, fids=f["id"]), run=lambda: (put(iid, "다음 글", f=[more]), (200, {"mid": "c1"}))[1])
    now = td.look(iid)
    assert now["t"] == "다음 글" and [x["id"] for x in now["f"]] == [more["id"]]
    put(iid, "보낸 글 전", f=[])
    send(iid, form(iid, text="보낸 글 전부"), run=lambda: (put(iid, "보낸 글"), (200, {"mid": "c1"}))[1])
    assert td.look(iid)["t"] == ""


def test_dv_marks_what_the_sender_had_seen(iid):
    """다음 글을 담은 작은 요청이 큰 파일을 싣고 오는 보내기보다 먼저 닿았다."""
    f = up(iid)
    seen_rev = put(iid, "안녕", f=[f])["rev"]
    put(iid, "다음 글", f=[])
    got, seen = send(iid, form(iid, fids=f["id"], dv=str(seen_rev)))
    assert got[0] == 200 and seen[0][1][0]["data"] == b"hello"          # 초안에서 빠진 첨부도 아직 있다
    assert td.look(iid)["t"] == "다음 글"


def test_unsaved_clear_does_not_fail_the_send(iid, monkeypatch, capsys):
    put(iid, "안녕")
    fields = form(iid)

    def full(*_a):
        raise OSError(28, "no space")
    monkeypatch.setattr(td, "_put", full)
    assert send(iid, fields)[0][0] == 200
    assert td.look(iid)["t"] == "" and "못 비웠다" in capsys.readouterr().err


# ── 화면(`scr`)과 누름(`pn`) ──────────────────────────────────────────

class Press:
    """스레드에서 도는 보내기 하나. 몸통에 들면 `entered` 가 서고 `end()` 를 부를 때까지 안 끝난다."""

    def __init__(self, iid, fields, answer=OK):
        self.entered, self.go, self.answer, self.got = threading.Event(), threading.Event(), answer, None
        self.t = threading.Thread(target=self._run, args=(iid, fields), daemon=True)
        self.t.start()

    def _body(self):
        self.entered.set()
        assert self.go.wait(10)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def _run(self, iid, fields):
        try:
            self.got = send(iid, fields, run=self._body)[0]
        except RuntimeError as e:
            self.got = e

    def inside(self):
        assert self.entered.wait(10)
        return self

    def end(self):
        self.go.set()
        self.t.join(10)
        assert not self.t.is_alive()
        return self.got


@pytest.fixture
def waiting(monkeypatch):
    """앞 요청을 기다리며 잠든 수 — 잠들기 직전에 하나씩 선다."""
    asleep, real = threading.Semaphore(0), td._cv.wait

    def wait(timeout=None):
        asleep.release()
        return real(timeout)
    monkeypatch.setattr(td._cv, "wait", wait)
    return lambda: asleep.acquire(timeout=10)


def by(scr, pn, dn, k, text, **kw):
    """그 화면의 그 누름이 싣는 폼."""
    return {n: [str(v)] for n, v in {"text": text, "draft": k, "dn": dn, "scr": scr, "pn": pn, **kw}.items()}


def refused(got):
    return got[0] == 409 and got[1].get("spent") is True


def test_a_copy_written_before_the_press_goes_even_if_it_is_no_prefix(iid):
    """조합 중이던 음절은 보낸 글의 앞부분이 아니다."""
    r = put(iid, "오늘 회의 가", scr=P, pn=0)
    put(iid, "오늘 회의 간다고 하", scr=P, pn=0)                          # 답이 오기 전에 눌러 화면은 앞 판까지만 안다
    send(iid, by(P, 1, DN1, r["k"], "오늘 회의 간다고 한다", dv=r["rev"]))
    assert td.look(iid)["t"] == ""


@pytest.mark.parametrize("scr,pn,left", [(P, 0, ""), (P, 1, "안"), (P, 2, "안"), (D, 0, "안"), (D, 5, "안")])
def test_who_wrote_and_when_decides_what_stays(iid, scr, pn, left):
    """보내는 동안 온 글 — 앞부분이라도 누른 뒤에 친 것과 다른 화면의 새 판은 남는다."""
    r = put(iid, "안녕", scr=P, pn=0)
    f, g = up(iid), up(iid, b"g", "g.txt")
    put(iid, "안녕", f=[f], scr=P, pn=0)
    seen = td.rev_of(iid)
    send(iid, by(P, 1, DN1, r["k"], "안녕", dv=seen, fids=f["id"]), run=lambda: (put(iid, "안", f=[f, g], scr=scr, pn=pn), OK)[1])
    now = td.look(iid)
    assert now["t"] == left and [x["id"] for x in now["f"]] == [g["id"]]


def test_text_the_sender_had_seen_goes_whoever_wrote_it(iid):
    r = put(iid, "폰에서 친 글", scr=P, pn=0)
    f = up(iid)
    seen = put(iid, "폰에서 친 글", f=[f], scr=P, pn=0)["rev"]
    put(iid, "폰에서 친 글", f=[f], scr=P, pn=0, up=[{"name": "큰 것", "size": 1, "why": "up"}])     # 판만 오르고 글은 그대로다
    assert td.rev_of(iid) > seen
    send(iid, by(D, 1, DN1, r["k"], "데스크톱에서 고친 글", dv=seen, fids=f["id"]))
    assert td.look(iid)["t"] == "" and td.look(iid)["f"] == []


def test_writer_marks_stay_inside(iid):
    put(iid, "안녕", scr=P, pn=0)
    assert not {"w", "fw", "spent", "files", "done"} & set(td.look(iid))
    for bad in ({"scr": "x", "pn": 0}, {"scr": P, "pn": "1"}, {"scr": P, "pn": -1}, {"scr": P, "pn": True}):
        assert td.write(iid, {"rev": td.rev_of(iid), "t": "글", **bad})[0] == 400
    assert send(iid, by("x", 1, DN1, td.look(iid)["k"], "글"))[0][0] == 400
    assert send(iid, by(P, "x", DN1, td.look(iid)["k"], "글"))[0][0] == 400


@pytest.mark.parametrize("first", [0, 1])
def test_overlapping_presses_of_one_screen_all_go_and_another_screen_waits(iid, waiting, first):
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    a = Press(iid, by(P, 1, DN1, k, "첫 글")).inside()
    put(iid, "둘째 글", scr=P, pn=1)
    b = Press(iid, by(P, 2, DN2, k, "둘째 글")).inside()              # 앞 누름을 안 기다린다
    other = Press(iid, by(D, 1, DN3, k, "둘째 글"))
    assert waiting()
    order = [a, b] if first == 0 else [b, a]
    assert order[0].end()[0] == 200
    k2 = td.look(iid)["k"]
    assert waiting()                                          # 기다리던 화면이 깨어 보고 다시 잠들었다
    late = Press(iid, by(D, 1, "d" * 20, k2, "둘째 글")) if first == 0 else None     # 이어 쥔 새 열쇠도 다른 화면을 막는다
    assert late is None or waiting() and not late.entered.is_set()
    assert k2 != k and not other.entered.is_set() and order[1].end()[0] == 200
    assert refused(other.end()) and (late is None or refused(late.end()))
    assert td.look(iid)["t"] == "" and td._runs == {}
    assert send(iid, by(P, 1, DN1, k, "첫 글"))[0] == OK and send(iid, by(P, 2, DN2, k, "둘째 글"))[0] == OK        # 둘 다 되풀이로 안다


def test_the_small_second_overtakes_the_large_first(iid):
    """첫 누름이 그림을 싣고 오는 사이에 빈 칸과 다음 글, 다음 누름이 먼저 닿았다."""
    f = up(iid)
    r = put(iid, "사진 설명", f=[f], scr=P, pn=0)
    k = r["k"]
    k2 = put(iid, "", scr=P, pn=1)["k"]
    assert k2 != k                                            # 다 지우면 열쇠가 바뀐다
    put(iid, "둘째", scr=P, pn=1)
    got, seen = send(iid, by(P, 2, DN2, k, "둘째"))            # 새 열쇠를 아직 모른다
    assert got[0] == 200 and seen and td.look(iid)["t"] == ""
    put(iid, "셋째 치는 중", scr=P, pn=2)
    got, seen = send(iid, by(P, 1, DN1, k, "사진 설명", fids=f["id"], dv=r["rev"]))
    assert got[0] == 200 and seen[0][1][0]["data"] == b"hello" and td.look(iid)["t"] == "셋째 치는 중"
    assert refused(send(iid, by(D, 1, DN3, k, "사진 설명"))[0]) and refused(send(iid, by(D, 1, DN3, k2, "둘째"))[0])


def test_a_press_with_an_old_key_also_holds_its_own_text_under_the_new_key(iid, waiting):
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "첫 글"))
    k2 = put(iid, "둘째 글", scr=P, pn=1)["k"]
    b = Press(iid, by(P, 2, DN2, k, "둘째 글")).inside()
    other = Press(iid, by(D, 1, DN3, k2, "둘째 글"))
    assert waiting() and not other.entered.is_set()
    assert b.end()[0] == 200 and refused(other.end()) and td.look(iid)["t"] == ""
    assert send(iid, by(P, 3, "d" * 20, k2, "셋째 글"))[0] == OK           # 그 새 열쇠도 이 화면이 쓴 것으로 적힌다


def test_an_old_key_waits_for_the_screen_that_took_its_text(iid, waiting):
    """데스크톱이 폰의 둘째 글을 새 열쇠로 보내는 중에 폰의 둘째 누름이 옛 열쇠로 왔다."""
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "첫 글"))
    k2 = put(iid, "둘째 글", scr=P, pn=1)["k"]
    d = Press(iid, by(D, 1, DN3, k2, "둘째 글")).inside()
    b = Press(iid, by(P, 2, DN2, k, "둘째 글"))
    assert waiting()
    assert d.end()[0] == 200 and refused(b.end()) and not b.entered.is_set()


def test_a_failing_press_leaves_the_key_to_the_other_press_of_the_screen(iid, waiting):
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    a = Press(iid, by(P, 1, DN1, k, "첫 글"), RuntimeError("x")).inside()
    b = Press(iid, by(P, 2, DN2, k, "둘째 글")).inside()
    d = Press(iid, by(D, 1, DN3, k, "첫 글"))
    assert waiting()
    assert isinstance(a.end(), RuntimeError) and waiting() and not d.entered.is_set()      # 깨어 보고 다시 잠든다
    assert b.end()[0] == 200 and refused(d.end())
    assert send(iid, by(P, 1, DN1, k, "첫 글"))[0][0] == 200                                # 못 간 누름은 다시 간다
    assert td._runs == {}


def test_all_presses_failing_hands_the_key_to_the_other_screen(iid, waiting):
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    a = Press(iid, by(P, 1, DN1, k, "첫 글"), (409, {"error": "x"})).inside()
    d = Press(iid, by(D, 1, DN3, k, "첫 글"))
    assert waiting()
    a.end()
    assert d.inside().end()[0] == 200


def test_the_same_press_waits_for_itself(iid, waiting):
    k = put(iid, "글", scr=P, pn=0)["k"]
    a = Press(iid, by(P, 1, DN1, k, "글")).inside()
    again = Press(iid, by(P, 1, DN1, k, "글"))
    assert waiting()
    assert a.end() == OK and again.end() == OK and not again.entered.is_set()


def test_requests_without_a_screen_never_share(iid, waiting):
    k = put(iid, "글")["k"]
    a = Press(iid, form(iid, k)).inside()
    b = Press(iid, form(iid, k, DN2))
    assert waiting() and a.end()[0] == 200 and refused(b.end())


def test_reload_while_sending_keeps_what_the_new_page_wrote(iid):
    k = put(iid, "글", scr=P, pn=0)["k"]
    new = "3" * 20                                            # 다시 읽은 화면 — 누른 수가 0 부터다
    seen = td.rev_of(iid)
    send(iid, by(P, 3, DN1, k, "글", dv=seen), run=lambda: (put(iid, "글 뒤에 더", scr=new, pn=0), OK)[1])
    assert td.look(iid)["t"] == "글 뒤에 더"
    assert send(iid, by(P, 3, DN1, k, "글", dv=seen))[0] == OK             # 답을 잃은 화면의 물음은 옛 누름 그대로 온다


def test_a_deleted_draft_is_not_sent_by_a_screen_that_was_away(iid):
    k = put(iid, "옛 글", scr=P, pn=0)["k"]
    k2 = put(iid, "", scr=D, pn=0)["k"]
    put(iid, "새 글", scr=D, pn=0)
    got, seen = send(iid, by(P, 1, DN1, k, "옛 글"))
    assert refused(got) and not seen and td.look(iid)["t"] == "새 글" and td.look(iid)["k"] == k2


def test_delete_and_retype_goes_with_the_key_from_before(iid):
    k = put(iid, "옛 글", scr=P, pn=0)["k"]
    put(iid, "", scr=P, pn=0)
    put(iid, "다시 친 글", scr=P, pn=0)
    assert send(iid, by(P, 1, DN1, k, "다시 친 글"))[0][0] == 200 and td.look(iid)["t"] == ""


def test_an_emptied_box_does_not_hide_who_really_sent(iid, waiting):
    """데스크톱이 그 글을 보내는 중에 폰도 눌렀다. 폰의 빈 칸이 먼저 닿아 열쇠가 폰의 이름으로 바뀌었다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    d = Press(iid, by(D, 1, DN3, k, "글")).inside()
    put(iid, "", scr=P, pn=1)
    a = Press(iid, by(P, 1, DN1, k, "글"))
    assert waiting() and d.end()[0] == 200 and refused(a.end()) and not a.entered.is_set()


def test_unknown_keys_are_spent_unless_the_server_forgot(iid):
    first = k = put(iid, "옛 글")["k"]
    for n in range(td.SPENT_KEEP + 1):
        assert send(iid, form(iid, k, f"{n:020x}"))[0][0] == 200
        k = td.look(iid)["k"]
    assert first not in [x[0] for x in td._load(iid)["spent"]]
    got, seen = send(iid, by(P, 1, DN1, first, "옛 글"))
    assert refused(got) and not seen
    shutil.rmtree(td.base())                                  # 자리를 잃었다 — 아는 열쇠가 없으니 막지 않는다
    td._mem.clear()
    assert send(iid, by(P, 1, DN1, first, "옛 글"))[0][0] == 200


@pytest.mark.parametrize("dv", [{}, {"dv": 0}])
@pytest.mark.parametrize("when", ["before", "during", "after"])
def test_the_first_message_leaves_no_copy_even_before_the_key_is_known(iid, when, dv):
    """대화의 첫 글 — 첫 쓰기의 답이 오기 전에 눌러 화면이 열쇠를 모른다. 글도 사진도 초안으로 다시 서지 않는다."""
    f, got = up(iid), []

    def write():
        got.append(td.write(iid, {"rev": 0, "t": "안녕하", "f": [f], "scr": P, "pn": 0}))
    if when == "before":
        write()
    answer, seen = send(iid, by(P, 1, DN1, "", "안녕하세요", fids=f["id"], **dv), run=lambda: (when == "during" and write(), OK)[1])
    if when == "after":
        write()
    now = td.look(iid)
    assert answer == OK and seen[0][1][0]["data"] == b"hello" and (now["t"], now["f"]) == ("", [])
    assert got[0][0] == 200 and got[0][1]["ok"] and td.KEY_RE.fullmatch(got[0][1]["k"]) and got[0][1]["rev"] > 0
    if when == "after":
        assert (now["rev"], now["k"]) == (got[0][1]["rev"], got[0][1]["k"])
    else:
        assert now["k"] != got[0][1]["k"] and refused(send(iid, by(D, 1, DN2, got[0][1]["k"], "안녕하"))[0])


def test_a_photo_alone_sent_without_a_key_does_not_come_back(iid):
    f = up(iid)
    td.write(iid, {"rev": 0, "t": "", "f": [f], "scr": P, "pn": 0})
    send(iid, by(P, 1, DN1, "", "", fids=f["id"]))
    assert td.look(iid)["f"] == []


def test_a_photo_sent_without_a_key_leaves_only_the_other_screens_part(iid):
    mine, other = up(iid), up(iid, b"o", "o.txt")
    put(iid, "", f=[mine], scr=P, pn=0)
    put(iid, "데스크톱 글", f=[mine, other], scr=D, pn=0)
    send(iid, by(P, 1, DN1, "", "", fids=mine["id"], dv=0))
    assert td.look(iid)["t"] == "데스크톱 글" and td.look(iid)["f"] == [other]


def test_a_failed_press_without_a_key_changes_nothing(iid):
    put(iid, "안녕", scr=P, pn=0)
    was = td.look(iid)
    assert send(iid, by(P, 1, DN1, "", "안녕"), run=lambda: (409, {"error": "x"}))[0][0] == 409
    assert {**td.look(iid), "ago": 0} == {**was, "ago": 0}
    assert put(iid, "안녕하세요", scr=P, pn=0)["ok"] and td.look(iid)["t"] == "안녕하세요"        # 누른 수도 안 적었다


def test_a_press_without_a_key_leaves_other_screens_text(iid):
    put(iid, "데스크톱 글", scr=D, pn=0)
    was = td.look(iid)
    assert send(iid, by(P, 1, DN1, "", "폰 글"))[0] == OK
    assert td.look(iid)["t"] == "데스크톱 글" and td.look(iid)["k"] == was["k"]


@pytest.mark.parametrize("dv", [{}, {"dv": 0}])
def test_a_press_without_a_key_neither_waits_nor_is_refused_for_other_text(iid, dv):
    k = put(iid, "데스크톱 글", scr=D, pn=0)["k"]
    d = Press(iid, by(D, 1, DN3, k, "데스크톱 글")).inside()
    assert send(iid, by(P, 1, DN1, "", "폰 글", **dv))[0] == OK
    assert d.end()[0] == 200 and td.look(iid)["t"] == ""
    assert send(iid, by(P, 1, DN2, "", "폰 글", **dv))[0] == OK


def test_a_press_without_a_key_makes_another_screen_wait(iid, waiting):
    k = put(iid, "글", scr=P, pn=0)["k"]
    a = Press(iid, by(P, 1, DN1, "", "글")).inside()
    d = Press(iid, by(D, 1, DN3, k, "글"))
    assert waiting() and a.end()[0] == 200 and refused(d.end())


def test_a_stale_write_never_brings_the_text_back(iid):
    """누르기 전에 쓴 사본이 보내기가 다 끝난 뒤에 왔다. 화면이 새 판을 이미 받아 판이 맞아도 마찬가지다."""
    r = put(iid, "글", scr=P, pn=0)
    send(iid, by(P, 1, DN1, r["k"], "글", dv=r["rev"]))
    now = td.look(iid)
    for rev in (r["rev"], now["rev"]):
        code, got = td.write(iid, {"rev": rev, "t": "글 옛 사본", "scr": P, "pn": 0})
        assert code == 200 and got == {"ok": True, "rev": now["rev"], "k": now["k"]} and td.look(iid)["t"] == ""
    code, got = td.write(iid, {"rev": now["rev"], "t": SECRET, "scr": P, "pn": 0, "alt": {"t": "진 글"}})
    assert got.get("ok") and td.look(iid)["held"] is False and td.look(iid)["alt"]["t"] == "진 글"
    td._mem.clear()                                           # 관제소가 다시 떠도 안다
    assert td.write(iid, {"rev": td.rev_of(iid), "t": "글 옛 사본", "scr": P, "pn": 0})[0] == 200 and td.look(iid)["t"] == ""
    assert put(iid, "다음 글", scr=P, pn=1)["ok"] and td.look(iid)["t"] == "다음 글"


def test_a_stale_write_over_someone_elses_text_gets_the_current_state(iid):
    """받았다고 답하면 화면은 그 판을 제 옛 글로 알고, 이어 올리는 빈 칸이 남의 글을 지운다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "글"))
    put(iid, "데스크톱 글", scr=D, pn=0)
    code, got = td.write(iid, {"rev": td.rev_of(iid), "t": "글", "scr": P, "pn": 0})
    assert code == 409 and got["now"]["t"] == "데스크톱 글" and td.look(iid)["t"] == "데스크톱 글"


def test_an_older_press_settling_late_does_not_lower_the_mark(iid):
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(P, 2, DN2, k, "둘째"))
    send(iid, by(P, 1, DN1, k, "첫째"))
    assert td.write(iid, {"rev": td.rev_of(iid), "t": "둘", "scr": P, "pn": 1})[0] == 200 and td.look(iid)["t"] == ""


# ── 다른 화면이 이 누름의 글을 이미 가져갔다 ──────────────────────────

def second(iid):
    """폰의 첫 글이 나가고 둘째 글이 새 열쇠의 초안으로 섰다. 폰은 그 답을 못 받아 옛 열쇠로 누른다 → (옛 열쇠, 새 열쇠)."""
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "첫 글"))
    return k, put(iid, "둘째 글", scr=P, pn=1)["k"]


@pytest.mark.parametrize("blank", ["", "before", "during", "after"])
def test_text_already_sent_by_another_screen_is_not_sent_again(iid, blank):
    """누른 화면은 곧바로 빈 칸을 올린다. 그것이 데스크톱의 보내기와 어느 차례로 닿아도 같다."""
    k, k2 = second(iid)

    def clear():
        put(iid, "", scr=D, pn=1)
    if blank == "before":
        clear()
    assert send(iid, by(D, 1, DN3, k2, "둘째 글"), run=lambda: (blank == "during" and clear(), OK)[1])[0] == OK
    if blank == "after":
        clear()
    td._mem.clear()
    got, seen = send(iid, by(P, 2, DN2, k, "둘째 글"))
    assert refused(got) and not seen


def test_first_text_already_sent_by_another_screen_is_refused_without_a_key(iid):
    k = put(iid, "안녕", scr=P, pn=0)["k"]
    assert send(iid, by(D, 1, DN3, k, "안녕"))[0] == OK
    got, seen = send(iid, by(P, 1, DN1, "", "안녕"))
    assert refused(got) and not seen


@pytest.mark.parametrize("ends", [True, False])
@pytest.mark.parametrize("cleared", [False, True])
@pytest.mark.parametrize("keyed", [False, True])
def test_a_press_waits_while_another_screen_is_sending_its_text(iid, waiting, keyed, cleared, ends):
    """폰의 빈 칸이 먼저 닿아 초안에서 그 글이 사라졌어도, 데스크톱이 싣고 있는 것은 그 글이다."""
    k, k2 = second(iid) if keyed else ("", put(iid, "안녕", scr=P, pn=0)["k"])
    pn = 2 if keyed else 1
    d = Press(iid, by(D, 1, DN3, k2, "글"), OK if ends else (409, {"error": "x"})).inside()
    if cleared:
        put(iid, "", scr=P, pn=pn)
    a = Press(iid, by(P, pn, DN2, k, "글"))
    assert waiting() and not a.entered.is_set()
    d.end()
    if ends:
        assert refused(a.end()) and not a.entered.is_set()
    else:
        assert a.inside().end() == OK                         # 데스크톱이 못 보냈으면 이 누름이 보낸다


@pytest.mark.parametrize("keyed", [False, True])
def test_another_screen_that_sent_a_different_text_does_not_stop_the_press(iid, keyed):
    """데스크톱은 폰의 새 글을 못 본 채 제 글을 보냈다."""
    if keyed:
        k = put(iid, "첫 글", scr=P, pn=0)["k"]
        send(iid, by(P, 1, DN1, k, "첫 글"))
    r = put(iid, "데스크톱 글", scr=D, pn=0)
    put(iid, "폰의 글", scr=P, pn=1 if keyed else 0)
    assert send(iid, by(D, 1, DN3, r["k"], "데스크톱 글", dv=r["rev"]))[0] == OK and td.look(iid)["t"] == "폰의 글"
    got, seen = send(iid, by(P, 2, DN2, k, "폰의 글") if keyed else by(P, 1, DN2, "", "폰의 글"))
    assert got == OK and seen and td.look(iid)["t"] == ""


def test_an_earlier_text_of_the_same_screen_taken_does_not_stop_a_later_press(iid):
    k, k2 = second(iid)
    assert send(iid, by(D, 1, DN3, k2, "둘째 글"))[0] == OK
    assert refused(send(iid, by(P, 2, DN2, k, "둘째 글"))[0])
    assert send(iid, by(P, 3, "d" * 20, k, "셋째 글"))[0] == OK            # 그 뒤의 누름은 다른 글이다


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("blank", [False, True])
def test_the_next_text_after_another_screen_sent_goes(iid, blank, late):
    """데스크톱이 폰의 글을 보냈고, 폰은 그것을 알고 다음 글을 쳤다. 폰은 그새 누른 적이 없어 누른 수로는 앞 글과 안 갈린다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    d = Press(iid, by(D, 1, DN3, k, "글")).inside()
    k2 = put(iid, "", scr=D, pn=1)["k"]
    if not late:
        d.end()
        k2 = td.look(iid)["k"]
    put(iid, "다음 글", scr=P, pn=0)
    if blank:
        put(iid, "", scr=P, pn=1)
    if late and blank:
        d.end()                                               # 데스크톱의 행이 폰의 열쇠가 바뀐 뒤에 섰다
    got, seen = send(iid, by(P, 1, DN2, k2, "다음 글"))
    assert got == OK and seen
    d.end()


def test_a_copy_that_lands_while_its_text_is_being_sent_is_not_offered(iid, waiting):
    """폰이 보내는 중에 그 글의 사본이 늦게 서서 데스크톱에 보였다."""
    a = Press(iid, by(P, 1, DN1, "", "안녕")).inside()
    k = put(iid, "안녕", scr=P, pn=0)["k"]
    d = Press(iid, by(D, 1, DN3, k, "안녕"))
    assert waiting() and a.end() == OK and refused(d.end()) and not d.entered.is_set()


@pytest.mark.parametrize("how", ["inherited", "old key", "no key"])
def test_the_key_stays_held_after_the_next_text_covers_the_one_being_sent(iid, waiting, how):
    """폰이 보내는 글 위에 다음 글이 섰다. 데스크톱에는 아직 앞 글이 보여, 그 열쇠로 보내면 같은 글이 두 번 나간다."""
    if how == "no key":
        k2, pn = put(iid, "글", scr=P, pn=0)["k"], 1
        b = Press(iid, by(P, pn, DN2, "", "글")).inside()
    elif how == "old key":
        (k, k2), pn = second(iid), 2
        b = Press(iid, by(P, pn, DN2, k, "둘째 글")).inside()
    else:
        k, pn = put(iid, "첫 글", scr=P, pn=0)["k"], 2
        a = Press(iid, by(P, 1, DN1, k, "첫 글")).inside()
        put(iid, "둘째 글", scr=P, pn=1)
        b = Press(iid, by(P, pn, DN2, k, "둘째 글")).inside()
        a.end()
        k2 = td.look(iid)["k"]
    seen = td.rev_of(iid)
    put(iid, "그다음 글", scr=P, pn=pn)
    d = Press(iid, by(D, 1, DN3, k2, "둘째 글", dv=seen))
    assert waiting() and b.end() == OK and refused(d.end()) and not d.entered.is_set()
    assert td.look(iid)["t"] == "그다음 글"


def test_the_same_press_without_a_key_replays(iid, waiting):
    a = Press(iid, by(P, 1, DN1, "", "안녕")).inside()
    again = Press(iid, by(P, 1, DN1, "", "안녕"))
    assert waiting() and a.end() == OK and again.end() == OK and not again.entered.is_set()


def test_a_row_that_already_stands_wins_over_the_refusal(iid, monkeypatch):
    k, k2 = second(iid)
    send(iid, by(D, 1, DN3, k2, "둘째 글"))
    monkeypatch.setattr(td, "_once_state", lambda _iid, once: "sent" if once else "")
    got, seen = send(iid, by(P, 2, DN2, k, "둘째 글", once="c" * 20))
    assert got == OK and len(seen) == 1                       # 몸통이 앞 답을 준다


def body_fails():
    return 500, {"error": "x"}


@pytest.mark.parametrize("keyed", [False, True])
def test_a_photo_alone_already_sent_by_another_screen_is_not_sent_again(iid, keyed):
    """글이 없으면 쓴 이로는 못 안다. 나간 첨부의 번호로 안다."""
    f = up(iid)
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "첫 글"))
    k2 = put(iid, f=[f], scr=P, pn=1)["k"]
    assert send(iid, by(D, 1, DN3, k2, "", fids=f["id"]))[0] == OK
    td._mem.clear()
    got, seen = send(iid, by(P, 2, DN2, k if keyed else "", "", fids=f["id"]))
    assert refused(got) and not seen


@pytest.mark.parametrize("blank", [False, True])
def test_a_photo_press_waits_while_another_screen_is_sending_that_photo(iid, waiting, blank):
    f = up(iid)
    k = put(iid, f=[f], scr=P, pn=0)["k"]
    d = Press(iid, by(D, 1, DN3, k, "", fids=f["id"])).inside()
    if blank:
        put(iid, scr=P, pn=1)                                 # 폰의 빈 칸이 먼저 닿아 초안에는 사진이 없다
    a = Press(iid, by(P, 1, DN1, "", "", fids=f["id"]))
    assert waiting() and not a.entered.is_set()
    d.end()
    assert refused(a.end()) and not a.entered.is_set()


def test_a_photo_the_other_screens_empty_box_took_is_not_sent_twice(iid):
    """데스크톱이 눌러 그 빈 칸이 보내기보다 먼저 닿았고, 그 틈에 폰의 누름이 왔다."""
    f = up(iid)
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, k, "첫 글"))
    k2 = put(iid, f=[f], scr=P, pn=1)["k"]
    put(iid, scr=D, pn=1)
    assert refused(send(iid, by(P, 2, DN2, k, "", fids=f["id"]))[0])
    assert send(iid, by(D, 1, DN3, k2, "", fids=f["id"]))[0] == OK


def test_a_photo_brought_back_by_undo_goes_under_the_newer_key(conn, iid):
    f = up(iid)
    k = put(iid, f=[f], scr=P, pn=0)["k"]
    assert send(iid, by(D, 1, DN3, k, "", fids=f["id"]))[0] == OK
    row(conn, iid, OK[1]["mid"], "withdrawn")
    k2 = put(iid, f=[f], scr=D, pn=1)["k"]                    # 데스크톱이 보낸 글을 되돌렸다
    assert send(iid, by(P, 1, DN1, k2, "", fids=f["id"]))[0] == OK and td.look(iid)["f"] == []


@pytest.mark.parametrize("pn,left", [(1, "응"), (0, "")])
def test_the_same_text_typed_again_while_it_is_being_sent_stays(iid, pn, left):
    """누른 뒤에 친 같은 글은 새 글이고, 누르기 전 것이 다시 닿은 것은 사본이다."""
    r = put(iid, "응", scr=P, pn=0)

    def body():
        assert put(iid, "응", scr=P, pn=pn)["rev"] == r["rev"]
        td._mem.clear()                                       # 디스크에도 적혔다
        return OK
    send(iid, by(P, 1, DN1, r["k"], "응", dv=r["rev"]), run=body)
    assert td.look(iid)["t"] == left


def test_a_late_copy_does_not_make_the_text_older(iid):
    r = put(iid, "응", scr=P, pn=0)

    def body():
        put(iid, "응", scr=P, pn=1)
        put(iid, "응", scr=P, pn=0)
        put(iid, "응", scr=D, pn=7)                           # 그대로 되올린 다른 화면은 쓴 이가 아니다
        return OK
    send(iid, by(P, 1, DN1, r["k"], "응", dv=r["rev"]), run=body)
    assert td.look(iid)["t"] == "응" and td._load(iid)["w"]["scr"] == P


def test_the_same_text_written_again_is_still_the_text_the_other_screen_saw(iid):
    """못 보낸 글이 글 칸에 돌아와 다시 올라왔다. 데스크톱이 본 것은 그 글이다."""
    r = put(iid, "글", scr=P, pn=0)
    send(iid, by(P, 1, DN1, "", "글"), run=body_fails)
    put(iid, "글", scr=P, pn=1)
    assert send(iid, by(D, 1, DN2, r["k"], "글", dv=r["rev"]))[0] == OK and td.look(iid)["t"] == ""
    assert refused(send(iid, by(P, 2, DN3, "", "글"))[0])


@pytest.mark.parametrize("flying", [False, True])
@pytest.mark.parametrize("fails", [1, 3])
def test_a_text_that_failed_here_and_went_from_another_screen_is_not_sent_again(iid, waiting, fails, flying):
    r = put(iid, "글", scr=P, pn=0)
    for n in range(1, fails + 1):
        send(iid, by(P, n, f"{n:020x}", "", "글"), run=body_fails)
    d = Press(iid, by(D, 1, DN2, r["k"], "글", dv=r["rev"])).inside()
    if not flying:
        d.end()
    a = Press(iid, by(P, fails + 1, DN3, "", "글"))
    if flying:
        assert waiting()
        d.end()
    assert refused(a.end()) and not a.entered.is_set()


def test_the_press_after_a_refusal_goes_but_the_refused_one_stays_refused(iid):
    """거절을 보고 다시 누른 것은 알고 누른 것이다. 답을 잃어 같은 누름이 다시 온 것은 아니다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "글"))
    late = by(P, 1, DN2, "", "글")
    assert refused(send(iid, late)[0]) and refused(send(iid, late)[0])
    td._mem.clear()
    assert refused(send(iid, late)[0])
    assert send(iid, by(P, 2, DN3, "", "다른 글"))[0] == OK


def test_a_refusal_of_one_press_does_not_let_the_very_text_out_again(iid):
    """겹쳐 누른 것 가운데 다른 글이 먼저 거절됐다. 뒤이은 누름은 그 답을 보기 전에 누른 것이다(`dv`). 새 판을 받고 친 같은 글은 간다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "글"))
    assert refused(send(iid, by(P, 1, DN2, "", "다른 글", dv=0))[0])
    got = send(iid, by(P, 2, DN3, "", "글", dv=0))[0]
    assert refused(got) and got[1]["same"] is True
    assert send(iid, by(P, 3, "d" * 20, td.look(iid)["k"], "글", dv=td.rev_of(iid)))[0] == OK


def test_a_text_of_an_earlier_successful_press_does_not_stop_the_next(iid):
    """폰이 둘째 글을 먼저 보냈고, 데스크톱이 가져간 것은 그 앞의 글이다."""
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "첫 글"))
    k2 = put(iid, "둘째 글", scr=P, pn=1)["k"]
    send(iid, by(P, 2, DN2, k2, "둘째 글"))
    assert send(iid, by(P, 3, DN3, "", "셋째 글"))[0] == OK


def edit(iid, **kw):
    """상태를 손으로 고친다."""
    with td._cv:
        td._save(iid, {**td._load(iid), **kw})


@pytest.mark.parametrize("forgot", [False, True])
def test_a_late_press_is_judged_by_the_presses_that_went_before_it(iid, forgot):
    """첫 누름이 나간 뒤에 데스크톱이 그 앞의 글을 가져갔다. 늦게 온 둘째는 그 글이 아니다. 셋째가 먼저 끝났으면 나간 줄로, 줄이 밀려났으면
    화면마다의 마지막 번호로 안다."""
    k = put(iid, "첫 글", scr=P, pn=0)["k"]
    send(iid, by(P, 1, DN1, "", "첫 글이 아닌 것"))
    if forgot:
        edit(iid, spent=[])
    else:
        send(iid, by(P, 3, DN3, "", "셋째"))
    edit(iid, spent=td._spend(td._load(iid), k, "e" * 20, td._ms(), D, [P, 0], (), 1, "첫 글"))
    assert send(iid, by(P, 2, DN2, "", "둘째"))[0] == OK


def test_an_older_refused_press_does_not_lower_the_mark_of_a_newer_one(iid):
    """둘째가 먼저 거절됐고 그 뒤에 첫째가 또 거절됐다. 둘째의 되풀이는 여전히 거절이다."""
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "글"))
    late = by(P, 2, DN2, "", "글 하나")
    assert refused(send(iid, late)[0])
    edit(iid, spent=td._spend(td._load(iid), "e" * 20, "e" * 20, td._ms(), D, [P, 0], (), 2, "글"))
    assert refused(send(iid, by(P, 1, DN3, "", "글"))[0])
    edit(iid, spent=td._load(iid)["spent"][:1])
    assert refused(send(iid, late)[0])


def test_quick_presses_alternation_and_retyping_are_never_refused(iid):
    """흔한 쓰기 — 한 화면이 이어 보내고, 두 화면이 번갈아 보내고, 지우고 다시 친다. 저마다 아는 열쇠로 온다."""
    pn, n, k = {P: 0, D: 0}, 0, ""
    for turn, scr in enumerate([P, P, P, D, P, D, D, P, D, P] * 3):
        k = put(iid, f"글 {turn}", scr=scr, pn=pn[scr])["k"]
        if turn % 3 == 1:
            put(iid, scr=scr, pn=pn[scr])
            put(iid, f"다시 {turn}", scr=scr, pn=pn[scr])        # 그 답을 받기 전에 누른다 — 열쇠는 지우기 전 것이다
        pn[scr], n = pn[scr] + 1, n + 1
        got = send(iid, by(scr, pn[scr], f"{n:020x}", k, f"글 {turn}"), run=lambda: body_fails() if turn % 4 == 3 else OK)[0]  # noqa: B023
        assert not refused(got)
        if turn % 4 == 3:
            pn[scr], n = pn[scr] + 1, n + 1
            assert send(iid, by(scr, pn[scr], f"{n:020x}", td.look(iid)["k"], f"글 {turn}"))[0] == OK


def test_a_large_first_press_outlasts_many_small_ones(iid):
    """큰 첨부를 실은 첫 누름이 오는 동안 한 줄씩 스무 번을 주고받았다. 줄마다 열쇠가 둘 나간다."""
    k0 = put(iid, "큰 것", scr=P, pn=0)["k"]
    for n in range(1, 21):
        put(iid, scr=P, pn=n)
        k = put(iid, f"줄 {n}", scr=P, pn=n)["k"]
        put(iid, scr=P, pn=n + 1)
        assert send(iid, by(P, n + 1, f"{n:020x}", k, f"줄 {n}"))[0] == OK
    assert send(iid, by(P, 1, DN1, k0, "큰 것"))[0] == OK


def test_a_refusal_does_not_say_sent_while_the_text_stands_in_the_draft(iid, waiting):
    r = put(iid, "폰 글", scr=P, pn=0)
    seen = put(iid, "데스크톱이 새로 친 글", scr=D, pn=0)["rev"]
    a = Press(iid, by(P, 1, DN1, r["k"], "폰 글", dv=r["rev"])).inside()
    d = Press(iid, by(D, 1, DN2, r["k"], "데스크톱이 새로 친 글", dv=seen))
    assert waiting() and a.end() == OK
    assert d.end() == (409, {"error": "다른 기기에서 먼저 보냈다. 글 칸을 확인하고 다시 누른다", "spent": True, "same": False})
    assert td.look(iid)["t"] == "데스크톱이 새로 친 글"


def test_a_refused_photo_that_stands_in_the_draft_is_not_said_to_be_sent(iid):
    f = up(iid)
    k = put(iid, "글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "글"))
    put(iid, f=[f], scr=D, pn=1)
    assert "먼저 보냈다" in send(iid, by(P, 1, DN2, k, "", fids=f["id"]))[0][1]["error"]
    put(iid, scr=D, pn=1)
    assert send(iid, by(P, 2, DN3, k, "", fids=f["id"]))[0] == (409, {"error": td.SPENT, "spent": True, "same": True})


def test_a_settled_press_clears_the_old_copy_even_if_a_later_press_carries_it(iid):
    """뒤 누름이 싣고 있는 것은 그 창이 들고 있다. 남겨 두면 나가는 중인 글이 다른 기기의 글 칸에 선다."""
    r = put(iid, "옛 사본", scr=P, pn=0)
    one = Press(iid, by(P, 1, DN1, r["k"], "고쳐 친 글", dv=r["rev"])).inside()
    two = Press(iid, by(P, 2, DN2, r["k"], "옛 사본", dv=r["rev"])).inside()
    one.end()
    assert td.look(iid)["t"] == "" and two.end() == OK


def test_the_same_words_typed_after_the_first_press_are_not_the_first_press(iid):
    """「응」을 보내는 중에 또 「응」을 쳤다가 다른 글로 고쳐 눌렀다. 초안의 「응」은 첫 누름의 것이 아니라 고치기 전 사본이다."""
    r = put(iid, "응", scr=P, pn=0)
    one = Press(iid, by(P, 1, DN1, r["k"], "응", dv=r["rev"])).inside()
    put(iid, "응", scr=P, pn=1)
    assert send(iid, by(P, 2, DN2, r["k"], "아니다", dv=r["rev"]))[0] == OK
    one.end()
    assert td.look(iid)["t"] == ""


def test_a_press_that_held_no_key_does_not_spend_another_screens_new_key(iid):
    """겹친 두 누름 가운데 열쇠를 쥔 것이 먼저 끝나 새 열쇠를 남겼다. 거기 선 데스크톱의 글은 다른 누름과 상관이 없다."""
    one = Press(iid, by(P, 1, DN1, "", "하나", dv=0)).inside()
    r = put(iid, "둘", scr=P, pn=1)
    two = Press(iid, by(P, 2, DN2, r["k"], "둘", dv=r["rev"])).inside()
    put(iid, "데스크톱 글", scr=D, pn=0)
    two.end()
    k = td.look(iid)["k"]
    one.end()
    assert td.look(iid)["k"] == k
    assert send(iid, by(D, 1, DN3, k, "데스크톱 글", dv=td.rev_of(iid)))[0] == OK


def test_an_old_copy_the_first_press_did_not_carry_is_cleared_by_the_press_that_did(iid):
    """옛 사본이 늦게 서서 글 칸에 돌아왔고 그것을 보냈다. 아직 도는 앞 누름은 고쳐 친 글을 싣고 있으니 그것을 남길 까닭이 못 된다."""
    r = put(iid, "옛 사본", scr=P, pn=0)
    one = Press(iid, by(P, 1, DN1, "", "고쳐 친 글")).inside()
    assert send(iid, by(P, 2, DN2, r["k"], "옛 사본", dv=r["rev"]))[0] == OK
    assert td.look(iid)["t"] == "" and one.end() == OK


# ── 나간 첨부는 어디에도 안 남고, 안 나간 첨부는 어디서도 안 없어진다 ───

PNG = {"name": "img", "filename": "c.png", "data": b"x"}


def ids(iid):
    return [x["id"] for x in td.look(iid)["f"]]


def carried(seen):
    """몸통이 받은 파일들의 내용."""
    return [x["data"].decode() for x in seen[0][1]]


def row(conn, iid, mid, state, **kw):
    """누름이 답으로 받은 `mid` 의 행."""
    return tracker.add_session_chat(conn, iid, sd.SID, mid, "socket", "글", "", state=state, **kw)


@pytest.mark.parametrize("text", ["", "글"])
@pytest.mark.parametrize("scr,pn", [(P, 0), (P, 2), (D, 5)])
def test_a_photo_the_press_did_not_carry_stays(iid, text, scr, pn):
    """누를 때 초안에 서 있던 것이라도 안 실었으면 안 나갔다. 누가 언제 붙였는지는 안 본다."""
    f, g = up(iid), up(iid)
    r = put(iid, text, f=[f, g], scr=scr, pn=pn)
    assert send(iid, by(P, 1, DN1, r["k"], text, dv=r["rev"], fids=f["id"]))[0] == OK
    assert ids(iid) == [g["id"]] and td.look(iid)["k"] != r["k"]


@pytest.mark.parametrize("how", ["no key", "old key"])
def test_a_photo_that_left_goes_out_of_a_draft_the_press_did_not_hold(iid, how):
    """글과 열쇠는 다른 화면의 것이라 그대로다. 안 비우면 나간 사진이 다음 글에 또 실린다."""
    k = second(iid)[0] if how == "old key" else ""
    f, g = up(iid), up(iid)
    was = put(iid, "데스크톱 글", f=[f, g], scr=D, pn=0)
    assert send(iid, by(P, 2, DN2, k, "폰 글", dv=0, fids=f["id"]), run=body_fails)[0][0] == 500
    assert ids(iid) == [f["id"], g["id"]]
    assert send(iid, by(P, 3, DN3, k, "폰 글", dv=0, fids=f["id"]))[0] == OK
    assert ids(iid) == [g["id"]] and td.look(iid)["t"] == "데스크톱 글" and td.look(iid)["k"] == was["k"]


@pytest.mark.parametrize("pn,left", [(0, []), (2, [7])])
def test_an_issue_attachment_put_back_after_the_press_stays(iid, pn, left):
    """이슈 첨부는 「다시 쓰기」로 몇 번이고 보낼 수 있다 — 누른 뒤에 다시 붙인 것은 다음 글의 것이다."""
    seven = {"id": 7, "name": "b.png", "size": 1, "img": True, "type": "image/png"}
    r = put(iid, "글", f=[seven], scr=P, pn=0)
    send(iid, by(P, 1, DN1, r["k"], "글", dv=r["rev"], fids="7"), run=lambda: (put(iid, "글", f=[seven], scr=P, pn=pn), OK)[1])
    assert ids(iid) == left


def _photo_left(iid, mid="m1", text="첫 글"):
    """데스크톱이 사진을 보냈고 폰은 그것을 아직 글 칸에 쥐고 있다 → (사진, 지금 열쇠, 지금 판)."""
    f = up(iid, b"photo")
    k = put(iid, text, f=[f], scr=D, pn=0)["k"]
    assert send(iid, by(D, 1, DN1, k, text, fids=f["id"]), run=lambda: (200, {"ok": True, "mid": mid}))[0][0] == 200
    r = put(iid, "폰 글", f=[f], scr=P, pn=0)
    return f, r["k"], r["rev"]


@pytest.mark.parametrize("swept", [False, True])
def test_a_photo_that_already_left_is_taken_out_of_the_next_press(iid, swept):
    """파일이 지워진 뒤라도 「첨부가 없다」고 막지 않는다. 초안에 다시 선 것도 함께 비운다."""
    f, k, rev = _photo_left(iid)
    g = up(iid, b"new")
    if swept:
        edit(iid, files={n: m for n, m in td._load(iid)["files"].items() if n != f["id"]})
    td._mem.clear()
    got, seen = send(iid, by(P, 1, DN2, k, "폰 글", dv=rev, fids=f"{f['id']},7,{g['id']}"), [PNG])
    assert got == OK and carried(seen) == ["new", "x"] and seen[0][0]["fids"] == ["7"]
    assert ids(iid) == [] and td._load(iid)["spent"][-1][5] == ["7", g["id"]]


def test_a_photo_put_back_while_the_press_without_it_was_on_its_way_stays(iid):
    """이 누름에서는 뺐지만 그새 보내기를 취소해 초안에 다시 붙었다. 이 누름이 비우면 사진이 없어진다."""
    f, k, rev = _photo_left(iid)

    def body():
        put(iid, "폰 글", f=[], scr=P, pn=1)
        put(iid, "폰 글", f=[f], scr=D, pn=1)
        return OK
    assert send(iid, by(P, 1, DN2, k, "폰 글", dv=rev, fids=f["id"]), run=body)[0] == OK
    assert ids(iid) == [f["id"]]


@pytest.mark.parametrize("caption", ["", "첫 글"])
def test_a_press_with_nothing_but_photos_that_left_is_spent(iid, caption):
    """실은 것이 모두 나갔다. 화면은 말풍선을 걷어도 잃는 것이 없다. 함께 나간 글이 무엇이었는지는 상관없다."""
    f, k, rev = _photo_left(iid, text=caption)
    got, seen = send(iid, by(P, 1, DN2, k, "", dv=rev, fids=f["id"]))
    assert got == (409, {"error": td.SPENT, "spent": True, "same": True}) and not seen
    assert td._runs == {}
    for kw, files in (({"text": "글"}, []), ({"fids": f"{f['id']},7"}, []), ({}, [PNG])):
        assert send(iid, by(P, 2, DN3, k, **{"text": "", "dv": rev, "fids": f["id"], **kw}), files, run=body_fails)[0][0] == 500


def test_the_same_press_keeps_its_own_photo(iid):
    """답을 잃고 다시 온 누름이다. 제가 보낸 사진을 남이 보낸 것으로 치면 앞 답 대신 거절을 받는다."""
    f = up(iid)
    k = put(iid, f=[f], scr=P, pn=0)["k"]
    press = by(P, 1, DN1, k, "", fids=f["id"])
    assert send(iid, press)[0] == send(iid, press)[0] == OK


def test_a_row_that_stands_wins_over_photos_that_left(iid, monkeypatch):
    f, k, rev = _photo_left(iid)
    state = {"now": "sent"}
    monkeypatch.setattr(td, "_once_state", lambda _iid, once: state["now"] if once else "")
    press = by(P, 1, DN2, k, "", dv=rev, fids=f["id"], once="0" * 32)
    assert send(iid, press)[0] == OK
    state["now"] = "failed"                                   # 못 간 행은 답을 안 준다. 몸통이 새로 보낸다
    edit(iid, spent=[x for x in td._load(iid)["spent"] if x[1] != DN2])
    assert same(send(iid, press)[0]) is True


@pytest.mark.parametrize("state,fate,goes", [("withdrawn", "", True), ("failed", "", True), ("sent", "", False), ("hold", "", False),
                                             ("withdrawn", "move", False)])
def test_a_photo_of_a_message_that_never_went_travels_again(conn, iid, state, fate, goes):
    """보내기를 취소했거나 못 간 글의 사진은 나간 것이 아니다. 다른 대화로 옮긴 글은 거기서 나갔다."""
    f, k, rev = _photo_left(iid)
    cid = row(conn, iid, "m1", state)
    if fate:
        tracker.set_session_chat_fate(conn, cid, fate)
    got, seen = send(iid, by(P, 1, DN2, k, "폰 글", dv=rev, fids=f["id"]))
    assert got == OK and carried(seen) == ["photo"] * goes


def test_a_photo_of_a_failed_message_that_was_resent_has_left(conn, iid):
    f, k, rev = _photo_left(iid)
    row(conn, iid, "m2", "sent", resend_of=row(conn, iid, "m1", "failed"))
    assert carried(send(iid, by(P, 1, DN2, k, "폰 글", dv=rev, fids=f["id"]))[1]) == []


def test_a_cancelled_photo_stays_out_only_while_another_message_holds_it(conn, iid):
    """취소한 뒤 폰이 다시 보냈다. 이제 나간 것이라 데스크톱의 것에서 뺀다. 사진을 뺀 채 나간 글은 그 사진의 줄이 아니다."""
    f, k, rev = _photo_left(iid)
    assert carried(send(iid, by(P, 1, DN2, k, "폰 글", dv=rev, fids=f["id"]))[1]) == []
    row(conn, iid, "m1", "withdrawn")
    for n, goes in ((2, ["photo"]), (3, [])):
        r = put(iid, "또", f=[f], scr=D, pn=n)
        assert carried(send(iid, by(D, n, f"{n:020x}", r["k"], "또", dv=r["rev"], fids=f["id"]))[1]) == goes


def test_the_same_words_with_a_photo_that_left_before_are_the_very_same(iid):
    """두 화면이 이미 나간 사진을 다시 쥔 채 같은 말을 쳤다. 먼저 간 쪽은 사진을 뺀 채 나갔어도 똑같은 글이다."""
    f, k, rev = _photo_left(iid)
    assert send(iid, by(P, 1, DN2, k, "응", dv=rev, fids=f["id"]))[0] == OK
    k = td.look(iid)["k"]
    assert same(send(iid, by("3" * 20, 1, DN3, k, "응", dv=rev - 1, fids=f["id"]))[0]) is True       # 폰의 글이 서기 앞의 판이다


def test_a_cancelled_message_is_not_the_same(conn, iid):
    """폰이 데스크톱의 글을 취소해 돌려받고 옛 열쇠로 다시 눌렀다. 나갔다고 답하면 폰이 글을 버리고 아무 데도 안 남는다."""
    f, _k, _rev = _photo_left(iid)
    k = td._load(iid)["spent"][0][0]
    ask = lambda text: same(send(iid, by(P, 1, DN2, k, text, fids=f["id"]))[0])  # noqa: E731
    assert ask("첫 글") is True and ask("") is True
    row(conn, iid, "m1", "withdrawn")
    assert ask("첫 글") is False and ask("") is False


@pytest.mark.parametrize("scr", [P, D])
@pytest.mark.parametrize("ends", [True, False])
def test_a_press_waits_for_any_press_that_carries_its_photo(iid, waiting, scr, ends):
    """끝나야 나갔는지 안다. 같은 화면이면 그 사진만 빼고 보내고, 열쇠를 모르는 다른 화면이면 막힌다."""
    f = up(iid, b"photo")
    one = Press(iid, by(P, 1, DN1, "", "하나", fids=f["id"]), OK if ends else body_fails()).inside()
    two = Press(iid, by(scr, 2, DN2, "", "둘", fids=f["id"]))
    assert waiting() and not two.entered.is_set()
    one.end()
    if ends and scr == D:
        assert same(two.end()) is False
    else:
        assert two.inside().end() == OK
        assert [x[5] for x in td._load(iid)["spent"]] == ([[f["id"]], []] if ends else [[f["id"]]])


# ── 진 글에서 나간 토막을 던다 ─────────────────────────────────────────

ALT = "앞 토막\n\n나간 글\n\n\n뒤 토막"


@pytest.mark.parametrize("text,left", [
    ("나간 글", "앞 토막\n\n뒤 토막"), ("더 긴 나간 글이다", "앞 토막\n\n뒤 토막"), ("앞 토막\n\n나간 글\n\n뒤 토막", None),
    ("나간", ALT), ("앞 토막이 아닌 앞토막", "나간 글\n\n뒤 토막"), ("상관없는 글", ALT), ("", ALT)])
def test_the_pieces_that_left_go_out_of_the_losing_text(iid, text, left):
    """통째로 품은 토막만 던다. 덜 것이 없으면 글자 하나 안 바꾼다."""
    put(iid, "초안", scr=D, pn=0, alt={"t": ALT, "kind": "desk", "ago": 5000})
    was = td.look(iid)["alt"]
    press = by(P, 1, DN1, "", text.replace("\n", "\r\n"), dv=0, fids=up(iid)["id"])
    assert send(iid, press, run=body_fails)[0][0] == 500 and td.look(iid)["alt"]["t"] == ALT
    assert send(iid, press)[0] == OK
    now = td.look(iid)["alt"]
    assert (now and now["t"]) == left and (now is None or now["kind"] == was["kind"] and now["ago"] >= was["ago"])
    assert td.look(iid)["t"] == "초안"


# ── 거절된 누름의 글이 정말 나갔나(`same`) ─────────────────────────────

def same(got):
    assert refused(got), got
    return got[1]["same"]


@pytest.mark.parametrize("keyed", [False, True])
@pytest.mark.parametrize("text,answer", [("안녕", True), (" 안녕\r\n", True), ("안녕!", False), ("", False)])
def test_a_refusal_says_whether_this_very_text_left(iid, keyed, text, answer):
    """누를 때마다 같은 답이다 — 거절을 적으면서도 지문을 안 잃는다. 다시 켠 뒤에도 같다."""
    r = put(iid, "안녕", scr=P, pn=0)
    send(iid, by(D, 1, DN1, r["k"], "안녕 "))
    press = by(P, 1, DN2, r["k"] if keyed else "", text)
    assert [same(send(iid, press)[0]) for _ in "ab"] == [answer] * 2
    td._mem.clear()
    assert same(send(iid, press)[0]) is answer


def test_a_text_the_other_device_edited_before_sending_is_not_the_same(iid):
    r = put(iid, "안녕", scr=P, pn=0)
    r2 = put(iid, "안녕하세요", scr=D, pn=0)
    send(iid, by(D, 1, DN1, r2["k"], "안녕하세요"))
    assert same(send(iid, by(P, 1, DN2, r["k"], "안녕"))[0]) is False


@pytest.mark.parametrize("text,answer", [("지운 글", True), ("지운 글에 더 친 것", False)])
def test_a_text_deleted_elsewhere_is_the_same(iid, text, answer):
    k = put(iid, "지운 글\n", scr=D, pn=0)["k"]
    put(iid, scr=D, pn=0)
    assert same(send(iid, by(P, 1, DN1, k, text))[0]) is answer


@pytest.mark.parametrize("alt,answer", [({"t": "앞 것\n\n진 글"}, False), ({"t": "다른 글"}, True)])
def test_a_text_set_aside_is_not_deleted(iid, alt, answer):
    """다른 화면이 제 글을 고르며 진 글로 밀어 두었다. 나가지도 지워지지도 않았다."""
    k = put(iid, "진 글", scr=P, pn=0)["k"]
    put(iid, scr=D, pn=1, alt=alt)
    assert same(send(iid, by(P, 1, DN1, k, "진 글"))[0]) is answer


def test_a_text_sent_from_the_screen_that_wrote_it_is_the_same(iid):
    """데스크톱이 폰의 글을 받아 눌렀다. 폰이 열쇠를 모르고 먼저 보내, 데스크톱의 열쇠로 나간 줄은 없다."""
    r = put(iid, "폰 글", scr=P, pn=0)
    put(iid, "그다음 글", scr=P, pn=1)
    send(iid, by(P, 1, DN1, "", "폰 글"))
    k = td.look(iid)["k"]
    assert same(send(iid, by(D, 1, DN2, k, "폰 글", dv=r["rev"]))[0]) is True
    assert same(send(iid, by(D, 2, DN3, k, "폰 글과 더", dv=r["rev"]))[0]) is False


@pytest.mark.parametrize("deleted", [False, True])
def test_photos_count_for_the_same(iid, deleted):
    """번호는 나간 것에 들면 된다. 새로 올린 파일이나 함께 안 나간 이슈 첨부가 하나라도 있으면 아니다."""
    f, g, h = up(iid), up(iid), up(iid)
    seven = {"id": 7, "name": "b.png", "size": 1, "img": True, "type": "image/png"}
    k = put(iid, f=[f, g, seven], scr=P, pn=0)["k"]
    if deleted:
        put(iid, scr=D, pn=0, alt={"t": "상관없는 진 글"})
    else:
        send(iid, by(D, 1, DN1, k, "", fids=f"{f['id']},{g['id']},7"))
    ask = lambda fids, files=(), **kw: same(send(iid, by(P, 1, DN2, k, "", fids=fids, **kw), files)[0])  # noqa: E731
    assert ask(f"{f['id']},{g['id']}") is True and ask(g["id"]) is True and ask(f"{f['id']},7") is True
    assert ask(f"{f['id']},{h['id']}") is False and ask(f"{f['id']},8") is False
    assert ask(f["id"], [{"name": "img", "filename": "c.png", "data": b"x"}]) is False


def test_the_key_that_moved_on_remembers_the_photos_too(iid):
    """폰이 옛 열쇠로 새 초안의 사진을 보냈다. 데스크톱은 새 열쇠로 같은 사진을 누른다."""
    k, _k2 = second(iid)
    f = up(iid)
    k2 = put(iid, "", f=[f], scr=P, pn=1)["k"]
    assert k2 != k
    assert send(iid, by(P, 2, DN2, k, "", fids=f["id"]))[0] == OK
    assert same(send(iid, by(D, 1, DN3, k2, "", fids=f["id"]))[0]) is True


def test_a_refusal_without_a_trace_is_not_the_same(iid, monkeypatch):
    """밀려난 열쇠, 모르는 열쇠, 지문이 없는 줄, 지금 못 읽는 상태 — 모르면 아니다."""
    k = put(iid, "안녕", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "안녕"))
    put(iid, "그다음", scr=D, pn=1)
    press = by(P, 1, DN2, k, "안녕")
    st = td._load(iid)

    def left(rows):
        edit(iid, **{**st, "spent": rows})
    assert same(send(iid, press)[0]) is True
    left([[*x[:8], "", x[9]] for x in st["spent"]])
    assert same(send(iid, press)[0]) is False
    left([])
    assert same(send(iid, press)[0]) is False
    assert same(send(iid, by(P, 1, DN2, "f" * 20, "그다음"))[0]) is False
    left(st["spent"])
    how = td._claim(iid, td._Run(k, DN2, P, 1))
    assert how == "spent"
    monkeypatch.setattr(td, "_claim", lambda *_a: how)

    def no(_iid):
        raise OSError(errno.EIO, "x")
    monkeypatch.setattr(td, "_load", no)
    assert same(send(iid, press)[0]) is False


def test_a_text_with_half_a_letter_is_compared_too(iid):
    k = put(iid, "반쪽 \ud800", scr=P, pn=0)["k"]
    put(iid, scr=D, pn=0)
    assert same(send(iid, by(P, 1, DN1, k, "반쪽 \ud800"))[0]) is True


def test_a_text_typed_after_the_press_and_taken_does_not_stop_that_press(iid):
    """누른 뒤에 친 글을 데스크톱이 가져갔다. 늦게 닿은 그 누름은 앞의 글을 싣고 있다."""
    k = put(iid, "누른 뒤에 친 글", scr=P, pn=1)["k"]
    assert send(iid, by(D, 1, DN1, k, "누른 뒤에 친 글"))[0] == OK
    assert send(iid, by(P, 1, DN2, "", "앞 글"))[0] == OK


def test_a_refused_edit_of_a_text_that_still_stands_is_not_said_to_be_sent(iid):
    """폰의 앞 글은 나갔고 다음 글이 초안에 서 있다. 그것을 고쳐 옛 열쇠 없이 눌러 앞 글 탓에 거절됐다."""
    k = put(iid, "앞 글", scr=P, pn=0)["k"]
    send(iid, by(D, 1, DN1, k, "앞 글"))
    put(iid, "다음 글", scr=P, pn=0)
    got = send(iid, by(P, 1, DN2, "", "다음 글과 더"))[0]
    assert refused(got) and got[1]["error"] == td.FIRST and got[1]["same"] is False


@pytest.mark.parametrize("own", [True, False])
def test_a_row_that_is_not_why_it_was_refused_does_not_count(iid, own):
    """같은 말이 나간 적이 있어도 이 누름의 것이 아니면 아니다 — 제 앞 누름이나, 상관없이 열쇠 없이 나간 다른 화면의 말이다."""
    k = put(iid, "응 그래", scr=P, pn=0)["k"]
    st = td._load(iid)
    rows = td._spend(st, k if own else "", "e" * 20, 1, P if own else D, None, (), 1, "응")
    edit(iid, spent=td._spend({"spent": rows}, k, "f" * 20, 1, D, [P, 0], (), 2, "응 그래"))
    assert same(send(iid, by(P, 2, DN2, k if own else "", "응", dv=st["rev"]))[0]) is False


def test_one_matching_row_among_several_is_enough(iid):
    """한 열쇠로 데스크톱이 겹쳐 눌렀다. 글이 맞는 줄이 있고 첨부가 어느 줄로든 나갔으면 같다."""
    f = up(iid)
    k = put(iid, "하나", f=[f], scr=P, pn=0)["k"]
    one = Press(iid, by(D, 1, DN1, k, "하나")).inside()
    send(iid, by(D, 2, DN2, k, "둘", fids=f["id"]))
    one.end()
    ask = lambda text, **kw: same(send(iid, by(P, 1, DN3, k, text, **kw))[0])  # noqa: E731
    assert ask("하나") is True and ask("둘", fids=f["id"]) is True and ask("하나", fids=f["id"]) is True
    assert ask("하나", fids=up(iid)["id"]) is False and ask("셋", fids=f["id"]) is False


@pytest.mark.parametrize("keyed", [False, True])
def test_the_same_press_after_a_restart_is_the_same(iid, keyed):
    """답을 잊은 되풀이도 `spent` 로 답한다."""
    k = put(iid, "안녕", scr=P, pn=0)["k"]
    press = by(P, 1, DN1, k if keyed else "", "안녕")
    send(iid, press)
    td._answers.clear()
    assert send(iid, press)[0] == (409, {"error": td.SENT_ONCE, "spent": True, "same": True})


def test_the_text_that_left_is_not_written_down(iid):
    """열쇠마다 지문이 다르다 — 같은 글을 또 보냈는지도 파일만 보아서는 모른다."""
    for n, dn in enumerate([DN1, DN2, DN3]):
        k = put(iid, "나간 글이다", scr=P, pn=n)["k"]
        if n == 2:
            put(iid, scr=P, pn=n)
        else:
            send(iid, by(P, n + 1, dn, k, "나간 글이다"))
    raw = open(os.path.join(td._dir(iid), "state.json"), "rb").read()
    assert b"spent" in raw and "나간 글".encode() not in raw and json.dumps("나간 글")[1:-1].encode() not in raw
    marks = [x[8] for x in td._load(iid)["spent"]]
    assert len(marks) == len(set(marks)) == 3 and all(marks)


@pytest.mark.parametrize("ends", ["before", "after", "fails"])
@pytest.mark.parametrize("cover", ["", "그다음 글"])
@pytest.mark.parametrize("more", ["", " 더 친 것"])
def test_another_screens_text_is_not_sent_again_after_its_own_press(iid, waiting, cover, ends, more):
    """받아서 조금 고친 것도 같다. 폰이 누른 글의 사본이 늦게 서서 데스크톱도 그것을 눌렀다. 데스크톱의 다음 쓰기가 그 누름보다 먼저 닿아 초안에는 그 글이 없다."""
    a = Press(iid, by(P, 1, DN1, "", "안녕", dv=0), body_fails() if ends == "fails" else OK).inside()
    r = put(iid, "안녕", scr=P, pn=0)
    put(iid, cover, scr=D, pn=1)
    if ends == "before":
        a.end()
    d = Press(iid, by(D, 1, DN2, r["k"], "안녕" + more, dv=r["rev"]))
    if ends != "before":
        assert waiting() and not d.entered.is_set()
        a.end()
    if ends == "fails":
        assert d.inside().end() == OK
        assert refused(send(iid, by(P, 2, DN3, "", "안녕", dv=0))[0])      # 이제는 폰이 둘째다
    else:
        assert refused(d.end()) and not d.entered.is_set()
    assert td.look(iid)["t"] == cover


def test_a_press_that_saw_more_than_one_writer_knows_whose_text_it_carries(iid):
    """데스크톱이 본 것은 폰의 앞 판이다. 폰이 그 뒤에 더 친 글은 다른 글이라 폰의 누름이 나간다."""
    r = put(iid, "안", scr=P, pn=0)
    put(iid, "안녕", scr=P, pn=0)
    put(iid, "데스크톱 글", scr=D, pn=1)
    assert send(iid, by(D, 1, DN2, r["k"], "안", dv=r["rev"]))[0] == OK
    assert send(iid, by(P, 1, DN1, "", "안녕", dv=0))[0] == OK


@pytest.mark.parametrize("more", ["", " 더 친 것"])
def test_a_text_seen_under_the_key_before_goes_with_the_press(iid, more):
    """데스크톱이 제 글을 보내 열쇠가 바뀌었는데, 그 답보다 먼저 본 폰의 글을 옛 열쇠로 눌렀다. 폰은 새 열쇠로 같은 글을 누른다."""
    r = put(iid, "폰 글", scr=P, pn=0)
    send(iid, by(D, 1, DN1, r["k"], "데스크톱 글", dv=0))
    now = td.look(iid)
    assert now["t"] == "폰 글" and now["k"] != r["k"]
    assert send(iid, by(D, 2, DN2, r["k"], "폰 글" + more, dv=r["rev"]))[0] == OK and td.look(iid)["t"] == ""
    assert refused(send(iid, by(P, 1, DN3, now["k"], "폰 글", dv=now["rev"]))[0])


@pytest.mark.parametrize("alt", [{"t": "폰의 진 글"}, None])
def test_a_stale_write_does_not_cover_a_losing_text_it_has_not_seen(iid, alt):
    r = put(iid, "첫째", scr=P, pn=0)
    send(iid, by(P, 1, DN1, r["k"], "첫째", dv=r["rev"]))
    put(iid, alt={"t": "데스크톱의 진 글"}, scr=D, pn=0)
    code, obj = td.write(iid, {"rev": r["rev"], "t": "첫째", "scr": P, "pn": 0, "alt": alt})
    assert code == 409 and obj["now"]["alt"]["t"] == td.look(iid)["alt"]["t"] == "데스크톱의 진 글"


def test_a_stale_write_that_has_seen_the_losing_text_replaces_it(iid):
    """글과 첨부만 늦은 것이다. 진 글은 지금 판을 보고 고친 것이라 받는다."""
    k = put(iid, "글", scr=P, pn=0, alt={"t": "진 글"})["k"]
    send(iid, by(P, 1, DN1, k, "글"))
    put(iid, "글", scr=P, pn=0, alt={"t": "진 글\n\n또 진 글"})
    now = td.look(iid)
    assert (now["t"], now["alt"]["t"]) == ("", "진 글\n\n또 진 글")


@pytest.mark.parametrize("first", ["fails", "outlasts"])
@pytest.mark.parametrize("writer", [P, D])
def test_a_later_press_does_not_clear_what_an_earlier_one_failed_to_send(iid, writer, first):
    """첫 누름이 못 간 글과 사진은 글 칸에 돌아와 있다. 겹쳐 누른 둘째가 됐다고 비우면 화면이 그것을 따라 비워 글이 없어진다."""
    f = up(iid)
    r = put(iid, "첫째", f=[f], scr=writer, pn=0)
    a = Press(iid, by(P, 1, DN1, r["k"], "첫째", dv=r["rev"], fids=f["id"]), body_fails()).inside()
    b = Press(iid, by(P, 2, DN2, r["k"], "둘째", dv=r["rev"])).inside()
    for x in (a, b) if first == "fails" else (b, a):
        x.end()
    now = td.look(iid)
    assert now["t"] == "첫째" and [x["id"] for x in now["f"]] == [f["id"]]
    assert send(iid, by(P, 3, DN3, now["k"], "첫째", dv=now["rev"], fids=f["id"]))[0] == OK
    assert td.look(iid)["t"] == "" and td.look(iid)["f"] == []


@pytest.mark.parametrize("more", ["", " 고침"])
@pytest.mark.parametrize("fails", [True, False])
def test_a_failed_press_does_not_spare_a_text_it_never_carried(iid, fails, more):
    """앞 누름이 져서 돌아온 글을 다시 보내는 사이 다른 누름이 진다 — 그 글은 진 누름의 것이 아니다. 남기면 나간 글이 초안에 다시 선다."""
    r = put(iid, "첫째", scr=P, pn=0)
    one = Press(iid, by(P, 1, DN1, r["k"], "첫째", dv=r["rev"]), body_fails()).inside()
    two = Press(iid, by(P, 2, DN2, r["k"], "둘째", dv=r["rev"]), body_fails() if fails else OK).inside()
    one.end()
    three = Press(iid, by(P, 3, DN3, r["k"], "첫째" + more, dv=r["rev"])).inside()
    two.end()
    assert td.look(iid)["t"] == "첫째"                   # 셋째도 질 수 있다
    assert three.end() == OK
    assert td.look(iid)["t"] == ""


# ── 두 화면에 똑같은 글이 있다 ────────────────────────────────────────

@pytest.mark.parametrize("scr,pn,left", [(D, 0, ""), (D, 9, ""), (P, 0, ""), (P, 1, "응"), (P, 2, "응")])
def test_a_draft_identical_to_what_left_goes_unless_typed_again_here(iid, scr, pn, left):
    """새로 연 창이 저장소에서 같은 글을 되살려 올렸고, 누름은 그것을 못 본 판으로 닿는다. 첨부는 보낸 것만 비운다."""
    r = put(iid, "앞 것", scr=P, pn=0)
    f = up(iid)
    put(iid, " 응\n", f=[f], scr=scr, pn=pn)
    assert send(iid, by(P, 1, DN1, r["k"], "응", dv=r["rev"]))[0] == OK
    now = td.look(iid)
    assert now["t"].strip() == left and len(now["f"]) == 1


@pytest.mark.parametrize("scr,left", [(D, ""), (P, "응")])
def test_an_identical_draft_goes_even_when_the_press_knew_no_key(iid, scr, left):
    p = Press(iid, by(P, 1, DN1, "", "응", dv=0)).inside()
    f = up(iid)
    put(iid, "응", f=[f], scr=scr, pn=1)
    assert p.end() == OK
    assert td.look(iid)["t"] == left and len(td.look(iid)["f"]) == 1


def test_a_draft_that_only_starts_like_what_left_stays(iid):
    r = put(iid, "앞 것", scr=P, pn=0)
    put(iid, "응 그래", scr=D, pn=0)
    send(iid, by(P, 1, DN1, r["k"], "응", dv=r["rev"]))
    assert td.look(iid)["t"] == "응 그래"


def _next_text_sent_elsewhere(iid):
    """데스크톱의 앞 누름이 열쇠 `k` 를 썼다. 다음 글은 폰이 새 열쇠로 이미 보냈다 → 데스크톱이 아는 (열쇠, 판)."""
    f = up(iid)
    r = put(iid, "첫 글", scr=D, pn=0)
    send(iid, by(D, 1, DN1, r["k"], "첫 글", dv=r["rev"]))
    put(iid, "응", f=[f], scr=P, pn=0)
    send(iid, by(P, 1, DN2, td.look(iid)["k"], "응", dv=td.rev_of(iid), fids=f["id"]))
    return r, f


@pytest.mark.parametrize("keyed", [True, False])
def test_the_very_same_text_that_left_unseen_is_not_sent_again(iid, keyed):
    r, f = _next_text_sent_elsewhere(iid)
    k = r["k"] if keyed else ""
    td._mem.clear()
    for fids in ("", f["id"]):
        press = by(D, 2, DN3, k, "응 ", dv=r["rev"], fids=fids)
        assert [same(send(iid, press)[0]) for _ in "ab"] == [True, True]        # 같은 누름이 다시 와도 같다


@pytest.mark.parametrize("change", ["seen", "other text", "other photo", "new file", "no dv"])
def test_what_is_not_the_very_same_unseen_text_goes(iid, change):
    r, _f = _next_text_sent_elsewhere(iid)
    press = by(D, 2, DN3, r["k"], "응", dv=r["rev"])
    files = [{"name": "img", "filename": "c.png", "data": b"x"}] if change == "new file" else []
    press |= {"seen": {"dv": [str(td.rev_of(iid))]}, "other text": {"text": ["응!"]}, "other photo": {"fids": [up(iid)["id"]]}}.get(change, {})
    if change == "no dv":
        del press["dv"]
    assert send(iid, press, files)[0] == OK


def test_the_same_screen_repeats_a_word_quickly(iid):
    """답을 기다리지 않고 「응」을 거푸 보낸다. 모두 같은 판을 보고 눌렀다."""
    r = put(iid, "응", scr=P, pn=0)
    for n, dn in enumerate([DN1, DN2, DN3], 1):
        assert send(iid, by(P, n, dn, r["k"], "응", dv=r["rev"]))[0] == OK


def test_a_text_deleted_elsewhere_does_not_stop_the_same_words_typed_here(iid):
    """보내기만 두 번을 막는다. 지운 글과 같은 말을 새로 친 것은 나간 적이 없다."""
    put(iid, "응", scr=P, pn=0)
    put(iid, scr=P, pn=0)
    assert send(iid, by(D, 1, DN1, "", "응", dv=0))[0] == OK


def test_a_send_that_left_the_draft_alone_still_moves_the_revision(iid):
    """초안에 올리기 전에 눌러 비울 것이 없었다. 판이 그대로면 다른 기기는 나간 것을 본 뒤에도 못 본 판으로 눌러, 새로 친 같은 말이 막힌다."""
    assert send(iid, by(P, 1, DN1, "", "응", dv=0))[0] == OK
    rev = td.rev_of(iid)
    assert rev > 0 and same(send(iid, by(D, 1, DN2, "", "응", dv=0))[0]) is True
    assert send(iid, by(D, 2, DN3, "", "응", dv=rev))[0] == OK
    seen = td.rev_of(iid)
    rev = put(iid, "남의 글", scr=P, pn=1)["rev"]
    assert send(iid, by(D, 3, "d" * 20, "", "또", dv=seen))[0] == OK
    assert td.look(iid)["t"] == "남의 글" and td.rev_of(iid) > rev


@pytest.mark.parametrize("ends", [True, False])
def test_the_very_same_text_waits_while_another_screen_is_sending_it(iid, waiting, ends):
    p = Press(iid, by(P, 1, DN1, "", "응", dv=0), OK if ends else body_fails()).inside()
    d = Press(iid, by(D, 1, DN2, "", "응", dv=0))
    assert waiting() and not d.entered.is_set()
    p.end()
    if ends:
        assert same(d.end()) is True
    else:
        assert d.end() == OK


def test_different_texts_of_two_screens_do_not_wait(iid):
    p = Press(iid, by(P, 1, DN1, "", "응", dv=0)).inside()
    assert send(iid, by(D, 1, DN2, "", "아니", dv=0))[0] == OK
    assert send(iid, by(D, 2, DN3, "", "응", dv=0, fids=up(iid)["id"]))[0] == OK
    assert send(iid, by(D, 3, "d" * 20, "", "응", dv=0), [{"name": "img", "filename": "c.png", "data": b"x"}])[0] == OK
    assert p.end() == OK


def test_a_row_that_stands_wins_over_the_same_text_from_another_screen(iid, monkeypatch):
    monkeypatch.setattr(td, "_once_state", lambda _iid, once: "sent" if once else "")
    r, _f = _next_text_sent_elsewhere(iid)
    assert send(iid, by(D, 2, DN3, r["k"], "응", dv=r["rev"], once="0" * 32))[0] == OK


# ── 두 화면을 아무렇게나 섞는다 ───────────────────────────────────────

class Screen:
    """글 칸 하나와 그것을 맞추는 손(`draftsync.js` 의 규칙). 요청은 `sim.net` 에 쌓여 아무 차례로나 닿는다."""

    def __init__(self, sim, scr, kind):
        self.sim, self.scr, self.kind, self.pn = sim, scr, kind, 0
        self.t, self.f, self.owe, self.last = "", [], "", ""
        self.must, self.held = 0, []                          # 못 간 글이 돌아온 때와 그 첨부 — 한 번 올릴 때까지 이 화면이 고친 것이다
        self.base, self.wr, self.sends = {"rev": 0, "k": "", "t": "", "f": []}, None, []

    def dirty(self):
        return bool(self.owe or self.must) or (self.t, self.f) != (self.base["t"], self.base["f"])

    def type(self, t):
        self.t = t
        self.sim.typed[t] += 1

    def press(self):
        self.pn += 1
        r = types.SimpleNamespace(who=self, t=self.t, f=self.f, pn=self.pn, dv=self.base["rev"], over=False, turn=self.sim.tick())
        r.mid = f"m{r.turn}"
        extra = {"dv": self.base["rev"], "fids": ",".join(self.f)}
        r.form = by(self.scr, self.pn, f"{r.turn:020x}", self.base["k"], self.t, **extra)
        self.last, self.t, self.f, self.must, self.base = self.t, "", [], 0, {**self.base, "t": "", "f": []}
        self.sends.append(r)
        self.sim.net.append(r)

    def write(self):
        d = {"rev": self.base["rev"], "t": self.t, "f": [{"id": x} for x in self.f], "kind": self.kind, "scr": self.scr, "pn": self.pn}
        if self.owe:
            alt = td.look(self.sim.iid)["alt"]
            d["alt"] = {"t": (alt["t"] + "\n\n" if alt else "") + self.owe}
        self.wr = types.SimpleNamespace(d=d, owe=self.owe, turn=self.sim.tick(), got=None, w=None)

    def deliver(self):
        self.wr.got = td.write(self.sim.iid, self.wr.d)
        self.wr.w = td._load(self.sim.iid)["w"]

    def answered(self):
        wr, self.wr = self.wr, None
        code, obj = wr.got
        if code == 409:
            return self.receive(obj["now"], wr.w)
        assert code == 200 and obj.get("ok") and "gone" not in obj, obj
        if self.owe == wr.owe:
            self.owe = ""
        if self.must < wr.turn:
            self.must = 0
        st = {"rev": obj["rev"], "k": obj["k"], "t": wr.d["t"], "f": [x["id"] for x in wr.d["f"]]}
        if any(r.turn > wr.turn for r in self.sends):         # 떠난 뒤에 눌렀다 — 그 글은 말풍선에 있다
            st.update(t="", f=[])
        self.base = st

    def pull(self):
        over = [r for r in self.sends if r.over]
        self.receive(td.look(self.sim.iid), td._load(self.sim.iid)["w"])
        self.sends = [r for r in self.sends if r not in over]

    def receive(self, st, w):
        if st["rev"] < self.base["rev"]:
            return
        t, f = st["t"], [x["id"] for x in st["f"]]
        for r in self.sends:                                  # 말풍선에 있는 글은 글 칸에 다시 안 세운다
            t = "" if t == r.t and not (w.get("scr") == self.scr and w["pn"] >= r.pn) else t
            f = [x for x in f if x not in r.f]
        b, mine, lose = self.base, self.t, ""
        if self.must:                                         # 남에게서 받아 둔 첨부까지 제 것으로 쥐면 이미 나간 것을 또 보낸다
            b = {**b, "t": "", "f": [x for x in b["f"] if x not in self.held]}
        self.f = [x for x in f if x in self.f or x not in b["f"]] + [x for x in self.f if x not in b["f"] and x not in f]
        if mine == b["t"]:
            self.t = t
        elif t not in (b["t"], mine):
            self.t, lose = (mine, t) if self.sim.rnd.random() < .5 else (t, mine)
        if lose and lose not in self.t:
            self.owe += "\n\n" * bool(self.owe) + lose
        self.base = {"rev": st["rev"], "k": st["k"], "t": t, "f": f}

    def back(self, r):
        """못 보낸 글이 글 칸에 돌아온다. 관제소의 초안에 아직 서 있어도 뒤 누름이 비울 수 있어, 제 것으로 쥐고 한 번 올린다."""
        self.sends = [q for q in self.sends if q is not r]
        self.must, self.held = self.sim.tick(), r.f + self.held * bool(self.must)
        self.f = r.f + [x for x in self.f if x not in r.f]
        if r.t and self.t:
            self.type(r.t + "\n\n" + self.t)
        else:
            self.t = r.t or self.t


class Sim:
    """씨앗 하나의 이야기. 몸통에 든 보내기는 `fly` 에 있고, 기다려야 하는 것은 `net` 에 남아 나중에 다시 닿는다."""

    def __init__(self, iid, seed, alone=False):
        self.alone, self.iid, self.rnd, self.n = alone, iid, random.Random(seed), 0
        self.typed, self.sent, self.files, self.wiped = collections.Counter(), collections.Counter(), collections.Counter(), ""
        self.net, self.fly, self.ended, self.name, self.undone = [], [], [], {}, set()
        self.screens = [Screen(self, P, "phone"), Screen(self, D, "desk")][:1 if alone else 2]

    def tick(self):
        self.n += 1
        return self.n

    def arrive(self, r):
        cm = td.sending(self.iid, r.form, [])
        s = cm.__enter__()
        if s.refused is None:
            rows = [*((q, q.rev) for q in self.ended if q.mid not in self.undone), *((q, r.dv + 1) for q, _cm, _s in self.fly)]
            assert not any(q.who is not r.who and q.t == r.t and set(r.f) <= set(q.f) and rev > r.dv for q, rev in rows), (
                f"다른 화면이 보냈거나 보내는 똑같은 글이 못 본 채 또 나간다: {r.t!r}")
            texts = [x["data"].decode() for x in s.files]
            r.out = [x for x in r.f if self.name[x] in texts]
            assert len(r.out) == len(texts) and all(self.files[x] for x in r.f if x not in r.out), "안 나간 첨부를 말없이 뺐다"
            self.net.remove(r)
            self.fly.append((r, cm, s))
            return
        cm.__exit__(None, None, None)
        assert not self.alone, f"화면이 하나인데 막혔다: {s.refused}"
        if s.refused[1].get("busy"):
            return                                            # 앞 요청을 기다린다
        assert refused(s.refused), s.refused
        self.net.remove(r)
        if s.refused[1]["same"]:                              # 화면이 저절로 버린다 — 나갔거나, 사람이 지웠거나, 비운 화면이 들고 있어야 한다
            held = [q for a in self.screens if a is not r.who for q in (a, *a.sends)]
            assert not r.t or self.sent[r.t] or r.t in self.wiped or any(r.t in q.t for q in held), f"안 나간 글을 나갔다고 했다: {r.t!r}"
            assert all(self.files[x] or x in self.wiped or any(x in q.f for q in held) for x in r.f), "안 나간 첨부를 나갔다고 했다"
            r.t, r.f = "", []
        # 아니면 글 칸에 도로 둔다. 사람은 대화를 보고 벌써 나간 것을 지운다
        r.t, r.f = "" if self.sent[r.t] >= self.typed[r.t] else r.t, [x for x in r.f if not self.files[x]]
        r.who.back(r)

    def end(self, i, ok):
        r, cm, s = self.fly.pop(i)
        if ok:
            self.sent[r.t] += bool(r.t)
            self.files.update(r.out)
            assert self.sent[r.t] <= self.typed[r.t], f"같은 글이 두 번 나갔다: {r.t!r}"
            assert all(self.files[x] == 1 for x in r.f), "같은 첨부가 두 번 나갔다"
        s.done(*((200, {"ok": True, "mid": r.mid}) if ok else body_fails()))
        cm.__exit__(None, None, None)
        r.over, r.rev = ok, td.rev_of(self.iid)
        if ok:
            self.ended.append(r)
        else:
            r.who.back(r)

    def again(self, r):
        """답을 잃은 같은 누름이 다시 왔다 — 몸통에 안 든다."""
        with td.sending(self.iid, r.form, []) as s:
            assert s.refused, "끝난 누름의 되풀이가 다시 나갔다"

    def undo(self, r, a):
        """세션이 읽기 전에 취소했다. 어느 화면에서든 누를 수 있고, 글과 나간 첨부가 그 화면의 글 칸에 돌아온다."""
        if r.mid not in self.undone:
            self.undone.add(r.mid)
            self.sent[r.t] -= bool(r.t)
            self.files.subtract(r.out)
            r.who.sends = [q for q in r.who.sends if q is not r]          # 행이 섰으니 그 화면의 말풍선은 걷혔다
            a.back(types.SimpleNamespace(t=r.t, f=r.out))

    def step(self):
        rnd, a = self.rnd, self.rnd.choice(self.screens)
        op = rnd.choice("type type type attach attach remove retype echo wipe press press press write write write answer answer pull arrive arrive "
                        "arrive end end again undo".split())
        if op == "type":
            if rnd.random() < .5:                             # 지우고 다시 친다
                self.wiped, a.t = self.wiped + a.t, ""
            a.type(a.t + f"<{self.tick()}>")
        elif op == "attach":
            text = f"사진 {self.tick()}"
            fid = up(self.iid, text.encode())["id"]
            self.name[fid] = text
            a.f = [*a.f, fid]
        elif op == "remove" and a.f:
            x = rnd.choice(a.f)
            self.wiped, a.f = self.wiped + x, [y for y in a.f if y != x]
        elif op == "retype" and a.last and not a.t:
            a.type(a.last)
        elif op == "echo" and not a.t:                        # 다른 화면과 똑같은 말을 친다
            t = next((x for q in self.screens if q is not a for x in (q.t, q.last) if x), "")
            if t:
                a.type(t)
        elif op == "wipe":
            self.wiped += a.t + "".join(a.f)
            a.t, a.f = "", []
        elif op == "press" and (a.t or a.f):
            a.press()
        elif op == "write" and not a.wr and a.dirty():
            a.write()
        elif op == "answer" and a.wr:
            a.answered() if a.wr.got else a.deliver()
        elif op == "pull" and not a.wr:
            a.pull()
        elif op == "arrive" and self.net:
            self.arrive(rnd.choice(self.net))
        elif op == "end" and self.fly:
            i = rnd.randrange(len(self.fly))
            self.end(i, rnd.random() < .7)
        elif op == "again" and self.ended:
            self.again(rnd.choice(self.ended))
        elif op == "undo" and self.ended:
            self.undo(rnd.choice(self.ended[-3:]), a)

    def finish(self):
        while self.net or self.fly:
            for r in self.rnd.sample(self.net, len(self.net)):
                self.arrive(r)
            if self.fly:
                self.end(self.rnd.randrange(len(self.fly)), True)
        for a in self.screens * 6:
            if a.wr and not a.wr.got:
                a.deliver()
            if a.wr:
                a.answered()
            a.pull()
            if a.dirty():
                a.write()
        assert td._runs == {}
        now = td.look(self.iid)
        kept = "".join([now["t"], (now["alt"] or {"t": ""})["t"], *self.sent.elements(), *(a.t + a.owe for a in self.screens)])
        for t in self.typed:
            for x in t.replace("\n", "").split("<"):
                assert not x or "<" + x in kept or "<" + x in self.wiped, f"글이 사라졌다: {x}"
        files = {*(x["id"] for x in now["f"]), *self.files.elements(), *(x for a in self.screens for x in a.f)}
        assert all(x in files or x in self.wiped for x in self.name), f"첨부가 사라졌다: {[self.name[x] for x in self.name if x not in files and x not in self.wiped]} {self.name}"


@pytest.mark.parametrize("alone", [False, True])
def test_screens_in_any_order(monkeypatch, alone):
    """씨앗을 박아 늘 같은 이야기다. 나간 글은 친 수만큼만 나가고, 친 글은 나갔거나 초안, 진 글, 글 칸 가운데 어디엔가 있다. 화면이 하나면
    기다리지도 거절되지도 않는다. 고칠 때는 `DRAFT_FUZZ=3000` 으로 더 돌린다."""
    monkeypatch.setattr(td, "HOLD_WAIT_S", 0)
    monkeypatch.setattr(td, "on", lambda conn=None: True)
    monkeypatch.setattr(td, "_verdict", lambda *_a, **_kw: "")
    monkeypatch.setattr(td, "_total", lambda: 0)
    monkeypatch.setattr(td.tracker, "connect", lambda: types.SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(td.tracker, "get", lambda _conn, _iid: {})
    monkeypatch.setattr(td.defaults, "get", lambda *_a: "20")
    for seed in range(int(os.environ.get("DRAFT_FUZZ") or (50 if alone else 150))):
        sim = Sim(1000 + seed, seed, alone)
        monkeypatch.setattr(td, "_unsent", lambda _iid, _st, sim=sim: sim.undone)
        try:
            for _ in range(80):
                sim.step()
            sim.finish()
        except AssertionError as e:
            raise AssertionError(f"씨앗 {seed}: {e}") from e


# ── 상태 파일을 잠깐 못 읽는다 ────────────────────────────────────────

@pytest.fixture
def unreadable(monkeypatch):
    """`with unreadable(이름의 끝):` 동안 그 파일을 못 연다."""
    @contextlib.contextmanager
    def cut(tail="state.json", err=errno.EMFILE):
        def no(path, *a, **kw):
            if str(path).endswith(tail):
                raise OSError(err, os.strerror(err))
            return open(path, *a, **kw)
        with monkeypatch.context() as m:
            m.setattr(td, "open", no, raising=False)
            yield
    return cut


@pytest.mark.parametrize("err", [errno.EMFILE, errno.EIO, errno.EACCES])
def test_a_state_that_cannot_be_read_now_is_neither_empty_nor_overwritten(iid, unreadable, err):
    f = up(iid)
    r = put(iid, "글", f=[f], scr=P, pn=0)
    before = disk(iid)
    td._mem.clear()
    with unreadable(err=err):
        for do in (lambda: put(iid, "덮는 글"), lambda: up(iid), lambda: td.look(iid), lambda: td.file(iid, f["id"])):
            with pytest.raises(OSError):
                do()
        td.sweep(td._ms() + 400 * DAY)
        assert (td.rev_of(iid) != r["rev"]) is False and not str(td.rev_of(iid)).isdigit()      # 흐름이 견주는 꼴과 머리에 싣는 꼴
        assert td.wait(iid, r["rev"], 0) is None
    assert disk(iid) == before
    assert td.look(iid)["t"] == "글" and td.rev_of(iid) == r["rev"]


def test_a_press_that_could_not_read_the_revision_clears_what_stood_then(iid, unreadable):
    """`dv` 를 안 실은 누름은 누른 때의 판을 서버가 잰다. 그것을 못 읽었으면 누른 시각이 판을 대신한다."""
    k = put(iid, "남이 쓴 글", scr=D, pn=0)["k"]
    td._mem.clear()
    with contextlib.ExitStack() as s:
        s.enter_context(unreadable())
        assert send(iid, by(P, 1, DN1, k, "고쳐 보낸 글"), run=lambda: (s.close(), OK)[1])[0] == OK
    assert td.look(iid)["t"] == ""


def test_an_unreadable_state_is_told_once_each_time_it_happens(iid, unreadable, capsys):
    """0.2초마다 묻는 자리가 있다. 다시 읽힌 뒤에 또 못 읽으면 새 일이다."""
    put(iid, "글")
    for _ in "ab":
        td._mem.clear()
        with unreadable():
            for _again in "abc":
                td.rev_of(iid)
        assert capsys.readouterr().err.count("지금 못 읽는다") == 1
        td.rev_of(iid)


@pytest.mark.parametrize("back", [False, True])
def test_a_send_goes_through_while_the_state_cannot_be_read(iid, unreadable, back):
    """열쇠는 못 가린다. 끝날 때 읽히면 비우고, 아니면 초안을 그대로 둔다."""
    f = up(iid)
    r = put(iid, "글", f=[f], scr=P, pn=0)
    td._mem.clear()
    with contextlib.ExitStack() as s:
        s.enter_context(unreadable())
        got, seen = send(iid, by(P, 1, DN1, r["k"], "글", fids=f["id"]), run=lambda: (back and s.close(), OK)[1])
        assert got == OK and [x["data"] for x in seen[0][1]] == [b"hello"]
    now = td.look(iid)
    assert (now["t"], len(now["f"])) == (("", 0) if back else ("글", 1)) and td._runs == {}


# ── 보내기의 상한 ─────────────────────────────────────────────────────

def test_limits_are_measured_before_reading(iid, monkeypatch):
    fs = [up(iid, b"xx", f"{n}.txt") for n in range(issue_file.MAX_UPLOAD_FILES + 1)]
    put(iid, "글", f=fs[:-1])
    assert td.write(iid, {"rev": td.rev_of(iid), "t": "글", "f": fs})[0] == 400
    read = []
    monkeypatch.setattr(td, "file", lambda *a, **k: read.append(a))
    got, seen = send(iid, form(iid, fids=",".join(x["id"] for x in fs)))
    assert got[0] == 400 and "개까지" in got[1]["error"] and not read and not seen
    ids = ",".join(x["id"] for x in fs[:3])
    img = {"name": "img", "filename": "a", "data": b"xx"}
    assert send(iid, form(iid, fids=ids + ",7"), [img] * (issue_file.MAX_UPLOAD_FILES - 3))[0][0] == 400 and not read
    monkeypatch.setattr(issue_file, "MAX_UPLOAD_BYTES", 7)
    got, seen = send(iid, form(iid, fids=ids), [img])
    assert got[0] == 400 and "합계" in got[1]["error"] and not read and not seen
    assert td.look(iid)["t"] == "글" and td._runs == {}


# ── 닫힌 임시 조수 — 남기는 글 ────────────────────────────────────────

@pytest.mark.parametrize("secret", [SECRET, NAMED, "gh" + "p_FAKEfake0123456789FAKEfake0123456789"])
@pytest.mark.parametrize("before,after", [("", ""), ("접속 자리 ", ""), ("앞 ", " 뒤에 남은 말")])
def test_secret_typed_slowly_leaves_no_part_of_itself(iid, secret, before, after):
    """한 글자마다 올라와도 값의 앞부분이 관제소에 안 남는다. 글 가운데에서 치면 커서 자리로 안다."""
    head = re.split(r"[:=_]", secret)[0]
    put(iid, before + after)
    for n in range(1, len(secret) + 1):
        put(iid, before + secret[:n] + after, c=len(before) + n)
        assert td.look(iid)["t"] in ("", before + after, *(before + head[:m] + after for m in range(len(head) + 1)))
    assert td.look(iid)["held"]


@pytest.mark.parametrize("text", ["비밀번호 바꾸는 법", "비밀번호: 이건 따로 줄게", "토큰 화면은", "password 칸이 좁다", "이 주소 https://example.com/a"])
def test_ordinary_words_about_secrets_are_kept(iid, text):
    assert put(iid, text).get("ok") and td.look(iid)["t"] == text


def test_move_leaves_a_clean_text_that_is_flagged_only_when_joined(pair):
    temp, sec = pair
    f = up(temp)
    put(sec, "접속 자리")
    rev = put(temp, "둘째 줄", f=[f])["rev"]
    td_join = td._join("접속 자리", "둘째 줄")
    real = td._verdict
    td_flag = lambda iid, texts=(), files=(): "secret" if any(t == td_join for _n, t in texts) else real(iid, texts, files)  # noqa: E731
    with pytest.MonkeyPatch.context() as m:                   # 줄을 건너 걸리는 규칙은 드물어 판정만 갈아 끼운다
        m.setattr(td, "_verdict", td_flag)
        got = td.move(temp, sec, rev, "둘째 줄")[1]
        assert got["held"] == "secret" and got["kept"] is True
        assert td.look(temp)["t"] == "둘째 줄" and td.look(temp)["f"] == [] and td.look(sec)["f"] == [f] and td.look(sec)["t"] == "접속 자리"
        was = td.rev_of(temp), td.rev_of(sec)
        assert td.move(temp, sec, got["rev"], "둘째 줄")[1]["kept"] and (td.rev_of(temp), td.rev_of(sec)) == was
    assert td.move(temp, sec, td.rev_of(temp), None)[1].get("held") is None and td.look(temp)["t"] == ""


def test_move_keeps_another_devices_text_when_the_callers_is_flagged(pair):
    temp, sec = pair
    put(temp, "다른 기기의 글")
    got = td.move(temp, sec, 1, SECRET)[1]
    assert got["held"] == "secret" and got["kept"] is True and td.look(temp)["t"] == "다른 기기의 글" and td.look(sec)["t"] == ""
    assert b"hunter2" not in disk(temp) + disk(sec)


def test_move_with_unreadable_rules_touches_neither_side(pair, monkeypatch):
    temp, sec = pair
    f = up(temp)
    put(sec, "조수 글")
    rev = put(temp, "임시 글", f=[f])["rev"]
    was = td.look(temp), td.look(sec)["rev"]
    monkeypatch.setattr(td, "_verdict", lambda *_a, **_k: "rules")
    code, got = td.move(temp, sec, rev, "임시 글 더")
    assert code == 200 and got["held"] == "rules" and got["kept"] is True and got["rev"] == rev
    now = td.look(temp)
    assert (now["t"], now["f"], now["rev"]) == (was[0]["t"], was[0]["f"], was[0]["rev"]) and td.look(sec)["rev"] == was[1]


def test_move_leaves_what_would_pass_the_file_limit(pair):
    temp, sec = pair
    there = [{"id": n, "name": f"{n}"} for n in range(1, td.FILES_MAX)]
    put(sec, "", f=there)
    a, b = up(temp, b"a", "a.txt"), up(temp, b"b", "b.txt")
    rev = put(temp, "글", f=[a, b])["rev"]
    got = td.move(temp, sec, rev, "글")[1]
    assert got["left"] == ["b.txt"] and td.look(temp)["f"] == [b] and td.look(sec)["f"][-1] == a and td.look(sec)["t"] == "글"
    was = td.rev_of(temp)
    assert td.move(temp, sec, got["rev"], "")[1]["left"] == ["b.txt"] and td.rev_of(temp) == was


# ── 팀으로 올려 번호가 바뀐 이슈 ──────────────────────────────────────

def _promote(conn, old):
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    teampromote.rebind_after_promote(conn, old, new)
    return new


def test_the_draft_follows_a_promoted_issue(conn, iid):
    f = up(iid, sd.PNG, "a.png")
    put(iid, "쓰던 글", f=[f, {"id": 7, "name": "x"}], s="c9", alt={"t": "진 글"}, scr=P, pn=0)
    new = _promote(conn, iid)
    now, old = td.look(new), td.look(iid)
    assert (now["t"], now["s"], [x["id"] for x in now["f"]], now["alt"]["t"]) == ("쓰던 글", "c9", [f["id"], 7], "진 글")
    assert td.file(new, f["id"])[0] == sd.PNG and td.file(new, f["id"], small=True)
    assert (old["t"], old["f"], old["alt"]) == ("", [], None)
    rev = td.rev_of(new)
    teampromote.rebind_after_promote(conn, iid, new)          # 다시 불러도 그대로다
    assert td.rev_of(new) == rev


def test_a_draft_that_cannot_follow_does_not_stop_the_promotion(conn, iid, monkeypatch, capsys):
    put(iid, "쓰던 글")

    def boom(*_a, **_k):
        raise OSError(28, "no space")
    monkeypatch.setattr(td, "_put", boom)
    new = _promote(conn, iid)
    assert new and "못 옮겼다" in capsys.readouterr().err and td.look(iid)["t"] == "쓰던 글"


def test_no_draft_makes_no_folder_for_the_new_number(conn, iid):
    _promote(conn, iid)
    assert not os.path.exists(td.base())


# ── 닫힌 임시 조수 ────────────────────────────────────────────────────

@pytest.fixture
def pair(conn):
    """(닫힌 임시 조수, 그 조수)."""
    sec = tracker.create(conn, "조수", size="S", tags=secretary_ledger.TAG)
    temp = tracker.create(conn, "임시 조수", size="S", tags=secretary_ledger.TEMP_TAG, parent_id=sec)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (temp,))
    conn.commit()
    return temp, sec


def test_move_appends_once(pair):
    temp, sec = pair
    f = up(temp, sd.PNG, "a.png")
    put(sec, "조수 글")
    rev = put(temp, "임시 글", f=[f])["rev"]
    code, got = td.move(temp, sec, rev, "임시 글 더")
    assert code == 200 and got["ok"] and got["rev"] > rev
    assert td.look(sec)["t"] == "조수 글\n\n임시 글 더" and td.look(sec)["f"] == [f] and td.file(sec, f["id"])[0] == sd.PNG
    assert td.look(temp)["t"] == "" and td.look(temp)["f"] == [] and td.file(temp, f["id"]) is None
    assert td.move(temp, sec, rev, "임시 글") == (200, {"ok": True, "none": True})
    assert td.look(sec)["t"] == "조수 글\n\n임시 글 더"


def test_move_joins_an_unseen_change_and_takes_text_never_uploaded(pair):
    temp, sec = pair
    put(temp, "다른 기기의 글")
    assert td.move(temp, sec, 1, "내 글")[0] == 200
    assert td.look(sec)["t"] == "다른 기기의 글\n\n내 글"
    assert td.move(temp, sec, td.rev_of(temp), "막 친 글")[1]["ok"]
    assert td.look(sec)["t"].endswith("막 친 글")


def test_move_keeps_flagged_text_on_the_device(pair):
    temp, sec = pair
    f = up(temp)
    rev = put(temp, "비밀번호: hun", f=[f])["rev"]
    got = td.move(temp, sec, rev, SECRET)[1]
    assert got["held"] == "secret" and td.look(sec)["t"] == "" and td.look(sec)["f"] == [f] and td.look(temp)["t"] == ""
    assert b"hun" not in disk(sec) + disk(temp)


def test_move_copies_issue_attachments(conn, pair):
    temp, sec = pair
    fid = issue_file.save(conn, temp, "로그.txt", b"log")
    rev = put(temp, "글", f=[{"id": fid, "name": "로그.txt"}])["rev"]
    td.move(temp, sec, rev, None)
    got = td.look(sec)["f"]
    assert len(got) == 1 and td.FID_RE.fullmatch(got[0]["id"]) and td.file(sec, got[0]["id"])[0] == b"log" and td.look(sec)["t"] == "글"


def test_move_only_from_a_closed_temp_to_its_own_secretary(conn, pair, iid):
    temp, sec = pair
    put(iid, "글")
    assert td.move(iid, sec, 0, "글")[0] == 409 and td.move(temp, iid, 0, "글")[0] == 409
    assert td.look(iid)["t"] == "글"


# ── 지우기 ────────────────────────────────────────────────────────────

HOUR, DAY = 3600_000, 24 * 3600_000


def test_sweep_keeps_what_is_used_and_drops_by_age(iid):
    used, loose, sent = up(iid), up(iid, b"l"), up(iid, b"s")
    put(iid, "안녕", f=[sent])
    send(iid, form(iid, fids=sent["id"]))
    put(iid, "다음", f=[used])
    now = td._ms()

    def there():
        return [td.file(iid, x["id"]) is not None for x in (used, loose, sent)]
    td.sweep(now + HOUR // 2)
    assert there() == [True, True, True]
    td.sweep(now + 2 * HOUR)
    assert there() == [True, False, True]
    td.sweep(now + DAY + HOUR)
    assert there() == [True, False, False] and td.look(iid)["t"] == "다음"
    assert sorted(os.listdir(os.path.join(td._dir(iid), "f"))) == [used["id"]]
    rev = td.rev_of(iid)
    td.sweep(now + 15 * DAY)
    assert there() == [False] * 3 and td.look(iid)["t"] == "" and td.rev_of(iid) > rev
    td.sweep(now + 60 * DAY)
    assert td.rev_of(iid) > 0                                 # 판 번호는 90일 남아 돌아온 폰의 옛 글을 막는다
    td.sweep(now + 200 * DAY)
    assert td.rev_of(iid) == 0 and not os.path.exists(td._dir(iid))


def test_sweep_drops_strays_and_skips_a_busy_issue(iid):
    put(iid, "안녕")
    stray = os.path.join(td._dir(iid), "f", ".abc")
    with open(stray, "w") as f:
        f.write("x")
    with td.sending(iid, form(iid), []):
        td.sweep(td._ms() + 2 * HOUR)
        assert os.path.exists(stray)
    td.sweep()
    assert os.path.exists(stray)                              # 지금 쓰는 중일 수 있다
    td.sweep(td._ms() + 2 * HOUR)
    assert not os.path.exists(stray) and td.look(iid)["t"] == "안녕"


def test_sweep_during_the_first_upload_keeps_it(iid, monkeypatch):
    real, ran = imgcap.shrink, []

    def slow(*a, **k):
        td.sweep()                                            # 다른 요청의 `tidy` 가 이때 돈다
        ran.append(1)
        return real(*a, **k)
    monkeypatch.setattr(imgcap, "shrink", slow)
    f = up(iid, sd.PNG, "a.png")
    assert ran and td.file(iid, f["id"])[0] == sd.PNG


def test_sweep_right_after_the_folder_is_made(iid, monkeypatch):
    """폴더만 있고 파일은 아직이다. 오래 비어 있던 폴더도 다시 쓰는 순간 새것이다."""
    td._mkdir(iid)
    old = time.time() - 100 * 86400
    for d in (os.path.join(td._dir(iid), "f"), td._dir(iid)):
        os.utime(d, (old, old))
    real, ran = td._put, []

    def put_late(path, data):
        if not ran:
            ran.append(1)
            td.sweep()
        return real(path, data)
    monkeypatch.setattr(td, "_put", put_late)
    assert td.file(iid, up(iid)["id"]) and ran


def test_an_empty_folder_without_a_state_goes_by_its_age(iid):
    td._mkdir(iid)
    td.sweep()
    assert os.path.exists(td._dir(iid))
    fresh = os.path.join(td._dir(iid), "f", "d" + "0" * 16)
    with open(fresh, "wb") as f:
        f.write(b"x")
    later = td._ms() + 100 * DAY
    os.utime(fresh, (later / 1000, later / 1000))
    td.sweep(later)
    assert os.path.exists(fresh)                              # 폴더는 묵었어도 갓 올린 파일이 있다
    td.sweep(later + 100 * DAY)
    td.sweep(later + 300 * DAY)
    assert not os.path.exists(td._dir(iid))


@pytest.mark.parametrize("broken", ["{", "[]", '{"rev": 5, "files": 3}'])
def test_a_broken_state_file_does_not_cost_the_attachments(iid, broken):
    f = up(iid, sd.PNG, "a.png")
    put(iid, "안녕", f=[f])
    with open(os.path.join(td._dir(iid), "state.json"), "w") as out:
        out.write(broken)
    td._mem.clear()
    td.sweep(td._ms() + 2 * HOUR)
    got = put(iid, "안녕", f=[f])                              # 기기가 든 번호로 다시 올라온다
    assert "gone" not in got and td.file(iid, f["id"])[0] == sd.PNG and td.look(iid)["f"][0]["img"] is True
    put(iid, "안녕", f=[])
    td.sweep(td._ms() + 15 * DAY)                             # 영영 남지는 않는다
    assert td.file(iid, f["id"]) is None


def test_one_unreadable_attachment_does_not_cost_the_others(iid, unreadable):
    fs = [up(iid, bytes([65 + n])) for n in range(3)]
    with open(os.path.join(td._dir(iid), "state.json"), "w") as out:
        out.write("{")
    for bad in fs:
        td._mem.clear()
        with unreadable(bad["id"]):
            assert sorted(td._load(iid)["files"]) == sorted(x["id"] for x in fs if x is not bad)


def test_a_folder_that_cannot_be_listed_is_not_an_empty_one(iid, monkeypatch):
    f = up(iid)
    with open(os.path.join(td._dir(iid), "state.json"), "w") as out:
        out.write("{")
    td._mem.clear()

    def no(_d):
        raise OSError(errno.EMFILE, "x")
    with monkeypatch.context() as m:
        m.setattr(td.os, "scandir", no)
        with pytest.raises(OSError):
            td.look(iid)
    assert list(td._load(iid)["files"]) == [f["id"]]


def test_tidy_runs_at_most_every_ten_minutes(monkeypatch):
    ran = []
    monkeypatch.setattr(td, "_swept", None)
    monkeypatch.setattr(td, "sweep", lambda: ran.append(1))
    td.tidy()
    td.tidy()
    assert ran == [1]


def test_send_limit_is_still_the_send_routes(iid):
    assert put(iid, "가" * (sessionchat.TEXT_MAX + 1))["ok"]            # 붙여 넣고 줄이는 중이다


def test_news_of_each_window_stands_alone_and_an_heir_clears_the_dead_one(iid):
    """못 올린 첨부의 소식은 창마다 한 줄이다. 죽은 창의 파일을 이어받은 창이 `over` 로 그 줄을 걷으면 다른 화면이 깬다."""
    news = [{"name": "v.mp4", "size": 9, "why": "big"}]
    put(iid, "글", dev="d-one", up=news), put(iid, "글", dev="d-two", up=news)
    assert sorted(td.look(iid)["up"]) == ["d-one", "d-two"]
    was = td.rev_of(iid)
    put(iid, "글", dev="d-two", up=news, over=["d-one", 3])
    assert list(td.look(iid)["up"]) == ["d-two"] and td.rev_of(iid) > was
    was = td.rev_of(iid)
    put(iid, "글", dev="d-two", up=news, over=["d-one"])
    assert td.rev_of(iid) == was
