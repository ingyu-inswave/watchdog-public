"""쓰기 검사는 auth 한 자리로(이슈 #1157 P3 Task 7).

- 폼 토큰·헤더 토큰은 `auth.form_ok`·`auth.header_ok` 한 자리가 잰다(콘솔에 공유 토큰 직접 대조 0).
- 관리자 몫이던 라우트(저장소·프로젝트·배치·머지 큐)도 공유 토큰 하나로 핸들러까지 간다 — 역할 검사(`perm` 칸,
  `ADMIN_CHAIN`, `auth.require`)는 팀 모드와 함께 걷었다(이슈 #2294 판 B).
"""
import ast
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import batch
import console
import projects
import repos
import settings_page
import tracker
import merge_queue
from helpers import LiveConsole

TOKEN = "write-auth-shared-token"
FORM_CT = "application/x-www-form-urlencoded"
PK = "wa-proj"
SENTINEL = "SENTINEL-HANDLER-RAN"

# 팀 모드에서 관리자 몫이던 라우트 — (경로, 옛 동작 이름). 콘솔은 이제 공유 토큰만 잰다.
ADMIN_ROUTES = [
    ("/api/repos/add", "repo.admin"),
    ("/api/repos/enable", "repo.admin"),
    ("/api/repos/disable", "repo.admin"),
    ("/api/repos/set-default", "repo.admin"),
    ("/api/repos/bind", "repo.admin"),
    ("/projects/new", "project.admin"),
    (f"/projects/{PK}/delete", "project.admin"),
    ("/batch/new", "batch.admin"),
    ("/batch/1/run", "batch.admin"),
    ("/batch/1/toggle", "batch.admin"),
    ("/batch/1/schedules", "batch.admin"),
    ("/batch/1/delete", "batch.admin"),
]

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "console.py")


# ── 정적 그물 ───────────────────────────────────────────────────────────────

def _console_tree():
    with open(SRC, encoding="utf-8") as f:
        return ast.parse(f.read())


def _parents(tree):
    out = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[child] = node
    return out


def test_no_direct_shared_token_compare():
    """공유 토큰 직접 대조 0 — `_read_token()` 호출은 늦은 묶음(람다)과 기동 검사(main)에만 남는다.

    쓰기 검사는 `auth.form_ok`·`auth.header_ok`, 화면의 토큰은 `auth.page_token()` 이다."""
    tree = _console_tree()
    parents = _parents(tree)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_read_token":
            p = node
            while p in parents:
                p = parents[p]
                if isinstance(p, ast.Lambda) or (isinstance(p, ast.FunctionDef) and p.name == "main"):
                    break
            else:
                bad.append(node.lineno)
    assert bad == [], f"_read_token() 직접 호출: 줄 {bad}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_token_ok":
            names = {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            assert "_read_token" not in names, node.lineno
    defs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "report_upload_auth_ok" not in defs
    assert "handle_op" in defs and "handle_claude_run" in defs
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name in ("handle_op", "handle_claude_run"):
            assert "token" not in [a.arg for a in n.args.args], n.name   # 서버 토큰을 인자로 안 받는다


@pytest.fixture
def handlers(monkeypatch):
    """관리자 몫이던 라우트의 핸들러를 표지로 갈아 끼운다 — 어느 요청이 핸들러까지 갔는지만 센다(진짜 쓰기 0)."""
    ran = []

    def _page_stub(name):
        def fn(*a, **kw):
            ran.append(name)
            return 200, SENTINEL, ""
        return fn

    def _api_stub(action, form):
        ran.append("repos.handle_api")
        return 200, {"ok": True, "marker": SENTINEL}

    monkeypatch.setattr(repos, "handle_api", _api_stub)
    for mod, names in ((projects, ("handle_create", "handle_delete")),
                       (merge_queue, ("handle_auto_toggle", "handle_resume")),
                       (batch, ("handle_new", "handle_run", "handle_toggle", "handle_schedules", "handle_delete")),
                       (settings_page, ("handle_save",))):
        for n in names:
            monkeypatch.setattr(mod, n, _page_stub(f"{mod.__name__}.{n}"))
    return ran


def _post(lc, path, headers, token):
    body = f"token={token}&x=1".encode()
    h = {**headers, "Content-Type": FORM_CT}
    if path.startswith("/api/"):
        h["X-Watchdog-Token"] = token
    return lc.request("POST", path, h, body)


def test_header_ok_shared_token(tmp_path, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        assert auth.header_ok({"X-Watchdog-Token": TOKEN}, conn=conn) is True
        assert auth.header_ok({"X-Watchdog-Token": "nope"}, conn=conn) is False
        assert auth.header_ok({}, conn=conn) is False
    finally:
        conn.close()


# ── 응답 그대로 ──────────────────────────────────────────────────

@pytest.fixture
def personal_console(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("write auth: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    c = tracker.connect()
    c.close()
    with LiveConsole() as lc:
        yield lc


def test_personal_forms_same_token(personal_console):
    """폼이 싣는 `token` hidden 값은 공유 토큰 그대로다."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "개인 폼", size="M")
    finally:
        c.close()
    status, body = personal_console.get(f"/issues/{iid}")
    assert status == 200
    values = re.findall(r'<input type="hidden" name="token" value="([^"]*)"', body)
    assert values, "폼 토큰이 화면에 없다"
    assert set(values) == {TOKEN}


def test_personal_admin_routes_open_with_shared_token(personal_console, handlers):
    """관리자 몫이던 라우트도 공유 토큰 하나로 핸들러까지 간다."""
    routes = ADMIN_ROUTES + [("/merge/auto", ""), ("/merge/resume", ""), ("/settings/save", "")]
    for path, _action in routes:
        status, _h, body = _post(personal_console, path, {}, TOKEN)
        assert status == 200 and SENTINEL in body, (path, status, body[:200])
        status, _h, _b = _post(personal_console, path, {}, "wrong")
        assert status == 403, path
    assert len(handlers) == len(routes)
