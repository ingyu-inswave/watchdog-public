"""팀 콘솔 P3 Task 10 — 사람·실행기 관리 API `/api/people…`·`/api/executors…`(이슈 #1157).

진짜 소켓의 콘솔(`LiveConsole`)을 팀 모드로 띄워 요청을 **지나가며** 잰다. 권한(R2)은 라우트와 함께 여기서 박는다:
사람 관리는 관리자, 실행기는 주인(남의 것은 관리자), 기본 실행기는 주인만. 403 이 핸들러 안의 `except Exception` 에
삼켜지지 않고 클라이언트까지 닿는지, 평문 토큰이 발급 응답 말고 어디에도 없는지, 개인 모드는 404 인지.
"""
import json
import os
import socket
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import people_api
import tracker
import ui
from helpers import LiveConsole

TOKEN = "people-api-shared-token"
FORM_CT = "application/x-www-form-urlencoded"
ADMIN_POSTS = ("/api/people/add", "/api/people/role", "/api/people/disable", "/api/people/enable")
EXECUTOR_POSTS = ("/api/executors/new", "/api/executors/revoke", "/api/executors/default")


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("people api: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"people api: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    tracker.connect().close()
    with lc:
        yield lc


class Who:
    """로그인한 사람 — 쿠키 헤더와 그 세션의 CSRF."""

    def __init__(self, lc, login, role, uid, cookie, csrf):
        self.lc, self.login, self.role, self.uid, self.csrf = lc, login, role, uid, csrf
        self.cookie = {"Cookie": f"{auth.COOKIE}={cookie}"}

    def get(self, path):
        return self.lc.request("GET", path, self.cookie)

    def post(self, path, fields=None, *, csrf=None, headers=None):
        h = {**self.cookie, "Content-Type": FORM_CT, "X-Watchdog-Src": "web"}
        if csrf is not False:
            h["X-Watchdog-Token"] = self.csrf if csrf is None else csrf
        h.update(headers or {})
        return self.lc.request("POST", path, h, urllib.parse.urlencode(fields or {}).encode())

    def json(self, path, fields=None, **kw):
        status, h, text = self.post(path, fields, **kw)
        return status, json.loads(text), h


def _who(lc, login, role="member"):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return Who(lc, login, role, uid, cookie, csrf)


@pytest.fixture
def ada(team):
    return _who(team, "ada", "admin")


@pytest.fixture
def mia(team):
    return _who(team, "mia", "member")


def _db(sql, *args):
    c = tracker.connect()
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


# ── 표: 라우트마다 권한 동작이 걸렸다 ───────────────────────────────────────

def test_post_perm_table_has_people_and_executor_rows():
    for path in ADMIN_POSTS:
        assert console.post_perm(path) == "people.admin", path
    for path in EXECUTOR_POSTS:
        assert console.post_perm(path) == "executor.own", path
    assert people.PERMS["people.admin"] == "admin" and people.PERMS["executor.own"] == "member"
    assert people.PERMS["executor.any"] == "admin" and people.PERMS["view"] == "member"


def test_people_api_owns_only_its_paths():
    assert people_api.owns_get("/api/people") and people_api.owns_get("/api/executors")
    assert not people_api.owns_get("/api/people/add") and not people_api.owns_get("/api/peoplex")
    assert people_api.owns_post("/api/people/add") and people_api.owns_post("/api/executors/new")
    assert not people_api.owns_post("/api/people") and not people_api.owns_post("/api/executor/beat")
    assert not people_api.owns_post("/api/peoplex") and not people_api.owns_post("/api/repos/add")


# ── 개인 모드: 404 ──────────────────────────────────────────────────────────

def test_personal_mode_has_no_people_routes(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        for path in ("/api/people", "/api/executors", "/api/people/", "/api/people/add"):
            status, _h, _b = lc.request("GET", path, {"X-Watchdog-Token": TOKEN})
            assert status == 404, path
        for path in ADMIN_POSTS + EXECUTOR_POSTS:
            status, _h, body = lc.request(
                "POST", path, {"X-Watchdog-Token": TOKEN, "Content-Type": FORM_CT}, b"login=x&name=y")
            assert status == 404, (path, status)
    assert _db("SELECT COUNT(*) FROM user WHERE github_login<>''")[0][0] == 0     # 아무것도 안 만들어졌다


# ── 로그인 없이 ─────────────────────────────────────────────────────────────

def test_anonymous_gets_401_not_data(team):
    for path in ("/api/people", "/api/executors"):
        status, _h, body = team.request("GET", path)
        assert status == 401, path
        assert "ada" not in body and "people" not in body
    for path in ADMIN_POSTS + EXECUTOR_POSTS:
        status, _h, _b = team.request("POST", path, {"Content-Type": FORM_CT, "X-Watchdog-Token": TOKEN}, b"x=1")
        assert status == 401, path
    assert _db("SELECT COUNT(*) FROM user WHERE github_login<>''")[0][0] == 0


# ── GET /api/people ─────────────────────────────────────────────────────────

def test_member_can_list_people(team, ada, mia):
    status, h, text = mia.get("/api/people")
    assert status == 200 and h["content-type"].startswith("application/json")
    assert "no-store" in h["cache-control"]
    rows = {p["login"]: p for p in json.loads(text)["people"]}
    assert rows["ada"]["role"] == "admin" and rows["mia"]["role"] == "member"
    assert rows["ada"]["bound"] is False and rows["ada"]["disabled"] is False
    assert "" in rows                                    # 개인 사람(「나」)도 보인다 — 로그인 없는 행이다
    assert "클로드" not in text                           # 클로드 행은 사람 목록에 없다


def test_get_view_denied_reaches_the_client_as_403(team, mia, monkeypatch):
    """GET 핸들러 안의 Forbidden 도 500 이 아니라 403 이다(핸들러의 except Exception 이 삼키지 않는다)."""
    monkeypatch.setitem(people.PERMS, "view", "admin")
    for path in ("/api/people", "/api/executors"):
        status, h, body = mia.get(path)
        assert status == 403, (path, status, body[:100])
        assert h["content-type"].startswith("application/json")


# ── POST /api/people/* — 관리자만 ───────────────────────────────────────────

@pytest.mark.parametrize("path", ADMIN_POSTS)
def test_member_forbidden_on_people_admin_routes_and_nothing_changes(team, ada, mia, path):
    before = _db("SELECT id, github_login, role, disabled FROM user ORDER BY id")
    status, obj, h = mia.json(path, {"login": "newbie", "role": "admin", "id": str(ada.uid)})
    assert status == 403 and h["content-type"].startswith("application/json"), (status, obj)
    assert [tuple(r) for r in _db("SELECT id, github_login, role, disabled FROM user ORDER BY id")] == \
        [tuple(r) for r in before]


def test_admin_adds_a_person_and_duplicates_are_409(team, ada):
    status, obj, _ = ada.json("/api/people/add", {"login": "bob", "name": "밥"})
    assert status == 200 and obj["person"]["login"] == "bob" and obj["person"]["role"] == "member"
    assert obj["person"]["name"] == "밥" and obj["person"]["bound"] is False
    status, obj, _ = ada.json("/api/people/add", {"login": "BOB"})
    assert status == 409 and "이미" in obj["error"]
    status, obj, _ = ada.json("/api/people/add", {"login": "-bad"})
    assert status == 400
    status, obj, _ = ada.json("/api/people/add", {"login": "carl", "role": "owner"})
    assert status == 400
    status, obj, _ = ada.json("/api/people/add", {"login": "dina", "role": "admin"})
    assert status == 200 and obj["person"]["role"] == "admin"
    assert _db("SELECT COUNT(*) FROM user WHERE github_login IN ('bob','carl','dina')")[0][0] == 2


def test_admin_changes_role_by_login_or_id_and_disable_enable(team, ada, mia):
    status, obj, _ = ada.json("/api/people/role", {"login": "mia", "role": "admin"})
    assert status == 200 and obj["person"]["role"] == "admin"
    status, obj, _ = ada.json("/api/people/role", {"id": str(mia.uid), "role": "member"})
    assert status == 200 and obj["person"]["role"] == "member"
    assert ada.json("/api/people/role", {"login": "mia", "role": "root"})[0] == 400
    assert ada.json("/api/people/role", {"login": "nobody", "role": "admin"})[0] == 404
    assert ada.json("/api/people/role", {"id": "99999", "role": "admin"})[0] == 404
    assert ada.json("/api/people/role", {"id": "abc", "role": "admin"})[0] == 404
    status, obj, _ = ada.json("/api/people/disable", {"login": "mia"})
    assert status == 200 and obj["person"]["disabled"] is True
    assert mia.get("/api/people")[0] == 401              # 끈 사람의 쿠키는 그 자리에서 죽는다
    status, obj, _ = ada.json("/api/people/enable", {"login": "mia"})
    assert status == 200 and obj["person"]["disabled"] is False
    assert mia.get("/api/people")[0] == 401              # R15 — 다시 켜도 옛 쿠키는 되살아나지 않는다
    assert _db("SELECT COUNT(*) FROM login_session WHERE user_id=?", mia.uid)[0][0] == 0


def test_cannot_touch_the_claude_row(team, ada):
    c = tracker.connect()
    try:
        cid = people.claude_user(c)["id"]
    finally:
        c.close()
    for path, f in (("/api/people/role", {"role": "admin"}), ("/api/people/disable", {}),
                    ("/api/people/enable", {})):
        assert ada.json(path, {"id": str(cid), **f})[0] == 404


def test_last_login_admin_demote_and_disable_are_409(team, ada):
    """R23 — 로그인할 수 있는 마지막 관리자(자기 자신)를 내리거나 끄는 요청은 409, 아무것도 안 바뀐다."""
    status, obj, _ = ada.json("/api/people/role", {"login": "ada", "role": "member"})
    assert status == 409 and "관리자" in obj["error"]
    status, obj, _ = ada.json("/api/people/disable", {"login": "ada"})
    assert status == 409
    assert _db("SELECT role, disabled FROM user WHERE id=?", ada.uid)[0][:] == ("admin", 0)
    assert ada.get("/api/people")[0] == 200              # 세션도 살아 있다
    # 둘째 관리자가 생기면 첫째는 내려갈 수 있다
    assert ada.json("/api/people/add", {"login": "bob", "role": "admin"})[0] == 200
    assert ada.json("/api/people/role", {"login": "ada", "role": "member"})[0] == 200


def test_csrf_header_is_required_and_must_be_this_sessions(team, ada, mia):
    for kw in ({"csrf": False}, {"csrf": "wrong"}, {"csrf": mia.csrf}, {"csrf": TOKEN}):
        status, obj, _ = ada.json("/api/people/add", {"login": "eve"}, **kw)
        assert status == 403 and obj["error"] == "토큰 불일치", kw
    assert not _db("SELECT 1 FROM user WHERE github_login='eve'")


def test_forbidden_precedes_csrf_for_members(team, mia):
    """멤버는 헤더 토큰이 맞아도 틀려도 403 이다 — 권한 거절이 먼저다(핸들러까지 가지 않는다)."""
    assert mia.json("/api/people/add", {"login": "eve"})[0] == 403
    assert mia.json("/api/people/add", {"login": "eve"}, csrf="wrong")[0] == 403


def test_unknown_action_is_404_for_admin(team, ada):
    assert ada.json("/api/people/nope")[0] == 404
    assert ada.json("/api/people/")[0] == 404
    assert ada.json("/api/executors/nope")[0] == 404


def test_executor_token_cannot_manage_people_or_executors(team, ada):
    """실행기 토큰은 관리자 소유라도 이 API 에 닿지 못한다 — 실행기 끝점만 받는다(결정 1158.4 의 6, 이슈 #1159
    Task 5 의 진입 경로 좁히기). P3 때는 멤버 상한의 403 이었다."""
    c = tracker.connect()
    try:
        eid, token = people.executor_new(c, ada.uid, "tower")
    finally:
        c.close()
    h = {"X-Watchdog-Token": token, "Content-Type": FORM_CT}
    for path in ADMIN_POSTS + EXECUTOR_POSTS:
        assert team.request("POST", path, h, b"login=x&name=y&id=z")[0] == 401, path
    assert not _db("SELECT 1 FROM executor WHERE name='y'")


# ── 실행기: 발급·목록 ───────────────────────────────────────────────────────

def test_member_issues_own_executor_and_plaintext_appears_only_there(team, ada, mia):
    status, obj, h = mia.json("/api/executors/new", {"name": "Laptop 1"})
    assert status == 200 and obj["id"] == "mia-laptop-1" and obj["token"].startswith(people.TOKEN_PREFIX)
    assert "no-store" in h["cache-control"]
    token = obj["token"]
    row = _db("SELECT user_id, token_hash FROM executor WHERE id=?", obj["id"])[0]
    assert row["user_id"] == mia.uid and token not in row["token_hash"] and len(row["token_hash"]) == 64
    c = tracker.connect()
    try:
        assert people.executor_by_token(c, token)["id"] == obj["id"]
    finally:
        c.close()
    # 평문 토큰은 발급 응답 한 곳뿐 — 어떤 GET 응답에도, 어떤 사람(관리자 포함)에게도 없다
    for who in (mia, ada):
        for path in ("/api/executors", "/api/people", "/issues", "/settings", "/notifications", "/"):
            status, _h, body = who.get(path)
            assert token not in body, (who.login, path)
            assert row["token_hash"] not in body, (who.login, path)
    status, _h, body = team.request("GET", "/login")
    assert token not in body
    # 발급 로그(ops.log)에도 평문이 안 남는다
    log = open(console.OPS_LOG, encoding="utf-8", errors="replace").read() if os.path.exists(console.OPS_LOG) else ""
    assert token not in log


def test_executor_name_is_required_and_bounded(team, mia):
    for name in ("", "   ", "x" * 65):
        assert mia.json("/api/executors/new", {"name": name})[0] == 400, repr(name)
    assert mia.json("/api/executors/new", {"name": "x" * 64})[0] == 200
    assert not _db("SELECT 1 FROM executor WHERE name='' ")


def test_executor_list_member_sees_own_admin_sees_all(team, ada, mia):
    bob = _who(team, "bob")
    ea = ada.json("/api/executors/new", {"name": "a"})[1]["id"]
    em = mia.json("/api/executors/new", {"name": "m"})[1]["id"]
    eb = bob.json("/api/executors/new", {"name": "b"})[1]["id"]
    ids = lambda who: {e["id"] for e in json.loads(who.get("/api/executors")[2])["executors"]}  # noqa: E731
    assert ids(mia) == {em}
    assert ids(bob) == {eb}
    assert {ea, em, eb} <= ids(ada) and "local" in ids(ada)
    one = json.loads(mia.get("/api/executors")[2])["executors"][0]
    assert one["mine"] is True and one["owner"] == "mia" and one["is_default"] is False
    assert set(one) == {"id", "user_id", "owner", "owner_name", "name", "created", "revoked_at",
                        "last_beat", "is_default", "mine"}


def test_http_issue_is_self_only_even_for_admin(team, ada, mia):
    """R25 — 남의 몫 토큰은 그 사람 행세 자격이라 HTTP 발급은 자기 몫뿐이다. 관리자도 403, 행은 안 만들어진다."""
    before = _db("SELECT COUNT(*) FROM executor")[0][0]
    for who, other in ((mia, "ada"), (mia, "ADA"), (ada, "mia"), (ada, "MIA"), (ada, "nobody"), (mia, "nobody")):
        status, obj, _ = who.json("/api/executors/new", {"name": "x", "login": other})
        assert status == 403 and "token" not in obj, (who.login, other)
    assert _db("SELECT COUNT(*) FROM executor")[0][0] == before
    # 자기 몫은 된다 — login 을 자기 아이디(대소문자 달라도)로 줘도, 안 줘도
    assert mia.json("/api/executors/new", {"name": "x"})[0] == 200
    status, obj, _ = mia.json("/api/executors/new", {"name": "y", "login": "MIA"})
    assert status == 200 and obj["id"] == "mia-y"
    status, obj, _ = ada.json("/api/executors/new", {"name": "x", "login": "ada"})
    assert status == 200 and obj["id"] == "ada-x"
    assert _db("SELECT user_id FROM executor WHERE id='mia-y'")[0][0] == mia.uid


# ── 실행기: 폐기 ────────────────────────────────────────────────────────────

def test_member_revokes_own_but_not_others_admin_can(team, ada, mia):
    bob = _who(team, "bob")
    mine = mia.json("/api/executors/new", {"name": "m"})[1]
    bobs = bob.json("/api/executors/new", {"name": "b"})[1]
    status, obj, _ = mia.json("/api/executors/revoke", {"id": bobs["id"]})
    assert status == 403                                   # 남의 것
    assert _db("SELECT revoked_at FROM executor WHERE id=?", bobs["id"])[0][0] == ""
    status, obj, _ = mia.json("/api/executors/revoke", {"id": "no-such"})
    assert status == 403                                   # 없는 것도 멤버에겐 403 — 존재 여부를 안 알린다
    status, obj, _ = mia.json("/api/executors/revoke", {"id": mine["id"]})
    assert status == 200 and obj["revoked"] is True
    assert mia.json("/api/executors/revoke", {"id": mine["id"]})[1]["revoked"] is False
    c = tracker.connect()
    try:
        assert people.executor_by_token(c, mine["token"]) is None
        assert people.executor_by_token(c, bobs["token"]) is not None
    finally:
        c.close()
    status, obj, _ = ada.json("/api/executors/revoke", {"id": bobs["id"]})      # 관리자는 남의 것도
    assert status == 200 and obj["revoked"] is True
    c = tracker.connect()
    try:
        assert people.executor_by_token(c, bobs["token"]) is None
    finally:
        c.close()
    assert ada.json("/api/executors/revoke", {"id": "no-such"})[0] == 404
    assert ada.json("/api/executors/revoke", {})[0] == 404


# ── 실행기: 기본 ────────────────────────────────────────────────────────────

def test_default_executor_owner_only_even_for_admin(team, ada, mia):
    em = mia.json("/api/executors/new", {"name": "m"})[1]["id"]
    ea = ada.json("/api/executors/new", {"name": "a"})[1]["id"]
    # 멤버가 남의 것을 자기 기본으로 — 403
    assert mia.json("/api/executors/default", {"id": ea})[0] == 403
    # 관리자도 남의 것은 못 고른다(default 는 주인만)
    assert ada.json("/api/executors/default", {"id": em})[0] == 403
    assert _db("SELECT default_executor FROM user WHERE id IN (?, ?)", ada.uid, mia.uid)[0][0] == ""
    assert [r[0] for r in _db("SELECT default_executor FROM user WHERE id IN (?, ?)", ada.uid, mia.uid)] == ["", ""]
    # 자기 것은 된다
    status, obj, _ = mia.json("/api/executors/default", {"id": em})
    assert status == 200 and obj["default"] == em
    assert _db("SELECT default_executor FROM user WHERE id=?", mia.uid)[0][0] == em
    assert json.loads(mia.get("/api/executors")[2])["executors"][0]["is_default"] is True
    # 없는 것 404, 폐기된 것 400, 빈 값은 해제
    assert mia.json("/api/executors/default", {"id": "no-such"})[0] == 404
    mia.json("/api/executors/revoke", {"id": em})
    assert _db("SELECT default_executor FROM user WHERE id=?", mia.uid)[0][0] == ""     # 폐기가 기본도 비운다
    assert mia.json("/api/executors/default", {"id": em})[0] == 400
    em2 = mia.json("/api/executors/new", {"name": "m2"})[1]["id"]
    assert mia.json("/api/executors/default", {"id": em2})[0] == 200
    assert mia.json("/api/executors/default", {"id": ""})[0] == 200
    assert _db("SELECT default_executor FROM user WHERE id=?", mia.uid)[0][0] == ""


# ── 403 이 핸들러 안 try 에 삼켜지지 않는다 ─────────────────────────────────

def test_forbidden_inside_the_api_layer_is_403_not_500(team, ada, mia, monkeypatch):
    """`people_api.post` 가 던진 Forbidden 이 콘솔 래퍼의 `except Exception` 을 지나 403 으로 닿는다.
    같은 래퍼가 그 밖의 예외는 JSON 500 으로 낸다."""
    def _boom_forbidden(*a, **kw):
        raise auth.Forbidden("deep")
    monkeypatch.setattr(people_api, "_executors_new", _boom_forbidden)
    monkeypatch.setitem(people_api._EXECUTOR_ACTIONS, "new", _boom_forbidden)
    status, obj, h = mia.json("/api/executors/new", {"name": "x"})
    assert status == 403 and h["content-type"].startswith("application/json")

    def _boom(*a, **kw):
        raise RuntimeError("boom")
    monkeypatch.setitem(people_api._EXECUTOR_ACTIONS, "new", _boom)
    status, obj, h = mia.json("/api/executors/new", {"name": "x"})
    assert status == 500 and h["content-type"].startswith("application/json") and "RuntimeError" in obj["error"]
    status, _h, _b = mia.get("/api/executors")
    assert status == 200                                       # 한 요청의 실패가 다음 요청을 막지 않는다


# ── 로그인 화면 안내 ────────────────────────────────────────────────────────

def test_login_page_points_to_the_cli_only_while_no_login_admin_exists(team):
    status, _h, body = team.request("GET", "/login")
    assert status == 200 and "watchdog user add" in body and "--admin" in body
    c = tracker.connect()
    try:
        people.add(c, "ada", role="admin")
    finally:
        c.close()
    status, _h, body = team.request("GET", "/login")
    assert status == 200 and "watchdog user add" not in body
    assert ui.SETUP_HINT not in body


def test_login_page_stays_hint_while_only_non_admins_exist(team):
    c = tracker.connect()
    try:
        people.add(c, "mia")
    finally:
        c.close()
    assert "watchdog user add" in team.request("GET", "/login")[2]


def test_startup_hint_prints_only_in_team_mode_without_login_admin(monkeypatch, capsys):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    console._team_setup_hint()
    assert "watchdog user add" in capsys.readouterr().out
    c = tracker.connect()
    try:
        people.add(c, "ada", role="admin")
    finally:
        c.close()
    console._team_setup_hint()
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    console._team_setup_hint()
    assert capsys.readouterr().out == ""


# ── 두 겹: 진입의 동작 검사가 없어도 API 층이 스스로 막는다 ─────────────────

def test_api_layer_checks_the_action_itself_without_the_entry_gate(monkeypatch):
    """`people_api.post` 를 콘솔 진입(`post_perm`) 없이 직접 불러도 멤버는 사람 관리를 못 한다 — 진입 검사가
    빠지는 회귀가 곧바로 구멍이 되지 않게 API 층이 같은 동작을 한 번 더 잰다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    try:
        mia = people.add(c, "mia")
    finally:
        c.close()
    auth.bind(auth.Principal(mia, "member", "cookie", csrf="x"))
    try:
        for action in ("add", "role", "disable", "enable"):
            with pytest.raises(auth.Forbidden):
                people_api.post(f"/api/people/{action}", {"login": ["zed"], "id": [str(mia)], "role": ["admin"]})
        assert not _db("SELECT 1 FROM user WHERE github_login='zed'")
        assert _db("SELECT role FROM user WHERE id=?", mia)[0][0] == "member"
    finally:
        auth.clear()
