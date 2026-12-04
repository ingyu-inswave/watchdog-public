"""이슈 #240 D — 달력 트레이 하단 접이 + 마감 해제.

브라우저 없이 잴 수 있는 것만 잰다(마크업·CSS 문자열·서버 계약). 접힘·드롭
타깃·문서 높이는 `plugins/google/live/calendar-drag.mjs`·`calendar-width.mjs` 가 재고,
변경 전 기준선은 `evidence/2026-09-02-cal-tray/baseline.md` 다.
"""
import re
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page as C  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402
from helpers import css_rule  # noqa: E402

TODAY = "2026-09-02"
CARD = '<details class="card caltray fold-inline" open'


def _seed(n_undated, due=None, promised=None, done=False):
    conn = tracker.connect()
    ids = [tracker.create(conn, f"미지정 {i}", size="M") for i in range(n_undated)]
    extra = None
    if due or promised:
        extra = tracker.create(conn, "날짜 있는 일", due=due, promised=promised, size="M")
        if done:
            tracker.update(conn, extra, state="done")
    conn.close()
    return ids, extra


def _tray(html):
    i = html.index(CARD)
    return html[i:html.index("</details>", i) + len("</details>")]


class TestTrayFold:
    """**월 뷰엔 트레이가 없다**(2026-09-02 사용자 요청) — 접이 계약은 그대로라
    주 뷰에서 잰다. 월 뷰에 없다는 사실 자체는 `TestTrayHiddenInMonth` 가 잰다."""

    def test_tray_is_an_open_details_below_the_grid(self):
        """기본 **열림**이다 — 접힘 상태는 localStorage 가 아니라 details 기본값
        하나뿐(폰·PC 동일). summary 알약이 전체 건수를 말한다."""
        _seed(3)
        html = C.render_page("TOK", view_raw="week", today=TODAY)
        tray = _tray(html)
        assert tray.startswith(CARD)
        assert "<summary>" in tray and "마감 미지정" in tray
        assert 'class="pill warn">3건' in tray
        assert 'data-tray-total="3"' in tray
        # 그리드(본판) 뒤에 온다 — 열이 아니라 행이라는 것은 CSS 가 말하고,
        # 순서는 마크업이 말한다.
        assert html.index('class="calmain"') < html.index(CARD)

    def test_only_tray_show_chips_are_visible_rest_are_prerendered_hidden(self):
        ids, _ = _seed(C.TRAY_SHOW + 3)
        html = C.render_page("TOK", view_raw="week", today=TODAY)
        tray = _tray(html)
        chips = re.findall(r'<a class="ev ev-du( more)?"', tray)
        assert len(chips) == C.TRAY_SHOW + 3          # 전부 그린다
        assert chips.count("") == C.TRAY_SHOW          # 보이는 것
        assert chips.count(" more") == 3               # 숨긴 것(미리 렌더)
        # 버튼은 더 보이는 수를 말한다(이슈 #760 G3-24 — 옛 「전부 펼치기(N건)」)
        assert "3건 더 보기" in tray
        assert "data-tray-more" in tray
        # 숨긴 칩도 끌 수 있는 같은 부품이다
        for i in ids:
            assert f'data-url="/issues/{i}/date"' in tray

    def test_no_expand_button_when_everything_fits(self):
        _seed(C.TRAY_SHOW)
        tray = _tray(C.render_page("TOK", view_raw="week", today=TODAY))
        assert "data-tray-more" not in tray and " more\"" not in tray

    def test_cut_notice_survives_the_fold(self):
        """조용한 절단 금지 — 「N건 더 보기」 뒤에도 잘림 문구는 남는다."""
        _seed(C.TRAY_MAX + 4)
        tray = _tray(C.render_page("TOK", view_raw="week", today=TODAY))
        # 문구는 「전체 중 앞선 N건」, 버튼은 숨긴 칩 수(이슈 #760 G3-24)
        assert f"{C.TRAY_MAX + 4}건 중 앞선 {C.TRAY_MAX}건" in tray
        assert f"{C.TRAY_MAX - C.TRAY_SHOW}건 더 보기" in tray
        assert tray.count('<a class="ev ev-du') == C.TRAY_MAX

    def test_whole_card_is_the_drop_target_not_a_cell(self):
        """표식은 칩 줄(28px)이 아니라 **카드**에 둔다 — 손가락 타깃이고, 사람은
        "트레이에" 놓지 줄을 겨누지 않는다(라이브 실측: 줄만 타깃이면 데스크톱
        레인이 놓을 자리를 못 찾았다)."""
        _seed(1)
        tray = _tray(C.render_page("TOK", view_raw="week", today=TODAY))
        assert tray.startswith(CARD) and ' data-tray-drop="1">' in tray.split(">")[0] + ">"
        assert tray.count("data-tray-drop") == 1
        assert "data-cell" not in tray
        assert "outline" in css_rule(C._CSS, ".caltray.drop")

    def test_no_scroll_container(self):
        """`_JS.edge()` 는 window 스크롤만 안다 — 트레이에 스크롤 축을 하나 더
        만들면 자동 스크롤이 그 상자를 못 굴린다."""
        for sel in (".caltray", ".caltray .trayrow"):
            body = css_rule(C._CSS, sel)
            assert "overflow" not in body and "max-height" not in body, body
        assert "display:none" in css_rule(C._CSS, ".caltray .ev.more")
        assert "inline-block" in css_rule(C._CSS, ".caltray .trayrow.all .ev.more")

    def test_expand_script_is_on_the_page(self):
        _seed(C.TRAY_SHOW + 1)
        html = C.render_page("TOK", view_raw="week", today=TODAY)
        assert "[data-tray-more]" in html and "classList.add('all')" in html


