"""팀 콘솔 P4(이슈 #1159) Task 9 — 맥박 모으기: 세션 칸과 세션 기록 증분(하위 설계 2 의 4.1·4.2).

실행기는 제가 `work` 로 띄운 세션(장부가 아는 id8)만 싣는다. 세션 칸은 지금 콘솔이 같은 머신에서 읽던
자리(레지스트리·잡 폴더·세션 기록)를 같은 코드로 읽은 값이다. 세션 기록 증분은 바이트 offset 부터 줄 경계로
자르고, 맥박 하나(직렬화한 바이트 그대로)가 `limit` 를 넘지 않는다(F8).

모든 자리는 임시다 — 레지스트리(`WATCHDOG_CLAUDE_SESSIONS`)·세션 기록(`WATCHDOG_CLAUDE_PROJECTS`)·우편함
(`WATCHDOG_CODE_INBOX`)·잡 폴더(`claude_run.JOBS_DIR`)는 뿌리 conftest 가 `tmp_path` 로 돌린다."""
import datetime as dt
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import claude_run  # noqa: E402
import config  # noqa: E402
import executor  # noqa: E402
import executor_beat  # noqa: E402
import sessguard  # noqa: E402
import transcript_data as td  # noqa: E402
from helpers import write_session  # noqa: E402

SID_A = "aaaa1111-2222-4333-8444-555555555555"
SID_B = "bbbb1111-2222-4333-8444-555555555555"
SID_X = "cccc1111-2222-4333-8444-555555555555"     # 손으로 띄운 세션(장부에 없다)
NOW = dt.datetime(2026, 10, 20, 12, 0, 0)
OLD = "2026-10-20T11:00:00"                         # 끝남 유예를 넘긴 발사 시각
BOOT = time.time() - 86400                          # 가짜 부팅 시각 — 시작 시각 "100"(1초 뒤)은 하루 전이다
_REAL_BOOT_TIME, _REAL_PROC_START = executor_beat._boot_time, sessguard.proc_start     # 대역 걸기 전 진짜


@pytest.fixture(autouse=True)
def _paths(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    monkeypatch.setattr(executor, "LAST_BEAT", str(tmp_path / "ex" / "last-beat"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tmp_path / "ex" / "session-tokens"))
    monkeypatch.setattr(executor_beat, "_USAGE_MEMO", {})
    live = {}
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: live.get(pid))
    monkeypatch.setattr(executor_beat, "_boot_time", lambda: BOOT)
    return live


def _start_at(live, pid, epoch):
    """pid 프로세스가 `epoch` 에 시작한 것으로 둔다(`/proc/<pid>/stat` 22번째 칸, 부팅 뒤 clock tick)."""
    live[pid] = str(round((epoch - BOOT) * executor_beat._HZ))


def _sessions_root():
    return os.environ["WATCHDOG_CLAUDE_SESSIONS"]


def _register(live, sid, pid, status="busy"):
    write_session(_sessions_root(), sid, pid=pid, status=status, proc_start="100")
    live[pid] = "100"


def _job(sid, **state):
    d = Path(claude_run.JOBS_DIR) / sid[:8]
    d.mkdir(parents=True, exist_ok=True)
    st = {"sessionId": sid, "cwd": "/w/repo", "state": "working", "tempo": "active", "detail": ""}
    st.update(state)
    (d / "state.json").write_text(json.dumps(st), encoding="utf-8")
    return d


def _timeline(sid, at, state="working"):
    d = Path(claude_run.JOBS_DIR) / sid[:8]
    d.mkdir(parents=True, exist_ok=True)
    (d / "timeline.jsonl").write_text(json.dumps({"at": at, "state": state}) + "\n", encoding="utf-8")


def _tpath(sid):
    return Path(os.environ["WATCHDOG_CLAUDE_PROJECTS"]) / "-w-repo" / f"{sid}.jsonl"


def _transcript(sid, text):
    p = _tpath(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return p


def _owned(*sids, at=OLD):
    return {s[:8]: {"work": 100 + i, "issue": 7 + i, "at": at} for i, s in enumerate(sids)}


def _gone(*sids):
    """레지스트리에서 이미 `ENDED_MISSES - 1` 번 연달아 안 보인 세션 — 이번 맥박에서 또 안 보이면 끝남이다."""
    return {s[:8]: executor_beat.ENDED_MISSES - 1 for s in sids}


def _usage_row(n, ts="2026-10-20T02:59:00.000Z"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"role": "assistant", "model": "claude-opus-5",
                        "usage": {"input_tokens": n, "cache_read_input_tokens": 1000,
                                  "cache_creation_input_tokens": 0},
                        "content": [{"type": "text", "text": "ok"}]}}


def _size(body):
    return len(executor_beat.wire(body))


# ── brief 의 다섯 ──────────────────────────────────────────────────────────

def test_only_owned_sessions(_paths):
    """손으로 띄운 세션(장부에 없는 id8)은 세션 칸에도, 세션 기록에도, 우편 칸에도 싣지 않는다."""
    for pid, sid in ((11, SID_A), (12, SID_X)):
        _register(_paths, sid, pid)
        _job(sid)
        _transcript(sid, td.lines([td.user("hi")]))
    _where(SID_X, "/x")
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)
    body = out["beat"]
    assert [s["sid"] for s in body["sessions"]] == [SID_A]
    assert [t["sid"] for t in body["transcripts"]] == [SID_A]
    assert all(i["sid"] == SID_A for i in body["inbox"])
    assert body["sessions"][0]["id8"] == SID_A[:8]
    assert body["sessions"][0]["work"] == 100 and body["sessions"][0]["issue"] == 7


def test_fields_from_local_sources(_paths):
    _register(_paths, SID_A, 11, status="waiting")
    _job(SID_A, tempo="blocked", detail="Task 3 진행", state="working", cwd="/w/repo-i9")
    _timeline(SID_A, "2026-10-20T02:55:00.000Z")          # KST 11:55 → 5분 조용
    long_answer = "가" * 500
    _transcript(SID_A, td.lines([td.user("시작"), _usage_row(150_000), td.answer("첫 답"),
                                 td.user("다음"), td.answer(long_answer, ts="2026-10-20T02:58:00.000Z"),
                                 td.tool_use("Bash", ts="2026-10-20T02:58:30.000Z")]))
    s = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)["beat"]["sessions"][0]
    assert s["live"] is True
    assert s["tempo"] == "blocked" and s["detail"] == "Task 3 진행" and s["state"] == "working"
    assert s["cwd"] == "/w/repo-i9"
    assert s["ctx_used"] == 151_000 and s["turns"] == 2
    assert s["last_text"] == "가" * 400
    assert s["quiet_min"] == 5
    assert s["block"] == "perm" and s["block_min"] == 1     # 결과 없는 도구 + waiting
    assert s["status"] == "waiting"


