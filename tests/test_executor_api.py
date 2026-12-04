"""팀 콘솔 P4 Task 5 — 실행기 끝점(hello·긴 끌어오기·결과·bye·저장소 묶기)과 진입의 경로 좁히기(이슈 #1159).

진짜 소켓의 콘솔(`LiveConsole`)에 실행기 토큰 헤더로 찌른다. 개인 모드는 이 끝점이 없다(404, 지금과 같은 응답).
"""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import executor_api
import people
import repos
import sesstoken
import tracker
import work
from helpers import LiveConsole

TOKEN = "executor-api-token"
MINIMAL = 'schema = 1\n\n[repo]\nbase = "develop"\n\n[gate]\ncmd = ["bin/t"]\n'
ENDPOINTS = (("GET", "/api/executor/work?free=1"), ("POST", "/api/executor/hello"),
             ("POST", "/api/executor/work/1"), ("POST", "/api/executor/bye"),
             ("POST", "/api/executor/repo"), ("POST", "/api/executor/default"))


def _guard(monkeypatch, lc):
    """밖으로 나가는 길(자식 프로세스·남의 소켓)을 막는다 — `test_team_gate` 의 픽스처와 같다."""
    def _no_proc(*a, **kw):
        raise OSError("executor api: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"executor api: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        yield lc


@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.connect().close()
    lc = LiveConsole()
    _guard(monkeypatch, lc)
    with lc:
        yield lc


def _executor(login="alice", name="laptop"):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role="member")
        eid, tok = people.executor_new(c, uid, name)
    finally:
        c.close()
    return uid, eid, tok


def _call(lc, method, path, tok, body=None):
    hdrs = {"X-Watchdog-Token": tok} if tok else {}
    raw = b""
    if body is not None:
        raw = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    status, _h, text = lc.request(method, path, headers=hdrs, body=raw)
    try:
        obj = json.loads(text)
    except ValueError:
        obj = text
    return status, obj


def _enqueue(eid, kind="launch", payload=None, *, requested_by="", issue_id=None):
    c = tracker.connect()
    try:
        return work.enqueue(c, kind, payload or {"prompt": "hi"}, executor_id=eid, issue_id=issue_id,
                            requested_by=requested_by)
    finally:
        c.close()


def _row(sql, args=()):
    c = tracker.connect()
    try:
        r = c.execute(sql, args).fetchone()
        return dict(r) if r is not None else None
    finally:
        c.close()


def _poll_in_thread(lc, tok, free=1):
    out = {}

    def go():
        t0 = time.monotonic()
        out["resp"] = _call(lc, "GET", f"/api/executor/work?free={free}", tok)
        out["at"] = time.monotonic()
        out["took"] = out["at"] - t0
    th = threading.Thread(target=go, daemon=True)
    th.start()
    return th, out


# ── 개인 모드: 끝점이 없다 ────────────────────────────────────────────────

def test_personal_mode_executor_api_404(personal):
    for method, path in ENDPOINTS:
        for tok in ("", TOKEN):
            status, _h, body = personal.request(method, path,
                                                headers={"X-Watchdog-Token": tok} if tok else {},
                                                body=b"{}")
            assert status == 404, (method, path, tok, status)
            assert "없는 주소다" in body, (method, path)


# ── hello·bye ─────────────────────────────────────────────────────────────

def test_hello_records_and_requires_proto1(team):
    _uid, eid, tok = _executor()
    c = tracker.connect()
    c.execute("UPDATE executor SET bye_at='2026-01-01T00:00:00' WHERE id=?", (eid,))
    c.commit()
    c.close()
    hello = {"proto": 2, "version": "x", "wd_bin": "/b", "docker": False, "max_sessions": 2,
             "allow_skip_perms": False, "repos": ["k"]}
    status, obj = _call(team, "POST", "/api/executor/hello", tok, hello)
    assert status == 409 and "error" in obj
    hello["proto"] = 1
    status, obj = _call(team, "POST", "/api/executor/hello", tok, hello)
    assert status == 200 and obj == {"ok": True, "executor": eid, "proto": 1, "unattended": False,
                                    "pool": {"five_hour_max": 80.0, "seven_day_max": 90.0, "off": [],
                                             "unattended": False}}
    row = _row("SELECT hello, last_beat, bye_at FROM executor WHERE id=?", (eid,))
    assert json.loads(row["hello"])["version"] == "x"
    assert json.loads(row["hello"])["repos"] == ["k"]
    assert row["last_beat"] and row["bye_at"] == ""
    status, obj = _call(team, "POST", "/api/executor/hello", tok, {"proto": 1, "max_sessions": "two"})
    assert status == 400


