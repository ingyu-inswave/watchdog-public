"""일정 임박 알림(google 의 `calendar` tick, `cal_soon`) — 5분 tick 이 15분 안에 시작하는 일정을 한 번 알린다.

판 G(#1022)가 home 의 `watch` 에서 옮겨 왔다. 일정 수집은 `assist.fetch_calendar_soon` 이다. 수집 실패는
감시를 막지 않는다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_soon  # noqa: E402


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


def test_check_calendar_dedup_key_includes_start():
    emitted = []
    cal_soon.check_calendar(lambda: CAL_ROWS, now="2026-08-21T14:00:00",
                         emit_fn=lambda **kw: emitted.append(kw))
    assert len(emitted) == 1
    assert emitted[0]["dedup"] == "cal:ev1:2026-08-21T14:10:00"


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
