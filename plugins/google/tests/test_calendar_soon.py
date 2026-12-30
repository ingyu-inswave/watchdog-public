"""일정 임박 알림(google 의 `calendar` tick, `cal_soon`) — 5분 tick 이 15분 안에 시작하는 일정을 한 번 알린다.

판 G(#1022)가 home 의 `watch` 에서 옮겨 왔다. 일정 수집은 `assist.fetch_calendar_soon` 이다. 수집 실패는
감시를 막지 않는다."""
import http.client
import io
import json
import urllib.error

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import cal_soon  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402 — 켜진 플러그인의 라우트와 표를 싣는다
import defaults  # noqa: E402
import notify  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402


CAL_ROWS = [
    {"when": "2026-08-21 14:10 ~ 15:00", "title": "주간회의",
     "place": "", "id": "ev1"},
    {"when": "2026-08-21 18:00 ~ 19:00", "title": "먼 회의",
     "place": "", "id": "ev2"},
    {"when": "2026-08-21 종일", "title": "휴가", "place": "", "id": "ev3"},
    {"when": "2026-08-21 13:00 ~ 13:30", "title": "지난 회의",
     "place": "", "id": "ev4"},
]


def test_soon_events_picks_only_the_window():
    got = cal_soon.soon_events(CAL_ROWS, "2026-08-21T14:00:00", lead_min=15)
    assert [e["title"] for e in got] == ["주간회의"]


def test_soon_events_excludes_allday():
    """종일 일정엔 '임박'이라는 개념이 없다."""
    rows = [r for r in CAL_ROWS if r["id"] == "ev3"]
    assert cal_soon.soon_events(rows, "2026-08-21T09:00:00", lead_min=15) == []


def test_soon_events_requires_a_range_marker():
    """`~` 가 없는 행은 종일이다 — **파싱이 되더라도** 임박으로 치지 않는다.

    위 종일 테스트만으론 `~` 가드를 못 잰다: `2026-08-21 종일` 은 가드를
    지워도 strptime 이 막아 결과가 같다(2026-08-21 변이 M13 이 GREEN 으로
    드러냈다). 파싱은 되는데 범위 표식만 없는 행이 그 줄을 실제로 물린다."""
    rows = [{"when": "2026-08-21 14:10", "title": "표식 없음",
             "place": "", "id": "n"}]
    assert cal_soon.soon_events(rows, "2026-08-21T14:00:00", lead_min=15) == []


def test_soon_events_boundary_is_inclusive_at_lead():
    """정확히 15분 전은 안에 든다 — 밖으로 두면 5분 tick 이 한 칸을 통째로 흘린다."""
    rows = [{"when": "2026-08-21 14:15 ~ 15:00", "title": "경계",
             "place": "", "id": "b"}]
    assert len(cal_soon.soon_events(rows, "2026-08-21T14:00:00", lead_min=15)) == 1


def test_soon_events_ignores_unparsable_when():
    rows = [{"when": "언젠가", "title": "깨진 행", "place": "", "id": "x"}]
    assert cal_soon.soon_events(rows, "2026-08-21T14:00:00", lead_min=15) == []


def test_check_calendar_dedup_key_includes_start(desk):
    desk.tick(CAL_ROWS, "14:00", day="2026-08-21")
    assert [a["dedup"] for a in desk.sent] == ["cal:ev1:2026-08-21T14:10:00"]


def test_check_calendar_survives_fetch_failure():
    """gcal 이 죽어도 감시 본체를 막지 않는다."""
    def boom():
        raise RuntimeError("venv 없음")
    emitted = []
    cal_soon.check_calendar(boom, now="2026-08-21T14:00:00",
                         emit_fn=lambda **kw: emitted.append(kw))
    assert emitted == []


def test_calendar_tick_asks_the_soon_calendar(monkeypatch):
    import assist
    called = []
    monkeypatch.setattr(assist, "fetch_calendar_soon", lambda: called.append(1) or [])
    cal_soon.calendar_tick(1781478000)
    assert called == [1]


# ── 고객 일정의 「지난번 이야기」(이슈 #20789) ───────────────────────────

