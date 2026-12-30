"""하루 금액(이슈 #20731, 설계서 5.5) — 오늘 API 모델에 쓴 돈이 설정 `api.daily_usd` 에 닿으면 새로 부르지 않는다.

오늘은 이 머신의 현지 0시부터다. 막는 것은 새 세션, 이어 띄우기, 짧은 부름, 도는 세션에 넣는 글과 다음 턴이다. 도는 턴은 끝까지 간다 — 중계
(`ar_relay`)는 턴의 첫 부름에서만 묻는다. `price` 의 단가를 모두 0 으로 적은 곳은 막지 않고, 설정이 0 이면 그런 곳만 부른다. 금액을 모르는
부름은 세지 않는다.

알림은 날과 금액마다 한 번이다. 금액을 올렸는데 같은 날 또 닿으면 다시 알린다. 넘긴 부름을 장부에 적은 쪽이 바로 알리고(`look`), 그것이 놓쳤으면 처음 막힌 쪽이 알린다(`shut`). 어느 프로세스가 알릴지는
`day.json` 의 잠금(`ar_rest.edit`)이 정한다.
"""
import contextlib
import datetime
import sys
import time
from typing import NamedTuple

import ar_ledger
import ar_rest
import ar_set

_SEEN = ("", 0.0)               # 이 프로세스가 마지막에 읽은 (날, 합). DB 가 잠기면 이것을 쓴다


class Day(NamedTuple):
    cap: int                    # 설정 `api.daily_usd`
    usd: float                  # 오늘 쓴 돈


def _today():
    """(오늘, 오늘 0시를 장부의 `at` 으로 적은 글)."""
    day = datetime.date.fromtimestamp(ar_rest.clock())
    start = datetime.datetime.combine(day, datetime.time()).timestamp()
    return day.isoformat(), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start))


def read():
    """→ (설정 `api.*` 의 값들, `Day`). DB 는 한 번만 연다. 못 읽으면 앞은 None 이고 `Day` 는 이 프로세스가 마지막에 읽은 것이다."""
    global _SEEN
    day, since = _today()
    got = []
    values = ar_set.values(lambda conn: got.append(ar_ledger.spent(conn, since)))
    if got:
        _SEEN = day, got[0]
    return values, Day((values or ar_set.last())["api.daily_usd"], _SEEN[1] if _SEEN[0] == day else 0.0)


def _over(day):
    return day.cap > 0 and round(day.usd, 6) >= day.cap


def why(place, day):
    """`day`(`read` 의 둘째)에 그 곳을 부르지 않는 까닭, 불러도 되면 빈 글."""
    if {"in", "out"} <= set(place.price) and not any(place.price.values()):
        return ""
    if day.cap <= 0:
        return "하루 금액이 0달러라 단가를 0으로 적은 서버만 부른다"
    return f"오늘 API 모델에 쓴 돈이 하루 금액 {day.cap}달러에 닿았다. 내일 0시에 다시 열린다" if _over(day) else ""


def waits(place, day):
    """그 곳을 안 부르는 까닭이 자정이면 풀리나. 설정이 0 이라 막은 것은 사람이 올려야 풀린다."""
    return day.cap > 0 and bool(why(place, day))


def shut(place):
    """지금 그 곳을 부르지 않는 까닭. 금액을 다 써서면 알린다."""
    day = read()[1]
    if said := why(place, day):
        _tell(day)
    return said


def told(day):
    """`day`(`read` 의 둘째)의 금액을 다 써 막는다고 오늘 이미 알렸나."""
    return _over(day) and day.cap in _said(ar_rest.noted("day"))


def _said(d):
    """표 `day.json` 에서 오늘 알린 금액들. `told` 는 `[날, 금액, …]` 이다."""
    got = d.get("told")
    return got[1:] if isinstance(got, list) and got[:1] == [_today()[0]] else []


def look():
    """방금 적은 부름으로 하루 금액에 닿았으면 알린다."""
    _tell(read()[1])


def _tell(day):
    if not _over(day):
        return
    today = _today()[0]
    try:
        with ar_rest.edit("day") as d:
            if day.cap in (said := _said(d)):
                return
            d["told"] = [today, *said, day.cap]
    except OSError as e:
        print(f"[apirun] 하루 금액을 알렸다고 못 적었다({type(e).__name__})", file=sys.stderr, flush=True)      # 알림의 `dedup` 이 남은 막이다
    if ar_rest.tell("⛔ 오늘 쓸 API 금액을 다 썼다",
                    f"오늘 ${day.usd:.2f} 를 써 하루 금액 {day.cap}달러에 닿았다. 도는 턴은 끝까지 가고, 새 세션과 다음 턴, 짧은 호출은 내일 0시까지 막힌다. "
                    "더 쓰려면 설정 「하루 금액」을 올린다", f"하루 금액 {day.cap}달러를 다 써 내일 0시까지 막는다", dedup=f"api_day:{today}:{day.cap}"):
        return
    with contextlib.suppress(OSError), ar_rest.edit("day") as d:        # 못 보냈다. 다음에 막히는 쪽이 다시 알린다
        d["told"] = [today, *(x for x in _said(d) if x != day.cap)]
