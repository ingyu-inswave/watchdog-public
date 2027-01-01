"""서버 중계 허브와 연결 받기(이슈 #2294 판 F 작업 4) — 스위치·토큰·허용·판 문·핸드셰이크의 차례, 101 머리, 같은 사람에게 연결
하나, 훅(폐기·끄기·로그아웃·스위치)이 연결을 닫는 길, ping 과 죽은 연결, 순환 import 와 DB 없는 서버.

서버는 임시 DB 위 루프백 빈 포트이고 콘솔은 `relay_fixture.FakeConsole` 이다. 허브 단위 시험은 가짜 채널을 쓴다."""
import contextlib
import http.client
import json
import os
import re
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import time

import pytest

import relayproto
import tracker

from relay_fixture import FakeConsole, RelayRun, wait_until
from server import app, conf, conntoken, people_srv, relay

ORIGIN = relayproto.origin_of(conf.public_url())   # 시험 사이트 파일이 없어 바인드에서 지은 공개 주소의 origin


class FakeChan:
    """`relayproto.Channel` 의 허브가 쓰는 부분만 흉내 낸 채널 — 보낸 프레임을 모은다."""

    sock = None

    def __init__(self):
        self.sent = []
        self.closed = False
        self.last_rx = time.monotonic()

    def send(self, kind, stream, payload=b""):
        if self.closed:
            raise relayproto.Closed(1006, "closed")
        self.sent.append((kind, stream, payload))

    def ping(self):
        if self.closed:
            raise relayproto.Closed(1006, "closed")

    def close(self, code=1000, reason=""):
        self.closed = True


def claim(user_id, token_id, label="타워", chan=None, **kw):
    kw.setdefault("login", f"user{user_id}")
    kw.setdefault("prefix", f"/c/user{user_id}")
    kw.setdefault("conn_id", "0" * 16)
    kw.setdefault("key", b"k" * 32)
    link = relay.HUB.claim(user_id, token_id, label, chan or FakeChan(), **kw)
    link.mark_upgraded()                                     # `connect` 가 101 을 다 쓴 자리
    return link


@pytest.fixture
def run(tmp_path):
    r = RelayRun(tmp_path)
    yield r
    r.close()


@pytest.fixture
def run_off(tmp_path):
    r = RelayRun(tmp_path, enabled=False)
    yield r
    r.close()


@pytest.fixture(autouse=True)
def _clean_hub():
    relay.reset_for_tests()
    yield
    relay.reset_for_tests()


# ── 연결 받기의 차례(3.3) ─────────────────────────────────────────────

def test_server_switch_off(run_off):                         # B5
    r = run_off
    r.grant(r.alice, r.tid_a)
    c = FakeConsole(r, r.tok_a)
    assert (c.status, c.body["error"]) == (403, "relay_off")
    assert relay.HUB.get(r.alice) is None


def test_connect_needs_bearer(run):                         # 401 — 없음·폐기·사람 꺼짐 셋
    r = run
    r.grant(r.alice, r.tid_a)
    none = FakeConsole(r, "")
    assert (none.status, none.body["error"]) == (401, "unauthorized")
    junk = FakeConsole(r, "wdc_nope")
    assert junk.status == 401
    tid2, tok2 = conntoken.issue(r.conn, r.alice, "옛 PC")
    conntoken.revoke(r.conn, r.alice, tid2)
    assert FakeConsole(r, tok2).status == 401                # 폐기
    people_srv.set_disabled(r.conn, r.bob, True)
    assert FakeConsole(r, r.tok_b).status == 401             # 사람 꺼짐
    assert relay.HUB.get(r.alice) is None and relay.HUB.get(r.bob) is None


def test_connect_needs_portal_grant(run):                   # B8
    r = run
    c = FakeConsole(r, r.tok_a)
    assert (c.status, c.body["error"]) == (403, "relay_not_allowed")
    assert c.body["portal"].endswith("/token")
    assert relay.HUB.get(r.alice) is None
    tid2, tok2 = conntoken.issue(r.conn, r.alice, "노트북")
    r.grant(r.alice, tid2)
    assert FakeConsole(r, r.tok_a).status == 403            # 다른 토큰을 허용했다
    assert relay.HUB.get(r.alice) is None


def test_version_gate_426(run):                              # X-Watchdog-Version 없음
    r = run
    r.grant(r.alice, r.tid_a)
    c = FakeConsole(r, r.tok_a, version=False)
    assert (c.status, c.body["error"]) == (426, "upgrade_required")
    assert "server_version" in c.body and relay.HUB.get(r.alice) is None


def test_order_off_beats_everything(run_off):               # 꺼짐 > 401: 토큰이 틀려도 relay_off
    c = FakeConsole(run_off, "wdc_nope")
    assert (c.status, c.body["error"]) == (403, "relay_off")


def test_order_token_beats_grant_beats_version(run):
    r = run
    assert FakeConsole(r, "", version=False).status == 401                 # 토큰 > 허용 > 판
    assert FakeConsole(r, r.tok_a, version=False).status == 403            # 허용 > 판
    r.grant(r.alice, r.tid_a)
    assert FakeConsole(r, r.tok_a, version=False, ws_version="12").status == 426   # 판 > 핸드셰이크


def test_101_headers(run):
    r = run
    r.grant(r.alice, r.tid_a)
    c = FakeConsole(r, r.tok_a)
    assert c.status == 101 and c.raw_status_line.startswith(b"HTTP/1.1 101")
    assert re.fullmatch(r"[0-9a-f]{16}", c.headers["X-Watchdog-Relay-Conn"])
    assert re.fullmatch(r"[0-9a-f]{32}", c.headers["X-Watchdog-Relay-Nonce"])
    assert c.headers["X-Watchdog-Relay-Login"] == "alice"
    assert c.headers["X-Watchdog-Relay-Prefix"] == "/c/alice"   # 시험 서버 base 는 빈 값
    assert c.headers["X-Watchdog-Server-Version"] == app.version()
    assert relay.HUB.get(r.alice) is not None


def test_accept_header_matches_key(run):
    r = run
    r.grant(r.alice, r.tid_a)
    key = relayproto.ws_key()
    c = FakeConsole(r, r.tok_a, ws_key=key)
    assert c.headers["Sec-WebSocket-Accept"] == relayproto.ws_accept(key)
    assert c.headers["Upgrade"].lower() == "websocket"


def test_101_key_matches_hub_link(run):
    """콘솔이 101 머리와 자기 난수로 짠 열쇠가 서버 쪽 링크의 열쇠와 같다(서명이 서로 통한다)."""
    r = run
    r.grant(r.alice, r.tid_a)
    c = FakeConsole(r, r.tok_a)
    link = relay.HUB.get(r.alice)
    assert link.key == c.key and link.conn_id == c.headers["X-Watchdog-Relay-Conn"]
    assert (link.login, link.prefix, link.label, link.token_id) == ("alice", "/c/alice", "타워", r.tid_a)


def test_claimed_login_ignored(run):                        # A2 — 콘솔이 주인을 정하지 못한다
    r = run
    r.grant(r.alice, r.tid_a)
    c = FakeConsole(r, r.tok_a, headers={"X-Watchdog-Relay-Login": "bob", "X-Watchdog-Relay-Prefix": "/c/bob"})
    assert c.status == 101
    assert c.headers["X-Watchdog-Relay-Login"] == "alice" and c.headers["X-Watchdog-Relay-Prefix"] == "/c/alice"
    assert relay.HUB.get(r.bob) is None and relay.HUB.get(r.alice) is not None


def test_relay_taken(run):                                  # A3
    r = run
    tid2, tok2 = conntoken.issue(r.conn, r.alice, "노트북")
    r.grant(r.alice, r.tid_a)
    c1 = r.console(r.tok_a)
    assert c1.status == 101
    # 같은 토큰으로 다시 연결하면 옛 연결을 닫고 새것을 받는다(콘솔이 끊김을 늦게 안 경우)
    c2 = r.console(r.tok_a)
    assert c2.status == 101 and c1.wait_closed(1)
    assert relay.HUB.get(r.alice).conn_id == c2.headers["X-Watchdog-Relay-Conn"]
    # 허용이 없는 토큰은 403 — HTTP 로는 한 사람에 허용이 하나라 409 가 나오는 길이 없다
    assert FakeConsole(r, tok2).status == 403
    # 허용을 tid2 로 바꾸면 옛 연결이 닫힌다
    r.grant(r.alice, tid2)
    assert c2.wait_closed(1)
    # bob 의 토큰은 alice 자리가 아니라 bob 자리에 선다
    r.grant(r.bob, r.tid_b)
    cb = r.console(r.tok_b)
    assert cb.status == 101 and cb.headers["X-Watchdog-Relay-Login"] == "bob"
    assert relay.HUB.get(r.bob).conn_id == cb.headers["X-Watchdog-Relay-Conn"]
    assert relay.HUB.get(r.alice) is None


def test_hub_taken_names_the_holder():
    """409 `relay_taken` 은 허브 단위로 — 다른 토큰이 산 채로 오면 쥔 쪽 이름표를 실은 `Taken`."""
    held = claim(7, 1, "타워")
    with pytest.raises(relay.Taken) as t:
        claim(7, 2, "노트북")
    assert t.value.label == "타워"
    assert relay.HUB.get(7) is held and not held.closed


def test_taken_response_shape(run, monkeypatch):
    """HTTP 로 409 를 내는 길 — claim 이 Taken 을 던지면 본문에 이름표가 실린다."""
    r = run
    r.grant(r.alice, r.tid_a)
    monkeypatch.setattr(relay.HUB, "claim", lambda *a, **k: (_ for _ in ()).throw(relay.Taken("타워")))
    c = FakeConsole(r, r.tok_a)
    assert (c.status, c.body["error"], c.body["label"]) == (409, "relay_taken", "타워")
    assert "타워" in c.body["message"]


def test_bad_websocket_handshake_400(run):
    r = run
    r.grant(r.alice, r.tid_a)
    cases = [dict(ws_version="12"), dict(ws_key="c2hvcnQ="), dict(ws_key="not base64 !!"),
             dict(nonce="abc"), dict(nonce="G" * 32), dict(nonce="A" * 32), dict(upgrade=False)]
    for kw in cases:
        c = FakeConsole(r, r.tok_a, **kw)
        assert (c.status, c.body["error"]) == (400, "bad_request"), kw
    assert relay.HUB.get(r.alice) is None


def test_connect_unexpected_error_is_503_not_a_dropped_socket(run, monkeypatch):
    r = run
    r.grant(r.alice, r.tid_a)

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(conntoken, "lookup", boom)
    c = FakeConsole(r, r.tok_a)
    assert (c.status, c.body["error"]) == (503, "unavailable")


# ── 꺼짐에서의 404 와 닫힘 쪽 규칙 ───────────────────────────────────

