"""상자 없는 짧은 부름(이슈 #20643) — 글을 한 번 주고 답 하나를 받는다. 이슈 분류와 요약이 구동기의 `short` 로 부른다. 계약은 `driver`
머리말이다.

도구가 없어 상자도 OpenCode 도 거치지 않는다. 추론 서버에 닿는 손과 본문의 허용 칸은 중계의 것이다(`ar_relay` 의 `model_body`·`dial`·`post`·
`unfit`·`call_row`).

지키는 것:
- 던지지 않는다. 장부에 적는 시간까지 `timeout` 안에 끝낸다. 한 번만 부르고 되풀이하지 않는다.
- `stop` 은 다음 부름도 똑같이 질 때다: 곳이나 키를 못 쓴다, 곳이 쉰다(`ar_rest`), 오늘 쓸 돈을 다 썼다(`ar_day`), 연결이 안 된다, 다른 주소로 넘긴다, `STOPS` 의 HTTP 코드. 나머지 실패는 그 부름의
  일이라 `error` 만 찬다.
- 남이 준 글은 다듬은 뒤에 키를 지운다. 다듬기 전에 지우면 글자 사이에 끼운 것이 빠지며 키가 다시 이어진다.
- 추론 서버로 떠난 부름은 어떻게 끝나든 장부 한 줄이고 `sid` 는 `ar_ledger.SHORT` + `what` 이다. 못 적어도 부름은 지지 않는다."""
import json
import sys
import threading
import time

import ar_conf
import ar_day
import ar_ledger
import ar_relay
import ar_rest
import driver

ANSWER_MAX = ar_relay.TAIL_MAX      # `Usage` 가 스트리밍 아닌 답에서 읽을 수 있는 크기다
BOOK_SEC = 2                        # 장부가 잠겼을 때 기다리는 시간. 짧은 시한에서는 그 10분의 1
QUOTE_MAX = 160
STOPS = {401: "키를 받아 주지 않았다", 402: "잔액이 모자란다", 404: "모델이나 주소가 없다", 429: "한도를 넘었거나 너무 자주 불렀다"}
# 403 은 `STOPS` 가 아니다. 글의 내용 때문에 그 한 건만 이렇게 거절하는 서버가 있어, 멈추면 분류가 회차마다 같은 이슈에서 선다
WORDS = {**STOPS, 403: "이 요청을 거절했다"}


def _connect():
    """장부를 여는 손. 배치 프로세스에서는 콘솔이 표를 아직 안 만들었을 수 있다."""
    import tracker
    ar_ledger.load_table()
    return tracker.connect()


_BOOK = ar_ledger.Ledger(_connect)      # 프로세스에 하나 — 못 적은 줄은 다음 부름이 다시 적는다


class _Call(threading.Thread):
    """연결에서 본문까지. 이름 찾기와 TLS 악수에는 전체 시한을 걸 길이 없어 스레드로 두고, 시한을 넘기면 부른 쪽이 `drop` 하고 떠난다."""

    def __init__(self, place, body):
        super().__init__(name="apirun-short", daemon=True)
        self.place, self.body = place, body
        self.lock, self.sock, self.dropped = threading.Lock(), None, False
        self.at = ""                    # 서면 추론 서버로 떠난 것이다
        self.code, self.gen, self.bad, self.data, self.lost = 0, "", "", b"", ""

    def run(self):
        up = None
        try:
            up = ar_relay.dial(self.place)
            with self.lock:
                if self.dropped:
                    return              # 부른 쪽은 이미 「못 닿았다」고 답했다. 이제 보내면 장부에 없는 부름이 된다
                self.sock, self.at = up.sock, ar_relay.now_utc()
            up.sock.settimeout(None)    # 시한은 `drop` 하나다 — 읽을 때마다의 시한은 조금씩 흘리는 서버를 못 막는다
            self._read(ar_relay.post(up, self.place, self.body))
        except Exception as e:  # noqa: BLE001 — 까닭은 갈래만 남긴다(예외 글에 주소나 머리말이 섞일 수 있다)
            self.lost = type(e).__name__
        finally:
            if up is not None:
                up.close()

    def _read(self, a):
        self.gen = ar_relay._gen(a.getheader("X-Generation-Id"), self.place.key)
        self.code = a.status            # 본문을 못 받아도 거절의 까닭은 남는다
        self.bad = ar_relay.unfit(a)
        if self.bad:
            return
        self.data = a.read((ar_relay.ERROR_MAX if a.status >= 400 else ANSWER_MAX) + 1)
        if a.length and len(self.data) <= ANSWER_MAX:
            raise ConnectionError       # `read(n)` 은 덜 받은 것을 말해 주지 않는다

    def drop(self):
        with self.lock:
            self.dropped = True
        if self.sock is not None:
            ar_relay._shut(self.sock)


def _clean(text, key):
    return ar_relay.scrub(text.encode("utf-8", "replace"), key).decode("utf-8", "replace")


def _quote(v, key):
    """서버가 준 까닭에서 화면에 옮길 짧은 글, 없으면 빈 글. `v` 는 본문(bytes)이거나 이미 읽은 오류 값이다."""
    if isinstance(v, bytes):
        text = v.decode("utf-8", "replace")
        try:
            v = json.loads(text)
        except (ValueError, RecursionError):
            v = "" if text.lstrip().startswith("<") else text       # 프록시의 오류 화면(HTML)은 옮기지 않는다
    for _ in range(3):
        if isinstance(v, dict):
            v = next((v[k] for k in ("error", "message", "detail") if v.get(k)), "")
    if not isinstance(v, str):
        return ""
    v = _clean("".join(c for c in " ".join(v.split()) if c.isprintable()), key)
    return v if len(v) <= QUOTE_MAX else v[:QUOTE_MAX] + "…"