def test_hello_reply_carries_unattended(team):
    """공용 실행기(`unattended=1`)면 hello 답이 그 값을 싣는다 — 데몬이 계정 풀을 켤지 이것으로 안다(#1163)."""
    _uid, eid, tok = _executor()
    c = tracker.connect()
    c.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
    c.commit()
    c.close()
    status, obj = _call(team, "POST", "/api/executor/hello", tok, {"proto": 1})
    assert status == 200 and obj["unattended"] is True


def test_hello_records_skip_perm_prompt_ok(team):
    """`skip_perm_prompt_ok`(이슈 #1267 T7)는 참거짓 칸 — 실으면 적고, 옛 실행기(칸 없음)면 hello 에 칸이 없다(모름)."""
    _uid, eid, tok = _executor()
    status, _obj = _call(team, "POST", "/api/executor/hello", tok, {"proto": 1})
    assert status == 200
    assert "skip_perm_prompt_ok" not in json.loads(_row("SELECT hello FROM executor WHERE id=?", (eid,))["hello"])
    status, _obj = _call(team, "POST", "/api/executor/hello", tok, {"proto": 1, "skip_perm_prompt_ok": True})
    assert status == 200
    assert json.loads(_row("SELECT hello FROM executor WHERE id=?", (eid,))["hello"])["skip_perm_prompt_ok"] is True
    status, obj = _call(team, "POST", "/api/executor/hello", tok, {"proto": 1, "skip_perm_prompt_ok": "yes"})
    assert status == 400 and "skip_perm_prompt_ok" in obj["error"]


def test_default_sets_self_as_owner_default(team):
    """`POST /api/executor/default`(이슈 #1267 T8) — 토큰의 실행기를 그 주인의 기본 실행기로. 몸의 id 는 믿지 않는다."""
    uid, eid_a, tok_a = _executor("alice", "a")
    c = tracker.connect()
    try:
        eid_b, tok_b = people.executor_new(c, uid, "b")
        eid_c, _tok_c = people.executor_new(c, people.add(c, "bob", role="member"), "c")
    finally:
        c.close()
    status, obj = _call(team, "POST", "/api/executor/default", tok_b, {"executor": eid_c})
    assert status == 200 and obj == {"ok": True, "executor": eid_b}
    assert _row("SELECT default_executor FROM user WHERE id=?", (uid,))["default_executor"] == eid_b
    status, obj = _call(team, "POST", "/api/executor/default", tok_a, {})
    assert status == 200 and obj["executor"] == eid_a
    assert _row("SELECT default_executor FROM user WHERE id=?", (uid,))["default_executor"] == eid_a
    status, _obj = _call(team, "GET", "/api/executor/default", tok_a)
    assert status == 404


def test_default_refuses_over_connected_default(team):
    """닿은 살아 있는 기본이 있으면 실행기 토큰으로는 못 바꾼다(409) — 새어 나간 토큰 하나가 발사를 돌리지 못하게."""
    uid, eid_a, tok_a = _executor("alice", "a")
    c = tracker.connect()
    try:
        eid_b, tok_b = people.executor_new(c, uid, "b")
    finally:
        c.close()
    assert _call(team, "POST", "/api/executor/default", tok_a, {})[0] == 200
    assert _call(team, "POST", "/api/executor/hello", tok_a, {"proto": 1})[0] == 200
    status, obj = _call(team, "POST", "/api/executor/default", tok_b, {})
    assert status == 409 and "/setup" in obj["error"] and "기본으로" in obj["error"]
    assert _row("SELECT default_executor FROM user WHERE id=?", (uid,))["default_executor"] == eid_a
    assert eid_b not in obj["error"]


def test_bye_sets_bye_at(team):
    _uid, eid, tok = _executor()
    status, obj = _call(team, "POST", "/api/executor/bye", tok, {})
    assert status == 200 and obj == {"ok": True}
    assert _row("SELECT bye_at FROM executor WHERE id=?", (eid,))["bye_at"]


# ── 긴 끌어오기 ───────────────────────────────────────────────────────────

