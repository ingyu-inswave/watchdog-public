"""터미널을 허락한 기기(이슈 #20898) — 받기(`termkeys.Gate`), 기기 파일, 누가 어느 걸음을 부를 수 있나, 브라우저 쪽(`web/termwire.js`), `watchdog term`.

콘솔 입구의 시험은 문을 세운 루프백 콘솔(`test_door_gate` 의 `stand`)에 진짜 요청을 보낸다. 중계로 온 요청은 `relay_request` 가 같은 처리기에 넣는다.
값을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다 — 실패 글에 숫자나 열쇠가 찍히지 않게."""
import base64
import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

import console
import defaults
import devdoor
import relayproto
import termcrypt
import termkeys
import tracker
from helpers import relay_request
from test_door_gate import FILE_TOKEN, _db, _oplog, door, stand  # noqa: F401 — 픽스처

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAR, NEAR = ("state", "hi", "show", "wait", "quit"), ("open", "enter", "stop", "self", "seen")
API = ("allow-open", "enter", "seen", "stop", "list", "drop", "off")
GUEST = {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_VIEWER: "fedcba9876543210" * 2, relayproto.H_GUEST: "1"}


def _e(b):
    return base64.b64encode(b).decode()


def _d(s):
    return base64.b64decode(s)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(termkeys, "_clock", c)
    return c


@pytest.fixture
def gate(monkeypatch, clock):
    g = termkeys.Gate()
    monkeypatch.setattr(termkeys, "GATE", g)
    return g


class Browser:
    """새 기기 — `web/termwire.js` 의 `pairAsk` 가 하는 걸음을 파이썬으로 한다."""

    def __init__(self, gate):
        self.gate, self.pair, self.n = gate, termcrypt.Pair(), os.urandom(32)
        self.got = gate.hi(termcrypt.commit(self.pair.pub, self.n), "Chrome · Android", "domain")

    def show(self, pub=None, n=None):
        return self.gate.show(self.got["rid"], pub or self.pair.pub, n or self.n)

    @property
    def tr(self):
        return self.pair.pub, self.n, self.got["pub"], self.got["n"]

    @property
    def code(self):
        return termcrypt.digits(*self.tr)

    @property
    def key(self):
        return termcrypt.device_key(self.pair.shared(self.got["pub"]), termcrypt.transcript(*self.tr))

    def wait(self):
        return self.gate.wait(self.got["rid"])


def _wrong(code):
    return "%06d" % ((int(code) + 1) % 10**6)


# ── 받기 ────────────────────────────────────────────────────────────────────

def test_right_digits_allow_and_share_one_key(gate):
    assert gate.open() == 300
    b = Browser(gate)
    assert gate.seen() is None and b.wait() == {"s": "wait", "id": ""}
    assert gate.enter(b.code) == "none"                      # 원본이 오기 전에는 견줄 것이 없다. 청함은 그대로 산다
    assert b.show() is True and b.show() is True             # 답을 잃고 다시 보낸 것
    seen = gate.seen()
    assert seen["left_tries"] == 2 and seen["label"] == "Chrome · Android" and seen["way"] == "domain"
    assert gate.enter(b.code[:3] + " " + b.code[3:], "거실 폰") == "ok"      # 화면은 세 자리씩 띄워 보인다
    got = b.wait()
    ok = got["s"] == "ok" and termkeys.key_of(got["id"]) == b.key
    assert ok
    row, = termkeys.devices()
    assert (row["id"], row["label"], row["way"]) == (got["id"], "거실 폰", "domain") and "key" not in row
    assert gate.state() == {"open": False, "left": 0, "left_tries": 0}         # 하나 허락하면 닫는다
    assert Browser(gate).got is None


def test_gate_shut_gives_nothing(gate):
    assert Browser(gate).got is None and gate.state() == {"open": False, "left": 0, "left_tries": 0}
    assert gate.enter("000000") == "shut" and gate.wait("x") == {"s": "no", "id": ""} and gate.show("x", b"", b"") is False
    gate.open()
    for _ in range(3):                                       # 닫혔을 때의 청함은 세지 않았다
        assert Browser(gate).got is not None
    gate.stop()
    assert Browser(gate).got is None


def test_quit_ends_only_its_own_ask_and_still_counts(gate):
    """새 기기의 「그만」 — 허락하는 쪽이 아무도 안 기다리는 숫자를 허락하지 못한다."""
    gate.open()
    b = Browser(gate)
    assert b.show()
    for odd in ("x", "", None, 3):
        gate.quit(odd)
    assert gate.seen() is not None                           # 남의 것은 못 끝낸다
    gate.quit(b.got["rid"])
    assert gate.seen() is None and gate.enter(b.code) == "none" and b.wait()["s"] == "no" and termkeys.devices() == []
    assert gate.state()["left_tries"] == 2
    late = Browser(gate)
    assert late.show()
    gate.quit(b.got["rid"])                                  # 늦게 온 「그만」은 새 청함을 안 건드린다
    assert gate.enter(late.code) == "ok"
    gate.quit(late.got["rid"])                               # 허락된 뒤의 「그만」은 허락을 안 거둔다
    assert late.wait()["s"] == "ok" and len(termkeys.devices()) == 1


@pytest.mark.parametrize("what", ["pub", "n", "short", "text"])
def test_commit_must_match(gate, what):
    gate.open()
    b = Browser(gate)
    bad = {"pub": {"pub": termcrypt.Pair().pub}, "n": {"n": os.urandom(32)}, "short": {"pub": b.pair.pub[:64]}, "text": {"n": "x"}}[what]
    assert b.show(**bad) is False
    assert gate.seen() is None and gate.enter(b.code) == "none" and b.wait()["s"] == "no"
    assert b.show() is False                                 # 끝난 청함은 되살지 않는다
    assert gate.enter(b.code) == "none" and termkeys.devices() == []


def test_a_point_off_the_curve_ends_the_ask(gate):
    gate.open()
    odd, n = b"\x04" + bytes(64), bytes(32)
    got = gate.hi(termcrypt.commit(odd, n), "", "domain")
    assert gate.show(got["rid"], odd, n) is False and gate.wait(got["rid"])["s"] == "no"


def test_three_asks_then_shut(gate):
    gate.open()
    first = Browser(gate)                                    # 그만둔 청함
    second = Browser(gate)
    assert first.wait()["s"] == "no" and first.show() is False    # 새 청함이 앞 것을 밀어낸다
    assert second.show() and gate.enter(_wrong(second.code)) == "no" and second.wait()["s"] == "no"      # 틀린 청함
    assert gate.enter(second.code) == "none"                 # 틀린 뒤에 맞는 숫자를 쳐도 늦었다
    third = Browser(gate)
    assert Browser(gate).got is None                         # 넷째는 셋째를 밀어내지도 못한다
    assert third.wait()["s"] == "wait" and gate.state()["open"] is True
    assert third.show() and gate.seen()["left_tries"] == 0
    assert gate.enter(_wrong(third.code)) == "no"
    assert gate.state()["open"] is False and gate.enter(third.code) == "shut" and termkeys.devices() == []


def test_third_ask_can_still_be_allowed(gate):
    gate.open()
    for _ in range(2):
        Browser(gate)
    b = Browser(gate)
    assert b.show() and gate.enter(b.code) == "ok" and b.wait()["s"] == "ok"


