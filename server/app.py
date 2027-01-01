"""서버의 HTTP 뼈대(이슈 #2294 판 B 3.1) — 라우트 표, 접두 처리, 비워 둔 자리, 판 머리, 오류 응답.

- **라우트 표.** 행은 (메서드, 경로, 핸들러)이고 경로는 정확 또는 접두(`prefix=True`)다. 정확이 접두보다 먼저고,
  같은 메서드의 접두끼리 겹치면 등록에서 거절한다(`routes.Registry` 와 같은 규칙 — 등록 순서가 곧 라우팅이 되지 않게).
  보통 행의 핸들러는 `Request` 를 받아 `Response` 를 돌려주고 응답은 이 모듈이 모아 보낸다. **`raw=True` 행**은
  핸들러가 요청 처리기(`BaseHTTPRequestHandler` — 소켓과 `wfile`)를 직접 쥔다: 101 뒤 연결을 붙들거나
  `Content-Length` 없이 조각마다 써 보내고 닫을 수 있다. 판 F 의 연결 받기와 중계·스트림이 쓴다.
- **접두.** 역프록시 접두(`[console] base_path`, 143 은 `/watchdog`)를 요청 경로에서 떼고 앱 경로로 고른다.
  `Location` 머리에는 다시 붙인다.
- **판 F 자리.** `/c/`(사람 콘솔 넘기기)와 `/relay/`(콘솔 연결)는 `slot=True` 행(`server/relay.py`)만 설 수 있다.
  라우터가 행을 못 찾은 경로만 404 `reserved` 다(스위치가 꺼졌어도 행이 없는 자리는 이 답이다).
- **판 머리.** 모든 응답(오류·`raw` 행 포함)에 `X-Watchdog-Server-Version: <호환>.<발행>` 을 단다 — 판 D 가 이 값으로
  판 비교를 보인다. 426 을 내는 검사는 `server/version_gate.py` 이고 `server/api.py` 의 `endpoint` 가 인증 뒤·세대
  검사 앞에 건다(`me`·`health` 는 밖).
- **오류.** `/api/` 아래는 늘 `{"error": "<코드>", "message": "<한 줄>"}` JSON 이다(2.3 오류 표). DB 잠금 503
  `db_busy`(`Retry-After: 5`), 디스크 실패 500 `io_error`, 번호 상한 409 `id_ceiling` 은 핸들러가 던진 예외를 여기서
  한 번에 바꾼다. 그 밖의 뜻밖의 예외는 마지막 그물이 500 `internal` 로 받는다(자취는 서버 로그) — 연결을 응답 없이
  끊으면 콘솔이 「못 닿음」으로 오인한다.

기본값(포트 8098, `cookie_secure` 참)은 `server/conf.py` 가 정한다. TLS 는 없다 — 서버는 루프백에 뜨고 https 는
역프록시(nginx)가 맡는다."""
import dataclasses
import json
import re
import sqlite3
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import release

from server import conf, db

SERVER_NAME = "watchdog-server"
SCHEMA_VERSION = 1
VERSION_HEADER = "X-Watchdog-Server-Version"
RESERVED = ("/c/", "/relay/")
API = "/api/"
DEFAULT_MAX_BYTES = 1024 * 1024          # JSON 쓰기 본문 상한(2.3) — 리포트·첨부 행은 제 상한을 적는다
RETRY_AFTER_SEC = 5


def version_pair():
    """서버 판 짝 `(호환, 발행)` — 호환은 `release.compat()`, 발행은 이 트리의 `release.json` 번호(원본 트리는 0).
    부를 때마다 읽는다. 판 머리·`me.version`·판 문(`server/version_gate.py`)이 모두 이 한 자리를 쓴다."""
    return (release.compat(), release.number())


def version():
    """`<호환>.<발행>` — `version_pair` 를 글로."""
    a, b = version_pair()
    return f"{a}.{b}"


# ── 응답 ──────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Response:
    code: int
    body: bytes = b""
    ctype: str = "text/plain; charset=utf-8"
    headers: tuple = ()