def test_poll_returns_immediately_when_queued(team):
    uid, eid, tok = _executor()
    wid = _enqueue(eid, "stop", {"sid": "s"}, requested_by=str(uid), issue_id=7)
    t0 = time.monotonic()
    status, obj = _call(team, "GET", "/api/executor/work?free=1", tok)
    assert time.monotonic() - t0 < 0.5
    assert status == 200
    (w,) = obj["work"]
    assert w["id"] == wid and w["kind"] == "stop" and w["payload"] == {"sid": "s"}
    assert w["issue_id"] == 7 and w["lease_until"]
    assert set(w) == {"id", "kind", "payload", "issue_id", "lease_until"}
    assert _row("SELECT state FROM work WHERE id=?", (wid,))["state"] == "leased"


def test_poll_holds_then_empty(team, monkeypatch):
    monkeypatch.setattr(executor_api, "HOLD_SEC", 1)
    _uid, _eid, tok = _executor()
    t0 = time.monotonic()
    status, obj = _call(team, "GET", "/api/executor/work?free=1", tok)
    took = time.monotonic() - t0
    assert status == 200 and obj == {"work": []}
    assert 0.9 <= took < 2.5, took


def test_poll_respects_free_for_launch_kinds(team):
    uid, eid, tok = _executor()
    _enqueue(eid, "launch", requested_by=str(uid))
    sid = _enqueue(eid, "stop", {"sid": "s"}, requested_by=str(uid))
    status, obj = _call(team, "GET", "/api/executor/work?free=0", tok)
    assert status == 200 and [w["id"] for w in obj["work"]] == [sid]
    status, obj = _call(team, "GET", "/api/executor/work?free=x", tok)
    assert status == 400


def test_enqueue_from_other_process_wakes_within_2s(team, monkeypatch):
    monkeypatch.setattr(executor_api, "HOLD_SEC", 10)
    _uid, eid, tok = _executor()
    th, out = _poll_in_thread(team, tok)
    time.sleep(0.4)
    raw = sqlite3.connect(tracker.DB_PATH)          # 다른 프로세스 꼴 — WAKE 를 모른다
    now = work._now()
    raw.execute("INSERT INTO work(executor_id,kind,payload,state,priority,requested_by,created,updated)"
                " VALUES(?,?,?,'queued',0,'',?,?)", (eid, "stop", '{"sid":"s"}', now, now))
    raw.commit()
    raw.close()
    put = time.monotonic()
    th.join(5)
    assert not th.is_alive()
    status, obj = out["resp"]
    assert status == 200 and len(obj["work"]) == 1
    assert out["at"] - put < 2.0


def test_second_poll_releases_first(team, monkeypatch):
    monkeypatch.setattr(executor_api, "HOLD_SEC", 10)
    uid, eid, tok = _executor()
    th1, out1 = _poll_in_thread(team, tok)
    time.sleep(0.4)
    second = time.monotonic()
    th2, out2 = _poll_in_thread(team, tok)
    th1.join(3)
    assert not th1.is_alive()
    assert out1["resp"] == (200, {"work": []})
    assert out1["at"] - second < 1.0
    time.sleep(0.2)
    wid = _enqueue(eid, "stop", {"sid": "s"}, requested_by=str(uid))   # 두 번째 끌어오기는 계속 붙들려 있다
    th2.join(3)
    assert not th2.is_alive()
    assert [w["id"] for w in out2["resp"][1]["work"]] == [wid]


def test_session_token_only_in_response(team):
    uid, eid, tok = _executor()
    wid = _enqueue(eid, "launch", {"prompt": "go"}, requested_by=str(uid), issue_id=3)
    status, obj = _call(team, "GET", "/api/executor/work?free=1", tok)
    assert status == 200
    (w,) = obj["work"]
    assert w["payload"]["token"].startswith("wdt_")
    assert w["payload"]["prompt"] == "go"
    stored = _row("SELECT payload FROM work WHERE id=?", (wid,))["payload"]
    assert "wdt_" not in stored and "token" not in json.loads(stored)
    st = _row("SELECT * FROM session_token WHERE work_id=?", (wid,))
    assert st["user_id"] == uid and st["executor_id"] == eid and st["issue_id"] == 3
    assert st["hash"] != w["payload"]["token"]


