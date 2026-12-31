"""Firebase(FCM) 로 푸시 한 건 보내기(이슈 #20594 판 1).

서비스 계정 키 파일 하나로 접근 토큰을 받아(JWT 서명은 `openssl` 자식 프로세스) `messages:send` 에 data 메시지를 올린다.
팀 서버가 `Sender` 하나를 들고 여러 요청 스레드에서 `send` 를 부르고, 뒤 판에서 콘솔도 쓴다 — 그래서 뿌리 모듈이고
`server/` 나 콘솔 모듈을 import 하지 않는다.

비밀(키·접근 토큰·폰 주소)은 어느 예외 글에도 싣지 않는다 — 예외 글은 코드별 고정 문구고, `FcmError` 는 언제나 `except` 블록 밖에서
던져 `__context__`·`__cause__` 가 비어 있다(원인 예외의 문서·본문·URL 이 따라 붙지 않고 응답도 먼저 닫는다).
락은 둘이다 — 캐시 락은 읽고 쓰는 순간만 잡고, 갱신 락이 openssl 과 HTTP 를 감싼다. 그래서 `ready()` 와 아직 유효한
토큰을 쓰는 `send` 는 네트워크를 기다리지 않는다.

`send(timeout=)` 은 부르는 쪽이 준 시한 하나를 락 기다리기·서명·토큰 받기·보내기가 나눠 쓴다(요청 하나의 상한 `HTTP_TIMEOUT` 은 그대로). 콘솔이
폰 하나의 시한 안에서 다른 길로 물러설 때 쓴다(`apppush`, 판 2). 안 주면 요청마다 `HTTP_TIMEOUT` 이다.

`gone` 을 들은 폰 주소는 팀 서버(`server/appapi.py`)와 관제소(`applink.py`)가 주소 칸에 `dead_mark` 로 바꿔 적는다(판 4) — 글자 그대로 두지 않고도 앱이
같은 주소를 다시 들고 왔을 때 알아본다."""
import base64
import hashlib
import http.client
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HTTP_TIMEOUT = 5
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"
JWT_LIFE = 3600          # 구글이 받는 상한
REFRESH_AHEAD = 300      # 만료 5분 앞이면 새로 받는다
KEY_FIELDS = ("project_id", "client_email", "private_key")
MAX_KEY_BYTES = 16384    # 파이프 한 번에 쓰고 닫는다 — 파이프 용량 안
SIGN_TIMEOUT = 5
FOLD_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")     # 겹치는 표지의 꼴 — 웹 푸시의 `Topic` 이 받는 글자와 길이(RFC 8030 5.4절)라 두 길이 같은 표지를 쓴다
FAIL_TTL = 5             # 토큰 받기가 진 뒤 이 초 동안은 새로 받아 보지 않고 바로 같은 실패를 낸다

MESSAGES = {
    "no_key": "Firebase 키 파일이 없다",
    "key": "Firebase 키가 쓸 수 없는 꼴이다",
    "gone": "폰 푸시 주소가 더는 쓸 수 없다",
    "limit": "Firebase 가 보내기 한도를 알렸다",
    "push": "Firebase 로 보내지 못했다",
    "size": "알림 글이 너무 크다",              # 아래 둘은 웹 푸시(`wppush`, #20775)가 쓴다
    "unreached": "푸시 서버에 닿지 못했다",
}


DEAD = "!"               # 폰 주소에는 없는 글자 — 죽은 표지가 산 주소와 섞이지 않는다


def dead_mark(addr):
    """죽은 폰 주소 대신 적는 표지 — 주소의 sha256 이라 견줄 수만 있다."""
    return DEAD + hashlib.sha256(addr.encode()).hexdigest()


def is_dead(text):
    return text.startswith(DEAD)


class FcmError(Exception):
    """`code` 는 no_key | key | gone | limit | push | size | unreached. 글은 코드별 고정 문구다(비밀이 들어갈 틈이 없다).
    `maybe` 는 보내기 요청이 나간 뒤 답만 못 읽었다는 표시다 — Firebase 가 받았을 수 있다."""

    def __init__(self, code, maybe=False):
        super().__init__(MESSAGES[code])
        self.code = code
        self.maybe = maybe


