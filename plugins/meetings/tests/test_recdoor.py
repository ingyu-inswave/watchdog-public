"""앱 문 녹음 끝점의 meetings 쪽(`recdoor`, 이슈 #20594 판 3 Task 2). 상태 자리(녹음·회의록·메모·venv)는 `isolate.py` 가 덮고,
`systemctl` 은 부르지 않는다(`recdoor._popen` 을 가로챈다)."""
import contextlib
import errno
import hashlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import appdoor
import apprec
import config
import join
import meetings
import memos
import recdoor
import thoughts
import timers
import ui
import units

AUDIO = b"0123456789" * 3
ITEM_KEYS = {"id", "state", "why", "got", "size", "kind", "url"}
REAL_LAUNCH = {"meetings": meetings.launch, "memos": memos.launch}
REAL_WAKE = recdoor.wake                # 아래 `woken` 이 갈아 끼우기 전의 것


@pytest.fixture(autouse=True)
def woken(monkeypatch):
    calls = []
    monkeypatch.setattr(recdoor, "wake", lambda: calls.append(1))
    return calls


@pytest.fixture(autouse=True)
def tool():
    """글로 바꾸는 도구가 깔린 자리(`recdoor.VENV_DIR` 는 isolate 가 tmp 로 돌려 둔다)."""
    v = recdoor.VENV_DIR
    os.makedirs(os.path.join(v, "bin"))
    os.makedirs(os.path.join(v, "lib", "python3.12", "site-packages", "faster_whisper"))
    py = os.path.join(v, "bin", "python")
    with open(py, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(py, 0o755)
    return v


def _call(end, data, query=None):
    return recdoor.Door.call(end, data, query or {}, "phone-1")


def _body(data=AUDIO, **over):
    body = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "회의.m4a", "title": "주간 회의",
            "kind": "meeting", "src": "call", "at": "261222_101010"}
    body.update(over)
    return body


def _send(rid, data=AUDIO, off=0):
    return _call("part", data[off:], {"id": rid, "off": str(off)})


def _state(ids=(), keys=()):
    code, obj = _call("state", {"ids": list(ids), "keys": list(keys)})
    assert code == 200
    return obj


def test_part_max_matches_core():
    assert appdoor.PART_MAX == apprec.PART_MAX


def test_new_part_state_round(woken):
    rid = _body()["sha256"][:32]
    code, item = _call("new", _body())
    assert (code, item) == (200, {"id": rid, "state": "receiving", "why": "", "got": 0, "size": len(AUDIO),
                                  "kind": "meeting", "url": "/meetings#rec"})
    code, item = _call("part", AUDIO[:10], {"id": rid, "off": "0"})
    assert (code, item["state"], item["got"]) == (200, "receiving", 10)
    assert woken == []
    code, item = _send(rid, off=10)
    assert (code, item) == (200, {"id": rid, "state": "queued", "why": "", "got": len(AUDIO), "size": len(AUDIO),
                                  "kind": "meeting", "url": "/meetings#rec"})
    assert woken == [1]
    assert apprec.load(rid)["phone"] == "phone-1"
    obj = _state([rid, "f" * 32])
    assert obj == {"can": {"text": True, "why": ""}, "items": [item, {"id": "f" * 32, "state": "none"}], "keys": []}
    assert set(item) == ITEM_KEYS
    # 마지막 조각의 답이 끊겨 다시 보낸다 — 녹음은 하나이고 다시 깨우지 않는다
    assert _send(rid, off=10)[0:1] == (409,)
    assert _call("new", _body()) == (200, item)
    assert woken == [1] and len(apprec.all_recs()) == 1


def test_part_errors():
    rid = _body()["sha256"][:32]
    _call("new", _body())
    code, obj = _call("part", b"x", {"id": rid, "off": "5"})
    assert (code, obj["error"], obj["got"]) == (409, "offset", 0)
    for q in ({}, {"id": rid}, {"off": "0"}, {"id": rid, "off": "-1"}, {"id": rid, "off": "x"}, {"id": rid, "off": "1" * 30}):
        assert _call("part", b"x", q)[1]["error"] == "input", q
    assert _call("part", b"x", {"id": "e" * 32, "off": "0"})[0:1] == (404,)
    assert _call("part", b"x", {"id": "../x", "off": "0"})[1]["error"] == "rec"
    code, obj = _call("part", b"y" * len(AUDIO), {"id": rid, "off": "0"})
    assert (code, obj["error"]) == (422, "sum")
    assert apprec.load(rid)["got"] == 0


def test_refusals_keep_contract_words():
    for over, code, word in (({"name": "a.txt"}, 415, "type"), ({"size": apprec.SIZE_MAX + 1}, 413, "size"),
                             ({"sha256": "x"}, 400, "input"), ({"kind": "z"}, 400, "input")):
        got = _call("new", _body(**over))
        assert (got[0], got[1]["error"]) == (code, word), over
        assert got[1]["message"]


def _received():
    rid = _body()["sha256"][:32]
    _call("new", _body())
    _send(rid)
    return rid


def test_without_tool_queued_reads_as_failed_tool(tool):
    rid = _received()
    open(os.path.join(tool, ".installing"), "w").close()
    obj = _state([rid])
    assert obj["can"] == {"text": False, "why": "tool"}
    assert (obj["items"][0]["state"], obj["items"][0]["why"], obj["items"][0]["url"]) == ("failed", "tool", "/meetings#rec")
    assert apprec.load(rid)["state"] == "queued"
    apprec.update(rid, state="text")            # 수거기가 죽고 남은 것
    assert _state([rid])["items"][0]["why"] == "tool"


@pytest.mark.parametrize("break_", ["python", "exec", "package"])
def test_tool_ok_needs_each_piece(tool, break_):
    assert recdoor.tool_ok()
    py = os.path.join(tool, "bin", "python")
    if break_ == "python":
        os.remove(py)
    elif break_ == "exec":
        os.chmod(py, 0o644)
    else:
        os.rmdir(os.path.join(tool, "lib", "python3.12", "site-packages", "faster_whisper"))
    assert not recdoor.tool_ok()


def test_timer_off_reads_as_stopped():
    rid = _received()
    timers._write_off({"stt-audio-ingest"})
    obj = _state([rid])
    assert obj["can"] == {"text": False, "why": "stopped"}
    assert (obj["items"][0]["state"], obj["items"][0]["why"]) == ("failed", "stopped")
    apprec.update(rid, state="text")            # 지금 도는 수거기가 쥔 것은 끝까지 간다
    assert _state([rid])["items"][0]["state"] == "text"


def test_stored_failure_reason_and_resend(woken):
    rid = _received()
    apprec.update(rid, state="failed", why="empty", tries=5)
    assert _state([rid])["items"][0]["why"] == "empty"
    code, item = _call("new", _body())
    assert (code, item["state"]) == (200, "queued") and woken == [1, 1]


def test_done_without_document_is_gone_and_restarts(woken):
    rid = _received()
    mid = meetings.create_meeting("글", "회의", "app", orig_name="다른.m4a")
    apprec.update(rid, state="done", doc=f"meetings/{mid}")
    done = _state([rid])["items"][0]
    assert (done["state"], done["url"]) == ("done", f"/meetings/{mid}")
    assert _call("new", _body()) == (200, done)
    os.remove(os.path.join(meetings.MEETINGS_DIR, mid, "meta.json"))
    gone = _state([rid])["items"][0]
    assert (gone["state"], gone["why"], gone["url"]) == ("failed", "gone", "/meetings#rec")
    code, item = _call("new", _body())
    assert (code, item["state"]) == (200, "queued") and woken == [1, 1]
    assert apprec.load(rid)["doc"] == ""


def test_gone_without_audio_receives_again(woken):
    rid = _received()
    os.remove(apprec.audio_path(apprec.load(rid)))
    apprec.update(rid, state="done", doc="memos/20261222-000000")
    code, item = _call("new", _body())
    assert (code, item["state"], item["got"]) == (200, "receiving", 0)


def test_new_finds_syncthing_meeting_and_makes_no_folder(woken):
    mid = meetings.create_meeting("글", "통화", "phone", orig_name="통화 김_261222_101010_이름 ✅.m4a")
    code, item = _call("new", _body())
    assert (code, item) == (200, {"id": f"meetings/{mid}", "state": "done", "why": "", "got": 0, "size": 0,
                                  "kind": "meeting", "url": f"/meetings/{mid}"})
    assert apprec.all_recs() == [] and woken == []
    assert recdoor.find_doc("call:261222_101010") == f"meetings/{mid}"
    assert recdoor.find_doc("voice:261222_101010") == f"meetings/{mid}" and recdoor.find_doc("") == ""
    assert _state([item["id"]])["items"] == [item]
    # 공유받은 파일에는 열쇠가 없다
    assert _call("new", _body(src="share"))[1]["state"] == "receiving"


def test_find_doc_matches_a_renamed_call_by_time_only():
    """폰에서 통째로 이름을 바꾼 통화 녹음은 「통화」로 시작하지 않고, 글에는 폴더가 남지 않는다."""
    mid = meetings.create_meeting("글", "견적", "audio", orig_name="견적_20261222_101010_문의.m4a")
    assert recdoor.find_doc("call:261222_101010") == f"meetings/{mid}"
    assert _call("new", _body())[1]["id"] == f"meetings/{mid}"
    assert _state(keys=[{"src": "call", "at": "261222_101010"}])["keys"][0]["id"] == f"meetings/{mid}"
    assert recdoor.find_doc("call:261222_101011") == ""


