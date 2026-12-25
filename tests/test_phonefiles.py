"""폰 파일 목록과 지우기 부탁(이슈 #20704 판 1 Task 1) — `phonefiles` 의 저장과 규칙. 고정 날짜 대신 `now` 를 넘긴다."""
import datetime as dt
import hashlib
import os
import sqlite3
import subprocess
import sys
import unicodedata

import pytest

import applink
import phonefiles as pf
import tooltoken
import tracker

E1, E2 = "e1" * 8, "e2" * 8
F1, F2 = "f1" * 8, "f2" * 8
S1, S256 = "a" * 40, "b" * 64
NOW = dt.datetime.now().replace(microsecond=0)
TABLES = ("phone_watch", "phone_folder", "phone_file", "phone_ask")
MS = 1_700_000_000_000


def fp_of(files):
    return hashlib.sha256(repr(files).encode("utf-8")).hexdigest()


def rows_of(*names, size=10):
    return [[n, size, MS] for n in names]


def F(fid=F1, path="DCIM/Camera", types=("mp4",), n=0, fp=None, keep=True, state="ok"):
    return {"id": fid, "path": path, "types": list(types), "keep": keep, "state": state, "n": n, "fp": fp_of([]) if fp is None else fp}


def B(epoch=E1, *folders):
    return {"epoch": epoch, "folders": list(folders)}


def part(files, fp=None, no=0, last=True, epoch=E1, fid=F1):
    return {"epoch": epoch, "folder": fid, "fp": fp or fp_of(files), "part": no, "last": last, "files": files}


def add_phone(conn, label="폰"):
    """진짜 잇기로 산 폰 하나를 만들고 그 번호를 준다."""
    out = applink.link(conn, applink.new_code(1000.0), label, 1000.0)
    return applink.who(conn, out["token"])["id"]


@pytest.fixture
def ph(conn, monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    for tool in ("mover", "other"):                              # 켜진 `delete` 도구의 부탁만 폰에 간다
        tooltoken.add(conn, tool, "read", "delete")
    yield add_phone(conn)
    applink._CODES.clear()


def send(conn, ph, files, epoch=E1, now=NOW, **kw):
    """폰의 점검 한 번 — `beat` 를 보내고, 달라고 하면 목록을 한 조각으로 보낸다. `beat` 의 답을 준다."""
    out = pf.beat(conn, ph, B(epoch, F(n=len(files), fp=fp_of(files), **kw)), now=now)
    for fid in out["want"]:
        pf.put_part(conn, ph, part(files, epoch=epoch, fid=fid), now=now)
    return out


def want_file(name="a.mp4", key="k1", **kw):
    return {"key": key, "folder": "DCIM/Camera", "name": name, "size": 10, "sha256": S256, **kw}


def put(conn, name="a.mp4", key="k1", now=NOW, tool="mover", **kw):
    return pf.ask(conn, tool, want_file(name, key, **kw), now=now)[0]


def names(conn):
    return [f["name"] for p in pf.listing(conn) for d in p["folders"] for f in d["files"]]


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def dump(conn):
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in TABLES}


def result(rid, word="deleted", at=NOW, **kw):
    return {"id": rid, "result": word, "at": at.astimezone().isoformat(), **kw}


def fate(conn, key="k1", tool="mover"):
    a = pf.find(conn, tool, key)
    return a["state"], a["why"]


# ── 목록 ─────────────────────────────────────────────────────────────────────────────────────

def test_first_beat_wants_list_and_second_does_not(conn, ph):
    files = rows_of("a.mp4", "b.mp4")
    assert send(conn, ph, files)["want"] == [F1]
    assert names(conn) == ["a.mp4", "b.mp4"]
    assert send(conn, ph, files) == {"want": [], "refused": [], "asks": [], "more": False}