def test_a_failed_reveal_counts_and_closes_at_three(gate):
    gate.open()
    for _ in range(3):
        assert Browser(gate).show(n=os.urandom(32)) is False
    assert gate.state()["open"] is False and Browser(gate).got is None


def test_opening_again_gives_no_new_tries(gate, clock):
    gate.open()
    Browser(gate), Browser(gate)
    clock.now += 100
    assert gate.open() == 200                                # 두 화면이 함께 눌러도 받기는 하나다
    assert Browser(gate).got is not None and Browser(gate).got is None


def test_five_minutes(gate, clock):
    gate.open()
    b = Browser(gate)
    b.show()
    clock.now += 299
    assert gate.state() == {"open": True, "left": 1, "left_tries": 2}
    clock.now += 1
    assert gate.state() == {"open": False, "left": 0, "left_tries": 0} and gate.seen() is None
    assert gate.enter(b.code) == "shut" and b.wait()["s"] == "no" and Browser(gate).got is None
    assert termkeys.devices() == []


def test_state_does_not_count(gate):
    gate.open()
    for _ in range(50):
        assert gate.state() == {"open": True, "left": 300, "left_tries": 3}
    assert Browser(gate).got is not None


def test_left_tries_are_told_even_with_no_ask(gate, clock):
    """셋을 다 쓰고도 마지막 청함이 살아 있으면 받기는 열려 있다 — 그것을 알 수 있어야 한다."""
    assert gate.state()["left_tries"] == 0
    gate.open()
    for left in (2, 1, 0):
        b = Browser(gate)
        assert gate.state() == {"open": True, "left": 300, "left_tries": left} and gate.seen() is None
    b.show()
    assert gate.seen()["left_tries"] == 0
    gate.stop()
    gate.open()
    Browser(gate)
    clock.now += 300
    assert gate.state() == {"open": False, "left": 0, "left_tries": 0}


def test_entered_reads_the_gate_through_its_lock(monkeypatch):
    """답의 남은 청함은 받기의 공개된 길로만 읽는다."""
    monkeypatch.setattr(termkeys, "GATE", SimpleNamespace(enter=lambda code, label: "no", state=lambda: {"open": True, "left": 9, "left_tries": 1}))
    assert termkeys._entered("000000", "") == (200, {"s": "no", "open": True, "left_tries": 1})


def test_stop_ends_the_ask(gate):
    gate.open()
    b = Browser(gate)
    b.show()
    gate.stop()
    assert b.wait()["s"] == "no" and gate.enter(b.code) == "shut"


@pytest.mark.parametrize("commit", [b"", b"x" * 31, b"x" * 33, "x" * 32, None])
def test_a_commit_of_another_shape_is_not_taken(gate, commit):
    gate.open()
    assert gate.hi(commit, "", "domain") is None


@pytest.mark.parametrize("code", ["", "12345", "٠" * 6, "abcdef", "1" * 5000, None, 123456])
def test_odd_codes_are_just_wrong(gate, code):
    gate.open()
    b = Browser(gate)
    b.show()
    assert gate.enter(code) == "no" and b.wait()["s"] == "no"


def test_failed_write_keeps_the_ask(gate, monkeypatch):
    gate.open()
    b = Browser(gate)
    b.show()
    with monkeypatch.context() as m:
        m.setattr(termkeys.putfile, "whole", lambda *_a, **_k: (_ for _ in ()).throw(OSError("디스크")))
        with pytest.raises(OSError):
            gate.enter(b.code)
    assert b.wait()["s"] == "wait" and gate.enter(b.code) == "ok"


# ── 기기 파일 ───────────────────────────────────────────────────────────────

def _put(label="폰", way="direct"):
    return termkeys._add(os.urandom(32), label, way)["id"]


def test_file_is_0600_and_survives_half_write(monkeypatch):
    a = _put()
    at = termkeys.path()
    assert stat.S_IMODE(os.stat(at).st_mode) == 0o600
    before = open(at, encoding="utf-8").read()

    def torn(src, dst):
        raise OSError("전원이 나갔다")
    with monkeypatch.context() as m:
        m.setattr(termkeys.putfile.os, "replace", torn)
        with pytest.raises(OSError):
            _put("둘째")
    ok = open(at, encoding="utf-8").read() == before
    assert ok and [d["id"] for d in termkeys.devices()] == [a]
    assert not [n for n in os.listdir(os.path.dirname(at)) if n.startswith(".put-")]


def test_same_label_gets_number():
    for _ in range(3):
        _put("Chrome · Linux")
    assert [d["label"] for d in termkeys.devices()] == ["Chrome · Linux", "Chrome · Linux 2", "Chrome · Linux 3"]
    assert termkeys.free_label("Chrome · Linux") == "Chrome · Linux 4" and termkeys.free_label("새것") == "새것"
    long = "가" * 40
    _put(long)
    assert termkeys.free_label(long) == "가" * 38 + " 2"
    assert termkeys.free_label("\x1b[31m폰\u202e") == "[31m폰"           # 터미널에 찍히는 글이다


def test_numbers_are_not_used_again():
    a, b = _put(), _put()
    assert termkeys.drop(b) is True and termkeys.drop(b) is False and termkeys.key_of(b) is None
    c = _put()
    assert c not in (a, b) and termkeys.key_of(c) is not None
    assert termkeys.drop_all() == 2 and termkeys.devices() == [] and _put() not in (a, b, c)


