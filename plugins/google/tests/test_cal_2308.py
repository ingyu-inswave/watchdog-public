"""달력 판 3(이슈 #2308, 시안 `specs/2026-12-03-console-all-screens-mockups/A/decisions.md` 판단 10·11·12·18).

- 조작 줄에 채운 단추가 없다 — 앞·뒤·오늘·칸 크기는 테두리 단추, 월·주·일은 나눔 단추, 업무·개인·이슈·완료는 거르기 칩.
- 범례·칸 안 블록의 표지는 MSR 아이콘이다(`flag` 는 폰트 재생성으로 들어왔다).
- 폰 「일」 보기는 그날 항목을 두 줄 행으로, 날짜 옮기기는 판의 날짜 칸이다(칸 끌기와 같은 서버 길).
- 폰에서 고른 보기는 기기에 기억한다(`cal.view` 서버 설정은 데스크톱 몫).
"""
import os
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page  # noqa: E402
import icon_scan  # noqa: E402
import tracker  # noqa: E402

TODAY = "2026-08-24"


def _nav(html):
    return html[html.index('<div class="card calnav"'):html.index('class="calkey"')]


def _filled(nav):
    """조작 줄의 채운 단추 — 셸의 `.btn`(accent 바탕) 중 `ghost` 가 아닌 것."""
    return [c for c in re.findall(r'class="([^"]*)"', nav)
            if re.search(r"\bbtn\b", c) and "ghost" not in c]


def test_control_row_has_no_filled_button_in_any_view():
    for view in ("month", "week", "day"):
        nav = _nav(calendar_page.render_page("T", view_raw=view, today=TODAY))
        assert _filled(nav) == [], view
        assert 'class="btn' not in nav, view                    # 셸 단추 꼴을 아예 안 쓴다
        assert nav.count('class="ob ib') == 2 + 3                # 앞·뒤 + 칸 크기 셋(아이콘 테두리 단추)
        assert '<span class="cseg" role="group" aria-label="보기">' in nav


def test_zoom_group_is_labelled_and_each_button_named():
    nav = _nav(calendar_page.render_page("T", view_raw="week", today=TODAY))
    z = nav[nav.index('class="ztools"'):]
    assert 'role="group" aria-label="칸 크기"><span class="zlab">칸 크기</span>' in z
    for ic, word in (("remove", "칸 크기 좁히기"), ("add", "칸 크기 넓히기"), ("restart_alt", "칸 크기 되돌리기")):
        assert re.search(rf'title="{word}" aria-label="{word}"><span class="msr" aria-hidden="true">{ic}</span>', z), ic


def test_arrows_are_outlined_chevrons_named_by_view_unit():
    for view, unit in (("month", "달"), ("week", "주"), ("day", "날")):
        nav = _nav(calendar_page.render_page("T", view_raw=view, today=TODAY))
        assert f'aria-label="앞 {unit}"><span class="msr" aria-hidden="true">chevron_left</span>' in nav
        assert f'aria-label="다음 {unit}"><span class="msr" aria-hidden="true">chevron_right</span>' in nav
        assert "◀" not in nav and "▶" not in nav


def test_source_chips_on_carry_check_and_sel_bg():
    html = calendar_page.render_page("T", view_raw="month", today=TODAY, src_raw="work,issue")
    nav = _nav(html)
    on = re.findall(r'<a class="fc on"[^>]*><span class="msr" aria-hidden="true">check</span>([^<]+)</a>', nav)
    off = re.findall(r'<a class="fc"[^>]*>([^<]+)</a>', nav)
    assert on == ["업무", "이슈"] and off == ["개인", "완료"]
    css = calendar_page._CSS
    assert ".calnav .fc.on{background:var(--sel-bg)" in css
    assert ".calnav .cseg a.on{background:var(--sel-bg)" in css


def test_legend_uses_msr_icons_and_no_glyphs():
    html = calendar_page.render_page("T", view_raw="month", today=TODAY)
    key = html[html.index('<p class="calkey">'):html.index("</p>", html.index('<p class="calkey">'))]
    icons = re.findall(r'<span><span class="msr" aria-hidden="true">([a-z_]+)</span>([^<]+)</span>', key)
    assert icons == [("event", "일정"), ("schedule", "약속"), ("history", "밀린 마감"), ("flag", "마감"),
                     ("check_circle", "완료")]
    assert not re.search("[◆●↷○✓⊘↺◀▶]", key)