def json_response(code, obj, headers=()):
    # 짝 잃은 서로게이트(JSON 으로 올 수 있다)는 utf-8 로 못 바꾼다 — 오류 답이 보낸 칸 이름을 되울리다 연결이 응답 없이 끊기지 않게 글자로 푼다
    return Response(code, json.dumps(obj, ensure_ascii=False).encode("utf-8", errors="backslashreplace"),
                    "application/json; charset=utf-8", tuple(headers))


class ApiError(Exception):
    """핸들러가 던지는 오류 응답 — `{"error", "message", **extra}`."""

    def __init__(self, code, error, message, headers=(), **extra):
        super().__init__(message)
        self.code, self.error, self.message, self.headers, self.extra = code, error, message, tuple(headers), extra

    def response(self):
        return json_response(self.code, {"error": self.error, "message": self.message, **self.extra}, self.headers)


def error_response(code, error, message, headers=(), **extra):
    return ApiError(code, error, message, headers, **extra).response()


# ── 요청 ──────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Request:
    method: str
    path: str                   # 접두를 뗀 앱 경로
    query: dict                 # parse_qs 결과(값은 목록)
    headers: object
    client: str
    route: "Route"
    _rfile: object = None
    _body: bytes = None

    def arg(self, name, default=""):
        v = self.query.get(name)
        return v[0] if v else default

    def body(self):
        """본문 바이트 — 행의 상한(`max_bytes`)을 넘으면 413 `too_large`. 한 번만 읽는다."""
        if self._body is not None:
            return self._body
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError(400, "bad_request", "Content-Length 가 정수가 아니다") from None
        limit = self.route.max_bytes or DEFAULT_MAX_BYTES
        if n < 0:
            raise ApiError(400, "bad_request", "Content-Length 가 음수다")
        if n > limit:
            raise ApiError(413, "too_large", f"본문이 상한({limit}B)을 넘는다", limit=limit)
        self._body = self._rfile.read(n) if n else b""
        return self._body


# ── 라우트 표 ─────────────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    handler: object
    prefix: bool = False
    raw: bool = False
    max_bytes: int = 0          # 0 이면 DEFAULT_MAX_BYTES
    name: str = ""
    slot: bool = False          # 판 F 자리(`RESERVED` 아래)에 서는 행 — 이 행만 그 아래 패턴을 쓴다

    def __post_init__(self):
        if self.method not in ("GET", "POST", "OPTIONS"):     # OPTIONS 는 사외 길 표 주소의 확인 요청 행(이슈 #20059)
            raise ValueError(f"method: {self.method!r}")
        if not (isinstance(self.pattern, str) and self.pattern.startswith("/")):
            raise ValueError(f"pattern: {self.pattern!r}")
        if not callable(self.handler):
            raise ValueError(f"handler: {self.handler!r}")
        reserved = self.pattern.startswith(RESERVED) or self.pattern.rstrip("/") + "/" in RESERVED
        if reserved and not self.slot:
            raise ValueError(f"판 F 자리에는 라우트를 두지 않는다: {self.pattern}")
        if self.slot and not reserved:
            raise ValueError(f"slot 행은 판 F 자리({', '.join(RESERVED)}) 아래에만 선다: {self.pattern}")


class Router:
    def __init__(self, routes=()):
        self._exact = {}
        self._prefix = []
        for r in routes:
            self.add(r)

    def add(self, route):
        if not route.prefix:
            key = (route.method, route.pattern)
            if key in self._exact:
                raise ValueError(f"정확 경로 중복: {route.method} {route.pattern}")
            self._exact[key] = route
            return route
        for other in self._prefix:
            if other.method == route.method and (route.pattern.startswith(other.pattern)
                                                 or other.pattern.startswith(route.pattern)):
                raise ValueError(f"접두 겹침: {route.method} {route.pattern} ↔ {other.pattern}")
        self._prefix.append(route)
        return route

    def resolve(self, method, path):
        hit = self._exact.get((method, path))
        if hit is not None:
            return hit
        for r in self._prefix:
            if r.method == method and path.startswith(r.pattern):
                return r
        return None

    def routes(self):
        return list(self._exact.values()) + list(self._prefix)


