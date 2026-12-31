"""관제소 자기 키로 폰에 웹 푸시 한 건 보내기(이슈 #20775).

관제소가 P-256(VAPID) 키를 스스로 만들어 두고, 폰 앱이 그 공개 키로 받은 주소에 구글의 푸시 끝점으로 보낸다 — Firebase 서비스 계정 키가
필요 없다. 주소는 폰 주소 칸에 `wp:` 를 붙여 적는다. 서명과 공개 키 뽑기는 `openssl` 자식 프로세스이고 키는 파이프로만 넘긴다.
`fcm` 처럼 뿌리 모듈이라 `server/` 나 콘솔 모듈을 import 하지 않는다.

본문에는 `Content-Encoding` 을 싣지 않는다 — 글은 부르는 쪽이 잠가서 주고, 없어도 도착한다(specs 의 `…-own-push-20775-probe/result.md`).

비밀(키·JWT·폰 주소)은 어느 예외 글에도 싣지 않는다 — 실패는 모두 `fcm.FcmError` 의 코드별 고정 문구이고, 언제나 `except` 블록 밖에서
던져 `__context__`·`__cause__` 가 비어 있다. 락(`_cache`)은 캐시 칸을 읽고 쓰는 순간만 잡는다 — openssl 과 HTTP 는 감싸지 않는다.

`send(timeout=)` 은 `fcm.Sender.send` 와 같다 — 시한 하나를 공개 키 뽑기·서명·보내기가 나눠 쓴다."""
import contextlib
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import fcm

