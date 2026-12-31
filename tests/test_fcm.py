"""fcm.py — Firebase 로 푸시 한 건 보내기(이슈 #20594 판 1 Task 1).

시험 키는 시험 안에서 만든 일회용이고, 가짜 urlopen 이 요청을 모은다. 구글에는 닿지 않고 진짜 키 파일도 읽지 않는다."""
import base64
import http.client
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse

import pytest

import fcm

TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
ADDR = "fcm-addr-SECRET-0123456789"
ACCESS = "ya29.ACCESS-SECRET"


def _openssl(*args, input=None):
    return subprocess.run(["openssl", *args], input=input, capture_output=True, check=True).stdout


@pytest.fixture(scope="module")
def keypair(tmp_path_factory):
    d = tmp_path_factory.mktemp("fcmkey")
    pem = _openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048").decode()
    (d / "priv.pem").write_text(pem)
    pub = d / "pub.pem"
    pub.write_bytes(_openssl("pkey", "-in", str(d / "priv.pem"), "-pubout"))
    return pem, str(pub), d


def _verify(pub, msg, sig, tmp):
    (tmp / "m.bin").write_bytes(msg)
    (tmp / "s.bin").write_bytes(sig)
    return subprocess.run(["openssl", "dgst", "-sha256", "-verify", pub, "-signature", str(tmp / "s.bin"),
                           str(tmp / "m.bin")], capture_output=True).returncode


def _b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Resp:
    def __init__(self, body):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """urlopen 대역. `token`·`send` 줄에 결과를 쌓는다 — dict 는 200 JSON, (코드, 본문) 은 그 코드의 오류, Exception 은 그대로 던진다.
    줄이 비면 기본(토큰은 정상 발급, 보내기는 200). `gate`(Event)가 있으면 토큰 요청이 그것이 열릴 때까지 막히고,
    `delay` 초만큼 자다 답하며, `hook` 은 보내기 요청이 올 때 한 번 불린다."""

    def __init__(self):
        self.calls = []
        self.q = {"token": [], "send": []}
        self.issued = 0
        self.gate = None
        self.entered = threading.Event()
        self.delay = 0
        self.hook = None
        self.bodies = []          # 오류로 돌려준 응답 몸통 — 닫혔는지 본다

    def __call__(self, req, timeout=None):
        url = req.full_url
        kind = "token" if url == TOKEN_URL else "send"
        self.calls.append({"kind": kind, "url": url, "headers": {k.lower(): v for k, v in req.header_items()},
                           "body": req.data, "timeout": timeout})
        if kind == "token":
            if self.gate is not None:
                self.entered.set()
                self.gate.wait(10)
            if self.delay:
                time.sleep(self.delay)
        item = self.q[kind].pop(0) if self.q[kind] else None
        if kind == "send" and self.hook:
            hook, self.hook = self.hook, None
            hook()
        if isinstance(item, Exception):
            raise item
        if isinstance(item, tuple):
            code, body = item
            fp = io.BytesIO(body)
            self.bodies.append(fp)
            raise urllib.error.HTTPError(url, code, "x", {}, fp)
        if item is None:
            if kind == "token":
                self.issued += 1
                item = {"access_token": ACCESS + str(self.issued), "expires_in": 3600}
            else:
                item = {"name": "projects/p/messages/1"}
        return Resp(json.dumps(item).encode())

    def of(self, kind):
        return [c for c in self.calls if c["kind"] == kind]


def _keyfile(tmp_path, pem, *, project="proj-1", **over):
    info = {"type": "service_account", "project_id": project, "client_email": "svc@proj-1.iam.example",
            "private_key": pem}
    info.update(over)
    p = tmp_path / "svc.json"
    p.write_text(json.dumps(info))
    return str(p)


