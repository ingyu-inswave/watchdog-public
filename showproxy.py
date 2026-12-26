"""`/show/` 사외 대리 — 등록한 서버(포트)를 표로 온 사외 요청에 대신 묻고 답한다(이슈 #20059 판 2, 설계 4.6).

격리된 문서(`sandbox`, `allow-same-origin` 없음)는 쿠키와 저장소를 못 쓴다. 그래서 콘솔이 (열쇠, 보는 사람) 마다 자리(`View`)를
쥔다 — 윗 서버가 준 `Set-Cookie` 는 브라우저로 보내지 않고 자리의 `Jar` 가 먹고, 다음 요청에 경로가 맞는 것만 붙인다. 문서가
바꾼 저장소·스크립트 쿠키는 대역 스크립트(`web/showshim.js`, Task 6)가 `__show/state` 로 보내고 다음 문서가 `window.__SHOW__` 로
이어받는다. 보는 사람은 서버가 서명해 싣는 `X-Watchdog-Relay-Viewer`(`tlsserve.relay_viewer`)다 — 없으면 404.

주소: HTML·CSS 의 절대 주소(`/x`, 윗 origin)와 `Location` 을 표가 든 앞부분으로 바꾼다. 메서드: 사외 길은 GET·POST 만 나르므로
`POST` + `X-Show-Method` 를 `TUNNEL` 메서드로 되돌린다. 응답·본문은 사외 주소 바꾸기(`config.outside_rewrite`)와 되돌리기
(`Handler._relay_unrewrite_body`)를 거치지 않는다 — 발신은 `Handler._send_bytes(…, show=True)`·`Handler._send_show_stream` 뿐.
연결 전에 포트 주인과 이름(`showreg.check_live_cached` — 10초 캐시)을 요청마다 잰다.

다른 PC 의 포트(`row["pc"]`, 이슈 #20676)는 표가 없는 사내 요청도 이리로 온다 — 읽기만이고, 앞부분에 표가 없고, 보는 사람은 그 기기의 주소다.
"""
import dataclasses
import datetime
import email.utils
import functools
import http.client
import itertools
import json
import re
import select
import socket
import ssl
import threading
import time
import urllib.parse

import config
import relayproto
import showreg
import showroute
import tlsserve
import ui

IDLE_SEC = 12 * 3600                    # 이만큼 안 쓴 자리는 지운다(다시 로그인)
TEXT_MAX = 8 * 1024 * 1024              # 넘는 HTML·CSS 는 바꾸지 않고 흘린다
TUNNEL = {"PUT", "PATCH", "DELETE", "HEAD"}
CONNECT_SEC = 5
HEAD_SEC = 60                           # 윗 응답 머리를 기다리는 상한
STREAM_IDLE_SEC = 300                   # 흘리는 동안 한 번 읽기의 상한(SSE 가 조용한 동안)
CACHE_MAX = relayproto.TICKET_TTL_SEC   # 주인의 브라우저 캐시 상한
STATE_MAX = 1024 * 1024                 # `__show/state` 본문 상한
JAR_MAX = 300                           # 한 자리의 쿠키 수 상한
COOKIE_MAX = 4096                       # 쿠키 하나의 이름+값 바이트 상한(브라우저와 같다) — 넘으면 그 쿠키를 무시한다
COOKIE_PATH_MAX = 1024                  # 쿠키 경로의 바이트 상한 — 경로도 자리에 남는다
GUEST_VIEWS_MAX = 64                    # 등록 하나에 손님이 쥘 자리 수 — 주인의 자리는 세지 않는다
GUEST_UPSTREAMS_MAX = 48                # 손님 몫으로 함께 여는 윗 서버 연결(콘솔 전체) — 주인 몫은 세지 않는다
GONE_POLL_SEC = 1.0                     # 윗 서버를 기다리는 사이 손님이 떠났는지 보는 주기
GUEST_STATE_KEYS_MAX = 2000             # 손님 자리의 저장소 한 칸(local·session)의 열쇠 수 상한 — 주인에게는 없다
_CHUNK = 64 * 1024
_PREFIX_STATE = "__show/"
OTHER_SUB = _PREFIX_STATE + "elsewhere"      # 손님의 화면이 같은 PC 의 다른 포트로 갈 때 대신 여는 자리 — 주소와 PC 를 말하지 않는다

_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te", "trailer",
        "trailers", "transfer-encoding", "upgrade"}
# `authorization` 은 브라우저가 실은 것을 넘기지 않는다 — 대역이 옮겨 실은 `X-Show-Authorization` 만 되돌린다(팀 서버가
# 표 요청에서도 `Authorization` 을 지우므로, `server/relay.py`). 콘솔의 머리(`X-Watchdog-*`)는 아래에서 접두로 뺀다
_REQ_DROP = _HOP | {"cookie", "host", "origin", "referer", "accept-encoding", "x-show-method", "content-length",
                    "authorization", "x-show-authorization"}
_SHOW_AUTH = "x-show-authorization"
_REQ_DROP_DOC = {"if-none-match", "if-modified-since"}     # 문서는 늘 새로 받는다 — 캐시에서 뜨면 옛 저장소를 물려받는다
_RESP_DROP = _HOP | {"set-cookie", "content-security-policy", "content-security-policy-report-only",
                     "strict-transport-security", "content-length", "content-encoding", "cache-control",
                     "referrer-policy", "date", "server"}  # 날짜·서버는 `send_response` 가 단다(두 줄 금지)
