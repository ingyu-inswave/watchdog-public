"""돌아갈 곳 거르기(`auth.safe_next`)와 로그인 라우트가 없는 콘솔(이슈 #1157 → #2294).

GitHub 로그인 웹 흐름은 팀 모드와 함께 콘솔에서 걷었고 서버 모듈(`server/webauth.py`, 시험 `test_server_auth.py`)이
맡는다. 콘솔에는 `back`·`next` 값을 거르는 `safe_next` 만 남았다(`fetchstate`·`remoteview` 가 쓴다).
"""
import http.client
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
from helpers import LiveConsole


def _call(lc, method, path, headers=None, body=b""):
    """(status, 헤더 목록 [(이름 소문자, 값)], 본문) — Set-Cookie 가 둘이라 dict 로 접지 않는다."""
    port = urllib.parse.urlparse(lc.base).port
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request(method, path, body=body or None, headers=headers or {})
        r = conn.getresponse()
        data = r.read().decode("utf-8", "replace")
        return r.status, [(k.lower(), v) for k, v in r.getheaders()], data
    finally:
        conn.close()


# ── safe_next ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", [
    "//evil.example", "https://evil", "/\\evil", "\\evil", "http:/evil", "javascript:alert(1)",
    "/\tevil", "/x\r\nSet-Cookie: a=b", "/x\nfoo", "/a\x00b", "/a b", "/a\x7fb", "/é",
    "", None, "issues", "?x=1", "/ /evil", "/a\\b",
])
def test_safe_next_rejects_to_issues(raw):
    assert auth.safe_next(raw) == "/issues"


@pytest.mark.parametrize("raw", ["/issues", "/issues/7", "/issues?state=open&x=1", "/", "/a/b%20c?d=e#f"])
def test_safe_next_keeps_app_paths(raw):
    assert auth.safe_next(raw) == raw


@pytest.mark.parametrize("raw", [
    "/..", "/../x", "/../phish/", "/a/../x", "/a/..", "/./x", "/a/./b", "/.",
    "/%2e%2e/x", "/%2E%2E/x", "/%2e./x", "/.%2e/x", "/a/%2E./x", "/a/%2e%2E/x", "/%2e/x", "/a/%2E",
    "/a/../x?y=1", "/a/%2e%2e?y=1", "/a/..#f",
])
def test_safe_next_rejects_dot_segments(raw):
    """점 마디(`.`·`..`·퍼센트 변형)는 `Location: /watchdog/../x` 로 접두 밖에 닿는다(최종 리뷰 I1)."""
    assert auth.safe_next(raw) == "/issues"


@pytest.mark.parametrize("raw", [
    "/code/r/main/blob/.github/x", "/a/..foo/b", "/a/foo../b", "/.github", "/a/.hidden?x=1", "/a/b.c/d",
    "/a?x=/../y", "/a?next=/%2e%2e/y", "/a#/../f", "/a/%252e%252e/b", "/a/%2e%2efoo", "/a/...",
])
def test_safe_next_keeps_dot_file_segments(raw):
    """마디 전체가 점 하나·둘일 때만 거절한다 — 점 파일 경로와 쿼리·조각 속 `..` 은 통과."""
    assert auth.safe_next(raw) == raw


# ── 콘솔에는 로그인 라우트가 없다 ─────────────────────────────────────────────

def test_console_has_no_login_routes():
    with LiveConsole() as lc:
        for path in ("/login", "/auth/github/start", "/auth/github/callback?code=x&state=y"):
            assert _call(lc, "GET", path)[0] == 404, path
        for path in ("/logout",):
            assert _call(lc, "POST", path, {"Content-Type": "application/x-www-form-urlencoded"},
                         b"token=x")[0] == 404, path
