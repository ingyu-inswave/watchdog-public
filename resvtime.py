"""예약 때(날짜·시각) 꼴 — 순수 함수만(이슈 #20485 3-2, 설계 `specs/2026-12-18-resv-time-design.md` 4절).

이슈 행 `resv_at` 은 `YYYY-MM-DD`(옛 값, 08:00) 또는 `YYYY-MM-DDTHH:MM`, 장부 기다림 줄은 `YYYY-MM-DD` 또는 `YYYY-MM-DD HH:MM` 이다.
아무 모듈도 싣지 않는다 — `reserve`·`pan_ledger`·`resvact`·`batch`·`issues`·`bin/issue-followup` 가 함께 싣는다(`reserve` 에 두면 고리가 된다)."""
import datetime as _dt
import re

LEGACY_AT = "08:00"            # 시각 없는 옛 값의 시각 — 설정 `resv.default_time` 을 바꿔도 옛 예약의 뜻은 그대로다(외부 계약)
TICK_MIN = 10                  # 정한 때·계정 여유를 보는 배치 tick(`systemd/batch.timer.in` OnCalendar=*:0/10)
EARLY_TICK_MIN = 5             # 「더 일찍」을 보는 머지 워커 tick(`systemd/merge-worker.timer.in` OnUnitActiveSec=5min)
EARLY_SEC, SLACK_SEC = 5 * 60, 60     # 사람이 고르는 가장 이른 때 — `chatsched.DUE_MIN_SEC`·`DUE_SLACK_SEC` 와 같은 값(시험이 잰다)
WEEK = "월화수목금토일"          # `date.weekday()` 차례 — `web/resv.js` 의 WEEK 는 getUTCDay 차례라 글자 차례가 다르다
_DAY = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_RAW_RE = re.compile(rf"({_DAY})(?:[T ]([0-9]{{2}}:[0-9]{{2}}))?")
_WHEN_RE = re.compile(rf"({_DAY})(?:[T ]([0-9]{{1,2}}:?[0-9]{{2}}|[0-9]{{1,2}}))?")


def parse_hm(text):
    """「18:30」「1830」「830」「0005」「18」「8」 → 「18:30」「08:30」「00:05」「18:00」「08:00」, 못 읽으면 None."""
    t = (text or "").strip()
    m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
    elif re.fullmatch(r"[0-9]{1,4}", t):
        h, mi = (int(t), 0) if len(t) <= 2 else (int(t[:-2]), int(t[-2:]))
    else:
        return None
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def split(raw):
    """저장 값 → (날짜, 시각). 시각 없는 옛 값은 `LEGACY_AT`. 꼴이 아니면 ("", "")."""
    m = _RAW_RE.fullmatch((raw or "").strip())
    if m is None:
        return "", ""
    return m.group(1), m.group(2) or LEGACY_AT


def stamp(day, hm):
    """이슈 행에 새로 쓰는 꼴 `YYYY-MM-DDTHH:MM`(08:00 도 붙인다, 판단 22)."""
    return f"{day}T{hm or LEGACY_AT}"


def key(raw):
    """견줄 열쇠 — 옛 값도 `…T08:00` 으로 편다. 꼴이 아니면 ""."""
    day, hm = split(raw)
    return stamp(day, hm) if day else ""


def due(raw, now):
    """때가 됐나 — `now` 는 `tracker._now()` 꼴(초까지). 분 단위로 견준다."""
    k = key(raw)
    return bool(k) and k <= now[:16]


def ledger_when(day, hm):
    """장부 기다림 줄과 깨운 줄의 열쇠 — 08:00(또는 빈 시각)이면 날짜만, 아니면 「날짜 HH:MM」."""
    return day if hm in ("", LEGACY_AT) else f"{day} {hm}"


def short(raw):
    """사람이 읽는 짧은 꼴 — 「12-18」(08:00)·「12-18 18:30」."""
    day, hm = split(raw)
    return day[5:] + ("" if hm == LEGACY_AT else f" {hm}")


def text(day, hm=LEGACY_AT):
    """「12-18(금) 18:30」 — 화면과 응답 글(`diagnose.at_text` 가 이것을 부른다)."""
    return f"{day[5:]}({WEEK[_dt.date.fromisoformat(day).weekday()]}) {hm or LEGACY_AT}"


def next_tick(now):
    """다음 배치 tick 의 「HH:MM」 — 지금이 정각 tick 이어도 그다음 칸이다(이번 tick 은 이미 돌았거나 도는 중이다)."""
    dt = _dt.datetime.fromisoformat(now[:19])
    m = (dt.minute // TICK_MIN + 1) * TICK_MIN
    return (dt.replace(minute=0, second=0) + _dt.timedelta(minutes=m)).strftime("%H:%M")


def parse_when(raw, default_hm):
    """CLI `--wait-until` 값 → (날짜, 시각). 날짜만이면 `default_hm`. 꼴이 아니거나 없는 날이면 None."""
    m = _WHEN_RE.fullmatch((raw or "").strip())
    if m is None:
        return None
    try:
        _dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None
    hm = parse_hm(m.group(2)) if m.group(2) else default_hm
    return (m.group(1), hm) if hm else None


def too_early(day, hm, now, *, slack=True):
    """사람이 고른 때가 지금+5분보다 이른가 — 서버(`slack`)는 60초를 봐준다(`chatsched` 선례)."""
    gap = (_dt.datetime.fromisoformat(stamp(day, hm)) - _dt.datetime.fromisoformat(now[:19])).total_seconds()
    return gap < EARLY_SEC - (SLACK_SEC if slack else 0)