_NOSNIFF = (("X-Content-Type-Options", "nosniff"),)
_NO_STORE = (("Cache-Control", "no-store"),)
_PATH_SAFE = "".join(chr(c) for c in range(0x21, 0x7F))   # 이미 퍼센트 꼴인 값은 그대로, 아스키 밖만 인코딩


# ── 쿠키 자리 ─────────────────────────────────────────────────────────────────

@dataclasses.dataclass
class _Cookie:
    value: str
    expires: float | None
    httponly: bool
    order: int


def _default_path(req_path):
    """RFC 6265 5.1.4 — 요청 경로의 디렉터리(마지막 `/` 앞). 없으면 `/`."""
    if not req_path.startswith("/") or req_path.count("/") <= 1:
        return "/"
    return req_path[:req_path.rfind("/")]


def _path_match(req_path, cookie_path):
    return req_path == cookie_path or (req_path.startswith(cookie_path)
                                       and (cookie_path.endswith("/") or req_path[len(cookie_path)] == "/"))


def _http_time(value):
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


_WS = " \t\r\n"             # 맨 `strip()` 은 A0·85 도 깎는다 — 「젠」(EC A0 A0) 같은 UTF-8 글자의 끝 바이트다
_CTL_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")
_LONE_RE = re.compile("[\ud800-\udfff]")


def _wire(text):
    """문서가 쓴 글자 → UTF-8 바이트를 latin-1 로 푼 글자(`http.client` 가 머리를 주고받는 꼴 — 글자 수가 곧 바이트 수다).
    짝 없는 대리 글자는 브라우저처럼 U+FFFD 다."""
    return _LONE_RE.sub("\ufffd", text).encode("utf-8").decode("latin-1")


class Jar:
    """쿠키 한 자리 — (이름, 경로) 마다 값·만료·HttpOnly. `Domain`·`Secure`·`SameSite` 는 무시한다(한 서버만 가리킨다).
    `now` 는 벽시계 초(`time.time()`) — `Expires` 와 같은 자다. 이름·값·경로는 모두 바이트를 latin-1 로 푼 글자(`_wire`)로
    쥔다 — 윗 서버가 준 것은 받은 바이트 그대로 돌려주고, 문서가 쓴 것은 브라우저처럼 UTF-8 바이트로 간다
    (이슈 #20127)."""

    def __init__(self):
        self._c = {}
        self._n = itertools.count()
        self._lock = threading.Lock()

    def __len__(self):
        return len(self._c)

    def store(self, set_cookie, req_path, now, *, script=False):
        """`Set-Cookie` 값 하나를 먹는다. `Max-Age<=0`·지난 `Expires` 는 지운다. `script` 면 문서(`document.cookie`)가 쓴
        것이다 — HttpOnly 를 달 수 없고 HttpOnly 쿠키를 덮거나 지우지 못한다(브라우저와 같다). 크기 상한(`COOKIE_MAX`·
        `COOKIE_PATH_MAX`)을 넘는 쿠키는 없던 일이다 — 있던 같은 이름을 바꾸지도 지우지도 않는다. 개수만 재면 손님 하나가
        `__show/state` 로 콘솔 메모리를 수백 MB 쥔다. 문서가 쓴 것에 제어 문자가 들었으면 그것도 없던 일이다(브라우저와 같다) —
        줄바꿈을 쥐면 `Cookie` 머리를 못 써 그 자리가 계속 막힌다."""
        set_cookie = set_cookie or ""
        if script:
            if _CTL_RE.search(set_cookie):
                return
            set_cookie = _wire(set_cookie)
        parts = set_cookie.split(";")
        name, sep, value = parts[0].partition("=")
        name, value = name.strip(_WS), value.strip(_WS)
        if not sep or not name or len(name + value) > COOKIE_MAX:
            return
        path, max_age, expires, httponly = None, None, None, False
        for attr in parts[1:]:
            k, _s, v = attr.partition("=")
            k, v = k.strip(_WS).lower(), v.strip(_WS)
            if k == "path" and v.startswith("/"):
                path = v
            elif k == "max-age":
                try:
                    max_age = int(v)
                except ValueError:
                    continue
            elif k == "expires":
                expires = _http_time(v)
            elif k == "httponly":
                httponly = True
        if max_age is not None:
            expires = now + max_age
        ident = (name, path or _default_path(req_path))
        if len(ident[1]) > COOKIE_PATH_MAX:
            return
        with self._lock:
            old = self._c.get(ident)
            if script and old is not None and old.httponly:
                return
            if expires is not None and expires <= now:
                self._c.pop(ident, None)
                return
            if old is None and len(self._c) >= JAR_MAX:
                return
            self._c[ident] = _Cookie(value, expires, httponly and not script,
                                     old.order if old is not None else next(self._n))

    def _matching(self, path, now, *, script):
        with self._lock:
            for ident in [i for i, c in self._c.items() if c.expires is not None and c.expires <= now]:
                del self._c[ident]
            hits = [(p, c, n) for (n, p), c in self._c.items()
                    if _path_match(path, p) and not (script and c.httponly)]
        hits.sort(key=lambda t: (-len(t[0]), t[1].order))
        return "; ".join(f"{n}={c.value}" for _p, c, n in hits)

    def header(self, path, now):
        """요청 `Cookie` 머리 값 — 경로가 맞는 것, 긴 경로 먼저(같으면 먼저 만든 것)."""
        return self._matching(path, now, script=False)

    def script(self, path, now):
        """문서가 볼 `document.cookie` 첫 값 — HttpOnly 아닌 것만, 바이트를 UTF-8 로 푼다(브라우저와 같다)."""
        return self._matching(path, now, script=True).encode("latin-1").decode("utf-8", "replace")