# ── 기본 행 ───────────────────────────────────────────────────────────

def health(req):
    """`GET /api/v1/health` — 인증 없이 받는 끝점(2.3, 나머지는 `default_routes`). 둘째는 `POST /install-code`(이슈 #20572, `server/api.py`)다."""
    conn = db.connect()
    try:
        ep = db.epoch(conn)
    finally:
        conn.close()
    return json_response(200, {"ok": True, "server": SERVER_NAME, "schema": SCHEMA_VERSION,
                               "version": version(), "epoch": ep, "seq": None})


def default_routes():
    """서버의 라우트 표 — `health`(로그인·연결 토큰 없이 받는 끝점 일곱의 하나 — 나머지 여섯은 `api.routes` 의 `install-code`(설치 코드가 문이다)와 `appapi` 의 `send`·`permit/addr`·`permit/off`(허가증이 문이다), `appget` 의 `/api/app/latest`(버전만 답한다)와 `/app/l/`(받는 링크의 열쇠가 문이다)다), 이슈 API(`server/api.py`, 리포트·첨부는 `server/blobs.py`), 폰 앱 끝점(`server/appapi.py`)과 앱 받기(`server/appget.py`), 포털 아홉 화면과
    로그인(`server/portal.py`). 둘이 이 모듈의 `Route`·`ApiError` 를 쓰므로 여기서 늦게 싣는다."""
    from server import api, appapi, appget, portal, relay
    return Router([
        Route("GET", "/api/v1/health", health, name="health"),
        *api.routes(),
        *portal.routes(),
        *relay.routes(),
        *appapi.routes(),
        *appget.routes(),
    ])


# ── 처리기 ────────────────────────────────────────────────────────────

def app_path(path, base):
    """요청 경로에서 접두를 뗀 앱 경로. 접두 뒤가 `/` 이거나 끝일 때만 뗀다."""
    if base and (path == base or path.startswith(base + "/")):
        return path[len(base):] or "/"
    return path


_LOG_KEY_RE = re.compile(r"(/|%2[fF])~?[0-9a-fA-F]{32}(?![0-9a-fA-F])")
# 통화 소리 조각(이슈 #20871)과 터미널의 잠근 글(이슈 #20898)은 초에 여러 번이라 안 남긴다. 거절된 것은 `relay.log` 에 남는다
_CALL_PART_RE = re.compile(r"/c/[^/]+(?:/~[^/]+)?/(?:call/up/[0-9a-f]{32}/[0-9]+|term/(?:up|down)/[0-9a-f]{32})")
_LOG_LINK_RE = re.compile(r"wdl(?:_|%5[fF])[A-Za-z0-9_%-]*")          # 앱 받는 링크의 열쇠(`applink_srv.PREFIX`)


