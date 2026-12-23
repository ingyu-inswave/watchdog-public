"""폰 앱 받기(이슈 #20594 판 5, 설계서 `2026-12-23-mobile-app-p5-20594-design.md` 3·4절) — 새 판 묻기와 앱 파일 내려 주기.

- **`GET /api/app/latest`** — 앱이 새 판이 있나 묻는다. 로그인은 없고 `appapi` 의 쿠키 끝점과 같은 머리(`X-WD-App`·`Sec-Fetch-Site`)만 요구해
  브라우저 화면은 못 부른다. 답은 버전, 번호, 바뀐 것, 크기뿐이고 올린 앱이 없으면 `{}` 다.
- **`GET /app/get`** — 포털에 로그인한 사람이 앱 파일을 받는다. 로그인이 없으면 다른 포털 화면처럼 로그인으로 보내고, 다녀오면 `/app` 이다
  (내려받기 주소로 돌아오면 빈 화면이 남는다).
- **`GET /app/l/<열쇠>/get`** — 받는 링크(`applink_srv`)로 로그인 없이 받는다. `GET /app/l/<열쇠>` 는 받는 화면 `link_page` 다. 못 쓰는 링크는
  까닭을 가르지 않고 404 한 가지다.

앱 파일은 `raw` 행이 1MB 씩 흘려보낸다(`send_apk`). DB 연결은 보내기 **앞**에서 닫는다 — 느린 폰이 연결을 붙들지 않게. 파일은 한 번만 열어, 보내는
사이 새 판이 올라와도 받던 판을 끝까지 준다. 끊긴 폰은 `Range` 로 잇고, `If-Range` 의 표(`ETag` = sha256)가 다르면 새 판을 처음부터 받는다.

화면은 `server/app_portal.py` 가 그린다 — 브라우저가 보는 답(받는 화면, 죽은 링크, 앱이 없을 때)은 모두 그 화면이고, 앱이 없을 때의 `/app/get` 은
까닭을 말하는 `/app` 으로 보낸다. 글 한 줄짜리 답은 파일을 여는 사이 앱이 없어졌을 때와 416 뿐이다. `portal` 과는 `asks_portal` 처럼 서로 실릴 수 있어 `portal` 의 이름은 부를 때 찾는다."""
import re
import sys
import threading

from server import app_portal, appapi, appfile, applink_srv, db, portal, webauth
from server.app import Response, Route, json_response

LINK = "/app/l/"
CTYPE = "application/vnd.android.package-archive"
SEND_SEC = 300                         # 한 조각(1MB)을 이 시간 안에 못 받는 폰은 끊는다 — 멈춘 받기가 스레드를 붙들지 않게
SEND_MAX = 32                          # 한꺼번에 보내는 수 — 받는 링크는 로그인이 없어, 넓게 퍼져도 서버의 스레드를 다 쓰지 않게
_SENDS = threading.BoundedSemaphore(SEND_MAX)
_RANGE_RE = re.compile(r"bytes=([0-9]{1,18})-([0-9]{1,18})?")
NO_STORE = (("Cache-Control", "no-store"),)
LINK_HEAD = NO_STORE + (("Referrer-Policy", "no-referrer"),)      # 주소에 열쇠가 들었다


def _text(code, message, headers=NO_STORE):
    return Response(code, (message + "\n").encode("utf-8"), headers=headers)


def none_yet():
    return _text(404, "아직 올린 앱이 없다")


# ── 새 판 묻기 ────────────────────────────────────────────────────────

def get_latest(req):
    """`GET /api/app/latest` — `{"version", "code", "note", "bytes"}`, 올린 앱이 없으면 `{}`. 머리가 틀리면 403 `app_only`."""
    appapi._app_only(req)
    info = appfile.current()
    return json_response(200, {k: info[k] for k in ("version", "code", "note", "bytes")} if info else {}, NO_STORE)


# ── 앱 파일 보내기 ────────────────────────────────────────────────────

def etag(info):
    return f'"{info["sha256"]}"'


def span(headers, info):
    """요청이 바라는 구간 `(상태, 첫 바이트, 마지막 바이트)` — 200 은 통째, 206 은 구간, 416 은 파일 밖이다. 구간은 `bytes=a-`·`bytes=a-b` 하나만
    받고, 다른 꼴이나 머리가 겹친 것은 없는 것으로 친다. `If-Range` 가 지금 파일의 `ETag` 가 아니면 구간을 버리고 통째로 준다.
    `If-Match` 가 지금 파일이 아니면 412 다 — 받는 사이 새 판이 올라왔는데 뒷부분을 이어 주면 두 판이 섞인 파일이 된다."""
    size = info["bytes"]
    want = [t.strip() for v in headers.get_all("If-Match") or [] for t in v.split(",")]
    if want and "*" not in want and etag(info) not in want:
        return 412, 0, 0
    whole = (200, 0, size - 1)
    got = headers.get_all("Range") or []
    m = _RANGE_RE.fullmatch(got[0].strip()) if len(got) == 1 else None
    if m is None or any(v.strip() != etag(info) for v in headers.get_all("If-Range") or []):
        return whole
    a = int(m[1])
    b = int(m[2]) if m[2] else size - 1
    if m[2] and b < a:
        return whole
    return (416, 0, 0) if a >= size else (206, a, min(b, size - 1))


