"""도메인으로 연 자기 관제소를 「사외」라고 부르지 않는다(이슈 #20149 설계 2.4) — 팀 서버 포털이 그리는 화면, 서버가 콘솔과 브라우저에
내는 말, `bin/relay` 의 도움말과 출력, 콘솔이 설정 화면에 싣는 연결 까닭. 주석과 설명 글(docstring)은 보지 않는다."""
import ast
import glob
import importlib.machinery
import importlib.util
import json
import os

import pytest

import relay_client
from relay_fixture import RelayRun, wait_until

from server import people_srv, portal, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORD = "사외"
NAV = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}     # 주소창에 쳐서 연 것
SCREENS = ("/", portal.ADMIN_HOME, "/repos", "/projects", "/settings", "/people", "/install", "/app", "/token", "/share")


@pytest.fixture
def rrun():
    r = RelayRun()
    yield r
    r.close()


def _clean(me, *paths):
    for path in paths:
        code, _r, text = me.get(path)
        assert code in (200, 302) and WORD not in text, path
    return me


def test_portal_screens_do_not_say_the_word(rrun):
    """허용 전, 확인 화면, 허용 뒤, 이어진 뒤, 스위치를 끈 뒤 — 관리자와 팀원 모두."""
    people_srv.set_admin(rrun.conn, rrun.alice, True)
    me, bob = _clean(rrun.login(rrun.alice), *SCREENS), rrun.login(rrun.bob)
    assert settings.spec("relay.enabled").label == "도메인으로 열기" and "도메인으로 열기" in me.get("/settings")[2]
    code, _r, confirm = me.post("/token/relay/ask", {"token_id": str(rrun.tid_a)})
    assert code == 200 and "도메인으로 열기 허용" in confirm and WORD not in confirm
    code, _r, text = me.get("/c/alice/", headers=NAV)                        # 콘솔이 안 이어졌다
    assert code == 503 and "「도메인으로 열기」" in text and WORD not in text
    me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    _clean(me, *SCREENS)
    console = rrun.console(rrun.tok_a)
    assert console.status == 101 and wait_until(lambda: rrun.relay.HUB.info(rrun.alice))
    _clean(me, *SCREENS)
    rrun.set_enabled(False)
    _clean(me, *SCREENS)
    code, _r, text = bob.get("/")
    assert code == 200 and "「도메인으로 열기」가 꺼져 있음 — 관리자(alice)가 켠다" in text and WORD not in text


def _relay_cli():
    loader = importlib.machinery.SourceFileLoader("relay_cli_words", os.path.join(ROOT, "bin", "relay"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("relay_cli_words", loader))
    loader.exec_module(mod)
    return mod


def test_relay_cli_help_and_output_do_not_say_the_word(monkeypatch):
    cli = _relay_cli()
    help_ = cli.build_parser().format_help()
    assert "도메인으로 열기" in help_ and WORD not in help_
    for state in cli.STATE_WORD:
        obj = {"state": state, "enabled": state != "off", "owner": "alice", "outside_url": "https://h/c/alice",
               "holder": "노트북", "reason": "까닭"}
        monkeypatch.setattr(cli, "_call", lambda *a, obj=obj: (200, json.dumps(obj)))
        line, rc = cli.run("status", ("t", "http://h"))
        assert rc == 0 and line.startswith("도메인으로 열기: ") and WORD not in line, state
        assert ("도메인 주소 https://h/c/alice/" in line) == (state == "up")
    assert cli.run("off", ("t", "http://h")) == ("도메인으로 열기를 껐다", 0)


def _spoken(path):
    """파일이 내는 글 — 문장으로 홀로 선 글(docstring)을 뺀 문자열 상수."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    quiet = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in quiet]


def test_server_and_connection_reasons_do_not_say_the_word():
    """그려 보지 못한 갈래(거절 까닭, 알림 글)까지 — 서버 모듈 전부와 콘솔 쪽 연결의 문자열을 본다."""
    files = sorted(glob.glob(os.path.join(ROOT, "server", "*.py"))) + [relay_client.__file__]
    assert len(files) > 5
    assert [(os.path.basename(p), n, s) for p in files for n, s in _spoken(p) if WORD in s] == []