def log_path(path, base=""):
    """서버 stderr 로그에 적을 경로 — `/c/` 아래(사람 콘솔 넘기기)는 `/c/<아이디>/<첫 마디>` 까지만 적는다. 둘째 마디 뒤에는
    승인 화면 키(`/perm/<키>`) 같은 비밀이 올 수 있어 journald 에 남기지 않는다(`relay.log` 와 같은 규칙, 이슈 #2294).
    표 주소(`/c/<아이디>/~<표>/…`)는 표를 지우고 그 뒤 첫 마디를 적는다 — `/c/<아이디>/~/<첫 마디>`(이슈 #20059).
    로그인 없는 링크(`/s/<공유 열쇠>`)는 열쇠가 곧 여는 힘이라 `/s/~` 만 적는다. 나머지 경로도 32자리 16진수 마디는 `~` 로 지운다 —
    `//s/<열쇠>/`·`/%73/<열쇠>/`·`/S/<열쇠>/` 처럼 어긋난 주소는 404 지만 그 줄에 산 열쇠가 남는다.
    앞이나 접두 뒤의 빗금이 겹친 `/c/` 주소도 404 지만 승인 키는 16진수가 아니라 그 거르기에 안 걸린다 — 빗금을 하나로 모아 `/c/`
    규칙을 걸고, 적는 글에는 온 빗금을 그대로 둔다(이슈 #20127).
    앱 받는 링크(`/app/l/<열쇠>`·`…/get`)도 열쇠가 여는 힘이라 `/app/l/~` 만 적고, 어긋난 주소에 든 열쇠(`wdl_…`)도 `~` 로 지운다(이슈 #20594)."""
    p = app_path(path, base)
    if p.startswith("/s/"):
        return path[:len(path) - len(p)] + "/s/~"
    one = "/" + app_path("/" + path.lstrip("/"), base).lstrip("/")      # `/c/` 로 시작하면 늘 `path` 의 꼬리다
    if one.startswith("/app/l/"):
        return path[:max(0, len(path) - len(one))] + "/app/l/~"      # 앞 빗금 없는 요청줄은 `one` 이 한 자 더 길다
    if one.startswith("/c/"):
        parts = one.split("/", 5)
        head = path[:len(path) - len(one)]
        if len(parts) <= 3 or not parts[3].startswith("~"):
            return head + "/".join(parts[:4])
        if one == p:                # 빗금이 겹친 표 주소는 아래 거르기가 표와 열쇠를 지운다(표로는 승인 화면이 열리지 않는다)
            return head + "/".join(parts[:3] + ["~"] + parts[4:5])
    return _LOG_LINK_RE.sub("~", _LOG_KEY_RE.sub(r"\1~", path))


