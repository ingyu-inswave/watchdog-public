"""`team-sync` 스레드의 한 바퀴(이슈 #2294 판 C 작업 5, spec 3.7·3.8) — 끊김 바탕 함수 자체의 시험은 `test_teampush.py`
(작업 4)에 있고, 여기는 바퀴의 차례(거절 → 다시 받기 → 끊김 → 보내기 → 받기 → 본문)와 스레드·콘솔 배선만 잰다."""
import ast
import datetime
import importlib.machinery
import importlib.util
import inspect
import json
import os
import threading
import time

import pytest

import config
import console
import notifications
import notify
import team_fixture
import team_page
import teamapi
import teamsync
import tracker
import helpers
from helpers import LiveConsole

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"
T0 = datetime.datetime(2026, 12, 5, 10, 0, 0)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _t(sec):
    return T0 + datetime.timedelta(seconds=sec)


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    tracker.setting_set(c, "team.caught_up", "1")
    tracker.setting_set(c, "team.srv.cs_api", "ok")      # 팀 값 사본 채우기(`teamset.fill`)는 `test_teamset.py` 가 잰다 — 여기서는 바퀴의 망 차례만 센다
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _events():
    teamsync._SYNC_NOW.clear()
    teamsync._WAKE.clear()
    yield
    teamsync._SYNC_NOW.clear()
    teamsync._WAKE.clear()


def _issue_data(**kw):
    base = {"id": TEAM, "title": "새 제목", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "alice", "created_login": "bob", "closed_login": "",
            "created": T0.strftime(TS), "updated": T0.strftime(TS), "done_at": None, "src_kind": "web",
            "src_detail": "", "sync_seq": 3}
    return base | kw


EMPTY = {"after": 0, "next": 0, "head": 0, "more": False, "changes": []}


def _edit(conn):
    conn.execute("UPDATE issue SET title='새 제목' WHERE id=?", (TEAM,))
    conn.commit()


def _paths(api):
    return [(c[0], c[1]) for c in api.calls]


def _states(conn):
    return [r[0] for r in conn.execute("SELECT state FROM sync_outbox ORDER BY id")]


# ── 한 바퀴의 차례 ────────────────────────────────────────────────────

def test_off_when_not_joined(monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    c = tracker.connect()
    try:
        assert teamsync.run_cycle(c) == "off"
    finally:
        c.close()
    assert api.calls == []


def test_success_clears_down_and_pushes_now(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _edit(conn)
    teamsync.mark_down(conn, now=T0)
    assert teamsync.run_cycle(conn, now=_t(1)) == "down"
    assert api.calls == []
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(), "fields": ["title"]})
    api.on("GET", "/changes", 200, EMPTY)
    assert teamsync.run_cycle(conn, now=_t(6)) == "ok"
    assert _paths(api) == [("POST", f"/issues/{TEAM}"), ("GET", "/changes")]      # 보내자마자 받는다
    assert _states(conn) == ["done"]
    assert teamsync.setting(conn, "team.down_until") == "" and teamsync.setting(conn, "team.down_tries") == ""


def test_cycle_rereads_running_team_job(conn, monkeypatch):
    """팀 작업이 사본에 「도는 중」이면 받기 바퀴가 1분에 한 번 목록을 다시 읽어 끝남을 싣는다(이슈 #20427) — 도는 작업이 없으면
    목록을 부르지 않는다."""
    import teamjobs
    tj = {"id": 9, "repo": "rk", "key": "update", "name": "자기 갱신", "unit": "u.service", "timeout_s": 600, "note": "",
          "enabled": 1, "last_result": "ok", "last_at": "2026-12-05T10:01:00", "prev_result": None, "schedules": [],
          "created_at": "", "updated_at": "", "running_since": None, "run_now_at": None, "overdue_slot": None}
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, EMPTY)
    api.on("GET", "/teamjobs", 200, {"jobs": [tj]})
    teamjobs.store(conn, tj | {"running_since": "2026-12-05T10:00:01", "last_at": "2026-12-05T09:51:00"})
    conn.commit()
    assert teamsync.run_cycle(conn, now=_t(90)) == "ok"
    assert ("GET", "/teamjobs") in _paths(api)
    assert teamjobs.one(conn, 9)["state"] == "on" and teamjobs.one(conn, 9)["last_at"] == "2026-12-05T10:01:00"
    n = len(api.calls)
    assert teamsync.run_cycle(conn, now=_t(200)) == "ok"
    assert ("GET", "/teamjobs") not in _paths(api)[n:]                              # 도는 작업이 없으면 안 부른다


