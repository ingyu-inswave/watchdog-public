"""OpenCode 서버의 API 부르기(이슈 #20637) — 실물 2.6.7 의 `/openapi.json` 과 응답으로 맞췄다.

상자 안에서 도는 서버라 응답을 믿지 않는다. 상자의 코드가 서버를 제 것으로 바꿔 끼울 수 있으므로, 부를 때마다 전체 시한과 크기 상한을
두고 꼴이 다르면 `OcError` 로 올린다.

실물에서 확인한 것:
- 메시지 목록은 한 쪽에 200개까지이고 기본 차례는 새것부터다. 마지막 쪽도 다음 쪽 표를 주므로 빈 쪽이 올 때까지 읽는다.
- `synthetic` 으로 넣은 글은 모델에게 사람 글의 자리로 가고 목록에는 `type` 이 `synthetic` 인 줄로 선다. `metadata` 는 줄에 그대로 남고
  모델에게는 안 간다. `resume: false` 면 턴을 열지 않는다. 도는 턴이 있으면 다음 도구 뒤에, 없으면 다음 턴의 첫머리에 읽힌다.
- 줄에 선 글(`queue`·`steer`)은 세션이 읽기 전에는 목록에 없다. 읽은 때의 시각으로 목록에 선다.
- 하위 일꾼의 권한 요청은 일꾼의 세션 id 를 달고 오고, `active` 에도 일꾼만 선다. 부모를 알려면 `session()` 의 `parentID` 를 본다.
- 거절에 까닭을 주면 도구만 실패하고 턴이 이어진다. 까닭 없이 거절하면 턴이 거기서 끊긴다(`interrupted`).
"""
import base64
import contextlib
import http.client
import json
import socket
import threading
import urllib.parse

TIMEOUT_S = 20                     # 한 번 부르기의 전체 시한
MAX_BODY = 64 * 1024 * 1024
PAGE = 200                         # 서버의 상한. 넘기면 400 이다
MAX_PAGES = 1000
PROVIDER = "wd"                    # 상자의 설정(`ar_box.opencode_config`)이 적는 이름
_TEXT_MAX = 500


class OcError(Exception):
    """못 불렀다. `status` 는 HTTP 코드, 닿지 못했거나 응답의 꼴이 다르면 0."""

    def __init__(self, status, text):
        super().__init__(f"OpenCode {status}: {text}" if status else f"OpenCode: {text}")
        self.status, self.text = status, text


class _Conn(http.client.HTTPConnection):
    """이미 이어진 소켓을 쓰는 연결. 소켓 시한은 한 조각의 시한이라, 조금씩 흘리는 서버는 `cut` 이 전체 시한에 끊는다."""

    def __init__(self, connect, timeout):
        super().__init__("opencode", timeout=timeout)
        self._open, self._raw, self.late = connect, None, False

    def connect(self):
        self.sock = self._raw = self._open()
        self.sock.settimeout(self.timeout)

    def cut(self):
        self.late = True
        if self._raw is not None:
            with contextlib.suppress(OSError):
                self._raw.shutdown(socket.SHUT_RDWR)


