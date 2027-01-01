"""PC 붙기의 암호(이슈 #20898) — 브라우저와 관제소가 서로 푼다. libcrypto 3 을 ctypes 로 부른다(새 의존 없음).

브라우저 쪽 짝은 `web/termwire.js`, 둘이 맞는지는 `tests/test_termcrypt.py` 가 node 로 잰다.

**선 위의 꼴 — 정본은 여기다.** `_b` 는 브라우저, `_s` 는 관제소다.
- 공개 열쇠는 P-256 비압축 65바이트, 난수는 32바이트. JSON 안의 바이트는 표준 base64.
- 채널 열쇠: `z=ECDH`, `ikm=HMAC-SHA256(기기 열쇠, z)`, `salt=SHA256(pub_b‖n_b‖pub_s‖n_s)`,
  `HKDF-SHA256(ikm, salt, "wd-term up")` 과 `"wd-term down"` 각 32바이트. 이 salt 가 `transcript()` 의 값이다.
- 잠근 글: `번호(8바이트 빅엔디언) ‖ 암호문 ‖ 표식 16`. IV 는 `0000‖번호`(12바이트), AAD 는 `"<채널>|up"` 이나
  `"<채널>|down"`. 번호는 1부터 하나씩. 차례 검사는 부르는 쪽이 한다.
- 올라가는 글의 속은 JSON 하나: `{"t":"attach","pc","new":bool,"at":int|null,"cols","rows","win":str,"again":bool}`(첫 글. `win` 은 창마다 다른 글,
  `again` 은 끊긴 뒤 저절로 다시 잇는 것, `at` 은 그때만 쓰는 이미 그린 자리 — 뜻은 `termdoor` 머리),
  `{"t":"key","n":int,"d":str}`, `{"t":"size","cols","rows"}`, `{"t":"touch"}`(계속 쓰기), `{"t":"beat"}`, `{"t":"end"}`.
- 내려오는 글의 속은 첫 바이트로 가른다. `o` 뒤는 `자리(8바이트) ‖ 화면 글 바이트`, `j` 뒤는 JSON:
  `{"t":"on","pc","host","since","fresh","seq","at","keep":분}`, `{"t":"ack","n"}`, `{"t":"echo","on"}`, `{"t":"soon","left":초|null}`(null 은 거둠),
  `{"t":"taken","by"}`, `{"t":"end","why"}`, `{"t":"fail","why"}`, `{"t":"full","pc","quiet"}`.
- `GET /term/down/<채널>?after=<번호>` 의 본문은 `길이(4바이트) ‖ 잠근 글` 의 되풀이다. `after` 뒤의 글을 콘솔이 바이트
  그대로 쥐고 있다가 다시 낸다. 번호가 하나라도 건너뛰면 화면이 채널을 버리고 새로 맺는다.
- 기기 열쇠: `HKDF-SHA256(z, SHA256(pub_b‖n_b‖pub_s‖n_s), "wd-term device")`.
  여섯 자리: `SHA256("wd-term code"‖pub_b‖n_b‖pub_s‖n_s)` 의 앞 8바이트를 빅엔디언 수로 읽어 `% 10**6`, 여섯 칸.
  지문: `SHA256(pub_b‖n_b)`.
- 닫힌 까닭(`why`): `exit`(셸이 끝남), `user`(사람이 끝냄), `keep`, `idle`, `long`(12시간), `device`(기기 끊김),
  `off`(기능 끔), `unreach`(안 닿음).
- 못 연 까닭(`fail` 의 `why`): `pc`(터미널로 붙는 곳이 아니다), `launch`(셸을 못 띄웠다), `device`, `domain`(도메인으로는 안 연다), `off`.

여러 스레드가 함께 불러도 된다 — 암호 문맥은 부를 때마다 만들고 놓는다. 값(열쇠·글)은 예외 글과 `repr` 에 싣지 않는다."""
import ctypes as C
import ctypes.util
import hashlib
import hmac
import threading
import weakref

