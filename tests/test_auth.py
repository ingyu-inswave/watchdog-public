"""auth 모듈 — 요청의 「누구」·쓰기 토큰(이슈 #1157, 팀 모드 갈래는 #2294 에서 걷었다).

여기서는 모듈 단독 계약만 잰다. 콘솔 배선(진입 게이트)은 tests/test_personal_gate.py·test_write_auth.py 가 잰다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import console
import people
import tracker

SHARED = "shared-token-for-tests"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    c = tracker.connect(str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    yield c
    c.close()


def _hdr(token=None):
    return {} if token is None else {"X-Watchdog-Token": token}


# ── 「누구」와 쓰기 토큰 ─────────────────────────────────────────────────────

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


# ── 요청 지역 상태 ──────────────────────────────────────────────────────────

def test_current_reads_request_local():
    assert auth.current() == auth.ANON
    p = auth.Principal(7, "admin", "shared")
    auth.bind(p)
    try:
        assert auth.current() is p
    finally:
        auth.clear()
    assert auth.current() == auth.ANON


def test_current_ignores_how_console_was_imported(monkeypatch):
    """콘솔이 `__main__` 으로 돌 때 `import console` 이 둘째 사본을 만들어도 「누구」는 auth 한 곳에서만 읽는다."""
    import types
    p = auth.Principal(7, "admin", "shared")
    twin = types.ModuleType("console")
    twin._REQ = types.SimpleNamespace(principal=auth.Principal(99, "admin", "none"))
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


def test_resolve_without_conn_reads_the_default_db(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("전체 connect")))
    p = auth.resolve(_hdr(SHARED))
    assert (p.user_id, p.via) == (people.personal_user(conn)["id"], "shared")


def test_acting_user_is_none_and_session_caller_reads_the_header():
    """개인 콘솔은 사람 정수 칸을 NULL 로 둔다(`acting_user`). 세션 호출 표식은 머리 하나로만 선다(이슈 #1491)."""
    assert auth.acting_user() is None
    auth.bind_request({auth.CALLER_HEADER: "Session"})
    try:
        assert auth.session_caller() is True
    finally:
        auth.clear()
    auth.bind_request({})
    try:
        assert auth.session_caller() is False
    finally:
        auth.clear()
