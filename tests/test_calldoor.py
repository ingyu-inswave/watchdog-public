"""통화 주소(이슈 #20871, `calldoor`) — 콘솔을 진짜 소켓에 띄워 가짜 `call` 제공자로 잰다."""
import contextlib
import http.client
import json
import threading
import urllib.parse

import pytest

import calldoor
import console
import plugin_registry
import secretary_ledger
import secretgate
import tracker
from helpers import LiveConsole

TOKEN = "call-token"
CID = "0123456789abcdef0123456789abcdef"


class Fake:
    """`call` 제공자 대역 — 받은 것을 적어 두고, `CID` 만 아는 통화다."""

    def __init__(self):
        self.calls, self.gate = [], threading.Event()

    def available(self):
        return True

    def start(self, iid, who, device, take=False, mic=None, **more):
        self.calls.append(("start", iid, who, device, take, *more.items()))
        if iid == 9:
            return {"error": "busy", "why": "다른 기기에서 통화 중", "other": {"device": "폰", "iid": 1, "secs": 3}}
        return {"call": CID}

    def up(self, cid, seq, data):
        self.calls.append(("up", cid, seq, data))
        return "" if cid == CID else "gone"

    def down(self, cid, after):
        self.calls.append(("down", cid, after))
        if cid != CID:
            return None

        def lines():
            yield b'{"n":1,"t":"state","s":"listen"}\n'
            self.gate.wait(10)
            yield b'{"n":2,"t":"tick"}\n'
        return lines()

    def act(self, cid, name, fields):
        self.calls.append(("act", cid, name, fields))
        return {"ok": True, "why": ""} if cid == CID else {"ok": False, "why": "gone"}

    def now(self):
        return {"call": CID, "iid": 1, "device": "폰", "secs": 4, "state": "listen"}

    def words(self, who):
        self.calls.append(("words", who))
        return {"mute": "T2dn", "unmute": "T2dn", "cut": "T2dn", "back": "T2dn", "card": "T2dn"}


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    logged = []
    monkeypatch.setattr(console, "_log", lambda method, path, tok, code: logged.append((method, path, code)))
    with LiveConsole() as lc:
        yield lc, logged


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "call", f)
    return f


def _open(lc, method, path, body=None, token=TOKEN):
    c = http.client.HTTPConnection("127.0.0.1", urllib.parse.urlsplit(lc.base).port, timeout=10)
    c.request(method, path, body, {"X-Watchdog-Token": token} if token else {})
    return c, c.getresponse()


def _req(lc, method, path, body=None, token=TOKEN):
    c, r = _open(lc, method, path, body, token)
    data = r.read()
    c.close()
    return r.status, json.loads(data)


ROUTES = [("POST", "/call/start", b"{}"), ("POST", f"/call/up/{CID}/1", b"x"), ("GET", f"/call/down/{CID}", None),
          ("POST", f"/call/act/{CID}", b"{}"), ("GET", "/call/now", None), ("GET", "/call/words", None)]


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_no_token_is_403_and_the_provider_is_not_touched(live, fake, method, path, body):
    lc, _ = live
    assert _req(lc, method, path, body, token="")[0] == 403
    assert _req(lc, method, path, body, token="wrong")[0] == 403
    assert fake.calls == []


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_no_provider_is_404(live, monkeypatch, method, path, body):
    lc, _ = live
    monkeypatch.delitem(plugin_registry.PROVIDERS, "call", raising=False)
    assert _req(lc, method, path, body)[0] == 404


@pytest.mark.parametrize("method,path,body", [("POST", "/call/up/{}/1", b"x"), ("GET", "/call/down/{}", None),
                                              ("POST", "/call/act/{}", b'{"name":"mute"}')])
def test_unknown_call_is_410(live, fake, method, path, body):
    lc, _ = live
    assert _req(lc, method, path.format("f" * 32), body) == (410, {"error": "gone"})