PUB_LEN, NONCE_LEN, KEY_LEN = 65, 32, 32
_NUM_LEN, _TAG_LEN = 8, 16
_MAX_DATA = 1 << 30                       # libcrypto 의 길이 인자는 int 다
_PUB_HEAD = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")  # P-256 SubjectPublicKeyInfo 머리
_GET_TAG, _SET_TAG = 0x10, 0x11           # EVP_CTRL_GCM_GET_TAG·SET_TAG

_P, _INT, _STR = C.c_void_p, C.c_int, C.c_char_p
_SIGS = (                                 # 이름, 돌려주는 꼴, 인자 꼴
    ("ERR_clear_error", None, []),
    ("EVP_PKEY_Q_keygen", _P, [_P, _STR, _STR]),          # 뒤는 가변 인자(곡선 이름)
    ("EVP_PKEY_free", None, [_P]),
    ("i2d_PUBKEY", _INT, [_P, C.POINTER(_P)]),
    ("d2i_PUBKEY", _P, [_P, C.POINTER(_P), C.c_long]),
    ("EVP_PKEY_CTX_new", _P, [_P, _P]),
    ("EVP_PKEY_CTX_free", None, [_P]),
    ("EVP_PKEY_derive_init", _INT, [_P]),
    ("EVP_PKEY_derive_set_peer", _INT, [_P, _P]),
    ("EVP_PKEY_derive", _INT, [_P, _P, C.POINTER(C.c_size_t)]),
    ("EVP_CIPHER_CTX_new", _P, []),
    ("EVP_CIPHER_CTX_free", None, [_P]),
    ("EVP_CIPHER_CTX_ctrl", _INT, [_P, _INT, _INT, _P]),
    ("EVP_aes_256_gcm", _P, []),
    ("EVP_CipherInit_ex", _INT, [_P, _P, _P, _STR, _STR, _INT]),
    ("EVP_CipherUpdate", _INT, [_P, _P, C.POINTER(_INT), _STR, _INT]),
    ("EVP_CipherFinal_ex", _INT, [_P, _P, C.POINTER(_INT)]),
)


class Bad(ValueError):
    """안 풀림, 틀린 열쇠, 틀린 꼴. 글에 값을 싣지 않는다."""


def _load():
    """libcrypto 3 을 연다. 없거나 옛것이면 None — import 는 언제나 된다."""
    for name in ("libcrypto.so.3", None):
        try:
            name = name or ctypes.util.find_library("crypto")
            if not name:
                continue
            lib = C.CDLL(name)
            version = lib.OpenSSL_version_num
            version.restype, version.argtypes = C.c_ulong, []
            if version() < 0x30000000:
                continue
            for fname, restype, argtypes in _SIGS:
                fn = getattr(lib, fname)
                fn.restype, fn.argtypes = restype, argtypes
            return lib
        except (OSError, AttributeError):
            continue
    return None


_L = _load()


def available():
    """이 파이썬에서 암호를 쓸 수 있나."""
    return _L is not None


def _lib():
    if _L is None:
        raise Bad("libcrypto 3 이 없다")
    return _L


def _fail(why):
    """libcrypto 의 실패 — 오류 줄을 비우고 던진다. 오류 줄은 같은 스레드의 TLS 와 함께 써서 남기면 안 된다."""
    _L.ERR_clear_error()
    raise Bad(why)