def test_session_token_without_person_is_claude_row(team):
    _uid, eid, tok = _executor()
    for who in ("", "batch:nightly"):
        wid = _enqueue(eid, "session", {"prompt": "go"}, requested_by=who)
        status, obj = _call(team, "GET", "/api/executor/work?free=1", tok)
        assert status == 200 and obj["work"][0]["payload"]["token"].startswith("wdt_")
        c = tracker.connect()
        try:
            claude = people.claude_user(c)["id"]
            assert c.execute("SELECT user_id FROM session_token WHERE work_id=?", (wid,)).fetchone()[0] == claude
            p = auth.resolve({"X-Watchdog-Token": obj["work"][0]["payload"]["token"]}, conn=c)
        finally:
            c.close()
        assert p.via == "session" and p.user_id == claude


# ── 결과 보고 ─────────────────────────────────────────────────────────────

def test_report_result(team):
    uid, eid, tok = _executor()
    _uid2, _eid2, tok2 = _executor("bob", "desk")
    wid = _enqueue(eid, "stop", {"sid": "s"}, requested_by=str(uid))
    _call(team, "GET", "/api/executor/work?free=1", tok)
    status, _obj = _call(team, "POST", f"/api/executor/work/{wid}", tok2, {"state": "done", "result": {}})
    assert status == 403
    status, _obj = _call(team, "POST", f"/api/executor/work/{wid}", tok, {"state": "weird", "result": {}})
    assert status == 400
    status, _obj = _call(team, "POST", "/api/executor/work/999999", tok, {"state": "done", "result": {}})
    assert status == 404
    status, _obj = _call(team, "POST", "/api/executor/work/x", tok, {"state": "done", "result": {}})
    assert status == 404
    status, obj = _call(team, "POST", f"/api/executor/work/{wid}", tok,
                        {"state": "started", "result": {}, "lease_sec": 600})
    assert status == 200 and obj == {"ok": True, "state": "started"}
    status, obj = _call(team, "POST", f"/api/executor/work/{wid}", tok,
                        {"state": "done", "result": {"out": "stopped"}})
    assert status == 200 and obj == {"ok": True, "state": "done"}
    row = _row("SELECT state, result FROM work WHERE id=?", (wid,))
    assert row["state"] == "done" and json.loads(row["result"]) == {"out": "stopped"}


# ── 누가 닿나 ─────────────────────────────────────────────────────────────

