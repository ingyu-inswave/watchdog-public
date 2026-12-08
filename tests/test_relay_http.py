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
import issues
import people
import sessguard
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


def _work(conn, kind):
    out = [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]
    for r in out:
        r["payload"] = json.loads(r["payload"])
    return out


def test_permit_answer_names_the_bound_issues_and_the_mode(conn, monkeypatch):
    """relay 가 DB 를 안 열므로 묶인 이슈(주 이슈 먼저)와 모드를 허가 답이 알려 준다."""
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda c, iid, caller="", **kw: (True, ""))
    a, b, _c, _d = _bound_fixture(conn)
    code, obj = issues.handle_relay_api("permit", OLD)
    assert (code, obj) == (200, {"ok": True, "msg": "ok: 묶인 이슈 2건 — 인계해도 된다", "issues": [a, b],
                                 "team": False})          # 발사문·폴더는 원장으로 넘길 때만 온다(이슈 #20111)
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