@pytest.fixture
def env(tmp_path, keypair):
    pem, pub, kd = keypair
    fake = Fake()
    clock = [1_000_000.0]
    path = _keyfile(tmp_path, pem)
    s = fcm.Sender(path, urlopen=fake, now=lambda: clock[0])
    return type("E", (), {"s": s, "fake": fake, "clock": clock, "path": path, "pem": pem, "pub": pub,
                          "kd": kd, "tmp": tmp_path})


def test_sign_verifies(keypair, tmp_path):
    pem, pub, _ = keypair
    msg = b"header.claims"
    sig = fcm.sign_rs256(pem, msg)
    assert len(sig) == 256
    assert _verify(pub, msg, sig, tmp_path) == 0
    assert _verify(pub, msg + b"x", sig, tmp_path) != 0


def test_sign_bad_key_is_key_error():
    with pytest.raises(fcm.FcmError) as e:
        fcm.sign_rs256("not a pem", b"x")
    assert e.value.code == "key"


def test_ready(tmp_path, keypair):
    pem = keypair[0]
    assert not fcm.Sender(str(tmp_path / "none.json")).ready()
    assert fcm.Sender(_keyfile(tmp_path, pem)).ready()
    for bad in ({"type": "authorized_user"}, {"project_id": ""}, {"client_email": 5}, {"private_key": None}):
        assert not fcm.Sender(_keyfile(tmp_path, pem, **bad)).ready(), bad
    (tmp_path / "svc.json").write_text("{not json")
    assert not fcm.Sender(str(tmp_path / "svc.json")).ready()


def test_token_request_shape(env, keypair):
    env.clock[0] = 1_700_000_000.0
    env.s.send(ADDR, {"c": "a"}, high=True)
    t = env.fake.of("token")
    assert len(t) == 1
    assert t[0]["timeout"] == fcm.HTTP_TIMEOUT == 5
    assert t[0]["headers"]["content-type"] == "application/x-www-form-urlencoded"
    form = urllib.parse.parse_qs(t[0]["body"].decode())
    assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
    head, claims, sig = form["assertion"][0].split(".")
    assert json.loads(_b64d(head)) == {"alg": "RS256", "typ": "JWT"}
    c = json.loads(_b64d(claims))
    assert c["iss"] == "svc@proj-1.iam.example" and c["scope"] == SCOPE and c["aud"] == TOKEN_URL
    assert c["exp"] - c["iat"] == 3600 and c["iat"] == 1_700_000_000
    assert _verify(env.pub, f"{head}.{claims}".encode(), _b64d(sig), env.tmp) == 0


def test_token_cached(env):
    env.s.send(ADDR, {}, high=True)
    env.clock[0] += 100
    env.s.send(ADDR, {}, high=True)
    assert len(env.fake.of("token")) == 1 and len(env.fake.of("send")) == 2
    env.clock[0] += 4199          # 발급 뒤 4299초 — 만료 5분 앞(3300초)을 넘겼으니 다시 받는다
    env.s.send(ADDR, {}, high=True)
    assert len(env.fake.of("token")) == 2
    env.clock[0] += 3299          # 새 토큰 발급 뒤 3299초 — 만료 5분 앞(3300초) 직전은 그대로
    env.s.send(ADDR, {}, high=True)
    assert len(env.fake.of("token")) == 2
    env.clock[0] += 1
    env.s.send(ADDR, {}, high=True)
    assert len(env.fake.of("token")) == 3


def test_send_body(env):
    env.s.send(ADDR, {"c": "abcd", "s": "sealed=="}, high=True)
    s = env.fake.of("send")[0]
    assert s["url"] == "https://fcm.googleapis.com/v1/projects/proj-1/messages:send"
    assert s["headers"]["authorization"] == f"Bearer {ACCESS}1"
    assert s["headers"]["content-type"].startswith("application/json")
    assert s["timeout"] == 5
    assert json.loads(s["body"]) == {"message": {"token": ADDR, "data": {"c": "abcd", "s": "sealed=="},
                                                 "android": {"priority": "HIGH", "ttl": "86400s"}}}
    env.s.send(ADDR, {"c": "x"}, high=False, ttl=600)
    m = json.loads(env.fake.of("send")[1]["body"])["message"]
    assert m["android"] == {"priority": "NORMAL", "ttl": "600s"}
    assert "notification" not in m
    env.s.send(ADDR, {"c": "x"}, high=True, ttl=3600, fold="wd-watch-0123")
    m = json.loads(env.fake.of("send")[2]["body"])["message"]
    assert m["android"] == {"priority": "HIGH", "ttl": "3600s", "collapse_key": "wd-watch-0123"}