@dataclasses.dataclass
class View:
    jar: Jar
    local: dict
    session: dict
    used: float
    guest: bool = False
    wrote: bool = False     # 앱에 `POST` 를 보냈다(로그인 폼 등) — 손님이면 쓰기 공유로 온 팀원뿐이다

    def weight(self):
        """넘칠 때 버리는 차례(작은 것부터) — 빈 자리, 상태만 든 자리, 앱에 쓴 자리, 같으면 오래 안 쓴 것부터. 보기만 하는 링크 손님은
        보통 비어 있고, `__show/state` 로 일부러 채워도 앱에 쓴 자리는 못 민다(서버가 그 `POST` 를 막는다). 남는 한계: `POST` 없이
        로그인한 팀원(SSO 이동)의 자리는 상태를 채운 링크 손님 64명에 밀린다."""
        return self.wrote, bool(self.jar or self.local or self.session), self.used


_views = {}                 # (열쇠, 보는 사람, 손님인가) → View — 콘솔 메모리, 다시 뜨면 사라진다
_views_lock = threading.Lock()


def view(key, viewer, now, guest=False):
    """(열쇠, 보는 사람) 의 자리 — 보는 사람 값이 같아도 주인과 손님은 다른 자리다. 부를 때 `IDLE_SEC` 넘게 안 쓴
    자리를 지운다. 손님의 새 자리가 그 등록의 `GUEST_VIEWS_MAX` 를 넘으면 **손님** 자리를 `View.weight` 차례로 버린다 — 링크를 연
    사람이 많아도 주인의 로그인과 앱에 `POST` 한(쓰기 공유로 로그인한) 팀원의 로그인은 안 풀린다."""
    with _views_lock:
        for ident in [i for i, v in _views.items() if now - v.used > IDLE_SEC]:
            del _views[ident]
        v = _views.get((key, viewer, guest))
        if v is None:
            if guest:
                old = sorted((i for i, w in _views.items() if i[0] == key and w.guest), key=lambda i: _views[i].weight())
                for ident in old[:max(0, len(old) - GUEST_VIEWS_MAX + 1)]:
                    del _views[ident]
            v = _views[(key, viewer, guest)] = View(Jar(), {}, {}, now, guest)
        v.used = now
        return v


def drop_key(key):
    """등록 하나의 모든 자리와 포트 검사 캐시를 버린다(`showreg.off`)."""
    with _views_lock:
        for ident in [i for i in _views if i[0] == key]:
            del _views[ident]
    showreg.forget(key)


# ── 주소 바꾸기 ───────────────────────────────────────────────────────────────

_LEAD_HTML = rb"""(?P<lead>(?<![\w-])(?:href|src|action|formaction|poster|data)\s*=\s*["']|url\(\s*["']?|@import\s+["'])"""
_LEAD_CSS = rb"""(?P<lead>url\(\s*["']?|@import\s+["'])"""


@functools.lru_cache(maxsize=64)
def _pattern(lead, origin):
    start = rb"/(?![/\\])"
    if origin:
        start = rb"(?:" + start + rb"|" + re.escape(origin.encode("utf-8")) + rb"/)"
    return re.compile(lead + start, re.I)


def _rewrite(pat, body, front):
    repl = front.encode("utf-8") + b"/"
    # 이미 앞부분 아래인 경로(`~` 의 `%7E` 꼴 포함) — 쪽이 `location.pathname` 으로 지은 주소다(대역 `under` 와 같은 규칙)
    unders = (repl, repl.replace(b"~", b"%7E"), repl.replace(b"~", b"%7e"))

    def sub(m):
        at = m.end() - 1                  # 맞은 꼴의 끝 `/` — `origin/` 꼴이면 origin 뒤 경로의 첫 `/`
        if body.startswith(unders, at):
            return m.group("lead") + b"/"
        return m.group("lead") + repl
    return pat.sub(sub, body)


def rewrite_html(body, front, origin):
    """따옴표 친 `href|src|action|formaction|poster|data` 값과 `url(…)`·`@import` 의 `/…`(`//`·`/\\` 제외)와 `origin/…` 를
    `front/…` 로. 이미 `front/` 아래인 경로는 그대로 둔다(`origin/front/…` 는 `/front/…`). 바이트 정규식(아스키 꼴)이라
    디코딩하지 않는다."""
    return _rewrite(_pattern(_LEAD_HTML, origin), body, front)


def rewrite_css(body, front, origin):
    """`url(…)`·`@import` 만 — `rewrite_html` 과 같은 규칙."""
    return _rewrite(_pattern(_LEAD_CSS, origin), body, front)


def rewrite_location(value, origin, app_front):
    """`/x` 와 `origin/x` 는 `app_front + "/x"`(앱 경로 꼴 — `send_header` 가 접두를 붙인다), 그 밖은 그대로."""
    if value.startswith("/") and not value.startswith(("//", "/\\")):
        return app_front + value
    if origin and value.lower().startswith(origin.lower()):
        rest = value[len(origin):]
        if rest == "":
            return app_front + "/"
        if rest[0] == "/" and not rest.startswith(("//", "/\\")):
            return app_front + rest
        if rest[0] in "?#":
            return app_front + "/" + rest
    return value