def _open(info):
    """앱 파일을 연다 → `(손잡이, 판)`. 그사이 새 판이 두 번 올라와 파일이 없어졌으면 지금 판으로 한 번 더, 그래도 없으면 `(None, None)`."""
    for again in (True, False):
        try:
            f = open(info["path"], "rb")
        except OSError:
            f = None
        if f is not None:
            if f.seek(0, 2) == info["bytes"]:
                return f, info
            f.close()
        info = appfile.current() if again else None
        if info is None:
            break
    return None, None


def send_apk(handler, req, info):
    """앱 파일을 흘려보낸다 — `raw` 행이 부른다. `info` 는 `appfile.current()` 의 사전이다. DB 연결은 부르기 전에 닫는다. 폰이 도중에 끊으면
    말없이 끝낸다."""
    handler.close_connection = True
    if not _SENDS.acquire(blocking=False):
        return handler._send(_text(503, "지금 받는 사람이 많다. 1분 뒤에 다시 받는다", NO_STORE + (("Retry-After", "60"),)))
    f = None
    try:
        f, info = _open(info)
        if f is None:
            return handler._send(none_yet())
        code, a, b = span(req.headers, info)
        if code == 412:
            return handler._send(_text(412, "그사이 앱의 새 버전이 올라왔다. 처음부터 다시 받는다", NO_STORE))
        if code == 416:
            return handler._send(_text(416, "파일 밖의 구간이다", NO_STORE + (("Content-Range", f"bytes */{info['bytes']}"),)))
        handler.connection.settimeout(SEND_SEC)
        handler.send_response(code)
        for k, v in (("Content-Type", CTYPE), ("Content-Length", str(b - a + 1)),
                     ("Content-Disposition", f'attachment; filename="{appfile.file_name(info)}"'),
                     ("Cache-Control", "private, no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Accept-Ranges", "bytes"), ("ETag", etag(info))):
            handler.send_header(k, v)
        if code == 206:
            handler.send_header("Content-Range", f"bytes {a}-{b}/{info['bytes']}")
        handler.end_headers()
        f.seek(a)
        left = b - a + 1
        while left:
            piece = f.read(min(appfile.PIECE, left))
            if not piece:                      # 파일이 줄었다 — 길이가 모자란 채 닫히면 폰은 실패로 안다
                break
            handler.wfile.write(piece)
            left -= len(piece)
    except (ConnectionError, TimeoutError):    # 폰이 떠났거나 멈췄다
        pass
    except OSError as e:
        print(f"[server] 앱 파일을 보내다 멎었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    finally:
        _SENDS.release()
        if f is not None:
            f.close()


def _answer(handler, req, gate):
    """`gate(req)` 를 보통 행처럼 부르고(예외는 `Handler._call` 이 답으로 바꾼다) `Response` 면 그대로, 판이면 앱 파일을 보낸다."""
    handler.close_connection = True
    out = handler._call(Route("GET", req.route.pattern, gate), req)
    if not isinstance(out, Response):
        return send_apk(handler, req, out)
    try:
        handler._send(out)
    except OSError:                            # 이미 떠났다
        pass


# ── 주소 ──────────────────────────────────────────────────────────────

def _login_gate(req):
    conn = db.connect()
    try:
        sess = webauth.session(conn, req.headers)
    finally:
        conn.close()
    if sess is None:
        return portal.redirect("/login?next=%2Fapp", code=302)
    return appfile.current() or portal.redirect(app_portal.SCREEN, code=302)


def app_get(handler, req):
    """`GET /app/get` — 로그인한 사람에게 앱 파일."""
    _answer(handler, req, _login_gate)


def link_key(req):
    """`/app/l/<열쇠>` 와 `/app/l/<열쇠>/get` 의 열쇠 글(꼴은 재지 않는다)."""
    return req.path[len(LINK):].split("/", 1)[0]


def _link_gate(req):
    conn = db.connect()
    try:
        row = applink_srv.lookup(conn, link_key(req))
        if row is None:
            return app_portal.dead_screen(conn)
        info = appfile.current()
        if info is None:
            return app_portal.link_screen(conn, req, row, link_key(req), None, code=404)
        code, first, _last = span(req.headers, info)
        if code < 400 and first == 0:         # 이어 받는 요청은 새 받기가 아니다
            applink_srv.used(conn, row["id"])
    finally:
        conn.close()
    return info


def link_page(req):
    """`GET /app/l/<열쇠>` — 받는 화면. 그 밖의 경로와 죽은 링크는 같은 404 한 장이다."""
    conn = db.connect()
    try:
        row = applink_srv.lookup(conn, link_key(req)) if req.path == LINK + link_key(req) else None
        if row is None:
            return app_portal.dead_screen(conn)
        return app_portal.link_screen(conn, req, row, link_key(req), appfile.current())
    finally:
        conn.close()


def app_link(handler, req):
    """`GET /app/l/` 접두 행 — `<열쇠>/get` 은 앱 파일, 나머지는 `link_page`."""
    _answer(handler, req, _link_gate if req.path == f"{LINK}{link_key(req)}/get" else link_page)


def routes():
    """서버 라우트 표에 더할 행 — `app.default_routes` 가 싣는다."""
    return [
        Route("GET", f"{appapi.PATH}/latest", get_latest, name="app-latest"),
        Route("GET", "/app/get", app_get, raw=True, name="app-get"),
        Route("GET", LINK, app_link, prefix=True, raw=True, name="app-link"),
    ]