def test_cookie_session_cannot_poll(team):
    c = tracker.connect()
    try:
        uid = people.add(c, "carol", role="admin")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
        eid, _tok = people.executor_new(c, uid, "box")
        stok = sesstoken.issue(c, work_id=1, issue_id=1, user_id=uid, executor_id=eid)
    finally:
        c.close()
    status, _h, body = team.request("GET", "/api/executor/work?free=1",
                                    headers={"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf})
    assert status == 401 and "error" in json.loads(body)
    status, _obj = _call(team, "GET", "/api/executor/work?free=1", stok)     # 세션 토큰도 실행기가 아니다
    assert status == 401
    status, _obj = _call(team, "POST", "/api/executor/hello", "", {"proto": 1})   # 아무도 아님
    assert status == 401


def test_revoked_executor_401(team):
    uid, eid, tok = _executor()
    c = tracker.connect()
    try:
        people.executor_revoke(c, eid, by=uid)
    finally:
        c.close()
    for method, path in ENDPOINTS:
        status, _obj = _call(team, method, path, tok, {} if method == "POST" else None)
        assert status == 401, (method, path, status)


def test_executor_token_reaches_only_executor_paths(team):
    _uid, _eid, tok = _executor()
    for method, path in (("GET", "/api/people"), ("POST", "/api/repos/list"), ("GET", "/issues"),
                         ("POST", "/api/notify"), ("GET", "/api/executor/../people")):
        status, _obj = _call(team, method, path, tok, {} if method == "POST" else None)
        assert status == 401, (method, path, status)


def test_service_token_reaches_only_coord(team):
    stok = sesstoken.service_token(create=True)
    for method, path in (("GET", "/api/people"), ("POST", "/api/notify"), ("GET", "/api/executor/work")):
        status, _obj = _call(team, method, path, stok, {} if method == "POST" else None)
        assert status == 401, (method, path, status)
    status, _obj = _call(team, "POST", "/api/coord/nope", stok, {})
    assert status != 401


def test_app_path_strips_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert console._app_path("/watchdog/api/executor/work") == "/api/executor/work"
    assert console._app_path("/watchdog") == "/"
    assert console._app_path("/api/people") == "/api/people"
    assert console._app_path("/watchdogx/api/people") == "/watchdogx/api/people"


def test_service_token_made_on_team_start(monkeypatch, tmp_path):
    path = tmp_path / "service-token"
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(path))
    console._team_service_token()                         # 개인 모드 — 만들지 않는다
    assert not path.exists()
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    console._team_service_token()
    assert path.read_text().startswith("wdv_") and (path.stat().st_mode & 0o777) == 0o600


# ── 저장소 묶기 ───────────────────────────────────────────────────────────

def _repo(key="proj", github="Owner/Name", base="develop"):
    c = tracker.connect()
    try:
        repos.add(c, key, github=github, base=base)
    finally:
        c.close()


def test_repo_bind_by_origin(team):
    _uid, eid, tok = _executor()
    _repo()
    body = {"origin": "git@github.com:owner/name.git", "local_path": "/src/name", "trusted": True,
            "manifest": {"sha": "abc123", "text": MINIMAL, "error": ""}}
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 200 and obj["repo_key"] == "proj"
    assert obj["verdict"] == "proj: 선언 정상 · 신뢰 예"
    er = _row("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key='proj'", (eid,))
    assert er["local_path"] == "/src/name" and er["trusted"] == 1
    assert er["manifest_sha"] == "abc123" and er["manifest_ok"] == 1 and er["reported_at"]
    body["manifest"] = {"sha": "", "text": "", "error": "선언 파일이 없다: origin/develop:.watchdog/repo.toml"}
    body["trusted"] = False
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 200
    assert obj["verdict"] == ("proj: 선언 깨짐 · 신뢰 아니오 — 선언 파일이 없다: origin/develop:.watchdog/repo.toml")
    body["origin"] = "https://github.com/someone/else"
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 404 and "등록되지 않은 저장소" in obj["error"]
    body["origin"] = "https://github.com/owner/name"
    body["manifest"] = {"sha": "def", "text": MINIMAL.replace('"develop"', '"main"'), "error": ""}
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 200 and obj["verdict"].startswith("proj: 선언 깨짐 · 신뢰 아니오 — ")
    status, obj = _call(team, "POST", "/api/executor/repo", tok, {"origin": "x", "local_path": 3})
    assert status == 400


def test_repo_bind_only_own_executor(team):
    _uid, eid_a, tok_a = _executor("alice", "a")
    _uid, eid_b, _tok_b = _executor("bob", "b")
    _repo()
    c = tracker.connect()
    try:
        repos.bind(c, "proj", eid_b, "/b/path", trusted=True)
    finally:
        c.close()
    body = {"origin": "https://github.com/owner/name.git", "local_path": "/a/path", "trusted": False,
            "manifest": {"sha": "s", "text": MINIMAL, "error": ""}, "executor_id": eid_b}
    status, _obj = _call(team, "POST", "/api/executor/repo", tok_a, body)
    assert status == 200
    b = _row("SELECT * FROM executor_repo WHERE executor_id=?", (eid_b,))
    assert b["local_path"] == "/b/path" and b["trusted"] == 1 and b["manifest_sha"] == ""
    a = _row("SELECT * FROM executor_repo WHERE executor_id=?", (eid_a,))
    assert a["local_path"] == "/a/path"


def test_repo_bind_without_manifest_tells_where_to_measure(team):
    """실행기는 저장소의 base·선언 경로를 모른다(Task 11) — 첫 요청은 `manifest` 없이 묶기만 하고 잴 자리를
    답한다. 그 요청은 선언 칸을 건드리지 않는다(재지 않은 값으로 옛 판정을 덮지 않게). 잰 값을 실은 둘째 요청이
    지금처럼 판정 줄을 받는다 — 두 답 모두 잴 자리를 싣는다."""
    _uid, eid, tok = _executor()
    _repo(base="main")
    body = {"origin": "git@github.com:owner/name.git", "local_path": "/src/name", "trusted": True}
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 200
    assert obj == {"repo_key": "proj", "base": "main", "manifest_path": repos.DEFAULT_MANIFEST}
    er = _row("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key='proj'", (eid,))
    assert er["local_path"] == "/src/name" and er["trusted"] == 1 and er["reported_at"] == ""
    body["manifest"] = {"sha": "abc", "text": MINIMAL.replace('"develop"', '"main"'), "error": ""}
    status, obj = _call(team, "POST", "/api/executor/repo", tok, body)
    assert status == 200 and obj["verdict"] == "proj: 선언 정상 · 신뢰 예"
    assert obj["base"] == "main" and obj["manifest_path"] == repos.DEFAULT_MANIFEST


def _bin_executor():
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "executor")
    spec = importlib.util.spec_from_loader("executor_cli", importlib.machinery.SourceFileLoader("executor_cli", path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_bin_executor_repo_binds_through_executor_endpoint(team, monkeypatch, tmp_path, capsys):
    """실행기 설정이 있는 머신의 `executor repo` 는 실행기 토큰으로 `/api/executor/repo` 하나만 친다 — 첫 답의
    base·선언 경로로 선언을 재(`repos.measure`) 다시 보낸다. 실행기 토큰은 `/api/repos/` 에 401 이다(결정 6)."""
    _uid, eid, tok = _executor()
    _repo(base="main")
    conf = tmp_path / "executor.toml"
    conf.write_text(f'console = "{team.base}"\ntoken = "{tok}"\n', encoding="utf-8")
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(conf))
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))     # 풀 없음 — 계정 안내 줄이 안 붙는다
    cli = _bin_executor()
    origin = {"url": "git@github.com:owner/name.git"}

    def fake_git(path, *args):
        if args[:1] == ("rev-parse",):
            return 0, "/src/name", ""
        return 0, origin["url"], ""
    monkeypatch.setattr(cli, "_git", fake_git)
    measured = []

    def fake_measure(path, base, manifest_path, **kw):
        measured.append((path, base, manifest_path))
        return {"sha": "abc", "text": MINIMAL.replace('"develop"', '"main"'), "error": "", "trusted": True}
    monkeypatch.setattr(repos, "measure", fake_measure)
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json: True)
    assert cli.cmd_repo("/src/name/deep") == 0
    assert measured == [("/src/name", "main", repos.DEFAULT_MANIFEST)]
    assert capsys.readouterr().out == (
        "묶었다: proj → /src/name\nproj: 선언 정상 · 신뢰 예\n"
        "실행기 설정 [repos] 에 적었다 — 도는 데몬은 다시 띄워야 안다(systemctl --user restart watchdog-executor.service)\n")
    # 실행기 쪽 [repos] 에도 같은 키·경로(Task 13) — 데몬의 발사 cwd 대조와 저장소 명령 자리가 이것을 본다.
    assert config.executor_conf(str(conf))["repos"] == {"proj": "/src/name"}
    er = _row("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key='proj'", (eid,))
    assert er["local_path"] == "/src/name" and er["manifest_ok"] == 1 and er["trusted"] == 1
    # 계정 풀이 있는 실행기 — 계정 사본의 폴더 신뢰는 묶을 때 안 따라가니 `account sync` 를 가리킨다(#1163)
    (tmp_path / "accounts" / "edge01").mkdir(parents=True)
    assert cli.cmd_repo("/src/name") == 0
    assert "executor account sync" in capsys.readouterr().out
    origin["url"] = "git@github.com:someone/else.git"
    monkeypatch.setattr(cli, "_repo_cli", lambda: _FakeRepoCli([]))      # 개인 콘솔에도 없다(이슈 #2321)
    assert cli.cmd_repo("/src/name") == 1
    assert "등록되지 않은 저장소" in capsys.readouterr().err
    conf.write_text(f'console = "{team.base}"\ntoken = "wde_wrong"\n', encoding="utf-8")
    assert cli.cmd_repo("/src/name") == 3
    assert "토큰 폐기됨" in capsys.readouterr().err


