"""알림·링크 물러서기 판정(이슈 #20219 판 3) — `relayreach` 의 판정·재기·`relay.reach` 칸·스레드."""
import json
import os
import socket
import ssl
import threading

import pytest

import notify
import relay_client
import relayreach
import teamapi
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAM = "https://team.example/watchdog"
LAN = "https://192.0.2.7:8443/watchdog"
OK_BODY = json.dumps({"ok": True, "server": "watchdog-server"}).encode()


@pytest.fixture
def conn():
    """콘솔 DB(테스트마다 임시 — 루트 conftest 가 `tracker.DB_PATH` 를 돌린다)를 여는 명시 fixture."""
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    """메모리 값과 멈춤 신호를 시험마다 새로 — 앞 시험이 남긴 값이 판정에 섞이지 않게."""
    monkeypatch.setattr(relayreach, "_LAST", {"domain": None, "lan": None})
    relayreach.stop_event.clear()
    yield
    relayreach.stop_event.set()


class _Rec:
    """`get` 대역 — 부른 인자를 적고 정한 답을 낸다."""

    def __init__(self, status=200, body=OK_BODY, exc=None):
        self.calls, self.status, self.body, self.exc = [], status, body, exc

    def __call__(self, dial_host, port, tls_host, path, timeout):
        self.calls.append((dial_host, port, tls_host, path, timeout))
        if self.exc is not None:
            raise self.exc
        return self.status, self.body


@pytest.mark.parametrize("up, d, l, want", [
    (False, False, False, "direct"), (False, False, True, "direct"), (False, True, False, "direct"), (False, True, True, "direct"),
    (True, True, False, "domain"), (True, True, True, "domain"), (True, False, True, "lan"), (True, False, False, "direct"),
])
def test_pick_eight(up, d, l, want):
    assert relayreach.pick(up, d, l) == want


def test_constants():
    assert relayreach.RUNGS == ("domain", "lan", "direct")
    assert relayreach.PERIOD_SEC == 30.0 and relayreach.PROBE_SEC == 2.0
    assert relayreach.SERVER_NAME == "watchdog-server"
    assert notify.RELAY_REACH_KEY == "relay.reach" and relayreach.KEY == notify.RELAY_REACH_KEY
    assert notify.RELAY_LAN_KEY == "team.lan_url" and relay_client.K_LAN == notify.RELAY_LAN_KEY


def test_health_ok():
    """200+server 이름만 참 — 502·로그인 HTML·다른 서버 이름·JSON 배열은 거짓."""
    assert relayreach.health_ok(200, OK_BODY)
    assert not relayreach.health_ok(502, OK_BODY)
    assert not relayreach.health_ok(200, b"<html><body>login</body></html>")
    assert not relayreach.health_ok(200, json.dumps({"server": "nginx"}).encode())
    assert not relayreach.health_ok(200, json.dumps(["watchdog-server"]).encode())
    assert not relayreach.health_ok(200, b"")
    assert not relayreach.health_ok(200, b"\xff\xfe")


def test_domain_probe_never_dials_lan(monkeypatch):
    monkeypatch.setattr(relay_client, "_lan_dial_target", lambda *a: 1 / 0)
    get = _Rec()
    assert relayreach.probe_domain(TEAM, get=get) is True
    assert len(get.calls) == 1
    dial_host, port, tls_host, path, timeout = get.calls[0]
    assert dial_host == tls_host == "team.example"
    assert port == 443 and path == "/watchdog/api/v1/health" and timeout == relayreach.PROBE_SEC


def test_domain_probe_bad_answer_is_false():
    assert relayreach.probe_domain(TEAM, get=_Rec(status=502)) is False
    assert relayreach.probe_domain(TEAM, get=_Rec(body=b"<html>")) is False


def test_domain_probe_bad_url_skips_get():
    for team in ("", "http://team.example/watchdog", "https:///watchdog", "nonsense"):
        get = _Rec()
        assert relayreach.probe_domain(team, get=get) is False
        assert get.calls == []


def test_lan_probe_dials_ip_with_domain_name():
    get = _Rec()
    assert relayreach.probe_lan(TEAM, LAN, get=get) is True
    assert get.calls == [("192.0.2.7", 8443, "team.example", "/watchdog/api/v1/health", relayreach.PROBE_SEC)]