def _write(text):
    with open(termkeys.path(), "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode())


def _bads():
    return sorted(glob.glob(glob.escape(termkeys.path()) + ".bad-*"))


def _row(num, **over):
    return {"id": str(num), "label": "폰", "key": _e(bytes(32)), "way": "direct", "created": "2027-01-01T09:00:00", **over}


BROKEN = ["", "{", "[]", "{}", b"\xff\xfe", '{"devs": 3}', '{"devs": [3]}', json.dumps({"devs": [_row(1, key="짧다")]}), json.dumps({"devs": [_row(1), _row(2, label=3)]}),
          json.dumps({"devs": [_row(1)], "last": "1"}), json.dumps({"devs": [_row(1)], "last": -1}), json.dumps({"devs": [_row(1)], "last": True})]


@pytest.mark.parametrize("text", BROKEN, ids=range(len(BROKEN)))
def test_broken_file_allows_nobody_and_is_put_aside(text, capfd):
    """읽는 쪽은 아무도 안 허락한 것으로 보고 파일을 안 건드린다. 고쳐 쓰는 쪽은 깨진 것을 곁에 옮겨 두고 빈 목록에서 잇는다."""
    _write(text)
    raw = open(termkeys.path(), "rb").read()
    assert termkeys.devices() == [] and termkeys.key_of("1") is None and termkeys.free_label("폰") == "폰"
    assert _bads() == [] and open(termkeys.path(), "rb").read() == raw and capfd.readouterr().err == ""
    new = _put()
    assert [d["id"] for d in termkeys.devices()] == [new] and termkeys.key_of(new) is not None
    bad, = _bads()
    assert re.fullmatch(r"term-devices\.json\.bad-[0-9]+", os.path.basename(bad)) and stat.S_IMODE(os.stat(bad).st_mode) == 0o600
    ok = open(bad, "rb").read() == raw
    assert ok
    err = capfd.readouterr().err
    assert len(err.splitlines()) == 1 and "term-devices.json.bad-" in err and _e(bytes(32)) not in err and "폰" not in err
    _put()
    assert _bads() == [bad] and len(termkeys.devices()) == 2


@pytest.mark.parametrize("text, first", [
    (json.dumps({"devs": [_row(3, key="짧다")], "last": 7}), 8),                     # 읽히는 `last`
    (json.dumps({"devs": [_row(9, key="짧다")], "last": 7}), 10),
    (json.dumps({"devs": [_row(4), _row(5)], "last": 12}, indent=1)[:-2], 13),       # 끝이 잘렸다
    (json.dumps({"devs": [_row(4), _row(5)], "last": 12}, indent=1).split('"last"')[0], 6),
    ("{", 1)], ids=["last", "id-over-last", "cut-after-last", "cut-before-last", "nothing"])
def test_numbers_go_on_after_a_broken_file(text, first):
    """번호는 `id`·`last` 칸에서만 읽는다 — 허락한 때나 열쇠 안의 숫자를 번호로 알지 않는다."""
    _write(text)
    assert _put() == str(first)


def test_numbers_in_the_open_log_are_not_given_again():
    _db(lambda c: [c.execute("INSERT INTO term_log(pc, dev, opened) VALUES ('lg', ?, '')", (d,)) for d in ("9", "41", "", "x99")] and c.commit())
    _write("{")
    assert _put() == "42"
    _write(json.dumps({"devs": [_row(50, key="짧다")]}))
    assert _put() == "51"


def test_numbers_go_on_when_the_file_is_gone():
    """관제소를 옮기며 파일을 두고 왔어도 연 기록의 번호가 새 기기를 가리키지 않는다."""
    _db(lambda c: c.execute("INSERT INTO term_log(pc, dev, opened) VALUES ('p', '41', '')") and c.commit())
    assert not os.path.exists(termkeys.path()) and _put() == "42" and _put() == "43"


def test_cutting_one_from_a_broken_file_keeps_it_aside():
    _write(json.dumps({"devs": [_row(1), 3], "last": 6}))
    assert termkeys.drop("1") is False and len(_bads()) == 1
    assert _put() == "7" and len(_bads()) == 1                # 빈 목록이 적혔으니 또 옮기지 않는다


def test_an_older_broken_file_is_not_written_over(monkeypatch):
    monkeypatch.setattr(termkeys.time, "time", lambda: 1800000000.0)
    for text in ("{1", "{2"):
        _write(text)
        _put()
    assert [open(b, encoding="utf-8").read() for b in _bads()] == ["{1", "{2"]


def test_a_broken_file_that_cannot_be_kept_is_left_alone(monkeypatch):
    _write("{")
    with monkeypatch.context() as m:
        m.setattr(termkeys.putfile, "whole", lambda *_a, **_k: (_ for _ in ()).throw(OSError("디스크")))
        with pytest.raises(OSError):
            _put()
    assert open(termkeys.path(), encoding="utf-8").read() == "{" and _bads() == []


@pytest.mark.parametrize("text", [None, "{", json.dumps({"devs": [_row(1), _row(2)], "last": 2})], ids=["now-good", "broken-again", "good-again"])
def test_cutting_all_leaves_no_key_anywhere(text):
    """모두 끊기는 파일이 어떤 꼴이든 새로 적고, 곁에 둔 깨진 파일도 지운다 — 거기에도 열쇠가 있다."""
    _write(json.dumps({"devs": [_row(1), 3]}))
    _put()
    assert len(_bads()) == 1
    if text is not None:
        _write(text)
    termkeys.drop_all()
    assert _bads() == [] and json.loads(open(termkeys.path(), encoding="utf-8").read())["devs"] == []
    got = b"".join(open(os.path.join(os.path.dirname(termkeys.path()), n), "rb").read() for n in os.listdir(os.path.dirname(termkeys.path())) if n.startswith("term-devices"))
    assert b'"key"' not in got
    assert int(_put()) > (1 if text != "{" else 0)            # 「{」 에는 읽히는 번호가 없다


def test_unreadable_file_is_not_written_over(monkeypatch):
    _put()

    def shut(*_a, **_k):
        raise PermissionError("못 읽는다")
    with monkeypatch.context() as m:
        m.setattr(termkeys, "open", shut, raising=False)
        with pytest.raises(PermissionError):
            _put("둘째")
    assert len(termkeys.devices()) == 1


def test_two_processes_lose_nothing():
    """콘솔과 명령이 함께 적어도 앞 줄이 안 사라진다."""
    src = ("import os, sys; sys.path.insert(0, sys.argv[1]); import termkeys\n"
           "for _ in range(15): termkeys._add(os.urandom(32), 'x', 'direct')")
    env = {**os.environ, "WATCHDOG_TRACKER_DB": tracker.DB_PATH}
    kids = [subprocess.Popen([sys.executable, "-c", src, ROOT], env=env, stderr=subprocess.PIPE, text=True) for _ in range(3)]
    for k in kids:
        err = k.communicate(timeout=60)[1]
        assert k.returncode == 0, err
    rows = termkeys.devices()
    assert len(rows) == 45 and len({r["id"] for r in rows}) == 45 and len({r["label"] for r in rows}) == 45


# ── 켜짐 ────────────────────────────────────────────────────────────────────

def test_on_needs_setting_a_real_console_and_crypto(monkeypatch):
    _db(lambda c: defaults.put(c, "term.on", "1"))
    monkeypatch.delenv("WATCHDOG_TERM", raising=False)
    assert _db(termkeys.on) is False                         # 시험의 DB 는 사본이다
    with monkeypatch.context() as m:
        m.setattr(termkeys.teamapi, "LIVE_DB", tracker.DB_PATH)
        assert _db(termkeys.on) is True
        m.setattr(termkeys.termcrypt, "_L", None)
        assert _db(termkeys.on) is False
    monkeypatch.setenv("WATCHDOG_TERM", "1")
    assert _db(termkeys.on) is True
    _db(lambda c: defaults.put(c, "term.on", "0"))
    assert _db(termkeys.on) is False                         # 환경변수는 사본만 연다


# ── 누가 부르나 ─────────────────────────────────────────────────────────────

@pytest.fixture
def term(door, gate, relay_srv, monkeypatch):  # noqa: F811
    """켜진 기능, 켜진 문, 등록한 브라우저 하나."""
    monkeypatch.setenv("WATCHDOG_TERM", "1")
    _db(lambda c: defaults.put(c, "term.on", "1"))
    t = SimpleNamespace(door=door, gate=gate, srv=relay_srv, page=door.page_token, cookie=door.register("PC"))

    def near(step, obj=None, *, cookie=t.cookie, token=t.page, headers=None):
        r = door.ask("POST", "/term/pair/" + step, {"Content-Type": "application/json", "X-Watchdog-Token": token,
                                                     **({"Cookie": cookie} if cookie else {}), **(headers or {})}, json.dumps(obj or {}))
        return r.code, r.text

    def far(path, obj=None, *, token=t.page, headers=None, body=None):
        code, _h, data = relay_request(relay_srv, "POST", path, {"Content-Type": "application/json", "X-Watchdog-Token": token, **(headers or {})},
                                       json.dumps(obj or {}).encode() if body is None else body)
        return code, data.decode()

    def api(action, *, token=FILE_TOKEN, headers=None, **form):
        r = door.post("/api/term/" + action, form, {"X-Watchdog-Token": token, **(headers or {})})
        return r.code, r.text
    t.near, t.far, t.api = near, far, api
    return t


def _untouched(t):
    return t.gate.state() == {"open": False, "left": 0, "left_tries": 0} and termkeys.devices() == []


def _self_body():
    return {"pub": _e(termcrypt.Pair().pub), "n": _e(os.urandom(32)), "label": "x"}


def _ask_far(t):
    """중계로 숫자가 뜬 데까지 간 새 기기."""
    pair, n = termcrypt.Pair(), os.urandom(32)
    code, text = t.far("/term/pair/hi", {"commit": _e(termcrypt.commit(pair.pub, n))}, headers={"User-Agent": "Mozilla Android Chrome/1"})
    assert code == 200
    got = json.loads(text)
    code, shown = t.far("/term/pair/show", {"rid": got["rid"], "pub": _e(pair.pub), "n": _e(n)})
    assert (code, json.loads(shown)) == (200, {"ok": True})
    tr = pair.pub, n, _d(got["pub"]), _d(got["n"])
    return SimpleNamespace(rid=got["rid"], code=termcrypt.digits(*tr), said=text + shown,
                           key=termcrypt.device_key(pair.shared(tr[2]), termcrypt.transcript(*tr)))


def test_registered_browser_allows_a_phone_from_the_domain(term):
    assert json.loads(term.near("open")[1]) == {"open": True, "left": 300}
    assert json.loads(term.far("/term/pair/state")[1]) == {"open": True, "left": 300, "left_tries": 3}
    phone = _ask_far(term)
    seen = json.loads(term.near("seen")[1])
    assert seen["seen"]["label"] == "Chrome · Android" and seen["seen"]["way"] == "domain" and seen["seen"]["left_tries"] == 2
    code, text = term.near("enter", {"code": phone.code})
    assert code == 200 and json.loads(text)["s"] == "ok"
    got = json.loads(term.far("/term/pair/wait", {"rid": phone.rid})[1])
    ok = got["s"] == "ok" and termkeys.key_of(got["id"]) == phone.key
    assert ok
    row, = termkeys.devices()
    assert (row["label"], row["way"]) == ("Chrome · Android", "domain")
    # 끊기는 어디서나 — 권한이 줄기만 한다
    assert term.far("/term/pair/drop", {"id": row["id"]})[0] == 200 and termkeys.devices() == []
    assert term.far("/term/pair/drop", {"id": row["id"]})[0] == 404


def test_the_way_is_what_the_console_saw(term):
    """본문이 직접 주소라고 우겨도 중계로 온 청함은 도메인으로 적힌다."""
    lie = {"way": "direct", "relay": False, "label": "관제소 PC"}
    term.near("open")
    pair, n = termcrypt.Pair(), os.urandom(32)
    got = json.loads(term.far("/term/pair/hi", {"commit": _e(termcrypt.commit(pair.pub, n)), **lie})[1])
    term.far("/term/pair/show", {"rid": got["rid"], "pub": _e(pair.pub), "n": _e(n), **lie})
    seen = json.loads(term.near("seen")[1])["seen"]
    assert seen["way"] == "domain" and seen["label"] != "관제소 PC"
    code = termcrypt.digits(pair.pub, n, _d(got["pub"]), _d(got["n"]))
    assert json.loads(term.near("enter", {"code": code, "way": "direct"})[1])["s"] == "ok"
    row, = termkeys.devices()
    assert row["way"] == "domain"


def test_registered_browser_allows_itself(term):
    pair, n = termcrypt.Pair(), os.urandom(32)
    code, text = term.near("self", {"pub": _e(pair.pub), "n": _e(n), "label": "내 노트북"})
    assert code == 200
    got = json.loads(text)
    tr = pair.pub, n, _d(got["pub"]), _d(got["n"])
    ok = termkeys.key_of(got["id"]) == termcrypt.device_key(pair.shared(tr[2]), termcrypt.transcript(*tr))
    assert ok
    row, = termkeys.devices()
    assert (row["label"], row["way"]) == ("내 노트북", "direct")


@pytest.mark.parametrize("step", NEAR)
@pytest.mark.parametrize("token", ["page", "file"])
def test_relay_cannot_allow(term, step, token):
    """중계로 온 요청은 기기 쿠키와 토큰 파일의 값을 함께 실어도 허락하는 쪽이 아니다."""
    head = {"Cookie": term.cookie, "X-Forwarded-For": "127.0.0.1"}
    tok = {"page": term.page, "file": FILE_TOKEN}[token]
    assert term.far("/term/pair/" + step, {**_self_body(), "code": "000000"}, token=tok, headers=head)[0] == 403
    assert _untouched(term)
    term.gate.open()
    phone = _ask_far(term)
    assert term.far("/term/pair/" + step, {**_self_body(), "code": phone.code}, token=tok, headers=head)[0] == 403
    assert term.gate.state()["open"] and term.gate.wait(phone.rid)["s"] == "wait" and termkeys.devices() == []
    assert term.far("/term/pair/state")[0] == 200


@pytest.mark.parametrize("step", NEAR)
def test_direct_needs_door_and_registered_device(term, step):
    body = {**_self_body(), "code": "000000"}
    name = f"wd_dev_{devdoor.config.CONSOLE_PORT}="
    passed = name + devdoor.session_pass(FILE_TOKEN)
    assert term.near(step, body, cookie=passed)[0] == 403                                # 통과 쿠키
    assert term.near(step, body, cookie=passed, token=FILE_TOKEN)[0] == 403
    assert term.near(step, body, cookie="", token=FILE_TOKEN)[0] == 403                  # 명령의 토큰만
    assert term.near(step, body, cookie="")[0] == 401                                    # 미등록 브라우저 — 문이 먼저 끊는다
    fake = name + "wdd_" + "A" * 43
    assert term.near(step, body, cookie=fake)[0] == 401 and term.near(step, body, cookie=fake, token=FILE_TOKEN)[0] == 403
    assert term.near(step, body, cookie=f"{term.cookie}; {term.cookie}", token=FILE_TOKEN)[0] == 403
    assert _untouched(term)
    _db(lambda c: tracker.setting_set(c, devdoor.SETTING, "0"))                          # 문을 껐다 — 등록한 기기여도
    devdoor.reset_for_tests()
    assert term.near(step, body)[0] == 403 and term.near(step, body, token=FILE_TOKEN)[0] == 403
    assert _untouched(term)


@pytest.mark.parametrize("step", NEAR)
def test_cut_device_cannot_allow(term, step):
    _db(lambda c: devdoor.off(c, devdoor.devices(c)[0]["id"]))
    assert term.near(step, _self_body(), token=FILE_TOKEN)[0] == 403 and _untouched(term)


@pytest.mark.parametrize("step", NEAR)
def test_unknown_door_state_refuses(term, step, monkeypatch):
    def shut(*_a, **_k):
        raise devdoor.DoorUnknown("x")
    monkeypatch.setattr(devdoor, "active", shut)
    assert term.near(step, _self_body(), token=FILE_TOKEN)[0] == 403 and _untouched(term)


@pytest.mark.parametrize("step", FAR + NEAR + ("drop",))
def test_guest_and_viewer_are_refused(term, step):
    put = termkeys._add(os.urandom(32), "폰", "domain")["id"]
    body = {**_self_body(), "id": put, "commit": _e(bytes(32)), "code": "000000"}
    term.gate.open()
    owner_ticket = {k: v for k, v in GUEST.items() if k != relayproto.H_GUEST}
    for who in (GUEST, {relayproto.H_GUEST: "1"}, {relayproto.H_GUEST: "0"}, owner_ticket, {relayproto.H_VIEWER: GUEST[relayproto.H_VIEWER]}):
        for token in (term.page, FILE_TOKEN):
            assert term.far("/term/pair/" + step, body, token=token, headers=who)[0] in (403, 404), who
    for token in ("", "틀림".encode().decode("latin-1")):
        assert term.far("/term/pair/" + step, body, token=token)[0] == 403
        assert term.near(step, body, token=token)[0] == 403
    assert len(termkeys.devices()) == 1 and term.gate._left == 3


@pytest.mark.parametrize("action", API)
def test_commands_need_the_file_token_and_no_relay(term, action):
    put = termkeys._add(os.urandom(32), "폰", "domain")["id"]
    form = f"id={put}&code=000000".encode()
    head = {"Content-Type": "application/x-www-form-urlencoded", "Cookie": term.cookie}
    for token in (FILE_TOKEN, term.page):
        assert term.far("/api/term/" + action, token=token, headers=head, body=form)[0] == 403
        assert term.far("/api/term/" + action, token=token, headers={**head, **GUEST}, body=form)[0] == 404
    assert term.api(action, token=term.page, headers={"Cookie": term.cookie}, id=put)[0] == 403       # 화면의 토큰은 명령의 것이 아니다
    assert term.api(action, token="", headers={"Cookie": term.cookie}, id=put)[0] == 403
    assert len(termkeys.devices()) == 1 and term.gate.state()["open"] is False


def test_commands_walk(term):
    assert json.loads(term.api("allow-open")[1])["left"] == 300
    assert json.loads(term.api("seen")[1]) == {"open": True, "left": 300, "left_tries": 3, "seen": None}
    phone = _ask_far(term)
    assert json.loads(term.api("seen")[1])["seen"]["left_tries"] == 2
    got = json.loads(term.api("enter", code=_wrong(phone.code))[1])
    assert got == {"s": "no", "open": True, "left_tries": 2}
    phone = _ask_far(term)
    assert json.loads(term.api("enter", code=phone.code, label="폰")[1])["s"] == "ok"
    row, = json.loads(term.api("list")[1])["devices"]
    assert set(row) == {"id", "label", "way", "created"} and row["label"] == "폰"
    assert term.api("drop", id="99")[0] == 404 and term.api("drop", id=row["id"])[0] == 200
    termkeys._add(os.urandom(32), "폰", "domain")
    assert json.loads(term.api("off")[1]) == {"dropped": 1} and termkeys.devices() == []
    term.api("allow-open")
    assert term.api("stop")[0] == 200 and term.gate.state()["open"] is False
    for action in ("", "nope", "open", "self", "list/x"):
        assert term.api(action)[0] == 404


def _shells(monkeypatch, stuck):
    import termdoor
    monkeypatch.setattr(termdoor, "end_device", lambda dev: list(stuck))
    monkeypatch.setattr(termdoor, "end_all", lambda why: list(stuck))


@pytest.mark.parametrize("stuck", [["beta", "lg"], []])
def test_commands_name_the_shells_that_did_not_end(term, monkeypatch, stuck):
    """끝났는지 모르는 셸이 있으면 답에 싣는다. 기기는 끊긴 채다."""
    _shells(monkeypatch, stuck)
    more = {"stuck": stuck} if stuck else {}
    one = termkeys._add(os.urandom(32), "폰", "domain")["id"]
    code, text = term.api("drop", id=one)
    assert code == 200 and json.loads(text) == {"id": one, **more} and termkeys.devices() == []
    one = termkeys._add(os.urandom(32), "폰", "domain")["id"]
    assert json.loads(term.far("/term/pair/drop", {"id": one})[1]) == {"id": one, **more}
    termkeys._add(os.urandom(32), "폰", "domain")
    assert json.loads(term.api("off")[1]) == {"dropped": 1, **more} and termkeys.devices() == []


def test_off_and_copy_are_404(term, monkeypatch):
    put = termkeys._add(os.urandom(32), "폰", "domain")["id"]

    def all_gone():
        codes = {term.near(s, {**_self_body(), "id": put})[0] for s in FAR + NEAR + ("drop",)}
        codes |= {term.far("/term/pair/" + s, {**_self_body(), "id": put})[0] for s in FAR + NEAR + ("drop",)}
        codes |= {term.api(a, id=put)[0] for a in API}
        return codes == {404} and len(termkeys.devices()) == 1 and not term.gate.state()["open"]
    _db(lambda c: defaults.put(c, "term.on", "0"))
    assert all_gone()
    _db(lambda c: defaults.put(c, "term.on", "1"))
    monkeypatch.delenv("WATCHDOG_TERM")                       # 사본 DB 로 뜬 콘솔
    assert all_gone()


def test_reading_an_address_gives_nothing(term):
    """쓰는 걸음뿐이다 — GET 으로는 어느 것도 답하지 않는다."""
    term.gate.open()
    for step in FAR + NEAR + ("drop",):
        assert term.door.get("/term/pair/" + step, {"X-Watchdog-Token": FILE_TOKEN}, cookie=term.cookie).code == 404
        assert relay_request(term.srv, "GET", "/term/pair/" + step)[0] == 404
    for action in API:
        assert term.door.get("/api/term/" + action, {"X-Watchdog-Token": FILE_TOKEN}).code == 404


def test_every_route_to_the_gate_is_known():
    """받기와 기기 파일에 닿는 길은 둘뿐이고, 상자의 중계(`ar_routes`)는 둘 다 넘기지 않는다."""
    got = {(r.label, r.auth, r.handler) for r in console.POST_ROUTES.routes() if "/term/" in r.label and not r.label.startswith("/settings/term/")}     # 설정 카드의 폼은 받기를 닫기만 한다(`termset_view.handle`)
    pipe = {("/term/open", "header", "_post_term_open"), ("/term/up/<채널>", "header", "_post_term_up")}       # 채널의 길 — 받기에는 안 닿는다(`termdoor`)
    assert got - pipe == {("/term/pair/<걸음>", "header", "_post_term_pair"), ("/api/term/<일>", "header", "_post_api_term")}
    assert not [r for r in console.GET_ROUTES.routes() if "/pair" in r.label or r.label.startswith("/api/term")]
    assert set(termkeys.FAR_STEPS) == set(FAR) | {"drop"} and set(termkeys.NEAR_STEPS) == set(NEAR) and set(termkeys.API_ACTIONS) == set(API)
    with open(os.path.join(ROOT, "plugins", "apirun", "ar_routes.py"), encoding="utf-8") as f:
        assert "term" not in re.findall(r"[a-z]+", "".join(re.findall(r'"(/[^"]*)"', f.read())))


@pytest.mark.parametrize("step, body", [("hi", b"{"), ("hi", b"[]"), ("hi", b'{"commit": 3}'), ("hi", b'{"commit": "%%%"}'), ("hi", b"{}"),
                                        ("show", b'{"rid": 1, "pub": "", "n": ""}'), ("wait", b'{"rid": []}'), ("drop", b'{"id": {}}'), ("hi", b"\xff")])
def test_odd_bodies_are_refused_quietly(term, step, body):
    term.gate.open()
    code, _text = term.far("/term/pair/" + step, body=body)
    assert code in (200, 400, 404) and term.gate._left == 3 and termkeys.devices() == []


def test_replies_and_log_carry_no_digits(term, capfd):
    """여섯 자리는 답, 요청 기록, stderr, 파일 어디에도 없고, 열쇠는 기기 파일에만 있다."""
    said = [term.near("open")[1]]
    wrong = _ask_far(term)
    said += [wrong.said, term.near("seen")[1], term.api("seen")[1], term.near("enter", {"code": _wrong(wrong.code)})[1]]
    phone = _ask_far(term)
    said += [phone.said, term.far("/term/pair/wait", {"rid": phone.rid})[1], term.near("enter", {"code": phone.code, "label": "폰"})[1]]
    said += [term.far("/term/pair/wait", {"rid": phone.rid})[1], term.api("list")[1], repr(term.gate), repr(vars(term.gate))]
    out = capfd.readouterr()
    text = "\n".join([*said, _oplog(), out.out, out.err])
    found = [what for what, v in (("틀린 숫자의 짝", wrong.code), ("숫자", phone.code), ("열쇠", _e(phone.key)), ("열쇠 hex", phone.key.hex())) if v in text]
    assert found == [] and "/term/pair/enter" in _oplog()
    with open(termkeys.path(), encoding="utf-8") as f:
        ok = phone.code not in f.read()
    assert ok


def test_an_error_says_no_value(term, monkeypatch, capfd):
    term.gate.open()
    phone = _ask_far(term)

    def boom(*_a, **_k):
        raise OSError("디스크가 찼다")
    monkeypatch.setattr(termkeys.putfile, "whole", boom)
    code, text = term.near("enter", {"code": phone.code})
    out = capfd.readouterr()
    ok = phone.code not in text + out.err + out.out + _oplog() and _e(phone.key) not in text + out.err
    assert ok and code == 500 and "OSError" in text


# ── 브라우저 쪽 ─────────────────────────────────────────────────────────────

_NODE = r"""
const readline = require('node:readline');
const it = readline.createInterface({input: process.stdin})[Symbol.asyncIterator]();
const say = o => process.stdout.write(JSON.stringify(o) + '\n');
const replies = []; (async () => { for await (const line of it) replies.shift()(JSON.parse(line)); })();
const ask = o => new Promise(ok => { replies.push(ok); say(o); });
// IndexedDB 대역 — 열쇠가 꺼낼 수 없는 채로 들고 나는지 보게 structuredClone 을 거친다
const disk = {};
let line = Promise.resolve();
const slow = setTimeout;
globalThis.setTimeout = (f, ms) => slow(f, ms < 5000 ? ms / 200 : ms);       // 1초마다 묻는 것을 빨리 돌린다. 저장소의 시한은 그대로 둔다
globalThis.indexedDB = {open(name){
  const rq = {}, rows = disk[name] || (disk[name] = new Map());
  const later = f => setTimeout(f, 0);
  const tx = () => {                                         // 읽은 자리에서 이어 적을 수 있고, 거래는 앞 것이 끝나야 시작한다
    const t = {}, todo = []; let over = false, begun = false;
    const prev = line; let free; line = new Promise(ok => { free = ok; });
    const end = f => { if (!over) { over = true; free(); later(() => f && f()); } };
    const step = () => { if (over) return; const j = todo.shift(); if (!j) return end(t.oncomplete);
      try { j.q.result = j.f(); j.q.onsuccess && j.q.onsuccess(); } catch (e) { return end(t.onabort); } later(step); };
    const run = f => { const q = {}; todo.push({q, f}); if (!begun) { begun = true; prev.then(() => later(step)); } return q; };
    t.objectStore = () => ({get: k => run(() => { if (globalThis.diskDeaf) throw Error(); return structuredClone(rows.get(k)); }),
                            put: (v, k) => run(() => { if (globalThis.diskFull) throw Error(); rows.set(k, structuredClone(v)); }),
                            delete: k => run(() => { rows.delete(k); })});
    return t; };
  rq.result = {createObjectStore(){}, transaction: tx, close(){}};
  later(() => { rq.onupgradeneeded && rq.onupgradeneeded(); rq.onsuccess(); });
  return rq; }};
globalThis.document = {querySelector: () => ({getAttribute: () => process.env.PAGE_TOKEN})};
globalThis.WD_BASE = process.env.WD_BASE || '';
globalThis.fetch = async (url, o) => {
  const r = await ask({url, method: o.method, headers: o.headers, body: o.body});
  if (r.lost) throw new TypeError('fetch failed');
  return {status: r.code, ok: r.code < 400, json: async () => JSON.parse(r.text)};
};
let T = require(process.argv[1]);
const e = u => Buffer.from(u).toString('base64'), b = s => new Uint8Array(Buffer.from(s, 'base64'));
(async () => {
  const mode = process.argv[2], out = {mode};
  if (mode === 'many') {                                      // 창을 새로 열며 여러 번 — 사이에 시계를 민다. 한 묶음은 함께 청한다
    const now = Date.now; let off = 0; out.said = [];
    Date.now = () => now() + off;
    for (const round of JSON.parse(process.argv[3])) {
      off += round.skip || 0;
      if ('disk' in round) globalThis[round.disk] = true;
      delete require.cache[require.resolve(process.argv[1])];
      T = require(process.argv[1]);
      out.said.push(...await Promise.all(Array.from({length: round.n || 1}, () => T.pairAsk(d => { say({digits: d}); replies.push(() => {}); }).catch(() => 'threw'))));
    }
    say({done: out});
    process.exit(0);
  }
  out.before = await T.device();
  out.state = await T.pairState();
  const stop = new AbortController();
  try {
    out.said = mode === 'self' ? await T.pairSelf('노트북')
      : await T.pairAsk(d => { say({digits: d}); replies.push(() => {}); if (mode === 'stop') stop.abort(); if (mode === 'full') globalThis.diskFull = true; }, stop.signal);
  } catch (err) { out.threw = err.message; }
  const dev = await T.device();
  out.dev = dev && dev.id;
  if (dev) {
    out.raw = await crypto.subtle.exportKey('raw', dev.key).then(() => 'out', () => 'kept');
    const p = await T.pure.pair(), n = new Uint8Array(32).fill(7);
    const r = await ask({channel: true, pub: e(p.pub), n: e(n)});
    const [up] = await T.pure.channelKeys(await p.shared(b(r.pub)), dev.key, await T.pure.transcript(p.pub, n, b(r.pub), b(r.n)));
    out.frame = e(await T.pure.seal(up, 1, new TextEncoder().encode('c|up'), new TextEncoder().encode('친 글')));
    await T.forget();
    out.after = await T.device();
  }
  out.names = Object.keys(disk);
  say({done: out});
  process.exit(0);
})().catch(err => { console.error(err); process.exit(1); });
"""


def _node(t, mode, *args, on_digits=None, answer=None, base=""):
    """node 의 브라우저 한 대 — 요청은 중계(허락하기는 직접 주소)로 진짜 콘솔에 넣는다. → (끝말, 채널의 난수 둘, 본 걸음들)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — termwire.js 의 허락을 건너뛴다")
    p = subprocess.Popen([node, "-e", _NODE, os.path.join(ROOT, "web", "termwire.js"), mode, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env={**os.environ, "PAGE_TOKEN": t.page, "WD_BASE": base})
    stop = threading.Timer(40, p.kill)
    stop.start()
    hub, steps = None, []
    try:
        while True:
            line = p.stdout.readline()
            assert line, "node 가 멈췄다: " + p.stderr.read()
            m = json.loads(line)
            if "done" in m:
                return m["done"], hub, steps
            if "digits" in m:
                if on_digits:
                    on_digits(m["digits"])
                reply = {}
            elif "channel" in m:
                hub = SimpleNamespace(pair=termcrypt.Pair(), n=os.urandom(32), pub_b=_d(m["pub"]), n_b=_d(m["n"]))
                reply = {"pub": _e(hub.pair.pub), "n": _e(hub.n)}
            else:
                assert m["method"] == "POST" and m["url"].startswith(base + "/term/pair/") and m["headers"]["X-Watchdog-Token"] == t.page
                step = m["url"].rsplit("/", 1)[1]
                steps.append(step)
                reply = answer and answer(step, steps.count(step), json.loads(m["body"]))
                if not reply:
                    code, text = (t.near if mode == "self" else lambda s, o: t.far("/term/pair/" + s, o))(step, json.loads(m["body"]))
                    reply = {"code": code, "text": text}
            p.stdin.write(json.dumps(reply) + "\n")
            p.stdin.flush()
    finally:
        stop.cancel()
        if p.poll() is None:
            p.kill()
        p.communicate()


def _meets(out, hub):
    """브라우저가 IndexedDB 에 둔 열쇠로 잠근 글이 기기 파일의 열쇠로 풀리나."""
    dev = termkeys.key_of(out["dev"])
    up, _down = termcrypt.channel_keys(hub.pair.shared(hub.pub_b), dev, termcrypt.transcript(hub.pub_b, hub.n_b, hub.pair.pub, hub.n))
    return termcrypt.open_(up, _d(out["frame"]), b"c|up") == (1, "친 글".encode())


def test_browser_and_hub_hold_same_key(term):
    term.near("open")
    out, hub, steps = _node(term, "ask", on_digits=lambda d: term.near("enter", {"code": d}), base="/watchdog/c/alice")
    assert out["said"] == "ok" and out["before"] is None and out["state"] == {"open": True, "left": 300, "left_tries": 3}
    assert _meets(out, hub) and out["raw"] == "kept" and out["after"] is None
    assert out["names"] == ["wd-term/watchdog/c/alice"]       # 한 도메인에 사람마다의 관제소가 함께 선다
    assert steps[:3] == ["state", "hi", "show"]


def test_browser_allows_itself(term):
    out, hub, steps = _node(term, "self")
    assert out["said"] == "ok" and _meets(out, hub) and steps == ["state", "self"]
    assert termkeys.devices()[0]["label"] == "노트북"


def test_browser_says_no_and_shut(term):
    out, _hub, _steps = _node(term, "ask")
    assert out["said"] == "shut" and out["dev"] is None and out["state"] == {"open": False, "left": 0, "left_tries": 0}
    term.near("open")
    out, _hub, _steps = _node(term, "ask", on_digits=lambda d: term.near("enter", {"code": _wrong(d)}))
    assert out["said"] == "no" and out["dev"] is None


def test_browser_survives_a_lost_answer(term):
    term.near("open")
    lost = lambda step, n, _body: {"lost": True} if step in ("show", "wait") and n == 1 else None  # noqa: E731
    out, hub, _steps = _node(term, "ask", on_digits=lambda d: term.near("enter", {"code": d}), answer=lost)
    assert out["said"] == "ok" and _meets(out, hub)


def test_browser_can_give_up(term):
    term.near("open")
    out, _hub, steps = _node(term, "stop")
    assert out["said"] == "no" and out["dev"] is None
    assert "quit" in steps and term.gate.seen() is None and term.gate.state()["open"]         # 허락하는 쪽에 숫자가 안 남는다


def test_browser_that_cannot_keep_a_key_takes_it_back(term):
    term.near("open")
    out, _hub, steps = _node(term, "full", on_digits=lambda d: term.near("enter", {"code": d}))
    assert out.get("threw") and out["dev"] is None and steps[-1] == "drop" and termkeys.devices() == []


class Relay:
    """숫자를 맞춰 보는 중계 — 관제소에서 받아 둔 숫자 하나를 쥐고, 새 기기에는 제 공개 열쇠로 직접 답한다. 관제소에는 아무것도 안 간다."""

    def __init__(self, *says):
        self.asks, self.drawn, self.says = {}, [], list(says)      # `says`: 청함마다 `show` 의 답(기본은 안 맞았다)

    def __call__(self, step, _n, body):
        if step == "hi":
            rid, pair, n = "r%d" % len(self.asks), termcrypt.Pair(), os.urandom(32)
            self.asks[rid] = pair, n, body["commit"]
            return self._say({"rid": rid, "pub": _e(pair.pub), "n": _e(n)})
        if step == "show":
            pair, n, commit = self.asks[body["rid"]]
            assert _e(termcrypt.commit(_d(body["pub"]), _d(body["n"]))) == commit
            self.drawn.append(termcrypt.digits(_d(body["pub"]), _d(body["n"]), pair.pub, n))
            return self._say({"ok": bool(self.says and self.says.pop(0))})
        assert step == "wait"
        return self._say({"s": "ok", "id": "1"})

    @staticmethod
    def _say(obj):
        return {"code": 200, "text": json.dumps(obj)}


def _many(term, relay, *rounds):
    out, _hub, steps = _node(term, "many", json.dumps(rounds), answer=relay)
    return out["said"], steps


def test_browser_counts_its_own_tries(term):
    """중계가 관제소 몰래 「안 맞았다」로 답해 가며 숫자를 뽑아도 새 기기가 셋에서 멈춘다. 창을 새로 열어도 이어 센다."""
    relay = Relay()
    said, steps = _many(term, relay, {}, {}, {}, {}, {"skip": 299_000 - 5000}, {"skip": 6000})
    assert said == ["no", "no", "no", "wait", "wait", "no"] and len(relay.drawn) == 4
    assert steps == ["hi", "show"] * 4                          # 다 썼으면 묻지도 않는다
    assert term.gate.state() == {"open": False, "left": 0, "left_tries": 0}


def test_browser_windows_count_together(term):
    """함께 연 창 다섯이 원본을 내놓는 것도 모두 합쳐 셋이다."""
    relay = Relay()
    said, _steps = _many(term, relay, {"n": 5}, {})
    assert sorted(said) == ["no"] * 3 + ["wait"] * 3 and len(relay.drawn) == 3


def test_a_relay_saying_ok_wins_no_more_tries(term):
    """「허락됐다」도 중계가 지어낼 수 있는 답이라 셈을 지우지 않는다."""
    relay = Relay(True, False, True)
    said, _steps = _many(term, relay, {}, {}, {}, {})
    assert said == ["ok", "no", "ok", "wait"] and len(relay.drawn) == 3


@pytest.mark.parametrize("disk", ["diskFull", "diskDeaf"])
def test_browser_that_cannot_count_does_not_ask(term, disk):
    relay = Relay()
    said, steps = _many(term, relay, {}, {"disk": disk})
    assert said == ["no", "threw"] and steps == ["hi", "show"] and len(relay.drawn) == 1


# ── watchdog term ───────────────────────────────────────────────────────────

@pytest.fixture
def cli(term, tmp_path):
    """도는 콘솔에 붙는 명령. 셸 스크립트를 거치니 HOME 과 기록 파일을 임시로 돌린다."""
    def run(*args, popen=False, text="", **env):
        e = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_TOKEN", "WATCHDOG_OPS")}
        e.update(no_proxy="127.0.0.1", HOME=str(tmp_path), HISTFILE="/dev/null", WATCHDOG_TRACKER_DB=tracker.DB_PATH,
                 WATCHDOG_TOKEN_FILE=str(term.door.token_path), WATCHDOG_OPS=term.door.live.base, PYTHONUNBUFFERED="1", **env)
        argv = [os.path.join(ROOT, "bin", "watchdog"), "term", *args]
        if popen:
            return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e, cwd=ROOT)
        return subprocess.run(argv, input=text, capture_output=True, text=True, env=e, timeout=60, cwd=ROOT)
    return run


def _until(p, word):
    got = ""
    stop = threading.Timer(30, p.kill)
    stop.start()
    try:
        while word not in got:
            c = p.stdout.read(1)
            assert c, got + p.stderr.read()
            got += c
        return got
    finally:
        stop.cancel()


def test_cli_allows_after_one_wrong_try(term, cli):
    p = cli("allow", "--name", "거실 폰", popen=True)
    try:
        _until(p, "기다린다")
        phone = _ask_far(term)
        assert "Chrome · Android" in _until(p, "여섯 자리: ")
        p.stdin.write("12ab\n" + _wrong(phone.code) + "\n")           # 꼴이 틀린 글은 보내지 않고 다시 묻는다
        p.stdin.flush()
        assert "2번 더" in _until(p, "2번 더")
        phone = _ask_far(term)
        _until(p, "여섯 자리: ")
        p.stdin.write(phone.code[:3] + " " + phone.code[3:] + "\n")
        p.stdin.flush()
        out, err = p.communicate(timeout=30)
    finally:
        p.kill()
    assert p.returncode == 0, err
    assert "허락했다" in out and term.gate.wait(phone.rid)["s"] == "ok"
    r = cli("list")
    row, = termkeys.devices()
    assert r.returncode == 0 and r.stdout.split("\t")[:2] == [row["id"], "거실 폰"] and "도메인" in r.stdout
    assert cli("off", "77").returncode == 1 and cli("off", row["id"]).returncode == 0
    assert termkeys.devices() == [] and "없다" in cli("list").stdout


def test_cli_without_an_answer_closes_the_gate(term, cli):
    p = cli("allow", popen=True)
    try:
        _until(p, "기다린다")
        _ask_far(term)
        _until(p, "여섯 자리: ")
        _out, err = p.communicate(timeout=30)                       # 입력이 끝났다
    finally:
        p.kill()
    assert p.returncode == 1 and "Traceback" not in err and term.gate.state()["open"] is False


def test_cli_cuts_all_and_says_when_off(term, cli):
    _put(), _put()
    r = cli("off")
    assert r.returncode == 0 and "2대" in r.stdout and termkeys.devices() == []
    _db(lambda c: defaults.put(c, "term.on", "0"))
    r = cli("allow")
    assert r.returncode == 1 and "꺼져" in r.stderr and "Traceback" not in r.stderr
    assert cli("nope").returncode == 2


@pytest.fixture
def cmd(gate, monkeypatch):
    """`bin/term` 을 이 프로세스에 싣고 콘솔 대신 `termkeys.api` 에 바로 잇는다. `nap` 은 쉴 때마다 불린다."""
    path = os.path.join(ROOT, "bin", "term")
    spec = importlib.util.spec_from_loader("_bin_term", importlib.machinery.SourceFileLoader("_bin_term", path))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    spec.loader.exec_module(mod)
    got = SimpleNamespace(mod=mod, gate=gate, asked=[], naps=0, nap=lambda: None, fail=None)

    def ask(action, **form):
        got.asked.append(action)
        if action == got.fail:
            raise mod.No("HTTP 500")
        code, obj = termkeys.api(action, {k: [str(v)] for k, v in form.items()}, trusted=True)
        assert code == 200
        return obj

    def sleep(_sec):
        got.naps += 1
        assert got.naps < 100, "끝나지 않는다"
        got.nap()
    monkeypatch.setattr(mod, "ask", ask)
    monkeypatch.setattr(mod.time, "sleep", sleep)
    return got


def test_cli_says_when_the_three_are_used_up(cmd, capsys):
    """마지막 청함이 숫자까지 못 오고 끊기면 받기는 5분을 채우도록 열려 있다 — 기다리지 않고 다시 치라고 한다."""
    cmd.nap = lambda: cmd.gate.state()["left_tries"] and Browser(cmd.gate)
    assert cmd.mod.main(["term", "allow"]) == 1
    err = capsys.readouterr().err
    assert "세 번을 다 썼다" in err and "다시 친다" in err and cmd.gate.state()["open"] is False
    assert cmd.gate.open() == 300 and cmd.gate.state()["left_tries"] == 3       # 다시 치면 새로 열린다


def test_cli_waits_for_the_last_ask_to_show(cmd, monkeypatch):
    """셋째가 막 왔을 뿐이면 숫자가 뜰 때까지 기다린다."""
    cmd.gate.open()
    bs = [Browser(cmd.gate) for _ in range(3)]
    cmd.nap = lambda: cmd.naps == 4 and bs[2].show()
    monkeypatch.setattr("builtins.input", lambda _q: bs[2].code)
    assert cmd.mod.main(["term", "allow"]) == 0 and len(termkeys.devices()) == 1


def test_cli_third_wrong_try_ends_it(cmd, monkeypatch, capsys):
    def nap():
        cmd.b = Browser(cmd.gate)
        cmd.b.show()
    cmd.nap = nap
    monkeypatch.setattr("builtins.input", lambda _q: _wrong(cmd.b.code))
    assert cmd.mod.main(["term", "allow"]) == 1
    out = capsys.readouterr()
    assert out.out.count("숫자가 다르다") == 2 and "숫자가 다르다" in out.err and "세 번을 다 썼다" in out.err


@pytest.mark.parametrize("stuck", [["beta", "lg"], []])
def test_cli_off_names_the_shells_that_did_not_end(cmd, monkeypatch, capsys, stuck):
    _shells(monkeypatch, stuck)
    one = termkeys._add(os.urandom(32), "폰", "domain")["id"]
    for argv in (["term", "off", one], ["term", "off"]):
        assert cmd.mod.main(argv) == 0
        out = capsys.readouterr().out
        assert "허락을 끊었다" in out
        assert ("beta, lg 셸이 끝났는지 확인하지 못했다" in out) == bool(stuck) and ("확인하지 못했다" in out) == bool(stuck)


@pytest.mark.parametrize("step", ["seen", "enter"])
def test_cli_closes_the_gate_when_the_console_fails(cmd, monkeypatch, capsys, step):
    cmd.gate.open()
    b = Browser(cmd.gate)
    b.show()
    monkeypatch.setattr("builtins.input", lambda _q: b.code)
    cmd.fail = step
    assert cmd.mod.main(["term", "allow"]) == 1
    assert cmd.asked[-1] == "stop" and cmd.gate.state()["open"] is False and "HTTP 500" in capsys.readouterr().err


def test_cli_keeps_the_first_reason_when_stop_fails_too(cmd, monkeypatch, capsys):
    real = cmd.mod.ask

    def ask(action, **form):
        if action in ("seen", "stop"):
            raise cmd.mod.No(action + " 이 안 됐다")
        return real(action, **form)
    monkeypatch.setattr(cmd.mod, "ask", ask)
    assert cmd.mod.main(["term", "allow"]) == 1 and "seen 이 안 됐다" in capsys.readouterr().err
