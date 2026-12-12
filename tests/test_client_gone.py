"""받는 쪽이 먼저 끊은 응답 쓰기(이슈 #20014, 합친 #20015) — 사외 길 긴 대기(`talk/flow?wait=1`)가 화면 이동·탭 가림으로
끊기면 콘솔이 응답을 쓰다 BrokenPipe 를 받는다. 그 요청을 500·traceback 으로 적지 않고 499 한 줄로 닫는다."""
import io
import sys

import pytest

import console
import sessionchat_data as sd
import talk_data as tk
import tracker
from helpers import ThisThreadStderr, this_thread_only


class _DeadWire:
    """받는 쪽이 이미 떠난 소켓 — 모든 쓰기가 `exc` 를 던진다."""

    def __init__(self, exc):
        self.exc = exc

    def write(self, b):
        raise self.exc

    def flush(self):
        pass


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)


def _handler(path, exc, monkeypatch):
    logged, sent = [], []
    # 이 스레드가 부른 것만 센다 — 앞 시험의 늦은 처리 스레드가 부른 `_log` 가 목록에 섞이지 않게(이슈 #20081)
    monkeypatch.setattr(console, "_log", this_thread_only(lambda m, p, tok, code: (setattr(console._REQ, "logged", True),
                                                                                    logged.append(code))))
    h = console.Handler.__new__(console.Handler)
    h.headers = {}
    h.path = path
    h.request_version, h.requestline, h.command = "HTTP/1.1", f"GET {path} HTTP/1.1", "GET"
    h.client_address = ("127.0.0.1", 0)
    h.close_connection = False
    h.wfile = _DeadWire(exc)
    # stderr 도 이 스레드 것만 모은다 — `capsys` 는 앞 시험의 늦은 처리 스레드가 쓴 traceback 까지 모은다(이슈 #20081).
    # 고정구가 아니라 여기(시험 본체)서 끼운다 — pytest 가 본체에 들어갈 때 `sys.stderr` 를 자기 포획으로 되돌린다.
    monkeypatch.setattr(sys, "stderr", ThisThreadStderr(sys.stderr))
    return h, logged, sent


def _err():
    """`_handler` 가 끼운 stderr 대역이 모은 글."""
    return sys.stderr.text()


@pytest.mark.parametrize("exc", [BrokenPipeError(32, "Broken pipe"), ConnectionResetError(104, "reset")])
def test_long_poll_client_gone_is_499_not_500(env, monkeypatch, exc):
    conn = tracker.connect()
    iid = sd.issue_with_session(conn, claude_sid=sd.SID, bg=sd.BG)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (tk.loc(0), iid))
    conn.commit()
    h, logged, _sent = _handler(f"/issues/{iid}/talk/flow?sid=", exc, monkeypatch)
    h.do_GET()                                   # 새지 않는다 — 감사 한 줄로 닫는다
    out = _err()
    assert logged == [console.CLIENT_GONE_CODE]
    assert h.close_connection is True
    assert "Traceback" not in out, out


def test_already_logged_request_gets_no_second_line(env, monkeypatch):
    """감사 줄을 먼저 적고 쓰는 길(없는 화면 404)은 그 줄 하나로 두고, 끊김은 `ConnectionError` 로 올라가 서버(`tlsserve`)가
    조용히 닫는다 — 500 을 덧쓰지 않는다."""
    h, logged, _sent = _handler("/no-such-screen", BrokenPipeError(32, "Broken pipe"), monkeypatch)
    with pytest.raises(console.ClientGone):     # 날 BrokenPipe 가 아니라 쓰기 자리에서 이름 붙인 끊김으로 올라간다
        h.do_GET()
    assert logged == [404]
    assert "Traceback" not in _err()


def test_post_client_gone_is_499_not_500(env, monkeypatch):
    """POST 라우트가 응답을 쓰다 받는 쪽이 떠나도 같다 — 500·traceback 이 아니라 499 한 줄(리뷰 Minor, 이슈 #20014)."""
    class _Routes:
        def resolve(self, method, path):
            return type("R", (), {"limit": staticmethod(lambda: None)})()
    monkeypatch.setattr(console, "POST_ROUTES", _Routes())
    monkeypatch.setattr(console.Handler, "_run_post_route",
                        lambda self, route, u, length: self._send_bytes(200, b"ok", "text/plain; charset=utf-8"))
    h, logged, _sent = _handler("/inbox/mark", BrokenPipeError(32, "Broken pipe"), monkeypatch)
    h.command, h.requestline = "POST", "POST /inbox/mark HTTP/1.1"
    h.do_POST()
    assert logged == [console.CLIENT_GONE_CODE]
    assert "Traceback" not in _err()


@pytest.mark.parametrize("rng", [None, "bytes=0-"])
def test_media_range_client_gone_closes_quietly(monkeypatch, rng):
    """음성·영상 구간 응답(`_send_media`)도 받는 쪽이 끊으면 예외 없이 닫는다(이슈 #20014 판 밖 이어서) — 예전엔 do_GET 의
    500 갈래로 떨어져 traceback 을 남겼다."""
    h, _logged, _sent = _handler("/x", BrokenPipeError(32, "Broken pipe"), monkeypatch)
    h.headers = {"Range": rng} if rng else {}
    assert h._send_media(b"\x1a\x45\xdf\xa3" + b"x" * 100, "video/webm") in (200, 206)
    assert h.close_connection is True


def _post_route(monkeypatch, write):
    class _Routes:
        def resolve(self, method, path):
            return type("R", (), {"limit": staticmethod(lambda: None)})()
    monkeypatch.setattr(console, "POST_ROUTES", _Routes())
    monkeypatch.setattr(console.Handler, "_run_post_route", lambda self, route, u, length: write(self))


def _redirect(h):
    h.send_response(302)
    h.send_header("Location", "/issues/1")
    h.end_headers()


@pytest.mark.parametrize("exc", [BrokenPipeError(32, "Broken pipe"), ConnectionResetError(104, "reset")])
def test_redirect_client_gone_is_499_not_500(env, monkeypatch, exc):
    """`_send_bytes` 를 거치지 않고 머리만 쓰는 302 도 같다(이슈 #20067) — 사외 길에서 세션을 띄우고 화면을 떠난 POST 가
    500·traceback 으로 남았다."""
    _post_route(monkeypatch, _redirect)
    h, logged, _sent = _handler("/issues/1/session", exc, monkeypatch)
    h.command, h.requestline = "POST", "POST /issues/1/session HTTP/1.1"
    h.do_POST()
    assert logged == [console.CLIENT_GONE_CODE]
    assert h.close_connection is True
    assert "Traceback" not in _err()


def test_own_broken_pipe_stays_500(env, monkeypatch):
    """응답 쓰기가 아닌 자리의 BrokenPipe(자식 프로세스 파이프 등)는 콘솔 결함이다 — 지금처럼 500 과 traceback 을 남긴다."""
    def boom(h):
        raise BrokenPipeError(32, "child pipe")
    _post_route(monkeypatch, boom)
    h, logged, _sent = _handler("/issues/1/session", None, monkeypatch)
    h.wfile = io.BytesIO()
    h.command, h.requestline = "POST", "POST /issues/1/session HTTP/1.1"
    h.do_POST()
    assert logged == [500]
    assert "child pipe" in _err()