class TestUntogMiniForm:
    def _html(self, **kw):
        _seed(0, **kw)
        return C.render_page("TOK", view_raw="month", today=TODAY,
                             off_raw="0")

    def test_due_block_gets_a_clear_form(self):
        html = self._html(due="2026-09-10")
        m = re.search(r'<form class="evtog" method="post" action="/issues/(\d+)/date">'
                      r'(.*?)</form>', html)
        assert m, "마감 빼기 폼이 없다"
        f = m.group(2)
        assert 'name="field" value="due"' in f
        assert 'name="clear" value="1"' in f
        assert 'name="token" value="TOK"' in f
        assert ">event_busy</span>" in f and "마감 빼기" in f      # 글리프 ⊘ 대신 MSR(이슈 #2308 판 3)
        # 완료 토글과 같은 줄(.evwrap)에 형제로 선다
        assert re.search(r'<div class="evwrap"><a class="ev ev-du".*?</a>'
                         r'<form class="evtog"[^>]*/state">.*?</form>'
                         r'<form class="evtog"[^>]*/date">', html)

    def test_rolled_due_block_gets_it_too(self):
        html = self._html(due="2026-08-20")            # 오늘 칸의 ↷
        assert 'name="clear" value="1"' in html

    def test_promised_milestone_done_do_not(self):
        html = self._html(promised="2026-09-10")
        assert 'name="clear"' not in html
        html = self._html(due="2026-09-10", done=True)
        assert 'name="clear"' not in html
        conn = tracker.connect()
        pid = tracker.project_create(conn, "p1", "프로젝트")
        tracker.milestone_add(conn, pid, "이관 판", "2026-09-12")
        conn.close()
        html = C.render_page("TOK", view_raw="month", today=TODAY)
        assert 'name="clear"' not in html

    def test_tray_chips_have_no_forms(self):
        _seed(2)
        tray = _tray(C.render_page("TOK", view_raw="week", today=TODAY))
        assert "<form" not in tray


