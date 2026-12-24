"""키에 남은 한도(`ar_limit`, 이슈 #20686). 가짜 HTTPS 서버를 세우지 않고 `_get` 을 갈아 끼워 잰다."""
import json
import os
import sys
import threading
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ar_conf  # noqa: E402
import ar_limit  # noqa: E402
import cache  # noqa: E402

KEY = "sk-or-v1-THE-SECRET-0123"
LABEL = "sk-or-v1-abc...xyz"
REPLY = {"data": {"label": LABEL, "limit": 800, "limit_remaining": 65.52, "usage": 734.48, "limit_reset": None}}
T0 = 1_800_000_000.0


def place(base="https://openrouter.ai/api/v1", key=KEY, name="or"):
    return ar_conf.Place(name, base, ("m",), 0, {}, {}, (), key, "")


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path / "cache"))
    return tmp_path / "cache"


@pytest.fixture
def server(monkeypatch):
    """`_get` 대역. `server.reply` 가 예외면 던진다. `server.calls` 는 부른 수."""
    class Server:
        reply, calls = REPLY, 0

        def get(self, p):
            self.calls += 1
            if isinstance(self.reply, BaseException):
                raise self.reply
            return self.reply
    s = Server()
    monkeypatch.setattr(ar_limit, "_get", s.get)
    return s


def test_reads_limit_and_left(server):
    x = ar_limit.fresh(place(), now=T0)
    assert x == ar_limit.Limit(800.0, 65.52, "", T0, "")
    assert ar_limit.used_pct(x) == 91
    assert ar_limit.last(place()) == x


def test_cache_holds_no_secret_label_or_usage(server, own_cache):
    ar_limit.fresh(place(), now=T0)
    f, = own_cache.iterdir()
    text = f.name + f.read_text()
    assert "65.52" in text
    for bad in (LABEL, "734.48", KEY, "THE-SECRET"):
        assert bad not in text


def test_ttl_and_force(server):
    ar_limit.fresh(place(), now=T0)
    assert ar_limit.fresh(place(), now=T0 + ar_limit.TTL_SEC - 1).at == T0 and server.calls == 1
    assert ar_limit.fresh(place(), force=True, now=T0 + 1).at == T0 + 1 and server.calls == 2
    assert ar_limit.fresh(place(), now=T0 + 1 + ar_limit.TTL_SEC).at == T0 + 1 + ar_limit.TTL_SEC and server.calls == 3


def test_failure_keeps_old_value_and_is_remembered(server):
    ar_limit.fresh(place(), now=T0)
    server.reply = TimeoutError("본문은 싣지 않는다")
    late = T0 + ar_limit.TTL_SEC
    x = ar_limit.fresh(place(), now=late)
    assert x == ar_limit.Limit(800.0, 65.52, "", T0, "TimeoutError") == ar_limit.last(place())
    assert ar_limit.fresh(place(), now=late + 10) == x and server.calls == 2     # 죽은 서버를 TTL 안에 또 묻지 않는다
    assert ar_limit.fresh(place(), force=True, now=late + 11) == x and server.calls == 3
    server.reply = REPLY
    assert ar_limit.fresh(place(), force=True, now=late + 12).why == ""


def test_failure_with_no_value(server):
    server.reply = OSError(KEY)
    assert ar_limit.fresh(place(), now=T0) == ar_limit.Limit(None, None, "", 0, "OSError")
    ar_limit.fresh(place(), now=T0 + 1)
    assert server.calls == 1


@pytest.mark.parametrize("reply, why", [({}, "KeyError"), ({"data": None}, "AttributeError"), ({"data": {}}, "KeyError"),
                                        ({"data": {"limit": "800", "limit_remaining": 1}}, "ValueError"),
                                        ({"data": {"limit": 800, "limit_remaining": True}}, "ValueError")])
def test_strange_reply_is_not_a_value(server, reply, why):
    server.reply = reply
    x = ar_limit.fresh(place(), now=T0)
    assert (x.total, x.left, x.at, x.why) == (None, None, 0, why)


def test_key_without_limit(server):
    server.reply = {"data": {"limit": None, "limit_remaining": None, "limit_reset": "monthly"}}
    x = ar_limit.fresh(place(), now=T0)
    assert x == ar_limit.Limit(None, None, "monthly", T0, "") and ar_limit.used_pct(x) is None


def test_reset_keeps_only_a_short_word(server):
    server.reply = {"data": {"limit": 1, "limit_remaining": 1, "limit_reset": KEY}}
    assert ar_limit.fresh(place(), now=T0).reset == ""


def test_new_key_or_address_starts_over(server):
    ar_limit.fresh(place(), now=T0)
    assert ar_limit.last(place(key="sk-other")) is None
    assert ar_limit.last(place(base="https://openrouter.ai/v2")) is None
    assert ar_limit.last(place(name="two")) is None