class Client:
    def __init__(self, connect, password, *, timeout=TIMEOUT_S):
        self._connect, self._timeout = connect, timeout
        self._auth = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
        self._pages = {}           # 세션 → 더는 안 바뀌는 앞쪽 [(다음 쪽 표, 메시지들)]

    # ---------------------------------------------- 부르기

    def _call(self, method, path, body=None, *, timeout=None):
        """→ 응답 JSON(몸이 없으면 None). 실패는 모두 `OcError`."""
        timeout = timeout or self._timeout
        data = None if body is None else json.dumps(body).encode()
        head = {"Authorization": self._auth, "Connection": "close"}
        if data is not None:
            head["Content-Type"] = "application/json"
        conn = _Conn(self._connect, timeout)
        clock = threading.Timer(timeout, conn.cut)
        clock.daemon = True
        clock.start()
        try:
            conn.request(method, path, data, head)
            r = conn.getresponse()
            raw = r.read(MAX_BODY + 1)
        except (OSError, http.client.HTTPException) as e:
            raise OcError(0, "시한을 넘겼다" if conn.late else f"닿지 못했다({type(e).__name__}: {e})") from None
        finally:
            clock.cancel()
            conn.close()
        if conn.late:
            raise OcError(0, "시한을 넘겼다")
        if len(raw) > MAX_BODY:
            raise OcError(0, "응답이 너무 크다")
        if not 200 <= r.status < 300:
            raise OcError(r.status, _why(raw))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):
            raise OcError(0, "응답이 JSON 이 아니다") from None

    def _data(self, method, path, body=None, *, kind=dict, **kw):
        """응답의 `data` 칸. 꼴이 다르면 `OcError`."""
        got = self._call(method, path, body, **kw)
        d = got.get("data") if isinstance(got, dict) else None
        if not isinstance(d, kind):
            raise OcError(0, f"응답의 꼴이 다르다({method} {path.split('?')[0]})")
        return d

    # ---------------------------------------------- 끝점

    def info(self, *, timeout=None):
        got = self._call("GET", "/api/info", timeout=timeout)
        if not isinstance(got, dict):
            raise OcError(0, "응답의 꼴이 다르다(GET /api/info)")
        return got

    def create(self, title, model, permissions=None, metadata=None, directory=""):
        """→ OpenCode 의 세션 id. `model` 은 관제소의 모델 이름(`<곳>/<모델>`), `directory` 는 상자 안의 작업 폴더."""
        body = {"title": title, "model": {"providerID": PROVIDER, "id": model}}
        if permissions:
            body["permissions"] = permissions
        if metadata:
            body["metadata"] = metadata
        if directory:
            body["location"] = {"directory": directory}
        return _id(self._data("POST", "/api/session", body))

    def session(self, oc_sid):
        """세션 정보. 하위 일꾼이면 `parentID` 가 있다."""
        return self._data("GET", _s(oc_sid))

    def prompt(self, oc_sid, text, delivery="steer"):
        """글을 넣는다 → 그 글의 메시지 id. `steer` 는 도는 도구가 끝난 바로 뒤, `queue` 는 하던 턴이 끝난 뒤에 읽힌다."""
        return _id(self._data("POST", _s(oc_sid) + "/prompt", {"text": text, "delivery": delivery}))

    def note(self, oc_sid, text, metadata, *, resume):
        """사람이 쓰지 않은 글을 넣는다 → 그 글의 메시지 id. `resume` 이 거짓이면 쉬는 세션을 깨우지 않는다."""
        return _id(self._data("POST", _s(oc_sid) + "/synthetic", {"text": text, "metadata": metadata, "delivery": "steer", "resume": resume}))

    def interrupt(self, oc_sid):
        """→ 끊었나. 쉬는 세션이면 거짓."""
        got = self._call("POST", _s(oc_sid) + "/interrupt")
        return isinstance(got, dict) and got.get("interrupted") is True

    def active(self):
        """지금 턴이 도는 세션 id 들. 하위 일꾼의 세션도 든다."""
        return set(self._data("GET", "/api/session/active"))

    def jobs(self):
        """뒤로 보내 아직 도는 명령들 — `command`, `sessionID`. 모델이 `background` 로 부른 것과 시한을 넘겨 뒤로 간 것이고, `cmd &` 로 떼어
        놓은 것은 없다. 실험이라고 적힌 끝점이라 새 판에서 없어질 수 있다(`probe.py` 가 본다)."""
        got = self._data("GET", "/api/experimental/job?status=running", kind=list)
        return [j for j in got if isinstance(j, dict) and j.get("status") == "running"]

    def messages(self, oc_sid):
        """메시지 전부, 오래된 것부터. 끝의 두 쪽보다 앞은 더 바뀌지 않으므로 다시 받지 않는다."""
        base = _s(oc_sid) + "/message?limit=%d" % PAGE
        pages = list(self._pages.get(oc_sid, ()))
        seen = {c for c, _ in pages}
        cur = pages[-1][0] if pages else ""
        while True:
            got = self._call("GET", base + ("&cursor=" + urllib.parse.quote(cur, safe="") if cur else "&order=asc"))
            data = got.get("data") if isinstance(got, dict) else None
            if not isinstance(data, list) or not all(map(_is_message, data)):
                raise OcError(0, "메시지 목록의 꼴이 다르다")
            nxt = got.get("cursor").get("next") if isinstance(got.get("cursor"), dict) else None
            if data:
                pages.append((nxt, data))
            if not data or not nxt or len(data) < PAGE:
                break
            if not isinstance(nxt, str) or nxt in seen or len(pages) >= MAX_PAGES:
                raise OcError(0, "메시지 쪽이 끝나지 않는다")
            seen.add(nxt)
            cur = nxt
        self._pages[oc_sid] = pages[:-2]
        return [m for _, page in pages for m in page]

    def newest(self, oc_sid):
        """마지막 메시지의 id, 없으면 빈 글. 새것이 있나만 싸게 묻는다."""
        got = self._data("GET", _s(oc_sid) + "/message?limit=1&order=desc", kind=list)
        return str(got[0].get("id") or "") if got and isinstance(got[0], dict) else ""

    def permissions(self):
        """답을 기다리는 권한 요청들 — `id`, `sessionID`, `action`, `resources`, `source`(메시지와 도구 호출 id)."""
        got = self._data("GET", "/api/permission/request", kind=list)
        return [p for p in got if isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("sessionID"), str)]

    def reply(self, oc_sid, per_id, decision, message=""):
        """권한 답. `oc_sid` 는 요청의 `sessionID`, `decision` 은 `once`·`always`·`reject`. 이미 없는 요청이면 404."""
        body = {"decision": decision}
        if message:
            body["message"] = message
        self._call("POST", f"{_s(oc_sid)}/permission/{urllib.parse.quote(per_id, safe='')}/reply", body)


def _s(oc_sid):
    return "/api/session/" + urllib.parse.quote(oc_sid, safe="")


def _id(d):
    if not isinstance(d.get("id"), str) or not d["id"]:
        raise OcError(0, "응답에 id 가 없다")
    return d["id"]


def _is_message(m):
    t = m.get("time") if isinstance(m, dict) else None
    return (isinstance(t, dict) and isinstance(m.get("id"), str) and isinstance(m.get("type"), str)
            and isinstance(t.get("created"), (int, float)) and 0 < t["created"] < 1e14)


def _why(raw):
    """오류 몸에서 사람이 읽을 글."""
    try:
        d = json.loads(raw)
        msg = d.get("message") if isinstance(d, dict) else None
    except (ValueError, RecursionError):
        msg = None
    return (msg if isinstance(msg, str) and msg else raw.decode("utf-8", "replace"))[:_TEXT_MAX]
