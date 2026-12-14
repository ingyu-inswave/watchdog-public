"""팀 주기 작업의 차례 판정(이슈 #20223 판 3) — 순수 함수.

콘솔 `batch` 의 규칙(요일 `*`·`0-6` 목록, 월=0, `HH:MM`, 슬롯 이름, 같은 슬롯 두 번 안 돎)을 서버 쪽에 다시 짓는다 —
서버는 콘솔 `batch` 를 import 하지 못한다(`tests/test_server_boundary.py`). 배치와 다른 점 둘:

- **간격 일정**(`every_min`) — 그날 0시부터 `every_min` 분마다 슬롯이 선다(nightly-bot update 가 10분). 나누어떨어지지
  않으면 그날 마지막 슬롯 다음은 다음 날 0시다.
- **놓침은 서버가 판정한다** — 슬롯 시각에서 유예(`MISS_GRACE_MIN`)를 넘기도록 아무도 선점하지 않았으면 그 슬롯은 돌리지
  않고 「놓침」이다. 배치처럼 그날 안에서 따라 돌지 않는다 — 실행기가 서버에 못 닿은 동안의 슬롯을 몰아 돌리지 않는다.
  차례 요청이 보는 것은 지금 앞의 가장 늦은 슬롯 하나다(더 앞의 못 돈 슬롯은 따로 세지 않는다).
- **연락 없는 차례**(`overdue_slot`)는 `last_slot` 에서 잰다 — `last_slot` 다음 첫 슬롯이 유예를 넘겼으면 그 슬롯이다. 실행기가
  죽어 있는 동안 값이 고정되므로(가장 늦은 슬롯으로 재면 간격이 유예 이하인 일정은 영영 안 서고, 그보다 조금 긴 간격은
  슬롯마다 깜빡이며 다시 알린다) 알림 키가 한 번의 끊김에 하나다.

슬롯 이름은 `YYYY-MM-DD HH:MM` 이고 일정 행의 `last_slot` 이 마지막으로 선점한(돌렸거나 놓침으로 적은) 슬롯이다.
틀린 꼴 — 읽을 때 요일은 틀린 조각을 버리고 남은 것이 없으면 안 돈다. 쓸 때(`clean_sched`)는 틀린 조각 하나라도
거절한다(서버 쓰기는 거절이 옳다). 시각·간격은 읽기든 쓰기든 `ValueError`."""
import datetime as _dt
import re

MISS_GRACE_MIN = 15             # 슬롯 시각 뒤 이만큼(분) 안에 선점하지 않으면 놓침 — 콘솔 `batch.MISS_GRACE_MIN` 과 같은 값
EVERY_MAX = 24 * 60
LOOK_BACK_DAYS = 7
_AT_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
SCHED_KEYS = ("dow", "at", "every_min", "enabled")


def parse_dow(raw):
    """요일 글 → 요일 집합(월=0). `*`·빈 값은 모든 요일, 틀린 조각은 버린다."""
    text = (raw or "*").strip() if isinstance(raw, str) or raw is None else ""
    if text == "*":
        return set(range(7))
    out = set()
    for part in text.split(","):
        part = part.strip()
        if part.isdecimal() and 0 <= int(part) <= 6:
            out.add(int(part))
    return out


def parse_at(raw):
    """`HH:MM` → 0시부터의 분. 틀리면 ValueError."""
    m = _AT_RE.match(raw) if isinstance(raw, str) else None
    if m is None or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"시각은 HH:MM 이다: {raw!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


def slot_name(t):
    return t.strftime("%Y-%m-%d %H:%M")


def _every(sched):
    v = sched.get("every_min") or 0
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= EVERY_MAX else 0


