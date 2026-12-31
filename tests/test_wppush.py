"""관제소 자기 키로 보내는 웹 푸시(`wppush`, 이슈 #20775) — 키 만들기, 요청 꼴, 서명, 실패 낱말, 비밀이 새지 않는지.

구글 서버에는 보내지 않는다. `urlopen` 은 대역이고, 되돌림(3xx) 시험만 루프백에 작은 서버를 띄운다."""
import base64
import http.server
import io
import json
import os
import stat
import subprocess
import threading
import time
import urllib.error

import pytest

import config
import fcm
import fileview
import wppush

ADDR = "wp:cSECRET-reg:APA91bSECRET-0123456789"
BARE = ADDR[len("wp:"):]
NOW = 1_800_000_000
DATA = {"c": "t", "s": "잠근 글"}
# P-256 공개 키 SPKI 의 머리 — 뒤에 점 65바이트가 붙는다
SPKI = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")


def _openssl(*args, input=None):
    return subprocess.run(["openssl", *args], input=input, capture_output=True, check=True).stdout


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Resp:
    status = 201

    def read(self):
        return b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """`urlopen` 대역 — 받은 요청을 적고, 정해 둔 것(상태 코드·(코드, 본문)·예외)을 차례로 낸다. 비면 201."""

    def __init__(self):
        self.seen, self.waits, self.items = [], [], []

    def __call__(self, req, timeout=None):
        self.seen.append(req)
        self.waits.append(timeout)
        item = self.items.pop(0) if self.items else 201
        if isinstance(item, BaseException):
            raise item
        code, body = item if isinstance(item, tuple) else (item, b"")
        if code in (200, 201):
            return Resp()
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body))


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t


class Env:
    def __init__(self, path):
        self.path = path
        self.fake = Fake()
        self.clock = Clock()
        self.sender = wppush.Sender(path, urlopen=self.fake, now=self.clock)

    def send(self, **kw):
        kw.setdefault("high", True)
        self.sender.send(ADDR, DATA, **kw)

    def auth(self, i=-1):
        """i 번째 요청의 `Authorization` → (JWT, k)."""
        head = self.fake.seen[i].get_header("Authorization")
        assert head.startswith("vapid t=")
        token, key = head[len("vapid t="):].split(", k=")
        return token, key


@pytest.fixture
def env(tmp_path):
    path = str(tmp_path / "app-push-key.pem")
    wppush.make_key(path)
    return Env(path)


# ── 키 ──────────────────────────────────────────────────────────────────────

def test_make_key_600_and_public(tmp_path):
    """키는 600 이고, 공개 키는 압축하지 않은 P-256 점 65바이트다. 다시 만들면 다른 키다."""
    path = tmp_path / "new" / "app-push-key.pem"
    old = os.umask(0)
    try:
        first = wppush.make_key(str(path))
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert first == wppush.Sender(str(path)).public() and wppush.Sender(str(path)).ready()
    point = _b64d(first)
    assert len(first) == 87 and len(point) == 65 and point[0] == 4
    assert wppush.make_key(str(path)) != first
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert os.listdir(path.parent) == ["app-push-key.pem"]


def test_make_key_failure_keeps_old_key(tmp_path, monkeypatch):
    """바꿔 쓰기가 지면 옛 키가 그대로고 임시 파일이 남지 않는다."""
    path = tmp_path / "own" / "app-push-key.pem"
    wppush.make_key(str(path))
    before = path.read_bytes()

    def boom(*a):
        raise OSError("disk")

    monkeypatch.setattr(wppush.os, "replace", boom)
    with pytest.raises(OSError):
        wppush.make_key(str(path))
    assert path.read_bytes() == before and os.listdir(path.parent) == ["app-push-key.pem"]


def test_drop_key(tmp_path):
    path = tmp_path / "app-push-key.pem"
    wppush.make_key(str(path))
    wppush.drop_key(str(path))
    assert not path.exists()
    wppush.drop_key(str(path))          # 없어도 조용히 지난다


def test_public_empty_when_missing_or_broken(tmp_path):
    """파일이 없거나 P-256 키가 아니면 준비가 안 된 것이다."""
    bad = {
        "empty": b"",
        "junk": b"x",
        "rsa": _openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"),
        "p384": _openssl("ecparam", "-name", "secp384r1", "-genkey", "-noout"),
        "k256": _openssl("ecparam", "-name", "secp256k1", "-genkey", "-noout"),
    }
    for name, raw in bad.items():
        (tmp_path / name).write_bytes(raw)
    for name in ("missing", *bad):
        s = wppush.Sender(str(tmp_path / name))
        assert not s.ready() and s.public() == "", name


def test_killed_openssl_is_not_remembered_as_a_bad_key(env, monkeypatch):
    """openssl 이 신호로 죽은 것은 키 탓이 아니다 — 깨진 키로 기억하면 다시 띄울 때까지 바로 보내기가 모두 진다."""
    real = wppush.subprocess.run
    monkeypatch.setattr(wppush.subprocess, "run", lambda *a, **k: wppush.subprocess.CompletedProcess(a, -9, b"", b""))
    assert env.sender.fault() == "push" and env.sender.public() == ""
    monkeypatch.setattr(wppush.subprocess, "run", real)
    assert env.sender.fault() == "" and len(env.sender.public()) == 87
    os.unlink(env.path)
    assert env.sender.fault() == "no_key"