def _left(end, cap):
    """이 걸음에 쓸 초 — 시한(`end`, 단조 시계)이 없으면 `cap`, 있으면 남은 시간과 `cap` 가운데 작은 것. 시한이 다했으면 FcmError("push")."""
    if end is None:
        return cap
    left = end - time.monotonic()
    if left <= 0:
        raise FcmError("push")
    return min(cap, left)


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign_rs256(private_key_pem, message, timeout=SIGN_TIMEOUT):
    """`message` 의 RSA-SHA256 서명 바이트. 키는 파이프로 `openssl dgst -sha256 -sign /dev/fd/N` 에 넘긴다
    (명령 인자·환경변수·파일에 싣지 않는다). 키가 틀리면 FcmError("key"), openssl 을 못 돌리면 "push"."""
    try:
        raw = private_key_pem.encode("utf-8") if isinstance(private_key_pem, str) else bytes(private_key_pem)
    except (TypeError, ValueError):       # UnicodeError 도 ValueError
        raw = b""
    if not raw or len(raw) > MAX_KEY_BYTES:
        raise FcmError("key")
    out, code = None, "push"
    r, w = os.pipe()
    try:
        try:
            os.write(w, raw)
        finally:
            os.close(w)
        p = subprocess.run(["openssl", "dgst", "-sha256", "-sign", f"/dev/fd/{r}"], input=message,
                           capture_output=True, pass_fds=(r,), timeout=timeout)
        if p.returncode == 0 and p.stdout:
            out = p.stdout
        else:
            code = "key"
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        os.close(r)
    if out is None:
        raise FcmError(code)
    return out


def _http_error(exc):
    """HTTPError → (코드, 본문 앞 4KB). 본문은 분류에만 쓰고 어디에도 싣지 않는다. 응답은 여기서 닫는다."""
    text = ""
    try:
        text = exc.read(4096).decode("utf-8", "replace")
    except Exception:       # noqa: BLE001 — 본문을 못 읽어도 코드만으로 분류한다
        pass
    try:
        exc.close()
    except Exception:       # noqa: BLE001
        pass
    return exc.code, text