def _err(env, *items, kind="send"):
    env.fake.q[kind].extend(items)
    with pytest.raises(fcm.FcmError) as e:
        env.s.send(ADDR, {"c": "x"}, high=True)
    if kind == "token":
        env.clock[0] += fcm.FAIL_TTL + 1          # 토큰 실패 기억(FAIL_TTL)을 지나가게 한다
    return e.value


def test_errors(env, tmp_path):
    bad_tok = json.dumps({"error": {"status": "INVALID_ARGUMENT",
                                    "message": f"The registration token is not a valid FCM registration token {ADDR}"}}).encode()
    assert _err(env, (404, b'{"error":{"status":"NOT_FOUND","details":[{"errorCode":"UNREGISTERED"}]}}')).code == "gone"
    assert _err(env, (404, b'{"error":{"status":"NOT_FOUND","message":"Requested entity was not found."}}')).code == "push"
    assert _err(env, (404, b"")).code == "push"
    assert _err(env, (400, bad_tok)).code == "gone"
    assert _err(env, (400, b'{"error":{"status":"INVALID_ARGUMENT","message":"Invalid JSON payload"}}')).code == "push"
    assert _err(env, (429, b"{}")).code == "limit"
    assert _err(env, (500, b"boom")).code == "push"
    assert _err(env, (503, b"")).code == "push"
    assert _err(env, urllib.error.URLError("refused")).code == "push"
    assert _err(env, TimeoutError("slow")).code == "push"
    assert _err(env, ConnectionResetError("rst")).code == "push"


def test_401_retries_once_with_new_token(env):
    env.fake.q["send"].append((401, b"{}"))
    env.s.send(ADDR, {"c": "x"}, high=True)          # 두 번째는 성공
    assert len(env.fake.of("token")) == 2 and len(env.fake.of("send")) == 2
    assert env.fake.of("send")[1]["headers"]["authorization"] == f"Bearer {ACCESS}2"


def test_401_twice_is_push(env):
    e = _err(env, (401, b"{}"), (401, b"{}"))
    assert e.code == "push"
    assert len(env.fake.of("send")) == 2 and len(env.fake.of("token")) == 2


def test_token_endpoint_errors(env):
    assert _err(env, (400, b'{"error":"invalid_grant"}'), kind="token").code == "key"
    assert _err(env, (500, b""), kind="token").code == "push"
    assert _err(env, urllib.error.URLError("down"), kind="token").code == "push"
    assert _err(env, {"nothing": 1}, kind="token").code == "push"
    assert env.fake.of("send") == []


def test_no_key_and_bad_key(tmp_path, keypair):
    fake = Fake()
    s = fcm.Sender(str(tmp_path / "missing.json"), urlopen=fake)
    with pytest.raises(fcm.FcmError) as e:
        s.send(ADDR, {}, high=True)
    assert e.value.code == "no_key"
    for over in ({"private_key": "garbage"}, {"project_id": ""}, {"type": "x"}):
        s = fcm.Sender(_keyfile(tmp_path, keypair[0], **over), urlopen=fake)
        with pytest.raises(fcm.FcmError) as e:
            s.send(ADDR, {}, high=True)
        assert e.value.code == "key", over
    (tmp_path / "svc.json").write_text("{nope")
    with pytest.raises(fcm.FcmError) as e:
        fcm.Sender(str(tmp_path / "svc.json"), urlopen=fake).send(ADDR, {}, high=True)
    assert e.value.code == "key"
    assert fake.calls == []


