"""앱 문 `/api/app/`(이슈 #20594 판 1) — 모바일 앱이 관제소에 폰을 잇고 푸시 길·치운 알림을 알리는 끝점 넷의 순수 함수.

끝은 `link`(코드로 잇기)·`push`·`seen`·`unlink`(앱 토큰) 넷이다. 코드를 받는 `/api/app/code` 는 화면 토큰 머리로 재는 다른 라우트다(console.py).
입구는 `handle` 하나이고 답은 늘 `(HTTP 코드, JSON 객체)` — 오류는 `{"error": <낱말>, "message": <한 줄>}`. 차례는 ① 경로(모르는 끝은 404 `path`)
② `link` 면 코드 ③ 나머지는 `X-WD-App-Token`(없거나 끊긴 토큰은 401 `token`) ④ 본문 JSON(400 `input`) ⑤ 끝점이다.

바깥 도구 문(`tooldoor`)과 달리 사외 길(중계)로 와도 받는다 — 폰은 집 밖에서 팀 서버 중계를 거쳐 오고, 중계는 `Cookie`·`Authorization` 머리를
떼지만 `X-WD-App-Token` 은 남긴다. 그래서 `Authorization` 이 아니라 이 머리에 토큰을 싣는다. 틀린 코드·지난 코드·쓴 코드의 답은 글자까지 같다."""
import json
import re
import sys
import urllib.parse

import applink
import sitecfg
import teamapi
import tracker

PREFIX = "/api/app/"
MAX_BODY = 16 * 1024
SEEN_MAX = 100
SERVER_MAX = 300
PERMIT_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}\Z")
_ENDS = ("link", "push", "seen", "unlink")
_MSG = {"code": "코드가 맞지 않거나 지났다", "token": "앱 토큰이 없거나 끊겼다", "path": "모르는 주소다",
        "input": "요청 본문이 맞지 않는다", "server": "서버 주소가 맞지 않는다"}


class _Bad(Exception):
    """꼴이 틀린 입력 — 400. `args[0]` 은 오류 낱말(기본 `input`), `args[1]` 은 한 줄(없으면 낱말의 기본 글)."""


def _err(code, word, msg=None):
    return code, {"error": word, "message": msg or _MSG[word]}


def _header(headers, name):
    """머리 하나 — `http.client.HTTPMessage`(대소문자 무관 `get`)나 dict 둘 다 받는다."""
    if headers is None:
        return ""
    if isinstance(headers, dict):
        for k, v in headers.items():
            if k.lower() == name.lower():
                return v or ""
        return ""
    return headers.get(name) or ""


def _json_body(body):
    try:
        data = json.loads((body or b"").decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):      # 깊이 겹친 본문은 3.11 에서 RecursionError
        raise _Bad("input", "요청 본문이 JSON 이 아니다") from None
    if not isinstance(data, dict):
        raise _Bad("input", "요청 본문은 JSON 객체여야 한다")
    return data


def _origin(url):
    """`scheme://host[:port][/경로]` 꼴 주소를 (scheme, host, port, 경로) 로 — 사용자 정보·질의·조각이 있거나 꼴이 틀리면 None."""
    if not isinstance(url, str) or len(url) > SERVER_MAX or not url.isascii() or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        p = urllib.parse.urlsplit(url)
        host, port = p.hostname, p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not host or "@" in p.netloc or p.query or p.fragment or "?" in url or "#" in url:
        return None
    return p.scheme, host.lower(), port, p.path.rstrip("/")


def server_ok(url):
    """폰이 알려 준 팀 서버 주소를 받아도 되나 — `https://` 면 되고, `http://` 는 루프백이거나 이 관제소의 팀 서버(`teamapi.url()`)와 같을 때만.
    사용자 정보·질의·조각이 든 주소는 안 된다. 돌려주는 값은 끝 `/` 를 뗀 주소, 안 되면 None."""
    o = _origin(url)
    if o is None:
        return None
    scheme, host, port, path = o
    if scheme == "http" and not sitecfg.is_loopback(host):
        team = _origin(teamapi.url())
        if team is None or (scheme, host, port, path) != team:
            return None
    return url.rstrip("/")