def test_resync_flag_checked_before_push(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _edit(conn)
    api.on("POST", f"/issues/{TEAM}", 410, {"error": "epoch_changed", "message": "새 세대", "epoch": "e1"})
    api.on("POST", f"/issues/{TEAM}", 200, {"issue": _issue_data(), "fields": ["title"]})
    api.on("GET", "/changes", 200, EMPTY)
    assert teamsync.run_cycle(conn, now=_t(0)) == "stopped"
    assert _paths(api) == [("POST", f"/issues/{TEAM}")]                            # 같은 바퀴에서 받지 않는다
    assert teamsync.run_cycle(conn, now=_t(2)) == "resync"
    assert _paths(api)[1:] == [("GET", "/changes")] and api.calls[1][3]["after"] == 0
    assert teamsync.setting(conn, "team.resync") == "" and _states(conn) != ["done"]
    assert teamsync.run_cycle(conn, now=_t(4)) == "ok"
    assert _paths(api)[2] == ("POST", f"/issues/{TEAM}") and _states(conn) == ["done"]


def test_refused_state_calls_probe_stub(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    probes = []                                     # 확인 자체(작업 11)는 test_team_refused_leave.py 가 잰다
    monkeypatch.setattr(teamsync, "probe_me", lambda c, **kw: probes.append(c) or False)
    teamsync.on_refused(conn, 401, now=T0)
    assert teamsync.run_cycle(conn, now=_t(10)) == "refused" and probes == []
    assert teamsync.run_cycle(conn, now=_t(teamsync.RECHECK_SEC)) == "refused" and probes == [conn]
    teamsync.on_refused(conn, 426, now=T0)
    assert teamsync.run_cycle(conn, now=_t(teamsync.RECHECK_SEC + 1)) == "upgrade"
    assert api.calls == []
    tracker.setting_set(conn, "team.state", "left")
    assert teamsync.run_cycle(conn, now=_t(0)) == "left"


def test_no_wait_while_down(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    _edit(conn)
    teamsync.mark_down(conn, now=T0)
    teamsync.request_sync()
    for sec in (0, 1, 2, 3, 4):
        assert teamsync.run_cycle(conn, now=_t(sec)) == "down"
    assert len(api.calls) == 0


def test_pull_every_30s_or_on_request(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, EMPTY)
    assert teamsync.run_cycle(conn, now=_t(0)) == "ok"
    assert len(api.calls) == 1                                                      # 처음 — 받은 적이 없다
    assert teamsync.setting(conn, "team.last_pull") == _t(0).strftime(TS)
    teamsync.run_cycle(conn, now=_t(10))
    assert len(api.calls) == 1
    teamsync.request_sync()
    assert teamsync._WAKE.is_set()
    teamsync.run_cycle(conn, now=_t(12))
    assert len(api.calls) == 2 and not teamsync._SYNC_NOW.is_set()                 # 「지금 맞추기」
    teamsync.run_cycle(conn, now=_t(40))
    assert len(api.calls) == 2
    teamsync.run_cycle(conn, now=_t(42))
    assert len(api.calls) == 3                                                      # 30초 지났다


def test_cycle_fetches_due_bodies(conn, monkeypatch):
    import teampull
    team_fixture.FakeApi(monkeypatch).on("GET", "/changes", 200, EMPTY)
    calls = []
    monkeypatch.setattr(teampull, "fetch_due", lambda c, **kw: calls.append(c) or 0)
    teamsync.run_cycle(conn, now=_t(0))
    assert calls == [conn]


# ── 사본 DB(이슈 #20029) ──────────────────────────────────────────────

def test_copy_db_never_talks_to_the_team_server(conn, monkeypatch):
    """운영 DB 를 떠 간 사본에는 합류 설정이 그대로 있고 토큰 파일도 같다 — 루프백이 아닌 서버면 바퀴도, 거절 뒤 확인도, 다시
    받기도, 서버 먼저 쓰기도, 합류도 망을 부르지 않는다. 보낼 칸과 끊김 표시는 그대로다."""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, EMPTY)
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example.test/watchdog")
    _edit(conn)
    for key, value in (("team.state", "ok"), ("team.state", "refused"), ("team.resync", "1")):
        tracker.setting_set(conn, key, value)
        assert teamsync.run_cycle(conn, now=_t(0)) == "copy"
    tracker.setting_set(conn, "team.state", "ok")
    r = teamsync.remote_first(conn, "POST", "/issues", op_id="x", json_bytes=b"{}")
    assert not r.ok and r.reason == "down"                   # 못 닿은 콘솔과 같은 길 — 로컬 일은 그대로 돈다
    rc, lines = teamsync.join(conn)
    assert rc == 1 and "사본 DB" in lines[0]
    assert api.calls == [] and _states(conn) == ["pending"]
    assert teamsync.setting(conn, "team.down_tries") == ""
    st = teamsync.status(conn)
    assert (st["state"], st["state_label"]) == ("copy", "사본") and "사본 DB" in team_page.render(conn, token="t")


def test_live_db_and_loopback_server_still_sync(conn, monkeypatch):
    """운영 자리의 DB 는 바깥 서버와, 그 밖의 DB 는 루프백 서버와 그대로 맞춘다(`tests/live/sync-e2e.sh` 의 콘솔 A·B)."""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, EMPTY)
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:9/watchdog")
    assert teamsync.run_cycle(conn, now=_t(0)) == "ok"
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example.test/watchdog")
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)
    assert teamsync.run_cycle(conn, now=_t(60)) == "ok" and len(api.calls) == 2
    assert teamsync.status(conn, now=_t(60))["state"] == "ok"


