"""인증 해석 중 DB 오류는 401 이 아니라 503 이다(이슈 #1314).

팀 콘솔의 `tracker.db` 가 잠깐 잠기면(`database is locked`) `auth.resolve` 가 주체를 못 가린다. 그것을 401
「로그인 필요」로 내면 실행기는 토큰 폐기로 읽고 영구 정지한다(종료 코드 3, 유닛이 다시 안 띄운다) — 2026-10-27
타워 실행기가 그렇게 멈췄다. 「토큰이 틀렸다」와 「지금은 못 가린다」를 갈라, 뒤쪽은 503 + `Retry-After` 로 낸다.
실행기는 5xx 를 네트워크 오류로 접어 다시 붙는다(`test_executor_daemon` 의 상태 코드 표).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth
import tracker


def test_resolve_db_error_is_unavailable_not_anon(monkeypatch, tmp_path):
    """주체는 여전히 「아무도 아님」(fail-closed)이지만, 토큰이 틀린 ANON 과는 갈린다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "nope" / "missing.db"))
    p = auth.resolve({})
    assert p == auth.UNAVAILABLE and p != auth.ANON
    assert p.user_id is None and p.role == ""


