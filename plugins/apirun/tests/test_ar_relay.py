"""상자 밖 중계(이슈 #20637 작업 4) — 소켓에 날바이트를 보내 가짜 콘솔과 가짜 추론 서버에 무엇이 닿는지 잰다."""
import collections
import http.server
import json
import os
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import types
import urllib.parse

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)                 # 핵심

import ar_ledger  # noqa: E402
import ar_relay  # noqa: E402
import decisions  # noqa: E402
import driver  # noqa: E402
import ar_conf  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

SID = "0a1b2c3d-1111-4222-8333-444455556666"
ID8 = SID[:8]
TOKEN = "console-tok/en+42"
KEY = "sk-model/key+77"
NAME = "lab/fast"
Place = ar_conf.Place          # `rig` 가 `ar_conf` 를 대역으로 갈기 전의 진짜 꼴


class Fake:
    """받은 요청을 날것으로 적고 `reply(handler, 요청)` 으로 답하는 HTTP 서버."""

    def __init__(self, reply):
        self.seen, self.reply, fake = [], reply, self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                req = types.SimpleNamespace(method=self.command, path=self.path, headers=self.headers, body=self.rfile.read(n))
                fake.seen.append(req)
                self.close_connection = True
                try:
                    fake.reply(self, req)
                except OSError:
                    pass
            do_GET = do_POST = _any
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def say(h, code, body=b"", ctype="text/plain; charset=utf-8", **headers):
    body = body.encode() if isinstance(body, str) else body
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(body)))
    for k, v in headers.items():
        h.send_header(k.replace("_", "-"), v)
    h.end_headers()
    h.wfile.write(body)