def test_find_doc_skips_documents_of_shared_recordings():
    rid = _call("new", _body(src="share", at="", name="통화 김_261222_101010.m4a"))[1]["id"]
    _send(rid)
    _text(rid)
    assert meetings.list_meetings()[0]["orig_name"] == f"통화 김_261222_101010_{rid[:8]}.m4a"
    assert recdoor.find_doc("call:261222_101010") == ""
    # 사람이 붙인 이름이 우연히 같은 꼴인 Syncthing 녹음은 찾는다
    mid = meetings.create_meeting("글", "통화", "audio", orig_name="통화 김_261222_101010_20261222.m4a")
    assert recdoor.find_doc("call:261222_101010") == f"meetings/{mid}"


def test_find_doc_reads_memos():
    mid = memos.create_memo("글", "메모", "phone", orig_name="음성 261222_090000.m4a")
    assert recdoor.find_doc("voice:261222_090000") == f"memos/{mid}"


def test_keys_answer_in_asked_order_with_null():
    mid = meetings.create_meeting("글", "통화", "phone", orig_name="통화 김_261222_101010.m4a")
    memo = memos.create_memo("글", "메모", "phone", orig_name="음성 261222_090000.m4a")
    other = b"z" * 8
    queued = _call("new", _body(other, src="voice", at="261222_080000"))[1]
    obj = _state(keys=[{"src": "voice", "at": "261222_090000"}, {"src": "call", "at": "250101_000000"},
                       {"src": "share", "at": "261222_101010"}, {"src": "call", "at": "261222_101010"},
                       {"src": "voice", "at": "261222_080000"}])
    assert [k and k["id"] for k in obj["keys"]] == [f"memos/{memo}", None, None, f"meetings/{mid}", queued["id"]]
    assert obj["keys"][0]["kind"] == "memo"
    assert obj["items"] == []


def test_keys_name_the_app_recording_that_made_the_document():
    rid = _received()
    mid = meetings.create_meeting("글", "통화", "app", orig_name="통화_261222_101010.m4a", extra={"rec_at": "261222_101010"})
    apprec.update(rid, state="done", doc=f"meetings/{mid}")
    assert _state(keys=[{"src": "call", "at": "261222_101010"}])["keys"][0]["id"] == rid


@pytest.mark.parametrize("behind, ahead", [("receiving", "queued"), ("queued", "text"), ("text", "done"), ("failed", "receiving")])
@pytest.mark.parametrize("flip", [False, True])
def test_keys_pick_the_furthest_along(behind, ahead, flip):
    """같은 통화를 두 번 받았으면(하나는 받다 멈췄다) 가장 멀리 간 것으로 답한다. 먼저 온 쪽이 어느 것이든 같다."""
    states = [behind, ahead][::-1 if flip else 1]
    rids = []
    for n, state in enumerate(states):
        rid = apprec.new(_body(b"x" * (n + 1), at="261222_101010"), "phone-1", now=1000 + n)["id"]
        doc = f"meetings/{meetings.create_meeting('글', '회의', 'app', orig_name='x.m4a')}" if state == "done" else ""
        apprec.update(rid, state=state, doc=doc)
        rids.append(rid)
    got = _state(keys=[{"src": "call", "at": "261222_101010"}])["keys"][0]
    assert got["id"] == rids[states.index(ahead)]


def test_keys_tie_goes_to_the_newest_and_gone_counts_as_failed():
    old, new = (apprec.new(_body(b"x" * n), "phone-1", now=1000 + n)["id"] for n in (1, 2))
    ask = [{"src": "call", "at": "261222_101010"}]
    assert _state(keys=ask)["keys"][0]["id"] == new
    apprec.update(new, state="done", doc="meetings/20261222-000000")        # 만든 글을 지웠다
    assert _state(keys=ask)["keys"][0]["id"] == old


def test_state_limits_and_input():
    assert _state([], [])["items"] == []
    assert _call("state", {})[0] == 200
    ids = ["a" * 32] * 200
    assert _call("state", {"ids": ids, "keys": []})[0] == 200
    for data in ({"ids": ids, "keys": [{"src": "call", "at": ""}]}, {"ids": ["a" * 32] * 201}, {"ids": "x"}, {"keys": {}},
                 {"ids": [1]}, {"ids": ["\ud800"]}, {"keys": ["x"]}, {"keys": [{"src": "call"}]}, {"keys": [{"src": 1, "at": ""}]}):
        code, obj = _call("state", data)
        assert (code, obj["error"]) == (400, "input"), data


def test_gone_document_id_and_unknown_id():
    obj = _state(["memos/20261222-000000", "meetings/../x", "nope"])
    assert obj["items"][0] == {"id": "memos/20261222-000000", "state": "failed", "why": "gone", "got": 0, "size": 0,
                               "kind": "memo", "url": "/meetings#rec"}
    assert obj["items"][1:] == [{"id": "meetings/../x", "state": "none"}, {"id": "nope", "state": "none"}]


def test_kind_changes_unfinished_only():
    rid = _body()["sha256"][:32]
    _call("new", _body())
    for state in ("receiving", "queued", "text"):
        apprec.update(rid, state=state, kind="meeting")
        code, item = _call("kind", {"id": rid, "kind": "memo"})
        assert (code, item["kind"]) == (200, "memo"), state
        assert apprec.load(rid)["kind"] == "memo"
    apprec.update(rid, state="failed", why="repeat", kind="meeting")         # 다시 하면 새 종류로 돈다
    assert _call("kind", {"id": rid, "kind": "memo"})[0] == 200
    assert apprec.load(rid)["kind"] == "memo"
    apprec.update(rid, state="done", kind="meeting")                        # 글이 지워진 `done` 은 바꿀 것이 없다
    code, obj = _call("kind", {"id": rid, "kind": "memo"})
    assert (code, obj["error"]) == (409, "busy")
    assert apprec.load(rid)["kind"] == "meeting"
    mid = meetings.create_meeting("글", "회의", "phone")                     # 정리 중
    assert _call("kind", {"id": f"meetings/{mid}", "kind": "memo"})[1]["error"] == "busy"
    for bad in ("e" * 32, "meetings/20000101-000000", "x"):
        assert _call("kind", {"id": bad, "kind": "memo"})[1]["error"] == "rec", bad
    for data in ({"id": rid, "kind": "x"}, {"id": 1, "kind": "memo"}, {"kind": "memo"}):
        assert _call("kind", data)[1]["error"] == "input", data


def test_drop_only_while_receiving():
    rid = _body()["sha256"][:32]
    _call("new", _body())
    assert _call("drop", {"id": rid}) == (200, {})
    assert apprec.load(rid) is None
    assert _call("drop", {"id": rid})[1]["error"] == "rec"
    _received()
    code, obj = _call("drop", {"id": rid})
    assert (code, obj["error"]) == (409, "late")
    mid = meetings.create_meeting("글", "회의", "phone")
    assert _call("drop", {"id": f"meetings/{mid}"})[1]["error"] == "late"
    assert _call("drop", {})[1]["error"] == "input"


# ── 수거기가 올린 글 ─────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    calls = []
    monkeypatch.setattr(meetings, "launch", lambda mid: calls.append(f"meetings/{mid}"))
    monkeypatch.setattr(memos, "launch", lambda mid: calls.append(f"memos/{mid}"))
    return calls


def _text(rid, text="00:01\n본문"):
    """수거기가 글을 올린다 — 바로 녹음은 제 주소(`/thoughts/<id>/text`)로."""
    rec = apprec.load(rid)
    return recdoor.handle_text(rid, {"text": [text]}, quick=rec is not None and rec["kind"] == apprec.QUICK)


def _docs():
    return [f"meetings/{m['id']}" for m in meetings.list_meetings()] + [f"memos/{m['id']}" for m in memos.list_memos()]


@pytest.mark.parametrize("kind, folder", [("meeting", "meetings"), ("memo", "memos")])
def test_text_makes_the_document(launched, kind, folder):
    rid = _received()
    apprec.update(rid, state="text", kind=kind)
    code, _html, loc = _text(rid)
    rec = apprec.load(rid)
    assert (code, loc, rec["state"], _docs(), launched) == (302, "/" + rec["doc"], "done", [rec["doc"]], [rec["doc"]])
    mod = {"meetings": meetings, "memos": memos}[folder]
    meta = mod.load_meta(rec["doc"].split("/")[1])
    assert (meta["title"], meta["source"], meta["orig_name"]) == ("주간 회의", "app", f"회의_{rid[:8]}.m4a")
    assert mod.read_text(rec["doc"].split("/")[1], "raw.txt") == "00:01\n본문"
    assert _state([rid])["items"][0]["url"] == loc


@pytest.mark.parametrize("kind", ["meeting", "memo"])
@pytest.mark.parametrize("src, name, at", [("call", "통화_261222_101010.m4a", "261222_101010"),
                                           ("voice", "음성 261222_101010_20261222.m4a", "261222_101010"),
                                           ("share", "회의_261222_101010.m4a", "")])
def test_document_carries_the_recording_time(launched, kind, src, name, at):
    """같은 녹음인지는 이름이 아니라 메타에 적은 시각으로 안다. 정리 세션과 재정리가 메타를 다시 써도 남는다."""
    rid = apprec.new(_body(src=src, name=name, at="261222_101010", kind=kind), "phone-1")["id"]
    _send(rid)
    _text(rid)
    doc = apprec.load(rid)["doc"]
    _kind, mod, mid = recdoor._split(doc)
    assert (mod.load_meta(mid)["rec_at"], mod.load_meta(mid)["rec_size"]) == (at, len(AUDIO))
    mod.handle_rerun(mid)
    if mod is meetings:
        meetings._record_run(mid, ("정리", 0, ""))
    assert (mod.load_meta(mid)["rec_at"], mod.load_meta(mid)["rec_size"]) == (at, len(AUDIO))
    assert recdoor.find_doc("call:261222_101010") == (doc if at else "")


def test_text_route_is_idempotent(launched):
    rid = _received()
    first = _text(rid)
    assert _text(rid, "다른 글") == first and len(_docs()) == 1 and len(launched) == 1


