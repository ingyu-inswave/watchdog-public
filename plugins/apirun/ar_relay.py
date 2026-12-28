"""상자 밖 중계(이슈 #20637, 설계서 5.3) — 세션 하나의 상자가 바깥으로 나가는 유일한 길이다.

상자 안의 모델은 이 유닉스 소켓에 아무 바이트나 보낼 수 있다. 그래서 받은 요청을 넘기지 않고, 읽어 낸 값으로 새 요청을 짓는다. 갈래는 둘이다.
- `POST /v1/chat/completions` → 이 세션에 허용한 모델의 곳(`ar_conf.resolve`). 키는 여기서만 붙인다.
- `ar_routes.TABLE` 에 있는 콘솔 끝점 → 이 관제소의 콘솔. 토큰과 세션 신원은 여기서만 붙인다.

지키는 것:
- 연결 하나에 요청 하나. 길이는 `Content-Length` 하나로만 받고, 같은 머리말이 두 번 오거나 `Transfer-Encoding` 이 오면 거절한다.
- 상자가 보낸 머리말 가운데 읽는 것은 `Content-Type`·`Content-Length`·`X-Watchdog-Src`(명령 이름만)뿐이고, 그대로 옮기는 것은 없다.
- 다른 주소로 넘기는 응답은 따라가지 않는다. 따라가면 키와 토큰이 그 주소로 간다. `Location`·`Set-Cookie` 는 상자에 주지 않는다(새 이슈만 그 주소에서 번호를
  뽑아 `added=<번호>` 로 적는다).
- 콘솔의 화면(HTML)은 옮기지 않는다. 폼마다 쓰기 토큰이 들어 있어, 명령이 읽는 사유 글만 뽑아 준다.
- 모델 응답의 본문은 기록하지 않는다. 장부(`ar_ledger`)에 남는 것은 숫자와 이름뿐이다. 추론 서버로 떠난 부름은 어떻게 끝나든 한 줄이다.

추론 서버에 닿는 손(`dial`·`post`·`unfit`·`call_row`)은 상자를 거치지 않는 짧은 부름(`ar_short`, 이슈 #20643)도 쓴다. 키를 붙이는 자리는
`post` 하나다."""
import copy
import datetime
import html
import html.parser
import http.client
import json
import os
import re
import select
import socket
import stat
import sys
import threading
import time
import urllib.parse

import ar_ledger
import ar_routes

MODEL_PATH = "/v1/chat/completions"
HEAD_MAX = 64 * 1024
HEADERS_MAX = 64
MODEL_BODY_MAX = 16 * 1024 * 1024
REPLY_MAX = 8 * 1024 * 1024         # 콘솔 응답 — 결정 목록이 가장 크다
ERROR_MAX = 64 * 1024               # 추론 서버의 오류 본문
TAIL_MAX = 1024 * 1024              # 쓴 토큰을 읽으려고 쥐는 끝자락
TOKENS_MAX = 10 ** 12               # 한 부름의 토큰이 이보다 크면 헛값이다 — 장부의 합이 넘치지 않게
LAND_SEC = 2                        # 닫을 때 도는 모델 부름이 장부에 줄을 맡기기를 기다리는 시간
CONN_MAX = 24                       # 한 세션의 동시 요청 — 하위 일꾼이 저마다 모델을 부른다
HOLD_MAX = 64 * 1024 * 1024         # 한꺼번에 쥐는 요청 본문의 합 — 상자가 감독 프로세스의 메모리를 채우지 못하게
READ_SEC = 60                       # 요청 하나를 다 받는 시한(조금씩 흘리는 요청이 자리를 쥐지 못하게)
CONNECT_SEC = 20
MODEL_IDLE_SEC = 600                # 긴 생각을 하는 모델은 첫 글자가 늦다

# 상자가 정할 수 있는 요청 칸. 추론 서버에는 다른 모델로 넘기거나(`models`) 서버가 웹을 읽는(`plugins`) 칸이 있어 허용 목록으로 둔다 —
# 곳마다 더 필요한 칸은 사이트 설정의 `extra` 가 준다
BOX_FIELDS = frozenset({"messages", "tools", "tool_choice", "parallel_tool_calls", "stream", "stream_options", "temperature",
                        "top_p", "top_k", "min_p", "max_tokens", "max_completion_tokens", "stop", "seed", "presence_penalty",
                        "frequency_penalty", "repetition_penalty", "response_format", "logit_bias"})