def ev_row(eid="ev1", title="가온 단말 교체 점검", when="2026-12-29 14:00 ~ 15:00", place="3층"):
    return {"when": when, "title": title, "place": place, "id": eid}


def allday_row(day="2026-12-29", **over):
    return ev_row(when=f"{day} (종일)", **over)


MADE = {"ok": True, "state": "made", "url": "/assist/meet/ev1"}
NONE = {"ok": True, "state": "none", "url": "/assist/meet/ev1"}


class Desk:
    """콘솔 대역 — `answer` 는 `make` 의 답(None 이면 못 닿음)이고, 알린 때를 적으면 다음 답부터 `told` 다. `real` 이면 알림은
    진짜 `notify.emit`·`emit_detail` 로 회차의 때에 낸다."""

    def __init__(self):
        self.answer, self.asked, self.marked, self.sent, self.real = NONE, [], [], [], False

    def ask(self, ev):
        self.asked.append(ev["id"])
        if self.answer is None:
            raise cal_soon.Unreachable
        return dict(self.answer, told=(ev["id"], ev["start_iso"]) in self.marked)

    def told(self, ev):
        self.marked.append((ev["id"], ev["start_iso"]))

    def tick(self, rows, hm, day="2026-12-29"):
        at = f"{day}T{hm}" + ":00" * (len(hm) == 5)
        if self.real:
            emit, detail = (lambda **kw: notify.emit(now=at, **kw)), (lambda **kw: notify.emit_detail(now=at, **kw))
        else:
            emit = lambda **kw: self.sent.append(kw) or True
            detail = lambda **kw: self.sent.append(kw) or (True, "")
        cal_soon.check_calendar(lambda: rows, now=at, emit_fn=emit, detail_fn=detail)


@pytest.fixture
def desk(monkeypatch):
    got = Desk()
    monkeypatch.setattr(cal_soon, "ask", got.ask)
    monkeypatch.setattr(cal_soon, "told", got.told)
    return got


def _put(key, value):
    conn = tracker.connect()
    try:
        defaults.put(conn, key, value)
    finally:
        conn.close()


def _plain(a):
    return a["url"] == f"{config.OPS_SVC_BASE}/assist"


def test_customer_event_at_30_opens_sheet(desk):
    desk.answer = MADE
    desk.tick([ev_row()], "13:29")
    assert desk.asked == [] and desk.sent == []
    desk.tick([ev_row()], "13:30")
    assert [a["url"] for a in desk.sent] == [f"{config.OPS_SVC_BASE}/assist/meet/ev1"]
    assert desk.marked == [("ev1", "2026-12-29T14:00:00")]


def test_not_made_waits_until_15(desk):
    desk.tick([ev_row()], "13:30")
    assert desk.sent == []
    desk.tick([ev_row()], "13:45")
    assert desk.sent == [{
        "kind": "cal_soon", "title": "🕒 곧 시작: 가온 단말 교체 점검", "body": "2026-12-29 14:00 ~ 15:00",
        "url": f"{config.OPS_SVC_BASE}/assist", "tags": ["alarm_clock"], "dedup": "cal:ev1:2026-12-29T14:00:00",
        "about": "가온 단말 교체 점검", "gist": "곧 시작 — 2026-12-29 14:00 ~ 15:00"}]
    assert desk.marked == []


def test_console_down_still_alerts_at_15(desk):
    desk.answer = None
    desk.tick([ev_row()], "13:30")
    assert desk.sent == []
    desk.tick([ev_row()], "13:45")
    assert [_plain(a) for a in desk.sent] == [True]


def test_console_down_asks_once_per_round(desk):
    desk.answer = None
    rows = [ev_row("a"), ev_row("b"), ev_row("c")]
    desk.tick(rows, "13:45")
    assert desk.asked == ["a"] and [_plain(a) for a in desk.sent] == [True, True, True]
    desk.tick(rows, "13:50")
    assert desk.asked == ["a", "a"]


def test_made_event_is_not_told_twice(desk):
    desk.answer = MADE
    for hm in ("13:30", "13:35", "13:45"):
        desk.tick([ev_row()], hm)
    assert len(desk.sent) == 1