def _http(port, method, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        c.request(method, path, body=b"" if method == "POST" else None)
        resp = c.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        c.close()


@pytest.mark.parametrize("path", ["/c/alice/x", "/c/alice", "/relay/x", "/relay/v1/other"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_reserved_still_404_when_off(run_off, path, method):
    code, body = _http(run_off.port, method, path)
    assert (code, body["error"]) == (404, "reserved")


def test_connect_row_only_answers_get(run):
    code, body = _http(run.port, "POST", "/relay/v1/connect")
    assert (code, body["error"]) == (404, "reserved")


def test_enabled_closes_to_false_on_any_exception(run, monkeypatch):
    r = run
    assert relay.enabled(r.conn) is True
    relay._invalidate_enabled()
    with monkeypatch.context() as mp:
        mp.setattr(relay.settings, "get", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
        assert relay.enabled(r.conn, fresh=True) is False
    assert relay.enabled(r.conn, fresh=True) is True


def test_server_without_db_still_answers(run, tmp_path, monkeypatch):
    """DB 를 못 열어도 연결 처리기가 던져 소켓이 끊기지 않는다 — `/c/x` 는 404 reserved, 연결 받기는 403 relay_off."""
    r = run
    r.grant(r.alice, r.tid_a)
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "no" / "such" / "dir" / "x.db"))
    relay._invalidate_enabled()
    assert relay.enabled() is False
    code, body = _http(r.port, "GET", "/c/x")
    assert (code, body["error"]) == (404, "reserved")
    c = FakeConsole(r, r.tok_a)
    assert (c.status, c.body["error"]) == (403, "relay_off")


def test_enabled_cache_is_two_seconds_and_hook_clears_it(run):
    r = run
    assert relay.enabled(r.conn) is True
    tracker.setting_set(r.conn, "relay.enabled", "0")        # 캐시가 있어 아직 참
    assert relay.enabled(r.conn) is True
    relay.on_setting_saved("relay.enabled")
    assert relay.enabled(r.conn) is False


# ── 훅이 연결을 닫는다 ───────────────────────────────────────────────

def _connected(r, user=None, token=None, tid=None):
    user = user if user is not None else r.alice
    r.grant(user, tid if tid is not None else r.tid_a)
    c = r.console(token if token is not None else r.tok_a)
    assert c.status == 101
    assert relay.HUB.get(user)                               # `FakeConsole` 이 허브에 설 때까지 기다린다
    return c


def test_revoke_closes_relay(run):                          # A6
    r = run
    c = _connected(r)
    assert r.grant_rows() == [{"user_id": r.alice, "token_id": r.tid_a}]
    t0 = time.monotonic()
    conntoken.revoke(r.conn, r.alice, r.tid_a)
    assert c.wait_closed(1) and time.monotonic() - t0 < 1
    assert r.grant_rows() == [] and relay.HUB.get(r.alice) is None


def test_revoke_leaves_other_persons_link(run):
    r = run
    ca = _connected(r)
    cb = _connected(r, r.bob, r.tok_b, r.tid_b)
    conntoken.revoke(r.conn, r.alice, r.tid_a)
    assert ca.wait_closed(1) and not cb.closed.is_set()
    assert relay.HUB.get(r.bob) is not None and r.grant_rows() == [{"user_id": r.bob, "token_id": r.tid_b}]


def test_person_off_closes_relay_and_drops_grant(run):
    r = run
    c = _connected(r)
    people_srv.set_disabled(r.conn, r.alice, True)
    assert c.wait_closed(1)
    assert r.grant_rows() == [] and relay.HUB.get(r.alice) is None


def test_logout_keeps_link_and_grant_cancels_streams(run):   # 갈림길 1 의 권하는 쪽 — 그 세션이 연 스트림만(#20059 판 4)
    from server import webauth
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    me, other = r.login(r.alice), r.login(r.alice)
    who, who2 = (relay.Who(webauth.session_ident({"Cookie": x.cookie})[2], r.alice) for x in (me, other))
    s1, s2, s3 = link.open_stream(who=who), link.open_stream(who=who), link.open_stream(who=who2)
    s1.send(relayproto.REQ, b"{}")
    assert me.post("/logout", {})[0] == 303
    cancels = wait_until(lambda: len(c.frames_of(relayproto.CANCEL)) >= 2 and c.frames_of(relayproto.CANCEL))
    assert {f[1] for f in cancels} == {s1.id, s2.id}
    assert all(json.loads(f[2]) == {"why": "logout"} for f in cancels)
    assert s1.get(1) == ("cancel", "logout") and s2.get(1) == ("cancel", "logout")
    assert not c.closed.is_set() and relay.HUB.get(r.alice) is link
    assert r.grant_rows() == [{"user_id": r.alice, "token_id": r.tid_a}]
    assert list(link.streams.values()) == [s3]


def test_revoke_grant_closes_relay(run):                    # B8 — 허용 행을 지우는 길
    r = run
    c = _connected(r)
    assert relay.revoke_grant(r.conn, r.alice) is True
    assert c.wait_closed(1)
    assert r.grant_rows() == [] and relay.HUB.get(r.alice) is None
    assert relay.revoke_grant(r.conn, r.alice) is False


def test_grant_other_token_closes_old_link(run):
    r = run
    c = _connected(r)
    tid2, _ = conntoken.issue(r.conn, r.alice, "노트북")
    assert r.grant(r.alice, tid2) is True
    assert c.wait_closed(1) and r.grant_rows() == [{"user_id": r.alice, "token_id": tid2}]
    assert r.grant(r.alice, tid2) is False                   # 같은 값이면 바뀐 게 없다


def test_grant_rejects_foreign_or_revoked_token(run):
    r = run
    with pytest.raises(ValueError):
        r.grant(r.alice, r.tid_b)                            # 남의 토큰
    tid2, _ = conntoken.issue(r.conn, r.alice, "옛 PC")
    conntoken.revoke(r.conn, r.alice, tid2)
    with pytest.raises(ValueError):
        r.grant(r.alice, tid2)                               # 폐기된 토큰
    with pytest.raises(ValueError):
        r.grant(r.alice, 9999)
    assert r.grant_rows() == []


def test_grant_and_revoke_write_relay_log(run):
    r = run
    r.grant(r.alice, r.tid_a)
    relay.revoke_grant(r.conn, r.alice)
    lines = open(relay.log_path(), encoding="utf-8").read().splitlines()
    assert os.path.dirname(relay.log_path()) == os.path.dirname(tracker.DB_PATH)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d alice grant 타워", lines[0])
    assert lines[1].endswith(" alice revoke 타워")


def test_switch_off_via_portal_closes_all(run):
    r = run
    ca = _connected(r)
    cb = _connected(r, r.bob, r.tok_b, r.tid_b)
    me = r.login(r.alice)
    assert me.post("/settings", {"key": "relay.enabled", "value": "0"})[0] == 303
    assert ca.wait_closed(1) and cb.wait_closed(1)
    assert relay.HUB.get(r.alice) is None and relay.HUB.get(r.bob) is None
    assert FakeConsole(r, r.tok_a).status == 403             # 캐시가 비워져 곧바로 relay_off
    # 허용 행은 남는다 — 스위치를 다시 켜면 콘솔이 다시 이으면 된다
    assert len(r.grant_rows()) == 2


def test_switch_stays_on_when_other_setting_saved(run):
    r = run
    c = _connected(r)
    me = r.login(r.alice)
    assert me.post("/settings", {"key": "team.label", "value": "새 이름"})[0] == 303
    time.sleep(0.2)
    assert not c.closed.is_set() and relay.HUB.get(r.alice) is not None


# ── ping 과 죽은 연결 ───────────────────────────────────────────────

def test_server_pings_a_live_console(run, monkeypatch):
    monkeypatch.setattr(relayproto, "PING_SEC", 0.2)
    r = run
    c = _connected(r)
    t0 = c.chan.last_rx
    assert wait_until(lambda: c.chan.last_rx > t0, 3)        # ping 을 받았다(읽기 스레드가 pong 으로 답한다)
    assert relay.HUB.get(r.alice) is not None


def test_ping_and_dead_peer(run, monkeypatch):
    monkeypatch.setattr(relayproto, "PING_SEC", 0.2)         # 타이머 바퀴가 이 간격이다
    r = run
    r.grant(r.alice, r.tid_a)
    c = r.console(r.tok_a, silent=True)                      # 읽지도 답하지도 않는 PC
    assert c.status == 101 and relay.HUB.get(r.alice) is not None
    monkeypatch.setattr(relayproto, "DEAD_SEC", 1)           # 선 것을 본 뒤에 줄인다 — 먼저 줄이면 시험이 1초 밀릴 때 이미 닫혀 있다
    assert wait_until(lambda: relay.HUB.get(r.alice) is None, 5)


# ── 허브 단위 ───────────────────────────────────────────────────────

def test_hub_same_token_replaces_and_closes_old():
    old_chan, new_chan = FakeChan(), FakeChan()
    old = claim(7, 1, chan=old_chan)
    new = claim(7, 1, chan=new_chan)
    assert old.closed and old_chan.closed and not new.closed
    assert relay.HUB.get(7) is new
    old.close("again")                                       # 옛 링크 정리가 새 링크를 허브에서 빼지 않는다
    assert relay.HUB.get(7) is new


def test_hub_info_and_close_variants():
    a, b, c3 = claim(1, 11, "A"), claim(2, 12, "B"), claim(3, 13, "C")
    assert relay.HUB.info(1)["label"] == "A" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", relay.HUB.info(1)["since"])
    assert relay.HUB.info(99) is None
    relay.HUB.close_user(1, "x")
    assert a.closed and relay.HUB.get(1) is None and relay.HUB.info(1) is None
    relay.HUB.close_token(12, "x")
    assert b.closed and relay.HUB.get(2) is None
    relay.HUB.close_token(999, "x")
    assert not c3.closed
    relay.HUB.close_all("x")
    assert c3.closed and relay.HUB.get(3) is None
    relay.HUB.close_all("again")                             # 비어 있어도 던지지 않는다


def test_stream_limit_32_then_busy_and_release_frees_a_slot():
    link = claim(1, 1)
    streams = [link.open_stream() for _ in range(relayproto.MAX_STREAMS)]
    assert [s.id for s in streams] == list(range(1, 33))
    with pytest.raises(relay.Busy):
        link.open_stream()
    streams[0].release()
    streams[0].release()                                     # 되풀이해도 된다
    assert link.open_stream().id == 33


def test_closing_wakes_streams_with_502_until_head_then_none():
    link = claim(1, 1)
    waiting, answered = link.open_stream(), link.open_stream()
    answered.head_seen = True
    link.close("x")
    assert waiting.get(1) == ("closed", 502)
    assert answered.get(1) == ("closed", None)
    with pytest.raises(relay.Gone):
        link.open_stream()
    assert not waiting.credit.take(1, 0.01)                  # 요청 본문 기다림도 깨어난다


def test_stream_cancel_sends_frame_and_releases():
    chan = FakeChan()
    link = claim(1, 1, chan=chan)
    s = link.open_stream()
    s.cancel("gone")
    assert chan.sent == [(relayproto.CANCEL, s.id, b'{"why": "gone"}')]
    assert s.get(1) == ("cancel", "gone") and link.streams == {}


def test_stream_send_body_respects_window_and_chunking():
    chan = FakeChan()
    link = claim(1, 1, chan=chan)
    s = link.open_stream()
    data = b"x" * (relayproto.WINDOW + 10)
    assert s.send_body(data, 0.05) is False                  # 창(512 KiB)을 다 쓰고 막힌다
    sent = sum(len(p) for k, _, p in chan.sent if k == relayproto.REQ_BODY)
    assert sent == relayproto.WINDOW and all(len(p) <= relayproto.MAX_PAYLOAD for _, _, p in chan.sent)
    s.credit.give(10)
    assert s.send_body(data[-10:], 0.05) is True


# ── 콘솔이 보내는 프레임 처리 ───────────────────────────────────────

def test_link_routes_response_frames_to_the_stream_queue(run):
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    s = link.open_stream()
    head = {"status": 200, "reason": "OK", "headers": [["Content-Type", "text/plain"]]}
    c.send(relayproto.RESP_HEAD, s.id, json.dumps(head).encode())
    c.send(relayproto.RESP_BODY, s.id, b"abc")
    c.send(relayproto.RESP_END, s.id)
    assert s.get(2) == ("head", head)
    assert s.get(2) == ("body", b"abc")
    assert s.get(2) == ("end", None)
    assert s.head_seen


def test_link_window_frame_gives_credit_and_acks_go_out(run):
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    s = link.open_stream()
    assert s.credit.take(relayproto.WINDOW, 0.1)             # 창을 다 쓴다
    assert not s.credit.take(1, 0.05)
    c.send(relayproto.K_WINDOW, s.id, (4096).to_bytes(4, "big"))
    assert s.credit.take(4096, 2)
    s.consumed(relayproto.ACK_EVERY)                         # 256 KiB 를 써 넘기면 WINDOW 가 나간다
    fr = wait_until(lambda: c.frames_of(relayproto.K_WINDOW))
    assert fr and fr[0][1] == s.id and int.from_bytes(fr[0][2], "big") == relayproto.ACK_EVERY


def test_console_cancel_reaches_the_queue_and_frees_the_slot(run):
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    s = link.open_stream()
    c.send(relayproto.CANCEL, s.id, json.dumps({"why": "off"}).encode())
    assert s.get(2) == ("cancel", "off")
    assert wait_until(lambda: link.streams == {})


@pytest.mark.parametrize("frame", [
    (relayproto.RESP_HEAD, b"not json"),
    (relayproto.RESP_HEAD, json.dumps({"status": 99, "headers": []}).encode()),
    (relayproto.RESP_HEAD, json.dumps({"status": 200, "headers": [["a"]]}).encode()),
    (relayproto.RESP_BODY, b"before head"),
    (relayproto.RESP_END, b""),
])
def test_malformed_response_frame_cancels_that_stream_only(run, frame):
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    s, other = link.open_stream(), link.open_stream()
    c.send(frame[0], s.id, frame[1])
    kind, why = s.get(2)
    assert kind == "cancel" and why.startswith("bad_")
    assert wait_until(lambda: c.frames_of(relayproto.CANCEL))
    assert not c.closed.is_set() and other.id in link.streams


def test_response_body_beyond_window_is_cancelled(run):
    r = run
    c = _connected(r)
    link = relay.HUB.get(r.alice)
    s = link.open_stream()
    c.send(relayproto.RESP_HEAD, s.id, json.dumps({"status": 200, "headers": []}).encode())
    for _ in range(relayproto.WINDOW // relayproto.MAX_PAYLOAD):
        c.send(relayproto.RESP_BODY, s.id, b"x" * relayproto.MAX_PAYLOAD)
    c.send(relayproto.RESP_BODY, s.id, b"x")                 # 창(512 KiB)을 쓰는 쪽이 넘겼다
    items = []
    while True:
        item = s.get(3)
        items.append(item)
        if item[0] == "cancel":
            break
    assert items[-1] == ("cancel", "bad_body")


def test_wrong_direction_frame_closes_the_link(run):
    r = run
    c = _connected(r)
    c.send(relayproto.REQ, 1, b"{}")                         # 콘솔이 서버 → 콘솔 종류를 보냈다
    assert c.wait_closed(2)
    assert wait_until(lambda: relay.HUB.get(r.alice) is None)
    assert getattr(c.closed_exc, "code", None) == 1002


def test_link_end_clears_hub_when_console_hangs_up(run):
    r = run
    c = _connected(r)
    s = relay.HUB.get(r.alice).open_stream()
    c.sock.shutdown(2)
    assert wait_until(lambda: relay.HUB.get(r.alice) is None)
    assert s.get(2) == ("closed", 502)


# ── 라우트·순환 import·경계 ─────────────────────────────────────────

def test_slot_route_rules():
    h = lambda handler, req: None  # noqa: E731
    app.Route("GET", "/c/", h, prefix=True, raw=True, slot=True)
    app.Route("GET", "/relay/v1/connect", h, raw=True, slot=True)
    with pytest.raises(ValueError):
        app.Route("GET", "/relay/v1/connect", h, raw=True)   # 자리 아래는 slot 만
    with pytest.raises(ValueError):
        app.Route("GET", "/api/v1/x", h, slot=True)          # slot 은 자리 아래만


def test_default_routes_have_the_connect_and_gate_rows():
    rows = [r for r in app.default_routes().routes() if r.slot]
    assert sorted((r.method, r.pattern, r.raw) for r in rows) == [
        ("GET", "/c/", True), ("GET", "/relay/v1/connect", True), ("OPTIONS", "/c/", True), ("POST", "/c/", True)]


@pytest.mark.parametrize("first", ["conntoken", "webauth", "people_srv", "relay", "portal", "app"])
def test_import_cycle_free_from_any_module_first(first, tmp_path):
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path), "WATCHDOG_SITE": str(tmp_path / "site.toml"),
                "WATCHDOG_TRACKER_DB": str(tmp_path / "t.db"), "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""})
    code = (f"import sys; sys.path.insert(0, {wd!r})\n"
            f"import server.{first}\n"
            "from server import app, conntoken, webauth, people_srv, relay, portal\n"
            "assert callable(relay.on_logout) and relay.HUB is not None\n")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert p.returncode == 0, p.stderr


# ══ 작업 5 — 문지기와 넘기기 `/c/<아이디>/…` ══════════════════════════

P, B = "/watchdog/c/alice", "/watchdog"
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


@pytest.mark.parametrize("method,h,ok", [
    ("GET", {"Sec-Fetch-Site": "none"}, True),
    ("POST", {"Sec-Fetch-Site": "none"}, True),
    ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}, True),
    ("GET", {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "navigate"}, True),
    ("POST", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}, False),
    ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}, False),
    ("POST", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/c/alice/issues"}, True),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/c/alice"}, True),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/token"}, True),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/c/bob/x"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/c/alicex/"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/esq/"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/team/x"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin"}, False),
    ("GET", {}, False),
    # 주소창으로 연 화면이 주소 기록을 바꾼 뒤 「뒤로」 — 화면을 통째로 여는 GET 만 Referer 없이 받는다(이슈 #20062)
    ("GET", {"Sec-Fetch-Site": "same-origin", **NAV}, True),
    ("POST", {"Sec-Fetch-Site": "same-origin", **NAV}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/esq/", **NAV}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/support/x", **NAV}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/team/x", **NAV}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h/watchdog/c/bob/x", **NAV}, False),
    ("GET", {"Sec-Fetch-Site": "same-origin", "Referer": "https://h", **NAV}, False),
    ("GET", NAV, False),
])
def test_fetch_metadata_matrix(method, h, ok):
    assert relay.fetch_ok(method, h, P, B) is ok


class Raw:
    """브라우저 자리 — 원시 소켓으로 요청을 보내고 응답 머리를 읽는다(`http.client` 가 덧붙이는 머리 없이 보낸 그대로)."""

    def __init__(self, port, method, path, headers=(), body=None, *, read_head=True):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=20)
        lines = [f"{method} {path} HTTP/1.1", f"Host: 127.0.0.1:{port}"] + [f"{k}: {v}" for k, v in headers]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        if body:
            self.sock.sendall(body)
        self._buf = b""
        self.status, self.hlist = None, []
        if read_head:
            self.read_head()

    def read_head(self):
        while b"\r\n\r\n" not in self._buf:
            got = self.sock.recv(65536)
            if not got:
                raise AssertionError(f"머리를 받기 전에 끊겼다: {self._buf!r}")
            self._buf += got
        head, _, self._buf = self._buf.partition(b"\r\n\r\n")
        first, *rest = head.decode("latin-1").split("\r\n")
        self.status = int(first.split()[1])
        self.hlist = [tuple(x.strip() for x in ln.split(":", 1)) for ln in rest]

    def header(self, name):
        got = [v for k, v in self.hlist if k.lower() == name.lower()]
        return got[-1] if got else None

    def names(self):
        return [k.lower() for k, _ in self.hlist]

    def recv_some(self):
        if self._buf:
            out, self._buf = self._buf, b""
            return out
        return self.sock.recv(65536)

    def read_all(self):
        out = self._buf
        self._buf = b""
        while True:
            got = self.sock.recv(65536)
            if not got:
                return out
            out += got

    def close(self):
        self.sock.close()


def _browse(r, path, *, user="alice", method="GET", headers=(), body=None, site="none", cookie=True, read_head=True):
    """로그인한 브라우저의 요청 하나(기본은 주소창에서 연 것 — `Sec-Fetch-Site: none`)."""
    h = list(headers)
    if site is not None:
        h.append(("Sec-Fetch-Site", site))
    if cookie:
        h.append(("Cookie", r.login(getattr(r, user)).cookie))
    return Raw(r.port, method, path, h, body, read_head=read_head)


def _open(r, fn=None, *, auto_window=True):
    """alice 가 허용·연결한 콘솔 — `fn` 이 있으면 `serve` 한다."""
    c = _connected(r)
    c.auto_window = auto_window
    if fn is not None:
        c.serve(fn)
    return c


def _ok(body=b"ok", headers=()):
    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Length", str(len(body))), ("Content-Type", "text/plain"), *headers], body)
    return fn


@contextlib.contextmanager
def _server_with_base(base):
    """같은 임시 DB 위에 접두가 있는 서버를 하나 더 띄운다 — 사람·세션은 DB 에 있어 그대로 통한다."""
    srv = app.make_server("127.0.0.1", 0, base=base)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def test_other_person_is_404(run):                          # A1
    c = _open(run, _ok())
    got = []
    for path in ("/c/alice/", "/c/nobody/", "/c/alice/issues"):
        b = _browse(run, path, user="bob")
        got.append((b.status, b.read_all()))
        b.close()
    assert {s for s, _ in got} == {404}
    assert len({body for _, body in got}) == 1              # 남의 아이디와 없는 아이디가 같은 본문
    assert c.frames_of(relayproto.REQ) == []


def test_not_logged_in_redirects_to_login(run):
    b = _browse(run, "/c/alice/issues?q=1", cookie=False)
    assert (b.status, b.header("Location")) == (302, "/login?next=%2Fc%2Falice%2Fissues%3Fq%3D1")
    b.close()


def test_login_redirect_gets_the_base_prefix_from_the_server(run):
    with _server_with_base("/watchdog") as port:
        b = Raw(port, "GET", "/watchdog/c/alice/issues?q=1", [("Sec-Fetch-Site", "none")])
        assert (b.status, b.header("Location")) == (302, "/watchdog/login?next=%2Fc%2Falice%2Fissues%3Fq%3D1")
        b.close()


def test_uppercase_id_redirects_to_lowercase(run):
    b = _browse(run, "/c/Alice/x?y=1", cookie=False)        # 로그인 전에도 같은 응답
    assert (b.status, b.header("Location")) == (308, "/c/alice/x?y=1")
    b.close()
    c = _open(run, _ok())
    b = _browse(run, "/c/ALICE/x")                          # 로그인한 Alice 도 같은 308, 따라가면 열린다
    assert (b.status, b.header("Location")) == (308, "/c/alice/x")
    b.close()
    b = _browse(run, "/c/alice/x")
    assert b.status == 200
    b.close()
    assert len(c.frames_of(relayproto.REQ)) == 1            # 308 은 콘솔에 닿지 않았다


def test_no_link_is_503_owner_only(run):
    b = _browse(run, "/c/alice/")
    assert b.status == 503
    assert "이 콘솔은 지금 팀 서버에 이어져 있지 않다" in b.read_all().decode("utf-8")
    b.close()
    b = _browse(run, "/c/alice/", user="bob")               # 주인이 아니면 연결이 있든 없든 404
    assert b.status == 404
    b.close()


def _deny_lines():
    try:
        return [ln.split(" ", 1)[1] for ln in open(relay.log_path(), encoding="utf-8").read().splitlines() if " deny " in ln]
    except OSError:
        return []


def test_gate_refusals_leave_a_deny_line(run):              # 이슈 #20064 — 콘솔에 닿지 않은 거절도 relay.log 에 남는다
    b = _browse(run, "/c/alice/issues/9/talk/img?sid=SECRET", site="same-origin",
                headers=[("Sec-Fetch-Mode", "no-cors"), ("Sec-Fetch-Dest", "image")])
    assert b.status == 403
    b.close()
    b = _browse(run, "/c/alice/issues")                       # 콘솔 연결 없음
    assert b.status == 503
    b.close()
    b = _browse(run, "/c/alice/issues", user="bob")           # 로그인 차례(⑤)의 404 는 남기지 않는다
    assert b.status == 404
    b.close()
    assert wait_until(lambda: len(_deny_lines()) >= 2)
    assert _deny_lines() == ["alice deny GET /issues 403 site=same-origin mode=no-cors dest=image noref",
                             "alice deny GET /issues 503 no_link"]
    assert "SECRET" not in open(relay.log_path(), encoding="utf-8").read()


def test_switch_off_is_404(run_off):
    b = _browse(run_off, "/c/alice/issues")
    assert b.status == 404
    assert json.loads(b.read_all())["error"] == "reserved"
    b.close()


def test_switch_off_makes_icons_404_too(run):               # F5 — 스위치 꺼짐이 문지기의 첫 단계
    path = "/c/alice/assets/console-icon-192.png"
    b = Raw(run.port, "GET", path, [("Sec-Fetch-Site", "none")])
    assert b.status == 200
    b.close()
    run.set_enabled(False)
    b = Raw(run.port, "GET", path, [("Sec-Fetch-Site", "none")])
    assert b.status == 404 and json.loads(b.read_all())["error"] == "reserved"
    b.close()


def test_other_origin_is_403_and_never_reaches_the_console(run):
    c = _open(run, _ok())
    b = _browse(run, "/c/alice/x", site=None)               # 머리 없음
    assert b.status == 403
    b.close()
    b = _browse(run, "/c/alice/x", method="POST", site="cross-site",
                headers=[("Sec-Fetch-Mode", "navigate"), ("Content-Length", "0")])
    assert b.status == 403
    b.close()
    assert c.frames_of(relayproto.REQ) == []


def test_forward_get_signed_and_stripped(run):             # A7
    seen = []

    def fn(c, sid, req):
        seen.append((sid, req, c.verifies(sid, req)))
        c.respond(sid, 200, [("Content-Length", "2")], b"ok")
    _open(run, fn)
    b = _browse(run, "/c/alice/issues/12", headers=[("Authorization", "Bearer t")])
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    (sid, req, verified), = seen
    assert verified is True
    assert (req["method"], req["target"], req["prefix"], req["login"], req["user_id"], req["body"]) == \
        ("GET", "/issues/12", "/c/alice", "alice", run.alice, "none")
    names = {k.lower() for k, _ in req["headers"]}
    assert not names & {"cookie", "authorization"}