_NAME = re.compile(rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_LINE = re.compile(rb"(GET|POST) (/[!-~]*) HTTP/1\.([01])")


class Refuse(Exception):
    """상자에 돌려줄 거절 — (코드, 까닭)."""
    def __init__(self, code, why):
        super().__init__(why)
        self.code, self.why = code, why


class _Gone(Exception):
    """상자 쪽이 먼저 끊었다 — 돌려줄 곳이 없다."""


# ── 요청 읽기 ────────────────────────────────────────────────────────────

def _recv(sock, until):
    left = until - time.monotonic()
    if left <= 0:
        raise Refuse(408, "요청을 다 받지 못했다")
    sock.settimeout(left)
    try:
        return sock.recv(65536)
    except TimeoutError:
        raise Refuse(408, "요청을 다 받지 못했다") from None
    except OSError as e:
        raise _Gone from e


def read_head(sock, until):
    """(메서드, 주소, 머리말 [(소문자 이름, 값)], HTTP 부판, 남은 바이트)."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        if len(buf) > HEAD_MAX:
            raise Refuse(431, "머리말이 너무 길다")
        got = _recv(sock, until)
        if not got:
            raise _Gone
        buf += got
    head, _, rest = buf.partition(b"\r\n\r\n")
    if len(head) > HEAD_MAX:
        raise Refuse(431, "머리말이 너무 길다")
    lines = head.split(b"\r\n")
    m = _LINE.fullmatch(lines[0])
    if not m:
        raise Refuse(400, "요청 줄의 꼴이 아니다(GET 이나 POST 만 받는다)")
    if len(lines) - 1 > HEADERS_MAX:
        raise Refuse(431, "머리말이 너무 많다")
    headers = {}
    for ln in lines[1:]:
        name, colon, value = ln.partition(b":")
        if not colon or not _NAME.fullmatch(name) or re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", value):
            raise Refuse(400, "머리말의 꼴이 아니다")
        key = name.decode("ascii").lower()
        if key in headers:
            raise Refuse(400, f"머리말 {key} 이 두 번 왔다")
        headers[key] = value.decode("latin-1").strip(" \t")
    return m[1].decode(), m[2].decode(), headers, int(m[3]), rest


def body_length(method, headers):
    """받을 본문의 길이. 길이를 속일 수 있는 꼴은 모두 거절한다."""
    if "transfer-encoding" in headers or "upgrade" in headers or "expect" in headers:
        raise Refuse(400, "본문은 Content-Length 로만 받는다")
    raw = headers.get("content-length", "0")
    if not re.fullmatch(r"[0-9]{1,9}", raw):
        raise Refuse(400, "Content-Length 가 숫자가 아니다")
    if method == "GET" and int(raw):
        raise Refuse(400, "GET 은 본문을 받지 않는다")
    return int(raw)


def read_body(sock, length, rest, until):
    if len(rest) > length:
        raise Refuse(400, "본문 뒤에 다른 바이트가 있다 — 연결 하나에 요청 하나다")
    parts, have = [rest], len(rest)
    while have < length:
        got = _recv(sock, until)
        if not got:
            raise Refuse(400, "본문이 끊겼다")
        have += len(got)
        if have > length:
            raise Refuse(400, "본문 뒤에 다른 바이트가 있다 — 연결 하나에 요청 하나다")
        parts.append(got)
    return b"".join(parts)


# ── 비밀 지우기와 화면에서 글 뽑기 ───────────────────────────────────────

def _forms(secret):
    """비밀값이 응답에 설 수 있는 꼴 — 그대로, JSON·HTML·주소로 싼 것. 긴 것부터 지운다."""
    if not secret:
        return ()
    got = {secret, json.dumps(secret)[1:-1], json.dumps(secret)[1:-1].replace("/", "\\/"), html.escape(secret),
           urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret)}
    return tuple(sorted((g.encode("utf-8") for g in got), key=len, reverse=True))


def scrub(data, secret):
    for form in _forms(secret):
        data = data.replace(form, b"***")
    return data


class Scrubber:
    """흘리는 응답에서 비밀값을 지운다. 조각의 끝이 비밀값의 앞머리일 때만 그만큼 쥐고 있어, 평소에는 받는 대로 흐른다."""

    def __init__(self, secret):
        self.secret, self.forms, self.held = secret, _forms(secret), b""

    def feed(self, data):
        data = scrub(self.held + data, self.secret)
        keep = 0
        for form in self.forms:
            for n in range(min(len(form) - 1, len(data)), keep, -1):
                if data.endswith(form[:n]):
                    keep = n
                    break
        self.held = data[len(data) - keep:] if keep else b""
        return data[:len(data) - keep] if keep else data

    def rest(self):
        out, self.held = self.held, b""
        return out


class _Reason(html.parser.HTMLParser):
    """콘솔 화면 → 명령이 읽는 사유 글만. 속성은 하나도 옮기지 않는다(폼의 숨은 칸에 쓰기 토큰이 있다)."""
    WANT = {"alert": "alert", "why": "why", "card-title": "card-title", "empty": "empty"}
    VOID = frozenset({"br", "img", "input", "hr", "meta", "link", "wbr", "source", "path", "circle", "rect"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.out, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        cls = (dict(attrs).get("class") or "").split()
        kind = next((self.WANT[c] for c in cls if c in self.WANT), "")
        # 아이콘은 글자로 된 이름이라 사유 글에 섞인다
        drop = tag in ("script", "style", "form", "button", "a", "select", "textarea", "svg") or "msr" in cls
        self.stack.append((tag, kind, drop))
        self.skip += drop
        if kind and not self.skip:
            self.out.append((kind, []))

    def handle_endtag(self, tag):
        if not any(t == tag for t, _k, _d in self.stack):
            return
        while self.stack:
            t, _kind, drop = self.stack.pop()
            self.skip -= drop
            if t == tag:
                return

    def handle_data(self, data):
        if self.skip:
            return
        kind = next((k for _t, k, _d in reversed(self.stack) if k), "")
        if not kind:
            return
        part = next((p for k, p in reversed(self.out) if k == kind), None)
        if part is not None:
            part.append(("b" if self.stack[-1][0] == "b" else "", data))


def reason_html(page):
    """화면 HTML → 경고 상자, 카드 제목, 빈 자리 글만 남긴 작은 HTML. 꼴은 `bin/issue-launch` 의 `page_reason` 이 읽는 것이다."""
    p = _Reason()
    try:
        p.feed(page)
        p.close()
    except Exception:  # noqa: BLE001 — 못 읽은 화면은 통째로 버린다
        p.out = []

    def text(parts, bold=None):
        return html.escape(" ".join("".join(d for b, d in parts if bold is None or bool(b) is bold).split()))[:1000]
    out, i = [], 0
    while i < len(p.out) and len(out) < 12:
        kind, parts = p.out[i]
        i += 1
        if kind == "alert":
            why = ""
            if i < len(p.out) and p.out[i][0] == "why":
                why = f'<div class="why">{text(p.out[i][1])}</div>'
                i += 1
            out.append(f'<div class="alert"><b>{text(parts, True)}</b>{text(parts, False)}{why}</div>')
        elif kind == "card-title":
            out.append(f'<span class="card-title">{text(parts)}</span>')
        elif kind == "empty":
            out.append(f'<p class="empty">{text(parts)}</p>')
    return "\n".join(out) or '<p class="empty">관제소가 화면으로 답했다. 상자에는 화면을 옮기지 않는다</p>'


# ── 모델 요청 짓기 ───────────────────────────────────────────────────────

def _outside(v):
    """글이 아닌 자리의 값이 바깥 주소를 가리키나 — 추론 서버가 그 주소를 읽으면 상자가 바깥으로 말을 건넨 것이 된다."""
    if isinstance(v, str):
        return bool(re.match(r"\s*(?!data:)[A-Za-z][A-Za-z0-9+.\-]*:", v)) or v.lstrip().startswith("//")
    if isinstance(v, dict):
        return any(_outside(x) for x in v.values())
    return isinstance(v, list) and any(_outside(x) for x in v)


def model_body(raw, *, model_name, model, extra, effort, efforts=None):
    """상자가 보낸 본문 → 추론 서버에 보낼 본문. 뒤에 얹은 것이 이긴다: 상자의 칸, 세션의 effort, 곳의 `extra`, 모델 id."""
    try:
        r = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Refuse(400, "본문이 JSON 이 아니다") from None
    if not isinstance(r, dict):
        raise Refuse(400, "본문이 JSON 객체가 아니다")
    if r.get("model") != model_name:
        raise Refuse(403, f"이 세션에 허용한 모델은 {model_name} 하나다")
    msgs, tools = r.get("messages"), r.get("tools")
    if not isinstance(msgs, list) or not all(isinstance(m, dict) for m in msgs):
        raise Refuse(400, "messages 가 목록이 아니다")
    if tools is not None and not (isinstance(tools, list) and all(isinstance(t, dict) and t.get("type") == "function"
                                                                  for t in tools)):
        raise Refuse(403, "추론 서버가 대신 도는 도구는 쓸 수 없다 — function 도구만 넘긴다")
    for m in msgs:
        for part in m["content"] if isinstance(m.get("content"), list) else ():
            if not isinstance(part, dict) or (part.get("type") != "text"
                                              and _outside({k: v for k, v in part.items() if k != "type"})):
                raise Refuse(403, "그림과 파일은 본문에 담은 것(data:)만 넘긴다")
    out = {k: v for k, v in r.items() if k in BOX_FIELDS}
    if effort and effort != "-" and efforts is not None:        # None 은 안 적음, 빈 것은 안 받음
        import driver
        effort = driver.step_down(effort, efforts)              # 띄운 뒤 곳의 목록이 좁아진 세션을 이어도 낮춰 싣는다
    if effort and effort != "-":
        out["reasoning_effort"] = effort
    out.update(copy.deepcopy(dict(extra or {})))
    out["model"] = model
    try:
        return json.dumps(out).encode("ascii")
    except (ValueError, RecursionError):
        raise Refuse(400, "본문을 다시 쓰지 못했다") from None


class Usage:
    """흘러가는 응답에서 쓴 토큰과 청구액(`usage.cost`)만 읽는다. 여러 번 오면 마지막 것이다. 스트리밍은 줄마다, 아니면 다 받은 본문에서."""

    def __init__(self, sse):
        self.sse, self.buf, self.got = sse, b"", {}

    def feed(self, data):
        self.buf += data
        if self.sse:
            *lines, self.buf = self.buf.split(b"\n")
            for ln in lines:
                if ln.startswith(b"data:") and b'"usage"' in ln:
                    self._read(ln[5:])
        self.buf = self.buf[-TAIL_MAX:]

    def end(self):
        if not self.sse:
            self._read(self.buf)
        return self.got

    def _read(self, raw):
        try:
            u = json.loads(raw)["usage"]
            cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
            costs = u.get("cost_details")
            self.got = {"in": _num(u.get("prompt_tokens")), "cached": _num(cached), "out": _num(u.get("completion_tokens")),
                        "cost": u.get("cost"), "byok": u.get("is_byok") is True,       # 값으로 칠 수 있는지는 `ar_ledger.price` 가 본다
                        "upstream": costs.get("upstream_inference_cost") if isinstance(costs, dict) else None}
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < TOKENS_MAX else None


def _gen(v, key):
    """곳이 준 호출 번호(`X-Generation-Id`). 남의 글이라 인쇄할 수 있는 ASCII 200자까지만 받고, 키가 든 것은 버린다."""
    if not v or len(v) > 200 or not all(" " <= c <= "~" for c in v) or (key and key in v):
        return ""
    return v


# ── 추론 서버에 닿기(짧은 부름도 쓴다) ───────────────────────────────────

def now_utc():
    """장부의 `at`."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dial(place):
    """그 곳으로 이은 연결. 못 이으면 던지고 소켓을 남기지 않는다."""
    import ssl
    base = place.base_url
    up = _connection(base, CONNECT_SEC, ssl.create_default_context() if base.lower().startswith("https:") else None)
    try:
        up.connect()
    except BaseException:
        up.close()
        raise
    return up


def post(up, place, body, accept="application/json"):
    """`dial` 한 연결로 대화 요청 하나를 보내고 응답의 머리까지 받는다. 키는 여기서만 붙는다."""
    h = {"Content-Type": "application/json", "Accept": accept, "Accept-Encoding": "identity",
         "User-Agent": "watchdog-apirun", "Connection": "close"}
    if place.key:
        h["Authorization"] = "Bearer " + place.key
    up.request("POST", urllib.parse.urlsplit(place.base_url.rstrip("/")).path + "/chat/completions", body, h)
    return up.getresponse()


def unfit(a):
    """이 응답의 본문을 읽지 않는 까닭, 없으면 빈 글."""
    if 300 <= a.status < 400:
        return "추론 서버가 다른 주소로 넘겼다. 키가 새지 않게 따라가지 않는다"
    if (a.getheader("Content-Encoding") or "identity").lower() != "identity":
        return "추론 서버가 압축한 답을 보냈다"
    return ""


def call_row(place, model_name, *, sid, at, code, sec, use, end, gen):
    """장부의 한 줄. 금액은 지금의 단가로 정해 적는다."""
    usd, src, why = ar_ledger.price(use, place.price, end)
    name, _, model = model_name.partition("/")
    return {"at": at, "sid": sid, "place": name, "model": model, "sec": round(sec, 2), "code": code,
            "tok_in": use.get("in"), "tok_cached": use.get("cached"), "tok_out": use.get("out"),
            "usd": usd, "src": src, "why": why, "gen": gen}


# ── 중계 ─────────────────────────────────────────────────────────────────

class Relay:
    """세션 하나의 중계. `start()` 는 소켓을 연 뒤 돌아오고, 받는 일은 스레드가 한다."""

    def __init__(self, sock_path, *, sid, model_name, effort="", console_base="", ledger=None):
        self.path, self.sid, self.id8 = os.path.abspath(sock_path), sid, sid[:8]
        self.model_name, self.effort, self.console_base, self.ledger = model_name, effort or "", console_base, ledger
        self._calls = 0                     # 추론 서버로 떠나 아직 장부에 안 맡긴 부름
        self._listen = self._thread = self._inode = None
        self._wake = ()
        self._live, self._held = set(), 0
        self._lock = threading.Lock()
        self._room = threading.BoundedSemaphore(CONN_MAX)
        self._bad = (0, "")                 # 잇달아 진 모델 부름 (번 수, 마지막 까닭)

    # ---- 켜고 끄기

    def start(self):
        # 유닉스 소켓 경로는 107바이트가 끝이다 — 폴더를 연 손잡이를 거쳐 짧게 묶는다
        d = os.open(os.path.dirname(self.path), os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            at = f"/proc/self/fd/{d}/{os.path.basename(self.path)}"
            try:
                if stat.S_ISSOCK(os.lstat(at).st_mode):
                    os.unlink(at)               # 지난 감독이 남긴 것
            except FileNotFoundError:
                pass
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.bind(at)
                os.chmod(at, 0o600)
                self._inode = os.lstat(at).st_ino
                s.listen(64)
            except OSError:
                s.close()
                raise
        finally:
            os.close(d)
        self._listen, self._wake = s, socket.socketpair()
        self._thread = threading.Thread(target=self._accept, name=f"apirun-relay-{self.id8}", daemon=True)
        self._thread.start()
        return self

    def close(self):
        """받기를 멈추고 도는 요청을 끊는다. 끊긴 모델 부름이 장부에 줄을 맡길 때까지 `LAND_SEC` 만큼 기다린다. 다 적혔는지는
        `Ledger.last` 로 본다. 여러 번 불러도 된다."""
        if self._listen is None:
            return
        self._wake[1].send(b"x")
        self._thread.join(5)
        for s in (self._listen, *self._wake):
            s.close()
        self._listen = None
        with self._lock:
            live = list(self._live)
        for s in live:
            _shut(s)
        until = time.monotonic() + LAND_SEC
        while self._calls and time.monotonic() < until:
            time.sleep(0.01)
        try:
            if os.lstat(self.path).st_ino == self._inode:
                os.unlink(self.path)
        except OSError:
            pass

    def _accept(self):
        while True:
            ready, _, _ = select.select([self._listen, self._wake[0]], [], [])
            if self._wake[0] in ready:
                return
            try:
                conn, _ = self._listen.accept()
            except OSError:
                time.sleep(0.05)                # 파일 손잡이가 바닥난 때 같은 잠깐의 실패
                continue
            if not self._room.acquire(blocking=False):
                try:
                    conn.settimeout(1)
                    _send(conn, 503, "이 세션의 요청이 너무 많이 겹쳤다")
                except OSError:
                    pass
                conn.close()
                continue
            with self._lock:
                self._live.add(conn)
            try:
                threading.Thread(target=self._one, args=(conn,), daemon=True).start()
            except RuntimeError:
                self._drop(conn)

    def _drop(self, conn):
        with self._lock:
            self._live.discard(conn)
        conn.close()
        self._room.release()

    def _one(self, conn):
        try:
            try:
                self._serve(conn)
            except Refuse as e:
                _send(conn, e.code, e.why)
                _linger(conn)
        except (_Gone, OSError):
            pass
        except Exception as e:  # noqa: BLE001 — 까닭은 감독의 로그에만 남긴다(경로나 값이 섞일 수 있다)
            print(f"[apirun] 중계 오류({self.id8}): {type(e).__name__}", file=sys.stderr, flush=True)
            try:
                _send(conn, 500, "중계가 이 요청을 처리하지 못했다")
            except OSError:
                pass
        finally:
            self._drop(conn)

    def _serve(self, conn):
        until = time.monotonic() + READ_SEC
        method, raw_path, headers, minor, rest = read_head(conn, until)
        length = body_length(method, headers)
        is_model = raw_path.partition("?")[0].startswith("/v1/")
        if is_model and (method, raw_path) != ("POST", MODEL_PATH):
            raise Refuse(404, f"모델은 POST {MODEL_PATH} 로만 부른다")
        limit = MODEL_BODY_MAX if is_model else ar_routes.target(method, raw_path)
        if length > limit and limit:
            raise Refuse(413, f"본문이 상한({limit // 1024}KB)을 넘는다")
        if length > limit:                      # 받지 않는 주소다 — 읽지 않고 까닭만 말한다
            self._judge(method, raw_path, headers, b"")
            raise Refuse(403, "이 주소는 본문을 받지 않는다")
        with self._lock:
            if self._held + length > HOLD_MAX:
                raise Refuse(503, "이 세션이 한꺼번에 보내는 본문이 너무 크다")
            self._held += length
        try:
            body = read_body(conn, length, rest, until)
            conn.settimeout(READ_SEC)
            if is_model:
                self._model(conn, body, minor)
            else:
                self._console(method, raw_path, headers, body, conn)
        finally:
            with self._lock:
                self._held -= length

    # ---- 콘솔 쪽

    def _issues(self, conn):
        """이 세션에 묶인 이슈 — 요청마다 다시 읽는다(사람이 도중에 떼거나 붙인다). 커밋 제목으로 우연히 붙은 것은 세지 않는다."""
        import sessguard
        import tracker
        return frozenset(r["issue_id"] for r in tracker.issues_of_session(conn, self.id8)
                         if r["origin"] in sessguard.BOUND_ORIGINS and (r["claude_sid"] or self.sid) == self.sid)

    @staticmethod
    def _decision_issue(conn, did):
        """결정 → 그 이슈. 사람만 답하는 카드(발사 저장소, 설계·머지 승인, 팀으로 올리기)는 없는 결정으로 친다."""
        import decisions
        import repos
        import tracker
        row = tracker.get_decision(conn, did)
        if row is None:
            return None
        title = (row["title"] or "").strip()
        human = title == repos.ASK_TITLE or decisions.is_promote_ask(row) or title.startswith(
            tuple(v[0] for v in decisions.APPROVE_CARDS.values()))
        return None if human else row["issue_id"]

    @staticmethod
    def _launches_api():
        import driver
        return driver.pick() == driver.API

    def _judge(self, method, raw_path, headers, body):
        """넘길 요청(`ar_routes.Call`). 넘기지 않으면 `Refuse` 다."""
        import auth
        import sqlite3
        try:
            db = auth.light_connect()
            try:
                verdict, call = ar_routes.plan(method, raw_path, headers, body, id8=self.id8, issues=self._issues(db),
                                               decision_issue=lambda did: self._decision_issue(db, did),
                                               launches_api=self._launches_api)
            finally:
                db.close()
        except sqlite3.Error:
            raise Refuse(503, "관제소의 기록을 읽지 못해 넘기지 않았다") from None
        if not verdict.ok:
            raise Refuse(403, verdict.why)
        return call

    def _console(self, method, raw_path, headers, body, conn):
        import config
        import driver
        call = self._judge(method, raw_path, headers, body)
        token = config.cli_token()[0]
        if not token:
            raise Refuse(503, "관제소 토큰이 없어 넘기지 못한다")
        base = self.console_base or config.OPS_SVC_BASE
        src = headers.get("x-watchdog-src", "")
        name = src[4:] if src.startswith("cli:") and src[4:] in ar_routes.CLI_NAMES else ar_routes.SRC_BOX
        h = {"X-Watchdog-Token": token, "X-Watchdog-Src": f"cli:{name}", "X-Watchdog-Session": self.id8,
             "User-Agent": "watchdog-apirun", "Accept-Encoding": "identity", "Connection": "close"}
        if method == "POST":
            # 띄우는 끝점만이 아니다 — 로그, 결정, 판 원장도 나중에 뜨는 회차의 지시문이 된다. 콘솔이 이 요청 안의 발사를 API 로 묶고 그
            # 이슈에 표식을 단다(`driver.pin`)
            h[driver.REQUIRE_HEADER] = driver.API
        out = call.body
        if call.form:
            out += (b"&" if out else b"") + urllib.parse.urlencode({"token": token}).encode("ascii")
        if method == "POST":
            h["Content-Type"] = call.ctype or "application/octet-stream"
        up = None
        try:
            up = config.console_conn(base, call.timeout) or _connection(base, call.timeout, config.ssl_context(base))
            up.request(method, urllib.parse.urlsplit(config.console_url(base, call.path))._replace(scheme="", netloc="").geturl(),
                       out if method == "POST" else None, h)
            a = up.getresponse()
            data = a.read(REPLY_MAX + 1)
            code, ctype = a.status, (a.getheader("Content-Type") or "").split(";")[0].strip().lower()
            where = a.getheader("Location") or ""
        except (OSError, http.client.HTTPException, ValueError):
            raise Refuse(502, "관제소에 닿지 못했다 — 쓰기였다면 됐는지 먼저 확인한다") from None
        finally:
            if up is not None:
                up.close()
        if len(data) > REPLY_MAX:
            raise Refuse(502, "관제소의 답이 너무 크다")
        if 300 <= code < 400 and call.done302:
            code, data, ctype = 200, b"ok", "text/plain"
        if 300 <= code < 400 and call.added:
            made = re.search(r"[?&]added=([0-9]{1,12})(?![0-9])", where)
            if not made:
                raise Refuse(502, "관제소가 새 번호를 알려 주지 않았다 — 만들어졌는지 사람에게 확인한다")
            code, data, ctype = 200, f"added={made.group(1)}\n".encode(), "text/plain"
        if ctype == "text/html":
            data = reason_html(data.decode("utf-8", "replace")).encode("utf-8")
        elif ctype not in ("application/json", "text/plain"):
            ctype = "text/plain"
            data = data if not data else "관제소가 옮길 수 없는 형식으로 답했다".encode()
        import devdoor
        _send(conn, code, scrub(scrub(data, token), devdoor.page_token(token)), ctype)     # 화면에는 토큰에서 파생한 값이 실린다(이슈 #20757)

    # ---- 모델 쪽

    def _model(self, conn, raw, minor):
        import ar_conf
        try:
            place, model = ar_conf.resolve(self.model_name)
        except ar_conf.ConfError as e:
            self._count(503, str(e))
            return _error(conn, 503, f"이 모델을 지금 쓸 수 없다 — {e}")
        try:
            body = model_body(raw, model_name=self.model_name, model=model, extra=place.extra, effort=self.effort,
                              efforts=place.efforts_of(model))
        except Refuse as e:
            return _error(conn, e.code, e.why)
        del raw
        t0, code, why, ok = time.monotonic(), 502, "", False
        at, tap, gen = None, None, ""       # `at` 이 서면 추론 서버로 떠난 것이다. 그 뒤의 모든 끝이 장부 한 줄이다
        up = watch = None
        try:
            try:
                up = dial(place)
                watch = _Watch(conn, up.sock)   # 상자가 끊으면 추론 서버와의 연결도 끊는다 — 안 끊으면 답을 끝까지 만들어 값을 치른다
                up.sock.settimeout(MODEL_IDLE_SEC)
                at = now_utc()
                with self._lock:
                    self._calls += 1
                a = post(up, place, body, "application/json, text/event-stream")
            except (OSError, http.client.HTTPException, ValueError) as e:
                if watch is not None and watch.gone:
                    code = 499
                    return None
                why = f"추론 서버에 닿지 못했다({type(e).__name__})"
                return _error(conn, 502, why)
            code = a.status
            gen = _gen(a.getheader("X-Generation-Id"), place.key)
            if bad := unfit(a):
                code = 502
                return _error(conn, 502, bad)
            kind = (a.getheader("Content-Type") or "").split(";")[0].strip().lower()
            if code >= 400:
                data = scrub(a.read(ERROR_MAX), place.key)
                _send(conn, code, data, kind if kind in ("application/json", "text/plain") else "text/plain")
                return None
            tap = Usage(kind == "text/event-stream")        # 여기서 만든다 — 흘리다 던져도 읽은 청구액이 남는다
            self._stream(conn, a, kind, minor, place.key, watch, tap)
            ok = True
        except (OSError, http.client.HTTPException):
            code = 499 if watch is not None and watch.left() else 502
            raise _Gone from None               # 머리는 이미 나갔다. 끝 조각 없이 끊어 상자가 잘린 답인 줄 알게 한다
        finally:
            if watch is not None:
                watch.stop()
            if up is not None:
                up.close()
            self._count(code, why)
            if at is not None:
                end = "cut" if code == 499 else "" if ok else "fail"
                try:
                    self._record(place, at, code, time.monotonic() - t0, tap.end() if tap else {}, end, gen)
                finally:
                    with self._lock:
                        self._calls -= 1
                if self.ledger is not None:
                    self.ledger.flush()         # 맡긴 뒤다 — DB 가 잠겨 있어도 `close` 가 이것을 기다리지 않는다
        return None

    def _stream(self, conn, a, kind, minor, key, watch, tap):
        sse, clean = tap.sse, Scrubber(key)
        head = [("Content-Type", kind if sse or kind == "application/json" else "text/plain"), ("Cache-Control", "no-store")]
        if minor:
            head.append(("Transfer-Encoding", "chunked"))
        conn.settimeout(MODEL_IDLE_SEC)
        conn.sendall(_head(a.status, head))

        def put(data):
            if data:
                conn.sendall(b"%x\r\n%b\r\n" % (len(data), data) if minor else data)
        while data := a.read1(65536):           # 받는 대로 흘린다
            tap.feed(data)
            put(clean.feed(data))
        put(clean.rest())
        if watch.gone or (a.length or 0) > 0:
            raise http.client.IncompleteRead(b"")
        if minor:
            conn.sendall(b"0\r\n\r\n")

    def trouble(self):
        """모델 부름이 잇달아 지고 있나 → `(번 수, 까닭)`. 마지막 부름이 됐으면 `(0, "")` 이다. OpenCode 는 5xx 를 간격을 늘리며
        되풀이하고 그동안 아무 메시지도 내지 않아, 감독이 이것으로 까닭을 적는다."""
        return self._bad

    def _count(self, code, why):
        with self._lock:
            if code < 400:
                self._bad = (0, "")
            elif code != 499:                   # 499 는 상자가 스스로 끊은 것이다
                self._bad = (self._bad[0] + 1, why or f"추론 서버가 HTTP {code} 로 답했다")

    def _record(self, place, at, code, sec, use, end, gen):
        """장부에 한 줄을 맡긴다."""
        if self.ledger is not None:
            self.ledger.hold(call_row(place, self.model_name, sid=self.sid, at=at, code=code, sec=sec, use=use, end=end, gen=gen))


class _Watch:
    """상자 쪽 연결이 끊기는 것을 지켜보다 추론 서버 쪽을 끊는다. 요청 뒤에 온 바이트는 버린다."""

    def __init__(self, conn, up):
        self.conn, self.up, self.gone = conn, up, False
        self.wake = socket.socketpair()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            ready, _, _ = select.select([self.conn, self.wake[0]], [], [])
            if self.wake[0] in ready:
                return
            try:
                if self.conn.recv(65536, socket.MSG_DONTWAIT):
                    continue
            except BlockingIOError:
                continue
            except OSError:
                pass
            self.gone = True
            _shut(self.up)
            return

    def left(self):
        """상자가 떠났나. 쓰다 실패한 쪽이 지켜보는 스레드보다 먼저 알 수 있어 연결도 직접 본다."""
        try:
            # 시한이 걸린 소켓의 `recv` 는 `MSG_DONTWAIT` 여도 파이썬이 먼저 기다린다
            return self.gone or bool(select.select([self.conn], [], [], 0)[0]) and not self.conn.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            return True

    def stop(self):
        self.wake[1].send(b"x")
        self.thread.join(5)
        for s in self.wake:
            s.close()


def _shut(s):
    # TLS 연결이라도 밑의 소켓을 바로 끊는다 — 읽는 스레드가 막혀 있어도 돌아온다
    try:
        socket.socket.shutdown(s, socket.SHUT_RDWR)
    except OSError:
        pass


def _connection(base, timeout, ctx):
    """정해 둔 주소로의 연결. 환경의 프록시도 넘김도 따르지 않는다(`http.client` 는 둘 다 모른다)."""
    u = urllib.parse.urlsplit(base)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("주소가 아니다")
    if u.scheme == "https":
        return http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout, context=ctx)
    return http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)