def test_text_posts_at_the_same_time_make_one(launched):
    import threading
    rid = _received()
    out = []
    threads = [threading.Thread(target=lambda: out.append(_text(rid))) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(_docs()) == 1 and len(launched) == 1 and len(set(out)) == 1


def test_text_untitled_uses_the_phone_name():
    rid = _body()["sha256"][:32]
    _call("new", _body(title="", name="음성 261222_101010.m4a", src="voice"))
    _send(rid)
    _text(rid)
    meta = meetings.list_meetings()[0]
    assert (meta["title"], meta["orig_name"]) == ("261222_101010", f"음성 261222_101010_{rid[:8]}.m4a")


def test_text_points_at_the_document_already_there(launched):
    rid = _received()
    mid = memos.create_memo("글", "메모", "audio", orig_name="견적_261222_101010_메모.m4a")
    assert _text(rid)[2] == f"/memos/{mid}"
    rec = apprec.load(rid)
    assert (rec["state"], rec["doc"], rec["kind"]) == ("done", f"memos/{mid}", "memo")
    assert _docs() == [f"memos/{mid}"] and launched == []


def test_console_killed_between_document_and_record(launched, monkeypatch):
    """글은 만들었는데 `done` 을 못 적고 죽었다 — 다시 오면 그 글을 쓰고, 못 띄운 정리 세션을 띄운다."""
    rid = _received()
    save = apprec._save
    with monkeypatch.context() as m:
        def killed(rec, now=None):
            raise KeyboardInterrupt if rec["state"] == "done" else AssertionError
        m.setattr(apprec, "_save", killed)
        with pytest.raises(KeyboardInterrupt):
            _text(rid)
    assert apprec._save is save and len(_docs()) == 1 and launched == []
    _text(rid)
    assert [apprec.load(rid)["doc"]] == _docs() == launched


@pytest.mark.parametrize("marks, again", [({"run": {"label": "tidy-1", "rc": 0}}, False), ({"wait": 0}, False), ({"wait": -1000}, True)],
                         ids=["발사가 적혔다", "방금 띄우러 갔다", "띄우다 죽었다"])
def test_again_does_not_launch_what_the_five_minute_job_launched(launched, monkeypatch, marks, again):
    """`done` 저장이 져 푼 녹음은 5분 일(`join.pay`)이 정리를 띄운다 — 그 사이의 「다시」가 또 띄우면 세션이 둘이다. `wait` 은 지금에서의 초다."""
    rid = _received()
    with monkeypatch.context() as m:
        def killed(rec, now=None):
            raise KeyboardInterrupt if rec["state"] == "done" else AssertionError
        m.setattr(apprec, "_save", killed)
        with pytest.raises(KeyboardInterrupt):
            _text(rid)
    mid = _docs()[0].partition("/")[2]
    if "wait" in marks:
        marks = {"wait": int(time.time()) + marks["wait"]}
    meetings._write_meta(mid, {**meetings.load_meta(mid), **marks})
    _text(rid)
    assert launched == ([f"meetings/{mid}"] if again else [])


@pytest.mark.parametrize("sent", [0, 10], ids=["아직 0", "받는 중"])
def test_new_clears_its_half_received_recording_when_the_document_is_there(sent):
    """받다 멈춘 사이 Syncthing 이 글을 만들었다. 폰은 그 글을 답으로 받고 더 보내지 않으니 받던 것을 치운다."""
    rid = _body()["sha256"][:32]
    _call("new", _body())
    if sent:
        _send(rid, AUDIO[:sent])
    other = _body(b"other" * 7)                     # 같은 녹음이라도 sha256 이 다르면 그 폰의 몫이다
    _call("new", other)
    mid = meetings.create_meeting("글", "회의", "audio", orig_name="통화_261222_101010_회의.m4a", extra={"rec_size": len(AUDIO)})
    assert _call("new", _body())[1]["id"] == f"meetings/{mid}"
    assert [r["id"] for r in apprec.all_recs()] == [other["sha256"][:32]]


def test_new_keeps_receiving_when_the_document_is_another_recording():
    _call("new", _body())
    meetings.create_meeting("글", "2부", "audio", orig_name="통화_261222_101010_2부.m4a", extra={"rec_size": 10 ** 6})
    assert _call("new", _body())[1]["state"] == "receiving" and len(apprec.all_recs()) == 1


def test_new_keeps_a_fully_received_recording(launched):
    """다 받은 것은 치우지 않는다 — 수거기가 있는 글로 닫는다."""
    rid = _body()["sha256"][:32]
    _call("new", _body())
    _send(rid)
    meetings.create_meeting("글", "회의", "audio", orig_name="통화_261222_101010_회의.m4a", extra={"rec_size": len(AUDIO)})
    assert _call("new", _body())[1]["state"] == "queued" and apprec.load(rid)


def test_new_does_not_answer_with_a_document_of_another_size():
    far = b"x" * (apprec.SIZE_SLACK + 100)
    mid = meetings.create_meeting("글", "2부", "audio", orig_name="통화_261222_101010_2부.m4a", extra={"rec_size": 1})
    assert _call("new", _body(far))[1]["state"] == "receiving"
    assert _call("new", _body(b"near"))[1]["id"] == f"meetings/{mid}"
    # 물을 때(`state`)는 크기가 없어 시각만 본다
    assert _state(keys=[{"src": "call", "at": "261222_101010"}])["keys"][0]["id"] == f"meetings/{mid}"


@pytest.mark.parametrize("mod", [meetings, memos])
@pytest.mark.parametrize("sent, kept", [("1234", 1234), (None, None), ("", None), ("-1", None), ("x", None), ("9" * 40, None)])
def test_upload_keeps_the_audio_size(launched, mod, sent, kept):
    """옛 수거기와 사람이 올린 글에는 크기가 없다."""
    form = {"text": ["글"], "title": ["통화"], "source": ["audio"], "orig_name": ["통화_261222_101010.m4a"]}
    if sent is not None:
        form["rec_size"] = [sent]
    code, _html, loc = mod.handle_upload(form)
    meta = mod.load_meta(loc.rsplit("/", 1)[1])
    assert (code, meta.get("rec_size"), meta["source"]) == (302, kept, "audio") and "rec_at" not in meta


def test_second_file_of_a_call_does_not_launch_again(launched):
    datas = (b"one", b"other")
    rids = [apprec.new(_body(d, name="통화_261222_101010.m4a"), "phone-1")["id"] for d in datas]
    for rid, d in zip(rids, datas):
        apprec.part(rid, 0, d)
        _text(rid)
    assert len(_docs()) == 1 and len(launched) == 1
    assert {apprec.load(r)["doc"] for r in rids} == set(_docs())


def test_text_refusals(launched):
    rid = _body()["sha256"][:32]
    assert _text("e" * 32)[0] == 404 and _text("../x")[0] == 404
    _call("new", _body())
    assert _text(rid)[0] == 409                 # 다 오지 않았다
    _send(rid)
    assert _text(rid, " \n")[0] == 400
    apprec.update(rid, state="failed", why="repeat")
    assert _text(rid)[0] == 409
    assert _docs() == [] and launched == []


def test_text_failure_keeps_the_recording_and_says_no_names(monkeypatch, capsys):
    rid = _received()

    def boom(*a, **kw):
        raise OSError("주간 회의 본문")
    monkeypatch.setattr(meetings, "create_meeting", boom)
    code, html, loc = _text(rid, "비밀 본문")
    err = capsys.readouterr()
    assert (code, loc, apprec.load(rid)["state"]) == (500, None, "queued")
    for said in (html, err.out, err.err):
        assert "주간" not in said and "비밀" not in said


@pytest.mark.parametrize("kind", ["meeting", "memo"])
@pytest.mark.parametrize("no", [errno.ENOSPC, errno.EDQUOT])
def test_full_disk_while_making_the_document_is_507(monkeypatch, launched, kind, no):
    rid = _body()["sha256"][:32]
    _call("new", _body(kind=kind))
    _send(rid)
    mod, where = (memos, memos.MEMOS_DIR) if kind == "memo" else (meetings, meetings.MEETINGS_DIR)
    with monkeypatch.context() as m:
        def full(mid, meta):
            raise OSError(no, "No space left on device")
        m.setattr(mod, "_write_meta", full)
        assert _text(rid)[0] == 507
    assert apprec.load(rid)["state"] == "queued" and launched == []
    assert [n for n in os.listdir(where) if not n.startswith(".")] == []      # 메타 없는 폴더는 보존 정리를 멎게 한다
    assert _text(rid)[0] == 302 and len(_docs()) == 1


def test_text_launch_failure_is_swallowed(monkeypatch):
    def boom(mid):
        raise RuntimeError("x")
    monkeypatch.setattr(meetings, "launch", boom)
    assert _text(_received())[0] == 302


def test_text_route_is_registered():
    import console
    path = "/meetings/rec/" + "a" * 32 + "/text"
    assert console.post_max_bytes(path) == meetings.UPLOAD_MAX_BYTES
    assert console.POST_ROUTES.resolve("POST", path) is not None
    assert console.POST_ROUTES.resolve("POST", path + "/") is None


def test_quick_text_route(monkeypatch):
    """글의 상한이 같고, 토큰이 있어야 하며, 그 주소로 온 바로 녹음의 글을 받는다."""
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    rid = _quick()
    path = f"/thoughts/{rid}/text"
    assert console.post_max_bytes(path) == meetings.UPLOAD_MAX_BYTES
    assert console.POST_ROUTES.resolve("POST", path + "/") is None
    with LiveConsole() as lc:
        assert lc.post(path, {"text": "생각"})[0] == 403 and thoughts.load_meta(rid) is None
        assert lc.post(f"/meetings/rec/{rid}/text", {"text": "생각"}, token="tok")[0] == 404
        assert lc.post(path, {"text": "생각"}, token="tok")[:2] == (302, f"/thoughts#{rid}")
    assert thoughts.read_text(rid) == "생각"


def test_text_is_refused_at_the_other_kinds_address(launched, no_make):
    """앞 판 콘솔은 메모가 아닌 종류를 회의록으로 만든다 — 바로 녹음은 회의 녹음의 주소로 통하지 않아야 수거기가 거기 기대지 않는다."""
    rid, meeting = _quick(b"quick" * 5), _received()
    form = {"text": ["비밀 생각"]}
    for state in ("queued", "done"):
        assert recdoor.handle_text(rid, form)[0] == 404
        assert apprec.load(rid)["state"] == state
        _text(rid)
    assert recdoor.handle_text(meeting, form, quick=True)[0] == 404 and apprec.load(meeting)["state"] == "queued"
    assert thoughts.load_meta(meeting) is None and launched == [] and no_make == []


def test_app_memo_goes_back_to_records():
    assert memos._home({"source": "app"}) == memos._home({"source": "audio"})


def test_registered_as_provider():
    import plugin_registry
    reg = plugin_registry.Reg("meetings")
    reg.provider("app_rec", recdoor.Door)


# ── 수거기 깨우기 ────────────────────────────────────────────────────────────


@pytest.fixture
def real_wake(monkeypatch, tmp_path, woken):
    """진짜 `wake` 를 되살리고 `systemctl` 만 가로챈다. 기본 벌의 뿌리와 유닛 자리를 tmp 로 만든다."""
    calls = []
    monkeypatch.setattr(recdoor, "wake", REAL_WAKE)
    monkeypatch.setattr(recdoor, "WAKE_GAP", 0)
    monkeypatch.setattr(recdoor, "_popen", lambda argv, **kw: calls.append(argv))
    monkeypatch.setattr(timers, "OFF_PATH", str(tmp_path / "off.json"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home" / ".watchdog"))
    monkeypatch.setattr(config, "INSTANCE", "")
    monkeypatch.setattr(units, "UNIT_DIR", str(tmp_path / "units"))
    (tmp_path / "units").mkdir()
    (tmp_path / "units" / "stt-audio-ingest.service").write_text("[Service]\n")
    return calls


def test_wake_starts_the_unit_without_waiting(real_wake):
    recdoor.wake()
    assert real_wake == [["systemctl", "--user", "start", "--no-block", "stt-audio-ingest.service"]]


def test_wake_skips_copy_console_stopped_timer_and_missing_unit(real_wake, monkeypatch, tmp_path):
    with monkeypatch.context() as m:
        m.setenv("WATCHDOG_HOME", str(tmp_path / "copy"))           # 이름 없는 사본 뿌리
        recdoor.wake()
    timers._write_off({"stt-audio-ingest"})
    recdoor.wake()
    timers._write_off(set())
    os.remove(os.path.join(units.UNIT_DIR, "stt-audio-ingest.service"))
    recdoor.wake()
    assert real_wake == []


def test_wake_without_the_tool_does_nothing(real_wake, tool):
    """깨워 봐야 조용히 끝난다. 짧은 녹음이 잇달아 오면 유닛의 시작 상한에 걸려 헛 실패 알림만 난다."""
    mark = os.path.join(tool, ".installing")
    open(mark, "w").close()
    recdoor.wake()
    assert real_wake == []
    os.remove(mark)                             # 깐 직후에는 `spk-setup` 이 이 함수로 깨운다
    recdoor.wake()
    assert len(real_wake) == 1


def test_wakes_close_together_become_one_more(real_wake, monkeypatch):
    """유닛은 10초에 5번까지만 시작한다. 몰아 온 것은 하나로 모으되 버리지 않는다 — 마지막 녹음 뒤에 꼭 한 번 깨운다."""
    now, later = [100.0], []

    class Timer:
        def __init__(self, sec, fn):
            later.append((sec, fn))

        def start(self):
            pass
    monkeypatch.setattr(recdoor, "WAKE_GAP", 3)
    monkeypatch.setattr(recdoor, "_later", Timer)
    monkeypatch.setattr(recdoor.time, "monotonic", lambda: now[0])
    for _ in range(6):
        recdoor.wake()
        now[0] += 0.1
    assert len(real_wake) == 1 and len(later) == 1 and later[0][0] == pytest.approx(2.9)
    now[0] = 103.0
    later.pop()[1]()
    assert len(real_wake) == 2
    recdoor.wake()                              # 미룬 것이 돈 때부터 다시 잰다
    assert len(real_wake) == 2 and len(later) == 1
    now[0] = 106.0
    later.pop()[1]()
    now[0] = 110.0
    recdoor.wake()
    assert len(real_wake) == 4 and later == []


def test_wake_named_instance_needs_its_own_mark(real_wake, monkeypatch, tmp_path):
    root = str(tmp_path / "home" / ".watchdog-pub")
    monkeypatch.setenv("WATCHDOG_HOME", root)
    monkeypatch.setattr(config, "INSTANCE", "pub")
    unit = tmp_path / "units" / "stt-audio-ingest-pub.service"
    unit.write_text("[Service]\nEnvironment=WATCHDOG_HOME=/other\n")
    recdoor.wake()
    assert real_wake == []
    unit.write_text(f"[Service]\n{units.home_env_line(units.home_form(root))}\n")
    recdoor.wake()
    assert real_wake == [["systemctl", "--user", "start", "--no-block", "stt-audio-ingest-pub.service"]]


def test_wake_swallows_failure(real_wake, monkeypatch, capsys):
    def boom(argv, **kw):
        raise OSError("secret")
    monkeypatch.setattr(recdoor, "_popen", boom)
    recdoor.wake()
    assert "secret" not in capsys.readouterr().err


# ── 회의록 ↔ 메모 ────────────────────────────────────────────────────────────


def _meta_of(doc):
    _kind, mod, mid = recdoor._split(doc)
    return mod.load_meta(mid)


def _set_meta(doc, **fields):
    _kind, mod, mid = recdoor._split(doc)
    mod._write_meta(mid, dict(mod.load_meta(mid), **fields))


def _raw(doc):
    _kind, mod, mid = recdoor._split(doc)
    return mod.read_text(mid, "raw.txt")


def _app_doc(kind="meeting", data=AUDIO, **over):
    """앱 녹음으로 만들어 정리까지 끝난 글 → (녹음 id, doc)."""
    rid = apprec.new(_body(data, kind=kind, **over), "phone-1")["id"]
    _send(rid, data)
    _text(rid)
    doc = apprec.load(rid)["doc"]
    _set_meta(doc, status="완료")
    return rid, doc


@pytest.mark.parametrize("kind, other", [("meeting", "memo"), ("memo", "meeting")])
def test_convert_moves_raw_and_removes_old(launched, kind, other):
    rid, doc = _app_doc(kind, src="call", name="통화_261222_101010.m4a")
    before, raw = _meta_of(doc), _raw(doc)
    launched.clear()
    new = recdoor.convert(doc, other)
    assert new.startswith(other + "s/") and _docs() == [new] and launched == [new]
    assert _raw(new) == raw
    meta = _meta_of(new)
    for key in ("title", "source", "orig_name", "orig_encoding", "rec_at", "rec_size", "rec_name"):
        assert meta[key] == before[key], key
    assert (meta["rec_at"], meta["rec_size"], meta["status"]) == ("261222_101010", len(AUDIO), "처리중")
    rec = apprec.load(rid)
    assert (rec["state"], rec["doc"], rec["kind"]) == ("done", new, other)
    assert recdoor.find_doc("call:261222_101010", len(AUDIO)) == new


def test_convert_same_kind_is_noop(launched):
    _rid, doc = _app_doc()
    launched.clear()
    assert recdoor.convert(doc, "meeting") == doc and _docs() == [doc] and launched == []


def test_convert_refuses_while_running(monkeypatch):
    _rid, doc = _app_doc()
    _set_meta(doc, status="처리중")                          # 아직 발사 기록이 없다
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"live"})
    for run in (None, {"label": "live", "at": 1, "rc": 0}):
        if run:
            _set_meta(doc, run=run)
        with pytest.raises(apprec.Refused) as e:
            recdoor.convert(doc, "memo")
        assert (e.value.code, e.value.word) == (409, "busy")
    assert _docs() == [doc]


def test_the_app_opens_the_joined_meeting():
    rid, doc = _app_doc()
    part = doc.partition("/")[2]
    other = meetings.create_meeting("00:00\n둘째\n", "통화", "audio")
    joined = join.make([part, other], launch=False)
    assert recdoor._url(doc) == f"/meetings/{joined}" == recdoor.item(apprec.load(rid))["url"]
    join.undo(joined)
    assert recdoor._url(doc) == f"/{doc}"


def test_a_joined_or_hidden_meeting_never_becomes_a_memo(launched):
    rid, doc = _app_doc()
    part = doc.partition("/")[2]
    other = meetings.create_meeting("00:00\n둘째\n", "통화", "audio")
    _set_meta(f"meetings/{other}", status="완료")
    joined = join.make([part, other], launch=False)
    _set_meta(f"meetings/{joined}", status="완료")

    def refuse(target, word):
        before = _docs()
        with pytest.raises(apprec.Refused) as e:
            recdoor.convert(f"meetings/{target}", "memo")
        assert e.value.code == 409 and word in e.value.message and _docs() == before

    refuse(part, "들어 있")             # 앱 경로는 화면 어댑터를 안 거친다
    refuse(joined, "되돌리기")          # 바꾸면 `handle_delete` 가 나뉜 원본까지 지운다
    code, obj = recdoor.Door.call("kind", {"id": rid, "kind": "memo"}, {}, "phone-1")     # 폰 앱이 보이는 글이다
    assert code == 409 and "들어 있" in obj["message"]
    join.undo(joined)
    refuse(joined, "되돌린")
    assert recdoor.convert(doc, "memo").startswith("memos/")      # 되돌린 나뉜 회의록은 보통 회의록이다

def test_convert_failed_run_is_allowed(monkeypatch):
    _rid, doc = _app_doc()
    _set_meta(doc, status="처리중", run={"label": "gone", "at": 1, "rc": 1})
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    new = recdoor.convert(doc, "memo")
    assert _docs() == [new] and new.startswith("memos/")


@pytest.mark.parametrize("kind, other", [("meeting", "memo"), ("memo", "meeting")])
def test_convert_after_the_session_died(monkeypatch, kind, other):
    """진짜 발사 함수가 적는 칸으로 가른다 — 도는 동안은 거절하고, 완료 없이 끝났으면 바꾼다."""
    _rid, doc = _app_doc(kind)
    _k, mod, mid = recdoor._split(doc)
    _set_meta(doc, status="처리중")
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: ("subexec-1-x", 0, ""))
    REAL_LAUNCH[mod.__name__](mid)
    live = {"subexec-1-x"}
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: live)
    _set_meta(doc, run=dict(_meta_of(doc)["run"], at=1))
    with pytest.raises(apprec.Refused):
        recdoor.convert(doc, other)
    live.clear()
    new = recdoor.convert(doc, other)
    assert _docs() == [new] and "run" not in _meta_of(new)