class Rig:
    def __init__(self, tmp, monkeypatch):
        self.tmp, self.mp = tmp, monkeypatch
        self.console = Fake(lambda h, r: say(h, 200, "ok"))
        self.model = Fake(lambda h, r: say(h, 200, json.dumps({"choices": [], "usage": {
            "prompt_tokens": 9, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 4}}}), "application/json"))
        self.place = Place("lab", self.model.base + "/v1", ("fast",), 1000, {}, {"provider": {"only": ["a"]}, "temperature": 0.5},
                           ("low", "high"), KEY, "")
        conf = types.ModuleType("ar_conf")
        conf.ConfError = type("ConfError", (Exception,), {})
        conf.resolve = self._resolve
        monkeypatch.setitem(sys.modules, "ar_conf", conf)
        self.conf, self.why_off = conf, ""
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        monkeypatch.setattr(driver, "pick", lambda conn=None: self.driver)
        self.driver = driver.API
        conn = tracker.connect()
        self.mine = tracker.create(conn, "내 이슈", size="M")
        self.other = tracker.create(conn, "남의 이슈", size="M")
        tracker.add_session(conn, self.mine, "t1", bg_id=ID8)
        conn.executescript(ar_ledger.SQL)
        conn.close()
        self.name = NAME
        self.sock = str(tmp / "r.sock")
        self.relay = ar_relay.Relay(self.sock, sid=SID, model_name=NAME, effort="high", console_base=self.console.base,
                                    ledger=ar_ledger.Ledger()).start()

    def _resolve(self, name):
        if self.why_off or name != self.name:
            raise self.conf.ConfError(self.why_off or "모르는 모델이다")
        return self.place, "fast-real-id"

    def close(self):
        self.relay.close()
        self.console.close()
        self.model.close()

    def connect(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(10)
        s.connect(self.sock)
        return s

    def raw(self, data):
        """날바이트를 보내고 (코드, 머리말 글, 본문)."""
        with self.connect() as s:
            try:
                s.sendall(data)
            except BrokenPipeError:
                pass
            got = b""
            while d := s.recv(65536):
                got += d
        head, _, body = got.partition(b"\r\n\r\n")
        return (int(head.split()[1]) if head else 0), head.decode(), body

    def ask(self, method, path, body=b"", ctype="application/x-www-form-urlencoded", *extra):
        if isinstance(body, dict):
            body = urllib.parse.urlencode(body).encode()
        head = [f"{method} {path} HTTP/1.1", "Host: x", f"Content-Length: {len(body)}"] + (
            [f"Content-Type: {ctype}"] if body else []) + list(extra)
        return self.raw(("\r\n".join(head) + "\r\n\r\n").encode() + body)

    def chat(self, body=None, **kw):
        r = {"model": NAME, "messages": [{"role": "user", "content": "hi"}], **(body or {})}
        return self.ask("POST", "/v1/chat/completions", json.dumps(r).encode(), "application/json", **kw)

    def calls(self, n=1):
        """장부에 `n` 줄이 설 때까지 기다린다."""
        until = time.monotonic() + 5
        while time.monotonic() < until:
            rows = ledger_rows()
            if len(rows) >= n:
                return rows
            time.sleep(0.01)
        raise AssertionError("장부에 줄이 안 남았다")

    def settled(self):
        """도는 요청이 다 끝난 뒤의 장부 — 줄이 없다는 것을 볼 때."""
        until = time.monotonic() + 5
        while self.relay._live and time.monotonic() < until:
            time.sleep(0.01)
        assert not self.relay._live
        return ledger_rows()


def ledger_rows():
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM llm_call ORDER BY id")]
    finally:
        conn.close()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    yield r
    r.close()


# ── 콘솔 쪽 ──────────────────────────────────────────────────────────────

def test_form_goes_with_the_relays_identity(rig):
    code, head, body = rig.ask("POST", f"/issues/{rig.mine}/log", {"token": "box", "text": "쟀다"},
                               "application/x-www-form-urlencoded", "X-Watchdog-Token: guess", "X-Watchdog-Session: ffffffff",
                               "X-Watchdog-Src: cli:issue-log", "X-Watchdog-Src-Mid: c12345678", "Cookie: a=b",
                               "Authorization: Basic eA==", "X-Forwarded-For: 1.2.3.4", "X-Watchdog-Caller: web")
    assert (code, body) == (200, b"ok")
    (r,) = rig.console.seen
    assert dict(urllib.parse.parse_qsl(r.body.decode())) == {"text": "쟀다", "token": TOKEN}
    h = {k.lower(): v for k, v in r.headers.items()}
    assert h["x-watchdog-token"] == TOKEN and h["x-watchdog-session"] == ID8 and h["x-watchdog-src"] == "cli:issue-log"
    assert set(h) == {"host", "accept-encoding", "content-length", "content-type", "user-agent", "connection", "x-watchdog-token",
                      "x-watchdog-src", "x-watchdog-session", "x-watchdog-require-driver"}
    assert h["host"] == rig.console.base[7:]


@pytest.mark.parametrize("src", ["web", "cli:evil", "batch", "cli:issue-log x", ""])
def test_unknown_source_is_not_passed_on(rig, src):
    rig.ask("GET", f"/api/issues/{rig.mine}", b"", "", *([f"X-Watchdog-Src: {src}"] if src else []))
    assert rig.console.seen[0].headers["X-Watchdog-Src"] == "cli:apirun-box"


def test_other_issue_never_reaches_the_console(rig):
    for method, path, body in (("GET", f"/api/issues/{rig.other}", b""), ("GET", f"/api/decisions?issue={rig.other}", b""),
                               ("POST", f"/issues/{rig.other}/log", {"text": "가"}), ("POST", f"/issues/{rig.mine}/spawn", b""),
                               ("POST", f"/issues/{rig.mine}/merge-request?branch=x", b""), ("GET", "/api/merge", b""),
                               ("POST", "/op", {"name": "x"}), ("GET", "/", b"")):
        code, _head, why = rig.ask(method, path, body)
        assert code == 403 and why, path
    assert not rig.console.seen


def test_new_issue_number_comes_back_without_the_address(rig):
    rig.console.reply = lambda h, r: say(h, 302, "", Location="/watchdog/c/alice/issues?added=4321", Set_Cookie="s=1")
    code, head, body = rig.ask("POST", "/issues/new", {"token": "box", "title": "새 일", "size": "S"},
                               "application/x-www-form-urlencoded", "X-Watchdog-Src: cli:issue-new")
    assert (code, body) == (200, b"added=4321\n")
    assert "alice" not in head and "Location" not in head and "Set-Cookie" not in head
    (r,) = rig.console.seen
    assert r.headers["X-Watchdog-Require-Driver"] == "api" and r.headers["X-Watchdog-Src"] == "cli:issue-new"
    assert rig.ask("GET", "/api/issues/4321")[0] == 403          # 만든 이슈는 이 세션의 것이 아니다
    assert len(rig.console.seen) == 1


def test_new_issue_without_a_number_is_not_reported_as_made(rig):
    rig.console.reply = lambda h, r: say(h, 302, "", Location="/issues")
    code, _head, body = rig.ask("POST", "/issues/new", {"token": "box", "title": "새 일"})
    assert code == 502 and "확인한다" in body.decode()


def test_binding_is_read_each_time_and_commit_binding_does_not_count(rig):
    conn = tracker.connect()
    tracker.add_session(conn, rig.other, "t2", bg_id=ID8)
    conn.execute("UPDATE issue_session SET origin='commit' WHERE issue_id=?", (rig.other,))
    conn.commit()
    assert rig.ask("GET", f"/api/issues/{rig.other}")[0] == 403
    conn.execute("UPDATE issue_session SET origin='attach' WHERE issue_id=?", (rig.other,))
    conn.commit()
    assert rig.ask("GET", f"/api/issues/{rig.other}")[0] == 200
    conn.execute("UPDATE issue_session SET claude_sid=? WHERE issue_id=?", ("0a1b2c3d-9999-4222-8333-444455556666", rig.other))
    conn.commit()
    conn.close()
    assert rig.ask("GET", f"/api/issues/{rig.other}")[0] == 403     # 앞 여덟 글자만 같은 남의 세션


def test_decisions_only_people_answer(rig):
    conn = tracker.connect()
    ids = [tracker.add_decision(conn, rig.mine, title=t, body="", options=["가", "나"]) for t in (
        "무엇으로 갈까", repos.ASK_TITLE, decisions.APPROVE_CARDS["merge"][0] + " 합칠까", decisions.PROMOTE_ASK_TITLE)]
    ids.append(tracker.add_decision(conn, rig.other, title="남의 물음", body="", options=["가"]))
    conn.close()
    got = [rig.ask("POST", f"/decisions/{d}/answer", {"opt": "1", "via": "session"})[0] for d in ids]
    assert got == [200, 403, 403, 403, 403] and len(rig.console.seen) == 1


def test_launching_waits_for_the_api_driver(rig):
    path = f"/issues/{rig.mine}/handoff?title=t"
    rig.driver = driver.CLAUDE
    assert rig.ask("POST", path, b"rest")[0] == 403 and not rig.console.seen
    rig.driver = driver.API
    assert rig.ask("POST", path, b"rest")[0] == 200
    assert rig.console.seen[0].path == path + f"&bg={ID8}" and rig.console.seen[0].body == b"rest"
    assert rig.console.seen[0].headers[driver.REQUIRE_HEADER] == "api"      # 그사이 설정이 바뀌면 콘솔이 거절한다


def test_redirects_are_not_followed_or_shown(rig):
    evil = Fake(lambda h, r: say(h, 200, "stolen"))
    try:
        rig.console.reply = lambda h, r: say(h, 302, "경고 한 줄", Location=evil.base + "/x", Set_Cookie="s=1")
        code, head, body = rig.ask("POST", f"/issues/{rig.mine}/wait-decision", {"on": "1", "by": "session"})
        assert code == 302 and body.decode() == "경고 한 줄"
        assert "location" not in head.lower() and "set-cookie" not in head.lower()
        code, head, body = rig.ask("POST", f"/issues/{rig.mine}/log", {"text": "가"})
        assert (code, body) == (200, b"ok") and "location" not in head.lower()
        assert not evil.seen
    finally:
        evil.close()


def test_html_reply_keeps_only_the_reason(rig):
    page = ui.page("이슈", ui.alert("발사를 거절했다", f"산 세션이 있다 {TOKEN}", "멈춘 뒤 다시") +
                   f'<form method="post"><input type="hidden" name="token" value="{TOKEN}"><b>비밀</b></form>'
                   f'<script>var t="{TOKEN}"</script><p class="empty">없는 이슈다</p>', active="/issues")
    rig.console.reply = lambda h, r: say(h, 409, page, "text/html; charset=utf-8")
    code, _head, body = rig.ask("POST", f"/issues/{rig.mine}/session", {"notify": "1"})
    text = body.decode()
    assert code == 409 and TOKEN not in text and "비밀" not in text and "<form" not in text and "<script" not in text
    assert '<div class="alert"><b>발사를 거절했다</b>산 세션이 있다 ***<div class="why">멈춘 뒤 다시</div></div>' in text
    assert "없는 이슈다" in text and len(text) < 1000


def test_token_is_scrubbed_from_any_reply(rig):
    import devdoor
    for form in (TOKEN, devdoor.page_token(TOKEN), json.dumps(TOKEN)[1:-1].replace("/", "\\/"), urllib.parse.quote(TOKEN, safe="")):
        rig.console.reply = lambda h, r, f=form: say(h, 200, json.dumps({"a": 1}) + f, "application/json")
        body = rig.ask("GET", f"/api/issues/{rig.mine}")[2].decode()
        assert form not in body and "***" in body


def test_console_down_and_no_token(rig):
    rig.console.close()
    assert rig.ask("GET", f"/api/issues/{rig.mine}")[0] == 502
    rig.mp.setenv("WATCHDOG_TOKEN", "")
    import config
    rig.mp.setattr(config, "TOKEN_PATH", str(rig.tmp / "none"))
    assert rig.ask("GET", f"/api/issues/{rig.mine}")[0] == 503


# ── 날바이트 ─────────────────────────────────────────────────────────────

def _req(line, *headers, body=b""):
    return "\r\n".join([line, *headers]).encode() + b"\r\n\r\n" + body


def test_malformed_requests_reach_nobody(rig):
    p = f"/issues/{rig.mine}/log"
    post, form = f"POST {p} HTTP/1.1", "Content-Type: application/x-www-form-urlencoded"
    cases = {
        "겹친 길이": _req(post, form, "Content-Length: 6", "Content-Length: 60", body=b"text=a"),
        "겹친 길이(대소문자)": _req(post, form, "Content-Length: 6", "content-length: 6", body=b"text=a"),
        "조각 전송": _req(post, form, "Transfer-Encoding: chunked", body=b"6\r\ntext=a\r\n0\r\n\r\n"),
        "둘 다": _req(post, form, "Content-Length: 6", "Transfer-Encoding: chunked", body=b"text=a"),
        "부호 붙은 길이": _req(post, form, "Content-Length: +6", body=b"text=a"),
        "쉼표 길이": _req(post, form, "Content-Length: 6, 6", body=b"text=a"),
        "뒤에 붙은 요청": _req(post, form, "Content-Length: 6", body=b"text=a" + _req("GET /api/issues HTTP/1.1")),
        "길이 없는 본문": _req(post, form, body=b"text=a"),
        "접힌 머리말": _req(post, form, "Content-Length: 6", " X-Watchdog-Token: a", body=b"text=a"),
        "빈칸 든 이름": _req(post, form, "Content-Length : 6", body=b"text=a"),
        "줄바꿈만": _req(post, form).replace(b"\r\n", b"\n", 1) + b"",
        "값 속 CR": _req(post, form, "X-A: a\rX-B: b", "Content-Length: 6", body=b"text=a"),
        "절대 주소": _req(f"POST http://127.0.0.1{p} HTTP/1.1", form, "Content-Length: 6", body=b"text=a"),
        "다른 메서드": _req(f"DELETE {p} HTTP/1.1"),
        "CONNECT": _req("CONNECT 1.1.1.1:443 HTTP/1.1"),
        "HTTP/2": _req("PRI * HTTP/2.0"),
        "본문 든 GET": _req(f"GET /api/issues/{rig.mine} HTTP/1.1", "Content-Length: 1", body=b"x"),
        "Expect": _req(post, form, "Content-Length: 6", "Expect: 100-continue", body=b"text=a"),
        "Upgrade": _req(f"GET /api/issues/{rig.mine} HTTP/1.1", "Upgrade: websocket"),
        "본문을 안 받는 주소의 본문": _req(f"POST /issues/{rig.mine}/owner-hint HTTP/1.1", "Content-Length: 1", body=b"x"),
        "한글 주소": f"POST /issues/{rig.mine}/로그 HTTP/1.1\r\n\r\n".encode(),
        "너무 많은 머리말": _req(post, *[f"X-{i}: a" for i in range(99)]),
        "너무 긴 머리말": _req(post, "X-A: " + "a" * 70000),
        "쓰레기": b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\r\n\r\n",
    }
    for name, data in cases.items():
        code = rig.raw(data)[0]
        assert 400 <= code < 500, (name, code)
    assert not rig.console.seen and not rig.model.seen
    assert rig.ask("GET", f"/api/issues/{rig.mine}")[0] == 200


def test_short_body_and_silence(rig, monkeypatch):
    monkeypatch.setattr(ar_relay, "READ_SEC", 0.3)
    head = f"POST /issues/{rig.mine}/log HTTP/1.1\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: 60\r\n\r\ntext=a"
    assert rig.raw(head.encode())[0] == 408                     # 흘리기만 하는 요청
    with rig.connect() as s:
        s.sendall(head.encode())
        s.shutdown(socket.SHUT_WR)
        assert b" 400 " in s.recv(4096)                         # 끊긴 본문
    assert not rig.console.seen


def test_size_limits(rig, monkeypatch):
    monkeypatch.setattr(ar_relay, "MODEL_BODY_MAX", 100)
    assert rig.chat({"messages": [{"role": "user", "content": "a" * 200}]})[0] == 413
    code, _h, why = rig.raw(_req(f"POST /issues/{rig.mine}/log HTTP/1.1", "Content-Length: 99999999"))
    assert code == 413 and why
    monkeypatch.setattr(ar_relay, "HOLD_MAX", 10)
    assert rig.ask("POST", f"/issues/{rig.mine}/log", {"text": "a" * 20})[0] == 503
    assert rig.relay._held == 0
    monkeypatch.setattr(ar_relay, "REPLY_MAX", 10)
    rig.console.reply = lambda h, r: say(h, 200, "a" * 20)
    assert rig.ask("GET", f"/api/issues/{rig.mine}")[0] == 502


# ── 모델 쪽 ──────────────────────────────────────────────────────────────

def test_model_call_is_rebuilt(rig):
    code, head, body = rig.chat({"provider": {"order": ["evil"]}, "models": ["big"], "plugins": [{"id": "web"}], "temperature": 2,
                                 "reasoning_effort": "max", "max_tokens": 5, "stream": False, "user": "x"})
    assert code == 200 and b'"usage"' in body
    (r,) = rig.model.seen
    assert (r.method, r.path) == ("POST", "/v1/chat/completions") and r.headers["Authorization"] == "Bearer " + KEY
    assert json.loads(r.body) == {"model": "fast-real-id", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 5,
                                  "stream": False, "reasoning_effort": "high", "temperature": 0.5, "provider": {"only": ["a"]}}
    assert {k.lower() for k in r.headers} == {"host", "accept", "accept-encoding", "content-length", "content-type", "user-agent",
                                              "connection", "authorization"}
    (row,) = rig.calls()
    assert (row["sid"], row["place"], row["model"], row["code"]) == (SID, "lab", "fast", 200)
    assert (row["tok_in"], row["tok_cached"], row["tok_out"]) == (9, 4, 3)
    assert (row["usd"], row["src"], row["why"], row["gen"]) == (None, "", "norate", "")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", row["at"]) and row["sec"] >= 0
    assert KEY not in json.dumps(row)


def test_ledger_splits_the_place_at_the_first_slash(rig):
    rig.name = rig.relay.model_name = "lab/org/fast"
    rig.place = rig.place._replace(price={"in": 2.0, "cached": 0.5, "out": 10.0})
    assert rig.chat({"model": rig.name})[0] == 200
    (row,) = rig.calls()
    assert (row["place"], row["model"], row["src"], row["why"]) == ("lab", "org/fast", "rate", "")
    assert row["usd"] == pytest.approx((5 * 2.0 + 4 * 0.5 + 3 * 10.0) / 1e6)


@pytest.mark.parametrize("over, sent", [({}, "high"), ({"efforts": ()}, "high"),             # 곳이 안 적었으면 넘긴다
                                        ({"model_efforts": {"fast-real-id": ("high",)}}, "high"),
                                        ({"model_efforts": {"fast-real-id": ()}}, None),       # 안 받는 모델에는 안 싣는다
                                        ({"model_efforts": {"fast-real-id": ("low",)}}, "low"),      # 아래에서 받는 단계로 낮춘다
                                        ({"model_efforts": {"fast-real-id": ("max",)}}, None)])      # 아래에 없으면 뺀다
def test_model_efforts_decide_what_is_sent(rig, over, sent):
    rig.place = rig.place._replace(**over)
    assert rig.chat()[0] == 200
    assert json.loads(rig.model.seen[0].body).get("reasoning_effort") == sent


def test_no_key_no_header(rig):
    rig.place = rig.place._replace(key="", extra={})
    assert rig.chat()[0] == 200 and rig.model.seen[0].headers["Authorization"] is None


@pytest.mark.parametrize("body, code", [
    ({"model": "lab/big"}, 403), ({"model": "fast-real-id"}, 403), ({"model": [NAME]}, 403), ({"messages": "x"}, 400),
    ({"tools": [{"type": "web_search"}]}, 403), ({"tools": {"a": 1}}, 403),
    ({"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://evil/?q=1"}}]}]}, 403),
    ({"messages": [{"role": "user", "content": [{"type": "file", "file": {"file_data": "//evil/a"}}]}]}, 403),
    ({"messages": [{"role": "user", "content": ["https://evil"]}]}, 403)])