def test_piece_and_its_bytes_reach_the_provider_without_a_log_line(live, fake):
    lc, logged = live
    piece = bytes([0, 4]) + b"\x00\xff\r\n" + b"ghp_" + b"a" * 36        # 비밀값 꼴의 바이트도 훑지 않고 그대로 간다
    assert _req(lc, "POST", f"/call/up/{CID}/7", piece) == (200, {"ok": True})
    assert fake.calls == [("up", CID, 7, piece)]
    assert logged == []
    assert secretgate.skip_reason(f"/call/up/{CID}/7")
    assert _req(lc, "POST", f"/call/up/{'f' * 32}/1", b"x")[0] == 410 and logged == []
    assert _req(lc, "POST", f"/call/up/{CID}/x", b"x")[0] == 400


def test_piece_over_64kb_is_413(live, fake):
    lc, _ = live
    assert calldoor.PART_MAX == 64 * 1024
    assert _req(lc, "POST", f"/call/up/{CID}/1", b"x" * calldoor.PART_MAX)[0] == 200
    assert _req(lc, "POST", f"/call/up/{CID}/2", b"x" * (calldoor.PART_MAX + 1))[0] == 413
    assert [c[2] for c in fake.calls] == [1]


def test_down_flows_line_by_line(live, fake):
    lc, logged = live
    c, r = _open(lc, "GET", f"/call/down/{CID}?after=5")
    assert r.status == 200 and r.headers["Content-Type"] == calldoor.CTYPE
    assert json.loads(r.readline()) == {"n": 1, "t": "state", "s": "listen"}      # 둘째 줄이 나기 전에 첫 줄이 온다
    fake.gate.set()
    assert json.loads(r.readline())["n"] == 2 and r.readline() == b""
    c.close()
    assert fake.calls == [("down", CID, 5)]
    assert logged == [("GET", f"/call/down/{CID}?after=5", 200)]


def test_start_passes_who_device_and_take(live, fake, monkeypatch):
    lc, _ = live
    monkeypatch.setattr(console.auth, "acting_user", lambda: 3)
    body = json.dumps({"iid": "12", "device": "  폰  ", "take": True}).encode()
    assert _req(lc, "POST", "/call/start", body) == (200, {"call": CID})
    assert fake.calls == [("start", 12, 3, "폰", True)]
    code, obj = _req(lc, "POST", "/call/start", b'{"iid": 9}')
    assert code == 409 and obj["error"] == "busy" and obj["other"]["device"] == "폰"
    for bad in (b"", b"[1]", b'{"iid": 0}', b'{"iid": "x"}'):
        assert _req(lc, "POST", "/call/start", bad)[0] == 400


def test_an_idea_call_needs_no_issue(live, fake, monkeypatch):
    lc, _ = live
    monkeypatch.setattr(console.auth, "acting_user", lambda: 3)
    for body in ({"idea": True, "device": "폰"}, {"idea": True, "iid": 12, "device": "폰"}):       # 번호를 함께 보내도 안 본다
        assert _req(lc, "POST", "/call/start", json.dumps(body).encode())[0] == 200
        assert fake.calls[-1] == ("start", 0, 3, "폰", False, ("idea", True))
    assert _req(lc, "POST", "/call/start", b'{"idea": 1}')[0] == 400            # 참이라고 적은 것만
    fake.start = lambda *a, **k: {"error": "noidea", "why": "꺼져 있어요"}
    assert _req(lc, "POST", "/call/start", b'{"idea": true}') == (409, {"error": "noidea", "why": "꺼져 있어요"})
    for name, more in (("ask", {"seq": 4}), ("back", {}), ("leaving", {}), ("end", {"why": "net"})):
        assert _req(lc, "POST", f"/call/act/{CID}", json.dumps({"name": name, **more}).encode())[0] == 200
        assert fake.calls[-1] == ("act", CID, name, more)
    fake.now = lambda: {"call": CID, "iid": 0, "idea": True, "device": "폰", "secs": 4, "state": "quiet"}
    assert _req(lc, "GET", "/call/now") == (200, fake.now())                   # 0번 이슈가 조수인지 묻지 않는다