@pytest.mark.parametrize("kind, other", [("meeting", "memo"), ("memo", "meeting")])
@pytest.mark.parametrize("error, wait", [(OSError("없다"), False), (subprocess.TimeoutExpired("x", 20), True)])
@pytest.mark.parametrize("before", [None, {"label": "gone", "at": 1, "rc": 0}], ids=["처음", "재정리"])
def test_convert_after_the_launch_raised(monkeypatch, kind, other, error, wait, before):
    """못 띄운 것은 바로 바꾼다. 시한을 넘긴 것은 떴을 수도 있어 한동안 거절한다. 앞 회차의 이름이 남아 있어도 같다."""
    _rid, doc = _app_doc(kind)
    _k, mod, mid = recdoor._split(doc)
    _set_meta(doc, status="처리중", **({"run": before} if before else {}))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())

    def boom(*a, **kw):
        raise error
    monkeypatch.setattr(meetings.dispatch, "run_claude", boom)
    with pytest.raises(type(error)):
        REAL_LAUNCH[mod.__name__](mid)
    if wait:
        with pytest.raises(apprec.Refused):
            recdoor.convert(doc, other)
        os.utime(mod._meta_path(mid), (1, 1))
    assert [recdoor.convert(doc, other)] == _docs()


@pytest.mark.parametrize("live", [set(), None])
def test_convert_without_a_run_record_is_not_refused_forever(monkeypatch, live):
    _rid, doc = _app_doc("memo")
    _set_meta(doc, status="처리중")
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: live)
    path = memos._meta_path(doc.split("/")[1])
    os.utime(path, (time.time() - recdoor.RUN_LOST_S + 60,) * 2)
    with pytest.raises(apprec.Refused):
        recdoor.convert(doc, "meeting")
    os.utime(path, (time.time() - recdoor.RUN_LOST_S - 60,) * 2)
    assert [recdoor.convert(doc, "meeting")] == _docs()