def test_transcript_increment_line_boundary(_paths):
    """증분은 바이트 offset 부터 마지막 줄바꿈까지 — 쓰는 중인 끝 줄은 다음 맥박으로. 한글도 바이트로 센다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    done = td.lines([td.user("한글 첫 줄"), td.answer("둘째 줄")])
    p = _transcript(SID_A, done.encode("utf-8") + b'{"type":"assistant","mess')
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)
    [t] = out["beat"]["transcripts"]
    assert t["offset"] == 0 and t["data"] == done
    end = len(done.encode("utf-8"))
    assert out["offsets"][SID_A] == end
    # 다음 맥박 — 끝 줄이 마저 쓰였다
    tail = '{"type":"assistant","message":{"content":"끝"}}\n'
    p.write_bytes(done.encode("utf-8") + tail.encode("utf-8"))
    out2 = executor_beat.collect(_owned(SID_A), out["offsets"], [], now=NOW)
    [t2] = out2["beat"]["transcripts"]
    assert t2["offset"] == end and t2["data"] == tail
    assert out2["offsets"][SID_A] == end + len(tail.encode("utf-8"))
    # 새 줄이 없으면 증분도 없다
    out3 = executor_beat.collect(_owned(SID_A), out2["offsets"], [], now=NOW)
    assert out3["beat"]["transcripts"] == []


def test_beat_under_1mb_defers_transcripts(_paths):
    """큰 증분 둘(600KB 씩)이면 하나는 다 싣고, 남은 자리에 다른 하나를 줄 경계까지 싣고, 나머지는 다음 `collect`
    가 같은 offset 에서 잇는다. 맥박 바이트는 늘 `limit` 아래다."""
    big = "".join(json.dumps({"type": "user", "n": i, "pad": "x" * 1000}) + "\n" for i in range(600))
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
        _transcript(sid, big)
    owned = _owned(SID_A, SID_B)
    out = executor_beat.collect(owned, {SID_A: 0, SID_B: 0}, [])
    assert _size(out["beat"]) <= executor_beat.BEAT_LIMIT < 1024 * 1024
    whole, part = out["beat"]["transcripts"]
    assert whole["offset"] == 0 and whole["data"] == big
    assert part["offset"] == 0 and part["data"].endswith("\n") and big.startswith(part["data"])
    assert len(part["data"]) < len(big)
    assert out["offsets"] == {whole["sid"]: len(big), part["sid"]: len(part["data"])}
    out2 = executor_beat.collect(owned, out["offsets"], [])
    [rest] = out2["beat"]["transcripts"]
    assert rest["sid"] == part["sid"] and rest["offset"] == len(part["data"])
    assert part["data"] + rest["data"] == big
    assert _size(out2["beat"]) <= executor_beat.BEAT_LIMIT


def test_finished_session_dropped_after_last_increment(_paths):
    """레지스트리에서 사라진 세션 — 마지막 증분을 싣는 맥박까지 `live: false` 로 남고, 그다음 빼라고 돌려준다."""
    _job(SID_A, state="done")
    text = td.lines([td.user("q"), td.answer("마지막 답")])
    _transcript(SID_A, text)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    [s] = out["beat"]["sessions"]
    assert s["live"] is False and s["block"] == ""
    assert out["beat"]["transcripts"][0]["data"] == text
    assert out["drop"] == [SID_A[:8]]


# ── 끝남 판정의 둘레 ───────────────────────────────────────────────────────

def test_finished_session_kept_while_increment_deferred(_paths):
    """마지막 증분을 다 못 실었으면 아직 빼지 않는다 — 다 실은 맥박에서 뺀다."""
    _job(SID_A, state="done")
    rows = "".join(json.dumps({"type": "user", "n": i, "pad": "y" * 200}) + "\n" for i in range(40))
    _transcript(SID_A, rows)
    owned = _owned(SID_A)
    out = executor_beat.collect(owned, {}, [], limit=6000, now=NOW, misses=_gone(SID_A))
    assert out["beat"]["transcripts"] and out["drop"] == []
    offsets, drops, got = dict(out["offsets"]), [], out["beat"]["transcripts"][0]["data"]
    misses = out["misses"]
    for _ in range(40):
        nxt = executor_beat.collect(owned, offsets, [], limit=6000, now=NOW, misses=misses)
        misses = nxt["misses"]
        assert _size(nxt["beat"]) <= 6000
        got += "".join(t["data"] for t in nxt["beat"]["transcripts"])
        offsets.update(nxt["offsets"])
        if nxt["drop"]:
            drops = nxt["drop"]
            break
    assert drops == [SID_A[:8]] and got == rows


def test_young_session_not_dropped(_paths):
    """막 띄운 세션은 레지스트리에 아직 없을 수 있다 — 끝남 유예 안에서는 빼지 않는다."""
    _job(SID_A)
    at = (NOW - dt.timedelta(seconds=5)).isoformat(timespec="seconds")
    out = executor_beat.collect(_owned(SID_A, at=at), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [] and out["beat"]["sessions"][0]["live"] is None


def test_registry_unreadable_never_drops(_paths, tmp_path, monkeypatch):
    """레지스트리를 못 읽으면 산지 모른다(`live: null`) — 빼지 않는다(콘솔은 null 을 산 것으로 친다)."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "no-such-registry"))
    _job(SID_A)
    _transcript(SID_A, td.lines([td.user("q")]))
    at_mark = {SID_A[:8]: executor_beat.ENDED_MISSES}     # 셈이 이미 문턱이어도(증분이 밀려 아직 안 뺐다)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=at_mark)
    assert out["beat"]["sessions"][0]["live"] is None and out["drop"] == []
    assert out["misses"] == at_mark                         # 못 물어본 맥박은 세지도, 지우지도 않는다


def test_unknown_session_id_dropped_after_grace(_paths):
    """잡 폴더도 레지스트리 행도 없는 id8 — 실을 세션이 없다. 유예가 지나면 뺀다."""
    owned = {"deadbeef": {"work": 5, "issue": 1, "at": OLD}}
    out = executor_beat.collect(owned, {}, [], now=NOW, misses={"deadbeef": executor_beat.ENDED_MISSES - 1})
    assert out["beat"]["sessions"] == [] and out["drop"] == ["deadbeef"]
    assert executor_beat.collect(owned, {}, [], now=NOW)["drop"] == []      # 처음 안 보인 맥박에선 아직


def test_sessions_always_present_even_empty():
    """`sessions` 칸은 늘 싣는다 — 빈 목록이 「다 끝났다」이고, 칸이 없으면 콘솔이 끝난 세션 행을 안 지운다."""
    body = executor_beat.collect({}, {}, [])["beat"]
    assert body["sessions"] == [] and body["transcripts"] == [] and body["inbox"] == []
    assert body["proto"] == executor.PROTO and body["accounts"] == [] and body["slots"] == []   # P5: 팀원은 빈 목록


# ── 끝남은 연달아 안 보일 때만(I1) ────────────────────────────────────────

def _live_a(_paths):
    _register(_paths, SID_A, 11)
    _job(SID_A)
    _transcript(SID_A, td.lines([td.user("q")]))
    return Path(_sessions_root()) / "11.json"


def test_one_torn_registry_read_does_not_end_session(_paths):
    """Claude Code 가 레지스트리 파일을 고쳐 쓰는 순간 읽으면 그 파일은 깨져 있다 — 산 pid 의 깨진 파일은
    「못 물어봄」이다. 세션은 `live: null` 로 남고, 끝남 셈도 나아가지 않는다."""
    reg = _live_a(_paths)
    good = reg.read_bytes()
    reg.write_text('{"pid": 11, "sessio', encoding="utf-8")
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [] and out["misses"] == _gone(SID_A)
    assert out["beat"]["sessions"][0]["live"] is None
    reg.write_bytes(good)
    back = executor_beat.collect(_owned(SID_A), out["offsets"], [], now=NOW, misses=out["misses"])
    assert back["beat"]["sessions"][0]["live"] is True and back["misses"] == {}


def test_single_miss_keeps_session_unknown(_paths):
    """레지스트리에서 한 번 안 보인 것(파일이 잠깐 없음)으로는 끝나지 않는다 — `live: null` 로 남는다."""
    reg = _live_a(_paths)
    reg.unlink()
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)
    assert out["drop"] == [] and out["misses"] == {SID_A[:8]: 1}
    [s] = out["beat"]["sessions"]
    assert s["live"] is None and s["sid"] == SID_A


def test_consecutive_misses_end_session(_paths):
    """`ENDED_MISSES` 번 연달아 안 보이면 끝남 — 그 맥박에서 `live: false`, 마지막 증분을 실었으면 drop."""
    _live_a(_paths).unlink()
    misses, offsets, drops = {}, {}, []
    for n in range(1, executor_beat.ENDED_MISSES + 1):
        out = executor_beat.collect(_owned(SID_A), offsets, [], now=NOW, misses=misses)
        misses, offsets, drops = out["misses"], out["offsets"], out["drop"]
        assert misses == {SID_A[:8]: n}
        if n < executor_beat.ENDED_MISSES:
            assert drops == [] and out["beat"]["sessions"][0]["live"] is None
    assert drops == [SID_A[:8]] and out["beat"]["sessions"][0]["live"] is False