def test_lan_probe_bad_lan_skips_get():
    for lan in ("", "ftp://192.0.2.7/watchdog", "https://", "https://192.0.2.7:x/watchdog", "http://192.0.2.7/watchdog"):
        get = _Rec()
        assert relayreach.probe_lan(TEAM, lan, get=get) is False, lan
        assert get.calls == []
    get = _Rec()
    assert relayreach.probe_lan("", LAN, get=get) is False
    assert get.calls == []


@pytest.mark.parametrize("exc", [OSError("refused"), ssl.SSLError("bad cert"), socket.timeout("slow")])
def test_probe_errors_are_false(exc):
    assert relayreach.probe_domain(TEAM, get=_Rec(exc=exc)) is False
    assert relayreach.probe_lan(TEAM, LAN, get=_Rec(exc=exc)) is False


def test_rung_now_follows_live_relay_state(monkeypatch):
    assert relayreach.rung_now(True, "up") == "domain"     # 안 잰 상태 — 도메인을 믿는다
    monkeypatch.setitem(relayreach._LAST, "domain", True)
    assert relayreach.rung_now(True, "up") == "domain"
    assert relayreach.rung_now(True, "down") == "direct"
    assert relayreach.rung_now(False, "up") == "direct"
    monkeypatch.setitem(relayreach._LAST, "domain", False)
    monkeypatch.setitem(relayreach._LAST, "lan", True)
    assert relayreach.rung_now(True, "up") == "lan"
    monkeypatch.setitem(relayreach._LAST, "lan", False)
    assert relayreach.rung_now(True, "up") == "direct"


class _Client:
    def __init__(self, state):
        self.state = state

    def status(self):
        return {"state": self.state}


def _wire(monkeypatch, *, on, client, domain=True, lan=True):
    seen = {"domain": 0, "lan": 0}

    def pd(team):
        seen["domain"] += 1
        return domain

    def pl(team, lan_):
        seen["lan"] += 1
        assert lan_ == LAN
        return lan

    monkeypatch.setattr(relay_client, "_read_switch", lambda: (on, "alice"))
    monkeypatch.setattr(relay_client, "CLIENT", client)
    monkeypatch.setattr(relay_client, "lan_url", lambda conn=None: LAN)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    monkeypatch.setattr(relayreach, "probe_domain", pd)
    monkeypatch.setattr(relayreach, "probe_lan", pl)
    return seen


@pytest.mark.parametrize("on, client", [(False, _Client("up")), (True, None), (True, _Client("down")),
                                         (True, _Client("connecting"))])
def test_measure_skips_probes_when_not_linked(monkeypatch, on, client):
    seen = _wire(monkeypatch, on=on, client=client)
    assert relayreach.measure() == "direct"
    assert seen == {"domain": 0, "lan": 0}
    assert relayreach._LAST == {"domain": None, "lan": None}


def test_measure_tries_lan_only_when_domain_fails(monkeypatch):
    seen = _wire(monkeypatch, on=True, client=_Client("up"), domain=True)
    assert relayreach.measure() == "domain"
    assert seen == {"domain": 1, "lan": 0}
    seen = _wire(monkeypatch, on=True, client=_Client("up"), domain=False, lan=True)
    assert relayreach.measure() == "lan"
    assert seen == {"domain": 1, "lan": 1}
    seen = _wire(monkeypatch, on=True, client=_Client("up"), domain=False, lan=False)
    assert relayreach.measure() == "direct"
    assert relayreach._LAST == {"domain": False, "lan": False}


def _updated(conn):
    row = conn.execute("SELECT updated FROM setting WHERE key=?", (relayreach.KEY,)).fetchone()
    return row["updated"] if row else None


