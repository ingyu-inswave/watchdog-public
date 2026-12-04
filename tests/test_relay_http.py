"""handoff-relay 를 HTTP 로(이슈 #1159 Task 12, 열린 결정 5 — 두 모드 모두).

세션에서 치는 CLI 는 DB 를 열지 않는다(하위 설계 2 의 8절). `claude-plugin/lib/relay.py` 가 직접 하던 셋 —
원장 적기(`record_ledger`), 이슈 이어받기(`inherit_issue`), 묶인 이슈 찾기(`bound_issues`) — 는 콘솔
`POST /api/issues/<N>/relay`(와 허가 `/api/guard/relay` 의 답)로 옮겼다. relay 는 `bin/relay-guard` 를 부른다
(토큰 찾기를 두 벌 두지 않는다 — Task 11 의 `config.cli_request`).

- 개인 모드: relay 가 지금처럼 이 머신에서 새 세대를 띄우고, 그 id 를 실어 라우트를 부른다. 원장 행·이슈 세션
  행은 옛 함수와 같다(`test_relay_route_personal_same_effect`). 늦춘 정지는 `stop` 일(`not_before`)이고 콘솔의
  대기 일 고리가 돈다(Task 10 의 길).
- 팀 모드: 라우트가 옛 세션의 실행기에 `launch` 를 넣고, 떴다는 보고가 닿으면 `stop`(`not_before`)을 넣는다.

격리: 진짜 세션 발사·정지 없음(`dispatch.subprocess` 는 부르면 터진다), 라이브 DB·`~/.watchdog`·`~/.claude` 없음
(뿌리 conftest 의 임시 자리). relay 모듈은 `CLAUDE=/bin/false` 로 싣는다.
"""
import ast
import datetime as _dt
import http.server
import importlib.util
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import threading
import types
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import claude_run
import config
import dispatch
import executor_api
import issues
import people
import sessguard
import sessowner
import sesstoken
import tracker
import work
from helpers import _REAL_RUN_CLAUDE, _REAL_STOP_SESSION, LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY_PY = os.path.join(WD, "claude-plugin", "lib", "relay.py")
COMPAT_PY = os.path.join(os.path.dirname(WD), "handoff-relay", "relay.py")
CLI = os.path.join(WD, "bin", "relay-guard")
OLD = "aaaa1111"
OLD_SID = "aaaa1111-2222-4333-8444-555555555555"
NEW = "bbbb2222"
NEW_SID = "bbbb2222-2222-4333-8444-555555555555"