@pytest.mark.parametrize("kind, other", [("meeting", "memo"), ("memo", "meeting")])
def test_convert_is_refused_while_a_rerun_is_starting(monkeypatch, kind, other):
    """재정리를 누르고 새 세션이 뜨는 몇 초 — 앞 회차의 이름이 메타에 남으면 「죽었다」로 읽혀 바꾸기가 통과하고, 뒤늦게 뜬 세션이
    지운 폴더에 쓴다."""
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    _rid, doc = _app_doc(kind)
    mod = memos if kind == "memo" else meetings
    _set_meta(doc, status="완료", run={"label": "앞 회차", "at": 1, "rc": 0})
    got = []

    def launch(mid):
        with pytest.raises(apprec.Refused) as e:
            recdoor.convert(doc, other)
        got.append((e.value.word, "run" in mod.load_meta(mid)))
    monkeypatch.setattr(mod, "launch", launch)
    assert mod.handle_rerun(doc.split("/")[1])[0] == 302
    assert got == [("busy", False)]
    _set_meta(doc, run={"label": "이번 회차", "at": 1, "rc": 0})      # 이번 세션이 정말 죽었으면 바꿀 수 있다
    monkeypatch.setattr(mod, "launch", lambda mid: None)
    assert recdoor.convert(doc, other).startswith("memos/" if other == "memo" else "meetings/")


def test_convert_long_session_is_still_refused(monkeypatch):
    """살아 있는 것이 보이면 아무리 오래됐어도 거절한다."""
    _rid, doc = _app_doc()
    _set_meta(doc, status="처리중", run={"label": "live", "at": 1, "rc": 0})
    os.utime(meetings._meta_path(doc.split("/")[1]), (1, 1))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"live"})
    with pytest.raises(apprec.Refused):
        recdoor.convert(doc, "memo")


def test_convert_create_failure_keeps_old(monkeypatch):
    rid, doc = _app_doc()

    def boom(*a, **k):
        raise OSError("자리가 없다")
    monkeypatch.setattr(memos, "create_memo", boom)
    with pytest.raises(OSError):
        recdoor.convert(doc, "memo")
    assert _docs() == [doc] and apprec.load(rid)["doc"] == doc


def test_convert_syncthing_doc(launched):
    mid = meetings.create_meeting("글", "회의", "audio", orig_name="음성 261222_101010.m4a", orig_encoding="utf-8",
                                  extra={"rec_size": len(AUDIO)})
    doc = f"meetings/{mid}"
    _set_meta(doc, status="완료")
    code, item = _call("kind", {"id": doc, "kind": "memo"})
    assert (code, item["kind"], item["state"]) == (200, "memo", "done")
    new = item["id"]
    assert new.startswith("memos/") and item["url"] == "/" + new and _docs() == [new] and launched == [new]
    assert (_meta_of(new)["rec_size"], _meta_of(new)["source"]) == (len(AUDIO), "audio")
    assert recdoor.find_doc("voice:261222_101010", len(AUDIO)) == new


def test_kind_on_a_finished_recording_converts():
    rid, doc = _app_doc()
    code, item = _call("kind", {"id": rid, "kind": "memo"})
    assert (code, item["id"], item["kind"], item["state"]) == (200, rid, "memo", "done")
    assert item["url"].startswith("/memos/") and _docs() == [item["url"][1:]]
    _set_meta(item["url"][1:], status="처리중")
    code, obj = _call("kind", {"id": rid, "kind": "meeting"})
    assert (code, obj["error"]) == (409, "busy")


def test_kind_pressed_twice_answers_the_present_state(monkeypatch):
    """둘째 요청이 녹음을 읽은 뒤에 첫째가 바꾸기를 마쳤다."""
    rid, doc = _app_doc()
    real, raced = recdoor._doc_exists, []

    def exists(d):
        out = real(d)
        if d == doc and not raced:
            raced.append(1)
            first = pool.submit(recdoor.convert, doc, "memo")
            with contextlib.suppress(TimeoutError):     # 둘째가 잠금을 쥐고 읽으면 첫째는 여기서 못 끝난다
                first.result(1)
        return out
    monkeypatch.setattr(recdoor, "_doc_exists", exists)
    with ThreadPoolExecutor(1) as pool:
        code, item = _call("kind", {"id": rid, "kind": "memo"})
    assert (code, item.get("kind"), item.get("state")) == (200, "memo", "done")
    assert _docs() == [item["url"][1:]] and _docs()[0].startswith("memos/")


def test_kind_on_a_converted_document_id_is_unknown():
    _rid, doc = _app_doc()
    assert _call("kind", {"id": doc, "kind": "memo"})[0] == 200
    code, obj = _call("kind", {"id": doc, "kind": "memo"})
    assert (code, obj["error"]) == (404, "rec")


# ── 전사 백업 글과 앱의 글 ───────────────────────────────────────────────────


def _upload(mod, name, text="백업 글"):
    return mod.handle_upload({"text": [text], "title": [os.path.splitext(name)[0]], "source": ["audio"],
                              "orig_name": [name]})


@pytest.mark.parametrize("mod", [meetings, memos])
@pytest.mark.parametrize("kind", ["meeting", "memo"])
def test_backup_text_joins_the_app_document(launched, mod, kind):
    _rid, doc = _app_doc(kind, src="voice", name="음성 261222_101010_회의.m4a")
    launched.clear()
    code, _html, loc = _upload(mod, "음성 261222_101010_회의_original.txt")
    assert (code, loc, _docs(), launched) == (302, f"/{doc}?dup=1", [doc], [])


def test_two_app_recordings_named_alike_stay_two():
    name = "음성 261222_101010_회의.m4a"
    _a, first = _app_doc(src="voice", name=name)
    _b, second = _app_doc(data=b"z" * 200000, src="voice", name=name)
    assert first != second and len(_docs()) == 2
    _upload(meetings, "음성 261222_101010_회의_original.txt")
    assert len(_docs()) == 2


def test_backup_text_does_not_swallow_a_generic_name():
    """녹음 시각이 없는 이름(공유받은 「회의.m4a」)은 같은 이름의 글을 올려도 따로 선다."""
    _app_doc(src="share", name="회의.m4a", at="")
    _upload(meetings, "회의.txt")
    assert len(_docs()) == 2


def test_upload_with_size_does_not_use_the_name():
    """수거기의 글은 시각과 크기로 이미 갈랐다 — 크기가 다른 녹음을 이름으로 합치지 않는다."""
    _app_doc(src="voice", name="음성 261222_101010_회의.m4a")
    meetings.handle_upload({"text": ["다른 소리"], "title": ["음성 261222_101010_회의"], "source": ["audio"],
                            "orig_name": ["음성 261222_101010_회의.m4a"], "rec_size": ["999999"]})
    assert len(_docs()) == 2