# 다른 PC 의 앱이 적은 「내 PC」와 제 주소는 그 PC 의 포트다(이슈 #20676) — 그대로 내면 보는 쪽의, 관제소 PC 면 관제소의 같은 포트가 열린다
_NET = r"""(?:(https?):)?(?:[/\\]{2,}|(?<=http:)[/\\])(?:[^/\\?#@"'\s<>]*@)?([0-9A-Za-z.-]+|\[[0-9A-Fa-f:.]+\])(?::(\d{0,5}))?(?=[/\\?#"'\s)<>&]|$)"""
_NET_RE = re.compile(_NET, re.I)
_FAR_CSS = re.compile(_LEAD_CSS + _NET.encode(), re.I)
_FAR_HTML = re.compile(_LEAD_HTML[:-1] + rb"""|(?<![\w-])content\s*=\s*["']\s*[\d.]+\s*[;,]\s*(?:url\s*=\s*)?)""" + _NET.encode(), re.I)
_REFRESH_RE = re.compile(r"""(\s*[\d.]+\s*[;,]\s*(?:url\s*=\s*)?["']?)(.+)""", re.I | re.S)


class _Far:
    """다른 PC 의 앱이 낸 주소가 갈 곳. `front` 는 앞부분, `base` 는 관제소 안 주소에 붙일 접두다(`Location` 은 `send_header` 가 붙이니 빈 글)."""

    def __init__(self, row, front, base, guest):
        p = urllib.parse.urlsplit(row["target"])
        self.scheme, self.host, self.port, self.pc = p.scheme, p.hostname, p.port, row["pc"]
        self.front, self.base, self.guest = front, base, guest

    def spot(self, scheme, host, port):
        """그 origin 대신 쓸 앞부분(끝 `/` 없음), 이 앱의 PC 를 가리키지 않으면 None. 등록한 포트면 `front`, 다른 포트면 그 PC 의 포트로 물어
        여는 안내 화면이고 손님에게는 `OTHER_SUB` 다. 관제소 자신의 주소는 앱이 적어도 관제소의 것이다."""
        scheme, host = (scheme or self.scheme).lower(), host.lower().strip("[]")
        port = int(port or {"http": 80, "https": 443}[scheme])
        if not (config.says_here(host) or host == self.host):
            return None
        if (scheme, port) == (self.scheme, self.port):
            return self.front
        if self.guest:
            return f"{self.front}/{OTHER_SUB}"
        return None if config.is_console(scheme, host, port) else self.base + config.pc_port_path(scheme, host, port, self.pc)

    def location(self, value, origin):
        """`Location` 한 값. 질의에 든 주소는 그 앱이 읽을 글이라, 사외 주소 바꾸기(`Handler.send_header`)가 못 알아보게 적는다."""
        value = value.strip()
        m = _NET_RE.match(value)
        to = self.spot(*m.groups()) if m else None
        if to is not None:
            rest = value[m.end():]
            value = to if to.endswith(OTHER_SUB) else f"{to}/{rest[1:] if rest[:1] in ('/', chr(92)) else rest}"
        elif not m:
            value = rewrite_location(value, origin, self.front)
        if config.request_is_relay():
            head, sep, rest = value.partition("://")
            keep = head + sep if head.lower() in ("http", "https") else ""
            value = keep + value[len(keep):].replace("://", "%3A//")
        return value

    def refresh(self, value, origin):
        m = _REFRESH_RE.fullmatch(value)
        return m.group(1) + self.location(m.group(2), origin) if m else value

    def body(self, data, html):
        def sub(m):
            to = self.spot(*(g and g.decode("ascii") for g in m.groups()[1:]))
            if to is None:
                return m.group()
            return m.group("lead") + to.encode() + (b"" if data[m.end():m.end() + 1] in (b"/", b"\\") else b"/")
        return (_FAR_HTML if html else _FAR_CSS).sub(sub, data)

    def shim(self):
        """대역이 같은 규칙으로 바꿀 재료(`web/showshim.js` 의 `farPort`)."""
        own = [] if self.guest else [urllib.parse.urlsplit(b) for b in config.console_bases()]
        return {"scheme": self.scheme, "host": self.host, "port": self.port,
                "other": f"{self.front}/{OTHER_SUB}" if self.guest else "",
                "offsite": "" if self.guest else f"{self.base}{config.OFFSITE_PATH}", "pc": "" if self.guest else self.pc,
                "own": [[p.scheme, p.port or {"http": 80, "https": 443}[p.scheme]] for p in own if config.says_here(p.hostname)]}


_HEAD_RE = re.compile(rb"<head(?:\s[^>]*)?>", re.I)
_HTML_RE = re.compile(rb"<html(?:\s[^>]*)?>", re.I)
_HEAD_STOP_RE = re.compile(rb"<script|</head|<body|<!--", re.I)     # 주석 속 메타를 자리로 잡으면 대역이 주석에 든다
_DOCTYPE_RE = re.compile(rb"\A(?:\xef\xbb\xbf)?\s*<!doctype[^>]*>", re.I)
_META_CHARSET_RE = re.compile(rb"""<meta\s[^>]*?(?:charset\s*=|http-equiv\s*=\s*["']?content-type)[^>]*>""", re.I)