def test_listing_shape(conn, ph):
    send(conn, ph, [["a.mp4", 10, MS], ["b.mp4", 7, 2 ** 53 - 1]], types=("mp4", "mov"))
    iso = NOW.astimezone().isoformat(timespec="seconds")
    assert pf.listing(conn) == [{"id": ph, "label": "폰", "on": True, "at": iso, "folders": [
        {"folder": "DCIM/Camera", "types": ["mp4", "mov"], "keep": True, "state": "ok", "count": 2, "complete": True, "at": iso, "files": [
            {"name": "a.mp4", "size": 10, "modified": dt.datetime.fromtimestamp(MS // 1000).astimezone().isoformat(timespec="seconds")},
            {"name": "b.mp4", "size": 7, "modified": None}]}]}]                 # 날짜로 못 읽는 때는 null
    assert pf.listing(conn, folder="Documents")[0]["folders"] == []
    assert pf.listing(conn, phone=ph + 1) == []


def test_unchanged_beat_moves_beat_at_only(conn, ph):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    before = dump(conn)
    later = NOW + dt.timedelta(minutes=15)
    send(conn, ph, files, now=later)
    after = dump(conn)
    assert after["phone_watch"] == [(ph, E1, later.isoformat(), "")]
    assert {**after, "phone_watch": 0} == {**before, "phone_watch": 0}


def test_names_kept_verbatim(conn, ph):
    odd = ["영상 1.mp4", "a'\"b.mp4", "🎬.mp4", unicodedata.normalize("NFD", "한글.mp4")]
    send(conn, ph, rows_of(*odd))
    assert sorted(names(conn)) == sorted(odd)
    for i, n in enumerate(names(conn)):
        put(conn, n, f"k{i}")
    assert sorted(a["name"] for a in send(conn, ph, rows_of(*odd))["asks"]) == sorted(odd)


def test_cut_list_keeps_old_and_is_wanted_again(conn, ph):
    send(conn, ph, rows_of("old.mp4"))
    new = rows_of("a.mp4", "b.mp4")
    now_f = F(n=2, fp=fp_of(new))
    assert pf.beat(conn, ph, B(E1, now_f), now=NOW)["want"] == [F1]
    pf.put_part(conn, ph, part(new[:1], fp_of(new), 0, last=False), now=NOW)
    assert names(conn) == ["old.mp4"]
    assert pf.beat(conn, ph, B(E1, now_f), now=NOW)["want"] == [F1]
    pf.put_part(conn, ph, part(new[:1], fp_of(new), 0, last=False), now=NOW)            # 처음부터 다시
    pf.put_part(conn, ph, part(new[1:], fp_of(new), 1), now=NOW)
    assert names(conn) == ["a.mp4", "b.mp4"]
    assert count(conn, "phone_file") == 2                                              # 옛 목록은 남지 않는다


def test_last_part_with_wrong_count_is_stale(conn, ph):
    send(conn, ph, rows_of("old.mp4"))
    fp = fp_of("새 목록")
    pf.beat(conn, ph, B(E1, F(n=3, fp=fp)), now=NOW)
    with pytest.raises(pf.Stale):
        pf.put_part(conn, ph, part(rows_of("a.mp4"), fp, 1), now=NOW)                   # 앞 조각이 빠졌다
    assert names(conn) == ["old.mp4"] and count(conn, "phone_file") == 1
    with pytest.raises(pf.Stale):                                                       # 끝이 안 와도 말한 수를 넘기면 버린다
        pf.put_part(conn, ph, part(rows_of("a.mp4", "b.mp4", "c.mp4", "d.mp4"), fp, 0, last=False), now=NOW)
    assert names(conn) == ["old.mp4"] and count(conn, "phone_file") == 1
    assert pf.beat(conn, ph, B(E1, F(n=3, fp=fp)), now=NOW)["want"] == [F1]


def test_finished_list_sent_again_is_the_same_list(conn, ph):
    files = rows_of("a.mp4", "b.mp4")
    fp = fp_of(files)
    pf.beat(conn, ph, B(E1, F(n=2, fp=fp)), now=NOW)
    pf.put_part(conn, ph, part(files[:1], fp, 0, last=False), now=NOW)
    pf.put_part(conn, ph, part(files[1:], fp, 1), now=NOW)
    before = dump(conn)
    pf.put_part(conn, ph, part(files[1:], fp, 1), now=NOW)                              # 답이 끊겨 마지막 조각만 또 보냈다
    pf.put_part(conn, ph, part(rows_of("c.mp4"), fp, 1), now=NOW)                       # 다 받은 목록에는 뒤 조각이 안 섞인다
    assert dump(conn) == before
    pf.put_part(conn, ph, part(files), now=NOW)                                         # 처음부터 또 보냈다
    assert dump(conn)["phone_folder"] == before["phone_folder"]
    assert names(conn) == ["a.mp4", "b.mp4"] and count(conn, "phone_file") == 2
    assert send(conn, ph, files)["want"] == []


@pytest.mark.parametrize("wrong", [("a.mp4", "b.mp4", "c.mp4"), ("a.mp4",), ("x.mp4",)])
def test_wrong_resend_of_current_list_heals(conn, ph, wrong):
    files = rows_of("a.mp4", "b.mp4")
    send(conn, ph, files)
    for _ in range(2):
        with pytest.raises(pf.Stale):
            pf.put_part(conn, ph, part(rows_of(*wrong), fp_of(files)), now=NOW)
        assert names(conn) == ["a.mp4", "b.mp4"] and count(conn, "phone_file") == 2     # 앞 목록이 통째로 그대로다
    assert send(conn, ph, files)["want"] == [F1]                                        # 다시 달라고 하고, 바른 것이 오면 받는다
    assert names(conn) == ["a.mp4", "b.mp4"] and count(conn, "phone_file") == 2
    assert send(conn, ph, files)["want"] == []


def test_cut_resend_of_current_list_keeps_the_whole_old_one(conn, ph):
    files = rows_of("a.mp4", "b.mp4")
    fp = fp_of(files)
    send(conn, ph, files)
    for first in ("a.mp4", "c.mp4"):                                                    # 두 번 끊겼고 두 번째 사본은 다르다
        pf.put_part(conn, ph, part(rows_of(first), fp, 0, last=False), now=NOW)
        assert names(conn) == ["a.mp4", "b.mp4"]
        assert pf.beat(conn, ph, B(E1, F(n=2, fp=fp)), now=NOW)["want"] == [F1]
    assert send(conn, ph, files)["want"] == [F1]                                        # 끊긴 사본의 c.mp4 가 안 남는다
    assert names(conn) == ["a.mp4", "b.mp4"] and count(conn, "phone_file") == 2
    pf.put_part(conn, ph, part(files[:1], fp, 0, last=False), now=NOW)                  # 끊긴 채 목록이 바뀌어도 새것으로 간다
    assert send(conn, ph, rows_of("z.mp4"))["want"] == [F1]
    assert names(conn) == ["z.mp4"] and count(conn, "phone_file") == 1


def test_part_of_old_epoch_or_fp_is_stale(conn, ph):
    files = rows_of("a.mp4")
    pf.beat(conn, ph, B(E1, F(n=1, fp=fp_of(files))), now=NOW)
    for bad in (part(files, epoch=E2), part(files, fp_of("다른 목록")), part(files, fid=F2)):
        with pytest.raises(pf.Stale):
            pf.put_part(conn, ph, bad, now=NOW)
    assert count(conn, "phone_file") == 0
    pf.beat(conn, ph, B(""), now=NOW)
    with pytest.raises(pf.Stale):
        pf.put_part(conn, ph, part(files), now=NOW)                                     # 끈 뒤에 늦게 온 조각
    assert count(conn, "phone_file") == 0


@pytest.mark.parametrize("over", [
    {"part": -1}, {"part": True}, {"last": 1}, {"fp": ""}, {"epoch": ""}, {"files": rows_of(*[f"{i}.mp4" for i in range(501)])},
    {"files": [["a/b.mp4", 1, 1]]}, {"files": [[".a.mp4", 1, 1]]}, {"files": [["", 1, 1]]}, {"files": [["a\0.mp4", 1, 1]]},
    {"files": [["\ud800.mp4", 1, 1]]}, {"files": [["가" * 86, 1, 1]]}, {"files": [["a.mp4", True, 1]]}, {"files": [["a.mp4", -1, 1]]},
    {"files": [["a.mp4", 1, 2 ** 53]]}, {"files": [["a.mp4", 1.0, 1]]}, {"files": [["a.mp4", 1]]}, {"files": {}}])
def test_bad_part_writes_nothing(conn, ph, over):
    pf.beat(conn, ph, B(E1, F(n=1, fp=fp_of(rows_of("a.mp4")))), now=NOW)
    before = dump(conn)
    with pytest.raises(pf.Bad):
        pf.put_part(conn, ph, {**part(rows_of("a.mp4")), **over}, now=NOW)
    assert dump(conn) == before


def test_noaccess_keeps_the_list_and_says_so(conn, ph):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    assert pf.beat(conn, ph, B(E1, F(state="noaccess", n=0, fp="")), now=NOW)["want"] == []
    d = pf.listing(conn)[0]["folders"][0]
    assert (d["state"], d["count"], [f["name"] for f in d["files"]]) == ("noaccess", 1, ["a.mp4"])
    assert send(conn, ph, files)["want"] == []                                          # 다시 보이면 목록을 또 달라고 하지 않는다


# ── 끔, 새 번호, 뺀 폴더 ──────────────────────────────────────────────────────────────────────

def test_off_closes_asks_and_drops_names(conn, ph):
    send(conn, ph, rows_of("a.mp4"))
    put(conn)
    assert pf.beat(conn, ph, B(""), now=NOW) == {"want": [], "refused": [], "asks": [], "more": False}
    assert fate(conn) == ("failed", "off")
    assert count(conn, "phone_file") == count(conn, "phone_folder") == 0
    assert [(p["on"], p["folders"]) for p in pf.listing(conn)] == [(False, [])]
    pf.beat(conn, ph, B(""), now=NOW + dt.timedelta(hours=1))
    assert conn.execute("SELECT off_at FROM phone_watch").fetchone()[0] == NOW.isoformat()       # 처음 끈 때가 남는다
    with pytest.raises(pf.Bad):
        put(conn, key="k2")
    send(conn, ph, rows_of("a.mp4"), epoch=E2)
    assert conn.execute("SELECT epoch, off_at FROM phone_watch").fetchone()[:] == (E2, "")


def test_off_of_never_on_phone_writes_nothing(conn, ph):
    pf.beat(conn, ph, B(""), now=NOW)
    assert not any(dump(conn).values())
    assert pf.listing(conn) == [] and pf.summary(conn, ph, now=NOW) is None


def test_new_epoch_closes_old_asks(conn, ph):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    put(conn)
    out = send(conn, ph, files, epoch=E2)
    assert out["asks"] == [] and fate(conn) == ("failed", "off")
    put(conn, key="k2")
    assert len(send(conn, ph, files, epoch=E2)["asks"]) == 1                            # 새 번호의 부탁은 준다


def test_removed_then_added_folder_does_not_revive(conn, ph):
    send(conn, ph, rows_of("a.mp4"))
    put(conn)
    pf.beat(conn, ph, B(E1), now=NOW)
    assert fate(conn) == ("failed", "folder") and count(conn, "phone_file") == count(conn, "phone_folder") == 0
    out = send(conn, ph, rows_of("a.mp4"), fid=F2)
    assert out["asks"] == [] and out["want"] == [F2]


def test_same_id_with_other_path_is_another_folder(conn, ph):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    put(conn)
    out = pf.beat(conn, ph, B(E1, F(path="Movies", n=1, fp=fp_of(files))), now=NOW)
    assert out["asks"] == [] and out["want"] == [F1]                                    # 지문이 같아도 다른 폴더의 목록이다
    assert fate(conn) == ("failed", "folder") and names(conn) == []


def test_only_test_refuses_other_folder_without_a_trace(conn, ph):
    out = pf.beat(conn, ph, B(E1, F(n=1), F(F2, "Sub/watchdog-test", n=1)), only_test=True, now=NOW)
    assert out["refused"] == [F1] and out["want"] == [F2]
    assert "Camera" not in repr(dump(conn))
    with pytest.raises(pf.Stale):
        pf.put_part(conn, ph, part([], fp_of([])), now=NOW)
    with pytest.raises(pf.Bad):
        put(conn)
    assert "Camera" not in repr(dump(conn))


def test_only_test_clears_what_was_there(conn, ph):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    put(conn)
    out = pf.beat(conn, ph, B(E1, F(n=1, fp=fp_of(files))), only_test=True, now=NOW)
    assert (out["refused"], out["want"], out["asks"]) == ([F1], [], [])
    assert count(conn, "phone_file") == count(conn, "phone_folder") == 0
    assert fate(conn) == ("failed", "folder")


def test_only_test_blocks_new_asks_only(conn, ph):
    """폴더가 아직 표에 있어도(설정을 막 바꿨다) 새 부탁은 안 받는다. 이미 넣은 부탁의 결과는 읽힌다."""
    send(conn, ph, rows_of("a.mp4"))
    first = put(conn)
    with pytest.raises(pf.Bad) as e:
        pf.ask(conn, "mover", want_file(key="k2"), only_test=True, now=NOW)
    assert "Camera" not in str(e.value) and count(conn, "phone_ask") == 1
    assert pf.ask(conn, "mover", want_file(), only_test=True, now=NOW) == (first, False)
    assert pf.find(conn, "mover", "k1") == first and pf.asks(conn, "mover") == [first]
    assert pf.ask(conn, "mover", want_file(key="k2"), now=NOW)[1] is True                 # 「모두」면 그대로 받는다


@pytest.mark.parametrize("path,taken", [("watchdog-test", True), ("Download/watchdog-test", True), ("watchdog-test/sub", False),
                                        ("my-watchdog-test", False), ("Watchdog-Test", False)])
def test_only_test_is_one_rule_everywhere(conn, ph, path, taken):
    files = rows_of("a.mp4")
    pf.beat(conn, ph, B(E1, F(path=path, n=1, fp=fp_of(files))), now=NOW)
    pf.put_part(conn, ph, part(files), now=NOW)
    folders = [d["folder"] for d in pf.listing(conn, only_test=True)[0]["folders"]]
    assert folders == ([path] if taken else [])
    assert pf.summary(conn, ph, only_test=True, now=NOW)["n_folders"] == int(taken)
    try:
        pf.ask(conn, "mover", want_file(folder=path), only_test=True, now=NOW)
        asked = True
    except pf.Bad:
        asked = False
    assert asked is taken
    assert pf.beat(conn, ph, B(E1, F(path=path, n=1, fp=fp_of(files))), only_test=True, now=NOW)["refused"] == ([] if taken else [F1])


def test_only_test_hides_other_folders_from_reads(conn, ph):
    test = "Download/watchdog-test"
    pf.beat(conn, ph, B(E1, F(n=0), F(F2, test, n=0), F("f3" * 8, "Docs", state="noaccess", fp="")), now=NOW)
    ids = {}
    for i in range(25):                                         # 다른 폴더의 결과가 더 새것이어도 시험 폴더의 것이 스무 건 안에 든다
        ids[f"o{i}"] = put(conn, f"other{i}.mp4", f"o{i}")["rid"]
    ids["t"] = put(conn, "t.mp4", "t", folder=test)["rid"]
    pf.done(conn, ph, {"items": [result(r, at=NOW - dt.timedelta(minutes=5 if k == "t" else 1)) for k, r in ids.items()]}, now=NOW)
    put(conn, "w1.mp4", "w1")
    put(conn, "w2.mp4", "w2", folder=test)
    got = pf.summary(conn, ph, only_test=True, now=NOW)
    assert (got["n_folders"], got["wait"], got["noaccess"]) == (1, 1, False)
    assert [f["path"] for f in got["folders"]] == [test] and [a["name"] for a in got["last"]] == ["t.mp4"]
    assert [d["folder"] for d in pf.listing(conn, only_test=True)[0]["folders"]] == [test]
    assert pf.listing(conn, folder="DCIM/Camera", only_test=True)[0]["folders"] == []
    every = pf.summary(conn, ph, now=NOW)                       # 「모두」면 다 보인다
    assert (every["n_folders"], every["wait"], every["noaccess"], len(every["last"])) == (3, 2, True, 20)
    assert len(pf.listing(conn)[0]["folders"]) == 3


@pytest.mark.parametrize("folders", [[{"id": "x"}], "글", None, [F(path="a/../b")]])
def test_off_is_taken_whatever_the_folders_say(conn, ph, folders):
    send(conn, ph, rows_of("a.mp4"))
    put(conn)
    assert pf.beat(conn, ph, {"epoch": "", "folders": folders}, now=NOW) == {"want": [], "refused": [], "asks": [], "more": False}
    assert fate(conn) == ("failed", "off") and pf.listing(conn)[0]["on"] is False


def test_late_beat_of_unlinked_phone_writes_nothing(conn, ph):
    applink.off(conn, ph)                                       # 토큰을 잰 뒤 끊겼다
    assert pf.beat(conn, ph, B(E1, F(n=1)), now=NOW)["want"] == []
    assert not any(dump(conn).values())


# ── 부탁 ─────────────────────────────────────────────────────────────────────────────────────

def test_asks_fifty_then_more(conn, ph):
    send(conn, ph, [])
    for i in range(51):
        put(conn, f"{i}.mp4", f"k{i}")
    out = send(conn, ph, [])
    assert [a["name"] for a in out["asks"]] == [f"{i}.mp4" for i in range(50)] and out["more"] is True
    assert pf.done(conn, ph, {"items": [result(a["id"], "gone") for a in out["asks"]], "restored": []}, now=NOW) == 50
    out = send(conn, ph, [])
    assert [a["name"] for a in out["asks"]] == ["50.mp4"] and out["more"] is False


def test_ask_given_again_until_done(conn, ph):
    send(conn, ph, [])
    a, new = pf.ask(conn, "mover", want_file(sha1=S1.upper(), place="/mnt/사본/a.mp4"), now=NOW)
    assert new is True and a["state"] == "wait" and a["why"] is None
    iso = NOW.astimezone().isoformat(timespec="seconds")
    want = [{"id": a["rid"], "folder": F1, "name": "a.mp4", "size": 10, "sha1": S1, "sha256": S256,
             "place": "/mnt/사본/a.mp4", "tool": "mover", "at": iso}]
    assert send(conn, ph, [])["asks"] == want and send(conn, ph, [])["asks"] == want
    pf.done(conn, ph, {"items": [result(a["rid"])], "restored": []}, now=NOW)
    assert send(conn, ph, [])["asks"] == []


@pytest.mark.parametrize("sql", ["off_at='2026-01-01T00:00:00'", "phone='list'", "phone='off'"])
def test_asks_of_a_stopped_tool_are_held_not_closed(conn, ph, sql):
    send(conn, ph, [])
    put(conn)
    put(conn, "b.mp4", "o1", tool="other")
    conn.execute(f"UPDATE tool_token SET {sql} WHERE name='mover'")
    conn.commit()
    assert [a["name"] for a in send(conn, ph, [])["asks"]] == ["b.mp4"]         # 켜진 도구의 것은 그대로 간다
    assert pf.summary(conn, ph, now=NOW)["wait"] == 1
    assert fate(conn) == ("wait", None)
    conn.execute("UPDATE tool_token SET off_at='', phone='delete' WHERE name='mover'")
    conn.commit()
    assert [a["name"] for a in send(conn, ph, [])["asks"]] == ["a.mp4", "b.mp4"]
    assert pf.summary(conn, ph, now=NOW)["wait"] == 2


def test_replaced_token_keeps_the_asks_going(conn, ph):
    send(conn, ph, [])
    put(conn)
    assert tooltoken.off(conn, "mover") and send(conn, ph, [])["asks"] == []
    tooltoken.add(conn, "mover", "read", "list")
    assert send(conn, ph, [])["asks"] == []                                      # 새 토큰이 보기만이면 안 간다
    assert tooltoken.set_phone(conn, "mover", "delete") and len(send(conn, ph, [])["asks"]) == 1


def test_held_asks_do_not_count_in_more(conn, ph):
    send(conn, ph, [])
    for i in range(51):
        put(conn, f"{i}.mp4", f"k{i}")
    put(conn, "x.mp4", "o1", tool="other")
    tooltoken.off(conn, "mover")
    out = send(conn, ph, [])
    assert [a["name"] for a in out["asks"]] == ["x.mp4"] and out["more"] is False


def test_held_ask_still_expires(conn, ph):
    send(conn, ph, [])
    put(conn)
    tooltoken.off(conn, "mover")
    pf.sweep(conn, now=NOW + dt.timedelta(days=30))
    assert fate(conn) == ("failed", "expired")


def test_ask_picks_linked_phones_only(conn, ph):
    """끊긴 폰의 행이 남아 있어도(끊은 표시만 있다) 그 폰에 부탁하지 않고, 이어진 폰을 고르는 데 끼지도 않는다."""
    other = add_phone(conn, "둘째")
    send(conn, ph, [])
    conn.execute("UPDATE app_phone SET off_at='2026-01-01T00:00:00' WHERE id=?", (ph,))
    conn.commit()
    with pytest.raises(pf.Bad, match="지켜보는 폴더가 아니다"):
        put(conn)
    send(conn, other, [])
    put(conn)                                                                    # `phone` 을 안 줘도 이어진 하나로 간다
    assert len(send(conn, other, [])["asks"]) == 1


def test_ask_not_given_while_folder_unreadable(conn, ph):
    send(conn, ph, [])
    put(conn)
    assert pf.beat(conn, ph, B(E1, F(state="unreadable", fp="")), now=NOW)["asks"] == []
    assert fate(conn) == ("wait", None)
    assert len(send(conn, ph, [])["asks"]) == 1


@pytest.mark.parametrize("over", [
    {"folder": "DCIM"}, {"folder": None}, {"name": "a.jpg"}, {"name": "mp4"}, {"sha256": None}, {"sha256": "b" * 63}, {"sha1": "a" * 39},
    {"sha1": "g" * 40}, {"sha1": ""}, {"size": 0}, {"size": True}, {"size": -1}, {"size": "10"}, {"size": 2 ** 53}, {"name": "../a.mp4"},
    {"name": ".a.mp4"}, {"name": ""}, {"name": "\ud800.mp4"}, {"place": "가" * 501}, {"place": 3}, {"key": None}, {"key": "빈 칸"},
    {"phone": "1"}, {"phone": True}, {"phone": 999}])
def test_ask_refuses(conn, ph, over):
    send(conn, ph, rows_of("a.mp4"))
    with pytest.raises(pf.Bad):
        pf.ask(conn, "mover", {**want_file(), **over}, now=NOW)
    assert count(conn, "phone_ask") == 0


def test_ask_takes_name_not_in_list_and_upper_ext(conn, ph):
    send(conn, ph, rows_of("a.mp4"))
    assert put(conn, "없는 것.MP4")["state"] == "wait"


def test_ask_same_key_same_file_is_the_same_row(conn, ph):
    send(conn, ph, [])
    first = put(conn, place="/a")
    again, new = pf.ask(conn, "mover", want_file(place="/b", sha256=S256.upper()), now=NOW)
    assert new is False and again == first and count(conn, "phone_ask") == 1
    assert pf.ask(conn, "other", want_file(), now=NOW)[1] is True                       # 열쇠는 도구마다 따로다
    pf.beat(conn, ph, B(""), now=NOW)
    again, new = pf.ask(conn, "mover", want_file(), now=NOW)                            # 폴더가 없어진 뒤에도 있던 행을 준다
    assert new is False and (again["state"], again["why"]) == ("failed", "off")


@pytest.mark.parametrize("over", [{"name": "b.mp4"}, {"size": 11}, {"sha256": "c" * 64}, {"sha1": S1}, {"folder": "Movies"}])
def test_ask_same_key_other_file_is_refused(conn, ph, over):
    send(conn, ph, [])
    put(conn)
    before = dump(conn)
    with pytest.raises(pf.Bad, match="같은 열쇠의 부탁이 다른 파일이다"):
        pf.ask(conn, "mover", {**want_file(), **over}, now=NOW)
    assert dump(conn) == before


def test_ask_needs_phone_when_two_watch_same_path(conn, ph):
    other = add_phone(conn, "둘째")
    send(conn, ph, [])
    send(conn, other, [])
    with pytest.raises(pf.Bad, match="phone"):
        put(conn)
    put(conn, phone=other)
    assert send(conn, ph, [])["asks"] == [] and len(send(conn, other, [])["asks"]) == 1


def test_ask_same_key_on_another_phone_is_refused(conn, ph):
    other = add_phone(conn, "둘째")
    send(conn, ph, [])
    send(conn, other, [])
    first = put(conn, phone=ph)
    before = dump(conn)
    with pytest.raises(pf.Bad, match="같은 열쇠의 부탁이 다른 폰의 것이다"):
        put(conn, phone=other)
    assert dump(conn) == before
    assert pf.ask(conn, "mover", want_file(phone=ph), now=NOW) == (first, False)
    assert pf.ask(conn, "mover", want_file(), now=NOW) == (first, False)                # 폰을 안 적으면 있던 부탁을 준다


def test_asks_filters_and_order(conn, ph):
    send(conn, ph, [])
    for i in range(3):
        put(conn, f"{i}.mp4", f"k{i}")
    put(conn, "x.mp4", "k0", tool="other")
    assert [a["key"] for a in pf.asks(conn, "mover")] == ["k2", "k1", "k0"]
    assert [a["key"] for a in pf.asks(conn, "mover", limit=1)] == ["k2"]
    assert [a["name"] for a in pf.asks(conn, "mover", key="k0")] == ["0.mp4"]
    assert pf.asks(conn, "mover", state="deleted") == [] and pf.find(conn, "mover", "x") is None
    assert set(pf.asks(conn, "mover")[0]) == {"rid", "tool", "key", "folder", "name", "size", "sha256", "place", "state", "why", "asked_at",
                                              "done_at", "keep_until", "restored_at", "phone"}


# ── 결과 ─────────────────────────────────────────────────────────────────────────────────────

def test_done_once_and_repeat_is_quiet(conn, ph):
    send(conn, ph, [])
    rid = put(conn)["rid"]
    keep = NOW + dt.timedelta(days=7)
    body = {"items": [result(rid, keep_until=keep.astimezone().isoformat())], "restored": []}
    assert pf.done(conn, ph, body, now=NOW) == 1
    a = pf.find(conn, "mover", "k1")
    assert (a["state"], a["why"], a["done_at"], a["keep_until"]) == (
        "deleted", None, NOW.astimezone().isoformat(timespec="seconds"), keep.astimezone().isoformat(timespec="seconds"))
    before = dump(conn)
    assert pf.done(conn, ph, body, now=NOW) == 0
    assert pf.done(conn, ph, {"items": [result(rid, "failed", why="io")], "restored": []}, now=NOW) == 0
    assert dump(conn) == before


def test_done_reads_times_and_whys(conn, ph):
    send(conn, ph, [])
    a, b, c, d = (put(conn, f"{i}.mp4", f"k{i}")["rid"] for i in range(4))
    far = NOW + dt.timedelta(days=40)
    got = pf.done(conn, ph, {"items": [
        result(a, at=far, keep_until=far.astimezone().isoformat()),                     # 폰 시계가 앞선다 — 결과는 적고 때는 지금, 보관 끝은 빈다
        result(b, "failed", why="big"), result(c, "failed", why=["모르는 말"]), result(d, "differs", why="io"),
        result("0" * 16)]}, now=NOW)
    assert got == 4                                                                     # 모르는 번호는 안 센다
    r = pf.find(conn, "mover", "k0")
    assert (r["done_at"], r["keep_until"]) == (NOW.astimezone().isoformat(timespec="seconds"), None)
    assert [fate(conn, k) for k in ("k1", "k2", "k3")] == [("failed", "big"), ("failed", "io"), ("differs", None)]


@pytest.mark.parametrize("body", [
    {"items": [{"id": "x", "result": "wait", "at": "2026-01-01T00:00:00"}]}, {"items": [{"id": 3, "result": "gone", "at": "2026-01-01T00:00:00"}]},
    {"items": [{"id": "x", "result": "gone", "at": "어제"}]}, {"items": ["x"]}, {"items": {}}, {"restored": [{"id": "x"}]}, [],
    {"items": [{"id": "x", "result": "gone", "at": "2026-01-01T00:00:00"}] * 60, "restored": [{"id": "x", "at": "2026-01-01T00:00:00"}] * 41}])
def test_bad_done_writes_nothing(conn, ph, body):
    send(conn, ph, [])
    good = result(put(conn)["rid"])
    if isinstance(body, dict) and isinstance(body.get("items"), list) and len(body["items"]) == 1:
        body = {"items": [good, *body["items"]]}                                        # 앞의 바른 것도 안 적힌다
    before = dump(conn)
    with pytest.raises(pf.Bad):
        pf.done(conn, ph, body, now=NOW)
    assert dump(conn) == before


@pytest.mark.parametrize("why", ["off", "folder", "expired", "unlinked"])
def test_phone_result_beats_console_close(conn, ph, why):
    send(conn, ph, rows_of("a.mp4"))
    rid = put(conn)["rid"]
    late, by = NOW, ph
    if why == "off":
        pf.beat(conn, ph, B(""), now=NOW)
    elif why == "folder":
        pf.beat(conn, ph, B(E1), now=NOW)
    elif why == "expired":
        late = NOW + dt.timedelta(days=30)
        pf.sweep(conn, now=late)
    else:
        applink.off(conn, ph)
        by = add_phone(conn)
    assert fate(conn) == ("failed", why)
    assert pf.done(conn, by, {"items": [result(rid)], "restored": []}, now=late) == 1
    assert fate(conn) == ("deleted", None)


def test_done_from_relinked_phone(conn, ph):
    send(conn, ph, rows_of("a.mp4"))
    rid = put(conn)["rid"]
    other = add_phone(conn, "다시 이은 폰")
    send(conn, other, rows_of("a.mp4", "b.mp4"), fid=F2)
    assert pf.done(conn, other, {"items": [result(rid)], "restored": []}, now=NOW) == 1
    assert fate(conn) == ("deleted", None)
    assert [f["name"] for f in pf.listing(conn, phone=other)[0]["folders"][0]["files"]] == ["b.mp4"]


@pytest.mark.parametrize("word,left", [("deleted", ["b.mp4"]), ("gone", ["b.mp4"]), ("differs", ["a.mp4", "b.mp4"]), ("failed", ["a.mp4", "b.mp4"])])
def test_deleted_name_leaves_the_listing_at_once(conn, ph, word, left):
    send(conn, ph, rows_of("a.mp4", "b.mp4"))
    pf.done(conn, ph, {"items": [result(put(conn)["rid"], word)], "restored": []}, now=NOW)
    assert names(conn) == left


def test_new_file_of_deleted_name_comes_back(conn, ph):
    """폰이 지운 뒤 같은 이름의 새 파일이 생기고 그 목록이 결과보다 먼저 왔다 — 지운 이름이 영영 빠져 있지 않고 다음 점검에 목록을 다시 받는다."""
    files = rows_of("a.mp4", "b.mp4")
    send(conn, ph, files)
    body = {"items": [result(put(conn)["rid"])], "restored": []}
    pf.done(conn, ph, body, now=NOW)
    assert send(conn, ph, files)["want"] == [F1]
    assert names(conn) == ["a.mp4", "b.mp4"]
    pf.done(conn, ph, body, now=NOW)                                                    # 되풀이한 결과는 새 파일을 안 뺀다
    assert names(conn) == ["a.mp4", "b.mp4"] and send(conn, ph, files)["want"] == []


def test_restored_only_on_deleted(conn, ph):
    send(conn, ph, [])
    a, b = put(conn)["rid"], put(conn, "b.mp4", "k2")["rid"]
    back = [{"id": r, "at": NOW.isoformat()} for r in (a, b)]
    assert pf.done(conn, ph, {"items": [result(a), result(b, "differs")], "restored": back}, now=NOW) == 3
    iso = NOW.astimezone().isoformat(timespec="seconds")
    assert [pf.find(conn, "mover", k)["restored_at"] for k in ("k1", "k2")] == [iso, None]
    assert fate(conn) == ("deleted", None)
    assert pf.done(conn, ph, {"items": [], "restored": back}, now=NOW + dt.timedelta(hours=1)) == 0     # 되풀이는 때를 안 바꾼다


# ── 끊기, 기한 ────────────────────────────────────────────────────────────────────────────────

def test_unlink_forgets_names(conn, ph):
    send(conn, ph, rows_of("a.mp4"))
    put(conn)
    other = add_phone(conn, "둘째")
    send(conn, other, rows_of("z.mp4"))
    assert applink.off(conn, ph) is True
    assert fate(conn) == ("failed", "unlinked")
    assert [p["id"] for p in pf.listing(conn)] == [other] and names(conn) == ["z.mp4"]
    for t in ("phone_watch", "phone_folder", "phone_file"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t} WHERE phone_id=?", (ph,)).fetchone()[0] == 0
    assert applink.off(conn, ph) is False


def test_expire_after_30_days_and_purge_after_90(conn, ph):
    send(conn, ph, [])
    put(conn)
    day = dt.timedelta(days=1)
    assert len(send(conn, ph, [], now=NOW + 30 * day - dt.timedelta(seconds=1))["asks"]) == 1
    assert send(conn, ph, [], now=NOW + 30 * day)["asks"] == []
    assert fate(conn) == ("failed", "expired")
    pf.sweep(conn, now=NOW + 120 * day - dt.timedelta(seconds=1))
    assert count(conn, "phone_ask") == 1                                                # 90일은 끝난 때부터 센다
    pf.sweep(conn, now=NOW + 120 * day)
    assert count(conn, "phone_ask") == 0


@pytest.mark.parametrize("back,left", [(True, 1), (False, 0)])
def test_purge_waits_while_the_file_is_back_on_the_phone(conn, ph, back, left):
    f = want_file()
    send(conn, ph, [[f["name"], f["size"], 1]])
    pf.done(conn, ph, {"items": [{**result(put(conn)["rid"]), "at": NOW.astimezone().isoformat()}]}, now=NOW)
    later = NOW + dt.timedelta(days=91)
    send(conn, ph, [[f["name"], f["size"] + (0 if back else 1), 2]], now=NOW + dt.timedelta(days=1))      # 크기가 다르면 다른 파일이다
    pf.sweep(conn, now=later)
    assert count(conn, "phone_ask") == left
    send(conn, ph, [], now=later)                                                       # 파일이 없어지면 지운다
    pf.sweep(conn, now=later)
    assert count(conn, "phone_ask") == 0


@pytest.mark.parametrize("at", ["1970-01-02T00:00:00+00:00", "0001-01-01T00:00:00"])
def test_result_with_ancient_clock_is_not_purged_at_once(conn, ph, at):
    send(conn, ph, [])
    pf.done(conn, ph, {"items": [{**result(put(conn)["rid"]), "at": at}]}, now=NOW)
    pf.sweep(conn, now=NOW)
    assert fate(conn) == ("deleted", None)


def test_asks_and_summary_sweep_first(conn, ph):
    old = NOW - dt.timedelta(days=31)
    send(conn, ph, [], now=old)
    put(conn, now=old)
    assert [a["why"] for a in pf.asks(conn, "mover")] == ["expired"]
    put(conn, key="k2", now=old)
    assert pf.summary(conn, ph, now=NOW)["wait"] == 0


# ── 화면용 ───────────────────────────────────────────────────────────────────────────────────

def test_summary(conn, ph):
    files = rows_of("a.mp4", "b.mp4")
    pf.beat(conn, ph, B(E1, F(n=2, fp=fp_of(files)), F(F2, "Docs", ("pdf",), 3, keep=False)), now=NOW)
    for i in range(23):
        rid = put(conn, f"{i}.mp4", f"k{i}")["rid"]
        if i < 22:
            pf.done(conn, ph, {"items": [result(rid, "differs", at=NOW - dt.timedelta(minutes=i))]}, now=NOW)
    got = pf.summary(conn, ph, now=NOW)
    last = got.pop("last")
    assert got == {"on": True, "off_at": None, "beat_at": NOW.astimezone().isoformat(timespec="seconds"), "noaccess": False,
                   "n_folders": 2, "n_files": 5, "wait": 1, "folders": [
                       {"path": "DCIM/Camera", "types": ["mp4"], "keep": True, "state": "ok", "n": 2},
                       {"path": "Docs", "types": ["pdf"], "keep": False, "state": "ok", "n": 3}]}
    assert [a["key"] for a in last] == [f"k{i}" for i in range(20)]                     # 결과가 난 때의 새것부터
    pf.beat(conn, ph, B(E1, F(state="noaccess", fp="")), now=NOW)
    assert pf.summary(conn, ph, now=NOW)["noaccess"] is True
    pf.beat(conn, ph, B(""), now=NOW)
    got = pf.summary(conn, ph, now=NOW)
    assert (got["on"], got["n_folders"], got["wait"]) == (False, 0, 0) and got["off_at"] and len(got["last"]) == 20


def test_summary_counts_files_of_readable_folders_only(conn, ph):
    files = rows_of("a.mp4", "b.mp4")
    both = (F(n=2, fp=fp_of(files)), F(F2, "Docs", ("pdf",), 3, keep=False))
    pf.beat(conn, ph, B(E1, *both), now=NOW)
    assert pf.summary(conn, ph, now=NOW)["n_files"] == 5
    pf.beat(conn, ph, B(E1, both[0], F(F2, "Docs", ("pdf",), state="missing", fp="", keep=False)), now=NOW)
    got = pf.summary(conn, ph, now=NOW)
    assert (got["n_folders"], got["n_files"]) == (2, 2)                       # 없는 폴더의 마지막으로 알던 수는 안 더한다
    assert [f["state"] for f in got["folders"]] == ["ok", "missing"]


# ── 틀린 꼴 ──────────────────────────────────────────────────────────────────────────────────

BAD_BEATS = {
    "폴더 11개": B(E1, *[F(f"{i:016x}", f"d{i}") for i in range(11)]), "위로": B(E1, F(path="a/../b")), "앞 빗금": B(E1, F(path="/a")),
    "끝 빗금": B(E1, F(path="a/")), "빈 마디": B(E1, F(path="a//b")), "점": B(E1, F(path="./a")), "빈 경로": B(E1, F(path="")),
    "긴 경로": B(E1, F(path="a" * 1001)), "종류 없음": B(E1, F(types=[])), "큰 글자 종류": B(E1, F(types=["MP4"])), "쉼표 종류": B(E1, F(types=["a,b"])),
    "모르는 상태": B(E1, F(state="x")), "수가 참거짓": B(E1, F(n=True)), "수가 넘침": B(E1, F(n=20001)), "지문": B(E1, F(fp="z" * 64)),
    "지문 없음": B(E1, F(fp="")), "번호": B(E1, F(fid="x")), "번호 끝 줄바꿈": B(E1, F(fid=F1 + "\n")), "같은 번호": B(E1, F(), F(path="b")),
    "같은 경로": B(E1, F(), F(F2)), "방법": B(E1, F(keep=1)), "켠 번호 없음": {"folders": []}, "켠 번호 null": {"epoch": None, "folders": []},
    "폴더 칸 없음": {"epoch": E1}, "목록 아님": [], "서로게이트": B(E1, F(path="\ud800")),
}


@pytest.mark.parametrize("body", BAD_BEATS.values(), ids=BAD_BEATS.keys())
def test_bad_beat_writes_nothing(conn, ph, body):
    files = rows_of("a.mp4")
    send(conn, ph, files)
    put(conn)
    before = dump(conn)
    with pytest.raises(pf.Bad):
        pf.beat(conn, ph, body, now=NOW + dt.timedelta(minutes=1))
    assert dump(conn) == before


def test_errors_do_not_quote_values(conn, ph):
    send(conn, ph, [])
    put(conn)
    secret = "비밀이름"
    calls = [lambda: pf.beat(conn, ph, B(E1, F(path=f"{secret}/../x")), now=NOW), lambda: pf.beat(conn, ph, B(E1, F(types=[secret])), now=NOW),
             lambda: pf.put_part(conn, ph, part([[f"{secret}/a.mp4", 1, 1]]), now=NOW),
             lambda: pf.put_part(conn, ph, part([[secret + "\ud800", 1, 1]]), now=NOW),
             lambda: pf.put_part(conn, ph, part([[secret, 1, 1]], fp_of(secret)), now=NOW),
             lambda: put(conn, key="k2", folder=secret), lambda: put(conn, f"{secret}.jpg", "k2"), lambda: put(conn, f"{secret}.mp4"),
             lambda: put(conn, key="k2", sha256=secret), lambda: put(conn, key="k2", place=secret + "\0"),
             lambda: pf.done(conn, ph, {"items": [{"id": "x", "result": secret, "at": secret}]}, now=NOW)]
    for i, call in enumerate(calls):
        with pytest.raises((pf.Bad, pf.Stale)) as e:
            call()
        assert secret not in repr(e.value) and e.value.__cause__ is None and e.value.__context__ is None, i


# ── 동시에, 경계 ──────────────────────────────────────────────────────────────────────────────

def test_ask_and_off_at_once_leave_no_live_ask(conn, ph, monkeypatch):
    """부탁이 폴더를 읽고 적기 앞에 끔이 끼지 못한다 — 끼면 끈 폰에 기다리는 부탁이 남는다. 적기 바로 앞(번호를 짓는 자리)에서 다른 연결로 꺼 본다."""
    send(conn, ph, [])
    other = sqlite3.connect(tracker.DB_PATH, timeout=0)
    other.row_factory = sqlite3.Row
    tried = []

    def off_now(n):
        try:
            pf.beat(other, ph, B(""), now=NOW)
            tried.append("껐다")
        except sqlite3.OperationalError:
            tried.append("기다린다")
        return "0" * (2 * n)
    monkeypatch.setattr(pf.secrets, "token_hex", off_now)
    try:
        put(conn)
        assert tried == ["기다린다"]
        pf.beat(other, ph, B(""), now=NOW)
    finally:
        other.close()
    assert fate(conn) == ("failed", "off")


def test_does_not_load_console():
    code = "import sys, phonefiles; sys.exit('console' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(pf.__file__), timeout=60).returncode == 0


def test_listing_complete_only_for_the_list_the_phone_last_told(conn, ph):
    def complete():
        return pf.listing(conn)[0]["folders"][0]["complete"]

    old = rows_of("a.mp4", "b.mp4")
    send(conn, ph, old)
    assert complete() is True
    new = rows_of("a.mp4", "c.mp4")                       # 수는 같고 내용이 다르다 — 아직 안 받았다
    pf.beat(conn, ph, B(E1, F(n=2, fp=fp_of(new))), now=NOW)
    assert complete() is False and names(conn) == ["a.mp4", "b.mp4"]
    send(conn, ph, new)
    assert complete() is True
    pf.beat(conn, ph, B(E1, F(n=3, fp=fp_of(new))), now=NOW)      # 지문은 같은데 수가 다르다
    assert complete() is False
    send(conn, ph, new)
    pf.beat(conn, ph, B(E1, F(state="noaccess")), now=NOW)
    assert complete() is False and names(conn) == ["a.mp4", "c.mp4"]
    pf.beat(conn, ph, B(E2, F(n=0, fp=fp_of([]))), now=NOW)       # 빈 폴더의 빈 목록도 받기 전에는 아니다
    assert complete() is False