def test_reappearance_resets_miss_count(_paths):
    """다시 보이면 셈은 처음부터 — 띄엄띄엄 안 보인 것은 쌓이지 않는다."""
    reg = _live_a(_paths)
    good = reg.read_bytes()
    misses = _gone(SID_A)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=misses)
    assert out["misses"] == {} and out["beat"]["sessions"][0]["live"] is True
    reg.unlink()
    for _ in range(executor_beat.ENDED_MISSES - 1):
        out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=out["misses"])
        assert out["drop"] == []
    reg.write_bytes(good)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=out["misses"])
    assert out["misses"] == {}
    reg.unlink()
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=out["misses"])
    assert out["drop"] == [] and out["misses"] == {SID_A[:8]: 1}


def test_stale_torn_file_of_dead_pid_does_not_block_ending(_paths):
    """죽은 pid 의 깨진 파일(남의 세션이 쓰다 죽음)은 산 세션일 수 없다 — 끝남 셈을 막지 않는다."""
    _live_a(_paths).unlink()
    (Path(_sessions_root()) / "99.json").write_text('{"pid": 99, "sess', encoding="utf-8")
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [SID_A[:8]] and out["beat"]["sessions"][0]["live"] is False


def test_torn_file_of_other_live_pid_holds_count(_paths):
    """산 pid 의 깨진 파일은 누구 것인지 모른다 — 그 맥박의 「안 보임」은 세지 않는다(다음 맥박이 본다)."""
    _live_a(_paths).unlink()
    (Path(_sessions_root()) / "12.json").write_text('{"pid": 12, "sess', encoding="utf-8")
    _paths[12] = "100"
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [] and out["misses"] == _gone(SID_A)
    assert out["beat"]["sessions"][0]["live"] is None


# ── 낡은 깨진 파일은 끝남을 영영 막지 않는다(N1) ───────────────────────────

def _torn(pid, age=0.0):
    """pid 이름의 깨진 레지스트리 파일 — `age` 초 전에 쓴 것으로 둔다."""
    p = Path(_sessions_root()) / f"{pid}.json"
    p.write_text(f'{{"pid": {pid}, "sess', encoding="utf-8")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def test_stale_torn_file_of_reused_pid_does_not_block_ending(_paths):
    """죽은 세션이 남긴 깨진 파일의 pid 를 남의 산 프로세스가 다시 써도 — 파일이 그 프로세스 시작보다 앞서면 남의
    낡은 파일이다. 레지스트리를 다 읽은 것으로 치고 끝남을 센다."""
    _live_a(_paths).unlink()
    _torn(99, age=10)
    _start_at(_paths, 99, time.time() - 5)                  # pid 99 를 파일 뒤에 시작한 남의 프로세스가 다시 쓴다
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [SID_A[:8]] and out["beat"]["sessions"][0]["live"] is False


def test_torn_file_written_after_its_process_started_holds_count(_paths):
    """깨진 파일이 그 pid 프로세스 시작 뒤에 쓰였으면 산 프로세스 제 파일이다 — 오래 깨져 있어도(6초 전) 그 맥박은
    세지 않는다(누구 세션인지 모르는 세션은 상한까지)."""
    _live_a(_paths).unlink()
    _torn(12, age=6)
    _paths[12] = "100"
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert out["drop"] == [] and out["misses"] == _gone(SID_A)
    assert out["beat"]["sessions"][0]["live"] is None


def _held_run(beats, misses=None, held=None):
    out = {"misses": misses or {}, "held": held or {}, "offsets": {}}
    for _ in range(beats):
        _torn(12)                                           # 맥박마다 다시 깨진 채로 쓰인다(늘 최근)
        out = executor_beat.collect(_owned(SID_A), out["offsets"], [], now=NOW,
                                    misses=out["misses"], held=out["held"])
    return out


def test_torn_hold_capped(_paths):
    """산 pid 의 깨진 파일이 맥박마다 새로 깨져 있어도 「못 물어봄」으로 버티는 맥박은 `TORN_HOLD_MAX` 번까지다.
    그 뒤 안 보인 세션은 안 보인 것으로 센다 — 끝남과 발사 자리가 상한 없이 막히지 않는다."""
    _live_a(_paths).unlink()
    _paths[12] = "100"
    out = _held_run(executor_beat.TORN_HOLD_MAX, misses=_gone(SID_A))
    assert out["drop"] == [] and out["misses"] == _gone(SID_A)
    assert out["held"] == {SID_A[:8]: executor_beat.TORN_HOLD_MAX}
    assert out["beat"]["sessions"][0]["live"] is None
    out = _held_run(1, misses=out["misses"], held=out["held"])
    assert out["drop"] == [SID_A[:8]] and out["beat"]["sessions"][0]["live"] is False


def test_torn_hold_cap_counts_every_beat_after(_paths):
    """상한을 넘긴 뒤로는 깨진 맥박마다 하나씩 센다 — 처음부터 안 보였으면 `TORN_HOLD_MAX + ENDED_MISSES` 맥박에 끝."""
    _live_a(_paths).unlink()
    _paths[12] = "100"
    out = _held_run(executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES - 1)
    assert out["drop"] == [] and out["misses"] == {SID_A[:8]: executor_beat.ENDED_MISSES - 1}
    out = _held_run(1, misses=out["misses"], held=out["held"])
    assert out["drop"] == [SID_A[:8]]


def test_torn_hold_resets_on_reappearance_and_whole_read(_paths):
    """버틴 셈은 「연달아」다 — 세션이 다시 보이거나 레지스트리를 다 읽은 맥박이 끼면 처음부터."""
    reg = _live_a(_paths)
    good = reg.read_bytes()
    reg.unlink()
    _paths[12] = "100"
    out = _held_run(executor_beat.TORN_HOLD_MAX)
    assert out["held"] == {SID_A[:8]: executor_beat.TORN_HOLD_MAX} and out["misses"] == {}
    reg.write_bytes(good)
    back = _held_run(1, misses=out["misses"], held=out["held"])
    assert back["held"] == {} and back["misses"] == {} and back["beat"]["sessions"][0]["live"] is True
    reg.unlink()
    (Path(_sessions_root()) / "12.json").unlink()
    whole = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=out["misses"], held=out["held"])
    assert whole["held"] == {} and whole["misses"] == {SID_A[:8]: 1}


def test_registry_unreadable_never_advances_hold(_paths, monkeypatch):
    """폴더를 못 읽은 맥박(`RegistryError`)은 버틴 셈도 나아가지 않는다 — 상한을 넘어도 끝내지 않는다."""
    _live_a(_paths).unlink()

    def _boom(**_kw):
        raise sessguard.RegistryError("x")
    monkeypatch.setattr(sessguard, "registry_rows", _boom)
    for k in (executor_beat.TORN_HOLD_MAX, executor_beat.TORN_HOLD_MAX + 1):    # 상한 바로 앞, 넘겨 포화된 값
        at_cap = {SID_A[:8]: k}
        out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A), held=at_cap)
        assert out["drop"] == [] and out["misses"] == _gone(SID_A) and out["held"] == at_cap
        assert out["beat"]["sessions"][0]["live"] is None


