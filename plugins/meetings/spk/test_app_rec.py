"""수거기가 폰 앱의 녹음을 글로 바꾼다(이슈 #20594 판 3 Task 3).

콘솔 쪽은 대역이 아니라 진짜 처리 함수(`recdoor.handle_text`, 업로드 둘)를 부른다 — 갈아 끼우는 것은 `urlopen` 과
전사 엔진뿐이라, 두 프로세스가 주고받는 꼴이 어긋나면 여기서 진다. 상태 자리는 conftest 가 tmp 로 돌린다."""
import errno
import hashlib
import io
import os
import shutil
import stat
import subprocess
import sys
import types
import urllib.error
import urllib.parse

import pytest

import apprec
import join
import meetings
import memos
import recdoor
import spk.transcribe as tr
import thoughts
from spk import audio_ingest as ai

NOW = 1_790_000_000
DAY = 86400


@pytest.fixture
def env(tmp_path, monkeypatch):
    """콘솔 하나와 수거기 하나. `env.console` 을 바꾸면 콘솔이 달리 답하고, `env.hear` 를 바꾸면 전사가 달라진다."""
    e = types.SimpleNamespace(now=NOW, notes=[], heard=[], posts=[], launched=[], console=None,
                              hear=lambda name: f"{name} 본문", voice=tmp_path / "voice", call=tmp_path / "call")
    e.voice.mkdir()
    e.call.mkdir()
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(e.voice), str(e.call)])
    monkeypatch.setattr(ai.time, "time", lambda: e.now)
    monkeypatch.setattr(ai, "MEETINGS_DIR", meetings.MEETINGS_DIR)
    monkeypatch.setattr(ai, "MEMOS_DIR", memos.MEMOS_DIR)
    monkeypatch.setattr(ai, "QUICK_DIR", thoughts.QUICK_DIR)
    monkeypatch.setattr(ai, "_notify", e.notes.append)
    monkeypatch.setattr(meetings, "launch", lambda mid: e.launched.append(f"meetings/{mid}"))
    monkeypatch.setattr(memos, "launch", lambda mid: e.launched.append(f"memos/{mid}"))

    def transcribe(path, beat=None):
        assert os.path.dirname(path) == ai.INBOX_DIR and os.path.isfile(path)
        name = os.path.basename(path)
        e.heard.append(name)
        return e.hear(name)

    def urlopen(req, timeout=None):
        path = urllib.parse.urlparse(req.full_url).path
        e.posts.append(path)
        if e.console:
            e.console(req)
        form = urllib.parse.parse_qs(req.data.decode())
        if path.startswith("/meetings/rec/"):
            code, _body, loc = recdoor.handle_text(path.split("/")[3], form)
        elif path.startswith("/thoughts/"):
            code, _body, loc = recdoor.handle_text(path.split("/")[2], form, quick=True)
        else:
            code, _body, loc = {"/meetings/upload": meetings, "/memos/upload": memos}[path].handle_upload(form)
        if code != 302:
            raise refuse(req, code)
        resp = io.BytesIO(b"")
        resp.status, resp.url = 200, loc
        return resp

    monkeypatch.setattr(tr, "transcribe", transcribe)
    monkeypatch.setattr(ai.urllib.request, "urlopen", urlopen)
    return e


def refuse(req, code):
    return urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))


def answer(code):
    def console(req):
        raise refuse(req, code)
    return console


def send(data, name="회의.m4a", src="share", at="", kind="meeting", title="", now=NOW):
    """앱이 녹음 하나를 다 보냈다."""
    rec = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": name, "title": title,
                      "kind": kind, "src": src, "at": at}, "phone-1", now=now)
    return apprec.part(rec["id"], 0, data)["id"]


def drop_file(folder, name, data=b"x", age=600):
    p = folder / name
    p.write_bytes(data)
    os.utime(p, (NOW - age, NOW - age))
    return p


def docs():
    return [f"meetings/{m['id']}" for m in meetings.list_meetings()] + [f"memos/{m['id']}" for m in memos.list_memos()]


def log():
    with open(ai.LOG, encoding="utf-8") as f:
        return f.read()


def inbox():
    try:
        return sorted(os.listdir(ai.INBOX_DIR))
    except FileNotFoundError:
        return []


CALL = "통화 홍길동_261222_101010.m4a"             # 앱이 보내는 이름
HEARD = "통화 홍길동_261222_101010_{}.m4a"         # 수거기가 쓰는 이름 — 녹음의 id 가 붙는다
SYNC = "통화 홍길동_261222_101010_견적문의.m4a"      # 사람이 폰에서 이름을 붙인 Syncthing 사본
AT = "261222_101010"


# ── 한 건 ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("folders", ["비었다", "못 읽는다"])
def test_app_rec_without_folders_is_processed(env, monkeypatch, tmp_path, folders):
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [] if folders == "비었다" else [str(tmp_path / "없음")])
    rid = send(b"abc", title="주간 회의")
    ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["tries"], [rec["doc"]]) == ("done", 1, docs())
    meta = meetings.list_meetings()[0]
    assert (meta["title"], meta["source"], meta["orig_name"]) == ("주간 회의", "app", f"회의_{rid[:8]}.m4a")
    assert meetings.read_text(meta["id"], "raw.txt") == f"회의_{rid[:8]}.m4a 본문"
    assert env.launched == [rec["doc"]] and env.notes == []


def test_audio_leaves_app_rec_and_reaches_inbox(env):
    rid = send(b"sound", title="")
    ai.run()
    name = f"회의_{rid[:8]}.m4a"
    assert os.listdir(os.path.join(apprec.root(), rid)) == ["rec.json"]
    assert inbox() == [name, f"회의_{rid[:8]}.txt"]
    path = os.path.join(ai.INBOX_DIR, name)
    assert open(path, "rb").read() == b"sound"
    assert os.path.getmtime(path) == pytest.approx(os.path.getmtime(ai.LOG), abs=60)     # 보존 기간은 이은 때부터 센다
    assert ai.load_seen() == {f"회의_{rid[:8]}"}
    # 화자 식별이 회의록의 이름으로 그 소리를 찾는다
    meta = meetings.list_meetings()[0]
    assert meta["title"] == "회의"
    assert ai.audiofind.resolve_audio(meta["orig_name"], meta["title"], [ai.INBOX_DIR]) == path


def test_link_failure_copies(env, monkeypatch):
    def no_link(*a, **kw):
        raise OSError(18, "Invalid cross-device link")
    monkeypatch.setattr(ai.os, "link", no_link)
    rid = send(b"sound")
    ai.run()
    assert apprec.load(rid)["state"] == "done" and inbox() == [f"회의_{rid[:8]}.m4a", f"회의_{rid[:8]}.txt"]


def test_old_recording_from_app_is_not_skipped(env):
    rid = send(b"abc", name="음성 261112_090000.m4a", src="voice", at="261112_090000", now=NOW - 40 * DAY)
    audio = apprec.audio_path(apprec.load(rid))
    os.utime(audio, (NOW - 40 * DAY,) * 2)
    ai.run()
    ai.run()                    # 이은 소리를 다음 회차의 보존 정리가 곧바로 지우지 않는다
    assert apprec.load(rid)["state"] == "done" and len(docs()) == 1
    assert inbox() == [f"음성 261112_090000_{rid[:8]}.{e}" for e in ("m4a", "txt")]


def test_two_files_named_alike_make_two(env):
    a, b = send(b"first"), send(b"second!")
    timed = "회의_261222_090000.m4a"
    c, d = send(b"third!!!", name=timed), send(b"fourth!!!!", name=timed)
    ai.run()
    made = [apprec.load(r)["doc"] for r in (a, b, c, d)]
    assert len(set(made)) == 4 and sorted(made) == sorted(docs())


def test_kind_changed_while_transcribing(env):
    rid = send(b"abc")

    def hear(name):
        apprec.set_kind(rid, "memo")
        return "본문"
    env.hear = hear
    ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["kind"]) == ("done", "memo")
    assert docs() == [rec["doc"]] and rec["doc"].startswith("memos/")


