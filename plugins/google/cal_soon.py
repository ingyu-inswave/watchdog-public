"""일정 임박 알림(google 의 `calendar` tick, `cal_soon`) — 5분 tick 이 곧 시작하는 일정을 한 번 알린다.

고객 일정은 「지난번 이야기」 한 장(`premeet`)을 붙여 먼저 알린다(이슈 #20789). 5분 일은 스스로 판정하지 않고 창에 든 일정을
모두 콘솔에 넘긴다 — 회의록 제공자는 콘솔에만 실려 있고, 판정 자리가 하나라야 안 붙인 까닭까지 이력에 남는다. 장이 없거나
콘솔이 답하지 않으면 지금까지의 알림이 `cal.lead_min` 에 그대로 간다. 일정 하나에 알림은 하나다(같은 dedup) — 그래서
조용한 시간에 막힐 이른 장 알림은 내 보지도 않는다. 막힌 행이 dedup 에 서면 뒤의 알림까지 사라진다.

일정 수집은 `assist.fetch_calendar_soon` 이다. 수집 실패는 감시를 막지 않는다. 판 G(#1022)가 home 의 `watch` 에서 옮겨 왔다."""
import contextlib
import datetime
import functools
import http.client
import json
import sys
import urllib.error

import cal_source
import config
import defaults
import notify
import premeet
import tracker

ASK_S = 45             # 콘솔은 답하기 전에 메일을 받아 둔다 — 그 몇십 초를 기다린다
ALLDAY_END = "12:00"   # 정한 아침 시각 뒤에 넣은 종일 일정은 이때까지 알린다
WINDOW_MIN = 6         # 알림 창의 가장 좁은 너비. 5분 일의 간격은 300초를 조금 넘어, 창이 딱 5분이면 두 회차 사이로 빠진다


class Unreachable(Exception):
    """콘솔에 못 닿았다(시한, 연결) — 남은 일정까지 물으면 시한이 일정 수만큼 쌓인다."""


def _event(row, start_iso):
    return {"id": row.get("id", ""), "title": row.get("title", ""), "place": row.get("place", ""),
            "when": (row.get("when") or "").strip(), "start_iso": start_iso}