def test_daemon_ends_session_despite_stale_torn_file_of_reused_pid(_paths, monkeypatch):
    """리뷰 N1 재현 — 끝난 세션 둘 + 죽은 세션이 남긴 깨진 파일 `99.json`, pid 99 는 남의 산 프로세스. 문턱 맥박
    뒤에 둘 다 `live: false` 로 빠지고, 토큰 파일이 지워지고, 발사 자리(`Daemon.live`)를 내놓는다."""
    monkeypatch.setattr(executor_beat, "FINISH_GRACE_SEC", 0)
    j = executor.Journal(executor.JOURNAL)
    toks = []
    for work, sid in ((81, SID_A), (82, SID_B)):
        _job(sid, state="done")
        _transcript(sid, td.lines([td.answer("끝")]))
        j.start(work, "launch", 3)
        j.result(work, "done", {"id8": sid[:8], "rc": 0})
        executor._write_token(sid[:8], "wdt_x")
        toks.append(Path(config.SESSION_TOKEN_DIR) / sid[:8])
    _torn(99, age=3600)
    _start_at(_paths, 99, time.time() - 60)
    c = _Beats()
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    for _ in range(executor_beat.ENDED_MISSES):
        assert d.beat_once() is True
    assert [s["live"] for s in c.beats[-1]["sessions"]] == [False, False]
    assert not any(t.exists() for t in toks) and d.misses == {} and d.held == {}
    assert d.beat_once() is True
    assert c.beats[-1]["sessions"] == [] and d.live == 0


def test_daemon_carries_torn_hold_across_beats(_paths, monkeypatch):
    """버틴 셈도 데몬이 맥박 200 뒤에 옮겨 다음 맥박에 넘긴다 — 늘 새로 깨진 파일이 있어도 상한 뒤엔 끝난다."""
    monkeypatch.setattr(executor_beat, "FINISH_GRACE_SEC", 0)
    _job(SID_A, state="done")
    _transcript(SID_A, td.lines([td.answer("끝")]))
    j = executor.Journal(executor.JOURNAL)
    j.start(83, "launch", 3)
    j.result(83, "done", {"id8": SID_A[:8], "rc": 0})
    executor._write_token(SID_A[:8], "wdt_x")
    tok = Path(config.SESSION_TOKEN_DIR) / SID_A[:8]
    _paths[12] = "100"
    c = _Beats()
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    for _ in range(executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES - 1):
        _torn(12)
        assert d.beat_once() is True
        assert c.beats[-1]["sessions"][0]["live"] is None and tok.exists()
    assert d.held == {SID_A[:8]: executor_beat.TORN_HOLD_MAX + 1}     # 상한을 넘긴 채로 — 맥박마다 센다
    assert d.misses == {SID_A[:8]: executor_beat.ENDED_MISSES - 1}
    _torn(12)
    assert d.beat_once() is True
    assert c.beats[-1]["sessions"][0]["live"] is False and not tok.exists() and d.held == {}


def test_daemon_survives_one_torn_registry_read(_paths, monkeypatch):
    """리뷰 I1 재현 — 맥박1(산) → 깨진 읽기(쓰는 중 두 번, 잠깐 없음 한 번) → 파일 복구 → 맥박. 토큰 파일과
    세션 칸이 그대로고, 장부의 「띄운 세션」에서도 빠지지 않는다."""
    monkeypatch.setattr(executor_beat, "FINISH_GRACE_SEC", 0)
    reg = _live_a(_paths)
    good = reg.read_bytes()
    j = executor.Journal(executor.JOURNAL)
    j.start(71, "launch", 3)
    j.result(71, "done", {"id8": SID_A[:8], "rc": 0})
    executor._write_token(SID_A[:8], "wdt_x")
    tok = Path(config.SESSION_TOKEN_DIR) / SID_A[:8]
    c = _Beats()
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    assert d.beat_once() is True and c.beats[0]["sessions"][0]["live"] is True
    for torn in ('{"pid": 11, "sessio', ""):
        reg.write_text(torn, encoding="utf-8")
        assert d.beat_once() is True
    reg.unlink()
    assert d.beat_once() is True                             # 파일이 잠깐 없음 — 한 번
    reg.write_bytes(good)
    assert d.beat_once() is True
    assert tok.exists() and c.beats[-1]["sessions"][0]["live"] is True and d.misses == {}
    assert sorted(executor.Journal(executor.JOURNAL).owned()) == [SID_A[:8]]


# ── 산 세션의 제 파일이 오래 깨져도 끝내지 않는다(N2) ──────────────────────

def _seen_a(_paths):
    """세션 A 가 pid 11 로 한 번 보인 맥박 — 그 맥박이 돌려준 `pids`(id8 → (pid, 시작 시각))를 다음 맥박에 넘긴다."""
    reg = _live_a(_paths)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)
    assert out["beat"]["sessions"][0]["live"] is True and out["pids"] == {SID_A[:8]: (11, "100")}
    return reg, reg.read_bytes(), out


def _beats(owned, out, n):
    """`n` 맥박 — 셈·버틴 셈·pid·offset 을 앞 맥박에서 넘겨받는다. → (마지막 결과, [맥박마다 drop])."""
    drops = []
    for _ in range(n):
        out = executor_beat.collect(owned, out["offsets"], [], now=NOW, misses=out["misses"],
                                    held=out["held"], pids=out["pids"])
        drops.append(out["drop"])
    return out, drops


def test_own_broken_file_of_live_session_never_ends(_paths):
    """리뷰 N2 — 산 세션 A(pid 11)의 제 파일이 6초 넘게 깨진 채다. 파일은 그 프로세스 시작 뒤에 쓰였으니 A 의
    파일이고, 프로세스가 사는 동안 A 는 끝나지 않는다(상한 없음). 파일이 고쳐지면 다시 산다."""
    _reg, good, out = _seen_a(_paths)
    _torn(11, age=6)
    out, drops = _beats(_owned(SID_A), out, executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES + 5)
    assert drops == [[]] * len(drops) and out["misses"] == {} and out["held"] == {}    # 상한 셈도 안 나아간다
    assert out["beat"]["sessions"][0]["live"] is None and out["pids"] == {SID_A[:8]: (11, "100")}
    _reg.write_bytes(good)
    out, _ = _beats(_owned(SID_A), out, 1)
    assert out["beat"]["sessions"][0]["live"] is True and out["misses"] == {} and out["held"] == {}


def test_own_broken_file_counts_once_its_process_is_gone(_paths):
    """A 의 프로세스가 죽으면 깨진 파일은 죽은 pid 의 낡은 파일이다 — 다 읽은 것으로 세고 문턱 맥박에 끝난다."""
    _reg, _good, out = _seen_a(_paths)
    _torn(11, age=6)
    out, _ = _beats(_owned(SID_A), out, 3)
    del _paths[11]
    out, drops = _beats(_owned(SID_A), out, executor_beat.ENDED_MISSES)
    assert drops == [[]] * (executor_beat.ENDED_MISSES - 1) + [[SID_A[:8]]]
    assert out["beat"]["sessions"][0]["live"] is False


def test_broken_file_older_than_reused_pid_process_is_ignored(_paths):
    """A 의 pid 11 을 A 가 죽은 뒤 남의 프로세스가 다시 쓴다(시작 시각이 다르다). 깨진 `11.json` 은 그 새 프로세스
    시작보다 앞서니 남은 낡은 파일이다 — 무시하고 세서 문턱 맥박에 끝낸다."""
    _reg, _good, out = _seen_a(_paths)
    _torn(11, age=60)
    _start_at(_paths, 11, time.time() - 30)
    out, drops = _beats(_owned(SID_A), out, executor_beat.ENDED_MISSES)
    assert drops == [[]] * (executor_beat.ENDED_MISSES - 1) + [[SID_A[:8]]]