def test_grid_blocks_carry_the_same_icons_as_the_legend():
    conn = tracker.connect()
    tracker.create(conn, "마감 있는 일", due="2026-08-26", size="M")
    conn.close()
    html = calendar_page.render_page("T", view_raw="month", today=TODAY)
    assert re.search(r'class="ev ev-du"[^>]*><i class="g"><span class="msr" aria-hidden="true">flag</span></i>', html)
    i = html.index('class="calgrid')
    grid = html[i:html.index("<script", i)]
    assert not re.search("[◆●↷○✓⊘↺]", grid)


def test_flag_is_in_the_font_subset_and_seen_by_the_scan():
    names = {ln.strip() for ln in open(icon_scan.MANIFEST, encoding="utf-8") if ln.strip() and not ln.startswith("#")}
    assert {"flag", "event_busy", "call_split", "pause_circle", "filter_list"} <= names
    used = icon_scan.scan_sources()
    assert "flag" in used and "event_busy" in used


# ── 폰 「일」 보기 ──────────────────────────────────────────────────────────

def _day(src_raw=""):
    conn = tracker.connect()
    a = tracker.create(conn, "오늘 마감", due=TODAY, size="M")
    b = tracker.create(conn, "날짜 없는 일", size="M")
    conn.close()
    return a, b, calendar_page.render_page("T", view_raw="day", today=TODAY, src_raw=src_raw)


def test_day_view_renders_two_line_rows_with_a_date_input_in_the_panel():
    a, b, html = _day()
    rows = html[html.index('<section class="card calrows"'):html.index("</section>")]
    # 그날 마감 행 — 아이콘 flag · 제목 · 꼬리 「마감」, 행 안에 보이는 단추·폼은 0(동작은 숨은 .rp-acts)
    row = rows[rows.index(f'data-key="cal-due-{a}"'):]
    row = row[:row.index('<div class="rp-row', 1) if '<div class="rp-row' in row[1:] else len(row)]
    assert '<span class="msr" aria-hidden="true">flag</span>' in row
    assert f'<div class="rp-t">#{a} 오늘 마감</div><div class="rp-tail">마감</div>' in row
    acts = row[row.index('<div class="rp-acts" hidden>'):]
    assert f'<form class="caldate" method="post" action="/issues/{a}/date">' in acts
    assert '<input type="date" name="date" value="2026-08-24" required>' in acts
    assert 'name="field" value="due"' in acts and 'name="back" value="/calendar?view=day&amp;off=0"' in acts
    assert "data-rp-primary" not in rows                     # 달력 판엔 채운 주 단추가 없다(점검표 8)


def _row_of(rows, key):
    i = rows.index(f'data-key="{key}"')
    j = rows.find('<div class="rp-row', i)
    return rows[i:j if j > 0 else len(rows)]


def test_day_view_done_and_rolled_rows_get_no_date_form():
    """완료·밀린 마감 표지는 `_from_mark` 가 일부러 `url` 을 비운다 — 그 앵커는 `due` 가 아니라(`done_at`·오늘 칸) 날짜를 저장하면
    진짜 마감을 덮어쓴다. 판의 날짜 칸도 같은 조건(`url` 이 있을 때만)이어야 한다(리뷰 Important 1)."""
    conn = tracker.connect()
    rolled = tracker.create(conn, "밀린 일", due="2026-08-20", size="M")
    done = tracker.create(conn, "끝난 일", due="2026-08-10", size="M")
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (TODAY + "T09:00:00", done))
    conn.commit()
    conn.close()
    html = calendar_page.render_page("T", view_raw="day", today=TODAY)
    rows = html[html.index('<section class="card calrows"'):html.index("</section>")]
    for key in (f"cal-roll-{rolled}", f"cal-done-{done}"):
        row = _row_of(rows, key)
        assert "caldate" not in row and 'type="date"' not in row, key
        assert "이슈 열기" in row, key


def test_day_view_undated_rows_say_pick_in_panel():
    _a, b, html = _day()
    rows = html[html.index('<section class="card calrows"'):html.index("</section>")]
    assert '<h3 class="calrows-h">마감 미지정 1</h3>' in rows
    row = rows[rows.index(f'data-key="cal-undated-{b}"'):]
    assert f'<div class="rp-tail">{calendar_page.DAY_UNDATED_TAIL}</div>' in row
    assert calendar_page.DAY_UNDATED_TAIL == "눌러서 판에서 마감 날짜를 고른다"
    assert f'action="/issues/{b}/date"' in row and '<input type="date" name="date" value="" required>' in row