def _head(code, pairs):
    why = http.client.responses.get(code, "Status")
    return ("".join([f"HTTP/1.1 {code} {why}\r\n", *(f"{k}: {v}\r\n" for k, v in pairs), "Connection: close\r\n\r\n"])).encode("ascii")


def _send(conn, code, data, ctype="text/plain"):
    data = data.encode("utf-8") if isinstance(data, str) else data
    if code in (204, 304):
        data = b""
    conn.sendall(_head(code, [("Content-Type", f"{ctype}; charset=utf-8"), ("Content-Length", str(len(data)))]) + data)


def _error(conn, code, why):
    """모델 쪽 거절 — OpenAI 꼴의 오류라야 OpenCode 가 까닭을 보인다."""
    _send(conn, code, json.dumps({"error": {"message": why, "type": "apirun_relay", "code": code}}, ensure_ascii=False),
          "application/json")


def _linger(conn):
    """거절을 보낸 뒤 남은 본문을 잠깐 읽어 버린다 — 안 읽고 닫으면 보내던 쪽이 까닭 대신 끊김을 본다."""
    try:
        conn.shutdown(socket.SHUT_WR)
        until = time.monotonic() + 2
        while (left := until - time.monotonic()) > 0:
            conn.settimeout(left)
            if not conn.recv(65536):
                return
    except OSError:
        pass