def test_key_file_reread_when_changed(env, keypair):
    env.s.send(ADDR, {}, high=True)
    assert "/projects/proj-1/" in env.fake.of("send")[0]["url"]
    _keyfile(env.tmp, keypair[0], project="proj-2")
    os.utime(env.path, (1, 1))
    env.s.send(ADDR, {}, high=True)
    assert "/projects/proj-2/" in env.fake.of("send")[1]["url"]
    assert len(env.fake.of("token")) == 2          # 키가 바뀌면 옛 토큰을 버린다


def test_unreadable_key_file_recovers_after_chmod(env):
    """읽을 수 없던 키 파일이 chmod 로 읽히게 되면 서버를 다시 띄우지 않아도 쓴다(mtime·size 는 그대로다)."""
    os.chmod(env.path, 0)
    try:
        assert not env.s.ready()
        with pytest.raises(fcm.FcmError) as e:
            env.s.send(ADDR, {}, high=True)
        assert e.value.code == "key"
        os.chmod(env.path, 0o600)
        assert env.s.ready()
        env.s.send(ADDR, {}, high=True)
        assert len(env.fake.of("send")) == 1
    finally:
        os.chmod(env.path, 0o600)


def test_threads_share_one_token(env):
    errs = []

    def go():
        try:
            env.s.send(ADDR, {"c": "x"}, high=True)
        except Exception as e:      # noqa: BLE001
            errs.append(e)

    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and len(env.fake.of("token")) == 1 and len(env.fake.of("send")) == 8


def _chain(e):
    """예외와 그 원인·맥락을 끝까지 걷는다."""
    seen, todo = [], [e]
    while todo:
        x = todo.pop()
        if x is None or any(x is y for y in seen):
            continue
        seen.append(x)
        todo += [x.__cause__, x.__context__]
    return seen


def test_no_secret_in_errors(env, tmp_path, keypair):
    pem = keypair[0]
    body_lines = [ln for ln in pem.splitlines() if ln and not ln.startswith("-----")]
    assert len(body_lines) > 20
    secrets = [ADDR, ACCESS, "PRIVATE KEY", *body_lines]
    leak = (ADDR + ACCESS).encode()
    seen = []
    for items, kind in (((404, b"UNREGISTERED" + leak),), "send"), (((404, leak),), "send"), \
            (((400, b"registration token " + leak),), "send"), \
            (((429, leak),), "send"), (((500, leak),), "send"), (((401, leak), (401, leak)), "send"), \
            ((urllib.error.URLError(ADDR + ACCESS),), "send"), ((OSError(ADDR),), "send"), \
            ((http.client.BadStatusLine(ADDR),), "send"), ((http.client.IncompleteRead(leak),), "send"), \
            ((ValueError(ADDR + ACCESS),), "send"), \
            (((400, leak),), "token"), (((500, leak),), "token"), ((urllib.error.URLError(ACCESS),), "token"), \
            ((json.JSONDecodeError("x", pem, 3),), "token"):
        env.clock[0] += 10_000          # 캐시된 토큰을 만료시켜 토큰 요청부터 다시 타게 한다
        seen.append(_err(env, *items, kind=kind))
    # 키 파일 쪽: 없음·깨진 JSON(문서 전체가 예외에 실리는 꼴)·잘못된 PEM·UTF-8 이 아닌 파일
    (tmp_path / "bad.json").write_text("{" + pem)
    (tmp_path / "bin.json").write_bytes(b"\xff\xfe" + pem.encode())
    for path in (str(tmp_path / "none.json"), str(tmp_path / "bad.json"), str(tmp_path / "bin.json"),
                 _keyfile(tmp_path, pem, private_key="garbage " + pem)):
        with pytest.raises(fcm.FcmError) as e:
            fcm.Sender(path, urlopen=Fake()).send(ADDR, {}, high=True)
        seen.append(e.value)
    with pytest.raises(fcm.FcmError) as e:
        fcm.sign_rs256("garbage " + pem, b"m")
    seen.append(e.value)
    # 본문을 못 짓는 꼴
    for data in ({"c": "\ud800" + ADDR}, {"c": object()}):
        with pytest.raises(fcm.FcmError) as e:
            env.s.send(ADDR, data, high=True)
        seen.append(e.value)
    assert len(seen) == 15 + 4 + 1 + 2
    for e in seen:
        assert e.code in {"no_key", "key", "gone", "limit", "push"}
        for x in _chain(e):
            assert x is e, (e.code, type(x))      # 원인·맥락이 하나도 안 이어진다
        for text in (str(e), repr(e), repr(e.args)):
            for sec in secrets:
                assert sec not in text, (e.code, sec[:12])
        assert e.__traceback__ is not None


