"""사외 길 켜고 끄기 — 설정 화면 칸·`/relay/*` 라우트·`bin/relay`·승인 화면 Referer(이슈 #2294 판 F 작업 8).

지키는 것: CLI 에 `on` 이 없다 · 켜기는 확인 화면을 한 번 거치고 그 사이 설정이 안 바뀐다 · 확인 단계는 서버에 **다시** 물어 받은 아이디가
폼의 `login` 과 같을 때만 켠다 · 서버가 안 닿으면 켜지 않는다 · 중계로 온 요청으로는 못 켠다(끄기는 된다) · `/relay/status` 는 헤더 토큰
JSON · 설정 화면 칸이 아홉 상태마다 제 글을 낸다 · 승인 화면의 Referrer-Policy 는 `same-origin`.
"""
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import http.client

import pytest

import console
import permask
import relay_client
import relayreach
import settings_page
import teamapi
import tlsserve
import tracker
import ui
from helpers import LiveConsole

TOKEN = "relay-switch-token"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
TEAM = "https://h/watchdog"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_RELAY = os.path.join(ROOT, "bin", "relay")
RELAY_PREFIX = "/watchdog/c/alice"


class FakeClient:
    """중계 스레드 대역 — 상태 사전을 내고 깨우기를 센다."""

    def __init__(self, **st):
        base = {"state": "off", "since": 0, "outside_url": "", "reason": "", "next_try": None, "holder": ""}
        base.update(st)
        self.st = base
        self.wakes = 0

    def status(self):
        return dict(self.st)

    def wake(self):
        self.wakes += 1


class FakeTeam:
    """`teamapi.call` 대역 — `/me` 한 끝점만 안다."""

    def __init__(self):
        self.reply = (200, {"login": "alice"}, {})
        self.calls = 0
        self.raises = None

    def __call__(self, method, path, **kw):
        self.calls += 1
        if self.raises is not None:
            raise self.raises
        assert (method, path) == ("GET", "/me")
        return self.reply


@pytest.fixture(autouse=True)
def _fresh_reach(monkeypatch):
    """`relayreach._LAST` 를 시험마다 「아직 안 잼」으로 — 앞 시험이 쓴 재기 값이 판정에 새지 않는다."""
    monkeypatch.setattr(relayreach, "_LAST", {"domain": None, "lan": None})


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    fake_team = FakeTeam()
    monkeypatch.setattr(teamapi, "call", fake_team)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    client = FakeClient()
    monkeypatch.setattr(relay_client, "CLIENT", client)
    return fake_team, client


@pytest.fixture
def live(env):
    team, client = env
    with LiveConsole() as lc:
        yield lc, team, client
    ui.set_domain("")          # 켜기·끄기가 바꾸는 프로세스 캐시(이슈 #20149)


@pytest.fixture
def relay_srv():
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield srv
    finally:
        srv.server_close()


def _relay(srv, method, path, headers=None, body=b""):
    """`serve_inproc` 로 중계 요청 하나를 실제 콘솔 핸들러에 넣는다 → (상태, 헤더 dict(소문자), 본문 글)."""
    a, b = socket.socketpair()
    hdrs = {"Host": "relay", "Connection": "close", **(headers or {})}
    if body:
        hdrs["Content-Length"] = str(len(body))
    raw = (f"{method} {path} HTTP/1.1\r\n".encode() + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()).encode()
           + b"\r\n" + body)
    th = srv.serve_inproc(a, tlsserve.RelayAddr(3, RELAY_PREFIX))
    try:
        b.settimeout(10)
        b.sendall(raw)
        b.shutdown(socket.SHUT_WR)
        resp = http.client.HTTPResponse(b, method=method)
        resp.begin()
        data = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data.decode("utf-8", "replace")
    finally:
        th.join(10)
        b.close()