def inject_shim(html, cfg):
    """`<script>window.__SHOW__=<JSON>;</script><script>대역</script>` 를 첫 `<head…>` 바로 뒤에(없으면 `<html…>` 뒤, 그것도
    없으면 머리의 `<!doctype…>` 뒤, 그것도 없으면 맨 앞 — doctype 앞에 넣으면 quirks 모드다). 머리 안에서 첫 `<script`·
    주석(`<!--`)보다 앞에 charset 메타(`<meta charset>`·`http-equiv=Content-Type`)가 있으면 그
    메타 바로 뒤다 — 대역이 메타를 첫 1024 바이트 밖으로 밀면 charset 없는 서버의 글자가 깨진다. 어느 쪽이든 쪽의 스크립트보다
    앞이다. `<head>` 태그가 없는 문서도 같다(머리는 `<body` 까지). JSON 의 `<`·`>`·`&` 는 유니코드 이스케이프 — 값 속 `</script>` 가 태그를 닫지 못한다."""
    data = (json.dumps(cfg, ensure_ascii=True, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
    return inject_tag(html, f"<script>window.__SHOW__={data};</script><script>{ui.SHOWSHIM_JS}</script>".encode("utf-8"))


def inject_tag(html, tag):
    """`tag`(바이트)를 `inject_shim` 과 같은 자리에 끼운다 — 폴더·파일 등록의 저장소 대역(`showroute`, 이슈 #20166)도 쓴다."""
    m = _HEAD_RE.search(html) or _HTML_RE.search(html) or _DOCTYPE_RE.search(html)
    at = m.end() if m else 0
    if m:
        stop = _HEAD_STOP_RE.search(html, at)
        meta = _META_CHARSET_RE.search(html, at, stop.start() if stop else len(html))
        if meta:
            at = meta.end()
    return html[:at] + tag + html[at:]


# ── 캐시 ─────────────────────────────────────────────────────────────────────

def _directives(upstream):
    cc = ",".join(v for k, v in upstream if k.lower() == "cache-control")
    out = {}
    for part in cc.split(","):
        k, _s, v = part.partition("=")
        k = k.strip().lower()
        if k:
            out[k] = v.strip().strip('"')
    return out


def _first(upstream, name):
    for k, v in upstream:
        if k.lower() == name:
            return v
    return None


def cache_header(upstream, guest=False):
    """문서 아닌 파일의 `Cache-Control`(설계 4.6 「캐시」). 손님이거나 `no-store`·`no-cache`·`private`(max-age 없음)·기한
    없음이면 `no-store`, 아니면 `private, max-age=min(N, CACHE_MAX)` — N 은 `max-age` 또는 `Expires - Date`."""
    if guest:
        return "no-store"
    d = _directives(upstream)
    if "no-store" in d or "no-cache" in d:
        return "no-store"
    n = None
    if "max-age" in d:
        try:
            n = int(d["max-age"])
        except ValueError:
            return "no-store"
    elif "private" in d:
        return "no-store"
    else:
        exp = _http_time(_first(upstream, "expires") or "")
        if exp is not None:
            date = _http_time(_first(upstream, "date") or "")
            n = int(exp - (date if date is not None else time.time()))
    if n is None or n <= 0:
        return "no-store"
    return f"private, max-age={min(n, CACHE_MAX)}"


# ── 대리 ─────────────────────────────────────────────────────────────────────

def _cut_why(row):
    """말하다가 끊긴 까닭. 다른 PC 면 다시 잰다 — 다리가 끊긴 것과 그 서버가 꺼진 것이 여기서는 같은 꼴이다."""
    return (showreg.check_live_cached(row, fresh=True) or "unread") if row.get("pc") else "down"


def _fail(handler, row, why, doc, front_url):
    if doc:
        showroute.send_fail_page(handler, row, why, front_url)
    else:
        showroute.send_error(handler, front_url, 502,
                             showroute.why_text(row, why, tlsserve.relay_guest(handler)) if row.get("pc") else "미리보기 서버에 닿지 못했다")
    return 502


_COOKIE_PATH_RE = re.compile(r"(;\s*path\s*=\s*)([^;]*)", re.I)


def _cookie_path(set_cookie, front_path):
    """스크립트 쿠키의 `Path` 가 앞부분(`front_path`, `~` 의 `%7E` 꼴 포함) 아래면 윗 서버의 경로로 되돌린다 — 쪽이
    `location.pathname` 으로 경로를 지으면 앞부분을 달고 온다(실제 개발 슬롯의 ADMIN-TOKEN, 판 2 Task 11)."""
    def sub(m):
        val = m.group(2).strip()
        n = len(front_path)
        for k in range(n, n + 3 * front_path.count("~") + 1):   # 앞부분만 `%7E`→`~` 로 맞춘다 — 뒤(앱 경로)는 그대로
            head = val[:k]
            if head.replace("%7E", "~").replace("%7e", "~") == front_path and (len(val) == k or val[k] == "/"):
                return m.group(1) + (val[k:] or "/")
        return m.group(0)
    return _COOKIE_PATH_RE.sub(sub, set_cookie)


def _state(handler, v, length, front_url, front_path):
    """`POST __show/state` — 문서가 바꾼 저장소 키·스크립트 쿠키를 자리에 합친다 → 204. 꼴이 틀리면 400.

    본문은 `{"local": {"set": {키: 값}, "del": [키]}, "session": {…}, "cookies": [Set-Cookie 꼴]}`(칸마다 없어도 된다).
    통째로 바꾸지 않고 키마다 넣고 지운다 — 낡은 탭이 다른 탭이 방금 넣은 키(토큰)를 지우지 않게. 합친 저장소 한 칸이
    `STATE_MAX` 를 넘으면 넣지 않고 413. 손님 자리는 열쇠 수(`GUEST_STATE_KEYS_MAX`)도 잰다 — 글자만 세면 한 글자 열쇠 백만 개로
    자리 하나가 200 MB 가까이 쥔다."""
    if length > STATE_MAX:
        showroute.send_error(handler, front_url, 413, "상태가 너무 크다")
        return 413
    raw = handler.rfile.read(length) if length else b""
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        obj = None

    def delta(x):
        if x is None:
            return True
        return (isinstance(x, dict) and set(x) <= {"set", "del"}
                and isinstance(x.get("set", {}), dict)
                and all(isinstance(a, str) and isinstance(b, str) for a, b in x.get("set", {}).items())
                and isinstance(x.get("del", []), list) and all(isinstance(a, str) for a in x.get("del", [])))

    ok = (isinstance(obj, dict) and len(raw) == length and delta(obj.get("local")) and delta(obj.get("session"))
          and isinstance(obj.get("cookies", []), list) and all(isinstance(c, str) for c in obj.get("cookies", [])))
    if not ok:
        showroute.send_error(handler, front_url, 400, "상태 꼴이 아니다")
        return 400

    def merged(cur, d):
        out = dict(cur)
        for key in (d or {}).get("del", []):
            out.pop(key, None)
        out.update((d or {}).get("set", {}))
        return out

    with _views_lock:
        local, session = merged(v.local, obj.get("local")), merged(v.session, obj.get("session"))
        if (max(sum(len(a) + len(b) for a, b in area.items()) for area in (local, session)) > STATE_MAX
                or (v.guest and max(len(local), len(session)) > GUEST_STATE_KEYS_MAX)):
            too_big = True
        else:
            too_big = False
            v.local, v.session = local, session
    if too_big:
        showroute.send_error(handler, front_url, 413, "저장소가 너무 크다")
        return 413
    now = time.time()
    for c in obj.get("cookies", [])[:JAR_MAX]:
        v.jar.store(_cookie_path(c, front_path), "/", now, script=True)
    handler._send_bytes(204, b"", "text/plain; charset=utf-8",
                        showroute.base_headers(front_url) + _NOSNIFF + _NO_STORE, show=True)
    return 204


def _req_headers(handler, netloc, cookie, body_len, method, doc):
    listed = {t.strip().lower() for t in (handler.headers.get("Connection") or "").split(",")}
    out = [("Host", netloc), ("Accept-Encoding", "identity")]
    for k, v in handler.headers.items():
        lk = k.lower()
        if lk == _SHOW_AUTH and lk not in listed:
            out.append(("Authorization", v))
            continue
        if (lk in _REQ_DROP or lk in listed or lk.startswith(("x-watchdog-", "sec-fetch-"))
                or (doc and lk in _REQ_DROP_DOC)):
            continue
        out.append((k, v))
    if cookie:
        out.append(("Cookie", cookie))
    if body_len or method in ("POST", "PUT", "PATCH"):
        out.append(("Content-Length", str(body_len)))
    return out


class _PinnedHTTPS(http.client.HTTPSConnection):
    """IP 글자로 잇되 TLS 의 SNI 는 등록한 이름으로 — 잰 주소에만 닿는다(검증 없는 문맥: 이 머신의 서버다)."""

    def __init__(self, ip, port, sni, **kw):
        super().__init__(ip, port, **kw)
        self._sni = sni

    def connect(self):
        http.client.HTTPConnection.connect(self)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self._sni)


class _Carried(http.client.HTTPConnection):
    """다른 PC 의 포트 — 창구의 이음 위에서 말한다. https 도 그 이음에 그대로 흐르니 TLS 는 여기서 건다."""

    def __init__(self, row, host, port, ctx):
        super().__init__(host, port, timeout=CONNECT_SEC)
        self._row, self._ctx = row, ctx

    def connect(self):
        import farside
        self.sock = farside.stream(self._row["pc"], "show", {"key": self._row["key"], "port": self.port})
        self.sock.settimeout(self.timeout)
        if self._ctx is not None:
            self.sock = self._ctx.wrap_socket(self.sock, server_hostname=self.host)


def _loose_tls():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE               # 등록한 PC 의 서버다 — 사설 인증서도 받는다
    return ctx


def _connect(row):
    """등록 대상 → (연결, Host 머리 값) 또는 (None, …). 이름을 **여기서 한 번** 풀어 모든 주소가 이 머신인지 재고
    (`showreg.local_addrs`) 잰 IP 로 직접 잇는다 — `check_live` 뒤에 이름이 바뀌어도(DNS 재바인딩) 바깥으로 가지 않는다."""
    p = urllib.parse.urlsplit(row.get("target") or "")
    if row.get("pc"):
        return _Carried(row, p.hostname, p.port, _loose_tls() if p.scheme == "https" else None), p.netloc
    addrs = showreg.local_addrs(p.hostname) if p.hostname else []
    if not addrs:
        return None, p.netloc
    if p.scheme == "https":
        conn = _PinnedHTTPS(addrs[0], p.port, p.hostname, timeout=CONNECT_SEC, context=_loose_tls())
    else:
        conn = http.client.HTTPConnection(addrs[0], p.port, timeout=CONNECT_SEC)
    return conn, p.netloc


class _Stream:
    """윗 몸을 받는 대로 내는 묶음 — 끊기거나 `STREAM_IDLE_SEC` 동안 조용하면 끝낸다. `close()` 는 한 번도 읽지 않았어도
    윗 응답과 연결을 닫는다(시작 안 한 생성기의 `close()` 는 `finally` 를 돌지 않는다)."""

    def __init__(self, resp, conn, first=b""):
        self._resp, self._conn, self._first = resp, conn, first

    def __iter__(self):
        try:
            if self._first:
                yield self._first
            while True:
                chunk = self._resp.read1(_CHUNK)
                if not chunk:
                    return
                yield chunk
        except (OSError, http.client.HTTPException):
            return
        finally:
            self.close()

    def close(self):
        self._resp.close()
        self._conn.close()


def _base_type(ctype):
    return (ctype or "").split(";", 1)[0].strip().lower()


_guest_slots = threading.BoundedSemaphore(GUEST_UPSTREAMS_MAX)


def _hang_up_with_guest(conn, sock, done, gone=0):
    """손님이 떠나면(중계가 소켓쌍을 양쪽 다 닫는다 — `relay_client._Stream.abort`) 윗 연결 `sock` 을 끊어 막힌 읽기를 깨운다. `done`
    까지 돈다. 쓰기 쪽만 닫힌 것은 요청을 다 보낸 산 손님이라 `POLLHUP` 만 본다. 사내의 기기(TCP)는 떠나도 저쪽 반만 닫혀 `gone` 에 `POLLRDHUP`
    를 준다."""
    while not done.wait(GONE_POLL_SEC):
        try:
            poller = select.poll()
            poller.register(conn.fileno(), gone)           # 0 — 끊김(HUP)과 오류만
            if not poller.poll(0):
                continue
        except (OSError, ValueError):
            pass                                           # 이미 닫힌 소켓 — 떠난 것이다
        try:
            socket.socket.shutdown(sock, socket.SHUT_RDWR)  # `SSLSocket.shutdown` 은 읽는 스레드가 쓰는 TLS 상태를 비운다
        except OSError:
            pass
        return


def forward(handler, row, method, sub, query, length):
    """표로 온 사외 요청 하나를(다른 PC 의 포트면 사내의 읽기도) 등록한 서버에 묻고 답한다 → 낸 상태 코드(설계 4.6, 판 2 계획 Task 5)."""
    key = row["key"]
    front_url = showroute.front(handler, key)
    seat, ticket, far = tlsserve.relay_viewer(handler), config.request_ticket(), bool(row.get("pc"))
    if far and method == "GET" and not config.request_is_relay():
        # 권한이 아니라 앱의 쿠키를 기기마다 따로 담는 자리의 이름이다(사내의 읽기는 누구나 된다). `relay_viewer` 의 꼴이 아니라 사외의 자리와 안 섞인다
        seat = f"@{handler.client_address[0]}"
    if not seat:
        showroute.send_error(handler, front_url, 404, "없는 주소다")
        return 404
    app_front = (f"/~{ticket}" if ticket else "") + f"/show/{key}"
    guest = tlsserve.relay_guest(handler)
    v = view(key, seat, time.time(), guest)
    if sub == showroute.STATE_SUB and method == "POST":
        return _state(handler, v, length, front_url, config.base_path() + app_front)
    if sub.startswith(OTHER_SUB):
        return _fail(handler, row, "other", showroute.is_document(handler), front_url)
    if sub.startswith(_PREFIX_STATE):
        showroute.send_error(handler, front_url, 404, "없는 주소다")
        return 404
    real = method
    if method == "POST":
        want = (handler.headers.get("X-Show-Method") or "").strip().upper()
        if want:
            if want not in TUNNEL:
                showroute.send_error(handler, front_url, 400, "되돌릴 수 없는 메서드다")
                return 400
            real = want
        v.wrote = True
    doc = showroute.is_document(handler)
    why = showreg.check_live_cached(row)
    if why:
        return _fail(handler, row, why, doc, front_url)
    body = handler.rfile.read(length) if length else b""
    if len(body) != length:
        showroute.send_error(handler, front_url, 400, "본문이 끊겼다")
        return 400
    if not guest and not far:
        return _ask(handler, row, v, real, sub, query, body, doc, front_url, app_front)
    # 떠난 손님의 조용한 SSE 는 서버의 손님 자리(12)가 먼저 비어, 여기서 안 세면 콘솔 스레드와 윗 연결이 끝없이 쌓인다.
    # 다른 PC 의 포트는 그 PC 가 함께 흘리는 자리도 정해져 있어 주인이 떠난 것도 본다
    if guest and not _guest_slots.acquire(blocking=False):
        showroute.send_error(handler, front_url, 503, "보는 사람이 많다 — 잠시 뒤 다시 연다")
        return 503
    done = threading.Event()
    try:
        return _ask(handler, row, v, real, sub, query, body, doc, front_url, app_front, done)
    finally:
        done.set()
        if guest:
            _guest_slots.release()


def _ask(handler, row, v, real, sub, query, body, doc, front_url, app_front, done=None):
    """윗 서버에 묻고 답을 끝까지 낸다 → 낸 상태 코드. 돌아오면 윗 연결은 닫혀 있다. `done`(손님과 다른 PC 의 포트만)은 부른 쪽이 끝났다고 켜는 표시다."""
    from farside import Trouble
    origin, guest, now = row.get("target") or "", v.guest, time.time()
    path = "/" + sub
    # 요청줄은 latin-1 로 풀려 온다 — 같은 바이트로 되돌려 아스키 밖만 퍼센트 꼴로(이미 퍼센트 꼴인 것은 그대로)
    target_path = urllib.parse.quote(path, safe=_PATH_SAFE, encoding="latin-1")
    if query:
        target_path += "?" + urllib.parse.quote(query, safe=_PATH_SAFE, encoding="latin-1")
    conn, netloc = _connect(row)
    if conn is None:
        return _fail(handler, row, "far", doc, front_url)
    try:
        conn.connect()
        sock = conn.sock
        if done is not None:
            threading.Thread(target=_hang_up_with_guest, args=(handler.connection, sock, done, 0 if config.request_is_relay() else select.POLLRDHUP),
                             daemon=True).start()
        sock.settimeout(HEAD_SEC)
        conn.putrequest(real, target_path, skip_host=True, skip_accept_encoding=True)
        for k, val in _req_headers(handler, netloc, v.jar.header(path, now), len(body), real, doc):
            conn.putheader(k, val)
        conn.endheaders(body or None)
        resp = conn.getresponse()
        sock.settimeout(STREAM_IDLE_SEC)
    except Trouble as e:
        conn.close()
        return _fail(handler, row, showreg.far_why(e), doc, front_url)
    except (OSError, http.client.HTTPException, ValueError):
        conn.close()
        return _fail(handler, row, _cut_why(row), doc, front_url)
    front_path = config.base_path() + app_front
    far = _Far(row, front_path, config.base_path(), guest) if row.get("pc") else None
    upstream = resp.getheaders()
    listed = {t.strip().lower() for t in (resp.getheader("Connection") or "").split(",")}
    now = time.time()
    out = []
    for k, val in upstream:
        lk = k.lower()
        if lk == "set-cookie":
            v.jar.store(val, path, now)         # 브라우저로 보내지 않는다 — 다른 보는 사람에게도 안 간다
            continue
        if lk in _RESP_DROP or lk in listed or lk.startswith("access-control-"):
            continue
        if lk == "location":
            val = _Far(row, app_front, "", guest).location(val, origin) if far else rewrite_location(val, origin, app_front)
        elif far and lk == "refresh":
            val = far.refresh(val, origin)
        out.append((k, val))
    out.extend(showroute.base_headers(front_url))
    status = resp.status
    btype = _base_type(resp.getheader("Content-Type"))
    enc = (resp.getheader("Content-Encoding") or "").strip()
    length_hdr = resp.getheader("Content-Length") or ""
    if real == "HEAD":
        handler._send_show_stream(status, out + [("Cache-Control", cache_header(upstream, guest))], _Stream(resp, conn))
        return status
    if btype == "text/event-stream":
        handler._send_show_stream(status, out + list(_NO_STORE), _Stream(resp, conn))
        return status
    if enc and enc.lower() != "identity":
        # `identity` 를 청했는데 압축해 왔다 — 바꾸지 않고 머리째 흘린다(머리를 떼면 몸이 깨진다)
        extra = [("Content-Encoding", enc)] + ([("Content-Length", length_hdr)] if length_hdr.isdigit() else [])
        handler._send_show_stream(status, out + extra + [("Cache-Control", cache_header(upstream, guest))], _Stream(resp, conn))
        return status
    html_doc = btype == "text/html" and doc
    if html_doc or btype == "text/css":
        try:
            data = resp.read(TEXT_MAX + 1)
        except (OSError, http.client.HTTPException):
            resp.close()
            conn.close()
            return _fail(handler, row, _cut_why(row), doc, front_url)
        cc = "no-store" if html_doc else cache_header(upstream, guest)
        if len(data) > TEXT_MAX:
            handler._send_show_stream(status, out + [("Cache-Control", cc)], _Stream(resp, conn, data))
            return status
        resp.close()
        conn.close()
        data = rewrite_html(data, front_path, origin) if html_doc else rewrite_css(data, front_path, origin)
        if far:
            data = far.body(data, html_doc)
        if html_doc:
            cfg = {"front": front_path, "origin": origin, "state": f"{front_path}/{showroute.STATE_SUB}",
                   "local": dict(v.local), "session": dict(v.session), "cookie": v.jar.script(path, now), **({"far": far.shim()} if far else {})}
            data = inject_shim(data, cfg)
        # `_send_bytes` 가 압축하면 `Vary` 를 단다 — 윗 `Vary` 와 두 줄이 되지 않게 뗀다
        heads = tuple((k, val) for k, val in out if k.lower() != "vary") + (("Cache-Control", cc),)
        handler._send_bytes(status, data, None, heads, show=True)
        return status
    extra = [("Content-Length", length_hdr)] if length_hdr.isdigit() else []
    handler._send_show_stream(status, out + extra + [("Cache-Control", cache_header(upstream, guest))], _Stream(resp, conn))
    return status