class _FakeRepoCli:
    """개인 콘솔의 `bin/repo` 호출 함수 대역 — 받은 호출을 적고 `list` 에 주어진 행을 낸다."""

    def __init__(self, rows, *, list_code=200):
        self.rows, self.list_code, self.calls = rows, list_code, []

    def call(self, action, form):
        self.calls.append((action, dict(form)))
        if action == "list":
            return self.list_code, ({"repos": self.rows} if self.list_code == 200 else {"error": "관제소에 닿지 못했다"})
        if action == "check":
            return 200, {}
        return 200, {"ok": True}

    def check_line(self, key, obj):
        return f"{key}: 선언 정상 · 신뢰 예"


def _team_cli(team, monkeypatch, tmp_path, tok, url):
    """팀 실행기 설정을 깐 `bin/executor` — 체크아웃은 `/src/mine`, origin 은 `url`, 폴더 신뢰는 예."""
    conf = tmp_path / "executor.toml"
    conf.write_text(f'console = "{team.base}"\ntoken = "{tok}"\n', encoding="utf-8")
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(conf))
    monkeypatch.setenv("WATCHDOG_POOL_ROOT", str(tmp_path / "accounts"))
    cli = _bin_executor()
    monkeypatch.setattr(cli, "_git", lambda path, *a: (0, "/src/mine", "") if a[:1] == ("rev-parse",) else (0, url, ""))
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json: True)
    return cli, conf


