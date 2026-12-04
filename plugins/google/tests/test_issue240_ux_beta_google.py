"""이슈 #240 E3 UX 감사 β 묶음 — 달력 건(E3-2·3·13), google 플러그인 몫(판 G #1022).

`tests/test_issue240_ux_beta.py` 의 달력 절을 옮겼다. 감사 표(docs/ux-audit-2026-09.md)의 행이 계약이고
픽셀은 라이브 게이트 `tests/live/ux-beta.mjs` 가 잰다. 블록 도우미(`_block`)는 핵심 파일 것을 쓴다."""
import datetime
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_grid  # noqa: E402
import calendar_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_issue240_ux_beta import _block  # noqa: E402


# ── E3-2 달력 머리 버튼 세 묶음 ─────────────────────────────────────────────

def test_e3_2_head_card_role_groups_in_mockup_order():
    """조작 줄(이슈 #2308 판 3 판단 10·18, 시안 `A/index.html#cal`) — 이동(앞 · 오늘 · 뒤) · 범위 제목 · 보기(월|주|일) ·
    칸 크기(좁히기·넓히기·되돌리기) 한 줄, 다음 줄에 보일 것(업무·개인·이슈·완료) 칩과 건수 꼬리."""
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    nav = html[html.index('class="card calnav"'):html.index('class="calkey"')]
    groups = re.findall(r'role="group" aria-label="([^"]+)"', nav)
    assert groups == ["이동", "보기", "칸 크기", "보일 것"]
    mv = nav[nav.index('aria-label="이동"'):nav.index('aria-label="보기"')]
    assert mv.index("chevron_left") < mv.index(">오늘</a>") < mv.index("chevron_right")
    assert 'aria-label="앞 달"' in mv and 'aria-label="다음 달"' in mv
    seg = nav[nav.index('aria-label="보기"'):nav.index('aria-label="칸 크기"')]
    assert [t for t in ("월", "주", "일") if f">{t}</a>" in seg] == ["월", "주", "일"]
    assert nav.index('class="crange"') < nav.index('aria-label="보기"')
    chips = nav[nav.index('aria-label="보일 것"'):]
    for lab in ("업무", "개인", "이슈", "완료"):
        assert f"{lab}</a>" in chips
    assert '<span class="ctail">0건</span>' in chips


def test_e3_2_css_segment_does_not_shrink_and_rows_wrap():
    css = calendar_page._CSS
    assert "flex:none" in _block(css, ".calnav .cseg{")
    assert "flex-wrap:wrap" in _block(css, ".calnav .ctool{")
    assert "flex-wrap:wrap" in _block(css, ".calnav .fchips{")


# ── E3-3 블록 제목 한 줄 + 말줄임 + title 전문 ──────────────────────────────

def test_e3_3_title_span_is_nowrap_and_block_ellipsis_holds():
    css = calendar_page._CSS
    assert "white-space:nowrap" in _block(css, ".ev .t{")
    ev = _block(css, ".ev{")
    assert "white-space:nowrap" in ev and "text-overflow:ellipsis" in ev
    assert "overflow:hidden" in ev
    # 트레이 칩은 같은 규칙 위에 inline 만 얹는다
    assert ".caltray .ev .t{display:inline}" in css


def test_e3_3_block_title_attribute_carries_full_text():
    it = {"kind": "due", "title": "아주 긴 제목 " * 8, "num": 7, "url": "",
          "field": "due", "date": "2026-08-24", "mid": "", "href": "/issues/7",
          "text": "본문 조각", "proj": ""}
    html = calendar_page._ev(it)
    assert f'title="마감 · {ui.esc(it["title"])}"' in html
    assert '<span class="t">본문 조각</span>' in html


# ── E3-13 종일 줄 완료 접이 ─────────────────────────────────────────────────

def test_e3_13_done_fold_is_gone_replaced_by_the_shared_cap():
    """E3-13 의 `cal_grid.done_fold` 는 **일반 칸 상한이 대체했다**(사용자 요청
    2026-09-02 — "월을 기준으로 주,일 쪽도 동일한 UI로. 월 혼자만 달라").
    되살리면 한 레인에 접이가 두 종류가 되어 그 요청이 깨진다."""
    assert not hasattr(cal_grid, "done_fold")
    assert "donefold" not in cal_grid.CSS.replace("`.donefold`", "")


def test_e3_13_week_lane_folds_by_the_same_cap_as_the_month_cell():
    """접이의 목적(완료가 레인을 키운다)은 그대로 지킨다 — 완료는 `by_day`
    정렬의 맨 뒤라 넘칠 때 **가장 먼저 접힌다**."""
    today = datetime.date.today()
    conn = tracker.connect()
    for i in range(6):
        x = tracker.create(conn, f"끝난 {i}", due=today.isoformat(), size="M")
        tracker.update(conn, x, state="done")
    tracker.create(conn, "열린 마감", due=today.isoformat(), size="M")
    conn.close()
    html = calendar_page.render_page(view_raw="week", today=today.isoformat(),
                                     token="TOK")
    lane = html[html.index('class="alllane"'):html.index('class="timewrap"')]
    # 월 칸과 같은 부품·같은 상수
    assert f'>+{7 - (calendar_page.CELL_SHOW - 1)}건</span>' in lane
    assert lane.count('class="evmore"') == 1
    # 열린 마감은 살아남고, 완료가 먼저 접힌다
    open_at = lane.index("열린 마감")
    assert " more" not in lane[:open_at].rsplit("<a", 1)[-1]
    assert lane.count(" more\"") + lane.count(" more\">") >= 1


def test_e3_13_lane_cap_hides_outer_element_both_shapes():
    """`.ev` 만 숨기면 완료/마감빼기 토글이 빈 줄로 남는다(월 칸과 같은 함정)."""
    css = cal_grid.CSS
    assert "display:none" in _block(css, ".alllane>div .ev.more,.alllane>div .evwrap.more{")
    assert "display:block" in _block(css, ".alllane>div.all .ev.more{")
    assert "display:flex" in _block(css, ".alllane>div.all .evwrap.more{")


def test_e3_13_month_view_is_untouched():
    today = datetime.date.today()
    conn = tracker.connect()
    x = tracker.create(conn, "끝난 것", due=today.isoformat(), size="M")
    tracker.update(conn, x, state="done")
    conn.close()
    html = calendar_page.render_page(view_raw="month", today=today.isoformat())
    assert "donefold" not in html


def test_e3_13_lane_chip_reuses_the_month_wiring():
    """칸이 이미 `data-cell` 을 달고 있어 위임 토글이 그대로 붙는다 — 레인 전용
    배선을 새로 만들면 두 벌이 갈린다."""
    today = datetime.date.today()
    conn = tracker.connect()
    for i in range(8):
        tracker.create(conn, f"레인 {i}", due=today.isoformat(), size="M")
    conn.close()
    html = calendar_page.render_page(view_raw="day", today=today.isoformat(),
                                     token="TOK")
    lane = html[html.index('class="alllane"'):html.index('class="timewrap"')]
    assert "data-cell-more" in lane and 'data-cell="' in lane
    assert "classList.toggle('all')" in html