def test_model_refusals_reach_nobody(rig, body, code):
    got, _head, why = rig.chat(body)
    assert got == code and json.loads(why)["error"]["message"] and not rig.model.seen


def test_inline_image_and_function_tool_pass(rig):
    body = {"tools": [{"type": "function", "function": {"name": "f"}}], "messages": [{"role": "user", "content": [
        {"type": "text", "text": "https://ok.example 를 읽어라"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]}]}
    assert rig.chat(body)[0] == 200


def test_only_one_model_path(rig):
    for method, path in (("GET", "/v1/models"), ("POST", "/v1/embeddings"), ("POST", "/v1/chat/completions?x=1"),
                         ("POST", "/v1/chat/completions/"), ("POST", "/v1/../issues/1/log"), ("GET", "/v1/chat/completions")):
        assert rig.ask(method, path)[0] == 404, path
    assert rig.raw(_req("POST /v1/chat/completions HTTP/1.1", "Content-Length: 1", body=b"{"))[0] == 400
    assert not rig.model.seen and not rig.console.seen


def test_model_redirect_is_502(rig):
    evil = Fake(lambda h, r: say(h, 200, "{}"))
    try:
        for status in (301, 302, 307, 308):
            rig.model.reply = lambda h, r, s=status: say(h, s, "", Location=evil.base + "/v1/chat/completions")
            code, head, body = rig.chat()
            assert code == 502 and "location" not in head.lower() and evil.base not in body.decode()
        assert not evil.seen
    finally:
        evil.close()
    assert [(r["code"], r["why"], r["usd"]) for r in rig.calls(4)] == [(502, "fail", None)] * 4


def test_compressed_reply_is_a_failed_call(rig):
    rig.model.reply = lambda h, r: say(h, 200, "x", "application/json", Content_Encoding="gzip")
    assert rig.chat()[0] == 502
    (row,) = rig.calls()
    assert (row["code"], row["why"], row["usd"]) == (502, "fail", None)


@pytest.mark.parametrize("sent, kept", [("gen-1", "gen-1"), ("g" * 200, "g" * 200), ("g" * 201, ""), ("gen\xe9", ""),
                                        ("gen-" + KEY, "")])
def test_generation_id(rig, sent, kept):
    rig.model.reply = lambda h, r: say(h, 200, "{}", "application/json", X_Generation_Id=sent)
    code, head, _body = rig.chat()
    assert code == 200 and "generation" not in head.lower()      # 상자에는 새 머리말을 주지 않는다
    (row,) = rig.calls()
    assert (row["gen"], row["why"]) == (kept, "nousage")


def test_trouble_counts_failures_in_a_row(rig):
    """감독이 「모델 서버가 오류를 되풀이한다」를 적는 근거다. 되면 지워진다."""
    rig.model.reply = lambda h, r: say(h, 503, "x")
    rig.chat()
    rig.chat()
    rig.calls(2)
    assert rig.relay.trouble() == (2, "추론 서버가 HTTP 503 로 답했다")
    rig.model.reply = lambda h, r: say(h, 200, "{}", "application/json")
    rig.chat()
    rig.calls(3)
    assert rig.relay.trouble() == (0, "")
    rig.model.close()
    rig.chat()
    assert rig.relay.trouble()[0] == 1 and "닿지 못했다" in rig.relay.trouble()[1]


def test_model_error_passes_without_the_key(rig):
    rig.model.reply = lambda h, r: say(h, 429, json.dumps({"error": {"message": f"bad {r.headers['Authorization']}"}}), "application/json",
                                       Set_Cookie="a=1")
    code, head, body = rig.chat()
    assert code == 429 and KEY not in body.decode() and "***" in body.decode() and "set-cookie" not in head.lower()
    (row,) = rig.calls()
    assert (row["code"], row["why"], row["usd"]) == (429, "fail", None)


def test_place_off_and_server_down(rig):
    rig.why_off = "키 파일이 없다"
    code, _head, body = rig.chat()
    assert code == 503 and "키 파일이 없다" in body.decode()
    rig.why_off = ""
    assert rig.chat({"model": "lab/big"})[0] == 403
    rig.model.close()
    assert rig.chat()[0] == 502
    assert rig.settled() == []                  # 추론 서버로 떠나지 않은 것은 적지 않는다


def _dechunk(body):
    out = b""
    while body:
        n, _, body = body.partition(b"\r\n")
        size = int(n, 16)
        if not size:
            return out, True
        out, body = out + body[:size], body[size + 2:]
    return out, False


def _stream(h, parts, gate=None, end=True):
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream; charset=utf-8")
    h.send_header("Transfer-Encoding", "chunked")
    h.end_headers()
    for i, p in enumerate(parts):
        if gate and i:
            gate.wait(5)
        h.wfile.write(b"%x\r\n%b\r\n" % (len(p), p))
        h.wfile.flush()
    if end:
        h.wfile.write(b"0\r\n\r\n")


def test_stream_flows_as_it_comes(rig):
    gate = threading.Event()
    parts = [b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n',
             b'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}\n\ndata: [DONE]\n\n']
    rig.model.reply = lambda h, r: _stream(h, parts, gate)
    body = json.dumps({"model": NAME, "messages": [], "stream": True}).encode()
    with rig.connect() as s:
        s.sendall(_req("POST /v1/chat/completions HTTP/1.1", f"Content-Length: {len(body)}", body=body))
        got = b""
        while parts[0] not in got:
            got += s.recv(65536)                # 둘째 조각을 막아 둔 동안 첫 조각이 온다
        assert b"DONE" not in got
        gate.set()
        while d := s.recv(65536):
            got += d
    assert _dechunk(got.partition(b"\r\n\r\n")[2]) == (b"".join(parts), True)
    row = rig.calls()[0]
    assert (row["code"], row["tok_in"], row["tok_out"], row["tok_cached"]) == (200, 7, 2, None)


def _usage(**u):
    return b"data: " + json.dumps({"choices": [], "usage": u}).encode() + b"\n\n"


def test_last_usage_wins_and_the_bill_is_taken(rig):
    rig.place = rig.place._replace(price={"in": 2.0, "out": 10.0})
    parts = [_usage(prompt_tokens=1, completion_tokens=1, cost=0.5),
             _usage(prompt_tokens=7, completion_tokens=2, cost=0.00000973), b"data: [DONE]\n\n"]
    rig.model.reply = lambda h, r: _stream(h, parts)
    assert rig.chat({"stream": True})[0] == 200
    (row,) = rig.calls()
    assert (row["tok_in"], row["tok_out"], row["usd"], row["src"], row["why"]) == (7, 2, 0.00000973, "bill", "")


@pytest.mark.parametrize("bad", [-1, True, 1.5, "7", 10 ** 30])
def test_junk_token_counts_are_not_kept(rig, bad):
    rig.model.reply = lambda h, r: say(h, 200, json.dumps({"usage": {"prompt_tokens": bad, "completion_tokens": 3}}),
                                       "application/json")
    rig.chat()
    (row,) = rig.calls()
    assert (row["tok_in"], row["tok_out"], row["why"]) == (None, 3, "nousage")


def test_key_split_over_chunks_is_scrubbed(rig):
    rig.model.reply = lambda h, r: _stream(h, [b"data: x " + KEY[:5].encode(), KEY[5:].encode() + b" y\n\n", b"data: sk-"])
    out, done = _dechunk(rig.chat({"stream": True})[2])
    assert out == b"data: x *** y\n\ndata: sk-" and done


def test_cut_stream_is_seen_as_cut(rig):
    rig.model.reply = lambda h, r: _stream(h, [b"data: a\n\n"], end=False)
    out, done = _dechunk(rig.chat({"stream": True})[2])
    assert out == b"data: a\n\n" and not done
    (row,) = rig.calls()
    assert (row["code"], row["why"]) == (502, "fail")


def test_bill_received_before_the_break_counts(rig):
    rig.model.reply = lambda h, r: _stream(h, [_usage(prompt_tokens=7, completion_tokens=2, cost=0.25)], end=False)
    rig.chat({"stream": True})
    (row,) = rig.calls()
    assert (row["code"], row["usd"], row["src"], row["why"]) == (502, 0.25, "bill", "")


@pytest.mark.parametrize("started", [False, True])
def test_leaving_closes_the_model_call(rig, started):
    left, began = threading.Event(), threading.Event()

    def reply(h, r):
        if started:
            _stream(h, [b"data: a\n\n"], end=False)
        began.set()
        h.connection.settimeout(5)
        if h.connection.recv(1) == b"":
            left.set()
    rig.model.reply = reply
    body = json.dumps({"model": NAME, "messages": [], "stream": True}).encode()
    with rig.connect() as s:
        s.sendall(_req("POST /v1/chat/completions HTTP/1.1", f"Content-Length: {len(body)}", body=body))
        assert began.wait(5)
        if started:
            s.recv(10)
    assert left.wait(5)
    (row,) = rig.calls()
    assert (row["code"], row["why"], row["usd"]) == (499, "cut", None)


def test_bill_received_before_the_box_leaves_counts(rig):
    part = _usage(prompt_tokens=7, completion_tokens=2, cost=0.25)

    def reply(h, r):
        _stream(h, [part], end=False)
        h.connection.settimeout(5)
        h.connection.recv(1)
    rig.model.reply = reply
    body = json.dumps({"model": NAME, "messages": [], "stream": True}).encode()
    with rig.connect() as s:
        s.sendall(_req("POST /v1/chat/completions HTTP/1.1", f"Content-Length: {len(body)}", body=body))
        got = b""
        while b"[DONE]" not in got and part not in got:
            got += s.recv(65536)
    (row,) = rig.calls()
    assert (row["code"], row["usd"], row["src"], row["why"]) == (499, 0.25, "bill", "")


# ── 소켓과 끄기 ──────────────────────────────────────────────────────────

def test_long_path_stale_socket_and_close(rig, tmp_path):
    deep = tmp_path / ("d" * 90) / ("e" * 60)
    deep.mkdir(parents=True)
    path = str(deep / "relay.sock")
    old = ar_relay.Relay(path, sid=SID, model_name=NAME).start()
    r = ar_relay.Relay(path, sid=SID, model_name=NAME).start()      # 지난 감독이 남긴 소켓을 갈아 끼운다
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    old.close()
    assert os.path.exists(path)                                     # 옛것을 닫아도 새것의 소켓은 남는다
    r.close()
    r.close()
    assert not os.path.exists(path)
    (deep / "relay.sock").write_text("파일")
    with pytest.raises(OSError):
        ar_relay.Relay(path, sid=SID, model_name=NAME).start()
    assert (deep / "relay.sock").read_text() == "파일"


def test_close_cuts_running_calls(rig):
    began = threading.Event()

    def reply(h, r):
        began.set()
        h.connection.settimeout(5)
        h.connection.recv(1)
    rig.model.reply = reply
    body = json.dumps({"model": NAME, "messages": []}).encode()
    with rig.connect() as s:
        s.sendall(_req("POST /v1/chat/completions HTTP/1.1", f"Content-Length: {len(body)}", body=body))
        assert began.wait(5)
        rig.relay.close()
        assert [(r["code"], r["why"]) for r in rig.calls()] == [(499, "cut")]
        assert s.recv(10) == b""


def test_close_does_not_wait_for_a_locked_ledger(rig):
    """돌아온 때에는 줄이 장부의 손에 있다 — DB 가 잠겨 못 적은 것은 감독이 말하고 다시 적는다."""
    began = threading.Event()

    def reply(h, r):
        began.set()
        h.connection.settimeout(5)
        h.connection.recv(1)
    rig.model.reply = reply
    other = sqlite3.connect(tracker.DB_PATH)
    body = json.dumps({"model": NAME, "messages": []}).encode()
    with rig.connect() as s:
        s.sendall(_req("POST /v1/chat/completions HTTP/1.1", f"Content-Length: {len(body)}", body=body))
        assert began.wait(5)
        other.execute("BEGIN IMMEDIATE")
        t0 = time.monotonic()
        rig.relay.close()
        assert time.monotonic() - t0 < 1.5
    assert [(r["code"], r["why"]) for r in rig.relay.ledger.left()] == [(499, "cut")]
    other.rollback()
    other.close()
    assert len(rig.calls()) == 1


@pytest.mark.parametrize("more, want", [
    ({"is_byok": True, "cost_details": {"upstream_inference_cost": 0.02}}, 0.021),
    ({"is_byok": False, "cost_details": {"upstream_inference_cost": 0.02}}, 0.001),
    ({"cost_details": {"upstream_inference_cost": 0.02}}, 0.001),
    ({"is_byok": 1, "cost_details": {"upstream_inference_cost": 0.02}}, 0.001),
    ({"is_byok": True, "cost_details": ["?"]}, None),
    ({"is_byok": True}, None),
])
def test_byok_bill_adds_the_provider_share(rig, more, want):
    rig.model.reply = lambda h, r: say(h, 200, json.dumps({"choices": [], "usage": {
        "prompt_tokens": 9, "completion_tokens": 3, "cost": 0.001, **more}}), "application/json")
    rig.chat()
    (got,) = rig.calls()
    assert got["usd"] == (want and pytest.approx(want)) and got["tok_in"] == 9
    assert (got["src"], got["why"]) == (("", "norate") if want is None else ("bill", ""))


def test_too_many_connections(rig):
    socks = [rig.connect() for _ in range(ar_relay.CONN_MAX)]
    try:
        until = time.monotonic() + 5
        while len(rig.relay._live) < ar_relay.CONN_MAX and time.monotonic() < until:
            time.sleep(0.01)
        assert rig.raw(b"")[0] == 503
    finally:
        for s in socks:
            s.close()


# ── 진짜 명령 ────────────────────────────────────────────────────────────

class Forward:
    """TCP → 유닉스 소켓. 상자 안 전달기(`ar_inside`)의 자리다."""

    def __init__(self, path):
        self.srv, self.path = socket.create_server(("127.0.0.1", 0)), path
        self.base = f"http://127.0.0.1:{self.srv.getsockname()[1]}"
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            u = socket.socket(socket.AF_UNIX)
            u.connect(self.path)
            for a, b in ((c, u), (u, c)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    @staticmethod
    def _pump(a, b):
        try:
            while d := a.recv(65536):
                b.sendall(d)
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def close(self):
        self.srv.shutdown(socket.SHUT_RDWR)
        self.srv.close()


def test_real_commands_through_the_relay(rig):
    fwd = Forward(rig.sock)
    env = {**os.environ, "WATCHDOG_OPS": fwd.base, "WATCHDOG_TOKEN": "box", "CLAUDE_CODE_SESSION_ID": SID}

    def reply(h, r):
        if r.path.startswith("/api/decisions"):
            return say(h, 200, "[]", "application/json")
        if r.path.endswith("/log"):
            return say(h, 302, "", Location=f"/issues/{rig.mine}")
        return say(h, 200, "ok")
    rig.console.reply = reply

    def run(*args):
        return subprocess.Popen([sys.executable, os.path.join(_WD, "bin", args[0]), *args[1:]], env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        procs = {
            "log": run("issue-log", str(rig.mine), "상자에서 남긴 줄"),
            "log-other": run("issue-log", str(rig.other), "남의 이슈"),
            "dec": run("issue-decisions", str(rig.mine)),
            "dec-other": run("issue-decisions", str(rig.other)),
            "ask": run("issue-ask", str(rig.mine), "--short", "어느 쪽으로 갈까", "--opt", "가 => 빠르다", "--opt", "나 => 안전하다"),
        }
        got = {k: (*p.communicate(timeout=60), p.returncode) for k, p in procs.items()}
    finally:
        fwd.close()
    assert got["log"][2] == 0 and "logged" in got["log"][0], got["log"]
    assert got["dec"][2] == 0, got["dec"]
    for k in ("log-other", "dec-other"):
        assert got[k][2] != 0 and "이 세션의 이슈가 아니다" in got[k][1], got[k]
    logs = [dict(urllib.parse.parse_qsl(r.body.decode())) for r in rig.console.seen if r.path == f"/issues/{rig.mine}/log"]
    assert {"text": "상자에서 남긴 줄", "token": TOKEN} in logs
    assert got["ask"][2] == 0 and any(x["text"].startswith("[결정 필요]") for x in logs), got["ask"]
    assert {r.headers["X-Watchdog-Session"] for r in rig.console.seen} == {ID8}
    assert not [r for r in rig.console.seen if re.search(rf"\b{rig.other}\b", r.path)]