@pytest.mark.parametrize("after, held", [(1, True), (3, False)])
def test_attribution_slack_at_process_start(_paths, after, held):
    """파일 mtime 이 프로세스 시작보다 `ATTRIB_SLACK_SEC` 안쪽으로 앞서면 그 프로세스 제 파일로 친다(시작 시각의
    초 단위 반올림·시계 어긋남) — 넘게 앞서면 pid 재사용의 낡은 파일이다(Claude Code 와 같은 2초)."""
    assert executor_beat.ATTRIB_SLACK_SEC == 2
    _live_a(_paths).unlink()
    mtime = _torn(12, age=60).stat().st_mtime
    _start_at(_paths, 12, mtime + after)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    assert (out["drop"] == []) is held
    assert out["misses"] == (_gone(SID_A) if held else {SID_A[:8]: executor_beat.ENDED_MISSES})


def test_reused_pid_own_broken_file_does_not_hold_seen_session_uncapped(_paths):
    """A 의 pid 11 을 남의 프로세스가 다시 썼고(시작 시각이 다르다) 그 새 프로세스 제 파일이 깨졌다 — A 의 제 파일이
    아니다. A 의 프로세스는 죽었으니 귀속을 못 가른 경우로 상한까지만 버틴다."""
    _reg, _good, out = _seen_a(_paths)
    _start_at(_paths, 11, time.time() - 30)
    _torn(11, age=6)
    n = executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES
    out, drops = _beats(_owned(SID_A), out, n)
    assert drops == [[]] * (n - 1) + [[SID_A[:8]]]


def test_vanished_broken_file_is_unsure(_paths):
    """깨진 파일이 목록과 stat 사이에 사라졌으면(고쳐 쓰는 중일 수 있다) 귀속을 못 가른다."""
    _paths[12] = "100"
    assert executor_beat._owner("12.json") == (12, executor_beat.UNSURE)
    assert executor_beat._owner("99.json") is None                     # 죽은 pid
    assert executor_beat._owner("x.json") is None


def test_real_process_start_time_on_this_machine():
    """대역 없이 — `/proc/stat` 의 btime 과 `/proc/self/stat` 의 시작 tick 으로 얻은 이 프로세스 시작 시각은 부팅 뒤,
    지금 앞이다(시작 시각이 틀리면 모든 깨진 파일이 귀속을 못 가르거나 거꾸로 갈린다)."""
    if not os.path.exists("/proc/self/stat"):
        pytest.skip("procfs 없음")
    boot = _REAL_BOOT_TIME()
    assert isinstance(boot, int) and time.time() - 10 * 365 * 86400 < boot < time.time()
    ticks = _REAL_PROC_START(os.getpid())
    start = boot + int(ticks) / executor_beat._HZ
    assert boot <= start <= time.time() + executor_beat.ATTRIB_SLACK_SEC


def test_other_process_broken_file_does_not_hold_seen_session(_paths):
    """pid 를 아는 세션은 제 pid 파일만 본다 — 남의 산 프로세스(12)의 깨진 파일은 A 의 끝남을 막지 않는다."""
    reg, _good, out = _seen_a(_paths)
    reg.unlink()
    _torn(12, age=6)
    _paths[12] = "100"
    out, drops = _beats(_owned(SID_A), out, executor_beat.ENDED_MISSES)
    assert drops == [[]] * (executor_beat.ENDED_MISSES - 1) + [[SID_A[:8]]]


def test_seen_session_whose_process_died_falls_back_to_cap(_paths):
    """A 의 프로세스가 죽었는데 다른 산 프로세스의 제 파일이 깨져 있다 — A 가 새 pid 로 다시 떴을 수 있으나 그 파일이
    A 것인지 가를 수 없다. 누구 것인지 모르는 깨진 파일이라 상한(`TORN_HOLD_MAX`)까지만 버틴다."""
    reg, _good, out = _seen_a(_paths)
    reg.unlink()
    del _paths[11]
    _torn(12, age=6)
    _paths[12] = "100"
    n = executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES
    out, drops = _beats(_owned(SID_A), out, n)
    assert drops == [[]] * (n - 1) + [[SID_A[:8]]]


def test_unknown_pid_session_not_held_by_file_claimed_by_other(_paths):
    """pid 를 모르는 세션 B(한 번도 안 보임)는 남은 깨진 파일이 다른 세션 A 의 것(pid 11)이면 버티지 않는다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    _job(SID_B, state="done")
    _transcript(SID_B, td.lines([td.answer("끝")]))
    owned = _owned(SID_A, SID_B)
    out = executor_beat.collect(owned, {}, [], now=NOW)
    assert out["misses"] == {SID_B[:8]: 1} and out["pids"] == {SID_A[:8]: (11, "100")}
    _torn(11, age=6)
    out, drops = _beats(owned, out, executor_beat.ENDED_MISSES - 1)
    assert drops == [[]] * (executor_beat.ENDED_MISSES - 2) + [[SID_B[:8]]]
    lives = {s["id8"]: s["live"] for s in out["beat"]["sessions"]}
    assert lives == {SID_A[:8]: None, SID_B[:8]: False}


@pytest.mark.parametrize("why", ["proc", "boot"])
def test_unattributable_broken_file_capped(_paths, monkeypatch, why):
    """깨진 파일의 프로세스 시작 시각을 못 읽으면(`/proc/<pid>/stat`·부팅 시각) 귀속을 못 가른다 — 그런 파일로만
    상한(`TORN_HOLD_MAX`)까지 버티고, 그 뒤로는 맥박마다 센다."""
    _reg, _good, out = _seen_a(_paths)
    _torn(11, age=6)
    if why == "proc":
        _paths[11] = ""
    else:
        monkeypatch.setattr(executor_beat, "_boot_time", lambda: None)
    n = executor_beat.TORN_HOLD_MAX + executor_beat.ENDED_MISSES
    out, drops = _beats(_owned(SID_A), out, n)
    assert drops == [[]] * (n - 1) + [[SID_A[:8]]]


def test_daemon_keeps_session_whose_own_registry_file_stays_broken(_paths, monkeypatch):
    """리뷰 N2 재현(데몬) — 맥박1 산 → 제 파일이 6초 넘게 깨진 채로 맥박 20번. 토큰 파일·장부의 「띄운 세션」·
    발사 자리가 그대로고 세션은 `live: null` 이다. pid 는 맥박 200 뒤에만 옮긴다."""
    monkeypatch.setattr(executor_beat, "FINISH_GRACE_SEC", 0)
    reg = _live_a(_paths)
    good = reg.read_bytes()
    j = executor.Journal(executor.JOURNAL)
    j.start(91, "launch", 3)
    j.result(91, "done", {"id8": SID_A[:8], "rc": 0})
    executor._write_token(SID_A[:8], "wdt_x")
    tok = Path(config.SESSION_TOKEN_DIR) / SID_A[:8]
    c = _Beats(fail=True)
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    assert d.beat_once() is False and d.pids == {}
    c.fail = False
    assert d.beat_once() is True and d.pids == {SID_A[:8]: (11, "100")}
    _torn(11, age=6)
    for _ in range(20):
        assert d.beat_once() is True
        assert c.beats[-1]["sessions"][0]["live"] is None
    assert tok.exists() and d.misses == {} and d.live == 1
    assert sorted(executor.Journal(executor.JOURNAL).owned()) == [SID_A[:8]]
    reg.write_bytes(good)
    assert d.beat_once() is True and c.beats[-1]["sessions"][0]["live"] is True
    reg.unlink()
    del _paths[11]                                          # 정말 끝남 — 문턱 맥박에 빠지고 pid 도 잊는다
    for _ in range(executor_beat.ENDED_MISSES):
        assert d.beat_once() is True
    assert c.beats[-1]["sessions"][0]["live"] is False and not tok.exists() and d.pids == {}


# ── 세션 하나의 고장은 그 세션 칸에서 멈춘다 ───────────────────────────────

def test_usage_failure_isolated_to_its_session(_paths):
    """한 세션 기록이 `read_usage` 를 넘어뜨려도(사전이 아닌 JSON 줄) 그 세션만 사용량이 비고, 다른 세션은 그대로다."""
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
    _transcript(SID_A, td.lines([td.user("q"), _usage_row(150_000)]) + "[1, 2]\n")
    _transcript(SID_B, td.lines([td.user("q"), _usage_row(150_000)]))
    out = executor_beat.collect(_owned(SID_A, SID_B), {}, [], now=NOW)
    by = {s["sid"]: s for s in out["beat"]["sessions"]}
    assert set(by) == {SID_A, SID_B}
    assert by[SID_A]["ctx_used"] is None and by[SID_A]["turns"] is None
    assert by[SID_B]["ctx_used"] == 151_000 and by[SID_B]["turns"] == 1
    assert {t["sid"] for t in out["beat"]["transcripts"]} == {SID_A, SID_B}


# ── F8: 직렬화한 맥박 전체로 잰다 ──────────────────────────────────────────

def test_quote_heavy_increment_cut_at_line_boundary(_paths):
    """따옴표가 많은 줄은 JSON 이스케이프로 두 배 가까이 부푼다 — 원본 바이트가 아니라 직렬화한 맥박으로 잰다.
    잘린 자리는 줄 경계이고, 남은 몫은 다음 맥박이 같은 offset 에서 잇는다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    line = json.dumps({"q": '"' * 3000, "b": "\\" * 500}) + "\n"
    text = line * 200                                       # 원본 ~1.4MB, 이스케이프 뒤 ~2.8MB
    _transcript(SID_A, text)
    offsets, got, n = {SID_A: 0}, "", 0
    while len(got) < len(text):
        out = executor_beat.collect(_owned(SID_A), offsets, [{"work": 1, "state": "done", "result": {}}])
        assert _size(out["beat"]) <= executor_beat.BEAT_LIMIT
        [t] = out["beat"]["transcripts"]
        assert t["offset"] == offsets[SID_A] and t["data"].endswith("\n")
        got += t["data"]
        offsets.update(out["offsets"])
        n += 1
        assert n < 10
    assert got == text and n >= 3