# ── 차례 ─────────────────────────────────────────────────────────────────────


def test_shortest_first_across_both_sources(env):
    long, short = send(b"x" * 50, name="긴.m4a"), send(b"x" * 10, name="짧은.m4a")
    drop_file(env.voice, "음성 중간.m4a", b"x" * 30, age=600)
    drop_file(env.voice, "음성 더긴.m4a", b"x" * 80, age=6000)
    ai.run()
    assert env.heard == [f"짧은_{short[:8]}.m4a", "음성 중간.m4a", f"긴_{long[:8]}.m4a", "음성 더긴.m4a"]


def test_fewer_tries_come_before_shorter(env):
    drop_file(env.voice, "음성 짧지만실패.m4a", b"x")
    ai.bump_attempt("음성 짧지만실패.m4a")
    rid = send(b"x" * 50)
    ai.run()
    assert env.heard == [f"회의_{rid[:8]}.m4a", "음성 짧지만실패.m4a"]


def test_list_is_reread_after_each_item(env):
    first, long = send(b"x" * 10, name="첫.m4a"), send(b"x" * 90, name="긴.m4a")
    late = []

    def hear(name):
        if not late:
            late.append(send(b"x" * 20, name="늦은.m4a"))
            drop_file(env.voice, "음성 늦은.m4a", b"x" * 30)
        return "본문"
    env.hear = hear
    ai.run()
    assert env.heard == [f"첫_{first[:8]}.m4a", f"늦은_{late[0][:8]}.m4a", "음성 늦은.m4a", f"긴_{long[:8]}.m4a"]


def test_touched_item_is_not_picked_again_in_the_same_run(env):
    def boom(name):
        raise RuntimeError("엔진")
    env.hear = boom
    send(b"abc")
    drop_file(env.voice, "음성 회의.m4a")
    ai.run()
    assert len(env.heard) == 2


def test_no_new_pick_after_an_hour(env):
    send(b"x" * 10)
    second = send(b"x" * 20)

    def hear(name):
        env.now += ai.PICK_FOR + 1
        return "본문"
    env.hear = hear
    ai.run()
    assert len(env.heard) == 1 and apprec.load(second)["state"] == "queued"
    ai.run()                                        # 다음 주기가 잇는다
    assert apprec.load(second)["state"] == "done"


# ── 두 길 ────────────────────────────────────────────────────────────────────


def test_same_call_from_both_paths_makes_one_app_first(env):
    rid = send(b"x" * 90, name=CALL, src="call", at=AT)
    src = drop_file(env.call, SYNC)                 # 더 짧지만 앱 것을 기다린다
    waited = []

    def hear(name):
        waited.append(src.exists())
        return "본문"
    env.hear = hear
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])] and docs() == [apprec.load(rid)["doc"]]
    assert waited == [True] and [p.name for p in env.call.iterdir()] == [SYNC.replace(".m4a", " ✅.m4a")]
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])]


def test_same_call_from_both_paths_makes_one_syncthing_first(env):
    drop_file(env.call, SYNC)
    rids = []

    def hear(name):         # 전사가 도는 사이에 앱 것이 들어온다
        rids.append(send(b"x" * 90, name=CALL, src="call", at=AT, kind="memo"))
        return "본문"
    env.hear = hear
    ai.run()
    rec = apprec.load(rids[0])
    assert env.heard == [SYNC] and docs() == [rec["doc"]]
    assert (rec["state"], rec["kind"]) == ("done", "meeting")       # 종류는 있는 글의 것이다
    assert apprec.audio_path(rec) is None
    assert env.launched == [rec["doc"]]


def test_renamed_call_is_still_the_same_recording(env):
    """폰에서 통째로 이름을 바꾼 통화 — 「통화」로 시작하지 않아도 한 건이다."""
    renamed = "견적_20261222_101010_문의.m4a"
    drop_file(env.voice, renamed)
    ai.run()
    rid = send(b"abc", name=CALL, src="call", at=AT)
    ai.run()
    assert env.heard == [renamed] and [apprec.load(rid)["doc"]] == docs()


def test_app_done_marks_syncthing_copy_with_the_same_name(env):
    """앱이 먼저 끝났고 이름까지 같은 사본이 뒤에 왔다 — 전사 없이 ✅ 가 붙는다."""
    rid = send(b"abc", name=SYNC, src="call", at=AT)
    ai.run()
    drop_file(env.call, SYNC)
    ai.run()
    assert [p.name for p in env.call.iterdir()] == [SYNC.replace(".m4a", " ✅.m4a")]
    assert len(env.heard) == 1 and len(docs()) == 1 and apprec.load(rid)["state"] == "done"


def test_waiting_for_app_logs_once(env):
    env.console = answer(404)
    rid = send(b"x" * 90, name=CALL, src="call", at=AT)
    drop_file(env.call, SYNC)
    for _ in range(3):
        ai.run()
    assert log().count(SYNC) == 1 and env.heard == [HEARD.format(rid[:8])]
    assert [p.name for p in env.call.iterdir()] == [SYNC] and ai.load_seen() == set()


def test_failing_mark_logs_once(env, monkeypatch):
    rid = send(b"abc", name=CALL, src="call", at=AT)
    ai.run()
    monkeypatch.setattr(ai, "mark_done", lambda *a: False)
    drop_file(env.call, SYNC)
    for _ in range(3):
        ai.run()
    assert log().count(SYNC) == 1 and env.heard == [HEARD.format(rid[:8])] and apprec.load(rid)["state"] == "done"


def test_deleted_document_is_not_revived_by_syncthing(env):
    rid = send(b"abc", name=CALL, src="call", at=AT)
    ai.run()
    meetings.handle_delete(meetings.list_meetings()[0]["id"])
    drop_file(env.call, SYNC)
    ai.run()
    ai.run()
    assert docs() == [] and env.heard == [HEARD.format(rid[:8])]
    assert names(env.call) == [SYNC] and log().count(SYNC) == 1       # ✅ 가 붙으면 보존 정리가 폰의 원본까지 지운다
    after_recording(env, 60)
    ai.run()
    assert names(env.call) == [SYNC]


def test_failed_app_recording_does_not_block_syncthing(env):
    rid = send(b"abc", name=CALL, src="call", at=AT)
    apprec.update(rid, state="failed", why="repeat", tries=5)
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [SYNC] and len(docs()) == 1


def test_stuck_app_part_stops_blocking_after_a_day(env):
    data = b"x" * 90
    rec = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": 90, "name": CALL, "title": "", "kind": "meeting",
                      "src": "call", "at": AT}, "phone-1")
    apprec.part(rec["id"], 0, data[:10])
    src = drop_file(env.call, SYNC)
    env.now += DAY - 60
    ai.run()
    assert env.heard == []
    env.now += 120
    ai.run()
    assert env.heard == [SYNC] and not src.exists()
    # 그 뒤에 나머지가 오면 있는 회의록을 가리킨다
    apprec.part(rec["id"], 10, data[10:])
    ai.run()
    assert env.heard == [SYNC] and [apprec.load(rec["id"])["doc"]] == docs()


@pytest.mark.parametrize("together", [True, False], ids=["한 회차", "두 회차"])
@pytest.mark.parametrize("first, second", [
    (("voice", "음성 261222_101010_본부회의.m4a"), ("voice", "음성 261222_101010_본부회의_2부.m4a")),
    (("call", "통화 장도윤_261222_101010_견적.m4a"), ("voice", "음성 261222_101010_현장메모건.m4a"))])
def test_syncthing_recordings_sharing_a_time_make_two(env, first, second, together):
    """앱과 무관한 녹음 둘 — 이름 속 시각이 같다고 하나를 전사 없이 닫으면 보존 정리가 폰의 원본까지 지운다."""
    drop_file(getattr(env, first[0]), first[1], b"x")
    if not together:
        ai.run()
    drop_file(getattr(env, second[0]), second[1], b"xx")
    ai.run()
    assert env.heard == [first[1], second[1]] and len(docs()) == 2