def _log(method, path, code):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {method} {path} -> {code}", file=sys.stderr, flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = SERVER_NAME
    router = None              # make_server 가 하위 클래스에 심는다
    base = ""

    def log_message(self, fmt, *args):      # 한 요청 한 줄은 `_log` 가 남긴다
        return

    def end_headers(self):
        # 모든 응답(오류·raw 행 포함)에 판 머리 — 보통 응답·send_error·raw 핸들러가 모두 이 자리를 지난다.
        self.send_header(VERSION_HEADER, version())
        super().end_headers()

    def send_header(self, keyword, value):
        if keyword.lower() == "location" and isinstance(value, str) and value.startswith("/"):
            value = self.base + value
        super().send_header(keyword, value)

    def send_raw_header(self, keyword, value):
        """`Location` 접두 재작성 없이 그대로 쓴다 — 중계가 콘솔이 낸 응답 머리를 넘길 때(콘솔이 이미 접두를 붙였다)."""
        super().send_header(keyword, value)

    def _send(self, resp):
        self.send_response(resp.code)
        self.send_header("Content-Type", resp.ctype)
        self.send_header("Content-Length", str(len(resp.body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in resp.headers:
            if k.lower() == "x-content-type-options":      # 위에서 이미 보냈다 — 응답이 한 번 더 달면 같은 머리가 두 줄 나간다
                continue
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(resp.body)

    def _not_found(self, path):
        if path.startswith(API):
            return error_response(404, "not_found", "없는 경로다")
        return Response(404, "없는 경로다\n".encode("utf-8"))

    def _dispatch(self, method):
        split = urllib.parse.urlsplit(self.path)
        path = app_path(split.path, self.base)
        route = self.router.resolve(method, path)
        if route is None:
            if any(path.startswith(p) or path == p.rstrip("/") for p in RESERVED):
                resp = error_response(404, "reserved", "아직 열지 않은 자리다")   # 행이 없는 자리만
            else:
                resp = self._not_found(path)
            self._send(resp)
            _log(method, log_path(split.path, self.base), resp.code)
            return
        req = Request(method, path, urllib.parse.parse_qs(split.query, keep_blank_values=True),
                      self.headers, self.client_address[0] if self.client_address else "", route,
                      _rfile=self.rfile)
        if route.raw:
            route.handler(self, req)
            if not _CALL_PART_RE.fullmatch(path):
                _log(method, log_path(split.path, self.base), "raw")
            return
        resp = self._call(route, req)
        self._send(resp)
        _log(method, log_path(split.path, self.base), resp.code)

    def _call(self, route, req):
        try:
            return route.handler(req)
        except ApiError as e:
            return e.response()
        except db.IdCeiling as e:
            return error_response(409, "id_ceiling", f"{e.table} 의 번호가 상한 {e.ceiling} 에 닿았다",
                                  table=e.table, ceiling=e.ceiling)
        except db.DbBusy:
            return error_response(503, "db_busy", "DB 가 바쁘다 — 잠시 뒤 다시",
                                  headers=(("Retry-After", str(RETRY_AFTER_SEC)),))
        except (db.IoError, OSError) as e:
            print(f"[server] io_error {req.method} {log_path(req.path)}: {type(e).__name__}: {e}", file=sys.stderr,
                  flush=True)
            return error_response(500, "io_error", "디스크에 쓰지 못했다 — 트랜잭션은 버렸다")
        except sqlite3.OperationalError as e:
            if db._is_busy(e):
                return error_response(503, "db_busy", "DB 가 바쁘다 — 잠시 뒤 다시",
                                      headers=(("Retry-After", str(RETRY_AFTER_SEC)),))
            return self._internal(req)
        except Exception:  # noqa: BLE001 — 마지막 그물: 연결을 응답 없이 끊지 않는다. 쓰기는 tx 를 지나며 버려졌다
            return self._internal(req)

    def _internal(self, req):
        """뜻밖의 예외 → 500. 자취는 서버 로그(stderr)에만 남기고 본문에는 싣지 않는다. `/api/` 아래는 2.3 의 JSON
        꼴(`internal`), 밖(포털)은 글 한 줄."""
        print(f"[server] internal {req.method} {log_path(req.path)}:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        if req.path.startswith(API):
            return error_response(500, "internal", "서버 안에서 뜻밖의 오류가 났다 — 쓰기는 버렸다")
        return Response(500, "서버 안에서 뜻밖의 오류가 났다\n".encode("utf-8"))

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")                # 행이 없는 경로면 다른 메서드처럼 404


def make_server(host=None, port=None, router=None, base=None):
    """서버 객체 — 시험은 `port=0` 으로 빈 포트에 띄운다."""
    handler = type("BoundHandler", (Handler,), {
        "router": router if router is not None else default_routes(),
        "base": conf.base_path() if base is None else base,
    })
    return ThreadingHTTPServer((host or conf.bind(), conf.port() if port is None else port), handler)


def start_problem():
    """서버를 띄우면 안 되는 사유 — 괜찮으면 빈 값. 접두 꼴(`conf.base_path` 가 SiteError)과 가짜 GitHub 로그인이 사본
    서버 꼴이 아닌 설정에서 켜진 경우(`webauth.fake_problem`). 사내 주소 꼴(`conf.lan_url` 이 SiteError)과 공개 저장소 주소 꼴(`conf.public_repo`, 설치 명령에 든다)와 Firebase 키 경로 꼴(`conf.firebase_key_file`)도 접두처럼 그대로 낸다."""
    from server import webauth
    conf.base_path()
    conf.lan_url()
    conf.public_repo()
    conf.firebase_key_file()
    why = webauth.fake_problem()
    return f"WATCHDOG_GITHUB_FAKE 는 시험용 사본 서버에서만 켠다 — {why}" if why else ""


def serve():
    why = start_problem()
    if why:
        raise SystemExit(f"{SERVER_NAME}: {why}")
    srv = make_server()
    print(f"{SERVER_NAME} on http://{srv.server_address[0]}:{srv.server_address[1]}{srv.RequestHandlerClass.base}",
          flush=True)
    srv.serve_forever()