def test_single_line_over_limit_skipped_as_gap(_paths):
    """어떤 맥박에도 못 싣는 한 줄은 건너뛴다 — offset 이 그 줄 뒤로 가서 콘솔 거울이 `gap` 으로 다시 잇는다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    small = json.dumps({"type": "user", "n": 1}) + "\n"
    huge = json.dumps({"type": "user", "pad": "z" * 9000}) + "\n"
    after = json.dumps({"type": "user", "n": 2}) + "\n"
    _transcript(SID_A, small + huge + after)
    out = executor_beat.collect(_owned(SID_A), {}, [], limit=4000, now=NOW)
    [t] = out["beat"]["transcripts"]
    assert t["offset"] == 0 and t["data"] == small
    out2 = executor_beat.collect(_owned(SID_A), out["offsets"], [], limit=4000, now=NOW)
    [t2] = out2["beat"]["transcripts"]
    skip_to = len((small + huge).encode())
    assert t2["offset"] == skip_to and t2["data"] == after
    assert out2["offsets"][SID_A] == skip_to + len(after)


def test_huge_line_waits_while_journal_fills_beat(_paths):
    """한 줄이 이번 맥박엔 안 맞아도(장부가 자리를 먹었다) 맥박 하나에 들어갈 크기면 건너뛰지 않고 미룬다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    line = json.dumps({"type": "user", "pad": "w" * 2000}) + "\n"
    _transcript(SID_A, line)
    fat = [{"work": 1, "state": "done", "result": {"out": "j" * 2500}}]
    out = executor_beat.collect(_owned(SID_A), {}, fat, limit=4000, now=NOW)
    assert out["beat"]["transcripts"] == [] and out["offsets"].get(SID_A, 0) == 0
    out2 = executor_beat.collect(_owned(SID_A), out["offsets"], [], limit=4000, now=NOW)
    assert out2["beat"]["transcripts"][0]["data"] == line


def test_line_that_swells_past_any_beat_is_skipped(_paths):
    """원본은 창 안이어도 이스케이프 뒤 어떤 맥박에도 안 들어가는 줄(따옴표 범벅)도 건너뛴다 — 멈춰 서지 않는다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    swell = json.dumps({"q": '"' * 1000}) + "\n"            # 원본 ~2KB(창 안), 이스케이프 뒤 ~4KB
    after = json.dumps({"n": 2}) + "\n"
    _transcript(SID_A, swell + after)
    out = executor_beat.collect(_owned(SID_A), {SID_A: 0}, [], limit=4000, now=NOW)
    [t] = out["beat"]["transcripts"]
    assert t["offset"] == len(swell.encode()) and t["data"] == after


def test_size_accounting_exact_across_limits(_paths):
    """상한을 촘촘히 바꿔도 맥박은 늘 상한 아래고, 실린 증분은 늘 줄 경계다(증분 칸 머리 몫까지 센다)."""
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
        _transcript(sid, "".join(json.dumps({"n": i, "t": '한"\\' * (i % 7)}) + "\n" for i in range(60)))
    owned = _owned(SID_A, SID_B)
    ends = {sid: _tpath(sid).stat().st_size for sid in (SID_A, SID_B)}
    base = _size(executor_beat.collect(owned, ends, [], now=NOW)["beat"])     # 증분 없는 맥박
    for limit in range(base, base + 3000, 7):
        out = executor_beat.collect(owned, {SID_A: 0, SID_B: 0}, [], limit=limit, now=NOW)
        assert _size(out["beat"]) <= limit
        assert all(t["data"].endswith("\n") for t in out["beat"]["transcripts"])


def test_separator_counted_at_exact_limit(_paths):
    """두 번째 증분 칸 앞의 구분자 ", " 2바이트까지 센다 — 맥박이 상한에 꼭 맞는 자리에서 1바이트씩 줄여도 넘지 않는다.
    offset 자릿수를 파일 크기와 같게 둬서(1000 대) 머리 몫 예약에 남는 바이트가 없게 한다."""
    rows = "".join(json.dumps({"n": f"{i:02d}", "p": "x" * 79}) + "\n" for i in range(15))
    assert len(rows) == 1500
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
        _transcript(sid, rows)
    owned, start = _owned(SID_A, SID_B), {SID_A: 1000, SID_B: 1000}
    full = executor_beat.collect(owned, start, [], now=NOW)["beat"]
    assert [len(t["data"]) for t in full["transcripts"]] == [500, 500]
    exact = _size(full)
    assert _size(executor_beat.collect(owned, start, [], limit=exact, now=NOW)["beat"]) == exact
    for limit in range(exact - 4, exact):
        body = executor_beat.collect(owned, start, [], limit=limit, now=NOW)["beat"]
        assert _size(body) <= limit
        assert [len(t["data"]) for t in body["transcripts"]] == [500, 400]


def test_smaller_backlog_goes_first(_paths):
    """밀린 몫이 작은 세션부터 싣는다 — 큰 밀림 하나가 상한을 다 먹어 다른 세션의 새 줄이 서지 않게."""
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
    _transcript(SID_A, "".join(json.dumps({"pad": "a" * 1000}) + "\n" for _ in range(1200)))   # ~1.2MB
    small = "".join(json.dumps({"n": i, "pad": "b" * 300}) + "\n" for i in range(5))   # A 한 줄보다 크다
    _transcript(SID_B, small)
    out = executor_beat.collect(_owned(SID_A, SID_B), {SID_A: 0, SID_B: 0}, [])
    got = {t["sid"]: t["data"] for t in out["beat"]["transcripts"]}
    assert got[SID_B] == small and SID_A in got


def test_offset_past_end_restarts_from_zero(_paths):
    """아는 offset 이 파일보다 크면(기록이 바뀌었다) 처음부터 — 콘솔 거울이 어긋남을 보고 gap 으로 다시 잇는다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    text = td.lines([td.user("새 기록")])
    _transcript(SID_A, text)
    out = executor_beat.collect(_owned(SID_A), {SID_A: 10**6}, [], now=NOW)
    [t] = out["beat"]["transcripts"]
    assert t["offset"] == 0 and t["data"] == text


