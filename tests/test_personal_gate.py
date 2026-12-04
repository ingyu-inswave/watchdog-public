"""콘솔 진입 — 로그인 게이트가 없다(이슈 #1157 의 팀 게이트는 이슈 #2294 판 B 가 걷었다).

진짜 소켓의 콘솔을 훑어 GET 이 무인증이고 라우트 골든과 같은 코드를 내는지, 요청의 주체를 묻지 않으면 DB 를 따로
열지 않는지 잰다.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth
import console
import tracker
from helpers import LiveConsole
from test_route_characterization import ALLOW, GET_PATHS, GOLDEN

TOKEN = "gate-token"


def test_personal_gate_untouched(monkeypatch):
    """GET 은 지금처럼 무인증이고, 같은 순회가 라우트 골든과 같은 코드를 낸다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("gate: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    golden = json.loads(GOLDEN.read_text())["cases"]
    c = tracker.connect()
    c.close()
    skip = ("/", "/infra", "/infra/", "/claude-run")      # 밖 연결을 부를 수 있는 화면은 골든 그물이 따로 잰다
    with LiveConsole() as lc:
        checked = 0
        for tmpl in GET_PATHS:
            if tmpl in skip or "{" in tmpl:
                continue
            want = golden.get(f"GET {tmpl} [anon]")
            if want is None:
                continue
            status, headers, _body = lc.request("GET", tmpl)
            expect = ALLOW.get(f"GET {tmpl} [anon]", ("", want))[1].get("status", want["status"])
            assert status == expect, (tmpl, status, expect)
            assert not headers.get("location", "").startswith("/login"), tmpl
            checked += 1
        assert checked > 40
        for tmpl in ("/login", "/auth/github/start", "/auth/github/callback"):
            assert lc.request("GET", tmpl)[0] == 404, tmpl        # 콘솔엔 로그인 길이 없다(팀 로그인은 서버 몫)


def test_personal_mode_opens_no_db_for_the_principal(monkeypatch):
    """요청은 주체를 묻는 코드가 없으면 DB 를 따로 열지 않는다(늦게 풀기)."""
    calls = []
    real = auth.resolve
    monkeypatch.setattr(auth, "resolve", lambda *a, **k: calls.append(1) or real(*a, **k))
    auth.bind_request({})
    try:
        assert calls == []
        auth.current()
        assert calls == [1]
    finally:
        auth.clear()