def test_talk_mine_get_and_drawer_post_pass_the_relay(run):
    """#20071 12절 20 — 대화 면이 새로 쓰는 내 글 목록 GET 과 서랍 차례 저장 POST(폼 토큰)는 같은 출처(접두 아래 Referer)라
    다른 대화 POST 처럼 문지기를 지나 콘솔로 그대로 간다(경로별 거르개는 없다)."""
    seen = []

    def fn(c, sid, req):
        seen.append((req["method"], req["target"]))
        sids.append(sid)
        c.respond(sid, 200, [("Content-Length", "2")], b"ok")
    sids = []
    c = _open(run, fn)
    ref = [("Referer", "https://h/c/alice/issues/7/talk")]
    b = _browse(run, "/c/alice/issues/7/talk/mine?v=1:2:3", site="same-origin", headers=ref)
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    form = b"token=tok&order=%5B%22last%22%5D"
    b = _browse(run, "/c/alice/talk/drawer", method="POST", site="same-origin",
                headers=ref + [("Content-Type", "application/x-www-form-urlencoded"), ("Content-Length", str(len(form)))],
                body=form)
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    assert seen == [("GET", "/issues/7/talk/mine?v=1:2:3"), ("POST", "/talk/drawer")]
    assert wait_until(lambda: c.body_of(sids[1]) == form, 10)
    # 같은 POST 라도 다른 사람 접두에서 시킨 것은 막는다(같은 검사)
    b = _browse(run, "/c/alice/talk/drawer", method="POST", site="same-origin",
                headers=[("Referer", "https://h/c/bob/x"), ("Content-Length", "0")])
    assert b.status == 403
    b.close()
    assert len(seen) == 2


def test_forward_keeps_the_query_and_root_target(run):
    seen = []
    _open(run, lambda c, sid, req: (seen.append(req["target"]), c.respond(sid, 204)))
    for path in ("/c/alice", "/c/alice/", "/c/alice/a/b?x=1&y=%2F"):
        b = _browse(run, path)
        b.read_all()
        b.close()
    assert seen == ["/", "/", "/a/b?x=1&y=%2F"]


def test_no_credentials_forwarded(run):                    # A7 골든
    seen = []

    def fn(c, sid, req):
        seen.append(req["headers"])
        c.respond(sid, 204)
    _open(run, fn)
    sent = [("Accept", "text/html"), ("Accept-Language", "ko"), ("User-Agent", "UA/1"),
            ("Authorization", "Bearer x"), ("X-Forwarded-For", "1.2.3.4"), ("X-Real-IP", "1.2.3.4"),
            ("Forwarded", "for=1.2.3.4"), ("Proxy-Authorization", "p"), ("X-Watchdog-Relay-Conn", "abc"),
            ("Keep-Alive", "timeout=5"), ("Te", "trailers"), ("Upgrade", "h2c"),
            ("Connection", "keep-alive, X-Hop"), ("X-Hop", "1"), ("X-Custom", "v")]
    b = _browse(run, "/c/alice/x", headers=sent)
    b.read_all()
    b.close()
    assert seen == [[["Accept", "text/html"], ["Accept-Language", "ko"], ["User-Agent", "UA/1"],
                     ["X-Custom", "v"], ["Sec-Fetch-Site", "none"], [relayproto.H_ORIGIN, ORIGIN]]]


def test_response_header_filter(run):                      # A9
    _open(run, _ok(headers=[("Set-Cookie", "a=b"), ("Strict-Transport-Security", "max-age=1"),
                            ("Cache-Control", "public, max-age=1000"), ("X-Keep", "1"),
                            ("Alt-Svc", "h3=:443"), ("Clear-Site-Data", '"cache"')]))
    b = _browse(run, "/c/alice/x")
    assert b.status == 200
    names = b.names()
    assert not {"set-cookie", "strict-transport-security", "alt-svc", "clear-site-data"} & set(names)
    assert [v for k, v in b.hlist if k.lower() == "cache-control"] == ["no-store"]
    assert b.header("X-Keep") == "1"
    b.close()


def test_nav_page_cache_heads_pass_through_the_relay(run):   # A9 예외(이슈 #20060 판 2)
    """콘솔이 쪽 이동 화면 머리(`NAV_CACHE` + `NAV_VARY`)를 낸 HTML 은 중계 끝까지 그 두 머리 그대로 간다."""
    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Length", "2"), ("Content-Type", "text/html; charset=utf-8"),
                             ("Cache-Control", relayproto.NAV_CACHE), ("Vary", relayproto.NAV_VARY)], b"ok")
    _open(run, fn)
    b = _browse(run, "/c/alice/issues")
    assert (b.status, b.read_all()) == (200, b"ok")
    assert [v for k, v in b.hlist if k.lower() == "cache-control"] == [relayproto.NAV_CACHE]
    assert [v for k, v in b.hlist if k.lower() == "vary"] == [relayproto.NAV_VARY]
    b.close()


def test_response_header_injection_is_dropped(run):
    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Length", "0"), ("X-Evil", "a\r\nSet-Cookie: x=1"), ("X-Wide", "한글"),
                             ("Bad Name", "v"), ("X-Fine", "yes")])
    _open(run, fn)
    b = _browse(run, "/c/alice/x")
    assert b.status == 200
    assert b.header("X-Fine") == "yes"
    assert not {"x-evil", "x-wide", "bad name", "set-cookie"} & set(b.names())
    b.close()


def test_console_location_not_double_prefixed(run):
    """콘솔이 이미 접두를 붙인 `Location` 을 서버가 또 붙이지 않는다(`send_raw_header`) — 서버 접두 `/watchdog`."""
    c = _open(run, lambda c, sid, req: c.respond(sid, 302, [("Location", "/watchdog/c/alice/issues/12"),
                                                           ("Content-Length", "0")]))
    cookie = run.login(run.alice).cookie
    with _server_with_base("/watchdog") as port:
        b = Raw(port, "POST", "/watchdog/c/alice/issues", [
            ("Cookie", cookie), ("Sec-Fetch-Site", "same-origin"), ("Referer", "https://h/watchdog/c/alice/issues"),
            ("Content-Length", "0")])
        assert (b.status, b.header("Location")) == (302, "/watchdog/c/alice/issues/12")
        b.close()
    assert c.frames_of(relayproto.REQ)


def test_stream_without_length_passes_chunks(run):
    gate_open = threading.Event()

    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Type", "text/event-stream")], chunks=[b"A" * 10], end=False)
        assert gate_open.wait(10)
        c.chan.send(relayproto.RESP_BODY, sid, b"B" * 10)
        c.chan.send(relayproto.RESP_END, sid)
    _open(run, fn)
    b = _browse(run, "/c/alice/events")
    assert b.status == 200 and b.header("Content-Length") is None
    got = b.recv_some()
    while got and len(got) < 10:
        got += b.recv_some()
    assert got == b"A" * 10                                  # 첫 조각이 둘째가 오기 전에 도착했다
    gate_open.set()
    assert got + b.read_all() == b"A" * 10 + b"B" * 10       # 닫힘으로 끝
    b.close()


def test_post_body_streamed_with_window(run):
    size = 3 * 1024 * 1024
    data = os.urandom(size)
    seen = []

    def fn(c, sid, req):
        seen.append(req)
        assert wait_until(lambda: c.ended(sid), 20)
        c.respond(sid, 200, [("Content-Length", "2")], b"ok")
    c = _open(run, fn, auto_window=False)
    b = _browse(run, "/c/alice/upload", method="POST", headers=[("Content-Length", str(size))], read_head=False)
    sender = threading.Thread(target=lambda: b.sock.sendall(data), daemon=True)
    sender.start()
    assert wait_until(lambda: len(c.body_of(1)) >= relayproto.WINDOW, 10)
    time.sleep(0.4)
    assert len(c.body_of(1)) == relayproto.WINDOW            # 창을 안 열어 주면 512 KiB 에서 선다
    c.auto_window = True
    c.give_window(1, relayproto.WINDOW)
    b.read_head()
    assert (b.status, b.read_all()) == (200, b"ok")
    sender.join(10)
    b.close()
    assert c.body_of(1) == data
    assert seen[0]["body"] == f"length:{size}"               # 서명에 들어간 본문 길이


def test_chunked_request_is_411(run):
    c = _open(run, _ok())
    b = _browse(run, "/c/alice/x", method="POST", headers=[("Transfer-Encoding", "chunked")], body=b"0\r\n\r\n")
    assert b.status == 411
    b.close()
    assert c.frames_of(relayproto.REQ) == []


def test_resp_head_timeout_504(run, monkeypatch):
    monkeypatch.setattr(relayproto, "RESP_HEAD_TIMEOUT", 1)
    c = _open(run)                                           # 콘솔이 침묵한다
    t0 = time.monotonic()
    b = _browse(run, "/c/alice/slow")
    assert b.status == 504
    b.close()
    assert time.monotonic() - t0 < 10
    assert wait_until(lambda: c.frames_of(relayproto.CANCEL))
    assert json.loads(c.frames_of(relayproto.CANCEL)[0][2])["why"] == "timeout"


def test_33rd_stream_is_503(run):
    c = _open(run)
    cookie = run.login(run.alice).cookie
    conns = []
    try:
        for i in range(relayproto.MAX_STREAMS):
            conns.append(Raw(run.port, "GET", f"/c/alice/s{i}", [("Cookie", cookie), ("Sec-Fetch-Site", "none")],
                             read_head=False))
        assert wait_until(lambda: len(c.frames_of(relayproto.REQ)) == relayproto.MAX_STREAMS, 10)
        b = Raw(run.port, "GET", "/c/alice/over", [("Cookie", cookie), ("Sec-Fetch-Site", "none")])
        assert b.status == 503
        b.close()
        assert len(c.frames_of(relayproto.REQ)) == relayproto.MAX_STREAMS
        assert wait_until(lambda: "alice deny GET /over 503 busy" in "\n".join(_deny_lines()))   # 이슈 #20064
    finally:
        for x in conns:
            x.close()


def test_parallel_requests_leave_in_stream_order(run, monkeypatch):      # 이슈 #20053 — 콘솔은 본 번호 이하를 재전송으로 거절한다
    real, n = relayproto.sign, 24

    def uneven(key, **f):                                    # 앞 번호일수록 서명이 늦다 — 번호와 REQ 가 묶이지 않으면 뒤집힌다
        time.sleep(0.02 if f["stream"] % 2 else 0)
        return real(key, **f)
    monkeypatch.setattr(relayproto, "sign", uneven)
    c = _open(run, _ok())
    cookie = run.login(run.alice).cookie
    codes = []

    def one(i):
        b = Raw(run.port, "GET", f"/c/alice/p{i}", [("Cookie", cookie), ("Sec-Fetch-Site", "none")])
        codes.append(b.status)
        b.close()
    ts = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert codes == [200] * n
    assert [f[1] for f in c.frames_of(relayproto.REQ)] == list(range(1, n + 1))


def test_slow_upload_does_not_hold_other_requests(run):      # 이슈 #20053 — 순서를 묶는 잠금은 본문을 기다리지 않는다
    def fn(c, sid, req):
        if req["method"] == "GET":
            c.respond(sid, 200, [("Content-Length", "2")], b"ok")
    c = _open(run, fn)
    up = _browse(run, "/c/alice/upload", method="POST", headers=[("Content-Length", "1000000")],
                 body=b"x" * relayproto.MAX_PAYLOAD, read_head=False)
    assert wait_until(lambda: len(c.body_of(1)) == relayproto.MAX_PAYLOAD)          # 올리기는 시작했고 나머지 본문이 안 온다
    t0 = time.monotonic()
    b = _browse(run, "/c/alice/quick")
    assert b.status == 200 and time.monotonic() - t0 < 5
    b.close()
    up.close()


def test_stalled_req_send_still_counts_toward_the_limit():   # 이슈 #20053 — REQ 보내기가 막혀도 기다리는 요청은 32 를 안 넘는다
    go = threading.Event()

    class Stalled(FakeChan):
        def send(self, kind, stream, payload=b""):
            assert go.wait(20)
            super().send(kind, stream, payload)
    chan = Stalled()
    link = claim(1, 1, chan=chan)
    ts = [threading.Thread(target=link.open_stream, args=(lambda sid: b"{}",), daemon=True)
          for _ in range(relayproto.MAX_STREAMS)]
    for t in ts:
        t.start()
    try:
        assert wait_until(lambda: len(link.streams) + link._opening == relayproto.MAX_STREAMS)
        with pytest.raises(relay.Busy):
            link.open_stream(lambda sid: b"{}")
    finally:
        go.set()
    for t in ts:
        t.join(10)
    assert [s for _, s, _ in chan.sent] == list(range(1, relayproto.MAX_STREAMS + 1)) and link._opening == 0


def test_req_head_too_big_is_431_and_frees_the_slot(run):
    c = _open(run, _ok())
    b = _browse(run, "/c/alice/x", headers=[(f"X-Big-{i}", "v" * 30000) for i in range(3)])
    assert b.status == 431
    b.close()
    assert wait_until(lambda: relay.HUB.get(run.alice).streams == {})
    b = _browse(run, "/c/alice/y")                           # 건너뛴 번호 뒤에도 다음 요청은 그대로 간다
    assert b.status == 200
    b.close()
    assert len(c.frames_of(relayproto.REQ)) == 1


def test_browser_leave_sends_cancel(run):                   # 리뷰 초점 5
    chunk = b"x" * 32768

    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Type", "application/octet-stream")], chunks=[], end=False)
        for _ in range(300):
            try:
                c.chan.send(relayproto.RESP_BODY, sid, chunk)
            except relayproto.Closed:
                return
            time.sleep(0.01)
    c = _open(run, fn)
    b = _browse(run, "/c/alice/big")
    assert b.status == 200
    b.recv_some()
    b.close()                                                 # 응답 중간에 브라우저가 떠난다
    assert wait_until(lambda: c.frames_of(relayproto.CANCEL), 8)
    assert json.loads(c.frames_of(relayproto.CANCEL)[0][2]) == {"why": "gone"}


def test_response_body_acks_reach_the_console(run):         # Stream.consumed — 안 부르면 서버가 가짜 bad_body 로 끊는다
    part = b"y" * relayproto.MAX_PAYLOAD

    def fn(c, sid, req):
        c.respond(sid, 200, [], chunks=[part] * 8, end=False)           # 창(512 KiB)을 꽉 채운다
        assert wait_until(lambda: c.frames_of(relayproto.K_WINDOW), 10)
        for _ in range(4):
            c.chan.send(relayproto.RESP_BODY, sid, part)
        c.chan.send(relayproto.RESP_END, sid)
    c = _open(run, fn)
    b = _browse(run, "/c/alice/dl")
    assert len(b.read_all()) == 12 * relayproto.MAX_PAYLOAD
    b.close()
    assert c.frames_of(relayproto.CANCEL) == []
    assert sum(struct.unpack(">I", f[2])[0] for f in c.frames_of(relayproto.K_WINDOW)) >= relayproto.ACK_EVERY


def test_console_cancel_before_head_is_502(run):
    _open(run, lambda c, sid, req: c.chan.send(relayproto.CANCEL, sid, b'{"why":"nope"}'))
    b = _browse(run, "/c/alice/x")
    assert b.status == 502
    b.close()


def test_link_drop_before_head_is_502(run):
    _open(run, lambda c, sid, req: c.sock.shutdown(socket.SHUT_RDWR))
    b = _browse(run, "/c/alice/x")
    assert b.status == 502
    b.close()


def test_link_drop_mid_body_ends_the_response(run):
    def fn(c, sid, req):
        c.respond(sid, 200, [], chunks=[b"part"], end=False)
        time.sleep(0.2)
        c.sock.shutdown(socket.SHUT_RDWR)
    _open(run, fn)
    b = _browse(run, "/c/alice/x")
    assert b.status == 200
    got, reset = _drain(b)                                   # 깨끗한 EOF 가 아니라 RST — 잘린 본문이 다 받은 것으로 안 보인다
    assert reset and b"part".startswith(got)
    b.close()


def test_icons_without_login(run):
    c = _open(run, _ok())
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in relay.ICON_NAMES:
        b = _browse(run, f"/c/alice/assets/{name}", cookie=False, site=None)
        assert b.status == 200
        assert b.header("Content-Type") == relay.ICON_TYPES[name]
        assert "set-cookie" not in b.names()
        with open(os.path.join(wd, "assets", name), "rb") as f:
            assert b.read_all() == f.read()
        b.close()
    assert c.frames_of(relayproto.REQ) == []                  # 콘솔 프레임 0


def test_icon_names_match_console():                         # A19 — 서버는 콘솔을 싣지 않아 시험이 대조한다
    import console
    want = {n: t for n, (t, _) in console.ASSET_STATIC.items() if n.startswith("console-icon")}
    assert set(relay.ICON_NAMES) == set(want)
    assert relay.ICON_TYPES == want


def test_other_assets_are_not_icons(run):
    b = _browse(run, "/c/alice/assets/msr.woff2", cookie=False, site=None)
    assert b.status == 302                                    # 아이콘이 아니면 로그인을 거친다
    b.close()


def test_relay_log_line_has_no_query(run):
    _open(run, _ok())
    b = _browse(run, "/c/alice/perm/SECRETKEY?x=1")
    assert b.status == 200
    b.read_all()
    b.close()

    def lines():
        try:
            return [ln for ln in open(relay.log_path(), encoding="utf-8").read().splitlines() if " req " in ln]
        except OSError:
            return []
    assert wait_until(lines)
    line = lines()[-1]
    assert "/perm" in line and "GET" in line
    assert "SECRETKEY" not in line and "x=1" not in line
    assert line.endswith(" 200 2")                            # 상태와 응답 바이트


def test_gate_unexpected_error_is_503_not_a_dropped_socket(run, monkeypatch):
    def boom(headers):
        raise RuntimeError("boom")
    monkeypatch.setattr(relay.webauth, "session_ident", boom)
    b = _browse(run, "/c/alice/x")
    assert b.status == 503
    b.close()


@pytest.mark.parametrize("path,base,shown", [
    ("/c/alice/perm/SECRETKEY", "", "/c/alice/perm"),
    ("/watchdog/c/alice/perm/SECRETKEY/more", "/watchdog", "/watchdog/c/alice/perm"),
    ("/c/alice", "", "/c/alice"),
    ("/c/alice/", "", "/c/alice/"),
    ("/api/v1/health", "", "/api/v1/health"),
    ("/login", "", "/login"),
])
def test_log_path_keeps_only_the_first_segment_under_c(path, base, shown):   # F6
    assert app.log_path(path, base) == shown


@pytest.mark.parametrize("path,base,shown", [
    ("//c/alice/perm/SECRETKEY", "", "//c/alice/perm"),
    ("/watchdog//c/alice/perm/SECRETKEY", "/watchdog", "/watchdog//c/alice/perm"),
    ("/watchdog///c/alice/perm/SECRETKEY/answer", "/watchdog", "/watchdog///c/alice/perm"),
    ("//watchdog/c/alice/perm/SECRETKEY", "/watchdog", "//watchdog/c/alice/perm"),
    ("//watchdog//c/alice/perm/SECRETKEY", "/watchdog", "//watchdog//c/alice/perm"),
    ("//login", "", "//login"),
    ("//", "", "//"),
    ("", "", ""),
])
def test_log_path_hides_the_perm_key_behind_doubled_slashes(path, base, shown):   # 이슈 #20127 — 404 줄에 승인 키가 남았다
    assert app.log_path(path, base) == shown