def test_key_file_reread_when_changed(env):
    """키 파일이 바뀌거나 지워지면 다음 부름이 따라간다."""
    first = env.sender.public()
    second = wppush.make_key(env.path)
    assert env.sender.public() == second != first
    wppush.drop_key(env.path)
    assert env.sender.public() == "" and not env.sender.ready()


# ── 요청 꼴 ─────────────────────────────────────────────────────────────────

def test_send_request(env):
    env.send()
    req = env.fake.seen[0]
    assert req.full_url == wppush.SEND_URL + BARE
    assert req.get_method() == "POST"
    head = {k.lower(): v for k, v in req.header_items()}
    assert head["ttl"] == "86400" and head["urgency"] == "high"
    assert head["content-type"] == "application/octet-stream"
    assert "content-encoding" not in head
    assert json.loads(req.data) == DATA
    assert env.auth()[1] == env.sender.public()
    env.sender.send("wp:a/../b?c#d", DATA, high=False, ttl=60)
    req = env.fake.seen[1]
    assert req.full_url == wppush.SEND_URL + "a%2F..%2Fb%3Fc%23d"
    assert req.get_header("Urgency") == "normal" and req.get_header("Ttl") == "60"
    assert "topic" not in head and req.get_header("Topic") is None
    env.sender.send("wp:a", DATA, high=True, fold="wd-watch-0123")
    assert env.fake.seen[2].get_header("Topic") == "wd-watch-0123"


def test_send_timeout_is_one_budget(env):
    """`timeout` 은 부름 전체의 시한이라 요청은 남은 만큼만 기다리고, 다했으면 보내지 않는다."""
    env.send()
    env.send(timeout=3)
    assert env.fake.waits[0] == fcm.HTTP_TIMEOUT and 0 < env.fake.waits[1] <= 3
    with pytest.raises(fcm.FcmError) as e:
        env.send(timeout=0)
    assert e.value.code == "push" and len(env.fake.seen) == 2


def test_jwt_verifies(env, tmp_path):
    """JWT 는 요청의 `k` 로 맞춰 볼 수 있는 ES256 서명이다."""
    env.send()
    token, key = env.auth()
    head, claims, sig = token.split(".")
    assert json.loads(_b64d(head)) == {"typ": "JWT", "alg": "ES256"}
    c = json.loads(_b64d(claims))
    assert c["aud"] == "https://fcm.googleapis.com" and c["sub"] == "mailto:push@example.com"
    assert NOW < c["exp"] <= NOW + 86400

    raw = _b64d(sig)
    assert len(raw) == 64
    ints = b""
    for half in (raw[:32], raw[32:]):
        v = half.lstrip(b"\0") or b"\0"
        v = (b"\0" + v) if v[0] & 0x80 else v
        ints += bytes([2, len(v)]) + v
    (tmp_path / "sig.der").write_bytes(bytes([0x30, len(ints)]) + ints)
    (tmp_path / "pub.der").write_bytes(SPKI + _b64d(key))
    (tmp_path / "msg").write_bytes(f"{head}.{claims}".encode())
    _openssl("dgst", "-sha256", "-verify", str(tmp_path / "pub.der"), "-keyform", "DER",
             "-signature", str(tmp_path / "sig.der"), str(tmp_path / "msg"))


def test_signature_always_64_bytes(env):
    """r 이나 s 가 짧거나 앞에 0 이 붙어도 64바이트다."""
    for _ in range(50):
        env.clock.t += 7 * 3600
        env.send()
        assert len(_b64d(env.auth()[0].split(".")[2])) == 64
    short, long = b"\x01" * 31, b"\x00" + b"\x80" * 32
    body = bytes([2, len(short)]) + short + bytes([2, len(long)]) + long
    assert wppush._raw(bytes([0x30, len(body)]) + body) == b"\x00" + short + b"\x80" * 32


def test_jwt_reused(env):
    """JWT 는 6시간 동안 다시 쓰고, 키가 바뀌면 바로 새로 만든다."""
    env.send()
    env.clock.t += 60
    env.send()
    assert env.auth(0) == env.auth(1)
    env.clock.t += 12 * 3600
    env.send()
    assert env.auth(2)[0] != env.auth(1)[0]
    assert json.loads(_b64d(env.auth(2)[0].split(".")[1]))["exp"] > env.clock.t
    env.sender.frozen().send("wp:a", {"c": "1", "s": "2"}, high=True)
    assert env.auth(3) == env.auth(2)                          # 사본도 같은 서명을 쓴다 — 보내기는 늘 사본으로 한다
    wppush.make_key(env.path)
    env.send()
    assert env.auth(4)[0] != env.auth(3)[0] and env.auth(4)[1] != env.auth(3)[1]


# ── 실패 ────────────────────────────────────────────────────────────────────