def test_app_document_absorbs_the_copy_after_its_recording_is_pruned(env):
    """앱 녹음의 폴더는 90일 뒤 지워진다 — 그 뒤에도 앱이 만든 글이 같은 녹음의 사본을 막는다."""
    rid = send(b"abc", name=CALL, src="call", at=AT)
    ai.run()
    shutil.rmtree(os.path.join(apprec.root(), rid))
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])] and len(docs()) == 1
    assert [p.name for p in env.call.iterdir()] == [SYNC.replace(".m4a", " ✅.m4a")]


PART2 = "통화 홍길동_261222_101010_2부.m4a"         # 폰에서 잘라 따로 둔 것 — 시각은 같고 크기가 다르다
FAR = apprec.SIZE_SLACK + 100


@pytest.mark.parametrize("app, part", [(FAR, 1), (1, FAR + 1)], ids=["2부가 짧다", "2부가 길다"])
@pytest.mark.parametrize("when", ["함께", "끝난 뒤", "앱 폴더가 지워진 뒤"])
def test_same_time_but_another_size_makes_two(env, app, part, when):
    rid = send(b"x" * app, name=CALL, src="call", at=AT)
    if when != "함께":
        ai.run()
    if when == "앱 폴더가 지워진 뒤":
        shutil.rmtree(os.path.join(apprec.root(), rid))
    drop_file(env.call, PART2, b"y" * part)
    ai.run()
    assert sorted(env.heard) == sorted([HEARD.format(rid[:8]), PART2]) and len(docs()) == 2
    ai.run()
    assert len(env.heard) == 2 and [p.name for p in env.call.iterdir()] == [PART2.replace(".m4a", " ✅.m4a")]


def written(rids):
    """녹음마다 자기 글과 자기 전사를 얻었나 — 소리는 자기 글이 선 뒤에만 `app-rec` 를 떠난다."""
    recs = [apprec.load(r) for r in rids]
    for rec in recs:
        folder, mid = rec["doc"].split("/")
        name = apprec.inbox_name(rec)
        raw = {"meetings": meetings, "memos": memos}[folder].read_text(mid, "raw.txt")
        if (rec["state"], raw) != ("done", f"{name} 본문") or apprec.audio_path(rec) or name not in inbox():
            return False
    return len({r["doc"] for r in recs}) == len(recs)


@pytest.mark.parametrize("second", [PART2, CALL], ids=["다른 이름", "같은 이름"])
@pytest.mark.parametrize("together", [True, False], ids=["함께", "뒤에"])
def test_original_and_part_both_from_the_app_make_two(env, second, together):
    """앱이 원본과 「2부」를 다 보냈다. 하나를 다른 하나의 글로 닫으면 소리가 지워지고, 그 Syncthing 사본까지 ✅ 로 닫혀 폰에서 사라진다."""
    a = send(b"x" * FAR, name=CALL, src="call", at=AT)
    if not together:
        ai.run()
    b = send(b"y", name=second, src="call", at=AT)
    ai.run()
    assert written([a, b]) and len(docs()) == 2
    drop_file(env.call, SYNC, b"x" * FAR)
    drop_file(env.call, PART2, b"y")
    ai.run()
    assert len(env.heard) == 2 and all("✅" in p.name for p in env.call.iterdir())


@pytest.mark.parametrize("name", [CALL, SYNC], ids=["앱의 이름", "2부와 같은 이름"])
def test_part_from_syncthing_first_then_the_original_from_the_app(env, name):
    part = PART2 if name == CALL else SYNC
    drop_file(env.call, part, b"y")
    ai.run()
    assert meetings.list_meetings()[0]["rec_size"] == 1 and meetings.list_meetings()[0]["source"] == "audio"
    rid = send(b"x" * FAR, name=name, src="call", at=AT)
    ai.run()
    assert written([rid]) and len(docs()) == 2


@pytest.mark.parametrize("state", ["receiving", "queued"])
def test_part_does_not_wait_for_the_app_recording(env, state):
    data = b"x" * FAR
    if state == "queued":
        env.console = lambda req: answer(404)(req) if "/rec/" in req.full_url else None
        send(data, name=CALL, src="call", at=AT)
    else:
        apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": FAR, "name": CALL, "title": "", "kind": "meeting",
                    "src": "call", "at": AT}, "phone-1")
    drop_file(env.call, PART2, b"y")
    drop_file(env.call, SYNC, data)
    ai.run()
    assert PART2 in env.heard and SYNC not in env.heard and len(docs()) == 1


def test_old_syncthing_document_without_a_size_still_answers(env):
    mid = meetings.create_meeting("글", "통화", "audio", orig_name=SYNC)
    rid = send(b"x" * FAR, name=CALL, src="call", at=AT)
    ai.run()
    assert apprec.load(rid)["doc"] == f"meetings/{mid}" and env.heard == [] and len(docs()) == 1


@pytest.mark.parametrize("when", ["함께", "끝난 뒤", "앱 폴더가 지워진 뒤"])
def test_renaming_may_change_a_few_hundred_bytes(env, when):
    rid = send(b"x" * 1000, name=CALL, src="call", at=AT)
    if when != "함께":
        ai.run()
    if when == "앱 폴더가 지워진 뒤":
        shutil.rmtree(os.path.join(apprec.root(), rid))
    drop_file(env.call, SYNC, b"x" * 1400)
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])] and len(docs()) == 1
    assert [p.name for p in env.call.iterdir()] == [SYNC.replace(".m4a", " ✅.m4a")]


def test_already_written_part_is_not_heard_again_after_the_app_finishes(env):
    """2부가 먼저 글이 됐고 ✅ 를 못 붙였다. 뒤에 끝난 앱 녹음과 시각만 같다고 처리 이력에서 빼면 다시 전사한다."""
    drop_file(env.call, PART2, b"y" * FAR)
    ai.mark_seen(PART2)
    rid = send(b"abc", name=CALL, src="call", at=AT)
    ai.run()
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])]


def test_document_without_a_size_absorbs_nothing(env):
    meetings.create_meeting("글", "통화", "app", orig_name=CALL, extra={"rec_at": AT})
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [SYNC] and len(docs()) == 2


@pytest.mark.parametrize("left, heard", [(ai.WAIT_SLACK + 60, []), (ai.WAIT_SLACK - 60, [SYNC])], ids=["멀다", "가깝다"])
def test_receiving_does_not_push_the_copy_past_the_age_limit(env, left, heard):
    """앱이 계속 받는 중이어도, 더 기다리면 소급 상한에 걸릴 사본은 이쪽이 만든다. 나중에 다 온 앱 것은 그 글을 가리킨다."""
    data = b"x" * 90
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": 90, "name": CALL, "title": "", "kind": "meeting",
                      "src": "call", "at": AT}, "phone-1")["id"]
    apprec.part(rid, 0, data[:10])
    drop_file(env.call, SYNC, age=ai.MAX_AGE - left)
    ai.run()
    assert env.heard == heard
    apprec.part(rid, 10, data[10:])
    ai.run()
    assert len(env.heard) == 1 and docs() == [apprec.load(rid)["doc"]]


def test_share_with_a_timestamp_blocks_nothing(env):
    """공유받은 녹음은 이름에 시각이 있어도 다른 녹음이다 — 그 글도 Syncthing 사본을 막지 않는다."""
    shared = send(b"abc", name=SYNC)
    ai.run()
    drop_file(env.call, SYNC)
    ai.run()
    assert len(docs()) == 2 and env.heard == [apprec.inbox_name(apprec.load(shared)), SYNC]


# ── 실패와 죽음 ──────────────────────────────────────────────────────────────