def test_bin_executor_repo_falls_back_to_personal_console(team, monkeypatch, tmp_path, capsys):
    """팀 설정이 있는 머신에서도 팀 콘솔이 모르는 저장소는 개인 콘솔에 실행기 `local` 로 묶는다(이슈 #2321) —
    전에는 팀 길만 쳐 「등록되지 않은 저장소다」로 끝났다. 팀 쪽 [repos] 에는 적지 않는다."""
    _uid, _eid, tok = _executor()
    _repo(base="main")                                     # 팀 콘솔엔 owner/name 만 있다
    cli, conf = _team_cli(team, monkeypatch, tmp_path, tok, "https://github.com/me/mine.git")
    fake = _FakeRepoCli([{"key": "mine", "github": "me/mine", "enabled": 1}])
    monkeypatch.setattr(cli, "_repo_cli", lambda: fake)
    assert cli.cmd_repo("/src/mine") == 0
    out = capsys.readouterr()
    assert out.out == "팀 콘솔에 없는 저장소라 개인 콘솔에 묶는다\n묶었다: mine → /src/mine\nmine: 선언 정상 · 신뢰 예\n"
    assert out.err == ""
    assert fake.calls[1] == ("bind", {"key": "mine", "executor_id": "local", "local_path": "/src/mine",
                                      "trusted": "1"})
    assert config.executor_conf(str(conf)).get("repos", {}) == {}


def test_bin_executor_repo_fallback_reports_both_refusals(team, monkeypatch, tmp_path, capsys):
    """개인 콘솔에서도 못 묶으면 두 거절을 함께 찍고 1 이다 — origin 은 한 번만 붙는다(전엔 두 번 붙었다)."""
    _uid, _eid, tok = _executor()
    url = "https://github.com/me/mine.git"
    cli, _conf = _team_cli(team, monkeypatch, tmp_path, tok, url)
    fake = _FakeRepoCli([])
    monkeypatch.setattr(cli, "_repo_cli", lambda: fake)
    assert cli.cmd_repo("/src/mine") == 1
    err = capsys.readouterr().err.splitlines()
    assert err[0] == f"팀 콘솔: 등록되지 않은 저장소다 (origin: {url})"
    assert err[1].startswith("개인 콘솔: 등록된 저장소가 아니다 — watchdog repo add") and err[1].count("origin:") == 1
    assert [a for a, _f in fake.calls] == ["list"]          # 아무것도 묶지 않았다
    monkeypatch.setattr(cli, "_repo_cli", lambda: _FakeRepoCli([], list_code=0))
    assert cli.cmd_repo("/src/mine") == 1
    err = capsys.readouterr().err.splitlines()
    assert err == [f"팀 콘솔: 등록되지 않은 저장소다 (origin: {url})", "개인 콘솔: 관제소에 닿지 못했다"]


def test_bin_executor_repo_no_fallback_for_other_team_refusals(team, monkeypatch, tmp_path, capsys):
    """팀 콘솔이 저장소를 아는데 거절한 것(꺼진 저장소)은 개인 콘솔로 넘기지 않는다."""
    _uid, _eid, tok = _executor()
    _repo(base="main")
    c = tracker.connect()
    try:
        repos.set_enabled(c, "proj", False)
    finally:
        c.close()
    cli, _conf = _team_cli(team, monkeypatch, tmp_path, tok, "git@github.com:owner/name.git")
    monkeypatch.setattr(cli, "_repo_cli", lambda: pytest.fail("개인 콘솔로 넘기면 안 된다"))
    assert cli.cmd_repo("/src/mine") == 1
    assert "꺼진 저장소다" in capsys.readouterr().err


