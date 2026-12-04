"""팀 콘솔 P3 Task 10 — `watchdog user …` · `executor token …` · `executor default`(이슈 #1157).

콘솔 머신 셸에서 DB 를 **직접** 여는 CLI 라 자식 프로세스로 돌리되, DB 는 시험마다의 tmp 파일이고(env
`WATCHDOG_TRACKER_DB`) 모드는 env `WATCHDOG_MODE` 로 세운다 — 라이브 `~/.watchdog` 에 닿지 않는다.
"""
import os
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import people
import tracker
from helpers import LiveConsole
from test_github_login import APP_SECRET, OPS, REAL_EXCHANGE, FakeGitHub, _call, _callback, _h, _start

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_USER = os.path.join(WD, "bin", "user")
BIN_EXECUTOR = os.path.join(WD, "bin", "executor")
BIN_WATCHDOG = os.path.join(WD, "bin", "watchdog")


@pytest.fixture
def env(tmp_path):
    return dict(os.environ, WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_MODE="team", HOME=str(tmp_path))


def run(env, script, *args, mode=None):
    e = dict(env)
    if mode:
        e["WATCHDOG_MODE"] = mode
    return subprocess.run([sys.executable, script, *args], cwd=WD, env=e, capture_output=True,
                          text=True, timeout=60)


