"""팀 콘솔 P3 Task 7 — 쓰기 검사를 auth 한 자리로, 관리자 전용 라우트(이슈 #1157).

- 폼 토큰·헤더 토큰은 `auth.form_ok`·`auth.header_ok` 한 자리가 잰다(콘솔에 공유 토큰 직접 대조 0).
- 관리자 전용 라우트는 `perm` 칸(표 행) 또는 `console.ADMIN_CHAIN`(옛 사슬 라우트)이 동작 이름을 대고,
  요청 진입의 한 자리가 `auth.require` 로 잰다. 멤버는 403, 관리자는 핸들러까지 간다.
- 개인 모드는 응답이 그대로다 — 폼이 싣는 토큰 값도, 관리자 라우트도.
"""
import ast
import os
import re
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import batch
import config
import console
import issues
import people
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

# 관리자 전용 라우트 표 — (경로, 동작). 콘솔의 표(`perm` 칸·`ADMIN_CHAIN`)와 같아야 한다.
# 구현 첫 단계에서 `grep -n 'Route(\|u.path ==\|u.path.startswith' console.py` 로 뽑았다.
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
# 개인 모드에서만 관리자 전용인 라우트 — 팀 모드는 개인 큐 주인의 몫이라(`console.TEAM_PERSONAL_QUEUE`, 이슈 #1161
# Task 3) 진입은 `merge.own` 이고 대상 실행기 검사가 마저 한다(시험은 test_merge_perms).
PERSONAL_ADMIN_ROUTES = [
    ("/merge/auto", "merge.halt"),
    ("/merge/resume", "merge.halt"),
]
# 멤버 몫으로 내린 라우트 — 진입은 멤버도 열고(`settings.own`), 바뀐 팀 설정 칸이 있을 때만 핸들러가
# `settings.team` 을 요구한다(룰링 R21, 시험은 test_settings_scope). 이 표는 진입 동작만 지킨다.
OWN_ROUTES = [
    ("/settings/save", "settings.own"),
]
# 관리자 전용이 아닌 이웃 — 멤버도 지난다(403 아님).
MEMBER_OK = [
    f"/projects/{PK}/edit", f"/projects/{PK}/context", "/merge/push", "/merge/1/run", "/keys/save",
    "/issues/new", "/issues/7/log", "/inbox/new", "/notifications/read",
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


def test_admin_table_actions_exist_in_perms():
    for _path, action in ADMIN_ROUTES + PERSONAL_ADMIN_ROUTES:
        assert people.PERMS[action] == "admin", action
    for _path, action in OWN_ROUTES:
        assert people.PERMS[action] == "member", action
    for row in console.POST_ROUTES.routes():
        if row.perm:
            assert row.perm in people.PERMS, row.label
    for _kind, _pat, action in console.ADMIN_CHAIN:
        assert action in people.PERMS, action


def test_post_perm_table_matches_this_file():
    """콘솔의 표가 이 시험의 표와 같다 — 한쪽만 늘면 여기서 선다(이 시험은 개인 모드에서 돈다)."""
    assert not config.is_team()
    for path, action in ADMIN_ROUTES + PERSONAL_ADMIN_ROUTES:
        assert console.post_perm(path) == action, path
    for path, action in OWN_ROUTES:
        assert console.post_perm(path) == action, path
    for path in MEMBER_OK:
        assert console.post_perm(path) == "", path
    # 끝 슬래시·쿼리를 비껴가도 같은 동작이다(사슬이 같은 경로로 받는 변형)
    assert console.post_perm(f"/projects/{PK}/delete/") == "project.admin"
    assert console.post_perm("/batch/new") == "batch.admin"


# ── 실제 콘솔(팀 모드) ──────────────────────────────────────────────────────

@pytest.fixture
def team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("write auth: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"write auth: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    c = tracker.connect()
    c.close()
    with lc:
        yield lc


@pytest.fixture
def handlers(monkeypatch):
    """관리자 라우트의 핸들러를 표지로 갈아 끼운다 — 어느 요청이 핸들러까지 갔는지만 센다(진짜 쓰기 0)."""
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


def _login(role, login):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, uid


def _post(lc, path, headers, token):
    body = f"token={token}&x=1".encode()
    h = {**headers, "Content-Type": FORM_CT}
    if path.startswith("/api/"):
        h["X-Watchdog-Token"] = token
    return lc.request("POST", path, h, body)


@pytest.mark.parametrize("path,action", ADMIN_ROUTES)
def test_member_forbidden_admin_routes(team_console, handlers, path, action):
    member, m_csrf, _ = _login("member", "mia")
    status, h, body = _post(team_console, path, member, m_csrf)         # 멤버 자신의 올바른 토큰으로도
    assert status == 403, (path, status, body[:200])
    assert handlers == [], f"핸들러가 돌았다: {handlers}"
    assert SENTINEL not in body
    if path.startswith("/api/"):
        assert h["content-type"].startswith("application/json")         # 403 도 라우트의 응답 형식을 따른다
    admin, a_csrf, _ = _login("admin", "ada")
    status, _h, body = _post(team_console, path, admin, a_csrf)         # 관리자는 핸들러까지 간다
    assert status == 200 and SENTINEL in body, (path, status, body[:200])
    assert len(handlers) == 1


def test_member_reaches_neighbours_of_admin_routes(team_console, handlers):
    member, m_csrf, _ = _login("member", "mia")
    for path in MEMBER_OK:
        status, _h, body = _post(team_console, path, member, m_csrf)
        assert status != 403 or "권한" not in body, path                 # 권한 거절이 아니다(토큰 일치)
        assert status != 401, path


@pytest.mark.parametrize("path,action", OWN_ROUTES)
def test_member_reaches_own_scope_routes(team_console, handlers, path, action):
    """멤버 몫으로 내린 라우트 — 멤버도 핸들러까지 간다(바뀐 팀 설정 칸 검사는 핸들러 안, test_settings_scope)."""
    member, m_csrf, _ = _login("member", "mia")
    status, _h, body = _post(team_console, path, member, m_csrf)
    assert status == 200 and SENTINEL in body, (path, status, body[:200])
    assert len(handlers) == 1


def test_executor_token_cannot_use_admin_route(team_console, handlers):
    """실행기 토큰은 관리자 소유라도 관리자 라우트를 못 연다 — 실행기 끝점 밖은 진입에서 401 이다(결정 1158.4 의 6,
    이슈 #1159 Task 5). P3 때는 멤버 상한의 403 이었다."""
    c = tracker.connect()
    try:
        uid = people.add(c, "ada", role="admin")
        _eid, token = people.executor_new(c, uid, "laptop")
    finally:
        c.close()
    status, _h, body = team_console.request(
        "POST", "/api/repos/add", {"X-Watchdog-Token": token, "Content-Type": FORM_CT}, b"key=k")
    assert status == 401 and handlers == []


def test_forbidden_in_a_handler_becomes_403_in_one_place(team_console, monkeypatch):
    """핸들러 안에서 던진 `auth.Forbidden` 도 같은 자리가 403 으로 바꾼다(500 아님) — GET·POST 모두."""
    member, m_csrf, _ = _login("member", "mia")

    def _boom_post(*a, **kw):
        raise auth.Forbidden("log.write")

    def _boom_get(*a, **kw):
        raise auth.Forbidden("settings.team")
    monkeypatch.setattr(issues, "handle_log", _boom_post)
    monkeypatch.setattr(console, "handle_confirm", _boom_get)
    status, _h, body = _post(team_console, "/issues/7/log", member, m_csrf)
    assert status == 403, (status, body[:200])
    status, _h, body = team_console.request("GET", "/confirm?name=x", member)
    assert status == 403, (status, body[:200])


def test_team_form_csrf_required(team_console):
    """쿠키 세션 + 남의 CSRF → 403. 자기 CSRF → 폼 검사를 지난다."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "폼 검사", size="M")
    finally:
        c.close()
    me, my_csrf, _ = _login("member", "mia")
    _other, other_csrf, _ = _login("member", "bob")
    path = f"/issues/{iid}/log"
    for bad in (other_csrf, TOKEN, ""):
        status, _h, body = _post(team_console, path, me, bad)
        assert status == 403, (bad, status)
        assert "토큰 불일치" in body
    status, _h, body = _post(team_console, path, me, my_csrf)
    assert status != 403 and status != 401, (status, body[:200])


def test_team_header_token_accepts_own_csrf_only(team_console):
    """브라우저 fetch 는 페이지 토큰(=이 세션의 CSRF)을 `X-Watchdog-Token` 으로 보낸다(R13)."""
    me, my_csrf, _ = _login("member", "mia")
    _other, other_csrf, _ = _login("member", "bob")
    path = "/api/session/x/issues"            # 헤더 토큰 GET 라우트 — 읽기만 한다
    status, _h, _b = team_console.request("GET", path, {**me, "X-Watchdog-Token": my_csrf})
    assert status != 403, status
    for bad in (other_csrf, TOKEN, ""):
        hdr = {**me, "X-Watchdog-Token": bad} if bad else dict(me)
        status, _h, _b = team_console.request("GET", path, hdr)
        assert status == 403, (bad, status)


# ── header_ok 단위(R13) ─────────────────────────────────────────────────────

@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _h(token=None, cookie=None):
    out = {}
    if token is not None:
        out["X-Watchdog-Token"] = token
    if cookie is not None:
        out["Cookie"] = f"{auth.COOKIE}={cookie}"
    return out


def test_header_ok_cookie_with_matching_csrf(conn):
    uid = people.add(conn, "mia", role="member")
    cookie, csrf = auth.login_start(conn, uid, ip="", ua="")
    assert auth.header_ok(_h(csrf, cookie), conn=conn) is True


def test_header_ok_cookie_with_other_sessions_csrf(conn):
    uid = people.add(conn, "mia", role="member")
    other = people.add(conn, "bob", role="member")
    cookie, _csrf = auth.login_start(conn, uid, ip="", ua="")
    _c2, other_csrf = auth.login_start(conn, other, ip="", ua="")
    assert auth.header_ok(_h(other_csrf, cookie), conn=conn) is False
    assert auth.header_ok(_h(TOKEN, cookie), conn=conn) is False


def test_header_ok_without_cookie_any_header_is_false(conn):
    uid = people.add(conn, "mia", role="member")
    _cookie, csrf = auth.login_start(conn, uid, ip="", ua="")
    assert auth.header_ok(_h(csrf), conn=conn) is False
    assert auth.header_ok(_h(TOKEN), conn=conn) is False


def test_header_ok_empty_is_false(conn):
    uid = people.add(conn, "mia", role="member")
    cookie, _csrf = auth.login_start(conn, uid, ip="", ua="")
    assert auth.header_ok(_h("", cookie), conn=conn) is False
    assert auth.header_ok(_h(None, cookie), conn=conn) is False
    assert auth.header_ok({}, conn=conn) is False
    assert auth.header_ok(_h(""), conn=conn) is False


def test_header_ok_executor_token_still_works(conn):
    uid = people.add(conn, "mia", role="member")
    _eid, token = people.executor_new(conn, uid, "laptop")
    assert auth.header_ok(_h(token), conn=conn) is True


def test_header_ok_personal_unchanged(conn, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert auth.header_ok(_h(TOKEN), conn=conn) is True
    assert auth.header_ok(_h("nope"), conn=conn) is False
    assert auth.header_ok({}, conn=conn) is False


def test_require_in_personal_mode_never_opens_the_db(monkeypatch):
    """개인 모드에서 `require` 는 늘 통과하고 주체를 묻지 않는다(DB 를 안 연다). 표 밖 동작은 KeyError."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    calls = []
    real = auth.resolve
    monkeypatch.setattr(auth, "resolve", lambda *a, **k: calls.append(1) or real(*a, **k))
    auth.bind_request({})
    try:
        for action in people.PERMS:
            auth.require(action)
        assert calls == []
        with pytest.raises(KeyError):
            auth.require("no.such.action")
    finally:
        auth.clear()


# ── 개인 모드: 응답 그대로 ──────────────────────────────────────────────────

@pytest.fixture
def personal_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("write auth: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    c = tracker.connect()
    c.close()
    with LiveConsole() as lc:
        yield lc


def test_personal_forms_same_token(personal_console):
    """개인 모드의 폼이 싣는 `token` hidden 값은 공유 토큰 그대로다."""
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
    """개인 모드는 관리자 라우트도 지금처럼 공유 토큰 하나로 핸들러까지 간다."""
    for path, _action in ADMIN_ROUTES:
        status, _h, body = _post(personal_console, path, {}, TOKEN)
        assert status == 200 and SENTINEL in body, (path, status, body[:200])
        status, _h, _b = _post(personal_console, path, {}, "wrong")
        assert status == 403, path
    assert len(handlers) == len(ADMIN_ROUTES)


def test_team_page_token_is_the_session_csrf(team_console):
    """팀 모드 화면의 폼 토큰은 공유 토큰이 아니라 이 세션의 CSRF 다."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "팀 폼", size="M")
    finally:
        c.close()
    me, my_csrf, _ = _login("member", "mia")
    status, _h, body = team_console.request("GET", f"/issues/{iid}", me)
    assert status == 200
    values = re.findall(r'<input type="hidden" name="token" value="([^"]*)"', body)
    assert values and set(values) == {my_csrf}
    assert TOKEN not in body