def test_bin_executor_repo_local_flag_skips_team(team, monkeypatch, tmp_path, capsys):
    """`--local` 은 팀 콘솔을 치지 않고 개인 콘솔에만 묶는다 — 팀 콘솔에도 같은 저장소가 있을 때 개인 쪽 행을
    다시 묶는 길(이슈 #2321). 옵션은 경로 앞뒤 어디든 되고, 경로가 없거나 남는 인자가 있으면 사용법(2)이다."""
    _uid, eid, tok = _executor()
    _repo(base="main")
    cli, _conf = _team_cli(team, monkeypatch, tmp_path, tok, "git@github.com:owner/name.git")
    fake = _FakeRepoCli([{"key": "proj", "github": "owner/name", "enabled": 1}])
    monkeypatch.setattr(cli, "_repo_cli", lambda: fake)
    for argv in (["executor", "repo", "--local", "/src/mine"], ["executor", "repo", "/src/mine", "--local"]):
        assert cli.main(argv) == 0
        assert "묶었다: proj → /src/mine" in capsys.readouterr().out
    assert _row("SELECT * FROM executor_repo WHERE executor_id=? AND repo_key='proj'", (eid,)) is None
    for argv in (["executor", "repo", "--local"], ["executor", "repo", "--local", "a", "b"],
                 ["executor", "repo", "--local", "--local", "a"], ["executor", "repo", "--x", "a"]):
        assert cli.main(argv) == 2, argv
    assert "executor repo [--local]" in capsys.readouterr().err


# ── 꺼짐 문턱의 env 덮기(끝에서 끝 시험, Task 14) ─────────────────────────────

def _import_values(tmp_path, env, expr):
    """새 프로세스에서 모듈을 불러 `expr` 값을 읽는다 — 문턱은 import 때 env 로 정해진다."""
    site = tmp_path / "site.toml"
    site.write_text("", encoding="utf-8")
    e = {k: v for k, v in os.environ.items()
         if not k.startswith(("WATCHDOG_EXECUTOR_", "WATCHDOG_SESSION_TOKEN_"))}
    e.update({"HOME": str(tmp_path), "WATCHDOG_SITE": str(site)}, **env)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.run([sys.executable, "-c", f"import executor_api as m, sesstoken as s; print(repr({expr}))"],
                       cwd=root, env=e, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return eval(p.stdout)                                                  # noqa: S307 — 제 프로세스가 찍은 repr


THRESHOLDS = "(m.ONLINE_SEC, m.OFFLINE_SEC, m.SWEEP_SEC, m._sweep_loop.__kwdefaults__['first_delay'], s.GRACE_SEC)"


def test_thresholds_default_without_env(tmp_path):
    assert _import_values(tmp_path, {}, THRESHOLDS) == (45, 180, 60, 180, 600)


def test_thresholds_env_override(tmp_path):
    """끝에서 끝 시험(`tests/live/executor-e2e.sh`)은 3분·1분·10분을 기다리지 않으려고 env 로 줄인다. 첫 검사의
    기다림도 꺼짐 문턱을 따른다."""
    env = {"WATCHDOG_EXECUTOR_ONLINE_SEC": "20", "WATCHDOG_EXECUTOR_OFFLINE_SEC": "30",
           "WATCHDOG_EXECUTOR_SWEEP_SEC": "2", "WATCHDOG_SESSION_TOKEN_GRACE_SEC": "5"}
    assert _import_values(tmp_path, env, THRESHOLDS) == (20, 30, 2, 30, 5)


@pytest.mark.parametrize("bad", ["", "x", "0", "-5", "1.5"])
def test_thresholds_bad_env_keeps_default(tmp_path, bad):
    env = {"WATCHDOG_EXECUTOR_ONLINE_SEC": bad, "WATCHDOG_EXECUTOR_OFFLINE_SEC": bad,
           "WATCHDOG_EXECUTOR_SWEEP_SEC": bad, "WATCHDOG_SESSION_TOKEN_GRACE_SEC": bad}
    assert _import_values(tmp_path, env, THRESHOLDS) == (45, 180, 60, 180, 600)