def _refused(code, v, key):
    """오류로 답한 것 → (까닭, 다음 부름도 질까)."""
    quote = "" if code == 401 else _quote(v, key)       # 401 의 글은 받은 키를 반쯤 가려 되읊는다
    return WORDS.get(code, "오류로 답했다") + f"(HTTP {code})" + (f" — {quote}" if quote else ""), code in STOPS


def _answer(data, key):
    """다 받은 본문 → (답, 까닭, 다음 부름도 질까). 생각을 따로 준 칸은 답이 아니다."""
    try:
        r = json.loads(data)
    except (ValueError, RecursionError):
        r = None
    if not isinstance(r, dict):
        return "", "답이 JSON 객체가 아니다(HTTP 200)", False
    c = r.get("choices")
    c = c[0] if isinstance(c, list) and c and isinstance(c[0], dict) else {}
    if err := r.get("error") or c.get("error"):         # 답을 만들다 진 것을 200 에 실어 보내는 서버가 있다
        code = err.get("code") if isinstance(err, dict) else None
        if type(code) is int and 400 <= code < 600:
            return "", *_refused(code, err, key)
        quote = _quote(err, key)
        return "", "답 대신 오류를 보냈다(HTTP 200)" + (f" — {quote}" if quote else ""), False
    m = c.get("message")
    text = m.get("content") if isinstance(m, dict) else None
    if isinstance(text, list):
        text = "".join(p["text"] for p in text if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    if c.get("finish_reason") == "length":
        return "", "답이 길이 상한에서 잘렸다(HTTP 200)", False
    if c.get("finish_reason") == "content_filter":
        return "", "서버의 내용 거름이 답을 막았다(HTTP 200)", False
    if not isinstance(text, str) or not text.strip():
        return "", "답이 비었다(HTTP 200)", False
    return _clean(text, key), "", False


def _judge(c, late, timeout, key):
    """끝난 부름 → (답, 까닭, 다음 부름도 질까, 본문을 다 받았나)."""
    if c.code >= 400:
        return "", *_refused(c.code, b"" if late else c.data, key), False
    if c.bad:
        return "", f"{c.bad}(HTTP {c.code})", 300 <= c.code < 400, False
    got = f"(HTTP {c.code})" if c.code else ""
    if late:
        return "", f"{timeout:g}초 안에 답을 다 받지 못했다{got}", False, False
    if c.lost:
        return "", f"답을 받다 끊겼다 — {c.lost}{got}", False, False
    if len(c.data) > ANSWER_MAX:
        return "", f"답이 상한({ANSWER_MAX // 1024}KB)을 넘었다{got}", False, False
    return *_answer(c.data, key), True


def _book(row, sec):
    _BOOK.hold(row)
    if left := _BOOK.last(sec):
        print(f"[apirun] 금액 장부에 {left}줄을 아직 못 적었다 — {row}", file=sys.stderr, flush=True)
    elif row["usd"]:
        ar_day.look()


def short(system, text, *, what, model, effort, timeout):
    """계약의 `short`. 던지지 않는다."""
    try:
        return _short(system, text, what, model, effort, timeout)
    except Exception as e:  # noqa: BLE001 — 예외 글은 싣지 않는다
        return driver.Short("", f"API 모델을 부르다 뜻밖의 오류가 났다({type(e).__name__})", "", None, None)


def _short(system, text, what, model, effort, timeout):
    t0, book = time.monotonic(), min(BOOK_SEC, timeout / 10)
    try:
        place, real = ar_conf.resolve(model)
    except ar_conf.ConfError as e:
        why = f"이 모델을 지금 쓸 수 없다 — {e}"
        return driver.Short("", why, why, None, None)
    if why := ar_rest.why(place.name) or ar_day.shut(place):
        return driver.Short("", why, why, None, None)
    raw = json.dumps({"model": model, "stream": False, "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]})
    try:
        body = ar_relay.model_body(ar_relay.asked(raw.encode("ascii")), model=real, effort=effort, efforts=place.efforts_of(real),
                                   extra={k: v for k, v in place.extra.items() if k not in ("stream", "stream_options")})
    except ar_relay.Refuse as e:
        return driver.Short("", e.why, "", None, None)
    c = _Call(place, body)
    c.start()
    c.join(max(0, t0 + timeout - book - time.monotonic()))
    if late := c.is_alive():
        c.drop()
    sec, server = time.monotonic() - t0, f"API 서버 「{place.name}」: "
    if not c.at:
        why = f"{server}연결하지 못했다 — {'시한을 넘겼다' if late else c.lost}"
        return driver.Short("", why, why, None, None)
    answer, why, again, whole = _judge(c, late, timeout, place.key)
    use = {}
    if answer:
        ar_rest.ok(place.name)
    if whole:
        tap = ar_relay.Usage(False)
        tap.feed(c.data)
        use = tap.end()
    row = ar_relay.call_row(place, model, sid=ar_ledger.SHORT + what, at=c.at, code=c.code if whole or c.code >= 400 else 502, sec=sec,
                            use=use, end="" if whole and (answer or use) else "fail", gen=c.gen)
    try:
        _book(row, book)
    except Exception as e:  # noqa: BLE001 — 답은 이미 받았다
        print(f"[apirun] 금액 장부에 못 적었다({type(e).__name__}) — {row}", file=sys.stderr, flush=True)
    why = why and server + why
    return driver.Short(answer, why, why if again else "", row["usd"], int(sec * 1000))