def test_five_failures_stop_and_notify_once(env):
    def boom(name):
        raise RuntimeError("엔진")
    env.hear = boom
    rid = send(b"abc")
    for n in range(1, 5):
        ai.run()
        assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("queued", n)
        assert inbox() == [] and env.notes == []
    for _ in range(3):
        ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["why"], rec["tries"]) == ("failed", "repeat", 5)
    assert len(env.heard) == 5 and len(env.notes) == 1 and "회의" in env.notes[0]
    assert apprec.audio_path(rec) and inbox() == [] and ai.load_seen() == set()
    env.hear = lambda name: "본문"                    # 다시 하라고 하면 처음부터 다시 한다
    apprec.restart(rid)
    ai.run()
    assert apprec.load(rid)["state"] == "done"


def test_killed_midway_is_picked_again(env):
    """`text` 로 남은 것 — 수거기가 통째로 죽었다. 다섯 번 죽으면 멈춘다."""
    def killed(name):
        raise KeyboardInterrupt
    env.hear = killed
    rid = send(b"abc")
    for n in range(1, 6):
        with pytest.raises(KeyboardInterrupt):
            ai.run()
        assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("text", n)
        if n == 1:
            assert inbox() == [f"회의_{rid[:8]}.m4a"]
    ai.run()
    ai.run()
    assert (apprec.load(rid)["state"], apprec.load(rid)["why"]) == ("failed", "repeat")
    assert len(env.heard) == 5 and len(env.notes) == 1 and inbox() == []


def test_killed_once_then_finishes(env):
    rid = send(b"abc")
    apprec.update(rid, state="text", tries=1)
    ai.run()
    assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("done", 2)


@pytest.mark.parametrize("console", [answer(404), answer(403), answer(413), answer(502),
                                     lambda req: (_ for _ in ()).throw(urllib.error.URLError("refused")),
                                     lambda req: (_ for _ in ()).throw(TimeoutError())],
                         ids=["404", "403", "413", "502", "연결 거절", "시간 초과"])
def test_console_away_keeps_tries_and_transcript(env, console):
    """옛 콘솔에는 주소가 없다(64KB 넘는 글에는 413 을 준다) — 몇 시간이 이어져도 시도 수와 전사가 남는다."""
    env.console = console
    rid = send(b"abc")
    for _ in range(8):
        ai.run()
        assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("queued", 0)
    assert len(env.heard) == 1 and env.notes == [] and log().count("콘솔") == 1
    drop_file(env.voice, "음성 회의.m4a")
    env.console = lambda req: console(req) if "/rec/" in req.full_url else None
    ai.run()                                        # Syncthing 것은 그대로 올라간다
    assert len(docs()) == 1
    env.console = None
    ai.run()
    assert apprec.load(rid)["state"] == "done" and len(env.heard) == 2


def test_refusal_for_a_day_notifies_once_until_success(env):
    """토큰이 안 맞으면 시도 수가 안 늘어 멈추지도 않는다 — 알리지 않으면 아무도 모른다."""
    def hours(n):
        for _ in range(n):
            env.now += 3600
            ai.run()
    env.console = answer(403)
    rid = send(b"abc")
    ai.run()
    hours(23)
    assert env.notes == []
    hours(50)
    assert len(env.notes) == 1 and "403" in env.notes[0] and "회의" not in env.notes[0].replace("회의록", "")
    env.console = None
    ai.run()
    assert apprec.load(rid)["state"] == "done"
    env.console = answer(401)
    send(b"abcd")
    ai.run()
    hours(23)
    assert len(env.notes) == 1
    hours(3)
    assert len(env.notes) == 2


def test_other_answers_and_scattered_refusals_do_not_notify(env):
    env.console = answer(404)                   # 콘솔이 아직 옛 판이다
    rid = send(b"abc")
    for _ in range(50):
        env.now += 3600
        ai.run()
    for _ in range(4):                          # 며칠에 한 번 거절된 것은 하루 이어진 것이 아니다
        env.now += 3 * DAY
        env.console = answer(403)
        ai.run()
    assert env.notes == [] and apprec.load(rid)["state"] == "queued"


def test_refusal_does_not_notify_every_tick_when_state_cannot_be_kept(env, monkeypatch, tmp_path):
    monkeypatch.setattr(ai, "DIR_STATE_FILE", str(tmp_path / "없는 폴더" / "x.json"))
    env.console = answer(403)
    send(b"abc")
    for _ in range(30):
        env.now += 3600
        ai.run()
    assert env.notes == []


def test_unexpected_error_finishes_the_rest_then_exits_nonzero(env, monkeypatch):
    broken, fine = send(b"a", name="깨진.m4a"), send(b"abc", name="멀쩡.m4a")
    drop_file(env.voice, "음성 회의.m4a", b"x" * 9)
    real = apprec.update_if

    def update_if(rid, *a, **kw):
        if rid == broken:
            raise KeyError("x")
        return real(rid, *a, **kw)
    monkeypatch.setattr(apprec, "update_if", update_if)
    assert ai.run() == 1
    assert apprec.load(fine)["state"] == "done" and len(docs()) == 2
    monkeypatch.setattr(ai, "PICK_FOR", -1)
    monkeypatch.setattr(apprec, "update_if", real)
    assert ai.run() == 0                        # 남은 것이 있어도 예상한 끝이다


def test_expected_failures_exit_zero(env):
    env.console = answer(500)
    send(b"abc")
    drop_file(env.voice, "음성 회의.m4a")
    assert ai.run() == 0


@pytest.mark.parametrize("broken, rc", [(False, 0), (True, 1)])
def test_exit_code_reaches_the_unit(tmp_path, broken, rc):
    """유닛이 보는 것은 프로세스의 종료값이다."""
    (tmp_path / "rec").mkdir()
    if broken:
        (tmp_path / "app-rec").write_text("폴더가 아니다")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SPK_", "WATCHDOG_"))}
    env.update(WATCHDOG_HOME=str(tmp_path), SPK_REC_FOLDERS=str(tmp_path / "rec"), PYTHONPATH=".")
    r = subprocess.run([sys.executable, "-m", "spk.audio_ingest"], env=env, timeout=60, capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(ai.__file__))))
    assert r.returncode == rc, r.stderr


# ── 자유 제목 ────────────────────────────────────────────────────────────────


def test_app_title_is_not_a_key(env, tmp_path):
    """앱 녹음의 제목은 사람이 마음대로 적는다 — 다른 녹음의 파일 이름과 같아도 그 소리를 쓰거나 지우지 않는다."""
    rid = send(b"mine", title="주간회의")
    ai.run()
    own = os.path.join(ai.INBOX_DIR, apprec.inbox_name(apprec.load(rid)))
    other = os.path.join(ai.INBOX_DIR, "음성 주간회의.m4a")        # 아직 글이 못 된 남의 녹음
    with open(other, "wb") as f:
        f.write(b"other")
    meta = meetings.list_meetings()[0]
    names = ai.audiofind.match_names(meta)
    assert meta["title"] == "주간회의" and ai.audiofind.resolve_audio(*names, [ai.INBOX_DIR]) == own
    # 보존 기간이 지나면 자기 소리만 지운다
    index, known, _broken = ai.meeting_index(ai.MEETINGS_DIR)
    index = {k: [(mid, True, 0) for mid, _d, _t in rows] for k, rows in index.items()}
    gone = {p for p, _why in ai.plan_local_prune(index, known, set(), NOW, days=7)}
    assert own in gone and other not in gone
    os.remove(own)
    assert ai.audiofind.resolve_audio(*names, [ai.INBOX_DIR]) is None


def test_match_names_keeps_the_title_of_other_sources():
    assert ai.audiofind.match_names({"orig_name": "a.txt", "title": "회의", "source": "file"}) == ("a.txt", "회의")
    assert ai.audiofind.match_names({"orig_name": "a.m4a", "title": "회의", "source": "app"}) == ("a.m4a", "")
    assert ai.audiofind.match_names({}) == ("", "")


def test_console_refusing_the_text_counts(env):
    env.console = answer(500)
    rid = send(b"abc")
    for _ in range(6):
        ai.run()
    assert (apprec.load(rid)["state"], apprec.load(rid)["why"]) == ("failed", "repeat")
    assert len(env.heard) == 1 and len(env.notes) == 1