def test_stderr_log_never_carries_the_perm_key(run, capsys):                # F6 — journald 에 키가 남지 않는다
    _open(run, _ok())
    for cookie in (False, True):
        b = _browse(run, "/c/alice/perm/SECRETKEY?k=QUERYKEY", cookie=cookie)
        b.read_all()
        b.close()
    seen = []

    def two_lines():
        seen.append(capsys.readouterr().err)
        return "".join(seen).count("GET /c/alice/perm -> raw") >= 2
    assert wait_until(two_lines, 5)                           # 로그 줄이 나왔고(첫 마디까지는 남는다)
    err = "".join(seen)
    assert "SECRETKEY" not in err and "QUERYKEY" not in err   # 키는 남지 않았다


# ── _browser_gone: select.select 의 fd 1024 한계(거짓 「떠남」)를 poll 로 피했다 ─────────────────

class _Conn:
    def __init__(self, sock):
        self.connection = sock


def _pair():
    a, b = socket.socketpair()
    return a, b


def test_browser_gone_idle_socket_is_false():
    a, b = _pair()
    try:
        assert relay._browser_gone(_Conn(a)) is False
        b.sendall(b"x")                                        # 읽을 것이 있어도 EOF 가 아니면 떠난 게 아니다
        assert relay._browser_gone(_Conn(a)) is False
    finally:
        a.close()
        b.close()


def test_browser_gone_peer_closed_is_true():
    a, b = _pair()
    try:
        b.close()
        assert relay._browser_gone(_Conn(a)) is True
    finally:
        a.close()


def test_browser_gone_high_fd_is_not_a_false_gone():
    import resource
    soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 1100
    if soft != resource.RLIM_INFINITY and soft <= target:
        pytest.skip("RLIMIT_NOFILE 이 낮아 fd 1100 을 못 만든다")
    a, b = _pair()
    high = None
    try:
        high = os.dup2(a.fileno(), target)
        sock = socket.socket(fileno=high)
        assert sock.fileno() >= 1024
        try:
            assert relay._browser_gone(_Conn(sock)) is False
            b.close()
            assert relay._browser_gone(_Conn(sock)) is True
        finally:
            sock.close()
            high = None
    finally:
        if high is not None:
            os.close(high)
        a.close()
        b.close()


# ══ #20059 판 1 — 표 장부가 죽는 자리 ════════════════════════════════

def _ticket_of(client, user, prefix="/c/alice/~"):
    """클라이언트 쿠키의 세션 해시로 표를 낸다."""
    from server import relayticket, webauth
    ident = webauth.session_ident({"Cookie": client.cookie})
    assert ident is not None and ident[0] == user
    return relayticket.BOOK.issue(ident[2], user, ident[1], prefix, time.time())


def _alive(t):
    from server import relayticket
    return relayticket.BOOK.get(t.value, time.time()) is not None


def test_ticket_hooks_drop(run):
    from server import relayticket, webauth
    r = run
    a1, a2 = r.login(r.alice), r.login(r.alice)
    t1, t2 = _ticket_of(a1, r.alice), _ticket_of(a2, r.alice)
    assert t1.value != t2.value and _alive(t1) and _alive(t2)
    # 로그아웃 — 그 쿠키 세션의 표만 죽는다
    cookie = a1.cookie.split("=", 1)[1]
    assert webauth.session_alive(webauth._hash(cookie)) is True
    webauth.logout(r.conn, cookie)
    assert not _alive(t1) and _alive(t2)
    assert webauth.session_alive(webauth._hash(cookie)) is False
    # 사람 꺼짐
    relay.on_person_off(r.alice)
    assert not _alive(t2)
    # 허용 행을 지우는 길
    r.grant(r.alice, r.tid_a)
    t3 = _ticket_of(a2, r.alice)
    assert relay.revoke_grant(r.conn, r.alice) is True and not _alive(t3)
    # 허용 토큰 폐기
    r.grant(r.alice, r.tid_a)
    t4 = _ticket_of(a2, r.alice)
    relay.on_token_revoked(r.tid_a)
    assert not _alive(t4)
    # 스위치 꺼짐 — 모든 사람의 표
    t5, tb = _ticket_of(a2, r.alice), _ticket_of(r.login(r.bob), r.bob, "/c/bob/~")
    r.set_enabled(False)
    relay.on_setting_saved(relay.ENABLED_KEY)
    assert not _alive(t5) and not _alive(tb)
    assert relayticket.BOOK.get(t5.value, 0) is None


def test_ticket_grant_other_token_drops_but_same_token_keeps(run):
    r = run
    a = r.login(r.alice)
    r.grant(r.alice, r.tid_a)
    t = _ticket_of(a, r.alice)
    assert r.grant(r.alice, r.tid_a) is False and _alive(t)  # 바뀐 게 없으면 산다
    tid2, _ = conntoken.issue(r.conn, r.alice, "노트북")
    assert r.grant(r.alice, tid2) is True and not _alive(t)


# ══ #20059 판 1 — 문지기가 격리 경로에 표를 내고 표로 온 요청을 넘긴다 ════════════════