def test_an_idea_call_may_go_on_from_something(live, fake):
    """`from` 은 꼴만 잰다 — 무엇인지는 제공자가 푼다. 이슈 통화에는 안 넘긴다."""
    lc, _ = live
    for ref in ("a" * 32, "u-20270101-120000-ab-0123456789"):
        assert _req(lc, "POST", "/call/start", json.dumps({"idea": True, "from": ref}).encode())[0] == 200
        assert fake.calls[-1][-2:] == (("idea", True), ("seed", ref))
    for none in ("", None):
        assert _req(lc, "POST", "/call/start", json.dumps({"idea": True, "from": none}).encode())[0] == 200
        assert fake.calls[-1][-1] == ("idea", True)
    n = len(fake.calls)
    for bad in ("../x", "가", "a" * 101, 7, ["a"], "a\n"):
        assert _req(lc, "POST", "/call/start", json.dumps({"idea": True, "from": bad}).encode())[0] == 400, bad
    assert len(fake.calls) == n
    assert _req(lc, "POST", "/call/start", json.dumps({"iid": 12, "from": "a" * 32}).encode())[0] == 200
    assert fake.calls[-1] == ("start", 12, None, "", False)
    fake.start = lambda *a, **k: {"error": "seed", "why": "정리하는 중이다"}
    assert _req(lc, "POST", "/call/start", b'{"idea": true, "from": "abc"}') == (409, {"error": "seed", "why": "정리하는 중이다"})


def test_act_and_now(live, fake):
    lc, _ = live
    assert _req(lc, "POST", f"/call/act/{CID}", b'{"name":"heard","line":4,"i":1}') == (200, {"ok": True, "why": ""})
    assert fake.calls == [("act", CID, "heard", {"line": 4, "i": 1})]
    for name in ("give", "edit", "shut", "write"):          # 맡기기와 고치는 판
        assert _req(lc, "POST", f"/call/act/{CID}", json.dumps({"name": name, "line": 4}).encode())[0] == 200
        assert fake.calls[-1] == ("act", CID, name, {"line": 4})
    assert _req(lc, "POST", f"/call/act/{CID}", b'{"name":"rm"}')[0] == 400
    assert _req(lc, "GET", "/call/now") == (200, fake.now())
    fake.now = lambda: None
    assert _req(lc, "GET", "/call/now") == (200, {})


def test_now_marks_the_secretary(live, fake):
    """띠와 상태 칸이 「조수와 통화 중」이라 적으려면 조수 이슈인지 알아야 한다(이슈 #20871) — 조수일 때만 `sec` 가 더 붙는다."""
    lc, _ = live
    with contextlib.closing(tracker.connect()) as conn:
        sec = tracker.create(conn, "조수", tags=secretary_ledger.TAG, size="S")
        plain = tracker.create(conn, "일", size="S")
    for iid, want in ((sec, True), (plain, None)):
        fake.now = lambda iid=iid: {"call": CID, "iid": iid, "device": "폰", "secs": 1, "state": "listen"}
        code, got = _req(lc, "GET", "/call/now")
        assert code == 200 and got["iid"] == iid and got.get("sec") is want


def test_start_passes_app_only_when_true(live, fake):
    lc, _ = live
    for body in ({"iid": 12, "app": True}, {"idea": True, "app": True}):
        assert _req(lc, "POST", "/call/start", json.dumps(body).encode())[0] == 200
        assert fake.calls[-1][-1] == ("app", True), body
    for no in ("yes", 1, "true", False, None):
        assert _req(lc, "POST", "/call/start", json.dumps({"iid": 12, "app": no}).encode())[0] == 200
        assert fake.calls[-1] == ("start", 12, None, "", False), no


def test_words_come_from_the_provider_for_this_person(live, fake, monkeypatch):
    lc, logged = live
    monkeypatch.setattr(console.auth, "acting_user", lambda: 3)
    code, got = _req(lc, "GET", "/call/words")
    assert code == 200 and set(got) == {"mute", "unmute", "cut", "back", "card"} and fake.calls == [("words", 3)]
    assert logged == [("GET", "/call/words", 200)]
    fake.words = lambda who: {"error": "off", "why": "안 깔렸어요"}
    assert _req(lc, "GET", "/call/words") == (404, {"error": "off", "why": "안 깔렸어요"})
    fake.words = lambda who: {"error": "fail", "why": "못 만들었어요"}
    assert _req(lc, "GET", "/call/words") == (503, {"error": "fail", "why": "못 만들었어요"})