def test_answer_lost_after_the_document_is_made(env, monkeypatch):
    """콘솔은 다 했는데 답이 끊겼다 — 성공이다. 다시 올리지 않는다."""
    rid = send(b"abc")
    real = ai.urllib.request.urlopen

    def lost(req, timeout=None):
        real(req, timeout)
        raise TimeoutError
    monkeypatch.setattr(ai.urllib.request, "urlopen", lost)
    ai.run()
    ai.run()
    assert apprec.load(rid)["state"] == "done" and len(env.posts) == 1 and len(docs()) == 1
    assert apprec.audio_path(apprec.load(rid)) is None


def test_late_console_keeps_the_sound(env):
    """콘솔이 답은 못 했는데 뒤늦게 글을 만들었다 — inbox 의 소리가 남아 화자 식별이 찾는다. 시도 수를 되돌리는 쪽이
    콘솔이 적은 `done` 을 덮지도 않는다."""
    rid = send(b"abc")

    def late(req):
        raise TimeoutError
    env.console = late
    ai.run()
    recdoor.handle_text(rid, {"text": ["본문"]})
    ai.run()
    rec = apprec.load(rid)
    assert rec["state"] == "done" and apprec.audio_path(rec) is None and len(docs()) == 1
    assert inbox() == [f"회의_{rid[:8]}.m4a", f"회의_{rid[:8]}.txt"] and ai.load_seen() == {f"회의_{rid[:8]}"}


def test_killed_while_linking_leaves_no_sound_behind(env):
    os.makedirs(ai.INBOX_DIR)
    for name in (ai.AUDIO_TMP, ai.TEXT_TMP):
        with open(os.path.join(ai.INBOX_DIR, name), "w") as f:
            f.write("반쪽")
    ai.run()
    assert inbox() == []


def test_killed_after_done_is_tidied_next_time(env, monkeypatch):
    rid = send(b"abc")
    with monkeypatch.context() as m:
        def killed(rid):
            raise KeyboardInterrupt
        m.setattr(apprec, "drop_audio", killed)
        with pytest.raises(KeyboardInterrupt):
            ai.run()
    assert apprec.audio_path(apprec.load(rid))
    ai.run()
    assert apprec.audio_path(apprec.load(rid)) is None and ai.load_seen() == {f"회의_{rid[:8]}"}
    assert len(docs()) == 1 and len(env.heard) == 1


def test_console_killed_before_done_still_gets_its_session(env, monkeypatch):
    """콘솔이 글을 만들고 `done` 을 적기 전에 죽었다. 수거기가 그 글을 보고 혼자 마치면 정리 세션이 영영 안 뜬다."""
    rid = send(b"abc", name=CALL, src="call", at=AT)

    def died(req):
        text = urllib.parse.parse_qs(req.data.decode())["text"][0]
        meetings.create_meeting(text, "통화", "app", orig_name=apprec.inbox_name(apprec.load(rid)),
                                extra={"rec_at": AT, "rec_size": 3})
        raise ConnectionResetError
    env.console = died
    ai.run()
    assert apprec.load(rid)["state"] == "queued" and env.launched == []
    env.console = None
    ai.run()
    assert [apprec.load(rid)["doc"]] == docs() == env.launched and len(env.heard) == 1


def test_empty_speech(env):
    env.hear = lambda name: "  \n"
    rid = send(b"abc")
    ai.run()
    ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["why"]) == ("failed", "empty") and len(env.heard) == 1 and docs() == [] and env.posts == []
    assert inbox() == [] and apprec.audio_path(rec)
    env.now += 7 * DAY - 60
    ai.run()
    assert apprec.audio_path(rec)
    env.now += 120
    ai.run()
    assert apprec.audio_path(rec) is None and apprec.load(rid)["why"] == "empty"


def test_deleted_while_transcribing_leaves_nothing(env):
    rid = send(b"abc")

    def hear(name):
        delete(rid)
        return "본문"
    env.hear = hear
    ai.run()
    assert docs() == [] and inbox() == [] and ai.load_seen() == set()


# ── 사람이 지운 녹음 ─────────────────────────────────────────────────────────


def delete(rid):
    assert recdoor.handle_delete(rid)[0] == 302


def names(folder):
    return sorted(p.name for p in folder.iterdir())


@pytest.mark.parametrize("state", ["queued", "failed", "receiving"])
@pytest.mark.parametrize("copy", ["앞", "뒤"])
def test_deleted_recording_is_not_revived_by_syncthing(env, state, copy):
    """지운 녹음의 Syncthing 사본은 글이 되지 않는다. ✅ 도 안 붙는다 — 붙으면 보존 정리가 폰의 원본까지 지운다."""
    rid = send(b"abc", name=CALL, src="call", at=AT)
    apprec.update(rid, state=state)
    if copy == "앞":
        drop_file(env.call, SYNC)
    delete(rid)
    if copy == "뒤":
        ai.run()
        drop_file(env.call, SYNC)
    for _ in range(3):
        ai.run()
    assert (docs(), env.heard, env.posts, env.launched, inbox()) == ([], [], [], [], [])
    assert names(env.call) == [SYNC] and log().count(SYNC) == 1
    env.now += 30 * DAY                                 # 보존 정리도 폰의 원본을 안 건드린다
    ai.run()
    assert names(env.call) == [SYNC]


def test_deleted_while_transcribing_is_not_revived_by_syncthing(env):
    rid = send(b"abc", name=CALL, src="call", at=AT)
    drop_file(env.call, SYNC)

    def hear(name):
        delete(rid)
        return "본문"
    env.hear = hear
    ai.run()
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])] and docs() == [] and inbox() == [] and names(env.call) == [SYNC]


@pytest.mark.parametrize("text", ["본문", " "])
def test_deleted_while_the_syncthing_copy_is_transcribed(env, text):
    """앱 것이 실패해 Syncthing 쪽이 옮기는 사이에 지웠다."""
    rid = send(b"abc", name=CALL, src="call", at=AT)
    apprec.update(rid, state="failed", why="repeat", tries=5)
    drop_file(env.call, SYNC)

    def hear(name):
        delete(rid)
        return text
    env.hear = hear
    ai.run()
    ai.run()
    assert env.heard == [SYNC] and docs() == [] and inbox() == [] and env.notes == [] and names(env.call) == [SYNC]


def test_deleted_recording_does_not_take_another_size(env):
    rid = send(b"x" * FAR, name=CALL, src="call", at=AT)
    delete(rid)
    drop_file(env.call, PART2, b"y")
    drop_file(env.voice, "음성 261222_111111_다른 회의.m4a", b"x" * FAR)
    ai.run()
    assert len(docs()) == 2 and names(env.call) == [PART2.replace(".m4a", " ✅.m4a")]


def test_deleted_share_blocks_nothing(env):
    delete(send(b"abc", name=CALL, src="share"))
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [SYNC] and len(docs()) == 1


def test_resent_after_delete_starts_over(env):
    rid = send(b"abc", name=CALL, src="call", at=AT)
    delete(rid)
    assert send(b"abc", name=CALL, src="call", at=AT, kind="memo") == rid
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [HEARD.format(rid[:8])] and docs() == [apprec.load(rid)["doc"]]
    assert docs()[0].startswith("memos/") and names(env.call) == [SYNC.replace(".m4a", " ✅.m4a")]


@pytest.mark.parametrize("state, heard", [("queued", "app"), ("failed", "sync")])
def test_deleted_one_does_not_block_its_resent_twin(env, state, heard):
    """폰에서 이름을 바꿔 다시 보낸 것은 sha256 이 다르다 — 살아 있는 쪽이 이긴다."""
    delete(send(b"abc", name=CALL, src="call", at=AT))
    twin = send(b"abcd", name=CALL, src="call", at=AT)
    apprec.update(twin, state=state)
    drop_file(env.call, SYNC)
    ai.run()
    assert env.heard == [HEARD.format(twin[:8]) if heard == "app" else SYNC] and len(docs()) == 1


