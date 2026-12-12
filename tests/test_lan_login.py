"""콘솔 `/lan-login`(이슈 #20219 판 2) — 직접 주소로 온 요청만 팀 서버에서 일회용 코드를 받아 사내 주소로 보낸다."""
import pytest

import console
import relay_client
import teamapi
import tlsserve
import tracker

from helpers import LiveConsole, relay_request

STATE = "s" * 43
LAN = "https://192.0.2.143/watchdog"
GO = f"/lan-login?state={STATE}&next=%2Fc%2Falice%2Fissues"


class FakeTeam:
    def __init__(self):
        self.calls = []
        self.reply = (200, {"code": "wdl_abc", "expires_in": 60}, {})

    def __call__(self, method, path, **kw):
        self.calls.append((method, path, kw.get("json")))
        return self.reply


@pytest.fixture
def team(monkeypatch):
    t = FakeTeam()
    monkeypatch.setattr(teamapi, "call", t)
    return t


def _set_lan(value):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, relay_client.K_LAN, value)
    finally:
        conn.close()


def test_direct_request_gets_a_code_and_goes_to_lan(team):
    _set_lan(LAN)
    with LiveConsole() as lc:
        code, headers, _body = lc.request("GET", GO)
    assert code == 302
    assert headers["location"] == LAN + "/auth/code?code=wdl_abc&next=%2Fc%2Falice%2Fissues"
    assert headers["cache-control"] == "no-store" and headers["referrer-policy"] == "no-referrer"
    assert team.calls == [("POST", "/login-code", {"state": STATE})]


def test_relayed_request_is_403(team):
    _set_lan(LAN)
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        st, _h, body = relay_request(srv, "GET", GO)
    finally:
        srv.server_close()
    assert st == 403 and relay_client.LAN_RELAYED_TEXT in body.decode() and team.calls == []


@pytest.mark.parametrize("q", ["state=short&next=%2F", "next=%2F", f"state={STATE}&next=x",
                               f"state={STATE}&next=%2F" + "a" * 1100])
def test_bad_state_or_next_is_400_without_calling(team, q):
    _set_lan(LAN)
    with LiveConsole() as lc:
        code, _h, _b = lc.request("GET", "/lan-login?" + q)
    assert code == 400 and team.calls == []


def test_unknown_lan_and_server_refusals_are_pages(team):
    with LiveConsole() as lc:
        code, _h, body = lc.request("GET", GO)
        assert code == 409 and relay_client.LAN_UNKNOWN_TEXT in body and team.calls == []
        _set_lan(LAN)
        team.reply = (403, {"error": "relay_not_allowed", "message": "<b>허용 없음</b>"}, {})
        code, _h, body = lc.request("GET", GO)
        assert code == 502 and "&lt;b&gt;허용 없음" in body and "<b>허용" not in body
        team.reply = (404, {"error": "not_found", "message": "없는 경로다"}, {})
        assert lc.request("GET", GO)[2].count(relay_client.LAN_OLD_SERVER_TEXT) == 1
        team.reply = (0, {"error": "net", "message": "timed out"}, {})
        code, _h, body = lc.request("GET", GO)
        assert code == 502 and "팀 서버에 닿지 않는다" in body


def test_server_without_lan_address_is_its_own_page(team):
    """서버의 404 `lan_off` 는 옛 판이 아니다 — 팀 서버에 사내 주소가 꺼졌다는 뜻이라 따로 말한다."""
    _set_lan(LAN)
    team.reply = (404, {"error": "lan_off", "message": "사내 주소가 없다"}, {})
    with LiveConsole() as lc:
        code, _h, body = lc.request("GET", GO)
    assert code == 502 and relay_client.LAN_OFF_TEXT in body and relay_client.LAN_OLD_SERVER_TEXT not in body


def test_state_is_not_logged(team, tmp_path, monkeypatch):
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    _set_lan(LAN)
    with LiveConsole() as lc:
        lc.request("GET", GO)
    assert STATE not in (tmp_path / "ops.log").read_text(encoding="utf-8")


def test_state_is_not_logged_on_error_paths(team, tmp_path, monkeypatch):
    """끊김(`ClientGone`)·예외 갈래는 `self.path`(질의 든 주소)를 `_log` 에 넘긴다 — `_log` 가 이 경로의 질의를 가린다."""
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    console._log("GET", GO, False, console.CLIENT_GONE_CODE)       # 끊김 갈래가 적는 꼴 그대로
    _set_lan(LAN)

    def boom(*_a, **_kw):
        raise RuntimeError("뜻밖의 실패")
    monkeypatch.setattr(teamapi, "call", boom)
    with LiveConsole() as lc:
        assert lc.request("GET", GO)[0] == 500
    text = log.read_text(encoding="utf-8")
    assert STATE not in text and text.count(f"GET {relay_client.LAN_LOGIN_PATH} ") == 2


def test_unconfigured_team_is_409(monkeypatch):
    def unconfigured(*_a, **_kw):
        raise teamapi.NotConfigured("사이트 설정에 [team] url 이 없다")
    monkeypatch.setattr(teamapi, "call", unconfigured)
    _set_lan(LAN)
    with LiveConsole() as lc:
        code, _h, body = lc.request("GET", GO)
    assert code == 409 and relay_client.LAN_UNKNOWN_TEXT in body


def test_200_without_wdl_code_is_502(team):
    _set_lan(LAN)
    team.reply = (200, {"code": "x", "expires_in": 60}, {})
    with LiveConsole() as lc:
        code, headers, body = lc.request("GET", GO)
    assert code == 502 and "location" not in headers and "팀 서버가 코드를 내주지 않았다(200 )" in body