class TestTrayHiddenInMonth:
    """월 뷰는 달력만 낸다(2026-09-02 사용자 요청 — "월 뷰일 때는 마감 미지정
    안 보이게, 달력의 높이가 더 컸으면"). 그 166px 를 그리드가 되받아 칸이
    84 → CELL_MIN_PX 로 커졌다."""

    def test_month_view_has_no_tray(self):
        _seed(3)
        assert CARD not in C.render_page("TOK", view_raw="month", today=TODAY)

    def test_week_and_day_still_have_it(self):
        """기능을 없앤 게 아니라 월 뷰에서만 뺐다 — 마감 미지정을 칸으로 끌어
        날짜를 주는 경로(#130)가 주·일 뷰에 그대로 남아야 한다."""
        _seed(3)
        for v in ("week", "day"):
            html = C.render_page("TOK", view_raw=v, today=TODAY)
            assert CARD in html, v
            assert 'data-tray-drop="1"' in html, v

    def test_cell_height_and_cap_come_from_one_constant(self):
        """둘이 각각 박혀 있으면 칸을 키워도 상한이 안 따라와 확대가 빈 자리만
        키운다 — 높이가 정본이고 상한은 파생이다."""
        assert f"calc(var(--cz,1)*{C.CELL_MIN_PX}px)" in C._CSS
        assert "__CELL_MIN__" not in C._CSS
        assert C.CELL_SHOW == int((C.CELL_MIN_PX - C.CELL_CHROME_PX) // C.BLOCK_PX)


class TestDragHarnessClearBranch:
    def test_tray_branch_lives_after_cell_lookup_and_posts_clear(self):
        js = C._JS
        assert "function trayAt(x,y)" in js
        assert "closest('[data-tray-drop]')" in js
        assert "cellAt(x,y)||trayAt(x,y)" in js
        assert "hasAttribute('data-tray-drop')" in js
        assert "'&clear=1'" in js

    def test_only_dated_due_blocks_target_the_tray(self):
        """마일스톤(◆)도 제외다 — `field=due`·`data-date` 를 갖지만 주소가
        `/projects/<key>/milestone/date` 라 `clear=1` 을 모른다(400 → alert +
        reload, 독립 리뷰 Important 3). `data-mid` 가 그 표식이다."""
        js = C._JS
        assert ("if(!g||!g.date0||g.el.dataset.field!=='due'"
                "||g.el.dataset.mid)return null;") in js
        assert ("if(!s.date0||s.el.dataset.field!=='due'"
                "||s.el.dataset.mid)return;") in js

    def test_drag_start_opens_a_folded_tray(self):
        js = C._JS
        i = js.index("function begin()")
        body = js[i:js.index("function aim(", i)]
        assert "details.caltray" in body and "d.open=true" in body

    def test_cancel_stays_cancel(self):
        js = C._JS
        assert "window.addEventListener('pointercancel',cancel)" in js
        assert "window.addEventListener('pointercancel',drop)" not in js


class TestHandleDateClear:
    def _issue(self, **kw):
        conn = tracker.connect()
        iid = tracker.create(conn, "일감", size=kw.pop("size", "M"), **kw)
        conn.close()
        return iid

    def _get(self, iid):
        conn = tracker.connect()
        row = tracker.get(conn, iid)
        conn.close()
        return row

    def test_clear_due_nulls_it_and_answers_ok(self):
        iid = self._issue(due="2026-09-10", promised="2026-09-05")
        assert issues.handle_date(
            iid, {"field": ["due"], "clear": ["1"]}) == (200, "ok", "")
        row = self._get(iid)
        assert row["due"] is None and row["promised"] == "2026-09-05"

    def test_clear_promised(self):
        iid = self._issue(due="2026-09-10", promised="2026-09-05")
        assert issues.handle_date(
            iid, {"field": ["promised"], "clear": ["1"]})[0] == 200
        row = self._get(iid)
        assert row["promised"] is None and row["due"] == "2026-09-10"

    def test_exactly_one_of_date_delta_clear(self):
        iid = self._issue(due="2026-09-10")
        for form in ({"field": ["due"], "clear": ["1"], "date": ["2026-09-12"]},
                     {"field": ["due"], "clear": ["1"], "delta": ["1"]},
                     {"field": ["due"], "clear": ["1"], "date": ["2026-09-12"],
                      "delta": ["1"]},
                     {"field": ["due"]}):
            code, body, _ = issues.handle_date(iid, form)
            assert code == 400, form
            assert "<html" not in body
        assert self._get(iid)["due"] == "2026-09-10"   # 아무것도 안 바뀐다

    def test_unknown_field_and_missing_issue(self):
        iid = self._issue(due="2026-09-10")
        assert issues.handle_date(iid, {"field": ["title"], "clear": ["1"]})[0] == 400
        assert issues.handle_date(iid, {"field": ["today_on"], "clear": ["1"]})[0] == 400
        assert issues.handle_date(99999, {"field": ["due"], "clear": ["1"]})[0] == 404
        assert self._get(iid)["due"] == "2026-09-10"

    def test_clear_does_not_touch_other_fields(self):
        iid = self._issue(due="2026-09-10", body="본문")
        conn = tracker.connect()
        tracker.update(conn, iid, state="doing")
        conn.close()
        assert issues.handle_date(iid, {"field": ["due"], "clear": ["1"]})[0] == 200
        row = self._get(iid)
        assert (row["title"], row["body"], row["state"]) == ("일감", "본문", "doing")

    def test_form_with_back_redirects_to_the_calendar(self):
        """⊘ 미니 폼은 fetch 가 아니라 form 이라 화면으로 돌아가야 한다 —
        `handle_sched` 행 버튼과 같은 이중 계약. `back` 은 허용목록으로 접는다."""
        iid = self._issue(due="2026-09-10")
        assert issues.handle_date(
            iid, {"field": ["due"], "clear": ["1"], "back": ["/calendar"]}
        ) == (302, "", "/calendar")
        assert self._get(iid)["due"] is None
        iid2 = self._issue(due="2026-09-10")
        code, _b, loc = issues.handle_date(
            iid2, {"field": ["due"], "clear": ["1"], "back": ["//evil"]})
        assert code == 302 and not loc.startswith("//")

    def test_clear_is_a_value_not_a_presence(self):
        """계약은 `clear=1` 이다 — `clear=0` 은 아무 동작도 아니라 400
        (독립 리뷰 Minor 5). 값을 안 보면 `clear=0` 이 마감을 지운다."""
        iid = self._issue(due="2026-09-10")
        code, body, _ = issues.handle_date(
            iid, {"field": ["due"], "clear": ["0"]})
        assert code == 400 and "하나가 필요하다" in body
        assert self._get(iid)["due"] == "2026-09-10"
        # clear=0 + date 는 date 갈래다(둘을 보낸 게 아니다)
        assert issues.handle_date(
            iid, {"field": ["due"], "clear": ["0"],
                  "date": ["2026-09-12"]})[0] == 200
        assert self._get(iid)["due"] == "2026-09-12"

    def test_clear_on_already_empty_is_still_ok(self):
        # 멱등 — 두 번 눌러도 400 이 아니다(폼 더블탭).
        iid = self._issue()
        assert issues.handle_date(iid, {"field": ["due"], "clear": ["1"]})[0] == 200
        assert self._get(iid)["due"] is None