def test_delivered_rejects_non_session_id(tmp_path):
    """우편함 경로 관문 — sid 꼴이 아니면 우편함 밖을 읽지 않는다."""
    Path(os.environ["WATCHDOG_CODE_INBOX"]).mkdir(parents=True, exist_ok=True)
    esc = Path(os.environ["WATCHDOG_CODE_INBOX"]).parent / "escape" / "delivered"
    esc.mkdir(parents=True)
    (esc / "20261020110000-0000000a.json").write_text("{}", encoding="utf-8")
    assert executor_beat._delivered("../escape") == []


def test_journal_trimmed_to_fit_limit(_paths):
    """세션 칸까지 더해 넘치면 장부 줄을 뒤에서부터 덜어 낸다(덜어 낸 줄은 미보고로 남아 다음 맥박에 간다)."""
    journal = [{"work": i, "state": "done", "result": {"out": "r" * 1500}} for i in range(5)]
    out = executor_beat.collect({}, {}, journal, limit=4000)
    assert _size(out["beat"]) <= 4000
    assert [j["work"] for j in out["beat"]["journal"]] == [0, 1]


def test_invalid_utf8_line_skipped(_paths):
    """엄격 디코드 — 깨진 줄은 싣지 않고 offset 을 그 뒤로 넘긴다(콘솔 거울 바이트 offset 이 어긋나지 않게)."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    good1 = b'{"n":1}\n'
    bad = b'{"n":"\xff\xfe"}\n'
    good2 = b'{"n":2}\n'
    _transcript(SID_A, good1 + bad + good2)
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)
    [t] = out["beat"]["transcripts"]
    assert t["offset"] == 0 and t["data"] == good1.decode()
    out2 = executor_beat.collect(_owned(SID_A), out["offsets"], [], now=NOW)
    [t2] = out2["beat"]["transcripts"]
    assert t2["offset"] == len(good1 + bad) and t2["data"] == good2.decode()


def test_first_increment_of_big_existing_file_starts_at_line_in_tail(_paths):
    """offset 을 모르는 세션(데몬 재시작)의 큰 기록은 처음부터가 아니라 마지막 512KB 안의 줄 시작부터 —
    콘솔 거울은 마지막 512KB 만 두므로 앞을 다시 올릴 까닭이 없다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    row = json.dumps({"type": "user", "pad": "p" * 1000}) + "\n"
    text = row * 1200                                       # ~1.2MB
    _transcript(SID_A, text)
    out = executor_beat.collect(_owned(SID_A), {}, [])
    [t] = out["beat"]["transcripts"]
    size = len(text.encode())
    assert 0 < t["offset"] and size - t["offset"] <= executor_beat.TAIL_START_BYTES
    assert t["offset"] % len(row) == 0 and t["data"] == text[t["offset"]:]


def test_inbox_only_for_sessions_in_beat(_paths):
    """우편 칸은 같은 맥박의 `sessions` 에 있는 sid 만(콘솔이 그 sid 만 받는다, T6 M2). 우편도 자리도 없는 세션은
    칸을 만들지 않는다."""
    for pid, sid in ((11, SID_A), (12, SID_X)):
        _register(_paths, sid, pid)
        _job(sid)
        _where(sid, f"/w/{sid[:4]}")
        _delivered(sid, "20261020110000-0000000a")
    _register(_paths, SID_B, 13)
    _job(SID_B)
    out = executor_beat.collect(_owned(SID_A, SID_B), {}, [], now=NOW)
    [i] = out["beat"]["inbox"]
    assert i["sid"] == SID_A and i["where"]["cwd"] == "/w/aaaa"
    assert i["delivered"] == ["20261020110000-0000000a"]


def test_wire_is_client_serialization(monkeypatch):
    """잰 바이트가 보낸 바이트다 — 데몬 클라이언트는 `executor_beat.wire` 그대로 보낸다."""
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true, "cancel": []}'

    def fake_urlopen(req, timeout=None, context=None):
        seen["data"] = req.data
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    body = {"proto": 1, "transcripts": [{"sid": "s", "offset": 0, "data": '한글 "따옴표" \\ \n'}]}
    executor.Client({"console": "http://127.0.0.1:9", "token": "wde_x", "ca": ""}).beat(body)
    assert seen["data"] == executor_beat.wire(body)


# ── 콘솔 받기(Task 6 의 `executor_api.beat`)와 맞물림 ──────────────────────

def _console_beat(body):
    import executor_api
    import tracker
    tracker.connect().close()
    return executor_api.beat("ex-1", json.loads(executor_beat.wire(body)))


def _mirror_row(sid):
    import tracker
    c = tracker.connect()
    try:
        return c.execute("SELECT data, end_offset, gap FROM transcript_mirror WHERE sid=?", (sid,)).fetchone()
    finally:
        c.close()


def test_console_mirror_rebuilds_file_from_increments(_paths):
    """여러 맥박에 나눠 실은 증분(한글·따옴표·역사선)을 콘솔 거울이 바이트 그대로 잇는다 — 바이트 offset 이 맞물린다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    text = "".join(json.dumps({"n": i, "t": '한글 "따옴표" \\ ' * 20}, ensure_ascii=False) + "\n" for i in range(80))
    _transcript(SID_A, text)
    offsets, beats = {}, 0
    while True:
        out = executor_beat.collect(_owned(SID_A), offsets, [], limit=20_000, now=NOW)
        assert _size(out["beat"]) <= 20_000
        assert _console_beat(out["beat"])["ok"] is True
        offsets = out["offsets"]
        beats += 1
        if not out["beat"]["transcripts"]:
            break
    row = _mirror_row(SID_A)
    assert beats > 3 and row["data"] == text and row["gap"] == 0
    assert row["end_offset"] == len(text.encode("utf-8"))


def test_console_mirror_marks_gap_after_skipped_line(_paths):
    """건너뛴 줄 뒤의 증분은 콘솔 거울에 `gap` 으로 남는다(가운데가 빠졌음을 화면이 안다)."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    small = json.dumps({"n": 1}) + "\n"
    _transcript(SID_A, small + json.dumps({"pad": "z" * 9000}) + "\n" + small)
    offsets = {}
    for _ in range(3):
        out = executor_beat.collect(_owned(SID_A), offsets, [], limit=4000, now=NOW)
        _console_beat(out["beat"])
        offsets = out["offsets"]
    row = _mirror_row(SID_A)
    assert row["data"] == small and row["gap"] == 1


# ── 데몬 배선(Task 8 의 `Daemon.beat_body`) ─────────────────────────────────

class _Beats:
    def __init__(self, fail=False):
        self.beats, self.fail = [], fail

    def beat(self, body):
        self.beats.append(json.loads(executor_beat.wire(body)))
        if self.fail:
            raise executor.NetError("down")
        return {"ok": True, "cancel": []}


def test_daemon_beat_carries_owned_sessions_and_advances_after_200(_paths):
    """장부의 발사 결과(launch·session·resume, result.id8)가 「띄운 세션」이다. offset 은 200 뒤에만 나아간다."""
    _register(_paths, SID_A, 11)
    _job(SID_A)
    first = td.lines([td.user("q")])
    _transcript(SID_A, first)
    j = executor.Journal(executor.JOURNAL)
    j.start(41, "launch", 9)
    j.result(41, "done", {"id8": SID_A[:8], "rc": 0})
    j.start(42, "oneshot", 9)
    j.result(42, "done", {"id8": ""})
    j.start(43, "stop", 9)
    j.result(43, "done", {"stopped": True})
    c = _Beats(fail=True)
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    assert d.beat_once() is False
    assert c.beats[0]["sessions"][0]["sid"] == SID_A and c.beats[0]["sessions"][0]["issue"] == 9
    assert c.beats[0]["sessions"][0]["work"] == 41
    assert d.offsets == {}                                  # 실패한 맥박은 offset 을 안 옮긴다
    c.fail = False
    assert d.beat_once() is True
    assert c.beats[1]["transcripts"][0]["offset"] == 0
    assert d.offsets == {SID_A: len(first.encode())} and d.live == 1
    assert d.beat_once() is True
    assert c.beats[2]["transcripts"] == []