def test_record_writes_only_on_change(conn, monkeypatch):
    assert relayreach.record("lan", now="2026-12-11T10:00:00") is True
    first = _updated(conn)
    monkeypatch.setattr(tracker, "_now", lambda: "2099-01-01T00:00:00")
    assert relayreach.record("lan", now="2026-12-11T10:00:30") is False
    assert _updated(conn) == first
    assert relayreach.read() == {"rung": "lan", "since": "2026-12-11T10:00:00"}
    assert relayreach.record("domain", now="2026-12-11T10:01:00") is True
    assert relayreach.read() == {"rung": "domain", "since": "2026-12-11T10:01:00"}
    assert relayreach.read(conn) == {"rung": "domain", "since": "2026-12-11T10:01:00"}
    assert relayreach.record("domain", force=True, now="2026-12-11T10:02:00") is True
    assert relayreach.read() == {"rung": "domain", "since": "2026-12-11T10:02:00"}


def test_record_default_since_is_now(conn, monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-11T11:11:11")
    assert relayreach.record("direct") is True
    assert relayreach.read() == {"rung": "direct", "since": "2026-12-11T11:11:11"}


def test_record_rejects_unknown_rung(conn):
    assert relayreach.record("x") is False
    assert relayreach.record("x", force=True) is False
    assert relayreach.read() == {}


def test_read_bad_shape_is_empty(conn):
    assert relayreach.read() == {}
    for bad in ("not json", "[1, 2]", '"lan"'):
        tracker.setting_set(conn, relayreach.KEY, bad)
        assert relayreach.read() == {}


def test_record_db_error_is_false(monkeypatch, capsys):
    def boom(*a, **k):
        raise OSError("disk gone")
    monkeypatch.setattr(tracker, "connect", boom)
    assert relayreach.record("lan") is False
    assert "[relayreach]" in capsys.readouterr().err


def test_lan_base():
    assert relayreach.lan_base("https://192.0.2.7/watchdog/", "Alice") == "https://192.0.2.7/watchdog/c/alice"
    assert relayreach.lan_base("", "a") == ""
    assert relayreach.lan_base("https://h/x", "") == ""
    assert relayreach.lan_base("ftp://h", "a") == ""


class _Clock:
    """`_loop` 에 넣는 가짜 시계·기다림 — 기다림마다 시계를 그만큼 밀고, 회차 수를 다 돌면 멈춤 신호를 켠다."""

    def __init__(self, rounds, before=None):
        self.t, self.waits, self.left, self.before = 1000.0, [], rounds, before

    def __call__(self):
        return self.t

    def wait(self, sec):
        self.waits.append(sec)
        self.t += sec
        self.left -= 1
        if self.left <= 0:
            relayreach.stop_event.set()
        elif self.before:
            self.before(len(self.waits))
        return relayreach.stop_event.is_set()


def _run_loop(monkeypatch, links, *, rung=None, rounds=None):
    """`links` 차례로 `(on, state)` 를 내며 `_loop` 를 돈다 — `record` 부름 `(rung, force)` 목록과 시계를 낸다."""
    seq = list(links)
    cur = {"i": 0}
    monkeypatch.setattr(relayreach, "_link", lambda: seq[min(cur["i"], len(seq) - 1)])
    monkeypatch.setattr(relayreach, "measure", lambda link=None: rung(*link) if rung else
                        relayreach.pick(link[0] and link[1] == "up", True, False))
    writes = []
    monkeypatch.setattr(relayreach, "record", lambda r, *, force=False, now=None: writes.append((r, force)) or True)
    clock = _Clock(rounds or len(seq), before=lambda n: cur.__setitem__("i", n))
    relayreach._loop(clock=clock, wait=clock.wait)
    return writes, clock


def test_loop_startup_connecting_writes_nothing_then_forces_domain(monkeypatch):
    """콘솔이 뜬 직후 — 중계가 아직 잇는 중이면 칸에 아무것도 안 쓰고 짧게 다시 본다. `up` 이 되면 잰 자리를 force 로 쓴다."""
    writes, clock = _run_loop(monkeypatch, [(True, "off"), (True, "connecting"), (True, "connecting"), (True, "up"),
                                            (True, "up")])
    assert writes == [("domain", True), ("domain", False)]
    assert clock.waits == [relayreach.QUICK_SEC] * 3 + [relayreach.PERIOD_SEC] * 2


def test_loop_relay_down_past_grace_writes_direct(monkeypatch):
    """스위치 켜짐 + 중계 안 이어짐이 `GRACE_SEC` 를 넘겨야 `direct` 를 쓴다 — 그 전에는 짧은 간격으로 기다리기만."""
    n = int(relayreach.GRACE_SEC // relayreach.QUICK_SEC) + 2
    writes, clock = _run_loop(monkeypatch, [(True, "down")] * n)
    assert writes and writes[0] == ("direct", True)
    first_write_round = n - len(writes)          # 몇 번째 회차에 처음 썼나(0부터)
    assert first_write_round * relayreach.QUICK_SEC >= relayreach.GRACE_SEC
    assert (first_write_round - 1) * relayreach.QUICK_SEC < relayreach.GRACE_SEC
    assert set(clock.waits) == {relayreach.QUICK_SEC}


def test_loop_grace_resets_when_relay_comes_up(monkeypatch):
    """중계가 잠깐 이어졌다 다시 끊기면 기다림을 처음부터 다시 잰다."""
    n = int(relayreach.GRACE_SEC // relayreach.QUICK_SEC)
    links = [(True, "down")] * (n - 1) + [(True, "up")] + [(True, "down")] * (n - 1)
    writes, _clock = _run_loop(monkeypatch, links)
    assert writes == [("domain", True)]


def test_loop_switch_off_writes_direct_at_once(monkeypatch):
    """스위치가 꺼져 있으면 기다리지 않고 `direct` 를 쓰고, 긴 간격으로 돈다."""
    writes, clock = _run_loop(monkeypatch, [(False, "off"), (False, "off")])
    assert writes == [("direct", True), ("direct", False)]
    assert clock.waits == [relayreach.PERIOD_SEC] * 2


def test_loop_lan_written_on_measure(monkeypatch):
    """이어진 동안 잰 `lan` 은 바로 쓴다."""
    writes, _clock = _run_loop(monkeypatch, [(True, "up"), (True, "up")], rung=lambda on, st: "lan")
    assert writes == [("lan", True), ("lan", False)]


def test_loop_constants():
    assert relayreach.QUICK_SEC == 2.0 and relayreach.GRACE_SEC == 60.0


def test_loop_survives_probe_and_db_errors(monkeypatch, capsys):
    monkeypatch.setattr(relayreach, "PERIOD_SEC", 0.01)
    monkeypatch.setattr(relayreach, "_link", lambda: (True, "up"))
    rounds = {"measure": 0, "record": []}
    done = threading.Event()

    def measure(link=None):
        rounds["measure"] += 1
        if rounds["measure"] == 1:
            raise OSError("probe blew up")
        return "lan"

    def record(rung, *, force=False, now=None):
        rounds["record"].append(force)
        if len(rounds["record"]) == 1:
            raise RuntimeError("db blew up")
        if len(rounds["record"]) >= 4:
            done.set()
        return True

    monkeypatch.setattr(relayreach, "measure", measure)
    monkeypatch.setattr(relayreach, "record", record)
    t = relayreach.start_thread()
    assert t.name == "relay-reach" and t.daemon
    assert done.wait(5)
    relayreach.stop_event.set()
    t.join(5)
    assert not t.is_alive()
    # 1회차 measure 실패 → 2회차 record(force) 실패 → 3회차 record(force) 성공 → 그 뒤는 force 없음
    assert rounds["record"][:3] == [True, True, False]
    err = capsys.readouterr().err
    assert "probe blew up" in err and "db blew up" in err


def test_server_name_matches_server():
    """서버 모듈은 import 하지 않는다 — 글로만 맞춘다."""
    with open(os.path.join(WD, "server", "app.py"), encoding="utf-8") as f:
        assert 'SERVER_NAME = "watchdog-server"' in f.read()


def test_no_relay_origin_header_read():
    with open(os.path.join(WD, "relayreach.py"), encoding="utf-8") as f:
        assert "Relay-Origin" not in f.read()


def test_relay_client_imported_lazily():
    """`relay_client` 가 맨 위에서 `notify` 를 싣는다 — 여기서는 함수 안에서만 싣는다."""
    import ast
    with open(os.path.join(WD, "relayreach.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in top for a in n.names} | {n.module for n in top if isinstance(n, ast.ImportFrom)}
    assert "relay_client" not in names
