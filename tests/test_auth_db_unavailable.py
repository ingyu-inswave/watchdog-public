"""인증 해석 중 DB 오류는 401 이 아니라 503 이다(이슈 #1314).

팀 콘솔의 `tracker.db` 가 잠깐 잠기면(`database is locked`) `auth.resolve` 가 주체를 못 가린다. 그것을 401
「로그인 필요」로 내면 실행기는 토큰 폐기로 읽고 영구 정지한다(종료 코드 3, 유닛이 다시 안 띄운다) — 2026-10-27
타워 실행기가 그렇게 멈췄다. 「토큰이 틀렸다」와 「지금은 못 가린다」를 갈라, 뒤쪽은 503 + `Retry-After` 로 낸다.
실행기는 5xx 를 네트워크 오류로 접어 다시 붙는다(`test_executor_daemon` 의 상태 코드 표).
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import people
import tracker
from test_executor_api import _call, _executor, team  # noqa: F401 — 픽스처 재사용


def _locked(*_a, **_k):
    raise sqlite3.OperationalError("database is locked")


def test_resolve_db_error_is_unavailable_not_anon(monkeypatch, tmp_path):
    """주체는 여전히 「아무도 아님」(fail-closed)이지만, 토큰이 틀린 ANON 과는 갈린다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "nope" / "missing.db"))
    p = auth.resolve({})
    assert p == auth.UNAVAILABLE and p != auth.ANON
    assert p.user_id is None and p.role == ""


def test_resolve_query_error_is_unavailable(team, monkeypatch):
    _uid, _eid, tok = _executor()
    monkeypatch.setattr(people, "executor_by_token", _locked)
    assert auth.resolve({"X-Watchdog-Token": tok}) == auth.UNAVAILABLE


@pytest.mark.parametrize("method,path", [("GET", "/api/executor/work?free=1"),
                                         ("POST", "/api/executor/beat"),
                                         ("POST", "/api/executor/hello")])
def test_executor_endpoint_answers_503_while_db_locked(team, monkeypatch, method, path):
    _uid, _eid, tok = _executor()
    monkeypatch.setattr(people, "executor_by_token", _locked)
    hdrs = {"X-Watchdog-Token": tok, "Content-Type": "application/json"}
    status, headers, text = team.request(method, path, headers=hdrs, body=b"{}" if method == "POST" else b"")
    assert status == 503, (path, status, text)
    assert headers.get("retry-after", "").isdigit()
    assert "로그인 필요" not in json.loads(text)["error"]


def test_people_api_answers_503_while_db_locked(team, monkeypatch):
    """로그인 게이트 쪽(실행기 끝점 밖)도 같다 — 쿠키를 못 가린 것은 로그인이 없는 것이 아니다."""
    _uid, _eid, tok = _executor()
    monkeypatch.setattr(people, "executor_by_token", _locked)
    status, _obj = _call(team, "GET", "/api/people", tok)
    assert status == 503


def test_revoked_token_still_401(team):
    """DB 가 멀쩡하면 폐기된 토큰은 그대로 401 — 실행기는 이것에서만 멈춘다."""
    _uid, eid, tok = _executor()
    c = tracker.connect()
    try:
        people.executor_revoke(c, eid, by=_uid)
    finally:
        c.close()
    status, obj = _call(team, "GET", "/api/executor/work?free=1", tok)
    assert status == 401 and obj == {"error": "로그인 필요"}


def test_executor_client_retries_instead_of_stopping(team, monkeypatch):
    """실행기 쪽에서 본 같은 순간 — 진짜 `executor.Client` 가 잠긴 콘솔에 붙으면 `Revoked`(영구 정지)가 아니라
    `NetError`(기다렸다 다시)를 받고, 잠김이 풀리면 같은 토큰으로 그대로 닿는다."""
    import executor
    _uid, _eid, tok = _executor()
    client = executor.Client({"console": team.base, "token": tok, "ca": ""})
    real = people.executor_by_token
    monkeypatch.setattr(people, "executor_by_token", _locked)
    for call in (lambda: client.poll(1), lambda: client.beat({"proto": 1})):
        with pytest.raises(executor.NetError):
            call()
    monkeypatch.setattr(people, "executor_by_token", real)
    assert client.poll(1) == []