def test_error_responses_are_closed(env):
    for items in ([(404, b"UNREGISTERED")], [(500, b"x")], [(401, b"x"), (401, b"x")]):
        env.fake.q["send"].extend(items)
        with pytest.raises(fcm.FcmError):
            env.s.send(ADDR, {"c": "x"}, high=True)
    env.clock[0] += 10_000
    env.fake.q["token"].append((500, b"x"))
    with pytest.raises(fcm.FcmError):
        env.s.send(ADDR, {"c": "x"}, high=True)
    assert len(env.fake.bodies) == 5 and all(b.closed for b in env.fake.bodies), [b.closed for b in env.fake.bodies]


def test_http_client_and_body_errors_are_fcm_errors(env):
    for exc in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b"ab"),
                http.client.InvalidURL("x"), http.client.RemoteDisconnected("x"), ValueError("v"), RuntimeError("r")):
        assert _err(env, exc).code == "push", exc
    for exc in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b"ab")):
        env.clock[0] += 10_000          # 캐시된 토큰을 만료시켜 토큰 요청을 다시 타게 한다
        assert _err(env, exc, kind="token").code == "push", exc
    n = len(env.fake.calls)
    for data in ({"c": "\ud800"}, {"c": object()}, {"c": {1, 2}}, {"c": b"bytes"}):
        with pytest.raises(fcm.FcmError) as e:
            env.s.send(ADDR, data, high=True)
        assert e.value.code == "push", data
    with pytest.raises(fcm.FcmError) as e:
        env.s.send(ADDR, {"c": "x"}, high=True, ttl="abc")
    assert e.value.code == "push"
    with pytest.raises(fcm.FcmError) as e:
        env.s.send("\ud800", {"c": "x"}, high=True)
    assert e.value.code == "push"
    assert len(env.fake.calls) == n          # 본문을 못 지으면 구글에 묻지도 않는다


def test_ready_and_cached_sends_do_not_wait_for_refresh(env):
    env.s.send(ADDR, {}, high=True)                   # 토큰 1 — 만료 3600초 뒤
    env.clock[0] += 3400                              # 만료 5분 앞 안쪽, 아직 유효
    env.fake.gate = threading.Event()
    t1 = threading.Thread(target=lambda: env.s.send(ADDR, {"c": "refresher"}, high=True))
    t1.start()
    assert env.fake.entered.wait(5)                   # t1 이 토큰을 받으러 가서 막혔다
    t0 = time.monotonic()
    assert env.s.ready()
    env.s.send(ADDR, {"c": "other"}, high=True)       # 옛 토큰(아직 유효)으로 바로 간다
    assert time.monotonic() - t0 < 1.0
    assert env.fake.of("send")[-1]["headers"]["authorization"] == f"Bearer {ACCESS}1"
    assert len(env.fake.of("token")) == 2
    env.fake.gate.set()
    t1.join(5)
    assert not t1.is_alive() and len(env.fake.of("token")) == 2


