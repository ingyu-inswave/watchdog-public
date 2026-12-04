"""화면 감사 3회차(#760) 이슈 쪽 — 달력과 로드맵 외부 일정 건, google 플러그인 몫(판 G #1022).

`tests/test_ux_r3_iss.py` 의 G3-1·12·21·22·24(`/calendar`)와 G3-28(로드맵 외부 일정 마커)을 옮겼다."""
import datetime

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page as C  # noqa: E402
import roadmap  # noqa: E402
import roadmap_cal  # noqa: E402
import tracker  # noqa: E402
from helpers import css_rule  # noqa: E402


# ── G3-1 달력 머리 카드 알약 ────────────────────────────────────────────

def test_g3_1_calnav_title_does_not_reserve_55_percent():
    # 이슈 #2308 판 3 — 범위 제목은 `.card-head .card-title` 이 아니라 조작 줄의 `.crange` 라 공용 55% 규칙이 안 걸린다.
    # 제목은 줄지 않고(잘리면 날짜를 못 읽는다) 조작 줄이 감긴다 — 보기·칸 크기가 다음 줄로 간다.
    html = C.render_page("TOK", view_raw="month", today="2026-09-24")
    assert 'class="card-title"' not in html[html.index('class="card calnav"'):html.index('class="calkey"')]
    assert "flex:1 0 auto" in css_rule(C._CSS, ".calnav .crange")
    assert "flex-wrap:wrap" in css_rule(C._CSS, ".calnav .ctool")


# ── G3-12·21·22·24 /calendar ────────────────────────────────────────────

def test_g3_12_empty_calendar_says_so_above_the_grid_with_a_next_step():
    html = C.render_page("TOK", view_raw="month", today="2026-09-24")
    assert html.count("이 창엔 일정이 없다") == 1
    i = html.index("이 창엔 일정이 없다")
    assert i < html.index('class="calwrap"')
    line = html[html.rindex("<p", 0, i):html.index("</p>", i)]
    assert "마감을 달면" in line
    assert 'href="/settings"' in line and "겹쳐보기" in line


def test_g3_12_calendar_with_items_has_no_empty_line():
    conn = tracker.connect()
    tracker.create(conn, "마감 있는 일", size="M", due="2026-09-25")
    conn.close()
    html = C.render_page("TOK", view_raw="month", today="2026-09-24")
    assert "이 창엔 일정이 없다" not in html


def test_g3_21_out_of_month_cells_keep_contrast():
    rule = css_rule(C._CSS, ".cell.out")
    assert "opacity" not in rule and "background:var(--surface-2)" in rule
    assert "color:var(--muted)" in css_rule(C._CSS, ".cell.out:not(.today) .dnum")


def test_g3_22_day_title_matches_month_and_week_notation():
    html = C.render_page("TOK", view_raw="day", today="2026-09-24")
    wd = C.WD[datetime.date(2026, 9, 24).weekday()]
    assert f'<b class="crange">2026.09.24 ({wd})</b>' in html
    assert '<b class="crange">2026-09-24</b>' not in html


def _tray_of(n):
    conn = tracker.connect()
    for i in range(n):
        tracker.create(conn, f"미지정 {i}", size="M")
    conn.close()
    html = C.render_page("TOK", view_raw="week", today="2026-09-02")
    i = html.index('<details class="card caltray fold-inline"')
    return html[i:html.index("</details>", i)]


def test_g3_24_tray_button_and_cut_do_not_contradict():
    tray = _tray_of(C.TRAY_MAX + 4)
    assert f"{C.TRAY_MAX - C.TRAY_SHOW}건 더 보기" in tray
    assert f"{C.TRAY_MAX + 4}건 중 앞선 {C.TRAY_MAX}건" in tray
    assert "전부 펼치기" not in tray and "전체 " not in tray


def test_g3_24_no_cut_line_when_everything_is_drawn():
    tray = _tray_of(C.TRAY_SHOW + 3)
    assert "3건 더 보기" in tray and "앞선" not in tray


# ── G3-28 /roadmap 외부 일정 ──────────────────────────────────────────────

def test_g3_28_external_markers_sit_at_day_centre():
    start = datetime.date(2026, 9, 14)
    end = start + datetime.timedelta(weeks=roadmap.WEEKS)
    days = (end - start).days
    html = roadmap_cal._cal_track({0: ["가", "나"], 3: ["다"]}, start, end)
    for day in (0, 3):
        left = f"left:{(day + 0.5) * 100.0 / days:.2f}%"
        assert f'<b class="cal" style="{left}"' in html, left
    assert f'<span class="caln" style="left:{50.0 / days:.2f}%"' in html