# ── 스레드 ────────────────────────────────────────────────────────────

def test_thread_survives_exception(monkeypatch):
    rounds = []

    def cycle(c, now=None):
        rounds.append(c)
        if len(rounds) == 1:
            raise RuntimeError("한 바퀴가 터졌다")
        return "off"
    monkeypatch.setattr(teamsync, "run_cycle", cycle)
    monkeypatch.setattr(teamsync, "POLL_SEC", 0.01)
    stop = threading.Event()
    th = teamsync.start_thread(stop=stop)
    try:
        assert th.name == "team-sync" and th.daemon
        deadline = time.time() + 5
        while len(rounds) < 3 and time.time() < deadline:
            time.sleep(0.01)
        assert len(rounds) >= 3 and th.is_alive()
    finally:
        stop.set()
        teamsync.wake()
        th.join(5)
    assert not th.is_alive()


def test_wake_cuts_the_wait(monkeypatch):
    rounds = []
    monkeypatch.setattr(teamsync, "run_cycle", lambda c, now=None: rounds.append(1) or "off")
    monkeypatch.setattr(teamsync, "POLL_SEC", 30)
    stop = threading.Event()
    th = teamsync.start_thread(stop=stop)
    try:
        deadline = time.time() + 5
        while not rounds and time.time() < deadline:
            time.sleep(0.01)
        teamsync.wake()
        while len(rounds) < 2 and time.time() < deadline:
            time.sleep(0.01)
        assert len(rounds) == 2
    finally:
        stop.set()
        teamsync.wake()
        th.join(5)


# ── 콘솔·CLI 배선 ─────────────────────────────────────────────────────

def test_console_registers_team_sync_thread(monkeypatch):
    fn = next(n for n in ast.parse(inspect.getsource(console)).body
              if isinstance(n, ast.FunctionDef) and n.name == "main")
    order = [n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "_team_sync" in order and order.index("_team_sync") == order.index("_local_queue") + 1
    started = []
    monkeypatch.setattr(teamsync, "start_thread", lambda: started.append(1) or "th")
    assert helpers._REAL_TEAM_SYNC() == "th" and started == [1]      # autouse `_no_console_threads` 가 덮은 진짜


def test_post_wakes_team_sync(monkeypatch):
    """콘솔 안의 쓰기 길은 요청 끝에서 한 번 깨운다(`do_POST` 의 `finally`)."""
    src = inspect.getsource(console.Handler.do_POST)
    assert "teamsync.wake()" in src.split("finally:", 1)[1]


def test_post_team_sync_route(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as lc:
        code, _h, raw = lc.request("POST", "/team/sync", {"X-Watchdog-Token": "tok"}, b"")
        assert code == 200 and json.loads(raw) == {"ok": True}
        assert teamsync._SYNC_NOW.is_set()
        teamsync._SYNC_NOW.clear()
        code, _h, _raw = lc.request("POST", "/team/sync", {"X-Watchdog-Token": "bad"}, b"")
        assert code == 403 and not teamsync._SYNC_NOW.is_set()


def test_bin_team_sync_posts(monkeypatch, capsys):
    loader = importlib.machinery.SourceFileLoader("bin_team", os.path.join(ROOT, "bin", "team"))
    spec = importlib.util.spec_from_loader("bin_team", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    sent = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true}'

    monkeypatch.setattr(config, "cli_request", lambda name, path, **kw: sent.append((name, path, kw)) or Resp())
    assert mod.main(["sync"]) == 0
    assert sent == [("team", "/team/sync", {"data": b"", "method": "POST"})]


def test_team_notify_kind():
    assert "team" in notify.KINDS and notifications.KIND_LABEL["team"] == "팀"