def test_deleted_marks_do_not_change_retention(env):
    """지운 표시는 보존 정리의 짝 판정에 들지 않고, 90일 뒤에 저도 지워진다."""
    kept = send(b"kept", name="다른 회의.m4a")
    ai.run()
    meetings._write_meta(meetings.list_meetings()[0]["id"], dict(meetings.list_meetings()[0], status="완료"))
    rid = send(b"abc", name=CALL, src="call", at=AT)
    delete(rid)
    before = ai._prune_context()
    ai.run()
    assert ai._prune_context() == before and inbox() == [f"다른 회의_{kept[:8]}.m4a", f"다른 회의_{kept[:8]}.txt"]
    folder = os.path.join(apprec.root(), rid)
    assert os.path.isdir(folder)
    env.now = apprec.time.time() + 91 * DAY
    ai.run()
    assert not os.path.isdir(folder)


# ── 폰 원본의 보존 ───────────────────────────────────────────────────────────
# mid 는 진짜 시계(`localtime`)로 서고 사본의 mtime 은 NOW 다 — 그래서 때는 글의 mid 나 사본의 mtime 에서 센다.

MARKED = SYNC.replace(".m4a", " ✅.m4a")


def after_recording(env, days):
    env.now = NOW - 600 + days * DAY


def after_upload(env, days):
    """마지막에 올라온 글에서 `days` 일 뒤."""
    env.now = max(ai.upload_time(d.split("/")[1]) for d in docs()) + days * DAY


def set_status(doc, status="완료"):
    folder, mid = doc.split("/")
    mod = {"meetings": meetings, "memos": memos}[folder]
    mod._write_meta(mid, dict(mod.load_meta(mid), status=status))


def app_then_copy(env, kind="meeting", keep_rec=True):
    """앱이 먼저 글을 만들고 같은 녹음의 Syncthing 사본이 뒤에 와 ✅ 로 닫혔다 → 앱 녹음의 id."""
    meetings.create_meeting("글", "다른 회의", "paste")          # 회의가 0건이면 짝 없는 파일 정리가 통째로 멎는다
    rid = send(b"abc", name=CALL, src="call", at=AT, kind=kind)
    ai.run()
    if not keep_rec:
        shutil.rmtree(os.path.join(apprec.root(), rid))
    drop_file(env.call, SYNC)
    ai.run()
    assert names(env.call) == [MARKED]
    return rid


def app_doc():
    return next(d for d in docs() if "다른" not in d)


@pytest.mark.parametrize("keep_rec", [True, False], ids=["rec 있음", "rec 지워짐"])
def test_phone_original_waits_for_the_app_meeting(env, keep_rec):
    """앱이 만든 회의록의 `orig_name` 에는 id 가 붙어 사본과 이름으로는 짝이 안 맺힌다. 그래도 완료되고 기간이 지나야 지운다."""
    app_then_copy(env, keep_rec=keep_rec)
    after_upload(env, 60)
    ai.run()
    assert names(env.call) == [MARKED]
    set_status(app_doc())
    after_upload(env, 6.9)
    ai.run()
    assert names(env.call) == [MARKED]
    after_upload(env, 7)
    ai.run()
    assert names(env.call) == [] and "완료·업로드 7일 경과" in log()


def test_phone_original_of_an_app_memo_goes_on_time(env):
    app_then_copy(env, kind="memo")
    after_recording(env, 8.9)
    ai.run()
    assert names(env.call) == [MARKED]
    after_recording(env, 9.1)
    ai.run()
    assert names(env.call) == []


def test_phone_original_follows_a_converted_document(env):
    """회의록 → 메모 → 회의록. 새로 선 회의록은 다시 완료를 기다린다."""
    app_then_copy(env)
    set_status(app_doc())
    memo = recdoor.convert(app_doc(), "memo")
    set_status(memo)
    recdoor.convert(memo, "meeting")
    after_upload(env, 60)
    ai.run()
    assert names(env.call) == [MARKED]
    set_status(app_doc())
    ai.run()
    assert names(env.call) == []


def test_phone_original_of_a_meeting_turned_memo_goes_on_time(env):
    app_then_copy(env)
    set_status(app_doc())
    recdoor.convert(app_doc(), "memo")
    after_recording(env, 9.1)
    ai.run()
    assert names(env.call) == []


def test_phone_original_goes_when_the_document_is_deleted_after_the_mark(env):
    """✅ 가 붙은 뒤에 지운 회의 — Syncthing 만 쓸 때와 같이 기간이 지나면 간다. 늘 남기면 폰에 쌓인다."""
    app_then_copy(env)
    meetings.handle_delete(app_doc().split("/")[1])
    after_recording(env, 9.1)
    ai.run()
    assert names(env.call) == []


def test_phone_original_ignores_an_app_document_of_another_size(env):
    """「2부」의 글을 지웠다. 시각만 같은 앱 회의록이 처리중이어도 2부의 사본은 제 차례에 간다."""
    drop_file(env.call, PART2, b"y")
    ai.run()
    meetings.handle_delete(docs()[0].split("/")[1])
    send(b"x" * FAR, name=CALL, src="call", at=AT)
    ai.run()
    assert len(docs()) == 1 and names(env.call) == [PART2.replace(".m4a", " ✅.m4a")]
    after_upload(env, 60)
    ai.run()
    assert names(env.call) == []


def old_document(env, status="완료"):
    """크기가 안 적히던 때의 Syncthing 회의록 하나 — 완료되고 오래됐다."""
    drop_file(env.call, SYNC, b"x" * FAR)
    ai.run()
    doc = docs()[0]
    folder, mid = doc.split("/")
    meta = dict(meetings.load_meta(mid), status=status)
    meta.pop("rec_size", None)
    meetings._write_meta(mid, meta)
    os.remove(os.path.join(env.call, MARKED))
    return doc


def test_an_old_document_without_a_size_never_hurries_another_original(env):
    """오래전에 완료된 회의록과 시각만 같은 「2부」를 메모로 만들었다. 그 회의록이 아니라 제 차례(녹음 9일)를 따른다."""
    old_document(env)
    after_upload(env, 60)
    part = SYNC.replace("견적문의", "2부 메모")
    marked = part.replace(".m4a", " ✅.m4a")
    start = env.now
    os.utime(drop_file(env.voice, part, b"y"), (start - 600, start - 600))
    ai.run()
    ai.run()
    assert names(env.voice) == [marked] and [d.split("/")[0] for d in docs()] == ["meetings", "memos"]
    env.now = start - 600 + 8.9 * DAY
    ai.run()
    assert names(env.voice) == [marked]
    env.now = start - 600 + 9.1 * DAY
    ai.run()
    assert names(env.voice) == []


def test_an_old_document_without_a_size_does_not_open_a_closed_prune(env):
    """2부의 회의록 메타가 깨졌다 — 짝 없는 정리가 꺼진 동안은 시각이 같은 옛 완료 글이 있어도 폰 원본을 남긴다."""
    old = old_document(env)
    drop_file(env.call, PART2, b"y")
    ai.run()
    mid = next(d for d in docs() if d != old).split("/")[1]
    after_upload(env, 60)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "meta.json"), "w") as f:
        f.write("{")
    ai.run()
    assert names(env.call) == [PART2.replace(".m4a", " ✅.m4a")]


def test_phone_original_waits_for_the_document_the_app_recording_points_at(env):
    """앱 녹음이 Syncthing 이 만든 회의록으로 닫혔고, 폰에서 이름을 바꾼 사본이 앱 녹음을 보고 ✅ 로 닫혔다. 사본과 그 회의록은
    이름도 크기도 바로는 안 맞는다(이름을 바꿀 때마다 속의 제목 칸이 자란다)."""
    env.now = ai.time.mktime(ai.time.localtime())
    age = NOW - env.now + 600
    drop_file(env.call, SYNC, b"x" * 1000, age=age)
    ai.run()
    rid = send(b"x" * 1900, name=CALL, src="call", at=AT, now=env.now)
    ai.run()
    assert [apprec.load(rid)["doc"]] == docs()
    renamed = SYNC.replace("견적문의", "계약")
    drop_file(env.call, renamed, b"x" * 2800, age=age)
    ai.run()
    marked = sorted([MARKED, renamed.replace(".m4a", " ✅.m4a")])
    assert names(env.call) == marked and len(env.heard) == 1
    after_upload(env, 30)
    ai.run()
    assert names(env.call) == marked
    set_status(docs()[0])
    ai.run()
    assert names(env.call) == []


