"""팀 콘솔 P3 Task 4 — auth 모듈: 요청의 「누구」·로그인 세션·CSRF·헤더 토큰(이슈 #1157).

여기서는 모듈 단독 계약만 잰다. 콘솔 배선(진입 게이트)은 tests/test_team_gate.py 가 잰다.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import tracker

SHARED = "shared-token-for-tests"
DAY = 86400
_REAL_CONNECT = tracker.connect


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect(str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    yield c
    c.close()


@pytest.fixture
def team(conn, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    return conn


def _hdr(token=None, cookie=None):
    h = {}
    if token is not None:
        h["X-Watchdog-Token"] = token
    if cookie is not None:
        h["Cookie"] = f"{auth.COOKIE}={cookie}"
    return h


def _member(conn, login="alice", role="member"):
    return people.add(conn, login, role=role)


# ── 개인 모드 ───────────────────────────────────────────────────────────────

def test_personal_resolves_personal_admin(conn):
    me = people.personal_user(conn)["id"]
    for h, via in (({}, "none"), (_hdr(SHARED), "shared"), (_hdr("wrong"), "none")):
        p = auth.resolve(h, conn=conn)
        assert (p.user_id, p.role, p.via) == (me, "admin", via)


def test_personal_page_token_is_shared_token(conn):
    assert auth.page_token() == SHARED
    assert auth.form_ok(SHARED) is True
    assert auth.form_ok("") is False and auth.form_ok("nope") is False
    assert auth.header_ok(_hdr(SHARED)) is True
    assert auth.header_ok(_hdr("")) is False and auth.header_ok({}) is False


def test_token_eq_is_fail_closed():
    assert auth._eq("a", "a") is True
    assert auth._eq("", "") is False and auth._eq("a", "") is False and auth._eq("", "a") is False
    assert console._token_ok is auth._eq


# ── 팀 모드: 쿠키 세션 ──────────────────────────────────────────────────────

def test_team_cookie_session(team):
    uid = _member(team, role="admin")
    cookie, csrf = auth.login_start(team, uid, ip="1.2.3.4", ua="UA")
    p = auth.resolve(_hdr(cookie=cookie), conn=team)
    assert (p.user_id, p.role, p.via, p.csrf) == (uid, "admin", "cookie", csrf)
    assert auth.resolve(_hdr(cookie=cookie + "x"), conn=team) == auth.ANON
    assert auth.resolve({}, conn=team) == auth.ANON
    auth.logout(team, cookie)
    assert auth.resolve(_hdr(cookie=cookie), conn=team) == auth.ANON


def test_team_never_falls_back_to_personal_person(team):
    """씨앗은 처음 연 모드가 정한다 — 개인 모드로 처음 연 DB 의 관리자 '나' 가 팀 모드에서 열리면 안 된다."""
    assert people.personal_user(team)["disabled"] == 0
    assert auth.resolve({}, conn=team) == auth.ANON
    assert auth.resolve(_hdr(SHARED), conn=team) == auth.ANON


def test_csrf_bound_to_session(team, monkeypatch):
    a, b = _member(team, "alice"), _member(team, "bob")
    ca, csrf_a = auth.login_start(team, a, ip="", ua="")
    cb, csrf_b = auth.login_start(team, b, ip="", ua="")
    assert csrf_a and csrf_b and csrf_a != csrf_b
    monkeypatch.setattr(auth, "current", lambda: auth.resolve(_hdr(cookie=cb), conn=team))
    assert auth.form_ok(csrf_b) is True
    assert auth.form_ok(csrf_a) is False
    assert auth.form_ok(SHARED) is False
    assert auth.form_ok("") is False
    assert auth.page_token() == csrf_b


def test_team_form_ok_rejects_without_cookie_session(team, monkeypatch):
    monkeypatch.setattr(auth, "current", lambda: auth.ANON)
    assert auth.form_ok("") is False and auth.form_ok(SHARED) is False
    assert auth.page_token() == ""


def test_team_shared_token_rejected(team):
    p = auth.resolve(_hdr(SHARED), conn=team)
    assert p == auth.ANON
    assert auth.header_ok(_hdr(SHARED), conn=team) is False


def test_disabled_user_session_dies(team):
    uid = _member(team)
    cookie, _ = auth.login_start(team, uid, ip="", ua="")
    assert auth.resolve(_hdr(cookie=cookie), conn=team).user_id == uid
    people.set_disabled(team, uid, True)
    assert auth.resolve(_hdr(cookie=cookie), conn=team) == auth.ANON
    # R15 — 끄면 그 사람의 세션 행을 지운다. 다시 켜도 옛 쿠키는 되살아나지 않는다(새로 로그인한다).
    assert team.execute("SELECT COUNT(*) FROM login_session WHERE user_id=?", (uid,)).fetchone()[0] == 0
    people.set_disabled(team, uid, False)
    assert auth.resolve(_hdr(cookie=cookie), conn=team) == auth.ANON


def test_session_expiry(team, monkeypatch):
    uid = _member(team)
    t0 = time.time()
    monkeypatch.setattr(auth, "_now", lambda: t0)
    cookie, _ = auth.login_start(team, uid, ip="", ua="")
    # 13일 뒤 한 번 쓰면 미사용 시계가 리셋된다
    monkeypatch.setattr(auth, "_now", lambda: t0 + 13 * DAY)
    assert auth.resolve(_hdr(cookie=cookie), conn=team).user_id == uid
    monkeypatch.setattr(auth, "_now", lambda: t0 + 26 * DAY)
    assert auth.resolve(_hdr(cookie=cookie), conn=team).user_id == uid
    # 만든 지 30일이 넘으면 계속 써도 끊긴다(절대 수명)
    monkeypatch.setattr(auth, "_now", lambda: t0 + 31 * DAY)
    assert auth.resolve(_hdr(cookie=cookie), conn=team) == auth.ANON
    # 14일 미사용
    monkeypatch.setattr(auth, "_now", lambda: t0)
    c2, _ = auth.login_start(team, uid, ip="", ua="")
    monkeypatch.setattr(auth, "_now", lambda: t0 + 15 * DAY)
    assert auth.resolve(_hdr(cookie=c2), conn=team) == auth.ANON


def test_expire_deletes_dead_rows(team, monkeypatch):
    uid, off = _member(team, "alice"), _member(team, "bob")
    t0 = time.time()
    monkeypatch.setattr(auth, "_now", lambda: t0)
    live, _ = auth.login_start(team, uid, ip="", ua="")
    idle, _ = auth.login_start(team, uid, ip="", ua="")
    people.set_disabled(team, off, True)            # 끌 때 세션 행은 이미 지워진다(R15)
    gone, _ = auth.login_start(team, off, ip="", ua="")      # 꺼진 사람 몫으로 남은 행 — expire 가 치운다
    team.execute("UPDATE login_session SET last_seen=? WHERE id_hash=?",
                 (auth._stamp(t0 - 15 * DAY), auth._hash(idle)))
    team.commit()
    assert auth.expire(team, now=t0) == 2
    left = {r[0] for r in team.execute("SELECT id_hash FROM login_session")}
    assert left == {auth._hash(live)}
    assert auth.expire(team, now=t0 + 31 * DAY) == 1
    assert team.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


def test_last_seen_touched_at_most_once_a_minute(team, monkeypatch):
    uid = _member(team)
    t0 = time.time()
    monkeypatch.setattr(auth, "_now", lambda: t0)
    cookie, _ = auth.login_start(team, uid, ip="", ua="")
    seen = lambda: team.execute("SELECT last_seen FROM login_session").fetchone()[0]  # noqa: E731
    first = seen()
    monkeypatch.setattr(auth, "_now", lambda: t0 + 30)
    auth.resolve(_hdr(cookie=cookie), conn=team)
    assert seen() == first
    monkeypatch.setattr(auth, "_now", lambda: t0 + 90)
    auth.resolve(_hdr(cookie=cookie), conn=team)
    assert seen() == auth._stamp(t0 + 90)


# ── 팀 모드: 실행기 토큰 ────────────────────────────────────────────────────

def test_executor_token_member_cap(team):
    uid = _member(team, role="admin")
    eid, token = people.executor_new(team, uid, "laptop")
    p = auth.resolve(_hdr(token), conn=team)
    assert (p.user_id, p.role, p.via, p.executor_id) == (uid, "member", "executor", eid)
    assert p.csrf == ""
    assert auth.header_ok(_hdr(token), conn=team) is True
    assert auth.resolve(_hdr(token + "x"), conn=team) == auth.ANON
    people.executor_revoke(team, eid, by=uid)
    assert auth.resolve(_hdr(token), conn=team) == auth.ANON
    assert auth.header_ok(_hdr(token), conn=team) is False


def test_executor_token_dies_with_owner(team):
    uid = _member(team)
    _, token = people.executor_new(team, uid, "laptop")
    people.set_disabled(team, uid, True)
    assert auth.resolve(_hdr(token), conn=team) == auth.ANON


def test_cookie_beats_executor_token(team):
    uid = _member(team, role="admin")
    cookie, _ = auth.login_start(team, uid, ip="", ua="")
    _, token = people.executor_new(team, uid, "laptop")
    p = auth.resolve({**_hdr(token), **_hdr(cookie=cookie)}, conn=team)
    assert p.via == "cookie" and p.role == "admin"
    assert auth.header_ok({**_hdr(token), **_hdr(cookie=cookie)}, conn=team) is False


# ── 쿠키·감사 주소·평문 ────────────────────────────────────────────────────

def test_cookie_flags(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    monkeypatch.setattr(config, "COOKIE_SECURE", True)
    assert auth.set_cookie_header("abc") == "wd_session=abc; Path=/watchdog/; HttpOnly; SameSite=Lax; Secure"
    gone = auth.set_cookie_header("", clear=True)
    assert gone.startswith("wd_session=; Path=/watchdog/; HttpOnly; SameSite=Lax; Secure") and "Max-Age=0" in gone
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert auth.set_cookie_header("abc") == "wd_session=abc; Path=/watchdog/; HttpOnly; SameSite=Lax"
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert auth.set_cookie_header("abc") == "wd_session=abc; Path=/; HttpOnly; SameSite=Lax"


def test_audit_ip_last_xff():
    assert auth.audit_ip({"X-Forwarded-For": "1.1.1.1, 2.2.2.2"}, "9.9.9.9") == "2.2.2.2"
    assert auth.audit_ip({"X-Forwarded-For": " 3.3.3.3 "}, "9.9.9.9") == "3.3.3.3"
    assert auth.audit_ip({}, "9.9.9.9") == "9.9.9.9"
    assert auth.audit_ip({"X-Forwarded-For": ""}, "9.9.9.9") == "9.9.9.9"


def test_identity_ignores_source_address(team):
    """출처 주소·XFF 로 사람이 정해지지 않는다."""
    h = {"X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1"}
    assert auth.resolve(h, conn=team) == auth.ANON


def test_db_has_no_plain_secret(team):
    uid = _member(team)
    cookie, csrf = auth.login_start(team, uid, ip="1.2.3.4", ua="UA")
    _, token = people.executor_new(team, uid, "laptop")
    rows = team.execute("SELECT * FROM login_session").fetchall()
    assert len(rows) == 1
    dump = " ".join(str(v) for r in rows for v in tuple(r))
    assert cookie not in dump and cookie.removeprefix("wds_") not in dump
    assert rows[0]["id_hash"] == auth._hash(cookie) and len(rows[0]["id_hash"]) == 64
    assert csrf == rows[0]["csrf"] and csrf != cookie     # csrf 는 대조용으로 평문 보관(쿠키가 아니다)
    ex = " ".join(str(v) for r in team.execute("SELECT * FROM executor") for v in tuple(r))
    assert token not in ex


def test_forbidden_via_require(team, monkeypatch):
    uid = _member(team)
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(uid, "member", "cookie"))
    auth.require("view")
    with pytest.raises(auth.Forbidden):
        auth.require("people.admin")
    with pytest.raises(KeyError):
        auth.require("no.such.action")


def test_current_reads_request_local():
    assert auth.current() == auth.ANON
    p = auth.Principal(7, "member", "cookie", csrf="c")
    auth.bind(p)
    try:
        assert auth.current() is p
    finally:
        auth.clear()
    assert auth.current() == auth.ANON


def test_current_ignores_how_console_was_imported(monkeypatch):
    """콘솔이 `__main__` 으로 돌 때 `import console` 이 둘째 사본을 만들어도 「누구」는 auth 한 곳에서만 읽는다."""
    import types
    p = auth.Principal(7, "member", "cookie", csrf="c")
    twin = types.ModuleType("console")
    twin._REQ = types.SimpleNamespace(principal=auth.Principal(99, "admin", "cookie"))
    monkeypatch.setitem(sys.modules, "console", twin)
    monkeypatch.setitem(sys.modules, "__main__", twin)
    auth.bind(p)
    try:
        assert auth.current() is p
    finally:
        auth.clear()
    assert auth.current() == auth.ANON


def test_bind_lazy_resolves_once_on_first_ask():
    calls = []
    p = auth.Principal(3, "admin", "shared")
    auth.bind_lazy(lambda: calls.append(1) or p)
    try:
        assert calls == []
        assert auth.current() is p and auth.current() is p
        assert calls == [1]
    finally:
        auth.clear()


def test_resolve_without_conn_is_fail_closed_when_db_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "nope" / "missing.db"))
    p = auth.resolve({})
    assert p.user_id is None and p == auth.UNAVAILABLE        # 권한 없음 — 게이트는 401 이 아니라 503(이슈 #1314)
    assert not (tmp_path / "nope" / "missing.db").exists()       # 가벼운 연결은 파일을 만들지 않는다


def test_resolve_without_conn_reads_the_default_db(team, monkeypatch, tmp_path):
    uid = _member(team)
    cookie, _csrf = auth.login_start(team, uid, ip="1.2.3.4", ua="t")
    team.commit()
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("전체 connect")))
    assert auth.resolve(_hdr(cookie=cookie)).user_id == uid


# ── 하루 한 번 정리(remind.main) ────────────────────────────────────────────

def _remind_main(monkeypatch, tmp_path, expire):
    import remind
    db = str(tmp_path / "r.db")
    real = _REAL_CONNECT
    real(db).close()
    sent = []
    monkeypatch.setattr(remind.tracker, "connect", lambda: real(db))
    monkeypatch.setattr(remind, "rows_for", lambda c: [])
    monkeypatch.setattr(remind, "digest", lambda picked: "오늘 1")
    monkeypatch.setattr(remind.notify, "prune", lambda c: None)
    monkeypatch.setattr(remind.work, "prune", lambda c: None)
    monkeypatch.setattr(remind.notify, "emit_detail", lambda *a, **k: sent.append(a) or (True, ""))
    monkeypatch.setattr(remind.auth, "expire", expire)
    remind.main()
    return sent


def test_remind_main_runs_expire_and_survives_its_failure(monkeypatch, tmp_path, capsys):
    calls = []
    assert _remind_main(monkeypatch, tmp_path, lambda c: calls.append(1) or 0)
    assert calls == [1]

    def boom(c):
        raise RuntimeError("expire boom")
    assert _remind_main(monkeypatch, tmp_path, boom)          # 요약은 그래도 나간다
    assert "로그인 세션 정리 실패: expire boom" in capsys.readouterr().err


def test_team_form_ok_requires_cookie_via(team, monkeypatch):
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(7, "member", "executor", csrf="x"))
    assert auth.form_ok("x") is False


def test_team_form_ok_accepts_session_token_without_csrf(team, monkeypatch):
    """세션 토큰은 헤더로 온다 — 브라우저가 저절로 싣지 않으니 CSRF 대상이 아니다(이슈 #1159 Task 11 Ruling).
    실행기·서비스 토큰과 쿠키 세션은 지금 그대로다(쿠키는 제 CSRF 만)."""
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(7, "member", "session", issue_id=3))
    assert auth.form_ok("") is True and auth.form_ok("아무거나") is True
    for via in ("executor", "service", "none", "shared"):
        monkeypatch.setattr(auth, "current", lambda via=via: auth.Principal(7, "member", via, csrf="x"))
        assert auth.form_ok("") is False and auth.form_ok("x") is False, via
    monkeypatch.setattr(auth, "current", lambda: auth.Principal(7, "member", "cookie", csrf="c"))
    assert auth.form_ok("") is False and auth.form_ok("c") is True