@pytest.fixture(autouse=True)
def _no_real_processes(monkeypatch):
    """발사·정지·agents 조회가 진짜 프로세스에 닿지 않게 — 부르면 터진다. 팀 갈래 시험은 진짜 `run_claude` 를 쓴다
    (일만 넣고 subprocess 를 안 부른다)."""
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)

    def _no_proc(*a, **kw):
        raise AssertionError(f"subprocess 금지: {a[:1]}")
    monkeypatch.setattr(dispatch, "subprocess",
                        types.SimpleNamespace(run=_no_proc, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None, days=None: {"sid": NEW_SID, "name": "판 3",
                                                            "started": "2026-10-20T09:00:00"}
                        if bg == NEW else None)
    yield
    auth.clear()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


def _load_relay():
    """relay 를 고유 이름으로, `CLAUDE=/bin/false`·이 트리로 싣는다."""
    saved = {k: os.environ.get(k) for k in ("HANDOFF_RELAY_CLAUDE", "WATCHDOG_TREE")}
    os.environ.update(HANDOFF_RELAY_CLAUDE="/bin/false", WATCHDOG_TREE=WD)
    try:
        spec = importlib.util.spec_from_file_location("relay_http_t", RELAY_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _bound_fixture(conn):
    """옛 세대가 묶인 이슈 넷 — 발사(launch, 관제소 소유), 손 붙임(attach), 커밋 묶음(commit, 안 이음), 끝난 이슈."""
    a = tracker.create(conn, "발사로 묶임", size="M")
    b = tracker.create(conn, "손으로 붙임", size="M")
    c = tracker.create(conn, "커밋으로만", size="M")
    d = tracker.create(conn, "끝남", size="M")
    tracker.add_session(conn, a, "i1x1 판", OLD_SID, OLD, model="opus", effort="high", ctx_max=60,
                        auto_next=1, notify=1)
    meta = {"sid": OLD_SID, "name": "x", "started": "2026-10-20T08:00:00"}
    tracker.attach_session(conn, b, OLD, meta, origin="attach")
    tracker.attach_session(conn, c, OLD, meta, origin="commit")
    tracker.attach_session(conn, d, OLD, meta, origin="attach")
    tracker.update(conn, d, state="done")
    return a, b, c, d


def _snapshot(conn):
    """원장 행과 이슈 세션 행 — 시각 칸은 뺀다(같은 동작이 다른 초에 돌았다)."""
    ledger = sorted((r["bg_id"], r["via"]) for r in conn.execute("SELECT bg_id, via FROM bg_launch"))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(issue_session)")
            if r[1] not in ("id", "attached_at")]
    sess = sorted(tuple(r) for r in conn.execute(f"SELECT {','.join(cols)} FROM issue_session"))
    return ledger, sess


# ── 1. relay 는 DB 를 열지 않는다 ─────────────────────────────────────────────

def test_relay_py_opens_no_db():
    """AST — `tracker.connect`·`sqlite3.connect`·`_load_tracker` 0, `config`·`tracker`·`sqlite3` import 0. 옛
    `tools/handoff-relay/relay.py` 는 같은 파일을 가리키는 호환 심링크다(같은 바이트)."""
    tree = ast.parse(open(RELAY_PY, encoding="utf-8").read())
    calls, names, imports = [], set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
            calls.append(f"{n.func.value.id}.{n.func.attr}")
        if isinstance(n, ast.Name):
            names.add(n.id)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(n.name)
        if isinstance(n, ast.Import):
            imports.update(a.name.split(".")[0] for a in n.names)
        if isinstance(n, ast.ImportFrom) and n.module:
            imports.add(n.module.split(".")[0])
    assert not {"tracker.connect", "sqlite3.connect"} & set(calls)
    assert "_load_tracker" not in names
    assert not {"config", "tracker", "sqlite3"} & imports, imports
    if not os.path.lexists(COMPAT_PY):
        # 발행 트리에는 tools/watchdog 만 실려 형제 handoff-relay 가 없다 — 호환 심링크 대조는 claude-home 트리 몫이다.
        pytest.skip(f"형제 호환 심링크 {COMPAT_PY} 가 없는 트리(발행 트리) — 심링크 대조를 건너뛴다")
    assert os.path.realpath(COMPAT_PY) == os.path.realpath(RELAY_PY)
    with open(COMPAT_PY, "rb") as f1, open(RELAY_PY, "rb") as f2:
        assert f1.read() == f2.read()


# ── 2. 개인 모드 — 원장·이슈 세션 행이 옛 함수와 같다 ─────────────────────────────

def _reference(old, new):
    """BASE(ccc6cefeb) 의 `relay.record_ledger` + `relay.inherit_issue` 가 지나던 자리 그대로 — 원장은 소유 게이트 뒤
    `bg_launch_add(via="handoff-relay")`, 승계는 묶인 열린 이슈마다 `bin/issue-attach <N> --bg <새> --origin inherit`
    (그 CLI 가 닿는 콘솔 함수가 `handle_attach_api`)다. 순서도 같다(원장 → 주 이슈 먼저). #1963 부터 그 HTTP 입구는
    inherit 를 거절하므로, 참조는 입구가 부르던 알맹이(`_attach_core`)를 바로 부른다 — 효과는 옛 길과 같다."""
    c = tracker.connect()
    try:
        if old in tracker.owned_bg_ids(c):
            tracker.bg_launch_add(c, new, via="handoff-relay")
        rows = tracker.issues_of_session(c, old)
    finally:
        c.close()
    for r in rows:
        if r["origin"] in ("launch", "inherit", "attach", "repair") and r["state"] != "done":
            issues._attach_core(r["issue_id"], new, "inherit", "")


def _form(**kw):
    return {k: [str(v)] for k, v in kw.items()}


@pytest.mark.parametrize("owned", [True, False], ids=["owned", "not-owned"])
def test_relay_route_personal_same_effect(conn, owned):
    """같은 시작 상태에서 옛 길(참조)과 새 라우트를 따로 돌려 원장 행과 이슈 세션 행을 맞댄다. 소유 아님 갈래는
    옛 세대가 손 붙임만으로 묶인 경우다(발사 행이 없다) — 원장엔 안 들어가고 승계는 그대로 돈다."""
    a, b, c, d = _bound_fixture(conn)
    if not owned:
        conn.execute("DELETE FROM issue_session WHERE issue_id=? AND origin='launch'", (a,))
        tracker.attach_session(conn, a, OLD, {"sid": OLD_SID, "name": "x", "started": "2026-10-20T08:00:00"})
        conn.commit()
    assert (OLD in tracker.owned_bg_ids(conn)) is owned
    primary = tracker.issues_of_session(conn, OLD)[0]["issue_id"]
    assert primary == (a if owned else b)                # 손 붙임은 붙인 순서 — 다시 붙인 a 가 뒤로 간다
    start = sqlite3.connect(":memory:")
    conn.backup(start)                                  # 시작 상태(WAL 까지 — 파일 복사로는 안 된다)
    _reference(OLD, NEW)
    want = _snapshot(conn)
    start.backup(conn)                                  # 되돌린다
    start.close()
    assert _snapshot(conn) != want and tracker.issues_of_session(conn, NEW) == []
    conn.close()
    code, obj = issues.handle_relay_issue_api(primary, _form(old_id8=OLD, old_sid=OLD_SID, new_id8=NEW))
    assert code == 200, obj
    c2 = tracker.connect()
    try:
        assert _snapshot(c2) == want
        assert ("bbbb2222", "handoff-relay") in want[0] if owned else want[0] == []
        assert {(r["issue_id"], r["origin"]) for r in tracker.issues_of_session(c2, NEW)} == \
            {(a, "inherit"), (b, "inherit")}                          # 커밋 묶음·끝난 이슈는 안 이음
    finally:
        c2.close()
    lines = obj["lines"]
    assert lines[0] == "원장    " + ("등재" if owned else "관제소 소유 아님")
    assert lines[1].startswith("승계    2/2건 승계") and "커밋 묶음·끝난 이슈 2건은 안 이음" in lines[1], lines
    assert lines[2] == "잠금    lease: 2건"
    assert len(lines) == 3                                          # 정지를 안 시켰다


def test_relay_route_personal_schedules_a_guarded_stop(conn):
    """개인 모드 늦춘 정지는 relay 의 setsid 가 아니라 `stop` 일이다(`not_before` = 지금+delay, 내장 실행기 `local`) —
    콘솔의 대기 일 고리가 때가 되면 돈다. 새 세대가 살아 있을 때만 멈춘다(`if_alive`)."""
    a, _b, _c, _d = _bound_fixture(conn)
    before = _dt.datetime.now()
    code, obj = issues.handle_relay_issue_api(a, _form(old_id8=OLD, new_id8=NEW, delay=90, stop=1))
    assert code == 200, obj
    [w] = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='stop'")]
    assert (w["executor_id"], w["state"], w["issue_id"]) == ("local", "queued", a)
    assert json.loads(w["payload"]) == {"bg_id": OLD, "if_alive": NEW}
    nb = _dt.datetime.fromisoformat(w["not_before"][:19])
    assert 85 <= (nb - before).total_seconds() <= 95
    assert obj["lines"][-1].startswith(f"정지    옛 세션 {OLD} 을 90초 뒤(")
    assert f"새 세션 {NEW} 이 살아 있을 때만" in obj["lines"][-1] and f"일 #{w['id']}" in obj["lines"][-1]
    leases = tracker.leases_open(conn)
    assert sorted((L["issue_id"], L["kind"], L["old_bg"], L["new_bg"]) for L in leases) == \
        sorted((i, "relay", OLD, NEW) for i in (a, _b))


def test_relay_route_rejects_bad_requests(conn):
    a, b, _c, _d = _bound_fixture(conn)
    assert issues.handle_relay_issue_api(a, _form(old_id8="nope", new_id8=NEW))[0] == 400
    assert issues.handle_relay_issue_api(a, _form(old_id8=OLD, new_id8="x"))[0] == 400
    assert issues.handle_relay_issue_api(a, _form(old_id8=OLD, old_sid=NEW_SID, new_id8=NEW))[0] == 400
    assert issues.handle_relay_issue_api(a, _form(old_id8=OLD))[0] == 400            # 개인 모드는 새 id 를 싣는다
    assert issues.handle_relay_issue_api(a, _form(old_id8=OLD, new_id8=NEW, delay="x"))[0] == 400
    code, obj = issues.handle_relay_issue_api(b, _form(old_id8=OLD, new_id8=NEW))    # 주 이슈가 아니다
    assert code == 409 and f"#{a}" in obj["msg"]
    code, obj = issues.handle_relay_issue_api(0, _form(old_id8=OLD, new_id8=NEW))
    assert code == 409
    assert tracker.issues_of_session(conn, NEW) == []                                 # 거절은 아무것도 안 남긴다
    code, obj = issues.handle_relay_issue_api(0, _form(old_id8="cccc3333", new_id8=NEW))   # 안 묶인 세대는 0
    assert code == 200 and obj["lines"] == ["원장    관제소 소유 아님", "승계    앞 세션이 묶인 열린 이슈 없음",
                                            "잠금    해당 없음"]


def test_relay_route_inherit_failures_are_named_and_swallowed(conn, monkeypatch):
    """승계 실패는 이어달리기를 막지 않는다 — 사유에 이슈 번호와 콘솔이 한 말이 실린다(옛 `inherit_issue` 그대로)."""
    a, b, _c, _d = _bound_fixture(conn)
    real = issues._attach_core

    def flaky(iid, bg, origin, detach):
        if iid == b:
            return {"code": 404, "msg": "세션 bbbb2222 를 못 찾았다", "primary": None, "renamed": None}
        return real(iid, bg, origin, detach)
    monkeypatch.setattr(issues, "_attach_core", flaky)
    code, obj = issues.handle_relay_issue_api(a, _form(old_id8=OLD, new_id8=NEW))
    assert code == 200
    assert obj["lines"][1].startswith("승계    1/2건 승계 · 실패 ") and f"#{b}(세션 bbbb2222 를 못 찾았다)" in obj["lines"][1]


def test_relay_route_is_wired_under_api_issues(conn, monkeypatch):
    """`POST /api/issues/<N>/relay` 가 `/api/issues/` 접두 처리기의 갈래로 받는다 — 헤더 토큰, 응답 JSON. 옆 경로
    (`/api/issues/<N>/x`)는 그대로 404 다(라우트 골든의 그 줄)."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    a, _b, _c, _d = _bound_fixture(conn)
    body = urllib.parse.urlencode({"old_id8": OLD, "new_id8": NEW}).encode()
    head = {"X-Watchdog-Token": "t0ken", "Content-Type": "application/x-www-form-urlencoded"}
    with LiveConsole() as lc:
        status, _h, text = lc.request("POST", f"/api/issues/{a}/relay", head, body)
        assert status == 200 and json.loads(text)["lines"][0] == "원장    등재"
        status, _h, _t = lc.request("POST", f"/api/issues/{a}/relay", {"Content-Type": head["Content-Type"]}, body)
        assert status == 403
        status, _h, _t = lc.request("POST", f"/api/issues/{a}/x", head, body)
        assert status == 404


# ── 3. 팀 모드 — 실행기에 launch, 떴다는 보고에 stop ──────────────────────────────

def _executor(conn, login="alice", name="laptop"):
    uid = people.add(conn, login, role="member")
    eid, _tok = people.executor_new(conn, uid, name)
    conn.execute("UPDATE executor SET hello=?, last_beat=? WHERE id=?",
                 (json.dumps({"max_sessions": 4, "wd_bin": "/opt/wd/bin"}), tracker._now(), eid))
    conn.commit()
    return uid, eid


def _work(conn, kind):
    out = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]
    for r in out:
        r["payload"] = json.loads(r["payload"])
    return out


def _team_form(**kw):
    base = dict(old_id8=OLD, old_sid=OLD_SID, cwd="/w/repo-wt", prompt="이어 받아라 {wd_bin} 은 사람 글",
                name="판 3", delay=120, stop=1)
    base.update(kw)
    return _form(**base)


def test_relay_route_team_enqueues_launch_and_stop(team, conn, monkeypatch):
    """팀 모드: 옛 세션의 실행기에 `launch`(옛 세션 발사 옵션 물려받기, cwd 는 옛 워크트리), 떴다는 보고가 닿으면 그
    실행기에 `stop`(`not_before` = 보고 시각 + 늦춰 멈추는 시간, 새 세대가 살아 있을 때만). 다른 묶인 이슈는 inherit
    으로 잇고, 묶인 이슈마다 인계 잠금이다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, eid = _executor(conn)
    a, b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=?, user_id=? WHERE bg_id=?", (eid, uid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 200, obj
    [w] = _work(conn, "launch")
    assert (w["executor_id"], w["issue_id"], w["state"]) == (eid, a, "queued")
    p = w["payload"]
    assert (p["cwd"], p["display"], p["model"], p["effort"]) == ("/w/repo-wt", "판 3", "opus", "high")
    assert p["prompt"] == "이어 받아라 {{wd_bin}} 은 사람 글"       # 사람 글 — 실행기의 채우기를 지난다
    row = p["session_row"]
    assert (row["ctx_max"], row["auto_next"], row["notify"], row["user"], row["lease_kind"], row["caller"]) == \
        (60, 1, 1, uid, "relay", OLD)
    assert row["relay"] == {"old": OLD, "also": [b], "stop": True, "delay": 120}
    assert _work(conn, "stop") == []                                  # 새 세대가 뜨기 전에는 정지를 안 넣는다
    assert obj["lines"][0] == f"발사    queued #{w['id']} — 실행기가 띄우면 새 세션 id 가 관제소 이슈 화면에 보인다"
    assert any(ln.startswith("정지    ") for ln in obj["lines"])

    [r] = work.lease(conn, eid, free=1)
    executor_api._out(conn, eid, r)
    before = _dt.datetime.now()
    executor_api.report(eid, w["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "subexec-x"}})
    executor_api.report(eid, w["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "subexec-x"}})
    [s] = _work(conn, "stop")
    assert (s["executor_id"], s["issue_id"], s["state"], s["payload"]) == (eid, a, "queued",
                                                                          {"bg_id": OLD, "if_alive": NEW})
    nb = _dt.datetime.fromisoformat(s["not_before"][:19])
    assert 115 <= (nb - before).total_seconds() <= 125
    rows = {(x["issue_id"], x["origin"]) for x in tracker.issues_of_session(conn, NEW)}
    assert rows == {(a, "launch"), (b, "inherit")}
    assert sorted((L["issue_id"], L["old_bg"], L["new_bg"]) for L in tracker.leases_open(conn)) == \
        sorted([(a, OLD, NEW), (b, OLD, NEW)])


def test_relay_route_team_stops_nothing_when_the_launch_fails(team, conn, monkeypatch):
    """새 세대가 안 떴으면(실패·거절) 옛 세대를 멈추지 않는다 — 옛 세션을 끄고 새 세션이 없는 상태가 이 도구가 만들 수
    있는 최악의 사고다(relay 머리말)."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, eid = _executor(conn)
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=? WHERE bg_id=?", (eid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    code, _obj = issues.handle_relay_issue_api(a, _team_form())
    [w] = _work(conn, "launch")
    work.lease(conn, eid, free=1)
    executor_api.report(eid, w["id"], {"state": "failed", "result": {"rc": 2, "out": "boom", "id8": ""}})
    assert _work(conn, "stop") == [] and tracker.issues_of_session(conn, NEW) == []


def test_relay_route_team_refusals(team, conn, monkeypatch):
    uid, eid = _executor(conn)
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=? WHERE bg_id=?", (eid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    assert issues.handle_relay_issue_api(a, _team_form(new_id8=NEW))[0] == 400     # 팀 모드는 콘솔이 넣는다
    assert issues.handle_relay_issue_api(a, _team_form(cwd="repo"))[0] == 400
    assert issues.handle_relay_issue_api(a, _team_form(prompt=" "))[0] == 400
    tracker.add_session(conn, a, "남", "", "dddd4444", executor_id=eid)             # 남의 산 세션이 맥박에
    sessowner.claim(conn, "dddd4444", eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.execute("INSERT INTO session_status(sid,id8,executor_id,issue_id,work_id,data,received)"
                 " VALUES(?,?,?,?,?,?,?)", ("dddd4444-x", "dddd4444", eid, a, None,
                                            json.dumps({"live": True}), tracker._now()))
    conn.commit()
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 409 and obj["msg"].startswith("refused: ")
    assert _work(conn, "launch") == []


def test_relay_route_team_unbound_goes_to_the_session_executor(team, conn, monkeypatch):
    """묶인 이슈가 없는 세대(배치 session 잡 따위)도 콘솔이 넣는다 — 세션 토큰의 실행기로, 이슈 없이. 떴다는 보고에
    원장·정지는 그대로다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, eid = _executor(conn)
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid, id8="cccc3333"))
    code, obj = issues.handle_relay_issue_api(0, _team_form(old_id8="cccc3333", old_sid=""))
    assert code == 200, obj
    [w] = _work(conn, "launch")
    assert (w["executor_id"], w["issue_id"]) == (eid, None)
    assert w["payload"]["session_row"]["relay"] == {"old": "cccc3333", "also": [], "stop": True, "delay": 120}
    work.lease(conn, eid, free=1)
    executor_api.report(eid, w["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "x"}})
    [s] = _work(conn, "stop")
    assert (s["executor_id"], s["issue_id"], s["payload"]) == (eid, None, {"bg_id": "cccc3333", "if_alive": NEW})


@pytest.mark.parametrize("token_id8", ["cccc3333", ""], ids=["other-session", "not-yet-recorded"])
def test_relay_route_session_token_relays_only_its_own_session(team, conn, monkeypatch, token_id8):
    """리뷰 I1 — 세션 토큰 A 로 남의 세대 B(`old_id8`)를 이어달리게 하면 403 이고 아무것도 넣지 않는다. 이어달리기는
    B 의 이슈에 A 가 정한 프롬프트로 새 세대를 넣고 B 를 멈추는 길이라, 「세션 토큰은 제 세션만 멈춘다」(Task 10 M10)를
    다시 열면 안 된다. 발사 기록 전이라 id8 이 빈 토큰은 이을 세대가 없으므로 같이 403 이다. 반대 면 — 제 세대면 지난다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, eid = _executor(conn)
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=?, user_id=? WHERE bg_id=?", (eid, uid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    x = tracker.create(conn, "토큰 A 의 이슈", size="M")
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid, issue_id=x, id8=token_id8))
    code, obj = issues.handle_relay_issue_api(a, _team_form(stop=1))
    assert code == 403 and obj["msg"].startswith("forbidden: "), obj
    assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0
    assert tracker.leases_open(conn) == [] and tracker.issues_of_session(conn, NEW) == []
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid, issue_id=a, id8=OLD))
    code, obj = issues.handle_relay_issue_api(a, _team_form(stop=1))
    assert code == 200, obj
    assert [w["executor_id"] for w in _work(conn, "launch")] == [eid]


def _relay_stop_follows(conn, eid, w):
    work.lease(conn, eid, free=1)
    executor_api.report(eid, w["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "x"}})
    [s] = _work(conn, "stop")
    assert (s["executor_id"], s["payload"]) == (eid, {"bg_id": OLD, "if_alive": NEW})


def test_relay_route_batch_session_relays_itself_on_its_own_executor(team, conn, monkeypatch):
    """재리뷰 판 밖 관찰 · Ruling — 토큰 주인이 클로드 행(`kind='claude'`)인 배치 세션이 제 세대를 이어달리면 사람 사용권
    검사(`_usable_by`)를 건너뛴다: 그 세션은 이미 그 실행기에서 돌고 있다(주인이 alice 라 클로드 행은 못 쓰는 실행기).
    launch 와 늦춘 stop 이 둘 다 그 세션의 실행기로 간다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    _uid, eid = _executor(conn, "alice", "laptop")
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=? WHERE bg_id=?", (eid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    claude = people.claude_user(conn)["id"]
    auth.bind(auth.Principal(claude, "member", "session", executor_id=eid, issue_id=a, id8=OLD))
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 200, obj
    [w] = _work(conn, "launch")
    assert w["executor_id"] == eid
    _relay_stop_follows(conn, eid, w)


def test_relay_route_batch_session_unbound_and_unrecorded_executor(team, conn, monkeypatch):
    """같은 배치 세션이 묶인 이슈도 맥박·세션 행도 없을 때 — 토큰의 실행기로 간다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    _uid, eid = _executor(conn, "alice", "laptop")
    claude = people.claude_user(conn)["id"]
    auth.bind(auth.Principal(claude, "member", "session", executor_id=eid, id8="cccc3333"))
    code, obj = issues.handle_relay_issue_api(0, _team_form(old_id8="cccc3333", old_sid=""))
    assert code == 200, obj
    [w] = _work(conn, "launch")
    assert w["executor_id"] == eid


def test_relay_route_batch_session_token_still_cannot_relay_another_session(team, conn, monkeypatch):
    """사용권 검사를 건너뛰는 것은 제 세션뿐이다 — 클로드 행 토큰 A 가 B 를 이으면 여전히 403."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    _uid, eid = _executor(conn, "alice", "laptop")
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=? WHERE bg_id=?", (eid, OLD))
    sessowner.claim(conn, OLD, eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    claude = people.claude_user(conn)["id"]
    auth.bind(auth.Principal(claude, "member", "session", executor_id=eid, id8="cccc3333"))
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 403 and obj["msg"].startswith("forbidden: "), obj
    assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0


def test_relay_route_session_token_check_also_holds_in_personal_mode(conn):
    """개인 모드는 세션 토큰을 발급하지 않지만, 같은 검사가 모드를 가리지 않는다 — 원장·승계·잠금 어느 것도 안 적는다."""
    _bound_fixture(conn)
    before = _snapshot(conn)
    auth.bind(auth.Principal(1, "member", "session", executor_id="e", id8="cccc3333"))
    code, obj = issues.handle_relay_issue_api(0, _form(old_id8=OLD, new_id8=NEW))
    assert code == 403, obj
    assert _snapshot(conn) == before and tracker.leases_open(conn) == []


def _two_executors(conn):
    """alice 의 실행기 둘 — 옛 세대가 뜬 노트북(`old`)과 기본 실행기인 데스크톱(`desk`)."""
    uid, old_eid = _executor(conn, "alice", "laptop")
    desk, _tok = people.executor_new(conn, uid, "desk")
    conn.execute("UPDATE executor SET hello=?, last_beat=? WHERE id=?",
                 (json.dumps({"max_sessions": 4, "wd_bin": "/opt/wd/bin"}), tracker._now(), desk))
    conn.commit()
    people.set_default_executor(conn, uid, desk)
    return uid, old_eid, desk


def test_relay_route_team_person_relay_runs_on_the_old_sessions_executor(team, conn, monkeypatch):
    """리뷰 M1 — 사람이 부른 이어달리기도 새 세대 `launch` 와 늦춘 `stop` 이 둘 다 **옛 세션의 실행기**로 간다(brief
    「옛 세션의 실행기」). 그 사람의 기본 실행기가 달라도 그렇다 — 기본 실행기로 가면 stop 이 엉뚱한 머신에서
    「No job matching」 으로 끝나고 옛 세대가 남는다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, old_eid, desk = _two_executors(conn)
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=?, user_id=? WHERE bg_id=?", (old_eid, uid, OLD))
    sessowner.claim(conn, OLD, old_eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 200, obj
    [w] = _work(conn, "launch")
    assert w["executor_id"] == old_eid != desk
    work.lease(conn, old_eid, free=1)
    executor_api.report(old_eid, w["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "x"}})
    [s] = _work(conn, "stop")
    assert (s["executor_id"], s["payload"]) == (old_eid, {"bg_id": OLD, "if_alive": NEW})


def test_relay_route_team_person_who_cannot_use_the_old_executor_is_refused(team, conn, monkeypatch):
    """Ruling I2 — 사람이 시킨 발사는 그 사람이 쓸 수 있는 실행기로만 간다. 옛 세대가 남(alice)의 실행기에서 떴으면 bob
    은 제 기본 실행기가 있어도 이어달리지 못하고, 사유가 실린 거절 한 줄을 받는다. 아무것도 넣지 않는다. 옛 세대의
    실행기를 모르면(맥박·세션 행 모두 없음) 그것도 거절이다 — 남의 머신에 넣지 않는다."""
    _uid, old_eid = _executor(conn, "alice", "laptop")
    bob, bob_eid = _executor(conn, "bob", "pc")
    people.set_default_executor(conn, bob, bob_eid)
    a, _b, _c, _d = _bound_fixture(conn)
    conn.execute("UPDATE issue_session SET executor_id=? WHERE bg_id=?", (old_eid, OLD))
    sessowner.claim(conn, OLD, old_eid)   # 기록 몫이 하는 귀속(R2-C1)
    conn.commit()
    auth.bind(auth.Principal(bob, "member", "cookie"))
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 403 and obj["msg"].startswith("refused: ") and "남의 실행기" in obj["msg"], obj
    assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0
    conn.execute("UPDATE issue_session SET executor_id='' WHERE bg_id=?", (OLD,))
    conn.execute("DELETE FROM session_owner WHERE id8=?", (OLD,))   # 귀속도 없다
    conn.commit()
    code, obj = issues.handle_relay_issue_api(a, _team_form())
    assert code == 409 and "실행기를 모른다" in obj["msg"], obj
    assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0


def test_pinned_executor_still_checks_who_asked(team, conn):
    """`run_claude(executor=…)` 는 `work.route` 를 건너뛰지만 Ruling I2 는 건너뛰지 않는다 — 사람이 시킨 발사는 고정한
    실행기도 그 사람이 쓸 수 있어야 하고, 폐기된 실행기는 고를 수 없다. 사람 없는 발사와 주인은 지난다."""
    _uid, alice_eid = _executor(conn, "alice", "laptop")
    bob, _bob_eid = _executor(conn, "bob", "pc")
    auth.bind(auth.Principal(bob, "member", "cookie"))
    _l, rc, out = dispatch.run_claude("p", "1700000000", cwd="/w", executor=alice_eid)
    assert rc == 2 and out.startswith("refused: 남의 실행기로는 launch"), out
    auth.bind(auth.Principal(bob, "member", "session", executor_id=alice_eid, id8="cccc3333"))   # 제 세션을 잇는 토큰
    _l, rc, out = dispatch.run_claude("p", "1700000000", cwd="/w", executor=alice_eid)
    assert rc == 0 and dispatch.is_queued(out), out
    auth.bind(auth.ANON)
    _l, rc, out = dispatch.run_claude("p", "1700000000", cwd="/w", executor=alice_eid)
    assert rc == 0 and dispatch.is_queued(out), out
    conn.execute("UPDATE executor SET revoked_at=? WHERE id=?", (tracker._now(), alice_eid))
    conn.commit()
    _l, rc, out = dispatch.run_claude("p", "1700000000", cwd="/w", executor=alice_eid)
    assert rc == 2 and "폐기" in out, out
    assert [w["executor_id"] for w in _work(conn, "launch")] == [alice_eid] * 2


def test_permit_answer_names_the_bound_issues_and_the_mode(conn, monkeypatch):
    """relay 가 DB 를 안 열므로 묶인 이슈(주 이슈 먼저)와 모드를 허가 답이 알려 준다."""
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda c, iid, caller="", **kw: (True, ""))
    a, b, _c, _d = _bound_fixture(conn)
    code, obj = issues.handle_relay_api("permit", OLD)
    assert code == 200 and (obj["issues"], obj["team"]) == ([a, b], False)
    code, obj = issues.handle_relay_api("permit", "cccc3333")
    assert code == 200 and (obj["issues"], obj["team"]) == ([], False)


# ── 4. 정지 처리기 — 새 세대가 살아 있을 때만 ─────────────────────────────────

def test_stop_handler_checks_the_new_generation_first(monkeypatch):
    stopped = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: stopped.append(bg) or (True, "stopped"))
    monkeypatch.setattr(dispatch, "agents", lambda: [{"id": NEW}])
    assert dispatch._h_stop({"bg_id": OLD, "if_alive": NEW})[1] == "done" and stopped == [OLD]
    monkeypatch.setattr(dispatch, "agents", lambda: [{"id": "eeee5555"}])
    with pytest.raises(work.Refused, match="STOP-SKIPPED"):
        dispatch._h_stop({"bg_id": OLD, "if_alive": NEW})

    def down():
        raise RuntimeError("agents 조회 실패")
    monkeypatch.setattr(dispatch, "agents", down)
    with pytest.raises(RuntimeError):
        dispatch._h_stop({"bg_id": OLD, "if_alive": NEW})
    assert stopped == [OLD]                                          # 확인 못 하면 멈추지 않는다
    assert dispatch._h_stop({"bg_id": OLD})[1] == "done"               # 조건 없는 정지는 그대로(닫기·정리)


# ── 5. bin/relay-guard relay · permit --json ────────────────────────────────

def _cli(monkeypatch, capsys, *args, base, token="t0ken"):
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["relay-guard", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as e:
        runpy.run_path(CLI, run_name="__main__")
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


@pytest.fixture
def stub():
    seen = {"status": 200, "body": "{}", "reqs": []}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            seen["reqs"].append((self.path, self.rfile.read(n).decode(),
                                 self.headers.get("X-Watchdog-Token"), self.headers.get("X-Watchdog-Src")))
            body = seen["body"].encode()
            self.send_response(seen["status"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_relay_subcommand_posts_the_form_and_prints_the_lines(stub, monkeypatch, capsys, tmp_path):
    base, seen = stub
    seen["body"] = json.dumps({"ok": True, "lines": ["원장    등재", "승계    1/1건 승계"]}, ensure_ascii=False)
    pf = tmp_path / "p.txt"
    pf.write_text("이어 받아라\n둘째 줄", encoding="utf-8")
    got = _cli(monkeypatch, capsys, "relay", "7", "--old-id8", OLD, "--old-sid", OLD_SID, "--new-id8", NEW,
               "--cwd", "/w/x", "--prompt-file", str(pf), "--name", "판 3", "--delay", "90", "--stop",
               base=base)
    assert got == (0, "원장    등재\n승계    1/1건 승계\n", "")
    [(path, body, token, src)] = seen["reqs"]
    assert (path, token, src) == ("/api/issues/7/relay", "t0ken", "cli:relay-guard")
    assert urllib.parse.parse_qs(body) == {"old_id8": [OLD], "old_sid": [OLD_SID], "new_id8": [NEW],
                                           "cwd": ["/w/x"], "prompt": ["이어 받아라\n둘째 줄"], "name": ["판 3"],
                                           "delay": ["90"], "stop": ["1"]}
    seen["status"], seen["body"] = 409, '{"ok": false, "msg": "refused: #7 산 세션"}'
    assert _cli(monkeypatch, capsys, "relay", "7", "--old-id8", OLD, base=base) == (1, "refused: #7 산 세션\n", "")
    seen["status"], seen["body"] = 500, '{"ok": false, "msg": "저장소 오류"}'
    rc, out, err = _cli(monkeypatch, capsys, "relay", "7", "--old-id8", OLD, base=base)
    assert rc == 2 and out == "" and "저장소 오류" in err
    for args in (("relay",), ("relay", "x", "--old-id8", OLD), ("relay", "7"),
                 ("relay", "7", "--old-id8", OLD, "--prompt-file", str(tmp_path / "없음"))):
        rc, out, err = _cli(monkeypatch, capsys, *args, base=base)
        assert rc == 2 and out == "", args


def test_permit_json_prints_the_whole_answer(stub, monkeypatch, capsys):
    base, seen = stub
    seen["body"] = '{"ok": true, "msg": "ok: 묶인 이슈 1건", "issues": [7], "team": false}'
    rc, out, err = _cli(monkeypatch, capsys, "permit", OLD, "--json", base=base)
    assert rc == 0 and json.loads(out) == {"ok": True, "msg": "ok: 묶인 이슈 1건", "issues": [7], "team": False}
    assert _cli(monkeypatch, capsys, "permit", OLD, base=base) == (0, "ok: 묶인 이슈 1건\n", "")
    seen["status"], seen["body"] = 409, '{"ok": false, "msg": "refused: #7 x"}'
    rc, out, _e = _cli(monkeypatch, capsys, "permit", OLD, "--json", base=base)
    assert rc == 1 and json.loads(out)["msg"] == "refused: #7 x"


def test_relay_guard_relay_roundtrip_personal(conn, monkeypatch, capsys, tmp_path):
    """CLI → 라우트 → 기록 왕복(개인 모드)."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    a, b, _c, _d = _bound_fixture(conn)
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, "relay", str(a), "--old-id8", OLD, "--new-id8", NEW,
                            "--delay", "120", "--stop", base=lc.base)
    assert rc == 0, err
    heads = [ln[:6] for ln in out.splitlines()]
    assert heads == ["원장    ", "승계    ", "잠금    ", "정지    "]
    assert {r["issue_id"] for r in tracker.issues_of_session(conn, NEW)} == {a, b}
    assert [w["payload"] for w in _work(conn, "stop")] == [{"bg_id": OLD, "if_alive": NEW}]


# ── 6. relay.main — 개인은 띄우고 기록, 팀은 콘솔이 넣는다 ─────────────────────────

class _Done:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _fake_subprocess(relay, monkeypatch, run):
    """`relay.subprocess` 자리만 갈아 낀다 — 진짜 `subprocess.run` 을 고치면 스위트 전역이 그 가짜를 받는다."""
    monkeypatch.setattr(relay, "subprocess", types.SimpleNamespace(
        run=run, SubprocessError=subprocess.SubprocessError, TimeoutExpired=subprocess.TimeoutExpired,
        DEVNULL=subprocess.DEVNULL))


def _main(relay, monkeypatch, tmp_path, capsys, guard, *, kind="background", extra=()):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OLD_SID)
    monkeypatch.setattr(relay, "GUARD_CLI", "/bin/relay-guard-stub")
    monkeypatch.setattr(relay, "handoff_gate", lambda cwd: (True, "판 저장됨(테스트)"))
    monkeypatch.setattr(relay, "load_job_state", lambda bg, jobs_dir=None: {"name": "판 2", "respawnFlags": []})
    monkeypatch.setattr(relay, "agents_rows", lambda *a, **kw: [{"id": OLD, "kind": kind}])
    monkeypatch.setattr(relay, "append_log", lambda line, path=None: None)
    monkeypatch.setattr(relay, "ensure_exclude", lambda cwd: None)
    _fake_subprocess(relay, monkeypatch, guard)
    rc = relay.main(["--cwd", str(tmp_path), *extra])
    out = capsys.readouterr()
    return rc, out.out, out.err


def _guard(calls, permit, relay_answer=(0, "원장    등재\n승계    1/1건 승계\n잠금    lease: 1건\n정지    예약됨\n"),
           facts=(1, '{"error": "없는 이슈"}'), asked_facts=None):
    """허가·이어달리기 답. 손 이름 세션은 허가 뒤에 주 이슈의 이름 재료(`facts`)를 묻는다(이슈 #1994) — 그 물음은
    `calls` 가 아니라 `asked_facts` 에 적는다(허가·이어달리기 차례를 재는 시험이 그대로 선다)."""
    def run(argv, **kw):
        if argv[1] == "facts":
            if asked_facts is not None:
                asked_facts.append(argv[2])
            return _Done(*facts)
        calls.append(argv)
        if argv[1] == "permit":
            return _Done(0, json.dumps(permit, ensure_ascii=False))
        if argv[1] == "relay":
            i = argv.index("--prompt-file") if "--prompt-file" in argv else -1
            calls.append(open(argv[i + 1], encoding="utf-8").read() if i >= 0 else None)
            return _Done(*relay_answer)
        raise AssertionError(f"모르는 호출: {argv}")
    return run


def test_main_personal_launches_here_then_records_through_the_console(monkeypatch, tmp_path, capsys):
    relay = _load_relay()
    launched, calls = [], []
    monkeypatch.setattr(relay, "launch", lambda argv, cwd: launched.append(argv) or (0, "", NEW))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: pytest.fail("로컬 setsid 정지는 관제소가 없을 때만"))
    rc, out, err = _main(relay, monkeypatch, tmp_path, capsys,
                         _guard(calls, {"ok": True, "msg": "ok: 묶인 이슈 1건", "issues": [7], "team": False}))
    assert rc == 0, err
    assert len(launched) == 1
    assert calls[0] == ["/bin/relay-guard-stub", "permit", OLD, "--json"]
    rel = calls[1]
    assert rel[:3] == ["/bin/relay-guard-stub", "relay", "7"]
    assert rel[rel.index("--old-id8") + 1] == OLD and rel[rel.index("--new-id8") + 1] == NEW
    assert rel[rel.index("--old-sid") + 1] == OLD_SID and "--stop" in rel
    assert rel[rel.index("--delay") + 1] == str(relay.STOP_DELAY_SEC)
    assert "--prompt-file" not in rel                       # 개인 모드는 프롬프트를 안 보낸다(여기서 띄웠다)
    for head in ("원장    등재", "승계    1/1건 승계", "잠금    lease: 1건", "정지    예약됨"):
        assert head in out.splitlines(), out


def test_main_personal_record_failure_does_not_claim_a_stop(monkeypatch, tmp_path, capsys):
    """새 세대는 이미 떴다 — 기록이 실패해도 rc 0 이고, 정지를 예약했다고 말하지 않는다."""
    relay = _load_relay()
    calls = []
    monkeypatch.setattr(relay, "launch", lambda argv, cwd: (0, "", NEW))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: pytest.fail("로컬 정지 금지"))
    rc, out, _err = _main(relay, monkeypatch, tmp_path, capsys,
                          _guard(calls, {"ok": True, "msg": "ok", "issues": [], "team": False},
                                 relay_answer=(2, "", "관제소에 닿지 못했다(http://x): refused")))
    assert rc == 0
    assert calls[1][:3] == ["/bin/relay-guard-stub", "relay", "0"]
    stop = [ln for ln in out.splitlines() if ln.startswith("정지    ")]
    assert stop and "예약 못 함" in stop[0] and "손으로 닫아라" in stop[0], out


def test_main_team_hands_the_launch_to_the_console(monkeypatch, tmp_path, capsys):
    relay = _load_relay()
    calls = []
    monkeypatch.setattr(relay, "launch", lambda *a, **k: pytest.fail("팀 모드는 이 머신에서 띄우지 않는다"))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: pytest.fail("팀 모드는 콘솔이 정지를 넣는다"))
    answer = (0, "발사    queued #9 — x\n원장    y\n승계    z\n잠금    w\n정지    v\n")
    rc, out, err = _main(relay, monkeypatch, tmp_path, capsys,
                         _guard(calls, {"ok": True, "msg": "ok", "issues": [7, 8], "team": True}, answer),
                         extra=("--model", "opus", "--effort", "high"))
    assert rc == 0, err
    rel = calls[1]
    assert rel[:3] == ["/bin/relay-guard-stub", "relay", "7"]
    assert "--new-id8" not in rel and rel[rel.index("--cwd") + 1] == str(tmp_path)
    assert rel[rel.index("--name") + 1] == "판 3"
    assert (rel[rel.index("--model") + 1], rel[rel.index("--effort") + 1]) == ("opus", "high")
    assert "3세대" in calls[2]                                   # 프롬프트 파일의 글
    assert not os.path.exists(rel[rel.index("--prompt-file") + 1])   # 다 쓰면 지운다
    assert "발사    queued #9 — x" in out.splitlines()


def test_main_team_hands_the_console_name_for_a_hand_named_session(monkeypatch, tmp_path, capsys):
    """이슈 #1994 — 손 이름 세션(`판 2`)이 주 이슈에 묶였으면 관제소가 지은 이름(relay-facts `next_name`)으로 넣는다."""
    relay = _load_relay()
    calls, asked = [], []
    monkeypatch.setattr(relay, "launch", lambda *a, **k: pytest.fail("팀 모드는 이 머신에서 띄우지 않는다"))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: pytest.fail("팀 모드는 콘솔이 정지를 넣는다"))
    answer = (0, "발사    queued #9 — x\n원장    y\n승계    z\n잠금    w\n정지    v\n")
    facts = (0, json.dumps({"title": "구현", "pos": None, "root": 7, "next_name": "#7 4회 구현", "pan": None},
                           ensure_ascii=False))
    rc, out, err = _main(relay, monkeypatch, tmp_path, capsys,
                         _guard(calls, {"ok": True, "msg": "ok", "issues": [7, 8], "team": True}, answer,
                                facts=facts, asked_facts=asked))
    assert rc == 0, err
    assert asked == ["7"]
    rel = calls[1]
    assert rel[:3] == ["/bin/relay-guard-stub", "relay", "7"]
    assert rel[rel.index("--name") + 1] == "#7 4회 구현"
    assert "새 세션  「판 3」" in out and "이름    「#7 4회 구현」 — 관제소가 #7 이름으로 지었다" in out.splitlines()