def latest_slot(sched, now):
    """`now` 와 같거나 앞선 가장 늦은 슬롯 시각(datetime) — 7일 안에 없으면 None. 켜짐은 보지 않는다."""
    days = parse_dow(sched.get("dow"))
    every = _every(sched)
    if not every and not (sched.get("at") or "").strip():
        return None
    now_min = now.hour * 60 + now.minute
    for step in range(LOOK_BACK_DAYS + 1):
        d = now.date() - _dt.timedelta(days=step)
        if d.weekday() not in days:
            continue
        if every:
            minute = ((now_min if step == 0 else EVERY_MAX - 1) // every) * every
        else:
            minute = parse_at(sched["at"].strip())
            if step == 0 and minute > now_min:
                continue
        return _dt.datetime.combine(d, _dt.time()) + _dt.timedelta(minutes=minute)
    return None


def slot_of(sched, now):
    """지금 앞의 가장 늦은 슬롯 이름(`2026-12-14 09:00`) 또는 None."""
    t = latest_slot(sched, now)
    return slot_name(t) if t is not None else None


def _open(job, sched, now):
    """켜졌고 아직 선점 안 한 슬롯 → (슬롯 시각, 지난 정도). 아니면 None."""
    if not job.get("enabled", 1) or not sched.get("enabled", 1):
        return None
    t = latest_slot(sched, now)
    if t is None or sched.get("last_slot") == slot_name(t):
        return None
    return t, now - t


def due(job, sched, now, grace_min=MISS_GRACE_MIN):
    """돌 차례면 그 슬롯 이름 — 작업과 일정이 둘 다 켜졌고, 슬롯 시각이 지났고 유예 안이며, 그 슬롯을 아직 안 썼으면."""
    hit = _open(job, sched, now)
    return slot_name(hit[0]) if hit and hit[1] <= _dt.timedelta(minutes=grace_min) else None


def missed(job, sched, now, grace_min=MISS_GRACE_MIN):
    """놓친 슬롯 이름 — 켜진 일정의 가장 늦은 슬롯이 유예를 넘겼는데 아무도 선점하지 않았으면."""
    hit = _open(job, sched, now)
    return slot_name(hit[0]) if hit and hit[1] > _dt.timedelta(minutes=grace_min) else None


def _parse_slot(name):
    try:
        return _dt.datetime.strptime(name, "%Y-%m-%d %H:%M") if isinstance(name, str) else None
    except ValueError:
        return None


def next_slot_after(sched, last):
    """슬롯 이름 `last` 바로 다음 슬롯 이름 — 7일 안에 없거나 `last` 가 슬롯 꼴이 아니면 None. 켜짐은 보지 않는다."""
    t = _parse_slot(last)
    days = parse_dow(sched.get("dow"))
    every = _every(sched)
    if t is None or (not every and not (sched.get("at") or "").strip()):
        return None
    cur = t.hour * 60 + t.minute
    for step in range(LOOK_BACK_DAYS + 1):
        d = t.date() + _dt.timedelta(days=step)
        if d.weekday() not in days:
            continue
        minute = ((cur // every + 1) * every if step == 0 else 0) if every else parse_at(sched["at"].strip())
        if minute >= EVERY_MAX or (step == 0 and minute <= cur):
            continue
        return slot_name(_dt.datetime.combine(d, _dt.time()) + _dt.timedelta(minutes=minute))
    return None


def _first_missed(job, sched, now, grace_min):
    """일정 하나의 연락 없는 차례 — `last_slot` 다음 첫 슬롯이 유예를 넘겼으면 그 이름. `last_slot` 이 없거나 꼴이 틀리면
    가장 늦은 슬롯으로 잰다(`missed`)."""
    if not job.get("enabled", 1) or not sched.get("enabled", 1):
        return None
    if _parse_slot(sched.get("last_slot")) is None:
        return missed(job, sched, now, grace_min)
    nxt = next_slot_after(sched, sched["last_slot"])
    if nxt is None or now - _parse_slot(nxt) <= _dt.timedelta(minutes=grace_min):
        return None
    return nxt


def overdue_slot(job, scheds, now, grace_min=MISS_GRACE_MIN):
    """「연락 없는 차례」 — 켜진 일정마다 `last_slot` 다음 첫 슬롯이 유예를 넘겼으면 그것, 일정들 가운데 가장 이른 슬롯 이름.
    없으면 None. 실행기가 아예 오지 않으면 차례 요청 때의 놓침 기록이 생기지 않아서, 목록을 낼 때 이것으로 보인다(화면 결정
    P13). 실행기가 오면 차례 요청이 가장 늦은 슬롯을 놓침으로 선점해 `last_slot` 이 앞으로 가고 이 값은 사라진다. 그 놓침
    기록의 일지 행은 이 값을 `missed_slot` 으로 실어 콘솔의 두 놓침 알림이 같은 키를 쓴다."""
    hits = [m for m in (_first_missed(job, s, now, grace_min) for s in scheds) if m is not None]
    return min(hits) if hits else None


def start_slot(sched, now):
    """관리자가 새로 심거나 바꾼 일정의 `last_slot` — 지금 앞의 가장 늦은 슬롯을 유예와 상관없이 선점한 것으로 둔다. 바꾼 일정은
    바꾼 뒤의 다음 차례부터 돈다(화면 글 「다음 차례부터」). 저장소 등록이 처음 심는 일정은 `settle` 을 쓴다(유예 안이면 곧 돈다)."""
    return slot_of(sched, now)


def settle(sched, now, grace_min=MISS_GRACE_MIN):
    """새로 심은 일정·다시 켠 작업의 `last_slot` 새 값 — 유예를 넘긴 지난 슬롯은 선점한 것으로 둬서 「놓침」을 남기지 않는다.
    유예 안의 슬롯이면 그대로 둔다(곧 돈다)."""
    t = latest_slot(sched, now)
    if t is not None and now - t > _dt.timedelta(minutes=grace_min):
        return slot_name(t)
    return sched.get("last_slot")


def clean_sched(raw):
    """쓰기 요청의 일정 하나 → `{"dow", "at", "every_min", "enabled"}`. `{dow?, at}` 이거나 `{dow?, every_min}` 이다.
    요일은 `*` 이거나 0~6 쉼표 목록(정렬·중복 없앰), 시각은 `HH:MM`(두 자리로 맞춤), 간격은 1~1440 분. 틀리면 ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("일정은 객체다")
    unknown = sorted(set(raw) - set(SCHED_KEYS))
    if unknown:
        raise ValueError(f"일정에 모르는 칸: {', '.join(unknown)}")
    dow = raw.get("dow", "*")
    if not isinstance(dow, str):
        raise ValueError("요일은 글이다")
    dow = dow.strip()
    if dow != "*":
        parts = [p.strip() for p in dow.split(",")]
        if not dow or not all(p.isdecimal() and 0 <= int(p) <= 6 for p in parts):
            raise ValueError(f"요일은 * 이거나 0~6 쉼표 목록이다(월=0): {dow!r}")
        dow = ",".join(str(d) for d in sorted({int(p) for p in parts}))
    enabled = raw.get("enabled", 1)
    if isinstance(enabled, bool) or not isinstance(enabled, int) or enabled not in (0, 1):
        raise ValueError("enabled 는 0 이나 1 이다")
    has_at, has_every = "at" in raw, "every_min" in raw
    if has_at == has_every:
        raise ValueError("일정은 at(HH:MM) 이나 every_min(분) 가운데 하나만 갖는다")
    if has_at:
        minute = parse_at(raw["at"])
        return {"dow": dow, "at": f"{minute // 60:02d}:{minute % 60:02d}", "every_min": 0, "enabled": enabled}
    every = raw["every_min"]
    if isinstance(every, bool) or not isinstance(every, int) or not 0 < every <= EVERY_MAX:
        raise ValueError(f"every_min 은 1~{EVERY_MAX} 분이다")
    return {"dow": dow, "at": "", "every_min": every, "enabled": enabled}