def _fail(env, item):
    env.fake.items = [item]
    with pytest.raises(fcm.FcmError) as e:
        env.send()
    return e.value


def test_status_words(env):
    for code in (200, 201):
        env.fake.items = [code]
        env.send()
    for item, word in ((404, "gone"), (410, "gone"), (401, "key"), (403, "key"), (429, "limit"), (413, "size"),
                       ((400, b"payload must be less than 4096 bytes"), "size"), ((400, b"bad"), "push"),
                       (500, "push"), (302, "push")):
        e = _fail(env, item)
        assert (e.code, e.maybe) == (word, False), item


def test_network_words(env, tmp_path):
    e = _fail(env, urllib.error.URLError("refused"))
    assert (e.code, e.maybe) == ("unreached", False)
    e = _fail(env, TimeoutError("read"))
    assert (e.code, e.maybe) == ("push", True)
    (tmp_path / "broken.pem").write_text("x")
    for name, word in (("missing.pem", "no_key"), ("broken.pem", "key")):
        fake = Fake()
        with pytest.raises(fcm.FcmError) as got:
            wppush.Sender(str(tmp_path / name), urlopen=fake).send(ADDR, DATA, high=True)
        assert got.value.code == word and not fake.seen, name


def test_no_secret_in_errors(env, tmp_path):
    """어느 실패에도 폰 주소와 키가 따라 나오지 않는다."""
    pem = open(env.path).read()
    secrets = [BARE, "SECRET", pem.splitlines()[1]]
    errors = [_fail(env, item) for item in
              (404, 401, 429, 413, (400, ADDR.encode()), 500, 302, urllib.error.URLError(ADDR),
               TimeoutError(ADDR), RuntimeError(pem))]
    (tmp_path / "broken.pem").write_text(pem[:60])
    for path in ("missing.pem", "broken.pem"):
        with pytest.raises(fcm.FcmError) as got:
            wppush.Sender(str(tmp_path / path)).send(ADDR, DATA, high=True)
        errors.append(got.value)
    with pytest.raises(fcm.FcmError) as got:
        env.sender.send(ADDR, {"s": "\ud800"}, high=True)
    errors.append(got.value)
    for e in errors:
        assert e.__cause__ is None and e.__context__ is None, e.code
        for s in secrets:
            assert s not in str(e) and s not in repr(e)


def test_redirect_not_followed(env, monkeypatch):
    """푸시 서버가 되돌려도 따라가지 않는다 — 서명이 다른 곳으로 가면 안 된다."""
    paths = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            paths.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

        def do_GET(self):
            paths.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(wppush, "SEND_URL", f"http://127.0.0.1:{server.server_port}/send/")
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("no_proxy", "127.0.0.1")
        with pytest.raises(fcm.FcmError) as got:
            wppush.Sender(env.path).send(ADDR, DATA, high=True)
    finally:
        server.shutdown()
        server.server_close()
    assert got.value.code == "push" and paths == ["/send/" + BARE]


# ── 사본, 표지, 비밀 자리 ───────────────────────────────────────────────────

def test_frozen_outlives_file(env, tmp_path):
    """`frozen()` 은 파일이 바뀌거나 지워져도 쥔 키로 보낸다."""
    old = env.sender.public()
    held = env.sender.frozen()
    wppush.make_key(env.path)
    held.send(ADDR, DATA, high=True)
    assert held.public() == old and env.auth()[1] == old
    wppush.drop_key(env.path)
    held.send(ADDR, DATA, high=True)
    assert held.ready() and env.auth()[1] == old
    empty = env.sender.frozen()                     # 키가 없을 때 뜬 사본은 키가 생겨도 없는 채다
    wppush.make_key(env.path)
    assert not empty.ready() and empty.public() == ""
    with pytest.raises(fcm.FcmError) as got:
        empty.send(ADDR, DATA, high=True)
    assert got.value.code == "no_key"


def test_dead_mark_and_is_wp():
    mark = wppush.dead_mark("wp:a")
    assert mark.startswith("!wp:") and "wp:a" not in mark and mark != wppush.dead_mark("wp:b")
    assert wppush.is_wp("wp:a") and wppush.is_wp(mark)
    assert not wppush.is_wp("a:b") and not wppush.is_wp(fcm.dead_mark("a"))
    assert fcm.is_dead(mark)
    assert wppush.dead_mark("a:b") == fcm.dead_mark("a:b")


def test_key_is_a_secret_whatever_its_name(tmp_path, monkeypatch):
    """환경변수로 이름을 바꿔도 비밀 키는 화면에 안 나간다."""
    key = tmp_path / "somewhere" / "push-key"
    monkeypatch.setattr(config, "APP_PUSH_KEY", str(key))
    assert fileview.is_secret(os.path.realpath(key), None)
    assert fileview.is_secret(str(tmp_path / "other" / "app-push-key.pem"), None)


def test_tests_never_see_the_live_key(tmp_path):
    assert config.APP_PUSH_KEY.startswith(str(tmp_path)) and not os.path.exists(config.APP_PUSH_KEY)
    assert "WATCHDOG_APP_PUSH_KEY" not in os.environ