def _bytes(value, why, size=None):
    """바이트 꼴만 받는다(`bytes(3)` 처럼 수가 0 바이트가 되는 일을 막는다). `size` 가 있으면 길이도 맞아야 한다 —
    짧은 열쇠를 libcrypto 에 넘기면 버퍼 밖을 읽는다."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        out = bytes(value)
        if size is None or len(out) == size:
            return out
    raise Bad(why)


def _public(value):
    out = _bytes(value, "공개 열쇠가 아니다", PUB_LEN)
    if out[0] != 4:                       # 비압축 꼴만
        raise Bad("공개 열쇠가 아니다")
    return out


def _point(lib, key):
    """열쇠의 공개 점 65바이트 — `i2d_PUBKEY` 의 끝."""
    size = len(_PUB_HEAD) + PUB_LEN
    if lib.i2d_PUBKEY(key, None) != size:
        _fail("열쇠를 못 냈다")
    buf = C.create_string_buffer(size)
    at = _P(C.addressof(buf))
    if lib.i2d_PUBKEY(key, C.byref(at)) != size or buf.raw[:len(_PUB_HEAD)] != _PUB_HEAD:
        _fail("열쇠를 못 냈다")
    return buf.raw[len(_PUB_HEAD):]


def _ecdh(lib, key, der):
    buf = C.create_string_buffer(der, len(der))
    at = _P(C.addressof(buf))
    peer = lib.d2i_PUBKEY(None, C.byref(at), len(der))     # 곡선 밖의 점은 여기서 걸린다
    if not peer:
        _fail("공개 열쇠가 아니다")
    ctx = None
    try:
        ctx = lib.EVP_PKEY_CTX_new(key, None)
        out, size = C.create_string_buffer(KEY_LEN), C.c_size_t(KEY_LEN)
        if (not ctx or lib.EVP_PKEY_derive_init(ctx) != 1 or lib.EVP_PKEY_derive_set_peer(ctx, peer) != 1
                or lib.EVP_PKEY_derive(ctx, out, C.byref(size)) != 1 or size.value != KEY_LEN):
            _fail("공개 열쇠가 아니다")
        return out.raw
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        lib.EVP_PKEY_free(peer)


class Pair:
    """P-256 열쇠 쌍. `pub` 은 65바이트 점이다. `close()`(또는 with)나 객체가 사라질 때 libcrypto 메모리를 놓는다."""

    def __init__(self):
        lib = _lib()
        key = lib.EVP_PKEY_Q_keygen(None, None, b"EC", _STR(b"P-256"))
        if not key:
            _fail("열쇠를 못 만들었다")
        self._key = key
        self._lock = threading.Lock()     # 닫기와 나누기가 겹치면 놓은 메모리를 읽는다
        self._free = weakref.finalize(self, lib.EVP_PKEY_free, key)
        self._free.atexit = False         # 끝나는 프로세스에서 남은 스레드가 쓰는 열쇠를 놓지 않는다 — 메모리는 커널이 거둔다
        self.pub = _point(lib, key)

    def shared(self, peer):
        """상대 점과 나눈 값 32바이트."""
        lib = _lib()
        der = _PUB_HEAD + _public(peer)
        with self._lock:
            if not self._free.alive:
                raise Bad("닫은 열쇠 쌍이다")
            return _ecdh(lib, self._key, der)

    def close(self):
        with self._lock:
            self._free()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _joined(pub_b, n_b):
    return _public(pub_b) + _bytes(n_b, "난수 길이가 틀리다", NONCE_LEN)


def transcript(pub_b, n_b, pub_s, n_s):
    """주고받은 넷의 SHA-256 — 열쇠를 낼 때의 salt."""
    return hashlib.sha256(_joined(pub_b, n_b) + _joined(pub_s, n_s)).digest()


def _hmac(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def _hkdf(ikm, salt, info):
    """HKDF-SHA256, 32바이트 한 덩이."""
    return _hmac(_hmac(salt, ikm), info + b"\x01")


def _secret(value):
    return _bytes(value, "열쇠 길이가 틀리다", KEY_LEN)


def _salt(value):
    return _bytes(value, "주고받은 값의 길이가 틀리다", KEY_LEN)


def channel_keys(z, dev_key, tr):
    """(올라가는 열쇠, 내려오는 열쇠). `z` 는 채널의 나눈 값, `tr` 은 `transcript()`."""
    ikm, salt = _hmac(_secret(dev_key), _secret(z)), _salt(tr)
    return _hkdf(ikm, salt, b"wd-term up"), _hkdf(ikm, salt, b"wd-term down")


def device_key(z, tr):
    """허락할 때 나눈 값에서 내는 기기 열쇠."""
    return _hkdf(_secret(z), _salt(tr), b"wd-term device")


def digits(pub_b, n_b, pub_s, n_s):
    """두 화면에 띄워 맞춰 보는 여섯 자리."""
    seen = hashlib.sha256(b"wd-term code" + _joined(pub_b, n_b) + _joined(pub_s, n_s)).digest()
    return "%06d" % (int.from_bytes(seen[:8], "big") % 10**6)


def commit(pub_b, n_b):
    """브라우저 값의 지문 — 먼저 지문을 받고 나중에 값을 받아 맞춰 본다."""
    return hashlib.sha256(_joined(pub_b, n_b)).digest()


def _gcm(key, num, aad, data, tag):
    """AES-256-GCM 한 번. `tag` 가 None 이면 잠가 `암호문‖표식` 을, 있으면 풀어 글을 낸다."""
    lib = _lib()
    if len(data) > _MAX_DATA or len(aad) > _MAX_DATA:
        raise Bad("글이 너무 길다")
    enc = tag is None
    ctx = lib.EVP_CIPHER_CTX_new()
    if not ctx:
        _fail("암호 문맥을 못 만들었다")
    try:
        iv = bytes(12 - _NUM_LEN) + num.to_bytes(_NUM_LEN, "big")
        size = _INT()
        out = C.create_string_buffer(len(data) + _TAG_LEN)
        if (lib.EVP_CipherInit_ex(ctx, lib.EVP_aes_256_gcm(), None, key, iv, int(enc)) != 1
                or lib.EVP_CipherUpdate(ctx, None, C.byref(size), aad, len(aad)) != 1
                or lib.EVP_CipherUpdate(ctx, out, C.byref(size), data, len(data)) != 1):
            _fail("암호를 못 돌렸다")
        done = size.value
        if not enc and lib.EVP_CIPHER_CTX_ctrl(ctx, _SET_TAG, _TAG_LEN, C.create_string_buffer(tag, _TAG_LEN)) != 1:
            _fail("안 풀린다")
        tail = C.create_string_buffer(_TAG_LEN)
        if lib.EVP_CipherFinal_ex(ctx, tail, C.byref(size)) != 1:      # 풀 때는 여기서 표식을 맞춰 본다
            _fail("안 풀린다")
        if not enc:
            return C.string_at(out, done)
        if lib.EVP_CIPHER_CTX_ctrl(ctx, _GET_TAG, _TAG_LEN, tail) != 1:
            _fail("암호를 못 돌렸다")
        return C.string_at(out, done) + tail.raw
    finally:
        lib.EVP_CIPHER_CTX_free(ctx)


def seal(key, num, aad, data):
    """`번호‖암호문‖표식`. 같은 열쇠에 같은 번호를 두 번 쓰지 않는 것은 부르는 쪽 몫이다."""
    key = _secret(key)
    if type(num) is not int or not 1 <= num < 1 << (8 * _NUM_LEN):
        raise Bad("번호가 범위 밖이다")
    aad, data = _bytes(aad, "바이트가 아니다"), _bytes(data, "바이트가 아니다")
    return num.to_bytes(_NUM_LEN, "big") + _gcm(key, num, aad, data, None)


def open_(key, frame, aad):
    """잠근 글을 풀어 (번호, 글). 차례 검사는 부르는 쪽이 한다."""
    key, frame, aad = _secret(key), _bytes(frame, "안 풀린다"), _bytes(aad, "바이트가 아니다")
    num = int.from_bytes(frame[:_NUM_LEN], "big")
    if len(frame) < _NUM_LEN + _TAG_LEN or not num:
        raise Bad("안 풀린다")
    return num, _gcm(key, num, aad, frame[_NUM_LEN:-_TAG_LEN], frame[-_TAG_LEN:])