@pytest.mark.parametrize("key, value, hm", [("cal.lead_min", "45", "13:15"), ("premeet.lead_min", "60", "13:00")])
def test_bigger_lead_wins(desk, key, value, hm):
    _put(key, value)
    desk.answer = MADE
    desk.tick([ev_row()], hm)
    assert [a["url"] for a in desk.sent] == [f"{config.OPS_SVC_BASE}/assist/meet/ev1"]


@pytest.mark.parametrize("key, value, rows, rounds", [
    ("cal.lead_min", 5, [ev_row(when="2026-12-29 10:00 ~ 11:00")], ("09:54:52", "10:00:03")),
    ("premeet.allday_at", "11:58", [allday_row()], ("11:56:40", "12:01:45"))])
def test_a_window_as_wide_as_the_job_gap_still_catches_the_event(desk, key, value, rows, rounds):
    """5분 일은 300초를 조금 넘겨 돌고 도는 시각도 흔들린다 — 창이 딱 5분이면 두 회차 사이로 빠진다."""
    _put(key, value)
    desk.answer = MADE if key.startswith("premeet") else NONE
    for at in rounds:
        desk.tick(rows, at)
    assert len(desk.sent) == 1


@pytest.mark.parametrize("bad", [ValueError("토큰 파일의 깨진 글자"), {"ok": True, "state": "made"}])
def test_an_unforeseen_answer_costs_only_that_event(desk, monkeypatch, bad):
    """물음이 뜻밖에 지거나 주소 없는 답이 와도 15분 전 알림은 그 일정과 남은 일정 모두에 간다."""
    def ask(_ev):
        if isinstance(bad, Exception):
            raise bad
        return bad
    monkeypatch.setattr(cal_soon, "ask", ask)
    desk.tick([ev_row(), ev_row(eid="ev2")], "13:45")
    assert [_plain(a) for a in desk.sent] == [True, True]


@pytest.mark.parametrize("hm, sent", [("08:25", 0), ("08:30", 1), ("11:59", 1), ("12:00", 0)])
def test_allday_window(desk, hm, sent):
    desk.answer = MADE
    desk.tick([allday_row()], hm)
    assert len(desk.sent) == sent and len(desk.asked) == sent
    assert desk.marked == [("ev1", "2026-12-29T00:00:00")][:sent]


def test_allday_skips_started_yesterday_blank_time_and_no_sheet(desk):
    desk.answer = MADE
    desk.tick([allday_row(day="2026-12-28")], "08:30")         # 여러 날짜리의 둘째 날
    _put("premeet.allday_at", "")
    desk.tick([allday_row()], "08:30")
    assert desk.asked == [] and desk.sent == []
    _put("premeet.allday_at", "08:30")
    desk.answer = NONE
    desk.tick([allday_row()], "08:30")
    assert desk.asked == ["ev1"] and desk.sent == []


@pytest.mark.parametrize("row, hm, text", [
    (ev_row(), "13:30", "14:00 시작 · 3층"), (ev_row(place=""), "13:30", "14:00 시작"),
    (allday_row(), "08:30", "오늘 종일 · 3층"), (allday_row(place=""), "08:30", "오늘 종일")])
def test_text_has_only_title_time_place(desk, row, hm, text):
    desk.answer = dict(MADE, subject="메일 제목", todo="할 일의 글")
    desk.tick([row], hm)
    [a] = desk.sent
    assert (a["title"], a["about"], a["body"], a["gist"]) == (row["title"], row["title"], text, text)
    assert "메일 제목" not in str(a) and "할 일의 글" not in str(a)


def test_same_dedup_key(desk):
    desk.tick([ev_row()], "13:45")
    desk.answer = MADE
    desk.tick([ev_row()], "13:50")
    assert [a["dedup"] for a in desk.sent] == ["cal:ev1:2026-12-29T14:00:00"] * 2


def test_unreadable_db_still_alerts_at_15(desk, monkeypatch):
    def locked(*a, **k):
        raise OSError("database is locked")
    monkeypatch.setattr(tracker, "connect", locked)
    desk.tick([ev_row()], "13:45")
    assert [_plain(a) for a in desk.sent] == [True]


