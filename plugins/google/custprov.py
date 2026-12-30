"""고객 화면의 메일(`customer_mail`)과 다가오는 일정(`customer_event`) 제공자(이슈 #20796). 계약은 `plugin_registry.PROVIDER_SLOTS`.

메일 받기와 일정 읽기는 「지난번 이야기」(`premeet`)의 것을 함께 쓴다. 메일이 어느 고객 것인지는 여기서 가리지 않는다."""
import types

import assist
import customer
import draftbox
import premeet
import tracker


def available():
    return draftbox.available()


def fetch(names, days, limit):
    """제목에 `names` 가 든 `days` 일 치 메일, 많아야 `limit` 통. 못 받으면 고객 이름이 없는 한 줄의 `RuntimeError`."""
    try:
        raw = premeet._gmail(premeet._query(names, days), limit)
        return {"rows": premeet._threads(raw, draftbox.address()), "full": len(assist.parse_mail(raw)) >= limit}
    except Exception as e:  # noqa: BLE001 — 예외의 글은 검색어나 경로를 담을 수 있다
        said = premeet._tool_said(e)
        if not said or any(n.lower() in said.lower() for n in names):
            said = premeet.MAIL_BROKE
        raise RuntimeError(said) from None


def _next(cid, conn):
    """지금 뒤에 끝나는 이 고객의 일정 가운데 가장 먼저 시작하는 것. 「지난번 이야기」의 기록과 비서의 일정 캐시를 함께 보고, 둘에 다 있으면
    더 나중에 확인한 값을 쓴다. 캐시가 담았어야 할 일정이 거기 없으면 기록이 있어도 없는 것이다."""
    now, book = tracker._now(), customer.book(conn)
    rows = {r["event_id"]: r for r in conn.execute("SELECT * FROM premeet")}
    found = {eid: tuple(r[k] for k in ("title", "place", "start", "until", "allday")) for eid, r in rows.items()}
    events, at = premeet.cached()
    for eid in _left(rows, events, at):
        del found[eid]
    for ev in events:
        eid = ev.get("id")
        if eid and (eid not in rows or at > rows[eid]["seen"]):
            try:
                found[eid] = premeet._values(ev)
            except ValueError:      # 때를 못 읽는 줄 — 적어 둔 것이 있으면 그것이 남는다
                pass
    coming = sorted((start, eid, title, place, until, allday) for eid, (title, place, start, until, allday) in found.items()
                    if until > now and book.of("event", customer.event_key(eid), title).customer_id == cid)
    if not coming:
        return None
    start, eid, title, place, until, allday = coming[0]
    return {"id": eid, "title": title, "start": start, "until": until, "allday": bool(allday), "place": place, "url": premeet.url_of(eid)}


def _left(rows, events, at):
    """기록에는 있는데 달력에서 사라진(지웠거나 캐시의 창 밖으로 옮긴) 일정의 id. 캐시가 그 행보다 새것이고, 상한에 안 닿아 잘리지 않았고,
    행의 시작 날이 캐시가 담는 날 안일 때만 그렇게 읽는다."""
    if not at or len(events) >= assist.CAL3_LIMIT:
        return []
    first = premeet._shift(at, seconds=assist.TIMEOUT)[:10]     # `at` 은 당겨 적은 때라 받은 날로 되돌린다
    end = premeet._shift(at[:10], days=assist.CAL3_DAYS)[:10]
    have = {ev.get("id") for ev in events}
    return [eid for eid, r in rows.items() if eid not in have and at > r["seen"] and first <= r["start"][:10] < end]


event = types.SimpleNamespace(next=_next)