def _link(conn, data):
    code, label = data.get("code"), data.get("label", "")
    if not isinstance(code, str) or not isinstance(label, str):
        raise _Bad("input")
    out = applink.link(conn, code, label)
    return _err(403, "code") if out is None else (201, out)


def _push(conn, phone, data):
    server, permit = data.get("server"), data.get("permit")
    if not isinstance(server, str) or not isinstance(permit, str) or not PERMIT_RE.match(permit):
        raise _Bad("input")
    ok = server_ok(server)
    if ok is None:
        raise _Bad("server")
    applink.set_push(conn, phone["id"], ok, permit)
    return 200, {}


def _seen(conn, phone, data):
    items = data.get("items")
    if not isinstance(items, list) or len(items) > SEEN_MAX:
        raise _Bad("input")
    applink.seen(conn, items)
    return 200, {}


def _unlink(conn, phone, data):
    applink.off(conn, phone["id"])
    return 200, {}


def precheck(path, headers):
    """DB 를 열기 전에 가를 수 있는 것 — 모르는 끝(404 `path`)과 토큰 머리가 없거나 `wdp_` 꼴이 아닌 것(401 `token`). 걸리면 `(코드, 객체)`,
    아니면 None. 콘솔 입구가 DB 를 열기 전에 부른다(`tooldoor.handle` 이 토큰 앞에서 DB 를 안 여는 것과 같다)."""
    end = (path or "").partition("?")[0]
    end = end[len(PREFIX):] if end.startswith(PREFIX) else None
    if end not in _ENDS:
        return _err(404, "path")
    if end != "link":
        raw = _header(headers, applink.TOKEN_HEADER)
        if not isinstance(raw, str) or not raw.startswith(applink.PREFIX) or not raw.isascii():
            return _err(401, "token")
    return None


def error_for(exc):
    """문을 부르다 난 예외 → `(코드, 객체)`. 잠긴 DB 는 503 `busy`(다시 해 볼 일), 그 밖은 500 `fail`.
    503 은 여기서 stderr 에 예외 종류만 한 줄 남긴다(예외 글은 싣지 않는다) — 500 의 자취는 부르는 쪽(`console._app_door_post`)이 남긴다."""
    if isinstance(exc, tracker.sqlite3.OperationalError) and ("locked" in str(exc) or "busy" in str(exc)):
        print(f"[appdoor] 503 {type(exc).__name__}", file=sys.stderr)
        return 503, {"error": "busy", "message": "관제소 DB 가 바쁘다 — 잠시 뒤 다시"}
    return 500, {"error": "fail", "message": "관제소가 요청을 처리하지 못했다"}


def handle(conn, path, headers, body):
    """문 한 건 → `(HTTP 코드, JSON 객체)`. 모르는 끝이면 DB 를 만지기 전에 404, 토큰 머리가 없거나 꼴이 틀리면 DB 를 만지기 전에 401,
    토큰이 틀리면 끝점을 부르기 전에 401."""
    bad = precheck(path, headers)
    if bad is not None:
        return bad
    end = (path or "").partition("?")[0][len(PREFIX):]
    try:
        if end == "link":
            return _link(conn, _json_body(body))
        phone = applink.who(conn, _header(headers, applink.TOKEN_HEADER))
        if phone is None:
            return _err(401, "token")
        data = {} if end == "unlink" else _json_body(body)
        return {"push": _push, "seen": _seen, "unlink": _unlink}[end](conn, phone, data)
    except _Bad as e:
        word = e.args[0] if e.args else "input"
        return _err(400, word, e.args[1] if len(e.args) > 1 else None)
    except tracker.sqlite3.OperationalError as e:
        code, obj = error_for(e)
        if code == 503:
            return code, obj
        raise