@pytest.fixture
def db(monkeypatch):
    """팀 모드로 처음 연 DB(개인 사람 「나」는 꺼진 채 씨앗) — CLI 자식 프로세스도 같은 모드·같은 파일이다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    yield c
    c.close()


# ── 첫 관리자 -> 로그인 흐름 ────────────────────────────────────────────────

def test_cli_first_admin_then_login_flow(env, monkeypatch, tmp_path):
    secret = tmp_path / "github-login-secret"
    secret.write_text(APP_SECRET + "\n")
    os.chmod(secret, 0o600)
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "cid-123", "secret_file": str(secret)})
    monkeypatch.setattr(config, "OPS_SVC_BASE", OPS)
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    fake = FakeGitHub()
    monkeypatch.setattr(auth, "github_exchange",
                        lambda code, redirect_uri: REAL_EXCHANGE(code, redirect_uri, urlopen=fake.urlopen))
    r = run(env, BIN_USER, "add", "alice", "--admin", "--name", "앨리스")       # 빈 팀 DB 에서 첫 관리자
    assert r.returncode == 0, r.stderr
    assert "alice" in r.stdout and "admin" in r.stdout
    fake.user = {"id": 101, "login": "alice", "name": "Alice A"}
    with LiveConsole() as lc:
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
        assert code == 302 and _h(hdrs, "location") == ["/issues"]
        cookie = [c for c in _h(hdrs, "set-cookie") if c.startswith("wd_session=")][0].split(";", 1)[0]
        status, _h2, body = lc.request("GET", "/api/people", {"Cookie": cookie})
        assert status == 200 and '"login": "alice"' in body and '"role": "admin"' in body
        assert '"bound": true' in body
        # 목록에 없는 계정은 여전히 못 들어온다
        fake.user = {"id": 202, "login": "mallory", "name": "M"}
        _, oauth = _start(lc)
        code, hdrs, _ = _callback(lc, oauth)
        assert _h(hdrs, "location") == ["/login?err=not-allowed"]
    # 로그인한 뒤 같은 CLI 로 숫자 id 가 묶인 것이 보인다
    r = run(env, BIN_USER, "list")
    assert "묶임" in r.stdout


# ── add ─────────────────────────────────────────────────────────────────────

def test_add_rejects_duplicates_case_insensitive_and_bad_logins(env, db):
    assert run(env, BIN_USER, "add", "alice").returncode == 0
    for login in ("alice", "ALICE", "Alice"):
        r = run(env, BIN_USER, "add", login)
        assert r.returncode == 1 and "이미" in r.stderr, login
    r = run(env, BIN_USER, "add", "-bad")
    assert r.returncode != 0
    r = run(env, BIN_USER, "add", "a_b")
    assert r.returncode == 1 and "꼴" in r.stderr
    assert db.execute("SELECT COUNT(*) FROM user WHERE github_login<>''").fetchone()[0] == 1
    assert people.by_login(db, "alice")["role"] == "member"


def test_usage_errors_exit_2(env):
    assert run(env, BIN_USER).returncode == 2
    assert run(env, BIN_USER, "role", "alice", "owner").returncode == 2
    assert run(env, BIN_USER, "nope").returncode == 2
    assert run(env, BIN_EXECUTOR, "token").returncode == 2
    assert run(env, BIN_EXECUTOR, "token", "new").returncode == 2
    assert run(env, BIN_EXECUTOR, "token", "new", "a", "b").returncode == 2
    assert run(env, BIN_EXECUTOR, "token", "revoke", "x", "--user", "u").returncode == 2
    assert run(env, BIN_EXECUTOR, "default").returncode == 2
    assert run(env, BIN_EXECUTOR, "token", "list", "--bogus").returncode == 2


# ── 두 모양의 DB ────────────────────────────────────────────────────────────

def test_team_born_db_shows_disabled_personal_row_and_add_admin_works(env, db):
    assert db.execute("SELECT disabled FROM user WHERE kind='person'").fetchone()[0] == 1
    r = run(env, BIN_USER, "list")
    assert r.returncode == 0
    assert "모드: team" in r.stdout and "꺼짐" in r.stdout and "GitHub 없음" in r.stdout
    assert "로그인할 수 있는 관리자: 0명" in r.stdout and "watchdog user add" in r.stdout
    assert run(env, BIN_USER, "add", "ada", "--admin").returncode == 0
    r = run(env, BIN_USER, "list")
    assert "로그인할 수 있는 관리자: 1명" in r.stdout and "ada" in r.stdout
    assert "watchdog user add" not in r.stdout


def test_personal_born_then_team_shows_enabled_unbound_personal_admin(env, monkeypatch):
    """개인 모드로 처음 연 DB 를 팀 모드로 바꾸면 켜진 관리자 「나」가 GitHub 없이 남는다 — 목록이 그것을 밝힌다."""
    assert run(env, BIN_USER, "list", mode="personal").returncode == 0           # 씨앗이 개인 모드로 깔린다
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    db = tracker.connect()
    assert db.execute("SELECT disabled FROM user WHERE kind='person'").fetchone()[0] == 0
    db.close()
    r = run(env, BIN_USER, "list", mode="team")
    assert "켜짐" in r.stdout and "GitHub 없음" in r.stdout and "로그인하지 못한다" in r.stdout
    assert "안 센다" in r.stdout                                                     # 켜진 관리자로 보여도 세지 않는다
    assert "로그인할 수 있는 관리자: 0명" in r.stdout
    assert run(env, BIN_USER, "add", "ada", "--admin", mode="team").returncode == 0  # 첫 진짜 관리자는 어느 모양에서도
    assert "로그인할 수 있는 관리자: 1명" in run(env, BIN_USER, "list").stdout
    # 마지막 로그인 관리자는 「나」가 켜져 있어도 보호된다
    r = run(env, BIN_USER, "disable", "ada")
    assert r.returncode == 1 and "관리자" in r.stderr


# ── role / disable / enable ─────────────────────────────────────────────────

def test_role_disable_enable_roundtrip_and_unknown_person(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    run(env, BIN_USER, "add", "bob")
    assert run(env, BIN_USER, "role", "BOB", "admin").returncode == 0
    assert people.by_login(db, "bob")["role"] == "admin"
    assert run(env, BIN_USER, "role", "bob", "member").returncode == 0
    r = run(env, BIN_USER, "disable", "bob")
    assert r.returncode == 0 and people.by_login(db, "bob")["disabled"] == 1
    assert run(env, BIN_USER, "enable", "bob").returncode == 0
    assert people.by_login(db, "bob")["disabled"] == 0
    for cmd in (("role", "nobody", "admin"), ("disable", "nobody"), ("enable", "nobody")):
        r = run(env, BIN_USER, *cmd)
        assert r.returncode == 1 and "그런 사람이 없다" in r.stderr, cmd


def test_cli_disable_deletes_login_sessions(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    run(env, BIN_USER, "add", "bob")
    bob = people.by_login(db, "bob")["id"]
    auth.login_start(db, bob, ip="", ua="")
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 1
    assert run(env, BIN_USER, "disable", "bob").returncode == 0
    assert db.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


def test_last_admin_demote_and_disable_exit_1_and_change_nothing(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    for cmd in (("role", "ada", "member"), ("disable", "ada")):
        r = run(env, BIN_USER, *cmd)
        assert r.returncode == 1 and "마지막 관리자" in r.stderr, cmd
    row = people.by_login(db, "ada")
    assert (row["role"], row["disabled"]) == ("admin", 0)
    run(env, BIN_USER, "add", "bob", "--admin")
    assert run(env, BIN_USER, "role", "ada", "member").returncode == 0     # 둘째가 생기면 내려갈 수 있다
    r = run(env, BIN_USER, "disable", "bob")                                 # 이제 bob 이 마지막
    assert r.returncode == 1


# ── executor token ──────────────────────────────────────────────────────────

def test_token_new_prints_plaintext_once_and_stores_only_hash(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    r = run(env, BIN_EXECUTOR, "token", "new", "Tower 1", "--user", "ada")
    assert r.returncode == 0, r.stderr
    token = [ln for ln in r.stdout.splitlines() if ln.startswith("토큰: ")][0].split(": ", 1)[1]
    assert token.startswith(people.TOKEN_PREFIX) and "ada-tower-1" in r.stdout
    row = db.execute("SELECT * FROM executor WHERE id='ada-tower-1'").fetchone()
    assert row["token_hash"] and token not in "".join(str(v) for v in tuple(row))
    assert people.executor_by_token(db, token)["id"] == "ada-tower-1"
    # 목록·다른 어떤 명령도 평문을 다시 내지 않는다
    for args in (("token", "list"), ("token", "list", "--user", "ada"), ("default", "ada-tower-1", "--user", "ada")):
        out = run(env, BIN_EXECUTOR, *args)
        assert out.returncode == 0, (args, out.stderr)
        assert token not in out.stdout + out.stderr
    listed = run(env, BIN_EXECUTOR, "token", "list").stdout
    assert "ada-tower-1" in listed and "사용" in listed and "*" in listed        # 기본 표시
    assert row["token_hash"] not in listed


def test_token_revoke_and_default_rules(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    run(env, BIN_USER, "add", "bob")
    eid = [ln for ln in run(env, BIN_EXECUTOR, "token", "new", "t", "--user", "ada").stdout.splitlines()
           if ln.startswith("실행기를 만들었다")][0].split(": ", 1)[1].split(" ")[0]
    # 기본은 주인만: bob 이 ada 의 것을 기본으로 못 고른다
    r = run(env, BIN_EXECUTOR, "default", eid, "--user", "bob")
    assert r.returncode == 1 and "고를 수 있는" in r.stderr
    assert run(env, BIN_EXECUTOR, "default", eid, "--user", "ada").returncode == 0
    assert people.by_login(db, "ada")["default_executor"] == eid
    assert run(env, BIN_EXECUTOR, "default", "-", "--user", "ada").returncode == 0
    assert people.by_login(db, "ada")["default_executor"] == ""
    # 폐기: 두 번째는 이미 폐기됨, 없는 것은 1
    assert "폐기했다" in run(env, BIN_EXECUTOR, "token", "revoke", eid).stdout
    r = run(env, BIN_EXECUTOR, "token", "revoke", eid)
    assert r.returncode == 0 and "이미" in r.stdout
    r = run(env, BIN_EXECUTOR, "token", "revoke", "no-such")
    assert r.returncode == 1 and "없다" in r.stderr
    assert "폐기" in run(env, BIN_EXECUTOR, "token", "list").stdout
    r = run(env, BIN_EXECUTOR, "default", eid, "--user", "ada")                  # 폐기된 것은 못 고른다
    assert r.returncode == 1


def test_token_new_without_user_in_team_db_refuses_the_disabled_personal_row(env, db):
    r = run(env, BIN_EXECUTOR, "token", "new", "t")
    assert r.returncode == 1 and "--user" in r.stderr
    assert db.execute("SELECT COUNT(*) FROM executor WHERE token_hash<>''").fetchone()[0] == 0


def test_token_new_defaults_to_the_personal_person_in_personal_mode(env):
    r = run(env, BIN_EXECUTOR, "token", "new", "Laptop", mode="personal")
    assert r.returncode == 0, r.stderr
    db = tracker.connect()                                # 개인 모드로 처음 열린 DB
    try:
        row = db.execute("SELECT e.id, e.user_id FROM executor e WHERE e.token_hash<>''").fetchone()
        assert row["user_id"] == people.personal_user(db)["id"] and row["id"].startswith("user")
    finally:
        db.close()


def test_token_new_refuses_unknown_disabled_user_and_bad_names(env, db):
    run(env, BIN_USER, "add", "ada", "--admin")
    run(env, BIN_USER, "add", "bob")
    run(env, BIN_USER, "disable", "bob")
    for args in (("new", "t", "--user", "nobody"), ("new", "t", "--user", "bob"),
                 ("new", "  ", "--user", "ada"), ("new", "x" * 65, "--user", "ada")):
        r = run(env, BIN_EXECUTOR, "token", *args)
        assert r.returncode == 1, args
    assert db.execute("SELECT COUNT(*) FROM executor WHERE token_hash<>''").fetchone()[0] == 0


def test_executor_repo_still_does_not_open_the_db(env):
    r = run(env, BIN_EXECUTOR, "repo")                    # 인자 모자람 -> 사용법(2), DB 파일도 안 만든다
    assert r.returncode == 2 and "executor repo" in r.stderr


# ── watchdog 하위 명령 ──────────────────────────────────────────────────────

def test_watchdog_dispatches_user_and_lists_it_in_help(env):
    r = subprocess.run(["bash", BIN_WATCHDOG, "user", "list"], cwd=WD, env=env, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0 and "모드: team" in r.stdout
    h = subprocess.run(["bash", BIN_WATCHDOG, "help"], cwd=WD, env=env, capture_output=True, text=True, timeout=60)
    assert "  user" in h.stdout.splitlines()
    r = subprocess.run(["bash", BIN_WATCHDOG, "executor", "token", "list"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
