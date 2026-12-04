"""실행기 — 이어지는 일(멈춤·대화·되살리기)과 맥박이 그 세션의 계정 디렉터리를 본다(이슈 #1163 Task 6).

공용 실행기가 계정 디렉터리(`CLAUDE_CONFIG_DIR`)에 띄운 세션은 등록부·잡 폴더·데몬이 그 디렉터리에 갈린다.
홈 `~/.claude` 만 보면 그 세션이 「없음」으로 보여 끝남 처리되고 토큰 파일이 지워진다(Review Focus 1). 되살리기는
결정 D3(원래 계정이 후보면 그 계정, 아니면 고른 계정)를 따르고, 띄우기 전에 세션 기록이 그 계정 디렉터리에서
보이는지 본다(Review Focus 2 — 기록이 없는 디렉터리의 `--resume` 은 성공처럼 보이는 실패다).

홈 자리(등록부·기록)는 임시 폴더다 — 루트 conftest 의 env(`WATCHDOG_CLAUDE_SESSIONS`·`_PROJECTS`)는 계정 문맥보다
먼저라 여기서 지우고, 모듈 기본값(`DEFAULT_ROOT`·`DEFAULT_PROJECTS`)을 임시로 돌린다."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import claudedirs  # noqa: E402
import config  # noqa: E402
import dispatch  # noqa: E402
import executor  # noqa: E402
import executor_beat  # noqa: E402
import peersock  # noqa: E402
import pool  # noqa: E402
import sessguard  # noqa: E402
import transcript  # noqa: E402
from helpers import write_session  # noqa: E402

SID = "aaaa1111-2222-4333-8444-555555555555"
SID_H = "bbbb1111-2222-4333-8444-555555555555"      # 계정 없이 띄운 세션(홈)
ID8, ID8_H = SID[:8], SID_H[:8]
CWD = "/w/repo"
NOW = dt.datetime(2026, 10, 20, 12, 0, 0)
OLD = "2026-10-20T11:00:00"                         # 끝남 유예를 넘긴 발사 시각
BOOT = time.time() - 86400


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))
    for k in ("WATCHDOG_CLAUDE_SESSIONS", "WATCHDOG_CLAUDE_PROJECTS", "WATCHDOG_CLAUDE_JOBS"):
        monkeypatch.delenv(k, raising=False)
    home = tmp_path / "home"
    (home / "sessions").mkdir(parents=True)
    (home / "projects").mkdir()
    monkeypatch.setattr(sessguard, "DEFAULT_ROOT", str(home / "sessions"))
    monkeypatch.setattr(peersock, "DEFAULT_ROOT", str(home / "sessions"))
    monkeypatch.setattr(transcript, "DEFAULT_PROJECTS", str(home / "projects"))
    monkeypatch.setattr(transcript, "_PATH_MEMO", {})
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    monkeypatch.setattr(executor, "LAST_BEAT", str(tmp_path / "ex" / "last-beat"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tmp_path / "ex" / "session-tokens"))
    monkeypatch.setattr(dispatch, "_MACHINE_VALS", None)
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    monkeypatch.setattr(executor, "check", lambda item, conf: None)
    monkeypatch.setattr(executor_beat, "_USAGE_MEMO", {})
    monkeypatch.setattr(executor_beat, "_boot_time", lambda: BOOT)
    monkeypatch.setattr(executor_beat, "tmux_attached", lambda run=None: None)
    live = {}
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: live.get(pid))
    return {"home": home, "live": live}


def _iso(ts):
    return pool._iso(ts)


def _account(name, five=10, seven=10, *, sessions=True):
    """계정 디렉터리 — 실행용 사슬, 갓 읽은 사용량, `projects` 는 기준(홈) 심링크(결정 D2)."""
    cfg = pool.config_dir(name)
    os.makedirs(cfg, mode=0o700)
    os.makedirs(pool.read_dir(name), mode=0o700)
    with open(pool.exec_creds(name), "w") as f:
        json.dump({"claudeAiOauth": {"accessToken": "sk-ant-oat01-exec", "refreshToken": "r", "expiresAt": 0}}, f)
    with open(pool._usage_path(name), "w") as f:
        json.dump({"five_hour": five, "seven_day": seven, "resets": {}, "read_at": _iso(time.time()),
                   "tried_at": "", "error": ""}, f)
    os.symlink(transcript.DEFAULT_PROJECTS, os.path.join(cfg, "projects"))
    if sessions:
        os.makedirs(os.path.join(cfg, "sessions"))
    return cfg


def _register(env, root, sid, pid, sock=""):
    write_session(root, sid, pid=pid, proc_start="100", sock=sock)
    env["live"][pid] = "100"


def _transcript(sid=SID, cwd=CWD):
    d = os.path.join(transcript.DEFAULT_PROJECTS, cwd.replace("/", "-"))
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{sid}.jsonl")
    with open(p, "w") as f:
        f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
    return p


def _conf(**kw):
    c = {"console": "https://h.example.com/watchdog", "token": "wde_x", "ca": "", "max_sessions": 2,
         "allow_skip_perms": False, "wd_bin": "", "wd_dir": "", "ctx_cmd": "", "plugins": "", "repos": {},
         "unattended": True}
    c.update(kw)
    return c


def _journal(*launched):
    """(일 번호, id8, 계정) 줄마다 발사 결과를 적은 장부. 계정 None 은 풀 밖 발사."""
    j = executor.Journal(executor.JOURNAL)
    for wid, id8, acct in launched:
        j.start(wid, "launch", 5)
        j.result(wid, "done", {"id8": id8, **({"account": acct} if acct else {})})
    return j


def _no_refresh(monkeypatch):
    def boom(name, **kw):
        raise AssertionError(f"갓 읽은 값인데 {name} 를 다시 읽었다")
    monkeypatch.setattr(pool, "refresh", boom)


def _fake_resume(monkeypatch, ok=True):
    seen = []

    def fake(session_id, prompt, cwd):
        seen.append(claudedirs.current())
        return (ok, f"woke session {session_id[:8]}", session_id[:8] if ok else "", "")
    monkeypatch.setattr(dispatch, "_resume_now", fake)
    return seen


def _fake_run(monkeypatch, out="Stopped"):
    calls = []

    def fake(argv, **kw):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
    monkeypatch.setattr(dispatch.subprocess, "run", fake)
    return calls


# ── 중복 발사 검사(3.4 의 2겹) ──────────────────────────────────────────────

def test_live_bound_sees_account_registry(env):
    cfg = _account("acct-a")
    assert executor.live_bound([SID]) is None
    _register(env, os.path.join(cfg, "sessions"), SID, 4242)
    assert executor.live_bound([SID]) == ID8                 # 홈 등록부엔 없다 — 계정 등록부에서 본다
    _register(env, str(env["home"] / "sessions"), SID_H, 4343)
    assert executor.live_bound([SID_H]) == ID8_H            # 홈은 그대로 본다


def test_live_bound_account_without_sessions_dir_is_empty(env):
    """세션을 한 번도 안 띄운 계정(등록부 폴더 없음)은 「못 읽음」이 아니라 「없음」 — 발사를 다 막지 않는다."""
    _account("acct-a", sessions=False)
    assert executor.live_bound([SID]) is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root 는 권한 0 폴더도 읽는다")
def test_live_bound_unreadable_account_registry_closes(env):
    cfg = _account("acct-a")
    d = os.path.join(cfg, "sessions")
    os.chmod(d, 0)
    try:
        assert executor.live_bound([SID]) == "?"
    finally:
        os.chmod(d, 0o700)


# ── 맥박 ─────────────────────────────────────────────────────────────────

def _owned(*pairs):
    return {sid[:8]: {"work": n, "issue": 5, "sid": sid, "at": OLD} for n, sid in pairs}


def test_beat_reads_account_dir_registry(env):
    cfg = _account("acct-a")
    _register(env, os.path.join(cfg, "sessions"), SID, 4242)
    owned = _owned((1, SID))
    got = executor_beat.collect(owned, {}, [], now=NOW, accounts={ID8: cfg})
    assert got["beat"]["sessions"][0]["live"] is True and got["misses"] == {}
    # 홈만 보면 그 세션은 안 보인다 — 오늘의 결함(이 칸이 없으면 끝남으로 센다)
    assert executor_beat.collect(owned, {}, [], now=NOW)["misses"] == {ID8: 1}


def test_beat_account_dir_session_never_ends_while_live(env):
    cfg = _account("acct-a")
    _register(env, os.path.join(cfg, "sessions"), SID, 4242)
    misses = {}
    for _ in range(executor_beat.ENDED_MISSES + 1):
        got = executor_beat.collect(_owned((1, SID)), {}, [], now=NOW, misses=misses, accounts={ID8: cfg})
        misses = got["misses"]
        assert got["drop"] == [] and got["beat"]["sessions"][0]["live"] is True


def test_beat_reads_account_job_and_transcript(env):
    """잡 폴더와 세션 기록도 그 계정 문맥에서 읽는다 — 잡 폴더는 계정마다, 기록은 기준 심링크(D2)."""
    cfg = _account("acct-a")
    _register(env, os.path.join(cfg, "sessions"), SID, 4242)
    jd = os.path.join(cfg, "jobs", ID8)
    os.makedirs(jd)
    with open(os.path.join(jd, "state.json"), "w") as f:
        json.dump({"sessionId": SID, "cwd": CWD, "state": "working", "tempo": "active", "detail": "d"}, f)
    _transcript()
    got = executor_beat.collect(_owned((1, SID)), {}, [], now=NOW, accounts={ID8: cfg})
    s = got["beat"]["sessions"][0]
    assert (s["state"], s["detail"], s["cwd"]) == ("working", "d", CWD)
    assert got["beat"]["transcripts"] and got["beat"]["transcripts"][0]["sid"] == SID


@pytest.mark.skipif(os.geteuid() == 0, reason="root 는 권한 0 폴더도 읽는다")
def test_registry_error_isolated_per_account(env):
    """계정 A 의 등록부를 못 읽어도(권한 없음) 홈 세션의 「안 보임」 셈은 이어진다 — 셈은 계정마다 따로다."""
    cfg = _account("acct-a")
    sess = os.path.join(cfg, "sessions")
    os.chmod(sess, 0)
    owned = _owned((1, SID), (2, SID_H))
    misses = {}
    try:
        for _ in range(executor_beat.ENDED_MISSES):
            got = executor_beat.collect(owned, {}, [], now=NOW, misses=misses, accounts={ID8: cfg})
            misses = got["misses"]
    finally:
        os.chmod(sess, 0o700)
    assert got["drop"] == [ID8_H]                            # 홈 세션은 끝났다
    assert ID8 not in misses                                 # 못 물어본 계정의 세션은 세지 않았다
    live = {s["id8"]: s["live"] for s in got["beat"]["sessions"]}
    assert live == {ID8: None, ID8_H: False}


def test_removed_account_session_ends(env):
    """계정을 지운 뒤(`account remove` — 산 세션이 없어 허용) 장부에 남은 그 계정 세션은 끝남으로 넘어간다. 등록부
    폴더가 없는 계정은 「못 읽음」이 아니라 「없음」이다(`pool.running` 과 같은 규칙)."""
    cfg = _account("acct-a")
    shutil.rmtree(os.path.dirname(cfg))
    owned = _owned((1, SID))
    misses = {}
    for _ in range(executor_beat.ENDED_MISSES):
        got = executor_beat.collect(owned, {}, [], now=NOW, misses=misses, accounts={ID8: cfg})
        misses = got["misses"]
    assert got["drop"] == [ID8]
    assert got["beat"]["sessions"][0]["live"] is False


def test_account_without_sessions_dir_keeps_young_session(env):
    """반대 면 — 막 띄운 세션(등록부 폴더가 아직 안 생김)은 유예(`_young`) 안에서 끝남이 되지 않는다."""
    cfg = _account("acct-a", sessions=False)
    owned = {ID8: {"work": 1, "issue": 5, "sid": SID, "at": NOW.isoformat()}}
    misses = {}
    for _ in range(executor_beat.ENDED_MISSES + 1):
        got = executor_beat.collect(owned, {}, [], now=NOW, misses=misses, accounts={ID8: cfg})
        misses = got["misses"]
        assert got["drop"] == [] and got["beat"]["sessions"][0]["live"] is None


def test_beat_without_accounts_unchanged(env):
    _register(env, str(env["home"] / "sessions"), SID_H, 4343)
    for accounts in (None, {}):
        got = executor_beat.collect(_owned((2, SID_H)), {}, [], now=NOW, accounts=accounts)
        assert got["beat"]["sessions"][0]["live"] is True


class FakeClient:
    def __init__(self):
        self.beats = []

    def beat(self, body):
        self.beats.append(json.loads(json.dumps(body)))
        return {"ok": True, "cancel": []}


def test_daemon_beat_passes_session_accounts(env):
    """데몬은 장부의 `account` 로 세션마다 계정 디렉터리를 정해 맥박 모으기에 넘긴다."""
    cfg = _account("acct-a")
    _register(env, os.path.join(cfg, "sessions"), SID, 4242)
    _register(env, str(env["home"] / "sessions"), SID_H, 4343)
    j = _journal((1, ID8, "acct-a"), (2, ID8_H, None))
    d = executor.Daemon(_conf(), client=FakeClient(), journal=j)
    assert d.beat_once() is True
    live = {s["id8"]: s["live"] for s in d.client.beats[-1]["sessions"]}
    assert live == {ID8: True, ID8_H: True}


# ── 멈춤·대화 ─────────────────────────────────────────────────────────────

def test_stop_uses_account_env(env, monkeypatch):
    cfg = _account("acct-a")
    j = _journal((1, ID8, "acct-a"), (2, ID8_H, None))
    calls = _fake_run(monkeypatch)
    state, _r = executor._execute({"id": 3, "kind": "stop", "payload": {"bg_id": ID8}}, _conf(), j)
    assert state == "done" and f"CLAUDE_CONFIG_DIR={cfg}" in calls[-1]
    state, _r = executor._execute({"id": 4, "kind": "stop", "payload": {"bg_id": ID8_H}}, _conf(), j)
    assert state == "done" and not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in calls[-1])   # 풀 밖 세션
    assert claudedirs.current() is None


def test_stop_if_alive_checks_new_generation_in_its_account(env, monkeypatch):
    """이어달리기의 늦춘 정지 — 새 세대가 다른 계정에 떴으면 그 계정의 `claude agents` 로 산 것을 본다."""
    cfg_a, cfg_b = _account("acct-a"), _account("acct-b")
    new = "cccc1111"
    j = _journal((1, ID8, "acct-a"), (2, new, "acct-b"))
    calls = []

    def fake(argv, **kw):
        calls.append(list(argv))
        if "agents" in argv:
            ok = f"CLAUDE_CONFIG_DIR={cfg_b}" in argv
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps([{"id": new}] if ok else []), stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="Stopped", stderr="")
    monkeypatch.setattr(dispatch.subprocess, "run", fake)
    monkeypatch.setattr(dispatch, "agents", lambda: dispatch.claude_run.parse_agents(
        fake(dispatch.claude_run.agents_argv()).stdout))
    item = {"id": 3, "kind": "stop", "payload": {"bg_id": ID8, "if_alive": new}}
    state, result = executor._execute(item, _conf(), j)
    assert state == "done", result
    assert f"CLAUDE_CONFIG_DIR={cfg_a}" in calls[-1] and "stop" in calls[-1]


def test_chat_socket_looks_up_in_account_registry(env, monkeypatch):
    cfg = _account("acct-a")
    _register(env, os.path.join(cfg, "sessions"), SID, 4242, sock="/tmp/x.sock")
    j = _journal((1, ID8, "acct-a"))
    posted = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posted.append((sock, claudedirs.current())))
    item = {"id": 3, "kind": "chat", "payload": {"sid": SID, "text": "hi", "resume_cwd": CWD, "revive": True}}
    state, result = executor._execute(item, _conf(), j)
    assert (state, result) == ("done", {"mode": "socket"})
    assert posted == [("/tmp/x.sock", cfg)]


# ── 되살리기(결정 D3) ─────────────────────────────────────────────────────

def _resume_item(wid=3):
    return {"id": wid, "kind": "resume", "payload": {"session_id": SID, "prompt": "go", "cwd": CWD}}


def test_resume_keeps_original_when_candidate(env, monkeypatch):
    cfg_a = _account("acct-a", 30, 30)
    _account("acct-b", 5, 5)                                 # 고르기라면 이쪽이지만 원래 계정이 후보다
    _transcript()
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    state, result = executor._execute(_resume_item(), _conf(), _journal((1, ID8, "acct-a")))
    assert state == "done" and seen == [cfg_a] and result["account"] == "acct-a"


def test_resume_moves_when_original_near(env, monkeypatch):
    _account("acct-a", 85, 10)                               # 원래 계정이 문턱(80) 이상 — near
    cfg_b = _account("acct-b", 5, 5)
    _transcript()
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    j = _journal((1, ID8, "acct-a"))
    state, result = executor._execute(_resume_item(), _conf(), j)
    assert state == "done" and seen == [cfg_b] and result["account"] == "acct-b"
    j.start(3, "resume")
    j.result(3, state, result)
    assert j.account_of(ID8) == "acct-b"                     # 다음 멈춤·맥박은 새 계정을 본다


def test_resume_held_when_no_candidate(env, monkeypatch):
    _account("acct-a", 95, 10)
    _transcript()
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    state, result = executor._execute(_resume_item(), _conf(), _journal((1, ID8, "acct-a")))
    assert state == "held" and result["held"] == "pool-exhausted" and seen == []


def test_resume_refuses_without_transcript(env, monkeypatch):
    """기록이 없는 디렉터리로 resume 하면 CLI 가 새 세션을 띄우고 성공처럼 보인다 — 띄우기 전에 거절한다."""
    _account("acct-a")
    _transcript(cwd="/w/other")                              # 다른 폴더의 기록은 이 cwd 의 기록이 아니다
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    state, result = executor._execute(_resume_item(), _conf(), _journal((1, ID8, "acct-a")))
    assert (state, result) == ("refused", {"reason": "세션 기록이 그 계정 디렉터리에 없다"})
    assert seen == []                                        # 띄우지 않았다 — 고아 세션도 없다


def test_resume_hand_launched_session_picks(env, monkeypatch):
    """장부에 계정이 없는 세션(사람이 손으로 띄움·풀 이전)도 공용 실행기에서는 고른 계정으로 이어 띄운다."""
    cfg = _account("acct-a")
    _transcript()
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    state, result = executor._execute(_resume_item(), _conf(), _journal())
    assert state == "done" and seen == [cfg] and result["account"] == "acct-a"


def test_chat_revive_uses_d3_and_checks_transcript(env, monkeypatch):
    _account("acct-a", 85, 10)
    cfg_b = _account("acct-b", 5, 5)
    _no_refresh(monkeypatch)
    seen = _fake_resume(monkeypatch)
    j = _journal((1, ID8, "acct-a"))
    item = {"id": 3, "kind": "chat", "payload": {"sid": SID, "text": "hi", "resume_cwd": CWD, "revive": True}}
    state, result = executor._execute(item, _conf(), j)
    assert state == "refused" and seen == []
    _transcript()
    state, result = executor._execute(item, _conf(), j)
    assert state == "done" and result["mode"] == "resume" and seen == [cfg_b] and result["account"] == "acct-b"


def test_chat_not_revive_no_pool(env, monkeypatch):
    """되살림이 허용되지 않은 대화는 고르지 않는다 — 처리기 거절 그대로."""
    _account("acct-a")
    seen = _fake_resume(monkeypatch)
    item = {"id": 3, "kind": "chat", "payload": {"sid": SID, "text": "hi", "resume_cwd": CWD, "revive": False}}
    state, result = executor._execute(item, _conf(), _journal((1, ID8, "acct-a")))
    assert (state, result) == ("refused", {"reason": dispatch.NO_LIVE_SESSION}) and seen == []


def test_personal_resume_unchanged(env, monkeypatch):
    """계정 디렉터리도 장부 계정도 없으면 지금 그대로 — 문맥 없이, 기록 확인 없이."""
    seen = _fake_resume(monkeypatch)
    state, result = executor._execute(_resume_item(), _conf(unattended=False), _journal((1, ID8, None)))
    assert state == "done" and seen == [None] and "account" not in result
    state, result = executor._execute(_resume_item(4), _conf(), None)
    assert state == "done" and seen == [None, None] and "account" not in result