def _console(monkeypatch, reply):
    """`cli_request` 대역 — `reply` 가 예외면 던지고 바이트면 답 본문이다. 부른 길을 돌려준다."""
    calls = []

    def answer(name, path, **kw):
        calls.append(path)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)
    monkeypatch.setattr(config, "cli_token", lambda: ("tok", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", answer)
    return calls


def _refused(code):
    return urllib.error.HTTPError("http://x", code, "no", {}, None)


@pytest.mark.parametrize("reply", [b"<html>", b"[1]", b'"made"', b"null", _refused(400), _refused(500)])
def test_an_unusable_answer_folds_to_none_and_the_round_goes_on(monkeypatch, reply):
    calls = _console(monkeypatch, reply)
    assert cal_soon.ask(dict(ev_row(), start_iso="2026-12-29T14:00:00")) is None
    del calls[:]
    sent = []
    cal_soon.check_calendar(lambda: [ev_row("a"), ev_row("b"), ev_row("c")], now="2026-12-29T13:45:00",
                            emit_fn=lambda **kw: sent.append(kw) or True)
    assert len(calls) == 3 and [_plain(a) for a in sent] == [True] * 3


@pytest.mark.parametrize("reply", [TimeoutError("late"), urllib.error.URLError("refused"), http.client.BadStatusLine("x")])
def test_unreachable_console_is_asked_once(monkeypatch, reply):
    calls = _console(monkeypatch, reply)
    sent = []
    cal_soon.check_calendar(lambda: [ev_row("a"), ev_row("b"), ev_row("c")], now="2026-12-29T13:45:00",
                            emit_fn=lambda **kw: sent.append(kw) or True)
    assert len(calls) == 1 and [_plain(a) for a in sent] == [True] * 3
    cal_soon.told(dict(ev_row(), start_iso="2026-12-29T14:00:00"))      # 적지 못해도 던지지 않는다


def test_ask_without_token_does_not_call(monkeypatch):
    monkeypatch.setattr(config, "cli_token", lambda: ("", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: pytest.fail("토큰 없이 불렀다"))
    assert cal_soon.ask(dict(ev_row(), start_iso="2026-12-29T14:00:00")) is None


@pytest.mark.parametrize("lead, before, at", [("10", "13:45", "13:50"), ("45", "13:10", "13:15")])
def test_event_without_sheet_follows_cal_lead(desk, lead, before, at):
    _put("cal.lead_min", lead)
    desk.tick([ev_row()], before)
    assert desk.sent == []
    desk.tick([ev_row()], at)
    assert [_plain(a) for a in desk.sent] == [True]


# ── 진짜 알림 길 — 조용한 시간과 발송 실패 ─────────────────────────────

@pytest.fixture
def sink(desk, monkeypatch):
    """알림은 진짜 `notify.emit` 을 지나고 발송만 대역이다. `ok` 에 앞으로의 발송 결과를 적는다(비면 성공)."""
    class Sink:
        notes, ok = [], []

        def send(self, note):
            self.notes.append(note)
            return self.ok.pop(0) if self.ok else True
    got = Sink()
    monkeypatch.setattr(notify, "_dispatch", got.send)
    desk.real, desk.answer = True, MADE
    return got


def _gates():
    conn = tracker.connect()
    try:
        return [r[0] for r in conn.execute("SELECT gate FROM notification WHERE kind='cal_soon' ORDER BY id")]
    finally:
        conn.close()


def _early(start="07:50"):
    return ev_row(when=f"2026-12-29 {start} ~ 09:00")


def test_failed_send_is_retried_next_round(desk, sink):
    sink.ok = [False]
    desk.tick([ev_row()], "13:30")
    assert desk.marked == []
    desk.tick([ev_row()], "13:35")
    desk.tick([ev_row()], "13:40")
    assert len(sink.notes) == 2 and desk.marked == [("ev1", "2026-12-29T14:00:00")]


def test_failing_sheet_sends_keep_one_row(desk, sink):
    sink.ok = [False, False, False]
    for hm in ("08:30", "08:35", "08:40"):
        desk.tick([allday_row()], hm)
    assert len(sink.notes) == 3 and _gates() == [""] and desk.marked == []
    for hm in ("08:45", "08:50"):
        desk.tick([allday_row()], hm)
    assert len(sink.notes) == 4 and _gates() == [""] and desk.marked == [("ev1", "2026-12-29T00:00:00")]
    conn = tracker.connect()
    try:
        assert [r[0] for r in conn.execute("SELECT sent FROM notification WHERE kind='cal_soon'")] == [1]
    finally:
        conn.close()


def test_quiet_hours_hold_the_early_sheet_without_a_row(desk, sink):
    for hm in ("07:20", "07:25"):
        desk.tick([_early()], hm)
    assert sink.notes == [] and _gates() == [] and desk.marked == []
    for hm in ("07:35", "07:40"):
        desk.tick([_early()], hm)
    assert [n["url"] for n in sink.notes] == [f"{config.OPS_SVC_BASE}/assist/meet/ev1"] and _gates() == [""]


def test_quiet_hours_inside_cal_lead_stay_as_before(desk, sink):
    desk.tick([_early("07:40")], "07:25")
    assert sink.notes == [] and _gates() == ["quiet"] and desk.marked == []


def test_allday_sheet_waits_for_quiet_to_end(desk, sink):
    _put("premeet.allday_at", "07:00")
    for hm in ("07:00", "07:25"):
        desk.tick([allday_row()], hm)
    assert sink.notes == [] and _gates() == []
    for hm in ("07:30", "07:35"):
        desk.tick([allday_row()], hm)
    assert len(sink.notes) == 1 and _gates() == [""]


@pytest.mark.parametrize("key, value, gate", [("notify.mute_kinds", "cal_soon", "mute"),
                                              ("notify.lane.result", "inbox", "lane")])
def test_a_persons_own_choice_settles_the_sheet_in_one_row(desk, sink, key, value, gate):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, key, value)
    finally:
        conn.close()
    for hm in ("08:30", "08:35", "08:40"):
        desk.tick([allday_row()], hm)
    assert sink.notes == [] and _gates() == [gate] and desk.marked == [("ev1", "2026-12-29T00:00:00")]


def test_an_already_sent_plain_alert_settles_the_sheet(desk, sink):
    desk.answer = None
    desk.tick([ev_row()], "13:45")
    desk.answer = MADE
    for hm in ("13:50", "13:55"):
        desk.tick([ev_row()], hm)
    assert len(sink.notes) == 1 and _gates() == ["", "dedup"] and desk.marked == [("ev1", "2026-12-29T14:00:00")]


def test_unreadable_quiet_hours_count_as_not_quiet(desk, monkeypatch):
    def broken(*a, **k):
        raise ValueError("설정")
    monkeypatch.setattr(notify, "load_pref", broken)
    desk.answer = MADE
    desk.tick([_early()], "07:20")
    assert len(desk.sent) == 1


# ── 콘솔의 두 라우트 ─────────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as lc:
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        monkeypatch.setenv("WATCHDOG_OPS", lc.base)
        yield lc


def test_make_and_told_routes(live):
    ev = dict(ev_row(title="점심 약속"), start_iso="2026-12-29T14:00:00")     # 고객이 없어 메일을 안 받는다
    assert cal_soon.ask(ev) == {"ok": True, "state": "none", "url": "/assist/meet/ev1", "told": False}
    cal_soon.told(ev)
    assert cal_soon.ask(ev)["told"] is True


def test_meet_routes_need_token_and_readable_time(live):
    for path in ("/assist/meet/make", "/assist/meet/told"):
        assert (live.post(path, {})[0], live.post(path, {"token": ["틀림"]})[0]) == (403, 403)
    code, _loc, body = live.post("/assist/meet/make", {"token": ["tok"], "id": ["ev1"], "when": ["언젠가"]})
    assert code == 400 and json.loads(body) == {"ok": False, "error": "일정의 때를 못 읽었다"}