def test_phone_original_of_a_syncthing_meeting_still_waits(env):
    drop_file(env.call, SYNC)
    ai.run()
    after_upload(env, 60)
    ai.run()
    assert names(env.call) == [MARKED]
    set_status(docs()[0])
    ai.run()
    assert names(env.call) == []


# ── 디스크가 찼을 때 ─────────────────────────────────────────────────────────


def no_space(no=errno.ENOSPC):
    raise OSError(no, "No space left on device")


def wrapped():
    """도구가 디스크 오류를 제 예외로 싸서 올린다."""
    try:
        no_space()
    except OSError as e:
        raise RuntimeError("엔진") from e


@pytest.mark.parametrize("where", ["잇기", "할당량", "전사", "감싼 오류", "빈 자리", "콘솔"])
def test_full_disk_does_not_use_up_the_tries(env, monkeypatch, where):
    rid = send(b"abc")
    with monkeypatch.context() as m:
        if where in ("잇기", "할당량"):
            m.setattr(ai, "_app_link", lambda rec, name: no_space(errno.EDQUOT if where == "할당량" else errno.ENOSPC))
        elif where in ("전사", "감싼 오류"):
            m.setattr(env, "hear", lambda name: no_space() if where == "전사" else wrapped())
        elif where == "빈 자리":
            m.setattr(ai.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=1000))
        else:
            m.setattr(meetings, "_write_meta", lambda mid, meta: no_space())
        for _ in range(8):
            assert ai.run() == 0
            rec = apprec.load(rid)
            assert (rec["state"], rec["tries"]) == ("queued", 0) and apprec.audio_path(rec)
        assert env.notes == [] and docs() == [] and log().count("디스크에 자리가 없어") + log().count("(507)") == 1
        assert env.heard == [] or where in ("전사", "감싼 오류", "콘솔")      # 자리가 없으면 몇 시간짜리 전사를 시작하지 않는다
        # 메타 없는 폴더가 남으면 보존 정리가 멎는다
        assert not os.path.isdir(meetings.MEETINGS_DIR) or [n for n in os.listdir(meetings.MEETINGS_DIR) if n[0] != "."] == []
    ai.run()                                        # 자리가 났다
    assert apprec.load(rid)["state"] == "done" and len(docs()) == 1


@pytest.mark.parametrize("no", [errno.EDQUOT, errno.ENOSPC])
def test_a_quota_that_disk_usage_cannot_see_is_probed_by_writing_before_the_transcription(env, monkeypatch, no):
    """할당량은 남은 자리(`disk_usage`)에 안 보인다 — 작은 파일을 정말 적어 보고 못 적으면 몇 시간짜리 전사를 시작하지 않는다."""
    rid = send(b"abc")
    real = ai.os.fsync
    with monkeypatch.context() as m:
        def full(fd):
            if os.readlink(f"/proc/self/fd/{fd}").endswith(ai.TEXT_TMP):
                raise OSError(no, "Disk quota exceeded")
            return real(fd)
        m.setattr(ai.os, "fsync", full)
        for _ in range(8):
            assert ai.run() == 0
        rec = apprec.load(rid)
        assert env.heard == [] and (rec["state"], rec["tries"]) == ("queued", 0) and apprec.audio_path(rec)
        assert inbox() == [] and env.notes == [] and log().count("디스크에 자리가 없어") == 1
    ai.run()                                        # 자리가 났다
    assert apprec.load(rid)["state"] == "done" and len(docs()) == 1 and ai.TEXT_TMP not in inbox()


@pytest.mark.parametrize("no", [errno.EIO, errno.EACCES, errno.EDQUOT])
def test_the_room_probe_leaves_no_file_behind_whatever_fails(env, monkeypatch, no):
    os.makedirs(ai.INBOX_DIR, exist_ok=True)

    def fail(_fd):
        raise OSError(no, "x")
    monkeypatch.setattr(ai.os, "fsync", fail)
    with pytest.raises(OSError):
        ai._probe_text_room()
    assert inbox() == []


def test_the_phone_original_is_not_pruned_while_the_app_sends_it(env, monkeypatch):
    """`prune_folder` 가 앱 녹음 목록을 넘긴다 — 받는 중인 녹음과 같은 ✅ 원본은 남는다."""
    seen = {}

    def plan(listing, index, meetings, texts, marked, now, **kw):
        seen.update(kw)
        return []
    monkeypatch.setattr(ai, "plan_phone_prune", plan)
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    apprec.new({"sha256": "a" * 64, "size": 3, "name": "음성 261101_095000.m4a", "title": "", "kind": "memo",
                "src": "voice", "at": "261101_095000"}, "phone-1", now=NOW)
    ai.prune_folder([], now=NOW)
    assert [(r["state"], r["at"]) for r in seen["recs"]] == [("receiving", "261101_095000")]


def test_half_copied_sound_is_removed_before_the_record_is_written(env, monkeypatch):
    """잇지 못해 복사하다 디스크가 찼다. 반쪽 사본을 먼저 치워야 시도 수를 되돌려 적을 자리가 난다."""
    def half(src, dst):
        with open(dst, "wb") as f:
            f.write(b"a")
        no_space()
    monkeypatch.setattr(ai.os, "link", lambda *a: no_space(18))
    monkeypatch.setattr(ai.shutil, "copyfile", half)
    rid = send(b"abc")
    real, left = apprec.update_if, []

    def update_if(rid, states, **fields):
        left.append(inbox())
        return real(rid, states, **fields)
    monkeypatch.setattr(apprec, "update_if", update_if)
    ai.run()
    assert left[-1] == [] and apprec.load(rid)["tries"] == 0


def test_broken_app_store_does_not_stop_syncthing(env, monkeypatch):
    def boom(**_kw):
        raise PermissionError("x")
    monkeypatch.setattr(apprec, "all_recs", boom)
    drop_file(env.voice, "음성 회의.m4a")
    ai.run()
    ai.run()
    assert len(docs()) == 1 and log().count("앱 녹음 자리") == 1


def test_no_app_recordings_make_no_folder(env):
    ai.run()
    assert not os.path.exists(apprec.root())


def test_old_done_recordings_are_pruned(env):
    rid = send(b"abc")
    ai.run()
    env.now += 91 * DAY
    ai.run()
    assert apprec.load(rid) is None


# ── 바로 녹음(이슈 #20744) ───────────────────────────────────────────────────


def quick(data=b"sound"):
    return send(data, name="바로.ogg", src="quick", kind="quick")


def test_quick_done_cleans_the_inbox_and_app_rec(env):
    rid = quick()
    ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["doc"]) == ("done", f"quick/{rid}") and ai._text_there(rec["doc"])
    assert inbox() == [] and apprec.audio_path(rec) is None and ai.load_seen() == set()
    assert thoughts.read_text(rid) == f"바로_{rid[:8]}.ogg 본문"
    with open(thoughts.audio_file(rid), "rb") as f:
        assert f.read() == b"sound"
    assert docs() == [] and env.launched == [] and env.notes == [] and "바로" not in log()


@pytest.mark.parametrize("state", ["queued", "text", "failed"])
def test_quick_already_waiting_is_put_in_the_backup_folder(env, state):
    """이 판보다 먼저 쌓였거나 답을 만들기 전에 죽은 것을 수거기가 줍는다. 목록에는 서지 않는다."""
    rid, meeting = quick(), send(b"abc")
    apprec.update(rid, state=state)
    ai.tidy_app(NOW)
    assert os.listdir(os.path.join(thoughts.QUICK_DIR, rid)) == ["audio.ogg"] and thoughts.all_items() == []
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, meeting))


