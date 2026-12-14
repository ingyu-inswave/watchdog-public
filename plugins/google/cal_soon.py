"""일정 임박 알림(tick `calendar`, 판 G #1022) — 5분 tick 이 15분 안에 시작하는 일정을 한 번 알린다.

home 개인 플러그인의 `watch.calendar_tick`(판 C)을 그대로 옮겼다. home 이 google 의 `assist` 를 부르던
플러그인 사이 간선이 이것 하나였다. 핵심 tick 러너(`tick.main`, systemd timer 5분)가 google 이 등록한
`calendar_tick` 을 돈다. 발행은 핵심 알림 경로(`notify.emit`)다. 일정 수집은 `assist.fetch_calendar_soon`
이고 수집 실패는 감시를 막지 않는다."""
import datetime
import sys

import config
import notify

CAL_LEAD_MIN = 15    # 5분 tick 이라 실제 도달은 15~20분 전이다


def soon_events(rows, now, lead_min=CAL_LEAD_MIN):
    """[{when,title,id}] 에서 지금부터 lead_min 안에 시작하는 것만.

    `when` 은 `YYYY-MM-DD HH:MM ~ HH:MM`(assist.parse_calendar 계약).
    `~` 가 없으면 종일이라 임박 개념이 없다 — 거른다. 못 읽는 형식도 거른다
    (파서가 준 것이라 대개 멀쩡하지만, 못 읽는 걸 지금으로 치면 매 tick 울린다)."""
    at = datetime.datetime.fromisoformat(now)
    out = []
    for r in rows:
        when = (r.get("when") or "").strip()
        if "~" not in when:
            continue
        head = when.split("~", 1)[0].strip()
        try:
            start = datetime.datetime.strptime(head, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        delta = (start - at).total_seconds()
        if 0 <= delta <= lead_min * 60:
            out.append({"title": r.get("title", ""), "when": when,
                        "start_iso": start.isoformat(timespec="seconds"),
                        "id": r.get("id", "")})
    return out


def check_calendar(fetch_fn, now=None, emit_fn=None):
    """일정 임박. 수집 실패는 조용히 건너뛴다 — 감시 본체를 막지 않는다.

    dedup 키에 **시작 시각을 넣는 것이 계약**이다: 5분 tick 이 같은 일정을
    창 안에서 세 번 때리므로 키가 없으면 세 번 울리고, event id 만 넣으면
    반복 일정의 다음 인스턴스가 영영 안 울린다."""
    emit = emit_fn or notify.emit
    at = now or datetime.datetime.now().isoformat(timespec="seconds")
    try:
        rows = fetch_fn()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 일정 수집 실패 — 임박 검사 건너뜀: {e}", file=sys.stderr)
        return
    for ev in soon_events(rows, at):
        emit(kind="cal_soon", title=f"🕒 곧 시작: {ev['title']}",
             body=ev["when"], url=f"{config.OPS_SVC_BASE}/assist",
             tags=["alarm_clock"],
             dedup=f"cal:{ev['id']}:{ev['start_iso']}",
             about=ev["title"], gist=f"곧 시작 — {ev['when']}" if ev["when"] else "곧 시작")


def calendar_tick(now):
    """일정 임박 알림 한 회차(tick `calendar`). `now`(epoch)는 쓰지 않는다 — 임박 창은 벽시계 ISO 로 잰다."""
    import assist
    check_calendar(assist.fetch_calendar_soon)