class Sender:
    def __init__(self, key_path, *, urlopen=urllib.request.urlopen, now=time.time):
        self._path = key_path
        self._urlopen = urlopen
        self._now = now
        self._cache = threading.Lock()      # 아래 칸을 읽고 쓰는 순간만 잡는다
        self._refresh = threading.Lock()    # 토큰 받기(openssl·HTTP) 한 번에 한 스레드
        self._stamp = None       # 읽은 키 파일의 (mtime_ns, size)
        self._key = None         # 읽은 키 {project_id, client_email, private_key}
        self._token = None
        self._token_exp = 0.0
        self._fail_until = 0.0   # 토큰 받기가 진 뒤의 짧은 기억 — 이 시각까지 같은 실패를 바로 낸다
        self._fail_code = "push"

    # --- 키 파일 ---
    def _read_key(self):
        info = None
        try:
            with open(self._path, encoding="utf-8") as f:
                info = json.load(f)
        except OSError:
            self._stamp = None              # 못 읽은 것은 기억하지 않는다 — chmod·chown 은 mtime·size 를 안 바꿔, 기억하면 다시 띄울 때까지 죽는다
        except ValueError:                  # UnicodeDecodeError·JSONDecodeError 도 ValueError — 내용이 틀린 것은 파일이 바뀔 때까지 같다
            pass
        if (not isinstance(info, dict) or info.get("type") != "service_account"
                or not all(isinstance(info.get(k), str) and info[k] for k in KEY_FIELDS)):
            return None
        return {k: info[k] for k in KEY_FIELDS}

    def _load(self):
        """키 파일을 바뀌었을 때만 다시 읽는다. 없으면 no_key, 꼴이 틀리면 key. 캐시 락 안에서 부른다."""
        try:
            st = os.stat(self._path)
        except OSError:
            st = None
        if st is None:
            self._stamp = self._key = self._token = None
            raise FcmError("no_key")
        stamp = (st.st_mtime_ns, st.st_size)
        if stamp != self._stamp:
            self._stamp, self._token, self._fail_until = stamp, None, 0.0    # 키가 바뀌면 옛 토큰·실패 기억도 버린다
            self._key = self._read_key()     # 못 읽으면 안에서 _stamp 를 비워 다음 부름이 다시 읽는다
        if self._key is None:
            raise FcmError("key")
        return self._key

    def ready(self):
        """키 파일이 있고 네 칸이 찼나. 네트워크는 기다리지 않는다."""
        with self._cache:
            try:
                self._load()
            except FcmError:
                return False
        return True

    # --- 접근 토큰 ---
    def _fetch_token(self, key, end):
        """토큰 한 번 받기 → (토큰, 수명 초). 실패는 FcmError. 캐시 락을 잡지 않고 부른다."""
        iat = int(self._now())
        head = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
        claims = _b64url(json.dumps({"iss": key["client_email"], "scope": SCOPE, "aud": TOKEN_URL,
                                     "iat": iat, "exp": iat + JWT_LIFE}, separators=(",", ":")).encode())
        signing = f"{head}.{claims}"
        assertion = f"{signing}.{_b64url(sign_rs256(key['private_key'], signing.encode('ascii'), _left(end, SIGN_TIMEOUT)))}"
        form = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                       "assertion": assertion}).encode()
        reply, code, wait = None, None, _left(end, HTTP_TIMEOUT)
        try:
            req = urllib.request.Request(TOKEN_URL, data=form, method="POST", headers={
                "Content-Type": "application/x-www-form-urlencoded"})
            with self._urlopen(req, timeout=wait) as r:
                reply = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            # 서명·계정이 틀린 답(400·401·403)은 키 탓이고, 한도나 서버 탓은 그대로 알린다
            status, _ = _http_error(e)
            code = "key" if status in (400, 401, 403) else "limit" if status == 429 else "push"
        except Exception:       # noqa: BLE001 — 연결·시간 초과·HTTPException·JSON 어느 것이든 보내기 실패다
            code = "push"
        if code:
            raise FcmError(code)
        tok = reply.get("access_token") if isinstance(reply, dict) else None
        life = reply.get("expires_in") if isinstance(reply, dict) else None
        if not isinstance(tok, str) or not tok:
            raise FcmError("push")
        if isinstance(life, bool) or not isinstance(life, (int, float)) or life <= 0:
            life = JWT_LIFE
        return tok, life

    def _access_token(self, end, stale=None):
        """(접근 토큰, 키). `stale` 은 방금 401 을 받은 토큰 — 캐시가 아직 그것일 때만 버린다. `end` 는 부르는 쪽의 시한(없으면 None)."""
        with self._cache:
            key = self._load()
            if stale is not None and self._token == stale:
                self._token = None
            tok, exp, now = self._token, self._token_exp, self._now()
        if tok and now < exp - REFRESH_AHEAD:
            return tok, key
        usable = bool(tok) and now < exp
        if usable:
            # 만료 5분 앞 — 한 스레드만 새로 받고 나머지는 아직 유효한 옛 토큰을 그대로 쓴다
            if not self._refresh.acquire(blocking=False):
                return tok, key
        elif not self._refresh.acquire(timeout=-1 if end is None else _left(end, HTTP_TIMEOUT)):
            raise FcmError("push")             # 다른 스레드의 토큰 받기를 기다리다 시한이 다했다 — 받기가 진 것은 아니라 실패로 기억하지 않는다
        try:
            _left(end, HTTP_TIMEOUT)           # 다한 시한으로 받아 보고 그 실패를 남들에게 기억시키지 않게
            return self._refresh_locked(key, usable, end)
        finally:
            self._refresh.release()

    def _refresh_locked(self, key, usable, end):
        """갱신 락 안. 앞서 받은 스레드가 있으면 그것을 쓰고, 짧은 실패 기억이 있으면 바로 같은 실패를 낸다."""
        with self._cache:
            key = self._load()
            now = self._now()
            if self._token and now < self._token_exp - REFRESH_AHEAD:
                return self._token, key
            old = self._token if self._token and now < self._token_exp else None
            if now < self._fail_until:
                if old:
                    return old, key
                code = self._fail_code
            else:
                code, stamp = None, self._stamp
        if code:
            raise FcmError(code)
        tok = life = None
        try:
            tok, life = self._fetch_token(key, end)
        except FcmError as e:
            code = e.code
        with self._cache:
            if self._stamp == stamp:          # 그 사이 키 파일이 바뀌었으면 이 결과는 옛 키의 것이라 실패도 토큰도 담지 않는다
                if code:
                    self._fail_until, self._fail_code = self._now() + FAIL_TTL, code
                else:
                    self._token, self._token_exp = tok, self._now() + life
        if code:
            if old:
                return old, key
            raise FcmError(code)
        return tok, key

    # --- 보내기 ---
    def send(self, addr, data, *, high, ttl=86400, fold="", timeout=None):
        """data 메시지 한 건을 `addr`(폰의 FCM 등록 토큰)로 보낸다. 실패는 모두 FcmError. `timeout` 은 이 부름 전체의 시한(초)이다 —
        이름 풀기와 조금씩 오는 답은 소켓 시한에 안 걸려 넘을 수 있으니, 꼭 끊어야 하는 쪽은 밖에서도 잰다. `ttl` 은 꺼진 폰의 글을 Firebase 가 맡아 두는 초다.
        `fold`(`FOLD_RE`)가 있으면 아직 안 닿은 같은 표지의 앞 글을 이 글이 바꿔 쓴다(`collapse_key`). 한 폰에 함께 맡길 수 있는 표지는 넷까지다."""
        end = None if timeout is None else time.monotonic() + timeout
        body = None
        try:
            android = {"priority": "HIGH" if high else "NORMAL", "ttl": f"{int(ttl)}s", **({"collapse_key": fold} if fold else {})}
            body = json.dumps({"message": {"token": addr, "data": data, "android": android}}, ensure_ascii=False).encode("utf-8")
        except Exception:       # noqa: BLE001 — 외로운 서로게이트·직렬화 못 하는 값·잘못된 ttl
            pass
        if body is None:
            raise FcmError("push")
        tok, key = self._access_token(end)
        url = None
        try:
            url = SEND_URL.format(project=urllib.parse.quote(key["project_id"], safe=""))
        except Exception:       # noqa: BLE001 — 외로운 서로게이트 같은, 주소로 못 바꾸는 project_id
            pass
        if url is None:
            raise FcmError("key")
        for attempt in (0, 1):
            status, text, maybe, wait = None, None, False, _left(end, HTTP_TIMEOUT)
            try:
                req = urllib.request.Request(url, data=body, method="POST", headers={
                    "Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"})
                with self._urlopen(req, timeout=wait) as r:
                    r.read()
                return
            except urllib.error.HTTPError as e:
                status, text = _http_error(e)
            except urllib.error.URLError:       # 거절·이름 풀기·연결 시한·TLS 악수 실패 — 요청이 나가지 못했다
                pass
            except Exception:   # noqa: BLE001 — 읽기 시한·끊김·http.client.HTTPException — 요청이 나간 뒤일 수 있다
                maybe = True
            if status is None:
                raise FcmError("push", maybe)
            if status == 401 and attempt == 0:      # 토큰이 거절됐다 — 쓴 토큰이면 버리고 새 토큰으로 딱 한 번 더
                tok, key = self._access_token(end, stale=tok)
                continue
            if (status == 404 and "UNREGISTERED" in text) or (status == 400 and "registration token" in text.lower()):
                raise FcmError("gone")
            raise FcmError("limit" if status == 429 else "push")