def test_quick_held_then_written_leaves_one_sound(env):
    rid = quick()
    ai.tidy_app(NOW)
    ai.run()
    assert sorted(os.listdir(os.path.join(thoughts.QUICK_DIR, rid))) == ["audio.ogg", "meta.json", "text.txt"]
    assert os.listdir(os.path.join(apprec.root(), rid)) == ["rec.json"] and inbox() == []


def test_quick_text_has_no_clock_lines(env):
    """화면과 `bin/thoughts` 가 이 글을 그대로 보인다. 회의록은 시각 줄로 화자를 맞춘다."""
    env.hear = lambda name: "00:00\n약속은\n\n00:21\n10:30\n\n1:02:03\n3시 05:10 이다."
    mine, meeting = quick(), send(b"abc")
    ai.run()
    assert thoughts.read_text(mine) == "약속은\n10:30\n3시 05:10 이다."
    mid = apprec.load(meeting)["doc"].partition("/")[2]
    assert meetings.read_text(mid, "raw.txt").startswith("00:00\n약속은\n\n00:21\n10:30")


def test_each_kind_posts_to_its_own_address(env):
    mine, meeting, memo = quick(), send(b"abc"), send(b"abcd", kind="memo")
    ai.run()
    assert sorted(env.posts) == sorted([f"/thoughts/{mine}/text", f"/meetings/rec/{meeting}/text", f"/meetings/rec/{memo}/text"])


@pytest.mark.parametrize("code", [404, 413])
def test_quick_waits_for_a_console_that_does_not_know_the_address(env, code):
    """앞 판으로 되돌린 콘솔은 이 주소를 모른다 — 회의록을 만들지 않고, 세지 않고 기다린다."""
    rid = quick()
    env.console = answer(code)
    for _ in range(7):
        ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["tries"]) == ("queued", 0) and docs() == [] and len(env.heard) == 1
    env.console = None
    ai.run()
    assert apprec.load(rid)["state"] == "done" and thoughts.load_meta(rid)


def test_quick_empty_keeps_its_sound(env):
    env.hear = lambda name: " "
    mine, meeting = quick(), send(b"abc")
    ai.run()
    env.now += 365 * DAY
    ai.tidy_app(env.now)
    assert apprec.load(mine)["why"] == apprec.load(meeting)["why"] == "empty"
    assert apprec.audio_path(apprec.load(mine)) and apprec.audio_path(apprec.load(meeting)) is None


def test_quick_fails_five_times_without_a_push(env):
    def boom(name):
        raise RuntimeError(f"엔진 {name}")
    env.hear = boom
    rid = quick()
    for _ in range(7):
        ai.run()
    rec = apprec.load(rid)
    assert (rec["state"], rec["why"], rec["tries"]) == ("failed", "repeat", 5)
    assert env.notes == [] and log().count("번 실패 — 멈춤") == 1 and "바로" not in log()
    send(b"abc")                                    # 회의 녹음은 지금처럼 한 번 알린다
    for _ in range(7):
        ai.run()
    assert len(env.notes) == 1


def test_quick_deleted_while_transcribing_leaves_nothing(env):
    rid = quick()

    def hear(name):
        assert thoughts.delete(rid, ai.INBOX_DIR)
        return "본문"
    env.hear = hear
    ai.run()
    assert apprec.load(rid) is None and inbox() == [] and ai.load_seen() == set()
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, rid))


# ── 자리와 도구 ──────────────────────────────────────────────────────────────


def test_app_rec_root_follows_the_state_root(tmp_path):
    """이름 있는 벌이나 사본의 수거기는 제 뿌리의 녹음만 본다."""
    from spk.test_identify import _spk_child
    code = "import apprec; from spk import audio_ingest as ai; print(apprec.root(), ai.INBOX_DIR, ai.MEMOS_DIR)"
    root = str(tmp_path / "other")
    assert _spk_child(tmp_path, "", code, WATCHDOG_HOME=root).split() == [
        os.path.join(root, n) for n in ("app-rec", "spk-audio-inbox", "memos")]


# ── 하나로 받기(이슈 #20811) ─────────────────────────────────────────────────


def _pair():
    a = send(b"a" * 9, name="팀회의1_261229_130900.m4a", src="voice", at="261229_130900")
    b = send(b"b" * 9, name="팀회의2_261229_140300.m4a", src="voice", at="261229_140300", now=NOW + 1)
    return a, b, apprec.group([a, b])


def test_grouped_recordings_come_out_as_one_meeting(env):
    _pair()
    env.hear = lambda name: "00:00\n말\n47:00\n끝"
    ai.run()
    (shown,) = meetings.shown_meetings()
    assert shown["source"] == "join" and env.launched == [f"meetings/{shown['id']}"] and len(meetings.list_meetings()) == 3


def test_a_recording_given_up_by_the_ingester_ends_the_group_at_the_tick(env):
    a, b, gid = _pair()
    env.hear = lambda name: "  " if name.startswith("팀회의2") else "00:00\n말"
    ai.run()
    assert apprec.load(b)["state"] == "failed" and env.launched == [] and join.due(NOW) == [gid]
    join.settle(gid)
    assert env.launched == [apprec.load(a)["doc"]] and [r["why"] for r in join.leftover(apprec.load(a)["doc"][9:])] == ["empty"]


@pytest.mark.parametrize("broken", [False, True])
def test_a_long_transcription_counts_as_progress(env, monkeypatch, broken):
    rid = send(b"long")
    seen = []

    def transcribe(path, beat=None):
        env.now += 5 * 3600
        with monkeypatch.context() as m:
            if broken:
                m.setattr(apprec, "touch", lambda rid: (_ for _ in ()).throw(OSError(errno.ENOSPC, "x")))
            beat()
        seen.append(apprec.load(rid)["updated"])
        return "본문"
    monkeypatch.setattr(tr, "transcribe", transcribe)
    ai.run()
    assert seen == [NOW if broken else NOW + 5 * 3600] and apprec.load(rid)["state"] == "done"


@pytest.mark.parametrize("where", ["빈 자리", "전사", "콘솔"])
def test_a_retry_that_gets_nowhere_does_not_extend_the_wait(env, monkeypatch, where):
    """5분마다 다시 해도 나아간 것이 없으면 기다리는 여섯 시간은 그대로 간다."""
    rid = send(b"abc")
    if where == "빈 자리":
        monkeypatch.setattr(ai.shutil, "disk_usage", lambda p: types.SimpleNamespace(free=1000))
    elif where == "전사":
        env.hear = lambda name: no_space()
    else:
        env.console = answer(502)
    seen = []
    for _ in range(4):
        env.now += 300
        ai.run()
        seen.append(apprec.load(rid)["updated"])
        assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("queued", 0)
    assert seen == [NOW + 300 if where == "콘솔" else NOW] * 4        # 콘솔이 꺼졌어도 첫 번에는 전사가 됐다


def test_text_limit_matches_the_console():
    assert ai.TEXT_MAX == meetings.UPLOAD_MAX_BYTES


@pytest.mark.parametrize("have", ["venv 없음", "설치 중", "꾸러미 없음", "다 있다"])
def test_launcher_ends_quietly_without_the_tool(tmp_path, have):
    venv = tmp_path / "home" / "spk-venv"
    if have != "venv 없음":
        (venv / "bin").mkdir(parents=True)
        py = venv / "bin" / "python"
        py.write_text("#!/bin/sh\necho ran\n")
        py.chmod(py.stat().st_mode | stat.S_IXUSR)
    if have in ("설치 중", "다 있다"):
        (venv / "lib" / "python3.12" / "site-packages" / "faster_whisper").mkdir(parents=True)
    if have == "설치 중":
        (venv / ".installing").write_text("")
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(ai.__file__))), "bin", "stt-audio-ingest")
    r = subprocess.run([script], env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "WATCHDOG_HOME": str(tmp_path / "home")},
                       capture_output=True, text=True, timeout=20)
    assert (r.returncode, r.stdout, r.stderr) == (0, "ran\n" if have == "다 있다" else "", "")