def test_ready_does_not_wait_for_first_token(env):
    env.fake.gate = threading.Event()
    t1 = threading.Thread(target=lambda: env.s.send(ADDR, {}, high=True))
    t1.start()
    assert env.fake.entered.wait(5)
    t0 = time.monotonic()
    assert env.s.ready() and env.s.ready()
    assert time.monotonic() - t0 < 1.0
    env.fake.gate.set()
    t1.join(5)
    assert not t1.is_alive() and len(env.fake.of("send")) == 1


def test_failing_token_endpoint_costs_one_timeout_not_n(env):
    env.fake.delay = 0.4                              # 시간 초과 한 번의 대역
    env.fake.q["token"] += [urllib.error.URLError("down")] * 6
    results, t0 = [], time.monotonic()

    def go():
        try:
            env.s.send(ADDR, {}, high=True)
            results.append("ok")
        except fcm.FcmError as e:
            results.append(e.code)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert results == ["push"] * 6
    assert time.monotonic() - t0 < 1.2, "여섯 줄이 한 번씩 차례로 시간 초과를 겪었다"
    assert len(env.fake.of("token")) == 1
    # 짧은 기억이 지나면 다시 해 본다
    env.fake.q["token"].clear()
    env.clock[0] += fcm.FAIL_TTL + 1
    env.fake.delay = 0
    env.s.send(ADDR, {}, high=True)
    assert len(env.fake.of("token")) == 2


def test_refresh_failure_ahead_of_expiry_serves_old_token(env):
    env.s.send(ADDR, {}, high=True)
    env.clock[0] += 3400
    env.fake.q["token"].append(urllib.error.URLError("down"))
    env.s.send(ADDR, {"c": "a"}, high=True)           # 새로 받기는 졌지만 옛 토큰이 아직 유효하다
    env.s.send(ADDR, {"c": "b"}, high=True)           # 짧은 기억 동안 토큰 요청을 또 하지 않는다
    assert len(env.fake.of("token")) == 2 and len(env.fake.of("send")) == 3
    assert env.fake.of("send")[-1]["headers"]["authorization"] == f"Bearer {ACCESS}1"


def test_401_drops_token_only_if_still_the_one_used(env):
    env.s.send(ADDR, {}, high=True)                   # 토큰 1
    assert env.fake.issued == 1

    def other_thread_refreshed():                     # 이 요청이 가 있는 사이 다른 스레드가 새 토큰을 받았다
        env.clock[0] += 3400
        env.s.send(ADDR, {"c": "other"}, high=True)

    env.fake.hook = other_thread_refreshed
    env.fake.q["send"].append((401, b"{}"))
    env.s.send(ADDR, {"c": "mine"}, high=True)
    assert env.fake.issued == 2                       # 셋째 토큰을 받지 않았다
    assert env.fake.of("send")[-1]["headers"]["authorization"] == f"Bearer {ACCESS}2"


def test_stale_key_fetch_failure_does_not_poison_new_key(env, keypair):
    env.fake.gate = threading.Event()
    env.fake.q["token"].append(urllib.error.URLError("down"))      # 옛 키로 받던 요청이 풀리면 진다
    errs = []

    def old_key_send():
        try:
            env.s.send(ADDR, {"c": "old"}, high=True)
        except fcm.FcmError as e:
            errs.append(e.code)

    t = threading.Thread(target=old_key_send)
    t.start()
    assert env.fake.entered.wait(5)                   # A 가 옛 키로 토큰을 받다 막혔다
    _keyfile(env.tmp, keypair[0], project="proj-2")
    os.utime(env.path, (1, 1))
    assert env.s.ready()                              # 새 키 파일을 먼저 읽은 쪽이 있다
    env.fake.gate.set()
    t.join(5)
    assert not t.is_alive() and errs == ["push"]
    env.fake.gate = None
    env.s.send(ADDR, {"c": "new"}, high=True)         # 새 키는 옛 키의 실패 기억을 물려받지 않고 제 토큰 요청을 한다
    assert len(env.fake.of("token")) == 2
    assert "/projects/proj-2/" in env.fake.of("send")[-1]["url"]