def test_day_rows_show_only_on_phone_and_hide_grid_there():
    css = calendar_page._CSS
    assert ".calrows{display:none}" in css
    phone = css[css.index("@media (max-width:1179px) and (pointer:coarse){"):]
    assert ".calday .calrows{display:block}" in phone
    assert ".calday .cal .calmain,.calday .cal .caltray{display:none}" in phone
    _a, _b, html = _day()
    assert html.index('<div class="calday">') < html.index('<section class="card calrows"') < html.index('<div class="cal" data-token')
    assert "esqRowPanel" in html                             # 행 → 판 부품이 실린다(폰 시트·데스크톱 판)


def test_non_day_views_render_no_rows():
    for view in ("month", "week"):
        html = calendar_page.render_page("T", view_raw=view, today=TODAY)
        assert 'class="card calrows"' not in html and '<div class="calday">' not in html


def test_day_rows_date_move_uses_the_existing_write_path_and_saves():
    """판의 날짜 폼은 칸 끌기와 같은 `POST /issues/<번호>/date` 다 — 관제소 트래커만 바꾸고 구글로 나가지 않는다."""
    import issues
    a, _b, _html = _day()
    code, _body, loc = issues.handle_date(a, {"field": ["due"], "date": ["2026-08-27"], "token": ["T"],
                                             "back": ["/calendar?view=day&off=0"]})
    assert code == 302 and loc == "/calendar?view=day&off=0"
    conn = tracker.connect()
    assert tracker.get(conn, a)["due"] == "2026-08-27"
    conn.close()


def test_google_events_have_no_date_move_line():
    conn = tracker.connect()
    conn.execute("INSERT INTO cal_event(id, cal_id, title, start_at, end_at, allday, deleted) "
                 "VALUES('ev1','c','회의','2026-08-24T10:00:00+09:00','2026-08-24T11:00:00+09:00',0,0)")
    conn.commit()
    conn.close()
    html = calendar_page.render_page("T", view_raw="day", today=TODAY)
    rows = html[html.index('<section class="card calrows"'):html.index("</section>")]
    row = rows[rows.index('data-key="cal-ev-ev1"'):]
    assert '<div class="rp-tail">10:00~11:00' in row
    assert "caldate" not in row and "일정 열기" in row


def test_phone_view_memory_script_is_first_and_swaps_to_the_server_built_phone_href():
    html = calendar_page.render_page("T", view_raw="week", today=TODAY)
    js = calendar_page._phone_view_js("week")
    assert js in html and html.index(js) < html.index('<div class="card calnav"')
    assert "(max-width:1179px) and (pointer:coarse)" in js          # 폰 판정은 web/sheet.js·rowpanel 과 같은 질의
    assert calendar_page.PHONE_VIEW_KEY in js and "CUR='week'" in js
    assert "v='day'" in js                                          # 기억이 없으면 「일」
    assert "q.has('view')" in js                                    # 주소에 보기가 있으면 그대로
    # 폰은 서버 기억(cal.view)을 안 덮는다 — 나눔 단추를 누르면 서버가 지은 폰 주소로 바꿔 낀다(리뷰 Important 2)
    assert "a.setAttribute('href',a.getAttribute('data-phone-href'));" in js
    sheet = open(os.path.join(os.path.dirname(calendar_page.__file__), "..", "..", "web", "sheet.js"),
                 encoding="utf-8").read()
    assert "(max-width:1179px) and (pointer:coarse)" in sheet


def test_segment_phone_href_is_the_same_view_without_remember():
    """나눔 단추의 폰 주소는 데스크톱 주소에서 `remember=1` 만 뺀 것이다 — 폰에서 고른 보기가 서버 `cal.view` 로 저장되지 않는다."""
    html = calendar_page.render_page("T", view_raw="month", today=TODAY, src_raw="work,issue")
    segs = re.findall(r'<a data-seg="(\w+)"[^>]* href="([^"]+)" data-phone-href="([^"]+)"', html)
    assert [v for v, _h, _p in segs] == ["month", "week", "day"]
    for v, desk, phone in segs:
        assert "remember=1" in desk and "remember=1" not in phone, v
        assert desk.replace("&remember=1", "") == phone, v
    # 폰 주소로 연 화면은 서버 설정을 바꾸지 않는다(데스크톱 주소는 바꾼다)
    phone_view = segs[1][2]
    q = dict(kv.split("=", 1) for kv in phone_view.split("?", 1)[1].split("&"))
    calendar_page.render_page("T", view_raw=q["view"], today=TODAY, remember_raw=q.get("remember", ""))
    conn = tracker.connect()
    assert tracker.setting_get(conn, "cal.view", "") == ""
    conn.close()