def _switch():
    """(relay.enabled, relay.owner_login) — 안 쓴 값은 빈 글."""
    conn = tracker.connect()
    try:
        return (tracker.setting_get(conn, relay_client.K_ENABLED, ""),
                tracker.setting_get(conn, relay_client.K_OWNER, ""))
    finally:
        conn.close()


def _set_switch(enabled, owner="alice"):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, relay_client.K_ENABLED, "1" if enabled else "0")
        tracker.setting_set(conn, relay_client.K_OWNER, owner)
    finally:
        conn.close()


def _subcommands(path):
    """`bin/relay` 의 하위 명령 이름들 — 파서가 실제로 받는 것(`SUBCOMMANDS` 상수가 아니라 argparse 의 선택지)."""
    loader = importlib.machinery.SourceFileLoader("relay_cli_under_test", path)
    spec = importlib.util.spec_from_loader("relay_cli_under_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    sub = next(a for a in mod.build_parser()._actions if getattr(a, "choices", None))
    return tuple(sub.choices)


def _cli(*args, base="", token=TOKEN):
    env = dict(os.environ, WATCHDOG_OPS=base, WATCHDOG_TOKEN=token)
    return subprocess.run([sys.executable, BIN_RELAY, *args], capture_output=True, text=True, env=env, timeout=60)


def _free_closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ── bin/relay ────────────────────────────────────────────────────────────────

def test_cli_has_no_on():                                              # B7
    out = subprocess.run([sys.executable, BIN_RELAY, "on"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 2 and "invalid choice" in out.stderr
    subs = _subcommands(BIN_RELAY)
    assert "on" not in subs and set(subs) == {"status", "off"}


def test_status_json_and_cli(live):
    lc, _team, client = live
    client.st.update(state="up", outside_url=f"{TEAM}/c/alice")
    _set_switch(True, "alice")
    code, headers, text = lc.request("GET", "/relay/status", {"X-Watchdog-Token": TOKEN})
    assert code == 200 and headers["content-type"].startswith("application/json")
    obj = json.loads(text)
    assert obj["state"] == "up" and obj["outside_url"] == f"{TEAM}/c/alice"
    assert obj["enabled"] is True and obj["owner"] == "alice"
    code, _h, text = lc.request("GET", "/relay/status")                  # 헤더 토큰 없이
    assert code == 403 and "토큰 불일치" in text
    out = _cli("status", base=lc.base)
    assert out.returncode == 0, out.stderr
    line = out.stdout.strip()
    assert "열림(up)" in line and "주인 alice" in line and f"{TEAM}/c/alice/" in line
    assert "\n" not in line                                              # 한 줄
    bad = _cli("status", base=lc.base, token="wrong-token")
    assert bad.returncode == 1 and "거절" in bad.stdout
    dead = _cli("status", base=f"http://127.0.0.1:{_free_closed_port()}")  # 콘솔 끔
    assert dead.returncode == 2 and "닿지 못했다" in dead.stdout


@pytest.mark.parametrize("enabled, state, up, rung", [
    (True, "up", True, "domain"), (True, "connecting", False, "direct"), (True, "down", False, "direct"),
    (False, "up", False, "direct"), (False, "off", False, "direct"),
])
def test_up_answer_needs_no_token_and_carries_no_secret(live, enabled, state, up, rung):
    """`/relay/up`(이슈 #20162, #20219 판 3) — 데스크톱 링크 처리기가 토큰 없이 묻는다. `up` 은 켜짐과 이어짐이 둘 다일 때만 참이고,
    답 키는 `up`·`rung`·`lan` 셋뿐이다(상태 글·주인·서버 주소를 싣지 않는다). 사내 주소 칸이 없으면 `lan` 은 빈 글."""
    lc, _team, client = live
    client.st.update(state=state, outside_url=f"{TEAM}/c/alice", reason="이유 글", holder="bob")
    _set_switch(enabled, "alice")
    code, headers, text = lc.request("GET", "/relay/up")
    assert code == 200 and headers["content-type"].startswith("application/json")
    assert json.loads(text) == {"up": up, "rung": rung, "lan": ""}
    assert "이유 글" not in text and "bob" not in text and TEAM not in text


def _set_lan(value):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, relay_client.K_LAN, value)
    finally:
        conn.close()


def test_up_answer_carries_lan_root_when_known(live):
    """사내 주소 칸이 있고 스위치가 켜져 있으면 `lan` 은 사내 화면 뿌리 `<사내 주소>/c/<주인 소문자>` — 꺼져 있으면 빈 글."""
    lc, _team, client = live
    client.st.update(state="up", outside_url=f"{TEAM}/c/alice")
    _set_lan("https://192.0.2.7/watchdog")
    _set_switch(True, "Alice")
    code, _h, text = lc.request("GET", "/relay/up")
    assert code == 200 and json.loads(text) == {"up": True, "rung": "domain", "lan": "https://192.0.2.7/watchdog/c/alice"}
    _set_switch(False, "Alice")
    code, _h, text = lc.request("GET", "/relay/up")
    assert code == 200 and json.loads(text) == {"up": False, "rung": "direct", "lan": ""}


def test_up_answer_rung_is_lan_when_domain_probe_failed(live, monkeypatch):
    """도메인 재기가 실패하고 사내가 닿았으면 `rung` 은 `lan` — `up` 은 중계가 이어졌으니 그대로 참."""
    lc, _team, client = live
    client.st.update(state="up", outside_url=f"{TEAM}/c/alice")
    _set_switch(True, "alice")
    monkeypatch.setitem(relayreach._LAST, "domain", False)
    monkeypatch.setitem(relayreach._LAST, "lan", True)
    code, _h, text = lc.request("GET", "/relay/up")
    assert code == 200 and json.loads(text) == {"up": True, "rung": "lan", "lan": ""}


def test_up_answer_is_closed_when_state_cannot_be_read(live, monkeypatch):
    lc, _team, _client = live
    monkeypatch.setattr(console.settings_page, "relay_state", lambda: 1 / 0)
    code, _h, text = lc.request("GET", "/relay/up")
    assert code == 200 and json.loads(text) == {"up": False, "rung": "direct", "lan": ""}


def test_band_and_settings_card_follow_rung_now(env):
    """띠(`console._domain_up`)와 설정 카드의 옮기는 차례는 `relayreach.rung_now` 가 `domain` 일 때만 선다 — 도메인 재기가
    실패하면 중계가 이어져 있어도 둘 다 물러선다."""
    _team, client = env
    client.st.update(state="up", outside_url=f"{TEAM}/c/alice")
    _set_switch(True, "alice")
    relayreach._LAST["domain"] = False
    assert console._domain_up() is False
    assert "이 기기에서 도메인 하나만 쓰기" not in settings_page._relay_card_live(TOKEN)
    relayreach._LAST["domain"] = True
    assert console._domain_up() is True
    assert "이 기기에서 도메인 하나만 쓰기" in settings_page._relay_card_live(TOKEN)


def test_console_main_starts_the_reach_thread(monkeypatch, _no_console_threads):
    """콘솔 기동이 물러서기 재기 스레드를 띄운다(이슈 #20219 판 3) — 시험은 conftest 대역이 부른 이름만 센다."""
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "relay-reach" in _no_console_threads


def test_handler_and_console_agree_on_the_up_path():
    loader = importlib.machinery.SourceFileLoader("cao_under_test", os.path.join(ROOT, "bin", "console-app-open"))
    h = importlib.util.module_from_spec(importlib.util.spec_from_loader("cao_under_test", loader))
    loader.exec_module(h)
    assert h.RELAY_UP_PATH == console.RELAY_UP_PATH


def test_off_from_cli_and_relay(live, relay_srv):
    lc, _team, client = live
    _set_switch(True, "alice")
    out = _cli("off", base=lc.base)
    assert out.returncode == 0, out.stderr
    assert _switch() == ("0", "alice") and client.wakes == 1             # 스위치 끔 + 중계 스레드를 깨움
    assert "껐다" in out.stdout
    # 폼 토큰으로 — 중계로 온 요청도 받는다(켜진 길을 닫는 일)
    _set_switch(True, "alice")
    body = f"token={TOKEN}".encode()
    code, h, _t = _relay(relay_srv, "POST", "/relay/off", FORM, body)
    assert code == 303 and h["location"] == RELAY_PREFIX + "/settings"
    assert _switch()[0] == "0" and client.wakes == 2
    # 틀린 토큰은 못 끈다
    _set_switch(True, "alice")
    code, _h, _t = _relay(relay_srv, "POST", "/relay/off", FORM, b"token=wrong")
    assert code == 403 and _switch()[0] == "1" and client.wakes == 2


# ── 켜기 ─────────────────────────────────────────────────────────────────────

def test_on_requires_confirm_and_me(live):
    lc, team, client = live
    code, _loc, page = lc.post("/relay/on", {}, TOKEN)
    assert code == 200 and team.calls == 1
    assert "켜면 팀 서버에 alice 로 로그인한 브라우저가 https://h/watchdog/c/alice/ 로 이 관제소를 연다" in page
    assert settings_page.RELAY_RISK in page
    assert 'name="confirm" value="1"' in page and 'name="login" value="alice"' in page
    assert _switch() == ("", "") and client.wakes == 0                   # 확인 화면까지는 설정이 안 바뀐다
    code, loc, _page = lc.post("/relay/on", {"confirm": "1", "login": "alice"}, TOKEN)
    assert code == 303 and loc == "/settings"
    assert team.calls == 2                                               # 확인 단계가 서버에 다시 물었다
    assert _switch() == ("1", "alice") and client.wakes == 1


def test_on_without_form_token_is_403(live):
    lc, team, client = live
    code, _loc, _page = lc.post("/relay/on", {"confirm": "1", "login": "alice"}, "")
    assert code == 403 and team.calls == 0 and _switch() == ("", "")


def test_on_refused_when_server_unreachable(live):
    lc, team, client = live
    team.reply = (0, {"error": "net", "message": "connection refused"}, {})
    for fields in ({}, {"confirm": "1", "login": "alice"}):
        code, _loc, page = lc.post("/relay/on", fields, TOKEN)
        assert code == 502 and "켜지 않았다" in page and "닿지 못했다" in page and "connection refused" in page
        assert _switch() == ("", "") and client.wakes == 0
    team.reply = (401, {"error": "bad_token"}, {})
    code, _loc, page = lc.post("/relay/on", {"confirm": "1", "login": "alice"}, TOKEN)
    assert code == 502 and "401" in page and _switch() == ("", "")
    team.raises = teamapi.NotConfigured("no url")
    code, _loc, page = lc.post("/relay/on", {"confirm": "1", "login": "alice"}, TOKEN)
    assert code == 502 and "[team] url" in page and _switch() == ("", "")


def test_on_rejects_forged_login(live):
    lc, team, client = live
    code, _loc, page = lc.post("/relay/on", {"confirm": "1", "login": "bob"}, TOKEN)   # /me 는 alice
    assert code == 409 and "다르다" in page
    assert _switch() == ("", "") and client.wakes == 0
    team.reply = (200, {"login": "../x"}, {})                                           # 꼴이 이상한 아이디도 안 켠다
    code, _loc, _page = lc.post("/relay/on", {"confirm": "1", "login": "../x"}, TOKEN)
    assert code == 502 and _switch() == ("", "")


def test_on_refused_via_relay(live, relay_srv):
    lc, team, client = live
    body = f"token={TOKEN}&confirm=1&login=alice".encode()
    code, _h, page = _relay(relay_srv, "POST", "/relay/on", FORM, body)
    assert code == 403 and "직접 주소로 연 화면에서 켠다" in page
    assert team.calls == 0 and _switch() == ("", "") and client.wakes == 0   # 서버에 묻지도 않는다


# ── 설정 화면 칸 ─────────────────────────────────────────────────────────────

STATE_WORDS = {                                                        # 골든 — 구현의 표를 베끼지 않고 글자로 박았다
    "off": "꺼져 있다 — 이 관제소를 도메인으로 열 수 없다.",
    "connecting": "서버에 잇는 중이다.",
    "up": "켜져 있다 — 이 관제소를 도메인으로 열 수 있다.",
    "down": "끊겼다 — 곧 다시 잇는다.",
    "taken": "다른 콘솔이 이 아이디의 도메인 주소를 쓰고 있다.",
    "waiting_grant": "포털 허용을 기다린다 — 포털 「내 연결 토큰」에서 이 토큰에 도메인으로 열기를 허용해야 열린다.",
    "token_refused": "서버가 이 연결 토큰을 받지 않는다 — 포털에서 새 토큰을 받아 토큰 파일을 바꿔라.",
    "upgrade": "이 콘솔의 버전이 서버가 받는 폭 밖이다 — 콘솔을 올리고 다시 띄워라.",
    "unsupported": "서버가 도메인으로 열기를 모른다(옛 버전) — 서버를 올려야 한다.",
}


def _card(state, *, enabled, **st):
    base = {"state": state, "since": 0, "outside_url": "", "reason": "", "next_try": None, "holder": ""}
    base.update(st)
    return settings_page.relay_card("TK", base, enabled=enabled, owner="alice" if enabled else "",
                                    team_url=TEAM, now=1000.0)


def test_settings_card_renders_each_state():
    assert set(STATE_WORDS) == set(relay_client.STATES)                   # 아홉 상태 전부
    for state, word in STATE_WORDS.items():
        html = _card(state, enabled=state != "off")
        assert word in html, state
        assert f'data-relay-state="{state}"' in html
        assert f"서버: {TEAM}" in html
    off = _card("off", enabled=False)
    assert "팀 서버를 운영하는 사람은 도메인으로 오간 화면 내용을 볼 수 있다" in off                    # 켤 때의 위험 한 줄
    assert 'action="/relay/on"' in off and "도메인으로 열기 켜기" in off and "/relay/off" not in off
    on = _card("up", enabled=True, outside_url=f"{TEAM}/c/alice")
    assert 'action="/relay/off"' in on and "도메인으로 열기 끄기" in on and "/relay/on" not in on
    assert "팀 서버를 운영하는 사람" not in on
    assert f"도메인 주소: {TEAM}/c/alice/" in on and "주인: alice" in on
    wait = _card("waiting_grant", enabled=True, next_try=1030.0)
    assert f'href="{TEAM}/token"' in wait and "다음 시도: 약 30초 뒤" in wait   # [team] url + /token 링크
    taken = _card("taken", enabled=True, holder="PC-2")
    assert "쥔 콘솔: PC-2" in taken
    down = _card("down", enabled=True, reason="서버에 닿지 못했다(refused)")
    assert "까닭: 서버에 닿지 못했다(refused)" in down
    nourl = settings_page.relay_card("TK", {"state": "off"}, enabled=False, owner="", team_url="")
    assert "[team] url" in nourl and "/relay/on" not in nourl             # 서버 주소가 없으면 켜기 단추도 없다


def test_settings_page_has_the_card(live):
    lc, _team, client = live
    client.st.update(state="connecting")
    code, page = lc.get("/settings")
    assert code == 200 and 'id="relay-card"' in page and STATE_WORDS["connecting"] in page
    assert page.count('action="/settings/save"') == 1                    # 저장 폼은 여전히 하나


# ── 승인 화면 Referer ──────────────────────────────────────────────────────────

def test_permask_referrer_same_origin():
    assert ("Referrer-Policy", "same-origin") in permask.PAGE_HEADERS
    assert '<meta name="referrer" content="same-origin">' in permask._doc("t", "<p>")
    assert ("Referrer-Policy", "no-referrer") not in permask.PAGE_HEADERS