def test_concurrent_fresh_asks_once(server, monkeypatch):
    inside, go = threading.Event(), threading.Event()

    def slow(p):
        server.calls += 1
        inside.set()
        go.wait(5)
        return REPLY
    monkeypatch.setattr(ar_limit, "_get", slow)
    got = []
    ts = [threading.Thread(target=lambda: got.append(ar_limit.fresh(place()))) for _ in range(4)]
    for t in ts:
        t.start()
    assert inside.wait(5)
    go.set()
    for t in ts:
        t.join(5)
    assert server.calls == 1 and len(got) == 4 and len(set(got)) == 1


@pytest.mark.parametrize("base, key, yes", [("https://openrouter.ai/api/v1", KEY, True),
                                            ("https://OpenRouter.ai/api/v1", KEY, True),
                                            ("https://openrouter.ai.evil.test/api/v1", KEY, False),
                                            ("https://evil.test/openrouter.ai", KEY, False),
                                            ("http://openrouter.ai/api/v1", KEY, False),    # 키가 평문으로 나간다
                                            ("https://openrouter.ai/api/v1", "", False),
                                            ("", KEY, False)])
def test_asks_only_openrouter_over_tls(server, base, key, yes):
    p = place(base, key)
    assert ar_limit.asks(p) is yes
    if not yes:
        assert ar_limit.fresh(p, force=True) is None and ar_limit.last(p) is None and server.calls == 0


@pytest.mark.parametrize("total, left, pct", [(800, 0.5, 99), (800, 0, 100), (800, -3, 100), (800, 800, 0), (800, 900, 0),
                                              (0.3, 0.06, 80), (800, None, None), (None, 1, None), (0, 0, None)])
def test_used_pct(total, left, pct):
    assert ar_limit.used_pct(ar_limit.Limit(total, left, "", T0, "")) == pct


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.mark.parametrize("reset, now, want", [("daily", _utc(2026, 12, 24, 23, 59), _utc(2026, 12, 25)),
                                              ("daily", _utc(2026, 12, 25), _utc(2026, 12, 26)),
                                              ("weekly", _utc(2026, 12, 24, 3), _utc(2026, 12, 28)),     # 목 → 월
                                              ("weekly", _utc(2026, 12, 28), _utc(2027, 1, 4)),
                                              ("monthly", _utc(2026, 12, 1), _utc(2027, 1, 1)),
                                              ("monthly", _utc(2027, 1, 31, 12), _utc(2027, 2, 1))])
def test_refill_at_is_the_next_utc_boundary_in_local_time(reset, now, want):
    got = ar_limit.refill_at(ar_limit.Limit(1, 1, reset, T0, ""), now.timestamp())
    assert got == want and got.utcoffset() == want.astimezone().utcoffset()


@pytest.mark.parametrize("reset", ["", "yearly"])
def test_no_refill(reset):
    assert ar_limit.refill_at(ar_limit.Limit(1, 1, reset, T0, ""), T0) is None


class _Reply:
    def __init__(self, status, body):
        self.status, self.body = status, body

    def read(self, n):
        return self.body[:n]


@pytest.fixture
def wire(monkeypatch):
    """`ar_relay._connection` 대역 — `_get` 이 무엇을 어디로 보내고 무슨 답을 버리는지."""
    import ar_relay

    class Wire:
        status, body, sent, closed = 200, json.dumps(REPLY).encode(), None, False

        def connect(self, base, timeout, ctx):
            self.base, self.timeout, self.ctx = base, timeout, ctx
            return self

        def request(self, method, path, headers):
            self.sent = (method, path, headers)

        def getresponse(self):
            return _Reply(self.status, self.body)

        def close(self):
            self.closed = True
    w = Wire()
    monkeypatch.setattr(ar_relay, "_connection", w.connect)
    return w


def test_get_sends_the_key_to_the_places_own_address(wire):
    assert ar_limit._get(place()) == REPLY
    method, path, headers = wire.sent
    assert (method, path, headers["Authorization"]) == ("GET", "/api/v1/key", f"Bearer {KEY}")
    assert wire.base == "https://openrouter.ai/api/v1" and wire.timeout == 10 and wire.ctx.check_hostname and wire.closed


@pytest.mark.parametrize("status, body, why", [(401, f'{{"error": "{KEY}"}}'.encode(), "HTTP 401"),
                                               (302, b"", "HTTP 302"), (204, b"", "HTTP 204"),
                                               (200, b"{" + b" " * (64 * 1024) + b"}", "ValueError"),
                                               (200, b"<html>", "JSONDecodeError")])
def test_why_is_status_or_exception_name_only(wire, status, body, why):
    wire.status, wire.body = status, body
    assert ar_limit.fresh(place(), now=T0).why == why and wire.closed