def test_lone_surrogate_project_id_is_key_error(env, keypair):
    _keyfile(env.tmp, keypair[0], project="p\ud800q")
    os.utime(env.path, (2, 2))
    with pytest.raises(fcm.FcmError) as ei:
        env.s.send(ADDR, {}, high=True)
    assert ei.value.code == "key" and ei.value.__context__ is None and ei.value.__cause__ is None
    assert not env.fake.of("send")


# ── 부르는 쪽의 시한(`timeout`, 판 2 Task 3) ─────────────────────────────────────────────────

def test_timeout_is_one_budget_for_token_and_send(env):
    """토큰 받기와 보내기가 한 시한을 나눠 쓴다 — 요청마다 새로 주면 두 배를 기다린다."""
    env.fake.delay = 0.3
    env.s.send(ADDR, {}, high=True, timeout=2)
    (tok,), (sent,) = env.fake.of("token"), env.fake.of("send")
    assert 0 < tok["timeout"] <= 2 and 0 < sent["timeout"] <= 1.7
    env.s.send(ADDR, {}, high=True, timeout=60)
    assert env.fake.of("send")[-1]["timeout"] == fcm.HTTP_TIMEOUT       # 넉넉히 줘도 요청 하나의 상한은 그대로다


def test_spent_timeout_does_not_send(env):
    env.fake.delay = 0.3
    assert _code(env, timeout=0.2) == ("push", False)
    assert env.fake.of("send") == []


def test_timeout_bounds_waiting_for_another_threads_token(env):
    env.fake.gate = threading.Event()
    t1 = threading.Thread(target=lambda: env.s.send(ADDR, {}, high=True))
    t1.start()
    assert env.fake.entered.wait(5)
    t0 = time.monotonic()
    assert _code(env, timeout=0.3) == ("push", False)
    assert time.monotonic() - t0 < 2
    env.fake.gate.set()
    t1.join(5)
    env.s.send(ADDR, {}, high=True)                   # 기다리다 만 것은 실패로 기억하지 않는다
    assert len(env.fake.of("token")) == 1


def _code(env, **kw):
    with pytest.raises(fcm.FcmError) as e:
        env.s.send(ADDR, {}, high=True, **kw)
    return e.value.code, e.value.maybe


def test_maybe_only_when_the_request_had_left(env):
    """답만 못 읽은 것은 Firebase 가 받았을 수 있다(`maybe`) — 부르는 쪽이 폰에 섰을 장을 적는다. 닿지도 못한 것과 거절은 아니다."""
    q = env.fake.q
    for item, want in ((TimeoutError("read"), True), (http.client.RemoteDisconnected("x"), True),
                       (urllib.error.URLError("refused"), False), ((500, b"{}"), False)):
        q["send"].append(item)
        assert _code(env) == ("push", want), item
    q["send"].append((429, b"{}"))
    assert _code(env) == ("limit", False)
    env.clock[0] += 4000                              # 토큰이 죽었다 — 토큰 받기의 시한은 보내기가 나가기 전이다
    q["token"].append(TimeoutError("read"))
    assert _code(env) == ("push", False)


def test_a_key_of_another_project_is_not_a_dead_phone(env):
    """다른 프로젝트의 키로 보내면 403 `SENDER_ID_MISMATCH` 다. 폰 주소는 살아 있으니 `gone` 이 아니다."""
    env.fake.q["send"].append((403, b'{"error":{"status":"PERMISSION_DENIED","details":[{"errorCode":"SENDER_ID_MISMATCH"}]}}'))
    assert _code(env) == ("push", False)


def test_dead_mark_is_a_hash_no_live_addr_can_look_like():
    mark = fcm.dead_mark(ADDR)
    assert ADDR not in mark and fcm.is_dead(mark) and not fcm.is_dead(ADDR) and not fcm.is_dead("")
    assert mark == fcm.dead_mark(ADDR) != fcm.dead_mark(ADDR + "x") and mark.startswith(fcm.DEAD)
