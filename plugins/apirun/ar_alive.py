"""API 서버가 지금 답하나(이슈 #20731) — `GET <base_url>/models` 의 상태만 본다. 모델을 부르지 않으므로 돈이 안 든다.

본문은 읽지 않는다. 못 닿은 까닭은 「HTTP 503」이나 예외의 이름을 옮긴 말뿐이다. 값은 `ar_limit` 처럼 주소와 키의 해시가 든 이름으로 캐시에 두고 1분 안에는 다시
묻지 않는다. 화면 뼈대는 네트워크 없이 마지막 값(`last`)을 그린다.
"""
import ssl
import threading
import time
import urllib.parse
from typing import NamedTuple

import ar_limit
import cache

TTL_SEC, TIMEOUT_SEC = 60, 3
WORDS = {"TimeoutError": "시한 초과", "ConnectionRefusedError": "연결을 안 받는다", "gaierror": "주소를 못 찾았다"}
_LOCKS, _GUARD = {}, threading.Lock()


class Seen(NamedTuple):
    ok: bool
    code: int       # HTTP 상태. 못 닿았으면 0
    why: str        # 못 쓰는 까닭. `ok` 면 빈 글


def _name(place):
    return f"apirun-alive-{place.name}-{ar_limit.mark(place)}"


def last(place):
    """네트워크 없이 1분 안의 값. 없으면 None."""
    got = cache.load(_name(place), ttl=TTL_SEC)
    try:
        return Seen(*(got[0][k] for k in Seen._fields))
    except (TypeError, KeyError):
        return None


def _get(place):
    """`GET <base_url>/models` 의 상태 코드. 넘김은 따라가지 않는다."""
    import ar_relay
    ctx = ssl.create_default_context() if place.base_url.lower().startswith("https:") else None
    conn = ar_relay._connection(place.base_url, TIMEOUT_SEC, ctx)
    try:
        conn.request("GET", urllib.parse.urlsplit(place.base_url).path + "/models",
                     headers={"Accept": "application/json", **({"Authorization": f"Bearer {place.key}"} if place.key else {})})
        return conn.getresponse().status
    finally:
        conn.close()


def _read(place):
    try:
        code = _get(place)
    except Exception as e:  # noqa: BLE001 — 예외 글에는 주소나 머리말이 섞일 수 있어 이름만 옮긴다
        return Seen(False, 0, WORDS.get(type(e).__name__, type(e).__name__))
    if code == 401:
        return Seen(False, code, "키를 받아 주지 않았다(HTTP 401)")
    # 목록을 안 내는 서버(404, 405, 501)도 답은 한 것이다. 넘기는 서버는 모델 부름도 받지 않는다(`ar_relay.unfit`)
    return Seen(False, code, f"HTTP {code}") if 300 <= code < 400 or code >= 500 and code != 501 else Seen(True, code, "")


def fresh(place):
    """1분 안에 물어본 곳이면 그 값, 아니면 묻는다. 던지지 않는다."""
    name = _name(place)
    with _GUARD:
        lock = _LOCKS.setdefault(name, threading.Lock())
    with lock:                  # 화면 둘이 함께 물으면 하나만 묻는다
        if (got := last(place)) is not None:
            return got
        x = _read(place)
        cache.save(name, x._asdict())
        return x