# ── 화면의 카드 ──────────────────────────────────────────────────────────────


def _no_tool(tool):
    open(os.path.join(tool, ".installing"), "w").close()


def _pair():
    import applink
    import tracker
    conn = tracker.connect()
    try:
        assert applink.link(conn, applink.new_code(), "시험 폰")
    finally:
        conn.close()


def test_card_absent_when_nothing_waits(tool):
    assert recdoor.card("tok") == ""
    _pair()
    assert recdoor.card("tok") == ""                # 도구가 있고 밀린 것이 없다
    _app_doc()
    assert recdoor.card("tok") == ""


def test_card_without_tool_needs_a_phone(tool):
    _no_tool(tool)
    assert recdoor.card("tok") == ""


def test_card_shows_install_command_without_tool(tool):
    _pair()
    _no_tool(tool)
    html = recdoor.card("tok")
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "spk-setup")
    assert 'id="rec"' in html and f'data-copy="{cmd}"' in html and f"<code>{cmd}</code>" in html
    assert "글로 바꾸는 도구가 이 PC 에 없다. 녹음은 받아 두었고, 깔면 밀린 것부터 글이 된다. 디스크 5GB 쯤 든다." in html
    assert "녹음 받기」가 꺼져" not in html


def test_install_command_names_the_root_of_a_named_instance(tool, monkeypatch, tmp_path):
    _pair()
    _no_tool(tool)
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "spk-setup")
    root = str(tmp_path / "내 벌")
    monkeypatch.setattr(recdoor.wdhome, "root", lambda: root)
    html = recdoor._install_note()
    said = f"WATCHDOG_HOME='{root}' {cmd}"
    assert f'data-copy="{ui.esc(said)}"' in html and f"<code>{ui.esc(said)}</code>" in html
    monkeypatch.setattr(recdoor.wdhome, "root", recdoor.wdhome.default_root)
    assert f'data-copy="{cmd}"' in recdoor._install_note()


def test_card_says_collection_is_off():
    _received()
    timers._write_off({recdoor.UNIT})
    html = recdoor.card("tok")
    assert "녹음 받기」가 꺼져 있다" in html and 'href="/batch"' in html and "글로 바꾸는 도구가" not in html


@pytest.mark.parametrize("fields, word", [
    ({"state": "receiving", "got": 12}, "받는 중 40%"),
    ({"state": "queued"}, "차례를 기다린다"),
    ({"state": "text"}, "글로 옮기는 중"),
    ({"state": "failed", "why": "repeat"}, "글로 못 옮겼다 — 5번 해도 안 됐다"),
    ({"state": "failed", "why": "empty"}, "글로 못 옮겼다 — 말소리가 없다"),
])
def test_card_row_words_and_buttons(fields, word):
    rid = _received()
    apprec.update(rid, **fields)
    html = recdoor.card("tok")
    assert "폰에서 받은 녹음" in html and "주간 회의" in html and f"회의록 · {word}" in html
    assert f'action="/meetings/rec/{rid}/delete"' in html and "return confirm(" in html
    assert (f'action="/meetings/rec/{rid}/again"' in html) == (fields["state"] == "failed")


def test_card_says_memo_and_hides_again_without_audio():
    rid = _received()
    apprec.update(rid, state="failed", why="empty", kind="memo")
    apprec.drop_audio(rid)
    html = recdoor.card("tok")
    assert "메모 · " in html and "/again" not in html


def test_titles_are_escaped():
    apprec.new(_body(title="<b>x</b>\"'"), "phone-1")
    apprec.new(_body(b"other", title="", name="<i>y.m4a"), "phone-1")
    html = recdoor.card("tok")
    assert "<b>x" not in html and "<i>y" not in html and "&lt;b&gt;x" in html and "&lt;i&gt;y" in html


def test_card_on_empty_list():
    _received()
    html = meetings.render_list_page("tok")
    assert 'id="rec"' in html and "아직 회의록이 없다" in html and "[data-copy]" in html


def test_card_stands_above_the_list():
    _app_doc(src="voice", name="음성.m4a", at="")
    apprec.new(_body(b"other"), "phone-1")
    html = meetings.render_list_page("tok")
    assert html.index('id="rec"') < html.index("data-wd-meets")


# ── 다시와 지우기 ────────────────────────────────────────────────────────────