def test_daemon_drop_removes_token_and_forgets_session(_paths, monkeypatch):
    """끝난 세션 — 마지막 증분을 실은 맥박이 200 이면 토큰 파일을 지우고(정본 5.3) 다음 맥박부터 싣지 않는다.
    데몬이 다시 떠도(장부를 다시 읽어도) 끝난 세션은 돌아오지 않는다."""
    _job(SID_A, state="done")
    _transcript(SID_A, td.lines([td.answer("끝")]))
    j = executor.Journal(executor.JOURNAL)
    j.start(51, "resume", 3)
    j.result(51, "done", {"id8": SID_A[:8], "ok": True})
    monkeypatch.setattr(executor_beat, "FINISH_GRACE_SEC", 0)
    executor._write_token(SID_A[:8], "wdt_x")
    tok = Path(config.SESSION_TOKEN_DIR) / SID_A[:8]
    assert tok.exists()
    c = _Beats()
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    for _ in range(executor_beat.ENDED_MISSES - 1):         # 연달아 안 보인 맥박이 문턱에 닿기 전엔 남는다
        assert d.beat_once() is True
        assert c.beats[-1]["sessions"][0]["live"] is None and tok.exists()
    assert c.beats[0]["transcripts"]
    assert d.beat_once() is True
    assert c.beats[-1]["sessions"][0]["live"] is False
    assert not tok.exists() and d.offsets == {} and d.misses == {} and d.pids == {}
    assert d.beat_once() is True
    assert c.beats[-1]["sessions"] == [] and c.beats[-1]["transcripts"] == []
    d2 = executor.Daemon({"max_sessions": 3}, client=c, journal=executor.Journal(executor.JOURNAL))
    assert d2.beat_once() is True
    assert c.beats[-1]["sessions"] == []


def test_run_one_records_issue_for_owned_session(_paths, monkeypatch):
    """발사 일의 이슈는 장부 시작 줄에 남아 맥박 세션 칸의 `issue` 가 된다."""
    monkeypatch.setattr(executor, "check", lambda item, conf: "")
    monkeypatch.setattr(executor, "_execute", lambda item, conf, journal=None: ("done", {"id8": "abcd0042"}))

    class _C:
        def report(self, wid, state, result, lease_sec=None):
            return {"ok": True, "state": state}

    j = executor.Journal(executor.JOURNAL)
    executor.run_one({"id": 42, "kind": "launch", "payload": {}, "issue_id": 1159}, {}, j, _C())
    assert j.owned() == {"abcd0042": {"work": 42, "issue": 1159, "at": j.seen(42)["t"]}}


def test_daemon_beat_survives_collect_failure(_paths, monkeypatch):
    """세션 칸 모으기가 깨져도 맥박은 장부만 싣고 간다 — `sessions` 칸이 없으니 콘솔은 세션 행·토큰을 그대로 둔다."""
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(executor_beat, "collect", boom)
    j = executor.Journal(executor.JOURNAL)
    j.result(61, "done", {})
    c = _Beats()
    d = executor.Daemon({"max_sessions": 3}, client=c, journal=j)
    d.live = 2
    assert d.beat_once() is True
    assert "sessions" not in c.beats[0] and c.beats[0]["journal"][0]["work"] == 61
    assert j.seen(61)["reported"] is True and d.live == 2


def test_journal_owned_sessions(_paths):
    j = executor.Journal(executor.JOURNAL)
    for wid, kind, state, res in ((1, "launch", "done", {"id8": "aaaa0001"}),
                                  (2, "session", "done", {"id8": "aaaa0002"}),
                                  (3, "resume", "done", {"id8": "aaaa0003"}),
                                  (4, "launch", "failed", {"id8": "aaaa0004"}),
                                  (5, "oneshot", "done", {"id8": ""}),
                                  (6, "launch", "done", {"id8": "../x"})):
        j.start(wid, kind, 70 + wid)
        j.result(wid, state, res)
    owned = j.owned()
    assert sorted(owned) == ["aaaa0001", "aaaa0002", "aaaa0003"]
    assert owned["aaaa0002"]["work"] == 2 and owned["aaaa0002"]["issue"] == 72 and owned["aaaa0002"]["at"]
    j.mark_ended(2)
    assert sorted(executor.Journal(executor.JOURNAL).owned()) == ["aaaa0001", "aaaa0003"]


# ── 픽스처 도우미 ─────────────────────────────────────────────────────────

def _where(sid, cwd):
    d = Path(os.environ["WATCHDOG_CODE_INBOX"]) / "where"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.json").write_text(json.dumps({"cwd": cwd, "event": "SessionStart", "pid": 1, "at": "t"}),
                                   encoding="utf-8")


def _delivered(sid, mid):
    d = Path(os.environ["WATCHDOG_CODE_INBOX"]) / sid / "delivered"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{mid}.json").write_text(json.dumps({"delivered_at": "t"}), encoding="utf-8")


# ── 붙음 칸(Task 10 고침 회차 1 — 팀 자동 정리의 attach 가드 재료) ─────────────

def test_session_attached_field_from_tmux_windows(_paths):
    """세션 칸 `attached` — 개인 모드 attach 가드와 같은 판정(`cc-<id8>` tmux 창구가 있나). 못 물어봤으면 null."""
    for pid, sid in ((11, SID_A), (12, SID_B)):
        _register(_paths, sid, pid)
        _job(sid)
    got = executor_beat.collect(_owned(SID_A, SID_B), {}, [], now=NOW, attached={SID_A[:8]})
    assert {s["sid"]: s["attached"] for s in got["beat"]["sessions"]} == {SID_A: True, SID_B: False}
    for kw in ({"attached": None}, {}):
        got = executor_beat.collect(_owned(SID_A, SID_B), {}, [], now=NOW, **kw)
        assert [s["attached"] for s in got["beat"]["sessions"]] == [None, None]


def test_tmux_attached_reads_cc_windows():
    run = (lambda rc, out: (lambda: (rc, out)))
    rows = f"cc-{SID_A[:8]}|1700000000|0\nwork|1700000000|1\ncc-nothex1|1|1\n"
    assert executor_beat.tmux_attached(run(0, rows)) == {SID_A[:8]}
    assert executor_beat.tmux_attached(run(1, "")) == set()               # tmux 서버 없음 — 붙은 창구도 없다
    assert executor_beat.tmux_attached(run(2, "")) is None                # 모르는 실패 — 모른다

    def missing():
        raise FileNotFoundError("tmux")

    def slow():
        raise executor_beat.subprocess.TimeoutExpired("tmux", 5)
    assert executor_beat.tmux_attached(missing) == set()                  # tmux 가 없는 머신 — 창구도 없다
    assert executor_beat.tmux_attached(slow) is None


def test_daemon_beat_carries_attached(_paths, monkeypatch):
    _register(_paths, SID_A, 11)
    _job(SID_A)
    j = executor.Journal(executor.JOURNAL)
    j.start(91, "launch", 3)
    j.result(91, "done", {"id8": SID_A[:8], "rc": 0})
    monkeypatch.setattr(executor_beat, "tmux_attached", lambda: {SID_A[:8]})
    d = executor.Daemon({"max_sessions": 3}, client=_Beats(), journal=j)
    assert d.beat_body()["sessions"][0]["attached"] is True
    monkeypatch.setattr(executor_beat, "tmux_attached", lambda: None)
    assert d.beat_body()["sessions"][0]["attached"] is None
