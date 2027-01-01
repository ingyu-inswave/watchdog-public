"""PC 붙기 암호(이슈 #20898) — `termcrypt`(libcrypto)와 `web/termwire.js`(WebCrypto)가 서로 푼다.

`peer` 는 node 를 한 번 띄워 브라우저 노릇을 시킨다: 기기 열쇠를 나누고, 그 열쇠로 채널을 맺고, 양쪽이 잠가 보낸다."""
import base64
import ctypes
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

import termcrypt

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIRE = os.path.join(HERE, "web", "termwire.js")
BIG = 2**40 + 3                   # 32비트를 넘는 번호 — 두 쪽이 8바이트를 같은 차례로 읽는지 본다

_PEER = r"""
const readline = require('node:readline');
const W = require(process.argv[1]).pure;
const it = readline.createInterface({input: process.stdin})[Symbol.asyncIterator]();
const next = async () => JSON.parse((await it.next()).value);
const say = o => process.stdout.write(JSON.stringify(o) + '\n');
const b = s => new Uint8Array(Buffer.from(s, 'base64')), e = u => Buffer.from(u).toString('base64');
const utf = s => new TextEncoder().encode(s), txt = u => new TextDecoder().decode(u);
const why = p => p.then(() => 'ok', err => err.message);
(async () => {
  // 허락: 기기 열쇠와 여섯 자리
  const p = await W.pair(), nB = crypto.getRandomValues(new Uint8Array(32));
  say({pub: e(p.pub), n: e(nB), commit: e(await W.commit(p.pub, nB))});
  let r = await next();
  const dev = await W.deviceKey(await p.shared(b(r.pub)), await W.transcript(p.pub, nB, b(r.pub), b(r.n)));
  const refused = [];
  for (const f of ['raw', 'jwk']) await crypto.subtle.exportKey(f, dev).then(() => {}, () => refused.push(f));
  say({digits: await W.digits(p.pub, nB, b(r.pub), b(r.n)), refused, extractable: dev.extractable});
  // 채널: 새 열쇠 쌍과 난수, 기기 열쇠를 섞는다
  const q = await W.pair(), mB = crypto.getRandomValues(new Uint8Array(32));
  say({pub: e(q.pub), n: e(mB)});
  r = await next();
  const [up, down] = await W.channelKeys(await q.shared(b(r.pub)), dev, await W.transcript(q.pub, mB, b(r.pub), b(r.n)));
  say({frame: e(await W.seal(up, 1, utf('c1|up'), utf('친 글'))), extractable: up.extractable || down.extractable});
  r = await next();
  const [num, data] = await W.open(down, b(r.frame), utf('c1|down'));
  const bad = [];
  for (const f of r.bad) bad.push(await why(W.open(down, b(f), utf('c1|down'))));
  say({num, opened: txt(data), bad, crossed: await why(W.open(up, b(r.frame), utf('c1|down')))});
  // 고정 입력과 이상한 공개 열쇠
  r = await next();
  const odd = [];
  for (const k of r.odd) odd.push(await why(p.shared(b(k))));
  say({digits: await W.digits(...r.tr.map(b)), commit: e(await W.commit(b(r.tr[0]), b(r.tr[1]))),
       transcript: e(await W.transcript(...r.tr.map(b))), odd});
  process.exit(0);
})().catch(err => { console.error(err); process.exit(1); });
"""


def _e(b):
    return base64.b64encode(b).decode()


def _d(s):
    return base64.b64decode(s)


def _flip(data, at):
    out = bytearray(data)
    out[at] ^= 1
    return bytes(out)


def _odd_keys():
    good = termcrypt.Pair().pub
    return [good[:64], good + b"\x00", b"\x02" + good[1:], b"\x06" + good[1:],
            _flip(good, 64), bytes(65), b"\x04" + bytes(64), b"\x02" + good[1:33], b""]


def _leading_zero_input():
    """여섯 자리가 0으로 시작하는 입력 — 앞 0을 떼면 여기서 갈린다."""
    pub_b, pub_s, n_b = termcrypt.Pair().pub, termcrypt.Pair().pub, bytes(32)
    for i in range(1000):
        tr = (pub_b, n_b, pub_s, i.to_bytes(32, "big"))
        if termcrypt.digits(*tr).startswith("0"):
            return tr
    raise AssertionError("0으로 시작하는 여섯 자리를 못 찾았다")