def _inbox(rid):
    """수거기가 화자 식별용으로 이은 소리와 전사."""
    path = os.path.join(recdoor.inbox_dir(), apprec.inbox_name(apprec.load(rid)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    paths = [path, os.path.splitext(path)[0] + ".txt"]
    for p in paths:
        with open(p, "w") as f:
            f.write("소리")
    return paths


def test_again_requeues_a_failed_one(woken):
    rid = _received()
    woken.clear()
    assert recdoor.handle_again(rid) == (302, "", "/meetings#rec")
    assert woken == []                               # 실패가 아닌 것은 건드리지 않는다
    apprec.update(rid, state="failed", why="repeat", tries=5)
    assert recdoor.handle_again(rid) == (302, "", "/meetings#rec")
    rec = apprec.load(rid)
    assert (rec["state"], rec["why"], rec["tries"], woken) == ("queued", "", 0, [1])
    assert recdoor.handle_again("e" * 32)[0] == 404 and recdoor.handle_again("../x")[0] == 404


@pytest.mark.parametrize("state", ["receiving", "queued", "text", "failed"])
def test_delete_removes_recording_and_inbox_copy(state):
    rid = _received()
    paths = _inbox(rid)
    apprec.update(rid, state=state)
    assert recdoor.handle_delete(rid) == (302, "", "/meetings#rec")
    assert apprec.load(rid) is None and not any(os.path.exists(p) for p in paths)
    assert os.listdir(os.path.join(apprec.root(), rid)) == ["rec.json"]
    # 바깥에서는 없는 녹음이다 — 앱의 물음, 카드, 늦게 온 수거기의 글
    out = _state([rid], [{"src": "call", "at": "261222_101010"}])
    assert out["items"] == [{"id": rid, "state": "none"}] and out["keys"] == [None]
    assert recdoor.card("tok") == "" and _text(rid)[0] == 404 and _docs() == []
    assert recdoor.handle_delete(rid)[0] == 404 and recdoor.handle_again(rid)[0] == 404


def test_resend_after_delete(woken):
    rid = _received()
    recdoor.handle_delete(rid)
    woken.clear()
    code, item = _call("new", _body())
    assert (code, item["id"], item["state"], item["got"]) == (200, rid, "receiving", 0)
    assert _send(rid)[1]["state"] == "queued" and woken == [1]


def test_delete_keeps_a_finished_one():
    rid, doc = _app_doc()
    paths = _inbox(rid)
    assert recdoor.handle_delete(rid)[0] == 409
    assert apprec.load(rid)["doc"] == doc and all(os.path.exists(p) for p in paths)
    assert recdoor.handle_delete("e" * 32)[0] == 404 and recdoor.handle_delete("../x")[0] == 404


def test_again_and_delete_routes():
    import console
    for tail in ("again", "delete"):
        path = "/meetings/rec/" + "a" * 32 + "/" + tail
        assert console.POST_ROUTES.resolve("POST", path).label == "/meetings/rec/<id>/delete"
    assert console.POST_ROUTES.resolve("POST", "/meetings/20261222-101010/delete").label == "/meetings/<id>/rerun"


# ── `keys` 의 크기 ──────────────────────────────────────────────────────────


def test_keys_with_size_do_not_match_another_file_of_the_same_time():
    """통화 「2부」처럼 시각은 같고 크기가 다른 녹음은 같은 녹음이 아니다. 크기를 안 보내면 시각만 본다."""
    rid, doc = _app_doc(src="call", name="통화_261222_101010.m4a")
    key = {"src": "call", "at": "261222_101010"}
    other = len(AUDIO) + apprec.SIZE_SLACK_MIN + 1
    got = _state(keys=[dict(key, size=other), key, dict(key, size=other - 1)])["keys"]
    assert got[0] is None
    assert [g["id"] for g in got[1:]] == [rid, rid]
    assert got[1]["url"] == "/" + doc


def test_keys_with_size_pick_among_unfinished_and_syncthing_documents():
    rid = apprec.new(_body(), "phone-1")["id"]
    key = {"src": "call", "at": "261222_101010"}
    far = len(AUDIO) + apprec.SIZE_SLACK + 1
    assert _state(keys=[dict(key, size=far)])["keys"] == [None]
    assert _state(keys=[dict(key, size=len(AUDIO))])["keys"][0]["id"] == rid
    mid = meetings.create_meeting("글", "회의", "audio", orig_name="통화 261222_101010.m4a", extra={"rec_size": far})
    assert _state(keys=[dict(key, size=far)])["keys"][0]["id"] == f"meetings/{mid}"


@pytest.mark.parametrize("size", ["30", 1.5, True, None])
def test_keys_refuse_a_size_that_is_not_an_integer(size):
    code, obj = _call("state", {"keys": [{"src": "call", "at": "261222_101010", "size": size}]})
    assert (code, obj["error"]) == (400, "input")


def test_full_disk_mid_chunk_is_507_and_the_phone_resumes(monkeypatch):
    """조각을 쓰다 디스크가 차면 적어 둔 자리는 그대로라, 자리가 나면 같은 자리부터 이어 보낸다."""
    rid = _body()["sha256"][:32]
    _call("new", _body())
    assert _send(rid, AUDIO[:10])[1]["got"] == 10
    real = os.fsync

    def full(fd):                                # 조각은 파일에 썼고 기록을 남기기 직전에 자리가 다한 꼴
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError) as e:
        _send(rid, AUDIO[:20], off=10)
    assert appdoor.error_for(e.value)[0] == 507
    monkeypatch.setattr(os, "fsync", real)
    assert _state([rid])["items"][0]["got"] == 10
    code, item = _send(rid, off=10)
    assert code == 200 and item["got"] == len(AUDIO) and item["state"] == "queued"


# ── 바로 녹음(`quick`, 이슈 #20744) ─────────────────────────────────────────


def _qbody(data=AUDIO, **over):
    return _body(data, **dict({"kind": "quick", "src": "quick", "name": "quick.ogg", "title": ""}, **over))


def _quick(data=AUDIO, **over):
    rid = _qbody(data)["sha256"][:32]
    assert _call("new", _qbody(data, **over))[1]["state"] == "receiving"
    assert _send(rid, data)[1]["state"] == "queued"
    return rid


def _held(rid):
    folder = os.path.join(thoughts.QUICK_DIR, rid)
    return os.listdir(folder) if os.path.isdir(folder) else []


def test_quick_is_in_the_backup_folder_before_the_phone_hears_it_arrived():
    """폰은 다 받았다는 답을 듣고 제 파일을 지운다 — 그 전에 백업이 보는 자리에도 둔다."""
    rid = _qbody()["sha256"][:32]
    _call("new", _qbody())
    assert _send(rid, AUDIO[:3])[1]["state"] == "receiving" and _held(rid) == []
    assert _send(rid, AUDIO, off=3)[1]["state"] == "queued" and _held(rid) == ["audio.ogg"]
    assert thoughts.all_items() == []
    os.remove(os.path.join(thoughts.QUICK_DIR, rid, "audio.ogg"))       # 두기 전에 죽었다
    assert _call("new", _qbody())[1]["state"] == "queued" and _held(rid) == ["audio.ogg"]


def test_meeting_recording_is_not_put_in_the_quick_folder():
    rid = _body()["sha256"][:32]
    _call("new", _body())
    assert _send(rid)[1]["state"] == "queued"
    assert not os.path.exists(thoughts.QUICK_DIR)


@pytest.mark.parametrize("breaks", ["link", "folder"])
def test_quick_answer_is_the_same_when_the_sound_cannot_be_held(monkeypatch, breaks):
    plain = _quick(b"first")
    want = _call("new", _qbody(b"first"))[1]
    if breaks == "link":
        def no_link(*_a, **_k):
            raise OSError(errno.EXDEV, "x")
        monkeypatch.setattr(os, "link", no_link)
    else:
        monkeypatch.setattr(thoughts, "QUICK_DIR", os.path.join(apprec.root(), plain, "rec.json"))
    rid = _quick(b"other")
    assert _call("new", _qbody(b"other"))[1] == dict(want, id=rid, size=5, got=5)


@pytest.fixture
def no_make(monkeypatch):
    calls = []
    for mod, name in ((meetings, "create_meeting"), (memos, "create_memo")):
        monkeypatch.setattr(mod, name, lambda *a, **k: calls.append(1))
    return calls


def test_quick_text_goes_to_the_quick_folder(launched, no_make):
    rid = _quick()
    assert _state([rid])["items"][0] == {"id": rid, "state": "queued", "why": "", "got": len(AUDIO), "size": len(AUDIO),
                                         "kind": "quick", "url": "/thoughts"}
    assert _text(rid, "00:01\n생각 <b>") == (302, "", f"/thoughts#{rid}")
    assert _text(rid, "다른 글") == (302, "", f"/thoughts#{rid}")
    assert thoughts.read_text(rid) == "00:01\n생각 <b>"
    with open(thoughts.audio_file(rid), "rb") as f:
        assert f.read() == AUDIO
    rec = apprec.load(rid)
    assert (rec["state"], rec["kind"], rec["doc"]) == ("done", "quick", f"quick/{rid}")
    assert launched == [] and no_make == [] and _docs() == []
    apprec.drop_audio(rid)                                  # 수거기가 받은 자리의 소리를 지워도 옮긴 것은 남는다
    assert os.path.getsize(thoughts.audio_file(rid)) == len(AUDIO)


def test_quick_does_not_take_a_meeting_of_the_same_time(launched):
    mid = meetings.create_meeting("글", "통화", "phone", orig_name="통화 김_261222_101010.m4a")
    rid = _quick()
    assert _text(rid)[2] == f"/thoughts#{rid}" and _docs() == [f"meetings/{mid}"]


def test_quick_done_item_is_received(woken):
    rid = _quick()
    _text(rid)
    apprec.drop_audio(rid)
    want = {"id": rid, "state": "done", "why": "", "got": len(AUDIO), "size": len(AUDIO), "kind": "quick",
            "url": f"/thoughts#{rid}"}
    assert _call("new", _qbody()) == (200, want) and _state([rid])["items"] == [want]
    assert apprec.load(rid)["state"] == "done" and woken == [1]
    doc = _state([f"quick/{rid}", "quick/" + "a" * 33])["items"]
    assert (doc[0]["state"], doc[0]["kind"], doc[0]["url"]) == ("done", "quick", f"/thoughts#{rid}")
    assert doc[1] == {"id": "quick/" + "a" * 33, "state": "none"}
    assert _call("drop", {"id": f"quick/{rid}"})[1]["error"] == "late"


@pytest.mark.parametrize("state", ["queued", "text", "failed", "done"])
def test_deleted_quick_is_not_revived(state, woken):
    rid = _quick()
    paths = _inbox(rid)
    if state == "done":
        _text(rid)
    else:
        apprec.update(rid, state=state, why="repeat" if state == "failed" else "")
    assert thoughts.delete(rid, recdoor.inbox_dir()) is True
    woken.clear()
    code, item = _call("new", _qbody())
    assert (code, item) == (200, {"id": rid, "state": "done", "why": "", "got": len(AUDIO), "size": len(AUDIO),
                                  "kind": "quick", "url": "/thoughts"})
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid)) and thoughts.all_items() == []
    assert not any(os.path.exists(p) for p in paths) and os.listdir(os.path.join(apprec.root(), rid)) == ["rec.json"]
    assert _text(rid)[0] == 404 and thoughts.all_items() == [] and woken == []      # 옮기던 글이 늦게 와도 버린다
    assert _send(rid)[0] == 404


def test_deleted_meeting_is_still_received_again():
    rid = _received()
    recdoor.handle_delete(rid)
    assert _call("new", _body())[1]["state"] == "receiving"


@pytest.mark.parametrize("state", ["receiving", "queued", "text", "failed", "done"])
def test_quick_delete_button_goes_home_to_thoughts(state):
    rid = _quick()
    paths = _inbox(rid)
    if state == "done":
        _text(rid)
    else:
        apprec.update(rid, state=state, why="repeat" if state == "failed" else "")
    assert recdoor.handle_delete(rid) == (302, "", "/thoughts")
    assert apprec.load(rid) is None and thoughts.load_meta(rid) is None and not any(os.path.exists(p) for p in paths)
    assert recdoor.handle_delete(rid)[0] == 404


def test_quick_delete_button_finishes_a_half_deleted_one():
    """지운 표시만 적고 죽은 것과 백업에서 되살린 것도 목록에 서니 지워져야 한다."""
    rid = _quick()
    _text(rid)
    apprec.update(rid, state="deleted", doc="")
    assert recdoor.handle_delete(rid) == (302, "", "/thoughts") and thoughts.load_meta(rid) is None


def test_quick_again_button_goes_home_to_thoughts(woken):
    rid = _quick()
    apprec.update(rid, state="failed", why="repeat", tries=5)
    woken.clear()
    assert recdoor.handle_again(rid) == (302, "", "/thoughts") and woken == [1]
    assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("queued", 0)


def test_quick_cannot_change_kind():
    meeting = _received()
    assert _call("kind", {"id": meeting, "kind": "quick"})[0] == 400
    rid = _quick(b"quick" * 5)
    for _ in range(2):                                      # 글이 되기 전과 뒤
        code, obj = _call("kind", {"id": rid, "kind": "memo"})
        assert (code, obj["error"], obj["message"]) == (409, "busy", "바로 녹음한 것은 종류를 바꿀 수 없습니다")
        _text(rid)
    assert _call("kind", {"id": f"quick/{rid}", "kind": "meeting"})[1]["error"] == "busy"
    assert thoughts.load_meta(rid) and apprec.load(rid)["kind"] == "quick"


def test_quick_is_not_on_the_meetings_card():
    _quick()
    assert recdoor.card("tok") == ""
    _call("new", _body(b"meeting"))
    assert '<span class="mt-n">1</span>' in recdoor.card("tok")


def test_quick_without_its_sound_is_not_finished(capsys):
    """소리가 없으면 글만 남기지 않는다 — 수거기가 다시 올린다."""
    rid = _quick()
    os.remove(apprec.audio_path(apprec.load(rid)))
    assert _text(rid, "비밀 생각")[0] == 500 and "비밀" not in capsys.readouterr().err
    assert apprec.load(rid)["state"] == "queued" and thoughts.load_meta(rid) is None


# ── 사본 콘솔의 자리 ────────────────────────────────────────────────────────


_MAKE = """
import hashlib, os, sys
import apprec, recdoor, thoughts
def make(data, done):
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "q.ogg", "title": "",
                      "kind": "quick", "src": "quick", "at": "261226_143200"}, "p")["id"]
    apprec.part(rid, 0, data)
    os.makedirs(recdoor.inbox_dir(), exist_ok=True)
    with open(os.path.join(recdoor.inbox_dir(), apprec.inbox_name(apprec.load(rid))), "wb") as f:
        f.write(data)
    if done:
        assert recdoor.handle_text(rid, {"text": ["생각"]}, quick=True)[0] == 302
    return rid
"""
_COPY = _MAKE + """
assert apprec.all_recs() == [] and thoughts.all_items() == []
for rid in sys.argv[1:]:
    assert recdoor.handle_delete(rid)[0] == 404 and not thoughts.delete(rid, recdoor.inbox_dir())
for data, done in ((b"live-1", True), (b"live-2", False)):      # 운영과 같은 녹음이라 id 도 소리 이름도 같다
    rid = make(data, done)
    assert rid in sys.argv[1:] and recdoor.handle_delete(rid)[0] == 302
print(apprec.root(), recdoor.inbox_dir(), thoughts.QUICK_DIR)
"""