def test_main_team_refusal_launches_nothing(monkeypatch, tmp_path, capsys):
    relay = _load_relay()
    calls = []
    monkeypatch.setattr(relay, "launch", lambda *a, **k: pytest.fail("띄우면 안 된다"))
    rc, out, err = _main(relay, monkeypatch, tmp_path, capsys,
                         _guard(calls, {"ok": True, "msg": "ok", "issues": [7], "team": True},
                                (1, "refused: #7 산 세션\n")))
    assert rc == 4 and "refused: #7 산 세션" in err


@pytest.mark.parametrize("answer", [
    _Done(0, '{"ok": true, "msg": "ok"}'),                   # 옛 관제소 — 묶인 이슈를 안 알려 준다
    _Done(0, "ok: 묶인 이슈 1건"),                            # JSON 아님
    _Done(1, '{"ok": false, "msg": "refused: #7 x"}'),
    _Done(2, "", "관제소에 닿지 못했다"),
], ids=["old-console", "not-json", "refused", "unreachable"])
def test_main_refuses_when_the_permit_answer_is_not_a_yes(monkeypatch, tmp_path, capsys, answer):
    """못 물어봄(rc 2 — 콘솔 꺼짐)은 「허가하지 않았다」가 아니라 「못 물어봤다 — 콘솔이 떠 있는지 보라」다(리뷰 M3 —
    열린 결정 5 의 동작 변화가 처음 드러나는 자리). 나머지는 관제소가 답을 했으니 지금 글 그대로다."""
    relay = _load_relay()
    monkeypatch.setattr(relay, "launch", lambda *a, **k: pytest.fail("띄우면 안 된다"))
    rc, _out, err = _main(relay, monkeypatch, tmp_path, capsys, lambda argv, **kw: answer)
    assert rc == 4
    if answer.returncode == 2:
        assert "handoff-relay: 거부 — 관제소에 못 물어봤다 — 콘솔이 떠 있는지 보라(관제소에 닿지 못했다)" in err, err
        assert "허가하지 않았다" not in err
    else:
        assert "허가하지 않았다" in err and "콘솔이 떠 있는지" not in err