_ISO = "/code/r/m/preview/"
_NAV = [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe")]
_SUB = [("Sec-Fetch-Mode", "no-cors"), ("Sec-Fetch-Dest", "style")]


def _issue_by_nav(r, user="alice", path=None):
    """로그인한 브라우저가 격리 경로로 이동 → 문지기가 내준 표 값."""
    login = "alice" if user == "alice" else "bob"
    b = _browse(r, path or f"/c/{login}{_ISO}i.html", user=user, headers=_NAV)
    assert b.status == 302, b.status
    loc = b.header("Location")
    b.close()
    m = re.fullmatch(rf"/c/{login}/~([0-9a-f]{{32}}){re.escape(_ISO)}i\.html", loc)
    assert m, loc
    return m.group(1)


def test_isolated_navigation_redirects_to_ticket(run):
    c = _open(run, _ok())
    b = _browse(run, f"/c/alice{_ISO}i.html", headers=_NAV)
    assert b.status == 302
    assert re.fullmatch(rf"/c/alice/~[0-9a-f]{{32}}{re.escape(_ISO)}i\.html", b.header("Location"))
    assert b.header("Cache-Control") == "no-store"
    assert b.read_all() == b""
    b.close()
    b = _browse(run, f"/c/alice{_ISO}i.html?x=1", headers=_NAV)           # 질의는 표 주소 뒤에 그대로
    assert b.status == 302 and b.header("Location").endswith(f"{_ISO}i.html?x=1")
    b.close()
    assert c.frames_of(relayproto.REQ) == []                               # 이동 둘은 콘솔에 닿지 않았다
    b = _browse(run, f"/c/alice{_ISO}a.css", headers=_SUB)                 # 이동이 아니면 표 없이 지금처럼 넘긴다
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    assert len(c.frames_of(relayproto.REQ)) == 1


def test_ticket_subresource_without_cookie_is_forwarded(run):
    from server import relayticket
    seen = []

    def fn(c, sid, req):
        seen.append((req, c.verifies(sid, req)))
        c.respond(sid, 200, [("Content-Length", "2")], b"ok")
    _open(run, fn)
    t = _issue_by_nav(run)
    b = _browse(run, f"/c/alice/~{t}{_ISO}a.css?v=2", cookie=False, site="cross-site",
                headers=_SUB + [("X-Watchdog-Relay-Viewer", "forged"), ("X-Watchdog-Relay-Ticket", "forged")])
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    (req, verified), = seen
    assert verified is True
    assert req["target"] == f"{_ISO}a.css?v=2"
    assert (req["user_id"], req["login"], req["prefix"]) == (run.alice, "alice", "/c/alice")
    ticket = relayticket.BOOK.get(t, time.time())
    got = [[k, v] for k, v in req["headers"] if k.lower().startswith("x-watchdog-relay-")]
    assert got == [[relayproto.H_TICKET, t], [relayproto.H_VIEWER, ticket.viewer],    # 브라우저가 실은 가짜는 지워졌다
                   [relayproto.H_ORIGIN, ORIGIN]]
    assert not {k.lower() for k, _ in req["headers"]} & {"cookie"}


def test_ticket_rejects(run, monkeypatch):
    from server import relayticket
    c = _open(run, _ok())
    t = _issue_by_nav(run)
    tb = _issue_by_nav(run, user="bob")
    sub = dict(cookie=False, site="cross-site", headers=_SUB)
    for path in (f"/c/alice/~{'0' * 32}{_ISO}a.css",                       # 낡은(없는) 표
                 f"/c/alice/~{tb}{_ISO}a.css",                               # bob 의 표를 alice 주소로
                 f"/c/alice/~{t}{_ISO}../../issues",                         # 앞부분 밖
                 f"/c/alice/~{t}{_ISO}%2e%2e/%2e%2e/issues",
                 f"/c/alice/~{t}/code/r/m/other/a.css"):                     # 다른 앞부분
        b = _browse(run, path, **sub)
        assert b.status == 404, path
        b.close()
    b = _browse(run, f"/c/alice/~{t}{_ISO}a.css", method="POST", cookie=False, site="cross-site",
                headers=[("Content-Length", "0")])                           # `/code/` 앞부분의 POST
    assert b.status == 405
    b.close()
    # 60초가 지난 표는 세션이 살았나 다시 본다 — 죽었으면 그 세션의 표를 버리고 404
    relayticket.BOOK.get(t, time.time()).checked = time.time() - 61
    monkeypatch.setattr(relay.webauth, "session_alive", lambda h: False)
    b = _browse(run, f"/c/alice/~{t}{_ISO}a.css", **sub)
    assert b.status == 404
    b.close()
    assert relayticket.BOOK.get(t, time.time()) is None
    assert c.frames_of(relayproto.REQ) == []


def test_ticket_post_allowed_only_under_show(run):
    seen = []
    _open(run, lambda c, sid, req: (seen.append(req["target"]), c.respond(sid, 204)))
    b = _browse(run, "/c/alice/show/k1/i.html", headers=_NAV)
    loc = b.header("Location")
    b.close()
    t = re.fullmatch(r"/c/alice/~([0-9a-f]{32})/show/k1/i\.html", loc).group(1)
    b = _browse(run, f"/c/alice/~{t}/show/k1/act", method="POST", cookie=False, site="cross-site",
                headers=[("Content-Length", "0"), ("Sec-Fetch-Mode", "cors"), ("Sec-Fetch-Dest", "empty")])
    assert b.status == 204
    b.close()
    assert seen == ["/show/k1/act"]


def test_ticket_top_document_needs_login(run):
    c = _open(run, _ok())
    t = _issue_by_nav(run)
    doc = [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")]
    b = _browse(run, f"/c/alice/~{t}{_ISO}i.html?q=1", cookie=False, site="none", headers=doc)
    assert b.status == 302
    assert b.header("Location").startswith("/login?next=")
    assert t not in b.header("Location")                                     # 표를 로그인 주소에 싣지 않는다
    b.close()
    b = _browse(run, f"/c/alice/~{t}{_ISO}i.html", user="bob", headers=doc)  # 남의 세션
    assert b.status == 404
    b.close()
    assert c.frames_of(relayproto.REQ) == []
    b = _browse(run, f"/c/alice/~{t}{_ISO}i.html", headers=doc)              # alice 의 다른 세션 → 그 세션의 새 표
    assert b.status == 302
    m = re.fullmatch(rf"/c/alice/~([0-9a-f]{{32}}){re.escape(_ISO)}i\.html", b.header("Location"))
    assert m and m.group(1) != t
    b.close()
    b = _browse(run, f"/c/alice/~{'0' * 32}{_ISO}i.html", headers=doc)       # 낡은 표 + 로그인한 최상위 문서 → 새 표
    assert b.status == 302 and re.fullmatch(rf"/c/alice/~[0-9a-f]{{32}}{re.escape(_ISO)}i\.html",
                                            b.header("Location"))
    b.close()
    b = _browse(run, f"/c/alice/~{'0' * 32}{_ISO}i.html", cookie=False, headers=doc)   # 로그인 없으면 404
    assert b.status == 404
    b.close()
    assert c.frames_of(relayproto.REQ) == []


def test_ticket_without_fetch_dest_is_treated_as_document(run):   # 리뷰 초점 1 — Sec-Fetch-* 를 안 싣는 브라우저
    c = _open(run, _ok())
    t = _issue_by_nav(run)
    for dest in (None, ""):
        h = [] if dest is None else [("Sec-Fetch-Dest", dest)]
        b = _browse(run, f"/c/alice/~{t}{_ISO}i.html", cookie=False, site=None, headers=h)
        assert b.status == 302, dest
        assert b.header("Location").startswith("/login?next=")
        b.close()
    b = _browse(run, f"/c/alice/~{t}{_ISO}i.html", user="bob", site=None)   # 남의 세션이면 404
    assert b.status == 404
    b.close()
    assert c.frames_of(relayproto.REQ) == []


def test_ticket_top_document_same_session_is_forwarded(run):
    c = _open(run, _ok())
    cl = run.login(run.alice)
    b = Raw(run.port, "GET", f"/c/alice{_ISO}i.html",
            [("Sec-Fetch-Site", "none"), ("Cookie", cl.cookie)] + [("Sec-Fetch-Mode", "navigate"),
                                                                   ("Sec-Fetch-Dest", "document")])
    loc = b.header("Location")
    b.close()
    b = Raw(run.port, "GET", loc, [("Sec-Fetch-Site", "none"), ("Cookie", cl.cookie),
                                   ("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")])
    assert (b.status, b.read_all()) == (200, b"ok")
    b.close()
    assert len(c.frames_of(relayproto.REQ)) == 1


def test_browser_ticket_headers_are_stripped(run):
    seen = []

    def fn(c, sid, req):
        seen.append(req["headers"])
        c.respond(sid, 204)
    _open(run, fn)
    b = _browse(run, "/c/alice/x", headers=[("X-Watchdog-Relay-Ticket", "forged"),
                                            ("X-Watchdog-Relay-Viewer", "forged")])
    b.read_all()
    b.close()
    (h,) = seen
    assert [k for k, _ in h if k.lower().startswith("x-watchdog-relay-")] == [relayproto.H_ORIGIN]   # 가짜 표·viewer 는 없다


@pytest.mark.parametrize("path,shown", [
    ("/c/alice/~" + "a" * 32 + "/code/r/m/preview/a.css", "/c/alice/~/code"),
    ("/c/alice/~" + "a" * 32, "/c/alice/~"),
    ("/c/alice/~" + "a" * 32 + "/", "/c/alice/~/"),
])
def test_log_path_hides_the_ticket(path, shown):
    assert app.log_path(path) == shown
    assert app.log_path("/watchdog" + path, "/watchdog") == "/watchdog" + shown


def test_ticket_not_in_logs(run, capsys):
    _open(run, _ok())
    t = _issue_by_nav(run)
    b = _browse(run, f"/c/alice/~{t}{_ISO}a.css", cookie=False, site="cross-site", headers=_SUB)
    assert b.status == 200
    b.read_all()
    b.close()

    def lines():
        try:
            return [ln for ln in open(relay.log_path(), encoding="utf-8").read().splitlines() if " req " in ln]
        except OSError:
            return []
    assert wait_until(lines)
    assert t not in "\n".join(lines())
    assert lines()[-1].split(" req ", 1)[1].startswith("GET /code ")
    seen = []

    def logged():
        seen.append(capsys.readouterr().err)
        return "GET /c/alice/~/code -> raw" in "".join(seen)
    assert wait_until(logged, 5)
    assert t not in "".join(seen)
    assert t not in app.log_path(f"/c/alice/~{t}{_ISO}a.css")


# ══ #20059 판 1 — 표 주소의 확인 요청(OPTIONS)과 동시 24 상한 ════════════════

def _preflight(r, path, method="GET", req_headers="content-type", origin="null"):
    h = [("Origin", origin), ("Access-Control-Request-Method", method)]
    if req_headers is not None:
        h.append(("Access-Control-Request-Headers", req_headers))
    return Raw(r.port, "OPTIONS", path, h)


def test_options_route_row_is_accepted():
    h = lambda handler, req: None  # noqa: E731
    app.Route("OPTIONS", "/c/", h, prefix=True, raw=True, slot=True)      # ValueError 가 아니다
    with pytest.raises(ValueError):
        app.Route("PUT", "/c/", h, prefix=True, raw=True, slot=True)


def test_options_preflight_for_ticket(run):
    c = _open(run, _ok())
    t = _issue_by_nav(run)
    b = _preflight(run, f"/c/alice/~{t}{_ISO}a.css", req_headers="content-type, X-Ok, b@d")
    assert b.status == 204
    assert b.header("Access-Control-Allow-Origin") == "*"
    assert b.header("Access-Control-Allow-Methods") == "GET"
    assert b.header("Access-Control-Allow-Headers") == "content-type, X-Ok"   # 꼴이 틀린 이름은 버린다
    assert b.header("Access-Control-Max-Age") == "600"
    assert b.read_all() == b""
    b.close()
    b = _preflight(run, f"/c/ALICE/~{t}{_ISO}a.css")                          # 아이디는 소문자로 잰다(308 없이)
    assert b.status == 204
    b.close()
    b = _preflight(run, f"/c/alice/~{t}{_ISO}a.css", method="POST")           # `/code/` 앞부분은 GET 만 — 도우미의 405
    assert b.status == 405
    b.close()
    # `/show/` 앞부분은 GET, POST
    b = _browse(run, "/c/alice/show/k1/i.html", headers=_NAV)
    ts = re.fullmatch(r"/c/alice/~([0-9a-f]{32})/show/k1/i\.html", b.header("Location")).group(1)
    b.close()
    b = _preflight(run, f"/c/alice/~{ts}/show/k1/act", method="POST", req_headers=None)
    assert b.status == 204
    assert b.header("Access-Control-Allow-Methods") == "GET, POST"
    assert b.header("Access-Control-Allow-Headers") is None
    b.close()
    for path in (f"/c/alice{_ISO}a.css",                                       # 표 없는 경로
                 f"/c/alice/~{'0' * 32}{_ISO}a.css",                           # 낡은 표
                 f"/c/bob/~{t}{_ISO}a.css",                                    # 남의 아이디
                 f"/c/alice/~{t}{_ISO}../../issues",                           # 앞부분 밖
                 "/c/", "/nothing"):                                           # 행이 없는 경로도 404
        b = _preflight(run, path)
        assert b.status == 404, path
        assert b.header("Access-Control-Allow-Origin") is None
        b.close()
    run.set_enabled(False)                                                     # 스위치 꺼짐
    b = _preflight(run, f"/c/alice/~{t}{_ISO}a.css")
    assert b.status == 404 and json.loads(b.read_all())["error"] == "reserved"
    b.close()
    assert c.frames_of(relayproto.REQ) == []                                   # 콘솔에는 하나도 안 갔다


def test_ticket_streams_capped_at_24_then_wait(run, monkeypatch):          # 리뷰 초점 5
    hold = {}                                                                  # 대상 → 풀어 줄 사건

    def fn(c, sid, req):
        if "/h" in req["target"]:
            ev = hold.setdefault(req["target"], threading.Event())
            assert ev.wait(30)
        try:
            c.respond(sid, 200, [("Content-Length", "2")], b"ok")
        except relayproto.Closed:                                              # 시험이 끝나 콘솔이 먼저 닫혔다
            pass
    c = _open(run, fn)
    t = _issue_by_nav(run)
    sub = dict(cookie=False, site="cross-site", headers=_SUB, read_head=False)
    n = relayproto.TICKET_MAX_STREAMS
    conns = [_browse(run, f"/c/alice/~{t}{_ISO}h{i}", **sub) for i in range(n)]
    got = {}
    try:
        assert wait_until(lambda: len(c.frames_of(relayproto.REQ)) == n, 10)

        def late(name):
            b = _browse(run, f"/c/alice/~{t}{_ISO}{name}", **dict(sub, read_head=True))
            got[name] = (b.status, b.read_all(), time.monotonic())
            b.close()
        th = threading.Thread(target=late, args=("h25",), daemon=True)
        th.start()
        time.sleep(0.4)
        assert "h25" not in got and len(c.frames_of(relayproto.REQ)) == n     # 25번째는 기다린다
        t0 = time.monotonic()
        b = _browse(run, "/c/alice/quick")                                     # 그 사이 보통 요청은 바로 지난다
        assert (b.status, b.read_all()) == (200, b"ok") and time.monotonic() - t0 < 3
        b.close()
        assert wait_until(lambda: f"{_ISO}h0" in hold)
        freed = time.monotonic()
        hold[f"{_ISO}h0"].set()                                                # 하나가 끝나면 25번째가 열린다
        assert conns[0].read_head() is None and conns[0].status == 200
        assert wait_until(lambda: f"{_ISO}h25" in hold, 5)                     # 25번째가 콘솔에 닿았다(붙들린다)
        hold[f"{_ISO}h25"].set()
        th.join(10)
        assert got["h25"][:2] == (200, b"ok") and got["h25"][2] - freed < 5
        monkeypatch.setattr(relayproto, "TICKET_WAIT_SEC", 0.2)               # 붙든 채 기다림을 줄이면 503
        assert wait_until(lambda: f"{_ISO}h26" not in hold)
        conns.append(_browse(run, f"/c/alice/~{t}{_ISO}h26", **sub))           # 다시 24 를 채운다
        assert wait_until(lambda: f"{_ISO}h26" in hold, 5)
        t0 = time.monotonic()
        b = _browse(run, f"/c/alice/~{t}{_ISO}h27", **dict(sub, read_head=True))
        assert b.status == 503 and b.header("Retry-After") and time.monotonic() - t0 < 3
        b.close()
        assert f"{_ISO}h27" not in hold
    finally:
        for ev in list(hold.values()):
            ev.set()
        for x in conns:
            x.close()


def _ticket_waiter(link, res, wait=10):
    def go():
        try:
            link.open_stream(ticket=True, wait=wait)
            res.append("opened")
        except relay.Gone:
            res.append("gone")
        except relay.Busy:
            res.append("busy")
    th = threading.Thread(target=go, daemon=True)
    th.start()
    return th


def test_ticket_wait_capped_ends_gone_when_link_closes_and_normal_cap_stays_32():
    link = claim(1, 1)
    held = [link.open_stream(ticket=True) for _ in range(relayproto.TICKET_MAX_STREAMS)]
    res = []
    th = _ticket_waiter(link, res)
    time.sleep(0.2)
    assert res == []                                                           # 표 24 — 기다린다
    more = [link.open_stream() for _ in range(relayproto.MAX_STREAMS - relayproto.TICKET_MAX_STREAMS)]
    with pytest.raises(relay.Busy):                                            # 보통 요청은 32 에서 바로 Busy
        link.open_stream()
    with link._lk:                                                             # 보통 요청 하나가 자리를 잡는 중(32 에 센다)
        link._opening += 1
    held[0].release()                                                          # 표 자리는 났지만 깨어 보니 32 가 차 있다
    time.sleep(0.2)
    assert res == []                                                           # → Busy 가 아니라 남은 시간만큼 더 기다린다
    more[0].release()                                                          # 보통 스트림이 놓이면 그 자리를 받는다
    th.join(5)
    assert res == ["opened"]
    with link._lk:
        link._opening -= 1
    th = _ticket_waiter(link, res)
    time.sleep(0.2)
    assert res == ["opened"]                                                   # 다시 표 24 — 기다린다
    link.close("test", graceful=False)
    th.join(5)
    assert res == ["opened", "gone"]


def test_ticket_waits_for_the_32_cap_too():
    link = claim(1, 1)
    normal = [link.open_stream() for _ in range(relayproto.MAX_STREAMS)]       # 32 를 보통 스트림이 다 쥐었다
    t0 = time.monotonic()
    with pytest.raises(relay.Busy):                                            # 보통 요청은 바로 Busy
        link.open_stream()
    assert time.monotonic() - t0 < 0.1
    t0 = time.monotonic()
    with pytest.raises(relay.Busy):                                            # 표 요청은 기다린 끝에 Busy
        link.open_stream(ticket=True, wait=0.2)
    assert 0.15 < time.monotonic() - t0 < 2
    res = []
    th = _ticket_waiter(link, res)
    time.sleep(0.2)
    assert res == []                                                           # 32 가 차 있어 기다린다
    normal[0].release()                                                        # 보통 스트림 하나가 놓이면
    th.join(5)
    assert res == ["opened"] and len(link.streams) == relayproto.MAX_STREAMS   # 표 요청이 그 자리를 받는다


# ── 리뷰 Minor 묶음(이슈 #20014) ────────────────────────────────────

def _revoke_now(user_id):
    """훅이 그 자리에서 불린 것처럼 허용을 거둔다(서버 스레드에서 부르므로 DB 연결은 따로 연다)."""
    from server import db
    conn = db.connect()
    try:
        relay.revoke_grant(conn, user_id)
    finally:
        conn.close()


def test_unupgraded_link_close_sends_no_frame_and_is_not_served():    # 1 — 101 전에는 프레임을 하나도 안 쓴다
    chan = FakeChan()
    link = relay.HUB.claim(5, 1, "타워", chan, login="u5", prefix="/c/u5", conn_id="0" * 16, key=b"k" * 32)
    assert relay.HUB.get(5) is None                          # 101 전 연결에는 문지기가 REQ 를 싣지 않는다
    link.close("revoked")
    assert not chan.closed and chan.sent == []                # close 프레임을 안 썼다


def test_hook_before_101_is_a_plain_http_refusal(run, monkeypatch):    # 1 — 101 을 쓰기 전에 닫혔으면 HTTP 오류만
    r = run
    r.grant(r.alice, r.tid_a)
    real = relay._still_valid

    def hook_fires(link):
        _revoke_now(link.user_id)
        return real(link)
    monkeypatch.setattr(relay, "_still_valid", hook_fires)
    c = r.console(r.tok_a)
    assert c.status == 403 and c.body["error"] == "relay_not_allowed"


def test_hook_during_101_write_sends_no_close_frame_before_101(run, monkeypatch):   # 1 — 101 앞에 close 프레임이 끼지 않는다
    r = run
    r.grant(r.alice, r.tid_a)
    real = relay._write_101

    def hook_fires(handler, *a):
        _revoke_now(r.alice)
        return real(handler, *a)
    monkeypatch.setattr(relay, "_write_101", hook_fires)
    c = r.console(r.tok_a)                                   # 머리가 깨지면 여기서 던진다
    assert c.status == 101
    assert c.wait_closed(3)
    assert getattr(c.closed_exc, "code", None) == 1006       # close 프레임 없이 끊겼다(101 뒤에 쓸 일도 없었다)
    assert c.frames == []


class _StuckPingChan(FakeChan):
    """ping 보내기가 막히는 채널 — 보내기 잠금을 남이 쥐었거나 콘솔이 안 읽는 자리."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def ping(self):
        self.release.wait(10)

    def close(self, code=1000, reason=""):
        super().close(code, reason)
        self.release.set()


@pytest.mark.parametrize("rx_alive", [False, True])
def test_stuck_ping_does_not_stop_the_dead_check(monkeypatch, rx_alive):   # 2
    monkeypatch.setattr(relayproto, "PING_SEC", 0.1)
    monkeypatch.setattr(relayproto, "DEAD_SEC", 0.6)
    chan = _StuckPingChan()
    link = claim(6, 1, chan=chan)
    stop = threading.Event()
    if rx_alive:                                             # 콘솔이 보내기는 계속한다 — 그래도 ping 이 못 나가면 죽은 연결
        def feed():
            while not stop.is_set():
                chan.last_rx = time.monotonic()
                time.sleep(0.05)
        threading.Thread(target=feed, daemon=True).start()
    threading.Thread(target=link._timer, daemon=True).start()
    try:
        assert wait_until(lambda: link.closed, 4)
    finally:
        stop.set()
        chan.release.set()
        link.close("test", graceful=False)


def test_unread_counter_survives_concurrent_add_and_consume():       # 3 — 읽기 루프와 문지기가 함께 고친다
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)                              # 스레드를 자주 바꿔 읽고-고치고-쓰기 사이를 벌린다
    try:
        link = claim(8, 1)
        s = link.open_stream()
        s.head_seen = True
        base = 200_000
        for _ in range(base // 1000):
            link._dispatch(relayproto.RESP_BODY, s.id, b"x" * 1000)
        n = 20_000

        def add():
            for _ in range(n):
                link._dispatch(relayproto.RESP_BODY, s.id, b"x")

        def take():
            for _ in range(n):
                s.consumed(1)
        ts = [threading.Thread(target=add), threading.Thread(target=take)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
    finally:
        sys.setswitchinterval(old)
    assert s._unread == base


def _drain(b):
    """응답 끝까지 읽는다 → `(받은 것, 끊김이 RST 였나)` — 깨끗한 EOF 면 False."""
    out = b._buf
    b._buf = b""
    while True:
        try:
            got = b.sock.recv(65536)
        except ConnectionResetError:
            return out, True
        if not got:
            return out, False
        out += got


def test_console_cancel_mid_body_is_not_a_clean_end(run):           # 4 — 길이 없는 응답이 중간에 끊기면 RST
    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Type", "text/event-stream")], chunks=[b"part"], end=False)
        time.sleep(0.2)
        c.chan.send(relayproto.CANCEL, sid, b'{"why":"stop"}')
    _open(run, fn)
    b = _browse(run, "/c/alice/events")
    assert b.status == 200 and b.header("Content-Length") is None
    _, reset = _drain(b)
    b.close()
    assert reset


def test_normal_end_without_length_is_a_clean_end(run):             # 4 — 정상 RESP_END 는 그대로 깨끗이 끝난다
    _open(run, lambda c, sid, req: c.respond(sid, 200, [("Content-Type", "text/plain")], chunks=[b"a", b"b"]))
    b = _browse(run, "/c/alice/x")
    assert _drain(b) == (b"ab", False)
    b.close()


def test_stalled_request_body_is_408(run, monkeypatch):              # 5 — 본문을 보내다 멈춘 브라우저
    monkeypatch.setattr(relay, "BODY_IDLE_SEC", 0.5, raising=False)
    c = _open(run)
    b = _browse(run, "/c/alice/upload", method="POST", headers=[("Content-Length", "100")], body=b"x" * 10,
                read_head=False)
    b.sock.settimeout(5)
    b.read_head()
    assert b.status == 408
    b.close()
    assert wait_until(lambda: c.frames_of(relayproto.CANCEL))
    assert json.loads(c.frames_of(relayproto.CANCEL)[0][2])["why"] == "body_timeout"


@pytest.mark.parametrize("why, code, retry", [("off", 503, "5"), ("busy", 503, "2"), ("nope", 502, None)])
def test_console_refusal_before_head_maps_off_and_busy_to_503(run, why, code, retry):   # 6 — 스위치 끔 경합·자리 없음
    _open(run, lambda c, sid, req: c.chan.send(relayproto.CANCEL, sid, json.dumps({"why": why}).encode()))
    b = _browse(run, "/c/alice/x")
    assert b.status == code and b.header("Retry-After") == retry
    body = _drain(b)[0].decode("utf-8")
    b.close()
    if why == "off":
        assert relay.NO_LINK_MESSAGE in body


# ══ #20059 판 4 — 주인의 길은 그대로다(손님 길을 들이기 전에 고정한 동작) ════════════════

K = "ab" * 16
_DOC = [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")]
_FETCH = [("Sec-Fetch-Mode", "cors"), ("Sec-Fetch-Dest", "empty")]


def _with(client, r, path, *, headers=_DOC, method="GET", site="none", body=None, read_head=True):
    """쿠키 손님(`Client`, 없으면 None) 하나의 요청 — 같은 로그인 세션을 이어 쓴다."""
    h = list(headers) + ([("Sec-Fetch-Site", site)] if site else [])
    if client is not None:
        h.append(("Cookie", client.cookie))
    if method == "POST" and not any(k.lower() == "content-length" for k, _ in h):
        h.append(("Content-Length", str(len(body or b""))))
    return Raw(r.port, method, path, h, body, read_head=read_head)


def _done(b):
    """응답을 끝까지 읽고 닫는다 → (상태, 본문)."""
    out = (b.status, b.read_all())
    b.close()
    return out


def _final(client, r, path, **kw):
    """같은 브라우저로 302 를 따라간 마지막 답 → (상태, 본문)."""
    for _ in range(4):
        b = _with(client, r, path, **kw)
        if b.status != 302:
            return _done(b)
        path = b.header("Location")
        b.close()
    raise AssertionError("이동이 안 끝난다")


@pytest.mark.parametrize("path, want, reached", [
    (f"/show/{K}/i.html?x=1", 200, f"/show/{K}/i.html?x=1"),
    (f"/show/{K}/", 200, f"/show/{K}/"),
    (f"{_ISO}i.html", 200, f"{_ISO}i.html"),
    (f"/show/{K}", 200, f"/show/{K}"),                         # 끝 `/` 가 없으면 격리 경로가 아니다 — 보통 길
    ("/show/%2e%2e/x", 200, "/show/%2e%2e/x"),                 # 앞부분 마디가 틀리면 격리 경로가 아니다 — 보통 길
    (f"/show/{K}/..%2fx", 404, None),                          # 앞부분 밖으로 새는 격리 경로 — 콘솔에 안 닿는다
    (f"/show/{K}/../../issues", 404, None),
    (f"/show/{K}/%2e%2e/x", 404, None),
    (f"{_ISO}a%5Cb", 404, None),
])
@pytest.mark.parametrize("headers", [_DOC, _NAV], ids=["document", "iframe"])
def test_owner_isolated_navigation_final_answers(run, path, want, reached, headers):
    seen = []
    _open(run, lambda c, sid, req: (seen.append(req["target"]), _ok()(c, sid, req)))
    code, body = _final(run.login(run.alice), run, "/c/alice" + path, headers=headers)
    assert (code, body) == ((200, b"ok") if want == 200 else (404, "없는 경로다\n".encode()))
    assert seen == ([reached] if reached else [])


def test_owner_ticket_lifetime_headers_and_cache(run):
    """주인 표는 12시간이고, 콘솔에 가는 중계 머리는 둘뿐이고, 콘솔이 낸 사설 캐시와 CSP 가 그대로 간다(서버가 격리 줄을 더한다)."""
    from server import relayticket
    seen = []
    cache = [("Cache-Control", "private, max-age=60"), ("Content-Security-Policy", "sandbox allow-scripts")]
    _open(run, lambda c, sid, req: (seen.append(req), _ok(headers=cache)(c, sid, req)))
    me = run.login(run.alice)
    t0 = time.time()
    b = _with(me, run, f"/c/alice/show/{K}/a.css")
    loc = b.header("Location")
    b.close()
    t = relayticket.BOOK.get(re.search(r"~([0-9a-f]{32})/", loc).group(1), time.time())
    assert t0 + relayproto.TICKET_TTL_SEC <= t.expires <= time.time() + relayproto.TICKET_TTL_SEC
    assert t0 <= t.checked <= time.time()                      # 막 본 세션이라 60초 동안 다시 안 본다
    assert (t.user_id, t.login, t.prefix) == (run.alice, "alice", f"/show/{K}/")
    b = _with(me, run, loc)
    assert b.status == 200 and b.header("Cache-Control") == "private, max-age=60"
    assert [v for k, v in b.hlist if k.lower() == "content-security-policy"] == ["sandbox allow-scripts",
                                                                                     relayproto.SANDBOX]
    b.close()
    got = [k for k, _ in seen[0]["headers"] if k.lower().startswith("x-watchdog-relay-")]
    assert got == [relayproto.H_TICKET, relayproto.H_VIEWER, relayproto.H_ORIGIN]


def test_owner_stale_and_foreign_session_tickets(run):
    """낡은 표와 다른 세션의 표를 최상위로 열면 그 세션의 새 표로 간다. 앞부분 밖이면 새 표 없이 404."""
    c = _open(run, _ok())
    a1, a2 = run.login(run.alice), run.login(run.alice)
    b = _with(a1, run, f"/c/alice/show/{K}/i")
    loc = b.header("Location")
    b.close()
    for path in (loc, f"/c/alice/~{'0' * 32}/show/{K}/i"):
        b = _with(a2, run, path)
        assert b.status == 302 and b.header("Location") != path
        new = b.header("Location")
        b.close()
        assert _done(_with(a2, run, new)) == (200, b"ok")
    n = len(c.frames_of(relayproto.REQ))
    for path in (f"/c/alice/~{'0' * 32}/show/{K}/..%2fx", f"/c/alice/~{'0' * 32}/issues"):
        assert _done(_with(a2, run, path))[0] == 404
    assert _done(_with(a2, run, f"/c/alice/~{'0' * 32}/show/{K}/i", headers=_NAV))[0] == 404   # 최상위가 아니면 404
    assert len(c.frames_of(relayproto.REQ)) == n


# ══ #20059 판 4 — 손님 길: 공유한 미리보기 하나만 남에게 열린다 ════════════════

K2 = "cd" * 16
SHOW = f"/show/{K}/"


def _share(r, to="bob", *, key=K, write=False, days=7, left=None, kind="person"):
    """alice 의 공유 하나 → 행. `left` 면 기한을 지금부터 그 초로 고친다."""
    from server import share
    row = share.add(r.conn, r.alice, key=key, path="", name="시안", kind=kind,
                    to_user=getattr(r, to) if kind == "person" else None, days=days, write=write, now=time.time())
    if left is not None:
        row["expires"] = int(time.time() + left)
        r.conn.execute("UPDATE relay_share SET expires=? WHERE id=?", (row["expires"], row["id"]))
        r.conn.commit()
    return row


def _carol(r):
    r.carol = people_srv.add(r.conn, "carol", name="Carol")["id"]
    return r.login(r.carol)


def _guest_open(client, r, path=SHOW, **kw):
    """손님이 주인의 미리보기를 최상위로 연다 → 표가 든 주소(302 의 Location)."""
    b = _with(client, r, "/c/alice" + path, **kw)
    loc = b.header("Location")
    assert (b.status, b.read_all(), b.header("Cache-Control")) == (302, b"", "no-store")
    b.close()
    assert re.fullmatch(r"/c/alice/~[0-9a-f]{32}" + re.escape(path), loc), loc
    return loc


def _ticket(loc):
    """표 주소의 산 표(장부의 것)."""
    from server import relayticket
    return relayticket.BOOK.get(re.search(r"/~([0-9a-f]{32})/", loc).group(1), time.time())


def _seen_404(b):
    """구별할 수 있는 것 전부 — 상태·머리(시각 빼고)·본문."""
    out = (b.status, [h for h in b.hlist if h[0] != "Date"], b.read_all())
    b.close()
    return out


def _end_share_now(share_id, owner):
    """다른 스레드(문지기) 안에서 끄기 — DB 연결을 따로 연다."""
    from server import db
    conn = db.connect()
    try:
        assert relay.end_share(conn, owner, share_id) is True
    finally:
        conn.close()


def test_guest_without_a_share_sees_the_same_404(run):
    r = run
    c = _open(r, _ok())
    bob = r.login(r.bob)
    nobody = _seen_404(_with(bob, r, "/c/nobody" + SHOW))
    assert nobody[0] == 404 and nobody[2] == "없는 경로다\n".encode()
    assert _seen_404(_with(bob, r, "/c/alice" + SHOW)) == nobody                    # 공유 없음
    _share(r)
    carol = _carol(r)
    assert _seen_404(_with(carol, r, "/c/alice" + SHOW)) == nobody                  # 받는 사람이 아님
    for path in (f"/show/{K2}/", "/issues", "/", "/code/watchdog/main/preview/x.html", f"/show/{K}", f"{SHOW}..%2fx",
                 f"{SHOW}../../issues", f"/show/{K.upper()}/"):
        assert _seen_404(_with(bob, r, "/c/alice" + path)) == nobody, path
    for headers in (_NAV, _FETCH, _SUB, []):                                        # 최상위 이동이 아니면 공유가 있어도
        assert _seen_404(_with(bob, r, "/c/alice" + SHOW, headers=headers)) == nobody, headers
    assert _seen_404(_with(bob, r, "/c/alice" + SHOW, method="POST")) == nobody
    _share(r, left=-5)                                                              # 기한 지남
    assert _seen_404(_with(bob, r, "/c/alice" + SHOW)) == nobody
    assert c.frames_of(relayproto.REQ) == []


def test_guest_opens_the_shared_preview(run):
    r = run
    seen = []
    c = _open(r, lambda c, sid, req: (seen.append((req, c.verifies(sid, req))), _ok()(c, sid, req)))
    row, bob = _share(r), r.login(r.bob)
    loc = _guest_open(bob, r, SHOW + "i.html?x=1")
    t = _ticket(loc)
    assert (t.user_id, t.login, t.viewer_id, t.share, t.write, t.anon) == (r.alice, "alice", r.bob, row["id"], False, False)
    assert _done(_with(bob, r, loc, headers=_DOC + [(relayproto.H_GUEST, "0")])) == (200, b"ok")
    (req, verified), = seen
    assert verified is True and req["target"] == SHOW + "i.html?x=1"
    assert (req["user_id"], req["login"], req["prefix"]) == (r.alice, "alice", "/c/alice")        # 서명 칸은 주인의 것
    got = [[k, v] for k, v in req["headers"] if k.lower().startswith("x-watchdog-relay-")]
    assert got == [[relayproto.H_TICKET, t.value], [relayproto.H_VIEWER, t.viewer], [relayproto.H_GUEST, "1"],
                   [relayproto.H_ORIGIN, ORIGIN]]
    assert "cookie" not in {k.lower() for k, _ in req["headers"]}
    assert _done(_with(None, r, f"/c/alice/~{t.value}{SHOW}a.css", headers=_SUB, site="cross-site")) == (200, b"ok")
    assert r.conn.execute("SELECT last_opened FROM relay_share WHERE id=?", (row["id"],)).fetchone()[0] > 0
    assert not c.closed.is_set()


def test_guest_click_from_own_console_is_allowed(run):         # `Referer` 가 남의 접두라 `fetch_ok` 로는 막힌다
    _open(run, _ok())
    _share(run)
    ref = [("Referer", f"http://127.0.0.1:{run.port}/c/bob/issues/7")]
    _guest_open(run.login(run.bob), run, headers=_DOC + ref, site="same-origin")


def test_subresource_open_does_not_touch_last_opened(run):
    _open(run, _ok())
    row, bob = _share(run), run.login(run.bob)
    loc = _guest_open(bob, run)
    assert _done(_with(None, run, loc + "a.css", headers=_SUB, site="cross-site"))[0] == 200
    assert run.conn.execute("SELECT last_opened FROM relay_share WHERE id=?", (row["id"],)).fetchone()[0] == 0


def test_guest_ticket_stays_under_its_prefix(run):
    c = _open(run, _ok())
    _share(run)
    _share(run, key=K2)
    v = _ticket(_guest_open(run.login(run.bob), run)).value
    for path in (f"/show/{K2}/", f"{SHOW}..%2fx", f"{SHOW}%2e%2e/x", "/issues/1", "/", f"/show/{K}"):
        assert _done(_with(None, run, f"/c/alice/~{v}{path}", headers=_SUB, site="cross-site"))[0] == 404, path
    assert _done(_with(None, run, f"/c/bob/~{v}{SHOW}", headers=_SUB, site="cross-site"))[0] == 404      # 다른 콘솔 주소
    assert c.frames_of(relayproto.REQ) == []


def test_view_and_write_shares_post_and_preflight(run):
    r = run
    seen = []
    _open(r, lambda c, sid, req: (seen.append((req["method"], req["target"])), _ok()(c, sid, req)))
    bob = r.login(r.bob)
    _share(r)
    view = f"/c/alice/~{_ticket(_guest_open(bob, r)).value}{SHOW}"
    post = dict(method="POST", headers=_FETCH, site="cross-site", body=b"x")
    b = _with(None, r, view + "api", **post)
    assert _done(b) == (403, "보기만 허용된 공유다\n".encode())
    for sub in ("__show/state/x", "__show/stat", "__sho%77/state", "x/__show/state", ""):       # 상태 경로 흉내
        assert _done(_with(None, r, view + sub, **post))[0] == 403, sub
    assert seen == []                                                                            # 콘솔에 안 닿는다
    assert _done(_with(None, r, view + "__show/state?a=1", **post)) == (200, b"ok")
    assert seen == [("POST", SHOW + "__show/state?a=1")]
    b = _preflight(r, view + "api", method="POST")
    assert b.status == 403 and b.header("Access-Control-Allow-Origin") is None
    b.close()
    for path, method, allow in ((view + "__show/state", "POST", "GET, POST"), (view + "api", "GET", "GET")):
        b = _preflight(r, path, method=method)
        assert (b.status, b.header("Access-Control-Allow-Methods")) == (204, allow), path
        b.close()
    _share(r, write=True)                                      # 쓰기로 바꿔 낸 공유(옛 행은 지워졌다) — 새 표라야 쓴다
    loc = _guest_open(bob, r)
    assert not loc.startswith(view)
    assert _done(_with(None, r, loc + "api", **post)) == (200, b"ok") and seen[-1] == ("POST", SHOW + "api")
    b = _preflight(r, loc + "api", method="POST")
    assert (b.status, b.header("Access-Control-Allow-Methods")) == (204, "GET, POST")
    b.close()
    assert _done(_with(None, r, view + "api", **post))[0] == 403


def test_link_ticket_never_writes_and_needs_no_session(run):
    """로그인 없는 링크의 표 — 행이 쓰기여도 못 쓰고(`anon`), 최상위 문서에서 세션을 대조하지 않는다."""
    r = run
    _open(r, _ok())
    row = dict(_share(r, kind="link"), can_write=1)
    t = relay.guest_ticket(row, SHOW, "link:" + "c" * 32, time.time(), anon=True)
    assert (t.write, t.anon, t.viewer_id, t.user_id, t.expires) == (False, True, 0, r.alice, row["expires"])
    url = f"/c/alice/~{t.value}{SHOW}"
    assert _done(_with(None, r, url)) == (200, b"ok")
    assert _done(_with(r.login(r.bob), r, url)) == (200, b"ok")                  # 로그인한 사람이 열어도 그대로
    assert _done(_with(None, r, url, method="POST", headers=_FETCH, body=b"x"))[0] == 403


@pytest.mark.parametrize("cache", ["private, max-age=60", None])
def test_guest_response_is_sandboxed_and_not_stored(run, cache):
    """손님은 주인의 콘솔을 믿지 않는다 — 콘솔이 CSP 없이 HTML 을 내도 서버가 격리 줄을 붙이고 저장을 막는다."""
    def fn(c, sid, req):
        c.respond(sid, 200, [("Content-Type", "text/html"), ("Content-Length", "2"), ("Set-Cookie", "a=1")]
                  + ([("Cache-Control", cache), ("Content-Security-Policy", "default-src 'none'")] if cache else []), b"ok")
    _open(run, fn)
    _share(run)
    bob, alice = run.login(run.bob), run.login(run.alice)

    def heads(client, path):
        loc = _with(client, run, "/c/alice" + path)
        b = _with(client, run, loc.header("Location"))
        assert b.status == 200 and b.header("Set-Cookie") is None
        out = {n: [v for k, v in b.hlist if k.lower() == n] for n in ("cache-control", "content-security-policy")}
        b.close()
        loc.close()
        return out["cache-control"], out["content-security-policy"]
    own = ["default-src 'none'"] if cache else []
    assert heads(bob, SHOW) == (["no-store"], own + [relayproto.SANDBOX])
    assert heads(alice, SHOW) == ([cache or "no-store"], own + [relayproto.SANDBOX])      # 주인 표는 격리 줄만 — 캐시는 그대로
    b = _with(alice, run, "/c/alice/issues")                                     # 표가 아닌 주인의 길에는 아무 줄도 안 붙는다
    assert [v for k, v in b.hlist if k.lower() == "content-security-policy"] == own
    b.close()


def test_someone_elses_ticket_address(run):
    r = run
    c = _open(r, _ok())
    _share(r)
    bob, carol = r.login(r.bob), _carol(r)
    loc = _guest_open(bob, r, SHOW + "i?q=1")
    assert _done(_with(carol, r, loc))[0] == 404                                  # carol 에게 공유가 없다
    b = _with(None, r, loc)                                                       # 로그인 없이 — 표를 뗀 주소로 로그인
    import urllib.parse
    assert b.status == 302
    assert b.header("Location") == "/login?next=" + urllib.parse.quote(f"/c/alice{SHOW}i?q=1", safe="")
    b.close()
    _share(r, "carol")
    for path in (loc, f"/c/alice/~{'0' * 32}{SHOW}i?q=1"):                        # 남의 표·낡은 표 → carol 의 표
        b = _with(carol, r, path)
        assert b.status == 302
        mine = _ticket(b.header("Location"))
        b.close()
        assert mine.viewer_id == r.carol and mine is not _ticket(loc)
    assert mine.viewer != _ticket(loc).viewer
    b = _with(r.login(r.alice), r, loc)                                           # 주인이 손님 표를 열면 주인의 표
    own = _ticket(b.header("Location"))
    b.close()
    assert (own.share, own.viewer_id) == (0, r.alice)
    assert _done(_with(bob, r, f"/c/alice/~{own.value}{SHOW}"))[0] == 302         # 주인의 표를 손님이 열면 손님의 표
    assert _done(_with(bob, r, f"/c/alice/~{'0' * 32}{SHOW}", headers=_NAV))[0] == 404
    assert c.frames_of(relayproto.REQ) == []


def test_guest_first_then_owner_keeps_the_link(run):
    """손님이 먼저 와도 서명 칸은 주인의 것이라 콘솔이 연결을 닫을 일이 없다."""
    seen = []
    c = _open(run, lambda c, sid, req: (seen.append((c.verifies(sid, req), req["user_id"], req["login"], req["prefix"])),
                                        _ok()(c, sid, req)))
    _share(run)
    assert _final(run.login(run.bob), run, "/c/alice" + SHOW) == (200, b"ok")
    assert _final(run.login(run.alice), run, "/c/alice/issues") == (200, b"ok")
    assert _final(run.login(run.alice), run, "/c/alice" + SHOW) == (200, b"ok")
    assert seen == [(True, run.alice, "alice", "/c/alice")] * 3
    assert not c.closed.is_set() and relay.HUB.get(run.alice) is not None


def test_guest_sees_its_own_no_link_message(run):
    _share(run)
    bob, want = run.login(run.bob), (relay.GUEST_NO_LINK + "\n").encode()
    assert relay.GUEST_NO_LINK == "보여 주는 사람의 PC 가 이어져 있지 않다 — 잠시 뒤 다시 연다"
    assert _done(_with(bob, run, _guest_open(bob, run))) == (503, want)
    _open(run, lambda c, sid, req: c.chan.send(relayproto.CANCEL, sid, b'{"why": "off"}'))      # 콘솔이 끄는 사이
    assert _done(_with(bob, run, _guest_open(bob, run))) == (503, want)
    code, body = _final(run.login(run.alice), run, "/c/alice" + SHOW)
    assert code == 503 and relay.NO_LINK_MESSAGE in body.decode()


# ── 끄는 길 — 손님의 표와 열린 요청이 둘 다 죽고, 다른 사람 것은 산다 ─────

class _Sse:
    """끝나지 않는 응답을 받고 있는 브라우저 하나."""

    def __init__(self, name, b, ticket=None):
        self.name, self.b, self.ticket = name, b, ticket
        b.sock.settimeout(5)
        assert b.status == 200, name
        got = b""
        while b"hi" not in got:
            got += b.recv_some()

    def ended(self):
        try:
            return self.b.sock.recv(100) == b""
        except ConnectionResetError:
            return True


def _scene(r):
    """alice 의 콘솔을 여럿이 보고 있고 bob 도 자기 콘솔을 열어 둔 장면 → (이름 → `_Sse`, 이름 → 콘솔·스트림, 공유 셋, 세션)."""
    where = {}

    def fn(c, sid, req):
        where[req["target"].split("w=")[1]] = (c, sid)
        c.respond(sid, 200, [("Content-Type", "text/event-stream")], b"hi", end=False)
    _open(r, fn)
    _connected(r, r.bob, r.tok_b, r.tid_b).serve(fn)
    cl = {"a1": r.login(r.alice), "a2": r.login(r.alice), "b1": r.login(r.bob), "b2": r.login(r.bob), "c": _carol(r)}
    sh = {"bob": _share(r, left=600), "team": _share(r, kind="team", key=K2), "link": _share(r, kind="link")}
    out = {"alice": _Sse("alice", _with(cl["a1"], r, "/c/alice/live?w=alice")),
           "bob": _Sse("bob", _with(cl["b1"], r, "/c/bob/live?w=bob"))}

    def ticketed(name, client, path):
        b = _with(client, r, f"/c/alice{path}live?w={name}")
        loc = b.header("Location")
        b.close()
        out[name] = _Sse(name, _with(client, r, loc), _ticket(loc))
    ticketed("alice2", cl["a2"], SHOW)
    ticketed("bob1@alice", cl["b1"], SHOW)
    ticketed("bob2@alice", cl["b2"], SHOW)
    ticketed("carol@alice", cl["c"], f"/show/{K2}/")
    t = relay.guest_ticket(sh["link"], SHOW, "link:" + "c" * 32, time.time(), anon=True)
    out["link@alice"] = _Sse("link@alice", _with(None, r, f"/c/alice/~{t.value}{SHOW}live?w=link@alice"), t)
    return out, where, sh, cl


_ALL = {"alice", "alice2", "bob", "bob1@alice", "bob2@alice", "carol@alice", "link@alice"}


def _logout(r, client):
    assert client.post("/logout", {})[0] == 303


@pytest.mark.parametrize("act, dead, rows", [
    ("share_off", {"bob1@alice", "bob2@alice"}, {"team", "link"}),
    ("link_off", {"link@alice"}, {"bob", "team"}),
    ("expiry", {"bob1@alice", "bob2@alice"}, {"bob", "team", "link"}),
    ("recipient_disabled", {"bob", "bob1@alice", "bob2@alice"}, {"team", "link"}),
    ("team_viewer_disabled", {"carol@alice"}, {"bob", "team", "link"}),
    ("owner_disabled", _ALL - {"bob"}, set()),
    ("guest_logout", {"bob", "bob1@alice"}, {"bob", "team", "link"}),
    ("owner_logout", {"alice"}, {"bob", "team", "link"}),
])
def test_kill_paths_end_exactly_these(run, act, dead, rows):
    from server import relayticket
    r = run
    sse, where, sh, cl = _scene(r)
    at = time.time()
    if act == "share_off":
        assert relay.end_share(r.conn, r.alice, sh["bob"]["id"]) is True
    elif act == "link_off":
        assert relay.end_share(r.conn, r.alice, sh["link"]["id"]) is True
    elif act == "expiry":
        at = sh["bob"]["expires"]                              # 다른 손님의 표는 12시간(링크는 7일)이라 이 시각엔 산다
        for user in (r.alice, r.bob):
            relay.HUB.get(user).sweep(at)
    elif act == "recipient_disabled":
        people_srv.set_disabled(r.conn, r.bob, True)
    elif act == "team_viewer_disabled":
        people_srv.set_disabled(r.conn, r.carol, True)
    elif act == "owner_disabled":
        people_srv.set_disabled(r.conn, r.alice, True)
    elif act == "guest_logout":
        _logout(r, cl["b1"])
    elif act == "owner_logout":
        _logout(r, cl["a1"])
    for name, s in sse.items():
        if s.ticket is not None:
            assert (relayticket.BOOK.get(s.ticket.value, at) is None) == (name in dead), name
    for name in sorted(dead):
        assert sse[name].ended(), name
    for name in sorted(_ALL - dead):                           # 산 쪽은 다음 조각을 받는다
        c, sid = where[name]
        c.chan.send(relayproto.RESP_BODY, sid, b"more")
        assert sse[name].b.recv_some() == b"more", name
    ids = {x[0] for x in r.conn.execute("SELECT id FROM relay_share")}
    assert ids == {sh[k]["id"] for k in rows}
    for s in sse.values():
        s.b.close()


def test_end_share_is_only_for_the_owner_and_logs_the_name(run, capsys):
    r = run
    _open(r, _ok())
    row, bob = _share(r), r.login(r.bob)
    loc = _guest_open(bob, r)
    assert relay.end_share(r.conn, r.bob, row["id"]) is False                     # 받는 사람은 못 끈다
    assert relay.end_share(r.conn, r.alice, row["id"] + 99) is False
    assert _done(_with(bob, r, loc)) == (200, b"ok")
    assert relay.end_share(r.conn, r.alice, row["id"]) is True
    assert _done(_with(bob, r, loc))[0] == 404
    assert _done(_with(None, r, loc, headers=_SUB, site="cross-site"))[0] == 404
    assert relay.end_share(r.conn, r.alice, row["id"]) is False
    log = wait_until(lambda: " share-off " in open(relay.log_path(), encoding="utf-8").read()
                     and open(relay.log_path(), encoding="utf-8").read())
    assert [ln.split(" ", 1)[1] for ln in log.splitlines() if "share-off" in ln] == ["alice share-off 시안"]
    err = capsys.readouterr().err
    for secret in (K, loc.split("~")[1][:32]):                                    # 열쇠와 표는 어느 로그에도 없다
        assert secret not in log and secret not in err


def test_end_share_refuses_an_open_transaction(run):
    """커밋 전에 표를 죽이면 그 틈의 요청이 아직 산 행을 읽고 새 표를 받는다 — 트랜잭션 안에서는 거절한다."""
    from server import db
    row = _share(run)
    with pytest.raises(RuntimeError, match="tx"), db.tx(run.conn):
        relay.end_share(run.conn, run.alice, row["id"])
    assert run.conn.execute("SELECT COUNT(*) FROM relay_share").fetchone()[0] == 1


def test_person_off_kills_in_memory_even_if_the_db_write_fails(run, monkeypatch):
    sse, _where, sh, _cl = _scene(run)
    monkeypatch.setattr(relay, "_delete_grants", lambda *a: (_ for _ in ()).throw(RuntimeError("busy")))
    with pytest.raises(RuntimeError, match="busy"):
        relay.on_person_off(run.bob)
    assert sse["bob1@alice"].ended() and sse["bob"].ended()
    left = {x[0] for x in run.conn.execute("SELECT id FROM relay_share")}        # 허용 행을 못 지워도 공유는 지운다 — 남으면
    assert left == {sh["team"]["id"], sh["link"]["id"]}                          # 다시 켰을 때 기한 안의 공유가 되산다
    for s in sse.values():
        s.b.close()


# ── 끼어드는 끄기 — 순서를 억지로 만든다 ─────────────────────────────

@pytest.mark.parametrize("act", ["share_off", "recipient_disabled", "owner_disabled", "logout"])
def test_kill_order_is_commit_then_ticket_then_stream(run, monkeypatch, act):
    """끊는 차례가 계약이다 — 표를 버릴 때 행은 이미 커밋됐고, 스트림을 끊을 때 표는 이미 없다."""
    from server import relayticket, share, webauth
    r = run
    _open(r, _ok())
    row, bob = _share(r), r.login(r.bob)
    t = _ticket(_guest_open(bob, r))
    sess, steps = t.sess, []
    real_drop, real_cancel = relayticket.BOOK._drop_where, relay.HUB.cancel_where

    def drop(pred):
        if pred(t):                                            # 문지기가 읽는 길(새 연결)로 본다 — 커밋 전이면 아직 산다
            steps.append(("ticket", share.alive(row["id"], time.time()) and webauth.session_alive(sess)))
        real_drop(pred)

    def cancel(pred, why):
        steps.append(("stream", relayticket.BOOK.get(t.value, time.time()) is not None))
        real_cancel(pred, why)
    monkeypatch.setattr(relayticket.BOOK, "_drop_where", drop)
    monkeypatch.setattr(relay.HUB, "cancel_where", cancel)
    if act == "share_off":
        relay.end_share(r.conn, r.alice, row["id"])
    elif act == "logout":
        webauth.logout(r.conn, bob.cookie.split("=", 1)[1])
    else:
        people_srv.set_disabled(r.conn, r.bob if act == "recipient_disabled" else r.alice, True)
    assert steps[0] == ("ticket", False) and {x for x in steps if x[0] == "stream"} == {("stream", False)}, steps


@pytest.mark.parametrize("who", ["share_off", "recipient_disabled", "owner_disabled", "logout"])
def test_kill_between_lookup_and_issue(run, monkeypatch, who):
    """공유를 찾은 뒤 표를 내기 전에 끄기가 낀다 — 끄기는 아직 없는 표를 못 버리지만 그 표는 첫 요청에서 404 다."""
    from server import db, relayticket, webauth
    r = run
    c = _open(r, _ok())
    row, bob = _share(r), r.login(r.bob)
    real = relayticket.BOOK.issue
    done = []

    def issue(*a, **kw):
        if not done:
            done.append(1)
            conn = db.connect()
            try:
                if who == "share_off":
                    assert relay.end_share(conn, r.alice, row["id"]) is True
                elif who == "logout":
                    webauth.logout(conn, bob.cookie.split("=", 1)[1])
                else:
                    people_srv.set_disabled(conn, r.bob if who == "recipient_disabled" else r.alice, True)
            finally:
                conn.close()
        return real(*a, **kw)
    monkeypatch.setattr(relayticket.BOOK, "issue", issue)
    loc = _guest_open(bob, r)
    assert done and _ticket(loc) is not None                   # 끈 뒤에 난 표다
    assert _done(_with(None, r, loc, headers=_SUB, site="cross-site"))[0] == 404
    assert _ticket(loc) is None and c.frames_of(relayproto.REQ) == []


def test_share_off_between_ticket_check_and_stream_open(run, monkeypatch):
    """표 검사를 지난 뒤 스트림을 열기 전에 끈다 — 콘솔에 닿지 않고 404."""
    r = run
    c = _open(r, _ok())
    row, bob = _share(r, write=True), r.login(r.bob)
    loc = _guest_open(bob, r)
    real, done = relay.HUB.get, []

    def get(user_id):
        link = real(user_id)
        if not done:
            done.append(1)
            _end_share_now(row["id"], r.alice)
        return link
    monkeypatch.setattr(relay.HUB, "get", get)
    b = _with(None, r, loc + "api", method="POST", headers=_FETCH, site="cross-site", body=b"x")
    assert done and _done(b) == (404, "없는 경로다\n".encode())
    assert c.frames_of(relayproto.REQ) == [] and real(r.alice).streams == {}


def test_share_off_just_before_the_req_leaves(run, monkeypatch):
    """스트림이 선 뒤 `REQ` 가 나가기 전에 끈다 — 끄기의 `CANCEL` 이 `REQ` 보다 먼저 가도 콘솔이 요청을 쥐고 남지 않는다."""
    r = run
    c = _open(r)                                               # 답하지 않는 콘솔
    row, bob = _share(r), r.login(r.bob)
    loc = _guest_open(bob, r)
    real, done = relay._req_payload, []

    def payload(*a, **kw):
        if not done:
            done.append(1)
            _end_share_now(row["id"], r.alice)
            assert wait_until(lambda: c.frames_of(relayproto.CANCEL))            # 끄기의 CANCEL 이 이미 닿았다
        return real(*a, **kw)
    monkeypatch.setattr(relay, "_req_payload", payload)
    assert _done(_with(None, r, loc, headers=_SUB, site="cross-site")) == (404, "없는 경로다\n".encode())
    assert wait_until(lambda: len(c.frames_of(relayproto.CANCEL)) == 2)
    assert [f[0] for f in c.frames] == [relayproto.CANCEL, relayproto.REQ, relayproto.CANCEL]
    assert relay.HUB.get(r.alice).streams == {}


def test_kill_while_waiting_for_the_head_is_the_same_404(run):
    """콘솔의 답을 기다리는 손님 — 끄면 502 가 아니라 같은 404 다."""
    r = run
    c = _open(r)
    row, bob = _share(r), r.login(r.bob)
    loc = _guest_open(bob, r)
    b = _with(None, r, loc, headers=_SUB, site="cross-site", read_head=False)
    assert wait_until(lambda: c.frames_of(relayproto.REQ))
    assert relay.end_share(r.conn, r.alice, row["id"]) is True
    b.read_head()
    assert _done(b) == (404, "없는 경로다\n".encode())


def test_dead_share_is_found_at_the_recheck(run):
    """훅을 안 거친 끝(다른 프로세스가 행을 지움)은 60초 재확인이 잡는다 — 그 공유의 표와 열린 요청만 끊는다."""
    r = run
    _open(r, lambda c, sid, req: _ok()(c, sid, req) if "live" not in req["target"] else
          c.respond(sid, 200, [("Content-Type", "text/event-stream")], b"hi", end=False))
    row, bob = _share(r), r.login(r.bob)
    _share(r, key=K2)
    loc, other = _guest_open(bob, r), _guest_open(bob, r, f"/show/{K2}/")
    own = _with(r.login(r.alice), r, "/c/alice" + SHOW)
    sub = dict(headers=_SUB, site="cross-site")
    assert _done(_with(None, r, loc, **sub))[0] == 200
    mine, others = _Sse("mine", _with(None, r, loc + "live", **sub)), _Sse("others", _with(None, r, other + "live", **sub))
    r.conn.execute("DELETE FROM relay_share WHERE id=?", (row["id"],))
    r.conn.commit()
    assert _done(_with(None, r, loc, **sub))[0] == 200                             # 방금 봤다
    _ticket(loc).checked = time.time() - 61
    assert _done(_with(None, r, loc, **sub))[0] == 404
    assert _ticket(loc) is None and _ticket(other) is not None and _ticket(own.header("Location")) is not None
    assert mine.ended() and [s.share != row["id"] for s in relay.HUB.get(r.alice).streams.values()] == [True]
    for b in (own, mine.b, others.b):
        b.close()


_BAD = {"name": ("X(y", "1", 400), "fold": ("X-A", "1\r\n 2", 400), "nul": ("X-A", "a\0b", 400),
        "length": ("Content-Length", "1000000000000", 413), "huge": ("Content-Length", "9" * 5000, 413)}


@pytest.mark.parametrize("who", ["link", "teammate", "owner", "owner_ticket"])
def test_requests_the_console_would_count_never_leave_the_server(run, who):
    """콘솔은 꼴이 틀린 요청을 한 연결에서 세 번 받으면 연결을 닫는다 — 서버가 먼저 400·413 으로 끝내 손님이 주인 연결을 못 끊는다."""
    r = run
    c = _open(r, lambda c, sid, req: _ok()(c, sid, req) if "live" not in req["target"] else
              c.respond(sid, 200, [("Content-Type", "text/event-stream")], b"hi", end=False))
    alice, bob = r.login(r.alice), r.login(r.bob)
    live = _Sse("alice", _with(alice, r, "/c/alice/live"))
    _share(r, write=True)
    client, path = {"link": lambda: (None, _link_open(r, _share(r, kind="link")["link"])[0]),
                    "teammate": lambda: (bob, _guest_open(bob, r)),
                    "owner": lambda: (alice, "/c/alice/issues"),
                    "owner_ticket": lambda: (alice, _guest_open(alice, r))}[who]()
    n = len(c.frames_of(relayproto.REQ))
    for name, (k, v, want) in _BAD.items():
        for _ in range(4):
            assert _done(_with(client, r, path, headers=_DOC + [(k, v)]))[0] == want, name
    assert len(c.frames_of(relayproto.REQ)) == n and len(relay.HUB.get(r.alice).streams) == 1
    denied = [ln for ln in _deny_lines() if ln.endswith((" 400 bad_req", " 413 too_long"))]
    assert len(denied) == 4 * len(_BAD) and not re.search(r"[0-9a-f]{32}", "".join(denied))
    # 닮은 보통 요청은 그대로 넘어간다 — 긴 머리, 지워질 이름의 틀린 머리(콘솔에 안 간다), 앞에 0 이 붙은 길이
    for extra in ([("X-Long", "v" * 30000)], [("Connection", "X(y"), ("X(y", "1")], [("Content-Length", "000")]):
        assert _done(_with(client, r, path, headers=_DOC + extra)) == (200, b"ok"), extra
    sid = next(iter(relay.HUB.get(r.alice).streams))
    c.chan.send(relayproto.RESP_BODY, sid, b"more")
    assert live.b.recv_some() == b"more"
    live.b.close()


@pytest.mark.parametrize("mine, dead", [("bob1@alice", {"bob", "bob1@alice"}), ("alice2", {"alice2"})],
                         ids=["teammate", "owner"])
def test_expired_session_ends_its_tickets_and_streams_like_a_logout(run, mine, dead):
    """표의 세션이 만료된 것을 60초 재확인이 안 순간 — 그 세션의 표와 열린 요청이 함께 끊기고 다른 세션과 다른 사람 것은 산다."""
    r = run
    sse, where, _sh, _cl = _scene(r)
    t = sse[mine].ticket
    assert r.conn.execute("UPDATE login_session SET last_seen='2000-01-01T00:00:00' WHERE id_hash=?", (t.sess,)).rowcount == 1
    r.conn.commit()
    sub = dict(headers=_SUB, site="cross-site")
    t.checked = time.time()                                   # 방금 본 세션이다 — 아직 산다
    again = _Sse("again", _with(None, r, f"/c/alice/~{t.value}{SHOW}live?w=again", **sub))
    t.checked = time.time() - 61
    assert _done(_with(None, r, f"/c/alice/~{t.value}{SHOW}x?w=x", **sub)) == (404, "없는 경로다\n".encode())
    assert "x" not in where and again.ended()
    for name, s in sse.items():
        if s.ticket is not None:
            assert _alive(s.ticket) == (name not in dead), name
    for name in sorted(dead):
        assert sse[name].ended(), name
    for name in sorted(_ALL - dead):
        c, sid = where[name]
        c.chan.send(relayproto.RESP_BODY, sid, b"more")
        assert sse[name].b.recv_some() == b"more", name
    for s in [*sse.values(), again]:
        s.b.close()


def test_db_error_in_the_session_recheck_drops_tickets_but_not_open_streams(run, monkeypatch):
    """세션 재확인의 DB 오류 — 새 요청은 막히고 표도 죽지만, 산 세션일 수 있어 열린 요청(주인의 것도)은 산다."""
    r = run
    sse, where, _sh, _cl = _scene(r)
    t = sse["alice2"].ticket
    t.checked = time.time() - 61

    def broken():
        raise sqlite3.OperationalError("disk I/O error")
    with monkeypatch.context() as m:
        m.setattr(relay.webauth, "_light_connect", broken)
        assert relay.webauth.session_alive(t.sess) is None
        assert _done(_with(None, r, f"/c/alice/~{t.value}{SHOW}x?w=x", headers=_SUB, site="cross-site"))[0] == 404
    assert "x" not in where and not _alive(t)
    for name in sorted(_ALL):
        c, sid = where[name]
        c.chan.send(relayproto.RESP_BODY, sid, b"more")
        assert sse[name].b.recv_some() == b"more", name
    for s in sse.values():
        s.b.close()


# ── 자리와 쓸기 ──────────────────────────────────────────────────────

def test_guest_streams_capped_at_12(run, monkeypatch):
    r = run
    release = threading.Event()

    def fn(c, sid, req):
        if "/h" in req["target"]:
            assert release.wait(30)
        with contextlib.suppress(relayproto.Closed):
            _ok()(c, sid, req)
    c = _open(r, fn)
    row = _share(r)
    n, guest = relayproto.GUEST_MAX_STREAMS, _guest_open(r.login(r.bob), r)
    own = _with(r.login(r.alice), r, "/c/alice" + SHOW)
    sub = dict(headers=_SUB, site="cross-site")
    conns = [_with(None, r, f"{guest}h{i}", read_head=False, **sub) for i in range(n)]
    try:
        assert wait_until(lambda: len(c.frames_of(relayproto.REQ)) == n)
        monkeypatch.setattr(relayproto, "TICKET_WAIT_SEC", 0.3)
        t0 = time.monotonic()
        b = _with(None, r, guest + "more", **sub)
        assert b.status == 503 and b.header("Retry-After") and 0.25 < time.monotonic() - t0 < 5
        b.close()
        monkeypatch.setattr(relayproto, "TICKET_WAIT_SEC", 20)
        t0 = time.monotonic()
        assert _done(_with(None, r, own.header("Location") + "a.css", **sub)) == (200, b"ok")     # 주인의 표는 안 기다린다
        assert time.monotonic() - t0 < 10
        late = _with(None, r, guest + "late", read_head=False, **sub)             # 표 검사를 지나 자리를 기다리는 손님 앞에서 끈다
        assert wait_until(lambda: relay.HUB.get(r.alice)._cv._waiters)
        assert relay.end_share(r.conn, r.alice, row["id"]) is True
        late.read_head()
        assert _done(late)[0] == 404
        assert not [f for f in c.frames_of(relayproto.REQ) if b"/late" in f[2]]   # 자리가 났어도 콘솔에 안 닿는다
        assert relay.HUB.get(r.alice)._guests == 0 and wait_until(lambda: relay.HUB.get(r.alice)._tickets == 0)
    finally:
        release.set()
        own.close()
        for x in conns:
            x.close()


def test_guest_slot_wait_is_woken_and_counters_return():
    link = claim(1, 1)
    g = relay.Who("g", 2, 7, None)
    held = [link.open_stream(ticket=True, who=g) for _ in range(relayproto.GUEST_MAX_STREAMS)]
    assert (link._guests, link._tickets) == (12, 12)
    with pytest.raises(relay.Busy):
        link.open_stream(ticket=True, who=g)
    link.open_stream(ticket=True, who=relay.Who("a", 1)).release()               # 주인의 표는 손님 자리와 상관없다
    res = []
    th = threading.Thread(target=lambda: res.append(link.open_stream(ticket=True, wait=10, who=g)), daemon=True)
    th.start()
    time.sleep(0.2)
    assert res == []
    held[0].release()
    th.join(5)
    assert len(res) == 1 and link._guests == 12
    with pytest.raises(ValueError):                                              # `build` 가 던져도 자리를 돌려준다
        held[1].release()
        link.open_stream(lambda sid: int("x"), ticket=True, who=g)
    for s in [*held, *res]:
        s.release()
        s.release()
    assert (link._guests, link._tickets, link.streams) == (0, 0, {})


def test_timer_sweeps_expired_streams_even_while_a_ping_is_stuck(monkeypatch):
    monkeypatch.setattr(relayproto, "PING_SEC", 0.05)
    chan = _StuckPingChan()
    link = claim(6, 1, chan=chan)
    keep, own = link.open_stream(who=relay.Who("g", 2, 7, time.time() + 900)), link.open_stream(who=relay.Who("a", 6))
    threading.Thread(target=link._timer, daemon=True).start()
    try:
        time.sleep(0.3)                                                          # ping 이 막힌 채 바퀴가 돈다
        late = link.open_stream(who=relay.Who("g", 2, 8, time.time() - 1))
        assert late.get(3) == ("cancel", "expired")
        assert wait_until(lambda: (relayproto.CANCEL, late.id, b'{"why": "expired"}') in chan.sent)
        assert set(link.streams.values()) == {keep, own} and not link.closed
    finally:
        chan.release.set()
        link.close("test", graceful=False)


def test_kill_does_not_wait_for_a_console_that_stopped_reading():
    """보내기가 막힌 콘솔이 있어도 끄기는 바로 돌아오고, 막힌 연결과 다른 연결의 손님이 함께 끊긴다."""
    gate = threading.Event()

    class Stuck(FakeChan):
        def send(self, kind, stream, payload=b""):
            gate.wait(10)
            super().send(kind, stream, payload)
    a, b = claim(1, 1, chan=Stuck()), claim(2, 2)
    g = relay.Who("g", 3, 7, None)
    streams = [a.open_stream(who=g), a.open_stream(who=g), b.open_stream(who=g)]
    own = [a.open_stream(who=relay.Who("a", 1)), b.open_stream()]
    try:
        t0 = time.monotonic()
        relay.kill_shares([7])
        assert time.monotonic() - t0 < 1
        assert [s.get(1) for s in streams] == [("cancel", "share_off")] * 3
        relay.kill_shares([0])                                                   # 0 은 공유가 아니다 — 주인 요청은 안 끊는다
        relay.on_logout(1, "")                                                   # 빈 세션은 아무것도 안 끊는다
        assert list(a.streams.values()) == own[:1] and list(b.streams.values()) == own[1:]
        gate.set()
        assert wait_until(lambda: len(a.chan.sent) == 2)
    finally:
        gate.set()


# ── 작업 2 리뷰 반영 — 표 응답의 서버 격리, 출처 전체 머리, 손님의 Referer ─────

def test_framed_owner_ticket_is_sandboxed_by_the_server(run):
    """주인의 표를 남의 화면에 틀로 띄운다(쿠키 없음) — 콘솔이 CSP 를 빼먹어도 보는 사람의 출처에서 스크립트가 돌지 않는다."""
    _open(run, lambda c, sid, req: c.respond(sid, 200, [("Content-Type", "text/html"), ("Content-Length", "2")], b"ok"))
    b = _with(run.login(run.alice), run, "/c/alice" + SHOW)
    loc = b.header("Location")
    b.close()
    assert _ticket(loc).share == 0
    for site in ("same-origin", "cross-site"):
        b = _with(None, run, loc, headers=_NAV, site=site)
        assert b.status == 200
        assert [v for k, v in b.hlist if k.lower() == "content-security-policy"] == [relayproto.SANDBOX], site
        b.close()


def test_server_sandbox_never_narrows_what_the_console_already_allows(run):
    """격리 경로 넷의 콘솔 CSP 는 그대로 가고, 그 `sandbox` 낱말은 모두 서버가 더하는 줄에 있다 — 두 줄의 교집합이 콘솔 것 그대로다."""
    import codeview
    import console
    import isolate
    report = dict(console.REPORT_ASSET_HEADERS)["Content-Security-Policy"]
    sha = "e" * 40
    paths = {"/code/r/m/preview/i.html": codeview.PREVIEW_CSP, "/issues/7/report/3/a/i.html": report,
             SHOW + "i.html": isolate.csp("https://h/c/alice/~t/show/k/"),
             f"/screen/r/{sha}/i.html": isolate.csp(f"https://h/c/alice/~t/screen/r/{sha}/")}
    _open(run, lambda c, sid, req: _ok(headers=[("Content-Security-Policy", paths[req["target"]])])(c, sid, req))
    alice = run.login(run.alice)

    def words(csp):
        return set(next(d for d in csp.split(";") if d.split()[0] == "sandbox").split())
    for path, csp in paths.items():
        b = _with(alice, run, "/c/alice" + path)
        loc = b.header("Location")
        b.close()
        b = _with(alice, run, loc)
        got = [v for k, v in b.hlist if k.lower() == "content-security-policy"]
        b.close()
        assert got == [csp, relayproto.SANDBOX], path
        assert words(csp) <= words(relayproto.SANDBOX), path


def test_guest_referer_does_not_reach_the_owner_console(run):
    seen = []
    _open(run, lambda c, sid, req: (seen.append({k.lower(): v for k, v in req["headers"]}), _ok()(c, sid, req)))
    _share(run)
    bob, alice = run.login(run.bob), run.login(run.alice)
    ref = f"http://127.0.0.1:{run.port}/c/bob/issues/7?q=secret"
    loc = _guest_open(bob, run, headers=_DOC + [("Referer", ref)], site="same-origin")
    assert _done(_with(bob, run, loc, headers=_DOC + [("Referer", ref)], site="same-origin"))[0] == 200
    assert "referer" not in seen[-1] and seen[-1][relayproto.H_GUEST.lower()] == "1"
    own = f"http://127.0.0.1:{run.port}/c/alice/issues/7"                         # 주인의 요청은 보통 길도 표도 그대로다
    for path in ("/issues", SHOW):
        assert _final(alice, run, "/c/alice" + path, headers=_DOC + [("Referer", own)], site="same-origin")[0] == 200
        assert seen[-1]["referer"] == own, path


# ══ #20059 판 4 — 로그인 없는 보기 전용 링크 `/s/<공유 열쇠>` ════════════════

_BAD_LINK = "없거나 끝난 링크다 — 보낸 사람에게 다시 받는다"


def _link_get(r, path, *, wd=None, port=None, method="GET"):
    """로그인 없는 브라우저가 링크를 연다(`wd` 면 그 `wd_link` 쿠키를 싣는다)."""
    h = _DOC + [("Sec-Fetch-Site", "none")] + ([("Cookie", f"a=1; wd_link={wd}")] if wd is not None else [])
    return Raw(port or r.port, method, path, h)


def _link_open(r, link, *, wd=None):
    """링크를 연다 → (표 주소, 새로 받은 `wd_link` — 안 주면 None)."""
    b = _link_get(r, f"/s/{link}/", wd=wd)
    assert (b.status, b.read_all()) == (302, b"")
    b.close()
    cookie = b.header("Set-Cookie")
    return b.header("Location"), cookie and re.match(r"wd_link=([0-9a-f]{32});", cookie).group(1)


@pytest.mark.parametrize("secure", [True, False])
@pytest.mark.parametrize("tail", ["/", "", "/?utm=1"])
def test_link_opens_without_login(run, monkeypatch, tail, secure):
    monkeypatch.setattr(relay.conf, "base_path", lambda: "/watchdog")
    monkeypatch.setattr(relay.conf, "cookie_secure", lambda: secure)
    row = _share(run, kind="link")
    run.conn.execute("UPDATE relay_share SET path='a/b.html' WHERE id=?", (row["id"],))
    run.conn.execute("UPDATE user SET github_login='Alice' WHERE id=?", (run.alice,))        # 주소의 아이디는 늘 소문자다
    run.conn.commit()
    with _server_with_base("/watchdog") as port:
        b = _link_get(run, f"/watchdog/s/{row['link']}{tail}", port=port)
        assert (b.status, b.read_all()) == (302, b"")
        b.close()
    loc = b.header("Location")
    assert re.fullmatch(r"/watchdog/c/alice/~[0-9a-f]{32}" + re.escape(SHOW) + r"a/b\.html", loc), loc
    assert (b.header("Cache-Control"), b.header("Referrer-Policy")) == ("no-store", "no-referrer")
    got = [v for k, v in b.hlist if k.lower() == "set-cookie"]
    want = r"wd_link=([0-9a-f]{32}); Path=/watchdog/s/; HttpOnly; SameSite=Lax" + ("; Secure" if secure else "")
    assert len(got) == 1 and re.fullmatch(want, got[0]), got
    t = _ticket(loc)
    assert (t.sess, t.user_id, t.viewer_id, t.share, t.write, t.anon, t.expires) == (
        "link:" + re.fullmatch(want, got[0]).group(1), run.alice, 0, row["id"], False, True, row["expires"])


def test_link_ticket_reaches_the_console_as_a_view_only_guest(run):
    r = run
    seen = []
    _open(r, lambda c, sid, req: (seen.append(req), _ok()(c, sid, req)))
    row = _share(r, kind="link")
    r.conn.execute("UPDATE relay_share SET can_write=1 WHERE id=?", (row["id"],))            # 행이 쓰기여도 링크는 못 쓴다
    r.conn.commit()
    loc, _wd = _link_open(r, row["link"])
    assert _done(_with(None, r, loc)) == (200, b"ok")                                         # 쿠키 없이 최상위로
    t = _ticket(loc)
    got = [[k, v] for k, v in seen[0]["headers"] if k.lower().startswith("x-watchdog-relay-")]
    assert got == [[relayproto.H_TICKET, t.value], [relayproto.H_VIEWER, t.viewer], [relayproto.H_GUEST, "1"],
                   [relayproto.H_ORIGIN, ORIGIN]]
    assert (seen[0]["target"], seen[0]["user_id"], seen[0]["login"]) == (SHOW, r.alice, "alice")
    post = dict(method="POST", headers=_FETCH, site="cross-site", body=b"x")
    assert _done(_with(None, r, loc + "api", **post)) == (403, "보기만 허용된 공유다\n".encode())
    assert len(seen) == 1
    assert _done(_with(None, r, loc + "__show/state", **post)) == (200, b"ok")
    assert seen[-1]["target"] == SHOW + "__show/state"
    assert r.conn.execute("SELECT last_opened FROM relay_share WHERE id=?", (row["id"],)).fetchone()[0] > 0


def test_link_cookie_keeps_the_viewer(run):
    link = _share(run, kind="link")["link"]
    loc, wd = _link_open(run, link)
    assert _link_open(run, link, wd=wd) == (loc, None)                                        # 같은 브라우저 — 같은 표, 쿠키는 그대로
    other, wd2 = _link_open(run, link)
    assert wd2 not in (None, wd) and other != loc and _ticket(other).viewer != _ticket(loc).viewer
    for bad in ("", "x", "A" * 32, wd + "0", wd[:-1], "link:" + wd):                          # 꼴이 틀린 쿠키는 새로 준다
        loc3, wd3 = _link_open(run, link, wd=bad)
        assert wd3 not in (None, wd, bad) and loc3 not in (loc, other), bad
        assert _ticket(loc3).sess == "link:" + wd3


def test_dead_links_are_indistinguishable(run):
    """없음·끔·기한 지남·주인 꺼짐·다른 경로·팀 공유의 번호 — 상태·머리·본문이 같고 쿠키도 안 준다. 쿠키를 싣고 와도 같다."""
    from server import relayticket
    r = run
    _open(r, _ok())
    off = _share(r, kind="link", key=K2)
    loc, wd = _link_open(r, off["link"])
    assert _done(_with(None, r, loc)) == (200, b"ok")
    _end_share_now(off["id"], r.alice)
    assert _done(_with(None, r, loc)) == (404, "없는 경로다\n".encode())                        # 끄면 이미 연 표도 죽는다
    live, team = _share(r, kind="link"), _share(r, kind="team")
    late = _share(r, kind="link", key="ef" * 16, left=-5)
    nobody = _seen_404(_link_get(r, f"/s/{'0' * 32}/"))
    assert nobody[0] == 404 and _BAD_LINK in nobody[2].decode()
    heads = {k.lower(): v for k, v in nobody[1]}
    assert heads["content-type"] == "text/html; charset=utf-8" and "set-cookie" not in heads
    assert (heads["cache-control"], heads["referrer-policy"]) == ("no-store", "no-referrer")
    key = live["link"]
    for path in ("/s/", "/s//", f"/s/{'0' * 32}", f"/s/{off['link']}/", f"/s/{late['link']}/", f"/s/{team['id']}/",
                 f"/s/{live['id']}", f"/s/{K}/", "/s/None/", f"/s/{key}/x", f"/s/{key}/%EB%8B%A4/y", f"/s/{key}//",
                 f"/s/{key.upper()}G/", f"/s/{key}%0a", f"/s/{key}/.."):
        for cookie in (None, wd, "bad"):
            assert _seen_404(_link_get(r, path, wd=cookie)) == nobody, (path, cookie)
    assert len(relayticket.BOOK) == 0
    _link_open(r, key)                                                                        # 산 링크는 열린다
    r.conn.execute("UPDATE user SET disabled=1 WHERE id=?", (r.alice,))
    r.conn.commit()
    assert _seen_404(_link_get(r, f"/s/{key}/")) == nobody


def test_link_is_reserved_when_the_switch_is_off(run):
    link = _share(run, kind="link")["link"]
    run.set_enabled(False)
    for path in (f"/s/{link}/", f"/s/{'0' * 32}/", "/s/"):
        code, body = _http(run.port, "GET", path)
        assert (code, body["error"]) == (404, "reserved"), path


def test_link_tickets_are_capped_per_share(run):
    from server import relayticket
    other, _wd = _link_open(run, _share(run, kind="link", key=K2)["link"])
    row = _share(run, kind="link")
    locs = [_link_open(run, row["link"])[0] for _ in range(301)]
    assert len([t for t in relayticket.BOOK._by_value.values() if t.share == row["id"]]) == 300
    assert _ticket(locs[0]) is None and _ticket(locs[-1]) is not None and _ticket(other) is not None


@pytest.mark.parametrize("path", [f"/s/{K}/", f"/s/{K}", f"/s/{K}/x/y", "/s/"])
def test_log_path_hides_the_link_key(path):
    assert app.log_path("/watchdog" + path, "/watchdog") == "/watchdog/s/~"
    assert app.log_path(path) == "/s/~"


@pytest.mark.parametrize("path,base,shown", [
    (f"/watchdog//s/{K}/", "/watchdog", "/watchdog//s/~/"),
    (f"/watchdog/%73/{K}/", "/watchdog", "/watchdog/%73/~/"),
    (f"/watchdog/S/{K.upper()}", "/watchdog", "/watchdog/S/~"),
    (f"/s%2F{K}/", "", "/s%2F~/"),
    (f"/watchdog/s/{K}/", "", "/watchdog/s/~/"),                     # 접두를 모르는 서버로 온 것
    (f"//c/alice/~{K}/show/{K2}/a.css", "", "//c/alice/~/show/~/a.css"),
    (f"/api/v1/files/{'a' * 64}", "", f"/api/v1/files/{'a' * 64}"),   # 32자리가 아닌 것은 그대로
    (f"/x/{'a' * 31}/y", "", f"/x/{'a' * 31}/y"),
])
def test_log_path_hides_keys_on_odd_paths(path, base, shown):
    """`/s/`·`/c/` 로 안 읽히는 꼴(겹 빗금, 퍼센트 글자, 대문자)도 404 줄이 stderr 에 남는다 — 열쇠는 지운다."""
    assert app.log_path(path, base) == shown


def test_link_turned_off_between_lookup_and_ticket(run, monkeypatch):
    """행을 읽은 뒤 표를 내기 전에 공유가 꺼진다 — 그 표는 장부에 남지만 첫 쓰기가 공유를 다시 보아 404 다."""
    c = _open(run, _ok())
    row = _share(run, kind="link")
    real = relay.share.by_link

    def late(link, now):
        got = real(link, now)
        _end_share_now(got["id"], run.alice)
        return got
    monkeypatch.setattr(relay.share, "by_link", late)
    loc, _wd = _link_open(run, row["link"])
    assert _ticket(loc).share == row["id"]                                                    # 끄기가 이 표를 못 봤다
    assert _done(_with(None, run, loc)) == (404, "없는 경로다\n".encode())
    assert _ticket(loc) is None and c.frames_of(relayproto.REQ) == []


def test_link_key_not_in_logs(run, capsys, monkeypatch):
    """열쇠는 stderr 에도 `relay.log` 에도 없다 — 여는 길, 틀린 메서드, 처리기가 터진 자취까지."""
    _open(run, _ok())
    link = _share(run, kind="link")["link"]
    loc, wd = _link_open(run, link)
    assert _done(_with(None, run, loc))[0] == 200
    assert _done(_link_get(run, f"/s/{link}/", method="POST"))[0] == 404
    for exc in (RuntimeError("x"), OSError("x")):
        def boom(*_a, _e=exc):
            raise _e
        monkeypatch.setattr(relay.share, "by_link", boom)
        assert _done(_link_get(run, f"/s/{link}/"))[0] == 500
    seen = []

    def logged():
        seen.append(capsys.readouterr().err)
        return "".join(seen).count("GET /s/~ -> 500") == 2
    assert wait_until(logged, 5)
    err = "".join(seen)
    for want in ("GET /s/~ -> 302", "POST /s/~ -> 404", "[server] internal GET /s/~:", "[server] io_error GET /s/~:"):
        assert want in err, want

    def relay_log():
        with open(relay.log_path(), encoding="utf-8") as f:
            return f.read()
    assert wait_until(lambda: " req " in relay_log())
    for secret in (link, wd, _ticket(loc).value, K):
        assert secret not in err and secret not in relay_log()


@pytest.mark.parametrize("piece", ["/call/up/{}/1", "/term/up/{}", "/term/down/{}?after=3"])
def test_call_pieces_leave_no_log_line(run, capsys, piece):
    """통화 소리 조각(이슈 #20871)과 터미널의 잠근 글(이슈 #20898)은 초에 여러 번이라 `relay.log` 와 서버 로그에 안 남긴다."""
    _open(run, _ok())
    for path in ("/c/alice" + piece.format("a" * 32), "/c/alice/code"):
        b = _browse(run, path)
        assert b.status == 200
        b.read_all()
        b.close()

    def relay_log():
        try:
            with open(relay.log_path(), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""
    seen = []

    def logged():
        seen.append(capsys.readouterr().err)
        return "/c/alice/code" in "".join(seen) and " req GET /code " in relay_log()
    assert wait_until(logged, 5)
    for text in (relay_log(), "".join(seen)):
        assert "/call" not in text and "/term" not in text


@pytest.mark.parametrize("path,code,app_line", [(f"/c/alice/call/up/{'a' * 32}/1", 410, False), ("/c/alice/x/call/up/y", 200, True)],
                         ids=["거절된 조각", "조각이 아닌 길"])
def test_refused_call_pieces_and_lookalike_paths_are_logged(run, capsys, path, code, app_line):
    """조용한 것은 잘 간 조각뿐이다. 거절은 `relay.log` 에 남아 도메인 길의 끊김을 나중에 본다(통화 번호는 안 적힌다)."""
    _open(run, lambda c, sid, req: c.respond(sid, code, [("Content-Length", "2")], b"ok"))
    b = _browse(run, path)
    assert b.status == code
    b.read_all()
    b.close()
    seen = []

    def logged():
        seen.append(capsys.readouterr().err)
        try:
            with open(relay.log_path(), encoding="utf-8") as f:
                seen.append(f.read())
        except OSError:
            pass
        text = "".join(seen)
        return f" {code} 2" in text and ("/c/alice/x -> raw" in text) == app_line
    assert wait_until(logged, 5)
    assert "a" * 32 not in "".join(seen)


def test_a_call_piece_lost_with_the_link_is_logged(run, monkeypatch):
    _open(run, _ok())

    def cut(*_a, **_k):
        raise relayproto.Closed(1006, "closed")
    monkeypatch.setattr(relay.Link, "open_stream", cut)
    b = _browse(run, f"/c/alice/call/up/{'a' * 32}/1")
    assert b.status == 502
    b.close()
    with open(relay.log_path(), encoding="utf-8") as f:
        assert " 502 0" in f.read()