@pytest.fixture(scope="module")
def peer():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — termwire.js 와 주고받기를 건너뛴다")
    p = subprocess.Popen([node, "-e", _PEER, WIRE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    stop = threading.Timer(30, p.kill)
    stop.start()

    def hear():
        line = p.stdout.readline()
        assert line, "node 가 멈췄다: " + p.stderr.read()
        return json.loads(line)

    def tell(obj):
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()

    try:
        got = SimpleNamespace()
        r = hear()
        me, n_s = termcrypt.Pair(), os.urandom(32)
        pub_b, n_b = _d(r["pub"]), _d(r["n"])
        got.tr = (pub_b, n_b, me.pub, n_s)
        got.commit = _d(r["commit"])
        tell({"pub": _e(me.pub), "n": _e(n_s)})
        dev = termcrypt.device_key(me.shared(pub_b), termcrypt.transcript(*got.tr))
        r = hear()
        got.digits, got.refused, got.extractable = r["digits"], r["refused"], r["extractable"]

        r = hear()
        ch, m_s = termcrypt.Pair(), os.urandom(32)
        pub_c, m_b = _d(r["pub"]), _d(r["n"])
        tell({"pub": _e(ch.pub), "n": _e(m_s)})
        up, down = termcrypt.channel_keys(ch.shared(pub_c), dev, termcrypt.transcript(pub_c, m_b, ch.pub, m_s))
        r = hear()
        got.channel_extractable = r["extractable"]
        got.up_num, data = termcrypt.open_(up, _d(r["frame"]), b"c1|up")
        got.mine = data.decode()
        frame = termcrypt.seal(down, BIG, b"c1|down", "한글 화면 글".encode())
        tell({"frame": _e(frame), "bad": [_e(_flip(frame, at)) for at in (7, 8, -1)] + [_e(frame[:23])]})
        r = hear()
        got.down_num, got.opened, got.bad, got.crossed = r["num"], r["opened"], r["bad"], r["crossed"]

        got.fixed = _leading_zero_input()
        tell({"tr": [_e(x) for x in got.fixed], "odd": [_e(k) for k in _odd_keys()]})
        got.last = hear()
        assert p.wait(timeout=10) == 0, p.stderr.read()
        yield got
    finally:
        stop.cancel()
        if p.poll() is None:
            p.kill()
        p.communicate()


def _keys():
    a, b = termcrypt.Pair(), termcrypt.Pair()
    tr = termcrypt.transcript(a.pub, os.urandom(32), b.pub, os.urandom(32))
    z = a.shared(b.pub)
    dev = termcrypt.device_key(z, tr)
    return z, dev, tr, termcrypt.channel_keys(z, dev, tr)


# ── node 와 주고받기 ────────────────────────────────────────────────────

def test_both_sides_open_each_other(peer):
    assert peer.digits == termcrypt.digits(*peer.tr) and peer.opened == "한글 화면 글" and peer.mine == "친 글"
    assert (peer.up_num, peer.down_num) == (1, BIG)
    assert peer.commit == termcrypt.commit(*peer.tr[:2])


def test_browser_side_matches_fixed_input(peer):
    assert peer.last["digits"] == termcrypt.digits(*peer.fixed)
    assert len(peer.last["digits"]) == 6 and peer.last["digits"].startswith("0")
    assert _d(peer.last["commit"]) == termcrypt.commit(*peer.fixed[:2])
    assert _d(peer.last["transcript"]) == termcrypt.transcript(*peer.fixed)


def test_browser_side_refuses_bad_frames_and_keys(peer):
    assert peer.bad == ["안 풀린다"] * 4
    assert peer.crossed == "안 풀린다"
    assert peer.last["odd"] == ["공개 열쇠가 아니다"] * len(_odd_keys())


def test_device_key_is_not_extractable(peer):
    assert peer.extractable is False and peer.refused == ["raw", "jwk"]
    assert peer.channel_extractable is False


# ── 파이썬 쪽 ───────────────────────────────────────────────────────────

def test_available():
    assert termcrypt.available() is True


def test_pair_and_shared_shapes():
    a, b = termcrypt.Pair(), termcrypt.Pair()
    assert len(a.pub) == 65 and a.pub[0] == 4 and a.pub != b.pub
    assert a.shared(b.pub) == b.shared(a.pub) and len(a.shared(b.pub)) == 32


def test_closed_pair_is_bad():
    a = termcrypt.Pair()
    with termcrypt.Pair() as b:
        assert len(b.shared(a.pub)) == 32
    b.close()                                        # 두 번 닫아도 된다
    with pytest.raises(termcrypt.Bad):
        b.shared(a.pub)


def test_directions_do_not_cross():
    *_, (up, down) = _keys()
    assert up != down and len(up) == len(down) == 32
    frame = termcrypt.seal(up, 1, b"c|up", b"x")
    assert termcrypt.open_(up, frame, b"c|up") == (1, b"x")
    for key, aad in ((down, b"c|up"), (down, b"c|down"), (up, b"c|down")):
        with pytest.raises(termcrypt.Bad):
            termcrypt.open_(key, frame, aad)


def test_frame_shape():
    *_, (up, _down) = _keys()
    for data in (b"", b"a", b"\x00" * 70000):
        frame = termcrypt.seal(up, 2**40 + 3, b"", data)
        assert len(frame) == 8 + len(data) + 16 and frame[:8] == (2**40 + 3).to_bytes(8, "big")
        assert termcrypt.open_(up, frame, b"") == (2**40 + 3, data)


def test_changed_frame_is_bad():
    *_, (up, _down) = _keys()
    frame = termcrypt.seal(up, 5, b"c|up", "글".encode())
    for at in (7, 8, -1):                            # 번호, 암호문, 표식
        with pytest.raises(termcrypt.Bad):
            termcrypt.open_(up, _flip(frame, at), b"c|up")
    for cut in (frame[:-1], frame[:23], b""):
        with pytest.raises(termcrypt.Bad):
            termcrypt.open_(up, cut, b"c|up")


@pytest.mark.parametrize("num", [0, -1, 2**64, 1.5, 1.0, "1", None, True])
def test_number_out_of_range_is_bad(num):
    with pytest.raises(termcrypt.Bad):
        termcrypt.seal(bytes(32), num, b"", b"x")


def test_exit_does_not_free_keys_in_use():
    assert termcrypt.Pair()._free.atexit is False


def test_wrong_device_key_is_bad():
    z, dev, tr, (up, _down) = _keys()
    wrong_up, _ = termcrypt.channel_keys(z, _flip(dev, 0), tr)
    frame = termcrypt.seal(up, 1, b"c|up", b"x")
    with pytest.raises(termcrypt.Bad):
        termcrypt.open_(wrong_up, frame, b"c|up")


def test_odd_public_keys_are_bad():
    me = termcrypt.Pair()
    for key in _odd_keys():
        with pytest.raises(termcrypt.Bad):
            me.shared(key)
    assert len(me.shared(termcrypt.Pair().pub)) == 32   # 거절한 뒤에도 쓸 수 있다


def test_failures_leave_no_openssl_errors():
    """libcrypto 의 오류 줄은 스레드마다 하나이고 같은 프로세스의 TLS(`tlsserve`)와 함께 쓴다 — 남기지 않는다."""
    lib = ctypes.CDLL("libcrypto.so.3")
    lib.ERR_peek_error.restype = ctypes.c_ulong
    lib.ERR_clear_error()
    me = termcrypt.Pair()
    for key in _odd_keys():
        with pytest.raises(termcrypt.Bad):
            me.shared(key)
        assert lib.ERR_peek_error() == 0
    with pytest.raises(termcrypt.Bad):
        termcrypt.open_(bytes(32), bytes(40), b"")
    assert lib.ERR_peek_error() == 0


def test_wrong_sizes_are_bad():
    """길이가 틀린 바이트는 libcrypto 에 넘기기 전에 막는다(짧은 열쇠는 버퍼 밖을 읽는다)."""
    z, dev, tr, _ = _keys()
    pub, n = termcrypt.Pair().pub, bytes(32)
    calls = [lambda: termcrypt.seal(bytes(31), 1, b"", b"x"), lambda: termcrypt.open_(bytes(16), bytes(40), b""),
             lambda: termcrypt.channel_keys(z[:31], dev, tr), lambda: termcrypt.channel_keys(z, dev[:31], tr),
             lambda: termcrypt.channel_keys(z, dev, tr[:31]), lambda: termcrypt.device_key(z, tr + b"x"),
             lambda: termcrypt.transcript(pub, n[:31], pub, n), lambda: termcrypt.digits(pub[:64], n, pub, n),
             lambda: termcrypt.commit(pub, n + b"x"), lambda: termcrypt.seal("k" * 32, 1, b"", b"x")]
    for call in calls:
        with pytest.raises(termcrypt.Bad):
            call()


def test_errors_carry_no_values():
    z, dev, tr, (up, down) = _keys()
    text = b"sudo secret-password"
    frame = termcrypt.seal(up, 1, b"c|up", text)
    odd = _flip(termcrypt.Pair().pub, 64)
    me = termcrypt.Pair()
    calls = [lambda: me.shared(odd), lambda: termcrypt.open_(down, frame, b"c|up"),
             lambda: termcrypt.open_(up, _flip(frame, -1), b"c|up"), lambda: termcrypt.seal(up[:31], 1, b"c|up", text),
             lambda: termcrypt.channel_keys(z, dev[:31], tr)]
    said = []
    for call in calls:
        with pytest.raises(termcrypt.Bad) as ei:
            call()
        assert ei.value.__cause__ is None and ei.value.__context__ is None
        said.append(str(ei.value) + repr(ei.value))
    said.append(repr(me))
    secrets = [z, dev, up, down, text, odd, frame, me.pub]
    for line in said:
        for s in secrets:
            for shown in (s.hex(), _e(s), repr(s)[2:-1], s[:8].hex(), _e(s[:9])):
                assert shown not in line


def test_threads_do_not_share_state():
    *_, (up, down) = _keys()
    wrong = []

    def work(i):
        try:
            for n in range(1, 200):
                data = f"{i}:{n}".encode() * 20
                if termcrypt.open_(up, termcrypt.seal(up, n, b"c|up", data), b"c|up") != (n, data):
                    wrong.append((i, n))
                a, b = termcrypt.Pair(), termcrypt.Pair()
                if a.shared(b.pub) != b.shared(a.pub):
                    wrong.append((i, n))
        except Exception as e:                        # 스레드 안의 예외를 밖에서 본다
            wrong.append(repr(e))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wrong == []


def test_memory_does_not_grow():
    """2만 번 잠그고 풀어도, 열쇠를 거듭 만들고 거절해도 최대 메모리가 10MB 넘게 늘지 않는다.

    새 프로세스에서 잰다. `ru_maxrss` 는 exec 를 넘어 부모의 최대값을 물려받아 큰 pytest 아래에서는 늘 0 이 늘어나 보인다 —
    같은 값의 프로세스 몫인 `/proc/self/status` 의 `VmHWM` 을 읽는다."""
    code = r"""
import sys; sys.path.insert(0, sys.argv[1])
import termcrypt as t
def peak():
    return next(int(l.split()[1]) for l in open("/proc/self/status") if l.startswith("VmHWM:"))
key, data, other = bytes(32), b"x" * 1024, t.Pair().pub
odd = other[:64] + bytes([other[64] ^ 1])
def bad(call):
    try: call()
    except t.Bad: return
    raise SystemExit("Bad 가 아니다")
def round(n):
    frame = t.seal(key, n, b"c|up", data)
    assert t.open_(key, frame, b"c|up")[1] == data
    if n % 2 == 0:
        bad(lambda: t.open_(key, frame, b"c|down"))
        t.Pair().shared(other)
        bad(lambda: t.Pair().shared(odd))
for n in range(1, 501): round(n)
before = peak()
for n in range(1, 20001): round(n)
print(peak() - before)
"""
    p = subprocess.run([sys.executable, "-c", code, HERE], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert int(p.stdout) <= 10 * 1024, f"최대 메모리가 {p.stdout.strip()}KB 늘었다"


@pytest.mark.parametrize("how", ["none", "old"])
def test_without_libcrypto_3(monkeypatch, how):
    """libcrypto 가 없거나 3 미만이어도 import 는 되고 `available()` 이 거짓이다."""
    real = ctypes.CDLL

    class Old:
        def __init__(self, *a, **k):
            self._real = real("libcrypto.so.3")

        def __getattr__(self, name):
            if name == "OpenSSL_version_num":
                fn = lambda: 0x1010117F                        # 1.1.1w
                return fn
            return getattr(self._real, name)

    def none(*a, **k):
        raise OSError("없다")

    monkeypatch.setattr(ctypes, "CDLL", none if how == "none" else Old)
    spec = importlib.util.spec_from_file_location("termcrypt_probe", os.path.join(HERE, "termcrypt.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.available() is False
    with pytest.raises(mod.Bad):
        mod.Pair()
    with pytest.raises(mod.Bad):
        mod.seal(bytes(32), 1, b"", b"x")