def test_main_without_a_console_relays_alone(monkeypatch, tmp_path, capsys):
    """관제소 없는 머신(트리 못 찾음) — 묻지 않고 띄우고, 정지는 지금처럼 이 머신의 setsid 예약이다."""
    relay = _load_relay()
    stops = []
    monkeypatch.setattr(relay, "launch", lambda argv, cwd: (0, "", NEW))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: stops.append(a) or OLD)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OLD_SID)
    monkeypatch.setattr(relay, "GUARD_CLI", "")
    monkeypatch.setattr(relay, "handoff_gate", lambda cwd: (True, "판 저장됨(테스트)"))
    monkeypatch.setattr(relay, "load_job_state", lambda bg, jobs_dir=None: {"name": "판 2", "respawnFlags": []})
    monkeypatch.setattr(relay, "agents_rows", lambda *a, **kw: [{"id": OLD, "kind": "background"}])
    monkeypatch.setattr(relay, "append_log", lambda line, path=None: None)
    monkeypatch.setattr(relay, "ensure_exclude", lambda cwd: None)
    _fake_subprocess(relay, monkeypatch, lambda *a, **k: pytest.fail("묻지 않는다"))
    rc = relay.main(["--cwd", str(tmp_path)])
    out = capsys.readouterr().out.splitlines()
    assert rc == 0 and stops == [(OLD, NEW, relay.STOP_DELAY_SEC)]
    assert "허가    관제소 못 찾음 — 묻지 않음" in out
    assert "원장    관제소 없음" in out and "잠금    해당 없음" in out
