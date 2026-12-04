"""ops_svc.py 테스트를 console.py 대상으로 이식.

변경 요약:
- `import ops_svc` → `import console` / `import dispatch`
- `ops_svc.X` 호출 → `console.X`
- `handle_op(…, runner=fn)` 키워드 인자 제거됨 — `dispatch.run_op` monkeypatch로 대체
- `default_runner` 테스트 두 건:
    - `test_default_runner_dispatches_call` → `dispatch.run_op` 에 함수 call(플러그인 동작, ⑧)
    - `test_default_runner_unknown_call` → `dispatch.run_op` 에 글자 call — 옛 `CALLS` 표의 꼴이라 미연결
  (판 C 가 `dispatch.CALLS` 를 지웠다 — 공유기 재부팅은 home `home_ops.iptime_reboot` 함수가 call 이다)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import console
import dispatch
from helpers import fake_ops


@pytest.fixture(autouse=True)
def _ops(monkeypatch):
    """동작 이름(ntfy-restart·zombie-kill)은 개인 home 이 넣는다 — 관제소 레인엔 대역을 넣는다(4단계 판 A)."""
    fake_ops(monkeypatch)


def test_bad_token_rejected(monkeypatch):
    monkeypatch.setattr(dispatch, "run_op", lambda op: ("ran", 0))
    monkeypatch.setattr(console, "_read_token", lambda: "RIGHT")
    code, _ = console.handle_op("WRONG", "ntfy-restart", {}, confirm=False)
    assert code == 403


def test_empty_configured_token_rejects_and_does_not_run(monkeypatch):
    # 토큰 미설정(token=="")이면 어떤 요청도 거부 — fail-closed(빈 토큰 매칭 우회 차단)
    ran = {}

    def fake_run_op(op):
        ran["x"] = 1
        return ("ran", 0)

    monkeypatch.setattr(dispatch, "run_op", fake_run_op)
    monkeypatch.setattr(console, "_read_token", lambda: "")
    for provided in ("", "anything", "ntfy-restart"):
        code, _ = console.handle_op(provided, "ntfy-restart", {}, confirm=False)
        assert code == 403
    assert "x" not in ran  # 러너 호출 안 됨


def test_nonascii_token_rejected_not_crash(monkeypatch):
    # 비-ASCII 토큰도 크래시 없이 403 — hmac.compare_digest UTF-8 bytes 비교로 TypeError 없음
    ran = {}

    def fake_run_op(op):
        ran["x"] = 1
        return ("ran", 0)

    monkeypatch.setattr(dispatch, "run_op", fake_run_op)
    monkeypatch.setattr(console, "_read_token", lambda: "RIGHT")
    code, _ = console.handle_op("토큰", "ntfy-restart", {}, confirm=False)
    assert code == 403 and "x" not in ran


def test_soft_op_runs_immediately(monkeypatch):
    ran = {}

    def fake_run_op(op):
        ran["op"] = op["name"]
        return ("ok", 0)

    monkeypatch.setattr(dispatch, "run_op", fake_run_op)
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    code, body = console.handle_op("T", "ntfy-restart", {}, confirm=False)
    assert code == 200 and ran["op"] == "ntfy-restart"


def test_hard_op_via_op_without_confirm_rejected(monkeypatch):
    # hard 동작은 /op 직접 실행 금지 — /confirm→confirm=1 경로만
    monkeypatch.setattr(dispatch, "run_op", lambda op: ("ran", 0))
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    code, body = console.handle_op("T", "zombie-kill", {}, confirm=False)
    assert code == 400


def test_hard_op_confirm_page_then_run(monkeypatch):
    # 1단계: confirm 화면이 confirm=1 POST 폼 + 서버측 토큰 hidden input을 노출한다
    code, body = console.handle_confirm("zombie-kill", token="SRV-TOK",
                                       params={"pid": "4242"})
    assert code == 200
    assert "<form" in body and 'method="post"' in body.lower()
    assert 'name="confirm"' in body and 'value="1"' in body  # 확인 hidden
    assert 'name="token"' in body and "SRV-TOK" in body      # 서버측 토큰 주입
    assert 'action="/op"' in body                            # POST 대상은 /op
    # 2단계: confirm=1 + 폼 토큰을 달고 /op 호출하면 hard 동작이 실행된다
    ran = {}

    def fake_run_op(op):
        ran["x"] = 1
        return ("ok", 0)

    monkeypatch.setattr(dispatch, "run_op", fake_run_op)
    monkeypatch.setattr(console, "_read_token", lambda: "SRV-TOK")
    code2, _ = console.handle_op("SRV-TOK", "zombie-kill", {"pid": "4242"},
                                 confirm=True)
    assert code2 == 200 and ran.get("x") == 1


def test_hard_op_without_its_param_is_rejected_not_run(monkeypatch):
    """파라미터가 빠진 hard 동작은 **실행되지 않고** 거부돼야 한다.
    zombie-kill 이 pid 를 잃으면 무엇을 죽일지 모르는 채로 도는 셈이다."""
    ran = {}
    monkeypatch.setattr(dispatch, "run_op",
                        lambda op: (ran.setdefault("x", 1), ("ok", 0))[1])
    monkeypatch.setattr(console, "_read_token", lambda: "SRV-TOK")
    code, _ = console.handle_op("SRV-TOK", "zombie-kill", {}, confirm=True)
    assert code == 400 and "x" not in ran


def test_confirm_unknown_op_404():
    code, _ = console.handle_confirm("rm-rf", token="T")
    assert code == 404


def test_unknown_op_404(monkeypatch):
    monkeypatch.setattr(dispatch, "run_op", lambda op: ("ran", 0))
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    code, _ = console.handle_op("T", "rm-rf", {}, confirm=False)
    assert code == 404


# --- parse_op_request: soft(쿼리 name+헤더 토큰) / hard(폼) / 쿼리 토큰 무시 ---

def test_parse_op_request_name_from_query_token_from_header():
    provided, name, params, confirm = console.parse_op_request(
        {"name": ["wg-bounce"]}, {}, "HDRTOK")
    assert name == "wg-bounce" and provided == "HDRTOK" and confirm is False


def test_parse_op_request_form_overrides_query_and_uses_form_token():
    provided, name, params, confirm = console.parse_op_request(
        {"name": ["x"], "token": ["LEAK"]},
        {"name": ["zombie-kill"], "confirm": ["1"], "token": ["FORMTOK"]}, "")
    assert name == "zombie-kill" and confirm is True and provided == "FORMTOK"


def test_parse_op_request_ignores_query_token():
    # 쿼리 토큰은 절대 채택 안 함(URL 노출 방지 불변식)
    provided, name, *_ = console.parse_op_request(
        {"name": ["wg-bounce"], "token": ["LEAK"]}, {}, "")
    assert provided == "" and name == "wg-bounce"


def test_parse_op_request_slot_param_passes_through():
    _, _, params, _ = console.parse_op_request(
        {"name": ["edgesquare-restart-slot"], "slot": ["4"]}, {}, "T")
    assert params == {"slot": "4"}


# --- dispatch.run_op: call 디스패치(router-reboot 등) ---
# 원래 test_default_runner_dispatches_call / test_default_runner_unknown_call 이식.

def test_dispatch_run_op_dispatches_call():
    op = {"name": "router-reboot", "tier": "hard", "call": lambda: ("재부팅 전송됨", 0)}
    out, rc = dispatch.run_op(op)
    assert rc == 0 and "재부팅" in out


def test_dispatch_run_op_unknown_call():
    out, rc = dispatch.run_op({"name": "x", "tier": "soft", "call": "nope"})
    assert rc == 1 and "미연결" in out