HEAD = "wp:"                                              # 폰 주소 칸에서 웹 푸시 주소를 가르는 머리
SEND_URL = "https://fcm.googleapis.com/fcm/send/"         # 시험이 갈아 끼운다
AUDIENCE = "https://fcm.googleapis.com"
SUBJECT = "mailto:push@example.com"
JWT_LIFE = 12 * 3600          # 규격 상한은 24시간
JWT_REFRESH = 6 * 3600        # 이만큼 지난 JWT 는 새로 만든다
# P-256 공개 키 SPKI(91바이트)의 머리 26바이트 — 뒤의 65바이트가 압축하지 않은 점이다
SPKI_HEAD = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """되돌림(3xx)을 따라가지 않는다 — 서명과 본문이 다른 곳으로 가지 않게. 그 답은 HTTPError 로 올라온다."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def is_wp(addr):
    """웹 푸시 주소인가 — 산 주소(`wp:…`)와 죽은 표지(`!wp:…`) 둘 다."""
    return addr.startswith((HEAD, fcm.DEAD + HEAD))


def dead_mark(addr):
    """죽은 폰 주소 대신 적는 표지. 웹 푸시 주소는 `!wp:` 머리를 남겨 어느 길의 주소였는지 안다."""
    if addr.startswith(HEAD):
        return fcm.DEAD + HEAD + hashlib.sha256(addr.encode()).hexdigest()
    return fcm.dead_mark(addr)


def _openssl(args, data, timeout):
    """openssl 의 표준 출력. 입력(키)이 틀리면 FcmError("key"), openssl 을 못 돌렸거나 신호로 죽었으면(메모리 부족 등 — 키 탓이 아니다) "push"."""
    out, code = None, "push"
    try:
        p = subprocess.run(["openssl", *args], input=data, capture_output=True, timeout=timeout)
        if p.returncode == 0 and p.stdout:
            out = p.stdout
        elif p.returncode >= 0:
            code = "key"
    except (OSError, subprocess.SubprocessError):
        pass
    if out is None:
        raise fcm.FcmError(code)
    return out


def _public(pem, timeout):
    """PEM 비밀 키 → 공개 키(점 65바이트의 base64url). P-256 이 아니면 FcmError("key")."""
    der = _openssl(["ec", "-passin", "pass:", "-pubout", "-outform", "DER"], pem, timeout)
    point = der[len(SPKI_HEAD):]
    if not der.startswith(SPKI_HEAD) or len(point) != 65 or point[0] != 4:
        raise fcm.FcmError("key")
    return fcm._b64url(point)


def _raw(der):
    """openssl 의 DER 서명 → JWT 가 쓰는 r·s 32바이트씩 64바이트."""
    i = 2 if der[1] < 0x80 else 2 + (der[1] & 0x7f)
    out = b""
    for _ in range(2):
        n = der[i + 1]
        out += der[i + 2:i + 2 + n].lstrip(b"\0").rjust(32, b"\0")
        i += 2 + n
    return out


def make_key(path):
    """P-256 키를 새로 만들어 `path` 를 통째로 바꿔 쓰고(권한 600) 공개 키를 준다. 쓰기가 지면 옛 파일이 그대로다."""
    pem = _openssl(["ecparam", "-name", "prime256v1", "-genkey", "-noout"], None, fcm.SIGN_TIMEOUT)
    public = _public(pem, fcm.SIGN_TIMEOUT)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    # 임시 파일 이름도 `*.pem` 이라, 쓰다 죽어 남아도 비밀 그물에 걸린다
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".pem", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(pem)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
    return public


def drop_key(path):
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


class Sender:
    def __init__(self, key_path, *, urlopen=None, now=time.time):
        self._path = key_path
        self._urlopen = urlopen or _OPENER.open
        self._now = now
        self._cache = threading.Lock()      # 아래 칸을 읽고 쓰는 순간만 잡는다
        self._stamp = None       # 읽은 키 파일의 (ino, mtime_ns, size)
        self._key = None         # 읽은 키 (PEM, 공개 키). `_stamp` 가 있는데 None 이면 꼴이 틀린 파일이다
        self._jwt = [None]       # (공개 키, JWT, 만든 시각) 한 칸 — `frozen()` 사본과 함께 쓴다(알림마다 다시 서명하지 않게)
        self._held = None        # `frozen()` 사본만 — (키 또는 None, 실패 코드)

    # --- 키 ---
    def _load(self, end=None):
        """(PEM, 공개 키). 파일이 바뀌었을 때만 다시 읽는다. 없으면 no_key, 꼴이 틀리면 key."""
        if self._held is not None:
            key, code = self._held
            if key is None:
                raise fcm.FcmError(code)
            return key
        try:
            st = os.stat(self._path)
        except OSError:
            st = None
        if st is None:
            with self._cache:
                self._stamp = self._key = None
            raise fcm.FcmError("no_key")
        stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
        with self._cache:
            known, key = stamp == self._stamp, self._key
        if not known:
            pem = None
            try:
                with open(self._path, "rb") as f:
                    pem = f.read(fcm.MAX_KEY_BYTES + 1)
            except OSError:
                pass
            if pem is None:                 # 못 읽은 것은 기억하지 않는다 — chmod 는 mtime·size 를 안 바꾼다
                raise fcm.FcmError("key")
            key, code = None, "key"
            if 0 < len(pem) <= fcm.MAX_KEY_BYTES:
                try:
                    key = (pem, _public(pem, fcm._left(end, fcm.SIGN_TIMEOUT)))
                except fcm.FcmError as e:
                    code = e.code
            if key is None and code != "key":       # openssl 을 못 돌린 것은 파일 탓이 아니라 기억하지 않는다
                raise fcm.FcmError(code)
            with self._cache:
                self._stamp, self._key = stamp, key
        if key is None:
            raise fcm.FcmError("key")
        return key

    def fault(self):
        """키를 못 쓰는 까닭 — `no_key`(파일이 없다), `key`(꼴이 틀리거나 못 읽는다), `push`(이번에 openssl 을 못 돌렸다). 쓸 수 있으면 빈 글."""
        try:
            self._load()
        except fcm.FcmError as e:
            return e.code
        return ""

    def ready(self):
        """쓸 수 있는 키가 있나."""
        return not self.fault()

    def public(self):
        """앱에 줄 공개 키(base64url 87자). 키를 못 읽으면 빈 글."""
        try:
            return self._load()[1]
        except fcm.FcmError:
            return ""

    def frozen(self):
        """지금 키를 메모리에 쥔 사본 — 파일이 바뀌거나 지워져도 그 키로 보낸다(지금 못 읽으면 못 읽는 채다)."""
        key, code = None, None
        try:
            key = self._load()
        except fcm.FcmError as e:
            code = e.code
        held = Sender(self._path, urlopen=self._urlopen, now=self._now)
        held._held, held._cache, held._jwt = (key, code), self._cache, self._jwt
        return held

    # --- 서명 ---
    def _authorization(self, key, end):
        pem, public = key
        now = int(self._now())
        with self._cache:
            jwt = self._jwt[0]
        if not jwt or jwt[0] != public or not 0 <= now - jwt[2] < JWT_REFRESH:
            head, claims = (fcm._b64url(json.dumps(part, separators=(",", ":")).encode()) for part in (
                {"typ": "JWT", "alg": "ES256"}, {"aud": AUDIENCE, "exp": now + JWT_LIFE, "sub": SUBJECT}))
            signing = f"{head}.{claims}"
            der = fcm.sign_rs256(pem, signing.encode("ascii"), fcm._left(end, fcm.SIGN_TIMEOUT))     # EC 키면 ECDSA 다
            jwt = (public, f"{signing}.{fcm._b64url(_raw(der))}", now)
            with self._cache:
                self._jwt[0] = jwt
        return f"vapid t={jwt[1]}, k={public}"

    # --- 보내기 ---
    def send(self, addr, data, *, high, ttl=86400, fold="", timeout=None):
        """`data`(JSON 객체)를 `addr`(`wp:` 주소)로 보낸다. 실패는 모두 FcmError. `timeout` 은 이 부름 전체의 시한(초)이다. `ttl` 과 `fold` 는
        `fcm.Sender.send` 와 같은 뜻이고 여기서는 머리 `TTL` 과 `Topic` 이다."""
        end = None if timeout is None else time.monotonic() + timeout
        body = url = life = None
        try:
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            url = SEND_URL + urllib.parse.quote(addr.removeprefix(HEAD), safe=":")
            life = str(int(ttl))
        except Exception:       # noqa: BLE001 — 외로운 서로게이트·직렬화 못 하는 값·잘못된 ttl
            pass
        if life is None:
            raise fcm.FcmError("push")
        auth = self._authorization(self._load(end), end)
        status, text, code, maybe, wait = None, "", None, False, fcm._left(end, fcm.HTTP_TIMEOUT)
        try:
            req = urllib.request.Request(url, data=body, method="POST", headers={
                "Authorization": auth, "TTL": life, "Urgency": "high" if high else "normal",
                "Content-Type": "application/octet-stream", **({"Topic": fold} if fold else {})})
            with self._urlopen(req, timeout=wait) as r:
                r.read()
            return
        except urllib.error.HTTPError as e:
            status, text = fcm._http_error(e)
        except urllib.error.URLError:       # 거절·이름 풀기·연결 시한·TLS 악수 실패 — 요청이 나가지 못했다
            code = "unreached"
        except Exception:       # noqa: BLE001 — 읽기 시한·끊김 — 요청이 나간 뒤일 수 있다
            code, maybe = "push", True
        if status is not None:
            if status in (404, 410):
                code = "gone"
            elif status in (401, 403):
                code = "key"
            elif status == 429:
                code = "limit"
            elif status == 413 or (status == 400 and "4096" in text):
                code = "size"
            else:
                code = "push"
        raise fcm.FcmError(code, maybe)