def test_a_copy_console_does_not_reach_the_live_recordings(tmp_path):
    """폴더 하나하나를 환경변수로 돌린 사본 콘솔(상태 뿌리는 운영 그대로)이 운영의 바로 녹음을 못 보고 못 지운다. 수거기도 같은
    자리를 본다."""
    top = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    live, copy = tmp_path / "home" / ".watchdog", tmp_path / "copy"

    def child(code, *args, path=(top, os.path.join(top, "plugins", "meetings")), **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "SPK_", "PYTEST_", "PYTHONPATH"))}
        env.update(HOME=str(tmp_path / "home"), PYTHONPATH=os.pathsep.join(path), PYTHONDONTWRITEBYTECODE="1",
                   WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"), WATCHDOG_SITE=str(tmp_path / "site.toml"), **extra)
        p = subprocess.run([sys.executable, "-c", code, *args], env=env, capture_output=True, text=True, timeout=120, cwd=tmp_path)
        assert p.returncode == 0, p.stderr[-3000:]
        return p.stdout.split()

    def files():
        return {str(p.relative_to(live)): p.read_bytes() for p in live.rglob("*") if p.is_file()}

    (tmp_path / "home").mkdir()
    rids = child(_MAKE + 'print(make(b"live-1", True), make(b"live-2", False))')
    before = files()
    assert {p.split(os.sep)[0] for p in before} >= {"app-rec", "quick", "spk-audio-inbox"}
    dirs = {"WATCHDOG_APP_REC_DIR": copy / "rec", "WATCHDOG_AUDIO_INBOX_DIR": copy / "inbox", "WATCHDOG_QUICK_DIR": copy / "quick"}
    extra = {k: str(v) for k, v in dirs.items()}
    want = [str(d) for d in dirs.values()]
    assert child(_COPY, *rids, **extra) == want and files() == before
    pytest.importorskip("numpy")                # 수거기 모듈이 싣는다
    code = "import apprec; from spk import audio_ingest as ai; print(apprec.root(), ai.INBOX_DIR, ai.QUICK_DIR, ai.audiofind.AUDIO_DIRS[1])"
    assert child(code, path=(os.path.join(top, "plugins", "meetings"),), **extra) == want + want[1:2]


# ── 아이디어를 회의록으로(이슈 #20742) ──────────────────────────────────────


def _again(data=AUDIO, **over):
    """폰이 아이디어로 보냈던 소리를 음성녹음으로 다시 보낸다."""
    return _body(data, **dict({"src": "voice", "name": "quick.ogg", "title": "바꾼 회의"}, **over))


def _done_idea(closed=True):
    rid = _quick()
    _text(rid, "생각")
    if closed:
        apprec.drop_audio(rid)          # 수거기가 뒷정리까지 했다 — 소리는 아이디어 폴더에만 있다
    return rid


def _sound(rid):
    with open(apprec.audio_path(apprec.load(rid)), "rb") as f:
        return f.read()


@pytest.mark.parametrize("closed", [True, False])
@pytest.mark.parametrize("kind, folder, page", [("meeting", "meetings", "/meetings#rec"),
                                                ("memo", "memos", "/meetings#rec")])
def test_done_idea_turns_into_the_kind_sent_again(woken, launched, closed, kind, folder, page):
    rid = _done_idea(closed)
    woken.clear()
    assert _call("new", _again(kind=kind)) == (200, {"id": rid, "state": "queued", "why": "", "got": len(AUDIO),
                                                     "size": len(AUDIO), "kind": kind, "url": page})
    rec = apprec.load(rid)
    assert (rec["src"], rec["title"], rec["at"], rec["name"]) == ("voice", "바꾼 회의", "261222_101010", "quick.ogg")
    assert (rec["tries"], rec["why"], rec["doc"]) == (0, "", "")
    assert _sound(rid) == AUDIO and woken == [1]
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid)) and thoughts.all_items() == []
    url = recdoor.handle_text(rid, {"text": ["00:01 화자1\n본문"]})[2]
    assert url.startswith(f"/{folder}/")
    meta = _meta_of(url.lstrip("/"))
    assert (meta["source"], meta["rec_at"], meta["src"]) == ("app", "261222_101010", "voice")
    [found] = _state(keys=[{"src": "voice", "at": "261222_101010", "size": len(AUDIO)}])["keys"]
    assert (found["id"], found["state"], found["url"]) == (rid, "done", url)


def test_idea_still_arriving_turns_and_keeps_its_parts(woken):
    rid = _qbody()["sha256"][:32]
    _call("new", _qbody())
    _send(rid, AUDIO[:10])
    assert _call("new", _again())[1] == {"id": rid, "state": "receiving", "why": "", "got": 10, "size": len(AUDIO),
                                         "kind": "meeting", "url": "/meetings#rec"}
    assert woken == []
    assert _send(rid, off=10)[1]["state"] == "queued" and _sound(rid) == AUDIO and woken == [1]
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid))


@pytest.mark.parametrize("state, wakes", [("queued", []), ("text", [1]), ("failed", [1])])
def test_unfinished_idea_turns_and_starts_over(woken, state, wakes):
    rid = _quick()
    apprec.update(rid, state=state, tries=3, why="repeat" if state == "failed" else "")
    woken.clear()
    item = _call("new", _again())[1]
    assert (item["state"], item["kind"], item["got"]) == ("queued", "meeting", len(AUDIO))
    rec = apprec.load(rid)
    assert (rec["tries"], rec["why"], rec["src"]) == (0, "", "voice") and woken == wakes
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid))


def test_idea_text_arriving_late_is_refused_and_the_meeting_text_works(launched):
    rid = _quick()
    apprec.update(rid, state="text")
    _call("new", _again())
    assert recdoor.handle_text(rid, {"text": ["생각"]}, quick=True)[0] == 404
    rec = apprec.load(rid)
    assert (rec["state"], rec["kind"]) == ("queued", "meeting") and thoughts.all_items() == []
    assert recdoor.handle_text(rid, {"text": ["본문"]})[0] == 302 and apprec.load(rid)["state"] == "done"


def test_idea_turning_while_its_text_is_being_saved_is_refused(monkeypatch, launched, no_make):
    """주소와 종류를 한 번 본 뒤에 바뀌어도, 시각과 말한 사람이 빠진 글로 회의록을 만들지 않는다."""
    rid = _quick()
    apprec.update(rid, state="text")
    real = apprec.finish

    def turned_first(rid_, make):
        _call("new", _again())
        return real(rid_, make)

    monkeypatch.setattr(apprec, "finish", turned_first)
    assert recdoor.handle_text(rid, {"text": ["생각"]}, quick=True)[0] == 404
    rec = apprec.load(rid)
    assert (rec["state"], rec["kind"]) == ("queued", "meeting")
    assert no_make == [] and launched == [] and thoughts.load_meta(rid) is None


def test_stale_idea_record_does_not_put_the_sound_back():
    rid = _quick()
    stale = apprec.load(rid)
    _call("new", _again())
    assert thoughts.hold(stale) is False and _held(rid) == []


def test_idea_without_any_sound_is_received_from_the_start(woken):
    rid = _done_idea()
    os.remove(thoughts.audio_file(rid))
    woken.clear()
    item = _call("new", _again())[1]
    assert (item["state"], item["got"], item["kind"]) == ("receiving", 0, "meeting") and woken == []
    assert thoughts.load_meta(rid) is not None      # 폰이 여기서 그만두면 아이디어의 글이라도 남는다
    assert _send(rid)[1]["state"] == "queued" and _sound(rid) == AUDIO
    assert recdoor.handle_text(rid, {"text": ["00:01 화자1\n본문"]})[0] == 302
    assert apprec.load(rid)["doc"].startswith("meetings/")
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid))


def test_idea_folder_left_by_a_crash_is_removed_by_the_same_request(monkeypatch):
    rid = _done_idea()
    with monkeypatch.context() as m:
        def dies(_rid):
            raise OSError(errno.EIO, "x")
        m.setattr(thoughts, "remove", dies)
        with pytest.raises(OSError):
            _call("new", _again())
    assert apprec.load(rid)["kind"] == "meeting" and thoughts.load_meta(rid) is not None
    assert _call("new", _again())[1]["state"] == "queued"
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid)) and _sound(rid) == AUDIO


def test_deleted_idea_sent_as_a_meeting_is_a_new_recording():
    rid = _done_idea()
    assert thoughts.delete(rid, recdoor.inbox_dir()) is True
    item = _call("new", _again())[1]
    assert (item["state"], item["got"], item["kind"]) == ("receiving", 0, "meeting")
    assert _send(rid)[1]["state"] == "queued"


def test_turned_recording_does_not_go_back_to_an_idea():
    """폰이 첫 답을 못 들어 아이디어로 다시 보낸다."""
    rid = _done_idea()
    _call("new", _again())
    item = _call("new", _qbody())[1]
    assert (item["state"], item["kind"]) == ("queued", "meeting")
    assert apprec.load(rid)["src"] == "voice" and _held(rid) == []


def test_meeting_sent_again_as_a_memo_stays_a_meeting():
    rid = _received()
    before = apprec.load(rid)
    assert _call("new", _body(kind="memo", src="voice"))[1]["kind"] == "meeting"
    assert apprec.load(rid) == before and not os.path.exists(thoughts.QUICK_DIR)