def soon_events(rows, now, lead_min=cal_source.CAL_LEAD.default):
    """[{when,title,id,place}] 에서 지금부터 lead_min 안에 시작하는 것만.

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
            out.append(_event(r, start.isoformat(timespec="seconds")))
    return out


def allday_events(rows, now, at_hm):
    """지금이 `at_hm` 부터 12시 전이면 오늘 시작하는 종일 일정. 때에는 시작 날짜만 적혀 여러 날짜리는 첫날만 든다. `at_hm` 이
    비면 없다. 12시에 바짝 붙은 때는 `WINDOW_MIN` 만큼 창을 열어 둔다."""
    today, hm = now[:10], now[11:16]
    if not at_hm:
        return []
    end = datetime.datetime.strptime(at_hm, "%H:%M") + datetime.timedelta(minutes=WINDOW_MIN)
    if not at_hm <= hm < max(ALLDAY_END, end.strftime("%H:%M")):
        return []
    return [_event(r, f"{today}T00:00:00") for r in rows if (r.get("when") or "").strip() == f"{today} (종일)"]


def _settings():
    """(장 알림 분, 지금 알림 분, 종일 시각). 5분 일은 플러그인 설정을 싣지 않아 정의로 읽는다. DB 를 못 읽으면 공장값이다 —
    지금 알림은 어떤 실패에도 간다."""
    specs = (premeet.LEAD_MIN, cal_source.CAL_LEAD, premeet.ALLDAY_AT)
    try:
        conn = tracker.connect()
        try:
            return [defaults.resolve_spec(conn, s).value for s in specs]
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 일정 알림 설정을 못 읽어 공장값을 쓴다: {e}", file=sys.stderr)
        return [s.default for s in specs]


def _quiet(at):
    """`at` 이 조용한 시간인가 — 알림을 막는 `notify.gate_of` 에 시간만 묻는다(음소거와 최소 중요도는 끈다). 못 읽으면 아니라고
    본다."""
    try:
        conn = tracker.connect()
        try:
            pref = notify.load_pref(conn)
        finally:
            conn.close()
        return notify.gate_of("cal_soon", 3, at[11:16], dict(pref, mute_kinds=(), min_prio=1)) == "quiet"
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 조용한 시간을 못 읽어 아닌 것으로 본다: {e}", file=sys.stderr)
        return False


def _post(path, fields):
    """콘솔에 폼을 보내고 JSON 객체를 받는다. 토큰이 없거나 거절(400·500)당했거나 답이 JSON 객체가 아니면 None — 그 일정만의
    일이다. 못 닿으면 `Unreachable`."""
    token, base = config.cli_token()
    if not token:
        return None
    try:
        with config.cli_request("cal-soon", path, data={"token": token, **fields}, method="POST", timeout=ASK_S,
                                resolved=(token, base)) as r:
            got = json.load(r)
    except (urllib.error.HTTPError, ValueError) as e:      # HTTPError 는 OSError 이기도 해 먼저 가른다
        print(f"[watch] 지난번 이야기의 답을 못 쓴다: {type(e).__name__}", file=sys.stderr)
        return None
    except (OSError, http.client.HTTPException) as e:      # URLError·시한도 OSError 다
        print(f"[watch] 지난번 이야기를 관제소에 못 물었다: {type(e).__name__}", file=sys.stderr)
        raise Unreachable from e
    return got if isinstance(got, dict) else None


def ask(ev):
    """콘솔에 한 장을 만들라 한다 — `{"ok","state","url","told"}`, 쓸 답이 없으면 None, 못 닿으면 `Unreachable`."""
    return _post("/assist/meet/make", {k: ev[k] for k in ("id", "title", "when", "place")})


def told(ev):
    """장 알림이 매듭지어졌다고 적는다. 못 적어도 같은 dedup 이 두 번째 알림을 막는다."""
    with contextlib.suppress(Unreachable):
        _post("/assist/meet/told", {"id": ev["id"], "start": ev["start_iso"]})


def _send(emit, ev, *, title, body, url, gist):
    """장 알림이든 지금 알림이든 dedup 은 같다 — 일정 하나에 알림 하나. `emit` 은 `notify.emit` 이나 `emit_detail` 이고 그 답을
    돌려준다."""
    return emit(kind="cal_soon", title=title, body=body, url=config.OPS_SVC_BASE + url, tags=["alarm_clock"],
         dedup=f"cal:{ev['id']}:{ev['start_iso']}", about=ev["title"], gist=gist)


def _send_sheet(emit, ev, url):
    """잠금 화면에 보이므로 제목, 시각, 장소만 싣는다. 발송이 실패하는 동안(켠 발송처가 없을 때 포함)은 회차마다 다시 내되 알림함의
    행은 하나를 다시 쓴다(`same_row`)."""
    head = "오늘 종일" if ev["when"].endswith("(종일)") else f"{ev['start_iso'][11:16]} 시작"
    text = " · ".join(x for x in (head, ev["place"]) if x)
    return _send(functools.partial(emit, same_row=True), ev, title=ev["title"], body=text, url=url, gist=text)


def check_calendar(fetch_fn, now=None, emit_fn=None, detail_fn=None):
    """일정 임박. 수집 실패는 조용히 건너뛴다 — 감시 본체를 막지 않는다.

    고객 일정의 창은 `premeet.lead_min` 과 `cal.lead_min` 가운데 큰 쪽이다 — 작은 쪽을 쓰면 지금 알림이 먼저 나가 장 알림이
    묻힌다. 콘솔에 한 번 못 닿으면 그 회차의 남은 일정은 묻지 않는다(시한이 일정 수만큼 쌓인다).

    `cal.lead_min` 밖의 장 알림(종일 일정 포함)은 조용한 시간이면 다음 회차로 미루고, 그 안에서는 막히든 말든 지금 알림처럼
    낸다. 알린 때는 장 알림이 갔거나, 사람이 고른 설정(음소거, 알림함만, 묶음)이나 dedup 이 이미 매듭지은 때에 적는다. 발송
    실패와 조용한 시간은 적지 않아 다음 회차가 다시 낸다.

    dedup 키에 **시작 시각을 넣는 것이 계약**이다: 5분 tick 이 같은 일정을
    창 안에서 여러 번 때리므로 키가 없으면 그만큼 울리고, event id 만 넣으면
    반복 일정의 다음 인스턴스가 영영 안 울린다."""
    emit = emit_fn or notify.emit
    detail = detail_fn or notify.emit_detail       # 장 알림은 막힌 까닭까지 본다
    at = now or datetime.datetime.now().isoformat(timespec="seconds")
    try:
        rows = fetch_fn()
    except Exception as e:  # noqa: BLE001
        print(f"[watch] 일정 수집 실패 — 임박 검사 건너뜀: {e}", file=sys.stderr)
        return
    sheet_min, plain_min, allday_at = _settings()
    plain_min = max(plain_min, WINDOW_MIN)
    near = [(e["id"], e["start_iso"]) for e in soon_events(rows, at, plain_min)]   # 지금 알림의 창 — 종일 일정은 안 든다
    quiet = _quiet(at)
    down = False
    for ev in soon_events(rows, at, max(sheet_min, plain_min)) + allday_events(rows, at, allday_at):
        got = None
        if not down:
            try:
                got = ask(ev)
            except Unreachable:
                down = True
            except Exception as e:  # noqa: BLE001 — 어떤 실패에도 지금 알림은 간다
                print(f"[watch] 지난번 이야기를 못 물었다: {type(e).__name__}", file=sys.stderr)
        got = got or {}
        if got.get("told"):
            continue
        last_call = (ev["id"], ev["start_iso"]) in near
        if got.get("state") == "made" and got.get("url") and (last_call or not quiet):
            sent, gate = _send_sheet(detail, ev, got["url"])
            if sent or gate not in ("", "quiet"):     # 사람이 끈 것과 dedup 은 다시 내 봐야 막힌 행만 쌓인다
                told(ev)
        elif last_call:
            _send(emit, ev, title=f"🕒 곧 시작: {ev['title']}", body=ev["when"], url="/assist",
                  gist=f"곧 시작 — {ev['when']}")


def calendar_tick(now):
    """일정 임박 알림 한 회차(tick `calendar`). `now`(epoch)는 쓰지 않는다 — 임박 창은 벽시계 ISO 로 잰다."""
    import assist
    check_calendar(assist.fetch_calendar_soon)
