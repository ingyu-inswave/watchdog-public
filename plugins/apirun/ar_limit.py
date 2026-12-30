"""API 서버의 키에 남은 한도(이슈 #20686, 설계서 `specs/2026-12-24-api-cost-20686-design.md` 5절).

`GET <base_url>/key` 는 호스트가 `openrouter.ai` 인 곳에만 묻는다. 다른 곳은 묻는 법이 정해져 있지 않다.
답에서 한도, 남은 한도, 되돌아오는 주기만 옮긴다. 키의 이름표(`label`)와 누계(`usage`)는 읽고 버려 캐시에도 화면에도 없다.
못 받은 까닭은 「HTTP 401」이나 예외의 이름뿐이다 — 답 본문에 무엇이 들었는지 모른다.

값은 `cache` 에 두어 화면 뼈대가 네트워크 없이 마지막 값(`last`)을 그린다. 이름에 주소와 키의 해시를 넣어, 키나 주소를
바꾸면 옛 키의 한도가 새 키의 것처럼 보이지 않는다.
"""
import hashlib
import json
import math
import os
import ssl
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

HERE = os.path.dirname(os.path.abspath(__file__))
_WD = os.path.dirname(os.path.dirname(HERE))
if _WD not in sys.path:
    sys.path.insert(0, _WD)

import cache  # noqa: E402

HOST, TTL_SEC, WARN_PCT = "openrouter.ai", 180, 80
_TIMEOUT_SEC, _BODY_MAX = 10, 64 * 1024
# 주기의 경계는 UTC 달력이다 — 날은 0시, 주는 월요일 0시, 달은 1일 0시.
# https://openrouter.ai/docs/guides/features/guardrails 의 「Budget windows are UTC calendar periods」,
# 주의 시작은 https://openrouter.ai/docs/api_reference/limits 의 `usage_weekly` 설명(2026-12-24 확인).
_PERIODS = ("daily", "weekly", "monthly")
_LOCKS, _LOCKS_GUARD = {}, threading.Lock()


class Limit(NamedTuple):
    total: float | None     # 키의 한도. None 은 한도가 없거나 아직 못 읽었다(`at` 0)
    left: float | None
    reset: str              # "daily"·"weekly"·"monthly"·그 밖의 낱말. "" 은 다시 안 찬다
    at: float               # 값을 받은 때(epoch). 받은 적이 없으면 0
    why: str                # 새로 못 읽은 까닭. "" 은 읽었다


class _Status(Exception):
    """200 이 아닌 답. 글이 곧 까닭이다."""


def asks(place):
    """이 곳에 한도를 묻는가. 키가 평문으로 나가지 않게 `https` 만이다."""
    try:
        u = urllib.parse.urlsplit(place.base_url)
        return u.scheme == "https" and u.hostname == HOST and bool(place.key)
    except ValueError:
        return False


def mark(place):
    """캐시 이름에 넣는 주소와 키의 해시."""
    return hashlib.sha256(f"{place.base_url}\0{place.key}".encode()).hexdigest()[:12]


def _name(place):
    return f"apirun-limit-{place.name}-{mark(place)}"


def _load(name):
    """(마지막 값, 마지막으로 물어본 때) 또는 (None, 0). 물어본 때는 실패도 센다 — 죽은 서버를 화면마다 다시 묻지 않는다."""
    got = cache.load(name, ttl=float("inf"))
    try:
        row = got[0]
        return Limit(*(row[k] for k in Limit._fields)), float(row["tried"])
    except (TypeError, KeyError, ValueError):
        return None, 0.0


def last(place):
    """네트워크 없이 마지막 값. 묻지 않는 곳이거나 물어본 적이 없으면 None."""
    return _load(_name(place))[0] if asks(place) else None


def _get(place):
    """`GET <base_url>/key` 의 JSON. 넘김은 따라가지 않는다(`http.client` 는 모른다) — 키가 딴 주소로 새지 않는다."""
    import ar_relay
    conn = ar_relay._connection(place.base_url, _TIMEOUT_SEC, ssl.create_default_context())
    try:
        conn.request("GET", urllib.parse.urlsplit(place.base_url).path + "/key",
                     headers={"Authorization": f"Bearer {place.key}", "Accept": "application/json"})
        a = conn.getresponse()
        if a.status != 200:
            raise _Status(f"HTTP {a.status}")
        raw = a.read(_BODY_MAX + 1)
    finally:
        conn.close()
    if len(raw) > _BODY_MAX:
        raise ValueError("답이 너무 크다")
    return json.loads(raw)


def _money(v):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("금액이 아니다")   # 모르는 금액을 0 이나 「한도 없음」으로 내지 않는다
    return float(v)


def _read(place, now):
    d = _get(place)["data"]
    reset = d.get("limit_reset")
    # 남의 글을 캐시에 옮기지 않는다 — 짧은 소문자 낱말만 받는다.
    if not (isinstance(reset, str) and reset.isascii() and reset.isalpha() and reset.islower() and len(reset) <= 12):
        reset = ""
    return Limit(_money(d["limit"]), _money(d["limit_remaining"]), reset, now, "")


def fresh(place, force=False, now=None):
    """`TTL_SEC` 안에 물어본 곳이면 마지막 값, 아니면 받는다. `force` 는 그 안이어도 받는다(「다시 읽기」).
    못 받으면 마지막 값에 `why` 를 얹는다. 묻지 않는 곳은 None."""
    if not asks(place):
        return None
    name = _name(place)
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(name, threading.Lock())
    with lock:          # 한 곳을 동시에 부르면 하나만 묻고 나머지는 그 값을 받는다
        now = time.time() if now is None else now   # 잠금을 기다린 뒤의 때여야 앞 요청이 물어본 것이 TTL 안이 된다
        old, tried = _load(name)
        if old is not None and not force and 0 <= now - tried < TTL_SEC:
            return old
        try:
            x = _read(place, now)
        except Exception as e:  # noqa: BLE001 — 무엇이 터져도 화면은 마지막 값을 보인다
            why = str(e) if isinstance(e, _Status) else type(e).__name__
            x = old._replace(why=why) if old is not None else Limit(None, None, "", 0, why)
        cache.save(name, {**x._asdict(), "tried": now})
        return x


def used_pct(x):
    """쓴 비율(정수, 내림). 조금이라도 남았으면 100 이 아니다. 한도나 남은 금액을 모르면 None."""
    if not x.total or x.left is None:
        return None
    # round 는 80 이 79.999… 로 내려가 경고 문턱을 놓치는 것을 막는다.
    pct = max(0, min(100, math.floor(round((x.total - x.left) * 100 / x.total, 6))))
    return min(pct, 99) if x.left > 0 else pct


def refill_at(x, now):
    """`now`(epoch) 다음에 한도가 다시 차는 때(현지 시각, 시간대 있음). 주기가 없거나 모르는 낱말이면 None."""
    if x.reset not in _PERIODS:
        return None
    day = datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if x.reset == "daily":
        day += timedelta(days=1)
    elif x.reset == "weekly":
        day += timedelta(days=7 - day.weekday())
    else:
        day = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return day.astimezone()
